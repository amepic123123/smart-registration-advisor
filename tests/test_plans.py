import shutil
import unittest
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import create_app, get_db
from eligibility import decide
from gpa import UNIVERSITY_POINTS, scale_for, standing
from importer import load_catalog, load_timetable
from models import PlanRow, Request
from ocr_reader import TableNotFound
from pdf_reader import NoText, PDFPlan, read_pdf
from plan_matcher import match, trust_marks
from plans import _totals
from solver import build
from store import current_dataset, load_plan, save_dataset
from tests.samples import COURSES, SECTIONS

ROW = PlanRow("TST101", COURSES["TST101"].name, 3, "B")
PLAN = PDFPlan((ROW,), 3.0, 3)


class PlanTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = create_app({"TESTING": True, "INSTANCE_PATH": temp.name})
        self.client = self.app.test_client()
        with self.app.app_context(), get_db() as db:
            db.executemany("INSERT INTO users VALUES (?, ?, 'hash', ?)",
                           [(1, "one", "student"), (2, "two", "student"), (3, "staff", "admin")])
            save_dataset(db, COURSES, SECTIONS)
        self.login(1)

    def login(self, user):
        with self.client.session_transaction() as session:
            session.clear()
            session.update(user_id=user, csrf_token="test")

    def post(self, path, **fields):
        return self.client.post(path, data=dict(fields, csrf_token="test"))

    def upload(self, data=b"%PDF-1.7", name="untrusted.png"):
        return self.post("/plan", file=(BytesIO(data), name))

    def draft(self, plan=PLAN):
        with patch("plans.read_pdf", return_value=plan):
            response = self.upload()
        self.assertEqual(response.status_code, 302)
        return response.location

    def test_a_course_the_student_is_not_studying(self):
        now = [PlanRow(f"99000020{i}", f"مادة {i}", 3, None, True) for i in range(8)]
        # Passed in one major and "studying" in the other: the pass wins. A fail with a new attempt stays as it is.
        path = self.draft(PDFPlan((ROW, replace(ROW, grade=None, in_progress=True), *now), 3.0, 3))
        page = self.client.get(path).text
        self.assertIn("24 ساعة", page)
        self.assertNotIn('name="row-1-in_progress" value="1" checked', page)
        self.assertIn("راجع المواد التي تدرسها الآن", self.post(path, action="confirm").text)
        self.assertEqual(self.post(path, action="confirm", **{f"row-{i}-in_progress": "0" for i in range(2, 10)}).status_code, 302)
        self.assertNotIn("24 ساعة", self.client.get(path).text)
        # A confirmed plan is corrected through a copy, by its owner only.
        for user in (2, 3):
            self.login(user)
            self.assertEqual(self.post(path, action="edit").status_code, 404)
        self.login(1)
        copy = self.post(path, action="edit").location
        self.assertNotEqual(copy, path)
        self.assertIn("تأكيد خطتي", self.client.get(copy).text)
        failed = trust_marks(PDFPlan((replace(ROW, grade="F"), replace(ROW, grade=None, in_progress=True)), 3.0, 3))
        self.assertTrue(failed.rows[1].in_progress)

    def test_dataset_round_trip_and_bad_shape(self):
        with self.app.app_context(), get_db() as db:
            self.assertEqual(current_dataset(db), (1, COURSES, SECTIONS))
            db.execute("INSERT INTO datasets (catalog, timetable) VALUES ('[]', '[{}]')")
            with self.assertRaises(ValueError):
                current_dataset(db)

    def test_no_data(self):
        with self.app.app_context(), get_db() as db:
            db.execute("DELETE FROM datasets")
            self.assertIsNone(current_dataset(db))
        self.assertIn("لم تجهز", self.client.get("/plan").text)
        self.assertIn("لم تجهز", self.upload().text)

    def test_private_review_read_and_write(self):
        url = self.draft()
        self.assertEqual(self.client.get(url).status_code, 200)
        for other in (2, 3):
            self.login(other)
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.post(url, action="confirm").status_code, 404)
            self.assertNotIn(url, self.client.get("/plan").text)
        self.assertEqual(self.client.get("/plan").status_code, 404)
        self.assertEqual(self.upload().status_code, 404)

    def test_confirmation_and_replacement(self):
        url = self.draft()
        self.assertEqual(self.post(url, action="save").status_code, 200)
        with self.app.app_context():
            self.assertIsNone(load_plan(get_db(), 1))
            self.assertEqual(load_plan(get_db(), 1, review=True), PLAN)
        self.assertEqual(self.post(url, action="confirm").location, url)
        self.assertIn('data-rafeeq="happy"', self.client.get(url).text)
        self.assertEqual(self.post(url, action="save").status_code, 409)
        new = PDFPlan((replace(ROW, grade="D"),), 1.0, 3)
        second = self.draft(new)
        with self.app.app_context():
            self.assertEqual(load_plan(get_db(), 1), PLAN)
            self.assertIsNone(load_plan(get_db(), 2))
            self.assertNotIn("untrusted", get_db().execute(
                "SELECT data FROM plans WHERE student_id=1").fetchone()[0])
        self.post(second, action="confirm")
        with self.app.app_context():
            self.assertEqual(load_plan(get_db(), 1), new)

    def test_scale_is_the_one_that_gives_the_printed_average(self):
        rows = (PlanRow("X1", "مادة أولى", 3, "A+"), PlanRow("X2", "مادة ثانية", 3, "A"), PlanRow("X3", "مادة ثالثة", 3, "D"))
        for printed, university in ((3.08, True), (3.0, False), (2.0, False), (None, False)):  # both scales, no match, not printed
            plan = PDFPlan(rows, printed, 9)
            points = scale_for(plan, rows)
            self.assertEqual(points is UNIVERSITY_POINTS, university)
            self.assertEqual(standing(rows, points=points).gpa, 3.08 if university else 3.0)
            page = self.client.get(self.draft(plan)).text
            self.assertEqual("بسلم الجامعة الهاشمية (" in page, university)
            self.assertEqual("accept_difference" in page, printed == 2.0)

    def test_old_number_with_the_new_one_under_it(self):
        url = self.draft(replace(PLAN, rows=(replace(ROW, code="999999999"),), equivalents=(("999999999", "TST101"),)))
        self.assertNotIn("999999999", self.client.get(url).text)
        self.assertEqual(self.post(url, action="confirm").location, url)
        with self.app.app_context():
            self.assertEqual(load_plan(get_db(), 1).rows, (ROW,))

    def test_question_cannot_be_skipped(self):
        url = self.draft(PDFPlan((replace(ROW, grade="س", unclear=("grade",)),), 3.0, 3))
        self.assertIn("answer-0-grade", self.client.get(url).text)
        for fields in ({}, {"answer-0-grade": "E"}, {"row-0-grade": "B"}):
            self.assertIn('role="alert"', self.post(url, action="confirm", **fields).text)
            with self.app.app_context():
                self.assertIsNone(load_plan(get_db(), 1))
        self.post(url, action="save", **{"answer-0-grade": "B"})
        self.assertEqual(self.post(url, action="confirm").location, url)

    def test_edit_recalculate_and_mismatch(self):
        url = self.draft()
        changed = self.post(url, action="confirm", **{"row-0-grade": "A"})
        self.assertIn("4.00", changed.text)
        self.assertIn("accept_difference", changed.text)
        self.assertEqual(self.post(url, action="confirm").status_code, 200)
        with self.app.app_context():
            self.assertIsNone(load_plan(get_db(), 1))
        self.assertEqual(self.post(url, action="confirm", accept_difference="yes").location, url)
        with self.app.app_context():
            self.assertEqual(load_plan(get_db(), 1).rows[0].grade, "A")

    def test_hostile_course_name_is_text(self):
        url = self.draft(PDFPlan((replace(ROW, name="<script>alert(42)</script>"),), None, None))
        page = self.client.get(url).text
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("<script>alert", page)

    def test_upload_errors_and_cleanup(self):
        self.assertEqual(self.upload(b"not a PDF", "fake.pdf").status_code, 400)
        for extra in (1, 100000):
            response = self.upload(b"x" * (10*1024*1024 + extra))
            self.addCleanup(response.request.input_stream.close)
            self.assertEqual(response.status_code, 413)
        with patch("plans.read_image", side_effect=TableNotFound()) as reader:
            response = self.upload(b"\xff\xd8\xff", "fake.pdf")
            self.assertIn("قصّ الصورة", response.text)
            self.assertFalse(Path(reader.call_args.args[0]).exists())
        with patch("plans.read_pdf", side_effect=ValueError("private")) as reader:
            response = self.upload()
            self.assertNotIn("private", response.text)
            self.assertFalse(Path(reader.call_args.args[0]).exists())

    def test_scanned_pdf(self):
        def render(args, **kwargs):
            self.assertEqual(args[0], "pdftoppm")
            Path(args[-1] + "-1.png").touch()
        with patch("plans.read_pdf", side_effect=NoText()), patch("plans.subprocess.run", render), \
                patch("plans.read_image", return_value=PLAN) as reader:
            self.assertEqual(self.upload().status_code, 302)
            self.assertFalse(reader.call_args.args[0].exists())


