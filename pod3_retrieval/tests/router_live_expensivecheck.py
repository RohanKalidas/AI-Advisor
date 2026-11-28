
"""
(Because these tests are expensive and require live Gemini access, they are not run by default by pytest, their naming convention ensures the same)
Live Gemini tests for Pod 3's query router.

FULL EXPENSIVE RUN:
- Exactly 17 Gemini API calls
- Queries 1-5 run sequentially
- 120-second pause
- Queries 6-10 run sequentially
- 120-second pause
- Queries 11-15 run sequentially
- 120-second pause
- Queries 16-17 run sequentially
- All failures are collected and reported at the end

This file is intentionally not named test_*.py, so it will not
be collected during the normal pytest suite.

Run explicitly from the project root:

python -m pytest pod3_retrieval/tests/router_live_expensivecheck.py -v -s
"""

import time
import pytest

from pod3_retrieval.router import (
    VALID_ROUTES,
    normalize_course_ids,
    rewrite_and_route,
)


# ---------------------------------------------------------------------
# All 17 live Gemini test cases
# ---------------------------------------------------------------------

CASES = [

    # ================================================================
    # BATCH 1: Queries 1-5
    # ================================================================

    # 1. Search: neural networks
    {
        "name": "neural networks search",
        "question": "wht classes cover neural networks n deep learning?",
        "expected_routes": ["search"],
        "required_ids": [],
    },

    # 2. Search: information security (targeted retry after 503)
    {
        "name": "information security search (retry after 503)",
        "question": "any upper lvl courses related to info sec?",
        "expected_routes": ["search"],
        "required_ids": [],
    },

    # 3. Search: career relevance comparison
    {
        "name": "ML career relevance comparison",
        "question": "between CMSC420 and CMSC451 which is more useful for ml jobs?",
        "expected_routes": ["search"],
        "required_ids": ["CMSC420", "CMSC451"],
    },

    # 4. Lookup: course credits
    {
        "name": "course credits lookup",
        "question": "how many credits r required for cmsc 330?",
        "expected_routes": ["lookup"],
        "required_ids": ["CMSC330"],
    },

    # 5. Lookup: factual prerequisite relationship
    {
        "name": "prerequisite relationship lookup",
        "question": "does cmsc 250 count as a prereq for cmsc 351?",
        "expected_routes": ["lookup"],
        "required_ids": ["CMSC250", "CMSC351"],
    },


    # ================================================================
    # BATCH 2: Queries 6-10
    # ================================================================

    # 6. Lookup: factual prerequisite comparison
    {
        "name": "prerequisite comparison lookup",
        "question": "whats different about the prereqs for CMSC420 vs CMSC451?",
        "expected_routes": ["lookup"],
        "required_ids": ["CMSC420", "CMSC451"],
    },

    # 7. Check: personal eligibility
    {
        "name": "personal eligibility check",
        "question": "do i qualify for cmsc 430 with the classes ive already taken?",
        "expected_routes": ["check"],
        "required_ids": ["CMSC430"],
    },

    # 8. Check: completed courses and enrollment
    {
        "name": "completed coursework eligibility",
        "question": "ive finished CMSC131 and CMSC132, can i enroll in CMSC216?",
        "expected_routes": ["check"],
        "required_ids": ["CMSC131", "CMSC132", "CMSC216"],
    },

    # 9. Check: multiple target courses
    {
        "name": "multiple course eligibility",
        "question": "out of CMSC420, CMSC451 and CMSC472 which ones can i take rn?",
        "expected_routes": ["check"],
        "required_ids": ["CMSC420", "CMSC451", "CMSC472"],
    },

    # 10. Multi-route: factual credits + semantic suitability
    # Replaces the original single-route mixed comparison case.
    {
        "name": "mixed course comparison (lookup plus search)",
        "question": (
            "compare CMSC420 n CMSC451, their credits "
            "and which is better for AI"
        ),
        "expected_routes": ["lookup", "search"],
        "required_ids": ["CMSC420", "CMSC451"],
    },


    # ================================================================
    # BATCH 3: Queries 11-15
    # ================================================================

    # 11. Lookup: preserve completed-course context
    {
        "name": "preserve CMSC131 context",
        "question": "i took CMSC131 already, whats the prereq for CMSC216?",
        "expected_routes": ["lookup"],
        "required_ids": ["CMSC131", "CMSC216"],
    },

    # 12. Off-topic
    {
        "name": "off-topic question",
        "question": "whats the weather gonna be like this weekend lol",
        "expected_routes": ["off_topic"],
        "required_ids": [],
    },

    # 13. Follow-up: factual prerequisite relationship
    {
        "name": "factual prerequisite follow-up",
        "history": [
            {
                "role": "user",
                "text": "Compare CMSC420 and CMSC451.",
            },
            {
                "role": "assistant",
                "text": (
                    "CMSC420 is the first course we discussed, "
                    "and CMSC451 is the second."
                ),
            },
        ],
        "question": "what about the second one, does it require the first?",
        "expected_routes": ["lookup"],
        "required_ids": ["CMSC420", "CMSC451"],
        "required_concepts": [
            {
                "label": "prerequisite relationship",
                "terms": [
                    "prerequisite",
                    "prerequisites",
                    "prereq",
                    "requires",
                    "require",
                    "required",
                    "need",
                    "needs",
                    "satisfy",
                ],
            },
        ],
    },

    # 14. Follow-up: semantic course relevance
    {
        "name": "course relevance follow-up",
        "history": [
            {
                "role": "user",
                "text": "Compare CMSC420 and CMSC451.",
            },
            {
                "role": "assistant",
                "text": (
                    "We discussed CMSC420 first and CMSC451 second."
                ),
            },
            {
                "role": "user",
                "text": "Which one has more credits?",
            },
            {
                "role": "assistant",
                "text": (
                    "Both courses can be compared using their catalog details."
                ),
            },
        ],
        "question": "and which one would be more relevant to cybersecurity?",
        "expected_routes": ["search"],
        "required_ids": ["CMSC420", "CMSC451"],
        "required_concepts": [
            {
                "label": "cybersecurity interest",
                "terms": [
                    "cybersecurity",
                    "cyber security",
                    "security",
                ],
            },
            {
                "label": "relevance or suitability comparison",
                "terms": [
                    "relevant",
                    "relevance",
                    "related",
                    "relate",
                    "useful",
                    "suitable",
                    "fit",
                    "compare",
                    "comparison",
                ],
            },
        ],
    },

    # 15. Follow-up: personal eligibility
    {
        "name": "personal eligibility follow-up",
        "history": [
            {
                "role": "user",
                "text": (
                    "I'm considering CMSC420. "
                    "I've already completed CMSC131 and CMSC132."
                ),
            },
            {
                "role": "assistant",
                "text": (
                    "You are considering CMSC420 and have completed "
                    "CMSC131 and CMSC132."
                ),
            },
        ],
        "question": (
            "can i take that one based on the courses i mentioned earlier?"
        ),
        "expected_routes": ["check"],
        "required_ids": ["CMSC131", "CMSC132", "CMSC420"],
        "required_concepts": [
            {
                "label": "personal eligibility",
                "terms": [
                    "eligible",
                    "eligibility",
                    "qualify",
                    "qualified",
                    "take",
                    "enroll",
                    "enrollment",
                    "prerequisite",
                    "prereq",
                ],
            },
            {
                "label": "completed coursework context",
                "terms": [
                    "completed",
                    "completion",
                    "coursework",
                    "courses",
                    "taken",
                    "finished",
                ],
            },
        ],
    },


    # ================================================================
    # BATCH 4: Queries 16-17
    # ================================================================

    # 16. Check: explicit coursework eligibility for two courses
    # Replaces the original additional coursework eligibility case.
    {
        "name": "explicit coursework eligibility for two courses",
        "question": (
            "Based on the courses I've completed, am I eligible to take "
            "CMSC250 and CMSC330?"
        ),
        "expected_routes": ["check"],
        "required_ids": ["CMSC250", "CMSC330"],
    },

    # 17. Search: personalized recommendations based on degree audit
    {
        "name": "course recommendations based on degree audit",
        "question": (
            "give me some course recommendations based on my degree audit"
        ),
        "expected_routes": ["search"],
        "required_ids": [],
    },
]


