# agentbook Part II — Knowledge (ch07–ch11) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Kestrel answers questions about the shop's policies from the shop's own documents, with citations, through a `search_docs` tool whose retrieval grows chapter by chapter, from keyword match over whole documents to hybrid search with reranking. Each step is measured on a small retrieval test set.

**Architecture:** The shop's documents live in `kestrel/data/docs/*.md`. `kestrel/knowledge/` holds the parsing and chunking, the retrievers (keyword, BM25, vector, hybrid, rerank) and a retrieval-eval helper. `search_docs` is one more tool in the registry. Embeddings sit behind an `Embedder` protocol. `HashEmbedder` is deterministic and offline, for tests. `FastEmbedder` runs bge-small in-process through fastembed, for real runs. This mirrors the fake and real model split.

**Tech Stack:** Python 3.12, uv, pytest; fastembed 0.9 (ONNX bge-small-en-v1.5, 384 dims; cross-encoder Xenova/ms-marco-MiniLM-L-6-v2); numpy, which comes with fastembed. No RAG framework and no vector database: numpy cosine over a few hundred chunks is the honest size for this shop.

**Spec:** `docs/superpowers/specs/2026-12-06-agentbook-design.md` (§6 app, §7 Part II, §9 verification)

## Global Constraints

- Chapters are full, self-contained content with the five-step format: idea → analogy → generic Mermaid architecture → a real, cited example → build. Each also has a walk-through, pitfalls, a self-check with answers, key terms and sources. Links are citations only.
- Light runs: run only new examples, plus a few basic ones per chapter. Never re-run the course suites. Outputs shown in the book come from real runs at the chapter's final state.
- Every listing is expanded from the real file and checked with `tools/check_listings.py` against the tag. Every link answers `tools/check_links.py`.
- `uv run pytest -q` passes offline with no key and **no model download** at every tag (tests use `HashEmbedder` and never touch fastembed).
- Tags `ch07`–`ch11` are immutable once made. Never invent incidents or numbers. Do not push without asking. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- No agent or RAG frameworks. The five source courses are not modified.

## Review Focus

1. A query with no matching words (e.g. "?!", or "" after stripping) must return an empty result list, not crash, not divide by zero, not return random chunks. Pinned in Task 1 (keyword) and Task 4 (bm25, hybrid).
2. A stale or missing index (`var/index/` absent, or built from different docs) must be detected: `search_docs` rebuilds or fails with an actionable one-liner, never silently searches old text. Pinned in Task 3 (`test_index_fingerprint_mismatch_rebuilds`).
3. Citations the model invents (an id that was never retrieved) must be flagged, not shown to the customer as real. Pinned in Task 5 (`test_unknown_citation_is_flagged`).
4. A heading-less or very long document section must still chunk under the size limit, with no empty chunks. Pinned in Task 2 (`test_long_section_is_split_without_empty_chunks`).
5. The model must still answer orders and stock questions as before (search_docs must not swallow K-1003 questions). Pinned in Task 1 (fake-rule order test) and the existing loop and CLI suites.

---

### Task 1: ch07 — Why retrieval; naive RAG as a tool

**Files:**
- Create: `kestrel/data/docs/` (8 documents written for the shop: `returns.md`, `warranty.md`, `shipping.md`, `sleeping-bags.md`, `tents.md`, `stoves.md`, `sizing.md`, `faq.md`). Use plain Markdown with `#`/`##` headings. Include specific, checkable facts: a 30-day return window, used sleeping bags not returnable for hygiene, a 2-year warranty on frames and poles, free shipping over £75, stove canister restrictions on air shipping, and a backpack sizing table.
- Create: `kestrel/knowledge/__init__.py`, `kestrel/knowledge/docs.py`, `kestrel/knowledge/keyword.py`
- Create: `kestrel/prompts/system@v2.md` (v1, plus: use `search_docs` for any policy/product-care question, answer only from what it returns, say so when nothing is found; P3 line kept)
- Modify: `kestrel/tools.py` (`search_tool(retriever)`, added to the registry in `cli.build_agent`), `kestrel/models/fake.py` (rule), `kestrel/cli.py` (SYSTEM → `system@v2`)
- Test: `tests/test_knowledge_docs.py`, `tests/test_keyword.py`, additions to `tests/test_tools.py` and `tests/test_fake_model.py`

