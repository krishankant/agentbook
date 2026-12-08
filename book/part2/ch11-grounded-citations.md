# 11 · Grounded answers and citations

> **In this chapter:** what makes an answer *grounded*; why citations are worth having even though a model can cite badly; how to check citations mechanically (does every cited passage exist, and was it actually retrieved?); and when to say "I don't know" instead of answering from weak passages. Kestrel gets system prompt version 3, which requires a citation for every policy fact, a citation checker that flags invented or missing citations and removes invented ones before the customer sees them, and a score cut-off that turns weak reranker results into "nothing found". The chapter ends Part II with a recap of everything Kestrel now does.
>
> **Code:** `git checkout ch11`

---

## 1. The idea in one sentence

**An answer is grounded when every claim in it is supported by a passage the system actually retrieved, so the agent must cite the passage behind each policy fact, code must check that every citation points at something that was really retrieved, and when retrieval found nothing that answers the question the agent must say so rather than fill the gap.**

Chapters 7 to 10 were about getting the right passage *to* the model. This chapter is about what the model does with it, and about checking, because Kestrel's own runs have already shown a model ignoring the search tool, answering from general knowledge, and guessing.

## 2. An analogy: footnotes in a report

A good analyst's report puts a footnote after every claim that came from a source. The footnotes do three jobs:

- **The reader can check.** "Used sleeping bags can't be returned [returns#used-items]" can be verified in seconds.
- **The writer is disciplined.** Having to find a footnote for every claim stops you writing the ones you can't support.
- **An editor can audit mechanically.** Without reading the sources, an editor can still catch a footnote that points to a document not in the bibliography.

**Where the analogy breaks down:** an analyst who footnotes a source has usually read it. A model can produce a perfectly formatted citation to a passage it never saw, or cite a real passage that doesn't say what the sentence claims. Kestrel's checker catches the first kind mechanically. The second kind, a real citation for an unsupported claim, needs a grader that reads both, which is Part III's job.

## 3. The general architecture

### 3.1 Grounding

A **grounded** answer contains only claims that are supported by the retrieved passages. The opposite, a fluent claim with no support, is what people usually call a **hallucination**. In a support agent it's the Air Canada failure from chapter 7: a policy that sounds right and isn't yours.

Grounding has three requirements, and each is enforced in a different place:

| Requirement | Enforced by | Kestrel |
| --- | --- | --- |
| The right passages were retrieved | Retrieval (ch. 7–10) and its test set | hybrid search, optional reranking |
| The answer uses only those passages, and says so when they don't answer | The prompt; checked by evals | `system@v3.md`; Part III |
| Every claim can be traced to a passage | Citations, checked by code | `check_citations` |

### 3.2 Citations that can be checked

For a citation to be checkable by code it needs an identifier the system controls. Kestrel already has one: chapter 8's stable chunk ids. The model is told to cite like `[returns#used-items]`, using only ids that `search_docs` returned. Then a checker can verify three things mechanically:

```mermaid
flowchart LR
    A["model's answer"] --> X["extract [doc#section] citations"]
    T["transcript:<br/>search_docs results"] --> R["ids actually retrieved"]
    X --> C{"check"}
    R --> C
    C -->|"cited id never retrieved"| U["UNKNOWN<br/>remove from the answer, log it"]
    C -->|"search returned passages,<br/>answer cites none"| N["UNCITED<br/>log it"]
    C -->|"all cited ids retrieved"| OK["ok"]
```

- **Unknown citations** (an id no search returned) are invented. They are removed before the customer sees the answer, because a citation looks like proof, and an invented proof is worse than none.
- **Uncited answers** (the search returned passages, but the answer cites none) may be fine ("I couldn't find that"), or may be a model answering from general knowledge. They are flagged, not blocked.
- **Ok** means every citation points at a retrieved passage. It does *not* mean the passage supports the sentence. That needs reading both, and Part III builds a grader for it.

### 3.3 Knowing when you don't know

Retrieval always has nearest neighbours (chapter 9). If weak results are handed to the model as if they were answers, it will often build an answer from them. Two defences, at two levels:

