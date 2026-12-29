"""Fill in prereq_tree and coreq_ids on the pulled courses, using the Pod 1 parser.

Run from the repo root, with the venv active:
    python -m pod1_data_graph.apply_trees --dept CMSC --semester 202608

    --dept XXXX - replace XXXX with department code
    --semester XXXX0Y - replace XXXX with year and Y with 8 for fall semester and 1 for spring

Reads   pod1_data_graph/data/courses_CMSC_202608.json          (from pull_courses; never modified)
Writes  pod1_data_graph/data/courses_CMSC_202608_parsed.json   (safe to re-run; it re-reads the pull)
Prints a report of every course whose tree contains an 'other' node for handchecking.
"""

import argparse
import json
import re
from pathlib import Path

from pydantic import ValidationError

from contract import Course, PrereqNode
from pod1_data_graph.prereq_parser import parse_prereq

DATA = Path(__file__).parent / "data"
ID = r"[A-Z]{4}\d{3}[A-Z]{0,2}"
COREQ_TEXT = re.compile(rf"{ID}(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+){ID})*")


def parse_coreqs(text):
    """Returns (ids, ok). ok is False when the text has wording we won't guess at."""
    if not text or not text.strip():
        return [], True
    cleaned = text.strip().rstrip(".").strip()
    if COREQ_TEXT.fullmatch(cleaned):
        return re.findall(ID, cleaned), True
    return [], False


def parse_cross_listed(raw, course_id):
    """Course ids in "Cross-listed with: AMSC460." (umd.io puts it in additional_info or also_offered_as)."""
    found = re.findall(ID, raw.get("also_offered_as") or "")
    for m in re.finditer(rf"Cross-?listed with:?\s*((?:{ID}(?:\s*,\s*(?:and\s+)?|\s+and\s+)?)+)", raw.get("additional_info") or "", re.I):
        found += re.findall(ID, m.group(1))
    return [cid for cid in dict.fromkeys(found) if cid != course_id]


def add_parsed_fields(rec):
    """A pulled course dict with prereq_tree, coreq_ids and cross_listed_ids filled in from its raw text.
    Safe to run again on an already parsed record, for example after improving the parser."""
    raw = rec.get("raw") or {}
    return {**rec,
            "prereq_tree": prereq_tree(raw).model_dump(mode="json"),
            "coreq_ids": parse_coreqs(raw.get("coreqs"))[0],
            "cross_listed_ids": parse_cross_listed(raw, rec["course_id"])}


# Renumbered courses with no "Formerly" note. Checked by hand: UMD gives credit for only one of each pair and has
# dropped the old number.
RENUMBERED = {
    "BMGT490": "BMGT490H", "ENMA457": "ENMA362", "GVPT409A": "GVPT413", "HCAI121": "PHIL121", "JOUR300":
    "JOUR402", "LARC412": "LARC415", "PLSC130": "AGST130", "PLSC204": "INAG250", "PLSC235": "INAG235", "PLSC272":
    "INAG272", "PLSC361": "PLSC251", "PLSC407": "AGST400", "SOCY441": "SOCY241", "WGSS420": "AAST420", "WMST420":
    "AAST420",
}


def new_numbers(courses, dropped_only=True):
    """Old course number -> its current ones, from the catalog's "Formerly" notes: PLSC305 is PLSC205 now.
    Takes course dicts from every department. With dropped_only=False, also old numbers the data still has from an
    earlier term (ENCE201, now ENCE203). UMD reuses numbers, so those need a matching name or credit note too."""
    known, new = {c["course_id"]: c for c in courses}, {}
    for c in courses:
        raw = c.get("raw") or {}
        if int(c["course_id"][4]) < 5 and not c["course_id"].endswith("H"):
            for old in re.findall(rf"{ID}\b", raw.get("formerly") or ""):
                if old not in known or not dropped_only and old != c["course_id"] and (
                        old in (raw.get("credit_granted_for") or "") or known[old]["name"] == c["name"]):
                    new.setdefault(old, []).append(c["course_id"])
    new.update({old: [cid] for old, cid in RENUMBERED.items() if old not in known and cid in known})
    return {old: sorted(ids) for old, ids in new.items()}


def accept_new_numbers(node, new, course_id=None, together=lambda cid: False):
    """A prerequisite tree where an old course's current number counts too. The catalog's own text isn't changed.
    together(cid) is True if that course says to take this one at the same time, so this one can't come later."""
    if node["kind"] == "course":
        ids = [c for c in new.get(node["course_id"], []) if c != course_id]
        if ids:
            return {"kind": "any_of", "children": [{**node, "course_id": c, "concurrent_ok": node.get("concurrent_ok") or together(c)}
                                                   for c in ids] + [node]}
        return node
    if not node.get("children"):
        return node
    named = {c["course_id"] for c in node["children"] if c["kind"] == "course"}
    children = []
    for c in node["children"]:
        if c["kind"] == "course" and named & set(new.get(c["course_id"], [])):
            children.append(c)                       # the list already names the current number
            continue
        c = accept_new_numbers(c, new, course_id, together)
        children += c["children"] if c["kind"] == node["kind"] == "any_of" else [c]
    return {**node, "children": children}


