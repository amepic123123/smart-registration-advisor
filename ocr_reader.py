"""Local OCR for the five-column study plan. Only isolated cells reach Tesseract."""
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from statistics import median

from PIL import Image, ImageFilter, ImageMath, ImageOps

from models import PlanRow
from pdf_reader import PDFPlan, _DIGITS, _GRADES, _LIMIT
from symbol_reader import read_symbol

_DATA = Path(__file__).resolve().with_name("tessdata")
_DIGITS_ONLY = "0123456789"
_LETTERS = " ابتثجحخدذرزسشصضطظعغفقكلمنهويءأإآةؤئى"
_WHITELISTS = (_DIGITS_ONLY, _LETTERS + _DIGITS_ONLY, _DIGITS_ONLY,
               "ABCDFWIP+-", _DIGITS_ONLY + "-", _DIGITS_ONLY + ".")
_FIELDS = ("code", "name", "hours", "grade", "term")


class TableNotFound(ValueError):
    def __init__(self):
        super().__init__("حدّد جدول المواد فقط، بما فيه صف عناوين الأعمدة.")


def _load(path):
    try:
        with Path(path).open("rb") as file:
            data = file.read(_LIMIT + 1)
        if len(data) > _LIMIT:
            raise ValueError("يتجاوز الملف 10 MB.")
        with Image.open(BytesIO(data), formats=("PNG", "JPEG")) as image:
            if image.width * image.height > 16_000_000 or max(image.size) > 8000:
                raise ValueError("أبعاد الصورة كبيرة جداً.")
            return ImageOps.exif_transpose(image).convert("L")
    except (OSError, Image.DecompressionBombError, SyntaxError):
        raise ValueError("تعذرت قراءة الصورة. استخدم PNG أو JPEG.") from None


def _projection(mask, vertical=False):
    if vertical:
        mask = mask.transpose(Image.Transpose.TRANSPOSE)
    return mask.resize((1, mask.height), Image.Resampling.BOX).tobytes()


def _peaks(values, minimum):
    peaks = []
    for i, value in enumerate(values):
        if value >= minimum:
            if i == 0 or values[i-1] < minimum:
                peaks.append(i)
            elif value > values[peaks[-1]]:
                peaks[-1] = i
    return peaks


def _deskew(image):
    # Score the concentration of ink on long horizontal rules, never text.
    mask = image.point(lambda v: 255 if v < 200 else 0)
    small = mask.copy()
    small.thumbnail((600, 850))

    def best(src, angles):
        def score(angle):
            values = _projection(src.rotate(angle))
            return sum(v * v for v in values if v > 70)
        return max(angles, key=score)

    coarse = best(small, [0] + [i / 4 for i in range(-16, 17)])
    angle = best(mask, [coarse] + [coarse + i / 100 for i in range(-20, 21, 2)])
    return (image.rotate(angle, Image.Resampling.BICUBIC, fillcolor=255), mask.rotate(angle))