1. **A score cut-off in the tool.** Results below a threshold are dropped, so the model is told "nothing found" instead of handed three irrelevant passages. This only works with scores that separate well; chapter 10 showed the reranker's do and cosine scores don't.
2. **An instruction to the model:** if the passages don't answer the question, say so and offer a person. This catches what the threshold misses: on-topic passages that don't answer, such as the rain-jacket sizing section for a question about exchanges.

## 4. Real example: citations to cases that don't exist (2023)

In *Mata v. Avianca*, a personal-injury case in the US District Court for the Southern District of New York, the plaintiff's lawyers filed a brief whose legal precedents had been produced with ChatGPT. As summarised in the [case's Wikipedia article](https://en.wikipedia.org/wiki/Mata_v._Avianca,_Inc%2E), the brief "contained numerous fake legal cases involving fictitious airlines with fabricated quotations and internal citations". The airline's lawyers told the court they were "unable to locate" several of the cases; the court couldn't find them either and ordered copies. The lawyers went back to ChatGPT, which assured them the cases "indeed exist" and "can be found in reputable legal databases such as LexisNexis and Westlaw." On 22 June 2023, Judge P. Kevin Castel fined the lawyers and their firm $5,000. [Simon Willison's account](https://simonwillison.net/2023/May/27/lawyer-chatgpt/) from the time walks through the filings.

**What it teaches:** a citation is only worth something if it is checked against the real source. The fake cases had every outward sign of a citation: names, reporters, page numbers, quotations. The check that would have caught them was mechanical: look each one up. And asking the same model "are these real?" was not a check at all. Kestrel's citation checker does the mechanical lookup on every answer: every cited id must be one that `search_docs` actually returned in this conversation, or it is removed and logged.

## 5. Build it: prompt v3, a citation checker, and a cut-off

```bash
git checkout ch11
uv sync
```

### 5.1 System prompt version 3

```diff
-- For any question about policies (returns, refunds, warranty, shipping), sizing or product care and safety, use search_docs first and answer only from what it returns. If it finds nothing that answers the question, say you don't know and offer a person.
+- For any question about policies (returns, refunds, warranty, shipping), sizing or product care and safety, use search_docs first and answer only from what it returns.
+- After each sentence that states a policy or a product fact from search_docs, cite the passage it came from by its id in square brackets, like [doc#section], for example [returns#used-items]. Only cite ids that search_docs returned. Never write a policy fact without a citation.
+- If the passages search_docs returned do not answer the question, say plainly that you couldn't find it in the shop's policies and offer to pass the customer to a person. Do not fill the gap from general knowledge.
```

The citation format matches the ids in `search_docs` results exactly, with one example. A format the model must invent (page numbers, footnote numbers) would be harder to check and easier to get wrong.

### 5.2 The checker

```python title="kestrel/knowledge/citations.py"
"""Citations: check that an answer cites passages that were really retrieved."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from kestrel.types import Message

CITATION = re.compile(r"\[([a-z0-9-]+#[a-z0-9-]+)\]")


@dataclass(frozen=True)
class CitationCheck:
    cited: list[str]       # every id the answer cites, in order
    unknown: list[str]     # cited ids that no search in the conversation returned
    uncited_answer: bool   # passages were retrieved, but the answer cites none of them

    @property
    def ok(self) -> bool:
        return not self.unknown and not self.uncited_answer


def extract_citations(text: str) -> list[str]:
    return list(dict.fromkeys(CITATION.findall(text)))  # in order, without repeats


def retrieved_ids(messages: list[Message]) -> set[str]:
    """Ids of every passage search_docs returned anywhere in the conversation."""
    search_calls = {c.id for m in messages for c in m.tool_calls if c.name == "search_docs"}
    ids: set[str] = set()
    for m in messages:
        for r in m.tool_results:
            if r.tool_call_id in search_calls and not r.is_error:
                try:
                    hits = json.loads(r.content).get("results", [])
                except json.JSONDecodeError:  # e.g. cut at the tool's size limit: its ids can't be read
                    continue
                ids.update(hit["id"] for hit in hits)
    return ids


def check_citations(answer: str, retrieved: set[str]) -> CitationCheck:
    cited = extract_citations(answer)
    unknown = [c for c in cited if c not in retrieved]
    return CitationCheck(cited, unknown, uncited_answer=bool(retrieved) and not cited)


def strip_citations(text: str, ids: list[str]) -> str:
    for i in ids:
        text = re.sub(r"\s*\[" + re.escape(i) + r"\]", "", text)
    return text
```

- **`extract_citations`** finds every `[doc#section]` in the answer, in order, without repeats.
- **`retrieved_ids`** reads the transcript: it finds every `search_docs` call, then the matching results (by tool-call id), and collects the passage ids. Results from other tools, and error results, are ignored. So is a result that isn't valid JSON: chapter 7's whole-document results were cut at the tool's 4,000-character limit, and a saved conversation from then still contains them. It scans the whole conversation, so citing a passage retrieved two turns ago is fine.
- **`check_citations`** compares the two. **`strip_citations`** removes named citations, and the space before them, from the text.

Everything here is deterministic string and JSON handling: no model is involved, so it runs on every answer at no cost.

### 5.3 Using it in the CLI

```python title="kestrel/cli.py"
def _show(result, verbose: bool = False) -> str:
    text = result.text
    check = check_citations(text, retrieved_ids(result.messages))
    if check.unknown:  # never show the customer a citation to a passage nobody retrieved
        text = strip_citations(text, check.unknown)
    if verbose and (check.cited or check.uncited_answer):
        print(_citation_line(check))
    if result.stopped == "done":
        return text
    return f"{text}\n[stopped: {result.stopped} after {result.steps} steps]".lstrip()


def _citation_line(check: CitationCheck) -> str:
    if check.unknown:
        return f"citations: UNKNOWN {', '.join(check.unknown)} (removed from the answer)"
    if check.uncited_answer:
        return "citations: none, although search_docs returned results"
    return f"citations: ok ({', '.join(check.cited)})"
```

Every answer goes through `_show`. Unknown citations are always removed from what the customer sees. With `--verbose`, the check is printed as one line: `citations: ok (...)`, `citations: UNKNOWN ... (removed from the answer)`, or `citations: none, although search_docs returned results`. In Part V the same check feeds a metric and a log line, so a rise in invented citations shows up on a dashboard.

### 5.4 Saying "nothing found"

`search_tool` gains a `min_score`:

```python title="kestrel/tools.py"
def search_tool(retriever: Retriever, k: int = 3, min_score: float | None = None) -> Tool:
    """search_docs: look up the shop's policies and product guides.

    Results scoring below `min_score` are dropped, so a search that found nothing
    convincing says "nothing found" instead of handing the model weak passages.
    """

    def search_docs(query: str) -> str:
        hits = retriever.search(query, k=k)
        if min_score is not None:
            hits = [h for h in hits if h.score >= min_score]
        if not hits:
            return json.dumps({"results": [], "note": f"nothing found for {query!r}"})
        return json.dumps({"results": [{"id": h.id, "title": h.title, "text": h.text} for h in hits]})

    return Tool(ToolSpec(
        "search_docs",
        "Search Kestrel's policies and product guides (returns, refunds, warranty, shipping, sizing, "
        "product care and safety). Use it for any question about how the shop works or how to use a product.",
        _object({"query": {"type": "string", "description": "What to look for, in plain words"}}, ["query"]),
    ), search_docs)
```

And `build_agent` sets it, only for the reranker:

```python title="kestrel/cli.py"
SYSTEM = load_prompt("system@v3")
RERANK_MIN_SCORE = -6.0  # from the scores measured in chapter 11; see the chapter before changing it


def build_agent(model, store: Store | None = None, session_id: str = "s-ask", verbose: bool = False,
                hooks: Hooks | None = None, settings: Settings | None = None) -> Agent:
    if store is None:  # a one-off question gets a throwaway store
        store = SQLiteStore(Path(tempfile.mkdtemp()) / "ask.db")
    settings = settings or load_settings()
    retriever = make_retriever(settings)
    # Only the reranker's scores separate "no answer" from "answer" well enough to cut on (chapter 11).
    min_score = RERANK_MIN_SCORE if settings.retriever == "rerank" else None
    tools = store_tools(Shop.load(), store, session_id).with_tools(search_tool(retriever, min_score=min_score))
    return Agent(model, tools, SYSTEM,
                 context_budget=settings.context_budget, hooks=hooks,
                 on_step=_printer if verbose else (lambda kind, data: None))
```

Why −6.0? Section 6.1 shows the measurement, and its limits.

### 5.5 The fake model cites too

The fake model now answers a `search_docs` result the way the prompt asks: the first sentence of the first passage, with its id. When nothing was found, it says so and offers a person:

```python title="kestrel/models/fake.py"
NOT_FOUND = "I couldn't find that in our policies. Would you like me to pass you to a person?"


def _report(messages: list[Message], last: Message) -> str:
    """After search_docs: the first result's first sentence, cited. After other tools: their results."""
    searches = {c.id for m in messages for c in m.tool_calls if c.name == "search_docs"}
    result = last.tool_results[0]
    if result.tool_call_id in searches and not result.is_error:
        try:
            hits = json.loads(result.content).get("results", [])
        except json.JSONDecodeError:  # cut at the tool's size limit: fall back to reporting it as text
            hits = None
        if hits == []:
            return NOT_FOUND
        if hits:
            passage = hits[0]["text"].split(": ", 1)[-1]  # drop the "Title > Heading:" prefix
            first_sentence = re.split(r"(?<=[.!?])\s", passage, maxsplit=1)[0]
            return f"{first_sentence} [{hits[0]['id']}]"
    return "Here is what I found: " + "; ".join(r.content for r in last.tool_results)
```

### 5.6 Tests

```bash
uv run pytest -q
```

```
........................................................................ [ 84%]
...........................                                              [100%]
171 passed in 0.82s
```

New tests cover extracting citations without repeats, flagging an unknown citation, flagging an uncited answer after a search, not flagging an order answer when no search happened, and collecting ids from a transcript. That last one must ignore other tools' results, error results and a result cut short at the size limit. Other tests check removing only the named citations, the score cut-off in `search_tool`, and the fake's cited and not-found answers, and that it doesn't crash on a cut-short result. The CLI tests check that `--verbose` prints the check, that an invented citation is removed from what the customer sees and reported, and that an uncited answer is flagged.

### 5.7 Run it

```bash
uv run kestrel ask --verbose "can I return a sleeping bag I've used once?"
```

```
→ tool search_docs {"query": "can I return a sleeping bag I've used once?"}
← {"results": [{"id": "returns#used-items", "title": "Used items", "text": "Returns and refunds > Used items: We cannot accept returns of items that have been u...
citations: ok (returns#used-items)
We cannot accept returns of items that have been used outdoors, with one exception: faulty items are covered by our warranty instead (see the warranty policy). [returns#used-items]
```

The citation is ok: the cited passage was retrieved. Now read the answer as the customer would. It is cited, accurate as far as it goes, and *it doesn't answer the question*. The sleeping-bag exception is the passage's *second* sentence; the fake model only quotes the first. "Citations ok" means the provenance is real, not that the answer is right or complete. That gap is what an LLM grader in Part III measures.

## 6. Walk-through: the cut-off, and three live questions

### 6.1 Choosing the cut-off

The top reranker score for every question in the test set, highest first, labelled by whether the top passage was right, wrong, or the question had no answer in the documents:

```python
from kestrel.cli import make_retriever
from kestrel.config import load_settings
from kestrel.knowledge.evalset import load_evalset

retriever = make_retriever(load_settings({"KESTREL_EMBEDDER": "fastembed", "KESTREL_RETRIEVER": "rerank"}))
rows = []
for case in load_evalset():
    top = retriever.search(case.question, k=1)[0]
    right = top.id in case.expected
    kind = "no answer" if not case.expected else ("right" if right else "wrong")
    rows.append((top.score, kind, case.question))
for score, kind, q in sorted(rows, reverse=True):
    print(f"{score:7.2f}  {kind:9}  {q}")
```

```
   8.89  right      Can I return a sleeping bag I've used once?
   8.69  right      How do I wash my sleeping bag?
   8.44  right      How much does delivery cost?
   7.90  right      How long is the warranty on tent poles?
   6.82  right      Can I take my stove fuel on a plane?
   5.85  right      How many days do I have to send something back?
   5.69  right      Which size backpack fits a 46 cm back?
   3.76  right      Can you send gas canisters to Belfast?
   3.18  right      How do I get my money back?
   2.67  wrong      When will I get my refund?
   2.64  right      My tent got mouldy after I packed it away wet, will you replace it?
   2.40  right      My order shows delivered but nothing arrived
   2.17  right      I put my tent up in the living room, can I still return it?
   1.63  right      I melted my groundsheet next to the stove, is that covered?
   1.60  right      What does the comfort temperature mean?
   0.30  right      Is it safe to cook in my tent porch when it's raining?
  -1.00  wrong      Can I swap my jacket for a bigger size?
  -2.05  right      The clicker that lights my burner has stopped sparking
  -2.18  wrong      Can I come and pick my order up in person?
  -3.92  right      Water is dripping on the inside of my shelter in the morning, is it broken?
  -5.94  wrong      Do you ship to France?
  -8.03  no answer  Do you sell kayaks?
 -11.14  no answer  What is the weather forecast for Snowdon this weekend?
```

A cut-off at −6.0 keeps every question whose top passage was right (the lowest is −3.92) and removes both no-answer questions. It also shows what the cut-off *can't* do. "When will I get my refund?" got a wrong top passage with a comfortable 2.67, and "Do you ship to France?" scraped through at −5.94 with a wrong one. Scores tell you how confident the reranker is, not whether it's right.

Be honest about how much this measurement supports. The threshold was chosen by looking at these 23 questions and then judged on the same 23, which flatters it. Only *two* questions have no answer, so "removes all no-answer questions" means "removes both". It is a starting point, written into the code with a comment pointing here, and Part III's larger test set (with many more questions the documents can't answer) is where it gets re-checked. The default `hybrid` retriever has no cut-off at all, because its scores (RRF ranks) carry no information about absolute relevance; there, the prompt's "say you couldn't find it" is the only defence.

