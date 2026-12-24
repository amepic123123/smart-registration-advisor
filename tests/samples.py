"""Small made-up data for tests. Nothing here comes from the hackathon files."""
from models import Course, Meeting, PlanRow, Section

COURSES = {c.code: c for c in (
    Course("TST101", "مقدمة تجريبية", 3, 2),
    Course("TST102", "برمجة تجريبية", 3, 4, prerequisites=("TST101",)),
    Course("TST103", "مختبر تجريبي", 1, 1, corequisites=("TST102",)),
    Course("TST104", "مشروع تجريبي", 3, 3),
)}
SECTIONS = (
    Section("TST101", "1", (Meeting("sunday", 480, 540),), "A1"),
    Section("TST102", "1", (Meeting("sunday", 600, 660), Meeting("tuesday", 600, 660)), "A2", 5),
    Section("TST102", "2", (Meeting("thursday", 600, 690),), "A2", 0),
    Section("TST103", "1", (Meeting("monday", 659, 720),), "L1"),
    Section("TST104", "1"),
)
PLAN = (
    PlanRow("TST101", "مقدمة تجريبية", 3, "B"),
    PlanRow("TST102", "برمجة تجريبية", 3, None, unclear=("grade",)),
)
SARA_REPLY = {
    "hours": 15,
    "conditions": [{"type": "no_start_at", "value": "08:00"}],
    "preferences": [{"type": "day_off", "value": "thursday"}],
    "unclear": [],
}
