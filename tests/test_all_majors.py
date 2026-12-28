"""What makes the app work beyond CS: rules like "two 400-level STAT courses" (pools), prerequisites that
may be taken in the same term, conditions about the student, the Math major, majors with no rules yet,
and the all-departments download."""
import json
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import contract as c  # noqa: E402
from pod1_data_graph import pull_all  # noqa: E402
from pod1_data_graph.apply_trees import parse_cross_listed  # noqa: E402
from pod1_data_graph.evaluator import PrereqEvaluatorImpl  # noqa: E402
from pod1_data_graph.prereq_parser import parse_prereq  # noqa: E402
from pod3_retrieval.evidence import render_prereq, render_rule  # noqa: E402
from pod3_retrieval.store import CatalogStore  # noqa: E402
from pod4_audit_plan.planner import Planner, _rule_state  # noqa: E402

_store = CatalogStore.default()
PLANNER = Planner(list(_store.courses._courses.values()), list(_store.requirements.values()))


def _course(cid, prereq=None, terms=(202708, 202801), credits=3):
    return c.Course(course_id=cid, name=cid, dept_id=cid[:4], credits_min=credits, credits_max=credits,
                    prereq_tree=parse_prereq(prereq), semesters_offered=list(terms))


def _req(rid, rule, **kw):
    return c.Requirement(requirement_id=rid, name=rid, category="major", program="BIO-major", rule=rule,
                         source_url="https://example.com", verified=True, verified_on="2026-12-01", **kw)


def _pool(**kw):
    return c.RuleNode(kind="pool", **kw)


def _generate(courses, reqs, taken=(), start=202708, grad=202801):
    profile = c.StudentProfile(programs=["BIO-major"],
                               courses=[c.TakenCourse(course_id=x, grade="A", credits=3) for x in taken])
    return Planner(courses, reqs).generate(c.PlanRequest(profile=profile, start_term=start, graduation_term=grad))


def _ids(plan):
    return [pc.course_id for s in plan.semesters for pc in s.courses]


# ---- pools -----------------------------------------------------------------

STAT_400 = _pool(depts=["STAT"], min_level=400, max_level=499, exclude=["STAT464", "STAT498"], n=1, min_grade="C-")


def test_pool_matches_by_department_and_number():
    assert c.pool_matches(STAT_400, "STAT400")
    for cid in ("STAT100", "STAT600", "MATH400", "STAT464", "STAT498A"):
        assert not c.pool_matches(STAT_400, cid), cid
    assert c.pool_matches(_pool(include=["CMSC460"], n=1), "CMSC460")


def test_bad_pools_are_rejected():
    for kw in (dict(n=1), dict(depts=["STAT"], n=1), dict(depts=["STAT"], min_level=400),
               dict(depts=["STAT"], min_level=400, n=1, credits=3), dict(depts=["STAT"], min_level=400, max_level=300, n=1)):
        try:
            _pool(**kw)
        except ValueError:
            continue
        raise AssertionError(f"accepted {kw}")


def test_pool_state_checks_grades_and_counts():
    assert _rule_state(STAT_400, {"STAT400"}, {}, {"STAT400": "B"}) == ("satisfied", {"STAT400"})
    assert _rule_state(STAT_400, {"STAT400"}, {}, {"STAT400": "D"})[0] == "unsatisfied"
    assert _rule_state(STAT_400, {"STAT400"}, {}, {"STAT400": None})[0] == "unverified"
    six = _pool(depts=["BSCI"], min_level=300, credits=6)
    assert _rule_state(six, {"BSCI330"}, {"BSCI330": 4}, {})[0] == "unsatisfied"
    assert _rule_state(six, {"BSCI330", "BSCI331"}, {"BSCI330": 4, "BSCI331": 2}, {})[0] == "satisfied"


def test_pool_never_takes_a_course_another_requirement_names():
    courses = [_course(x) for x in ("BSCI330", "BSCI340", "BSCI350")]
    # The pool is listed first on purpose.
    reqs = [_req("electives", _pool(depts=["BSCI"], min_level=300, n=2)),
            _req("core", c.RuleNode(kind="course", course_id="BSCI330"))]
    plan = _generate(courses, reqs)
    assert sorted(_ids(plan)) == ["BSCI330", "BSCI340", "BSCI350"]
    assert set(plan.requirement_status.values()) == {"satisfied"}