def _continues(mask, xs, edge, step, direction):
    # Perspective shifts a divider sideways. Look for sustained ink in a
    # narrow corridor, not a single pixel at the projected column centre.
    start, end = sorted((edge + direction * (step // 5), edge + direction * step))
    radius = max(2, step // 7)
    dividers = 0
    for x in xs:
        band = mask.crop((x - radius, start, x + radius + 1, end))
        if sum(bool(v) for v in _projection(band)) >= .75 * band.height:
            dividers += 1
    return dividers >= 3


def _grid(mask):
    lines = _peaks(_projection(mask), 105)
    runs = []
    for i in range(len(lines)-3):
        step = lines[i+1] - lines[i]
        if step < 12:
            continue
        j = i + 1
        while j+1 < len(lines) and abs(lines[j+1] - lines[j] - step) <= max(2, .12*step):
            j += 1
        if j-i >= 3:
            runs.append(lines[i:j+1])
    for ys in sorted(runs, key=len, reverse=True):
        if len(ys) > 102:
            raise TableNotFound()
        strip = mask.crop((0, ys[0], mask.width, ys[-1]))
        vertical = _projection(strip, True)
        # A dark background outside a rotated page forms wide bands.
        radius = max(3, (ys[1] - ys[0]) // 4)
        xs = [x for x in _peaks(vertical, 182)
              if sum(v >= 182 for v in vertical[max(0, x-radius):x+radius+1]) < radius]
        if len(xs) == 6 and min(b-a for a,b in zip(xs, xs[1:])) > .05*(xs[-1]-xs[0]):
            return xs, ys
    raise TableNotFound()


def _selected_grid(image):
    # For a tight manual selection without rules, require repeated aligned
    # five-column text bands. The first band must be the column headings.
    mask = image.point(lambda v: 255 if v < 145 else 0)
    xs = [round(image.width*f) for f in (0, .22, .57, .73, .86, 1)]
    bands = []
    for y, v in enumerate(_projection(mask)):
        if v < 5:
            continue
        if not bands or y - bands[-1][-1] > 3:
            bands.append([])
        bands[-1].append(y)
    centers = [(b[0]+b[-1])//2 for b in bands if len(b) >= 4]
    if not 3 <= len(centers) <= 101:
        raise TableNotFound()
    steps = [b-a for a,b in zip(centers, centers[1:])]
    step = round(median(steps))
    if step < 12 or any(abs(s-step) > step*.25 for s in steps):
        raise TableNotFound()
    ys = [max(0, centers[0]-step//2)] + [(a+b)//2 for a,b in zip(centers, centers[1:])]
    ys.append(min(image.height, centers[-1]+step//2))
    for y,z in zip(ys, ys[1:]):
        if sum(bool(mask.crop((a,y,b,z)).getbbox()) for a,b in zip(xs,xs[1:])) < 4:
            raise TableNotFound()
    return xs, ys


def _table(image, box):
    if box is not None:
        if not (isinstance(box, (list, tuple)) and len(box) == 4 and
                all(type(n) is int for n in box) and 0 <= box[0] < box[2] <= image.width
                and 0 <= box[1] < box[3] <= image.height):
            raise TableNotFound()
        image = image.crop(box)
    # Estimate paper brightness at a scale much larger than a character.
    # Lift shadowed regions without changing evenly lit white backgrounds.
    paper = image.resize((32, 32), Image.Resampling.BOX).filter(ImageFilter.MaxFilter(5))
    if paper.getextrema()[0] < 220:
        image = ImageMath.lambda_eval(
            lambda p: p["gray"] * 255 / (p["white"] + 1),
            gray=image, white=paper.resize(image.size),
        ).convert("L")
    image, mask = _deskew(image)
    try:
        xs, ys = _grid(mask)
    except TableNotFound:
        if box is None:
            raise
        xs, ys = _selected_grid(image)
    else:
        if (_continues(mask, xs, ys[0], ys[1]-ys[0], -1) or
                _continues(mask, xs, ys[-1], ys[-1]-ys[-2], 1)):
            raise TableNotFound()
    # Discard everything through the table header before making any OCR jobs.
    left, top = xs[0], ys[1]
    step = ys[2] - top
    pad = max(2, round(step*.1))
    if (step > 250 or xs[-1]-left > 90*step or
            any(b-a <= 2*pad for a,b in zip(xs,xs[1:]))):
        raise TableNotFound()
    crop = image.crop((left, top, xs[-1], min(image.height, ys[-1]+2*step)))
    columns = [[crop.crop((a-left+pad, y-top+pad, b-left-pad, z-top-pad))
                for y,z in zip(ys[1:],ys[2:])] for a,b in zip(xs,xs[1:])]
    # Numeric slots on the totals line below the grid, excluding its labels.
    bottom = ys[-1]-top
    if crop.height >= bottom + step*1.5:
        columns.append([crop.crop((round(a*crop.width), bottom+pad, round(b*crop.width),
                                   bottom+round(step*1.65))) for a,b in ((.34,.397),(.73,.808))])
    return columns


def _prepare(cell, field, alternate):
    # Suppress isolated specks while retaining small signs and Arabic dots.
    w, h = cell.size
    if cell.getextrema()[1] < 230:
        cell = ImageOps.autocontrast(cell)
    level = (125 if alternate else 110) if field == 1 else (140 if alternate else 125)
    mask = cell.point(lambda v: 255 if v < level else 0)
    points = {(i % w, i // w) for i, v in enumerate(mask.tobytes()) if v}
    while points:
        group = [points.pop()]
        for x, y in group:
            for i in range(x-1, x+2):
                for j in range(y-1, y+2):
                    if (i, j) in points:
                        points.remove((i, j))
                        group.append((i, j))
        if len(group) < (4 if field == 1 else 3):
            for p in group:
                mask.putpixel(p, 0)
    bounds = mask.getbbox()
    if not bounds:
        return Image.new("L", (40, 40), 255)
    if field == 1:
        text = ImageOps.expand(cell.crop(bounds), 4, 255)
        scale = max(1, round((48 if alternate else 24)/h))
    else:
        clean = Image.new("L", cell.size, 255)
        clean.paste(cell, mask=mask.filter(ImageFilter.MaxFilter(3)))
        text = ImageOps.expand(clean.crop(bounds), 2 if field == 3 else 4, 255)
        scale = max(1, round((82 if alternate else 56)/h))
        text = text.point(lambda v: (v-level)*2+128)
    return text.resize((text.width*scale, text.height*scale), Image.Resampling.BICUBIC)


def _pass(job):
    # One TIFF page per isolated cell, amortizing model startup across rows.
    field, cells, alternate = job
    pages = [_prepare(cell, field, alternate) for cell in cells]
    stream = BytesIO()
    pages[0].save(stream, "TIFF", save_all=True, append_images=pages[1:])
    command = ["tesseract", "stdin", "stdout", "--tessdata-dir", str(_DATA),
               "-l", "ara+eng" if field == 1 else "eng",
               "--psm", "13" if field == 1 or (field == 3 and alternate) else "7",
               "-c", "tessedit_char_whitelist=" + _WHITELISTS[field], "-c", "tessedit_create_tsv=1"]
    try:
        result = subprocess.run(command, input=stream.getvalue(), stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, env=dict(os.environ, OMP_THREAD_LIMIT="1"),
                                timeout=12, check=True)
    except (OSError, subprocess.SubprocessError):
        raise ValueError("تعذرت قراءة خلايا الجدول.") from None
    words = [[] for _ in cells]
    for line in result.stdout.decode().splitlines():
        parts = line.split("\t", 11)
        if len(parts) == 12 and parts[0] == "5":
            words[int(parts[1])-1].append((parts[11].translate(_DIGITS), float(parts[10])))
    sep = " " if field == 1 else ""
    return [(sep.join(t for t, _ in row).strip(), min((c for _, c in row), default=0)) for row in words]


def read_image(path, table_box=None) -> PDFPlan:
    """table_box is a tight (left, top, right, bottom) pixel box including column headings."""
    columns = _table(_load(path), table_box)
    jobs = [(i, cells, alt) for i, cells in enumerate(columns) for alt in (False, True)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_pass, jobs))
    readings = []
    for i, (first, second) in enumerate(zip(results[::2], results[1::2])):
        minimum = 90 if i == 1 else 75
        readings.append([(a or b, a == b and min(c, d) >= minimum)
                         for (a, c), (b, d) in zip(first, second)])
    # Tesseract knows Latin grades only, and can see a confident D in the failing mark هـ, or an A in د.
    # So look for Arabic symbols first. A clear ب or د proves them, because no Latin grade looks like those.
    symbols = [read_symbol(cell) for cell in columns[3]]
    if sum(map(bool, symbols)) * 2 >= len(symbols) and any(s and s[0] in "BD" for s in symbols):
        readings[3] = [(s or "", bool(s)) for s in symbols]
    # Without most of the column in Latin and a clear A, B or F, the student fills in the grades.
    elif (sum(text in _GRADES for text, _ in readings[3]) * 2 < len(symbols)
          or not any(sure and text in _GRADES and text[0] in "ABF" for text, sure in readings[3])):
        readings[3] = [("", False)] * len(symbols)
    else:  # a cell the two readers see differently is a question
        readings[3] = [(text, sure and s in (None, text)) for (text, sure), s in zip(readings[3], symbols)]
    rows = []
    for row in zip(*readings[:5]):
        code, name, hours, grade, term = (text for text, _ in row)
        hours = int(hours) if re.fullmatch(r"\d{1,2}", hours) else None
        # Dots lost under a final ي can make both passes confidently read ى.
        valid = (re.fullmatch(r"\d{9,10}", code), re.search("[ء-ي]", name) and "ى" not in name,
                 hours is not None and 1 <= hours <= 6, grade in _GRADES, re.fullmatch(r"20\d\d-[123]", term))
        unclear = tuple(key for key, (_, sure), ok in zip(_FIELDS, row, valid) if not (sure and ok))
        rows.append(PlanRow(code, name, hours, grade or None, unclear=unclear))
    gpa = completed = None
    if len(readings) == 6:
        (h, ok_h), (g, ok_g) = readings[5]
        if ok_h and re.fullmatch(r"\d{1,3}", h):
            completed = int(h)
        if ok_g and re.fullmatch(r"\d\.\d{2}", g) and float(g) <= 4:
            gpa = float(g)
    return PDFPlan(tuple(rows), gpa, completed)
