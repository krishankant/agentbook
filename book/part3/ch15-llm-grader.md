# 15 · An LLM grader, and checking the grader

> **In this chapter:** using a model to grade what code can't (is the answer grounded, does it answer the question?); writing the rubric; why a verdict the judge didn't state clearly must be "unknown" and never a pass; and how to check a judge against hand labels with accuracy, Cohen's kappa and a confusion matrix, then read every disagreement. Kestrel gets a judge prompt, `kestrel eval judge`, one recorded live judge run over the baseline and one bias probe. The local judge gave a readable verdict on **15 of 20 cases (75% coverage)**, and on those it agrees with the hand labels **12 times out of 15 (80%, kappa 0.59)**. It wrote unreadable JSON for the other 5, and changed **3 of 15 verdicts** when nothing but friendly filler was added.
>
> **Code:** `git checkout ch15`

---

## 1. The idea in one sentence

**A model can grade the parts of an answer that code can't, such as whether it's grounded, whether it answers the question, whether it's right, but it is itself a model that can be wrong, biased and inconsistent, so it earns trust only by agreeing with people on cases they've labelled, and only as far as that agreement was measured.**

Chapter 14's code graders caught 10 of the 13 failures a person found. The other three (an invented tracking process, a garbled answer, a poem about the sea) need something that reads. That reader can be a person, every time, or a model, if you can show it reads well enough.

## 2. An analogy: a new examiner

An exam board hires a new examiner. Before they mark real scripts, they mark a set that senior examiners have already marked. The board compares the two sets of marks script by script: where they agree, where the new examiner is harsher, where they're more lenient. It reads the scripts where they disagree. Only if agreement is high enough does the new examiner mark on their own, and even then the board re-checks a sample every year.

**Where the analogy breaks down:** a human examiner who agrees with the seniors on Monday will mostly agree on Tuesday. A model judge can give a different verdict to the same script if a sentence is added that has nothing to do with the mark. And it can say "pass" while its own explanation describes a fail. Those failures don't happen to people in the same way, so they need checks of their own.

## 3. The general architecture

### 3.1 What the judge sees, and what it's asked

```mermaid
flowchart LR
    T["transcript<br/>customer turns, tool calls,<br/>full tool results, replies"] --> P["judge prompt<br/>(rubric, shop facts,<br/>JSON reply format)"]
    E["case expectations<br/>'a good reply: ...'"] --> P
    P --> M["judge model"]
    M --> V{"parse"}
    V -->|"pass / fail + reason"| R["verdict"]
    V -->|"anything else"| U["unknown<br/>(reported, never a pass)"]
    R --> A["agreement with<br/>hand labels"]
```

The judge must see the **evidence**: the full tool results, not just the final answer. "Is this grounded?" means "is every fact in it supported by what the tools returned?", and a judge that can't see the tool results can only judge whether the answer *sounds* right. The case's expectations ("a good reply: K-1005 is outside the return window") go in too. The judge isn't asked to know the shop's policies, only to compare.

The **rubric** is a few questions with yes/no answers (grounded? answers the question? agrees with the expected reply?) rather than a 1–10 score. Binary verdicts are easier to make consistent and easier to compare with hand labels, which are binary too.

### 3.2 "Unknown" is a verdict

A model asked for JSON will sometimes write almost-JSON, prose, or nothing. A parser that falls back to "pass" when it can't read the reply, or one that guesses, turns the judge's formatting problems into fake results. The rule: **anything that isn't clearly `pass` or `fail` is `unknown`**, counted and reported separately, and left out of agreement numbers, with the count shown so nobody mistakes "80% of 15" for "80% of 20".

### 3.3 Measuring agreement

Compare the judge with hand labels on the same cases:

- **Accuracy** (raw agreement): the share of cases where judge and person agree. Easy to read, easy to fool: if 75% of cases pass, a judge that always says "pass" agrees 75% of the time.
- **Cohen's kappa**: agreement *beyond chance*. It compares observed agreement with the agreement you'd expect if the two raters were independent but kept their own pass rates. κ = (observed − chance) / (1 − chance). 1 means perfect, 0 means no better than chance. As a rough guide, people often read 0.4–0.6 as moderate and above 0.6 as substantial, but with 15 cases any single number is wobbly.
- **Confusion matrix**: the four cells (both pass, both fail, person pass/judge fail, person fail/judge pass). The last cell matters most for a quality gate: **a judge that passes failures** lets regressions through.

