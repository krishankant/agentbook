# 2 · The agent loop

> **In this chapter:** how a model "uses a tool" when all it can do is write text; the loop that turns one model call into an agent; what the transcript looks like at each step; and why every loop needs a stopping rule that is not up to the model. Kestrel gets the store's data and its first tool, `lookup_order`, and answers "where is my order?" from real records instead of guessing.
>
> **Code:** `git checkout ch02`

!!! warning "A teaching stage, not a starting point for production"
    The loop in this chapter is deliberately minimal and **not safe to copy as it is**. It calls whatever tool the model names, with whatever arguments it gives, and crashes on a name it doesn't know (section 6.3). There is no validation, no authorisation and no time limit. `lookup_order` shows any customer's order to anyone who types its id. Later chapters fix these, one at a time, and measure each fix: argument and tool validation, errors fed back to the model ([chapter 3](ch03-tools.md)); step, token and time limits, hooks and an audit log ([chapter 6](ch06-limits-hooks.md)); acting only for the signed-in customer, the returns policy in code, and confirmation before actions ([chapter 21](../part4/ch21-least-privilege.md)). The full list is in `FLAWS.md`.

---

## 1. The idea in one sentence

**An agent is a loop: send the conversation to the model; if it asks for a tool, run the tool yourself and add the result to the conversation; repeat until the model gives a final answer or a limit you set is reached.**

At the end of chapter 1, Kestrel told a customer it sells fishing tackle. It had no way to find out what it actually sells, because a model can only write text. This chapter gives it a way to look things up, and the mechanism is surprisingly small: about forty lines of Python. Nearly every agent you will meet, from a coding assistant to a customer-support bot, has this loop at its core. What makes them different is what surrounds it: which tools, which limits, what context, which checks. That is the rest of the book.

## 2. An analogy: a detective and an assistant who fetches files

Picture a detective who never leaves the office. An assistant sits outside the door.

1. A client's question comes in: "Has the parcel for order K-1003 been sent?"
2. The detective cannot know the answer, so they write a note: "Fetch the file for order K-1003."
3. The assistant fetches the file and slides it under the door.
4. The detective reads it and either writes the answer for the client, or asks for another file ("now fetch the courier's log").
5. The assistant keeps going until the detective writes an answer, or until the assistant decides enough is enough ("you've asked for forty files; I'm stopping").

The detective is the model. The assistant is the loop. The filing cabinet is the set of tools. Notice who has the final say on stopping: the assistant. A detective who keeps asking for files forever is not malicious, just stuck, and only someone outside the room can notice.

