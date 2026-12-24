"""Tests for local marked prerequisite tree plan reading, university requirements prompt, and GPA-free/optional-GPA flow."""
import re
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image, ImageDraw

from advice import _it_majors
from ai_client import NotSent
from app import create_app, get_db
from importer import load_catalog
from models import Course, Meeting, Section
from ocr_reader import TableNotFound
from store import load_plan, save_dataset
from tree_reader import _find_boxes, _match_course, _prepare_for_ocr, detect_mark, read_tree

# Synthetic colors matching Etihad-IT dark prerequisite trees (lavender, plum, magenta).
BG = (25, 23, 46)
LAVENDER = (217, 205, 230)
PLUM = (107, 35, 92)
MAGENTA = (170, 50, 118)
CYAN_HL = (72, 160, 210)
RED_SLASH = (225, 35, 30)
GREEN_MARK = (35, 195, 75)


def _make_tree_image(boxes_spec):
    """Build a synthetic 1200x700 dark-canvas tree image with rounded course boxes and optional marks.

    boxes_spec: list of (x0, y0, x1, y1, fill_rgb, mark_kind) where mark_kind in (None, 'red', 'green', 'cyan').
    """
    img = Image.new("RGB", (1200, 700), BG)
    draw = ImageDraw.Draw(img)
    # Add connector arrows between boxes to ensure morphological opening separates them.
    draw.line([(200, 140), (200, 580)], fill=(110, 110, 130), width=3)
    draw.line([(200, 220), (900, 220)], fill=(110, 110, 130), width=3)
    # Margin text outside boxes (simulated student name/ID) must be ignored.
    draw.text((15, 10), "Student Name 202699999", fill=(180, 180, 190))

    for x0, y0, x1, y1, fill, mark in boxes_spec:
        box_fill = CYAN_HL if mark == "cyan" else fill
        draw.rounded_rectangle((x0, y0, x1, y1), radius=12, fill=box_fill)
        text_color = (25, 25, 45) if fill == LAVENDER and mark != "cyan" else (245, 245, 245)
        # Draw high-contrast mock glyph bars inside box.
        draw.rectangle((x0 + 25, (y0 + y1) // 2 - 4, x1 - 25, (y0 + y1) // 2 + 4), fill=text_color)
        if mark == "red":
            draw.line([(x0 + 8, y1 - 6), (x1 - 8, y0 + 6)], fill=RED_SLASH, width=7)
        elif mark == "green":
            draw.line([(x0 + 18, (y0 + y1) // 2), (x0 + 48, y1 - 10), (x1 - 18, y0 + 10)], fill=GREEN_MARK, width=7)
    return img


class TreeReaderUnitTests(unittest.TestCase):
    def setUp(self):
        self.catalog = {**_it_majors(), **load_catalog(Path(__file__).resolve().parent.parent / "hackathon-student-pack" / "catalog.csv")}

    def test_box_segmentation_and_mark_detection(self):
        spec = [
            (100, 100, 260, 156, LAVENDER, "red"),
            (320, 100, 480, 156, PLUM, "red"),
            (540, 100, 700, 156, MAGENTA, "red"),
            (760, 100, 920, 156, PLUM, "green"),
            (100, 260, 260, 316, PLUM, "cyan"),
            (320, 260, 480, 316, LAVENDER, None),
            (540, 260, 700, 316, PLUM, None),
            (760, 260, 920, 316, MAGENTA, None),  # unmarked magenta must NOT trigger red stroke
        ]
        img = _make_tree_image(spec)
        boxes = _find_boxes(img)
        self.assertEqual(len(boxes), 8)
        marks = [detect_mark(img.crop(b)) for b in boxes]
        self.assertEqual(marks.count("stroke"), 4)
        self.assertEqual(marks.count("blue"), 1)
        self.assertEqual(marks.count(None), 3)

        # Clean magenta box specifically returns None (no false positive).
        magenta_crop = img.crop((760, 260, 920, 316))
        self.assertIsNone(detect_mark(magenta_crop))

    def test_non_tree_image_raises_table_not_found(self):
        blank = Image.new("RGB", (800, 600), (255, 255, 255))
        with self.assertRaises(TableNotFound):
            _find_boxes(blank)

    def test_prepare_for_ocr_strips_red_slash_and_keeps_text(self):
        dark_slashed = Image.new("RGB", (180, 64), PLUM)
        draw = ImageDraw.Draw(dark_slashed)
        draw.rectangle((40, 24, 140, 38), fill=(245, 245, 245))
        draw.line([(10, 58), (170, 6)], fill=RED_SLASH, width=6)
        bw = _prepare_for_ocr(dark_slashed)
        # White text should become dark ink (0), while background & slash remain white (255).
        self.assertEqual(bw.getextrema(), (0, 255))

    def test_match_course_and_lab_expansion(self):
        course, has_lab = _match_course("مقدمة في البرمجة + مختبر c++", self.catalog)
        self.assertIsNotNone(course)
        self.assertEqual(course.code, "1910011100")
        self.assertTrue(has_lab)

        algo, algo_lab = _match_course("خوارزميات Algorithms", self.catalog)
        self.assertEqual(algo.code, "1910011351")
        self.assertFalse(algo_lab)

        uml, _ = _match_course("التطوير الكينوني للبرمجيات UML", self.catalog)
        self.assertEqual(uml.code, "2010031221")

        # Printed 9- or 10-digit course number takes strict precedence (never swapped by "Software").
        testing, _ = _match_course("Software Testing 2010031410", self.catalog)
        self.assertIsNotNone(testing)
        self.assertEqual(testing.code, "2010031410")

        design, _ = _match_course("Software Design 2010031332", self.catalog)
        self.assertIsNotNone(design)
        self.assertEqual(design.code, "2010031332")

        # Leading zero on a 9-digit number still finds the catalog course.
        discrete_zero, _ = _match_course("Discrete 0110101152", self.catalog)
        self.assertIsNotNone(discrete_zero)
        self.assertEqual(discrete_zero.code, "110101152")

        # Unknown printed number must return None so a marked box becomes a question instead of guessing.
        unknown_num, _ = _match_course("Software Unknown 2099999999", self.catalog)
        self.assertIsNone(unknown_num)

        # Removed broad hint "os" / "software" alone does not silently swap unrelated English titles.
        os_only, _ = _match_course("Operating Systems", self.catalog)
        self.assertIsNone(os_only)
        os_numbered, _ = _match_course("Operating Systems 1910011431", self.catalog)
        self.assertIsNotNone(os_numbered)
        self.assertEqual(os_numbered.code, "1910011431")

    def test_read_tree_expands_labs_and_marks_passed_without_gpa(self):
        spec = [
            (100, 100, 260, 156, LAVENDER, "red"),
            (320, 100, 480, 156, PLUM, "red"),
            (540, 100, 700, 156, PLUM, "cyan"),
            (760, 100, 920, 156, PLUM, None),
            (100, 260, 260, 316, LAVENDER, "red"),
            (320, 260, 480, 316, PLUM, None),
        ]
        img = _make_tree_image(spec)
        # Boxes are sorted top-to-bottom, right-to-left:
        # Row 0 RTL: (760->None), (540->cyan), (320->red), (100->red)
        # Row 1 RTL: (320->None), (100->red)
        ocr_labels = [
            "ضبط جودة البرمجيات",
            "نظم التشغيل 1910011431",
            "خوارزميات Algorithms",
            "مقدمة في البرمجة + مختبر c++",
            "تدريب ميداني",
            "الرياضيات المتقطعة Discrete",
        ]
        with TemporaryDirectory() as d:
            path = Path(d) / "tree.png"
            img.save(path, "PNG")
            with patch("tree_reader._ocr_crops", return_value=ocr_labels):
                plan = read_tree(path, self.catalog)

        self.assertTrue(plan.is_tree)
        self.assertFalse(plan.lists_all)
        self.assertFalse(plan.uni_answered)
        self.assertIsNone(plan.printed_gpa)
        self.assertIsNone(plan.student_gpa)

        by_code = {r.code: r for r in plan.rows}
        # Red -> finished, including expanded lab 1910011101. Blue -> studying now.
        self.assertEqual(by_code["1910011100"].grade, "P")
        self.assertEqual(by_code["1910011101"].grade, "P")
        self.assertEqual(by_code["1910011351"].grade, "P")
        self.assertIsNone(by_code["1910011431"].grade)
        self.assertTrue(by_code["1910011431"].in_progress)
        self.assertEqual(by_code["110101152"].grade, "P")
        # Unmarked courses -> grade=None
        self.assertIsNone(by_code["2010031440"].grade)
        # Known university courses included as untaken rows for prompt/eligibility
        self.assertIn("1714041117", by_code)
        self.assertIsNone(by_code["1714041117"].grade)


class TreePlanWebFlowTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = create_app({"TESTING": True, "INSTANCE_PATH": temp.name})
        self.client = self.app.test_client()
        self.ai = patch("advice.understand", side_effect=NotSent("off")).start()
        self.addCleanup(patch.stopall)

        self.catalog = {
            "1910011100": Course("1910011100", "مقدمة في البرمجة", 3, 3, corequisites=("1910011101",)),
            "1910011101": Course("1910011101", "مختبر مقدمة في البرمجة", 1, 2, corequisites=("1910011100",)),
            "1910011110": Course("1910011110", "برمجة كينونية 1", 3, 3, prerequisites=("1910011100",)),
            "1910011250": Course("1910011250", "تراكيب البيانات", 3, 4, prerequisites=("1910011110",)),
            "110101152": Course("110101152", "الرياضيات المتقطعة", 3, 3),
            "110108101": Course("110108101", "التفاضل والتكامل 1", 3, 3),
            "110108103": Course("110108103", "مبادئ إحصاء", 3, 2),
            "1714041117": Course("1714041117", "العلوم العسكرية", 3, 1),
            "1714041118": Course("1714041118", "التربية الوطنية", 3, 1),
            "UNIELEC1": Course("UNIELEC1", "مهارات حياتية", 3, 1, requirement="متطلبات الجامعة الاختيارية"),
        }
        days = ("sunday", "monday", "tuesday", "wednesday", "thursday")
        self.sections = tuple(
            Section(code, "1", (Meeting(days[i % 5], 540 + 90 * (i // 5), 600 + 90 * (i // 5)),), "A1")
            for i, code in enumerate(self.catalog)
        )
        with self.app.app_context(), get_db() as db:
            db.executemany("INSERT INTO users VALUES (?, ?, 'hash', ?)",
                           [(1, "student1", "student"), (2, "student2", "student"), (3, "staff", "admin")])
            db.execute("INSERT INTO student_identity VALUES (1, 'طالب تجريبي', '202611111')")
            save_dataset(db, self.catalog, self.sections)
        self.as_user(1)

    def as_user(self, uid):
        with self.client.session_transaction() as s:
            s.clear()
            s.update(user_id=uid, csrf_token="t")

    def post(self, path, **fields):
        return self.client.post(path, data=dict(fields, csrf_token="t"))

    def _upload_tree(self):
        spec = [
            (100, 100, 260, 156, LAVENDER, "red"),
            (320, 100, 480, 156, PLUM, None),
            (540, 100, 700, 156, PLUM, None),
            (760, 100, 920, 156, LAVENDER, None),
            (100, 260, 260, 316, LAVENDER, None),
            (320, 260, 480, 316, LAVENDER, None),
        ]
        buf = BytesIO()
        _make_tree_image(spec).save(buf, "PNG")
        ocr_labels = [
            "التفاضل والتكامل 1",
            "تراكيب البيانات",
            "برمجة كينونية 1",
            "مقدمة في البرمجة + مختبر c++",
            "مبادئ إحصاء",
            "الرياضيات المتقطعة",
        ]
        with patch("plans.read_image", side_effect=TableNotFound()), patch("tree_reader._ocr_crops", return_value=ocr_labels):
            res = self.post("/plan", file=(BytesIO(buf.getvalue()), "my-tree.png"))
        self.assertEqual(res.status_code, 302)
        return res.location

    def test_tree_upload_requires_uni_confirmation_works_gpa_free_and_respects_privacy(self):
        url = self._upload_tree()

        # Other student and admin get 404.
        for other in (2, 3):
            self.as_user(other)
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.post(url, action="confirm", uni_done="yes").status_code, 404)

        self.as_user(1)
        review_html = self.client.get(url).text
        self.assertIn("متطلبات الجامعة (إجباري واختياري جامعة)", review_html)
        self.assertIn("المعدل التراكمي (اختياري)", review_html)

        # Cannot confirm until uni_done checkbox is confirmed.
        blocked = self.post(url, action="confirm").text
        self.assertIn('role="alert"', blocked)
        with self.app.app_context():
            self.assertIsNone(load_plan(get_db(), 1))

        # Enter university extra hours (6 compulsory + 9 elective), leave GPA blank (GPA-free!), save then confirm.
        saved = self.post(url, action="save", uni_comp_extra="6", uni_elec_extra="9", uni_done="yes", student_gpa="")
        self.assertEqual(saved.status_code, 200)
        # 4h (intro + lab) + 6h comp + 9h elec = 19 completed hours, GPA remains blank ('—')
        self.assertIn("<dd>19</dd>", saved.text)
        self.assertIn("<dd>—</dd>", saved.text)

        confirmed = self.post(url, action="confirm", uni_comp_extra="6", uni_elec_extra="9", uni_done="yes", student_gpa="")
        self.assertEqual(confirmed.location, url)
        with self.app.app_context():
            stored = load_plan(get_db(), 1)
        self.assertIsNotNone(stored)
        self.assertTrue(stored.is_tree)
        self.assertTrue(stored.uni_answered)
        self.assertIsNone(stored.student_gpa)

        # Downstream /courses: 1910011110 (OOP 1) is unlocked because 1910011100 is 'P';
        # finished university electives (9/9) are hidden!
        courses_html = self.client.get("/courses").text
        open_part, _ = courses_html.split("غير متاحة الآن")
        self.assertIn("برمجة كينونية 1", open_part)
        self.assertNotIn("مهارات حياتية", open_part)

        # Downstream /schedule builds a valid 12-hour schedule without GPA!
        sched_html = self.post("/schedule/results", hours="12").text
        self.assertIn("12 ساعة", sched_html)

        # Downstream /what-if handles GPA-free plan cleanly (no fake 0.00 GPA, still shows delayed courses).
        what_if_html = self.post("/what-if", course="1910011110", case="fail").text
        self.assertIn("خطتك بلا علامات", what_if_html)
        self.assertIn("تراكيب البيانات", what_if_html)
        self.assertNotIn("يصبح معدلك 0.00", what_if_html)

    def test_marked_boxes_we_cannot_read_are_asked_never_dropped(self):
        spec = [(100, 100, 260, 156, LAVENDER, "red"), (320, 100, 480, 156, PLUM, "cyan"), (540, 100, 700, 156, PLUM, "red"),
                (760, 100, 920, 156, LAVENDER, "red"), (100, 260, 260, 316, LAVENDER, None), (320, 260, 480, 316, LAVENDER, None)]
        buf = BytesIO()
        _make_tree_image(spec).save(buf, "PNG")
        with patch("plans.read_image", side_effect=TableNotFound()), \
                patch("tree_reader._ocr_crops", return_value=["مبادئ إحصاء", "+ مختبر 12", "", "", "الرياضيات المتقطعة", ""]):
            url = self.post("/plan", file=(BytesIO(buf.getvalue()), "tree.png")).location
        page = self.client.get(url).text
        keys = re.findall(r'<select id="(box-\d+)"', page)
        self.assertEqual(len(keys), 3)  # the unmarked empty box is not a question
        self.assertIn("أعلى الصورة", page)
        self.assertIn("أجب عن الأسئلة", self.post(url, action="confirm", uni_done="yes").text)
        self.assertIn('role="alert"', self.post(url, action="save", **{keys[0]: "999"}).text)
        lab_box = re.search(r'for="(box-\d+)">[^<]*مختبر', page)[1]
        blue_box = re.search(r'for="(box-\d+)">[^<]*تدرسها الآن', page)[1]
        last = ({*keys} - {lab_box, blue_box}).pop()
        self.post(url, action="save", uni_done="yes", **{lab_box: "1910011100", blue_box: "1910011110", last: "none"})
        self.assertEqual(self.post(url, action="confirm", uni_done="yes").location, url)
        with self.app.app_context():
            rows = {r.code: r for r in load_plan(get_db(), 1).rows}
        self.assertNotIn("", rows)
        self.assertEqual([rows[c].grade for c in ("1910011100", "1910011101", "110108103")], ["P"] * 3)
        self.assertTrue(rows["1910011110"].in_progress)

    def test_unread_boxes_get_a_guess_the_student_must_confirm(self):
        spec = [(100, 100, 260, 156, LAVENDER, "red"), (320, 100, 480, 156, PLUM, "red"), (540, 100, 700, 156, PLUM, "red"),
                (760, 100, 920, 156, LAVENDER, "red"), (100, 260, 260, 316, LAVENDER, None), (320, 260, 480, 316, LAVENDER, None)]
        buf = BytesIO()
        _make_tree_image(spec).save(buf, "PNG")
        with patch("plans.read_image", side_effect=TableNotFound()), \
                patch("tree_reader._ocr_crops", return_value=["مبادئ إحصاء", "", "", "", "الرياضيات المتقطعة", ""]), \
                patch("tree_reader._second_look", return_value=["نظم التشعيل", "زقققق", "نظم التشغيل 05"]):
            url = self.post("/plan", file=(BytesIO(buf.getvalue()), "tree.png")).location
        page = self.client.get(url).text
        self.assertEqual(page.count("<mark>تخميننا</mark>"), 1)  # noise gets no guess, and no course is guessed twice
        self.assertEqual(re.findall(r'<option value="(\d{9,})" selected>', page), ["1910011431"])
        with self.app.app_context():  # a guess alone is never used as a finished course
            self.assertNotIn("1910011431", {r.code for r in load_plan(get_db(), 1, int(url.rsplit("/", 1)[1]), review=True).rows})
        self.assertIn('role="alert"', self.post(url, action="confirm", uni_done="yes").text)

    def test_a_word_that_fits_many_courses_names_none(self):
        names = ("توثيق البرمجيات", "تصميم البرمجيات", "فحص البرمجيات")
        catalog = {str(i): Course(str(i), name, 3, 3) for i, name in enumerate(names)}
        self.assertIsNone(_match_course("البرمجيات", catalog)[0])
        self.assertEqual(_match_course("فحص البرمجيات", catalog)[0].name, "فحص البرمجيات")

    def test_optional_student_gpa_applies_probation_limit_and_rejects_bad_gpa(self):
        url = self._upload_tree()

        # Out-of-range GPA rejected.
        bad = self.post(url, action="save", uni_done="yes", student_gpa="4.5").text
        self.assertIn('role="alert"', bad)

        # Valid optional probation GPA (1.85) saves and caps /schedule at 12 hours (Article 5).
        self.post(url, action="save", uni_done="yes", student_gpa="1.85")
        self.assertEqual(self.post(url, action="confirm", uni_done="yes", student_gpa="1.85").location, url)

        sched_html = self.post("/schedule/results", hours="15").text
        self.assertIn("تحت الإنذار الأكاديمي 12 ساعة", sched_html)


if __name__ == "__main__":
    unittest.main()