### 6.2 Three live questions

Three questions on a real model, Qwen 3.5 4B on Ollama, with real embeddings and the reranker. One the documents answer, one paraphrase, and one they don't answer. These are real runs, reported as they happened.

```bash
KESTREL_PROVIDER=ollama KESTREL_EMBEDDER=fastembed KESTREL_RETRIEVER=rerank uv run kestrel ask --verbose "How do I wash my sleeping bag?"
```

**Answered from the documents** (44 seconds):

```
→ tool search_docs {"query": "washing sleeping bag care"}
← {"results": [{"id": "sleeping-bags#washing", "title": "Washing", "text": "Sleeping bags: choosing and caring > Washing: Wash a sleeping bag only when it is dirty, ...
citations: ok (sleeping-bags#washing)
To wash your sleeping bag, only do it when it's actually dirty—ideally once per season at most. Use a front-loading machine on a gentle 30°C cycle with a down-specific or technical detergent. Never use fabric softener. After washing, tumble dry on low heat with two clean tennis balls to help break up any clumps; this can take 2–3 hours in total. Do not dry-clean your sleeping bag. [sleeping-bags#w...
```

(The answer is cut here for width.) Every fact is from the passage, the model wrote its own query, and the citation checks out. It didn't cite after *each* sentence as the prompt asked, only once at the end; with a single source that's harmless, and it's the kind of instruction-following gap Part III measures across many answers. Note "2–3 hours in total": the passage says drying a *down* bag takes two to three hours. A small loss of precision, which a citation check can't see.

