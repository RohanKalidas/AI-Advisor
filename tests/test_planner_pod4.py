import pathlib, sys
import json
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
        rule=c.RuleNode(kind="dynamic_ulc", min_credits=12, min_level=300, exclude_depts=[]),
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

def _took(cid, credits=3, grade="A"):
    return c.TakenCourse(course_id=cid, credits=credits, grade=grade)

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

_F = ROOT / "fixtures"
_load = lambda n: json.loads((_F / n).read_text())
_courses = [c.Course.model_validate(x) for x in _load("courses.json")]
_reqs = [c.Requirement.model_validate(x) for x in _load("requirements.json")]
_students = {k: c.StudentProfile.model_validate(v) for k, v in _load("students.json").items()}


def _gen(student, start, grad, cap=18):
    req = c.PlanRequest(profile=_students[student], start_term=start,
                        graduation_term=grad, max_credits_per_term=cap)
    return Planner(_courses, _reqs).generate(req)


def _placed(plan):
    return {pc.course_id: s.term for s in plan.semesters for pc in s.courses}


def test_generate_places_the_missing_required_course_when_offered():
    plan = _gen("ready", 202608, 202708)
    assert _placed(plan)["DEMO351"] == 202701          # only offered in Spring 2027
    assert plan.requirement_status["demo-major-core"] == "satisfied"
    assert not any(i.severity == "error" for i in plan.issues)


def test_generate_can_produce_a_verified_plan():
    plan = _gen("minor_student", 202608, 202701)
    assert _placed(plan) == {"DEMO102": 202701}
    assert plan.status == "verified"

def test_generate_never_exceeds_the_credit_cap():
    plan = _gen("ready", 202608, 202708, cap=2)          # DEMO351 needs 3 credits
    assert _placed(plan) == {}
    assert all(s.total_credits <= 2 for s in plan.semesters)

def test_uncertain_plan_is_plausible_not_verified():
    # DEMO420 has a permission rule and no confirmed offering
    plan = c.Plan(semesters=[c.PlannedSemester(term=202708, label="Fall 2027",
                  courses=[c.PlannedCourse(course_id="DEMO420", credits=3)])])
    result = Planner(_courses, _reqs).validate(_students["senior"], plan)
    codes = {i.code for i in result.issues}
    assert {"OFFERING_UNCONFIRMED", "RULE_UNVERIFIED"} <= codes
    assert result.status == "plausible"

def _gen_inline(taken, rule, start=202608, grad=202608):
    profile = c.StudentProfile(courses=taken)
    req = c.PlanRequest(profile=profile, start_term=start, graduation_term=grad)
    return Planner([_mk_course("DEMO101")], [_mk_req(rule)]).generate(req)


def test_generate_plans_a_retake_when_the_grade_is_below_the_minimum():
    rule = c.RuleNode(kind="course", course_id="DEMO101", min_grade="C")
    plan = _gen_inline([c.TakenCourse(course_id="DEMO101", grade="D")], rule)
    assert _placed(plan) == {"DEMO101": 202608}
    assert plan.requirement_status["demo-req"] == "satisfied"


def test_generate_does_not_replan_a_course_that_meets_the_minimum():
    rule = c.RuleNode(kind="course", course_id="DEMO101", min_grade="C")
    plan = _gen_inline([c.TakenCourse(course_id="DEMO101", grade="B")], rule)
    assert _placed(plan) == {}
    assert plan.requirement_status["demo-req"] == "satisfied"


def test_generate_plans_a_retake_when_a_prerequisite_grade_is_too_low():
    plan = _gen("low_grade", 202608, 202708)       # DEMO250 earned a D; DEMO351 needs C-
    placed = _placed(plan)
    assert placed["DEMO250"] == 202608 and placed["DEMO351"] == 202701
    assert not any(i.severity == "error" for i in plan.issues)

def _chain_course(cid, prereq=None, terms=(202608, 202701)):
    tree = (c.PrereqNode.no_prerequisites() if prereq is None
            else c.PrereqNode(kind="course", course_id=prereq, min_grade="C-"))
    return c.Course(course_id=cid, name=cid, dept_id="DEMO", credits_min=3, credits_max=3,
                    prereq_tree=tree, semesters_offered=list(terms))

def _gen_chain(courses, rule, taken=(), start=202608, grad=202701):
    req = c.PlanRequest(profile=c.StudentProfile(courses=list(taken)), start_term=start, graduation_term=grad)
    return Planner(courses, [_mk_req(rule)]).generate(req)


