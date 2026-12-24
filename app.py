import os
import secrets
import sqlite3
from pathlib import Path

from flask import Flask, current_app, g, render_template
from werkzeug.exceptions import HTTPException

_PROBLEMS = {
    400: ("انتهت صلاحية الصفحة", "لم نستطع قبول هذا الطلب. ارجع وافتح الصفحة من جديد، ثم حاول مرة أخرى."),
    404: ("الصفحة غير موجودة", "الرابط غير صحيح، أو ليست لديك صلاحية لفتحه."),
    409: ("تغيّرت البيانات", "تغيّرت خطتك أو بيانات الجامعة بعد فتح الصفحة. ارجع وابدأ الخطوة من جديد."),
}


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _load_key(path):
    try:
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    key = path.read_text().strip()
    if not key:
        raise RuntimeError("Empty instance secret key")
    return key


def create_app(config=None):
    from advice import advice
    from admin_page import admin_bp
    from advisor_page import advisor
    from auth import auth
    from plans import plans
    from guide_page import guide_bp

    config = config or {}
    app = Flask(__name__, instance_path=config.get("INSTANCE_PATH"))
    instance = Path(app.instance_path)
    instance.mkdir(mode=0o700, parents=True, exist_ok=True)
    app.config.from_mapping(DATABASE=instance / "advisor.sqlite3", SECRET_KEY=os.getenv("SECRET_KEY"))
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")
    app.config.update(config)
    if not app.secret_key:
        app.secret_key = _load_key(instance / "secret_key")

    app.register_blueprint(plans)
    app.register_blueprint(auth, cli_group=None)
    app.register_blueprint(advice)
    app.register_blueprint(advisor)
    app.register_blueprint(guide_bp)
    app.register_blueprint(admin_bp)
    app.teardown_appcontext(close_db)
    with app.app_context(), app.open_resource("schema.sql", "r") as schema:
        get_db().executescript(schema.read())

    @app.errorhandler(HTTPException)
    def problem(error):
        title, text = _PROBLEMS.get(error.code, ("حدث خطأ", "لم نتمكن من إكمال طلبك. ارجع وحاول مرة أخرى."))
        return render_template("error.html", title=title, text=text), error.code, {
            k: v for k, v in error.get_headers() if k == "Allow"}

    @app.get("/")
    def home():
        return render_template("home.html")

    return app


def load_env(path=Path(__file__).with_name(".env")):
    """Keys live in .env, which Git ignores. Only a real start reads it, so tests never reach a model."""
    if path.exists():
        for line in path.read_text().splitlines():
            key, found, value = line.partition("=")
            if found and key.strip() and not key.lstrip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip())


if __name__ == "__main__":
    load_env()
    create_app().run()
