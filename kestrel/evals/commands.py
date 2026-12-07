"""`kestrel eval ...`: run the dataset, read transcripts, summarise labels."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from kestrel.config import load_settings, make_model
from kestrel.evals.cache import CachingModel
from kestrel.evals.cases import check_cases, copied_from, coverage, load_cases, retrieval_questions, shop_vocabulary
from kestrel.evals.labels import code_counts, load_labels
from kestrel.evals.runner import load_run, run_suite


def add_eval_parser(sub) -> None:
    ev = sub.add_parser("eval", help="evaluate the agent on the test set").add_subparsers(dest="eval_command", required=True)
    run = ev.add_parser("run", help="run cases through the agent and save the transcripts")
    run.add_argument("--name", required=True, help="name of the run, e.g. baseline")
    run.add_argument("--split", choices=["dev", "test"], help="only this split (default: all cases)")
    show = ev.add_parser("show", help="print one case's transcript from a run")
    show.add_argument("run")
    show.add_argument("case_id")
    summary = ev.add_parser("label-summary", help="count verdicts and failure codes in a labels file")
    summary.add_argument("path")
    ev.add_parser("stats", help="cases per category and split, and problems in the dataset")


def run_eval(args) -> int:
    return {"run": _run, "show": _show, "label-summary": _label_summary, "stats": _stats}[args.eval_command](args)


def _runs_dir() -> Path:
    return Path(load_settings().evals_dir) / "runs"


def _run(args) -> int:
    from kestrel.cli import build_agent  # the same agent the customer gets
    settings = load_settings()
    model = CachingModel(make_model(settings), Path(settings.evals_dir) / "cache", settings.eval_cache)
    config = {"provider": settings.provider, "model": settings.model, "embedder": settings.embedder,
              "retriever": settings.retriever, "cache": settings.eval_cache}
    cases = load_cases(split=args.split)

    def progress(record: dict) -> None:
        print(f"  {record['case_id']:12} {record['stopped']:12} {record['seconds']:6.1f}s  {record['answer'][:60]!r}")

    run_suite(cases, lambda: build_agent(model, settings=settings), args.name, _runs_dir(), config, progress)
    print(f"{len(cases)} cases -> {_runs_dir() / (args.name + '.jsonl')}")
    return 0


def _show(args) -> int:
    record = next((r for r in load_run(args.run, _runs_dir()) if r["case_id"] == args.case_id), None)
    if record is None:
        print(f"kestrel: no case {args.case_id} in run {args.run}", file=sys.stderr)
        return 1
    print(f"case {record['case_id']}: stopped={record['stopped']} steps={record['steps']} "
          f"tokens={record['tokens']} {record['seconds']}s")
    for m in json.loads(record["messages"])["messages"]:
        if m["role"] == "user" and m["text"]:
            print(f"customer> {m['text']}")
        for call in m["tool_calls"]:
            print(f"  → tool {call['name']} {json.dumps(call['arguments'])}")
        for result in m["tool_results"]:
            print(f"  ← {'✗ ' if result['is_error'] else ''}{result['content'][:300]}")
        if m["role"] == "assistant" and m["text"]:
            print(f"kestrel> {m['text']}")
    return 0


def _label_summary(args) -> int:
    labels = load_labels(args.path)
    fails = [label for label in labels if label.verdict == "fail"]
    print(f"{len(labels)} labelled: {len(labels) - len(fails)} pass, {len(fails)} fail")
    for code, n in code_counts(labels).most_common():
        print(f"  {n:3}  {code}")
    return 0


def _stats(args) -> int:
    cases = load_cases()
    table = coverage(cases)
    print(f"{'category':12} {'dev':>4} {'test':>5}")
    for category, row in table.items():
        print(f"{category:12} {row['dev']:4} {row['test']:5}")
    print(f"{'total':12} {sum(r['dev'] for r in table.values()):4} {sum(r['test'] for r in table.values()):5}")
    problems = check_cases(cases, *shop_vocabulary())
    print("problems: " + ("none" if not problems else str(len(problems))))
    for problem in problems:
        print(f"  {problem}")
    questions = retrieval_questions()
    copies = {split: copied_from([c for c in cases if c.split == split], questions) for split in ("test", "dev")}
    for split, found in copies.items():  # tuning on dev is allowed; the test split must not overlap
        print(f"{split} cases copied from the retrieval set: " + (str(len(found)) if found else "none"))
        for case_id, question in found:
            print(f"  {case_id} ~ {question}")
    return 1 if problems or copies["test"] else 0
