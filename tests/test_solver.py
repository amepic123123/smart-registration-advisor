import random
import time
import unittest
from dataclasses import replace
from itertools import product

from models import Course, Meeting, Request, Section, Standing, Wish, online_days
from rules import check
from solver import _breaks, build, difficulty, find_courses, section_times

DAYS = ("sunday", "monday", "tuesday", "wednesday", "thursday")


def section(code, number, days, start, seats=None):
    return Section(code, number, tuple(Meeting(DAYS[d], start * 60, start * 60 + 75) for d in days), "A", seats)


CATALOG = {c.code: c for c in (
    Course("T1", "الخوارزميات التجريبية", 3, 4), Course("T2", "قواعد البيانات", 3, 4), Course("T3", "مختبر قواعد البيانات", 1, 1, corequisites=("T2",)),
    Course("T4", "الإحصاء", 3, 2), Course("T5", "الكتابة", 3, 1), Course("T6", "التاريخ", 3, 1), Course("T7", "الشبكات", 3, 5, prerequisites=("T1",)),
    Course("T8", "الفيزياء", 3, 2), Course("T9", "مشروع", 3, 3, min_completed_hours=90))}
TIMETABLE = (
    section("T1", "1", (0, 2), 8), section("T1", "2", (0, 2), 10), section("T2", "1", (1, 3), 10), section("T2", "2", (1, 3), 8),
    section("T3", "1", (4,), 9), section("T3", "2", (3,), 14), section("T4", "1", (0, 2), 12), section("T4", "2", (1, 3), 12),
    section("T5", "1", (4,), 11), section("T5", "2", (0, 2), 14), section("T6", "1", (1, 3), 15), section("T7", "1", (0, 2), 16),
    section("T8", "1", (0, 2), 10, seats=0), section("T9", "1", (1,), 16))
NEW = Standing({}, 3.2, completed_hours=20)
SARA = Request(15, (Wish("no_start_at", "08:00"),), (Wish("day_off", "thursday"),))


