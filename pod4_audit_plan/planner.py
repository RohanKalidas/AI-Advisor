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
                      Requirement, StudentProfile, TakenCourse, pool_matches)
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
        for ch in getattr(rule, "children", []):
            st, cons = _rule_state(ch, curr_avail, credits_map, grades)
            statuses.append(st)
            if st == "unsatisfied":
                return "unsatisfied", set()
            curr_avail -= cons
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


def _specific_first(requirements):
    """Requirements that name their courses, then ones that accept any course of a kind, so "any
    400-level elective" never uses up a course that something else needs by name."""
    return sorted(requirements, key=lambda r: bool(_pools(r.rule)))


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
        return [] if _met(node.course_id, node.min_grade, have) else [node.course_id]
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


def _pick_courses(rule, have, prefer=lambda cid: True, extra=lambda cid: 0, dept="CMSC"):
    """Courses to add so this rule can be met. Handles course lists, including groups inside
    groups (for example "two of these four areas"). Text, dynamic_ulc and credits_of rules add
    nothing here; validate reports them. Pools are filled afterwards by Planner._fill_pools. extra(cid) is how many more courses cid's prerequisites
    would add."""
    k = rule.kind
    if k == "course":
        return [] if _met(rule.course_id, rule.min_grade, have) else [rule.course_id]
    if k == "all_of":
        return [cid for ch in rule.children for cid in _pick_courses(ch, have, prefer, extra, dept)]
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
        if picks:
            options.append((not all(prefer(c) for c in picks), len(picks) + sum(extra(c) for c in picks),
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
    return [d for d in rule.depts or []] if rule.kind == "pool" else [d for ch in rule.children for d in _pool_depts(ch)]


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
                    res = self.evaluator.check(pc.course_id, snapshot)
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

        for req in _specific_first(self.requirements):
            if req.program is not None and req.program not in profile.programs:
                continue

            if not req.verified:
                st = "unverified"
            else:
                st, consumed = _rule_state(req.rule, have, credit_map, grades)
                if st == "satisfied" and not getattr(req, "allow_overlap", False):
                    have -= consumed
                    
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
        profile = req.profile
        assumed = _assumed(profile.courses)
        have = {cid: t.grade for cid, t in _best_attempts(assumed).items()}
        terms = _terms_between(req.start_term, req.effective_graduation_term)

        def plannable(cid):
            """Worth choosing: in the catalog, offered in the window, no unparsed or permission prerequisite."""
            course = self.courses.get(cid)
            return (course is not None and not _has_other(course.prereq_tree)
                    and any(_offer_rank(course, t, terms) in (0, 1) for t in terms))

        applies = [r for r in self.requirements if r.program is None or r.program in profile.programs]
        known = {r.program for r in self.requirements}
        missing = [p for p in profile.programs if p.endswith("-major") and p not in known]
        if missing and not any(r.category == "major" for r in applies):
            names = ", ".join(p.removesuffix("-major").replace("-", " ") for p in missing)
            gen_eds, extra_issues = self._add_gen_eds(req, [], terms)
            return Plan(semesters=gen_eds, issues=[Issue(
                severity="error", code="REQUIREMENT_UNMET",
                message=f"TerpAdvisr doesn't have the degree requirements for {names} yet, so this isn't a full plan. "
                        "Course and prerequisite questions still work")] + extra_issues)
        dept = _major_dept(applies)
        must = {cid for r in applies if r.rule.kind in ("course", "all_of")
                for cid in _pick_courses(r.rule, have, plannable, dept=dept or "")}      # courses every plan includes

        def extra(cid):
            """How many courses this course's prerequisites would add beyond the courses every plan
            already includes, so options with fewer extra prerequisites win."""
            course = self.courses.get(cid)
            if course is None:
                return 0
            planned = {**have, **{m: "A+" for m in must}, cid: "A+"}
            return len(_prereq_courses(course.prereq_tree, planned, self.courses, plannable))

        wanted = []
        for r in self.requirements:
            if r.program is not None and r.program not in profile.programs:
                continue
            for cid in _pick_courses(r.rule, have, plannable, extra, dept or ""):
                if cid not in wanted:
                    wanted.append(cid)
        short = self._fill_pools(applies, have, wanted, plannable, extra)
        queue = list(wanted)                  # also add prerequisites that no requirement lists
        while queue:
            course = self.courses.get(queue.pop(0))
            if course is None:
                continue
            planned = {**have, **{w: "A+" for w in wanted}}
            for pre in _prereq_courses(course.prereq_tree, planned, self.courses, plannable):
                if pre in self.courses and pre not in wanted:
                    wanted.append(pre)
                    queue.append(pre)
        self._add_electives(profile, have, wanted, plannable)
        remaining = [cid for cid in wanted if cid in self.courses]   # can't plan unknown courses
        unlocks = {cid: sum(_mentions(self.courses[o].prereq_tree, cid) for o in remaining if o != cid)
                   for cid in remaining}
                   
        caps = {t: MAJOR_COURSES_PER_TERM for t in terms}  # 2 courses a term in the major to start
        semesters, left = self._schedule(profile, assumed, remaining, unlocks, terms, req, caps, dept)
        while left:                                        # can't finish by graduation: allow one more
            best = None                                    # major course in the term where it helps most
            for t in terms:
                if caps[t] >= MAX_MAJOR_COURSES_PER_TERM:
                    continue
                trial = {**caps, t: caps[t] + 1}
                sems, rest = self._schedule(profile, assumed, remaining, unlocks, terms, req, trial, dept)
                key = (len(rest), caps[t])                 # fits the most, then the lightest term
                if len(rest) < len(left) and (best is None or key < best[0]):
                    best = (key, trial, sems, rest)
            if best is None:
                break                                      # more courses a term wouldn't help
            _, caps, semesters, left = best
        semesters, gen_ed_issues = self._add_gen_eds(req, semesters, terms, dept, applies)
        short += gen_ed_issues
        plan = self.validate(profile, Plan(semesters=semesters), max_credits=req.max_credits_per_term)
        # Never drop a needed course silently: a plan missing one must not look fine.
        dropped = [Issue(severity="error", code="REQUIREMENT_UNMET", course_id=cid,
                         message=f"{cid} is needed but couldn't be scheduled by "
                                 f"{_label(terms[-1]) if terms else 'graduation'}")
                   for cid in left]
        dropped += [Issue(severity="warning", code="RULE_UNVERIFIED", course_id=cid,
                          message=f"{cid} is needed but isn't in the catalog data, so it isn't in this plan")
                    for cid in wanted if cid not in self.courses]
        dropped += short
        return plan.model_copy(update={"issues": plan.issues + dropped})

    def _gen_ed_needs(self, profile, semesters):
        major = [r for r in self.requirements if r.category == "major" and r.program in profile.programs]
        required = {cid for r in major if r.rule.kind in ("course", "all_of") for cid in _named(r.rule)}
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
        issues, used = [], set()
        grades = {**have, **{cid: "A+" for cid in wanted}}
        credit = lambda cid: self.courses[cid].credits_min if cid in self.courses else 3
        for r in _specific_first(applies):
            everything = set(grades)
            available = everything - used
            if not _pools(r.rule):
                if not r.allow_overlap:
                    # The state is per course list, so a partly met rule still claims what it names.
                    st, consumed = _rule_state(r.rule, available, {c: credit(c) for c in everything}, grades)
                    used |= consumed
                continue
            for pool in _pools(r.rule):
                target = pool.n if pool.n is not None else pool.credits
                size = (lambda ids: len(ids)) if pool.n is not None else (lambda ids: sum(map(credit, ids)))
                mine = [cid for cid in sorted(available, key=lambda x: _pool_order(pool, x))
                        if pool_matches(pool, cid) and _met(cid, pool.min_grade, grades)
                        and not (cid.endswith("H") and cid[:-1] in available)]
                while len(mine) > 1 and size(mine[:-1]) >= target:
                    mine.pop()
                if size(mine) < target:
                    options = sorted((cid for cid, c in self.courses.items()
                                      if pool_matches(pool, cid) and cid not in grades and c.credits_min >= 3
                                      and not _IRREGULAR_RE.match(cid) and plannable(cid)),
                                     key=lambda cid: (_pool_order(pool, cid)[0], extra(cid),
                                                      -len(self.courses[cid].semesters_offered), cid))
                    for cid in options:
                        if size(mine) >= target:
                            break
                        # Not two courses that only give credit once, like MATH240 and MATH461.
                        if any(_same_credit(self.courses[cid], other) for other in grades):
                            continue
                        mine.append(cid)
                        wanted.append(cid)
                        grades[cid] = "A+"
                if size(mine) < target:
                    issues.append(Issue(severity="warning", code="RULE_UNVERIFIED", requirement_id=r.requirement_id,
                                        message=f"{r.name}: there aren't enough matching courses in the catalog data"))
                if not r.allow_overlap:
                    used |= set(mine)
                available = available - set(mine)
        return issues

    def _schedule(self, profile, assumed, remaining, unlocks, terms, req, caps, dept):
        """Place courses term by term, at most caps[term] courses in the major's department and
        max_credits_per_term credits a term. Returns the semesters and the courses that didn't fit before graduation."""
        semesters, assumed, remaining = [], list(assumed), list(remaining)
        for term in terms:
            done = {cid: t.grade for cid, t in _best_attempts(assumed).items()}
            chosen, total = [], 0.0
            ranked = sorted((_offer_rank(self.courses[cid], term, terms), -unlocks[cid], cid)
                            for cid in remaining
                            if _offer_rank(self.courses[cid], term, terms) is not None)
            # Two passes: the second adds courses that may be taken alongside one just chosen.
            for rank, _, cid in ranked + ranked:
                if any(pc.course_id == cid for pc in chosen):
                    continue
                snapshot = StudentProfile(courses=assumed + _together(pc.course_id for pc in chosen),
                                          programs=profile.programs)
                course = self.courses[cid]
                res = self.evaluator.check(cid, snapshot)
                # Permission, a condition about the student, or a catalog note code can't read. The course
                # is still planned once its prerequisite courses are done, and validate warns about it.
                only_permission = (res.status == "unknown"
                                   and all(b.kind in ("permission_required", "restriction") for b in res.blockers))
                if res.status != "eligible" and not only_permission:
                    continue                    # an unparsed prerequisite is never planned
                if only_permission and _prereq_courses(course.prereq_tree, done, self.courses):
                    continue                    # "X and Y, or permission": wait until X and Y are done
                if total + course.credits_min > req.max_credits_per_term:
                    continue
                if dept and cid.startswith(dept) and sum(pc.course_id.startswith(dept) for pc in chosen) >= caps[term]:
                    continue
                chosen.append(PlannedCourse(course_id=cid, credits=course.credits_min,
                                            offering_confirmed=(rank == 0)))
                total += course.credits_min
            if chosen:
                semesters.append(PlannedSemester(term=term, label=_label(term), courses=chosen))
                placed = {pc.course_id for pc in chosen}
                remaining = [cid for cid in remaining if cid not in placed]
                assumed += [TakenCourse(course_id=pc.course_id, grade="A+", credits=pc.credits) for pc in chosen]
        return semesters, remaining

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
