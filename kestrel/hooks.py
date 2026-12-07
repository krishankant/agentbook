"""Hooks: points in the loop where your code can watch, refuse or change a step.

A before-tool hook sees each tool call before it runs and may return a
Decision; the first denial wins and the call is not run. An after-tool hook
sees the call and its result and may return a replacement result. A hook
that returns None has no opinion.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from kestrel.types import ToolCall, ToolResult


@dataclass(frozen=True)
class Decision:
    allow: bool
    reason: str = ""


BeforeTool = Callable[[ToolCall], Decision | None]
AfterTool = Callable[[ToolCall, ToolResult], ToolResult | None]


@dataclass
class Hooks:
    before_tool: list[BeforeTool] = field(default_factory=list)
    after_tool: list[AfterTool] = field(default_factory=list)

    def check(self, call: ToolCall) -> Decision:
        for hook in self.before_tool:
            decision = hook(call)
            if decision is not None and not decision.allow:
                return decision
        return Decision(True)

    def after(self, call: ToolCall, result: ToolResult) -> ToolResult:
        for hook in self.after_tool:
            replaced = hook(call, result)
            if replaced is not None:
                result = replaced
        return result


def allow_only(names: set[str]) -> BeforeTool:
    """Deny every tool not in `names`."""

    def hook(call: ToolCall) -> Decision | None:
        if call.name not in names:
            return Decision(False, f"{call.name} is not allowed here")
        return None

    return hook


def log_to(path: str | Path) -> AfterTool:
    """Append one JSON line per tool call: an audit log of everything the agent did."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    def hook(call: ToolCall, result: ToolResult) -> None:
        row = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "tool": call.name,
            "args": call.arguments,
            "is_error": result.is_error,
        }
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        return None

    return hook
