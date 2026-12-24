"""Read and validate course catalog and term timetable CSV files."""
import csv
import io
import re
from pathlib import Path

from models import Course, Meeting, Section, parse_time

MAX_BYTES = 10 * 1024 * 1024
MAX_ERRORS = 50

CATALOG_REQUIRED = frozenset({"code", "name", "credits"})
TIMETABLE_REQUIRED = frozenset({"code", "section", "days", "start", "end"})
_TIMETABLE_ONLY = frozenset({"section", "days", "start", "end"})
_CATALOG_ONLY = frozenset({"difficulty", "prerequisites", "corequisites"})

_ARABIC_NORM = str.maketrans("أإآةى", "اااهي", "ـًٌٍَُِّْ")
_DAY_MAP = {
    "sun": "sunday", "sunday": "sunday", "احد": "sunday", "الاحد": "sunday",
    "mon": "monday", "monday": "monday", "اثنين": "monday", "الاثنين": "monday",
    "tue": "tuesday", "tues": "tuesday", "tuesday": "tuesday", "ثلاثاء": "tuesday", "الثلاثاء": "tuesday",
    "wed": "wednesday", "wednesday": "wednesday", "اربعاء": "wednesday", "الاربعاء": "wednesday",
    "thu": "thursday", "thur": "thursday", "thurs": "thursday", "thursday": "thursday", "خميس": "thursday", "الخميس": "thursday",
    "fri": "friday", "friday": "friday", "جمعه": "friday", "الجمعه": "friday",
    "sat": "saturday", "saturday": "saturday", "سبت": "saturday", "السبت": "saturday",
}
_INT = re.compile(r"\d{1,6}")
_CH = re.compile(r"(\d+)\s*ch", re.IGNORECASE)
_SPLIT = re.compile(r"[|;,]")


class DataError(ValueError):
    """Raised when a catalog or timetable CSV fails validation."""

    def __init__(self, errors):
        self.errors = (errors,) if isinstance(errors, str) else tuple(errors)
        super().__init__("\n".join(self.errors))


def _decode(source):
    if isinstance(source, (bytes, bytearray)):
        if len(source) > MAX_BYTES:
            raise DataError("حجم الملف يتجاوز الحد المسموح (10 MB).")
        if b"\x00" in source:
            raise DataError("الملف ليس ملف CSV نصياً صالحاً.")
        try:
            text = source.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise DataError("الملف ليس نص CSV بترميز UTF-8.") from None
    elif isinstance(source, str):
        if len(source.encode("utf-8")) > MAX_BYTES:
            raise DataError("حجم الملف يتجاوز الحد المسموح (10 MB).")
        if "\x00" in source:
            raise DataError("الملف ليس ملف CSV نصياً صالحاً.")
        text = source.lstrip("\ufeff")
    else:
        raise DataError("نوع البيانات غير مدعوم.")
    return text


def _read_bytes(path):
    try:
        with Path(path).open("rb") as f:
            data = f.read(MAX_BYTES + 1)
    except OSError:
        raise DataError("تعذرت قراءة الملف.") from None
    if len(data) > MAX_BYTES:
        raise DataError("حجم الملف يتجاوز الحد المسموح (10 MB).")
    return data


def _open_csv(source):
    text = _decode(source)
    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        raw_headers = next(reader)
    except StopIteration:
        raise DataError("الملف فارغ ولا يحتوي على صف عناوين.") from None
    except csv.Error:
        raise DataError("تنسيق CSV غير صالح في صف العناوين.") from None
    headers = [h.strip().lower() for h in raw_headers]
    if not headers or any(not h for h in headers):
        raise DataError("صف العناوين يحتوي على عمود فارغ.")
    seen, duplicates = set(), []
    for h in headers:
        if h in seen and h not in duplicates:
            duplicates.append(h)
        seen.add(h)
    if duplicates:
        raise DataError(f"يوجد أعمدة مكررة في صف العناوين: {'، '.join(duplicates)}.")
    return headers, reader


def _iter_rows(headers, reader):
    expected = len(headers)
    while True:
        line_no = reader.line_num + 1
        try:
            raw = next(reader)
        except StopIteration:
            return
        except csv.Error:
            raise DataError(f"السطر {line_no}: تنسيق CSV غير صالح.") from None
        if not raw or all(not cell.strip() for cell in raw):
            continue
        if len(raw) != expected:
            yield line_no, None
        else:
            yield line_no, {headers[i]: raw[i].strip() for i in range(expected)}


def _add_error(errors, message):
    if len(errors) < MAX_ERRORS:
        errors.append(message)


def _short(value):
    return value if len(value) <= 40 else value[:37] + "..."


def _parse_int(value):
    if not _INT.fullmatch(value):
        return None
    return int(value)


def _parse_day(token):
    key = token.strip().lower().translate(_ARABIC_NORM)
    return _DAY_MAP.get(key)


def _split_list(value):
    return [part.strip() for part in _SPLIT.split(value) if part.strip()]


