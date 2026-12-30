"""
Gets full course and requirement IDs out of a question for fetchers.py
Course IDs come from COURSE_ID_PATTERN, Requirement IDs come from a phrase mapping
built using Pod 2's requirement names + hand-written aliases (per requirement and per
program/track), plus the student's own programs for requirement questions.  A matcher can only
return IDs that exist in Pod 2's data, never invented ones.
Strict alternative to using an LLM to extract IDs, but prevents fabrication.
"""

from __future__ import annotations
import json
import re
from pathlib import Path
from typing import Iterable, Mapping, Optional

ROOT = Path(__file__).resolve().parents[1]
# Real department codes only, so "take 250" is never read as a course in a department called TAKE.
DEPARTMENTS = frozenset(json.loads(
    (ROOT / "pod1_data_graph" / "data" / "departments.json").read_text(encoding="utf-8"))["departments"])

COURSE_ID_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])"
    rf"({'|'.join(sorted(DEPARTMENTS))})\s*"
    r"(\d{3}[A-Za-z]{0,2})"
    r"(?![A-Za-z0-9])",
    re.IGNORECASE,
)

REQ_DATA_DIR = ROOT / "pod2_requirements" / "data"

# Extra ways students refer to ONE requirement, beyond its official name.
# Keep phrases to 2+ words (or a distinctive acronym like "ulc") so common words like
# "core" don't over-match. A phrase may be listed under several IDs; it then matches all
# of them. Aliases for IDs that aren't in Pod 2's data are ignored.
REQUIREMENT_ALIASES: dict[str, tuple[str, ...]] = {
    "cs-lower-core": ("lower level core", "lower level cs", "cs core", "lower division core",
                      "lower level requirement", "intro sequence"),
    "cs-math": ("calculus requirement", "math requirement", "required calculus", "required math",
                "calc requirement"),
    "cs-upper-math": ("additional math", "extra math", "math elective", "upper level math",
                      "additional math requirement"),
    "cs-stat": ("stat requirement", "statistics requirement", "upper level statistics",
                "upper level stat", "stats requirement"),
    # Generic "upper level CS" phrases: the upper-level CMSC course lists live in each
    # track's file (not under CS-major), so point them at every track's main list.
    **{rid: ("upper level requirement", "upper level cs", "upper level cmsc",
             "cs upper level", "upper level elective")
       for rid in ("cs-general-upper-five", "cs-general-upper-electives-two",
                   "cs-machine-learning-five-area-courses", "cs-cybersecurity-choose-four",
                   "cs-data-science-choose-two", "cs-quantum-information-choose-four")},
    **{rid: ("upper level concentration", "ulc", "concentration requirement")
       for rid in ("cs-ulc-credits", "cs-ulc-policy", "cs-ulc-ineligible-courses",
                   "cs-ulc-special-cases")},
    "gen-ed-academic-writing": ("academic writing", "engl101", "first year writing"),
    "gen-ed-professional-writing": ("professional writing", "upper level writing",
                                    "junior writing"),
    "gen-ed-oral-communication": ("oral communication", "oral comm", "public speaking"),
    "gen-ed-mathematics": ("math gen ed", "fundamental math", "fundamental studies math"),
    "gen-ed-analytic-reasoning": ("analytic reasoning", "analytical reasoning"),
    "gen-ed-history-social-sciences": ("history and social science", "social science gen ed",
                                       "history gen ed"),
    "gen-ed-humanities": ("humanities gen ed", "humanities requirement"),
    "gen-ed-natural-sciences": ("natural science", "lab science", "science lab",
                                "natural science gen ed"),
    "gen-ed-scholarship-in-practice": ("scholarship in practice",),
    "gen-ed-big-question": ("big question", "i series", "iseries"),
    "gen-ed-diversity": ("diversity requirement", "diversity gen ed", "understanding plural",
                         "cultural competence"),
}

