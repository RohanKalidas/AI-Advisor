# Pod 3: Detailed Documentation

Setup, file reference and run instructions for Pod 3. For the pod brief (goals and done criteria), see `README.md`.

## How a question flows

`PodThreeAdvisor` in `advisor.py` runs every question through one pipeline:

```
question
  -> normalize_course_ids          (ids.py: "cmsc 351" -> "CMSC351")
  -> rewrite_and_route             (router.py: one Gemini call -> standalone query + 1-2 routes)
  -> extract_ids                   (ids.py: course IDs + requirement IDs that exist in Pod 2 data)
  -> one fetcher per route         (fetchers.py; facts from two routes are merged)
       lookup    -> fetch_lookup   exact course / requirement records
       check     -> fetch_check    Pod 1's PrereqEvaluator decides eligibility
       search    -> fetch_search   Pinecone semantic search (retrieval.py)
       off_topic -> fixed reply, no answer LLM call
  -> Evidence                      (evidence.py: tagged facts S1, S2, ...)
  -> prompt + Gemini               (prompt.py, llm.py)
  -> generate_answer               (answer.py: validated citations, or insufficient_evidence)
  -> Answer
```

Every dependency is injected, so tests pass fakes. `PodThreeAdvisor.default()` wires up the real ones: Pod 1 courses and evaluator, Pod 2 requirements, Pinecone and Gemini.

## Files

### Pipeline

| File | Purpose |
|---|---|
| `advisor.py` | `PodThreeAdvisor`, the `contract.Advisor` implementation. Runs the pipeline above. `default()` checks that `LLM_API_KEY` and `PINECONE_API_KEY` are set and fails at startup if not. An LLM outage becomes a "try again later" answer with status `insufficient_evidence`, never an exception. |
| `ids.py` | Pulls course IDs (`CMSC`, `MATH`, `STAT`) out of a question with `COURSE_ID_PATTERN`, and requirement IDs through a phrase mapping built from Pod 2's requirement names plus hand-written aliases. It can only return IDs that exist in Pod 2's data, never invented ones. |
| `router.py` | One Gemini call rewrites the question into a standalone retrieval query and returns one or two routes from `lookup`, `check`, `search` and `off_topic` (e.g. `["check", "search"]` for "can I take X, and what else is good?"). `off_topic` is dropped when an academic route is also present. Calls the model through `llm.GeminiClient` in JSON mode, so it shares the answer client's retry and timeout handling; any failure falls back to `["off_topic"]` with a `fallback_reason`. Has no UI dependencies, so the backend and the Streamlit tester share it. |
| `courses.py` | `load_catalog_courses()`, the one course loader. Reads every `pod1_data_graph/data/courses_*_parsed.json`, validates against `contract.Course`, skips invalid or nameless records with a warning, and deduplicates by `course_id`. `store.py`, `PodThreeAdvisor.default()` and `ingest_courses.py` all use it, so Pinecone, lookups and eligibility checks see the same courses. |
| `store.py` | `CatalogStore`, the real `RecordStore`. Courses come from Pod 1's `InMemoryCourseGraph`, loaded by `courses.load_catalog_courses()`. Pod 2 has no store class yet, so requirements are loaded from `pod2_requirements/data/*.json` into a plain dict. Swap in Pod 2's `RequirementStore` once it exists. |
| `retrieval.py` | `PineconeRetriever`, the `contract.Retriever` implementation. Connects to Pinecone and returns courses by semantic similarity (top 5, similarity threshold 0.25). |
| `fetchers.py` | One fact fetcher per route. `fetch_lookup` does exact course and requirement lookups. `fetch_check` calls Pod 1's `PrereqEvaluator` and turns its blockers (including unmet `any_of` alternatives) into facts. `fetch_search` turns `Retriever.retrieve()` results into facts. Defines the `RecordStore` protocol (`get_course`, `get_requirement`). |
| `evidence.py` | `EvidenceBuilder` tags facts `S1`, `S2`, … and removes duplicates. Each `TaggedFact` carries a `verified` flag. `WarningNote` holds machine-readable warnings (e.g. `not_found`, `prereqs_unparsed`, stale data). `to_prompt_block()` renders facts and warnings for the prompt. `citations_for(tags)` turns tags into `Citation` objects, dropping unknown tags and merging facts from the same record. |
| `prompt.py` | Builds the grounded system and user prompts. The model may use only the provided facts, must cite every factual sentence with `[S#]` tags, must never decide eligibility itself, and replies with exactly `INSUFFICIENT_EVIDENCE` when the facts don't answer the question. Per-route notes live in `ROUTE_NOTES`. |
| `llm.py` | The `LLMClient` protocol (`generate(system, prompt)`) plus `GeminiClient` (`google-genai`), used by both the router and answer generation. An empty `system` sends no system instruction; `response_mime_type="application/json"` turns on JSON mode (the router uses both). Retries once on 429/5xx/network errors, then raises `LLMUnavailable` on rate limits, server errors and network failures. `LLMTruncated` (a subclass) is raised when the model hits `max_output_tokens`, because cut-off text is never a valid answer. Other code depends only on the protocol, so the provider can be swapped. |
| `answer.py` | Assembles the final `Answer`. Parses `[S#]` tags from the model output, keeps only citations that exist in the evidence, strips the tags from the text, and enforces the safeguards: no valid citations, an empty response or the insufficient-evidence marker all produce `insufficient_evidence`. |
| `config.py` | Shared settings: `ENV_PATH` (`pod3_retrieval/api.env`), `load_env()`, and the Pinecone `INDEX_NAME` (`umd-courses`) and `NAMESPACE` (`courses`). Ingestion and retrieval both import the Pinecone constants from here, so they can't drift apart; change them here only. |

