# From API call to production: building an AI agent

You have called a language model from code. You sent a prompt, got text back, maybe printed it. Now someone wants that to become **an agent that real customers talk to**. It should look up their orders, answer from the company's own documents, refuse what it shouldn't do, keep working when the model provider is slow, and run on a server where you can see what it is doing.

This book takes you there with one app, built one chapter at a time.

!!! info "Publication status"
    **Published: Parts 0–IV, chapters 0–22.** Each chapter has its code at a git tag, from `ch00` to `ch22`.

    **Planned, not yet written: Part V, chapters 23–30** (an HTTP service, Cloud Run, rate limits and cost, tracing, safe releases). No Part V code exists yet. Where earlier chapters mention Part V, they describe the plan.

## What you can build now

By the end of chapter 22 you have a support agent for **Kestrel Outfitters**, a made-up outdoor-gear shop, that runs on your own machine from the command line, offline by default. It:

- holds a conversation and saves it between visits (in a local SQLite database);
- uses tools to look up orders, check stock, start returns and hand over to a person, with step, token and time limits;
- answers policy questions from the shop's documents, citing the passage it used, with hybrid search and an optional reranker;
- is measured by an evaluation suite with code graders, a checked LLM grader, and a regression gate that runs in CI on recorded model responses;
- has been attacked on purpose (prompt injection, data exfiltration, tool abuse) and hardened: an output guard, tools that act only for the signed-in customer, the returns policy in code, confirmation before a return, and a red-team suite gated in CI.

It runs against a fake model with no API key, against a free local model through [Ollama](https://ollama.com), or against a hosted model if you have a key.

## What Part V will add (planned)

Part V is planned to put the same agent behind an HTTP service on **Google Cloud Run**, add rate limits and a cost cap, tracing, logs and alerts, and release changes in small, reversible steps. Until those chapters are published, read anything the earlier chapters say about Part V as intent, not something you can run.

## The whole system on one page

The map below shows the major components and which chapters build them. Solid boxes exist in the code at `ch22`. Dashed boxes, labelled *planned*, don't exist yet. Arrows show requests and data. The table after the map gives the detail.

```mermaid
flowchart LR
    subgraph IN["entry"]
        direction TB
        C(["customer"])
        CLI["kestrel ask / chat<br/>command line<br/>ch. 1, 5"]
        WEB["web service<br/>on Cloud Run<br/>planned, Part V"]
        ID["identity: customer flag<br/>simulated, ch. 21"]
    end
    LOOP["orchestrator:<br/>the agent loop<br/>context, limits, hooks<br/>ch. 2–6"]
    subgraph USE["what the loop uses"]
        direction TB
        MODEL["model interface<br/>fake, Ollama,<br/>Anthropic, OpenAI<br/>ch. 1"]
        TOOLS["store tools<br/>policy, approval<br/>ch. 3, 21"]
        SEARCH["search_docs,<br/>retrieval<br/>ch. 7–11"]
        SESS[("sessions<br/>SQLite, ch. 5")]
        GUARD["output guard<br/>ch. 20"]
    end
    subgraph AROUND["around it"]
        direction TB
        CHECKS["evals, attack suite,<br/>CI gates<br/>ch. 12–22"]
        OPS["tracing, rate limits,<br/>cost caps, releases<br/>planned, Part V"]
    end
    C --> CLI
    C -.-> WEB
    CLI --> LOOP
    WEB -.-> LOOP
    ID --> LOOP
    LOOP <--> MODEL
    LOOP --> TOOLS
    LOOP --> SEARCH
    LOOP <--> SESS
    LOOP --> GUARD
    CHECKS -. "replay and attack" .-> LOOP
    LOOP -.-> OPS
    classDef planned stroke-dasharray: 6 4
    class WEB,OPS planned
```

*Figure: Kestrel's architecture at `ch22`. In words: a customer uses the command line, which runs the orchestrator, the agent loop. The loop calls a model through one interface (a fake model, Ollama, Anthropic or OpenAI) and runs the tools the model asks for. The store tools act only for the customer named by a simulated sign-in, apply the returns policy in code, and in `kestrel chat` ask before starting a return. `search_docs` queries an index of the shop's documents. Conversations are saved in SQLite. An output guard checks every reply. Evaluations and attacks run the same loop on recorded or simulated model responses, and gate every change in CI. Dashed and planned for Part V: a web service on Cloud Run, and tracing, rate limits, cost caps and staged releases.*

| Component | Where in the code | Chapters | Status at `ch22` |
| --- | --- | --- | --- |
| Command line (`ask`, `chat`, `search`, `index`, `eval`, `attack`) | `kestrel/cli.py` | 1–22 | built |
| Orchestrator: loop, context budget, limits, hooks, audit log | `kestrel/loop.py`, `context.py`, `hooks.py` | 2, 4, 6 | built |
| Model interface and adapters | `kestrel/models/` | 1 | built (fake, Ollama, Anthropic, OpenAI) |
| Store tools and tool registry | `kestrel/tools.py` | 3, 21 | built |
| Session storage | `kestrel/storage.py` | 5 | built (SQLite); a shared store is planned for Part V |
| Retrieval: chunks, BM25, vectors, fusion, reranker, citations | `kestrel/knowledge/` | 7–11 | built |
| Evaluation: dataset, record/replay, graders, judge, gate | `kestrel/evals/`, `evals/` | 12–16 | built |
| Security: attacks, compromised model, guards, identity, approval, red-team gate | `kestrel/security/` | 17–22 | built; identity is simulated (`--customer`) |
| CI | `.github/workflows/ci.yml` | 16, 22 | built |
| HTTP service on Cloud Run, shared session store (P4, sessions found by id alone, is planned to close here); how real users sign in is still to be designed | none yet | Part V | planned |
| Tracing, logs, alerts, rate limits, cost caps, staged releases | none yet | Part V | planned |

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
| **V · Production** | 23–30 | An HTTP service, packaging, Cloud Run, rate limits and cost, tracing and alerts, safe releases, incidents, launch | planned |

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

**Nothing in the published chapters.** Every test runs against a fake model that needs no key and gives the same answer every time. When you want a real model on your laptop, the book uses [Ollama](https://ollama.com), which is free and runs locally. Using a hosted model (Anthropic or OpenAI) is optional and needs your own API key. Part V, when it is published, will deploy to Google Cloud, which needs an account with billing enabled. Its plan includes a budget alert, a cap on how many servers can start, and the command that deletes everything again.

## Where to start

If you have never built an agent, start at [chapter 0](part0/ch00-what-you-build.md) and read in order: each chapter builds on the code of the one before. If you already know a part well, you can check out the tag before it and skip ahead, but read the recap at the end of each part so you know what the code expects.
