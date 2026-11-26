"""Pod 4 plan validator. Pod 4 writes the real one and must pass tests/test_plans.py.

validate() ignores any issues, checks_run or requirement_status the caller sent and recomputes
all of them from the plan and the catalog data. Planning assumes in-progress and earlier-planned
courses will be passed (grade "A+"). An offering counts as confirmed only if the term is in
Course.semesters_offered. Requirements apply when their program is in profile.programs
(or they have no program).
"""
from contract import (REQUIRED_CHECKS, Course, Issue, Plan, Requirement, StudentProfile, TakenCourse)
from reference.prereq import ReferenceEvaluator


def _rule_state(rule, available: set, credits_map: dict) -> tuple[str, set]:
    k = getattr(rule, "kind", None)
    if k in ("text", "dynamic_ulc"):
        return "unverified", set()
    
    if k == "course":
        if rule.course_id in available:
            return "satisfied", {rule.course_id}
        return "unsatisfied", set()

    curr_avail = available.copy()
    total_consumed = set()
    
    if k == "all_of":
        statuses = []
        for ch in getattr(rule, "children", []):
            st, cons = _rule_state(ch, curr_avail, credits_map)
            statuses.append(st)
            if st == "unsatisfied":
                return "unsatisfied", set()
            curr_avail -= cons
            total_consumed |= cons
        return ("unverified" if "unverified" in statuses else "satisfied"), total_consumed

    if k == "any_of":
        statuses = []
        for ch in getattr(rule, "children", []):
            st, cons = _rule_state(ch, available, credits_map)
            if st == "satisfied":
                return "satisfied", cons
            statuses.append(st)
        return ("unverified" if "unverified" in statuses else "unsatisfied"), set()

    if k == "n_of":
        sat_count, unver_count = 0, 0
        for ch in getattr(rule, "children", []):
            st, cons = _rule_state(ch, curr_avail, credits_map)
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
        st, cons = _rule_state(ch, curr_avail, credits_map)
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


class Planner:
    def __init__(self, courses: list[Course], requirements: list[Requirement]):
        self.courses = {c.course_id: c for c in courses}
        self.requirements = requirements
        self.evaluator = ReferenceEvaluator(courses)

    def validate(self, profile: StudentProfile, plan: Plan, max_credits: float = 18) -> Plan:
        issues, out = [], []
        assumed = [t.model_copy(update={"status": "completed", "grade": "A+" if t.status == "in_progress" else t.grade})
                   for t in profile.courses]
        for sem in sorted(plan.semesters, key=lambda s: s.term):
            snapshot = StudentProfile(courses=list(assumed), programs=profile.programs)
            fixed, total = [], 0.0
            for pc in sem.courses:
                course = self.courses.get(pc.course_id)
                credits = course.credits_max if course else pc.credits
                confirmed = bool(course) and sem.term in course.semesters_offered
                if course is None:
                    issues.append(Issue(severity="warning", code="RULE_UNVERIFIED", course_id=pc.course_id,
                                        message=f"{pc.course_id} is not in the catalog data"))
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
            assumed += [TakenCourse(course_id=pc.course_id, grade="A+") for pc in sem.courses]
            out.append(sem.model_copy(update={"courses": fixed}))

        have = {t.course_id for t in assumed}
        credit_map = {cid: c.credits_max for cid, c in self.courses.items()}
        status = {}
        
        for req in self.requirements:
            if req.program is not None and req.program not in profile.programs:
                continue
                
            if not req.verified:
                st = "unverified"
            else:
                st, consumed = _rule_state(req.rule, have, credit_map)
                if st == "satisfied" and not getattr(req, "allow_overlap", False):
                    have -= consumed
                    
            status[req.requirement_id] = st
            
            if st == "unverified":
                issues.append(Issue(severity="warning", code="RULE_UNVERIFIED", requirement_id=req.requirement_id,
                                    message=f"{req.name} is not verified or not fully encoded"))
            elif st == "unsatisfied":
                issues.append(Issue(severity="error", code="REQUIREMENT_UNMET", requirement_id=req.requirement_id,
                                    message=f"{req.name} is not satisfied by this plan"))
                                    
        return Plan(semesters=out, requirement_status=status, issues=issues, checks_run=list(REQUIRED_CHECKS))
