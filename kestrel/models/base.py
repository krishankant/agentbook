"""The one interface every model adapter implements."""

from __future__ import annotations

from typing import Protocol

from kestrel.types import Message, ModelResponse, ToolSpec


class ModelError(Exception):
    """The model call failed. The agent turns this into a safe reply."""


class ModelUnavailable(ModelError):
    """The model cannot be reached at all. str() is a fix the user can act on."""


class ChatModel(Protocol):
    name: str

    def complete(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse:
        """Send the conversation and the tool descriptions; return the model's next turn."""
        ...


class TransientModelError(ModelError):
    """A failure that may pass if the same call is tried again: a timeout, 429, or a 5xx."""
