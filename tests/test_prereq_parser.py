import pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pod1_data_graph.prereq_parser import parse_prereq


def shape(n):
    if n.kind == "course":
        return (n.course_id, n.min_grade)
    if n.kind == "other":
        return ("other", n.text)
    return (n.kind, [shape(k) for k in n.children])


def test_empty_means_no_prerequisites():
    assert shape(parse_prereq("")) == ("all_of", [])
    assert shape(parse_prereq(None)) == ("all_of", [])

def test_bare_course():
    assert shape(parse_prereq("MATH115.")) == ("MATH115", None)

def test_grade_applies_to_every_course_in_list():
    t = parse_prereq("Minimum grade of C- in CMSC250 and CMSC216.")
    assert shape(t) == ("all_of", [("CMSC250", "C-"), ("CMSC216", "C-")])

def test_comma_list_with_final_and():
    t = parse_prereq("Minimum grade of C- in CMSC320, CMSC330, and CMSC351.")
    assert shape(t) == ("all_of", [("CMSC320", "C-"), ("CMSC330", "C-"), ("CMSC351", "C-")])

def test_comma_list_with_final_or():
    t = parse_prereq("CMSC451, CMSC452, or CMSC456.")
    assert shape(t) == ("any_of", [("CMSC451", None), ("CMSC452", None), ("CMSC456", None)])

def test_permission_stays_as_other():
    t = parse_prereq("Minimum grade of C- in CMSC216 and CMSC250; and permission of CMNS-Computer Science department.")
    assert shape(t) == ("all_of", [("all_of", [("CMSC216", "C-"), ("CMSC250", "C-")]),
                                   ("other", "permission of CMNS-Computer Science department")])

def test_semicolon_or_binds_tighter_than_semicolon_and():
    t = parse_prereq("Minimum grade of C- in CMSC131; or must have earned a score of 5 on the A Java AP exam; "
                     "and minimum grade of C- in MATH140.")
    kind, kids = shape(t)
    assert kind == "all_of" and kids[1] == ("MATH140", "C-")
    assert kids[0][0] == "any_of" and kids[0][1][0] == ("CMSC131", "C-") and len(kids[0][1]) == 2

def test_one_course_from_list_is_any_of():
    t = parse_prereq("1 course with a minimum grade of C- from (CMSC106, CMSC131); and minimum grade of C- in MATH410.")
    assert shape(t) == ("all_of", [("any_of", [("CMSC106", "C-"), ("CMSC131", "C-")]), ("MATH410", "C-")])

def test_and_binds_tighter_than_or_inside_a_clause():
    t = parse_prereq("Minimum grade of C- in CMSC216 and CMSC250 or permission of instructor.")
    assert shape(t) == ("any_of", [("all_of", [("CMSC216", "C-"), ("CMSC250", "C-")]),
                                   ("other", "permission of instructor")])

def test_typos_are_cleaned():
    assert shape(parse_prereq("Minimum grade of C-in CMSC421 or CMSC422.")) == \
        ("any_of", [("CMSC421", "C-"), ("CMSC422", "C-")])
    assert shape(parse_prereq("Minimum grade of C- or higher in CMSC421 or CMSC422.")) == \
        ("any_of", [("CMSC421", "C-"), ("CMSC422", "C-")])

def test_concurrent_enrollment_is_other_not_a_course():
    assert parse_prereq("Must have completed or be concurrently enrolled in MATH115 or higher.").kind == "other"

def test_text_with_no_course_is_other():
    assert parse_prereq("Must have knowledge of Matlab or Python.").kind == "other"

def test_every_real_sentence_parses_without_crashing():
    path = ROOT / "pod1_data_graph" / "data" / "prereq_sentences.txt"
    n = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if " | " not in line:
            continue
        cid, text = line.split(" | ", 1)
        assert parse_prereq(text) is not None, cid
        n += 1
    assert n > 40

def test_grade_written_after_the_course_list():
    t = parse_prereq("MATH107, MATH113, or MATH115 with a C- or better.")
    assert shape(t) == ("any_of", [("MATH107", "C-"), ("MATH113", "C-"), ("MATH115", "C-")])

def test_must_have_completed_is_a_course():
    t = parse_prereq("Minimum grade of C- in MATH141; or must have completed MATH220.")
    assert shape(t) == ("any_of", [("MATH141", "C-"), ("MATH220", None)])

