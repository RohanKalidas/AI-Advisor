"""
Answer assembly: Evidence + Question = contract-based Answer

Citations are built by code from the tags the model used, not from model text.
If there is any doubt, returns insufficient evidence, not an uncited answer
If a course or requirement wasn't found, that is added to the insufficient-evidence 
message so the student knows why.
"""

from __future__ import annotations
import re
from contract import Answer
from pod3_retrieval.evidence import Evidence
from pod3_retrieval.llm import LLMClient
from pod3_retrieval.prompt import INSUFFICIENT_MARKER, build_prompt


MAX_ANSWER_CHARS = 3500   # contract caps history messages at 4000; leave margin
# [S1], [s1], [S1, S3], [S1; S3] — one bracket group, one or more tags
_TAG_GROUP = re.compile(r"\[\s*[Ss]\d+(?:\s*[,;]\s*[Ss]\d+)*\s*\]")
_TAG = re.compile(r"[Ss](\d+)")

INSUFFICIENT_TEXT = (
    "I couldn't find enough information in the course data to answer that. "
    "Try rephrasing, check Testudo, or ask an academic advisor."
)

# Sentences that must survive no matter what the model wrote. Keyed by WarningNote.code.
# Note: The model will sometimes say the same thing in its own words, so the user may see it twice
CAVEATS = {
    "no_profile": "Eligibility wasn't checked because no degree audit was provided.",
    "prereqs_unparsed": "Some prerequisites couldn't be checked automatically, so confirm with an advisor or Testudo.",
    "profile_unreadable": "Part of your degree audit couldn't be read, so this check may be incomplete.",
}


def generate_answer(question: str, evidence: Evidence, llm: LLMClient) -> Answer:
    """Full pipeline for one routed question. Raises LLMUnavailable."""
    if evidence.is_empty:
        return insufficient(evidence)
    system, user = build_prompt(question, evidence)
    return assemble(llm.generate(system, user), evidence)


def assemble(raw: str, evidence: Evidence) -> Answer:
    raw = (raw or "").strip()
    if not raw or INSUFFICIENT_MARKER in raw:
        return insufficient(evidence)

    tags = parse_tags(raw)
    citations = evidence.citations_for(tags)   # drops unknown tags, merges same record
    if not citations:
        return insufficient(evidence)

    caveats = _caveats(evidence)
    room = MAX_ANSWER_CHARS - sum(len(c) + 1 for c in caveats) - (2 if caveats else 0)
    text = truncate(strip_tags(raw), room)
    if caveats:
        text = f"{text}\n\n{' '.join(caveats)}"
    return Answer(text=text, status="answered", citations=citations)


def insufficient(evidence: Evidence) -> Answer:
    """Returns insufficient_evidence when the model returns the marker, nothing, or cites no valid tags"""
    missing = [w.message for w in evidence.warnings if w.code == "not_found"]
    text = " ".join([INSUFFICIENT_TEXT, *missing])
    return Answer(text=text, status="insufficient_evidence", citations=[])


def parse_tags(raw: str) -> list[str]:
    """Tags in first-use order, normalized to 'S1', deduped."""
    seen: list[str] = []
    for group in _TAG_GROUP.findall(raw):
        for n in _TAG.findall(group):
            tag = f"S{int(n)}"
            if tag not in seen:
                seen.append(tag)
    return seen


def strip_tags(raw: str) -> str:
    """Tags are stripped from the text, and leftover spacing before punctuation is cleaned up."""
    text = _TAG_GROUP.sub("", raw)
    text = re.sub(r"[ \t]+([.,;:!?)])", r"\1", text)   # "3 credits ." -> "3 credits."
    text = re.sub(r"[ \t]{2,}", " ", text)
    return "\n".join(line.rstrip() for line in text.splitlines()).strip()


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind(".\n"))
    if end > limit // 2:
        return cut[: end + 1]
    return cut.rstrip() + "…"


def _caveats(evidence: Evidence) -> list[str]:
    out: list[str] = []
    for w in evidence.warnings:
        c = CAVEATS.get(w.code)
        if c and c not in out:
            out.append(c)
    return out