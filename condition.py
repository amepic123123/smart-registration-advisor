"""Deterministic 4-year academic condition and catch-up engine. Zero AI calls."""
import json
from collections import defaultdict, deque
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from rules import passed

ADVISORY_PATH = Path(__file__).parent / "data" / "advisory_plans.json"
YEAR_LABELS = {
    1: "السنة الأولى",
    2: "السنة الثانية",
    3: "السنة الثالثة",
    4: "السنة الرابعة",
}
_YEAR_FOUNDATIONS = {
    "cs": frozenset({"1910011100", "1910011110", "110101152"}),
    "se": frozenset({"1910011100", "1910011110", "110101152"}),
    "cis": frozenset({"1910011100", "1910011110", "110101152"}),
}


@dataclass(frozen=True)
class AdvisoryCourseStatus:
    code: str
    name: str
    hours: int
    year: int
    state: str  # "taken" | "in_progress" | "untaken"
    grade: str | None
    unlocks_count: int
    offered_now: bool
    can_take_now: bool
    schedule_code: str = ""  # matching code in active catalog/timetable for schedule builder


@dataclass(frozen=True)
class YearSummary:
    year: int
    label: str
    target_hours: int
    elective_hours: int
    elective_note: str
    taken: tuple[AdvisoryCourseStatus, ...]
    in_progress: tuple[AdvisoryCourseStatus, ...]
    untaken: tuple[AdvisoryCourseStatus, ...]
    compulsory_hours_done: int
    compulsory_hours_total: int


@dataclass(frozen=True)
class ConditionReport:
    major_key: str  # "cs" | "se" | "cis" | "catalog"
    major_name: str
    auto_detected: bool
    available_majors: tuple[tuple[str, str], ...]
    completed_hours: int
    in_progress_hours: int
    graduation_hours: int
    student_year: int
    student_year_label: str
    verdict: str  # "ahead" | "on_track" | "slightly_late" | "late"
    verdict_title: str
    verdict_detail: str
    overdue_courses: tuple[AdvisoryCourseStatus, ...]
    current_year_remaining: tuple[AdvisoryCourseStatus, ...]
    priority_courses: tuple[AdvisoryCourseStatus, ...]
    years: tuple[YearSummary, ...]


