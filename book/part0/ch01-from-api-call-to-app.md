# 1 · From one API call to an app

> **In this chapter:** what actually travels between your code and a language model (messages, roles, tokens, stop reasons, usage), why an app should talk to every provider through one interface of its own, and why its tests should not talk to a real model at all. You write Kestrel's first code: provider-neutral types, a fake model, adapters for Anthropic, OpenAI and Ollama, settings from the environment, and a `kestrel ask` command whose errors a user can act on.
>
> **Code:** `git checkout ch01`

---

## 1. The idea in one sentence

**Your app should depend on one small model interface that you own, not on any provider's SDK, so that you can swap providers, run tests without a network, and turn every failure into something your app understands.**

You have probably written something like this:

```python
import anthropic

client = anthropic.Anthropic()
reply = client.messages.create(
    model="claude-haiku-5-5",
    max_tokens=500,
    messages=[{"role": "user", "content": "Where is my order?"}],
)
print(reply.content[0].text)
```

It works. The trouble starts when that call is copied into twenty places: every place now knows the provider's message format, its error classes, its field names, and how it reports token counts. Changing provider, adding a fallback, testing without a key or counting cost each means touching all twenty places. This chapter puts one seam between your app and every provider, and everything else in the book plugs into that seam.

## 2. An analogy: a travel plug adapter

A laptop charger sold in one country does not fit sockets in another. You don't rewire the laptop for each country; you carry one adapter per country and the laptop sees the same shape of plug everywhere.

- **The laptop** is your app: the agent loop, tools, memory. It expects one shape: Kestrel's own `Message`, `ToolCall` and `ModelResponse` types.
- **The sockets** are the providers: Anthropic's Messages API, OpenAI's Chat Completions API, Ollama on your machine. Each has its own shape.
- **The adapters** are small modules that translate between the two. Adding a provider means writing a new adapter, not changing the laptop.
- **The fake model** is a bench power supply: it gives exactly the voltage you set, every time, with no wall socket at all. That is what you test with.

**Where the analogy breaks down:** plug adapters are perfect translators, and model adapters are not. Providers differ in what they *can* do, not only in how they spell it: one supports a feature another lacks, one counts tokens differently, one refuses requests another accepts. An adapter can translate shapes; it cannot make two models behave alike. That is why Part III measures behaviour per model, and why switching model is treated as a release in Part V, not as a configuration change.

## 3. What travels between your code and a model

Before building the interface, it helps to name exactly what goes in and what comes out. These ideas are the same for every provider.

### 3.1 Tokens

Models do not read characters or words; they read **tokens**, chunks of text from a fixed vocabulary of roughly 100,000 to 200,000 entries. Common words are one token, rarer words are split into several, and punctuation and spaces are tokens too. A useful rule of thumb for English is **about four characters per token**, or three quarters of a word. OpenAI's [tokenizer page](https://platform.openai.com/tokenizer) shows the split for any text you paste in.

Tokens matter for three reasons:

1. **Price.** Providers charge per token, with separate prices for input (everything you send) and output (everything the model writes). Output tokens usually cost several times more than input tokens.
2. **Limits.** Every model has a **context window**, the maximum number of tokens it can read in one call, and a maximum number it will write. Chapter 4 deals with the window.
3. **Speed.** The model writes one token at a time, so a long answer takes proportionally longer.

### 3.2 Messages and roles

A request is not one string but a **list of messages**, each with a **role**:

- **system**: instructions from you, the developer, about who the model is and how to behave. In Kestrel: "You are Kestrel Outfitters' support assistant", plus rules. Users do not see it.
- **user**: what the person typed, and (from chapter 2) the results of tools.
- **assistant**: what the model said earlier in the conversation, including its requests to call tools.

The model has **no memory between calls**. Every call sends the whole conversation so far. If you want it to "remember" that the customer said their name three turns ago, that turn must be in the list. This is the single most important fact about building on language models, and chapters 4 and 5 are built on it.

### 3.3 What comes back

A reply contains:

- **content**: text, and/or structured **tool calls** (chapter 2);
- a **stop reason**: why the model stopped writing. The common ones are *end of turn* (it finished), *tool use* (it wants a tool run), *max tokens* (it hit the output limit, so the answer is cut off), and *refusal* (it declined);
- **usage**: input and output token counts, which you need for cost.

