import json

from pod3_retrieval.ids import RequirementMatcher


def test_from_dir_loads_nested_requirement_files(tmp_path):
    nested_dir = tmp_path / "semester" / "requirements"
    nested_dir.mkdir(parents=True)

    requirement = {
        "requirement_id": "test-requirement",
        "name": "Advanced Computing Requirement",
    }

    (nested_dir / "requirements.json").write_text(
        json.dumps([requirement]),
        encoding="utf-8",
    )

    matcher = RequirementMatcher.from_dir(tmp_path)

    assert matcher.match("I need the Advanced Computing Requirement") == [
        "test-requirement"
    ]
