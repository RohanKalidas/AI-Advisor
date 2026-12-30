"""Every major from the uAchieve audits: the data loads, plans work, and the converter reads audits correctly.

The audit below is made up. Real audits are never committed."""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import contract as c
from pod2_requirements.from_uachieve import Audit, choose, named_in, parse_list
from pod3_retrieval.courses import load_catalog_courses
from pod3_retrieval.evidence import render_rule
from pod3_retrieval.ids import RequirementMatcher, extract_ids
from pod4_audit_plan.planner import Planner
from pod4_audit_plan.uachieve_parser import PROGRAMS, parse_uachieve

COURSES = load_catalog_courses()
DATA = ROOT / "pod2_requirements" / "data"
REQS = [c.Requirement.model_validate(r) for f in sorted(DATA.rglob("*.json")) for r in json.loads(f.read_text(encoding="utf-8"))]
PLANNER = Planner(COURSES, REQS)
EVERYTHING = sorted({tuple(e["programs"]) for e in PROGRAMS.values() if e["programs"]})
MINORS = [p for p in EVERYTHING if p[0].endswith("-minor")]
MAJORS = [p for p in EVERYTHING if p not in MINORS]


def _plan(programs, planner=PLANNER):
    return planner.generate(c.PlanRequest(profile=c.StudentProfile(programs=list(programs)),
                                          start_term=202708, graduation_term=203105))


def _ids(plan):
    return [pc.course_id for s in plan.semesters for pc in s.courses]


# ---- the data ----------------------------------------------------------------

def test_every_program_code_has_rules():
    have = {r.program for r in REQS}
    assert len(PROGRAMS) >= 216 and len(MAJORS) >= 190
    for code, e in PROGRAMS.items():
        assert set(e["programs"]) <= have, (code, e)
        assert e["programs"] or e["note"], code


def test_no_student_details_in_the_rules():
    for f in (DATA / "uachieve").rglob("*.json"):
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"(?<!\d)\d{9}(?!\d)|HNUH\d|GPA:|JobQueue|@", text), f.name


def test_generated_rules_start_unverified():
    generated = [r for f in (DATA / "uachieve").rglob("*.json") for r in json.loads(f.read_text(encoding="utf-8"))]
    assert len(generated) > 700 and not any(r["verified"] for r in generated)


def test_every_major_plans_from_a_new_freshman():
    for programs in MAJORS:
        plan = _plan(programs)
        assert len(_ids(plan)) >= 5, (programs, _ids(plan))
        assert max(sum(p.credits for p in s.courses) + sum(g.credits for g in s.gen_eds) for s in plan.semesters) <= 18
        codes = {i.code for i in plan.issues if i.severity == "error"}
        assert codes <= {"REQUIREMENT_UNMET"}, (programs, [i.message for i in plan.issues if i.severity == "error"])


def test_plans_meet_the_rules_code_can_read():
    """Take the generated rules as verified: the plan the app makes has to satisfy them. The exceptions are
    majors that need courses the catalog data doesn't have yet."""
    def readable(rule):
        return rule.kind not in ("text", "dynamic_ulc") and all(readable(ch) for ch in rule.children)
    checked, unmet = 0, []
    for programs in MAJORS:
        mine = [r for r in REQS if r.program in programs]
        reqs = [r.model_copy(update={"verified": True, "verified_on": "2026-12-28"}) for r in mine if readable(r.rule)]
        planner = Planner(COURSES, reqs)
        plan = _plan(programs, planner)
        if any(i.course_id and ("isn't in the catalog data" in i.message or "couldn't be scheduled" in i.message)
               for i in plan.issues):
            continue
        short = {i.requirement_id for i in plan.issues if "enough matching courses" in i.message}   # says so itself
        checked += len(reqs)
        unmet += [(programs[0], rid) for rid, st in plan.requirement_status.items() if st == "unsatisfied" and rid not in short]
    assert checked > 300 and not unmet, unmet


# ---- asking about a major ----------------------------------------------------

