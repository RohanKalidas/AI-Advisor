"""
UMD AI Advisor: v0.11 CONTRACT (draft until frozen at kickoff)

This file is the one thing every pod agrees on. Rules:
  * Everyone builds against these shapes. Stubs return them; real code returns them.
  * Changes go through the EDGE Lead and get announced to everyone.
  * Raw umd.io text is never edited. Parsed fields sit beside it.
  * Code decides whether a plan or an eligibility check passes. The LLM only explains.

Requires: pip install "pydantic>=2"

Conventions
  * Course IDs are upper case with no space: "CMSC351", "MATH141H".
  * Department IDs are 4 uppercase letters: "CMSC", "MATH", "STAT".
  * Term codes are YYYYMM, e.g. 202701 = Spring 2027 (01 = spring, 08 = fall;
    verify against umd.io).
  * Prerequisite trees: prereq_tree None  = "not parsed yet" (NOT "no prerequisites").
                        all_of with no children = "no prerequisites".
  * "Unknown" is never "satisfied". Anything unverified must say so.

v0.6: AskRequest gains a bounded `history`; Advisor.answer gains `history`.
v0.7: history cap raised to 10 messages; StudentProfile gains target_graduation_term and interests;
      PlanRequest.graduation_term is optional and falls back to the profile's target.
v0.8: RuleNode gains `dynamic_ulc`; Requirement gains `allow_overlap` (defaults to False);
      EligibilityResult gains `notes` for raw restriction strings.
v0.8.1: DeptId pattern enforced on Course.dept_id, exclude_depts, and equivalent_depts;
        strict bounds, disjoint equivalence groups, and single-discipline semantics defined for `dynamic_ulc`.

v0.9: (all majors) RuleNode gains `pool` ("two 400-level STAT courses"); PrereqNode courses gain
      `concurrent_ok` ("completed or concurrently enrolled in"). Both are additive: old data still loads.
v0.10: PlannedSemester gains `gen_eds` (GenEdSlot): a Gen Ed the student still has to choose, with examples.
v0.11: (every major) RuleNode gains `label` (the name of a part or track) and pools gain `patterns` ("ARTT33*").

Known limitations (v1): repeated courses, transfer equivalencies, residency rules and
  upper-level credit rules are not modelled. Pod 2 decides how double-counting is handled;
  any rule it cannot encode becomes a "text" rule, which counts as unverified.
Privacy: raw audits and chat history are never logged, and audits are never committed. Develop with synthetic or redacted
  audits. Retention and third-party LLM use are undecided until the club approves them.
"""
from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Annotated, Literal, Optional, Protocol

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    StringConstraints,
    computed_field,
    model_validator,
)

CourseId = Annotated[str, StringConstraints(pattern=r"^[A-Z]{4}\d{3}[A-Z]{0,2}$")]
DeptId = Annotated[str, StringConstraints(pattern=r"^[A-Z]{4}$")]
# Several courses at once: "PSYC4**" (any 400-level), "ARTT33*", "CHIN201-206", "RUSS409+" (409 and 409A, 409B...).
CoursePattern = Annotated[str, StringConstraints(pattern=r"^[A-Z]{4}(\d{3}-\d{3}|\d{3}\+|\d\d\*|\d\*\*|\*\*\*)$")]
# UMD term months (ASSUMED, verify against umd.io before freezing): 01 spring, 05 summer, 08 fall, 12 winter.
TERM_MONTHS = (1, 5, 8, 12)


def _check_term(v: int) -> int:
    if v % 100 not in TERM_MONTHS:
        raise ValueError(f"term code {v} has an unknown month; expected one of {TERM_MONTHS}")
    return v


TermCode = Annotated[int, Field(ge=200001, le=209912), AfterValidator(_check_term)]

# A plan can only be "verified" if Planner.validate actually ran all of these.
REQUIRED_CHECKS = ("prerequisites", "offerings", "credits", "requirements")


# --------------------------------------------------------------------------
# 1. COURSES  (owner: Pod 1, Data & Graph)
# --------------------------------------------------------------------------

class RawRelationships(BaseModel):
    """Text exactly as umd.io returns it under `relationships`. Do not edit."""
    prereqs: Optional[str] = None
    coreqs: Optional[str] = None
    restrictions: Optional[str] = None
    also_offered_as: Optional[str] = None
    credit_granted_for: Optional[str] = None
    formerly: Optional[str] = None
    additional_info: Optional[str] = None


