"""Stand-alone 'Rate My Condition' (وضعي الدراسي) student page. Zero AI calls."""
from flask import Blueprint, g, render_template, request

from advice import _it_majors, _student
from app import get_db
from auth import student_required
from condition import evaluate_condition
from eligibility import decide
from store import load_plan

condition_bp = Blueprint("condition", __name__)


@condition_bp.after_request
def _no_store(response):
    response.cache_control.no_store = True
    return response


@condition_bp.get("/condition")
@student_required
def view():
    student = _student()
    if not student:
        return render_template("not_ready.html")
    catalog, timetable, status = student
    plan = load_plan(get_db(), g.user["id"])
    decisions = decide(
        status,
        catalog,
        timetable,
        timetable_names={s.course_code: s.name for s in timetable if s.name},
    )
    requested = (request.args.get("major") or "").strip().lower() or None
    prereq_catalog = {**_it_majors(), **catalog}
    report = evaluate_condition(
        plan,
        status,
        catalog,
        timetable,
        decisions,
        requested_major=requested,
        prereq_catalog=prereq_catalog,
    )
    take_now = [c for c in report.priority_courses if c.can_take_now][:4]
    return render_template("condition.html", report=report, take_now=take_now)
