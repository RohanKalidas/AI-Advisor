"""tests/live_check.py itself, with Gemini faked: the questions make sense and the grading catches bad answers."""
from contract import Answer
from pod3_retrieval.advisor import UNAVAILABLE_TEXT
from tests.chat_fakes import make_advisor
from tests.live_check import chats, grade, run


def test_every_major_and_choice_in_the_list_exists(tmp_path):
    advisor, out, seen = make_advisor(), tmp_path / "r.md", []
    asked, _ = run(advisor, pause=0, retry_wait=0, out=out, log=seen.append)
    assert asked == len(list(chats())) > 40
    # The fake router can't search or spot off-topic questions; everything about a program must still work.
    names = [ln for ln in seen if ("no source from" in ln or "doesn't mention" in ln) and "its prereqs" not in ln]
    assert names == [], names
    assert "## Passed" in out.read_text(encoding="utf-8")


def test_quick_is_short():
    assert 10 <= sum(q for _, _, q in chats()) <= 14


def test_grading_catches_problems():
    a = Answer(status="insufficient_evidence", text="**No**")
    bad = grade(a, {"program": "Finance"}, lambda s: None)
    assert len(bad) == 3


def test_it_stops_when_gemini_is_down(tmp_path):
    class Down:
        matcher = make_advisor().matcher

        def answer(self, *a):
            return Answer(status="insufficient_evidence", text=UNAVAILABLE_TEXT)
    assert run(Down(), pause=0, retry_wait=0, out=tmp_path / "r.md", log=lambda s: None) == (3, 3)
