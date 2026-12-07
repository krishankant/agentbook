# 8 · Parsing and chunking the shop's documents

> **In this chapter:** why retrieval returns *passages*, not documents; how to parse documents into sections and cut sections into chunks that make sense on their own; what chunk size and overlap trade; and how to measure retrieval with a small test set instead of trusting a few examples. Kestrel's documents become 40 chunks with stable ids, `search_docs` returns sections instead of whole files, and the book gains a 23-question retrieval test set used for the rest of Part II. The numbers do not all go the way you might expect, and the chapter explains why.
>
> **Code:** `git checkout ch08`

---

## 1. The idea in one sentence

**Retrieval should return the smallest piece of text that answers the question and still makes sense on its own, so documents are cut into chunks along their natural structure, each chunk carries its own context and a stable id, and every change to how you chunk is judged by measurements on a fixed set of questions.**

Chapter 7 ended with three problems: a single search cost 1,100 tokens, got truncated at the tool's size limit, and once slowed a local model past its timeout. All three have the same cause, which is returning whole documents. This chapter fixes the cause and builds the measuring stick the next three chapters need.

## 2. An analogy: index cards from a manual

Imagine turning the shop's binder into a box of index cards for the help desk.

- **One card per topic,** cut where the binder already changes topic: at its headings. A card that starts mid-sentence or mixes the warranty with stove safety is useless.
- **Each card is headed with where it came from:** "Returns and refunds > Used items". A card that says only "they cannot be returned once used" doesn't say *what* can't be.
- **Cards for long topics overlap a little,** so a sentence that spans the cut appears on both.
- **Each card has a reference number,** so you can cite it and check it later.
- **And you test the box:** pick twenty real customer questions, see whether the right card comes out, and count.

**Where the analogy breaks down:** a person reading cards can follow a "see the warranty policy" note to another card. A retriever returns only what scored well. Cross-references in your documents become dead ends unless the referenced passage is retrieved too.

## 3. The general architecture

### 3.1 The ingestion pipeline

```mermaid
flowchart LR
    F["source files<br/>Markdown, HTML, PDF..."] --> P["parse<br/>to text + structure"]
    P --> S["split into sections<br/>at headings"]
    S --> C["cut long sections<br/>into chunks, with overlap"]
    C --> E["enrich<br/>title > heading prefix,<br/>stable id, metadata"]
    E --> I[("index<br/>keyword now,<br/>vectors in ch. 9")]
```

1. **Parse.** Get clean text and its structure out of the source format. Markdown is the easy case: the structure is in the `#` lines. HTML needs boilerplate (menus, footers, cookie banners) removed; PDFs need text extraction, which can scramble columns, tables and headers. Whatever the format, the goal is the same: text, plus where the headings are.
2. **Split into sections** at the headings. Authors already grouped related sentences under headings; that is free, high-quality chunking.
3. **Cut long sections** into chunks of at most a fixed size, with an **overlap**: the last few words of one chunk are repeated at the start of the next, so a sentence spanning the cut is whole in at least one chunk.
4. **Enrich** each chunk: prefix the document title and heading so the chunk makes sense alone, and give it an **id** that stays the same between runs (needed for citations in chapter 11 and for the test set below).

### 3.2 The size trade-off

| Chunks too large | Chunks too small |
| --- | --- |
| Each result costs many tokens | A sentence loses the context that gives it meaning ("they cannot be returned") |
| The answer is buried among unrelated text | An answer split across chunks needs several to come back together |
| Fewer results fit in the context | More results needed for the same coverage |
| An embedding (ch. 9) of a long chunk blurs several topics into one | Many near-duplicate fragments compete for the top places |

There is no universally right size. Common starting points are a few hundred tokens; Kestrel uses at most 120 words (about 160 tokens) with 20 words of overlap, because its sections are short and specific. The way to choose is the subject of section 3.4: measure.

### 3.3 What else to keep with a chunk

- **The heading path** inside the text ("Returns and refunds > Used items: ..."), because the model and the retriever both see only the chunk.
- **A stable id**, built from the source and the heading (`returns#used-items`), not from a counter or a random number. Insert a section above it and the id must not change, or every citation and test case that names it breaks.
- **Metadata** you may want to filter on: the source document, its date or version, the product it covers. Kestrel keeps the document name; Part IV adds who may see what.

