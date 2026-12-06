"""Command line: `kestrel ask "question"`."""

from __future__ import annotations

import argparse
import sys

from kestrel.config import load_settings, make_model
from kestrel.models.base import ModelError, ModelUnavailable
from kestrel.types import Message

SYSTEM = "You are Kestrel Outfitters' support assistant."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kestrel")
    sub = parser.add_subparsers(dest="command", required=True)
    ask = sub.add_parser("ask", help="ask one question")
    ask.add_argument("text")
    args = parser.parse_args(argv)

    try:
        model = make_model(load_settings())
        resp = model.complete(SYSTEM, [Message(role="user", text=args.text)], [])
    except ModelUnavailable as exc:
        print(f"kestrel: {exc}", file=sys.stderr)
        return 2
    except (ModelError, ValueError) as exc:
        print(f"kestrel: {exc}", file=sys.stderr)
        return 1
    print(resp.message.text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
