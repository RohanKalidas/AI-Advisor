"""Tests for merge_terms in pod1_data_graph/merge_terms.py (combine per-term course files)."""
import pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pod1_data_graph.merge_terms import merge_terms


def rec(cid, desc, term):
    return {"course_id": cid, "name": cid, "description": desc, "semesters_offered": [int(term)]}


def test_newest_terms_record_wins_and_terms_are_combined():
    merged = merge_terms({
        "202508": [rec("CMSC131", "old", "202508")],
        "202608": [rec("CMSC131", "new", "202608")],
        "202601": [rec("CMSC131", "mid", "202601")],
    })
    assert len(merged) == 1
    assert merged[0]["description"] == "new"
    assert merged[0]["semesters_offered"] == [202508, 202601, 202608]


def test_course_listed_only_in_an_old_term_is_kept():
    merged = merge_terms({
        "202608": [rec("CMSC351", "n", "202608")],
        "202501": [rec("CMSC412", "spring only", "202501")],
    })
    assert [c["course_id"] for c in merged] == ["CMSC351", "CMSC412"]   # sorted by course_id
    by_id = {c["course_id"]: c for c in merged}
    assert by_id["CMSC412"]["semesters_offered"] == [202501]   # not listed in other terms = unknown, not guessed
    assert by_id["CMSC351"]["semesters_offered"] == [202608]


def test_input_records_are_not_modified():
    a, b = rec("CMSC131", "x", "202608"), rec("CMSC131", "y", "202508")
    before = (dict(a), dict(b))
    merge_terms({"202608": [a], "202508": [b]})
    assert (a, b) == before
