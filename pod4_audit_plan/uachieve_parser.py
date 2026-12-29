"""Pod 4 audit parser: UMD uAchieve degree-audit (the PDF students download) -> StudentProfile.

This is the one real parser (UAchieveParser implements contract.AuditParser). It reads course rows,
the catalog year and the major and track (from the program code and the program line in the header). It
deliberately ignores the student's name and ID, GPA, and the NEEDS/SELECT FROM requirement sections
(the planner works requirements out itself). Text that is not a uAchieve audit raises
UnsupportedAuditError; there is no fallback parser.

Never log audit text or the parsed profile: they are student records.
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

from contract import StudentProfile, TakenCourse

UNSUPPORTED_MESSAGE = "Unsupported file. Please upload your uAchieve audit PDF."


class UnsupportedAuditError(ValueError):
    """The text is not a UMD uAchieve audit. The message is safe to show the student."""


MAX_PDF_PAGES = 40

_SEASON_MONTH = {"Sp": 1, "Su": 5, "Fa": 8, "Wi": 12}   # contract.TERM_MONTHS: 01 spring, 05 summer, 08 fall, 12 winter
_ANY_ROW = re.compile(r"^(?:Sp|Su|Fa|Wi)\d{2}\s+\S.*\d+\.\d{2}\b")
_ROW = re.compile(
    r"^(?P<season>Sp|Su|Fa|Wi)(?P<yy>\d{2})\s+(?P<cid>[A-Z]{4}\d{3}[A-Z]{0,2})\s+(?P<cr>\d+(?:\.\d+)?)\b\s*(?P<rest>.*)$"
)
# Final letter grades, P/S/W/I, TP (transfer/AP credit), and mid-term grades like MA-, MC+.
_GRADE = re.compile(r"^(?:[A-DF][+-]?|P|S|W|I|TP|M[A-D][+-]?)$")
_CATALOG = re.compile(r"Catalog\s+Year\s+(?:Fall|Spring|Summer|Winter)\s+(\d{4})")
_SEASON_NAME = {"Sp": "Spring", "Su": "Summer", "Fa": "Fall", "Wi": "Winter"}
# AP exam credit with no UMD course equivalent: the "course" is an exam code like "XCMSC A4" or "XCMSC PRIN 5".
_AP_ROW = re.compile(
    r"^(?P<season>Sp|Su|Fa|Wi)(?P<yy>\d{2})\s+X[A-Z0-9]+(?: [A-Z0-9]+)*?\s+(?P<cr>\d+\.\d{2})\s+TP\s+(?P<desc>.+)$"
)
_NO_CREDIT = re.compile(r"\s0\.00\s+TNC\b")   # transfer row that earned no credit
_PROGRAM_CODE = re.compile(r"Program\s+Code\s+(\w+)")
# Program codes are the reliable track signal (the header title varies: "Machine Learning",
# "Data Science Track", plain "Computer Science" for the general track).
_CODE_TRACKS = {"07010": "CS-general", "0701F": "CS-machine-learning", "0701B": "CS-data-science"}
_TRACKS = {
    "machine learning": "CS-machine-learning",
    "cybersecurity": "CS-cybersecurity",
    "data science": "CS-data-science",
    "general": "CS-general",
    "quantum information": "CS-quantum-information",
}

# Every program uAchieve has, by the code on the audit: {"2204S": {"name": "Economics - B.S.", "programs":
# ["Economics-B-S-major"], ...}}. Written by pod2_requirements/from_uachieve.py. `programs` is empty for
# programs without set requirements.
PROGRAMS = json.loads((Path(__file__).resolve().parents[1] / "pod2_requirements" / "programs.json").read_text(encoding="utf-8"))

# Majors to recognize by title when the audit's code isn't known: audit title -> (program, {track name: program}). Any other major is still
# read, named after its title ("Biological-Sciences-major"), and noted as not having rules yet.
_MAJORS = {
    "mathematics": ("MATH-major", {
        "traditional": "MATH-traditional",
        "applied": "MATH-applied",
        "statistics": "MATH-statistics",
    }),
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


def _track_from_title(title: str) -> str | None:
    t = re.sub(r"\btrack\b", "", title.lower()).strip(" -")
    for name, program in _TRACKS.items():
        if name in t:
            return program
    return None


def _program(lines: list[str], text: str) -> tuple[list[str], list[str]]:
    """Programs from the header. Returns (programs, notes). An unrecognized track never drops
    the major: the profile keeps CS-major and the note tells the student what was not read."""
    title = ""
    for i, line in enumerate(lines):
        if line.startswith("Prepared On") and i > 0:
            title = lines[i - 1]     # the program line sits just above 'Prepared On'
            break
    code_m = _PROGRAM_CODE.search(text)
    code = code_m.group(1).upper() if code_m else ""

    known = PROGRAMS.get(code)
    if known and known["programs"]:
        return list(known["programs"]), []
    if known:
        return [f"{_slug(known['name'])}-major"], [f"{known['name']} has no set requirements to plan from: {known['note']}"]
    if not (title.lower().startswith("computer science") or code in _CODE_TRACKS):
        return _other_major(title)

    programs = ["CS-major"]
    track_text = title.split("-", 1)[1].strip() if "-" in title else ""
    track = _CODE_TRACKS.get(code) or _track_from_title(track_text)
    if track:
        programs.append(track)
        return programs, []
    if track_text:
        return programs, [f"CS track '{track_text}' not recognized, so only the CS major was read"]
    return programs, ["CS track not found on the audit, so only the CS major was read"]


def _slug(name: str) -> str:
    return re.sub(r"[^A-Za-z]+", "-", name).strip("-")


def _other_major(title: str) -> tuple[list[str], list[str]]:
    """A major other than CS, from the audit's title line ("Mathematics - Applied Mathematics Track")."""
    if not title or re.search(r"\d", title):
        return [], ["Program not found"]
    major, _, track_text = (p.strip() for p in title.partition(" - "))
    major = re.sub(r"\s+major$", "", major, flags=re.I)
    known = _MAJORS.get(major.lower())
    if not known:
        return [f"{_slug(major)}-major"], [f"TerpAdvisr doesn't have the {major} degree requirements yet. Course and "
                                   "eligibility questions work, but a plan will only cover Gen Eds"]
    program, tracks = known
    for name, track in tracks.items():
        if name in track_text.lower():
            return [program, track], []
    return [program], [f"{major} track '{track_text}' not recognized, so only the major's shared requirements were read"
                       if track_text else f"{major} track not found on the audit, so only the major's shared requirements were read"]