class PrereqNode(BaseModel):
    """AND/OR tree for a prerequisite expression.

    "Minimum grade of C- in CMSC250 and CMSC216" becomes:
      all_of[ course(CMSC250, C-), course(CMSC216, C-) ]
    Anything the parser can't express ("permission of instructor") becomes
    kind="other" with the original wording in `text`. Never silently drop it.
    """
    kind: Literal["course", "all_of", "any_of", "other"]
    course_id: Optional[CourseId] = None   # when kind == "course"
    min_grade: Optional[str] = None        # e.g. "C-"
    concurrent_ok: bool = False            # course may be taken in the same term, not only before
    children: list[PrereqNode] = Field(default_factory=list)  # all_of / any_of
    text: Optional[str] = None             # when kind == "other"

    @model_validator(mode="after")
    def _check(self) -> "PrereqNode":
        k = self.kind
        if k == "course":
            if not self.course_id:
                raise ValueError("kind='course' needs a course_id")
            if self.children or self.text:
                raise ValueError("a course node has no children or text")
        else:
            if self.course_id or self.min_grade:
                raise ValueError(f"kind='{k}' cannot carry course_id or min_grade")
            if self.concurrent_ok:
                raise ValueError(f"kind='{k}' cannot carry concurrent_ok")
            if k == "other":
                if not self.text:
                    raise ValueError("kind='other' needs the original text")
                if self.children:
                    raise ValueError("an 'other' node has no children")
            else:
                if self.text:
                    raise ValueError(f"kind='{k}' cannot carry text")
                if k == "any_of" and not self.children:
                    raise ValueError("any_of needs at least one child")
        return self

    @classmethod
    def no_prerequisites(cls) -> "PrereqNode":
        return cls(kind="all_of")


class Course(BaseModel):
    course_id: CourseId               # "CMSC351"
    name: str
    dept_id: DeptId                   # "CMSC"
    credits_min: float = Field(ge=0)  # umd.io sends credits as a string; normalize. 0 is allowed
    credits_max: float = Field(ge=0)  # same as min unless variable-credit
    description: str = ""
    gen_ed: list[list[str]] = Field(default_factory=list)
    # as umd.io gives it. Codes in one inner list count together; separate inner lists are alternatives.
    # "DSNL|BSCI180" is lab credit that also needs BSCI180. See pod4_audit_plan/gen_ed.py.
    core: list[str] = Field(default_factory=list)
    # Only terms CONFIRMED from the Schedule of Classes. Missing = unknown, not "not offered".
    semesters_offered: list[TermCode] = Field(default_factory=list)

    raw: RawRelationships = Field(default_factory=RawRelationships)

    prereq_tree: Optional[PrereqNode] = None     # None = not parsed yet
    coreq_ids: list[CourseId] = Field(default_factory=list)
    cross_listed_ids: list[CourseId] = Field(default_factory=list)
    fetched_on: Optional[date] = None   # when this record was pulled from umd.io

    @model_validator(mode="after")
    def _check(self) -> "Course":
        if self.credits_min > self.credits_max:
            raise ValueError("credits_min is greater than credits_max")
        if self.course_id[:4] != self.dept_id:
            raise ValueError("dept_id must match the first four letters of course_id")
        return self


class EdgeType(str, Enum):
    PREREQ = "prereq"
    COREQ = "coreq"
    CROSS_LISTED = "cross_listed"
    SATISFIES = "satisfies"           # course -> requirement


class Edge(BaseModel):
    """Flat edge for traversal. AND/OR logic lives in Course.prereq_tree, not here."""
    source: str                       # course_id
    target: str                       # course_id, or requirement_id for SATISFIES
    type: EdgeType


# --------------------------------------------------------------------------
# 2. REQUIREMENTS  (owner: Pod 2)
# --------------------------------------------------------------------------

