# Pod 3 – Evidence & Answer Generation

## Overview

This part of Pod 3 turns a routed question into a grounded, cited answer for the `/ask` endpoint. It fetches the facts each route needs, tags them for citation, builds the answer prompt, calls Gemini, and assembles the final `Answer`. It checks that every citation points to a real record, and it returns `insufficient_evidence` when the facts don't support an answer.

The query pipeline (normalization, rewriting, routing, and retrieval) hands this code an already-routed question. Prerequisite eligibility is never decided here. It is delegated to Pod 1's `PrereqEvaluator`.

## File Descriptions
| File | Purpose |
|---|---|
| `pod3_retrieval/evidence.py` | Builds `Evidence` for a route. `EvidenceBuilder` tags facts `S1`, `S2`, … and removes duplicates. Each `TaggedFact` carries a `verified` flag. `WarningNote` holds machine-readable warnings (e.g. `not_found`, `prereqs_unparsed`, stale data). `to_prompt_block()` renders the facts and warnings for the prompt. `citations_for(tags)` turns tags into `Citation` objects, dropping unknown tags and merging facts from the same record. |
| `pod3_retrieval/fetchers.py` | One fact fetcher per route. `fetch_lookup` does exact course and requirement lookups. `fetch_check` calls Pod 1's `PrereqEvaluator` and turns its blockers (including unmet `any_of` alternatives) into facts. `fetch_search` turns `Retriever.retrieve()` results into facts. Defines the `RecordStore` protocol the data layer must satisfy (`get_course`, `get_requirement`). |
| `pod3_retrieval/prompt.py` | Builds the grounded system and user prompts from `Evidence` and the cleaned question. The model may use only the provided facts and must cite every factual sentence with `[S#]` tags. It must never decide eligibility itself, and it replies with exactly `INSUFFICIENT_EVIDENCE` when the facts don't answer the question. Includes per-route notes in `ROUTE_NOTES`. |
| `pod3_retrieval/llm.py` | The `LLMClient` protocol plus `GeminiClient`, built on `google-genai`. It raises `LLMUnavailable` on rate limits, server errors and network failures so the endpoint can show "try again later". `LLMTruncated` (a subclass of `LLMUnavailable`) is raised when the model hits `max_output_tokens`, because cut-off text is never a valid answer. Other code depends only on the protocol, so the provider can be swapped without changes elsewhere. |
| `pod3_retrieval/answer.py` | Assembles the final `Answer`. It parses `[S#]` tags from the model output, keeps only citations that exist in the evidence, strips the tags from the text, and enforces the safeguards: no valid citations, an empty response, or the insufficient-evidence marker all produce `insufficient_evidence`. |
| `pod3_retrieval/tests/` | Unit tests for the evidence, fetcher, prompt, LLM client and assembly modules (`test_evidence.py`, `test_fetchers.py`, `test_prompt.py`, `test_llm.py`, `test_answer.py`). They use fake stores, a fake evaluator and a fake LLM, so they need no network access or API keys. `test_pod1_integration.py` is marked `integration`: it runs `fetch_check` against Pod 1's real `PrereqEvaluatorImpl` on the fixtures in `fixtures/`, but still needs no network access or API keys. |
| `pytest.ini` | Sets `pythonpath = .` so tests can import from the project root, and registers the `integration` marker. |
| `pod3_retrieval/requirements.txt` | Python dependencies for this part (`pytest`, `pydantic`, `google-genai`), unpinned. |

The other Pod 3 files (`models.py`, `ingest_courses.py`, `retrieval.py`, `streamlit_app_query_to_routing.py`) belong to the query pipeline and are described in `README(file info).md`.

## Setup
### 1. Create and activate a virtual environment
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 2. Install dependencies
```bash
pip install -r pod3_retrieval/requirements.txt
```
This installs `google-genai`, `pydantic` and `pytest`. The query pipeline (see `README(file info).md`) needs extra packages (`pinecone`, `python-dotenv`, `streamlit`); install those too if you run it.

### 3. Configure environment variables

The unit tests need no credentials. To call Gemini for real, add the following to the same `api.env` file the query pipeline uses (`pod3_retrieval/api.env`):
```env
LLM_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-2.5-flash
```

`GeminiClient` reads these from the process environment only. It does not load `api.env` itself, so export them into your shell before running anything:
```bash
export $(cat pod3_retrieval/api.env | xargs)
```

Both `GeminiClient` and the query pipeline read the key from `LLM_API_KEY`. `GEMINI_MODEL` is only an example: free-tier models change often, so check AI Studio for one that's currently free.

**Important:** Do not commit or push `api.env`. The `*.env` rule in `.gitignore` excludes it. Each developer should configure their own API credentials.

## Running the Files
Run commands from the project root directory.

### 1. Run the unit tests
```bash
pytest pod3_retrieval -q
```
No API key is needed. The unit tests fake all external dependencies.

### 2. Run only the Pod 1 integration test
```bash
pytest -m integration
```
This uses Pod 1's real evaluator and the fixtures in `fixtures/`. To run everything except it:
```bash
pytest pod3_retrieval -q -m "not integration"
```

## Notes
- Citations are always built by code from the source records, never by the LLM.
- `prereq_tree = None` on a course means its prerequisites haven't been parsed yet, not that it has none. The fetchers add a warning instead of stating either.
- Facts drawn from unparsed catalog text are marked unverified, and the model is told to suggest confirming them with an advisor.
- Off-topic questions are answered by the router and never reach this code.
- This currently uses a personal Gemini free-tier key. The LLM client will be merged with the query pipeline's client once the club's shared API key is available.
- Open questions for the project lead: `Course` has no `source_url` field, and "build my 4-year plan" requests need somewhere to be redirected.