def test_one_of_parenthesized_list_is_any_of():
    t = parse_prereq("Minimum grade of C- in MATH241 and one of (MATH240 or MATH461).")
    assert shape(t) == ("all_of", [("MATH241", "C-"),
                                   ("any_of", [("MATH240", "C-"), ("MATH461", "C-")])])

def test_minimum_grade_from_a_single_course():
    t = parse_prereq("Minimum grade of C- in STAT400; and a minimum grade of C- from (MATH410).")
    assert shape(t) == ("all_of", [("STAT400", "C-"), ("MATH410", "C-")])

def test_stray_semicolon_period_does_not_break_the_parse():
    t = parse_prereq("1 course with a minimum grade of C- from (MATH120, MATH136, or MATH140);.")
    assert shape(t) == ("any_of", [("MATH120", "C-"), ("MATH136", "C-"), ("MATH140", "C-")])

def test_math_eligibility_clause_is_one_other():
    t = parse_prereq("Must have math eligibility of MATH107 or higher and math eligibility is based on Math Placement Exam.")
    assert t.kind == "other" and "MATH107" in t.text

def test_one_of_with_plain_commas_is_any_of():
    t = parse_prereq("Minimum grade of C- in MATH241 and one of (MATH240, MATH461).")
    assert shape(t) == ("all_of", [("MATH241", "C-"),
                                   ("any_of", [("MATH240", "C-"), ("MATH461", "C-")])])
    t = parse_prereq("MATH246 and one of (MATH240, MATH341, or MATH461).")
    assert shape(t) == ("all_of", [("MATH246", None),
                                   ("any_of", [("MATH240", None), ("MATH341", None), ("MATH461", None)])])

def test_n_courses_from_list_becomes_every_choice():
    t = parse_prereq("2 courses from (CMSC330, CMSC351, or ENEE324).")
    assert shape(t) == ("any_of", [
        ("all_of", [("CMSC330", None), ("CMSC351", None)]),
        ("all_of", [("CMSC330", None), ("ENEE324", None)]),
        ("all_of", [("CMSC351", None), ("ENEE324", None)])])

def test_n_courses_from_list_keeps_the_grade():
    t = parse_prereq("2 courses with a minimum grade of C- from (MATH240, MATH241).")
    assert shape(t) == ("all_of", [("MATH240", "C-"), ("MATH241", "C-")])

def test_n_courses_from_list_with_other_wording_stays_other():
    t = parse_prereq("2 courses from (CMSC330, CMSC351, or any 400-level MATH course).")
    assert t.kind == "other"

def test_n_courses_from_too_many_choices_stays_other():
    ids = ", ".join(f"CMSC4{i:02d}" for i in range(10))   # 10 choose 3 = 120 > MAX_COMBINATIONS
    assert parse_prereq(f"3 courses from ({ids}).").kind == "other"

def test_cmsc456_prerequisite_is_parsed():
    text = ("(CMSC106, CMSC131, or ENEE150; or equivalent programming experience); and (2 courses from "
            "(CMSC330, CMSC351, ENEE324, or ENEE382); or any one of these courses and a 400-level MATH course, "
            "or two 400-level MATH courses); and Permission of CMNS-Mathematics department.")
    t = parse_prereq(text)
    middle = t.children[1]
    assert middle.kind == "any_of"
    assert shape(middle.children[0])[0] == "any_of"            # the 6 pairs from the 4 courses
    assert len(middle.children[0].children) == 6


def test_grade_repeated_for_each_course():
    assert shape(parse_prereq("Minimum grade of C- in BIOE120 and C- in MATH141.")) == \
        ("all_of", [("BIOE120", "C-"), ("MATH141", "C-")])
    assert shape(parse_prereq("C- or better in CMSC250 and CMSC330.")) == ("all_of", [("CMSC250", "C-"), ("CMSC330", "C-")])


def test_list_without_parentheses_means_any_one_of_them():
    want = ("any_of", [("CHEM231", "C-"), ("CHEM237", "C-")])
    assert shape(parse_prereq("1 course with a minimum grade of C- from CHEM231, CHEM237.")) == want
    assert shape(parse_prereq("Minimum grade of C- from CHEM231 or CHEM237.")) == want
    assert shape(parse_prereq("Minimum grade of C- from CHEM231.")) == ("CHEM231", "C-")
    # Unclear wording is kept whole, never half-read.
    assert parse_prereq("1 course with a minimum grade of C- from CHEM231 and CHEM237.").kind == "other"