### Data ingestion

| File | Purpose |
|---|---|
| `ingest_courses.py` | Loads every `pod1_data_graph/data/courses_*_parsed.json` through `courses.load_catalog_courses()`, builds metadata and upserts course vectors into the Pinecone index and namespace from `config.py`. |

### Tools and UIs

| File | Purpose |
|---|---|
| `streamlit_whole_pipeline.py` | Streamlit chat UI for the full end-to-end advisor (`PodThreeAdvisor.default()`). |
| `streamlit_app_query_to_routing.py` | Streamlit tester for normalization, rewriting and routing only. UI only; the logic is in `router.py` and `ids.py`. |
| `tests/retrieval_threshold_eval.py` | Interactive script for tuning the Pinecone similarity threshold (not a pytest test). Mode 1 writes candidates to `pod3_retrieval/retrieval_baseline.csv` for hand-labelling (yes/no/uncertain); mode 2 computes precision and recall per threshold. |
| `requirements.txt` | Python dependencies (`pytest`, `pydantic`, `google-genai`, `streamlit`), unpinned. |
| `../pytest.ini` | Sets `pythonpath = .` so tests can import from the project root, and registers the `integration` marker. |

### Tests (`tests/`)

Unit tests for every module: `test_advisor.py`, `test_advisor_error_handling.py`, `test_ids.py`, `test_router.py`, `test_multi_router.py`, `test_store.py`, `test_retrieval.py`, `test_ingest_courses.py`, `test_fetchers.py`, `test_evidence.py`, `test_prompt.py`, `test_llm.py` and `test_answer.py`. They use fake stores, a fake evaluator and a fake LLM (any object with `generate(system, prompt)`, including for the router), so they need no network access or API keys.

`test_pod1_integration.py` is marked `integration`. It runs `fetch_check` against Pod 1's real `PrereqEvaluatorImpl` on the fixtures in `fixtures/`, and still needs no network access or API keys.

Live checks that call Gemini and/or Pinecone are named so pytest doesn't collect them; run them directly when changing the router or the answer prompt: `router_live_expensivecheck.py`, `multirouter_live_expensivetests.py`, `routertargetedofftopictests.py` and `abstention_live_expensivetests.py`. Example: `python3 -m pod3_retrieval.tests.abstention_live_expensivetests`.

