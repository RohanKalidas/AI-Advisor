# Pod 4: Audit and plan

**You build:** `AuditParser` and `Planner` (see `contract.py`), served at `/audit/parse`, `/plan/generate`
and `/plan/validate`.

**Tasks:** parse an audit into a `StudentProfile` (list what you couldn't read in `unreadable`); build plans
with code, not the LLM, respecting prerequisites, credits per semester and confirmed offerings; write
`validate` so it recomputes every issue and sets `checks_run` itself. Call Pod 1's `PrereqEvaluator` and
Pod 2's requirements. Don't recreate their rules.

**Graduation term:** read `PlanRequest.effective_graduation_term`, never `graduation_term` directly.

**Start from:** `fixtures/sample_audit.txt` and `reference/planner.py`. Use only fake or redacted audits.

**Done when:** `tests/test_plans.py` passes with your planner swapped in, and a real student's audit
produces a valid plan.
