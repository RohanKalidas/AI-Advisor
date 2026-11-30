"""
Evaluate Pinecone retrieval similarity thresholds using search-only queries.

Run from the project root:
    py -u -m pod3_retrieval.tests.retrieval_threshold_eval

Workflow:
1. Choose "1" to collect baseline results from Pinecone.
2. Open retrieval_baseline.csv and label each result yes/no/uncertain.
3. Run again and choose "2" to evaluate thresholds.

Use "uncertain" when the available course information is insufficient
to decide relevance. Uncertain rows are excluded from precision/recall.

Evaluation covers only the top-k candidates returned per query.
"""

import csv
from pathlib import Path

from pod3_retrieval.retrieval import (
    create_index_connection,
    decode_metadata,
    retrieve_courses,
)


POD3_DIR = Path(__file__).resolve().parents[1]   # this script lives in pod3_retrieval/tests/
OUTPUT_PATH = POD3_DIR / "retrieval_baseline.csv"

TOP_K = 5

# Threshold selected for focused evaluation after reviewing the baseline results.
SELECTED_THRESHOLD = 0.30

THRESHOLDS = [
    0.30,
    0.35,
    0.40,
    0.45,
    0.50,
    0.55,
    0.60,
]


# All 30 queries are intended for the search route.
# The current Pinecone index contains CMSC courses.

TEST_QUERIES = [

    # Topic discovery

    {
        "query_id": 1,
        "query_type": "topic_discovery",
        "query": "What UMD courses cover machine learning?",
    },
    {
        "query_id": 2,
        "query_type": "topic_discovery",
        "query": "Which courses focus on artificial intelligence?",
    },
    {
        "query_id": 3,
        "query_type": "topic_discovery",
        "query": "What courses teach web development?",
    },
    {
        "query_id": 4,
        "query_type": "topic_discovery",
        "query": "Which courses focus on databases and data management?",
    },
    {
        "query_id": 5,
        "query_type": "topic_discovery",
        "query": "What courses cover computer networks?",
    },
    {
        "query_id": 6,
        "query_type": "topic_discovery",
        "query": "Which courses are related to operating systems?",
    },
    {
        "query_id": 7,
        "query_type": "topic_discovery",
        "query": "What courses involve algorithms and problem-solving?",
    },
    {
        "query_id": 8,
        "query_type": "topic_discovery",
        "query": "Which courses focus on computer graphics?",
    },
    {
        "query_id": 9,
        "query_type": "topic_discovery",
        "query": "What courses cover parallel computing?",
    },
    {
        "query_id": 10,
        "query_type": "topic_discovery",
        "query": "Which courses cover natural language processing?",
    },

    # Interest-based discovery

    {
        "query_id": 11,
        "query_type": "interest_discovery",
        "query": "I'm interested in cybersecurity. What courses should I explore?",
    },
    {
        "query_id": 12,
        "query_type": "interest_discovery",
        "query": "I'm interested in software engineering. What should I take a look at?",
    },
    {
        "query_id": 13,
        "query_type": "interest_discovery",
        "query": "What courses would help me explore data science?",
    },
    {
        "query_id": 14,
        "query_type": "interest_discovery",
        "query": "I'm interested in mobile app development. Are there relevant courses?",
    },
    {
        "query_id": 15,
        "query_type": "interest_discovery",
        "query": "Which courses are related to cloud computing and distributed systems?",
    },
    {
        "query_id": 16,
        "query_type": "interest_discovery",
        "query": "What courses explore human-computer interaction?",
    },
    {
        "query_id": 17,
        "query_type": "interest_discovery",
        "query": "Can you recommend courses related to information retrieval and search engines?",
    },
    {
        "query_id": 18,
        "query_type": "interest_discovery",
        "query": "I enjoy low-level programming. What other areas of computer science should I explore?",
    },
    {
        "query_id": 19,
        "query_type": "interest_discovery",
        "query": "Which courses involve programming in C or systems programming?",
    },
    {
        "query_id": 20,
        "query_type": "interest_discovery",
        "query": "What courses would be useful for someone interested in computer architecture and hardware?",
    },

    # Compare and contrast

    {
        "query_id": 21,
        "query_type": "comparison",
        "query": "Compare courses that focus on machine learning and artificial intelligence.",
    },
    {
        "query_id": 22,
        "query_type": "comparison",
        "query": "What is the difference between courses about cybersecurity and computer networks?",
    },
    {
        "query_id": 23,
        "query_type": "comparison",
        "query": "Compare courses focused on web development with courses focused on mobile app development.",
    },
    {
        "query_id": 24,
        "query_type": "comparison",
        "query": "Which courses focus more on hardware and computer architecture versus software systems?",
    },
    {
        "query_id": 25,
        "query_type": "comparison",
        "query": "Compare courses involving databases with courses involving information retrieval.",
    },
    {
        "query_id": 26,
        "query_type": "comparison",
        "query": "What courses cover theoretical computer science compared with practical software development?",
    },
    {
        "query_id": 27,
        "query_type": "comparison",
        "query": "How do courses about operating systems differ from courses about distributed systems?",
    },
    {
        "query_id": 28,
        "query_type": "comparison",
        "query": "Compare courses in data science with courses in artificial intelligence.",
    },
    {
        "query_id": 29,
        "query_type": "comparison",
        "query": "Which courses focus on programming languages versus algorithms?",
    },
    {
        "query_id": 30,
        "query_type": "comparison",
        "query": "What courses explore human-computer interaction compared with computer graphics?",
    },
]


