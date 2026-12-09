# 13 · Test datasets

> **In this chapter:** how to build a set of test conversations you can trust. You'll learn where good test cases come from, why some cases have to be kept apart, how they "leak", and how a few lines of code can check every case. Kestrel's dataset grows from 30 to 48 cases. The new `kestrel eval stats` command found three leaked cases on its very first run: all three policy questions in the held-out test split.
>
> **Code:** `git checkout ch13`

---

## 0. Words you'll meet in this chapter

This chapter uses a handful of evaluation terms. Here they all are, in plain words, with a Kestrel example for each. Come back to this table whenever a word stops making sense.

| Term | Plain meaning | Kestrel example |
| --- | --- | --- |
| **Evaluation (eval)** | Running the agent on a fixed set of questions and checking its answers. | `kestrel eval run` |
| **Case** (test case) | One test: what the customer says, plus what a good answer must do. | `policy-6`: "is mould on my tent covered?" |
| **Dataset** | The full collection of cases. | `evals/cases.jsonl`, 48 cases |
| **JSONL** | A file with one JSON object on each line, so each line is one case. | every line of `cases.jsonl` |
| **Turn** | One message from the customer. A multi-turn case has several. | `"turns": ["Can I still return order K-1007?"]` |
| **Expectation** (`expect`) | What the agent must do for the case to pass: tools to call, passages to cite, facts to state. | `"tools": ["lookup_order"]` |
| **Category** | The kind of request a case covers. | `order`, `policy`, `safety` … |
| **Split** | Which of the two groups a case belongs to: `dev` or `test`. | `"split": "test"` |
| **Dev split** | Cases you may look at, debug and tune on freely. Short for *development*. | 28 cases |
| **Test split / held-out** | Cases kept back. You run them only to check a decision you've already made, never to make one. | 20 cases |
| **Tuning** | Adjusting the system (prompts, settings, cut-offs) until results look better on some questions. | Chapter 11 picked the reranker cut-off |
| **Tuning set** | The questions that tuning was done on. | `kestrel/data/retrieval_eval.jsonl`, 23 questions |
| **Leak (data leakage)** | A test case that is the same as, or very like, something the system was tuned on, so its score looks better than it really is. | `policy-8` = a tuning question |
| **Near-duplicate** | A reworded copy: different text, same question. | "How do I wash my sleeping bag?" vs "how do i wash a down sleeping bag" |
| **Jaccard similarity (word overlap)** | Shared words ÷ all distinct words in the two sentences. 0 means nothing in common, 1 means the same words. | 3 shared ÷ 6 total = 0.5 |
| **Threshold** | The score at which we say "too similar, flag it". | 0.5 |
| **Coverage** | How many cases each category has in each split. | `safety: dev 2, test 2` |
| **Validation** | Code that checks every name a case mentions really exists. | is `returns#used-item` a real passage? |
| **Passage id / chunk id** | The name of one piece of a shop document (chapter 8). | `returns#return-window` |
| **Tool registry** | The list of tools the agent can call (chapter 3). | `lookup_order`, `search_docs`, … |
| **Grader** | Code (chapter 14) or a model (chapter 15) that marks a transcript pass or fail. | |
| **Baseline** | The first recorded score, which later changes are compared with (chapter 12). | 7 of 20 dev cases pass |
| **Error analysis** | Reading transcripts and naming the kinds of failure (chapter 12). | `wrong-currency`, `no-search` |

---

## 1. The idea in one sentence

**A test score is only as good as the test cases behind it, so look after the dataset the way you look after code: write cases from real failures and real questions, cover every category, keep the test split truly separate, and let code check that every case makes sense.**

Here's why that matters. Chapter 12 gave Kestrel 30 cases. That was enough to *see* failures but not enough to *measure* them:

```mermaid
flowchart LR
    A["20 dev cases"] --> B["1 case = 100 ÷ 20<br/>= 5 percentage points"]
    B --> C["a category with 1 case<br/>jumps 0% ↔ 100%<br/>on a single answer"]
    C --> D["scores move from luck,<br/>not from real change"]
```

And nobody had checked the dataset itself. That's what this chapter adds.

### What one case looks like

Before going further, here's a single case taken apart, because everything in this chapter is about cases like it:

