"""PineconeRetriever: Pinecone hits -> RetrievalResult, using the record store for full Courses."""
import json
from datetime import date
from types import SimpleNamespace

from contract import Course, PrereqNode
from pod3_retrieval.fetchers import fetch_search
from pod3_retrieval.retrieval import PineconeRetriever

TODAY = date(2026, 11, 8)

STORED = Course(
    course_id="CMSC351", name="Algorithms", dept_id="CMSC", credits_min=3, credits_max=3,
    prereq_tree=PrereqNode(kind="all_of", children=[
        PrereqNode(kind="course", course_id="CMSC250", min_grade="C-")]),
)


def hit(course_id, score=0.9, **extra):
    fields = {
        "course_id": course_id, "name": f"{course_id} name", "dept_id": course_id[:4],
        "description": "desc", "credits_min": 3.0, "credits_max": 3.0,
        "gen_ed": json.dumps([]), "core": [], "raw": json.dumps({}),
        "fetched_on": "2026-10-01", **extra,
    }
    return SimpleNamespace(score=score, fields=fields)


class FakeIndex:
    def __init__(self, hits):
        self.hits = hits
        self.calls = []

    def search(self, namespace, query, fields):
        self.calls.append(query)
        return SimpleNamespace(result=SimpleNamespace(hits=self.hits[: query["top_k"]]))


class DictStore:
    def __init__(self, *courses):
        self.c = {x.course_id: x for x in courses}

    def get_course(self, cid):
        return self.c.get(cid)


def test_store_record_replaces_metadata_and_carries_prereq_tree():
    r = PineconeRetriever(FakeIndex([hit("CMSC351")]), DictStore(STORED))
    [course] = r.retrieve("algorithms").courses
    assert course is STORED and course.prereq_tree is not None


def test_search_over_store_backed_hit_has_no_unparsed_warning():
    r = PineconeRetriever(FakeIndex([hit("CMSC351")]), DictStore(STORED))
    ev = fetch_search(r, "algorithms", today=TODAY)
    assert "prereqs_unparsed" not in {w.code for w in ev.warnings}
    assert any("CMSC250" in f.text for f in ev.facts)


def test_hit_missing_from_store_falls_back_to_metadata():
    r = PineconeRetriever(FakeIndex([hit("CMSC422")]), DictStore())
    [course] = r.retrieve("ml").courses
    assert course.course_id == "CMSC422" and course.prereq_tree is None
    assert course.fetched_on == date(2026, 10, 1)


def test_keeps_order_dedupes_and_skips_bad_hits():
    hits = [hit("CMSC422"), hit("CMSC351"), hit("CMSC422"), hit("CMSC999", dept_id="MATH")]
    r = PineconeRetriever(FakeIndex(hits), DictStore(STORED))
    assert [c.course_id for c in r.retrieve("q", k=10).courses] == ["CMSC422", "CMSC351"]


def test_min_score_filters_and_k_passes_through():
    idx = FakeIndex([hit("CMSC351", 0.8), hit("CMSC422", 0.2)])
    r = PineconeRetriever(idx, DictStore(STORED), min_score=0.5)
    assert [c.course_id for c in r.retrieve("q", k=7).courses] == ["CMSC351"]
    assert idx.calls[0]["top_k"] == 7


def test_blank_question_returns_empty_without_searching():
    idx = FakeIndex([hit("CMSC351")])
    assert PineconeRetriever(idx, DictStore()).retrieve("   ").courses == []
    assert idx.calls == []
