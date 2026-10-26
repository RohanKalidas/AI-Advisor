"""Runs every case in fixtures/expected_eligibility.json against an evaluator.
To test Pod 1's real evaluator, change the one line that builds `ev`."""
import json, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import contract as c
from reference.prereq import ReferenceEvaluator, grade_meets
from pod1_data_graph.evaluator import PrereqEvaluatorImpl

F = ROOT / "fixtures"
load = lambda n: json.loads((F / n).read_text())
courses = [c.Course.model_validate(x) for x in load("courses.json")]
students = {k: c.StudentProfile.model_validate(v) for k, v in load("students.json").items()}
expected = load("expected_eligibility.json")
ev = PrereqEvaluatorImpl(courses)          # <- swapped in


def _has_other(n):
    return n.kind == "other" or any(_has_other(k) for k in n.children)


def test_expected_eligibility_cases():
    for e in expected:
        r = ev.check(e["course"], students[e["student"]])
        assert r.status == e["status"], (e, r)
        assert set(e["blockers_include"]) <= {b.kind for b in r.blockers}, (e, r)


def test_in_progress_course_does_not_count():
    r = ev.check("DEMO351", students["midway"])
    assert r.status == "not_eligible" and any(b.course_id == "DEMO201" and b.kind == "missing_course" for b in r.blockers)


def test_unknown_is_never_eligible():
    for course in courses:
        if course.prereq_tree is None or _has_other(course.prereq_tree):
            for name, s in students.items():
                assert ev.check(course.course_id, s).status != "eligible", (course.course_id, name)


def test_course_without_prerequisites_is_eligible():
    for s in students.values():
        assert ev.check("DEMO101", s).status == "eligible"


def test_grade_comparison():
    assert grade_meets("C", "C-") and grade_meets("A+", None)
    assert not grade_meets("D", "C-") and not grade_meets("P", "C-") and not grade_meets(None, "C-")
