import unittest

from models import Course, Standing
from what_if import delays


def catalog(*courses):
    return {c.code: c for c in courses}


class WhatIfTests(unittest.TestCase):
    # DB and its lab go together, SE needs DB, SELAB goes with SE, PROJ needs SE, FREE needs nothing.
    CATALOG = catalog(
        Course("PROJ", "p", 3, 2, prerequisites=("SE",)), Course("DB", "d", 3, 2, corequisites=("LAB",)),
        Course("LAB", "l", 1, 2, corequisites=("DB",)), Course("SE", "s", 3, 2, prerequisites=("DB",)),
        Course("SELAB", "x", 1, 2, corequisites=("SE",)), Course("FREE", "f", 3, 2),
        Course("TRAIN", "t", 3, 2, min_completed_hours=90))

    def steps(self, code, failed, **standing):
        return {d.course.code: d.step for d in delays(code, failed, Standing(**{"grades": {}, **standing}), self.CATALOG)}

    def test_chain(self):
        self.assertEqual(self.steps("DB", True), {"SE": 1, "SELAB": 1, "PROJ": 2})
        self.assertEqual(self.steps("DB", False), {"LAB": 0, "SE": 1, "SELAB": 1, "PROJ": 2})
        self.assertEqual(self.steps("FREE", True), {})

    def test_passed_and_current_courses_do_not_wait(self):
        self.assertEqual(self.steps("DB", True, grades={"SE": "D"}), {})
        self.assertEqual(self.steps("DB", False, in_progress=frozenset({"LAB"})), {"SE": 1, "SELAB": 1, "PROJ": 2})

    def test_hours_that_fall_short(self):
        self.assertEqual(self.steps("FREE", True, completed_hours=87), {"TRAIN": 1})
        for hours in (86, 90):
            self.assertEqual(self.steps("FREE", True, completed_hours=hours), {})

    def test_circular_catalog_ends(self):
        loop = catalog(Course("A", "a", 3, 2, prerequisites=("B",)), Course("B", "b", 3, 2, prerequisites=("A",)), Course("C", "c", 3, 2, prerequisites=("B",)))
        self.assertEqual({d.course.code for d in delays("A", True, Standing({}), loop)}, {"B", "C"})
