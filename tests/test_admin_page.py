import io
import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app import create_app, get_db
from tests.test_importer import SAMPLE_CATALOG, SAMPLE_TIMETABLE

PACK = Path(__file__).resolve().parent.parent / "hackathon-student-pack"

ALT_CATALOG = """\
code,name,credits,prerequisites,difficulty,category
TST901,مادة بديلة 1,3,,2,required
TST902,مادة بديلة 2,3,TST901,4,elective
"""

ALT_TIMETABLE = """\
term,code,section,days,start,end,name,credits,room,seats
2026-2,TST901,1,Sun|Tue,10:00,11:30,مادة بديلة 1,3,B1,25
2026-2,TST902,1,Mon|Wed,11:30,13:00,مادة بديلة 2,3,B2,0
"""


class AdminUploadTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = create_app({"TESTING": True, "INSTANCE_PATH": directory.name})
        self.client = self.app.test_client()
        result = self.app.test_cli_runner().invoke(
            args=["create-admin", "staff"], input="admin-pass\nadmin-pass\n"
        )
        self.assertEqual(result.exit_code, 0, result.output)

    def _csrf(self, path):
        page = self.client.get(path)
        match = re.search(r'name="csrf_token" value="([^"]+)"', page.text)
        self.assertIsNotNone(match, f"no csrf token on {path}")
        return match[1]

    def signup_student(self, username, full_name="سارة التجريبية", university_number="998877"):
        token = self._csrf("/signup")
        response = self.client.post(
            "/signup",
            data={
                "csrf_token": token,
                "username": username,
                "password": "student-pass",
                "full_name": full_name,
                "university_number": university_number,
            },
        )
        self.assertEqual(response.location, "/login")

    def login(self, username, password):
        token = self._csrf("/login")
        response = self.client.post(
            "/login",
            data={"csrf_token": token, "username": username, "password": password},
        )
        self.assertIn(response.location, ("/", "/plan"))

    def upload(self, *files):
        """Every file goes through the same box, in the given order."""
        data = {"csrf_token": self._csrf("/admin/upload"), "files": [
            (io.BytesIO(content.encode("utf-8") if isinstance(content, str) else content), name) for name, content in files]}
        return self.client.post("/admin/upload", data=data, content_type="multipart/form-data")

    def dataset_rows(self):
        with self.app.app_context():
            return get_db().execute("SELECT id, catalog, timetable FROM datasets ORDER BY id").fetchall()

    def test_access_control_and_csrf(self):
        # Anonymous visitor redirected to login
        self.assertEqual(self.client.get("/admin/upload").location, "/login")

        # Student is refused with 404 and does not see admin nav link
        self.signup_student("student1")
        self.login("student1", "student-pass")
        self.assertNotIn("/admin/upload", self.client.get("/").text)
        self.assertEqual(self.client.get("/admin/upload").status_code, 404)
        token = self._csrf("/guide")
        denied_post = self.client.post("/admin/upload", data={"csrf_token": token})
        self.assertEqual(denied_post.status_code, 404)

        # Admin sees nav link, gets 200 with no-store, and CSRF is enforced
        self.login("staff", "admin-pass")
        self.assertIn("/admin/upload", self.client.get("/").text)
        page = self.client.get("/admin/upload")
        self.assertEqual(page.status_code, 200)
        self.assertTrue(page.cache_control.no_store)
        self.assertNotIn("//", page.text.replace("<!doctype html>", ""))
        self.assertEqual(self.client.post("/admin/upload", data={}).status_code, 400)
        self.assertEqual(self.client.post("/admin/upload", data={"csrf_token": "bad"}).status_code, 400)

    def test_admin_page_never_shows_student_data(self):
        self.signup_student("student1", full_name="اسم سري للطالب", university_number="202699999")
        with self.app.app_context(), get_db() as db:
            db.execute("INSERT INTO datasets VALUES (1, '[]', '[]')")
            db.execute("INSERT INTO plans VALUES (1, 2, 1, '{\"secret_plan\": true}', 1)")
            db.execute("INSERT INTO schedules VALUES (1, 2, 1, '{\"secret_schedule\": \"CS999\"}')")

        self.login("staff", "admin-pass")
        for resp in (
            self.client.get("/admin/upload"),
            self.upload(("catalog.csv", SAMPLE_CATALOG), ("timetable.csv", SAMPLE_TIMETABLE)),
            self.upload(("bad.csv", "code,name\n1,x\n")),
        ):
            self.assertEqual(resp.status_code, 200)
            for forbidden in ("student1", "اسم سري للطالب", "202699999", "secret_plan", "secret_schedule", "CS999"):
                self.assertNotIn(forbidden, resp.text)

    def test_upload_validation_and_atomic_replacement(self):
        self.login("staff", "admin-pass")

        # Empty submit -> alert, nothing stored
        empty = self.upload()
        self.assertEqual(empty.status_code, 200)
        self.assertIn('role="alert"', empty.text)
        self.assertEqual(len(self.dataset_rows()), 0)

        # First upload with only catalog -> rejected, nothing stored
        partial_first = self.upload(("catalog.csv", SAMPLE_CATALOG))
        self.assertIn('role="alert"', partial_first.text)
        self.assertEqual(len(self.dataset_rows()), 0)

        # Valid initial upload -> stored in store.py JSON format
        ok = self.upload(("catalog.csv", SAMPLE_CATALOG), ("timetable.csv", SAMPLE_TIMETABLE))
        self.assertEqual(ok.status_code, 200)
        self.assertIn("4 مادة و5 شعبة", ok.text)
        self.assertNotIn('role="alert"', ok.text)
        rows = self.dataset_rows()
        self.assertEqual(len(rows), 1)
        stored_catalog = json.loads(rows[0]["catalog"])
        stored_timetable = json.loads(rows[0]["timetable"])
        self.assertEqual(len(stored_catalog), 4)
        self.assertEqual(len(stored_timetable), 5)

        # Order and file names do not matter, the columns decide
        swapped = self.upload(("catalog.csv", SAMPLE_TIMETABLE), ("timetable.csv", SAMPLE_CATALOG))
        self.assertIn("4 مادة و5 شعبة", swapped.text)
        self.assertNotIn('role="alert"', swapped.text)
        rows = self.dataset_rows()
        self.assertEqual((rows[1]["catalog"], rows[1]["timetable"]), (rows[0]["catalog"], rows[0]["timetable"]))
        with self.app.app_context(), get_db() as db:
            db.execute("DELETE FROM datasets WHERE id = ?", (rows[1]["id"],))

        # Two files of one kind, or a file of neither kind -> old data preserved
        for files, message in (
            ((("a.csv", SAMPLE_CATALOG), ("b.csv", ALT_CATALOG)), "ملف ثانٍ من نوع دليل المواد"),
            ((("a.csv", SAMPLE_CATALOG), ("b.csv", "code,name\nTST1,x\n")), "لم نعرف نوع الملف"),
        ):
            refused = self.upload(*files)
            self.assertIn('role="alert"', refused.text)
            self.assertIn(message, refused.text)
            self.assertIn("b.csv", refused.text)
            self.assertEqual(len(self.dataset_rows()), 1)

        # One valid + one invalid (with line number) -> old data preserved
        bad_tt = "code,section,days,start,end\nTST101,1,Funday,08:00,09:00\n"
        mixed = self.upload(("alt.csv", ALT_CATALOG), ("bad.csv", bad_tt))
        self.assertIn('role="alert"', mixed.text)
        self.assertIn("السطر 2:", mixed.text)
        self.assertEqual(len(self.dataset_rows()), 1)

        # Binary PDF, huge digit string, or XSS payload -> rejected cleanly, escaped, no 500
        binary = self.upload(("plan.pdf", b"%PDF-1.5\n\x00binary"))
        self.assertEqual(binary.status_code, 200)
        self.assertIn('role="alert"', binary.text)
        huge = self.upload(("huge.csv", f"code,name,credits,difficulty\nTST1,x,{'9'*5000},2\n"))
        self.assertEqual(huge.status_code, 200)
        self.assertIn('role="alert"', huge.text)
        xss = self.upload(("xss.csv", "code,name,credits,difficulty\nTST1,x,<script>alert(1)</script>,2\n"))
        self.assertEqual(xss.status_code, 200)
        self.assertNotIn("<script>alert(1)</script>", xss.text)
        self.assertIn("&lt;script&gt;", xss.text)
        self.assertEqual(len(self.dataset_rows()), 1)

        # Partial replacement: only new timetable keeps existing catalog
        only_tt = self.upload(("alt_tt.csv", ALT_TIMETABLE))
        self.assertEqual(only_tt.status_code, 200)
        self.assertIn("4 مادة و2 شعبة", only_tt.text)
        self.assertEqual(len(self.dataset_rows()), 2)

        # Partial replacement: only new catalog keeps newest timetable
        only_cat = self.upload(("alt_cat.csv", ALT_CATALOG))
        self.assertEqual(only_cat.status_code, 200)
        self.assertIn("2 مادة و2 شعبة", only_cat.text)
        self.assertEqual(len(self.dataset_rows()), 3)

    def test_courses_page(self):
        self.assertEqual(self.client.get("/admin/courses").location, "/login")
        self.signup_student("student1", full_name="اسم سري للطالب")
        self.login("student1", "student-pass")
        self.assertEqual(self.client.get("/admin/courses").status_code, 404)
        self.login("staff", "admin-pass")
        self.assertIn("لا توجد مواد بعد", self.client.get("/admin/courses").text)
        self.upload(("a.csv", ALT_TIMETABLE + "2026-2,TST999,1,,,,مادة أخرى,3,,\n"), ("b.csv", ALT_CATALOG))
        page = self.client.get("/admin/courses").text
        self.assertIn("يسبقها: مادة بديلة 1", page)
        self.assertIn("الأحد، الثلاثاء 10:00 - 11:30، B1، المقاعد: 25", page)
        self.assertIn("B2، ممتلئة", page)
        extra = page.split("مواد في الجدول الدراسي فقط (1)")[1]  # no difficulty and not in the catalog, still listed
        self.assertIn("مادة أخرى", extra)
        self.assertIn("الساعات: 3", extra)
        self.upload(("c.csv", "code,name,credits\nTST901,مادة بلا صعوبة,3\n"))
        self.assertIn("الصعوبة: غير محددة", self.client.get("/admin/courses").text.split("مادة بلا صعوبة")[1])
        self.assertNotIn("student1", page)
        self.assertNotIn("اسم سري للطالب", page)

    def test_real_datasets_switch_with_no_code_change(self):
        self.login("staff", "admin-pass")

        first = self.upload(
            ("catalog.csv", (PACK / "catalog.csv").read_bytes()),
            ("timetable_2026-2.csv", (PACK / "timetable_2026-2.csv").read_bytes()),
        )
        self.assertEqual(first.status_code, 200)
        self.assertIn("42 مادة و283 شعبة", first.text)

        second = self.upload(
            ("catalog.csv", (PACK / "report-sample" / "catalog.csv").read_bytes()),
            ("timetable.csv", (PACK / "report-sample" / "timetable.csv").read_bytes()),
        )
        self.assertEqual(second.status_code, 200)
        self.assertIn("61 مادة و11 شعبة", second.text)
        self.assertEqual(len(self.dataset_rows()), 2)


if __name__ == "__main__":
    unittest.main()
