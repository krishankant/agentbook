"""The regression gate: compare a run's grader pass rates with a saved baseline.

A report is `summarise(...)["graders"]`: for each grader, its pass, fail and
n/a counts and its pass rate. The gate fails a change when a grader's rate
drops by more than the tolerance, when a grader that was in the baseline is
missing, or when a grader checks a different number of cases than it did in the
baseline (its rate then means something else; re-baseline on purpose).
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

Report = dict[str, dict]


def _checked(counts: dict) -> int:
    return counts["pass"] + counts["fail"]


def compare(baseline: Report, current: Report, tolerance: float = 0.0) -> tuple[list[str], list[str]]:
    """(problems, notes). Any problem fails the gate; notes are printed and don't."""
    problems, notes = [], []
    for name, base in baseline.items():
        now = current.get(name)
        if now is None:
            problems.append(f"{name}: in the baseline but missing from this run")
        elif _checked(now) != _checked(base):
            problems.append(f"{name}: checked {_checked(now)} cases, baseline checked {_checked(base)}")
        elif base["rate"] is not None and now["rate"] < base["rate"] - tolerance - 1e-9:
            problems.append(f"{name}: pass rate {base['rate']:.0%} -> {now['rate']:.0%} "
                            f"({base['pass']}/{_checked(base)} -> {now['pass']}/{_checked(now)})")
    for name, now in current.items():
        if name not in baseline:
            notes.append(f"{name}: new grader ({now['pass']}/{_checked(now)} pass); not in the baseline")
    return problems, notes


def save_baseline(report: Report, path: str | Path, run: str) -> None:
    data = {"run": run, "saved": date.today().isoformat(), "graders": report}
    Path(path).write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def load_baseline(path: str | Path) -> Report:
    return json.loads(Path(path).read_text(encoding="utf-8"))["graders"]
