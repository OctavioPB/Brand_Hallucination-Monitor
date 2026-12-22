"""One interface over the OpenAI, Gemini and Anthropic APIs.

Used both to probe assistants and to run the claim judge. OpenAI (Responses API) and
Gemini (generateContent) are called over HTTP; Claude goes through the official SDK.
Request shapes were checked against the providers' docs on 2026-12-22.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import httpx
import structlog
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

logger = structlog.get_logger(__name__)

_OPENAI_URL = "https://api.openai.com/v1/responses"
_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_TIMEOUT = httpx.Timeout(120.0, connect=10.0)

# USD per 1M tokens (input, output), standard tier. Matched by longest prefix.
# gemini-3.8-flash uses the price that applies from 2027-01-01.
_PRICES: dict[str, tuple[str, str]] = {
    "gpt-6-luna": ("0.10", "0.50"),
    "gpt-6.1-terra": ("1.00", "5.00"),
    "gpt-6.2-sol": ("2.00", "10.00"),
    "gemini-3.8-flash": ("1.50", "7.50"),
    "gemini-3.5-flash-lite": ("0.30", "2.50"),
    "claude-haiku-5-5": ("0.10", "0.50"),
    "claude-sonnet-5-6": ("2.00", "10.00"),
    "claude-opus-5-6": ("4.00", "20.00"),
}
# Unknown models are billed at a deliberately high rate so budget caps fail safe.
_UNKNOWN_PRICE = ("10.00", "50.00")
# USD per web search. Upper bound of the providers' list prices.
_SEARCH_PRICE = Decimal("0.014")

# Shut down (or about to be), mapped to the replacement used here. Keeps old .env files working.
RETIRED_MODELS = {
    "gpt-4o": "gpt-6-luna",
    "gpt-4o-mini": "gpt-6-luna",
    "gemini-1.5-pro": "gemini-3.8-flash",
    "gemini-1.5-flash": "gemini-3.8-flash",
}


class LLMError(RuntimeError):
    """The provider returned no usable answer."""


@dataclass(frozen=True)
class Citation:
    url: str
    title: str = ""


@dataclass(frozen=True)
class Completion:
    model: str
    model_reported: str
    text: str
    tokens_input: int
    tokens_output: int
    latency_ms: int
    cost_usd: Decimal
    citations: list[Citation] = field(default_factory=list)


def current_model(model: str) -> str:
    replacement = RETIRED_MODELS.get(model)
    if replacement:
        logger.warning("Configured model is retired", model=model, using=replacement)
    return replacement or model


def provider_of(model: str) -> str:
    for prefix, provider in (("gpt", "openai"), ("gemini", "gemini"), ("claude", "anthropic")):
        if model.startswith(prefix):
            return provider
    raise ValueError(f"Unsupported model: {model}")


def cost_of(model: str, tokens_input: int, tokens_output: int, searches: int = 0) -> Decimal:
    match = max((p for p in _PRICES if model.startswith(p)), key=len, default=None)
    if match is None:
        logger.warning("No price for model, assuming a high one", model=model)
    price_in, price_out = _PRICES[match] if match else _UNKNOWN_PRICE
    tokens = Decimal(tokens_input) * Decimal(price_in) + Decimal(tokens_output) * Decimal(price_out)
    return tokens / 1_000_000 + searches * _SEARCH_PRICE


def _is_transient(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code == 429 or exc.response.status_code >= 500
    return isinstance(exc, httpx.TransportError)


@dataclass(frozen=True)
class _Raw:
    model_reported: str
    text: str
    tokens_input: int
    tokens_output: int
    searches: int
    citations: list[Citation]


class LLMClient:
    """Thread-safe; share one instance per scan."""

    def __init__(
        self, *, openai_api_key: str = "", gemini_api_key: str = "", anthropic_api_key: str = ""
    ) -> None:
        self._keys = {
            "openai": openai_api_key,
            "gemini": gemini_api_key,
            "anthropic": anthropic_api_key,
        }
        self._http = httpx.Client(timeout=_TIMEOUT)

    def supports(self, model: str) -> bool:
        try:
            return bool(self._keys[provider_of(model)])
        except ValueError:
            return False

    def complete(
        self,
        model: str,
        prompt: str,
        *,
        system: str | None = None,
        max_tokens: int = 2048,
        search: bool = False,
        schema: dict[str, Any] | None = None,
    ) -> Completion:
        """Send one prompt. ``search`` enables web search, ``schema`` forces JSON output.

        Raises:
            LLMError: refusal, truncation or empty answer.
        """
        provider = provider_of(model)
        if not self._keys[provider]:
            raise LLMError(f"No API key configured for {provider}")
        call = {"openai": self._openai, "gemini": self._gemini, "anthropic": self._anthropic}
        start = time.monotonic()
        raw = call[provider](model, prompt, system, max_tokens, search, schema)
        if not raw.text.strip():
            raise LLMError(f"{model} returned an empty answer")
        unique = {c.url: c for c in raw.citations if c.url}
        return Completion(
            model=model,
            model_reported=raw.model_reported or model,
            text=raw.text,
            tokens_input=raw.tokens_input,
            tokens_output=raw.tokens_output,
            latency_ms=int((time.monotonic() - start) * 1000),
            cost_usd=cost_of(model, raw.tokens_input, raw.tokens_output, raw.searches),
            citations=list(unique.values()),
        )

    # ------------------------------------------------------------------
    # Providers
    # ------------------------------------------------------------------

    @retry(
        retry=retry_if_exception(_is_transient),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, max=20),
        reraise=True,
    )
    def _post(self, url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
        response = self._http.post(url, headers=headers, json=body)
        response.raise_for_status()
        data: dict[str, Any] = response.json()
        return data

    def _openai(
        self, model: str, prompt: str, system: str | None, max_tokens: int, search: bool,
        schema: dict[str, Any] | None,
    ) -> _Raw:
        body: dict[str, Any] = {
            "model": model,
            "input": prompt,
            "max_output_tokens": max_tokens,
            "reasoning": {"effort": "low"},
            "store": False,
        }
        if system:
            body["instructions"] = system
        if search:
            body["tools"] = [{"type": "web_search"}]
        if schema:
            body["text"] = {
                "format": {"type": "json_schema", "name": "result", "schema": schema, "strict": True}
            }
        data = self._post(_OPENAI_URL, {"Authorization": f"Bearer {self._keys['openai']}"}, body)
        if data.get("status") == "incomplete":
            raise LLMError(f"{model} answer incomplete: {data.get('incomplete_details')}")

        text, citations, searches = "", [], 0
        for item in data.get("output", []):
            if item.get("type") == "web_search_call":
                searches += 1
            for part in item.get("content") or []:
                if part.get("type") == "refusal":
                    raise LLMError(f"{model} refused to answer")
                if part.get("type") == "output_text":
                    text += part.get("text", "")
                    citations += [
                        Citation(a.get("url", ""), a.get("title", ""))
                        for a in part.get("annotations", [])
                        if a.get("type") == "url_citation"
                    ]
        usage = data.get("usage") or {}
        return _Raw(
            data.get("model", model), text, usage.get("input_tokens", 0),
            usage.get("output_tokens", 0), searches, citations,
        )

    def _gemini(
        self, model: str, prompt: str, system: str | None, max_tokens: int, search: bool,
        schema: dict[str, Any] | None,
    ) -> _Raw:
        config: dict[str, Any] = {"maxOutputTokens": max_tokens}
        if schema:
            config |= {"responseMimeType": "application/json", "responseJsonSchema": schema}
        body: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": config,
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if search:
            body["tools"] = [{"google_search": {}}]
        data = self._post(
            _GEMINI_URL.format(model=model), {"x-goog-api-key": self._keys["gemini"]}, body
        )
        candidate = (data.get("candidates") or [{}])[0]
        if candidate.get("finishReason") not in (None, "STOP"):
            raise LLMError(f"{model} stopped early: {candidate['finishReason']}")
        parts = (candidate.get("content") or {}).get("parts") or []
        grounding = candidate.get("groundingMetadata") or {}
        usage = data.get("usageMetadata") or {}
        return _Raw(
            data.get("modelVersion", model),
            "".join(p.get("text", "") for p in parts if not p.get("thought")),
            usage.get("promptTokenCount", 0),
            usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0),
            len(grounding.get("webSearchQueries") or []),
            [
                Citation(c["web"].get("uri", ""), c["web"].get("title", ""))
                for c in grounding.get("groundingChunks") or []
                if c.get("web")
            ],
        )

    def _anthropic(
        self, model: str, prompt: str, system: str | None, max_tokens: int, search: bool,
        schema: dict[str, Any] | None,
    ) -> _Raw:
        import anthropic

        # No server-side `fallbacks`: another model answering would corrupt the measurement.
        client = anthropic.Anthropic(api_key=self._keys["anthropic"], timeout=120.0)
        output_config: dict[str, Any] = {"effort": "low"}
        if schema:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        request: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "output_config": output_config,
        }
        if system:
            request["system"] = system
        if search:
            request["tools"] = [
                {"type": "web_search_20260318", "name": "web_search", "max_uses": 3}
            ]

        messages: list[Any] = [{"role": "user", "content": prompt}]
        text, citations, searches, tokens_in, tokens_out = "", [], 0, 0, 0
        for _ in range(4):  # a long search turn can pause; resend it to continue
            response = client.messages.create(messages=messages, **request)
            usage = response.usage
            tokens_in += usage.input_tokens
            tokens_out += usage.output_tokens
            server_tools = getattr(usage, "server_tool_use", None)
            searches += getattr(server_tools, "web_search_requests", 0) or 0
            for block in response.content:
                if block.type == "text":
                    text += block.text
                    citations += [
                        Citation(c.url, getattr(c, "title", "") or "")
                        for c in getattr(block, "citations", None) or []
                        if getattr(c, "url", None)
                    ]
            if response.stop_reason != "pause_turn":
                break
            messages.append({"role": "assistant", "content": response.content})
        if response.stop_reason != "end_turn":
            raise LLMError(f"{model} stopped early: {response.stop_reason}")
        return _Raw(response.model, text, tokens_in, tokens_out, searches, citations)


def parse_json(text: str) -> dict[str, Any]:
    """Parse a structured answer, turning malformed JSON into an LLMError."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMError("Model did not return valid JSON") from exc
    if not isinstance(data, dict):
        raise LLMError("Model returned JSON that is not an object")
    return data
