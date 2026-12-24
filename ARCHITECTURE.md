# Architecture

Smart Registration Advisor is a local-first **Flask + SQLite** application built around one core principle: **deterministic Python code enforces every academic rule, GPA calculation, verbatim citation, and privacy boundary.** The LLM is strictly an optional, untrusted translator behind a single module.

## System Flow

```text
Admin (/admin/upload) ──► importer.py ──► store.py ──► SQLite (datasets)

Student (/plan) ──► pdf_reader.py / ocr_reader.py (strip headers locally)
                ──► plan_matcher.py ──► student confirms ──► SQLite (plans)

Confirmed Plan + Dataset ──► gpa.py + eligibility.py + rules.py + solver.py + what_if.py
                         ──► /courses, /schedule, /what-if (with verbatim guide.py quotes)

Typed Question / Wishes ──► ai_client.py (redact identity, JSON schema check, cache) ──► OpenAI
                        └── on outage or CannotClean ──► request_parser.py / guide.py (offline)
```

## Module Layout

| Layer | Modules | Responsibility |
|---|---|---|
| **Web & Auth** | `app.py`, `auth.py`, `admin_page.py`, `plans.py`, `advice.py`, `guide_page.py` | Flask app factory, CSRF, role guards (`@student_required`, `@admin_required`), server-side ownership checks (`student_row()`), RTL Jinja templates in `templates/`. |
| **Data & Storage** | `models.py`, `schema.sql`, `store.py`, `importer.py` | Frozen dataclasses, strict ChatGPT JSON schemas, SQLite tables (`users`, `datasets`, `plans`, `schedules`, `student_identity`, `ai_replies`), CSV validation with line-level errors. |
| **Local Plan Readers** | `pdf_reader.py`, `ocr_reader.py`, `symbol_reader.py`, `plan_matcher.py` | Extracts course rows locally via Poppler (`pdftotext`) and Tesseract (`tessdata/`), dropping student name/ID headers; matches codes/names to catalog and turns every ambiguity into a student question. |
| **Academic Engine** | `gpa.py`, `rules.py`, `eligibility.py`, `solver.py`, `what_if.py` | GPA rounded to 2 decimals for display with probation (`2.0`) and overload (`3.0`) limits checked before rounding, repeat rules (Art. 12, 15), nine-rule validator (`R1`–`R9`), allowed/blocked/conditional course lists, deterministic top-3 schedule solver, and delay simulation. |
| **Guide & AI** | `guide.py`, `request_parser.py`, `ai_client.py` | Parses all 20 guide articles with Arabic normalization, whole-line `verify_quote()`, offline Arabic/English request parser, and identity-redacted OpenAI connector. |

## Key Design Decisions (Why)

1. **Privacy by construction:** Student names and university numbers live in a separate `student_identity` table loaded only for redaction. Every student query filters by `g.user["id"]` on the server (other students and admins get `404`), private responses send `Cache-Control: no-store`, and all fonts, scripts, styles, and OCR models (`static/`, `tessdata/`) are self-hosted with zero external CDNs or cloud OCR.
2. **One AI choke point (`ai_client.py`):** Only `ai_client.py` may call OpenAI. Before sending anything, `clean()` strips the student's name (Arabic, Latin transliterations, stretched spellings), university number, emails, and phone numbers—raising `CannotClean` if uncertain. We never add plans, grades, GPA, or schedules to what we send; only the student's typed text goes, after removing their name, number, email, and phone. Every reply is validated against strict JSON schemas, cached in `ai_replies` (unlinked from students), and logged so outbound payloads can be audited.
3. **Code owns rules and citations (prompt-injection proof):** Neither ChatGPT nor user input can alter rules or invent quotes. `REQUEST_SCHEMA` has no rule-override fields, `solver.py` runs `rules.check()` on every candidate schedule, and both `ai_client.find_quote()` and `guide.verify_quote()` accept a quote only when it matches a **whole line** of the guide verbatim—preventing partial quotes (e.g., dropping `"لا"`) from reversing a rule.
4. **Confirm before use:** Parsed study plans are saved unconfirmed (`confirmed = 0`). Mismatched codes (`O`/`0`), unreadable grades, and printed-vs-calculated GPA/hour discrepancies become explicit questions on `/plan/<id>`, and nothing is used for eligibility or scheduling until confirmed.
5. **Offline fallback and minimal stack:** If `OPENAI_API_KEY` is unset, OpenAI fails, or a message triggers `CannotClean`, `request_parser.py` and `guide.py` handle requests locally with deterministic results. Using only Flask, Pillow, and SQLite keeps setup under 5 steps with no external services or build pipeline.
