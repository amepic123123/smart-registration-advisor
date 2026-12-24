"""Union academic advisor review (Article 18): opt-in schedule sharing, approve and reject."""
import json

from flask import Blueprint, abort, g, redirect, render_template, request, url_for

from app import get_db
from auth import advisor_required, student_required, student_row
from rules import MAX_HOURS

advisor = Blueprint("advisor", __name__)
MAX_NOTE = 500
NOTES = ("الجدول مناسب", "خفّف الساعات هذا الفصل", "وزّع المواد الصعبة على فصلين", "راجعني قبل التسجيل")  # one tap instead of typing
_PENDING_FIRST = "ORDER BY CASE r.status WHEN 'pending' THEN 0 ELSE 1 END, r.overload DESC, r.id DESC"


def _shared_review(review_id):
    if not 0 < review_id < 2**63:
        abort(404)
    # Never queries users, student_identity, or plans: the advisor sees only the shared schedule.
    row = get_db().execute(
        "SELECT r.id, r.hours, r.overload, r.status, r.note, s.data "
        "FROM reviews r JOIN schedules s ON s.id = r.schedule_id AND s.student_id = r.student_id "
        "WHERE r.id = ?",
        (review_id,),
    ).fetchone()
    if row is None:
        abort(404)
    return row


@advisor.post("/schedules/<int:schedule_id>/share")
@student_required
def share(schedule_id):
    schedule = student_row("schedules", schedule_id)
    latest = get_db().execute("SELECT max(id) FROM plans WHERE student_id = ? AND confirmed = 1", (g.user["id"],)).fetchone()[0]
    if schedule["plan_id"] != latest:
        abort(409)  # built on an older plan, so its GPA condition may no longer hold
    card = json.loads(schedule["data"])
    hours = int(card["hours"])
    overload = 1 if hours > MAX_HOURS else 0
    db = get_db()
    with db:
        db.execute(
            "INSERT INTO reviews (student_id, schedule_id, hours, overload, status, note) "
            "VALUES (?, ?, ?, ?, 'pending', '') "
            "ON CONFLICT(student_id, schedule_id) DO UPDATE SET status = 'pending', note = '', hours = excluded.hours, overload = excluded.overload",
            (g.user["id"], schedule_id, hours, overload),
        )
    return redirect(url_for("advice.saved", schedule_id=schedule_id))


@advisor.post("/schedules/<int:schedule_id>/unshare")
@student_required
def unshare(schedule_id):
    student_row("schedules", schedule_id)
    db = get_db()
    with db:
        db.execute(
            "DELETE FROM reviews WHERE student_id = ? AND schedule_id = ?",
            (g.user["id"], schedule_id),
        )
    return redirect(url_for("advice.saved", schedule_id=schedule_id))


@advisor.get("/advisor")
@advisor_required
def inbox():
    rows = get_db().execute(
        "SELECT r.id, r.hours, r.overload, r.status, s.data "
        "FROM reviews r JOIN schedules s ON s.id = r.schedule_id AND s.student_id = r.student_id " + _PENDING_FIRST
    ).fetchall()
    return render_template("advisor.html", reviews=[{**dict(row), "card": json.loads(row["data"])} for row in rows])


@advisor.get("/advisor/reviews/<int:review_id>")
@advisor_required
def detail(review_id):
    row = _shared_review(review_id)
    waiting = get_db().execute("SELECT r.id FROM reviews r WHERE r.status = 'pending' AND r.id != ? " + _PENDING_FIRST + " LIMIT 1", (review_id,)).fetchone()
    return render_template("advisor_review.html", review=row, card=json.loads(row["data"]), max_note=MAX_NOTE, notes=NOTES,
                           next_id=waiting and waiting["id"])


@advisor.post("/advisor/reviews/<int:review_id>")
@advisor_required
def decide(review_id):
    decision = request.form.get("decision", "").strip()
    note = request.form.get("note", "").strip()
    if decision not in ("approved", "rejected") or len(note) > MAX_NOTE:
        abort(400)
    if not 0 < review_id < 2**63:
        abort(404)
    db = get_db()
    with db:
        updated = db.execute(
            "UPDATE reviews SET status = ?, note = ? WHERE id = ?",
            (decision, note, review_id),
        )
    if updated.rowcount == 0:
        abort(404)
    return redirect(url_for("advisor.detail", review_id=review_id))
