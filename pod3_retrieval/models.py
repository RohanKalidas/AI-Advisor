
from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class RawRelationships(BaseModel):
    """Original relationship text from Pod 1."""

    model_config = ConfigDict(extra="ignore")

    prereqs: str | None = None
    coreqs: str | None = None
    restrictions: str | None = None
    also_offered_as: str | None = None
    credit_granted_for: str | None = None
    formerly: str | None = None
    additional_info: str | None = None


class Course(BaseModel):
    """Course data used by Pod 3."""

    model_config = ConfigDict(extra="ignore")

    course_id: str
    name: str
    dept_id: str

    credits_min: float
    credits_max: float
    description: str = ""

    gen_ed: list[list[str]] = Field(default_factory=list)
    core: list[str] = Field(default_factory=list)

    raw: RawRelationships = Field(default_factory=RawRelationships)
    fetched_on: date | None = None
