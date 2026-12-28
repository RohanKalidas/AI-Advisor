"""Pod 1: umd.io prerequisite sentence -> PrereqNode tree.

Rules: no prerequisites -> all_of with no children. Anything we are not sure about becomes
kind="other" with the wording kept. Never guess, never drop text.
Semicolons are top-level separators; "; or" binds tighter than "; and".
Inside a clause, "and" binds tighter than "or".
"""
import re
from itertools import combinations
from math import comb

from contract import PrereqNode

COURSE = r"[A-Z]{4}\d{3}[A-Z]{0,2}"
COURSE_RE = re.compile(rf"\b{COURSE}\b")
COURSE_FULL = re.compile(COURSE)
GRADE = r"[A-D][+-]?"
MIN_RE = re.compile(rf"(?:an?\s+)?minimum grade of\s+({GRADE})\s+in\s+(.*)", re.I | re.S)
SUFFIX_RE = re.compile(r"\s+with an?\s+(?:minimum\s+)?(?:grade of\s+)?((?-i:[A-D][+-]?))(?:\s+or\s+(?:better|higher))?\s*$", re.I)
G_FROM_RE = re.compile(rf"(?:an?\s+)?minimum grade of\s+({GRADE})\s+from\s+(?:one of(?: the following)?:?\s*)?\((.*)\)", re.I | re.S)
ONE_OF_RE = re.compile(r"(?:any\s+)?one of\s*\((.*)\)", re.I | re.S)
# "C- in MATH141" on its own, as in "minimum grade of C- in BIOE120 and C- in MATH141".
SHORT_GRADE_RE = re.compile(rf"(?:an?\s+)?((?-i:{GRADE}))\s+in\s+(.*)", re.I | re.S)
# "minimum grade of C- from CHEM231, CHEM237" and "1 course ... from CHEM231 or CHEM237", with no parentheses.
FROM_LIST_RE = re.compile(rf"(?:(?:1|one)\s+course\s+)?(?:with\s+)?(?:(?:an?\s+)?minimum grade of\s+({GRADE})\s+)?from\s+([^()]+)",
                          re.I | re.S)
COMPLETED_RE = re.compile(r"^(?:(?:must\s+have\s+|have\s+)(?:successfully\s+)?completed|completion\s+of)\s+", re.I)
# "completed with a minimum grade of C- or be concurrently enrolled in X", in its several forms.
GRADE_OR_CONCURRENT_RE = re.compile(
    rf"^(?:(?:must\s+)?have\s+(?:completed\s+with|earned)\s+an?\s+)?minimum\s+(?:grade\s+)?of\s+({GRADE})(?:\s+in)?,?\s+or\s+(?:must\s+)?"
    rf"(?:be\s+)?concurrently\s+enrolled,?\s+in,?\s+(.*)$", re.I | re.S)
CONCURRENT_RE = re.compile(r"^(?:must\s+)?(?:have\s+)?(?:(?:successfully\s+)?completed,?\s+or\s+)(?:must\s+)?(?:be\s+)?"
                           r"(?:concurrently\s+enrolled|enrolled\s+concurrently)\s+in\s+(.*)$", re.I | re.S)
N_RE = re.compile(rf"(\d+)\s+courses?\s+(?:with a minimum grade of\s+({GRADE})\s+)?from\s+\((.*)\)",
                  re.I | re.S)
MAX_COMBINATIONS = 20     # "N courses from (...)" expands to every choice of N; keep the tree small
SEP = re.compile(r",\s*(?:(and|or)\s+)?|\s+(and|or)\s+", re.I)


def _other(text):
    return PrereqNode(kind="other", text=text.strip())


def _collapse(kind, kids):
    return kids[0] if len(kids) == 1 else PrereqNode(kind=kind, children=kids)


def _normalize(text):
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\b([A-D][+-])(?=in\b)", r"\1 ", text)                    # "C-in" -> "C- in"
    text = _tidy_ids(text)
    text = re.sub(rf"\bminim[iu]m (?:grade )?of (?=(?:an?\s+)?{GRADE}(?:\s|,|$))", "minimum grade of ", text, flags=re.I)
    text = re.sub(rf"\bminimum grade of an?\s+(?={GRADE}\b)", "minimum grade of ", text, flags=re.I)
    text = re.sub(rf"\b(minimum grade of {GRADE})\s+(?=\()", r"\1 in ", text, flags=re.I)     # "C- (A or B)"
    text = re.sub(r"\bin (?:in )+", "in ", text)
    text = re.sub(rf"\b(minimum grade of {GRADE})\s+(?={COURSE}\b)", r"\1 in ", text, flags=re.I)   # "C- LING240"
    text = re.sub(r"(;\s*(?:and|or))\s*,\s*", r"\1 ", text, flags=re.I)                             # "; and , minimum"
    text = re.sub(rf"\b(minimum grade)\s+(?={GRADE}\s)", r"\1 of ", text, flags=re.I)     # "minimum grade C- in"
    text = re.sub(rf"({GRADE})\s+or\s+(?:higher|better)\s+(in|from)\b", r"\1 \2", text)  # "C- or higher in"
    return text