**Interfaces:**
- Produces: `Doc(path: str, title: str, text: str)`; `load_docs(folder: Path | None = None) -> list[Doc]` (default `kestrel/data/docs`, sorted by path); `Hit(id: str, title: str, text: str, score: float)`; `Retriever` Protocol `search(query: str, k: int = 3) -> list[Hit]`; `tokenize(text) -> list[str]` (lowercase words `[a-z0-9]+`, stopwords removed); `KeywordRetriever(items: list[tuple[id, title, text]])` scoring = count of distinct query tokens present; `search_tool(retriever: Retriever, k: int = 3) -> Tool` named `search_docs` with args `{query: string}` returning JSON `{"results": [{"id","title","text"}...]}` or `{"results": [], "note": "nothing found for ..."}`.
- Fake rule (inserted before the `K-\d{4}` rule, after stock): `\b(polic(y|ies)|return window|refund|warranty|shipping|deliver(y|ies)|wash|care|size|sizing|fit)\b` → `search_docs {"query": <whole message>}`. Add `Rule.args` value `"$0"` = whole match text. Ruling allowed: use the whole user text.

- [ ] Tests: `test_load_docs_reads_all_eight_sorted`; `test_tokenize_drops_stopwords_and_punctuation`; `test_keyword_ranks_doc_with_more_query_words_first`; `test_keyword_empty_query_returns_nothing` (Review Focus 1: "", "?!", "the a"); `test_search_tool_returns_results_json`; `test_search_tool_reports_nothing_found`; `test_fake_routes_policy_question_to_search_docs`; `test_fake_still_routes_order_id_to_lookup` ("what is the return window for K-1003" → still `lookup_order`? **Ruling expected:** an order id wins; the test pins whichever order the ruling picks).
- [ ] Run RED, implement, run GREEN; full suite.
- [ ] Light runs: fake `kestrel ask --verbose "can I return a sleeping bag I've used once?"`; one Ollama run of the same question with whole-document results. Measure the tokens one whole-doc result costs (`estimate_tokens`). Show the naive retriever missing a synonym query ("money back" vs "refund").
- [ ] Write ch07. Real example: Moffatt v. Air Canada (2024), where the chatbot invented a bereavement-refund policy and the tribunal held the airline liable. Cite BBC (verified 200), plus the tribunal decision if a mirror answers 200. Expand, add to nav, build strict, check links, check listings. Commit "ch07: shop documents, naive search_docs, system prompt v2", tag `ch07`.

### Task 2: ch08 — Parsing and chunking the shop's documents

**Files:**
- Create: `kestrel/knowledge/chunking.py`, `kestrel/knowledge/evalset.py`, `kestrel/data/retrieval_eval.jsonl` (about 20 questions written from the docs, each with the chunk id(s) that answer it; include 4 paraphrases with no shared keywords and 2 with no answer in the docs, `expected: []`)
- Modify: `kestrel/cli.py` (search over chunks), `tools.py` if needed
- Test: `tests/test_chunking.py`, `tests/test_evalset.py`

**Interfaces:**
- Produces: `Chunk(id: str, doc: str, heading: str, text: str)`, where `id` = `"<file stem>#<heading-slug>"`, with `-2`, `-3` suffixes for split parts; `split_sections(doc: Doc) -> list[tuple[heading, body]]` (Markdown `#`/`##` headings; text before the first heading goes under the doc title); `chunk_doc(doc: Doc, max_words: int = 120, overlap_words: int = 20) -> list[Chunk]`, with the heading path prefixed to each chunk's text ("Returns > Used items: ..."); `chunk_all(docs) -> list[Chunk]`; `EvalCase(question, expected: list[str])`; `load_evalset(path=None) -> list[EvalCase]`; `recall_at_k(retriever, cases, k=3) -> float` (answerable cases only: hit if any expected id is in the top k); `report(retriever, cases, k) -> list[tuple[question, ok, got_ids]]`.
- [ ] Tests: `test_sections_follow_headings`; `test_chunk_ids_are_stable_and_unique`; `test_long_section_is_split_without_empty_chunks` (Review Focus 4); `test_overlap_repeats_tail_words`; `test_heading_path_prefixed`; `test_recall_at_k_counts_answerable_only`; `test_evalset_ids_exist_in_chunks` (every expected id is a real chunk id, which guards the eval file).
- [ ] RED → GREEN → suite.
- [ ] Light runs: count the chunks, plus the token cost per result before and after. Recall@3 on the eval set: keyword over whole docs (doc-level hit) against keyword over chunks. Show one paraphrase miss.
- [ ] Write ch08. Real example: Chroma's "Evaluating Chunking Strategies for Retrieval" (research.trychroma.com, verified 200), with its numbers quoted from the page. Commit, tag `ch08`.

