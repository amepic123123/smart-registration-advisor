"""Project plan as GitHub issues.
  python3 tools/plan.py check                     validate the plan, no network
  python3 tools/plan.py sync                      create/update issues and the plan issue
  python3 tools/plan.py set 5 "in progress"       not started | in progress | done
"""
import json, subprocess, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

PLAN_TITLE = "PLAN: dependency tree and status"
STATUS = {"not started": "⚪", "in progress": "🟡", "done": "🟢"}
LEVEL = {1: "1 very easy", 2: "2 easy", 3: "3 medium", 4: "4 hard", 5: "5 very hard"}
# number: (title, difficulty, needs, how to build it, done when)
TASKS = {
 1: ("Data shapes", 2, [], "`models.py`: dataclasses for course, section, plan row, request, schedule and broken rule, plus the JSON formats sent to and received from ChatGPT.", "Shapes and made-up samples are tested and pushed"),
 2: ("App skeleton", 2, [], "`app.py`: Flask, SQLite, Arabic right-to-left base layout that works on phones. No CDNs.", "One command starts the app and shows an Arabic home page"),
 3: ("Guide search", 3, [], "`guide.py`: split the guide by article, treat Arabic spelling variants as the same (أ/ا, ة/ه), score articles by matching words. NEEDS THE DATA FILES.", "الإنذار and الانذار find the same article; quotes are copied from the file; no match says so"),
 4: ("Login and privacy", 3, [2], "Student and admin accounts. Every query filters by the logged-in student on the server.", "Tests prove another student and an admin are both refused"),
 5: ("Catalog and timetable reader", 3, [1], "`importer.py`: check column names first, then every row with line numbers. Keep sections with no time. Empty seats means unknown, 0 means full. NEEDS THE DATA FILES.", "Good files load; wrong or swapped files are rejected with a clear message"),
 6: ("GPA and completed hours", 3, [1], "`gpa.py`: grade scale and repeat rule (article 12) come from the guide. In-progress courses count in neither. NEEDS THE DATA FILES.", "Repeats, F, W, I and in-progress are each tested"),
 7: ("Nine-rule checker", 4, [1], "`rules.py`: one function per rule R1 to R9. `check()` returns every broken rule with its guide article.", "One test per rule; re-checked against the real guide when it arrives"),
 8: ("PDF plan reader", 4, [1], "`pdf_reader.py`: use `pdftotext -bbox-layout` word positions to rebuild rows and columns. Keep only course rows and printed totals. NEEDS THE DATA FILES.", "s1001-plan.pdf rows are correct; name and number are dropped"),
 9: ("Arabic image reader", 5, [1], "`ocr_reader.py`: cut off the name and number first, run local Arabic and English OCR, turn ٠-٩ into 0-9. If no table is found the student selects it. NEEDS THE DATA FILES.", "Image plans are read locally; unclear cells are marked, never guessed"),
 10: ("ChatGPT JSON connector", 3, [1], "`ai_client.py`: the only file that calls ChatGPT. Remove identity from text, send approved fields only, check the reply against our JSON format, save replies, log the exact JSON sent. Key comes from `.env`.", "Tests prove no name or number is sent and a bad reply is rejected"),
 11: ("Match plan to catalog", 4, [5, 6], "`matcher.py`: compare course number and name separately. Both match means accept, anything else becomes a question. Compare calculated and printed totals.", "O/0 mix-ups, unreadable grades and wrong totals all become questions"),
 12: ("Allowed courses", 3, [5, 6, 7], "`eligibility.py`: yes, no, or only if you pass X. Skip finished plan requirements such as electives; flag the same name under a different code.", "Every course has a reason and a guide article"),
 13: ("Understand requests", 4, [10], "`request_parser.py`: message to JSON with hours, conditions, preferences and unclear parts. A plain-code version takes over if ChatGPT fails.", "Sara's example gives 2 conditions and 1 preference in both versions; 'ignore the rules' changes nothing"),
 14: ("Page: admin upload", 2, [4, 5], "Upload catalog and timetable, show clear errors, replace old data only if the new file is valid. Shows nothing about students.", "New files work with no code change (journey 1)"),
 15: ("Page: ask the guide", 3, [3, 4, 10], "Send the question and closest articles, get back article number and quote. Show it only if the quote is word for word in the guide.", "Works in Arabic and English; the bus stop question gets 'not in the guide'"),
 16: ("Schedule builder", 4, [7, 12], "`solver.py`: try section combinations in a fixed order, rank by hours then preferences, run `check()` on up to 3 results.", "Conditions are never broken; same request gives same result; fewer hours or a missed preference is explained"),
 17: ("Page: upload and confirm plan", 3, [4, 8, 11], "Upload, editable table, questions, confirm.", "Nothing is used before confirmation; s1001 gives GPA 2.87 and 50 hours (journey 2)"),
 18: ("Second plan layout (report-sample/)", 4, [8, 11], "Split each line into two courses, map أ/ب/ج, treat تدرس as in progress.", "GPA 2.83 and 110 of 132 hours, with its own catalog and timetable"),
 19: ("Page: what can I take?", 2, [3, 12, 17], "Allowed and not allowed lists.", "Every course shows a reason and a guide quote (journey 3)"),
 20: ("Page: build my schedule", 3, [3, 13, 16, 17], "Message, then what we understood, then up to 3 schedules. Code writes the reasons and quotes, not ChatGPT.", "Sara's example works from start to finish (journey 4)"),
 21: ("Trap tests", 4, [9, 14, 15, 18, 19, 20], "Run every `test/` file through the real pages. Test hidden orders, privacy, repeat requests and a ChatGPT outage.", "No crash, no broken rule, no leaked student data"),
 22: ("README and ARCHITECTURE", 1, [20], "README runs the project in 5 steps or fewer. ARCHITECTURE is one page: how and why.", "A teammate can run it using only the README"),
 23: ("EXTRA: what if I fail or postpone a course?", 3, [16, 20], "Mark the course as failed, rerun allowed courses and schedules, show what changed.", "Shows which later courses are delayed. Cut first if late"),
 24: ("EXTRA: union advisor review", 3, [20], "Advisor account with approve and reject. Needs an AGENTS.md exception first: the student must choose to share.", "Approval required only above 18 hours. Cut first if late"),
}