# Ways students refer to a whole PROGRAM (Requirement.program, or the category for
# requirements with no program, e.g. "gen_ed"). A hit expands to every requirement in it,
# unless the question also names a specific requirement of that program.
PROGRAM_ALIASES: dict[str, tuple[str, ...]] = {
    "CS-major": ("cs major", "computer science major", "cmsc major", "cs degree",
                 "computer science degree", "cs requirement",
                 "computer science requirement", "major in cs", "major in computer science", "majoring in cs",
                 "majoring in computer science", "degree in cs", "degree in computer science",
                 "cs program", "computer science program"),
    "CS-general": ("general track", "general cs track", "standard track", "general cs"),
    "CS-machine-learning": ("machine learning track", "ml track", "machine learning specialization",
                            "ml specialization"),
    "CS-cybersecurity": ("cybersecurity track", "cyber security track", "cyber track",
                         "security track", "cybersecurity specialization"),
    "CS-data-science": ("data science track", "ds track", "data science specialization"),
    "CS-quantum-information": ("quantum information track", "quantum track", "qi track",
                               "quantum specialization"),
    "MATH-major": ("math major", "mathematics major", "math degree", "mathematics degree", "major in math",
                   "major in mathematics", "majoring in math", "degree in math", "degree in mathematics"),
    "MATH-traditional": ("traditional math track", "traditional track", "math traditional track"),
    "MATH-applied": ("applied math track", "applied mathematics track", "applied track"),
    "MATH-statistics": ("math statistics track", "statistics track", "stat track", "stats track"),
    "gen_ed": ("gen ed", "gen eds", "gened", "general education"),
    "FIRE": ("fire program", "fire requirement", "fire citation", "first year innovation"),
    "ACES": ("aces citation", "aces program", "aces living learning"),
    "ACES-minor": ("aces minor",),
    "Honors-UH": ("university honors", "uh citation"),
    "Honors-Humanities": ("honors humanities",),
    "Honors-IBH": ("integrated business and humanities", "ibh"),
    "Honors-ILS": ("integrated life sciences", "ils"),
    "DCC": ("design cultures and creativity", "design cultures", "dcc"),
    "GEMS": ("gemstone", "gems program"),
    "HGLO": ("honors global", "hglo"),
}



# What students call a major, when it isn't the name on the audit.
_NICKNAMES = {
    "Computer Science": ("cs", "comp sci", "cmsc"), "Computer Engineering": ("compe", "cmpe", "comp e"),
    "Electrical Engineering": ("ee", "enee"), "Mechanical Engineering": ("mech e", "meche", "enme"),
    "Aerospace Engineering": ("aero", "enae"), "Chemical Engineering": ("cheme", "chem e", "chbe"),
    "Civil Engineering": ("civil", "ence"), "Bioengineering": ("bioe",), "Materials Science and Engineering": ("materials science", "enma"),
    "Fire Protection Engineering": ("fire protection", "enfp"), "Information Science": ("infosci", "info sci", "inst"),
    "Biological Sciences": ("bio", "biology", "bsci"), "Biochemistry": ("biochem", "bchm"), "Chemistry": ("chem",),
    "Neuroscience": ("neuro", "neur"), "Psychology": ("psych", "psyc"), "Economics": ("econ",), "Kinesiology": ("kines", "knes"),
    "Communication": ("comm", "communications"), "Government and Politics": ("govt", "gvpt", "government", "poli sci", "political science"),
    "International Relations": ("ir",), "Criminology and Criminal Justice": ("criminology", "criminal justice", "ccjs"),
    "Sociology": ("socy",), "Anthropology": ("anth", "anthro"), "Hearing and Speech Sciences": ("hearing and speech", "hesp"),
    "Geographical Sciences": ("geography", "geog"), "English Language and Literature": ("english", "engl"), "Philosophy": ("phil",),
    "Philosophy, Politics and Economics": ("ppe",), "Spanish Language, Literatures, and Cultures": ("spanish",),
    "Russian Language & Literature": ("russian",), "German Studies": ("german",), "Italian Studies": ("italian",),
    "Arabic Studies": ("arabic",), "Persian Studies": ("persian",), "Women, Gender and Sexuality Studies": ("wgss", "women's studies", "gender studies"),
    "African American and Africana Studies": ("african american studies", "aaas", "aasp"), "American Studies": ("amst",),
    "Cinema and Media Studies": ("film", "cinema"), "Art Studio": ("studio art", "art"), "Art History": ("arth",),
    "Theatre": ("theater",), "Immersive Media Design": ("imd",), "Human Centered Artificial Intelligence": ("ai",),
    "Journalism": ("jour",), "Public Policy": ("plcy",), "Public Health Science": ("public health", "phsc"),
    "Family Science": ("fmsc",), "Atmospheric and Oceanic Science": ("aosc", "meteorology"), "Astronomy": ("astr",),
    "Physics": ("phys",), "Geology": ("geol",), "ENSP": ("environmental science and policy", "environmental policy"),
    "ENST": ("environmental science and technology", "environmental science"), "AGST": ("agricultural science",),
    "Agriculture and Resource Economics": ("agricultural and resource economics", "arec"), "Landscape Architecture": ("larc",),
    "Sciences/Pre-Professional": ("animal science", "animal sciences", "pre vet"), "Animal Care and Management": ("animal science", "animal sciences"),
    "Dietetics": ("nutrition",), "Nutritional Science": ("nutrition",), "Supply Chain Management": ("supply chain",),
    "Operations Management": ("operations management and business analytics", "business analytics"),
    "Early Childhood Education": ("early childhood",), "Elementary Education": ("elementary ed",), "Special Education": ("special ed", "sped"),
    "Technology and Information Design": ("tid",), "Global and Foreign Policy": ("foreign policy",),
}


