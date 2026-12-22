"""Request and response shapes of each provider, with the network mocked."""

from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import pytest
import respx

from ml.llm.client import Citation, LLMClient, LLMError, cost_of, current_model

_OPENAI = "https://api.openai.com/v1/responses"
_GEMINI = "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent"


@pytest.fixture()
def client() -> LLMClient:
    return LLMClient(openai_api_key="o", gemini_api_key="g", anthropic_api_key="a")


def _openai_body(**extra: Any) -> dict[str, Any]:
    return {
        "status": "completed",
        "model": "gpt-6-luna-x",
        "output": [
            {"type": "web_search_call"},
            {
                "type": "message",
                "content": [
                    {
                        "type": "output_text",
                        "text": "Acme is fine.",
                        "annotations": [
                            {"type": "url_citation", "url": "https://a.example", "title": "A"},
                            {"type": "url_citation", "url": "https://a.example", "title": "A"},
                        ],
                    }
                ],
            },
        ],
        "usage": {"input_tokens": 1000, "output_tokens": 2000},
        **extra,
    }


@respx.mock
def test_openai(client: LLMClient) -> None:
    route = respx.post(_OPENAI).respond(json=_openai_body())
    result = client.complete("gpt-6-luna", "Hi", system="S", search=True, schema={"type": "object"})
    sent = json.loads(route.calls[0].request.content)
    assert sent["instructions"] == "S"
    assert sent["tools"] == [{"type": "web_search"}]
    assert sent["text"]["format"]["strict"] is True
    assert sent["store"] is False
    assert "temperature" not in sent
    assert result.text == "Acme is fine."
    assert result.model_reported == "gpt-6-luna-x"
    assert result.citations == [Citation("https://a.example", "A")]
    assert result.cost_usd == Decimal("0.0001") + Decimal("0.001") + Decimal("0.014")


@respx.mock
def test_openai_incomplete_and_refusal(client: LLMClient) -> None:
    respx.post(_OPENAI).respond(json=_openai_body(status="incomplete"))
    with pytest.raises(LLMError, match="incomplete"):
        client.complete("gpt-6-luna", "Hi")
    respx.post(_OPENAI).respond(
        json=_openai_body(output=[{"type": "message", "content": [{"type": "refusal"}]}])
    )
    with pytest.raises(LLMError, match="refused"):
        client.complete("gpt-6-luna", "Hi")


@respx.mock
def test_retries_transient_errors_only(client: LLMClient) -> None:
    route = respx.post(_OPENAI)
    route.side_effect = [httpx.Response(503), httpx.Response(200, json=_openai_body())]
    with patch("time.sleep"):
        assert client.complete("gpt-6-luna", "Hi").text
    assert route.call_count == 2

    route.side_effect = [httpx.Response(401)]
    with pytest.raises(httpx.HTTPStatusError):
        client.complete("gpt-6-luna", "Hi")
    assert route.call_count == 3


@respx.mock
def test_gemini(client: LLMClient) -> None:
    route = respx.post(_GEMINI).respond(
        json={
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {
                        "parts": [{"text": "thinking", "thought": True}, {"text": "Answer"}]
                    },
                    "groundingMetadata": {
                        "webSearchQueries": ["q1", "q2"],
                        "groundingChunks": [{"web": {"uri": "https://b.example", "title": "B"}}],
                    },
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 10,
                "candidatesTokenCount": 20,
                "thoughtsTokenCount": 5,
            },
            "modelVersion": "gemini-3.8-flash-001",
        }
    )
    result = client.complete("gemini-3.8-flash", "Hi", search=True)
    assert route.calls[0].request.headers["x-goog-api-key"] == "g"
    assert "key=" not in str(route.calls[0].request.url)
    assert result.text == "Answer"
    assert result.tokens_output == 25
    assert result.citations == [Citation("https://b.example", "B")]


@respx.mock
def test_gemini_blocked(client: LLMClient) -> None:
    respx.post(_GEMINI).respond(json={"candidates": [{"finishReason": "SAFETY"}]})
    with pytest.raises(LLMError, match="SAFETY"):
        client.complete("gemini-3.8-flash", "Hi")


def _claude_reply(stop: str, text: str) -> NS:
    citation = NS(url="https://c.example", title=None)
    return NS(
        stop_reason=stop,
        model="claude-haiku-5-5",
        content=[NS(type="thinking"), NS(type="text", text=text, citations=[citation])],
        usage=NS(input_tokens=10, output_tokens=5, server_tool_use=NS(web_search_requests=1)),
    )


def test_claude_continues_paused_turns(client: LLMClient) -> None:
    sdk = MagicMock()
    sdk.messages.create.side_effect = [
        _claude_reply("pause_turn", "One. "),
        _claude_reply("end_turn", "Two."),
    ]
    with patch("anthropic.Anthropic", return_value=sdk):
        result = client.complete("claude-haiku-5-5", "Hi", search=True)
    assert result.text == "One. Two."
    assert result.tokens_input == 20
    assert result.citations == [Citation("https://c.example", "")]
    sent = sdk.messages.create.call_args.kwargs
    assert "temperature" not in sent and "thinking" not in sent
    assert sent["output_config"] == {"effort": "low"}


@pytest.mark.parametrize("stop", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_claude_rejects_unusable_answers(client: LLMClient, stop: str) -> None:
    sdk = MagicMock()
    sdk.messages.create.return_value = _claude_reply(stop, "partial")
    with patch("anthropic.Anthropic", return_value=sdk), pytest.raises(LLMError, match=stop):
        client.complete("claude-haiku-5-5", "Hi")


def test_models_keys_and_prices() -> None:
    only_openai = LLMClient(openai_api_key="o")
    assert only_openai.supports("gpt-6-luna")
    assert not only_openai.supports("gemini-3.8-flash")
    assert not only_openai.supports("none")
    with pytest.raises(LLMError, match="No API key"):
        only_openai.complete("claude-haiku-5-5", "Hi")
    assert current_model("gpt-4o-mini") == "gpt-6-luna"
    assert current_model("claude-haiku-5-5") == "claude-haiku-5-5"
    assert cost_of("gpt-6.2-sol", 1_000_000, 0) == 2
    assert cost_of("gpt-99", 1_000_000, 0) == 10  # unknown models are priced high on purpose