def check():
    # needs must point to earlier tasks, which also rules out cycles
    for n, t in TASKS.items():
        assert all(d in TASKS and d < n for d in t[2]), f"#{n} has a bad dependency"
        assert t[1] in LEVEL, f"#{n} has a bad difficulty"

def unlocks(n): return [m for m, t in TASKS.items() if n in t[2]]
def refs(ns): return ", ".join(f"#{n}" for n in ns) or "none"

def gh(*args, body=None):
    r = subprocess.run(["gh", *args], input=body, capture_output=True, text=True)
    if r.returncode: sys.exit(f"gh {' '.join(args[:4])}: {r.stderr}")
    return r.stdout.strip()

def issues():
    return {i["number"]: i for i in json.loads(gh("issue", "list", "--state", "all", "--limit", "200", "--json", "number,title,state,labels,assignees"))}

def status(issue):
    if issue["state"] == "CLOSED": return "done"
    return "in progress" if any(l["name"] == "in progress" for l in issue["labels"]) else "not started"

def plan_body(st, who):
    done = sum(s == "done" for s in st.values())
    ready = [n for n in TASKS if st[n] == "not started" and all(st[d] == "done" for d in TASKS[n][2])]
    out = [f"**{done} of {len(TASKS)} done**, {sum(s == 'in progress' for s in st.values())} in progress", "",
           "🟢 done · 🟡 in progress · ⚪ not started · difficulty is 1 (very easy) to 5 (very hard)", "",
           "## Can start now"] + [f"- #{n}" for n in ready] + ["", "## Dependency tree", "An arrow means the first task must finish before the next one.", "", "```mermaid", "flowchart TD"]
    for n, t in TASKS.items():
        short = t[0].replace('"', "'")
        out.append(f'  T{n}["{n}. {short}<br/>difficulty {t[1]}/5"]:::{st[n].replace(" ", "")}')
    out += [f"  T{d} --> T{n}" for n, t in TASKS.items() for d in t[2]]
    out += ["  classDef done fill:#2da44e,color:#fff", "  classDef inprogress fill:#d4a72c,color:#000", "  classDef notstarted fill:#eaeef2,color:#000", "```", "",
            "## All tasks", "| Task | Status | Difficulty | Needs first | Unlocks | Taken by |", "|---|---|---|---|---|---|"]
    out += [f"| #{n} {t[0]} | {STATUS[st[n]]} {st[n]} | {t[1]}/5 | {refs(t[2])} | {refs(unlocks(n))} | {who[n]} |" for n, t in TASKS.items()]
    return "\n".join(out + ["", "To take a task, assign yourself on its issue and set it to in progress.\n\n_Generated by `tools/plan.py`. Change a status with `python3 tools/plan.py set <number> \"in progress\"`._"])

