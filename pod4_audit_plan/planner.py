"""Pod 4 plan validator. Pod 4 writes the real one and must pass tests/test_plans.py.

validate() ignores any issues, checks_run or requirement_status the caller sent and recomputes
all of them from the plan and the catalog data. Planning assumes in-progress and earlier-planned
courses will be passed (grade "A+"). An offering counts as confirmed only if the term is in
Course.semesters_offered. Requirements apply when their program is in profile.programs
(or they have no program).
"""

import re

from collections import Counter

from contract import (REQUIRED_CHECKS, Course, Issue, Plan, PlanRequest, PlannedCourse, PlannedSemester,
                      Requirement, RuleNode, StudentProfile, TakenCourse, pattern_matches, pool_matches)
from pod4_audit_plan.gen_ed import REQUIREMENT_NEEDS, GenEdPlanner, as_taken, remaining
from pod1_data_graph.evaluator import PrereqEvaluatorImpl, GRADES, grade_meets, is_permission, _rank

HONORS_RE = re.compile(r"[A-Z]{4}\d{3}H")   # honors version of a course, e.g. MATH141H
NOT_TAKEN_GRADES = {"W", "I", "F"}     # withdrawn, incomplete, failed: no credit, treated as not taken

def _assumed(courses):
    """Planning assumptions. Rows with a W, I, or F grade are dropped (not taken). In-progress
    courses will be passed (A+). AP/transfer credit with no usable letter grade counts as meeting
    any minimum grade; a transfer course with a real letter grade keeps it."""
    out = []
    for t in courses:
        if (t.grade or "").strip().upper() in NOT_TAKEN_GRADES:
            continue
        grade = t.grade
        if t.status == "in_progress" or (t.status == "transfer" and t.grade not in GRADES):
            grade = "A+"
        out.append(t.model_copy(update={"status": "completed", "grade": grade}))
        if HONORS_RE.fullmatch(t.course_id):     # MATH141H also counts as MATH141
            out.append(t.model_copy(update={"course_id": t.course_id[:-1], "status": "completed", "grade": grade}))
    return out

# A calculus course covers the math below it: nobody takes MATH115 after MATH140, though some prerequisites
# only name MATH115. Only the planner assumes this; eligibility answers use the catalog's exact wording.
_CALCULUS = ("MATH120", "MATH130", "MATH136", "MATH140")
_COVERED = {**dict.fromkeys(("MATH107", "MATH113", "MATH115"), _CALCULUS), "MATH120": ("MATH130", "MATH136", "MATH140")}
# Newer courses that took over from older ones still named in prerequisites. UMD gives credit for only one of each
# pair ("Credit only granted for: ENAE324 or ENAE325"). A plan that relies on this says so.
_REPLACED = {"MATH246": ("MATH243", "ENEE290"), "MATH240": ("MATH243", "ENEE290"), "MATH461": ("MATH243", "ENEE290"),
             "ENAE324": ("ENAE325",), "ENAE311": ("ENAE410",), "ENAE414": ("ENAE310",), "ASTR121": ("ASTR232",),
             "BSOS233": ("SDSB233",), "SLLC200": ("GLBC200",), "BMGT461": ("BMGT461M", "BMGT461N", "BMGT461S"),
             "PERS101": ("PERS103",), "PERS102": ("PERS104",), "BCHM461": ("BCHM463",), "HLTH212": ("BSCI201",),
             "CHEM131": ("CHEM135", "CHEM146"), "CHEM132": ("CHEM136", "CHEM177"), "CHEM121": ("CHEM131",),
             "PHYS131": ("PHYS121",)}
_COVERED.update(_REPLACED)
# MATH340: "permission will be granted only to incoming freshmen". Not something to plan for everyone.
_INVITED_RE = re.compile(r"only to (?:current|incoming) freshmen", re.I)


def _covered(course_id, have):
    return any(c in have for c in _COVERED.get(course_id, ()))


def _best_attempts(taken):
    """One TakenCourse per course id: the best attempt, ranked the same way as PrereqEvaluatorImpl."""
    best = {}
    for t in taken:
        if t.course_id not in best or _rank(t) > _rank(best[t.course_id]):
            best[t.course_id] = t
    return best

def _rule_state(rule, available: set, credits_map: dict, grades: dict = None) -> tuple[str, set]:
    grades = grades or {}
    k = getattr(rule, "kind", None)
    if k in ("text", "dynamic_ulc"):
        return "unverified", set()

    if k == "course":
        if rule.course_id not in available:
            return "unsatisfied", set()
        if rule.min_grade is not None:
            grade = grades.get(rule.course_id)
            if grade not in GRADES or rule.min_grade not in GRADES:
                return "unverified", set()      # missing, P/T, or unusual grade: can't tell
            if not grade_meets(grade, rule.min_grade):
                return "unsatisfied", set()
        return "satisfied", {rule.course_id}

    if k == "pool":
        return _pool_state(rule, available, credits_map, grades)

    curr_avail = available.copy()
    total_consumed = set()

    if k == "all_of":
        statuses = []
        children = getattr(rule, "children", [])
        # A course two parts both name (a seminar listed under two semesters) counts for both.
        named = Counter(cid for ch in children for cid in _always(ch))
        shared = {cid for cid, times in named.items() if times > 1}
        # Parts that name their courses go before "any 400-level course", which would use them up.
        for ch in sorted(children, key=_has_pool):
            st, cons = _rule_state(ch, curr_avail, credits_map, grades)
            statuses.append(st)
            if st == "unsatisfied":
                return "unsatisfied", set()
            curr_avail -= cons - shared
            total_consumed |= cons
        return ("unverified" if "unverified" in statuses else "satisfied"), total_consumed

    if k == "any_of":
        statuses = []
        for ch in getattr(rule, "children", []):
            st, cons = _rule_state(ch, available, credits_map, grades)
            if st == "satisfied":
                return "satisfied", cons
            statuses.append(st)
        return ("unverified" if "unverified" in statuses else "unsatisfied"), set()

    if k == "n_of":
        sat_count, unver_count = 0, 0
        for ch in getattr(rule, "children", []):
            st, cons = _rule_state(ch, curr_avail, credits_map, grades)
            if st == "satisfied":
                sat_count += 1
                curr_avail -= cons
                total_consumed |= cons
            elif st == "unverified":
                unver_count += 1
            if sat_count >= getattr(rule, "n", 0):
                return "satisfied", total_consumed
        if sat_count + unver_count >= getattr(rule, "n", 0):
            return "unverified", total_consumed
        return "unsatisfied", set()

    got, maybe = 0.0, 0.0
    for ch in getattr(rule, "children", []):
        st, cons = _rule_state(ch, curr_avail, credits_map, grades)
        if st == "satisfied" and getattr(ch, "kind", None) == "course":
            c_cr = credits_map.get(ch.course_id, 0)
            got += c_cr
            maybe += c_cr
            curr_avail -= cons
            total_consumed |= cons
        elif st != "unsatisfied" and getattr(ch, "kind", None) == "course":
            maybe += credits_map.get(ch.course_id, 0)
        if got >= getattr(rule, "credits", 0):
            return "satisfied", total_consumed

    return ("unverified" if maybe >= getattr(rule, "credits", 0) else "unsatisfied"), set()


def _pool_order(rule, cid):
    """Which of a student's courses a pool uses first: earlier departments, then lower numbers, so
    "MATH or STAT" doesn't use up the STAT course another requirement needs."""
    if rule.patterns and cid not in (rule.include or []):
        i = next((i for i, p in enumerate(rule.patterns) if pattern_matches(p, cid)), None)
        if i is not None:
            return (i, cid)
    depts = rule.depts or []
    return (depts.index(cid[:4]) if cid[:4] in depts else len(depts), cid)


