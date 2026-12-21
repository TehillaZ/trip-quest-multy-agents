"""The single place that talks to an LLM. Every agent calls ask_llm() and never knows which provider is behind it.

Pick the provider in .env:
    LLM_PROVIDER=gemini    (default)  needs GEMINI_API_KEY, optional GEMINI_MODEL
    LLM_PROVIDER=bedrock              uses AWS_BEARER_TOKEN_BEDROCK if set, otherwise your AWS profile
                                      (e.g. `aws login`); optional BEDROCK_MODEL, BEDROCK_REGION
Each provider's library is imported only when that provider is used.
"""

import json
import logging
import os
import re
import time

from dotenv import load_dotenv

load_dotenv()


class Provider:
    GEMINI = "gemini"
    BEDROCK = "bedrock"


DEFAULT_PROVIDER = Provider.GEMINI
DEFAULT_MODELS = {Provider.GEMINI: "gemini-2.5-flash", Provider.BEDROCK: "us.anthropic.claude-sonnet-4-6"}
MODEL_ENV_VARS = {Provider.GEMINI: "GEMINI_MODEL", Provider.BEDROCK: "BEDROCK_MODEL"}
DEFAULT_BEDROCK_REGION = "us-east-1"
DEFAULT_TEMPERATURE = 0.2  # low = more consistent answers between runs
MAX_OUTPUT_TOKENS = 8192
MAX_ATTEMPTS = 4
RETRY_BASE_SECONDS = 5
RETRYABLE_STATUS_CODES = {429, 500, 503}  # rate limit / server busy

logger = logging.getLogger(__name__)
LIBRARY_LOGGERS = ("httpx", "google_genai", "google_genai.models")
_clients = {}


# --- which provider and model ---------------------------------------------------------

def current_provider() -> str:
    provider = os.getenv("LLM_PROVIDER", DEFAULT_PROVIDER).strip().lower()
    if provider not in DEFAULT_MODELS:
        raise ValueError(f"LLM_PROVIDER must be one of {sorted(DEFAULT_MODELS)}, got '{provider}'")
    return provider


def current_model() -> str:
    provider = current_provider()
    return os.getenv(MODEL_ENV_VARS[provider], DEFAULT_MODELS[provider])


# --- retries (shared) -------------------------------------------------------------------

def with_retry(call, status_of):
    """Run call(); on a temporary error (busy / rate limit) wait 5, 10, 20 s and try again."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return call()
        except Exception as error:
            status = status_of(error)
            if status not in RETRYABLE_STATUS_CODES or attempt == MAX_ATTEMPTS:
                logger.exception("LLM call failed (%s, attempt %d)", current_model(), attempt)
                raise
            wait = RETRY_BASE_SECONDS * 2 ** (attempt - 1)
            logger.warning("Model busy (%s). Retrying in %ds...", status, wait)
            time.sleep(wait)


# --- Gemini -------------------------------------------------------------------------------

def gemini_client():
    if Provider.GEMINI not in _clients:
        from google import genai
        if not os.getenv("GEMINI_API_KEY"):
            raise RuntimeError("GEMINI_API_KEY is missing. Put it in your .env file.")
        _clients[Provider.GEMINI] = genai.Client()  # picks up GEMINI_API_KEY automatically
        for noisy in LIBRARY_LOGGERS:  # one line per HTTP call drowns the agents' own log
            logging.getLogger(noisy).setLevel(logging.WARNING)
    return _clients[Provider.GEMINI]


def ask_gemini(system_prompt: str, user_prompt: str, want_json: bool) -> str:
    from google.genai import errors, types
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        temperature=DEFAULT_TEMPERATURE,
        response_mime_type="application/json" if want_json else "text/plain",
    )
    response = with_retry(
        lambda: gemini_client().models.generate_content(model=current_model(), contents=user_prompt, config=config),
        lambda e: e.code if isinstance(e, errors.APIError) else None,
    )
    return response.text or ""


# --- Amazon Bedrock -------------------------------------------------------------------------

BEDROCK_ERROR_STATUS = {
    "ThrottlingException": 429, "TooManyRequestsException": 429,
    "ServiceUnavailableException": 503, "InternalServerException": 500,
}


def bedrock_client():
    """With AWS_BEARER_TOKEN_BEDROCK boto3 uses the API key; without it, your AWS profile."""
    if Provider.BEDROCK not in _clients:
        import boto3
        _clients[Provider.BEDROCK] = boto3.client(
            "bedrock-runtime", region_name=os.getenv("BEDROCK_REGION", DEFAULT_BEDROCK_REGION))
    return _clients[Provider.BEDROCK]


def bedrock_status(error) -> int | None:
    response = getattr(error, "response", None) or {}
    code = response.get("Error", {}).get("Code")
    return BEDROCK_ERROR_STATUS.get(code) or response.get("ResponseMetadata", {}).get("HTTPStatusCode")


def ask_bedrock(system_prompt: str, user_prompt: str, want_json: bool) -> str:
    if want_json:  # Bedrock has no JSON-only switch: ask for it in the prompt
        system_prompt += "\n\nAnswer with one JSON object only, no text before or after it."
    response = with_retry(
        lambda: bedrock_client().converse(
            modelId=current_model(),
            system=[{"text": system_prompt}],
            messages=[{"role": "user", "content": [{"text": user_prompt}]}],
            inferenceConfig={"temperature": DEFAULT_TEMPERATURE, "maxTokens": MAX_OUTPUT_TOKENS},
        ),
        bedrock_status,
    )
    blocks = response.get("output", {}).get("message", {}).get("content", [])
    return "".join(block.get("text", "") for block in blocks)


# --- the one function every agent uses -------------------------------------------------------

ASKERS = {Provider.GEMINI: ask_gemini, Provider.BEDROCK: ask_bedrock}
CODE_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


def parse_json(text: str) -> dict:
    """Models sometimes wrap JSON in ```json fences or add a sentence around it. Find the object."""
    text = text.strip()
    fenced = CODE_FENCE.match(text)
    if fenced:
        text = fenced.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise
        return json.loads(text[start:end + 1])


def ask_llm(system_prompt: str, user_prompt: str, want_json: bool = True):
    """Send one request to the configured model.
    want_json=True returns a Python dict; want_json=False returns plain text."""
    text = ASKERS[current_provider()](system_prompt, user_prompt, want_json)
    if not want_json:
        return text
    try:
        return parse_json(text)
    except json.JSONDecodeError:
        logger.error("Model did not return valid JSON. First 300 chars: %s", text[:300])
        raise


if __name__ == "__main__":
    # Quick check: python -m common.llm_client
    print(current_provider(), current_model())
    print(ask_llm("You answer in JSON.", 'Return {"city": <the capital of Greece>, "ok": true}'))
