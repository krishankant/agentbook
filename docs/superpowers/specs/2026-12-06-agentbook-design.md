# agentbook — design

Date: 2026-12-06 · Status: **approved** 2026-12-06, with two author changes (full content; light example runs) applied below

## 1. Intent

One book that takes a reader from "I have called an LLM API" to "my agent is
running on Google Cloud Run for real users, and I can see, measure, defend and
change it safely". It combines the five existing courses — harnessy (agent
harness), raggy (RAG), evally (evaluation), guardy (security), shippy
(deployment, observability, LLMOps) — into **one continuous story built on one
app that grows chapter by chapter**.

**Reader.** Has written code that calls a model API (a prompt in, text out).
Has not built an agent loop, retrieval, evals, guardrails or a production
deploy. Needs to ship an agent to real users, so every chapter must move the
app closer to that, not just teach an idea.

**Why one app.** The five courses each use their own lab app (harness demo,
raggy pipeline, Bramble Books, Kestrel Outfitters, deskbot). Read together they
make the reader switch apps five times and never see the pieces meet. The book's
value is the joins: the retriever the agent calls as a tool, the evals that
gate the guardrails, the traces that show a prompt injection in production.

## 2. Goals, non-goals, anti-goals

**Goals**
- A reader who starts at chapter 0 ends with their own deployed, public,
  rate-limited, traced, evaluated and hardened agent on Cloud Run, and knows
  how to roll a change out and back.
- Concept first, every time (series rule, see §5): plain-language idea,
  generic architecture, real cited incident, then the build step.
- Every chapter is runnable on its own: `git checkout chNN`, `uv sync`,
  `uv run pytest` passes offline with no API key.
- Parts 0–IV need no paid account at all. Only Part V needs a GCP project and
  a model API key.
