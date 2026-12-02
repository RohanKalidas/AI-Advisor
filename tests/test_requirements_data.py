import json, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import contract
from pydantic import ValidationError
from pod4_audit_plan.planner import Planner

DATA_DIR = ROOT / "pod2_requirements" / "data"
CS_DIR = DATA_DIR / "computer_science_major"


# Returns a list of the (filename, record) of every record in the requirement pod data folder
def load_records(dir=DATA_DIR):
    files = sorted(dir.rglob("*.json")) # Array of every JSON file under the data folder
    assert files, f"No JSON files under {dir}"
    out = []
    for path in files:
        data = json.loads(path.read_text())
        for rec in data:
            out.append((path.name, rec))
    return out

def iter_courses(node):
    """Gets every leaf in a Rule tree"""
    kind = node.get("kind")
    if kind == "course":
        yield node
    elif kind in ("all_of", "any_of", "n_of"):
        for child in node.get("children", []):
            yield from iter_courses(child)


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


def test_cs_course_must_get_a_grade_above_D():
    errors = []
    for name, rec in load_records(CS_DIR):
        req_id = rec["requirement_id"]
        if not req_id.startswith("cs-"):
            errors.append(f"{name} / {req_id} is missing the cs- prefix")
        for course in iter_courses(rec["rule"]):
            if course.get("min_grade") != "C-":
                errors.append(
                    f"{name} / {req_id} / {course.get('course_id')} "
                    f"has min_grade {course.get('min_grade')!r}"
                )
    assert not errors, "\n".join(errors)


def _assert_cs_track_requirements(track, courses, remove, fails, satisfied, unverified):
    requirements = []
    for _, record in load_records(CS_DIR):
        requirement = contract.Requirement.model_validate(record)
        if requirement.rule.kind not in {"text", "dynamic_ulc"}:
            requirement = requirement.model_copy(update={"verified": True})
        requirements.append(requirement)

    planner = Planner(courses=[], requirements=requirements)
    shared_courses = (
        "MATH140 MATH141 CMSC131 CMSC132 CMSC216 CMSC250 "
        "CMSC330 CMSC351 STAT400 MATH240"
    )

    student = contract.StudentProfile(
        programs=["CS-major", f"CS-{track}"],
        courses =[
            contract.TakenCourse(course_id=course_id, grade="B")
            for course_id in (shared_courses + " " + courses).split()
        ],
    )

    expected = {
        "cs-math": "satisfied",
        "cs-lower-core": "satisfied",
        "cs-stat": "unverified",
        "cs-upper-level-allocation-policy": "unverified",
        "cs-upper-math": "unverified",
        "cs-ulc-credits": "unverified",
        "cs-ulc-policy": "unverified",
        "cs-ulc-ineligible-courses": "unverified",
        "cs-ulc-special-cases": "unverified",
        "cs-ulc-source-conflicts": "unverified",
        **{f"cs-{track}-{rule}": "satisfied" for rule in satisfied},
        **{f"cs-{track}-{rule}": "unverified" for rule in unverified},
    }

    complete = planner.validate(student, contract.Plan())
    assert complete.requirement_status == expected
    assert complete.status == "plausible"

    missing_course = student.model_copy(update={
        "courses": [course for course in student.courses if course.course_id != remove],
    })
    failed_requirement = f"cs-{track}-{fails}"
    incomplete = planner.validate(missing_course, contract.Plan())
    assert incomplete.requirement_status == {
        **expected,
        failed_requirement: "unsatisfied",
    }
    assert incomplete.status == "invalid"


def test_cs_general_requirements():
    _assert_cs_track_requirements(
        "general",
        "CMSC411 CMSC417 CMSC420 CMSC430 CMSC451 CMSC335 CMSC425",
        "CMSC417",
        "upper-five",
        ("upper-areas", "upper-five"),
        ("upper-electives-two",),
    )


def test_cs_cybersecurity_requirements():
    _assert_cs_track_requirements(
        "cybersecurity",
        "CMSC414 CMSC456 CMSC411 CMSC412 CMSC417 CMSC430 CMSC335",
        "CMSC417",
        "choose-four",
        ("third-area", "required", "choose-four"),
        ("elective",),
    )


def test_cs_data_science_requirements():
    _assert_cs_track_requirements(
        "data-science",
        "CMSC320 CMSC422 CMSC424 CMSC420 CMSC451 CMSC411 CMSC430",
        "CMSC430",
        "choose-two",
        ("stat-math", "required", "choose-one-first", "choose-one-second", "choose-two"),
        (),
    )


def test_cs_machine_learning_requirements():
    _assert_cs_track_requirements(
        "machine-learning",
        "CMSC320 CMSC421 CMSC422 MATH401 CMSC473 CMSC411 CMSC430 CMSC420",
        "CMSC473",
        "choose-two",
        ("math", "two-more-areas", "five-area-courses", "required", "choose-two"),
        ("electives",),
    )


def test_cs_machine_learning_requires_five_area_courses():
    _assert_cs_track_requirements(
        "machine-learning",
        "CMSC320 CMSC421 CMSC422 MATH401 CMSC473 CMSC411 CMSC430 CMSC420",
        "CMSC420",
        "five-area-courses",
        ("math", "two-more-areas", "five-area-courses", "required", "choose-two"),
        ("electives",),
    )


def test_cs_quantum_information_requirements():
    _assert_cs_track_requirements(
        "quantum-information",
        "CMSC457 PHYS467 CMSC411 CMSC420 CMSC430 CMSC451 CMSC335",
        "CMSC451",
        "choose-four",
        ("math", "two-areas", "required", "choose-four"),
        ("elective", "allocation-policy"),
    )