def _major_phrases(name: str) -> set[str]:
    """Ways to ask for a major: "Economics - B.S." -> "economics major", "major in economics", "b s in economics", "econ degree"."""
    base, _, rest = (p.strip() for p in name.partition(" - "))
    base = re.sub(r"\(.*?\)", "", base).strip()
    # Never the bare name: "what do I need for physics" isn't about the Physics major.
    out = {f"{name} major", f"{name} degree", f"{name} program"}
    if rest:
        out |= {f"{base} {rest}", f"{base} {rest} major", f"major in {base} {rest}"} if not re.fullmatch(r"B\.?[AS]\.?", rest) \
            else {f"{rest.replace('.', '')} in {base}", f"{base} {rest.replace('.', '')}"}
    for n in {base, *_NICKNAMES.get(base, ())}:
        out |= {f"{n} major", f"{n} degree", f"{n} program", f"major in {n}", f"majoring in {n}", f"degree in {n}"}
    return out


def _minor_phrases(name: str) -> set[str]:
    """Ways to ask for a minor: "Statistics" -> "statistics minor", "minor in statistics", "stats minor"."""
    if name.endswith(" Certificate"):
        base = name.removesuffix(" Certificate")
        return {name, f"certificate in {base}"}
    names = {name, *{"Computer Science": ("cs",), "Mathematics": ("math",), "Statistics": ("stat",), "Economics": ("econ",),
                     "General Business": ("business",), "Actuarial Mathematics": ("actuarial",),
                     "Innovation and Entrepreneurship": ("entrepreneurship",),
                     "Science, Technology, Ethics & Policy": ("step",),
                     "Geographic Information Science": ("gis",), "Neuroscience": ("neuro",),
                     "American Sign Language": ("asl",)}.get(name, ())}
    return {f"{n} minor" for n in names} | {f"minor in {n}" for n in names} | {f"minoring in {n}" for n in names}


# Every major and minor from the uAchieve audits. One phrase can name several ("economics major" is the B.A. and the B.S.).
for _entry in json.loads((ROOT / "pod2_requirements" / "programs.json").read_text(encoding="utf-8")).values():
    if len(_entry["programs"]) == 1:
        _key = _entry["programs"][0]
        _phrases = set(_minor_phrases(_entry["name"]) if _key.endswith("-minor") else _major_phrases(_entry["name"]))
        if _entry["name"].startswith("Computer Science - "):        # plain "computer science major" is CS-major
            _phrases = {p for p in _phrases if _entry["name"].partition(" - ")[2] in p}
        if _key.endswith("-major"):                                 # "business major" is any of the Smith School's
            for _word in {"BMGT": ("business",), "EDUC": ("education", "teaching"), "ENGR": ("engineering",)}.get(_entry["college"], ()):
                _phrases |= {f"{_word} major", f"major in {_word}", f"majoring in {_word}", f"{_word} degree", f"degree in {_word}"}
        PROGRAM_ALIASES[_key] = tuple(sorted({*PROGRAM_ALIASES.get(_key, ()), *_phrases}))

