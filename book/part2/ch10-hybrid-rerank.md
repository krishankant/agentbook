# 10 · Hybrid search and reranking

> **In this chapter:** BM25, the keyword ranking that weighs rare words above common ones and still underpins most search engines; why combining keyword and vector search (hybrid search) protects against each one's blind spots; reciprocal rank fusion, the simple way to merge two rankings whose scores can't be compared; and reranking, where a slower model that reads the query and each passage *together* re-scores the best few candidates. Kestrel gets all three, a `KESTREL_RETRIEVER` setting to choose between five retrievers, and a `kestrel search` command. The measurements are mixed, and the chapter shows them as they came out: which step helps where, and what each one costs in time.
>
> **Code:** `git checkout ch10`

---

## 1. The idea in one sentence

**Keyword search is precise about exact terms and blind to meaning, while vector search captures meaning and is fuzzy about exact terms, so a common pattern is to run both, merge their rankings, and optionally let a more expensive cross-encoder re-read the top few candidates against the question; whether each of those steps pays for itself is something you measure on your own questions, not something you assume.**

On Kestrel's small test set the answer turns out to be mixed (section 6): hybrid search and reranking put the right passage first more often, but neither found more right passages in the top three than vector search alone, and reranking cost about 25 times the latency.

Chapter 9 showed embeddings finding paraphrases that keyword search could not. It also lost a question keyword search had found, and BEIR's results said dense retrieval is not a strict upgrade. This chapter stops choosing between them.

## 2. An analogy: two librarians and an expert

A customer's question goes to two librarians at once.

- **The catalogue librarian** (BM25) looks up the exact words. Ask about "EN 417" and they find every page that says "EN 417", instantly. Ask about "the clicker that lights my burner" and they shrug: no page uses those words.
- **The subject librarian** (vectors) knows what things are *about*. They know the clicker is the igniter. But ask about "EN 417" and they bring back pages about gas and stoves in general, the right topic but not necessarily the page with that code.
- **Merging their lists** (reciprocal rank fusion): a page both put near the top is very likely right; a page only one of them liked still gets considered.
- **The expert** (reranker) can't search the whole library, because they are too slow. But given the ten pages the librarians shortlisted, they read each one against the question and say which actually answers it.

**Where the analogy breaks down:** the expert is not infallible, and is only as good as the shortlist. If the right page isn't among the ten candidates, reranking can't bring it back. And this expert was trained on web search queries, not on outdoor-gear support. Section 6 shows both limits.

## 3. The general architecture

### 3.1 BM25

Chapter 7's keyword search counted shared words, every word worth the same. **BM25** ("Best Matching 25", from the Okapi system of the 1990s) improves on that in three ways. For each query term found in a passage it adds:

```
idf(term) × tf × (k1 + 1) / (tf + k1 × (1 − b + b × length / average_length))
```

- **Rare terms count more (idf, inverse document frequency).** "Tent" appears in many chunks and tells you little; "mould" appears in one and tells you a lot. The weight is `log(1 + (N − n + 0.5) / (n + 0.5))`, for *n* chunks containing the term out of *N*.
- **Repeats help, with diminishing returns (`k1`).** A term appearing three times scores higher than once, but not three times higher. `k1 = 1.5` is a common default.
- **Long passages are discounted (`b`).** A long passage contains more words by chance. With `b = 0.75` its score is scaled down in proportion to its length relative to the average.

Kestrel's BM25 also folds simple plurals onto their singular before matching (Harman's "S" stemmer: "costs" → "cost", "batteries" → "battery"), so chapter 7's "delivery cost" now matches "costs £4.95".

### 3.2 Hybrid search and reciprocal rank fusion

BM25 scores are unbounded positive numbers (17.3 for one query, 3.1 for another). Cosine scores sit between −1 and 1, usually 0.4 to 0.8 for this model. Adding them, or even averaging them after scaling, mixes units that mean different things. **Reciprocal rank fusion (RRF)** sidesteps that by ignoring the scores and using only the *positions*:

```
rrf(item) = Σ over rankings  1 / (60 + rank of item in that ranking)
```

An item ranked first in both lists gets 1/61 + 1/61. One ranked first by one list and absent from the other gets 1/61. The constant 60, from the paper that introduced RRF, keeps the top few positions from dominating completely.

