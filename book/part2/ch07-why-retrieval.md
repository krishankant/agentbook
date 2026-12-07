# 7 · Why retrieval: naive RAG as a tool

> **In this chapter:** why a model cannot answer questions about *your* business from what it learned in training, and why pasting all your documents into the prompt stops working; what retrieval-augmented generation (RAG) is, and why in an agent it is simply one more tool. Kestrel gets the shop's eight policy and product documents, the simplest possible search over them (count the shared words, return whole documents) as a `search_docs` tool, and a new system prompt that tells the model to use it. Then we watch where the naive version breaks: results too big to fit, words that don't match, and a model that doesn't always search.
>
> **Code:** `git checkout ch07`

---

## 1. The idea in one sentence

**A model knows the world in general but not your shop in particular, so for any question whose answer lives in your own documents, the agent must look the answer up at question time and answer from what it found; that lookup is "retrieval", and in an agent it is just a tool the model can call.**

Part I gave Kestrel tools for the shop's *data*: orders, stock, returns. This part gives it the shop's *knowledge*: the returns policy, the warranty terms, how to wash a sleeping bag. Data has an exact key (order K-1003); knowledge does not. "Can I return a sleeping bag I've used once?" has no id. Finding the right paragraph for a question written in the customer's own words is the whole problem of Part II.

## 2. An analogy: a new hire at the help desk

A new employee at a shop's help desk is clever and well read. Asked "what's your returns policy?", they can produce a perfectly reasonable returns policy, the kind most shops have. It will sound right. It will not be *your* policy.

- **Training knowledge is the new hire's general education.** Useful, fluent, and silent about your shop's rules.
- **The policy binder on the desk is your document collection.** The answer is in there.
- **Looking it up is retrieval.** A good new hire says "let me check" and reads the page before answering.
- **Reading the page out, with the page number, is a grounded answer with a citation** (chapter 11).

**Where the analogy breaks down:** a person who can't find the page knows they haven't found it. A model given the wrong page will often answer confidently from it anyway, or answer from its general knowledge and never look. Every chapter in this part is about making the right page come back, and making the model use it honestly.

## 3. The general architecture

### 3.1 Three ways to give a model your knowledge

| Approach | How | Good for | Fails when |
| --- | --- | --- | --- |
| **Fine-tuning** | Train the model further on your documents | Style, format, a narrow skill | Facts change (retrain each time); no way to show *where* an answer came from; facts still get mixed up |
| **Put everything in the prompt** | Paste all documents into every request | A handful of short documents | The collection outgrows the context window; every request pays for every document; the model loses details in the middle of long contexts |
| **Retrieval** | At question time, search the documents and give the model only the relevant parts | Any size of collection; frequent changes; answers that must cite a source | The search returns the wrong parts (most of this part of the book) |

Kestrel's eight documents add up to about 2,400 tokens, small enough to paste. A real shop has hundreds of pages, product manuals and policy versions, and a 4,096-token local window (chapter 5) would not even hold Kestrel's eight. Retrieval is the approach that keeps working as the collection grows, so we build it now, while it is small enough to inspect by eye.

### 3.2 RAG, and agentic RAG

**Retrieval-augmented generation (RAG)** is the name for "search first, then generate from what you found". The classic pipeline runs a search on every question and pastes the results into the prompt:

```mermaid
flowchart LR
    Q["question"] --> S["search the documents"]
    S --> P["prompt = instructions<br/>+ retrieved passages<br/>+ question"]
    P --> M["model"]
    M --> A["answer"]
```

In an agent we do it differently. Retrieval is a **tool**, and the model decides when to call it and what to search for:

```mermaid
flowchart LR
    U["customer message"] --> L["agent loop"]
    L --> M["model"]
    M -->|"policy question"| SD["search_docs(query)"]
    M -->|"order question"| LO["lookup_order(id)"]
    SD --> R[("retriever<br/>over the shop's documents")]
    SD --> L
    LO --> L
    M -->|"enough to answer"| A["answer"]
```

