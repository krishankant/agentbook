"""The agent loop: call the model, run the tools it asks for, repeat, stop."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from kestrel.context import fit_history
from kestrel.models.base import ChatModel
from kestrel.tools import ToolRegistry
from kestrel.types import Message, Usage


@dataclass
class RunResult:
    text: str                 # the final answer ("" if the loop was stopped)
    messages: list[Message]   # the whole transcript, history included
    steps: int                # how many times the model was called
    usage: Usage              # tokens used across all steps
    stopped: str              # "done", or why the loop was stopped


@dataclass
class Agent:
    model: ChatModel
    tools: ToolRegistry
    system: str
    max_steps: int = 8
    context_budget: int = 6000  # tokens of conversation the model may see
    on_step: Callable[[str, object], None] = field(default=lambda kind, data: None)

    def run(self, user_text: str, history: Sequence[Message] = ()) -> RunResult:
        messages = [*history, Message(role="user", text=user_text)]
        usage = Usage()
        for step in range(1, self.max_steps + 1):
            visible = fit_history(messages, self.context_budget)  # the model sees a window...
            response = self.model.complete(self.system, visible, self.tools.specs())
            usage = usage + response.usage
            messages.append(response.message)  # ...the transcript keeps everything
            if response.stop_reason != "tool_use" or not response.message.tool_calls:
                self.on_step("answer", response.message.text)
                return RunResult(response.message.text, messages, step, usage, "done")
            results = []
            for call in response.message.tool_calls:
                self.on_step("call", call)
                result = self.tools.run(call)  # never raises: failures are error results
                self.on_step("result", result)
                results.append(result)
            messages.append(Message(role="user", tool_results=tuple(results)))
        return RunResult("", messages, self.max_steps, usage, "max_steps")