def _tidy_ids(text):
    """Typing slips in course ids: "BSCI 331" -> "BSCI331", "BSCI331or BSCI330", "(BSCI331 and 332)"."""
    text = re.sub(r"\b([A-Z]{4}) (\d{3}[A-Z]{0,2})\b", r"\1\2", text)
    text = re.sub(r"\b([A-Z]{4}\d{3})(or|and)\b", r"\1 \2", text)
    text = re.sub(r"\b(or|and)(?=[A-Z]{4}\d{3})", r"\1 ", text)
    bare = re.compile(r"\b([A-Z]{4})(\d{3}[A-Z]{0,2})((?:,\s*(?:and|or)?|\s+(?:and|or))\s*)(\d{3}[A-Z]?)\b(?!\s*-?\s*(?:level|credit|hour))")
    while bare.search(text):                          # "ANTH210, 222, 240" -> the department carries over
        text = bare.sub(r"\1\2\3\1\4", text)
    return text


def _group_or_pairs(text):
    """"A, B or C, and D" is A and (B or C) and D: the last comma's "and" joins the whole list, so an "or"
    without a comma belongs to its neighbours only."""
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        depth += (ch == "(") - (ch == ")")
        if ch == "," and depth == 0:
            parts.append(text[start:i].strip())
            start = i + 1
    parts.append(text[start:].strip())
    if len(parts) < 3 or not re.match(r"and\s", parts[-1], re.I) or any(re.match(r"or\s", p, re.I) for p in parts):
        return text

    def wrap(p):
        lead = re.match(r"and\s+", p, re.I)
        body = p[lead.end():] if lead else p
        flat = re.sub(r"\([^()]*\)", "", body)
        if re.search(r"\sor\s", flat, re.I) and not re.search(r"\sand\s", flat, re.I):
            return (lead.group(0) if lead else "") + f"({body})"
        return p
    return ", ".join(wrap(p) for p in parts)


GROUP = r"(?:\([^()]*\)|[A-Z]{4}\d{3}[A-Z]{0,2})"      # a course, or something in parentheses


def _group_words(text):
    """Turn grouping words into parentheses, so and/or can't be split in the wrong place:
    "either A or B" -> "(A or B)", "both A and B" -> "(A and B)", "A or equivalent" -> "(A or equivalent)"."""
    text = text.replace("[", "(").replace("]", ")")
    text = re.sub(rf"\bone of the following(?: courses)?:?\s+(?!\()([^;()]+)$", r"one of (\1)", text, flags=re.I)
    text = re.sub(rf"^(?:any\s+)?one of\s+((?:{COURSE}|or\b|[\s,])+)$", r"one of (\1)", text, flags=re.I)
    text = re.sub(r"\b(?:1|one) of the following(?: courses)?:?\s*(?=\()", "one of ", text, flags=re.I)
    text = re.sub(rf"\b((?-i:{COURSE}))\s+or\s+(higher(?:\s+MATH\s+course)?|(?:an\s+)?equivalent(?:\s+course)?|similar)\b", r"(\1 or \2)", text, flags=re.I)
    # "... and CHEM237 or both CHEM231 and CHEM232": only CHEM237 has the alternative.
    text = re.sub(rf"(?:\beither\s+)?({GROUP})\s+or\s+both\s+({GROUP})\s+and\s+({GROUP})", r"(\1 or (\2 and \3))", text)
    for _ in range(4):                                # inside out: "either A or both B and C"
        before = text
        text = re.sub(rf"\bboth\s+({GROUP})\s+and\s+({GROUP})", r"(\1 and \2)", text)
        text = re.sub(rf"\beither\s+((?:{GROUP},\s*)*{GROUP},?\s+or\s+(?!both\b){GROUP})", r"(\1)", text)
        # GROUP can't see into nested parentheses, so allow one level of nesting on the right.
        text = re.sub(rf"\beither\s+({GROUP}\s+or\s+\((?:[^()]|\([^()]*\))*\))", r"(\1)", text)
        if text == before:
            break
    text = _group_or_pairs(text)
    while _wrapped(text) and ";" not in text:         # the group is the whole clause: nothing to protect
        text = text[1:-1].strip()
    return text