def test_pool_that_cannot_be_filled_is_reported():
    plan = _generate([_course("BSCI330")], [_req("electives", _pool(depts=["BSCI"], min_level=300, n=2))])
    assert plan.status != "verified" and any("enough matching courses" in i.message for i in plan.issues)


def test_pool_renders_as_a_sentence():
    text, others = render_rule(STAT_400)
    assert text == "1 course from STAT numbered 400-499 (not STAT464, STAT498), minimum grade C-" and others == []


# ---- same-term prerequisites and conditions ---------------------------------

def test_concurrent_enrollment_is_parsed_and_checked():
    tree = parse_prereq("BMGT340; must have completed or be concurrently enrolled in BMGT343.")
    assert [(n.course_id, n.concurrent_ok) for n in tree.children] == [("BMGT340", False), ("BMGT343", True)]
    assert "BMGT343 (may be taken at the same time)" in render_prereq(tree)[0]
    ev = PrereqEvaluatorImpl([_course("BMGT347", "BMGT340; must have completed or be concurrently enrolled in BMGT343.")])
    check = lambda s340, s343: ev.check("BMGT347", c.StudentProfile(courses=[
        c.TakenCourse(course_id="BMGT340", status=s340, grade="B" if s340 == "completed" else None),
        c.TakenCourse(course_id="BMGT343", status=s343)])).status
    assert check("completed", "in_progress") == "eligible"
    assert check("in_progress", "in_progress") == "not_eligible"      # BMGT340 has to come first


def test_plan_puts_concurrent_courses_together():
    courses = [_course("CHEM231"), _course("CHEM232", "Must have completed or be concurrently enrolled in CHEM231.")]
    reqs = [_req("lab", c.RuleNode(kind="course", course_id="CHEM232"))]
    plan = _generate(courses, reqs, grad=202708)
    assert sorted(_ids(plan)) == ["CHEM231", "CHEM232"] and plan.status == "verified"


def test_major_restriction_does_not_block_the_major():
    text = "BMGT220; and must be in a major within the BMGT-Robert H. Smith School of Business."
    plan = _generate([_course("BMGT220"), _course("BMGT340", text)],
                     [_req("finance", c.RuleNode(kind="course", course_id="BMGT340"))])
    assert _ids(plan) == ["BMGT220", "BMGT340"]
    assert any("assumes you meet this condition" in i.message for i in plan.issues)


def test_comparable_courses_are_another_way_in_not_a_requirement():
    tree = parse_prereq("STAT400; students who have taken courses with comparable content may contact the department.")
    assert tree.kind == "any_of" and tree.children[0].course_id == "STAT400"
    ev = PrereqEvaluatorImpl([c.Course(course_id="STAT401", name="x", dept_id="STAT", credits_min=3, credits_max=3, prereq_tree=tree)])
    have = c.StudentProfile(courses=[c.TakenCourse(course_id="STAT400", grade="A")])
    assert ev.check("STAT401", have).status == "eligible"
    assert ev.check("STAT401", c.StudentProfile()).status == "not_eligible"


# ---- majors ------------------------------------------------------------------

def _real(programs, taken=()):
    profile = c.StudentProfile(programs=programs, courses=[c.TakenCourse(course_id=x, grade="A", credits=4) for x in taken])
    return PLANNER.generate(c.PlanRequest(profile=profile, start_term=202708, graduation_term=203105))


def test_every_cs_track_plans_a_statistics_course():
    for track in ("general", "machine-learning", "cybersecurity", "data-science", "quantum-information"):
        assert any(x.startswith("STAT4") for x in _ids(_real(["CS-major", f"CS-{track}"]))), track


def test_math_major_plans_from_a_new_freshman():
    for track in ("traditional", "applied", "statistics"):
        plan = _real(["MATH-major", f"MATH-{track}"])
        ids = _ids(plan)
        assert plan.status == "plausible", (track, [i.message for i in plan.issues if i.severity == "error"])
        assert {"MATH140", "MATH141", "MATH240", "MATH241", "MATH310", "MATH410"} <= set(ids), (track, ids)
        assert sum(x[4] == "4" for x in ids) >= 8, (track, ids)


