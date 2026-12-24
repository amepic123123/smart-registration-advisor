"""Search the registration guide by article with Arabic normalization and verbatim quotes."""
import math
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

DEFAULT_GUIDE_PATH = Path(__file__).resolve().parent / "hackathon-student-pack" / "guide" / "registration-guide.md"
NO_MATCH_MESSAGE = "لم يُعثر على نص في دليل التسجيل يجيب عن هذا السؤال. يرجى مراجعة دائرة القبول والتسجيل."

_ARABIC_MAP = str.maketrans("أإآٱةىؤئ", "ااااهيوي")
_PAGE_RE = re.compile(r"^<!--\s*page\s*:\s*([0-9٠-٩۰-۹]+)\s*-->$")
_CHAPTER_RE = re.compile(r"^##\s+(.+?)\s*$")
_ARTICLE_RE = re.compile(r"^###\s+الماد[ةه]\s+([0-9٠-٩۰-۹]+)\s*(?:[:\-—]\s*(.+?))?\s*$")
_TOKEN_RE = re.compile(r"[a-z][+-]|[0-9]+(?:\.[0-9]+)?|[a-z0-9]+|[\u0621-\u064a]+")
_GRADE_CONTEXT_RE = re.compile(r"\b(?:تقدير|علامه|علامات|اشاره|رمز|grade|grades|mark)\b")

_STOP_WORDS = frozenset({
    # Arabic function words and question words
    "في", "من", "علي", "الي", "عن", "مع", "او", "و", "ان", "لا", "لم", "لن",
    "ما", "هو", "هي", "هم", "هن", "هذا", "هذه", "ذلك", "تلك", "التي", "الذي",
    "الذين", "كل", "بين", "قد", "هل", "كيف", "متي", "اين", "وين", "شو", "ايش",
    "كم", "اذا", "لو", "كان", "يكون", "تكون", "عند", "لدي", "حتي", "فقط", "اي",
    "ايضا", "كما", "اما", "لكن", "بل", "ثم", "انا", "انت", "نحن", "اليه", "فيها",
    "فيه", "منها", "منه", "عليها", "عليه", "له", "لها", "لهم", "به", "بها",
    "يتم", "تتم", "تم", "هنا", "هناك", "بشكل", "وفق", "حسب",
    "الاتي", "يلي", "نفسه", "نفسها", "بعض", "خلال", "ضد", "نحو",
    "بدي", "اريد", "ممكن", "اقدر", "استطيع", "يستطيع", "يحق", "يجوز", "يجب",
    # English stop words
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "should",
    "could", "can", "may", "might", "must", "to", "of", "in", "for", "on",
    "at", "by", "with", "from", "about", "as", "into", "like", "through",
    "over", "between", "out", "during", "without", "under", "around", "and",
    "or", "but", "if", "then", "when", "where", "why", "how", "what", "which",
    "who", "this", "that", "these", "those", "i", "me", "my", "we", "our",
    "you", "your", "he", "him", "his", "she", "her", "it", "its", "they",
    "them", "their", "there", "here", "not", "no", "yes", "get", "take",
    "many", "much", "any", "all", "one", "two", "more", "than", "also",
})