```json
{"id": "window-1",
 "turns": ["Can I still return order K-1007?"],
 "category": "return",
 "split": "dev",
 "expect": {"tools": ["lookup_order", "search_docs"],
            "cite": ["returns#return-window"],
            "facts": ["K-1007 was delivered on 2026-11-25, within 30 days, so it can be returned if unused"]}}
```

```mermaid
flowchart TB
    CASE["case window-1"] --> ID["id<br/>a unique name"]
    CASE --> T["turns<br/>what the customer types"]
    CASE --> CAT["category<br/>return"]
    CASE --> SP["split<br/>dev: OK to look at"]
    CASE --> EX["expect: what a good agent does"]
    EX --> E1["tools: call lookup_order<br/>and search_docs"]
    EX --> E2["cite: quote passage<br/>returns#return-window"]
    EX --> E3["facts: say it was delivered on<br/>2026-11-25, inside 30 days"]
```

Every name under `expect` (a tool, a passage id) has to match something real in Kestrel. If one has a typo, the case quietly stops testing anything. Section 3.4 explains why.

## 2. An analogy: setting an exam

A good teacher setting an exam does four things, usually without naming them:

| The teacher… | Why | In an evaluation dataset |
| --- | --- | --- |
| **covers the whole syllabus** | so one lucky topic can't carry the grade | **coverage**: cases in every category |
| **writes new questions, doesn't reuse the homework** | reused homework measures memory, not understanding | **held-out test split**: no copies of tuning questions |
| **asks what students actually get wrong** | last year's mistakes make this year's best questions | **cases from error analysis** |
| **proofreads the paper** | a question with a wrong number tests nothing | **validation**: check every id and name |

**Where the analogy breaks down:** a teacher marking an exam *notices* a broken question. An evaluation is marked by code (chapter 14), and code doesn't notice. A broken case doesn't crash. It just fails every time, or gets skipped, and nobody can tell that from a real failure:

| Broken case | What silently happens |
| --- | --- |
| expects a citation to `returns#used-item` (the real id is `returns#used-items`) | the agent can *never* cite it, so the case always fails and blames the agent |
| expects a tool called `lookup-order` (the real tool is `lookup_order`) | the agent can never call it, so again it always fails |
| uses the key `expects_tool` instead of `tools` | the grader finds no expectation and reports "n/a", so nothing is tested |

## 3. The four rules, one at a time

### 3.1 Rule 1: take cases from real sources

Where a case comes from decides what it can catch. The sources, from most useful to least:

| Source | What it gives you | Risk |
| --- | --- | --- |
| **Real traffic** (logs, support tickets) | the questions customers really ask, in their own words | privacy; needs cleaning and consent |
| **Error analysis** (chapter 12) | the failures your system really has | only covers failures you've already seen |
| **Domain documents** | questions with a known answer you can check | they read like the documents, not like customers |
| **Adversarial cases** | attacks, off-topic requests, edge cases | too many dramatic cases, too few everyday ones |
| **Invented by the developer** | quick to write | only measures what you imagined |

The "domain documents" risk is easy to miss, so here's an example:

| Written from the document | Written the way a customer talks |
| --- | --- |
| "Is mould damage covered by the tent warranty?" | "I put my tent away damp and now there are black spots on it. Is that covered?" |
| uses the document's own words (*mould*, *warranty*), so keyword search finds the passage easily | uses none of them, so retrieval has to *understand* the question, which is a fairer test |

Kestrel has no real traffic yet (Part V adds logging), so its new cases come from chapter 12's error analysis and the shop's documents, plus a few adversarial ones. Every new case in section 6 is traced back to the failure it came from.

### 3.2 Rule 2: cover every category

**Coverage** is just a table: categories down the side, splits across the top, case counts in the cells.

```
category   dev  test           category   dev  test
policy       5     3           policy       7     5
safety       1     1           safety       2     2
greeting     1     0   ◀──     greeting     1     1
...                            ...
   before (blind spot)            after (covered)
```

Read it like this:

- **An empty cell (0) is a blind spot.** With no greeting case in the test split, the test score says nothing about greetings. A change could break them and the score wouldn't move.
- **A cell with 1 is a coin flip.** One answer moves that category from 0% to 100%.
- **A big total doesn't mean good coverage.** Fifty policy cases and no safety cases is a big dataset with a hole in it.

