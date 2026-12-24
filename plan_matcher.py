"""Reconcile plan rows without changing the student's original readings."""
import re
import unicodedata
from dataclasses import dataclass, replace
from difflib import SequenceMatcher

from models import Course, PlanRow
from rules import GRADES, passed

_MARKS = GRADES + ("W", "I", "P")
_EMPTY = "بلا علامة"
_OUTSIDE = "خارج الدليل"
_CONFIRM = "تأكيد"
_LABEL = {"code": "رقم المادة", "name": "اسم المادة", "hours": "عدد الساعات",
          "term": "الفصل وترتيب المحاولة", "in_progress": "هل تدرسها الآن؟"}
_FOLD = str.maketrans("أإآٱةى٠١٢٣٤٥٦٧٨٩", "ااااهي0123456789", "ـ")


@dataclass(frozen=True)
class Question:
    row_index: int
    field: str
    text: str
    options: tuple[str, ...] = ()


@dataclass(frozen=True)
class Match:
    row: PlanRow
    course: Course | None
    questions: tuple[Question, ...]
    choices: tuple[Course, ...] = ()


def _key(text):
    text = unicodedata.normalize("NFKC", text).casefold().translate(_FOLD)
    return "".join(c for c in text if c.isalnum())


def _words(text):
    """The words of a name without "ال", so "رياضيات متقطعة" and "الرياضيات المتقطعة" agree."""
    return {re.sub("^(و?)ال(?=..)", r"\1", w) for part in re.split(r"[\s/()-]+", text) if (w := _key(part))}


def _same_words(a, b):
    """One name holds every word of the other. A long word may differ by one letter, a number never."""
    a, b = sorted((_words(a), _words(b)), key=len)
    return bool(a) and all(w in b or len(w) >= 5 and any(_near(w, other) for other in b) for w in a)


def _most_words(a, b):
    """More than half of the longer name is shared, as in "أساسيات هندسة البرمجيات" and "مبادئ هندسة البرمجيات"."""
    a, b = ({w for w in _words(x) if len(w) > 2 or w.isdecimal()} for x in (a, b))
    levels = [{w for w in x if w.isdecimal()} for x in (a, b)]
    return not (all(levels) and levels[0] != levels[1]) and 2 * len(a & b) > max(len(a - levels[0]), len(b - levels[1]))


def _code(text):
    # Punctuation can be meaningful in an identifier. Never discard a damaged digit.
    return text.strip().casefold().translate(_FOLD)


def similar_name(a, b):
    """Different course levels are not aliases, even with identical words."""
    a, b = _key(a), _key(b)
    if not a or not b or re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return False
    return (a == b or (min(len(a), len(b)) >= 5 and _near(a, b))
            or SequenceMatcher(None, a, b).ratio() >= .9)


def _near(a, b):
    """At most one substitution, insertion or deletion."""
    if len(a) > len(b):
        a, b = b, a
    if not a or len(b) - len(a) > 1:
        return False
    i = next((i for i, c in enumerate(a) if c != b[i]), len(a))
    if len(a) == len(b):
        return a[i+1:] == b[i+1:]
    return a[i:] == b[i+1:]


def _questions(index, row, course=None):
    fields = dict.fromkeys(row.unclear)
    for key in ("code", "name"):
        if not _key(getattr(row, key)):
            fields[key] = None
    if type(row.hours) is not int or not 0 <= row.hours <= 6 or (course and row.hours != course.hours):
        fields["hours"] = None
    if row.grade is not None and row.grade not in _MARKS:
        fields["grade"] = None
    for field in fields:
        if field == "grade":
            yield Question(index, field, "ما العلامة الصحيحة؟ العلامات المعتمدة هي " + "، ".join(_MARKS),
                           _MARKS + (_EMPTY,))
        elif field == "hours" and course:
            yield Question(index, field, f"في الدليل {course.hours} ساعات لمادة {course.name}. تأكد من عدد الساعات.",
                           (str(course.hours),))
        elif field == "in_progress":
            yield Question(index, field, _LABEL[field], ("نعم", "لا"))
        elif field in ("code", "name", "hours"):
            yield Question(index, field, f"ما {_LABEL[field]} الصحيح؟")
        else:
            yield Question(index, field, f"راجع {_LABEL.get(field, 'هذا الحقل')} في خطتك ثم أكّد صحته.", (_CONFIRM,))


