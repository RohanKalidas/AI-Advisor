import pathlib
from pod1_data_graph.prereq_parser import parse_prereq

def has_other(n):
    return n.kind == "other" or any(has_other(k) for k in n.children)

path = pathlib.Path(__file__).parent / "data" / "prereq_sentences.txt"
total = clean = 0
for line in path.read_text(encoding="utf-8").splitlines():
    if " | " not in line:
        continue
    cid, text = line.split(" | ", 1)
    total += 1
    if has_other(parse_prereq(text)):
        print("has 'other':", cid)
    else:
        clean += 1
print(f"{clean}/{total} fully parsed into courses only")