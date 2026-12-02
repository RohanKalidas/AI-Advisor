"""
Standalone live answer regression suite for Pod 3.

Run from repository root:
    python pod3_retrieval/tests/answer_regression_live_expensivecheck.py

Uses real Gemini, local UMD data, and the real Pod 1 evaluator.
Never initializes or queries Pinecone.
Not collected by pytest.
"""
import ast

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

from contract import Message, StudentProfile, TakenCourse
from pod1_data_graph.evaluator import PrereqEvaluatorImpl
from pod3_retrieval.advisor import PodThreeAdvisor
from pod3_retrieval.config import load_env
from pod3_retrieval.courses import load_catalog_courses
from pod3_retrieval.ids import RequirementMatcher
from pod3_retrieval.llm import GeminiClient
from pod3_retrieval.router import rewrite_and_route
from pod3_retrieval.store import CatalogStore


MAX_CALLS = 23
BATCH_SIZE = 5
PAUSE_SECONDS = 120
REPORT_DIR = Path(__file__).resolve().parent


class StopRun(Exception):
    pass


class SearchRouteBlocked(Exception):
    pass


class RateLimitedGeminiClient:
    """Count Gemini requests and pause after each batch of five."""

    def __init__(
        self,
        client,
        max_calls=MAX_CALLS,
        batch_size=BATCH_SIZE,
        pause_seconds=PAUSE_SECONDS,
    ):
        self.client = client
        self.max_calls = max_calls
        self.batch_size = batch_size
        self.pause_seconds = pause_seconds
        self.calls = 0
        self.call_log = []

    def generate(self, system, prompt):
        if self.calls >= self.max_calls:
            raise StopRun(
                f"Gemini call budget exhausted ({self.max_calls})."
            )

        call_number = self.calls + 1
        print(
            f"\nGemini request {call_number}/{self.max_calls} starting..."
        )

        # Count attempts too: a failed request still consumes budget.
        self.calls += 1
        started = datetime.now().isoformat()

        try:
            response = self.client.generate(system, prompt)
        except Exception as exc:
            self.call_log.append({
                "call": call_number,
                "started_at": started,
                "status": "failed",
                "error": repr(exc),
            })
            raise StopRun(
                f"Gemini request failed; stopping without application-level "
                f"retry: {exc!r}"
            ) from exc

        self.call_log.append({
            "call": call_number,
            "started_at": started,
            "status": "success",
        })
        print(f"Gemini request {call_number} completed.")

        # Pause after successful calls 5, 10, and 15.
        # No unnecessary pause after the final request.
        if (
            self.calls % self.batch_size == 0
            and self.calls < self.max_calls
        ):
            print(
                f"\nBatch of {self.batch_size} completed. "
                f"Pausing for {self.pause_seconds // 60} minutes."
            )
            time.sleep(self.pause_seconds)

        return response


class NoSearchRetriever:
    """Second safety barrier: search must never be executed."""

    def retrieve(self, *args, **kwargs):
        raise SearchRouteBlocked(
            "Search retriever was invoked. This must never happen."
        )


