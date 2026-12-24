"""Student-only 'Ask the guide' page with verbatim quote verification."""
from functools import lru_cache
from pathlib import Path

from flask import Blueprint, current_app, g, render_template, request

import ai_client
from app import get_db
from auth import student_required
from guide import DEFAULT_GUIDE_PATH, NO_MATCH_MESSAGE, load_guide

guide_bp = Blueprint("guide", __name__)


@lru_cache(maxsize=8)
def _cached_guide(path_str: str):
    return load_guide(Path(path_str))


def _current_guide():
    path = Path(current_app.config.get("GUIDE_PATH", DEFAULT_GUIDE_PATH))
    return _cached_guide(str(path.resolve()))


def _student_identity():
    row = get_db().execute(
        "SELECT full_name, university_number FROM student_identity WHERE student_id = ?",
        (g.user["id"],),
    ).fetchone()
    if row is None:
        return "", ""
    return row["full_name"], row["university_number"]


def answer_question(guide, db, question: str, full_name: str, university_number: str):
    """Find a verbatim guide quote for question via ChatGPT, falling back to plain search.

    Returns (Article, verbatim_quote) or None when the guide has no verified answer.
    """
    matches = guide.search(question, limit=5)
    if matches:
        articles = {m.article.number: m.article.text for m in matches}
    else:
        articles = {a.number: a.text for a in guide.articles}
    try:
        found = ai_client.find_quote(db, question, full_name, university_number, articles)
    except ai_client.AIUnavailable:
        # Plain-code fallback when ChatGPT is unavailable or text cannot be cleaned safely.
        if not matches:
            return None
        plain = guide.answer(question)
        if plain.found and plain.article and plain.quote and guide.verify_quote(plain.article.number, plain.quote):
            return plain.article, plain.quote
        return None

    if found is None:
        return None
    article_num, quote = found
    if article_num not in articles or not guide.verify_quote(article_num, quote):
        return None
    article = guide.article(article_num)
    if article is None:
        return None
    return article, quote.strip()


@guide_bp.route("/guide", methods=["GET", "POST"])
@student_required
def ask():
    question = ""
    error = None
    result = None
    not_found = False

    if request.method == "POST":
        question = request.form.get("question", "").strip()
        if not question:
            error = "يرجى كتابة سؤالك أولاً."
        elif len(question) > ai_client.MAX_TEXT:
            error = f"السؤال طويل جدًا. الحد الأقصى {ai_client.MAX_TEXT} حرف."
        else:
            guide = _current_guide()
            full_name, university_number = _student_identity()
            found = answer_question(guide, get_db(), question, full_name, university_number)
            if found is None:
                not_found = True
            else:
                article, quote = found
                result = {"article": article, "quote": quote}

    return render_template(
        "guide.html",
        question=question,
        error=error,
        result=result,
        not_found=not_found,
        no_match_message=NO_MATCH_MESSAGE,
        max_length=ai_client.MAX_TEXT,
    )
