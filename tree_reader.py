"""Local reader for marked prerequisite tree plan images (e.g. Etihad-IT major charts).

Segments rounded course boxes locally with Pillow, detects visual marks (drawn strokes or
highlighter overlays), strips mark colors before local Tesseract OCR, and maps boxes to the
catalog as GPA-free passed ('P') or untaken (None) rows.
"""
import os
import re
import subprocess
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from difflib import SequenceMatcher
from io import BytesIO
from pathlib import Path
from statistics import median

from PIL import Image, ImageFilter, ImageOps

from condition import detect_major, load_advisory_plans
from models import Group, PlanRow
from ocr_reader import TableNotFound
from pdf_reader import PDFPlan, _DIGITS, _LIMIT

_DATA = Path(__file__).resolve().with_name("tessdata")
_FOLD = str.maketrans("أإآٱةى٠١٢٣٤٥٦٧٨٩", "ااااهي0123456789", "ـًٌٍَُِّْٰ")

# Specific English course labels commonly printed inside IT prerequisite tree boxes
# (used only when no 9- or 10-digit course number is printed in the box).
_ENGLISH_HINTS = {
    "c++": "مقدمه في البرمجه",
    "java": "برمجه كينونيه 1",
    "algorithms": "خوارزميات",
    "data structure": "تراكيب البيانات",
    "database": "مقدمه في قواعد البيانات",
    "spm": "اداره مشاريع برمجيه",
    "uml": "التطوير الكينوني للبرمجيات",
    "vb": "برمجه مرئيه لهندسه البرمجيات",
    "calculus": "تفاضل وتكامل 1",
    "calaulas": "تفاضل وتكامل 1",  # common typo in Etihad-IT tree graphic
    "linear": "جبر خطي 1",
    "statistics": "مبادئ احصاء",
    "numerical": "طرق عدديه",
    "discrete": "رياضيات متقطعه",
    "logic": "التصميم المنطقي",
}

# Non-course labels (major banner, legend, section dividers) skipped when matching boxes.
_SKIP_PHRASES = (
    "اجباري كليه",
    "اجباري تخصص",
    "اختياري تخصص",
    "مواد من كليات اخري",
    "بعد 80 ساعه",
    "software engineering",
    "هندسه البرمجيات 24",
    "علم الحاسوب",
)

# Known university-requirement courses (not shown on major trees) offered for the review prompt.
UNI_COMPULSORY_KEYWORDS = (
    "اللغة العربية",
    "اللغة الإنجليزية",
    "العلوم العسكرية",
    "التربية الوطنية",
    "الثقافة الرقمية",
    "الريادة",
)
UNI_COMPULSORY_GROUP = "متطلبات الجامعة الإجبارية"
UNI_ELECTIVE_GROUP = "متطلبات الجامعة الاختيارية"
UNI_COMP_PREFIX = "9990001"
UNI_ELEC_PREFIX = "9990002"


def _load_rgb(path) -> Image.Image:
    try:
        with Path(path).open("rb") as file:
            data = file.read(_LIMIT + 1)
        if len(data) > _LIMIT:
            raise ValueError("يتجاوز الملف 10 MB.")
        with Image.open(BytesIO(data), formats=("PNG", "JPEG")) as image:
            if image.width * image.height > 16_000_000 or max(image.size) > 8000:
                raise ValueError("أبعاد الصورة كبيرة جداً.")
            return ImageOps.exif_transpose(image).convert("RGB")
    except (OSError, Image.DecompressionBombError, SyntaxError):
        raise ValueError("تعذرت قراءة الصورة. استخدم PNG أو JPEG.") from None


