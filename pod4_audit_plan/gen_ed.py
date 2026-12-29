"""Gen Eds in the plan: which ones a student still needs, and slots for them in each semester.

Which Gen Ed to take is the student's choice, so a plan gets slots ("Humanities + Big Question") with a
few example courses, never a course picked for them. The rules come from
pod2_requirements/data/gen_ed/gen_ed_requirements.json:
  * Fundamental Studies: FSAW, FSPW, FSOC, FSMA, FSAR, one course each. One course can meet both FSMA and FSAR.
  * Distributive Studies: 8 courses, 2 each of DSHS, DSHU, natural sciences (DSNS/DSNL, one with a lab) and
    DSSP (one outside the major). A course fills only one of these 8.
  * Big Question (SCIS): 2 of those 8, taken at UMD.
  * Diversity: 2 courses, DVUP + DVUP or DVUP + DVCC. They may be among the 8.

How umd.io tags a course (Course.gen_ed): the codes inside one inner list all count together, and separate
inner lists are alternatives. [["DSHU"], ["DSSP", "SCIS"]] is DSHU, or DSSP and SCIS. "DSNL|BSCI180" is
lab credit that needs BSCI180 as well.
"""
import re
from dataclasses import dataclass, field

from contract import GenEdSlot, PlannedSemester, TakenCourse

FUNDAMENTAL = ("FSAW", "FSMA", "FSAR", "FSOC", "FSPW")
# The 8 Distributive Studies places, and the codes that fill each.
PLACES = [("DSHS", ("DSHS",)), ("DSHS", ("DSHS",)), ("DSHU", ("DSHU",)), ("DSHU", ("DSHU",)),
          ("DSNL", ("DSNL",)), ("DSNS", ("DSNS", "DSNL")), ("DSSP-outside", ("DSSP",)), ("DSSP", ("DSSP",))]
NAMES = {
    "FSAW": "Academic Writing", "FSPW": "Professional Writing", "FSOC": "Oral Communication", "FSMA": "Math",
    "FSAR": "Analytic Reasoning", "DSHS": "History and Social Sciences", "DSHU": "Humanities",
    "DSNL": "Natural Sciences with lab", "DSNS": "Natural Sciences", "DSSP": "Scholarship in Practice",
    "SCIS": "Big Question", "DVUP": "Diversity: Plural Societies", "DVCC": "Diversity: Cultural Competence",
}
# requirement_id -> the needs that must all be met for it
REQUIREMENT_NEEDS = {
    "gen-ed-academic-writing": ("FSAW",), "gen-ed-professional-writing": ("FSPW",),
    "gen-ed-oral-communication": ("FSOC",), "gen-ed-mathematics": ("FSMA",), "gen-ed-analytic-reasoning": ("FSAR",),
    "gen-ed-history-social-sciences": ("DSHS",), "gen-ed-humanities": ("DSHU",),
    "gen-ed-natural-sciences": ("DSNL", "DSNS"), "gen-ed-scholarship-in-practice": ("DSSP",),
    "gen-ed-big-question": ("SCIS",), "gen-ed-diversity": ("DVUP", "DVCC"),
}
NO_CREDIT_GRADES = {"W", "I", "F", "P", "S"}          # Gen Eds can't be taken pass-fail
TARGET_CREDITS = 15                                    # a normal semester, before going up to the student's limit
_IRREGULAR_RE = re.compile(r"[A-Z]{4}\d(?:69|79|86|88|89|98|99)")   # special topics change every term


@dataclass
class Needs:
    fundamental: list = field(default_factory=list)    # codes still missing
    places: list = field(default_factory=list)         # indexes into PLACES still empty
    big_question: int = 0
    diversity: list = field(default_factory=list)      # each entry: the codes that would meet it

    def missing_codes(self):
        out = set(self.fundamental) | {PLACES[i][0].split("-")[0] for i in self.places}
        if self.big_question:
            out.add("SCIS")
        return out | {code for codes in self.diversity for code in codes}


def groups(course, have):
    """A course's alternatives as sets of codes. Lab credit tied to a lab course needs that course too."""
    out = []
    for inner in course.gen_ed:
        codes = set()
        for tag in inner:
            code, _, partner = tag.partition("|")
            if not partner or partner in have:
                codes.add(code)
        if codes:
            out.append(codes)
    return out