- **Self-contained, full content** (author's change at approval): every
  chapter teaches its material completely in the book — full explanations,
  full code, full walkthroughs. No "go read the course" links standing in for
  content. The source courses are mined for material, not pointed at.

**Non-goals**
- Multi-cloud deploy guides (AWS, Azure, Fly, Kubernetes). Mentioned in one
  "other places to run it" section, not built.
- Agent frameworks (LangChain, LlamaIndex, LangGraph, CrewAI). Series rule:
  official SDKs plus focused libraries only.
- Fine-tuning, training, GPU self-hosting on Cloud Run.

**Anti-goals** (failure even if it technically works)
- A chapter before Part V that only works with a paid key.
- A deploy chapter that can leave the reader with a surprise bill: every
  deploy step comes with a budget alert, max-instances cap and a teardown
  command.
- A book that is mostly links out to the five courses.
- Invented incidents or numbers. Measured numbers come from real runs;
  anything else is marked *illustrative*.
- Code in the book that differs from the code at that chapter's tag.

## 3. Constraints (checked on this machine, 2026-12-06)

- Python: local is 3.11.8; the book targets **3.12** (uv installs it, shippy
  already requires it).
- **Docker is not installed.** Deploys use `gcloud run deploy --source .`,
  which builds the container in Cloud Build — no local Docker needed. A
  Dockerfile is still written and explained; readers with Docker get an
  optional local `docker run` step.
- `gcloud` is installed and configured (project set, region us-east1).
  `gh` is logged in. `ollama` has qwen3.5:4b, llama3.2:3b, llama-guard3:1b.
- Deploying and pushing are outward-facing and cost money: the builder does
  the real Cloud Run deploy and the GitHub push **only after asking the user
  at that point**, and tears down or scales to zero afterwards.
- Series lesson format and sourcing rules (§5) are fixed by the author.

## 4. Approaches

| | Approach | Trade-off | |
|---|---|---|---|
| **A** | **New companion app built fresh for the book**, one fictional store; five parts map to the five courses; chapter tags | Most new code, but each part builds on the last — the one story the reader needs | **Chosen** |
| B | Grow shippy's deskbot backwards | Saves Part V code, but early chapters teach from a cut-down late-stage design | Rejected |
| C | Stitch the five existing labs with bridge chapters | Cheapest; reader switches apps every part — contradicts "one app" | Rejected |

Deploy target: **Google Cloud Run** (user's choice), built from source via
Cloud Build.

## 5. Lesson format (fixed by the author)

Every chapter, and every concept inside it:

1. The idea in one sentence, no jargon.
2. An everyday analogy, with where it breaks down.
3. Generic architecture as a Mermaid diagram — applies to any LLM app.
4. A real, publicly reported example (incident, postmortem, paper, official
   doc) with a verified link. Never invented; say when secondary-source only.
5. The build step on the book's app: exact commands and the real output.

Plus: one **specific case walked through** (one request, one trace, one attack:
what was tried → what the app did → the flaw → the fix in short code → the
measured result after the fix). Ends with self-check, Key terms and Sources (external
references for cited incidents and docs — these are citations, not substitutes
for content). Every link is checked with curl
before publishing.

## 6. The app

**Kestrel Outfitters support agent** (my call: reuses guardy's store, a
fictional outdoor-gear shop; evally's Bramble Books tools — order lookup, stock,
returns, human handoff — move into it). Customers chat on a web page; the agent
answers policy questions from the store's docs with citations and acts through
tools.

```mermaid
flowchart LR
  U[Customer<br/>web chat] --> API[FastAPI service]
  API --> G1[input guard]
  G1 --> L[agent loop]
  L --> M[model client<br/>fake · Ollama · Claude · OpenAI]
  L --> T[tools: search_docs, lookup_order,<br/>check_stock, start_return, handoff]
  T --> R[retriever<br/>BM25 + embeddings + rerank]
  T --> S[(store: SQLite local,<br/>Firestore on Cloud Run)]
  L --> G2[output guard]
  API -. OpenTelemetry .-> O[traces + logs<br/>console · Phoenix · Cloud Trace]
```

Calls made by the design (all mine, correctable):
- **Models.** One provider interface from chapter 1. A deterministic **fake
  model** with fault injection (from shippy) runs every test and most
  tutorials; **Ollama qwen3.5:4b** for local live runs; **Claude** (Haiku-class
  by default, configurable) in production on Cloud Run, since Ollama on Cloud
  Run is impractical without GPUs. OpenAI supported by the same interface.
  Live-model outputs shown in the book are recorded and committed (evally's
  cache pattern) so demos replay for free.
- **Embeddings.** A small CPU embedding model run in-process (e.g. fastembed /
  ONNX bge-small), so the same code runs locally and on Cloud Run with no
  extra API. The index is built at image build time and shipped in the image.
- **State.** A storage interface introduced in Part I: SQLite locally,
  Firestore adapter added in Part V (free tier, no server to run).
- **Real users.** Public Cloud Run URL serving a minimal chat page; app-level
  per-session rate limit and daily spend cap; admin/eval endpoints behind
  Cloud Run IAM. Secrets in Secret Manager.
- **Planted flaws** (guardy pattern) are present from Part I by design, so
  Part III finds them and Part IV fixes them, with numbers.

## 7. Structure (31 chapters + appendices)

Each chapter = one git tag `chNN` on the app repo. Tags are snapshots: never
moved or fast-forwarded once published (author's rule from harnessy); fixes
are cherry-picked onto the affected tags only with the author's OK.

**Part 0 — Start** · 0 What you'll build and how to read this book ·
1 From one API call to an app (provider interface, fake model, config)

**Part I — The agent** (harnessy) · 2 The agent loop · 3 Tools and schemas ·
4 Context windows and conversation state · 5 Sessions and memory (storage
interface) · 6 Limits, hooks and stopping

**Part II — Knowledge** (raggy) · 7 Why retrieval; naive RAG as a tool ·
8 Parsing and chunking the store's docs · 9 Embeddings and vector search ·
10 Hybrid search and reranking · 11 Grounded answers and citations

**Part III — Quality** (evally) · 12 Baseline and error analysis · 13 Test
datasets · 14 Code graders · 15 LLM-as-grader and checking the grader ·
16 Evals in CI as a regression gate

**Part IV — Security** (guardy) · 17 Threat model and the lethal trifecta ·
18 Direct and indirect prompt injection · 19 Tool abuse and data exfiltration ·
20 Input and output guardrails · 21 Least privilege and human approval ·
22 A red-team suite in CI

**Part V — Production** (shippy) · 23 Serving: FastAPI, streaming, timeouts,
retries · 24 Packaging, config and secrets (Dockerfile, Secret Manager) ·
25 Deploying to Cloud Run (build from source, Firestore, instances, budget
alert, teardown) · 26 Rate limits, gateway and cost · 27 Observability: logs,
traces, signals, alerts (OpenTelemetry → Cloud Trace / Logging) ·
28 Versioning and safe releases (Cloud Run revisions, traffic splitting,
canary, rollback) · 29 Quality in production and incident response (game day) ·
30 Launch: the production-readiness checklist (capstone)

**Appendices** · A Glossary · B All sources · C Model providers and keys ·
D Cost of running it (measured where possible) · E Other places to run it ·
F Where each part's material came from (credits to the five source courses)

## 8. Repo and publishing

- New repo `agentbook/` (name my call): `book/` (chapter Markdown),
  `app/` (the Python package), `tests/`, `evals/`, `deploy/`, `tools/`.
- Book site: **MkDocs Material on GitHub Pages**, same setup as
  ai-concepts-handbook (strict build, snippet checker that runs every code
  sample, link checker). A **PDF of the whole book** is generated in CI as a
  release artifact (tool left to the builder).
- CI: GitHub Actions runs tests, evals and the red-team suite on every push;
  from chapter 28, merges to main deploy a new Cloud Run revision via Workload
  Identity Federation (no long-lived keys) and shift traffic by canary (my call).
- The five source courses are not modified; the book links to them.
- GitHub repo `krishankant/agentbook`, public — created and pushed only after
  asking the author.

## 9. Verification

- **Light example runs** (author's change at approval): run only *new*
  examples plus a few basic ones per chapter that prove the point and supply
  the tutorial's shown output. Do not re-run the source courses' example
  suites or run large live-model grids. Outputs shown in the book come from
  those runs; anything not run is not shown as output.
- Per chapter tag: offline `pytest` green with no keys (fast, fake model).
- Part III/IV numbers come from small real runs (fake model for deterministic
  ones; a handful of recorded Ollama runs for live ones).
- Part V: one real deploy to the author's GCP project (asked first), curl and
  browser checks against the public URL, a canary + rollback performed for
  real, traces seen in Cloud Trace, then scale to zero / teardown.
- All links curl-checked; all Mermaid diagrams render in the MkDocs build.

## 10. Delivery

Built part by part, pausing after **Part 0 + Part I** for the author to review
depth and tone (as shippy did after chapters 00–03) before the rest.

## 11. Left to the builder

Exact library versions; embedding model choice within "small, CPU, in-process";
chunking parameters; the PDF tool; chapter length (full content, typically 6–10k words); which
real incidents illustrate each concept (must be real and linked); store data
and docs content; test layout.
