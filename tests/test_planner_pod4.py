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

def _course(cid, coreqs=()):
    return c.Course(course_id=cid, name=cid, dept_id="DEMO", credits_min=3, credits_max=3,
                    prereq_tree=c.PrereqNode.no_prerequisites(),
                    coreq_ids=list(coreqs), semesters_offered=[202608, 202701])


def _sem(term, label, *ids):
    return c.PlannedSemester(term=term, label=label,
                             courses=[c.PlannedCourse(course_id=i, credits=3) for i in ids])


def test_missing_coreq_is_an_error():
    courses = [_course("DEMO101"), _course("DEMO102", coreqs=["DEMO101"])]
    plan = c.Plan(semesters=[_sem(202608, "Fall 2026", "DEMO102")])
    result = Planner(courses, []).validate(c.StudentProfile(), plan)
    assert any(i.code == "PREREQ_UNMET" and i.course_id == "DEMO102" for i in result.issues)
    assert result.status == "invalid"


def test_coreq_in_same_semester_is_fine():
    courses = [_course("DEMO101"), _course("DEMO102", coreqs=["DEMO101"])]
    plan = c.Plan(semesters=[_sem(202608, "Fall 2026", "DEMO101", "DEMO102")])
    result = Planner(courses, []).validate(c.StudentProfile(), plan)
    assert not any(i.code == "PREREQ_UNMET" for i in result.issues)


def test_course_planned_twice_is_flagged():
    plan = c.Plan(semesters=[_sem(202608, "Fall 2026", "DEMO101"),
                             _sem(202701, "Spring 2027", "DEMO101")])
    result = Planner([_course("DEMO101")], []).validate(c.StudentProfile(), plan)
    assert any(i.code == "RULE_UNVERIFIED" and i.course_id == "DEMO101" for i in result.issues)
    assert result.status != "verified"


def test_already_completed_course_is_flagged():
    profile = c.StudentProfile(courses=[c.TakenCourse(course_id="DEMO101", grade="A")])
    plan = c.Plan(semesters=[_sem(202608, "Fall 2026", "DEMO101")])
    result = Planner([_course("DEMO101")], []).validate(profile, plan)
    assert any(i.code == "RULE_UNVERIFIED" and i.course_id == "DEMO101" for i in result.issues)
    assert result.status != "verified"


def test_unparsed_coreq_text_is_a_warning():
    course = _course("DEMO102")
    course.raw.coreqs = "Corequisite: DEMO101"
    plan = c.Plan(semesters=[_sem(202608, "Fall 2026", "DEMO102")])
    result = Planner([course], []).validate(c.StudentProfile(), plan)
    assert any(i.code == "RULE_UNVERIFIED" and i.course_id == "DEMO102" for i in result.issues)
    assert result.status != "verified"