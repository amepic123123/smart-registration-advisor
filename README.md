# Smart Registration Advisor

An Arabic-first web app that reads a student's study plan (PDF or image), answers registration guide questions with verbatim citations, understands schedule requests in Arabic or English, and suggests up to 3 term schedules that break none of the 9 university registration rules.

> The advisor only suggests and explains. Students still register through the university system.

## Run in 5 Steps

**Prerequisites:** Python 3.11+. For PDF and image plan uploads, install `pdftotext` (Poppler) and `tesseract` (Arabic and English `tessdata/` models are already bundled in this repo).

1. **Clone the repository**
   ```bash
   git clone https://github.com/amepic123123/smart-registration-advisor.git
   cd smart-registration-advisor
   ```

2. **Create a virtual environment and install dependencies**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate          # Windows PowerShell: .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

3. **(Optional) Add an OpenAI API key for ChatGPT-assisted parsing and guide Q&A**
   ```bash
   echo "OPENAI_API_KEY=your-key-here" > .env
   ```
   `.env` is gitignored and loaded automatically when you run `app.py`. Without a key, the app still works using the built-in offline request parser and local guide search.

4. **Create an admin account (and optionally a union advisor) and start the server**
   ```bash
   flask --app app:create_app create-admin admin
   flask --app app:create_app create-advisor advisor   # optional (or add advisors at /admin/advisors)
   python3 app.py
   ```
   *(If upgrading from a pre-advisor database, `create_app()` upgrades `users` automatically; if needed, delete `instance/advisor.sqlite3` to start fresh.)*

5. **Open the app at [http://127.0.0.1:5000](http://127.0.0.1:5000)**
   - Log in as `admin`, open `/admin/upload` to upload both the course catalog and timetable together in one box (sample files are in `hackathon-student-pack/`), open `/admin/courses` to view the loaded subjects, and open `/admin/advisors` to create union advisor accounts.
   - Union advisors log in at `/login` and review only schedules students explicitly shared at `/advisor`.
   - Sign up as a student at `/signup`, then use:
     - `/plan` — upload and confirm your study plan (PDF or image)
     - `/courses` — see which courses are allowed or blocked this term, with guide quotes
     - `/schedule` — write your wishes in Arabic or English and compare up to 3 valid schedules
     - `/guide` — ask questions about the registration guide
     - `/what-if` — simulate failing or postponing a course

## Run the Tests

```bash
python3 -m unittest discover
```

Tests use temporary SQLite databases and made-up students only, and never read `.env` or call external APIs.

## More Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — one-page overview of how the system is structured and why.
- [AGENTS.md](AGENTS.md) — privacy, design, and Git workflow rules.
