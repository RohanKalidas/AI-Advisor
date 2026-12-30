"""Whole chats through POST /ask, the way the page sends them. These replace trying the chat by hand."""
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.chat_fakes import make_advisor

PROGRAMS = json.loads((Path(__file__).resolve().parents[1] / "pod2_requirements" / "programs.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def client():
    before = os.environ.get("ADVISOR_FAKE")
    os.environ["ADVISOR_FAKE"] = "1"
    from app.main import app
    with TestClient(app) as c:
        old, app.state.advisor = app.state.advisor, make_advisor()
        yield c
        app.state.advisor = old
    os.environ.pop("ADVISOR_FAKE") if before is None else os.environ.update(ADVISOR_FAKE=before)


class Chat:
    """Sends the history back with each message, like the page does."""

    def __init__(self, client, profile=None):
        self.client, self.profile, self.history = client, profile, []

    @property
    def advisor(self):
        return self.client.app.state.advisor

    def say(self, text):
        r = self.client.post("/ask", json={"question": text, "history": self.history[-10:], "profile": self.profile})
        assert r.status_code == 200, r.text
        a = r.json()
        self.history += [{"role": "user", "text": text}, {"role": "assistant", "text": a["text"]}]
        return a

    def programs(self, answer):
        """The programs whose rules the answer's sources come from."""
        return {self.advisor.matcher.program_of(c["source_id"]) for c in answer["citations"]}


def audit(code, title, courses):
    rows = "\n".join(f"{term} {cid} {cr:.2f} {grade} SOMETHING" for term, cid, cr, grade in courses)
    return (f"Student, Fake\n{title}\nPrepared On 01/01/2027 09:00 AM\nProgram Code {code}\nCatalog Year Fall 2026\nuAchieve\n{rows}\n")


def read_audit(client, *args):
    r = client.post("/audit/parse-file", files={"file": ("audit.txt", audit(*args).encode(), "text/plain")})
    assert r.status_code == 200, r.text
    return r.json()


# ---- the five questions from the real session, and the ones around them

@pytest.mark.parametrize("question,program", [
    ("what are the requirements for the psychology major?", "Psychology-B-A-major"),
    ("what do i need for the finance major", "Finance-major"),
    ("requirements for a statistics minor", "Statistics-minor"),
    ("Tell me about majoring in anthropology", "Anthropology-B-A-major"),
])
def test_naming_a_major_gets_that_majors_rules_every_time(client, question, program):
    for _ in range(5):                                       # it once failed the first time and worked the second
        chat = Chat(client)
        a = chat.say(question)
        assert a["status"] == "answered", a["text"]
        assert program in {p for p in chat.programs(a)}


def test_degree_requirements_for_economics_covers_both_degrees(client):
    chat = Chat(client)
    a = chat.say("degree requirements for economics")
    assert a["status"] == "answered"
    prompt = chat.advisor.llm.prompts[-1]
    assert "Economics - B.A." in prompt and "Economics - B.S." in prompt


@pytest.mark.parametrize("question", ["what are the requirements for the biology major", "business major", "engineering major requirements",
                                      "requirements for an education major"])
def test_every_choice_offered_can_be_picked_by_name(client, question):
    first = Chat(client)
    offered = [ln[2:] for ln in first.say(question)["text"].splitlines() if ln.startswith("- ")]
    assert len(offered) > 3
    for name in offered:
        chat = Chat(client)
        chat.say(question)
        a = chat.say(name)
        assert a["status"] == "answered", (name, a["text"])
        assert name in chat.advisor.llm.prompts[-1]


@pytest.mark.parametrize("question,reply,program", [
    ("requirements for the biology major", "microbiology", "Biological-Sciences-Microbiology-major"),
    ("requirements for the biology major", "i mean the microbiology one please", "Biological-Sciences-Microbiology-major"),
    ("requirements for the biology major", "the second one", "Biological-Sciences-Ecology-and-Evolution-major"),
    ("engineering major", "mech e", "Mechanical-Engineering-major"),
    ("engineering major", "aero", "Aerospace-Engineering-major"),
    ("business major", "finance", "Finance-major"),
])
def test_a_short_reply_is_read_as_the_choice(client, question, reply, program):
    chat = Chat(client)
    assert "Which one do you mean?" in chat.say(question)["text"]
    a = chat.say(reply)
    assert a["status"] == "answered", a["text"]
    assert chat.programs(a) == {program}


def test_a_new_question_after_which_one_is_not_a_choice(client):
    chat = Chat(client)
    chat.say("requirements for the biology major")
    a = chat.say("never mind, can i take CMSC216?")
    assert a["citations"][0]["source_id"] == "CMSC216"


@pytest.mark.parametrize("reply", ["cmsc", "CMSC250", "computer science", "it's in cs"])
def test_a_department_reply_finishes_the_question(client, reply):
    chat = Chat(client)
    assert chat.say("can i take 250?")["text"].startswith("Which department is 250 in?")
    a = chat.say(reply)
    assert chat.advisor.router.asked[-1] == "can i take CMSC250?"
    assert {c["source_id"] for c in a["citations"]} == {"CMSC250"}


def test_not_knowing_the_department_does_not_make_one_up(client):
    chat = Chat(client)
    chat.say("can i take 250?")
    chat.say("no idea")
    assert chat.advisor.router.asked[-1] == "no idea"                # not IDEA250


def test_no_markdown_symbols_reach_the_student(client):
    text = Chat(client).say("what are the requirements for the psychology major?")["text"]
    assert "**" not in text and "#" not in text and "\n* " not in text


@pytest.mark.parametrize("question", ["requirements for a chemistry minor", "what do i need to minor in psychology", "biology minor"])
def test_a_minor_that_does_not_exist_is_not_answered_with_the_major(client, question):
    a = Chat(client).say(question)
    assert a["status"] == "insufficient_evidence" and "minor" in a["text"] and not a["citations"]


# ---- with an audit, for very different majors

def a_code(name):
    return next(code for code, p in PROGRAMS.items() if p["name"] == name and p["programs"] and p["programs"][0].endswith("-major"))


@pytest.mark.parametrize("name,finished", [("Psychology - B.A.", "PSYC100"), ("Finance", "ECON200"), ("Mechanical Engineering", "ENES100"),
                                           ("Anthropology - B.S.", "ANTH210"), ("Art Studio", "ARTT100"), ("Kinesiology", "KNES287")])
def test_what_do_i_still_need_knows_the_audit(client, name, finished):
    profile = read_audit(client, a_code(name), name, [("Fa25", finished, 3, "A"), ("Fa25", "ENGL101", 3, "A")])
    assert finished in [c["course_id"] for c in profile["courses"]] and profile["programs"]
    a = Chat(client, profile).say("what do i still need for my major?")
    assert a["status"] == "answered" and a["text"].startswith("Here's where you stand"), a["text"]
    still = a["text"].split("Still open:")[1]
    assert finished not in still.split("Probably covered")[0], a["text"]


def test_requirement_names_for_the_source_labels(client):
    chat = Chat(client)
    ids = [c["source_id"] for c in chat.say("what are the requirements for the psychology major?")["citations"]]
    names = client.get("/requirement-names", params={"ids": [*ids, "made-up"]}).json()
    assert set(names) == set(ids) and all(n.startswith("Psychology") for n in names.values())
