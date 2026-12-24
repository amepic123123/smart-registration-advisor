"""Read standard and paired-column study plans locally, without retaining headers."""
import re
import subprocess
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from models import Group, PlanRow

_LIMIT = 10 * 1024 * 1024
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.",
                        "\u200e\u200f\u202a\u202b\u202c\u202d\u202e")
_GRADES = set("A+ A A- B+ B B- C+ C C- D+ D F W I P".split())


# "المتطلب: <part of the plan> عدد الساعات: <needed> عدد الساعات المقطوعة: <completed>"
_GROUP = re.compile(r"المتطلب\s*:?\s*(\D{3,80}?)\s*عدد الساعات\D*(\d{1,3})\D+(\d{1,3})\b")


class NoText(ValueError):
    """A scanned PDF needs the image reader."""


@dataclass(frozen=True)
class PDFPlan:
    rows: tuple[PlanRow, ...]
    printed_gpa: float | None
    printed_hours: int | None
    groups: tuple[Group, ...] = ()
    lists_all: bool = False  # the two-column report also lists the courses not taken yet
    equivalents: tuple[tuple[str, str], ...] = ()  # (printed number, the number under "مك"): one course, two numbers
    is_tree: bool = False  # marked visual prerequisite tree: GPA-free, asks for university requirements
    uni_answered: bool = True  # False until the student confirms university compulsory/elective progress
    student_gpa: float | None = None  # optional GPA supplied by the student for a GPA-free tree plan


def _lines(page):
    """Merge Poppler blocks on the same baseline, left to right."""
    width = float(page.get("width"))
    words = []
    for word in page.iterfind(".//{*}word"):
        text = (word.text or "").translate(_DIGITS).strip()
        if text:
            center = (float(word.get("xMin")) + float(word.get("xMax"))) / (2 * width)
            words.append((float(word.get("yMin")), center, text))
    line = []
    for y, x, text in sorted(words):
        if line and y - top > 3:
            yield top, sorted(line)
            line = []
        if not line:
            top = y
        line.append((x, text))
    if line:
        yield top, sorted(line)


def _name(words):
    # Poppler emits visual-order glyphs, but a lam-alef ligature and Latin
    # or digit runs keep their internal order.
    if any(re.search(r"[ء-ي]", word) for word in words):
        def logical(word):
            return "".join(reversed(re.findall(r"ل[إأآ]|[a-zA-Z0-9]+|.", word)))
        return " ".join(logical(w) for w in reversed(words))
    return " ".join(words)


def _course(line, in_table):
    """(row, term), or None. A row is never dropped because its term or its mark is damaged."""
    # Relative boundaries between code, title, credit hours, mark and term.
    # The term anchors a course row even when a cell is blank.
    dated = .82 < line[-1][0] < .96 and re.fullmatch(r"20\d\d-\d", line[-1][1])
    cells = [[], [], [], []]
    for x, text in line[:-1] if dated else line:
        if dated or x < .82:
            cells[sum(x >= edge for edge in (.25, .60, .71))].append(text)
    code, title, credits, marks = cells
    code = "".join(code)
    hours = "".join(credits)
    grade = _symbol(_logical("".join(marks))) or None
    if not dated and not (re.fullmatch(r"[0-9O?\ufffd]{9,10}", code) and title and re.fullmatch(r"\d{1,2}", hours) and (marks or in_table)):
        return None
    if not (title or code) or not (hours or grade):
        return None
    if not (re.search(r"\d", code) or re.fullmatch(r"\d{1,2}", hours) or grade in _GRADES):
        return None
    unclear = []
    if not re.fullmatch(r"[0-9]{9,10}", code):
        unclear.append("code")
    if not title or any("�" in word or "?" in word for word in title):
        unclear.append("name")
    hours = int(hours) if re.fullmatch(r"[0-9]{1,2}", hours) else None
    if hours is None or not 1 <= hours <= 6:
        unclear.append("hours")
    if grade not in _GRADES:
        unclear.append("grade")
    return PlanRow(code, _name(title), hours, grade, unclear=tuple(unclear)), line[-1][1] if dated else ""


