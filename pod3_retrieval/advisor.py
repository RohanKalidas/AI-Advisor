
"""
Pod 3's contract.Advisor: question in, cited Answer out.

    normalize -> rewrite_and_route -> extract_ids -> one fetcher per route
        -> merge_evidence -> one generate_answer call

The router returns one or two routes (e.g. ["check", "search"]); each runs its fetcher
and the facts are merged and re-tagged before a single answer call.

    lookup    -> fetch_lookup(store, course_ids, requirement_ids)
    check     -> fetch_check(store, evaluator, course_ids, profile, requirement_ids=...)
                 (Pod 1's evaluator decides eligibility)
    search    -> fetch_search(retriever, rewritten_query)
    off_topic -> Answer(status="off_topic"), no answer LLM call

Requirement questions with no named requirement fall back to the requirements of
profile.programs (see ids.extract_ids).

Every dependency is injected so tests can pass fakes; `PodThreeAdvisor.default()`
wires up the real ones (Pod 1 courses + evaluator, Pod 2 requirements, Pinecone, Gemini).
"""

from __future__ import annotations

import logging
import os
from datetime import date
from typing import Callable, Optional

from contract import Answer, Message, PrereqEvaluator, Retriever, StudentProfile
from pod3_retrieval.answer import generate_answer
from pod3_retrieval.evidence import Evidence, merge_evidence
from pod3_retrieval.fetchers import RecordStore, fetch_check, fetch_lookup, fetch_search
from pod3_retrieval.followup import follow_up, program_names
from pod3_retrieval.ids import RequirementMatcher, extract_course_ids, extract_ids, guessed_numbers, missing_minor, normalize_course_ids, programs_named
from pod3_retrieval.llm import LLMClient, LLMUnavailable
from pod3_retrieval.router import RouteResult, rewrite_and_route

logger = logging.getLogger(__name__)

OFF_TOPIC_TEXT = (
    "I can only help with UMD courses, prerequisites, and degree requirements. "
    "Try asking about a specific course or requirement."
)

EMPTY_QUESTION_TEXT = "Please ask a question about UMD courses, prerequisites, or degree requirements."

# Keys default() needs. Missing keys are a setup mistake, so fail at startup instead of
# letting every question fall back to "try again". The Gemini key is read as LLM_API_KEY
# (llm.py and router.py); GEMINI_API_KEY is not used anywhere.
REQUIRED_ENV_KEYS = ("LLM_API_KEY", "PINECONE_API_KEY")

UNAVAILABLE_TEXT = (
    "The advisor's language model is unavailable right now. Please try again in a moment."
)


def which_department(numbers: list[str]) -> Answer:
    """Ask for the department instead of guessing it. No full course ID in the text: it goes into the
    chat history, where it would look like the student had named that course."""
    which = " and ".join(numbers)
    verb, noun = ("are", "those courses") if len(numbers) > 1 else ("is", "that course")
    return Answer(status="insufficient_evidence",
                  text=f"Which department {verb} {which} in? Different departments use the same course numbers, "
                       f"so please add the department code for {noun}, like CMSC or MATH.")


MAX_PROGRAMS = 3      # "economics major" is two (B.A. and B.S.); "engineering major" is over ten


def which_program(programs: list[str]) -> Answer:
    """Ask which major is meant when the words fit more than a few."""
    known = program_names()
    names = [known.get(p, p.removesuffix("-major").replace("-", " ")) for p in programs]
    listed = "\n".join(f"- {n}" for n in names[:15])
    more = f"\n...and {len(names) - 15} more" if len(names) > 15 else ""
    return Answer(status="insufficient_evidence",
                  text=f"That could mean {len(names)} different programs. Which one do you mean?\n{listed}{more}")


def no_such_minor(subject: str) -> Answer:
    return Answer(status="insufficient_evidence",
                  text=f"I don't have a {subject} minor. My list comes from the minors in uAchieve, so there may not be one. "
                       f"I can tell you about the {subject} major, or you can ask that department about a minor.")


Router = Callable[[str, Optional[list[dict]]], RouteResult]


def unavailable() -> Answer:
    """LLM outage. The contract has no 'unavailable' status and 'answered' requires
    citations, so this uses insufficient_evidence; the text says it's temporary."""
    return Answer(text=UNAVAILABLE_TEXT, status="insufficient_evidence")


