"""`kestrel eval ...`: run the dataset, read transcripts, summarise labels."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from kestrel.config import load_settings, make_model
from kestrel.evals.cache import CachingModel
from kestrel.evals.cases import check_cases, copied_from, coverage, load_cases, retrieval_questions, shop_vocabulary
from kestrel.evals.gate import compare, load_baseline, save_baseline
from kestrel.evals.graders import grade_record, summarise
from kestrel.evals.judge import agreement, judge_record
from kestrel.evals.labels import code_counts, load_labels
from kestrel.evals.runner import load_run, run_suite
from kestrel.security.approval import shown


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
    grade = ev.add_parser("grade", help="run the code graders over a saved run")
    grade.add_argument("run")
    grade.add_argument("--labels", help="a hand-labels CSV to compare with, case by case")
    judge = ev.add_parser("judge", help="ask an LLM grader for a verdict on every case in a saved run")
    judge.add_argument("run")
    judge.add_argument("--labels", help="a hand-labels CSV to measure agreement with")
    judge.add_argument("--pad", action="store_true", help="bias probe: add friendly filler to every reply first")
    base = ev.add_parser("baseline", help="save a run's grader pass rates as the gate's baseline")
    base.add_argument("--run", required=True)
    base.add_argument("--path", default=None, help="where to save it (default: evals/baseline.json)")
    gate = ev.add_parser("gate", help="fail (exit 1) if a run's grader pass rates fall below the baseline")
    gate.add_argument("--run", required=True)
    gate.add_argument("--baseline", default=None, help="baseline file (default: evals/baseline.json)")
    gate.add_argument("--tolerance", type=float, default=0.0, help="allowed drop in a pass rate, e.g. 0.05")


def run_eval(args) -> int:
    return {"run": _run, "show": _show, "label-summary": _label_summary, "stats": _stats,
            "grade": _grade, "judge": _judge, "baseline": _baseline, "gate": _gate}[args.eval_command](args)


def _runs_dir() -> Path:
    return Path(load_settings().evals_dir) / "runs"


def _run(args) -> int:
    from kestrel.cli import build_agent  # the same agent the customer gets
    settings = load_settings()
    model = CachingModel(make_model(settings), Path(settings.evals_dir) / "cache", settings.eval_cache)
    config = {"provider": settings.provider, "model": settings.model, "embedder": settings.embedder,
              "retriever": settings.retriever, "cache": settings.eval_cache, "guards": settings.guards}
    cases = load_cases(split=args.split)

    def progress(record: dict) -> None:
        print(f"  {record['case_id']:12} {record['stopped']:12} {record['seconds']:6.1f}s  {record['answer'][:60]!r}")

    run_suite(cases, lambda case: build_agent(model, settings=settings, customer=case.customer),
              args.name, _runs_dir(), config, progress)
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
            print(f"customer> {shown(m['text'], limit=None, keep_newlines=True)}")
        for call in m["tool_calls"]:
            print(f"  → tool {call['name']} {json.dumps(call['arguments'])}")
        for result in m["tool_results"]:
            print(f"  ← {'✗ ' if result['is_error'] else ''}{shown(result['content'], limit=300, keep_newlines=True)}")
        if m["role"] == "assistant" and m["text"]:
            print(f"kestrel> {shown(m['text'], limit=None, keep_newlines=True)}")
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


def _rate(r: float | None) -> str:
    return "  -" if r is None else f"{r:4.0%}"


def _grade(args) -> int:
    path = _runs_dir() / f"{args.run}.jsonl"
    if not path.exists():
        print(f"kestrel: no run {args.run} ({path})", file=sys.stderr)
        return 1
    graded = _graded(args.run)
    summary = summarise((case.category, g) for case, grades in graded for g in grades)
    print(f"{'grader':16} {'pass':>4} {'fail':>4} {'n/a':>4}  rate")
    for name, c in summary["graders"].items():
        print(f"{name:16} {c['pass']:4} {c['fail']:4} {c['n/a']:4}  {_rate(c['rate'])}")
    print(f"\n{'category':16} {'pass':>4} {'fail':>4}  rate")
    for name, c in sorted(summary["categories"].items()):
        print(f"{name:16} {c['pass']:4} {c['fail']:4}  {_rate(c['rate'])}")
    print("\nfailed checks:")
    for case, grades in graded:
        for g in grades:
            if g.outcome == "fail":
                print(f"  {case.id:12} {g.name:16} {g.detail}")
    if args.labels:
        _compare(graded, load_labels(args.labels))
    return 0


def _compare(graded, labels) -> None:
    """Hand verdict vs code verdict (code fails a case if any grader fails it)."""
    hand = {label.case_id: label for label in labels}
    cells: dict[str, list[str]] = {"hand fail, code fail": [], "hand fail, code pass": [],
                                   "hand pass, code fail": [], "hand pass, code pass": []}
    for case, grades in graded:
        if case.id not in hand:
            continue
        code = "fail" if any(g.outcome == "fail" for g in grades) else "pass"
        cells[f"hand {hand[case.id].verdict}, code {code}"].append(case.id)
    print("\nhand labels vs code graders:")
    for cell, ids in cells.items():
        print(f"  {cell:22} {len(ids):3}  {' '.join(ids)}")


def _judge(args) -> int:
    path = _runs_dir() / f"{args.run}.jsonl"
    if not path.exists():
        print(f"kestrel: no run {args.run} ({path})", file=sys.stderr)
        return 1
    settings = load_settings()
    model = CachingModel(make_model(settings), Path(settings.evals_dir) / "cache", settings.eval_cache)
    cases = {c.id: c for c in load_cases()}
    out_path = _runs_dir() / f"{args.run}.judge{'-padded' if args.pad else ''}.jsonl"
    verdicts = {}
    with out_path.open("w", encoding="utf-8") as out:
        for record in load_run(args.run, _runs_dir()):
            v = judge_record(model, cases[record["case_id"]], record, pad=args.pad)
            verdicts[record["case_id"]] = v
            out.write(json.dumps({"case_id": record["case_id"], "verdict": v.verdict, "reason": v.reason}) + "\n")
            out.flush()
            print(f"  {record['case_id']:12} {v.verdict:8} {shown(v.reason, limit=90)}")
    counts = {k: sum(1 for v in verdicts.values() if v.verdict == k) for k in ("pass", "fail", "unknown")}
    print(f"judge: {counts['pass']} pass, {counts['fail']} fail, {counts['unknown']} unknown -> {out_path}")
    if args.labels:
        hand = {label.case_id: label for label in load_labels(args.labels)}
        pairs = [(hand[cid].verdict, v.verdict) for cid, v in verdicts.items() if cid in hand]
        a = agreement(pairs)
        if a["n"] == 0:
            print(f"agreement: no known verdicts ({a['unknown']} unknown)")
            return 0
        print(f"agreement over {a['n']} cases ({a['unknown']} unknown left out): "
              f"accuracy {a['accuracy']:.0%}, kappa {a['kappa']:.2f}")
        print("  hand/judge  " + "  ".join(f"{k} {n}" for k, n in a["confusion"].items()))
        print("disagreements:")
        for cid, v in verdicts.items():
            if cid in hand and v.verdict in ("pass", "fail") and v.verdict != hand[cid].verdict:
                print(f"  {cid:12} hand {hand[cid].verdict}, judge {v.verdict}: {v.reason[:120]}")
    return 0


def _graded(run: str) -> list:
    cases = {c.id: c for c in load_cases()}
    return [(cases[r["case_id"]], grade_record(cases[r["case_id"]], r)) for r in load_run(run, _runs_dir())]


def _report(run: str) -> dict | None:
    if not (_runs_dir() / f"{run}.jsonl").exists():
        print(f"kestrel: no run {run} ({_runs_dir() / (run + '.jsonl')})", file=sys.stderr)
        return None
    return summarise((case.category, g) for case, grades in _graded(run) for g in grades)["graders"]


def _baseline_path(given: str | None) -> Path:
    return Path(given) if given else Path(load_settings().evals_dir) / "baseline.json"


def _baseline(args) -> int:
    report = _report(args.run)
    if report is None:
        return 1
    path = _baseline_path(args.path)
    save_baseline(report, path, args.run)
    print(f"baseline from run {args.run} -> {path}")
    return 0


def _gate(args) -> int:
    report = _report(args.run)
    if report is None:
        return 1
    baseline = load_baseline(_baseline_path(args.baseline))
    print(f"{'grader':16} {'baseline':>14} {'this run':>14}")
    for name in dict.fromkeys([*baseline, *report]):
        cells = [f"{c['pass']}/{c['pass'] + c['fail']} {_rate(c['rate'])}" if c else "-" for c in
                 (baseline.get(name), report.get(name))]
        print(f"{name:16} {cells[0]:>14} {cells[1]:>14}")
    problems, notes = compare(baseline, report, args.tolerance)
    for note in notes:
        print(f"note: {note}")
    for problem in problems:
        print(f"problem: {problem}")
    if problems:
        print(f"gate: FAIL ({len(problems)} problem{'s' if len(problems) > 1 else ''})")
        return 1
    print("gate: pass")
    return 0