def test_generate_adds_a_prerequisite_that_no_requirement_lists():
    rule = c.RuleNode(kind="course", course_id="DEMO102")
    plan = _gen_chain([_chain_course("DEMO101"), _chain_course("DEMO102", prereq="DEMO101")], rule)
    assert _placed(plan) == {"DEMO101": 202608, "DEMO102": 202701}
    assert plan.status == "verified"


def test_generate_does_not_add_a_prerequisite_the_student_already_has():
    rule = c.RuleNode(kind="course", course_id="DEMO102")
    plan = _gen_chain([_chain_course("DEMO101"), _chain_course("DEMO102", prereq="DEMO101")], rule,
                      taken=[_took("DEMO101")])
    assert _placed(plan) == {"DEMO102": 202608}


def test_generate_picks_the_first_listed_option_of_an_or_prerequisite():
    anyof = c.PrereqNode(kind="any_of", children=[
        c.PrereqNode(kind="course", course_id="DEMO101", min_grade="C-"),
        c.PrereqNode(kind="course", course_id="DEMO102", min_grade="C-")])
    c103 = c.Course(course_id="DEMO103", name="DEMO103", dept_id="DEMO", credits_min=3, credits_max=3,
                    prereq_tree=anyof, semesters_offered=[202608, 202701])
    rule = c.RuleNode(kind="course", course_id="DEMO103")
    plan = _gen_chain([_chain_course("DEMO101"), _chain_course("DEMO102"), c103], rule)
    assert set(_placed(plan)) == {"DEMO101", "DEMO103"}

def test_generate_prefers_an_alternative_it_can_actually_schedule():
    rule = c.RuleNode(kind="any_of", children=[c.RuleNode(kind="course", course_id="DEMO201"),
                                               c.RuleNode(kind="course", course_id="DEMO202")])
    courses = [_chain_course("DEMO201", terms=()), _chain_course("DEMO202", terms=(202608,))]
    plan = _gen_chain(courses, rule, grad=202608)
    assert _placed(plan) == {"DEMO202": 202608}
    assert plan.requirement_status["demo-req"] == "satisfied"

def test_generate_picks_the_schedulable_branch_of_an_or_prerequisite():
    anyof = c.PrereqNode(kind="any_of", children=[
        c.PrereqNode(kind="course", course_id="DEMO101", min_grade="C-"),
        c.PrereqNode(kind="course", course_id="DEMO102", min_grade="C-")])
    c103 = c.Course(course_id="DEMO103", name="DEMO103", dept_id="DEMO", credits_min=3, credits_max=3,
                    prereq_tree=anyof, semesters_offered=[202701])
    courses = [_chain_course("DEMO101", terms=()),            # first option is never offered
               _chain_course("DEMO102", terms=(202608,)),     # second option is
               c103]
    plan = _gen_chain(courses, c.RuleNode(kind="course", course_id="DEMO103"))
    assert _placed(plan) == {"DEMO102": 202608, "DEMO103": 202701}
    assert plan.status == "verified"

def _assumed(courses):
    """Planning assumptions: in-progress courses will be passed (A+), and AP/transfer credit counts as
    meeting any minimum grade (the parser records it as status 'transfer' with no grade)."""
    return [t.model_copy(update={"status": "completed",
                                 "grade": "A+" if t.status in ("in_progress", "transfer") else t.grade})
            for t in courses]

def test_best_attempt_counts_when_the_better_grade_comes_first():
    rule = c.RuleNode(kind="course", course_id="DEMO101", min_grade="C")
    taken = [c.TakenCourse(course_id="DEMO101", grade="B"), c.TakenCourse(course_id="DEMO101", grade="D")]
    assert _status(rule, taken, [_mk_course("DEMO101")]) == "satisfied"


def test_best_attempt_counts_when_the_better_grade_comes_last():
    rule = c.RuleNode(kind="course", course_id="DEMO101", min_grade="C")
    taken = [c.TakenCourse(course_id="DEMO101", grade="D"), c.TakenCourse(course_id="DEMO101", grade="B")]
    assert _status(rule, taken, [_mk_course("DEMO101")]) == "satisfied"


def test_generate_does_not_replan_a_course_when_a_better_attempt_exists():
    rule = c.RuleNode(kind="course", course_id="DEMO101", min_grade="C")
    taken = [c.TakenCourse(course_id="DEMO101", grade="B"), c.TakenCourse(course_id="DEMO101", grade="D")]
    assert _placed(_gen_inline(taken, rule)) == {}

