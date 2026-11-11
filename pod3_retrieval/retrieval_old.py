
import json
import os
from pathlib import Path
from typing import Optional, Protocol

from dotenv import load_dotenv
from pinecone import Pinecone
from pydantic import ValidationError

from contract import Course, RetrievalResult


# Configuration
POD3_DIR = Path(__file__).resolve().parent
ENV_PATH = POD3_DIR / "api.env"

INDEX_NAME = "umd-courses"
NAMESPACE = "courses"

# Metadata fields to retrieve from Pinecone
COURSE_FIELDS = [
    "course_id",
    "name",
    "dept_id",
    "description",
    "credits_min",
    "credits_max",
    "gen_ed",
    "core",
    "raw",
    "fetched_on",
]

load_dotenv(ENV_PATH)


def create_index_connection():
    """Connect to the existing Pinecone course index."""

    api_key = os.getenv("PINECONE_API_KEY")

    if not api_key:
        raise RuntimeError(
            "PINECONE_API_KEY is missing from pod3_retrieval/api.env"
        )

    pc = Pinecone(api_key=api_key)
    return pc.Index(INDEX_NAME)


def retrieve_courses(index, question: str, k: int = 5):
    """
    Retrieve the top-k courses matching a question.

    Pinecone's integrated embedding model embeds the question
    and searches the index. No similarity threshold is applied yet.
    """

    if not question.strip():
        return []

    response = index.search(
        namespace=NAMESPACE,
        query={
            "top_k": k,
            "inputs": {"text": question},
        },
        fields=COURSE_FIELDS,
    )

    return response.result.hits


def decode_metadata(fields):
    """Decode JSON strings stored in Pinecone metadata."""

    decoded = dict(fields)

    for field in ("gen_ed", "raw"):
        value = decoded.get(field)

        # Preserve missing and explicitly empty values.
        if value is None:
            continue

        try:
            decoded[field] = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            print(f"Warning: Could not decode metadata field '{field}'.")

    return decoded


class CourseSource(Protocol):
    """Anything that can hand back a full Course record (RecordStore, CourseGraph)."""

    def get_course(self, course_id: str) -> Optional[Course]: ...


def course_from_metadata(fields) -> Optional[Course]:
    """Rebuild a Course from decoded Pinecone metadata, or None if it won't validate.

    Pinecone has no prereq_tree, so the result keeps prereq_tree=None
    ("not parsed yet"), and the evidence layer warns about that.
    """
    data = {key: value for key, value in fields.items() if value is not None}
    try:
        return Course.model_validate(data)
    except ValidationError as exc:
        print(f"Warning: Skipping hit with invalid course metadata: {exc}")
        return None


class PineconeRetriever:
    """contract.Retriever over the Pinecone course index.

    Each hit is looked up by course_id in `store`, the authoritative record
    that carries prereq_tree, coreqs, and so on. Only hits missing from the
    store fall back to the Pinecone metadata. Hits keep Pinecone's order
    (most relevant first), and duplicate course_ids are dropped.

    `min_score`: hits scoring below it are discarded, so an empty result
    means nothing relevant was found. None keeps every hit.
    """

    def __init__(self, index, store: CourseSource, min_score: Optional[float] = None):
        self.index = index
        self.store = store
        self.min_score = min_score

    def retrieve(self, question: str, k: int = 5) -> RetrievalResult:
        courses: list[Course] = []
        seen: set[str] = set()

        for hit in retrieve_courses(self.index, question, k=k):
            if self.min_score is not None and hit.score < self.min_score:
                continue

            fields = decode_metadata(hit.fields)
            course_id = str(fields.get("course_id") or "").strip().upper()
            if not course_id or course_id in seen:
                continue

            course = self.store.get_course(course_id) or course_from_metadata(fields)
            if course is None:
                continue

            seen.add(course_id)
            courses.append(course)

        return RetrievalResult(courses=courses)


def display_results(question: str, hits):
    """Display retrieved courses and their metadata."""

    print(f"\nQuestion: {question}")
    print(f"Results returned: {len(hits)}")
    print("=" * 60)

    for rank, hit in enumerate(hits, start=1):
        fields = decode_metadata(hit.fields)

        print(f"\nRank: {rank}")
        print(f"Course ID: {fields.get('course_id', 'Unknown')}")
        print(f"Name: {fields.get('name', 'Unknown')}")
        print(f"Department: {fields.get('dept_id', 'Unknown')}")
        print(f"Score: {hit.score:.4f}")
        print(f"Description: {fields.get('description', '')}")

        print(
            f"Credits: {fields.get('credits_min', 'Unknown')}"
            f"-{fields.get('credits_max', 'Unknown')}"
        )

        print(f"Gen Ed: {fields.get('gen_ed', [])}")
        print(f"Core: {fields.get('core', [])}")

        print("\nRaw Relationships:")
        raw = fields.get("raw")

        if isinstance(raw, dict):
            for field, value in raw.items():
                print(f"  {field}: {value}")
        else:
            print(f"  {raw}")

        print(f"\nFetched On: {fields.get('fetched_on')}")
        print("-" * 60)


def main():
    index = create_index_connection()
    print(f"Connected to Pinecone index: {INDEX_NAME}")

    while True:
        question = input(
            "\nEnter a question (or 'quit' to exit): "
        ).strip()

        if question.lower() in {"quit", "exit"}:
            break

        if not question:
            continue

        try:
            hits = retrieve_courses(index, question, k=5)
            display_results(question, hits)
        except Exception as exc:
            print(f"Retrieval error: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main()
