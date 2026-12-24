"""Union academic advisor review (Article 18): opt-in sharing, overload approval, and strict privacy."""
import re
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ai_client import NotSent
from app import create_app, get_db
from models import Course, Meeting, PlanRow, Section
from pdf_reader import PDFPlan
from store import save_dataset, save_plan

# 8 courses (7 available + 1 passed) so an eligible student can build up to 21 hours.
COURSES = {
    **{f"TST{i}": Course(f"TST{i}", f"مادة تجريبية {i}", 3, 2) for i in range(1, 8)},
    "DONE1": Course("DONE1", "مادة منجزة", 3, 2),
}
DAYS = ("sunday", "monday", "tuesday", "wednesday", "thursday")
SECTIONS = tuple(
    Section(f"TST{i}", "1", (Meeting(DAYS[(i - 1) % 5], 540 + 90 * ((i - 1) // 5), 600 + 90 * ((i - 1) // 5)),), "A1")
    for i in range(1, 8)
)


class AdvisorReviewTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = create_app({"TESTING": True, "INSTANCE_PATH": directory.name})
        self.client = self.app.test_client()
        self.ai = patch("advice.understand", side_effect=NotSent("off")).start()
        self.addCleanup(patch.stopall)

        with self.app.app_context(), get_db() as db:
            db.execute("INSERT INTO users VALUES (1, 'student1', 'x', 'student')")
            db.execute("INSERT INTO student_identity VALUES (1, 'سارة التجريبية', '202699123')")
            db.execute("INSERT INTO users VALUES (2, 'student2', 'x', 'student')")
            db.execute("INSERT INTO student_identity VALUES (2, 'عمر التجريبي', '202688456')")
            db.execute("INSERT INTO users VALUES (3, 'staff', 'x', 'admin')")
            db.execute("INSERT INTO users VALUES (4, 'union_adv', 'x', 'advisor')")

    def as_user(self, user_id):
        with self.client.session_transaction() as session:
            session.clear()
            session.update(user_id=user_id, csrf_token="t")

    def post(self, path, **fields):
        return self.client.post(path, data=dict(fields, csrf_token="t"))

    def setup_plan(self, student_id=1, grade="B", printed_gpa=3.0):
        plan = PDFPlan((PlanRow("DONE1", "مادة منجزة", 3, grade),), printed_gpa, 3)
        with self.app.app_context():
            db = get_db()
            dataset = save_dataset(db, COURSES, SECTIONS)
            pid = save_plan(db, student_id, dataset, plan)
            save_plan(db, student_id, dataset, plan, plan_id=pid, confirmed=True)

    def save_first_schedule(self, hours=15, overload=False):
        extra = {"overload": "1"} if overload else {}
        page = self.post("/schedule/results", hours=str(hours), **extra).text
        form = page.split('action="/schedules"')[1].split("</form>")[0]
        shown = dict(re.findall(r'name="(hours|key|basis|agreed|overload)" value="([^"]*)"', form))
        res = self.post("/schedules", **shown)
        self.assertEqual(res.status_code, 302)
        return res.location

    def test_create_advisor_cli_and_login_redirect(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(args=["create-advisor", "adv_cli"], input="secret-pass\nsecret-pass\n")
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertNotIn("secret-pass", result.output)
        dup = runner.invoke(args=["create-advisor", "adv_cli"], input="secret-pass\nsecret-pass\n")
        self.assertNotEqual(dup.exit_code, 0)

        login_page = self.client.get("/login").text
        token = re.search(r'name="csrf_token" value="([^"]+)"', login_page)[1]
        res = self.client.post("/login", data={"username": "adv_cli", "password": "secret-pass", "csrf_token": token})
        self.assertEqual(res.location, "/advisor")
        inbox = self.client.get("/advisor")
        self.assertEqual(inbox.status_code, 200)
        self.assertTrue(inbox.cache_control.no_store)
        self.assertIn('href="/advisor"', inbox.text)
        self.assertNotIn('href="/admin/upload"', inbox.text)
        self.assertNotIn('href="/plan"', inbox.text)

    def test_unshared_schedule_stays_private_and_optional_under_18_hours(self):
        self.setup_plan(student_id=1, grade="B", printed_gpa=3.0)
        self.as_user(1)
        schedule_url = self.save_first_schedule(hours=15, overload=False)

        # Saved schedule <= 18h requires NO advisor approval and is NOT shared automatically.
        page = self.client.get(schedule_url).text
        self.assertIn("حفظنا جدولك: 15 ساعة", page)
        self.assertIn("مراجعة المرشد الأكاديمي اختيارية", page)
        self.assertIn("مشاركة الجدول مع المرشد للمراجعة (اختياري)", page)
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM reviews").fetchone()[0], 0)

        # Advisor sees nothing in inbox and gets 404 on every student/admin page.
        self.as_user(4)
        inbox = self.client.get("/advisor")
        self.assertEqual(inbox.status_code, 200)
        self.assertIn("لا توجد جداول مشاركة للمراجعة حاليًا", inbox.text)
        self.assertNotIn("مادة تجريبية", inbox.text)
        self.assertEqual(self.client.get("/advisor/reviews/1").status_code, 404)
        for forbidden in ("/plan", "/courses", "/schedule", "/what-if", "/guide", schedule_url, "/admin/upload", "/admin/courses"):
            with self.subTest(path=forbidden):
                self.assertEqual(self.client.get(forbidden).status_code, 404)

    def test_opt_in_share_approve_reject_unshare_and_no_identity_leak(self):
        self.setup_plan(student_id=1, grade="B", printed_gpa=3.0)
        self.as_user(1)
        schedule_url = self.save_first_schedule(hours=15, overload=False)

        # Student explicitly chooses to share schedule #1.
        self.assertEqual(self.post(f"{schedule_url}/share").location, schedule_url)
        self.assertIn("بانتظار مراجعة المرشد", self.client.get(schedule_url).text)

        # Advisor sees ONLY the shared schedule — zero student name, username, university number, or GPA.
        self.as_user(4)
        inbox = self.client.get("/advisor").text
        self.assertIn("طلب مراجعة #1", inbox)
        self.assertIn("مراجعة اختيارية", inbox)
        detail = self.client.get("/advisor/reviews/1").text
        self.assertIn("مادة تجريبية", detail)
        for private in ("سارة التجريبية", "202699123", "student1", "DONE1", "مادة منجزة"):
            self.assertNotIn(private, inbox + detail)

        # Advisor approves with a note (HTML-escaped safely).
        self.assertEqual(self.post("/advisor/reviews/1", decision="approved", note="جدول متوازن <b>ok</b>").location, "/advisor/reviews/1")
        approved_view = self.client.get("/advisor/reviews/1").text
        self.assertIn("تمت الموافقة على هذا الجدول", approved_view)
        self.assertNotIn("<b>ok</b>", approved_view)
        self.assertIn("&lt;b&gt;ok&lt;/b&gt;", approved_view)

        self.as_user(1)
        student_view = self.client.get(schedule_url).text
        self.assertIn("موافق عليه", student_view)
        self.assertIn("جدول متوازن &lt;b&gt;ok&lt;/b&gt;", student_view)

        # Advisor can also reject with a note.
        self.as_user(4)
        self.assertEqual(self.post("/advisor/reviews/1", decision="rejected", note="خفف الضغط يوم الأحد").location, "/advisor/reviews/1")
        self.as_user(1)
        rejected_view = self.client.get(schedule_url).text
        self.assertIn("مرفوض", rejected_view)
        self.assertIn("خفف الضغط يوم الأحد", rejected_view)

        # Student withdraws share -> advisor immediately loses access (404).
        self.assertEqual(self.post(f"{schedule_url}/unshare").location, schedule_url)
        self.as_user(4)
        self.assertIn("لا توجد جداول مشاركة للمراجعة حاليًا", self.client.get("/advisor").text)
        self.assertEqual(self.client.get("/advisor/reviews/1").status_code, 404)
        self.assertEqual(self.post("/advisor/reviews/1", decision="approved").status_code, 404)

    def test_overload_above_18_requires_approval_and_enforces_gpa(self):
        # Eligible student (GPA 3.0, not on probation) requests 21 hours.
        self.setup_plan(student_id=1, grade="B", printed_gpa=3.0)
        self.as_user(1)
        default_page = self.post("/schedule/results", hours="21").text
        self.assertIn("فوق 18 ساعة تلزم موافقة المرشد ومعدل 3.0 على الأقل", default_page)
        self.assertIn("اقترح جدولًا بـ 21 ساعة لطلب موافقة المرشد", default_page)

        overload_page = self.post("/schedule/results", hours="21", overload="1").text
        self.assertIn("21 ساعة", overload_page)
        self.assertIn("احفظ الجدول وشاركه مع المرشد لطلب الموافقة", overload_page)

        schedule_url = self.save_first_schedule(hours=21, overload=True)
        pending_page = self.client.get(schedule_url).text
        self.assertIn("يزيد عن 18 ساعة (21 ساعة) وبانتظار موافقة المرشد الأكاديمي", pending_page)

        # Advisor sees overload flag and approves -> student page reflects approval.
        self.as_user(4)
        self.assertIn("زيادة عبء (تلزم موافقة)", self.client.get("/advisor").text)
        self.assertEqual(self.post("/advisor/reviews/1", decision="approved", note="موافقة زيادة عبء").location, "/advisor/reviews/1")

        self.as_user(1)
        approved_page = self.client.get(schedule_url).text
        self.assertIn("وافق المرشد الأكاديمي على هذا الجدول (21 ساعة", approved_page)
        self.assertIn('data-rafeeq="happy"', approved_page)

        # Even an eligible student can never exceed 21 hours (e.g. 24 hours).
        self.assertEqual(self.post("/schedules", hours="24", overload="1", key="x", basis="1-1", agreed="24").status_code, 400)

        # Ineligible student (GPA 2.0 < 3.0) cannot get or save overload schedules.
        self.setup_plan(student_id=2, grade="C", printed_gpa=2.0)
        self.as_user(2)
        low_gpa_page = self.post("/schedule/results", hours="21").text
        self.assertNotIn("اقترح جدولًا بـ 21 ساعة لطلب موافقة المرشد", low_gpa_page)
        forged_results = self.post("/schedule/results", hours="21", overload="1").text
        self.assertNotIn("21 ساعة في", forged_results)
        self.assertEqual(self.post("/schedules", hours="21", overload="1", key="x", basis="2-2", agreed="21").status_code, 400)

    def test_cross_student_admin_csrf_and_validation(self):
        self.setup_plan(student_id=1, grade="B", printed_gpa=3.0)
        self.as_user(1)
        schedule_url = self.save_first_schedule(hours=15, overload=False)
        self.post(f"{schedule_url}/share")

        # Another student and admin are refused everywhere.
        for other_user in (2, 3):
            self.as_user(other_user)
            for path in ("/advisor", "/advisor/reviews/1"):
                self.assertEqual(self.client.get(path).status_code, 404)
            for path in (f"{schedule_url}/share", f"{schedule_url}/unshare", "/advisor/reviews/1"):
                self.assertEqual(self.post(path, decision="approved").status_code, 404)

        # Invalid decision or overly long note returns 400.
        self.as_user(4)
        self.assertEqual(self.post("/advisor/reviews/1", decision="maybe").status_code, 400)
        self.assertEqual(self.post("/advisor/reviews/1", decision="approved", note="أ" * 501).status_code, 400)

        # Missing CSRF returns 400.
        self.assertEqual(self.client.post("/advisor/reviews/1", data={"decision": "approved"}).status_code, 400)
        self.as_user(1)
        self.assertEqual(self.client.post(f"{schedule_url}/share", data={}).status_code, 400)
        self.assertEqual(self.client.post(f"{schedule_url}/unshare", data={}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
