import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from importer import (
    DataError,
    file_kind,
    load_catalog,
    load_timetable,
    load_timetable_with_names,
    parse_catalog,
    parse_timetable,
    parse_timetable_with_names,
)
from models import Course, Meeting, Section, Standing
from rules import check

PACK = Path(__file__).resolve().parent.parent / "hackathon-student-pack"

SAMPLE_CATALOG = """\
code,name,credits,prerequisites,corequisites,year,difficulty,notes
TST101,مقدمة تجريبية,3,,,1,2,
TST102,برمجة تجريبية,3,TST101,TST103,1,4,
TST103,مختبر تجريبي,1,,TST102,1,1,
TST104,مشروع تجريبي,3,90CH,,4,3,يشترط 90 ساعة
"""

SAMPLE_TIMETABLE = """\
term,code,section,days,start,end,name,credits,room,seats,instructor
2026-2,TST101,1,Sun|Tue|Thu,08:00,09:00,مقدمة تجريبية,3,A1,15,د. أ
2026-2,TST102,1,Mon|Wed,19:00,21:00,برمجة تجريبية,3,A2,0,د. ب
2026-2,TST103,1,Sat,10:00,11:30,مختبر تجريبي,1,L1,,د. ج
2026-2,TST104,1,,,,مشروع تجريبي,3,,,لجنة
2026-2,EXTRA99,1,Sun,12:00,13:00,مادة خارج الدليل,0,B1,5,د. د
"""


