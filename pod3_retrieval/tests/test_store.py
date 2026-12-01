import json
from datetime import date

import pytest

from contract import Course, Requirement
from pod3_retrieval.fetchers import fetch_lookup
from pod3_retrieval.store import CatalogStore, load_requirements

TODAY = date(2026, 11, 10)


def _req(rid, program="CS-major", courses=("CMSC131",)):
    return {
        "requirement_id": rid, "name": rid, "category": "major", "program": program,
        "rule": {"kind": "all_of", "children": [{"kind": "course", "course_id": c} for c in courses]},
        "source_url": "https://example.edu",
    }


def _write(path, recs):
    path.write_text(json.dumps(recs))
    return path


class NoCourses:
    def get_course(self, cid):
        return None


# ---- loader ----

def test_loads_every_file_in_dir(tmp_path):
    _write(tmp_path / "a.json", [_req("a1"), _req("a2")])
    _write(tmp_path / "b.json", [_req("b1")])
    _write(tmp_path / "notes.txt", "ignored")
    assert [r.requirement_id for r in load_requirements(tmp_path)] == ["a1", "a2", "b1"]


def test_loads_single_file(tmp_path):
    f = _write(tmp_path / "a.json", [_req("a1")])
    assert len(load_requirements(f)) == 1


def test_empty_dir_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_requirements(tmp_path)


def test_invalid_record_names_file_and_id(tmp_path):
    bad = _req("broken")
    del bad["source_url"]
    _write(tmp_path / "x.json", [bad])
    with pytest.raises(ValueError, match=r"x\.json.*broken"):
        load_requirements(tmp_path)


def test_non_list_file_raises(tmp_path):
    _write(tmp_path / "x.json", {"requirement_id": "a"})
    with pytest.raises(ValueError, match="list"):
        load_requirements(tmp_path)


# ---- CatalogStore ----

def test_duplicate_ids_across_files_raise(tmp_path):
    _write(tmp_path / "a.json", [_req("dup")])
    _write(tmp_path / "b.json", [_req("dup")])
    with pytest.raises(ValueError, match="Duplicate requirement_id: dup"):
        CatalogStore(NoCourses(), load_requirements(tmp_path))


def test_catalog_store_delegates_courses_and_indexes_requirements():
    course = Course(course_id="CMSC351", name="Algorithms", dept_id="CMSC",
                    credits_min=3, credits_max=3, fetched_on=TODAY)

    class Graph:
        def get_course(self, cid):
            return course if cid == "CMSC351" else None

    store = CatalogStore(Graph(), [Requirement.model_validate(_req("core"))])
    assert store.get_course("CMSC351") is course
    assert store.get_course("CMSC999") is None
    assert store.get_requirement("core").requirement_id == "core"
    assert store.get_requirement("nope") is None


# ---- real Pod 1 + Pod 2 data ----

@pytest.mark.integration
def test_default_store_on_real_data():
    store = CatalogStore.default()
    assert store.get_course("CMSC351").course_id == "CMSC351"
    assert store.get_requirement("cs-lower-core").program == "CS-major"
    assert len(store.requirements) >= 40
    ev = fetch_lookup(store, ["CMSC351", "CMSC999"], ["cs-lower-core", "made-up"], today=TODAY)
    # Real data also raises other warnings (unverified rules, unparsed prereqs); only
    # the two made-up IDs should be not_found.
    assert sum(w.code == "not_found" for w in ev.warnings) == 2
    assert ev.facts

@pytest.mark.integration
def test_default_store_loads_merged_math_courses():
    store = CatalogStore.default()

    math240 = store.get_course("MATH240")

    assert math240 is not None
    assert math240.course_id == "MATH240"
