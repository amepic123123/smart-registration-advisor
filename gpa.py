"""Cumulative GPA, completed hours, and academic standing from a student's plan."""
from dataclasses import replace
from decimal import Decimal, ROUND_HALF_UP

from models import Standing
from rules import passed

# Article 15: grade points. Its scale ends at A, so an A+ printed on a plan counts as A.
GRADE_POINTS = {
    "A+": 4.0,
    "A": 4.0,
    "A-": 3.7,
    "B+": 3.3,
    "B": 3.0,
    "B-": 2.7,
    "C+": 2.3,
    "C": 2.0,
    "C-": 1.7,
    "D+": 1.3,
    "D": 1.0,
    "F": 0.0,
}
# The Hashemite University's own scale (regulation 3 of 2023), used by the plans it prints.
UNIVERSITY_POINTS = {
    "A+": 4.0, "A": 3.75, "A-": 3.5, "B+": 3.25, "B": 3.0, "B-": 2.75,
    "C+": 2.5, "C": 2.25, "C-": 2.0, "D+": 1.75, "D": 1.5, "F": 0.0,
}
# Articles 13, 14, 15: W, I and P do not enter the GPA.
NO_GPA_GRADES = frozenset({"W", "I", "P"})
# Articles 13, 14: W and I are not final grades, so they never erase an earlier final mark.
NON_FINAL_GRADES = frozenset({"W", "I"})
VALID_GRADES = frozenset(GRADE_POINTS) | NO_GPA_GRADES
FINAL_GRADES = VALID_GRADES - NON_FINAL_GRADES
# Articles 6, 15: D or higher passes; P passes without GPA points; F, W and I do not pass.
PASSING_GRADES = frozenset(g for g in GRADE_POINTS if g != "F") | frozenset({"P"})

PROBATION_GPA = 2.0  # Article 5
OVERLOAD_GPA = 3.0  # Article 4
GRADUATION_HOURS = 132  # Article 17


def _check_grade(grade):
    if not isinstance(grade, str) or grade not in VALID_GRADES:
        raise ValueError(f"unknown grade: {grade!r}")
    return grade


def grade_points(grade):
    """Return Article 15 grade points, or None for W, I and P. Unknown grades raise ValueError."""
    return GRADE_POINTS.get(_check_grade(grade))


def _row_hours(row, catalog):
    hours = row.hours
    if hours is None and catalog is not None and row.code in catalog:
        hours = catalog[row.code].hours
    if hours is not None and (type(hours) is not int or hours < 0):
        raise ValueError(f"bad hours for {row.code}: {hours!r}")
    return hours


def _resolve(rows, catalog=None):
    """Apply Article 12 repeats in plan order: latest final mark wins; in-progress counts in neither.

    A mark on an in-progress row is the earlier attempt, and it counts until the new one is final."""
    final_grades = {}
    other_grades = {}
    hours_by_code = {}
    in_progress = set()

    for row in rows:
        hours = _row_hours(row, catalog)
        if row.in_progress:
            in_progress.add(row.code)

        if "grade" in row.unclear or row.grade is None:
            continue

        grade = _check_grade(row.grade)
        if hours is not None:
            hours_by_code[row.code] = hours
        if not row.in_progress:
            in_progress.discard(row.code)
        if grade in FINAL_GRADES:
            final_grades[row.code] = grade
        else:
            other_grades[row.code] = grade

    grades = {**other_grades, **final_grades}
    return grades, hours_by_code, frozenset(in_progress)


def resolve_repeats(rows):
    """Return (grades, in_progress) after applying the Article 12 repeat rule."""
    grades, _, in_progress = _resolve(rows)
    return grades, in_progress


def scale_for(plan, rows, catalog=None):
    """The guide's scale, unless only the university's own scale gives the average printed on the plan."""
    def gives(points):
        gpa = standing(rows, catalog, points=points).gpa
        return gpa is not None and round(gpa, 2) == plan.printed_gpa
    return UNIVERSITY_POINTS if not gives(GRADE_POINTS) and gives(UNIVERSITY_POINTS) else GRADE_POINTS


def standing(rows, catalog=None, graduation_hours=None, points=GRADE_POINTS):
    """Build a Standing (grades, GPA, probation, in-progress, completed hours) from plan rows."""
    if graduation_hours is not None and (type(graduation_hours) is not int or graduation_hours < 0):
        raise ValueError(f"bad graduation_hours: {graduation_hours!r}")

    grades, hours_by_code, in_progress = _resolve(rows, catalog)
    total_points = Decimal("0")
    gpa_hours = 0
    completed_hours = 0

    for code, grade in grades.items():
        counts_gpa = grade in GRADE_POINTS
        counts_completed = grade in PASSING_GRADES
        if not (counts_gpa or counts_completed):
            continue
        if code not in hours_by_code:
            raise ValueError(f"missing hours for {code}")
        hours = hours_by_code[code]
        if counts_gpa:
            total_points += Decimal(str(points[grade])) * hours
            gpa_hours += hours
        if counts_completed:
            completed_hours += hours

    gpa = exact = None
    if gpa_hours > 0:
        exact = total_points / Decimal(gpa_hours)
        gpa = float(exact.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        if any(exact < limit <= gpa for limit in (PROBATION_GPA, OVERLOAD_GPA)):
            gpa = float(exact)  # rounding up must not lift a student over a limit

    hours_to_graduate = None if graduation_hours is None else max(0, graduation_hours - completed_hours)
    return Standing(
        grades=grades,
        gpa=gpa,
        on_probation=exact is not None and exact < PROBATION_GPA,
        in_progress=in_progress,
        completed_hours=completed_hours,
        hours_to_graduate=hours_to_graduate,
    )


def counted_groups(plan):
    """The parts of the plan with their finished hours: the printed number, or what the courses add up to if that is more.
    The report counts the courses being taken now as well."""
    hours = {r.code: r.hours or 0 for r in plan.rows if passed(r.grade) or r.in_progress}
    return tuple(replace(g, completed=max(g.completed, sum(hours.get(code, 0) for code in set(g.codes)))) for g in plan.groups)