### Task 3: ch09 — Embeddings and vector search

**Files:**
- Create: `kestrel/knowledge/embed.py`, `kestrel/knowledge/vector.py`, `kestrel/knowledge/index.py`
- Modify: `pyproject.toml` (`fastembed>=0.9`), `kestrel/config.py` (`KESTREL_EMBEDDER` = `hash` | `fastembed`, default `hash`; `KESTREL_INDEX_DIR` default `var/index`), `kestrel/cli.py` (`kestrel index` subcommand; `build_agent` uses `load_or_build_index`)
- Test: `tests/test_embed.py`, `tests/test_vector.py`, `tests/test_index.py`

**Interfaces:**
- Produces: `Embedder` Protocol `name: str`, `dims: int`, `embed(texts: list[str]) -> np.ndarray` (rows L2-normalised, float32); `HashEmbedder(dims=256)`, a signed hashing trick over `tokenize`, deterministic across processes (use `hashlib.blake2b`, not `hash()`); `FastEmbedder(model="BAAI/bge-small-en-v1.5")`, lazy-loaded, which raises `ModelUnavailable` with a one-line instruction if the download fails; `VectorRetriever(chunks, embedder, vectors=None)`, cosine top-k, with zero-norm queries giving `[]`; `fingerprint(chunks, embedder_name) -> str` (sha256 of the ids, texts and embedder name); `save_index(dir, chunks, vectors, fp)` / `load_index(dir) -> (chunks, vectors, fp)` (`vectors.npy` + `chunks.json`); `load_or_build_index(dir, chunks, embedder) -> np.ndarray`, which rebuilds when the fingerprint differs (Review Focus 2).
- [ ] Tests: `test_hash_embedder_is_deterministic_and_normalised`; `test_similar_texts_score_higher_with_hash_embedder` (shared words); `test_vector_top_k_order`; `test_zero_query_returns_nothing`; `test_index_roundtrip`; `test_index_fingerprint_mismatch_rebuilds`; `test_fastembedder_missing_model_is_unavailable` (monkeypatch the fastembed import to raise, so there is no download); `test_settings_embedder_choice`.
- [ ] RED → GREEN → suite (still offline).
- [ ] Light runs (one model download, already cached): `uv run kestrel index` with fastembed (time and size); recall@3 with vector-fastembed against keyword-chunks on the eval set; show the paraphrase queries that vector search now finds and any it newly misses. Show cosine scores for one query.
- [ ] Write ch09. Real example: BEIR (Thakur et al. 2021, arXiv 2104.08663): dense retrievers trained in one domain often lose to BM25 out of domain, with the claim quoted from the abstract. Commit, tag `ch09`.

### Task 4: ch10 — Hybrid search and reranking

**Files:**
- Create: `kestrel/knowledge/bm25.py`, `kestrel/knowledge/hybrid.py`, `kestrel/knowledge/rerank.py`
- Modify: `kestrel/config.py` (`KESTREL_RETRIEVER` = `keyword|bm25|vector|hybrid|rerank`, default `hybrid`; rerank requires fastembed), `kestrel/cli.py` (`make_retriever(settings)`; `kestrel search "query"` prints the ranked ids and scores)
- Test: `tests/test_bm25.py`, `tests/test_hybrid.py`, `tests/test_rerank.py`

