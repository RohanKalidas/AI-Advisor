# TerpAdvisr — UMD AI Advisor

An AI academic advisor for University of Maryland computer science students, built by the
BigThink AI Club's EDGE team. Students ask questions about courses, prerequisites and degree
requirements, upload their uAchieve degree audit, and get a semester-by-semester plan to graduation.

**Code decides, the model only explains.** Eligibility and plan validity are computed from structured
data; the language model (Gemini) only writes the explanation, citing the facts it was given. If there
is nothing to cite, it says there isn't enough evidence instead of guessing.

> TerpAdvisr is a student project, not an official UMD tool. Always confirm with your academic advisor.

## What it can do

- **Course questions:** "What are the prerequisites for STAT400?"
- **Eligibility checks** against your audit: "Can I take CMSC421?"
- **Topic search** by meaning: "Which courses should I take to learn machine learning?"
- **Degree requirements:** "What does the Machine Learning track require?"
- **A four-year plan** from your audit, including slots for the Gen Eds you still need, checked term by term for prerequisites, typical offerings,
  credit limits, and at most two CS courses a term unless more are needed to graduate on time.

**Coverage:** every course in all 221 departments offered from Spring 2025 to Spring 2027 (9,640 courses), and
requirement rules for 344 major, track, minor and certificate codes, plus gen eds, Honors, College Park Scholars and FIRE.
Most rules come from degree audits and still need a second person to check them.

## How it works

1. **Clean IDs:** "cmsc 351" becomes `CMSC351`.
2. **Route:** Gemini decides whether the question is a lookup, an eligibility check, a search, or off topic.
3. **Gather evidence in code:** course and rule lookups, Pod 1's prerequisite checker, or a Pinecone search.
4. **Answer:** each fact is labeled (S1, S2, …); Gemini answers only from those facts, and the citations are checked.

An uploaded audit is parsed into a profile (courses, grades, AP credit, program) that feeds the
eligibility check and the planner.

## Run it

