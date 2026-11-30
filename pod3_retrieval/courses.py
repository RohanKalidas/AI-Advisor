"""
The one course loader for Pod 3. store.py, PodThreeAdvisor.default() and
ingest_courses.py all call load_catalog_courses(), so Pinecone, lookup and
eligibility checks see the same set of courses.

Reads every pod1_data_graph/data/courses_*_parsed.json (CMSC, MATH, ...), validates
each record against contract.Course, strips names, skips invalid or nameless records
with a warning, and deduplicates by course_id (the later file in sorted order wins).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Union

from pydantic import ValidationError

from contract import Course

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
COURSES_DATA_DIR = ROOT / "pod1_data_graph" / "data"
COURSES_GLOB = "courses_*_parsed.json"

PathLike = Union[str, Path]


def parsed_course_files(data_dir: PathLike = COURSES_DATA_DIR) -> list[Path]:
    """Every parsed course file in data_dir, sorted so loading is deterministic."""
    return sorted(Path(data_dir).glob(COURSES_GLOB))


def load_catalog_courses(source: PathLike = COURSES_DATA_DIR) -> list[Course]:
    """Courses from every parsed file in a directory, or from one file.
    Raises FileNotFoundError if there are no files, ValueError if a file isn't a list."""
    source = Path(source)
    files = parsed_course_files(source) if source.is_dir() else [source]
    if not files:
        raise FileNotFoundError(f"No {COURSES_GLOB} files found in {source}")

    unique: dict[str, Course] = {}
    for path in files:
        records = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(records, list):
            raise ValueError(f"Expected {path.name} to contain a list of courses.")
        for i, record in enumerate(records):
            try:
                course = Course.model_validate(record)
            except ValidationError as exc:
                log.warning("%s: skipping invalid course record #%d: %s", path.name, i, exc)
                continue
            # contract.CourseId already enforces an upper-case, trimmed id.
            name = course.name.strip()
            if not name:
                log.warning("%s: skipping course %s with no name", path.name, course.course_id)
                continue
            if name != course.name:
                course = course.model_copy(update={"name": name})
            unique[course.course_id] = course
    return list(unique.values())
