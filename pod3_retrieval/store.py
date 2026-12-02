"""
The real RecordStore behind fetchers.py: courses from Pod 1, requirements from Pod 2.

* Courses: Pod 1's InMemoryCourseGraph over every courses_*_parsed.json (the output
  of apply_trees.py), loaded by courses.load_catalog_courses, the same loader
  ingest_courses.py uses for Pinecone.
* Requirements: Pod 2 has no store class yet, only JSON files, so this module
  loads pod2_requirements/data/*.json into a plain id -> Requirement dict.
  This is NOT the RequirementStore from contract.py; that's Pod 2's to build.
  Once it exists, swap it in for the dict here.

Usage:
    store = CatalogStore.default()
    fetch_lookup(store, ["CMSC351"], ["cs-lower-core"])
"""

from __future__ import annotations
import json
from pathlib import Path
from typing import Iterable, Optional, Protocol, Union

from contract import Course, Requirement
from pod1_data_graph.course_graph import InMemoryCourseGraph
from pod3_retrieval.courses import COURSES_DATA_DIR, load_catalog_courses
from pod3_retrieval.ids import REQ_DATA_DIR

PathLike = Union[str, Path]


def load_requirements(source: PathLike = REQ_DATA_DIR) -> list[Requirement]:
    """Validate every record in a Pod 2 JSON file, or in every *.json in a directory.
    Files are read in sorted order, so the result is deterministic."""
    source = Path(source)
    files = sorted(source.rglob("*.json")) if source.is_dir() else [source]
    if not files:
        raise FileNotFoundError(f"No requirement JSON files found at {source}")
    reqs: list[Requirement] = []
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError(f"{f.name}: expected a JSON list of requirements")
        for i, rec in enumerate(data):
            try:
                reqs.append(Requirement.model_validate(rec))
            except Exception as e:  # name the bad record instead of a bare pydantic dump
                rid = rec.get("requirement_id", f"#{i}") if isinstance(rec, dict) else f"#{i}"
                raise ValueError(f"{f.name}: invalid requirement {rid}: {e}") from e
    return reqs


class _CourseSource(Protocol):
    def get_course(self, course_id: str) -> Optional[Course]: ...


class CatalogStore:
    """RecordStore for fetchers.py: a course graph plus requirements indexed by id.
    `courses` is anything with get_course, so tests can pass a fake."""

    def __init__(self, courses: _CourseSource, requirements: Iterable[Requirement]):
        self.courses = courses
        self.requirements: dict[str, Requirement] = {}
        for r in requirements:
            if r.requirement_id in self.requirements:
                # Silently keeping one would let a lookup answer from the wrong rule.
                raise ValueError(f"Duplicate requirement_id: {r.requirement_id}")
            self.requirements[r.requirement_id] = r

    @classmethod
    def default(cls, courses_source: PathLike = COURSES_DATA_DIR,
                requirements_dir: PathLike = REQ_DATA_DIR) -> "CatalogStore":
        """All of Pod 1's parsed course files + all of Pod 2's requirement files."""
        return cls(InMemoryCourseGraph(load_catalog_courses(courses_source)),
                   load_requirements(requirements_dir))

    def get_course(self, course_id: str) -> Optional[Course]:
        return self.courses.get_course(course_id)

    def get_requirement(self, requirement_id: str) -> Optional[Requirement]:
        return self.requirements.get(requirement_id)