**A worked example (illustrative rankings, not from Kestrel's data).** BM25 ranks three passages A, B, C; vector search ranks B, D, A:

| Passage | BM25 rank | Vector rank | RRF score |
| --- | --- | --- | --- |
| B | 2 | 1 | 1/62 + 1/61 = 0.01613 + 0.01639 = **0.03252** |
| A | 1 | 3 | 1/61 + 1/63 = 0.01639 + 0.01587 = **0.03227** |
| D | — | 2 | 1/62 = **0.01613** |
| C | 3 | — | 1/63 = **0.01587** |

Fused order: B, A, D, C. B wins although only one list put it first, because both lists put it near the top. D, which only vector search found, still beats C, which only BM25 found, because it was ranked higher in its one list. The raw scores never enter the calculation, which is the whole point: a BM25 score of 17.3 and a cosine of 0.71 never have to be compared.

```mermaid
flowchart LR
    Q["query"] --> B["BM25<br/>top 10"]
    Q --> V["vector search<br/>top 10"]
    B --> F["reciprocal rank fusion"]
    V --> F
    F --> C["top 10 candidates"]
    F -. "ranked 11th or lower" .-> OUT["never reaches the reranker:<br/>cannot be recovered"]
    C --> R["cross-encoder reranker<br/>(optional, KESTREL_RETRIEVER=rerank)<br/>reads query + each passage"]
    R --> K["top k, best first"]
    classDef lost stroke-dasharray: 6 4
    class OUT lost
```

*Figure: Kestrel's hybrid retrieval at `ch10`. Each retriever contributes its top 10; fusion merges them; with `rerank`, the cross-encoder re-scores the fused top 10 and returns the best k. The dashed box is the limit of reranking: a passage that didn't make the candidate list is never scored, however relevant it is.*

### 3.3 Rerankers: bi-encoders and cross-encoders

The embedding model of chapter 9 is a **bi-encoder**: it encodes the query and each passage *separately*, so passage vectors can be computed in advance and search is one matrix multiplication. The price is that the model never sees the query and the passage together.

A **cross-encoder** takes the query and one passage as a single input and outputs one relevance score. Because it reads them together, it can notice that a passage on the right topic doesn't answer the question, or that one phrase in the passage answers it exactly. It is far more accurate per pair and far too slow to run against every chunk (it computes nothing in advance). So it runs only on the fused top 10, a pattern called **retrieve then rerank**.

Kestrel's reranker is `ms-marco-MiniLM-L-6-v2`, a small cross-encoder trained on MS MARCO, a large dataset of Bing search queries and the web passages that answered them, run on the CPU through fastembed.

### 3.4 When each step is worth it

| Step | Tends to help when | May not be worth it when |
| --- | --- | --- |
| **Keyword / BM25** | questions use the documents' own terms: product names, codes, error messages, standards | users paraphrase ("the clicker that lights my burner"); common words match the wrong passage |
| **Vector search** | questions are paraphrases or use different words for the same thing | exact identifiers matter; you can't afford an embedding model or an index to rebuild |
| **Hybrid (fusion)** | you get both kinds of question and each method sometimes has nothing to say | one method is usually right and the other is often confidently wrong, so fusion drags good results down |
| **Reranking** | the right passage is usually in the candidates but not first, and first matters (citations, a model that leans on the top hit) | latency budgets are tight, candidates rarely contain the answer, or the reranker's training domain is far from yours |

Each row is a hypothesis to test on your own questions. The costs are real either way: an embedding model and an index to keep in step with the documents, a second model to download and run, more code to debug, and added latency on every query.

## 4. Real example: Anthropic's contextual retrieval (September 2024)

Anthropic's post [Introducing Contextual Retrieval](https://www.anthropic.com/news/contextual-retrieval) measured retrieval failures across several knowledge domains (codebases, fiction, research papers and others) using "1 minus recall@20": the share of relevant chunks *not* found in the top 20. Their pipeline adds a short, chunk-specific context to each chunk before indexing ("contextual embeddings" and "contextual BM25"), then combines the two searches and optionally reranks. With their best embedding configuration, the reported results were:

- Contextual embeddings alone: failures reduced by 35% (5.7% → 3.7%).
- Contextual embeddings plus contextual BM25: reduced by 49% (5.7% → 2.9%).
- Plus reranking: reduced by 67% (5.7% → 1.9%).

They also note the cost: reranking adds latency at query time, and they reranked the top 150 candidates down to 20.

**What it teaches:** across real, varied documents, combining BM25 with embeddings and then reranking made fewer retrieval mistakes than any single method, but each step is a cost (index-time work, query-time latency) bought with measurements. Two details connect directly to Kestrel. "Contextual" chunks are a richer version of chapter 8's heading prefix ("Returns and refunds > Used items: ..."). And their numbers come from a large evaluation; on Kestrel's 21 questions, the same steps give smaller and noisier differences, as section 6 shows.

## 5. Build it: BM25, fusion, reranking and a choice of retriever

```bash
git checkout ch10
uv sync
```

### 5.1 BM25

```python title="kestrel/knowledge/bm25.py"
"""BM25: keyword search that weighs rare words above common ones and long texts below short ones."""

from __future__ import annotations

import math
from collections import Counter

from kestrel.knowledge.keyword import Hit, tokenize


def s_stem(word: str) -> str:
    """Harman's "S" stemmer: fold simple English plurals onto the singular (costs -> cost)."""
    if len(word) <= 3:
        return word
    if word.endswith("ies") and not word.endswith(("eies", "aies")):
        return word[:-3] + "y"
    if word.endswith("es") and not word.endswith(("aes", "ees", "oes")):
        return word[:-1]
    if word.endswith("s") and not word.endswith(("us", "ss")):
        return word[:-1]
    return word


def terms(text: str) -> list[str]:
    return [s_stem(w) for w in tokenize(text)]


class BM25Retriever:
    """Okapi BM25 over (id, title, text) items."""

    def __init__(self, items: list[tuple[str, str, str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.items = items
        self.k1, self.b = k1, b
        self._tf = [Counter(terms(f"{title} {text}")) for _, title, text in items]
        self._len = [sum(tf.values()) for tf in self._tf]
        self._avg = (sum(self._len) / len(items)) if items else 0.0
        df = Counter(term for tf in self._tf for term in tf)
        n = len(items)
        # Rare terms get a high weight, terms in nearly every item a weight near zero.
        self._idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def score(self, query_terms: set[str], i: int) -> float:
        tf, length = self._tf[i], self._len[i]
        total = 0.0
        for t in query_terms:
            f = tf.get(t, 0)
            if f:
                # More occurrences help, with diminishing returns (k1); long texts are discounted (b).
                total += self._idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * length / self._avg))
        return total

    def search(self, query: str, k: int = 3) -> list[Hit]:
        wanted = set(terms(query))
        if not wanted:
            return []
        scored = [(self.score(wanted, i), i) for i in range(len(self.items))]
        scored = sorted(((s, i) for s, i in scored if s > 0), key=lambda si: (-si[0], si[1]))
        return [Hit(*self.items[i], score=s) for s, i in scored[:k]]
```

The index is built once, when the retriever is created: term counts per chunk, chunk lengths, and an idf per term. `search` scores every chunk (fine for 40, and for tens of thousands; search engines use inverted indexes to skip chunks that share no terms) and, like the keyword retriever, returns nothing rather than zero-scored noise.

### 5.2 Fusion

```python title="kestrel/knowledge/hybrid.py"
"""Hybrid search: run several retrievers and fuse their rankings with reciprocal rank fusion (RRF)."""

from __future__ import annotations

from kestrel.knowledge.keyword import Hit, Retriever


def rrf(rankings: list[list[str]], k: int = 60) -> list[tuple[str, float]]:
    """Each list votes 1 / (k + rank) for each id it contains; ids are sorted by their total."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, 1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: -kv[1])  # stable: ties keep first-seen order


class HybridRetriever:
    def __init__(self, retrievers: list[Retriever], k_each: int = 10) -> None:
        self.retrievers = retrievers
        self.k_each = k_each  # how deep to look in each ranking before fusing

    def search(self, query: str, k: int = 3) -> list[Hit]:
        found: dict[str, Hit] = {}
        rankings = []
        for retriever in self.retrievers:
            hits = retriever.search(query, self.k_each)
            rankings.append([h.id for h in hits])
            for h in hits:
                found.setdefault(h.id, h)
        return [Hit(i, found[i].title, found[i].text, score) for i, score in rrf(rankings)[:k]]
```

`HybridRetriever` asks each retriever for its top 10, fuses the id lists with `rrf`, and returns the fused top *k*, keeping each hit's text from whichever retriever found it. The score on a fused hit is the RRF score (around 0.03), which only means something relative to other fused hits.

### 5.3 Reranking

```python title="kestrel/knowledge/rerank.py"
"""Reranking: a slower, more careful model re-scores the best few candidates from a fast search."""

from __future__ import annotations

from typing import Protocol

from kestrel.knowledge.keyword import Hit, Retriever
from kestrel.models.base import ModelUnavailable


class Reranker(Protocol):
    def score(self, query: str, texts: list[str]) -> list[float]: ...


class CrossEncoderReranker:
    """A cross-encoder reads the query and a passage together and scores how well the passage answers it."""

    def __init__(self, model: str = "Xenova/ms-marco-MiniLM-L-6-v2") -> None:
        self.model_name = model
        self._model = None

    def score(self, query: str, texts: list[str]) -> list[float]:
        if self._model is None:
            try:
                from fastembed.rerank.cross_encoder import TextCrossEncoder
                self._model = TextCrossEncoder(self.model_name)
            except Exception as exc:
                raise ModelUnavailable(
                    f"Cannot load reranking model {self.model_name} ({type(exc).__name__}). The first run "
                    "downloads it; check your connection, or set KESTREL_RETRIEVER=hybrid to search without it."
                ) from exc
        return [float(s) for s in self._model.rerank(query, texts)]


class RerankRetriever:
    def __init__(self, base: Retriever, reranker: Reranker, candidates: int = 10) -> None:
        self.base = base
        self.reranker = reranker
        self.candidates = candidates  # how many of the base search's results to re-score

    def search(self, query: str, k: int = 3) -> list[Hit]:
        hits = self.base.search(query, self.candidates)
        if not hits:
            return []
        scores = self.reranker.score(query, [h.text for h in hits])
        ranked = sorted(zip(scores, range(len(hits))), key=lambda si: (-si[0], si[1]))
        return [Hit(hits[i].id, hits[i].title, hits[i].text, s) for s, i in ranked[:k]]
```

`RerankRetriever` wraps any retriever: it asks for 10 candidates, has the reranker score each against the query, and returns the best *k* by that score. The cross-encoder loads lazily and, like the embedder, raises `ModelUnavailable` with an instruction if it can't be loaded (the first use downloads it: a 91 MB model file).

### 5.4 Choosing a retriever

A new setting, `KESTREL_RETRIEVER`, picks one of five: `hybrid` (the default: BM25 plus vectors), `rerank` (hybrid plus the cross-encoder), or the single methods `keyword`, `bm25` and `vector`, kept for comparison and debugging.

```python title="kestrel/cli.py"
def make_retriever(settings: Settings | None = None) -> Retriever:
    """The retriever named by KESTREL_RETRIEVER, over the shop's chunks."""
    settings = settings or load_settings()
    chunks = chunk_all(load_docs())
    items = [(c.id, c.heading, c.text) for c in chunks]
    if settings.retriever == "keyword":
        return KeywordRetriever(items)
    if settings.retriever == "bm25":
        return BM25Retriever(items)
    embedder = make_embedder(settings)
    vectors, _ = load_or_build_index(settings.index_dir, chunks, embedder)  # rebuilt if docs or model changed
    vector = VectorRetriever(chunks, embedder, vectors)
    if settings.retriever == "vector":
        return vector
    hybrid = HybridRetriever([BM25Retriever(items), vector])
    if settings.retriever == "hybrid":
        return hybrid
    return RerankRetriever(hybrid, CrossEncoderReranker())

```

And `kestrel search` shows what `search_docs` would return, without involving a model:

```python title="kestrel/cli.py"
def _search(args) -> int:
    settings = load_settings()
    print(f"{settings.retriever}: {args.query}")
    for hit in make_retriever(settings).search(args.query, k=args.k):
        print(f"  {hit.score:8.4f}  {hit.id}")
    return 0

```

### 5.5 Tests

```bash
uv run pytest -q
```

```
........................................................................ [ 92%]
...........                                                              [100%]
155 passed in 0.73s
```

New tests pin the S-stemmer on its edge cases ("gas", "glass", "shoes", "batteries"). For BM25 they check that a rare term outranks a common one, that a short passage beats a long one with the same match, that "cost" matches "costs", and that empty, stopword-only and unknown queries return nothing. RRF is checked against hand-computed values (`1/61 + 1/62` for an item ranked first and second). Hybrid search must include items found by only one retriever. Reranking must reorder by the reranker's scores (using a fake reranker) and ask the base retriever for 10 candidates, and a missing cross-encoder must give `ModelUnavailable`. The setting is validated. Every `KESTREL_RETRIEVER` value must build the right retriever *without* loading any model, and `kestrel search` must print its ranking.

### 5.6 Run it

The default, offline settings (BM25 plus the hashing embedder):

```bash
uv run kestrel search "how much does delivery cost?"
```

```
hybrid: how much does delivery cost?
    0.0328  shipping#delivery-options-and-costs
    0.0315  warranty#what-is-covered
    0.0315  shipping#lost-or-damaged-parcels
    0.0313  shipping#shipping-and-delivery
    0.0299  shipping#tracking
```

Chapter 7's keyword search ranked this page level with two irrelevant ones, because "cost" didn't match "costs". Now it's first.

With real embeddings and the reranker:

```bash
KESTREL_EMBEDDER=fastembed KESTREL_RETRIEVER=rerank uv run kestrel search "The clicker that lights my burner has stopped sparking"
```

```
rerank: The clicker that lights my burner has stopped sparking
   -2.0537  stoves#igniter-not-working
  -11.4201  stoves#fuel
  -11.4316  warranty#what-is-not-covered
  -11.4479  warranty#warranty
  -11.4485  warranty#what-is-covered
```

Reranker scores are raw model outputs (logits): only the order and the *gaps* mean anything. Here the gap is large. The igniter section scores −2.05; the next is more than nine points lower.

## 6. Walk-through: five retrievers, measured

All five on the 23-question test set from chapter 8, with real embeddings, timing each query on a laptop CPU:

```python
import time

from kestrel.knowledge.bm25 import BM25Retriever
from kestrel.knowledge.chunking import chunk_all
from kestrel.knowledge.docs import load_docs
from kestrel.knowledge.embed import FastEmbedder
from kestrel.knowledge.evalset import load_evalset, recall_at_k, report
from kestrel.knowledge.hybrid import HybridRetriever
from kestrel.knowledge.index import load_or_build_index
from kestrel.knowledge.keyword import KeywordRetriever
from kestrel.knowledge.rerank import CrossEncoderReranker, RerankRetriever
from kestrel.knowledge.vector import VectorRetriever

chunks, cases = chunk_all(load_docs()), load_evalset()
items = [(c.id, c.heading, c.text) for c in chunks]
fast = FastEmbedder()
vectors, _ = load_or_build_index("var/index", chunks, fast)
vector = VectorRetriever(chunks, fast, vectors)
hybrid = HybridRetriever([BM25Retriever(items), vector])
retrievers = {
    "keyword": KeywordRetriever(items),
    "bm25": BM25Retriever(items),
    "vector (bge-small)": vector,
    "hybrid (bm25 + vector)": hybrid,
    "hybrid + rerank": RerankRetriever(hybrid, CrossEncoderReranker()),
}
retrievers["hybrid + rerank"].search("warm-up", 3)  # load the reranking model before timing
for name, r in retrievers.items():
    started = time.perf_counter()
    r1, r3 = recall_at_k(r, cases, 1), recall_at_k(r, cases, 3)
    ms = (time.perf_counter() - started) * 1000 / (2 * len(cases))
    print(f"{name:24} recall@1 {r1:.2f}  recall@3 {r3:.2f}  {ms:6.1f} ms/query")
```

```
keyword                  recall@1 0.52  recall@3 0.86     0.0 ms/query
bm25                     recall@1 0.57  recall@3 0.81     0.0 ms/query
vector (bge-small)       recall@1 0.71  recall@3 0.95     4.9 ms/query
hybrid (bm25 + vector)   recall@1 0.76  recall@3 0.90     4.7 ms/query
hybrid + rerank          recall@1 0.81  recall@3 0.90   126.3 ms/query
```

(The keyword and BM25 timings round to zero: well under a tenth of a millisecond.)

Read it column by column.

- **Recall@1 climbs at every step, from 0.52 to 0.81.** With hybrid search and reranking, the right passage comes *first* for 17 of 21 answerable questions. For an agent this is the number that matters most: models lean hardest on the first result, and chapter 11's citations will point at it.
- **Recall@3 does not.** Vector search alone found something right in the top three for 20 of 21; hybrid, with or without the reranker, for 19. Which questions?

```python
for name in ["keyword", "bm25", "vector (bge-small)", "hybrid (bm25 + vector)"]:
    missed = [q for q, ok, got in report(retrievers[name], cases, 3) if not ok and next(c for c in cases if c.question == q).expected]
    print(f"  {name}: {missed}")
```

```
  keyword: ['Can I take my stove fuel on a plane?', 'Can I come and pick my order up in person?', 'Do you ship to France?']
  bm25: ['Can I swap my jacket for a bigger size?', 'Can I take my stove fuel on a plane?', 'Can I come and pick my order up in person?', 'Do you ship to France?']
  vector (bge-small): ['Can I swap my jacket for a bigger size?']
  hybrid (bm25 + vector): ['Can I swap my jacket for a bigger size?', 'Can I come and pick my order up in person?']
```

  Vector search found "pick my order up in person" only third. BM25 was confidently wrong about it: "person" matched the FAQ about contacting a person, and "order" matched several others. Fused, the right answer slipped to fourth. **Fusion helps when one method is right and the other has nothing to say; it can hurt when one method is confidently wrong.** BM25 is confidently wrong whenever a question shares common words with the wrong passage.
- **BM25 scored *below* plain keyword counting at three** (0.81 against 0.86). With plurals folded, "jacket" now matches the rain-jackets section, and rare-term weighting gave it a large lead (9.7 against 2.3 for the exchanges section, which fell to fourth). On 21 questions, one question is five points.
- **Reranking costs 25 times the latency.** About 126 ms per query on a laptop CPU for 10 candidates, against about 5 ms for hybrid search. (Timings depend on the machine. A later rerun of this script at the `ch10` tag on another laptop gave 88 ms and 3 ms; the recall figures were identical.) For a chat answer that already takes seconds that's affordable; for autocomplete it wouldn't be.

So is hybrid search worth it here? This test set was written to probe *paraphrases*, because those were chapter 8's failures, and paraphrases are what embeddings are good at. Hybrid search's case rests on the opposite kind of question: exact terms. So here is a separate probe of five questions a customer might type straight off a label or a page. They are kept out of the test set because they were written *after* seeing the results above, and a test set tuned after the fact flatters whatever it was tuned for.

```python
probe = [  # exact terms a customer might copy from a label or a page
    EvalCase("Do your stoves take EN 417 canisters?", ["stoves#fuel"]),
    EvalCase("What does EN 13537 mean?", ["sleeping-bags#temperature-ratings"]),
    EvalCase("where is C7 for measuring", ["sizing#backpack-sizing"]),
    EvalCase("Ridge 2 max wind speed", ["tents#pitching-in-wind"]),
    EvalCase("Aspen -5 limit", ["sleeping-bags#temperature-ratings"]),
]
```

```
bm25                     recall@1 1.00  recall@3 1.00 []
vector (bge-small)       recall@1 0.60  recall@3 1.00 ['Do your stoves take EN 417 canisters?', 'What does EN 13537 mean?']
hybrid (bm25 + vector)   recall@1 1.00  recall@3 1.00 []
hybrid + rerank          recall@1 1.00  recall@3 1.00 []
```

The list after each line shows the questions *not* ranked first. Embeddings put the two standards codes ("EN 417", "EN 13537") on the right topic but not first: to the embedding, "EN 417" is just "something about stove gas". BM25 treats the rare token "417" as decisive. Hybrid search keeps both strengths. This is BEIR's finding again, and the reason the default is `hybrid`: on paraphrases it costs us one question at *k* = 3; on exact terms it gains two at *k* = 1. The honest summary for Kestrel is that the differences are a question or two each way, and a bigger test set with both kinds of question (Part III) is how the choice should finally be made.

Last, the reranker's scores for the questions chapter 9 worried about:

```python
for q in ["The clicker that lights my burner has stopped sparking", "Can I swap my jacket for a bigger size?",
          "Do you sell kayaks?", "What is the weather forecast for Snowdon this weekend?"]:
    hits = retrievers["hybrid + rerank"].search(q, 2)
    print(f"  {hits[0].score:7.2f} {hits[0].id:34} (next {hits[1].score:6.2f})  <- {q!r}")
```

```
    -2.05 stoves#igniter-not-working         (next -11.42)  <- 'The clicker that lights my burner has stopped sparking'
    -1.00 sizing#rain-jackets                (next  -9.81)  <- 'Can I swap my jacket for a bigger size?'
    -8.03 faq#do-you-sell-gift-cards         (next -10.95)  <- 'Do you sell kayaks?'
   -11.14 sleeping-bags#washing              (next -11.14)  <- 'What is the weather forecast for Snowdon this weekend?'
```

Compared with chapter 9's cosine scores (0.695 for a right answer, 0.604 for no answer), the cross-encoder separates far better: the two questions the documents can't answer score −8 and −11, the answered ones −2 and −1. But look at the second line. The reranker is *very* sure the rain-jacket sizing section answers "can I swap my jacket for a bigger size?". It's on topic, it's about jackets and sizes, and it is not the answer (exchanges are in the returns policy, ranked lower). A high reranker score means "this passage looks like it answers the question", which is close to, but not the same as, "it does". Chapter 11 uses these scores to cut obvious non-answers, and asks the model to say when the passages don't actually answer.

## 7. Pitfalls

- **Adding scores from different retrievers.** BM25, cosine and cross-encoder scores have different scales and meanings. Fuse ranks (RRF), or calibrate on data.
- **Reranking too few candidates.** The reranker can only reorder what it's given; if the answer is 12th and you rerank 10, it's gone.
- **Reranking everything.** Cross-encoders are slow; that's the reason for the two stages.
- **Assuming each step helps.** On Kestrel's test set, BM25 was worse than simple counting at *k* = 3, and fusion lost a question vector search had. Measure each step.
- **Tuning the test set to the result.** Write probe questions separately and say so, or the numbers flatter your last change.
- **Reading reranker scores as truth.** A confident score for an on-topic non-answer is common. The model and the citation check (ch. 11) are the next line of defence.

## 8. Self-check

1. In BM25, why is "mould" worth more than "tent" in Kestrel's documents?
2. Why does RRF use ranks instead of scores?
3. What does a cross-encoder see that a bi-encoder (embedding model) doesn't, and why can't it replace vector search?
4. Hybrid search found 19 of 21 at *k* = 3, vector search alone 20. Why might hybrid still be the right default?
5. Why were the exact-term probe questions kept out of the test set?
6. The reranker scored the rain-jacket sizing section −1.00 for the "swap my jacket" question. What does that tell you about using reranker scores to decide whether retrieval succeeded?

<details>
<summary>Answers</summary>

1. "Tent" appears in many chunks, so finding it says little about which chunk is right; "mould" appears in one, so its idf, and its weight, is much higher.
2. Different retrievers' scores have different scales and meanings and can't be meaningfully added; positions in each ranking can.
3. It reads the query and passage together, so it can judge whether the passage answers the question, not just whether it's on the topic. It has to run once per (query, passage) pair with nothing computed in advance, which is too slow for every chunk; it reranks a shortlist instead.
4. The test set mostly probes paraphrases, where embeddings shine; on exact terms (codes, standards) embeddings rank the right passage lower, and hybrid search kept all five first. Real customers ask both kinds of question.
5. They were written after seeing the results, to probe a suspected gap; adding them would tilt the test set toward the method they were written to favour.
6. That a high score means "looks like it answers it", not "answers it". Scores can cut obvious non-answers, but can't certify that the top passage is the answer.

</details>

## Key terms

- **BM25:** a keyword ranking function weighting rare terms (idf), saturating repeated terms (`k1`) and discounting long passages (`b`).
- **IDF (inverse document frequency):** a term's weight, higher when fewer chunks contain it.
- **Stemming:** reducing words to a common form (here only plurals) so variants match.
- **Hybrid search:** running keyword and vector search and combining their results.
- **Reciprocal rank fusion (RRF):** merging rankings by summing 1/(60 + rank) per item.
- **Bi-encoder / cross-encoder:** a model that embeds query and passage separately / one that scores them together.
- **Retrieve then rerank:** a fast search for candidates followed by a slow, accurate re-scoring of the few best.

## Sources

- Anthropic, "Introducing Contextual Retrieval" (19 September 2024): https://www.anthropic.com/news/contextual-retrieval
- Robertson and Zaragoza, "The Probabilistic Relevance Framework: BM25 and Beyond" (2009): https://www.staff.city.ac.uk/~sbrp622/papers/foundations_bm25_review.pdf
- Cormack, Clarke and Büttcher, "Reciprocal Rank Fusion outperforms Condorcet and individual Rank Learning Methods" (SIGIR 2009): https://plg.uwaterloo.ca/~gvcormac/cormacksigir09-rrf.pdf
- Nogueira and Cho, "Passage Re-ranking with BERT" (2019): https://arxiv.org/abs/1901.04085
