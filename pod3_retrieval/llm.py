"""
LLM client for answer generation - currently using Gemini 3.1 Flash Lite,
so this is the central point of change once the enterprise API swap is ready.
"""

from __future__ import annotations
import logging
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
# Used for one call when the main model is overloaded, rate limited or timing out. Set GEMINI_BACKUP_MODEL= (empty) for none.
DEFAULT_BACKUP = "gemini-3.6-flash"
RETRYABLE = {429, 500, 503}
MAX_ATTEMPTS = int(os.getenv("GEMINI_MAX_ATTEMPTS", "2"))

logger = logging.getLogger(__name__)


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
        backup_model: Optional[str] = None,         # None reads GEMINI_BACKUP_MODEL; "" turns it off
    ):
        key = api_key if api_key is not None else os.getenv("LLM_API_KEY")
        if not key:
            raise RuntimeError("LLM_API_KEY is not set (put it in .env and export it).")
        self.model = model or os.getenv("GEMINI_MODEL", DEFAULT_MODEL)
        backup = os.getenv("GEMINI_BACKUP_MODEL", DEFAULT_BACKUP) if backup_model is None else backup_model
        self.backup_model = backup.strip() if backup.strip() != self.model else ""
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
        On rate limits (429), server errors (5xx) and network failures it retries, then tries the
        backup model once, then raises LLMUnavailable. Other 4xx errors (bad key, bad request) from
        the main model are bugs, so they propagate unchanged.
        """
        try:
            resp = self._call(self.model, system, prompt, MAX_ATTEMPTS)
        except LLMUnavailable as busy:
            if not self.backup_model:
                raise
            logger.warning("%s: %s Using %s for this one.", self.model, busy, self.backup_model)
            try:
                resp = self._call(self.backup_model, system, prompt, 1)
            except (LLMUnavailable, errors.APIError) as e:    # a retired backup model must not hide the real problem
                logger.warning("The backup model %s didn't work either: %s", self.backup_model, e)
                raise busy

        if resp.candidates and str(resp.candidates[0].finish_reason).endswith("MAX_TOKENS"):
            raise LLMTruncated("The answer was cut off at the token limit; try again.")
        return resp.text or ""

    def _call(self, model: str, system: str, prompt: str, attempts: int):
        """One model's raw response, retrying the failures that tend to pass."""
        # An empty system prompt (the router puts everything in `prompt`) is sent as none.
        config = types.GenerateContentConfig(system_instruction=system or None,
                                             **{**self._config, "thinking_config": thinking_config_for(model)})
        for attempt in range(attempts):
            last = attempt == attempts - 1
            try:
                return self._client.models.generate_content(model=model, contents=prompt, config=config)
            except errors.APIError as e:
                if e.code not in RETRYABLE and not isinstance(e, errors.ServerError):
                    raise
                if last or e.code not in RETRYABLE:
                    raise LLMUnavailable("Rate limit reached; try again shortly." if e.code == 429 else
                                         "The model service is having problems; try again later.") from e
            except httpx.TransportError as e:
                # A timeout already cost the student 20 seconds, so go to the backup rather than wait through another.
                if last or (self.backup_model and isinstance(e, httpx.TimeoutException)):
                    raise LLMUnavailable("Couldn't reach the model service; try again later.") from e
            time.sleep(1.5 * (attempt + 1))
        raise LLMUnavailable("GEMINI_MAX_ATTEMPTS must be at least 1.")
