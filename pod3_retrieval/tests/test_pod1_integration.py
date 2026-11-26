"""Integration: Pod 1's real PrereqEvaluatorImpl -> fetch_check, on the DEMO fixtures.

Pod 1's tests/test_eligibility.py already pins WHAT the evaluator decides.
This file checks the boundary: for every DEMO course x profile, fetch_check
must report exactly what the real evaluator decided, and must never turn an
`unknown` or `not_eligible` result into a "meets the prerequisites" claim.

Run alone:   pytest -m integration
Skip:        pytest -m "not integration"
"""
import json
from datetime import date
from pathlib import Path

import pytest

import contract as c
from pod1_data_graph.evaluator import PrereqEvaluatorImpl
from pod3_retrieval.fetchers import fetch_check

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]          # tests -> pod3_retrieval -> repo root
F = ROOT / "fixtures"
load = lambda n: json.loads((F / n).read_text())

COURSES = [c.Course.model_validate(x) for x in load("courses.json")]
STUDENTS = {k: c.StudentProfile.model_validate(v) for k, v in load("students.json").items()}
TODAY = date(2026, 11, 8)
MEETS = "meets the prerequisites"   # wording of the eligible fact in fetchers.py


class DictStore:
    """Real fixture data behind the RecordStore protocol."""
    def __init__(self, courses):
        self.c = {x.course_id: x for x in courses}

    def get_course(self, cid):
        return self.c.get(cid)

    def get_requirement(self, rid):
        return None


STORE = DictStore(COURSES)
EV = PrereqEvaluatorImpl(COURSES)
CASES = [(cr.course_id, name) for cr in COURSES for name in STUDENTS]


def _norm(s):
    return " ".join(s.lower().split())


def _texts(ev, verified):
    return " | ".join(_norm(f.text) for f in ev.facts if f.verified is verified)


def _codes(ev):
    return {w.code for w in ev.warnings}


def _run(cid, profile):
    return fetch_check(STORE, EV, [cid], profile, today=TODAY)


def test_fixtures_cover_every_status():
    """Guards the test itself: if fixtures stop producing all three statuses,
    the parametrized test below silently stops covering a branch."""
    assert len(COURSES) == 7 and len(STUDENTS) == 5
    seen = {EV.check(cid, STUDENTS[s]).status for cid, s in CASES}
    assert seen == {"eligible", "not_eligible", "unknown"}


@pytest.mark.parametrize("cid,student", CASES)
def test_evidence_matches_real_evaluator(cid, student):
    profile = STUDENTS[student]
    res = EV.check(cid, profile)
    ev = _run(cid, profile)
    where = f"{cid}/{student} ({res.status})"

    # shape
    assert ev.route == "check"
    tags = [f.tag for f in ev.facts]
    assert len(tags) == len(set(tags)), f"{where}: duplicate fact tags"
    assert any(f.source_id == cid for f in ev.facts), f"{where}: no fact for the course itself"

    verified, unverified = _texts(ev, True), _texts(ev, False)

    # only `eligible` may produce the "meets" claim
    if res.status == "eligible":
        assert MEETS in verified, f"{where}: eligible but no verified 'meets' fact"
    else:
        assert MEETS not in verified, f"{where}: reported as meeting prerequisites"

    # not_eligible: every missing / low-grade course is named in a verified fact
    if res.status == "not_eligible":
        for b in res.blockers:
            if b.kind in ("missing_course", "grade_too_low") and b.course_id:
                assert b.course_id.lower() in verified, f"{where}: blocker {b.course_id} not reported"

    # unknown: permission/restriction wording is passed on UNVERIFIED; unparsed -> warning
    if res.status == "unknown":
        for b in res.blockers:
            if b.kind in ("permission_required", "restriction") and b.text:
                assert _norm(b.text) in unverified, f"{where}: '{b.text}' not passed on as unverified"
            if b.kind == "unparsed":
                assert "prereqs_unparsed" in _codes(ev), f"{where}: unparsed with no warning"

    # any status: umd.io restriction text (not evaluated by Pod 1) is passed on UNVERIFIED
    course = STORE.get_course(cid)
    note = (course.raw.restrictions or "").strip()
    if note:
        assert _norm(note) in unverified, f"{where}: raw.restrictions not passed on"
        assert unverified.count(_norm(note)) == 1, f"{where}: restriction shown twice"


@pytest.mark.parametrize("cid", [cr.course_id for cr in COURSES])
def test_no_profile(cid):
    ev = _run(cid, None)
    assert "no_profile" in _codes(ev)
    assert MEETS not in _texts(ev, True)
    assert any(f.source_id == cid for f in ev.facts)