def use_known_numbers(plan, catalog, offered):
    """An older plan prints a course's old number, with the new one under "مك". Keep whichever number we know."""
    others, renamed, rows = {}, {}, []
    for printed, other in plan.equivalents:
        others.setdefault(printed, []).append(other)
    # The pairs show how a whole series was renumbered: 151001250 to 1910011250 also explains 151001431.
    series = sorted({(a[:-3], b[:-3]) for a, b in plan.equivalents if a[-3:] == b[-3:]})
    for row in plan.rows:
        if row.code not in catalog and row.code not in others:
            others[row.code] = [n for old, new in series if row.code[:-3] == old and (n := new + row.code[-3:]) in catalog
                                and catalog[n].hours == row.hours
                                and any(len(w) > 3 for w in _words(row.name) & _words(catalog[n].name))]
    for row in plan.rows:
        numbers = (row.code, *others.get(row.code, ()))
        known = [n for n in numbers if n in catalog]
        code = next((n for n in known if _same_words(row.name, catalog[n].name)), None) or next((n for n in (*known, *numbers) if n in catalog or n in offered), row.code)
        if code != row.code:
            renamed[row.code] = code
            row = replace(row, code=code, name=catalog[code].name if code in catalog else row.name)
        rows.append(row)
    groups = tuple(replace(g, codes=tuple(renamed.get(c, c) for c in g.codes)) for g in plan.groups)
    return replace(plan, rows=tuple(rows), groups=groups)


def trust_marks(plan):
    """A PDF with two majors lists a course twice: passed in one, "studying now" in the other. The pass is the truth."""
    done = {row.code for row in plan.rows if row.grade in (*GRADES, "P") and passed(row.grade) and not row.in_progress and not row.unclear}
    return replace(plan, rows=tuple(replace(row, in_progress=False) if row.in_progress and row.grade is None and row.code in done
                                    else row for row in plan.rows))


def match(rows, catalog) -> tuple[Match, ...]:
    """One result per input row. A suggestion with questions is not confirmed."""
    results = []
    for i, row in enumerate(rows):
        if row.grade is None and not row.in_progress and not row.unclear:
            results.append(Match(row, None, ()))  # not taken yet, so nothing in it can change the result
            continue
        code, name = _code(row.code), _key(row.name)
        by_code = [c for c in catalog.values() if code and _code(c.code) == code]
        by_name = [c for c in catalog.values() if name and _key(c.name) == name]
        if len(by_code) == 1 and by_code[0] not in by_name and by_code[0].hours == row.hours and not {"code", "name"} & set(row.unclear):
            # When another course has this very name, only an equal set of words settles it.
            if (_words(row.name) == _words(by_code[0].name) if by_name else _same_words(row.name, by_code[0].name) or _most_words(row.name, by_code[0].name)):  # same number and hours, and only the wording differs
                row, by_name = replace(row, name=by_code[0].name), by_code
        common = [c for c in by_code if c in by_name]
        choices = tuple(by_code + [c for c in by_name if c not in by_code])
        course = common[0] if len(common) == 1 else None
        questions = []
        # Read clearly and unlike anything in the catalog: it counts in the average and is never suggested.
        outside = (not choices and code.isdecimal() and name and not {"code", "name"} & set(row.unclear)
                   and not any(similar_name(row.name, c.name) or _near(_code(c.code), code) and _same_words(row.name, c.name)
                               and len(_words(row.name)) <= len(_words(c.name))  # an extra word names another course
                               for c in catalog.values()))
        if not course and not outside:
            near = [c for c in choices if _near(_code(c.code), code) and _near(_key(c.name), name)]
            if len(near) > 1:
                near = [c for c in near if c.hours == row.hours]
            if len(near) == 1 and not (by_code and by_name):
                course = near[0]
            if choices:
                labels = "، ".join(f"{c.name} ({c.code}، {c.hours} ساعات)" for c in choices)
                prompt = f"رقم المادة واسمها لا يتطابقان. أي مادة تقصد؟ {labels}"
            else:
                prompt = "لم نجد الرقم أو الاسم في دليل المواد. هل هذه المادة خارج الدليل؟"
            options = tuple(c.code for c in choices) + (() if by_code else (_OUTSIDE,))
            questions.append(Question(i, "course", prompt, options))
        fixed = course if common or len(choices) == 1 and by_code else None
        # A number and a name that both equal the same catalog course confirm each other, however blurred the photo.
        settled = {"course", "code", "name"} if common else {"course"}
        questions.extend(q for q in _questions(i, row, fixed) if q.field not in settled)
        if (not common and any(c.hours != row.hours for c in choices)
                and not any(q.field == "hours" for q in questions)):
            questions.append(Question(i, "hours", "كم ساعة للمادة التي اخترتها؟"))
        if common:
            row = replace(row, code=common[0].code)  # rules compare exact codes, so "tst1" must not hide a pass in "TST1"
        results.append(Match(row, course, tuple(questions), choices))
    return tuple(results)