def _logical(word):
    # The report stores Arabic presentation forms in visual order. Reverse
    # before expanding ligatures, keeping Latin and numeric tokens intact.
    if re.search("[\ufb50-\ufdff\ufe70-\ufeff]", word):
        word = word[::-1]
    return unicodedata.normalize("NFKC", word)


def _symbol(mark):
    """The Arabic symbols أ ب ج د هـ are A B C D F. Anything else is returned as printed."""
    letter = mark.replace("ـ", "")
    if letter[:1] in ("+", "-"):
        letter = letter[1:] + letter[0]
    return letter.translate(str.maketrans("أبجده", "ABCDF")) if re.fullmatch("[أبجده][+-]?", letter) else mark


def _report_grade(mark):
    mark = mark.replace("ـ", "")
    if mark == "ناجح":
        return "P", False, False
    if mark in ("تدرس", "سردت"):
        return None, True, False
    if "تدرس" in mark:
        # Failed before and taking it again. Any other mark beside a current attempt needs confirmation.
        failed = set(mark.split("/")) == {"ه", "تدرس"}
        return ("F" if failed else None), True, not failed
    if "معفى" in mark:
        return "P", False, re.sub(r"\W", "", mark) != "معفى"  # the signs beside it point to a footnote
    if not mark:
        return None, False, False
    if mark[0] in "+-":
        mark = mark[1:] + mark[0]
    grade = _symbol(mark)
    return grade, False, grade not in _GRADES


def _report_rows(line, following, equivalents, in_table):
    # A lone ID in a page header must never establish a course table.
    paired = all(any(lo <= x < hi and re.fullmatch(r"[0-9O?\ufffd]{7,10}", t) for x, t in line)
                 for lo, hi in ((.46, .535), (.916, .991)))
    # Right half first. Each half has its own code, title, credits and grade.
    for offset in (.456, 0):
        def cell(words, left, right):
            return [_logical(t) for x, t in reversed(words) if left <= x-offset < right]

        code = "".join(cell(line, .46, .535))
        # The hours column moves a little between reports, so its number separates the title from the mark.
        tail = " ".join(cell(line, .165, .245))
        split = re.fullmatch(r"(.*?)(\d{1,2})(\D*)", tail)
        rest, credit, mark = split.groups() if split else ("", "", tail)
        title, mark = cell(line, .245, .46) + rest.split(), "".join(mark.split())
        if not (title or credit):
            continue
        dated = any(re.fullmatch("20[0-9]{2}", w) for w in cell(line, .08, .16))
        if not (in_table or paired or dated):
            continue
        if not re.fullmatch(r"[0-9O?\ufffd]{7,10}", code) and not (in_table and dated and title and credit):
            continue
        if not re.fullmatch(r"\d{1,2}", credit) and not ((in_table or paired) and mark):
            continue
        unclear = []
        level_exam = mark in ("ناجح", "راسب") and credit == "0" and re.fullmatch(r"\d{7}", code)
        if not re.fullmatch(r"\d{9,10}", code) and not level_exam:
            unclear.append("code")
        if not cell(following, .46, .535) and not cell(following, .08, .245):
            extra = cell(following, .245, .46)
            words = [t for t in title if t.replace(".", "") != "مك"]
            if words != title:
                title = words
                # The number under "مك" is the same course under another number. The reverse index repeats such rows.
                links = [t for t in extra if re.fullmatch(r"\d{9,10}", t)]
                if any((link, code) in equivalents for link in links):
                    continue
                equivalents.update((code, link) for link in links)
                extra = [t for t in extra if t not in links]
            title.extend(extra)
        if not title or any("�" in t or "?" in t for t in title):
            unclear.append("name")
        hours = int(credit) if re.fullmatch(r"\d{1,2}", credit) else None
        if hours is None or hours > 6 or (hours == 0 and not level_exam and mark != "ناجح"):
            unclear.append("hours")
        # A failed level exam has no hours, so its F changes neither the average nor the hours.
        grade, studying, uncertain = ("F", False, False) if level_exam and mark == "راسب" else _report_grade(mark)
        if uncertain or (not grade and not studying and dated):
            unclear.append("grade")
        yield PlanRow(code, " ".join(title), hours, grade, studying, tuple(unclear))


