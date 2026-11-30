
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from pinecone import Pinecone
from pydantic import ValidationError

from contract import Course


# Project paths
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "pod1_data_graph" / "data"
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
    """Build semantic embedding text from course information."""

    gen_ed = "; ".join(
        ", ".join(group)
        for group in course.gen_ed
    )

    core = ", ".join(course.core)

    semesters = ", ".join(
        str(term) for term in course.semesters_offered
    )

    coreq_ids = ", ".join(
        str(course_id) for course_id in course.coreq_ids
    )

    cross_listed_ids = ", ".join(
        str(course_id) for course_id in course.cross_listed_ids
    )

    # Include original relationship wording, but omit missing values.
    raw_relationships = "\n".join(
        f"{field}: {value}"
        for field, value in course.raw.model_dump().items()
        if value is not None and value.strip()
    )

    return (
        f"Course ID: {course.course_id}\n"
        f"Course Name: {course.name}\n"
        f"Department: {course.dept_id}\n"
        f"Description: {course.description}\n"
        f"Credits: {course.credits_min}-{course.credits_max}\n"
        f"Gen Ed: {gen_ed}\n"
        f"Core: {core}\n"
        f"Semesters Offered: {semesters}\n"
        f"Corequisite IDs: {coreq_ids}\n"
        f"Cross-listed IDs: {cross_listed_ids}\n"
        f"Raw Relationships:\n{raw_relationships}"
    )


def load_courses():
    """Load, validate, normalize, and deduplicate courses across all parsed files."""

    parsed_files = sorted(DATA_DIR.glob("courses_*_parsed.json"))

    if not parsed_files:
        raise FileNotFoundError(
            f"No parsed course files found in {DATA_DIR}"
        )

    unique_courses = {}

    for file_path in parsed_files:
        print(f"Loading {file_path.name}...")

        with file_path.open("r", encoding="utf-8") as file:
            raw_courses = json.load(file)

        if not isinstance(raw_courses, list):
            raise ValueError(
                f"Expected {file_path.name} to contain a list of courses."
            )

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

            # Serialize nested structures for Pinecone metadata.
            metadata = {
                "_id": course_id,
                "text": build_course_text(course),

                "course_id": course_id,
                "name": name,
                "dept_id": course.dept_id,
                "credits_min": course.credits_min,
                "credits_max": course.credits_max,
                "description": course.description,
                "gen_ed": json.dumps(course.gen_ed),
                "core": course.core,
                "semesters_offered": [
                    str(term) for term in course.semesters_offered
                ],
                "raw": json.dumps(course.raw.model_dump()),
                "coreq_ids": [
                    str(cid) for cid in course.coreq_ids
                ],
                "cross_listed_ids": [
                    str(cid) for cid in course.cross_listed_ids
                ],
            }

            # Only include prereq_tree when it exists.
            if course.prereq_tree is not None:
                metadata["prereq_tree"] = json.dumps(
                    course.prereq_tree.model_dump(mode="json")
                )

            # Only include fetched_on when it exists.
            if course.fetched_on is not None:
                metadata["fetched_on"] = course.fetched_on.isoformat()

            # Deduplicate across all files using course_id.
            unique_courses[course_id] = metadata

    print(f"Discovered {len(parsed_files)} parsed course files.")

    return list(unique_courses.values())


def main():
    courses = load_courses()

    if not courses:
        raise RuntimeError(
            f"No valid courses found in {DATA_DIR}"
        )

    print(
        f"Loaded {len(courses)} unique courses across all departments."
    )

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

    print("Course ingestion complete.")


if __name__ == "__main__":
    main()
