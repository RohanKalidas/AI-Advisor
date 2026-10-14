"""
UMD AI Advisor: v0 CONTRACT (draft until frozen at kickoff)

This file is the one thing every track agrees on. Rules:
  * Everyone builds against these shapes. Stubs return them; real code returns them.
  * Changes go through the EDGE Lead and get announced to everyone.
  * Raw umd.io text is never edited. Parsed fields sit beside it.

Requires: pip install pydantic>=2
"""
from __future__ import annotations

from enum import Enum
from typing import Literal, Optional, Protocol

from pydantic import BaseModel, Field


# --------------------------------------------------------------------------
# 1. COURSES  (owner: Data & Graph pod)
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
    course_id: Optional[str] = None   # when kind == "course"
    min_grade: Optional[str] = None   # e.g. "C-"
    children: list[PrereqNode] = Field(default_factory=list)  # all_of / any_of
    text: Optional[str] = None        # when kind == "other"


class Course(BaseModel):
    course_id: str                    # "CMSC351"
    name: str
    dept_id: str                      # "CMSC"
    credits_min: float                # umd.io sends credits as a string; normalize
    credits_max: float                # same as min unless variable-credit
    description: str = ""
    gen_ed: list[list[str]] = Field(default_factory=list)  # as umd.io gives it; inner-list meaning is an OPEN QUESTION
    core: list[str] = Field(default_factory=list)
    semesters_offered: list[int] = Field(default_factory=list)  # e.g. 202601

    raw: RawRelationships = Field(default_factory=RawRelationships)

    # Filled in by the graph step. None means "not parsed yet", not "no prereqs".
    prereq_tree: Optional[PrereqNode] = None
    coreq_ids: list[str] = Field(default_factory=list)
    cross_listed_ids: list[str] = Field(default_factory=list)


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
# 2. REQUIREMENTS  (owner: Requirements pod)
# --------------------------------------------------------------------------

class RuleNode(BaseModel):
    """What it takes to satisfy a requirement."""
    kind: Literal["course", "all_of", "any_of", "n_of", "credits_of", "text"]
    course_id: Optional[str] = None
    n: Optional[int] = None           # n_of: complete n of the children
    credits: Optional[float] = None   # credits_of: this many credits from children
    children: list[RuleNode] = Field(default_factory=list)
    text: Optional[str] = None        # kind == "text": rules we can't encode yet


class Requirement(BaseModel):
    requirement_id: str               # "cs-major-core", "uh-colloquia"
    name: str
    category: Literal["major", "minor", "gen_ed", "program", "university"]
    program: Optional[str] = None     # "UH", "FIRE", "Scholars", "ACES"
    rule: RuleNode
    source_url: str                   # required: every rule traces to a page


# --------------------------------------------------------------------------
# 3. ANSWERS  (owner: RAG/ML pod)
# --------------------------------------------------------------------------

class Citation(BaseModel):
    source_type: Literal["course", "requirement"]
    source_id: str
    detail: str = ""                  # the fact used, e.g. "prereq: CMSC250, CMSC216"


class RetrievalResult(BaseModel):
    courses: list[Course] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)
    requirements: list[Requirement] = Field(default_factory=list)


class Answer(BaseModel):
    text: str
    citations: list[Citation] = Field(default_factory=list)


# --------------------------------------------------------------------------
# 4. INTERFACES  (what each component promises; stubs must obey these too)
# --------------------------------------------------------------------------

class CourseGraph(Protocol):            # Data & Graph pod
    def get_course(self, course_id: str) -> Optional[Course]: ...
    def prereq_edges(self, course_id: str) -> list[Edge]: ...
    def unlocks(self, course_id: str) -> list[str]: ...   # courses that need this one


class RequirementStore(Protocol):       # Requirements pod
    def get(self, requirement_id: str) -> Optional[Requirement]: ...
    def for_program(self, program: str) -> list[Requirement]: ...
    def satisfied_by(self, course_id: str) -> list[Requirement]: ...


class Retriever(Protocol):              # RAG/ML pod
    def retrieve(self, question: str, k: int = 5) -> RetrievalResult: ...


class Advisor(Protocol):                # RAG/ML pod
    def answer(self, question: str) -> Answer: ...


# --------------------------------------------------------------------------
# 5. HTTP API  (owner: Interface pod calls it; RAG/ML pod serves it)
# --------------------------------------------------------------------------
#   POST /ask    body: AskRequest   ->  200: Answer

class AskRequest(BaseModel):
    question: str


PrereqNode.model_rebuild()
RuleNode.model_rebuild()
