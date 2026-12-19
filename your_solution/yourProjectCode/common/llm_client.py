"""The single place that talks to the LLM (Gemini). Every agent calls ask_llm()."""

import json
import logging
import os
import time

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

load_dotenv()  # reads GEMINI_API_KEY and GEMINI_MODEL from .env

DEFAULT_MODEL = "gemini-2.5-flash"
DEFAULT_TEMPERATURE = 0.2  # low = more consistent answers between runs
MAX_ATTEMPTS = 4
RETRY_BASE_SECONDS = 5
RETRYABLE_STATUS_CODES = {429, 500, 503}  # rate limit / server busy

logger = logging.getLogger(__name__)
_client = None


def get_client() -> genai.Client:
    """Create the Gemini client once and reuse it."""
    global _client
    if _client is None:
        if not os.getenv("GEMINI_API_KEY"):
            raise RuntimeError("GEMINI_API_KEY is missing. Put it in your .env file.")
        _client = genai.Client()  # picks up GEMINI_API_KEY automatically
    return _client


def call_with_retry(model: str, user_prompt: str, config):
    """Call Gemini; on a temporary error (busy / rate limit) wait and try again."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return get_client().models.generate_content(
                model=model, contents=user_prompt, config=config
            )
        except errors.APIError as e:
            is_temporary = e.code in RETRYABLE_STATUS_CODES
            if not is_temporary or attempt == MAX_ATTEMPTS:
                logger.exception("LLM call failed (model=%s, attempt %d)", model, attempt)
                raise
            wait = RETRY_BASE_SECONDS * 2 ** (attempt - 1)  # 5, 10, 20...
            logger.warning("Model busy (%s). Retrying in %ds...", e.code, wait)
            time.sleep(wait)


def ask_llm(system_prompt: str, user_prompt: str, want_json: bool = True):
    """Send one request to the model.

    want_json=True asks Gemini to answer with JSON only, and returns a Python dict.
    want_json=False returns plain text.
    """
    model = os.getenv("GEMINI_MODEL", DEFAULT_MODEL)
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        temperature=DEFAULT_TEMPERATURE,
        response_mime_type="application/json" if want_json else "text/plain",
    )
    response = call_with_retry(model, user_prompt, config)

    text = response.text or ""
    if not want_json:
        return text
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        logger.error("Model did not return valid JSON. First 300 chars: %s", text[:300])
        raise


if __name__ == "__main__":
    # Quick check: python -m common.llm_client
    answer = ask_llm(
        "You answer in JSON.",
        'Return {"city": <the capital of Greece>, "ok": true}',
    )
    print(answer)


