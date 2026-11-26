"""app/uachieve.py on a SYNTHETIC uAchieve-style audit (fake student, safe to commit)."""
import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from app.uachieve import looks_like_uachieve, parse_uachieve

AUDIT = """Student, Fake
Computer Science - Machine Learning
Prepared On 01/01/2026 09:00 AM Program Code 0701F Catalog Year Fall 2025
Sp24 MATH140 4.00 TP CALCULUS AB/SCR 5
XMATH AB5
Sp23 XCMSC A4 3.00 TP COMP SCI A/SCR 4
Fa25 CMSC131 4.00 B+ OBJECT-ORIENTED PROG I
Fa25 CMSC131 4.00 B+ OBJECT-ORIENTED PROG I
Sp26 CMSC250 4.00 A- DISCRETE STRUCTURES
Fa26 CMSC216 4.00 MC+ IP INTRO TO CMPTR SYSTEMS
Fa26 STAT400 3.00 IP APPLIED PROB & STAT I
NEEDS: 2 COURSES
SELECT FROM: CMSC 330,351
"""


def test_detects_the_format():
    assert looks_like_uachieve(AUDIT)
    assert not looks_like_uachieve("just some text")


def test_reads_courses_statuses_and_terms():
    p = parse_uachieve(AUDIT)
    got = {c.course_id: c for c in p.courses}
    assert set(got) == {"MATH140", "CMSC131", "CMSC250", "CMSC216", "STAT400"}   # duplicate collapsed, X-code skipped
    assert got["CMSC131"].grade == "B+" and got["CMSC131"].term == 202508
    assert got["CMSC250"].grade == "A-" and got["CMSC250"].term == 202601
    assert got["MATH140"].status == "transfer" and got["MATH140"].grade is None
    assert got["CMSC216"].status == "in_progress" and got["CMSC216"].grade is None   # mid-term grade is not final
    assert got["STAT400"].status == "in_progress"


def test_reads_program_and_catalog_year_and_reports_what_it_skipped():
    p = parse_uachieve(AUDIT)
    assert p.programs == ["CS-major", "CS-machine-learning"] and p.catalog_year == 2025
    assert any("skipped" in u for u in p.unreadable)


def test_no_courses_is_reported_not_guessed():
    p = parse_uachieve("Prepared On x Catalog Year Fall 2025")
    assert p.courses == [] and any("No course rows" in u for u in p.unreadable)
