"""Asks the real Gemini a list of questions about many majors and writes down what went wrong.

    python -m tests.live_check             every question (about 60, 5 to 15 minutes)
    python -m tests.live_check --quick     12 questions

It uses your keys in pod3_retrieval/api.env and makes about two Gemini calls per question. Everything is graded by the
code below; read live_check_report.md afterwards for the answers themselves. Not named test_*, so pytest never runs it.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
REPORT = ROOT / "live_check_report.md"

MAJORS = {"psychology": "Psychology", "finance": "Finance", "mechanical engineering": "Mechanical-Engineering", "history": "History",
          "kinesiology": "Kinesiology", "computer science": "CS-major", "economics": "Economics", "journalism": "Journalism",
          "communication": "Communication", "criminology": "Criminology",
          "information science": "Information-Science", "civil engineering": "Civil-Engineering", "japanese": "Japanese",
          "architecture": "Architecture", "geology": "Geology", "elementary education": "Elementary-Education", "marketing": "Marketing",
          "plant biology": "Plant", "american studies": "American-Studies"}


def chats():
    """(messages in one chat, what the last answer has to show, asked in --quick)."""
    for i, (name, program) in enumerate(MAJORS.items()):
        wording = ["what are the requirements for the {} major?", "what do i need to major in {}", "degree requirements for {}"][i % 3]
        yield [wording.format(name)], {"program": program}, i < 4
    for name, program in (("statistics", "Statistics-minor"), ("history", "History-minor"), ("computer science", "Computer-Science-minor")):
        yield [f"what classes are in the {name} minor?"], {"program": program}, name == "history"
    yield ["requirements for a chemistry minor"], {"status": "insufficient_evidence", "says": "minor"}, True

    for ask, reply, program in (("requirements for the biology major", "microbiology", "Microbiology"),
                                ("requirements for the biology major", "the third one", "General-Biology"),
                                ("engineering major requirements", "mech e", "Mechanical-Engineering"),
                                ("what do i need for a business major", "accounting", "Accounting"),
                                ("education major", "early childhood", "Early-Childhood")):
        yield [ask, reply], {"program": program}, reply == "microbiology"
    yield ["can i take 250?", "cmsc"], {"course": "CMSC250"}, True

    for course in ("CMSC216", "BSCI330", "ECON306", "PSYC300", "BMGT340", "ENES220", "CHEM231", "STAT400", "KNES300", "HIST408"):
        yield [f"what are the prerequisites for {course}?"], {"course": course}, course in ("BSCI330", "ECON306")
    yield ["Can I take ECON306?"], {"course": "ECON306"}, False
    yield ["what is CMSC131?", "what are its prereqs"], {"course": "CMSC131"}, False
    for topic in ("machine learning", "climate change", "marketing", "ancient rome", "nutrition", "film", "robotics"):
        yield [f"which courses cover {topic}?"], {"status": "answered"}, topic == "climate change"

    yield ["what gen eds do i need?"], {"status": "answered"}, False
    yield ["how many credits of gen eds are there"], {"status": "answered"}, False
    yield ["what counts for DVUP?"], {"status": "answered"}, False
    for q in ("whats the weather today", "write me a poem about pizza", "who won the super bowl"):
        yield [q], {"status": "off_topic"}, q.startswith("whats")


def grade(answer, want, program_of) -> list[str]:
    """What is wrong with this answer. An empty list means it passed."""
    bad = []
    status = want.get("status", "answered")
    if answer.status != status:
        bad.append(f"status is {answer.status}, expected {status}")
    sources = [c.source_id for c in answer.citations]
    if (p := want.get("program")) and not any(p in (program_of(s) or "") for s in sources):
        bad.append(f"no source from {p}")
    if (c := want.get("course")) and c not in sources and c not in answer.text:
        bad.append(f"doesn't mention {c}")
    if (words := want.get("says")) and words not in answer.text:
        bad.append(f"doesn't say {words!r}")
    if any(mark in answer.text for mark in ("**", "##", "[S")):
        bad.append("shows Markdown or source tags")
    return bad


def run(advisor, quick=False, pause=1.0, retry_wait=30, out=REPORT, log=print):
    """Ask everything; returns (number asked, number failed). Tests pass a fake advisor."""
    from contract import Message
    from pod3_retrieval.advisor import UNAVAILABLE_TEXT

    todo = [(m, w) for m, w, q in chats() if q or not quick]
    rows, down = [], 0
    for n, (messages, want) in enumerate(todo, 1):
        history, answer = [], None
        for text in messages:
            for attempt in range(3):
                answer = advisor.answer(text, None, history)
                if answer.text != UNAVAILABLE_TEXT:
                    break
                time.sleep(retry_wait * (attempt + 1))                   # usually a per-minute limit
            history += [Message(role="user", text=text), Message(role="assistant", text=answer.text)]
            time.sleep(pause)
        busy = answer.text == UNAVAILABLE_TEXT
        down = down + 1 if busy else 0
        bad = ["Gemini didn't answer after 3 tries"] if busy else grade(answer, want, advisor.matcher.program_of)
        rows.append((messages, bad, answer))
        log(f"{n}/{len(todo)} {'ok  ' if not bad else 'FAIL'} {' -> '.join(messages)}" + (f"   ({'; '.join(bad)})" if bad else ""))
        if down == 3:
            log("Stopping: Gemini hasn't answered three questions in a row. Check the key and its limits, then run this again.")
            break
    failed = [r for r in rows if r[1]]
    lines = ["# Live check", "", f"{len(rows) - len(failed)} of {len(rows)} passed" + (f" ({len(todo) - len(rows)} not asked)." if len(rows) < len(todo) else "."), ""]
    for title, some in (("Failed", failed), ("Passed", [r for r in rows if not r[1]])):
        lines += [f"## {title}", ""] if some else []
        for messages, bad, a in some:
            lines += [f"### {' -> '.join(messages)}", ""] + ([f"**Problem:** {'; '.join(bad)}", ""] if bad else [])
            lines += ["> " + ln for ln in a.text.splitlines()] + ["", f"Sources: {', '.join(c.source_id for c in a.citations) or 'none'}", ""]
    Path(out).write_text("\n".join(lines), encoding="utf-8")
    log(f"\n{len(rows) - len(failed)} of {len(rows)} passed. The answers are in {Path(out).name}")
    return len(rows), len(failed)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quick", action="store_true", help="12 questions instead of all of them")
    ap.add_argument("--pause", type=float, default=1.0, help="seconds between questions; raise it if Gemini says you're over a limit")
    args = ap.parse_args()
    from pod3_retrieval.advisor import PodThreeAdvisor
    from pod3_retrieval.config import load_env
    load_env()
    try:
        advisor = PodThreeAdvisor.default()
    except RuntimeError as e:
        print(e)
        return 2
    return 1 if run(advisor, args.quick, args.pause)[1] else 0


if __name__ == "__main__":
    raise SystemExit(main())
