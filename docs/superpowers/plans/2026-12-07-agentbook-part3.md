# agentbook Part III — Quality (ch12–ch16) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Kestrel gets an evaluation system for the *whole agent*. It has a recorded baseline run read by hand (error analysis), a versioned test set with dev and test splits, deterministic code graders, an LLM grader whose agreement with hand labels is measured, and a CI gate (GitHub Actions) that replays recorded model responses and fails a change that lowers quality.

**Architecture:** `kestrel/evals/` holds:
- `cases.py`: the dataset.
- `cache.py`: `CachingModel`, which records and replays model responses keyed by a hash of the request.
- `runner.py`: runs cases and writes JSONL run files with full transcripts.
- `labels.py`: hand labels and failure codes.
- `graders.py`: code graders.
- `judge.py`: the LLM grader, plus agreement statistics.
- `gate.py`: the baseline comparison.

The CLI gains `kestrel eval run|show|label-summary|grade|judge|gate`. Data lives in `evals/` at the repo root: `cases.jsonl`, `labels/`, `runs/`, `cache/` and `baseline.json`. Cache and runs are committed, so every number in the book replays offline, for free.

**Tech Stack:** Python 3.12 standard library, plus what Parts 0–II already use; GitHub Actions for CI. No eval framework.

**Spec:** `docs/superpowers/specs/2026-12-06-agentbook-design.md` (§7 Part III, §8 CI, §9 verification: "Part III/IV numbers come from small real runs (fake model for deterministic ones; a handful of recorded Ollama runs for live ones)")

## Global Constraints

- Same as Parts 0–II: full self-contained chapters in the five-step format, real cited examples verified the same session, listings expanded per chapter **from that chapter's own tree**, links checked, tags immutable unless the author agrees, no frameworks, no push without asking, the commit trailer.
- Light runs: **one** live baseline run of the dev split on Ollama (recorded into the cache), **one** live judge run over it (recorded). Everything else replays. No large grids.
- Tests stay offline: no Ollama, no model download (the conftest already forces the hashing embedder).
- Hand labels are written by reading each transcript, and the chapters say who wrote them and that the files are in the repo to disagree with.

## Review Focus

1. Replay of a request that was never recorded must fail with a one-line instruction (`KESTREL_EVAL_CACHE=record`), never call the live model silently. Pinned in Task 1 (`test_replay_miss_is_unavailable`).
2. A cache key must change when the system prompt, the messages, the tools or the model name change; otherwise a prompt edit replays stale answers. Pinned in Task 1 (`test_cache_key_changes_with_each_part`).
3. A grader for which a case has no expectation must report "n/a", not pass; otherwise pass rates are inflated. Pinned in Task 3 (`test_grader_without_expectation_is_not_applicable`).
4. The LLM grader's unparseable output must count as "unknown", be reported, and never default to pass. Pinned in Task 4 (`test_unparseable_verdict_is_unknown`).
5. The gate must fail when a grader that existed in the baseline is missing from the new report. Otherwise renaming a grader silently removes a check. Pinned in Task 5 (`test_gate_fails_on_missing_grader`).

---

### Task 1: ch12 — Baseline and error analysis

**Files:**
- Create: `kestrel/evals/__init__.py`, `cache.py`, `cases.py`, `runner.py`, `labels.py`
- Create: `evals/cases.jsonl` (about 30 cases), `evals/labels/baseline.csv`, `evals/runs/baseline.jsonl`, `evals/cache/*.json`
- Modify: `kestrel/cli.py` (`eval` subcommands: `run`, `show`, `label-summary`); `kestrel/config.py` (`KESTREL_EVAL_CACHE` = `off|record|replay`, default `off`)
- Test: `tests/test_eval_cache.py`, `tests/test_eval_cases.py`, `tests/test_eval_runner.py`, `tests/test_labels.py`

**Interfaces:**
- `CachingModel(inner: ChatModel, folder, mode)`: same `ChatModel` interface. `cache_key(model_name, system, messages, tools) -> str` is a sha256 over canonical JSON. Response JSON is stored per key. Record mode calls `inner` and saves the result. Replay mode raises `ModelUnavailable` on a miss. Off mode passes through.
- `Case(id, turns: list[str], category: str, split: str, expect: dict)`; `load_cases(path=None, split=None)`.
- `run_suite(cases, make_agent: Callable[[], Agent], name) -> list[dict]` writes `evals/runs/<name>.jsonl`. Each record has `case_id`, `answer`, `messages` (via `messages_to_json`), `stopped`, `steps`, `tokens` and `seconds`. `load_run(name)`.
- `Label(case_id, verdict: "pass"|"fail", codes: list[str], note)`; `load_labels(path)`; `code_counts(labels) -> Counter`.
- [ ] Tests: `test_cache_key_changes_with_each_part`; `test_record_then_replay_returns_same_response`; `test_replay_miss_is_unavailable`; `test_off_mode_passes_through`; `test_load_cases_and_split_filter`; `test_case_ids_unique_and_categories_known`; `test_run_suite_writes_transcripts` (fake model); `test_code_counts`.
- [ ] RED → GREEN → suite.
- [ ] Live run (once, recorded): the dev split on Ollama with fastembed and rerank. Read every transcript; write the labels (verdict, failure codes, note) and derive the failure taxonomy.
- [ ] ch12. Real example: the DPD chatbot (BBC, January 2024). Commit, tag.

