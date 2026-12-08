# Editorial audit: agentbook (Parts 0–IV)

Scope: every published chapter (ch00–ch22), the home page, README, `mkdocs.yml` and `FLAWS.md`, read against the code on `main` and each chapter's tag. Date: 2026-12-08. Branch: `review/editorial-pass`.

Priority key: **P1** means a reader learns something wrong or unsafe. **P2** means a reader is likely to be confused or misled by emphasis. **P3** is polish.

"Fixed" means the fix is on this branch. "Backlog" means the item is in [`backlog.md`](backlog.md).

## Whole-book findings

| # | Problem | Where | Priority | Status |
| --- | --- | --- | --- | --- |
| G1 | Publication status was inconsistent. The home page, ch00 and the README described Part V (ch23–30) as part of the book, and FLAWS.md listed P4 as "fixed in ch25", a chapter that doesn't exist. | `book/index.md`, ch00 §1 and the walk-through, README, `mkdocs.yml` `site_description`, FLAWS.md | P1 | Fixed: status admonitions, "planned" labels, a status column, P4 marked open |
| G2 | The clone URL was a placeholder. | index "How to use the code", ch00, README | P1 | Fixed: `https://github.com/krishankant/agentbook.git` |
| G3 | There was no single picture of the whole system. | index | P2 | Fixed: architecture map (implemented vs planned, dashed), caption, text equivalent and a component table |
| G4 | Part recaps ended without saying what the reader can now do, or what remains open. | ch06, ch11, ch16, ch22 recaps | P2 | Fixed: "You can now…" bridge and "The problem that remains" in all four |
| G5 | Most original diagrams have no caption and no text equivalent. | 31 of the 39 Mermaid blocks (8 have captions, all added in this pass); every chapter except ch10 has at least one | P2 | Backlog B-V1 |
| G6 | Mermaid text is small on phones when a diagram is wide. | index map, ch10, ch16 at 390 px | P3 | Partly fixed (layouts redrawn top-to-bottom); backlog B-V2 |
| G7 | A generated-content placeholder, `@@file kestrel/prompts/system@v1.md@@`, shipped unrendered: the strict build doesn't detect it. | ch04 §5.3 | P1 | Fixed: real listing, checked by `tools/check_listings.py`; build guard in backlog B-T4 |

## Chapter by chapter

### Part 0

**ch00 · What you'll build.** *Works:* concrete end state, honest cost section, walk-through of one request. *Problems:* §1 and the walk-through (steps 1, 8, 9) presented Part V features as existing (P1). Step 2 implied the input guard is always on, but it is optional and off by default (P2). *Fixed:* "What is published" admonition; planned items labelled; steps 2, 6 and 9 corrected. *Visuals:* links to the index map. *Depends on:* index.

**ch01 · From one API call to an app.** *Works:* small first program, four providers behind one interface, a fake model for tests. *Problems:* none that would mislead. The one diagram has no caption (G5). *Backlog:* B-V1.

### Part I: the agent

**ch02 · The agent loop.** *Works:* the ReAct framing, the real transcript objects, the runaway-loop example. *Problems:* §3.1 blurred "the model calls a tool" with the app executing it (P1 conceptual). §2's analogy and §3.4 implied every API is stateless and re-sent (P2). The chapter's code runs any tool the model names with no validation, but it wasn't marked as an insecure teaching stage (P1). *Fixed:* warning admonition linking ch03, ch06 and ch21; validate, authorise and execute spelled out; new §3.5 sequence diagram (validation, authorisation and limits, stop condition) with an annotated 7-row table; analogy qualified with a link to ch04 §3.7. *Depends on:* ch04 §3.7.

**ch03 · Tools and schemas.** *Works:* schema validation that the model can't skip; a clear error-as-result pattern. *Problems:* none found that mislead. The diagram has no caption. *Backlog:* B-V1, and B-C2 (a forward reference from §6 to ch21's authorisation).