**The paraphrase** (15 seconds): "The clicker that lights my burner has stopped sparking".

```
I'm sorry to hear your headlamp isn't working properly. Could you please tell me which specific item you're referring to? Also, when was the last time you ordered it, so I can check your order history?
```

No search at all, and a wrong guess: a headlamp. Chapter 10's reranker would have put the igniter section first with a nine-point lead, but retrieval only helps if the model calls it. The prompt says to search for product care questions; the model didn't recognise this as one. The citation check printed nothing, correctly: no search, so nothing to check. This is the failure that only an end-to-end evaluation can catch: does the agent search when it should? That is Part III's first measurement.

**Not in the documents** (50 seconds): "Can I pay for my order in instalments?"

```
→ tool search_docs {"query": "installments payment"}
← {"results": [], "note": "nothing found for 'installments payment'"}
→ tool handoff {"summary": "Customer is asking about paying for orders in instalments, which isn't covered in our existing policies."}
← {"handoff_id": "H-0001", "status": "a person will reply by email within one working day"}
I've passed your question about instalment payments to a human support specialist. They'll be in touch via email within one working day.
```

The cut-off worked: the reranker's best candidates all scored below −6, so the model was told "nothing found" instead of being handed the FAQ about discounts. It did exactly what the prompt asks, and handed over to a person rather than inventing a payment policy. It went one step further than the prompt, handing off without asking the customer first. Whether that's what Kestrel wants is a product decision, and chapter 21's approval rules are where such decisions become code.

