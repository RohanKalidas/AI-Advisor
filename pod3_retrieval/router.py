"""
Query rewriting and routing for the course information pipeline.

One Gemini call rewrites the student's question into a standalone retrieval
query and classifies it into one of VALID_ROUTES. No UI dependencies, so the
backend and the Streamlit tester share this module.

Course ID normalization lives in ids.py; it is re-exported here for callers
that want the whole query-preprocessing step from one import.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Optional, TypedDict

from dotenv import load_dotenv
from google import genai

from pod3_retrieval.ids import COURSE_ID_PATTERN, normalize_course_ids

__all__ = [
    "COURSE_ID_PATTERN",
    "VALID_ROUTES",
    "RouteResult",
    "normalize_course_ids",
    "rewrite_and_route",
]

logger = logging.getLogger(__name__)

ENV_PATH = Path(__file__).resolve().parent / "api.env"
load_dotenv(ENV_PATH, override=True)

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

VALID_ROUTES = {"lookup", "check", "search", "off_topic"}


class RouteResult(TypedDict):
    rewritten_query: str
    route: str
    # None on success; otherwise a short, user-safe reason the fallback was used.
    fallback_reason: Optional[str]


_default_client: Optional[genai.Client] = None


def _get_default_client() -> Optional[genai.Client]:
    """Lazily build a Gemini client from LLM_API_KEY, or None if it's missing."""
    global _default_client
    if _default_client is None:
        api_key = os.getenv("LLM_API_KEY")
        if api_key:
            _default_client = genai.Client(api_key=api_key)
    return _default_client


def _fallback(question: str, reason: Optional[str]) -> RouteResult:
    return {"rewritten_query": question, "route": "off_topic", "fallback_reason": reason}


PROMPT_TEMPLATE = """
You are a query rewriting and routing component for a university
course information retrieval system.

TASK 1: REWRITE THE QUERY

Rewrite the student's current question as a standalone retrieval query.

Rules:
1. Correct obvious spelling and typing mistakes.
2. Use conversation history to resolve references when possible.
3. If history is empty, interpret the question independently.
4. Preserve the student's intent and constraints.
5. Do not answer the question.
6. Do not invent missing context, course IDs, or facts.
7. Preserve course IDs in canonical format with NO spaces.
   Examples: CMSC351, MATH141H, STAT400.
8. Do not insert spaces within course IDs.
9. Preserve question meaning. Punctuation may be retained.

TASK 2: CLASSIFY THE ROUTE


Choose exactly one route:

- **lookup:** The student wants specific information about a course or its requirements. This includes course descriptions, credits, prerequisites, corequisites, restrictions, and other course details. Also use this route when the student asks whether one specified course satisfies the prerequisite for another course in general, without requesting an evaluation of their personal academic record.

  Examples:
  - "What are the prerequisites for CMSC351?"
  - "How many credits is CMSC216?"
  - "Can someone take CMSC216 after CMSC250?"
  - "Does CMSC250 satisfy the prerequisite for CMSC216?"

- **check:** The student asks a question that requires evaluating their individual academic profile, completed coursework, degree audit, or academic progress to determine eligibility, requirement completion, or personalized academic planning.

  Examples:
  - "Am I eligible to take CMSC351 based on my academic record?"
  - "Have I completed all the prerequisites for CMSC216?"
  - "Which Gen Ed requirements do I still need to fulfill?"
  - "What courses should I take next semester based on my degree audit?"
  - "Can I graduate by Spring 2029 based on my completed credits?"

- **search:** The student wants to discover, explore, recommend, filter, or compare courses based on general criteria, interests, or preferences, without requiring an evaluation of their individual academic profile.

  Examples:
  - "What courses teach machine learning?"
  - "Which courses involve cybersecurity?"
  - "Recommend some CMSC electives for AI."
  - "Compare CMSC420 and CMSC451."
  - "Show me upper-level CMSC electives."

- **off_topic:** The query is unrelated to the university course information and academic planning supported by this system.

Routing rules:
1. Classify based on the student's overall intent, not just keywords.
2. If a greeting accompanies an academic request, classify the
   academic request according to its intent.
3. Do not assume that first-person wording such as "Can I take..."
   automatically requires the check route.
4. Use "lookup" for general course information and prerequisite
   questions that can be answered using course data alone, even
   when phrased in the first person.
5. Use "check" only when evaluating the student's individual
   academic profile, completed coursework, degree audit, or
   academic progress is necessary to answer the question.
6. Use "search" for general course discovery, recommendations,
   and comparisons that do not require evaluating the student's
   individual academic profile.
7. Do not answer the question or perform a prerequisite check.
   Only classify the query.
8. The route must be exactly one of the four allowed route names.

OUTPUT FORMAT:
Return only a valid JSON object with exactly these keys:
{{
    "rewritten_query": "standalone rewritten question",
    "route": "lookup"
}}

Do not include Markdown fences or additional explanations.

CONVERSATION HISTORY:
{history_text}

CURRENT QUESTION:
{question}
"""


def build_prompt(question: str, history: Optional[list[dict]] = None) -> str:
    history_text = "\n".join(
        f"{m.get('role', 'unknown')}: {m.get('text', '')}" for m in history or []
    )
    return PROMPT_TEMPLATE.format(
        history_text=history_text or "(No previous conversation)",
        question=question,
    )


def rewrite_and_route(
    question: str,
    history: Optional[list[dict]] = None,
    *,
    client: Optional[genai.Client] = None,
    model: Optional[str] = None,
) -> RouteResult:
    """
    Rewrite a student query and classify its route in one LLM call.

    `history` is a list of {"role": ..., "text": ...} messages. `client`
    defaults to a Gemini client built from LLM_API_KEY. Never raises for
    LLM/parse failures: falls back to the original question with route
    "off_topic" and sets `fallback_reason`.
    """
    if not question or not question.strip():
        return _fallback(question, None)

    client = client if client is not None else _get_default_client()
    if client is None:
        logger.warning("LLM_API_KEY is missing; using fallback routing.")
        return _fallback(question, "LLM_API_KEY is missing; using fallback results.")

    try:
        response = client.models.generate_content(
            model=model or MODEL,
            contents=build_prompt(question, history),
            config={"response_mime_type": "application/json"},
        )
        result = json.loads((response.text or "").strip())
        if not isinstance(result, dict):
            raise ValueError("LLM response is not a JSON object")
    except Exception as exc:
        # Log only the exception type: don't leak user content or API error details.
        logger.warning("Rewrite/route LLM call failed (%s); using fallback.", type(exc).__name__)
        return _fallback(
            question,
            "Combined rewriting/routing failed; using the original query and off_topic fallback.",
        )

    rewritten = result.get("rewritten_query")
    rewritten = rewritten.strip() if isinstance(rewritten, str) and rewritten.strip() else question

    route = result.get("route")
    route = route.strip().lower() if isinstance(route, str) else "off_topic"
    if route not in VALID_ROUTES:
        route = "off_topic"

    return {"rewritten_query": rewritten, "route": route, "fallback_reason": None}
