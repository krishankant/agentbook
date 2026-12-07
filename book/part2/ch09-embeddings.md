# 9 · Embeddings and vector search

> **In this chapter:** what an embedding is and why texts with the same meaning but different words end up close together; how vector search ranks passages by cosine similarity; why queries and passages can be embedded differently; and why an index must know when it is out of date. Kestrel gets an `Embedder` interface with two implementations (a deterministic hashing embedder for tests, and bge-small run on the CPU in-process for real use), a vector retriever, a saved index with a fingerprint, and a `kestrel index` command. On the test set, real embeddings find three of the four answerable questions keyword search missed, and lose one it found.
>
> **Code:** `git checkout ch09`

---

## 1. The idea in one sentence

**An embedding model turns a piece of text into a list of numbers (a vector) such that texts with similar meanings get similar vectors, so "the clicker that lights my burner" can find the passage about the piezo igniter without sharing a single important word with it; vector search embeds every chunk once, embeds each query when it arrives, and returns the chunks whose vectors point most nearly the same way.**

Chapter 8 ended with a list of misses, every one a vocabulary mismatch: "plane" against "aircraft", "pick up in person" against "visitors or collections", "France" against "United Kingdom". No amount of counting shared words fixes those. Comparing meanings does.

## 2. An analogy: a map of meanings

Imagine a huge map on which every possible sentence has a location, placed so that sentences meaning similar things are near each other. "How do I get my money back?" sits right next to "When will I get my refund?", even though they share no important word. "Gas canisters cannot be taken on aircraft" sits near "Can I take my stove fuel on a plane?". "Do you sell kayaks?" sits somewhere near other questions about what a shop stocks.

- **An embedding is a location on that map:** a list of coordinates. Kestrel's real model uses 384 of them instead of two, but the idea is the same.
- **Indexing** is placing each chunk on the map, once.
- **Searching** is placing the question on the map and picking the nearest chunks.

**Where the analogy breaks down:** "near" means *related*, not *answers it*. A question and a passage on the same topic are close whether or not the passage answers the question, and a question the documents can't answer still has nearest neighbours. They are just not very near. Section 6 measures exactly how near, and it is uncomfortably close.

## 3. The general architecture

### 3.1 Vectors and similarity

An embedding model is a neural network trained on very large numbers of text pairs that should be close (a question and its answer, a sentence and its paraphrase) and pairs that should be far apart. What it produces for a text is a vector: Kestrel's model, `BAAI/bge-small-en-v1.5`, produces 384 numbers.

To compare two vectors, the standard measure is **cosine similarity**: the cosine of the angle between them. It is 1 when they point the same way, 0 when they are unrelated (at right angles), and negative when they point apart. Kestrel scales every vector to length 1 when it is created; then the cosine is just the **dot product** (multiply matching coordinates and add up), and ranking 40 chunks is a single matrix multiplication.

### 3.2 Two pipelines

```mermaid
flowchart TB
    subgraph index["Indexing (once, when the documents change)"]
        C["chunks"] --> EP["embed as passages"] --> V[("vectors + chunk list<br/>+ fingerprint")]
    end
    subgraph query["Searching (every question)"]
        Q["query"] --> EQ["embed as a query"] --> S["cosine with every vector<br/>(one matrix multiply)"] --> K["top k chunks"]
    end
    V --> S
```

Embedding is the slow part, so it happens once per chunk at indexing time, not on every search. The saved index is the vectors plus the list of chunks they belong to.

### 3.3 Query and passage are not the same kind of text