def test_naming_a_major_finds_its_requirements():
    m = RequirementMatcher.from_dir()
    programs = {r.requirement_id: r.program for r in REQS}
    for question, want in [("what are the requirements for the economics major", {"Economics-B-A-major", "Economics-B-S-major"}),
                           ("mechanical engineering major requirements", {"Mechanical-Engineering-major"}),
                           ("finance major", {"Finance-major"})]:
        assert {programs[r] for r in m.match(question)} == want, question
        assert len(m.match(question)) >= 4
    assert not m.match("what do I need for physics")      # not the Physics major


def test_audit_code_picks_the_major():
    page = "Student, Fake\n{}\nPrepared On 01/01/2026 09:00 AM\nProgram Code {}\nCatalog Year Fall 2026\nuachieve\nFa25 ECON200 3.00 A X"
    for code, want in [("2204S", ["Economics-B-S-major"]), ("0910F", ["Mechanical-Engineering-major"]),
                       ("1701S", ["MATH-major", "MATH-statistics"]), ("0701F", ["CS-major", "CS-machine-learning"])]:
        assert parse_uachieve(page.format("Any title", code)).programs == want
    undesigned = parse_uachieve(page.format("Individualized", "49020"))
    assert any("no set requirements" in n for n in undesigned.unreadable)


# ---- the planner on the new rule shapes ----------------------------------------

def _course(cid, prereq=None, credits=3):
    return c.Course(course_id=cid, name=cid, dept_id=cid[:4], credits_min=credits, credits_max=credits,
                    semesters_offered=[202708, 202801], prereq_tree=prereq or c.PrereqNode.no_prerequisites())


def _req(rule, **k):
    return c.Requirement(requirement_id=k.pop("id", "r"), name="R", category="major", program="X-major", rule=rule,
                         source_url="https://example.edu", **k)


def test_patterns():
    pool = c.RuleNode(kind="pool", n=1, patterns=["PSYC4**", "ARTT33*", "CHIN201-206", "RUSS409+"])
    yes = ["PSYC400", "PSYC489D", "ARTT330", "CHIN206", "RUSS409A"]
    no = ["PSYC300", "ARTT340", "CHIN207", "RUSS410", "STAT400"]
    assert all(c.pool_matches(pool, x) for x in yes) and not any(c.pool_matches(pool, x) for x in no)
    assert "any 400-level PSYC" in render_rule(pool)[0]


def test_courses_that_need_each_other_are_planned_together():
    together = lambda other: c.PrereqNode(kind="course", course_id=other, concurrent_ok=True)
    courses = [_course("CHEM276", together("CHEM277")), _course("CHEM277", together("CHEM276"), 2)]
    rule = c.RuleNode(kind="all_of", children=[c.RuleNode(kind="course", course_id=x) for x in ("CHEM276", "CHEM277")])
    plan = _plan(["X-major"], Planner(courses, [_req(rule)]))
    assert [[p.course_id for p in s.courses] for s in plan.semesters] == [["CHEM276", "CHEM277"]]
    assert not [i for i in plan.issues if i.severity == "error"]


def test_a_plan_says_which_track_it_used():
    track = lambda name, n: c.RuleNode(kind="all_of", label=name, children=[c.RuleNode(kind="pool", patterns=["COMM4**"], n=n)])
    rule = c.RuleNode(kind="any_of", children=[track("Long track", 4), track("Short track", 2)])
    plan = _plan(["X-major"], Planner([_course(f"COMM40{i}") for i in range(5)], [_req(rule)]))
    assert len(_ids(plan)) == 2
    assert any("Short track" in i.message for i in plan.issues)


def test_first_year_looks_like_a_first_year():
    for programs in (["Mechanical-Engineering-major"], ["Economics-B-S-major"], ["Psychology-B-A-major"], ["Finance-major"]):
        plan = _plan(programs)
        for s in plan.semesters[:2]:
            assert not [p.course_id for p in s.courses if p.course_id[4] == "4"], (programs, s.label)
        assert any("FSAW" in g.codes for s in plan.semesters[:2] for g in s.gen_eds), programs
        ids = _ids(plan)
        assert not ({"MATH113", "MATH115"} & set(ids) and "MATH140" in ids), ids