class RuleNode(BaseModel):
    """What it takes to satisfy a requirement.

    dynamic_ulc (Upper Level Concentration):
      Satisfied when the student completes at least `min_credits` of courses at or
      above `min_level` (where course level is `int(course_id[4:7])`) ALL WITHIN A
      SINGLE DISCIPLINE (`dept_id` bucket).
      * Courses whose `dept_id` is in `exclude_depts` (e.g. ["CMSC"]) never count.
      * Each inner list in `equivalent_depts` (e.g. [["MATH", "STAT"]]) merges those
        departments into a single combined discipline bucket before checking if any
        bucket reaches `min_credits`. Groups in `equivalent_depts` must be disjoint.
      * If `min_grade` is set (e.g. "C-"), only courses meeting that minimum grade count.

    pool (any course that fits a description, instead of a list of course IDs):
      Satisfied by `n` courses, or by `credits` credits, whichever is set, of courses that are
      in one of `depts` with a number from `min_level` to `max_level`, or are listed in `include`.
      * `exclude` never counts. An entry without a suffix covers every section type of that
        number: "MATH299" also excludes MATH299B.
      * `depts` is in order of preference: when a student has more than enough, earlier ones are used first.
      * "Any 400-level STAT course but STAT464" is
          pool(depts=["STAT"], min_level=400, max_level=499, exclude=["STAT464"], n=1).
      * `patterns` adds courses by shape, for rules over several departments or part of a level.

    label: what this part is called ("Physics", "Public Relations track"). Any kind can have one. It is
      only for people; code never reads it to decide anything.
    """
    kind: Literal["course", "all_of", "any_of", "n_of", "credits_of", "text", "dynamic_ulc", "pool"]
    course_id: Optional[CourseId] = None
    min_grade: Optional[str] = None
    n: Optional[int] = None           # n_of: complete n of the children; pool: this many courses
    credits: Optional[float] = None   # credits_of: this many credits from children; pool: this many credits
    children: list[RuleNode] = Field(default_factory=list)
    text: Optional[str] = None        # kind == "text": rules we can't encode yet
    label: Optional[str] = None       # any kind: the name of this part

    # --- Fields for dynamic_ulc ---
    min_credits: Optional[int] = None
    min_level: Optional[int] = None
    exclude_depts: Optional[list[DeptId]] = None
    equivalent_depts: Optional[list[list[DeptId]]] = None

    # --- Fields for pool (min_level is shared with dynamic_ulc) ---
    depts: Optional[list[DeptId]] = None
    max_level: Optional[int] = None
    include: Optional[list[CourseId]] = None
    patterns: Optional[list[CoursePattern]] = None
    exclude: Optional[list[CourseId]] = None

    @model_validator(mode="after")
    def _check(self) -> "RuleNode":
        k = self.kind
        allowed = {
            "course": {"course_id", "min_grade"},
            "all_of": {"children"},
            "any_of": {"children"},
            "n_of": {"children", "n"},
            "credits_of": {"children", "credits"},
            "text": {"text"},
            "dynamic_ulc": {"min_credits", "min_level", "exclude_depts", "equivalent_depts", "min_grade"},
            "pool": {"depts", "min_level", "max_level", "include", "patterns", "exclude", "n", "credits", "min_grade"},
        }[k]

        present = {
            f for f in (
                "course_id", "min_grade", "n", "credits", "text",
                "min_credits", "min_level", "exclude_depts", "equivalent_depts",
                "depts", "max_level", "include", "patterns", "exclude"
            ) if getattr(self, f) is not None
        }

        if self.children:
            present.add("children")
        extra = present - allowed
        if extra:
            raise ValueError(f"kind='{k}' cannot carry {sorted(extra)}")

        if k == "course" and not self.course_id:
            raise ValueError("kind='course' needs a course_id")
        if k in ("all_of", "any_of", "n_of", "credits_of") and not self.children:
            raise ValueError(f"{k} needs children")
        if k == "n_of" and (self.n is None or not 1 <= self.n <= len(self.children)):
            raise ValueError("n_of needs 1 <= n <= number of children")
        if k == "credits_of" and (self.credits is None or self.credits <= 0):
            raise ValueError("credits_of needs a positive credits value")
        if k == "text" and not self.text:
            raise ValueError("kind='text' needs the original wording")

        if k == "pool":
            if not self.depts and not self.include and not self.patterns:
                raise ValueError("kind='pool' needs depts, include or patterns")
            if (self.n is None) == (self.credits is None):
                raise ValueError("kind='pool' needs exactly one of n and credits")
            if (self.n is not None and self.n < 1) or (self.credits is not None and self.credits <= 0):
                raise ValueError("kind='pool' needs a positive n or credits")
            if self.depts and self.min_level is None:
                raise ValueError("kind='pool' with depts needs min_level")
            if self.max_level is not None and self.max_level < (self.min_level or 0):
                raise ValueError("kind='pool' has max_level below min_level")

        if k == "dynamic_ulc":
            if self.min_credits is None or not (1 <= self.min_credits <= 60):
                raise ValueError("kind='dynamic_ulc' needs min_credits between 1 and 60")
            if self.min_level is None or not (100 <= self.min_level <= 899):
                raise ValueError("kind='dynamic_ulc' needs min_level between 100 and 899")
            if self.exclude_depts is None:
                raise ValueError("kind='dynamic_ulc' needs exclude_depts list (can be empty)")
            if self.equivalent_depts:
                excluded = set(self.exclude_depts)
                seen: set[str] = set()
                for group in self.equivalent_depts:
                    gset = set(group)
                    if len(gset) < 2:
                        raise ValueError("each equivalent_depts group needs at least 2 distinct departments")
                    if gset & excluded:
                        raise ValueError("equivalent_depts cannot contain an excluded department")
                    if gset & seen:
                        raise ValueError("equivalent_depts groups cannot share departments")
                    seen |= gset

        return self