A question ("can I take fuel on a plane?") is short and asks; a passage ("Gas canisters cannot be taken on aircraft...") is longer and states. Many embedding models are trained to treat the two differently, usually by putting an instruction or a marker in front of queries. For bge, the [model card](https://huggingface.co/BAAI/bge-small-en-v1.5) suggests prefixing retrieval queries with "Represent this sentence for searching relevant passages: ", and says the v1.5 models were released to retrieve well without it. fastembed exposes the two modes as `query_embed` and `passage_embed`, applying whatever prefix a model *requires*; for bge-small v1.5 it adds none. Kestrel's `Embedder` interface mirrors this with `embed` (passages) and `embed_query`, so a model that needs different treatment gets it in one place. Section 6 measures what bge's optional instruction is worth here. What never works is embedding queries and passages with different *models*.

### 3.4 When the index is wrong

An index is a copy of your documents in another form, and copies go stale. Three ways it happens:

1. **A document changes** and the index isn't rebuilt: search returns the old text. For a support agent that's an outdated policy, delivered confidently.
2. **The embedding model changes** (a new version, a different model): old vectors and new query vectors live on different maps, and similarity between them is meaningless. Nothing crashes; results are just wrong.
3. **The chunking changes:** vectors no longer line up with the chunk list.

Kestrel guards all three with a **fingerprint**: a hash of every chunk's id and text plus the model's name, saved with the index. On startup, if the fingerprint of the current documents and model doesn't match the saved one, the index is rebuilt.

### 3.5 Where vector databases fit

With 40 chunks, comparing the query to every vector takes microseconds. With millions, you need an **approximate nearest-neighbour** index (HNSW is the most common) that finds *nearly* the best matches without comparing against everything, and usually a **vector database** to store, update and filter it. Kestrel doesn't need one, and adding one now would teach the database rather than retrieval. The `Retriever` interface means it could be swapped in later without touching the tool or the agent.

## 4. Real example: dense retrieval out of its comfort zone (BEIR, 2021)

By 2020, neural "dense" retrievers, which embed queries and passages and compare vectors as this chapter does, were beating the classic keyword method BM25 on standard benchmarks. Thakur and colleagues asked whether that held up on data the models hadn't been trained for. Their benchmark, [BEIR](https://arxiv.org/abs/2104.08663), put 10 retrieval systems through 18 public datasets from different domains: biomedical, financial, argument retrieval, fact checking and others.

The result, in the paper's own words: "BM25 is a robust baseline", and "dense and sparse-retrieval models are computationally more efficient but often underperform other approaches, highlighting the considerable room for improvement in their generalization capabilities."

**What it teaches:** embeddings are not a strict upgrade on keyword search. They are a different tool, with different failures. They find paraphrases keyword search can't, but they can miss exact terms (a product code, a rare word), and their quality depends on how close your text is to what the model was trained on. Kestrel's own numbers below show both effects on a small scale, and chapter 10 combines the two kinds of search for exactly this reason.

## 5. Build it: embedders, a vector retriever and an index

```bash
git checkout ch09
uv sync
```

`uv sync` now installs `fastembed` (and with it `numpy` and the ONNX runtime). fastembed runs embedding models on the CPU, inside the Python process: no server, no API key, and the same code runs on a laptop and, in Part V, on Cloud Run.

### 5.1 Two embedders

```python title="kestrel/knowledge/embed.py"
"""Embeddings: turn text into vectors, so texts with similar meaning are close together.

HashEmbedder is the "fake model" of embeddings: deterministic, offline, instant,
and only as smart as shared words. FastEmbedder runs a real embedding model
(bge-small, 384 dimensions) on the CPU, inside this process.
"""

from __future__ import annotations

import hashlib
from typing import Protocol

import numpy as np

from kestrel.knowledge.keyword import tokenize
from kestrel.models.base import ModelUnavailable


class Embedder(Protocol):
    name: str
    dims: int

    def embed(self, texts: list[str]) -> np.ndarray: ...   # passages: one unit-length row per text

    def embed_query(self, text: str) -> np.ndarray: ...    # a search query: one unit-length vector


def _normalise(rows: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(rows, axis=1, keepdims=True)
    return np.divide(rows, norms, out=np.zeros_like(rows), where=norms > 0)


class HashEmbedder:
    """Each word adds +1 or -1 to one of `dims` slots chosen by a hash of the word."""

    def __init__(self, dims: int = 256) -> None:
        self.dims = dims
        self.name = f"hash-{dims}"

    def embed(self, texts: list[str]) -> np.ndarray:
        rows = np.zeros((len(texts), self.dims), dtype=np.float32)
        for i, text in enumerate(texts):
            for word in tokenize(text):
                h = int.from_bytes(hashlib.blake2b(word.encode(), digest_size=8).digest(), "big")
                rows[i, h % self.dims] += 1.0 if (h >> 32) & 1 else -1.0
        return _normalise(rows)

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed([text])[0]


class FastEmbedder:
    """A real embedding model run locally with fastembed (ONNX). Downloads it once, then works offline."""

    def __init__(self, model: str = "BAAI/bge-small-en-v1.5") -> None:
        self.model_name = model
        self.name = f"fastembed:{model}"
        self.dims = 384
        self._model = None

    def _load(self):
        if self._model is None:
            try:
                from fastembed import TextEmbedding
                self._model = TextEmbedding(self.model_name)
            except Exception as exc:  # no package, no network for the first download, bad cache...
                raise ModelUnavailable(
                    f"Cannot load embedding model {self.model_name} ({type(exc).__name__}). The first run "
                    "downloads it; check your connection, or set KESTREL_EMBEDDER=hash to work offline."
                ) from exc
        return self._model

    def embed(self, texts: list[str]) -> np.ndarray:
        rows = np.array(list(self._load().passage_embed(texts)), dtype=np.float32)
        return _normalise(rows)

    def embed_query(self, text: str) -> np.ndarray:
        # fastembed's query mode applies a model's query prefix where its makers require one;
        # for bge-small-en-v1.5 it adds none (chapter 9 measures adding bge's suggested instruction).
        row = np.array(list(self._load().query_embed([text])), dtype=np.float32)
        return _normalise(row)[0]
```

- **`HashEmbedder`** is to embeddings what the fake model is to language models: deterministic, offline and instant, so every test can run without downloading anything. Each word is hashed (with `blake2b`, because Python's built-in `hash()` changes between runs) to one of 256 slots and adds +1 or -1 there. Texts that share words share slots, so it behaves like keyword search in vector form. It knows nothing about meaning.
- **`FastEmbedder`** loads `BAAI/bge-small-en-v1.5`, a small, widely used English embedding model (384 dimensions), on first use. The first run downloads it (fastembed's quantized ONNX version: a 66 MB model file) to a cache folder, by default under the system's temporary directory; after that it works offline. Part V builds the model into the container image so a deployed service never downloads anything at startup. If loading fails, it raises `ModelUnavailable` with an instruction, the same contract as the model adapters in chapter 1.
- Both return **unit-length** float32 vectors, so the dot product is the cosine. A text with no words embeds to all zeros, which `_normalise` leaves at zero rather than dividing by zero.

### 5.2 The vector retriever

```python title="kestrel/knowledge/vector.py"
"""Vector search: rank chunks by the cosine similarity of their embeddings to the query's."""

from __future__ import annotations

import numpy as np

from kestrel.knowledge.chunking import Chunk
from kestrel.knowledge.embed import Embedder
from kestrel.knowledge.keyword import Hit


class VectorRetriever:
    def __init__(self, chunks: list[Chunk], embedder: Embedder, vectors: np.ndarray | None = None) -> None:
        self.chunks = chunks
        self.embedder = embedder
        self.vectors = vectors if vectors is not None else embedder.embed([c.text for c in chunks])

    def search(self, query: str, k: int = 3) -> list[Hit]:
        q = self.embedder.embed_query(query)
        if not q.any():  # no words we can embed: nothing can be similar to it
            return []
        scores = self.vectors @ q  # rows and q are unit length, so the dot product is the cosine
        best = np.argsort(-scores, kind="stable")[:k]
        return [Hit(self.chunks[i].id, self.chunks[i].heading, self.chunks[i].text, float(scores[i])) for i in best]
```

`self.vectors @ q` computes the cosine of the query with all chunks at once; `argsort` on the negated scores ranks them, best first. A query with nothing to embed returns nothing, as chapter 7's retriever does.

### 5.3 The index

```python title="kestrel/knowledge/index.py"
"""The vector index on disk: embeddings are computed once and reused until the documents change."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import numpy as np

from kestrel.knowledge.chunking import Chunk
from kestrel.knowledge.embed import Embedder


def fingerprint(chunks: list[Chunk], embedder_name: str) -> str:
    """Changes whenever a chunk's id or text, or the embedding model, changes."""
    h = hashlib.sha256(embedder_name.encode())
    for c in chunks:
        h.update(f"\0{c.id}\0{c.text}".encode())
    return h.hexdigest()


def save_index(folder: str | Path, chunks: list[Chunk], vectors: np.ndarray, fp: str) -> None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    np.save(folder / "vectors.npy", vectors)
    meta = {"fingerprint": fp, "chunks": [asdict(c) for c in chunks]}
    (folder / "chunks.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")


def load_index(folder: str | Path) -> tuple[list[Chunk], np.ndarray, str] | None:
    folder = Path(folder)
    if not (folder / "vectors.npy").exists() or not (folder / "chunks.json").exists():
        return None
    try:
        meta = json.loads((folder / "chunks.json").read_text(encoding="utf-8"))
        return [Chunk(**c) for c in meta["chunks"]], np.load(folder / "vectors.npy"), meta["fingerprint"]
    except (ValueError, KeyError, TypeError, OSError):  # unreadable (e.g. a save cut short): treat as missing
        return None


def load_or_build_index(folder: str | Path, chunks: list[Chunk], embedder: Embedder) -> tuple[np.ndarray, bool]:
    """The saved vectors if they match these chunks and this model; otherwise embed again and save.

    Returns (vectors, rebuilt).
    """
    fp = fingerprint(chunks, embedder.name)
    saved = load_index(folder)
    if saved is not None and saved[2] == fp:
        return saved[1], False
    vectors = embedder.embed([c.text for c in chunks])
    save_index(folder, chunks, vectors, fp)
    return vectors, True
```

The index is two files in `var/index/`: `vectors.npy` (a numpy array, 40 × 384) and `chunks.json` (the chunk list and the fingerprint). `load_or_build_index` is the one function the rest of the app calls. It reuses the saved vectors only when the fingerprint matches; otherwise it embeds everything again and saves. An index that can't be read at all, for instance a `chunks.json` cut short because the process was killed while saving, is treated as missing and rebuilt rather than crashing every request. In Part V, `kestrel index` runs while the container image is built, so the deployed service starts with an index that matches its documents.

### 5.4 Settings and the CLI

Two new settings: `KESTREL_EMBEDDER` (`hash`, the default, or `fastembed`) and `KESTREL_INDEX_DIR` (default `var/index`). The default is the offline one for the same reason the default model is `fake`: every command in this book works on a fresh machine with no network. Use `fastembed` for real answers.

```python title="kestrel/config.py"
def _choice(env: Mapping[str, str], name: str, allowed: tuple[str, ...]) -> str:
    value = env.get(name, "").strip().lower() or allowed[0]
    if value not in allowed:
        raise ValueError(f"Unknown {name} {value!r}. Use one of: {', '.join(allowed)}")
    return value
```

```python title="kestrel/cli.py"
def make_embedder(settings: Settings) -> Embedder:
    return FastEmbedder() if settings.embedder == "fastembed" else HashEmbedder()


def make_retriever(settings: Settings | None = None) -> Retriever:
    """Vector search over chunks, using the saved index (rebuilt if the documents or the model changed)."""
    settings = settings or load_settings()
    chunks = chunk_all(load_docs())
    embedder = make_embedder(settings)
    vectors, _ = load_or_build_index(settings.index_dir, chunks, embedder)
    return VectorRetriever(chunks, embedder, vectors)
```

```python title="kestrel/cli.py"
def _index(args) -> int:
    settings = load_settings()
    chunks = chunk_all(load_docs())
    embedder = make_embedder(settings)
    started = time.monotonic()
    _, rebuilt = load_or_build_index(settings.index_dir, chunks, embedder)
    if rebuilt:
        print(f"indexed {len(chunks)} chunks with {embedder.name} ({embedder.dims} dims) "
              f"in {time.monotonic() - started:.1f}s -> {settings.index_dir}")
    else:
        print(f"index up to date: {len(chunks)} chunks, {embedder.name}, {settings.index_dir}")
    return 0

```

### 5.5 Tests

A new `tests/conftest.py` sets `KESTREL_EMBEDDER=hash` and a temporary `KESTREL_INDEX_DIR` for every test, so no test downloads a model or writes to the real index.

```bash
uv run pytest -q
```

```
........................................................................ [ 56%]
........................................................                 [100%]
128 passed in 0.82s
```

New tests cover the hashing embedder (deterministic, unit length, texts with shared words scoring higher, zero for no words). They cover `FastEmbedder` failing cleanly when the package can't be imported, using the test's own fake import so nothing is downloaded. They cover vector ranking, empty queries, precomputed vectors, and the index round trip. They also check the fingerprint changing with the text and with the model, the index being rebuilt when a chunk is edited, and an index file cut short (as when the process is killed mid-save) being rebuilt rather than crashing the app. The CLI tests check that `kestrel index` builds and then reports "up to date", and that a failing embedder exits with code 2 and the instruction.

### 5.6 Run it

```bash
KESTREL_EMBEDDER=fastembed uv run kestrel index
KESTREL_EMBEDDER=fastembed uv run kestrel index
```

```
indexed 40 chunks with fastembed:BAAI/bge-small-en-v1.5 (384 dims) in 5.2s -> var/index
index up to date: 40 chunks, fastembed:BAAI/bge-small-en-v1.5, var/index
```

Embedding all 40 chunks took 5.2 seconds on a laptop CPU, including loading the model (it was already downloaded). The second run found a matching fingerprint and did nothing. The whole index is 80 KB on disk.

```bash
KESTREL_EMBEDDER=fastembed uv run kestrel ask --verbose "can I take my stove fuel on a plane? what's the policy?"
```

The search's three results, by id:

```
stoves#travelling-with-a-stove
shipping#gas-canisters-and-fuel
stoves#using-a-stove-safely
```

The passage that answers it ("Gas canisters cannot be taken on aircraft") is first. In chapter 8 it wasn't in the top three at all.

## 6. Walk-through: what real embeddings changed

The same 23 questions, three retrievers: chapter 8's keyword search over chunks, vector search with the hashing embedder, and vector search with bge-small.

```python
from kestrel.knowledge.chunking import chunk_all
from kestrel.knowledge.docs import load_docs
from kestrel.knowledge.embed import FastEmbedder, HashEmbedder
from kestrel.knowledge.evalset import load_evalset, recall_at_k, report
from kestrel.knowledge.index import load_or_build_index
from kestrel.knowledge.keyword import KeywordRetriever
from kestrel.knowledge.vector import VectorRetriever

chunks = chunk_all(load_docs())
cases = load_evalset()
fast = FastEmbedder()
vectors, _ = load_or_build_index("var/index", chunks, fast)
retrievers = {
    "keyword": KeywordRetriever([(c.id, c.heading, c.text) for c in chunks]),
    "vector (hash)": VectorRetriever(chunks, HashEmbedder()),
    "vector (bge-small)": VectorRetriever(chunks, fast, vectors),
}
for name, r in retrievers.items():
    print(f"{name:20} recall@1 {recall_at_k(r, cases, 1):.2f}  recall@3 {recall_at_k(r, cases, 3):.2f}")
```

```
keyword              recall@1 0.52  recall@3 0.86
vector (hash)        recall@1 0.38  recall@3 0.62
vector (bge-small)   recall@1 0.71  recall@3 0.95
```

Three things to read from this:

- **Real embeddings are the best of the three here,** at both *k*. Recall@1 rose from 0.52 to 0.71: the right passage came *first* for 15 of 21 answerable questions instead of 11.
- **"Vector search" is not magic by itself.** The hashing embedder is vector search too, and it is the worst of the three. It has keyword search's blindness to meaning, and it adds hash collisions and dilutes the score of long chunks. What helps is the *model*, not the vectors.
- On 21 questions, one question is about 5 points of recall. Differences of that size need more questions before you trust them; Part III builds a bigger, sturdier test set for the whole agent.

Which questions changed?

```python
kw = {q: ok for q, ok, _ in report(retrievers["keyword"], cases, 3)}
for q, ok, got in report(retrievers["vector (bge-small)"], cases, 3):
    if ok != kw[q]:
        print(f"  {'NOW FOUND' if ok else 'NOW MISSED'} {q!r} -> {got}")
    elif not ok:
        print(f"  STILL MISSED {q!r} -> {got}")
```

```
  NOW MISSED 'Can I swap my jacket for a bigger size?' -> ['sizing#rain-jackets', 'sizing#still-not-sure', 'returns#used-items']
  NOW FOUND 'Can I take my stove fuel on a plane?' -> ['stoves#travelling-with-a-stove', 'shipping#gas-canisters-and-fuel', 'stoves#using-a-stove-safely']
  NOW FOUND 'Can I come and pick my order up in person?' -> ['faq#can-i-change-or-cancel-my-order', 'faq#do-you-offer-discounts', 'faq#do-you-have-a-shop-i-can-visit']
  NOW FOUND 'Do you ship to France?' -> ['shipping#shipping-and-delivery', 'shipping#delivery-options-and-costs', 'shipping#tracking']
  STILL MISSED 'Do you sell kayaks?' -> ['faq#do-you-have-a-shop-i-can-visit', 'returns#returns-and-refunds', 'sizing#still-not-sure']
  STILL MISSED 'What is the weather forecast for Snowdon this weekend?' -> ['sleeping-bags#temperature-ratings', 'sleeping-bags#down-and-synthetic', 'tents#pitching-in-wind']
```

- **Three vocabulary mismatches fixed:** "plane" found "aircraft", "pick up in person" found the FAQ about visiting (third), and "France" found the delivery options page that says "United Kingdom" only.
- **One new miss, and it is instructive.** "Can I swap my jacket for a bigger size?" is about *exchanges*, but its meaning sits close to *sizing*: jackets, a bigger size. The embedding put the sizing sections first and the exchanges section outside the top three. Keyword search had found it, third, through the single word "size" ("place a new order for the size or colour you want"), which is closer to luck than understanding, but it counts. Embeddings capture what a text is *about*; this question is about sizing on the surface and about returns underneath. This is BEIR's lesson in miniature: neither method dominates.
- **The no-answer questions still return three results each.** Vector search *always* returns its top *k*; everything has nearest neighbours.

Does bge's optional query instruction (section 3.3) help? A subclass that adds it to each query, against the same index:

```python
INSTRUCTION = "Represent this sentence for searching relevant passages: "

class WithInstruction(FastEmbedder):
    def embed_query(self, text):
        return super().embed_query(INSTRUCTION + text)
```

```
query as given           recall@1 0.71  recall@3 0.95
with bge's instruction   recall@1 0.76  recall@3 0.95
```

One more question ranked first, none gained in the top three: a difference of one question out of 21, too small to act on. Kestrel keeps fastembed's default. It is the kind of choice the larger test set in Part III can settle.

How confident are those neighbours? Look at the scores:

```python
for h in retrievers["vector (bge-small)"].search("The clicker that lights my burner has stopped sparking", k=5):
    print(f"  {h.score:.3f}  {h.id}")
for q in ["Do you sell kayaks?", "What is the weather forecast for Snowdon this weekend?"]:
    h = retrievers["vector (bge-small)"].search(q, k=1)[0]
    print(f"  {h.score:.3f}  {h.id}  <- {q!r}")
```

```
  0.695  stoves#igniter-not-working
  0.542  warranty#how-to-make-a-claim
  0.492  warranty#repairs
  0.489  stoves#fuel
  0.484  warranty#what-is-not-covered

  0.604  faq#do-you-have-a-shop-i-can-visit  <- 'Do you sell kayaks?'
  0.585  sleeping-bags#temperature-ratings  <- 'What is the weather forecast for Snowdon this weekend?'
```

The "clicker" question found the igniter section with a clear lead (0.695, then 0.542). But questions the documents *cannot* answer score 0.60 and 0.585, higher than the second-best result of a question they *can* answer. Cosine scores are not probabilities, and their scale depends on the model; a cut-off of "ignore anything under 0.6" would drop real answers and still keep the kayak question. Deciding when retrieval found nothing useful takes more than a threshold on one score. Chapter 10 adds a reranker, whose scores separate better. Chapter 11 makes the model say "I don't know" when the passages don't answer the question, and checks that it does.

## 7. Pitfalls

- **Mixing models.** Vectors from one embedding model can't be compared with another's. The fingerprint includes the model name for this reason.
- **A stale index.** Re-embed when documents change, or rebuild automatically from a fingerprint, as here.
- **Embedding queries as passages** (or the reverse) with a model trained to treat them differently. Use the model's query and passage modes.
- **Assuming vectors beat keywords.** Measure. Embeddings miss exact terms and can rank topic over answer.
- **Treating cosine scores as confidence.** They are relative, model-specific and poorly separated between "answers it" and "same topic".
- **Reaching for a vector database first.** For thousands of chunks, a numpy array is simpler, faster to build and easier to debug. Add the database when the numbers demand it.

## 8. Self-check

1. In one sentence, what does an embedding model do?
2. Why does Kestrel scale every vector to length 1?
3. Why did the hashing embedder score *lower* than keyword search, when both match on words?
4. What three changes make a saved index wrong, and how does the fingerprint catch them?
5. Why did "Can I swap my jacket for a bigger size?" get worse with embeddings?
6. The kayak question's top result scored 0.604. Why can't Kestrel just ignore results under 0.65?

<details>
<summary>Answers</summary>

1. It maps a text to a vector so that texts with similar meanings get vectors pointing in similar directions.
2. So the cosine similarity is simply the dot product, and every chunk can be scored with one matrix multiplication.
3. Hashing adds collisions (different words sharing a slot, sometimes with opposite signs) and normalising dilutes each word's weight in long chunks; it gains nothing in return, because it doesn't capture meaning.
4. Edited documents, a different embedding model, and changed chunking. The fingerprint hashes every chunk's id and text and the model name; any change gives a different fingerprint, and the index is rebuilt.
5. Its meaning is close to sizing (jackets, a bigger size), so the embedding ranked the sizing sections first, but the answer is in the exchanges section of the returns policy.
6. Real answers can score below that (the igniter's runners-up were 0.48–0.54), and a no-answer question can score above it; the scale varies by model and query. A single cosine threshold doesn't separate "answers it" from "related".

</details>

## Key terms

- **Embedding:** a vector representing a text, produced by a model trained so that similar meanings give similar vectors.
- **Dense retrieval / vector search:** ranking passages by the similarity of their embeddings to the query's.
- **Cosine similarity:** the cosine of the angle between two vectors; for unit-length vectors, their dot product.
- **Query and passage embedding:** a model's two modes for embedding a search and the text being searched.
- **Index fingerprint:** a hash of the indexed content and model, used to detect a stale index.
- **Approximate nearest neighbour (ANN):** a fast search for close vectors among millions, giving up a little accuracy.

## Sources

- Thakur et al., "BEIR: A Heterogenous Benchmark for Zero-shot Evaluation of Information Retrieval Models" (2021): https://arxiv.org/abs/2104.08663
- BAAI, bge-small-en-v1.5 model card: https://huggingface.co/BAAI/bge-small-en-v1.5
- fastembed documentation: https://qdrant.github.io/fastembed/
- Malkov and Yashunin, "Efficient and robust approximate nearest neighbor search using Hierarchical Navigable Small World graphs" (HNSW): https://arxiv.org/abs/1603.09320
