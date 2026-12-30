
import json
import os
from typing import Optional

from pinecone import Pinecone
from pydantic import ValidationError

from contract import Course, Retriever, RetrievalResult
from pod3_retrieval.config import INDEX_NAME, NAMESPACE, load_env


# Configuration
TOP_K = 5
# Results scoring lower are dropped. Chosen with tests/search_check.py: 0.30 was tuned on CMSC courses and hid good ones elsewhere.
SIMILARITY_THRESHOLD: Optional[float] = 0.25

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
    "semesters_offered",
    "raw",
    "prereq_tree",
    "coreq_ids",
    "cross_listed_ids",
    "fetched_on",
]

load_env()


def create_index_connection():
    """Connect to the existing Pinecone course index."""

    api_key = os.getenv("PINECONE_API_KEY")

    if not api_key:
        raise RuntimeError(
            "PINECONE_API_KEY is missing from pod3_retrieval/api.env"
        )

    pc = Pinecone(api_key=api_key)
    return pc.Index(INDEX_NAME)


def retrieve_courses(
    index,
    question: str,
    k: int = TOP_K,
    min_score: Optional[float] = SIMILARITY_THRESHOLD,
):
    """Retrieve top-k courses and optionally filter by similarity score."""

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

    hits = response.result.hits

    if min_score is None:
        return hits

    return [
        hit for hit in hits
        if hit.score >= min_score
    ]


def decode_metadata(fields):
    """Decode JSON strings stored in Pinecone metadata."""

    decoded = dict(fields)

    for field in ("gen_ed", "raw", "prereq_tree"):
        value = decoded.get(field)

        if value is None or not isinstance(value, str):
            continue

        try:
            decoded[field] = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"Invalid JSON in metadata field '{field}': {exc}"
            ) from exc

    return decoded


def hit_to_course(hit) -> Course:
    """Convert a Pinecone result into a validated Course object."""

    fields = decode_metadata(hit.fields)
    return Course.model_validate(fields)


class PineconeRetriever(Retriever):
    """Retrieve relevant courses from Pinecone using Pod 1's course store."""

    def __init__(
        self,
        index=None,
        store=None,
        min_score: Optional[float] = SIMILARITY_THRESHOLD,
    ):
        self.index = index if index is not None else create_index_connection()
        self.store = store
        self.min_score = min_score

    def retrieve_with_scores(self, question: str, k: int = TOP_K):
        """
        Retrieve courses and their similarity scores.

        Pinecone identifies semantically relevant courses.
        Pod 1's store supplies the authoritative Course records.
        Pinecone metadata is used as a fallback when a course
        is not present in the store.

        Returns:
            A tuple containing:
            - RetrievalResult
            - Dictionary mapping course IDs to similarity scores

        Invalid courses are skipped individually.
        Duplicate course IDs are removed.
        """

        if not question.strip():
            return RetrievalResult(), {}

        hits = retrieve_courses(
            self.index,
            question,
            k=k,
            min_score=self.min_score,
        )

        courses = []
        scores = {}
        seen = set()

        for hit in hits:
            fields = hit.fields
            course_id = str(
                fields.get("course_id") or ""
            ).strip().upper()

            if not course_id:
                print("Skipping hit: missing course_id.")
                continue

            if course_id in seen:
                continue

            try:
                # Prefer the authoritative course record from Pod 1.
                course = (
                    self.store.get_course(course_id)
                    if self.store is not None
                    else None
                )

                # Fall back to Pinecone metadata if the store
                # does not contain this course.
                if course is None:
                    course = hit_to_course(hit)

                courses.append(course)
                scores[course.course_id] = hit.score
                seen.add(course_id)

            except (ValidationError, ValueError, TypeError) as exc:
                print(
                    f"Skipping course {course_id}: "
                    f"{type(exc).__name__}: {exc}"
                )

        result = RetrievalResult(
            courses=courses,
            edges=[],
            requirements=[],
        )

        return result, scores

    def retrieve(self, question: str, k: int = TOP_K) -> RetrievalResult:
        """Return the RetrievalResult required by the shared contract."""

        result, _ = self.retrieve_with_scores(question, k)
        return result


def main():
    retriever = PineconeRetriever()

    print(f"Connected to Pinecone index: {INDEX_NAME}")
    print(f"Similarity threshold: {retriever.min_score}")
    print(f"Top K: {TOP_K}")

    while True:
        question = input(
            "\nEnter a question (or 'quit' to exit): "
        ).strip()

        if question.lower() in {"quit", "exit"}:
            break

        if not question:
            continue

        try:
            result, scores = retriever.retrieve_with_scores(
                question,
                k=TOP_K,
            )

            print("\nRetrievalResult:")
            print(result.model_dump_json(indent=2))

            print("\nSimilarity Scores:")
            if scores:
                for course_id, score in scores.items():
                    print(f"{course_id}: {score:.4f}")
            else:
                print("No valid courses retrieved.")

            print(f"\nTotal valid courses: {len(result.courses)}")
            print(f"Total edges: {len(result.edges)}")
            print(f"Total requirements: {len(result.requirements)}")

        except Exception as exc:
            print(
                f"Retrieval error: {type(exc).__name__}: {exc}"
            )


if __name__ == "__main__":
    main()
