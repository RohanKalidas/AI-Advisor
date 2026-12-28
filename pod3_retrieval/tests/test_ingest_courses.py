"""
Tests for the shared course loader (pod3_retrieval/courses.py), which ingest_courses.py,
CatalogStore.default() and PodThreeAdvisor.default() all use.

Verifies:
1. Every courses_*_parsed.json file is discovered and loaded.
2. Invalid/nameless records are skipped; course IDs are deduplicated across files.
3. A course in any parsed file (e.g. MATH240) is visible to the store, not just Pinecone.
No Pinecone connection or upload occurs.
"""

import copy
import json
from collections import Counter

import pytest

from pod3_retrieval.courses import COURSES_DATA_DIR, load_catalog_courses, parsed_course_files
from pod3_retrieval.store import CatalogStore


@pytest.fixture
def two_dept_dir(tmp_path):
    """A data dir with CMSC and MATH files, using a real record as the template so
    the shape always matches contract.Course."""
    real = json.loads(parsed_course_files()[0].read_text(encoding="utf-8"))
    template = real[0]

    def rec(cid, name="Some Course"):
        r = copy.deepcopy(template)
        r.update(course_id=cid, name=name, dept_id=cid.strip()[:4].upper(), prereq_tree=None)
        return r

    (tmp_path / "courses_CMSC_parsed.json").write_text(json.dumps(
        [rec("CMSC131"), rec("CMSC132", "  Padded  "), rec("CMSC351", "Old name")]))
    (tmp_path / "courses_MATH_parsed.json").write_text(json.dumps(
        [rec("MATH240", "Introduction to Linear Algebra"), rec("CMSC351", "New name"),
         rec("MATH241", "   "), {"course_id": "BAD"}]))
    (tmp_path / "courses_MATH.json").write_text("[]")   # unparsed file: must be ignored
    return tmp_path


def test_loads_every_parsed_file_normalizes_and_dedupes(two_dept_dir):
    courses = load_catalog_courses(two_dept_dir)
    ids = [c.course_id for c in courses]
    assert sorted(ids) == ["CMSC131", "CMSC132", "CMSC351", "MATH240"]
    by_id = {c.course_id: c for c in courses}
    assert by_id["CMSC351"].name == "New name"   # later file in sorted order wins
    assert by_id["CMSC132"].name == "Padded"


def test_store_sees_every_course_the_loader_returns(two_dept_dir):
    """The bug this guards: Pinecone had MATH240 but the store only read CMSC."""
    from pod3_retrieval.ids import REQ_DATA_DIR
    store = CatalogStore.default(courses_source=two_dept_dir, requirements_dir=REQ_DATA_DIR)
    for c in load_catalog_courses(two_dept_dir):
        assert store.get_course(c.course_id) is not None
    assert store.get_course("MATH240").name == "Introduction to Linear Algebra"


def test_empty_dir_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_catalog_courses(tmp_path)


@pytest.mark.integration
def test_real_data_loads_every_course_id():
    parsed_files = parsed_course_files()
    assert parsed_files, f"No parsed course files found in {COURSES_DATA_DIR}"

    expected = set()
    for f in parsed_files:
        records = json.loads(f.read_text(encoding="utf-8"))
        assert isinstance(records, list), f"{f.name} does not contain a JSON list."
        expected |= {r["course_id"].strip().upper() for r in records if r.get("course_id")}

    loaded = [c.course_id for c in load_catalog_courses()]
    assert set(loaded) == expected
    assert not [cid for cid, n in Counter(loaded).items() if n > 1]

@pytest.mark.integration
def test_real_merged_catalog_contains_all_departments():
    courses = load_catalog_courses()
    ids = {course.course_id for course in courses}

    assert any(cid.startswith("CMSC") for cid in ids)
    assert any(cid.startswith("MATH") for cid in ids)
    assert any(cid.startswith("STAT") for cid in ids)
    assert "MATH240" in ids


def test_upload_waits_and_retries_on_a_rate_limit_only(monkeypatch):
    monkeypatch.setenv("PINECONE_API_KEY", "fake-key-for-tests")   # the module needs one to import
    from pod3_retrieval.ingest_courses import upload_batch

    class ApiError(Exception):
        def __init__(self, status):
            self.status = status

    class Index:
        def __init__(self, errors):
            self.errors, self.uploads = errors, 0

        def upsert_records(self, namespace, records):
            if self.errors:
                raise self.errors.pop(0)
            self.uploads += 1

    waits = []
    index = Index([ApiError(429), ApiError(429)])
    upload_batch(index, [{}], sleep=waits.append)
    assert index.uploads == 1 and waits == [10, 20]
    try:
        upload_batch(Index([ApiError(401)]), [{}], sleep=waits.append)
    except ApiError:
        return
    raise AssertionError("a bad key must not be retried")
