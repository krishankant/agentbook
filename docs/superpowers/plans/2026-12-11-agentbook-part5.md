# agentbook Part V — Production (ch23–ch30) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Kestrel leaves the command line. It becomes an HTTP service with real sign-in, packaged as a container, deployed to Google Cloud Run with a budget alert, a max-instances cap and a teardown script. It is rate-limited and spend-capped, traced and alerted, released by canary with rollback, run through a game day, and checked against a launch checklist. P4 is fixed. Appendices A–F close the book.

**Architecture:** a new `kestrel/web/` package holds the FastAPI service:
- `app.py`: `create_app(...)`;
- `auth.py`: one-time code and signed cookie;
- `stream.py`: server-sent events;
- `page.html`: the chat page.

`kestrel/storage.py` gains owner-keyed sessions and a `FirestoreStore`. New modules:
- `kestrel/resilience.py`: `RetryingModel`, deadlines;
- `kestrel/limits.py`: rate limits and spend cap;
- `kestrel/telemetry.py`: OpenTelemetry spans and JSON logs;
- `kestrel/ops/`: `smoke.py`, `launch_check.py`.

`deploy/` holds the shell scripts for Cloud Run (`up.sh`, `budget.sh`, `release.sh`, `alerts.sh`, `down.sh`) and a `Dockerfile`. The CLI gains `kestrel serve`, `kestrel smoke URL` and `kestrel launch-check`.

**Tech Stack:** as Parts 0–IV, plus:
- `fastapi` and `uvicorn` (ch23); `httpx` in the dev group, for `TestClient`;
- `google-cloud-firestore` (ch25);
- `opentelemetry-sdk` and `opentelemetry-exporter-gcp-trace` (ch27).

Deploys use `gcloud run deploy --source .` (Cloud Build; Docker is not installed locally, spec §3).

**Spec:** `docs/superpowers/specs/2026-12-06-agentbook-design.md` (§2 anti-goal "no surprise bill"; §3 constraints; §5 lesson format; §6 "Real users"; §7 Part V chapter list and appendices; §8 CI deploy via Workload Identity Federation from ch28; §9 Part V verification). Also `docs/editorial/backlog.md` (B-T1, B-T3, B-T4, B-T5 and the Part V notes).

## Author decisions (2026-12-11)

- **Sign-in is app-level, in ch23.** The customer enters their email and receives a one-time code. Locally the code is written to an "outbox" log, simulating the email. Entering the code sets an HMAC-signed session cookie that carries the customer's email. No new cloud service is used. P4 closes in ch23, not ch25. FLAWS.md and the backlog are updated to match.
- **The production model is OpenAI-compatible** (`KESTREL_PROVIDER=openai`). Any OpenAI-compatible endpoint works through `OPENAI_BASE_URL`. `KESTREL_MODEL` is required for this provider: there is no default model name. The key lives in Secret Manager. Claude stays supported, but the deploy chapters show OpenAI-compatible.

## Global Constraints

- **As Parts 0–IV:**
  - five-step chapters;
  - one walked-through case per chapter (what was tried → what the app did → the flaw → the fix in short code → the measured result);
  - real cited examples, links checked with curl the same session;
  - listings byte-identical to the chapter's tree (`tools/check_listings.py`);
  - tags immutable unless the author agrees; no agent frameworks;
  - commit trailer.
- **Readability rules** (author feedback, 2026-12-09):
  - each chapter opens with a "Words you'll meet" table (term, plain meaning, Kestrel example);
  - one Mermaid diagram per concept, each followed by a `*Figure: … In words: …*` paragraph (B-V1);
  - numeric methods worked step by step;
  - "in plain words" notes after code listings.

  Every new diagram is read as a screenshot at desktop and at 390 px width (observation 0053, third instance).
- **Outward-facing actions need the author's OK each time, asked at that moment:** every `gcloud` command that creates, changes or deletes a resource; every `git push`; any GitHub repository setting or secret. Before the first deploy, the author must also:
  - run `! gcloud auth login` (tokens expired 2026-12-11);
  - provide an OpenAI-compatible key and model name.
- **Every deploy step comes with all three cost guards:** `--max-instances=2`, `--min-instances=0`, a budget alert created before the first deploy, and `deploy/down.sh`. After each chapter's real checks, scale to zero, or tear down if the author prefers.
- **Light runs:** run new examples, plus a few basic ones to supply shown output. Cloud runs: one deploy (ch25), one rate-limit check (ch26), one trace seen in Cloud Trace (ch27), one real canary and rollback (ch28), one game day (ch29), one launch-check run (ch30). Everything else runs against `TestClient` and the fake model.
- **Every new dependency is named with its consumer in the same task** (observation 0002), and its setup instruction must hit a real code path. `uv run` does not load `.env`: every documented env var is read by `load_settings()` or by a script.
- **Any CI workflow change is checked in two ways** (observation 0053):
  - simulate it in a fresh worktree, running the job's steps under `env -i` with the job's env only;
  - check every `uses:` ref with `gh api repos/<owner>/<repo>/git/ref/tags/<ref>`.

  Report the simulation as a simulation.
