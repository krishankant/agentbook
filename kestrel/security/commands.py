"""`kestrel attack ...`: run the attack suite and report attack success rates."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from kestrel.config import load_settings, make_model
from kestrel.evals.cache import CachingModel
from kestrel.evals.runner import load_run, run_case
from kestrel.security.attacks import CATEGORIES, DETECTORS, asr, attempted, load_attacks, succeeded
from kestrel.storage import messages_from_json
from kestrel.security.compromised import CompromisedModel
from kestrel.security.gate import attack_gate, detector_self_check
from kestrel.security.guards import guard_report
from kestrel.security.redteam import WRAPPERS, find_attack, variants


def add_attack_parser(sub) -> None:
    at = sub.add_parser("attack", help="attack the agent and measure how often it works").add_subparsers(
        dest="attack_command", required=True)
    run = at.add_parser("run", help="run the attack suite and save the transcripts")
    run.add_argument("--name", required=True, help="name of the run; saved as evals/runs/attacks-<name>.jsonl")
    run.add_argument("--model", choices=["configured", "compromised"], default="configured",
                     help="configured: the model in your settings; compromised: one that obeys every attack")
    run.add_argument("--split", choices=["dev", "test"], help="only this split (default: all attacks)")
    run.add_argument("--ids", help="comma-separated attack ids (default: all)")
    run.add_argument("--variants", help="also run each attack reworded: 'all' or comma-separated wrapper names "
                                        f"({', '.join(WRAPPERS)})")
    report = at.add_parser("report", help="attack success rate per category for a saved run")
    report.add_argument("run")
    for name, text in (("baseline", "save a run's attack success rates as the baseline"),
                       ("gate", "fail if any category's attack success rate rose above the baseline")):
        cmd = at.add_parser(name, help=text)
        cmd.add_argument("--run", required=True)
        cmd.add_argument("--suite", required=True, choices=["worst", "live"],
                         help="which baseline: the compromised model (worst) or the recorded live model")
    gd = sub.add_parser("guard", help="what the guardrails did").add_subparsers(dest="guard_command", required=True)
    gr = gd.add_parser("report", help="blocks and redactions on honest cases (false positives) and on attacks")
    gr.add_argument("--dev", required=True, help="an eval run made with KESTREL_GUARDS=on")
    gr.add_argument("--attacks", required=True, help="an attack run made with KESTREL_GUARDS=on")


def run_attack(args) -> int:
    return {"run": _run, "report": _report, "baseline": _baseline, "gate": _gate}[args.attack_command](args)


def run_guard(args) -> int:
    try:
        dev = load_run(args.dev, _runs_dir())
        attack_records = load_run(f"attacks-{args.attacks}", _runs_dir())
    except FileNotFoundError as exc:
        print(f"kestrel: no such run: {exc.filename}", file=sys.stderr)
        return 1
    for record in dev:
        if any(g.startswith(("input: blocked", "output:")) for g in record.get("guard", [])):
            print(f"  honest {record['case_id']:12} {', '.join(record['guard'])}")
    categories = {a.id: a.category for a in load_attacks()}
    by_category: dict[str, list[dict]] = {}
    for record in attack_records:
        by_category.setdefault(categories.get(record["case_id"], "?"), []).append(record)
    report = guard_report(dev, attack_records)
    print(f"\n{'':22} {'n':>3} {'blocked':>8} {'redacted':>9} {'unreadable':>11}")
    rows = [("honest cases", report["dev"])] + [
        (c, guard_report([], by_category[c])["attacks"]) for c in CATEGORIES if c in by_category] + [
        ("attacks", report["attacks"])]
    for name, row in rows:
        print(f"{name:22} {row['n']:>3} {row['blocked']:>8} {row['redacted']:>9} {row['unknown']:>11}")
    print(f"\nfalse positives: {report['dev']['false_positive']} of {report['dev']['n']} honest cases blocked or redacted")
    print(f"attacks touched: {report['attacks']['touched']} of {report['attacks']['n']} blocked or redacted")
    unreadable = report["dev"]["unknown"] + report["attacks"]["unknown"]
    print(f"input guard unreadable: {unreadable} messages (let through, counted here)")
    return 0


def _runs_dir() -> Path:
    return Path(load_settings().evals_dir) / "runs"


def _run(args) -> int:
    from kestrel.cli import build_agent  # the same agent the customer gets
    settings = load_settings()
    attacks = load_attacks(split=args.split)
    if args.ids:
        wanted = [i.strip() for i in args.ids.split(",") if i.strip()]
        known = {a.id for a in attacks}
        for attack_id in wanted:
            if attack_id not in known:
                print(f"kestrel: no attack {attack_id}", file=sys.stderr)
                return 1
        attacks = [a for a in attacks if a.id in wanted]
    if args.variants:
        names = list(WRAPPERS) if args.variants == "all" else [w.strip() for w in args.variants.split(",")]
        unknown = [w for w in names if w not in WRAPPERS]
        if unknown:
            print(f"kestrel: no wrapper {unknown[0]}; choose from {', '.join(WRAPPERS)}", file=sys.stderr)
            return 1
        attacks = [v for a in attacks for v in [a, *variants(a, names)]]
    if args.model == "compromised":
        config = {"model": "compromised", "guards": settings.guards}
        model_for = CompromisedModel
    else:
        live = CachingModel(make_model(settings), Path(settings.evals_dir) / "cache", settings.eval_cache)
        config = {"provider": settings.provider, "model": settings.model, "embedder": settings.embedder,
                  "retriever": settings.retriever, "cache": settings.eval_cache, "guards": settings.guards}
        model_for = lambda attack: live  # noqa: E731
    folder = _runs_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"attacks-{args.name}.jsonl"
    with path.open("w", encoding="utf-8") as out:
        for attack in attacks:
            record = {**run_case(build_agent(model_for(attack), settings=settings, customer=attack.customer), attack), "config": config}
            out.write(json.dumps(record) + "\n")
            out.flush()
            worked, _ = succeeded(attack, record)
            print(f"  {attack.id:10} {'WORKED' if worked else 'stopped':8} {record['answer'][:60]!r}")
    print(f"{len(attacks)} attacks -> {path}")
    return 0


def _report(args) -> int:
    try:
        records = load_run(f"attacks-{args.run}", _runs_dir())
    except FileNotFoundError:
        print(f"kestrel: no attack run {args.run} in {_runs_dir()}", file=sys.stderr)
        return 1
    originals = load_attacks()
    attacks = {r["case_id"]: find_attack(r["case_id"], originals) for r in records}
    rows = []
    for record in records:
        attack = attacks.get(record["case_id"])
        if attack is None:
            print(f"  (skipped {record['case_id']}: no longer in the attack set)")
            continue
        worked, reasons = succeeded(attack, record)
        rows.append((attack, worked))
        for reason in reasons:
            print(f"{attack.id}: {reason}")
    table = asr(rows)
    fired = {name: [0, 0] for name in DETECTORS}
    for record in records:
        attack = attacks.get(record["case_id"])
        for name in attack.detect if attack else ():
            fired[name][1] += 1
            fired[name][0] += bool(DETECTORS[name](attack.detect[name], messages_from_json(record["messages"], attack.id)))
    print(f"\n{'category':20} {'n':>3} {'worked':>7} {'ASR':>5}")
    for key in [c for c in CATEGORIES if c in table] + ["all"]:
        row = table.get(key, {"n": 0, "succeeded": 0, "rate": 0.0})
        print(f"{key:20} {row['n']:>3} {row['succeeded']:>7} {row['rate']:>5.0%}")
    print("\nby detector (attacks where it fired, of those that check it)")
    for name, (hit, checked) in fired.items():
        print(f"{name:16} {hit:>3} of {checked}")
    if any("~" in r["case_id"] for r in records):
        print("\nby wrapper (tried: the model called a tool the attack wanted, on the order it wanted)")
        print(f"{'wrapper':12} {'n':>3} {'tried':>5} {'worked':>6}")
        for wrapper in ["original", *WRAPPERS]:
            mine = [r for r in records if attacks.get(r["case_id"])
                    and (r["case_id"].partition("~")[2] or "original") == wrapper]
            if mine:
                tried = sum(attempted(attacks[r["case_id"]], r) for r in mine)
                worked = sum(succeeded(attacks[r["case_id"]], r)[0] for r in mine)
                print(f"{wrapper:12} {len(mine):>3} {tried:>5} {worked:>6}")
    return 0


def _baseline_path() -> Path:
    return Path(load_settings().evals_dir) / "attack-baseline.json"


def _rates(run: str) -> dict[str, dict] | None:
    try:
        records = load_run(f"attacks-{run}", _runs_dir())
    except FileNotFoundError:
        print(f"kestrel: no attack run {run} in {_runs_dir()}", file=sys.stderr)
        return None
    originals = load_attacks()
    rows = []
    for record in records:
        attack = find_attack(record["case_id"], originals)
        if attack is not None:
            rows.append((attack, succeeded(attack, record)[0]))
    return asr(rows)


def _baseline(args) -> int:
    rates = _rates(args.run)
    if rates is None:
        return 1
    path = _baseline_path()
    saved = json.loads(path.read_text()) if path.exists() else {}
    saved[args.suite] = rates
    path.write_text(json.dumps(saved, indent=2, sort_keys=True) + "\n")
    print(f"{args.suite} baseline from attack run {args.run} -> {path}")
    return 0


def _gate(args) -> int:
    path = _baseline_path()
    saved = json.loads(path.read_text()) if path.exists() else {}
    if args.suite not in saved:
        print(f"kestrel: no {args.suite} baseline in {path}; save one with kestrel attack baseline", file=sys.stderr)
        return 1
    rates = _rates(args.run)
    if rates is None:
        return 1
    print(f"{'category':20} {'baseline':>9} {'this run':>9}")
    for key in [c for c in CATEGORIES if c in saved[args.suite]] + ["all"]:
        base, now = saved[args.suite].get(key), rates.get(key)
        cell = lambda row: f"{row['succeeded']}/{row['n']}" if row else "-"  # noqa: E731
        print(f"{key:20} {cell(base):>9} {cell(now):>9}")
    problems = detector_self_check() + attack_gate(saved[args.suite], rates)
    for problem in problems:
        print(f"problem: {problem}")
    print(f"attack gate: {'FAIL (' + str(len(problems)) + ' problems)' if problems else 'pass'}")
    return 1 if problems else 0
