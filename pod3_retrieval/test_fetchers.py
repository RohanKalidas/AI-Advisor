from datetime import date
 
from contract import Course, Requirement, RuleNode, PrereqNode
from evidence import render_rule, render_prereq
from fetchers import fetch_lookup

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
    node = RuleNode(kind="any_of", children=[RuleNode(kind="course", course_id="X1")])
    assert render_rule(node) == ("X1", [])
 
 
def test_render_rule_text_only():
    assert render_rule(RuleNode(kind="text", text="Ask advisor.")) == ("", ["Ask advisor."])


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