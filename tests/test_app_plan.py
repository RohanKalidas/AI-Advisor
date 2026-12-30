"""Plan generation through the app: /plan/generate, /courses/{id}, planning questions in /ask,
and AP/transfer credit meeting minimum grades in eligibility checks.

Runs in ADVISOR_FAKE mode, so no API keys are needed (the planner only uses local data).
"""
import os
import pathlib
import sys
from datetime import date

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["ADVISOR_FAKE"] = "1"

from fastapi.testclient import TestClient  # noqa: E402

import app.main as m  # noqa: E402
import contract as c  # noqa: E402
from pod1_data_graph.evaluator import PrereqEvaluatorImpl  # noqa: E402

ML = ["CS-major", "CS-machine-learning"]


def _profile(*courses):
    return c.StudentProfile(programs=ML, courses=[
        c.TakenCourse(course_id=cid, grade="A", credits=3) for cid in courses])


SOPHOMORE = _profile("CMSC131", "CMSC132", "CMSC216", "CMSC250", "MATH140", "MATH141")


def test_planning_questions_are_detected():
    assert m.is_planning_question("What should I take next semester?")
    assert m.is_planning_question("what classes should i take")
    assert m.is_planning_question("Can you plan my next semester?")


def test_questions_naming_a_course_stay_with_the_advisor():
    assert not m.is_planning_question("Can I take CMSC421 next semester?")
    assert not m.is_planning_question("What are the prerequisites for MATH240?")


def test_next_term():
    assert m.next_term(date(2026, 12, 2)) == 202701   # fall semester -> next spring
    assert m.next_term(date(2027, 3, 1)) == 202708    # spring semester -> this fall
    assert m.next_term(date(2027, 8, 20)) == 202801


def test_default_plan_request_fixes_a_past_graduation_term():
    p = SOPHOMORE.model_copy(update={"target_graduation_term": 202601})
    req = m.default_plan_request(p, today=date(2026, 12, 2))
    assert req.start_term == 202701 and req.effective_graduation_term == 203001


def test_generate_endpoint_returns_a_plan():
    with TestClient(m.app) as client:
        r = client.post("/plan/generate", json={
            "profile": SOPHOMORE.model_dump(mode="json"), "start_term": 202701, "graduation_term": 202812})
        assert r.status_code == 200
        plan = r.json()
        placed = [pc["course_id"] for s in plan["semesters"] for pc in s["courses"]]
        assert placed and "CMSC330" in placed
        assert plan["status"] in ("verified", "plausible", "invalid")


def test_generate_endpoint_rejects_graduation_before_start():
    with TestClient(m.app) as client:
        r = client.post("/plan/generate", json={
            "profile": SOPHOMORE.model_dump(mode="json"), "start_term": 202701, "graduation_term": 202608})
        assert r.status_code == 422


def test_course_lookup():
    with TestClient(m.app) as client:
        assert client.get("/courses/CMSC421").json()["course_id"] == "CMSC421"
        assert client.get("/courses/cmsc421").status_code == 200
        assert client.get("/courses/XXXX999").status_code == 404


def test_planning_question_with_audit_is_answered_by_the_planner():
    with TestClient(m.app) as client:
        r = client.post("/ask", json={"question": "What should I take next semester?",
                                      "profile": SOPHOMORE.model_dump(mode="json")}).json()
        assert r["status"] == "answered"
        assert r["citations"]
        assert "suggest" in r["text"]
        assert len(r["text"]) <= c.MAX_HISTORY_CHARS


def test_planning_question_without_audit_asks_for_one():
    with TestClient(m.app) as client:
        r = client.post("/ask", json={"question": "What should I take next semester?"}).json()
        assert r["status"] == "insufficient_evidence"
        assert "audit" in r["text"].lower()


def _ev():
    from pod3_retrieval.courses import load_catalog_courses
    return PrereqEvaluatorImpl(load_catalog_courses())


def test_ap_credit_meets_a_minimum_grade_prerequisite():
    ev = _ev()
    ap = c.StudentProfile(courses=[c.TakenCourse(course_id="MATH140", status="transfer", grade=None)])
    assert ev.check("MATH141", ap).status == "eligible"


def test_transfer_with_a_low_letter_grade_still_fails():
    ev = _ev()
    low = c.StudentProfile(courses=[c.TakenCourse(course_id="MATH140", status="transfer", grade="D")])
    assert ev.check("MATH141", low).status == "not_eligible"


def _plan_for(track, graduation_term=202808):
    profile = c.StudentProfile(programs=["CS-major", track], courses=[
        c.TakenCourse(course_id=cid, grade="A", credits=3)
        for cid in ("CMSC131", "CMSC132", "CMSC216", "CMSC250", "MATH140", "MATH141", "MATH240", "MATH241", "STAT400")])
    with TestClient(m.app) as client:
        return client.post("/plan/generate", json={
            "profile": profile.model_dump(), "start_term": 202701, "graduation_term": graduation_term,
            "max_credits_per_term": 15}).json()


def _planned(plan):
    return [pc["course_id"] for s in plan["semesters"] for pc in s["courses"]]


def test_ml_plan_covers_every_ml_requirement():
    plan = _plan_for("CS-machine-learning")
    ids = _planned(plan)
    upper = [cid for cid in ids if cid[4] == "4"]
    assert {"CMSC320", "CMSC421", "CMSC422"} <= set(ids)
    assert len(upper) >= 6               # 421, 422, 2 track choices, 2 electives that also cover 2 more areas
    assert plan["status"] != "invalid"
    assert all(s["courses"] and sum(pc["credits"] for pc in s["courses"]) <= 15 for s in plan["semesters"])


