import unittest
from dataclasses import replace

from models import Course, Group, PlanRow
from pdf_reader import PDFPlan
from plan_matcher import apply_answers, match, use_known_numbers
from rules import GRADES


A = Course("20104", "مقدمة في الإحصاء", 3, 2)
B = Course("30901", "علم البيانات", 2, 2)
CAT = {c.code: c for c in (A, B)}
ROW = PlanRow(A.code, A.name, 3, "B")


class MatcherTests(unittest.TestCase):
    def test_two_exact_clues_settle_a_blurred_name(self):
        course = Course("TST1", "مادة تجريبية", 3, 2)
        row = PlanRow("TST1", "مادة تجريبية", 3, "B", unclear=("name", "grade"))
        found = match((row,), {"TST1": course})
        self.assertEqual([q.field for q in found[0].questions], ["grade"])
        lower, = match((replace(row, code="tst1", unclear=("code",)),), {"TST1": course})
        self.assertEqual(apply_answers([lower], {})[0].code, "TST1")
        chosen, = match((replace(row, code="tst1", name="اسم مختلف تمامًا", unclear=()),), {"TST1": course})
        answers = {(0, q.field): "TST1" if q.field == "course" else "B" for q in chosen.questions}
        self.assertEqual(apply_answers([chosen], answers)[0].code, "TST1")
        self.assertEqual(apply_answers(found, {(0, "grade"): "B"})[0].unclear, ())
        other = match((replace(row, name="مادة أخرى"),), {"TST1": course})
        self.assertIn("name", [q.field for q in other[0].questions])

    def test_comparison_only_and_repeat_order(self):
        original = replace(ROW, code="٢٠١٠٤", name="مُقدّمه في الاحـصاء", grade="F")
        results = match([original, ROW], CAT)
        self.assertEqual([m.course for m in results], [A, A])
        self.assertFalse(any(m.questions for m in results))
        self.assertEqual(apply_answers(results, {}), (replace(original, code=ROW.code), ROW))  # the name stays as read

    def test_suggestions_require_confirmation(self):
        for row in (replace(ROW, code="2O104"), replace(ROW, code="2104"), replace(ROW, code="2?0104"),
                    replace(ROW, name="مقدمة في الإحصا")):
            with self.subTest(row=row):
                result, = match([row], CAT)
                self.assertEqual(result.course, A)
                self.assertEqual(result.row, row)
                self.assertIn(A.code, result.questions[0].options)
                self.assertEqual(apply_answers([result], {})[0].unclear, ("course",))
                self.assertEqual(apply_answers([result], {(0, "course"): A.code}), (ROW,))

    def test_conflict_never_picks_by_hours_alone(self):
        result, = match([replace(ROW, name=B.name)], CAT)
        self.assertIsNone(result.course)
        self.assertCountEqual(result.questions[0].options, (A.code, B.code))
        self.assertIn(B.name, result.questions[0].text)
        self.assertRaises(ValueError, apply_answers, [result], {(0, "course"): "FAKE"})
        self.assertRaises(ValueError, apply_answers, [result], {(0, "course"): B.code, (0, "hours"): 3})
        corrected, = apply_answers([result], {(0, "course"): B.code, (0, "hours"): 2})
        self.assertEqual(corrected, PlanRow(B.code, B.name, 2, "B"))

    def test_same_name_different_codes(self):
        other = replace(A, code="20105", hours=1)
        cat = {**CAT, other.code: other}
        result, = match([replace(ROW, code="2010")], cat)
        self.assertEqual(result.course, A)
        self.assertIn(other.code, result.questions[0].options)
        corrected, = apply_answers([result], {(0, "course"): other.code, (0, "hours"): 1})
        self.assertEqual(corrected, replace(ROW, code=other.code, hours=1))
        exact, = match([ROW], cat)
        self.assertEqual(exact.course, A)
        self.assertFalse(exact.questions)

    def test_either_number_of_a_course_is_enough(self):
        old = replace(ROW, code="99104")
        plan = PDFPlan((old, replace(ROW, code="88888", name="تاريخ الفن")), 3.0, 6, (Group("إجبارية", 6, 6, ("99104", "88888")),),
                       True, (("99104", A.code), ("88888", "77777")))
        found = use_known_numbers(plan, CAT, set())
        self.assertEqual([r.code for r in found.rows], [A.code, "88888"])  # neither number of the second is known
        self.assertEqual(found.groups[0].codes, (A.code, "88888"))
        self.assertEqual([m.questions for m in match(found.rows, CAT)], [(), ()])
        self.assertEqual(use_known_numbers(plan, CAT, {"77777"}).rows[1].code, "77777")  # offered this term
        printed = replace(plan, rows=(ROW,), equivalents=((A.code, "99104"),))
        self.assertEqual(use_known_numbers(printed, CAT, {"99104"}).rows, (ROW,))  # the printed number is already right

    def test_other_courses_of_a_renumbered_series(self):
        cat = {c.code: c for c in (Course("20001250", "تراكيب البيانات", 3, 2), Course("20001431", "نظام التشغيل", 3, 2))}
        pairs = (("10001250", "20001250"),)
        for name, hours, code in (("نظم التشغيل", 3, "20001431"), ("نظم التشغيل", 1, "10001431"), ("تاريخ الفن", 3, "10001431")):
            plan = PDFPlan((PlanRow("10001431", name, hours, "B"),), None, None, equivalents=pairs)
            self.assertEqual(use_known_numbers(plan, cat, set()).rows[0].code, code)

    def test_number_and_most_of_the_name_are_enough(self):
        course = Course("40101", "مبادئ هندسة البرمجيات", 3, 2)
        cat = {**CAT, course.code: course, "40102": Course("40102", "البرمجة الكينونية (2)", 3, 2)}
        for code, name, asks in ((course.code, "اساسيات هندسة البرمجيات", False), (course.code, "هندسة الطرق", True),
                                 ("40102", "البرمجة الكينونية (1)", True), (course.code, A.name, True)):
            self.assertEqual(bool(match([PlanRow(code, name, 3, "B")], cat)[0].questions), asks, name)

    def test_no_question_when_nothing_is_unclear(self):
        maths = Course("30101", "الرياضيات المتقطعة", 3, 2)
        cat = {**CAT, maths.code: maths}
        same = replace(ROW, code=maths.code, name="رياضيات متقطعة")
        result, = match([same], cat)
        self.assertEqual((result.course, result.row.name, result.questions), (maths, maths.name, ()))
        for row in (replace(same, name="رياضيات متقدمة"), replace(same, hours=2), replace(same, unclear=("name",)),
                    replace(same, name=A.name)):  # another subject, other hours, a blurred name, another course's name
            self.assertTrue(match([row], cat)[0].questions, row)
        far = PlanRow("99999", "تاريخ الفن", 3, "B")
        self.assertEqual(match([far], CAT)[0].questions, ())
        self.assertEqual(apply_answers(match([far], CAT), {}), (far,))
        for row in (replace(far, unclear=("code",)), replace(far, code="9999O"), replace(far, name="مقدمة في الإحصا"),
                    replace(far, code="2014", name="الإحصاء")):  # a lost digit and a cut name
            self.assertEqual(match([row], CAT)[0].questions[0].field, "course")
        self.assertEqual(match([replace(ROW, name=B.name, grade=None)], CAT)[0].questions, ())  # not taken yet

    def test_one_letter_or_a_second_number_is_no_question(self):
        catalog = {c.code: c for c in (
            Course("40101", "اللغة العربية / امتحان المستوى (استدراكي)", 3, 2), Course("40201", "الجبر الخطي", 3, 2),
            Course("40301", "جبر خطي", 3, 2), Course("40401", "برمجة كينونية 1", 3, 2), Course("40402", "برمجة كينونية 2", 3, 2))}
        def ask(code, name):
            return match([PlanRow(code, name, 3, "B")], catalog)[0].questions
        self.assertFalse(ask("40101", "لغة عربية / استدراكية"))
        self.assertFalse(ask("40201", "جبر خطي"))  # another course has this name, but number, hours and words all agree
        self.assertTrue(ask("40401", "برمجة كينونية 2"))
        self.assertTrue(ask("40401", "برمجة كينونية 3"))
        self.assertTrue(ask("40101", "لغة فرنسية / استدراكية"))

    def test_extra_word_is_another_course(self):
        catalog = {"40101": Course("40101", "اللغة العربية", 3, 2)}
        self.assertFalse(match([PlanRow("40105", "لغة عربية تطبيقية", 3, "B")], catalog)[0].questions)
        self.assertTrue(match([PlanRow("40105", "لغة عربية", 3, "B")], catalog)[0].questions)

    def test_outside_stays_outside(self):
        outside = PlanRow("2O104", "مقدمة في الإحصا", 3, "P")
        result, = match([outside], CAT)
        self.assertIsNone(result.course)
        self.assertEqual(len(result.questions[0].options), 1)
        self.assertEqual(apply_answers([result], {(0, "course"): result.questions[0].options[0]}), (outside,))

    def test_all_uncertainties_survive_partial_answers(self):
        row = replace(ROW, hours=None, grade=None, unclear=("code", "name", "hours", "grade", "term"))
        matches = match([ROW, row], CAT)
        questions = matches[1].questions
        # The number and the name both equal the catalog, so they need no question.
        self.assertEqual(tuple(q.field for q in questions), ("hours", "grade", "term"))
        self.assertTrue(all(q.row_index == 1 for q in questions))
        answers = {(1, "hours"): 3}
        partial = apply_answers(matches, answers)
        self.assertEqual(partial[1].unclear, ("grade", "term"))
        self.assertEqual(row.unclear, ("code", "name", "hours", "grade", "term"))
        answers.update({(1, "grade"): "B", (1, "term"): questions[-1].options[0]})
        self.assertEqual(apply_answers(matches, answers), (ROW, ROW))

    def test_marks_and_bad_answers(self):
        for mark in ("E", "أ+", "?"):
            matches = match([replace(ROW, grade=mark)], CAT)
            q, = matches[0].questions
            self.assertEqual(q.field, "grade")
            self.assertTrue(set(GRADES) <= set(q.options))
            self.assertRaises(ValueError, apply_answers, matches, {(0, "grade"): mark})
            self.assertEqual(apply_answers(matches, {(0, "grade"): "B"}), (ROW,))
        for mark in ("A+", "P", "W", "I", None):
            self.assertFalse(match([replace(ROW, grade=mark)], CAT)[0].questions)
        raw = replace(ROW, hours=1, unclear=("hours",))
        for bad in (True, -1, 7, "3.5", ""):
            self.assertRaises(ValueError, apply_answers, [raw], {(0, "hours"): bad})
        self.assertRaises(ValueError, apply_answers, [ROW], {(1, "name"): "X"})
        self.assertEqual(apply_answers([raw], {(0, "hours"): 3}), (ROW,))

    def test_wrong_credit_count(self):
        matches = match([replace(ROW, hours=1)], CAT)
        self.assertEqual(matches[0].questions[0].field, "hours")
        self.assertRaises(ValueError, apply_answers, matches, {(0, "hours"): 1})
        self.assertEqual(apply_answers(matches, {(0, "hours"): "3"}), (ROW,))

    def test_partial_answer_must_not_clear_identity_conflict(self):
        matches = match([replace(ROW, name=B.name, grade="أ+")], CAT)
        partial = apply_answers(matches, {(0, "grade"): "B"})
        self.assertEqual(partial[0].unclear, ("course", "hours"))
        retry = match(partial, CAT)
        self.assertEqual([q.field for q in retry[0].questions], ["course", "hours"])
        self.assertEqual(apply_answers(retry, {(0, "course"): A.code, (0, "hours"): 3}), (ROW,))
