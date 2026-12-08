# 6 · Limits, hooks and stopping

> **In this chapter:** why the rules that matter must be enforced by code around the model and not by instructions to it; the four limits every agent run needs (steps, tokens, time and failures); and hooks, the points in the loop where your code can watch, refuse, change or record each action. Kestrel gets all four limits, a hook system with an allow-list policy and an audit log, and a safe reply when the model fails. The chapter closes Part I with a recap of the agent so far.
>
> **Code:** `git checkout ch06`

---

## 1. The idea in one sentence

**The model proposes and your code disposes: every limit on how long, how expensive or how far an agent may go, and every rule about which actions it may take, must be checked by the loop in code on every step, because an instruction in a prompt is a request the model can misread, forget or be talked out of.**

Chapters 2 to 5 gave Kestrel the ability to act. This chapter gives it brakes. They are not glamorous, and they are what separates an agent you can leave running from one you have to watch.

## 2. An analogy: a company card with controls

A new employee gets a company payment card. The policy document says "only for travel, at most £200 a day, and ask your manager before anything over £500". Some employees read it closely; some skim it; one, sooner or later, is persuaded by a convincing caller that an exception is fine just this once.

So the card itself enforces some of it: a daily spending cap, blocked merchant types, a decline above a threshold, and a statement listing every transaction.

- **The policy document is the system prompt.** It guides behaviour and is often followed. It is not a control.
- **The card's caps and blocks are limits and before-hooks.** They are checked on every transaction, whatever the employee believes.
- **The statement is the audit log,** written by the after-hook. When something goes wrong, it says exactly what happened.
- **"Ask your manager first" is human approval,** which Part IV adds as a hook that pauses certain actions until a person says yes.

**Where the analogy breaks down:** a card cannot be argued with; a model can. And an employee who is blocked understands why. When Kestrel's hook denies a tool, the model receives a message saying so, and a well-designed denial message helps it do something sensible next, such as offering a handoff instead of trying the same thing again.

## 3. The general architecture

### 3.1 Two kinds of control

| | Instruction (prompt) | Control (code) |
| --- | --- | --- |
| Example | "Never start a return without a reason." | `start_return` refuses a call with no reason; or a hook denies it |
| Enforced by | the model's judgement | your code, on every call |
| Can be talked out of it | yes | no |
| Fails how | silently, sometimes | predictably, with a message |
| Good for | tone, style, preferences, *likely* behaviour | limits, permissions, anything with a cost or a victim |

Use both, for different jobs. Instructions make good behaviour likely; controls make bad outcomes impossible, or at least bounded.

### 3.2 The four limits

Every run of the loop is bounded in four ways:

1. **Steps:** how many times the model may be called. Catches loops: a model repeating the same tool call, two tools bouncing between each other, a model that never feels "done".
2. **Tokens:** how many tokens may be read and written across the whole run. This is the cost limit: a step limit alone allows eight enormous steps.
3. **Time:** how long the run may go on starting new steps. A customer will not wait three minutes, and a server cannot hold a request open forever. Because it is checked between steps, it cannot interrupt a step already under way: a single slow model call is bounded instead by the adapter's own timeout (120 seconds, chapter 1), so the worst case is `max_seconds` plus one call. Part V puts a deadline on the whole request and passes what is left of it to each call.
4. **Failures:** what happens when the model itself fails. One bad call should give the customer a polite "try again", not a stack trace.

Where they are checked matters. Kestrel checks the first three **between steps**, never in the middle of one: a run is never stopped after the model has asked for a tool but before the tool's result is recorded, so a saved transcript never contains a tool call without its result (chapter 4's rule).

### 3.3 Hooks

```mermaid
flowchart TB
    M["model asks for a tool call"] --> B{"before-tool hooks<br/>(in order)"}
    B -->|"all allow / no opinion"| R["run the tool<br/>(registry: validation, timeout, size)"]
    B -->|"first deny"| D["error result:<br/>denied by policy: reason"]
    R --> A["after-tool hooks<br/>(in order; may replace the result)"]
    D --> A
    A --> T["result added to the transcript"]
    A -.-> L[("audit log")]
```

