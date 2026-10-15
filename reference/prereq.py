"""REFERENCE prerequisite evaluator. It exists so the fixtures and tests check real behavior.
Pod 1 writes the real one, drops it into tests/test_eligibility.py, and must pass the same cases.

Rules: an in-progress course does not count; a missing or too-low grade blocks; a grade that is
unknown or not comparable ("P", None) never satisfies a minimum; an unparsed tree or an 'other'
node gives 'unknown', never 'eligible'; a definite blocker beats an unknown one.
Not handled: raw `restrictions` text, repeated attempts, corequisites.
"""
from contract import Blocker, Course, EligibilityResult, StudentProfile

GRADES = ["F", "D-", "D", "D+", "C-", "C", "C+", "B-", "B", "B+", "A-", "A", "A+"]


def grade_meets(actual, required) -> bool:
    if required is None:
        return True
    if actual not in GRADES or required not in GRADES:
        return False
    return GRADES.index(actual) >= GRADES.index(required)


def _eval(node, taken):
    """Returns (state, blockers); state is 'met', 'unmet' or 'unknown'."""
    if node.kind == "course":
        t = taken.get(node.course_id)
        if t is None or t.status == "in_progress":
            return "unmet", [Blocker(kind="missing_course", course_id=node.course_id, required_grade=node.min_grade)]
        if not grade_meets(t.grade, node.min_grade):
            return "unmet", [Blocker(kind="grade_too_low", course_id=node.course_id,
                                     required_grade=node.min_grade, actual_grade=t.grade)]
        return "met", []
    if node.kind == "other":
        text = node.text or ""
        kind = "permission_required" if any(w in text.lower() for w in ("permission", "approval")) else "restriction"
        return "unknown", [Blocker(kind=kind, text=text)]
    results = [_eval(ch, taken) for ch in node.children]
    states = [s for s, _ in results]
    pick = lambda which: [b for s, bl in results if s == which for b in bl]
    if node.kind == "all_of":
        if "unmet" in states:
            return "unmet", pick("unmet")
        if "unknown" in states:
            return "unknown", pick("unknown")
        return "met", []
    if "met" in states:                      # any_of
        return "met", []
    if "unknown" in states:
        return "unknown", pick("unknown")
    return "unmet", pick("unmet")


class ReferenceEvaluator:
    def __init__(self, courses: list[Course]):
        self.courses = {c.course_id: c for c in courses}

    def check(self, course_id: str, profile: StudentProfile) -> EligibilityResult:
        course = self.courses.get(course_id)
        if course is None:
            return EligibilityResult(course_id=course_id, status="unknown",
                                     blockers=[Blocker(kind="unparsed", text="course not found in catalog data")])
        if course.prereq_tree is None:
            return EligibilityResult(course_id=course_id, status="unknown",
                                     blockers=[Blocker(kind="unparsed", text=course.raw.prereqs or "")])
        state, blockers = _eval(course.prereq_tree, {t.course_id: t for t in profile.courses})
        status = {"met": "eligible", "unmet": "not_eligible", "unknown": "unknown"}[state]
        return EligibilityResult(course_id=course_id, status=status, blockers=[] if state == "met" else blockers)
