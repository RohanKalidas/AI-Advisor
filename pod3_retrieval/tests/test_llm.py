import httpx
import pytest
from google.genai import errors
from pod3_retrieval.llm import GeminiClient, LLMTruncated, LLMUnavailable, thinking_config_for


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    """Retry backoff would otherwise really sleep in every test that hits a retryable error."""
    monkeypatch.setattr("pod3_retrieval.llm.time.sleep", lambda _: None)


class FakeResp:
    def __init__(self, text, finish_reason="STOP"):
        self.text = text
        self.candidates = [type("Cand", (), {"finish_reason": finish_reason})()]


class FakeModels:
    def __init__(self, result=None, exc=None):
        self.result, self.exc, self.calls = result, exc, []

    def generate_content(self, model, contents, config):
        self.calls.append((model, contents, config))
        if self.exc:
            raise self.exc
        return self.result


class FakeSDK:
    def __init__(self, models):
        self.models = models


def make(result=None, exc=None):
    c = GeminiClient(api_key="test-key", model="test-model", backup_model="")
    models = FakeModels(result, exc)
    c._client = FakeSDK(models)
    return c, models


def test_returns_text_and_sends_system_prompt():
    c, models = make(FakeResp("CMSC351 is Algorithms [S1]."))
    assert c.generate("SYSTEM", "QUESTION") == "CMSC351 is Algorithms [S1]."
    model, contents, config = models.calls[0]
    assert model == "test-model" and contents == "QUESTION"
    assert config.system_instruction == "SYSTEM"
    assert config.thinking_config is None   # unknown model: no override


def test_success_calls_model_exactly_once():
    c, models = make(FakeResp("CMSC351 is Algorithms."))
    assert c.generate("s", "p") == "CMSC351 is Algorithms."
    assert len(models.calls) == 1


def test_no_system_prompt_and_json_mode():
    c = GeminiClient(api_key="k", model="test-model", response_mime_type="application/json")
    models = FakeModels(FakeResp('{"a": 1}'))
    c._client = FakeSDK(models)
    assert c.generate("", "PROMPT") == '{"a": 1}'
    _, contents, config = models.calls[0]
    assert contents == "PROMPT"
    assert config.system_instruction is None
    assert config.response_mime_type == "application/json"


def test_empty_response_returns_empty_string():
    c, _ = make(FakeResp(None))
    assert c.generate("s", "p") == ""


def test_thinking_config_follows_model():
    assert thinking_config_for("gemini-2.5-flash").thinking_budget == 0
    assert thinking_config_for("gemini-2.5-flash-lite").thinking_budget == 0
    assert thinking_config_for("gemini-2.5-pro").thinking_budget == 128
    assert thinking_config_for("gemini-3.1-flash-lite").thinking_level == "LOW"
    assert thinking_config_for("some-other-model") is None


def test_client_applies_thinking_config_to_selected_model():
    c = GeminiClient(api_key="k", model="gemini-2.5-flash")
    assert c._config["thinking_config"].thinking_budget == 0


def test_max_tokens_is_a_failure_not_an_answer():
    c, _ = make(FakeResp("CMSC351 is Algor", finish_reason="FinishReason.MAX_TOKENS"))
    with pytest.raises(LLMTruncated):
        c.generate("s", "p")


def test_rate_limit_raises_unavailable():
    c, _ = make(exc=errors.ClientError(429, {"error": {"message": "quota"}}))
    with pytest.raises(LLMUnavailable):
        c.generate("s", "p")


def test_rate_limit_then_success_retries_once():
    class FlakyModels(FakeModels):
        def generate_content(self, model, contents, config):
            self.calls.append((model, contents, config))
            if len(self.calls) == 1:
                raise errors.ClientError(429, {"error": {"message": "quota"}})
            return self.result

    c = GeminiClient(api_key="test-key", model="test-model")
    models = FlakyModels(FakeResp("CMSC351 is Algorithms [S1]."))
    c._client = FakeSDK(models)

    assert c.generate("s", "p") == "CMSC351 is Algorithms [S1]."
    assert len(models.calls) == 2


def test_server_error_raises_unavailable():
    c, _ = make(exc=errors.ServerError(503, {"error": {"message": "down"}}))
    with pytest.raises(LLMUnavailable):
        c.generate("s", "p")


def test_network_error_raises_unavailable():
    c, _ = make(exc=httpx.ConnectError("no network"))
    with pytest.raises(LLMUnavailable):
        c.generate("s", "p")


def test_bad_request_is_not_swallowed():
    c, _ = make(exc=errors.ClientError(400, {"error": {"message": "bad"}}))
    with pytest.raises(errors.ClientError):
        c.generate("s", "p")


def test_missing_key_fails_loudly(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="LLM_API_KEY"):
        GeminiClient()


class Models(FakeModels):
    """Each model name maps to the error it raises or the response it gives."""
    def __init__(self, **by_model):
        super().__init__()
        self.by_model = {k.replace("_", "-"): v for k, v in by_model.items()}

    def generate_content(self, model, contents, config):
        self.calls.append((model, contents, config))
        r = self.by_model[model]
        if isinstance(r, Exception):
            raise r
        return r


BUSY = errors.ServerError(503, {"error": {"message": "high demand"}})


def with_backup(backup="gemini-3.6-flash", **by_model):
    c = GeminiClient(api_key="k", model="main", backup_model=backup, response_mime_type="application/json")
    c._client = FakeSDK(Models(**by_model))
    return c, c._client.models


@pytest.mark.parametrize("problem", [BUSY, errors.ClientError(429, {"error": {"message": "quota"}}), httpx.ConnectError("down")])
def test_a_busy_model_is_replaced_by_the_backup(problem):
    c, models = with_backup(main=problem, **{"gemini-3.6-flash": FakeResp("ok")})
    assert c.generate("S", "P") == "ok"
    assert [m for m, *_ in models.calls] == ["main", "main", "gemini-3.6-flash"]
    config = models.calls[-1][2]
    assert config.system_instruction == "S" and config.response_mime_type == "application/json"
    assert config.thinking_config.thinking_level == "LOW"          # the backup's own setting, not the main model's


def test_a_timeout_goes_straight_to_the_backup():
    c, models = with_backup(main=httpx.ReadTimeout("slow"), **{"gemini-3.6-flash": FakeResp("ok")})
    assert c.generate("S", "P") == "ok" and len(models.calls) == 2


@pytest.mark.parametrize("problem", [BUSY, errors.ClientError(404, {"error": {"message": "retired"}})])
def test_both_models_failing_is_still_unavailable(problem):
    c, _ = with_backup(main=BUSY, **{"gemini-3.6-flash": problem})
    with pytest.raises(LLMUnavailable):
        c.generate("S", "P")


def test_a_working_model_never_calls_the_backup():
    c, models = with_backup(main=FakeResp("ok"))
    assert c.generate("S", "P") == "ok" and len(models.calls) == 1


def test_a_bad_key_does_not_reach_the_backup():
    c, models = with_backup(main=errors.ClientError(400, {"error": {"message": "bad key"}}))
    with pytest.raises(errors.ClientError):
        c.generate("S", "P")
    assert len(models.calls) == 1


def test_backup_settings(monkeypatch):
    name = lambda model="main": GeminiClient(api_key="k", model=model).backup_model
    monkeypatch.delenv("GEMINI_BACKUP_MODEL", raising=False)
    assert name() == "gemini-3.6-flash" and name("gemini-3.6-flash") == ""       # never its own backup
    monkeypatch.setenv("GEMINI_BACKUP_MODEL", "")
    assert name() == ""
