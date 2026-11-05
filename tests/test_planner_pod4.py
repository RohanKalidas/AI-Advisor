import pathlib, sys
from datetime import date
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import contract as c
from pod4_audit_plan.planner import Planner


def test_dynamic_ulc_rule_is_unverified_not_a_crash():
    course = c.Course(
        course_id="DEMO101", name="Intro", dept_id="DEMO",
        credits_min=3, credits_max=3,
        prereq_tree=c.PrereqNode.no_prerequisites(),
        semesters_offered=[202608],
    )
    req = c.Requirement(
        requirement_id="demo-ulc", name="Upper-level credits", category="major",
        source_url="https://example.com", verified=True, verified_on=date(2026, 11, 1),
        rule=c.RuleNode(kind="dynamic_ulc", min_credits=12),
    )
    plan = c.Plan(semesters=[c.PlannedSemester(
        term=202608, label="Fall 2026",
        courses=[c.PlannedCourse(course_id="DEMO101", credits=3)])])

    result = Planner([course], [req]).validate(c.StudentProfile(), plan)

    assert result.requirement_status["demo-ulc"] == "unverified"
    assert any(i.code == "RULE_UNVERIFIED" and i.requirement_id == "demo-ulc" for i in result.issues)
    assert result.status == "plausible"

def test_unknown_course_means_checks_did_not_all_run():
    course = c.Course(
        course_id="DEMO101", name="Intro", dept_id="DEMO",
        credits_min=3, credits_max=3,
        prereq_tree=c.PrereqNode.no_prerequisites(),
        semesters_offered=[202608],
    )
    plan = c.Plan(semesters=[c.PlannedSemester(
        term=202608, label="Fall 2026",
        courses=[c.PlannedCourse(course_id="DEMO999", credits=3)])])  # not in the catalog

    result = Planner([course], []).validate(c.StudentProfile(), plan)

    assert "prerequisites" not in result.checks_run
    assert result.status != "verified"

def _mk_course(cid, cmin=3, cmax=3):
    return c.Course(course_id=cid, name=cid, dept_id="DEMO", credits_min=cmin, credits_max=cmax,
                    prereq_tree=c.PrereqNode.no_prerequisites(), semesters_offered=[202608])


def _mk_req(rule):
    return c.Requirement(requirement_id="demo-req", name="Demo", category="major",
                         source_url="https://example.com", verified=True,
                         verified_on=date(2026, 11, 1), rule=rule)


def _status(rule, taken, courses):
    profile = c.StudentProfile(courses=taken)
    result = Planner(courses, [_mk_req(rule)]).validate(profile, c.Plan())
    return result.requirement_status["demo-req"]


def test_course_below_min_grade_does_not_satisfy():
    rule = c.RuleNode(kind="course", course_id="DEMO101", min_grade="C")
    taken = [c.TakenCourse(course_id="DEMO101", grade="D")]
    assert _status(rule, taken, [_mk_course("DEMO101")]) == "unsatisfied"


def test_course_meeting_min_grade_satisfies():
    rule = c.RuleNode(kind="course", course_id="DEMO101", min_grade="C")
    taken = [c.TakenCourse(course_id="DEMO101", grade="B")]
    assert _status(rule, taken, [_mk_course("DEMO101")]) == "satisfied"


def test_unknown_grade_is_unverified_not_satisfied():
    rule = c.RuleNode(kind="course", course_id="DEMO101", min_grade="C")
    taken = [c.TakenCourse(course_id="DEMO101", grade=None)]
    assert _status(rule, taken, [_mk_course("DEMO101")]) == "unverified"

def test_recorded_credits_beat_catalog_maximum():
    course = _mk_course("DEMO101", cmin=1, cmax=4)   # variable credit: catalog says up to 4
    rule = c.RuleNode(kind="credits_of", credits=4,
                      children=[c.RuleNode(kind="course", course_id="DEMO101")])
    taken = [c.TakenCourse(course_id="DEMO101", grade="A", credits=1)]  # student earned 1
    assert _status(rule, taken, [course]) == "unsatisfied"

def test_planned_variable_credit_course_counts_its_planned_credits():
    course = _mk_course("DEMO101", cmin=1, cmax=4)   # variable credit, planned at 4
    rule = c.RuleNode(kind="credits_of", credits=4,
                      children=[c.RuleNode(kind="course", course_id="DEMO101")])
    plan = c.Plan(semesters=[c.PlannedSemester(
        term=202608, label="Fall 2026",
        courses=[c.PlannedCourse(course_id="DEMO101", credits=4)])])
    result = Planner([course], [_mk_req(rule)]).validate(c.StudentProfile(), plan)
    assert result.requirement_status["demo-req"] == "satisfied"

def _plan_with_credits(cid, credits):
    return c.Plan(semesters=[c.PlannedSemester(
        term=202608, label="Fall 2026",
        courses=[c.PlannedCourse(course_id=cid, credits=credits)])])


def _credits_4_rule():
    return c.RuleNode(kind="credits_of", credits=4,
                      children=[c.RuleNode(kind="course", course_id="DEMO101")])


def test_planned_credits_below_the_requirement_do_not_satisfy_it():
    course = _mk_course("DEMO101", cmin=1, cmax=4)    # variable credit, planned at only 2
    result = Planner([course], [_mk_req(_credits_4_rule())]).validate(
        c.StudentProfile(), _plan_with_credits("DEMO101", 2))
    assert result.requirement_status["demo-req"] == "unsatisfied"
    assert result.semesters[0].courses[0].credits == 2      # planned credits are preserved


def test_planned_credits_outside_the_catalog_range_are_flagged():
    course = _mk_course("DEMO101", cmin=1, cmax=4)
    result = Planner([course], []).validate(c.StudentProfile(), _plan_with_credits("DEMO101", 6))
    assert any(i.code == "CREDIT_LIMIT" and i.course_id == "DEMO101" for i in result.issues)
    assert result.status == "invalid"

def test_unknown_course_still_reports_the_credit_check():
    plan = c.Plan(semesters=[c.PlannedSemester(
        term=202608, label="Fall 2026",
        courses=[c.PlannedCourse(course_id="DEMO999", credits=20)])])   # not in the catalog, over the limit
    result = Planner([_mk_course("DEMO101")], []).validate(c.StudentProfile(), plan)
    assert "credits" in result.checks_run
    assert "prerequisites" not in result.checks_run
    assert "offerings" not in result.checks_run
    assert any(i.code == "CREDIT_LIMIT" for i in result.issues)    # the credit check really ran


def test_requirements_check_not_reported_when_no_requirement_applies():
    plan = c.Plan(semesters=[c.PlannedSemester(
        term=202608, label="Fall 2026",
        courses=[c.PlannedCourse(course_id="DEMO101", credits=3)])])
    result = Planner([_mk_course("DEMO101")], []).validate(c.StudentProfile(), plan)
    assert "requirements" not in result.checks_run
    assert set(result.checks_run) == {"prerequisites", "offerings", "credits"}