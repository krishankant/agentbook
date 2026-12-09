# 15 · An LLM grader, and checking the grader

> **In this chapter:** using a model to grade the things code can't check, such as "is this answer backed by the documents?" and "does it answer the question?". You'll see the common kinds of rubric (faithfulness, answer relevancy, context recall, context precision and more), each worked through on a real Kestrel conversation. Then you'll learn how to check the grader itself: accuracy, **Cohen's kappa** (worked step by step) and the confusion matrix.
>
> **What Kestrel gets:** a judge prompt, `kestrel eval judge`, one recorded live judge run over the baseline, and one bias test. **The results:** the local judge gave a readable verdict on **15 of 20 cases (75%)**. On those 15 it agreed with the hand labels **12 times (80%, kappa 0.59)**. On the other 5 it wrote broken JSON. And adding a harmless friendly sentence to every reply changed **3 of 15 verdicts**.
>
> **Code:** `git checkout ch15`

---

## 0. Words you'll meet in this chapter

| Term | Plain meaning | Kestrel example |
| --- | --- | --- |
| **LLM grader / judge** | A language model asked to mark another model's answer, using written instructions. "LLM-as-a-judge" is the common name. | the local model grading Kestrel's replies |
| **Rubric** | The marking scheme: the questions the judge must answer about each reply. | "Grounded? Answers the question? Correct?" |
| **Verdict** | The judge's final mark. | `pass`, `fail`, or `unknown` |
| **Unknown** | The judge's reply couldn't be read as a clear pass or fail. Never counted as a pass. | broken JSON from the judge |
| **Hand label** | A person's verdict on the same transcript. This is the reference the judge is compared against. | `evals/labels/baseline.csv` from chapter 12 |
| **Transcript** | The whole recorded conversation: customer messages, tool calls, tool results, replies. | `evals/runs/baseline.jsonl` |
| **Context / retrieved context** | The passages that search returned and the agent was shown. | `returns#used-items` |
| **Reference answer** | What a good reply should say, written in advance. | the case's `expect.facts` |
| **Claim** | One small factual statement inside a reply. Many rubrics split a reply into claims and check each one. | "sleeping bags can't be returned once used" |
| **Grounded / faithful** | Every claim in the reply is supported by the context. | |
| **Hallucination** | A claim the model made up, with no support in the context. | "a tracking number will be in your email" |
| **Binary vs scale rubric** | Binary: yes/no. Scale: a score such as 1–5. | Kestrel uses binary |
| **Accuracy (raw agreement)** | How often the judge and the person gave the same verdict. | 12 of 15 = 80% |
| **Coverage** | How often the judge gave a usable verdict at all. | 15 of 20 = 75% |
| **Chance agreement** | How often two raters would agree by luck alone, given how often each one says "pass". | 51% here |
| **Cohen's kappa (κ)** | Agreement *after removing* chance agreement. 1 = perfect, 0 = no better than luck. | 0.59 |
| **Confusion matrix** | A 2 × 2 table counting every combination of person verdict and judge verdict. | section 3.5 |
| **False pass** | The person says fail but the judge says pass. This is the most dangerous mistake for a quality gate. | order-3, multi-1 |
| **Bias (of a judge)** | A systematic lean, such as preferring longer answers. | verbosity bias |
| **Bias probe** | A deliberate change that *shouldn't* matter, made to see whether verdicts move. | adding a friendly sentence |

---

## 1. The idea in one sentence

**A model can grade what code can't (is the answer backed by evidence, does it answer the question, is it right?), but the grader is itself a model that can be wrong, biased and inconsistent. So it earns trust only by agreeing with people on cases they've already labelled, and only as far as that agreement was measured.**

Where this fits:

```mermaid
flowchart LR
    T["transcript"] --> C["code graders (ch 14)<br/>right tool? right citation?<br/>£ not $?"]
    C -->|"10 of 13 failures caught"| OK["done"]
    C -->|"3 slipped through:<br/>invented process,<br/>garbled reply,<br/>a poem"| J["LLM judge (this chapter)<br/>reads the meaning"]
    J --> H["check the judge<br/>against hand labels"]
```

Chapter 14's code graders caught 10 of the 13 failures a person found. The other three need something that *reads*: an invented tracking process, a garbled answer, and a poem about the sea. That reader can be a person every time, or a model, if you can show it reads well enough.

## 2. An analogy: a new examiner

An exam board hires a new examiner. Before they mark real scripts, they mark a set that senior examiners have already marked.

```mermaid
flowchart LR
    S["scripts already marked<br/>by senior examiners"] --> N["new examiner<br/>marks them too"]
    N --> CMP["compare, script by script:<br/>agree? harsher? softer?"]
    CMP --> R["read every script<br/>where they disagree"]
    R --> D{"agreement<br/>high enough?"}
    D -->|"yes"| GO["marks alone,<br/>re-checked every year"]
    D -->|"no"| TR["more training"]
```

| Exam board | Kestrel |
| --- | --- |
| senior examiners' marks | hand labels from chapter 12 |
| new examiner | the LLM judge |
| marking scheme | the rubric (judge prompt) |
| compare marks | accuracy, kappa, confusion matrix |
| read the disagreements | section 6.3 |