class ImporterTest(unittest.TestCase):
    def test_parse_made_up_catalog(self):
        catalog = parse_catalog(SAMPLE_CATALOG)
        self.assertEqual(catalog["TST101"], Course("TST101", "مقدمة تجريبية", 3, 2, year=1))
        self.assertEqual(catalog["TST102"], Course("TST102", "برمجة تجريبية", 3, 4, ("TST101",), ("TST103",), year=1))
        self.assertEqual(catalog["TST104"], Course("TST104", "مشروع تجريبي", 3, 3, min_completed_hours=90, year=4))
        with self.assertRaises(DataError):
            parse_catalog("code,name,credits,year,difficulty\nTST1,x,3,9,2\n")

    def test_catalog_with_the_other_it_majors(self):
        ours, given = load_catalog(PACK.parent / "data" / "catalog_it_majors.csv"), load_catalog(PACK / "catalog.csv")
        self.assertEqual({code: replace(c, max_others=None) for code, c in ours.items() if not c.plan_only}, given)  # the organizers' rows, plus the training limit
        self.assertEqual({c.max_others for c in ours.values() if "تدريب" in c.name}, {1})
        self.assertGreater(len(ours), len(given))
        self.assertEqual({c.min_completed_hours for c in ours.values() if "تدريب" in c.name}, {90})
        project = ours["2010031496"]  # software engineering's graduation project, 80 hours as in every major
        for hours, refused in ((79, True), (80, False)):
            broken = check([Section(project.code, "1")], Standing({}, completed_hours=hours), ours, [Section(project.code, "1")])
            self.assertEqual(any(v.article == 6 for v in broken), refused)

    def test_difficulty_may_be_missing_but_not_wrong(self):
        for text in ("code,name,credits\nTST1,مادة,3\n", "code,name,credits,difficulty\nTST1,مادة,3,\n"):
            self.assertEqual(file_kind(text), "catalog")
            self.assertIsNone(parse_catalog(text)["TST1"].difficulty)
        for wrong in ("0", "6", "x"):
            self.assertRaises(DataError, parse_catalog, f"code,name,credits,difficulty\nTST1,مادة,3,{wrong}\n")

    def test_parse_made_up_timetable_and_names(self):
        sections, names = parse_timetable_with_names(SAMPLE_TIMETABLE)
        self.assertEqual(len(sections), 5)
        self.assertEqual(
            sections[0],
            Section("TST101", "1", (Meeting("sunday", 480, 540), Meeting("tuesday", 480, 540), Meeting("thursday", 480, 540)), "A1", 15, "مقدمة تجريبية", 3),
        )
        # Late evening 21:00 and seats=0 (full)
        self.assertEqual(sections[1].seats, 0)
        self.assertEqual(sections[1].meetings, (Meeting("monday", 1140, 1260), Meeting("wednesday", 1140, 1260)))
        # Saturday and empty seats -> None (unknown)
        self.assertEqual(sections[2].meetings, (Meeting("saturday", 600, 690),))
        self.assertIsNone(sections[2].seats)
        # Timeless section kept with empty meetings
        self.assertEqual(sections[3], Section("TST104", "1", (), "", None, sections[3].name, sections[3].hours))
        # Extra course not in catalog and credits=0 allowed
        self.assertEqual(sections[4].course_code, "EXTRA99")
        self.assertEqual(names["EXTRA99"], "مادة خارج الدليل")

    def test_bom_and_reordered_columns(self):
        reordered = "\ufeffdifficulty,category,name,credits,code,prerequisites\n4,elective,خوارزميات,3,TST201,TST101|80CH\n"
        catalog = parse_catalog(reordered.encode("utf-8"))
        self.assertEqual(
            catalog["TST201"],
            Course("TST201", "خوارزميات", 3, 4, ("TST101",), (), min_completed_hours=80, requirement="elective"),
        )

    def test_swapped_files_are_rejected_with_clear_message(self):
        with self.assertRaises(DataError) as cat_err:
            parse_catalog(SAMPLE_TIMETABLE)
        self.assertIn("الجدول الدراسي", str(cat_err.exception))

        with self.assertRaises(DataError) as tt_err:
            parse_timetable(SAMPLE_CATALOG)
        self.assertIn("دليل المواد", str(tt_err.exception))

    def test_bad_headers_and_binary_files_rejected(self):
        for bad in ("", "   \n", "code,name\n1,a\n", "code,name,credits,difficulty,code\n1,a,3,2,1\n", "code,,credits,difficulty\n1,a,3,2\n"):
            with self.subTest(bad=bad), self.assertRaises(DataError):
                parse_catalog(bad)
        for bad_bytes in (b"%PDF-1.5\n\x00binary", b"\xff\xfe\x00\x00"):
            with self.subTest(bad_bytes=bad_bytes), self.assertRaises(DataError):
                parse_catalog(bad_bytes)
            with self.subTest(tt_bytes=bad_bytes), self.assertRaises(DataError):
                parse_timetable(bad_bytes)
        with self.assertRaises(DataError):
            parse_catalog("code,name,credits,difficulty\n\n")
        with self.assertRaises(DataError):
            parse_timetable("code,section,days,start,end\n")

    def test_catalog_row_errors_report_line_numbers(self):
        bad_catalog = """\
code,name,credits,prerequisites,corequisites,difficulty
TST101,مقدمة,3,,,2
TST101,مكررة,3,,,2
,بلا رقم,3,,,2
TST102,,3,,,2
TST103,ساعات صفر,0,,,2
TST104,صعوبة خطأ,3,,,6
TST105,متطلب ذاتي,3,TST105,,3
TST106,متزامن ذاتي,3,,TST106,3
TST107,ساعات متطلب صفر,3,0CH,,3
TST108,أعمدة ناقصة,3
"""
        with self.assertRaises(DataError) as ctx:
            parse_catalog(bad_catalog)
        text = str(ctx.exception)
        for line_no in range(3, 12):
            with self.subTest(line_no=line_no):
                self.assertIn(f"السطر {line_no}:", text)

    def test_timetable_row_errors_report_line_numbers(self):
        bad_tt = """\
code,section,days,start,end,seats,credits
TST101,1,Sun,08:00,09:00,10,3
TST101,1,Mon,10:00,11:00,5,3
,1,Sun,08:00,09:00,5,3
TST102,,Sun,08:00,09:00,5,3
TST103,1,Sun,08:00,,5,3
TST104,1,Funday,08:00,09:00,5,3
TST105,1,Sun|Sun,08:00,09:00,5,3
TST106,1,Sun,25:00,26:00,5,3
TST107,1,Sun,10:00,10:00,5,3
TST108,1,Sun,11:00,10:00,5,3
TST109,1,Sun,08:00,09:00,-1,3
TST110,1,Sun,08:00,09:00,full,3
TST111,1,Sun,08:00,09:00,5,abc
TST112,1,|,08:00,09:00,5,3
TST113,1,Sun,08:00,09:00
"""
        with self.assertRaises(DataError) as ctx:
            parse_timetable(bad_tt)
        text = str(ctx.exception)
        for line_no in range(3, 17):
            with self.subTest(line_no=line_no):
                self.assertIn(f"السطر {line_no}:", text)

    def test_unclosed_quote_csv_error_becomes_data_error(self):
        broken = 'code,name,credits,difficulty\nTST101,"unclosed,3,2\n'
        with self.assertRaises(DataError):
            parse_catalog(broken)

    def test_huge_digit_strings_do_not_crash_and_arabic_digits_work(self):
        huge = "9" * 5000
        with self.assertRaises(DataError):
            parse_catalog(f"code,name,credits,difficulty\nTST101,مادة,{huge},2\n")
        with self.assertRaises(DataError):
            parse_catalog(f"code,name,credits,prerequisites,difficulty\nTST101,مادة,3,{huge}CH,2\n")
        with self.assertRaises(DataError):
            parse_timetable(f"code,section,days,start,end,seats\nTST101,1,Sun,08:00,09:00,{huge}\n")

        arabic_cat = parse_catalog("code,name,credits,prerequisites,difficulty\nTST101,مادة,٣,٩٠CH,٢\n")
        self.assertEqual(arabic_cat["TST101"], Course("TST101", "مادة", 3, 2, min_completed_hours=90))
        arabic_tt = parse_timetable("code,section,days,start,end,seats,credits\nTST101,1,Sun,08:00,09:00,١٥,٣\n")
        self.assertEqual(arabic_tt[0].seats, 15)

    def test_load_from_disk_and_missing_file(self):
        with TemporaryDirectory() as tmp:
            cat_path = Path(tmp) / "catalog.csv"
            tt_path = Path(tmp) / "timetable.csv"
            cat_path.write_text(SAMPLE_CATALOG, encoding="utf-8-sig")
            tt_path.write_text(SAMPLE_TIMETABLE, encoding="utf-8-sig")

            self.assertEqual(len(load_catalog(cat_path)), 4)
            self.assertEqual(len(load_timetable(tt_path)), 5)
            with self.assertRaises(DataError):
                load_catalog(Path(tmp) / "does-not-exist.csv")

    def test_real_hackathon_files_load_and_reject_swapped(self):
        main_cat = load_catalog(PACK / "catalog.csv")
        self.assertEqual(len(main_cat), 42)
        self.assertEqual(main_cat["1910011480"].min_completed_hours, 90)
        self.assertEqual(main_cat["1910011490"].min_completed_hours, 80)
        self.assertEqual(main_cat["1910011100"].corequisites, ("1910011101",))

        main_tt, main_names = load_timetable_with_names(PACK / "timetable_2026-2.csv")
        self.assertEqual(len(main_tt), 283)
        self.assertEqual(sum(1 for s in main_tt if not s.meetings), 16)
        self.assertTrue(any(m.day == "saturday" for s in main_tt for m in s.meetings))
        self.assertTrue(any(m.end == 21 * 60 for s in main_tt for m in s.meetings))
        self.assertTrue(all(s.seats is None for s in main_tt))
        self.assertIn("1910011100", main_names)

        rep_cat = load_catalog(PACK / "report-sample" / "catalog.csv")
        self.assertEqual(len(rep_cat), 61)
        self.assertEqual(rep_cat["7705051204"].requirement, "elective")
        self.assertEqual(rep_cat["7704041121"].prerequisites, ("7704041119",))

        rep_tt, rep_names = load_timetable_with_names(PACK / "report-sample" / "timetable.csv")
        self.assertEqual(len(rep_tt), 11)
        self.assertEqual(sum(1 for s in rep_tt if not s.meetings), 2)
        seats_by_code = {(s.course_code, s.number): s.seats for s in rep_tt}
        self.assertEqual(seats_by_code[("7705051206", "1")], 0)
        self.assertIsNone(seats_by_code[("7705051205", "1")])
        self.assertEqual(seats_by_code[("7704041123", "1")], 12)
        self.assertEqual(rep_names["7708880499"], "مشروع التخرج (2)")

        # Swapped real files are rejected cleanly
        with self.assertRaises(DataError):
            load_catalog(PACK / "timetable_2026-2.csv")
        with self.assertRaises(DataError):
            load_timetable(PACK / "catalog.csv")
        with self.assertRaises(DataError):
            load_catalog(PACK / "report-sample" / "timetable.csv")
        with self.assertRaises(DataError):
            load_timetable(PACK / "report-sample" / "catalog.csv")

        # Integration check: full section triggers R5 in rules.check()
        full_section = next(s for s in rep_tt if s.course_code == "7705051206")
        broken = [v.rule for v in check([full_section], Standing({}, 3.0), rep_cat, rep_tt)]
        self.assertIn("R5", broken)


if __name__ == "__main__":
    unittest.main()