def test_journalism_needs_statistics_and_an_option():
    ids = set(_ids(_plan(["Journalism-Broadcast-News-major"])))
    statistics = {"BIOM301", "BMGT230", "CCJS200", "ECON230", "ECON321", "EDMS451", "GEOG306", "INST314", "JOUR405",
                  "PLCY304", "PSYC200", "QMMS251", "SOCY201", "STAT400"}
    assert ids & statistics and any(x.startswith("CMSC1") for x in ids), ids


def test_no_graduate_courses():
    for programs in MAJORS:
        assert not [x for x in _ids(_plan(programs)) if x[4] > "4" and programs[0] != "MATH-major"], programs


def test_a_shared_course_goes_where_it_is_needed():
    """ENSP306 or ENSP330 meets the first requirement; only ENSP306 meets the second."""
    pool = lambda *x: c.RuleNode(kind="pool", include=list(x), n=1)
    reqs = [_req(pool("ENSP306", "ENSP330"), id="either", verified=True, verified_on="2026-12-28"),
            _req(pool("ENSP306"), id="only", verified=True, verified_on="2026-12-28")]
    done = c.StudentProfile(programs=["X-major"], courses=[c.TakenCourse(course_id=x, grade="A", credits=3) for x in ("ENSP306", "ENSP330")])
    plan = Planner([_course("ENSP306"), _course("ENSP330")], reqs).validate(done, c.Plan())
    assert set(plan.requirement_status.values()) == {"satisfied"}


def test_two_labs_means_two_labs():
    labs = [c.RuleNode(kind="any_of", children=[c.RuleNode(kind="course", course_id=x) for x in ("BSCI330", "BSCI333", "BSCI337")])
            for _ in range(2)]
    plan = _plan(["X-major"], Planner([_course(x) for x in ("BSCI330", "BSCI333", "BSCI337")],
                                      [_req(c.RuleNode(kind="all_of", children=labs))]))
    assert len(_ids(plan)) == 2


# ---- reading an audit ----------------------------------------------------------

def C(cid, required=False):
    return ("course", cid, required)


def _op(x):
    return ("op", x)


def test_lists():
    atoms = lambda *t: parse_list(list(t), None)[0]
    course = lambda x: {"kind": "course", "course_id": x}
    # "180 OR 161 (AND) 160": either lab, and the lecture
    assert atoms(C("BSCI180"), _op("OR"), C("BSCI161"), _op("(AND)"), C("BSCI160")) == [
        {"kind": "all_of", "children": [{"kind": "any_of", "children": [course("BSCI180"), course("BSCI161")]}, course("BSCI160")]}]
    # "331 & 332 (OR) 330, 410": two things to choose from
    first, second = atoms(C("BSCI331"), _op("&"), C("BSCI332"), _op("(OR)"), C("BSCI330"), _op(","), C("BSCI410"))
    assert first["kind"] == "any_of" and first["children"][0]["kind"] == "all_of" and second == course("BSCI410")
    assert len(atoms(C("ECON200"), C("AREC240"))) == 2                       # a space separates
    assert atoms(C("CHIN201"), _op("TO"), C("CHIN206"))[0]["patterns"] == ["CHIN201-206"]
    assert atoms(C("COMM304"), _op("OR"), ("gone", "398M(Fa20)")) == [course("COMM304")]


def test_choosing():
    atoms, required, _, _ = parse_list([("label", "REQUIRED"), C("COMM302", True), ("label", "CHOOSE ONE"), C("COMM201"),
                                        _op(","), C("COMM301")], "C-")
    rule, problem = choose(atoms, required, 2, 6, "C-", [], lambda a: 3)
    assert problem is None and rule["kind"] == "all_of" and rule["children"][0]["course_id"] == "COMM302"
    assert rule["children"][1]["kind"] == "any_of"
    rule, _ = choose(parse_list([C("GLBC200"), _op(","), C("GLBC360")], None)[0], [], 0, 6, None, [], lambda a: 3)
    assert rule["kind"] == "all_of"                                          # 6 credits from two 3-credit courses


