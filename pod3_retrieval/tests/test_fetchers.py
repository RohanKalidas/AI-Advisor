from datetime import date
 
from contract import (
    Blocker, Course, EligibilityResult, PrereqNode, Requirement, RetrievalResult,
    RuleNode, StudentProfile, TakenCourse)
from pod3_retrieval.evidence import render_rule, render_prereq
from pod3_retrieval.fetchers import fetch_lookup, fetch_check, fetch_search
from contract import Blocker, PrereqNode
from pod3_retrieval.fetchers import _blocker_phrase, _unmet_phrase


TODAY = date(2026, 10, 23)
 
CMSC351 = Course(course_id="CMSC351", name="Algorithms", dept_id="CMSC",
                 credits_min=3, credits_max=3,
                 description="A systematic study of algorithms.", fetched_on=date(2026, 10, 1))
CORE = Requirement(
    requirement_id="cs-major-core", name="CS Major Core", category="major",
    rule=RuleNode(kind="all_of", children=[
        RuleNode(kind="course", course_id="MATH140"),
        RuleNode(kind="text", text="One STAT4XX course."),
        RuleNode(kind="any_of", children=[
            RuleNode(kind="course", course_id="CMSC131"),
            RuleNode(kind="course", course_id="CMSC133"),
        ]),
        RuleNode(kind="course", course_id="CMSC351"),
    ]),
    source_url="https://undergrad.cs.umd.edu/degree-requirements-cs-major",
    verified=True, verified_on=date(2026, 10, 25),
)


REQ = Requirement(
    requirement_id="CMSC_UPPER_ALGO",
    name="CS Upper-Level Algorithms",
    category="major",
    rule=RuleNode(kind="course", course_id="CMSC351"),
    source_url="https://academiccatalog.umd.edu/undergraduate/",
    verified=True,
    verified_on=TODAY,
)

class FakeStore:
    def __init__(self, courses=(), reqs=()):
        self.c = {x.course_id: x for x in courses}
        self.r = {x.requirement_id: x for x in reqs}
 
    def get_course(self, cid):
        return self.c.get(cid)
 
    def get_requirement(self, rid):
        return self.r.get(rid)
 
 
STORE = FakeStore([CMSC351], [CORE])


# ------------------------- render_rule -----------------------------------

def test_render_rule_pulls_out_text_nodes():
    structured, texts = render_rule(CORE.rule)
    assert structured == "MATH140, one of (CMSC131 or CMSC133), CMSC351"
    assert texts == ["One STAT4XX course."]
 
 
def test_render_rule_single_child_any_of_collapses():
    node = RuleNode(kind="any_of", children=[RuleNode(kind="course", course_id="CMSC131")])
    assert render_rule(node) == ("CMSC131", [])
     
 
def test_render_rule_text_only():
    assert render_rule(RuleNode(kind="text", text="Ask advisor.")) == ("", ["Ask advisor."])


def _c(cid):
    return RuleNode(kind="course", course_id=cid)


def test_render_rule_n_of():
    node = RuleNode(kind="n_of", n=2, children=[_c("CMSC131"), _c("CMSC132"), _c("CMSC216")])
    assert render_rule(node) == ("2 of (CMSC131, CMSC132, CMSC216)", [])


def test_render_rule_credits_of():
    node = RuleNode(kind="credits_of", credits=6, children=[_c("CMSC421"), _c("CMSC422")])
    assert render_rule(node) == ("6 credits from (CMSC421, CMSC422)", [])


def test_render_rule_shows_min_grade():
    node = RuleNode(kind="credits_of", credits=1, children=[
        RuleNode(kind="course", course_id="GEMS102", min_grade="C-"), _c("GEMS103")])
    assert render_rule(node) == ("1 credit from (GEMS102 (min C-), GEMS103)", [])


def test_render_rule_nested_all_of_inside_n_of_is_grouped():
    node = RuleNode(kind="n_of", n=1, children=[
        RuleNode(kind="all_of", children=[_c("MATH140"), _c("MATH141")]), _c("MATH130")])
    assert render_rule(node) == ("1 of (all of (MATH140, MATH141), MATH130)", [])


