# Kestrel runbook

What to do when an alert fires. Written before the first game day (chapter 29), then corrected by it:
the corrections are marked *(game day)*. Set these first, in every terminal you use:

```text
export KESTREL_GCP_PROJECT=YOUR-PROJECT
export KESTREL_URL=YOUR-SERVICE-URL     # gcloud run services describe kestrel --region us-central1 --format="value(status.url)"
P="--project $KESTREL_GCP_PROJECT"   # gcloud logging refuses --region (game day)
R="--region us-central1"
```

## 1. Detect: which alert?

| Alert | Means | Go to |
|---|---|---|
| `kestrel-not-done` | more than 3 chats in 5 minutes ended without an answer | 2 |
| `kestrel-5xx` | more than 3 server errors in 5 minutes | 2 |
| `kestrel-spend-80` | today's model spending passed 80% of the cap | 5 |

Say in the team channel that you're on it, with the time. One person leads; everyone else helps them.

The alert opens about 4 minutes after the failures start (game day: threshold crossed 06:00:00, alert
open 06:03:51), and it **closes by itself** once 5 minutes pass with fewer failures, for example because
the failing traffic stopped. A closed alert is not a fix. Always finish step 4. *(game day)*

## 2. Triage: what changed, and where?

**First, which revision is failing?** The last ten chats that didn't finish. This answers the most
important question, so it comes first *(game day)*:

```text
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="kestrel"
  AND jsonPayload.event="chat" AND jsonPayload.stopped!="done"' $P --freshness=30m --limit 10 \
  --format='table(timestamp.date("%H:%M:%S"),resource.labels.revision_name,jsonPayload.stopped,trace.basename())'
```

**Then, does that revision serve customers?**

```text
gcloud run services describe kestrel $P $R --format='yaml(status.traffic)'
```

A revision with no `percent` (0%) is reached only at its tag's address: a canary before its traffic, or a
game day. Customers aren't affected. *(game day)*

- `model_error`: the model provider failed after retries. Check the provider's status page.
- `max_steps`, `token_budget`, `time_limit`: the agent went round in circles. Suspect a prompt or tool change.
- `blocked`: the input guard refused. A wave of them may be an attack (chapter 20), not a fault.

**Open one trace.** Copy a failing line's `trace` field into Cloud Trace (console, Trace explorer). The span
that is red, or much longer than the warm trace in chapter 27, is where to look.

## 3. Mitigate: roll back first, understand later

| The failing revision… | Do this |
|---|---|
| serves customers, and is newer than `stable` | `bash deploy/release.sh rollback` |
| has 0% (a tag only) | remove its tag: `release.sh gameday-end`, or `gcloud run services update-traffic kestrel $R --remove-tags=canary` |
| is `stable` itself, or every revision fails | not a release problem: see below |

Never roll back just because a newer revision exists. `rollback` moves *all* traffic to `stable`, which may
be older than the healthy revision serving now. The first game day nearly did exactly that. *(game day)*

Don't wait to understand the cause. Rolling back takes seconds, and it can be undone.

If every revision fails the same way (the provider is down): there's nothing to roll back to. Set a fallback
model (`KESTREL_FALLBACK_MODEL`, chapter 26) with a normal release, or wait and keep the channel informed.

## 4. Verify

```text
uv run kestrel smoke "$KESTREL_URL"
```

Five passes on the customers' address, then rerun step 2's log query ten minutes later: no new lines from a
revision with traffic. Don't rely on the alert closing: it closes when failures stop arriving, not when
the cause is fixed. *(game day)*

## 5. Spending

At 80% nothing is broken yet. Look at `kestrel-cost` per chat: one session asking far more than others is
abuse (chapter 26's rate limit should hold it); every chat costing more means a change made answers longer.
At 100% Kestrel answers with the budget message until midnight UTC. Raising the cap is a decision for the
shop's owner, never the person on call.

## 6. Afterwards

Within two working days, write a postmortem in `docs/postmortems/` from the template in chapter 29:
timeline with real timestamps, impact, what went well, what went wrong, and actions with owners.
Blameless: it asks what let the mistake through, not who made it.
