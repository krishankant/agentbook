# 30 · Launch: the production-readiness checklist

> **In this chapter:** the last one. Before real customers arrive, every promise the book made about production is checked against the live service, by a command. You'll learn:
>
> - **What a launch checklist is for,** and why the good ones stay short.
> - **`kestrel launch-check`.** Ten checks, each naming the chapter that taught it, run against the real project.
> - **What a checklist can't check.** The decisions that stay with people.
>
> And the live run: the first check failed twice, once on a leftover from the game day and once on a bug in the checker itself. Both were fixed, and the second run passed 10 out of 10.
>
> The chapter ends with a recap of Part V, and of the whole book.
>
> **Code:** `git checkout ch30`

---

## 0. Words you'll meet

| Word | Plain meaning | Kestrel example |
|---|---|---|
| **Launch** | Opening a service to real users. | sharing Kestrel's address with customers |
| **Production readiness** | Whether a service is safe to give to real users: limited, watched, reversible. | the ten checks |
| **Checklist** | A short list of things to confirm, each one there because of a past problem. | `kestrel launch-check` |
| **Drift** | The live service slowly differing from what the code and docs say. | a game-day setting left in the template |
| **Launch gate** | A check that must pass before launch, not after. | exit code 1 means "not ready" |

## 1. The idea in one sentence

**Every promise the book made about production is a fact you can check on the live service, so check them all, with a command, before anyone else arrives.**

```mermaid
flowchart TB
    G["gather facts<br/>gcloud, the gates,<br/>a smoke test"] --> C["ten checks,<br/>each naming its chapter"]
    C --> R{"all pass?"}
    R -- "no" --> F["fix, then<br/>run it again"]
    F --> G
    R -- "yes" --> L["launch"]
```

*Figure: the launch check. In words: facts are gathered from the live project with gcloud, from the evaluation and attack gates, and from a smoke test. Ten checks run on them, each naming the chapter that taught it. If any fail, you fix them and run it again. Only when all pass do you launch.*

## 2. Google's launch checklist

Google's SRE book has a chapter on launches. "Google defines a launch as any new code that introduces an externally visible change to an application," and by that definition "Google sometimes performs up to 70 launches per week." So launches can't depend on one person remembering everything. They use a checklist: "Checklists are used to reduce failure and ensure consistency and completeness across a variety of disciplines."

The interesting part is how they keep it useful. "Every question's importance must be substantiated, ideally by a previous launch disaster," and "Every instruction must be concrete, practical, and reasonable for developers to accomplish." The list kept growing anyway, until "adding new questions to Google's launch checklist required approval from a vice president."

Its sections are a good map of what can go wrong: Architecture and Dependencies, Integration, Capacity Planning, Failure Modes, Client Behavior, Processes and Automation, Development Process, External Dependencies, and Rollout Planning. One question from it, "Are there any manual processes required to keep the service running?", is exactly the kind of thing that bites a small team.

Kestrel takes three things from this:

1. **Every check comes from a lesson.** Each of the ten names the chapter where the book learned it, usually from a real incident.
2. **Checks are concrete.** "Max instances is 2 or less, min is 0" can be checked. "The service is scalable" can't.
3. **It stays short.** Ten checks. Anything that can't be checked by a command goes in section 6, for a person.

## 3. Ten checks

| Check | Passes when | Chapter |
|---|---|---|
| `scaling` | max instances per revision ≤ 2, min instances 0 | 25 |
| `budget` | a budget named `kestrel-…` exists | 25 |
| `secrets` | the key and session secret come from Secret Manager, and no secret-looking variable is set in plain text | 24 |
| `production settings` | `check_production()` finds nothing wrong with the template's settings | 24 |
| `gates` | the evaluation gate and both attack gates pass, replayed exactly as CI runs them | 14, 22 |
| `alerts` | `kestrel-5xx`, `kestrel-spend-80` and `kestrel-not-done` exist | 27, 29 |
| `tracing` | `KESTREL_TRACE=gcp` | 27 |
| `smoke test` | the live address passes the five questions | 28 |
| `no fault left behind` | no `KESTREL_FAULT` in the template, no game-day revision newest or with traffic | 29 |
| `teardown` | `down.sh --dry-run` would delete every kind of resource Kestrel made | 25 |

`kestrel launch-check --project P` gathers the facts with read-only gcloud commands, runs the three gates locally, and asks the live address the smoke questions. `--offline DIR` reads the same facts from files, which is how the tests check every rule without a cloud project. It prints each check, and exits with 1 if any fail, so it can gate a script or a CI job.

The `secrets` check never prints a value it finds. If someone set `OPENAI_API_KEY` as plain text, the check says so, by name only. Printing it would leak it a second time, into your terminal's scrollback.

## 4. Walk-through: the first launch check

