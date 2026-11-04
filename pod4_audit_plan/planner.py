"""Pod 4 plan validator. Pod 4 writes the real one and must pass tests/test_plans.py.

validate() ignores any issues, checks_run or requirement_status the caller sent and recomputes
all of them from the plan and the catalog data. Planning assumes in-progress and earlier-planned
courses will be passed (grade "A+"). An offering counts as confirmed only if the term is in
Course.semesters_offered. Requirements apply when their program is in profile.programs
(or they have no program).
"""
from contract import (REQUIRED_CHECKS, Course, Issue, Plan, Requirement, StudentProfile, TakenCourse)
from reference.prereq import ReferenceEvaluator


def _rule_state(rule, have, credits):
    k = rule.kind
    if k in ("text", "dynamic_ulc"):
        return "unverified"
    if k == "course":
        return "satisfied" if rule.course_id in have else "unsatisfied"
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


class Planner:
    def __init__(self, courses: list[Course], requirements: list[Requirement]):
        self.courses = {c.course_id: c for c in courses}
        self.requirements = requirements
        self.evaluator = ReferenceEvaluator(courses)

    def validate(self, profile: StudentProfile, plan: Plan, max_credits: float = 18) -> Plan:
        issues, out = [], []
        all_in_catalog = True
        taken_ids = {t.course_id for t in profile.courses}
        seen_in_plan = set()
        assumed = [t.model_copy(update={"status": "completed", "grade": "A+" if t.status == "in_progress" else t.grade})
                   for t in profile.courses]
        for sem in sorted(plan.semesters, key=lambda s: s.term):
            snapshot = StudentProfile(courses=list(assumed), programs=profile.programs)
            fixed, total = [], 0.0
            have_before = {t.course_id for t in snapshot.courses}
            same_term = {pc.course_id for pc in sem.courses}
            for pc in sem.courses:
                course = self.courses.get(pc.course_id)
                credits = course.credits_max if course else pc.credits
                confirmed = bool(course) and sem.term in course.semesters_offered
                if pc.course_id in taken_ids:
                    issues.append(Issue(severity="warning", code="RULE_UNVERIFIED", course_id=pc.course_id,
                                        message=f"{pc.course_id} is already on the student's record; repeats are not modelled"))
                elif pc.course_id in seen_in_plan:
                    issues.append(Issue(severity="warning", code="RULE_UNVERIFIED", course_id=pc.course_id,
                                        message=f"{pc.course_id} is planned more than once"))
                seen_in_plan.add(pc.course_id)
                if course is None:
                    issues.append(Issue(severity="warning", code="RULE_UNVERIFIED", course_id=pc.course_id,
                                        message=f"{pc.course_id} is not in the catalog data"))
                    all_in_catalog = False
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
                    if course.raw.coreqs and not course.coreq_ids:
                        issues.append(Issue(severity="warning", code="RULE_UNVERIFIED", course_id=pc.course_id,
                                            message=f"{pc.course_id} has corequisite text that has not been parsed"))
                    for coreq in course.coreq_ids:
                        if coreq not in have_before and coreq not in same_term:
                            issues.append(Issue(severity="error", code="PREREQ_UNMET", course_id=pc.course_id,
                                                message=f"{pc.course_id} needs corequisite {coreq} "
                                                        f"completed or planned in {sem.label}"))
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
            st = "unverified" if not req.verified else _rule_state(req.rule, have, credit_map)
            status[req.requirement_id] = st
            if st == "unverified":
                issues.append(Issue(severity="warning", code="RULE_UNVERIFIED", requirement_id=req.requirement_id,
                                    message=f"{req.name} is not verified or not fully encoded"))
            elif st == "unsatisfied":
                issues.append(Issue(severity="error", code="REQUIREMENT_UNMET", requirement_id=req.requirement_id,
                                    message=f"{req.name} is not satisfied by this plan"))
        checks_run = []
        if all_in_catalog:
            checks_run += ["prerequisites", "offerings", "credits"]
        if status:
            checks_run.append("requirements")
        return Plan(semesters=out, requirement_status=status, issues=issues, checks_run=checks_run)
