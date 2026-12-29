from datetime import date

from contract import Course, EligibilityResult, Message, RetrievalResult
import pytest

from pod3_retrieval.advisor import (EMPTY_QUESTION_TEXT, OFF_TOPIC_TEXT, UNAVAILABLE_TEXT,
                                  PodThreeAdvisor)
from pod3_retrieval.ids import RequirementMatcher
from pod3_retrieval.llm import LLMUnavailable

TODAY = date(2026, 10, 23)
CMSC351 = Course(course_id="CMSC351", name="Algorithms", dept_id="CMSC",
                 credits_min=3, credits_max=3,
                 description="A systematic study of algorithms.", fetched_on=date(2026, 10, 1))


class FakeStore:
    def get_course(self, cid):
        return CMSC351 if cid == "CMSC351" else None

    def get_requirement(self, rid):
        return None


class FakeEvaluator:
    def __init__(self):
        self.calls = []

    def check(self, course_id, profile):
        self.calls.append(course_id)
        return EligibilityResult(course_id=course_id, status="eligible")


class FakeRetriever:
    def __init__(self):
        self.calls = []

    def retrieve(self, question, k=5):
        self.calls.append((question, k))
        return RetrievalResult(courses=[CMSC351])


class FakeLLM:
    def __init__(self, reply="CMSC351 is Algorithms [S1].", exc=None):
        self.reply, self.exc, self.calls = reply, exc, []

    def generate(self, system, prompt):
        self.calls.append(prompt)
        if self.exc:
            raise self.exc
        return self.reply


def router_for(route, rewritten=None, reason=None):
    """`route` is one route name or a list of them (the router returns one or two)."""
    calls = []
    routes = [route] if isinstance(route, str) else list(route)

    def router(question, history):
        calls.append((question, history))
        return {"rewritten_query": rewritten or question, "routes": routes, "fallback_reason": reason}
    router.calls = calls
    return router


def make(route, llm=None, **kw):
    router = router_for(route, **kw)
    adv = PodThreeAdvisor(FakeStore(), FakeEvaluator(), FakeRetriever(), llm or FakeLLM(),
                          RequirementMatcher({}), router=router, today=TODAY)
    return adv, router


def test_lookup_answers_with_citation():
    adv, _ = make("lookup")
    ans = adv.answer("what is cmsc 351?")
    assert ans.status == "answered"
    assert ans.citations


def test_question_is_normalized_before_routing_and_history_passed():
    adv, router = make("lookup")
    adv.answer("what is cmsc 351?", history=[Message(role="user", text="hi")])
    question, history = router.calls[0]
    assert "CMSC351" in question
    assert history == [{"role": "user", "text": "hi"}]


def test_check_calls_pod1_evaluator():
    adv, _ = make("check", rewritten="Am I eligible for CMSC351?")
    from contract import StudentProfile
    adv.answer("can i take it?", profile=StudentProfile())
    assert adv.evaluator.calls == ["CMSC351"]


def test_search_uses_rewritten_query():
    adv, _ = make("search", rewritten="courses about algorithms")
    adv.answer("algo classes?")
    assert adv.retriever.calls == [("courses about algorithms", 5)]


def test_off_topic_skips_llm():
    llm = FakeLLM()
    adv, _ = make("off_topic", llm=llm)
    ans = adv.answer("weather tomorrow?")
    assert ans.status == "off_topic" and ans.text == OFF_TOPIC_TEXT
    assert llm.calls == []


def test_answer_llm_outage_becomes_try_again():
    adv, _ = make("lookup", llm=FakeLLM(exc=LLMUnavailable("down")))
    ans = adv.answer("what is CMSC351?")
    assert ans.status == "insufficient_evidence" and ans.text == UNAVAILABLE_TEXT


def test_router_failure_is_not_reported_as_off_topic():
    llm = FakeLLM()
    adv, _ = make("off_topic", llm=llm, reason="Combined rewriting/routing failed")
    ans = adv.answer("what is CMSC351?")
    assert ans.text == UNAVAILABLE_TEXT
    assert llm.calls == []


