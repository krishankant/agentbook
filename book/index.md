# From API call to production: building an AI agent

You have called a language model from code. You sent a prompt, got text back, maybe printed it. Now someone wants that to become **an agent that real customers talk to**. It should look up their orders, answer from the company's own documents, refuse what it shouldn't do, keep working when the model provider is slow, and run on a server where you can see what it is doing.

This book takes you there with one app, built one chapter at a time.

!!! info "Publication status"
    **Published: Parts 0–IV and chapters 23–29**, with code at git tags `ch00` to `ch29`.

    **Being written: the last chapter of Part V, chapter 30** (launch). Where earlier chapters mention those, they describe the plan.

## What you can build now

By the end of chapter 22 you have a support agent for **Kestrel Outfitters**, a made-up outdoor-gear shop, that runs on your own machine from the command line, offline by default. It:

- holds a conversation and saves it between visits (in a local SQLite database);
- uses tools to look up orders, check stock, start returns and hand over to a person, with step, token and time limits;
- answers policy questions from the shop's documents, citing the passage it used, with hybrid search and an optional reranker;
- is measured by an evaluation suite with code graders, a checked LLM grader, and a regression gate that runs in CI on recorded model responses;
- has been attacked on purpose (prompt injection, data exfiltration, tool abuse) and hardened: an output guard, tools that act only for the signed-in customer, the returns policy in code, confirmation before a return, and a red-team suite gated in CI.

