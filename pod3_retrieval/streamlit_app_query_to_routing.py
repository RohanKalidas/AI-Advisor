
"""
Streamlit test app for course query normalization, rewriting, and routing.

Run with:
    py -m streamlit run pod3_retrieval/streamlit_app_query_to_routing.py

Required packages:
    pip install streamlit google-genai python-dotenv
"""

import json
import os
import re
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv
from google import genai


# Load api.env from the same folder as this Python file.
ENV_PATH = Path(__file__).resolve().parent / "api.env"
load_dotenv(ENV_PATH, override=True)

API_KEY = os.getenv("LLM_API_KEY")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

client = genai.Client(api_key=API_KEY) if API_KEY else None


# 1. Course ID normalization

COURSE_ID_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(CMSC|MATH|STAT)\s*"
    r"(\d{3}[A-Za-z]{0,2})"
    r"(?![A-Za-z0-9])",
    re.IGNORECASE,
)


def normalize_course_ids(question: str) -> str:
    """Standardize supported course IDs to uppercase with no spaces."""
    return COURSE_ID_PATTERN.sub(
        lambda match: f"{match.group(1)}{match.group(2)}".upper(),
        question,
    )


# 2. Combined query rewriting and routing

VALID_ROUTES = {"lookup", "check", "search", "off_topic"}


def rewrite_and_route(
    question: str,
    history: list[dict] | None = None,
) -> dict:
    """
    Rewrite a student query and classify its route in one LLM call.

    Returns:
        {
            "rewritten_query": str,
            "route": str
        }
    """
    if not question or not question.strip():
        return {
            "rewritten_query": question,
            "route": "off_topic",
        }

    if client is None:
        st.warning("LLM_API_KEY is missing; using fallback results.")
        return {
            "rewritten_query": question,
            "route": "off_topic",
        }

    history_lines = []

    for message in history or []:
        role = message.get("role", "unknown")
        message_text = message.get("text", "")
        history_lines.append(f"{role}: {message_text}")

    history_text = "\n".join(history_lines)

    prompt = f"""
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
{history_text if history_text else "(No previous conversation)"}

CURRENT QUESTION:
{question}
"""

    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=prompt,
            config={"response_mime_type": "application/json"},
        )

        result = json.loads((response.text or "").strip())

        rewritten = result.get("rewritten_query")
        route = result.get("route")

        if not isinstance(rewritten, str) or not rewritten.strip():
            rewritten = question
        else:
            rewritten = rewritten.strip()

        if not isinstance(route, str):
            route = "off_topic"
        else:
            route = route.strip().lower()

        if route not in VALID_ROUTES:
            route = "off_topic"

        return {
            "rewritten_query": rewritten,
            "route": route,
        }

    except Exception:
        # Do not print user content or API error details.
        st.warning(
            "Combined rewriting/routing failed; "
            "using the original query and off_topic fallback."
        )
        return {
            "rewritten_query": question,
            "route": "off_topic",
        }


# 3. Parse conversation history

def parse_history(history_text: str) -> list[dict]:
    """Parse one history message per line in 'role: message' format."""
    messages = []

    for line in history_text.splitlines():
        if not line.strip():
            continue

        if ":" in line:
            role, message_text = line.split(":", 1)
            messages.append(
                {
                    "role": role.strip(),
                    "text": message_text.strip(),
                }
            )
        else:
            messages.append(
                {
                    "role": "user",
                    "text": line.strip(),
                }
            )

    return messages


# 4. Streamlit UI

st.set_page_config(
    page_title="Course Query Pipeline Tester",
    page_icon="🧪",
)

st.title("Course Query Pipeline Tester")
st.caption(
    "Test course ID normalization, query rewriting, and route "
    "classification with one Gemini call."
)

if client is None:
    st.warning(
        "No LLM_API_KEY was found. Normalization will work, but "
        "rewriting and routing require a valid API key in api.env."
    )

with st.form("query_test_form"):
    question = st.text_area(
        "Student query",
        placeholder="e.g. hi, what are the prereqs for cmsc 251?",
        height=100,
    )

    history_text = st.text_area(
        "Conversation history (optional)",
        placeholder=(
            "assistant: Tell me which course you're asking about.\n"
            "user: CMSC216\n"
            "assistant: What would you like to know about it?"
        ),
        height=120,
        help="Enter one message per line using role: message format.",
    )

    run_llm = st.checkbox(
        "Rewrite and classify using Gemini",
        value=True,
    )

    submitted = st.form_submit_button("Run test", type="primary")


if submitted:
    if not question.strip():
        st.error("Enter a student query first.")

    else:
        history = parse_history(history_text)

        st.subheader("Results")

        # Normalize the original question.
        normalized = normalize_course_ids(question)

        st.markdown("**1. Normalized original query**")
        st.code(normalized, language="text")

        # Defaults if the LLM call is disabled.
        rewritten = question
        route = "Not classified"

        if run_llm:
            with st.spinner("Rewriting and classifying in one LLM call..."):
                result = rewrite_and_route(question, history)

            rewritten = result["rewritten_query"]
            route = result["route"]

            st.markdown("**2. Rewritten query**")
            st.code(rewritten, language="text")

        else:
            st.info("Gemini rewriting and routing skipped.")

        # Always normalize before downstream retrieval.
        normalized_rewritten = normalize_course_ids(rewritten)

        st.markdown("**3. Normalized query for downstream use**")
        st.code(normalized_rewritten, language="text")

        if run_llm:
            st.markdown("**4. Predicted route**")
            st.success(route)

st.divider()
st.subheader("Quick route examples")

st.write(
    "- `What are the credits for CMSC216?` → expected: `lookup`\n"
    "- `Am I eligible to take CMSC351?` → expected: `check`\n"
    "- `Find courses related to AI` → expected: `search`\n"
    "- `What's the weather tomorrow?` → expected: `off_topic`"
)