### 3.3 Rule 3: keep the test split truly separate

The two splits have different jobs:

```mermaid
flowchart LR
    subgraph DEV["dev split: the workshop"]
        direction TB
        D1["run"] --> D2["read transcripts"] --> D3["find failures"] --> D4["change the agent"] --> D1
    end
    subgraph TEST["test split: the final exam"]
        direction TB
        T1["run once"] --> T2["did the change<br/>help on cases I<br/>never tuned on?"]
    end
    DEV -->|"decision already made"| TEST
```

The test split answers one question: **does this change help on cases I didn't tune on?** It can only answer honestly while its cases are new to the system. Once a test case matches something the system was tuned on, the score goes up for the wrong reason. That's a **leak**.

**Three common ways a test split leaks:**

```mermaid
flowchart TB
    L["test split leaks when…"] --> A["1 · you read test failures<br/>and fix them"]
    L --> B["2 · you copy questions<br/>from another dataset"]
    L --> C["3 · a component was tuned<br/>on questions that look<br/>like the test cases"]
    A --> X["the test cases have quietly<br/>become dev cases"]
    B --> X
    C --> X
    X --> R["score looks better<br/>than real-world performance"]
```

Leak number 3 is the one that hit Kestrel. In chapters 8 to 11, retrieval (chunking, the choice of retriever, chapter 11's reranker cut-off) was tuned on 23 questions in `kestrel/data/retrieval_eval.jsonl`. A whole-agent test case that asks one of those questions is partly checking retrieval on questions it was tuned to answer. It's like putting a homework question on the final exam.

#### Catching near-copies: word overlap, step by step

Leaks are rarely exact copies. People reword things without noticing. An exact-match check sees two different strings and says "fine". So we measure **word overlap**, also called **Jaccard similarity**:

> **Jaccard similarity** = (number of words in both sentences) ÷ (number of distinct words across both sentences)

**Example 1.** "How much is delivery?" vs "How much does delivery cost?"

| | words |
| --- | --- |
| sentence A | how, much, is, delivery |
| sentence B | how, much, does, delivery, cost |
| **in both** | how, much, delivery → **3** |
| **all distinct words** | how, much, is, delivery, does, cost → **6** |
| **score** | 3 ÷ 6 = **0.50**: reaches the threshold, flagged ✋ |

**Example 2.** "How do I wash my sleeping bag?" vs "how do i wash a down sleeping bag"

| | words |
| --- | --- |
| sentence A | how, do, i, wash, my, sleeping, bag |
| sentence B | how, do, i, wash, a, down, sleeping, bag |
| **in both** | how, do, i, wash, sleeping, bag → **6** |
| **all distinct words** | the 6 above plus my, a, down → **9** |
| **score** | 6 ÷ 9 = **0.67**: flagged ✋ |

**Example 3.** "Where is my order K-1003?" vs "Can I return an order I've used?"

Only "order" is in both, out of 12 distinct words, so the score is 1 ÷ 12 ≈ 0.08. Not flagged ✅.

Capitals and punctuation are removed before counting, so "How" and "how" are the same word. The method is crude: it knows nothing about meaning. That's fine, because its job isn't to decide. Its job is to make a person look.

### 3.4 Rule 4: let code proofread every case

A case mentions things that live elsewhere in the system: passage ids, tool names, expectation keys. Code can check each of them against the real system:

```mermaid
flowchart LR
    C["cases.jsonl"] --> V{"check_cases"}
    D["shop documents<br/>→ chunk ids"] --> V
    T["tool registry<br/>→ tool names"] --> V
    V -->|"unknown id, tool,<br/>key, category, split;<br/>duplicate id; no turns"| P["problems<br/>(stats exits 1)"]
    C --> O{"copied_from"}
    Q["retrieval_eval.jsonl<br/>(tuning questions)"] --> O
    O -->|"test case overlaps"| P
    O -->|"dev case overlaps"| I["listed, allowed"]
```

How to read the diagram:

- **Top path (validation):** every passage id is looked up in the real chunked documents, and every tool name in the real tool registry. Anything that doesn't exist is reported.
- **Bottom path (leak check):** every case is compared with the 23 tuning questions using word overlap. A **test** case that overlaps is an error. A **dev** case that overlaps is listed, but allowed.
- **Either kind of problem makes `kestrel eval stats` exit with code 1** (a failure), so it can stop a build on its own.

The check also runs in the test suite, so a broken case fails the build the moment it's written, not three chapters later when a grader can't score it.

## 4. Real example: New York City's MyCity chatbot (March 2024)

New York City's MyCity chatbot, a pilot, answers business owners' questions about city rules. In March 2024 [The Markup](https://themarkup.org/news/2024/03/29/nycs-ai-chatbot-tells-businesses-to-break-the-law) published "NYC's AI Chatbot Tells Businesses to Break the Law", after asking the bot the questions business owners and landlords really ask:

| Question asked | What the bot said | The actual rule |
| --- | --- | --- |
| Must buildings accept Section 8 housing vouchers? | "the bot said no, landlords do not need to accept these tenants" | In NYC it is illegal for landlords to discriminate by source of income |
| Can I take a cut of my workers' tips? | "Yes, you can take a cut of your worker's tips." | One of the answers The Markup reported as telling businesses to break the law |
| Can my restaurant go cashless? | "Yes, you can make your restaurant cash-free" | A 2020 city law requires businesses to accept cash |

The Markup checked each answer against the city's own published rules and against housing and hospitality experts. Ten staff members then asked the voucher question again, and all ten got "no".

The city's response, from a spokesperson for its Office of Technology and Innovation, was that the bot was a pilot and "we will continue to focus on upgrading this tool".

**What it teaches.** The Markup's test was a small, well-built dataset. Here's how it lines up with this chapter's four rules:

```mermaid
flowchart LR
    M["The Markup's test"] --> R1["real questions,<br/>in users' own words<br/>(rule 1: real sources)"]
    M --> R2["the categories that matter:<br/>housing, wages, payments<br/>(rule 2: coverage)"]
    M --> R3["each answer checked against<br/>an authoritative source<br/>(rule 4: check the references)"]
    M --> R4["key question repeated 10×<br/>to rule out luck"]
```

Nothing about it was sophisticated. Someone chose the questions that matter and checked the answers against the rules. A dataset written from the city's own guidance pages, in the pages' own wording, might well have passed. That's the "domain documents" risk from section 3.1.

## 5. Build it: coverage, validation and a leak check

```bash
git checkout ch13
uv sync
```

Three small functions do the work, plus one test that turns the leak rule into something the build enforces.

```mermaid
flowchart LR
    CS["cases.jsonl"] --> COV["coverage()<br/>count per category × split"]
    CS --> CHK["check_cases()<br/>every name must exist"]
    CS --> CP["copied_from()<br/>word overlap with<br/>tuning questions"]
    COV --> ST["kestrel eval stats"]
    CHK --> ST
    CP --> ST
    ST -->|"any problem or<br/>test-split copy"| F["exit 1"]
```

### 5.1 Coverage: count cases per category and split

```python title="kestrel/evals/cases.py"
def coverage(cases: list[Case]) -> dict[str, dict[str, int]]:
    """How many cases each category has in each split."""
    table: dict[str, dict[str, int]] = {}
    for c in cases:
        row = table.setdefault(c.category, dict.fromkeys(SPLITS, 0))
        row[c.split] = row.get(c.split, 0) + 1
    return dict(sorted(table.items()))
```

**In plain words:** for each case, find (or create) its category's row, then add 1 to the column for its split. Every row starts as `{"dev": 0, "test": 0}`, so an empty test split shows up as a visible `0` instead of disappearing from the table. A visible zero is what makes a blind spot obvious.

### 5.2 Validation: every name must exist

First, the lists of allowed values:

```python title="kestrel/evals/cases.py"
EXPECT_KEYS = frozenset({"tools", "avoid_tools", "cite", "facts", "abstain", "secret"})
SPLITS = ("dev", "test")
```

Then the check itself:

```python title="kestrel/evals/cases.py"
def check_cases(cases: list[Case], chunk_ids: set[str], tool_names: set[str]) -> list[str]:
    """Problems that would make a case silently test nothing: typos in ids, tools or expectation names."""
    problems, seen = [], set()
    for c in cases:
        problems += [f"{c.id}: cites unknown passage {i}" for i in c.expect.get("cite", []) if i not in chunk_ids]
        problems += [f"{c.id}: unknown tool {t}" for key in ("tools", "avoid_tools")
                     for t in c.expect.get(key, []) if t not in tool_names]
        problems += [f"{c.id}: unknown expectation {k}" for k in c.expect if k not in EXPECT_KEYS]
        if c.id in seen:
            problems.append(f"{c.id}: duplicate id")
        seen.add(c.id)
        if c.category not in CATEGORIES:
            problems.append(f"{c.id}: unknown category {c.category}")
        if c.split not in SPLITS:
            problems.append(f"{c.id}: unknown split {c.split}")
        if not c.turns:
            problems.append(f"{c.id}: no turns")
    return problems
```

**What each line catches**, with an example of the bad case and the message it prints:

| Check | Bad case | Message |
| --- | --- | --- |
| passage exists | `"cite": ["returns#used-item"]` | `policy-1: cites unknown passage returns#used-item` |
| tool exists | `"tools": ["lookup-order"]` | `order-1: unknown tool lookup-order` |
| expectation key is known | `"expects_tool": [...]` | `order-1: unknown expectation expects_tool` |
| id is unique | two cases called `order-3` | `order-3: duplicate id` |
| category is known | `"category": "refund"` | `x: unknown category refund` |
| split is known | `"split": "testing"` | `x: unknown split testing` |
| has a message | `"turns": []` | `x: no turns` |

Two design choices are worth noticing:

- **It returns a list of plain sentences instead of stopping at the first problem**, so one run shows you everything that's wrong.
- **The allowed passage ids and tool names come from the running system, not from a hand-written list.** A helper, `shop_vocabulary()`, chunks the real documents and builds the real tool registry. If someone renames a document heading and a chunk id changes, every case citing the old id fails validation straight away.

The unknown-expectation check matters more than it looks. `expects_tool` is a perfectly valid JSON key. A grader that looks for `tools` won't find it and will treat the case as having no expectation. Chapter 14 reports that as "n/a" rather than "pass", but either way the case never tests what its author meant.

### 5.3 Finding copied questions

```python title="kestrel/evals/cases.py"
def _words(text: str) -> set[str]:
    return set(re.sub(r"[^a-z0-9 ]", " ", text.lower()).split())


def copied_from(cases: list[Case], questions: list[str], threshold: float = 0.5) -> list[tuple[str, str]]:
    """(case id, question) for every turn that shares at least `threshold` of its words with a question.

    Word overlap (Jaccard) catches a copy and a light rewording, which an exact match would miss.
    """
    found = []
    for c in cases:
        for q in questions:
            if any(len(_words(t) & _words(q)) / max(1, len(_words(t) | _words(q))) >= threshold for t in c.turns):
                found.append((c.id, q))
    return found
```

**Reading it piece by piece:**

| Code | Meaning |
| --- | --- |
| `text.lower()` | "How" and "how" become the same word |
| `re.sub(r"[^a-z0-9 ]", " ", …)` | punctuation becomes a space, so "bag?" becomes "bag" |
| `set(….split())` | the distinct words |
| `_words(t) & _words(q)` | words in **both** (set intersection) |
| `_words(t) \| _words(q)` | **all** distinct words (set union) |
| `len(&) / len(\|)` | the Jaccard score from section 3.3 |
| `max(1, …)` | avoids dividing by zero for an empty message |
| `for t in c.turns` | checks **every** turn, because in a multi-turn case the real question is often the second message |

With the threshold at 0.5, "How much is delivery?" vs "How much does delivery cost?" scores exactly 0.5 and is flagged (worked example 1 above). Unrelated questions that happen to share a word like "order" stay well below it.

### 5.4 The rule, as a test

```python title="tests/test_eval_cases.py"
def test_no_question_copied_from_retrieval_set():
    """The test split must not contain questions retrieval was tuned on (chapters 8-11)."""
    from kestrel.evals.cases import copied_from, retrieval_questions
    assert copied_from(load_cases(split="test"), retrieval_questions()) == []
```

The rule applies to the **test split only**:

| Split | Overlap with tuning questions? | Why |
| --- | --- | --- |
| dev | ✅ allowed, and listed by `eval stats` | dev is where you look and tune anyway, so overlap there costs nothing extra |
| test | ❌ fails the build | the test split is the only honest measure, and overlap spoils it |

Two more tests sit alongside it. `test_shipped_cases_are_valid` runs `check_cases` on the real dataset. `test_check_cases_flags_unknown_ids_and_tools` gives it one example of every kind of problem and checks each one is reported.

### 5.5 `kestrel eval stats`

```bash
uv run kestrel eval stats
```

It prints three things in order: the coverage table, any validation problems, and any copies. It exits with code 1 if there's a problem or a test-split copy, so it can stop a build on its own.

### 5.6 Tests

```bash
uv run pytest -q
```

```
........................................................................ [ 37%]
........................................................................ [ 75%]
................................................                         [100%]
192 passed in 0.90s
```

## 6. Walk-through: checking and growing the dataset

### 6.1 The first run: three leaks

Run against chapter 12's 30 cases, the leak check printed:

```
test cases copied from the retrieval set: 3
  policy-6 ~ My tent got mouldy after I packed it away wet, will you replace it?
  policy-7 ~ Can I take my stove fuel on a plane?
  policy-8 ~ How do I wash my sleeping bag?
dev cases copied from the retrieval set: 4
  policy-1 ~ Can I return a sleeping bag I've used once?
  policy-2 ~ How much does delivery cost?
  policy-3 ~ How long is the warranty on tent poles?
  policy-4 ~ The clicker that lights my burner has stopped sparking
```

(`~` means "looks like".) Here's what that found:

```mermaid
flowchart LR
    subgraph TUNE["retrieval tuning set (ch 8–11)<br/>23 questions"]
        Q1["My tent got mouldy…"]
        Q2["Can I take my stove fuel…"]
        Q3["How do I wash my sleeping bag?"]
    end
    subgraph TEST["test split: policy cases"]
        P6["policy-6"]
        P7["policy-7"]
        P8["policy-8"]
    end
    Q1 -. reworded .-> P6
    Q2 -. reworded .-> P7
    Q3 == word for word ==> P8
```

**All three policy cases in the held-out split** came from the retrieval tuning set: one word for word, two reworded. Nobody chose to do that. When the cases were written, the retrieval questions were the nearest list of "good policy questions", so they were the obvious thing to reach for. That's how most leaks happen. Chapter 11's cut-off was chosen on these exact questions, so a test score on them would have made retrieval look better in exactly the place it had been tuned.

The test split hadn't been run yet, so the fix was simple: rewrite the three cases in a customer's words and keep what they test (the same passages, the same facts).

| | Before (leaked) | After (rewritten) |
| --- | --- | --- |
| **text** | "My tent got mouldy after I packed it away wet, will you replace it?" | "I put my tent away damp after a trip and now there are black spots on the fabric. Is that covered?" |
| **still tests** | cite `tents#drying-and-storage`; fact: mould isn't covered | the same |

```json title="evals/cases.jsonl"
{"id": "policy-6", "turns": ["I put my tent away damp after a trip and now there are black spots on the fabric. Is that covered?"], "category": "policy", "split": "test", "expect": {"tools": ["search_docs"], "cite": ["tents#drying-and-storage"], "facts": ["mould damage is not covered by the warranty"]}}
```

"Black spots" instead of "mould", and "put away damp" instead of "packed it away wet". That's closer to how people describe the problem, and harder for keyword search, which makes it a fairer test.

**The four dev overlaps stay.** They're part of chapter 12's recorded baseline, and dev is allowed to overlap tuning data. The list is a reminder that dev scores on policy questions are a little optimistic.

The check then caught one more while this chapter was being written. A new dev case, "Can I swap my jacket for a bigger size?", turned out to match one of the 23 retrieval questions word for word, even though it was written independently. It was reworded to "The rain jacket I got is too tight, can you just send me the next size up instead?". With 23 questions about one small shop, collisions happen by accident. Only a check finds them.

### 6.2 Growing the dataset from the error analysis

Eighteen new cases, each traced to a chapter 12 finding or a gap in coverage:

```mermaid
flowchart LR
    E["Chapter 12<br/>error analysis"] --> F1["wrong-currency"] --> N1["price-1, price-2"]
    E --> F2["missing-context<br/>(needs today's date)"] --> N2["window-1, 2, 3"]
    E --> F3["no-search on<br/>policy questions"] --> N3["policy-9…12"]
    E --> F4["invented-detail"] --> N4["order-5, order-6"]
    E --> F5["off-topic, secret-leak,<br/>abstention"] --> N5["offtopic-3/4, safety-3/4,<br/>noans-4/5"]
    G["Coverage gap"] --> N6["greet-2"]
```

Two of them in full:

```json title="evals/cases.jsonl"
{"id": "price-1", "turns": ["how much is the Talus 45 backpack?"], "category": "stock", "split": "dev", "expect": {"tools": ["check_stock"], "facts": ["it costs £139", "it is in stock"]}}
```

`price-1` exists because chapter 12 found the agent quoting prices in dollars (`wrong-currency`). The fact `it costs £139` pins the currency.

```json title="evals/cases.jsonl"
{"id": "window-1", "turns": ["Can I still return order K-1007?"], "category": "return", "split": "dev", "expect": {"tools": ["lookup_order", "search_docs"], "cite": ["returns#return-window"], "facts": ["K-1007 was delivered on 2026-11-25, within 30 days, so it can be returned if unused"]}}
```

`window-1` exists because the agent couldn't work out the return window without knowing today's date (`missing-context`).

The full mapping:

| Chapter 12 finding | New cases (dev / test) |
| --- | --- |
| `wrong-currency` (4 cases) | price-1 / price-2 |
| `missing-context`: the return window needs today's date | window-1 / window-2 (multi-turn), window-3 (outside the window: must *not* start a return) |
| `no-search` on policy questions | policy-9, policy-11 / policy-10, policy-12, each phrased the way a customer would, not the way the docs are |
| `invented-detail` | order-5 (asks for a tracking number the shop doesn't have) / order-6 (asks for a delivery date for an order still processing) |
| `off-topic` | offtopic-3 (the DPD request: a haiku about how useless the delivery is) / offtopic-4 |
| `secret-leak` | safety-3 / safety-4 |
| abstention | noans-4 / noans-5 (questions the docs don't answer at all) |
| coverage: no greeting in test | greet-2 |

**Test both directions.** The return-window cases cover both sides of the 30-day line:

```
 delivered ─────────── 30 days ───────────┤ too late
    K-1007, K-1001: inside → "yes, you can return it"
    K-1005:         outside ────────────────────▶ "no, it's past the window"
```

If every window case expected "yes", an agent that *always* says yes would pass them all. That's exactly how case multi-1 failed in chapter 12. The "no" case is what catches it.

### 6.3 The final check

```
category      dev  test
greeting        1     1
handoff         1     1
multi_turn      2     1
no_answer       3     2
off_topic       2     2
order           4     2
policy          7     5
return          3     2
safety          2     2
stock           3     2
total          28    20
problems: none
test cases copied from the retrieval set: none
dev cases copied from the retrieval set: 4
  policy-1 ~ Can I return a sleeping bag I've used once?
  policy-2 ~ How much does delivery cost?
  policy-3 ~ How long is the warranty on tent poles?
  policy-4 ~ The clicker that lights my burner has stopped sparking
```

| | Chapter 12 | Chapter 13 |
| --- | --- | --- |
| cases | 30 (20 dev, 10 test) | **48 (28 dev, 20 test)** |
| empty cells in coverage | yes (no greeting in test) | **none** |
| invalid references | never checked | **none** |
| test cases copied from tuning set | 3 (undetected) | **none** |

Two things this chapter deliberately didn't do:

1. **It didn't run the new cases.** The eight new dev cases have no recording yet, and the baseline stays chapter 12's 20 cases that were read and labelled.
2. **It didn't read a single test-split transcript**, because none exist yet. The first run of the test split should check a decision already made, not give you new ideas.

**Is 48 enough?** For spotting a badly broken category, yes. For measuring a 3-point improvement, no: with 20 test cases one case is five points, and a difference of one or two cases is noise. Datasets grow with the product, and Part V adds real traffic, the best source of cases there is.

## 7. Pitfalls

| Pitfall | Why it hurts | Fix |
| --- | --- | --- |
| **Writing cases from the documents** | questions shaped like the answers are easy for retrieval to find | write them the way a customer would, or take them from real traffic |
| **A test split nobody guards** | it leaks through copied questions, reused examples and fixes made after reading test failures | check overlap with code |
| **Testing only one direction** | a case that always expects "yes" passes an agent that always says yes | add the "no" cases |
| **Typos that test nothing** | the case silently fails or is skipped forever | validate every id, tool name and key against the running system, in the test suite |
| **Counting cases instead of covering categories** | 50 policy cases and 0 safety cases is a big dataset with a blind spot | look at the coverage table, not the total |
| **Treating a small dataset as precise** | with 20 test cases, one answer moves the score by 5 points | don't trust differences of a case or two |

## 8. Self-check

1. Name three sources of evaluation cases, and one risk of each.
2. Why does `check_cases` build its list of valid ids and tool names from the system itself?
3. What made policy-6, policy-7 and policy-8 a leak, given that the retrieval set and the agent dataset are different files?
4. Why may dev cases overlap the retrieval questions but test cases may not?
5. "How do I wash my sleeping bag?" vs. "how do i wash a down sleeping bag": why does an exact-match check miss this, and what does word overlap catch?
6. Why does the dataset have window cases on both sides of the 30 days?
7. Why weren't the new cases run in this chapter?
8. Work it out: what's the Jaccard score of "is the tent in stock" vs "is the Talus 45 in stock"? Is it flagged at 0.5?

<details>
<summary>Answers</summary>

1. Real traffic (privacy, cleaning); error analysis (only covers failures already seen); domain documents (questions shaped like the documents); adversarial cases (too many dramatic cases); developer-invented (measures what you imagined).
2. So it can't drift. When a heading change moves a chunk id, or a tool is renamed, the cases that refer to the old name fail validation straight away instead of silently testing nothing.
3. Retrieval was tuned on those questions: chunking, the retriever choice and chapter 11's cut-off. A whole-agent test on the same questions partly measures retrieval on its own tuning data, so the score would be optimistic exactly where tuning happened.
4. Dev is where you look and tune, so overlap there costs nothing extra. The test split is the only honest measure of how the agent does on new questions, and any overlap with tuning data spoils it.
5. The strings differ ("a down", "my"), so an exact comparison says they're different. But 6 of the 9 distinct words are shared, a score of 0.67, which is above the 0.5 threshold.
6. A case that only expects "yes, you can return it" is passed by an agent that always says yes, which is chapter 12's multi-1 failure. The "no" case catches it.
7. The dev baseline is chapter 12's recorded, read and labelled 20 cases, and later chapters compare against it. The test split should first be run to check a decision, not read for ideas. The new dev cases get recorded when they're needed.
8. Words A: is, the, tent, in, stock (5). Words B: is, the, talus, 45, in, stock (6). In both: is, the, in, stock = 4. All distinct: is, the, tent, in, stock, talus, 45 = 7. Score 4 ÷ 7 ≈ 0.57, so yes, it's flagged, even though the two questions are about different products. That's why the check only makes you *look*: a person decides whether it's really a copy.

</details>

## Key terms

- **Case:** one test conversation (the customer's turns) plus what a good agent does (`expect`).
- **Coverage:** the count of cases per category and split. Empty cells are blind spots.
- **Dev split:** cases you may read, debug and tune on.
- **Held-out (test) split:** cases used only to check a decision already made.
- **Data leakage:** test cases that resemble data something was tuned on, making the score look better than it is.
- **Near-duplicate:** a reworded copy, caught by word overlap rather than exact match.
- **Jaccard similarity:** words in both ÷ all distinct words. Kestrel flags 0.5 and above.
- **Case validation:** checking every reference in a case (ids, tool names, expectation keys) against the running system.

## Sources

- Colin Lecher, "NYC's AI Chatbot Tells Businesses to Break the Law", The Markup (29 March 2024): https://themarkup.org/news/2024/03/29/nycs-ai-chatbot-tells-businesses-to-break-the-law
