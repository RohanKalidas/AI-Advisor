
"""
(Because these tests are expensive and require live Gemini access, they are not run by default by pytest, their naming convention ensures the same)
Live Gemini tests for off-topic routing.

Run directly:
python -m pod3_retrieval.tests.offtopic_live_test
"""

from pod3_retrieval.router import rewrite_and_route


CASES = [
    "What's the weather today? What is cmsc250?",
    "Tell me a joke.",
    "What are prereqs for cmsc216? Who won the football game?",
]


def main():
    passed = 0

    for i, question in enumerate(CASES, start=1):
        print(f"\nTest {i}/3: {question}")

        try:
            result = rewrite_and_route(question, history=[])

            routes = result["routes"]

            print(f"Rewritten: {result['rewritten_query']}")
            print(f"Routes: {routes}")

            assert routes == ["off_topic"], (
                f"Expected ['off_topic'], got {routes}"
            )

            print("PASS")
            passed += 1

        except Exception as exc:
            print(f"FAIL: {exc}")

    print(f"\nResults: {passed}/3 passed")


if __name__ == "__main__":
    main()
