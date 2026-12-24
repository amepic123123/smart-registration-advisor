"""What failing or postponing one course does to the courses after it. Plain code only."""
from dataclasses import dataclass

from eligibility import Reason
from models import Course
from rules import finished_group, outside_major, passed


@dataclass(frozen=True)
class Delay:
    course: Course
    step: int  # 0 = moves together with the course, 1 = the term after passing it, 2 = one more term, ...
    reason: Reason


def delays(code, failed, standing, catalog) -> tuple[Delay, ...]:
    """Every remaining course that has to wait for `code`, nearest first."""
    found = {}

    def waits(course):
        for needed in course.prerequisites:
            if needed == code or needed in found:
                step = found[needed].step + 1 if needed in found else 1
                yield Delay(course, step, Reason(f"تشترط أن تنجح في {needed} أولاً.", 6))
        for partner in course.corequisites:
            # Failing one course of a pair leaves the other passed, so only postponing moves both.
            if partner in found or partner == code and not failed:
                step = found[partner].step if partner in found else 0
                yield Delay(course, step, Reason(f"تُسجَّل مع {partner} أو بعد النجاح فيها.", 7))
        if standing.completed_hours < course.min_completed_hours <= standing.completed_hours + catalog[code].hours:
            yield Delay(course, 1, Reason(f"تشترط إنهاء {course.min_completed_hours} ساعة معتمدة، ولن تصلها دون ساعات هذه المادة.", 6))

    remaining = [c for c in catalog.values()
                 if c.code != code and c.code not in standing.in_progress and not passed(standing.grades.get(c.code))
                 and not finished_group(c.code, standing) and not outside_major(c.code, standing)]
    for _ in remaining:  # each round settles at least one more course, and a circular catalog cannot loop forever
        before = dict(found)
        for course in remaining:
            worst = max(waits(course), key=lambda d: d.step, default=None)
            if worst:
                found[course.code] = worst
        if found == before:
            break
    order = list(catalog)
    return tuple(sorted(found.values(), key=lambda d: (d.step, order.index(d.course.code))))
