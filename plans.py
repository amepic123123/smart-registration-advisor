"""Upload, review and explicitly confirm a private study plan."""
import subprocess
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from flask import Blueprint, abort, g, redirect, render_template, request, url_for

from advice import _with_it_majors
from app import get_db
from auth import student_required, student_row
from gpa import UNIVERSITY_POINTS, VALID_GRADES, scale_for, standing
from ocr_reader import TableNotFound, read_image
from pdf_reader import NoText, PDFPlan, _LIMIT, read_pdf
from plan_matcher import apply_answers, match, trust_marks, use_known_numbers
from rules import OVERLOAD_HOURS
from store import current_dataset, load_plan, save_plan

plans = Blueprint("plans", __name__)
_TOO_LARGE = "حجم الملف أكبر من 10 ميغابايت. اختر ملفًا أصغر."


@plans.before_app_request
def limit_upload():
    # Runs before CSRF reads the multipart body. Allow room for form headers.
    if request.endpoint == "plans.upload":
        request.max_content_length = _LIMIT + 64 * 1024


@plans.errorhandler(413)
def too_large(error):
    return render_template("plan.html", error=_TOO_LARGE, available=True), 413


def _scanned(path):
    subprocess.run(["pdftoppm", "-l", "20", "-scale-to", "2000", "-png", str(path), str(path.parent / "page")],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=30)
    files = sorted(path.parent.glob("page-*.png"), key=lambda p: int(p.stem.split("-")[-1]))
    pages = [read_image(page) for page in files]
    if not pages:
        raise TableNotFound()
    return PDFPlan(tuple(row for page in pages for row in page.rows),
                   pages[-1].printed_gpa, pages[-1].printed_hours)


