import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import contract as c
from pydantic import ValidationError


def _bad(fn):
    try:
        fn()
    except ValidationError:
        return True
    return False


def test_profile_goals_are_optional_and_validated():
    p = c.StudentProfile()
    assert p.target_graduation_term is None and p.interests == []
    c.StudentProfile(target_graduation_term=202808, interests=["machine learning", "statistics"])
    assert _bad(lambda: c.StudentProfile(target_graduation_term=202813))          # bad month
    assert _bad(lambda: c.StudentProfile(interests=["x"] * 11))                   # too many
    assert _bad(lambda: c.StudentProfile(interests=["x" * 61]))                   # too long
    assert _bad(lambda: c.StudentProfile(interests=["   "]))                      # blank


def test_plan_request_uses_the_profile_goal_when_no_term_is_given():
    profile = c.StudentProfile(target_graduation_term=202808)
    r = c.PlanRequest(profile=profile, start_term=202701)
    assert r.effective_graduation_term == 202808


def test_an_explicit_graduation_term_wins():
    profile = c.StudentProfile(target_graduation_term=202808)
    assert c.PlanRequest(profile=profile, start_term=202701, graduation_term=202712).effective_graduation_term == 202712


def test_plan_request_needs_some_graduation_term():
    assert _bad(lambda: c.PlanRequest(profile=c.StudentProfile(), start_term=202701))


def test_graduation_before_start_is_rejected_either_way():
    assert _bad(lambda: c.PlanRequest(profile=c.StudentProfile(), start_term=202701, graduation_term=202608))
    assert _bad(lambda: c.PlanRequest(profile=c.StudentProfile(target_graduation_term=202608), start_term=202701))


def test_profile_with_goals_round_trips():
    p = c.StudentProfile(target_graduation_term=202808, interests=["nlp"])
    assert c.StudentProfile.model_validate_json(p.model_dump_json()) == p
    r = c.PlanRequest(profile=p, start_term=202701)
    assert c.PlanRequest.model_validate_json(r.model_dump_json()) == r