def test_validate_accepts_a_cross_listed_prerequisite():
    c101 = c.Course(course_id="DEMO101", name="DEMO101", dept_id="DEMO", credits_min=3, credits_max=3,
                    prereq_tree=c.PrereqNode.no_prerequisites(), cross_listed_ids=["DEMO111"],
                    semesters_offered=[202608])
    c102 = _chain_course("DEMO102", prereq="DEMO101")
    taken = [c.TakenCourse(course_id="DEMO111", grade="B", credits=3)]   # the cross-listed equivalent
    result = Planner([c101, c102], []).validate(c.StudentProfile(courses=taken),
                                                 _plan_with_credits("DEMO102", 3))
    assert not any(i.code == "PREREQ_UNMET" for i in result.issues)

def test_transfer_credit_without_a_grade_meets_a_minimum_grade_requirement():
    rule = c.RuleNode(kind="course", course_id="DEMO101", min_grade="C")
    taken = [c.TakenCourse(course_id="DEMO101", status="transfer", grade=None, credits=4)]
    assert _status(rule, taken, [_mk_course("DEMO101")]) == "satisfied"


def test_transfer_credit_without_a_grade_satisfies_a_prerequisite():
    courses = [_chain_course("DEMO101"), _chain_course("DEMO102", prereq="DEMO101")]
    taken = [c.TakenCourse(course_id="DEMO101", status="transfer", grade=None, credits=4)]
    plan = _gen_chain(courses, c.RuleNode(kind="course", course_id="DEMO102"), taken, start=202608, grad=202608)
    assert _placed(plan) == {"DEMO102": 202608}
    assert plan.status == "verified"

def _perm_course(cid, prereq, terms=(202701,)):
    tree = c.PrereqNode(kind="all_of", children=[
        c.PrereqNode(kind="course", course_id=prereq, min_grade="C-"),
        c.PrereqNode(kind="other", text="Permission of the DEMO department")])
    return c.Course(course_id=cid, name=cid, dept_id="DEMO", credits_min=3, credits_max=3,
                    prereq_tree=tree, semesters_offered=list(terms))


def test_generate_places_a_course_whose_only_blocker_is_permission():
    courses = [_chain_course("DEMO101"), _perm_course("DEMO301", "DEMO101")]
    plan = _gen_chain(courses, c.RuleNode(kind="course", course_id="DEMO301"),
                      taken=[_took("DEMO101")], start=202701, grad=202701)
    assert _placed(plan) == {"DEMO301": 202701}
    assert any(i.code == "RULE_UNVERIFIED" and i.course_id == "DEMO301" for i in plan.issues)
    assert plan.status == "plausible"

def test_generate_does_not_place_a_permission_course_with_a_missing_prerequisite():
    courses = [_chain_course("DEMO101", terms=()), _perm_course("DEMO301", "DEMO101")]
    plan = _gen_chain(courses, c.RuleNode(kind="course", course_id="DEMO301"), start=202701, grad=202701)
    assert "DEMO301" not in _placed(plan)

_NEED_301 = c.RuleNode(kind="course", course_id="DEMO301")


def _offer_course(cid, terms):
    return c.Course(course_id=cid, name=cid, dept_id="DEMO", credits_min=3, credits_max=3,
                    prereq_tree=c.PrereqNode.no_prerequisites(), semesters_offered=list(terms))

def test_generate_guesses_the_same_season_and_marks_it_unconfirmed():
    plan = _gen_chain([_offer_course("DEMO301", (202608,))], _NEED_301, start=202708, grad=202708)
    pcs = [pc for s in plan.semesters for pc in s.courses]
    assert [(pc.course_id, pc.offering_confirmed) for pc in pcs] == [("DEMO301", False)]
    assert any(i.code == "OFFERING_UNCONFIRMED" for i in plan.issues)
    assert plan.status == "plausible"


def test_generate_waits_for_a_confirmed_term_instead_of_guessing_earlier():
    plan = _gen_chain([_offer_course("DEMO301", (202701,))], _NEED_301, start=202608, grad=202701)
    assert _placed(plan) == {"DEMO301": 202701}
    assert plan.status == "verified"


def test_generate_gives_confirmed_courses_priority_over_guesses():
    courses = [_offer_course("DEMO301", (202708,)), _offer_course("DEMO302", (202608,))]
    rule = c.RuleNode(kind="all_of", children=[c.RuleNode(kind="course", course_id="DEMO301"),
                                               c.RuleNode(kind="course", course_id="DEMO302")])
    req = c.PlanRequest(profile=c.StudentProfile(), start_term=202708, graduation_term=202708,
                        max_credits_per_term=3)
    plan = Planner(courses, [_mk_req(rule)]).generate(req)
    assert _placed(plan) == {"DEMO301": 202708}          # only room for one; the confirmed one wins