def _mentions_any(node, ids):
    return node is not None and (node.course_id in ids or any(_mentions_any(ch, ids) for ch in node.children))


def remaining(taken, courses, major_dept=None, major_ids=frozenset()):
    """What is still needed, given `taken` (TakenCourse rows: finished, in progress or already planned)."""
    have = {}
    for t in taken:
        grade = (t.grade or "").strip().upper()
        if grade in NO_CREDIT_GRADES:
            continue
        course = courses.get(t.course_id) or courses.get(t.course_id.removesuffix("H"))
        if course is not None and (t.course_id not in have or t.status != "transfer"):
            have[t.course_id] = (course, t.status == "transfer", grade)
    options = {cid: groups(course, set(have)) for cid, (course, _, _) in have.items()}
    codes = {cid: set().union(*g) if g else set() for cid, g in options.items()}

    met = set()
    for cid, cs in codes.items():
        met |= cs & set(FUNDAMENTAL) - ({"FSAW"} if have[cid][2].startswith("D") else set())   # FSAW needs a C-
        if "FSAR" in cs and "FSMA" not in met:
            # An Analytic Reasoning course that has Fundamental Math as a prerequisite also meets Math.
            math = {x for x, c in courses.items() if any("FSMA" in g for g in c.gen_ed)}
            if _mentions_any(have[cid][0].prereq_tree, math):
                met.add("FSMA")

    def group_for(cid, place):
        name, accepted = PLACES[place]
        if name == "DSSP-outside" and (cid in major_ids or cid[:4] == major_dept):
            return None
        fits = [g for g in options[cid] if g & set(accepted)]
        return max(fits, key=len) if fits else None

    # Match courses to the 8 places. Courses are taken in order of how much else they cover, and a course
    # that has a place never loses it, so Big Question and Diversity courses get in first.
    filled = {}
    def assign(cid, seen):
        for p in range(len(PLACES)):
            if p in seen or group_for(cid, p) is None:
                continue
            seen.add(p)
            if p not in filled or assign(filled[p], seen):
                filled[p] = cid
                return True
        return False
    for cid in sorted(options, key=lambda x: (-("SCIS" in codes[x] and not have[x][1]), -len(codes[x] & {"DVUP", "DVCC"}), x)):
        assign(cid, set())

    placed = {cid: group_for(cid, p) for p, cid in filled.items()}
    big = sum("SCIS" in g and not have[cid][1] for cid, g in placed.items())      # must be taken at UMD
    counted = {cid: placed.get(cid, codes[cid]) for cid in options}
    plural = sum("DVUP" in g for g in counted.values())
    cultural = sum("DVCC" in g and "DVUP" not in g for g in counted.values())
    diversity = []
    if plural == 0:
        diversity.append(("DVUP",))
    if min(plural, 2) + min(cultural, 1) + len(diversity) < 2:
        diversity.append(("DVUP", "DVCC"))
    return Needs(fundamental=[c for c in FUNDAMENTAL if c not in met],
                 places=[p for p in range(len(PLACES)) if p not in filled],
                 big_question=max(0, 2 - big), diversity=diversity)