def plan_file(body):
    out = ["# Build plan", "", "Live status is in the pinned plan issue (#25). This copy is from the last commit that updated it.", "", body, "", "## How to build each task"]
    for n, t in TASKS.items():
        out += ["", f"### {n}. {t[0]}", f"Difficulty {t[1]}/5 · Needs {refs(t[2])} · Unlocks {refs(unlocks(n))}", "", t[3], "", f"**Done when:** {t[4]}"]
    (Path(__file__).parent.parent / "PLAN.md").write_text("\n".join(out) + "\n")

def refresh():
    now = issues()
    plan = next((n for n, i in now.items() if i["title"] == PLAN_TITLE), None)
    body = plan_body({n: status(now[n]) for n in TASKS}, {n: ", ".join(a["login"] for a in now[n]["assignees"]) for n in TASKS})
    plan_file(body)
    if plan: gh("issue", "edit", str(plan), "--body-file", "-", body=body)
    else:
        plan = gh("issue", "create", "--title", PLAN_TITLE, "--body-file", "-", body=body).rsplit("/", 1)[1]
        gh("issue", "pin", plan)
    print(f"plan issue: #{plan}")

def sync():
    check()
    for name, color in [("not started", "eaeef2"), ("in progress", "d4a72c"), ("done", "2da44e")]: gh("label", "create", name, "--color", color, "--force")
    for d, name in LEVEL.items(): gh("label", "create", f"difficulty {name}", "--color", ["c2e0c6", "9be9a8", "fbca04", "f0883e", "d73a4a"][d - 1], "--force")
    now, edits = issues(), []
    for n, (title, diff, needs, how, when) in TASKS.items():
        body = f"**Difficulty:** {LEVEL[diff]}\n**Needs first:** {refs(needs)}\n**Unlocks:** {refs(unlocks(n))}\n\n**How to build:** {how}\n\n**Done when:** {when}\n\nRead `AGENTS.md` first."
        if n in now: edits.append((n, title, body))
        else:
            url = gh("issue", "create", "--title", title, "--body-file", "-", "--label", "not started", "--label", f"difficulty {LEVEL[diff]}", body=body)
            assert url.endswith(f"/{n}"), f"expected issue {n}, got {url}"
    with ThreadPoolExecutor(4) as pool: list(pool.map(lambda e: gh("issue", "edit", str(e[0]), "--title", e[1], "--body-file", "-", body=e[2]), edits))
    refresh()

def set_status(n, new):
    assert n in TASKS and new in STATUS, __doc__
    old = [l["name"] for l in issues()[n]["labels"] if l["name"] in STATUS and l["name"] != new]
    gh("issue", "edit", str(n), "--add-label", new, *[a for l in old for a in ("--remove-label", l)])
    if (status(issues()[n]) == "done") != (new == "done"): gh("issue", "close" if new == "done" else "reopen", str(n))
    refresh()

if __name__ == "__main__":
    cmd = sys.argv[1:]
    if cmd == ["check"]: check(); print("plan ok:", len(TASKS), "tasks")
    elif cmd == ["sync"]: sync()
    elif len(cmd) == 3 and cmd[0] == "set": set_status(int(cmd[1]), cmd[2])
    else: sys.exit(__doc__)