Three questions: one grounded and cited, one not searched at all, one honestly not answered. The citation checker can only see the first kind of failure, an invented or missing citation. Seeing the others needs measurements across many conversations, which is where Part III begins.

## 7. Part II recap: Kestrel's knowledge

```mermaid
flowchart TB
    subgraph INDEX["index time: kestrel index (ch. 8, 9)"]
        direction LR
        D["kestrel/data/docs/*.md<br/>8 documents"] --> PA["parse by heading"]
        PA --> CH["40 chunks<br/>stable ids, heading prefix"]
        CH --> BMI[("BM25 term counts<br/>(built in memory)")]
        CH --> VI[("vector index<br/>bge-small, fingerprinted")]
    end
    subgraph QUERY["query time: search_docs (ch. 7, 10, 11)"]
        Q["the model's search query"] --> BM["BM25 top 10"]
        Q --> VS["vector top 10"]
        BM --> F["fusion (RRF)<br/>default: hybrid"]
        VS --> F
        F --> RR["rerank + cut-off<br/>optional: KESTREL_RETRIEVER=rerank"]
        RR --> P["selected passages"]
        F -->|"without rerank"| P
    end
    BMI --> BM
    VI --> VS
    P --> M["model + system@v3<br/>cite every policy fact"]
    M --> CC["citation check<br/>unknown removed, uncited flagged"]
    CC --> U["answer with citations"]
    classDef optional stroke-dasharray: 6 4
    class RR optional
```