# Canonical Arabic stems so singular/plural/verb forms match reliably.
_CANONICAL = {
    "ساعه": "ساعه", "ساعات": "ساعه", "ساعتين": "ساعه", "ساعاتها": "ساعه",
    "ماده": "ماده", "مواد": "ماده", "مادتين": "ماده", "مادته": "ماده",
    "مساق": "ماده", "مساقات": "ماده",
    "شعبه": "شعبه", "شعب": "شعبه", "شعبتين": "شعبه",
    "فصل": "فصل", "فصول": "فصل", "فصلين": "فصل", "فصلي": "فصل",
    "متطلب": "متطلب", "متطلبات": "متطلب", "متطلبها": "متطلب", "متطلباتها": "متطلب",
    "سابق": "سابق", "سابقه": "سابق", "سابقا": "سابق",
    "متزامن": "متزامن", "متزامنه": "متزامن",
    "تقدير": "تقدير", "تقديرات": "تقدير", "تقديره": "تقدير",
    "علامه": "تقدير", "علامات": "تقدير", "درجه": "تقدير", "درجات": "تقدير",
    "محاضره": "محاضره", "محاضرات": "محاضره", "محاضراتهما": "محاضره", "محاضرتين": "محاضره",
    "موعد": "موعد", "مواعيد": "موعد", "وقت": "موعد", "اوقات": "موعد",
    "مقعد": "مقعد", "مقاعد": "مقعد",
    "طالب": "طالب", "طلبه": "طالب", "طلاب": "طالب", "للطالب": "طالب",
    "نجاح": "نجاح", "نجح": "نجاح", "ينجح": "نجاح", "ناجح": "نجاح", "ناجحا": "نجاح", "يجتاز": "نجاح",
    "اعاده": "اعاده", "يعيد": "اعاده", "اعيد": "اعاده", "تعيد": "اعاده", "معاده": "اعاده",
    "تحسين": "اعاده",
    "انسحاب": "انسحاب", "انسحب": "انسحاب", "ينسحب": "انسحاب", "اسحب": "انسحاب", "منسحب": "انسحاب",
    "تخرج": "تخرج", "تخرجه": "تخرج", "يتخرج": "تخرج", "اتخرج": "تخرج", "متوقع": "تخرج",
    "تسجيل": "تسجيل", "سجل": "تسجيل", "يسجل": "تسجيل", "اسجل": "تسجيل", "مسجلين": "تسجيل", "مسجل": "تسجيل",
    "صعوبه": "صعوبه", "صعوبتها": "صعوبه", "صعب": "صعوبه", "صعبه": "صعوبه", "صعبتان": "صعوبه",
    "تعارض": "تعارض", "تتعارض": "تعارض", "تداخل": "تعارض", "يتعارض": "تعارض",
    "ممتلئه": "ممتلئه", "ممتلئ": "ممتلئه", "اكتملت": "ممتلئه", "سعه": "سعه", "سعتها": "سعه",
    "انذار": "انذار", "منذر": "انذار",
    "اكاديمي": "اكاديمي", "اكاديميه": "اكاديمي",
    "معدل": "معدل", "معدله": "معدل", "تراكمي": "تراكمي", "تراكميه": "تراكمي",
    "مرشد": "مرشد", "ارشاد": "مرشد", "اتحاد": "اتحاد",
    "موافقه": "موافقه", "موافق": "موافقه",
    "اسبوع": "اسبوع", "اسبوعا": "اسبوع", "اسبوعين": "اسبوع", "اسابيع": "اسبوع", "اسبوعيا": "اسبوع",
    "عبء": "عبء", "عبئه": "عبء",
    "حد": "حد", "كحد": "حد", "بحد": "حد", "لحد": "حد", "حدود": "حد",
    "اعلي": "اعلي", "اقصي": "اعلي",
    "ادني": "ادني",
    "مطروحه": "مطروحه", "مطروح": "مطروحه", "تطرح": "مطروحه",
    "مكتمله": "مكتمله", "مكتمل": "مكتمله", "اكمال": "مكتمله",
    "خصوصيه": "خصوصيه", "سريه": "خصوصيه", "يحجب": "خصوصيه", "حذف": "حذف",
    "اضافه": "اضافه", "اضافتها": "اضافه", "فتره": "فتره", "فترات": "فتره", "مبكر": "مبكر",
    "معتمد": "معتمد", "معتمده": "معتمد",
    "منجز": "منجز", "منجزه": "منجز", "انجاز": "منجز",
    "صيفي": "صيفي", "صيف": "صيفي",
    "رئيسي": "رئيسي", "رئيسيين": "رئيسي",
    "جدول": "جدول", "جدوله": "جدول", "جداول": "جدول",
    "مراجعه": "مراجعه", "اختياري": "اختياري", "اختياريه": "اختياري",
    "مساعد": "مساعد", "ذكي": "ذكي", "اقتراحات": "مساعد", "تقترح": "مساعد",
    "راسب": "f", "رسوب": "f", "رسبت": "f", "ارسب": "f",
    "نقطه": "نقاط", "نقاط": "نقاط", "سلم": "سلم",
    "دليل": "دليل", "احكام": "احكام", "عميد": "عميد", "كليه": "كليه",
    "مشروع": "مشروع", "اجباريه": "اجباريه", "خطه": "خطه", "خطته": "خطه",
}