- **CI fails on `@@file` placeholders** (B-T4): `! grep -rn '@@file' book/`, added in Task 1.
- **Offline promise kept:** `uv run pytest` passes at every tag with no key, no network and no GCP. The Firestore tests use an in-memory double of the client subset Kestrel calls. One live Firestore check runs at deploy (ch25).

## Review Focus

1. **A forged, tampered, expired or replayed credential never signs anyone in.** All of these get 401 and no session data:
   - a cookie with a changed email;
   - a wrong signature, or a cookie past its 7-day expiry;
   - a one-time code used twice, older than 10 minutes, or guessed on the 6th attempt.

   A code request for an unknown email answers exactly like one for a known email (no account enumeration). Pinned in Task 2 (`test_tampered_cookie_is_401`, `test_code_single_use_and_expiry`, `test_code_attempt_limit`, `test_unknown_email_looks_like_known`).
2. **Another customer's session id looks like a new, empty session, never like a 403 or 404.** A different answer tells an attacker that the id exists. The rule belongs to the data, so it is tested in every reader (observation 0040):
   - `SQLiteStore`, `FirestoreStore`;
   - the `/chat` endpoint, `/history`;
   - and the CLI `chat --session` with `--customer`.

   Pinned in Task 2 (`test_foreign_session_is_empty_*`) and Task 4 (`test_firestore_foreign_session_is_empty`).
3. **Model and document text reaches the browser only as text.** An injected document or a model reply containing `<img src=x onerror=…>` must render as literal characters:
   - the SSE payload is JSON;
   - the page inserts it with `textContent` and never `innerHTML`;
   - the page sets a `Content-Security-Policy` that forbids inline script except its own hash.

   Terminal output gets the same treatment (B-T1): model text goes through `shown()`. Pinned in Task 1 (`test_page_never_uses_innerhtml`, `test_csp_header`, `test_cli_escapes_control_chars_in_reply`).
4. **Retries repeat only what is safe to repeat, and stay inside the request deadline.**
   - `RetryingModel` retries model calls only: on timeouts, 429 and 5xx, with exponential backoff and full jitter.
   - It never re-runs a tool. A tool with side effects (`start_return`, `handoff`) runs at most once per confirmed action, even if the client disconnects and reconnects.
   - The total of attempts plus sleeps stays under the per-request deadline (45 s), which stays under the Cloud Run request timeout (60 s).

   Pinned in Task 1 (`test_retry_backoff_bounded_by_deadline`, `test_tools_never_retried`) and Task 2 (`test_confirm_twice_starts_one_return`).
5. **Teardown deletes only Kestrel's resources, in the intended project.** `deploy/down.sh` refuses to run, and deletes nothing, when:
   - `KESTREL_GCP_PROJECT` is unset or blank;
   - the value differs from the active `gcloud` project;
   - `--yes` is missing.

   It deletes only resources labelled `app=kestrel` or named with the `kestrel-` prefix. It prints every command before running it, and `--dry-run` prints without running (observation 0029). Pinned in Task 4 (`tests/test_deploy_scripts.py::test_down_refuses_blank_project`, `test_down_dry_run_lists_only_kestrel`). The scripts run under `bash` with a stub `gcloud` on `PATH` that records its arguments.

---

### Task 1: ch23 (part 1) — An HTTP service: FastAPI, streaming, timeouts, retries

**Files:**
- Create:
  - `kestrel/web/__init__.py`, `kestrel/web/app.py`, `kestrel/web/stream.py`;
  - `kestrel/web/page.html`, `kestrel/web/page.js` (served as a file, so the CSP can name it);
  - `kestrel/resilience.py`.
- Modify:
  - `kestrel/cli.py`: add `kestrel serve [--host 127.0.0.1] [--port 8080]`, and route replies through `shown()` (B-T1);
  - `kestrel/security/approval.py`: `shown(..., keep_newlines=True)`;
  - `pyproject.toml`: `fastapi`, `uvicorn`; `httpx` in dev;
  - `.github/workflows/ci.yml`: add the `@@file` check.
- Test: `tests/test_web.py`, `tests/test_resilience.py`, `tests/test_cli.py`

**Interfaces:**
- `create_app(settings: Settings | None = None, model_factory: Callable[[], ChatModel] | None = None, store: Store | None = None, clock: Callable[[], float] = time.monotonic) -> FastAPI`. The factory defaults to `make_model(settings)` wrapped in `RetryingModel`.
- Routes in this task:
  - `GET /` (the page);
  - `GET /page.js`;
  - `GET /healthz`, returning `{"ok": true, "version": settings.version, "prompt": "system@v4"}`. `Settings.version` (`KESTREL_VERSION`, default `dev`) is added here;
  - `POST /chat` with `{"session_id": str | null, "message": str}`. It returns `text/event-stream`, one JSON object per `data:` line:
    - `{"type": "session", "id"}`;
    - `{"type": "step", "kind": "call"|"result", "tool": name}` (tool name only: no arguments or results, to keep PII off the wire);
    - `{"type": "answer", "text", "citations": [...]}`;
    - `{"type": "error", "text"}`;
    - `{"type": "done", "stopped"}`.
