import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import contract as c
from pod1_data_graph.evaluator import PrereqEvaluatorImpl


def course(cid, tree=None, cross=None):
    return c.Course(course_id=cid, name=cid, dept_id=cid[:4], credits_min=3, credits_max=3,
                    prereq_tree=tree, cross_listed_ids=cross or [])

def leaf(cid, grade=None):
    return c.PrereqNode(kind="course", course_id=cid, min_grade=grade)

def took(cid, grade="A", status="completed"):
    return c.TakenCourse(course_id=cid, grade=grade, status=status)

def profile(*courses):
    return c.StudentProfile(courses=list(courses))


def test_or_needs_only_one_branch():
    tree = c.PrereqNode(kind="any_of", children=[leaf("DEMO101"), leaf("DEMO102")])
    ev = PrereqEvaluatorImpl([course("DEMO300", tree), course("DEMO101"), course("DEMO102")])
    assert ev.check("DEMO300", profile(took("DEMO102"))).status == "eligible"

def test_or_with_nothing_met_is_not_eligible():
    tree = c.PrereqNode(kind="any_of", children=[leaf("DEMO101"), leaf("DEMO102")])
    ev = PrereqEvaluatorImpl([course("DEMO300", tree)])
    assert ev.check("DEMO300", profile()).status == "not_eligible"

def test_repeated_attempt_uses_best_grade():
    ev = PrereqEvaluatorImpl([course("DEMO300", leaf("DEMO101", "C-")), course("DEMO101")])
    r = ev.check("DEMO300", profile(took("DEMO101", "D"), took("DEMO101", "B")))
    assert r.status == "eligible"

def test_cross_listed_course_counts():
    ev = PrereqEvaluatorImpl([course("DEMO300", leaf("DEMO101")),
                              course("DEMO101", cross=["DEMO111"]), course("DEMO111")])
    assert ev.check("DEMO300", profile(took("DEMO111"))).status == "eligible"

def test_definite_blocker_beats_unknown():
    tree = c.PrereqNode(kind="all_of", children=[
        leaf("DEMO101"), c.PrereqNode(kind="other", text="Permission of instructor")])
    ev = PrereqEvaluatorImpl([course("DEMO300", tree)])
    r = ev.check("DEMO300", profile())
    assert r.status == "not_eligible"

def test_nested_tree():
    inner = c.PrereqNode(kind="any_of", children=[leaf("DEMO102"), leaf("DEMO250")])
    tree = c.PrereqNode(kind="all_of", children=[leaf("DEMO101"), inner])
    ev = PrereqEvaluatorImpl([course("DEMO300", tree)])
    assert ev.check("DEMO300", profile(took("DEMO101"), took("DEMO250"))).status == "eligible"
    assert ev.check("DEMO300", profile(took("DEMO101"))).status == "not_eligible"

def test_restrictions_are_passed_as_notes():
    cr = c.Course(course_id="DEMO300", name="x", dept_id="DEMO", credits_min=3, credits_max=3,
                  prereq_tree=leaf("DEMO101"),
                  raw=c.RawRelationships(restrictions="Restricted to DEMO majors."))
    ev = PrereqEvaluatorImpl([cr, course("DEMO101")])
    r = ev.check("DEMO300", profile(took("DEMO101")))
    assert r.status == "eligible"
    assert "Restricted to DEMO majors." in r.notes

def _or_permission(text="permission of instructor"):
    # "DEMO101 and DEMO102; or permission of instructor" (CMSC416's shape)
    return c.PrereqNode(kind="any_of", children=[
        c.PrereqNode(kind="all_of", children=[leaf("DEMO101", "C-"), leaf("DEMO102", "C-")]),
        c.PrereqNode(kind="other", text=text)])

def test_only_permission_left_is_not_eligible_with_missing_courses():
    ev = PrereqEvaluatorImpl([course("DEMO416", _or_permission())])
    r = ev.check("DEMO416", profile(took("DEMO101")))
    assert r.status == "not_eligible"
    assert [(b.kind, b.course_id) for b in r.blockers] == [
        ("missing_course", "DEMO102"), ("permission_required", None)]

def test_courses_done_with_permission_alternative_is_eligible():
    ev = PrereqEvaluatorImpl([course("DEMO416", _or_permission())])
    assert ev.check("DEMO416", profile(took("DEMO101"), took("DEMO102"))).status == "eligible"

def test_non_permission_alternative_stays_unknown():
    # "or equivalent programming experience" can't be ruled out, so it is still unknown
    ev = PrereqEvaluatorImpl([course("DEMO416", _or_permission("equivalent programming experience"))])
    assert ev.check("DEMO416", profile()).status == "unknown"

def test_permission_only_course_stays_unknown():
    ev = PrereqEvaluatorImpl([course("DEMO499", c.PrereqNode(kind="other", text="permission of department"))])
    assert ev.check("DEMO499", profile()).status == "unknown"
