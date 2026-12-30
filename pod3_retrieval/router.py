
"""
Pod 3 query normalization and routing.

    normalize -> rewrite_and_route -> extract_ids -> fetch

Routes:
    lookup    factual course and degree requirement information
    check     student's prerequisite eligibility via Pod 1
    search    semantic course discovery and recommendations
    off_topic unrelated questions
"""

import json
import logging
import os
import re
from typing import Optional, TypedDict

from pod3_retrieval.config import load_env
from pod3_retrieval.ids import (
    COURSE_ID_PATTERN,
    normalize_course_ids,
)
from pod3_retrieval.llm import GeminiClient, LLMClient, LLMUnavailable

load_env()   # before reading GEMINI_MODEL below

logger = logging.getLogger(__name__)

VALID_ROUTES = {"lookup", "check", "search", "off_topic"}

class RouteResult(TypedDict):
    rewritten_query: str
    routes: list[str]
    fallback_reason: Optional[str]

DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")




PROMPT_TEMPLATE = """
You are the query rewriting and routing component of the UMD AI Advisor.

Your job is to:
1. Rewrite the user's latest question into a clear, standalone query.
2. Classify that query into one or two routes.

You must return valid JSON with exactly these keys:
- "rewritten_query"
- "routes"

The "routes" value must be a JSON array containing one or two unique routes.
Each route must be exactly one of: "lookup", "check", "search", "off_topic".

If the question contains both an academic request and an unrelated
request, route ONLY the academic portion.

When at least one academic route applies, do NOT include "off_topic".
Use "off_topic" only when no academic route applies to the question.

Do not include explanations or markdown.

CONVERSATION HISTORY:
{history_text}

LATEST USER QUESTION:
{question}


TASK 1: REWRITE THE QUESTION

Rewrite the latest question so that it can be understood independently.

Rules:
- Resolve pronouns and references such as "it", "that one",
  "those courses", "the former", and "the latter" using history.
- Preserve relevant context from previous messages.
- Preserve all relevant course IDs and requirement IDs.
- Never drop a course ID explicitly mentioned in the latest question.
- Preserve whether a course is completed, currently being taken,
  being considered, or being compared.
- Do not invent course IDs, completed courses, student details,
  or academic information.
- Never guess a department. Many departments use the same course number, so if the user
  writes only a number ("can I take 250?") and neither the question nor the history says which
  department, keep the bare number in the rewrite. Do not assume CMSC.
- Do not include unrelated older conversation details.
- If the question is already clear and standalone, preserve its meaning and intent.
- A standalone question explicitly identifies its subject and asks a clear question without needing previous conversation context. Treat it as a new request, even when it mentions a course discussed earlier.
- Do not carry over the intent of a previous question merely because the latest question mentions the same course.
- Use conversation history to resolve references, pronouns, and missing context, not to override the explicit intent of the latest question.
- For example, if the previous question asked for STAT400 prerequisites and the latest question is "what is stat400", rewrite it as "What is STAT400?" or "What is the course STAT400?", NOT as a question about its prerequisites.
- If the latest question asks "what are its prereqs", use conversation history to identify which course "its" refers to.
- Keep the rewritten question concise but sufficiently informative.
- Do not answer the question.


TYPO AND INPUT-CORRECTION RULES:
- Correct obvious spelling mistakes, typographical errors, missing spaces, and minor transcription errors when the intended wording is clear from the latest question and conversation history.
- Use conversation context to distinguish likely typos from legitimate course names, acronyms, and technical terms.
- Pay particular attention to short words that may be mistyped, such as "its" being entered as "ist".
- Do not interpret a likely typo as a new course, department, acronym, or academic subject when the conversation strongly supports another interpretation.
- When correcting a typo, preserve the user's intended meaning rather than introducing new information.
- Do not aggressively autocorrect ambiguous terms. If multiple interpretations remain plausible, preserve the ambiguity instead of inventing an interpretation.
- When a short word in the latest question could be either a typo or a legitimate acronym, use the conversation history and grammatical context to determine the intended meaning. If the preceding conversation establishes one course and the latest question contains a possessive or reference-like phrase, prioritize that contextual interpretation over an unrelated acronym expansion. Do not expand an ambiguous short token into a department or academic subject without supporting context.

IMPORTANT COURSE-CONTEXT RULES:
- If the user mentions completed courses, retain that information
  when relevant, even if the route is lookup or search.
- Mentioning completed coursework does NOT automatically mean
  the user is asking for an eligibility check.
- A question about general prerequisites is lookup, even if the
  user mentions a course they have already completed.
- Never remove a course ID simply because it appears as background
  context rather than the main subject of the question.
- When a follow-up refers to a previously discussed course,
  preserve the correct course ID and its context.

Example:
Latest question:
"I took CMSC131 already, what's the prereq for CMSC216?"

Correct rewrite:
"What are the prerequisites for CMSC216, considering that the
student has already completed CMSC131?"

Incorrect rewrite:
"What are the prerequisites for CMSC216?"

The incorrect rewrite drops relevant context.


TASK 2: ROUTE CLASSIFICATION

Choose one or two routes based on the user's actual information needs.

1. lookup

Use lookup for factual questions about UMD courses,
course prerequisites, catalog information, and degree requirements.

Examples:
- What are the prerequisites for CMSC351?
- How many credits is MATH241?
- What topics does CMSC330 cover?
- Does CMSC216 require CMSC131?
- What is the difference between CMSC351 and CMSC451?
- Which course has more credits?
- Compare the prerequisites for CMSC216 and CMSC250.
- What requirements do I need to fulfill for my major?

Use lookup for objective, verifiable academic information,
including factual comparisons between courses.

A question asking whether one course satisfies another course's
prerequisite in general is lookup, not check.

Do not use lookup merely because a course ID appears in the question.
Consider what the user actually wants to know.


2. check

Use check ONLY when the user asks whether their own completed
coursework satisfies the prerequisites for one or more
specifically identified target courses.

Examples:
- Can I take CMSC351 with the courses I've completed?
- Am I eligible for CMSC216 based on my completed courses?
- Can I take CMSC420?
- Which of CMSC420 and CMSC451 am I eligible to take?

The check route is exclusively for personal course prerequisite
eligibility. It relies on Pod 1's prerequisite evaluator.

Do NOT use check for:
- General prerequisite questions.
- General course-to-course prerequisite comparisons.
- Degree progress or graduation eligibility.
- Gen Ed or degree requirement completion.
- Semester planning.
- Questions that merely mention completed courses without asking
  whether they qualify the student for a target course.

First-person wording alone does not imply check.
The user must actually be asking about their personal
prerequisite eligibility.


3. search

Use search for semantic course discovery, exploration,
recommendations, and questions about course suitability or relevance.

Examples:
- What courses cover artificial intelligence?
- Which courses would be useful for cybersecurity?
- Recommend courses related to machine learning.
- What courses should I consider if I want to work in fintech?
- Which is more relevant to cybersecurity, CMSC420 or CMSC451?
- What courses are similar to CMSC330?
- Which courses would align with my interests?

Use search when the user is exploring courses based on topics,
interests, career goals, subject matter, or suitability.

Personalized course recommendations:
- References to a student's degree audit, completed coursework,
  academic profile, or interests may provide context for
  personalized recommendations.
- Such references do NOT automatically imply the check route.
- If the user asks for course recommendations based on their
  degree audit or academic profile, use search.
- Use check only when the user asks whether they personally
  satisfy the prerequisites for one or more specifically
  identified target courses.

Search is appropriate when answering requires interpreting course
content and matching it to a user's interests or goals,
rather than simply retrieving objective catalog facts.

For comparisons:
- Factual course properties, credits, prerequisites, or catalog
  differences -> lookup.
- Subject relevance, career suitability, or interest-based
  comparisons -> search.
- The user's personal prerequisite eligibility -> check.

A comparison does not automatically imply any particular route.
Classify according to what is being compared and why.


4. off_topic

Use off_topic only when the user's question has no relevant
connection to UMD courses, academic requirements, or academic planning.

Examples:
- What is the weather today?
- Tell me a joke.
- Who won the football game?

IMPORTANT:
- If a question contains both an academic request and an unrelated
  request, classify the academic request normally.
- Ignore the unrelated portion for routing purposes.
- Do NOT include off_topic alongside lookup, check, or search.
- If the question contains only unrelated requests, use off_topic.
- Do not classify an academic question as off_topic merely because
  it is phrased informally or lacks a course ID.


COMPOUND QUERY EXAMPLES

Use two routes when a question contains two distinct academic
tasks that require different workflows to answer completely.

The following examples demonstrate valid combinations:

1. check + lookup

User:
"Can I take CMSC351, and what are its prerequisites?"

Routes:
["check", "lookup"]

Reasoning:
The user wants to know their personal eligibility for CMSC351
and also wants the general prerequisite information for the course.

2. search + lookup

User:
"Recommend courses related to artificial intelligence,
and tell me how many credits CMSC330 carries."

Routes:
["search", "lookup"]

Reasoning:
The user wants course recommendations based on a subject area
and a separate factual answer about CMSC330's credits.

3. check + search

User:
"Can I take CMSC420, and recommend alternatives if I'm not eligible?"

Routes:
["check", "search"]

Reasoning:
The user wants a personal eligibility evaluation and course
recommendations as an alternative if they do not qualify.

MIXED ACADEMIC AND UNRELATED QUERY EXAMPLES

User:
"What are the prerequisites for CMSC216? Also tell me a joke."

Routes:
["lookup"]

User:
"Am I eligible for CMSC351? What's the weather?"

Routes:
["check"]

User:
"Find courses related to artificial intelligence and tell me
who won the football game."

Routes:
["search"]

User:
"Tell me a joke."

Routes:
["off_topic"]

In mixed queries, answer the academic portion and ignore the
unrelated request during routing. Do not add off_topic when an
academic route applies.

IMPORTANT SINGLE-ROUTE CONTRASTS:

User:
"What are the prerequisites for CMSC351 and CMSC330?"

Routes:
["lookup"]

Reasoning:
Both parts require the same factual lookup workflow.
Mentioning multiple courses does not require multiple routes.

User:
"Am I eligible for CMSC351 based on my completed courses?"

Routes:
["check"]

Reasoning:
This is one personal prerequisite eligibility task.

User:
"Recommend courses related to cybersecurity."

Routes:
["search"]

Reasoning:
This is one course discovery task.

Do not split a question into multiple routes simply because:
- It mentions multiple courses.
- It contains multiple sentences.
- It includes background information.
- One route could provide additional useful context.

Only use multiple routes when the user explicitly requests
distinct tasks that require different workflows.

Do not create a second route for information that is merely
incidental to answering the primary question.


ROUTING EDGE CASES

- A course ID appearing in a question does not automatically mean lookup.
- A question about general course prerequisites is lookup.
- A question about whether the student personally satisfies
  those prerequisites is check.
- A question about course relevance to a topic or career is search.
- A question comparing factual course properties is lookup.
- A question mentioning completed courses is not automatically check.
- A question about degree requirements is lookup, not check.
- A question asking for course recommendations is search.
- Use two routes only when the user requests two distinct tasks that
  genuinely require different workflows to answer completely.
- Do not add a second route merely because it could provide useful
  background or because multiple courses are mentioned.
- A question combining personal prerequisite eligibility with
  alternative course recommendations may use ["check", "search"].
- A question combining personal eligibility with a separate
  factual catalog question may use ["check", "lookup"].
- A question combining course recommendations with a separate
  factual catalog question may use ["search", "lookup"].
- Return routes in order of the tasks requested by the user.
- Never return more than two routes or duplicate routes.
- "off_topic" must always be the only route; never combine it
  with an academic route.
- Do not create additional route names.
- References to the user's personal academic context, such as
  their degree audit, completed courses, courses they've taken,
  or academic profile, do not automatically imply the check route.


FOLLOW-UP HANDLING

When the latest question depends on conversation history:
- Resolve references using the most relevant recent context.
- Include relevant course IDs in the rewritten query.
- Preserve relevant completed-course information.
- Do not pull in unrelated older course IDs.
- Preserve the user's original intent when rewriting.
- Make the rewritten query understandable without the history.
- Use history to understand the question, not to introduce
  information the user did not ask about.

Example 1:

History:
User: "I'm considering CMSC420 and CMSC451."
Assistant: "..."

Latest question:
"And which one would be more relevant to cybersecurity?"

Correct rewrite:
"Which of CMSC420 or CMSC451 is more relevant to cybersecurity?"

Routes:
["search"]


Example 2:

History:
User: "I've completed CMSC131 and CMSC132."
Assistant: "..."
User: "I'm considering CMSC420."

Latest question:
"Can I take that one based on the courses I mentioned earlier?"

Correct rewrite:
"Can I take CMSC420 based on the completed courses CMSC131
and CMSC132?"

Routes:
["check"]


Example 3:

History:
User: "I'm looking at CMSC216."

Latest question:
"What's its prerequisite?"

Correct rewrite:
"What are the prerequisites for CMSC216?"

Routes:
["lookup"]


OUTPUT REQUIREMENTS

Return only a JSON object in this exact format:

{{
  "rewritten_query": "Standalone rewritten question",
  "routes": ["lookup"]
}}

For a compound question, return two routes, for example:

{{
  "rewritten_query": "Check eligibility for CMSC351 and recommend alternatives.",
  "routes": ["check", "search"]
}}
"""



