"""pod4_audit_plan/uachieve_parser.py on SYNTHETIC uAchieve-style audits (fake students, safe to commit).

The layout copies a real audit: header block, then one row per course ("Fa23 MATH140 4.00 TP CALCULUS AB/SCR 4").
Rows repeat under every requirement a course counts for. AP exams with a UMD equivalent appear as that course
(MATH140); AP exams without one appear under an exam code ("XCMSC A4")."""
import pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import json
import contract as c
from pod4_audit_plan.planner import Planner
from pod4_audit_plan.uachieve_parser import (UAchieveParser, UnsupportedAuditError, looks_like_uachieve,
                                             parse_uachieve)


def audit(header="Computer Science - Machine Learning\nPrepared On 01/01/2026 09:00 AM\nProgram Code 0701F\nCatalog Year Fall 2025"):
    return f"""Student, Fake
{header}
Fa23 MATH140 4.00 TP CALCULUS AB/SCR 4
XMATH AB4
Advanced Placement Exam
Fa22 XCMSC A3 3.00 TP COMP SCI A/SCR 3
Fa22 XCMSC A3 3.00 TP COMP SCI A/SCR 3
Sp25 XCMSC PRIN 5 3.00 TP COMP SCI PRIN/SCR 5
Sp25 HIST200 3.00 TP U.S. HISTORY/SCR 5
Fa25 CMSC131 4.00 A- OBJECT-ORIENTED PROG I
Fa25 CMSC131 4.00 A- OBJECT-ORIENTED PROG I
Sp26 CMSC250 4.00 B DISCRETE STRUCTURES
Fa26 CMSC216 4.00 MB- IP INTRO TO CMPTR SYSTEMS
Fa26 STAT400 3.00 IP APPLIED PROB & STAT I
NEEDS: 2 COURSES
SELECT FROM: CMSC 330,351
"""


def test_it_is_a_contract_audit_parser():
    p = UAchieveParser().parse(audit())
    assert isinstance(p, c.StudentProfile)


def test_detects_the_format():
    assert looks_like_uachieve(audit())
    assert not looks_like_uachieve("just some text")
    assert not looks_like_uachieve(pathlib.Path(ROOT / "fixtures/sample_audit.txt").read_text())


def test_unsupported_text_is_an_error_not_a_fallback():
    for text in ("just some text", pathlib.Path(ROOT / "fixtures/sample_audit.txt").read_text(), ""):
        try:
            UAchieveParser().parse(text)
        except UnsupportedAuditError as e:
            assert "uAchieve audit PDF" in str(e)
        else:
            raise AssertionError("expected UnsupportedAuditError")


def test_reads_completed_in_progress_and_transfer_credits():
    got = {x.course_id: x for x in parse_uachieve(audit()).courses}
    assert set(got) == {"MATH140", "HIST200", "CMSC131", "CMSC250", "CMSC216", "STAT400"}   # duplicate collapsed
    assert got["CMSC131"].status == "completed" and got["CMSC131"].grade == "A-" and got["CMSC131"].term == 202508
    assert got["CMSC250"].grade == "B" and got["CMSC250"].term == 202601
    assert got["MATH140"].status == "transfer" and got["MATH140"].grade is None and got["MATH140"].credits == 4
    assert got["HIST200"].status == "transfer"
    assert got["CMSC216"].status == "in_progress" and got["CMSC216"].grade is None   # mid-term grade is not final
    assert got["STAT400"].status == "in_progress"


def test_ap_rows_without_a_umd_course_are_listed_not_skipped_or_guessed():
    p = parse_uachieve(audit())
    assert not any(x.course_id.startswith("X") for x in p.courses)
    ap = [u for u in p.unreadable if u.startswith("AP exam credit with no UMD course equivalent")]
    assert len(ap) == 2                                   # the repeated XCMSC A3 row shows once
    assert any("COMP SCI A/SCR 3" in u and "3 cr" in u and "Fall 2022" in u for u in ap)
    assert any("COMP SCI PRIN/SCR 5" in u and "Spring 2025" in u for u in ap)
    assert not any("were skipped" in u for u in p.unreadable)


