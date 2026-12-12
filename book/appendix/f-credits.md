# F · Where each part's material came from

This book combines five courses into one story, built on one app. Each course used its own lab app. The book moved their best material into Kestrel, so that you see the pieces meet: the retriever the agent calls as a tool, the evaluations that gate the guardrails, the traces that show a failure in production.

| Part | Source course | What came from it |
|---|---|---|
| I · The agent (ch. 2–6) | [harnessy](https://github.com/krishankant/harnessy) | the agent loop, tools and schemas, context, sessions, limits and hooks; the rule that a chapter's tag is a snapshot that never moves |
| II · Knowledge (ch. 7–11) | [raggy](https://github.com/krishankant/raggy) | retrieval as a tool, chunking, embeddings, hybrid search and reranking, grounded answers with citations |
| III · Quality (ch. 12–16) | [evally](https://github.com/krishankant/evally) | error analysis, test datasets, code and model graders, the CI gate; recorded model answers that replay for free; the Bramble Books tools (order lookup, stock, returns, handoff) |
| IV · Security (ch. 17–22) | [guardy](https://github.com/krishankant/guardy) | the threat model, prompt injection, tool abuse and exfiltration, guardrails, least privilege, the red team in CI; the Kestrel Outfitters shop itself; planted flaws that later chapters find and fix |
| V · Production (ch. 23–30) | [shippy](https://github.com/krishankant/shippy) | serving, packaging and secrets, deployment, rate limits and cost, observability, safe releases, incidents, launch; the fake model with fault injection |

Chapters 0 and 1 are new for this book. So is every join between the parts: the courses each taught their subject on its own app, and the book's contribution is one app that has all of it.

Every course is open: read it for more depth on its part.