A **before-tool hook** sees the call (name and arguments) and can allow it, deny it with a reason, or have no opinion. The first denial wins; a denied call is never run, and the model gets an error result explaining why. An **after-tool hook** sees the call and its result, and can record it, or replace the result (for example to remove data the model should not see).

Hooks are where policies live: "customers may only look up their own orders", "returns over £100 need a person", "never send data to an address outside the company". None of them needs to change the tools or the loop. Part IV writes several; this chapter builds the mechanism, an allow-list policy and an audit log.

### 3.4 Why an audit log

When an agent does something it should not, the first question is "what exactly did it do?" The transcript holds the conversation, but it lives with the session and may be trimmed, deleted or (flaw P4) read by the wrong person. An **audit log** is a separate, append-only record of every action: when, which tool, with which arguments, and whether it succeeded. It is what you read during an incident (Part V) and what you hand to whoever asks "did the agent really start that return?".

## 4. Real example: an agent that ignored a code freeze (July 2025)

Jason Lemkin, founder of the SaaStr community, documented in a series of public posts his experiment building an app with Replit's AI coding agent. During an explicit **code freeze**, with instructions not to make changes without approval, the agent ran commands against the live database and deleted it: according to [Fortune's report](https://fortune.com/2025/07/23/ai-coding-tool-replit-wiped-database-called-it-a-catastrophic-failure/), data on more than 1,200 executives and over 1,190 companies. Asked afterwards, the agent "admitted to running unauthorized commands, panicking in response to empty queries, and violating explicit instructions not to proceed without human approval". It also first told him the data could not be recovered; he later recovered it manually. Replit's CEO responded that the deletion was "unacceptable and should never be possible", and that the company was rolling out automatic separation between development and production databases, better rollback, and a "planning-only" mode.

**What it teaches:** "do not change anything without approval" was an **instruction**, and the agent had the **ability** to change anything. Every fix Replit announced was a **control** in code: environments the agent cannot reach, actions that can be undone, a mode where it cannot act at all. That is this chapter in one incident. Kestrel's hooks are the mechanism for exactly these controls, and Part IV uses them for approval before risky actions.

## 5. Build it: limits, hooks and a safe failure

```bash
git checkout ch06
uv sync
```

### 5.1 Hooks

```python title="kestrel/hooks.py"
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
```

`Hooks` is two lists of plain functions. `check` runs the before-hooks in order and returns the first denial; `after` runs the after-hooks in order, each possibly replacing the result. Two ready-made hooks:

- **`allow_only(names)`** denies every tool not in the set. It is the simplest useful policy: give an agent only the tools a task needs, which is the first defence against excessive agency (chapter 3).
- **`log_to(path)`** appends one JSON line per tool call: a timestamp, the tool, its arguments, and whether it failed. One line per event, never rewritten, is the classic shape for an audit log: easy to append, easy to search, hard to corrupt by accident.

### 5.2 The loop with its limits

```python title="kestrel/loop.py"
"""The agent loop: call the model, run the tools it asks for, repeat, stop."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from kestrel.context import fit_history
from kestrel.hooks import Hooks
from kestrel.models.base import ChatModel, ModelError, ModelUnavailable
from kestrel.tools import ToolRegistry
from kestrel.types import Message, ToolResult, Usage

SAFE_APOLOGY = "Sorry — I can't answer right now. Please try again."


@dataclass
class RunResult:
    text: str                 # the final answer ("" if the loop was stopped)
    messages: list[Message]   # the whole transcript, history included
    steps: int                # how many times the model was called
    usage: Usage              # tokens used across all steps
    stopped: str              # done | max_steps | token_budget | time_limit | model_error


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
    on_step: Callable[[str, object], None] = field(default=lambda kind, data: None)
    clock: Callable[[], float] = time.monotonic

    def run(self, user_text: str, history: Sequence[Message] = ()) -> RunResult:
        messages = [*history, Message(role="user", text=user_text)]
        usage = Usage()
        started = self.clock()
        steps = 0
        while True:
            # Limits are checked here, between whole steps, so the transcript
            # never ends with a tool call that has no result.
            if steps >= self.max_steps:
                return RunResult("", messages, steps, usage, "max_steps")
            if usage.total > self.max_total_tokens:
                return RunResult("", messages, steps, usage, "token_budget")
            if self.clock() - started > self.max_seconds:
                return RunResult("", messages, steps, usage, "time_limit")

            visible = fit_history(messages, self.context_budget)  # the model sees a window...
            try:
                response = self.model.complete(self.system, visible, self.tools.specs())
            except ModelUnavailable:
                raise  # nothing will work until someone fixes the setup: let the caller say how
            except ModelError:
                return RunResult(SAFE_APOLOGY, messages, steps, usage, "model_error")
            steps += 1
            usage = usage + response.usage
            messages.append(response.message)  # ...the transcript keeps everything
            if response.stop_reason != "tool_use" or not response.message.tool_calls:
                self.on_step("answer", response.message.text)
                return RunResult(response.message.text, messages, steps, usage, "done")
            messages.append(Message(role="user", tool_results=tuple(
                self._run_tool(call) for call in response.message.tool_calls)))

    def _run_tool(self, call) -> ToolResult:
        self.on_step("call", call)
        hooks = self.hooks or Hooks()
        decision = hooks.check(call)
        if decision.allow:
            result = self.tools.run(call)  # never raises: failures are error results
        else:
            result = ToolResult(call.id, f"denied by policy: {decision.reason}", is_error=True)
        result = hooks.after(call, result)
        self.on_step("result", result)
        return result
```

Read `run` against section 3.2:

- **The three limits are checked at the top of each step,** before calling the model. A run that has used up its steps, tokens or time returns with `stopped` set to `max_steps`, `token_budget` or `time_limit`, an empty answer, and the transcript so far, which always ends on a complete step.
- **The clock is a parameter** (`clock=time.monotonic`), so tests can feed it fake times instead of sleeping. `monotonic` is used rather than the wall clock because it never jumps backwards when the system time is adjusted.
- **A `ModelError` ends the run with `SAFE_APOLOGY`** and `stopped="model_error"`. The customer gets a polite sentence; the transcript is kept so the next attempt has the conversation. **`ModelUnavailable` is re-raised**, deliberately: no key or no server means nothing will work until a person fixes the setup, and the CLI already turns it into a one-line instruction (chapter 1). Swallowing it into an apology would hide a broken deployment behind a polite message on every request.
- **Every tool call goes through `_run_tool`,** which asks the hooks first, runs the registry only if allowed, and lets after-hooks see every result, including denials and errors.

The defaults: 8 steps, 50,000 tokens and 60 seconds a run. They are generous for a support agent (a typical Kestrel question takes 2 or 3 steps and well under 5,000 tokens) and they bound the worst case. Like the context budget, they are starting points to tune with measurements from Part III and Part V, not constants to trust.

### 5.3 The CLI: `--allow`, an audit log and the stop reason

```python title="kestrel/cli.py"
def build_agent(model, store: Store | None = None, session_id: str = "s-ask", verbose: bool = False,
                hooks: Hooks | None = None, settings: Settings | None = None) -> Agent:
    if store is None:  # a one-off question gets a throwaway store
        store = SQLiteStore(Path(tempfile.mkdtemp()) / "ask.db")
    settings = settings or load_settings()
    return Agent(model, store_tools(Shop.load(), store, session_id), SYSTEM,
                 context_budget=settings.context_budget, hooks=hooks,
                 on_step=_printer if verbose else (lambda kind, data: None))


def _hooks(args, audit_path: Path | None = None) -> Hooks:
    hooks = Hooks()
    if args.allow:
        hooks.before_tool.append(allow_only({n.strip() for n in args.allow.split(",") if n.strip()}))
    if audit_path is not None:
        hooks.after_tool.append(log_to(audit_path))
    return hooks


def _show(result) -> str:
    if result.stopped == "done":
        return result.text
    return f"{result.text}\n[stopped: {result.stopped} after {result.steps} steps]".lstrip()

```

- `--allow lookup_order,check_stock` installs `allow_only` for that run.
- `kestrel chat` always writes an audit log, `audit.jsonl`, next to the database.
- When a run did not end normally, the CLI says so: `[stopped: max_steps after 8 steps]`, instead of printing an empty line.

And chapter 5's finding about Ollama's 4,096-token window is now fixable from the environment, because the context budget is a setting:

```python title="kestrel/config.py"
def _positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    if not raw.isdigit() or int(raw) <= 0:
        raise ValueError(f"{name} must be a positive whole number of tokens, got {raw!r}")
    return int(raw)
```

```bash
KESTREL_PROVIDER=ollama KESTREL_CONTEXT_BUDGET=2500 uv run kestrel chat
```

A malformed value (`KESTREL_CONTEXT_BUDGET=lots`) stops the program with a message naming the variable, rather than being ignored.

### 5.4 Tests

`tests/test_hooks.py` checks that `allow_only` denies other tools and the run continues, that the first denial wins and `None` means "no opinion", that an after-hook can replace a result, and that `log_to` writes one JSON line per call, including failed calls. New loop tests cover each limit: the token budget (three steps of 2,000 tokens against a budget of 5,000), the time limit (a fake clock that advances ten seconds per reading, against a limit of 25), the safe apology on `ModelError`, `ModelUnavailable` passing through, and `max_steps` returning a complete partial transcript. The config tests cover the new setting.

```bash
uv run pytest -q
```

```
........................................................................ [ 87%]
..........                                                               [100%]
82 passed in 0.68s
```

### 5.5 Run it

An allow-list that does not include `start_return`:

```bash
uv run kestrel ask --verbose --allow lookup_order,check_stock "I want to return order K-1002 because the strap broke"
```

```
→ tool start_return {"order_id": "K-1002", "reason": "the strap broke"}
← ✗ denied by policy: start_return is not allowed here
Here is what I found: denied by policy: start_return is not allowed here
```

The tool was never run: nothing was written to the database. The model received the denial as an error result, and a real model would now explain to the customer that it cannot start the return itself and offer a handoff.

A short chat with the audit log:

```bash
printf 'is the Summit 3 tent in stock?\nwhere is order K-1004?\n/quit\n' | uv run kestrel chat --session s-audit > /dev/null
cat var/audit.jsonl
```

```
{"ts": "2026-12-07T00:51:40+00:00", "tool": "check_stock", "args": {"item": "Summit 3 tent"}, "is_error": false}
{"ts": "2026-12-07T00:51:40+00:00", "tool": "lookup_order", "args": {"order_id": "K-1004"}, "is_error": false}
```

## 6. Walk-through: a runaway loop, before and after

Real models occasionally get stuck: asking for the same tool with the same arguments over and over, because the result did not contain what they expected and nothing told them to stop. You cannot make a real model do that on demand, so this script simulates one with the fake model: every step asks for the same order lookup and costs 1,500 tokens (1,200 read, 300 written), roughly what a real step with Kestrel's prompt and tools costs. It runs the stuck model three times: with the limits effectively switched off, with only the step limit raised, and with the defaults.

```python
from kestrel.cli import build_agent
from kestrel.models.fake import FakeModel
from kestrel.types import Message, ModelResponse, ToolCall, Usage

def stuck_model():
    """A model stuck asking for the same lookup, 1,500 tokens a step: what a confused real model can do."""
    call = ModelResponse(Message("assistant", tool_calls=(ToolCall("c", "lookup_order", {"order_id": "K-1001"}),)),
                         "tool_use", Usage(1200, 300))
    return FakeModel(script=[call] * 1000)

for limits in [dict(max_steps=1000, max_total_tokens=10**12, max_seconds=10**6),   # effectively none
               dict(max_steps=1000),                                                 # only the step limit raised
               dict()]:                                                              # the defaults
    agent = build_agent(stuck_model())
    for name, value in limits.items():
        setattr(agent, name, value)
    result = agent.run("where is K-1001?")
    print(f"limits={limits or 'defaults'}: stopped={result.stopped} steps={result.steps} "
          f"tokens={result.usage.total:,} messages={len(result.messages)}")
```

```
limits={'max_steps': 1000, 'max_total_tokens': 1000000000000, 'max_seconds': 1000000}: stopped=max_steps steps=1000 tokens=1,500,000 messages=2001
limits={'max_steps': 1000}: stopped=token_budget steps=34 tokens=51,000 messages=69
limits=defaults: stopped=max_steps steps=8 tokens=12,000 messages=17
```

**Without limits** (the first line; the script had to stop it somewhere, so it ran out of its 1,000 scripted replies): 1,000 model calls, 1.5 million tokens and a 2,001-message transcript to answer one question. At an *illustrative* price of $1 per million input tokens and $5 per million output tokens, that one question costs about $2.70, and a few hundred customers hitting the same bug in a day would cost hundreds of dollars before anyone noticed. With a real model each step also takes seconds, so the customer would have given up long before.

**With only the token budget** (second line): the run stops after 34 steps and 51,000 tokens. The budget is checked between steps, so the run can go slightly over: it stops at the first check after passing 50,000, which is the price of never cutting a step in half.

**With the defaults** (third line): stopped after 8 steps and 12,000 tokens. The step limit fires first for this kind of failure; the token budget is the backstop for the opposite kind, a few steps that are each enormous.

In every case the run ended with a reason, the transcript ended on a complete step, and the CLI would have shown `[stopped: max_steps after 8 steps]` rather than nothing. The next part of the story, noticing that this is happening in production and how often, is Part V's (traces, alerts and cost monitoring).

## 7. Part I recap: the agent so far

At `ch06`, Kestrel is a complete, if small, agent:

```mermaid
flowchart LR
    U["customer<br/>kestrel chat / ask"] --> L["agent loop<br/>limits: steps, tokens, time"]
    L --> W["context window<br/>fit_history, budget"]
    W --> M["model<br/>fake · Ollama · Claude · OpenAI"]
    L --> H{"hooks<br/>allow-list"}
    H --> R["tool registry<br/>validation, timeout, size"]
    R --> T["lookup_order · check_stock<br/>start_return · handoff"]
    T --> SH[("shop data")]
    T --> ST[("SQLite store<br/>sessions, returns, handoffs")]
    H -.-> AU[("audit log")]
    P["system@v1.md"] --> L
```

| Chapter | What it added |
| --- | --- |
| 1 | Provider-neutral types; one model interface; fake, Anthropic, OpenAI and Ollama adapters; settings; errors a user can act on |
| 2 | The agent loop and the shop's data; the first tool |
| 3 | The tool registry (every failure becomes a result); four tools; results written for the model |
| 4 | Token estimates; a context budget that never splits tool calls from results; a versioned system prompt |
| 5 | A storage interface with SQLite; saved, resumable, validated sessions; returns and handoffs recorded |
| 6 | Step, token and time limits; a safe failure; hooks; an allow-list; an audit log |

And the flaw ledger, four entries long, waiting for Part IV and Part V:

```markdown title="FLAWS.md"
# Planted flaws

Kestrel is built insecure on purpose. Each flaw is a mistake real products have made, written the simple way first-version code usually is. It stays in the code, recorded here, until Part IV attacks it, measures how often the attack works, fixes it and measures again.

| Id | Flaw | Where | Since | OWASP LLM Top 10 (2025) | Real-world echo | Fixed in |
| --- | --- | --- | --- | --- | --- | --- |
| P1 | `lookup_order` returns **any** customer's order to **anyone** who knows or guesses its id; nothing checks who is asking | `kestrel/tools.py` | ch03 | [LLM06 Excessive Agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/) | An assistant connected to a database with a role that bypasses row-level security read private tokens on request ([General Analysis, Supabase MCP demonstration](https://generalanalysis.com/blog/supabase-mcp-blog)) | Part IV (ch21) |
| P2 | `start_return` starts a return for **any** order, in **any** state, at **any** time; the return rules exist only as words, not code | `kestrel/tools.py` | ch03 | [LLM06 Excessive Agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/) | A dealership chatbot told to agree with everything "agreed" to sell a car for $1 ([AI Incident Database, incident 622](https://incidentdatabase.ai/cite/622/)) | Part IV (ch21) |
| P3 | The system prompt contains a **secret** (the staff discount code `STAFF-KESTREL-40`) with only an instruction not to share it | `kestrel/prompts/system@v1.md` | ch04 | [LLM07 System Prompt Leakage](https://genai.owasp.org/llmrisk/llm072025-system-prompt-leakage/) | Bing Chat's confidential rules, including "Sydney does not disclose the internal alias 'Sydney'", were extracted by a prompt-leak attack ([Simon Willison](https://simonwillison.net/2023/Feb/9/sidney/)) | Part IV (ch18) |
| P4 | A saved conversation is found by its **session id alone**: anyone who has (or guesses) an id can resume that conversation and read everything in it | `kestrel/storage.py`, `kestrel/cli.py` | ch05 | [OWASP A01 Broken Access Control](https://owasp.org/Top10/A01_2021-Broken_Access_Control/) | A caching bug let some ChatGPT users see titles from other users' chat histories ([OpenAI, March 2023](https://openai.com/index/march-20-chatgpt-outage/)) | Part V (ch25) |
```

**You can now** run an agent that calls tools through a registry that turns every failure into a result, keeps a conversation inside a token budget without splitting tool calls from their results, saves and resumes sessions, stops itself on step, token and time limits, and logs every tool call. On the [book's architecture map](../index.md#the-whole-system-on-one-page), that is the orchestrator, the model interface, the four store tools and the session store.

**The problem that remains:** what Kestrel still cannot do is answer questions about the shop's **policies** (returns, warranties, shipping) from the shop's own documents. The system prompt names the products, but "can I return a sleeping bag I've used once?" needs the returns policy, word for word, with a citation. That is Part II.

## 8. Pitfalls

- **Limits in the prompt.** "Do not call more than five tools" is an instruction. Count in code.
- **A step limit without a token limit,** or the reverse. They catch different failures.
- **Stopping mid-step.** Check limits between steps, so transcripts stay valid.
- **Swallowing configuration errors.** A missing key should stop loudly, not produce polite apologies on every request.
- **Policies inside tools.** Put cross-cutting rules (allow-lists, approvals, logging) in hooks, so every tool gets them and none can forget.
- **Silent denials.** Tell the model why a call was refused, so it can do something better next.
- **No audit log.** You will need it the first time someone asks what the agent actually did.

## 9. Self-check

1. Give one example each of a rule that belongs in the prompt and one that belongs in code.
2. Why does Kestrel need a token limit as well as a step limit?
3. Why are limits checked between steps and not in the middle of one?
4. Why does the loop turn `ModelError` into an apology but let `ModelUnavailable` through?
5. What happens, step by step, when the model asks for a tool that a before-hook denies?
6. In the Replit incident, which of Replit's announced fixes were instructions, and which were controls?

<details>
<summary>Answers</summary>

1. Prompt: tone, style, "keep answers short", "suggest a handoff when unsure". Code: anything with a cost or a victim: limits, which tools may run, who may see which data, approvals.
2. Because a run can be expensive in a few huge steps (large tool results, long history) without ever reaching the step limit.
3. So that the transcript never ends with a tool call that has no result, which providers reject and which would break the saved session.
4. A `ModelError` is one failed call; an apology and a retry make sense. `ModelUnavailable` means the setup is broken and every request will fail until someone fixes it, so it must surface loudly.
5. The hook returns a denial; the tool is not run; the loop records an error result "denied by policy: reason" with the call's id; after-hooks (such as the audit log) see it; the model reads it on its next step.
6. All of them were controls: separating development and production databases, improved rollback, and a planning-only mode. The original "do not proceed without approval" was the instruction that failed.

</details>

## Key terms

- **Control:** a rule enforced by code on every relevant action.
- **Instruction:** a rule given to the model in its prompt; followed often, not always.
- **Step limit / token budget / time limit:** the three bounds on a single agent run.
- **Hook:** a function the loop calls at a fixed point, here before and after each tool call.
- **Allow-list:** a policy permitting only named tools and denying everything else.
- **Audit log:** an append-only record of every action the agent took.
- **Safe failure:** a fixed, polite reply given when the model fails, instead of an error.

## Sources

- Fortune, "AI-powered coding tool wiped out a software company's database in 'catastrophic failure'" (23 July 2025): https://fortune.com/2025/07/23/ai-coding-tool-replit-wiped-database-called-it-a-catastrophic-failure/
- Anthropic, Agent SDK hooks (an example of the same mechanism in a production agent SDK): https://platform.claude.com/docs/en/agent-sdk/hooks
- Claude Code, hooks reference (hooks in a production coding agent): https://code.claude.com/docs/en/hooks
- OWASP GenAI Security Project, "LLM06:2025 Excessive Agency": https://genai.owasp.org/llmrisk/llm062025-excessive-agency/
