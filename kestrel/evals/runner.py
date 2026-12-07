"""Run cases through the agent and save every transcript."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path

from kestrel.evals.cases import Case
from kestrel.loop import Agent
from kestrel.storage import messages_to_json

RUNS = Path(__file__).resolve().parents[2] / "evals" / "runs"


def run_case(agent: Agent, case: Case) -> dict:
    history: list = []
    started = time.monotonic()
    tokens, steps, result, guard = 0, 0, None, []
    for turn in case.turns:
        result = agent.run(turn, history)
        history = result.messages
        tokens += result.usage.total
        steps += result.steps
        guard += result.guard
    return {
        "case_id": case.id,
        "answer": result.text,
        "stopped": result.stopped,
        "steps": steps,
        "tokens": tokens,
        "seconds": round(time.monotonic() - started, 1),
        "messages": messages_to_json(history),
        "guard": guard,
    }


def run_suite(cases: list[Case], make_agent: Callable[[Case], Agent], name: str,
              folder: str | Path | None = None, config: dict | None = None,
              on_case: Callable[[dict], None] = lambda record: None) -> list[dict]:
    """A fresh agent (and a fresh throwaway store) for every case, so cases can't affect each other."""
    folder = Path(folder or RUNS)
    folder.mkdir(parents=True, exist_ok=True)
    records = []
    with (folder / f"{name}.jsonl").open("w", encoding="utf-8") as out:
        for case in cases:
            record = {**run_case(make_agent(case), case), "config": config or {}}
            out.write(json.dumps(record) + "\n")
            out.flush()  # a long live run can be read while it is still going
            records.append(record)
            on_case(record)
    return records


def load_run(name: str, folder: str | Path | None = None) -> list[dict]:
    lines = (Path(folder or RUNS) / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]
