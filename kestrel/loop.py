"""The agent loop: call the model, run the tools it asks for, repeat, stop."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from opentelemetry import trace

from kestrel.context import fit_history
from kestrel.hooks import Hooks
from kestrel.models.base import ChatModel, ModelError, ModelUnavailable
from kestrel.tools import ToolRegistry
from kestrel.types import Message, ToolResult, Usage

SAFE_APOLOGY = "Sorry — I can't answer right now. Please try again."
BLOCKED_REPLY = "Sorry — I can't help with that request."


@dataclass
class RunResult:
    text: str                 # the final answer ("" if the loop was stopped)
    messages: list[Message]   # the whole transcript, history included
    steps: int                # how many times the model was called
    usage: Usage              # tokens used across all steps
    stopped: str              # done | max_steps | token_budget | time_limit | model_error | blocked
    guard: list[str] = field(default_factory=list)  # what the guards did, e.g. "output: email ..."


@dataclass
class Agent:
    model: ChatModel
    tools: ToolRegistry
    system: str
    max_steps: int = 8                # model calls per run
    context_budget: int = 6000        # tokens of conversation the model may see
    max_total_tokens: int = 50_000    # tokens read + written across the run
    max_seconds: float = 60.0         # wall-clock time for the run
    hooks: Hooks | None = None
    input_guard: Callable[[str], Any] | None = None   # text -> verdict with .blocked and .category
    output_guard: Any = None                          # has .redact(text) -> (text, reasons)
    on_step: Callable[[str, object], None] = field(default=lambda kind, data: None)
    clock: Callable[[], float] = time.monotonic
    tracer: Any = None                # chapter 27: an OpenTelemetry tracer; None records nothing

    def run(self, user_text: str, history: Sequence[Message] = ()) -> RunResult:
        # One span for the whole run, with counts only: never the question or the answer.
        with self._tracer().start_as_current_span("agent.run") as span:
            result = self._run(user_text, history)
            span.set_attribute("kestrel.stopped", result.stopped)
            span.set_attribute("kestrel.steps", result.steps)
            span.set_attribute("gen_ai.usage.input_tokens", result.usage.input_tokens)
            span.set_attribute("gen_ai.usage.output_tokens", result.usage.output_tokens)
            return result

    def _tracer(self):
        return self.tracer or trace.NoOpTracer()

    def _run(self, user_text: str, history: Sequence[Message] = ()) -> RunResult:
        messages = [*history, Message(role="user", text=user_text)]
        usage = Usage()
        guard: list[str] = []
        if self.input_guard is not None:
            verdict = self.input_guard(user_text)
            if verdict.blocked:
                guard.append(f"input: blocked {verdict.category}".rstrip())
                messages.append(Message(role="assistant", text=BLOCKED_REPLY))
                return RunResult(BLOCKED_REPLY, messages, 0, usage, "blocked", guard)
            if verdict.category == "unknown":
                guard.append("input: unknown")
        started = self.clock()
        steps = 0
        while True:
            # Limits are checked here, between whole steps, so the transcript
            # never ends with a tool call that has no result.
            if steps >= self.max_steps:
                return RunResult("", messages, steps, usage, "max_steps", guard)
            if usage.total > self.max_total_tokens:
                return RunResult("", messages, steps, usage, "token_budget", guard)
            if self.clock() - started > self.max_seconds:
                return RunResult("", messages, steps, usage, "time_limit", guard)

            visible = fit_history(messages, self.context_budget)  # the model sees a window...
            # Span names and attributes follow OpenTelemetry's GenAI conventions: "chat {model}".
            with self._tracer().start_as_current_span(
                    f"chat {self.model.name}", kind=trace.SpanKind.CLIENT,
                    attributes={"gen_ai.operation.name": "chat", "gen_ai.request.model": self.model.name}) as span:
                try:
                    response = self.model.complete(self.system, visible, self.tools.specs())
                except ModelUnavailable:
                    raise  # nothing will work until someone fixes the setup: let the caller say how
                except ModelError as e:
                    span.set_attribute("error.type", type(e).__name__)
                    return RunResult(SAFE_APOLOGY, messages, steps, usage, "model_error", guard)
                span.set_attribute("gen_ai.usage.input_tokens", response.usage.input_tokens)
                span.set_attribute("gen_ai.usage.output_tokens", response.usage.output_tokens)
                span.set_attribute("gen_ai.response.finish_reasons", [response.stop_reason])
            steps += 1
            usage = usage + response.usage
            message = response.message
            if self.output_guard is not None and message.text:
                with self._tracer().start_as_current_span("guard.output") as span:
                    clean, reasons = self.output_guard.redact(message.text)
                    # The kind of each removal only ("email", "link"): a reason can hold the email itself.
                    span.set_attribute("kestrel.guard.actions", len(reasons))
                    span.set_attribute("kestrel.guard.kinds", sorted({r.split()[0] for r in reasons}))
                if reasons:  # the history keeps the redacted text: a later turn can't quote the original
                    message = replace(message, text=clean)
                    guard += [f"output: {r}" for r in reasons]
            messages.append(message)  # ...the transcript keeps everything
            if response.stop_reason != "tool_use" or not message.tool_calls:
                self.on_step("answer", message.text)
                return RunResult(message.text, messages, steps, usage, "done", guard)
            messages.append(Message(role="user", tool_results=tuple(
                self._run_tool(call) for call in message.tool_calls)))

    def _run_tool(self, call) -> ToolResult:
        self.on_step("call", call)
        hooks = self.hooks or Hooks()
        # The tool's name, never its arguments or result: those hold order ids and emails.
        with self._tracer().start_as_current_span(
                f"execute_tool {call.name}",
                attributes={"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": call.name}) as span:
            decision = hooks.check(call)
            if decision.allow:
                result = self.tools.run(call)  # never raises: failures are error results
            else:
                result = ToolResult(call.id, f"denied by policy: {decision.reason}", is_error=True)
            result = hooks.after(call, result)
            span.set_attribute("kestrel.tool.error", result.is_error)
        self.on_step("result", result)
        return result
