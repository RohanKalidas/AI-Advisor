"""AuditParser behavior. Uses only the synthetic audit in fixtures/ and made-up text below."""
import json, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import contract as c
from pod4_audit_plan.audit_parser import AuditParser
from pod4_audit_plan.planner import Planner
from reference.prereq import ReferenceEvaluator

F = ROOT / "fixtures"
load = lambda n: json.loads((F / n).read_text(encoding="utf-8"))
parser = AuditParser()
sample = (F / "sample_audit.txt").read_text(encoding="utf-8")
courses = [c.Course.model_validate(x) for x in load("courses.json")]
reqs = [c.Requirement.model_validate(x) for x in load("requirements.json")]


def _rows(p):
    return [(t.course_id, t.status, t.grade, t.credits, t.term) for t in p.courses]


def test_sample_audit_matches_the_midway_student():
    p = parser.parse(sample)
    midway = c.StudentProfile.model_validate(load("students.json")["midway"])
    assert _rows(p) == _rows(midway)
    assert (p.programs, p.catalog_year) == (midway.programs, midway.catalog_year)
    assert p.unreadable == ["Transfer credit table"]   # the fixture's "(page 3)" is not in the audit text


def test_in_progress_has_no_grade_and_remaining_is_not_read_as_taken():
    p = parser.parse(sample)
    assert {t.course_id: t.grade for t in p.courses if t.status == "in_progress"} == {"DEMO201": None}
    assert not {"DEMO351", "DEMO420", "DEMO499"} & {t.course_id for t in p.courses}


def test_terms_and_variant_formats():
    p = parser.parse(
        "Program: CMSC Major, STAT Minor & UH   Catalog year: 2024\n"
        "Graduation: Spring 2028\n"
        "COMPLETED\n"
        "  CMSC 132  Object-Oriented II     B-   4 cr   Summer 2025\n"
        "  MATH141H  Calculus II            P    4 cr   Winter 2025\n"
        "TRANSFER CREDIT\n"
        "  MATH140   Calculus I             A    4 cr   Fall 2023\n")
    assert _rows(p) == [("CMSC132", "completed", "B-", 4.0, 202505),
                        ("MATH141H", "completed", "P", 4.0, 202512),
                        ("MATH140", "transfer", "A", 4.0, 202308)]
    assert p.programs == ["CS-major", "STAT-minor", "UH"]
    assert (p.catalog_year, p.target_graduation_term, p.unreadable) == (2024, 202801, [])


def test_computer_science_major_aliases():
    for name in ("CS Major", "CMSC Major", "Computer Science Major"):
        p = parser.parse(f"Program: {name}\nCOMPLETED\n")
        assert p.programs == ["CS-major"]


def test_unreadable_lines_are_recorded_not_guessed():
    p = parser.parse("COMPLETED\n  DEMO101  Intro  A  4 cr  Fall 2025\n  ??? smudged row\n"
                     "  DEMO102  Programming II   A   4 cr   Autumn 2025\n")
    assert [t.course_id for t in p.courses] == ["DEMO101"]
    assert p.unreadable == ["??? smudged row", "DEMO102  Programming II   A   4 cr   Autumn 2025"]


def test_text_with_no_sections_is_flagged():
    p = parser.parse("this is not an audit")
    assert p.courses == [] and len(p.unreadable) == 1
    assert parser.parse("").unreadable == p.unreadable[-1:]


def test_parsed_profile_works_with_the_evaluator_and_planner():
    p = parser.parse(sample)
    res = ReferenceEvaluator(courses).check("DEMO351", p)
    assert res.status == "not_eligible" and res.blockers[0].kind == "missing_course"   # in-progress DEMO201 does not count
    plan = Planner(courses, reqs).validate(p, c.Plan.model_validate(load("plan_valid.json")))
    assert plan.status != "verified"                     # unreadable parts and the DEMO program leave it unproven