def _ap_note(m: re.Match) -> str:
    year = 2000 + int(m["yy"])
    return (f"AP exam credit with no UMD course equivalent: {m['desc'].strip()}, "
            f"{float(m['cr']):g} cr, {_SEASON_NAME[m['season']]} {year} (not used for prerequisites or requirements)")


def parse_uachieve(text: str) -> StudentProfile:
    if not looks_like_uachieve(text):
        raise UnsupportedAuditError(UNSUPPORTED_MESSAGE)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]

    found: dict[tuple, TakenCourse] = {}   # a course repeats under every requirement it counts for
    skipped = set()
    ap_notes: dict[str, None] = {}   # ordered, de-duplicated
    for ln in lines:
        m = _ROW.match(ln)
        if not m:
            ap = _AP_ROW.match(ln)
            if ap:
                ap_notes[_ap_note(ap)] = None   # AP exam rows like "XCMSC A4": shown, never guessed into a course
            elif _NO_CREDIT.search(ln):
                pass                            # AP exam with no credit (e.g. a score of 2): nothing to record
            elif _ANY_ROW.match(ln):
                skipped.add(ln)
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
    programs, notes = _program(lines, text)
    catalog = _CATALOG.search(text)

    unreadable = list(notes)
    unreadable.extend(ap_notes)
    if skipped:
        unreadable.append(f"{len(skipped)} course rows in an unrecognized format were skipped")
    unreadable.append("Remaining-requirement sections (NEEDS / SELECT FROM) were not read")
    if not courses:
        unreadable.insert(0, "No course rows found; is this a UMD uAchieve audit?")

    return StudentProfile(
        courses=courses,
        programs=programs,
        catalog_year=int(catalog.group(1)) if catalog else None,
        unreadable=unreadable,
    )


class UAchieveParser:
    """contract.AuditParser for UMD uAchieve audits. Raises UnsupportedAuditError for anything else."""

    def parse(self, audit_text: str) -> StudentProfile:
        return parse_uachieve(audit_text)
