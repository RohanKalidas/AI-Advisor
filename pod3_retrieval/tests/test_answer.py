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
    INSUFFICIENT_TEXT, MAX_ANSWER_CHARS, assemble, generate_answer, parse_tags, strip_tags,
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