### 4.1 Eight out of ten

```text
=== 06:21:12 launch-check 1
PASS scaling: max 2 per revision, min 0 (service-wide limit 20) (ch. 25)
PASS budget: kestrel-kestrel-agentbook-ec61 (ch. 25)
PASS secrets: from Secret Manager: KESTREL_SESSION_SECRET, OPENAI_API_KEY (ch. 24)
PASS production settings: check_production finds nothing (ch. 24)
FAIL gates: failed: eval gate (ch. 22)
PASS alerts: kestrel-5xx, kestrel-spend-80, kestrel-not-done (ch. 27)
PASS tracing: KESTREL_TRACE=gcp (ch. 27)
PASS smoke test: smoke: 5/5 passed at https://kestrel-7dbmlmlfha-uc.a.run.app (ch. 28)
FAIL no fault left behind: KESTREL_FAULT=error in the template; the newest revision is kestrel-gameday-054807 (ch. 29)
PASS teardown: down.sh --dry-run lists every resource (ch. 25)
launch-check: 8/10 pass. Not ready.
```

Two failures, and they're very different.

### 4.2 A leftover from the game day

A Cloud Run service has a **template**: the settings the next revision gets. Every deploy replaces it, and chapter 29's game day was the last deploy. So the template still said `KESTREL_FAULT=error`, and the newest revision was the faulty one.

Nothing was broken *yet*. Customers were on a healthy revision, and chapter 29's guard rails meant a stray `gcloud run services update` would make a revision that refuses to start. But one careless command away from an outage is exactly the kind of drift a launch check exists to find. Nobody would have looked at the template.

This check wasn't in the plan for this chapter. It was added because the first look at the live service's description showed the problem. That's Google's rule in miniature: a check earns its place with a real problem.

```python title="kestrel/ops/launch_check.py"
    latest = status.get("latestCreatedRevisionName", "")
    gameday_traffic = [t["revisionName"] for t in status.get("traffic", [])
                       if "gameday" in t.get("revisionName", "") and t.get("percent", 0) > 0]
    left = ([f"KESTREL_FAULT={plain['KESTREL_FAULT']} in the template"] if plain.get("KESTREL_FAULT") else []) + \
        ([f"the newest revision is {latest}"] if "gameday" in latest else []) + \
        ([f"traffic on {', '.join(gameday_traffic)}"] if gameday_traffic else [])
    add("no fault left behind", not left, "; ".join(left) or "no game day revision in the way", 29)
```

The fix is an ordinary release (chapter 28). Its deploy writes a fresh template, without the fault.

### 4.3 A bug in the checker

The evaluation gate passes in CI on every change, yet it failed here. Run by hand, its answers were the fake model's: "I can help with orders, stock and returns."

CI runs the gates with settings at the top of its job: the provider and model the recordings were made with, and `KESTREL_EVAL_CACHE=replay`. Replay looks answers up by model, so without those settings there's nothing to replay, and the gate ran the fake model instead. The launch check had copied CI's commands but not its settings.

```python title="kestrel/ops/launch_check.py"
# CI's job settings (.github/workflows/ci.yml): replay needs the provider and model the recordings were
# made with. Without them the gates ran the fake model and failed (the first live launch-check).
GATE_ENV = {"KESTREL_PROVIDER": "ollama", "KESTREL_MODEL": "qwen3.5:4b", "KESTREL_EMBEDDER": "fastembed",
            "KESTREL_RETRIEVER": "rerank", "KESTREL_EVAL_CACHE": "replay"}
```

A test, `test_gates_run_with_the_same_settings_as_ci`, reads `ci.yml` and fails if the two ever differ. A copy without a test drifts too.

**In plain words:** one failure was the service drifting from the code. The other was the checker drifting from CI. Both are drift, and both were found by running the check for real.

### 4.4 Release, and a measurement

`release.sh canary 10` from the current code passed its smoke test 5/5. On the brand-new canary, the first question took 3.0 s. The two canaries in chapter 28 took 4.9 and 6.4 s. Its trace:

```text
http /chat                   starts +     0 ms  ends +  2764 ms
store.load_session           starts +     0 ms  ends +    90 ms
agent.build                  starts +    90 ms  ends +   105 ms
agent.run                    starts +   105 ms  ends +  2697 ms
chat gpt-4o-mini             starts +   105 ms  ends +  1148 ms
execute_tool search_docs     starts +  1148 ms  ends +  1482 ms
chat gpt-4o-mini             starts +  1482 ms  ends +  2696 ms
guard.output                 starts +  2697 ms  ends +  2697 ms
store.save_session           starts +  2697 ms  ends +  2763 ms
```

