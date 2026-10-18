# UMD AI Advisor

An AI course advisor for UMD students (BigThink AI Club, EDGE team). Students ask questions about courses,
upload a degree audit, and get a four-year plan. Code decides eligibility and whether a plan is valid;
the LLM only explains the results.

## Where things live

| Path | What it is | Owner |
|---|---|---|
| `contract.py` | Shared data shapes and interfaces. Everyone builds against it | EDGE lead |
| `fixtures/` | Fake data to build against (courses, rules, students, plans, a sample audit) | everyone |
| `reference/` | Small working examples of the prerequisite evaluator and plan validator | Pods 1 and 4 replace them |
| `tests/` | `python tests/run_all.py` runs all of them | everyone |
| `pod1_data_graph/` | Course data, prerequisite trees, the course graph, the one eligibility check | Pod 1 |
| `pod2_requirements/` | Degree and program rules as data | Pod 2 |
| `pod3_retrieval/` | Question to cited answer | Pod 3 |
| `pod4_audit_plan/` | Audit parsing, plan building, plan validation | Pod 4 |
| `frontend/` | Chat, audit upload, plan editor | EDGE lead |
| `app/` | The one FastAPI app that wires the pods together | integration owner |

## Quick start

    git clone https://github.com/RohanKalidas/AI-Advisor.git
    cd AI-Advisor
    pip install pydantic
    python tests/run_all.py

## The workflow

1. `git pull`, then `git checkout -b pod1/pull-courses` (one branch per task, named `podN/what-it-does`).
2. Work only in your pod's folder. Build against `fixtures/`, not against other pods' unfinished code.
3. Run `python tests/run_all.py`. Everything passes before you push.
4. Push, open a pull request, and have a teammate approve it. Never push straight to `main`.
5. Keep pull requests small and merge at least weekly.

## Rules

- Only the EDGE lead changes `contract.py`, and everyone is told when it changes.
- Never commit a real student's audit, a grade, or an API key. Use the fake data in `fixtures/`.
- Unknown is never "satisfied". If code can't be sure, it says so.
- Don't log request bodies. They contain audits and chat history.
