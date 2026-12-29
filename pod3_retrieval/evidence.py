"""These are the tagged facts for the LLM to use, and where the citations stem from.

Flow: fetchers -> EvidenceBuilder.add__() -> Evidence
    Evidence.to_prompt_block() -> text the LLM uses ([S1], [S2], ...)
    Evidence.citations_for(tags) -> hand-built Citation objects

Design:
    LLM refers to facts by tag, not by ID, url, or something else
    source_url = from record. Course url TBD (= None)
    Unverified facts carry a warning in the prompt block for the LLM to consider
"""

from __future__ import annotations
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Literal, Optional, Iterable
from contract import Answer, Citation, Course, Requirement, RuleNode, PrereqNode


SourceType = Literal["course", "requirement"]

# How old a record can be before we warn the student (days). Adjust accordingly
STALE_AFTER_DAYS = 180

def course_url(course: Course) -> Optional[str]:
    """Open question for the lead: Course has no source_url field yet.
    Should be adjusted based on tests and final design. For now it returns None"""
    return getattr(course, "source_url", None)


def _num(x: float) -> str:
    """Because contract stores credits as floats"""
    return f"{x:g}"


def credits_label(course: Course) -> str:
    lo, hi = course.credits_min, course.credits_max
    if lo == hi:
        return f"{_num(lo)} credit" + ("" if lo == 1 else "s")
    return f"{_num(lo)}-{_num(hi)} credits"


def _credits(x: float) -> str:
    return f"{_num(x)} credit" + ("" if x == 1 else "s")


def _list(parts: list[str], sep: str = ", ") -> str:
    return sep.join(parts)


def _describe_ulc(n: RuleNode) -> str:
    s = (f"at least {n.min_credits} credits of courses numbered {n.min_level} or above, "
         "all in a single department")
    if n.exclude_depts:
        s += f"; courses in {', '.join(n.exclude_depts)} don't count"
    for group in n.equivalent_depts or []:
        s += f"; {'/'.join(group)} count as one department"
    if n.min_grade:
        s += f"; minimum grade {n.min_grade}"
    return s


def _pattern_words(p: str) -> str:
    """"PSYC4**" -> "any 400-level PSYC", "ARTT33*" -> "ARTT33X", "ENGL***" -> "any ENGL"."""
    if p.endswith("***"):
        return f"any {p[:4]}"
    if p.endswith("**"):
        return f"any {p[4]}00-level {p[:4]}"
    return p.replace("*", "X").removesuffix("+")


def _describe_pool(n: RuleNode) -> str:
    """'2 courses from MATH/STAT numbered 400-499 (not STAT464); minimum grade C-'"""
    amount = f"{n.n} course" + ("" if n.n == 1 else "s") if n.n is not None else _credits(n.credits)
    choices = []
    if n.depts:
        top = f"-{n.max_level}" if n.max_level else " or above"
        choices.append(f"{'/'.join(n.depts)} numbered {n.min_level}{top}")
    if n.include:
        choices.append(", ".join(n.include))
    if n.patterns:
        choices.append(", ".join(_pattern_words(p) for p in n.patterns))
    s = f"{amount} from {' or '.join(choices)}"
    if n.exclude:
        s += f" (not {', '.join(n.exclude)})"
    if n.min_grade:
        s += f", minimum grade {n.min_grade}"
    return s


def describe_rule(n: RuleNode) -> str:
    """The rule in words, starting with its label if it has one ("Physics: PHYS161")."""
    return f"{n.label}: {_describe(n)}" if n.label else _describe(n)


def _describe(n: RuleNode) -> str:
    """Render ANY RuleNode as text, `text` nodes included (quoted).
    Used when a node can't go in the code-checkable sentence, so the whole
    node is passed on as one unverified fact instead of being half-dropped."""
    if n.kind == "course":
        return f"{n.course_id} (min {n.min_grade})" if n.min_grade else (n.course_id or "")
    if n.kind == "text":
        return f'"{n.text}"'
    if n.kind == "dynamic_ulc":
        return _describe_ulc(n)
    if n.kind == "pool":
        return _describe_pool(n)
    parts = [describe_rule(c) for c in n.children]
    if n.kind == "any_of":
        return f"one of ({_list(parts, ' or ')})"
    if n.kind == "n_of":
        return f"{n.n} of ({_list(parts)})"
    if n.kind == "credits_of":
        return f"{_credits(n.credits)} from ({_list(parts)})"
    return f"all of ({_list(parts)})"


