"""JSON persistence for the shared catalog and student-owned study plans."""
import json
from dataclasses import asdict, fields, is_dataclass
from typing import get_args, get_origin

from models import Course, Section
from pdf_reader import PDFPlan


def _decode(kind, value):
    """Restore exactly the declared dataclass shape, including nested tuples."""
    args = get_args(kind)
    if type(None) in args:
        return None if value is None else _decode(args[0], value)
    if get_origin(kind) is tuple and isinstance(value, list):
        return tuple(_decode(args[0], item) for item in value)
    if is_dataclass(kind) and isinstance(value, dict) and value.keys() == {f.name for f in fields(kind)}:
        return kind(**{f.name: _decode(f.type, value[f.name]) for f in fields(kind)})
    if type(value) is kind:
        return value
    raise ValueError("بيانات محفوظة غير صالحة.")


def save_dataset(db, catalog, timetable):
    if any(code != c.code for code, c in catalog.items()):
        raise ValueError("رقم المادة غير مطابق.")
    with db:
        return db.execute("INSERT INTO datasets (catalog, timetable) VALUES (?, ?)", (
            json.dumps([asdict(c) for c in catalog.values()], ensure_ascii=False),
            json.dumps([asdict(s) for s in timetable], ensure_ascii=False),
        )).lastrowid


def current_dataset(db, dataset_id=None):
    row = db.execute("SELECT id, catalog, timetable FROM datasets WHERE ? IS NULL OR id = ? "
                     "ORDER BY id DESC LIMIT 1", (dataset_id, dataset_id)).fetchone()
    if row is None:
        return None
    key, courses, sections = row
    sections = [{"name": "", "hours": None, **s} for s in json.loads(sections)]  # older uploads lack both
    courses = _decode(tuple[Course, ...], [{"max_others": None, "plan_only": False, "year": None, **c} for c in json.loads(courses)])
    catalog = {c.code: c for c in courses}
    if len(catalog) != len(courses):
        raise ValueError("رقم مادة مكرر.")
    return key, catalog, _decode(tuple[Section, ...], sections)


def save_plan(db, student_id, dataset_id, plan, *, plan_id=None, confirmed=False):
    """Create a draft or update the student's own unconfirmed draft."""
    data = json.dumps(asdict(plan), ensure_ascii=False, allow_nan=False)
    with db:
        if plan_id is None:
            return db.execute("INSERT INTO plans (student_id, dataset_id, data) VALUES (?, ?, ?)",
                              (student_id, dataset_id, data)).lastrowid
        changed = db.execute("UPDATE plans SET data=?, confirmed=? WHERE id=? AND student_id=? "
                             "AND dataset_id=? AND confirmed=0",
                             (data, confirmed, plan_id, student_id, dataset_id))
        if not changed.rowcount:
            raise ValueError("تعذّر تعديل الخطة. أعد تحميل الصفحة.")
        if confirmed:  # schedules built on an older plan no longer wait for the advisor
            db.execute("DELETE FROM reviews WHERE student_id=?", (student_id,))
        return plan_id


def load_plan(db, student_id, plan_id=None, *, review=False):
    """Return the newest confirmed PDFPlan by default. Drafts are review-only."""
    row = db.execute("SELECT data FROM plans WHERE student_id=? AND (? IS NULL OR id=?) "
                     "AND (confirmed=1 OR ?) ORDER BY id DESC LIMIT 1",
                     (student_id, plan_id, plan_id, review)).fetchone()
    if not row:
        return None
    data = json.loads(row[0])
    data["rows"] = [{"guess": "", **r} for r in data["rows"]]  # older plans lack it
    return _decode(
        PDFPlan,
        {"groups": [], "lists_all": False, "equivalents": [], "is_tree": False, "uni_answered": True, "student_gpa": None, **data},
    )  # older plans lack these
