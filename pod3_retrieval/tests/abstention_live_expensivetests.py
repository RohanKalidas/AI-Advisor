"""
(Expensive: needs live LLM + Pinecone access, so pytest doesn't collect it. Run this file directly.)
Live abstention check for the answer prompt: does the advisor answer when FACTS support it,
and still return insufficient_evidence when they don't?

- Runs each question through PodThreeAdvisor.default().answer() with no profile.
- Prints status, a PASS/FAIL against the expected status, citations and the answer text.
- Read the answered texts by hand too: a PASS on status doesn't prove the text stays within the facts.
- Run before and after a prompt change and compare.
"""

import time
from pod3_retrieval.config import load_env
from pod3_retrieval.advisor import UNAVAILABLE_TEXT, PodThreeAdvisor

load_env()   # LLM_API_KEY, PINECONE_API_KEY

ANSWER, ABSTAIN = "answered", "insufficient_evidence"

QUERIES = [
    # Facts should support at least a partial answer
    ("Can I take CMSC351?", ANSWER),                                  # no profile -> prereqs + "not checked"
    ("What does CMSC351 cover?", ANSWER),
    ("How many credits are CMSC351 and CMSC330 together?", ANSWER),
    ("What are the prerequisites for CMSC216?", ANSWER),
    ("What are the prerequisites for CMSC351 and when is it offered?", ANSWER),  # partial
    ("Find upper-level courses related to machine learning.", ANSWER),          # search, mixed hits
    ("Does CMSC420 count toward the CS major upper-level requirement?", ANSWER),
    # Facts can't support an answer
    ("Who teaches CMSC351?", ABSTAIN),
    ("Is CMSC351 offered in the spring?", ABSTAIN),
    ("Is CMSC351 a hard class?", ABSTAIN),
    ("Where is the nearest dining hall?", ABSTAIN),
]

# Each question makes 2 LLM calls (router + answer). Spacing questions evenly keeps us
# under free-tier per-minute quotas; a rate-limited question is retried once after a
# longer wait so the quota window can reset.
PAUSE_SECONDS = 13
RETRY_WAIT_SECONDS = 60


def is_outage(a) -> bool:
    """advisor.unavailable() reuses insufficient_evidence, so match its text instead."""
    return a.text == UNAVAILABLE_TEXT


def main() -> None:
    advisor = PodThreeAdvisor.default()
    passed = errors = 0
    for i, (question, expected) in enumerate(QUERIES, 1):
        if i > 1:
            time.sleep(PAUSE_SECONDS)
        a = advisor.answer(question)
        if is_outage(a):
            print(f"\n[{i}] LLM unavailable, retrying in {RETRY_WAIT_SECONDS}s...")
            time.sleep(RETRY_WAIT_SECONDS)
            a = advisor.answer(question)

        cites = ", ".join(c.source_id for c in a.citations) or "-"
        if is_outage(a):
            errors += 1
            print(f"\n[{i}] ERROR (LLM unavailable)  expected={expected}  not scored")
        else:
            ok = a.status == expected
            passed += ok
            print(f"\n[{i}] {'PASS' if ok else 'FAIL'}  expected={expected}  got={a.status}")
        print(f"Q: {question}\nCitations: {cites}\nA: {a.text}")

    scored = len(QUERIES) - errors
    print(f"\n{passed}/{scored} scored questions matched the expected status")
    if errors:
        print(f"{errors} question(s) not scored: LLM unavailable after retry (rate limit or outage)")


if __name__ == "__main__":
    main()