@unittest.skipUnless(shutil.which("pdftotext"), "needs Poppler")
class SampleTests(unittest.TestCase):
    """The totals the brief gives for the organizers' sample plans."""

    def test_totals_match_the_print(self):
        pack = Path(__file__).resolve().parent.parent / "hackathon-student-pack"
        for plan, catalog, gpa, hours in (("report-sample/plan-report.pdf", "report-sample/catalog.csv", 2.83, 110),
                                          ("plans/s1001-plan.pdf", "catalog.csv", 2.87, 50)):
            read, courses = read_pdf(pack / plan), load_catalog(pack / catalog)
            totals, mismatch = _totals(read, courses)
            self.assertEqual((totals.gpa, totals.completed_hours, mismatch), (gpa, hours, False))
            self.assertEqual([q for m in match(read.rows, courses) for q in m.questions], [])

    def test_finished_electives_are_not_suggested(self):
        pack = Path(__file__).resolve().parent.parent / "hackathon-student-pack" / "report-sample"
        read, courses, sections = read_pdf(pack / "plan-report.pdf"), load_catalog(pack / "catalog.csv"), load_timetable(pack / "timetable.csv")
        self.assertEqual([(g.completed, g.hours) for g in read.groups], [(15, 15), (9, 9), (21, 21), (65, 75), (9, 12)])
        student = replace(standing(read.rows, courses, 132), groups=read.groups)
        university, major = set(read.groups[1].codes), set(read.groups[4].codes)
        allowed = {code for code, d in decide(student, courses, sections).items() if d.allowed}
        self.assertTrue(university & {s.course_code for s in sections})  # offered, and still not suggested
        self.assertFalse(university & allowed)
        result = build(Request(12), student, courses, sections, allowed)
        self.assertTrue(result.schedules)
        for schedule in result.schedules:  # 3 hours are left in this part, so one course is enough
            self.assertEqual(len(major & {s.course_code for s in schedule.sections}), 1)
