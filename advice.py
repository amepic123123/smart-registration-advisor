"""Student pages: what can I take, build my schedule, saved schedules."""
import json
import re
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

from flask import Blueprint, abort, g, redirect, render_template, request, url_for

from ai_client import AIUnavailable, NotSent, understand
from app import get_db
from auth import student_required, student_row
from eligibility import Reason, decide
from gpa import GRADE_POINTS, GRADUATION_HOURS, PROBATION_GPA, counted_groups, scale_for, standing
from guide import load_guide
from importer import load_catalog
from models import DAYS, WISH_TYPES, Course, PlanRow, online_days, request_from_json
from request_parser import parse_plain
from rules import MAX_HOURS, OVERLOAD_GPA, OVERLOAD_HOURS, can_repeat, finished_group, on_probation, outside_major, passed
from solver import build, describe, difficulty, find_courses, section_times
from store import current_dataset, load_plan
from what_if import delays

advice = Blueprint("advice", __name__)
MAX_TEXT, MAX_WISHES = 1000, 16


@lru_cache(1)
def _guide():
    return load_guide()


@lru_cache(1)
def _it_majors():
    return load_catalog(Path(__file__).parent / "data" / "catalog_it_majors.csv")


def _with_it_majors(catalog, listed):
    """The uploaded catalog, plus the other IT majors' courses that this student's plan lists. The upload always wins."""
    ours = _it_majors()
    catalog = {**{code: c for code, c in ours.items() if c.plan_only}, **catalog}
    return {code: replace(c, max_others=ours[code].max_others) if c.max_others is None and code in ours else c
            for code, c in catalog.items() if not c.plan_only or code in listed}


@advice.app_template_global()
def source(article, about=""):
    """The guide's own words for a reason, or None."""
    found = _guide().article(article) if article else None
    return found and {"number": found.number, "title": found.title, "page": found.page, "quote": _guide().quote_for(article, about)}


@advice.app_template_filter()
def days(n):
    return {1: "يوم واحد", 2: "يومين"}.get(n, f"{n} أيام")


@advice.app_template_filter()
def load_name(value):
    return "خفيف" if value < 2.5 else "متوسط" if value < 3.3 else "صعب"


def _named(text, catalog):
    """Rules speak in course numbers. Students know the names."""
    return re.sub(r"\w+", lambda m: f"«{catalog[m[0]].name}»" if m[0] in catalog else m[0], text)


def _student():
    """(catalog, timetable, standing) of the logged-in student, or None before a plan is confirmed."""
    db = get_db()
    data, plan = current_dataset(db), load_plan(db, g.user["id"])
    if not data or not plan:
        return None
    dataset, catalog, timetable = data
    g.plan_id = db.execute("SELECT max(id) FROM plans WHERE student_id = ? AND confirmed = 1", (g.user["id"],)).fetchone()[0]
    g.basis = f"{g.plan_id}-{dataset}"  # what the page was built from, checked again before saving
    listed = frozenset(r.code for r in plan.rows)
    major = listed if plan.lists_all else None
    catalog = _with_it_majors(catalog, listed)
    g.points = scale_for(plan, plan.rows, catalog)
    status = replace(standing(plan.rows, catalog, GRADUATION_HOURS, g.points), groups=counted_groups(plan), major=major)
    if status.gpa is None and plan.student_gpa is not None:
        status = replace(status, gpa=plan.student_gpa, on_probation=plan.student_gpa < PROBATION_GPA)
    g.unlisted = _unlisted(catalog, timetable, status, {r.code: r.hours for r in plan.rows})
    sure = {row["code"] for row in db.execute("SELECT code FROM confirmed_prerequisites WHERE student_id = ? AND plan_id = ?", (g.user["id"], g.plan_id))}
    g.sure = {code: course for code, course in g.unlisted.items() if code in sure}
    g.basis += "".join(f"-{code}" for code in sorted(g.sure))
    return {**catalog, **g.sure}, timetable, status


def _unlisted(catalog, timetable, status, hours):
    """The student's remaining courses that are offered but missing from the catalog, so their prerequisites are unknown."""
    found = {}
    for s in timetable:
        code, size = s.course_code, s.hours if s.hours is not None else hours.get(s.course_code)
        if (code in (status.major or ()) and code not in catalog and code not in status.in_progress and size is not None
                and not passed(status.grades.get(code)) and not finished_group(code, status)):
            found[code] = Course(code, s.name or code, size, None)
    return found