def _background_rgb(image: Image.Image) -> tuple[int, int, int]:
    """Estimate canvas background RGB from border pixels."""
    w, h = image.size
    samples = []
    step_x = max(1, w // 40)
    step_y = max(1, h // 40)
    px = image.load()
    for x in range(0, w, step_x):
        samples.append(px[x, 0])
        samples.append(px[x, h - 1])
    for y in range(0, h, step_y):
        samples.append(px[0, y])
        samples.append(px[w - 1, y])
    return (
        int(median(p[0] for p in samples)),
        int(median(p[1] for p in samples)),
        int(median(p[2] for p in samples)),
    )


def _find_boxes(image: Image.Image) -> list[tuple[int, int, int, int]]:
    """Segment rounded course pill boxes on a tree diagram, returning full-res bounding boxes."""
    orig_w, orig_h = image.size
    scale = min(1.0, 800.0 / max(orig_w, orig_h))
    sw, sh = max(1, round(orig_w * scale)), max(1, round(orig_h * scale))
    small = image.resize((sw, sh), Image.Resampling.BOX) if scale < 1.0 else image
    bg_r, bg_g, bg_b = _background_rgb(small)

    # Foreground mask: pixels clearly distinct from canvas background.
    raw = small.tobytes()
    mask_bytes = bytearray(sw * sh)
    for idx in range(sw * sh):
        r, g, b = raw[idx * 3], raw[idx * 3 + 1], raw[idx * 3 + 2]
        if abs(r - bg_r) + abs(g - bg_g) + abs(b - bg_b) > 75:
            mask_bytes[idx] = 255
    mask = Image.frombytes("L", (sw, sh), bytes(mask_bytes))

    # Morphological opening erases thin connector arrows and slash tips that could bridge boxes.
    opened = mask.filter(ImageFilter.MinFilter(7)).filter(ImageFilter.MaxFilter(7))
    data = opened.tobytes()
    visited = bytearray(sw * sh)
    boxes = []

    min_w, max_w = 0.055 * sw, 0.24 * sw
    min_h, max_h = 0.040 * sh, 0.15 * sh

    for y in range(sh):
        row_off = y * sw
        for x in range(sw):
            idx = row_off + x
            if not data[idx] or visited[idx]:
                continue
            # Iterative flood fill for this connected component.
            stack = [(x, y)]
            visited[idx] = 1
            x0 = x1 = x
            y0 = y1 = y
            area = 0
            while stack:
                cx, cy = stack.pop()
                area += 1
                if cx < x0:
                    x0 = cx
                elif cx > x1:
                    x1 = cx
                if cy < y0:
                    y0 = cy
                elif cy > y1:
                    y1 = cy
                if cx > 0 and data[cy * sw + cx - 1] and not visited[cy * sw + cx - 1]:
                    visited[cy * sw + cx - 1] = 1
                    stack.append((cx - 1, cy))
                if cx + 1 < sw and data[cy * sw + cx + 1] and not visited[cy * sw + cx + 1]:
                    visited[cy * sw + cx + 1] = 1
                    stack.append((cx + 1, cy))
                if cy > 0 and data[(cy - 1) * sw + cx] and not visited[(cy - 1) * sw + cx]:
                    visited[(cy - 1) * sw + cx] = 1
                    stack.append((cx, cy - 1))
                if cy + 1 < sh and data[(cy + 1) * sw + cx] and not visited[(cy + 1) * sw + cx]:
                    visited[(cy + 1) * sw + cx] = 1
                    stack.append((cx, cy + 1))

            bw = x1 - x0 + 1
            bh = y1 - y0 + 1
            if not (min_w <= bw <= max_w and min_h <= bh <= max_h):
                continue
            aspect = bw / bh
            fill = area / (bw * bh)
            if not (1.2 <= aspect <= 4.0 and fill >= 0.52):
                continue
            # Skip top-right legend bars.
            if x0 > 0.85 * sw and y1 < 0.30 * sh:
                continue
            boxes.append((
                max(0, round(x0 / scale)),
                max(0, round(y0 / scale)),
                min(orig_w, round((x1 + 1) / scale)),
                min(orig_h, round((y1 + 1) / scale)),
            ))

    if len(boxes) < 6:
        raise TableNotFound()

    # Deterministic reading order: top-to-bottom bands, right-to-left within each band.
    band_h = max(1, round(orig_h * 0.06))
    boxes.sort(key=lambda b: ((b[1] + b[3]) // (2 * band_h), -b[0]))
    return boxes


def detect_mark(crop: Image.Image) -> str | None:
    """Return 'stroke', 'blue' (a blue highlight), 'highlight' (another colour), or None for a single RGB course-box crop."""
    w, h = crop.size
    mx, my = max(1, w // 10), max(1, h // 10)
    inner = crop.crop((mx, my, max(mx + 1, w - mx), max(my + 1, h - my)))
    raw = inner.tobytes()
    total = inner.width * inner.height
    if total == 0:
        return None

    stroke = 0
    highlight = 0
    blue = 0
    for i in range(0, len(raw), 3):
        r, g, b = raw[i], raw[i + 1], raw[i + 2]
        # High-chroma drawn strokes (red/orange slash, green check, bright yellow pen).
        if (
            (r >= 170 and r - g >= 90 and r - b >= 90)
            or (g >= 130 and g - r >= 45 and g - b >= 35)
            or (r >= 185 and g >= 170 and b <= 95)
        ):
            stroke += 1
        # Translucent highlighter fills shifting pill interior away from purple/lavender/grey
        # (cyan/blue highlighter, green highlighter, yellow highlighter).
        if b >= 115 and b - r >= 18 and g >= r + 6:
            blue += 1
        elif (
            (g >= 120 and g - r >= 22 and g - b >= 14)
            or (r >= 185 and g >= 165 and b <= 105)
        ):
            highlight += 1

    if stroke / total >= 0.010:
        return "stroke"
    if (blue + highlight) / total >= 0.15:
        return "blue" if blue >= highlight else "highlight"
    return None


def _prepare_for_ocr(crop: Image.Image) -> Image.Image:
    """Remove colored mark strokes/highlights and return crisp dark-on-white text for Tesseract."""
    w, h = crop.size
    mx, my = max(1, w // 14), max(1, h // 14)
    inner = crop.crop((mx, my, max(mx + 1, w - mx), max(my + 1, h - my)))
    raw = inner.tobytes()
    lums = [((raw[i] * 77 + raw[i + 1] * 150 + raw[i + 2] * 29) >> 8) for i in range(0, len(raw), 3)]
    med_lum = median(lums) if lums else 128

    out = bytearray(inner.width * inner.height)
    if med_lum < 155:
        # Dark or cyan-highlighted pill with bright white text:
        # min(R,G,B) stays high for white text and drops sharply for red slashes & colored fills.
        vals = [min(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 3)]
        peak = max(vals) if vals else 255
        thresh = max(115, int(peak * 0.62))
        for idx, v in enumerate(vals):
            out[idx] = 0 if v >= thresh else 255
    else:
        # Light lavender/white pill with dark navy/black text:
        # max(R,G,B) stays low for dark text and stays high for both lavender pill and red slashes.
        vals = [max(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 3)]
        low = min(vals) if vals else 0
        thresh = min(145, max(85, low + 80))
        for idx, v in enumerate(vals):
            out[idx] = 0 if v <= thresh else 255

    bw = Image.frombytes("L", inner.size, bytes(out))
    scale = max(1, round(110 / max(1, bw.height)))
    if scale > 1:
        bw = bw.resize((bw.width * scale, bw.height * scale), Image.Resampling.BICUBIC)
        bw = bw.point(lambda v: 0 if v < 140 else 255)
    return ImageOps.expand(bw, 16, 255)


def _ocr_crops(crops: list[Image.Image]) -> list[str]:
    """Run one batched local Tesseract ara+eng pass across all isolated course box crops."""
    return _tesseract([_prepare_for_ocr(crop) for crop in crops], 6) if crops else []


def _tesseract(pages, psm, timeout=25) -> list[str]:
    stream = BytesIO()
    pages[0].save(stream, "TIFF", save_all=True, append_images=pages[1:])
    command = [
        "tesseract", "stdin", "stdout",
        "--tessdata-dir", str(_DATA),
        "-l", "ara+eng",
        "--psm", str(psm),
        "-c", "tessedit_create_tsv=1",
    ]
    try:
        result = subprocess.run(
            command,
            input=stream.getvalue(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=dict(os.environ, OMP_THREAD_LIMIT="1"),
            timeout=timeout,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise ValueError("تعذرت قراءة نصوص شجرة الخطة.") from None

    words = [[] for _ in pages]
    for line in result.stdout.decode(errors="ignore").splitlines():
        parts = line.split("\t", 11)
        if len(parts) == 12 and parts[0] == "5":
            page_idx = int(parts[1]) - 1
            token = parts[11].translate(_DIGITS).strip()
            if 0 <= page_idx < len(words) and token:
                words[page_idx].append(token)
    return [" ".join(tokens) for tokens in words]


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold().translate(_FOLD)
    return re.sub(r"\s+", " ", text).strip()


def _words(text: str) -> set[str]:
    norm = _norm(text)
    tokens = re.findall(r"[a-z0-9]+|[\u0621-\u064a]+", norm)
    return {re.sub(r"^(و?)ال(?=..)", r"\1", t) for t in tokens if len(t) >= 2 or t.isdigit()}


def _near(a: str, b: str) -> bool:
    if len(a) > len(b):
        a, b = b, a
    if len(a) < 4 or len(b) - len(a) > 1:
        return False
    i = next((k for k, c in enumerate(a) if c != b[k]), len(a))
    return a[i + 1:] == b[i + 1:] if len(a) == len(b) else a[i:] == b[i + 1:]


def _is_skip_label(text: str) -> bool:
    norm = _norm(text)
    if not norm:
        return True
    return any(phrase in norm for phrase in _SKIP_PHRASES)


def _match_course(raw_text: str, catalog: dict) -> tuple[object | None, bool]:
    """Match an OCR box string to a catalog Course and detect whether it includes a '+ مختبر' lab.

    If a 9- or 10-digit course number is printed, match strictly by that number (never guess by name).
    """
    norm = _norm(raw_text)
    has_lab = ("مختبر" in norm) or ("+" in raw_text and "c++" not in norm)

    # 1. Printed 9- or 10-digit course number takes strict precedence.
    num_match = re.search(r"(?<!\d)(\d{9,10})(?!\d)", norm)
    if num_match:
        printed = num_match.group(1)
        for candidate in (printed, printed.lstrip("0")):
            if candidate in catalog:
                return catalog[candidate], has_lab
        return None, has_lab

    # 2. Fall back to name matching only when no 9- or 10-digit number is printed.
    augmented = norm
    for eng, ar in _ENGLISH_HINTS.items():
        if re.search(rf"(?<![a-z]){re.escape(eng)}(?![a-z])", norm):
            augmented += " " + ar
            if eng in ("c++", "java", "database"):
                has_lab = True

    q_words = _words(augmented) - {"مختبر", "lab", "في"}
    q_nums = re.findall(r"\d+", augmented)
    if not q_words:
        return None, has_lab

    best = None
    best_score = 0.0
    tied = False  # "البرمجيات" alone fits many courses, so it names none of them
    for course in catalog.values():
        c_norm = _norm(course.name)
        if "مختبر" in c_norm:
            continue  # labs are added via their lecture's corequisite
        c_words = _words(c_norm) - {"في"}
        if not c_words:
            continue
        c_nums = re.findall(r"\d+", c_norm)
        if c_nums and q_nums and c_nums != q_nums:
            continue
        exact = sum(1 for w in c_words if w in q_words)
        fuzzy = sum(0.8 for w in c_words if w not in q_words and any(_near(w, qw) for qw in q_words))
        overlap = exact + fuzzy
        if overlap == 0:
            continue
        recall = overlap / len(c_words)
        precision = overlap / max(len(q_words), 1)
        score = recall * 0.7 + precision * 0.3 + (0.05 if c_nums == q_nums and c_nums else 0.0)
        if c_norm in augmented:
            score += 0.35
        if score > best_score + 1e-9:
            best_score, best, tied = score, course, False
        elif abs(score - best_score) <= 1e-9 and _words(course.name) != _words(best.name):
            tied = True

    if best is None or tied or best_score < 0.55:
        return None, has_lab
    return best, has_lab


def university_courses(catalog: dict) -> tuple[list, list]:
    """Partition catalog university-level courses into (compulsory, elective) lists."""
    compulsory, elective = [], []
    for course in catalog.values():
        req = _norm(course.requirement or "")
        if "جامع" in req:
            if "اختيار" in req:
                elective.append(course)
            else:
                compulsory.append(course)
        elif any(_norm(kw) in _norm(course.name) for kw in UNI_COMPULSORY_KEYWORDS):
            compulsory.append(course)
    compulsory.sort(key=lambda c: c.code)
    elective.sort(key=lambda c: c.code)
    return compulsory, elective


def _place(box, size) -> str:
    """Where a box is in the picture, so the student can find it."""
    x, y = (box[0] + box[2]) / 2 / size[0], (box[1] + box[3]) / 2 / size[1]
    return f"{('أعلى', 'وسط', 'أسفل')[min(2, int(y * 3))]} الصورة {('يسارًا', 'في المنتصف', 'يمينًا')[min(2, int(x * 3))]}"


def _second_look(crops) -> list[str]:
    """Read the unclear boxes again, one colour at a time. Noisy, so it only feeds a guess the student confirms."""
    if not crops:
        return []

    def pages(channel):
        out = []
        for crop in crops:
            w, h = crop.size
            inner = crop.crop((w // 14, h // 14, max(w // 14 + 1, w - w // 14), max(h // 14 + 1, h - h // 14)))
            grey = inner.convert("L") if channel == 3 else inner.getchannel(channel)
            if median(grey.tobytes()) < 155:
                grey = ImageOps.invert(grey)
            scale = max(1, round(120 / grey.height))
            grey = ImageOps.autocontrast(grey, cutoff=1).resize((grey.width * scale, grey.height * scale), Image.Resampling.LANCZOS)
            out.append(ImageOps.expand(grey, 20, 255))
        return out

    def look(job):
        channel, psm = job
        try:
            return _tesseract(pages(channel), psm, timeout=12)
        except ValueError:
            return [""] * len(crops)

    with ThreadPoolExecutor(4) as pool:
        found = list(pool.map(look, [(channel, psm) for channel in range(4) for psm in (6, 11)]))
    return [" ".join(texts) for texts in zip(*found)]


def _guesses(texts, catalog, seen) -> list[str]:
    """The likeliest course number for each unread box, or "". No course is guessed twice."""
    majors = load_advisory_plans()["majors"]
    major = majors.get(detect_major(seen, catalog)[0])
    codes = {c["code"] for year in major["years"].values() for c in year["courses"]} | set(major["elective_codes"]) if major else set(catalog)
    words = {code: _words(catalog[code].name) - {"في"} for code in codes - set(seen)
             if code in catalog and not names_lab(catalog[code].name)}
    count = Counter(w for ws in words.values() for w in ws)
    scores = []
    for i, text in enumerate(texts):
        norm = _norm(text)
        read = _words(norm + "".join(f" {ar}" for eng, ar in _ENGLISH_HINTS.items() if re.search(rf"(?<![a-z]){re.escape(eng)}(?![a-z])", norm)))
        for code, ws in words.items():
            got = total = 0.0
            for w in ws:
                weight = 1 / count[w]  # a word many courses share says little
                near = max((SequenceMatcher(None, w, r).ratio() for r in read), default=0)
                total += weight
                got += weight * near if near >= (1 if w.isdigit() else 0.65) else 0
            scores.append((got / total if total else 0, code, i))
    best = [""] * len(texts)
    for score, code, i in sorted(scores, key=lambda s: (-s[0], s[1])):
        if score >= 0.5 and not best[i] and code not in best:
            best[i] = code
    return best


def labs_of(course, catalog) -> list:
    return [lab for code in course.corequisites if (lab := catalog.get(code)) and "مختبر" in _norm(lab.name)]


def names_lab(text: str) -> bool:
    return "مختبر" in _norm(text)


def read_tree(path, catalog: dict) -> PDFPlan:
    """Read a marked prerequisite tree image locally into a GPA-free PDFPlan draft."""
    image = _load_rgb(path)
    boxes = _find_boxes(image)
    crops = [image.crop(box) for box in boxes]
    marks = [detect_mark(crop) for crop in crops]
    texts = _ocr_crops(crops)

    rows_by_code = {}
    unmatched, unread = [], []
    for box, crop, raw_text, mark in zip(boxes, crops, texts, marks):
        if _is_skip_label(raw_text) and (_norm(raw_text) or not mark):
            continue
        course, has_lab = _match_course(raw_text, catalog)
        studying = mark == "blue"
        grade = "P" if mark and not studying else None
        if course is None:
            if mark:
                read = f"، قرأنا «{raw_text.strip()[:100]}»" if raw_text.strip() else ""
                unmatched.append(PlanRow("", _place(box, image.size) + read, None, grade, studying, ("code", "hours")))
                unread.append((crop, raw_text))
            continue
        for c in (course, *(labs_of(course, catalog) if has_lab else ())):
            prev = rows_by_code.get(c.code)
            # When two boxes hit the same course, a marked one wins and finished beats studying.
            if prev is None or (grade and not prev.grade) or (studying and not prev.grade):
                rows_by_code[c.code] = PlanRow(c.code, c.name, c.hours, grade, studying)

    if not rows_by_code and not unmatched:
        raise TableNotFound()
    looks = _second_look([crop for crop, _ in unread])
    guesses = _guesses([f"{text} {look}" for (_, text), look in zip(unread, looks)], catalog, list(rows_by_code))
    unmatched = [replace(row, guess=guess) for row, guess in zip(unmatched, guesses)]

    # Include known university courses as untaken rows so lists_all still allows them
    # until the student marks them completed on the review screen.
    uni_comp, uni_elec = university_courses(catalog)
    for course in (*uni_comp, *uni_elec):
        rows_by_code.setdefault(course.code, PlanRow(course.code, course.name, course.hours, None))

    groups = []
    if uni_comp:
        groups.append(Group(UNI_COMPULSORY_GROUP, 12, 0, tuple(c.code for c in uni_comp)))
    if uni_elec:
        groups.append(Group(UNI_ELECTIVE_GROUP, 9, 0, tuple(c.code for c in uni_elec)))

    all_rows = tuple(rows_by_code.values()) + tuple(unmatched)
    return PDFPlan(
        rows=all_rows,
        printed_gpa=None,
        printed_hours=None,
        groups=tuple(groups),
        lists_all=False,  # unread boxes must never be hidden as outside the student's major
        is_tree=True,
        uni_answered=False,
        student_gpa=None,
    )
