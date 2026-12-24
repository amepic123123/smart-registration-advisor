import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image, ImageDraw

from models import PlanRow
from ocr_reader import TableNotFound, read_image
from pdf_reader import PDFPlan


def sheet(ruled=True):
    im = Image.new("L", (600, 400), 255)
    draw = ImageDraw.Draw(im)
    # Solid dark ink is unique to the private area, including the column headings.
    draw.rectangle((50, 40, 550, 85), fill=0)
    xs = (30, 149, 338, 424, 494, 570)
    if ruled:
        for x in xs:
            draw.line((x, 120, x, 240), fill=0, width=2)
        for y in range(120, 241, 30):
            draw.line((30, y, 570, y), fill=0, width=2)
    for i in range(4):
        for x in xs[:-1]:
            y = 130 + 30*i
            draw.rectangle((x+10, y, x+35, y+9), fill=0 if i == 0 else 100)
    return im


class ImageTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "upload.bin"

    @patch("ocr_reader.subprocess.run")
    def test_refuse_before_ocr(self, run):
        for kind in ("PNG", "JPEG", "GIF"):
            Image.new("L", (600, 400), 255).save(self.path, kind)
            with self.assertRaises(TableNotFound if kind != "GIF" else ValueError):
                read_image(self.path)
        self.path.write_bytes(b"not an image")
        with self.assertRaises(ValueError):
            read_image(self.path)
        with self.path.open("wb") as f:
            f.truncate(10*1024*1024 + 1)
        with self.assertRaisesRegex(ValueError, "10 MB"):
            read_image(self.path)
        Image.new("1", (4001, 4000)).save(self.path, "PNG")
        with self.assertRaisesRegex(ValueError, "أبعاد"):
            read_image(self.path)
        run.assert_not_called()

    @patch("ocr_reader._pass")
    def test_reject_shifted_dividers_beyond_partial_grid(self, recognize):
        # A camera angle can hide the outer horizontal lines while the
        # six vertical lines drift away from their usual x positions.
        for edge, direction in ((120, -1), (240, 1)):
            with self.subTest(edge=edge):
                image = sheet()
                draw = ImageDraw.Draw(image)
                for x in (30, 149, 338, 424, 494, 570):
                    draw.line((x, edge, x+4, edge+direction*30), fill=0)
                image.save(self.path, "PNG")
                with self.assertRaises(TableNotFound):
                    read_image(self.path)
        recognize.assert_not_called()

    @patch("ocr_reader._pass")
    def test_missing_internal_rule_never_truncates(self, recognize):
        image = sheet()
        draw = ImageDraw.Draw(image)
        for x in (30, 149, 338, 424, 494, 570):
            draw.line((x, 240, x, 330), fill=0, width=2)
        for y in (300, 330):  # Missing rule at 270.
            draw.line((30, y, 570, y), fill=0, width=2)
        image.save(self.path, "PNG")
        with self.assertRaises(TableNotFound):
            read_image(self.path)
        recognize.assert_not_called()

    @patch("ocr_reader._pass")
    def test_private_pixels_excluded_and_uncertainty(self, recognize):
        def fake(job):
            field, cells, alt = job
            for cell in cells:
                self.assertGreaterEqual(cell.getextrema()[0], 100)
                self.assertLess(cell.width, 200)
            if field == 5:
                return [("9", 99), ("3.11" if alt else "3.12", 99)]
            data = ("123456789", "مادة", "3", "B+", "2025-1")
            values = [(data[field], 96)] * 3
            if alt and field == 0:
                values[1] = ("123456788", 98)
            if field == 1:
                values[1] = ("مادة", 42)
            values[2] = (("123", "فتى", "9", "A+", "bad")[field], 99)
            return values

        recognize.side_effect = fake
        sheet().save(self.path, "PNG")
        result = read_image(self.path)
        self.assertEqual(recognize.call_count, 12)
        self.assertEqual(result, PDFPlan((
            PlanRow("123456789", "مادة", 3, "B+"),
            PlanRow("123456789", "مادة", 3, "B+", unclear=("code", "name")),
            PlanRow("123", "فتى", 9, "A+", unclear=("code", "name", "hours", "grade", "term")),
        ), None, 9))

    @patch("ocr_reader._pass")
    def test_arabic_symbols_never_become_a_confident_pass(self, recognize):
        data = ("123456789", "مادة", "3", None, "2025-1")
        marks = [("D", 99), ("", 0), ("-", 80)]
        recognize.side_effect = lambda job: (marks if job[0] == 3 else
                                             [("9", 99), ("3.12", 99)] if job[0] == 5 else [(data[job[0]], 96)] * 3)
        sheet().save(self.path, "PNG")
        self.assertEqual([(r.grade, r.unclear) for r in read_image(self.path).rows], [(None, ("grade",))] * 3)
        marks[:] = [("D", 99), ("D", 99), ("C", 99)]
        self.assertEqual([(r.grade, r.unclear) for r in read_image(self.path).rows], [(None, ("grade",))] * 3)
        # Even when Latin looks certain, clear Arabic symbols win, and only the unclear cell is asked about.
        marks[:] = [("A", 99)] * 3
        with patch("ocr_reader.read_symbol", side_effect=["D", None, "F"]):
            self.assertEqual([(r.grade, r.unclear) for r in read_image(self.path).rows],
                             [("D", ()), (None, ("grade",)), ("F", ())])
        # One هـ among Latin marks.
        marks[:] = [("D", 99), ("A", 99), ("A", 99)]
        with patch("ocr_reader.read_symbol", side_effect=["F", None, None]):
            self.assertEqual([r.unclear for r in read_image(self.path).rows], [("grade",), (), ()])

    @patch("ocr_reader._pass")
    def test_manual_selection(self, recognize):
        sheet(False).save(self.path, "JPEG")
        for box in (None, (0, 0, 700, 400), (50, 40, 550, 85)):
            with self.assertRaises(TableNotFound):
                read_image(self.path, box)
        recognize.assert_not_called()
        recognize.side_effect = lambda job: [("", 0)] * len(job[1])
        result = read_image(self.path, (30, 120, 570, 240))
        self.assertEqual(len(result.rows), 3)
        self.assertIsNone(result.printed_hours)
        self.assertIsNone(result.printed_gpa)

    @patch("ocr_reader.subprocess.run")
    def test_skew_and_ocr_isolation(self, run):
        sheet().rotate(1.2, fillcolor=255).point(lambda x: .7*x).save(self.path, "PNG")
        run.return_value.stdout = b""
        plan = read_image(self.path)
        self.assertEqual(len(plan.rows), 3)
        self.assertTrue(all("grade" in row.unclear for row in plan.rows))
        for args, options in run.call_args_list:
            self.assertEqual(args[0][:3], ["tesseract", "stdin", "stdout"])
            self.assertEqual(options["env"]["OMP_THREAD_LIMIT"], "1")
            self.assertGreater(options["timeout"], 0)
            with Image.open(BytesIO(options["input"])) as batch:
                self.assertIn(batch.n_frames, (2, 3))
