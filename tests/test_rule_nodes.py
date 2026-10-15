import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import contract as c
from pydantic import ValidationError

course = lambda i: c.RuleNode(kind="course", course_id=i)
KIDS = [course("DEMO101"), course("DEMO102")]
BAD = [  # (kind, extra fields that must be rejected)
    ("course", dict(course_id="DEMO101", n=1)), ("course", dict(course_id="DEMO101", credits=3)),
    ("course", dict(course_id="DEMO101", text="x")), ("course", dict(course_id="DEMO101", children=KIDS)),
    ("all_of", dict(children=KIDS, n=1)), ("all_of", dict(children=KIDS, credits=3)), ("all_of", dict(children=KIDS, text="x")),
    ("all_of", dict(children=KIDS, course_id="DEMO101")), ("any_of", dict(children=KIDS, min_grade="C-")),
    ("n_of", dict(children=KIDS, n=1, credits=3)), ("n_of", dict(children=KIDS, n=1, text="x")), ("n_of", dict(children=KIDS, n=3)),
    ("credits_of", dict(children=KIDS, credits=3, n=1)), ("credits_of", dict(children=KIDS, credits=0)),
    ("text", dict(text="x", children=KIDS)), ("text", dict(text="x", course_id="DEMO101")), ("text", dict(text="x", credits=3)),
]
GOOD = [
    ("course", dict(course_id="DEMO101", min_grade="C-")), ("all_of", dict(children=KIDS)), ("any_of", dict(children=KIDS)),
    ("n_of", dict(children=KIDS, n=2)), ("credits_of", dict(children=KIDS, credits=4)), ("text", dict(text="Complete two colloquia")),
]


def test_contradictory_rule_nodes_are_rejected():
    for kind, kw in BAD:
        try:
            c.RuleNode(kind=kind, **kw)
        except ValidationError:
            continue
        raise AssertionError(f"accepted: {kind} {kw}")


def test_valid_rule_nodes_are_accepted():
    for kind, kw in GOOD:
        c.RuleNode(kind=kind, **kw)