def file_kind(source) -> str:
    """"catalog" or "timetable", told apart by the column names and never by the file name."""
    headers = set(_open_csv(source)[0])
    timetable, catalog = len(headers & _TIMETABLE_ONLY), len(headers & _CATALOG_ONLY)
    if not timetable and not catalog and not CATALOG_REQUIRED <= headers:
        raise DataError("لم نعرف نوع الملف. دليل المواد فيه أعمدة code وname وcredits، والجدول الدراسي فيه أعمدة section وdays وstart وend.")
    return "timetable" if timetable > catalog else "catalog"


def parse_catalog(source) -> dict[str, Course]:
    """Parse and validate a course catalog CSV (str or bytes) into {code: Course}."""
    headers, reader = _open_csv(source)
    header_set = set(headers)

    missing = sorted(CATALOG_REQUIRED - header_set)
    if missing or _TIMETABLE_ONLY <= header_set:
        if _TIMETABLE_ONLY & header_set:
            detail = f" (ينقصه: {'، '.join(missing)})" if missing else ""
            raise DataError(f"يبدو أن هذا ملف الجدول الدراسي وليس دليل المواد{detail}.")
        raise DataError(f"أعمدة مطلوبة غير موجودة في دليل المواد: {'، '.join(missing)}.")

    courses = {}
    errors = []

    for line_no, row in _iter_rows(headers, reader):
        if row is None:
            _add_error(errors, f"السطر {line_no}: عدد الأعمدة لا يطابق صف العناوين.")
            continue

        row_ok = True
        code = row["code"]
        name = row["name"]
        if not code:
            _add_error(errors, f"السطر {line_no}: رقم المادة (code) فارغ.")
            row_ok = False
        elif code in courses:
            _add_error(errors, f"السطر {line_no}: رقم المادة {code} مكرر في الدليل.")
            row_ok = False

        if not name:
            _add_error(errors, f"السطر {line_no}: اسم المادة (name) فارغ.")
            row_ok = False

        hours = _parse_int(row["credits"])
        if hours is None or not 1 <= hours <= 12:
            _add_error(errors, f"السطر {line_no}: عدد الساعات (credits) غير صالح: {_short(row['credits'])!r}.")
            row_ok = False

        written = row.get("difficulty", "")
        difficulty = _parse_int(written)
        if written and (difficulty is None or not 1 <= difficulty <= 5):
            _add_error(errors, f"السطر {line_no}: درجة الصعوبة (difficulty) يجب أن تكون بين 1 و5: {_short(written)!r}.")
            row_ok = False

        prereqs = []
        min_hours = 0
        for token in _split_list(row.get("prerequisites", "")):
            ch_match = _CH.fullmatch(token)
            if ch_match:
                needed = int(ch_match[1]) if len(ch_match[1]) <= 4 else 0
                if needed < 1:
                    _add_error(errors, f"السطر {line_no}: متطلب الساعات المنجزة غير صالح: {_short(token)!r}.")
                    row_ok = False
                else:
                    min_hours = max(min_hours, needed)
            elif token == code:
                _add_error(errors, f"السطر {line_no}: المادة {code} لا يمكن أن تكون متطلباً سابقاً لنفسها.")
                row_ok = False
            elif token not in prereqs:
                prereqs.append(token)

        coreqs = []
        for token in _split_list(row.get("corequisites", "")):
            if token == code:
                _add_error(errors, f"السطر {line_no}: المادة {code} لا يمكن أن تكون متطلباً متزامناً لنفسها.")
                row_ok = False
            elif token not in coreqs:
                coreqs.append(token)

        others = row.get("max_others", "")
        max_others = _parse_int(others)
        if others and (max_others is None or not 0 <= max_others <= 9):
            _add_error(errors, f"السطر {line_no}: عدد المواد المسموحة مع المادة (max_others) غير صالح: {_short(others)!r}.")
            row_ok = False

        year_raw = row.get("year", "")
        year = _parse_int(year_raw)
        if year_raw and (year is None or not 1 <= year <= 6):
            _add_error(errors, f"السطر {line_no}: السنة الدراسية (year) يجب أن تكون بين 1 و6: {_short(year_raw)!r}.")
            row_ok = False

        requirement = row.get("requirement") or row.get("category") or None

        if row_ok:
            courses[code] = Course(
                code=code,
                name=name,
                hours=hours,
                difficulty=difficulty,
                prerequisites=tuple(prereqs),
                corequisites=tuple(coreqs),
                min_completed_hours=min_hours,
                requirement=requirement,
                max_others=max_others,
                plan_only=row.get("plan_only", "").casefold() == "yes",
                year=year,
            )

    if errors:
        raise DataError(errors)
    if not courses:
        raise DataError("ملف دليل المواد لا يحتوي على أي مواد.")
    return courses