def _not_ready():
    return render_template("not_ready.html")


@advice.get("/courses")
@student_required
def courses():
    student = _student()
    if not student:
        return _not_ready()
    catalog, timetable, status = student
    open_now, finished, blocked, done_parts = [], [], [], {}
    for d in decide(status, catalog, timetable, timetable_names={s.course_code: s.name for s in timetable if s.name}).values():
        if outside_major(d.course.code, status):
            continue  # another major's course is noise here
        if d.course.code not in status.in_progress and (part := finished_group(d.course.code, status)):
            done_parts[part.name] = None  # nothing more is needed from this part
            continue
        d = replace(d, reasons=tuple(replace(r, text=_named(r.text, catalog)) for r in d.reasons))
        if d.course.code in g.sure:
            d = replace(d, reasons=(Reason("أكّدت أنت أنك أنهيت متطلباتها، فدليل المواد لا يذكرها.", None), *d.reasons))
        grade = status.grades.get(d.course.code)
        (open_now if d.allowed else finished if passed(grade) and not can_repeat(grade) else blocked).append(d)
    return render_template("courses.html", open_now=open_now, blocked=blocked, finished=finished, done_parts=done_parts)


@advice.post("/courses/confirm")
@student_required
def confirm_prerequisites():
    db = get_db()
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not _student():
            return _not_ready()
        codes = set(request.form.getlist("code"))
        if not codes <= set(g.unlisted) or request.form.get("plan") != str(g.plan_id):
            abort(400)
        db.execute("DELETE FROM confirmed_prerequisites WHERE student_id = ? AND plan_id = ?", (g.user["id"], g.plan_id))
        db.executemany("INSERT INTO confirmed_prerequisites VALUES (?, ?, ?)", [(g.user["id"], g.plan_id, code) for code in codes])
    return redirect(url_for("advice.schedule" if codes else "advice.courses"))


@advice.route("/what-if", methods=["GET", "POST"])
@student_required
def what_if():
    student = _student()
    if not student:
        return _not_ready()
    catalog, _, status = student
    choices = sorted((c for c in catalog.values() if not passed(status.grades.get(c.code)) and not finished_group(c.code, status) and not outside_major(c.code, status)),
                     key=lambda c: c.code not in status.in_progress)
    page = {"choices": choices, "studying": status.in_progress}
    if request.method == "GET":
        return render_template("what_if.html", **page)
    course = next((c for c in choices if c.code == request.form.get("course")), None)
    case = request.form.get("case")
    if not course or case not in ("fail", "postpone"):
        abort(400)
    rows = load_plan(get_db(), g.user["id"]).rows
    has_letter_grades = any(r.grade in GRADE_POINTS for r in rows)
    found = [replace(d, reason=replace(d.reason, text=_named(d.reason.text, catalog)))
             for d in delays(course.code, case == "fail", status, catalog)]
    if has_letter_grades:
        after = standing(rows + (PlanRow(course.code, course.name, course.hours, "F"),), catalog, points=g.points)
        change = f"يصبح معدلك {after.gpa:.2f}" + (f" بدل {status.gpa:.2f}" if status.gpa is not None else "")
        gpa_text = f"{change} إذا بقيت علاماتك الأخرى كما هي، لأن الرسوب يدخل في المعدل."
    else:
        after = status
        gpa_text = "خطتك بلا علامات (دون معدل)، لذلك نعرض المواد التي تتأخر عند الرسوب أو التأجيل فقط."
    return render_template("what_if.html", **page, course=course, case=case, after=after, delays=found, gpa_text=gpa_text)


def _understand(text, catalog):
    """Return (request, "ai", "kept" or "failed"). Plain code takes over whenever ChatGPT cannot help."""
    used = "kept"
    who = get_db().execute("SELECT full_name, university_number FROM student_identity WHERE student_id = ?", (g.user["id"],)).fetchone()
    try:
        if who:
            return understand(get_db(), text, who["full_name"], who["university_number"], tuple(catalog)), "ai"
    except NotSent:
        pass
    except AIUnavailable:
        used = "failed"
    return parse_plain(text), used