def test_render_rule_n_of_with_text_child_becomes_unverified_whole():
    # "2 of (CMSC131)" would be wrong, so the whole node goes out as unverified text.
    node = RuleNode(kind="all_of", children=[
        _c("MATH140"),
        RuleNode(kind="n_of", n=2, children=[
            _c("CMSC131"), RuleNode(kind="text", text="an approved elective")]),
    ])
    assert render_rule(node) == ("MATH140", ['2 of (CMSC131, "an approved elective")'])


def test_render_rule_any_of_option_with_text_inside_all_of_falls_back():
    node = RuleNode(kind="any_of", children=[
        RuleNode(kind="all_of", children=[_c("CMSC131"), RuleNode(kind="text", text="a lab")]),
        _c("CMSC133")])
    assert render_rule(node) == ("", ['one of (all of (CMSC131, "a lab") or CMSC133)'])


def test_render_rule_dynamic_ulc_is_unverified_text():
    node = RuleNode(kind="dynamic_ulc", min_credits=12, min_level=300,
                    exclude_depts=["CMSC", "HONR"], equivalent_depts=[["MATH", "STAT"]])
    structured, texts = render_rule(node)
    assert structured == ""
    assert texts == ["at least 12 credits of courses numbered 300 or above, all in a single "
                     "department; courses in CMSC, HONR don't count; MATH/STAT count as one department"]


def test_dynamic_ulc_requirement_gets_unverified_fact():
    from pod3_retrieval.evidence import EvidenceBuilder
    req = Requirement(
        requirement_id="cs-ulc", name="Upper Level Concentration", category="major",
        rule=RuleNode(kind="dynamic_ulc", min_credits=12, min_level=300, exclude_depts=["CMSC"]),
        source_url="https://undergrad.cs.umd.edu/upper-level-concentration",
        verified=True, verified_on=date(2026, 10, 25))
    b = EvidenceBuilder("course_lookup", today=TODAY)
    facts = b.add_requirement(req)
    assert len(facts) == 1 and not facts[0].verified
    assert "at least 12 credits" in facts[0].text


# -------------------------- fetch_lookup: courses ----------------------------------

def test_lookup_course_found():
    ev = fetch_lookup(STORE, course_ids=["CMSC351"], today=TODAY)
    [f] = ev.facts
    assert f.source_id == "CMSC351" and "3 credits" in f.text
 
 
def test_lookup_unparsed_prereqs_warns_not_claims_none():
    ev = fetch_lookup(STORE, course_ids=["CMSC351"], today=TODAY)
    assert "prereqs_unparsed" in [w.code for w in ev.warnings]
 
 
def test_lookup_parsed_prereqs_no_warning():
    parsed = CMSC351.model_copy(update={"prereq_tree": PrereqNode.no_prerequisites()})    
    ev = fetch_lookup(FakeStore([parsed]), course_ids=["CMSC351"], today=TODAY)
    assert ev.warnings == []


def test_lookup_missing_course_is_warning_not_fact():
    ev = fetch_lookup(STORE, course_ids=["CMSC999"], today=TODAY)
    assert ev.is_empty
    assert [w.code for w in ev.warnings] == ["not_found"]


# ---- fetch_lookup: requirements --------------------------------------------

def test_lookup_requirement_splits_verified_and_text():
    ev = fetch_lookup(STORE, requirement_ids=["cs-major-core"], today=TODAY)
    s1, s2 = ev.facts
    assert s1.verified and "one of (CMSC131 or CMSC133)" in s1.text
    assert not s2.verified and "STAT4XX" in s2.text
    assert "requirement_unverified" in [w.code for w in ev.warnings]
 
 
def test_unverified_requirement_marks_everything_unverified():
    unv = CORE.model_copy(update={"verified": False})
    ev = fetch_lookup(FakeStore(reqs=[unv]), requirement_ids=["cs-major-core"], today=TODAY)
    assert all(not f.verified for f in ev.facts)
 
 
