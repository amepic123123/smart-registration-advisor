import json
import re
import unittest
from tempfile import TemporaryDirectory

from app import create_app, get_db
from auth import admin_required


class AuthTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = create_app({"TESTING": True, "INSTANCE_PATH": directory.name})
        self.client = self.app.test_client()

        @self.app.get("/admin-test")
        @admin_required
        def admin_test():
            return "ok"

    def post(self, path, **fields):
        page = self.client.get("/" if path == "/logout" else path)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]
        return self.client.post(path, data=dict(fields, csrf_token=token))

    def signup(self, username):
        response = self.post("/signup", username=username, password="example-pass",
                             full_name="طالب تجريبي", university_number="00123", role="admin")
        self.assertEqual(response.location, "/login")

    def login(self, username):
        with self.client.session_transaction() as session:
            session["old"] = True
        response = self.post("/login?next=https://example.org", username=username,
                             password="example-pass")
        self.assertEqual(response.location, "/" if username == "staff" else "/plan")
        with self.client.session_transaction() as session:
            self.assertEqual(set(session), {"user_id"})

    def test_second_tap_on_login_and_error_pages(self):
        self.signup("first")
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.client.get("/login").text)[1]
        form = {"username": "first", "password": "example-pass", "csrf_token": token}
        for _ in range(2):  # the first tap ends the session the second one was sent from
            self.assertEqual(self.client.post("/login", data=form).location, "/plan")
        stale = self.client.post("/plan", data={"csrf_token": token})
        self.assertEqual(stale.status_code, 400)
        self.assertIn("ارجع إلى البداية", stale.text)
        missing = self.client.get("/nothing-here")
        self.assertEqual(missing.status_code, 404)
        self.assertIn("الصفحة غير موجودة", missing.text)
        self.assertEqual(self.app.test_client().post("/login", data=form).status_code, 400)  # no session, no login

    def test_signup_rejects_weak_or_wrong_details(self):
        good = dict(username="zain", password="example-pass", full_name="زين المثالي", university_number="٢٠٢٦٠٠٠٠١")
        for wrong in (dict(password="a"), dict(password="a" * 201), dict(username="u" * 51), dict(full_name="ا" * 101),
                      dict(university_number="abcdef"), dict(university_number="12"), dict(university_number="1" * 16)):
            with self.subTest(wrong=wrong):
                self.assertIn('role="alert"', self.post("/signup", **{**good, **wrong}).text)
        self.assertEqual(self.post("/signup", **good).location, "/login")
        weak = self.app.test_cli_runner().invoke(args=["create-admin", "staff"], input="a\na\n")
        self.assertNotEqual(weak.exit_code, 0)

    def test_schedule_privacy(self):
        self.signup("first")
        self.signup("second")
        result = self.app.test_cli_runner().invoke(
            args=["create-admin", "staff"], input="example-pass\nexample-pass\n"
        )
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertNotIn("example-pass", result.output)
        with self.app.app_context(), get_db() as db:
            db.execute("INSERT INTO datasets VALUES (1, '[]', '[]')")
            db.execute("INSERT INTO plans VALUES (1, 1, 1, '{}', 1)")
            card = {"hours": 12, "days": 0, "lectures": [], "rows": [], "notes": ["<b>TEST101</b>"]}
            db.execute("INSERT INTO schedules VALUES (1, 1, 1, ?)", (json.dumps(card),))

        path = "/schedules/1"
        self.assertEqual(self.client.get(path).location, "/login")
        self.login("first")
        page = self.client.get(path)
        self.assertEqual(page.status_code, 200)
        self.assertTrue(page.cache_control.no_store)
        self.assertIn("&lt;b&gt;TEST101&lt;/b&gt;", page.text)
        self.assertNotIn("طالب تجريبي", page.text)
        self.assertNotIn("00123", page.text)
        self.assertEqual(self.client.get("/admin-test").status_code, 404)
        self.assertEqual(self.client.get("/schedules/2").status_code, 404)
        self.assertEqual(self.post("/logout").location, "/")
        with self.client.session_transaction() as session:
            self.assertFalse(session)
        self.assertEqual(self.client.get(path).location, "/login")

        for username in ("second", "staff"):
            self.login(username)
            denied = self.client.get(path)
            self.assertEqual(denied.status_code, 404)
            self.assertNotIn("TEST101", denied.text)
            self.assertEqual(self.client.get("/admin-test").status_code,
                             200 if username == "staff" else 404)

    def test_csrf(self):
        self.client.get("/login")
        for path in ("/signup", "/login", "/logout"):
            for data in ({}, {"csrf_token": "wrong"}, {"csrf_token": "خطأ"}):
                with self.subTest(path=path, data=data):
                    self.assertEqual(self.client.post(path, data=data).status_code, 400)

    def test_login_errors_and_cookie(self):
        cookie = self.client.get("/login").headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.signup("first")
        wrong = self.post("/login", username="first", password="wrong")
        unknown = self.post("/login", username="unknown", password="wrong")
        self.assertEqual(wrong.data, unknown.data)
        self.assertIn('role="alert"', wrong.text)
        self.assertEqual(self.client.get("/schedules/1").location, "/login")