def _form_request():
    """The request as the student confirmed it. It can only hold known wishes, never a change of rules."""
    kinds, values, firm = (request.form.getlist(key) for key in ("type", "value", "kind"))
    hours = request.form.get("hours", "").strip()
    if not len(kinds) == len(values) == len(firm) <= MAX_WISHES or not (hours == "" or hours.isascii() and hours.isdigit() and len(hours) < 4):
        abort(400)
    wishes = [({"type": t, "value": v}, k) for t, v, k in zip(kinds, values, firm)]
    try:
        return request_from_json({"hours": int(hours) if hours else None, "unclear": [],
                                  "conditions": [w for w, k in wishes if k == "condition"],
                                  "preferences": [w for w, k in wishes if k == "preference"]})
    except ValueError:
        abort(400)


def _wish_rows(wanted, catalog):
    rows = []
    for kind, wishes in (("condition", wanted.conditions), ("preference", wanted.preferences)):
        for wish in wishes:
            found = find_courses(wish.value, catalog) if WISH_TYPES[wish.type] == "course" else ()
            text = describe(wish)
            if len(found) == 1:
                text = text.replace(wish.value, catalog[found[0]].name)
            rows.append({"type": wish.type, "value": wish.value, "kind": kind, "text": text,
                         "choices": [catalog[c] for c in found] if wish.type == "include_course" and len(found) > 1 else []})
    return rows


def _card(schedule, catalog):
    """A schedule as plain data, for the page and for saving."""
    rows, lectures = [], []
    for s in schedule.sections:
        name = catalog[s.course_code].name
        for m in sorted(s.meetings, key=lambda m: DAYS.index(m.day)):
            lectures.append({"id": s.course_code, "name": name, "day": DAYS.index(m.day), "start": m.start, "end": m.end,
                             "online": m.day in online_days(s)})
        rows.append({"code": s.course_code, "name": name, "section": s.number, "hours": catalog[s.course_code].hours, "room": s.room,
                     "times": section_times(s), "difficulty": catalog[s.course_code].difficulty})
    hard = difficulty([s.course_code for s in schedule.sections], catalog)
    return {"difficulty": hard and round(hard, 1), "hours": schedule.hours, "days": len({x["day"] for x in lectures}), "lectures": lectures, "rows": rows, "notes": list(schedule.notes),
            "key": "|".join(f"{s.course_code}:{s.number}" for s in schedule.sections)}


def _can_overload(wanted, status):
    return (
        wanted.hours is not None
        and MAX_HOURS < wanted.hours <= OVERLOAD_HOURS
        and not on_probation(status)
        and status.gpa is not None
        and status.gpa >= OVERLOAD_GPA
    )


def _level():
    """The difficulty the student chose on the meter, or None."""
    text = request.form.get("level", "")
    if text and not re.fullmatch(r"[1-4](\.[0-9])?|5(\.0)?", text):
        abort(400)
    return float(text) if text else None


def _range(wanted, student, advisor_approved):
    """(lightest, hardest) average difficulty this student's own courses allow for this request, or None."""
    catalog, timetable, status = student
    allowed = {code for code, d in decide(status, catalog, timetable).items() if d.allowed}
    ends = [build(wanted, status, catalog, timetable, allowed, advisor_approved, level).schedules[:1] for level in (1, 5)]
    found = [difficulty([s.course_code for s in end[0].sections], catalog) for end in ends if end]
    if len(found) < 2 or None in found or round(found[0], 1) >= round(found[1], 1):
        return None
    return round(found[0], 1), round(found[1], 1)


def _results(wanted, student, advisor_approved=False):
    catalog, timetable, status = student
    allowed = {code for code, d in decide(status, catalog, timetable).items() if d.allowed}
    result = build(wanted, status, catalog, timetable, allowed, advisor_approved=advisor_approved, level=_level())
    waiting = [c.name for code, c in g.unlisted.items() if code not in g.sure]
    if waiting and (not result.schedules or result.schedules[0].hours < (wanted.hours or 0)):
        result = replace(result, reasons=(*result.reasons, Reason(
            "مواد من خطتك مطروحة هذا الفصل، ولم نقترحها لأن دليل المواد لا يذكر متطلباتها: " + "، ".join(waiting) + ".", None)))
    cards = [_card(s, catalog) for s in result.schedules]
    for card in cards:
        if trusted := [r["name"] for r in card["rows"] if r["code"] in g.sure]:
            card["notes"].append(f"أكّدت أنت أنك أنهيت متطلبات {'، '.join(trusted)}، فدليل المواد لا يذكرها. راجع التسجيل إن لم تكن متأكدًا.")
    return result, cards


