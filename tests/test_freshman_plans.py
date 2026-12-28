"""Plans for students with no math yet: math placement is assumed (with a warning), and a needed
course that can't be scheduled is always reported."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import contract as c  # noqa: E402
from pod3_retrieval.store import CatalogStore  # noqa: E402
from pod4_audit_plan.planner import Planner  # noqa: E402

TRACKS = ("CS-general", "CS-machine-learning", "CS-cybersecurity", "CS-data-science", "CS-quantum-information")
_store = CatalogStore.default()
PLANNER = Planner(list(_store.courses._courses.values()), list(_store.requirements.values()))


def _plan(track, taken=(), start=202708, grad=203105):
    profile = c.StudentProfile(programs=["CS-major", track], courses=[
        c.TakenCourse(course_id=cid, grade=g, credits=3) for cid, g in taken])
    return PLANNER.generate(c.PlanRequest(profile=profile, start_term=start, graduation_term=grad))


def _ids(plan):
    return [pc.course_id for s in plan.semesters for pc in s.courses]


def test_new_freshman_gets_the_whole_cs_core_on_every_track():
    core = {"MATH140", "MATH141", "CMSC131", "CMSC132", "CMSC216", "CMSC250", "CMSC330", "CMSC351"}
    for track in TRACKS:
        plan = _plan(track)
        assert core <= set(_ids(plan)), (track, _ids(plan))
        assert "MATH115" not in _ids(plan), track
        assert plan.status == "plausible", (track, [i.message for i in plan.issues if i.severity == "error"])


def test_freshman_plan_says_it_assumes_math_placement():
    notes = [i.message for i in _plan("CS-machine-learning").issues if i.course_id == "MATH140"]
    assert any("assumes your math placement is MATH140" in m for m in notes), notes


def test_low_grade_in_math115_means_retake_not_placement():
    ids = _ids(_plan("CS-machine-learning", taken=[("MATH115", "D")]))
    assert "MATH115" in ids and ids.index("MATH115") < ids.index("MATH140")


def test_courses_that_do_not_fit_are_reported():
    plan = _plan("CS-machine-learning", grad=202801)      # two terms is not enough
    assert plan.status == "invalid"
    assert any(i.severity == "error" and "couldn't be scheduled" in i.message for i in plan.issues)


def test_courses_missing_from_the_catalog_are_reported():
    quantum = _plan("CS-quantum-information")
    if "PHYS467" not in PLANNER.courses:                  # goes away once PHYS data is loaded
        assert any(i.course_id == "PHYS467" for i in quantum.issues)
