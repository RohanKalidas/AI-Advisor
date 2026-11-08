"""Tests for Pod 1's in-memory course graph (pod1_data_graph/course_graph.py).

Fixture-based tests use fixtures/courses.json; the rest build tiny courses by hand so each
rule is checked on its own. Edge direction used throughout: a PREREQ edge points from the
course to the course it requires (a Pod 1 convention, not in contract.py).
"""
import json, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import contract as c
from pod1_data_graph.course_graph import InMemoryCourseGraph

fixture_courses = [c.Course.model_validate(x) for x in json.loads((ROOT / "fixtures" / "courses.json").read_text(encoding="utf-8"))]
graph = InMemoryCourseGraph(fixture_courses)


def course(cid, tree=None, coreqs=(), cross=()):
    return c.Course(course_id=cid, name="Test", dept_id=cid[:4], credits_min=3, credits_max=3,
                    prereq_tree=tree, coreq_ids=list(coreqs), cross_listed_ids=list(cross))


def leaf(cid):
    return c.PrereqNode(kind="course", course_id=cid)


def targets(edges):
    return sorted(e.target for e in edges)


# ---- fixtures ----

def test_get_course():
    assert graph.get_course("DEMO101").course_id == "DEMO101"
    assert graph.get_course("NOPE999") is None


def test_prereq_edges_from_fixtures():
    edges = graph.prereq_edges("DEMO351")
    assert targets(edges) == ["DEMO201", "DEMO250"]
    assert all(e.source == "DEMO351" and e.type == c.EdgeType.PREREQ for e in edges)


def test_unlocks_from_fixtures():
    assert graph.unlocks("DEMO101") == ["DEMO102", "DEMO250"]   # sorted
    assert graph.unlocks("DEMO420") == []


def test_edges_and_unlocks_agree():
    for course_ in fixture_courses:
        for e in graph.prereq_edges(course_.course_id):
            assert e.source in graph.unlocks(e.target), e
    for course_ in fixture_courses:
        for dependent in graph.unlocks(course_.course_id):
            assert course_.course_id in targets(graph.prereq_edges(dependent)), (course_.course_id, dependent)


def test_unparsed_is_not_the_same_as_no_prerequisites():
    assert graph.prereq_edges("DEMO499") == [] and not graph.is_parsed("DEMO499")   # tree is None
    assert graph.prereq_edges("DEMO101") == [] and graph.is_parsed("DEMO101")       # empty all_of
    assert not graph.is_parsed("NOPE999")


# ---- hand-built cases ----

def test_repeated_course_gives_one_edge():
    tree = c.PrereqNode(kind="all_of", children=[
        leaf("TEST100"),
        c.PrereqNode(kind="any_of", children=[leaf("TEST100"), leaf("TEST200")])])
    g = InMemoryCourseGraph([course("TEST300", tree)])
    assert targets(g.prereq_edges("TEST300")) == ["TEST100", "TEST200"]
    assert g.unlocks("TEST100") == ["TEST300"]


def test_other_nodes_add_no_edges():
    tree = c.PrereqNode(kind="all_of", children=[
        leaf("TEST100"), c.PrereqNode(kind="other", text="permission of department")])
    g = InMemoryCourseGraph([course("TEST300", tree)])
    assert targets(g.prereq_edges("TEST300")) == ["TEST100"]


def test_prereq_on_course_missing_from_data():
    g = InMemoryCourseGraph([course("TEST300", leaf("MATH140"))])
    assert targets(g.prereq_edges("TEST300")) == ["MATH140"]
    assert g.get_course("MATH140") is None
    assert g.unlocks("MATH140") == ["TEST300"]


def test_coreq_edges_are_not_prereqs_or_unlocks():
    g = InMemoryCourseGraph([course("TEST300", c.PrereqNode(kind="all_of"), coreqs=["MATH140"])])
    assert targets(g.coreq_edges("TEST300")) == ["MATH140"]
    assert g.prereq_edges("TEST300") == []
    assert g.unlocks("MATH140") == []


def test_cross_listing_is_two_way_even_if_listed_from_one_side():
    g = InMemoryCourseGraph([course("TEST300", cross=["TEST700"]), course("TEST700")])
    assert targets(g.cross_listed_edges("TEST300")) == ["TEST700"]
    assert targets(g.cross_listed_edges("TEST700")) == ["TEST300"]


def test_cross_listing_from_both_sides_has_no_duplicates():
    g = InMemoryCourseGraph([course("TEST300", cross=["TEST700"]), course("TEST700", cross=["TEST300"])])
    assert len(g.cross_listed_edges("TEST300")) == 1
    assert len(g.cross_listed_edges("TEST700")) == 1
