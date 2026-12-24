"""Admin-only pages for uploading the course catalog and term timetable, and looking through them."""

import sqlite3

from flask import Blueprint, render_template, request
from werkzeug.security import generate_password_hash

from app import get_db
from auth import admin_required, account_error
from importer import DataError, MAX_BYTES, file_kind, parse_catalog, parse_timetable
from solver import section_times
from store import current_dataset, save_dataset

admin_bp = Blueprint("admin", __name__)
KINDS = {"catalog": ("دليل المواد", parse_catalog), "timetable": ("الجدول الدراسي", parse_timetable)}


def _current_dataset(db):
    try:
        return current_dataset(db)
    except (ValueError, KeyError, TypeError):
        return None  # damaged data can still be replaced by a new upload


def _read_files(uploads):
    """Work out which file is which from its columns. Returns ({kind: data}, [(file name, errors)])."""
    found, problems = {}, []
    for upload in uploads:
        try:
            content = upload.stream.read(MAX_BYTES + 1)
            kind = file_kind(content)
            label, parse = KINDS[kind]
            if kind in found:
                raise DataError(f"هذا ملف ثانٍ من نوع {label}. ارفع ملفاً واحداً من كل نوع.")
            found[kind] = None  # counted even when its rows turn out to be wrong
            found[kind] = parse(content)
        except DataError as err:
            problems.append((upload.filename, err.errors))
    return found, problems


@admin_bp.route("/admin/upload", methods=["GET", "POST"])
@admin_required
def upload():
    db = get_db()
    _, catalog, timetable = _current_dataset(db) or (None, None, None)
    problems, missing, read, unknown = [], None, [], []

    if request.method == "POST":
        uploads = [f for f in request.files.getlist("files") if f.filename]
        found, problems = _read_files(uploads)
        catalog, timetable = found.get("catalog") or catalog, found.get("timetable") or timetable
        if not uploads:
            missing = "اختر ملفاً واحداً على الأقل قبل الرفع."
        elif not problems and not (catalog and timetable):
            missing = f"وصل {KINDS[next(iter(found))][0]} فقط. في أول مرة ارفع الملفين معاً."
        if problems or missing:
            _, catalog, timetable = _current_dataset(db) or (None, None, None)
        else:
            save_dataset(db, catalog, timetable)
            read = [KINDS[kind][0] for kind in KINDS if kind in found]
            unknown = sorted({code for c in catalog.values() for code in c.prerequisites + c.corequisites} - set(catalog))

    summary = {"courses": len(catalog), "sections": len(timetable)} if catalog and timetable else None
    return render_template("admin_upload.html", summary=summary, read=read, missing=missing, problems=problems, unknown=unknown)


@admin_bp.get("/admin/courses")
@admin_required
def courses():
    _, catalog, timetable = _current_dataset(get_db()) or (None, {}, ())
    sections = {}
    for s in timetable:
        sections.setdefault(s.course_code, []).append(
            {"number": s.number, "times": section_times(s), "room": s.room, "seats": s.seats})
    extra = {s.course_code: s for s in reversed(timetable) if s.course_code not in catalog}
    return render_template("admin_courses.html", catalog=catalog, sections=sections,
                           extra=sorted(extra.values(), key=lambda s: s.course_code))


@admin_bp.route("/admin/advisors", methods=["GET", "POST"])
@admin_required
def advisors():
    db = get_db()
    error = None
    created = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if not (username and password.strip()):
            error = "يرجى تعبئة اسم المستخدم وكلمة المرور."
        elif error := account_error(username, password):
            pass
        else:
            try:
                with db:
                    db.execute(
                        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'advisor')",
                        (username, generate_password_hash(password)),
                    )
                created = username
            except sqlite3.IntegrityError:
                # Generic message: never reveal whether the username belongs to a student.
                error = "تعذّر إنشاء الحساب. جرّب اسم مستخدم آخر."
    # Lists advisor usernames only — never queries students, plans, schedules, or reviews.
    rows = db.execute("SELECT username FROM users WHERE role = 'advisor' ORDER BY username").fetchall()
    return render_template("admin_advisors.html", advisors=[r["username"] for r in rows], error=error, created=created)