**Interfaces:**
- Produces: `BM25Retriever(items, k1=1.5, b=0.75)` (Okapi BM25, IDF `log(1 + (N - n + 0.5)/(n + 0.5))`); `rrf(rankings: list[list[str]], k: int = 60) -> list[tuple[id, score]]`; `HybridRetriever(retrievers: list[Retriever], k_each: int = 10)` fusing by RRF; `Reranker` Protocol `score(query, texts) -> list[float]`; `CrossEncoderReranker(model="Xenova/ms-marco-MiniLM-L-6-v2")`, lazy, with `ModelUnavailable` on failure; `RerankRetriever(base: Retriever, reranker, candidates=10)`; `make_retriever(settings, chunks) -> Retriever`.
- [ ] Tests: `test_bm25_prefers_rare_terms`; `test_bm25_length_normalisation`; `test_bm25_empty_query_returns_nothing` (Review Focus 1); `test_rrf_known_values` (two rankings and hand-computed scores); `test_hybrid_includes_items_found_by_either`; `test_rerank_reorders_by_reranker_scores` (fake reranker); `test_make_retriever_choices`.
- [ ] RED → GREEN → suite.
- [ ] Light runs: one recall@1 and @3 table on the eval set for keyword, bm25, vector, hybrid and hybrid+rerank (fastembed). Time per query for each. Report the numbers exactly as measured, even where a step does not help.
- [ ] Write ch10. Real example: Anthropic's "Introducing Contextual Retrieval" (Sept 2024), with the reported failure-rate reductions for BM25+embeddings and for reranking quoted from the page. Commit, tag `ch10`.

### Task 5: ch11 — Grounded answers and citations

**Files:**
- Create: `kestrel/knowledge/citations.py`, `kestrel/prompts/system@v3.md` (cite every policy claim as `[doc#section]` using ids from `search_docs`; if results don't answer, say you don't know and offer a handoff; P3 line kept)
- Modify: `kestrel/tools.py` (search results carry `id`; add `min_score` cut-off → "nothing found"), `kestrel/loop.py` or `cli.py` (an after-answer check via `check_citations`, shown in `--verbose` and in the run result), `kestrel/models/fake.py` (after `search_docs` results, the fake answers with the first result's first sentence plus `[id]`)
- Test: `tests/test_citations.py`, additions to `tests/test_cli.py`

**Interfaces:**
- Produces: `extract_citations(text) -> list[str]` (regex `\[([a-z0-9-]+#[a-z0-9-]+)\]`); `CitationCheck(cited: list[str], unknown: list[str], uncited_answer: bool)`; `check_citations(answer: str, retrieved_ids: set[str]) -> CitationCheck`; `retrieved_ids(messages) -> set[str]` (parsed from `search_docs` results in the transcript); `RunResult.citations: CitationCheck | None` (None when no search ran).
- [ ] Tests: `test_extracts_citations`; `test_unknown_citation_is_flagged` (Review Focus 3); `test_answer_without_citation_after_search_is_flagged`; `test_retrieved_ids_from_transcript`; `test_low_score_results_become_nothing_found`; `test_fake_answer_cites_first_result`; `test_cli_verbose_shows_citation_check`.
- [ ] RED → GREEN → suite.
- [ ] Light runs (light!): fake run showing a cited answer; 3 Ollama questions (one answerable, one paraphrase, one unanswerable), with the citation check printed for each, reported as they happened.
- [ ] Write ch11, closing Part II with a recap and diagram. Real example: Mata v. Avianca (S.D.N.Y. 2023), where lawyers filed ChatGPT-invented case citations and were sanctioned. Cite a source that answers 200 (Wikipedia, Reuters or CourtListener; check). Commit, tag `ch11`.

### Task 6: Milestone checks

- [ ] `pytest` at every tag ch07–ch11; `check_listings` for every chapter at its tag; strict build; `check_links` on `book/` and the repo root; README chapter table and settings table updated (`KESTREL_EMBEDDER`, `KESTREL_INDEX_DIR`, `KESTREL_RETRIEVER`); word counts. Commit.
- [ ] Whole-branch review (self-review: helper agents need the author's request), fix pass, ledger, report. Ask before pushing.