CSV_FIELDS = [
    "query_id",
    "query_type",
    "query",
    "rank",
    "course_id",
    "name",
    "description",
    "score",
    "relevant",
]


def collect_baseline():
    """Run every query once and save its top-k results."""

    if OUTPUT_PATH.exists():
        answer = input(
            "\nBaseline CSV already exists. Overwrite it? (y/n): "
        ).strip().lower()

        if answer != "y":
            print("Collection cancelled.")
            return

    index = create_index_connection()
    rows = []

    print(
        f"\nRunning {len(TEST_QUERIES)} queries "
        f"with top_k={TOP_K}..."
    )

    for query_info in TEST_QUERIES:

        query = query_info["query"]

        try:
            hits = retrieve_courses(
                index,
                query,
                k=TOP_K,
            )

        except Exception as exc:
            print(
                f"\nError for query {query_info['query_id']}: "
                f"{type(exc).__name__}: {exc}"
            )
            continue

        print(
            f"\n[{query_info['query_id']}/"
            f"{len(TEST_QUERIES)}] {query}"
        )

        print(f"Returned {len(hits)} results.")

        for rank, hit in enumerate(hits, start=1):

            fields = decode_metadata(hit.fields)

            row = {
                "query_id": query_info["query_id"],
                "query_type": query_info["query_type"],
                "query": query,
                "rank": rank,
                "course_id": fields.get(
                    "course_id",
                    hit.id,
                ),
                "name": fields.get("name", ""),
                "description": fields.get(
                    "description",
                    "",
                ),
                "score": float(hit.score),
                "relevant": "",
            }

            rows.append(row)

            print(
                f"  {rank}. {row['course_id']} - "
                f"{row['name']} "
                f"(score: {row['score']:.4f})"
            )

    with OUTPUT_PATH.open(
        "w",
        newline="",
        encoding="utf-8",
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=CSV_FIELDS,
        )

        writer.writeheader()
        writer.writerows(rows)

    print(f"\nSaved {len(rows)} results to:")
    print(OUTPUT_PATH)

    print(
        "\nNext step: open the CSV and fill the "
        "'relevant' column with yes, no, or uncertain. "
        "Use uncertain when the course information is insufficient."
    )


