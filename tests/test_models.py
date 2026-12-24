import unittest

from models import Request, Wish, parse_time, request_from_json
from tests.samples import COURSES, PLAN, SARA_REPLY, SECTIONS


class ModelsTest(unittest.TestCase):
    def test_sara_reply(self):
        self.assertEqual(request_from_json(SARA_REPLY), Request(
            15, (Wish("no_start_at", "08:00"),), (Wish("day_off", "thursday"),)))

    def test_bad_replies_are_rejected(self):
        wish = lambda **w: {**SARA_REPLY, "conditions": [w]}
        for bad in (
            None, [], {}, {**SARA_REPLY, "ignore_rules": True}, {**SARA_REPLY, "hours": "15"},
            {**SARA_REPLY, "hours": True}, {**SARA_REPLY, "hours": 0}, {**SARA_REPLY, "unclear": "x"},
            {**SARA_REPLY, "unclear": [1]}, {**SARA_REPLY, "preferences": None},
            wish(type="max_hours", value="24"), wish(type="no_start_at", value="25:00"),
            wish(type="day_off", value="someday"), wish(type="include_course", value=" "),
            wish(type="day_off", value=4), wish(type="day_off"),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                request_from_json(bad)

    def test_parse_time(self):
        self.assertEqual(parse_time("8:05"), 485)
        for bad in ("8", "08:60", "24:00", "08:00\n", "٠٨:٠٠"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_time(bad)

    def test_samples_fit_together(self):
        codes = {s.course_code for s in SECTIONS} | {r.code for r in PLAN}
        codes |= {c for course in COURSES.values() for c in course.prerequisites + course.corequisites}
        self.assertLessEqual(codes, set(COURSES))


if __name__ == "__main__":
    unittest.main()
