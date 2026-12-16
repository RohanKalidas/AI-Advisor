"""
Per-route fact fetchers; turns a routed Question into Evidence. 
Enters through the EvidenceBuilder class, and takes in normalized course IDs.
"""

from __future__ import annotations
from datetime import date
from typing import Iterable, Optional, Protocol
from contract import Blocker, Course, EligibilityResult, PrereqEvaluator, Requirement, RetrievalResult, Retriever, StudentProfile
from pod3_retrieval.evidence import Evidence, EvidenceBuilder

class RecordStore(Protocol):
    """What the fetchers need from the data layer"""
 
    def get_course(self, course_id: str) -> Optional[Course]:
        pass
   
    def get_requirement(self, requirement_id: str) -> Optional[Requirement]: 
        pass


def fetch_lookup(store: RecordStore, course_ids: Iterable[str] = (), 
                     requirement_ids: Iterable[str] = (), *, today: Optional[date] = None,
                     ) -> Evidence:
    """Exact lookups for the 'lookup route', for both courses and requirements.
    Found course -> course fact (+ prerequisite note, if any)
    Found requirement -> structured rule fact + unverified fact found per text node
    Not found -> warning, comes with no fact"""
        
    b = EvidenceBuilder("lookup", today=today)
        
    for cid in course_ids:
        course = store.get_course(cid)
        if course is None:
            b.warn("not_found", f"No course record found for {cid}.", cid)
            continue
        b.add_course(course)
        b.add_prereqs(course)

    _add_requirements(b, store, requirement_ids)
    return b.build()


def _add_requirements(b: EvidenceBuilder, store: RecordStore, requirement_ids: Iterable[str]) -> None:
    for rid in requirement_ids:
        req = store.get_requirement(rid)
        if req is None:
            b.warn("not_found", f"No requirement record found for {rid}.", rid)
            continue
        b.add_requirement(req)


def _blocker_phrase(bl: Blocker, in_progress: set[str]) -> str:
    grade = f" (min {bl.required_grade})" if bl.required_grade else ""
    if bl.kind == "missing_course":
        note = " — in progress, doesn't count yet" if bl.course_id in in_progress else ""
        return f"{bl.course_id}{grade}{note}"
    if bl.kind == "grade_too_low":
        # A retake: the evaluator ranks the finished attempt above the in-progress one.
        note = " — currently retaking, in-progress attempt doesn't count yet" if bl.course_id in in_progress else ""
        return f"{bl.course_id}: earned {bl.actual_grade}, needs {bl.required_grade}{note}"
    return bl.text or bl.kind


def _unmet_phrase(node, by_id: dict, in_progress: set, nested: bool = False) -> Optional[str]:
    """Render only the unsatisfied part of a prereq tree, keeping its and/or structure.
    Assumes status == not_eligible, so every unmet node has a course blocker; an 'other' node
    appears only as a permission alternative inside any_of."""
    if node.kind == "course":
        bl = by_id.get(node.course_id)
        return _blocker_phrase(bl, in_progress) if bl else None
    if node.kind == "other":
        return None
    parts = [_unmet_phrase(ch, by_id, in_progress, nested=True) for ch in node.children]
    if node.kind == "any_of":
        # A permission route is an alternative the student hasn't used ("…; or permission of
        # instructor"): name it so the answer says "X and Y, or permission", not just "X and Y".
        parts = [p if p is not None or ch.kind != "other" or not _is_permission(ch.text) else ch.text
                 for p, ch in zip(parts, node.children)]
        if not parts or any(p is None for p in parts):   # an option is satisfied
            return None
        return parts[0] if len(parts) == 1 else "one of " + " or ".join(parts)
    parts = [p for p in parts if p]                       # all_of: keep unmet children
    if not parts:
        return None
    joined = " and ".join(parts)
    return f"({joined})" if nested and len(parts) > 1 else joined


def _is_permission(text: Optional[str]) -> bool:
    """Same test the evaluator uses for a permission_required blocker."""
    t = (text or "").lower()
    return "permission" in t or "approval" in t


def _norm(text: str) -> str:
    """Whitespace/case-insensitive key so the same catalog text isn't added twice."""
    return " ".join(text.split()).casefold()


