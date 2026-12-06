"""Provider-neutral types.

Every model adapter translates to and from these. Nothing else in Kestrel
ever sees a provider's own message format.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

StopReason = Literal["end_turn", "tool_use", "max_tokens", "refused", "error"]


@dataclass(frozen=True)
class ToolCall:
    """The model asking to run a tool. `id` links it to the matching ToolResult."""

    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ToolResult:
    """What a tool returned. Failures are results too (is_error=True), never exceptions."""

    tool_call_id: str
    content: str
    is_error: bool = False


@dataclass(frozen=True)
class Message:
    """One turn. A user turn carries text and/or tool results; an assistant turn
    carries text and/or tool calls. The system prompt is not a message."""

    role: Literal["user", "assistant"]
    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_results: tuple[ToolResult, ...] = ()


@dataclass(frozen=True)
class ToolSpec:
    """What the model sees of a tool: a name, a description and a JSON Schema."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class Usage:
    """Tokens read (input) and written (output) by the model."""

    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens

    def __add__(self, other: Usage) -> Usage:
        return Usage(self.input_tokens + other.input_tokens, self.output_tokens + other.output_tokens)


@dataclass(frozen=True)
class ModelResponse:
    """One reply from a model: the assistant message, why it stopped, and what it cost."""

    message: Message
    stop_reason: StopReason
    usage: Usage
