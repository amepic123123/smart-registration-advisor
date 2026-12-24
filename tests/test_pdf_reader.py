import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from models import Group, PlanRow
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
            PlanRow("12345O789", "موجه 12", None, "A+", unclear=("code", "hours")),
            PlanRow("", "موجه 12", None, "W", unclear=("code", "hours")),
            PlanRow("123456789", "موجه 12", 3, None, unclear=("grade",)),
        ), None, None))

    def test_arabic_symbols_in_the_standard_table(self):
        plan = self.read(*(course(40 + 20*i, grade=mark) for i, mark in enumerate(("د", "هـ", "ﻫـ", "+ﺏ", "أ-", "D", "س"))))
        self.assertEqual([r.grade for r in plan.rows], ["D", "F", "F", "B+", "A-", "D", "س"])
        self.assertEqual([r.unclear for r in plan.rows], [()] * 6 + [("grade",)])

    def test_paired_report_and_wrapped_titles(self):
        header = line(20, (296, "9999999999"), (246, "FakeStudent"), (132, "3"))
        first = line(60, (296, "١٢٣٤٥٦٧٨٩٠"), (132, "٣"), (120, "ﺱﺭﺪﺗ"),
                     (250, "مختبر"), (572, "٢٢٢٢٢٢٢٢٢٢"), (406, "٢"),
                     (512, "ﺔﺠﻣﺮﺒﻟﺍ"), (390, "+ﺏ"), (325, "٢٠٢٥"))
        wrap = line(68, (248, "الشبكات"))
        second = line(76, (572, "3333333333"), (406, "٣"), (516, "إحصاء"),
                      (296, "4444444444"), (132, "١"), (120, "-ﺃ"), (250, "رسم"))
        totals = line(120, (410, "٣٫٢١"), (433, "التراكمي"), (306, "٢٥"),
                      (320, ":"), (340, "الساعات"))
        self.assertEqual(self.read(header + second + wrap + first + totals), PDFPlan((
            PlanRow("2222222222", "البرمجة", 2, "B+"),
            PlanRow("1234567890", "مختبر الشبكات", 3, None, True),
            PlanRow("3333333333", "إحصاء", 3, None),
            PlanRow("4444444444", "رسم", 1, "A-"),
        ), 3.21, 25, lists_all=True))

    def test_equivalence_index_is_not_a_repeat(self):
        def linked(code, other):
            return (line(60, (296, code), (132, "٣"), (120, "ج+"), (250, "رسم"),
                         (172, "مك"), (53, "2024")) + line(68, (160, other)))
        first = linked("1234567890", "9876543210")
        reverse = linked("9876543210", "1234567890")
        plan = self.read(first, reverse)
        self.assertEqual(plan.rows, (PlanRow("1234567890", "رسم", 3, "C+"),))
        self.assertEqual(plan.equivalents, (("1234567890", "9876543210"),))
        alone = line(60, (296, "1234567890"), (132, "٣"), (120, "ج+"), (250, "رسم"), (172, "م.ك"), (53, "2024"))
        self.assertEqual(self.read(alone).rows, (PlanRow("1234567890", "رسم", 3, "C+"),))  # no number under it: no question

    def test_report_uncertain_marks_and_exemptions(self):
        def entry(y, code, mark, hours="٣"):
            return line(y, (296, code), (132, hours), (120, mark), (250, "رسم"), (53, "2024"))
        plan = self.read(entry(60, "1234567890", "تدرس/هـ") + entry(72, "1234567891", "أ+")
                         + entry(84, "1234567892", "معفى***") + entry(96, "1234567893", "")
                         + entry(108, "1234567894", "ناجح", "٠") + entry(120, "1234567895", "د+")
                         + entry(132, "1234567896", "تدرس/د") + entry(144, "1234567897", "معفى/ب"))
        self.assertEqual([(r.grade, r.in_progress, r.unclear) for r in plan.rows], [
            ("F", True, ()), ("A+", False, ()), ("P", False, ()),
            (None, False, ("grade",)), ("P", False, ()), ("D+", False, ()),
            (None, True, ("grade",)), ("P", False, ("grade",)),
        ])

    def test_failed_level_exam(self):
        def entry(code, hours):
            return line(60, (296, code), (132, hours), (120, "راسب"), (250, "رسم"), (53, "2024"))
        row, = self.read(entry("1234567", "0")).rows
        self.assertEqual((row.grade, row.hours, row.unclear), ("F", 0, ()))
        self.assertIn("grade", self.read(entry("1234567890", "3")).rows[0].unclear)

    def test_parts_of_the_plan(self):
        def part(y, name, needed, done):
            words = f"المتطلب: {name} عدد الساعات : {needed} عدد الساعات المقطوعة: {done}".split()
            return line(y, *((580 - 25*i, word) for i, word in enumerate(words)))
        def row(y, code):
            return line(y, (296, code), (132, "٣"), (120, "أ"), (250, "رسم"), (53, "2024"))
        plan = self.read(part(40, "اختيارية", "٩", "٦") + row(60, "1234567890"),
                         row(60, "1234567891") + part(80, "المواد الاستدراكية", "0", "6") + row(100, "1234567892"))
        self.assertEqual(plan.groups, (Group("اختيارية", 9, 6, ("1234567890", "1234567891")),))  # goes on over the page
        plan = self.read(part(40, "المواد الممنوع دراستها", "3", "0") + row(60, "1234567890")
                         + line(72, (296, "1234567891"), (132, "٣"), (250, "رسم")))
        self.assertEqual(([r.code for r in plan.rows], plan.groups), (["1234567890"], ()))  # a forbidden course counts only if taken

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
