"""Checks that the fixtures obey the contract and agree with each other. Run: python tests/test_fixtures.py"""
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import contract as c

F = pathlib.Path(__file__).resolve().parent.parent / "fixtures"
load = lambda name: json.loads((F / name).read_text())

courses = [c.Course.model_validate(x) for x in load("courses.json")]
reqs = [c.Requirement.model_validate(x) for x in load("requirements.json")]
students = {k: c.StudentProfile.model_validate(v) for k, v in load("students.json").items()}
expected = load("expected_eligibility.json")
ids = {x.course_id for x in courses}


def tree_ids(n):
    return ({n.course_id} if n.course_id else set()) | set().union(set(), *[tree_ids(k) for k in n.children])


def test_references_resolve():
    for x in courses:
        if x.prereq_tree:
            assert tree_ids(x.prereq_tree) <= ids, x.course_id
    for r in reqs:
        assert tree_ids(r.rule) <= ids, r.requirement_id
    for s in students.values():
        assert {t.course_id for t in s.courses} <= ids
    for e in expected:
        assert e["student"] in students and e["course"] in ids


def test_fixtures_cover_the_hard_cases():
    assert any(x.prereq_tree is None for x in courses), "need an unparsed prerequisite"
    assert any(x.prereq_tree and x.prereq_tree.kind == "all_of" and not x.prereq_tree.children for x in courses), "need a no-prerequisite course"
    assert any(x.semesters_offered == [] for x in courses), "need an unconfirmed offering"
    assert any(not r.verified for r in reqs) and any(r.rule.kind == "text" for r in reqs)
    assert any(t.status == "in_progress" for s in students.values() for t in s.courses)
    assert {e["status"] for e in expected} == {"eligible", "not_eligible", "unknown"}


def test_expected_results_are_valid_contract_objects():
    for e in expected:
        blockers = [c.Blocker(kind=k, text="x") for k in e["blockers_include"]]
        c.EligibilityResult(course_id=e["course"], status=e["status"], blockers=blockers)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("pass:", name)
    print(f"OK: {len(courses)} courses, {len(reqs)} requirements, {len(students)} students, {len(expected)} expected results")
