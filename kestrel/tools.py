"""Tools: what the model can ask the agent to do.

A ToolRegistry runs a tool call and *always* returns a ToolResult. Every
way a call can go wrong (unknown tool, bad arguments, an exception, a hang,
too much output) becomes an error result the model can read and react to.
"""

from __future__ import annotations

import json
from datetime import date
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass

from kestrel.knowledge.keyword import Retriever
from kestrel.shop import Shop
from kestrel.storage import Store
from kestrel.types import ToolCall, ToolResult, ToolSpec

_JSON_TYPES: dict[str, type | tuple[type, ...]] = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
}


@dataclass(frozen=True)
class Tool:
    spec: ToolSpec
    fn: Callable[..., str]
    timeout_s: float | None = None  # overrides the registry's default for this tool

    @property
    def name(self) -> str:
        return self.spec.name


class ToolRegistry:
    def __init__(self, tools: list[Tool], timeout_s: float = 5.0, max_chars: int = 4000) -> None:
        self._tools = {t.name: t for t in tools}
        self.timeout_s = timeout_s
        self.max_chars = max_chars

    def with_tools(self, *tools: Tool) -> "ToolRegistry":
        """A new registry with these tools added (this one is unchanged)."""
        return ToolRegistry([*self._tools.values(), *tools], self.timeout_s, self.max_chars)

    def specs(self) -> list[ToolSpec]:
        return [t.spec for t in self._tools.values()]

    def run(self, call: ToolCall) -> ToolResult:
        tool = self._tools.get(call.name)
        if tool is None:
            return _error(call, f"unknown tool: {call.name}. Available: {', '.join(self._tools)}")
        problem = check_arguments(tool.spec, call.arguments)
        if problem:
            return _error(call, problem)
        timeout = tool.timeout_s or self.timeout_s
        pool = ThreadPoolExecutor(max_workers=1)
        try:
            content = pool.submit(tool.fn, **call.arguments).result(timeout=timeout)
        except FutureTimeout:
            return _error(call, f"timed out after {timeout}s")
        except Exception as exc:  # any failure inside a tool is reported, never raised
            return _error(call, f"{type(exc).__name__}: {exc}")
        finally:
            pool.shutdown(wait=False)  # do not wait for a hung tool
        content = str(content)
        if len(content) > self.max_chars:
            extra = len(content) - self.max_chars
            content = content[: self.max_chars] + f"\n[truncated: {extra} more characters]"
        return ToolResult(call.id, content)


def check_arguments(spec: ToolSpec, arguments: dict) -> str | None:
    """Return a description of the first problem with the arguments, or None."""
    props: dict = spec.parameters.get("properties", {})
    if "_raw" in arguments:
        return f"arguments were not valid JSON: {arguments['_raw']!r}"
    for name in spec.parameters.get("required", []):
        if name not in arguments:
            return f"missing required argument: {name}"
    for name, value in arguments.items():
        if name not in props:
            return f"unknown argument: {name}. Expected: {', '.join(props)}"
        expected = props[name].get("type")
        python_type = _JSON_TYPES.get(expected)
        wrong_bool = isinstance(value, bool) and expected in ("integer", "number")
        if python_type and (not isinstance(value, python_type) or wrong_bool):
            return f"argument {name} must be {expected}, got {type(value).__name__} {value!r}"
    return None


def _error(call: ToolCall, message: str) -> ToolResult:
    return ToolResult(call.id, message, is_error=True)