**ch04 · Context windows.** *Works:* budget and trimmer, lost-in-the-middle and context-rot sources, prompts as versioned files. *Problems:* "the whole conversation is re-sent every call" was stated as universal (P1). Caching was mentioned as if it freed window space (P1). There was no account of prefill, the KV cache, prefix reuse, misses, or provider-held state (P1, the user's top priority). A raw `@@file@@` placeholder sat in §5.3 (G7). *Fixed:* new §3.6 (KV cache inside a call; prefix caching across calls; worked ~740 → ~790-token illustrative example; miss causes; links to the Anthropic, OpenAI, Gemini and vLLM docs); new §3.7 "Who keeps the conversation" (OpenAI `previous_response_id` and Conversations, Anthropic threads, ownership table); two diagrams with captions; strategy table row corrected; pitfalls, self-check 7–9, key terms and sources. *Depends on:* none; ch02 and ch05 link here.

**ch05 · Sessions and memory.** *Works:* SQLite session store, honest limits of summarisation. *Problems:* §3 could say that server-held conversation state is an alternative design (now covered in ch04 §3.7). *Backlog:* B-C3 (cross-link), B-V1.

**ch06 · Limits, hooks and stopping.** *Works:* step, token and time limits; hooks; audit log. *Problems:* the Part I recap had no bridge. *Fixed:* "You can now" bridge and "The problem that remains". *Backlog:* B-V1.

### Part II: knowledge

**ch07 · Why retrieval.** *Works:* the Air Canada example; naive RAG as a tool. *Problems:* none that mislead. *Backlog:* B-V1.

**ch08 · Parsing and chunking.** *Works:* measured recall trade-offs at equal token budget, with counts. *Problems:* none that mislead. *Backlog:* B-V1.

**ch09 · Embeddings and vector search.** *Works:* BGE vs keyword, with misses analysed. *Problems:* none that mislead. *Backlog:* B-V1.

**ch10 · Hybrid search and reranking.** *Works:* honest measurement, a reproducible retrieval eval. *Problems:* the opening sentence promised improvement that the measured results show only partly (P2). There was no numeric RRF example (P2). The diagram implied the reranker can fix any miss (P1 conceptual). *Fixed:* idea sentence and mixed-results paragraph; illustrative RRF table (B 0.03252, A 0.03227, D 0.01613, C 0.01587, arithmetic checked); diagram shows a dashed "never reaches the reranker" node and the optional reranker; new §3.4 "When each step is worth it"; timing note. *Verified:* recall reproduced at the `ch10` tag; a rerun gave 88 ms and 3 ms with identical recall.

**ch11 · Grounded answers and citations.** *Works:* checkable citations; the "nothing found" cut-off. *Problems:* the recap diagram mixed index-time and query-time steps. *Fixed:* index-time vs query-time pipeline with the optional rerank dashed, caption, text equivalent, bridge.

### Part III: quality

**ch12 · A baseline, and reading what the agent did.** *Works:* error analysis before metrics. *Problems:* it said the replay key covers "everything", but the key is sha256(model name, system, messages, tools) only; provider, `max_tokens`, model weights and adapter code are outside it (P1). *Fixed:* corrected wording; new "What replay does and doesn't test"; pitfall extended. *Backlog:* B-T2 (stricter key).

**ch13 · Test datasets.** *Works:* the leak check that caught held-out cases copied from the tuning set. *Problems:* none that mislead. *Backlog:* B-V1.

**ch14 · Code graders.** *Works:* "n/a is never a pass"; rates beside counts. *Problems:* none that mislead. *Backlog:* B-V1.

**ch15 · An LLM grader, and checking the grader.** *Works:* κ alongside agreement. *Problems:* 80% agreement read as accuracy on all 20 cases, when it is 12 of the 15 readable verdicts (P1). Coverage and the selection effect were missing (P1). *Fixed:* counts table; accuracy vs coverage; selection effect (4 of 5 unreadable cases hand-fail; readable-subset pass rate 6/15 vs 7/20); padded run 19/20 readable, 18/19 agree. All recomputed from `evals/runs/baseline.judge*.jsonl` and `evals/labels/baseline.csv`.

**ch16 · Evals in CI as a regression gate.** *Works:* the ratchet; two deliberate regressions. *Problems:* it claimed the provider is part of the cache key (false, P1). It didn't say that a model or provider change is invisible to replay (P1). *Fixed:* corrected; "third kind" of failure paragraph; Part III recap evaluation-loop diagram (record live vs replay in CI), counts in the ch15 row, bridge.

### Part IV: security

**ch17 · Threat model and the lethal trifecta.** *Works:* four lists; two numbers per attack. *Problems:* the worst-case node read as a general guarantee (P2). There was no trust-boundary picture showing a real authentication service vs Kestrel's simulated identity (P2). *Fixed:* qualified node and caveat; new §3.5 trust-boundary diagram with caption and text equivalent.

**ch18 · Direct and indirect prompt injection.** *Works:* before/after tables with counts. *Problems:* none that mislead. The 4-attempt categories deserve a small-sample note like ch21's. *Backlog:* B-C4.

**ch19 · Tool abuse and data exfiltration.** *Works:* the URL-exfiltration transcript. *Problems:* none that mislead. *Backlog:* B-C4, B-V1.

**ch20 · Input and output guardrails.** *Works:* a clear warning against relying on guardrail classifiers. *Problems:* none that mislead. *Backlog:* B-V1.

**ch21 · Least privilege and human approval.** *Works:* identity from outside the conversation; policy in code. *Problems:*
- `--customer` was presented as if it were authentication (P1).
- A paragraph claimed that "not your order" is fine without checking for an existence leak (P1). Verified: there is no leak. Missing and foreign orders get identical refusals.
- The approval scope was vague. Only `chat` installs approval, and approval is asked before the policy check (P1).
- The confirmation prompt printed model-written text raw: terminal escape injection, CWE-150 (P1, a verified vulnerability).
- 0/24 was given without its sample limit (P2).

*Fixed:*
- Warning admonition (simulation, OWASP link).
- Leak analysis plus test `test_start_return_refuses_other_customers_orders_like_missing_ones`.
- "Where approval applies" section.
- `kestrel/security/approval.py` `shown()` escapes C* categories, quotes and backslashes, and truncates at 200 characters, with three tests.
- Labelled "Correction after publication" note. Listings at the `ch21` tag are unchanged.
- Rule of three (3/24 ≈ 12%).
- Pitfalls, self-check and sources.

**ch22 · A red-team suite in CI.** *Works:* the suite runs on every change, offline. *Problems:* it didn't distinguish deterministic wrappers, compromised-model simulation and recorded live runs (P1). A green suite read as a security proof (P1). *Fixed:* "Three kinds of test" table and limits; intro reworded; pitfalls; recap bridge and an "open" list (P4).

## Dependencies between fixes

- ch02 §3.5 and §2 link to ch04 §3.7, so ch04 had to land first.
- ch16's "third kind" relies on ch12's description of the key.
- The index map is linked from ch00 and from the four part recaps.
- ch21's correction note references the backlog (B-T1) and the three new tests.
- FLAWS.md P4 status must match the ch22 recap and the index.
