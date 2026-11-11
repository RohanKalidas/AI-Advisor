
"""
Streamlit test app for course query normalization, rewriting, and routing.
The logic lives in pod3_retrieval/router.py (and ids.py); this file is UI only.

Run with:
    py -m streamlit run pod3_retrieval/streamlit_app_query_to_routing.py

Required packages:
    pip install streamlit google-genai python-dotenv
"""

import os
import sys
from pathlib import Path

import streamlit as st

# Make the repo root importable when Streamlit runs this file as a script.
REPO_ROOT = str(Path(__file__).resolve().parents[1])
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from pod3_retrieval.router import normalize_course_ids, rewrite_and_route  # noqa: E402


# Parse conversation history

def parse_history(history_text: str) -> list[dict]:
    """Parse one history message per line in 'role: message' format."""
    messages = []

    for line in history_text.splitlines():
        if not line.strip():
            continue

        if ":" in line:
            role, message_text = line.split(":", 1)
            messages.append({"role": role.strip(), "text": message_text.strip()})
        else:
            messages.append({"role": "user", "text": line.strip()})

    return messages


# Streamlit UI

st.set_page_config(
    page_title="Course Query Pipeline Tester",
    page_icon="🧪",
)

st.title("Course Query Pipeline Tester")
st.caption(
    "Test course ID normalization, query rewriting, and route "
    "classification with one Gemini call."
)

if not os.getenv("LLM_API_KEY"):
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

            if result["fallback_reason"]:
                st.warning(result["fallback_reason"])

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
