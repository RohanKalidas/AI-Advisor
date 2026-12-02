"""
KNOWN LIMITATION:
If the model cites one real tag and also writes an uncited sentence, 
the answer still passes with that one citation. The prompt rules make 
this unlikely, but catching it reliably would mean checking every 
sentence for a tag, which may reject good answers.
"""


from datetime import date
import pytest
from contract import Course
from pod3_retrieval.answer import (
    dept_permission_caveat, INSUFFICIENT_TEXT, MAX_ANSWER_CHARS, UNVERIFIED_CAVEAT, assemble, generate_answer, parse_tags, strip_tags,
)
from pod3_retrieval.evidence import EvidenceBuilder
from pod3_retrieval.llm import LLMUnavailable
from pod3_retrieval.prompt import INSUFFICIENT_MARKER


TODAY = date(2026, 10, 23)
CMSC351 = Course(course_id="CMSC351", name="Algorithms", dept_id="CMSC",
                 credits_min=3, credits_max=3,
                 description="A systematic study of algorithms.", fetched_on=date(2026, 10, 1))


class FakeLLM:
    def __init__(self, reply="", exc=None):
        self.reply, self.exc, self.calls = reply, exc, []

    def generate(self, system, prompt):
        self.calls.append((system, prompt))
        if self.exc:
            raise self.exc
        return self.reply


def ev():
    b = EvidenceBuilder("lookup", today=TODAY)
    b.add_course(CMSC351)
    b.add_course_fact(CMSC351, "CMSC351 has no prerequisites.", "no prereqs")
    return b.build()



# ---- parsing / stripping ------------------------------------------------------

def test_parse_tags_handles_case_lists_and_dupes():
    assert parse_tags("A [s1]. B [S2, S1]. C [S3; s2].") == ["S1", "S2", "S3"]


def test_strip_tags_cleans_punctuation():
    assert strip_tags("It is 3 credits [S1]. No prereqs [S1][S2].") == \
        "It is 3 credits. No prereqs."


def test_strip_tags_removes_warnings_tag():
    raw = "Eligibility can't be checked [WARNINGS]. Prereqs are CMSC250 [S2][warning]."
    assert strip_tags(raw) == "Eligibility can't be checked. Prereqs are CMSC250."


# ---- assembly ------------------------------------------------------------------

def test_answered_has_citations_and_no_tags():
    a = assemble("CMSC351 is 3 credits [S1].", ev())
    assert a.status == "answered"
    assert a.text == "CMSC351 is 3 credits."
    assert [c.source_id for c in a.citations] == ["CMSC351"]


def test_two_facts_same_course_merge_into_one_citation():
    a = assemble("3 credits [S1]. No prereqs [S2].", ev())
    assert len(a.citations) == 1


def test_only_invented_tags_is_insufficient():
    a = assemble("CMSC351 is taught by Dr. X [S9].", ev())
    assert a.status == "insufficient_evidence" and a.citations == []


def test_uncited_answer_is_insufficient():
    assert assemble("CMSC351 is 3 credits.", ev()).status == "insufficient_evidence"


def test_marker_is_insufficient():
    assert assemble(INSUFFICIENT_MARKER, ev()).status == "insufficient_evidence"


def test_marker_with_text_but_no_tags_is_insufficient():
    assert assemble(f"{INSUFFICIENT_MARKER} sorry.", ev()).status == "insufficient_evidence"


def test_stray_marker_in_cited_answer_is_dropped():
    a = assemble(f"CMSC351 is 3 credits [S1]. {INSUFFICIENT_MARKER}", ev())
    assert a.status == "answered" and a.citations
    assert INSUFFICIENT_MARKER not in a.text


