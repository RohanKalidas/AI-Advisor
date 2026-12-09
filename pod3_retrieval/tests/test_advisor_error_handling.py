from datetime import date

from contract import Course, RetrievalResult
from pod3_retrieval.advisor import PodThreeAdvisor, UNAVAILABLE_TEXT
from pod3_retrieval.ids import RequirementMatcher


TODAY = date(2026, 10, 23)

CMSC351 = Course(
    course_id="CMSC351",
    name="Algorithms",
    dept_id="CMSC",
    credits_min=3,
    credits_max=3,
    description="A systematic study of algorithms.",
)


class FakeStore:
    def get_course(self, course_id):
        return CMSC351 if course_id == "CMSC351" else None

    def get_requirement(self, requirement_id):
        return None


class FailingStore(FakeStore):
    def get_course(self, course_id):
        raise RuntimeError("Store unavailable")


class FakeEvaluator:
    def check(self, course_id, profile):
        raise NotImplementedError


class FakeRetriever:
    def retrieve(self, question, k=5):
        return RetrievalResult(courses=[CMSC351])


class FailingRetriever(FakeRetriever):
    def retrieve(self, question, k=5):
        raise RuntimeError("Pinecone unavailable")


class FakeLLM:
    def generate(self, system, prompt):
        return "CMSC351 is Algorithms [S1]."


def make_advisor(store, retriever):
    return PodThreeAdvisor(
        store=store,
        evaluator=FakeEvaluator(),
        retriever=retriever,
        llm=FakeLLM(),
        matcher=RequirementMatcher({}),
        router=lambda question, history: {
            "rewritten_query": question,
            "routes": ["lookup"],
            "fallback_reason": None,
        },
        today=TODAY,
    )


def test_store_failure_returns_try_again_answer():
    advisor = make_advisor(FailingStore(), FakeRetriever())

    answer = advisor.answer("What is CMSC351?")

    assert answer.status == "insufficient_evidence"
    assert answer.text == UNAVAILABLE_TEXT


def test_retriever_failure_returns_try_again_answer():
    advisor = make_advisor(FakeStore(), FailingRetriever())

    # Use the search route so the retriever is called.
    advisor.router = lambda question, history: {
        "rewritten_query": question,
        "routes": ["search"],
        "fallback_reason": None,
    }

    answer = advisor.answer("Find courses about algorithms")

    assert answer.status == "insufficient_evidence"
    assert answer.text == UNAVAILABLE_TEXT

def test_evidence_failure_logs_the_real_error(caplog):
    advisor = make_advisor(FakeStore(), FailingRetriever())
    advisor.router = lambda question, history: {
        "rewritten_query": question, "routes": ["search"], "fallback_reason": None}

    with caplog.at_level("WARNING", logger="pod3_retrieval.advisor"):
        answer = advisor.answer("Which courses cover algorithms?")

    assert answer.text == UNAVAILABLE_TEXT
    assert "Evidence fetch failed" in caplog.text
    assert "Pinecone unavailable" in caplog.text


def test_llm_outage_logs_the_reason(caplog):
    from pod3_retrieval.llm import LLMUnavailable

    class RateLimitedLLM:
        def generate(self, system, prompt):
            raise LLMUnavailable("Rate limit reached; try again shortly.")

    advisor = make_advisor(FakeStore(), FakeRetriever())
    advisor.llm = RateLimitedLLM()

    with caplog.at_level("WARNING", logger="pod3_retrieval.advisor"):
        answer = advisor.answer("What is CMSC351?")

    assert answer.text == UNAVAILABLE_TEXT
    assert "Rate limit reached" in caplog.text