## Setup

### 1. Create and activate a virtual environment

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Windows (Git Bash):

```bash
py -m venv .venv
source .venv/Scripts/activate
```

### 2. Install dependencies

```bash
pip install -r pod3_retrieval/requirements.txt
pip install pinecone python-dotenv
```

`pinecone` and `python-dotenv` are needed for ingestion, retrieval, routing and the Streamlit apps. They are not in `requirements.txt` yet.

### 3. Configure environment variables

Create `pod3_retrieval/api.env`:

```env
PINECONE_API_KEY=your_pinecone_api_key
LLM_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
```

- Every module reads the Gemini key from `LLM_API_KEY`. `GEMINI_API_KEY` is not used anywhere.
- When the main model is overloaded, rate limited or timing out, one call goes to `GEMINI_BACKUP_MODEL` (default `gemini-3.6-flash`; set it to nothing to turn this off).
- One `GEMINI_MODEL` value drives both the router and the answer client. Both fall back to `gemini-3.5-flash-lite` if it is unset. Free-tier models change often, so check AI Studio for one that's currently free.
- Optional tuning for `GeminiClient` (applies to the router too): `GEMINI_TIMEOUT_MS` (default `20000`) and `GEMINI_MAX_ATTEMPTS` (default `2`).
- You never need to load `api.env` yourself. `config.load_env()` loads it, and `llm.py`, `router.py`, `retrieval.py`, `ingest_courses.py`, `app/main.py`, the Streamlit app and the live test scripts all call it on import. Variables already exported in your shell take precedence over the file. New scripts should call `pod3_retrieval.config.load_env()` instead of `load_dotenv` with their own path.

**Important:** Do not commit or push `api.env`. The `*.env` rule in `.gitignore` excludes it. Each developer should configure their own API credentials.

## Running

Run every command from the project root. On Windows, use `py` in place of `python3`.

### Unit tests

```bash
pytest pod3_retrieval -q                        # everything
pytest pod3_retrieval -q -m "not integration"   # skip the Pod 1 integration test
pytest -m integration                           # only the Pod 1 integration test
```

No API keys are needed.

### Ingest course data into Pinecone

```bash
python3 -m pod3_retrieval.ingest_courses
```

- Source: every `pod1_data_graph/data/courses_*_parsed.json` (currently CMSC only)
- Index: `umd-courses` (`config.INDEX_NAME`)
- Namespace: `courses` (`config.NAMESPACE`)
- Embedding model: `llama-text-embed-v2`

Re-run it when the source data or ingestion logic changes, or when the index needs to be populated.

### Try retrieval on its own

```bash
python3 -u -m pod3_retrieval.retrieval
```

### Tune the similarity threshold

```bash
python3 -u -m pod3_retrieval.tests.retrieval_threshold_eval
```

### Streamlit apps

```bash
python3 -m streamlit run pod3_retrieval/streamlit_whole_pipeline.py            # full advisor
python3 -m streamlit run pod3_retrieval/streamlit_app_query_to_routing.py      # routing only
```

## Design rules

- Citations are always built by code from the source records, never by the LLM.
- Prerequisite eligibility is never decided in Pod 3. It is delegated to Pod 1's `PrereqEvaluator`.
- `prereq_tree = None` on a course means its prerequisites haven't been parsed yet, not that it has none. The fetchers add a warning instead of stating either.
- Facts drawn from unparsed catalog text are marked unverified, and the model is told to suggest confirming them with an advisor.
- Off-topic questions are answered with a fixed reply and never reach the answer LLM.
- Requirement IDs come from a deterministic matcher over Pod 2's data, not from the LLM, so they can't be invented.

## Notes and open questions

- The committed course dataset covers CMSC courses only.
- This currently uses personal Gemini free-tier keys. The router and answer generation already share `GeminiClient`, so moving to the club's shared key (or another provider) only means changing `llm.py`.
- Open questions for the project lead: `Course` has no `source_url` field, and "build my 4-year plan" requests need somewhere to be redirected.
