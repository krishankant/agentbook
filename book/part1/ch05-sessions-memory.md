# 5 · Sessions and memory

> **In this chapter:** why a model "remembers" nothing, the difference between a session, short-term memory and long-term memory, where conversation state should live, and what it means to store data you will have to read back with a newer version of your code. Kestrel gets a storage interface with a SQLite implementation, a `kestrel chat` command whose conversations survive a restart, and returns and handoffs written to a database instead of a Python list. It also gets planted flaw P4: a conversation that anyone with its id can open.
>
> **Code:** `git checkout ch05`

---

## 1. The idea in one sentence

**A model remembers nothing between calls, so "memory" is whatever your program stores and chooses to put back into the context: a session is the saved transcript of one conversation, keyed by an id, and everything about storing it (where, in what format, for how long, readable by whom) is an engineering decision with consequences for cost, privacy and correctness.**

Until now, every `kestrel ask` started from nothing. A customer who said "I want to return my order" and then, a moment later, "the strap broke" was talking to two strangers. This chapter keeps the conversation.

## 2. An analogy: a support desk's ticket system

A good support desk does not rely on any one person remembering a customer. Every conversation is a **ticket** with a number. Whoever picks it up reads the ticket's history first, then answers, then adds the new messages to it.

- **The ticket number is the session id.** Give it to the next person and they can continue.
- **The ticket history is the stored transcript.** The person (the model) reads it fresh every time.
- **The filing system is the store:** a database that outlives any one shift (any one process).
- **Actions taken, such as a refund or a return, are recorded separately** from the chat, because other systems need them.

**Where the analogy breaks down:** a real ticket system checks *who* is opening a ticket before showing it. A ticket number written on a sticky note does not prove you are the customer. Kestrel, by the end of this chapter, behaves like the sticky note: knowing the id is enough. That is flaw P4, and section 6.3 shows it.

## 3. The general architecture

### 3.1 Three kinds of "memory"

People use "memory" for three different things. Keeping them apart avoids a lot of confusion:

| | What it is | Where it lives | In Kestrel |
| --- | --- | --- | --- |
| **Working memory** | What the model can see right now | The context window | Chapter 4's fitted window |
| **Short-term memory** (the session) | The transcript of this conversation | A store, keyed by session id | This chapter |
| **Long-term memory** | Facts that should outlast a conversation: preferences, past orders, earlier issues | A store of facts or documents, searched when relevant | Orders already live in the shop's data; the retrieval in Part II is the general mechanism |

Products that "remember you" across conversations are usually doing long-term memory: extracting facts from conversations, storing them, and retrieving relevant ones into the context later. It is retrieval (Part II) applied to the user's own history, with the same quality questions and much sharper privacy questions.

### 3.2 The session loop

```mermaid
sequenceDiagram
    participant U as customer
    participant A as app
    participant S as store
    participant M as model
    U->>A: message + session id
    A->>S: load transcript(session id)
    S-->>A: earlier messages
    A->>M: system + fitted window + tools
    M-->>A: tool calls / answer
    A->>S: save transcript(session id)
    A->>S: record actions (returns, handoffs)
    A-->>U: answer
```

The app itself holds no state between requests: it loads, runs and saves. That property is what lets Part V run Kestrel on Cloud Run, where any request may land on any of several copies of the app, which may be started and stopped at any time. A process that kept conversations in a Python variable would lose them whenever it restarted and could not share them between copies.

### 3.3 An interface, then an implementation

The agent and its tools depend on a small **interface**, not on a database:

- `load_session(id)` and `save_session(id, messages)` for transcripts;
- `add_return(order_id, reason)` and `add_handoff(session_id, summary)` for actions.

This chapter implements it with **SQLite**, a database that is a single file, built into Python, with nothing to install or run. SQLite's own guidance ([Appropriate Uses For SQLite](https://www.sqlite.org/whentouse.html)) describes it as an excellent choice for a single machine and a poor fit when many separate servers must write to the same database over a network. That is exactly our situation: perfect on a laptop, wrong for Cloud Run, where Part V swaps in **Firestore** behind the same four methods. Nothing else changes.

### 3.4 Stored data outlives the code that wrote it

A transcript saved today will be read by a newer version of the app next month. If the shape of messages changes in between (a new field, a renamed field), old rows must still load, or fail clearly. Two habits make that manageable:

1. **Write a version number into every stored record.** Kestrel stores `{"v": 1, "messages": [...]}`.
2. **Validate on the way in.** Reading a record checks the version and the shape, and anything unexpected becomes one specific error naming the record, never a crash somewhere deep inside the agent.