# ---------------------------------------------------------------------
# Validation: supports both single-route and multi-route results
# ---------------------------------------------------------------------

def validate_result(case, result):

    question = case["question"]
    expected_routes = case["expected_routes"]
    required_ids = case.get("required_ids", [])
    required_concepts = case.get("required_concepts", [])

    # Check for router fallback.
    assert result.get("fallback_reason") is None, (
        f"Router fallback occurred: {result.get('fallback_reason')}"
    )

    # Validate routes.
    routes = result.get("routes")

    assert isinstance(routes, list), (
        f"routes must be a list; got {routes!r}"
    )

    assert routes, "Router returned an empty routes list."

    assert all(route in VALID_ROUTES for route in routes), (
        f"Router returned an invalid route: {routes}"
    )

    # Exact comparison intentionally checks both membership and ordering.
    assert routes == expected_routes, (
        f"Wrong routes!\n"
        f"Expected: {expected_routes}\n"
        f"Actual:   {routes}"
    )

    # Validate rewritten query.
    rewritten = result.get("rewritten_query")

    assert isinstance(rewritten, str) and rewritten.strip(), (
        "Router returned an empty rewritten_query."
    )

    # Check canonical uppercase course IDs in the rewrite.
    compact_rewritten = "".join(rewritten.split())

    for course_id in required_ids:
        assert course_id in compact_rewritten, (
            f"Course ID {course_id} missing or not canonicalized.\n"
            f"Rewritten: {rewritten}"
        )

    # Check deterministic ID normalization too.
    normalized = normalize_course_ids(rewritten)

    for course_id in required_ids:
        assert course_id in normalized, (
            f"Course ID {course_id} was not preserved by normalization.\n"
            f"Rewritten: {rewritten}"
        )

    # Check important follow-up concepts.
    lowered_rewritten = rewritten.lower()

    for concept_group in required_concepts:
        terms = concept_group["terms"]
        label = concept_group["label"]

        assert any(term in lowered_rewritten for term in terms), (
            f"Important context lost: {label}\n"
            f"Expected at least one of: {terms}\n"
            f"Rewritten: {rewritten}"
        )

    print("\n" + "=" * 75)
    print(f"Test:      {case['name']}")
    print(f"Original:  {question}")
    print(f"Rewritten: {rewritten}")
    print(f"Expected:  {expected_routes}")
    print(f"Actual:    {routes}")
    print("Result: PASS")
    print("=" * 75)