@pytest.mark.parametrize("question", ["", "   ", "\n\t"])
def test_empty_question_asks_for_a_question_without_routing(question):
    llm = FakeLLM()
    adv, router = make("lookup", llm=llm)
    ans = adv.answer(question)
    assert ans.status == "off_topic" and ans.text == EMPTY_QUESTION_TEXT
    assert router.calls == [] and llm.calls == []


@pytest.mark.parametrize("key", ["LLM_API_KEY", "PINECONE_API_KEY"])
def test_default_raises_when_api_key_missing(monkeypatch, key):
    monkeypatch.setenv("LLM_API_KEY", "x")
    monkeypatch.setenv("PINECONE_API_KEY", "x")
    monkeypatch.delenv(key)
    with pytest.raises(RuntimeError, match=key):
        PodThreeAdvisor.default()


def test_profile_programs_feed_requirement_lookup():
    from contract import StudentProfile
    seen = []

    class SpyStore(FakeStore):
        def get_requirement(self, rid):
            seen.append(rid)
            return None

    adv = PodThreeAdvisor(SpyStore(), FakeEvaluator(), FakeRetriever(), FakeLLM(),
                          RequirementMatcher({"ml-req": "CS ML required courses"},
                                             programs={"ml-req": "CS-machine-learning"}),
                          router=router_for("check", rewritten="What requirements do I still need?"),
                          today=TODAY)
    adv.answer("what do i need?", profile=StudentProfile(programs=["CS-machine-learning"]))
    assert seen == ["ml-req"]


# ---------- multi-route ----------

def test_two_routes_run_both_fetchers_and_one_answer_call():
    from contract import StudentProfile
    llm = FakeLLM(reply="You are eligible [S2]. CMSC351 is Algorithms [S1].")
    adv, _ = make(["check", "search"], llm=llm)
    profile = StudentProfile()
    ans = adv.answer("can I take CMSC351 and what's similar?", profile=profile)
    assert adv.evaluator.calls == ["CMSC351"]
    assert len(adv.retriever.calls) == 1
    assert len(llm.calls) == 1                      # one answer call for both routes
    assert ans.status == "answered"


def test_merged_prompt_has_unique_tags_and_both_route_notes():
    from contract import StudentProfile
    llm = FakeLLM()
    adv, _ = make(["check", "search"], llm=llm)
    adv.answer("can I take CMSC351?", profile=StudentProfile())
    prompt = llm.calls[0]
    tags = [line.split("]")[0] for line in prompt.splitlines() if line.startswith("[S")]
    assert len(tags) == len(set(tags))
    assert tags == [f"[S{i}" for i in range(1, len(tags) + 1)]
    assert "eligibility result" in prompt and "search results" in prompt


def test_off_topic_anywhere_in_routes_is_off_topic():
    llm = FakeLLM()
    adv, _ = make(["off_topic"], llm=llm)
    assert adv.answer("weather?").text == OFF_TOPIC_TEXT
    assert llm.calls == []


def test_number_without_department_asks_instead_of_guessing():
    llm = FakeLLM()
    adv, _ = make("check", llm=llm, rewritten="Can I take CMSC351?")
    ans = adv.answer("can i take 351?")
    assert ans.status == "insufficient_evidence" and "Which department is 351 in?" in ans.text
    assert "CMSC351" not in ans.text         # it goes into history, where it would look like the student said it
    assert llm.calls == [] and adv.evaluator.calls == []


def test_department_given_in_the_follow_up_is_answered():
    adv, _ = make("lookup", rewritten="What is CMSC351?")
    first = adv.answer("what is 351?")
    history = [Message(role="user", text="what is 351?"), Message(role="assistant", text=first.text)]
    assert adv.answer("CMSC", history=history).status == "answered"


def test_a_name_that_fits_many_programs_asks_which_one():
    from pod3_retrieval.advisor import MAX_PROGRAMS, which_program
    answer = which_program([f"Example-{i}-major" for i in range(20)])
    assert answer.status == "insufficient_evidence" and "Which one do you mean?" in answer.text
    assert "20 different programs" in answer.text and "and 5 more" in answer.text and MAX_PROGRAMS >= 2
