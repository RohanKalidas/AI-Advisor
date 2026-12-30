"""The real advisor and planner on the real course and requirement data, with only Gemini and Pinecone faked.

Used by test_conversations.py and test_page.py, so a whole chat can be tested without API keys."""
from pod1_data_graph.evaluator import PrereqEvaluatorImpl
from contract import RetrievalResult
from pod3_retrieval.advisor import PodThreeAdvisor
from pod3_retrieval.ids import RequirementMatcher
from pod3_retrieval.store import CatalogStore


class FakeGemini:
    """Answers from the first source, with the Markdown the real model sometimes adds. Keeps every prompt it was sent."""

    def __init__(self):
        self.prompts = []

    def generate(self, system, prompt):
        self.prompts.append(prompt)
        return ("Here is what the **major** asks for [S1].\n\n## Required courses:\n* CMSC131 and MATH140 [S1]\n* One of these: "
                "STAT400, STAT410 [S2]\n\nNext steps:\n1. Pick a track [S3]\n2. Check it with <b>your advisor</b> [S4] [S5] [S6] [S7]")


class NoSearch:
    def retrieve(self, question, k=5):
        return RetrievalResult(courses=[])


class SloppyRouter:
    """The worst Gemini has done in a real chat: it drops the major's name and picks the wrong route."""

    def __init__(self):
        self.asked = []

    def __call__(self, question, history):
        self.asked.append(question)
        return {"rewritten_query": question if any(c.isdigit() for c in question) else "What are the requirements?",
                "routes": ["check"] if any(c.isdigit() for c in question) else ["search"], "fallback_reason": None}


def make_advisor():
    store = CatalogStore.default()
    return PodThreeAdvisor(store=store, evaluator=PrereqEvaluatorImpl(list(store.courses._courses.values())), retriever=NoSearch(),
                           llm=FakeGemini(), matcher=RequirementMatcher.from_dir(), router=SloppyRouter())