def render_rule(node: RuleNode) -> tuple[str, list[str]]:
    """Render a RuleNode tree as readable text.
    Returns (structured_text, texts). Anything that isn't code-checkable is
    pulled out and returned separately as unverified text; it never gets mixed
    into the structured sentence:
      * `text` nodes -> their catalog wording
      * `dynamic_ulc` -> a description of the rule
      * any_of / n_of / credits_of with a child that can't be rendered -> the
        whole node via describe_rule(), since dropping an option would change
        the meaning ("2 of (A)" is not "2 of (A, <text>)").
    Dropping a child of all_of is fine: the remaining children are still required.
      all_of[MATH140, any_of[CMSC131, CMSC133]]  ->  "MATH140, one of (CMSC131 or CMSC133)"
      n_of(2)[CMSC131, CMSC132, CMSC216]         ->  "2 of (CMSC131, CMSC132, CMSC216)"
      credits_of(6)[CMSC421, CMSC422]            ->  "6 credits from (CMSC421, CMSC422)"
    """
    texts: list[str] = []

    def walk(n: RuleNode, nested: bool) -> str:
        words = walk_kind(n, nested)
        return f"{n.label}: {words}" if words and n.label else words

    def walk_kind(n: RuleNode, nested: bool) -> str:
        if n.kind in ("course", "pool"):
            return _describe(n)
        if n.kind == "text":
            if n.text:
                texts.append(n.text)
            return ""
        if n.kind == "dynamic_ulc":
            texts.append(describe_rule(n))
            return ""
        if n.kind == "all_of":
            parts = [walk(c, nested) for c in n.children]
            if nested and not all(parts):
                return ""                  # inside an option: parent falls back
            parts = [p for p in parts if p]
            if len(parts) <= 1:
                return parts[0] if parts else ""
            return f"all of ({_list(parts)})" if nested else _list(parts)

        # any_of / n_of / credits_of: every child must render, or none of it does.
        mark = len(texts)
        parts = [walk(c, True) for c in n.children]
        if not all(parts):
            del texts[mark:]               # replaced by the full description below
            texts.append(describe_rule(n))
            return ""
        if n.kind == "any_of":
            return parts[0] if len(parts) == 1 else f"one of ({_list(parts, ' or ')})"
        if n.kind == "n_of":
            return f"{n.n} of ({_list(parts)})"
        if n.kind == "credits_of":
            return f"{_credits(n.credits)} from ({_list(parts)})"
        texts.append(describe_rule(n))     # unknown kind
        return ""

    return walk(node, False), texts


def render_prereq(node: PrereqNode) -> tuple[str, list[str]]:
    """Render a PrereqNode tree as readable text.
    Returns (structured_text, other_texts). `other` nodes are pulled out because
    nothing in code checks them ("permission of instructor").
      all_of[course(CMSC250, C-), any_of[MATH140, MATH141]]
        -> "CMSC250 (min C-) and (MATH140 or MATH141)"
    An empty all_of renders as "" with no others: that means NO prerequisites.
    """
    others: list[str] = []

    def walk(n: PrereqNode, nested: bool) -> str:
        if n.kind == "course":
            notes = [f"min {n.min_grade}"] if n.min_grade else []
            if n.concurrent_ok:
                notes.append("may be taken at the same time")
            return f"{n.course_id} ({', '.join(notes)})" if notes else (n.course_id or "")
        if n.kind == "other":
            if n.text:
                others.append(n.text)
            return ""
        parts = [p for p in (walk(c, True) for c in n.children) if p]
        if not parts:
            return ""
        if len(parts) == 1:
            return parts[0]
        joined = (" or " if n.kind == "any_of" else " and ").join(parts)
        return f"({joined})" if nested else joined

    return walk(node, False), others
 

# ---------------------------------------------------------------------------
# The main data structures for the LLM to use, and where citations come from

@dataclass(frozen=True)
class TaggedFact:
    tag: str                    # "S1" — the only handle the LLM gets
    source_type: SourceType
    source_id: str              # "CMSC351" / "cs-major-core"
    text: str                   # full fact shown to the LLM
    detail: str                 # short form copied into Citation.detail
    source_url: Optional[str] = None
    as_of: Optional[date] = None
    verified: bool = True       # False = catalog text nobody checked in code
    kind: Optional[str] = None  # "eligibility" / "restriction"; drives code-added caveats


