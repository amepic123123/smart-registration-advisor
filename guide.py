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
_CLAUSE_SPLIT_RE = re.compile(r"(?<!\d)\.(?!\d)|[,،;؛!?؟:\n]+")
_NEGATORS = frozenset({"غير", "not"})
_HARD_BREAKS = frozenset({"هو", "هي", "هم", "هن", "و", "او", "اذا", "الا", "is", "are", "was", "were", "and", "or", "but", "if"})
_SOFT_BREAKS = frozenset({"في", "من", "الي", "علي", "خلال", "عندما", "حيث", "هذا", "هذه", "in", "on", "for", "at", "with", "when", "where", "this", "that"})
_GRADE_CONTEXT_RE = re.compile(r"\b(?:تقدير|علامه|علامات|اشاره|رمز|grade|grades|mark)\b")
_NUMERIC_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?$")

_STOP_WORDS = frozenset({
    # Arabic function words, question words, prepositions, and dialect modals
    "في", "من", "علي", "الي", "عن", "مع", "او", "و", "ب", "ل", "ف", "ك",
    "ان", "لا", "لم", "لن", "ما", "هو", "هي", "هم", "هن", "هذا", "هذه",
    "ذلك", "تلك", "التي", "الذي", "الذين", "اللي", "كل", "بين", "قد",
    "هل", "كيف", "متي", "اين", "وين", "شو", "ايش", "مين", "ليش", "قديش",
    "كم", "اذا", "لو", "كان", "يكون", "تكون", "عند", "عندي", "عندك", "عنده",
    "لدي", "حتي", "فقط", "اي", "ايه", "ايضا", "كما", "اما", "لكن", "بل", "ثم",
    "انا", "انت", "انتي", "نحن", "هيك", "هاد", "هاذ", "هاي", "هذي",
    "لي", "لك", "له", "لها", "لهم", "لنا", "لكم",
    "بي", "بك", "به", "بها", "بهم", "بنا",
    "مني", "منك", "منه", "منها", "منهم",
    "عني", "عنك", "عنه", "عنها", "عنهم",
    "معي", "معك", "معه", "معها",
    "عليه", "عليها", "عليهم", "اليه", "اليها", "فيه", "فيها", "فيك",
    "يتم", "تتم", "تم", "هنا", "هناك", "بشكل", "وفق", "حسب", "سمحت",
    "الاتي", "يلي", "نفسه", "نفسها", "بعض", "خلال", "ضد", "نحو",
    "بدي", "بدك", "بده", "بدنا", "اريد", "يريد", "ممكن", "لازم",
    "اقدر", "بقدر", "تقدر", "بتقدر", "يقدر", "بيقدر", "نقدر", "بنقدر",
    "استطيع", "يستطيع", "تستطيع", "يحق", "يجوز", "يجب", "ينفع", "بصير", "يصير",
    # English stop words
    "the", "a", "an", "am", "is", "are", "was", "were", "be", "been", "being",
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

# Canonical Arabic word families (irregular plurals, verb roots, and dialect synonyms).
_CANONICAL = {
    "ساعه": "ساعه", "ساعات": "ساعه", "ساعتين": "ساعه",
    "ماده": "ماده", "مواد": "ماده", "مادتين": "ماده", "مساق": "ماده", "مساقات": "ماده",
    "شعبه": "شعبه", "شعب": "شعبه", "شعبتين": "شعبه",
    "فصل": "فصل", "فصول": "فصل", "فصلين": "فصل",
    "متطلب": "متطلب", "متطلبات": "متطلب",
    "سابق": "سابق", "سابقه": "سابق", "سابقا": "سابق",
    "متزامن": "متزامن", "متزامنه": "متزامن",
    "تقدير": "تقدير", "تقديرات": "تقدير", "علامه": "تقدير", "علامات": "تقدير",
    "درجه": "تقدير", "درجات": "تقدير",
    "محاضره": "محاضره", "محاضرات": "محاضره", "محاضرتين": "محاضره",
    "موعد": "موعد", "مواعيد": "موعد", "وقت": "موعد", "اوقات": "موعد",
    "مقعد": "مقعد", "مقاعد": "مقعد",
    "طالب": "طالب", "طلبه": "طالب", "طلاب": "طالب",
    "نجاح": "نجاح", "نجح": "نجاح", "ناجح": "نجاح", "ناجحا": "نجاح", "اجتاز": "نجاح", "جتاز": "نجاح",
    "اعاده": "اعاده", "اعاد": "اعاده", "عيد": "اعاده", "اعيد": "اعاده", "معاده": "اعاده",
    "تحسين": "اعاده",
    "انسحاب": "انسحاب", "انسحب": "انسحاب", "منسحب": "انسحاب",
    "سحب": "سحب",
    "تخرج": "تخرج",
    "انتقال": "انتقال", "انتقل": "انتقال", "نقل": "انتقال",
    "تسجيل": "تسجيل", "سجل": "تسجيل", "مسجل": "تسجيل", "مسجلين": "تسجيل",
    "صعوبه": "صعوبه", "صعب": "صعوبه", "صعبه": "صعوبه", "صعبتان": "صعوبه",
    "تعارض": "تعارض", "تداخل": "تعارض",
    "ممتلئه": "ممتلئه", "ممتلئ": "ممتلئه", "اكتمل": "ممتلئه", "اكتملت": "ممتلئه",
    "سعه": "سعه",
    "انذار": "انذار", "منذر": "انذار",
    "اكاديمي": "اكاديمي", "اكاديميه": "اكاديمي",
    "معدل": "معدل", "تراكمي": "تراكمي", "تراكميه": "تراكمي",
    "حساب": "حساب", "حسب": "حساب", "احتساب": "حساب", "حتسب": "حساب", "محتسب": "حساب", "محتسبه": "حساب",
    "اطلاع": "اطلاع", "طلع": "اطلاع", "اطلع": "اطلاع", "شوف": "اطلاع", "شاف": "اطلاع", "ري": "اطلاع", "يرى": "اطلاع",
    "مرشد": "مرشد", "ارشاد": "مرشد", "اتحاد": "اتحاد",
    "موافقه": "موافقه", "موافق": "موافقه",
    "اسبوع": "اسبوع", "اسبوعا": "اسبوع", "اسبوعين": "اسبوع", "اسابيع": "اسبوع", "اسبوعيا": "اسبوع",
    "عبء": "عبء",
    "حد": "حد", "حدود": "حد",
    "اعلي": "اعلي", "اقصي": "اعلي",
    "ادني": "ادني",
    "مطروحه": "مطروحه", "مطروح": "مطروحه", "طرح": "مطروحه",
    "متوفر": "مطروحه", "متوفره": "مطروحه", "متاح": "مطروحه", "متاحه": "مطروحه",
    "مكتمله": "مكتمله", "مكتمل": "مكتمله", "اكمال": "مكتمله",
    "خصوصيه": "خصوصيه", "سريه": "خصوصيه", "حجب": "خصوصيه", "حذف": "حذف",
    "اضافه": "اضافه", "فتره": "فتره", "فترات": "فتره", "مبكر": "مبكر",
    "معتمد": "معتمد", "معتمده": "معتمد",
    "منجز": "منجز", "منجزه": "منجز", "انجاز": "منجز",
    "صيفي": "صيفي", "رئيسي": "رئيسي", "رئيسيين": "رئيسي",
    "جدول": "جدول", "جداول": "جدول",
    "مراجعه": "مراجعه", "اختياري": "اختياري", "اختياريه": "اختياري",
    "مساعد": "مساعد", "ذكي": "ذكي", "اقتراحات": "مساعد", "قترح": "مساعد",
    "راسب": "f", "رسوب": "f", "رسب": "f",
    "نقطه": "نقاط", "نقاط": "نقاط", "سلم": "سلم",
    "دليل": "دليل", "احكام": "احكام", "عميد": "عميد", "كليه": "كليه",
    "مشروع": "مشروع", "اجباريه": "اجباريه", "اجباري": "اجباريه", "خطه": "خطه",
    "شرط": "شرط", "شروط": "شرط", "شترط": "شرط",
    "ثاني": "اخر", "ثانيه": "اخر", "تاني": "اخر", "تانيه": "اخر", "اخر": "اخر", "اخري": "اخر",
    "فل": "ممتلئه",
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
    "incomplete": ("!مكتمله",),
    "complete": ("مكتمله",),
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
    "calculate": ("حساب",),
    "calculated": ("حساب",),
    "calculation": ("حساب",),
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
    "see": ("اطلاع",),
    "view": ("اطلاع",),
    "data": ("بيانات",),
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

_GENERIC_TERMS = frozenset({"طالب", "جامعه", "نظام", "دليل", "ماده", "فصل", "ساعه", "معتمد", "تسجيل", "اخر"})
_COMPOUND_PREFIXES = ("وال", "بال", "كال", "فال", "ولل", "فلل")
_TA_SUFFIXES = ("تهما", "تكم", "تكن", "تهم", "تهن", "تنا", "تها", "تي", "تك", "ته")
_PRONOUN_SUFFIXES = ("هما", "كما", "ها", "هم", "هن", "نا", "كم", "كن", "وا", "ون", "ين")
_VERB_PREFIXES_2 = ("ين", "تن", "بن", "بت", "بي", "يت", "تت")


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
    quote: str  # Verbatim whole line copied directly from article.text.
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


def _strip_article_prefix(token: str) -> str:
    for prefix in _COMPOUND_PREFIXES:
        if token.startswith(prefix) and len(token) - len(prefix) >= 3:
            return token[len(prefix):]
    if token.startswith("لل") and len(token) >= 5:
        return token[2:]
    if token.startswith("ال") and len(token) >= 4:
        return token[2:]
    return token


def _arabic_candidates(token: str) -> list[str]:
    """Generate ordered morphological base candidates for an Arabic word."""
    seen: dict[str, None] = {}

    def add(form: str):
        if len(form) >= 2 and form not in seen:
            seen[form] = None

    def strip_suffixes(word: str):
        add(word)
        # Feminine ta-marbuta + pronoun (e.g. خطتي -> خطه, صعوبتها -> صعوبه, سعتها -> سعه)
        for suf in _TA_SUFFIXES:
            if word.endswith(suf) and len(word) - len(suf) >= 2:
                add(word[:-len(suf)] + "ه")
                add(word[:-len(suf)])
        # Multi-letter pronoun/plural suffixes (e.g. أعيدها -> أعيد, محاضراتهما -> محاضرات)
        for suf in _PRONOUN_SUFFIXES:
            if word.endswith(suf) and len(word) - len(suf) >= 3:
                add(word[:-len(suf)])
        # Single-letter possessive/verb suffixes (e.g. معدلي -> معدل, بياناتي -> بيانات, نجحت -> نجح)
        if len(word) >= 4 and word[-1] in "يكهت":
            add(word[:-1])

    def strip_verb_prefixes(word: str):
        for pre in _VERB_PREFIXES_2:
            if word.startswith(pre) and len(word) - len(pre) >= 3:
                strip_suffixes(word[len(pre):])
        if len(word) >= 4 and word[0] in "يتناب":
            strip_suffixes(word[1:])

    bare = _strip_article_prefix(token)
    strip_suffixes(bare)
    if bare != token:
        strip_suffixes(token)

    # Single-letter proclitics (و، ب، ف، ك، ل) such as بمادة، كحد، لمادة، بساعات
    if len(bare) >= 3 and bare[0] in "وبفكل":
        inner = bare[1:]
        if inner.startswith("ال") and len(inner) >= 4:
            strip_suffixes(inner[2:])
        strip_suffixes(inner)

    # Imperfect, passive, and dialect verb prefixes (ينحسب، يحسب، تحسب، بشوف، أعيدها)
    for base in list(seen):
        strip_verb_prefixes(base)

    return list(seen)


def _stem(token: str, vocab: set[str] | None = None, alias: dict[str, str] | None = None) -> tuple[str, ...]:
    if token in _EN_TERMS:
        return _EN_TERMS[token]
    if not token or token.isascii():
        return (token,)
    candidates = _arabic_candidates(token)
    for cand in candidates:
        if cand in _CANONICAL:
            return (_CANONICAL[cand],)
    if vocab is not None:
        for cand in candidates:
            if cand in vocab:
                return (cand,)
    if alias is not None:
        for cand in candidates:
            if cand in alias:
                return (alias[cand],)
    return (_strip_article_prefix(token),)


def _extract_terms(
    text: str,
    *,
    include_grades: bool = False,
    vocab: set[str] | None = None,
    alias: dict[str, str] | None = None,
) -> list[str]:
    norm = normalize(text)
    has_grade_ctx = include_grades or bool(_GRADE_CONTEXT_RE.search(norm))
    has_arabic = any("\u0621" <= c <= "\u064a" for c in norm)
    terms: list[str] = []
    for clause in _CLAUSE_SPLIT_RE.split(norm):
        neg_remaining = 0
        neg_emitted = 0
        for tok in _TOKEN_RE.findall(clause):
            if tok in _NEGATORS:
                if tok == "غير":
                    terms.append("غير")
                neg_remaining = 4
                neg_emitted = 0
                continue
            if neg_remaining > 0 and (
                tok in _HARD_BREAKS
                or (neg_emitted > 0 and (tok in _SOFT_BREAKS or (tok.startswith("و") and len(tok) >= 4)))
            ):
                neg_remaining = 0
                neg_emitted = 0
            if tok in ("a", "i") and (has_grade_ctx or (has_arabic and tok == "i")):
                terms.append(f"!{tok}" if neg_remaining > 0 else tok)
                if neg_remaining > 0:
                    neg_remaining -= 1
                    neg_emitted += 1
                continue
            if tok in _STOP_WORDS:
                continue
            for stemmed in _stem(tok, vocab=vocab, alias=alias):
                if stemmed and stemmed not in _STOP_WORDS:
                    if neg_remaining > 0 and not stemmed.startswith("!"):
                        terms.append(f"!{stemmed}")
                        neg_remaining -= 1
                        neg_emitted += 1
                    else:
                        terms.append(stemmed)
    return terms


def _query_slots(
    text: str,
    *,
    vocab: set[str] | None = None,
    alias: dict[str, str] | None = None,
) -> list[tuple[str, str | None]]:
    """Extract unique (plain, negated) query slots so negation boosts matches without hiding plain guide words."""
    raw_terms = _extract_terms(text, vocab=vocab, alias=alias)
    slots: dict[str, str | None] = {}
    for term in raw_terms:
        if term.startswith("!"):
            plain = term[1:]
            slots[plain] = term
        elif term not in slots:
            slots[term] = None
    return list(slots.items())


def _to_int(digits: str) -> int:
    return int("".join(str(unicodedata.digit(c)) for c in digits))


class Guide:
    """Indexed registration guide backed by exact verbatim article text."""

    def __init__(self, articles: tuple[Article, ...]):
        self.articles = tuple(sorted(articles, key=lambda a: a.number))
        self._by_number = {a.number: a for a in self.articles}
        self._title_terms: dict[int, set[str]] = {}
        self._chapter_terms: dict[int, set[str]] = {}
        self._body_terms: dict[int, list[str]] = {}
        self._article_term_set: dict[int, set[str]] = {}
        self._norm_text: dict[int, str] = {}
        self._df: dict[str, int] = {}
        self._vocab: set[str] = set()
        self._alias: dict[str, str] = {}

        for art in self.articles:
            t_terms = set(_extract_terms(art.title, include_grades=True))
            c_terms = set(_extract_terms(art.chapter, include_grades=True))
            b_terms = _extract_terms(art.text, include_grades=True)
            all_terms = t_terms | set(b_terms)
            self._title_terms[art.number] = t_terms
            self._chapter_terms[art.number] = c_terms
            self._body_terms[art.number] = b_terms
            self._article_term_set[art.number] = all_terms
            self._norm_text[art.number] = normalize(f"{art.title} {art.text}")
            self._vocab.update(term.lstrip("!") for term in all_terms)
            for term in all_terms:
                self._df[term] = self._df.get(term, 0) + 1

        # Map unambiguous Arabic morphological stems (len >= 3) back to guide vocabulary terms
        # so inflected verbs/nouns (e.g. تحولت <-> تتحول) match without hardcoded pairs.
        stem_owners: dict[str, set[str]] = {}
        for term in self._vocab:
            if term.isascii():
                continue
            for cand in _arabic_candidates(term):
                if len(cand) >= 3 and cand not in self._vocab and cand not in _STOP_WORDS:
                    stem_owners.setdefault(cand, set()).add(term)
        for cand, owners in stem_owners.items():
            if len(owners) == 1:
                self._alias[cand] = next(iter(owners))

        self._n = max(len(self.articles), 1)
        self._idf = {
            term: math.log((self._n + 1) / (df + 1)) + 1.0
            for term, df in self._df.items()
        }

    def article(self, number: int) -> Article | None:
        return self._by_number.get(number)

    def verify_quote(self, article_number: int, quote: str) -> bool:
        """Return True only if quote equals a whole line of the article (after strip)."""
        if not isinstance(quote, str) or not quote.strip():
            return False
        art = self._by_number.get(article_number)
        if art is None:
            return False
        cleaned = quote.strip()
        return any(line.strip() == cleaned for line in art.text.splitlines() if line.strip())

    def _best_line(self, art: Article, slots: list[tuple[str, str | None]], norm_query: str) -> str:
        lines = [line for line in art.text.splitlines() if line.strip()]
        if not lines:
            return art.text
        if not slots:
            return lines[0]
        best_line = lines[0]
        best_score = -1.0
        for line in lines:
            line_terms = set(_extract_terms(line, include_grades=True, vocab=self._vocab, alias=self._alias))
            score = 0.0
            for plain, neg in slots:
                if neg and neg in line_terms:
                    score += 1.25 * self._idf.get(neg, 1.0)
                elif plain in line_terms:
                    score += self._idf.get(plain, 1.0)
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
        slots = _query_slots(query, vocab=self._vocab, alias=self._alias) if query else []
        return self._best_line(art, slots, normalize(query).strip() if query else "")

    def search(self, query: str, limit: int = 5) -> list[Match]:
        """Score articles by matching normalized terms and return top matches."""
        if not isinstance(query, str) or not query.strip() or limit <= 0:
            return []
        norm_query = normalize(query).strip()
        slots = _query_slots(query, vocab=self._vocab, alias=self._alias)
        if not slots:
            return []

        results: list[Match] = []
        for art in self.articles:
            t_set = self._title_terms[art.number]
            c_set = self._chapter_terms[art.number]
            b_list = self._body_terms[art.number]
            all_set = self._article_term_set[art.number]

            matched: list[tuple[str, bool]] = []
            unmatched_words: list[str] = []
            for plain, neg in slots:
                if neg and neg in all_set:
                    matched.append((neg, True))
                elif plain in all_set:
                    matched.append((plain, False))
                elif not _NUMERIC_RE.fullmatch(plain):
                    unmatched_words.append(plain)
            if not matched:
                continue

            specific_matched = [
                t for t, _ in matched
                if t.lstrip("!") not in _GENERIC_TERMS and self._df.get(t, 0) <= self._n * 0.5
            ]
            coverage = len(matched) / len(slots)

            # Reject accidental single-word collisions on off-topic or adversarial queries.
            if len(slots) >= 2 and not specific_matched and unmatched_words:
                continue
            if len(slots) >= 3 and coverage < 0.45:
                continue
            if len(specific_matched) == 1 and len(unmatched_words) >= 2:
                continue
            # Only "limit" matched, and the guide never uses the other word, as in "absence limit".
            if {t.lstrip("!") for t in specific_matched} <= {"حد", "اعلي", "ادني"} and any(w.isascii() and len(w) > 1 and w not in self._vocab for w in unmatched_words):
                continue

            score = 0.0
            for t, is_neg_match in matched:
                idf = self._idf.get(t, 1.0)
                boost = 2.0 if is_neg_match else 1.0
                if t in t_set:
                    score += 2.0 * idf * boost
                if t in c_set:
                    score += 0.6 * idf * boost
                tf = b_list.count(t)
                if tf:
                    score += (1.0 + math.log(tf)) * idf * boost
            if len(matched) > 1:
                score *= 1.0 + 0.6 * coverage
            if len(norm_query) >= 3 and norm_query in self._norm_text[art.number]:
                score += 2.0

            quote = self._best_line(art, slots, norm_query)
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
