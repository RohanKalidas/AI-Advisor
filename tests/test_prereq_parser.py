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