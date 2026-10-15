# Fixtures: shared fake data

Every pod builds against these files until the real data lands. All of it is fake (department `DEMO`),
validated against `contract.py`, and safe to commit. Never commit a real student's audit.

| File | What it is |
|---|---|
| `courses.json` | 7 courses, including: no prerequisites (DEMO101), an AND tree (DEMO351), a permission rule (DEMO420), an unparsed prerequisite (DEMO499), an unconfirmed offering (DEMO420) |
| `requirements.json` | 3 requirements: one verified, one unverified, one unencoded `text` rule |
| `students.json` | 4 profiles: `ready`, `midway` (has an in-progress course and unreadable audit parts), `low_grade`, `senior` |
| `sample_audit.txt` | Synthetic audit text for the `midway` student (Pod 4 parses this into a profile) |
| `expected_eligibility.json` | The correct eligibility answer for 6 student/course pairs. Pod 1's evaluator must match all 6 |

Rules these cases lock in: unknown is never eligible; an in-progress course does not count; a grade below the
minimum blocks; a definite blocker beats an unknown one.