class PodThreeAdvisor:
    """contract.Advisor implementation for Pod 3."""

    def __init__(
        self,
        store: RecordStore,
        evaluator: PrereqEvaluator,
        retriever: Retriever,
        llm: LLMClient,
        matcher: RequirementMatcher,
        *,
        router: Router = rewrite_and_route,
        search_k: int = 5,
        today: Optional[date] = None,
    ):
        self.store = store
        self.evaluator = evaluator
        self.retriever = retriever
        self.llm = llm
        self.matcher = matcher
        self.router = router
        self.search_k = search_k
        self.today = today   # None -> fetchers use date.today(); tests pin it

    @classmethod
    def default(cls) -> "PodThreeAdvisor":
        """Real dependencies. Needs LLM_API_KEY and PINECONE_API_KEY. Call once at startup:
        the RequirementMatcher and course data are built here, never per question.
        Pod 1 and Pod 2 code is only imported and called, not reimplemented.
        Raises RuntimeError if a required API key is missing."""
        missing = [k for k in REQUIRED_ENV_KEYS if not os.getenv(k)]
        if missing:
            raise RuntimeError(
                f"Missing required environment variable(s): {', '.join(missing)}. "
                "Set them in pod3_retrieval/api.env."
            )

        # Imported here so tests and the module import don't need Pinecone/Pod 1 data.
        from pod1_data_graph.course_graph import InMemoryCourseGraph
        from pod1_data_graph.evaluator import PrereqEvaluatorImpl
        from pod3_retrieval.courses import load_catalog_courses
        from pod3_retrieval.llm import GeminiClient
        from pod3_retrieval.retrieval import PineconeRetriever, create_index_connection
        from pod3_retrieval.store import CatalogStore, load_requirements

        # Same loader as ingest_courses.py, so every course in Pinecone is also in
        # the store (lookup) and the evaluator (eligibility).
        courses = load_catalog_courses()
        store = CatalogStore(InMemoryCourseGraph(courses), load_requirements())

        return cls(
            store=store,
            evaluator=PrereqEvaluatorImpl(courses),
            retriever=PineconeRetriever( index=create_index_connection(), store=store,),
            llm=GeminiClient(),
            matcher=RequirementMatcher.from_dir(),
        )

    def answer(
        self,
        question: str,
        profile: Optional[StudentProfile] = None,
        history: Optional[list[Message]] = None,
    ) -> Answer:
        """Never raises LLMUnavailable: an LLM outage becomes a "try again later" Answer."""
        try:
            return self._answer(question, profile, history)
        except LLMUnavailable as exc:
            # Log the real reason (rate limit, outage, truncation, router failure); the student
            # only sees the generic "try again" text.
            cause = exc.__cause__
            logger.warning("Answer unavailable: %s%s", exc, f" (cause: {cause!r})" if cause else "")
            return unavailable()

    def _answer(
        self,
        question: str,
        profile: Optional[StudentProfile],
        history: Optional[list[Message]],
    ) -> Answer:
        if not question or not question.strip():
            # Not an outage: nothing to route, so ask for a question (no LLM calls).
            return Answer(text=EMPTY_QUESTION_TEXT, status="off_topic")

        replied = follow_up(question, history, self.matcher)      # "microbiology" after "Which one do you mean?"
        if replied and replied.programs:
            return self._about_programs(replied.question, list(replied.programs))
        if replied:
            question = replied.question
        normalized = normalize_course_ids(question)
        routed = self.router(normalized, [m.model_dump() for m in history or []])

        if routed["fallback_reason"]:
            # The router only sets a reason when its LLM call failed; its "off_topic" is a guess.
            raise LLMUnavailable(routed["fallback_reason"])

        if not extract_course_ids(normalized) and not self.matcher.match(normalized) and (subject := missing_minor(normalized)):
            return no_such_minor(subject)

        routes = list(dict.fromkeys(routed.get("routes") or []))   # dedupe, keep order
        query = normalize_course_ids(routed["rewritten_query"])
        # The router's wording changes from one time to the next. If the student named a major or requirement, look it
        # up, whatever route came back and even if the rewrite lost the name.
        if not extract_course_ids(normalized) and (asked := extract_ids(normalized, self.matcher)[1]):
            mine = profile.programs if profile else ()
            if not set(asked) & set(extract_ids(query, self.matcher, mine)[1]):
                query = normalized
            if "lookup" not in routes:
                routes = [*[r for r in routes if r == "search"], "lookup"]
        if not routes or "off_topic" in routes:
            return Answer(text=OFF_TOPIC_TEXT, status="off_topic")

        if routes != ["search"]:       # a topic search doesn't depend on one course
            guessed = guessed_numbers(normalized, query, [m.text for m in history or []])
            if guessed:
                return which_department(guessed)

        if "lookup" in routes:
            course_ids, requirement_ids = extract_ids(query, self.matcher, profile.programs if profile else ())
            named = programs_named(requirement_ids, self.matcher)
            # Never for the student's own programs: a major, its track, a minor and Gen Eds add up quickly.
            if len(named) > MAX_PROGRAMS and not course_ids and not (profile and set(named) & set(profile.programs)):
                return which_program(named)

        try:
            evidence = self._fetch_all(routes, query, profile)
        except Exception:
            logger.exception("Evidence fetch failed for routes %s", routes)
            return unavailable()

        return generate_answer(query, evidence, self.llm)

    def _about_programs(self, question: str, programs: list[str]) -> Answer:
        """The student picked from the list we gave, so there's nothing left for the router to work out."""
        if len(programs) > MAX_PROGRAMS:
            return which_program(programs)                         # "engineering", out of more than that: ask again
        try:
            evidence = merge_evidence([fetch_lookup(
                self.store, [], self.matcher.program_requirements(programs), today=self.today)])
        except Exception:
            logger.exception("Evidence fetch failed for %s", programs)
            return unavailable()
        return generate_answer(question, evidence, self.llm)

    def _fetch_all(
        self,
        routes: list[str],
        query: str,
        profile: Optional[StudentProfile],
    ) -> Evidence:
        """Run each route's fetcher (IDs extracted once) and merge the results."""
        programs = profile.programs if profile is not None else ()
        course_ids, requirement_ids = extract_ids(query, self.matcher, programs)
        return merge_evidence([
            self._fetch(route, query, profile, course_ids, requirement_ids)
            for route in routes
        ])

    def _fetch(
        self,
        route: str,
        query: str,
        profile: Optional[StudentProfile],
        course_ids: list[str],
        requirement_ids: list[str],
    ) -> Evidence:
        if route == "lookup":
            return fetch_lookup(
                self.store, course_ids, requirement_ids, today=self.today
            )

        if route == "check":
            return fetch_check(
                self.store, self.evaluator, course_ids, profile, today=self.today,
                requirement_ids=requirement_ids,
            )

        if route == "search":
            return fetch_search(
                self.retriever, query, k=self.search_k, today=self.today
            )

        raise ValueError(f"Unknown route: {route!r}")  # router guarantees VALID_ROUTES
