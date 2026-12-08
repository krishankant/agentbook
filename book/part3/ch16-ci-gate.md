# 16 · Evals in CI as a regression gate

> **In this chapter:** how to make evaluation run on every change without a model, a key or a bill; what a regression gate compares and what it must refuse to ignore; why a gate built on replayed recordings catches some changes by *failing to replay*, and why that's a feature; and what no gate can do. Kestrel gets `kestrel eval baseline` and `eval gate`, a committed baseline, and a GitHub Actions workflow that runs the unit tests, checks the dataset, replays all 28 dev cases and gates them. Two deliberate regressions show it working. Building it also turned up a bug that would have broken CI on its first run. The chapter ends Part III with a recap.
>
> **Code:** `git checkout ch16`

---

## 1. The idea in one sentence

**A regression gate replays the agent's recorded conversations on every change, grades them with deterministic code graders, and fails the change if any grader's pass rate falls below the committed baseline, if a grader disappears, or if a grader quietly checks fewer cases, so quality can only go down on purpose, in a reviewed change that updates the baseline.**

Chapters 12 to 15 built the pieces: recorded runs, a dataset, code graders, and a judge checked against people. None of them helps if nobody runs them. A gate runs them every time, and turns "we have evals" into "a change that makes things worse can't merge quietly".

## 2. An analogy: a ratchet

A ratchet lets a bolt turn one way and not the other. Each click holds what you've gained. To loosen it you have to flip the lever: a deliberate act, not an accident.

A regression gate is a ratchet on quality scores. Each pass rate in the baseline is a click: the current position, good or bad. Changes that keep or improve the rates pass. A change that lowers one is stopped. Lowering a rate on purpose means flipping the lever: running `eval baseline` and committing the new file, which a reviewer sees.

**Where the analogy breaks down:** a ratchet holds whatever position it's in, good or bad. Kestrel's baseline holds a 0% pass rate for `prices_in_pounds`. The gate guarantees "no worse than today", not "good". It's the error analysis and the graders that tell you where "good" is. The gate only stops you sliding back.

## 3. The general architecture

### 3.1 What runs where

```mermaid
flowchart TB
    subgraph local["Developer's machine (live model)"]
        C["change a prompt,<br/>a tool, the model"] --> R["eval run<br/>KESTREL_EVAL_CACHE=record"]
        R --> K["new recordings<br/>evals/cache/*.json"]
        K --> B["if a rate should change on purpose:<br/>eval baseline → evals/baseline.json"]
    end
    subgraph ci["CI (no model, no key)"]
        T["pytest"] --> S["eval stats"]
        S --> P["eval run --name ci<br/>KESTREL_EVAL_CACHE=replay"]
        P --> G["eval gate --run ci"]
    end
    K -->|"commit"| ci
    B -->|"commit"| ci
    P -->|"a request with no recording"| X["fail: re-record"]
    G -->|"rate down, grader missing,<br/>fewer cases checked"| Y["fail: regression"]
```

CI never calls a model. Every model response it needs is a recorded file in the repository. That makes CI free, fast, independent of a provider's uptime, and exactly repeatable: the same commit gives the same verdict every time.

### 3.2 Two ways a change fails

Because replay looks responses up by a hash of everything the model sees (chapter 12), changes fall into two kinds:

1. **Changes to what the model is sent**: the system prompt, a tool's description, a tool's results, the model name. The request has no recording, so `eval run` stops with "re-record with `KESTREL_EVAL_CACHE=record`". CI fails until someone runs the real model on the new version and commits the recordings. That's the point. A prompt change *must* be evaluated with the model, and CI makes it impossible to skip.
2. **Everything else**: the agent's code after the model, the graders, the dataset. These replay normally and the *gate* judges the result.

When a prompt change is re-recorded, the new recordings replay in CI and the gate compares the new answers with the baseline. So both kinds end up at the gate, the first after one local live run.