@pytest.mark.parametrize("reply", [
    "The facts don't include who teaches CMSC351 [S1].",
    "The provided facts do not mention the instructor [S1]. They also don't say the room [S1].",
    "Unfortunately, the facts don't cover the schedule [S1].",
    "There is no information about the instructor [S2].",
    "The information provided does not specify a section [S1].",
    "None of the facts mention the instructor [S1].",
])
def test_reply_that_only_states_gaps_is_insufficient_even_with_tags(reply):
    a = assemble(reply, ev())
    assert a.status == "insufficient_evidence" and a.citations == []


def test_partial_answer_with_gap_sentence_is_answered():
    a = assemble("CMSC351 is 3 credits [S1]. The facts don't include who teaches it.", ev())
    assert a.status == "answered"
    assert "3 credits" in a.text


def test_answer_with_negation_about_course_is_not_a_gap():
    # "doesn't" about the course itself is a real answer, not a statement about the facts
    a = assemble("CMSC351 doesn't have any prerequisites [S2].", ev())
    assert a.status == "answered"


def test_pronoun_gap_sentence_alone_is_an_answer():
    # "It" here is the course, not the facts, so it must not be read as an abstention
    a = assemble("It doesn't include a lab [S1].", ev())
    assert a.status == "answered"


def test_empty_reply_is_insufficient():
    assert assemble("   ", ev()).status == "insufficient_evidence"


def test_long_answer_truncated():
    long = ("This is a sentence about CMSC351. " * 200) + "[S1]"
    a = assemble(long, ev())
    assert a.status == "answered" and len(a.text) <= MAX_ANSWER_CHARS


# ---- generate_answer -----------------------------------------------------------

def test_empty_evidence_skips_llm_and_reports_not_found():
    b = EvidenceBuilder("lookup", today=TODAY)
    b.warn("not_found", "No course record found for CMSC999.", "CMSC999")
    llm = FakeLLM("should not be called [S1]")
    a = generate_answer("What is CMSC999?", b.build(), llm)
    assert llm.calls == []
    assert a.status == "insufficient_evidence"
    assert a.text.startswith(INSUFFICIENT_TEXT) and "CMSC999" in a.text


def test_generate_answer_end_to_end():
    llm = FakeLLM("CMSC351 is 3 credits [S1].")
    a = generate_answer("How many credits is CMSC351?", ev(), llm)
    assert a.status == "answered" and a.citations
    assert "How many credits is CMSC351?" in llm.calls[0][1]


def test_llm_unavailable_propagates():
    with pytest.raises(LLMUnavailable):
        generate_answer("q", ev(), FakeLLM(exc=LLMUnavailable("429")))

# ---- privacy: prompts and questions are never logged (README rule) -----------------

SECRET_Q = "SECRET-QUESTION-8431 am I eligible for CMSC351?"


@pytest.mark.parametrize("llm", [
    FakeLLM("CMSC351 is 3 credits [S1]."),            # answered
    FakeLLM("no citations here"),                       # insufficient_evidence
    FakeLLM(exc=LLMUnavailable("down")),                # error path
])
def test_pipeline_never_logs_or_prints_question_or_prompt(llm, caplog, capsys):
    import logging
    caplog.set_level(logging.DEBUG)   # root logger, every level
    try:
        generate_answer(SECRET_Q, ev(), llm)
    except LLMUnavailable:
        pass
    out = capsys.readouterr()
    assert caplog.records == []
    assert "SECRET-QUESTION-8431" not in out.out + out.err


# ---- caveats code adds so the prompt doesn't have to ask for them ----------

RESTRICTION = "Permission of CMSC department."


def check_ev(eligibility=True, restriction=True, unverified_prereq=False):
    b = EvidenceBuilder("check", today=TODAY)
    b.add_course(CMSC351)                                                     # S1
    if eligibility:
        b.add_course_fact(CMSC351, "Eligibility check (computed by code): the student "
                          "meets the prerequisites for CMSC351.", "eligibility: eligible",
                          kind="eligibility")
    if restriction:
        b.add_course_fact(CMSC351, f"CMSC351 restriction (RESTRICTION NOTE, not checked "
                          f"by code): {RESTRICTION}", RESTRICTION, verified=False,
                          kind="restriction")
    if unverified_prereq:
        b.add_course_fact(CMSC351, "CMSC351 prerequisite (catalog text): junior standing",
                          "junior standing", verified=False)
    return b.build()


