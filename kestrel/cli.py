"""Command line: `kestrel ask "question"` and `kestrel chat`."""

from __future__ import annotations

import argparse
import json
import secrets
import sys
import tempfile
from pathlib import Path

from kestrel.config import load_settings, make_model
from kestrel.loop import Agent
from kestrel.models.base import ModelError, ModelUnavailable
from kestrel.prompts import load_prompt
from kestrel.shop import Shop
from kestrel.storage import SessionCorrupt, SQLiteStore, Store
from kestrel.tools import store_tools
from kestrel.types import ToolCall, ToolResult

SYSTEM = load_prompt("system@v1")


def build_agent(model, store: Store | None = None, session_id: str = "s-ask", verbose: bool = False) -> Agent:
    if store is None:  # a one-off question gets a throwaway store
        store = SQLiteStore(Path(tempfile.mkdtemp()) / "ask.db")
    return Agent(model, store_tools(Shop.load(), store, session_id), SYSTEM,
                 on_step=_printer if verbose else (lambda kind, data: None))


def _printer(kind: str, data: object) -> None:
    if kind == "call" and isinstance(data, ToolCall):
        print(f"→ tool {data.name} {json.dumps(data.arguments)}")
    elif kind == "result" and isinstance(data, ToolResult):
        mark = "✗ " if data.is_error else ""
        print(f"← {mark}{data.content}")


def _ask(args) -> int:
    agent = build_agent(make_model(load_settings()), verbose=args.verbose)
    print(agent.run(args.text).text)
    return 0


def _chat(args) -> int:
    settings = load_settings()
    store = SQLiteStore(settings.db_path)
    session_id = args.session or "s-" + secrets.token_hex(4)
    history = store.load_session(session_id)  # SessionCorrupt is handled in main()
    agent = build_agent(make_model(settings), store, session_id, verbose=args.verbose)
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
        store.save_session(session_id, history)  # save after every turn
        print(f"kestrel> {result.text}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kestrel")
    sub = parser.add_subparsers(dest="command", required=True)
    ask = sub.add_parser("ask", help="ask one question")
    ask.add_argument("--verbose", action="store_true", help="print each tool call and result")
    ask.add_argument("text")
    chat = sub.add_parser("chat", help="have a conversation that is saved between runs")
    chat.add_argument("--session", help="continue an earlier session by its id")
    chat.add_argument("--verbose", action="store_true", help="print each tool call and result")
    args = parser.parse_args(argv)

    try:
        return _ask(args) if args.command == "ask" else _chat(args)
    except (ModelUnavailable, SessionCorrupt) as exc:
        print(f"kestrel: {exc}", file=sys.stderr)
        return 2
    except (ModelError, ValueError) as exc:
        print(f"kestrel: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
