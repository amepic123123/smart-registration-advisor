import unittest

from gpa import GRADE_POINTS, GRADUATION_HOURS, counted_groups, grade_points, resolve_repeats, standing
from models import Course, Group, PlanRow, Section, Standing
from pdf_reader import PDFPlan
from rules import check
from tests.samples import COURSES, PLAN


def row(code, grade=None, hours=3, in_progress=False, unclear=()):
    return PlanRow(code, code, hours, grade, in_progress=in_progress, unclear=unclear)


class GpaTest(unittest.TestCase):
    def test_finished_hours_of_a_part(self):
        rows = (row("A", "B"), row("B", in_progress=True), row("C", "F"), row("D"), row("A", "C"))
        for printed, counted in ((0, 6), (9, 9)):  # A once and B; the printed number wins when it is more
            plan = PDFPlan(rows, None, None, (Group("x", 9, printed, ("A", "B", "C", "D", "A")),))
            self.assertEqual(counted_groups(plan)[0].completed, counted)

    def test_grade_scale_matches_article_15(self):
        expected = {
            "A+": 4.0,  # not in the guide, but printed on real plans
            "A": 4.0, "A-": 3.7, "B+": 3.3, "B": 3.0, "B-": 2.7,
            "C+": 2.3, "C": 2.0, "C-": 1.7, "D+": 1.3, "D": 1.0, "F": 0.0,
        }
        self.assertEqual(GRADE_POINTS, expected)
        for grade, pts in expected.items():
            with self.subTest(grade=grade):
                self.assertEqual(grade_points(grade), pts)
        for grade in ("W", "I", "P"):
            with self.subTest(grade=grade):
                self.assertIsNone(grade_points(grade))

    def test_unknown_grades_are_rejected(self):
        for bad in ("A++", "D-", "E", "?", "", "b", " B ", 4.0):
            with self.subTest(grade=bad), self.assertRaises(ValueError):
                grade_points(bad)
            with self.subTest(row_grade=bad), self.assertRaises(ValueError):
                standing([row("TST101", bad)])

    def test_sample_plan(self):
        # PLAN has TST101=B (3h) and TST102=None (unclear grade, must not be guessed).
        result = standing(PLAN, catalog=COURSES)
        self.assertEqual(result, Standing(grades={"TST101": "B"}, gpa=3.0, on_probation=False, completed_hours=3))

        # An unclear grade is never counted even if a tentative value is present.
        tentative = standing([row("TST101", "B"), row("TST102", "A", unclear=("grade",))])
        self.assertEqual(tentative, Standing(grades={"TST101": "B"}, gpa=3.0, on_probation=False, completed_hours=3))

    def test_weighted_gpa_and_rounding(self):
        rows = [
            row("TST101", "B", hours=3),   # 9.0
            row("TST102", "C+", hours=3),  # 6.9
            row("TST103", "A-", hours=1),  # 3.7
            row("TST104", "B+", hours=2),  # 6.6 -> total 26.2 / 9 = 2.9111...
        ]
        result = standing(rows)
        self.assertIs(type(result.gpa), float)
        self.assertEqual(result.gpa, 2.91)
        self.assertEqual(result.completed_hours, 9)
        self.assertFalse(result.on_probation)

        # Half-up rounding check: (3.3*3 + 3.0*1) / 4 = 12.9 / 4 = 3.225 -> 3.23
        half_up = standing([row("TST101", "B+", hours=3), row("TST103", "B", hours=1)])
        self.assertEqual(half_up.gpa, 3.23)

    def test_f_counts_in_gpa_not_completed_hours(self):
        rows = [row("TST101", "A", hours=3), row("TST102", "F", hours=3)]
        result = standing(rows)
        self.assertEqual(result.gpa, 2.0)
        self.assertEqual(result.completed_hours, 3)
        self.assertFalse(result.on_probation)

        all_f = standing([row("TST101", "F", hours=3)])
        self.assertEqual(all_f.gpa, 0.0)
        self.assertEqual(all_f.completed_hours, 0)
        self.assertTrue(all_f.on_probation)

    def test_w_and_i_count_in_neither(self):
        rows = [
            row("TST101", "B", hours=3),
            row("TST102", "W", hours=3),
            row("TST103", "I", hours=1),
        ]
        result = standing(rows)
        self.assertEqual(result.grades, {"TST101": "B", "TST102": "W", "TST103": "I"})
        self.assertEqual(result.gpa, 3.0)
        self.assertEqual(result.completed_hours, 3)

        only_wi = standing([row("TST101", "W", hours=3), row("TST102", "I", hours=3)])
        self.assertIsNone(only_wi.gpa)
        self.assertEqual(only_wi.completed_hours, 0)
        self.assertFalse(only_wi.on_probation)

    def test_p_counts_in_completed_hours_not_gpa(self):
        rows = [row("TST101", "P", hours=3), row("TST102", "B", hours=3)]
        result = standing(rows)
        self.assertEqual(result.gpa, 3.0)
        self.assertEqual(result.completed_hours, 6)
        self.assertEqual(result.grades["TST101"], "P")

        only_p = standing([row("TST101", "P", hours=3)])
        self.assertIsNone(only_p.gpa)
        self.assertEqual(only_p.completed_hours, 3)
        self.assertFalse(only_p.on_probation)

    def test_in_progress_counts_in_neither(self):
        rows = [
            row("TST101", "A", hours=3),
            row("TST102", None, hours=3, in_progress=True),
            row("TST103", None, hours=1, in_progress=True),
        ]
        result = standing(rows)
        self.assertEqual(result.grades, {"TST101": "A"})
        self.assertEqual(result.in_progress, frozenset({"TST102", "TST103"}))
        self.assertEqual(result.gpa, 4.0)
        self.assertEqual(result.completed_hours, 3)

        only_ip = standing([row("TST101", None, hours=3, in_progress=True)])
        self.assertIsNone(only_ip.gpa)
        self.assertEqual(only_ip.completed_hours, 0)
        self.assertFalse(only_ip.on_probation)
        self.assertEqual(only_ip.in_progress, frozenset({"TST101"}))

    def test_repeats_latest_mark_counts_and_hours_count_once(self):
        # F then B -> B replaces F
        improved = standing([row("TST101", "F"), row("TST101", "B")])
        self.assertEqual(improved.grades, {"TST101": "B"})
        self.assertEqual(improved.gpa, 3.0)
        self.assertEqual(improved.completed_hours, 3)

        # D then A -> hours counted once, not 6
        passed_twice = standing([row("TST101", "D"), row("TST101", "A")])
        self.assertEqual(passed_twice.gpa, 4.0)
        self.assertEqual(passed_twice.completed_hours, 3)

        # C- then D -> latest counts (not best!)
        worse = standing([row("TST101", "C-"), row("TST101", "D")])
        self.assertEqual(worse.grades, {"TST101": "D"})
        self.assertEqual(worse.gpa, 1.0)
        self.assertEqual(worse.completed_hours, 3)
        self.assertTrue(worse.on_probation)

        # D then F -> latest is F, so completed hours drop to 0
        failed_retake = standing([row("TST101", "D"), row("TST101", "F")])
        self.assertEqual(failed_retake.grades, {"TST101": "F"})
        self.assertEqual(failed_retake.gpa, 0.0)
        self.assertEqual(failed_retake.completed_hours, 0)

        # F then F -> F counts once in GPA denominator, not twice
        two_fs = standing([row("TST101", "F"), row("TST101", "F"), row("TST102", "A")])
        self.assertEqual(two_fs.gpa, 2.0)
        self.assertEqual(two_fs.completed_hours, 3)

        # Three attempts -> only the latest counts
        three = standing([row("TST101", "F"), row("TST101", "D"), row("TST101", "B+")])
        self.assertEqual(three.grades, {"TST101": "B+"})
        self.assertEqual(three.gpa, 3.3)
        self.assertEqual(three.completed_hours, 3)

    def test_hours_come_from_the_attempt_that_counts(self):
        self.assertEqual(standing([row("TST101", "B", hours=3), row("TST101", None, hours=6)]).completed_hours, 3)

    def test_failed_before_and_taking_it_again(self):
        now = standing([row("TST101", "B"), row("TST102", "F", in_progress=True)])
        self.assertEqual((now.gpa, now.completed_hours, now.in_progress), (1.5, 3, frozenset({"TST102"})))
        asked = standing([row("TST101", "B"), row("TST102", "F", in_progress=True, unclear=("grade",))])
        self.assertEqual((asked.gpa, asked.in_progress), (3.0, frozenset({"TST102"})))

    def test_non_final_or_in_progress_repeat_keeps_prior_grade(self):
        # Withdrawing from a repeat does not erase a prior final grade
        w_after_d = standing([row("TST101", "D"), row("TST101", "W")])
        self.assertEqual(w_after_d.grades, {"TST101": "D"})
        self.assertEqual(w_after_d.gpa, 1.0)
        self.assertEqual(w_after_d.completed_hours, 3)

        # Incomplete on a repeat does not erase a prior F
        i_after_f = standing([row("TST101", "F"), row("TST101", "I")])
        self.assertEqual(i_after_f.grades, {"TST101": "F"})
        self.assertEqual(i_after_f.gpa, 0.0)
        self.assertEqual(i_after_f.completed_hours, 0)

        # Final grade after W replaces W
        b_after_w = standing([row("TST101", "W"), row("TST101", "B")])
        self.assertEqual(b_after_w.grades, {"TST101": "B"})
        self.assertEqual(b_after_w.gpa, 3.0)
        self.assertEqual(b_after_w.completed_hours, 3)

        # Currently repeating a D course: prior grade stays, course is also in_progress
        ip_retake = standing([row("TST101", "D"), row("TST101", None, in_progress=True)])
        self.assertEqual(ip_retake.grades, {"TST101": "D"})
        self.assertEqual(ip_retake.in_progress, frozenset({"TST101"}))
        self.assertEqual(ip_retake.gpa, 1.0)
        self.assertEqual(ip_retake.completed_hours, 3)

        # P replacing earlier F removes F from GPA and counts completed hours
        p_after_f = standing([row("TST101", "F"), row("TST101", "P"), row("TST102", "B")])
        self.assertEqual(p_after_f.gpa, 3.0)
        self.assertEqual(p_after_f.completed_hours, 6)

    def test_probation_threshold_article_5(self):
        # 1.7 < 2.0 -> on probation
        below = standing([row("TST101", "C-")])
        self.assertEqual(below.gpa, 1.7)
        self.assertTrue(below.on_probation)

        # Exactly 2.0 -> not on probation
        at_threshold = standing([row("TST101", "C")])
        self.assertEqual(at_threshold.gpa, 2.0)
        self.assertFalse(at_threshold.on_probation)

        # Empty plan -> no GPA, not on probation
        empty = standing([])
        self.assertEqual(empty, Standing(grades={}, gpa=None, on_probation=False, completed_hours=0))

    def test_rounding_never_lifts_gpa_over_rule_limits(self):
        # 249h of C (2.0) + 1h of D (1.0) = 499 / 250 = 1.996 -> must stay below 2.0 and on probation
        near_probation = standing([row("TST101", "C", hours=249), row("TST102", "D", hours=1)])
        self.assertLess(near_probation.gpa, 2.0)
        self.assertEqual(near_probation.gpa, 1.996)
        self.assertTrue(near_probation.on_probation)

        # 249h of B (3.0) + 1h of C (2.0) = 749 / 250 = 2.996 -> must stay below 3.0 (no overload)
        near_overload = standing([row("TST101", "B", hours=249), row("TST102", "C", hours=1)])
        self.assertLess(near_overload.gpa, 3.0)
        self.assertEqual(near_overload.gpa, 2.996)
        self.assertFalse(near_overload.on_probation)

        # Verify rules.check() enforces both limits on these standings
        catalog = {f"C{n}": Course(f"C{n}", f"C{n}", 3, 2) for n in range(1, 8)}
        five = [Section(f"C{n}", "1") for n in range(1, 6)]   # 15 hours
        seven = [Section(f"C{n}", "1") for n in range(1, 8)]  # 21 hours
        self.assertEqual([v.rule for v in check(five, near_probation, catalog, five)], ["R4"])
        self.assertEqual([v.rule for v in check(seven, near_overload, catalog, seven, advisor_approved=True)], ["R4"])

    def test_hours_fallback_to_catalog_and_missing_hours(self):
        # Missing hours in plan row falls back to catalog (e.g. Military Science)
        result = standing([row("TST101", "A", hours=None)], catalog=COURSES)
        self.assertEqual(result.gpa, 4.0)
        self.assertEqual(result.completed_hours, 3)

        # Untaken / W / I / in-progress with missing hours do not fail
        ignored = standing([
            row("TST101", None, hours=None),
            row("TST102", "W", hours=None),
            row("TST103", "I", hours=None),
            row("TST104", None, hours=None, in_progress=True),
        ])
        self.assertIsNone(ignored.gpa)
        self.assertEqual(ignored.completed_hours, 0)

        # Graded course with missing hours and no catalog entry raises ValueError
        with self.assertRaises(ValueError):
            standing([row("TST101", "B", hours=None)])

        # Zero-credit course stays 0 (no catalog fallback, no ValueError, no ZeroDivisionError)
        zero_only = standing([row("TST101", "A", hours=0)], catalog=COURSES)
        self.assertIsNone(zero_only.gpa)
        self.assertEqual(zero_only.completed_hours, 0)
        self.assertFalse(zero_only.on_probation)

        zero_plus_graded = standing([row("TST101", "A", hours=0), row("TST102", "B", hours=3)], catalog=COURSES)
        self.assertEqual(zero_plus_graded.gpa, 3.0)
        self.assertEqual(zero_plus_graded.completed_hours, 3)

        # Negative or boolean hours raise ValueError
        for bad_hours in (-1, True, 3.0):
            with self.subTest(hours=bad_hours), self.assertRaises(ValueError):
                standing([row("TST101", "B", hours=bad_hours)])

    def test_graduation_hours_and_iterator_input(self):
        rows = iter([row("TST101", "B", hours=3), row("TST102", "A", hours=3)])
        result = standing(rows, graduation_hours=GRADUATION_HOURS)
        self.assertEqual(result.completed_hours, 6)
        self.assertEqual(result.hours_to_graduate, 126)

        done = standing([row("TST101", "A", hours=3)], graduation_hours=2)
        self.assertEqual(done.hours_to_graduate, 0)

        with self.assertRaises(ValueError):
            standing([], graduation_hours=-5)

    def test_resolve_repeats_helper(self):
        grades, ip = resolve_repeats([
            row("TST101", "F"),
            row("TST101", "C+"),
            row("TST102", None, in_progress=True),
            row("TST103", None),
        ])
        self.assertEqual(grades, {"TST101": "C+"})
        self.assertEqual(ip, frozenset({"TST102"}))

    def test_standing_works_directly_with_rules_check(self):
        catalog = {f"C{n}": Course(f"C{n}", f"C{n}", 3, 2) for n in range(1, 7)}
        catalog["C6"] = Course("C6", "C6", 3, 2, min_completed_hours=6)
        sections = [Section(f"C{n}", "1") for n in range(1, 6)]  # 15 hours

        probation_standing = standing([row("X1", "D", hours=3)])
        self.assertTrue(probation_standing.on_probation)
        broken = [v.rule for v in check(sections, probation_standing, catalog, sections)]
        self.assertEqual(broken, ["R4"])  # probation caps at 12 hours

        ready_standing = standing([row("X1", "B", hours=3), row("X2", "P", hours=3)])
        self.assertEqual(ready_standing.completed_hours, 6)
        s_with_c6 = [Section(f"C{n}", "1") for n in (1, 2, 3, 6)]  # 12 hours, includes 6CH prereq
        self.assertEqual(check(s_with_c6, ready_standing, catalog, s_with_c6), [])


if __name__ == "__main__":
    unittest.main()
