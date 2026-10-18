# Pod 1: Data and graph

**You build:** `CourseGraph` and `PrereqEvaluator` (see `contract.py`). Pods 3 and 4 call your evaluator;
nobody else writes their own eligibility logic.

**Tasks:** pull courses from umd.io into a local file; parse prerequisite sentences into `PrereqNode` trees
(anything you can't parse becomes an `other` node, never dropped); build prerequisite, corequisite and
cross-list links; record the terms each course is confirmed offered.

**Start from:** `reference/prereq.py` (a working evaluator) and `fixtures/courses.json`.

**Done when:** `tests/test_eligibility.py` passes with your evaluator swapped in (one marked line), and 50
real parsed courses, including hard ones, match the catalog when checked by hand.
