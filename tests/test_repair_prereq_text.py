"""Tests for repair_prereq_text in pod1_data_graph/apply_trees.py.

umd.io cuts some prerequisite sentences at the first period of "e.g." / "i.e.": prereqs then ends at
"(e." and the rest of the sentence ends up somewhere in additional_info.
"""
import pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pod1_data_graph.apply_trees import accept_new_numbers, new_numbers, repair_prereq_text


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


# ---- sentences umd.io moves to additional_info

def test_cut_off_sentences_are_joined_back_on():
    from pod1_data_graph.apply_trees import cut_off_sentences, prereq_tree
    raw = {"prereqs": "Minimum grade of C- in CHEM131 and CHEM132.",
           "additional_info": "And minimum grade of C- in BSCI170 and BSCI171; or minimum grade of C- in BSCI105.     (Sponsoring Dept.: BIOL). And so on."}
    assert [j for j, _ in cut_off_sentences(raw)] == ["and"]
    tree = prereq_tree(raw)
    assert tree.kind == "all_of" and [ch.course_id for ch in tree.children[:2]] == ["CHEM131", "CHEM132"]
    assert tree.children[2].kind == "any_of"


def test_a_second_way_in_is_an_alternative():
    from pod1_data_graph.apply_trees import prereq_tree
    tree = prereq_tree({"prereqs": "1 course with a minimum grade of C- from (MATH113, MATH115).",
                        "additional_info": "Or must have math eligibility of MATH120 or higher; and math eligibility is based on the Math Placement Test."})
    assert tree.kind == "any_of" and len(tree.children) == 3


def test_other_notes_are_not_prerequisites():
    from pod1_data_graph.apply_trees import cut_off_sentences
    for prereqs, extra in (("CMSC351.", "Or must be in the (Computer Science (Doctoral), Computer Science (Master's)) program."),
                           ("CHEM241.", "And a grade of C- or better in the prerequisites is required for some majors."),
                           ("CHEM241.", "Students must pay a $100 fee. And bring a lab coat."),
                           (None, "Or permission of instructor.")):
        assert cut_off_sentences({"prereqs": prereqs, "additional_info": extra}) == [], extra


def test_the_course_data_has_the_joined_prerequisites():
    from pod1_data_graph.evaluator import PrereqEvaluatorImpl
    from pod3_retrieval.courses import load_catalog_courses
    from contract import StudentProfile, TakenCourse
    check = PrereqEvaluatorImpl(load_catalog_courses()).check
    done = StudentProfile(courses=[TakenCourse(course_id=c, grade="A", credits=3) for c in ("CHEM131", "CHEM132", "CHEM135")])
    assert check("BSCI330", done).status == "not_eligible"        # still needs BSCI170 and BSCI171, or BSCI105
    assert check("CHEM481", done).status == "not_eligible"        # still needs MATH141 and physics


def _record(cid, prereq=None, formerly=None, credit=None, name="A course"):
    return {"course_id": cid, "name": name, "raw": {"prereqs": prereq, "formerly": formerly, "credit_granted_for": credit}}


def test_old_course_numbers_lead_to_the_current_ones():
    courses = [_record("PLSC205", formerly="PLSC305."), _record("ENCE201"),
               _record("ENCE203", formerly="ENCE201.", credit="ENCE201 or ENCE203."),
               _record("HIST200", name="Other"), _record("HIST400", formerly="HIST200.")]
    assert new_numbers(courses) == {"PLSC305": ["PLSC205"]}
    # ENCE201 is still in the data from an earlier term. HIST200 is now used for a different course.
    assert new_numbers(courses, dropped_only=False) == {"PLSC305": ["PLSC205"], "ENCE201": ["ENCE203"]}


def test_a_prerequisite_accepts_the_current_number():
    course = lambda cid: {"kind": "course", "course_id": cid, "min_grade": "C-", "concurrent_ok": False, "children": []}
    tree = accept_new_numbers(course("PLSC305"), {"PLSC305": ["PLSC205"]})
    assert [(c["course_id"], c["min_grade"]) for c in tree["children"]] == [("PLSC205", "C-"), ("PLSC305", "C-")]
    assert accept_new_numbers(tree, {"PLSC305": ["PLSC205"]}) == tree          # safe to run twice
    # A course never becomes its own prerequisite, and two courses that go together may be taken together.
    assert accept_new_numbers(course("LARC141"), {"LARC141": ["LARC230"]}, "LARC230") == course("LARC141")
    assert accept_new_numbers(course("LARC141"), {"LARC141": ["LARC230"]}, "LARC265", lambda c: True)["children"][0]["concurrent_ok"]
