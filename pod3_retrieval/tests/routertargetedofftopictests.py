
"""
(Because these tests are expensive and require live Gemini access, they are not run by default by pytest.)

Live Gemini tests for mixed academic and off-topic routing.

Run directly:
python -m pod3_retrieval.tests.offtopic_live_test
"""

from pod3_retrieval.router import rewrite_and_route


CASES = [
    {
        "question": "What's the weather today? What is CMSC250?",
        "expected": ["lookup"],
    },
    {
        "question": "Tell me a joke.",
        "expected": ["off_topic"],
    },
    {
        "question": "What are the prerequisites for CMSC216? Who won the football game?",
        "expected": ["lookup"],
    },
    {
        "question": "Am I eligible for CMSC351? Also, what's the weather today?",
        "expected": ["check"],
    },
    {
        "question": "Find AI-related UMD courses and tell me a joke.",
        "expected": ["search"],
    },
]


def main():
    passed = 0

    for i, case in enumerate(CASES, start=1):
        question = case["question"]
        expected = case["expected"]

        print(f"\nTest {i}/{len(CASES)}: {question}")

        try:
            result = rewrite_and_route(question, history=[])

            routes = result["routes"]

            print(f"Rewritten: {result['rewritten_query']}")
            print(f"Routes: {routes}")
            print(f"Expected: {expected}")

            assert routes == expected, (
                f"Expected {expected}, got {routes}"
            )

            print("PASS")
            passed += 1

        except Exception as exc:
            print(f"FAIL: {exc}")

    print(f"\nResults: {passed}/{len(CASES)} passed")


if __name__ == "__main__":
    main()
