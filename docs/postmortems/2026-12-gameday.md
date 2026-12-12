# Postmortem: game day, model errors on a tagged revision (12 December 2026)

**Status:** complete. **Type:** planned exercise (game day). **Blameless:** this asks what let things go
wrong, never who.

## Summary

A revision that fails every model call (`KESTREL_FAULT=error`) was deployed with no traffic, at its own
`gameday` address, and asked 8 questions. The new `kestrel-not-done` alert opened 3 min 51 s after the
threshold was crossed. Following the runbook found two errors in it, one of which would have moved every
customer to an older revision. Customers were never affected.

## Impact

None on customers: 100% of traffic stayed on `kestrel-v-52748c1-053238` throughout. 8 test chats got the
apology "Sorry — I can't answer right now. Please try again." with HTTP 200.

## Timeline (UTC)

| Time | What happened |
|---|---|
| 05:47:57 | `deploy/alerts.sh` creates the `kestrel-not-done` alert (more than 3 unfinished chats in 5 minutes) |
| 05:48:07 | `release.sh gameday error` starts |
| 05:51:05 | `kestrel-gameday-054807` is ready, 0% traffic; the production check accepted the fault because of the name |
| 05:59:12 | First test question; the apology, `stopped: model_error`, 2.25 s |
| 06:00:00 | Fourth failure: the alert's threshold is crossed |
| 06:01:01 | Eighth and last test question |
| 06:03:51 | **Alert opens** (detection: 3 min 51 s after the threshold, 4 min 39 s after the first failure) |
| 06:09:02 | Alert closes by itself: the 5-minute window has no more failures. Nothing had been fixed |
| 06:09:44 | Runbook step 2: the traffic command works, but its output is hard to read |
| 06:09:45 | Runbook step 2: the log query fails, `unrecognized arguments: --region` |
| 06:09:53 | Same query with the project only: all 8 failures are from `kestrel-gameday-054807` |
| 06:10:00 | A trace shows the model call failing in 44–49 ms; the first chat also had 1.9 s with no span |
| 06:11:25 | Runbook step 3 says roll back. Not done: see below. Mitigation: `release.sh gameday-end` |
| 06:11:52 | Smoke test 5/5 on the customers' address; the gameday address answers 404 |

Time from alert to mitigation: 7 min 34 s. Most of it was the runbook's errors and the alert closing early.

## What went well

- The guard rails held: the faulty revision never had traffic, and production accepted the fault only on a
  revision named `gameday`.
- The new alert saw a failure the old one couldn't: every failing chat was HTTP 200, so `kestrel-5xx` stayed
  quiet, as expected.
- The chat log line's revision and trace fields answered "which version?" in one query.

## What went wrong

1. **The runbook's log query didn't run.** `$P` carried `--region`, which `gcloud logging read` refuses. Nobody
   had run the runbook's commands before.
2. **The runbook's rollback rule was wrong.** "If the failing chats come from a revision newer than `stable`,
   roll back." The gameday revision was newer than `stable` (`kestrel-00007`), but had 0% traffic. Rolling back
   moves *all* traffic to `stable`, which was older than the healthy revision serving. Following the runbook
   would have caused an incident to fix one that didn't affect customers.
3. **The alert closed itself before anyone acted.** It counts failures in a 5-minute window. When the failing
   requests stopped, it closed, though the broken revision was still there.
4. **Detection took almost 4 minutes** after the threshold: log-based metrics arrive late, then the alert
   evaluates. With real traffic, that's 4 minutes of customers getting apologies.
5. **The first chat on a fresh instance had 1.9 s with no span.** The trace showed the gap between loading the
   session and starting the agent, which no span covered.

## Where we got lucky

The failing revision had no traffic. In a real incident, with a failing revision serving customers, the
runbook's broken log query would have cost minutes while customers waited.

## Actions

| Action | Owner | Status |
|---|---|---|
| Fix the log query (project only, `$P` and `$R` separate) | operator | done, `docs/runbook.md` |
| Rollback only if the failing revision serves customers; a table of what to do for each case | operator | done |
| Say in the runbook that the alert closes by itself, and verify with the log query instead | operator | done |
| Triage starts with the log query (which revision?), then traffic | operator | done |
| An `agent.build` span, and build the model in the warm-up so the provider library loads before traffic | developer | done in code (ch29); measure live at the next release |
| Run every runbook command in each game day, copied from the runbook, not retyped | operator | next game day |
| Consider a shorter alert window, or an uptime check, to detect in under 4 minutes | operator | open |
