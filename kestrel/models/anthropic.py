"""Anthropic adapter: Kestrel's types to the Messages API and back."""

from __future__ import annotations

import os
from typing import Any

from kestrel.models.base import ModelError, ModelUnavailable, TransientModelError
from kestrel.types import Message, ModelResponse, StopReason, ToolCall, ToolSpec, Usage

_STOP: dict[str, StopReason] = {
    "end_turn": "end_turn",
    "stop_sequence": "end_turn",
    "tool_use": "tool_use",
    "max_tokens": "max_tokens",
    "refusal": "refused",
}


def to_anthropic_messages(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        blocks: list[dict[str, Any]] = []
        if m.role == "assistant":
            if m.text:
                blocks.append({"type": "text", "text": m.text})
            for c in m.tool_calls:
                blocks.append({"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments})
        else:
            for r in m.tool_results:
                blocks.append({"type": "tool_result", "tool_use_id": r.tool_call_id,
                               "content": r.content, "is_error": r.is_error})
            if m.text:
                blocks.append({"type": "text", "text": m.text})
        out.append({"role": m.role, "content": blocks or [{"type": "text", "text": "(empty)"}]})
    return out


def from_anthropic_response(resp: dict[str, Any]) -> ModelResponse:
    content = resp.get("content") or []
    text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
    calls = tuple(ToolCall(b["id"], b["name"], b.get("input") or {}) for b in content if b.get("type") == "tool_use")
    usage = resp.get("usage") or {}
    return ModelResponse(
        Message(role="assistant", text=text, tool_calls=calls),
        _STOP.get(resp.get("stop_reason") or "", "error"),
        Usage(usage.get("input_tokens") or 0, usage.get("output_tokens") or 0),
    )


class AnthropicModel:
    def __init__(self, model: str, api_key: str | None = None, max_tokens: int = 1024) -> None:
        key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise ModelUnavailable("Set ANTHROPIC_API_KEY to use the anthropic provider (or use KESTREL_PROVIDER=fake).")
        import anthropic

        self._sdk = anthropic
        self._client = anthropic.Anthropic(api_key=key)
        self.name = model
        self.max_tokens = max_tokens
        self.call_timeout: float | None = None  # set by RetryingModel to the time left (final review)

    def complete(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse:
        kwargs: dict[str, Any] = {
            "model": self.name,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": to_anthropic_messages(messages),
        }
        if tools:
            kwargs["tools"] = [{"name": t.name, "description": t.description, "input_schema": t.parameters} for t in tools]
        try:
            if self.call_timeout is not None:
                kwargs["timeout"] = self.call_timeout
            resp = self._client.messages.create(**kwargs)
        except self._sdk.APITimeoutError as exc:
            # A subclass of the connection error, but the server was reached and was slow.
            raise TransientModelError("The model timed out.") from exc
        except self._sdk.APIConnectionError as exc:
            raise ModelUnavailable("Cannot reach the Anthropic API. Check your network connection.") from exc
        except self._sdk.AuthenticationError as exc:
            raise ModelUnavailable("ANTHROPIC_API_KEY was rejected. Check the key.") from exc
        except (self._sdk.RateLimitError, self._sdk.InternalServerError) as exc:
            raise TransientModelError(f"Anthropic API busy or failing ({exc.status_code}); worth retrying.") from exc
        except self._sdk.APIError as exc:
            raise ModelError(f"Anthropic API error: {exc}") from exc
        return from_anthropic_response(resp.model_dump(mode="json", exclude_none=True))
