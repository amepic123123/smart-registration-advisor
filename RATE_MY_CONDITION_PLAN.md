# Implementation Plan: Stand-Alone "Rate My Condition" Feature (Issue #77)

> [!IMPORTANT]
> **Git, Privacy & Design Rules (`AGENTS.md`)**
> - **GitHub Issue:** [#77](https://github.com/amepic123123/smart-registration-advisor/issues/77)
> - **Branching:** Fetch and branch directly from the latest `origin/main` as `task-77-rate-my-condition`. Never commit or push directly to `main`.
> - **100% Local & Deterministic:** `condition.py` and `condition_page.py` must be pure Python—zero calls to `ai_client.py` and zero external assets or requests.
> - **Strict Privacy:** `@student_required` on every `/condition` route, filtered strictly by `g.user["id"]`, with `Cache-Control: no-store`. Admins, advisors, and other students must receive `404` (or redirect to `/login` when logged out). Never render student names or university numbers on the page.
> - **Design System:** Extend `templates/base.html` and reuse `static/style.css` classes (`part`, `panel`, `pairs`, `tabs`, `button`) and color variables only (no inline hex colors). Use `data-rafeeq="happy"` when the student is on track / ahead, and `role="alert"` when the student is behind on earlier-year compulsory courses so Rafeeq reacts automatically.

---

## 1. Feature Architecture & Stand-Alone Scope

**Rate My Condition («وضعي الدراسي»)** is a dedicated, stand-alone student module (`condition.py` + `condition_page.py` + `templates/condition.html` + `data/advisory_plans.json`) that evaluates a student's confirmed study plan against their major's official 4-year advisory curriculum (`132` credit hours).

```mermaid
flowchart LR
    Plan["Confirmed Student Plan\n(PDF / OCR / Marked Tree)"] --> Engine["condition.evaluate_condition()\n• Year scale: 0–33 / 33–66 / 66–99 / 99–132\n• Major detection: CS / SE / CIS / Catalog fallback\n• Code alias + plan.equivalents resolution"]
    Advisory["data/advisory_plans.json\n(Official 4-Year CS, SE, CIS Curricula)\n+ Course.year fallback"] --> Engine
    Catalog["Active Catalog & Timetable"] --> Engine
    Engine --> UI["GET /condition (templates/condition.html)\n1. Academic Year & Condition Verdict Badge\n2. Prioritized Catch-Up Courses + 1-Tap Schedule Jump\n3. 4-Year Tabbed Breakdown (Taken / Studying / Remaining)"]
```

### Academic Year Scale (by `standing.completed_hours`)
Using half-open 33-hour intervals (`132 / 4 = 33` hours per academic year):

| Completed Hours (`h`) | Formula Bucket | Academic Year | Arabic Label |
| :--- | :--- | :--- | :--- |
| `0 <= h < 33` (`0–33`) | `1` | **1st Year** | `السنة الأولى` |
| `33 <= h < 66` (`33–66`) | `2` | **2nd Year** | `السنة الثانية` |
| `66 <= h < 99` (`66–99`) | `3` | **3rd Year** | `السنة الثالثة` |
| `h >= 99` (`99–132+`) | `4` | **4th Year** | `السنة الرابعة` |

```python
def classify_year(completed_hours: int) -> int:
    """Map completed credit hours (0-33, 33-66, 66-99, 99-132) to academic year 1..4."""
    return min(4, max(1, max(0, completed_hours) // 33 + 1))
```

---

## 2. Extracted 4-Year Curriculum Dataset (`data/advisory_plans.json`)

Create `data/advisory_plans.json` from the 3 official Hashemite University IT advisory study plan PDFs (`132` total credit hours per major). Each compulsory entry stores `{ "code": "...", "name": "...", "hours": 3 }` so the page displays accurate titles and credit hours even when the uploaded sample catalog omits upper-year courses from another IT department.

### 2.1 Code Equivalence Aliases (`aliases` map in `data/advisory_plans.json`)
Several courses appear under both legacy 9-digit and newer 10-digit department numbers across plans and catalogs. Normalize bidirectional equivalence groups (merged at runtime with `plan.equivalents` from `PDFPlan`):
- `1910011240` ↔ `191001240` (نظرية الحسابات)
- `1910011480` ↔ `111002490` (التدريب الميداني — علم الحاسوب)
- `151003260` ↔ `2010031260` (أساسيات / مبادئ هندسة البرمجيات)
- `2010031436` ↔ `151003436` (إدارة مشاريع برمجية)
- `110101152` ↔ `2010042101` (الرياضيات المتقطعة)
- `1910011421` ↔ `191001421` (الشبكات اللاسلكية)

### 2.2 Complete Year-by-Year Compulsory & Elective Map for All 3 Majors

#### Major `cs` — `علم الحاسوب` (`132` hours)
- **Year 1 (`target_hours: 32`, `elective_hours: 3` [اختياري جامعة]):**
  - `1910011100` مقدمة في البرمجة (`3`), `1910011101` مختبر مقدمة في البرمجة (`1`), `110101152` الرياضيات المتقطعة (`3`), `110108101` التفاضل والتكامل 1 (`3`), `121601101` اللغة العربية (`3`), `1910011110` البرمجة الكينونية 1 (`3`), `1910011111` مختبر البرمجة الكينونية 1 (`1`), `1910011123` التصميم المنطقي الرقمي (`3`), `110108103` مبادئ إحصاء (`3`), `121602101` اللغة الإنجليزية (`3`), `110101102` التفاضل والتكامل 2 (`3`). *(29h compulsory + 3h elective = 32h)*
- **Year 2 (`target_hours: 33`, `elective_hours: 3` [اختياري جامعة]):**
  - `1910011250` تراكيب البيانات (`3`), `1910011212` البرمجة الكينونية 2 (`3`), `1910011213` مختبر البرمجة الكينونية 2 (`1`), `151003260` أساسيات هندسة البرمجيات (`3`), `1910011240` نظرية الحسابات (`3`), `1714041118` التربية الوطنية (`3`), `1910011214` البرمجة المرئية (`3`), `1910011215` مختبر البرمجة المرئية (`1`), `151002240` مقدمة في نظم قواعد البيانات (`3`), `151002241` مختبر مقدمة في نظم قواعد البيانات (`1`), `110101241` جبر خطي 1 (`3`), `1714041117` العلوم العسكرية (`3`). *(30h compulsory + 3h elective = 33h)*
- **Year 3 (`target_hours: 36`, `elective_hours: 9` [6 تخصص اختياري + 3 اختياري جامعة]):**
  - `151002310` برمجة تطبيقات الإنترنت (`3`), `1910011460` ذكاء اصطناعي (`3`), `110408240` تصميم وتنظيم الحاسوب (`3`), `1910011351` الخوارزميات (`3`), `151002471` أمن نظم المعلومات (`3`), `110101408` الطرق العددية (`3`), `1910011431` نظم التشغيل (`3`), `1910011320` شبكات الحاسوب (`3`), `110408343` أساسيات معمارية الحاسوب (`3`). *(27h compulsory + 9h elective = 36h)*
- **Year 4 (`target_hours: 31`, `elective_hours: 12` [6 تخصص اختياري + 6 اختياري جامعة]):**
  - `1910011423` الحوسبة المتوازية والموزعة (`3`), `1701081136` فيزياء عامة 1 (`3`), `110102103` فيزياء عامة عملية 1 (`1`), `151002470` تحليل وتصميم النظم (`3`), `1910011490` مشروع تخرج 1 (`1`), `110102102` فيزياء عامة 2 (`3`), `1910011491` مشروع تخرج 2 (`2`), `1910011480` التدريب الميداني (`3`). *(19h compulsory + 12h elective = 31h)*

#### Major `se` — `هندسة البرمجيات` (`132` hours)
- **Year 1 (`target_hours: 32`, `elective_hours: 6` [اختياري جامعة]):**
  - `1910011100` مقدمة في البرمجة (`3`), `1910011101` مختبر مقدمة في البرمجة (`1`), `1910011110` البرمجة الكينونية 1 (`3`), `1910011111` مختبر البرمجة الكينونية 1 (`1`), `121601101` اللغة العربية (`3`), `121602101` اللغة الإنجليزية (`3`), `110101152` الرياضيات المتقطعة (`3`), `1910011123` التصميم المنطقي الرقمي (`3`), `110108103` مبادئ إحصاء (`3`), `110108101` التفاضل والتكامل 1 (`3`). *(26h compulsory + 6h elective = 32h)*
- **Year 2 (`target_hours: 34`, `elective_hours: 3` [اختياري جامعة]):**
  - `1714041117` العلوم العسكرية (`3`), `1714041118` التربية الوطنية (`3`), `110101241` جبر خطي 1 (`3`), `1910011250` تراكيب البيانات (`3`), `151002240` مقدمة في نظم قواعد البيانات (`3`), `151002241` مختبر مقدمة في نظم قواعد البيانات (`1`), `2010031273` برمجة كينونية متقدمة (`3`), `2010031260` أساسيات هندسة البرمجيات (`3`), `2010031274` برمجة مرئية لهندسة البرمجيات (`3`), `2010031272` تنظيم الحاسوب (`3`), `2010031221` التطوير الكينوني للبرمجيات (`3`). *(31h compulsory + 3h elective = 34h)*
- **Year 3 (`target_hours: 33`, `elective_hours: 9` [6 تخصص اختياري + 3 اختياري جامعة]):**
  - `1910011351` الخوارزميات (`3`), `2010031352` تحليل وتصميم أنظمة البرمجيات (`3`), `2010031353` أخلاقيات وأمن البرمجيات (`3`), `2010031375` برمجة وهندسة تطبيقات الإنترنت (`3`), `2010031320` توثيق البرمجيات (`3`), `2010031332` تصميم البرمجيات (`3`), `2010031323` هندسة المتطلبات (`3`), `1910011320` شبكات الحاسوب (`3`). *(24h compulsory + 9h elective = 33h; known SE major electives: `2010031356`, `2010031334`, `2010031355`, `2010031325`, `2010031354`)*
- **Year 4 (`target_hours: 33`, `elective_hours: 9` [6 تخصص اختياري + 3 اختياري جامعة]):**
  - `110101408` الطرق العددية (`3`), `2010031436` إدارة مشاريع برمجية (`3`), `2010031410` فحص البرمجيات (`3`), `2010031440` ضبط جودة البرمجيات (`3`), `1910011431` نظم التشغيل (`3`), `2010031496` مشروع تخرج 1 (`3`), `2010031499` مشروع تخرج 2 (`3`), `2010031498` التدريب الميداني (`3`). *(24h compulsory + 9h elective = 33h; known SE major electives: `2010031495`, `2010031437`, `2010031441`)*

#### Major `cis` — `أنظمة المعلومات الحاسوبية` (`132` hours)
- **Year 1 (`target_hours: 32`, `elective_hours: 6` [اختياري جامعة]):**
  - `1910011100` مقدمة في البرمجة (`3`), `1910011101` مختبر مقدمة في البرمجة (`1`), `1910011110` البرمجة الكينونية 1 (`3`), `1910011111` مختبر البرمجة الكينونية 1 (`1`), `121601101` اللغة العربية (`3`), `121602101` اللغة الإنجليزية (`3`), `110101152` الرياضيات المتقطعة (`3`), `1910011123` التصميم المنطقي الرقمي (`3`), `110108101` التفاضل والتكامل 1 (`3`), `110108103` مبادئ إحصاء (`3`). *(26h compulsory + 6h elective = 32h)*
- **Year 2 (`target_hours: 33`, `elective_hours: 6` [3 تخصص اختياري + 3 اختياري جامعة]):**
  - `1714041117` العلوم العسكرية (`3`), `1714041118` التربية الوطنية (`3`), `1802051101` مبادئ إدارة 1 (`3`), `1910011250` تراكيب البيانات (`3`), `151002240` مقدمة في نظم قواعد البيانات (`3`), `151002241` مختبر مقدمة في نظم قواعد البيانات (`1`), `1910011214` البرمجة المرئية (`3`), `1910011215` مختبر البرمجة المرئية (`1`), `1910011212` البرمجة الكينونية 2 (`3`), `1910011213` مختبر البرمجة الكينونية 2 (`1`), `151003260` أساسيات هندسة البرمجيات (`3`). *(27h compulsory + 6h elective = 33h)*
- **Year 3 (`target_hours: 34`, `elective_hours: 12` [6 تخصص اختياري + 6 اختياري جامعة]):**
  - `1802051105` مبادئ مالية (`3`), `1910011351` الخوارزميات (`3`), `151002374` إدارة نظم المعلومات (`3`), `151002471` أمن نظم المعلومات (`3`), `151002310` برمجة تطبيقات الإنترنت (`3`), `151002311` مختبر برمجة تطبيقات الإنترنت (`1`), `151002375` التجارة الإلكترونية (`3`), `1910011320` شبكات الحاسوب (`3`). *(22h compulsory + 12h elective = 34h)*
- **Year 4 (`target_hours: 33`, `elective_hours: 3` [تخصص اختياري / حرة]):**
  - `1802051106` مبادئ محاسبة 1 (`3`), `1802051103` مبادئ اقتصاد جزئي (`3`), `151002351` التنقيب عن البيانات (`3`), `151002372` نظم استرجاع المعلومات (`3`), `151002470` تحليل وتصميم النظم (`3`), `151002350` تكنولوجيا مستودعات البيانات (`3`), `151002342` نظم قواعد بيانات متقدمة (`3`), `1910011421` الشبكات اللاسلكية (`3`), `151002492` مشروع تطبيقي 1 (`1`), `151002493` مشروع تطبيقي 2 (`2`), `151002490` التدريب الميداني (`3`). *(30h compulsory + 3h elective = 33h)*

---

## 3. File-by-File Implementation Steps

### Step 1: Preserve Optional `Course.year` from Catalog CSVs (`models.py`, `importer.py`, `store.py`)
`hackathon-student-pack/catalog.csv` and `data/catalog_it_majors.csv` already include a `year` column (`1..4`), which `importer.py` previously ignored. Preserving it gives `condition.py` a universal fallback whenever an admin uploads a custom non-IT catalog:
1. **[models.py](models.py):**
   - Add `year: int | None = None` at the end of `Course` dataclass fields (default `None` so every existing `Course(...)` constructor call across tests remains 100% compatible).
2. **[importer.py](importer.py):**
   - In `parse_catalog()`, parse optional `year_raw = row.get("year", "")`: if non-empty, validate `1 <= year <= 6` via `_parse_int(year_raw)` (recording a clean Arabic `DataError` only if invalid) and pass `year=year` into `Course(...)`.
3. **[store.py](store.py):**
   - In `current_dataset()`, include `"year": None` in the backwards-compatible default dict before `_decode`:
     `[{"max_others": None, "plan_only": False, "year": None, **c} for c in json.loads(courses)]`.

---

### Step 2: Create the Stand-Alone Condition Engine (`condition.py`)
Create `condition.py` with clean, immutable dataclasses and pure functions (no Flask or DB imports so it can be unit-tested directly):

1. **Data Shapes:**
   - `AdvisoryCourseStatus`: `code: str`, `name: str`, `hours: int`, `year: int`, `state: str` (`"taken" | "in_progress" | "untaken"`), `grade: str | None`, `unlocks_count: int`, `offered_now: bool`, `can_take_now: bool`.
   - `YearSummary`: `year: int`, `label: str`, `target_hours: int`, `elective_hours: int`, `taken: tuple[AdvisoryCourseStatus, ...]`, `in_progress: tuple[AdvisoryCourseStatus, ...]`, `untaken: tuple[AdvisoryCourseStatus, ...]`, `compulsory_hours_done: int`, `compulsory_hours_total: int`.
   - `ConditionReport`:
     - `major_key: str` (`"cs" | "se" | "cis" | "catalog"`)
     - `major_name: str`
     - `auto_detected: bool`
     - `available_majors: tuple[tuple[str, str], ...]`
     - `completed_hours: int`
     - `in_progress_hours: int`
     - `graduation_hours: int` (`132`)
     - `student_year: int` (`1..4` via `0–33`, `33–66`, `66–99`, `99–132`)
     - `student_year_label: str`
     - `verdict: str` (`"ahead" | "on_track" | "slightly_late" | "late"`)
     - `verdict_title: str`
     - `verdict_detail: str`
     - `overdue_courses: tuple[AdvisoryCourseStatus, ...]` *(untaken compulsory courses from `year < student_year`)*
     - `current_year_remaining: tuple[AdvisoryCourseStatus, ...]` *(untaken compulsory courses from `year == student_year`)*
     - `priority_courses: tuple[AdvisoryCourseStatus, ...]` *(top recommended courses to take first, ordered deterministically)*
     - `years: tuple[YearSummary, ...]` *(all 4 years)*

2. **Major Auto-Detection & Override (`detect_major(plan_codes, catalog, requested_major=None)`):**
   - If `requested_major in ("cs", "se", "cis")` (or `"catalog"` when custom catalog has `year` rows), use it (`auto_detected=False`).
   - Otherwise, score overlap between the student's confirmed `plan.rows` codes (expanded with aliases + `plan.equivalents`) and each major's distinctive compulsory/elective codes:
     - Distinctive `2010031xxx` (`2010031260`, `2010031273`, `2010031221`, etc.) → `se`.
     - Distinctive `1802051xxx` or `1510023xx` (`151002311`, `151002374`, `151002375`, `151002492`) → `cis`.
     - Distinctive `110101102`, `1910011240`, `110408240`, `110408343`, `1701081136`, `1910011480` → `cs`.
   - If no IT major codes match at all (e.g., an admin uploaded a completely different faculty's `catalog.csv` with `year` values `1..4`), build a dynamic 4-year plan from `{c for c in catalog.values() if not c.plan_only and c.year in (1, 2, 3, 4)}` (`major_key="catalog"`). If all three IT majors tie (e.g., a 1st-semester student who only took shared Year-1 courses), default to `"cs"` and show the major selector on the page so they can switch between `علم الحاسوب`, `هندسة البرمجيات`, and `أنظمة المعلومات الحاسوبية`.

3. **Alias & Equivalence Resolution:**
   - Build equivalence clusters combining `advisory_plans.json["aliases"]` and `plan.equivalents`.
   - An advisory course `code` counts as:
     - `"taken"` if **any** equivalent code `c` satisfies `passed(standing.grades.get(c))`
     - `"in_progress"` if not taken and **any** equivalent code `c` is in `standing.in_progress`
     - `"untaken"` otherwise.
   - Special exemption rule from the university catalog: if `121601101` (اللغة العربية) is passed/taken, do not flag remedial `121601099`; same for `121602101` / `121602099` (remedial placement courses are already excluded from the compulsory 132h lists).

4. **Downstream Unlock Count & Priority Ranking:**
   - Using the merged prerequisite graph (`catalog` + `_it_majors()`), compute `unlocks_count(code)` = number of transitive downstream courses in the student's major that depend on `code` (via `what_if.delays` or BFS over reverse `prerequisites`).
   - Check `offered_now` (`code` has sections in `timetable`) and `can_take_now` (`decisions[code].allowed` from `eligibility.decide()`).
   - **Condition Verdict Thresholds (based on `overdue_courses` = untaken compulsory courses with `course.year < student_year`):**
     - **Year 1 Special Case (`student_year == 1`):** There are no earlier years (`year < 1`), so evaluate Year-1 progress directly:
       - If `completed_hours + in_progress_hours >= 27` or all Year-1 foundational chains (`1910011100`, `1910011110`, `110101152`) are taken/in-progress → `"on_track"` (`وضعك ممتاز — بدايتك ماشية مع الخطة الإرشادية`).
       - Otherwise → `"on_track"` with clear guidance on which Year-1 prerequisite openers (`مقدمة في البرمجة`, `البرمجة الكينونية 1`, `الرياضيات المتقطعة`) to finish before entering Year 2 (`33` hours).
     - **Years 2–4 (`student_year >= 2`):**
       - `len(overdue_courses) == 0` (and current-year progress ≥ 50% or taking next-year courses) → `"ahead"` / `"on_track"` (`وضعك ممتاز — ماشي مع الخطة الإرشادية`, rendered with `data-rafeeq="happy"`).
       - `1 <= len(overdue_courses) <= 2` and `overdue_hours <= 6` and none blocks `>= 3` downstream courses → `"slightly_late"` (`متأخر قليلًا عن الخطة الإرشادية — سجّل المواد المتبقية من السنوات السابقة قريبًا`).
       - `len(overdue_courses) >= 3` or `overdue_hours > 6` or any overdue course is 2+ years behind (`student_year - course.year >= 2`) or blocks `>= 3` downstream major courses → `"late"` (`متأخر عن الخطة الإرشادية — أعطِ الأولوية لهذه المواد أولًا`, rendered with `role="alert"`).
   - **Priority "Take First" Ordering (`priority_courses`):**
     Sort untaken compulsory courses from `year <= student_year` (putting `overdue_courses` first, then `current_year_remaining` bottleneck openers) by:
     `(-is_overdue, course.year, -can_take_now, -unlocks_count, -offered_now, course.code)`.

---

### Step 3: Create the Stand-Alone Blueprint & Template (`condition_page.py`, `templates/condition.html`, `app.py`, `templates/base.html`)

1. **[condition_page.py](condition_page.py):**
   - Blueprint `condition_bp = Blueprint("condition", __name__)` with `@condition_bp.after_request` setting `Cache-Control: no-store`.
   - `@condition_bp.get("/condition")` decorated with `@student_required`:
     - Load current dataset & confirmed plan for `g.user["id"]` (if missing or unconfirmed, return `render_template("not_ready.html")`).
     - Build `Standing` and eligibility `decisions` using the exact same merged catalog (`_with_it_majors`) as `advice._student()`.
     - Read optional `major = request.args.get("major")` (rejecting unknown values cleanly by falling back to auto-detection or `400` if malformed).
     - Call `report = evaluate_condition(plan, status, catalog, timetable, decisions, requested_major=major)` and render `condition.html`.

2. **[templates/condition.html](templates/condition.html):**
   - **Section 1 — Summary & Rating Card (`<section class="part">`):**
     - Heading `وضعي الدراسي` + Major switcher `<form method="get" action="{{ url_for('condition.view') }}">` (`علم الحاسوب`, `هندسة البرمجيات`, `أنظمة المعلومات الحاسوبية`) so students can switch/verify their advisory plan in one tap.
     - Key numbers summary:
       - **السنة الدراسية الحالية:** `{{ report.student_year_label }}` (وفق مقياس الساعات المنجزة: `0–33` أولى، `33–66` ثانية، `66–99` ثالثة، `99–132` رابعة)
       - **الساعات المنجزة:** `{{ report.completed_hours }}` من `{{ report.graduation_hours }}` ساعة{% if report.in_progress_hours %} (+ `{{ report.in_progress_hours }}` ساعة مسجّلة هذا الفصل){% endif %}.
     - Verdict callout:
       - `data-rafeeq="happy"` when `report.verdict in ("ahead", "on_track")`
       - `role="alert"` when `report.verdict == "late"`
       - Plain informative paragraph when `report.verdict == "slightly_late"`.
   - **Section 2 — Priority Courses to Take First (`أولوياتك للفصل القادم`):**
     - Shown whenever `report.overdue_courses` or high-impact `report.priority_courses` exist.
     - Plain `<table class="pairs">` listing each priority course (`الاسم، الرقم، الساعات`), why it is prioritized (`متأخرة من السنة X` + `تفتح Y مواد لاحقة` + `متاحة للتسجيل هذا الفصل` / `تحتاج متطلبًا سابقًا أولًا`).
     - **One-Tap Schedule Builder Form:** If at least one priority course has `can_take_now == True`, render a `<form method="post" action="{{ url_for('advice.results') }}">` with `csrf_token` and hidden `type="include_course"`, `value="{{ c.code }}"`, `kind="preference"` inputs for up to the top 4 currently-eligible priority courses (`<button class="button">ابنِ جدولي بأولوية هذه المواد</button>`).
   - **Section 3 — 4-Year Tabbed Breakdown (`<div class="tabs">`):**
     - Four `<section class="part" data-tab="السنة {{ y.year }} ({{ y.taken | length }}/{{ y.taken | length + y.in_progress | length + y.untaken | length }})">` panes—automatically turned into accessible keyboard tabs by `static/page.js`!
     - Default- highlight/mark the student's current year (`سنتك الحالية`) and summarize compulsory hours finished vs. compulsory total + advisory elective hours for that year.
     - Clean `<table class="pairs">` inside each year showing every compulsory course and its status:
       - `أنهيتها` (with grade if graded, or `ناجح` for GPA-free `"P"` tree plans)
       - `تدرسها هذا الفصل`
       - `متبقية — متأخرة عن سنتك` (if `y.year < report.student_year`) or `متبقية` (with whether it is open this semester).

3. **Wire Blueprint & Student Nav (`app.py`, `templates/base.html`):**
   - Register `condition_bp` in `create_app()` in [app.py](app.py).
   - Add `("condition.view", "وضعي الدراسي")` to the student navigation links in [templates/base.html](templates/base.html) right after `("plans.upload", "خطتي")` or `("advice.courses", "المتاح لي")`.

---

## 4. Verification & Test Plan (`tests/test_condition.py`)

Create `tests/test_condition.py` covering both unit logic and HTTP/privacy integration (using made-up students only per `AGENTS.md` Rule 9):
1. **Year Classification Boundaries:**
   - Test `classify_year` at exact boundaries: `0 -> 1`, `32 -> 1`, `33 -> 2`, `65 -> 2`, `66 -> 3`, `98 -> 3`, `99 -> 4`, `132 -> 4`.
2. **Major Auto-Detection & Manual Override:**
   - Plan with `2010031260` / `2010031273` auto-detects `se` (`هندسة البرمجيات`).
   - Plan with `1802051101` / `151002374` auto-detects `cis` (`أنظمة المعلومات الحاسوبية`).
   - Plan with `1910011240` / `110408240` auto-detects `cs` (`علم الحاسوب`).
   - `?major=se` overrides a Year-1 student's view cleanly; custom non-IT catalog with `year` column falls back to `catalog`.
3. **On-Track vs. Late Verdict & Bottleneck Priority Ordering:**
   - Year-2 student (`45` hours) who completed all Year-1 courses → `verdict == "on_track"`, `overdue_courses == ()`, page renders `data-rafeeq="happy"`.
   - Year-3 student (`72` hours) missing Year-1 `1910011123` (التصميم المنطقي) and Year-2 `1910011250` (تراكيب البيانات) + `151002240` (قواعد البيانات) → `verdict == "late"`, `role="alert"` rendered, and `1910011250` / `1910011123` ranked ahead of leaf courses like `1714041117` (علوم عسكرية) because they come from earlier years and unlock more downstream courses.
4. **Code Aliases, `plan.equivalents`, and GPA-Free `"P"` Plans:**
   - Passing `191001240` marks `1910011240` (نظرية الحسابات) as taken; passing `111002490` marks `1910011480` as taken.
   - GPA-free plan (`grade="P"`, `printed_gpa=None`) works with zero errors and counts hours accurately.
5. **One-Tap Schedule Integration:**
   - Posting the priority courses form from `/condition` to `/schedule/results` returns `200` with valid schedules prioritizing those overdue courses.
6. **Strict Privacy & Access Control (`AGENTS.md` Rules 1, 2, 9):**
   - Unauthenticated `GET /condition` redirects to `/login`.
   - Student without a confirmed plan sees `not_ready.html`.
   - Logged-in **admin** and logged-in **advisor** both receive `404` on `GET /condition`.
   - Two students (`s1`, `s2`) with different confirmed plans never see each other's courses or hours, `Cache-Control: no-store` is set, and neither `full_name` nor `university_number` ever appears in the HTML response.
7. **Full Suite & PR Delivery:**
   - Run `python3 -m unittest discover` (all existing + new tests must pass).
   - Push `task-77-rate-my-condition` and open a PR referencing `Closes #77` with the `needs review` label.