def test_requirement_citation_merges_both_facts():
    ev = fetch_lookup(STORE, requirement_ids=["cs-major-core"], today=TODAY)
    [c] = ev.citations_for(["S1", "S2"])
    assert c.source_id == "cs-major-core"
    assert c.source_url == CORE.source_url and c.as_of == date(2026, 10, 25)


def test_mixed_lookup_tags_in_order():
    ev = fetch_lookup(STORE, course_ids=["CMSC351"], requirement_ids=["cs-major-core"], today=TODAY)
    assert [(f.tag, f.source_type) for f in ev.facts] == [
        ("S1", "course"), ("S2", "requirement"), ("S3", "requirement")]


# ----------------------- render_prereq / prereq facts ----------------------------

def course(cid, grade=None):
    return PrereqNode(kind="course", course_id=cid, min_grade=grade)


TREE = PrereqNode(kind="all_of", children=[
    course("CMSC250", "C-"),
    PrereqNode(kind="any_of", children=[course("MATH140"), course("MATH141")]),
    PrereqNode(kind="other", text="Or permission of instructor."),
])


def test_render_prereq_nested_and_or():
    assert render_prereq(TREE) == (
        "CMSC250 (min C-) and (MATH140 or MATH141)", ["Or permission of instructor."])


def test_render_prereq_single_any_of_child_unwrapped():
    node = PrereqNode(kind="any_of", children=[course("CMSC131")])
    assert render_prereq(node) == ("CMSC131", [])


def test_render_prereq_empty_all_of_means_none():
    assert render_prereq(PrereqNode.no_prerequisites()) == ("", [])


def test_lookup_renders_prereqs_verified_and_other():
    c = CMSC351.model_copy(update={"prereq_tree": TREE})
    ev = fetch_lookup(FakeStore([c]), course_ids=["CMSC351"], today=TODAY)
    _, pre, other = ev.facts
    assert pre.verified and "CMSC250 (min C-) and (MATH140 or MATH141)" in pre.text
    assert not other.verified and "permission of instructor" in other.text
    assert [w.code for w in ev.warnings] == ["prereq_unverified"]


def test_lookup_no_prereqs_is_a_fact():
    c = CMSC351.model_copy(update={"prereq_tree": PrereqNode.no_prerequisites()})
    ev = fetch_lookup(FakeStore([c]), course_ids=["CMSC351"], today=TODAY)
    assert "has no prerequisites" in ev.facts[1].text


def test_prereq_citation_detail_merges_with_course():
    c = CMSC351.model_copy(update={"prereq_tree": TREE})
    ev = fetch_lookup(FakeStore([c]), course_ids=["CMSC351"], today=TODAY)
    [cite] = ev.citations_for(["S1", "S2"])
    assert cite.detail == "Algorithms, 3 credits; prereq: CMSC250 (min C-) and (MATH140 or MATH141)"


# -------------------------- fetch_check ----------------------------------

CMSC351_P = CMSC351.model_copy(update={"prereq_tree": TREE})
CHECK_STORE = FakeStore([CMSC351_P])
PROFILE = StudentProfile(courses=[TakenCourse(course_id="CMSC250", status="in_progress")])


class FakeEvaluator:
    def __init__(self, result):
        self.result, self.calls = result, []

    def check(self, course_id, profile):
        self.calls.append(course_id)
        return self.result


def run(result, profile=PROFILE, store=CHECK_STORE, ids=("CMSC351",)):
    return fetch_check(store, FakeEvaluator(result), list(ids), profile, today=TODAY)


def test_check_eligible():
    ev = run(EligibilityResult(course_id="CMSC351", status="eligible"))
    assert "meets the prerequisites" in ev.facts[-1].text
    assert ev.facts[-1].verified


def test_check_not_eligible_lists_blockers_and_in_progress():
    ev = run(EligibilityResult(course_id="CMSC351", status="not_eligible", blockers=[
        Blocker(kind="missing_course", course_id="CMSC250", required_grade="C-"),
        Blocker(kind="grade_too_low", course_id="MATH140", required_grade="C-", actual_grade="D"),
    ]))
    text = ev.facts[-1].text
    assert "Still needed:" in text
    assert "alternatives" not in text
    assert "CMSC250 (min C-) — in progress, doesn't count yet" in text


