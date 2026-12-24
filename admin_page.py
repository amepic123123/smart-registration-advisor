"""Admin-only page for uploading the course catalog and term timetable."""
import json
from dataclasses import asdict

from flask import Blueprint, render_template, request

from app import get_db
from auth import admin_required
from importer import DataError, MAX_BYTES, parse_catalog, parse_timetable
from models import Course, Meeting, Section

admin_bp = Blueprint("admin", __name__)


def _decode_dataset(row):
    courses_raw = json.loads(row["catalog"])
    sections_raw = json.loads(row["timetable"])
    catalog = {
        c["code"]: Course(
            code=c["code"],
            name=c["name"],
            hours=c["hours"],
            difficulty=c["difficulty"],
            prerequisites=tuple(c.get("prerequisites", ())),
            corequisites=tuple(c.get("corequisites", ())),
            min_completed_hours=c.get("min_completed_hours", 0),
            requirement=c.get("requirement"),
        )
        for c in courses_raw
    }
    timetable = tuple(
        Section(
            course_code=s["course_code"],
            number=s["number"],
            meetings=tuple(Meeting(**m) for m in s.get("meetings", ())),
            room=s.get("room", ""),
            seats=s.get("seats"),
        )
        for s in sections_raw
    )
    return row["id"], catalog, timetable


def _current_dataset(db):
    try:
        import store
    except ImportError:
        row = db.execute("SELECT id, catalog, timetable FROM datasets ORDER BY id DESC LIMIT 1").fetchone()
        if row is None:
            return None
        try:
            return _decode_dataset(row)
        except (ValueError, KeyError, TypeError):
            return None
    try:
        return store.current_dataset(db)
    except (ValueError, KeyError, TypeError):
        return None


def _save_dataset(db, catalog, timetable):
    try:
        import store
    except ImportError:
        with db:
            return db.execute(
                "INSERT INTO datasets (catalog, timetable) VALUES (?, ?)",
                (
                    json.dumps([asdict(c) for c in catalog.values()], ensure_ascii=False),
                    json.dumps([asdict(s) for s in timetable], ensure_ascii=False),
                ),
            ).lastrowid
    return store.save_dataset(db, catalog, timetable)


def _read_upload(file_storage):
    if not file_storage or not file_storage.filename:
        return None
    return file_storage.stream.read(MAX_BYTES + 1)


@admin_bp.route("/admin/upload", methods=["GET", "POST"])
@admin_required
def upload():
    db = get_db()
    existing = _current_dataset(db)
    old_catalog = existing[1] if existing and existing[1] else None
    old_timetable = existing[2] if existing and existing[2] else None

    errors = []
    catalog_errors = []
    timetable_errors = []
    saved = False

    if request.method == "POST":
        catalog_bytes = _read_upload(request.files.get("catalog"))
        timetable_bytes = _read_upload(request.files.get("timetable"))

        if catalog_bytes is None and timetable_bytes is None:
            errors.append("يرجى اختيار ملف دليل المواد أو الجدول الدراسي قبل الرفع.")
        else:
            new_catalog = None
            new_timetable = None

            if catalog_bytes is not None:
                try:
                    new_catalog = parse_catalog(catalog_bytes)
                except DataError as err:
                    catalog_errors = list(err.errors)
            elif old_catalog is None:
                errors.append("يجب رفع ملف دليل المواد مع الجدول الدراسي في أول مرة.")

            if timetable_bytes is not None:
                try:
                    new_timetable = parse_timetable(timetable_bytes)
                except DataError as err:
                    timetable_errors = list(err.errors)
            elif old_timetable is None:
                errors.append("يجب رفع ملف الجدول الدراسي مع دليل المواد في أول مرة.")

            if not (errors or catalog_errors or timetable_errors):
                final_catalog = new_catalog if new_catalog is not None else old_catalog
                final_timetable = new_timetable if new_timetable is not None else old_timetable
                _save_dataset(db, final_catalog, final_timetable)
                old_catalog, old_timetable = final_catalog, final_timetable
                saved = True

    summary = None
    if old_catalog is not None and old_timetable is not None:
        summary = {"courses": len(old_catalog), "sections": len(old_timetable)}

    return render_template(
        "admin_upload.html",
        summary=summary,
        saved=saved,
        errors=errors,
        catalog_errors=catalog_errors,
        timetable_errors=timetable_errors,
    )
