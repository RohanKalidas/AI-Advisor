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
# The model sometimes "cites" the WARNINGS section; it isn't a source, so it's removed from the text
_WARNINGS_TAG = re.compile(r"\[\s*WARNINGS?\s*\]", re.IGNORECASE)
# Trailing punctuation is left out so "see https://x.edu." keeps its period
_URL = re.compile(r"https?://[^\s)\]]*[^\s)\].,;:!?]")
# A sentence that only says what the facts lack ("The facts don't include X."). A reply made only
# of these is an abstention in disguise, even when tagged, so it's treated as insufficient.
_NEG = r"(?:do(?:es)?\s*n[o']t|do(?:es)?\s+not|lacks?|fails?\s+to|never)"
_VERB = r"(?:include|cover|mention|say|state|specify|list|contain|provide|address|show|indicate|give|describe)s?"
_OPENER = r"^\s*(?:however,?\s+|but\s+|unfortunately,?\s+|also,?\s+)?"
_TAIL = r"(?:\s+also)?\s+(?:" + _NEG + r"\s+(?:also\s+)?" + _VERB + r"|(?:is|are)\s+silent)"
_GAP_SENTENCE = re.compile(
    _OPENER + r"(?:"
    r"(?:the\s+)?(?:provided\s+|available\s+|given\s+)?(?:facts?|sources?|information|data|evidence|records?)"
    r"(?:\s+(?:provided|given|available|here|above))?" + _TAIL +
    r"|(?:there\s+(?:is|are)\s+)?no\s+(?:facts?|sources?|information|data|evidence|details?)\s+"
    r"(?:" + _VERB + r"|about|on|regarding|for|(?:is|are)\s+(?:provided|given|available|included))"
    r"|(?:none\s+of\s+the\s+(?:facts|sources))\s+" + _VERB +
    r")\b",
    re.IGNORECASE,
)
# "They also don't say X." only counts as a gap after a sentence that already named the facts
_GAP_FOLLOWUP = re.compile(_OPENER + r"(?:they|it|these)" + _TAIL + r"\b", re.IGNORECASE)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")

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
UNVERIFIED_CAVEAT = (
    "Part of this answer comes from catalog text that wasn't checked automatically; "
    "confirm with an academic advisor."
)
# Used instead of UNVERIFIED_CAVEAT when every unverified fact cited is a department-permission note
DEPT_PERMISSION_CAVEAT = "{courses} also {verb} department permission."
# "Permission of CMSC department", "permission of the department", "departmental permission"
_DEPT_PERMISSION = re.compile(
    r"permission\s+of\s+(?:the\s+)?(?:[A-Z]{2,5}\s+|[\w&]+\s+)?department"
    r"|department(?:al)?\s+permission",
    re.IGNORECASE,
)


def generate_answer(question: str, evidence: Evidence, llm: LLMClient) -> Answer:
    """Full pipeline for one routed question. Raises LLMUnavailable."""
    if evidence.is_empty:
        return insufficient(evidence)
    system, user = build_prompt(question, evidence)
    return assemble(llm.generate(system, user), evidence)


def assemble(raw: str, evidence: Evidence) -> Answer:
    raw = (raw or "").strip()
    tags = parse_tags(raw)
    # A stray marker inside a cited answer is dropped; a marker with no tags means abstain.
    if INSUFFICIENT_MARKER in raw:
        if not tags:
            return insufficient(evidence)
        raw = raw.replace(INSUFFICIENT_MARKER, "").strip()
    if not raw:
        return insufficient(evidence)

    citations = evidence.citations_for(tags)   # drops unknown tags, merges same record
    if not citations:
        return insufficient(evidence)

    stripped = strip_tags(raw)
    if only_states_gaps(stripped):
        return insufficient(evidence)

    caveats = _caveats(evidence, tags)
    room = MAX_ANSWER_CHARS - sum(len(c) + 1 for c in caveats) - (2 if caveats else 0)
    text = truncate(stripped, room)
    if caveats:
        text = f"{text}\n\n{' '.join(caveats)}"
    return Answer(text=text, status="answered", citations=citations)


def insufficient(evidence: Evidence) -> Answer:
    """Returns insufficient_evidence when the model returns the marker, nothing, cites no valid
    tags, or only says what the facts don't include"""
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


def only_states_gaps(text: str) -> bool:
    """True when every sentence just says the facts don't include something (no actual answer)."""
    sentences = [s for s in _SENTENCE_SPLIT.split(text.strip()) if s.strip()]
    if not sentences or not _GAP_SENTENCE.match(sentences[0]):
        return False
    return all(_GAP_SENTENCE.match(s) or _GAP_FOLLOWUP.match(s) for s in sentences[1:])


def strip_tags(raw: str) -> str:
    """Tags are stripped from the text, and leftover spacing before punctuation is cleaned up."""
    text = _TAG_GROUP.sub("", raw)
    text = _WARNINGS_TAG.sub("", text)
    text = _URL.sub("", text)   # links come from Citations, never from model text
    # The page shows plain text, so Markdown the model adds anyway would show up as ** and #.
    text = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m[1] or m[2], text)
    text = re.sub(r"^(\s*)[*•]\s+", r"\1- ", text, flags=re.M)
    text = re.sub(r"^\s*#{1,6}\s+", "", text, flags=re.M)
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


def dept_permission_caveat(course_ids: list[str]) -> str:
    """'CMSC351 also requires…' / 'CMSC351 and CMSC420 also require…' / 'A, B, and C also require…'"""
    ids = list(dict.fromkeys(course_ids))
    if len(ids) == 1:
        courses = ids[0]
    elif len(ids) == 2:
        courses = f"{ids[0]} and {ids[1]}"
    else:
        courses = f"{', '.join(ids[:-1])}, and {ids[-1]}"
    return DEPT_PERMISSION_CAVEAT.format(
        courses=courses, verb="requires" if len(ids) == 1 else "require")


def _caveats(evidence: Evidence, cited: list[str]) -> list[str]:
    """Sentences code guarantees, so the prompt doesn't have to ask for them:
    * warning-code caveats (CAVEATS)
    * every restriction note the model didn't cite, for a course with an eligibility result
      (a passing check doesn't mean the student can register)
    * one 'confirm with an advisor' line when any cited fact is unverified catalog text,
      or a short 'requires department permission' line when those are all it is
    """
    out: list[str] = []
    for w in evidence.warnings:
        c = CAVEATS.get(w.code)
        if c and c not in out:
            out.append(c)

    cited_set = set(cited)
    checked = {f.source_id for f in evidence.facts if f.kind == "eligibility"}
    for f in evidence.facts:
        if f.kind == "restriction" and f.source_id in checked and f.tag not in cited_set:
            out.append(
                f'{f.source_id} also lists a restriction that wasn\'t checked: "{f.detail}". '
                "Even if you meet the prerequisites, confirm with the department or an "
                "academic advisor before registering."
            )

    unverified = [f for f in evidence.facts if f.tag in cited_set and not f.verified]
    if unverified:
        if all(_DEPT_PERMISSION.search(f.detail or f.text) for f in unverified):
            out.append(dept_permission_caveat([f.source_id for f in unverified]))
        else:
            out.append(UNVERIFIED_CAVEAT)
    return out