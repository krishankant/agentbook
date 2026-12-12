"""OpenAI-compatible adapter: OpenAI itself, and Ollama through its /v1 endpoint."""

from __future__ import annotations

import json
import os
from typing import Any

from kestrel.models.base import ModelError, ModelUnavailable, TransientModelError
from kestrel.types import Message, ModelResponse, StopReason, ToolCall, ToolSpec, Usage

_STOP: dict[str, StopReason] = {
    "stop": "end_turn",
    "tool_calls": "tool_use",
    "length": "max_tokens",
    "content_filter": "refused",
}


def to_openai_messages(messages: list[Message], system: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for m in messages:
        if m.role == "assistant":
            msg: dict[str, Any] = {"role": "assistant", "content": m.text or None}
            if m.tool_calls:
                msg["tool_calls"] = [
                    {"id": c.id, "type": "function",
                     "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
                    for c in m.tool_calls
                ]
            out.append(msg)
            continue
        for r in m.tool_results:
            out.append({"role": "tool", "tool_call_id": r.tool_call_id, "content": r.content})
        if m.text:
            out.append({"role": "user", "content": m.text})
    return out


def _arguments(raw: str | None) -> dict[str, Any]:
    try:
        parsed = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {"_raw": raw}
    return parsed if isinstance(parsed, dict) else {"_raw": raw}


def from_openai_response(resp: dict[str, Any]) -> ModelResponse:
    choice = (resp.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    calls = tuple(
        ToolCall(tc["id"], tc["function"]["name"], _arguments(tc["function"].get("arguments")))
        for tc in msg.get("tool_calls") or []
    )
    usage = resp.get("usage") or {}
    return ModelResponse(
        Message(role="assistant", text=msg.get("content") or "", tool_calls=calls),
        _STOP.get(choice.get("finish_reason") or "", "error"),
        Usage(usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0),
    )


class OpenAICompatModel:
    def __init__(self, model: str, base_url: str | None = None, api_key: str | None = None) -> None:
        self._local = base_url is not None and ("localhost" in base_url or "127.0.0.1" in base_url)
        key = api_key or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise ModelUnavailable("Set OPENAI_API_KEY to use the openai provider (or use KESTREL_PROVIDER=fake).")
        import openai

        self._sdk = openai
        self._timeout = 120.0
        # A blank OPENAI_BASE_URL (deploy/env.example lists it empty) means the default, never "" (final review).
        base_url = base_url or os.environ.get("OPENAI_BASE_URL", "").strip() or "https://api.openai.com/v1"
        self._client = openai.OpenAI(base_url=base_url, api_key=key, timeout=self._timeout, max_retries=0)
        self.name = model
        self.call_timeout: float | None = None  # set by RetryingModel to the time left (final review)

    def complete(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse:
        kwargs: dict[str, Any] = {"model": self.name, "messages": to_openai_messages(messages, system)}
        if self._local:
            # Small local models that "think" first are many times slower; a
            # support agent needs quick answers, so thinking is off locally.
            kwargs["reasoning_effort"] = "none"
        if tools:
            kwargs["tools"] = [
                {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
                for t in tools
            ]
        try:
            if self.call_timeout is not None:
                kwargs["timeout"] = self.call_timeout
            resp = self._client.chat.completions.create(**kwargs)
        except self._sdk.APITimeoutError as exc:
            # A timeout is a subclass of a connection error in the SDK, but it
            # means the server was reached and was slow: a different fix.
            raise TransientModelError(f"The model timed out after {self._timeout:.0f}s.") from exc
        except self._sdk.APIConnectionError as exc:
            if self._local:
                raise ModelUnavailable("Cannot reach Ollama. Start it with `ollama serve` and try again.") from exc
            raise ModelUnavailable("Cannot reach the OpenAI API. Check your network connection.") from exc
        except self._sdk.NotFoundError as exc:
            raise ModelUnavailable(f"Model {self.name!r} not found. For Ollama: `ollama pull {self.name}`.") from exc
        except self._sdk.AuthenticationError as exc:
            raise ModelUnavailable("OPENAI_API_KEY was rejected. Check the key.") from exc
        except (self._sdk.RateLimitError, self._sdk.InternalServerError) as exc:
            raise TransientModelError(f"Model API busy or failing ({exc.status_code}); worth retrying.") from exc
        except self._sdk.APIError as exc:
            raise ModelError(f"Model API error: {exc}") from exc
        return from_openai_response(resp.model_dump(mode="json", exclude_none=True))