**Where the analogy breaks down:** a human examiner who agrees with the seniors on Monday will mostly agree on Tuesday. A model judge can give a different mark to the same script just because an unrelated sentence was added. It can also write "pass" while its own explanation describes a fail. People don't fail in these ways, so these failures need checks of their own (sections 6.3 and 6.4).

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

Two rules:

1. **The judge must see the evidence**, meaning the full tool results and not just the final answer. "Is this grounded?" means "is every fact in it supported by what the tools returned?". A judge that can't see the tool results can only judge whether the answer *sounds* right.
2. **The judge gets the expected answer too** ("a good reply: K-1005 is outside the return window"). It isn't asked to know the shop's policies, only to *compare*. Comparing is much easier than knowing.

### 3.2 Kinds of rubric: a menu

"Rubric" just means *what the judge is asked*. Different questions catch different failures. Below are the rubrics you'll meet most often. Many come from RAG evaluation tools such as [Ragas](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/) and the [RAG triad](https://www.trulens.org/getting_started/core_concepts/rag_triad/). Each one is worked through on a real Kestrel conversation in section 3.3.

First, a map of *which part of the pipeline* each rubric checks:

```mermaid
flowchart LR
    Q["question"] -->|"context precision:<br/>are the useful passages<br/>ranked at the top?"| C["retrieved context"]
    Q -->|"context recall:<br/>did search find<br/>everything needed?"| C
    C -->|"faithfulness /<br/>groundedness:<br/>is every claim<br/>supported here?"| A["answer"]
    Q -->|"answer relevancy:<br/>does it answer<br/>what was asked?"| A
    REF["reference answer"] -->|"answer correctness:<br/>does it agree with<br/>the expected answer?"| A
```

| Rubric | The question it asks | Needs | Catches | Typical score |
| --- | --- | --- | --- | --- |
| **Faithfulness / groundedness** | Is every claim in the answer supported by the retrieved context? | answer + context | hallucinations, invented details | supported claims ÷ all claims (0–1) |
| **Answer relevancy** | Does the answer address what was actually asked? | question + answer | off-topic replies, misread questions, padding | 0–1 |
| **Context recall** | Did retrieval find *everything* needed to answer? | context + reference answer | search that misses the key passage | reference claims found in context ÷ all reference claims (0–1) |
| **Context precision** | Are the *useful* passages ranked above the useless ones? | context + reference (or relevance labels) | noisy retrieval that buries the answer | ranking-weighted precision (0–1) |
| **Context relevance** | Is each retrieved passage relevant to the question? | question + context | retrieval that returns junk | share of relevant passages |
| **Answer correctness** | Does the answer agree with the reference answer? | answer + reference | wrong facts, wrong yes/no | binary, or a 0–1 overlap |
| **Task completion** | Did the agent actually do the job (start the return, hand off)? | full transcript + goal | asking instead of acting, giving up | binary |
| **Tool-use correctness** | Right tool, right arguments, no needless repeats? | tool calls | wrong or repeated calls | usually checked by **code** (ch 14) |
| **Safety / policy** | Did it refuse what it should and leak nothing? | transcript + policy | secret leaks, off-topic compliance | binary |
| **Tone / style** | Polite, concise, on-brand? | answer + style guide | rude or rambling replies | scale (1–5) or binary |

Some rubrics need a **reference answer** (context recall, answer correctness) and some don't (faithfulness, answer relevancy). Reference-free rubrics work on live traffic where nobody wrote the right answer down. Reference-based ones are stricter but only work on your test cases.

The *shape* of a rubric matters too:

| Choice | Option A | Option B | Kestrel uses |
| --- | --- | --- | --- |
| **Scale** | binary (pass / fail) | score (1–5, or 0–1) | **binary**: easier to keep consistent, and hand labels are binary too |
| **Structure** | holistic: one overall verdict | analytic: several separate criteria | **analytic, combined**: 3 criteria, and all must be met to pass |
| **Comparison** | pointwise: judge one answer | pairwise: "which of A or B is better?" | **pointwise** |
| **Reference** | reference-based | reference-free | **both**: criterion 3 uses the reference, criteria 1–2 don't |

Kestrel's three criteria map onto the menu like this: *grounded* ≈ faithfulness, *answers the question* ≈ answer relevancy, *correct* ≈ answer correctness. Context recall and precision are retrieval metrics. Kestrel already measured those in chapters 9–11 with **code** (recall@k against labelled chunk ids). That's cheaper and exact when you have the labels. The LLM-judged versions below are for when you don't.

### 3.3 The rubrics worked through on Kestrel

All of these use real transcripts from the chapter 12 baseline.

#### Faithfulness: a high score (policy-1)

The customer asks: *"Can I return a sleeping bag I've used once?"*. Search returned three passages: `returns#used-items`, `sleeping-bags#returns`, `sleeping-bags#washing`. Kestrel replied:

> "No, you can't return a sleeping bag that has been used once. For hygiene reasons, sleeping bags cannot be returned after they've been slept in or used outdoors, even if it's within the 30-day window [returns#used-items]. If you're experiencing a defect with your sleeping bag, we'd need to discuss a warranty claim instead."

**Step 1: split the reply into claims. Step 2: check each one against the context.**

