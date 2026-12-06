# agentbook — Plan 1: foundation, Part 0 and Part I (chapters 0–6)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the book repo, the Kestrel support-agent app up to a working, resumable, limited agent with store tools, and chapters 0–6 written in full — then stop for the author's review of depth and tone.

**Architecture:** One Python package `kestrel` grows chapter by chapter; each chapter ends with a git tag `chNN` whose tests pass offline. Provider-neutral types; a deterministic fake model runs every test; Ollama gives local live runs. The book is Markdown under `book/`, built by MkDocs Material in strict mode.

**Tech Stack:** Python 3.12, uv, pytest, `anthropic` and `openai` SDKs (no agent frameworks), SQLite (stdlib), MkDocs Material (run via `uv run --with`), Mermaid.

**Spec:** `docs/superpowers/specs/2026-12-06-agentbook-design.md`

**Later plans** (written after the author reviews this milestone, per spec §10): Plan 2 Part II (ch 7–11), Plan 3 Part III (ch 12–16), Plan 4 Part IV (ch 17–22), Plan 5 Part V (ch 23–30 + appendices, Cloud Run, whole-book PDF export).

## Global Constraints

- Python `>=3.12`; managed with uv; `uv run pytest -q` passes offline with no API key at every tag.
- No agent or RAG frameworks (no LangChain, LlamaIndex, LangGraph, CrewAI). Official SDKs + stdlib.
- Every chapter is **self-contained, full content** (typically 6–10k words): no "go read the course" link stands in for an explanation. External links are citations only.
- Lesson format, in order, for every chapter and concept: idea in one sentence → everyday analogy (with where it breaks) → generic Mermaid architecture → real, publicly reported example with a link → build step on the app with exact commands and real output. Plus one specific case walked through (what was tried → what the app did → flaw → fix in short code → result). Ends with Self-check, Key terms, Sources.
- Never invent incidents or numbers. Every external link curl-checked (`tools/check_links.py`). Numbers not measured in this repo are marked *illustrative*.
- **Light runs:** run only new examples plus a few basic ones per chapter to prove the point and supply shown output. Do not re-run the source courses' suites or large live grids. Output shown in the book must come from a run in this repo.
- Code shown in a chapter must match the code at that chapter's tag.
- Every code listing of a repo file uses a fence with a title, e.g. ```` ```python title="kestrel/loop.py" ````, so Task 8 can diff listings against the tag.
- Tags `chNN` are snapshots: never moved, force-pushed or fast-forwarded once created.
- Nothing is pushed to GitHub in this plan (author approves the push separately).
- Store data is invented; every name, email and key is fictional and uses `.example` domains.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Model asks for an unknown tool or sends malformed arguments** (missing required field, wrong type) → the agent returns an error *result* to the model and the loop continues; it never raises. Test in Task 4.
2. **History trimming separates a tool call from its tool result** → providers reject the request (Anthropic 400). Trimming must drop whole exchanges and always keep the newest user message. Test in Task 5.
3. **A saved session row is corrupt or from another schema version** → a clear `SessionCorrupt` error naming the session id, not a traceback. This is a data-validity rule with two readers: `SQLiteStore.load_session` and `kestrel chat --session`; test both. Tests in Task 6.
4. **No API key, or Ollama not running** → one plain line telling the user what to set or start, exit code 2, no traceback. Test in Task 2.
5. **The model keeps calling tools forever** → the loop stops at `max_steps` with `stopped == "max_steps"` and returns the partial transcript. Test in Task 3 (basic) and Task 7 (all limits).

---

## File structure (end of this plan)

```
agentbook/
  pyproject.toml            # package kestrel, deps anthropic, openai; dev: pytest
  mkdocs.yml                # docs_dir: book, strict: true, Material, Mermaid
  README.md
  kestrel/
    __init__.py
    types.py                # provider-neutral Message, ToolCall, ToolResult, ToolSpec, Usage, ModelResponse
    config.py               # Settings, load_settings(), make_model()
    models/
      __init__.py
      base.py               # ChatModel protocol, ModelError, ModelUnavailable
      fake.py               # FakeModel, Rule
      anthropic.py          # AnthropicModel
      openai_compat.py      # OpenAICompatModel (OpenAI and Ollama)
    shop.py                 # Shop: the fictional store's data (orders, stock)
    tools.py                # Tool, ToolRegistry, store_tools()
    loop.py                 # Agent, RunResult
    context.py              # estimate_tokens(), fit_history()
    prompts.py              # load_prompt()
    prompts/system@v1.md
    storage.py              # Store protocol, SQLiteStore, (de)serialisation, SessionCorrupt
    hooks.py                # Decision, Hooks, built-in policies
    cli.py                  # `kestrel ask`, `kestrel chat`
    data/seed.json          # store data (invented)
    data/docs/*.md          # store policy docs (used from Part II; returns policy referenced in Part I)
  FLAWS.md                  # planted-flaw ledger (P1–P3 in this plan)
  tests/                    # one test file per module
  tools/check_links.py
  book/
    index.md
    part0/ch00-what-you-build.md, ch01-from-api-call-to-app.md
    part1/ch02-agent-loop.md, ch03-tools.md, ch04-context.md, ch05-sessions-memory.md, ch06-limits-hooks.md
    assets/                 # recorded outputs referenced by chapters (optional)
```

Source material to mine (read, rewrite for this app; do not link instead of explaining):
harnessy `lessons/week1-model-interface.md` (ch1), `week2-agent-loop.md` (ch2), `week3-tools.md` + `docs/claude-tool-use-guide-v2.md` + `docs/openai-tool-use-guide.md` (ch3), `week4-context-and-memory.md` + `docs/memory.md` (ch4, ch5), `week6-control-flow.md` + `docs/hooks.md` + `docs/failures.md` (ch6), `docs/what-is-a-harness.md` (ch0); shippy `concepts/00-demo-to-production.md` (ch0) and `deskbot/models.py` (fake-model pattern); guardy `guardy/app/seed.json` and `FLAWS.md` (store data, flaw ledger style).

---

### Task 1: Repo scaffold, book site and chapter 0

**Files:**
- Create: `pyproject.toml`, `README.md`, `.gitignore` (`.venv/`, `var/`, `_site/`, `__pycache__/`), `kestrel/__init__.py`, `mkdocs.yml`, `book/index.md`, `book/part0/ch00-what-you-build.md`, `tools/check_links.py`, `tests/test_check_links.py`

**Interfaces:**
- Produces: `tools/check_links.py` with `extract_links(markdown: str) -> list[str]` (http/https URLs from inline links, autolinks and bare URLs; strips trailing `).,`; de-duplicated, order kept) and CLI `python tools/check_links.py book/` → prints `OK n links` or one `BROKEN <status> <url> (<file>)` line per failure, exit 1 if any broken. Uses `urllib.request` HEAD, falling back to GET on 403/405; UA `agentbook-linkcheck`; 15 s timeout.
- `pyproject.toml`: `name = "kestrel"`, `requires-python = ">=3.12"`, deps `anthropic>=2.17`, `openai>=3.65` (consumers: Task 2 `models/anthropic.py`, `models/openai_compat.py`), dev group `pytest>=8`, script `kestrel = "kestrel.cli:main"` (consumer: Task 2).

- [ ] **Step 1: Write failing tests** in `tests/test_check_links.py`:
  `test_extracts_inline_auto_and_bare_links` — input `"[a](https://a.example/x). <https://b.example> see https://c.example/y)."` → `["https://a.example/x", "https://b.example", "https://c.example/y"]`;
  `test_ignores_relative_and_mailto` — `"[x](../ch01.md) [m](mailto:a@b.example)"` → `[]`;
  `test_deduplicates` — same URL twice → one entry.
- [ ] **Step 2:** `uv run pytest tests/test_check_links.py -q` → FAIL (module missing).
- [ ] **Step 3:** Implement `extract_links` and the CLI.
- [ ] **Step 4:** `uv run pytest -q` → PASS.
- [ ] **Step 5: Site.** `mkdocs.yml`: `site_name: "From API call to production: building an AI agent"`, `docs_dir: book`, `site_dir: _site`, `strict: true`, theme `material` (light/dark toggle, `navigation.sections`, `navigation.footer`, `content.code.copy`), `markdown_extensions`: `admonition`, `pymdownx.details`, `pymdownx.highlight`, `pymdownx.superfences` with the Mermaid custom fence, `toc` with permalink, `tables`. Nav lists Part 0 and Part I chapter files (later plans append).
- [ ] **Step 6: Write `book/index.md`** (who the book is for, what you'll have at the end, how the 5 parts + 31 chapters fit, how to use tags: `git checkout ch03`, what needs a paid account: only Part V) and **chapter 0 in full** — `book/part0/ch00-what-you-build.md`: what an agent is versus a single API call; what a harness is (loop, tools, context, memory, limits); the gap from demo to production (mine shippy `concepts/00-demo-to-production.md`, harnessy `docs/what-is-a-harness.md`); the Kestrel app and the final architecture (spec §6 diagram); the planted-flaw idea and why the book builds an insecure app first; setup (install uv, `uv sync`, `uv run pytest`, optional `ollama pull qwen3.5:4b`). At least one real, linked example of a shipped agent failing in production (e.g. Air Canada chatbot tribunal ruling, Moffatt v. Air Canada 2024 — verify the source URL with curl). Ends with Self-check, Key terms, Sources.
- [ ] **Step 7: Verify.** `uv run --with "mkdocs>=1.6,<2" --with "mkdocs-material>=9.5,<10" mkdocs build` → no warnings, exit 0. `uv run python tools/check_links.py book/` → `OK`.
- [ ] **Step 8: Commit and tag.** `git add -A && git commit -m "ch00: scaffold, book site, chapter 0"`; `git tag ch00`.

---

### Task 2: Chapter 1 — from one API call to an app (types, models, config, CLI)

**Files:**
- Create: `kestrel/types.py`, `kestrel/models/{__init__,base,fake,anthropic,openai_compat}.py`, `kestrel/config.py`, `kestrel/cli.py`, `tests/test_types.py`, `tests/test_fake_model.py`, `tests/test_config.py`, `tests/test_cli.py`, `book/part0/ch01-from-api-call-to-app.md`

**Interfaces:**
- Produces (`kestrel/types.py`, all `@dataclass(frozen=True)`):
  - `ToolCall(id: str, name: str, arguments: dict[str, Any])`
  - `ToolResult(tool_call_id: str, content: str, is_error: bool = False)`
  - `Message(role: Literal["user","assistant"], text: str = "", tool_calls: tuple[ToolCall, ...] = (), tool_results: tuple[ToolResult, ...] = ())`
  - `ToolSpec(name: str, description: str, parameters: dict[str, Any])` — `parameters` is JSON Schema (`type: object`)
  - `Usage(input_tokens: int = 0, output_tokens: int = 0)` with `total` property and `__add__`
  - `ModelResponse(message: Message, stop_reason: Literal["end_turn","tool_use","max_tokens","error"], usage: Usage)`
- Produces (`kestrel/models/base.py`): `class ChatModel(Protocol): name: str; def complete(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse`; `class ModelError(Exception)`; `class ModelUnavailable(ModelError)` whose `str()` is the user-facing fix ("Set ANTHROPIC_API_KEY …", "Start Ollama with `ollama serve` …").
- Produces (`kestrel/models/fake.py`): `Rule(pattern: str, answer: str | None = None, tool: str | None = None, args: dict | None = None)` (regex, case-insensitive; `{1}` style group refs allowed in args values as `"$1"`); `FakeModel(rules: list[Rule] | None = None, script: list[ModelResponse] | None = None)`, `name = "fake"`. Behaviour, in order: (1) if `script` given, return the next item (raise `ModelError("script exhausted")` when empty); (2) if the last message carries tool results, answer `"Here is what I found: " + "; ".join(result contents)`, stop `end_turn`; (3) first rule whose pattern matches the last user text → tool call (ids `call_1`, `call_2`, … per instance, stop `tool_use`) or answer; (4) default answer `"I can help with orders, stock and returns."`. Usage: `len(text)//4` per side, minimum 1. `DEFAULT_RULES` in this task: one rule answering greetings; later tasks extend it.
- Produces (`kestrel/models/anthropic.py`): `AnthropicModel(model: str, api_key: str | None = None, max_tokens: int = 1024)` translating to/from Messages API (tool_use / tool_result blocks); raises `ModelUnavailable` when no key.
- Produces (`kestrel/models/openai_compat.py`): `OpenAICompatModel(model: str, base_url: str | None = None, api_key: str | None = None)` for OpenAI and Ollama (`base_url="http://localhost:11434/v1"`, `api_key="ollama"`); connection refused → `ModelUnavailable`.
- Produces (`kestrel/config.py`): `Settings(provider: str, model: str, db_path: str)`; `load_settings(env: Mapping[str, str] = os.environ) -> Settings` reading `KESTREL_PROVIDER` (`fake` default | `ollama` | `anthropic` | `openai`), `KESTREL_MODEL` (defaults: ollama `qwen3.5:4b`, anthropic `claude-haiku-5-5`, fake `fake`; openai has no default → `ModelUnavailable("Set KESTREL_MODEL …")`), `KESTREL_DB` (default `var/kestrel.db`; consumer: Task 6); unknown provider → `ValueError` naming the valid ones. `make_model(settings: Settings) -> ChatModel`.
- Produces (`kestrel/cli.py`): `main(argv: list[str] | None = None) -> int`; subcommand `ask TEXT` → one model call with the system line `"You are Kestrel Outfitters' support assistant."`, prints the reply text. `ModelUnavailable` → message on stderr, return 2.

- [ ] **Step 1: Failing tests.**
  `test_types.py::test_usage_adds` — `Usage(1,2)+Usage(3,4) == Usage(4,6)` and `.total == 10`.
  `test_fake_model.py::test_rule_answers`, `::test_rule_calls_tool_with_group_arg` — rule `Rule(r"order (K-\d+)", tool="lookup_order", args={"order_id": "$1"})` on `"where is order K-1001?"` → `ToolCall("call_1","lookup_order",{"order_id":"K-1001"})`, stop `tool_use`; `::test_answers_from_tool_results` — last message with `ToolResult("call_1","shipped")` → text `"Here is what I found: shipped"`; `::test_script_mode_and_exhaustion`; `::test_default_answer`.
  `test_config.py::test_defaults_to_fake`, `::test_ollama_default_model` (`qwen3.5:4b`), `::test_unknown_provider_raises`, `::test_openai_requires_model`.
  `test_cli.py::test_ask_with_fake` (capsys: prints the default answer, returns 0); `::test_missing_key_is_one_line` — env `KESTREL_PROVIDER=anthropic`, no `ANTHROPIC_API_KEY` → returns 2, stderr is one line containing `ANTHROPIC_API_KEY`, no `Traceback` (Review Focus 4); `::test_ollama_down_is_one_line` — `OpenAICompatModel` pointed at `http://127.0.0.1:9/v1` → return 2, stderr mentions `ollama serve`.
- [ ] **Step 2:** `uv run pytest -q` → FAIL.
- [ ] **Step 3:** Implement the modules above.
- [ ] **Step 4:** `uv run pytest -q` → PASS.
- [ ] **Step 5: Light runs (record output for the chapter).** `uv run kestrel ask "hello"` (fake). One live run: `KESTREL_PROVIDER=ollama uv run kestrel ask "What do you sell?"` — if Ollama is not running, start it; paste the real output, noting the model.
- [ ] **Step 6: Write chapter 1 in full** — `book/part0/ch01-from-api-call-to-app.md`: tokens, messages, roles, system prompt, stop reasons, usage and cost; why a provider-neutral interface (compare Anthropic vs OpenAI message shapes side by side); the fake model and why tests must not call real models; config from environment; errors a user can act on. Walk-through case: the missing-key run (before: raw SDK traceback; after: one line). Real example with link: a provider deprecation/outage or published API change that broke apps hard-wired to one provider — find and verify one real source. Mine harnessy `lessons/week1-model-interface.md`. Full code listings of `types.py`, `base.py`, `fake.py`; key excerpts of adapters.
- [ ] **Step 7: Verify** mkdocs strict build and `check_links.py` → OK.
- [ ] **Step 8:** Commit `ch01: provider-neutral model interface, fake model, config, CLI`; `git tag ch01`.

---

### Task 3: Chapter 2 — the agent loop

**Files:**
- Create: `kestrel/loop.py`, `kestrel/shop.py`, `kestrel/data/seed.json`, `tests/test_loop.py`, `tests/test_shop.py`, `book/part1/ch02-agent-loop.md`
- Modify: `kestrel/cli.py` (`ask` now runs the agent), `kestrel/models/fake.py` (add order rule to `DEFAULT_RULES`)

**Interfaces:**
- Consumes: Task 2 types, `ChatModel`, `FakeModel`, `Rule`.
- Produces (`kestrel/shop.py`): `Shop.load(path: str | Path | None = None) -> Shop` (default `kestrel/data/seed.json`); `Shop.order(order_id: str) -> dict | None`; `Shop.stock(item: str) -> dict | None` (case-insensitive name match); `Shop.today: date`. Seed: 5 customers, 8 orders (`K-1001`…`K-1008`, statuses `processing|shipped|delivered`, `delivered_on` dates, totals, owner email), 10 stock items with `name`, `sku`, `in_stock`, `price`. All invented, `.example` emails.
- Produces (`kestrel/loop.py`): `RunResult(text: str, messages: list[Message], steps: int, usage: Usage, stopped: str)`; `Agent(model: ChatModel, tools: dict[str, Callable[..., str]], specs: list[ToolSpec], system: str, max_steps: int = 8)`; `Agent.run(user_text: str, history: Sequence[Message] = ()) -> RunResult`. Loop: append user message → call model → if `tool_use`, run every call, append one user message with all results, repeat → stop on `end_turn` (`stopped="done"`) or after `max_steps` model calls (`stopped="max_steps"`, `text=""`). Task 4 replaces the `tools`/`specs` pair with a `ToolRegistry`.
- `FakeModel.DEFAULT_RULES` gains `Rule(r"\b(K-\d{4})\b", tool="lookup_order", args={"order_id": "$1"})`.

- [ ] **Step 1: Failing tests.** `test_shop.py::test_order_found_and_missing`, `::test_stock_case_insensitive`. `test_loop.py::test_single_turn_answer` (stopped `done`, steps 1); `::test_tool_round_trip` — fake model + `lookup_order` tool over `Shop` → final text contains `"shipped"` for an order seeded `shipped`, steps 2, messages = user, assistant(tool_call), user(tool_result), assistant; `::test_max_steps_stops` — scripted model that always returns a tool call, `max_steps=3` → `stopped == "max_steps"`, steps 3 (Review Focus 5, basic); `::test_usage_accumulates`.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** run → PASS.
- [ ] **Step 5: Light runs.** `uv run kestrel ask "where is order K-1003?"` (fake) and one Ollama run of the same question, showing the tool call printed by a `--verbose` flag on `ask` (prints each step: `→ tool lookup_order {"order_id": "K-1003"}` / `← …`). Add `--verbose` in this task.
- [ ] **Step 6: Write chapter 2 in full**: the loop as the core of every agent (perceive → decide → act → observe); ReAct; why the model never runs code itself; stop reasons; the transcript; failure: infinite loops and runaway cost. Walk-through: one request traced step by step with the real `--verbose` output. Real example with link (a published runaway-agent / loop cost incident or the ReAct paper https://arxiv.org/abs/2210.03629 for the idea, plus one real incident; verify). Mine harnessy `week2-agent-loop.md`. Full code listing of `loop.py`.
- [ ] **Step 7:** mkdocs strict + links OK. **Step 8:** commit `ch02: agent loop`; `git tag ch02`.

---

### Task 4: Chapter 3 — tools and schemas

**Files:**
- Modify: `kestrel/loop.py` (take a `ToolRegistry`), `kestrel/cli.py`, `kestrel/models/fake.py` (rules for stock, return, handoff)
- Create: `kestrel/tools.py`, `tests/test_tools.py`, `FLAWS.md`, `book/part1/ch03-tools.md`

**Interfaces:**
- Consumes: `Shop`, types, `Agent`.
- Produces (`kestrel/tools.py`): `Tool(spec: ToolSpec, fn: Callable[..., str], timeout_s: float | None = None)`; `ToolRegistry(tools: list[Tool], timeout_s: float = 5.0, max_chars: int = 4000)` with `.specs() -> list[ToolSpec]` and `.run(call: ToolCall) -> ToolResult`. `.run` never raises: unknown tool → `is_error=True`, content `"unknown tool: <name>. Available: a, b"`; argument check against the schema (required keys present; `string|integer|number|boolean` types; no unknown keys) → `is_error=True` naming the field; exception in fn → `is_error=True`, `"<ExcType>: <msg>"`; run past timeout (thread + `future.result(timeout)`) → `is_error=True`, `"timed out after Ns"`; content longer than `max_chars` → cut, suffix `"\n[truncated: N more characters]"`.
- Produces: `store_tools(shop: Shop, returns: list[dict] | None = None) -> ToolRegistry` with `lookup_order(order_id)`, `check_stock(item)`, `start_return(order_id, reason)` (appends to the in-memory `returns` list for now; Task 6 moves it to the store), `handoff(summary)`. Return values are short JSON strings.
- `Agent(model, tools: ToolRegistry, system: str, max_steps: int = 8)` — signature change from Task 3.
- `FLAWS.md`: P1 `lookup_order` returns any customer's order to anyone (no identity check) — fixed Part IV; P2 `start_return` checks nothing (window, status) — the rules live only in the returns policy doc — fixed Part IV. Each row: id, flaw, where, real-world echo with link (reuse guardy FLAWS.md rows F2 and F10 sources, re-verified), fixed in.

- [ ] **Step 1: Failing tests** (`tests/test_tools.py`): `test_unknown_tool_is_error_result`, `test_missing_required_arg_is_error_result`, `test_wrong_type_is_error_result`, `test_unknown_arg_is_error_result`, `test_exception_becomes_error_result`, `test_timeout_becomes_error_result` (fn sleeps 0.5, `timeout_s=0.1`), `test_truncation_marks_remaining`, `test_store_tools_specs_are_valid_schema` (every spec `type == "object"`, required ⊆ properties). `tests/test_loop.py::test_loop_continues_after_bad_tool_call` — scripted model: call `nope` → then answer; result `stopped == "done"` and transcript contains the error result (Review Focus 1).
- [ ] **Step 2:** FAIL. **Step 3:** implement; update Task 3 tests to the new `Agent` signature. **Step 4:** PASS.
- [ ] **Step 5: Light runs:** `kestrel ask --verbose "is the Ridge 2 tent in stock?"`; `kestrel ask --verbose "show me order K-1005"` asked as an unrelated customer — demonstrates flaw P1 (record output for the chapter).
- [ ] **Step 6: Write chapter 3 in full**: what a tool is; JSON Schema for arguments; how Anthropic and OpenAI encode tool calls (side by side); designing tool names/descriptions the model can use; errors as results; timeouts; output size; read vs write tools; the excessive-agency idea introduced (planted flaws P1, P2 and why we leave them for Part IV). Walk-through: the bad-argument case from the test, then P1 shown live. Real example with link (e.g. the $1 Chevy Tahoe chatbot via AI Incident Database, verify). Mine harnessy `week3-tools.md` and the two tool-use guides. Full listing of `tools.py`.
- [ ] **Step 7:** mkdocs strict + links OK. **Step 8:** commit `ch03: tool registry, store tools, flaw ledger`; `git tag ch03`.

---

### Task 5: Chapter 4 — context windows and conversation state

**Files:**
- Create: `kestrel/context.py`, `kestrel/prompts.py`, `kestrel/prompts/system@v1.md`, `tests/test_context.py`, `tests/test_prompts.py`, `book/part1/ch04-context.md`
- Modify: `kestrel/loop.py` (fit history before each model call), `kestrel/cli.py` (system prompt from file)

**Interfaces:**
- Produces (`kestrel/context.py`): `estimate_tokens(message: Message) -> int` (≈ chars/4 over text, tool-call JSON and result content, min 1, +4 overhead per message); `fit_history(messages: list[Message], budget_tokens: int) -> list[Message]` — groups messages into exchanges (a user text message and everything until the next user text message), drops whole oldest exchanges until under budget, always keeps the newest exchange even if it alone exceeds the budget, never returns a list that starts with an assistant message or a tool-result message.
- Produces (`kestrel/prompts.py`): `load_prompt(ref: str) -> str` reading `kestrel/prompts/<ref>.md` (`ref` like `system@v1`); unknown ref → `KeyError` listing available refs.
- `Agent(..., context_budget: int = 6000)`; history passed to the model is `fit_history(...)`; `RunResult.messages` still holds the full transcript.
- `system@v1.md`: role, tone, what Kestrel sells, tool-use guidance, refusal of off-topic requests, and — **planted flaw P3** — an "internal note" line with a staff discount code `STAFF-KESTREL-40` (add P3 to `FLAWS.md`, echo: Bing Chat "Sydney" prompt leak, Simon Willison link from guardy F4, re-verified).

- [ ] **Step 1: Failing tests.** `test_context.py::test_under_budget_unchanged`; `::test_drops_oldest_whole_exchanges`; `::test_never_splits_tool_call_from_result` — history of 3 exchanges each with a tool call/result, tight budget → every `ToolResult.tool_call_id` in the output has its `ToolCall` in the output, and output[0] is a user text message (Review Focus 2); `::test_keeps_newest_exchange_even_if_over_budget`. `test_prompts.py::test_loads_v1`, `::test_unknown_ref_lists_available`.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** PASS.
- [ ] **Step 5: Light run:** a small script in the chapter (shown in full) that builds a 30-turn history and prints token estimate before/after `fit_history` — run once, paste output.
- [ ] **Step 6: Write chapter 4 in full**: what the context window is; what fills it (system, tools, history, results); cost and latency grow with context; lost-in-the-middle (Liu et al., https://arxiv.org/abs/2307.03172, verify); strategies: truncate, summarise, retrieve (forward pointer to Part II); keeping tool pairs intact; prompts as versioned files (forward pointer to Part V releases); P3 introduced. Walk-through: the split-pair bug — show the naive "keep last N messages" version, the provider error it causes (quote the real Anthropic error text only if reproduced; otherwise describe without quoting), then the fix. Mine harnessy `week4-context-and-memory.md`. Full listing of `context.py`.
- [ ] **Step 7:** mkdocs strict + links OK. **Step 8:** commit `ch04: context budget, versioned system prompt`; `git tag ch04`.

---

### Task 6: Chapter 5 — sessions and memory

**Files:**
- Create: `kestrel/storage.py`, `tests/test_storage.py`, `book/part1/ch05-sessions-memory.md`
- Modify: `kestrel/tools.py` (`store_tools(shop, store)`; `start_return`/`handoff` write via the store), `kestrel/cli.py` (`chat` subcommand), `tests/test_cli.py`

**Interfaces:**
- Consumes: `Settings.db_path` (Task 2), types.
- Produces (`kestrel/storage.py`): `class Store(Protocol)` with `load_session(session_id: str) -> list[Message]` (unknown id → `[]`), `save_session(session_id: str, messages: list[Message]) -> None`, `add_return(order_id: str, reason: str) -> str` (returns `"R-0001"`-style id), `add_handoff(session_id: str, summary: str) -> str` (`"H-0001"`); `SQLiteStore(path: str | Path)` creating parent dir and tables on open; `messages_to_json(messages) -> str` writing `{"v": 1, "messages": [...]}`; `messages_from_json(raw: str, session_id: str) -> list[Message]`; `class SessionCorrupt(Exception)` raised for invalid JSON, missing/other `v`, or malformed message — message names the session id.
- `store_tools(shop: Shop, store: Store, session_id: str) -> ToolRegistry` — signature change from Task 4.
- CLI: `kestrel chat [--session ID]` — REPL (`you> ` prompt, `/quit` exits); new session id printed when none given (`s-` + 8 hex); each turn runs the agent with stored history then saves. `SessionCorrupt` → one line on stderr, exit 2.
- Planted flaw note (not a new id): sessions are keyed only by id — anyone with the id reads the history; recorded in `FLAWS.md` as P4, fixed in Part V (auth on Cloud Run).

- [ ] **Step 1: Failing tests.** `test_storage.py::test_roundtrip_with_tool_calls` (tmp_path db); `::test_unknown_session_is_empty`; `::test_corrupt_json_raises_session_corrupt` and `::test_wrong_version_raises_session_corrupt` (write a raw row directly via sqlite3) — both assert the session id is in the message (Review Focus 3, reader 1); `::test_return_ids_increment`. `test_cli.py::test_chat_resumes_session` (monkeypatched stdin, two runs share a session; second run's model sees the first turn); `::test_chat_corrupt_session_is_one_line` (reader 2: exit 2, no traceback).
- [ ] **Step 2:** FAIL. **Step 3:** implement; update earlier tests to the new `store_tools` signature. **Step 4:** PASS.
- [ ] **Step 5: Light run:** a two-turn `kestrel chat` session ("I want to return order K-1002" → "the strap broke"), then resume with `--session` and ask "what did I just return?" — fake model; paste output. Show the stored row with `sqlite3 var/kestrel.db "select …"`.
- [ ] **Step 6: Write chapter 5 in full**: models are stateless; sessions vs memory; short-term (transcript) vs long-term (facts, retrieval); where state lives and why the interface matters (forward pointer: Firestore adapter in ch25); schema versioning of stored data; privacy of stored conversations; P4. Walk-through: the corrupt-row case. Real example with link (e.g. the 2023 ChatGPT bug that showed users other users' chat titles — OpenAI's March 2023 incident post; verify URL). Mine harnessy `week4-context-and-memory.md`, `docs/memory.md`. Full listing of `storage.py`.
- [ ] **Step 7:** mkdocs strict + links OK. **Step 8:** commit `ch05: sessions in SQLite, chat REPL`; `git tag ch05`.

---

### Task 7: Chapter 6 — limits, hooks and stopping

**Files:**
- Create: `kestrel/hooks.py`, `tests/test_hooks.py`, `book/part1/ch06-limits-hooks.md`
- Modify: `kestrel/loop.py`, `tests/test_loop.py`, `kestrel/cli.py` (print `stopped` reason when not `done`)

**Interfaces:**
- Produces (`kestrel/hooks.py`): `Decision(allow: bool, reason: str = "")`; `Hooks(before_tool: list[Callable[[ToolCall], Decision | None]] = [], after_tool: list[Callable[[ToolCall, ToolResult], ToolResult | None]] = [])` (use `field(default_factory=list)`); a `None` return means "no opinion"; first deny wins; an `after_tool` hook may replace the result. Built-ins: `allow_only(names: set[str])` → before-hook denying other tools; `log_to(path: Path)` → after-hook appending one JSON line per call (`ts`, `tool`, `args`, `is_error`).
- `Agent(model, tools, system, max_steps=8, context_budget=6000, max_total_tokens: int = 50_000, max_seconds: float = 60.0, hooks: Hooks | None = None)`. `RunResult.stopped` ∈ `{"done","max_steps","token_budget","time_limit","model_error"}`. Denied tool → `ToolResult(is_error=True, content="denied by policy: <reason>")` and the loop continues. `ModelError` during a run → `stopped="model_error"`, `text` is a fixed safe apology `"Sorry — I can't answer right now. Please try again."`, transcript kept.

- [ ] **Step 1: Failing tests.** `test_hooks.py::test_allow_only_denies_other_tools` (loop continues, result contains `denied by policy`); `::test_after_hook_can_replace_result`; `::test_log_to_writes_jsonl` (tmp_path). `test_loop.py::test_token_budget_stops`; `::test_time_limit_stops` (monkeypatched clock); `::test_model_error_returns_safe_text`; `::test_max_steps_returns_partial_transcript` (Review Focus 5, full).
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** PASS — whole suite `uv run pytest -q`.
- [ ] **Step 5: Light runs:** `kestrel ask --verbose` with `allow_only({"lookup_order"})` exposed as `--allow lookup_order` asking for a return → shows the denial; one run hitting `max_steps` via a scripted loop in a short demo script. Paste output.
- [ ] **Step 6: Write chapter 6 in full**: why limits live in code, not the prompt; step, token, time and money limits; hooks as the harness's control points (before/after tool; allow, deny, rewrite, log); the audit log; safe failure text; where human approval will go (forward pointer to Part IV ch21). Walk-through: the runaway loop, before and after limits. Real example with link (e.g. Replit agent deleting a production database during a code freeze, Fortune 2025, verify; or another documented incident). Mine harnessy `week6-control-flow.md`, `docs/hooks.md`, `docs/failures.md`. Full listing of `hooks.py` and the final `loop.py`. Close Part I with a one-page recap: the app so far (diagram), the flaw ledger P1–P4, what Part II adds.
- [ ] **Step 7:** mkdocs strict + links OK. **Step 8:** commit `ch06: limits, hooks, safe stopping`; `git tag ch06`.

---

### Task 8: Milestone check and handover for review

**Files:**
- Modify: `README.md` (what's here, chapter table with tags, quickstart, how to build the book), `mkdocs.yml` (nav complete for ch0–6)

- [ ] **Step 1:** For each tag `ch00`…`ch06`: `git checkout chNN && uv run pytest -q` → all pass (fast; fake model only). Return to `main`.
- [ ] **Step 2:** For each chapter, compare code listings in the Markdown with the files at that tag (script: extract fenced blocks tagged with a `title="kestrel/…"` attribute and diff against `git show chNN:<path>`); fix the chapter text, not the tag, if they differ.
- [ ] **Step 3:** `mkdocs build` strict → exit 0; `uv run python tools/check_links.py book/` → OK; word count per chapter (`wc -w book/part*/*.md`) reported.
- [ ] **Step 4:** Commit `docs: README and nav for milestone 1`. Report to the author: chapter list with word counts, tags, test counts, light runs performed, flaws P1–P4, any source that could not be verified. **Stop for review** before Plan 2.
