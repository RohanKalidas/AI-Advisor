"""Course graph: look up courses and follow prerequisite / corequisite / cross-list links.

Implements the CourseGraph interface from contract.py (get_course, prereq_edges, unlocks).

  * A PREREQ edge points from a course to the course it requires:
        Edge(source="CMSC351", target="CMSC250", type=PREREQ)
  * unlocks(X) returns the courses that directly list X as a prerequisite (one step only).
  * Edges only record which courses are related. The AND/OR logic lives in
    Course.prereq_tree, and the eligibility check (PrereqEvaluator) reads that tree,
    not these edges.

Run the demo on the fixtures from the repo root:
    python -m pod1_data_graph.course_graph
"""
import json
from collections import defaultdict
from pathlib import Path
from typing import Iterable, Optional

from contract import Course, Edge, EdgeType, PrereqNode


def course_ids_in(node: Optional[PrereqNode]) -> list[str]:
    """Every course_id mentioned anywhere in a prerequisite tree, in order, no duplicates.
    'other' nodes (permission, restrictions) name no course, so they add nothing."""
    if node is None:
        return []
    if node.kind == "course":
        return [node.course_id]
    found: list[str] = []
    for child in node.children:
        for cid in course_ids_in(child):
            if cid not in found:
                found.append(cid)
    return found


class InMemoryCourseGraph:
    def __init__(self, courses: Iterable[Course]):
        self._courses: dict[str, Course] = {c.course_id: c for c in courses}
        self._edges: dict[str, list[Edge]] = defaultdict(list)   # keyed by edge.source
        self._unlocks: dict[str, set[str]] = defaultdict(set)
        self._seen: set[tuple] = set()
        for c in self._courses.values():
            for pid in course_ids_in(c.prereq_tree):
                self._add(c.course_id, pid, EdgeType.PREREQ)
                self._unlocks[pid].add(c.course_id)
            for cid in c.coreq_ids:
                self._add(c.course_id, cid, EdgeType.COREQ)
            for cid in c.cross_listed_ids:       # cross-listing is symmetric: store both ways
                self._add(c.course_id, cid, EdgeType.CROSS_LISTED)
                self._add(cid, c.course_id, EdgeType.CROSS_LISTED)

    def _add(self, source: str, target: str, type_: EdgeType) -> None:
        key = (source, target, type_)
        if key not in self._seen:
            self._seen.add(key)
            self._edges[source].append(Edge(source=source, target=target, type=type_))

    # ---- the three CourseGraph methods from contract.py ----
    def get_course(self, course_id: str) -> Optional[Course]:
        return self._courses.get(course_id)

    def prereq_edges(self, course_id: str) -> list[Edge]:
        return [e for e in self._edges.get(course_id, []) if e.type == EdgeType.PREREQ]

    def unlocks(self, course_id: str) -> list[str]:
        return sorted(self._unlocks.get(course_id, set()))

    # ---- extras ----
    def coreq_edges(self, course_id: str) -> list[Edge]:
        return [e for e in self._edges.get(course_id, []) if e.type == EdgeType.COREQ]

    def cross_listed_edges(self, course_id: str) -> list[Edge]:
        return [e for e in self._edges.get(course_id, []) if e.type == EdgeType.CROSS_LISTED]

    def all_edges(self) -> list[Edge]:
        return [e for edges in self._edges.values() for e in edges]

    def is_parsed(self, course_id: str) -> bool:
        """False for unknown courses and for courses whose prereq_tree is None.
        An empty prereq_edges() list means 'no prerequisites' ONLY when this is True."""
        c = self._courses.get(course_id)
        return c is not None and c.prereq_tree is not None


def load_courses(path) -> list[Course]:
    return [Course.model_validate(rec) for rec in json.loads(Path(path).read_text(encoding="utf-8"))]


if __name__ == "__main__":
    fixtures = Path(__file__).parent.parent / "fixtures" / "courses.json"
    graph = InMemoryCourseGraph(load_courses(fixtures))
    for cid in sorted(graph._courses):
        needs = [e.target for e in graph.prereq_edges(cid)]
        print(f"{cid}: parsed={graph.is_parsed(cid)} needs={needs} unlocks={graph.unlocks(cid)}")
