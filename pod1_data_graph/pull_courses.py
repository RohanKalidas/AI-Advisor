"""Pull courses from umd.io into validated Course records.

Run from the repo root (so `contract` imports), with the venv active:
    python -m pod1_data_graph.pull_courses --dept CMSC     # all CS courses
    python -m pod1_data_graph.pull_courses --limit 20      # first 20 of anything
    python -m pod1_data_graph.pull_courses                 # everything

Writes pod1_data_graph/data/<name>.json plus skipped.json listing any record
that failed validation and why.

Deliberately NOT done here (see contract.py):
  * prereq_tree stays None  = "not parsed yet" (the parser fills it later)
  * semesters_offered stays empty = "unknown" (needs a confirmed source)
  * coreq_ids / cross_listed_ids stay empty until the relationship text is parsed
  * raw relationship text is copied as-is, never edited
"""
import argparse
import json
import time
from datetime import date
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

from pydantic import ValidationError

from contract import Course

API = "https://api.umd.io/v1/courses"
OUT_DIR = Path(__file__).parent / "data"


def parse_credits(value) -> tuple[float, float]:
    #umd.io sends credits as a string like "3". A range like "1-3" is possible (VERIFY).
    s = str(value).strip()
    if "-" in s:
        lo, hi = s.split("-", 1)
        return float(lo), float(hi)
    return float(s), float(s)


def to_course(rec: dict, fetched_on: date) -> Course:
    lo, hi = parse_credits(rec["credits"])
    return Course(
        course_id=rec["course_id"],
        name=rec["name"],
        dept_id=rec["dept_id"],
        credits_min=lo,
        credits_max=hi,
        description=rec.get("description") or "",
        gen_ed=rec.get("gen_ed") or [],   # kept exactly as umd.io gives it
        core=rec.get("core") or [],
        raw=rec.get("relationships") or {},  # unedited
        fetched_on=fetched_on,
    )


def fetch_page(page: int, per_page: int, dept: str | None) -> list[dict]:
    params = {"page": page, "per_page": per_page}
    if dept:
        params["dept_id"] = dept
    with urlopen(f"{API}?{urlencode(params)}", timeout=30) as r:
        return json.load(r)


def pull(limit: int | None, dept: str | None, per_page: int = 100):
    today = date.today()
    courses: dict[str, Course] = {}
    skipped: list[dict] = []
    page = 1
    while True:
        batch = fetch_page(page, per_page, dept)
        if not batch:
            break
        for rec in batch:
            if dept and rec.get("dept_id") != dept:
                continue  # safety net in case the API ignores the filter
            try:
                c = to_course(rec, today)
                courses[c.course_id] = c
            except (ValidationError, KeyError, ValueError) as e:
                skipped.append({"course_id": rec.get("course_id"), "error": str(e)[:300]})
            if limit and len(courses) >= limit:
                return list(courses.values()), skipped
        page += 1
        time.sleep(0.2)
    return list(courses.values()), skipped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--dept", type=str, default=None, help="department code, e.g. CMSC")
    args = ap.parse_args()
    dept = args.dept.upper() if args.dept else None

    courses, skipped = pull(args.limit, dept)
    courses.sort(key=lambda c: c.course_id)
    OUT_DIR.mkdir(exist_ok=True)
    name = "courses" + (f"_{dept}" if dept else "") + (f"_first{args.limit}" if args.limit else "")
    path = OUT_DIR / f"{name}.json"
    path.write_text(json.dumps([c.model_dump(mode="json") for c in courses], indent=2))
    (OUT_DIR / "skipped.json").write_text(json.dumps(skipped, indent=2))
    print(f"saved {len(courses)} courses to {path}; skipped {len(skipped)}")


if __name__ == "__main__":
    main()
