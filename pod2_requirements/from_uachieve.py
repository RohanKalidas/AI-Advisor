"""Turn uAchieve what-if audits (saved as HTML) into Requirement records for every major and minor.

    python -m pod2_requirements.from_uachieve <folder of audits> [<folder from another student> ...]

An audit is the registrar's own reading of a degree, so it gives exact counts and course lists. It writes:
  * pod2_requirements/data/uachieve/<college>/<code>.json   the rules, one file per program
  * pod2_requirements/programs.json                         audit program code -> program, for the audit parser
  * pod2_requirements/review/every_major.md                 what a person still has to check, by major

What an audit can't show: once the student who ran it has met a requirement, uAchieve hides the other
courses that would have counted. Those places keep the course known to count plus a "text" rule saying the
list is incomplete, and are listed in the review file. Pass a second folder, run by a student with fewer
credits, and the fuller of the two lists is used. FIXES in uachieve_fixes.json fills others from the catalog.

Never commit audits: they list the courses a student took. Only the rules are written here. Every record is
verified=False until a second person has checked it. Needs beautifulsoup4.
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from pod1_data_graph.apply_trees import new_numbers

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "pod2_requirements" / "data" / "uachieve"
PROGRAMS = ROOT / "pod2_requirements" / "programs.json"
REVIEW = ROOT / "pod2_requirements" / "review" / "every_major.md"
FIXES = json.loads((ROOT / "pod2_requirements" / "uachieve_fixes.json").read_text(encoding="utf-8"))
SOURCE = "https://uachieve.umd.edu/"

COURSE = re.compile(r"^[A-Z]{4}\d{3}[A-Z]{0,2}$")
MINOR = re.compile(r"(?:Minor|Cert)", re.I)
HIDDEN = "Other courses may count here too, but the audit this came from didn't list them. Check your own audit."
# Introductory courses worth planning when an audit only shows that they count.
EVERYDAY = {"MATH140", "MATH141", "CHEM131", "CHEM132", "CMSC131", "STAT100"}
GRADE = re.compile(r"(?:minimum grade of|grades? of(?: at least)?(?: an?)?|earn(?: an?)?|with an?)\s+([A-D][+-]?)(?![A-Za-z])"
                   r"|(?<![A-Za-z])([A-D][+-]?)\s+or\s+(?:higher|higer|better|above)", re.I)
# Totals, and benchmarks (checkpoints on the way through a major), look at courses other requirements already use.
TOTALS = re.compile(r"credit (?:requirement|check)|\d+ credit req|course check|lab count|(?:seven|eight) 400 level|verification|"
                    r"upper-level credit|smith school of business req|required credits|benchmark", re.I)
# Words that mean a list has a condition the list itself doesn't express.
CONDITION = re.compile(r"at least (?!\d+ of)|minimum of|no more than|maximum|only \d|only one|different|may not|cannot|must include|"
                       r"not being used|of which|restricted|permission|in one |single ", re.I)
# Fixed sequences, where a course already taken has no alternative worth warning about.
SEQUENCE = re.compile(r"^A-(?:EN\w\w|BIOE|CHBE|CMPE|ESIOT|PHYS|CHEM)-.*(?:MATH|PHYS|SUPP|UNIV)")
OPEN_ENDED = re.compile(r"elective|remainder|approved|additional|choice|advisor|advanced|concentration", re.I)


# ---------------------------------------------------------------- reading the page

def _text(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ")).strip() if el else ""


def _num(el, name) -> float:
    try:
        return float(el.get(name) or 0)
    except ValueError:
        return 0


def _expired(label: str, year: int) -> bool:
    """"338V(THROUGH Wi24)" and "398M(Fa20)" no longer count for a new student."""
    m = re.search(r"\((THROUGH )?[A-Z][a-z]?\d?(\d\d)( OR AFTER)?\)", label)
    return bool(m and not m[3] and int(m[2]) < year % 100)


def _tokens(cell, year):
    """A course list as tokens: ("course", id or pattern, required, note), ("op", x) or ("label", text)."""
    from bs4 import NavigableString
    out = []

    def words(s):
        s = re.sub(r"\s+", " ", s)
        for part in re.split(r"(\(AND\)|\(OR\)|&|,|\bOR\b|\bTO\b)", s):
            part = part.strip(" ()*.")
            if part in ("AND", "OR", "&", ",", "TO"):
                out.append(("op", part))
            elif part:
                out.append(("label", part))

    def walk(node):
        for ch in node.children:
            if isinstance(ch, NavigableString):
                s = str(ch)
                s = s.replace("(AND)", "\x01").replace("(OR)", "\x02")
                for part in re.split(r"([\x01\x02])", s):
                    if part == "\x01":
                        out.append(("op", "(AND)"))
                    elif part == "\x02":
                        out.append(("op", "(OR)"))
                    else:
                        words(part)
            elif "course" in (ch.get("class") or []):
                dept, num, label = ch.get("department", ""), ch.get("number", ""), _text(ch)
                dept = FIXES["typos"].get(dept, dept)
                if not re.fullmatch(r"[A-Z]{4}", dept) or not re.fullmatch(r"[\d*]{3}[A-Z*]{0,2}", num):
                    out.append(("unknown", label))
                    continue
                extra = re.sub(rf"^(?:{dept}\s*)?[\d*x]*\s*", "", label)
                if "*" in num:
                    if re.search(r"restricted|perspective|\[|regional", extra, re.I):
                        out.append(("unknown", label))
                        continue
                    num = num[:3] + ("+" if num[:3].isdigit() else "")
                elif re.search(r"(?:any|all) versions?", extra):
                    out.append(("course", dept + num + "+", False))
                    continue
                if _expired(label, year):
                    out.append(("gone", label))
                else:
                    out.append(("course", dept + num, "(R)" in label))
            else:
                if ch.name == "tr":
                    out.append(("row", ""))
                walk(ch)
    walk(cell)
    return out


# ---------------------------------------------------------------- course list -> atoms

def _course(cid, grade):
    return {"kind": "course", "course_id": cid, **({"min_grade": grade} if grade else {})}


def _is_pattern(cid):
    return not COURSE.match(cid)


def _pool(ids, grade, n=None, credits=None, exclude=()):
    node = {"kind": "pool"}
    include = list(dict.fromkeys(i for i in ids if not _is_pattern(i)))
    patterns = list(dict.fromkeys(i for i in ids if _is_pattern(i)))
    if patterns:
        node["patterns"] = patterns
    if include:
        node["include"] = include
    if exclude:
        node["exclude"] = sorted(set(exclude))
    node.update({"n": int(n)} if n else {"credits": credits})
    if grade:
        node["min_grade"] = grade
    return node


def _group(kind, children, **extra):
    """all_of / any_of, without wrapping a single child or repeating one."""
    unique = []
    for ch in children:
        if ch not in unique:
            unique.append(ch)
    if len(unique) == 1 and not extra:
        return unique[0]
    return {"kind": kind, **extra, "children": unique}


def _leaf(cid, grade):
    return _pool([cid], grade, n=1) if _is_pattern(cid) else _course(cid, grade)


def parse_list(tokens, grade):
    """Split a list into the things that each count once. Returns (atoms, required atoms, labels, unread).

    "," or a space separates; OR joins alternatives; & joins courses taken together; (AND) and (OR) bind
    looser than those, so "180 OR 161 (AND) 160" is (180 or 161) and 160."""
    items, labels, unread, cur = [], [], [], []

    def flush():
        nonlocal cur
        while cur and cur[-1][0] == "op":
            cur.pop()
        if cur:
            items.append(cur)
        cur = []

    for tok in tokens:
        kind = tok[0]
        if kind == "row":
            continue
        if kind == "op":
            if tok[1] == ",":
                flush()
            elif cur and cur[-1][0] == "course":
                cur.append(tok)
        elif kind == "course":
            if cur and cur[-1][0] == "course":
                flush()                              # a space between courses: the next department
            cur.append(tok)
        elif kind == "label":
            if not re.fullmatch(r"or|and|:|-|\d", tok[1], re.I):
                if not (cur and cur[-1][0] == "op"):
                    flush()
                labels.append((len(items), tok[1]))
        elif kind == "unknown":
            flush()
            unread.append(tok[1])
        # "gone": an expired course. Its operator is dropped by flush() or by the next course below.
        elif kind == "gone" and cur and cur[-1][0] == "op":
            cur.pop()
    flush()

    def split(seq, op):
        out, part = [], []
        for t in seq:
            if t == ("op", op):
                out.append(part)
                part = []
            else:
                part.append(t)
        return [p for p in out + [part] if p]

    def tight(seq):                                  # OR, &, TO
        alts = []
        for alt in split(seq, "OR"):
            ids = []
            for piece in split(alt, "&"):
                ends = [t[1] for t in piece if t[0] == "course"]
                ids.append(f"{ends[0][:7]}-{ends[-1][4:7]}" if len(ends) > 1 else ends[0])
            alts.append(_group("all_of", [_leaf(c, grade) for c in ids]))
        return _group("any_of", alts)

    atoms, required = [], []
    for seq in items:
        node = _group("any_of", [_group("all_of", [tight(p) for p in split(o, "(AND)")]) for o in split(seq, "(OR)")])
        if node not in atoms:
            atoms.append(node)
        if any(t[0] == "course" and t[2] for t in seq):
            required.append(node)
    return atoms, required, labels, unread


def _flat(atoms):
    """Course ids of a list with no sets in it, or None. "A or B" counts as two entries."""
    ids = []
    for a in atoms:
        if a["kind"] == "course":
            ids.append(a["course_id"])
        elif a["kind"] == "pool":
            ids += a.get("patterns", []) + a.get("include", [])
        elif a["kind"] == "any_of":
            inner = _flat([c for c in a["children"] if c["kind"] != "text"])
            if inner is None:
                return None
            ids += inner
        else:
            return None
    return ids


def choose(atoms, required, n, credits, grade, exclude, credits_of):
    """The rule for "n of these" or "this many credits of these". Returns (rule, problem or None)."""
    problem = None
    if n:
        rest = [a for a in atoms if a not in required]
        left = n - len(required)
        if required and left > 0 and rest:
            node, problem = choose(rest, [], left, None, grade, exclude, credits_of)
            return _group("all_of", required + [node]), problem
        only_wild = all(a["kind"] == "pool" and a.get("patterns") and not a.get("include") for a in atoms)
        if n == len(atoms) and not (n > 1 and only_wild):        # two of "ECON 3xx, 4xx" is any two, not one of each
            return _group("all_of", atoms), None
        if n == len(atoms):
            return _pool(_flat(atoms), grade, n=n, exclude=exclude), None
        if n < len(atoms):
            if n == 1:
                flat = _flat(atoms)
                return (_pool(flat, grade, n=1, exclude=exclude) if flat and (len(flat) > 6 or any(map(_is_pattern, flat)))
                        else _group("any_of", atoms)), None
            flat = _flat(atoms)
            if flat is not None and (len(flat) == len(atoms) or any(map(_is_pattern, flat))):
                return _pool(flat, grade, n=n, exclude=exclude), None
            return {"kind": "n_of", "n": int(n), "children": atoms}, None
        flat = _flat(atoms)
        if flat and any(map(_is_pattern, flat)):     # "two courses from ARTH 3xx"
            return _pool(flat, grade, n=n, exclude=exclude), None
        return _group("all_of", atoms), f"asks for {n:g} but lists {len(atoms)}"
    flat = _flat(atoms)
    if flat is None:
        total = sum(credits_of(a) for a in atoms)
        if total <= credits:
            return _group("all_of", atoms), None
        ids = sorted({c for a in atoms for c in _ids(a)})
        return _pool(ids, grade, credits=credits, exclude=exclude), "has course sets inside a credit total"
    if not any(map(_is_pattern, flat)) and sum(credits_of(a) for a in atoms) <= credits:
        return _group("all_of", atoms), None         # every listed course is needed to reach the credits
    return _pool(flat, grade, credits=credits, exclude=exclude), None


def _ids(node):
    if node["kind"] == "course":
        return [node["course_id"]]
    return node.get("include", []) + node.get("patterns", []) + [c for ch in node.get("children", []) for c in _ids(ch)]


# ---------------------------------------------------------------- titles

def named_in(title):
    """Courses a title names: "MATH120, 136 or 140 with a C-" -> MATH120, MATH136, MATH140."""
    out, dept = [], None
    title = re.sub(r"\b[A-Z]{4}\s?\d{3}\+", "", title)          # "CHEM400+" is any upper level course, not CHEM400
    title = re.sub(r"\b([A-Z]{4})?\s?\d{3}\s?-\s?\d{3}\b", lambda m: m[1] or "", title)     # "JOUR321-389" is a range
    for m in re.finditer(r"\b([A-Z]{4})\s?(\d{3}[A-Z]?)\b|(?<![\d.-])(\d{3}[A-Z]?)\b(?![\s-]*(?:level|credit))", re.sub(r"\d{3}(?=[\s-]*[Ll]evel)", "level", title)):
        if m[1]:
            dept = m[1]
            out.append(dept + m[2])
        elif dept and re.search(r"(?:,|or|and|&|/)\s*$", m.string[:m.start()]):
            out.append(dept + m[3])
    return list(dict.fromkeys(out))


def _grade_in(*texts):
    for t in texts:
        m = GRADE.search(t or "")
        if m:
            return (m[1] or m[2]).upper()
    return None


def _no_grade(title):
    return re.sub(r"(?:must be )?(?:completed )?with (?:an? )?(?:grade of )?[A-D][+-]? or (?:higher|better)", "", title, flags=re.I)


def _excluded(title):
    title = re.sub(r"\b[A-Z]{4}(?=\d)", lambda m: FIXES["typos"].get(m[0], m[0]), title)
    m = re.search(r"\b(?:excluding|except|cannot include|not include|restricted:?)\b(.*)", title, re.I)
    if not m:
        return []
    ids = named_in(m[1])
    for a, b in re.findall(r"(\d{3})-(\d{3})", m[1]):            # "480-484"
        dept = next((i[:4] for i in ids), None)
        ids += [f"{dept}{n}" for n in range(int(a), int(b) + 1)] if dept else []
    return ids


# ---------------------------------------------------------------- one audit

class Audit:
    def __init__(self, html, catalog):
        from bs4 import BeautifulSoup
        self.page = BeautifulSoup(html, "html.parser")
        self.catalog = catalog
        root = self.page.select_one("#audit")
        self.code = root["dprog"].strip()
        self.term = int(root["catlyt"])
        self.gaps = []                               # (requirement title, what is missing)
        meta = re.match(r"\s*<!-- (\{.*?\}) -->", html)
        self.meta = json.loads(meta[1]) if meta else {}

    def credits_of(self, node):
        """Fewest credits a node can add, from the catalog (3 when a course isn't in it)."""
        if node["kind"] == "course":
            return self.catalog.get(node["course_id"], 3)
        each = [self.credits_of(c) for c in node.get("children", [])]
        return sum(each) if node["kind"] == "all_of" else (min(each) if each else 3)

    # -- a sub-requirement ("2) Physics: 3 courses from ...")
    def sub(self, el, req_title):
        title = _text(el.select_one(".subreqTitle"))
        pseudo = el.get("pseudo") or ""
        n, credits = _num(el, "rqdsubreq"), _num(el, "rqdhours")
        status = next((c[7:] for s in el.select(".status") for c in s.get("class", []) if c.startswith("Status_")), "")
        grade = _grade_in(title, req_title)
        label = re.sub(r"\s+", " ", re.sub(r"^\d+\)\s*", "", title)).strip(" :")
        fix = FIXES["lists"].get(f"{pseudo}@{self.code}") or FIXES["lists"].get(pseudo)
        info = {"label": label, "required": bool(n or credits) and status != "NONE" and "OPTIONAL" not in title,
                "credits": credits, "n": n, "gap": None, "atoms": [], "shown": True, "all": False}
        taken = []
        for c in el.select(".takenCourse .course"):
            cid = re.sub(r"\s+", "", _text(c))
            if COURSE.match(cid) and not cid.startswith("HNUH"):
                taken.append(cid[:-1] if re.fullmatch(r"[A-Z]{4}\d{3}H", cid) else cid)
        taken = list(dict.fromkeys(taken))

        if fix:
            info["rule"] = _with_grade(fix["rule"], grade)
            info["label"] = fix.get("label", label)
            info["gap"] = fix.get("gap")
            return info
        cell = el.select_one(".selectcourses .fromcourselist")
        tokens = _tokens(cell, self.term // 100) if cell else []
        atoms, required, labels, unread = parse_list(tokens, grade)
        exclude = [i for i in _excluded(title)]
        for x in el.select(".notcourses .course"):
            cid = x.get("department", "") + x.get("number", "")
            if COURSE.match(cid):
                exclude.append(cid)
        anywhere = any(t[0] == "unknown" or "****" in str(t) for t in tokens)
        if not atoms:
            info["shown"] = False
            info["rule"], info["gap"] = self.hidden(title, taken, n, credits, status, grade, anywhere, pseudo)
            return info

        # Courses already taken drop off the list, so put them back, unless a wildcard covers them.
        have = [t for t in taken if not any(_covers(i, t) for a in atoms for i in _ids(a))]
        need = re.search(r"([\d.]+) (?:SETS?|COURSES?)", _text(el.select_one(".subreqNeeds")))
        if have and n:
            used = n - float(need[1]) if need else (n if status in ("OK", "IP") else n - len(atoms))
            swaps = FIXES["courses"].get(self.code, {})
            sets = [have] if used == 1 and len(have) > 1 else [[c] for c in have]   # CHEM131 with its lab is one set
            known = [_group("all_of", [_course(c, grade) for c in s]) for s in sets] if used > 0 else []
            certain = n == 1 or pseudo in FIXES["certain"] or SEQUENCE.match(pseudo) or set(have) <= set(named_in(title))
            if set(have) <= set(FIXES["twins"]["always"]):
                known, sets, certain = [_group("all_of", [self.twin(c, grade) for c in s]) for s in sets] if used > 0 else [], [], True
                info["gap"] = self.same_credit(have)
            elif certain and pseudo in FIXES["certain"]:
                known = [_group("all_of", [self.twin(c, grade) for c in s]) for s in sets] if used > 0 else []
            if not certain and n >= len(known) + len(atoms):       # they'd read as required, and they're only one choice
                known = [_group("any_of", [k, {"kind": "text", "text": HIDDEN}]) for k in known]
            if sets:
                known = [_group("any_of", [_course(c, grade) for c in swaps[s[0]] + s]) if s[0] in swaps else k
                         for k, s in zip(known, sets)]
            atoms = known + atoms
            if n > 1 and not certain:
                info["gap"] = f"courses that can replace {', '.join(have)} aren't shown"
        elif have and status != "NONE":
            atoms = [_course(c, grade) for c in have] + atoms
        rows = [t for _, t in labels]
        if any(re.match(r"SEQUENCE", t) for t in rows):
            groups, bounds = [], [i for i, t in labels] + [len(atoms)]
            for a, b in zip(bounds, bounds[1:]):
                groups.append(_group("all_of", atoms[a:b]))
            info["rule"] = _group("any_of", groups)
            return info
        if not n and not credits:
            info["rule"] = None
            info["atoms"] = atoms
            return info
        rule, problem = choose(atoms, required, n, credits, grade, exclude, self.credits_of)
        notes = []
        if unread:
            notes.append("Also accepted: " + "; ".join(unread))
            problem = problem or "part of the list isn't a course number"
        plain = _no_grade(title)
        checked = plain if not exclude else re.sub(r"\b(?:excluding|except)\b.*", "", plain)
        if CONDITION.search(checked):
            notes.append(title)
            info["gap"] = info["gap"] or f'check this condition: "{title[:160]}"'
        if problem:
            info["gap"] = problem
        short = self.short_of(rule, n, credits)
        if short and not notes:
            notes.append(short)
            info["gap"] = info["gap"] or f'check this: "{short}"'
        info["rule"] = _group("all_of", [rule] + [{"kind": "text", "text": t} for t in notes])
        info["atoms"], info["all"] = atoms, rule["kind"] != "pool"
        return info

    def least(self, node):
        """(fewest courses, fewest credits) that meet a rule."""
        if node["kind"] == "course":
            return 1, self.credits_of(node)
        if node["kind"] == "pool":
            return (node["n"], 3 * node["n"]) if "n" in node else (node["credits"] / 3, node["credits"])
        each = sorted(self.least(c) for c in node.get("children", []) if c["kind"] != "text")
        if node["kind"] != "all_of":
            each = each[:node.get("n", 1)]
        return sum(c for c, _ in each), sum(c for _, c in each)

    def short_of(self, rule, n, credits):
        """The audit asks for more than its whole list adds up to: a course taken several times (MUSC099, 6 times),
        or more chosen with an advisor. Say so, rather than let the rule look complete."""
        courses, total = self.least(rule)
        if n and courses < n:
            if rule["kind"] == "course":
                return f"Take {rule['course_id']} {n:g} times."
            return f"{n:g} courses in all. Some of these are taken more than once, or others are chosen with an advisor."
        if credits and not n and total < credits - 1:
            return f"{credits:g} credits in all. Some of these are taken more than once, or others are chosen with an advisor."
        return None

    def twin(self, cid, grade):
        """A course or any other course UMD treats as the same credit: CHEM131, CHEM135 or CHEM146."""
        return _group("any_of", [_course(c, grade) for c in [cid] + FIXES["twins"]["same"].get(cid, [])])

    def same_credit(self, taken):
        pairs = [f"{c} ({', '.join(FIXES['twins']['same'][c])})" for c in taken if FIXES["twins"]["same"].get(c)]
        return f"assumes UMD's same-credit courses count too: {'; '.join(pairs)}" if pairs else None

    def hidden(self, title, taken, n, credits, status, grade, anywhere, pseudo=""):
        """A requirement whose list isn't on the audit. Returns (rule, gap)."""
        amount = f"{n:g} course{'s' if n != 1 else ''}" if n else f"{credits:g} credits"
        wording = {"kind": "text", "text": f"{title} ({amount})" if title else f"{amount}, chosen with an advisor"}
        plain = _no_grade(title)                     # wording and grade use the full title
        names = named_in(re.sub(r"\b(?:excluding|except)\b.*", "", plain))
        joined_by_or = bool(re.search(r"\bor\b|one of|/", re.sub(r"or (?:higher|higer|better)", "", plain), re.I))
        depts = re.fullmatch(r"(?:Select |Complete )?\d+ credits?(?: of| in)? ([A-Z]{4}(?: or [A-Z]{4})*)(?: courses)?", title)
        if depts and credits:                        # "3 credits of ANSC or LARC or PLSC", "Select 18 credits in LATN courses"
            return _pool([d + "***" for d in depts[1].split(" or ")], grade, credits=credits), None
        if names and (n == 1 or 0 < credits <= 4) and joined_by_or and not re.search(r"\bplus\b|&|\bhigher\b", plain):
            if len(names) > 1:
                return _group("any_of", [_course(c, grade) for c in names]), None
        if names and set(names) == set(taken) and not joined_by_or:
            return _group("all_of", [_course(c, grade) for c in names]), None
        if names and not taken and not CONDITION.search(title):
            if n == len(names) or (credits and not n):
                return _group("all_of", [_course(c, grade) for c in names]), None
            if n < len(names):
                return _pool(names, grade, n=n), None
        if status not in ("OK", "IP", "") or not taken or anywhere or OPEN_ENDED.search(title) or credits >= 9:
            return wording, f'no course list: "{(title or amount)[:140]}"'
        if set(taken) <= set(FIXES["twins"]["always"]) or pseudo in FIXES["certain"]:
            return _group("all_of", [self.twin(c, grade) for c in taken]), self.same_credit(taken)
        if not set(taken) <= EVERYDAY or (taken == ["MATH141"] and not re.search(r"calculus ii\b", title, re.I)):
            # STAT400 counts for Communication, but planning it would drag in two calculus courses.
            wording["text"] += f". {' and '.join(taken)} would count, but the audit didn't list the other choices."
            return wording, f"{' + '.join(taken)} counts, but the usual choices are hidden"
        known = _group("all_of", [_course(c, grade) for c in taken])
        options = [_course(c, grade) for c in names if c not in taken] if n == 1 or joined_by_or else []
        return (_group("any_of", options + [known, {"kind": "text", "text": HIDDEN}]),
                f"only {' + '.join(taken)} is known to count; the other choices are hidden")

    # -- a requirement ("Basic Sciences")
    def requirement(self, el):
        title = _text(el.select_one(".reqTitle")).strip(" :>")
        # "Psychology major requirements" is how students ask for all of them, so no single one is called that.
        title = re.sub(r"\bMajor (?:Core )?Requirements?\b", "Major Courses", title)
        name = el["rname"]
        count, hours = _num(el, "rqdsubreq"), _num(el, "rqdhours")
        gpa = re.search(r"GPA", name)
        if gpa:
            return None
        if name in FIXES["requirements"]:
            fix = FIXES["requirements"][name]
            return self.record(name, title, fix["rule"], gap=fix.get("gap"))
        if name in FIXES["text_only"]:
            self.gaps.append((title, FIXES["text_only"][name]))
            return self.record(name, title, {"kind": "text", "text": FIXES["text_only"][name]})
        groups, optional, previous, names = [], [], None, set()
        for q in el.select(".subrequirement"):
            info = self.sub(q, title)
            if not q.get("pseudo") and not info["atoms"] and not info["n"] and not info["credits"]:
                continue                             # a heading
            alternative = _text(q.select_one(".subreqNumber")).startswith("OR")
            if alternative and previous:
                if previous not in groups:           # uAchieve marks the unused alternative as not needed
                    optional.remove(previous[0])
                    groups.append(previous)
                previous.append(info)
                continue
            previous = [info]
            if info["required"]:
                groups.append(previous)
                names.add(q.get("pseudo"))
            else:
                optional.append(info)
        if hours and not (count and groups):         # one credit total over every list
            atoms = [a for i in [g[0] for g in groups] + optional for a in i["atoms"]]
            if not atoms:
                return self.record(name, title, {"kind": "text", "text": f"{title} ({hours:g} credits)"}, gap="no course list")
            caps = [i["label"] for i in optional if i["label"]]
            flat = [c for a in atoms for c in _ids(a)]
            return self.record(name, title, _pool(flat, _grade_in(title), credits=hours),
                               gap="check for limits on each list: " + "; ".join(caps) if len(caps) > 1 else None)
        if not groups:
            words = "; ".join(filter(None, [title] + [i["label"] for i in optional]))
            if not words:
                return None
            return self.record(name, title, {"kind": "text", "text": words}, gap="no rule on the audit, only text")
        nodes = []
        for g in groups:
            usable = [i for i in g if i["shown"] or i["rule"]["kind"] != "text"] or g[:1]
            for i in usable:
                if i["gap"]:
                    self.gaps.append((title + (f" / {i['label'][:70]}" if i["label"] else ""), i["gap"]))
            options = []
            for i in usable:
                node = dict(i["rule"])
                if i["label"] and len(i["label"]) <= 90:
                    node["label"] = i["label"]
                options.append(node)
            nodes.append(options[0] if len(options) == 1 else {"kind": "any_of", "children": options})
        # "6 courses": 3 named ones and 3 from the other lists. The other lists aren't marked as needed.
        chosen = [i for i in optional + [g[0] for g in groups] if i["atoms"] and (i in optional or not i["all"])]
        rest = None
        if any(i in optional for i in chosen) and not count < len(names):
            pool = [c for i in chosen for a in i["atoms"] for c in _ids(a)]
            total = _num(el, "rqdcount")
            if total:
                left = total - sum(max(i["n"], 1) for g in groups for i in g[:1])
                rest = _pool(pool, _grade_in(title), n=left) if left > 0 else None
            elif hours:
                left = hours - sum(self.credits_of(n) if n["kind"] != "pool" else (n.get("credits") or 3 * n["n"]) for n in nodes)
                rest = _pool(pool, _grade_in(title), credits=left) if left > 0 else None
        if rest:
            rest["label"] = "The rest of the requirement"
            nodes.append(rest)
            rule = {"kind": "all_of", "children": nodes}
            self.gaps.append((title, "check any limits on each list: " + "; ".join(i["label"][:120] for i in optional if i["label"])))
        elif name in FIXES["first_parts"]["pick"]:
            k = FIXES["first_parts"]["pick"][name]
            rule = _group("all_of", [{"kind": "any_of", "children": nodes[:k]}] + nodes[k:])
        elif name in FIXES["first_parts"]["always"]:
            k = FIXES["first_parts"]["always"][name]
            if not nodes[k:]:
                others = nodes[k - 1]                # all of them are required
            else:
                others = {"kind": "n_of", "n": int(count) - k, "children": nodes[k:]} if count - k > 1 \
                    else {"kind": "any_of", "children": nodes[k:]}
            rule = _group("all_of", nodes[:k] + [others])
        elif count and count < len(nodes) and count != len(names):   # two parts can share one uAchieve name
            rule = {"kind": "any_of", "children": nodes} if count == 1 else {"kind": "n_of", "n": int(count), "children": nodes}
            self.gaps.append((title, f"needs {count:g} of {len(nodes)} parts: check that they really are alternatives"))
        else:
            rule = nodes[0] if len(nodes) == 1 else {"kind": "all_of", "children": nodes}
        total = _num(el, "rqdcount")
        extra = []
        if rest:
            pass
        elif hours and not any(i["credits"] == hours for g in groups for i in g):
            extra.append(f"At least {hours:g} credits in total for this requirement.")
        elif total and total > sum(max(i["n"], 1) for g in groups for i in g[:1]):
            extra.append(f"At least {total:g} courses in total for this requirement.")
        if name in FIXES["notes"]:
            extra.append(FIXES["notes"][name])
        cond = re.search(r"at least|minimum of|may not|no more than", re.sub(r"C- or.*?(?:\)|$)", "", title), re.I)
        if cond:
            extra.append(title)
        if extra:
            self.gaps.append((title, "check this total: " + " ".join(extra)[:200]))
            rule = {"kind": "all_of", "children": [rule] + [{"kind": "text", "text": t} for t in extra]}
        return self.record(name, title, rule)

    def record(self, name, title, rule, gap=None):
        if gap:
            self.gaps.append((title, gap))
        return {"rname": name, "title": title, "rule": rule, "overlap": bool(TOTALS.search(title)) or name in FIXES["overlap"]}

    def requirements(self):
        out = []
        for el in self.page.select(".requirement"):
            cats = [c for c in el["class"] if c.startswith("category")]
            name = el.get("rname", "")
            if (cats and cats[0] not in ("category_Major", "category_Minor", "category_Certificate")) or name in FIXES["skip"]:
                if name not in FIXES["also"]:
                    continue
            rec = self.requirement(el)
            if rec and name in FIXES["split"]["names"] and rec["rule"]["kind"] == "all_of":
                for part in rec["rule"]["children"]:
                    out.append({**rec, "title": part.get("label") or part.get("text") or rec["title"], "rule": part})
            elif rec:
                out.append(rec)
        return self.join_tracks(out)

    def join_tracks(self, recs):
        """Tracks sit on the audit as separate requirements ("5 Tracks are listed below - choose one").
        FIXES["tracks"] says which ones are alternatives; they become one any_of requirement."""
        by_name = {r["rname"]: r for r in recs}
        for t in FIXES["tracks"]:
            if not all(any(m in by_name for m in opt) for opt in t["options"]) or self.code in t.get("not", []):
                continue
            nodes = []
            for opt in t["options"]:
                parts = [by_name[m]["rule"] for m in opt]
                label = re.sub(r"\s*\((?:minimum|must|choose).*?\)", "", by_name[opt[0]]["title"], flags=re.I)
                label = re.sub(r"\s*Complete \d+ .*", "", label).strip(" :-")
                nodes.append({"kind": "all_of", "label": label[:90], "children": parts})
            nodes += [{"kind": "text", **x} for x in t.get("extra", [])]
            used = {m for opt in t["options"] for m in opt}
            pick = t.get("n", 1)
            rule = {"kind": "any_of", "children": nodes} if pick == 1 else {"kind": "n_of", "n": pick, "children": nodes}
            at = next(i for i, r in enumerate(recs) if r["rname"] in used)
            joined = {"rname": t["id"], "title": t["title"], "rule": rule, "overlap": t.get("overlap", False)}
            recs = [r for r in recs[:at]] + [joined] + [r for r in recs[at:] if r["rname"] not in used]
        return recs


def _with_grade(rule, grade):
    if not grade:
        return rule
    out = dict(rule)
    if out["kind"] in ("course", "pool"):
        out.setdefault("min_grade", grade)
    if "children" in out:
        out["children"] = [_with_grade(c, grade) for c in out["children"]]
    return out


def _covers(entry, cid):
    if not _is_pattern(entry):
        return entry == cid
    if entry[:4] != cid[:4]:
        return False
    if "-" in entry:
        a, b = entry[4:].split("-")
        return int(a) <= int(cid[4:7]) <= int(b)
    return all(p in ("*", c) for p, c in zip(entry[4:7], cid[4:7]))


# ---------------------------------------------------------------- everything

def _name(title, code):
    """"AREC: Environmental Resource Economics - 0111D" -> "Environmental Resource Economics"."""
    if code in FIXES["names"]:
        return FIXES["names"][code]
    t = re.sub(rf"\s*-\s*{code}$", "", title)
    return re.sub(r"\s+", " ", t.replace(":", " -")).strip()


def only_lettered(catalog):
    """Topics numbers that are only ever scheduled with a letter: HIST208 runs as HIST208A, HIST208B..."""
    lettered = {c[:7] for c in catalog if len(c) > 7 and c[7:] != "H"}
    return lettered - set(catalog)


def _insists_on(rule):
    if rule["kind"] == "course":
        return {rule["course_id"]}
    return {c for ch in rule.get("children", []) for c in _insists_on(ch)} if rule["kind"] == "all_of" else set()


def share_repeats(recs, new=None):
    """Two requirements that both insist on the same course can only be met by sharing it, so the smaller one does.
    TLPL488P and TLPL401 are the same course: `new` has the renamed ones."""
    def needs(r):
        return {i for c in _insists_on(r["rule"]) for i in (new or {}).get(c, [c])}
    for i, a in enumerate(recs):
        for b in recs[i + 1:]:
            if not a["overlap"] and not b["overlap"] and needs(a) & needs(b):
                min(a, b, key=lambda r: len(_insists_on(r["rule"])))["overlap"] = True


def any_letter(rule, lettered):
    """HIST208 on an audit's list means any of its versions, so match them all."""
    if rule["kind"] == "course" and rule["course_id"] in lettered:
        return {"kind": "pool", "patterns": [rule["course_id"] + "+"], "n": 1, **{k: v for k, v in rule.items() if k in ("min_grade", "label")}}
    out = dict(rule)
    if any(c in lettered for c in rule.get("include", [])):
        out["patterns"] = list(dict.fromkeys(rule.get("patterns", []) + [c + "+" for c in rule["include"] if c in lettered]))
        out["include"] = [c for c in rule["include"] if c not in lettered]
        if not out["include"]:
            del out["include"]
    if "children" in rule:
        out["children"] = [any_letter(c, lettered) for c in rule["children"]]
    return out


def _slug(name):
    return re.sub(r"[^A-Za-z0-9]+", "-", name.replace("&", "and").replace("'", "")).strip("-")


def _short(title, rname):
    """"PSYC Methods Requirement (Must earn C- or higher)" -> "Methods Requirement"."""
    t = re.sub(r"\(.*?\)|\[.*?\]|(?:Must|must) earn.*|Complete .*|>|:.*(?=.{60})", " ", title)
    t = re.sub(r"^\s*[A-Z]{4}\b[\s:/-]*", "", t)
    return " ".join(t.split()[:6]) or rname


def _hidden_count(audit):
    return sum("hidden" in g or "aren't shown" in g or "no course list" in g for _, g in audit.gaps)




def up_to_date(rule, new, sets=None, beside=None):
    """Let a course's current number count wherever the audit lists the old one, and add the catalog's stand-ins.
    `beside` is what the same list already names, so nothing is offered twice."""
    sets = sets or {}
    beside = _insists_on(rule) if beside is None else beside
    if rule["kind"] == "course":
        cid = rule["course_id"]
        same = {k: v for k, v in rule.items() if k == "min_grade"}
        extra = [{**same, "kind": "course", "course_id": c} for c in new.get(cid, []) if c not in beside]
        others = [_group("all_of", [{**same, "kind": "course", "course_id": c} for c in ids]) for ids in sets.get(cid, [])]
        plain = {k: v for k, v in rule.items() if k != "label"}
        out = _group("any_of", extra + [plain] + others)     # the current number first: the planner tries it first
        return {**out, **({"label": rule["label"]} if "label" in rule else {})}
    out = dict(rule)
    for key in ("include", "exclude"):
        if rule.get(key):
            extra = [i for c in rule[key] for i in new.get(c, [])]
            if key == "include":
                extra += [i[0] for c in rule[key] for i in sets.get(c, []) if len(i) == 1]
            out[key] = list(dict.fromkeys(rule[key] + extra))
    if "children" in rule:
        beside = {c["course_id"] for c in rule["children"] if c["kind"] == "course"} | set(beside)
        out["children"] = [up_to_date(c, new, sets, beside) for c in rule["children"]]
    return out


def main(folders):
    catalog, courses = {}, []
    for f in (ROOT / "pod1_data_graph" / "data").glob("courses_*_parsed.json"):
        for c in json.loads(f.read_text(encoding="utf-8")):
            catalog[c["course_id"]] = c["credits_min"]
            courses.append(c)
    lettered, new = only_lettered(catalog), new_numbers(courses)
    audits = defaultdict(list)
    for folder in folders:
        for path in sorted(Path(folder).glob("*.html")):
            a = Audit(path.read_text(encoding="utf-8"), catalog)
            a.college = path.name.split("_")[0]
            a.recs = [{**r, "rule": any_letter(r["rule"], lettered)} for r in a.requirements()]
            share_repeats(a.recs, new)
            a.recs = [{**r, "rule": up_to_date(r["rule"], new, FIXES["stand_ins"].get(a.code))} for r in a.recs]
            audits[a.code].append(a)
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.rglob("*.json"):
        old.unlink()
    programs, review, seen = {}, [], {}
    merged = {k: v for k, v in FIXES["same_as"].items() if v in audits}
    for code, versions in sorted(audits.items(), key=lambda kv: (kv[1][0].college, kv[1][0].meta.get("program", ""))):
        a = min(versions, key=_hidden_count)
        name = _name(a.meta.get("program", code), code)
        season = {1: "Spring", 5: "Summer", 8: "Fall"}.get(a.term % 100, "")
        entry = {"name": name, "college": a.college, "catalog": f"{season} {a.term // 100}"}
        if code in FIXES["existing"]:                # CS and Math were written by hand from the catalog
            programs[code] = {**entry, "programs": FIXES["existing"][code]}
            continue
        if code in FIXES["no_rules"]:
            programs[code] = {**entry, "programs": [], "note": FIXES["no_rules"][code]}
            continue
        if code in merged:
            continue
        body = json.dumps(a.recs, sort_keys=True)
        if body in seen:                             # the same degree under a second code (a branch campus)
            programs[code] = {**entry, "programs": programs[seen[body]]["programs"]}
            continue
        seen[body] = code
        kind = "minor" if MINOR.match(a.meta.get("program", "")) or re.fullmatch(r"[A-Z]{2}\d\d", code) else "major"
        name = re.sub(r"^Minor - |^Cert(?:ificate)? - |\s+Minor$", "", name)
        cert = " Certificate" if a.meta.get("program", "").lower().startswith("cert") else ""
        name += cert
        program = f"{_slug(name)}-{kind}"
        if any(program in e["programs"] for e in programs.values()):    # two colleges have a Middle East Studies minor
            name, program = f"{name} ({a.college})", f"{_slug(name)}-{a.college}-{kind}"
        entry["name"] = name
        year = a.term // 100 - (1 if a.term % 100 < 8 else 0)
        recs, used = [], set()
        for r in sorted(a.recs, key=lambda r: not r["overlap"]):   # shared ones first: see test_requirements_data
            rid = f"{_slug(name)}{'-minor' if kind == 'minor' and not cert else ''}-{_slug(_short(r['title'], r['rname']))}".lower()    # students see this on the source
            while rid in used:
                rid += "-2"
            used.add(rid)
            recs.append({"requirement_id": rid,
                         "name": f"{name}{' minor' if kind == 'minor' and not cert else ''}: {r['title'][:120] or r['rname']}",
                         "category": kind, "program": program,
                         "catalog_year": year, "rule": r["rule"], "source_url": SOURCE, "verified": False,
                         "allow_overlap": r["overlap"]})
        folder = OUT / a.college.lower()
        folder.mkdir(exist_ok=True)
        (folder / f"{code.lower()}.json").write_text(json.dumps(recs, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        programs[code] = {**entry, "programs": [program]}
        review.append((a.college, name, code, entry["catalog"], len(recs), list(dict.fromkeys(a.gaps))))
    for code, other in merged.items():
        programs[code] = programs[other]
    programs.update({k: v for k, v in FIXES["from_catalog"].items() if not k.startswith("_") and k not in programs})
    PROGRAMS.write_text(json.dumps(programs, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    write_review(review)
    print(f"{len(programs)} program codes, {len(review)} rule files, "
          f"{sum(r[4] for r in review)} requirements, {sum(len(r[5]) for r in review)} things to check")


def write_review(review):
    lines = ["# Every major and minor: what to check", "",
             "Written by `pod2_requirements/from_uachieve.py`. Don't edit it by hand; tick programs off in your own copy.", "",
             "Compare each one with its page in the UMD catalog. When every requirement matches, set `verified` to true",
             "and `verified_on` to the date. The lines under it are the places the audit was unclear, so start there.", ""]
    college = None
    for coll, name, code, term, count, gaps in review:
        if coll != college:
            lines += [f"## {coll}", ""]
            college = coll
        lines.append(f"- [ ] **{name}** (`{code}`, {term} catalog, {count} requirements)")
        lines += [f"  - {title}: {gap}" for title, gap in gaps]
    REVIEW.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
