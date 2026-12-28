import json
import pytest
from pod3_retrieval.ids import (RequirementMatcher, extract_course_ids, extract_ids, guessed_numbers,
                                normalize_course_ids)

NAMES = {
    "cs-lower-core": "CS lower level core",
    "cs-math": "CS required calculus",
    "cs-stat": "CS upper level statistics",
}
M = RequirementMatcher(NAMES)


def test_course_ids_normalized_deduped_and_ordered():
    q = "Can I take cmsc 351 or CMSC351, then STAT400 and math141?"
    assert extract_course_ids(q) == ["CMSC351", "STAT400", "MATH141"]


def test_course_id_suffix():
    assert extract_course_ids("Is CMSC389T offered?") == ["CMSC389T"]


@pytest.mark.parametrize("q", ["CMSC3510", "XCMSC351", "TAKE250", "ENGL10"])
def test_course_ids_ignore_partials_and_made_up_depts(q):
    assert extract_course_ids(q) == []


def test_requirement_by_official_name_with_hyphens():
    assert M.match("What's in the CS lower-level core?") == ["cs-lower-core"]


def test_requirement_by_alias_and_plural():
    assert M.match("Which classes satisfy the stats requirements?") == ["cs-stat"]


def test_multiple_requirements_in_order_of_appearance():
    q = "Does the calculus requirement overlap with upper level statistics?"
    assert M.match(q) == ["cs-math", "cs-stat"]


def test_requirement_id_typed_directly():
    assert M.match("explain cs-math") == ["cs-math"]


def test_aliases_for_unknown_ids_are_ignored():
    m = RequirementMatcher({}, aliases={"ghost-req": ("ghost requirement",)})
    assert m.match("what is the ghost requirement") == []


def test_from_dir_loads_every_json_file(tmp_path):
    (tmp_path / "a.json").write_text(json.dumps([
        {"requirement_id": "cs-math", "name": "CS required calculus"}]))
    (tmp_path / "b.json").write_text(json.dumps([
        {"requirement_id": "math-core", "name": "Math major core"}]))
    m = RequirementMatcher.from_dir(tmp_path)
    assert m.match("math major core and required calculus") == ["math-core", "cs-math"]


def test_from_dir_loads_nested_requirement_files(tmp_path):
    nested = tmp_path / "semester" / "requirements"
    nested.mkdir(parents=True)
    (nested / "requirements.json").write_text(json.dumps([
        {"requirement_id": "test-requirement", "name": "Advanced Computing Requirement"}]))
    m = RequirementMatcher.from_dir(tmp_path)
    assert m.match("I need the Advanced Computing Requirement") == ["test-requirement"]


@pytest.mark.parametrize("question, expected", [
    ("what is cmsc251?", "what is CMSC251?"),
    ("Can I take cmsc 251?", "Can I take CMSC251?"),
    ("Tell me about cMsC216", "Tell me about CMSC216"),
    ("Tell me about math 141h", "Tell me about MATH141H"),
    ("cmsc 250 or MATH241 or stat 400", "CMSC250 or MATH241 or STAT400"),
    ("What classes cover machine learning?", "What classes cover machine learning?"),
    ("abcCMSC251xyz", "abcCMSC251xyz"),   # no match inside a larger word
])
def test_normalize_course_ids(question, expected):
    assert normalize_course_ids(question) == expected


def test_extract_ids_returns_both():
    q = "Does CMSC351 count toward the lower level core?"
    assert extract_ids(q, M) == (["CMSC351"], ["cs-lower-core"])

# ---- aliases, programs/tracks and profile programs --------------------------

from pod3_retrieval.ids import is_requirement_question

TRACK_NAMES = {
    **NAMES,
    "ml-required": "CS Machine Learning required courses",
    "ml-electives": "CS Machine Learning upper level electives",
    "cyber-required": "CS Cybersecurity required courses",
    "ged-writing": "General Education: Academic Writing (FSAW)",
    "ged-diversity": "General Education: Diversity (DVUP/DVCC)",
    "ged-humanities": "General Education: Humanities (DSHU)",
    "hh-core": "Honors Humanities citation: core course sequence",
    "uh-required": "University Honors citation: Gateway and Vantage Point seminars",
}
TRACK_PROGRAMS = {
    "cs-lower-core": "CS-major", "cs-math": "CS-major", "cs-stat": "CS-major",
    "ml-required": "CS-machine-learning", "ml-electives": "CS-machine-learning",
    "cyber-required": "CS-cybersecurity",
    "ged-writing": "gen_ed", "ged-diversity": "gen_ed", "ged-humanities": "gen_ed",
    "hh-core": "Honors-Humanities", "uh-required": "Honors-UH",
}
T = RequirementMatcher(TRACK_NAMES, programs=TRACK_PROGRAMS)
ML_STUDENT = ["CS-major", "CS-machine-learning"]


@pytest.mark.parametrize("q", ["What does the ML track require?",
                               "machine learning track requirements",
                               "Tell me about the machine-learning specialization"])
def test_track_alias_expands_to_all_track_requirements(q):
    assert T.match(q) == ["ml-required", "ml-electives"]


def test_specific_requirement_beats_its_own_program_phrase():
    assert T.match("does this gen ed count for FSAW") == ["ged-writing"]


def test_program_and_other_programs_requirement_both_kept():
    assert T.match("Does the cyber track need the stat requirement?") == ["cyber-required", "cs-stat"]


def test_gen_ed_codes_from_name():
    assert T.match("does this count for DVCC or FSAW?") == ["ged-diversity", "ged-writing"]