`agent.build` took **15 ms**. Chapter 29's game day found 1.9 s there, and the fix, building the model during the warm-up, was written then but not measured. Now every millisecond of the first request is accounted for. Chapter 27's missing seconds took three chapters to find: a span here, a game day there, and a fresh instance to measure on.

### 4.5 Ten out of ten

After `release.sh promote`:

```text
=== 06:27:07 launch-check 2
PASS scaling: max 2 per revision, min 0 (service-wide limit 20) (ch. 25)
PASS budget: kestrel-kestrel-agentbook-ec61 (ch. 25)
PASS secrets: from Secret Manager: KESTREL_SESSION_SECRET, OPENAI_API_KEY (ch. 24)
PASS production settings: check_production finds nothing (ch. 24)
PASS gates: eval gate, attack gate, worst case, attack gate, live pass (ch. 22)
PASS alerts: kestrel-5xx, kestrel-spend-80, kestrel-not-done (ch. 27)
PASS tracing: KESTREL_TRACE=gcp (ch. 27)
PASS smoke test: smoke: 5/5 passed at https://kestrel-7dbmlmlfha-uc.a.run.app (ch. 28)
PASS no fault left behind: no game day revision in the way (ch. 29)
PASS teardown: down.sh --dry-run lists every resource (ch. 25)
launch-check: 10/10 pass
```

Notice the `scaling` line: "service-wide limit 20". Kestrel caps each *revision* at 2 instances. During a canary, two revisions can each run 2, so the real ceiling is 4. Cloud Run also has a service-wide limit, which here is 20. Kestrel's scripts never set it. The check passes, because the book's rule is per revision. But it says so out loud, which is what a check should do with something you might not know.

### 4.6 And then, tearing it down

The book's project was torn down after the review, with `deploy/down.sh --yes`, and the teardown failed halfway:

```text
Deleted package [kestrel].
ERROR: (gcloud.logging.metrics.delete) FAILED_PRECONDITION: Cannot delete metric kestrel-not-done. That metric is still used in an alerting policy.
```

`down.sh` deleted chapter 27's log-based metrics before the alert policies that use them, and Google refuses that. Tests had checked that every resource was *listed* for deletion, which is exactly what launch-check's `teardown` check confirms too, but not the *order*. And the alerts arrived in chapter 27, two chapters after the last real teardown. The fix puts the policies first, with a test (`test_down_deletes_alert_policies_before_the_metrics_they_use`). Run again, the script skipped what was already gone and finished:

```text
  (already gone: service kestrel)
…
Deleted policy [5244042875230099098].
…
Deleted [kestrel-not-done].
```

The fix came after this chapter was first written. The chapter tags from `ch27` on hadn't been published yet, so they were updated to carry it: `git checkout ch30` has the right order.

Two lessons for the price of one. A plan that's never run is a guess, even when every item on it is right. And making the script safe to rerun, skipping what's already gone, is what turned a half-finished teardown into a two-minute fix.

## 5. Launch-check in your own routine

- **Before launch,** and after any change to the project made by hand.
- **After every game day,** since chapter 29 showed what it can leave behind.
- **On a schedule,** to catch drift: someone raises max instances "just for today", or deletes an alert that was noisy.

It's read-only, apart from the five smoke questions (a fraction of a cent). It never changes anything: it tells you, and you decide.

## 6. What a checklist can't check

A command can check settings. These stay with people, and the shop's owner should answer each one before launch:

| Question | Why it matters |
|---|---|
| Who gets the alerts, and are they expecting to? | the book's alerts go to the console only. An alert nobody sees is no alert |
| Who answers a handoff to a person (chapter 6)? | the agent promises a human; someone has to be there |
| What does the privacy notice say about conversations being stored, and for how long? | Kestrel stores conversations, sign-in codes and feedback notes |
| Who reads the weekly review sample (chapter 29)? | the loop that finds what tests miss only works if someone reads it |
| Who may raise the spending cap? | the person on call shouldn't decide alone (chapter 29's runbook) |
| When is the next game day? | a runbook that isn't practised goes stale |

## 7. Part V in one table

| Chapter | Kestrel gained | The lesson |
|---|---|---|
| 23 · Serving | a web service, streaming, timeouts, sign-in | a conversation belongs to its owner, never to whoever has its id |
| 24 · Packaging | one image, settings from outside, `check_production` | refuse to start with a bad setting, rather than fail later |
| 25 · Cloud Run | a shared store, max 2 instances, a budget, `down.sh` | cap the cost before the first user, and know how to delete it all |
| 26 · Rate limits and cost | a token bucket, a gateway with a daily cap | one user, or one bug, shouldn't spend the month's budget in an hour |
| 27 · Observability | traces, structured logs, signals, alerts | you can't fix what you can't see |
| 28 · Safe releases | canary, smoke test, rollback, keyless CI | run every version at its own address before customers reach it |
| 29 · Incidents | feedback, a review sample, a game day, a runbook, a postmortem | practise the bad day while nothing is at stake |
| 30 · Launch | `kestrel launch-check` | check every promise on the live service, with a command |