def test_titles():
    assert named_in("MATH120, 136 or 140 with a grade of C- or higher") == ["MATH120", "MATH136", "MATH140"]
    assert named_in("Complete 3 ECON 400 Level Approved Courses") == []
    assert named_in("6 credits from JOUR321-389, JOUR410-469, 470-479") == []     # ranges, not three courses


AUDIT = """<!-- {"college": "TEST", "program": "Testing - 9999Z", "value": "9999Z"} -->
<div id="audit" dprog="9999Z" catlyt="202701">
 <div class="requirement category_Major" rname="T-BASE" rqdsubreq="3" rqdhours="0">
  <div class="reqTitle">Basics (Minimum grade of C-)</div>
  <div class="subrequirement" pseudo="A-1" rqdsubreq="1" rqdhours="0"><span class="status Status_OK"></span>
   <span class="subreqNumber">1)</span><span class="subreqTitle">Calculus</span>
   <table class="completed"><tr class="takenCourse"><td class="course">MATH 140</td></tr></table></div>
  <div class="subrequirement" pseudo="A-2" rqdsubreq="1" rqdhours="0"><span class="status Status_NONE"></span>
   <span class="subreqNumber">2)</span><span class="subreqTitle">Economics</span>
   <div class="selectcourses"><span class="fromcourselist"><span class="course" department="ECON" number="200">ECON 200</span></span></div></div>
  <div class="subrequirement" pseudo="A-3" rqdsubreq="1" rqdhours="0"><span class="status Status_NO"></span>
   <span class="subreqNumber">OR)</span><span class="subreqTitle"></span>
   <div class="selectcourses"><span class="fromcourselist"><span class="course" department="AREC" number="250">AREC 250</span></span></div></div>
  <div class="subrequirement" pseudo="A-4" rqdsubreq="2" rqdhours="0"><span class="status Status_NO"></span>
   <span class="subreqNumber">3)</span><span class="subreqTitle">Electives</span>
   <div class="selectcourses"><span class="fromcourselist"><span class="course" department="ECON" number="4**">ECON 4 xx</span></span></div></div>
 </div>
 <div class="requirement category_Gen_Education" rname="GENED"><div class="reqTitle">Gen Ed</div></div>
</div>"""


def test_a_minor():
    page = AUDIT.replace("Testing - 9999Z", "Minor: Testing - TT01").replace("9999Z", "TT01").replace("category_Major", "category_Minor")
    assert len(Audit(page, {}).requirements()) == 1


def test_a_whole_audit():
    a = Audit(AUDIT, {})
    (rec,) = a.requirements()                                                # Gen Eds are handled elsewhere
    rule = c.RuleNode.model_validate(rec["rule"])
    calc, econ, electives = rule.children
    assert calc.children[0].course_id == "MATH140" and calc.children[1].kind == "text"   # known to count, not the only choice
    assert any("MATH140" in gap for _, gap in a.gaps)
    assert {ch.course_id for ch in econ.children} == {"ECON200", "AREC250"}  # OR) belongs to the part before it
    assert electives.patterns == ["ECON4**"] and electives.n == 2 and electives.min_grade == "C-"


# ---------------------------------------------------------------- minors

def _issues(plan, start):
    return [i.message for i in plan.issues if i.message.startswith(start)]


def test_every_minor_plans_alongside_a_major():
    assert len(MINORS) >= 125
    major = ("CS-major", "CS-machine-learning")
    alone = set(_ids(_plan(major)))
    few = []
    for minor in MINORS:
        plan = PLANNER.generate(c.PlanRequest(profile=c.StudentProfile(programs=[*major, *minor]), start_term=202708,
                                              graduation_term=203101, max_credits_per_term=17))
        assert {r.requirement_id for r in REQS if r.program == minor[0]} <= set(plan.requirement_status), minor
        if len(set(_ids(plan)) - alone) < 2:
            few.append(minor[0])
    # Their course lists are on a web page or with an advisor, not on the audit.
    assert set(few) <= {"Jewish-Studies-minor", "Korean-Studies-minor", "Sustainability-Studies-minor",
                        "Science-Technology-and-Society-Certificate-minor"}, few


