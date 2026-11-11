import json
import pytest
from pod3_retrieval.ids import RequirementMatcher, extract_course_ids, extract_ids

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


@pytest.mark.parametrize("q", ["CMSC3510", "XCMSC351", "ENGL101"])
def test_course_ids_ignore_partials_and_other_depts(q):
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


def test_extract_ids_returns_both():
    q = "Does CMSC351 count toward the lower level core?"
    assert extract_ids(q, M) == (["CMSC351"], ["cs-lower-core"])