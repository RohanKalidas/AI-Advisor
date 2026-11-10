"""
Gets full course and requirement IDs out of a question for fetchers.py
Course IDs come from COURSE_ID_PATTERN, Requirement IDs come from a phrase mapping
built using Pod 2's requirement names + hand-written aliases.  A matcher can only
return IDs that exist in Pod 2's data, never invented ones.
Strict alternative to using an LLM to extract IDs, but prevents fabrication.
"""

from __future__ import annotations
import json
import re
from pathlib import Path
from typing import Iterable, Mapping

COURSE_ID_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(CMSC|MATH|STAT)\s*"
    r"(\d{3}[A-Za-z]{0,2})"
    r"(?![A-Za-z0-9])",
    re.IGNORECASE,
)

REQ_DATA_DIR = Path(__file__).resolve().parents[1] / "pod2_requirements" / "data"

# Extra ways students refer to a requirement, beyond its official name.
# Keep phrases to 2+ words so common words like "core" don't over-match.
# Aliases for IDs that aren't in Pod 2's data are ignored.
REQUIREMENT_ALIASES: dict[str, tuple[str, ...]] = {
    "cs-lower-core": ("lower level core", "lower level cs", "cs core"),
    "cs-math": ("calculus requirement", "math requirement", "required calculus", "required math"),
    "cs-stat": ("stat requirement", "statistics requirement", "upper level statistics",
                "upper level stat"),
}


def normalize_course_ids(question: str) -> str:
    """Standardize supported course IDs to uppercase with no spaces."""
    return COURSE_ID_PATTERN.sub(
        lambda m: f"{m.group(1)}{m.group(2)}".upper(),
        question,
    )


def extract_course_ids(text: str) -> list[str]:
    """Course IDs in order of first appearance, deduped ("cmsc 351" -> "CMSC351")."""
    seen: dict[str, None] = {}
    for m in COURSE_ID_PATTERN.finditer(text):
        seen.setdefault(f"{m.group(1)}{m.group(2)}".upper(), None)
    return list(seen)


def _norm(text: str) -> str:
    """Lowercase, turn punctuation/hyphens into spaces, drop simple plural 's'.

    Padded with spaces so phrase matching respects word boundaries.
    """
    words = re.sub(r"[^a-z0-9]+", " ", text.lower()).split()
    words = [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words]
    return " " + " ".join(words) + " "


class RequirementMatcher:
    def __init__(
        self,
        names: Mapping[str, str],
        aliases: Mapping[str, Iterable[str]] = REQUIREMENT_ALIASES,
    ):
        """`names` maps requirement_id -> official name (from Pod 2's data)."""
        phrases: dict[str, str] = {}
        for rid, name in names.items():
            for p in (name, rid, *aliases.get(rid, ())):
                key = _norm(p).strip()
                if key:
                    phrases.setdefault(key, rid)  # first ID wins if two share a phrase
        self._phrases = list(phrases.items())

    @classmethod
    def from_dir(cls, data_dir: Path = REQ_DATA_DIR) -> "RequirementMatcher":
        """Build from every pod2_requirements/data/*.json (each a list of requirements)."""
        names: dict[str, str] = {}
        for path in sorted(Path(data_dir).glob("*.json")):
            for rec in json.loads(path.read_text()):
                names[rec["requirement_id"]] = rec["name"]
        return cls(names)

    def match(self, text: str) -> list[str]:
        """Requirement IDs mentioned in `text`, in order of appearance, deduped."""
        t = _norm(text)
        hits = []
        for phrase, rid in self._phrases:
            i = t.find(f" {phrase} ")
            if i >= 0:
                hits.append((i, rid))
        seen: dict[str, None] = {}
        for _, rid in sorted(hits):
            seen.setdefault(rid, None)
        return list(seen)


def extract_ids(query: str, matcher: RequirementMatcher) -> tuple[list[str], list[str]]:
    """(course_ids, requirement_ids) for the fetchers. Build `matcher` once at startup."""
    return extract_course_ids(query), matcher.match(query)