@dataclass(frozen=True)
class WarningNote:
    code: str                   # machine-readable, e.g. "prereqs_unparsed"
    message: str                # human-readable, safe to show the model/student
    source_id: Optional[str] = None


@dataclass
class Evidence:
    route: str
    facts: list[TaggedFact] = field(default_factory=list)
    warnings: list[WarningNote] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not self.facts

    @property
    def routes(self) -> list[str]:
        """The route(s) this evidence came from; merged evidence joins them with '+'."""
        return self.route.split("+")
 
    def by_tag(self) -> dict[str, TaggedFact]:
        return {f.tag: f for f in self.facts}
 
    def to_prompt_block(self) -> str:
        """Render facts + warnings for the answer prompt."""
        if self.is_empty:
            return "FACTS:\n(none)"
        lines = ["FACTS:"]
        for f in self.facts:
            flag = "" if f.verified else " (UNVERIFIED catalog text)"
            lines.append(f"[{f.tag}]{flag} {f.text}")
        if self.warnings:
            lines.append("\nWARNINGS:")
            lines.extend(f"- {w.message}" for w in self.warnings)
        return "\n".join(lines)

    def citations_for(self, tags: Iterable[str]) -> list[Citation]:
        """Turn tags the model used into Citations.
        * Unknown tags are dropped (the model hallucinated them).
        * One Citation per (source_type, source_id); details from several facts
          about the same record are joined with "; " in first-seen order.
        """
        lookup = self.by_tag()
        merged: dict[tuple[str, str], dict] = {}
        for tag in tags:
            fact = lookup.get(tag)
            if fact is None:
                continue
            key = (fact.source_type, fact.source_id)
            entry = merged.setdefault(key, {"fact": fact, "details": []})
            if fact.detail and fact.detail not in entry["details"]:
                entry["details"].append(fact.detail)
        return [
            Citation(
                source_type=e["fact"].source_type,
                source_id=e["fact"].source_id,
                detail="; ".join(e["details"]),
                source_url=e["fact"].source_url,
                as_of=e["fact"].as_of,
            )
            for e in merged.values()
        ]


def merge_evidence(parts: list[Evidence]) -> Evidence:
    """Combine per-route Evidence into one, in route order.
    Each fetcher tags from S1, so facts are re-tagged S1, S2, ... across the merge.
    A fact fetched by more than one route (same source and text) keeps one tag."""
    if len(parts) == 1:
        return parts[0]
    merged = Evidence(route="+".join(p.route for p in parts))
    seen: set[tuple[str, str, str]] = set()
    for part in parts:
        for fact in part.facts:
            key = (fact.source_type, fact.source_id, fact.text)
            if key in seen:
                continue
            seen.add(key)
            merged.facts.append(replace(fact, tag=f"S{len(merged.facts) + 1}"))
        for note in part.warnings:
            if note not in merged.warnings:
                merged.warnings.append(note)
    return merged

#--------------------------------------------------------------------------