def test_a_major_and_a_minor_share_at_most_two_courses():
    over = _plan(["CS-major", "CS-general", "Computer-Science-minor"])
    assert any("CMSC330" in m and "UMD allows two" in m for m in _issues(over, "Shared courses"))
    fine = _plan(["Psychology-B-A-major", "Computer-Science-minor"])
    assert not _issues(fine, "Shared courses")
    assert {"CMSC131", "CMSC132", "CMSC216", "CMSC250", "CMSC330", "CMSC351"} <= set(_ids(fine))


def _checked(rid, program, category, rule):
    return c.Requirement(requirement_id=rid, name=f"{program}: {rid}", category=category, program=program, catalog_year=2026,
                         rule=rule, source_url="https://example.com", verified=True, verified_on="2026-12-29")


def test_a_verified_minor_can_share_courses_with_the_major_but_not_with_another_minor():
    course = {"kind": "course", "course_id": "STAT400"}
    planner = Planner(COURSES, [_checked("a", "X-major", "major", course), _checked("b", "Y-minor", "minor", course),
                                _checked("d", "Z-minor", "minor", course)])
    done = c.StudentProfile(programs=["X-major", "Y-minor", "Z-minor"],
                            courses=[c.TakenCourse(course_id="STAT400", grade="A", credits=3)])
    status = planner.validate(done, c.Plan(semesters=[])).requirement_status
    assert (status["a"], status["b"], status["d"]) == ("satisfied", "satisfied", "unsatisfied")


def test_questions_about_a_minor_find_its_rules():
    m = RequirementMatcher.from_dir()
    programs = {r.requirement_id: r.program for r in REQS}
    for question, want in (("what do I need for the statistics minor?", "Statistics-minor"),
                           ("requirements for a minor in economics", "Economics-minor"),
                           ("cs minor requirements", "Computer-Science-minor"),
                           ("Leadership Studies certificate", "Leadership-Studies-Certificate-minor")):
        assert {programs[r] for r in m.match(question)} == {want}, question
    _, mine = extract_ids("what do I still need for my minor?", m, ["CS-major", "Statistics-minor"])
    assert {programs[r] for r in mine} == {"Statistics-minor"}


def test_minors_no_longer_offered_have_no_rules():
    for code in ("AG01", "AG02", "AG03", "EN01"):
        assert not PROGRAMS[code]["programs"] and "catalog" in PROGRAMS[code]["note"]


def test_a_minor_gets_nine_upper_level_credits_or_a_warning():
    for minor in ("Urban-Studies-minor", "Public-Leadership-minor", "Rhetoric-minor", "History-minor", "Mathematics-minor"):
        assert not _issues(_plan(["Psychology-B-A-major", minor]), "Upper level"), minor
    assert _issues(_plan(["Psychology-B-A-major", "Sustainability-Studies-minor"]), "Upper level")
    assert not _issues(_plan(["Psychology-B-A-major"]), "Upper level")


# ---------------------------------------------------------------- topics numbers, catalog-only courses, replacements

def test_a_topics_number_accepts_any_letter():
    from pod2_requirements.from_uachieve import any_letter, only_lettered
    lettered = only_lettered({"HIST208A": 3, "HIST208B": 3, "HIST200": 3, "ENGL393": 3, "ENGL393X": 3, "MATH140H": 4})
    assert lettered == {"HIST208"}
    assert any_letter({"kind": "course", "course_id": "HIST208", "min_grade": "C-"}, lettered) == \
        {"kind": "pool", "patterns": ["HIST208+"], "n": 1, "min_grade": "C-"}
    assert any_letter({"kind": "pool", "include": ["HIST200", "HIST208"], "n": 1}, lettered) == \
        {"kind": "pool", "include": ["HIST200"], "patterns": ["HIST208+"], "n": 1}
    assert [x for x in _ids(_plan(["History-major"])) if x.startswith("HIST208")]