def cut_off_sentences(raw):
    """The rest of the prerequisites, when umd.io put it in additional_info: [("and" or "or", sentence)].

    The catalog writes "Minimum grade of C- in CHEM131 and CHEM132. And minimum grade of C- in BSCI170 and
    BSCI171; or ...". umd.io keeps the first sentence in prereqs and moves the others to the start of
    additional_info. Only sentences at the very start that begin with And or Or belong to the prerequisites."""
    if not (raw.get("prereqs") or "").strip():
        return []
    out = []
    for sentence in re.split(r"\.\s*(?=[A-Z(])", (raw.get("additional_info") or "").strip()):
        m = re.match(r"(And|Or)\s+(.*)", sentence.strip(), re.S)
        if not m:
            break
        if re.search(r"in the prerequisites|\(Doctoral\)|\(Master's\)", m[2]):
            continue                 # a note about grades in the courses above, or a way in for graduate students only
        out.append((m[1].lower(), m[2].strip().rstrip(".") + "."))
    return out


def prereq_tree(raw):
    """The whole prerequisite as one tree, with any sentences umd.io cut off joined back on."""
    tree = parse_prereq(repair_prereq_text(raw))
    for joiner, sentence in cut_off_sentences(raw):
        more = parse_prereq(sentence)
        kind = "all_of" if joiner == "and" else "any_of"
        tree = PrereqNode(kind=kind, children=(tree.children if tree.kind == kind and tree.children else [tree]) + [more])
    return tree


def repair_prereq_text(raw):
    """Return the prerequisite text to parse. Normally just raw["prereqs"].

    umd.io splits some sentences at the first period of "e.g." / "i.e.": prereqs then ends at "(e."
    and the rest ("g., MATLAB, R) is required.") is somewhere in additional_info. If the pieces match
    exactly, join them; otherwise return prereqs unchanged. Only a copy is returned, raw is never edited.
    """
    prereqs = raw.get("prereqs") or ""
    extra = raw.get("additional_info") or ""
    m = re.search(r"\(([ei])\.\s*$", prereqs)
    if not m:
        return prereqs
    second_half = "g." if m.group(1) == "e" else "e."
    start = re.search(rf"(?<![\w.]){re.escape(second_half)},", extra)
    if not start:
        return prereqs
    depth, closed, end = 1, False, len(extra)
    for i in range(start.start(), len(extra)):
        ch = extra[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            closed = closed or depth == 0
        elif ch == "." and closed and depth == 0:
            end = i + 1   # the period that ends the sentence after the closing parenthesis
            break
    if not closed:
        return prereqs
    return prereqs.rstrip() + extra[start.start():end].rstrip()


def other_texts(node):
    """Wording of every 'other' node inside a tree (as a plain dict from model_dump)."""
    if node["kind"] == "other":
        return [node.get("text") or ""]
    found = []
    for child in node.get("children", []):
        found.extend(other_texts(child))
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dept", type=str, default=None, help="department code, e.g. CMSC")
    ap.add_argument("--semester", type=str, default="202608", help="term code YYYYMM, must match the pull")
    args = ap.parse_args()
    dept = args.dept.upper() if args.dept else None
    stem = "courses" + (f"_{dept}" if dept else "") + f"_{args.semester}"
    src, dst = DATA / f"{stem}.json", DATA / f"{stem}_parsed.json"

    records = json.loads(src.read_text(encoding="utf-8"))
    out, failed, with_other, coreq_unparsed, repaired = [], [], [], [], []
    for rec in records:
        raw = rec.get("raw") or {}
        rec = add_parsed_fields(rec)
        prereq_text = repair_prereq_text(raw)
        if prereq_text != (raw.get("prereqs") or ""):
            repaired.append((rec["course_id"], prereq_text))
        tree = rec["prereq_tree"]
        _, ok = parse_coreqs(raw.get("coreqs"))
        if not ok:
            coreq_unparsed.append((rec["course_id"], raw.get("coreqs")))
        others = other_texts(tree)
        if others:
            with_other.append((rec["course_id"], others))
        try:
            out.append(Course.model_validate(rec))
        except ValidationError as e:
            failed.append((rec.get("course_id"), str(e)[:200]))

    dst.write_text(json.dumps([c.model_dump(mode="json") for c in out], indent=2), encoding="utf-8")
    print(f"wrote {len(out)} courses to {dst}")
    print(f"failed validation: {len(failed)}")
    for cid, err in failed:
        print("  ", cid, err)
    print(f"trees with an 'other' node: {len(with_other)} of {len(out)}")
    for cid, others in with_other:
        print("  ", cid, others)
    print(f"coreq text left unparsed: {len(coreq_unparsed)}")
    for cid, text in coreq_unparsed:
        print("  ", cid, text)
    print(f"cut-off prerequisite text repaired: {len(repaired)}")
    for cid, text in repaired:
        print("  ", cid, text)


if __name__ == "__main__":
    main()