# Bare names, for "degree requirements for psychology": (words, program), longest first.
MAJOR_NAMES: list[tuple[str, str]] = [("computer science", "CS-major"), ("cs", "CS-major"), ("mathematics", "MATH-major"), ("math", "MATH-major")]
for _entry in json.loads((ROOT / "pod2_requirements" / "programs.json").read_text(encoding="utf-8")).values():
    if len(_entry["programs"]) == 1 and _entry["programs"][0].endswith("-major") and not _entry["name"].startswith("Computer Science"):
        _base = re.sub(r"\s*\(.*?\)", "", _entry["name"].partition(" - ")[0]).strip()
        MAJOR_NAMES += [(n, _entry["programs"][0]) for n in {_entry["name"], _base, *_NICKNAMES.get(_base, ())}]
MAJOR_NAMES.sort(key=lambda x: -len(x[0]))

# Programs that are part of a larger one: a hit on a CS track's requirement answers a
# "CS major" phrase, so the whole CS-major program isn't expanded on top of it.
PROGRAM_PARENTS: dict[str, str] = {
    t: "CS-major" for t in ("CS-general", "CS-machine-learning", "CS-cybersecurity",
                            "CS-data-science", "CS-quantum-information")
} | {t: "MATH-major" for t in ("MATH-traditional", "MATH-applied", "MATH-statistics")}

# profile.programs spellings (audit parser output) -> Pod 2's Requirement.program.
# Matching is case-insensitive; anything not listed is used as-is.
PROFILE_PROGRAM_ALIASES: dict[str, str] = {
    "uh": "Honors-UH",
    "university-honors": "Honors-UH",
    "gemstone": "GEMS",
    "ibh": "Honors-IBH",
    "ils": "Honors-ILS",
    "honors-humanities": "Honors-Humanities",
    "aces-citation": "ACES",
}

# A question counts as a requirement question if it has one of these words/phrases
# (after _norm, so plurals are already stripped). WEAK terms are ignored when the
# question names a course: "what's required for CMSC351" is about prerequisites.
_STRONG_REQ_TERMS = ("requirement", "degree", "graduate", "graduation", "track", "major",
                     "minor", "citation", "program", "my audit", "degree audit")
_WEAK_REQ_TERMS = ("required", "still need", "need to take", "have to take", "left to take",
                   "have left", "remaining", "what do i need", "what else do i need")

_CODE_IN_PARENS = re.compile(r"\(([A-Z]{4}(?:/[A-Z]{4})*)\)")


def normalize_course_ids(question: str) -> str:
    """Standardize supported course IDs to uppercase with no spaces."""
    return COURSE_ID_PATTERN.sub(
        lambda m: f"{m.group(1)}{m.group(2)}".upper(),
        question,
    )


def extract_course_ids(text: str) -> list[str]:
    """Course IDs in order of first appearance, deduped ("cmsc 351" -> "CMSC351")."""
    seen: dict[str, None] = {}
    for m in COURSE_ID_PATTERN.finditer(text):
        seen.setdefault(f"{m.group(1)}{m.group(2)}".upper(), None)
    return list(seen)


# A course number with no department: "250" in "can I take 250?". Not "400-level", "120 credits" or "400s".
_BARE_NUMBER = re.compile(
    r"(?<![A-Za-z0-9.$/-])([1-8]\d{2}[A-Za-z]?)(?![A-Za-z0-9%+])(?!\.\d)"
    r"(?![\s-]*(?:or\s+(?:higher|above)\s+)?(?:level|credit|cr\b|hour|student|word|point|day|minute|page))", re.IGNORECASE)
