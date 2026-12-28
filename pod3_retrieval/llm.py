"""
LLM client for answer generation - currently using Gemini 3.1 Flash Lite,
so this is the central point of change once the enterprise API swap is ready.
"""

from __future__ import annotations
import os
from typing import Optional, Protocol
import httpx
from google import genai
from google.genai import errors, types
import time

from pod3_retrieval.config import load_env

load_env()   # the GEMINI_* settings below are read at import time

DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")   # fallback set, GEMINI_MODEL in .env
DEFAULT_TIMEOUT_MS = int(os.getenv("GEMINI_TIMEOUT_MS", "20000"))   # 20 seconds given
RETRYABLE = {429, 500, 503}
MAX_ATTEMPTS = int(os.getenv("GEMINI_MAX_ATTEMPTS", "2"))


class LLMUnavailable(Exception):
    """The model couldn't be reached right now (rate limit, outage, network).
    The /ask endpoint may turn this into a "try again later" response,
    NOT into `insufficient_evidence`, since the data may be fine and its an issue on the LLM side.
    """

def thinking_config_for(model: str) -> Optional[types.ThinkingConfig]:
    """Smallest thinking allowance the model accepts, so thinking tokens can't starve the answer
    (they count against max_output_tokens). Unknown models get no override."""
    name = model.removeprefix("models/")
    if name.startswith("gemini-2.5-pro"):
        return types.ThinkingConfig(thinking_budget=128)    # can't be disabled; 128 is the minimum
    if name.startswith("gemini-2.5"):
        return types.ThinkingConfig(thinking_budget=0)      # flash / flash-lite can turn it off
    if name.startswith("gemini-3"):
        return types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)  # 3.x uses levels, not budgets
    return None


class LLMTruncated(LLMUnavailable):
    """The model hit max_output_tokens, so the text is cut off or empty. Never a valid answer."""

# This is to be used during testing to avoid making real LLM calls 
# Acts as a type hinted interface, implemented below for Gemini API
class LLMClient(Protocol):
    def generate(self, system: str, prompt: str) -> str: ...


class GeminiClient:
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        *,
        temperature: float = 0.2,
        max_output_tokens: int = 2048,   # Looser than 2000 to prevent answers from cutting off mid-sentence
        timeout_ms: int = DEFAULT_TIMEOUT_MS,
        response_mime_type: Optional[str] = None,   # e.g. "application/json" for the router
    ):
        key = api_key if api_key is not None else os.getenv("LLM_API_KEY")
        if not key:
            raise RuntimeError("LLM_API_KEY is not set (put it in .env and export it).")
        self.model = model or os.getenv("GEMINI_MODEL", DEFAULT_MODEL)
        self._client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=timeout_ms))
        self._config = dict(
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            thinking_config=thinking_config_for(self.model),
        )
        if response_mime_type:
            self._config["response_mime_type"] = response_mime_type


    def generate(self, system: str, prompt: str) -> str:
        """Returns the model's text, or "" if it returned nothing (e.g. blocked).
        Raises LLMTruncated (an LLMUnavailable) if generation stopped at MAX_TOKENS.
        Raises LLMUnavailable on rate limits (429, no auto-retry), server errors (5xx) and
        network failures. Other 4xx errors (bad key, bad request) are bugs,
        so they propagate unchanged.
        """
        for attempt in range(MAX_ATTEMPTS):
            try:
                resp = self._client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    # An empty system prompt (the router puts everything in `prompt`) is sent as none.
                    config=types.GenerateContentConfig(system_instruction=system or None, **self._config),
                )
            except errors.ClientError as e:
                if e.code in RETRYABLE and attempt < MAX_ATTEMPTS - 1:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                if e.code == 429:
                    raise LLMUnavailable("Rate limit reached; try again shortly.") from e
                raise
            except errors.ServerError as e:
                if e.code in RETRYABLE and attempt < MAX_ATTEMPTS - 1:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise LLMUnavailable("The model service is having problems; try again later.") from e
            except httpx.TransportError as e:
                if attempt < MAX_ATTEMPTS - 1:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise LLMUnavailable("Couldn't reach the model service; try again later.") from e

            break 

        if resp.candidates and str(resp.candidates[0].finish_reason).endswith("MAX_TOKENS"):
            raise LLMTruncated("The answer was cut off at the token limit; try again.")
        return resp.text or ""