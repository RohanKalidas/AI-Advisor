from datetime import date
 
import pytest
 
from contract import Answer, Citation, Course, Requirement, RuleNode
from pod3_retrieval.evidence import EvidenceBuilder, credits_label


# Rough test case - adjust accordingly
TODAY = date(2026, 10, 23)    
CMSC351 = Course(course_id="CMSC351", name="Algorithms", dept_id="CMSC",
                 credits_min=3, credits_max=3,
                 description="A systematic study of algorithms.", fetched_on=date(2026, 10, 1))
CMSC216 = Course(course_id="CMSC216", name="Intro to Computer Systems", dept_id="CMSC",
                 credits_min=4, credits_max=4,
                 fetched_on=date(2026, 10, 1))
CORE = Requirement(requirement_id="cs-major-core", name="CS Major Core", category="major",
                   rule=RuleNode(kind="all_of", children=[
                       RuleNode(kind="course", course_id="MATH140"),
                       RuleNode(kind="course", course_id="MATH141"),
                       RuleNode(kind="text", text="One STAT4XX (3 cr) and one MATH/STAT (3-4 cr) course, "
                                                  "each with a MATH141 prerequisite and not cross-listed with CMSC."),
                       RuleNode(kind="any_of", children=[
                           RuleNode(kind="course", course_id="CMSC131"),
                           RuleNode(kind="course", course_id="CMSC133"),
                       ]),
                       RuleNode(kind="course", course_id="CMSC132"),
                       RuleNode(kind="course", course_id="CMSC216"),
                       RuleNode(kind="course", course_id="CMSC250"),
                       RuleNode(kind="course", course_id="CMSC330"),
                       RuleNode(kind="course", course_id="CMSC351"),
                   ]),
                   source_url="https://undergrad.cs.umd.edu/degree-requirements-cs-major",
                   verified=True, verified_on=date(2026, 10, 25))
 
 
def builder():
    return EvidenceBuilder("course_lookup", today=TODAY)


# -------------------------------- Tagging tests -------------------------------

def test_tags_are_sequential():
    b = builder()
    b.add_course(CMSC351)
    b.add_course(CMSC216)
    assert [f.tag for f in b.build().facts] == ["S1", "S2"]


def test_duplicate_fact_gets_one_tag():
    b = builder()
    assert b.add_course(CMSC351) is not None
    assert b.add_course(CMSC351) is None
    assert len(b.build().facts) == 1


def test_prompt_block_marks_unverified_and_lists_warnings():
    b = builder()
    b.add_requirement_fact(CORE, "Take one upper-level elective.", verified=False)
    block = b.build().to_prompt_block()
    assert "[S1] (UNVERIFIED catalog text)" in block
    assert "WARNINGS:" in block


def test_empty_prompt_block():
    assert "(none)" in builder().build().to_prompt_block()


# -------------------------------- citations -----------------------------------

def test_citation_copies_record_fields_not_model_output():
    b = builder()
    b.add_requirement_fact(CORE, "Requires CMSC351.", "includes CMSC351")
    [c] = b.build().citations_for(["S1"])
    assert (c.source_type, c.source_id) == ("requirement", "cs-major-core")
    assert c.source_url == CORE.source_url
    assert c.as_of == CORE.verified_on
    assert c.detail == "includes CMSC351"
 
 
def test_course_citation_has_no_url_yet():
    b = builder()
    b.add_course(CMSC351)
    [c] = b.build().citations_for(["S1"])
    assert c.source_url is None and c.as_of == date(2026, 10, 1)


def test_unknown_tags_dropped():
    b = builder()
    b.add_course(CMSC351)
    cites = b.build().citations_for(["S1", "S9", "banana"])
    assert [c.source_id for c in cites] == ["CMSC351"]
 
 
def test_same_record_merges_into_one_citation():
    b = builder()
    b.add_course(CMSC351)
    b.add_course_fact(CMSC351, "Prereq: CMSC216 and CMSC250.", "prereq: CMSC216, CMSC250")
    [c] = b.build().citations_for(["S1", "S2", "S1"])
    assert c.detail == "Algorithms, 3 credits; prereq: CMSC216, CMSC250"
 
 
def test_citations_satisfy_answer_schema():
    b = builder()
    b.add_course(CMSC351)
    Answer(text="ok", citations=b.build().citations_for(["S1"]))  # must not raise
    with pytest.raises(ValueError):
        Answer(text="ok", citations=b.build().citations_for(["S7"]))


# ------------------------------- warnings -----------------------------------

def test_stale_record_warns():
    old = CMSC351.model_copy(update={"fetched_on": date(2025, 1, 1)})
    b = builder()
    b.add_course(old)
    assert [w.code for w in b.build().warnings] == ["stale_data"]
 
 
def test_fresh_record_no_warning():
    b = builder()
    b.add_course(CMSC351)
    assert b.build().warnings == []
 
 
def test_warning_deduplicated():
    b = builder()
    b.add_requirement_fact(CORE, "Rule A", verified=False)
    b.add_requirement_fact(CORE, "Rule B", verified=False)
    assert len(b.build().warnings) == 1


def test_credits_label():
    assert credits_label(CMSC351) == "3 credits"
    assert credits_label(CMSC351.model_copy(update={"credits_max": 4.0})) == "3-4 credits"
    assert credits_label(CMSC351.model_copy(update={"credits_min": 1.0, "credits_max": 1.0})) == "1 credit"
    assert credits_label(CMSC351.model_copy(update={"credits_min": 0.0, "credits_max": 0.0})) == "0 credits"