"""The search questions and their scoring, with no Pinecone: every "best" course exists, and good and bad search score apart."""
import re
import tempfile
from pathlib import Path

from pod3_retrieval.store import CatalogStore
from tests.search_check import fits, is_on_topic, run, score
from tests.search_questions import FILTERS, NOTHING, TOPICS

COURSES = CatalogStore.default().courses._courses


def _run(search):
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "r.md"
        return run(search, COURSES, 5, 0.30, out=out, log=lambda s: None), out.read_text(encoding="utf-8")


def test_every_best_course_exists_and_is_on_topic():
    for q, best, words in TOPICS:
        for cid in best.split():
            assert cid in COURSES, (q, cid)
            assert is_on_topic(COURSES[cid], [], words), (q, cid, "its name and description don't match the words")


def test_the_words_are_not_so_loose_that_anything_counts():
    for q, best, words in TOPICS:
        share = sum(is_on_topic(c, [], words) for c in COURSES.values()) / len(COURSES)
        assert share < 0.12, (q, round(share, 3))


def test_questions_cover_many_departments_and_do_not_repeat():
    every = [q for q, *_ in TOPICS] + [q for q, _ in FILTERS] + NOTHING
    assert len(set(every)) == len(every) >= 70
    assert len({cid[:4] for _, best, _ in TOPICS for cid in best.split()}) >= 40


def test_every_filter_question_has_at_least_five_right_answers():
    for q, want in FILTERS:
        assert sum(fits(c, want) for c in COURSES.values()) >= 5, q


def test_a_perfect_search_scores_everything():
    answers = {q: best.split() for q, best, _ in TOPICS}
    answers |= {q: [cid for cid, c in COURSES.items() if fits(c, want)][:5] for q, want in FILTERS}
    now, report = _run(lambda q, depth: [(cid, 0.9) for cid in answers.get(q, [])])
    assert all(part == whole > 0 for part, whole in now.values()), now
    assert "Other cutoffs" in report and "not in the first" not in report


def test_a_useless_search_scores_nothing():
    now, report = _run(lambda q, depth: [("UNIV100", 0.9), ("GONE999", 0.8)])
    assert now["found"][0] == 0 and now["nothing"][0] == 0 and now["on topic"][0] <= 3
    assert "aren't in the course data" in report and "GONE999" in report


def test_results_under_the_cutoff_are_not_counted():
    hits = {q: [(best.split()[0], 0.2)] for q, best, _ in TOPICS} | {q: [] for q, _ in FILTERS} | {q: [("UNIV100", 0.2)] for q in NOTHING}
    assert score(hits, COURSES, 5, 0.30)["found"][0] == 0 and score(hits, COURSES, 5, 0.30)["nothing"][0] == len(NOTHING)
    assert score(hits, COURSES, 5, 0.10)["found"][0] == len(TOPICS)
