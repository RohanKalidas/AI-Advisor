"""Pod 1 prerequisite evaluator. The ONE real implementation Pods 3 and 4 call.

Rules: in-progress never counts, unless the catalog says "or concurrently enrolled"; too-low or uncomparable grade blocks; an unparsed tree or
an 'other' node gives 'unknown', never 'eligible'; a definite blocker beats an unknown one.
When the only route left is permission ("X and Y; or permission of instructor" with X or Y
missing), the result is 'not_eligible': the missing courses are blockers, and so is the
permission route, which code can't grant.
Extras over the reference: repeated attempts use the best one, and cross-listed courses
count as the same course.
"""
from contract import Blocker, Course, EligibilityResult, StudentProfile, TakenCourse

GRADES = ["F", "D-", "D", "D+", "C-", "C", "C+", "B-", "B", "B+", "A-", "A", "A+"]


def grade_meets(actual, required) -> bool:
    if required is None:
        return True
    if actual not in GRADES or required not in GRADES:
        return False
    return GRADES.index(actual) >= GRADES.index(required)


def is_permission(text) -> bool:
    """True for wording that means "ask someone": permission, approval, or "students who have taken
    comparable courses may contact the department"."""
    t = (text or "").lower()
    return any(w in t for w in ("permission", "approval", "may contact", "may request"))


def _is_ungraded_transfer(t: TakenCourse) -> bool:
    """AP/transfer credit has no letter grade (uAchieve shows "TP"). UMD only grants it for a passing
    result, so it meets a course's minimum grade, the same rule the planner uses."""
    return t.status == "transfer" and t.grade not in GRADES


def _rank(t: TakenCourse):
    """Higher is better: finished beats in-progress, then higher grade wins.
    Ungraded AP/transfer credit ranks as a C- (it meets the usual minimum)."""
    finished = t.status != "in_progress"
    if _is_ungraded_transfer(t):
        g = GRADES.index("C-")
    else:
        g = GRADES.index(t.grade) if t.grade in GRADES else -1
    return (finished, g)


class PrereqEvaluatorImpl:
    def __init__(self, courses: list[Course]):
        self.courses = {c.course_id: c for c in courses}

    def _find(self, taken: dict, course_id: str):
        """Best attempt at this course, its honors version, or any cross-listed equivalent."""
        ids = [course_id, course_id + "H"]      # the honors version (MATH141H) counts as MATH141
        course = self.courses.get(course_id)
        if course:
            ids += course.cross_listed_ids
        found = [taken[i] for i in ids if i in taken]
        return max(found, key=_rank) if found else None

    def _eval(self, node, taken):
        """Returns (state, blockers); state is 'met', 'unmet' or 'unknown'."""
        if node.kind == "course":
            t = self._find(taken, node.course_id)
            if t is not None and t.status == "in_progress" and node.concurrent_ok:
                return "met", []         # "completed or concurrently enrolled in"
            if t is None or t.status == "in_progress":
                return "unmet", [Blocker(kind="missing_course", course_id=node.course_id,
                                         required_grade=node.min_grade)]
            if not _is_ungraded_transfer(t) and not grade_meets(t.grade, node.min_grade):
                return "unmet", [Blocker(kind="grade_too_low", course_id=node.course_id,
                                         required_grade=node.min_grade, actual_grade=t.grade)]
            return "met", []

        if node.kind == "other":
            text = node.text or ""
            kind = "permission_required" if is_permission(text) else "restriction"
            return "unknown", [Blocker(kind=kind, text=text)]

        results = [self._eval(ch, taken) for ch in node.children]
        states = [s for s, _ in results]
        pick = lambda which: [b for s, bl in results if s == which for b in bl]

        if node.kind == "all_of":
            if "unmet" in states:
                return "unmet", pick("unmet")
            if "unknown" in states:
                return "unknown", pick("unknown")
            return "met", []

        # any_of
        if "met" in states:
            return "met", []
        if "unknown" in states:
            unknown = pick("unknown")
            if "unmet" in states and all(b.kind == "permission_required" for b in unknown):
                # "X and Y; or permission of instructor" with X or Y missing: the only open route
                # is permission, which code can't grant. Report the missing courses (not eligible
                # yet) and keep the permission route as a blocker so it can be mentioned.
                return "unmet", pick("unmet") + unknown
            return "unknown", unknown
        return "unmet", pick("unmet")

    def check(self, course_id: str, profile: StudentProfile) -> EligibilityResult:
        course = self.courses.get(course_id)
        if course is None:
            return EligibilityResult(course_id=course_id, status="unknown",
                                     blockers=[Blocker(kind="unparsed",
                                                       text="course not found in catalog data")])
        if course.prereq_tree is None:
            return EligibilityResult(course_id=course_id, status="unknown",
                                     blockers=[Blocker(kind="unparsed", text=course.raw.prereqs or "")],
                                     notes=self._notes(course))
        taken = {}
        for t in profile.courses:
            if t.course_id not in taken or _rank(t) > _rank(taken[t.course_id]):
                taken[t.course_id] = t
        state, blockers = self._eval(course.prereq_tree, taken)
        status = {"met": "eligible", "unmet": "not_eligible", "unknown": "unknown"}[state]
        return EligibilityResult(course_id=course_id, status=status,
                                 blockers=[] if state == "met" else blockers,
                                 notes=self._notes(course))

    def _notes(self, course):
        r = (course.raw.restrictions or "").strip()
        return [r] if r else []
