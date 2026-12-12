# Editorial and technical backlog

These are items found in the 2026-12-08 editorial pass ([`audit.md`](audit.md)) that this pass didn't do. Each item names its files and the evidence for it. Nothing here has been measured unless it says so.

## Technical (code)

**B-T1 · Escape model output everywhere it reaches a terminal.** **Done in ch23:** replies, tool results, `eval show` and `eval judge` go through `shown(..., keep_newlines=True)`; tests in `tests/test_cli.py`. The confirmation prompt now escapes control and format characters (`kestrel/security/approval.py`, `shown()`). The rest of the CLI output does not: model replies in `kestrel/cli.py` (`_ask`, `_chat`), tool results under `--verbose`, `eval show`, and `attack` transcripts. The fix is to route those through `shown()`, or a variant that keeps newlines, and add a test with `\x1b[2K\r` in a fake model reply. ch21's correction note promises this item.

**B-T2 · A stricter replay cache key.** `kestrel/evals/cache.py` `cache_key` hashes the model name, system, messages and tools. It leaves out the provider, `max_tokens` and other request settings, the served model's digest (for Ollama, `ollama show --modelfile` or the `/api/show` digest), and the adapter version. A changed provider or model can therefore replay stale responses and pass CI (described in ch12 and ch16). The fix is to add the provider and the settings to the key, and record the digest beside each entry so that replay can warn when it differs. Changing the key invalidates every recorded response, so this needs a re-record. Do it as a new chapter step, never by editing history.

**B-T3 · Approval on every path, after the policy check.** **Done in ch23 for the web (option c, with b):** `PendingActions` checks the policy before asking and runs a confirmed action once, for its owner only. `ask`, `eval run` and `attack run` still start allowed returns without asking; that remains open. Only `kestrel chat` installs `confirm_actions`. `ask`, `eval run` and `attack run` start allowed returns without asking (ch21, "Where approval applies"). Approval is also asked before `start_return` checks eligibility, so the customer can approve something that then fails. Options:
- (a) enforce in `build_agent` with a non-interactive policy (deny, or queue a pending action);
- (b) dry-run the policy check before asking;
- (c) for a web service, store the pending action server-side and confirm with a separate request.

Part V's service needs (c).

**B-T4 · Fail the build on unrendered placeholders.** **Done in ch23:** a CI step fails on `@@file` in `book/`. The strict MkDocs build accepted the literal `@@file …@@` in ch04. A one-line check, `grep -rn '@@file' book/ && exit 1`, belongs in CI next to `tools/check_listings.py`.

**B-T5 · P4 (FLAWS.md): a saved conversation is found by its session id alone.** **Done in ch23** (earlier than planned): sessions are keyed by owner; FLAWS.md, the ch22 recap and the index updated. Still open and planned for Part V (ch25). Keep FLAWS.md, the ch22 recap and the index in step when it lands.

**B-T6 · A PDF of the whole book, built in CI.** The spec (§8) asks for one; no part has it yet. Build it in the Pages workflow (for example with a print stylesheet and a headless browser, or an MkDocs PDF plugin), check that Mermaid diagrams render in it, and attach it to each release. Not started.

## Content

**B-C1 · Small-sample notes beside every security rate.** ch21 now gives the rule of three. ch18 and ch19 report rates on 4 attempts per category (for example 3/4 = 75%); add one sentence on what 4 attempts can and can't show. B-C4 below is the same item for its other chapters.

**B-C2 · Forward reference from ch03 to authorisation.** ch03 §6 shows schema validation; one sentence should say that validation isn't authorisation, with a link to ch21 §3.2.

**B-C3 · Cross-link ch05 to ch04 §3.7.** ch05 builds client-side sessions. Add a short "the other design: provider-held state" paragraph that points to ch04 §3.7 instead of repeating it.

**B-C4 · Same as B-C1 for ch17, ch18, ch19 and ch22 tables** whose categories have 4 or 8 attempts.

**B-C5 · Self-check answers for the chapters not edited here** (ch01, ch03, ch05–09, ch13, ch14, ch18–20): check that every question has an answer and that the answers match the current text.

## Visuals

**B-V1 · Caption and text equivalent for every diagram.** 31 of the 39 Mermaid blocks have none: at least one in every chapter except ch10. The pattern this pass uses is a `*Figure: … In words: …*` paragraph directly after the block.

**B-V2 · Small Mermaid text on phones.** At 390 px wide, the index map and the wide flowcharts (ch10, ch16) scale down to unreadable text. The text equivalents carry the content. Options: a top-to-bottom variant for narrow screens, `useMaxWidth: false` with horizontal scroll, or pre-rendered SVGs with larger fonts.

**B-V3 · Diagrams still missing.**
- ch05: session lifecycle, create, append, resume, trim.
- ch13: dataset splits and the leak check.
- ch20: where the input and output guards sit relative to the loop.

## Part V plan (done: chapters 23–30, December 2026)

Planned chapters, from `docs/superpowers/specs/2026-12-06-agentbook-design.md`:

- 23 Serving (FastAPI, streaming, timeouts, retries)
- 24 Packaging, config and secrets
- 25 Deploying to Cloud Run (Firestore sessions, budget alert, teardown)
- 26 Rate limits, gateway and cost
- 27 Observability
- 28 Versioning and safe releases
- 29 Quality in production and incident response
- 30 Launch checklist

P4 closed in ch23, together with app-level sign-in (emailed one-time code, signed cookie), decided by the author on 2026-12-11. Part V is the only part that needs a paid account; the spec requires asking before any real deploy.

Each chapter needs:
- a tag;
- listings checked by `tools/check_listings.py`;
- a recap entry;
- an update to the index status table and map (remove the "planned" class from the nodes it builds).