def test_400_plus_in_a_title_is_not_a_course():
    assert named_in("engineering coursework 300+, CHEM400+, CMSC400+ or PHYS400+") == []


def test_majors_changing_their_curriculum_fit_in_four_years():
    for major in ("Aerospace-Engineering-major", "Civil-Engineering-major", "Astronomy-major"):
        plan = _plan([major])
        assert not [i.message for i in plan.issues if i.severity == "error"], major
    aero = _plan(["Aerospace-Engineering-major"])
    assert not {"MATH246", "MATH461", "ENAE324", "ENAE311"} & set(_ids(aero))
    assert any("MATH243 stands in for MATH246" in i.message for i in aero.issues)


def test_courses_with_unpublished_prerequisites_wait_until_junior_year():
    where = {pc.course_id: s.term for s in _plan(["Civil-Engineering-major"]).semesters for pc in s.courses}
    assert min(where[x] for x in ("ENCE336", "ENCE342", "ENCE436", "ENCE483")) >= 202908


def test_the_schedule_wins_over_the_catalog_copy():
    copies = json.loads((ROOT / "pod1_data_graph" / "data" / "courses_0_from_catalog_parsed.json").read_text(encoding="utf-8"))
    loaded = {x.course_id: x for x in COURSES}
    for copy in copies:
        assert loaded[copy["course_id"]].semesters_offered or not copy["semesters_offered"]


# ---------------------------------------------------------------- mistakes found by comparing with the catalog

def _wild(*patterns):
    return [{"kind": "pool", "patterns": [p], "n": 1} for p in patterns]


def test_two_from_two_wildcards_is_any_two():
    """"2 ECON 300 or 400 level courses" once came out as one of each."""
    rule, _ = choose(_wild("ECON3**", "ECON4**"), [], 2, None, None, [], lambda a: 3)
    assert rule == {"kind": "pool", "patterns": ["ECON3**", "ECON4**"], "n": 2}
    rule, _ = choose([{"kind": "course", "course_id": "MUSC360"}, *_wild("MUSC4**")], [], 2, None, None, [], lambda a: 3)
    assert rule["kind"] == "all_of"


def test_popular_majors_use_the_usual_courses():
    """Read from UMD's own pages. The audits hid these, because the student who ran them had met them another way."""
    for major, usual, not_needed in (
            ("Computer-Engineering-major", {"CHEM135"}, {"CHEM132"}),
            ("Information-Systems-major", {"BMGT302"}, {"CMSC131", "CMSC132"}),
            ("Sociology-major", {"SOCY201"}, {"STAT400", "MATH141"}),
            ("Public-Health-Science-major", {"MATH120", "EPIB315"}, {"STAT400", "MATH141"}),
            ("Neuroscience-major", {"PSYC200"}, {"STAT400"})):
        planned = set(_ids(_plan([major])))
        assert usual <= planned and not not_needed & planned, (major, sorted(planned))


def test_general_chemistry_can_be_the_engineering_or_chemistry_major_version():
    animal = next(r for r in REQS if r.program == "Animal-Care-and-Management-major" and "CHEM131" in r.model_dump_json())
    assert "CHEM146" in animal.model_dump_json() and "CHEM136" in animal.model_dump_json()


def test_requirements_that_name_the_same_course_share_it():
    def always(rule):
        return {rule.course_id} if rule.kind == "course" else \
            {x for ch in rule.children for x in always(ch)} if rule.kind == "all_of" else set()
    clash = []
    for program in {r.program for r in REQS if "uachieve" in r.source_url}:
        mine = [r for r in REQS if r.program == program and not r.allow_overlap]
        clash += [(a.requirement_id, b.requirement_id) for i, a in enumerate(mine) for b in mine[i + 1:] if always(a.rule) & always(b.rule)]
    assert not clash


