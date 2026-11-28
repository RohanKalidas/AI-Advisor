# tests testing single-route functionality of the router
import sys
from types import SimpleNamespace

from pod3_retrieval import ids, router
from pod3_retrieval.router import build_prompt, normalize_course_ids, rewrite_and_route


class FakeClient:
    def __init__(self, text=None, exc=None):
        self.calls = []
        self._text, self._exc = text, exc
        self.models = self

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        if self._exc:
            raise self._exc
        return SimpleNamespace(text=self._text)


def test_router_reuses_ids_normalization():
    assert router.normalize_course_ids is ids.normalize_course_ids
    assert router.COURSE_ID_PATTERN is ids.COURSE_ID_PATTERN
    assert normalize_course_ids("prereqs for cmsc 351 and math141h?") == "prereqs for CMSC351 and MATH141H?"


def test_router_does_not_import_streamlit():
    import subprocess
    code = "import sys, pod3_retrieval.router; assert 'streamlit' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True)


def test_happy_path():
    client = FakeClient(
        '{"rewritten_query": " What are the prerequisites for CMSC351? ", '
        '"routes": ["Lookup"]}'
    )
    out = rewrite_and_route(
        "prereqs for it?",
        [{"role": "user", "text": "CMSC351"}],
        client=client,
    )
    assert out == {
        "rewritten_query": "What are the prerequisites for CMSC351?",
        "routes": ["lookup"],
        "fallback_reason": None,
    }
    assert "user: CMSC351" in client.calls[0]["contents"]


def test_empty_question_skips_llm():
    client = FakeClient("{}")
    out = rewrite_and_route("   ", client=client)
    assert out["routes"] == ["off_topic"] and out["fallback_reason"] is None
    assert client.calls == []


def test_invalid_route_and_blank_rewrite_fall_back_per_field():
    out = rewrite_and_route(
        "hi",
        client=FakeClient(
            '{"rewritten_query": "", "routes": ["weather"]}'
        ),
    )
    assert out == {
        "rewritten_query": "hi",
        "routes": ["off_topic"],
        "fallback_reason": None,
    }


def test_llm_error_falls_back_with_reason():
    out = rewrite_and_route("q", client=FakeClient(exc=RuntimeError("boom")))
    assert out["rewritten_query"] == "q" and out["routes"] == ["off_topic"]
    assert out["fallback_reason"]


def test_non_json_or_non_object_falls_back_with_reason():
    for text in ("not json", "[1, 2]", None):
        out = rewrite_and_route("q", client=FakeClient(text))
        assert out["routes"] == ["off_topic"] and out["fallback_reason"]


def test_missing_api_key(monkeypatch):
    monkeypatch.setattr(router, "_default_client", None)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    out = rewrite_and_route("q")
    assert out["routes"] == ["off_topic"] and "LLM_API_KEY" in out["fallback_reason"]


def test_build_prompt_empty_history():
    assert "(No previous conversation)" in build_prompt("q")