def test_check_retake_after_failing_says_currently_retaking():
    # Failed attempt outranks the in-progress one, so the evaluator reports grade_too_low.
    profile = StudentProfile(courses=[
        TakenCourse(course_id="CMSC250", status="completed", grade="F"),
        TakenCourse(course_id="CMSC250", status="in_progress"),
    ])
    ev = run(EligibilityResult(course_id="CMSC351", status="not_eligible", blockers=[
        Blocker(kind="grade_too_low", course_id="CMSC250", required_grade="C-", actual_grade="F"),
    ]), profile=profile)
    assert "CMSC250: earned F, needs C- — currently retaking" in ev.facts[-1].text


def test_check_grade_too_low_without_retake_has_no_retaking_note():
    ev = run(EligibilityResult(course_id="CMSC351", status="not_eligible", blockers=[
        Blocker(kind="grade_too_low", course_id="MATH140", required_grade="C-", actual_grade="D"),
    ]))
    assert "retaking" not in ev.facts[-1].text


def test_check_unknown_permission_becomes_unverified_fact():
    ev = run(EligibilityResult(course_id="CMSC351", status="unknown", blockers=[
        Blocker(kind="permission_required", text="Or permission of instructor.")]))
    assert any("could not be fully determined" in f.text for f in ev.facts)
    perm = [f for f in ev.facts if "permission required" in f.text]
    assert perm and not perm[0].verified


def test_check_unknown_unparsed_warns_without_fact():
    raw = CMSC351.model_copy(update={"prereq_tree": None})
    ev = run(EligibilityResult(course_id="CMSC351", status="unknown",
                               blockers=[Blocker(kind="unparsed", text="")]),
             store=FakeStore([raw]))
    assert "prereqs_unparsed" in [w.code for w in ev.warnings]
    assert not any("permission" in f.text for f in ev.facts)


def test_check_without_profile_skips_evaluator():
    evaluator = FakeEvaluator(None)
    ev = fetch_check(CHECK_STORE, evaluator, ["CMSC351"], None, today=TODAY)
    assert evaluator.calls == []
    assert "no_profile" in [w.code for w in ev.warnings]
    assert any("Prerequisites for CMSC351" in f.text for f in ev.facts)


def test_check_missing_course_not_found():
    ev = run(EligibilityResult(course_id="CMSC999", status="eligible"), ids=["CMSC999"])
    assert ev.is_empty and [w.code for w in ev.warnings] == ["not_found"]


def test_check_citation_merges_eligibility_into_course():
    ev = run(EligibilityResult(course_id="CMSC351", status="eligible"))
    [c] = ev.citations_for([f.tag for f in ev.facts])
    assert c.source_id == "CMSC351" and "eligibility: eligible" in c.detail



#-------------------------- fetch_search ----------------------------------

class FakeRetriever:
    def __init__(self, result: RetrievalResult):
        self.result = result
        self.calls: list[tuple[str, int]] = []

    def retrieve(self, question: str, k: int = 5) -> RetrievalResult:
        self.calls.append((question, k))
        return self.result

    
def test_search_turns_records_into_facts_in_order():
    r = FakeRetriever(RetrievalResult(courses=[CMSC351], requirements=[REQ]))
    ev = fetch_search(r, "algorithms courses", today=TODAY)

    assert ev.route == "search"
    ids = [f.source_id for f in ev.facts]
    assert ids[0] == "CMSC351"
    assert REQ.requirement_id in ids
    assert ids.index("CMSC351") < ids.index(REQ.requirement_id)


def test_search_passes_question_and_k():
    r = FakeRetriever(RetrievalResult())
    fetch_search(r, "ml electives", k=3, today=TODAY)
    assert r.calls == [("ml electives", 3)]


def test_search_empty_result_gives_no_facts():
    ev = fetch_search(FakeRetriever(RetrievalResult()), "underwater basket weaving", today=TODAY)
    assert ev.facts == []