*Figure: Kestrel's retrieval pipeline at `ch11`. In words: at index time the eight documents are split at their headings into 40 chunks with stable ids. BM25 term statistics are computed from them, and each chunk is embedded into a vector index that is rebuilt only when the documents or the model change. At query time, the model's search query goes to BM25 and to vector search, and the two top-10 lists are fused with reciprocal rank fusion. Optionally (the dashed box), a cross-encoder re-scores the fused candidates and drops weak ones. The selected passages go to the model, whose answer must cite them, and a citation checker removes citations to passages that were never retrieved. The single-method retrievers (`keyword`, `bm25`, `vector`) skip fusion and are kept for comparison.*

| Chapter | What it added | What the measurements said |
| --- | --- | --- |
| 7 | 8 documents; naive keyword search over whole documents; `search_docs`; prompt v2 | one search = 1,100 tokens, truncated; a live model sometimes didn't search |
| 8 | heading-aware chunking; stable ids; a 23-question test set; recall@k | a third of the tokens; recall alone favours big chunks |
| 9 | embedders (hash, bge-small); vector search; a fingerprinted index; `kestrel index` | recall@3 0.86 → 0.95; one question lost; cosine scores don't separate "no answer" |
| 10 | BM25; RRF hybrid; cross-encoder reranking; `KESTREL_RETRIEVER`; `kestrel search` | recall@1 0.52 → 0.81; hybrid wins on exact terms, loses one paraphrase; rerank adds ~120 ms |
| 11 | prompt v3 with citations; a citation checker; a reranker cut-off | provenance can be checked mechanically; correctness and "did it search?" can't |