def test_math_plans_meet_their_own_rules():
    """The generated plan satisfies every Math rule code can check, as if the rules were verified."""
    reqs = [r.model_copy(update={"verified": True, "verified_on": "2026-12-28"}) for r in _store.requirements.values()
            if (r.program or "").startswith("MATH")]
    planner = Planner(list(PLANNER.courses.values()), reqs)
    for track in ("traditional", "applied", "statistics"):
        profile = c.StudentProfile(programs=["MATH-major", f"MATH-{track}"])
        plan = planner.generate(c.PlanRequest(profile=profile, start_term=202708, graduation_term=203105))
        assert "unsatisfied" not in plan.requirement_status.values(), (track, plan.requirement_status)


def test_major_without_rules_says_so_instead_of_an_empty_plan():
    plan = _real(["Psychology-major"])
    assert _ids(plan) == [] and plan.status == "invalid"
    assert any(s.gen_eds for s in plan.semesters)          # Gen Eds are the same for every major
    assert "doesn't have the degree requirements for Psychology yet" in plan.issues[0].message


# ---- all-departments download ------------------------------------------------

def _api_rec(cid, term, prereqs=None):
    return {"course_id": cid, "name": cid, "dept_id": cid[:4], "credits": "3", "semester": term,
            "relationships": {"prereqs": prereqs, "additional_info": "Cross-listed with: AMSC460." if cid == "BSCI330" else None}}


def test_download_merges_terms_and_departments_and_survives_a_timeout():
    pages = {"202608": [_api_rec("BSCI330", "202608", "BSCI170."), _api_rec("CHEM231", "202608")],
             "202601": [_api_rec("BSCI330", "202601")]}
    failures = [TimeoutError("slow")]

    def fake(page, per_page, dept, term):
        if failures:
            raise failures.pop()
        return pages[term] if page == 1 else []

    by_dept, skipped = pull_all.download(["202608", "202601"], fetch_page=fake, sleep=lambda s: None)
    assert set(by_dept) == {"BSCI", "CHEM"} and skipped == []
    with tempfile.TemporaryDirectory() as d:
        parsed = pull_all.write_dept("BSCI", pull_all.merge_terms(by_dept["BSCI"]), d)
        pull_all.update_departments(by_dept, d)
        saved = json.loads((pathlib.Path(d) / "courses_BSCI_merged_parsed.json").read_text(encoding="utf-8"))
        assert json.loads((pathlib.Path(d) / "departments.json").read_text())["departments"] == ["BSCI", "CHEM"]
    assert saved == parsed and parsed[0]["semesters_offered"] == [202601, 202608]
    assert parsed[0]["prereq_tree"]["course_id"] == "BSCI170" and parsed[0]["cross_listed_ids"] == ["AMSC460"]


def test_download_gives_up_loudly():
    def broken(*a):
        raise TimeoutError("down")
    try:
        pull_all.download(["202608"], fetch_page=broken, sleep=lambda s: None)
    except TimeoutError:
        return
    raise AssertionError("a failed download must not look like an empty one")


def test_cross_listed_text():
    assert parse_cross_listed({"additional_info": "Cross-listed with: MATH456, ENEE456."}, "CMSC456") == ["MATH456", "ENEE456"]
    assert parse_cross_listed({"additional_info": "Credit only granted for MATH475 or CMSC475."}, "CMSC475") == []


def test_conditions_that_are_not_courses_do_not_block_a_plan():
    for text in ("Must have fulfilled the Academic Writing (FSAW) requirement.", "12 credits in SOCY courses.",
                 "Must have appropriate World Language Placement (WLP) score."):
        plan = _generate([_course("SOCY441", text)], [_req("theory", c.RuleNode(kind="course", course_id="SOCY441"))])
        assert _ids(plan) == ["SOCY441"], text
        assert any("assumes you meet this condition" in i.message for i in plan.issues), text


def test_language_course_plans_the_earlier_course_before_assuming_placement():
    courses = [_course("SPAN103"), _course("SPAN203", "SPAN103; or must have appropriate World Language Placement (WLP) score.")]
    plan = _generate(courses, [_req("language", c.RuleNode(kind="course", course_id="SPAN203"))])
    assert _ids(plan) == ["SPAN103", "SPAN203"]


def test_a_condition_code_cannot_read_is_planned_with_a_warning():
    plan = _generate([_course("DANC319"), _course("DANC448", "DANC319 and audition.")],
                     [_req("company", c.RuleNode(kind="course", course_id="DANC448"))])
    assert _ids(plan) == ["DANC319", "DANC448"]            # never before its real prerequisite
    assert any("condition to check yourself: audition" in i.message for i in plan.issues)