def _read(file):
    data = file.read(_LIMIT + 1)
    if len(data) > _LIMIT:
        abort(413)
    with TemporaryDirectory() as folder:
        path = Path(folder) / "upload"
        if not data.startswith((b"%PDF-", b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
            raise ValueError
        path.write_bytes(data)
        if data.startswith(b"%PDF-"):
            try:
                return read_pdf(path)
            except NoText:
                return _scanned(path)
        return read_image(path)


@plans.route("/plan", methods=["GET", "POST"])
@student_required
def upload():
    db, student = get_db(), g.user["id"]
    dataset = current_dataset(db)
    latest = db.execute("SELECT id, confirmed FROM plans WHERE student_id=? ORDER BY id DESC LIMIT 1",
                        (student,)).fetchone()
    error = None
    if request.method == "POST" and dataset:
        try:
            if "file" not in request.files:
                raise ValueError
            plan = _read(request.files["file"])
            if not plan.rows:
                raise TableNotFound()
        except TableNotFound:
            error = "لم نجد جدول المواد كاملًا. قصّ الصورة حول الجدول مع عناوين الأعمدة ثم ارفعها مجددًا. إن كانت خطتك من عمودين فارفع ملف PDF الأصلي، فلا نقرأ هذا الشكل من صورة."
        except (ValueError, OSError, subprocess.SubprocessError):
            error = "تعذّرت قراءة الملف. ارفع نسخة واضحة بصيغة PDF أو PNG أو JPEG."
        else:
            key, catalog, timetable = dataset
            listed = {row.code for row in plan.rows}.union(*plan.equivalents)
            plan = use_known_numbers(plan, _with_it_majors(catalog, listed), {s.course_code for s in timetable})
            key = save_plan(db, student, key, trust_marks(plan))
            return redirect(url_for("plans.review", plan_id=key))
    return render_template("plan.html", available=bool(dataset), latest=latest, error=error), 400 if error else 200


def _edited(matches, catalog):
    # Use server-side row indices and question options, never client-supplied flags.
    form = request.form
    rows = []
    for i, item in enumerate(matches):
        row = item.row
        edits = {}
        for field in ("code", "name", "hours", "grade", "in_progress"):
            key = f"row-{i}-{field}"
            if key not in form:
                continue
            value = form[key].strip()
            if field == "hours":
                if len(value) != 1 or value not in "0123456":
                    raise ValueError
                value = int(value)
            elif field == "grade":
                if value and value not in VALID_GRADES and value != row.grade:
                    raise ValueError
                value = value or None
            elif field == "in_progress":
                if value not in ("0", "1"):
                    raise ValueError
                value = value == "1"
            elif not value or len(value) > 200:
                raise ValueError
            edits[field] = value
        rows.append(replace(row, **edits))
    checked = match(rows, catalog)
    answers = {(q.row_index, q.field): form[key] for item in checked for q in item.questions
               if form.get(key := f"answer-{q.row_index}-{q.field}")}
    return apply_answers(checked, answers)


def _studying(plan):
    return sum(row.hours or 0 for row in plan.rows if row.in_progress)


def _known(plan, catalog):
    # Unknown grades have no numeric value until the student supplies one.
    return [r for r in plan.rows if r.grade in VALID_GRADES and (r.hours is not None or r.code in catalog)]


def _totals(plan, catalog):
    rows = _known(plan, catalog)
    result = standing(rows, catalog, points=scale_for(plan, rows, catalog))
    rounded = round(result.gpa, 2) if result.gpa is not None else None
    mismatch = ((plan.printed_gpa is not None and rounded != plan.printed_gpa)
                or (plan.printed_hours is not None and result.completed_hours != plan.printed_hours))
    return result, mismatch


@plans.route("/plan/<int:plan_id>", methods=["GET", "POST"])
@student_required
def review(plan_id):
    db, student = get_db(), g.user["id"]
    record = student_row("plans", plan_id)
    plan = load_plan(db, student, plan_id, review=True)
    dataset_id, catalog, _ = current_dataset(db, record["dataset_id"])
    confirmed = bool(record["confirmed"])
    matches = match(plan.rows, catalog)
    totals, mismatch = _totals(plan, catalog)
    error = None
    if request.method == "POST":
        if confirmed and request.form.get("action") == "edit":  # a corrected copy: the confirmed plan stays in use until the copy is confirmed
            return redirect(url_for("plans.review", plan_id=save_plan(db, student, dataset_id, trust_marks(plan))))
        if confirmed:
            abort(409)
        if request.form.get("action") not in ("save", "confirm"):
            abort(400)
        try:
            rows = _edited(matches, catalog)
        except ValueError:
            error = "راجع الإجابات وتأكد من توافق رقم المادة واسمها وساعاتها مع الدليل."
        else:
            plan = replace(plan, rows=rows)
            matches = match(rows, catalog)
            previous = totals
            totals, mismatch = _totals(plan, catalog)
            confirm = request.form.get("action") == "confirm"
            if any(r.unclear for r in rows):
                error = "أجب عن الأسئلة المتبقية قبل تأكيد الخطة."
            elif confirm and _studying(plan) > OVERLOAD_HOURS:
                error = "راجع المواد التي تدرسها الآن قبل تأكيد الخطة."
            elif confirm and (previous.gpa, previous.completed_hours) != (totals.gpa, totals.completed_hours):
                error = "تغيّرت النتائج بعد التعديل. راجعها ثم أكّد خطتك."
            elif confirm and mismatch and request.form.get("accept_difference") != "yes":
                error = "راجع الفرق بين الأرقام ثم أكّد أنك تحققت منها."
            save_plan(db, student, dataset_id, plan, plan_id=plan_id, confirmed=confirm and not error)
            if confirm and not error:
                return redirect(url_for("plans.review", plan_id=plan_id))
    questions = [] if confirmed else [q for item in matches for q in item.questions]
    outside = sum(1 for m in matches if not m.course and not m.questions and (m.row.grade or m.row.in_progress))
    return render_template("review.html", plan=plan, questions=questions, confirmed=confirmed, outside=outside,
                           asked={(q.row_index, q.field) for q in questions},
                           totals=totals, mismatch=mismatch, 
                           studying=_studying(plan), most=OVERLOAD_HOURS,
                           university_scale=scale_for(plan, _known(plan, catalog), catalog) is UNIVERSITY_POINTS, grades=sorted(VALID_GRADES), error=error)
