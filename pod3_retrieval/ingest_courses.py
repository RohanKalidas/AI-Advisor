import time
import json
import os

from pinecone import Pinecone

from contract import Course
from pod3_retrieval.config import INDEX_NAME, NAMESPACE, load_env
from pod3_retrieval.courses import COURSES_DATA_DIR, load_catalog_courses, parsed_course_files


DATA_DIR = COURSES_DATA_DIR

load_env()

API_KEY = os.getenv("PINECONE_API_KEY")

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


def course_to_record(course: Course) -> dict:
    """Pinecone record for one course. Nested structures are JSON-serialized
    because Pinecone metadata only holds flat values."""
    metadata = {
        "_id": course.course_id,
        "text": build_course_text(course),

        "course_id": course.course_id,
        "name": course.name,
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

    return metadata


def load_course_records(data_dir=DATA_DIR) -> list[dict]:
    """Pinecone records for every course the shared loader returns. Uses the same
    loader as CatalogStore and PodThreeAdvisor.default(), so Pinecone never holds a
    course that lookup and eligibility checks can't find."""
    for path in parsed_course_files(data_dir):
        print(f"Loading {path.name}...")
    return [course_to_record(c) for c in load_catalog_courses(data_dir)]


def upload_batch(index, batch, tries=6, sleep=time.sleep):
    """Upload one batch, waiting and trying again if Pinecone says we're going too fast (HTTP 429),
    which happens when loading every department at once."""
    for attempt in range(tries):
        try:
            index.upsert_records(namespace=NAMESPACE, records=batch)
            return
        except Exception as e:
            if getattr(e, "status", getattr(e, "status_code", None)) != 429 or attempt == tries - 1:
                raise
            wait = 10 * (attempt + 1)
            print(f"Pinecone rate limit reached, waiting {wait}s...")
            sleep(wait)


def main():
    courses = load_course_records()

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

        upload_batch(index, batch)

        uploaded = min(start + len(batch), len(courses))
        print(f"Uploaded {uploaded}/{len(courses)}")

    print("Course ingestion complete.")


if __name__ == "__main__":
    main()
