"""Pod 4 audit parser: degree-audit text -> StudentProfile (see contract.AuditParser).

Expected layout (fixtures/sample_audit.txt): "Key: value" header lines, then upper-case section
headers COMPLETED / IN PROGRESS / REMAINING / TRANSFER CREDIT. A course row is

    <COURSE ID>  <name>  [<grade>]  <n> cr  <Season YYYY>

with the grade set off from the name by two or more spaces (in-progress rows have none).

Anything the parser cannot read is added to `StudentProfile.unreadable` instead of being guessed or
dropped. Course rows are never inferred from the REMAINING section; the planner works those out.
Never log `audit_text`: it is a student record.
"""
import re

from contract import StudentProfile, TakenCourse

_SEASON_MONTH = {"spring": 1, "summer": 5, "fall": 8, "winter": 12}   # contract.TERM_MONTHS
_SECTION_STATUS = {"COMPLETED": "completed", "IN PROGRESS": "in_progress", "TRANSFER CREDIT": "transfer"}
_GRADE = r"(?:[A-DF][+-]?|P|S|W|I|NG|AUD)"

_ROW = re.compile(
    rf"^\s*(?P<dept>[A-Za-z]{{4}})\s?(?P<num>\d{{3}}[A-Za-z]{{0,2}})\b"   # CMSC216, CMSC 216, MATH141H
    rf"(?P<name>.*?)"
    rf"(?:\s{{2,}}(?P<grade>{_GRADE}))?"
    rf"\s+(?P<credits>\d+(?:\.\d+)?)\s*cr\b"
    rf"(?:\s+(?P<season>[A-Za-z]+)\s+(?P<year>\d{{4}}))?\s*$"
)
_TERM = re.compile(r"\b(spring|summer|fall|winter)\s+(\d{4})\b", re.I)
_PROGRAM_HEADER = re.compile(r"\bProgram\s*:\s*(.*?)(?=\s{2,}\w[\w ]*:|$)", re.I)
_CATALOG_HEADER = re.compile(r"\bCatalog\s+year\s*:\s*(\d{4})\b", re.I)
_GRADUATION_HEADER = re.compile(r"\b(?:Expected\s+)?Graduation(?:\s+term)?\s*:\s*(.+?)\s*$", re.I)


def _term(season: str, year: str) -> int | None:
    month = _SEASON_MONTH.get(season.lower())
    return int(year) * 100 + month if month else None


def _program(name: str) -> str:
    """'CS Major' -> 'CS-major', 'UH' -> 'UH' (the profile.programs convention)."""
    words = name.split()
    if " ".join(words).lower() in ("cs major", "cmsc major", "computer science major"):
        return "CS-major"
    if len(words) >= 2 and words[-1].lower() in ("major", "minor"):
        return f"{'-'.join(words[:-1])}-{words[-1].lower()}"
    return "-".join(words)


class AuditParser:
    def parse(self, audit_text: str) -> StudentProfile:
        courses: list[TakenCourse] = []
        programs: list[str] = []
        unreadable: list[str] = []
        catalog_year = target = None
        status = None            # status of the section we are in; None before a section or in REMAINING
        in_remaining = False
        saw_section = False

        for raw in audit_text.splitlines():
            line = raw.strip()
            if not line:
                continue

            header = line.upper()
            if header in _SECTION_STATUS or header == "REMAINING":
                saw_section = True
                in_remaining = header == "REMAINING"
                status = _SECTION_STATUS.get(header)
                continue
            if in_remaining:
                continue

            if status is None:                                   # header block, before any section
                m = _PROGRAM_HEADER.search(line)
                if m:
                    programs += [_program(p.strip()) for p in re.split(r"[,;&+]", m.group(1)) if p.strip()]
                m = _CATALOG_HEADER.search(line)
                if m:
                    catalog_year = int(m.group(1))
                m = _GRADUATION_HEADER.search(line)
                if m:
                    t = _TERM.search(m.group(1))
                    target = _term(*t.groups()) if t else None
                    if target is None:
                        unreadable.append(f"Graduation term: {m.group(1)}")
                continue

            row = _ROW.match(line)
            if row:
                term = _term(row["season"], row["year"]) if row["season"] else None
                if row["season"] and term is None:
                    unreadable.append(line)                      # e.g. "Autumn 2025": keep the row visible
                    continue
                courses.append(TakenCourse(
                    course_id=(row["dept"] + row["num"]).upper(),
                    status=status,
                    grade=None if status == "in_progress" else row["grade"],
                    credits=float(row["credits"]),
                    term=term,
                ))
            elif status == "transfer" and "not shown" in line.lower():
                unreadable.append("Transfer credit table")
            else:
                unreadable.append(line)

        if not saw_section:
            unreadable.append("No COMPLETED, IN PROGRESS, REMAINING or TRANSFER CREDIT section found")

        return StudentProfile(
            courses=courses,
            programs=programs,
            catalog_year=catalog_year,
            target_graduation_term=target,
            unreadable=unreadable,
        )
