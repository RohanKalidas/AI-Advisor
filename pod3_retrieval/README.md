# Pod 3: Retrieval and RAG

**You build:** `Retriever` and `Advisor` (see `contract.py`), served at `POST /ask`.

**Requests are stateless.** Each one carries the question, the student's profile (if any) and up to 10 earlier
messages in `history`. Don't keep your own memory. Durable goals (`target_graduation_term`, `interests`) live in the profile, not in chat. Longer histories are rejected by the contract; the frontend
trims. Your answers come back inside later histories, so keep them well under 4000 characters.

**Tasks:** decide whether a question is a lookup, an eligibility check, or a search; look up exact courses and
rules from the graph, or search by meaning; give the LLM only the retrieved facts; build every `Citation`
from a retrieved record (never from LLM text); return `insufficient_evidence` when nothing supports an answer.
For eligibility questions, call Pod 1's `PrereqEvaluator`. Never recreate its rules.

**Start from:** the fixtures. You need an LLM API key; use a free tier or a small local model until the budget is set.

**Done when:** every `answered` response validates (it needs a citation), and a weekly set of 20 real
questions beats plain ChatGPT on accuracy.