# English registration terms mapped to canonical Arabic guide terms.
_EN_TERMS = {
    "probation": ("انذار",),
    "warning": ("انذار",),
    "prerequisite": ("متطلب", "سابق"),
    "prerequisites": ("متطلب", "سابق"),
    "prereq": ("متطلب", "سابق"),
    "prereqs": ("متطلب", "سابق"),
    "corequisite": ("متطلب", "متزامن"),
    "corequisites": ("متطلب", "متزامن"),
    "coreq": ("متطلب", "متزامن"),
    "coreqs": ("متطلب", "متزامن"),
    "repeat": ("اعاده",),
    "repeating": ("اعاده",),
    "retake": ("اعاده",),
    "retaking": ("اعاده",),
    "improve": ("اعاده",),
    "withdraw": ("انسحاب",),
    "withdrawal": ("انسحاب",),
    "withdrawing": ("انسحاب",),
    "drop": ("انسحاب",),
    "incomplete": ("مكتمله",),
    "conflict": ("تعارض",),
    "conflicts": ("تعارض",),
    "clash": ("تعارض",),
    "clashes": ("تعارض",),
    "overlap": ("تعارض",),
    "overlapping": ("تعارض",),
    "capacity": ("سعه",),
    "seat": ("مقعد",),
    "seats": ("مقعد",),
    "full": ("ممتلئه",),
    "section": ("شعبه",),
    "sections": ("شعبه",),
    "difficulty": ("صعوبه",),
    "difficult": ("صعوبه",),
    "hard": ("صعوبه",),
    "gpa": ("معدل", "تراكمي"),
    "grade": ("تقدير",),
    "grades": ("تقدير",),
    "grading": ("تقدير",),
    "scale": ("سلم",),
    "points": ("نقاط",),
    "graduate": ("تخرج",),
    "graduating": ("تخرج",),
    "graduation": ("تخرج",),
    "summer": ("صيفي",),
    "semester": ("فصل",),
    "semesters": ("فصل",),
    "term": ("فصل",),
    "terms": ("فصل",),
    "advisor": ("مرشد",),
    "union": ("اتحاد",),
    "approval": ("موافقه",),
    "review": ("مراجعه",),
    "optional": ("اختياري",),
    "privacy": ("خصوصيه",),
    "private": ("خصوصيه",),
    "confidential": ("خصوصيه",),
    "delete": ("حذف",),
    "maximum": ("اعلي",),
    "max": ("اعلي",),
    "overload": ("اعلي", "عبء"),
    "limit": ("حد",),
    "minimum": ("ادني",),
    "min": ("ادني",),
    "credit": ("ساعه",),
    "credits": ("ساعه",),
    "hour": ("ساعه",),
    "hours": ("ساعه",),
    "load": ("عبء",),
    "pass": ("نجاح",),
    "passed": ("نجاح",),
    "passing": ("نجاح",),
    "fail": ("f",),
    "failed": ("f",),
    "failing": ("f",),
    "offered": ("مطروحه",),
    "timetable": ("جدول",),
    "schedule": ("جدول",),
    "registration": ("تسجيل",),
    "register": ("تسجيل",),
    "early": ("مبكر",),
    "deadline": ("فتره",),
    "period": ("فتره",),
    "add": ("اضافه",),
    "course": ("ماده",),
    "courses": ("ماده",),
    "lecture": ("محاضره",),
    "lectures": ("محاضره",),
    "time": ("موعد",),
    "times": ("موعد",),
    "dean": ("عميد",),
    "assistant": ("مساعد",),
    "smart": ("ذكي",),
    "plan": ("خطه",),
    "project": ("مشروع",),
    "week": ("اسبوع",),
    "weeks": ("اسبوع",),
    "student": ("طالب",),
    "students": ("طالب",),
    "university": ("جامعه",),
}

_GENERIC_TERMS = frozenset({"طالب", "جامعه", "نظام", "دليل", "ماده", "فصل", "ساعه", "تسجيل"})


@dataclass(frozen=True)
class Article:
    number: int
    title: str
    text: str  # Verbatim body copied directly from the guide file.
    page: int | None = None
    chapter: str = ""


@dataclass(frozen=True)
class Match:
    article: Article
    quote: str  # Verbatim line copied directly from article.text.
    score: float


@dataclass(frozen=True)
class GuideAnswer:
    found: bool
    article: Article | None
    quote: str | None
    message: str


def normalize(text: str) -> str:
    """Normalize Arabic spelling variants, diacritics, tatweel and digits."""
    text = unicodedata.normalize("NFKC", text).lower()
    text = "".join(c for c in text if unicodedata.category(c) not in ("Cf", "Mn") and c != "ـ")
    text = "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in text)
    return text.translate(_ARABIC_MAP)