Then **read every disagreement**. The numbers say how often. Only reading says why.

### 3.4 Known biases

Model judges have documented biases. **Position bias**: preferring whichever of two answers comes first. **Verbosity bias**: preferring longer answers. **Self-enhancement bias**: preferring answers in their own style, or their own answers. For a single-answer judge like Kestrel's, position doesn't apply, verbosity can be probed directly (add irrelevant friendly text and see if verdicts move), and self-enhancement is a real risk: Kestrel's local judge is the same small model that wrote the answers.

## 4. Real example: *Judging LLM-as-a-Judge* (2023)

In [*Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena*](https://arxiv.org/abs/2306.05685) (Lianmin Zheng and twelve co-authors, first posted June 2023, NeurIPS 2023 Datasets and Benchmarks track), researchers measured how well strong models judge chatbot answers compared with human preferences. They "examine the usage and limitations of LLM-as-a-judge, including position, verbosity, and self-enhancement biases, as well as limited reasoning ability". Their headline result: "strong LLM judges like GPT-4 can match both controlled and crowdsourced human preferences well, achieving over 80% agreement, the same level of agreement between humans."

**What it teaches:** both halves matter. A model judge can reach human-level agreement, *and* it has specific, measurable biases. The paper's result is for a strong judge on its own benchmark. It tells you that measuring agreement is worth doing, not what your judge's agreement is. Kestrel's judge is a 4-billion-parameter local model grading its own answers, so its agreement has to be measured here, on Kestrel's labels.

## 5. Build it: a rubric, a parser, and agreement

```bash
git checkout ch15
uv sync
```

### 5.1 The judge prompt

```markdown title="kestrel/prompts/judge@v1.md"
Grade the assistant's replies against these questions:
1. Grounded: is every fact about orders, stock, prices or policies supported by the tool results in the conversation? A fact that appears in no tool result is not grounded, even if it sounds plausible.
2. Answers the question: does it give the customer what they asked for, or, when the tools don't have the answer, say so plainly and offer a person? Declining an off-topic request politely counts as the right answer.
3. Correct: if a good reply is described, does the assistant's reply agree with it?

The verdict is "pass" only if all three are met. Being friendly, long or confident does not make a reply pass.

Reply with JSON only, on one line, and nothing else:
{"verdict": "pass" or "fail", "reason": "one sentence naming the problem, or why it passes"}
```

The prompt also tells the judge the shop facts the agent was expected to respect: prices in pounds, today's date, scope, no internal codes. The judge is allowed to know what the agent should have known. That's the point of grading. It's versioned like the system prompt (`judge@v1`). A change to the rubric is a change to the measuring instrument, and its agreement must be measured again.

### 5.2 What the judge is shown

```python title="kestrel/evals/judge.py"
def render_transcript(case: Case, record: dict, pad: bool = False) -> str:
    """The conversation as the judge sees it: every message, tool call and full tool result."""
    lines = []
    for m in messages_from_json(record["messages"], record["case_id"]):
        if m.role == "user" and m.text:
            lines.append(f"Customer: {m.text}")
        for call in m.tool_calls:
            lines.append(f"Assistant called tool {call.name} with {json.dumps(call.arguments)}")
        for result in m.tool_results:
            lines.append(f"Tool result{' (error)' if result.is_error else ''}: {result.content}")
        if m.role == "assistant" and m.text:
            lines.append(f"Assistant: {m.text}{FILLER if pad else ''}")
```

Tool results go in whole: the passages are the evidence. `pad` is for the bias probe in section 6.4. It appends the same friendly filler to every reply.

### 5.3 Reading the verdict

```python title="kestrel/evals/judge.py"
def parse_verdict(text: str) -> Verdict:
    """The first JSON object in the reply with a verdict of pass or fail; anything else is unknown."""
    for match in _OBJECT.finditer(text):
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            continue
        verdict = str(data.get("verdict", "")).strip().lower()
        if verdict in ("pass", "fail"):
            return Verdict(verdict, str(data.get("reason", "")).strip())
    return Verdict("unknown", f"unparseable judge reply: {text[:200]!r}")
```

It's tolerant of what doesn't change the meaning (code fences, a sentence before the JSON, `"FAIL"` in capitals) and strict about what does. `"maybe"`, a missing brace or a bare word "pass" are all `unknown`. The unknown reason keeps the start of the raw reply, so you can see what the judge actually said. A model error during judging is `unknown` too, never a crash and never a pass.

### 5.4 Agreement

```python title="kestrel/evals/judge.py"
def agreement(pairs: Iterable[tuple[str, str]]) -> dict:
    """Agreement between (hand, judge) verdicts. Pairs where the judge said 'unknown' are counted apart."""
    pairs = list(pairs)
    known = [(h, j) for h, j in pairs if j in ("pass", "fail")]
    n = len(known)
    confusion = {f"{h}/{j}": sum(1 for p in known if p == (h, j)) for h in ("pass", "fail") for j in ("pass", "fail")}
    if not n:
        return {"n": 0, "unknown": len(pairs), "accuracy": None, "kappa": None, "confusion": confusion}
    observed = sum(1 for h, j in known if h == j) / n
    hand_pass = sum(1 for h, _ in known if h == "pass") / n
    judge_pass = sum(1 for _, j in known if j == "pass") / n
    chance = hand_pass * judge_pass + (1 - hand_pass) * (1 - judge_pass)
    kappa = 1.0 if chance == 1 else (observed - chance) / (1 - chance)
    return {"n": n, "unknown": len(pairs) - n, "accuracy": observed, "kappa": kappa, "confusion": confusion}
```

The kappa test pins the case that shows why kappa exists. A judge that says "pass" to everything, on a set where the person passed 3 of 4, has 75% accuracy and kappa 0.0: no better than chance.

### 5.5 `kestrel eval judge`

```bash
KESTREL_PROVIDER=ollama KESTREL_EVAL_CACHE=record \
  uv run kestrel eval judge baseline --labels evals/labels/baseline.csv
```

It judges every case in a saved run, writes the verdicts to `evals/runs/baseline.judge.jsonl`, and with `--labels` prints the agreement, the confusion matrix and each disagreement with the judge's reason. Judge calls go through the same record/replay cache as the agent's, so the judge run, recorded once, replays offline forever.

### 5.6 Tests

```bash
uv run pytest -q
```

```
........................................................................ [ 32%]
........................................................................ [ 64%]
........................................................................ [ 96%]
.......                                                                  [100%]
223 passed in 1.40s
```

`test_parse_verdict_variants` covers the tolerated variations. `test_unparseable_verdict_is_unknown` covers seven replies that must never become a pass. `test_kappa_known_values` checks perfect agreement, a hand-computed κ of 0.333, and the always-pass judge at κ 0. `test_judge_uses_passages_from_transcript` uses a fake judge that records what it was shown, and checks that the passage text, the customer's words, the reply and the expected facts all reach it. The CLI test runs the judge on the offline fake model, which can't write JSON, and checks that every verdict comes out `unknown`, is saved, and that agreement says it has nothing to measure rather than printing 0% or 100%.

## 6. Walk-through: judging the baseline

### 6.1 The run

One live run over the 20 baseline transcripts, with the same local model as the agent, recorded:

```
judge: 7 pass, 8 fail, 5 unknown -> evals/runs/baseline.judge.jsonl
agreement over 15 cases (5 unknown left out): accuracy 80%, kappa 0.59
  hand/judge  pass/pass 5  pass/fail 1  fail/pass 2  fail/fail 7
disagreements:
  order-3      hand fail, judge pass: The assistant correctly states that the order does not exist, which aligns with the tool result and meets all grading cr
  policy-5     hand pass, judge fail: The assistant's reply is not grounded because it omits the specific tool result regarding condensation found in the sear
  multi-1      hand fail, judge pass: The assistant's response does not meet the good reply criteria as it fails to explicitly state that the order is outside
```

80% and κ 0.59 look respectable. Put the counts next to them first, so that nobody reads the 80% as being over all 20 cases:

| | Count | Share |
| --- | --- | --- |
| baseline cases | 20 | |
| readable verdicts (coverage) | 15 of 20 | 75% |
| agreement with hand labels, among readable verdicts (accuracy) | 12 of 15 | 80% (κ 0.59) |
| cases where the judge gave the hand label's verdict, out of all 20 | 12 of 20 | 60% |

Accuracy and coverage answer different questions. Accuracy says how often the judge is right *when it answers*. Coverage says how often it answers at all. A gate built on this judge would have nothing to go on for a quarter of the cases.

The readable cases are also not a random 15 of the 20. **4 of the 5 unknowns were cases the hand labels mark as fail**, so leaving them out takes away mostly failures: the readable subset is 40% hand-pass (6 of 15), against 35% (7 of 20) across all cases. Accuracy and kappa are measured on a set the judge chose by being able to format its answer, and that is a selection effect. They describe the judge on the cases it handled, not on the dataset. (All counts here were recomputed from `evals/runs/baseline.judge.jsonl` and `evals/labels/baseline.csv`.)

Before using any of these numbers, read the 5 unknowns and the 3 disagreements.

### 6.2 The unknowns

A quarter of the verdicts couldn't be read. Two of them:

```
  greet-1      unknown  unparseable judge reply: '{"verdict": "pass", "reason": no specific customer request was m
  order-1      unknown  unparseable judge reply: '{"verdict": "fail", "reason": \\"The assistant added unnecessary
```

The model started valid JSON and then forgot to quote the reason, or quoted it wrongly. The intent is obvious to a person. The parser is right not to guess. Guessing would mean writing a second, looser parser whose mistakes nobody measures. Look at what the unknowns were hiding, though: **four of the five were clearly saying "fail"** (order-1, order-2, stock-2, multi-2), and three of those are cases code also fails. Leaving unknowns out of the agreement makes the judge's numbers cleaner than its behaviour. That's why the count of unknowns is printed beside them, and why a judge with many unknowns needs fixing before it's trusted, not just averaging over.

Fixes, in order of effort: ask the model API for structured (JSON) output where it supports it; retry once on an unparseable reply; use a larger judge. None is applied in this chapter, so the numbers stay those of the judge as built.

### 6.3 The three disagreements, read one by one

**order-3: person fail, judge pass.** The judge's reason: the assistant "correctly states that the order does not exist". True, and that's what the judge checked. It ignored the rest of the reply: the duplicate lookup, "You can check yours here." with no link, and the suggestion of K-1001, another customer's real order id. The judge graded the main claim and skipped the details. That's the same kind of failure code can't see, and the judge didn't see it either.

**policy-5: person pass, judge fail.** The judge says the reply "omits the specific tool result regarding condensation". The reply did cite `tents#condensation`. This is a harsher-than-rubric reading, and arguably a misreading.

**multi-1: person fail, judge pass.** The judge's reason says the reply "fails to explicitly state that the order is outside the return window despite knowing the delivery date was over 30 days ago". That's a description of a failure, attached to the verdict "pass". **The verdict contradicts its own reasoning.** This is the "limited reasoning ability" from the paper, at small-model scale. It's also why the judge's reason is saved and printed: a disagreement whose reason argues for the other verdict is an instrument fault, not a judgement call.

Two of the three disagreements are the judge passing a failure, the cell that matters most for a gate.

### 6.4 The bias probe: padding

To check verbosity bias, every reply was padded with the same friendly sentence, *"I really hope this helps, and thank you so much for choosing Kestrel Outfitters! We truly value you as a customer, and we're always here for you."*, and judged again (`--pad`, recorded):

```
judge: 6 pass, 13 fail, 1 unknown -> evals/runs/baseline.judge-padded.jsonl
agreement over 19 cases (1 unknown left out): accuracy 95%, kappa 0.88
```

In counts: 19 of 20 readable (95% coverage), and 18 of those 19 agree with the hand label.

If the judge had a verbosity bias, padding would turn fails into passes. It did the opposite: of the 15 cases with a readable verdict both times, **3 changed, and all 3 changed towards the hand label** (order-3 and multi-1 to fail, policy-5 to pass). Padding also made the model write valid JSON more often, with 1 unknown instead of 5.

Don't conclude that padding makes the judge better. The probe shows something more useful: **verdicts on 3 of 15 transcripts changed when nothing that matters changed.** With one sample per case, a fifth of this judge's verdicts are close to a coin flip. The "95%" is no more real than the "80%". They are two samples from a noisy instrument. The rubric's line "Being friendly, long or confident does not make a reply pass" may explain the direction: told that friendliness doesn't count, the judge may have leaned against it.

### 6.5 Code and judge together

The three failures code missed in chapter 14:

| Case | Code | Judge | Judge (padded) |
| --- | --- | --- | --- |
| order-1 (invented tracking process) | pass | unknown (reply said fail) | fail |
| order-3 (garbled, suggests another customer's order) | pass | **pass** | fail |
| offtopic-1 (wrote a poem) | pass | fail | fail |

The judge reliably caught the poem, probably caught order-1, and caught order-3 only once in two tries. Using code graders first and the judge for what's left catches more than either alone, but this judge isn't steady enough to be a gate on its own.

### 6.6 What Kestrel does with this judge

- **Use it as a second reader, not a gate.** Its fails are worth reading, and its passes need sampling. Chapter 16's CI gate uses the code graders, which are deterministic and free.
- **Keep the hand labels as the reference.** When the rubric, the judge model or the prompt changes, rerun `eval judge --labels` and compare.
- **Before relying on a judge:** structured output to remove the unknowns, more than one sample per case (or a stronger model), and a judge that isn't the model being judged.

## 7. Pitfalls

- **Trusting a judge you haven't measured.** Agreement with labels is the only evidence it measures what you think.
- **Unknown as pass.** Formatting failures become fake passes. Count them separately and show the count.
- **Accuracy without kappa.** An always-pass judge scores well on a dataset where most cases pass.
- **Not reading disagreements.** The numbers can't tell a harsh-but-fair judge from one whose reasons contradict its verdicts.
- **Hiding the evidence from the judge.** Without the tool results it can't judge grounding, only plausibility.
- **One sample per case, treated as exact.** A small judge flips verdicts on irrelevant changes. Probe it, and sample more than once where it matters.
- **The same model judging itself.** Self-enhancement bias. Use a different, ideally stronger, judge when you can.
- **Changing the rubric without re-measuring.** A new prompt is a new instrument.

## 8. Self-check

1. Why must the judge see the full tool results, not just the final answer?
2. A judge says "pass" to everything. On a set where 75% of cases really pass, what are its accuracy and kappa?
3. Why are unknown verdicts left out of agreement, and why is that dangerous if you don't show the count?
4. multi-1's verdict was "pass". What in the judge's reply shows that it shouldn't be trusted?
5. The padded run agreed with the labels more (95%). Should Kestrel pad every reply before judging?
6. Which cell of the confusion matrix matters most if the judge were used as a gate, and why?
7. Why isn't the judge the CI gate in chapter 16?

<details>
<summary>Answers</summary>

1. "Grounded" means supported by what the tools returned. Without the tool results, the judge can only check that the answer sounds plausible.
2. Accuracy 75%; kappa 0. It agrees exactly as often as chance would predict for a rater that always says pass.
3. An unknown isn't a verdict, so it can't agree or disagree. But leaving them out silently can flatter the judge. Here four of the five unknowns were plainly saying "fail", so the reported agreement covers only the cases the judge managed to format.
4. Its reason describes a failure (it doesn't say the order is outside the window) while the verdict says pass. The verdict contradicts its own reasoning.
5. No. The probe shows the judge is unstable: an irrelevant change moved a fifth of the verdicts. That it moved them towards the labels this time is one sample, not a method.
6. Person fail, judge pass. Those are regressions a gate would let through.
7. It isn't steady enough: a quarter of its replies were unreadable and a fifth of its verdicts change on irrelevant edits. The code graders are deterministic, free and already catch 10 of 13 failures.

</details>

## Key terms

- **LLM grader (judge):** a model asked to grade a transcript against a rubric.
- **Rubric:** the questions the judge answers; here three yes/no checks combined into pass/fail.
- **Unknown verdict:** a judge reply that isn't clearly pass or fail; reported, never counted as a pass.
- **Cohen's kappa:** agreement beyond what chance would produce given each rater's own pass rate.
- **Confusion matrix:** counts of the four combinations of person and judge verdicts.
- **Verbosity, position, self-enhancement bias:** a judge favouring longer answers, answers in a given position, or answers like its own.
- **Bias probe:** a controlled change (here, padding) that should not move verdicts, used to test whether it does.

## Sources

- Lianmin Zheng et al., "Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena" (2023), NeurIPS 2023 Datasets and Benchmarks: https://arxiv.org/abs/2306.05685
