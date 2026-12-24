"""Upload, review and explicitly confirm a private study plan."""
import subprocess
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from flask import Blueprint, abort, g, redirect, render_template, request, url_for

from advice import _it_majors, _with_it_majors
from app import get_db
from auth import student_required, student_row
from gpa import PROBATION_GPA, UNIVERSITY_POINTS, VALID_GRADES, scale_for, standing
from models import Group, PlanRow
from ocr_reader import TableNotFound, read_image
from pdf_reader import NoText, PDFPlan, _LIMIT, read_pdf
from plan_matcher import apply_answers, match, trust_marks, use_known_numbers
from rules import OVERLOAD_HOURS
from store import current_dataset, load_plan, save_plan
from tree_reader import (
    UNI_COMPULSORY_GROUP,
    UNI_COMP_PREFIX,
    UNI_ELECTIVE_GROUP,
    UNI_ELEC_PREFIX,
    labs_of,
    names_lab,
    read_tree,
    university_courses,
)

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


def _read_image_or_tree(path, catalog):
    try:
        return read_image(path)
    except TableNotFound:
        if catalog is None:
            raise
        try:
            return read_tree(path, catalog)
        except (TableNotFound, ValueError):
            raise TableNotFound() from None


def _scanned(path, catalog=None):
    subprocess.run(["pdftoppm", "-l", "20", "-scale-to", "2000", "-png", str(path), str(path.parent / "page")],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=30)
    files = sorted(path.parent.glob("page-*.png"), key=lambda p: int(p.stem.split("-")[-1]))
    pages = [_read_image_or_tree(page, catalog) for page in files]
    if not pages:
        raise TableNotFound()
    if len(pages) == 1 and pages[0].is_tree:
        return pages[0]
    return PDFPlan(tuple(row for page in pages for row in page.rows),
                   pages[-1].printed_gpa, pages[-1].printed_hours)


def _read(file, catalog=None):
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
                return _scanned(path, catalog)
        return _read_image_or_tree(path, catalog)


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
            key, catalog, timetable = dataset
            full_catalog = {**_it_majors(), **catalog}
            plan = _read(request.files["file"], full_catalog)
            if not plan.rows:
                raise TableNotFound()
        except TableNotFound:
            error = "لم نجد جدول المواد كاملًا. قصّ الصورة حول الجدول مع عناوين الأعمدة ثم ارفعها مجددًا. إن كانت خطتك من عمودين فارفع ملف PDF الأصلي، فلا نقرأ هذا الشكل من صورة."
        except (ValueError, OSError, subprocess.SubprocessError):
            error = "تعذّرت قراءة الملف. ارفع نسخة واضحة بصيغة PDF أو PNG أو JPEG."
        else:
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
        status_key = f"row-{i}-status"
        if status_key in form:
            state = form[status_key].strip()
            if state == "passed":
                edits["grade"] = row.grade if row.grade in VALID_GRADES and row.grade not in ("F", "W", "I") else "P"
                edits["in_progress"] = False
            elif state == "in_progress":
                edits["grade"] = None
                edits["in_progress"] = True
            elif state == "untaken":
                edits["grade"] = None
                edits["in_progress"] = False
            else:
                raise ValueError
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


def _box_answers(plan, catalog):
    """Fill in the marked tree boxes we could not read with the course the student picked for each."""
    rows, added = [], []
    for i, row in enumerate(plan.rows):
        choice = request.form.get(f"box-{i}", "")
        if row.code or not choice:
            rows.append(row)
        elif choice != "none":
            if choice not in catalog:
                raise ValueError
            course = catalog[choice]
            for c in (course, *(labs_of(course, catalog) if names_lab(row.name) else ())):
                added.append(replace(row, code=c.code, name=c.name, hours=c.hours, unclear=(), guess=""))
    picked = {row.code: row for row in added}  # a picked course replaces its own unmarked box
    return tuple(r for r in rows if r.code not in picked or r.grade or r.in_progress) + tuple(
        r for r in picked.values() if not any(o.code == r.code and (o.grade or o.in_progress) for o in rows))


def _is_uni_extra(code):
    return code.startswith((UNI_COMP_PREFIX, UNI_ELEC_PREFIX))


def _tree_extra_hours(plan, prefix):
    return sum(r.hours or 0 for r in plan.rows if r.code.startswith(prefix) and r.grade == "P")


def _extra_uni_rows(total_hours, prefix, label):
    """Split extra university requirement hours into <=3h decimal PlanRows so matcher treats them cleanly as outside-catalog."""
    rows = []
    remaining, idx = total_hours, 1
    while remaining > 0:
        chunk = min(3, remaining)
        rows.append(PlanRow(f"{prefix}{idx:02d}", f"{label} ({idx})", chunk, "P"))
        remaining -= chunk
        idx += 1
    return rows


