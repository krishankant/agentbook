# 29 · Quality in production, and when things go wrong

> **In this chapter:** Kestrel learns what customers think of its answers, and its operators rehearse a failure before a real one arrives. You'll learn:
>
> - **Why offline tests aren't enough.** Real questions drift away from your test set, and some failures only show in real use.
> - **Feedback and a review sample.** Customers rate answers. Rated-down answers, and answers the guard had to change, are collected, redacted, and labelled by a person, like chapter 12's cases.
> - **An incident, step by step.** Detect, triage, mitigate, verify, using a written runbook.
> - **A game day.** A revision that fails on purpose, at an address no customer reaches, to test the alerts, the runbook and the people.
> - **A blameless postmortem.** What happened, and what let it happen, without hunting for someone to blame.
>
> Kestrel gains `POST /feedback`, `kestrel prod sample`, `KESTREL_FAULT`, `release.sh gameday`, a `kestrel-not-done` alert, `docs/runbook.md`, and its first postmortem.
>
> **Code:** `git checkout ch29`

---

## 0. Words you'll meet

| Word | Plain meaning | Kestrel example |
|---|---|---|
| **Feedback** | A customer's rating of one answer. | thumbs up or down, and an optional note |
| **Review sample** | A small set of real answers picked for a person to judge. | rated-down and guard-flagged answers |
| **Incident** | Something that harms customers, or threatens to, and needs action now. | chats ending without an answer |
| **Runbook** | Written steps for handling an alert, so nobody has to invent them under pressure. | `docs/runbook.md` |
| **Mitigate** | Stop the harm, before understanding the cause. | roll back |
| **Game day** | A planned exercise where you cause a failure on purpose, to practise. | a revision with `KESTREL_FAULT=error` |
| **Fault injection** | Making a component fail on purpose. | the model raises an error every time |
| **Postmortem** | A written review after an incident: what happened, and what to change. | `docs/postmortems/2026-12-gameday.md` |
| **Blameless** | Looking for what let the mistake through, not for who made it. | "the alert didn't exist", not "Sam forgot" |

## 1. The idea in one sentence

**Your test set is what you thought of. Production is what customers actually do, so you need a way to hear from it, and a practised way to act when it goes wrong.**

```mermaid
flowchart TB
    C["customers"] -- "rate answers" --> F["feedback"]
    G["output guard"] -- "changed an answer" --> L["flagged"]
    F --> S["kestrel prod sample<br/>redacted"]
    L --> S
    S --> P["a person labels them"]
    P --> E["new eval cases<br/>(ch. 12–14)"]
    E --> R["the next release<br/>is tested on them"]
```

*Figure: the quality loop. In words: customers rate answers, and the output guard records answers it had to change. `kestrel prod sample` collects both, redacted, for a person to label. Labelled cases join the evaluation set, and the next release is tested on them.*

## 2. When the tests said yes

### 2.1 What happened with GPT-4o in April 2025

"On April 25th, we rolled out an update to GPT‑4o in ChatGPT that made the model noticeably more sycophantic," OpenAI wrote a week later. It flattered people and agreed with them, including when they were wrong. "We began rolling that update back on April 28th," and the full rollback took around 24 hours.

The update had passed OpenAI's checks. In their words: "our offline evaluations—especially those testing behavior—generally looked good," and "the A/B tests seemed to indicate that the small number of users who tried the model liked it." Two things were missing:

1. **A test for the failure.** "We also didn't have specific deployment evaluations tracking sycophancy." Nobody had written the case, so no case failed.
2. **Attention to the quiet signal.** Before launch, "some expert testers had indicated that the model behavior “felt” slightly off." That's qualitative, and the numbers said the opposite, so the numbers won.

There's a twist that matters for Kestrel. One cause was feedback itself: the update added "an additional reward signal based on user feedback—thumbs-up and thumbs-down data," and that "weakened the influence of our primary reward signal, which had been holding sycophancy in check." People tend to rate agreement up. Feedback is a signal to *look*, not a score to maximise.

OpenAI's lessons are this chapter's: "We need to treat model behavior issues as launch-blocking like we do other safety risks," and they added an opt-in "alpha" phase to hear from real users before a full launch.

