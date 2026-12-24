"""Build up to three schedules. Plain code only: the same request always gives the same result."""
import re
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations, islice

from models import DAYS, Schedule, WISH_TYPES, online_days, parse_time
from rules import (MAX_HOURS, MIN_HOURS, OVERLOAD_HOURS, beyond_groups, check, corequisites, hard_courses, finished_group, hour_limit, meetings_clash, outside_major, training_load,
                   on_probation, passed)

DEFAULT_HOURS = 15
MAX_CONDITIONS, MAX_PREFERENCES = 10, 6
SET_STEPS = 15_000  # of the budget, for listing the course sets of one combination of wishes
BUDGET = 200_000  # search steps per question, so a hard request ends at the same point every time
DAYS_AR = {"sunday": "الأحد", "monday": "الاثنين", "tuesday": "الثلاثاء", "wednesday": "الأربعاء", "thursday": "الخميس",
            "friday": "الجمعة", "saturday": "السبت"}
_LETTERS = str.maketrans("أإآىة٠١٢٣٤٥٦٧٨٩", "ااايه0123456789", "ًٌٍَُِّْـ")


@dataclass(frozen=True)
class Reason:
    text: str
    article: int | None = None  # the guide article to quote


@dataclass(frozen=True)
class Result:
    schedules: tuple[Schedule, ...]
    reasons: tuple[Reason, ...] = ()  # why fewer hours, or why no schedule


class _OutOfSteps(Exception):
    pass


def _plain(text):
    words = re.findall(r"\w+", text.translate(_LETTERS).lower())
    return " ".join(word.removeprefix("ال") for word in words)


def find_courses(text, catalog):
    """Codes of the courses a student may mean by a code, a name or part of a name."""
    wanted = _plain(text)
    if not wanted:
        return ()
    names = {code: _plain(course.name) for code, course in catalog.items()}
    return (tuple(code for code in names if _plain(code) == wanted) or tuple(code for code, name in names.items() if name == wanted)
            or tuple(code for code, name in names.items() if set(wanted.split()) <= set(name.split())))


def section_times(section):
    """Its lectures as text, with the days that share a time together."""
    times, online = {}, online_days(section)
    for m in sorted(section.meetings, key=lambda m: DAYS.index(m.day)):
        times.setdefault(f"{m.start // 60}:{m.start % 60:02} - {m.end // 60}:{m.end % 60:02}", []).append(DAYS_AR[m.day] + (" ★" if m.day in online else ""))
    return [f"{'، '.join(days)} {time}" for time, days in times.items()]


def describe(wish):
    value = DAYS_AR.get(wish.value, wish.value)
    return {"no_start_at": f"لا محاضرات تبدأ الساعة {value}", "not_before": f"لا محاضرات قبل {value}", "not_after": f"لا محاضرات بعد {value}",
            "day_off": f"{value} فاضي", "off_campus": f"بدون دوام في الجامعة يوم {value}", "include_course": f"تسجيل {value}", "exclude_course": f"بدون {value}"}[wish.type]


