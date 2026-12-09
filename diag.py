"""TerpAdvisr diagnostic. Read-only: changes nothing in the repo.

Run from the repo root, with the venv active:
    source .venv/bin/activate
    python diag.py

It checks each piece the chat depends on, one at a time, and prints the real error.
"""
import os
import sys
import traceback

sys.path.insert(0, os.getcwd())
from pod3_retrieval.config import load_env

load_env()


def check(name, fn):
    print(f"\n=== {name} ===")
    try:
        out = fn()
        print("OK", "" if out is None else f"-> {str(out)[:300]}")
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}")
        cause = e.__cause__
        if cause is not None:
            print(f"  caused by {type(cause).__name__}: {str(cause)[:500]}")
        traceback.print_exc(limit=3)


print("GEMINI_MODEL =", os.getenv("GEMINI_MODEL"))
print("LLM_API_KEY set:", bool(os.getenv("LLM_API_KEY")))
print("PINECONE_API_KEY set:", bool(os.getenv("PINECONE_API_KEY")))


def gemini():
    from pod3_retrieval.llm import GeminiClient
    return GeminiClient().generate("", "Reply with the single word: ok")


def pinecone():
    from pod3_retrieval.retrieval import create_index_connection, retrieve_courses
    hits = retrieve_courses(create_index_connection(), "what is CMSC216 about", min_score=None)
    return [h.fields.get("course_id", h.id) if hasattr(h, "fields") else h for h in hits[:3]]


def router():
    from pod3_retrieval.router import rewrite_and_route
    return rewrite_and_route("what is CMSC216 about?", [])


def full():
    from pod3_retrieval.advisor import PodThreeAdvisor
    a = PodThreeAdvisor.default()
    q = "what is CMSC216 about?"
    routed = a.router(q, [])
    print("  routes:", routed.get("routes"), "| fallback_reason:", routed.get("fallback_reason"))
    ev = a._fetch_all(list(routed.get("routes") or []), routed["rewritten_query"], None)
    print("  evidence fetched OK")
    from pod3_retrieval.answer import generate_answer
    return generate_answer(routed["rewritten_query"], ev, a.llm).text


check("1. Gemini (answer model)", gemini)
check("2. Pinecone search", pinecone)
check("3. Router", router)
check("4. Full question, step by step", full)