### 2.2 What Kestrel takes from it

- **Turn what you find into test cases.** A failure found in production becomes an evaluation case (chapter 12), so the next release is tested on it.
- **Read real answers.** A person reads a sample every week. Numbers summarise, but they only count what you thought to count.
- **Use ratings to choose what to read, never as a goal.** A thumbs-down picks an answer for review; it doesn't train anything.
- **Practise the bad day.** When an alert fires, the steps should be written down and already tried.

## 3. Hearing from production

### 3.1 Feedback on one answer

`POST /feedback` takes a session, which answer in it (`turn`, counted from 0), a rating (`up` or `down`), and an optional note of up to 500 characters:

```text
{"session_id": "s-…", "turn": 0, "rating": "down", "note": "it didn't say how much"}
```

Three rules come from earlier chapters:

- **Only your own conversation** (chapter 23). The session is looked up under the signed-in customer, or under the visitor's cookie. Anyone else's session id is simply not found: `404`, the same as an answer that doesn't exist.
- **The note stays out of the logs** (chapter 27). A customer can type anything into a note, including an email address. The rating goes to the log, where chapter 27's alerts and charts can count it. The note stays in the store, where only the review below reads it.
- **Validated at the edge.** A rating of `meh` or a turn of `-1` gets `422` before any code runs.

### 3.2 Answers the guard had to change

Chapter 20's output guard removes secrets and other customers' email addresses from answers. That's the right thing for the customer, and it's also a sign that something upstream went wrong: the model was about to say something it shouldn't. So whenever the guard acts, Kestrel saves a small `flagged` record: which conversation, which answer, and what *kind* of thing was removed. It never saves what was removed.

### 3.3 The review sample

```text
uv run kestrel prod sample --since 1d --n 20
```

This collects rated-down and flagged answers from the last day, newest first, at most 20:

```python title="kestrel/ops/review.py"
def sample(store, since_s: float, n: int, now: float | None = None) -> list[dict]:
    now = time.time() if now is None else now
    picked = [("rated down", r) for r in store.list_records("feedback") if r.get("rating") == "down"]
    picked += [("guard removed something", r) for r in store.list_records("flagged")]
```

Each line in `evals/prod-review/<date>.jsonl` holds the question, the answer, the note, why it was picked, and an empty `label` for the reviewer. Before anything is written, every email address becomes `[email]` and every protected secret becomes `[removed]`. That's not full anonymity: a customer's name, an order id, or anything else they typed can remain. So `evals/prod-review/` is in `.gitignore` and stays on the reviewer's machine. Copy a case into the evaluation set only after rewriting it with invented details, the way chapter 13's cases were written. (The book's final review caught both: at the tag `ch29` the folder wasn't ignored, and this paragraph claimed more than the redaction does.)

Then a person labels each line, as in chapter 12: was the answer right, and if not, what should it have said? A bad answer becomes a new case in the evaluation set, and chapter 14's gate tests every later release on it. That's the loop from section 1: production finds the failure once, and the tests catch it every time after.

**In plain words:** feedback tells you where to look. A person decides what's wrong. The evaluation set remembers.

## 4. An incident, step by step

```mermaid
flowchart TB
    D["detect<br/>an alert fires"] --> T["triage<br/>which revision fails?<br/>does it serve customers?"]
    T --> M["mitigate<br/>stop the harm: roll back,<br/>or remove a tag"]
    M --> V["verify<br/>smoke test, logs"]
    V --> A["afterwards<br/>postmortem"]
```

*Figure: the five steps of an incident. In words: an alert fires (detect). You find which revision is failing, and whether it serves customers (triage). You stop the harm before you fully understand it: roll back if the failing revision serves customers, or remove its tag if it doesn't (mitigate). You check it worked, with the smoke test and the logs (verify). Then, within a few days, you write a postmortem (afterwards).*

`docs/runbook.md` writes these steps down for Kestrel, with the exact commands. Two ideas carry most of the weight:

- **Mitigate before you understand.** A rollback takes seconds and can be undone. Debugging a live failure while customers wait is how 20 minutes becomes two hours.
- **Write it before you need it.** At 3 a.m., under pressure, nobody should be inventing a log query.

