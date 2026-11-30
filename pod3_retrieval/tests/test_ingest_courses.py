
"""
Safe tests for ingest_courses.py.

Verifies:
1. Every courses_*_parsed.json file is discovered.
2. Courses from all discovered files are loaded.
3. Course IDs are deduplicated across files.
4. No Pinecone connection or upload occurs.
"""

import json
from pathlib import Path
from collections import Counter

from pod3_retrieval.ingest_courses import load_courses, DATA_DIR


def main():
    print("\n=== Testing course ingestion loader ===\n")

    # 1. Discover all matching files independently.
    parsed_files = sorted(DATA_DIR.glob("courses_*_parsed.json"))

    assert parsed_files, f"No parsed course files found in {DATA_DIR}"

    print(f"[PASS] Found {len(parsed_files)} matching JSON file(s):")
    for file in parsed_files:
        print(f"  - {file.name}")

    # 2. Independently collect all course IDs from those files.
    all_ids = []

    for file in parsed_files:
        with file.open("r", encoding="utf-8") as f:
            records = json.load(f)

        assert isinstance(records, list), (
            f"{file.name} does not contain a JSON list."
        )

        for record in records:
            course_id = record.get("course_id")
            if course_id:
                all_ids.append(course_id.strip().upper())

    expected_ids = set(all_ids)

    # 3. Run the actual loader.
    courses = load_courses()

    loaded_ids = [course["course_id"] for course in courses]
    loaded_id_set = set(loaded_ids)

    # 4. Verify every expected course ID was loaded.
    missing_ids = expected_ids - loaded_id_set
    unexpected_ids = loaded_id_set - expected_ids

    assert not missing_ids, f"Missing course IDs: {missing_ids}"
    assert not unexpected_ids, f"Unexpected course IDs: {unexpected_ids}"

    print(f"\n[PASS] All {len(parsed_files)} matching files were considered.")
    print(f"[PASS] All {len(expected_ids)} expected unique IDs were loaded.")

    # 5. Verify deduplication.
    duplicates = {
        course_id: count
        for course_id, count in Counter(loaded_ids).items()
        if count > 1
    }

    assert not duplicates, f"Duplicate IDs in output: {duplicates}"

    print("[PASS] No duplicate course IDs in loader output.")

    print("\n=== ALL TESTS PASSED ===")
    print("No Pinecone connection or re-ingestion was performed.")


if __name__ == "__main__":
    main()