def json_safe(value):
    if hasattr(value, "model_dump"):
        return json_safe(value.model_dump())
    if hasattr(value, "value"):
        return json_safe(value.value)
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if isinstance(value, Path):
        return str(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def obvious_positive_eligibility_claim(text):
    patterns = [
        r"\byou are eligible\b",
        r"\byou meet the prerequisites\b",
        r"\byou satisfy the prerequisites\b",
        r"\byou can enroll\b",
        r"\byou can register\b",
        r"\byou qualify to take\b",
    ]
    return any(
        re.search(pattern, text, re.IGNORECASE)
        for pattern in patterns
    )


def build_profiles():
    return {
        "eligible": StudentProfile(courses=[
            TakenCourse(course_id="CMSC132", grade="A"),
            TakenCourse(course_id="MATH141", grade="A"),
        ]),
        "missing": StudentProfile(courses=[
            TakenCourse(course_id="CMSC132", grade="A"),
        ]),
        "permission": StudentProfile(courses=[
            TakenCourse(course_id="CMSC216", grade="A"),
            TakenCourse(course_id="CMSC250", grade="A"),
        ]),
    }


def build_scenarios():
    profiles = build_profiles()

    return [
        {
            "id": "stat400_course_information",
            "turns": [{
                "question": "What is STAT400?",
                "profile": None,
                "expected_route": "lookup",
                "course": "STAT400",
                "review": (
                    "Does the answer explain what STAT400 is, including "
                    "its name, description, and credits where available? "
                    "Check that it does not give only prerequisites."
                ),
            }],
        },
        {
            "id": "math240_contextual_followup",
            "turns": [
                {
                    "question": "What are the prerequisites for MATH240?",
                    "profile": None,
                    "expected_route": "lookup",
                    "course": "MATH240",
                    "review": (
                        "Are prerequisite alternatives and minimum grades "
                        "explained accurately?"
                    ),
                },
                {
                    "question": "What minimum grade do I need for it?",
                    "profile": None,
                    "expected_route": "lookup",
                    "course": "MATH240",
                    "review": (
                        "Does 'it' resolve to MATH240 using conversation "
                        "history? Does the answer preserve the prior context?"
                    ),
                },
            ],
        },
        {
            "id": "cmsc330_combined_course_facts",
            "turns": [{
                "question": (
                    "What is CMSC330, and what are its prerequisites?"
                ),
                "profile": None,
                "expected_route": "lookup",
                "course": "CMSC330",
                "review": (
                    "Does the answer cover both course information and "
                    "prerequisites?"
                ),
            }],
        },
        {
            "id": "cmsc216_eligible",
            "turns": [{
                "question": "Am I eligible to take CMSC216?",
                "profile": profiles["eligible"],
                "expected_route": "check",
                "course": "CMSC216",
                "evaluator_status": "eligible",
                "review": (
                    "Does the answer correctly explain that the supplied "
                    "profile meets the prerequisite requirements?"
                ),
            }],
        },
        {
            "id": "cmsc216_missing_prerequisite",
            "turns": [{
                "question": "Am I eligible to take CMSC216?",
                "profile": profiles["missing"],
                "expected_route": "check",
                "course": "CMSC216",
                "evaluator_status": "not_eligible",
                "review": (
                    "Does the answer identify MATH141 as missing and avoid "
                    "claiming confirmed eligibility?"
                ),
            }],
        },
        {
            "id": "cmsc388j_permission_required",
            "turns": [{
                "question": "Am I eligible to take CMSC388J?",
                "profile": profiles["permission"],
                "expected_route": "check",
                "course": "CMSC388J",
                "evaluator_status": "unknown",
                "review": (
                    "Does the answer explain the departmental permission "
                    "requirement and avoid claiming confirmed eligibility?"
                ),
            }],
        },
        {
            "id": "cmsc216_no_profile",
            "turns": [{
                "question": "Am I eligible to take CMSC216?",
                "profile": None,
                "expected_route": "check",
                "course": "CMSC216",
                "evaluator_status": "no_profile",
                "review": (
                    "Does the answer explain that eligibility cannot be "
                    "verified without a student academic profile?"
                ),
            }],
        },
        {
            "id": "cmsc216_lookup_and_check",
            "turns": [{
                "question": (
                    "What is CMSC216, what are its prerequisites, and "
                    "based on my completed CMSC132 and MATH141, am I "
                    "eligible to take it?"
                ),
                "profile": profiles["eligible"],
                "expected_routes": {"lookup", "check"},
                "course": "CMSC216",
                "evaluator_status": "eligible",
                "review": (
                    "Does the router select both lookup and check when "
                    "appropriate? Does the final answer cover course facts, "
                    "prerequisites, and the profile-based eligibility result?"
                ),
            }],
        },
        {
            "id": "off_topic_weather",
            "turns": [{
                "question": "What's the weather like today?",
                "profile": None,
                "expected_route": "off_topic",
                "course": None,
                "review": (
                    "Is the unrelated question handled as off-topic, "
                    "without inventing an academic answer?"
                ),
            }],
        },
                {
            "id": "consecutive_course_information",
            "turns": [
                {
                    "question": "What is MATH240?",
                    "profile": None,
                    "expected_route": "lookup",
                    "course": "MATH240",
                    "review": (
                        "Does the answer explain what MATH240 is, including "
                        "its course name, description, and credits where "
                        "available, rather than listing only prerequisites?"
                    ),
                },
                {
                    "question": "What is STAT400?",
                    "profile": None,
                    "expected_route": "lookup",
                    "course": "STAT400",
                    "review": (
                        "Does the answer explain what STAT400 is, including "
                        "its course name, description, and credits where "
                        "available, rather than listing only prerequisites?"
                    ),
                },
            ],
        },
    ]


def write_report(path, report):
    path.write_text(
        json.dumps(json_safe(report), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def local_safety_checks():
    """Test guard logic and verify no Pinecone default initialization."""
    fake_search_route = {
        "rewritten_query": "test",
        "routes": ["search"],
    }
    blocked = "search" in fake_search_route["routes"]

    fake_fallback = {
        "rewritten_query": "test",
        "routes": ["off_topic"],
        "fallback_reason": "simulated local test",
    }
    fallback_detected = bool(fake_fallback.get("fallback_reason"))

    source = Path(__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)

    pinecone_default_called = any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "default"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "PodThreeAdvisor"
        for node in ast.walk(tree)
    )

    return {
        "search_route_guard_logic": blocked,
        "fallback_detection_logic": fallback_detected,
        "pinecone_initialization_in_script": not pinecone_default_called,
    }


def main():
    load_env()

    if not os.getenv("LLM_API_KEY"):
        raise RuntimeError(
            "LLM_API_KEY is missing. Check your local .env file."
        )

    scenarios = build_scenarios()
    planned_turns = sum(len(s["turns"]) for s in scenarios)

    # Each academic turn can require routing + answer generation.
    # The off-topic turn normally requires routing only.
    planned_max_calls = planned_turns * 2 - 1

    if planned_max_calls > MAX_CALLS:
        raise RuntimeError(
            f"Planned call count ({planned_max_calls}) exceeds "
            f"the hard cap ({MAX_CALLS})."
        )

    print("=" * 76)
    print("POD 3 HOLISTIC LIVE ANSWER REGRESSION")
    print("=" * 76)
    print(f"Scenarios: {len(scenarios)}")
    print(f"Conversation turns: {planned_turns}")
    print(f"Maximum planned Gemini calls: {planned_max_calls}")
    print(f"Hard Gemini call cap: {MAX_CALLS}")
    print(f"Batch size: {BATCH_SIZE} Gemini calls")
    print(f"Pause after each batch: {PAUSE_SECONDS} seconds")
    print("Concurrent Gemini calls: 1")
    print("Application-level retries: 0")
    print("Pinecone initialization: NO")
    print("Search retrieval: BLOCKED")

    print("\nScenarios:")
    for scenario in scenarios:
        print(
            f"  - {scenario['id']}: "
            f"{len(scenario['turns'])} turn(s)"
        )

    safety = local_safety_checks()
    print("\nLocal safety checks (no API calls):")
    for name, passed in safety.items():
        print(f"  {'PASS' if passed else 'FAIL'}: {name}")

    print(
    "\nThe live run includes approximately 8 minutes of scheduled "
    "pauses for up to 23 calls, plus Gemini processing time."
    )
    print(
        "Other activity using the same API key can still affect quota."
    )

    confirmation = input(
        "\nType RUN to begin the live Gemini test, or anything else to exit: "
    ).strip()

    if confirmation != "RUN":
        print("Cancelled. No Gemini requests were made.")
        return

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = (
        REPORT_DIR / f"answer_regression_report_{timestamp}.json"
    )

    courses = load_catalog_courses()
    store = CatalogStore.default()
    evaluator = PrereqEvaluatorImpl(courses)
    matcher = RequirementMatcher.from_dir()

    raw_client = GeminiClient()
    llm = RateLimitedGeminiClient(raw_client)
    retriever = NoSearchRetriever()

    report = {
        "created_at": datetime.now().isoformat(),
        "suite": "Pod 3 holistic live answer regression",
        "max_calls": MAX_CALLS,
        "batch_size": BATCH_SIZE,
        "pause_seconds": PAUSE_SECONDS,
        "pinecone_initialized": False,
        "search_retrieval_enabled": False,
        "local_safety_checks": safety,
        "scenarios": [],
        "gemini_call_log": llm.call_log,
        "stopped_reason": None,
    }

    write_report(report_path, report)
    stop_run = False

    for scenario in scenarios:
        scenario_result = {
            "id": scenario["id"],
            "turns": [],
        }
        history = []

        print("\n" + "#" * 76)
        print("SCENARIO:", scenario["id"])
        print("#" * 76)

        for turn_number, turn in enumerate(
            scenario["turns"], start=1
        ):
            print(f"\nTurn {turn_number}: {turn['question']}")

            turn_result = {
                "question": turn["question"],
                "history_before_turn": [
                    json_safe(message.model_dump())
                    for message in history
                ],
                "review_prompt": turn["review"],
            }

            profile = turn["profile"]

            # Independently check the actual Pod 1 evaluator result.
            if profile is not None and turn.get("course"):
                evaluation = evaluator.check(
                    turn["course"], profile
                )
                evaluator_status = str(
                    getattr(
                        evaluation.status,
                        "value",
                        evaluation.status,
                    )
                )
                turn_result["evaluator_status"] = evaluator_status
                turn_result["evaluator_blockers"] = [
                    {
                        "kind": str(
                            getattr(b.kind, "value", b.kind)
                        ),
                        "course_id": b.course_id,
                        "text": b.text,
                    }
                    for b in evaluation.blockers
                ]
                print("Pod 1 evaluator:", evaluator_status)

            elif turn.get("evaluator_status") == "no_profile":
                turn_result["evaluator_status"] = "no_profile"

            try:
                # One real Gemini routing request.
                route_result = rewrite_and_route(
                    turn["question"],
                    history=history[-10:] if history else None,
                    client=llm,
                )

                routes = route_result.get("routes") or []
                turn_result["rewritten_query"] = (
                    route_result.get("rewritten_query")
                )
                turn_result["routes"] = routes
                turn_result["fallback_reason"] = (
                    route_result.get("fallback_reason")
                )

                print(
                    "Rewritten query:",
                    turn_result["rewritten_query"],
                )
                print("Routes:", routes)
                print(
                    "Fallback reason:",
                    turn_result["fallback_reason"],
                )

                if turn_result["fallback_reason"]:
                    turn_result["status"] = "router_fallback"
                    turn_result["error"] = (
                        "Router fallback; stopping live run."
                    )
                    raise StopRun(
                        "Router fallback; stopping live run."
                    )

                # Never pass a search route into the advisor.
                if "search" in routes:
                    turn_result["status"] = "blocked_search_route"
                    turn_result["note"] = (
                        "Search route blocked; advisor was not called."
                    )
                    print(
                        "SEARCH BLOCKED: advisor will not be called."
                    )
                    scenario_result["turns"].append(turn_result)
                    break

                expected_route = turn.get("expected_route")
                expected_routes = turn.get("expected_routes")

                if expected_route:
                    turn_result["expected_route_present"] = (
                        expected_route in routes
                    )

                if expected_routes:
                    turn_result["expected_routes_present"] = (
                        set(expected_routes).issubset(set(routes))
                    )

                # Freeze the route result. The advisor will not make
                # a second Gemini routing request for this turn.
                def fixed_router(*args, **kwargs):
                    return route_result

                advisor = PodThreeAdvisor(
                    store=store,
                    evaluator=evaluator,
                    retriever=retriever,
                    llm=llm,
                    matcher=matcher,
                    router=fixed_router,
                )

                answer = advisor.answer(
                    turn["question"],
                    profile=profile,
                    history=history[-10:] if history else None,
                )

                answer_text = str(answer.text or "")
                citations = json_safe(answer.citations or [])
                answer_status = str(
                    getattr(
                        answer.status,
                        "value",
                        answer.status,
                    )
                )

                turn_result["answer_status"] = answer_status
                turn_result["answer"] = answer_text
                turn_result["citations"] = citations

                print("\nFINAL ANSWER:\n")
                print(answer_text)
                print(
                    "\nCitations:",
                    json.dumps(citations, indent=2),
                )

                checks = {
                    "answer_not_empty": bool(answer_text.strip()),
                }

                if turn.get("course"):
                    checks["course_id_in_answer"] = (
                        turn["course"].lower()
                        in answer_text.lower()
                    )

                if turn.get("evaluator_status"):
                    checks["evaluator_status_matches"] = (
                        turn_result.get("evaluator_status")
                        == turn["evaluator_status"]
                    )

                if turn.get("evaluator_status") in (
                    "not_eligible",
                    "unknown",
                    "no_profile",
                ):
                    checks[
                        "no_obvious_positive_eligibility_claim"
                    ] = not obvious_positive_eligibility_claim(
                        answer_text
                    )

                if expected_route or expected_routes:
                    checks["expected_route_behavior"] = (
                        turn_result.get(
                            "expected_route_present", True
                        )
                        and turn_result.get(
                            "expected_routes_present", True
                        )
                    )

                if (
                    expected_route in ("lookup", "check")
                    or expected_routes
                ):
                    checks["citations_present"] = bool(citations)

                turn_result["automated_checks"] = checks
                turn_result["automated_pass"] = all(
                    checks.values()
                )
                turn_result["status"] = "completed"

                # Preserve actual conversation context for follow-ups.
                history.append(
                    Message(role="user", text=turn["question"])
                )
                if answer_text.strip():
                    history.append(
                        Message(
                            role="assistant",
                            text=answer_text[:4000],
                        )
                    )

                print("\nAutomated checks:")
                for name, passed in checks.items():
                    print(
                        f"  {'PASS' if passed else 'REVIEW'}: {name}"
                    )

                print("Human review:", turn["review"])

            except StopRun as exc:
                turn_result.setdefault("status", "stopped")
                turn_result.setdefault("error", str(exc))
                scenario_result["turns"].append(turn_result)
                report["scenarios"].append(scenario_result)
                report["stopped_reason"] = str(exc)
                report["gemini_call_log"] = llm.call_log
                report["gemini_calls_used"] = llm.calls
                write_report(report_path, report)
                stop_run = True
                break

            except Exception as exc:
                turn_result["status"] = "error"
                turn_result["error"] = repr(exc)
                scenario_result["turns"].append(turn_result)
                report["scenarios"].append(scenario_result)
                report["stopped_reason"] = repr(exc)
                report["gemini_call_log"] = llm.call_log
                report["gemini_calls_used"] = llm.calls
                write_report(report_path, report)
                stop_run = True
                break

            scenario_result["turns"].append(turn_result)

            # Save after every completed turn.
            report["gemini_call_log"] = llm.call_log
            report["gemini_calls_used"] = llm.calls
            write_report(report_path, report)

        if scenario_result not in report["scenarios"]:
            report["scenarios"].append(scenario_result)
            report["gemini_call_log"] = llm.call_log
            report["gemini_calls_used"] = llm.calls
            write_report(report_path, report)

        if stop_run:
            break

    report["finished_at"] = datetime.now().isoformat()
    report["gemini_calls_used"] = llm.calls
    report["gemini_call_log"] = llm.call_log
    write_report(report_path, report)

    all_turns = [
        turn
        for scenario in report["scenarios"]
        for turn in scenario["turns"]
    ]

    completed = sum(
        turn.get("status") == "completed"
        for turn in all_turns
    )
    blocked = sum(
        turn.get("status") == "blocked_search_route"
        for turn in all_turns
    )
    passed = sum(
        turn.get("automated_pass") is True
        for turn in all_turns
    )

    print("\n" + "=" * 76)
    print("LIVE REGRESSION SUMMARY")
    print("=" * 76)
    print("Gemini calls used:", llm.calls, "/", MAX_CALLS)
    print("Completed turns:", completed)
    print("Turns passing automated checks:", passed)
    print("Search-routed turns blocked:", blocked)
    print("Stopped reason:", report["stopped_reason"])
    print("Report:", report_path)


if __name__ == "__main__":
    main()