# ---- renumbered and repeated courses ----------------------------------------

def test_current_course_numbers_are_planned_where_the_audit_has_old_ones():
    materials = _ids(_plan(["Materials-Science-and-Engineering-major"]))
    assert "ENMA362" in materials and "ENMA457" not in materials          # the audit still says ENMA457
    turf = _plan(["Turf-and-Golf-Course-Management-major"])
    assert {"PLSC205", "PLSC401", "PLSC402"} <= set(_ids(turf))            # PLSC401 still asks for PLSC305


def test_plans_never_repeat_a_course_under_another_number():
    for programs in MAJORS:
        ids = _ids(_plan(programs))
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                if a in PLANNER.courses and b in PLANNER.courses and PLANNER._repeats(a, b):
                    # A lecture and its lab name each other in the same note.
                    assert 1 in (PLANNER.courses[a].credits_min, PLANNER.courses[b].credits_min), (programs, a, b)


def test_every_program_can_place_all_its_courses():
    for programs in EVERYTHING:
        late = [i.message for i in _plan(programs).issues if "couldn't be scheduled" in i.message]
        assert not late, (programs, late)


def test_a_language_major_meets_the_arhu_language_requirement():
    for major, dept in (("French-major", "FREN"), ("Persian-Studies-major", "PERS"), ("Chinese-major", "CHIN")):
        ids = _ids(_plan([major]))
        assert dept in {i[:4] for i in ids} and not any(i.startswith("ARAB") for i in ids), ids


def test_physical_science_astronomy_needs_both_nine_credit_groups():
    rule = next(r.rule for r in REQS if r.program == "Astronomy-Physical-Science-major" and "Physical Science Spec" in r.name)
    assert rule.kind == "all_of" and [ch.credits for ch in rule.children[:2]] == [9, 9]
    assert (rule.children[2].kind, rule.children[2].n, len(rule.children[2].children)) == ("n_of", 2, 3)


# ---- rules where every part is required --------------------------------------

def _rule(program, words):
    return next(r.rule for r in REQS if r.program == program and words in r.name)


def test_lists_that_say_complete_all_need_every_course():
    """The audit gives some "complete all of these" lists as a credit total. They aren't a free choice."""
    for program, words, needed in (
            ("Nutritional-Science-major", "Base Curriculum", {"CHEM271", "CHEM272", "BSCI223", "NFSC100"}),
            ("Physics-Biophysics-major", "Biophysics Major", {"PHYS483", "BCHM461", "CHEM241"}),
            ("Music-Professional-Voice-major", "Academic Area", {"MUSC150", "MUSC251", "MUSC361", "MUSC450"}),
            ("ENST-Ecosystem-Health-major", "ENST - Core", {"ENST200", "ENST233", "ENST360", "ENST389", "BSCI160"})):
        def always(rule):
            return {rule.course_id} if rule.kind == "course" else set().union(*map(always, rule.children)) if rule.kind == "all_of" else set()
        assert needed <= always(_rule(program, words)), (program, needed - always(_rule(program, words)))


def test_equine_studies_needs_all_three_parts():
    rule = _rule("Equine-Studies-major", "Equine Studies: Equine")
    assert rule.kind == "all_of" and len(rule.children) == 3


# ---- students partway through ------------------------------------------------

def _halfway(programs):
    full = PLANNER.generate(c.PlanRequest(profile=c.StudentProfile(programs=list(programs)), start_term=202508, graduation_term=202905))
    taken = [c.TakenCourse(course_id=x.course_id, status="completed", grade="B+", credits=x.credits, term=s.term)
             for s in full.semesters[:4] for x in s.courses]
    return full, c.StudentProfile(programs=list(programs), courses=taken)