def build_prompt(
    question: str,
    history: Optional[list] = None,
) -> str:
    """Build the prompt passed to the routing LLM."""

    if history:
        history_lines = []

        for message in history:
            if isinstance(message, dict):
                role = message.get("role", "unknown")
                content = message.get("text") or message.get("content", "")
            else:
                role = getattr(message, "role", "unknown")
                content = getattr(message, "text", None) or getattr(message, "content", "")

            if content:
                history_lines.append(f"{role}: {content}")

        history_text = (
            "\n".join(history_lines)
            if history_lines
            else "(No previous conversation)"
        )
    else:
        history_text = "(No previous conversation)"

    return PROMPT_TEMPLATE.format(
        history_text=history_text,
        question=question,
    )


def _default_client() -> Optional[LLMClient]:
    """Create a JSON-mode GeminiClient (shared retry/timeout handling) if an API key is available."""

    if not os.getenv("LLM_API_KEY"):
        return None

    return GeminiClient(model=DEFAULT_MODEL, response_mime_type="application/json")


def _fallback(
    question: str,
    reason: Optional[str],
) -> RouteResult:
    """Return a safe fallback result."""

    return {
        "rewritten_query": question,
        "routes": ["off_topic"],
        "fallback_reason": reason,
    }


def rewrite_and_route(
    question: str,
    history: Optional[list] = None,
    client: Optional[LLMClient] = None,
) -> RouteResult:
    """
    Rewrite and classify a user's question.

    Recoverable field-level problems are handled independently:
    - Blank or invalid rewritten query -> original question.
    - Invalid routes -> ["off_topic"].

    API, parsing, or response-structure failures use the full fallback.
    """

    if not isinstance(question, str) or not question.strip():
        return _fallback(question, None)

    if client is None:
        if not callable(_default_client):
            return _fallback(
                question,
                "LLM_API_KEY is missing; router could not call Gemini.",
            )

        client = _default_client()

    if client is None:
        return _fallback(
            question,
            "LLM_API_KEY is missing; router could not call Gemini.",
        )

    prompt = build_prompt(question, history)

    try:
        # The whole routing prompt goes in `prompt`; there is no separate system prompt.
        response_text = client.generate("", prompt)

        if not response_text:
            raise ValueError("Router returned an empty response.")

        result = json.loads(response_text)

        if not isinstance(result, dict):
            raise ValueError(
                "Router response must be a JSON object."
            )

    except Exception as exc:
        # Gemini being busy is expected now and then: one line, not a page of traceback.
        logger.error("Router LLM call or parsing failed: %s", exc, exc_info=not isinstance(exc, LLMUnavailable))

        return _fallback(
            question,
            f"Router failed: {exc}",
        )

    # Validate the rewritten query independently.
    rewritten = result.get("rewritten_query")

    if isinstance(rewritten, str) and rewritten.strip():
        rewritten = rewritten.strip()
    else:
        logger.warning(
            "Router returned a blank or invalid rewritten query; "
            "using the original question."
        )
        rewritten = question.strip()

    # Validate the routes independently from the rewritten query.
    routes_value = result.get("routes")

    routes = []
    routes_are_valid = (
        isinstance(routes_value, list)
        and len(routes_value) >= 1
    )

    if routes_are_valid:
        for value in routes_value:
            if not isinstance(value, str):
                routes_are_valid = False
                break

            route = value.strip().lower()

            if route not in VALID_ROUTES or route in routes:
                routes_are_valid = False
                break

            routes.append(route)

    # If an academic route exists, discard off_topic.
    # The academic portion of a mixed query should still be answered.
    if routes_are_valid and "off_topic" in routes:
        academic_routes = [
            route for route in routes
            if route != "off_topic"
        ]

        if academic_routes:
            routes = academic_routes

    # Enforce the one-or-two-route limit after filtering.
    if routes_are_valid and not (1 <= len(routes) <= 2):
        routes_are_valid = False

    if not routes_are_valid:
        logger.warning(
            "Router returned invalid routes; using ['off_topic']."
        )
        routes = ["off_topic"]

    return {
        "rewritten_query": rewritten,
        "routes": routes,
        "fallback_reason": None,
    }