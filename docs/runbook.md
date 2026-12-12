# Kestrel runbook

What to do when an alert fires. Written before the first game day (chapter 29), then corrected by it.
Set these first, in every terminal you use:

```text
export KESTREL_GCP_PROJECT=YOUR-PROJECT
P="--project $KESTREL_GCP_PROJECT --region us-central1"
```

## 1. Detect: which alert?

| Alert | Means | Go to |
|---|---|---|
| `kestrel-not-done` | more than 3 chats in 5 minutes ended without an answer | 2 |
| `kestrel-5xx` | more than 3 server errors in 5 minutes | 2 |
| `kestrel-spend-80` | today's model spending passed 80% of the cap | 5 |

Say in the team channel that you're on it, with the time. One person leads; everyone else helps them.

## 2. Triage: what changed, and where?

**Which revisions have traffic?**

```text
gcloud run services describe kestrel $P --format='value(status.traffic)'
```

If a revision released in the last hour has traffic, suspect it first: go to 3.

**What do the failing chats say?** The last ten chat lines that didn't finish, with their revision:

```text
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="kestrel"
  AND jsonPayload.event="chat" AND jsonPayload.stopped!="done"' $P --freshness=30m --limit 10 \
  --format='table(timestamp,resource.labels.revision_name,jsonPayload.stopped,jsonPayload.latency_ms)'
```

- `model_error`: the model provider failed after retries. Check the provider's status page.
- `max_steps`, `token_budget`, `time_limit`: the agent went round in circles. Suspect a prompt or tool change.
- `blocked`: the input guard refused. A wave of them may be an attack (chapter 20), not a fault.

**Open one trace.** Copy a failing line's `trace` field into Cloud Trace (console, Trace explorer). The span
that is red, or much longer than the warm trace in chapter 27, is where to look.

## 3. Mitigate: roll back first, understand later

If the failing chats come from a revision newer than the one tagged `stable`:

```text
bash deploy/release.sh rollback
```

Don't wait to understand the cause. Rolling back takes seconds, and it can be undone.

If every revision fails the same way (the provider is down): there's nothing to roll back to. Set a fallback
model (`KESTREL_FALLBACK_MODEL`, chapter 26) with a normal release, or wait and keep the channel informed.

## 4. Verify

```text
uv run kestrel smoke https://kestrel-....run.app
```

Five passes, then watch the `kestrel-not-done` chart for ten minutes. The alert closes by itself once the
count stays under the threshold.

## 5. Spending

At 80% nothing is broken yet. Look at `kestrel-cost` per chat: one session asking far more than others is
abuse (chapter 26's rate limit should hold it); every chat costing more means a change made answers longer.
At 100% Kestrel answers with the budget message until midnight UTC. Raising the cap is a decision for the
shop's owner, never the person on call.

## 6. Afterwards

Within two working days, write a postmortem in `docs/postmortems/` from the template in chapter 29:
timeline with real timestamps, impact, what went well, what went wrong, and actions with owners.
Blameless: it asks what let the mistake through, not who made it.
