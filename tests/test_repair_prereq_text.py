"""Tests for repair_prereq_text in pod1_data_graph/apply_trees.py.

umd.io cuts some prerequisite sentences at the first period of "e.g." / "i.e.": prereqs then ends at
"(e." and the rest of the sentence ends up somewhere in additional_info.
"""
import pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pod1_data_graph.apply_trees import repair_prereq_text


def test_fragment_in_the_middle_of_additional_info_is_joined():
    # CMSC657: the "g., ..." piece comes after another sentence, not at the start of additional_info.
    raw = {
        "prereqs": "Familiarity with complex numbers and basic concepts in linear algebra (e.",
        "additional_info": "Previous background in quantum mechanics or theory of computation is not required. "
                           "g., eigenvalues, eigenvectors, Hermitian and unitary matrices) is required.   "
                           "Must be in the Graduate Program in Computer Science.",
    }
    before = dict(raw)
    assert repair_prereq_text(raw) == (
        "Familiarity with complex numbers and basic concepts in linear algebra "
        "(e.g., eigenvalues, eigenvectors, Hermitian and unitary matrices) is required.")
    assert raw == before   # raw is never edited


def test_text_with_no_fragment_stays_unchanged():
    cases = [
        {"prereqs": "Minimum grade of C- in CMSC250 and CMSC216.", "additional_info": None},
        {"prereqs": "Calculus (e.g., limits).", "additional_info": "g., not a fragment) here."},  # not cut
        {"prereqs": "Familiarity with algebra (e.", "additional_info": "Nothing to join here."},   # cut, no piece
        {"prereqs": None, "additional_info": None},
    ]
    for raw in cases:
        assert repair_prereq_text(raw) == (raw["prereqs"] or ""), raw


def test_ie_version_is_joined_too():
    raw = {"prereqs": "Algebra and logic (i.",
           "additional_info": "Open to majors. e., groups and rings) is required. Other note."}
    assert repair_prereq_text(raw) == "Algebra and logic (i.e., groups and rings) is required."
