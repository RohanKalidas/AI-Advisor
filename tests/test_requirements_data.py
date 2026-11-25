import json, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import contract
from pydantic import ValidationError

DATA_DIR = ROOT / "pod2_requirements" / "data"
CS_DIR = DATA_DIR / "computer_science_major"


# Returns a list of the (filename, record) of every record in the requirement pod data folder
def load_records():
    files = sorted(DATA_DIR.rglob("*.json")) # Array of every JSON file under the data folder
    assert files, f"No JSON files under {DATA_DIR}"
    out = []
    for path in files:
        data = json.loads(path.read_text())
        for rec in data:
            out.append((path.name, rec))
    return out


def test_fire_file_is_a_list():
    path = DATA_DIR / "fire" / "fire_requirements.json"
    data = json.loads(path.read_text())
    assert isinstance(data, list), "file should be a JSON list"


def test_all_records_have_a_source():
    for name, rec in load_records():
        assert "source_url" in rec, f"Source URL for {name} -> {rec['requirement_id']} does not exist"


def test_every_requirement_matches_the_contract():
    errors = []
    for name, rec in load_records():
        try:
            contract.Requirement.model_validate(rec)
        except ValidationError as e:
            for err in e.errors():
                where = ".".join(str(p) for p in err["loc"])
                errors.append(f"{name} -> {rec['requirement_id']}: {where}: {err['msg']}")
    assert not errors, "\n".join(errors)


def test_requirement_ids_are_unique():
    seen = {} # requirement_id -> file it was first seen in
    dupes = []
    for name, rec in load_records():
        rid = rec["requirement_id"]
        if rid in seen:
            dupes.append(f"{rid} is in both {seen[rid]} and {name}")
        else:
            seen[rid] = name
    assert not dupes, "\n".join(dupes)


def test_overlap_records_come_before_consuming_records():
    files = sorted(CS_DIR.glob("*.json"))
    assert files, f"No track files under {CS_DIR}"
    bad = []
    for path in files:
        consumer = None # the first record in this file that uses courses up
        for rec in json.loads(path.read_text()):
            if rec.get("allow_overlap") is True:
                if consumer is not None:
                    bad.append(f"{path.name}: {rec['requirement_id']} allows overlap but comes after "
                               f"{consumer}, which uses courses up")
            elif rec["rule"]["kind"] not in ("text", "dynamic_ulc"):
                if consumer is None:
                    consumer = rec["requirement_id"]
    assert not bad, "\n".join(bad)


def test_verified_requirements_have_dates():
    for name, rec in load_records():
        if rec["verified"] == True:
            assert "verified_on" in rec, f"Verified record {name} : {rec["requirement_id"]} does not have a date"