def _strip_arabic_prefix(token: str) -> str:
    for prefix in ("وال", "بال", "كال", "فال", "ولل", "فلل"):
        if token.startswith(prefix) and len(token) - len(prefix) >= 3:
            return token[len(prefix):]
    if token.startswith("لل") and len(token) >= 5:
        return token[2:]
    if token.startswith("ال") and len(token) >= 4:
        return token[2:]
    return token


def _stem(token: str) -> tuple[str, ...]:
    if token in _EN_TERMS:
        return _EN_TERMS[token]
    if not token or token.isascii():
        return (token,)
    if token in _CANONICAL:
        return (_CANONICAL[token],)
    bare = _strip_arabic_prefix(token)
    if bare in _CANONICAL:
        return (_CANONICAL[bare],)
    if bare and bare[0] in "وبفكل" and len(bare) >= 5:
        inner = bare[1:]
        if inner in _CANONICAL:
            return (_CANONICAL[inner],)
        if inner.startswith("ال") and len(inner) >= 4:
            sub = inner[2:]
            return (_CANONICAL.get(sub, sub),)
        return (bare, inner)
    return (bare,)


def _extract_terms(text: str, *, include_grades: bool = False) -> list[str]:
    norm = normalize(text)
    has_grade_ctx = include_grades or bool(_GRADE_CONTEXT_RE.search(norm))
    has_arabic = any("\u0621" <= c <= "\u064a" for c in norm)
    tokens = _TOKEN_RE.findall(norm)
    terms: list[str] = []
    for tok in tokens:
        if tok in ("a", "i") and (has_grade_ctx or (has_arabic and tok == "i")):
            terms.append(tok)
            continue
        if tok in _STOP_WORDS:
            continue
        stemmed = _stem(tok)
        for s in stemmed:
            if s and s not in _STOP_WORDS:
                terms.append(s)
    return terms


def _to_int(digits: str) -> int:
    return int("".join(str(unicodedata.digit(c)) for c in digits))


