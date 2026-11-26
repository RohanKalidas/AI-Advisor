"""UMD uAchieve degree-audit (the PDF students download) -> StudentProfile.

This is an API-layer adapter. Pod 4's AuditParser only reads the synthetic layout in
fixtures/sample_audit.txt, so real audits go through here. It reads course rows, the catalog year
and the program. It deliberately ignores the student's name and ID, GPA, and the NEEDS/SELECT FROM
requirement sections (the planner works requirements out itself).

Never log audit text or the parsed profile: they are student records.
"""

from __future__ import annotations

import io
import re

from contract import StudentProfile, TakenCourse

MAX_PDF_PAGES = 40

_SEASON_MONTH = {"Sp": 1, "Su": 5, "Fa": 8, "Wi": 12}   # contract.TERM_MONTHS: 01 spring, 05 summer, 08 fall, 12 winter
_ANY_ROW = re.compile(r"^(?:Sp|Su|Fa|Wi)\d{2}\s+\S.*\d+\.\d{2}\b")
_ROW = re.compile(
    r"^(?P<season>Sp|Su|Fa|Wi)(?P<yy>\d{2})\s+(?P<cid>[A-Z]{4}\d{3}[A-Z]{0,2})\s+(?P<cr>\d+(?:\.\d+)?)\b\s*(?P<rest>.*)$"
)
# Final letter grades, P/S/W/I, TP (transfer/AP credit), and mid-term grades like MA-, MC+.
_GRADE = re.compile(r"^(?:[A-DF][+-]?|P|S|W|I|TP|M[A-D][+-]?)$")
_CATALOG = re.compile(r"Catalog\s+Year\s+(?:Fall|Spring|Summer|Winter)\s+(\d{4})")
_TRACKS = {
    "machine learning": "CS-machine-learning",
    "cybersecurity": "CS-cybersecurity",
    "data science": "CS-data-science",
    "general": "CS-general",
    "quantum information": "CS-quantum-information",
}


def looks_like_uachieve(text: str) -> bool:
    return bool(
        "uachieve" in text.lower()
        or ("Prepared On" in text and "Catalog Year" in text and re.search(r"^(?:Sp|Su|Fa|Wi)\d{2}\s+[A-Z]{4}\d{3}", text, re.M))
    )


def pdf_to_text(data: bytes) -> str:
    """Text of a PDF. Raises ValueError with a message that is safe to show the student.

    pdfplumber, not pypdf: pypdf drops the audit's header block (program and catalog year)."""
    import pdfplumber   # imported here so the rest of the app doesn't need it

    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            if len(pdf.pages) > MAX_PDF_PAGES:
                raise ValueError("That PDF is longer than a degree audit should be.")
            text = "\n".join((page.extract_text() or "") for page in pdf.pages)
    except ValueError:
        raise
    except Exception as e:   # corrupt, password-protected or unsupported; don't echo its contents
        raise ValueError("Couldn't open that PDF (it may be corrupted or password-protected).") from e
    if not text.strip():
        raise ValueError("That PDF has no readable text (is it a scan or screenshot?).")
    return text


def _program(lines: list[str]) -> tuple[list[str], list[str]]:
    """The program is the line just above 'Prepared On'. Returns (programs, notes)."""
    for i, line in enumerate(lines):
        if line.startswith("Prepared On") and i > 0:
            prog = lines[i - 1]
            if prog.lower().startswith("computer science"):
                track = prog.split("-", 1)[1].strip().lower() if "-" in prog else ""
                programs = ["CS-major"]
                if track in _TRACKS:
                    programs.append(_TRACKS[track])
                elif track:
                    return programs, [f"CS track '{track}' not recognized"]
                return programs, []
            return [], [f"Program '{prog}' is not a CS program, so it wasn't read"]
    return [], ["Program not found"]


def parse_uachieve(text: str) -> StudentProfile:
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]

    found: dict[tuple, TakenCourse] = {}   # a course repeats under every requirement it counts for
    skipped = set()
    for ln in lines:
        m = _ROW.match(ln)
        if not m:
            if _ANY_ROW.match(ln):
                skipped.add(ln)   # e.g. AP exam rows with codes like "XCMSC A4"
            continue
        toks = m["rest"].split()
        grade = toks.pop(0) if toks and _GRADE.match(toks[0]) else None
        in_progress = bool(toks and toks[0] == "IP")
        if in_progress:
            status, grade = "in_progress", None          # a mid-term grade is not a final grade
        elif grade == "TP":
            status, grade = "transfer", None             # AP/transfer credit has no letter grade
        else:
            status = "completed"
        term = 2000 + int(m["yy"])
        term = term * 100 + _SEASON_MONTH[m["season"]]
        key = (m["cid"], term)
        found.setdefault(key, TakenCourse(course_id=m["cid"], status=status, grade=grade, credits=float(m["cr"]), term=term))

    courses = sorted(found.values(), key=lambda c: (c.term or 0, c.course_id))
    programs, notes = _program(lines)
    catalog = _CATALOG.search(text)

    unreadable = list(notes)
    if skipped:
        unreadable.append(f"{len(skipped)} AP/exam credit rows with non-standard course codes were skipped")
    if any(c.status == "transfer" for c in courses):
        unreadable.append("AP/transfer credits have no letter grade, so rules that need a minimum grade in them can't be confirmed")
    unreadable.append("Remaining-requirement sections (NEEDS / SELECT FROM) were not read")
    if not courses:
        unreadable.insert(0, "No course rows found; is this a UMD uAchieve audit?")

    return StudentProfile(
        courses=courses,
        programs=programs,
        catalog_year=int(catalog.group(1)) if catalog else None,
        unreadable=unreadable,
    )
