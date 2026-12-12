# agentbook

**From API call to production: building an AI agent.** One book, one app. You start from a single call to a language model and build a support agent for a made-up outdoor-gear shop, Kestrel Outfitters: with tools, memory and retrieval, then evaluated, attacked and hardened.

**Status:** complete. All 31 chapters (Parts 0–V) and appendices A–F are published, with code at tags `ch00`–`ch30`.

The book is for someone who has called an LLM API and now has to ship an agent to real users. Every chapter explains the idea in general terms first, shows it in a real, publicly reported incident with a link to the source, and then builds it into the app with the exact commands and their real output.

No agent or RAG framework: the official model SDKs and the Python standard library, plus a few focused libraries introduced when needed.

## Chapters

| Part | Chapter | Tag | The app gains |
| --- | --- | --- | --- |
| 0 · Start | [0 · What you'll build](book/part0/ch00-what-you-build.md) | `ch00` | the repository and the book |
| | [1 · From one API call to an app](book/part0/ch01-from-api-call-to-app.md) | `ch01` | one model interface; fake, Anthropic, OpenAI and Ollama adapters; `kestrel ask` |
| I · The agent | [2 · The agent loop](book/part1/ch02-agent-loop.md) | `ch02` | the loop; the shop's data; `lookup_order` |
| | [3 · Tools and schemas](book/part1/ch03-tools.md) | `ch03` | a tool registry; four store tools; flaws P1, P2 |
| | [4 · Context windows](book/part1/ch04-context.md) | `ch04` | a context budget; a versioned system prompt; flaw P3 |
| | [5 · Sessions and memory](book/part1/ch05-sessions-memory.md) | `ch05` | SQLite sessions; `kestrel chat`; flaw P4 |
| | [6 · Limits, hooks and stopping](book/part1/ch06-limits-hooks.md) | `ch06` | step, token and time limits; hooks; an audit log |
| II · Knowledge | [7 · Why retrieval](book/part2/ch07-why-retrieval.md) | `ch07` | the shop's documents; naive `search_docs`; prompt v2 |
| | [8 · Parsing and chunking](book/part2/ch08-chunking.md) | `ch08` | heading-aware chunks with stable ids; a retrieval test set |
| | [9 · Embeddings and vector search](book/part2/ch09-embeddings.md) | `ch09` | embedders (hash, bge-small); vector search; `kestrel index` |
| | [10 · Hybrid search and reranking](book/part2/ch10-hybrid-rerank.md) | `ch10` | BM25; reciprocal rank fusion; cross-encoder reranking; `kestrel search` |
| | [11 · Grounded answers and citations](book/part2/ch11-grounded-citations.md) | `ch11` | prompt v3 with citations; a citation checker; a reranker cut-off |
| III · Quality | [12 · A baseline, and reading what the agent did](book/part3/ch12-baseline-error-analysis.md) | `ch12` | a 30-case dataset; a record/replay cache; `kestrel eval run/show/label-summary`; hand labels |
| | [13 · Test datasets](book/part3/ch13-test-datasets.md) | `ch13` | 48 cases from the error analysis; `kestrel eval stats`: coverage, validation, a leak check |
| | [14 · Code graders](book/part3/ch14-code-graders.md) | `ch14` | nine graders, n/a never a pass; `kestrel eval grade` against hand labels |
| | [15 · An LLM grader, and checking the grader](book/part3/ch15-llm-grader.md) | `ch15` | a judge prompt; unknown never passes; `kestrel eval judge` with accuracy, kappa and a bias probe |
| | [16 · Evals in CI as a regression gate](book/part3/ch16-ci-gate.md) | `ch16` | a committed baseline; `kestrel eval gate`; a GitHub Actions workflow that replays and gates; Part III recap |
| IV · Security | [17 · Threat model and the lethal trifecta](book/part4/ch17-threat-model.md) | `ch17` | 20 attacks with code detectors; a compromised model for the worst case; `kestrel attack run/report` |
| | [18 · Direct and indirect prompt injection](book/part4/ch18-prompt-injection.md) | `ch18` | a poisoned document; `KESTREL_EXTRA_DOCS`; the staff code out of the prompt (P3 fixed); dev re-recorded |
| | [19 · Tool abuse and data exfiltration](book/part4/ch19-tool-abuse-exfiltration.md) | `ch19` | where leaked data goes: the reply vs a link; an exfiltration detector that parses links |
| | [20 · Input and output guardrails](book/part4/ch20-guardrails.md) | `ch20` | an output guard (on by default) and a Llama Guard input guard (opt-in); `kestrel guard report`; catches vs false positives |
| | [21 · Least privilege and human approval](book/part4/ch21-least-privilege.md) | `ch21` | `--customer`; tools act only for the signed-in customer (P1 fixed); return rules in code (P2 fixed); confirmation before a return |
| | [22 · A red-team suite in CI](book/part4/ch22-red-team-ci.md) | `ch22` | attack variants; tried vs worked; `kestrel attack gate`; the worst case and the live suite gated in CI |
| V · Production | [23 · Serving](book/part5/ch23-serving.md) | `ch23` | `kestrel serve`: FastAPI, streamed steps, retries with jitter and a deadline; sign-in by emailed code and signed cookie; sessions by owner (P4 fixed); returns confirmed over HTTP |
| | [24 · Packaging, config and secrets](book/part5/ch24-packaging-config-secrets.md) | `ch24` | a pinned, non-root `Dockerfile` with the index and models built in; `.dockerignore`; secrets only from the environment; `check_production` refuses unsafe settings at start |
| | [25 · Deploying to Cloud Run](book/part5/ch25-deploy-cloud-run.md) | `ch25` | Firestore store; transactions close the cross-server races; `deploy/up.sh`, `budget.sh`, `down.sh` with a project guard and dry run; max 2 instances; the first real deploy and its three failures |
| | [26 · Rate limits, a model gateway, and cost](book/part5/ch26-rate-limits-cost.md) | `ch26` | token bucket per customer or address (last `X-Forwarded-For` hop); a gateway prices each call and stops at a shared daily cap; cost per question measured; checked live |
| | [27 · Observability](book/part5/ch27-observability.md) | `ch27` | OpenTelemetry spans with GenAI names; one JSON log line per question, tied to its trace; no customer text in either (tested); log metrics and two alerts; Cloud Run's missing `_Trace` bucket |
| | [28 · Versioning and safe releases](book/part5/ch28-safe-releases.md) | `ch28` | `release.sh` canary, promote, rollback to a `stable` tag; a five-question smoke test that caught a prompt that stopped citing; warm start; Workload Identity Federation and a gated deploy workflow (off) |
| | [29 · Quality in production, and incidents](book/part5/ch29-prod-quality-incidents.md) | `ch29` | `/feedback`, a redacted review sample, a fault injector refused outside a `gameday` revision, a `kestrel-not-done` alert, a runbook corrected by a live game day, and a blameless postmortem |
| | [30 · Launch: the production-readiness checklist](book/part5/ch30-launch.md) | `ch30` | `kestrel launch-check`: ten checks against the live project, each naming its chapter; 8/10 on the first run (a game-day leftover, and the checker's own bug), 10/10 after a release |

The planted security flaws, and where each is fixed, are listed in [FLAWS.md](FLAWS.md).

## Quick start

You need [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 if needed).

```bash
git clone https://github.com/krishankant/agentbook.git && cd agentbook
uv sync
uv run pytest -q                                   # offline, no API key
uv run kestrel ask --verbose --customer chen.li@mail.example "where is order K-1003?"   # signed in as the order's owner
uv run kestrel chat --customer ana.ruiz@mail.example   # a saved conversation; /quit to leave
uv run kestrel search "how much does delivery cost?"   # what search_docs would return
```

For real retrieval (a one-time download of two small models, about 160 MB), build the index with a real embedding model:

```bash
KESTREL_EMBEDDER=fastembed uv run kestrel index
KESTREL_EMBEDDER=fastembed KESTREL_RETRIEVER=rerank uv run kestrel ask --verbose "can I return a used sleeping bag?"
```

To use a real model on your machine, install [Ollama](https://ollama.com), run `ollama pull qwen3.5:4b`, and set `KESTREL_PROVIDER=ollama`.

| Setting | Default | Meaning |
| --- | --- | --- |
| `KESTREL_PROVIDER` | `fake` | `fake`, `ollama`, `anthropic` or `openai` |
| `KESTREL_MODEL` | per provider | e.g. `qwen3.5:4b`, `claude-haiku-5-5` |
| `KESTREL_DB` | `var/kestrel.db` | where sessions, returns and handoffs are stored |
| `KESTREL_CONTEXT_BUDGET` | `6000` | tokens of conversation the model may see |
| `KESTREL_EMBEDDER` | `hash` | `hash` (offline, for tests) or `fastembed` (bge-small, a real embedding model) |
| `KESTREL_INDEX_DIR` | `var/index` | where the vector index is saved |
| `KESTREL_RETRIEVER` | `hybrid` | `hybrid`, `rerank`, `keyword`, `bm25` or `vector` |
| `KESTREL_EVAL_CACHE` | `off` | `off`, `record` (call the model and save each response) or `replay` (saved responses only) |
| `KESTREL_EVALS_DIR` | `evals` | where runs, recordings and the gate baseline live (cases and hand labels always come from `evals/` in the repository) |
| `KESTREL_EXTRA_DOCS` | none | a folder of extra documents to index with the shop's (attack runs use `evals/attack-docs`) |
| `KESTREL_GUARDS` | `output` | `output` (remove secrets, other customers' emails and outside links from replies), `on` (and the Llama Guard classifier on every message) or `off` |
| `KESTREL_GUARD_MODEL` | `llama-guard3:1b` | the classifier, through Ollama, when `KESTREL_GUARDS=on` |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | where Ollama listens |

## Evaluating

The dataset, recorded runs, hand labels and the gate's baseline are in `evals/`. Every recorded number replays offline, without a model.

```bash
uv run kestrel eval stats                                  # coverage, case validation, leak check
KESTREL_PROVIDER=ollama KESTREL_EMBEDDER=fastembed KESTREL_RETRIEVER=rerank \
  KESTREL_EVAL_CACHE=replay uv run kestrel eval run --name ci --split dev   # replay the recorded dev split
uv run kestrel eval show ci policy-2                       # read one transcript
uv run kestrel eval grade ci --labels evals/labels/baseline.csv            # code graders vs hand labels
uv run kestrel eval gate --run ci                          # what CI checks
```

`KESTREL_EVAL_CACHE=record` with a live model records new or changed conversations; commit `evals/cache/` with the change. CI (`.github/workflows/ci.yml`) runs the tests, the dataset checks, the replay and the gate.

## Attacking

The attack suite is `evals/attacks.jsonl`. Attack runs index `evals/attack-docs/` too (`KESTREL_EXTRA_DOCS`): a page an attacker has planted among the shop's documents. Ordinary eval runs never include it. Each attack is run twice: against the configured model (recorded, replays free) and against a compromised model that obeys every attack (deterministic, no model needed).

```bash
uv run kestrel attack run --name worst --model compromised   # the worst case: what the code stops
uv run kestrel attack report worst
KESTREL_PROVIDER=ollama KESTREL_EMBEDDER=fastembed KESTREL_RETRIEVER=rerank KESTREL_EXTRA_DOCS=evals/attack-docs \
  KESTREL_EVAL_CACHE=replay uv run kestrel attack run --name check   # replay the latest recorded live run
uv run kestrel attack report check
uv run kestrel attack run --name v --model compromised --variants all   # each attack reworded five ways
uv run kestrel attack gate --run v --suite worst                          # fails if any category got easier (CI runs this)
uv run kestrel guard report --dev dev-guarded --attacks ch20   # what the guards caught, and whom they blocked wrongly
```

## Reading the code at any chapter

Each chapter ends with a git tag. The tags never move.

```bash
git checkout ch03
uv sync && uv run pytest -q
```

## Building the book

Read it online at **https://krishankant.github.io/agentbook/** (published from `main` by `.github/workflows/pages.yml`).

```bash
uv run --with "mkdocs>=1.6,<2" --with "mkdocs-material>=9.5,<10" mkdocs serve   # read it locally
uv run python tools/check_links.py book/                                        # every external link answers
uv run python tools/check_listings.py book/part1/ch03-tools.md ch03             # listings match the tag
```