class SolverTest(unittest.TestCase):
    def ask(self, request=SARA, standing=NEW, **options):
        result = build(request, standing, CATALOG, TIMETABLE, **options)
        self.assertLessEqual(len(result.schedules), 3)
        for schedule in result.schedules:
            self.assertEqual(check(schedule.sections, standing, CATALOG, TIMETABLE, options.get("advisor_approved", False)), [])
            self.assertEqual(schedule.hours, sum(CATALOG[s.course_code].hours for s in schedule.sections))
        return result

    def meetings(self, result):
        return [m for schedule in result.schedules for s in schedule.sections for m in s.meetings]

    def test_blended_course_leaves_its_online_day_off_campus(self):
        room = "مبنى تجريبي 101 / على منصة(مايكروسوفت teams)"
        blended, monday = replace(section("T1", "1", (0, 2, 4), 8), room=room), replace(section("T1", "1", (1, 3), 8), room=room)
        self.assertEqual(online_days(blended), {"thursday"})
        self.assertEqual(online_days(monday), {"wednesday"})
        self.assertEqual(online_days(replace(blended, room="مبنى تجريبي 101")), set())
        self.assertEqual(online_days(replace(blended, room="المادة تدرس وجاهي في مبنى تجريبي")), set())
        self.assertEqual(online_days(replace(blended, room="المادة تدرس عن بعد / على منصة")), {"sunday", "tuesday", "thursday"})
        for kind, day, breaks in (("off_campus", "thursday", False), ("off_campus", "tuesday", True), ("day_off", "thursday", True)):
            self.assertEqual(_breaks(blended, Wish(kind, day), CATALOG), breaks)
        self.assertTrue(_breaks(replace(blended, room=""), Wish("off_campus", "thursday"), CATALOG))
        self.assertIn("الخميس ★", section_times(blended)[0])
        last_term, wish = replace(NEW, hours_to_graduate=3), Wish("off_campus", "thursday")
        self.assertTrue(build(Request(3, (wish,)), last_term, CATALOG, (blended,)).schedules)
        self.assertFalse(build(Request(3, (Wish("day_off", "thursday"),)), last_term, CATALOG, (blended,)).schedules)
        self.assertIn("عن بعد", build(Request(3, (), (Wish("day_off", "thursday"),)), last_term, CATALOG, (blended,)).schedules[0].notes[0])

    def test_training_with_one_other_course(self):
        catalog = {**CATALOG, "T9": replace(CATALOG["T9"], min_completed_hours=0, max_others=1)}
        for schedule in build(Request(15), NEW, catalog, TIMETABLE).schedules:
            self.assertNotIn("T9", [s.course_code for s in schedule.sections])
        wish = Request(6, (Wish("include_course", "T9"),))
        last_term = build(wish, replace(NEW, hours_to_graduate=6), catalog, TIMETABLE)
        self.assertTrue(last_term.schedules)
        self.assertEqual({(len(s.sections), s.hours) for s in last_term.schedules}, {(2, 6)})
        early = build(replace(wish, hours=15), NEW, catalog, TIMETABLE)
        self.assertFalse(early.schedules)
        self.assertIn(3, [r.article for r in early.reasons])

    def test_sara(self):
        result = self.ask()
        self.assertEqual({s.hours for s in result.schedules}, {15})
        self.assertFalse(any(m.start < 540 for m in self.meetings(result)))
        self.assertFalse(any(m.day == "thursday" for m in self.meetings(result)))
        self.assertEqual(result.reasons, ())

    def test_unknown_difficulty_is_said_and_not_guessed(self):
        catalog = {**CATALOG, "T5": replace(CATALOG["T5"], difficulty=None)}
        for plain, unrated in zip(self.ask().schedules, build(SARA, NEW, catalog, TIMETABLE).schedules, strict=True):
            self.assertEqual(plain.sections, unrated.sections)
            uses = any(s.course_code == "T5" for s in plain.sections)
            self.assertEqual(any("لا يحدد صعوبة الكتابة" in n for n in unrated.notes), uses)

    def test_same_request_same_result_in_any_order(self):
        self.assertEqual(self.ask(), build(SARA, NEW, dict(reversed(CATALOG.items())), TIMETABLE[::-1]))

    def test_fewer_hours_are_explained_with_the_condition_to_blame(self):
        result = self.ask(replace(SARA, conditions=(*SARA.conditions, Wish("exclude_course", "التاريخ"))))
        self.assertEqual({s.hours for s in result.schedules}, {13})
        self.assertIn("بدون التاريخ", result.reasons[0].text)

    def test_missed_preference_is_explained(self):
        result = self.ask(Request(15, (Wish("exclude_course", "T6"),), (Wish("day_off", "monday"), Wish("day_off", "thursday"))))
        self.assertTrue(all(any("لم يتحقق تفضيلك" in n for n in s.notes) for s in result.schedules) or result.reasons)
        relaxed = self.ask(Request(12, (), (Wish("day_off", "wednesday"),)))
        self.assertIn("لم يتحقق تفضيلك: الأربعاء فاضي. السبب:", relaxed.schedules[0].notes[0])

    def test_rules_beat_the_request(self):
        for hours, standing, expected, article in ((24, NEW, 18, 4), (19, NEW, 18, 4), (15, Standing({}, 1.5), 12, 5), (6, NEW, 12, 3)):
            result = self.ask(Request(hours), standing)
            self.assertEqual(result.reasons[0].article, article)
            self.assertTrue(all(s.hours <= expected for s in result.schedules))
        self.assertTrue(self.ask(Request(12), Standing({}, 1.5)).schedules)
        self.assertEqual(self.ask(Request(3), Standing({}, 3, completed_hours=129, hours_to_graduate=3)).schedules[0].hours, 3)

    def test_asked_course(self):
        result = self.ask(Request(12, (Wish("include_course", "الشبكات"),)))
        self.assertEqual((result.schedules, result.reasons[0].article), ((), 6))
        result = self.ask(Request(12, (Wish("include_course", "الشبكات"),)), Standing({}, 3, in_progress=frozenset({"T1"})))
        self.assertTrue(all(any(s.course_code == "T7" for s in x.sections) for x in result.schedules))
        self.assertIn("بشرط أن تنجح في الخوارزميات التجريبية", " ".join(result.schedules[0].notes))
        self.assertEqual(self.ask(Request(12, (Wish("include_course", "الفيزياء"),))).reasons[0].article, 10)
        self.assertIn("لم نجد", self.ask(Request(12, (Wish("include_course", "الطبخ"),))).reasons[0].text)
        soft = self.ask(Request(12, (), (Wish("include_course", "الشبكات"),)))
        self.assertTrue(soft.schedules and soft.reasons)

    def test_passed_courses_and_course_list(self):
        codes = lambda r: {s.course_code for x in r.schedules for s in x.sections}
        self.assertNotIn("T4", codes(self.ask(standing=Standing({"T4": "B"}, 3))))
        self.assertEqual(codes(self.ask(Request(12), courses={"T1", "T2", "T4", "T5"})), {"T1", "T2", "T4", "T5"})
        self.assertNotIn("T9", codes(self.ask()))

    def test_no_duplicates_and_no_false_missed_preference(self):
        for code in CATALOG:
            found = self.ask(Request(12, (), (Wish("include_course", code),))).schedules
            self.assertEqual(len({s.sections for s in found}), len(found))
            for schedule in found:
                if any(s.course_code == code for s in schedule.sections):
                    self.assertFalse(any("لم يتحقق" in note for note in schedule.notes))

    def test_other_times_when_only_one_set_of_courses_fits(self):
        result = self.ask(Request(12), courses={"T1", "T2", "T4", "T5"})
        self.assertEqual(len({s.sections for s in result.schedules}), 3)

    def test_matches_brute_force(self):
        pick = random.Random(7)
        for _ in range(20):
            catalog = {f"C{i}": Course(f"C{i}", f"م{i}", pick.choice((1, 2, 3, 3)), pick.randint(1, 5)) for i in range(7)}
            timetable = [section(c, str(n), pick.choice(((0, 2), (1, 3), (4,))), pick.randint(8, 15)) for c in catalog for n in range(pick.randint(1, 2))]
            condition, wishes, wanted = SARA.conditions[0], (Wish("day_off", "thursday"), Wish("not_after", "14:00")), pick.choice((12, 14, 16))
            best = None
            for combo in product(*([None, *(s for s in timetable if s.course_code == c and not _breaks(s, condition, catalog))] for c in catalog)):
                chosen = [s for s in combo if s]
                hours = sum(catalog[s.course_code].hours for s in chosen)
                if 12 <= hours <= wanted and not check(chosen, NEW, catalog, timetable):
                    key = (-hours, sum(any(_breaks(s, w, catalog) for s in chosen) for w in wishes))
                    best = min(best or key, key)
            found = build(Request(wanted, (condition,), wishes), NEW, catalog, timetable).schedules
            self.assertEqual(best, (-found[0].hours, sum("لم يتحقق" in n for n in found[0].notes)) if found else None)

    def test_a_flood_of_wishes_ends_quickly(self):
        times = [Wish("not_before", f"{h:02}:{m:02}") for h in range(8, 20) for m in range(0, 60, 5)]
        for request in (Request(15, tuple(times)), Request(15, (), tuple(times))):
            self.assertEqual(self.ask(request).schedules, ())
        many = {f"C{i}": Course(f"C{i}", f"م{i}", 3 if i % 4 else 1, 1) for i in range(45)}
        timetable = [section(c, str(n), ((0, 2), (1, 3), (4,))[(i + n) % 3], 8 + (i * 3 + n) % 9) for i, c in enumerate(many) for n in range(4)]
        started = time.perf_counter()
        build(Request(18, tuple(times[:10]), tuple(Wish("day_off", d) for d in DAYS)), NEW, many, timetable)
        self.assertEqual([s.hours for s in build(Request(18), NEW, many, timetable).schedules], [18, 18, 18])
        self.assertLess(time.perf_counter() - started, 10)

    def test_find_courses(self):
        self.assertEqual(find_courses("قواعد بيانات", CATALOG), ("T2",))
        self.assertEqual(find_courses("t4", CATALOG), ("T4",))
        self.assertEqual(find_courses("بيانات", CATALOG), ("T2", "T3"))
        self.assertEqual(find_courses("؟", CATALOG), ())


    def test_the_chosen_difficulty_orders_the_schedules_and_breaks_no_rule(self):
        def first(level):
            return difficulty([s.course_code for s in self.ask(Request(12), level=level).schedules[0].sections], CATALOG)
        self.assertLess(first(1), first(5))
        self.assertEqual(self.ask(Request(12), level=5), self.ask(Request(12), level=5))
        hard = replace(NEW, gpa=1.8, on_probation=True)
        for schedule in self.ask(Request(12), hard, level=5).schedules:
            self.assertLessEqual(sum(CATALOG[s.course_code].difficulty >= 4 for s in schedule.sections), 1)
        self.assertIsNone(difficulty(["X"], {"X": Course("X", "بلا صعوبة", 3, None)}))


if __name__ == "__main__":
    unittest.main()
