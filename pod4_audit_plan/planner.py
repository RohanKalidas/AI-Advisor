"""Pod 4 plan validator. Pod 4 writes the real one and must pass tests/test_plans.py.

validate() ignores any issues, checks_run or requirement_status the caller sent and recomputes
all of them from the plan and the catalog data. Planning assumes in-progress and earlier-planned
courses will be passed (grade "A+"). An offering counts as confirmed only if the term is in
Course.semesters_offered. Requirements apply when their program is in profile.programs
(or they have no program).
"""

from contract import (REQUIRED_CHECKS, Course, Issue, Plan, PlanRequest, PlannedCourse, PlannedSemester,
                      Requirement, StudentProfile, TakenCourse)
from pod1_data_graph.evaluator import PrereqEvaluatorImpl, GRADES, grade_meets, _rank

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


def _has_other(node):
    """True if a prerequisite tree has a part code can't check, other than a permission requirement
    (those can still be planned, with a warning)."""
    if node is None:
        return True
    if node.kind == "other":
        return not any(w in (node.text or "").lower() for w in ("permission", "approval"))
    return any(_has_other(ch) for ch in node.children)


def _prereq_courses(node, have, courses, prefer=lambda cid: True):
    """Course ids that would have to be added so this prerequisite tree can be met.
    Unparsed trees and 'other' nodes add nothing; the evaluator reports those as unknown."""
    if node is None or node.kind == "other":
        return []
    if node.kind == "course":
        return [] if _met(node.course_id, node.min_grade, have) else [node.course_id]
    if node.kind == "all_of":
        return [cid for ch in node.children for cid in _prereq_courses(ch, have, courses, prefer)]
    options = [_prereq_courses(ch, have, courses, prefer) for ch in node.children]   # any_of
    if any(not o and ch.kind != "other" for o, ch in zip(options, node.children)):
        return []                                                                # one branch already met
    for o in options:                                      # first branch we can actually schedule
        if o and all(cid in courses and prefer(cid) for cid in o):
            return o
    for o in options:                                      # nothing schedulable: fall back to the first
        if o and all(cid in courses for cid in o):         # known branch so validate reports the failure
            return o
    return []


def _pick_courses(rule, have, prefer=lambda cid: True):
    """Courses to add so this rule can be met. First version handles plain course lists only;
    text, dynamic_ulc and credits_of rules add nothing, and validate reports them."""
    k = rule.kind
    if k == "course":
        return [] if _met(rule.course_id, rule.min_grade, have) else [rule.course_id]
    if k == "all_of":
        return [cid for ch in rule.children for cid in _pick_courses(ch, have, prefer)]
    kids = [ch for ch in rule.children if ch.kind == "course"]
    open_ = [ch.course_id for ch in kids if not _met(ch.course_id, ch.min_grade, have)]
    open_.sort(key=lambda cid: not prefer(cid))      # schedulable options first, listed order otherwise
    if k == "any_of":
        return [] if not kids or len(open_) < len(kids) else [open_[0]]
    if k == "n_of":
        need = rule.n - (len(kids) - len(open_))
        return open_[:max(need, 0)]
    return []

# Rohan to confirm: may generate guess a term for a course that has no history in that season?
PLACE_WITHOUT_SAME_SEASON_HISTORY = True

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

class Planner:
    def __init__(self, courses: list[Course], requirements: list[Requirement]):
        self.courses = {c.course_id: c for c in courses}
        self.requirements = requirements
        self.evaluator = PrereqEvaluatorImpl(courses)

    def validate(self, profile: StudentProfile, plan: Plan, max_credits: float = 18) -> Plan:
        issues, out = [], []
        skipped = set()    # checks that could not be fully performed
        assumed = _assumed(profile.courses)
        for sem in sorted(plan.semesters, key=lambda s: s.term):
            snapshot = StudentProfile(courses=list(assumed), programs=profile.programs)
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
                    elif res.status == "unknown":
                        issues.append(Issue(severity="warning", code="RULE_UNVERIFIED", course_id=pc.course_id,
                                            message=f"{pc.course_id} prerequisites cannot be checked by code ({kinds})"))
                total += credits
                fixed.append(pc.model_copy(update={"credits": credits, "offering_confirmed": confirmed}))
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
        
        for req in self.requirements:
            if req.program is not None and req.program not in profile.programs:
                continue
                
            if not req.verified:
                st = "unverified"
            else:
                st, consumed = _rule_state(req.rule, have, credit_map, grades)
                if st == "satisfied" and not getattr(req, "allow_overlap", False):
                    have -= consumed
                    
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

        wanted = []
        for r in self.requirements:
            if r.program is not None and r.program not in profile.programs:
                continue
            for cid in _pick_courses(r.rule, have, plannable):
                if cid not in wanted:
                    wanted.append(cid)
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
        remaining = [cid for cid in wanted if cid in self.courses]   # can't plan unknown courses
        unlocks = {cid: sum(_mentions(self.courses[o].prereq_tree, cid) for o in remaining if o != cid)
                   for cid in remaining}
                   
        semesters = []        
        for term in terms:
            snapshot = StudentProfile(courses=list(assumed), programs=profile.programs)
            chosen, total = [], 0.0
            ranked = sorted((_offer_rank(self.courses[cid], term, terms), -unlocks[cid], cid)
                            for cid in remaining
                            if _offer_rank(self.courses[cid], term, terms) is not None)
            for rank, _, cid in ranked:
                course = self.courses[cid]
                res = self.evaluator.check(cid, snapshot)
                only_permission = (res.status == "unknown"
                                   and all(b.kind == "permission_required" for b in res.blockers))
                if res.status != "eligible" and not only_permission:
                    continue                    # unknown is never eligible, except when only permission is missing
                if total + course.credits_min > req.max_credits_per_term:
                    continue
                chosen.append(PlannedCourse(course_id=cid, credits=course.credits_min,
                                            offering_confirmed=(rank == 0)))
                total += course.credits_min
            if chosen:
                semesters.append(PlannedSemester(term=term, label=_label(term), courses=chosen))
                placed = {pc.course_id for pc in chosen}
                remaining = [cid for cid in remaining if cid not in placed]
                assumed += [TakenCourse(course_id=pc.course_id, grade="A+", credits=pc.credits) for pc in chosen]
        return self.validate(profile, Plan(semesters=semesters), max_credits=req.max_credits_per_term)


