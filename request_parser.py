"""Offline, clause-by-clause schedule request parsing."""
import re

from models import DAYS, Request, Wish, spell_days

_NORMAL = str.maketrans("أإآةى٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹’", "اااهي01234567890123456789'",
                        "ـًٌٍَُِّْٰ")
_DAYS = dict(zip("احد اثنين ثلاثاء اربعاء خميس جمعه سبت".split(), DAYS))
_DAYS.update({"تنين": "monday", "اثنان": "monday", "ثلاثا": "tuesday",
              "تلاتا": "tuesday", "اربعا": "wednesday"})
_DAY = re.compile(r"\b(?:(?:ال)?(" + "|".join(_DAYS) + r")|(" + "|".join(DAYS) + r")s?)\b")
_SOFT = re.compile(r"\b(?:اذا (?:بتقدر|تقدر|امكن|ممكن)|لو (?:سمحت|ممكن|بتقدر)|يا ?ريت|يفضل|افضل|"
                   r"if (?:you can|possible)|preferably|i(?:'d)? prefer)\b")
_NEG = re.compile(r"\b(?:nothing|none|nobody|no|not|never|don'?t|can'?t|cannot|won'?t|hate|dislike|"
                  r"without|avoid|exclude|skip|remove|drop|بلا|بدون|مش|مو|بديش|بكره|"
                  r"ما ?(?:بديش?|عندي|في|بقدر|بحب|رح|[اب]?داوم)|ولا|لا|استبعد|تجنب|ممنوع)\b")
_ACCEPT = re.compile(r"\b(?:(?:مش|مو|ما ?عندي|ما ?في) مشكله|عادي|ما ?بمانع|"
                     r"no problem|don'?t mind|do not mind|(?:fine|okay|ok) with)\b")
_POS = re.compile(r"\b(?:want|need|prefer|start|finish|end|schedule|begin|can only come|"
                  r"بدي|اريد|بحب|ابدا|اخلص|انهي|احضر|خلي|سجلني)\b")
_NUMBERS = {}
for _n, _forms in enumerate((
    "one|واحد|واحده|الوحده", "two|اثنين|اتنين|تنتين|ثنتين", "three|ثلاثه|تلاته",
    "four|اربعه", "five|خمسه", "six|سته", "seven|سبعه", "eight|ثمانيه|ثماني|تمانيه|تماني",
    "nine|تسعه", "ten|عشره", "eleven|احد عشر|احدي عشره|حدعش|حداش",
    "twelve|اثنا عشر|اثني عشر|اثنتا عشره|اثنتي عشره|اتناشر|طنعش|ثنعش|تنعش|اثنعش|اتنعش",
    "thirteen|ثلاثه عشر|ثلاث عشره|ثلطعش|تلطعش", "fourteen|اربعه عشر|اربع عشره|اربعطعش",
    "fifteen|خمسه عشر|خمس عشره|خمسطعش|خمستعش|خمستاشر", "sixteen|سته عشر|ست عشره|ستعش|سطعش",
    "seventeen|سبعه عشر|سبع عشره|سبعطعش", "eighteen|ثمانيه عشر|ثماني عشره|ثمنطعش|تمنطعش",
    "nineteen|تسعه عشر|تسع عشره|تسعطعش", "twenty|عشرون|عشرين",
    "twenty one|twenty-one|واحد وعشرون|واحد وعشرين|احد وعشرون|احدي وعشرون|واحده وعشرين",
), 1):
    for _form in _forms.split("|"):
        _NUMBERS[_form] = _n
        if 3 <= _n <= 10 and not _form.isascii():
            _NUMBERS["ال" + _form] = _n
        if _form.endswith("عش"):
            _NUMBERS[_form + "ر"] = _n
_NUMBER = re.compile(r"\b(?:" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + r")\b")
_HOURS = re.compile(r"(?<![\w.:])([0-9]+)\s*(?:ساعات|ساعه|(?:credit )?hours?|credits?|hrs?)\b")
_TIME = re.compile(r"(?<![\w:])([0-9]{1,2})(?::([0-9]{2}))?\s*"
                   r"(?:o'?clock\s*)?(am|pm|صباحا?|مساءا?|مسا|ظهرا?|ص|م)?(?![\w:])")
_CODE = re.compile(r"\b(?:[a-z]{1,12}-?[0-9]+[a-z]?|[0-9]{4,12})\b")
# After an attached waw there is no word boundary before the next word.
_START = "|".join(p.pattern.removeprefix(r"\b") for p in (_SOFT, _NEG, _ACCEPT, _NUMBER))
_BOUNDARY = re.compile(
    r"[,،;؛!?؟\n]|\.(?!\d)|\b(?:and|but|لكن|بس)\b|"
    r"\bو(?= *(?:[0-9]|" + _START + r"|(?:ال)?(?:" + "|".join(_DAYS) +
    r")\b|(?:بدي|اريد|خلي|سجلني|سجل|اسجل|ضيف|اضف|اعطيني)\b|(?:قبل|بعد) [0-9:]+ " +
    _NEG.pattern + r"))"
)


# "16 ساعة بدون خميس" is two wishes, although nothing separates them.
_HOURS_THEN_NOT = re.compile(_HOURS.pattern + r"(?= (?:بدون|بلا|without)\b| " + _NEG.pattern + r"[^,،\n]*" + _DAY.pattern + ")")
_GROUP = re.compile(r"\((?:ال\w+ ?)+\)")  # written by spell_days


def _clock(match):
    hour, minute, period = match.groups()
    h, m = int(hour), int(minute or 0)
    if m >= 60 or h > 23:
        return None
    if period:
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (0 if period in ("am", "ص", "صباح", "صباحا") else 12)
    elif 1 <= h <= 7 and not (minute and hour.startswith("0")):
        h += 12
    elif minute is None and not 1 <= h <= 12:
        return None
    return f"{h:02}:{m:02}"