# Everyday names for departments, so "cs 250" and "bio 330" are not bare numbers.
_SUBJECT_WORDS = {
    "CMSC": ("cs", "comp sci", "compsci", "computer science"),
    "STAT": ("stats", "statistics"),
    "BSCI": ("bio", "biology"),
    "CHEM": ("chemistry",),
    "PHYS": ("physics",),
    "ECON": ("economics",),
    "PSYC": ("psych", "psychology"),
    "ENGL": ("english",),
    "HIST": ("history",),
    "COMM": ("communication", "communications"),
    "GVPT": ("government", "politics"),
    "SOCY": ("sociology",),
    "PHIL": ("philosophy",),
    "BMGT": ("business",),
    "INST": ("info sci", "infosci", "information science"),
    "KNES": ("kinesiology",),
    "MATH": ("math", "maths", "mathematics"), "ANTH": ("anthropology", "anthro"), "ASTR": ("astronomy",), "GEOG": ("geography",),
    "GEOL": ("geology",), "CCJS": ("criminology", "criminal justice"), "JOUR": ("journalism",), "BCHM": ("biochem", "biochemistry"),
    "NEUR": ("neuroscience", "neuro"), "SPAN": ("spanish",), "FREN": ("french",), "GERS": ("german",), "CHIN": ("chinese",),
    "JAPN": ("japanese",), "KORA": ("korean",), "ARAB": ("arabic",), "LING": ("linguistics",), "THET": ("theatre", "theater"),
    "DANC": ("dance",), "MUSC": ("music",), "ARTH": ("art history",), "ARTT": ("studio art",), "ENEE": ("electrical engineering",),
    "ENME": ("mechanical engineering",), "ENAE": ("aerospace engineering", "aero"), "BIOE": ("bioengineering",),
    "ANSC": ("animal science",), "NFSC": ("nutrition", "food science"), "HESP": ("hearing and speech",), "PLCY": ("public policy",),
}


def bare_course_numbers(question: str) -> list[str]:
    """Course numbers written without a department, in order ("take 250 or MATH240" -> ["250"])."""
    rest = COURSE_ID_PATTERN.sub(" ", question)
    return list(dict.fromkeys(m.group(1).upper() for m in _BARE_NUMBER.finditer(rest)))


def _ids(text: str) -> set[tuple[str, str]]:
    return {(d.upper(), n.upper()) for d, n in COURSE_ID_PATTERN.findall(text)}


def guessed_numbers(question: str, rewritten: str, history: Iterable[str] = ()) -> list[str]:
    """Bare course numbers in the question whose department nobody gave. Many departments share a
    number, so "can I take 250?" must not quietly become CMSC250.

    A department counts as given if the question names it ("CMSC330 or 351", "cs 250"), or if
    the conversation already named that exact course."""
    said = {pair for text in history for pair in _ids(text)}
    named = {d for d, _ in _ids(question)}
    words = " " + re.sub(r"[^a-z]+", " ", question.lower()) + " "
    named |= {d for d, names in _SUBJECT_WORDS.items() if any(f" {w} " in words for w in names)}
    out = []
    for n in bare_course_numbers(question):
        depts = {d for d, num in _ids(rewritten) if num == n}
        if not depts or not all(d in named or (d, n) in said for d in depts):
            out.append(n)
    return out


def _norm(text: str) -> str:
    """Lowercase, turn punctuation/hyphens into spaces, drop simple plural 's'.

    Padded with spaces so phrase matching respects word boundaries.
    """
    words = re.sub(r"[^a-z0-9]+", " ", text.lower()).split()
    words = [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words]
    return " " + " ".join(words) + " "


def _has_any(t: str, phrases: Iterable[str]) -> bool:
    return any(f" {_norm(p).strip()} " in t for p in phrases)


def is_requirement_question(text: str, has_course_ids: bool = False) -> bool:
    """Does `text` ask about degree/program requirements (not just one course's prereqs)?"""
    t = _norm(text)
    if _has_any(t, _STRONG_REQ_TERMS):
        return True
    return not has_course_ids and _has_any(t, _WEAK_REQ_TERMS)


def _code_aliases(name: str) -> list[str]:
    """Gen Ed codes in the official name: "(FSAW)" -> FSAW, "(DVUP/DVCC)" -> DVUP, DVCC."""
    return [code for m in _CODE_IN_PARENS.finditer(name) for code in m.group(1).split("/")]