def _pool_state(rule, available, credits_map, grades):
    """State of a pool rule, and the courses it uses. A matching course whose grade can't be compared
    makes the result "unverified" rather than a guess."""
    used, maybe, need = [], [], (rule.n if rule.n is not None else rule.credits)
    for cid in sorted((x for x in available if pool_matches(rule, x)), key=lambda x: _pool_order(rule, x)):
        if cid.endswith("H") and cid[:-1] in available:
            continue                                  # MATH241H is also on record as MATH241: count it once
        grade = grades.get(cid)
        if rule.min_grade is None or grade_meets(grade, rule.min_grade):
            used.append(cid)
        elif grade not in GRADES:
            maybe.append(cid)
    size = (lambda ids: len(ids)) if rule.n is not None else (lambda ids: sum(credits_map.get(x, 0) for x in ids))
    if size(used) >= need:
        while len(used) > 1 and size(used[:-1]) >= need:
            used.pop()                                # leave spare courses for other requirements
        return "satisfied", set(used)
    return ("unverified" if size(used + maybe) >= need else "unsatisfied"), set()


def _pools(rule):
    """Every pool a requirement definitely needs (not ones that are one option among several)."""
    if rule.kind == "pool":
        return [rule]
    return [p for ch in rule.children for p in _pools(ch)] if rule.kind == "all_of" else []


def _has_pool(rule):
    return rule.kind == "pool" or any(_has_pool(ch) for ch in rule.children)


def _unmet(rule, have, depth=0):
    """Roughly how many more courses a rule needs, to compare tracks and options. None if code can't read any of it."""
    k = rule.kind
    if k == "course":
        return 0 if _met(rule.course_id, rule.min_grade, have) else 1
    if k == "pool":
        mine = sum(pool_matches(rule, cid) for cid in have)
        return max(0, (rule.n if rule.n is not None else rule.credits / 3) - mine)
    if k in ("text", "dynamic_ulc"):
        return None
    if k == "credits_of":
        return max(0, rule.credits / 3 - sum(_rule_met(ch, have) for ch in rule.children))
    each = [_unmet(ch, have) for ch in rule.children]
    known = sorted(x for x in each if x is not None)
    if not known:
        return None
    if k == "all_of":
        return sum(known) + 2 * each.count(None)      # a part code can't read isn't free
    return sum(known[:1 if k == "any_of" else rule.n])


def _settle(rule, have, picked, want=None):
    """The rule with one option chosen wherever the options include "any course that fits", so the plan can
    fill it: the one needing the fewest more courses. Options that only list courses are left for _pick_courses.
    The names of the options chosen are added to `picked`, for the student to see."""
    if not rule.children:
        return rule
    if rule.kind in ("any_of", "n_of") and _has_pool(rule):
        n = 1 if rule.kind == "any_of" else rule.n
        costs = [(_unmet(ch, have), i) for i, ch in enumerate(rule.children)]
        best = sorted((rule.children[i].label != want if want else False, c, i) for c, i in costs if c is not None)[:n]
        best = [(c, i) for _, c, i in best]
        chosen = [rule.children[i] for _, i in sorted(best, key=lambda b: b[1])]
        # Worth telling the student about when there was a real choice between named parts.
        # "3 of these 4 periods" isn't a choice of path, so it isn't worth a message.
        if (len(best) < len(rule.children) and all(ch.label for ch in rule.children)
                and all(ch.kind in ("all_of", "text") for ch in rule.children)):
            picked += [ch.label for ch in chosen]
        chosen = [_settle(ch, have, picked, want) for ch in chosen]
        if not chosen:
            return rule
        return chosen[0] if len(chosen) == 1 else RuleNode(kind="all_of", children=chosen)
    return rule.model_copy(update={"children": [_settle(ch, have, picked, want) for ch in rule.children]})


def _always(rule):
    """Course ids a rule needs whatever the student chooses."""
    if rule.kind == "course":
        return {rule.course_id}
    return {cid for ch in rule.children for cid in _always(ch)} if rule.kind == "all_of" else set()


def _has_choice(rule):
    """Does a rule leave anything open, or only name courses everyone takes?"""
    return rule.kind not in ("course", "all_of") or any(_has_choice(ch) for ch in rule.children or [])


def _named_parts(rule):
    """The parts of a rule that list their courses, without the pools."""
    if rule.kind == "all_of":
        return [p for ch in rule.children for p in _named_parts(ch)]
    return [] if rule.kind in ("pool", "text", "dynamic_ulc") else [rule]


def _specific_first(requirements):
    """Requirements that name their courses, then ones that accept any course of a kind, so "any
    400-level elective" never uses up a course that something else needs by name."""
    return sorted(requirements, key=lambda r: bool(_pools(r.rule)))


def _fair_order(requirements, programs, have, credits_map, grades):
    """The order to check requirements in. A course counts once, so which requirement claims it first matters:
    if ENSP306 or ENSP330 could meet one requirement and only ENSP306 another, the second should go first.
    Tries the usual order, then the pickiest requirements first, and keeps whichever leaves fewer unmet."""
    usual = _specific_first(requirements)
    mine = [r for r in usual if r.verified and not r.allow_overlap and r.category != "minor" and (r.program is None or r.program in programs)]

    def unmet(order):
        left, count = set(have), 0
        for r in order:
            state, used = _rule_state(r.rule, left, credits_map, grades)
            left -= used
            count += state == "unsatisfied"
        return count

    def choices(r):
        return min((sum(pool_matches(p, cid) for cid in have) for p in _pools(r.rule)), default=0)

    if not any(_pools(r.rule) for r in mine) or not unmet(mine):
        return usual
    picky = sorted(mine, key=lambda r: (bool(_pools(r.rule)), choices(r)))
    if unmet(picky) >= unmet(mine):
        return usual
    rest = iter(picky)
    return [next(rest) if r in mine else r for r in usual]


SEASONS = {1: "Spring", 8: "Fall"}    # first version plans spring and fall only

