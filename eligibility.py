"""Eligibility for individual courses. The solver checks the combined schedule."""
from collections import defaultdict
from dataclasses import dataclass

from models import Course
from plan_matcher import similar_name
from rules import check, finished_group, outside_major, passed


@dataclass(frozen=True)
class Reason:
    text: str
    article: int | None  # None for facts from the student's plan alone.


@dataclass(frozen=True)
class Decision:
    course: Course
    allowed: bool
    reasons: tuple[Reason, ...]


def decide(standing, catalog, timetable, timetable_names=None) -> dict[str, Decision]:
    """Return decisions keyed by catalog code.

    timetable_names maps code to the title printed in the timetable, including
    codes absent from the catalog (Section itself has no title).
    """
    offered = defaultdict(list)
    for section in timetable:
        offered[section.course_code].append(section)
    names = {code: catalog[code].name for code in offered if code in catalog}
    names.update(timetable_names or {})
    decisions = {}
    for code, course in catalog.items():
        blocks, notes = [], []
        if code in standing.in_progress:
            blocks.append(Reason("تدرس هذه المادة الآن حسب خطتك.", None))
        if outside_major(code, standing):
            blocks.append(Reason("المادة ليست في خطة تخصصك.", None))
        if done := finished_group(code, standing):
            blocks.append(Reason(f"أنهيت ساعات «{done.name}» في خطتك ({done.completed} من {done.hours})، فلا تحتاج مادة أخرى منها.", None))
        sections = offered.get(code, ())
        if not sections:
            blocks.append(Reason("المادة غير مطروحة بهذا الرقم هذا الفصل.", 8))
            for other in sorted(offered):
                if similar_name(course.name, names.get(other, "")):
                    notes.append(Reason(f"يوجد اسم مشابه في الجدول وهو {names[other]} ({other}). "
                                        "راجع التسجيل للتأكد من معادلة المادة.", 8))
        else:
            notes.append(Reason("المادة مطروحة في جدول هذا الفصل.", 8))
            unavailable = []
            usable = False
            for section in sections:
                problems = check((section,), standing, catalog, (section,))
                local = []
                for v in problems:
                    reason = Reason(v.message, v.article)
                    if v.rule in ("R1", "R6", "R7"):
                        blocks.append(reason)
                    elif v.rule == "R2":
                        notes.append(reason)
                    elif v.rule in ("R3", "R5"):
                        local.append(reason)
                unavailable.extend(local)
                usable |= not local
            if not usable:
                blocks.extend(unavailable)
            if course.max_others is not None:
                notes.append(Reason("تُسجَّل مع مادة أخرى واحدة على الأكثر، لذلك تناسب فصل التخرج." if course.max_others == 1 else f"أكبر عدد من المواد معها: {course.max_others}.", None))
            for needed in course.prerequisites:
                if needed in standing.in_progress and not passed(standing.grades.get(needed)):
                    notes.append(Reason(f"يشترط أن تنجح في المادة {needed} التي تدرسها الآن.", 6))
            grade = standing.grades.get(code)
            if not blocks and passed(grade):
                notes.append(Reason(f"يمكنك إعادتها لتحسين علامتك {grade} دون احتساب ساعاتها مرتين.", 12))
        decisions[code] = Decision(course, not blocks, tuple(dict.fromkeys(blocks + notes)))
    return decisions