def test_shorter_phrase_inside_longer_match_dropped():
    m = RequirementMatcher(
        {"ged-hum": "Gen Ed Humanities", "hh-core": "Honors Humanities core"},
        aliases={"ged-hum": ("humanities",)},
        programs={"hh-core": "Honors-Humanities"},
        program_aliases={"Honors-Humanities": ("honors humanities",)})
    assert m.match("what are the honors humanities requirements?") == ["hh-core"]
    assert m.match("which classes count for humanities?") == ["ged-hum"]


def test_no_programs_means_program_phrases_match_nothing():
    assert M.match("what does the ml track require?") == []


def test_profile_programs_used_for_generic_requirement_question():
    _, rids = extract_ids("What requirements do I still need?", T, ML_STUDENT)
    assert rids == ["cs-lower-core", "cs-math", "cs-stat", "ml-required", "ml-electives"]


def test_my_track_means_track_only():
    assert extract_ids("Does CMSC421 count toward my track?", T, ML_STUDENT) == (
        ["CMSC421"], ["ml-required", "ml-electives"])


def test_named_requirement_wins_over_profile():
    assert extract_ids("Do I still need the stat requirement?", T, ML_STUDENT)[1] == ["cs-stat"]


def test_course_prereq_question_ignores_profile():
    assert extract_ids("What's required for CMSC351?", T, ML_STUDENT) == (["CMSC351"], [])


def test_non_requirement_question_ignores_profile():
    assert extract_ids("What is CMSC351 about?", T, ML_STUDENT) == (["CMSC351"], [])


def test_profile_program_aliases_and_unknown_programs():
    assert T.program_requirements(["UH", "STAT-minor"]) == ["uh-required"]


@pytest.mark.parametrize("q,has_course,expected", [
    ("what do I still need to graduate", False, True),
    ("what's left for my degree", False, True),
    ("what is required for CMSC351", True, False),
    ("what is required to graduate", False, True),
    ("is CMSC351 hard", True, False),
])
def test_is_requirement_question(q, has_course, expected):
    assert is_requirement_question(q, has_course) is expected


def test_from_dir_reads_subfolders_and_programs(tmp_path):
    (tmp_path / "cs").mkdir()
    (tmp_path / "cs" / "ml.json").write_text(json.dumps([
        {"requirement_id": "ml-required", "name": "CS Machine Learning required courses",
         "category": "major", "program": "CS-machine-learning"}]))
    m = RequirementMatcher.from_dir(tmp_path)
    assert m.match("ml track") == ["ml-required"]


def test_real_pod2_data_loads():
    m = RequirementMatcher.from_dir()
    assert "cs-stat" in m.match("statistics requirement")
    assert m.program_requirements(["CS-machine-learning"])


def test_upper_level_cs_phrase_maps_to_track_lists_not_whole_major():
    m = RequirementMatcher.from_dir()
    _, rids = extract_ids("Does CMSC420 count toward the CS major upper-level requirement?", m)
    assert "cs-general-upper-five" in rids
    assert not any(r.startswith("cs-ulc") for r in rids)   # ULC excludes CMSC: misleading


def test_upper_level_phrase_narrowed_to_named_track():
    m = RequirementMatcher.from_dir()
    rids = m.match("Does CMSC420 count toward the general track upper level requirement?")
    assert rids == ["cs-general-upper-five", "cs-general-upper-electives-two"]


def test_cs_major_phrase_alone_still_expands_major():
    m = RequirementMatcher.from_dir()
    assert "cs-ulc-credits" in m.match("What are the CS major requirements?")


@pytest.mark.parametrize("question, rewritten, history, expected", [
    ("can i take 250", "Can I take CMSC250?", [], ["250"]),                     # the model guessed
    ("can i take 250", "Can I take 250?", [], ["250"]),                         # the model left it alone
    ("is my 250 or your 250 ok", "Is CMSC250 ok?", [], ["250"]),
    ("250 prereqs?", "What are the prerequisites for CMSC250?", [], ["250"]),
    ("can i take 250 or 351", "Can I take CMSC250 or CMSC351?", [], ["250", "351"]),
    ("after MATH141 can I take 250?", "Can I take CMSC250 after MATH141?", [], ["250"]),
    ("can i take cmsc 250", "Can I take CMSC250?", [], []),
    ("can i take cs 250", "Can I take CMSC250?", [], []),
    ("can i take CMSC330 or 351", "Can I take CMSC330 or CMSC351?", [], []),
    ("can i take BSCI330", "Can I take BSCI330?", [], []),
    ("ok so can i take 250", "Can I take CMSC250?", ["what is CMSC250?"], []),   # already named in chat
    ("ok so can i take 250", "Can I take CMSC250?", ["what is CMSC351?"], ["250"]),
    ("which 400-level courses can i take", "Which 400-level CMSC courses can I take?", [], []),
    ("do i need 120 credits", "Are 120 credits required?", [], []),
    ("should i graduate in 2028", "Can I graduate in 2028?", [], []),
])
def test_guessed_numbers(question, rewritten, history, expected):
    assert guessed_numbers(question, rewritten, history) == expected


def test_course_ids_from_every_department():
    assert extract_course_ids("bsci 330, then BMGT340 and engl101") == ["BSCI330", "BMGT340", "ENGL101"]


def test_math_program_phrases_find_math_requirements():
    m = RequirementMatcher.from_dir()
    assert "math-intro" in m.match("what does the math major require?")
    assert "math-applied-eight-upper" in m.match("what does the applied math track require?")
    ids = extract_ids("what do I need for my track?", m, ["MATH-major", "MATH-statistics"])[1]
    assert ids and all(i.startswith("math-statistics") for i in ids)