## 8. The whole book in one paragraph

You started with one API call (chapter 1). You gave it a loop and tools (Part I), so it could act. You gave it the shop's documents, with search and citations (Part II), so it answers from sources instead of memory. You measured it with a test set, graders and a gate in CI (Part III), so you know when a change makes it worse. You attacked it, and defended it with guards and least privilege (Part IV), so it holds up against people trying to misuse it. And you put it on the internet with limits, signals, safe releases, a practised response and a launch check (Part V), so real customers can use it, and you can see it, pay for it, and change it without fear. Every chapter left Kestrel a little more ready for a real customer, and every number the book reports as measured came from running it. The few that couldn't be measured are marked illustrative.

## 9. Build it

```text
uv run pytest -q tests/test_launch_check.py
uv run kestrel launch-check --offline tests/fixtures/launch     # no cloud needed
uv run kestrel launch-check --project YOUR-PROJECT              # read-only, plus five smoke questions
```

- `test_launch_check_all_green_fixture`: every check passes, and every check names a chapter.
- `test_launch_check_flags_plain_env_secret`, and it never prints the value.
- `test_launch_check_flags_missing_budget`, `test_launch_check_flags_scaling`, and `test_launch_check_flags_a_fault_left_in_the_template`.
- `test_gates_run_with_the_same_settings_as_ci`.

## 10. What this doesn't do yet

| Gap | Why it matters | Where |
|---|---|---|
| It doesn't run on a schedule | drift between runs goes unseen | a scheduled CI job with read-only credentials |
| The budget check only checks that one exists | a $1,000 budget passes | compare the amount with what you expect |
| No check of who receives alerts | console-only alerts pass | add one when someone is on call |
| Section 6's questions are on paper | nothing reminds anyone | a launch document, signed off by the owner |

## 11. Pitfalls

| Pitfall | Why it hurts | Instead |
|---|---|---|
| A checklist that only grows | nobody reads a long one | every check earns its place with a real problem |
| Vague checks ("is it secure?") | can't pass or fail | something a command can confirm |
| Copying CI's commands without its settings | the check fails for the wrong reason, or passes for one | test that they match |
| Printing a secret the check found | leaks it again | name it, never show it |
| Checking once, at launch | drift starts the next day | run it after changes, and on a schedule |
| Treating 10/10 as "done" | the human questions remain | answer section 6 too |

## 12. Self-check

1. How does Google define a launch?
2. What must justify each question on Google's launch checklist?
3. Name four of Kestrel's ten checks and the chapter each comes from.
4. Why did the first launch check fail the evaluation gate?
5. What was left behind by the game day, and why did it matter if customers weren't affected?
6. How did the release fix it?
7. What did `agent.build` take on the fresh canary, and what had the game day found there?
8. What does "service-wide limit 20" warn you about?
9. Why does the `secrets` check never print the value it found?
10. Name two launch questions a command can't answer.

<details>
<summary>Answers</summary>

1. "any new code that introduces an externally visible change to an application."
2. "Every question's importance must be substantiated, ideally by a previous launch disaster."
3. Any four from section 3's table, for example `scaling` (25), `secrets` (24), `alerts` (27, 29), `smoke test` (28).
4. It ran the gates without CI's settings, so there were no recordings to replay and the fake model answered.
5. `KESTREL_FAULT=error` in the service's template, and a game-day revision as the newest. A careless update or promote was one command from trouble.
6. A deploy writes a fresh template, without the fault, and a new newest revision.
7. 15 ms. The game day had found 1.9 s with no span there.
8. Kestrel caps each revision at 2, so a canary can run 4 instances in total. The service-wide limit, which Kestrel never set, is 20.
9. Printing it would leak it again, into the terminal and any log of it.
10. Any two from section 6: who gets alerts, who answers handoffs, the privacy notice, who reads the review sample, who may raise the cap, when the next game day is.

</details>

## Key terms

- **Launch:** opening a service to real users.
- **Production readiness:** limited, watched, reversible, and checked.
- **Launch checklist:** short, concrete checks, each justified by a past problem.
- **Drift:** the live service slowly differing from the code and the docs.
- **Launch gate:** a check that must pass before launch.

## Sources

- Google, *Site Reliability Engineering*, chapter 27, "Reliable Product Launches at Scale": https://sre.google/sre-book/reliable-product-launches/
- Google, *Site Reliability Engineering*, appendix E, "Launch Coordination Checklist": https://sre.google/sre-book/launch-checklist/
- Google Cloud, "Set maximum instances for services": https://cloud.google.com/run/docs/configuring/max-instances