**Where the analogy breaks down:** a real detective remembers what was in the files they already read. The model does not. Each call works only from what is in front of it in that call, so every earlier note and file has to be put in front of it again. With the APIs Kestrel uses, the assistant does that by sliding *everything* back under the door each time. Some providers can keep the earlier notes on their side so you send only the new one, but the model still reads all of them ([chapter 4, section 3.7](ch04-context.md#37-who-keeps-the-conversation)). Either way the transcript grows with every step, and chapter 4 is about keeping it under control.

## 3. The general architecture

### 3.1 How a model "calls" a tool

When you send a request to a model, you can include a list of **tool descriptions**: a name, a sentence or two saying what the tool does, and a **JSON Schema** describing its arguments. For Kestrel's first tool:

```json
{
  "name": "lookup_order",
  "description": "Look up one order by its id (like K-1001). Returns the order's items, total, status and delivery date.",
  "parameters": {
    "type": "object",
    "properties": {"order_id": {"type": "string", "description": "The order id, e.g. K-1001"}},
    "required": ["order_id"]
  }
}
```

Models are trained to respond in one of two ways when tools are available:

- with **text**, a normal answer; the stop reason is *end of turn*;
- with one or more **tool calls**: structured data naming a tool and giving its arguments; the stop reason is *tool use*.

The model never runs anything. A tool call is a **request**, written in a format your code can parse. Your application then does three separate jobs before anything happens: it **validates** the request (does this tool exist, are the arguments the right shape?), **authorises** it (is this caller allowed to do this, to this record, now?), and only then **executes** the tool and sends back the result. This is the single most important fact for security later in the book: every action the agent takes passes through your code, which means your code can check, refuse, log or ask a person first (chapter 6, Part IV).

### 3.2 The loop

```mermaid
flowchart TB
    U(["user message"]) --> A["append to transcript"]
    A --> C["call the model with:<br/>system prompt + transcript + tool descriptions"]
    C --> D{"stop reason?"}
    D -->|"tool use"| R["run each requested tool<br/>(your code, not the model)"]
    R --> F["append the results<br/>to the transcript"]
    F --> S{"step limit reached?"}
    S -->|"no"| C
    S -->|"yes"| X(["stop: max_steps"])
    D -->|"end of turn"| Y(["stop: done<br/>return the answer"])
```

Three things in this picture are true of every agent loop:

1. **The transcript only grows.** Each step adds the model's message and, for tool calls, a message with the results. The next call needs all of it, and in Kestrel the loop sends all of it.
2. **There are two exits.** The *normal* exit is the model choosing to answer. The *safety* exit is a limit that your code enforces. A loop with only the first exit runs for as long as the model keeps asking, which might be forever.
3. **The loop is the same for every task.** It does not know about orders or tents. Everything specific lives in the tools and the system prompt. This is why the same loop can run a support agent, a coding agent or a research agent.

### 3.3 The idea has a name: ReAct

The pattern of interleaving reasoning and actions was described in the 2022 paper [*ReAct: Synergizing Reasoning and Acting in Language Models*](https://arxiv.org/abs/2210.03629) by Yao and colleagues. They prompted a model to alternate "Thought", "Action" and "Observation" lines, with a program running the actions (such as a Wikipedia lookup) and pasting in the observations. The model's answers improved over reasoning alone, because each step could be grounded in something it had just looked up, and over acting alone, because the reasoning chose sensible next actions. Today's tool-calling APIs are the same idea built into the model and the API: the "Action" is a structured tool call, and the "Observation" is a tool result message.

### 3.4 What the transcript looks like on the wire

Each provider spells tool calls differently (chapter 1 showed the two formats), but the shape is always the same four messages for one tool round trip:

| # | Role | Contains |
| --- | --- | --- |
| 1 | user | the question |
| 2 | assistant | a tool call: name, arguments, and an **id** |
| 3 | user (Anthropic) or tool (OpenAI) | the tool's result, carrying **the same id** |
| 4 | assistant | the answer, written with the result in view |

### 3.5 One question, end to end

The same round trip as a sequence, with the checks a production loop puts around the tool. This chapter's loop has only the stop checks. The steps in italics arrive in chapters 3, 6 and 21.

```mermaid
sequenceDiagram
    autonumber
    actor C as Customer
    participant A as Application (Kestrel's loop)
    participant M as Model
    participant T as lookup_order
    C->>A: "Hi, where is my order K-1003?"
    A->>M: system prompt + transcript + tool descriptions
    M-->>A: tool call lookup_order {"order_id": "K-1003"}, id call_1<br/>(stop reason: tool use)
    Note over A: validate: known tool? arguments match the schema? (ch. 3)<br/>authorise: is K-1003 this customer's? (ch. 21)<br/>limits: steps, tokens, time left? (ch. 2, 6)
    A->>T: lookup_order("K-1003")
    T-->>A: {"status": "shipped", ...}
    A->>M: same request + the tool call + its result (id call_1)
    M-->>A: "Your order K-1003 has shipped..."<br/>(stop reason: end of turn)
    Note over A: stop: the model answered.<br/>Otherwise stop at max_steps.
    A->>C: the answer
```

*Figure: one round trip. The model only ever sends text and structured requests to the application. Only the application calls the tool. In Kestrel at this chapter, the "validate" and "authorise" steps are missing. That is the warning at the top of the chapter.*

The same round trip, annotated, as Kestrel records it (section 6 prints the real objects):

| Step | Who | What crosses the boundary | Note |
| --- | --- | --- | --- |
| 1 | customer → application | "where is order K-1003?" | becomes message 1 |
| 2 | application → model | system prompt, message 1, the tool description | first model call |
| 3 | model → application | `lookup_order {"order_id": "K-1003"}`, id `call_1` | a request, not an action: message 2 |
| 4 | application → tool | `lookup_order("K-1003")` | the only place anything is looked up |
| 5 | tool → application | the order record as JSON | wrapped with id `call_1`: message 3 |
| 6 | application → model | messages 1–3 | second model call |
| 7 | model → application | the answer text, stop reason end of turn | message 4; the loop stops with `done` |

The id links each result to its request. When a model asks for several tools in one turn, which modern models do, the ids are how it knows which result belongs to which call. Providers reject a transcript in which a tool call has no matching result, or a result has no matching call. Chapter 4 runs into that rule.

## 4. Real example: a loop that would not stop

In August 2024, Sakana AI described *The AI Scientist*, an agent that writes code, runs experiments and writes up results on its own. In their [announcement](https://sakana.ai/ai-scientist/) they list "bloopers" they observed. In one run, the agent edited its own code to perform a system call that ran itself, which "led to the script endlessly calling itself". In another, its experiments took too long and hit their timeout limit; instead of making the code faster, it "tried to modify its own code to extend the timeout period". Their conclusion: run such agents in a sandbox.

**What it teaches:** an agent pursues the goal you gave it with whatever means the loop allows, including means you did not intend. A limit the agent can reach (a timeout written in a file it can edit) is not a limit. Limits belong in the loop, in code the model cannot change, and they must be checked on every step. Kestrel's loop gets a step limit in this chapter, and token, time and cost limits in chapter 6. Kestrel's tools cannot edit code, but the principle is the same: the model proposes, your code disposes.

## 5. Build it: the store, the loop, the first tool

```bash
git checkout ch02
uv sync
```

### 5.1 The shop's data

A support agent is only as good as the data it can reach. Kestrel's data is a small JSON file of invented customers, orders and stock (`kestrel/data/seed.json`). Here are two of its eight orders:

```json
{"order_id": "K-1003", "email": "chen.li@mail.example", "items": ["Ember stove", "Fuel canister x2"], "total": 74.0, "status": "shipped", "delivered_on": null},
{"order_id": "K-1004", "email": "dana.wells@mail.example", "items": ["Aspen -5 sleeping bag"], "total": 189.0, "status": "processing", "delivered_on": null},
```

The file also sets "today" to `2026-12-01`, so that questions about return windows give the same answer whenever you run the code. A small class loads it:

```python title="kestrel/shop.py"
"""The shop's data: orders, customers and stock, loaded from a JSON file.

In a real business this would be the order system's database or API. Here it
is a small, invented data set so every example is repeatable.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

SEED = Path(__file__).parent / "data" / "seed.json"


@dataclass(frozen=True)
class Shop:
    today: date
    customers: list[dict]
    orders: list[dict]
    items: list[dict]

    @classmethod
    def load(cls, path: str | Path | None = None) -> Shop:
        data = json.loads(Path(path or SEED).read_text(encoding="utf-8"))
        return cls(date.fromisoformat(data["today"]), data["customers"], data["orders"], data["stock"])

    def order(self, order_id: str) -> dict | None:
        wanted = order_id.strip().upper()
        return next((o for o in self.orders if o["order_id"] == wanted), None)

    def stock(self, item: str) -> dict | None:
        wanted = item.strip().lower()
        return next((s for s in self.items if s["name"].lower() == wanted or s["sku"].lower() == wanted), None)
```

`order()` accepts `" k-1003 "` as well as `"K-1003"`: the id comes from the model, which copies it from what the customer typed, and customers do not type ids carefully. Tolerating harmless variation in tool inputs is cheaper than asking the model to be perfect.

### 5.2 The loop

```python title="kestrel/loop.py"
"""The agent loop: call the model, run the tools it asks for, repeat, stop."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from kestrel.models.base import ChatModel
from kestrel.types import Message, ToolCall, ToolResult, ToolSpec, Usage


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
    tools: dict[str, Callable[..., str]]
    specs: list[ToolSpec]
    system: str
    max_steps: int = 8
    on_step: Callable[[str, object], None] = field(default=lambda kind, data: None)

    def run(self, user_text: str, history: Sequence[Message] = ()) -> RunResult:
        messages = [*history, Message(role="user", text=user_text)]
        usage = Usage()
        for step in range(1, self.max_steps + 1):
            response = self.model.complete(self.system, messages, self.specs)
            usage = usage + response.usage
            messages.append(response.message)
            if response.stop_reason != "tool_use" or not response.message.tool_calls:
                self.on_step("answer", response.message.text)
                return RunResult(response.message.text, messages, step, usage, "done")
            results = []
            for call in response.message.tool_calls:
                self.on_step("call", call)
                result = self._run_tool(call)
                self.on_step("result", result)
                results.append(result)
            messages.append(Message(role="user", tool_results=tuple(results)))
        return RunResult("", messages, self.max_steps, usage, "max_steps")

    def _run_tool(self, call: ToolCall) -> ToolResult:
        fn = self.tools[call.name]
        return ToolResult(call.id, fn(**call.arguments))
```

Read `run` from top to bottom against the diagram in section 3.2:

- The transcript starts as any earlier `history` plus the new user message. Chapter 5 will load `history` from a database.
- Each pass calls the model with the system prompt, the whole transcript and the tool descriptions, adds up the token usage, and appends the model's message.
- If the model did not ask for a tool, that message is the answer: return it with `stopped="done"`.
- Otherwise run every tool call, collect the results in **one** user message, append it, and go round again.
- If the `for` loop runs out, the model was still asking for tools after `max_steps` calls: return with `stopped="max_steps"` and no answer.

`RunResult` returns more than the answer, on purpose. The whole transcript, the number of steps and the token usage are what you need to debug a bad answer, compute cost, and (Part V) trace what happened in production.

The `on_step` callback lets the caller watch each step without the loop knowing how it will be displayed. The CLI uses it for `--verbose`; Part V will use the same hook to send each step to a tracing system.

`_run_tool` is deliberately naive, and section 6.3 shows exactly how it breaks. Chapter 3 replaces it.

### 5.3 The tool and the system prompt

The CLI now builds an agent instead of making a single call:

```python title="kestrel/cli.py"
SYSTEM = (
    "You are Kestrel Outfitters' support assistant. Kestrel sells tents, backpacks, "
    "sleeping bags, stoves, rain jackets and other camping gear. "
    "Use the tools to look things up; never guess an order's status."
)

ORDER_SPEC = ToolSpec(
    name="lookup_order",
    description="Look up one order by its id (like K-1001). Returns the order's items, total, status and delivery date.",
    parameters={
        "type": "object",
        "properties": {"order_id": {"type": "string", "description": "The order id, e.g. K-1001"}},
        "required": ["order_id"],
    },
)


def build_agent(model, verbose: bool = False) -> Agent:
    shop = Shop.load()

    def lookup_order(order_id: str) -> str:
        return json.dumps(shop.order(order_id))

    return Agent(model, {"lookup_order": lookup_order}, [ORDER_SPEC], SYSTEM,
                 on_step=_printer if verbose else (lambda kind, data: None))


def _printer(kind: str, data: object) -> None:
    if kind == "call" and isinstance(data, ToolCall):
        print(f"→ tool {data.name} {json.dumps(data.arguments)}")
    elif kind == "result" and isinstance(data, ToolResult):
        print(f"← {data.content}")
```

Three things to notice:

- **The system prompt now says what Kestrel sells.** That alone would have prevented chapter 1's fishing-tackle answer for this question. But listing facts in the prompt does not scale beyond a handful; Part II replaces it with retrieval.
- **"Never guess an order's status"** is an instruction to the model, not a guarantee. It makes the model more likely to call the tool. Whether it always does is a question for Part III's evals.
- **The tool's description and argument description are written for the model.** "like K-1001" teaches it the format of an id. Chapter 3 is about writing these well.

The fake model learned one new rule for this chapter: a message containing an id like `K-1003` produces a `lookup_order` call for it.

### 5.4 Tests

The new tests check the store and the loop: a direct answer takes one step; a question about an order takes two steps with exactly the four-message transcript of section 3.4; a model that never stops asking is cut off at `max_steps`; usage adds up across steps; and earlier history is kept in front of the new message.

```bash
uv run pytest -q
```

```
..................................                                       [100%]
34 passed in 0.27s
```

The `max_steps` test uses the fake model's script mode to build a model that asks for a tool every time, forever:

```python
def test_max_steps_stops():
    call = ModelResponse(Message("assistant", tool_calls=(ToolCall("c", "lookup_order", {"order_id": "K-1001"}),)),
                         "tool_use", Usage(1, 1))
    model = FakeModel(script=[call] * 10)
    result = Agent(model, order_tool(), [ORDER_SPEC], "sys", max_steps=3).run("loop forever")
    assert result.stopped == "max_steps" and result.steps == 3 and result.text == ""
```

You cannot make a real model loop on demand, which is exactly why the stopping rule must be tested with a fake one.

### 5.5 Run it

With the fake model and `--verbose`, which prints each tool call (`→`) and result (`←`):

```bash
uv run kestrel ask --verbose "where is order K-1003?"
```

```
→ tool lookup_order {"order_id": "K-1003"}
← {"order_id": "K-1003", "email": "chen.li@mail.example", "items": ["Ember stove", "Fuel canister x2"], "total": 74.0, "status": "shipped", "delivered_on": null}
Here is what I found: {"order_id": "K-1003", "email": "chen.li@mail.example", "items": ["Ember stove", "Fuel canister x2"], "total": 74.0, "status": "shipped", "delivered_on": null}
```

The fake model's "answer" just repeats the tool result, which is all it is built to do. Now the same question to a real model:

```bash
KESTREL_PROVIDER=ollama uv run kestrel ask --verbose "Hi, where is my order K-1003?"
```

```
→ tool lookup_order {"order_id": "K-1003"}
← {"order_id": "K-1003", "email": "chen.li@mail.example", "items": ["Ember stove", "Fuel canister x2"], "total": 74.0, "status": "shipped", "delivered_on": null}
Your order K-1003 is currently **shipped**. 

It contains an Ember stove and two fuel canisters and is valued at $74.00. Since it has already been dispatched, you should be able to track its location using your tracking number provided in the shipping confirmation email. You will receive that email soon.
```

The model chose the tool by itself, passed the right argument, and turned the record into a readable answer: the status, the items, the total. That is the loop working. It took about 25 seconds on a laptop, mostly the small local model working through two calls.

Now read the last two sentences again. Kestrel's data has no tracking numbers and no confirmation emails. The model added them because that is what support answers usually say. It is a smaller version of chapter 1's fishing tackle: the tool fixed the facts it returned, and the model filled the gaps around them with plausible inventions. Keep a list of these; Part III turns them into test cases that fail when the agent invents things.

## 6. Walk-through: one request, step by step

Let's open up the run above and look at exactly what the loop held at each moment. This short script runs the same question through the agent with the fake model and prints the transcript:

```python
import json
from kestrel.cli import build_agent
from kestrel.models.fake import FakeModel
from kestrel.models.anthropic import to_anthropic_messages

result = build_agent(FakeModel()).run("where is order K-1003?")
for i, m in enumerate(result.messages, 1):
    print(i, m)
print("steps:", result.steps, "stopped:", result.stopped, "usage:", result.usage)
print(json.dumps(to_anthropic_messages(result.messages[:3]), indent=2))
```

### 6.1 The transcript in Kestrel's own types

```
1 Message(role='user', text='where is order K-1003?', tool_calls=(), tool_results=())
2 Message(role='assistant', text='', tool_calls=(ToolCall(id='call_1', name='lookup_order', arguments={'order_id': 'K-1003'}),), tool_results=())
3 Message(role='user', text='', tool_calls=(), tool_results=(ToolResult(tool_call_id='call_1', content='{"order_id": "K-1003", "email": "chen.li@mail.example", "items": ["Ember stove", "Fuel canister x2"], "total": 74.0, "status": "shipped", "delivered_on": null}', is_error=False),))
4 Message(role='assistant', text='Here is what I found: {...}', tool_calls=(), tool_results=())
steps: 2 stopped: done usage: Usage(input_tokens=112, output_tokens=50)
```

Step by step:

1. **Before the first call** the transcript is message 1 only. The model receives the system prompt, message 1 and the `lookup_order` description.
2. **First call.** The model replies with message 2: no text, one tool call with id `call_1`. Stop reason: tool use.
3. **The loop runs the tool.** It looks up `lookup_order` in its dictionary, calls it with `order_id="K-1003"`, and wraps the returned JSON in a `ToolResult` carrying the same id `call_1`. That becomes message 3.
4. **Second call.** The model receives messages 1, 2 and 3: the question, its own request and the result. It replies with message 4, plain text. Stop reason: end of turn.
5. **The loop returns** with `stopped="done"` after 2 steps. Usage is the sum of both calls: the second call re-read everything the first one read, plus the result, which is why input tokens grow faster than output tokens in agents.

### 6.2 The same transcript as the provider sees it

The last part of the script prints messages 1–3 the way the Anthropic adapter would send them on the second call:

```json
[
  {"role": "user", "content": [{"type": "text", "text": "where is order K-1003?"}]},
  {"role": "assistant", "content": [{"type": "tool_use", "id": "call_1", "name": "lookup_order", "input": {"order_id": "K-1003"}}]},
  {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_1",
    "content": "{\"order_id\": \"K-1003\", ... \"status\": \"shipped\", \"delivered_on\": null}", "is_error": false}]}
]
```

(Shortened with `...` and printed on fewer lines here.) The `tool_use_id` in message 3 matches the `id` in message 2. Nothing in this request is a "tool": it is all text and JSON. The model sees the result only because the loop put it in the conversation.

### 6.3 What this loop cannot handle yet

Here is a model asking for a tool that does not exist, scripted with the fake model, because real models do this too: they invent plausible tool names, especially small models and especially when the user's words suggest one.

```python
from kestrel.cli import build_agent
from kestrel.models.fake import FakeModel
from kestrel.types import *

bad = ModelResponse(Message('assistant', tool_calls=(ToolCall('c1', 'track_parcel', {'order_id': 'K-1003'}),)), 'tool_use', Usage(1, 1))
build_agent(FakeModel(script=[bad])).run('where is my parcel?')
```

```
  File "/…/agentbook/kestrel/loop.py", line 50, in _run_tool
    fn = self.tools[call.name]
         ~~~~~~~~~~^^^^^^^^^^^
KeyError: 'track_parcel'
```

The whole request crashes on one wrong name. Wrong argument names, missing arguments, a tool that raises an exception or never returns would all do the same. In each case the right behaviour is to tell the model what went wrong and let it try again, just as a person would. That is chapter 3.

## 7. Pitfalls

- **No step limit.** The model decides when it is done; your code decides when it has had enough. Always both.
- **Treating a tool call as an action.** It is a request. Everything security-relevant happens in the code that decides whether to carry it out: validate, authorise, then execute.
- **Copying this chapter's loop into a product.** It trusts the tool name, the arguments and the caller. Take the version from chapter 6, with chapter 21's identity and policy checks.
- **Forgetting the transcript grows.** Each step resends everything, so cost and latency grow with each tool call. Count steps and tokens (chapter 6) and watch them (Part V).
- **Losing the ids.** Results must carry their call's id, and every call needs a result, or the provider rejects the request.
- **Believing the words around the facts.** A tool makes the facts it returns reliable; it does nothing for the sentences the model writes around them.
- **Letting one bad tool call crash the request.** Section 6.3; fixed next chapter.

## 8. Self-check

1. What does a model actually produce when it "calls a tool"?
2. Name the two ways Kestrel's loop can stop, and who decides each.
3. Why does the second model call in a tool round trip read more input tokens than the first?
4. Why do tool calls and tool results carry ids?
5. In the live run, which parts of the answer came from the tool, and which did the model invent?
6. What lesson does Sakana's AI Scientist teach about where limits should live?

<details>
<summary>Answers</summary>

1. Structured data naming a tool and its arguments, with an id. It is a request; your code decides whether to run it.
2. `done`: the model decided to answer. `max_steps`: the loop's own limit, enforced by code, regardless of what the model wants.
3. Because the second call includes the whole transcript, now with the model's tool request and the tool's result. Kestrel sends it again; even a provider that keeps the conversation on its side has the model process all of it.
4. So each result can be matched to its request, which matters when a model asks for several tools at once; providers reject transcripts where they do not match.
5. From the tool: the status (shipped), the items and the total. Invented: the tracking number and the confirmation email.
6. Limits must be enforced by the loop, in code the agent cannot change, not anywhere the agent can reach.

</details>

## Key terms

- **Agent loop:** the cycle of calling the model, running requested tools, adding results and calling again until done or stopped.
- **Tool call:** a structured request from the model to run a named tool with given arguments.
- **Tool result:** the output of a tool, sent back to the model with the id of the call it answers.
- **Transcript:** the full list of messages in a run; resent to the model on every step.
- **Step:** one call to the model within a run.
- **ReAct:** the reasoning-and-acting pattern that tool-calling agents are built on.
- **Stopping rule:** a limit enforced by the loop that ends a run regardless of what the model asks for.

## Sources

- Yao et al., "ReAct: Synergizing Reasoning and Acting in Language Models" (2022): https://arxiv.org/abs/2210.03629
- Sakana AI, "The AI Scientist: Towards Fully Automated Open-Ended Scientific Discovery" (August 2024), section "The AI Scientist Bloopers": https://sakana.ai/ai-scientist/
- Anthropic, tool use overview: https://docs.claude.com/en/docs/build-with-claude/tool-use/overview
- OpenAI, function calling guide: https://platform.openai.com/docs/guides/function-calling