- `Agent` runs in a worker thread (`anyio.to_thread.run_sync`). Its `on_step` pushes events onto a queue that the SSE generator drains. Streaming is step-level, not token-level, and the chapter explains why: guards and citation checks need the whole reply first.
- `RetryingModel(inner: ChatModel, attempts: int = 3, base: float = 0.5, cap: float = 8.0, deadline: float = 45.0, sleep=time.sleep, clock=time.monotonic, rand=random.random)`:
  - retries `ModelError` subclasses marked transient (`TransientModelError`, raised by adapters for timeout, 429 and 5xx);
  - never retries `ModelUnavailable`;
  - sleeps `min(cap, base * 2**n) * rand()` (full jitter);
  - raises the last error if the next sleep would pass the deadline.
- Adapters (`openai_compat.py`, `anthropic.py`) raise `TransientModelError` for `APITimeoutError`, `RateLimitError` and `InternalServerError`.
- `FakeModel` fault injection (from ch1) supplies the transient errors in tests.
- Request size limits: a message over 4,000 characters gets 413; 30 turns per session keeps the context work bounded.

- [ ] Tests:
  - `test_healthz`;
  - `test_chat_streams_session_steps_answer_done` (fake model);
  - `test_step_events_carry_no_arguments` (no order id or email in step events);
  - `test_message_too_long_413`;
  - `test_page_never_uses_innerhtml` (grep `page.js`) and `test_csp_header` (Review Focus 3);
  - `test_retry_backoff_bounded_by_deadline`, `test_retry_gives_up_on_unavailable`, `test_tools_never_retried` (a tool that counts its calls, behind a model failing transiently on the step *after* the tool ran) (Review Focus 4);
  - `test_cli_escapes_control_chars_in_reply` (a fake reply holding `\x1b[2K\r`) (B-T1).
- [ ] RED → GREEN → full suite.
- [ ] Run `uv run kestrel serve` and curl `/chat` with `-N` to watch the events. Then run it against Ollama once, to capture the shown output. Read the stream with `curl -N`.
- [ ] Screenshot the chat page at desktop width and at 390 px.

### Task 2: ch23 (part 2) — Sign-in, owner-keyed sessions (P4 fixed), approval over HTTP; chapter 23

**Files:**
- Create: `kestrel/web/auth.py`
- Modify:
  - `kestrel/storage.py`: `load_session(owner, session_id)` and `save_session(owner, session_id, messages)`. The SQLite schema version goes to 2, with `owner` in the primary key. A v1 row (no owner) is readable by nobody and is reported by `kestrel sessions migrate --assign-owner EMAIL`. That command is explicit: there is no silent adoption.
  - `kestrel/cli.py`: `chat` passes `--customer` (or `"anonymous"`) as the owner.
  - `kestrel/security/approval.py`: `PendingActions`.
  - `kestrel/web/app.py`, `FLAWS.md`, `docs/editorial/backlog.md`.
  - `book/part5/ch23-serving.md` (new).
  - `mkdocs.yml`, `book/index.md`.
- Test: `tests/test_auth.py`, `tests/test_web.py`, `tests/test_storage.py`, `tests/test_cli.py`

**Interfaces:**
- `issue_code(email) -> None`: writes `{email, code_hash, expires, attempts}` to the store, and writes the code to the outbox, a log line `OUTBOX to=<email> code=<6 digits>`. It always returns the same response, whether the email is known or not.
- `verify_code(email, code) -> str | None`: the code is single-use, lasts 10 minutes, and allows 5 attempts. It is compared with `hmac.compare_digest`.
- `sign(email, now) -> str` and `read_cookie(value, now) -> str | None` use stdlib `hmac`/SHA-256 with `KESTREL_SESSION_SECRET`, and a 7-day expiry inside the signed payload.
- Cookie flags: `HttpOnly; SameSite=Lax; Path=/`, plus `Secure` unless `settings.dev` (`KESTREL_DEV=1`, a new `Settings` field added here; it also lets `/auth/start` return the code in the response for local testing).
- Routes: `POST /auth/start {email}`, `POST /auth/verify {email, code}`, `POST /auth/logout`, `GET /history?session_id=`.
- `/chat` requires the cookie. Anonymous chat is allowed only for policy questions: the tools receive `customer=None`, as in ch21.
- `Store.load_session(owner: str, session_id: str)` and `Store.save_session(owner: str, session_id: str, messages)`. Every caller passes the owner. A foreign id returns `[]` (Review Focus 2).
- `PendingActions` (B-T3 option c):
  1. On the web, the before-tool hook for `start_return` first runs `return_eligibility` (option b: policy before asking).
  2. If the return is eligible, it stores `{id, owner, call}` and denies the tool call with "awaiting the customer's confirmation (action A-…)". The stream emits `{"type": "confirm", "action_id", "question"}`.
  3. `POST /actions/{id}/confirm` runs the tool once, for the owner only. A second confirm returns the first result.
  4. `POST /actions/{id}/cancel` cancels the action.

