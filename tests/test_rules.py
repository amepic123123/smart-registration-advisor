import unittest
from dataclasses import replace

from models import Course, Group, Meeting, Section, Standing
from rules import beyond_groups, can_repeat, check, finished_group, outside_major, passed


def section(code, start=None, day="sunday", **extra):
    return Section(code, "1", () if start is None else (Meeting(day, start, start + 60),), **extra)


CATALOG = {f"C{n}": Course(f"C{n}", f"C{n}", 3, 2) for n in range(1, 9)}
OK = [section(f"C{n}", 480 + 60 * n) for n in range(1, 5)]  # 12 hours, back to back
GOOD = Standing({}, 2.5)


class RulesTest(unittest.TestCase):
    def rules(self, sections=OK, standing=GOOD, timetable=None, approved=False, **courses):
        catalog = CATALOG | {code: replace(CATALOG[code], **change) for code, change in courses.items()}
        return [v.rule for v in check(sections, standing, catalog, sections if timetable is None else timetable, approved)]

    def test_good_schedule(self):
        self.assertEqual(self.rules(), [])

    def test_r1_prerequisite(self):
        needs = {"C1": {"prerequisites": ("C8",)}}
        for grade, broken in (("D", []), ("A", []), ("F", ["R1"]), ("W", ["R1"]), ("I", ["R1"])):
            with self.subTest(grade=grade):
                self.assertEqual(self.rules(standing=Standing({"C8": grade}), **needs), broken)
        self.assertEqual(self.rules(**needs), ["R1"])
        ninety = {"C1": {"min_completed_hours": 90}}
        self.assertEqual(self.rules(standing=Standing({}, completed_hours=89), **ninety), ["R1"])
        self.assertEqual(self.rules(standing=Standing({}, completed_hours=90), **ninety), [])
        self.assertEqual(self.rules(standing=Standing({}, in_progress=frozenset({"C8"})), **needs), [])

    def test_training_with_one_other_course(self):
        training = {"C1": {"max_others": 1}}
        self.assertEqual(self.rules(**training), ["TRAINING"])
        leaving = Standing({}, 2.5, hours_to_graduate=6)
        self.assertEqual(self.rules(OK[:2], leaving, **training), [])
        self.assertEqual(self.rules(OK[:3], leaving, **training), ["TRAINING"])
        self.assertEqual(self.rules(OK[:2], **training), ["R4"])  # six hours are too few before the last term

    def test_r2_corequisite(self):
        self.assertEqual(self.rules(C1={"corequisites": ("C8",)}), ["R2"])
        self.assertEqual(self.rules(C1={"corequisites": ("C2",)}), [])
        self.assertEqual(self.rules(standing=Standing({"C8": "C"}), C1={"corequisites": ("C8",)}), [])

    def test_r3_overlap(self):
        self.assertEqual(self.rules(OK[:3] + [section("C4", 480 + 60 * 4 - 1)]), ["R3"])  # one minute
        self.assertEqual(self.rules(OK[:3] + [section("C4", 540, "monday")]), [])
        self.assertEqual(self.rules(OK[:3] + [section("C4")]), [])  # no time never clashes
        inside = Section("C4", "1", (Meeting("sunday", 550, 560),))
        self.assertEqual(self.rules(OK[:3] + [inside]), ["R3"])
        self.assertEqual(self.rules([inside] + OK[:3]), ["R3"])
        self.assertEqual(self.rules(OK[:3] + [Section("C4", "1", (Meeting("monday", 540, 600), Meeting("monday", 539, 541)))]), ["R3"])
        self.assertEqual(self.rules(OK + [replace(OK[0], number="2")]), ["R3", "R8"])

    def test_r4_hours(self):
        def load(count, **standing):
            approved = standing.pop("approved", False)
            return self.rules([section(f"C{n}") for n in range(1, count + 1)], Standing({}, **standing), approved=approved)
        self.assertEqual(load(3), ["R4"])
        self.assertEqual(load(6), [])
        self.assertEqual(load(3, hours_to_graduate=9), [])  # last term before graduation
        self.assertEqual(load(3, hours_to_graduate=12), ["R4"])
        retake, one = {"A1": Course("A1", "إعادة", 3, 1)}, Section("A1", "1")
        found = check([one], Standing({"A1": "D"}, completed_hours=129, hours_to_graduate=3), retake, [one])
        self.assertEqual([v.rule for v in found], ["R4"])  # a retake adds no hours towards graduation
        self.assertEqual(load(5, gpa=1.99), ["R4"])  # probation follows from the GPA
        self.assertEqual(load(5, gpa=2.0), [])
        self.assertEqual(load(7, gpa=4.0), ["R4"])
        self.assertEqual(load(7, gpa=3.0, approved=True), [])
        self.assertEqual(load(7, gpa=2.99, approved=True), ["R4"])
        self.assertEqual(load(7, approved=True), ["R4"])  # unknown GPA
        self.assertEqual(load(7, gpa=3.0, approved="false"), ["R4"])
        self.assertEqual(load(8, gpa=4.0, approved=True), ["R4"])  # 24 hours is always refused
        self.assertEqual(load(4, on_probation=True), [])
        self.assertEqual(load(5, on_probation=True, gpa=3.5, approved=True), ["R4"])

    def test_r5_seats(self):
        for seats, broken in ((0, ["R5"]), (1, []), (None, [])):
            with self.subTest(seats=seats):
                self.assertEqual(self.rules(OK[:3] + [replace(OK[3], seats=seats)]), broken)

    def test_r6_offered(self):
        self.assertEqual(self.rules(timetable=OK[:3]), ["R6"])
        self.assertEqual(self.rules(OK + [section("FAKE")]), ["R6"])

    def test_r7_repeat(self):
        for grade, broken in (("C", ["R7"]), ("A", ["R7"]), ("C-", []), ("D", []), ("F", []), ("W", [])):
            with self.subTest(grade=grade):
                self.assertEqual(self.rules(standing=Standing({"C1": grade})), broken)

    def test_r8_one_section(self):
        self.assertEqual(self.rules(OK + [replace(OK[0], number="2", meetings=())]), ["R8"])

    def test_r9_hard(self):
        hard = {"C1": {"difficulty": 4}, "C2": {"difficulty": 5}}
        self.assertEqual(self.rules(**hard), [])
        self.assertEqual(self.rules(C3={"difficulty": 4}, **hard), ["R9"])
        self.assertEqual(self.rules(standing=Standing({}, on_probation=True), **hard), ["R9"])

    def test_every_broken_rule_is_named(self):
        bad = [section("C1", 480), section("C2", 500, seats=0), replace(section("C1"), number="2")]
        found = self.rules(bad, Standing({"C2": "A"}), timetable=bad[:2], C1={"prerequisites": ("C7",), "corequisites": ("C6",)})
        self.assertEqual(set(found), {"R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8"})

    def test_articles_match_the_brief(self):
        articles = {"R1": {6}, "R2": {7}, "R3": {9}, "R4": {3, 4, 5}, "R5": {10}, "R6": {8}, "R7": {12}, "R8": {10}, "R9": {11}}
        bad = [section(f"C{n}", 480, seats=0) for n in range(1, 8)] + [section("C1")]
        catalog = {c: replace(v, difficulty=5, prerequisites=("X",), corequisites=("Y",)) for c, v in CATALOG.items()}
        found = check(iter(bad), Standing({"C1": "A"}), catalog, bad[1:])
        self.assertEqual({v.rule for v in found}, set(articles))
        for v in found:
            self.assertIn(v.article, articles[v.rule])

    def test_hour_limits_quote_the_right_article(self):
        def article(count, **standing):
            sections = [section(f"C{n}") for n in range(1, count + 1)]
            return [v.article for v in check(sections, Standing({}, **standing), CATALOG, sections)]
        self.assertEqual(article(3), [3])
        self.assertEqual(article(7, gpa=3.5), [4])
        self.assertEqual(article(5, gpa=1.5), [5])

    def test_parts_of_the_plan(self):
        catalog = {"A": Course("A", "A", 3, 2, corequisites=("LAB",)), "LAB": Course("LAB", "LAB", 1, 2),
                   "B": Course("B", "B", 3, 2), "C": Course("C", "C", 3, 2)}
        def student(*groups, grades=None):
            return Standing(grades or {}, groups=groups)
        two_left = student(Group("x", 6, 4, ("A", "LAB", "B")))
        self.assertFalse(beyond_groups(("A", "LAB"), two_left, catalog))  # the lab cannot be left out
        self.assertTrue(beyond_groups(("A", "B"), two_left, catalog))
        self.assertFalse(beyond_groups(("B", "C"), two_left, catalog))
        both = student(Group("x", 3, 0, ("A", "B")), Group("y", 3, 0, ("B",)))
        self.assertFalse(beyond_groups(("B",), both, catalog))
        done = Group("x", 3, 3, ("A", "B"))
        for grade, finished in ((None, True), ("W", True), ("F", False), ("D", False)):
            standing = student(done, grades=grade and {"B": grade})
            self.assertEqual(bool(finished_group("B", standing)), finished)
            self.assertEqual(beyond_groups(("B",), standing, catalog), finished)
        self.assertFalse(finished_group("B", student(done, Group("y", 3, 0, ("B",)))))
        self.assertFalse(outside_major("A", Standing({})))
        self.assertTrue(outside_major("A", Standing({}, major=frozenset("B"))))

    def test_unknown_grade_is_not_guessed(self):
        for grade in ("?", "D-", "A++", "", "c"):
            with self.subTest(grade=grade), self.assertRaises(ValueError):
                passed(grade)
        self.assertTrue(can_repeat(None))


if __name__ == "__main__":
    unittest.main()
