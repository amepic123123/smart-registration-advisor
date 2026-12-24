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

    def test_save_and_send_in_one_tap_and_the_saved_list(self):
        self.setup_plan(student_id=1, grade="B", printed_gpa=3.0)
        self.as_user(1)
        page = self.post("/schedule/results", hours="15").text
        self.assertIn("احفظ وأرسل إلى المرشد", page)
        form = page.split('action="/schedules"')[1].split("</form>")[0]
        shown = dict(re.findall(r'name="(hours|key|basis|agreed)" value="([^"]*)"', form))
        self.post("/schedules", **shown)
        self.post("/schedules", share="1", **shown)
        with self.app.app_context():
            self.assertEqual([tuple(r) for r in get_db().execute("SELECT schedule_id, overload, status FROM reviews")], [(2, 0, "pending")])
        mine = self.client.get("/schedule").text
        self.assertIn('href="/schedules/1"', mine)
        self.assertIn("لم ترسله إلى المرشد", mine)
        self.assertIn("بانتظار رد المرشد", mine)
        self.setup_plan(student_id=1, grade="D", printed_gpa=1.0)  # a new plan withdraws what was sent
        with self.app.app_context():
            self.assertEqual(get_db().execute("SELECT count(*) FROM reviews").fetchone()[0], 0)
        self.assertEqual(self.post("/schedules/2/share").status_code, 409)
        self.setup_plan(student_id=2, grade="B", printed_gpa=3.0)
        self.as_user(2)
        self.assertNotIn("/schedules/", self.client.get("/schedule").text)  # another student's schedules never show
        self.as_user(3)
        self.assertEqual(self.client.get("/schedule").status_code, 404)

    def test_the_advisor_goes_from_one_request_to_the_next(self):
        self.setup_plan(student_id=1, grade="B", printed_gpa=3.0)
        self.as_user(1)
        for _ in range(2):
            self.post(self.save_first_schedule(hours=15) + "/share")
        self.as_user(4)
        self.assertIn("بانتظار قرارك (2)", self.client.get("/advisor").text)
        page = self.client.get(self.post("/advisor/reviews/2", decision="rejected", note="خفّف الساعات").location).text
        self.assertIn('href="/advisor/reviews/1">الطلب التالي', page)
        self.assertIn("خفّف الساعات", page)
        page = self.client.get(self.post("/advisor/reviews/1", decision="approved").location).text
        self.assertNotIn("الطلب التالي", page)
        inbox = self.client.get("/advisor").text
        self.assertIn("تمت مراجعتها (2)", inbox)
        for private in ("سارة", "202699123", "student1", "مادة تجريبية"):
            self.assertNotIn(private, inbox)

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
        self.assertNotIn("شرط المعدل التراكمي لزيادة العبء", detail)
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

        # Advisor sees overload flag and GPA-condition confirmation, and approves -> student page reflects approval.
        self.as_user(4)
        self.assertIn("زيادة عبء (تلزم موافقة)", self.client.get("/advisor").text)
        overload_detail = self.client.get("/advisor/reviews/1").text
        self.assertIn("شرط المعدل التراكمي لزيادة العبء", overload_detail)
        self.assertNotIn("3.00", overload_detail)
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

    def test_admin_can_add_advisors_without_seeing_students(self):
        # Student and advisor cannot open or post to /admin/advisors.
        for uid in (1, 4):
            self.as_user(uid)
            self.assertEqual(self.client.get("/admin/advisors").status_code, 404)
            self.assertEqual(self.post("/admin/advisors", username="reyad", password="example-pass").status_code, 404)

        # Admin sees advisor list only (no students, no names, no numbers) and creates reyad.
        self.as_user(3)
        page = self.client.get("/admin/advisors")
        self.assertEqual(page.status_code, 200)
        self.assertIn("union_adv", page.text)
        for private in ("student1", "student2", "سارة التجريبية", "202699123"):
            self.assertNotIn(private, page.text)

        # Empty fields rejected cleanly.
        bad = self.post("/admin/advisors", username="  ", password="").text
        self.assertIn('role="alert"', bad)

        # Create advisor "reyad".
        created = self.post("/admin/advisors", username="reyad", password="reyad-demo-pass").text
        self.assertIn('data-rafeeq="happy"', created)
        self.assertIn("reyad", created)

        # Colliding with a student username produces the exact same error as colliding with an advisor.
        dup_adv = self.post("/admin/advisors", username="reyad", password="example-pass").text
        dup_student = self.post("/admin/advisors", username="student1", password="example-pass").text
        self.assertIn("8 إلى 200", self.post("/admin/advisors", username="new", password="x").text)
        self.assertEqual(dup_adv, dup_student)
        self.assertIn("تعذّر إنشاء الحساب", dup_student)

        # Missing CSRF on /admin/advisors returns 400.
        self.assertEqual(self.client.post("/admin/advisors", data={"username": "x", "password": "y"}).status_code, 400)

        # Newly created advisor "reyad" can log in and lands on /advisor.
        self.client.post("/logout", data={"csrf_token": "t"})
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.client.get("/login").text)[1]
        res = self.client.post("/login", data={"username": "reyad", "password": "reyad-demo-pass", "csrf_token": token})
        self.assertEqual(res.location, "/advisor")
        self.assertEqual(self.client.get("/advisor").status_code, 200)

    def test_existing_database_migrates_for_advisor_role(self):
        import sqlite3
        from pathlib import Path

        with TemporaryDirectory() as old_dir:
            db_path = Path(old_dir) / "advisor.sqlite3"
            conn = sqlite3.connect(db_path)
            conn.executescript(
                "CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, "
                "password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('student', 'admin')));"
                "CREATE TABLE datasets (id INTEGER PRIMARY KEY, catalog TEXT NOT NULL, timetable TEXT NOT NULL);"
                "CREATE TABLE plans (id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES users(id), "
                "dataset_id INTEGER NOT NULL REFERENCES datasets(id), data TEXT NOT NULL, "
                "confirmed INTEGER NOT NULL DEFAULT 0 CHECK (confirmed IN (0, 1)), UNIQUE (student_id, id));"
                "CREATE TABLE schedules (id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES users(id), "
                "plan_id INTEGER NOT NULL, data TEXT NOT NULL, "
                "FOREIGN KEY (student_id, plan_id) REFERENCES plans(student_id, id));"
                "INSERT INTO users VALUES (1, 'old_student', 'x', 'student');"
                "INSERT INTO datasets VALUES (1, '[]', '[]');"
                "INSERT INTO plans VALUES (1, 1, 1, '{}', 1);"
                "INSERT INTO schedules VALUES (1, 1, 1, '{\"hours\":15,\"days\":3,\"lectures\":[],\"rows\":[],\"notes\":[]}');"
            )
            conn.commit()
            conn.close()

            migrated_app = create_app({"TESTING": True, "INSTANCE_PATH": old_dir})
            with migrated_app.app_context(), get_db() as db:
                db.execute("INSERT INTO users (username, password_hash, role) VALUES ('reyad', 'x', 'advisor')")
                db.execute("INSERT INTO reviews (student_id, schedule_id, hours, overload, status, note) VALUES (1, 1, 15, 0, 'pending', '')")
                self.assertEqual(db.execute("SELECT username FROM users WHERE id = 1").fetchone()[0], "old_student")
                self.assertEqual(db.execute("SELECT role FROM users WHERE username = 'reyad'").fetchone()[0], "advisor")

    def test_repeated_course_grade_and_request_notes_hidden_from_advisor(self):
        # Student has a D in TST1, repeats TST1, and has a missed preference note in card.notes.
        plan = PDFPlan((PlanRow("TST1", "مادة تجريبية 1", 3, "D"),), 1.0, 3)
        with self.app.app_context():
            db = get_db()
            dataset = save_dataset(db, COURSES, SECTIONS)
            pid = save_plan(db, 1, dataset, plan)
            save_plan(db, 1, dataset, plan, plan_id=pid, confirmed=True)
        self.as_user(1)
        page = self.post(
            "/schedule/results",
            hours="12",
            type=["include_course", "day_off"],
            value=["TST1", "sunday"],
            kind=["condition", "preference"],
        ).text
        form = page.split('action="/schedules"')[1].split("</form>")[0]
        shown = dict(re.findall(r'name="(hours|key|basis|agreed)" value="([^"]*)"', form))
        res = self.post(
            "/schedules",
            **shown,
            type=["include_course", "day_off"],
            value=["TST1", "sunday"],
            kind=["condition", "preference"],
        )
        self.assertEqual(res.status_code, 302)
        schedule_url = res.location

        # Student sees their own repeat note ("تقديرك") and missed preference note.
        own_page = self.client.get(schedule_url).text
        self.assertIn("تقديرك", own_page)
        self.assertIn("لم يتحقق تفضيلك", own_page)

        # After sharing, advisor sees the schedule courses/times ONLY — never "تقديرك" or request notes.
        self.post(f"{schedule_url}/share")
        self.as_user(4)
        detail = self.client.get("/advisor/reviews/1").text
        self.assertIn("مادة تجريبية 1", detail)
        self.assertNotIn("تقديرك", detail)
        self.assertNotIn("لم يتحقق تفضيلك", detail)


if __name__ == "__main__":
    unittest.main()
