"""
Short replies to the advisor's own questions: "microbiology" after "Which one do you mean?", or "cmsc" after
"Which department is 250 in?".

The page sends the chat so far, so code can match the reply to what was just asked. Leaving it to the router's
rewrite worked some of the time, and a reply like "the second one" means nothing on its own.
"""

from __future__ import annotations

import re
from typing import Iterable, NamedTuple, Optional

from contract import Message
from pod3_retrieval.ids import (_NICKNAMES, _SUBJECT_WORDS, DEPARTMENTS, COURSE_ID_PATTERN, RequirementMatcher, _norm,
                                extract_course_ids, extract_ids, programs_named)
from pod4_audit_plan.uachieve_parser import PROGRAMS

WHICH_PROGRAM_RE = re.compile(r"^That could mean \d+ different programs\.")
WHICH_DEPARTMENT_RE = re.compile(r"^Which department (?:is|are) (.+?) in\?")

# Words around the actual choice: "i mean the microbiology one please".
_FILLER = set("a an the i im m mean meant is it its in for of to and that thi one ones track option major minor degree "
              "program please plz yes yeah yep ok okay so um just my want doing do what about how department dept course "
              "clas number no think guess probably would like pick choose interested".split())
_ORDINALS = {w: i for i, words in enumerate((("first", "1st", "1"), ("second", "2nd", "2"), ("third", "3rd", "3"),
                                             ("fourth", "4th", "4"), ("fifth", "5th", "5"), ("sixth", "6th", "6"),
                                             ("seventh", "7th", "7"), ("eighth", "8th", "8"), ("ninth", "9th", "9"),
                                             ("tenth", "10th", "10"))) for w in words}
MAX_WORDS = 7      # after the filler: longer than this is a new question


class FollowUp(NamedTuple):
    question: str                    # the first question with the reply filled in
    programs: tuple[str, ...] = ()   # the programs the reply fits; empty for a department reply


def program_names() -> dict[str, str]:
    """Program -> the name shown to students, the same one which_program() lists."""
    out: dict[str, str] = {}
    # Some majors have a second code for another campus ("... (Southern Maryland)"): use the plain name.
    for e in sorted((e for e in PROGRAMS.values() if e["programs"]), key=lambda e: "(" in e["name"]):
        program, name = e["programs"][-1], e["name"]
        out.setdefault(program, f"{name} minor" if program.endswith("-minor") and "Certificate" not in name else name)
    return out


def _first_question(history: list[Message], asked: re.Pattern) -> Optional[str]:
    """What the student asked before the advisor started asking which one (it can ask twice)."""
    i = len(history) - 1
    while i >= 1 and history[i].role == "assistant" and asked.match(history[i].text) and history[i - 1].role == "user":
        i -= 2
    return history[i + 1].text if i < len(history) - 1 else None


def _words(text: str) -> list[str]:
    text = re.sub(r"\bb\.?\s?([as])\b\.?", r"b\1", text.lower())        # "B.S.", "BS" and "b s" are one word
    text = re.sub(r"\bbachelor'?s? of (science|art)s?\b", lambda m: "b" + m[1][0], text)
    return _norm(re.sub(r"'(?=s\b|m\b)", "", text)).split()


def pick(reply: str, names: list[str]) -> list[int]:
    """Which of `names` the reply means, by position. Empty if it isn't a reply to that list."""
    words = _words(reply)
    exact = [i for i, n in enumerate(names) if _words(n) == words]
    if exact:
        return exact
    said = [w for w in words if w not in _FILLER]
    if len(said) == 1 and said[0] in _ORDINALS and _ORDINALS[said[0]] < len(names):
        return [_ORDINALS[said[0]]]
    if said == ["last"]:
        return [len(names) - 1]
    if not said or len(said) > MAX_WORDS:
        return []
    fits, starts = [], []
    phrase = f" {' '.join(said)} "
    for i, name in enumerate(names):
        has = _words(name)
        base = re.sub(r"\(.*?\)", "", name.partition(" - ")[0]).strip()
        if all(w in has for w in said) or any(phrase == f" {' '.join(_words(n))} " for n in _NICKNAMES.get(base, ())):
            fits.append(i)
        elif all(any(h == w or (len(w) >= 3 and h.startswith(w)) for h in has) for w in said):
            starts.append(i)                                            # "micro", "mech"
    found = fits or starts
    # "general biology" is a whole name; "Biology" on its own shouldn't lose to longer names that contain it.
    whole = [i for i in found if [w for w in _words(names[i]) if w not in _FILLER] == said]
    return whole or found


def _department(reply: str) -> Optional[str]:
    if re.search(r"\bno (?:idea|clue)\b|\b(?:don'?t|not) (?:know|sure)\b", reply, re.I):       # IDEA is a department
        return None
    text = re.sub(r"\d+[a-z]?", " ", reply.lower())
    text = re.sub(r"'(?=s\b|m\b)", "", text)
    said = [w for w in re.sub(r"[^a-z]+", " ", text).split() if w not in _FILLER and w != "its"]
    phrase = " ".join(said)
    if len(said) == 1 and phrase.upper() in DEPARTMENTS:
        return phrase.upper()
    return next((d for d, names in _SUBJECT_WORDS.items() if phrase and phrase in names), None)


def follow_up(question: str, history: Optional[Iterable[Message]], matcher: RequirementMatcher) -> Optional[FollowUp]:
    """The student's first question with this reply filled in, or None if this isn't a reply to one of ours."""
    history = list(history or [])
    if not history or history[-1].role != "assistant":
        return None
    last = history[-1].text

    if WHICH_PROGRAM_RE.match(last):
        first = _first_question(history, WHICH_PROGRAM_RE)
        if first is None or extract_course_ids(question):
            return None
        by_name: dict[str, list[str]] = {}
        for program, name in program_names().items():
            by_name.setdefault(name, []).append(program)
        listed = [ln[2:].strip() for ln in last.splitlines() if ln.startswith("- ")]
        if re.search(r"^\.\.\.and \d+ more$", last, re.M):              # the list was cut short, but any of them can be meant
            known = program_names()
            listed += [known[p] for p in programs_named(extract_ids(first, matcher)[1], matcher)
                       if p in known and known[p] not in listed]
        chosen = pick(question, listed)
        programs = tuple(p for i in chosen for p in by_name.get(listed[i], ()))
        if not programs:
            return None
        return FollowUp(f"{first} (I mean {' or '.join(listed[i] for i in chosen)})", programs)

    if m := WHICH_DEPARTMENT_RE.match(last):
        first, numbers = _first_question(history, WHICH_DEPARTMENT_RE), m[1].split(" and ")
        if first is None:
            return None
        full = {num.upper(): dept.upper() for dept, num in COURSE_ID_PATTERN.findall(question)}
        dept = None if full else _department(question)
        out = first
        for n in numbers:
            if d := full.get(n.upper(), dept):
                out = re.sub(rf"(?<![A-Za-z0-9]){re.escape(n)}(?![A-Za-z0-9])", f"{d}{n.upper()}", out, flags=re.I)
        return FollowUp(out) if out != first else None
    return None
