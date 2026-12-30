"""Scores topic search ("which courses cover climate change?") against the questions in search_questions.py.

    python -m tests.search_check

Needs only PINECONE_API_KEY in pod3_retrieval/api.env. It searches Pinecone about 75 times and never calls Gemini, so it
takes a minute or two. It prints the scores and writes every result to search_check_report.md.
Run it before and after changing search: a change is worth keeping if the scores go up.

The scores:
  found       questions where at least one of the obvious courses is in the results
  on topic    results whose name or description is really about the question (matched by words, so it's approximate)
  filters     results with the level, department, gen ed or credits the question asked for
  nothing     questions with no good answer where search correctly returned nothing
In the app Gemini rewords the question before searching. This sends it as typed, so the score only moves when search does.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.search_questions import FILTERS, NOTHING, TOPICS

REPORT = ROOT / "search_check_report.md"
DEPTH = 30                                       # how far down to look for a good course that search ranked too low
CUTOFFS = (0.0, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50)


def fits(course, want: dict) -> bool:
    """Whether a course has the level, department, gen ed and credits the question asked for."""
    level = int(course.course_id[4])
    return (("dept" not in want or course.dept_id in want["dept"])
            and ("level" not in want or level == want["level"])
            and ("min_level" not in want or level >= want["min_level"])
            and ("gen_ed" not in want or any(want["gen_ed"] in group for group in course.gen_ed))
            and ("credits" not in want or course.credits_min <= want["credits"] <= course.credits_max))


def is_on_topic(course, best: list[str], words: str) -> bool:
    return course.course_id in best or bool(re.search(words, f"{course.name} {course.description}", re.I))


def pct(part: float, whole: float) -> str:
    return f"{part:.0f}/{whole:.0f} ({100 * part / whole:.0f}%)" if whole else "none"


def score(hits: dict, courses: dict, k: int, cutoff: float) -> dict:
    """The four scores for these results, at this many results and this cutoff. `hits`: question -> [(course id, score)]."""
    shown = {q: [cid for cid, s in rows if s >= cutoff and cid in courses][:k] for q, rows in hits.items()}
    topic_rows = [(cid, best.split(), words) for q, best, words in TOPICS for cid in shown[q]]
    filter_rows = [(cid, want) for q, want in FILTERS for cid in shown[q]]
    return {
        "found": (sum(bool(set(shown[q]) & set(best.split())) for q, best, _ in TOPICS), len(TOPICS)),
        "on topic": (sum(is_on_topic(courses[c], best, words) for c, best, words in topic_rows), len(topic_rows)),
        "filters": (sum(fits(courses[c], want) for c, want in filter_rows), len(filter_rows)),
        "nothing": (sum(not shown[q] for q in NOTHING), len(NOTHING)),
    }


def run(search, courses: dict, k: int, cutoff: float, out=REPORT, log=print) -> dict:
    """`search(question, depth)` returns [(course id, score)], best first. Returns the scores as the app is set now."""
    questions = [q for q, *_ in TOPICS] + [q for q, _ in FILTERS] + NOTHING
    hits = {}
    for n, q in enumerate(questions, 1):
        hits[q] = search(q, DEPTH)
        if n % 10 == 0 or n == len(questions):
            log(f"searched {n}/{len(questions)}")
    now = score(hits, courses, k, cutoff)
    lines = ["# Course search score", "", f"As the app is set now: {k} results, cutoff {cutoff:.2f}.", ""]
    lines += [f"- **{name}:** {pct(*v)}" for name, v in now.items()]

    deep = score(hits, courses, DEPTH, 0.0)["found"]
    unknown = sorted({cid for rows in hits.values() for cid, _ in rows if cid not in courses})
    lines += ["", f"An obvious course is somewhere in the first {DEPTH} results for {pct(*deep)} of the topic questions. "
                  "The gap between that and **found** is what better ranking could win."]
    if unknown:
        lines += ["", f"Pinecone returned {len(unknown)} courses that aren't in the course data (run the ingest again): {', '.join(unknown[:20])}"]
    lines += ["", "## Other cutoffs", "", f"| cutoff | {' | '.join(now)} |", "|---" * (len(now) + 1) + "|"]
    lines += [f"| {c:.2f}{' (now)' if c == cutoff else ''} | {' | '.join(pct(*v) for v in score(hits, courses, k, c).values())} |" for c in CUTOFFS]
    summary = "\n".join(lines)

    def table(q, mark):
        rows = [(cid, s) for cid, s in hits[q] if cid in courses][:k]
        return [f"- {mark(courses[cid])} {cid} {courses[cid].name} ({s:.2f}{', below the cutoff' if s < cutoff else ''})" for cid, s in rows] or ["- no results"]

    lines += ["", "## Every question", ""]
    for q, best, words in TOPICS:
        ids = [cid for cid, s in hits[q] if cid in courses]
        first = next((i for i, cid in enumerate(ids, 1) if cid in best.split()), None)
        lines += [f"### {q}", "", f"Obvious courses: {', '.join(best.split())}. First one at: {first or f'not in the first {DEPTH}'}", ""]
        lines += table(q, lambda c: "yes" if is_on_topic(c, best.split(), words) else "NO") + [""]
    for q, want in FILTERS:
        lines += [f"### {q}", "", f"Wanted: {want}", ""] + table(q, lambda c: "yes" if fits(c, want) else "NO") + [""]
    for q in NOTHING:
        lines += [f"### {q}", "", "Should find nothing.", ""] + table(q, lambda c: "") + [""]
    Path(out).write_text("\n".join(lines), encoding="utf-8")
    log("\n" + summary.replace("**", "") + f"\n\nEvery result is in {Path(out).name}")
    return now


def main() -> int:
    from pod3_retrieval.config import NAMESPACE, load_env
    from pod3_retrieval.retrieval import SIMILARITY_THRESHOLD, TOP_K, create_index_connection, retrieve_courses
    from pod3_retrieval.store import CatalogStore
    load_env()
    courses = CatalogStore.default().courses._courses
    try:
        index = create_index_connection()
    except RuntimeError as e:
        print(e)
        return 2
    space = (index.describe_index_stats().namespaces or {}).get(NAMESPACE)
    stored = getattr(space, "vector_count", None) or getattr(space, "record_count", None)
    print(f"Pinecone has {stored if stored is not None else 'an unknown number of'} courses; the course data has {len(courses)}.")

    def search(question, depth):
        rows = retrieve_courses(index, question, k=depth, min_score=None)
        return [(str(h.fields.get("course_id") or "").strip().upper(), h.score) for h in rows]
    run(search, courses, TOP_K, SIMILARITY_THRESHOLD or 0.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