class RequirementMatcher:
    def __init__(
        self,
        names: Mapping[str, str],
        aliases: Mapping[str, Iterable[str]] = REQUIREMENT_ALIASES,
        programs: Optional[Mapping[str, str]] = None,
        program_aliases: Mapping[str, Iterable[str]] = PROGRAM_ALIASES,
    ):
        """`names` maps requirement_id -> official name (from Pod 2's data).
        `programs` maps requirement_id -> program key (Requirement.program, or its
        category when program is None). Without it, program phrases and
        profile programs match nothing."""
        self._program_of: dict[str, str] = {rid: g for rid, g in (programs or {}).items()
                                            if rid in names}
        self._by_program: dict[str, list[str]] = {}
        for rid in names:   # Pod 2's file order, so a program's requirements stay in order
            g = self._program_of.get(rid)
            if g:
                self._by_program.setdefault(g, []).append(rid)

        # phrase -> (requirement IDs, is_program_phrase)
        phrases: dict[str, tuple[list[str], bool]] = {}

        def add(phrase: str, rids: Iterable[str], is_program: bool) -> None:
            key = _norm(phrase).strip()
            if not key or (key in phrases and phrases[key][1] and not is_program):
                phrases.pop(key, None)   # a requirement's own phrase beats a program's
            if not key or (key in phrases and not phrases[key][1] and is_program):
                return
            ids = phrases.setdefault(key, ([], is_program))[0]
            ids.extend(r for r in rids if r not in ids)

        # Requirement phrases first, so they win over program phrases.
        for rid, name in names.items():
            for p in (name, rid, *aliases.get(rid, ()), *_code_aliases(name)):
                add(p, [rid], is_program=False)
        for g, rids in self._by_program.items():
            extra = list(program_aliases.get(g, ()))
            if g.startswith("Scholars-"):
                label = names[rids[0]].split(":", 1)[0]   # "Data Justice: curriculum"
                extra += [f"{label} scholars", f"{label} scholar", f"scholars {label}"]
            for p in extra:
                add(p, rids, is_program=True)
        self._phrases = [(k, ids, flag) for k, (ids, flag) in phrases.items()]

    @classmethod
    def from_dir(cls, data_dir: Path = REQ_DATA_DIR) -> "RequirementMatcher":
        """Build from every *.json under pod2_requirements/data (each a list of
        requirements), including subfolders."""
        names: dict[str, str] = {}
        programs: dict[str, str] = {}
        for path in sorted(Path(data_dir).rglob("*.json")):
            for rec in json.loads(path.read_text(encoding="utf-8")):
                rid = rec["requirement_id"]
                names[rid] = rec["name"]
                group = rec.get("program") or rec.get("category")
                if group:
                    programs[rid] = group
        return cls(names, programs=programs)

    def match(self, text: str, mine: Iterable[str] = ()) -> list[str]:
        """Requirement IDs mentioned in `text`, in order of appearance, deduped.

        A phrase inside a longer matched phrase is dropped ("humanities" inside
        "honors humanities"). A program phrase ("ml track") expands to all of that
        program's requirements, unless the text also names one of them specifically.
        `mine` is the student's programs: "economics major" is the B.A. and the B.S., and they mean their own."""
        t, mine = _norm(text), set(mine)
        hits = []   # (start, end, ids, is_program)
        for phrase, ids, is_program in self._phrases:
            needle = f" {phrase} "
            i = t.find(needle)
            while i >= 0:
                hits.append((i, i + len(needle), ids, is_program))
                i = t.find(needle, i + 1)
        hits = [h for h in hits
                if not any(o[0] <= h[0] and h[1] <= o[1] and (o[1] - o[0]) > (h[1] - h[0])
                           for o in hits)]

        # A requirement phrase shared by several programs ("upper level requirement") is
        # narrowed to the programs the text names ("general track"), if it names any.
        named = {self._program_of.get(ids[0]) for _, _, ids, is_program in hits if is_program}
        narrowed = []
        for s, e, ids, is_program in hits:
            keep = [r for r in ids if self._program_of.get(r) in (mine if is_program else named)]
            ids = keep or ids
            narrowed.append((s, e, ids, is_program))
        hits = narrowed

        specific_programs = {self._program_of.get(rid)
                             for _, _, ids, is_program in hits if not is_program for rid in ids}
        specific_programs |= {PROGRAM_PARENTS[p] for p in specific_programs if p in PROGRAM_PARENTS}
        seen: dict[str, None] = {}
        for _, _, ids, is_program in sorted(hits, key=lambda h: (h[0], h[1])):
            if is_program and self._program_of.get(ids[0]) in specific_programs:
                continue
            for rid in ids:
                seen.setdefault(rid, None)
        return list(seen)

    def program_of(self, requirement_id: str) -> Optional[str]:
        return self._program_of.get(requirement_id)

    def program_requirements(self, programs: Iterable[str]) -> list[str]:
        """Every requirement ID for the given profile.programs ("CS-major", "UH"...),
        in program order. Unknown programs are skipped."""
        lookup = {g.lower(): g for g in self._by_program}
        seen: dict[str, None] = {}
        for p in programs:
            key = PROFILE_PROGRAM_ALIASES.get(p.strip().lower(), p.strip()).lower()
            for rid in self._by_program.get(lookup.get(key, ""), ()):
                seen.setdefault(rid, None)
        return list(seen)


