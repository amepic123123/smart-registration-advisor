"""Unit and HTTP privacy tests for Rate My Condition (/condition). Made-up students only."""
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from advice import _it_majors
from app import create_app, get_db
from condition import classify_year, detect_major, evaluate_condition, load_advisory_plans
from eligibility import decide
from gpa import standing
from importer import load_catalog, load_timetable
from models import Course, Meeting, PlanRow, Section, Standing
from pdf_reader import PDFPlan
from store import save_dataset, save_plan

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "hackathon-student-pack"


class ConditionEngineTests(unittest.TestCase):
    def setUp(self):
        self.advisory = load_advisory_plans()
        self.catalog = load_catalog(PACK / "catalog.csv")
        self.timetable = load_timetable(PACK / "timetable_2026-2.csv")
        self.prereq_catalog = {**_it_majors(), **self.catalog}

    def test_advisory_dataset_integrity(self):
        for key in ("cs", "se", "cis"):
            major = self.advisory["majors"][key]
            self.assertEqual(major["total_hours"], 132)
            self.assertEqual(set(major["years"]), {"1", "2", "3", "4"})
            seen = set()
            year_sum = 0
            for y in ("1", "2", "3", "4"):
                yr = major["years"][y]
                comp_hours = sum(c["hours"] for c in yr["courses"])
                self.assertEqual(comp_hours + yr["elective_hours"], yr["target_hours"], f"{key} year {y}")
                year_sum += yr["target_hours"]
                for c in yr["courses"]:
                    self.assertNotIn(c["code"], seen, f"duplicate {c['code']} in {key}")
                    seen.add(c["code"])
            self.assertEqual(year_sum, 132, key)

    def test_classify_year_boundaries(self):
        expected = [
            (-5, 1), (0, 1), (32, 1),
            (33, 2), (65, 2),
            (66, 3), (98, 3),
            (99, 4), (132, 4), (140, 4),
        ]
        for hours, year in expected:
            with self.subTest(hours=hours):
                self.assertEqual(classify_year(hours), year)

    def test_major_detection_and_override_and_catalog_fallback(self):
        self.assertEqual(detect_major({"1910011100", "2010031260", "2010031273"}, self.catalog), ("se", True))
        self.assertEqual(detect_major({"1910011100", "1802051101", "151002374"}, self.catalog), ("cis", True))
        self.assertEqual(detect_major({"1910011100", "1910011240", "110408240"}, self.catalog), ("cs", True))

        # Manual override for Year-1 shared courses
        self.assertEqual(detect_major({"1910011100"}, self.catalog, requested_major="se"), ("se", False))
        self.assertEqual(detect_major({"1910011100"}, self.catalog, requested_major="cis"), ("cis", False))

        # Non-IT custom catalog with Course.year falls back to "catalog"
        custom_cat = {
            "MED101": Course("MED101", "تشريح 1", 3, 2, year=1),
            "MED201": Course("MED201", "وظائف أعضاء", 3, 3, prerequisites=("MED101",), year=2),
            "MED301": Course("MED301", "علم الأدوية", 3, 4, prerequisites=("MED201",), year=3),
            "MED401": Course("MED401", "تدريب سريري", 3, 2, year=4),
        }
        self.assertEqual(detect_major({"MED101"}, custom_cat), ("catalog", True))
        st = Standing({"MED201": "B"}, gpa=3.0, completed_hours=36)
        rep = evaluate_condition(PDFPlan((PlanRow("MED201", "وظائف أعضاء", 3, "B"),), 3.0, 36), st, custom_cat, ())
        self.assertEqual(rep.major_key, "catalog")
        self.assertEqual(rep.student_year, 2)
        self.assertEqual([c.code for c in rep.overdue_courses], ["MED101"])

    def test_on_track_vs_late_and_bottleneck_priority_ranking(self):
        # Year-2 student (45h) who completed all Year-1 CS compulsory courses -> on_track
        cs_y1 = self.advisory["majors"]["cs"]["years"]["1"]["courses"]
        grades_y1 = {c["code"]: "B" for c in cs_y1}
        status_ok = Standing(grades=grades_y1, gpa=3.0, completed_hours=45)
        rows_ok = tuple(PlanRow(c["code"], c["name"], c["hours"], "B") for c in cs_y1)
        report_ok = evaluate_condition(
            PDFPlan(rows_ok, 3.0, 45), status_ok, self.catalog, self.timetable,
            decide(status_ok, self.catalog, self.timetable), prereq_catalog=self.prereq_catalog,
        )
        self.assertEqual(report_ok.student_year, 2)
        self.assertEqual(report_ok.verdict, "on_track")
        self.assertEqual(report_ok.overdue_courses, ())

        # Year-2 student missing only 1 leaf Year-1 course (121601101, 3h, 0 unlocks) -> slightly_late
        grades_slight = {c["code"]: "B" for c in cs_y1 if c["code"] != "121601101"}
        status_slight = Standing(grades=grades_slight, gpa=3.0, completed_hours=36)
        rows_slight = tuple(PlanRow(code, code, 3, "B") for code in grades_slight)
        report_slight = evaluate_condition(
            PDFPlan(rows_slight, 3.0, 36), status_slight, self.catalog, self.timetable,
            decide(status_slight, self.catalog, self.timetable), requested_major="cs", prereq_catalog=self.prereq_catalog,
        )
        self.assertEqual(report_slight.verdict, "slightly_late")
        self.assertEqual([c.code for c in report_slight.overdue_courses], ["121601101"])

        # Year-3 student (72h) missing Year-1 1910011123 (التصميم المنطقي) + Year-2 1910011250, 151002240, 1714041117 -> late
        cs_y2 = self.advisory["majors"]["cs"]["years"]["2"]["courses"]
        missing = {"1910011123", "1910011250", "151002240", "1714041117"}
        grades_late = {c["code"]: "B" for c in (*cs_y1, *cs_y2) if c["code"] not in missing}
        grades_late["1910011240"] = "B"  # CS marker
        status_late = Standing(grades=grades_late, gpa=3.0, completed_hours=72)
        rows_late = tuple(PlanRow(code, code, 3, "B") for code in grades_late)
        decisions_late = decide(status_late, self.catalog, self.timetable)
        report_late = evaluate_condition(
            PDFPlan(rows_late, 3.0, 72), status_late, self.catalog, self.timetable,
            decisions_late, prereq_catalog=self.prereq_catalog,
        )
        self.assertEqual(report_late.student_year, 3)
        self.assertEqual(report_late.verdict, "late")
        overdue_codes = [c.code for c in report_late.overdue_courses]
        # Year-1 1910011123 must come before Year-2 courses; Year-2 bottleneck 1910011250 must come before leaf 1714041117
        self.assertEqual(overdue_codes[0], "1910011123")
        self.assertLess(overdue_codes.index("1910011250"), overdue_codes.index("1714041117"))
        by_code = {c.code: c for c in report_late.overdue_courses}
        self.assertGreater(by_code["1910011250"].unlocks_count, by_code["1714041117"].unlocks_count)

    def test_aliases_equivalents_and_gpa_free_p_plan(self):
        # Legacy aliases 191001240 -> 1910011240 and 111002490 -> 1910011480 + custom plan.equivalents
        rows = (
            PlanRow("191001240", "نظرية الحسابات", 3, "P"),
            PlanRow("111002490", "التدريب الميداني", 3, "P"),
            PlanRow("ALT_PROG", "مقدمة في البرمجة", 3, "P"),
            PlanRow("1910011110", "برمجة كينونية 1", 3, None, in_progress=True),
        )
        plan = PDFPlan(rows, None, 9, equivalents=(("ALT_PROG", "1910011100"),), is_tree=True)
        st = standing(rows, self.catalog)
        self.assertIsNone(st.gpa)
        self.assertEqual(st.completed_hours, 9)

        rep = evaluate_condition(
            plan, st, self.catalog, self.timetable,
            requested_major="cs", prereq_catalog=self.prereq_catalog,
        )
        all_items = {c.code: c for y in rep.years for c in (*y.taken, *y.in_progress, *y.untaken)}
        self.assertEqual(all_items["1910011240"].state, "taken")
        self.assertEqual(all_items["1910011480"].state, "taken")
        self.assertEqual(all_items["1910011100"].state, "taken")
        self.assertEqual(all_items["1910011110"].state, "in_progress")
        self.assertEqual(rep.in_progress_hours, 3)


class ConditionPageTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = create_app({"TESTING": True, "INSTANCE_PATH": directory.name})
        self.client = self.app.test_client()
        self.catalog = load_catalog(PACK / "catalog.csv")
        self.timetable = load_timetable(PACK / "timetable_2026-2.csv")
        with self.app.app_context(), get_db() as db:
            db.executemany(
                "INSERT INTO users VALUES (?, ?, 'hash', ?)",
                [(1, "s1", "student"), (2, "s2", "student"), (3, "staff", "admin"), (4, "adv", "advisor")],
            )
            db.executemany(
                "INSERT INTO student_identity VALUES (?, ?, ?)",
                [(1, "أمل الاختبارية", "202611111"), (2, "رامي التجريبي", "202622222")],
            )
            self.dataset_id = save_dataset(db, self.catalog, self.timetable)

    def login(self, user_id):
        with self.client.session_transaction() as session:
            session.clear()
            session.update(user_id=user_id, csrf_token="tok")

    def save_confirmed(self, user_id, plan: PDFPlan):
        with self.app.app_context(), get_db() as db:
            pid = save_plan(db, user_id, self.dataset_id, plan)
            save_plan(db, user_id, self.dataset_id, plan, plan_id=pid, confirmed=True)

    def test_privacy_and_access_control(self):
        # Unauthenticated redirects to /login
        self.assertEqual(self.client.get("/condition").location, "/login")

        # Student without confirmed plan sees not_ready page
        self.login(1)
        self.assertIn("ابدأ بخطتك", self.client.get("/condition").text)

        # Admin and advisor both receive 404
        for role_user in (3, 4):
            self.login(role_user)
            self.assertEqual(self.client.get("/condition").status_code, 404)

        # Two students with different confirmed plans never see each other's data or PII
        advisory = load_advisory_plans()
        cs_y1 = advisory["majors"]["cs"]["years"]["1"]["courses"]
        plan_s1 = PDFPlan(
            tuple(PlanRow(c["code"], c["name"], c["hours"], "B") for c in cs_y1)
            + (PlanRow("1910011240", "نظرية الحسابات", 3, "B"), PlanRow("1714041118", "التربية الوطنية", 3, "B")),
            3.0, 35,
        )
        plan_s2 = PDFPlan((PlanRow("1910011100", "مقدمة في البرمجة", 3, "P"),), None, 3, is_tree=True)
        self.save_confirmed(1, plan_s1)
        self.save_confirmed(2, plan_s2)

        with patch("ai_client.urllib.request.urlopen", side_effect=AssertionError("condition must not call AI")):
            self.login(1)
            resp1 = self.client.get("/condition")
            self.assertEqual(resp1.status_code, 200)
            self.assertTrue(resp1.cache_control.no_store)
            self.assertIn("السنة الثانية", resp1.text)
            self.assertIn('data-rafeeq="happy"', resp1.text)
            self.assertIn("وضعي الدراسي", resp1.text)
            self.assertNotIn("//", resp1.text.replace("<!doctype html>", ""))
            for pii in ("أمل الاختبارية", "202611111", "رامي التجريبي", "202622222"):
                self.assertNotIn(pii, resp1.text)

            self.login(2)
            resp2 = self.client.get("/condition")
            self.assertEqual(resp2.status_code, 200)
            self.assertTrue(resp2.cache_control.no_store)
            self.assertIn("السنة الأولى", resp2.text)
            self.assertIn("ناجح", resp2.text)
            self.assertNotIn("35 من 132", resp2.text)
            for pii in ("أمل الاختبارية", "202611111", "رامي التجريبي", "202622222"):
                self.assertNotIn(pii, resp2.text)

    def test_late_student_alert_major_switch_and_one_tap_schedule_jump(self):
        # Year-3 student (72h) missing Year-1 1910011123 and Year-2 1910011250, 151002240, 1714041117
        advisory = load_advisory_plans()
        cs_y1 = advisory["majors"]["cs"]["years"]["1"]["courses"]
        cs_y2 = advisory["majors"]["cs"]["years"]["2"]["courses"]
        missing = {"1910011123", "1910011250", "151002240", "1714041117"}
        rows = tuple(
            PlanRow(c["code"], c["name"], c["hours"], "B")
            for c in (*cs_y1, *cs_y2) if c["code"] not in missing
        ) + (
            PlanRow("UNIELEC1", "اختياري جامعة 1", 3, "B"),
            PlanRow("UNIELEC2", "اختياري جامعة 2", 3, "B"),
            PlanRow("UNIELEC3", "اختياري جامعة 3", 3, "B"),
            PlanRow("UNIELEC4", "اختياري جامعة 4", 3, "B"),
            PlanRow("UNIELEC5", "اختياري جامعة 5", 3, "B"),
            PlanRow("UNIELEC6", "اختياري جامعة 6", 3, "B"),
            PlanRow("UNIELEC7", "اختياري جامعة 7", 3, "B"),
            PlanRow("UNIELEC8", "اختياري جامعة 8", 3, "B"),
        )
        self.save_confirmed(1, PDFPlan(rows, 3.0, 71))

        self.login(1)
        page = self.client.get("/condition")
        self.assertEqual(page.status_code, 200)
        self.assertIn('role="alert"', page.text)
        self.assertIn("السنة الثالثة", page.text)
        self.assertIn("ابنِ جدولي بأولوية هذه المواد", page.text)
        self.assertIn("أنت متأخر عن الخطة", page.text)
        self.assertLess(page.text.index("سجّل هذه أولًا"), page.text.index("كل المواد حسب السنة"))
        self.assertEqual(page.text.count("data-open"), 1)  # the student's own year opens first

        # Manual major switcher (?major=se) + invalid query parameter falls back safely
        se_page = self.client.get("/condition?major=se")
        self.assertEqual(se_page.status_code, 200)
        self.assertIn("هندسة البرمجيات", se_page.text)
        bad_major = self.client.get("/condition?major=invalid-major")
        self.assertEqual(bad_major.status_code, 200)

        # One-tap jump from /condition priority form to /schedule/results
        form_html = page.text.split('action="/schedule/results"', 1)[1].split("</form>", 1)[0]
        values = re.findall(r'name="value" value="([^"]+)"', form_html)
        self.assertTrue(values)
        res = self.client.post("/schedule/results", data={
            "csrf_token": "tok",
            "hours": "",
            "type": ["include_course"] * len(values),
            "value": values,
            "kind": ["preference"] * len(values),
        })
        self.assertEqual(res.status_code, 200)
        self.assertIn("جداولك", res.text)


if __name__ == "__main__":
    unittest.main()