@advice.route("/schedule", methods=["GET", "POST"])
@student_required
def schedule():
    student = _student()
    if not student:
        return _not_ready()
    if request.method == "GET":
        found = get_db().execute("SELECT s.id, s.data, r.status FROM schedules s LEFT JOIN reviews r ON r.schedule_id = s.id AND r.student_id = s.student_id "
                                 "WHERE s.student_id = ? ORDER BY s.id DESC LIMIT 5", (g.user["id"],))
        return render_template("build.html", step="ask", saved=[{**json.loads(s["data"]), "id": s["id"], "status": s["status"]} for s in found])
    text = request.form.get("text", "").strip()
    if not text or len(text) > MAX_TEXT:
        return render_template("build.html", step="ask", text=text[:MAX_TEXT], error=f"اكتب طلبك في {MAX_TEXT} حرف كحد أقصى.")
    wanted, used = _understand(text, student[0])
    return render_template("build.html", step="confirm", text=text, wanted=wanted, rows=_wish_rows(wanted, student[0]), used=used)


@advice.post("/schedule/results")
@student_required
def results():
    student = _student()
    if not student:
        return _not_ready()
    wanted = _form_request()
    can_overload = _can_overload(wanted, student[2])
    overload_mode = bool(can_overload and request.form.get("overload") == "1")
    result, cards = _results(wanted, student, advisor_approved=overload_mode)
    return render_template("build.html", step="results", wanted=wanted, rows=_wish_rows(wanted, student[0]), result=result, cards=cards,
                           fewer=bool(cards and wanted.hours and cards[0]["hours"] != wanted.hours), probation=on_probation(student[2]),
                           can_overload=can_overload, overload_mode=overload_mode, level=_level(),
                           span=_range(wanted, student, overload_mode) if cards else None)


@advice.post("/schedules")
@student_required
def save():
    wanted, db = _form_request(), get_db()
    want_overload = request.form.get("overload") == "1"
    with db:
        db.execute("BEGIN IMMEDIATE")  # the plan and the timetable cannot change until the schedule is saved
        student = _student()
        if not student:
            return _not_ready()
        if request.form.get("basis") != g.basis:
            return render_template("build.html", step="ask", error="تغيّرت خطتك أو جدول الفصل بعد عرض الجداول. اكتب طلبك من جديد لنبنيها على آخر نسخة."), 409
        if want_overload and not _can_overload(wanted, student[2]):
            abort(400)
        # Built again here, so only a schedule that passed every rule can be saved.
        card = next((c for c in _results(wanted, student, advisor_approved=want_overload)[1] if c["key"] == request.form.get("key")), None)
        if card is None or request.form.get("agreed") != str(card["hours"]):
            abort(400)
        saved = db.execute("INSERT INTO schedules (student_id, plan_id, data) VALUES (?, ?, ?)",
                           (g.user["id"], g.plan_id, json.dumps(card, ensure_ascii=False)))
        if card["hours"] > MAX_HOURS or request.form.get("share") == "1":
            db.execute(
                "INSERT INTO reviews (student_id, schedule_id, hours, overload, status, note) VALUES (?, ?, ?, ?, 'pending', '')",
                (g.user["id"], saved.lastrowid, card["hours"], int(card["hours"] > MAX_HOURS)),
            )
    return redirect(url_for("advice.saved", schedule_id=saved.lastrowid))


@advice.get("/schedules/<int:schedule_id>")
@student_required
def saved(schedule_id):
    row = student_row("schedules", schedule_id)
    review = get_db().execute(
        "SELECT id, hours, overload, status, note FROM reviews WHERE student_id = ? AND schedule_id = ?",
        (g.user["id"], schedule_id),
    ).fetchone()
    return render_template("schedule.html", schedule_id=schedule_id, card=json.loads(row["data"]), review=review, max_hours=MAX_HOURS)
