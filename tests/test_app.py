import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import create_app, get_db


class AppTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.instance = Path(directory.name) / "instance"
        self.config = {"TESTING": True, "INSTANCE_PATH": str(self.instance)}

    def test_home_and_environment_key(self):
        with patch.dict("os.environ", SECRET_KEY="test-environment-value"):
            app = create_app(self.config)
        self.assertEqual(app.secret_key, "test-environment-value")
        self.assertFalse((self.instance / "secret_key").exists())
        client = app.test_client()
        response = client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('lang="ar" dir="rtl"', html)
        self.assertEqual(html.count("<li>"), 4)
        self.assertEqual(html.count('class="lecture'), 10)
        self.assertNotIn("//", html.replace("<!doctype html>", ""))  # nothing loads from outside
        with client.get("/static/style.css") as css:
            self.assertEqual(css.status_code, 200)

    def test_restart_preserves_key_and_data(self):
        with patch.dict("os.environ", SECRET_KEY=""):
            app = create_app(self.config)
            with app.app_context():
                db = get_db()
                db.execute("INSERT INTO datasets VALUES (1, '[]', '[]')")
                db.commit()
            restarted = create_app(self.config)
        self.assertTrue(app.secret_key)
        self.assertEqual(app.secret_key, restarted.secret_key)
        with restarted.app_context():
            self.assertIsNotNone(get_db().execute("SELECT id FROM datasets").fetchone())

    def test_schema_constraints(self):
        with create_app(self.config).app_context():
            db = get_db()
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO users VALUES (3, 'fake', 'hash', 'other')")
            db.execute("INSERT INTO users VALUES (1, 'a', 'hash', 'student'), (2, 'b', 'hash', 'student')")
            db.execute("INSERT INTO datasets VALUES (1, '[]', '[]')")
            db.execute("INSERT INTO plans (student_id, dataset_id, data) VALUES (1, 1, '{}')")
            self.assertEqual(db.execute("SELECT confirmed FROM plans WHERE student_id=1").fetchone()[0], 0)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO schedules VALUES (1, 2, 1, '{}')")
            db.execute("INSERT INTO schedules VALUES (1, 1, 1, '{}')")
