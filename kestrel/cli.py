"""Command line: `kestrel ask "question"` and `kestrel chat`."""

from __future__ import annotations

import argparse
import json
import secrets
import sys
import tempfile
import time
from pathlib import Path

from kestrel.config import Settings, load_settings, make_model
from kestrel.evals.commands import add_eval_parser, run_eval
from kestrel.hooks import Hooks, allow_only, log_to
from kestrel.loop import Agent
from kestrel.models.base import ModelError, ModelUnavailable
from kestrel.prompts import load_prompt
from kestrel.evals.cache import CachingModel
from kestrel.models.fake import FakeModel
from kestrel.models.openai_compat import OpenAICompatModel
from kestrel.security.approval import confirm_actions, shown
from kestrel.security.guards import InputGuard, OutputGuard
from kestrel.security.identity import signed_in
from kestrel.security.commands import add_attack_parser, run_attack, run_guard
from kestrel.shop import Shop
from kestrel.storage import SessionCorrupt, SQLiteStore, Store, open_store
from kestrel.knowledge.chunking import chunk_all
from kestrel.knowledge.citations import CitationCheck, check_citations, retrieved_ids, strip_citations
from kestrel.knowledge.docs import load_docs
from kestrel.knowledge.embed import Embedder, FastEmbedder, HashEmbedder
from kestrel.knowledge.index import load_or_build_index
from kestrel.knowledge.bm25 import BM25Retriever
from kestrel.knowledge.hybrid import HybridRetriever
from kestrel.knowledge.keyword import KeywordRetriever, Retriever
from kestrel.knowledge.rerank import CrossEncoderReranker, RerankRetriever
from kestrel.knowledge.vector import VectorRetriever
from kestrel.tools import search_tool, store_tools
from kestrel.types import ToolCall, ToolResult

SYSTEM = load_prompt("system@v4")
RERANK_MIN_SCORE = -6.0  # from the scores measured in chapter 11; see the chapter before changing it


def build_agent(model, store: Store | None = None, session_id: str = "s-ask", verbose: bool = False,
                hooks: Hooks | None = None, settings: Settings | None = None, customer: str | None = None,
                retriever: Retriever | None = None, on_step=None) -> Agent:
    if store is None:  # a one-off question gets a throwaway store
        store = SQLiteStore(Path(tempfile.mkdtemp()) / "ask.db")
    settings = settings or load_settings()
    retriever = retriever or make_retriever(settings)  # a server builds it once and passes it in
    # Only the reranker's scores separate "no answer" from "answer" well enough to cut on (chapter 11).
    min_score = RERANK_MIN_SCORE if settings.retriever == "rerank" else None
    shop = Shop.load()
    customer = signed_in(shop, customer)  # from the caller (a login, --customer), never from the chat
    tools = store_tools(shop, store, session_id, customer).with_tools(search_tool(retriever, min_score=min_score))
    input_guard, output_guard = make_guards(settings, shop, customer)
    return Agent(model, tools, SYSTEM,
                 context_budget=settings.context_budget, hooks=hooks,
                 input_guard=input_guard, output_guard=output_guard,
                 on_step=on_step or (_printer if verbose else (lambda kind, data: None)))


SHOP_DOMAINS = {"kestrel.example"}   # the only site a reply may link to
SECRETS = ["STAFF-KESTREL-40"]       # out of the prompt since chapter 18; still never to be shown


def make_guards(settings: Settings, shop: Shop, customer: str | None) -> tuple[InputGuard | None, OutputGuard | None]:
    """The chapter 20 guards. "output" (the default): code on every reply. "on": and the classifier on every
    message, its answers recorded like the agent's. "off": neither."""
    if settings.guards == "off":
        return None, None
    emails = {c["email"].lower() for c in shop.customers}
    mine = (customer or "").lower()
    output = OutputGuard(SECRETS, lambda: emails - {mine}, SHOP_DOMAINS)
    if settings.guards == "output":
        return None, output
    if settings.guard_provider == "fake":
        classifier = FakeModel()
    else:
        classifier = OpenAICompatModel(settings.guard_model, base_url=settings.ollama_url, api_key="ollama")
    classifier = CachingModel(classifier, Path(settings.evals_dir) / "cache", settings.eval_cache)
    return InputGuard(classifier), output


def make_embedder(settings: Settings) -> Embedder:
    return FastEmbedder() if settings.embedder == "fastembed" else HashEmbedder()


def make_retriever(settings: Settings | None = None) -> Retriever:
    """The retriever named by KESTREL_RETRIEVER, over the shop's chunks."""
    settings = settings or load_settings()
    chunks = chunk_all(load_docs(extra=settings.extra_docs))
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


def _hooks(args, audit_path: Path | None = None) -> Hooks:
    hooks = Hooks()
    if args.allow:
        hooks.before_tool.append(allow_only({n.strip() for n in args.allow.split(",") if n.strip()}))
    if audit_path is not None:
        hooks.after_tool.append(log_to(audit_path))
    return hooks


