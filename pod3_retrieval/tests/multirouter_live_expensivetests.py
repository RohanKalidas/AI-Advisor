
"""
(Because these tests are expensive and require live Gemini access, they are not run by default by pytest, their naming convention ensures the same)
Live Gemini router evaluation: 10 mixed single-/multi-route queries.

- Makes 10 calls to rewrite_and_route().
- Runs 7 compound-intent and 3 single-intent queries in mixed order.
- Sleeps for 120 seconds after query 5, before query 6.
- Prints results directly to the terminal.
- Does NOT generate any JSON files.
- Does not run automatically under pytest; execute this file directly.
"""

import time

from pod3_retrieval.router import rewrite_and_route


QUERIES = [
    {
        "id": 1,
        "kind": "compound",
        "question": (
            "Am I eligible to take CMSC351, and what are its prerequisites?"
        ),
        "expected": ["check", "lookup"],
    },
    {
        "id": 2,
        "kind": "single",
        "question": "Find upper-level courses related to artificial intelligence.",
        "expected": ["search"],
    },
    {
        "id": 3,
        "kind": "compound",
        "question": (
            "Compare CMSC420 and CMSC451, including their credits "
            "and suitability for AI."
        ),
        "expected": ["lookup", "search"],
    },
    {
        "id": 4,
        "kind": "compound",
        "question": (
            "Based on my completed coursework, am I eligible for CMSC330, "
            "and what alternatives can I take if I am not?"
        ),
        "expected": ["check", "search"],
    },
    {
        "id": 5,
        "kind": "single",
        "question": "What are the prerequisites for CMSC351 and CMSC330?",
        "expected": ["lookup"],
    },
    {
        "id": 6,
        "kind": "compound",
        "question": (
            "Recommend courses related to cybersecurity, and tell me "
            "how many credits CMSC456 carries."
        ),
        "expected": ["search", "lookup"],
    },
    {
        "id": 7,
        "kind": "compound",
        "question": (
            "Check whether I can take CMSC433 and explain which "
            "prerequisites I am missing."
        ),
        "expected": ["check", "lookup"],
    },
    {
        "id": 8,
        "kind": "compound",
        "question": (
            "Based on my interests in AI, recommend courses and check "
            "whether I am eligible for CMSC421."
        ),
        "expected": ["search", "check"],
    },
    {
        "id": 9,
        "kind": "single",
        "question": "Am I eligible to take CMSC451?",
        "expected": ["check"],
    },
    {
        "id": 10,
        "kind": "compound",
        "question": (
            "Find machine learning courses and compare the prerequisites "
            "of CMSC422 and CMSC424."
        ),
        "expected": ["search", "lookup"],
    },
]


def get_actual_routes(result):
    """Support the current multi-route result and older single-route shape."""
    routes = result.get("routes")

    if routes is None:
        route = result.get("route")
        routes = [route] if route else []

    if isinstance(routes, str):
        routes = [routes]

    return routes


def main():
    passed_count = 0
    failed_count = 0

    print("=" * 78)
    print("LIVE GEMINI ROUTER EVALUATION — 10 QUERIES")
    print("7 compound | 3 single-route | 120-second pause after query 5")
    print("=" * 78)

    for index, case in enumerate(QUERIES, start=1):
        print(f"\n[{index}/10] {case['kind'].upper()} — Query {case['id']}")
        print(f"Question: {case['question']}")
        print(f"Expected: {case['expected']}")

        actual = []
        try:
            result = rewrite_and_route(
                case["question"],
                history=[],
            )

            if hasattr(result, "model_dump"):
                result = result.model_dump()
            elif not isinstance(result, dict):
                result = dict(result)

            actual = get_actual_routes(result)
            rewritten = result.get("rewritten_query", "")
            fallback_reason = result.get("fallback_reason")

            passed = actual == case["expected"] and not fallback_reason

            print(f"Actual:    {actual}")
            print(f"Rewritten: {rewritten}")

            if fallback_reason:
                print(f"Fallback:  {fallback_reason}")

            print("Result:    " + ("PASS" if passed else "FAIL"))

        except Exception as exc:
            passed = False
            print(f"ERROR: {type(exc).__name__}: {exc}")

        if passed:
            passed_count += 1
        else:
            failed_count += 1

        if index == 5:
            print("\nCompleted first 5 queries. Sleeping for 120 seconds...")
            time.sleep(120)
            print("Resuming with query 6.\n")

    print("\n" + "=" * 78)
    print(
        f"FINAL RESULT: {passed_count}/10 passed; "
        f"{failed_count}/10 failed"
    )
    print("=" * 78)


if __name__ == "__main__":
    main()
