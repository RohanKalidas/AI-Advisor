"""Pod 4 plan validator. Pod 4 writes the real one and must pass tests/test_plans.py.

validate() ignores any issues, checks_run or requirement_status the caller sent and recomputes
all of them from the plan and the catalog data. Planning assumes in-progress and earlier-planned
courses will be passed (grade "A+"). An offering counts as confirmed only if the term is in
Course.semesters_offered. Requirements apply when their program is in profile.programs
(or they have no program).
"""

from contract import (REQUIRED_CHECKS, Course, Issue, Plan, PlanRequest, PlannedCourse, PlannedSemester,
                      Requirement, StudentProfile, TakenCourse)
from reference.prereq import ReferenceEvaluator, GRADES, grade_meets


def _rule_state(rule, have, credits):
    k = rule.kind
    if k in ("text", "dynamic_ulc"):
        return "unverified"
    if k == "course":
        if rule.course_id not in have:
            return "unsatisfied"
        if rule.min_grade is None:
            return "satisfied"
        grade = have[rule.course_id]
        if grade not in GRADES or rule.min_grade not in GRADES:
            return "unverified"          # missing, P/T, or unusual grade: can't tell
        return "satisfied" if grade_meets(grade, rule.min_grade) else "unsatisfied"
    kids = [_rule_state(ch, have, credits) for ch in rule.children]
    if k == "all_of":
        return "unsatisfied" if "unsatisfied" in kids else "unverified" if "unverified" in kids else "satisfied"
    if k == "any_of":
        return "satisfied" if "satisfied" in kids else "unverified" if "unverified" in kids else "unsatisfied"
    if k == "n_of":
        got = kids.count("satisfied")
        return "satisfied" if got >= rule.n else "unverified" if got + kids.count("unverified") >= rule.n else "unsatisfied"
    if k != "credits_of":
        return "unverified"
    # credits_of: sum the credits of satisfied course children
    got = sum(credits.get(ch.course_id, 0) for ch, st in zip(rule.children, kids) if st == "satisfied" and ch.kind == "course")
    maybe = sum(credits.get(ch.course_id, 0) for ch, st in zip(rule.children, kids) if st != "unsatisfied" and ch.kind == "course")
    return "satisfied" if got >= rule.credits else "unverified" if maybe >= rule.credits else "unsatisfied"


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
    """True if a prerequisite tree can't be satisfied by code alone (unparsed, or a permission-type node)."""
    if node is None or node.kind == "other":
        return True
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

class Planner:
    def __init__(self, courses: list[Course], requirements: list[Requirement]):
        self.courses = {c.course_id: c for c in courses}
        self.requirements = requirements
        self.evaluator = ReferenceEvaluator(courses)

    def validate(self, profile: StudentProfile, plan: Plan, max_credits: float = 18) -> Plan:
        issues, out = [], []
        skipped = set()    # checks that could not be fully performed
        assumed = [t.model_copy(update={"status": "completed", "grade": "A+" if t.status == "in_progress" else t.grade})
                   for t in profile.courses]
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

        have = {t.course_id: t.grade for t in assumed}
        credit_map = {}
        for t in assumed:
            cat = self.courses.get(t.course_id)
            if t.credits is not None:
                credit_map[t.course_id] = t.credits        # what the student actually recorded
            elif cat is not None:
                credit_map[t.course_id] = cat.credits_min  # never overstate earned credits
        status = {}
        for req in self.requirements:
            if req.program is not None and req.program not in profile.programs:
                continue
            st = "unverified" if not req.verified else _rule_state(req.rule, have, credit_map)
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
        assumed = [t.model_copy(update={"status": "completed",
                                        "grade": "A+" if t.status == "in_progress" else t.grade})
                   for t in profile.courses]
        have = {t.course_id: t.grade for t in assumed}
        terms = _terms_between(req.start_term, req.effective_graduation_term)

        def plannable(cid):
            """Worth choosing: in the catalog, offered in the window, no unparsed or permission prerequisite."""
            course = self.courses.get(cid)
            return (course is not None and not _has_other(course.prereq_tree)
                    and any(t in course.semesters_offered for t in terms))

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
            for cid in sorted(remaining, key=lambda x: (-unlocks[x], x)):
                course = self.courses[cid]
                if term not in course.semesters_offered:
                    continue                                         # only confirmed offerings
                if self.evaluator.check(cid, snapshot).status != "eligible":
                    continue                                         # unknown is never eligible
                if total + course.credits_min > req.max_credits_per_term:
                    continue
                chosen.append(PlannedCourse(course_id=cid, credits=course.credits_min,
                                            offering_confirmed=True))
                total += course.credits_min
            if chosen:
                semesters.append(PlannedSemester(term=term, label=_label(term), courses=chosen))
                placed = {pc.course_id for pc in chosen}
                remaining = [cid for cid in remaining if cid not in placed]
                assumed += [TakenCourse(course_id=pc.course_id, grade="A+", credits=pc.credits) for pc in chosen]
        return self.validate(profile, Plan(semesters=semesters), max_credits=req.max_credits_per_term)