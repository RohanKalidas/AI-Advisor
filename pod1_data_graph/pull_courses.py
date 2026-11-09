"""Pull courses from umd.io into validated Course records.

Run from the repo root (so `contract` imports), with the venv active:
    python -m pod1_data_graph.pull_courses --dept CMSC --semester 202608   # Fall 2026 (default)
    python -m pod1_data_graph.pull_courses --dept CMSC --semester 202701   # Spring 2027
    python -m pod1_data_graph.pull_courses --dept CMSC --semester 202608 --limit 20   # first 20 only

--dept XXXX - replace XXXX with department code to pull courses for that department

The term is part of the output filename (courses_CMSC_202608.json), so pulling one term never
overwrites another term's file. umd.io's own default term changes over time (it switched from
Fall 2026 to Spring 2027), which is why the term is always sent explicitly.

Writes pod1_data_graph/data/<name>.json plus skipped.json listing any record that failed
validation or came back from the wrong term, and why.

semesters_offered = [the term pulled]. A course umd.io lists for a term is
offered that term. NOT being listed means unknown, not "not offered", so other terms stay
unknown (empty).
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
DEFAULT_SEMESTER = "202608"   # Fall 2026; YYYYMM, 01 = spring, 08 = fall (both seen in umd.io data)


def parse_credits(value) -> tuple[float, float]:
    """umd.io sends credits as a string like "3". A range like "1-3" is possible."""
    s = str(value).strip()
    if "-" in s:
        lo, hi = s.split("-", 1)
        return float(lo), float(hi)
    return float(s), float(s)


def to_course(rec: dict, fetched_on: date, semester: str) -> Course:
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
        semesters_offered=[int(semester)],  # listed by umd.io for this term = offered this term
        raw=rec.get("relationships") or {},  # unedited
        fetched_on=fetched_on,
    )


def fetch_page(page: int, per_page: int, dept: str | None, semester: str) -> list[dict]:
    params = {"page": page, "per_page": per_page, "semester": semester}
    if dept:
        params["dept_id"] = dept
    with urlopen(f"{API}?{urlencode(params)}", timeout=30) as r:
        return json.load(r)


def pull(limit: int | None, dept: str | None, semester: str, per_page: int = 100):
    today = date.today()
    courses: dict[str, Course] = {}
    skipped: list[dict] = []
    page = 1
    while True:
        batch = fetch_page(page, per_page, dept, semester)
        if not batch:
            break
        for rec in batch:
            if dept and rec.get("dept_id") != dept:
                continue  # safety net in case the API ignores the filter
            if rec.get("semester") != semester:
                skipped.append({"course_id": rec.get("course_id"),
                                "error": f"wrong semester: asked for {semester}, got {rec.get('semester')}"})
                continue
            try:
                c = to_course(rec, today, semester)
                courses[c.course_id] = c
            except (ValidationError, KeyError, ValueError) as e:
                skipped.append({"course_id": rec.get("course_id"), "error": str(e)[:300]})
            if limit and len(courses) >= limit:
                return list(courses.values()), skipped
        page += 1
        time.sleep(0.2)  # be polite to a free student-run API
    return list(courses.values()), skipped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--dept", type=str, default=None, help="department code, e.g. CMSC")
    ap.add_argument("--semester", type=str, default=DEFAULT_SEMESTER, help="term code YYYYMM, e.g. 202608")
    args = ap.parse_args()
    dept = args.dept.upper() if args.dept else None

    courses, skipped = pull(args.limit, dept, args.semester)
    courses.sort(key=lambda c: c.course_id)
    OUT_DIR.mkdir(exist_ok=True)
    name = "courses" + (f"_{dept}" if dept else "") + f"_{args.semester}" + (f"_first{args.limit}" if args.limit else "")
    path = OUT_DIR / f"{name}.json"
    path.write_text(json.dumps([c.model_dump(mode="json") for c in courses], indent=2), encoding="utf-8")
    (OUT_DIR / "skipped.json").write_text(json.dumps(skipped, indent=2), encoding="utf-8")
    print(f"saved {len(courses)} courses for {args.semester} to {path}; skipped {len(skipped)}")


if __name__ == "__main__":
    main()