def _split_top(text, sep):
    """Split on sep, ignoring anything inside parentheses."""
    parts, depth, buf = [], 0, ""
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append(buf)
            buf = ""
        else:
            buf += ch
    parts.append(buf)
    return [p.strip() for p in parts if p.strip()]


def _split_items(text):
    """Split at top-level commas, ' and ', ' or '. Returns (items, ops); ops[i] joins items[i], items[i+1]."""
    items, ops, depth, start, i = [], [], 0, 0, 0
    while i < len(text):
        ch = text[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0:
            m = SEP.match(text, i)
            if m:
                items.append(text[start:i].strip())
                ops.append((m.group(1) or m.group(2) or "").lower())
                i = m.end()
                start = i
                continue
        i += 1
    items.append(text[start:].strip())
    nxt = "and"
    for k in range(len(ops) - 1, -1, -1):   # a plain comma takes the next explicit connector
        if ops[k]:
            nxt = ops[k]
        else:
            ops[k] = nxt
    return items, ops


def _wrapped(text):
    if not (text.startswith("(") and text.endswith(")")):
        return False
    depth = 0
    for i, ch in enumerate(text):
        depth += ch == "("
        depth -= ch == ")"
        if depth == 0 and i < len(text) - 1:
            return False
    return depth == 0


def _parse_atom(text, grade):
    text = text.strip().rstrip(".").strip()
    if not text:
        return _other("(empty)")
    m = SHORT_GRADE_RE.fullmatch(text)
    if m and COURSE_FULL.fullmatch(m.group(2).strip()):
        return PrereqNode(kind="course", course_id=m.group(2).strip(), min_grade=m.group(1).upper())
    m = N_RE.fullmatch(text)
    if m:
        n, g, inner = int(m.group(1)), m.group(2), m.group(3)
        ids = COURSE_RE.findall(inner)
        leftovers = re.sub(r"[\s,]|\bor\b", "", re.sub(COURSE, "", inner))
        g = g.upper() if g else None
        if n == 1 and ids and not leftovers:
            return _collapse("any_of", [PrereqNode(kind="course", course_id=i, min_grade=g) for i in ids])
        if 1 < n <= len(ids) and not leftovers and comb(len(ids), n) <= MAX_COMBINATIONS:
            # "2 courses from (A, B, C)" -> any_of[all_of[A, B], all_of[A, C], all_of[B, C]]
            return _collapse("any_of", [
                PrereqNode(kind="all_of", children=[PrereqNode(kind="course", course_id=i, min_grade=g) for i in pick])
                for pick in combinations(ids, n)])
        return _other(text)             # anything else, keep the wording
    m = G_FROM_RE.fullmatch(text)
    if m:
        inner = m.group(2)
        ids = COURSE_RE.findall(inner)
        leftovers = re.sub(r"[\s,]|\bor\b", "", re.sub(COURSE, "", inner))
        if ids and not leftovers:
            g = m.group(1).upper()
            return _collapse("any_of", [PrereqNode(kind="course", course_id=i, min_grade=g) for i in ids])
        return _other(text)
    m = ONE_OF_RE.fullmatch(text)
    if m:
        items, _ = _split_items(m.group(1))
        return _collapse("any_of", [_parse_atom(i, grade) for i in items])
    m = MIN_RE.fullmatch(text)
    if m and (_wrapped(m.group(2).strip()) or COURSE_FULL.fullmatch(m.group(2).strip())):
        return _parse_atom(m.group(2), m.group(1).upper())       # its own grade: "... and minimum grade of C- in (A or B)"
    if _wrapped(text):
        return _parse_top(text[1:-1].strip(), grade)             # the grade covers everything in the parentheses
    if COURSE_FULL.fullmatch(text):
        return PrereqNode(kind="course", course_id=text, min_grade=grade)
    return _other(text)


def _all_courses(node):
    """True if a tree is only courses joined by and/or, with no leftover wording."""
    return node.kind == "course" or (node.kind != "other" and bool(node.children)
                                     and all(_all_courses(ch) for ch in node.children))


def _allow_concurrent(node):
    if node.kind == "course":
        return node.model_copy(update={"concurrent_ok": True})
    return node.model_copy(update={"children": [_allow_concurrent(ch) for ch in node.children]})


def _parse_clause(body, default_grade=None):
    original = body.strip().rstrip(".").strip()
    if re.match(r"track\s+\w+\s*:", original, re.I):
        return _other(original)               # depends on the student's track, so never half-read it
    c = GRADE_OR_CONCURRENT_RE.match(original)
    if c:
        node = _parse_clause(c.group(2), c.group(1).upper())
        return _allow_concurrent(node) if _all_courses(node) else _other(original)
    c = CONCURRENT_RE.match(original)
    if c and not re.search(r"concurrent|eligibility", c.group(1), re.I):
        # "must have completed or be concurrently enrolled in X": only when all of X is readable courses.
        node = _parse_clause(c.group(1), default_grade)
        return _allow_concurrent(node) if _all_courses(node) else _other(original)
    if re.search(r"concurrent|eligibility|^students who", original, re.I):        
        return _other(original)
    f = FROM_LIST_RE.fullmatch(original)
    if f:
        # Decide on the whole list at once: splitting it at the commas would turn "one of these" into "all of these".
        ids = COURSE_RE.findall(f.group(2))
        if not ids or re.sub(r"[\s,]|\bor\b", "", re.sub(COURSE, "", f.group(2)), flags=re.I):
            return _other(original)
        g = f.group(1).upper() if f.group(1) else default_grade
        return _collapse("any_of", [PrereqNode(kind="course", course_id=i, min_grade=g) for i in ids])
    grade, rest = default_grade, COMPLETED_RE.sub("", original)
    m = MIN_RE.match(rest) or SHORT_GRADE_RE.fullmatch(rest)
    if m:
        grade, rest = m.group(1).upper(), m.group(2)
    else:
        s = SUFFIX_RE.search(rest)
        if s:
            grade, rest = s.group(1).upper(), rest[:s.start()]
    if not COURSE_RE.search(rest):
        return _other(original)
    prose = re.fullmatch(rf"({COURSE})\s+((?!Or\b|And\b)[A-Z][a-z]+\b[^;]{{12,}})", rest, re.S)
    if prose:                                 # "ARCH400 This seminar explores ...": a course, then its description
        return PrereqNode(kind="all_of", children=[
            PrereqNode(kind="course", course_id=prose.group(1), min_grade=grade), _other(prose.group(2))])
    if re.match(r"(?:two|three|four|[2-9])\s+of\s+the\s+following\b", rest, re.I):
        return _other(original)               # a choice of N we can't expand: keep it whole
    rest = _group_words(rest)
    items, ops = _split_items(rest)
    or_groups, cur = [], [items[0]]
    for op, item in zip(ops, items[1:]):
        if op == "or":
            or_groups.append(cur)
            cur = [item]
        else:
            cur.append(item)
    or_groups.append(cur)
    ands = [_collapse("all_of", [_parse_atom(a, grade) for a in g]) for g in or_groups]
    return _collapse("any_of", ands)


# "students who have taken courses with comparable content may contact the department": another way in,
# not one more thing everybody needs.
CONTACT_RE = re.compile(r"^students who\b.*\bmay\s+(?:contact|request)\b", re.I | re.S)


def _parse_top(text, grade=None):
    groups, routes = [], []
    for seg in _split_top(text, ";"):
        if not seg.strip(" ."):
            continue
        if groups and CONTACT_RE.match(seg.strip()):
            routes.append(_other(seg.strip().rstrip(".")))
            continue
        m = re.match(r"(and|or)\s+(.*)", seg, re.I | re.S)
        conn, body = (m.group(1).lower(), m.group(2)) if m else (None, seg)
        node = _parse_clause(body, grade)
        if conn == "or" and groups:
            groups[-1].append(node)
        else:
            groups.append([node])
    if not groups:
        return _other(text or "(empty)")
    main = _collapse("all_of", [_collapse("any_of", g) for g in groups])
    return PrereqNode(kind="any_of", children=[main] + routes) if routes else main


def parse_prereq(text):
    """umd.io prereq text -> PrereqNode. Empty/None -> no prerequisites. Never raises."""
    if text is None or not text.strip():
        return PrereqNode.no_prerequisites()
    try:
        return _parse_top(_normalize(text))
    except Exception:
        return PrereqNode(kind="other", text=text.strip())