def evaluate_thresholds(selected_only=False):
    """Evaluate all thresholds or only the selected threshold."""

    if not OUTPUT_PATH.exists():
        print(
            "\nBaseline CSV not found. "
            "Choose option 1 first."
        )
        return

    with OUTPUT_PATH.open(
        "r",
        newline="",
        encoding="utf-8",
    ) as file:
        rows = list(csv.DictReader(file))

    if not rows:
        print("The CSV contains no results.")
        return

    valid_labels = {"yes", "no", "uncertain"}
    invalid_rows = [
        row for row in rows
        if row.get("relevant", "").strip().lower() not in valid_labels
    ]

    if invalid_rows:
        print(
            f"\n{len(invalid_rows)} results have missing or invalid labels."
        )
        print("Every row must be labelled yes, no, or uncertain.")
        return

    uncertain_count = sum(
        row["relevant"].strip().lower() == "uncertain"
        for row in rows
    )

    labelled_rows = []
    for row in rows:
        label = row["relevant"].strip().lower()

        if label == "uncertain":
            continue

        row["score"] = float(row["score"])
        row["relevant"] = label == "yes"
        labelled_rows.append(row)

    if not labelled_rows:
        print("There are no yes/no-labelled rows to evaluate.")
        return

    # Include all query IDs so queries with only uncertain candidates
    # are still counted as having no evaluable result at a threshold.
    query_ids = {row["query_id"] for row in rows}

    print("\nTHRESHOLD EVALUATION")
    print("=" * 112)

    print(
        f"Excluded {uncertain_count} uncertain row(s) from "
        "precision and recall."
    )

    print(
        "Precision and recall are calculated only over the retrieved "
        "top-k candidates with yes/no labels."
    )

    print("-" * 112)

    print(
        f"{'Threshold':<12}"
        f"{'Kept':>8}"
        f"{'Relevant kept':>16}"
        f"{'Irrelevant kept':>18}"
        f"{'Relevant rejected':>20}"
        f"{'Precision':>12}"                # out of all kept, how many relevant
        f"{'Recall':>10}"                   # out of a relevant, how many kept
        f"{'Zero-result queries':>21}"      # The threshold filters all chunks out
    )

    print("-" * 112)

    thresholds_to_evaluate = (
        [SELECTED_THRESHOLD] if selected_only else THRESHOLDS
    )

    for threshold in thresholds_to_evaluate:

        kept = [
            row for row in labelled_rows
            if row["score"] >= threshold
        ]

        rejected = [
            row for row in labelled_rows
            if row["score"] < threshold
        ]

        relevant_kept = sum(
            row["relevant"] for row in kept
        )

        irrelevant_kept = len(kept) - relevant_kept

        relevant_rejected = sum(
            row["relevant"] for row in rejected
        )

        precision = (
            relevant_kept / len(kept)
            if kept
            else 0.0
        )

        total_relevant = (
            relevant_kept + relevant_rejected
        )

        recall = (
            relevant_kept / total_relevant
            if total_relevant
            else 0.0
        )

        kept_query_ids = {
            row["query_id"] for row in kept
        }

        zero_result_queries = len(
            query_ids - kept_query_ids
        )

        print(
            f"{threshold:<12.2f}"
            f"{len(kept):>8}"
            f"{relevant_kept:>16}"
            f"{irrelevant_kept:>18}"
            f"{relevant_rejected:>20}"
            f"{precision:>11.1%}"
            f"{recall:>9.1%}"
            f"{zero_result_queries:>21}"
        )

    print("-" * 112)

    # Detailed error analysis for the selected threshold.
    # This uses only rows labelled yes/no; uncertain rows remain excluded.
    false_positives = [
        row for row in labelled_rows
        if row["score"] >= SELECTED_THRESHOLD and not row["relevant"]
    ]

    false_negatives = [
        row for row in labelled_rows
        if row["score"] < SELECTED_THRESHOLD and row["relevant"]
    ]

    print(
        f"\\nDETAILED ERROR ANALYSIS "
        f"(threshold = {SELECTED_THRESHOLD:.2f})"
    )
    print("=" * 112)

    print(f"\\nFalse positives: {len(false_positives)}")
    print("Irrelevant courses that passed the threshold:")

    for row in false_positives:
        print(
            f"\\nQuery {row['query_id']}: {row['query']}"
            f"\\n  Course: {row['course_id']} - {row['name']}"
            f"\\n  Score: {row['score']:.4f}"
        )

    print("\\n" + "-" * 80)

    print(f"\\nFalse negatives: {len(false_negatives)}")
    print("Relevant courses rejected by the threshold:")

    for row in false_negatives:
        print(
            f"\\nQuery {row['query_id']}: {row['query']}"
            f"\\n  Course: {row['course_id']} - {row['name']}"
            f"\\n  Score: {row['score']:.4f}"
        )

    print("\\n" + "=" * 112)

    print(
        "\\nA higher threshold may remove weak matches, "
        "but it can also reject relevant courses."
    )

    print(
        "Review the precision/recall trade-off before "
        "choosing a threshold."
    )


def main():

    print("\nPinecone Retrieval Threshold Test")
    print("1. Collect baseline results from Pinecone")
    print("2. Evaluate all thresholds using labelled CSV")
    print(f"3. Evaluate only threshold {SELECTED_THRESHOLD:.2f} + inspect errors")

    choice = input("\nChoose 1, 2, or 3: ").strip()

    if choice == "1":
        collect_baseline()

    elif choice == "2":
        evaluate_thresholds()

    elif choice == "3":
        evaluate_thresholds(selected_only=True)

    else:
        print("Invalid choice. Please choose 1, 2, or 3.")


if __name__ == "__main__":
    main()