"""Plan-validation behavior. To test Pod 4's real validator, change the line that builds `planner`."""
import json, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import contract as c
from reference.planner import ReferencePlanner

F = ROOT / "fixtures"
load = lambda n: json.loads((F / n).read_text())
courses = [c.Course.model_validate(x) for x in load("courses.json")]
reqs = [c.Requirement.model_validate(x) for x in load("requirements.json")]
students = {k: c.StudentProfile.model_validate(v) for k, v in load("students.json").items()}
cases = load("expected_plan_issues.json")
planner = ReferencePlanner(courses, reqs)   # <- swap in the real planner here


def _run(case, plan=None):
    plan = plan or c.Plan.model_validate(load(case["plan"]))
    return planner.validate(students[case["student"]], plan, max_credits=case["max_credits"])


def test_expected_plan_issues():
    for case in cases:
        result = _run(case)
        assert result.status == case["status"], (case["plan"], result.status)
        for want in case["issues_include"]:
            assert any(i.code == want["code"] and i.course_id == want.get("course_id", i.course_id)
                       and i.requirement_id == want.get("requirement_id", i.requirement_id) for i in result.issues), want


def test_invalid_plan_is_never_verified():
    assert _run(cases[0]).status == "invalid"


def test_a_verified_plan_is_reachable():
    r = _run(cases[1])
    assert r.status == "verified" and not r.issues and set(r.checks_run) == set(c.REQUIRED_CHECKS)


def test_forged_status_does_not_survive_validation():
    forged = c.Plan.model_validate(load(cases[0]["plan"]))
    forged.checks_run, forged.issues = list(c.REQUIRED_CHECKS), []
    forged.requirement_status = {"demo-major-core": "satisfied"}
    assert forged.status == "verified"                      # the contract alone trusts the labels...
    assert _run(cases[0], forged).status == "invalid"       # ...so /plan/validate must recompute


def test_callers_offering_flag_is_overwritten():
    result = _run(cases[0])
    flags = {pc.course_id: pc.offering_confirmed for s in result.semesters for pc in s.courses}
    assert flags == {"DEMO351": True, "DEMO420": False}


def test_editing_a_plan_triggers_fresh_validation():
    plan = c.Plan.model_validate(load(cases[1]["plan"]))
    assert _run(cases[1], plan).status == "verified"
    edited = plan.model_copy(update={"semesters": [plan.semesters[0].model_copy(update={"term": 202608, "label": "Fall 2026"})]})
    after = _run(cases[1], edited)                          # DEMO102 is not confirmed for Fall 2026
    assert after.status == "plausible" and any(i.code == "OFFERING_UNCONFIRMED" for i in after.issues)