Requires Python 3.11+, a [Gemini API key](https://aistudio.google.com/apikey) and a
[Pinecone](https://www.pinecone.io/) API key.

    git clone https://github.com/RohanKalidas/AI-Advisor.git
    cd AI-Advisor
    cp pod3_retrieval/api.env.example pod3_retrieval/api.env   # then add your keys

`pod3_retrieval/api.env`:

    LLM_API_KEY=your_gemini_key
    PINECONE_API_KEY=your_pinecone_key
    GEMINI_MODEL=gemini-3.5-flash-lite
    GEMINI_BACKUP_MODEL=gemini-3.6-flash     # optional: used when the main model is overloaded

The first time, load the course catalog into Pinecone (creates the `umd-courses` index):

    python3 -m venv .venv && source .venv/bin/activate
    pip install -r pod3_retrieval/requirements.txt
    python -m pod3_retrieval.ingest_courses

Then start the app and open http://localhost:8000:

    ./run.sh

`run.sh` creates the virtual environment and installs dependencies if needed. To try the interface
without any keys, run `ADVISOR_FAKE=1 uvicorn app.main:app --port 8000`, which serves canned answers.

Optional settings in `api.env`: `GEMINI_MAX_ATTEMPTS` (retries, default 2) and `GEMINI_TIMEOUT_MS`
(default 20000). `api.env` is gitignored; never commit real keys.

## Update the course data

When umd.io lists a new term, add it to `TERMS` in `pod1_data_graph/pull_all.py`, then download every
department again and load the courses into search. It takes several minutes:

    python -m pod1_data_graph.pull_all
    python -m pod3_retrieval.ingest_courses

It ends with a list of the prerequisite wording the parser couldn't read, most common first. After
changing the parser, run `python -m pod1_data_graph.pull_all --reparse` to update the saved data without
downloading again.

## The majors and minors

CS, Math and Civil Engineering were written by hand from the UMD catalog, and so were the two minors in
`data/catalog_minors/`. Every other major, minor and certificate comes from
uAchieve what-if audits, converted by `pod2_requirements/from_uachieve.py`:

    python -m pod2_requirements.from_uachieve <folder of saved audits>

Each run rewrites `data/uachieve/`, so the folder must hold the majors and the minors together.

- **Old course numbers:** when UMD renumbers a course (PLSC305 is now PLSC205), rules and prerequisites accept both.
  Most are found from the catalog's "Formerly" notes; the rest are in `RENUMBERED` in `pod1_data_graph/apply_trees.py`.
- **What to check:** `pod2_requirements/review/every_major.md` lists each one and the places its audit was
  unclear. A rule stays `"verified": false` until a second person has compared it with the catalog.
- **To correct a rule**, change `pod2_requirements/uachieve_fixes.json` and run the converter again. Edits to the
  files in `data/uachieve/` are overwritten.
- **Hidden lists:** an audit doesn't show the other choices for a requirement its student already met. Pass a second
  folder of audits from a student with fewer credits and the fuller version of each major is used.
- **Halfway students:** tests also build a student two years into each major and check that the plan covers only what's
  left. "What do I still need for my major?" is answered by code (`Planner.progress`), not the LLM.
- **Minors:** students pick up to two in the sidebar (`GET /minors`), and the plan covers them with the major. UMD lets
  a major and a minor share two courses, so the planner warns when a plan shares more.
- **Courses that aren't on a schedule yet** (new ones, mostly) are in
  `pod1_data_graph/data/courses_0_from_catalog_parsed.json`, copied from the UMD catalog. Once umd.io lists a course,
  its own record is used instead.
- **Never commit an audit.** It lists the courses a student took.

To add a major by hand, copy the shape of `mathematics_major/`, then list its audit code under `existing` in
`uachieve_fixes.json`.

A student whose major has no rules yet can still upload an audit and ask about courses and eligibility.

## Tests

    python -m pytest -q          # the full suite
    python tests/run_all.py      # the core checks

- `tests/test_conversations.py` runs whole chats on the real data with Gemini faked, including short replies like
  "microbiology" after "Which one do you mean?" (`pod3_retrieval/followup.py`).
- `tests/test_page.py` opens the page in Chrome at desktop and phone sizes. It's skipped unless Playwright is installed.
- To check the real Gemini, run `python -m tests.live_check --quick` (12 questions) or without `--quick` (54). It uses
  your keys and writes `live_check_report.md`.

- To score course search, run `python -m tests.search_check`. It asks Pinecone about 75 questions from many departments
  (`tests/search_questions.py`) and writes `search_check_report.md`. Run it before and after any change to search.
  On December 29, 2026, with 5 results and a cutoff of 0.25: found 45/59 (76%), on topic 231/234 (99%), filters 30/60
  (50%), nothing 5/6 (83%). An obvious course was in the first 30 results for all 59 topic questions.

Tests that call Gemini or Pinecone are named `*expensive*` and are not part of the normal run.

## Where things live

| Path | What it is |
|---|---|
| `contract.py` | Shared data shapes and interfaces that every pod builds against |
| `app/` | The FastAPI app that wires the pods together (`/ask`, `/audit/parse-file`, `/plan/generate`, …) |
| `frontend/` | Chat, audit upload and plan view (one HTML file) |
| `pod1_data_graph/` | Course data from umd.io, prerequisite parsing and the eligibility checker |
| `pod2_requirements/` | Degree and program requirements as data |
| `pod3_retrieval/` | Routing, evidence gathering, Pinecone search and cited answers |
| `pod4_audit_plan/` | uAchieve audit parser, plan generation and plan validation |
| `fixtures/` | Fake courses, rules and students for development and tests |
| `reference/` | Small reference implementations of the evaluator and validator |
| `tests/` | Cross-pod tests |

## Team

Built by the BigThink AI Club EDGE team (2026–27), led by Rohan.

| Pod | Area | Members |
|---|---|---|
| 1 | Course data and prerequisites | Ansh, Anica |
| 2 | Degree requirements | Nihal, Ayden |
| 3 | Retrieval and chat | Aryaa, Nishant |
| 4 | Audit parsing and planning | Juanita, Michael |

## Contributing

1. Branch from `main` (`podN/what-it-does`), and work in your pod's folder.
2. Run the tests; everything passes before you push.
3. Open a pull request and get a teammate's approval. Never push straight to `main`.

Rules:

- Changes to `contract.py` go through the EDGE lead, and everyone is told.
- Never commit a real student's audit, grades or an API key. Use the fake data in `fixtures/`.
- Unknown is never "satisfied". If code can't be sure, it says so.
- Don't log request bodies; they contain audits and chat history.

## Known limitations

- Only courses offered in the last four semesters are included, so rarely taught courses (e.g. CMSC476) are missing.
- Many requirement rules are not yet verified against official sources; the app flags them.
- Plans can't be edited in the interface yet, and the chat can't change a plan.
- Questions about sections, times, professors or seats are out of scope.

## License

[MIT](LICENSE)