def fetch_check(store: RecordStore, evaluator: PrereqEvaluator, course_ids: Iterable[str],
    profile: Optional[StudentProfile], *, today: Optional[date] = None,
    requirement_ids: Iterable[str] = ()) -> Evidence:
    """Eligibility facts for the `check` route. Pod 1's evaluator decides while this reports.
    Always includes the course + prereq facts so the answer can explain the rule.
    * no profile        -> `no_profile` warning, prereq facts only (nothing to check against)
    * eligible          -> verified "meets the prerequisites" fact
    * not_eligible      -> verified fact listing missing / low-grade courses
    * unknown           -> fact saying code couldn't decide; permission/restriction
                           text becomes UNVERIFIED facts; unparsed -> warning only
    * any status        -> each entry in result.notes (restrictions code didn't parse,
                           e.g. "Permission of instructor") becomes an UNVERIFIED
                           RESTRICTION NOTE fact, skipping text already added above
    """
    b = EvidenceBuilder("check", today=today)
    in_progress = {t.course_id for t in profile.courses
                   if t.status == "in_progress"} if profile else set()

    if profile is not None and profile.unreadable:
        b.warn("profile_unreadable", "Part of the student's degree audit " 
        "couldn't be read; eligibility may be incomplete.")

    for cid in course_ids:
        course = store.get_course(cid)
        if course is None:
            b.warn("not_found", f"No course record found for {cid}.", cid)
            continue
        b.add_course(course)
        b.add_prereqs(course)

        if profile is None:
            b.warn("no_profile",
                   "No degree audit was provided, so eligibility can't be checked. "
                   "Explain the prerequisites and suggest uploading an audit.")
            continue

        result = evaluator.check(cid, profile)
        label = "Eligibility check (computed by code)"
        shown: set[str] = set()   # catalog text already added as a fact for this course

        if result.status == "eligible":
            b.add_course_fact(course, f"{label}: the student meets the prerequisites for {cid}.",
                              "eligibility: eligible", kind="eligibility")

        elif result.status == "not_eligible":
            by_id = {bl.course_id: bl for bl in result.blockers if bl.course_id}
            summary = _unmet_phrase(course.prereq_tree, by_id, in_progress) if course.prereq_tree else None
            if not summary:   # fallback: flat list, same as before
                summary = "; ".join(_blocker_phrase(bl, in_progress) for bl in result.blockers)
            b.add_course_fact(
                course,
                f"{label}: the student does NOT yet meet the prerequisites for {cid}. Still needed: {summary}.",
                f"eligibility: not eligible ({summary})",
                kind="eligibility",
            )

        else:  # unknown
            known = [_blocker_phrase(bl, in_progress) for bl in result.blockers
                    if bl.kind in ("missing_course", "grade_too_low")]
            msg = f"{label}: eligibility for {cid} could not be fully determined by code."
            detail = "eligibility: unknown"
            if known:
                msg += (f" Items code found not yet completed: {'; '.join(known)}. "
                        "Some may be alternatives; don't say whether the student is eligible.")
                detail += f" ({'; '.join(known)})"
            b.add_course_fact(course, msg, detail, kind="eligibility")
            for bl in result.blockers:
                if bl.kind in ("permission_required", "restriction") and bl.text:
                    b.add_course_fact(
                        course, f"{cid} {bl.kind.replace('_', ' ')} (catalog text): {bl.text}",
                        bl.text, verified=False, kind="restriction")
                    shown.add(_norm(bl.text))
                elif bl.kind == "unparsed":
                    if course.prereq_tree is not None and bl.text:
                        b.add_course_fact(
                            course, f"{cid} prerequisite clause code couldn't read (catalog text): {bl.text}",
                            bl.text, verified=False)
                        shown.add(_norm(bl.text))
                        b.warn("prereqs_unparsed",
                            f"Part of the prerequisites for {cid} couldn't be checked by code; "
                            "don't state whether the student is eligible.", cid)
                    else:
                        b.warn("prereqs_unparsed",
                            f"Prerequisites for {cid} haven't been loaded; don't state whether "
                            "the student is eligible — suggest checking Testudo.", cid)

        # Any status: restrictions the evaluator didn't check (major-only, dept permission...)
        for note in [course.raw.restrictions, *result.notes]:
            note = (note or "").strip()
            if not note or _norm(note) in shown:
                continue
            b.add_course_fact(
                course, f"{cid} restriction (RESTRICTION NOTE, not checked by code): {note}",
                note, verified=False, kind="restriction")
            shown.add(_norm(note))

    # Requirement rules the question is about (e.g. the student's own track), same facts
    # as lookup. Whether the student has met them is Pod 4's audit, not decided here.
    _add_requirements(b, store, requirement_ids)
    return b.build()


def fetch_search(retriever: Retriever, question: str, k: int = 5, *, today: Optional[date] = None) -> Evidence:
    """Semantic search for the `search` route.
    `question` is Person A's cleaned/rewritten question. The similarity threshold
    is applied inside `retrieve`, so an empty result means nothing
    relevant was found, and the evidence comes back with no facts.
    Assembly turns that into `insufficient_evidence`.

    Records keep the retriever's order (most relevant first). `edges` are
    ignored: prereq facts come from each course's prereq_tree, the same as lookup.
    """
    b = EvidenceBuilder("search", today=today)
    result: RetrievalResult = retriever.retrieve(question, k=k)

    for course in result.courses:
        b.add_course(course)
        b.add_prereqs(course)

    for req in result.requirements:
        b.add_requirement(req)

    return b.build()