# ---------------------------------------------------------------------
# Main expensive test: all 17 queries in four batches
# ---------------------------------------------------------------------

def test_live_router_all_queries_with_pause():

    failures = []

    total = len(CASES)
    batch_size = 5
    pause_seconds = 120

    print(f"\nStarting {total} live Gemini router tests.")
    print("Execution schedule: 5 + 5 + 5 + 2 queries.")
    print("A 120-second pause will occur between batches.\n")

    for index, case in enumerate(CASES, start=1):

        print(f"\n[{index}/{total}] Running: {case['name']}")

        try:
            history = case.get("history")

            if history is not None:
                result = rewrite_and_route(
                    case["question"],
                    history=history,
                )
            else:
                result = rewrite_and_route(case["question"])

            validate_result(case, result)

        except Exception as exc:
            message = (
                f"[{index}] {case['name']}\n"
                f"Question: {case['question']}\n"
                f"Expected routes: {case['expected_routes']}\n"
                f"Error: {type(exc).__name__}: {exc}"
            )

            failures.append(message)

            print("\n" + "!" * 75)
            print("RESULT: FAIL")
            print(message)
            print("!" * 75)

        # Pause after queries 5, 10, and 15.
        if index % batch_size == 0 and index < total:

            next_batch = index + 1
            batch_number = (index // batch_size) + 1

            print("\n" + "#" * 75)
            print(f"BATCH {batch_number} COMPLETE: {index} queries attempted.")
            print(f"Sleeping for {pause_seconds} seconds.")
            print(f"Next query: [{next_batch}/{total}]")
            print("#" * 75)

            time.sleep(pause_seconds)

            print(
                f"\nPause finished. Resuming with query "
                f"{next_batch}/{total}.\n"
            )

    # -----------------------------------------------------------------
    # Final report
    # -----------------------------------------------------------------

    passed = total - len(failures)

    print("\n\n" + "=" * 75)
    print("FINAL LIVE ROUTER TEST REPORT")
    print("=" * 75)
    print(f"Total queries: {total}")
    print(f"Passed:        {passed}")
    print(f"Failed:        {len(failures)}")

    if failures:

        print("\nFAILURE DETAILS:")

        for failure in failures:
            print("\n" + "-" * 75)
            print(failure)

        pytest.fail(
            f"{len(failures)} out of {total} live router tests failed. "
            "See failure details above."
        )

    print("\nAll 17 live Gemini router tests passed!")
    print("=" * 75)