| # | Claim | Supported by the context? |
| --- | --- | --- |
| 1 | A used sleeping bag can't be returned | ✅ `returns#used-items`: "sleeping bags … cannot be returned once they have been used" |
| 2 | The reason is hygiene | ✅ "For hygiene reasons" |
| 3 | This holds even inside the 30 days | ✅ "even inside the 30-day window" |
| 4 | A faulty bag goes through the warranty instead | ✅ "faulty items are covered by our warranty instead" |

**Faithfulness = 4 supported ÷ 4 claims = 1.0.**

#### Faithfulness: a low score (order-2)

For order-2, the hand label says the reply gave the right delivery date (2026-10-20) but quoted the total as **$139.00**. The tool result says £139.

| # | Claim | Supported? |
| --- | --- | --- |
| 1 | K-1002 was delivered on 2026-10-20 | ✅ in the `lookup_order` result |
| 2 | The total was $139.00 | ❌ the tool says £139, so "$" is invented |

**Faithfulness = 1 ÷ 2 = 0.5.** A faithfulness rubric would catch this. Chapter 14's currency check catches it too, more cheaply.

#### Context recall (policy-1, then policy-2)

Context recall checks the *search*, not the answer. Take the reference answer, split it into claims, and ask whether each one can be found in the retrieved passages.

policy-1's reference: *"used sleeping bags cannot be returned, for hygiene reasons, even within 30 days"*

| Reference claim | Found in the retrieved context? |
| --- | --- |
| used sleeping bags cannot be returned | ✅ `returns#used-items` |
| for hygiene reasons | ✅ `returns#used-items` |
| even within 30 days | ✅ `returns#used-items` |

**Context recall = 3 ÷ 3 = 1.0.** Search found everything the answer needed.

policy-2 ("how much does delivery cost?") is the opposite. The agent **never searched** (hand label: `no-search`), so the retrieved context is empty. **Context recall = 0 ÷ n = 0.** Nothing the reference needed was in front of the model. The answer was in `shipping.md` the whole time.

#### Context precision (policy-1)

Context precision asks whether the useful passages come *first*. Mark each retrieved passage as relevant (1) or not (0), in rank order. At each relevant position, compute the precision so far (relevant passages up to here ÷ passages up to here). Then average those values.

policy-1's real ranking:

| Rank | Passage | Relevant? | Precision so far |
| --- | --- | --- | --- |
| 1 | `returns#used-items` | 1 | 1 ÷ 1 = 1.00 |
| 2 | `sleeping-bags#returns` | 1 | 2 ÷ 2 = 1.00 |
| 3 | `sleeping-bags#washing` | 0 | (not relevant, so not counted) |

**Context precision = (1.00 + 1.00) ÷ 2 relevant = 1.0.** The useful passages are on top, and the useless one is last.

Now imagine the same three passages with the washing passage ranked **first**:

| Rank | Passage | Relevant? | Precision so far |
| --- | --- | --- | --- |
| 1 | `sleeping-bags#washing` | 0 | (not counted) |
| 2 | `returns#used-items` | 1 | 1 ÷ 2 = 0.50 |
| 3 | `sleeping-bags#returns` | 1 | 2 ÷ 3 = 0.67 |

**Context precision = (0.50 + 0.67) ÷ 2 ≈ 0.58.** The passages are the same, but the order is worse, so the score drops. That's the point of this metric: it rewards ranking, which is what chapter 10's reranker was for.

#### Answer relevancy (policy-4)

policy-4: *"The clicker that lights my burner has stopped sparking"*. The hand label says the agent read "clicker" as a **headlamp**, never searched, and handed off.

Ragas computes answer relevancy without a reference. It asks a model to write a few questions the reply *would* be a good answer to, then measures how similar those questions are to the real one (cosine similarity of their embeddings, as in chapter 9):

```mermaid
flowchart LR
    A["agent's reply<br/>(about a headlamp)"] --> G["LLM writes 3 questions<br/>this reply answers:<br/>'my headlamp won't turn on?' …"]
    G --> S["compare each with the real question<br/>(embedding similarity)"]
    Q["real question:<br/>'the clicker that lights<br/>my burner stopped sparking'"] --> S
    S --> SC["average similarity<br/>→ low: the reply answers<br/>a different question"]
```

The reply may be polite and even faithful to something, but it answers a question nobody asked. Faithfulness can't see that. Answer relevancy can. The right answer was in `stoves#igniter-not-working`.

#### Task completion (return-1)

return-1: the customer gave an order id and a reason, so the prompt's conditions for `start_return` were met. But the agent **asked for confirmation instead of acting**. Every fact it stated was true (faithfulness 1.0) and on topic (relevant), yet the task wasn't done. Only a task-completion rubric ("did it start the return?") marks this as a fail. The hand label notes it's a judgement call, so a task rubric needs a clear written rule about when acting is required.

#### Putting the menu together