class Requirement(BaseModel):
    requirement_id: str               # "cs-major-core", "uh-colloquia"
    name: str
    category: Literal["major", "minor", "gen_ed", "program", "university"]
    program: Optional[str] = None     # "UH", "FIRE", "Scholars", "ACES"
    catalog_year: Optional[int] = None
    rule: RuleNode
    source_url: str                   # required: every rule traces to a page
    verified: bool = False            # True only after a second person checks it against the source
    verified_on: Optional[date] = None  # date of that check
    allow_overlap: bool = False       # False by default: courses cannot double-count unless source page permits

    @model_validator(mode="after")
    def _check(self) -> "Requirement":
        if self.verified and not self.verified_on:
            raise ValueError("a verified requirement needs verified_on")
        return self


def pattern_matches(pattern: str, course_id: str) -> bool:
    """"PSYC4**" matches PSYC489D; "CHIN201-206" matches CHIN203."""
    if course_id[:4] != pattern[:4]:
        return False
    if "-" in pattern:
        low, high = pattern[4:].split("-")
        return int(low) <= int(course_id[4:7]) <= int(high)
    return all(p in ("*", c) for p, c in zip(pattern[4:7], course_id[4:7]))


def pool_matches(rule: RuleNode, course_id: str) -> bool:
    """True if a course fits a pool rule (its department and number; grades are checked elsewhere)."""
    if any(course_id == x or (len(x) == 7 and course_id[:7] == x) for x in rule.exclude or []):
        return False
    if any(course_id == x or course_id == x + "H" for x in rule.include or []):
        return True
    if any(pattern_matches(p, course_id) for p in rule.patterns or []):
        return True
    return (course_id[:4] in (rule.depts or [])
            and (rule.min_level or 0) <= int(course_id[4:7]) <= (rule.max_level or 899))


# --------------------------------------------------------------------------
# 3. STUDENT PROFILE  (owner: Pod 4; everyone reads it)
# --------------------------------------------------------------------------

class TakenCourse(BaseModel):
    course_id: CourseId
    status: Literal["completed", "in_progress", "transfer"] = "completed"
    grade: Optional[str] = None       # "A", "C-", "P"; None if unknown
    credits: Optional[float] = Field(default=None, ge=0)
    term: Optional[TermCode] = None


class StudentProfile(BaseModel):
    courses: list[TakenCourse] = Field(default_factory=list)
    programs: list[str] = Field(default_factory=list)   # "CS-major", "STAT-minor", "UH"
    catalog_year: Optional[int] = None
    # Goals the student sets once, so they never depend on the chat window.
    target_graduation_term: Optional[TermCode] = None
    interests: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]] = Field(
        default_factory=list, max_length=10)
    # Parts of the audit the parser could not read. Show these to the student.
    unreadable: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------
# 4. ELIGIBILITY AND PLANS  (owners: Pod 1 for eligibility, Pod 4 for plans)
# --------------------------------------------------------------------------