def classify_year(completed_hours: int) -> int:
    """Map completed credit hours (0-33, 33-66, 66-99, 99-132) to academic year 1..4."""
    return min(4, max(1, max(0, completed_hours) // 33 + 1))


@lru_cache(1)
def load_advisory_plans(path: Path = ADVISORY_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _equivalence_map(aliases, extra_pairs=()):
    """Build code -> frozenset of all transitively equivalent codes."""
    graph = defaultdict(set)
    for pair in (*aliases, *extra_pairs):
        codes = [c for c in pair if c]
        for a in codes:
            for b in codes:
                if a != b:
                    graph[a].add(b)
    clusters = {}
    for code in list(graph):
        if code in clusters:
            continue
        seen = set()
        queue = deque([code])
        while queue:
            cur = queue.popleft()
            if cur in seen:
                continue
            seen.add(cur)
            queue.extend(graph[cur] - seen)
        frozen = frozenset(seen)
        for member in frozen:
            clusters[member] = frozen
    return clusters


def _major_code_sets(advisory):
    sets = {}
    for key, info in advisory["majors"].items():
        compulsory = {c["code"] for yr in info["years"].values() for c in yr["courses"]}
        electives = set(info.get("elective_codes", ()))
        sets[key] = compulsory | electives
    return sets


def _catalog_has_years(catalog) -> bool:
    return any(not c.plan_only and c.year in (1, 2, 3, 4) for c in catalog.values())


def detect_major(plan_codes, catalog, requested_major=None, advisory=None, equivalents=()):
    """Return (major_key, auto_detected) for CS, SE, CIS, or catalog-year fallback."""
    advisory = advisory or load_advisory_plans()
    majors = advisory["majors"]
    has_catalog_years = _catalog_has_years(catalog)

    if requested_major in majors:
        return requested_major, False
    if requested_major == "catalog" and has_catalog_years:
        return "catalog", False

    raw_codes = frozenset(c for c in plan_codes if c)
    equiv = _equivalence_map(advisory.get("aliases", ()), equivalents)
    expanded = set(raw_codes)
    for c in raw_codes:
        expanded.update(equiv.get(c, (c,)))

    major_sets = _major_code_sets(advisory)
    # Codes unique to a single IT major give the strongest signal.
    counts_by_code = defaultdict(int)
    for codes in major_sets.values():
        for code in codes:
            counts_by_code[code] += 1

    scores = {}
    for key, codes in major_sets.items():
        exclusive = {c for c in codes if counts_by_code[c] == 1}
        raw_exclusive = len(raw_codes & exclusive)
        expanded_exclusive = len(expanded & exclusive)
        overlap = len(expanded & codes)
        scores[key] = (raw_exclusive * 5 + expanded_exclusive * 3 + overlap, raw_exclusive, overlap)

    best_score = max(scores.values())[0]
    if best_score == 0:
        if has_catalog_years:
            return "catalog", True
        return "cs", True

    # Deterministic tie-break: cs -> se -> cis
    best_key = max(("cs", "se", "cis"), key=lambda k: scores[k])
    return best_key, True


def _catalog_major_spec(catalog) -> dict:
    by_year = {str(y): [] for y in range(1, 5)}
    for course in sorted(catalog.values(), key=lambda c: c.code):
        if not course.plan_only and course.year in (1, 2, 3, 4):
            by_year[str(course.year)].append({"code": course.code, "name": course.name, "hours": course.hours})
    years = {}
    total_hours = 0
    for y in ("1", "2", "3", "4"):
        items = by_year[y]
        hrs = sum(item["hours"] for item in items)
        total_hours += hrs
        years[y] = {"target_hours": hrs, "elective_hours": 0, "elective_note": "", "courses": items}
    return {"name": "خطة دليل المواد", "total_hours": max(132, total_hours), "elective_codes": [], "years": years}


def _unlock_counts(major_codes, prereq_catalog, equiv):
    """Count transitive downstream major courses unlocked by each advisory course."""
    # Map every equivalent code to the canonical advisory code in this major.
    to_major = {}
    for code in major_codes:
        for alias in equiv.get(code, (code,)):
            to_major[alias] = code

    reverse = defaultdict(set)
    for course in prereq_catalog.values():
        target = to_major.get(course.code, course.code)
        for pre in course.prerequisites:
            src = to_major.get(pre, pre)
            if src != target:
                reverse[src].add(target)

    counts = {}
    for code in major_codes:
        seen = set()
        queue = deque(reverse.get(code, ()))
        while queue:
            nxt = queue.popleft()
            if nxt in seen or nxt == code:
                continue
            seen.add(nxt)
            queue.extend(reverse.get(nxt, ()))
        counts[code] = sum(1 for c in seen if c in major_codes)
    return counts


def _in_progress_hours(standing, plan_rows, catalog, advisory_hours):
    row_hours = {r.code: r.hours for r in plan_rows if r.hours is not None}
    total = 0
    for code in standing.in_progress:
        if passed(standing.grades.get(code)):
            continue
        if code in catalog:
            total += catalog[code].hours
        elif code in row_hours:
            total += row_hours[code]
        elif code in advisory_hours:
            total += advisory_hours[code]
    return total


def evaluate_condition(
    plan,
    standing,
    catalog,
    timetable,
    decisions=None,
    *,
    requested_major=None,
    prereq_catalog=None,
    advisory=None,
) -> ConditionReport:
    """Evaluate a student's academic year, condition verdict, overdue courses, and 4-year breakdown."""
    advisory = advisory or load_advisory_plans()
    decisions = decisions or {}
    equivalents = getattr(plan, "equivalents", ()) if plan is not None else ()
    plan_rows = getattr(plan, "rows", ()) if plan is not None else ()

    plan_codes = {r.code for r in plan_rows} | set(standing.grades) | set(standing.in_progress)
    major_key, auto_detected = detect_major(
        plan_codes, catalog, requested_major=requested_major, advisory=advisory, equivalents=equivalents
    )

    available = [(k, info["name"]) for k, info in advisory["majors"].items()]
    if _catalog_has_years(catalog) and major_key == "catalog":
        available.append(("catalog", "خطة دليل المواد"))

    spec = _catalog_major_spec(catalog) if major_key == "catalog" else advisory["majors"][major_key]
    equiv = _equivalence_map(advisory.get("aliases", ()), equivalents)

    all_compulsory = [c for y in ("1", "2", "3", "4") for c in spec["years"][y]["courses"]]
    major_codes = {c["code"] for c in all_compulsory}
    advisory_hours = {c["code"]: c["hours"] for c in all_compulsory}

    merged_prereqs = {**(prereq_catalog or {}), **catalog}
    unlocks = _unlock_counts(major_codes, merged_prereqs, equiv)
    offered_codes = {s.course_code for s in timetable}

    completed_hours = standing.completed_hours
    in_progress_hours = _in_progress_hours(standing, plan_rows, catalog, advisory_hours)
    graduation_hours = spec.get("total_hours") or advisory.get("graduation_hours", 132)
    student_year = classify_year(completed_hours)

    year_summaries = []
    overdue = []
    current_remaining = []
    higher_year_taken = 0

    for yr_num in range(1, 5):
        yr_spec = spec["years"][str(yr_num)]
        taken_list, ip_list, untaken_list = [], [], []
        done_hours = 0
        total_comp_hours = 0

        for entry in yr_spec["courses"]:
            code = entry["code"]
            hours = entry["hours"]
            total_comp_hours += hours
            group = equiv.get(code, frozenset({code}))

            # Prefer the active catalog title if the course exists there, else advisory title.
            name = catalog[code].name if code in catalog else entry["name"]
            matched_grade = None
            state = "untaken"
            for candidate in (code, *(sorted(group - {code}))):
                grade = standing.grades.get(candidate)
                if passed(grade):
                    state = "taken"
                    matched_grade = grade
                    break
            if state == "untaken" and any(c in standing.in_progress for c in group):
                state = "in_progress"

            # Check timetable offering & eligibility across equivalent codes.
            ordered_group = (code, *(sorted(group - {code})))
            offered_code = next((c for c in ordered_group if c in offered_codes), None)
            eligible_code = next((c for c in ordered_group if c in decisions and decisions[c].allowed), None)
            offered_now = offered_code is not None
            can_take_now = eligible_code is not None
            schedule_code = eligible_code or offered_code or code

            status_item = AdvisoryCourseStatus(
                code=code,
                name=name,
                hours=hours,
                year=yr_num,
                state=state,
                grade=matched_grade,
                unlocks_count=unlocks.get(code, 0),
                offered_now=offered_now,
                can_take_now=can_take_now,
                schedule_code=schedule_code,
            )

            if state == "taken":
                taken_list.append(status_item)
                done_hours += hours
                if yr_num > student_year:
                    higher_year_taken += 1
            elif state == "in_progress":
                ip_list.append(status_item)
            else:
                untaken_list.append(status_item)
                if yr_num < student_year:
                    overdue.append(status_item)
                elif yr_num == student_year:
                    current_remaining.append(status_item)

        year_summaries.append(YearSummary(
            year=yr_num,
            label=YEAR_LABELS[yr_num],
            target_hours=yr_spec["target_hours"],
            elective_hours=yr_spec.get("elective_hours", 0),
            elective_note=yr_spec.get("elective_note", ""),
            taken=tuple(taken_list),
            in_progress=tuple(ip_list),
            untaken=tuple(untaken_list),
            compulsory_hours_done=done_hours,
            compulsory_hours_total=total_comp_hours,
        ))

    overdue.sort(key=lambda c: (c.year, not c.can_take_now, -c.unlocks_count, not c.offered_now, c.code))
    current_remaining.sort(key=lambda c: (not c.can_take_now, -c.unlocks_count, not c.offered_now, c.code))

    priority = sorted(
        (*overdue, *current_remaining),
        key=lambda c: (c.year >= student_year, c.year, not c.can_take_now, -c.unlocks_count, not c.offered_now, c.code),
    )

    # Determine overall condition verdict.
    current_summary = year_summaries[student_year - 1]
    current_ratio = (
        current_summary.compulsory_hours_done / current_summary.compulsory_hours_total
        if current_summary.compulsory_hours_total > 0 else 1.0
    )

    if student_year == 1:
        foundations = _YEAR_FOUNDATIONS.get(major_key, frozenset())
        y1_done_or_ip = {c.code for c in (*year_summaries[0].taken, *year_summaries[0].in_progress)}
        if higher_year_taken > 0 or completed_hours + in_progress_hours >= 27:
            verdict = "ahead"
            verdict_title = "وضعك متقدّم — بدايتك ممتازة مع الخطة الإرشادية"
            verdict_detail = "تغطي مواد السنة الأولى بوتيرة سريعة وبدأت التقدم نحو السنة الثانية."
        elif foundations and foundations <= y1_done_or_ip:
            verdict = "on_track"
            verdict_title = "وضعك ممتاز — بدايتك ماشية مع الخطة الإرشادية"
            verdict_detail = "أنهيت أو تدرس الآن المواد التأسيسية للسنة الأولى؛ أكمل بقية موادها قبل دخول السنة الثانية."
        else:
            verdict = "on_track"
            verdict_title = "وضعك جيد — في السنة الأولى"
            verdict_detail = "ركّز على إنهاء المواد التأسيسية التي تفتح سلاسل المتطلبات قبل بلوغ 33 ساعة."
    elif not overdue:
        if higher_year_taken > 0 or current_ratio >= 1.0:
            verdict = "ahead"
            verdict_title = "وضعك متقدّم — ماشي أسرع من الخطة الإرشادية"
            verdict_detail = "أنهيت جميع المواد الإجبارية للسنوات السابقة دون أي تأخير."
        else:
            verdict = "on_track"
            verdict_title = "وضعك ممتاز — ماشي مع الخطة الإرشادية"
            verdict_detail = "أنهيت جميع المواد الإجبارية للسنوات السابقة؛ واصل مواد سنتك الحالية."
    else:
        overdue_hours = sum(c.hours for c in overdue)
        max_gap = max(student_year - c.year for c in overdue)
        max_unlocks = max(c.unlocks_count for c in overdue)
        if len(overdue) <= 2 and overdue_hours <= 6 and max_gap == 1 and max_unlocks < 3:
            verdict = "slightly_late"
            verdict_title = "متأخر قليلًا عن الخطة الإرشادية"
            verdict_detail = (
                f"بقيت عليك {len(overdue)} {'مادة' if len(overdue) == 1 else 'مادتان'} "
                f"({overdue_hours} ساعات) من السنة السابقة؛ سجّلها في الفصل القادم لتلحق بالخطة."
            )
        else:
            verdict = "late"
            verdict_title = "متأخر عن الخطة الإرشادية — أعطِ الأولوية لهذه المواد أولًا"
            verdict_detail = (
                f"بقيت عليك {len(overdue)} مواد إجبارية ({overdue_hours} ساعة) من سنوات سابقة، "
                "تأخيرها قد يؤخّر سلاسل المتطلبات وموعد التخرج."
            )

    return ConditionReport(
        major_key=major_key,
        major_name=spec["name"],
        auto_detected=auto_detected,
        available_majors=tuple(available),
        completed_hours=completed_hours,
        in_progress_hours=in_progress_hours,
        graduation_hours=graduation_hours,
        student_year=student_year,
        student_year_label=YEAR_LABELS[student_year],
        verdict=verdict,
        verdict_title=verdict_title,
        verdict_detail=verdict_detail,
        overdue_courses=tuple(overdue),
        current_year_remaining=tuple(current_remaining),
        priority_courses=tuple(priority),
        years=tuple(year_summaries),
    )
