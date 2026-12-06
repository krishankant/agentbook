# From API call to production: building an AI agent

You have called a language model from code. You sent a prompt, got text back, maybe printed it. Now someone wants that to become **an agent that real customers talk to**: it should look up their orders, answer from the company's own documents, refuse what it shouldn't do, keep working when the model provider is slow, and run on a server where you can see what it is doing.

This book takes you there with one app, built one chapter at a time.

## What you will have at the end

A support agent for **Kestrel Outfitters**, a made-up outdoor-gear shop, running on **Google Cloud Run** at a public address, that:

- holds a conversation and remembers it between visits;
- uses tools to look up orders, check stock, start returns and hand over to a person;
- answers policy questions from the shop's documents, citing the passage it used;
- is measured by an evaluation suite that runs on every change and blocks changes that make it worse;
- has been attacked on purpose and hardened against prompt injection, data theft and tool abuse;
- is rate-limited, cost-capped, traced and logged, and is released in small, reversible steps.

Every line of that app is written in this book. Nothing comes from an agent framework: you use the model providers' official SDKs and the Python standard library, plus a few focused libraries you will meet when they are needed. When you finish, you will be able to read every line of what runs in production and explain why it is there.

## How the book is organised

| Part | Chapters | What the app gains |
| --- | --- | --- |
| **0 · Start** | 0–1 | One model call behind an interface that works with any provider, and a fake model for testing |
| **I · The agent** | 2–6 | The agent loop, tools, a context budget, saved sessions, and limits that stop it safely |
| **II · Knowledge** | 7–11 | Retrieval over the shop's documents: parsing, chunking, embeddings, hybrid search, reranking, cited answers |
| **III · Quality** | 12–16 | Error analysis, test datasets, code graders, model graders, and evals that gate every change |
| **IV · Security** | 17–22 | A threat model, real attacks against our own agent, guardrails, least privilege, a red-team suite |
| **V · Production** | 23–30 | An HTTP service, packaging, Cloud Run, rate limits and cost, tracing and alerts, safe releases, incidents, launch |

Each chapter follows the same five steps: **the idea in one sentence**, **an everyday analogy** (and where it stops working), **the general architecture** that applies to any LLM app, **a real, publicly reported example** with a link to the source, and then **the build step** on Kestrel with the exact commands and the output they print. Every chapter also follows **one specific case** from start to finish, ends with a **self-check**, a list of **key terms**, and the **sources** it relied on.

## How to use the code

The app lives in the same repository as this book. Every chapter ends with a git tag, so you can jump to the code exactly as it is at the end of any chapter:

```bash
git clone <this repository>
cd agentbook
git checkout ch03        # the app as it is at the end of chapter 3
uv sync
uv run pytest -q         # passes at every tag, with no API key
```

`main` always holds the latest chapter. The tags never move.

## What costs money

**Nothing, until Part V.** Every test runs against a fake model that needs no key and gives the same answer every time. When you want a real model on your laptop, the book uses [Ollama](https://ollama.com), which is free and runs locally. Part V deploys to Google Cloud and calls a hosted model, which needs a Google Cloud account with billing enabled and a model API key. Every deploy step in Part V comes with a budget alert, a cap on how many servers can start, and the command that deletes everything again.

## Where to start

If you have never built an agent, start at [chapter 0](part0/ch00-what-you-build.md) and read in order: each chapter builds on the code of the one before. If you already know a part well, you can check out the tag before it and skip ahead, but read the chapter's recap at the end of each part so you know what the code expects.