class Guide:
    """Indexed registration guide backed by exact verbatim article text."""

    def __init__(self, articles: tuple[Article, ...]):
        self.articles = tuple(sorted(articles, key=lambda a: a.number))
        self._by_number = {a.number: a for a in self.articles}
        self._title_terms: dict[int, set[str]] = {}
        self._body_terms: dict[int, list[str]] = {}
        self._article_term_set: dict[int, set[str]] = {}
        self._norm_text: dict[int, str] = {}
        self._df: dict[str, int] = {}

        for art in self.articles:
            t_terms = set(_extract_terms(art.title, include_grades=True))
            b_terms = _extract_terms(art.text, include_grades=True)
            all_terms = t_terms | set(b_terms)
            self._title_terms[art.number] = t_terms
            self._body_terms[art.number] = b_terms
            self._article_term_set[art.number] = all_terms
            self._norm_text[art.number] = normalize(f"{art.title} {art.text}")
            for term in all_terms:
                self._df[term] = self._df.get(term, 0) + 1

        self._n = max(len(self.articles), 1)
        self._idf = {
            term: math.log((self._n + 1) / (df + 1)) + 1.0
            for term, df in self._df.items()
        }

    def article(self, number: int) -> Article | None:
        return self._by_number.get(number)

    def verify_quote(self, article_number: int, quote: str) -> bool:
        """Return True only if quote appears character-for-character in the article."""
        if not isinstance(quote, str) or not quote.strip():
            return False
        art = self._by_number.get(article_number)
        return art is not None and quote in art.text

    def _best_line(self, art: Article, query_terms: list[str], norm_query: str) -> str:
        lines = [line for line in art.text.splitlines() if line.strip()]
        if not lines:
            return art.text
        if not query_terms:
            return lines[0]
        unique_q = list(dict.fromkeys(query_terms))
        best_line = lines[0]
        best_score = -1.0
        for line in lines:
            line_terms = set(_extract_terms(line, include_grades=True))
            score = sum(self._idf.get(t, 1.0) for t in unique_q if t in line_terms)
            if norm_query and norm_query in normalize(line):
                score += 2.0
            if score > best_score:
                best_score = score
                best_line = line
        return best_line

    def quote_for(self, article_number: int, query: str = "") -> str | None:
        """Return a verbatim line from the given article, optionally matching query."""
        art = self._by_number.get(article_number)
        if art is None:
            return None
        q_terms = _extract_terms(query) if query else []
        return self._best_line(art, q_terms, normalize(query).strip() if query else "")

    def search(self, query: str, limit: int = 5) -> list[Match]:
        """Score articles by matching normalized terms and return top matches."""
        if not isinstance(query, str) or not query.strip() or limit <= 0:
            return []
        norm_query = normalize(query).strip()
        q_terms = _extract_terms(query)
        unique_q = list(dict.fromkeys(q_terms))
        if not unique_q:
            return []

        results: list[Match] = []
        for art in self.articles:
            t_set = self._title_terms[art.number]
            b_list = self._body_terms[art.number]
            all_set = self._article_term_set[art.number]

            matched = [t for t in unique_q if t in all_set]
            if not matched:
                continue

            # Guard against false positives where an off-topic question shares only
            # a generic carrier word (e.g. "جامعة" or "طالب") with an article.
            specific_matched = [
                t for t in matched
                if t not in _GENERIC_TERMS and self._df.get(t, 0) <= self._n * 0.5
            ]
            coverage = len(matched) / len(unique_q)
            if len(unique_q) >= 2 and not specific_matched and coverage < 0.6:
                continue

            score = 0.0
            for t in matched:
                idf = self._idf.get(t, 1.0)
                if t in t_set:
                    score += 2.5 * idf
                tf = b_list.count(t)
                if tf:
                    score += (1.0 + math.log(tf)) * idf
            if len(matched) > 1:
                score *= 1.0 + 0.35 * coverage
            if len(norm_query) >= 3 and norm_query in self._norm_text[art.number]:
                score += 2.0

            quote = self._best_line(art, unique_q, norm_query)
            results.append(Match(article=art, quote=quote, score=round(score, 4)))

        results.sort(key=lambda m: (-m.score, m.article.number))
        return results[:limit]

    def articles_for_ai(self, query: str, limit: int = 5) -> dict[int, str]:
        """Return {article_number: verbatim_text} for ai_client.find_quote()."""
        return {m.article.number: m.article.text for m in self.search(query, limit=limit)}

    def answer(self, query: str) -> GuideAnswer:
        """Return the top verbatim quote for query, or a clear no-match message."""
        matches = self.search(query, limit=1)
        if not matches:
            return GuideAnswer(found=False, article=None, quote=None, message=NO_MATCH_MESSAGE)
        top = matches[0]
        return GuideAnswer(
            found=True,
            article=top.article,
            quote=top.quote,
            message=f"المادة {top.article.number}: {top.article.title}",
        )


def parse_guide(text: str) -> Guide:
    """Parse a markdown registration guide into indexed articles with verbatim bodies."""
    articles: list[Article] = []
    page: int | None = None
    chapter = ""
    current_num: int | None = None
    current_title = ""
    current_page: int | None = None
    current_chapter = ""
    body_lines: list[str] = []

    def flush():
        nonlocal current_num, current_title, current_page, current_chapter, body_lines
        if current_num is None:
            return
        while body_lines and not body_lines[0].strip():
            body_lines.pop(0)
        while body_lines and not body_lines[-1].strip():
            body_lines.pop()
        articles.append(Article(
            number=current_num,
            title=current_title,
            text="\n".join(body_lines),
            page=current_page,
            chapter=current_chapter,
        ))
        current_num = None
        current_title = ""
        body_lines = []

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        page_match = _PAGE_RE.match(stripped)
        if page_match:
            flush()
            page = _to_int(page_match.group(1))
            continue
        chapter_match = _CHAPTER_RE.match(stripped)
        if chapter_match:
            flush()
            chapter = chapter_match.group(1).strip()
            continue
        article_match = _ARTICLE_RE.match(stripped)
        if article_match:
            flush()
            current_num = _to_int(article_match.group(1))
            current_title = (article_match.group(2) or "").strip()
            current_page = page
            current_chapter = chapter
            continue
        if current_num is not None:
            body_lines.append(raw_line)

    flush()
    return Guide(tuple(articles))


def load_guide(path: Path | str = DEFAULT_GUIDE_PATH) -> Guide:
    """Load and parse a registration guide markdown file from disk."""
    return parse_guide(Path(path).read_text(encoding="utf-8"))
