"""Data shapes shared by every part of the system."""
import re
from dataclasses import dataclass

DAYS = ("sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday")


@dataclass(frozen=True)
class Course:
    code: str
    name: str
    hours: int
    difficulty: int | None  # 1 to 5, None = the file does not say
    prerequisites: tuple[str, ...] = ()
    corequisites: tuple[str, ...] = ()
    min_completed_hours: int = 0  # "90CH" in the prerequisites column
    requirement: str | None = None  # plan group such as electives, when the file gives one
    max_others: int | None = None  # field training is taken with at most this many other courses
    plan_only: bool = False  # another major's course: only for students whose plan lists it
    year: int | None = None  # advisory year (1 to 4) when the catalog file gives one


@dataclass(frozen=True)
class Meeting:
    day: str  # one of DAYS
    start: int  # minutes after midnight
    end: int


@dataclass(frozen=True)
class Section:
    course_code: str
    number: str
    meetings: tuple[Meeting, ...] = ()  # empty for training or projects: clashes with nothing
    room: str = ""
    seats: int | None = None  # None = unknown, 0 = full
    name: str = ""  # as printed in the timetable, which also lists courses the catalog lacks
    hours: int | None = None


_ALONE = r"(?<![^\W\d_])(?<!\b[^\W\d_] )", r"(?![^\W\d_]| [^\W\d_]\b)"  # not part of a word or of a name spelled in letters
_DAY_LETTERS = (("ح[ /،,-]*ث[ /،,-]*خ", "(الاحد الثلاثاء الخميس)"), ("ح[ /،,-]*ث", "(الاحد الثلاثاء)"), ("ن[ /،,-]+ر", "(الاثنين الاربعاء)"))


def spell_days(text):
    """Write the timetable's day letters, such as ح ث خ, as day names in brackets."""
    for letters, names in _DAY_LETTERS:
        text = re.sub(_ALONE[0] + letters + _ALONE[1], names, text)
    return text


def online_days(section):
    """The days of its lectures that need no trip to campus. The timetable says it in the room column."""
    days = {m.day for m in section.meetings}
    if "مدمج" not in section.room and "عن بعد" in section.room:
        return days
    # Blended (a room and a platform): Sunday and Tuesday on campus, Thursday online. Monday on campus, Wednesday online.
    if len(days) > 1 and ("مدمج" in section.room or "منصة" in section.room):
        return days & {"wednesday", "thursday"}
    return set()


@dataclass(frozen=True)
class PlanRow:
    """One course line read from a student's plan. Never holds a name or university number."""
    code: str
    name: str
    hours: int | None
    grade: str | None  # None = not taken yet, or unreadable when "grade" is in unclear
    in_progress: bool = False
    unclear: tuple[str, ...] = ()  # fields the student must be asked about
    guess: str = ""  # course number we think an unread tree box shows, only ever offered as a suggestion


@dataclass(frozen=True)
class Group:
    """One part of a study plan, such as university electives, as the plan prints it."""
    name: str
    hours: int  # needed from this part
    completed: int
    codes: tuple[str, ...]


@dataclass(frozen=True)
class Standing:
    """What the rules need to know about a student, from the confirmed plan only."""
    grades: dict[str, str]  # course code to the grade that counts after repeats
    gpa: float | None = None
    on_probation: bool = False
    in_progress: frozenset[str] = frozenset()
    completed_hours: int = 0
    hours_to_graduate: int | None = None  # None = unknown
    groups: tuple[Group, ...] = ()  # empty when the plan does not print its parts
    major: frozenset[str] | None = None  # every course of the student's plan, None when it lists only taken ones


@dataclass(frozen=True)
class Wish:
    type: str  # one of WISH_TYPES
    value: str


@dataclass(frozen=True)
class Request:
    hours: int | None = None
    conditions: tuple[Wish, ...] = ()  # never broken
    preferences: tuple[Wish, ...] = ()  # may be missed, with a reason
    unclear: tuple[str, ...] = ()


@dataclass(frozen=True)
class Violation:
    rule: str  # R1 to R9, or TRAINING
    article: int | None  # None: the rule comes from the catalog, not the guide
    courses: tuple[str, ...]
    message: str


@dataclass(frozen=True)
class Schedule:
    sections: tuple[Section, ...]
    hours: int
    notes: tuple[str, ...] = ()  # missed preferences, fewer hours, "only if you pass X"


WISH_TYPES = {
    "no_start_at": "time",  # no lecture starting within that hour, 08:00 covers 08:00 to 08:59
    "not_before": "time",
    "not_after": "time",  # every lecture has ended by then
    "day_off": "day",  # no lecture at all
    "off_campus": "day",  # no lecture on campus, online ones are fine
    "include_course": "course",
    "exclude_course": "course",
}


def _object(**properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


_WISHES = {"type": "array", "items": _object(type={"type": "string", "enum": list(WISH_TYPES)}, value={"type": "string"})}

# What ChatGPT must send back. There is deliberately no field that could change a rule.
REQUEST_SCHEMA = _object(
    hours={"type": ["integer", "null"]},
    conditions=_WISHES,
    preferences=_WISHES,
    unclear={"type": "array", "items": {"type": "string"}},
)
GUIDE_ANSWER_SCHEMA = _object(
    found={"type": "boolean"}, article={"type": ["integer", "null"]}, quote={"type": ["string", "null"]}
)


def parse_time(text):
    match = re.fullmatch(r"([01]?[0-9]|2[0-3]):([0-5][0-9])", text)
    if not match:
        raise ValueError(f"bad time: {text!r}")
    return int(match[1]) * 60 + int(match[2])


def _wish(data):
    if not isinstance(data, dict) or set(data) != {"type", "value"} or not all(isinstance(v, str) for v in data.values()):
        raise ValueError("bad wish")
    kind, value = WISH_TYPES.get(data["type"]), data["value"].strip()
    if kind is None:
        raise ValueError(f"unknown wish: {data['type']!r}")
    if kind == "time":
        parse_time(value)
    if kind == "day" and value not in DAYS:
        raise ValueError(f"bad day: {value!r}")
    if not 0 < len(value) <= 100:
        raise ValueError("bad wish value")
    return Wish(data["type"], value)


def request_from_json(data):
    """Turn a ChatGPT reply into a Request, or raise ValueError. The reply is never trusted."""
    if not isinstance(data, dict) or set(data) != set(REQUEST_SCHEMA["properties"]):
        raise ValueError("wrong fields")
    hours = data["hours"]
    if hours is not None and (type(hours) is not int or hours < 1):
        raise ValueError("bad hours")
    if not all(isinstance(data[key], list) for key in ("conditions", "preferences", "unclear")):
        raise ValueError("bad list")
    if not all(isinstance(item, str) for item in data["unclear"]):
        raise ValueError("bad unclear")
    return Request(hours, tuple(map(_wish, data["conditions"])), tuple(map(_wish, data["preferences"])), tuple(data["unclear"]))
