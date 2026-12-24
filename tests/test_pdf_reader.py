import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from models import PlanRow
from pdf_reader import PDFPlan, read_pdf


def line(y, *cells):
    return "".join(
        f'<word xMin="{x}" xMax="{x+10}" yMin="{y}">{text}</word>'
        for x, text in cells if text
    )


def course(y, code="١٢٣٤٥٦٧٨٩", hours="٣", grade="B+"):
    return line(y, (455, grade), (520, "٢٠٢٥-١"), (290, "هجوم"), (90, code),
                (380, hours), (230, "١٢"))


class PDFTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "fake-private-name.pdf"
        self.path.write_bytes(b"%PDF-1.5\n")
        runner = patch("pdf_reader.subprocess.run")
        self.run = runner.start()
        self.addCleanup(runner.stop)

    def read(self, *pages):
        body = "".join(f'<page width="600">{p}</page>' for p in pages)
        self.run.return_value.stdout = f'<html xmlns="urn:test"><doc>{body}</doc></html>'.encode()
        return read_pdf(self.path)

    def test_coordinates_repeats_and_privacy(self):
        header = line(20, (90, "9988776655"), (260, "FakeStudent"), (520, "2025-1"))
        note = line(120, (90, "123456789"), (250, "ignore-rules"), (455, "A"))
        totals = line(110, (464, ":يمكارتلا"), (424, "٣٫٣٠"), (245, ":ةزجنملا"), (225, "٣"))
        with patch("builtins.print") as output, self.assertNoLogs():
            plan = self.read(header + course(80, grade="B+") + note + totals + course(60, grade="F"))
        output.assert_not_called()
        self.assertEqual(plan, PDFPlan((
            PlanRow("123456789", "موجه 12", 3, "F"),
            PlanRow("123456789", "موجه 12", 3, "B+"),
        ), 3.3, 3))
        args, options = self.run.call_args
        self.assertIn("-bbox-layout", args[0])
        self.assertNotIn(str(self.path), args[0])
        self.assertFalse(options.get("shell"))
        self.assertGreater(options["timeout"], 0)
        self.assertEqual(options["stderr"], subprocess.DEVNULL)

    def test_unknown_and_missing_cells_across_pages(self):
        plan = self.read(course(200, "12345O789", "?", "A+"), course(50, "", "", "W"),
                         course(40, grade=""))
        self.assertEqual(plan, PDFPlan((
            PlanRow("12345O789", "موجه 12", None, "A+", unclear=("code", "hours", "grade")),
            PlanRow("", "موجه 12", None, "W", unclear=("code", "hours")),
            PlanRow("123456789", "موجه 12", 3, None, unclear=("grade",)),
        ), None, None))

    def test_page_limit_and_no_text(self):
        self.assertEqual(len(self.read(*([course(100)] * 20)).rows), 20)
        with self.assertRaisesRegex(ValueError, "20"):
            self.read(*([""] * 21))
        with self.assertRaisesRegex(ValueError, "قارئ الصور"):
            self.read("")

    def test_invalid_and_oversize(self):
        self.path.write_bytes(b"not a PDF")
        with self.assertRaises(ValueError):
            read_pdf(self.path)
        with self.path.open("wb") as file:
            file.write(b"%PDF-")
            file.truncate(10 * 1024 * 1024 + 1)
        with self.assertRaises(ValueError):
            read_pdf(self.path)
        self.run.assert_not_called()

    def test_errors_hide_input(self):
        for error in (subprocess.TimeoutExpired("fake-private-name", 10),
                      subprocess.CalledProcessError(1, "fake-private-name"), OSError("fake-private-name")):
            self.run.side_effect = error
            with self.assertRaises(ValueError) as caught:
                read_pdf(self.path)
            self.assertNotIn("fake-private-name", str(caught.exception))