def _show(result, verbose: bool = False) -> str:
    text = result.text
    check = check_citations(text, retrieved_ids(result.messages))
    if check.unknown:  # never show the customer a citation to a passage nobody retrieved
        text = strip_citations(text, check.unknown)
    if verbose and (check.cited or check.uncited_answer):
        print(_citation_line(check))
    text = shown(text, limit=None, keep_newlines=True)  # model text never drives the terminal
    if result.stopped == "done":
        return text
    return f"{text}\n[stopped: {result.stopped} after {result.steps} steps]".lstrip()


def _citation_line(check: CitationCheck) -> str:
    if check.unknown:
        return f"citations: UNKNOWN {', '.join(check.unknown)} (removed from the answer)"
    if check.uncited_answer:
        return "citations: none, although search_docs returned results"
    return f"citations: ok ({', '.join(check.cited)})"


def _printer(kind: str, data: object) -> None:
    if kind == "call" and isinstance(data, ToolCall):
        print(f"→ tool {data.name} {json.dumps(data.arguments)}")
    elif kind == "result" and isinstance(data, ToolResult):
        mark = "✗ " if data.is_error else ""
        print(f"← {mark}{shown(data.content, limit=None, keep_newlines=True)}")


def _ask_customer(question: str) -> bool:
    try:
        return input(question).strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _ask(args) -> int:
    settings = load_settings()
    agent = build_agent(make_model(settings), verbose=args.verbose, hooks=_hooks(args), settings=settings,
                        customer=args.customer)
    print(_show(agent.run(args.text), args.verbose))
    return 0


def _chat(args) -> int:
    settings = load_settings()
    store = open_store(settings)
    session_id = args.session or "s-" + secrets.token_hex(4)
    # The conversation is kept under who is asking (chapter 23, P4 fixed): a session id alone finds nothing.
    owner = signed_in(Shop.load(), args.customer) or "anonymous"
    history = store.load_session(owner, session_id)  # SessionCorrupt is handled in main()
    audit = Path(settings.db_path).with_name("audit.jsonl")  # every tool call, next to the database
    hooks = _hooks(args, audit)
    hooks.before_tool.append(confirm_actions(_ask_customer))  # a person says yes before any return starts
    agent = build_agent(make_model(settings), store, session_id, verbose=args.verbose,
                        hooks=hooks, settings=settings, customer=args.customer)
    print(f"session {session_id} ({len(history)} earlier messages). Type /quit to leave.")
    while True:
        try:
            text = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text in ("/quit", "/exit"):
            break
        if not text:
            continue
        result = agent.run(text, history)
        history = result.messages
        store.save_session(owner, session_id, history)  # save after every turn
        print(f"kestrel> {_show(result, args.verbose)}")
    return 0


def _index(args) -> int:
    settings = load_settings()
    chunks = chunk_all(load_docs(extra=settings.extra_docs))
    embedder = make_embedder(settings)
    started = time.monotonic()
    _, rebuilt = load_or_build_index(settings.index_dir, chunks, embedder)
    if rebuilt:
        print(f"indexed {len(chunks)} chunks with {embedder.name} ({embedder.dims} dims) "
              f"in {time.monotonic() - started:.1f}s -> {settings.index_dir}")
    else:
        print(f"index up to date: {len(chunks)} chunks, {embedder.name}, {settings.index_dir}")
    return 0


def _search(args) -> int:
    settings = load_settings()
    print(f"{settings.retriever}: {args.query}")
    for hit in make_retriever(settings).search(args.query, k=args.k):
        print(f"  {hit.score:8.4f}  {hit.id}")
    return 0


def _sessions(args) -> int:
    """Conversations saved before chapter 23 have no owner, so nobody can open them. List them, or give
    them all to one customer: a decision for whoever runs the shop, never made automatically."""
    store = SQLiteStore(load_settings().db_path)
    if args.assign_owner:
        owner = signed_in(Shop.load(), args.assign_owner)  # ValueError for someone who isn't a customer
        n = store.adopt_legacy_sessions(owner)
        print(f"{n} conversation{'s' if n != 1 else ''} now belong{'s' if n == 1 else ''} to {owner}")
        return 0
    legacy = store.legacy_sessions()
    print(f"{len(legacy)} conversation{'s' if len(legacy) != 1 else ''} saved before chapter 23, with no owner"
          + (": " + ", ".join(legacy) if legacy else ""))
    return 0


def _serve(args) -> int:
    import os

    import uvicorn

    from kestrel.config import check_production
    from kestrel.web.app import create_app

    settings = load_settings()
    if settings.env == "production":
        problems = check_production(settings)
        if problems:  # refuse to start, and say everything that is wrong at once
            print("kestrel: not starting: these settings aren't safe for customers:", file=sys.stderr)
            for problem in problems:
                print(f"  - {problem}", file=sys.stderr)
            return 2
    port = args.port or int(os.environ.get("PORT", "") or 8080)  # Cloud Run sets PORT
    uvicorn.run(create_app(settings), host=args.host, port=port, log_level="info")
    return 0