def apply_answers(rows, answers) -> tuple[PlanRow, ...]:
    """Pass match() results to check course choices, or raw PlanRows for field-only edits.
    Answers map (zero-based row index, field) to a displayed option or entered value.
    Omitted answers stay unclear. Invalid or unrequested answers raise ValueError.
    """
    pending = dict(answers)
    updated = []
    for i, item in enumerate(rows):
        row = item.row if isinstance(item, Match) else item
        course = item.course if isinstance(item, Match) else None
        questions = item.questions if isinstance(item, Match) else _questions(i, row)
        missing, edits = [], {}
        for q in questions:
            if q.row_index != i or (q.field == "course" and not isinstance(item, Match)):
                raise ValueError("راجع ترتيب المواد وطابقها مع الدليل أولاً.")
            key = (i, q.field)
            if key not in pending:
                missing.append(q.field)
                continue
            value = pending.pop(key)
            if q.field == "hours" and type(value) is int:
                value = str(value)
            if not isinstance(value, str) or not value.strip() or (q.options and value not in q.options):
                raise ValueError("إجابة غير صالحة.")
            if q.field == "course":
                course = next((c for c in item.choices if c.code == value), None)
                if course:
                    for field, compare in (("code", _code), ("name", _key)):
                        if compare(getattr(row, field)) != compare(getattr(course, field)):
                            edits[field] = getattr(course, field)
            elif q.field == "grade":
                edits["grade"] = None if value == _EMPTY else value
            elif q.field == "hours":
                if not re.fullmatch("[0-6]", value):
                    raise ValueError("عدد الساعات غير صالح.")
                edits["hours"] = int(value)
            elif q.field == "in_progress":
                edits["in_progress"] = value == "نعم"
            elif q.field in ("code", "name"):
                if not _key(value) or len(value) > 200:
                    raise ValueError("راجع اسم المادة ورقمها.")
                edits[q.field] = value.strip()
        result = replace(row, **edits, unclear=tuple(missing))
        if course and "course" not in missing:
            if _code(result.code) != _code(course.code) or _key(result.name) != _key(course.name):
                raise ValueError("الإجابة لا تطابق المادة المختارة.")
            if result.hours != course.hours and "hours" not in missing:
                raise ValueError("عدد الساعات لا يطابق المادة المختارة.")
            result = replace(result, code=course.code)  # rules compare exact codes
        updated.append(result)
    if pending:
        raise ValueError("إجابة لا تخص أي سؤال.")
    return tuple(updated)