Each provider spells these differently. Anthropic says `stop_reason: "end_turn"`, OpenAI says `finish_reason: "stop"`; Anthropic reports `input_tokens`, OpenAI `prompt_tokens`. Your app should not care.

### 3.4 Temperature and non-determinism

Models choose each token by sampling from a probability distribution. **Temperature** controls how adventurous that sampling is: low values pick the likeliest tokens, high values pick less likely ones more often. Even at low temperature, most hosted models do not guarantee the same output for the same input. This is the practical reason tests must not call real models: a test that passes on Monday and fails on Tuesday with no code change teaches you nothing.

## 4. The general architecture: one interface, many adapters

```mermaid
flowchart LR
    subgraph APP["your app"]
        L["agent loop, tools, memory<br/>(chapters 2–6)"]
    end
    L -->|"system, messages, tools<br/>(your types)"| I{{"ChatModel interface<br/>complete()"}}
    I --> F["FakeModel<br/>(tests, no network)"]
    I --> A["Anthropic adapter"] --> AA["Messages API"]
    I --> O["OpenAI-compatible adapter"] --> OO["OpenAI API"]
    O --> OL["Ollama on your laptop<br/>(same /v1 format)"]
    I -->|"ModelResponse<br/>(your types)"| L
```

The rules of this design:

1. **The app only imports your types and the interface.** No module outside `kestrel/models/` imports `anthropic` or `openai`.
2. **Adapters are thin translators.** Each one has a function that turns your messages into the provider's request, a function that turns the provider's response into yours, and an error mapping. The translation functions are pure: data in, data out, no network. That makes them easy to test.
3. **Errors become your errors.** Each SDK has its own exception classes. The adapter catches them and raises one of two of yours: `ModelUnavailable` (the model cannot be reached at all; the message tells the user what to fix) or `ModelError` (the call failed; the agent will say sorry and move on).
4. **Configuration chooses the adapter.** The same code runs against the fake model in tests, Ollama on your laptop and a hosted model in production, chosen by an environment variable. This is the [twelve-factor](https://12factor.net/config) rule: config that varies between environments lives in the environment, not in code.
5. **A fake model is a first-class adapter**, not a test-only hack. It implements the same interface, so everything that works with it works with a real model's *shape*, if not its quality.

### 4.1 Why not use a library that already does this?

Several libraries offer one interface over many providers, and some teams use a gateway service that does the same over HTTP (Part V looks at one). For learning, writing the seam yourself is worth it: it is about two hundred lines, you see every translation, and you control the error handling, which is the part generic libraries most often get wrong for your use case. In production, a gateway can sit *behind* this same interface: it becomes just another adapter.

## 5. Real examples: the provider is a dependency that changes and fails

### 5.1 Models are retired on a schedule

Both major providers publish deprecation pages listing models that will stop working, with dates: [OpenAI's deprecations page](https://platform.openai.com/docs/deprecations) and [Anthropic's model deprecations page](https://docs.claude.com/en/docs/about-claude/model-deprecations). A model name hard-coded throughout an app is a date-stamped failure: when the date passes, every call returns an error. With one interface and the model name in configuration, moving to the replacement is one setting, followed by the evaluation run that tells you whether the new model behaves as well (Part III).

### 5.2 Providers go down: OpenAI, 11 December 2024

On 11 December 2024, all OpenAI services, the API included, were severely degraded or unavailable for about four hours. OpenAI's [published post-mortem](https://status.openai.com/incidents/ctrsv3lwd797) explains that a new telemetry service deployment overwhelmed the Kubernetes control plane of their clusters, causing cascading failures. Every app that depended only on that API was down for those hours too, through no fault of its own.

**What it teaches:** a hosted model is a network dependency like any other: it is sometimes slow, sometimes rate-limited, sometimes down. An app that talks to it through one interface can add timeouts, retries and a fallback to a second provider in one place (Part V, chapter 26). An app with provider calls scattered through its code cannot. Even before that, the minimum is that your app **notices** the failure and says something useful instead of crashing, which is what this chapter's error handling does.

## 6. Build it: Kestrel's first code

Start from the chapter's tag, or continue from chapter 0:

```bash
git checkout ch01
uv sync
```

The new files:

```
kestrel/
  types.py               provider-neutral types
  config.py              settings from the environment; picks the adapter
  cli.py                 `kestrel ask`
  models/
    base.py              the ChatModel interface and the two error types
    fake.py              the fake model
    anthropic.py         Anthropic adapter
    openai_compat.py     OpenAI and Ollama adapter
```

### 6.1 The types

These are the only shapes the rest of Kestrel will ever see. They are frozen dataclasses: once created, they cannot be changed, so a message in the history can never be modified by accident somewhere else in the program.

```python title="kestrel/types.py"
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
```

A few decisions worth noticing:

- **Tool calls and tool results are already here**, even though this chapter does not use them yet. A provider-neutral message type that cannot carry tool calls would have to be redesigned in chapter 2.
- **A failed tool is a `ToolResult` with `is_error=True`, not an exception.** The model needs to *see* that a tool failed so it can try something else; an exception would end the conversation. Chapter 3 relies on this.
- **There is no system-role message.** The system prompt is passed separately to `complete()`. Anthropic's API also takes it separately; OpenAI's takes it as the first message. Keeping it separate in our types means the history only ever holds the actual conversation.
- `StopReason` includes `refused` and `error` so that every provider's reasons map onto something.

### 6.2 The interface

```python title="kestrel/models/base.py"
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
```

`ChatModel` is a `Protocol`: any class with a `name` and a `complete` method of that shape counts as a model, without inheriting from anything. The two exceptions encode the one distinction the rest of the app needs: **can the user fix this?** `ModelUnavailable` means the model is not reachable at all (no key, server not running, wrong model name), and its message says what to do. `ModelError` means this call failed; the agent will apologise and the user can try again.

### 6.3 The fake model

```python title="kestrel/models/fake.py"
"""A fake model: no network, no key, the same answer every time.

Tests use it so they are fast, free and repeatable. It follows simple rules:
a regular expression on the last user message picks either a fixed answer or
a tool call; after a tool runs, it reports the tool's result.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from kestrel.models.base import ModelError
from kestrel.types import Message, ModelResponse, ToolCall, ToolSpec, Usage

DEFAULT_ANSWER = "I can help with orders, stock and returns."


@dataclass(frozen=True)
class Rule:
    """If `pattern` matches the user's text, answer with `answer` or call `tool`.

    Values in `args` written as "$1", "$2"... are replaced by the pattern's groups.
    """

    pattern: str
    answer: str | None = None
    tool: str | None = None
    args: dict | None = None


DEFAULT_RULES: list[Rule] = [
    Rule(r"^\s*(hi|hello|hey)\b", answer="Hello! I'm Kestrel's support assistant. How can I help?"),
]


def _tokens(text: str) -> int:
    return max(1, len(text) // 4)


@dataclass
class FakeModel:
    rules: list[Rule] | None = None
    script: list[ModelResponse] | None = None
    name: str = "fake"
    _calls: int = field(default=0, init=False)

    def complete(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse:
        prompt = system + "".join(m.text for m in messages)
        if self.script is not None:
            if not self.script:
                raise ModelError("script exhausted")
            return self.script.pop(0)
        last = messages[-1]
        if last.tool_results:
            text = "Here is what I found: " + "; ".join(r.content for r in last.tool_results)
            return self._answer(text, prompt)
        rules = DEFAULT_RULES if self.rules is None else self.rules
        for rule in rules:
            match = re.search(rule.pattern, last.text, re.IGNORECASE)
            if not match:
                continue
            if rule.tool:
                self._calls += 1
                args = {k: _fill(v, match) for k, v in (rule.args or {}).items()}
                call = ToolCall(f"call_{self._calls}", rule.tool, args)
                return ModelResponse(
                    Message(role="assistant", tool_calls=(call,)),
                    "tool_use",
                    Usage(_tokens(prompt), _tokens(str(args))),
                )
            return self._answer(rule.answer or "", prompt)
        return self._answer(DEFAULT_ANSWER, prompt)

    @staticmethod
    def _answer(text: str, prompt: str) -> ModelResponse:
        return ModelResponse(Message(role="assistant", text=text), "end_turn", Usage(_tokens(prompt), _tokens(text)))


def _fill(value, match: re.Match):
    if isinstance(value, str) and re.fullmatch(r"\$\d+", value):
        return match.group(int(value[1:]))
    return value
```

The fake model follows three rules, in order:

1. **Script mode.** If you give it a `script`, a list of ready-made responses, it returns them one by one. Tests use this to make a model do exactly what the test needs, including misbehaving (asking for a tool that does not exist, looping forever).
2. **After a tool ran**, it reports the tool's result. This is enough to test the whole agent loop in chapter 2.
3. **Rules.** Each `Rule` is a regular expression on the user's last message and either a fixed answer or a tool call. `"$1"` in a tool argument is replaced by the first group of the match, so the rule `order (K-\d+)` turns "where is order K-1001?" into a call with `order_id = "K-1001"`.

It also reports token usage (about four characters per token) so that cost code written later has numbers to work with. It is deliberately dumb: when a test passes with the fake model, it proves the *plumbing* works, never that the agent is *good*. Measuring good is Part III's job, with real models.

### 6.4 The Anthropic adapter

The two translation functions, which are where all the knowledge of Anthropic's format lives:

```python title="kestrel/models/anthropic.py"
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
```

In Anthropic's format, a message's `content` is a list of **blocks**. The assistant's tool request is a `tool_use` block with an `id`, and the result goes back in the next user message as a `tool_result` block carrying the same id as `tool_use_id`. The id is how the model matches each result to the request, which matters when it asks for several tools at once. An empty message is not allowed, so an empty one becomes a placeholder text block.

The class around them creates the SDK client, makes the call and maps errors:

```python title="kestrel/models/anthropic.py"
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
            resp = self._client.messages.create(**kwargs)
        except self._sdk.APIConnectionError as exc:
            raise ModelUnavailable("Cannot reach the Anthropic API. Check your network connection.") from exc
        except self._sdk.AuthenticationError as exc:
            raise ModelUnavailable("ANTHROPIC_API_KEY was rejected. Check the key.") from exc
        except self._sdk.APIError as exc:
            raise ModelError(f"Anthropic API error: {exc}") from exc
        return from_anthropic_response(resp.model_dump(mode="json", exclude_none=True))
```

Two details. The key check happens in `__init__`, before any request, so a missing key fails immediately with a clear message. And `resp.model_dump(...)` turns the SDK's response object into a plain dictionary, so `from_anthropic_response` can be tested with a dictionary written by hand, without the SDK or a network.

### 6.5 The OpenAI-compatible adapter, for OpenAI and Ollama

OpenAI's Chat Completions format has become a de-facto standard: [Ollama serves the same format](https://docs.ollama.com/api/openai-compatibility) at `http://localhost:11434/v1`, so one adapter covers both a hosted provider and a model on your laptop.

```python title="kestrel/models/openai_compat.py"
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
```

The differences from Anthropic are all visible here. The system prompt is the first message. A tool request is a `tool_calls` list on the assistant message, and its arguments are a **JSON string**, not an object. Each tool result is its own message with role `tool`. And because the arguments are a string the model wrote, they can be invalid JSON; `_arguments` never raises, but keeps the raw text under `_raw` so that chapter 3's argument checking can report the problem back to the model.

```python title="kestrel/models/openai_compat.py"
class OpenAICompatModel:
    def __init__(self, model: str, base_url: str | None = None, api_key: str | None = None) -> None:
        self._local = base_url is not None and ("localhost" in base_url or "127.0.0.1" in base_url)
        key = api_key or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise ModelUnavailable("Set OPENAI_API_KEY to use the openai provider (or use KESTREL_PROVIDER=fake).")
        import openai

        self._sdk = openai
        self._timeout = 120.0
        self._client = openai.OpenAI(base_url=base_url, api_key=key, timeout=self._timeout, max_retries=0)
        self.name = model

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
            resp = self._client.chat.completions.create(**kwargs)
        except self._sdk.APITimeoutError as exc:
            # A timeout is a subclass of a connection error in the SDK, but it
            # means the server was reached and was slow: a different fix.
            raise ModelError(f"The model timed out after {self._timeout:.0f}s.") from exc
        except self._sdk.APIConnectionError as exc:
            if self._local:
                raise ModelUnavailable("Cannot reach Ollama. Start it with `ollama serve` and try again.") from exc
            raise ModelUnavailable("Cannot reach the OpenAI API. Check your network connection.") from exc
        except self._sdk.NotFoundError as exc:
            raise ModelUnavailable(f"Model {self.name!r} not found. For Ollama: `ollama pull {self.name}`.") from exc
        except self._sdk.AuthenticationError as exc:
            raise ModelUnavailable("OPENAI_API_KEY was rejected. Check the key.") from exc
        except self._sdk.APIError as exc:
            raise ModelError(f"Model API error: {exc}") from exc
        return from_openai_response(resp.model_dump(mode="json", exclude_none=True))
```

Two lines in `complete` were added after the first live run, and section 7 tells that story: thinking is switched off for local models, and a timeout is reported as a timeout.

### 6.6 Settings and the CLI

```python title="kestrel/config.py"
"""Settings come from environment variables, so the same code runs anywhere."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

from kestrel.models.base import ChatModel, ModelUnavailable

PROVIDERS = ("fake", "ollama", "anthropic", "openai")
DEFAULT_MODELS = {"fake": "fake", "ollama": "qwen3.5:4b", "anthropic": "claude-haiku-5-5", "openai": ""}


@dataclass(frozen=True)
class Settings:
    provider: str
    model: str
    db_path: str
    ollama_url: str = "http://localhost:11434/v1"


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    provider = env.get("KESTREL_PROVIDER", "fake").strip().lower() or "fake"
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown KESTREL_PROVIDER {provider!r}. Use one of: {', '.join(PROVIDERS)}")
    return Settings(
        provider=provider,
        model=env.get("KESTREL_MODEL", "").strip() or DEFAULT_MODELS[provider],
        db_path=env.get("KESTREL_DB", "").strip() or "var/kestrel.db",
        ollama_url=env.get("OLLAMA_BASE_URL", "").strip() or "http://localhost:11434/v1",
    )


def make_model(settings: Settings) -> ChatModel:
    if settings.provider == "fake":
        from kestrel.models.fake import FakeModel

        return FakeModel()
    if settings.provider == "ollama":
        from kestrel.models.openai_compat import OpenAICompatModel

        return OpenAICompatModel(settings.model, base_url=settings.ollama_url, api_key="ollama")
    if settings.provider == "anthropic":
        from kestrel.models.anthropic import AnthropicModel

        return AnthropicModel(settings.model)
    if not settings.model:
        raise ModelUnavailable("Set KESTREL_MODEL to the OpenAI model you want to use.")
    from kestrel.models.openai_compat import OpenAICompatModel

    return OpenAICompatModel(settings.model)
```

Everything that changes between your laptop, a test run and production is an environment variable:

| Variable | Default | Meaning |
| --- | --- | --- |
| `KESTREL_PROVIDER` | `fake` | `fake`, `ollama`, `anthropic` or `openai` |
| `KESTREL_MODEL` | per provider | e.g. `qwen3.5:4b` for Ollama, `claude-haiku-5-5` for Anthropic |
| `KESTREL_DB` | `var/kestrel.db` | where conversations are saved (chapter 5) |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | where Ollama listens |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | none | provider keys, read by the adapters |

The default provider is `fake`, so that a fresh checkout works with no setup at all. An unknown provider is an error that lists the valid ones, rather than a silent fallback: a typo in production config should fail loudly, not quietly run on the fake model.

```python title="kestrel/cli.py"
"""Command line: `kestrel ask "question"`."""

from __future__ import annotations

import argparse
import sys

from kestrel.config import load_settings, make_model
from kestrel.models.base import ModelError, ModelUnavailable
from kestrel.types import Message

SYSTEM = "You are Kestrel Outfitters' support assistant."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kestrel")
    sub = parser.add_subparsers(dest="command", required=True)
    ask = sub.add_parser("ask", help="ask one question")
    ask.add_argument("text")
    args = parser.parse_args(argv)

    try:
        model = make_model(load_settings())
        resp = model.complete(SYSTEM, [Message(role="user", text=args.text)], [])
    except ModelUnavailable as exc:
        print(f"kestrel: {exc}", file=sys.stderr)
        return 2
    except (ModelError, ValueError) as exc:
        print(f"kestrel: {exc}", file=sys.stderr)
        return 1
    print(resp.message.text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

The CLI catches `ModelUnavailable` and prints its message as one line, with exit code 2. A traceback is useful to the person who wrote the code; to everyone else it is noise that hides the one line that matters.

### 6.7 Tests

The tests cover the fake model's rules and script mode, both adapters' translations in both directions (with hand-written provider payloads, no network), settings, and the CLI's error paths:

```bash
uv run pytest -q
```

```
.......................                                                  [100%]
23 passed in 0.45s
```

### 6.8 Run it

With the fake model (the default):

```bash
uv run kestrel ask "hello"
```

```
Hello! I'm Kestrel's support assistant. How can I help?
```

Choose a hosted provider without setting its key:

```bash
KESTREL_PROVIDER=anthropic uv run kestrel ask "hello"
echo "exit=$?"
```

```
kestrel: Set ANTHROPIC_API_KEY to use the anthropic provider (or use KESTREL_PROVIDER=fake).
exit=2
```

With a real model on your laptop (start Ollama and `ollama pull qwen3.5:4b` first):

```bash
KESTREL_PROVIDER=ollama uv run kestrel ask "What kinds of things do you sell? Answer in two sentences."
```

```
At Kestrel Outfitters, we carry a wide range of apparel and gear designed for outdoor activities like hunting, fishing, hiking, camping, and boating. Our inventory includes durable clothing, backpacks, tents, sleeping bags, camp stoves, tackle boxes, and various hunting accessories to help you prepare for any adventure.
```

That took about six seconds on the laptop this chapter was written on. Read the answer carefully before moving on: section 7.2 is about it.

## 7. Walk-through: the first live run, and what it taught

### 7.1 The bug: a slow model reported as a missing one

The first time this chapter's code was pointed at Ollama, it printed, after two full minutes:

```
kestrel: Cannot reach Ollama. Start it with `ollama serve` and try again.
```

But Ollama *was* running. Asking it directly for its version answered at once. So the message, the one thing the error handling exists to get right, was wrong, and it sent the user to fix something that was not broken.

**What happened.** Two things combined:

1. The `qwen3.5:4b` model "thinks" before it answers: it writes a long hidden chain of reasoning first. On a laptop that took longer than the adapter's 120-second timeout.
2. In the OpenAI SDK, the timeout exception, `APITimeoutError`, is a **subclass** of the connection exception, `APIConnectionError`. The first version of the adapter caught only `APIConnectionError`, so a timeout fell into the "cannot reach" branch.

**The test that pinned it.** Before changing the code, a test made the SDK raise its timeout error and checked the message:

```python
def test_timeout_is_not_reported_as_unreachable():
    ...
    def boom(**_):
        raise openai.APITimeoutError(request=httpx2.Request("POST", "http://localhost:11434/v1"))

    model._client.chat.completions.create = boom
    with pytest.raises(ModelError, match="timed out") as info:
        model.complete("s", [Message(role="user", text="hi")], [])
    assert not isinstance(info.value, ModelUnavailable)
```

It failed with exactly the symptom: `Actual message: 'Cannot reach Ollama. Start it with `ollama serve` and try again.'`

**The fix.** Catch the more specific exception first, and say what actually happened:

```python
        except self._sdk.APITimeoutError as exc:
            # A timeout is a subclass of a connection error in the SDK, but it
            # means the server was reached and was slow: a different fix.
            raise ModelError(f"The model timed out after {self._timeout:.0f}s.") from exc
        except self._sdk.APIConnectionError as exc:
```

A timeout is a `ModelError`, not `ModelUnavailable`: the model is there, this call was too slow, and trying again (or a faster model) is the fix.

**And the slowness itself.** A support assistant that thinks for two minutes before saying "we sell tents" is no use. Ollama accepts OpenAI's `reasoning_effort` parameter; with it set to `"none"` the same request answered in about a second. The adapter now sends it for local models only, pinned by `test_local_ollama_turns_thinking_off`. Hosted models keep their defaults; when to pay for reasoning is a cost and quality decision that Part III measures.

**The lesson that generalises:** error messages are a feature with their own bugs, and the only way to find them is to cause the error. Every message in this chapter's adapters has a test that triggers it.

### 7.2 The answer was fluent and wrong

Now read the live answer again. Kestrel Outfitters sells tents, packs, sleeping bags and camping gear. It does not sell hunting accessories, fishing tackle or boating gear. The model invented them from the shop's name, because that is all it had: the system prompt says "You are Kestrel Outfitters' support assistant" and nothing else. Nothing errored, the answer was confident and grammatical, and it was wrong.

This is the Air Canada failure from chapter 0, on day one, in miniature. The fix is not a better model: no model can know your catalogue without being told. The fix is to give it the facts at the moment it answers: through tools that look up real data (chapters 2–3) and retrieval over the shop's documents (Part II). Keep this answer in mind; you will ask the same question again at the end of Part II.

## 8. Pitfalls

- **Provider calls scattered through the code.** Every provider-specific line outside the adapters is a line to change when the provider changes, and one more place to forget error handling.
- **Tests that call a real model.** Slow, costly, flaky and impossible to make fail on purpose. Use a fake model for behaviour of the plumbing; use evals (Part III) for quality.
- **Catching a parent exception before its child.** As the walk-through showed, the order of `except` clauses decides which message the user gets.
- **Showing tracebacks to users.** Map errors to messages that say what to do.
- **Silent fallbacks in configuration.** An unknown provider name should stop the program, not fall back to a default.
- **Trusting the model's knowledge of your business.** It has none, beyond what you put in the context.

## 9. Self-check

1. Why does every call to a model send the whole conversation?
2. What is the difference between `ModelUnavailable` and `ModelError`, and why does the app need both?
3. Why are the adapters' translation functions written as pure functions on dictionaries?
4. A test with the fake model passes. What does that prove, and what does it not prove?
5. Why did the first version of the OpenAI adapter report a timeout as "Cannot reach Ollama"?
6. Where did the live model get "fishing tackle" from?

<details>
<summary>Answers</summary>

1. The model keeps no state between calls. Whatever it should take into account must be in the request.
2. `ModelUnavailable` means the model cannot be reached at all and the user must fix something (a key, a server, a model name); its message says what. `ModelError` means one call failed; the agent can apologise and the user can retry. They lead to different actions.
3. So they can be tested without the SDK or the network, with hand-written provider payloads, quickly and deterministically.
4. It proves the plumbing works: messages flow, types translate, errors are handled. It proves nothing about answer quality.
5. The SDK's timeout exception is a subclass of its connection exception, and the adapter only caught the parent.
6. From nowhere but the shop's name: the model had no facts about the catalogue, so it produced a plausible guess. Tools and retrieval fix that.

</details>

## Key terms

- **Token:** the unit of text a model reads and writes; roughly four characters of English.
- **Context window:** the maximum number of tokens a model can read in one call.
- **Role:** who a message is from: system (developer), user, or assistant (the model).
- **Stop reason:** why the model stopped writing: end of turn, tool use, max tokens, refusal.
- **Usage:** input and output token counts for one call; the basis of cost.
- **Adapter:** a module that translates between your types and one provider's API.
- **Fake model:** an implementation of the model interface with fixed, scripted behaviour, for tests.
- **Temperature:** how much randomness the model uses when choosing each token.

## Sources

- OpenAI, "Tokenizer": https://platform.openai.com/tokenizer
- OpenAI, "Deprecations": https://platform.openai.com/docs/deprecations
- Anthropic, "Model deprecations": https://docs.claude.com/en/docs/about-claude/model-deprecations
- OpenAI status page, "API, ChatGPT & Sora Facing Issues" (11 December 2024) with post-mortem: https://status.openai.com/incidents/ctrsv3lwd797
- Anthropic, Messages API reference: https://docs.claude.com/en/api/messages
- OpenAI, Chat Completions API reference: https://platform.openai.com/docs/api-reference/chat
- Ollama, OpenAI compatibility: https://docs.ollama.com/api/openai-compatibility
- The Twelve-Factor App, "Config": https://12factor.net/config
