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