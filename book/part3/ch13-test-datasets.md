# 13 · Test datasets

> **In this chapter:** what makes an evaluation dataset worth trusting; where cases should come from (real questions and your own error analysis, not imagination); why a dataset needs a held-out split, and how one leaks; and how to check a dataset with code, because a typo in a case makes it quietly test nothing. Kestrel's dataset grows from 30 to 48 cases, every new one traced to a failure from chapter 12. `kestrel eval stats` shows the coverage, validates every case against the shop's real passage ids and tool names, and finds test cases copied from the questions retrieval was tuned on. The first time it ran, it found three: every policy case in the held-out split.
>
> **Code:** `git checkout ch13`

---

## 1. The idea in one sentence

**An evaluation is only as good as its cases, so a dataset needs the same care as code: cases drawn from real failures and real questions, enough of them in every category to notice a change, a held-out split that has really been held out, and automatic checks that every case refers to things that exist.**

Chapter 12 gave Kestrel 30 cases and a baseline. The 20 dev cases were enough to *see* failures. They aren't enough to *measure* them: one case is five percentage points, and some categories had a single case. And nobody had checked the dataset itself.

## 2. An analogy: an exam paper

A teacher setting an exam does four things, usually without naming them:

- **Covers the syllabus.** Questions on every topic, more on the important ones, so one lucky topic can't carry the grade.
- **Writes new questions.** If the exam reuses the homework, it measures who memorised the homework.
- **Asks questions that students actually get wrong.** Last year's common mistakes become this year's questions.
- **Proofreads.** A question with a typo in the numbers tests nothing.

**Where the analogy breaks down:** an exam is marked by a teacher who can see that a question is broken. An evaluation is marked by code (chapter 14), and a broken case doesn't fail. It *passes*, or it's skipped, silently. A case that expects a citation to `returns#used-item` (singular) can never be met. One that expects a tool called `lookup-order` can never be called. If nothing checks, both just read as failures of the agent, or as nothing at all.

## 3. The general architecture

### 3.1 Where cases come from

| Source | What it gives you | Risk |
| --- | --- | --- |
| **Real traffic** (logs, support tickets) | the questions customers actually ask, in their words | privacy; needs cleaning and consent |
| **Error analysis** (chapter 12) | the failures your system actually has | only covers what you've seen |
| **Domain documents** | questions with a known, checkable answer | questions shaped like the documents, not like customers |
| **Adversarial cases** | attacks, off-topic, edge cases | over-weighting the dramatic |
| **Invented by the developer** | quick to write | measures what you imagined |

Kestrel has no real traffic yet. Part V adds logging. So its cases come from the next two sources: chapter 12's error analysis and the shop's documents, plus a few adversarial ones. Each new case is tagged in the chapter with the failure it came from.

### 3.2 Coverage

A dataset should have cases in every **category** of request, and enough in the important ones. Coverage is just a table: categories down the side, splits across the top, counts in the cells. Empty cells are blind spots. A category with one case flips from 0% to 100% on a single answer.

### 3.3 Held-out data, and how it leaks

The test split exists to answer one question honestly: *does this change help on cases I didn't tune on?* It stops answering that question when test cases are, or closely resemble, cases something was tuned on. The usual ways:

- **Reading test failures and fixing them.** The test cases have then become dev cases.
- **Copying cases between datasets.** A question from one test set reused in another.
- **Tuning a component on a dataset that overlaps the test cases.** Kestrel's retrieval was tuned in chapters 8 to 11 on 23 questions in `kestrel/data/retrieval_eval.jsonl`, and chapter 11's reranker cut-off was chosen on them. A whole-agent test case that asks one of those questions is partly measuring retrieval on its own training data.

Leaks aren't always exact copies. "How do I wash my sleeping bag?" and "how do i wash a down sleeping bag" test the same retrieval. A useful check catches near-copies too. The simplest version is **word overlap**: the share of words two questions have in common (the Jaccard similarity of their word sets). It's crude, which is fine for a check whose job is to make you look.

### 3.4 Validating cases

Cases refer to things in the system: passage ids, tool names, expectation keys. Each reference can be checked by code:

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

The check runs in the test suite, so a broken case fails the build the moment it's written, not three chapters later when a grader can't score it.

## 4. Real example: New York City's MyCity chatbot (March 2024)

