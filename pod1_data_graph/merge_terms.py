"""Combine per-term course files into one file per department.

Run from the repo root, with the venv active:
    python -m pod1_data_graph.merge_terms --dept CMSC
    python -m pod1_data_graph.merge_terms --dept CMSC --terms 202608 202601     # choose the terms

Reads   pod1_data_graph/data/courses_CMSC_<term>.json for each term (the output of pull_courses)
Writes  pod1_data_graph/data/courses_CMSC_merged.json   (the input files are never modified)

Each course appears once. If a course is listed in several terms, the newest term's record is kept. A term 
where a course is not listed stays unknown. prereq_tree is left as the pull made it (None); 
run apply_trees on the merged file next:  
python -m pod1_data_graph.apply_trees --dept CMSC --semester merged
"""
import argparse
import json
from pathlib import Path

DATA = Path(__file__).parent / "data"
# Fall 2026, Spring 2026, Fall 2025, Spring 2025 (YYYYMM, 01 = spring, 08 = fall)
DEFAULT_TERMS = ["202608", "202601", "202508", "202501"]


def merge_terms(records_by_term):
    """records_by_term: {term: [course dicts]}. Returns one dict per course, sorted by course_id."""
    chosen, seen_in = {}, {}
    for term in sorted(records_by_term, reverse=True):   # newest first, so the first record seen wins
        for rec in records_by_term[term]:
            cid = rec["course_id"]
            chosen.setdefault(cid, rec)
            seen_in.setdefault(cid, set()).add(int(term))
    merged = []
    for cid in sorted(chosen):
        rec = dict(chosen[cid])
        rec["semesters_offered"] = sorted(seen_in[cid])
        merged.append(rec)
    return merged


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dept", type=str, required=True, help="department code, e.g. CMSC")
    ap.add_argument("--terms", nargs="+", default=DEFAULT_TERMS, help="term codes YYYYMM")
    args = ap.parse_args()
    dept = args.dept.upper()

    records_by_term = {}
    for term in args.terms:
        path = DATA / f"courses_{dept}_{term}.json"
        if not path.exists():
            raise SystemExit(f"missing {path.name}; run: python -m pod1_data_graph.pull_courses --dept {dept} --semester {term}")
        records_by_term[term] = json.loads(path.read_text(encoding="utf-8"))

    merged = merge_terms(records_by_term)
    out_path = DATA / f"courses_{dept}_merged.json"
    out_path.write_text(json.dumps(merged, indent=2), encoding="utf-8")

    newest = max(records_by_term)
    in_newest = {r["course_id"] for r in records_by_term[newest]}
    print(f"{dept}: " + ", ".join(f"{t}={len(records_by_term[t])}" for t in sorted(records_by_term, reverse=True)))
    print(f"  merged {len(merged)} courses -> {out_path}")
    print(f"  in more than one term: {sum(1 for c in merged if len(c['semesters_offered']) > 1)}")
    print(f"  not in the newest term ({newest}): {sum(1 for c in merged if c['course_id'] not in in_newest)}")


if __name__ == "__main__":
    main()
