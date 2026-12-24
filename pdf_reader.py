"""Read the standard five-column study plan locally, without retaining headers."""
import re
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from models import PlanRow

_LIMIT = 10 * 1024 * 1024
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.",
                        "\u200e\u200f\u202a\u202b\u202c\u202d\u202e")
_GRADES = set("A A- B+ B B- C+ C C- D+ D F W I P".split())


@dataclass(frozen=True)
class PDFPlan:
    rows: tuple[PlanRow, ...]
    printed_gpa: float | None
    printed_hours: int | None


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
            yield sorted(line)
            line = []
        if not line:
            top = y
        line.append((x, text))
    if line:
        yield sorted(line)


def _name(words):
    # Poppler emits visual-order glyphs, but a lam-alef ligature and Latin
    # or digit runs keep their internal order.
    if any(re.search(r"[ء-ي]", word) for word in words):
        def logical(word):
            return "".join(reversed(re.findall(r"ل[إأآ]|[a-zA-Z0-9]+|.", word)))
        return " ".join(logical(w) for w in reversed(words))
    return " ".join(words)


def _course(line):
    # Relative boundaries between code, title, credit hours, mark and term.
    # The term anchors a course row even when a cell is blank.
    if not .82 < line[-1][0] < .96 or not re.fullmatch(r"20\d\d-\d", line[-1][1]):
        return None
    cells = [[], [], [], []]
    for x, text in line[:-1]:
        if x >= .82:
            return None
        cells[sum(x >= edge for edge in (.25, .60, .71))].append(text)
    code, title, credits, marks = cells
    code = "".join(code)
    hours = "".join(credits)
    grade = "".join(marks) or None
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
    return PlanRow(code, _name(title), hours, grade, unclear=tuple(unclear))


def _parse(xml):
    pages = ET.fromstring(xml).findall(".//{*}page")
    if len(pages) > 20:
        raise ValueError("يتجاوز الملف 20 صفحة.")
    rows = []
    gpa = hours = None
    has_text = False
    for page in pages:
        try:
            lines = list(_lines(page))
        except (ValueError, TypeError, ZeroDivisionError):
            raise ValueError("تعذرت قراءة مواضع النص.") from None
        for line in lines:
            has_text = True
            row = _course(line)
            if row:
                rows.append(row)
                continue
            # Only read numbers directly beside their printed total labels.
            for (_, number), (_, label) in zip(line, line[1:]):
                label = label.strip(":")
                if label in ("يمكارتلا", "التراكمي") and re.fullmatch(r"[0-4]\.\d{1,3}", number):
                    gpa = float(number)
                if label in ("ةزجنملا", "المنجزة") and re.fullmatch(r"\d{1,3}", number):
                    hours = int(number)
    if not has_text:
        raise ValueError("لا يوجد نص في الملف. استخدم قارئ الصور.")
    return PDFPlan(tuple(rows), gpa, hours)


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