def _breaks(section, wish, catalog):
    """Does this section on its own break the wish?"""
    if wish.type == "exclude_course":
        return section.course_code in find_courses(wish.value, catalog)
    if wish.type == "day_off":
        return any(m.day == wish.value for m in section.meetings)
    if wish.type == "off_campus":
        return any(m.day == wish.value for m in section.meetings) and wish.value not in online_days(section)
    if WISH_TYPES[wish.type] != "time":
        return False
    time = parse_time(wish.value)
    return any({"no_start_at": m.start // 60 == time // 60, "not_before": m.start < time, "not_after": m.end > time}[wish.type]
               for m in section.meetings)


def _fits(a, b):
    return not any(meetings_clash(x, y) for x in a.meetings for y in b.meetings)


def difficulty(codes, catalog):
    """Average difficulty from 1 to 5, weighted by credit hours. None when the catalog rates none of the courses."""
    rated = [catalog[c] for c in codes if catalog[c].difficulty is not None]
    return sum(c.difficulty * c.hours for c in rated) / sum(c.hours for c in rated) if rated else None


class _Search:
    def __init__(self, sections, standing, catalog, level=None):
        self.level = level
        self.sections, self.standing, self.catalog, self.steps = sections, standing, catalog, BUDGET
        self.partial = False  # True when some possibilities were not tried
        needed_by = defaultdict(set)
        for course in catalog.values():
            for code in course.prerequisites:
                needed_by[code].add(course.code)
        self.opens = {code: len(needed_by[code]) for code in catalog}

    def step(self, count=1):
        self.steps -= count
        if self.steps < 0:
            raise _OutOfSteps

    def options(self, wishes):
        """Sections by course that respect these wishes. Sections with equal times count once."""
        self.step(len(self.sections))
        options = defaultdict(dict)
        excluded = {code for w in wishes if w.type == "exclude_course" for code in find_courses(w.value, self.catalog)}
        wishes = [w for w in wishes if w.type != "exclude_course"]
        for s in self.sections:
            if s.course_code not in excluded and not any(_breaks(s, wish, self.catalog) for wish in wishes):
                options[s.course_code].setdefault(frozenset(s.meetings), s)
        return {code: tuple(found.values()) for code, found in options.items()}

    def course_sets(self, options, hours, required):
        """Sets of courses with exactly these hours, most useful first."""
        if not required <= set(options):
            return []
        grades = self.standing.grades
        # Useful courses first, so a search that is cut short has already seen the good sets.
        codes = sorted(options, key=lambda c: (c not in required, passed(grades.get(c)), c not in grades, -self.opens[c], c))
        apart = {frozenset(pair) for pair in combinations(codes, 2) if not any(_fits(a, b) for a in options[pair[0]] for b in options[pair[1]])}
        left = [0]
        for code in reversed(codes):
            left.append(left[-1] + self.catalog[code].hours)
        left.reverse()
        found, end = [], self.steps - SET_STEPS

        def grow(i, chosen, missing):
            if self.steps < end:
                self.partial = True
                return
            self.step()
            if missing == 0:
                if required <= set(chosen) and not beyond_groups(chosen, self.standing, self.catalog):
                    sample = [options[code][0] for code in chosen]
                    if not any(True for rule in (corequisites, hard_courses, training_load) for _ in rule(sections=sample, standing=self.standing, catalog=self.catalog)):
                        found.append(chosen)
                return
            if missing < 0 or left[i] < missing:
                return
            if not any(frozenset((codes[i], code)) in apart for code in chosen):
                grow(i + 1, chosen + (codes[i],), missing - self.catalog[codes[i]].hours)
            if codes[i] not in required:
                grow(i + 1, chosen, missing)

        grow(0, (), hours)

        def rank(chosen):
            hard = difficulty(chosen, self.catalog) if self.level else None
            return (sum(passed(grades.get(c)) for c in chosen),  # repeating a passed course adds no hours
                    0 if hard is None else round(abs(hard - self.level), 2),  # nearest to the difficulty the student chose
                    -sum(c in grades for c in chosen),  # failed courses first
                    -sum(self.opens[c] for c in chosen), len(chosen), chosen)
        return sorted(found, key=rank)

    def timings(self, chosen, options):
        """Every way to choose sections of these courses without a clash."""
        order = sorted(chosen, key=lambda c: (len(options[c]), c))

        def place(i, placed):
            self.step()
            if i == len(order):
                yield placed
                return
            for section in options[order[i]]:
                if all(_fits(section, other) for other in placed):
                    yield from place(i + 1, placed + (section,))
        return place(0, ())

    def find(self, hours, conditions, preferences, required, count=3):
        """Up to count (sections, missed preferences), missing as few preferences as possible."""
        results = []
        try:
            self._fill(results, hours, conditions, preferences, required, count)
        except _OutOfSteps:
            self.partial = True
            if not results:
                raise
        return results

    def _fill(self, results, hours, conditions, preferences, required, count):
        seen = set()
        for missed in range(len(preferences) + 1):
            for dropped in combinations(preferences, missed):
                kept = [w for w in preferences if w not in dropped]
                options = self.options([*conditions, *kept])
                must = required | {find_courses(w.value, self.catalog)[0] for w in kept if w.type == "include_course"}
                for chosen in self.course_sets(options, hours, must):
                    if frozenset(chosen) in seen:
                        continue
                    # shortcut: compares the first 500 timings of a course set, raise it if schedules look scattered
                    best = min(islice(self.timings(chosen, options), 500), key=_scatter, default=None)
                    if best:
                        seen.add(frozenset(chosen))
                        results.append((best, dropped))
                        if len(results) == count:
                            return
        for best, dropped in results[:]:  # few course sets: offer the same courses at other times
            options = self.options([*conditions, *(w for w in preferences if w not in dropped)])
            for other in sorted(islice(self.timings([s.course_code for s in best], options), 500), key=_scatter)[1:]:
                if len(results) == count:
                    return
                results.append((other, dropped))


def _scatter(sections):
    days = defaultdict(list)
    for s in sections:
        for m in s.meetings:
            days[m.day].append(m)
    gaps = sum(max(m.end for m in ms) - min(m.start for m in ms) - sum(m.end - m.start for m in ms) for ms in days.values())
    return len(days), gaps, tuple((s.course_code, s.number) for s in sections)


def _hours_wanted(request, standing, advisor_approved):
    limit = hour_limit(standing, advisor_approved)
    low = MIN_HOURS if standing.hours_to_graduate is None else min(MIN_HOURS, max(1, standing.hours_to_graduate))
    if request.hours is None:
        return max(low, min(DEFAULT_HOURS, limit, standing.hours_to_graduate or DEFAULT_HOURS)), low, []
    if request.hours > limit:
        if on_probation(standing):
            why = Reason(f"طلبت {request.hours} ساعة، والحد الأعلى تحت الإنذار الأكاديمي {limit} ساعة.", 5)
        elif limit == MAX_HOURS and request.hours <= OVERLOAD_HOURS:
            why = Reason(f"طلبت {request.hours} ساعة. فوق {MAX_HOURS} ساعة تلزم موافقة المرشد ومعدل 3.0 على الأقل.", 4)
        else:
            why = Reason(f"طلبت {request.hours} ساعة، والحد الأعلى المسموح لك {limit} ساعة.", 4)
        return limit, low, [why]
    if request.hours < low:
        return low, low, [Reason(f"طلبت {request.hours} ساعات، والحد الأدنى {low} ساعة.", 3)]
    return request.hours, low, []


def build(request, standing, catalog, timetable, courses=None, advisor_approved=False, level=None):
    """courses: codes that may be suggested, or None for every course the rules allow.
    level: the average difficulty to aim for, from 1 to 5. It only orders schedules that already obey every rule."""
    if len(set(request.conditions)) > MAX_CONDITIONS or len(set(request.preferences)) > MAX_PREFERENCES:
        return Result((), (Reason(f"اكتب {MAX_CONDITIONS} شروط و{MAX_PREFERENCES} تفضيلات كحد أقصى."),))
    timetable = tuple(timetable)
    wanted, low, reasons = _hours_wanted(request, standing, advisor_approved)

    allowed, refused = [], {}
    for section in sorted(timetable, key=lambda s: (s.course_code, s.number)):
        alone = [v for v in check([section], standing, catalog, [section]) if v.rule in ("R1", "R5", "R6", "R7")]
        if alone:
            refused.setdefault(section.course_code, alone[0])
        elif (section.course_code not in standing.in_progress and not outside_major(section.course_code, standing)
              and not finished_group(section.course_code, standing)) and (courses is None or section.course_code in courses):
            allowed.append(section)

    required, ignored = set(), []
    for wish in [*request.conditions, *request.preferences]:
        if wish.type not in ("include_course", "exclude_course"):
            continue
        firm, codes = wish in request.conditions, find_courses(wish.value, catalog)
        problem = None
        if not codes:
            problem = Reason(f"لم نجد مادة باسم «{wish.value}» في مواد الجامعة.")
        elif wish.type == "include_course" and len(codes) > 1:
            problem = Reason(f"أي مادة تقصد بـ«{wish.value}»؟ " + "، ".join(f"{catalog[c].name} ({c})" for c in codes[:6]))
        elif wish.type == "include_course" and not any(s.course_code == codes[0] for s in allowed):
            broken = refused.get(codes[0])
            name = catalog[codes[0]].name
            if codes[0] in standing.in_progress:
                problem = Reason(f"{name}: تدرسها الآن.")
            elif outside_major(codes[0], standing):
                problem = Reason(f"{name}: ليست في خطة تخصصك.")
            elif broken:
                problem = Reason(f"{name}: {broken.message}.", broken.article)
            elif any(s.course_code == codes[0] for s in timetable):
                problem = Reason(f"{name}: أنهيت الساعات المطلوبة من قسمها في خطتك.")
            else:
                problem = Reason(f"{name}: غير مطروحة في الجدول الدراسي لهذا الفصل.", 8)
        if problem:
            reasons.append(problem)
            if firm:
                return Result((), tuple(reasons))  # a condition is never broken, so ask instead of guessing
            ignored.append(wish)
        elif firm and wish.type == "include_course":
            required.add(codes[0])
            if catalog[codes[0]].max_others is not None:
                reasons.append(Reason(f"{catalog[codes[0]].name}: أكبر عدد من المواد الأخرى معها هو {catalog[codes[0]].max_others}، والحد الأدنى للفصل 12 ساعة إلا للمتوقع تخرجه.", 3))

    preferences = tuple(dict.fromkeys(w for w in request.preferences if w not in ignored))
    conditions = tuple(dict.fromkeys(request.conditions))
    search = _Search(allowed, standing, catalog, level)
    found, hours = [], wanted
    try:
        while not found and hours >= low:
            found = search.find(hours, conditions, preferences, required)
            hours -= not found
    except _OutOfSteps:
        reasons.append(Reason("طلبك واسع جداً، فلم نجرّب كل الاحتمالات. أضف شرطاً أو احذف تفضيلاً."))

    if hours < wanted and (found or not search.partial):
        search.steps = BUDGET  # one budget for the whole explanation

        def reaches(without):
            try:
                rest = [w for w in conditions if w != without]
                must = required - set(find_courses(without.value, catalog)) if without.type == "include_course" else required
                return search.find(wanted, rest, (), must, count=1)
            except _OutOfSteps:
                return False
        blocking = [describe(w) for w in conditions if reaches(w)]
        text = f"أكبر عدد {'وجدناه' if search.partial else 'ممكن'} هو {hours} ساعة بدل {wanted}." if found else f"لا يوجد جدول من {low}{f' إلى {wanted}' if wanted > low else ''} ساعة يحقق كل شروطك."
        text += f" السبب: {' أو '.join(blocking)}." if blocking else " السبب: المواد المسموحة لك والمطروحة هذا الفصل لا تكفي دون تعارض."
        reasons.append(Reason(text))

    schedules = []
    for sections, dropped in found:
        broken = check(sections, standing, catalog, timetable, advisor_approved)
        if broken:  # must never happen: refuse rather than show it
            raise AssertionError(broken[0].rule)
        sections = tuple(sorted(sections, key=lambda s: s.course_code))
        notes = [f"لم يتحقق تفضيلك: {describe(w)}." + _because(w, sections, catalog) for w in dropped if not _met(w, sections, catalog)]
        for s in sections:
            course = catalog[s.course_code]
            waiting = [c for c in course.prerequisites if c in standing.in_progress and not passed(standing.grades.get(c))]
            if waiting:
                notes.append(f"{course.name}: بشرط أن تنجح في {'، '.join(catalog[c].name if c in catalog else c for c in waiting)}.")
            if passed(standing.grades.get(s.course_code)):
                notes.append(f"{course.name}: إعادة لتحسين تقديرك {standing.grades[s.course_code]}، ولا تضيف ساعات جديدة.")
            if not s.meetings:
                notes.append(f"{course.name}: موعدها غير محدد في الجدول الدراسي.")
        unrated = [catalog[s.course_code].name for s in sections if catalog[s.course_code].difficulty is None]
        if unrated:
            notes.append(f"الدليل لا يحدد صعوبة {'، '.join(unrated)}، فلم نحسبها ضمن المواد الصعبة.")
        schedules.append(Schedule(sections, sum(catalog[s.course_code].hours for s in sections), tuple(notes)))
    return Result(tuple(schedules), tuple(reasons))


def _met(wish, sections, catalog):
    if wish.type == "include_course":
        return any(s.course_code in find_courses(wish.value, catalog) for s in sections)
    return not any(_breaks(s, wish, catalog) for s in sections)


def _because(wish, sections, catalog):
    breaking = [s for s in sections if _breaks(s, wish, catalog)]
    online = wish.type == "day_off" and all(wish.value in online_days(s) for s in breaking)
    return f" السبب: {'، '.join(catalog[s.course_code].name for s in breaking)}{'، ومحاضراتها في هذا اليوم عن بعد' if online else ''}." if breaking else ""
