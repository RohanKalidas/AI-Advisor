"""The one FastAPI app. Thin: validate the request, call the pod, return the contract's shape.

Run from the repo root:
    uvicorn app.main:app --reload --port 8000

ADVISOR_FAKE=1 serves canned answers (no API keys needed) so the frontend can be built and demoed
without the LLM or Pinecone. Never log request bodies: they contain audits and chat history.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from contract import Answer, AskRequest, Citation

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / "pod3_retrieval" / "api.env")   # LLM_API_KEY, PINECONE_API_KEY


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


@app.post("/ask", response_model=Answer)
def ask(req: AskRequest) -> Answer:
    return app.state.advisor.answer(req.question, req.profile, req.history)
