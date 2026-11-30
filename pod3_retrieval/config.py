"""
Shared Pod 3 configuration: where api.env lives, and which Pinecone index/namespace
ingest_courses.py writes to and retrieval.py reads from. Change them here only, so
ingestion and retrieval can never point at different indexes.
"""

from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

POD3_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = POD3_DIR.parent
ENV_PATH = POD3_DIR / "api.env"   # LLM_API_KEY, PINECONE_API_KEY, optional GEMINI_* settings

INDEX_NAME = "umd-courses"
NAMESPACE = "courses"


def load_env() -> None:
    """Load pod3_retrieval/api.env into os.environ. Variables already set in the
    environment win, and a missing file is fine (e.g. keys exported in the shell)."""
    load_dotenv(ENV_PATH)