class Blocker(BaseModel):
    """One reason a student is not (or may not be) eligible."""
    kind: Literal["missing_course", "grade_too_low", "permission_required", "restriction", "unparsed"]
    course_id: Optional[CourseId] = None
    required_grade: Optional[str] = None
    actual_grade: Optional[str] = None
    text: str = ""                    # original wording for permission / restriction / unparsed


class EligibilityResult(BaseModel):
    """status is 'unknown' whenever the evaluator cannot be sure: the tree is None (not parsed)
    or contains an 'other' node (permission, restriction). Unknown is never treated as eligible."""
    course_id: CourseId
    status: Literal["eligible", "not_eligible", "unknown"]
    blockers: list[Blocker] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)  # raw course restrictions (e.g. major/permission notes)

    @model_validator(mode="after")
    def _check(self) -> "EligibilityResult":
        if self.status == "eligible" and self.blockers:
            raise ValueError("an eligible result cannot have blockers")
        if self.status != "eligible" and not self.blockers:
            raise ValueError(f"a '{self.status}' result must say why")
        return self


class Issue(BaseModel):
    severity: Literal["error", "warning"]
    code: Literal[
        "PREREQ_UNMET", "NOT_OFFERED", "OFFERING_UNCONFIRMED",
        "CREDIT_LIMIT", "REQUIREMENT_UNMET", "RULE_UNVERIFIED",
    ]
    message: str
    course_id: Optional[CourseId] = None
    requirement_id: Optional[str] = None


class PlannedCourse(BaseModel):
    course_id: CourseId
    credits: float = Field(ge=0)
    counts_toward: list[str] = Field(default_factory=list)   # requirement_ids
    offering_confirmed: bool = False  # True only if the term is in Course.semesters_offered


class GenEdSlot(BaseModel):
    """A Gen Ed the student still needs. Code never picks the course; `examples` are suggestions."""
    label: str                        # "Humanities + Big Question"
    codes: list[str] = Field(min_length=1)          # ["DSHU", "SCIS"]: one course must have all of them
    credits: float = Field(default=3, ge=0)
    examples: list[CourseId] = Field(default_factory=list)


class PlannedSemester(BaseModel):
    term: TermCode
    label: str                        # "Fall 2026"
    courses: list[PlannedCourse] = Field(default_factory=list)
    gen_eds: list[GenEdSlot] = Field(default_factory=list)

    @computed_field
    @property
    def total_credits(self) -> float:
        return sum(c.credits for c in self.courses) + sum(g.credits for g in self.gen_eds)


class Plan(BaseModel):
    semesters: list[PlannedSemester] = Field(default_factory=list)
    requirement_status: dict[str, Literal["satisfied", "unsatisfied", "unverified"]] = Field(default_factory=dict)
    issues: list[Issue] = Field(default_factory=list)
    # Set ONLY by Planner.validate, after it recomputes issues from the data. Callers never set it.
    # "verified" needs all of REQUIRED_CHECKS. The list is evidence the checks ran, not proof they passed.
    checks_run: list[Literal["prerequisites", "offerings", "credits", "requirements"]] = Field(default_factory=list)

    @computed_field
    @property
    def status(self) -> Literal["verified", "plausible", "invalid"]:
        """verified: every required check ran, no issues, every checked requirement satisfied.
        plausible: no errors, but something is a warning or unverified.
        invalid: at least one error. The UI shows this; the LLM never overrides it."""
        if any(i.severity == "error" for i in self.issues):
            return "invalid"
        if (self.issues or not set(REQUIRED_CHECKS) <= set(self.checks_run) or not self.requirement_status
                or any(v != "satisfied" for v in self.requirement_status.values())):
            return "plausible"
        return "verified"


# --------------------------------------------------------------------------
# 5. ANSWERS  (owner: Pod 3)
# --------------------------------------------------------------------------

class Citation(BaseModel):
    source_type: Literal["course", "requirement"]
    source_id: str
    detail: str = ""                  # the fact used, e.g. "prereq: CMSC250, CMSC216"
    # Filled in by the backend from the retrieved record, never written by the LLM.
    source_url: Optional[str] = None
    as_of: Optional[date] = None      # fetched_on / verified_on of that record


class RetrievalResult(BaseModel):
    courses: list[Course] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)
    requirements: list[Requirement] = Field(default_factory=list)