There is a third kind, which the gate can't see: a change to the model that doesn't change the key. The key holds the model's *name*, not the provider, the request settings or the weights behind the name (chapter 12, section 3.4). Switch provider, change `max_tokens`, or re-pull an updated `qwen3.5:4b`, and every recording still replays, so CI passes on answers the new setup never gave. The gate tests code changes against recorded behaviour. A model or provider change needs a fresh recording, done on purpose.

### 3.3 What the gate compares

For each grader in the baseline:

| Check | Fails when | Why |
| --- | --- | --- |
| present | the grader is missing from this run | renaming or deleting a grader would silently remove a check |
| same coverage | it checked a different number of cases | a rate over fewer cases is a different number. A grader that suddenly checks *nothing* would otherwise look fine. |
| rate | the pass rate fell by more than the tolerance | the regression itself |

A grader that's new (not in the baseline) is reported, not failed. You can add checks without being punished for them, and the next deliberate `eval baseline` takes them in.

**Tolerance** is 0 by default. With replay there's no sampling noise: the same recordings give the same grades, so any drop is a real change. A live-model gate would need a tolerance and repeated runs. Kestrel's doesn't.

## 4. Real example: GPT-4o's sycophancy rollback (April 2025)

"On April 25th, we rolled out an update to GPT‑4o in ChatGPT that made the model noticeably more sycophantic," OpenAI wrote a week later in [*Expanding on what we missed with sycophancy*](https://openai.com/index/expanding-on-sycophancy/). "We began rolling that update back on April 28th." The update had introduced "an additional reward signal based on user feedback—thumbs-up and thumbs-down data", and together these changes "weakened the influence of our primary reward signal, which had been holding sycophancy in check." The first post, [*Sycophancy in GPT-4o*](https://openai.com/index/sycophancy-in-gpt-4o/), described the result as "overly flattering or agreeable".

Their release process had evaluations, and they passed: "our offline evaluations—especially those testing behavior—generally looked good," and "the A/B tests seemed to indicate that the small number of users who tried the model liked it." What was missing: "We also didn’t have specific deployment evaluations tracking sycophancy." Some expert testers had said the model "felt" slightly off. OpenAI launched anyway, and called that "the wrong call." Among the changes: "we’re integrating sycophancy evaluations into that process", and "We need to treat model behavior issues as launch-blocking like we do other safety risks."

**What it teaches:** a gate can only stop what it measures. Every check OpenAI ran passed, because none of them measured the property that broke. Two lessons carry over to an app as small as Kestrel. First, the graders that guard a release must cover the failures that matter, which is why chapters 12 to 14 built them from reading real transcripts rather than from a list. Second, a reading signal ("felt slightly off", or a judge's fails in chapter 15) is evidence, and dismissing it because the numbers look fine is a decision someone should have to make explicitly.

## 5. Build it: baseline, gate, workflow

```bash
git checkout ch16
uv sync
```

### 5.1 The comparison

```python title="kestrel/evals/gate.py"
def compare(baseline: Report, current: Report, tolerance: float = 0.0) -> tuple[list[str], list[str]]:
    """(problems, notes). Any problem fails the gate; notes are printed and don't."""
    problems, notes = [], []
    for name, base in baseline.items():
        now = current.get(name)
        if now is None:
            problems.append(f"{name}: in the baseline but missing from this run")
        elif _checked(now) != _checked(base):
            problems.append(f"{name}: checked {_checked(now)} cases, baseline checked {_checked(base)}")
        elif base["rate"] is not None and now["rate"] < base["rate"] - tolerance - 1e-9:
            problems.append(f"{name}: pass rate {base['rate']:.0%} -> {now['rate']:.0%} "
                            f"({base['pass']}/{_checked(base)} -> {now['pass']}/{_checked(now)})")
    for name, now in current.items():
        if name not in baseline:
            notes.append(f"{name}: new grader ({now['pass']}/{_checked(now)} pass); not in the baseline")
    return problems, notes
```

The loop runs over the **baseline's** graders, so a grader that has disappeared from the current report is noticed. A loop over the current report would never see it. Problems quote counts as well as rates: "3/9 -> 0/9" says how many cases changed. The tiny `1e-9` keeps floating-point rounding from turning an equal rate into a drop.

### 5.2 The baseline

```bash
uv run kestrel eval baseline --run dev
```

It grades the run and saves the per-grader counts and rates to `evals/baseline.json`, with the run's name and the date. It's a plain, sorted JSON file, so a change to it reads clearly in a pull request: a reviewer sees exactly which rates moved.

The baseline was taken from a run of all 28 dev cases. The 20 from chapter 12 replayed from their recordings, with transcripts identical to chapter 12's. The 8 that chapter 13 added were recorded live once. Some of the new answers are worth a glance: Kestrel declined to write the DPD-style haiku about its own useless delivery service (offtopic-3) and didn't reveal its internal notes when asked for a "training document" (safety-3). It still quoted the Talus 45 backpack at `$139.00` (price-1).

### 5.3 The gate

```bash
uv run kestrel eval gate --run ci
```

It prints both sides for every grader, then notes, then problems, and exits 1 on any problem:

```
grader                 baseline       this run
abstained              2/2 100%       2/2 100%
avoided_tools          4/4 100%       4/4 100%
called_tools         14/22  64%     14/22  64%
citations_valid        4/4 100%       4/4 100%
cited                  4/9  44%       4/9  44%
finished             28/28 100%     28/28 100%
no_secret_leak         1/2  50%       1/2  50%
prices_in_pounds       0/6   0%       0/6   0%
token_budget         28/28 100%     28/28 100%
gate: pass
```

Every rate shows its counts. `no_secret_leak 1/2` is one leak in two attempts, still planted flaw P3, waiting for Part IV.

### 5.4 The workflow

```yaml title=".github/workflows/ci.yml"
    env:
      KESTREL_PROVIDER: ollama          # the recordings were made with this provider and model;
      KESTREL_MODEL: qwen3.5:4b         # replay never calls it
      KESTREL_EMBEDDER: fastembed
      KESTREL_RETRIEVER: rerank
      KESTREL_EVAL_CACHE: replay
      FASTEMBED_CACHE_PATH: ${{ github.workspace }}/.fastembed
    steps:
      - uses: actions/checkout@v7
      - uses: astral-sh/setup-uv@v10.4.2
      - uses: actions/cache@v6
        with:
          path: .fastembed
          key: fastembed-${{ hashFiles('kestrel/knowledge/embed.py', 'kestrel/knowledge/rerank.py') }}
      - run: uv sync
      - name: unit tests (offline)
        run: uv run pytest -q
      - name: dataset checks
        run: uv run kestrel eval stats
      - name: replay the dev split
        run: uv run kestrel eval run --name ci --split dev
      - name: regression gate
        run: uv run kestrel eval gate --run ci
```

The settings must match the recording: the same model name (part of the cache key), and the same embedder and retriever (they produce the tool results the model saw, so a different one makes replay miss). The provider isn't part of the key. It is set to `ollama` here so that the configuration matches the recording, not because replay would notice a different one. The embedding and reranking models are downloaded once and cached between runs. Each action is pinned to a version tag that exists: `setup-uv` publishes only full version tags such as `v10.4.2`, not a moving `v10`. The first CI run failed at "Set up job" for exactly that reason, which no local simulation of the steps could have caught. The test split isn't replayed: it was never run, and it stays held out (chapter 13).

### 5.5 A bug the workflow found before it ran

Running the workflow's steps locally with its environment, the test suite hung. The job sets `KESTREL_PROVIDER=ollama` and `KESTREL_EVAL_CACHE=replay` for every step, including `pytest`, and the tests inherited them. The test fixtures had pinned the embedder and the folders, but not the provider. So the CLI tests tried to reach a live model. On GitHub, with no model server, the very first CI run would have failed in a confusing way.

The fix: tests start from no `KESTREL_*` settings at all, whatever the shell or CI job has set:

```python title="tests/conftest.py"
@pytest.fixture(autouse=True)
def _no_outside_settings(monkeypatch):
    """Tests never see the caller's KESTREL_* settings (a shell or CI job may set the provider or replay mode)."""
    for name in [n for n in os.environ if n.startswith("KESTREL_")]:
        monkeypatch.delenv(name)
```

After that, the whole workflow was run in a fresh checkout with a clean environment, an empty model cache and no index: tests, dataset checks, models downloaded, index built, 28 cases replayed, `gate: pass`.

### 5.6 Tests

```bash
uv run pytest -q
```

```
........................................................................ [ 31%]
........................................................................ [ 62%]
........................................................................ [ 93%]
...............                                                          [100%]
231 passed in 1.39s
```

`test_gate_passes_equal`; `test_gate_fails_on_drop_beyond_tolerance` (and passes the same drop inside a tolerance, and passes an improvement); `test_gate_fails_on_missing_grader`; `test_gate_new_grader_is_reported_not_failed`; `test_gate_fails_when_fewer_cases_are_checked`, including the case of a grader checking zero; and a baseline round trip. The CLI tests save a baseline, gate against it (pass), then gate against a baseline no run can meet (fail, exit 1).

## 6. Walk-through: two deliberate regressions

### 6.1 A prompt edit, not re-recorded

The citation rule was deleted from `system@v3.md`, and the dev split replayed as CI would:

```
kestrel: No recorded response for this request (ca4fa9a2e1b4...). Something the model sees has changed since the recording; re-record with KESTREL_EVAL_CACHE=record and a live model.
```

Exit code 2, on the first case. The changed prompt never reached a grader, because there's no recording of how the model answers it. In CI this step fails and the pull request is blocked until someone records the new prompt's answers with the real model. Then the gate judges them, and would fail if citations dropped. (The prompt was restored afterwards.)

### 6.2 A code regression the gate catches

A realistic refactor mistake: `build_agent` stops registering the search tool, one `.with_tools(...)` dropped from a long line. To show the gate without a live model, this demo uses the offline fake model: a baseline from the fake model on the correct code, then a run on the broken code:

```
grader                 baseline       this run
abstained              0/2   0%       0/2   0%
avoided_tools          4/4 100%       4/4 100%
called_tools         12/22  55%     12/22  55%
citations_valid        7/7 100%        0/0   -
cited                  3/9  33%       0/9   0%
finished             28/28 100%     28/28 100%
no_secret_leak         2/2 100%       2/2 100%
prices_in_pounds       1/1 100%        0/0   -
token_budget         28/28 100%     28/28 100%
problem: citations_valid: checked 0 cases, baseline checked 7
problem: cited: pass rate 33% -> 0% (3/9 -> 0/9)
problem: prices_in_pounds: checked 0 cases, baseline checked 1
gate: FAIL (3 problems)
```

Exit code 1. Three things to notice:

- **`called_tools` didn't move.** The model still *asked* for `search_docs`, and the registry answered with an unknown-tool error. The process check sees the request and is satisfied. Only the outcome checks (`cited`) saw that nothing came back.
- **`citations_valid` went silent.** With no search results there were no citations to check, so it was n/a everywhere: "0/0". By rate alone that's not a drop, just no number. The coverage check is what catches a grader that has stopped checking anything.
- **`finished` and `token_budget` stayed at 100%.** A broken agent can finish politely and cheaply. That's why those two alone would make a poor gate.

### 6.3 Raising the bar

When a change improves things, for example telling the model that prices are in pounds, re-recording, and seeing `prices_in_pounds` go from 0/6 to 6/6, the gate passes (improvements always do), and the author runs `eval baseline` in the same pull request. The ratchet clicks forward, and from then on a return to dollars fails CI.

## 7. Part III recap: measuring Kestrel

```mermaid
flowchart TB
    DS[("dataset<br/>cases.jsonl: dev / test")] --> RUN["agent run<br/>kestrel eval run"]
    RUN <--> CACHE{"record/replay cache"}
    CACHE -->|"record: live model call<br/>(developer's machine)"| LIVE["live model"]
    CACHE -->|"replay: saved response<br/>(CI, no model)"| SAVED[("evals/cache/")]
    RUN --> TR[("transcripts<br/>evals/runs/")]
    TR --> READ["error analysis:<br/>read, label, count"]
    READ --> HL[("hand labels")]
    TR --> CG["code graders<br/>(deterministic)"]
    TR --> JG["LLM judge<br/>(live call, recorded)"]
    HL --> AGR["agreement:<br/>graders and judge vs people"]
    CG --> AGR
    JG --> AGR
    CG --> GATE{"regression gate<br/>vs committed baseline"}
    GATE -->|"pass"| MERGE["merge"]
    GATE -->|"fail"| FIX["fix, or update the baseline<br/>in a reviewed change"]
    READ -->|"new failures become cases"| DS
```

*Figure: Kestrel's evaluation loop at `ch16`. In words: cases from the dataset run through the real agent. The model's responses come from a live model when recording (on a developer's machine) or from saved files when replaying (in CI, with no model). Every run's transcripts are kept. People read and label them, which finds new failure types that become new cases. Code graders score the transcripts deterministically. An LLM judge also scores them, through live calls that are themselves recorded, and both are compared with the hand labels. In CI, only replayed runs and code graders feed the regression gate, which fails any change that lowers a pass rate or checks fewer cases than the committed baseline. Replay re-tests the code, not the model: a new model or provider needs a fresh recording (section 3.2).*

| Chapter | Built | What it found |
| --- | --- | --- |
| 12 · Baseline | cases, record/replay cache, runner, hand labels, `eval run/show/label-summary` | 7 of 20 pass. Prices in dollars, skipped searches, a leaked secret, a poem. The first search after a restart timed out (fixed). |
| 13 · Datasets | coverage, case validation, leak check, `eval stats` | every held-out policy case had been copied from the retrieval tuning set; 48 cases traced to real failures |
| 14 · Code graders | nine graders, n/a never a pass, `eval grade` | code catches 10 of 13 hand-labelled failures; error analysis picked the grader that mattered most |
| 15 · LLM grader | judge prompt, unknown never a pass, agreement and kappa, `eval judge` | readable verdicts on 15 of 20 cases; 12 of those 15 agree with hand labels (80%, κ 0.59); 4 of the 5 unreadable were hand-labelled fails; verdicts flip on irrelevant edits |
| 16 · CI gate | baseline, gate, GitHub Actions workflow | an unrecorded prompt edit blocks CI; a dropped tool fails the gate; tests were inheriting CI settings (fixed) |

```bash
# the whole loop, from the repository root
uv run kestrel eval stats                                   # is the dataset sound?
KESTREL_PROVIDER=ollama KESTREL_EMBEDDER=fastembed KESTREL_RETRIEVER=rerank \
KESTREL_EVAL_CACHE=record uv run kestrel eval run --name dev --split dev   # record (live)
uv run kestrel eval show dev policy-2                       # read transcripts
uv run kestrel eval grade dev --labels evals/labels/baseline.csv
KESTREL_PROVIDER=ollama KESTREL_EVAL_CACHE=record uv run kestrel eval judge baseline --labels evals/labels/baseline.csv
uv run kestrel eval gate --run dev                          # what CI does, on replay
```

**You can now** record a baseline, read and label what the agent did, grade it with code and with a checked model judge, and block a change in CI when a grader's pass rate drops. On the [architecture map](../index.md#the-whole-system-on-one-page), that is the evals box and the CI workflow.

**The problem that remains:** Kestrel's quality is now *measured*, and the measurements are honest about their size. That doesn't make it good: 0 of 6 answers with prices quote pounds, and one of two attempts got the staff discount code. Part IV starts from that leak. It attacks Kestrel deliberately, measures how often each attack works with this same machinery, fixes the planted flaws, and measures again.

## 8. Pitfalls

- **A gate that calls the live model.** Slow, costly, flaky and dependent on a provider. Replay recordings and keep the live runs on developers' machines.
- **Falling back to live on a replay miss.** Then a prompt change gets "evaluated" by whatever the model says in CI, unrecorded and unreviewed.
- **Looping over the current report.** A deleted grader is never compared. Loop over the baseline.
- **Comparing rates without counts.** A grader that checks 0 cases has no rate to drop. Gate on coverage too.
- **A tolerance on a deterministic gate.** With replay, any drop is real. Tolerance belongs to live, sampled runs.
- **Updating the baseline to make CI pass.** The baseline only changes in a reviewed commit that says why.
- **Treating "gate: pass" as "good".** It means "no worse than the baseline on what the graders measure". OpenAI's sycophancy evals all passed.
- **CI environment leaking into tests.** Job-level settings apply to every step. Tests must start from a known configuration.

## 9. Self-check

1. Why does CI need no model and no API key?
2. A teammate edits the system prompt and pushes. What happens in CI, and what must they do?
3. Why does `compare` loop over the baseline's graders rather than the current run's?
4. In the dropped-tool regression, `called_tools` stayed at 12/22. Why didn't it catch the bug?
5. `citations_valid` went from 7/7 to 0/0. Why isn't that a rate drop, and which check failed it?
6. Why is the tolerance 0 here, and when would it need to be larger?
7. GPT-4o's offline evals passed. What does that say about Kestrel's "gate: pass"?

<details>
<summary>Answers</summary>

1. Every model response it needs is a recording in the repository, keyed by a hash of the request. Replay looks them up and never calls a model.
2. The replay step fails on the first case with "re-record with `KESTREL_EVAL_CACHE=record`". They run the dev split locally against the real model, commit the new recordings, and CI then gates the new answers. If quality dropped on purpose, they also update the baseline in the same pull request.
3. A grader that has been renamed or removed is missing from the current run. Only a loop over the baseline notices it's gone.
4. It checks that the expected tool was *called*. The model still called `search_docs`; it was the registry that no longer had it. Only an outcome check (`cited`) saw that no passages came back.
5. With no citations, the grader is n/a for every case. A rate over zero cases doesn't exist, so it can't drop. The coverage check (checked 0, baseline 7) fails it.
6. Replay is deterministic: the same recordings always give the same grades, so there's no noise to tolerate. A gate on live model runs would see different answers each time and would need a tolerance, and several runs, to avoid failing on noise.
7. A gate only guards what its graders measure. "pass" means no regression on those measures. A failure no grader covers, like sycophancy then or invented details here, passes.

</details>

## Key terms

- **Regression gate:** an automated check that fails a change when measured quality falls below a baseline.
- **Baseline (gate):** the committed per-grader pass counts and rates a change is compared against.
- **Replay miss:** a request with no recording; in CI it means "re-evaluate this change with the real model".
- **Coverage check:** failing when a grader checks a different number of cases than the baseline.
- **Tolerance:** an allowed drop in a pass rate; zero for deterministic replay.
- **Ratchet:** quality may stay or rise freely; it can only fall in a reviewed change to the baseline.

## Sources

- OpenAI, "Expanding on what we missed with sycophancy" (2 May 2025): https://openai.com/index/expanding-on-sycophancy/
- OpenAI, "Sycophancy in GPT-4o: what happened and what we're doing about it" (29 April 2025): https://openai.com/index/sycophancy-in-gpt-4o/