def _wishes(clause):
    group = _GROUP.search(clause)
    if group and _DAY.search(_GROUP.sub("", clause)):  # "بدون خميس دوام ح ث خ": the letters only say which courses
        group, clause = None, _GROUP.sub("", clause)
    negatives = _NEG.findall(clause)
    if len(negatives) > 1:
        return []
    negative = bool(negatives)
    days = [Wish("day_off", _DAYS[a] if a else b) for a, b in _DAY.findall(clause)]
    times = list(_TIME.finditer(clause))
    codes = _CODE.findall(clause)
    if sum(map(bool, (days, times, codes))) != 1:
        return []
    if days:
        free = re.search(r"\b(?:free|off|فاضي(?:ه|ات)?|فارغ(?:ه|ات)?|عطله|اجازه|اوف|راحه|فضي)\b", clause)
        online = re.search(r"\b(?:عن بعد|اونلاين|online|remote|from home)\b", clause)
        campus = re.search(r"\b(?:ال)?(?:[ابني]?داوم|دوام|مداوم|(?:عال|لل|بال|ل|ب)?جامعه|campus|university|uni)\b", clause)
        if group and not (negative or free or online):  # only these days, so the other days of the week are off
            named = {d.value for d in days}
            return [Wish("off_campus" if campus else "day_off", d) for d in DAYS[:5] if d not in named]
        if not free and (online and not negative or campus and negative and not online):
            return [Wish("off_campus", d.value) for d in days]
        return days if bool(free) != negative and not online else []
    if codes:
        if any(c.isdigit() for c in codes) and not re.search(
                r"\b(?:course|include|exclude|add|drop|ماده|مساق|سجل|اسجل|استبعد)\b", clause):
            return []
        kind = "exclude_course" if negative else "include_course"
        return [Wish(kind, code.upper()) for code in codes]
    before = re.search(r"\b(?:before|earlier than|قبل)\b", clause)
    after = re.search(r"\b(?:after|later than|بعد)\b", clause)
    if before and after or len(times) != 1:
        return []
    value = _clock(times[0])
    if not value or re.search(r"\b(?:around|about|تقريبا|الا|ونص|وربع|نص|ربع)\b", clause):
        return []
    if before or after:
        if not negative and not _POS.search(clause):
            return []
        kind = "not_before" if bool(before) == negative else "not_after"
    elif re.search(r"\b(?:finish|end|done) by\b|\bحتي\b", clause):
        kind = "not_after"
    elif negative and value.endswith(":00"):
        kind = "no_start_at"
    else:
        return []
    return [Wish(kind, value)]


def parse_plain(text: str) -> Request:
    text = text.lower().translate(_NORMAL).strip()
    text = re.sub(r"([ap])\.m\.", r"\1m", text)
    text = spell_days(re.sub(r"[^\S\n]+", " ", text))
    text = _NUMBER.sub(lambda m: str(_NUMBERS[m[0]]), text)
    text = re.sub(r"\b(?:in the morning|في الصباح)\b", "am", text)
    text = re.sub(r"\b(?:in the (?:afternoon|evening)|في المساء|بعد الظهر)\b", "pm", text)
    text = re.sub(r"\b(?:عال|ال)(?=[0-9])", "", text)
    text = re.sub(r"\b((?:no|not) (?:classes )?before [0-9:]+(?: ?[ap]m)?) (?:or|and) after\b",
                  r"\1 and not after", text)
    text = _HOURS_THEN_NOT.sub(lambda m: m[0] + "\n", text)
    # A comma immediately after a leading softener still belongs to this clause.
    text = re.sub(r"(^|" + _BOUNDARY.pattern + r")\s*(" + _SOFT.pattern + r")[,،]", r"\1 \2 ", text)
    clauses = []
    for part in _BOUNDARY.split(text):
        part = part.strip()
        if not part:
            continue
        if clauses and (_SOFT.fullmatch(part) or
                        (_DAY.fullmatch(clauses[-1].split()[-1]) and _DAY.match(part)) or
                        (_CODE.fullmatch(part) and _CODE.search(clauses[-1]))):
            clauses[-1] += " " + part
        else:
            clauses.append(part)
    hours, conditions, preferences, unclear = [], [], [], []
    for raw in clauses:
        if _ACCEPT.search(raw):
            unclear.append(raw)
            continue
        clause, soft = _SOFT.subn("", raw)
        clause = _NUMBER.sub(lambda m: str(_NUMBERS[m[0]]), clause)
        loads = _HOURS.findall(clause)
        if loads:
            if (soft or len(loads) != 1 or len(loads[0]) > 3 or not int(loads[0])
                    or _NEG.search(clause) or re.search(r"\b(?:or|او|at least|at most)\b|[0-9]\s*(?:[-–]|ل|الي|to)\s*[0-9]", clause)):
                unclear.append(raw)
                continue
            hours.append((int(loads[0]), raw))
            clause = _HOURS.sub("", clause)
            if not (_DAY.search(clause) or _CODE.search(clause) or _TIME.search(clause)):
                continue
        wishes = _wishes(clause)
        if wishes:
            (preferences if soft else conditions).extend(wishes)
        else:
            unclear.append(raw)
    if len({n for n, _ in hours}) > 1:
        unclear.extend(raw for _, raw in hours)
        hours.clear()
    if not (hours or conditions or preferences or unclear):
        unclear.append(text.strip())
    return Request(hours[0][0] if hours else None, tuple(conditions), tuple(preferences), tuple(unclear))
