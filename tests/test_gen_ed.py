"""Gen Eds: counting what a student has, and planning slots for the rest (pod4_audit_plan/gen_ed.py)."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import contract as c  # noqa: E402
from pod3_retrieval.store import CatalogStore  # noqa: E402
from pod4_audit_plan.gen_ed import PLACES, remaining  # noqa: E402
from pod4_audit_plan.planner import Planner  # noqa: E402

_store = CatalogStore.default()
COURSES = _store.courses._courses
PLANNER = Planner(list(COURSES.values()), list(_store.requirements.values()))


def _c(cid, *gen_ed, credits=3, prereq=None):
    return c.Course(course_id=cid, name=cid, dept_id=cid[:4], credits_min=credits, credits_max=credits,
                    gen_ed=[list(g) for g in gen_ed], prereq_tree=prereq or c.PrereqNode.no_prerequisites())


def _needs(*courses, status="completed", grade="A", **kw):
    taken = [c.TakenCourse(course_id=x.course_id, status=status, grade=grade) for x in courses]
    return remaining(taken, {x.course_id: x for x in courses}, **kw)


def _empty(needs):
    return sorted(PLACES[p][0] for p in needs.places)


def test_nothing_taken_needs_everything():
    n = _needs()
    assert n.fundamental == ["FSAW", "FSMA", "FSAR", "FSOC", "FSPW"]
    assert len(n.places) == 8 and n.big_question == 2 and n.diversity == [("DVUP",), ("DVUP", "DVCC")]


def test_one_course_meets_math_and_analytic_reasoning():
    assert not {"FSMA", "FSAR"} & set(_needs(_c("MATH140", ["FSAR", "FSMA"])).fundamental)


def test_analytic_reasoning_with_a_math_prerequisite_meets_math():
    math = _c("MATH113", ["FSMA"])
    econ = _c("ECON230", ["FSAR"], prereq=c.PrereqNode(kind="course", course_id="MATH113"))
    taken = [c.TakenCourse(course_id="ECON230", grade="B")]
    assert "FSMA" not in remaining(taken, {"MATH113": math, "ECON230": econ}).fundamental


def test_a_course_fills_only_one_distributive_place():
    n = _needs(_c("ARHU275", ["DSHU"], ["DSSP"]))
    assert len(n.places) == 7


def test_alternatives_are_used_where_they_help():
    # ARHU275 can be either; HIST200 can only be Humanities. Both Humanities places plus one for DSSP get filled.
    n = _needs(_c("ARHU275", ["DSHU"], ["DSSP"]), _c("HIST200", ["DSHU"]), _c("HIST201", ["DSHU"]))
    assert "DSHU" not in _empty(n) and len(n.places) == 5


def test_big_question_and_diversity_count_inside_distributive_studies():
    n = _needs(_c("AAAS187", ["DSHS", "DVUP", "SCIS"]))
    assert _empty(n).count("DSHS") == 1 and n.big_question == 1 and n.diversity == [("DVUP", "DVCC")]


def test_big_question_only_counts_with_the_category_it_is_listed_under():
    # DSHU, or DSSP together with SCIS. With both DSSP places taken, it fills Humanities and isn't a Big Question.
    n = _needs(_c("AAAA100", ["DSSP", "SCIS"]), _c("AAAA101", ["DSSP", "SCIS"]), _c("ARTH260", ["DSHU"], ["DSSP", "SCIS"]))
    assert n.big_question == 0 and _empty(n).count("DSHU") == 1


def test_transfer_credit_does_not_meet_big_question():
    n = _needs(_c("AAAS187", ["DSHS", "SCIS"]), status="transfer", grade=None)
    assert n.big_question == 2 and _empty(n).count("DSHS") == 1


def test_lab_credit_needs_the_lab_course():
    lecture, lab = _c("BSCI170", ["DSNL|BSCI180"], ["DSNS"]), _c("BSCI180", credits=1)
    assert "DSNL" in _empty(_needs(lecture))
    assert "DSNL" not in _empty(_needs(lecture, lab))


def test_one_scholarship_in_practice_must_be_outside_the_major():
    both = [_c("CMSC100", ["DSSP"]), _c("CMSC200", ["DSSP"])]
    assert "DSSP-outside" in _empty(_needs(*both, major_dept="CMSC"))
    assert "DSSP" not in "".join(_empty(_needs(*both, major_dept="MATH")))


def test_failed_withdrawn_and_pass_fail_courses_do_not_count():
    for grade in ("F", "W", "P"):
        assert len(_needs(_c("HIST200", ["DSHU"]), grade=grade).places) == 8, grade
    assert "FSAW" in _needs(_c("ENGL101", ["FSAW"]), grade="D+").fundamental        # needs a C-


def _plan(programs, taken=(), start=202708, grad=203105, **kw):
    profile = c.StudentProfile(programs=programs, courses=[
        c.TakenCourse(course_id=x, grade="A", credits=3) for x in taken], **kw)
    return PLANNER.generate(c.PlanRequest(profile=profile, start_term=start, graduation_term=grad))


def _slots(plan):
    return [(s.term, g) for s in plan.semesters for g in s.gen_eds]


def test_a_freshman_plan_covers_every_gen_ed():
    for programs in (["CS-major", "CS-machine-learning"], ["MATH-major", "MATH-applied"], ["Psychology-major"]):
        plan = _plan(programs)
        codes = [x for _, g in _slots(plan) for x in g.codes]
        for code, n in (("FSAW", 1), ("FSPW", 1), ("FSOC", 1), ("DSHS", 2), ("DSHU", 2), ("DSNL", 1), ("DSNS", 1), ("DSSP", 2), ("SCIS", 2)):
            assert codes.count(code) == n, (programs, code, codes)
        assert codes.count("DVUP") + codes.count("DVCC") == 2, (programs, codes)
        assert all(s.total_credits <= 18 for s in plan.semesters)


def test_every_example_really_carries_every_code_and_is_open_to_anyone():
    for _, g in _slots(_plan(["CS-major", "CS-general"], interests=["music", "climate change"])):
        assert g.examples, g.label
        for cid in g.examples:
            assert any(set(g.codes) <= set(inner) for inner in COURSES[cid].gen_ed), (g.label, cid)


def test_writing_courses_are_placed_at_the_right_time():
    plan = _plan(["CS-major", "CS-machine-learning"])
    where = {x: term for term, g in _slots(plan) for x in g.codes}
    assert where["FSAW"] == plan.semesters[0].term
    before = sum(s.total_credits for s in plan.semesters if s.term < where["FSPW"])
    assert before >= 60 or where["FSPW"] == plan.semesters[-1].term


def test_finished_gen_eds_are_not_planned_again():
    plan = _plan(["CS-major", "CS-general"], taken=["ENGL101", "COMM107", "MATH140"])
    codes = {x for _, g in _slots(plan) for x in g.codes}
    assert not codes & {"FSAW", "FSOC", "FSMA", "FSAR"}
    assert plan.requirement_status["gen-ed-academic-writing"] == "satisfied"
    assert plan.requirement_status["gen-ed-humanities"] == "unverified"       # a slot isn't a course yet


def test_gen_eds_that_do_not_fit_are_reported():
    plan = _plan(["CS-major", "CS-general"], start=202708, grad=202801)
    assert any("Gen Eds don't fit" in i.message for i in plan.issues)


def test_old_plans_without_gen_eds_still_load():
    s = c.PlannedSemester.model_validate({"term": 202708, "label": "Fall 2027", "courses": [{"course_id": "CMSC131", "credits": 4}]})
    assert s.gen_eds == [] and s.total_credits == 4
