"""Hand labels: a person's verdict on each transcript, with failure codes and a note."""

from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

LABELS = Path(__file__).resolve().parents[2] / "evals" / "labels"


@dataclass(frozen=True)
class Label:
    case_id: str
    verdict: str        # "pass" or "fail"
    codes: list[str]    # failure codes, e.g. "no-search"; empty for a pass
    note: str


def load_labels(path: str | Path) -> list[Label]:
    with Path(path).open(encoding="utf-8", newline="") as f:
        return [Label(row["case_id"], row["verdict"], [c for c in row["codes"].split(";") if c], row["note"])
                for row in csv.DictReader(f)]


def code_counts(labels: list[Label]) -> Counter:
    return Counter(code for label in labels for code in label.codes)