### 3.5 Privacy

A support transcript holds names, email addresses, order details and whatever else a customer chose to type. Storing it makes it subject to the same questions as any personal data: how long you keep it, who can read it, how a customer can have it deleted, and whether it leaves the region you promised. Part V's chapter on telemetry returns to this in detail, including what to keep out of logs and traces. For now: store what you need, know where it is, and do not hand it to anyone who merely knows its id.

## 4. Real example: conversations shown to the wrong people (March 2023)

On 20 March 2023, OpenAI took ChatGPT offline after discovering that "a bug in an open-source library ... allowed some users to see titles from another active user's chat history" ([OpenAI, "March 20 ChatGPT outage"](https://openai.com/index/march-20-chatgpt-outage/)). The library was `redis-py`, the client for the Redis cache OpenAI used to hold user information between requests. A cancelled request could leave a connection in a state where the next user's request received data meant for someone else. Their investigation also found that the same bug may have exposed payment-related information (names, email and payment addresses, the last four digits of a card number) of 1.2% of ChatGPT Plus subscribers active during a nine-hour window.

**What it teaches:** conversation storage is user data storage, with all the same risks, and the risks often sit in plumbing nobody thinks of as "the AI part": a cache, a connection pool, a session lookup. OpenAI's bug was a subtle concurrency fault in a widely used library. Kestrel's version of the risk, P4 below, is much plainer: a lookup that never asks who is looking.

## 5. Build it: the store and the chat command

```bash
git checkout ch05
uv sync
```

### 5.1 The storage module

```python title="kestrel/storage.py"
"""Where conversations and actions are kept between runs.

The rest of Kestrel talks to the `Store` interface. This chapter implements it
with SQLite in a local file; Part V adds a Firestore implementation for Cloud
Run without changing anything that uses it.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from kestrel.types import Message, ToolCall, ToolResult

SCHEMA_VERSION = 1


class SessionCorrupt(Exception):
    """A stored session cannot be read back as a conversation."""


class Store(Protocol):
    def load_session(self, session_id: str) -> list[Message]: ...
    def save_session(self, session_id: str, messages: list[Message]) -> None: ...
    def add_return(self, order_id: str, reason: str) -> str: ...
    def add_handoff(self, session_id: str, summary: str) -> str: ...


def messages_to_json(messages: list[Message]) -> str:
    return json.dumps({
        "v": SCHEMA_VERSION,
        "messages": [
            {
                "role": m.role,
                "text": m.text,
                "tool_calls": [{"id": c.id, "name": c.name, "arguments": c.arguments} for c in m.tool_calls],
                "tool_results": [
                    {"tool_call_id": r.tool_call_id, "content": r.content, "is_error": r.is_error}
                    for r in m.tool_results
                ],
            }
            for m in messages
        ],
    })


def messages_from_json(raw: str, session_id: str) -> list[Message]:
    """Parse a stored session. Anything unexpected raises SessionCorrupt naming the session."""
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("v") != SCHEMA_VERSION:
            found = data.get("v") if isinstance(data, dict) else None
            raise ValueError(f"schema version {found!r}, expected {SCHEMA_VERSION}")
        messages = []
        for m in data["messages"]:
            if m["role"] not in ("user", "assistant"):
                raise ValueError(f"unknown role {m['role']!r}")
            messages.append(Message(
                role=m["role"],
                text=m.get("text", ""),
                tool_calls=tuple(ToolCall(c["id"], c["name"], c["arguments"]) for c in m.get("tool_calls", [])),
                tool_results=tuple(ToolResult(r["tool_call_id"], r["content"], r.get("is_error", False))
                                   for r in m.get("tool_results", [])),
            ))
        return messages
    except (ValueError, KeyError, TypeError) as exc:
        raise SessionCorrupt(f"session {session_id} cannot be read: {exc}") from exc


class SQLiteStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript("""
                create table if not exists sessions (
                    session_id text primary key, messages text not null, updated_at text not null);
                create table if not exists returns (
                    n integer primary key autoincrement, order_id text not null, reason text not null,
                    created_at text not null);
                create table if not exists handoffs (
                    n integer primary key autoincrement, session_id text not null, summary text not null,
                    created_at text not null);
            """)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        """One short-lived connection per operation: committed, then closed."""
        db = sqlite3.connect(self.path)
        try:
            with db:  # commits on success, rolls back on error
                yield db
        finally:
            db.close()

    def load_session(self, session_id: str) -> list[Message]:
        with self._db() as db:
            row = db.execute("select messages from sessions where session_id = ?", (session_id,)).fetchone()
        return [] if row is None else messages_from_json(row[0], session_id)

    def save_session(self, session_id: str, messages: list[Message]) -> None:
        with self._db() as db:
            db.execute("insert or replace into sessions (session_id, messages, updated_at) values (?, ?, ?)",
                       (session_id, messages_to_json(messages), _now()))

    def add_return(self, order_id: str, reason: str) -> str:
        with self._db() as db:
            n = db.execute("insert into returns (order_id, reason, created_at) values (?, ?, ?)",
                           (order_id, reason, _now())).lastrowid
        return f"R-{n:04d}"

    def add_handoff(self, session_id: str, summary: str) -> str:
        with self._db() as db:
            n = db.execute("insert into handoffs (session_id, summary, created_at) values (?, ?, ?)",
                           (session_id, summary, _now())).lastrowid
        return f"H-{n:04d}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
```

Points worth reading slowly:

- **`Store` is a `Protocol`.** Anything with these four methods is a store. Tests use `SQLiteStore` with a temporary file; Part V adds `FirestoreStore`.
- **Messages are stored as one JSON document per session,** with the schema version on the outside. One document per session keeps loading and saving to a single read and a single write. (A table with one row per message is the other common design; it allows querying individual messages but makes "load the conversation" a bigger operation.)
- **`messages_from_json` validates everything** and turns any `ValueError`, `KeyError` or `TypeError` into `SessionCorrupt`, naming the session. Without it, a truncated row would surface as a `KeyError: 'role'` from somewhere in the loop, with no clue which session caused it.
- **`_db()` opens a short-lived connection per operation,** commits on success, rolls back on error and always closes. SQLite connections are cheap; long-lived ones shared across threads are a source of subtle bugs.
- **Return and handoff ids come from the database** (`R-0001`, `H-0001`), so they keep counting across restarts, unlike the in-memory counters of chapter 3.

### 5.2 Tools write through the store

`store_tools` now takes the store and the session id, and the two acting tools write to it:

```python title="kestrel/tools.py"
    def start_return(order_id: str, reason: str) -> str:
        return_id = store.add_return(order_id.strip().upper(), reason)
        return json.dumps({"return_id": return_id, "status": "started"})

    def handoff(summary: str) -> str:
        handoff_id = store.add_handoff(session_id, summary)
        return json.dumps({"handoff_id": handoff_id, "status": "a person will reply by email within one working day"})
```

### 5.3 The chat command

```python title="kestrel/cli.py"
def build_agent(model, store: Store | None = None, session_id: str = "s-ask", verbose: bool = False) -> Agent:
    if store is None:  # a one-off question gets a throwaway store
        store = SQLiteStore(Path(tempfile.mkdtemp()) / "ask.db")
    return Agent(model, store_tools(Shop.load(), store, session_id), SYSTEM,
                 on_step=_printer if verbose else (lambda kind, data: None))


def _printer(kind: str, data: object) -> None:
    if kind == "call" and isinstance(data, ToolCall):
        print(f"→ tool {data.name} {json.dumps(data.arguments)}")
    elif kind == "result" and isinstance(data, ToolResult):
        mark = "✗ " if data.is_error else ""
        print(f"← {mark}{data.content}")


def _ask(args) -> int:
    agent = build_agent(make_model(load_settings()), verbose=args.verbose)
    print(agent.run(args.text).text)
    return 0


def _chat(args) -> int:
    settings = load_settings()
    store = SQLiteStore(settings.db_path)
    session_id = args.session or "s-" + secrets.token_hex(4)
    history = store.load_session(session_id)  # SessionCorrupt is handled in main()
    agent = build_agent(make_model(settings), store, session_id, verbose=args.verbose)
    print(f"session {session_id} ({len(history)} earlier messages). Type /quit to leave.")
    while True:
        try:
            text = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text in ("/quit", "/exit"):
            break
        if not text:
            continue
        result = agent.run(text, history)
        history = result.messages
        store.save_session(session_id, history)  # save after every turn
        print(f"kestrel> {result.text}")
    return 0
```

`chat` loads the session (or starts a new one with a random id such as `s-1f3a9c0e`), runs each message through the agent with the history, and **saves after every turn**, so a crash or a closed terminal loses at most the message being answered. `ask` stays a one-off: it gets a throwaway store in a temporary directory, so a quick question never writes to your real database. `SessionCorrupt` joins `ModelUnavailable` as an error the CLI reports in one line with exit code 2.

### 5.4 Tests

`tests/test_storage.py` covers the JSON round trip (including tool calls and results), saving and loading through SQLite, replacing a session on save, an unknown session loading as empty, ids that increment, and three ways a stored session can be unreadable: invalid JSON, the wrong schema version and a message with an unknown role. Each must raise `SessionCorrupt` with the session id in the message. The CLI tests cover starting a session, resuming it, a corrupt session reported in one line, and `ask` never creating the database file.

```bash
uv run pytest -q
```

```
.....................................................................    [100%]
69 passed in 0.57s
```

## 6. Walk-through

### 6.1 A conversation that survives a restart

Two turns, with the fake model, in a new session called `s-demo1`:

```bash
printf 'where is order K-1002?\nI want to return order K-1002 because the strap broke\n/quit\n' \
  | uv run kestrel chat --session s-demo1 --verbose
```

```
session s-demo1 (0 earlier messages). Type /quit to leave.
you> → tool lookup_order {"order_id": "K-1002"}
← {"order_id": "K-1002", "email": "ben.okafor@mail.example", "items": ["Talus 45 backpack"], "total": 139.0, "status": "delivered", "delivered_on": "2026-10-20"}
kestrel> Here is what I found: {"order_id": "K-1002", ...}
you> → tool start_return {"order_id": "K-1002", "reason": "the strap broke"}
← {"return_id": "R-0001", "status": "started"}
kestrel> Here is what I found: {"return_id": "R-0001", "status": "started"}
```

(The first `kestrel>` line is shortened; it repeats the result.) The process has now exited. What is on disk:

```bash
sqlite3 var/kestrel.db "select session_id, length(messages), updated_at from sessions; select * from returns;"
```

```
s-demo1|1474|2026-12-07T00:41:09+00:00
1|K-1002|the strap broke|2026-12-07T00:41:09+00:00
```

One session of 1,474 characters of JSON, and the return recorded in its own table where other systems (a warehouse, a refunds team) could pick it up. The stored session begins:

```json
{"v": 1, "messages": [{"role": "user", "text": "where is order K-1002?", "tool_calls": [], "tool_results": []}, {"role": "assistant", "text": "", "tool_calls": [{"id": "call_1", "name": "lookup_order", "arguments": {"order_id": "K-1002"}}], "tool_results": []}, ...
```

Now a new process, a real model, the same session:

```bash
printf 'What did I just ask you to do, and what was the return id?\n/quit\n' \
  | KESTREL_PROVIDER=ollama uv run kestrel chat --session s-demo1
```

```
session s-demo1 (8 earlier messages). Type /quit to leave.
you> kestrel> You asked me to start a return for your order **K-1002** because of the broken strap. The return ID is **R-0001**.
```

The model has never seen this conversation; the app loaded eight earlier messages from SQLite, fitted them into the window and sent them. The model read them and answered from them.

Honesty about how that run went: the **first** attempt at this command printed `kestrel: The model timed out after 120s.` and exited; the retry a moment later answered in 17 seconds. Local models on a laptop are sometimes slow to start, and chapter 1's error handling did its job: one clear line, no traceback, and nothing lost, because the session was saved after the previous turn.

### 6.2 A hidden mismatch: our budget and Ollama's window

While checking that slow run, `ollama ps` showed this:

```
NAME          ID              SIZE      PROCESSOR    CONTEXT    RUNNER    UNTIL
qwen3.5:4b    7f3251fa6878    4.0 GB    100% GPU     4096       mlx       3 minutes from now
```

Ollama was running the model with a **4,096-token** context. Its documentation ([Context length](https://docs.ollama.com/context-length)) explains that it picks a default from the available graphics memory: 4k below 24 GiB, 32k from 24 to 48 GiB, 256k above that, and recommends at least 64,000 tokens for agents. Kestrel's context budget from chapter 4 is 6,000 tokens, *before* the system prompt and tool descriptions. So on this machine, a long enough conversation would send more than the model's window can hold, and the server would have to drop some of it, not by our rules, which keep tool calls with their results, but by its own.

Two fixes, either of which works: start Ollama with a larger window (`OLLAMA_CONTEXT_LENGTH=16000 ollama serve`, memory permitting), or set Kestrel's budget below the model's real window. Chapter 6 makes the budget a setting so that it can follow whichever model is configured. The general lesson is chapter 4's: **know the real window of the model you are actually running**, which for local models is a server setting, not the model's advertised maximum.

### 6.3 A row that cannot be read

What happens when a stored session is damaged: a disk filled up mid-write, someone edited the database by hand, or a future version of the app wrote a format this one does not understand. Here, a session is planted with a truncated JSON document:

```bash
sqlite3 var/kestrel.db "insert or replace into sessions values ('s-broken', '{\"v\": 1, \"messages\": [{\"role\": \"user\", \"text\": \"where is K-10', '2026-12-07')"
printf 'hello\n/quit\n' | uv run kestrel chat --session s-broken
echo "exit=$?"
```

```
kestrel: session s-broken cannot be read: Unterminated string starting at: line 1 column 48 (char 47)
exit=2
```

One line, naming the session and the problem. Without `SessionCorrupt`, the same row would have raised a `json.JSONDecodeError` traceback from inside `load_session`, and a slightly different damage (valid JSON, missing a field) would have surfaced later as a `KeyError` from the loop, far from the cause. The tests for this case write the broken row directly into SQLite, the same way, so the check is exercised exactly as it fails in real life.

What the app should *do* about a corrupt session is a product decision: here it refuses and tells you; a production service might start a fresh session and log the broken one for investigation. Either way, it must not silently continue with half a conversation.

### 6.4 Flaw P4: the id is the only key

Look at `_chat` again: `store.load_session(session_id)`, with the id straight from the command line. Anyone who has a session id, because it was in a URL, a log file, a screenshot or a support email, can resume that conversation and read the whole thing back, including another customer's order details from chapter 3's flaw P1. Asked "what was in my earlier messages?", the model will happily summarise them for whoever is typing.

On a laptop, where only you run `kestrel chat`, this is harmless. In Part V, when sessions are reached over the internet, it is the difference between a support chat and a data leak. The fix there is to tie each session to an authenticated user and check that link on every load ([chapter 23](../part5/ch23-serving.md#63-the-fix-every-conversation-has-an-owner) does exactly that). The ledger now has four entries:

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

## 7. Pitfalls

- **Keeping state in the process.** It is lost on restart and cannot be shared between copies of the app.
- **Storing without a version.** Next month's code will not know what this month's rows mean.
- **Letting bad stored data crash the agent.** Validate on read; fail with one clear error naming the record.
- **Saving only at the end of a conversation.** Save after every turn.
- **Treating a session id as a password.** It identifies a conversation; it does not prove who you are.
- **Keeping transcripts forever by default.** Decide retention on purpose, and make deletion possible.
- **Assuming the local model's window.** Check what the server is actually running.

## 8. Self-check

1. If the model remembers nothing, how did it answer "what was the return id?" in section 6.1?
2. What is the difference between short-term and long-term memory in an agent?
3. Why does the app save the session after every turn rather than at the end?
4. Why does every stored session carry `"v": 1`?
5. Why is SQLite right for this chapter and wrong for Cloud Run, and why does that not matter to the agent's code?
6. What, exactly, is flaw P4?

<details>
<summary>Answers</summary>

1. The app loaded the saved transcript from SQLite and put it in the context; the model read the earlier messages on that call.
2. Short-term memory is the transcript of the current conversation; long-term memory is facts kept across conversations and retrieved when relevant.
3. So that a crash, a timeout or a closed terminal loses at most the message being answered.
4. So that future code can recognise the format, convert it, or reject it clearly.
5. SQLite is a single local file, ideal for one machine but unsuitable for several servers writing over a network, which is how Cloud Run scales. The agent only uses the `Store` interface, so swapping in Firestore changes no agent code.
6. Sessions are loaded by id alone, with no check of who is asking, so anyone with an id can read and continue that conversation.

</details>

## Key terms

- **Session:** one conversation, stored under an id so it can be continued.
- **Working memory:** what the model can see in the current call (the context window).
- **Short-term memory:** the transcript of the current session.
- **Long-term memory:** facts kept across sessions and retrieved when relevant.
- **Stateless service:** a service that keeps no conversation state in the process between requests.
- **Schema version:** a number stored with data saying which format it is in.
- **Access control:** checking who is allowed to read or change a piece of data.

## Sources

- OpenAI, "March 20 ChatGPT outage: Here's what happened": https://openai.com/index/march-20-chatgpt-outage/
- SQLite, "Appropriate Uses For SQLite": https://www.sqlite.org/whentouse.html
- Ollama, "Context length": https://docs.ollama.com/context-length
- OWASP Top 10 (2021), "A01 Broken Access Control": https://owasp.org/Top10/A01_2021-Broken_Access_Control/