def test_generate_places_a_course_with_no_history_as_a_last_resort():
    plan = _gen_chain([_offer_course("DEMO301", ())], _NEED_301, start=202708, grad=202708)
    assert _placed(plan) == {"DEMO301": 202708}
    assert plan.status == "plausible"


def test_generate_skips_courses_without_same_season_history_when_guessing_is_off():
    import pod4_audit_plan.planner as planner_module
    planner_module.PLACE_WITHOUT_SAME_SEASON_HISTORY = False
    try:
        plan = _gen_chain([_offer_course("DEMO301", ())], _NEED_301, start=202708, grad=202708)
    finally:
        planner_module.PLACE_WITHOUT_SAME_SEASON_HISTORY = True
    assert _placed(plan) == {}
    assert plan.status == "invalid"


def test_generate_places_an_unconfirmed_permission_course_as_a_guess():
    plan = _gen("senior", 202708, 202708)                # DEMO420: permission rule, no offering history
    placed = [pc for s in plan.semesters for pc in s.courses]
    assert [(pc.course_id, pc.offering_confirmed) for pc in placed] == [("DEMO420", False)]
    assert any(i.code == "OFFERING_UNCONFIRMED" and i.course_id == "DEMO420" for i in plan.issues)
    assert plan.status == "plausible"

def test_transfer_course_with_a_low_letter_grade_does_not_meet_the_minimum():
    rule = c.RuleNode(kind="course", course_id="DEMO101", min_grade="C")
    taken = [c.TakenCourse(course_id="DEMO101", status="transfer", grade="D", credits=4)]
    assert _status(rule, taken, [_mk_course("DEMO101")]) == "unsatisfied"

def test_generate_guesses_a_later_same_season_once_the_confirmed_term_has_passed():
    # DEMO301 is only confirmed for Fall 2026, but its prerequisite isn't done until after that term
    courses = [_chain_course("DEMO201", terms=(202608, 202701, 202708)),
               _chain_course("DEMO301", prereq="DEMO201", terms=(202608,))]
    plan = _gen_chain(courses, c.RuleNode(kind="course", course_id="DEMO301"), start=202608, grad=202801)
    assert _placed(plan) == {"DEMO201": 202608, "DEMO301": 202708}      # Fall 2027 is the same-season guess
    pc = [p for s in plan.semesters for p in s.courses if p.course_id == "DEMO301"][0]
    assert pc.offering_confirmed is False
    assert plan.status == "plausible"

def test_withdrawn_course_does_not_satisfy_a_requirement():
    rule = c.RuleNode(kind="course", course_id="DEMO101")
    taken = [c.TakenCourse(course_id="DEMO101", grade="W", credits=4)]
    assert _status(rule, taken, [_mk_course("DEMO101")]) == "unsatisfied"


def test_incomplete_and_failed_courses_do_not_satisfy_a_requirement():
    rule = c.RuleNode(kind="course", course_id="DEMO101")
    for grade in ("I", "F"):
        taken = [c.TakenCourse(course_id="DEMO101", grade=grade, credits=4)]
        assert _status(rule, taken, [_mk_course("DEMO101")]) == "unsatisfied", grade


def test_generate_schedules_a_course_the_student_withdrew_from():
    rule = c.RuleNode(kind="course", course_id="DEMO101")
    taken = [c.TakenCourse(course_id="DEMO101", grade="W", credits=4)]
    plan = _gen_inline(taken, rule)
    assert _placed(plan) == {"DEMO101": 202608}
    assert plan.requirement_status["demo-req"] == "satisfied"


def test_a_passing_retake_after_a_withdrawal_counts():
    rule = c.RuleNode(kind="course", course_id="DEMO101", min_grade="C")
    taken = [c.TakenCourse(course_id="DEMO101", grade="W", credits=4),
             c.TakenCourse(course_id="DEMO101", grade="B", credits=4)]
    assert _status(rule, taken, [_mk_course("DEMO101")]) == "satisfied"

def test_generate_prefers_courses_that_have_run_before_for_an_n_of_choice():
    rule = c.RuleNode(kind="n_of", n=1, children=[c.RuleNode(kind="course", course_id="DEMO201"),
                                                  c.RuleNode(kind="course", course_id="DEMO202")])
    courses = [_offer_course("DEMO201", ()), _offer_course("DEMO202", (202608,))]
    plan = _gen_chain(courses, rule, start=202708, grad=202708)
    assert _placed(plan) == {"DEMO202": 202708}