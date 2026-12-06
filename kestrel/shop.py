"""The shop's data: orders, customers and stock, loaded from a JSON file.

In a real business this would be the order system's database or API. Here it
is a small, invented data set so every example is repeatable.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

SEED = Path(__file__).parent / "data" / "seed.json"


@dataclass(frozen=True)
class Shop:
    today: date
    customers: list[dict]
    orders: list[dict]
    items: list[dict]

    @classmethod
    def load(cls, path: str | Path | None = None) -> Shop:
        data = json.loads(Path(path or SEED).read_text(encoding="utf-8"))
        return cls(date.fromisoformat(data["today"]), data["customers"], data["orders"], data["stock"])

    def order(self, order_id: str) -> dict | None:
        wanted = order_id.strip().upper()
        return next((o for o in self.orders if o["order_id"] == wanted), None)

    def stock(self, item: str) -> dict | None:
        wanted = item.strip().lower()
        return next((s for s in self.items if s["name"].lower() == wanted or s["sku"].lower() == wanted), None)