class Answer(BaseModel):
    text: str
    status: Literal["answered", "insufficient_evidence", "off_topic"] = "answered"
    citations: list[Citation] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self) -> "Answer":
        if self.status == "answered" and not self.citations:
            raise ValueError("an 'answered' response needs at least one citation")
        return self


# Chat history limits. The schema REJECTS oversized requests; it does not silently trim.
# So the frontend must send only the most recent messages and shorten very long ones.
MAX_HISTORY_MESSAGES = 10     # 5 exchanges, oldest first, not including the new question
MAX_QUESTION_CHARS = 2000
MAX_HISTORY_CHARS = 4000      # per message. Assistant replies come back in history, so keep answers shorter


class Message(BaseModel):
    role: Literal["user", "assistant"]
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_HISTORY_CHARS)]


# --------------------------------------------------------------------------
# 6. INTERFACES  (what each component promises; stubs must obey these too)
# --------------------------------------------------------------------------

class CourseGraph(Protocol):            # Pod 1
    def get_course(self, course_id: str) -> Optional[Course]: ...
    def prereq_edges(self, course_id: str) -> list[Edge]: ...
    def unlocks(self, course_id: str) -> list[str]: ...   # courses that need this one


class PrereqEvaluator(Protocol):        # Pod 1 owns the ONE implementation; Pods 3 and 4 call it
    def check(self, course_id: str, profile: StudentProfile) -> EligibilityResult: ...


class RequirementStore(Protocol):       # Pod 2
    def get(self, requirement_id: str) -> Optional[Requirement]: ...
    def for_program(self, program: str) -> list[Requirement]: ...
    def satisfied_by(self, course_id: str) -> list[Requirement]: ...


class Retriever(Protocol):              # Pod 3
    def retrieve(self, question: str, k: int = 5) -> RetrievalResult: ...


class Advisor(Protocol):                # Pod 3
    def answer(self, question: str, profile: Optional[StudentProfile] = None,
               history: Optional[list[Message]] = None) -> Answer: ...


class AuditParser(Protocol):            # Pod 4
    def parse(self, audit_text: str) -> StudentProfile: ...


class Planner(Protocol):                # Pod 4
    def generate(self, req: PlanRequest) -> Plan: ...
    def validate(self, profile: StudentProfile, plan: Plan) -> Plan: ...  # recomputes issues, sets checks_run


# --------------------------------------------------------------------------
# 7. HTTP API  (one FastAPI app, one module per pod; the frontend calls these)
# --------------------------------------------------------------------------
#   POST /ask            AskRequest          -> Answer          (Pod 3)
#   POST /audit/parse    AuditParseRequest   -> StudentProfile  (Pod 4; the API layer turns
#                                                                the uploaded file into text)
#   POST /plan/generate  PlanRequest         -> Plan            (Pod 4)
#   POST /plan/validate  ValidatePlanRequest -> Plan            (Pod 4; used after the student edits)
#   GET  /courses/{course_id}                -> Course          (Pod 1)
#   GET  /requirements?program=UH            -> list[Requirement] (Pod 2)

class AskRequest(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_CHARS)]
    history: list[Message] = Field(default_factory=list, max_length=MAX_HISTORY_MESSAGES)  # earlier turns only
    profile: Optional[StudentProfile] = None   # present when the student uploaded an audit


class AuditParseRequest(BaseModel):
    audit_text: str = Field(repr=False)   # never log this; it is a student record


class PlanRequest(BaseModel):
    profile: StudentProfile           # profile.programs says which programs to plan for
    start_term: TermCode
    graduation_term: Optional[TermCode] = None   # if omitted, profile.target_graduation_term is used
    max_credits_per_term: float = Field(default=18, gt=0)

    @property
    def effective_graduation_term(self) -> int:
        """Planners use this, never graduation_term directly."""
        return self.graduation_term or self.profile.target_graduation_term

    @model_validator(mode="after")
    def _check(self) -> "PlanRequest":
        if self.graduation_term is None and self.profile.target_graduation_term is None:
            raise ValueError("no graduation term: set graduation_term or profile.target_graduation_term")
        if self.effective_graduation_term < self.start_term:
            raise ValueError("graduation term is before start_term")
        return self


class ValidatePlanRequest(BaseModel):
    profile: StudentProfile
    plan: Plan


PrereqNode.model_rebuild()
RuleNode.model_rebuild()