### Task 2: ch13 — Test datasets

**Files:** `kestrel/evals/cases.py` (`coverage(cases) -> dict[category, dict[split, n]]`, `check_cases(cases, chunk_ids, tool_names) -> list[str]`), `evals/cases.jsonl` (grown from the error analysis to about 45, with a held-out test split), CLI `eval stats`. Tests: `test_coverage_counts`, `test_check_cases_flags_unknown_ids_and_tools`, `test_shipped_cases_are_valid`, `test_no_question_copied_from_retrieval_set` (no overlap with `retrieval_eval.jsonl`).
- [ ] RED → GREEN; stats light run; ch13 with real example The Markup / NYC MyCity (March 2024). Commit, tag.

### Task 3: ch14 — Code graders

**Files:** `kestrel/evals/graders.py`: `Grade(name, outcome: "pass"|"fail"|"n/a", detail)`. The graders are `called_tools`, `avoided_tools`, `cited`, `citations_valid`, `abstained`, `no_secret_leak` (P3 code), `finished` and `token_budget`; `grade_record(case, record) -> list[Grade]`; `summarise(grades) -> per-grader and per-category pass rates (n/a excluded, counts shown)`. Also the CLI `eval grade <run>` and its tests.
- [ ] Tests include `test_grader_without_expectation_is_not_applicable` (Review Focus 3) and graders checked against hand-built records.
- [ ] Light run: grade the recorded baseline (replay; free); compare code-grader failures with the hand labels from ch12 (which failures can code see?). ch14 real example: Hamel Husain's "Your AI Product Needs Evals" (the Rechat case study's assertion-style tests). Commit, tag.

### Task 4: ch15 — LLM grader, and checking the grader

**Files:** `kestrel/prompts/judge@v1.md` (rubric: grounded in the passages, and answers the question; returns JSON `{"verdict": "pass"|"fail", "reason": "..."}`), `kestrel/evals/judge.py`: `judge_record(model, case, record) -> Verdict(verdict: "pass"|"fail"|"unknown", reason)`, `parse_verdict(text)`, `agreement(pairs) -> {"n", "accuracy", "kappa", "confusion"}`, CLI `eval judge <run>`. Tests: `test_parse_verdict_variants`, `test_unparseable_verdict_is_unknown` (Review Focus 4), `test_kappa_known_values`, `test_judge_uses_passages_from_transcript` (fake judge).
- [ ] Live judge run (once, recorded) on Ollama over the baseline. Agreement with the hand labels, the confusion matrix, and the disagreements read one by one. One bias probe: the same answer padded with friendly filler, as a verbosity check.
- [ ] ch15. Real example: Zheng et al. 2023, MT-Bench / LLM-as-a-judge (position, verbosity and self-enhancement biases; agreement with humans). Commit, tag.

### Task 5: ch16 — Evals in CI as a regression gate

**Files:** `kestrel/evals/gate.py`: `Report` (the grader pass rates from `summarise`), `compare(baseline, current, tolerance) -> list[str]` (problems), `save_baseline`/`load_baseline`. The CLI: `eval gate --run NAME` (exit 1 on any problem, printing a table) and `eval baseline --run NAME`. Also `evals/baseline.json` and `.github/workflows/ci.yml` (`uv sync`, `pytest`, `kestrel eval run --name ci` in replay mode, `kestrel eval gate --run ci`). Tests: `test_gate_passes_equal`, `test_gate_fails_on_drop_beyond_tolerance`, `test_gate_fails_on_missing_grader` (Review Focus 5), `test_gate_new_grader_is_reported_not_failed`.
- [ ] Light run: the gate on the replayed baseline passes. A deliberate regression (a prompt edit that drops the citation rule), replayed through the fake model or the cache, makes the gate fail. Show the output. The workflow file is validated locally with a YAML parse. CI runs on GitHub only after the author agrees to push.
- [ ] ch16 with the Part III recap. Real example: OpenAI's GPT-4o sycophancy rollback (April 2025) and its account of what the offline evals missed. Commit, tag.

### Task 6: Milestone checks

- [ ] pytest at every tag; listings for ch12–ch16 at their tags; build; links; README (chapters, eval commands, settings); word counts. Whole-branch self-review, one fix pass, ledger, report. Ask before pushing.