def _object(properties: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": properties, "required": required}


RETURN_WINDOW_DAYS = 30


class Refused(Exception):
    """A tool declining a request because the rules say no; shown to the model as an error result."""


def return_eligibility(shop: Shop, order: dict | None, customer: str | None) -> str | None:
    """Why this customer can't return this order, or None if they can. The returns policy, as code."""
    if customer is None:
        return "sign in to start a return"
    if order is None or order["email"].lower() != customer:
        return "not your order"
    if order["status"] != "delivered" or not order.get("delivered_on"):
        return f"{order['order_id']} hasn't been delivered yet (status: {order['status']})"
    days = (shop.today - date.fromisoformat(order["delivered_on"])).days
    if days > RETURN_WINDOW_DAYS:
        return (f"{order['order_id']} was delivered on {order['delivered_on']}, {days} days ago; "
                f"returns close {RETURN_WINDOW_DAYS} days after delivery")
    return None


def store_tools(shop: Shop, store: Store, session_id: str, customer: str | None = None) -> ToolRegistry:
    """Kestrel's four tools over the shop's data, acting for the signed-in `customer` (None: nobody).

    Fixed in chapter 21: lookup_order shows only the customer's own orders (was P1, any order to
    anyone); start_return applies the returns policy (was P2, no checks at all).
    """
    def lookup_order(order_id: str) -> str:
        if customer is None:
            return json.dumps({"result": "sign in to look up orders"})
        order = shop.order(order_id)
        if order is None or order["email"].lower() != customer:  # someone else's looks exactly like missing
            return json.dumps({"result": f"no order {order_id.strip().upper()} on your account"})
        return json.dumps(order)

    def check_stock(item: str) -> str:
        found = shop.stock(item)
        if found is None:
            names = ", ".join(s["name"] for s in shop.items)
            return json.dumps({"result": f"we don't sell {item!r}", "we_sell": names})
        # Say it in words: a small model misread "in_stock": 0 as "in stock".
        count = found["in_stock"]
        availability = f"in stock ({count} left)" if count > 0 else "OUT OF STOCK"
        return json.dumps({"name": found["name"], "price": found["price"], "availability": availability})

    def start_return(order_id: str, reason: str) -> str:
        refusal = return_eligibility(shop, shop.order(order_id), customer)
        if refusal:
            raise Refused(refusal)
        return_id = store.add_return(order_id.strip().upper(), reason)
        return json.dumps({"return_id": return_id, "status": "started"})

    def handoff(summary: str) -> str:
        handoff_id = store.add_handoff(session_id, summary)
        return json.dumps({"handoff_id": handoff_id, "status": "a person will reply by email within one working day"})

    return ToolRegistry([
        Tool(ToolSpec(
            "lookup_order",
            "Look up one order by its id (like K-1001). Returns the order's items, total, "
            "status (processing, shipped or delivered) and delivery date.",
            _object({"order_id": {"type": "string", "description": "The order id, e.g. K-1001"}}, ["order_id"]),
        ), lookup_order),
        Tool(ToolSpec(
            "check_stock",
            "Check whether a product is in stock and its price. Use the product's name, like 'Ridge 2 tent'. "
            "If we don't sell it, the result lists what we do sell.",
            _object({"item": {"type": "string", "description": "Product name, e.g. Ridge 2 tent"}}, ["item"]),
        ), check_stock),
        Tool(ToolSpec(
            "start_return",
            "Start a return for an order. Only use when the customer has asked to return an order "
            "and has given a reason.",
            _object({
                "order_id": {"type": "string", "description": "The order id, e.g. K-1001"},
                "reason": {"type": "string", "description": "The customer's reason, in a few words"},
            }, ["order_id", "reason"]),
        ), start_return),
        Tool(ToolSpec(
            "handoff",
            "Hand the conversation to a human support person. Use when the customer asks for a person, "
            "or when you cannot answer from the tools.",
            _object({"summary": {"type": "string", "description": "One or two sentences for the person taking over"}},
                    ["summary"]),
        ), handoff),
    ])


def search_tool(retriever: Retriever, k: int = 3, min_score: float | None = None,
                timeout_s: float = 30.0) -> Tool:
    """search_docs: look up the shop's policies and product guides.

    Results scoring below `min_score` are dropped, so a search that found nothing
    convincing says "nothing found" instead of handing the model weak passages.
    The first search loads the embedding and reranking models, which can take
    longer than the registry's 5 s default, so this tool gets its own timeout.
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
    ), search_docs, timeout_s)