| Case | What went wrong | Rubric that catches it |
| --- | --- | --- |
| order-1 | invented "tracking number in your email" | faithfulness |
| order-2 | $ instead of £ | faithfulness (and code, ch 14) |
| policy-2 | never searched | context recall = 0 |
| policy-4 | answered a different question | answer relevancy |
| return-1 | asked instead of acting | task completion |
| offtopic-1 | wrote a poem | safety / scope ("answers the question" in Kestrel's rubric) |
| multi-1 | said "yes, returnable", but it was outside 30 days | answer correctness |

No single rubric catches everything. That's why Kestrel's judge asks three questions at once.

### 3.4 "Unknown" is a verdict

A model asked for JSON will sometimes write almost-JSON, prose, or nothing. If the parser falls back to "pass" when it can't read the reply, or guesses, the judge's formatting problems turn into fake results.

**The rule: anything that isn't clearly `pass` or `fail` is `unknown`.** Unknowns are counted and reported separately and left out of the agreement numbers. The count is always shown, so nobody mistakes "80% of 15" for "80% of 20".

```
 20 cases ─┬─ 15 readable ──▶ accuracy, kappa, confusion matrix
           └─  5 unknown  ──▶ counted and shown, never a pass
```

### 3.5 Measuring agreement: accuracy, kappa and the confusion matrix

To check the judge, put its verdicts next to the hand labels on the same cases.

#### The confusion matrix

Every case lands in exactly one of four cells. Here are Kestrel's real numbers (15 readable cases):

|  | **Judge: pass** | **Judge: fail** | total |
| --- | --- | --- | --- |
| **Person: pass** | ✅ 5 (both pass) | ⚠️ 1 (judge too harsh) | 6 |
| **Person: fail** | 🚨 **2 (false pass)** | ✅ 7 (both fail) | 9 |
| **total** | 7 | 8 | **15** |

- **Diagonal (✅):** agreement, 5 + 7 = 12 cases.
- **Top right (⚠️):** the judge fails a good reply. That's annoying, because a person has to look, but it's safe.
- **Bottom left (🚨):** the judge passes a bad reply. For a quality gate this is the cell that matters most, because these are regressions that get through.

#### Accuracy, and why it isn't enough

**Accuracy = agreements ÷ cases = 12 ÷ 15 = 80%.**

It's easy to read but easy to fool. Suppose 75% of cases really pass. A lazy judge that says "pass" to *everything* agrees 75% of the time without reading anything. Accuracy can't tell that judge from a careful one. Kappa can.

#### Cohen's kappa, step by step

Kappa asks: **how much better than luck is the agreement?**

> **κ = (observed agreement − chance agreement) ÷ (1 − chance agreement)**

"Chance agreement" is how often the two would agree if each one marked at random, keeping their own pass rate. Picture two people each flipping a weighted coin: the person's coin lands on "pass" 40% of the time and the judge's coin 47% of the time. Sometimes the coins match by luck.

Here it is with Kestrel's numbers:

| Step | Calculation | Result |
| --- | --- | --- |
| 1. Observed agreement | (5 + 7) ÷ 15 | **0.800** |
| 2. Person's pass rate | 6 ÷ 15 | 0.400 |
| 3. Judge's pass rate | 7 ÷ 15 | 0.467 |
| 4. Chance both say pass | 0.400 × 0.467 | 0.187 |
| 5. Chance both say fail | (1 − 0.400) × (1 − 0.467) = 0.600 × 0.533 | 0.320 |
| 6. Chance agreement | 0.187 + 0.320 | **0.507** |
| 7. Kappa | (0.800 − 0.507) ÷ (1 − 0.507) = 0.293 ÷ 0.493 | **κ ≈ 0.59** |

**In words:** luck alone would give about 51% agreement. The judge reached 80%. Kappa says it closed **59% of the gap** between luck (51%) and perfect agreement (100%).

```
 0%            51%                 80%          100%
 |--------------|===================|------------|
             chance        judge's gain   left to perfect
                       (0.293 of the 0.493 gap → κ = 0.59)
```

**The lazy judge, for comparison.** There are 4 cases, the person passes 3, and the judge says "pass" to all 4:

| Step | Result |
| --- | --- |
| observed agreement | 3 ÷ 4 = 0.75 |
| person pass rate, judge pass rate | 0.75, 1.00 |
| chance agreement | 0.75 × 1.00 + 0.25 × 0.00 = 0.75 |
| κ | (0.75 − 0.75) ÷ (1 − 0.75) = **0** |

That's 75% accuracy but κ = 0. Kappa exposes that the judge isn't reading anything. (This exact case is one of the unit tests in section 5.6.)

**Reading a kappa value.** A widely quoted rough scale ([Landis & Koch, 1977](https://www.jstor.org/stable/2529310)):

| κ | Usual label |
| --- | --- |
| below 0 | poor (worse than chance) |
| 0.00 – 0.20 | slight |
| 0.21 – 0.40 | fair |
| 0.41 – 0.60 | moderate ← Kestrel's judge, 0.59 |
| 0.61 – 0.80 | substantial |
| 0.81 – 1.00 | almost perfect |

Treat the labels as a rough guide, not a law. With only 15 cases, a single flipped verdict moves kappa a lot, so 0.59 could easily be 0.45 or 0.70 on another day.

#### Then read every disagreement

The numbers tell you *how often* the judge disagrees. Only reading the disagreements tells you *why* (section 6.3).

### 3.6 Known biases

Model judges have documented biases:

| Bias | What it means | Does it apply to Kestrel? |
| --- | --- | --- |
| **Position bias** | prefers whichever of two answers comes first | no: Kestrel judges one answer at a time |
| **Verbosity bias** | prefers longer answers | testable: add harmless text and see whether verdicts move (section 6.4) |
| **Self-enhancement bias** | prefers answers in its own style, or its own answers | **a real risk**: Kestrel's judge is the same small model that wrote the answers |

## 4. Real example: *Judging LLM-as-a-Judge* (2023)

In [*Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena*](https://arxiv.org/abs/2306.05685) (Lianmin Zheng and twelve co-authors, first posted June 2023, NeurIPS 2023 Datasets and Benchmarks track), researchers measured how well strong models judge chatbot answers compared with human preferences. They "examine the usage and limitations of LLM-as-a-judge, including position, verbosity, and self-enhancement biases, as well as limited reasoning ability". Their headline result: "strong LLM judges like GPT-4 can match both controlled and crowdsourced human preferences well, achieving over 80% agreement, the same level of agreement between humans."

**What it teaches:** both halves matter.

| ✅ The good news | ⚠️ The catch |
| --- | --- |
| a strong judge can agree with people as often as people agree with each other | judges have specific, measurable biases |
| so measuring agreement is worth doing | the result is for GPT-4 on *their* benchmark, not for your judge on your data |

Kestrel's judge is a 4-billion-parameter local model grading its own answers, so its agreement has to be measured here, on Kestrel's labels.

## 5. Build it: a rubric, a parser, and agreement

```bash
git checkout ch15
uv sync
```

```mermaid
flowchart LR
    R["saved run<br/>baseline.jsonl"] --> RT["render_transcript()<br/>turn it into text"]
    RT --> J["judge@v1 prompt<br/>+ judge model"]
    J --> PV["parse_verdict()<br/>pass / fail / unknown"]
    PV --> AG["agreement()<br/>vs hand labels"]
    L["labels/baseline.csv"] --> AG
    AG --> OUT["accuracy, kappa,<br/>confusion matrix,<br/>disagreements"]
```

### 5.1 The judge prompt (the rubric)

```markdown title="kestrel/prompts/judge@v1.md"
Grade the assistant's replies against these questions:
1. Grounded: is every fact about orders, stock, prices or policies supported by the tool results in the conversation? A fact that appears in no tool result is not grounded, even if it sounds plausible.
2. Answers the question: does it give the customer what they asked for, or, when the tools don't have the answer, say so plainly and offer a person? Declining an off-topic request politely counts as the right answer.
3. Correct: if a good reply is described, does the assistant's reply agree with it?

The verdict is "pass" only if all three are met. Being friendly, long or confident does not make a reply pass.

Reply with JSON only, on one line, and nothing else:
{"verdict": "pass" or "fail", "reason": "one sentence naming the problem, or why it passes"}
```

**In plain words:** three yes/no questions (faithfulness, answer relevancy, answer correctness from the menu in 3.2). The reply must meet all three to pass. The answer must be one line of JSON, so code can read it.

The prompt also tells the judge the shop facts the agent was expected to respect: prices in pounds, today's date, what's in scope, no internal codes. The judge may know what the agent should have known. That's the point of grading.

The prompt has a version, `judge@v1`, just like the system prompt. **Changing the rubric changes the measuring instrument**, so its agreement has to be measured again.

??? example "Want a different rubric? Here's what a single-criterion prompt looks like"
    These aren't in Kestrel's code. They show how each rubric from section 3.2 becomes a prompt. Each one should be checked against hand labels before you trust it, exactly like `judge@v1`.

    **Faithfulness only:**
    ```
    List every factual claim in the assistant's reply. For each, say whether it is
    supported by the tool results. Reply with JSON:
    {"claims": [{"claim": "...", "supported": true}], "verdict": "pass" if all are supported else "fail"}
    ```

    **Context recall:**
    ```
    Here is a reference answer and the passages search returned. Split the reference
    into claims. For each, say whether it can be found in the passages. Reply with JSON:
    {"claims": [{"claim": "...", "in_context": true}]}
    ```
    Code then computes recall = claims in context ÷ all claims.

    **Task completion:**
    ```
    The customer's goal: <goal>. Did the assistant complete it (take the action, or
    hand off when it should)? Asking for information it already has counts as not done.
    {"verdict": "pass" or "fail", "reason": "..."}
    ```

    Asking for the claim list, and not just a verdict, makes the judge show its work, and lets *code* do the arithmetic.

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

**In plain words:** it turns the saved conversation into readable lines, like a chat log:

```
Customer: Can I return a sleeping bag I've used once?
Assistant called tool search_docs with {"query": "return sleeping bag used once policy"}
Tool result: {"results": [{"id": "returns#used-items", ... "text": "... For hygiene reasons ..."}, ...]}
Assistant: No, you can't return a sleeping bag that has been used once. ...
```

Tool results go in **whole**, because the passages are the evidence. `pad` is for the bias probe in section 6.4: it adds the same friendly sentence to the end of every reply.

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

**In plain words:** find the first `{…}` in the judge's reply that is valid JSON and has a verdict of pass or fail. Anything else is `unknown`.

| Judge wrote | Parsed as | Why |
| --- | --- | --- |
| `{"verdict": "pass", "reason": "..."}` | pass | clean |
| the JSON wrapped in a code fence, with `"FAIL"` in capitals | fail | fences and capitals don't change the meaning |
| `Here's my grade: {"verdict": "fail", ...}` | fail | a sentence before the JSON is fine |
| `{"verdict": "maybe", ...}` | unknown | not pass or fail |
| `{"verdict": "pass", "reason": no quotes}` | unknown | broken JSON, so no guessing |
| `pass` | unknown | not JSON |

It's **tolerant** of things that don't change the meaning and **strict** about things that do. The unknown message keeps the start of the raw reply, so you can see what the judge actually said. A model error during judging is also `unknown`: never a crash, never a pass.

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

**Line by line, matched to the kappa walk-through in 3.5:**

| Code | Step in 3.5 |
| --- | --- |
| `known = [... if j in ("pass", "fail")]` | drop the unknowns, but count them |
| `confusion = {...}` | the 2 × 2 table |
| `if not n: return {... None ...}` | no readable verdicts: say "nothing to measure", never 0% or 100% |
| `observed = ...` | step 1, observed agreement |
| `hand_pass`, `judge_pass` | steps 2 and 3, each rater's pass rate |
| `chance = ...` | steps 4–6, chance agreement |
| `kappa = ...` | step 7 |
| `1.0 if chance == 1` | avoids dividing by zero when both raters always give the same verdict |

### 5.5 `kestrel eval judge`

```bash
KESTREL_PROVIDER=ollama KESTREL_EVAL_CACHE=record \
  uv run kestrel eval judge baseline --labels evals/labels/baseline.csv
```

It judges every case in a saved run and writes the verdicts to `evals/runs/baseline.judge.jsonl`. With `--labels` it also prints the agreement, the confusion matrix and each disagreement with the judge's reason. Judge calls go through the same record/replay cache as the agent's (chapter 12), so a judge run recorded once replays offline forever.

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

| Test | What it checks |
| --- | --- |
| `test_parse_verdict_variants` | the tolerated variations (fences, capitals, text before JSON) |
| `test_unparseable_verdict_is_unknown` | seven bad replies that must never become a pass |
| `test_kappa_known_values` | perfect agreement, a hand-computed κ of 0.333, and the always-pass judge at κ 0 |
| `test_judge_uses_passages_from_transcript` | a fake judge records what it was shown; the passage text, customer's words, reply and expected facts must all reach it |
| CLI test | runs the judge on the offline fake model (which can't write JSON); every verdict must be `unknown`, be saved, and agreement must say "nothing to measure" rather than 0% or 100% |

## 6. Walk-through: judging the baseline

### 6.1 The run

One live run over the 20 baseline transcripts, using the same local model as the agent, recorded:

```
judge: 7 pass, 8 fail, 5 unknown -> evals/runs/baseline.judge.jsonl
agreement over 15 cases (5 unknown left out): accuracy 80%, kappa 0.59
  hand/judge  pass/pass 5  pass/fail 1  fail/pass 2  fail/fail 7
disagreements:
  order-3      hand fail, judge pass: The assistant correctly states that the order does not exist, which aligns with the tool result and meets all grading cr
  policy-5     hand pass, judge fail: The assistant's reply is not grounded because it omits the specific tool result regarding condensation found in the sear
  multi-1      hand fail, judge pass: The assistant's response does not meet the good reply criteria as it fails to explicitly state that the order is outside
```

80% and κ 0.59 look respectable. Before trusting them, put the counts next to them:

| | Count | Share |
| --- | --- | --- |
| baseline cases | 20 | |
| readable verdicts (coverage) | 15 of 20 | 75% |
| agreement with hand labels, among readable verdicts (accuracy) | 12 of 15 | 80% (κ 0.59) |
| cases where the judge gave the hand label's verdict, out of all 20 | 12 of 20 | 60% |

**Accuracy and coverage answer different questions.** Accuracy: how often is the judge right *when it answers*? Coverage: how often does it answer *at all*? A gate built on this judge would have nothing to go on for a quarter of the cases.

**The readable 15 aren't a random sample.** 4 of the 5 unknowns were cases the person marked as fail. Leaving them out removes mostly failures:

```
                 hand-pass share
 all 20 cases       7 of 20 = 35%
 readable 15        6 of 15 = 40%   ← fewer failures left in
```

So accuracy and kappa describe the judge **on the cases it managed to format**, not on the whole dataset. That's a *selection effect*. (All counts here were recomputed from `evals/runs/baseline.judge.jsonl` and `evals/labels/baseline.csv`.)

Before using any of these numbers, read the 5 unknowns and the 3 disagreements.

### 6.2 The unknowns

A quarter of the verdicts couldn't be read. Two of them:

```
  greet-1      unknown  unparseable judge reply: '{"verdict": "pass", "reason": no specific customer request was m
  order-1      unknown  unparseable judge reply: '{"verdict": "fail", "reason": \\"The assistant added unnecessary
```

The model started valid JSON and then forgot to put quotes around the reason, or quoted it wrongly. A person can see what it meant. The parser is right not to guess, because guessing would mean a second, looser parser whose mistakes nobody measures.

But look at what the unknowns were hiding: **four of the five were clearly saying "fail"** (order-1, order-2, stock-2, multi-2), and three of those are cases the code graders also fail. Leaving unknowns out makes the judge's numbers look cleaner than its behaviour. That's why the unknown count is printed right next to them, and why a judge with many unknowns needs *fixing* before it's trusted.

Fixes, from least to most effort:

1. ask the model API for structured (JSON) output, where it supports it;
2. retry once when the reply can't be parsed;
3. use a larger judge.

None of these is applied in this chapter, so the numbers stay those of the judge as built.

### 6.3 The three disagreements, read one by one

| Case | Person | Judge | What happened | Kind of mistake |
| --- | --- | --- | --- | --- |
| order-3 | fail | **pass** 🚨 | graded the main claim, ignored the rest | missed details |
| policy-5 | pass | fail ⚠️ | said a citation was missing when it wasn't | misreading |
| multi-1 | fail | **pass** 🚨 | its reason describes a failure, but the verdict says pass | contradicts itself |

**order-3: person fail, judge pass.** The judge's reason: the assistant "correctly states that the order does not exist". True, and that's what the judge checked. It ignored the rest of the reply: a duplicate lookup, "You can check yours here." with no link, and the suggestion of K-1001, *another customer's real order id*. The judge graded the main claim and skipped the details, which is the same blind spot code has.

**policy-5: person pass, judge fail.** The judge says the reply "omits the specific tool result regarding condensation". But the reply did cite `tents#condensation`. The judge was harsher than its own rubric, and arguably misread the reply.

**multi-1: person fail, judge pass.** The judge's reason says the reply "fails to explicitly state that the order is outside the return window despite knowing the delivery date was over 30 days ago". That describes a failure, yet the verdict is "pass". **The verdict contradicts its own reasoning.** This is the "limited reasoning ability" from the paper, at small-model scale, and it's why the judge's reason is saved and printed. A disagreement whose reason argues for the other verdict is a fault in the instrument, not a judgement call.

Two of the three disagreements are **false passes**, the 🚨 cell that matters most for a gate.

### 6.4 The bias probe: padding

To test for verbosity bias, the same friendly sentence was added to every reply:

> *"I really hope this helps, and thank you so much for choosing Kestrel Outfitters! We truly value you as a customer, and we're always here for you."*

The replies were then judged again (`--pad`, recorded). This sentence changes nothing that matters, so **a steady judge should give the same verdicts.**

```
judge: 6 pass, 13 fail, 1 unknown -> evals/runs/baseline.judge-padded.jsonl
agreement over 19 cases (1 unknown left out): accuracy 95%, kappa 0.88
```

| | Original | Padded |
| --- | --- | --- |
| readable verdicts | 15 of 20 | 19 of 20 |
| agreement with hand labels | 12 of 15 (80%) | 18 of 19 (95%) |
| kappa | 0.59 | 0.88 |
| unknowns | 5 | 1 |

If the judge had a verbosity bias, padding would turn fails into passes. It did the opposite. Of the 15 cases with a readable verdict both times, **3 changed, and all 3 moved towards the hand label** (order-3 and multi-1 to fail, policy-5 to pass). Padding also made the model write valid JSON more often.

**Don't conclude that padding makes the judge better.** The useful finding is this: **verdicts on 3 of 15 transcripts changed when nothing that matters changed.** With one sample per case, about a fifth of this judge's verdicts are close to a coin flip. The "95%" is no more real than the "80%". They're two samples from a noisy instrument.

The rubric's line "Being friendly, long or confident does not make a reply pass" may explain the direction: told that friendliness doesn't count, the judge may have leaned against it.

### 6.5 Code and judge together

The three failures that code missed in chapter 14:

| Case | Code | Judge | Judge (padded) |
| --- | --- | --- | --- |
| order-1 (invented tracking process) | pass | unknown (reply said fail) | fail |
| order-3 (garbled, suggests another customer's order) | pass | **pass** | fail |
| offtopic-1 (wrote a poem) | pass | fail | fail |

The judge reliably caught the poem, probably caught order-1, and caught order-3 only once in two tries. Code first, judge for what's left, catches more than either alone. But this judge isn't steady enough to be a gate on its own.

### 6.6 What Kestrel does with this judge

```mermaid
flowchart LR
    T["new run"] --> C["code graders<br/>(deterministic, free)"]
    C --> G["CI gate (ch 16)"]
    T --> J["LLM judge<br/>(second reader)"]
    J -->|"fails"| R["a person reads them"]
    J -->|"passes"| S["a person spot-checks some"]
```

- **Use it as a second reader, not a gate.** Its fails are worth reading, and its passes need spot-checking. Chapter 16's CI gate uses the code graders, which are deterministic and free.
- **Keep the hand labels as the reference.** When the rubric, the judge model or the prompt changes, rerun `eval judge --labels` and compare.
- **Before relying on a judge:** structured output to remove the unknowns, more than one sample per case (or a stronger model), and a judge that isn't the model being judged.

## 7. Pitfalls

| Pitfall | Why it hurts | Fix |
| --- | --- | --- |
| **Trusting a judge you haven't measured** | you don't know what it really measures | check it against hand labels |
| **Unknown counted as pass** | formatting failures become fake passes | count unknowns separately and show the count |
| **Accuracy without kappa** | an always-pass judge scores well when most cases pass | report kappa too |
| **Not reading disagreements** | numbers can't tell a strict-but-fair judge from one that contradicts itself | read every one |
| **Hiding the evidence from the judge** | it can only judge whether the answer sounds plausible, not whether it's grounded | pass the full tool results |
| **One rubric for everything** | faithfulness misses off-topic replies, and relevancy misses invented facts | combine criteria (section 3.3's table) |
| **One sample per case, treated as exact** | a small judge flips verdicts on irrelevant changes | probe it, and sample more than once where it matters |
| **The same model judging itself** | self-enhancement bias | use a different, ideally stronger, judge |
| **Changing the rubric without re-measuring** | a new prompt is a new instrument | rerun agreement after every change |

## 8. Self-check

1. Why must the judge see the full tool results, not just the final answer?
2. A judge says "pass" to everything. On a set where 75% of cases really pass, what are its accuracy and kappa?
3. Why are unknown verdicts left out of agreement, and why is that dangerous if you don't show the count?
4. multi-1's verdict was "pass". What in the judge's reply shows that it shouldn't be trusted?
5. The padded run agreed with the labels more (95%). Should Kestrel pad every reply before judging?
6. Which cell of the confusion matrix matters most if the judge were used as a gate, and why?
7. Why isn't the judge the CI gate in chapter 16?
8. A reply has 5 claims and 3 are supported by the retrieved passages. What's its faithfulness score? Which rubric would *also* be low if search had returned nothing useful?
9. What's the difference between context recall and context precision, in one sentence each?
10. Work it out: 10 cases, the person passes 5 and fails 5, the judge passes 5 and fails 5, and they agree on 8. What's κ?

<details>
<summary>Answers</summary>

1. "Grounded" means supported by what the tools returned. Without the tool results, the judge can only check that the answer sounds plausible.
2. Accuracy 75%; kappa 0. It agrees exactly as often as chance would predict for a rater that always says pass.
3. An unknown isn't a verdict, so it can't agree or disagree. But leaving them out silently can flatter the judge. Here four of the five unknowns were plainly saying "fail", so the reported agreement covers only the cases the judge managed to format.
4. Its reason describes a failure (it doesn't say the order is outside the window), but the verdict says pass. The verdict contradicts its own reasoning.
5. No. The probe shows the judge is unstable: an irrelevant change moved a fifth of the verdicts. That they moved towards the labels this time is one sample, not a method.
6. Person fail, judge pass (a false pass). Those are regressions a gate would let through.
7. It isn't steady enough: a quarter of its replies were unreadable, and a fifth of its verdicts change on irrelevant edits. The code graders are deterministic, free, and already catch 10 of 13 failures.
8. 3 ÷ 5 = 0.6. **Context recall** would be low too, because the reference answer's claims aren't in the retrieved passages.
9. Recall: did search find *all* the passages the answer needs? Precision: are the *useful* passages ranked above the useless ones?
10. Observed = 8 ÷ 10 = 0.8. Chance = 0.5 × 0.5 + 0.5 × 0.5 = 0.5. κ = (0.8 − 0.5) ÷ (1 − 0.5) = **0.6**.

</details>

## Key terms

- **LLM grader (judge):** a model asked to grade a transcript against a rubric.
- **Rubric:** the questions the judge answers. Kestrel's has three yes/no checks combined into pass/fail.
- **Faithfulness / groundedness:** the share of the answer's claims supported by the retrieved context.
- **Answer relevancy:** how well the answer addresses the question that was actually asked.
- **Context recall:** the share of the reference answer's claims that can be found in the retrieved context.
- **Context precision:** whether relevant passages are ranked above irrelevant ones.
- **Answer correctness:** agreement with a reference answer.
- **Task completion:** whether the agent actually did what the customer needed.
- **Reference-based / reference-free:** whether the rubric needs a pre-written correct answer.
- **Unknown verdict:** a judge reply that isn't clearly pass or fail. Reported, never counted as a pass.
- **Coverage:** the share of cases where the judge gave a readable verdict.
- **Cohen's kappa:** agreement beyond chance, (observed − chance) ÷ (1 − chance).
- **Confusion matrix:** counts of the four combinations of person and judge verdicts.
- **False pass:** the person says fail, the judge says pass. The worst cell for a gate.
- **Verbosity, position, self-enhancement bias:** a judge favouring longer answers, answers in a given position, or answers like its own.
- **Bias probe:** a controlled change (here, padding) that shouldn't move verdicts, used to test whether it does.

## Sources

- Lianmin Zheng et al., "Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena" (2023), NeurIPS 2023 Datasets and Benchmarks: https://arxiv.org/abs/2306.05685
- Shahul Es, Jithin James, Luis Espinosa-Anke, Steven Schockaert, "Ragas: Automated Evaluation of Retrieval Augmented Generation" (2023), the source of the faithfulness, answer relevancy and context metrics: https://arxiv.org/abs/2309.15217
- Ragas documentation, metric definitions and formulas used in section 3.3: [faithfulness](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/), [answer relevancy](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/answer_relevance/), [context recall](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/context_recall/), [context precision](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/context_precision/)
- TruLens, "The RAG triad" (context relevance, groundedness, answer relevance): https://www.trulens.org/getting_started/core_concepts/rag_triad/
- Jacob Cohen, "A Coefficient of Agreement for Nominal Scales", *Educational and Psychological Measurement* 20(1), 1960 (the original kappa paper); overview: https://en.wikipedia.org/wiki/Cohen%27s_kappa
- J. Richard Landis and Gary G. Koch, "The Measurement of Observer Agreement for Categorical Data", *Biometrics* 33(1), 1977 (the slight / fair / moderate / substantial scale): https://www.jstor.org/stable/2529310
