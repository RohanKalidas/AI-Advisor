# Pod 3 – Retrieval & Query Processing

## Overview

This folder contains the Pod 3 implementation for the UMD AI Advisor project. It handles course data validation, Pinecone vector database ingestion and retrieval, and user query normalization, rewriting, and routing.

## File Descriptions

| File | Purpose |
|---|---|
| `.gitignore` | Excludes virtual environments, Python cache files, and environment files containing API credentials from Git. |
| `pod1_data_graph/data/courses_*_parsed.json` | Pod 1's parsed course datasets (currently CMSC only), the source for ingestion into Pinecone. |
| `pod3_retrieval/config.py` | Shared settings: the `api.env` path, `load_env()`, and the Pinecone index name and namespace used by both ingestion and retrieval. |
| `pod3_retrieval/courses.py` | The one course loader: reads and validates every parsed course file, so Pinecone and course lookups see the same courses. |
| `pod3_retrieval/ingest_courses.py` | Loads course data through `courses.py`, generates the required metadata, and upserts course vectors into Pinecone. |
| `pod3_retrieval/retrieval.py` | Connects to Pinecone and retrieves relevant course records based on semantic similarity to a query. |
| `pod3_retrieval/router.py` | Query rewriting and routing: one Gemini call (through `llm.py`) returns a standalone query and one or two routes. |
| `pod3_retrieval/streamlit_app_query_to_routing.py` | Streamlit interface for testing normalization, rewriting, and routing. The logic lives in `router.py` and `ids.py`. |

See `README_DETAILED.md` for the full file reference.

## Setup

### 1. Create and activate a virtual environment

```bash
py -m venv .venv
```

For Git Bash on Windows:

```bash
source .venv/Scripts/activate
```

### 2. Install dependencies

```bash
pip install pinecone pydantic python-dotenv google-genai streamlit
```

### 3. Configure environment variables

Create a local file named `api.env` inside `pod3_retrieval/`.

Add the following:

```env
PINECONE_API_KEY=your_pinecone_api_key
LLM_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
```

Every module loads this file itself through `config.load_env()`, so there's no need to export the variables.

**Important:** Do not commit or push `api.env`. Each developer should configure their own API credentials.

## Running the Files

Run commands from the project root directory.

### 1. Ingest course data into Pinecone

```bash
py -m pod3_retrieval.ingest_courses
```

This reads every `pod1_data_graph/data/courses_*_parsed.json`, validates the records, and uploads them to the Pinecone index.

- Index: `umd-courses` (set in `config.py`)
- Namespace: `courses` (set in `config.py`)
- Embedding model: `llama-text-embed-v2`

Run ingestion when the source data or ingestion logic changes, or when the index needs to be populated.

### 2. Run the retrieval module

```bash
py -u -m pod3_retrieval.retrieval
```

This runs the retrieval module and its available execution/test logic.

### 3. Run the query-processing Streamlit application

```bash
py -m streamlit run pod3_retrieval/streamlit_app_query_to_routing.py
```

This launches the Streamlit interface for experimenting with query normalization, rewriting, and routing.

## Notes

- The current course dataset committed here contains CMSC courses.
- Pinecone ingestion and retrieval require valid Pinecone credentials.
- Gemini-powered query processing requires a valid Gemini API key.
- The Streamlit application currently serves as the development interface for the query-processing pipeline.