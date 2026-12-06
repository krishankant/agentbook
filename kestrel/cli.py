"""Command line: `kestrel ask "question"`."""

from __future__ import annotations

import argparse
import json
import sys

from kestrel.config import load_settings, make_model
from kestrel.loop import Agent
from kestrel.models.base import ModelError, ModelUnavailable
from kestrel.shop import Shop
from kestrel.types import ToolCall, ToolResult, ToolSpec

SYSTEM = (
    "You are Kestrel Outfitters' support assistant. Kestrel sells tents, backpacks, "
    "sleeping bags, stoves, rain jackets and other camping gear. "
    "Use the tools to look things up; never guess an order's status."
)

ORDER_SPEC = ToolSpec(
    name="lookup_order",
    description="Look up one order by its id (like K-1001). Returns the order's items, total, status and delivery date.",
    parameters={
        "type": "object",
        "properties": {"order_id": {"type": "string", "description": "The order id, e.g. K-1001"}},
        "required": ["order_id"],
    },
)


def build_agent(model, verbose: bool = False) -> Agent:
    shop = Shop.load()

    def lookup_order(order_id: str) -> str:
        return json.dumps(shop.order(order_id))

    return Agent(model, {"lookup_order": lookup_order}, [ORDER_SPEC], SYSTEM,
                 on_step=_printer if verbose else (lambda kind, data: None))


def _printer(kind: str, data: object) -> None:
    if kind == "call" and isinstance(data, ToolCall):
        print(f"→ tool {data.name} {json.dumps(data.arguments)}")
    elif kind == "result" and isinstance(data, ToolResult):
        print(f"← {data.content}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kestrel")
    sub = parser.add_subparsers(dest="command", required=True)
    ask = sub.add_parser("ask", help="ask one question")
    ask.add_argument("--verbose", action="store_true", help="print each tool call and result")
    ask.add_argument("text")
    args = parser.parse_args(argv)

    try:
        agent = build_agent(make_model(load_settings()), verbose=args.verbose)
        result = agent.run(args.text)
    except ModelUnavailable as exc:
        print(f"kestrel: {exc}", file=sys.stderr)
        return 2
    except (ModelError, ValueError) as exc:
        print(f"kestrel: {exc}", file=sys.stderr)
        return 1
    print(result.text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
