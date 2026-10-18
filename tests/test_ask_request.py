import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import contract as c
from pydantic import ValidationError

msg = lambda i, role="user": c.Message(role=role, text=f"message {i}")


def _rejected(**kw):
    try:
        c.AskRequest(**kw)
    except ValidationError:
        return True
    return False


def test_old_requests_still_validate():
    r = c.AskRequest(question="Can I take CMSC351?")
    assert r.history == [] and r.profile is None


def test_history_cap_is_enforced():
    c.AskRequest(question="q", history=[msg(i) for i in range(c.MAX_HISTORY_MESSAGES)])
    assert _rejected(question="q", history=[msg(i) for i in range(c.MAX_HISTORY_MESSAGES + 1)])


def test_length_limits_are_enforced():
    assert _rejected(question="x" * (c.MAX_QUESTION_CHARS + 1))
    assert _rejected(question="   ")
    try:
        c.Message(role="assistant", text="x" * (c.MAX_HISTORY_CHARS + 1)); raise AssertionError("long message accepted")
    except ValidationError:
        pass
    try:
        c.Message(role="system", text="hi"); raise AssertionError("bad role accepted")
    except ValidationError:
        pass


def test_a_full_request_round_trips():
    r = c.AskRequest(question="What about spring?", history=[msg(1), msg(2, "assistant")], profile=c.StudentProfile())
    assert c.AskRequest.model_validate_json(r.model_dump_json()) == r


def test_a_backend_that_ignores_the_cap_would_be_caught():
    # the contract rejects at validation time, so a payload of 7 can never reach Pod 3's code
    raw = {"question": "q", "history": [{"role": "user", "text": "x"}] * (c.MAX_HISTORY_MESSAGES + 1)}
    try:
        c.AskRequest.model_validate(raw); raise AssertionError("too many messages accepted")
    except ValidationError:
        pass
