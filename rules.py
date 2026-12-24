"""The nine schedule rules. Every schedule passes check() before a student sees it."""
from itertools import combinations

from models import Violation

HARD = 4  # difficulty 4 or 5
MIN_HOURS, MAX_HOURS, PROBATION_HOURS, OVERLOAD_HOURS, OVERLOAD_GPA = 12, 18, 12, 21, 3.0


GRADES = ("F", "D", "D+", "C-", "C", "C+", "B-", "B", "B+", "A-", "A", "A+")  # article 15, lowest first


def passed(grade):
    if grade in (None, "W", "I"):
        return False
    return grade == "P" or GRADES.index(grade) >= GRADES.index("D")  # an unknown grade raises ValueError


def can_repeat(grade):
    return not passed(grade) or grade != "P" and GRADES.index(grade) < GRADES.index("C")


def on_probation(standing):
    return standing.on_probation or standing.gpa is not None and standing.gpa < 2.0  # article 5


def meetings_clash(x, y):
    return x.day == y.day and x.start < y.end and y.start < x.end


def prerequisites(sections, standing, catalog, **_):
    # A prerequisite in progress is allowed on condition of passing; eligibility.py tells the student.
    for s in sections:
        needed = catalog[s.course_code].min_completed_hours
        if standing.completed_hours < needed:
            yield Violation("R1", 6, (s.course_code,), f"المادة {s.course_code} تتطلب إنهاء {needed} ساعة معتمدة، وأنهيت {standing.completed_hours}")
        for code in catalog[s.course_code].prerequisites:
            if not passed(standing.grades.get(code)) and code not in standing.in_progress:
                yield Violation("R1", 6, (s.course_code, code), f"المادة {s.course_code} تتطلب النجاح في {code} أولاً")


def corequisites(sections, standing, catalog, **_):
    chosen = {s.course_code for s in sections}
    for s in sections:
        for code in catalog[s.course_code].corequisites:
            if code not in chosen and not passed(standing.grades.get(code)):
                yield Violation("R2", 7, (s.course_code, code), f"المادة {s.course_code} تحتاج {code} قبلها أو معها")


def conflicts(sections, **_):
    lectures = [(s.course_code, m) for s in sections for m in s.meetings]
    pairs = dict.fromkeys((a, b) for (a, x), (b, y) in combinations(lectures, 2) if meetings_clash(x, y))
    for a, b in pairs:
        yield Violation("R3", 9, (a, b), f"تعارض في الوقت بين {a} و{b}")


def hour_limit(standing, advisor_approved=False):
    if on_probation(standing):
        return PROBATION_HOURS
    if advisor_approved is True and standing.gpa is not None and standing.gpa >= OVERLOAD_GPA:
        return OVERLOAD_HOURS
    return MAX_HOURS


def credit_hours(sections, standing, catalog, advisor_approved, **_):
    hours, limit = sum(catalog[s.course_code].hours for s in sections), hour_limit(standing, advisor_approved)
    codes = tuple(s.course_code for s in sections)
    new = sum(catalog[s.course_code].hours for s in sections if not passed(standing.grades.get(s.course_code)))  # a retake adds no hours
    graduating = standing.hours_to_graduate is not None and new >= standing.hours_to_graduate  # article 3
    if hours < MIN_HOURS and not graduating:
        yield Violation("R4", 3, codes, f"مجموع الساعات {hours} أقل من الحد الأدنى {MIN_HOURS}")
    if hours > limit:
        article = 5 if on_probation(standing) else 4
        yield Violation("R4", article, codes, f"مجموع الساعات {hours} أكثر من الحد المسموح لك {limit}")


def seats(sections, **_):
    for s in sections:
        if s.seats is not None and s.seats <= 0:
            yield Violation("R5", 10, (s.course_code,), f"الشعبة {s.number} من {s.course_code} ممتلئة")


def repeats(sections, standing, **_):
    for s in sections:
        grade = standing.grades.get(s.course_code)
        if not can_repeat(grade):
            yield Violation("R7", 12, (s.course_code,), f"نجحت في {s.course_code} بتقدير {grade}، ولا يجوز إعادة مادة نجحت فيها بتقدير C أو أعلى")


def one_section(sections, **_):
    codes = [s.course_code for s in sections]
    for code in sorted({c for c in codes if codes.count(c) > 1}):
        yield Violation("R8", 10, (code,), f"أكثر من شعبة للمادة {code}")


def outside_major(code, standing):
    return standing.major is not None and code not in standing.major


def finished_group(code, standing):
    """The finished part of the plan this untaken course belongs to, or None when it can still count."""
    groups = [g for g in standing.groups if code in g.codes]
    if groups and standing.grades.get(code) in (None, "W", "I") and all(g.completed >= g.hours for g in groups):
        return groups[0]


def beyond_groups(codes, standing, catalog):
    """Does one of these courses add nothing to the plan, because the others already fill its parts?"""
    for code in codes:
        groups = [g for g in standing.groups if code in g.codes]
        if (groups and standing.grades.get(code) in (None, "W", "I")  # a retake improves the average instead
                and not any(code in catalog[c].corequisites for c in codes)  # a lab goes with its lecture
                and all(g.completed + sum(catalog[c].hours for c in codes if c != code and c in g.codes
                                          and not passed(standing.grades.get(c))) >= g.hours for g in groups)):
            return True
    return False


def hard_courses(sections, standing, catalog, **_):
    hard = tuple(sorted({s.course_code for s in sections if (catalog[s.course_code].difficulty or 0) >= HARD}))
    limit = 1 if on_probation(standing) else 2
    if len(hard) > limit:
        yield Violation("R9", 11, hard, f"عدد المواد الصعبة {len(hard)} والحد المسموح لك {limit}")


def training_load(sections, catalog, **_):
    codes = {s.course_code for s in sections}
    for code in sorted(codes):
        most = catalog[code].max_others
        if most is not None and len(codes) - 1 > most:
            yield Violation("TRAINING", None, (code,), f"المادة {code} لا تُسجَّل مع أكثر من {most} من المواد الأخرى")


RULES = (prerequisites, corequisites, conflicts, credit_hours, seats, repeats, one_section, hard_courses, training_load)


def check(sections, standing, catalog, timetable, advisor_approved=False):
    """Return every broken rule, or an empty list when the schedule is allowed."""
    sections, real = tuple(sections), set(timetable)
    # R6 first: a section that is not in the timetable, or not in the catalog, is not checked further.
    broken = [Violation("R6", 8, (s.course_code,), f"الشعبة {s.number} من {s.course_code} غير مطروحة هذا الفصل")
              for s in sections if s not in real or s.course_code not in catalog]
    known = [s for s in sections if s.course_code in catalog]
    for rule in RULES:
        broken += rule(sections=known, standing=standing, catalog=catalog, advisor_approved=advisor_approved)
    return broken