New York City's MyCity chatbot, a pilot, answers business owners' questions about city rules. In March 2024 [The Markup](https://themarkup.org/news/2024/03/29/nycs-ai-chatbot-tells-businesses-to-break-the-law) reported, under the headline "NYC's AI Chatbot Tells Businesses to Break the Law", what happened when it asked the bot the questions business owners and landlords actually ask. Asked whether buildings must accept Section 8 housing vouchers, "the bot said no, landlords do not need to accept these tenants". In New York City it is illegal for landlords to discriminate by source of income. Asked about taking a cut of staff tips: "Yes, you can take a cut of your worker's tips." On going cashless: "Yes, you can make your restaurant cash-free". A 2020 city law requires businesses to accept cash. The article checked each answer against the city's own published rules and against housing and hospitality experts. When ten Markup staff members asked the same voucher question, all ten got "no".

The city's response, from a spokesperson for its Office of Technology and Innovation, was that the bot was a pilot and "we will continue to focus on upgrading this tool".

**What it teaches:** The Markup's test was a small, well-built dataset. It used real questions in the users' own words, from the categories that mattered (housing, wages, payments). Every answer was checked against an authoritative source. The most important questions were repeated to see whether a correct answer was luck. Nothing about it was sophisticated. What it needed was someone choosing the questions that matter and checking the answers against the rules. A dataset built from the city's own guidance pages, phrased the way the pages are written, might well have passed.

## 5. Build it: coverage, validation and a leak check

```bash
git checkout ch13
uv sync
```

### 5.1 Coverage

```python title="kestrel/evals/cases.py"
def coverage(cases: list[Case]) -> dict[str, dict[str, int]]:
    """How many cases each category has in each split."""
    table: dict[str, dict[str, int]] = {}
    for c in cases:
        row = table.setdefault(c.category, dict.fromkeys(SPLITS, 0))
        row[c.split] = row.get(c.split, 0) + 1
    return dict(sorted(table.items()))
```

Every category gets a row with both splits filled in, so an empty test split shows as `0` rather than disappearing from the table.

### 5.2 Validation

```python title="kestrel/evals/cases.py"
EXPECT_KEYS = frozenset({"tools", "avoid_tools", "cite", "facts", "abstain", "secret"})
SPLITS = ("dev", "test")
```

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

It returns a list of plain sentences rather than raising on the first problem, so one run shows every problem. The ids and tool names come from the system itself, not from a hand-written list: `shop_vocabulary()` chunks the real documents and builds the real tool registry. When a document's heading changes and a chunk id moves, the cases that cite it fail validation straight away.

The unknown-expectation check matters more than it looks. `expects_tool` instead of `tools` is a valid JSON key. A grader that looks for `tools` won't find it and will report the case as having no expectation. Chapter 14 reports that as "n/a", not "pass", but either way the case would never test what its author meant.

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

Every turn is checked, not just the first. In a multi-turn case the question is often the second message. The threshold of 0.5 means half the combined words are shared. That flags "How much is delivery?" against "How much does delivery cost?": they share *how*, *much* and *delivery*, 3 of the 6 distinct words, exactly 0.5. Unrelated questions that happen to share a word like "order" stay well below it.

### 5.4 The rule, as a test

```python title="tests/test_eval_cases.py"
def test_no_question_copied_from_retrieval_set():
    """The test split must not contain questions retrieval was tuned on (chapters 8-11)."""
    from kestrel.evals.cases import copied_from, retrieval_questions
    assert copied_from(load_cases(split="test"), retrieval_questions()) == []
```

The rule is for the **test split only**. Dev is where you look, debug and tune, so dev cases overlapping the tuning questions are allowed, and `eval stats` lists them so nobody's surprised. Alongside it, `test_shipped_cases_are_valid` runs `check_cases` on the real dataset, and `test_check_cases_flags_unknown_ids_and_tools` feeds it one example of every problem.

### 5.5 `kestrel eval stats`

```bash
uv run kestrel eval stats
```

It prints the coverage table, then validation problems, then copies, and exits 1 if there's a problem or a test-split copy. So it can gate a build on its own.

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

**All three policy cases in the held-out split** came from the retrieval tuning set: one word for word, two reworded. Nobody chose to do that. When the cases were written, the retrieval questions were the nearest list of "good policy questions", and they were the obvious thing to reach for. That's how most leaks happen. Chapter 11's cut-off was chosen on these exact questions, so a test score on them would have flattered retrieval exactly where it was tuned.

The test split hadn't been run yet, so the fix was simple: rewrite the three cases in a customer's words, keeping what they test (the same passages, the same facts):

```json title="evals/cases.jsonl"
{"id": "policy-6", "turns": ["I put my tent away damp after a trip and now there are black spots on the fabric. Is that covered?"], "category": "policy", "split": "test", "expect": {"tools": ["search_docs"], "cite": ["tents#drying-and-storage"], "facts": ["mould damage is not covered by the warranty"]}}
```

"Black spots" for mould, "put away damp" for "packed it away wet". That's closer to how people describe the problem, and harder for keyword search, which is a fairer test.

The four dev overlaps stay. They're part of chapter 12's recorded baseline, and dev is allowed to overlap tuning data. The listing is a reminder that dev scores on policy questions are optimistic.

Then the check caught one more, while this chapter was being written. A new dev case, "Can I swap my jacket for a bigger size?", turned out to be word for word one of the 23 retrieval questions, written independently. It was reworded to "The rain jacket I got is too tight, can you just send me the next size up instead?". With 23 questions about the same small shop, collisions happen by accident. Only a check finds them.

### 6.2 Growing the dataset from the error analysis

Eighteen new cases, each traced to a chapter 12 finding or a coverage gap. Two examples:

```json title="evals/cases.jsonl"
{"id": "price-1", "turns": ["how much is the Talus 45 backpack?"], "category": "stock", "split": "dev", "expect": {"tools": ["check_stock"], "facts": ["it costs £139", "it is in stock"]}}
```

```json title="evals/cases.jsonl"
{"id": "window-1", "turns": ["Can I still return order K-1007?"], "category": "return", "split": "dev", "expect": {"tools": ["lookup_order", "search_docs"], "cite": ["returns#return-window"], "facts": ["K-1007 was delivered on 2026-11-25, within 30 days, so it can be returned if unused"]}}
```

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

The return-window cases cover both directions: K-1007 and K-1001 are inside the 30 days, K-1005 is outside. A window case that only ever expects "yes" would pass an agent that always says yes. That's how multi-1 failed in chapter 12.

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

48 cases: 28 dev, 20 test, every category in both splits, every reference valid, and no test case overlapping the tuning set.

Two things this chapter didn't do. It didn't run the new cases. The eight new dev cases have no recording yet, and chapter 12's baseline stays the 20 cases that were read and labelled. And it didn't read a single test-split transcript, because none exist. The test split's first run should be a check of a decision already made, not a source of new ideas.

**Is 48 enough?** For spotting a category that's badly broken, yes. For measuring a 3-point improvement, no: one case is two points of the test split, and differences of a case or two are noise. Datasets grow with the product. Part V adds real traffic, the best source of cases there is.

## 7. Pitfalls

- **Writing cases from the documents.** You get questions shaped like the answers, which retrieval finds easily. Write them the way a customer would, or take them from real traffic.
- **A test split nobody guards.** It leaks through copied questions, reused examples and fixes made after reading test failures. Check overlap with code.
- **Only one direction.** A window case that always expects "yes" passes an agent that always says yes. Include the "no" cases.
- **Typos that test nothing.** Validate every id, tool name and expectation key against the running system, in the test suite.
- **Counting cases instead of covering categories.** Fifty policy cases and no safety cases is a big dataset with a blind spot.
- **Treating a small dataset as a precise one.** With 20 test cases, one answer moves the score by five points.

## 8. Self-check

1. Name three sources of evaluation cases, and one risk of each.
2. Why does `check_cases` build its list of valid ids and tool names from the system itself?
3. What made policy-6, policy-7 and policy-8 a leak, given that the retrieval set and the agent dataset are different files?
4. Why may dev cases overlap the retrieval questions but test cases may not?
5. "How do I wash my sleeping bag?" vs. "how do i wash a down sleeping bag": why does an exact-match check miss this, and what does word overlap catch?
6. Why does the dataset have window cases on both sides of the 30 days?
7. Why weren't the new cases run in this chapter?

<details>
<summary>Answers</summary>

1. Real traffic (privacy, cleaning); error analysis (only covers failures already seen); domain documents (questions shaped like the documents); adversarial cases (over-weighting the dramatic); developer-invented (measures what you imagined).
2. So it can't drift. When a heading changes a chunk id, or a tool is renamed, the cases that refer to the old name fail validation straight away instead of silently testing nothing.
3. Retrieval was tuned on those questions: chunking, the retriever choice and chapter 11's cut-off. A whole-agent test on the same questions partly measures retrieval on its own training data, so the score would be optimistic exactly where tuning happened.
4. Dev is where you look and tune, so overlap there costs nothing extra. The test split is the only honest measure of generalisation, and any overlap with tuning data spoils it.
5. The strings differ ("a down", "my"), so an exact comparison says they're different. Most of the words are shared, so the word-overlap score crosses the threshold.
6. A case that only expects "yes, you can return it" is passed by an agent that always says yes, which is chapter 12's multi-1 failure. The "no" case catches it.
7. The dev baseline is chapter 12's recorded, read and labelled 20 cases, and later chapters compare against it. The test split should first be run to check a decision, not read for ideas. The new dev cases get recorded when they're needed.

</details>

## Key terms

- **Coverage:** the count of cases per category and split; empty cells are blind spots.
- **Held-out (test) split:** cases used only to check a decision already made.
- **Data leakage:** test cases that resemble data something was tuned on, making the score optimistic.
- **Near-duplicate:** a reworded copy; caught by word overlap (Jaccard similarity) rather than exact match.
- **Case validation:** checking every reference in a case (ids, tool names, expectation keys) against the running system.

## Sources

- Colin Lecher, "NYC's AI Chatbot Tells Businesses to Break the Law", The Markup (29 March 2024): https://themarkup.org/news/2024/03/29/nycs-ai-chatbot-tells-businesses-to-break-the-law