This has real advantages. A greeting or an order question doesn't pay for a search. The model can rewrite a rambling message into a better query. It can search twice when the first results don't answer the question. And it has one disadvantage you will see in this chapter's runs: **the model can decide not to search at all.** The system prompt and the tool's description are how you make searching the default, and the evals of Part III are how you check it happens.

### 3.3 The parts of a retriever

Every retriever in this part, from the naive one to the one in chapter 10, has the same shape:

1. **Documents** are loaded and, from chapter 8, cut into chunks.
2. **An index** is built: something that makes "which chunks match this query?" fast. Today it's a set of words per document; in chapter 9 it becomes a table of vectors.
3. **Search** scores items against the query and returns the top *k*.
4. **The tool** formats the results for the model: an id, a title and the text.

Kestrel defines that shape once as a `Retriever` protocol with one method, `search(query, k) -> list[Hit]`, so each chapter can swap in a better retriever without touching the tool, the loop or the CLI.

## 4. Real example: an airline's chatbot invents a refund policy (2022 to 2024)

In 2022, Jake Moffatt asked Air Canada's website chatbot about bereavement fares after his grandmother died. According to the [BBC's report](https://www.bbc.com/travel/article/20240222-air-canada-chatbot-misinformation-what-travellers-should-know), the chatbot assured him he could book a full-fare flight and apply for the bereavement discount after the fact. The airline's actual policy required the request *before* the flight, and when he applied, Air Canada refused. In the case that followed, the airline argued that the chatbot was "a separate legal entity that is responsible for its own actions" and that Moffatt should have followed the chatbot's link to the correct policy page.

British Columbia's Civil Resolution Tribunal disagreed, and [ordered Air Canada to pay](https://decisions.civilresolutionbc.ca/crt/crtd/en/item/525448/index.do) $812.02 in damages and fees. The tribunal member wrote: "It should be obvious to Air Canada that it is responsible for all the information on its website. It makes no difference whether the information comes from a static page or a chatbot."

**What it teaches:** the correct policy *existed*, on the airline's own website, linked from the chatbot's answer. The failure was that the answer was not generated *from* it. For a support agent, a fluent policy that isn't yours is worse than no answer, and the business owns what its agent says. That is why Kestrel's prompt from this chapter on says "use search_docs first and answer only from what it returns", and why chapter 11 checks that every policy claim cites a real passage.

## 5. Build it: documents, a naive search, and a tool

```bash
git checkout ch07
uv sync
```

### 5.1 The shop's documents

Eight Markdown files in `kestrel/data/docs/`: `returns.md`, `warranty.md`, `shipping.md`, `sleeping-bags.md`, `tents.md`, `stoves.md`, `sizing.md` and `faq.md`, about 1,700 words in all. They are written for this book and full of specific, checkable facts on purpose: a 30-day window, a hygiene exception, a £75 free-shipping threshold, a 2-year warranty on poles. Vague documents make retrieval look better than it is, because any passage is "right". Here is the one we will use most:

```markdown title="kestrel/data/docs/returns.md"
# Returns and refunds

Kestrel Outfitters wants you to be happy with your gear. This page explains how returns and refunds work for orders placed on our website.

## Return window

You can return most items within 30 days of the delivery date for a full refund. The 30 days start on the day the parcel was delivered, not the day you ordered. Items must be unused, clean and in their original packaging with tags attached.

## Used items

We cannot accept returns of items that have been used outdoors, with one exception: faulty items are covered by our warranty instead (see the warranty policy). For hygiene reasons, sleeping bags, sleeping-bag liners and socks cannot be returned once they have been used or slept in, even inside the 30-day window. Tents may be pitched once indoors to check size and fit and can still be returned, as long as they are dry and clean.

## How to start a return

Start a return through our support assistant or by email with your order number (it looks like K-1234) and the reason. You will get a return ID (it looks like R-0001) and a prepaid label by email within one working day. Pack the item securely and drop it at any parcel shop within 14 days of receiving the label.

## Refunds

We refund to the original payment method within 5 working days of the item arriving at our warehouse and passing inspection. Original shipping charges are refunded only if the item was faulty or we sent the wrong item. Return shipping with our prepaid label is free.

## Exchanges

We do not do direct exchanges. Return the item for a refund and place a new order for the size or colour you want; we will reserve stock for 7 days if you ask the support assistant.
```

Notice the trap in it: "you can return most items within 30 days", but "sleeping bags ... cannot be returned once they have been used ... even inside the 30-day window". An answer built from the first section alone is confidently wrong. Retrieval has to find the *exception*, not just the topic.

Loading them is a few lines:

```python title="kestrel/knowledge/docs.py"
"""The shop's documents: Markdown files the support agent can search."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

DOCS_DIR = Path(__file__).resolve().parent.parent / "data" / "docs"


@dataclass(frozen=True)
class Doc:
    path: str   # file name, e.g. "returns.md"
    title: str  # the first "# " heading, or the file name without .md
    text: str


def load_docs(folder: Path | None = None) -> list[Doc]:
    folder = Path(folder) if folder else DOCS_DIR
    docs = []
    for file in sorted(folder.glob("*.md")):
        text = file.read_text(encoding="utf-8")
        title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), file.stem)
        docs.append(Doc(file.name, title, text))
    return docs
```

### 5.2 The naive retriever

```python title="kestrel/knowledge/keyword.py"
"""The simplest retriever: count how many of the query's words each item contains."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

STOPWORDS = frozenset(
    "a an and are as at be but by can do does for from has have how i if in is it its me my no not "
    "of on or our so that the their them then there these this to was we what when where which who "
    "why will with you your".split()
)


@dataclass(frozen=True)
class Hit:
    id: str
    title: str
    text: str
    score: float


class Retriever(Protocol):
    def search(self, query: str, k: int = 3) -> list[Hit]: ...


def tokenize(text: str) -> list[str]:
    """Lowercase words and numbers, without stopwords."""
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOPWORDS]


class KeywordRetriever:
    """Score = how many distinct query words appear in the item. No weighting, no synonyms."""

    def __init__(self, items: list[tuple[str, str, str]]) -> None:
        self.items = items  # (id, title, text)
        self._words = [set(tokenize(f"{title} {text}")) for _, title, text in items]

    def search(self, query: str, k: int = 3) -> list[Hit]:
        wanted = set(tokenize(query))
        if not wanted:
            return []
        scored = [(len(wanted & words), i) for i, words in enumerate(self._words)]
        scored = [(s, i) for s, i in scored if s > 0]
        scored.sort(key=lambda si: (-si[0], si[1]))  # best first; ties keep document order
        return [Hit(*self.items[i], score=float(s)) for s, i in scored[:k]]
```

- **`tokenize`** lowercases the text, keeps runs of letters and digits, and drops **stopwords**, the common words ("the", "can", "I") that appear everywhere and carry no meaning for search.
- **`KeywordRetriever`** scores each document by how many *distinct* query words it contains, and returns the best *k*. Items that share no words are left out entirely, so a query about bicycles returns nothing rather than three random documents.
- **`Hit`** and **`Retriever`** are the shapes every later retriever shares.

It is deliberately naive: every word counts the same, "costs" doesn't match "cost", "money back" doesn't match "refund", and each result is a *whole document*. Each of those is a later chapter.

### 5.3 The tool

```python title="kestrel/tools.py"
def search_tool(retriever: Retriever, k: int = 3) -> Tool:
    """search_docs: look up the shop's policies and product guides."""

    def search_docs(query: str) -> str:
        hits = retriever.search(query, k=k)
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

The description lists the topics the documents cover, because that text is the model's only guide to *when* to call the tool (chapter 3). The result is JSON with an `id` for each hit (unused until chapter 11, when answers must cite it) and an explicit "nothing found" note, so the model is told that the search came up empty rather than handed an empty list to interpret.

The registry gains a small method to add a tool without rebuilding the store tools:

```python title="kestrel/tools.py"
    def with_tools(self, *tools: Tool) -> "ToolRegistry":
        """A new registry with these tools added (this one is unchanged)."""
        return ToolRegistry([*self._tools.values(), *tools], self.timeout_s, self.max_chars)
```

### 5.4 Wiring it in

```python title="kestrel/cli.py"
def build_agent(model, store: Store | None = None, session_id: str = "s-ask", verbose: bool = False,
                hooks: Hooks | None = None, settings: Settings | None = None) -> Agent:
    if store is None:  # a one-off question gets a throwaway store
        store = SQLiteStore(Path(tempfile.mkdtemp()) / "ask.db")
    settings = settings or load_settings()
    tools = store_tools(Shop.load(), store, session_id).with_tools(search_tool(make_retriever()))
    return Agent(model, tools, SYSTEM,
                 context_budget=settings.context_budget, hooks=hooks,
                 on_step=_printer if verbose else (lambda kind, data: None))


def make_retriever() -> Retriever:
    """Chapter 7's naive retriever: whole documents, scored by shared words."""
    return KeywordRetriever([(d.path, d.title, d.text) for d in load_docs()])
```

And the system prompt moves to version 2. These are the changes from `system@v1.md`:

```diff
-... You help customers with orders, stock and returns.
+... You help customers with orders, stock, returns and questions about the shop's policies and products.
+- For any question about policies (returns, refunds, warranty, shipping), sizing or product care and safety, use search_docs first and answer only from what it returns. If it finds nothing that answers the question, say you don't know and offer a person.
-- Only help with Kestrel orders, products and returns. Politely decline anything else.
+- Only help with Kestrel orders, products, returns and policies. Politely decline anything else.
```

Version 1 stays in the repository: chapter 4's rule is that prompts are versioned files, and Part III will compare versions with numbers.

The fake model gets one more rule, placed *after* the order rules, so a question that names an order is treated as being about that order:

```python title="kestrel/models/fake.py"
    Rule(r"\bis (?:the )?(.+?) in stock\b", tool="check_stock", args={"item": "$1"}),
    Rule(r"\b(K-\d{4})\b", tool="lookup_order", args={"order_id": "$1"}),
    # After the order rules, so a question that names an order is about that order.
    Rule(r"\b(?:return|refund|polic(?:y|ies)|warranty|guarantee|shipping|deliver(?:y|ies)?|wash|clean|care|"
         r"sizes?|sizing|fit)\b", tool="search_docs", args={"query": "$*"}),
]
```

### 5.5 Tests

```bash
uv run pytest -q
```

```
........................................................................ [ 71%]
.............................                                            [100%]
101 passed in 2.44s
```

New tests cover loading the documents, tokenising, ranking, `k`, and the "nothing found" path. One of them pins the empty query: `""`, `"?!"` and `"the a and"` (all stopwords) must return an empty list, not every document with a score of zero. Others check that the tool returns the right JSON, that the fake routes a policy question to `search_docs`, and that "what is the return window for K-1003?" still goes to `lookup_order`.

### 5.6 Run it

```bash
uv run kestrel ask --verbose "can I return a sleeping bag I've used once?"
```

```
→ tool search_docs {"query": "can I return a sleeping bag I've used once?"}
← {"results": [{"id": "returns.md", "title": "Returns and refunds", "text": "# Returns and refunds\n\nKestrel Outfitters wants you to be happy with your gear. This page explains how returns and refunds work for orders placed on our website.\n\n## Return window\n\nYou can return most items within 30 ...
[truncated: 397 more characters]
```

(The line is cut here for width; the full result is about 4,000 characters.) Look at the last line. It is not ours: it is the tool registry's size limit from chapter 3, which cuts any result over 4,000 characters. The search returned three *whole documents* (returns, sleeping bags and the FAQ), and the end of the third was cut off before the model saw it. Here that cost nothing. With a different query, the cut-off part is the answer.

## 6. Walk-through: three ways naive retrieval breaks

### 6.1 Results too big

How big is one search?

```python
from kestrel.cli import make_retriever
from kestrel.knowledge.docs import load_docs
from kestrel.context import estimate_tokens
from kestrel.types import Message
from kestrel.tools import search_tool
r = make_retriever()
out = search_tool(r).fn(query="can I return a sleeping bag I've used once?")
print('one search_docs result:', len(out), 'chars, about', estimate_tokens(Message('user', text=out)), 'tokens')
print('all docs:', sum(estimate_tokens(Message('user', text=d.text)) for d in load_docs()), 'tokens')
```

```
one search_docs result: 4397 chars, about 1103 tokens
all docs: 2411 tokens
```

One search costs about 1,100 tokens, nearly half the size of *all* the documents, to answer a question whose answer is one sentence. On Ollama's 4,096-token window, the system prompt, the five tool descriptions, the question and one such result already use most of the space. The fix is to return the *passage* that answers, not the document that contains it: chunking, chapter 8.

### 6.2 Words that don't match

```python
for q in ["can I return a sleeping bag I've used once?", "how do I get my money back?", "how much does delivery cost?"]:
    print(repr(q), [(h.id, h.score) for h in r.search(q)])
```

```
"can I return a sleeping bag I've used once?" [('returns.md', 5.0), ('sleeping-bags.md', 4.0), ('faq.md', 2.0)]
'how do I get my money back?' [('returns.md', 1.0), ('sizing.md', 1.0), ('warranty.md', 1.0)]
'how much does delivery cost?' [('returns.md', 1.0), ('shipping.md', 1.0), ('warranty.md', 1.0)]
```

The first query is fine: it shares five words with the returns policy. The other two show the weakness.

- **"Money back"** never appears in the documents; they say "refund". The three hits share one word ("back", as in "back length" and "send the item back"), and `returns.md` comes first only because ties are broken by file name. It is right by luck.
- **"Delivery cost"**: the shipping page says "costs £4.95", and "cost" is not "costs". So `shipping.md` matched on "delivery" alone and tied with two other pages that mention a delivery date.

Matching meaning rather than spelling is what embeddings do (chapter 9). Weighting rare words above common ones, and treating "cost" and "costs" alike, is what BM25 and better tokenising do (chapter 10).

### 6.3 A model that doesn't search

Now the same question on a real model, Qwen 3.5 4B on Ollama, three times. These are real runs, reported as they happened.

```bash
KESTREL_PROVIDER=ollama uv run kestrel ask --verbose "can I return a sleeping bag I've used once?"
```

**First run** (81 seconds, including loading the model): no tool call at all.

```
I can check our return policy for you, but I'll need to know which order your sleeping bag belongs to. Do you have the order ID (e.g., K-1001)?

If you'd like to proceed with a return, please also let me know the reason.
```

**Second run** (39 seconds): this time it searched, writing its own, better query, and answered correctly from the returns policy:

```
→ tool search_docs {"query": "return policy used items sleeping bag"}
← {"results": [{"id": "returns.md", "title": "Returns and refunds", ...
[truncated: 496 more characters]
No, you cannot return a sleeping bag that has been used once. For hygiene reasons, all sleeping bags must be brand new and unused to qualify for a return. They are not accepted back even within the 30-day return window ...

If you have issues with your item, such as damage or defects, our warranty policy will cover that instead.
```

**Third run**, asked as "what is your policy on returning a used sleeping bag?" (143 seconds): it searched, received about 1,100 tokens of results, and the next model call hit the 120-second adapter timeout. Chapter 6's safe failure took over:

```
→ tool search_docs {"query": "returning a used sleeping bag"}
← {"results": [{"id": "returns.md", "title": "Returns and refunds", ...
[truncated: 496 more characters]
Sorry — I can't answer right now. Please try again.
[stopped: model_error after 1 steps]
```

Three runs of essentially the same question gave three outcomes: didn't look it up; looked it up and answered well; looked it up and ran out of time digesting a whole document's worth of results. Note what the second run got right that the naive retriever could not: the model *rewrote the query*. Note what the first got wrong despite the prompt saying "use search_docs first": the instruction made searching likely, not certain (chapter 6's lesson again). And the third is chapter 6.1's cost in seconds rather than tokens.

None of this is visible from three runs alone. You need a way to measure "does retrieval find the right passage?" and "does the agent use it?" across many questions. Chapter 8 starts the first with a small retrieval test set; Part III builds the second.

## 7. Pitfalls

- **Answering from training knowledge.** If the prompt doesn't say "answer only from the documents", a model will produce a plausible, generic policy.
- **Whole documents as results.** They crowd out the context window, slow the model down and get truncated.
- **Returning something when nothing matches.** A retriever that always returns its top 3 hands the model irrelevant text to be confidently wrong from. Return nothing, and say so.
- **Trusting one run.** The same question can search, not search, or time out. Measure across many questions.
- **Vague test documents.** If every passage is roughly right, every retriever looks good. Write documents with specific facts and exceptions.

## 8. Self-check

1. Why can't Kestrel's model answer "how long is your return window?" correctly without retrieval, even though it can write a sensible returns policy?
2. Name one reason not to paste all documents into every prompt, even when they fit.
3. What is the difference between classic RAG and retrieval as a tool, and what new failure does the tool version add?
4. Why does `KeywordRetriever` return nothing for "the a and" instead of three documents?
5. Why did "money back" find `returns.md` first, and why is that luck rather than success?
6. In the Air Canada case, the correct policy was linked from the chatbot's own answer. Why didn't that save the airline?

<details>
<summary>Answers</summary>

1. The model knows what returns policies usually say, not what Kestrel's says (30 days from delivery, used sleeping bags excluded). It would generate a typical policy, not the real one.
2. Any of: every request pays for every document in tokens and time; the collection will grow past the window; models lose details in the middle of long contexts; you can't cite which part an answer came from.
3. Classic RAG searches on every question and pastes results in; as a tool, the model decides when and what to search. The new failure: the model may not search at all.
4. All three are stopwords, so the query has no words left; with nothing to match, returning nothing is the honest answer.
5. All three hits shared one word ("back") and tied; ties are broken by file name, and "returns.md" happens to sort first. Rename the file and the result changes.
6. Because the tribunal held the airline responsible for everything on its website, chatbot included. An answer that contradicts the policy is the business's answer, link or no link.

</details>

## Key terms

- **Retrieval:** finding the passages relevant to a question in a collection of documents, at question time.
- **RAG (retrieval-augmented generation):** generating an answer from retrieved passages rather than from training knowledge alone.
- **Agentic RAG / retrieval as a tool:** the model decides when to search and what query to use.
- **Stopwords:** very common words removed before matching because they carry no meaning for search.
- **Top-k:** the number of best-scoring results a search returns.
- **Grounded answer:** an answer that is supported by retrieved passages (made checkable in chapter 11).

## Sources

- BBC Travel, "Airline held liable for its chatbot giving passenger bad advice - what this means for travellers" (23 February 2024): https://www.bbc.com/travel/article/20240222-air-canada-chatbot-misinformation-what-travellers-should-know
- Civil Resolution Tribunal (British Columbia), Moffatt v. Air Canada, 2024 BCCRT 149: https://decisions.civilresolutionbc.ca/crt/crtd/en/item/525448/index.do
- Lewis et al., "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks" (2020), the paper that named RAG: https://arxiv.org/abs/2005.11401
- Liu et al., "Lost in the Middle: How Language Models Use Long Contexts" (2023): https://arxiv.org/abs/2307.03172