class EvidenceBuilder:
    """Collects facts for one request and assigns tags S1, S2, ... in order."""
 
    def __init__(self, route: str, today: Optional[date] = None):
        self._ev = Evidence(route=route)
        self._seen: set[tuple[str, str, str]] = set()
        self._today = today or date.today()

    def add(
        self,
        source_type: SourceType,
        source_id: str,
        text: str,
        detail: str = "",
        *,
        source_url: Optional[str] = None,
        as_of: Optional[date] = None,
        verified: bool = True,
        kind: Optional[str] = None,
    ) -> Optional[TaggedFact]:
        key = (source_type, source_id, text)
        if key in self._seen:          # same fact fetched twice -> one tag
            return None
        self._seen.add(key)
        fact = TaggedFact(
            tag=f"S{len(self._ev.facts) + 1}",
            source_type=source_type,
            source_id=source_id,
            text=text,
            detail=detail or text,
            source_url=source_url,
            as_of=as_of,
            verified=verified,
            kind=kind,
        )
        self._ev.facts.append(fact)
        self._check_stale(fact)
        return fact

    def warn(self, code: str, message: str, source_id: Optional[str] = None) -> None:
        note = WarningNote(code, message, source_id)
        if note not in self._ev.warnings:
            self._ev.warnings.append(note)


    # ---------- Record helper methods for fetchers to call -------------------

    def add_course(self, course: Course) -> Optional[TaggedFact]:
        """The basic 'what is this course' fact."""
        credits = credits_label(course)
        credits = f", {credits}" if credits else ""
        text = f"{course.course_id}: {course.name}{credits}. {course.description}".strip()
        return self.add(
            "course", course.course_id, text,
            detail=f"{course.name}{credits}",
            source_url=course_url(course), as_of=course.fetched_on,
        )
 
    def add_course_fact(self, course: Course, text: str, detail: str = "",
                        *, verified: bool = True,
                        kind: Optional[str] = None) -> Optional[TaggedFact]:
        """Any extra fact about a course (eligibility result, raw prereq text...)."""
        return self.add(
            "course", course.course_id, text, detail,
            source_url=course_url(course), as_of=course.fetched_on, verified=verified,
            kind=kind,
        )

    def add_requirement_fact(self, req: Requirement, text: str, detail: str = "",
                             *, verified: bool = True) -> Optional[TaggedFact]:
        fact = self.add(
            "requirement", req.requirement_id, text, detail,
            source_url=req.source_url, as_of=req.verified_on, verified=verified,
        )
        if fact is not None and not verified:
            self.warn(
                "requirement_unverified",
                f"Part of {req.name} is catalog text that wasn't checked by code; "
                "present it as 'per the catalog' and suggest confirming with an advisor.",
                req.requirement_id,
            )
        return fact

    
    def add_prereqs(self, course: Course) -> list[TaggedFact]:
        """Turn Course.prereq_tree into facts.
        None -> no fact, `prereqs_unparsed` warning (None != "no prereqs")
        empty all_of -> verified "no prerequisites" fact
        course nodes -> one verified fact
        each `other` -> its own UNVERIFIED fact + `prereq_unverified` warning
        """
        cid = course.course_id
        if course.prereq_tree is None:
            self.warn(
                "prereqs_unparsed",
                f"Prerequisites for {cid} haven't been loaded; don't state whether "
                "it has any — suggest checking Testudo.",
                cid,
            )
            return []

        structured, others = render_prereq(course.prereq_tree)
        facts: list[Optional[TaggedFact]] = []
        if not structured and not others:
            facts.append(self.add_course_fact(
                course, f"{cid} has no prerequisites.", "prereqs: none"))
        if structured:
            facts.append(self.add_course_fact(
                course, f"Prerequisites for {cid}: {structured}.", f"prereq: {structured}"))
        for t in others:
            facts.append(self.add_course_fact(
                course, f"{cid} prerequisite (catalog text): {t}", t, verified=False))
        if others:
            self.warn(
                "prereq_unverified",
                f"Part of {cid}'s prerequisites is catalog text that code can't check; "
                "quote it and suggest confirming with the department.",
                cid,
            )
        return [f for f in facts if f is not None]
    
    
    def add_requirement(self, req: Requirement) -> list[TaggedFact]:
        """Turns a Requirement into facts.
        * The code-checkable part of the rule tree -> one verified fact.
        * Each `text` node -> its own UNVERIFIED fact (catalog prose nobody encoded).
        * Requirement.verified == False -> everything is unverified.
        """
        structured, texts = render_rule(req.rule)
        facts: list[TaggedFact] = []
        if structured:
            f = self.add_requirement_fact(
                req, f"{req.name} ({req.category}) requires: {structured}.",
                detail=f"requires: {structured}", verified=req.verified,
            )
            if f:
                facts.append(f)
        for t in texts:
            f = self.add_requirement_fact(
                req, f"{req.name} also says (catalog text): {t}",
                detail=t, verified=False,
            )
            if f:
                facts.append(f)
        return facts


    def _check_stale(self, fact: TaggedFact) -> None:
        if fact.as_of and (self._today - fact.as_of).days > STALE_AFTER_DAYS:
            self.warn(
                "stale_data",
                f"Data for {fact.source_id} was last updated {fact.as_of.isoformat()} "
                "and may be out of date.",
                fact.source_id,
            )
 
    def build(self) -> Evidence:
        return self._ev