class GenEdPlanner:
    def __init__(self, courses):
        self.courses = courses

    def _examples(self, wanted, exclude_dept, taken, interests, limit=3):
        """Courses with every wanted code at once, open to anyone, that match the student's interests or
        run most often. [] means no course covers the combination."""
        found = []
        words = [w for phrase in interests for w in re.findall(r"[a-z]{4,}", phrase.lower())]
        for cid, c in self.courses.items():
            if (not c.gen_ed or cid in taken or cid[4] not in "1234" or cid[:4] == exclude_dept or len(cid) > 7
                    or _IRREGULAR_RE.match(cid) or c.credits_min < 3
                    or ((c.raw.restrictions or "").strip() and "FSPW" not in wanted)):   # FSPW: "60 credits"
                continue
            if not any(wanted <= {t for t in inner if "|" not in t} for inner in c.gen_ed):
                continue
            tree = c.prereq_tree
            is_open = tree is not None and tree.kind == "all_of" and not tree.children
            if not is_open and not wanted & {"FSPW", "FSMA", "FSAR"}:
                continue                                    # writing and math Gen Eds do have prerequisites
            text = f"{c.name} {c.description}".lower()
            found.append((-sum(w in text for w in words), not is_open, -len(c.semesters_offered), cid[4:], cid))
        found.sort()
        out, depts = [], set()
        writing = wanted & {"FSAW", "FSPW"}                 # all in English
        for *_, cid in found:                               # one per department, so the examples are varied
            if cid[:4] not in depts or writing:
                out.append(cid)
                depts.add(cid[:4])
            if len(out) == limit:
                break
        return out

    def slots(self, needs, major_dept, taken, interests=()):
        """The fewest slots that cover the needs: Big Question and Diversity go inside Distributive Studies
        places whenever real courses exist that cover both."""
        out, shown = [], set()

        def add(wanted, credits=3.0, label_codes=None, dept=None):
            # Different examples when the same kind of slot comes up twice.
            examples = (self._examples(set(wanted), dept, taken | shown, interests)
                        or self._examples(set(wanted), dept, taken, interests))
            shown.update(examples)
            out.append(GenEdSlot(label=" + ".join(NAMES[c] for c in label_codes or sorted(wanted)), codes=sorted(wanted),
                                 credits=credits, examples=examples))

        fundamental = list(needs.fundamental)
        if {"FSMA", "FSAR"} <= set(fundamental):
            fundamental = [c for c in fundamental if c not in ("FSMA", "FSAR")]
            add({"FSMA", "FSAR"}, label_codes=("FSMA", "FSAR"))
        for code in fundamental:
            add({code})

        extras = [("SCIS",)] * needs.big_question
        diversity = list(needs.diversity)
        for p in needs.places:
            code = PLACES[p][0].split("-")[0]
            dept = major_dept if PLACES[p][0] == "DSSP-outside" else None
            wanted = [code]
            for pool in (extras, diversity):
                # Never both on one slot: it would leave the student very few courses to choose from.
                if pool and len(wanted) == 1 and len(self._examples({code, pool[0][0]}, dept, taken, ())) == 3:
                    wanted.append(pool.pop(0)[0])
            add(set(wanted), 4.0 if code == "DSNL" else 3.0, wanted, dept)
        for codes in extras + diversity:                    # nothing left to combine them with
            add({codes[0]})
        return out

    def add_to(self, semesters, terms, label, slots, earned, max_credits):
        """Put slots into semesters. Returns (semesters, slots that didn't fit)."""
        by_term = {t: PlannedSemester(term=t, label=label(t)) for t in terms}
        by_term.update({s.term: s.model_copy(update={"gen_eds": list(s.gen_eds)}) for s in semesters})
        order = sorted(by_term)
        total = lambda t: by_term[t].total_credits

        # Finish with the major if there's room; only then use later, otherwise empty semesters.
        busy = [t for t in order if by_term[t].courses]
        if busy:
            until_done = [t for t in order if t <= busy[-1]]
            if sum(max(0, TARGET_CREDITS - total(t)) for t in until_done) >= sum(s.credits for s in slots) + 3:
                order = until_done

        def put(slot, choices, caps=(min(TARGET_CREDITS, max_credits), max_credits)):
            for cap in caps:
                fits = [t for t in choices if total(t) + slot.credits <= cap]
                if fits:
                    by_term[min(fits, key=lambda t: (total(t), t)) if slot.codes[0] not in ("FSAW", "FSAR", "FSMA")
                            else fits[0]].gen_eds.append(slot)
                    return True
            return False

        left = []
        early = [s for s in slots if set(s.codes) & {"FSAW", "FSMA"}]       # by 30 credits, so as soon as possible
        late = [s for s in slots if "FSPW" in s.codes]
        # Hold a place for Professional Writing in the second half of the plan, after 60 credits.
        def after_60():
            done, out = earned, []
            for t in order:
                if done >= 60:
                    out.append(t)
                done += total(t)
            return out
        for s in early + [s for s in slots if s not in early and s not in late]:
            # A full first year is better than Academic Writing in the third.
            if not (s in early and put(s, order[:2])) and not put(s, order):
                left.append(s)
        for s in late:
            if not put(s, after_60() or order[-1:]):
                left.append(s)
        return [by_term[t] for t in sorted(by_term) if by_term[t].courses or by_term[t].gen_eds], left


def as_taken(semesters):
    return [TakenCourse(course_id=pc.course_id, credits=pc.credits) for s in semesters for pc in s.courses]