### 3.4 Measuring retrieval

A **retrieval test set** is a list of questions, each with the ids of the chunks that answer it. Run every question through the retriever and count:

- **Recall@k**: the share of questions where at least one right chunk is in the top *k* results. It answers "did the answer come back at all?"
- **What it cost**: how much text came back per question. Recall alone rewards returning everything; a retriever that returned all 40 chunks would score 1.00.
- **Questions with no answer**: a good retriever returns nothing, or little, for them.

The questions must be written the way customers write them, not copied from the documents. A test set whose questions share their words with the right passage measures nothing.

## 4. Real example: measuring chunking strategies (Chroma, 2024)

In a July 2024 technical report, [Evaluating Chunking Strategies for Retrieval](https://research.trychroma.com/evaluating-chunking), researchers at Chroma pointed out a gap: most retrieval benchmarks are built for *whole-document* retrieval, so they cannot see the effect of chunking at all. They built an evaluation that scores retrieval at the level of tokens. It checks whether the relevant tokens came back, as recall, and how much irrelevant text came with them, as precision and an "intersection over union" measure. They then compared popular chunking methods with different sizes and overlaps.

Their findings: "the choice of chunking strategy can have a significant impact on retrieval performance, with some strategies outperforming others by up to 9% in recall"; "default settings for certain popular chunking strategies can lead to relatively poor performance"; and simple heuristic splitters "often perform well in practice when parametrized appropriately."

**What it teaches:** chunking is a parameter of your retrieval system that changes its results, and you can only see its effect with a measurement that counts both what was found and what was returned alongside it. Kestrel's measurement below is far smaller and simpler, but it follows the same rule, and section 6 shows what goes wrong when only recall is counted.

## 5. Build it: sections, chunks and a test set

```bash
git checkout ch08
uv sync
```

### 5.1 Chunking

```python title="kestrel/knowledge/chunking.py"
"""Cut documents into chunks: small, self-describing passages that retrieval can return."""

from __future__ import annotations

import re
from dataclasses import dataclass

from kestrel.knowledge.docs import Doc


@dataclass(frozen=True)
class Chunk:
    id: str       # "<file stem>#<heading slug>", with -2, -3... when a section is split
    doc: str      # the file it came from, e.g. "returns.md"
    heading: str  # the section heading (the document title for text before the first heading)
    text: str     # "Title > Heading: words..." so the chunk makes sense on its own


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def split_sections(doc: Doc) -> list[tuple[str, str]]:
    """(heading, body) for each Markdown section; sections with no body are dropped."""
    sections: list[tuple[str, list[str]]] = [(doc.title, [])]
    for line in doc.text.splitlines():
        heading = re.match(r"^#{1,2}\s+(.+?)\s*$", line)
        if heading:
            sections.append((heading.group(1), []))
        else:
            sections[-1][1].append(line)
    out = []
    for heading, lines in sections:
        body = "\n".join(lines).strip()
        if body:
            out.append((heading, body))
    return out


def chunk_doc(doc: Doc, max_words: int = 120, overlap_words: int = 20) -> list[Chunk]:
    if not 0 <= overlap_words < max_words:
        raise ValueError("overlap_words must be smaller than max_words")
    stem = doc.path.removesuffix(".md")
    chunks = []
    for heading, body in split_sections(doc):
        prefix = doc.title if heading == doc.title else f"{doc.title} > {heading}"
        words = body.split()
        step = max_words - overlap_words
        starts = [0]
        while starts[-1] + max_words < len(words):  # another window is needed only if words remain
            starts.append(starts[-1] + step)
        for n, start in enumerate(starts, 1):
            part = words[start:start + max_words]
            chunk_id = f"{stem}#{slug(heading)}" + (f"-{n}" if n > 1 else "")
            chunks.append(Chunk(chunk_id, doc.path, heading, f"{prefix}: {' '.join(part)}"))
    return chunks


def chunk_all(docs: list[Doc], max_words: int = 120, overlap_words: int = 20) -> list[Chunk]:
    return [c for d in docs for c in chunk_doc(d, max_words, overlap_words)]
```

Reading `chunk_doc`:

- **`split_sections`** walks the Markdown line by line. A `#` or `##` line starts a new section; the text before the first `##` goes under the document's title. A section with no text (a title immediately followed by a subheading) is dropped, so there are no empty chunks.
- **Windows.** A section within `max_words` becomes one chunk. A longer one is cut into windows that advance by `max_words - overlap_words`. A new window starts only while words remain beyond the current one, so the last chunk is never empty or a pure repeat of the overlap.
- **Ids.** `returns#used-items`, with `-2`, `-3` for the second and third parts of a long section. They depend only on the file name and the heading, so they survive edits elsewhere in the document.
- **The prefix.** Every chunk's text starts with "Title > Heading:", so the chunk is understandable alone.

Run on the shop's documents, it produces 40 chunks. All of Kestrel's sections are shorter than 120 words (the longest chunk is 93 words), so no section needed cutting. The window code is exercised by the tests, with sections of 150 and 250 words, and it will matter the first time someone pastes a long product manual into `kestrel/data/docs/`.

The retriever is the same `KeywordRetriever` as chapter 7, now over chunks:

```python title="kestrel/cli.py"
def make_retriever() -> Retriever:
    """Keyword search over chunks: each result is one section of a document, not the whole document."""
    chunks = chunk_all(load_docs())
    return KeywordRetriever([(c.id, c.heading, c.text) for c in chunks])
```

### 5.2 The test set

Twenty-three questions, written as customers might ask them, in `kestrel/data/retrieval_eval.jsonl`:

```text title="kestrel/data/retrieval_eval.jsonl"
{"question": "How many days do I have to send something back?", "expected": ["returns#return-window"]}
{"question": "Can I return a sleeping bag I've used once?", "expected": ["returns#used-items", "sleeping-bags#returns"]}
{"question": "I put my tent up in the living room, can I still return it?", "expected": ["returns#used-items", "tents#before-your-first-trip"]}
{"question": "When will I get my refund?", "expected": ["returns#refunds"]}
{"question": "Can I swap my jacket for a bigger size?", "expected": ["returns#exchanges"]}
{"question": "How long is the warranty on tent poles?", "expected": ["warranty#what-is-covered"]}
{"question": "I melted my groundsheet next to the stove, is that covered?", "expected": ["warranty#what-is-not-covered"]}
{"question": "How much does delivery cost?", "expected": ["shipping#delivery-options-and-costs"]}
{"question": "Can you send gas canisters to Belfast?", "expected": ["shipping#gas-canisters-and-fuel"]}
{"question": "Can I take my stove fuel on a plane?", "expected": ["stoves#travelling-with-a-stove"]}
{"question": "How do I wash my sleeping bag?", "expected": ["sleeping-bags#washing"]}
{"question": "Which size backpack fits a 46 cm back?", "expected": ["sizing#backpack-sizing"]}
{"question": "Is it safe to cook in my tent porch when it's raining?", "expected": ["stoves#using-a-stove-safely", "tents#condensation"]}
{"question": "What does the comfort temperature mean?", "expected": ["sleeping-bags#temperature-ratings"]}
{"question": "My order shows delivered but nothing arrived", "expected": ["shipping#lost-or-damaged-parcels"]}
{"question": "How do I get my money back?", "expected": ["returns#refunds", "returns#how-to-start-a-return"]}
{"question": "Water is dripping on the inside of my shelter in the morning, is it broken?", "expected": ["tents#condensation"]}
{"question": "The clicker that lights my burner has stopped sparking", "expected": ["stoves#igniter-not-working"]}
{"question": "Can I come and pick my order up in person?", "expected": ["faq#do-you-have-a-shop-i-can-visit"]}
{"question": "My tent got mouldy after I packed it away wet, will you replace it?", "expected": ["tents#drying-and-storage"]}
{"question": "Do you ship to France?", "expected": ["shipping#delivery-options-and-costs"]}
{"question": "Do you sell kayaks?", "expected": []}
{"question": "What is the weather forecast for Snowdon this weekend?", "expected": []}
```

Some are easy (they share words with the answer). Several are deliberately hard: "the clicker that lights my burner" means the piezo igniter, "water dripping on the inside of my shelter" means condensation, "pick my order up in person" means the FAQ about visiting, and "Do you ship to France?" is answered by a passage that never mentions France ("We currently deliver only to addresses in the United Kingdom"). Two have no answer in the documents at all. One test checks that every id in the file is a real chunk id, so the test set can't silently rot when a heading changes.

### 5.3 Measuring

```python title="kestrel/knowledge/evalset.py"
"""A small retrieval test set: questions, and the chunks that answer them."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from kestrel.knowledge.keyword import Retriever

EVALSET = Path(__file__).resolve().parent.parent / "data" / "retrieval_eval.jsonl"


@dataclass(frozen=True)
class EvalCase:
    question: str
    expected: list[str]  # chunk ids that answer it; empty = the documents don't answer it


def load_evalset(path: Path | None = None) -> list[EvalCase]:
    lines = Path(path or EVALSET).read_text(encoding="utf-8").splitlines()
    return [EvalCase(**json.loads(line)) for line in lines if line.strip()]


def _found(got: str, wanted: str) -> bool:
    # A whole document ("returns.md") counts as finding any of its chunks ("returns#used-items"):
    # generous to chapter 7's retriever, so the comparison is fair to it.
    return got == wanted or got.removesuffix(".md") == wanted.split("#")[0]


def _ok(case: EvalCase, got: list[str]) -> bool:
    if not case.expected:
        return not got  # nothing to find: the honest answer is nothing
    return any(_found(g, w) for g in got for w in case.expected)


def recall_at_k(retriever: Retriever, cases: list[EvalCase], k: int = 3) -> float:
    """Share of answerable questions with at least one right chunk in the top k."""
    answerable = [c for c in cases if c.expected]
    hits = sum(_ok(c, [h.id for h in retriever.search(c.question, k)]) for c in answerable)
    return hits / len(answerable) if answerable else 0.0


def report(retriever: Retriever, cases: list[EvalCase], k: int = 3) -> list[tuple[str, bool, list[str]]]:
    rows = []
    for case in cases:
        got = [h.id for h in retriever.search(case.question, k)]
        rows.append((case.question, _ok(case, got), got))
    return rows
```

`_found` is deliberately generous to chapter 7's whole-document retriever: a result of `returns.md` counts as finding *any* chunk of the returns policy. Without that, comparing chapter 7 and chapter 8 would be meaningless (a document id never equals a chunk id).

### 5.4 Tests

```bash
uv run pytest -q
```

```
........................................................................ [ 63%]
.........................................                                [100%]
113 passed in 0.66s
```

The chunking tests cover the slug, the section split, a heading-only section being skipped, ids that are unique and stable across runs, the heading prefix, and a 250-word section split into three non-empty windows of at most 100 words with the last ending on the last word. They also check that the overlap really repeats the 20 tail words, and that every shop chunk fits the limit. The evalset tests cover recall at different *k*, the whole-document rule, the per-question report, and the ids in the test set.

### 5.5 Run it

```bash
uv run kestrel ask --verbose "can I return a sleeping bag I've used once?"
```

```
→ tool search_docs {"query": "can I return a sleeping bag I've used once?"}
← {"results": [{"id": "returns#used-items", "title": "Used items", "text": "Returns and refunds > Used items: We cannot accept returns of items that have been used outdoors, with one exception: faulty items are covered by our warranty instead (see the warranty policy). For hygiene reasons, sleeping bags, sleeping-bag liners and socks cannot be returned once they have been used or slept in, even inside the 30-day window. Tents may be pitched once indoors to check size and fit and can still be returned, as long as they are dry and clean."}, {"id": "sleeping-bags#washing", ...}, {"id": "faq#can-i-change-or-cancel-my-order", ...}]}
```

(The second and third results are shortened here.) The exception the customer needs is now the first result, whole, with no truncation. The other two results are noise: "sleeping bag" and "once" (as in "once a season") matched the washing section, and "return" matched the FAQ. Each result now costs about 100 tokens instead of a whole document.

## 6. Walk-through: did chunking help?

This script compares chapter 7's whole documents with chapter 8's chunks on the test set:

```python
from kestrel.context import estimate_tokens
from kestrel.knowledge.chunking import chunk_all
from kestrel.knowledge.docs import load_docs
from kestrel.knowledge.evalset import load_evalset, recall_at_k, report
from kestrel.knowledge.keyword import KeywordRetriever
from kestrel.tools import search_tool
from kestrel.types import Message

docs = load_docs()
chunks = chunk_all(docs)
whole = KeywordRetriever([(d.path, d.title, d.text) for d in docs])
chunked = KeywordRetriever([(c.id, c.heading, c.text) for c in chunks])
print(f"{len(docs)} documents -> {len(chunks)} chunks; longest chunk {max(len(c.text.split()) for c in chunks)} words")

q = "can I return a sleeping bag I've used once?"
for name, r in [("whole documents", whole), ("chunks", chunked)]:
    out = search_tool(r).fn(query=q)
    print(f"{name:16} one result: {len(out):5} chars, ~{estimate_tokens(Message('user', text=out))} tokens")

cases = load_evalset()
for name, r in [("whole documents", whole), ("chunks", chunked)]:
    print(f"{name:16} recall@1 {recall_at_k(r, cases, 1):.2f}  recall@3 {recall_at_k(r, cases, 3):.2f}")
```

```
8 documents -> 40 chunks; longest chunk 93 words
whole documents  one result:  4397 chars, ~1103 tokens
chunks           one result:  1283 chars, ~324 tokens
whole documents  recall@1 0.76  recall@3 1.00
chunks           recall@1 0.52  recall@3 0.86
```

The cost fell by more than two-thirds. **Recall fell too**: from 1.00 to 0.86 at *k* = 3. Taken at face value, chunking made retrieval worse. It didn't, and this is the most useful lesson in the chapter.

With only 8 documents, the top 3 *documents* are three-eighths of everything the shop has written. Returning them is almost guaranteed to include the answer, in the way that a search returning every page of the binder always "finds" the answer. Our `_found` rule then counts a whole document as a hit for any passage inside it. Recall alone can't tell "found the passage" from "returned a third of the library". So we hold the cost equal and compare again:

```python
answerable = [c for c in cases if c.expected]
for name, r, k in [("whole documents", whole, 3), ("chunks", chunked, 3), ("chunks", chunked, 10)]:
    toks = sum(estimate_tokens(Message('user', text=search_tool(r, k).fn(query=c.question))) for c in answerable) / len(answerable)
    print(f"{name:16} k={k:<2} recall {recall_at_k(r, cases, k):.2f}  ~{toks:.0f} tokens per search")
```

```
whole documents  k=3  recall 1.00  ~897 tokens per search
chunks           k=3  recall 0.86  ~270 tokens per search
chunks           k=10 recall 0.90  ~619 tokens per search
```

Even at ten chunks, the chunked search hands the model less text than three whole documents and still scores a little lower. On a collection this small, whole documents genuinely work: if the shop had only these eight pages and a large-context model, pasting them would be a reasonable design. The case for chunking is what happens as the collection grows (500 documents, and the top 3 are 0.6% of it), together with the cost, the truncation and the timeout chapter 7 measured. The test set is how you'd find out which side of that line your system is on, and what it says about *this* collection is honest: chunking is about cost and scale here, not recall.

Now, what does the chunked search miss?

```python
for question, ok, got in report(chunked, cases, 3):
    if not ok:
        print(f"  MISS {question!r} -> {got}")
```

```
  MISS 'Can I take my stove fuel on a plane?' -> ['shipping#gas-canisters-and-fuel', 'stoves#fuel', 'stoves#using-a-stove-safely']
  MISS 'Can I come and pick my order up in person?' -> ['faq#do-you-offer-discounts', 'sleeping-bags#temperature-ratings', 'faq#can-i-change-or-cancel-my-order']
  MISS 'Do you ship to France?' -> ['shipping#shipping-and-delivery']
  MISS 'Do you sell kayaks?' -> ['faq#do-you-sell-gift-cards']
  MISS 'What is the weather forecast for Snowdon this weekend?' -> ['stoves#fuel']
```

Every answerable miss is a **vocabulary mismatch**. The documents say "aircraft", not "plane"; "visitors or collections", not "pick up in person"; "United Kingdom", not "France". The "plane" question shows a subtler near-miss too. Two of its three results are about fuel and are partly relevant, but the passage that *answers* it ("cannot be taken on aircraft") shares only "stove" with the question. And the last two lines are the **no-answer** questions: the retriever returned something for both, because any shared word counts. "Do you *sell* kayaks?" matched "Do you *sell* gift cards?"; the Snowdon forecast matched "mild *weather*" in the stove fuel section. A model handed those results must notice they don't answer the question; chapter 11 makes that its job, with a score threshold to help.

Words that mean the same without being the same are the problem embeddings were invented for. That is chapter 9, and these five lines are its first test.

## 7. Pitfalls

- **Cutting by a fixed character count, ignoring structure.** Splits sentences, tables and lists in half. Cut at headings first.
- **Chunks with no context.** "They cannot be returned once used" is useless without "Sleeping bags" in front of it. Prefix the heading path.
- **Unstable ids.** Ids from a counter change whenever a section is added, breaking citations and test sets. Derive them from source and heading.
- **Judging by recall alone.** Bigger chunks and larger *k* always raise recall. Report the cost alongside it.
- **Test questions copied from the documents.** They share the right words by construction. Write them as customers would.
- **Forgetting the no-answer questions.** Retrieval that always returns something will be trusted when it shouldn't be.
- **Parsing as an afterthought.** For HTML and PDF sources, most retrieval failures start in extraction: menus indexed as content, table columns scrambled. Look at the extracted text before you chunk it.

## 8. Self-check

1. Why are headings the first place to cut a document?
2. What does the overlap protect against, and what does it cost?
3. Why are chunk ids built from the file name and heading rather than numbered 1 to 40?
4. Whole documents scored recall@3 = 1.00 and chunks 0.86. Why doesn't that mean chunking made retrieval worse here?
5. Four of the misses share a cause. What is it, and what would fix it?
6. Why does the test set include "Do you sell kayaks?", and what did the retriever do with it?

<details>
<summary>Answers</summary>

1. Authors already grouped related sentences under them, so a section is usually one topic; cutting there is free, high-quality chunking.
2. A sentence or idea that spans a cut appears whole in at least one chunk. It costs some duplicated text in the index and occasionally near-duplicate results.
3. Stable ids survive edits elsewhere in the document; citations (ch. 11) and test-set entries that name them keep working.
4. With 8 documents, three whole documents are three-eighths of all the text, so they almost always contain the answer. At the same text budget chunks are close, and they cost a third of the tokens at k=3. Recall alone rewards returning more text.
5. Vocabulary mismatch: the question and the answer use different words ("plane"/"aircraft", "in person"/"visitors", "France"/"United Kingdom"). Matching meaning rather than words, with embeddings, is the usual fix (ch. 9).
6. To check that the retriever doesn't confidently return something for a question the documents can't answer. It returned the gift-card FAQ because "sell" matched.

</details>

## Key terms

- **Parsing:** extracting clean text and structure (headings, lists, tables) from a source format.
- **Chunk:** a passage of a document stored and returned as one unit by retrieval.
- **Chunk size / overlap:** the maximum length of a chunk, and how much of the end of one chunk is repeated at the start of the next.
- **Stable id:** an identifier for a chunk derived from its source and position in the structure, not from a counter.
- **Retrieval test set:** questions paired with the chunks that answer them.
- **Recall@k:** the share of answerable questions with at least one right chunk in the top *k* results.
- **Vocabulary mismatch:** a question and its answer expressing the same meaning with different words.

## Sources

- Smith and Troynikov, "Evaluating Chunking Strategies for Retrieval", Chroma technical report (July 2024): https://research.trychroma.com/evaluating-chunking
- Pinecone, "Chunking Strategies for LLM Applications": https://www.pinecone.io/learn/chunking-strategies/
