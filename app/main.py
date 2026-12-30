"""The one FastAPI app. Thin: validate the request, call the pod, return the contract's shape.

Run from the repo root:
    uvicorn app.main:app --reload --port 8000

ADVISOR_FAKE=1 serves canned answers (no API keys needed) so the frontend can be built and demoed
without the LLM or Pinecone. Never log request bodies: they contain audits and chat history.
"""

from __future__ import annotations

import os
import re
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, HTTPException, UploadFile, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.uachieve import looks_like_uachieve, parse_uachieve, pdf_to_text
from contract import (Answer, AskRequest, AuditParseRequest, Citation, Course, Plan, PlanRequest,
                      StudentProfile, ValidatePlanRequest)
from pod3_retrieval.config import load_env
from pod4_audit_plan.uachieve_parser import PROGRAMS

ROOT = Path(__file__).resolve().parents[1]
load_env()   # LLM_API_KEY, PINECONE_API_KEY


class FakeAdvisor:
    """Canned answers shaped exactly like the real thing, for frontend work."""

    def answer(self, question, profile=None, history=None) -> Answer:
        q = question.lower()
        if "weather" in q or "pizza" in q:
            return Answer(text="I can only help with UMD courses, prerequisites, and degree requirements.",
                          status="off_topic")
        if "quantum" in q:
            return Answer(text="I couldn't find anything in the catalog that supports an answer.",
                          status="insufficient_evidence")
        return Answer(
            text="CMSC216 requires a C or better in CMSC132 (fake demo answer).",
            status="answered",
            citations=[Citation(source_type="course", source_id="CMSC216",
                                detail="prereq: CMSC132", source_url="https://example.com/CMSC216")],
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.getenv("ADVISOR_FAKE") == "1":
        app.state.advisor = FakeAdvisor()
    else:
        from pod3_retrieval.advisor import PodThreeAdvisor   # heavy imports only when real
        app.state.advisor = PodThreeAdvisor.default()         # built once, never per question
    # Pod 4 needs only local data (no API keys), so it loads in both real and fake mode.
    from pod3_retrieval.store import CatalogStore
    from pod4_audit_plan.audit_parser import AuditParser
    from pod4_audit_plan.planner import Planner

    store = CatalogStore.default()
    app.state.audit_parser = AuditParser()
    app.state.planner = Planner(list(store.courses._courses.values()), list(store.requirements.values()))
    yield


app = FastAPI(title="UMD AI Advisor", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict:
    return {"ok": True}


# "What should I take next semester?" is answered by the planner, not the LLM: code decides the plan.
# A question that names a course ("Can I take CMSC421 next semester?") is an eligibility check, so it
# still goes to the advisor.
PLANNING_RE = re.compile(
    r"\b(next (semester|term)|what (classes|courses) should i take|what should i take|"
    r"which (classes|courses) should i take|plan (my|out)|(four|4)[- ]year plan|semester plan|"
    r"schedule for (spring|fall))\b", re.I)
COURSE_ID_RE = re.compile(r"\b[A-Z]{4}\s?\d{3}[A-Z]{0,2}\b", re.I)


def is_planning_question(question: str) -> bool:
    return bool(PLANNING_RE.search(question)) and not COURSE_ID_RE.search(question)


def next_term(today: Optional[date] = None) -> int:
    """The next Fall or Spring to plan from: Aug-Dec -> next Spring, Jan-Jul -> this Fall."""
    t = today or date.today()
    return (t.year + 1) * 100 + 1 if t.month >= 8 else t.year * 100 + 8


def default_plan_request(profile: StudentProfile, today: Optional[date] = None) -> PlanRequest:
    start = next_term(today)
    grad = profile.target_graduation_term
    if not grad or grad < start:
        grad = start + 300                      # three years out, same season
    return PlanRequest(profile=profile, start_term=start, graduation_term=grad)


# "What gen eds do I still need?" with an audit loaded: code compares the student's courses with the rules.
# Without an audit, or about a specific course or category, it goes to the advisor.
_GEN_ED = r"gen(?:eral)?[\s-]?ed(?:s|ucation)?(?:\s+(?:courses?|classes|requirements?))?"
GEN_ED_RE = re.compile(
    rf"\b(?:what|which)\s+(?:other\s+|more\s+)?{_GEN_ED}\s+(?:do|should|can|must|have|am)\s+i\b|"
    rf"\b(?:what|which)\s+{_GEN_ED}\s+(?:are|is)\s+(?:left|remaining|missing)\b|"
    rf"\bmy\s+(?:remaining|missing)\s+{_GEN_ED}\b|\b{_GEN_ED}\s+(?:do\s+)?i\s+(?:still\s+)?(?:need|have\s+left)\b", re.I)


def is_gen_ed_question(question: str) -> bool:
    return bool(GEN_ED_RE.search(question)) and not COURSE_ID_RE.search(question)


def gen_ed_answer(profile: StudentProfile) -> Answer:
    """The Gen Eds this student still needs, worked out by code from their audit."""
    slots = app.state.planner.gen_ed_slots(profile)
    lines = ["Going by the courses in your audit, you still need these Gen Eds:"] if slots else \
        ["Going by the courses in your audit, you've covered every Gen Ed."]
    lines += [_gen_ed_line(g).replace("Gen Ed: ", "", 1) for g in slots]
    if slots:
        lines += ["", "The examples are suggestions; any course with the same Gen Ed codes works. Where a line has two "
                      "categories, one course can cover both."]
    lines += ["", "I can't see exemptions, so check this against the Gen Ed section of your uAchieve audit."]
    citations = [Citation(source_type="requirement", source_id=r.requirement_id, detail=r.name,
                          source_url=r.source_url, as_of=r.verified_on)
                 for r in app.state.planner.requirements if r.requirement_id in GEN_ED_SOURCES]
    return Answer(text="\n".join(lines), status="answered", citations=citations)


GEN_ED_SOURCES = ("gen-ed-distributive-allocation", "gen-ed-big-question", "gen-ed-diversity", "gen-ed-minimum-credits")


def _gen_ed_line(g) -> str:
    examples = f", for example {' or '.join(g.examples[:2])}" if g.examples else ""
    return f"• Gen Ed: {g.label} ({g.credits:g} credits){examples}"


# "What do I still need for my major?" with an audit loaded. The LLM only gets the rules, not what the student has
# finished, so code compares the two.
PROGRESS_RE = re.compile(
    r"\b(?:what|which)\b.{0,40}\b(?:still\s+(?:need|have|missing)|have\s+left|left\s+to\s+take|am\s+i\s+missing|remaining|"
    r"do\s+i\s+have\s+to\s+finish)\b|\bam\s+i\s+on\s+track\b|\bhow\s+(?:close|far)\s+am\s+i\b|"
    r"\bwhat(?:'s|\s+is)\s+left\b", re.I)


def is_progress_question(question: str) -> bool:
    return bool(PROGRESS_RE.search(question)) and not COURSE_ID_RE.search(question) and not re.search(rf"\b{_GEN_ED}\b", question, re.I)


def progress_answer(profile: StudentProfile, question: str = "") -> Answer:
    """Which requirements look finished, and which courses the plan would use for the rest. Written by code."""
    planner = app.state.planner
    rows = planner.progress(profile, planner.generate(default_plan_request(profile)))
    if re.search(r"\bminor\b", question, re.I) and any(r.category == "minor" for r, *_ in rows):
        rows = [x for x in rows if x[0].category == "minor"]
    done = [x for x in rows if x[1] == "satisfied"]
    short = lambda r: re.sub(r"\s*[\[(](?:must earn|minimum grade|grade of)[^\])]*[\])]", "", r.name.split(": ", 1)[-1], flags=re.I)
    lines = ["Here's where you stand, counting classes in progress as passed."]
    if done:
        lines += ["", "Looks finished:"] + [f"• {short(r)}" for r, *_ in done]
    still = [x for x in rows if x[1] != "satisfied" and x[3]]
    unsure = [x for x in rows if x[1] != "satisfied" and not x[3]]
    likely = [x for x in unsure if x[2]]                  # has courses that count, but part of the rule is only words
    # "CS Upper Level Concentration policies", "... 12 credits in one discipline": one thing to a student.
    ask_about = list(dict.fromkeys(re.sub(r"^(.*\bUpper Level Concentration)\b.*", r"\1", short(r)) for r, _, have, _ in unsure if not have))
    if still:
        lines += ["", "Still open:"]
        lines += [f"• {short(r)}: for example {', '.join(left)}" + (" (an advisor has to check part of it)" if state == "unverified" else "")
                  for r, state, _, left in still]
    if likely:
        lines += ["", "Probably covered, but have an advisor confirm:"]
        lines += [f"• {short(r)}: {', '.join(have[:6])}" for r, _, have, _ in likely]
    if ask_about:
        lines += ["", "I can't check these from an audit, so ask your advisor: " + "; ".join(ask_about) + "."]
    if not still and not unsure:
        lines += ["", "Every requirement looks finished."]
    lines += ["", "Other courses can often count too. Your official audit and your advisor have the final say."]
    citations = [Citation(source_type="requirement", source_id=r.requirement_id, detail=r.name, source_url=r.source_url or None)
                 for r, *_ in [*done, *still, *likely]] or [Citation(source_type="requirement", source_id=rows[0][0].requirement_id)]
    text = "\n".join(lines)
    return Answer(status="answered", text=text[:3500], citations=citations)


def plan_answer(profile: Optional[StudentProfile]) -> Answer:
    """A next-semester suggestion built by the planner. The text is written by code, not the LLM."""
    if profile is None or not profile.courses:
        return Answer(status="insufficient_evidence",
                      text="Upload your degree audit first (Degree audit in the sidebar, then Read audit), "
                           "and I can suggest courses based on what you've already taken.")
    if not profile.programs:
        return Answer(status="insufficient_evidence",
                      text="I couldn't tell your major or track from that audit, so I can't plan for it. "
                           "Check that you uploaded your uAchieve degree audit.")
    try:
        plan = app.state.planner.generate(default_plan_request(profile))
    except Exception:
        return Answer(status="insufficient_evidence",
                      text="I couldn't build a plan from that audit right now. Try the Generate 4-year plan button, "
                           "or ask an academic advisor.")
    no_rules = next((i.message for i in plan.issues if "doesn't have the degree requirements" in i.message), None)
    if no_rules:
        first = plan.semesters[0].gen_eds if plan.semesters else []
        extra = "\n\nYou can still plan Gen Eds. For " + plan.semesters[0].label + ":\n" + \
            "\n".join(_gen_ed_line(g) for g in first) if first else ""
        return Answer(status="insufficient_evidence", text=no_rules + "." + extra)
    if not plan.semesters:
        return Answer(status="insufficient_evidence",
                      text="I couldn't find any remaining required courses to schedule from your audit. "
                           "Electives and any upper level concentration still need an advisor's review.")

    courses = app.state.planner.courses
    first = plan.semesters[0]
    lines = [f"Here's what I'd suggest for {first.label}, based on your audit:"]
    for pc in first.courses:
        c = courses.get(pc.course_id)
        lines.append(f"• {pc.course_id}" + (f" {c.name}" if c else "") + f" ({pc.credits:g} credits)")
    lines += [_gen_ed_line(g) for g in first.gen_eds]
    lines.append(f"That's {first.total_credits:g} credits.")
    if any(not pc.offering_confirmed for pc in first.courses):
        lines.append(f"The {first.label} schedule isn't published yet, so these are based on when each course "
                     "ran in past semesters.")
    if len(plan.semesters) > 1:
        lines.append("")
        lines.append("After that: " + "; ".join(
            f"{s.label}: " + ", ".join([c.course_id for c in s.courses] + [f"{g.label} Gen Ed" for g in s.gen_eds])
            for s in plan.semesters[1:]) + ".")
    lines.append("")
    if plan.status == "invalid":
        errors = [i.message for i in plan.issues if i.severity == "error"][:2]
        lines.append("Heads up, this plan has problems: " + " ".join(errors))
    elif plan.status == "plausible":
        lines.append("Some parts can't be fully checked yet (unpublished schedules, or requirements that need "
                     "an advisor), so confirm with your advisor before registering.")
    else:
        lines.append("Every requirement check passed.")
    citations = [Citation(source_type="course", source_id=pc.course_id, detail=f"planned for {first.label}",
                          as_of=courses[pc.course_id].fetched_on if pc.course_id in courses else None)
                 for pc in first.courses]
    citations += [Citation(source_type="course", source_id=cid, detail="Gen Ed example", as_of=courses[cid].fetched_on)
                  for g in first.gen_eds for cid in g.examples[:2]]
    if not citations:                       # nothing to point to: the contract needs a source for an answer
        return Answer(text="\n".join(lines), status="insufficient_evidence")
    return Answer(text="\n".join(lines), status="answered", citations=citations)


@app.post("/ask", response_model=Answer)
def ask(req: AskRequest) -> Answer:
    if is_planning_question(req.question):
        return plan_answer(req.profile)
    if is_gen_ed_question(req.question) and req.profile is not None and req.profile.courses:
        return gen_ed_answer(req.profile)
    if is_progress_question(req.question) and req.profile is not None and req.profile.courses and app.state.planner.knows(req.profile):
        return progress_answer(req.profile, req.question)
    return app.state.advisor.answer(req.question, req.profile, req.history)


MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def _parse_audit_text(text: str) -> StudentProfile:
    """UMD uAchieve audits go through app/uachieve.py; anything else to Pod 4's parser."""
    if looks_like_uachieve(text):
        return parse_uachieve(text)
    return app.state.audit_parser.parse(text)


@app.post("/audit/parse", response_model=StudentProfile)
def parse_audit(req: AuditParseRequest) -> StudentProfile:
    return _parse_audit_text(req.audit_text)


@app.post("/audit/parse-file", response_model=StudentProfile)
def parse_audit_file(file: UploadFile = File(...)) -> StudentProfile:
    """A PDF or .txt audit, as downloaded. Errors never echo the file's contents."""
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="That file is too large for an audit (5 MB max).")
    if data[:5] == b"%PDF-":
        try:
            text = pdf_to_text(data)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(status_code=422, detail="Upload a PDF or a plain-text (.txt) audit.")
    return _parse_audit_text(text)


@app.post("/plan/validate", response_model=Plan)
def validate_plan(req: ValidatePlanRequest) -> Plan:
    return app.state.planner.validate(req.profile, req.plan)


@app.post("/plan/generate", response_model=Plan)
def generate_plan(req: PlanRequest) -> Plan:
    return app.state.planner.generate(req)


@app.get("/requirement-names")
def requirement_names(ids: list[str] = Query(default=[], max_length=200)) -> dict[str, str]:
    """The full names of these requirements, so the page can label its sources. Unknown IDs are left out."""
    known = {r.requirement_id: r.name for r in app.state.planner.requirements}
    return {i: known[i] for i in ids if i in known}


@app.get("/minors")
def list_minors() -> list[dict]:
    """Minors and certificates a student can plan alongside a major: [{"program": ..., "name": ...}]."""
    names = {e["programs"][0]: e["name"] for e in PROGRAMS.values()
             if e["programs"] and e["programs"][0].endswith("-minor")}
    return [{"program": p, "name": n} for p, n in sorted(names.items(), key=lambda x: x[1].lower())]


@app.get("/courses/{course_id}", response_model=Course)
def get_course(course_id: str) -> Course:
    course = app.state.planner.courses.get(course_id.upper())
    if course is None:
        raise HTTPException(status_code=404, detail="Course not found.")
    return course


# Serve the frontend at http://localhost:8000/. Mounted last so the API routes above win.
app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="frontend")