def _parse(xml):
    pages = ET.fromstring(xml).findall(".//{*}page")
    if len(pages) > 20:
        raise ValueError("يتجاوز الملف 20 صفحة.")
    rows, terms = [], []
    equivalents = set()
    groups, codes, forbidden = [], [], False
    gpa = hours = None
    has_text = lists_all = False
    for page in pages:
        try:
            lines = list(_lines(page))
        except (ValueError, TypeError, ZeroDivisionError):
            raise ValueError("تعذرت قراءة مواضع النص.") from None
        in_table = False
        for i, (y, line) in enumerate(lines):
            has_text = True
            text = " ".join(_logical(t) for _, t in reversed(line))
            if text.startswith("المتطلب"):
                codes, part, forbidden = [], _GROUP.match(text), "الممنوع" in text
                if part and int(part[2]) and not forbidden:  # remedial courses need 0 hours
                    groups.append((part[1], int(part[2]), int(part[3]), codes))
                continue
            following = lines[i+1][1] if i+1 < len(lines) and lines[i+1][0] - y <= 10 else ()
            pair = list(_report_rows(line, following, equivalents, in_table))
            if pair:
                in_table = lists_all = True
                # "المواد الممنوع دراستها" are not part of the plan, unless one was already taken.
                rows.extend(row for row in pair if not forbidden or row.grade or row.in_progress)
                codes.extend(row.code for row in pair)
                continue
            found = None if lists_all else _course(line, bool(rows))
            if found:
                rows.append(found[0])
                terms.append(found[1] or max(terms, default=""))
                continue
            # Only read numbers directly beside their printed total labels.
            labels = [s for _, t in line if (s := _logical(t).strip(":"))]
            for number, label in zip(labels, labels[1:]):
                if label in ("يمكارتلا", "التراكمي") and re.fullmatch(r"[0-4]\.\d{1,3}", number):
                    gpa = float(number)
                if label in ("ةزجنملا", "المنجزة") and re.fullmatch(r"\d{1,3}", number):
                    hours = int(number)
                if label == "الساعات" and "التراكمي" in labels and re.fullmatch(r"\d{1,3}", number):
                    hours = int(number)
    if not has_text:
        raise NoText("لا يوجد نص في الملف. استخدم قارئ الصور.")
    if len(terms) == len(rows):  # attempts count from the oldest to the latest, however the plan lists them
        rows = [row for _, row in sorted(zip(terms, rows), key=lambda pair: pair[0])]
    return PDFPlan(tuple(rows), gpa, hours, tuple(Group(*g[:3], tuple(g[3])) for g in groups if g[3]), lists_all, tuple(sorted(equivalents)))


def read_pdf(path) -> PDFPlan:
    try:
        with Path(path).open("rb") as source:
            data = source.read(_LIMIT + 1)
    except OSError:
        raise ValueError("تعذرت قراءة الملف.") from None
    if len(data) > _LIMIT:
        raise ValueError("يتجاوز الملف 10 MB.")
    if not data.startswith(b"%PDF-"):
        raise ValueError("الملف ليس PDF.")
    try:
        result = subprocess.run(
            ["pdftotext", "-bbox-layout", "-l", "21", "-", "-"],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=10,
        )
        return _parse(result.stdout)
    except (OSError, subprocess.SubprocessError, ET.ParseError):
        raise ValueError("تعذرت قراءة ملف PDF.") from None
