"""Tests for the LLM client that need no network and no API key."""

import json

import pytest

from common import llm_client


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("LLM_PROVIDER", "GEMINI_MODEL", "BEDROCK_MODEL"):
        monkeypatch.delenv(name, raising=False)


# --- choosing the provider ---------------------------------------------------------------

def test_gemini_is_the_default():
    assert llm_client.current_provider() == "gemini"
    assert llm_client.current_model() == "gemini-2.5-flash"


def test_bedrock_with_its_own_model(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", " Bedrock ")
    monkeypatch.setenv("BEDROCK_MODEL", "us.anthropic.claude-haiku-4-5-20251001-v1:0")
    assert llm_client.current_provider() == "bedrock"
    assert llm_client.current_model() == "us.anthropic.claude-haiku-4-5-20251001-v1:0"


def test_unknown_provider_is_a_clear_error(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    with pytest.raises(ValueError, match="LLM_PROVIDER"):
        llm_client.current_provider()


def test_ask_llm_goes_to_the_chosen_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "bedrock")
    monkeypatch.setitem(llm_client.ASKERS, "bedrock", lambda system, user, want_json: '{"from": "bedrock"}')
    assert llm_client.ask_llm("sys", "user") == {"from": "bedrock"}


# --- reading JSON the model wrapped in extra text ------------------------------------------

@pytest.mark.parametrize("text", [
    '{"ok": true}',
    '```json\n{"ok": true}\n```',
    '```\n{"ok": true}\n```',
    'Here is the plan:\n{"ok": true}\nHope this helps!',
])
def test_json_is_found_inside_the_answer(text):
    assert llm_client.parse_json(text) == {"ok": True}


def test_no_json_at_all_still_raises():
    with pytest.raises(json.JSONDecodeError):
        llm_client.parse_json("Sorry, I cannot help with that.")


# --- retries --------------------------------------------------------------------------------

def test_busy_model_is_retried_then_succeeds(monkeypatch):
    monkeypatch.setattr(llm_client.time, "sleep", lambda seconds: None)  # don't really wait
    answers = iter([TimeoutError("busy"), TimeoutError("busy"), "done"])

    def call():
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert llm_client.with_retry(call, status_of=lambda error: 503) == "done"


def test_permanent_error_is_not_retried(monkeypatch):
    calls = []

    def call():
        calls.append(1)
        raise PermissionError("Operation not allowed")

    with pytest.raises(PermissionError):
        llm_client.with_retry(call, status_of=lambda error: 400)
    assert len(calls) == 1


def test_bedrock_throttling_counts_as_temporary():
    class FakeClientError(Exception):
        response = {"Error": {"Code": "ThrottlingException"}, "ResponseMetadata": {"HTTPStatusCode": 400}}
    assert llm_client.bedrock_status(FakeClientError()) == 429