def test_search_unparsed_prereqs_still_warns():
    unparsed = CMSC351.model_copy(update={"prereq_tree": None})
    ev = fetch_search(FakeRetriever(RetrievalResult(courses=[unparsed])), "algorithms", today=TODAY)
    assert any(w.code == "prereqs_unparsed" for w in ev.warnings)


def test_search_dedupes_repeated_course():
    r = FakeRetriever(RetrievalResult(courses=[CMSC351, CMSC351]))
    ev = fetch_search(r, "algorithms", today=TODAY)
    tags_for_351 = [f.tag for f in ev.facts if f.source_id == "CMSC351"]
    assert len(tags_for_351) == len(set(tags_for_351))
    assert len(fetch_search(FakeRetriever(RetrievalResult(courses=[CMSC351])), "x", today=TODAY).facts) == len(ev.facts)



# ------ unmet prerequisites/alternatives tests -----------------------------

def course(cid): return PrereqNode(kind="course", course_id=cid)
def all_of(*ch): return PrereqNode(kind="all_of", children=list(ch))
def any_of(*ch): return PrereqNode(kind="any_of", children=list(ch))
def missing(*cids): return {c: Blocker(kind="missing_course", course_id=c) for c in cids}
def ph(by_id, cid): return _blocker_phrase(by_id[cid], set())


def test_unmet_required_plus_alternatives():
    tree = all_of(course("CMSC216"), any_of(course("CMSC131"), course("CMSC133")))
    by_id = missing("CMSC216", "CMSC131", "CMSC133")
    assert _unmet_phrase(tree, by_id, set()) == (
        f"{ph(by_id, 'CMSC216')} and one of {ph(by_id, 'CMSC131')} or {ph(by_id, 'CMSC133')}")


def test_satisfied_alternative_drops_out():
    # CMSC131 taken -> Pod 1 returns no blockers for the any_of
    tree = all_of(course("CMSC216"), any_of(course("CMSC131"), course("CMSC133")))
    by_id = missing("CMSC216")
    assert _unmet_phrase(tree, by_id, set()) == ph(by_id, "CMSC216")


def test_and_group_inside_or_gets_parentheses():
    tree = any_of(all_of(course("CMSC131"), course("CMSC132")), course("CMSC133"))
    by_id = missing("CMSC131", "CMSC132", "CMSC133")
    assert _unmet_phrase(tree, by_id, set()) == (
        f"one of ({ph(by_id, 'CMSC131')} and {ph(by_id, 'CMSC132')}) or {ph(by_id, 'CMSC133')}")


def test_partly_done_and_group_inside_or():
    # CMSC131 taken: the AND group only needs CMSC132, so no parentheses
    tree = any_of(all_of(course("CMSC131"), course("CMSC132")), course("CMSC133"))
    by_id = missing("CMSC132", "CMSC133")
    assert _unmet_phrase(tree, by_id, set()) == (
        f"one of {ph(by_id, 'CMSC132')} or {ph(by_id, 'CMSC133')}")

def test_check_includes_requirement_facts():
    store = FakeStore([CMSC351_P], [CORE])
    ev = fetch_check(store, FakeEvaluator(EligibilityResult(course_id="CMSC351", status="eligible")),
                     [], PROFILE, today=TODAY, requirement_ids=["cs-major-core", "made-up"])
    assert any("CS Major Core" in f.text for f in ev.facts)
    assert ("not_found", "made-up") in [(w.code, w.source_id) for w in ev.warnings]


def test_unmet_phrase_names_the_permission_alternative():
    tree = PrereqNode(kind="any_of", children=[
        PrereqNode(kind="all_of", children=[
            PrereqNode(kind="course", course_id="CMSC330", min_grade="C-"),
            PrereqNode(kind="course", course_id="CMSC351", min_grade="C-")]),
        PrereqNode(kind="other", text="permission of instructor")])
    by_id = {cid: Blocker(kind="missing_course", course_id=cid, required_grade="C-")
             for cid in ("CMSC330", "CMSC351")}
    assert _unmet_phrase(tree, by_id, set()) == (
        "one of (CMSC330 (min C-) and CMSC351 (min C-)) or permission of instructor")