def test_track_from_program_code_and_header():
    tracks = {
        "0701F": ("Computer Science - Machine Learning", ["CS-major", "CS-machine-learning"]),
        "0701B": ("Computer Science - Data Science Track", ["CS-major", "CS-data-science"]),   # "Track" suffix
        "07010": ("Computer Science", ["CS-major", "CS-general"]),                              # general has no suffix
    }
    for code, (title, want) in tracks.items():
        p = parse_uachieve(audit(f"{title}\nPrepared On 01/01/2026 09:00 AM\nProgram Code {code}\nCatalog Year Fall 2025"))
        assert p.programs == want and p.catalog_year == 2025, (code, p.programs)
        assert not any("track" in u.lower() for u in p.unreadable)


def test_track_from_title_alone_when_the_code_is_missing_or_new():
    for title, want in [("Computer Science - Cybersecurity", "CS-cybersecurity"),
                        ("Computer Science - Quantum Information Track", "CS-quantum-information")]:
        for code_line in ("", "Program Code 0701Z\n"):
            p = parse_uachieve(audit(f"{title}\nPrepared On 01/01/2026 09:00 AM\n{code_line}Catalog Year Fall 2025"))
            assert p.programs == ["CS-major", want]


def test_unrecognized_track_keeps_the_cs_major_and_adds_a_note():
    p = parse_uachieve(audit("Computer Science - Underwater Basketry\nPrepared On 01/01/2026 09:00 AM\nCatalog Year Fall 2025"))
    assert p.programs == ["CS-major"] and len(p.courses) == 6
    assert any("Underwater Basketry" in u and "not recognized" in u for u in p.unreadable)
    p = parse_uachieve(audit("Computer Science\nPrepared On 01/01/2026 09:00 AM\nCatalog Year Fall 2025"))   # no track, no code
    assert p.programs == ["CS-major"] and any("track not found" in u for u in p.unreadable)


def test_major_without_rules_is_named_and_noted():
    p = parse_uachieve(audit("Psychology\nPrepared On 01/01/2026 09:00 AM\nProgram Code 0301A\nCatalog Year Fall 2025"))
    assert p.programs == ["Psychology-major"] and len(p.courses) == 6
    assert any("doesn't have the Psychology degree requirements yet" in u for u in p.unreadable)


def test_math_major_and_track():
    for title, want in [("Mathematics - Applied Mathematics Track", ["MATH-major", "MATH-applied"]),
                        ("Mathematics - Statistics", ["MATH-major", "MATH-statistics"]),
                        ("Mathematics", ["MATH-major"])]:   # with a program code TerpAdvisr doesn't know
        p = parse_uachieve(audit(f"{title}\nPrepared On 01/01/2026 09:00 AM\nProgram Code 1799Z\nCatalog Year Fall 2025"))
        assert p.programs == want, (title, p.programs)
    assert any("track not found" in u for u in p.unreadable)


def test_rows_with_no_course_are_reported():
    p = parse_uachieve("uAchieve\nComputer Science\nPrepared On x\nCatalog Year Fall 2025")
    assert p.courses == [] and any("No course rows" in u for u in p.unreadable)


def test_parsed_profile_runs_through_the_planner():
    """A parsed profile (transfer + in-progress + completed) goes through Planner.validate without errors."""
    F = ROOT / "fixtures"
    courses = [c.Course.model_validate(x) for x in json.loads((F / "courses.json").read_text())]
    reqs = [c.Requirement.model_validate(x) for x in json.loads((F / "requirements.json").read_text())]
    profile = parse_uachieve(audit())
    plan = c.Plan.model_validate(json.loads((F / "plan_invalid.json").read_text()))
    result = Planner(courses, reqs).validate(profile, plan)
    assert result.checks_run and result.status in ("verified", "plausible", "invalid")
    assert {t.status for t in profile.courses} == {"completed", "in_progress", "transfer"}


def test_pdf_round_trip_when_pdf_tools_are_installed():
    try:
        import pdfplumber, reportlab                                   # noqa: F401
    except ImportError:
        return                                                          # optional: pip install pdfplumber reportlab
    import io
    from reportlab.pdfgen import canvas
    from pod4_audit_plan.uachieve_parser import pdf_to_text
    buf = io.BytesIO(); pdf = canvas.Canvas(buf); y = 800
    for line in audit().splitlines():
        pdf.drawString(40, y, line); y -= 14
    pdf.save()
    p = parse_uachieve(pdf_to_text(buf.getvalue()))
    assert p.programs == ["CS-major", "CS-machine-learning"] and len(p.courses) == 6