def test_students_halfway_through_any_major_get_the_rest_of_their_plan():
    for programs in MAJORS[::4]:
        full, profile = _halfway(programs)
        plan = PLANNER.generate(c.PlanRequest(profile=profile, start_term=202708, graduation_term=203001))
        taken = {t.course_id for t in profile.courses}
        assert not taken & set(_ids(plan)), (programs, taken & set(_ids(plan)))
        assert not [i for i in plan.issues if i.severity == "error"], (programs, [i.message for i in plan.issues])
        assert len(_ids(plan)) <= len(_ids(full)) - len(taken) + 2, (programs, _ids(plan))


def test_progress_never_asks_for_a_finished_course():
    for programs in MAJORS[::9]:
        _, profile = _halfway(programs)
        plan = PLANNER.generate(c.PlanRequest(profile=profile, start_term=202708, graduation_term=203001))
        taken = {t.course_id for t in profile.courses}
        rows = PLANNER.progress(profile, plan)
        assert rows and all(r.program in programs for r, *_ in rows)
        assert not any(set(left) & taken for *_, left in rows)
        assert {x for *_, left in rows for x in left} <= set(_ids(plan))


# ---- asking about a major, the ways students do -------------------------------

def test_every_major_can_be_asked_for_in_everyday_words():
    m = RequirementMatcher.from_dir()
    owner = {r.requirement_id: r.program for r in REQS}
    for entry in PROGRAMS.values():
        if len(entry["programs"]) != 1 or entry["name"].startswith("Computer Science"):
            continue
        program, base = entry["programs"][0], re.sub(r"\s*\(.*?\)", "", entry["name"].partition(" - ")[0])
        kind = "minor" if program.endswith("-minor") else "major"
        base = entry["name"] if kind == "minor" else base
        if entry["name"].endswith("Certificate"):
            continue
        for q in (f"what do i need to {kind} in {base}?" if kind == "major" else f"requirements for a minor in {base}",
                  f"what are the {base} {kind} requirements?"):
            assert program in {owner.get(r) for r in extract_ids(q, m)[1]}, (q, program)


def test_your_own_degree_wins_when_a_name_fits_two():
    m = RequirementMatcher.from_dir()
    owner = {r.requirement_id: r.program for r in REQS}
    who = lambda programs: {owner[r] for r in extract_ids("requirements to major in econ", m, programs)[1]}
    assert who([]) == {"Economics-B-A-major", "Economics-B-S-major"}
    assert who(["Economics-B-S-major"]) == {"Economics-B-S-major"}


# ---- compared with the catalog, December 2026 ---------------------------------

def test_a_japanese_major_does_not_take_arabic():
    ids = _ids(_plan(["Japanese-major"]))
    assert "JAPN102" in ids and not [x for x in ids if x.startswith("ARAB")]


def test_dropping_an_extra_course_never_breaks_a_total_that_counted_it():
    """MATH401 looks spare once MATH405 is planned, but the major also needs eight 400-level courses."""
    plan = _plan(next(e["programs"] for e in PROGRAMS.values() if e["name"] == "Mathematics - Mathematics"))
    assert len([x for x in _ids(plan) if x[:4] in ("MATH", "STAT", "AMSC") and x[4] == "4"]) >= 8


def test_africana_studies_takes_five_courses_of_choice_not_ten():
    rule = _rule("African-American-and-Africana-Studies-major", "Choose one area")
    assert rule.kind == "any_of" and len(rule.children) == 2


def test_lists_that_need_every_course():
    for program, words, courses in (("Mechatronics-Engineering-major", "Engineering Sciences", 4),
                                    ("International-Relations-B-S-major", "Foundational", 3)):
        rule = _rule(program, words)
        assert rule.kind == "all_of" and len(rule.children) == courses, program
    assert _rule("Plant-Biology-major", "Electives").kind == "all_of"


def test_a_track_with_courses_we_cannot_plan_is_not_the_shortest():
    """Two courses missing from the catalog data once made a track look finished."""
    _, profile = _halfway(["African-American-and-Africana-Studies-major"])
    assert _ids(PLANNER.generate(c.PlanRequest(profile=profile, start_term=202708, graduation_term=203001)))
