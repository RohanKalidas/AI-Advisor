
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from pinecone import Pinecone
from pydantic import ValidationError

from pod3_retrieval.models import Course


# Project paths
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = (
    PROJECT_ROOT
    / "pod1_data_graph"
    / "data"
    / "courses_CMSC.json"
)
ENV_PATH = PROJECT_ROOT / "pod3_retrieval" / "api.env"

load_dotenv(ENV_PATH)

API_KEY = os.getenv("PINECONE_API_KEY")
INDEX_NAME = "umd-courses"
NAMESPACE = "courses"

if not API_KEY:
    raise RuntimeError(
        "PINECONE_API_KEY is missing. Check pod3_retrieval/api.env"
    )


def build_course_text(course: Course) -> str:
    """Build searchable text from the retained course fields."""

    gen_ed = "; ".join(
        ", ".join(group)
        for group in course.gen_ed
    )

    core = ", ".join(course.core)

    # Keep None distinct from an explicitly empty string.
    raw_relationships = "\n".join(
        f"{field}: {'None' if value is None else value}"
        for field, value in course.raw.model_dump().items()
    )

    fetched_on = (
        course.fetched_on.isoformat()
        if course.fetched_on is not None
        else "None"
    )

    return (
        f"Course ID: {course.course_id}\n"
        f"Course Name: {course.name}\n"
        f"Department: {course.dept_id}\n"
        f"Description: {course.description}\n"
        f"Credits: {course.credits_min}-{course.credits_max}\n"
        f"Gen Ed: {gen_ed}\n"
        f"Core: {core}\n"
        f"Raw Relationships:\n{raw_relationships}\n"
        f"Fetched On: {fetched_on}"
    )


def load_courses():
    """Load, validate, normalize, and deduplicate course records."""

    with DATA_PATH.open("r", encoding="utf-8") as file:
        raw_courses = json.load(file)

    if not isinstance(raw_courses, list):
        raise ValueError(
            "Expected the JSON file to contain a list of courses."
        )

    unique_courses = {}

    for record in raw_courses:
        try:
            course = Course.model_validate(record)
        except ValidationError as exc:
            print(f"Skipping invalid course record: {exc}")
            continue

        course_id = course.course_id.strip().upper()
        name = course.name.strip()

        if not course_id or not name:
            print(f"Skipping incomplete course: {record}")
            continue

        unique_courses[course_id] = {
            "_id": course_id,
            "text": build_course_text(course),

            # Structured metadata
            "course_id": course_id,
            "name": name,
            "dept_id": course.dept_id,
            "description": course.description,
            "credits_min": course.credits_min,
            "credits_max": course.credits_max,

            # Preserve nested structures
            "gen_ed": json.dumps(course.gen_ed),
            "core": course.core,

            # Preserve original relationship values, including nulls
            "raw": json.dumps(course.raw.model_dump()),

            # Store the date as an ISO-formatted string
            "fetched_on": (
                course.fetched_on.isoformat()
                if course.fetched_on is not None
                else None
            ),
        }

    return list(unique_courses.values())


def main():
    courses = load_courses()

    if not courses:
        raise RuntimeError(
            f"No valid courses found in {DATA_PATH}"
        )

    print(f"Loaded {len(courses)} unique CMSC courses.")

    pc = Pinecone(api_key=API_KEY)
    existing_indexes = pc.list_indexes().names()

    # Create the index only if it doesn't already exist.
    if INDEX_NAME not in existing_indexes:
        pc.create_index_for_model(
            name=INDEX_NAME,
            cloud="aws",
            region="us-east-1",
            embed={
                "model": "llama-text-embed-v2",
                "field_map": {"text": "text"},
            },
        )
        print(f"Created index: {INDEX_NAME}")

    index = pc.Index(INDEX_NAME)

    # Upload records in batches.
    batch_size = 50

    for start in range(0, len(courses), batch_size):
        batch = courses[start:start + batch_size]

        index.upsert_records(
            namespace=NAMESPACE,
            records=batch,
        )

        uploaded = min(start + len(batch), len(courses))
        print(f"Uploaded {uploaded}/{len(courses)}")

    print("CMSC course ingestion complete.")


if __name__ == "__main__":
    main()
