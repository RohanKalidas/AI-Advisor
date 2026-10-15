# Fixtures: shared fake data

Every pod builds against these files until the real data lands. All of it is fake (department `DEMO`),
validated against `contract.py`, and safe to commit. Never commit a real student's audit.

| File | What it is |
|---|---|
| `courses.json` | 7 courses, including: no prerequisites (DEMO101), an AND tree (DEMO351), a permission rule (DEMO420), an unparsed prerequisite (DEMO499), an unconfirmed offering (DEMO420) |
| `requirements.json` | 4 requirements: two verified, one unverified, one unencoded `text` rule |
| `students.json` | 5 profiles: `ready`, `midway` (has an in-progress course and unreadable audit parts), `low_grade`, `senior`, `minor_student` |
| `sample_audit.txt` | Synthetic audit text for the `midway` student (Pod 4 parses this into a profile) |
| `expected_eligibility.json` | The correct eligibility answer for 6 student/course pairs. Pod 1's evaluator must match all 6 |

Rules these cases lock in: unknown is never eligible; an in-progress course does not count; a grade below the
minimum blocks; a definite blocker beats an unknown one.
| `plan_invalid.json` | A plan with a prerequisite scheduled too late, an over-limit semester, an unconfirmed offering (with a false `offering_confirmed` flag), and an unverified requirement |
| `plan_valid.json` | A one-course plan that can reach `verified` (for `minor_student`) |
| `expected_plan_issues.json` | The issues and final status `validate` must produce for each plan |

## Running the tests

    pip install pydantic
    python tests/run_all.py

`reference/` holds a small reference evaluator and plan validator so the tests check real behavior.
Pod 1 and Pod 4 write the real ones, swap them in at the marked line in `tests/test_eligibility.py`
and `tests/test_plans.py`, and must pass the same cases.