It runs against a fake model with no API key, against a free local model through [Ollama](https://ollama.com), or against a hosted model if you have a key.

## Part V: production

[Chapter 23](part5/ch23-serving.md) puts the agent behind an HTTP service with a chat page, streaming, retries and real sign-in, and fixes P4. [Chapter 24](part5/ch24-packaging-config-secrets.md) packages it, [chapter 25](part5/ch25-deploy-cloud-run.md) runs it on **Google Cloud Run**, [chapter 26](part5/ch26-rate-limits-cost.md) adds rate limits and a daily cost cap, [chapter 27](part5/ch27-observability.md) adds traces, logs and alerts, [chapter 28](part5/ch28-safe-releases.md) releases changes in small, reversible steps, and [chapter 29](part5/ch29-prod-quality-incidents.md) collects feedback and rehearses an incident. Chapter 30, being written, launches. Until those chapters are published, read anything the earlier chapters say about them as intent, not something you can run.

## The whole system on one page

The map below shows the major components and which chapters build them. Every box exists in the code at `ch29`. Arrows show requests and data. The table after the map gives the detail.

```mermaid
flowchart LR
    subgraph IN["entry"]
        direction TB
        C(["customer"])
        CLI["kestrel ask / chat<br/>command line<br/>ch. 1, 5"]
        WEB["web service, sign-in<br/>ch. 23; on Cloud Run<br/>ch. 25"]
        ID["identity: signed cookie<br/>ch. 23; CLI flag, ch. 21"]
    end
    LOOP["orchestrator:<br/>the agent loop<br/>context, limits, hooks<br/>ch. 2–6"]
    subgraph USE["what the loop uses"]
        direction TB
        MODEL["model interface<br/>fake, Ollama,<br/>Anthropic, OpenAI<br/>ch. 1, behind a<br/>spend-cap gateway, ch. 26"]
        TOOLS["store tools<br/>policy, approval<br/>ch. 3, 21"]
        SEARCH["search_docs,<br/>retrieval<br/>ch. 7–11"]
        SESS[("sessions<br/>SQLite, ch. 5")]
        GUARD["output guard<br/>ch. 20"]
    end
    subgraph AROUND["around it"]
        direction TB
        CHECKS["evals, attack suite,<br/>CI gates<br/>ch. 12–22"]
        OBS["traces, logs,<br/>signals, alerts<br/>ch. 27"]
        OPS["canary releases, rollback,<br/>game day, runbook<br/>ch. 28–29"]
    end
    C --> CLI
    C --> WEB
    CLI --> LOOP
    WEB --> LOOP
    ID --> LOOP
    LOOP <--> MODEL
    LOOP --> TOOLS
    LOOP --> SEARCH
    LOOP <--> SESS
    LOOP --> GUARD
    CHECKS -. "replay and attack" .-> LOOP
    LOOP -- "spans, log lines" --> OBS
    CHECKS -- "gate every release" --> OPS
```

*Figure: Kestrel's architecture at `ch29`. In words: a customer uses the command line or the web service (chapter 23), which signs customers in with an emailed code and keeps each conversation under its owner. Either one runs the orchestrator, the agent loop. The loop calls a model through one interface (a fake model, Ollama, Anthropic or OpenAI), behind a gateway that prices each call and stops at a daily spend cap (chapter 26). It runs the tools the model asks for. The store tools act only for the customer named by a simulated sign-in, apply the returns policy in code, and in `kestrel chat` ask before starting a return. `search_docs` queries an index of the shop's documents. Conversations are saved in SQLite, or in Firestore on Cloud Run (chapter 25). An output guard checks every reply. Evaluations and attacks run the same loop on recorded or simulated model responses, and gate every change in CI. The web service rate-limits each person (chapter 26). Every question leaves a trace and one log line, which feed signals and alerts (chapter 27). Every release goes out as a canary, behind a smoke test, with a one-command rollback (chapter 28).*

| Component | Where in the code | Chapters | Status at `ch29` |
| --- | --- | --- | --- |
| Command line (`ask`, `chat`, `search`, `index`, `eval`, `attack`, `serve`, `sessions`) | `kestrel/cli.py` | 1–23 | built |
| Orchestrator: loop, context budget, limits, hooks, audit log | `kestrel/loop.py`, `context.py`, `hooks.py` | 2, 4, 6 | built |
| Model interface and adapters | `kestrel/models/` | 1 | built (fake, Ollama, Anthropic, OpenAI) |
| Store tools and tool registry | `kestrel/tools.py` | 3, 21 | built |
| Session storage | `kestrel/storage.py`, `kestrel/storage_firestore.py` | 5, 23, 25 | built: SQLite locally, Firestore on Cloud Run; keyed by owner (P4 fixed, ch. 23) |
| Retrieval: chunks, BM25, vectors, fusion, reranker, citations | `kestrel/knowledge/` | 7–11 | built |
| Evaluation: dataset, record/replay, graders, judge, gate | `kestrel/evals/`, `evals/` | 12–16 | built |
| Security: attacks, compromised model, guards, identity, approval, red-team gate | `kestrel/security/` | 17–23 | built; approval over the web waits for a Confirm request (ch. 23) |
| CI | `.github/workflows/ci.yml` | 16, 22 | built |
| HTTP service: streaming, retries, sign-in, chat page | `kestrel/web/`, `kestrel/resilience.py` | 23 | built |
| Packaging: image, settings checked at start, secrets from the environment | `Dockerfile`, `.dockerignore`, `kestrel/config.py` | 24 | built (image simulated; first real build in ch. 25) |
| Cloud Run, Firestore, budget, teardown | `deploy/`, `kestrel/storage_firestore.py` | 25 | built; deployed and checked live |
| Rate limits, model gateway, daily spend cap | `kestrel/limits.py`, `kestrel/gateway.py` | 26 | built; checked live |
| Traces, structured logs, log metrics, alerts | `kestrel/telemetry.py`, `deploy/alerts.sh` | 27 | built; checked live |
| Canary releases, smoke test, rollback, keyless CI deploys | `deploy/release.sh`, `kestrel/ops/smoke.py`, `deploy/wif.sh` | 28 | built; canary and rollback run live, CI deploys off |
| Feedback, review sample, game day, runbook, postmortem | `/feedback`, `kestrel/ops/review.py`, `kestrel/ops/faults.py`, `docs/runbook.md` | 29 | built; game day run live |

Each part's recap ([I](part1/ch06-limits-hooks.md#7-part-i-recap-the-agent-so-far), [II](part2/ch11-grounded-citations.md#7-part-ii-recap-kestrels-knowledge), [III](part3/ch16-ci-gate.md#7-part-iii-recap-measuring-kestrel), [IV](part4/ch22-red-team-ci.md#7-part-iv-recap)) says which of these boxes that part added.

Every line of the app is written in this book. Nothing comes from an agent framework: you use the model providers' official SDKs and the Python standard library, plus a few focused libraries you meet when they are needed. When you finish, you can read every line of what runs and explain why it is there.

## How the book is organised

| Part | Chapters | What the app gains | Status |
| --- | --- | --- | --- |
| **0 · Start** | 0–1 | One model call behind an interface that works with any provider, and a fake model for testing | published |
| **I · The agent** | 2–6 | The agent loop, tools, a context budget, saved sessions, and limits that stop it safely | published |
| **II · Knowledge** | 7–11 | Retrieval over the shop's documents: parsing, chunking, embeddings, hybrid search, reranking, cited answers | published |
| **III · Quality** | 12–16 | Error analysis, test datasets, code graders, model graders, and evals that gate every change | published |
| **IV · Security** | 17–22 | A threat model, real attacks against our own agent, guardrails, least privilege, a red-team suite | published |
| **V · Production** | 23–30 | An HTTP service, packaging, Cloud Run, rate limits and cost, tracing and alerts, safe releases, incidents, launch | 23–25 published; 26–30 being written |

Most chapters follow the same five steps: **the idea in one sentence**, **an everyday analogy** (and where it stops working), **the general architecture** that applies to any LLM app, **a real, publicly reported example** with a link to the source, and then **the build step** on Kestrel with the exact commands and the output they printed. Every chapter also follows **one specific case** from start to finish, and ends with a **self-check**, a list of **key terms**, and the **sources** it relied on.

## How to use the code

The app lives in the same repository as this book. Every chapter ends with a git tag, so you can jump to the code exactly as it is at the end of any chapter:

```bash
git clone https://github.com/krishankant/agentbook.git
cd agentbook
git checkout ch03        # the app as it is at the end of chapter 3
uv sync
uv run pytest -q         # passes at every tag, with no API key
```

`main` holds the latest published chapter, plus any corrections made after publication. Each correction is described in the chapter it affects. The tags never move.

## What costs money

**Nothing in the published chapters.** Every test runs against a fake model that needs no key and gives the same answer every time. When you want a real model on your laptop, the book uses [Ollama](https://ollama.com), which is free and runs locally. Using a hosted model (Anthropic or OpenAI) is optional and needs your own API key. Part V deploys to Google Cloud, which needs an account with billing enabled. Chapter 25 sets a budget alert, a cap on how many servers can start, and the command that deletes everything again, and chapter 26 adds a daily cap on model spending.

## Where to start

If you have never built an agent, start at [chapter 0](part0/ch00-what-you-build.md) and read in order: each chapter builds on the code of the one before. If you already know a part well, you can check out the tag before it and skip ahead, but read the recap at the end of each part so you know what the code expects.
