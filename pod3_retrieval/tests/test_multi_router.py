# Multi-route router tests, to ensure that queries with multiple intents are handled correctly.

import json
from types import SimpleNamespace

import pytest

from pod3_retrieval.router import rewrite_and_route


class FakeClient:
    def __init__(self, text=None, exc=None):
        self.calls = []
        self._text = text
        self._exc = exc
        self.models = self

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)

        if self._exc:
            raise self._exc

        return SimpleNamespace(text=self._text)


@pytest.mark.parametrize(
    "question, rewritten_query, routes",
    [
        (
            "Am I eligible for CMSC351, and what are its prerequisites?",
            "Check eligibility for CMSC351 and retrieve its prerequisites.",
            ["check", "lookup"],
        ),
        (
            "Recommend AI courses and tell me how many credits CMSC330 carries.",
            "Recommend AI courses and retrieve the credit count for CMSC330.",
            ["search", "lookup"],
        ),
        (
            "Can I take CMSC420, and recommend alternatives if I am not eligible?",
            "Check eligibility for CMSC420 and recommend alternatives if needed.",
            ["check", "search"],
        ),
    ],
)
def test_multi_route_queries(question, rewritten_query, routes):
    """A query with two distinct intents should preserve both routes."""

    response = {
        "rewritten_query": rewritten_query,
        "routes": routes,
    }

    client = FakeClient(text=json.dumps(response))

    result = rewrite_and_route(
        question,
        client=client,
        history=[],
    )

    assert result["routes"] == routes
    assert result["rewritten_query"] == rewritten_query
    assert result["fallback_reason"] is None
    assert len(client.calls) == 1


def test_multiple_courses_same_intent_stays_single_route():
    """Mentioning multiple courses does not automatically mean multiple routes."""

    question = "What are the prerequisites for CMSC351 and CMSC330?"

    response = {
        "rewritten_query": (
            "Retrieve the prerequisites for CMSC351 and CMSC330."
        ),
        "routes": ["lookup"],
    }

    client = FakeClient(text=json.dumps(response))

    result = rewrite_and_route(
        question,
        client=client,
        history=[],
    )

    assert result["routes"] == ["lookup"]
    assert len(result["routes"]) == 1
    assert result["fallback_reason"] is None


def test_single_route_query_still_works():
    """Existing single-route behavior should remain supported."""

    question = "Recommend upper-level AI courses."

    response = {
        "rewritten_query": "Find upper-level courses related to AI.",
        "routes": ["search"],
    }

    client = FakeClient(text=json.dumps(response))

    result = rewrite_and_route(
        question,
        client=client,
        history=[],
    )

    assert result["routes"] == ["search"]
    assert result["fallback_reason"] is None
@pytest.mark.parametrize(
    "question, routes",
    [
        (
            "What are the prerequisites for CMSC216? Also tell me a joke.",
            ["lookup"],
        ),
        (
            "Am I eligible for CMSC351? What's the weather?",
            ["check"],
        ),
        (
            "Find AI-related UMD courses and tell me a joke.",
            ["search"],
        ),
        (
            "Tell me a joke.",
            ["off_topic"],
        ),
    ],
)
def test_off_topic_mixed_with_academic_query(question, routes):
    """Academic intent takes priority over unrelated requests."""

    response = {
        "rewritten_query": question,
        "routes": routes,
    }

    client = FakeClient(text=json.dumps(response))

    result = rewrite_and_route(
        question,
        client=client,
        history=[],
    )

    assert result["routes"] == routes
    assert result["fallback_reason"] is None


@pytest.mark.parametrize(
    "routes_value, expected",
    [
        (["lookup", "off_topic"], ["lookup"]),
        (["off_topic", "check"], ["check"]),
        (["search", "off_topic"], ["search"]),
        (["check", "lookup", "off_topic"], ["check", "lookup"]),
        (["off_topic"], ["off_topic"]),
    ],
)
def test_off_topic_is_filtered_from_academic_routes(routes_value, expected):
    """off_topic is removed whenever an academic route is present."""

    response = {
        "rewritten_query": "Test query",
        "routes": routes_value,
    }

    client = FakeClient(text=json.dumps(response))

    result = rewrite_and_route(
        "Test query",
        client=client,
        history=[],
    )

    assert result["routes"] == expected
    assert result["fallback_reason"] is None
