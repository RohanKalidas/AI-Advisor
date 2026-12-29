"""Download and parse EVERY department's courses in one command.

Run from the repo root, with the venv active. Takes several minutes:
    python -m pod1_data_graph.pull_all                          # every department, the default terms
    python -m pod1_data_graph.pull_all --depts BSCI CHEM ECON   # only these departments
    python -m pod1_data_graph.pull_all --reparse                # no download: re-run the parser on saved data

Writes pod1_data_graph/data/courses_<DEPT>_merged_parsed.json per department (what the app loads),
updates departments.json, and prints which prerequisite wording the parser couldn't read, most common
first. A department's old file is only replaced after every term downloaded without an error.
Afterwards run `python -m pod3_retrieval.ingest_courses` so search knows the new courses too.
"""
import argparse
import json
import re
import time
from collections import Counter, defaultdict
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from pydantic import ValidationError

from contract import Course
from pod1_data_graph import pull_courses
from pod1_data_graph.apply_trees import accept_new_numbers, add_parsed_fields, new_numbers, other_texts
from pod1_data_graph.merge_terms import merge_terms

DATA = Path(__file__).parent / "data"
# Spring 2027 back to Spring 2025. Add each new term when umd.io lists it.
TERMS = ["202701", "202608", "202601", "202508", "202501"]
TRIES = 4


def with_retries(fn, *args, sleep=time.sleep):
    """umd.io is a free, student-run API and sometimes times out: wait a little and try again."""
    for attempt in range(TRIES):
        try:
            return fn(*args)
        except (URLError, TimeoutError, ConnectionError, json.JSONDecodeError):
            if attempt == TRIES - 1:
                raise
            sleep(2 ** attempt)


def download(terms, depts=None, fetch_page=None, sleep=time.sleep):
    """{dept: {term: [course dicts]}} and the records that failed validation."""
    fetch_page = fetch_page or pull_courses.fetch_page
    by_dept = defaultdict(lambda: defaultdict(dict))
    skipped = []
    for term in terms:
        for dept in depts or [None]:
            page = 1
            while True:
                batch = with_retries(fetch_page, page, 100, dept, term, sleep=sleep)
                if not batch:
                    break
                for rec in batch:
                    if str(rec.get("semester")) != term or (dept and rec.get("dept_id") != dept):
                        continue
                    try:
                        course = pull_courses.to_course(rec, pull_courses.date.today(), term)
                    except (ValidationError, KeyError, ValueError) as e:
                        skipped.append({"course_id": rec.get("course_id"), "term": term, "error": str(e)[:300]})
                        continue
                    by_dept[course.dept_id][term][course.course_id] = course.model_dump(mode="json")
                page += 1
                sleep(0.2)
        print(f"{term}: {sum(len(t.get(term, {})) for t in by_dept.values())} courses")
    return {d: {t: list(c.values()) for t, c in terms_.items()} for d, terms_ in by_dept.items()}, skipped


def write_dept(dept, records, data_dir=DATA):
    parsed = [Course.model_validate(add_parsed_fields(r)).model_dump(mode="json") for r in records]
    path = Path(data_dir) / f"courses_{dept}_merged_parsed.json"
    path.write_text(json.dumps(parsed, indent=2), encoding="utf-8")
    return parsed


def update_old_numbers(data_dir=DATA):
    """Let current course numbers satisfy prerequisites that still name dropped ones (PLSC401 asks for PLSC305,
    which is PLSC205 now). Needs every department, so it runs after they're all written."""
    files = {p: json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(data_dir).glob("courses_*_parsed.json"))}
    everything = {c["course_id"]: c for cs in files.values() for c in cs}
    new, changed = new_numbers(everything.values(), dropped_only=False), []

    def with_it(node, cid):
        return bool(node) and (node["kind"] == "course" and node["course_id"] == cid and node["concurrent_ok"]
                               or any(with_it(ch, cid) for ch in node["children"]))
    for path, cs in files.items():
        before = len(changed)
        for c in cs:
            tree = accept_new_numbers(c["prereq_tree"], new, c["course_id"],
                                      lambda cid: with_it(everything[cid]["prereq_tree"], c["course_id"])) if c.get("prereq_tree") else None
            if tree and tree != c["prereq_tree"]:
                c["prereq_tree"] = Course.model_validate({**c, "prereq_tree": tree}).model_dump(mode="json")["prereq_tree"]
                changed.append(c["course_id"])
        if len(changed) > before:
            path.write_text(json.dumps(cs, indent=2), encoding="utf-8")
    return changed


def update_departments(depts, data_dir=DATA):
    path = Path(data_dir) / "departments.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"source": pull_courses.API, "departments": []}
    old["departments"] = sorted(set(old["departments"]) | set(depts))
    path.write_text(json.dumps(old, indent=1), encoding="utf-8")


def unread_wording(courses):
    """The commonest prerequisite wording left as 'other', with course ids and numbers blanked out."""
    counts = Counter()
    for c in courses:
        for text in other_texts(c["prereq_tree"]):
            counts[re.sub(r"\d+", "#", re.sub(r"\b[A-Z]{4}\d{3}[A-Z]{0,2}\b", "COURSE", text)).strip().lower()] += 1
    return counts


def report(courses):
    with_prereq = [c for c in courses if (c["raw"].get("prereqs") or "").strip()]
    unread = [c for c in with_prereq if other_texts(c["prereq_tree"])]
    print(f"\n{len(courses)} courses, {len(with_prereq)} with prerequisites, "
          f"{len(unread)} of those with wording code can't fully check")
    for text, n in unread_wording(courses).most_common(25):
        print(f"  {n:4}  {text[:130]}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--terms", nargs="+", default=TERMS, help="term codes YYYYMM")
    ap.add_argument("--depts", nargs="+", type=str.upper, help="only these departments")
    ap.add_argument("--reparse", action="store_true", help="re-run the parser on the saved files, no download")
    args = ap.parse_args()

    everything = []
    if args.reparse:
        for path in sorted(DATA.glob("courses_*_merged_parsed.json")):
            dept = path.name.split("_")[1]
            if not args.depts or dept in args.depts:
                everything += write_dept(dept, json.loads(path.read_text(encoding="utf-8")))
    else:
        by_dept, skipped = download(args.terms, args.depts)
        if not by_dept:
            raise SystemExit("umd.io returned no courses, so nothing was changed.")
        for dept in sorted(by_dept):
            everything += write_dept(dept, merge_terms(by_dept[dept]))
        update_departments(by_dept)
        print(f"wrote {len(by_dept)} departments; skipped {len(skipped)} invalid records")
        for s in skipped[:20]:
            print("  ", s["term"], s["course_id"], s["error"].splitlines()[0])
    print(f"{len(update_old_numbers())} courses ask for an old course number; the current one counts now")
    report(everything)


if __name__ == "__main__":
    main()