def _apply_tree_inputs(plan, rows, catalog):
    """Apply university requirements (إجباري/اختياري جامعة) and optional GPA for a tree plan."""
    form = request.form
    raw_gpa = form.get("student_gpa", "").strip()
    if raw_gpa == "":
        student_gpa = None
    else:
        try:
            student_gpa = round(float(raw_gpa), 2)
        except ValueError:
            raise ValueError("bad gpa") from None
        if not 0.0 <= student_gpa <= 4.0:
            raise ValueError("bad gpa")

    def parse_hours(name, limit):
        raw = form.get(name, "0").strip()
        if raw == "":
            return 0
        if not (raw.isascii() and raw.isdigit()):
            raise ValueError("bad uni hours")
        val = int(raw)
        if not 0 <= val <= limit:
            raise ValueError("bad uni hours")
        return val

    extra_comp = parse_hours("uni_comp_extra", 18)
    extra_elec = parse_hours("uni_elec_extra", 15)
    need_comp = parse_hours("uni_comp_needed", 24) if "uni_comp_needed" in form else 12
    need_elec = parse_hours("uni_elec_needed", 18) if "uni_elec_needed" in form else 9

    # Replace synthetic extra university-requirement rows cleanly.
    cleaned = [r for r in rows if not _is_uni_extra(r.code)]
    comp_extra_rows = _extra_uni_rows(extra_comp, UNI_COMP_PREFIX, "إجباري جامعة إضافي")
    elec_extra_rows = _extra_uni_rows(extra_elec, UNI_ELEC_PREFIX, "اختياري جامعة إضافي")
    cleaned.extend(comp_extra_rows)
    cleaned.extend(elec_extra_rows)

    uni_comp, uni_elec = university_courses(catalog)
    comp_codes = tuple(c.code for c in uni_comp) + tuple(r.code for r in comp_extra_rows)
    elec_codes = tuple(c.code for c in uni_elec) + tuple(r.code for r in elec_extra_rows)
    done_hours = {r.code: r.hours or 0 for r in cleaned if (r.grade and r.grade not in ("F", "W", "I")) or r.in_progress}
    groups = []
    if comp_codes or need_comp:
        groups.append(Group(UNI_COMPULSORY_GROUP, need_comp, sum(done_hours.get(c, 0) for c in set(comp_codes)), comp_codes))
    if elec_codes or need_elec:
        groups.append(Group(UNI_ELECTIVE_GROUP, need_elec, sum(done_hours.get(c, 0) for c in set(elec_codes)), elec_codes))

    uni_answered = plan.uni_answered or form.get("uni_done") == "yes"
    return replace(plan, rows=tuple(cleaned), groups=tuple(groups), uni_answered=uni_answered, student_gpa=student_gpa)


def _studying(plan):
    return sum(row.hours or 0 for row in plan.rows if row.in_progress)


def _known(plan, catalog):
    # Unknown grades have no numeric value until the student supplies one.
    return [r for r in plan.rows if r.grade in VALID_GRADES and (r.hours is not None or r.code in catalog)]


def _totals(plan, catalog):
    rows = _known(plan, catalog)
    result = standing(rows, catalog, points=scale_for(plan, rows, catalog))
    if result.gpa is None and plan.student_gpa is not None:
        result = replace(result, gpa=plan.student_gpa, on_probation=plan.student_gpa < PROBATION_GPA)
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
    dataset_id, raw_catalog, _ = current_dataset(db, record["dataset_id"])
    picks = {value for key, value in request.form.items() if key.startswith("box-")}
    catalog = _with_it_majors(raw_catalog, {r.code for r in plan.rows} | picks) if plan.is_tree else raw_catalog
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
            if plan.is_tree:
                rows = _box_answers(replace(plan, rows=rows), catalog)
            updated_plan = _apply_tree_inputs(plan, rows, catalog) if plan.is_tree else replace(plan, rows=rows)
        except ValueError:
            error = "راجع الإجابات وتأكد من توافق رقم المادة واسمها وساعاتها مع الدليل، وأن المعدل بين 0 و4."
        else:
            plan = updated_plan
            matches = match(plan.rows, catalog)
            previous = totals
            totals, mismatch = _totals(plan, catalog)
            confirm = request.form.get("action") == "confirm"
            if any(r.unclear for r in plan.rows):
                error = "أجب عن الأسئلة المتبقية قبل تأكيد الخطة."
            elif confirm and plan.is_tree and not plan.uni_answered:
                error = "يرجى إدخال ما أنجزته من متطلبات الجامعة (إجباري واختياري) وتأكيده قبل اعتماد الخطة."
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
    boxes, box_choices = [], []
    if plan.is_tree and not confirmed:
        known = {**_it_majors(), **raw_catalog}
        boxes = [(i, r) for i, r in enumerate(plan.rows) if not r.code]
        questions = [q for q in questions if plan.rows[q.row_index].code]
        marked = {r.code for r in plan.rows if r.grade or r.in_progress}
        box_choices = sorted((c for c in known.values() if c.code not in marked), key=lambda c: c.name) if boxes else []
    outside = sum(1 for m in matches if not m.course and not m.questions and (m.row.grade or m.row.in_progress)
                  and not _is_uni_extra(m.row.code))
    uni_comp, uni_elec = university_courses(catalog) if plan.is_tree else ([], [])
    uni_codes = {c.code for c in (*uni_comp, *uni_elec)}
    comp_group = next((g for g in plan.groups if g.name == UNI_COMPULSORY_GROUP), None)
    elec_group = next((g for g in plan.groups if g.name == UNI_ELECTIVE_GROUP), None)
    return render_template("review.html", plan=plan, questions=questions, confirmed=confirmed, outside=outside, boxes=boxes, box_choices=box_choices,
                           asked={(q.row_index, q.field) for q in questions},
                           totals=totals, mismatch=mismatch,
                           studying=_studying(plan), most=OVERLOAD_HOURS,
                           uni_codes=uni_codes,
                           uni_comp_extra=_tree_extra_hours(plan, UNI_COMP_PREFIX),
                           uni_elec_extra=_tree_extra_hours(plan, UNI_ELEC_PREFIX),
                           uni_comp_needed=comp_group.hours if comp_group else 12,
                           uni_elec_needed=elec_group.hours if elec_group else 9,
                           uni_extra_prefixes=(UNI_COMP_PREFIX, UNI_ELEC_PREFIX),
                           university_scale=scale_for(plan, _known(plan, catalog), catalog) is UNIVERSITY_POINTS,
                           grades=sorted(VALID_GRADES), error=error)