def tag_of(evidence, kind):
    return next(f.tag for f in evidence.facts if f.kind == kind)


def test_uncited_restriction_is_appended_when_eligibility_present():
    e = check_ev()
    a = assemble(f"You meet the prerequisites. [{tag_of(e, 'eligibility')}]", e)
    assert a.status == "answered"
    assert f'CMSC351 also lists a restriction that wasn\'t checked: "{RESTRICTION}"' in a.text


def test_cited_dept_permission_gets_short_line_not_generic_caveat():
    e = check_ev()
    a = assemble(f"You meet the prerequisites [{tag_of(e, 'eligibility')}], but it needs "
                 f"department permission. [{tag_of(e, 'restriction')}]", e)
    assert "also lists a restriction" not in a.text
    assert "CMSC351 also requires department permission." in a.text
    assert UNVERIFIED_CAVEAT not in a.text


@pytest.mark.parametrize("text", [
    "Permission of CMSC department.",
    "Or permission of the department.",
    "Departmental permission required.",
])
def test_dept_permission_prereq_only_gets_short_line(text):
    b = EvidenceBuilder("lookup", today=TODAY)
    b.add_course(CMSC351)
    b.add_course_fact(CMSC351, f"CMSC351 prerequisite (catalog text): {text}", text,
                      verified=False)
    a = assemble("CMSC351 needs department permission. [S2]", b.build())
    assert a.text.endswith("CMSC351 also requires department permission.")
    assert UNVERIFIED_CAVEAT not in a.text


def test_dept_permission_caveat_names_each_course_once():
    assert dept_permission_caveat(["CMSC351", "CMSC351"]) == \
        "CMSC351 also requires department permission."
    assert dept_permission_caveat(["CMSC351", "CMSC420"]) == \
        "CMSC351 and CMSC420 also require department permission."
    assert dept_permission_caveat(["CMSC351", "CMSC420", "MATH410"]) == \
        "CMSC351, CMSC420, and MATH410 also require department permission."


def test_dept_permission_plus_other_unverified_keeps_generic_caveat():
    e = check_ev(eligibility=False, unverified_prereq=True)
    a = assemble("It needs department permission [S2] and junior standing. [S3]", e)
    assert UNVERIFIED_CAVEAT in a.text
    assert "also requires department permission" not in a.text


def test_instructor_permission_keeps_generic_caveat():
    b = EvidenceBuilder("lookup", today=TODAY)
    b.add_course(CMSC351)
    b.add_course_fact(CMSC351, "CMSC351 prerequisite (catalog text): Or permission of "
                      "instructor.", "Or permission of instructor.", verified=False)
    a = assemble("It needs instructor permission. [S2]", b.build())
    assert UNVERIFIED_CAVEAT in a.text


def test_no_restriction_caveat_without_eligibility_fact():
    e = check_ev(eligibility=False)
    a = assemble("CMSC351 is Algorithms. [S1]", e)
    assert "also lists a restriction" not in a.text


def test_unverified_caveat_only_when_unverified_fact_cited():
    e = check_ev(eligibility=False, restriction=False, unverified_prereq=True)
    assert UNVERIFIED_CAVEAT not in assemble("CMSC351 is Algorithms. [S1]", e).text
    assert UNVERIFIED_CAVEAT in assemble("It needs junior standing. [S2]", e).text


def test_strip_tags_removes_urls():
    out = strip_tags("See https://app.testudo.umd.edu/soc/CMSC351. It is 3 credits. [S1]")
    assert "http" not in out and "It is 3 credits." in out