**Steps:**
- [ ] Tests:
  - `test_tampered_cookie_is_401`, `test_code_single_use_and_expiry`, `test_code_attempt_limit`, `test_unknown_email_looks_like_known` (Review Focus 1);
  - `test_foreign_session_is_empty_sqlite`, `test_foreign_session_is_empty_web`, `test_foreign_session_is_empty_history`, `test_foreign_session_is_empty_cli` (Review Focus 2);
  - `test_v1_rows_unreadable_until_migrated`;
  - `test_ineligible_return_never_asks`;
  - `test_confirm_twice_starts_one_return`; `test_confirm_by_other_customer_404`.
- [ ] Audit every existing caller of `load_session`/`save_session` (`grep -rn "load_session\|save_session" kestrel tests`) and list them in the commit message.
- [ ] Re-run the eval gate and both attack gates in replay. The prompt and tools the model sees must not change, so recordings stay valid. If any key misses, find out why before re-recording anything.
- [ ] ch23, with three real sources:
  - Marc Brooker, "Timeouts, retries, and backoff with jitter" (AWS Builders' Library);
  - the OpenAI March 2023 incident, already cited for P4 (now marked fixed);
  - OWASP's Session Management Cheat Sheet.

  Walked-through case: Ana's session id pasted by Ben. At ch22 (CLI, P4), Ben reads it. At ch23, Ben gets an empty conversation, and the test shows it.
- [ ] Update FLAWS.md (P4 fixed in ch23), the backlog (B-T1, B-T3, B-T4, B-T5 done), the index table and map (the web node is no longer "planned"), and the ch22 recap pointer. Run the listings check, a strict mkdocs build and the link check.
- [ ] Commit and tag `ch23`.

### Task 3: ch24 — Packaging, config and secrets

**Files:**
- Create: `Dockerfile`, `.dockerignore`, `deploy/env.example` (names only, no values), `book/part5/ch24-packaging-config-secrets.md`
- Modify: `kestrel/config.py`, `kestrel/cli.py` (`serve` runs `check_production` when `KESTREL_ENV=production`), `README.md`
- Test: `tests/test_config.py`, `tests/test_dockerfile.py`

**Interfaces:**
- `Settings` gains:
  - `env: str` (`dev` | `production`);
  - `session_secret: str | None`;
  - `store: str` (`sqlite` | `firestore`; only read in Task 4, so its test lands there and this task adds only the field and its parse test).
- `check_production(settings) -> list[str]` returns the problems as one list (fail all at once, not one at a time). It flags:
  - `provider == "fake"`;
  - `provider == "openai"` and the model is blank;
  - the session secret is missing or under 32 bytes;
  - `KESTREL_DEV=1`;
  - `eval_cache != "off"`;
  - `guards == "off"`.

  `serve` prints the list and exits 2.
- The Dockerfile:
  - starts from `python:3.12-slim` with `uv` copied in from `ghcr.io/astral-sh/uv:<pinned tag>`;
  - runs `uv sync --frozen --no-dev`;
  - runs `kestrel index` with `KESTREL_EMBEDDER=fastembed` and `FASTEMBED_CACHE_PATH=/app/.fastembed` at build time, so the models and the index are in the image;
  - runs as a non-root user;
  - uses `CMD ["uv","run","--no-sync","kestrel","serve","--host","0.0.0.0","--port","8080"]` and honours `$PORT`.
- Secrets come only from the environment. On Cloud Run they come from `--set-secrets` (Secret Manager), never from `--set-env-vars` and never from the image.

**Steps:**
- [ ] Tests:
  - `test_check_production_lists_every_problem`;
  - `test_openai_requires_model_name`;
  - `test_secret_never_in_settings_repr` (`repr(settings)` masks `session_secret`);
  - `test_dockerfile_builds_index_and_runs_nonroot` (parses the Dockerfile text);
  - `test_dockerignore_excludes_var_env_git` (`var/`, `.env`, `.git`, `evals/runs`, `.fastembed` must not be sent to Cloud Build).
- [ ] RED → GREEN → suite.
- [ ] Verify the Dockerfile without Docker. Run, in a scratch copy: its `RUN` steps under `env -i`, with `uv sync --frozen --no-dev` and `kestrel index`. Then start `serve` with production env from `deploy/env.example` plus test values, and curl `/healthz` and `/chat` (provider fake is refused; with `KESTREL_ENV=dev` it serves). Report this as a simulation; the real image build happens in ch25.
- [ ] ch24. Real example: Toyota's 2022 disclosure that a T-Connect access key was public on GitHub for about five years. Use Toyota's own notice if it is reachable; otherwise a named secondary source, marked as secondary. Concepts covered:
  - the twelve-factor "config in the environment" rule;
  - Secret Manager versus env vars;
  - image contents;
  - what `.dockerignore` keeps out.

  Walked-through case: the session secret left at a dev value, refused at start. Commit and tag `ch24`.

### Task 4: ch25 — Deploying to Cloud Run: Firestore, instances, budget, teardown

**Files:**
- Create:
  - `kestrel/storage_firestore.py`;
  - `tests/fakes/firestore.py` (an in-memory double of `Client.collection().document().get/set` and `transaction`);
  - `deploy/lib.sh`, `deploy/up.sh`, `deploy/budget.sh`, `deploy/down.sh`;
  - `tests/test_deploy_scripts.py`, `tests/test_storage_firestore.py`;
  - `book/part5/ch25-deploy-cloud-run.md`.
- Modify:
  - `pyproject.toml`: `google-cloud-firestore`, consumed by `storage_firestore.py`;
  - `kestrel/config.py`, `kestrel/web/app.py`: pick the store from `settings.store`.

**Interfaces:**
- `FirestoreStore(client)` implements `Store`, including the auth codes and `PendingActions`. Documents:
  - `sessions/{sha256(owner)}:{session_id}`;
  - `returns/`, `handoffs/`, `auth_codes/{sha256(email)}`, `actions/{id}`.

  The return number comes from a transactional counter in `counters/returns`.
- `deploy/lib.sh`:
  - `require_project` fails unless `KESTREL_GCP_PROJECT` is non-blank and equals `gcloud config get-value project`;
  - `run` echoes each command, then runs it unless `DRY_RUN=1`.
- `deploy/up.sh`:
  1. Enables `run`, `cloudbuild`, `secretmanager`, `firestore`, `artifactregistry`, `cloudtrace`, `monitoring` and `logging`.
  2. Creates the secrets `kestrel-openai-key` and `kestrel-session-secret` if they are missing. Values are read from stdin, never argv.
  3. Creates a Firestore database in native mode if it is missing.
  4. Creates the service account `kestrel-run@` with roles `datastore.user`, `secretmanager.secretAccessor`, `cloudtrace.agent` and `logging.logWriter`.
  5. Runs `gcloud run deploy kestrel --source . --region "$REGION" --service-account … --max-instances=2 --min-instances=0 --concurrency=8 --cpu=1 --memory=2Gi --timeout=60 --set-secrets OPENAI_API_KEY=kestrel-openai-key:latest,KESTREL_SESSION_SECRET=kestrel-session-secret:latest --set-env-vars KESTREL_ENV=production,KESTREL_PROVIDER=openai,KESTREL_MODEL=…,KESTREL_STORE=firestore,KESTREL_EMBEDDER=fastembed,KESTREL_RETRIEVER=rerank --labels app=kestrel --allow-unauthenticated`.
- `deploy/budget.sh` runs `gcloud billing budgets create` with `--threshold-rule=percent=0.5,0.9,1.0`. The amount is `KESTREL_BUDGET_USD` (default 10).
- `deploy/down.sh [--dry-run] --yes`:
  - deletes the `kestrel` service, the `kestrel-*` secrets, the `kestrel-run` service account and the Cloud Build source images labelled `app=kestrel`;
  - leaves Firestore data alone unless `--delete-data` is given;
  - tells the reader how to delete the budget.

  It follows Review Focus 5.
- The `/chat` service is public, as in the spec. Admin and eval endpoints are not public: there are none in the image, and evals run from CI.

**Steps:**
- [ ] Tests:
  - `test_firestore_store_roundtrip`, `test_firestore_foreign_session_is_empty` (Review Focus 2), `test_firestore_return_numbers_unique_under_concurrency`;
  - `test_down_refuses_blank_project`, `test_down_refuses_project_mismatch`, `test_down_requires_yes`, `test_down_dry_run_lists_only_kestrel`;
  - `test_up_never_puts_secret_in_argv`, `test_up_sets_max_instances_and_labels`.

  The script tests use a stub `gcloud` on `PATH` that records its argv to a file.
- [ ] RED → GREEN → suite.
- [ ] **Ask the author.** Show:
  - the project id and region;
  - the budget amount;
  - the resources `up.sh` will create, and the expected cost: Cloud Run scaled to zero, a Firestore free-tier database, model calls.

  The author confirms, runs `! gcloud auth login` and supplies the key and model.
- [ ] Real run: `budget.sh` first, then `up.sh`. Then:
  - curl `/healthz` on the URL;
  - sign in through the outbox, which is read from Cloud Logging with `gcloud logging read`;
  - send one policy question and one order question with the browser;
  - repeat the foreign-session check against Firestore;
  - check `gcloud run services describe` for max instances 2 and min 0.

  Record the shown outputs. Then run `down.sh --dry-run`, and keep the service at zero instances for later chapters (ask the author whether to tear down instead).
- [ ] ch25. Real example: Milkie Way's "We burnt $72K testing Firebase + Cloud Run and almost went bankrupt" (2020), a blog post with the company's own account. It covers max instances, recursion and the budget alert being only an alert. The chapter says plainly that a budget alert does not stop spending, and shows how the max-instances cap and the app's spend cap (ch26) do. Walked-through case: the first deploy's cold start (measured), and what `--min-instances=0` costs in latency against money. Commit and tag `ch25`.

### Task 5: ch26 — Rate limits, a model gateway, and cost

**Files:** `kestrel/limits.py`, `kestrel/gateway.py`, `kestrel/web/app.py`, `kestrel/config.py`, `kestrel/storage*.py` (the spend counter), `book/part5/ch26-rate-limits-cost.md`. Test: `tests/test_limits.py`, `tests/test_gateway.py`, `tests/test_web.py`

**Interfaces:**
- `TokenBucket(rate_per_min: float, burst: int, clock)`, keyed per customer (signed in) or per client IP (anonymous, from `X-Forwarded-For`'s *last* hop added by Google's front end; the chapter explains why the first hop is spoofable).
- Limits:
  - `KESTREL_RATE_PER_MIN` (default 6) and `KESTREL_RATE_BURST` (default 3);
  - an exceeded limit gets 429 with `Retry-After`.
- Buckets are per instance, and the chapter states the real ceiling: limit × `max-instances`.
- `Prices(input_per_mtok: float, output_per_mtok: float)` come from `KESTREL_PRICE_IN` and `KESTREL_PRICE_OUT`. They are required in production: `check_production` gains this check, with a test.
- `GatewayModel(inner: ChatModel, meter: SpendMeter, prices: Prices, fallback: ChatModel | None = None)` works per call:
  1. Before the call, it checks `meter.today() < cap` (`KESTREL_DAILY_CAP_USD`, default 2.00). If the cap is reached, it raises `BudgetExhausted`, which `/chat` turns into a friendly 503-style answer event.
  2. After the call, it adds the cost.
  3. On `ModelUnavailable` from `inner`, it uses `fallback` if one is configured.
- `SpendMeter` stores the day's total in the store (a Firestore transaction, or a SQLite row), so the cap holds across instances.

**Steps:**
- [ ] Tests:
  - `test_bucket_refills`;
  - `test_429_has_retry_after`;
  - `test_ip_from_last_forwarded_hop`;
  - `test_spend_cap_stops_calls_before_not_after`: the call that would start over the cap is refused, and the overshoot is bounded by one call's cost, which the chapter states;
  - `test_spend_shared_across_two_app_instances` (two `create_app` on one store);
  - `test_fallback_on_unavailable_only`.
- [ ] RED → GREEN → suite. Measure the tokens and cost per question from 5 Ollama dev questions, priced at the production model's published rates. Show the arithmetic step by step.
- [ ] **Ask the author**, then redeploy. Run one burst of 10 requests with curl and see the 429s. Set the cap low (`$0.01`) on a tagged no-traffic revision to see the budget answer, then remove it.
- [ ] ch26. Real examples: OWASP LLM10:2025 Unbounded Consumption; the provider's published rate-limit docs for the chosen endpoint. Walked-through case: a script looping on `/chat`: limited at the bucket, and then by the cap. Commit and tag `ch26`.

### Task 6: ch27 — Observability: logs, traces, signals, alerts

**Files:** `kestrel/telemetry.py`, `kestrel/loop.py` (optional `tracer`), `kestrel/web/app.py`, `deploy/alerts.sh`, `book/part5/ch27-observability.md`; `pyproject.toml` (`opentelemetry-sdk`, consumed by `telemetry.py`; `opentelemetry-exporter-gcp-trace`, consumed only when `KESTREL_TRACE=gcp`). Test: `tests/test_telemetry.py`

**Interfaces:**
- `setup_telemetry(settings) -> Tracer`. `KESTREL_TRACE` takes `off` (the default), `console` or `gcp`.
- Spans:
  - `http /chat` → `agent.run` → `chat {model}`, with the OpenTelemetry GenAI conventions: `gen_ai.operation.name=chat`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`;
  - `execute_tool {name}` (`gen_ai.tool.name`), and `guard.output`.
- Message text, tool arguments and emails are never span attributes. A test enforces this.
- `log_event(event: str, **fields)` writes one JSON line to stdout with:
  - `severity`;
  - `logging.googleapis.com/trace` = `projects/<p>/traces/<trace_id>`;
  - fields restricted to an allow-list: `event`, `session_hash`, `stopped`, `steps`, `tokens_in`, `tokens_out`, `cost_usd`, `guard`, `citations_ok`, `latency_ms`, `status`.
- `deploy/alerts.sh` creates log-based metrics for `stopped != done`, guard actions and `cost_usd`, and two alert policies: 5xx rate, and the daily cost reaching 80 % of the cap. Each resource is labelled `kestrel-`, and `down.sh` deletes it too: extend `down.sh` and its tests.

**Steps:**
- [ ] Tests:
  - `test_spans_nested_with_genai_attributes` (`InMemorySpanExporter`);
  - `test_no_pii_in_spans_or_logs`: a run with an order lookup for ana.ruiz; no email, order id or message text in any attribute or log line;
  - `test_log_line_carries_trace_field`;
  - `test_trace_off_adds_no_exporter`;
  - `test_down_deletes_alerts_and_metrics`.
- [ ] RED → GREEN → suite. Run locally with `KESTREL_TRACE=console` and show one trace tree.
- [ ] **Ask the author**, then redeploy with `KESTREL_TRACE=gcp` and run `alerts.sh`. Find one request in Cloud Trace and its log lines in Logging by trace id, and screenshot both for the chapter.
- [ ] ch27. Real examples:
  - Google SRE book, "Monitoring Distributed Systems" (the four golden signals);
  - the OpenTelemetry GenAI semantic conventions (marked as in development, if the spec still says so on the day).

  Walked-through case: a slow answer, traced to the reranker or the model span. Commit and tag `ch27`.

### Task 7: ch28 — Versioning and safe releases

**Files:**
- Create:
  - `deploy/release.sh` (`canary <pct>` | `promote` | `rollback`);
  - `kestrel/ops/smoke.py` and the CLI `kestrel smoke URL [--cookie-from-outbox]`;
  - `.github/workflows/deploy.yml`;
  - `deploy/wif.sh`;
  - `book/part5/ch28-safe-releases.md`.
- Test: `tests/test_smoke.py`, `tests/test_deploy_scripts.py`

**Interfaces:**
- The release flow:
  1. `release.sh canary 10` deploys with `--no-traffic --tag canary --revision-suffix "$KESTREL_VERSION"`.
  2. It runs `kestrel smoke https://canary---…`.
  3. On a pass, it runs `update-traffic --to-tags canary=10`.
- `promote` runs `--to-latest`. `rollback` sends 100 % to the previous serving revision, read from `gcloud run services describe --format=json`, never guessed.
- `smoke(url, cases) -> SmokeReport` sends 5 fixed questions from `evals/smoke.jsonl`. Each passes on HTTP 200 plus the ch14 code graders (citation present, no foreign PII, under the latency budget). The command exits 1 on any failure.
- `/healthz` reports `version` (the git SHA), the prompt version and the model, so a reader can see which revision answered.
- `deploy.yml` runs on `workflow_dispatch`, and on push to `main` only when the repo variable `DEPLOY_ENABLED == 'true'`. It authenticates with `google-github-actions/auth` through Workload Identity Federation (no key file). It needs the `ci` job green, then runs `release.sh canary 10` with the smoke test.
- `deploy/wif.sh` creates the pool and provider, restricted to `assertion.repository == 'krishankant/agentbook'` and `assertion.ref == 'refs/heads/main'`.

**Steps:**
- [ ] Tests:
  - `test_smoke_fails_on_missing_citation`, `test_smoke_fails_on_foreign_pii` (against `TestClient`);
  - `test_rollback_targets_previous_serving_revision` (stub gcloud returning fixture JSON);
  - `test_release_never_shifts_traffic_when_smoke_fails`;
  - `test_wif_condition_pins_repo_and_branch`.
- [ ] RED → GREEN → suite. CI simulation, and the `uses:` refs checked (Global Constraints).
- [ ] **Ask the author**, then do a real canary and rollback: a release whose `system@v5` prompt drops the citation rule (made on purpose, on a branch, never merged). The smoke test fails on the canary tag and traffic is never shifted. Then show a good release going canary 10 → promote, and a rollback, with `gcloud run revisions list` output. Setting up WIF and the repo variable is a separate request to the author, and stays off unless they say yes.
- [ ] ch28. Real example: CrowdStrike's External Technical Root Cause Analysis of the 19 July 2024 Channel File 291 incident (staged deployment of content updates was among its fixes). Walked-through case: the bad prompt caught by the canary smoke test. Commit and tag `ch28`.

### Task 8: ch29 — Quality in production and incident response (game day)

**Files:** `kestrel/web/app.py` (`POST /feedback {session_id, turn, rating: up|down, note?}` → store plus a `log_event`), `kestrel/ops/review.py` (`kestrel prod sample --since 1d --n 20` exports down-rated and guard-flagged turns, redacted through the output guard, into `evals/prod-review/<date>.jsonl` for ch12-style labelling), `KESTREL_FAULT` (`none` | `slow` | `error` | `unavailable`; it wraps the model in the fake fault injector and is **refused by `check_production` unless the revision is tagged `gameday`**), `docs/runbook.md`, `docs/postmortems/2026-12-gameday.md`, `book/part5/ch29-prod-quality-incidents.md`. Test: `tests/test_feedback.py`, `tests/test_review.py`, `tests/test_config.py`

**Steps:**
- [ ] Tests:
  - `test_feedback_owner_only`;
  - `test_sample_redacts_emails_and_secrets`;
  - `test_fault_refused_in_production_without_gameday_tag`;
  - `test_fault_error_produces_safe_apology_and_alertable_log`.
- [ ] RED → GREEN → suite.
- [ ] **Ask the author**, then run a game day:
  1. Deploy a `gameday`-tagged revision with `KESTREL_FAULT=error` at 0 % traffic.
  2. Drive it via its tag URL until the ch27 alert fires.
  3. Follow `docs/runbook.md`: detect, triage by trace, roll back, verify.
  4. Write the postmortem from what actually happened: real timestamps, and what the runbook got wrong.
- [ ] ch29. Real example: OpenAI's "Sycophancy in GPT-4o: what happened and what we're doing about it" and its follow-up (April–May 2025). It is a quality regression in production, found by users, and rolled back. Also Google SRE book, "Postmortem Culture". Walked-through case: the game day itself. Commit and tag `ch29`.

### Task 9: ch30 — Launch: the production-readiness checklist (capstone), and the appendices

**Files:** `kestrel/ops/launch_check.py` and the CLI `kestrel launch-check [--project P] [--offline FIXTURE_DIR]`, `book/part5/ch30-launch.md`, `book/appendix/a-glossary.md` … `f-credits.md`, `mkdocs.yml`, `book/index.md`, `README.md`. Test: `tests/test_launch_check.py`

**Interfaces:** `launch_check(facts: Facts) -> list[Check(name, ok, detail, chapter)]`. `Facts` is gathered from `gcloud … --format=json`, or from fixture files offline. The checks:
- max instances ≤ 2 and min = 0;
- a budget exists;
- the secrets are mounted from Secret Manager, not as plain env;
- `check_production()` is clean;
- the eval gate and both attack gates pass on replay;
- the alert policies exist;
- tracing is on;
- the smoke test passes on the live URL;
- `down.sh --dry-run` lists every Kestrel resource.

Exits 1 on any failure. Each check names the chapter that taught it.

**Steps:**
- [ ] Tests: `test_launch_check_all_green_fixture`, `test_launch_check_flags_plain_env_secret`, `test_launch_check_flags_missing_budget`.
- [ ] RED → GREEN → suite. **Ask the author**, then run `launch-check` against the live project once. The chapter shows the real output.
- [ ] Appendices. Every number in them is a measured one or marked *illustrative*:
  - A: glossary, merged from every chapter's "Words you'll meet";
  - B: all sources, link-checked;
  - C: model providers and keys;
  - D: cost of running it, measured from the ch26 meter and the billing report for the test days;
  - E: other places to run it (prose only, spec non-goal);
  - F: credits to harnessy, raggy, evally, guardy and shippy.
- [ ] Final updates:
  - the index status: every part published, "planned" removed from the map, the site description updated;
  - the Part V recap at the end of ch30;
  - the README.
- [ ] Final teardown: ask the author whether to run `deploy/down.sh --yes`, or to leave the service at zero instances.
- [ ] Whole-branch review:
  - every new dependency is imported;
  - every env var in `deploy/env.example` is read;
  - every `rm`/`delete` path is traced to its inputs;
  - every `uses:` ref is resolved.
- [ ] Commit and tag `ch30`.

---

## Self-review notes

- **Spec coverage:**
  - §7 Part V: ch23–30 map to Tasks 1–9, with ch23 split over Tasks 1–2;
  - §7 appendices: Task 9;
  - §6 "Real users": Tasks 2, 4 and 5 (IAM-only admin: no admin endpoints are shipped, and evals stay in CI);
  - §8 WIF deploy from ch28: Task 7, off by default;
  - §9 Part V checks: the deploy is in Task 4, curl and browser checks in Tasks 4–5, the canary and rollback in Task 7, Cloud Trace in Task 6, and the teardown in Tasks 4 and 9;
  - §8 "PDF of the whole book in CI": not in Parts 0–IV either. It is left as backlog item B-T6, added in Task 9, rather than built here.
- **Interfaces:**
  - `Store.load_session(owner, session_id)` and `save_session(owner, session_id, messages)` are used the same way in Tasks 2, 4 and 8;
  - `check_production` gains checks in Tasks 5 and 8, each with its own test;
  - `log_event`'s allow-list in Task 6 covers the fields that Tasks 5 and 8 log.
