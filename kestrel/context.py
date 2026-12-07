"""What the model sees: keeping the conversation inside a token budget."""

from __future__ import annotations

import json

from kestrel.types import Message

PER_MESSAGE_OVERHEAD = 4  # role markers and separators cost a few tokens per message


def estimate_tokens(message: Message) -> int:
    """About four characters per token, over everything the message carries."""
    chars = len(message.text)
    for call in message.tool_calls:
        chars += len(call.name) + len(json.dumps(call.arguments))
    for result in message.tool_results:
        chars += len(result.content)
    return max(1, chars // 4) + PER_MESSAGE_OVERHEAD


def _is_turn_start(message: Message) -> bool:
    """A new exchange starts where the *customer* speaks (not where a tool result comes back)."""
    return message.role == "user" and bool(message.text) and not message.tool_results


def exchanges(messages: list[Message]) -> list[list[Message]]:
    """Split a transcript into exchanges: a customer message and everything up to the next one."""
    groups: list[list[Message]] = []
    for message in messages:
        if _is_turn_start(message) or not groups:
            groups.append([])
        groups[-1].append(message)
    if groups and not _is_turn_start(groups[0][0]):
        groups.pop(0)  # a fragment with no customer message at its start cannot be sent
    return groups


def fit_history(messages: list[Message], budget_tokens: int) -> list[Message]:
    """Drop whole exchanges, oldest first, until the rest fits the budget.

    The newest exchange is always kept, even if it alone is over budget, and a
    tool call is never separated from its result.
    """
    groups = exchanges(messages)
    if not groups:
        return []
    kept = [groups[-1]]
    used = sum(estimate_tokens(m) for m in groups[-1])
    for group in reversed(groups[:-1]):
        cost = sum(estimate_tokens(m) for m in group)
        if used + cost > budget_tokens:
            break
        kept.insert(0, group)
        used += cost
    return [m for group in kept for m in group]