To run Kestrel with everything from this part:

```bash
KESTREL_EMBEDDER=fastembed uv run kestrel index
KESTREL_PROVIDER=ollama KESTREL_EMBEDDER=fastembed KESTREL_RETRIEVER=rerank uv run kestrel chat --verbose
```

**You can now** answer a policy question from the shop's own documents and show which passage the answer came from, choose a retriever and measure it with recall@k, and check every citation mechanically. On the [architecture map](../index.md#the-whole-system-on-one-page), that is the retrieval box and `search_docs`.

**The problem that remains:** the flaw ledger is unchanged in this part: four planted flaws, waiting for Parts IV and V. What Part II added is a set of *quality* questions that the runs raised and no unit test can answer. Does the agent search when it should? Do the answers say what the passages say? How often does it hand off when it shouldn't? Part III turns those questions into measurements: a baseline, a test set for the whole agent, code graders, an LLM grader checked against human judgement, and a gate in CI.

## 8. Pitfalls

- **Citations without checking.** A formatted citation proves nothing until it's matched against what was retrieved.
- **Asking the model whether its citations are real.** That's the *Mata v. Avianca* mistake. Check in code.
- **Treating "citations ok" as "answer correct".** It means the provenance is real. Whether the passage supports the sentence needs a grader.
- **A threshold from a handful of examples, trusted forever.** Write down where it came from, and re-check it on a bigger set.
- **A cut-off on scores that don't separate.** Cosine similarity and RRF scores make poor thresholds; reranker scores are better, not perfect.
- **Blocking every uncited answer.** "I couldn't find that" is uncited and correct. Flag and measure; don't block blindly.

## 9. Self-check

1. What three things must be true for an answer to be grounded, and which of them can code check?
2. Why are unknown citations removed from the customer's answer, rather than just logged?
3. The fake model's sleeping-bag answer passed the citation check. What's wrong with it?
4. How was the −6.0 cut-off chosen, and what are two reasons to distrust it?
5. Why does the default `hybrid` retriever have no cut-off?
6. In the "clicker" run, the citation check printed nothing. Was that a failure of the checker?

<details>
<summary>Answers</summary>

1. The right passages were retrieved; the answer uses only them (or says it can't answer); every claim is traceable to a passage. Code can check the traceability part, that cited ids were retrieved, but not whether a passage supports a sentence or whether retrieval was right.
2. A citation looks like evidence; showing the customer one that points at nothing is a false proof, worse than an uncited sentence.
3. It cites the first sentence of the right passage, which states the general rule, and omits the second sentence, which is the sleeping-bag exception the customer asked about. Provenance is fine; the answer is incomplete.
4. By listing the top reranker score for all 23 test questions and picking a value below every right answer and above both no-answer questions. It was chosen and judged on the same questions, and there were only two no-answer questions.
5. Its scores are reciprocal-rank-fusion sums that depend only on positions, not on how relevant anything is, so no threshold on them means "nothing relevant".
6. No. The model never called `search_docs`, so there were no citations to check. The failure was the model's decision not to search, which needs an end-to-end evaluation to catch.

</details>

## Key terms

- **Grounded answer:** an answer whose claims are all supported by retrieved passages.
- **Hallucination:** a fluent claim with no support in the sources (or the facts).
- **Citation:** a reference from a claim in the answer to the passage that supports it; here a chunk id in square brackets.
- **Provenance check:** verifying that each citation points at a passage that was actually retrieved.
- **Abstention:** declining to answer ("I couldn't find that") when the retrieved passages don't support an answer.
- **Score cut-off:** a minimum retrieval score below which results are treated as "nothing found".

## Sources

- Wikipedia, "Mata v. Avianca, Inc.": https://en.wikipedia.org/wiki/Mata_v._Avianca,_Inc%2E
- Simon Willison, "Lawyer cites fake cases invented by ChatGPT, judge is not amused" (27 May 2023): https://simonwillison.net/2023/May/27/lawyer-chatgpt/
- Anthropic, "Reduce hallucinations" (guidance on grounding answers in quotes and letting the model say it doesn't know): https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/reduce-hallucinations