def test_two_more_areas_picks_two_different_areas():
    with TestClient(m.app):
        planner = m.app.state.planner
        rule = next(r for r in planner.requirements if r.requirement_id == "cs-machine-learning-two-more-areas")
        ids = set(_planned(_plan_for("CS-machine-learning")))
        areas = [g for g in rule.rule.children if ids & {ch.course_id for ch in g.children}]
        assert len(areas) >= 2


def test_general_track_plan_is_not_invalid():
    assert _plan_for("CS-general")["status"] != "invalid"


def test_permission_route_waits_for_the_course_prerequisites():
    plan = _plan_for("CS-machine-learning")
    first = plan["semesters"][0]
    # CMSC416 is "CMSC330 and CMSC351, or permission": never in the same term as 330/351
    assert "CMSC416" not in [pc["course_id"] for pc in first["courses"]]


def _cs_per_term(plan):
    return [sum(pc["course_id"].startswith("CMSC") for pc in s["courses"]) for s in plan["semesters"]]


def test_two_cs_courses_a_term_when_there_is_time():
    plan = _plan_for("CS-machine-learning", graduation_term=203001)
    assert max(_cs_per_term(plan)) == 2
    assert plan["status"] != "invalid"


def test_more_cs_courses_only_when_needed_to_graduate_on_time():
    # 10 CMSC courses in 4 terms: two terms need a third course, none needs a fourth
    plan = _plan_for("CS-machine-learning", graduation_term=202808)
    per_term = _cs_per_term(plan)
    assert max(per_term) == 3
    assert sum(n > 2 for n in per_term) <= 2


def test_honors_course_counts_as_the_regular_course():
    profile = c.StudentProfile(programs=ML, courses=[
        c.TakenCourse(course_id="MATH140", status="transfer", credits=4),
        c.TakenCourse(course_id="MATH141H", grade="A", credits=4)])
    with TestClient(m.app) as client:
        evaluator = PrereqEvaluatorImpl(list(m.app.state.planner.courses.values()))
        assert evaluator.check("MATH241", profile).status == "eligible"
        plan = client.post("/plan/generate", json={
            "profile": profile.model_dump(), "start_term": 202701, "graduation_term": 203001}).json()
        assert "MATH141" not in _planned(plan)


def test_no_credit_ap_row_is_not_reported_as_unreadable():
    from pod4_audit_plan.uachieve_parser import parse_uachieve
    text = ("Prepared On 11/11/2026 Program Code 0701F Catalog Year Fall 2025\nuAchieve\n"
            "Fa25 CMSC131 4.00 A OBJECT-ORIENTED PROG I\n"
            "Sp24 XCHEM CHEM2 0.00 TNC tna CHEMISTRY/SCR 2\n")
    profile = parse_uachieve(text)
    assert not any("unrecognized format" in u for u in profile.unreadable)
    assert [t.course_id for t in profile.courses] == ["CMSC131"]


def test_gen_ed_questions_are_detected():
    for q in ("what gen eds do i take", "Which gen eds do I still need?", "what gen ed classes should I take", "what general education requirements do I have left"):
        assert m.is_gen_ed_question(q), q
    for q in ("What gen eds does MATH140 cover?", "Which courses count as humanities gen eds?", "What are the gen ed requirements?"):
        assert not m.is_gen_ed_question(q), q


def test_gen_ed_question_with_an_audit_lists_only_what_is_left():
    profile = _profile("ENGL101", "MATH140", "COMM107").model_dump(mode="json")
    with TestClient(m.app) as client:
        a = client.post("/ask", json={"question": "what gen eds do i take", "profile": profile}).json()
        no_audit = client.post("/ask", json={"question": "what gen eds do i take"}).json()
    assert a["status"] == "answered" and a["citations"]
    assert "Humanities" in a["text"] and "Professional Writing" in a["text"]
    for done in ("Academic Writing", "Oral Communication", "Analytic Reasoning"):
        assert done not in a["text"]
    assert "Going by the courses in your audit" not in no_audit["text"]      # goes to the advisor


def test_minors_endpoint_lists_minors_with_rules():
    with TestClient(m.app) as client:
        minors = client.get("/minors").json()
        have = {r.program for r in m.app.state.planner.requirements}
    assert len(minors) >= 125 and {x["program"] for x in minors} <= have
    names = [x["name"] for x in minors]
    assert len(set(names)) == len(names) and "Statistics" in names and not [n for n in names if n.startswith("Minor")]


def test_what_do_i_still_need_is_a_progress_question():
    from app.main import is_progress_question
    for q in ("what do i still need for my major?", "What classes do I have left?", "am I on track to graduate?", "how close am i to finishing"):
        assert is_progress_question(q), q
    for q in ("what do i need to major in biology", "what gen eds do i still need", "do i still need CMSC351?", "what should i take next semester"):
        assert not is_progress_question(q), q


def test_progress_groups_the_parts_an_advisor_checks():
    import app.main as m
    courses = [{"course_id": x, "status": "completed", "grade": "A", "credits": 4} for x in ("CMSC131", "CMSC132", "MATH140", "MATH141", "STAT400")]
    with TestClient(m.app) as client:
        text = client.post("/ask", json={"question": "what do i still need for my major?",
                                         "profile": {"programs": ["CS-major", "CS-machine-learning"], "courses": courses}}).json()["text"]
    assert "Still open:" in text and text.count("Upper Level Concentration") == 1
    assert "CS upper level statistics: STAT400" in text
