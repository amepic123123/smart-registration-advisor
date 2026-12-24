import secrets
import sqlite3
from functools import wraps

import click
from flask import Blueprint, abort, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from app import get_db

auth = Blueprint("auth", __name__)


@auth.app_template_global()
def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def _start(user):
    if user["role"] == "student":
        return redirect(url_for("plans.upload"))
    if user["role"] == "advisor":
        return redirect(url_for("advisor.inbox"))
    return redirect(url_for("home"))


@auth.before_app_request
def check_request():
    g.user = None
    if "user_id" in session:
        g.user = get_db().execute(
            "SELECT id, role FROM users WHERE id = ?", (session["user_id"],)
        ).fetchone()
    if request.method == "POST":
        expected = session.get("csrf_token")
        supplied = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
            if g.user and request.endpoint == "auth.login":
                return _start(g.user)  # the button was tapped twice and the first tap logged in
            abort(400)


@auth.after_app_request
def prevent_private_caching(response):
    if g.get("user") or request.blueprint == "auth":
        response.cache_control.no_store = True
    return response


def _require(role):
    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("auth.login"))
            if g.user["role"] != role:
                abort(404)
            return view(*args, **kwargs)
        return wrapped
    return decorate


def account_error(username, password):
    """What is wrong with a new account's username or password, or None."""
    if len(username) > 50:
        return "اسم المستخدم طويل. الحد الأقصى 50 حرفًا."
    if not 8 <= len(password) <= 200:
        return "كلمة المرور يجب أن تكون من 8 إلى 200 حرف."
    return None


student_required = _require("student")
admin_required = _require("admin")
advisor_required = _require("advisor")


def student_row(table, row_id):
    if not g.user or g.user["role"] != "student" or table not in ("plans", "schedules"):
        abort(404)
    if not 0 < row_id < 2**63:
        abort(404)
    row = get_db().execute(
        f"SELECT * FROM {table} WHERE id = ? AND student_id = ?", (row_id, g.user["id"])
    ).fetchone()
    if row is None:
        abort(404)
    return row


@auth.route("/signup", methods=["GET", "POST"])
def signup():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        name = request.form.get("full_name", "").strip()
        number = request.form.get("university_number", "").strip()
        if not (username and password.strip() and name and number):
            error = "يرجى تعبئة جميع الحقول."
        elif error := account_error(username, password):
            pass
        elif len(name) > 100:
            error = "الاسم طويل. الحد الأقصى 100 حرف."
        elif not (number.isdecimal() and 5 <= len(number) <= 15):
            error = "الرقم الجامعي أرقام فقط، من 5 إلى 15 رقمًا."
        else:
            db = get_db()
            try:
                with db:
                    user = db.execute(
                        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'student')",
                        (username, generate_password_hash(password)),
                    )
                    db.execute(
                        "INSERT INTO student_identity (student_id, full_name, university_number) VALUES (?, ?, ?)",
                        (user.lastrowid, name, number),
                    )
                return redirect(url_for("auth.login"))
            except sqlite3.IntegrityError:
                error = "تعذّر إنشاء الحساب. جرّب اسم مستخدم آخر."
    return render_template("auth.html", signup=True, error=error)


@auth.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        user = get_db().execute(
            "SELECT id, password_hash, role FROM users WHERE username = ?",
            (request.form.get("username", "").strip(),),
        ).fetchone()
        password = request.form.get("password", "")
        if user is None:
            generate_password_hash(password)  # Match the work of checking a real account.
        elif check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            return _start(user)
        error = "اسم المستخدم أو كلمة المرور غير صحيحة."
    return render_template("auth.html", signup=False, error=error)


@auth.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


@auth.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin(username, password):
    if not username.strip() or not password.strip():
        raise click.ClickException("Username and password are required.")
    if account_error(username.strip(), password):
        raise click.ClickException("Use a username of up to 50 characters and a password of 8 to 200.")
    db = get_db()
    try:
        with db:
            db.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (username.strip(), generate_password_hash(password)),
            )
    except sqlite3.IntegrityError:
        raise click.ClickException("Account could not be created.") from None
    click.echo("Admin created.")


@auth.cli.command("create-advisor")
@click.argument("username")
@click.password_option()
def create_advisor(username, password):
    if not username.strip() or not password.strip():
        raise click.ClickException("Username and password are required.")
    if account_error(username.strip(), password):
        raise click.ClickException("Use a username of up to 50 characters and a password of 8 to 200.")
    db = get_db()
    try:
        with db:
            db.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'advisor')",
                (username.strip(), generate_password_hash(password)),
            )
    except sqlite3.IntegrityError:
        raise click.ClickException("Account could not be created.") from None
    click.echo("Advisor created.")