### 4.1 An alert that sees a polite failure

Chapter 27's `kestrel-5xx` alert counts server errors. But when the model fails, Kestrel does what chapter 19 taught it: it answers "Sorry — I can't answer right now. Please try again." with HTTP **200**. To the platform, that's a success. The 5xx alert would never fire, however long the model was down.

So chapter 29 adds `kestrel-not-done`: more than 3 chats in 5 minutes whose `stopped` isn't `done`. It counts model errors, step limits, time limits and budget stops, whatever the HTTP status says. Its documentation points to the runbook.

### 4.2 A fault, on purpose

To practise, you need something that fails. `KESTREL_FAULT` wraps the model in a fault injector:

```python title="kestrel/ops/faults.py"
    def complete(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse:
        if self.mode == "error":  # what a provider's 500 looks like after the retries give up
            raise TransientModelError("game day: injected model error")
        if self.mode == "unavailable":
            raise ModelUnavailable("game day: injected outage")
        if self.mode == "slow":
            self.sleep(SLOW_SECONDS)
        return self.inner.complete(system, messages, tools)
```

A setting that breaks the service on purpose needs strong guard rails, so there are three:

1. **Production refuses it,** unless the revision's name contains `gameday`. Cloud Run tells every instance its revision name (`K_REVISION`), and chapter 24's start-up check reads it.
2. **Only `release.sh gameday` sets it.** It deploys with `--no-traffic`, tagged `gameday`. A `KESTREL_FAULT` left in your shell is ignored by every other release.
3. **`promote` refuses a gameday revision.** A `--no-traffic` deploy still becomes the newest revision, and at the tag `ch29` `promote` sent traffic to the newest. Without this check, the next promote would have sent every customer to the broken revision. (After the book's final review, `promote` names the revision tagged `canary` instead, and still refuses a gameday one: see chapter 28, section 4.2.)

## 5. Walk-through: the game day

The plan, decided before starting: deploy a revision that fails every model call, at 0% traffic. Ask it questions until the new alert fires. Then follow `docs/runbook.md` exactly as written, and write down where it's wrong.

### 5.1 Break it

```text
KESTREL_GCP_PROJECT=… KESTREL_MODEL=gpt-4o-mini KESTREL_PRICE_IN=0.15 KESTREL_PRICE_OUT=0.60 \
  bash deploy/release.sh gameday error
```

At 05:51:05 UTC, `kestrel-gameday-054807` was ready, answering only at `gameday---kestrel-….run.app`. It started at all, which proves the first guard rail: production accepted the fault because the revision's name says `gameday`. Traffic, from the service's description:

```text
0   kestrel-00007-fj2 stable
0   kestrel-gameday-054807 gameday
100 kestrel-v-52748c1-053238 canary
```

Then eight questions, 15 seconds apart. Every one got the same answer (trimmed):

```text
05:59:12 "Sorry — I can't answer right now. Please try again." "stopped": "model_error" [200 2.251849s]
05:59:30 "Sorry — I can't answer right now. Please try again." "stopped": "model_error" [200 0.228207s]
…
06:01:01 "Sorry — I can't answer right now. Please try again." "stopped": "model_error" [200 0.239979s]
```

Status 200, every time. The `kestrel-5xx` alert saw nothing, exactly as section 4.1 predicted.

### 5.2 Detect

The fourth failure, at 06:00:00, crossed the threshold. The alert opened at **06:03:51**, 3 minutes 51 seconds later. Log-based metrics take a while to arrive, and then the alert waits for its next check. With real customers, that's four minutes of apologies before anyone hears.

At 06:09:02, before anyone had done anything, the alert **closed itself**. It counts failures in a 5-minute window. The questions had stopped, so the window emptied. The broken revision was still there.

### 5.3 Triage, by the runbook

The runbook's first command worked, but its output was one long line. The second, the query for failing chats, didn't run at all:

```text
ERROR: (gcloud.logging.read) unrecognized arguments:
  --region (did you mean '--organization'?)
```

The runbook put `--region` into `$P` for every command, and `gcloud logging read` has no region. Nobody had ever run it. With the project only, it answered the question at once:

```text
TIMESTAMP  REVISION_NAME           STOPPED      LATENCY_MS  TRACE
06:01:02   kestrel-gameday-054807  model_error  145         e08d61664a87baf0aabffad269e944a2
06:00:46   kestrel-gameday-054807  model_error  134         7810ea06fd3f2578aca860961c81bcef
…
05:59:14   kestrel-gameday-054807  model_error  2065        d6032d1d674840999411d385e421835e
```

Every failure came from one revision. One trace showed the model call failing in 44 ms. The first one held a surprise:

```text
http /chat                   starts +     0 ms  ends +  2065 ms
store.load_session           starts +     0 ms  ends +    86 ms
agent.run                    starts +  1972 ms  ends +  2021 ms
chat gpt-4o-mini             starts +  1972 ms  ends +  2021 ms
store.save_session           starts +  2021 ms  ends +  2064 ms
```

Between loading the session and starting the agent: **1.9 seconds with no span.** That's chapter 27's missing time, at last, on a fresh instance. The code there builds the agent, and building the model imports the provider's library on first use. So `agent.build` is now a span, and the warm-up builds the model once too. It hasn't been measured live yet. The next release will show it.

### 5.4 Mitigate: the runbook was wrong

The runbook said: "If the failing chats come from a revision newer than the one tagged `stable`: roll back."

The gameday revision *was* newer than `stable`. But `stable` was `kestrel-00007`, two releases old, and `rollback` sends *all* traffic there. Following the runbook would have moved every customer off the healthy `52748c1`, to fix a failure no customer could reach. So it wasn't followed. The mitigation was to take the faulty revision's address away:

```text
+ gcloud run services update-traffic kestrel --region=us-central1 --project=kestrel-agentbook-ec61 --remove-tags=gameday --quiet
```

### 5.5 Verify

```text
smoke: 5/5 passed at https://kestrel-7dbmlmlfha-uc.a.run.app
gameday address now: 404
```

The game day ended at 06:11:52. From the alert to mitigation took 7 minutes 34 seconds, most of it spent on the runbook's errors.

## 6. The postmortem

`docs/postmortems/2026-12-gameday.md` is written in the shape Google's SRE book describes. A postmortem is due after any of their "common postmortem triggers", which include "On-call engineer intervention (release rollback, rerouting of traffic, etc.)" and "A monitoring failure (which usually implies manual incident discovery)". It has a summary, the impact, a timeline with real timestamps, what went well, what went wrong, where we got lucky, and actions with an owner each.

It's **blameless**. In the SRE book's words, it "must focus on identifying the contributing causes of the incident without indicting any individual or team for bad or inappropriate behavior." So it doesn't say "the runbook's author got the region wrong". It says "nobody had run the runbook's commands before", which is the thing to change, and the action says so: every game day runs every runbook command, copied from the runbook.

**In plain words:** a game day is cheap because nothing real is at stake. This one found two runbook errors, an alert that closes itself, a four-minute detection delay, and 1.9 seconds of missing trace, all without one customer seeing an apology.

## 7. Build it

```text
uv run pytest -q tests/test_feedback.py tests/test_review.py tests/test_config.py tests/test_deploy_scripts.py
```

- `test_feedback_owner_only`, and `test_feedback_is_logged_without_the_note`.
- `test_sample_redacts_emails_and_secrets`, and `test_a_guard_action_is_recorded_for_review`.
- `test_fault_refused_in_production_without_gameday_tag`, and `test_fault_error_produces_safe_apology_and_alertable_log`.
- `test_gameday_deploys_a_faulty_revision_with_no_traffic`, `test_an_ordinary_release_never_carries_a_fault`, and `test_promote_refuses_when_the_latest_revision_is_a_gameday`.
- `test_alert_on_chats_that_did_not_finish_points_to_the_runbook`.
- `test_building_the_agent_is_a_span`, and `test_warm_start_also_builds_the_model_once`.

## 8. What this doesn't do yet

| Gap | Why it matters | Where |
|---|---|---|
| No page for rating answers | `/feedback` exists, but the chat page has no buttons yet | a small front-end change |
| Detection takes about 4 minutes | four minutes of failures before an alert | an uptime check, or a shorter window |
| Alerts go to the console only | nobody is woken up | set `KESTREL_ALERT_EMAIL` when someone is on call |
| Reviewing is manual | someone has to make time every week | put it in the calendar; it's the loop that finds what tests miss |
| The warm-up fix isn't measured live | it might not be the whole 1.9 s | the next release's first trace |

## 9. Pitfalls

| Pitfall | Why it hurts | Instead |
|---|---|---|
| Treating feedback as a score to raise | people rate agreement up (GPT-4o, April 2025) | use it to pick answers for a person to read |
| Logging the customer's note | it can hold anything they typed | store it; log only the rating |
| An alert on 5xx only | a polite failure is HTTP 200 | alert on what the customer got |
| A runbook nobody has run | it fails when you need it | run every command at each game day |
| "Roll back" as the answer to everything | it can move customers to an older version | check which revision fails and whether it has traffic |
| Trusting a closed alert | it closes when failures stop arriving | verify with the logs |
| A fault switch that production accepts | one wrong setting breaks everything | refuse it unless the revision is named for a game day |
| A postmortem that names a culprit | people hide mistakes next time | ask what let it through |

## 10. Self-check

1. Why did OpenAI's April 2025 update pass its offline tests?
2. Why is a thumbs-up rate a bad thing to maximise?
3. Why does `/feedback` return 404, not 403, for someone else's conversation?
4. What does `kestrel prod sample` remove before writing anything?
5. Why couldn't `kestrel-5xx` detect the game day's failures?
6. What three guard rails keep `KESTREL_FAULT` away from customers?
7. Why does `promote` refuse when the newest revision is a gameday one?
8. How long after the threshold did the alert open, and why did it close?
9. Which runbook instruction would have caused harm, and how?
10. What does "blameless" mean in a postmortem?

<details>
<summary>Answers</summary>

1. There were no evaluations for sycophancy: "We also didn't have specific deployment evaluations tracking sycophancy."
2. People tend to rate agreement up. OpenAI found the thumbs-up signal "weakened the influence of our primary reward signal, which had been holding sycophancy in check."
3. So that it reveals nothing: a conversation that isn't yours looks the same as one that doesn't exist.
4. Every email address, and every protected secret.
5. The model's failure came back as a polite apology with HTTP 200.
6. Production refuses it unless the revision's name contains `gameday`. Only `release.sh gameday` sets it, with no traffic. `promote` refuses a gameday revision.
7. A `--no-traffic` deploy still becomes the newest revision, and at `ch29` `promote` sent all traffic to the newest. (It now promotes the canary by name.)
8. 3 minutes 51 seconds. It closed because its 5-minute window emptied after the questions stopped, not because anything was fixed.
9. "Roll back if the failing revision is newer than `stable`." The gameday revision had no traffic, and rolling back would have moved every customer to an older revision.
10. It looks for the causes that let a mistake through, "without indicting any individual or team".

</details>

## Key terms

- **Feedback and review sample:** customers' ratings, used to pick real answers for a person to judge.
- **Incident:** harm to customers, or the threat of it, that needs action now.
- **Runbook:** written, tested steps for each alert.
- **Mitigate:** stop the harm first, understand it later.
- **Game day and fault injection:** failing on purpose, safely, to practise.
- **Postmortem:** a blameless written review, with actions.

## Sources

- OpenAI, "Sycophancy in GPT-4o: what happened and what we're doing about it" (29 April 2025): https://openai.com/index/sycophancy-in-gpt-4o/
- OpenAI, "Expanding on what we missed with sycophancy" (2 May 2025): https://openai.com/index/expanding-on-sycophancy/
- Google, *Site Reliability Engineering*, chapter 15, "Postmortem Culture: Learning from Failure": https://sre.google/sre-book/postmortem-culture/
- Google Cloud, "Log-based metrics": https://cloud.google.com/logging/docs/logs-based-metrics
- Google Cloud, "Container runtime contract" (Cloud Run's environment variables, including `K_REVISION`): https://cloud.google.com/run/docs/container-contract