def _terms_between(start, end):
    """Spring/Fall term codes from start to end, inclusive, in order."""
    return [y * 100 + m
            for y in range(start // 100, end // 100 + 1)
            for m in (1, 8)
            if start <= y * 100 + m <= end]


def _label(term):
    return f"{SEASONS[term % 100]} {term // 100}"


def _mentions(node, course_id):
    """True if a prerequisite tree mentions this course."""
    if node is None:
        return False
    if node.kind == "course":
        return node.course_id == course_id
    return any(_mentions(ch, course_id) for ch in node.children)


def _tree_courses(node):
    return {node.course_id} if node.kind == "course" else {c for ch in node.children for c in _tree_courses(ch)}


def _texts(node):
    """The conditions in a prerequisite tree that aren't courses."""
    return [node.text] if node.kind == "other" else [t for ch in node.children for t in _texts(ch)]


def _concurrent(node):
    """Courses a prerequisite tree allows in the same term."""
    if node is None:
        return []
    if node.kind == "course":
        return [node.course_id] if node.concurrent_ok else []
    return [cid for ch in node.children for cid in _concurrent(ch)]


def _met(course_id, min_grade, have):
    """True if the course is on record and its grade meets the minimum. A grade we can't compare
    (P, T, missing) counts as met so we don't plan a pointless retake; validate marks it unverified."""
    if course_id not in have:
        return False
    if min_grade is None:
        return True
    grade = have[course_id]
    if grade not in GRADES or min_grade not in GRADES:
        return True
    return grade_meets(grade, min_grade)


def _is_placement(text):
    """True for math placement wording, like "must have math eligibility of MATH140"."""
    return "math eligibility" in (text or "").lower()


def _placement_course(text):
    """The course a placement phrase names ("must have math eligibility of MATH140" -> MATH140), or None."""
    m = re.search(r"math eligibility of ([A-Z]{4}\d{3}[A-Z]?)", text or "", re.I)
    return m.group(1).upper() if m else None


def _attempted(node, have):
    """True if the student has any course this prerequisite tree names on record, whatever the grade."""
    if node.kind == "course":
        return node.course_id in have
    return any(_attempted(ch, have) for ch in node.children)


# Conditions about the student rather than a course: majors, class standing, credits earned.
_CONDITION_RE = re.compile(
    r"\b(?:must be in|must be admitted|admitted to|admission to|enrolled in (?:the|a|an)\b|restricted to|"
    r"(?:freshman|sophomore|junior|senior) standing|\d+ (?:or more )?credits?(?: hours?)? (?:completed|of coursework)|"
    r"completed (?:at least )?\d+ credits|(?:earned )?an? minimum of \d+ credits|\d+ credits (?:in|of) [A-Z]{4}\b|"
    r"academic writing|world language placement)", re.I)


def _is_assumable(text):
    """True for conditions a plan can assume and warn about: placement, major, standing, credits earned.
    Without this, "must be in a major within the Smith School" would block a business major's own courses."""
    return _is_placement(text) or bool(_CONDITION_RE.search(text or ""))


def _has_other(node):
    """True if the only way through a prerequisite tree needs something code can't check, other than
    permission or a condition the plan can assume (those can still be planned, with a warning)."""
    if node is None:
        return True
    if node.kind == "other":
        return not (_is_assumable(node.text) or is_permission(node.text))
    if node.kind == "any_of" and node.children:         # "BMGT230 or equivalent": BMGT230 is enough
        return all(_has_other(ch) for ch in node.children)
    return any(_has_other(ch) for ch in node.children)


def _prereq_courses(node, have, courses, prefer=lambda cid: True):
    """Course ids that would have to be added so this prerequisite tree can be met.
    Unparsed trees and 'other' nodes add nothing; the evaluator reports those as unknown.
    "MATH115, or math eligibility of MATH140" assumes the student places in, unless they have already
    attempted MATH115; validate warns about that assumption."""
    if node is None or node.kind == "other":
        return []
    if node.kind == "course":
        return [] if _met(node.course_id, node.min_grade, have) or _covered(node.course_id, have) else [node.course_id]
    if node.kind == "all_of":
        return [cid for ch in node.children for cid in _prereq_courses(ch, have, courses, prefer)]
    options = [_prereq_courses(ch, have, courses, prefer) for ch in node.children]   # any_of
    if any(not o and ch.kind != "other" for o, ch in zip(options, node.children)):
        return []                                                                # one branch already met
    if any(ch.kind == "other" and _is_placement(ch.text) for ch in node.children) and not _attempted(node, have):
        return []                                                                # assume the placement route
    for o in options:                                      # first branch we can actually schedule
        if o and all(cid in courses and prefer(cid) for cid in o):
            return o
    for o in options:                                      # nothing schedulable: fall back to the first
        if o and all(cid in courses for cid in o):         # known branch so validate reports the failure
            return o
    return []


def _no_way_around(tree):
    """The courses every route through a prerequisite tree includes."""
    if tree is None:
        return set()
    if tree.kind == "course":
        return {tree.course_id}
    return set().union(*map(_no_way_around, tree.children)) if tree.kind == "all_of" else set()


def _evaluates(evaluator, cid, planned):
    """Would the catalog's exact wording let someone with these courses in?"""
    courses = [TakenCourse(course_id=x, grade=g) for x, g in planned.items()]
    return evaluator.check(cid, StudentProfile(courses=courses)).status == "eligible"


def _dead_end(cid, courses, have, seen=frozenset()):
    """True if a course can't be reached because something it needs isn't in the catalog data."""
    if cid in have or _covered(cid, have):
        return False
    if cid not in courses:
        return not any(new in courses for new in _REPLACED.get(cid, ()))
    if cid in seen or courses[cid].prereq_tree is None:
        return False

    def blocked(node):
        if node.kind == "course":
            return _dead_end(node.course_id, courses, have, seen | {cid})
        parts = [blocked(ch) for ch in node.children if ch.kind != "other"]     # "ARAB304 or permission" waits on ARAB304
        return bool(parts) and (any(parts) if node.kind == "all_of" else all(parts))
    return blocked(courses[cid].prereq_tree)


def _same_credit(course, other_id):
    """True if UMD gives credit for only one of the two ("Credit only granted for: MATH240, MATH341 or MATH461")."""
    return other_id != course.course_id and other_id in (course.raw.credit_granted_for or "")


def _rule_met(rule, have):
    """True if the courses on record already meet this rule (course lists only)."""
    k = rule.kind
    if k == "course":
        return _met(rule.course_id, rule.min_grade, have)
    if k == "all_of":
        return all(_rule_met(ch, have) for ch in rule.children)
    if k == "any_of":
        return any(_rule_met(ch, have) for ch in rule.children)
    if k == "n_of":
        return sum(_rule_met(ch, have) for ch in rule.children) >= rule.n
    return False


def _started(rule, have):
    """True if the courses on record already count for some part of this rule."""
    return (rule.course_id in have if rule.kind == "course" else any(_started(ch, have) for ch in rule.children))


def _pick_courses(rule, have, prefer=lambda cid: True, extra=lambda cid: 0, dept="CMSC"):
    """Courses to add so this rule can be met. Handles course lists, including groups inside
    groups (for example "two of these four areas"). Text, dynamic_ulc and credits_of rules add
    nothing here; validate reports them. Pools are filled afterwards by Planner._fill_pools. extra(cid) is how many more courses cid's prerequisites
    would add."""
    k = rule.kind
    if k == "course":
        return [] if _met(rule.course_id, rule.min_grade, have) else [rule.course_id]
    if k == "all_of":
        out, left = [], dict(have)               # left: courses an earlier part hasn't already used
        for ch in rule.children:
            if ch.kind == "course":
                picks = _pick_courses(ch, have, prefer, extra, dept)
            else:                                # two parts with the same choices ("lab 1", "lab 2") need two courses
                picks = _pick_courses(ch, left, lambda cid: prefer(cid) and cid not in out and cid not in have, extra, dept)
                if ch.kind in ("any_of", "n_of"):
                    _, used = _rule_state(ch, set(left) | set(picks), {}, {**left, **{p: "A+" for p in picks}})
                    left = {cid: g for cid, g in left.items() if cid not in used}
            out += [cid for cid in picks if cid not in out]
        return out
    if k not in ("any_of", "n_of"):
        return []
    need = 1 if k == "any_of" else rule.n
    need -= sum(_rule_met(ch, have) for ch in rule.children)
    if need <= 0:
        return []
    options = []                                     # (not schedulable, size, listed order, courses)
    for i, ch in enumerate(rule.children):
        if _rule_met(ch, have):
            continue
        picks = _pick_courses(ch, have, prefer, extra, dept)
        if not picks and k == "any_of" and ch.kind == "all_of" and _started(ch, have):
            return []                                # this track only has parts an advisor picks left: don't switch tracks
        if picks:
            options.append((not all(prefer(c) and c[4] < "5" for c in picks), len(picks) + sum(extra(c) for c in picks),
                            not all(c.startswith(dept) for c in picks), i, picks))
    options.sort(key=lambda o: o[:4])                # schedulable first, then fewest courses (counting missing
                                                     # prerequisites), then the major's own courses, then listed order
    out = []
    for *_, picks in options[:need]:
        out += [c for c in picks if c not in out]
    return out


ELECTIVE_RE = re.compile(r"\b(\w+) credits from ([A-Z]{4})3XX or \2(?:4XX)(?: excluding ([A-Z]{4}\d{3}[A-Z]?(?:(?:,| and|, and) [A-Z]{4}\d{3}[A-Z]?)*))?", re.I)
NUMBER_WORDS = {"three": 3, "six": 6, "nine": 9, "twelve": 12}


def _elective_rule(rule):
    """(credits, department, excluded course ids) for an "N credits from CMSC3XX or CMSC4XX" text rule, else None."""
    if rule.kind != "text":
        return None
    m = ELECTIVE_RE.search(rule.text or "")
    if not m:
        return None
    word = m.group(1).lower()
    credits = NUMBER_WORDS.get(word) or (float(word) if word.replace(".", "", 1).isdigit() else None)
    if not credits:
        return None
    return credits, m.group(2).upper(), set(re.findall(r"[A-Z]{4}\d{3}[A-Z]?", m.group(3) or ""))


def _named(rule):
    """Every course id a rule names."""
    if rule.kind == "course":
        return {rule.course_id}
    return {cid for ch in rule.children for cid in _named(ch)}


def _is_upper(cid, dept):
    return cid.startswith(dept) and cid[4:5] in ("3", "4")


def _pool_depts(rule):
    """Departments a rule's pools draw from."""
    if rule.kind == "pool":      # each department once, however long the list is
        return list(dict.fromkeys((rule.depts or []) + [x[:4] for x in (rule.patterns or []) + (rule.include or [])]))
    return [d for ch in rule.children for d in _pool_depts(ch)]


def _side(requirement):
    """Which set of courses a requirement draws from: its minor, or "" for the major and everything else."""
    return requirement.program or "minor" if requirement.category == "minor" else ""


def _needs_upper(side):
    """The upper-level minimum is for minors; certificates set their own."""
    return bool(side) and not side.endswith("Certificate-minor")


def _major_dept(requirements):
    """The department most of a student's major requirements name ("CMSC", "MATH"), or None."""
    counts = Counter()
    for r in requirements:
        if r.category == "major":
            counts.update([cid[:4] for cid in _named(r.rule)] + _pool_depts(r.rule))
    return min(counts, key=lambda d: (-counts[d], d)) if counts else None


# Special-topics, seminar and independent-study numbers: they may count, but they aren't good suggestions.
_IRREGULAR_RE = re.compile(r"[A-Z]{4}\d(?:86|88|89|98|99)")

PLACE_WITHOUT_SAME_SEASON_HISTORY = True

MAJOR_COURSES_PER_TERM = 2       # courses a term in the major's department. A term gets more only if the
MINOR_UPPER_CREDITS = 9          # credits of a minor at the 300 level or above (UMD policy on minors)
MAX_SHARED_COURSES = 2           # courses a major and a minor may both count (UMD policy on minors)
MAX_MAJOR_COURSES_PER_TERM = 4   # plan can't finish by graduation otherwise, and never more than this

def _base_rank(course, term):
    """0 = confirmed, 1 = offered in the same season before (a guess), 2 = no better evidence
    (last resort, only if the setting allows it), None = not allowed."""
    offered = course.semesters_offered
    if term in offered:
        return 0
    if any(t % 100 == term % 100 for t in offered):
        return 1
    return 2 if PLACE_WITHOUT_SAME_SEASON_HISTORY else None

def _offer_rank(course, term, window):
    """The rank for placing `course` in `term`, or None to skip this term. A term is skipped
    only if a term with better evidence is still ahead in the window."""
    rank = _base_rank(course, term)
    if rank is None:
        return None
    for later in window:
        if later > term:
            better = _base_rank(course, later)
            if better is not None and better < rank:
                return None
    return rank

def _together(course_ids):
    return [TakenCourse(course_id=cid, status="in_progress") for cid in course_ids]


class Planner:
    def __init__(self, courses: list[Course], requirements: list[Requirement]):
        self.courses = {c.course_id: c for c in courses}
        self.requirements = requirements
        self.evaluator = PrereqEvaluatorImpl(courses)
        self.gen_ed = GenEdPlanner(self.courses) if any(r.category == "gen_ed" for r in requirements) else None

    def _check(self, course_id, profile):
        """The evaluator's answer, counting lower math as done once calculus is."""
        have = {t.course_id: t for t in profile.courses}
        extra = [TakenCourse(course_id=low, grade="A+", status=max(
                    (have[c].status for c in calc if c in have), key=lambda s: s != "in_progress"))
                 for low, calc in _COVERED.items() if low not in have and _covered(low, have)]
        if extra:
            profile = profile.model_copy(update={"courses": list(profile.courses) + extra})
        return self.evaluator.check(course_id, profile)

    def validate(self, profile: StudentProfile, plan: Plan, max_credits: float = 18) -> Plan:
        issues, out = [], []
        skipped = set()    # checks that could not be fully performed
        assumed = _assumed(profile.courses)
        for sem in sorted(plan.semesters, key=lambda s: s.term):
            # Courses in the same term count as in progress, which meets "or concurrently enrolled in".
            snapshot = StudentProfile(courses=assumed + _together(pc.course_id for pc in sem.courses),
                                      programs=profile.programs)
            fixed, total = [], 0.0
            for pc in sem.courses:
                course = self.courses.get(pc.course_id)
                credits = pc.credits
                if course is not None and not (course.credits_min <= pc.credits <= course.credits_max):
                    credits = min(max(pc.credits, course.credits_min), course.credits_max)
                    issues.append(Issue(severity="error", code="CREDIT_LIMIT", course_id=pc.course_id,
                                        message=f"{pc.course_id} is planned for {pc.credits:g} credits but the "
                                                f"catalog allows {course.credits_min:g} to {course.credits_max:g}"))
                confirmed = bool(course) and sem.term in course.semesters_offered
                if course is None:
                    issues.append(Issue(severity="warning", code="RULE_UNVERIFIED", course_id=pc.course_id,
                                        message=f"{pc.course_id} is not in the catalog data"))
                    skipped.update(("prerequisites", "offerings"))   # no catalog record to check against
                else:
                    if not confirmed:
                        issues.append(Issue(severity="warning", code="OFFERING_UNCONFIRMED", course_id=pc.course_id,
                                            message=f"{pc.course_id} is not confirmed for {sem.label}"))
                    res = self._check(pc.course_id, snapshot)
                    kinds = ", ".join(b.kind for b in res.blockers)
                    if res.status == "not_eligible":
                        issues.append(Issue(severity="error", code="PREREQ_UNMET", course_id=pc.course_id,
                                            message=f"{pc.course_id} prerequisites not met by {sem.label} ({kinds})"))
                    elif res.status == "unknown" and all(_is_placement(b.text) for b in res.blockers):
                        level = next(filter(None, (_placement_course(b.text) for b in res.blockers)), pc.course_id)
                        issues.append(Issue(severity="warning", code="RULE_UNVERIFIED", course_id=pc.course_id,
                                            message=f"{pc.course_id} assumes your math placement is {level} or "
                                                    "higher. Check your placement result before registering"))
                    elif res.status == "unknown" and all(_is_assumable(b.text) for b in res.blockers):
                        texts = "; ".join(b.text for b in res.blockers if not _is_placement(b.text))
                        issues.append(Issue(severity="warning", code="RULE_UNVERIFIED", course_id=pc.course_id,
                                            message=f"{pc.course_id} assumes you meet this condition: {texts}"))
                    elif res.status == "unknown":
                        unread = "; ".join(b.text for b in res.blockers if b.kind == "restriction" and b.text)
                        issues.append(Issue(severity="warning", code="RULE_UNVERIFIED", course_id=pc.course_id,
                                            message=f"{pc.course_id} has a catalog condition to check yourself: {unread[:200]}"
                                            if unread else f"{pc.course_id} prerequisites cannot be checked by code ({kinds})"))
                total += credits
                fixed.append(pc.model_copy(update={"credits": credits, "offering_confirmed": confirmed}))
            total += sum(g.credits for g in sem.gen_eds)
            if total > max_credits:
                issues.append(Issue(severity="error", code="CREDIT_LIMIT",
                                    message=f"{sem.label}: {total:g} credits exceeds the limit of {max_credits:g}"))
            assumed += [TakenCourse(course_id=pc.course_id, grade="A+", credits=pc.credits) for pc in fixed]
            out.append(sem.model_copy(update={"courses": fixed}))

        best = _best_attempts(assumed)
        grades = {cid: t.grade for cid, t in best.items()}
        have = set(grades)
        credit_map = {}
        for t in best.values():
            cat = self.courses.get(t.course_id)
            if t.credits is not None:
                credit_map[t.course_id] = t.credits        # what the student actually recorded
            elif cat is not None:
                credit_map[t.course_id] = cat.credits_min  # never overstate earned credits
        status = {}
        gen_ed_missing = self._gen_ed_needs(profile, out).missing_codes() if self.gen_ed else set()

        left_for, minors_used = {"": have}, set()
        for req in _fair_order(self.requirements, profile.programs, have, credit_map, grades):
            if req.program is not None and req.program not in profile.programs:
                continue

            if not req.verified:
                st = "unverified"
            else:
                # A requirement that shares courses ("35 credits of PSYC in all") sees every course.
                # A minor starts from every course too: it may share some with the major, never with another minor.
                side = _side(req)
                pool_of = set(grades) - minors_used if side and side not in left_for else left_for.get(side, have)
                left_for.setdefault(side, pool_of)
                st, consumed = _rule_state(req.rule, set(grades) if req.allow_overlap else pool_of, credit_map, grades)
                if st == "satisfied" and not getattr(req, "allow_overlap", False):
                    pool_of -= consumed
                    minors_used |= consumed if side else set()
                    
            if req.requirement_id in REQUIREMENT_NEEDS and req.verified and self.gen_ed:
                # Met only by courses the student has or named; a slot still waits for them to choose.
                st = "unverified" if gen_ed_missing & set(REQUIREMENT_NEEDS[req.requirement_id]) else "satisfied"
            status[req.requirement_id] = st
            
            if st == "unverified":
                issues.append(Issue(severity="warning", code="RULE_UNVERIFIED", requirement_id=req.requirement_id,
                                    message=f"{req.name} is not verified or not fully encoded"))
            elif st == "unsatisfied":
                issues.append(Issue(severity="error", code="REQUIREMENT_UNMET", requirement_id=req.requirement_id,
                                    message=f"{req.name} is not satisfied by this plan"))
        if not status:
            skipped.add("requirements")      # no requirement applied to this student
        checks_run = [name for name in REQUIRED_CHECKS if name not in skipped]
        return Plan(semesters=out, requirement_status=status, issues=issues, checks_run=checks_run)

    def generate(self, req: PlanRequest) -> Plan:
        """The plan. For a student partway through, it tries each track of the major and keeps the shortest plan:
        courses already taken say more about their track than a guess does."""
        plan, choices = self._generate(req)
        if not req.profile.courses:
            return plan

        def cost(p):
            late = sum(i.severity == "error" for i in p.issues)
            # A needed course that couldn't be planned still has to be taken, so it doesn't make a plan shorter.
            missing = sum("isn't in the catalog data" in i.message for i in p.issues)
            return late, missing + sum(len(s.courses) for s in p.semesters), sum(len(s.gen_eds) for s in p.semesters)

        for r, used in choices[:2]:                          # a double major has two at most
            others = [ch.label for ch in r.rule.children if ch.label and ch.label != used]
            for label in others if len(others) <= 7 else ():
                other, _ = self._generate(req, label)
                if cost(other) < cost(plan):
                    plan = other
        return plan

    def knows(self, profile: StudentProfile) -> bool:
        """True if there are requirements for at least one of the student's programs."""
        return any(r.program in profile.programs for r in self.requirements)

    def progress(self, profile: StudentProfile, plan: Plan) -> list[tuple[Requirement, str, list[str], list[str]]]:
        """How far along each requirement is: (requirement, state, courses already counting, planned courses left).
        Courses in progress count as passed. "unverified" means part of the rule has to be checked by a person."""
        taken = {cid: t.grade for cid, t in _best_attempts(_assumed(profile.courses)).items()}
        planned = {pc.course_id: "A+" for s in plan.semesters for pc in s.courses if pc.course_id not in taken}
        grades = {**planned, **taken}
        credit = {c: self.courses[c].credits_min for c in grades if c in self.courses}
        credit.update({t.course_id: t.credits for t in profile.courses if t.credits is not None and t.course_id in taken})
        applies = [r for r in self.requirements if r.program in profile.programs]
        free, out = {}, {}
        for r in _specific_first(applies):
            left = free.setdefault(_side(r), set(grades))
            pool = set(grades) if r.allow_overlap else left
            state, _ = _rule_state(r.rule, pool & set(taken), credit, grades)
            _, used = _rule_state(r.rule, pool, credit, grades)
            if not r.allow_overlap:
                left -= used
            out[r.requirement_id] = (r, state, sorted(used & set(taken)), sorted(used - set(taken)))
        return [out[r.requirement_id] for r in applies]

    def _generate(self, req: PlanRequest, want=None):
        profile = req.profile
        assumed = _assumed(profile.courses)
        have = {cid: t.grade for cid, t in _best_attempts(assumed).items()}
        terms = _terms_between(req.start_term, req.effective_graduation_term)

        def plannable(cid):
            """Worth choosing: in the catalog, offered in the window, and its prerequisites can be read and reached."""
            course = self.courses.get(cid)
            return (course is not None and not _has_other(course.prereq_tree)
                    and not _INVITED_RE.search(course.raw.prereqs or "")
                    and any(_offer_rank(course, t, terms) in (0, 1) for t in terms)
                    and not _dead_end(cid, self.courses, have))

        applies = [r for r in self.requirements if r.program is None or r.program in profile.programs]
        known = {r.program for r in self.requirements}
        missing = [p for p in profile.programs if p.endswith("-major") and p not in known]
        if missing and not any(r.category == "major" for r in applies):
            names = ", ".join(p.removesuffix("-major").replace("-", " ") for p in missing)
            gen_eds, extra_issues = self._add_gen_eds(req, [], terms)
            return Plan(semesters=gen_eds, issues=[Issue(
                severity="error", code="REQUIREMENT_UNMET",
                message=f"TerpAdvisr doesn't have the degree requirements for {names} yet, so this isn't a full plan. "
                        "Course and prerequisite questions still work")] + extra_issues), []
        dept = _major_dept(applies)
        choices, settled = [], []             # tracks and options this plan picked, and the rules with them filled in
        # A shared requirement with options waits until the rest is chosen: a French major's own courses meet the
        # ARHU language requirement, so the plan shouldn't add Arabic for it.
        def waits(r):
            return r.allow_overlap and r.rule.kind == "any_of"

        for r in applies:
            picked = []
            if waits(r):
                settled.append(r)
                continue
            settled.append(r.model_copy(update={"rule": _settle(r.rule, have, picked, want)}))
            choices += [(r, p) for p in picked]
        applies = settled
        must = {cid for r in applies if r.rule.kind in ("course", "all_of")
                for cid in _pick_courses(r.rule, have, plannable, dept=dept or "")}      # courses every plan includes

        def extra(cid):
            """How many courses this course's prerequisites would add beyond the courses every plan
            already includes, so options with fewer extra prerequisites win."""
            course = self.courses.get(cid)
            if course is None:
                return 0
            planned = {**have, **{m: "A+" for m in must if m != cid}}       # not itself: MATH140 doesn't cover its own MATH115
            return len(_prereq_courses(course.prereq_tree, planned, self.courses, plannable))

        wanted = []
        # What those courses can't be taken without: PHYS276 needs PHYS272, so don't choose PHYS260 instead.
        needed = {pre for cid in must if cid in self.courses for pre in _no_way_around(self.courses[cid].prereq_tree)
                  if pre not in _REPLACED}

        def fresh(cid):
            return plannable(cid) and (cid in wanted or not any(self._repeats(cid, w) for w in [*wanted, *needed]))

        for r in sorted(applies, key=lambda r: r.allow_overlap):
            if waits(r):
                continue
            so_far = {**have, **dict.fromkeys(wanted, "A+")} if r.allow_overlap else have
            for cid in _pick_courses(r.rule, so_far, fresh, extra, dept or ""):
                if cid not in wanted:
                    wanted.append(cid)
        optional = []                         # what those shared requirements added, in case the lists filled later cover them
        for i, r in enumerate(applies):
            if waits(r):
                picked, before, whole = [], list(wanted), r
                so_far = {**have, **dict.fromkeys(wanted, "A+")}
                so_far.update(dict.fromkeys(self._added(wanted, so_far, plannable), "A+"))
                applies[i] = r = r.model_copy(update={"rule": _settle(r.rule, so_far, picked, want)})
                made = [(r, p) for p in picked]
                choices += made
                picks = _pick_courses(r.rule, so_far, fresh, extra, dept or "")
                # If a prerequisite is what meets it, keep that one: another could be chosen for it later.
                _, used = _rule_state(r.rule, set(so_far), {c: self.courses[c].credits_min for c in so_far if c in self.courses}, so_far)
                wanted += [cid for cid in [*sorted(used), *picks] if cid not in wanted and cid not in have]
                optional.append((i, whole, made, [cid for cid in wanted if cid not in before]))
        short = self._fill_pools(applies, have, wanted, plannable, extra)
        def met_by(courses):
            """The courses this plan would have with these, and which requirements they meet."""
            all_of_it = {**have, **dict.fromkeys(courses, "A+")}
            all_of_it.update(dict.fromkeys(self._added(courses, all_of_it, plannable), "A+"))
            credits = {c: self.courses[c].credits_min for c in all_of_it if c in self.courses}
            return {k: _rule_state(r.rule, set(all_of_it), credits, all_of_it) for k, r in enumerate(applies)}, all_of_it, credits

        for i, r, made, added in optional:    # a Japanese major takes JAPN102 on the way to the listed JAPN201
            if not added:
                continue
            others = [cid for cid in wanted if cid not in added]
            after, all_of_it, credits = met_by(others)
            state, used = _rule_state(r.rule, set(all_of_it), credits, all_of_it)
            before = met_by(wanted)[0]
            if state == "satisfied" and not any(k != i and before[k][0] == "satisfied" != after[k][0] for k in before):
                wanted[:] = others + [cid for cid in sorted(used) if cid not in others and cid not in have]
                applies[i] = r                # and forget the option it had chosen for this one
                choices = [ch for ch in choices if not any(ch is m for m in made)]
        queue = list(wanted)                  # also add prerequisites that no requirement lists
        while queue:
            course = self.courses.get(queue.pop(0))
            if course is None:
                continue
            planned = {**have, **{w: "A+" for w in wanted if w != course.course_id and w in self.courses}}
            for pre in _prereq_courses(course.prereq_tree, planned, self.courses, plannable):
                if pre in self.courses and pre not in wanted:
                    wanted.append(pre)
                    queue.append(pre)
        self._drop_repeats(applies, have, wanted, plannable)
        self._add_electives(profile, have, wanted, plannable)
        stuck = [cid for cid in wanted if cid in self.courses and _dead_end(cid, self.courses, have)]
        remaining = [cid for cid in wanted if cid in self.courses and cid not in stuck]   # can't plan unknown courses
        unlocks = {cid: sum(_mentions(self.courses[o].prereq_tree, cid) for o in remaining if o != cid)
                   for cid in remaining}
                   
        caps = {t: MAJOR_COURSES_PER_TERM for t in terms}  # 2 courses a term in the major to start
        # The department to spread out is the one most of the plan is in, not the one the rules mention most.
        busiest = Counter(cid[:4] for cid in remaining).most_common()
        spread = next((d for d, n in busiest if n == busiest[0][1] and d == dept), busiest[0][0]) if busiest else dept
        early = self._too_early(profile, terms)
        semesters, left = self._schedule(profile, assumed, remaining, unlocks, terms, req, caps, spread, early)
        if left:                                           # only keep to the usual pace if everything still fits
            semesters, left = min((semesters, left), self._schedule(profile, assumed, remaining, unlocks, terms, req,
                                                                    dict.fromkeys(terms, MAX_MAJOR_COURSES_PER_TERM),
                                                                    spread, early), key=lambda x: len(x[1]))
            if left:
                early = lambda cid, term: False
                semesters, left = self._schedule(profile, assumed, remaining, unlocks, terms, req, caps, spread, early)
            else:
                semesters, left = self._schedule(profile, assumed, remaining, unlocks, terms, req, caps, spread, early)
        while left:                                        # can't finish by graduation: allow one more
            best = None                                    # major course in the term where it helps most
            for t in terms:
                if caps[t] >= MAX_MAJOR_COURSES_PER_TERM:
                    continue
                trial = {**caps, t: caps[t] + 1}
                sems, rest = self._schedule(profile, assumed, remaining, unlocks, terms, req, trial, spread, early)
                key = (len(rest), caps[t])                 # fits the most, then the lightest term
                if len(rest) < len(left) and (best is None or key < best[0]):
                    best = (key, trial, sems, rest)
            if best is None:
                break                                      # more courses a term wouldn't help
            _, caps, semesters, left = best
        if left:                                           # still doesn't fit: start the longest chains first
            full = dict.fromkeys(terms, MAX_MAJOR_COURSES_PER_TERM + 1)
            for hold in (early, lambda cid, term: False):
                sems, rest = self._schedule(profile, assumed, remaining, self._chains(remaining), terms, req, full, spread,
                                            hold, strict=True)
                if len(rest) < len(left):
                    semesters, left = sems, rest
        semesters, gen_ed_issues = self._add_gen_eds(req, semesters, terms, dept, applies)
        short += gen_ed_issues
        plan = self.validate(profile, Plan(semesters=semesters), max_credits=req.max_credits_per_term)
        # Never drop a needed course silently: a plan missing one must not look fine.
        dropped = [Issue(severity="error", code="REQUIREMENT_UNMET", course_id=cid,
                         message=f"{cid} is needed but couldn't be scheduled by "
                                 f"{_label(terms[-1]) if terms else 'graduation'}{self._why_not(cid, wanted)}")
                   for cid in left]
        dropped += [Issue(severity="warning", code="RULE_UNVERIFIED", course_id=cid,
                          message=f"{cid} is needed but isn't in the catalog data, so it isn't in this plan")
                    for cid in wanted if cid not in self.courses]
        dropped += [Issue(severity="warning", code="RULE_UNVERIFIED", course_id=cid,
                          message=f"{cid} is needed but isn't in this plan{self._why_not(cid, wanted)}, so ask your advisor when to take it")
                    for cid in stuck]
        dropped += self._stand_ins(plan, have)
        dropped += [Issue(severity="warning", code="RULE_UNVERIFIED", requirement_id=r.requirement_id,
                          message=f"This plan uses the option \"{p}\" for {r.name}. Other options are allowed too")
                    for r, p in choices]
        dropped += short
        return plan.model_copy(update={"issues": plan.issues + dropped}), choices

    def _stand_ins(self, plan, have):
        """Notes for prerequisites this plan meets with a course's newer replacement."""
        placed = [pc.course_id for s in plan.semesters for pc in s.courses]
        done, used = {*have, *placed}, {}
        for cid in placed:
            course = self.courses.get(cid)
            for old in sorted(_tree_courses(course.prereq_tree) if course and course.prereq_tree else ()):
                new = next((n for n in _REPLACED.get(old, ()) if n in done), None)
                planned = {x: "A+" for x in done if x != cid}
                if new and old not in done and not _evaluates(self.evaluator, cid, planned):
                    used.setdefault((new, old), []).append(cid)
        return [Issue(severity="warning", code="RULE_UNVERIFIED",
                      message=f"{new} stands in for {old} as a prerequisite of {', '.join(cids)}, because UMD gives credit for only one "
                              "of them. Check with the department before registering")
                for (new, old), cids in sorted(used.items())]

    def _why_not(self, cid, wanted):
        """" because ..." when a prerequisite is a course the catalog data doesn't have (often a new one)."""
        tree = self.courses[cid].prereq_tree
        missing = sorted(x for x in _tree_courses(tree) if x not in self.courses) if tree else []
        return f". Its prerequisite {', '.join(missing)} isn't in the catalog data" if missing else ""

    def _gen_ed_needs(self, profile, semesters):
        major = [r for r in self.requirements if r.category == "major" and r.program in profile.programs]
        required = {cid for r in major for cid in _always(r.rule)}
        return remaining(list(profile.courses) + as_taken(semesters), self.courses, _major_dept(major), required)

    def gen_ed_slots(self, profile):
        """The Gen Eds a student still needs, as slots with examples, without planning semesters."""
        if self.gen_ed is None:
            return []
        major = [r for r in self.requirements if r.category == "major" and r.program in profile.programs]
        return self.gen_ed.slots(self._gen_ed_needs(profile, []), _major_dept(major),
                                 {t.course_id for t in profile.courses}, profile.interests)

    def _add_gen_eds(self, req, semesters, terms, dept=None, applies=()):
        """Slots for the Gen Eds this student still needs. Returns (semesters, issues)."""
        if self.gen_ed is None or not terms:
            return semesters, []
        profile = req.profile
        taken = {t.course_id for t in profile.courses} | {t.course_id for t in as_taken(semesters)}
        slots = self.gen_ed.slots(self._gen_ed_needs(profile, semesters), dept, taken, profile.interests)
        earned = sum(t.credits or 0 for t in {t.course_id: t for t in profile.courses}.values())
        semesters, left = self.gen_ed.add_to(semesters, terms, _label, slots, earned, req.max_credits_per_term)
        if not left:
            return semesters, []
        # A warning, not an error: the student may already have credit the audit rows don't show.
        return semesters, [Issue(severity="warning", code="CREDIT_LIMIT",
                                 message=f"These Gen Eds don't fit by {_label(terms[-1])}: "
                                         f"{'; '.join(s.label for s in left)}. Check your audit for any you already have")]

    def _fill_pools(self, applies, have, wanted, plannable, extra):
        """Add courses to `wanted` for rules like "two more 400-level STAT courses", after every
        requirement that names its courses has claimed them. Returns issues for pools it can't fill."""
        issues = []
        counted = {}                          # like claimed, plus totals that share courses ("12 credits of MATH")
        claimed = {}                          # "" (the major and everything else) or a minor -> courses it uses
        grades = {**have, **{cid: "A+" for cid in wanted}}

        def claim(r, ids):
            counted.setdefault(_side(r), set()).update(ids)
            if not r.allow_overlap:
                claimed.setdefault(_side(r), set()).update(ids)

        def free(everything):
            """Courses no requirement uses yet."""
            return everything.difference(*claimed.values())

        def unclaimed(r, everything):
            """Like free(), but a course the major and a minor both name counts for both, and is reported below."""
            side = _side(r)
            return everything.difference(*(ids for k, ids in claimed.items() if k == side or (k and side)))

        def upper(minor):
            """Credits at the 300 level or above this minor uses so far."""
            return sum(credit(cid) for cid in counted.get(minor, ()) if cid[4] >= "3")

        def shareable(r, pool):
            """Courses of the other side this pool may count too: a major and a minor can share two."""
            side = _side(r)
            out = []
            for other in ([""] if side else [k for k in claimed if k]):
                minor = side or other
                both = claimed.get("", set()) & claimed.get(minor, set())
                extra_ = [cid for cid in sorted(claimed.get(other, set()) - claimed.get(side, set()))
                          if pool_matches(pool, cid) and _met(cid, pool.min_grade, grades)
                          and not any(cid in ids for k, ids in claimed.items() if k not in (side, other))]
                out += extra_[:max(0, MAX_SHARED_COURSES - len(both))]
            return out
        credit = lambda cid: self.courses[cid].credits_min if cid in self.courses else 3
        for r in sorted(applies, key=lambda r: (bool(_pools(r.rule)), r.category == "minor", r.allow_overlap)):
            everything = set(grades)          # "35 credits of PSYC in all" goes last: it counts what the others chose
            available = everything if r.allow_overlap else free(everything)
            if not _pools(r.rule):
                # The state is per course list, so a partly met rule still claims what it names.
                mine = everything if r.allow_overlap else unclaimed(r, everything)
                st, consumed = _rule_state(r.rule, mine, {c: credit(c) for c in everything}, grades)
                claim(r, consumed or {cid for cid in _always(r.rule) if cid in mine})
                continue
            for part in _named_parts(r.rule):         # "BSCI330, and two more BSCI": BSCI330 isn't one of the two
                _, mine = _rule_state(part, available if r.allow_overlap else unclaimed(r, everything),
                                      {c: credit(c) for c in everything}, grades)
                available = available - mine
                claim(r, mine)
            for pool in _pools(r.rule):
                target = pool.n if pool.n is not None else pool.credits
                size = (lambda ids: len(ids)) if pool.n is not None else (lambda ids: sum(map(credit, ids)))
                mine = [cid for cid in sorted(available, key=lambda x: _pool_order(pool, x))
                        if pool_matches(pool, cid) and _met(cid, pool.min_grade, grades)
                        and not (cid.endswith("H") and cid[:-1] in available)]
                if size(mine) < target and not r.allow_overlap:
                    mine += [cid for cid in shareable(r, pool) if cid not in mine]
                while len(mine) > 1 and size(mine[:-1]) >= target:
                    mine.pop()
                if size(mine) < target:
                    base = {**grades, **dict.fromkeys(self._added(list(grades), grades, plannable), "A+")}
                    needs_upper = _needs_upper(_side(r)) and upper(_side(r)) < MINOR_UPPER_CREDITS
                    options = sorted((cid for cid, c in self.courses.items()
                                      if pool_matches(pool, cid) and cid not in grades and plannable(cid)
                                      and (cid in (pool.include or [])
                                           or any(p.endswith("+") and pattern_matches(p, cid) for p in pool.patterns or [])
                                           or (c.credits_min >= 3 and not _IRREGULAR_RE.match(cid)))),
                                     key=lambda cid: (_dead_end(cid, self.courses, grades), cid[4] > "4",
                                                      needs_upper and cid[4] < "3", _pool_order(pool, cid)[0],
                                                      bool(_IRREGULAR_RE.match(cid)), len(self._added([cid], base, plannable)), len(cid) > 7, -len(self.courses[cid].semesters_offered), cid))
                    for cid in options:
                        if size(mine) >= target:
                            break
                        # Not two courses that only give credit once, like MATH240 and MATH461.
                        if any(self._repeats(cid, other) for other in grades):
                            continue
                        # A wildcard shouldn't pick another version of a course the plan has, or ENGL101 as an elective.
                        if cid not in (pool.include or []) and (cid[4] > "4" or cid[4] == "1" and any(p.endswith("***") for p in pool.patterns or [])
                                                                or any(cid[:7] == other[:7] for other in grades)):
                            continue
                        mine.append(cid)
                        wanted.append(cid)
                        grades[cid] = "A+"
                if size(mine) < target:
                    issues.append(Issue(severity="warning", code="RULE_UNVERIFIED", requirement_id=r.requirement_id,
                                        message=f"{r.name}: there aren't enough matching courses in the catalog data"))
                claim(r, mine)
                available = available - set(mine)
        for minor in sorted({_side(r) for r in applies if _needs_upper(_side(r))}):
            choices = any(_has_choice(r.rule) for r in applies if r.program == minor)
            if choices and upper(minor) < MINOR_UPPER_CREDITS:
                name = next(r.name.split(":")[0] for r in applies if r.program == minor)
                issues.append(Issue(severity="warning", code="RULE_UNVERIFIED",
                                    message=f"Upper level: a minor needs at least {MINOR_UPPER_CREDITS} credits at the 300 level or above, and "
                                            f"this plan has {upper(minor):g} for the {name}. Choose its remaining courses with that in mind"))
        for minor in sorted(k for k in claimed if k):
            both = sorted(claimed[minor] & claimed.get("", set()))
            if len(both) > MAX_SHARED_COURSES:
                name = next(r.name.split(":")[0] for r in applies if r.program == minor)
                issues.append(Issue(severity="warning", code="RULE_UNVERIFIED",
                                    message=f"Shared courses: this plan counts {', '.join(both)} for both your major and the {name}, "
                                            "but UMD allows two. Ask the minor's advisor what can take the place of the others"))
        return issues

    def _repeats(self, a, b):
        """True if UMD gives credit for only one of these. Often just one of the two courses says so."""
        return any(x in self.courses and _same_credit(self.courses[x], y) for x, y in ((a, b), (b, a)))

    def _drop_repeats(self, applies, have, wanted, plannable):
        """Take out a course that repeats another one in the plan, or that a calculus course covers, when every rule and prerequisite is still met
        without it. Each requirement picks on its own, so one can choose PERS102 where another needs PERS104."""
        def state(rule, ids):
            grades = {**have, **dict.fromkeys(ids, "A+")}
            return _rule_state(rule, set(grades), {c: self.courses[c].credits_min for c in grades if c in self.courses}, grades)[0]

        def parts(rule):
            return [p for ch in rule.children for p in parts(ch)] if rule.kind == "all_of" else [rule]

        def unmet(ids):
            """The requirements these courses can't meet when each course counts once."""
            left, out = {}, set()
            for r in _specific_first(applies):
                open_ = left.setdefault(_side(r), {*have, *ids})
                grades = {**have, **dict.fromkeys(ids, "A+")}
                got, used = _rule_state(r.rule, {*have, *ids} if r.allow_overlap else open_,
                                        {c: self.courses[c].credits_min for c in grades if c in self.courses}, grades)
                if got == "unsatisfied":
                    out.add(r.requirement_id)
                elif not r.allow_overlap:
                    open_ -= used
            return out

        def fine_without(cid):
            left = [x for x in wanted if x != cid]
            grades = {**have, **dict.fromkeys(left, "A+")}
            return (unmet(left) <= unmet(wanted) and all(state(p, left) == "satisfied" for r in applies for p in [r.rule, *parts(r.rule)]
                        if state(p, wanted) == "satisfied")
                    and not any(_prereq_courses(self.courses[x].prereq_tree, {k: g for k, g in grades.items() if k != x},
                                                self.courses, plannable) for x in left if x in self.courses))

        for a in list(wanted):
            if (a in wanted and any(self._repeats(a, b) or b in _COVERED.get(a, ()) for b in wanted if b != a)
                    and fine_without(a)):
                wanted.remove(a)

    def _added(self, courses, have, plannable):
        """Every prerequisite these courses would add to a plan that has `have`, and the prerequisites of those."""
        out, queue = {}, list(courses)
        while queue:
            course = self.courses.get(queue.pop())
            if course is None:
                continue
            planned = {**have, **dict.fromkeys(out, "A+")}
            for pre in _prereq_courses(course.prereq_tree, planned, self.courses, plannable):
                if pre in self.courses and pre not in out:
                    out[pre] = "A+"
                    queue.append(pre)
        return list(out)

    def _chains(self, courses):
        """For each course, how many terms of later courses wait on it, one after another."""
        after = {cid: [] for cid in courses}
        for cid in courses:
            tree = self.courses[cid].prereq_tree
            for pre in _tree_courses(tree) if tree else ():
                for x in {pre, *_REPLACED.get(pre, ())} & after.keys() - {cid}:
                    after[x].append((cid, pre in _concurrent(tree)))
        length = {}

        def walk(cid, seen=()):
            if cid in seen:
                return 0
            if cid not in length:
                length[cid] = max((walk(n, (*seen, cid)) + (not together) for n, together in after[cid]), default=0)
            return length[cid]
        for cid in courses:
            walk(cid)
        return length

    def _too_early(self, profile, terms):
        """A test for courses to hold back: 400-level courses before junior year, and Professional Writing before
        there has been room for Academic Writing. Based on credits earned, at about 15 a term."""
        earned = sum(t.credits or 3 for t in {t.course_id: t for t in profile.courses}.values())
        standing = {t: earned + 15 * i for i, t in enumerate(terms)}

        def early(cid, term):
            tree = self.courses[cid].prereq_tree
            if tree is None and cid[4] in "34":           # prerequisites unknown: not in the first two years
                return standing[term] < 60
            wording = " ".join(_texts(tree)).lower() if tree else ""
            if "academic writing" in wording or "professional writing" in wording:
                return standing[term] < 45
            return cid[4] == "4" and standing[term] < 45
        return early

    def _schedule(self, profile, assumed, remaining, unlocks, terms, req, caps, dept, early=lambda cid, term: False,
                  strict=False):
        """Place courses term by term, at most caps[term] courses in the major's department and
        max_credits_per_term credits a term. Returns the semesters and the courses that didn't fit before graduation.
        strict goes back to the top of the ranking after every pick, so a course that only waited on a corequisite
        gets its place before less urgent ones."""
        semesters, assumed, remaining = [], list(assumed), list(remaining)
        for term in terms:
            done = {cid: t.grade for cid, t in _best_attempts(assumed).items()}
            chosen, total = [], 0.0
            ranked = sorted((_offer_rank(self.courses[cid], term, terms), -unlocks[cid], cid)
                            for cid in remaining
                            if _offer_rank(self.courses[cid], term, terms) is not None and not early(cid, term))
            limit = req.max_credits_per_term
            if term == terms[0] and self.gen_ed and "FSAW" in self._gen_ed_needs(profile, []).missing_codes():
                limit = max(limit - 3, 12)                # room for Academic Writing in the first term
            # Two passes: the second adds courses that may be taken alongside one just chosen.
            order, at = ranked if strict else ranked + ranked, 0
            while at < len(order):
                rank, _, cid = order[at]
                at += 1
                if any(pc.course_id == cid for pc in chosen):
                    continue
                snapshot = StudentProfile(courses=assumed + _together(pc.course_id for pc in chosen),
                                          programs=profile.programs)
                course = self.courses[cid]
                res = self._check(cid, snapshot)
                partner = None
                if res.status == "not_eligible":
                    partner = self._partner(cid, remaining, chosen, assumed, profile, term, terms, req, total)
                    if partner:
                        res = self._check(cid, self._with(assumed, profile, chosen, [partner]))
                # Permission, a condition about the student, or a catalog note code can't read. The course
                # is still planned once its prerequisite courses are done, and validate warns about it.
                # So is a course whose prerequisites aren't published yet, which `early` keeps out of the first years.
                only_permission = course.prereq_tree is None or (res.status == "unknown"
                                   and all(b.kind in ("permission_required", "restriction") for b in res.blockers))
                if res.status != "eligible" and not only_permission:
                    continue                    # an unparsed prerequisite is never planned
                if only_permission and _prereq_courses(course.prereq_tree, done, self.courses):
                    continue                    # "X and Y, or permission": wait until X and Y are done
                if total + course.credits_min > limit:
                    continue
                if dept and cid.startswith(dept) and sum(pc.course_id.startswith(dept) for pc in chosen) >= caps[term]:
                    continue
                chosen.append(PlannedCourse(course_id=cid, credits=course.credits_min,
                                            offering_confirmed=(rank == 0)))
                total += course.credits_min
                if partner:
                    other = self.courses[partner]
                    chosen.append(PlannedCourse(course_id=partner, credits=other.credits_min,
                                                offering_confirmed=term in other.semesters_offered))
                    total += other.credits_min
                if strict:
                    at = 0
            if chosen:
                semesters.append(PlannedSemester(term=term, label=_label(term), courses=chosen))
                placed = {pc.course_id for pc in chosen}
                remaining = [cid for cid in remaining if cid not in placed]
                assumed += [TakenCourse(course_id=pc.course_id, grade="A+", credits=pc.credits) for pc in chosen]
        return semesters, remaining

    def _with(self, assumed, profile, chosen, more):
        return StudentProfile(courses=list(assumed) + _together([pc.course_id for pc in chosen] + more),
                              programs=profile.programs)

    def _partner(self, cid, remaining, chosen, assumed, profile, term, terms, req, total):
        """A course that has to be taken in the same term as `cid`, when each asks for the other (CHEM276 and
        its lab CHEM277). Neither is ever eligible alone, so they are only scheduled as a pair."""
        placed = {pc.course_id for pc in chosen}
        for other in _concurrent(self.courses[cid].prereq_tree):
            if (other not in remaining or other in placed or other == cid
                    or cid not in _concurrent(self.courses[other].prereq_tree)
                    or _offer_rank(self.courses[other], term, terms) is None
                    or total + self.courses[cid].credits_min + self.courses[other].credits_min > req.max_credits_per_term):
                continue
            if all(self._check(a, self._with(assumed, profile, chosen, [b])).status != "not_eligible"
                   for a, b in ((cid, other), (other, cid))):
                return other
        return None

    def _add_electives(self, profile, have, wanted, plannable):
        """Upper-level electives ("six credits from CMSC3XX or CMSC4XX excluding ..."). A course
        counts as an elective only if no other requirement of the student's programs names it.
        Courses the student's track lists as options come first, then courses other tracks list,
        then the department's other 400-level courses, most often offered first.
        Electives are only chosen if their prerequisites are already met or planned."""
        reqs = [r for r in self.requirements if r.program is None or r.program in profile.programs]
        # Courses used by a requirement that doesn't share courses can't also be electives. Courses for a
        # requirement that does share them (allow_overlap, like "two more areas") can.
        named = set().union(*(_named(r.rule) for r in reqs if not r.allow_overlap)) if reqs else set()
        track_courses = {cid for r in self.requirements for cid in _named(r.rule)}   # listed by any track
        for r in reqs:
            parsed = _elective_rule(r.rule)
            if parsed is None:
                continue
            credits, dept, excluded = parsed
            listed = _named(r.rule) | {cid for other in reqs if other.program == r.program for cid in _named(other.rule)}
            counted = 0.0
            for cid in list(have) + wanted:
                if _is_upper(cid, dept) and cid not in named and cid not in excluded and cid in self.courses:
                    counted += self.courses[cid].credits_min
            planned = {**have, **{w: "A+" for w in wanted}}
            pool = sorted((cid for cid, c in self.courses.items()
                           if cid.startswith(dept + "4") and cid not in planned and cid not in excluded
                           and plannable(cid)
                           and not _prereq_courses(c.prereq_tree, planned, self.courses, plannable)),
                          key=lambda cid: (cid not in listed, cid not in track_courses,
                                           -len(self.courses[cid].semesters_offered), cid))
            for cid in pool:
                if counted >= credits:
                    break
                wanted.append(cid)
                named.add(cid)                 # one course fills one requirement
                counted += self.courses[cid].credits_min