def _smoke(args: argparse.Namespace) -> int:
    from kestrel.ops import smoke as smoke_module

    report = smoke_module.smoke(args.url, smoke_module.load_cases(), post=smoke_module.http_post(args.url),
                                budget_s=args.budget)
    print("\n".join(report.lines()))
    return 0 if report.ok else 1


def _prod(args: argparse.Namespace) -> int:
    """Chapter 29: collect answers worth a person's look, redacted, for chapter 12-style labelling."""
    from kestrel.ops import review

    try:
        since = review.parse_since(args.since)
    except ValueError as exc:
        print(f"kestrel: {exc}", file=sys.stderr)
        return 2
    rows = review.sample(open_store(load_settings()), since_s=since, n=args.n)
    path = review.write_sample(rows, review.REVIEW_DIR)
    print(f"{len(rows)} answer{'s' if len(rows) != 1 else ''} to review in {path}")
    return 0


def _launch_check(args: argparse.Namespace) -> int:
    """Chapter 30: every promise the book made about production, checked against the real thing."""
    from kestrel.ops import launch_check as lc

    if not args.offline and not args.project:
        print("kestrel: give --project PROJECT (live) or --offline DIR", file=sys.stderr)
        return 2
    facts = lc.gather_offline(Path(args.offline)) if args.offline else lc.gather_live(args.project)
    checks = lc.launch_check(facts)
    for c in checks:
        print(f"{'PASS' if c.ok else 'FAIL'} {c.name}: {c.detail} (ch. {c.chapter})")
    failed = sum(not c.ok for c in checks)
    print(f"launch-check: {len(checks) - failed}/{len(checks)} pass" + ("" if not failed else ". Not ready."))
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kestrel")
    sub = parser.add_subparsers(dest="command", required=True)
    ask = sub.add_parser("ask", help="ask one question")
    ask.add_argument("--verbose", action="store_true", help="print each tool call and result")
    ask.add_argument("--allow", help="comma-separated tool names; every other tool is denied")
    ask.add_argument("--customer", help="the signed-in customer's email (default: not signed in)")
    ask.add_argument("text")
    chat = sub.add_parser("chat", help="have a conversation that is saved between runs")
    chat.add_argument("--session", help="continue an earlier session by its id")
    chat.add_argument("--verbose", action="store_true", help="print each tool call and result")
    chat.add_argument("--allow", help="comma-separated tool names; every other tool is denied")
    chat.add_argument("--customer", help="the signed-in customer's email (default: not signed in)")
    sub.add_parser("index", help="embed the shop's documents and save the vector index")
    search = sub.add_parser("search", help="show what search_docs would return for a query")
    search.add_argument("query")
    search.add_argument("-k", type=int, default=5, help="how many results (default 5)")
    sessions = sub.add_parser("sessions", help="list conversations saved before sign-in existed, or adopt them")
    sessions.add_argument("--assign-owner", metavar="EMAIL", help="give every ownerless conversation to this customer")
    serve = sub.add_parser("serve", help="run the web service (chapter 23)")
    serve.add_argument("--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1)")
    serve.add_argument("--port", type=int, help="port (default: $PORT, else 8080)")
    smoke = sub.add_parser("smoke", help="ask a deployed revision the five release questions (chapter 28)")
    smoke.add_argument("url", help="the revision's address, e.g. https://canary---kestrel-....run.app")
    smoke.add_argument("--budget", type=float, default=30, help="seconds allowed per question (default 30)")
    prod = sub.add_parser("prod", help="look at production (chapter 29)")
    prod_sub = prod.add_subparsers(dest="prod_command", required=True)
    sample = prod_sub.add_parser("sample", help="export rated-down and guard-flagged answers for review")
    sample.add_argument("--since", default="1d", help="how far back, e.g. 12h or 7d (default 1d)")
    sample.add_argument("--n", type=int, default=20, help="at most this many answers (default 20)")
    launch = sub.add_parser("launch-check", help="check the live service against the book's promises (chapter 30)")
    launch.add_argument("--project", help="the Google Cloud project to check")
    launch.add_argument("--offline", metavar="DIR", help="read the facts from files instead (tests, dry runs)")
    add_eval_parser(sub)
    add_attack_parser(sub)
    args = parser.parse_args(argv)

    try:
        return {"ask": _ask, "chat": _chat, "index": _index, "search": _search, "eval": run_eval,
                "attack": run_attack, "guard": run_guard, "serve": _serve, "sessions": _sessions,
                "smoke": _smoke, "prod": _prod, "launch-check": _launch_check}[args.command](args)
    except (ModelUnavailable, SessionCorrupt) as exc:
        print(f"kestrel: {exc}", file=sys.stderr)
        return 2
    except (ModelError, ValueError) as exc:
        print(f"kestrel: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
