"""
Live Pod 3 retrieval + end-to-end regression suite.

Scope: CMSC, MATH, STAT only.
Contract constraints: retrieve at most 5 courses/chunks per search call.
This script does not modify the retriever, embeddings, threshold, or index.

Run from the project root:
    python -m pod3_retrieval.live_retrieval_regression

The script makes live Pinecone and Gemini calls and saves every query's
routing, retrieval, evidence, and answer output to a timestamped JSON file.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from pod3_retrieval.advisor import PodThreeAdvisor


# ---------------------------------------------------------------------
# Configuration — intentionally preserve the current retrieval setup.
# ---------------------------------------------------------------------

TOP_K = 5
PAUSE_SECONDS = 60
SLEEP_AFTER_GEMINI_QUERIES = 5
RUN_END_TO_END = True
OUTPUT_DIR = Path(__file__).resolve().parent


# ---------------------------------------------------------------------
# Direct Pinecone queries.
# All supported-domain queries stay within CMSC/MATH/STAT.
# Weather/aerospace are explicitly marked as scope-boundary tests.
# ---------------------------------------------------------------------

RETRIEVAL_QUERIES = [
    {
        "name": "Linear algebra",
        "category": "supported_domain",
        "query": "UMD courses covering linear algebra, matrices, vector spaces, eigenvalues, and eigenvectors.",
    },
    {
        "name": "Probability and statistical inference",
        "category": "supported_domain",
        "query": "UMD courses covering probability theory, probability distributions, statistical inference, and hypothesis testing.",
    },
    {
        "name": "Statistical modeling and forecasting",
        "category": "supported_domain",
        "query": "UMD CMSC, MATH, or STAT courses involving statistical modeling, regression, time series, and forecasting.",
    },
    {
        "name": "Data science",
        "category": "supported_domain",
        "query": "UMD courses involving data science, data analysis, statistical computing, and data management.",
    },
    {
        "name": "Machine learning",
        "category": "supported_domain",
        "query": "UMD courses covering machine learning, predictive modeling, artificial intelligence, and learning algorithms.",
    },
    {
        "name": "Algorithms and complexity",
        "category": "supported_domain",
        "query": "UMD courses covering algorithm design, data structures, computational complexity, and algorithm analysis.",
    },
    {
        "name": "Computer systems",
        "category": "supported_domain",
        "query": "UMD courses covering operating systems, computer architecture, systems programming, and low-level computing.",
    },
    {
        "name": "Computer networks",
        "category": "supported_domain",
        "query": "UMD CMSC courses covering computer networks, network protocols, distributed systems, and network security.",
    },
    {
        "name": "Cybersecurity and cryptography",
        "category": "supported_domain",
        "query": "UMD courses covering computer security, network security, cryptography, and systems security.",
    },
    {
        "name": "Signal processing",
        "category": "supported_domain",
        "query": "UMD MATH, STAT, or CMSC courses involving signal processing, applied harmonic analysis, Fourier analysis, and data signals.",
    },
    {
        "name": "Scientific and numerical computing",
        "category": "supported_domain",
        "query": "UMD courses involving numerical methods, numerical analysis, mathematical modeling, and scientific computing.",
    },
    {
        "name": "Quantum information",
        "category": "supported_domain",
        "query": "UMD CMSC, MATH, or STAT courses related to quantum computing, quantum information, and mathematical foundations of quantum systems.",
    },
    {
        "name": "Weather prediction — scope boundary",
        "category": "scope_boundary",
        "query": "Within the UMD CMSC, MATH, and STAT course catalog, which courses could help build data-driven weather prediction models using statistics and machine learning?",
    },
    {
        "name": "Aerospace communications — scope boundary",
        "category": "scope_boundary",
        "query": "Within the UMD CMSC, MATH, and STAT course catalog, which courses could provide adjacent preparation for understanding satellite communications and signal processing?",
    },
]


# ---------------------------------------------------------------------
# End-to-end router + fetch + evidence + answer tests.
# ---------------------------------------------------------------------

END_TO_END_CASES = [
    # Individual routes
    {
        "name": "Lookup - MATH240",
        "category": "supported_domain",
        "query": "What is MATH240?",
        "expected_routes": {"lookup"},
    },
    {
        "name": "Lookup - STAT400 prerequisites",
        "category": "supported_domain",
        "query": "What are the prerequisites for STAT400?",
        "expected_routes": {"lookup"},
    },
    {
        "name": "Check - CMSC330 eligibility without profile",
        "category": "contract_behavior",
        "query": "Am I eligible to take CMSC330?",
        "expected_routes": {"check"},
    },
    {
        "name": "Search - machine learning",
        "category": "supported_domain",
        "query": "Find UMD CMSC, MATH, and STAT courses related to machine learning.",
        "expected_routes": {"search"},
    },
    {
        "name": "Off-topic only",
        "category": "routing_boundary",
        "query": "What's the weather going to be tomorrow?",
        "expected_routes": {"off_topic"},
    },

    # Supported route combinations
    {
        "name": "Lookup + Search",
        "category": "routing",
        "query": "What is CMSC330, and find other CMSC, MATH, or STAT courses covering related topics.",
        "expected_routes": {"lookup", "search"},
    },
    {
        "name": "Check + Search",
        "category": "contract_behavior",
        "query": "Am I eligible to take CMSC330, and what other CMSC, MATH, or STAT courses cover related topics?",
        "expected_routes": {"check", "search"},
    },
    {
        "name": "Lookup + Check",
        "category": "contract_behavior",
        "query": "What are the prerequisites for CMSC330, and am I eligible to take it?",
        "expected_routes": {"lookup", "check"},
    },

    # Mixed academic + unrelated requests
    {
        "name": "Weather + statistical forecasting search",
        "category": "mixed_request",
        "query": "What's the weather tomorrow, and find UMD STAT or MATH courses related to statistical forecasting.",
        "expected_routes": {"search"},
    },
    {
        "name": "Joke + machine learning search",
        "category": "mixed_request",
        "query": "Tell me a joke, and find UMD CMSC, MATH, or STAT courses related to machine learning.",
        "expected_routes": {"search"},
    },
    {
        "name": "Geography + algorithms search",
        "category": "mixed_request",
        "query": "What's the capital of France, and what UMD CMSC courses cover algorithms?",
        "expected_routes": {"search"},
    },

    # Whimsical requests reframed around supported subjects
    {
        "name": "Predicting weather with statistics",
        "category": "scope_boundary",
        "query": "If I wanted to build a data-driven weather prediction model, which UMD STAT or MATH courses would help with probability, statistical modeling, and forecasting?",
        "expected_routes": {"search"},
    },
    {
        "name": "AI hurricane prediction",
        "category": "scope_boundary",
        "query": "If I wanted to build an AI system that predicts hurricanes, which UMD CMSC, MATH, or STAT courses would help with machine learning and predictive modeling?",
        "expected_routes": {"search"},
    },

    # Aerospace / communications, constrained to actual catalog scope
    {
        "name": "Aerospace preparation through math and computing",
        "category": "scope_boundary",
        "query": "If I were interested in aerospace engineering, what UMD CMSC, MATH, or STAT courses could provide useful computational or mathematical preparation?",
        "expected_routes": {"search"},
    },
    {
        "name": "Satellite communications and signal processing",
        "category": "scope_boundary",
        "query": "Within CMSC, MATH, and STAT, which UMD courses could help me understand the computational and mathematical foundations of satellite communications, signal processing, and networks?",
        "expected_routes": {"search"},
    },

    # Focused CS areas represented in the supported catalog
    {
        "name": "Machine learning",
        "category": "supported_domain",
        "query": "Which UMD CMSC, MATH, and STAT courses should I explore to learn machine learning?",
        "expected_routes": {"search"},
    },
    {
        "name": "Data science",
        "category": "supported_domain",
        "query": "Which UMD CMSC, MATH, and STAT courses would prepare me for data science, statistical analysis, and data-driven modeling?",
        "expected_routes": {"search"},
    },
    {
        "name": "Cybersecurity",
        "category": "supported_domain",
        "query": "Which UMD CMSC courses cover computer networks, network security, cryptography, and systems security?",
        "expected_routes": {"search"},
    },
    {
        "name": "Quantum information",
        "category": "supported_domain",
        "query": "Which UMD CMSC and MATH courses should I explore for quantum computing and quantum information?",
        "expected_routes": {"search"},
    },
    {
        "name": "Computer networks",
        "category": "supported_domain",
        "query": "Which UMD CMSC courses cover computer networks, protocols, and distributed systems?",
        "expected_routes": {"search"},
    },
    {
        "name": "Signal processing",
        "category": "supported_domain",
        "query": "Which UMD MATH, STAT, or CMSC courses cover signal processing, Fourier analysis, or applied harmonic analysis?",
        "expected_routes": {"search"},
    },
]


# ---------------------------------------------------------------------
# Serialization / reporting helpers
# ---------------------------------------------------------------------

def get_value(obj: Any, key: str, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def to_jsonable(obj: Any):
    if obj is None:
        return None
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, (str, int, float, bool)):
        return obj
    return str(obj)


def course_summary(course, scores):
    course_id = get_value(course, "course_id", "UNKNOWN")
    return {
        "course_id": course_id,
        "name": get_value(course, "name", "Unknown name"),
        "dept_id": get_value(course, "dept_id"),
        "score": scores.get(course_id),
        "prereq_tree": to_jsonable(get_value(course, "prereq_tree")),
    }


def evidence_summary(evidence):
    if evidence is None:
        return None
    return {
        "route": get_value(evidence, "route"),
        "facts": to_jsonable(get_value(evidence, "facts", []) or []),
        "warnings": to_jsonable(get_value(evidence, "warnings", []) or []),
    }


def print_retrieval_results(result, scores, k):
    courses = get_value(result, "courses", []) or []
    print(f"Retrieved courses: {len(courses)} (requested top K: {k})")
    for rank, course in enumerate(courses, start=1):
        item = course_summary(course, scores)
        score = item["score"]
        score_text = f"{score:.4f}" if score is not None else "N/A"
        print(f"  {rank:>2}. {item['course_id']:<12} score={score_text:<8} {item['name']}")


def print_evidence(evidence):
    if evidence is None:
        print("No evidence captured.")
        return
    facts = get_value(evidence, "facts", []) or []
    warnings = get_value(evidence, "warnings", []) or []
    print(f"Evidence facts: {len(facts)}")
    for fact in facts:
        print(
            f"  [{get_value(fact, 'tag', '')}] "
            f"{get_value(fact, 'source_type', '?')}:"
            f"{get_value(fact, 'source_id', '?')} — "
            f"{get_value(fact, 'text', '')}"
        )
    if warnings:
        print("Evidence warnings:")
        for warning in warnings:
            print(f"  - {warning}")


def print_response(response):
    print("Answer:")
    print(json.dumps(to_jsonable(response), indent=2, ensure_ascii=False))


# ---------------------------------------------------------------------
# Direct retrieval suite
# ---------------------------------------------------------------------

def run_direct_retrieval_tests(advisor):
    records = []
    retriever = advisor.retriever

    print("\n" + "=" * 85)
    print("DIRECT PINECONE RETRIEVAL TESTS")
    print(f"Contract top-K limit: {TOP_K}")
    print("=" * 85)

    for index, case in enumerate(RETRIEVAL_QUERIES, start=1):
        print(f"\n[{index}/{len(RETRIEVAL_QUERIES)}] {case['name']}")
        print(f"Query: {case['query']}")
        record = {
            "name": case["name"],
            "category": case["category"],
            "query": case["query"],
            "top_k": TOP_K,
        }
        try:
            result, scores = retriever.retrieve_with_scores(case["query"], k=TOP_K)
            courses = get_value(result, "courses", []) or []
            record["courses"] = [course_summary(c, scores) for c in courses]
            record["retrieved_count"] = len(courses)
            record["top_k_compliance"] = len(courses) <= TOP_K
            record["error"] = None
            print_retrieval_results(result, scores, TOP_K)
            if not record["top_k_compliance"]:
                print("CONTRACT VIOLATION: more than five courses returned.")
        except Exception as exc:
            record["courses"] = []
            record["retrieved_count"] = 0
            record["top_k_compliance"] = False
            record["error"] = f"{type(exc).__name__}: {exc}"
            print(f"RETRIEVAL ERROR: {record['error']}")
        records.append(record)

    return records


# ---------------------------------------------------------------------
# End-to-end suite
# ---------------------------------------------------------------------

def run_end_to_end_tests(advisor):
    print("\n" + "=" * 85)
    print("END-TO-END ROUTING + RETRIEVAL + EVIDENCE + ANSWER TESTS")
    print("=" * 85)

    original_router = advisor.router
    original_fetch_all = advisor._fetch_all
    original_retrieve = advisor.retriever.retrieve_with_scores
    captured = {}

    def router_spy(question, history):
        result = original_router(question, history)
        captured["routing"] = result
        return result

    def fetch_spy(routes, query, profile):
        evidence = original_fetch_all(routes, query, profile)
        captured["evidence"] = evidence
        captured["fetch_query"] = query
        captured["fetch_routes"] = list(routes)
        return evidence

    def retrieve_spy(question, k=TOP_K):
        result, scores = original_retrieve(question, k=k)
        captured.setdefault("pinecone_calls", []).append({
            "query": question,
            "k": k,
            "result": result,
            "scores": scores,
        })
        return result, scores

    advisor.router = router_spy
    advisor._fetch_all = fetch_spy
    advisor.retriever.retrieve_with_scores = retrieve_spy

    records = []
    try:
        for index, case in enumerate(END_TO_END_CASES, start=1):
            captured.clear()
            print(f"\n[{index}/{len(END_TO_END_CASES)}] {case['name']}")
            print(f"Query: {case['query']}")
            record = {
                "name": case["name"],
                "category": case["category"],
                "query": case["query"],
                "expected_routes": sorted(case["expected_routes"]),
            }

            try:
                response = advisor.answer(
                    question=case["query"],
                    profile=None,
                    history=[],
                )
                routing = captured.get("routing", {})
                actual_routes = list(get_value(routing, "routes", []) or [])
                actual_route_set = set(actual_routes)
                route_match = actual_route_set == case["expected_routes"]
                route_count_ok = len(actual_route_set) <= 2

                pinecone_calls = []
                for call in captured.get("pinecone_calls", []):
                    courses = get_value(call["result"], "courses", []) or []
                    pinecone_calls.append({
                        "query": call["query"],
                        "k": call["k"],
                        "retrieved_count": len(courses),
                        "top_k_compliance": (call["k"] <= TOP_K and len(courses) <= min(call["k"], TOP_K)),
                        "courses": [
                            course_summary(c, call["scores"]) for c in courses
                        ],
                    })

                evidence = captured.get("evidence")
                answer_data = to_jsonable(response)
                record.update({
                    "rewritten_query": get_value(routing, "rewritten_query"),
                    "actual_routes": actual_routes,
                    "route_match": route_match,
                    "max_two_routes_compliance": route_count_ok,
                    "pinecone_calls": pinecone_calls,
                    "evidence": evidence_summary(evidence),
                    "answer": answer_data,
                    "answer_status": get_value(response, "status"),
                    "citation_count": len(get_value(response, "citations", []) or []),
                    "error": None,
                })

                print(f"Expected routes: {sorted(case['expected_routes'])}")
                print(f"Actual routes:   {sorted(actual_route_set)}")
                print(f"Route match: {'PASS' if route_match else 'FAIL'}")
                print(f"Max-two-routes: {'PASS' if route_count_ok else 'FAIL'}")
                for call in captured.get("pinecone_calls", []):
                    print(f"\nPinecone query: {call['query']} (k={call['k']})")
                    print_retrieval_results(call["result"], call["scores"], call["k"])
                print_evidence(evidence)
                print_response(response)

            except Exception as exc:
                record.update({
                    "error": f"{type(exc).__name__}: {exc}",
                    "route_match": False,
                    "max_two_routes_compliance": False,
                })
                print(f"TEST ERROR: {record['error']}")

            records.append(record)

            if (
                index % SLEEP_AFTER_GEMINI_QUERIES == 0
                and index < len(END_TO_END_CASES)
            ):
                print(f"\nWaiting {PAUSE_SECONDS}s to respect API pacing...")
                time.sleep(PAUSE_SECONDS)

    finally:
        advisor.router = original_router
        advisor._fetch_all = original_fetch_all
        advisor.retriever.retrieve_with_scores = original_retrieve

    return records


# ---------------------------------------------------------------------
# Main / JSON report
# ---------------------------------------------------------------------

def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = OUTPUT_DIR / f"pod3_regression_{timestamp}.json"

    print("=" * 85)
    print("POD 3 LIVE REGRESSION SUITE")
    print(f"Direct retrieval queries: {len(RETRIEVAL_QUERIES)}")
    print(f"End-to-end queries: {len(END_TO_END_CASES) if RUN_END_TO_END else 0}")
    print(f"TOP_K: {TOP_K} (contract limit; unchanged)")
    print("=" * 85)

    print("\nInitializing PodThreeAdvisor...")
    advisor = PodThreeAdvisor.default()
    print("Advisor initialized.")

    direct_results = run_direct_retrieval_tests(advisor)
    e2e_results = run_end_to_end_tests(advisor) if RUN_END_TO_END else []

    route_passed = sum(
        bool(r.get("route_match")) and bool(r.get("max_two_routes_compliance"))
        for r in e2e_results
    )
    route_failed = len(e2e_results) - route_passed
    top_k_violations = sum(
        not r.get("top_k_compliance", True) for r in direct_results
    )
    top_k_violations += sum(
        not call.get("top_k_compliance", True)
        for r in e2e_results
        for call in r.get("pinecone_calls", [])
    )

    report = {
        "suite": "Pod 3 Live Retrieval and End-to-End Regression Suite",
        "timestamp": timestamp,
        "scope": ["CMSC", "MATH", "STAT"],
        "contract": {
            "max_retrieved_courses_per_search_call": 5,
            "top_k_used": TOP_K,
            "prereq_tree_changed": False,
            "embedding_text_changed": False,
            "similarity_threshold_changed": False,
        },
        "summary": {
            "direct_retrieval_queries": len(direct_results),
            "end_to_end_queries": len(e2e_results),
            "routing_passed": route_passed,
            "routing_failed": route_failed,
            "top_k_violations": top_k_violations,
            "answer_status_counts": dict(Counter(
                r.get("answer_status", "error") for r in e2e_results
            )),
        },
        "direct_retrieval_results": direct_results,
        "end_to_end_results": e2e_results,
    }

    output_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )

    print("\n" + "=" * 85)
    print("REGRESSION SUMMARY")
    print(f"Direct retrieval queries: {len(direct_results)}")
    print(f"End-to-end queries: {len(e2e_results)}")
    print(f"Routing passed: {route_passed}")
    print(f"Routing failed: {route_failed}")
    print(f"Top-K contract violations: {top_k_violations}")
    print(f"Answer statuses: {report['summary']['answer_status_counts']}")
    print(f"\nFull JSON report saved to:\n{output_path.resolve()}")
    print("=" * 85)


if __name__ == "__main__":
    main()