def parse_timetable_with_names(source) -> tuple[tuple[Section, ...], dict[str, str]]:
    """Parse and validate a timetable CSV (str or bytes) into (sections, {code: name})."""
    headers, reader = _open_csv(source)
    header_set = set(headers)

    missing = sorted(TIMETABLE_REQUIRED - header_set)
    if missing or "difficulty" in header_set:
        if _CATALOG_ONLY & header_set:
            detail = f" (ينقصه: {'، '.join(missing)})" if missing else ""
            raise DataError(f"يبدو أن هذا ملف دليل المواد وليس الجدول الدراسي{detail}.")
        raise DataError(f"أعمدة مطلوبة غير موجودة في الجدول الدراسي: {'، '.join(missing)}.")

    sections = []
    names = {}
    seen_sections = set()
    errors = []

    for line_no, row in _iter_rows(headers, reader):
        if row is None:
            _add_error(errors, f"السطر {line_no}: عدد الأعمدة لا يطابق صف العناوين.")
            continue

        row_ok = True
        code = row["code"]
        number = row["section"]
        if not code:
            _add_error(errors, f"السطر {line_no}: رقم المادة (code) فارغ.")
            row_ok = False
        if not number:
            _add_error(errors, f"السطر {line_no}: رقم الشعبة (section) فارغ.")
            row_ok = False
        elif code and (code, number) in seen_sections:
            _add_error(errors, f"السطر {line_no}: الشعبة {number} للمادة {code} مكررة في الجدول.")
            row_ok = False

        credits = None
        if "credits" in row and row["credits"]:
            credits = _parse_int(row["credits"])
            if credits is None:
                _add_error(errors, f"السطر {line_no}: عدد الساعات (credits) غير صالح: {_short(row['credits'])!r}.")
                row_ok = False

        days_raw, start_raw, end_raw = row["days"], row["start"], row["end"]
        meetings = ()
        if days_raw or start_raw or end_raw:
            if not (days_raw and start_raw and end_raw):
                _add_error(errors, f"السطر {line_no}: يجب إدخال الأيام ووقت البداية والنهاية معاً أو تركها فارغة جميعاً.")
                row_ok = False
            else:
                parsed_days = []
                day_tokens = _split_list(days_raw)
                if not day_tokens:
                    _add_error(errors, f"السطر {line_no}: عمود الأيام (days) لا يحتوي على أيام صالحة: {days_raw!r}.")
                    row_ok = False
                for token in day_tokens:
                    day = _parse_day(token)
                    if day is None:
                        _add_error(errors, f"السطر {line_no}: يوم غير معروف في عمود الأيام: {token!r}.")
                        row_ok = False
                    elif day in parsed_days:
                        _add_error(errors, f"السطر {line_no}: يوم مكرر في نفس الشعبة: {token!r}.")
                        row_ok = False
                    else:
                        parsed_days.append(day)

                start = end = None
                try:
                    start = parse_time(start_raw)
                except ValueError:
                    _add_error(errors, f"السطر {line_no}: وقت البداية (start) غير صالح: {start_raw!r}.")
                    row_ok = False
                try:
                    end = parse_time(end_raw)
                except ValueError:
                    _add_error(errors, f"السطر {line_no}: وقت النهاية (end) غير صالح: {end_raw!r}.")
                    row_ok = False
                if start is not None and end is not None:
                    if start >= end:
                        _add_error(errors, f"السطر {line_no}: وقت البداية ({start_raw}) يجب أن يسبق وقت النهاية ({end_raw}).")
                        row_ok = False
                    elif parsed_days:
                        meetings = tuple(Meeting(day, start, end) for day in parsed_days)

        seats = None
        if "seats" in row and row["seats"]:
            seats = _parse_int(row["seats"])
            if seats is None:
                _add_error(errors, f"السطر {line_no}: عدد المقاعد (seats) غير صالح: {_short(row['seats'])!r}.")
                row_ok = False

        room = row.get("room", "")
        name = row.get("name", "")

        if row_ok:
            seen_sections.add((code, number))
            sections.append(Section(code, number, meetings, room, seats, name, credits))
            if name and code not in names:
                names[code] = name

    if errors:
        raise DataError(errors)
    if not sections:
        raise DataError("ملف الجدول الدراسي لا يحتوي على أي شعب.")
    return tuple(sections), names


def parse_timetable(source) -> tuple[Section, ...]:
    """Parse and validate a timetable CSV (str or bytes) into a tuple of Sections."""
    sections, _ = parse_timetable_with_names(source)
    return sections


def load_catalog(path) -> dict[str, Course]:
    """Read and validate a catalog CSV file from disk."""
    return parse_catalog(_read_bytes(path))


def load_timetable(path) -> tuple[Section, ...]:
    """Read and validate a timetable CSV file from disk."""
    return parse_timetable(_read_bytes(path))


def load_timetable_with_names(path) -> tuple[tuple[Section, ...], dict[str, str]]:
    """Read and validate a timetable CSV file from disk, returning (sections, {code: name})."""
    return parse_timetable_with_names(_read_bytes(path))
