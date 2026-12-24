import unittest
from dataclasses import replace

from eligibility import decide
from models import Course, Meeting, Section, Standing
from tests.samples import COURSES, SECTIONS


class EligibilityTests(unittest.TestCase):
    def choices(self, grades=None, **standing):
        return decide(Standing(grades or {}, **standing), COURSES, iter(SECTIONS))

    def articles(self, decision):
        return {reason.article for reason in decision.reasons}

    def test_all_courses_and_conditions(self):
        decisions = self.choices()
        self.assertEqual(set(decisions), set(COURSES))
        for choice in decisions.values():
            self.assertTrue(any(reason.text and reason.article for reason in choice.reasons))
        self.assertFalse(decisions["TST102"].allowed)
        self.assertIn(6, self.articles(decisions["TST102"]))
        self.assertTrue(decisions["TST103"].allowed)
        self.assertIn(7, self.articles(decisions["TST103"]))
        self.assertNotIn(7, self.articles(self.choices({"TST102": "D"})["TST103"]))
        self.assertTrue(decisions["TST104"].allowed)  # no meeting time

    def test_studying_and_conditional_prerequisite(self):
        decisions = self.choices(in_progress=frozenset({"TST101"}))
        self.assertFalse(decisions["TST101"].allowed)
        self.assertTrue(decisions["TST102"].allowed)
        self.assertTrue(any(r.article == 6 and "TST101" in r.text for r in decisions["TST102"].reasons))

    def test_repeat_and_passed_prerequisite(self):
        for grade, allowed in (("C", False), ("A", False), ("P", False), ("D", True), ("C-", True)):
            choices = self.choices({"TST101": grade})
            self.assertEqual(choices["TST101"].allowed, allowed)
            self.assertIn(12, self.articles(choices["TST101"]))
            self.assertTrue(choices["TST102"].allowed)
            self.assertNotIn(10, self.articles(choices["TST102"]))
        for grade in ("F", "I", "W"):
            self.assertFalse(self.choices({"TST101": grade})["TST102"].allowed)

    def test_every_section_is_full_or_invalid(self):
        full = Section("TST104", "1", seats=0)
        invalid = Section("TST104", "2", (Meeting("monday", 500, 550), Meeting("monday", 549, 601)))
        choice = decide(Standing({}), COURSES, [full, invalid])["TST104"]
        self.assertFalse(choice.allowed)
        self.assertTrue({9, 10} <= self.articles(choice))
        for seats in (None, 1):
            choice = decide(Standing({}), COURSES, [full, Section("TST104", "3", seats=seats)])["TST104"]
            self.assertTrue(choice.allowed)
            self.assertNotIn(10, self.articles(choice))

    def test_hours_and_completed_group(self):
        catalog = dict(COURSES, TST104=replace(COURSES["TST104"], min_completed_hours=90, requirement="اختياري"))
        decision = decide(Standing({}, completed_hours=89), catalog, SECTIONS)["TST104"]
        self.assertFalse(decision.allowed)
        self.assertIn(6, self.articles(decision))
        for totals, allowed in (((6, 6), False), ((9, 6), False), ((5, 6), True), ((6, None), True)):
            decision = decide(Standing({}, completed_hours=90), catalog, SECTIONS, {"اختياري": totals})["TST104"]
            self.assertEqual(decision.allowed, allowed)
            self.assertEqual(17 in self.articles(decision), not allowed)

    def test_other_number_is_never_an_offer(self):
        course = Course("P1", "مشروع التخرج (2)", 3, 2)
        for title in ("مشروع التخرج ٢", "مشروع التخرح 2"):
            result = decide(Standing({}), {"P1": course}, [Section("P2", "1"), Section("P3", "1")],
                            timetable_names={"P2": title, "P3": "مشروع التخرج 1"})
            self.assertEqual(list(result), ["P1"])
            self.assertFalse(result["P1"].allowed)
            self.assertEqual(self.articles(result["P1"]), {8})
            text = " ".join(r.text for r in result["P1"].reasons)
            self.assertIn("P2", text)
            self.assertNotIn("P3", text)