def programs_named(requirement_ids: Iterable[str], matcher: RequirementMatcher) -> list[str]:
    """The different programs these requirements belong to, in order."""
    return list(dict.fromkeys(p for r in requirement_ids if (p := matcher.program_of(r))))


def _majors_in(query: str) -> list[str]:
    """Majors named without the word next to them: "degree requirements for psychology", "declare psychology as a major".
    Not "what math do I need for my major", which is about the student's own."""
    t = _norm(query)
    if " my " in t or " minor " in t or " minoring " in t or not _has_any(t, (*_STRONG_REQ_TERMS, "bachelor", "declare")):
        return []
    best, out = 0, []
    for words, program in MAJOR_NAMES:
        w = _norm(words).strip()
        if len(w) < best:
            break
        if re.search(rf" (?:for|in|of|declare|declaring|study|studying) (?:a |an |the )?{re.escape(w)} ", t):
            best = len(w)
            out.append(program)
    return list(dict.fromkeys(out))


def missing_minor(query: str) -> Optional[str]:
    """The subject of a minor nobody offers ("chemistry minor"), so the answer isn't the Chemistry major's rules.
    Call it once nothing else in the question matched: real minors match by name."""
    t = _norm(query)
    for words, _ in MAJOR_NAMES:
        w = re.escape(_norm(words).strip())
        if re.search(rf" {w} (?:minor|minoring) | (?:minor|minoring) (?:in|for) (?:a |the )?{w} ", t):
            return words
    return None


def extract_ids(
    query: str,
    matcher: RequirementMatcher,
    programs: Iterable[str] = (),
) -> tuple[list[str], list[str]]:
    """(course_ids, requirement_ids) for the fetchers. Build `matcher` once at startup.

    `programs` is profile.programs. When the query names no requirement but is a
    requirement question ("what do I still need for my track?"), the requirements of
    the student's programs are returned instead."""
    course_ids = extract_course_ids(query)
    programs = list(programs)
    requirement_ids = matcher.match(query, programs)
    if not requirement_ids and (majors := _majors_in(query)):
        requirement_ids = matcher.program_requirements([m for m in majors if m in programs] or majors)
    if not requirement_ids and programs and is_requirement_question(query, bool(course_ids)):
        t = _norm(query)
        if " track " in t and not _has_any(t, ("major", "degree", "graduate", "graduation")):
            # "my track" means the track alone, not the whole CS major
            tracks = [p for p in programs if p in PROGRAM_PARENTS]
            programs = tracks or programs
        minors = [p for p in programs if p.endswith("-minor")]
        if " minor " in t and minors and not _has_any(t, ("major", "degree")):
            programs = minors                 # "what do I still need for my minor?"
        requirement_ids = matcher.program_requirements(programs)
    return course_ids, requirement_ids
