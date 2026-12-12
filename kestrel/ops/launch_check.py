"""The production-readiness checklist, as code (chapter 30).

`kestrel launch-check --project P` gathers facts about the live service with gcloud, then checks each
promise the book made. `--offline DIR` reads the same facts from files instead, for tests and for a
dry run. Every check names the chapter that taught it, so a failure tells you where to read.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from kestrel.config import MIN_SECRET_BYTES, check_production, load_settings

ALERTS = ("kestrel-5xx", "kestrel-spend-80", "kestrel-not-done")
SECRETS = ("OPENAI_API_KEY", "KESTREL_SESSION_SECRET")
SECRET_LOOKING = re.compile(r"KEY|SECRET|TOKEN|PASSWORD", re.I)
TEARDOWN = ("run services delete kestrel", "secrets delete", "service-accounts delete",
            "artifacts packages delete", "logging metrics delete", "monitoring policies delete")
# Chapter 28's keyless deploy identity exists only if wif.sh ran: deleted, or reported already gone.
TEARDOWN_IF_CREATED = (("workload-identity-pools delete kestrel-github", "already gone: workload identity pool kestrel-github"),
                       ("service-accounts delete kestrel-deployer", "already gone: service account kestrel-deployer"))
# CI's job settings (.github/workflows/ci.yml): replay needs the provider and model the recordings were
# made with. Without them the gates ran the fake model and failed (the first live launch-check).
GATE_ENV = {"KESTREL_PROVIDER": "ollama", "KESTREL_MODEL": "qwen3.5:4b", "KESTREL_EMBEDDER": "fastembed",
            "KESTREL_RETRIEVER": "rerank", "KESTREL_EVAL_CACHE": "replay"}
GATES = {  # the same commands as CI (chapters 14 and 22): run, then gate
    "eval gate": [["kestrel", "eval", "run", "--name", "launch", "--split", "dev"],
                  ["kestrel", "eval", "gate", "--run", "launch"]],
    "attack gate, worst case": [["kestrel", "attack", "run", "--name", "launch-worst", "--model", "compromised",
                                 "--variants", "all"],
                                ["kestrel", "attack", "gate", "--run", "launch-worst", "--suite", "worst"]],
    "attack gate, live": [["kestrel", "attack", "run", "--name", "launch-live"],
                          ["kestrel", "attack", "gate", "--run", "launch-live", "--suite", "live"]],
}


def scratch_runs() -> list[Path]:
    """The run files the gates above write, by exact name: the only files launch-check deletes."""
    runs = []
    for steps in GATES.values():
        name = steps[0][steps[0].index("--name") + 1]
        runs.append(Path("evals/runs") / (f"attacks-{name}.jsonl" if steps[0][1] == "attack" else f"{name}.jsonl"))
    return runs


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    chapter: int


@dataclass
class Facts:
    service: dict                  # gcloud run services describe --format=json
    budgets: list[dict]            # gcloud billing budgets list --format=json
    policies: list[dict]           # gcloud monitoring policies list --format=json
    down_plan: str                 # what deploy/down.sh --dry-run would delete
    gates: dict[str, bool]         # gate name -> passed
    smoke: tuple[bool, str] = (False, "not run")
    notes: list[str] = field(default_factory=list)


def _template(facts: Facts) -> dict:
    return facts.service.get("spec", {}).get("template", {})


def _env(facts: Facts) -> list[dict]:
    containers = _template(facts).get("spec", {}).get("containers", [{}])
    return containers[0].get("env", [])


def launch_check(facts: Facts) -> list[Check]:
    checks: list[Check] = []
    add = lambda name, ok, detail, chapter: checks.append(Check(name, bool(ok), detail, chapter))  # noqa: E731
    template_meta = _template(facts).get("metadata", {})
    annotations = template_meta.get("annotations", {})
    status = facts.service.get("status", {})
    env = _env(facts)
    plain = {e["name"]: e.get("value", "") for e in env if "valueFrom" not in e}
    from_secrets = {e["name"] for e in env if e.get("valueFrom", {}).get("secretKeyRef")}

    max_scale = annotations.get("autoscaling.knative.dev/maxScale", "unset")
    min_scale = annotations.get("autoscaling.knative.dev/minScale", "0")
    service_max = facts.service.get("metadata", {}).get("annotations", {}).get("run.googleapis.com/maxScale")
    add("scaling", max_scale.isdigit() and int(max_scale) <= 2 and min_scale == "0",
        f"max {max_scale} per revision, min {min_scale}" + (f" (service-wide limit {service_max})" if service_max else ""),
        25)

    names = [b.get("displayName", "") for b in facts.budgets]
    kestrel_budgets = [n for n in names if n.startswith("kestrel-")]
    add("budget", kestrel_budgets, ", ".join(kestrel_budgets) or "no budget named kestrel-…", 25)

    exposed = sorted(n for n in plain if SECRET_LOOKING.search(n) and plain[n])
    missing = [s for s in SECRETS if s not in from_secrets]
    add("secrets", not exposed and not missing,
        "from Secret Manager: " + ", ".join(sorted(from_secrets)) if not exposed and not missing else
        "; ".join(filter(None, [f"set as plain values: {', '.join(exposed)}" if exposed else "",
                                f"not from Secret Manager: {', '.join(missing)}" if missing else ""])), 24)

    as_running = dict(plain)  # what an instance of the template would see
    as_running.update({s: "x" * (MIN_SECRET_BYTES + 8) for s in from_secrets})  # present, values unread
    as_running["K_REVISION"] = template_meta.get("name", "")
    problems = check_production(load_settings(as_running), env=as_running)
    add("production settings", not problems, "; ".join(problems) or "check_production finds nothing", 24)

    failed_gates = [g for g, ok in facts.gates.items() if not ok]
    add("gates", facts.gates and not failed_gates,
        f"failed: {', '.join(failed_gates)}" if failed_gates else ", ".join(facts.gates) + " pass", 22)

    present = {p.get("displayName") for p in facts.policies}
    missing_alerts = [a for a in ALERTS if a not in present]
    add("alerts", not missing_alerts, f"missing: {', '.join(missing_alerts)}" if missing_alerts else ", ".join(ALERTS), 27)

    add("tracing", plain.get("KESTREL_TRACE") == "gcp", f"KESTREL_TRACE={plain.get('KESTREL_TRACE', 'unset')}", 27)

    add("smoke test", facts.smoke[0], facts.smoke[1], 28)

    latest = status.get("latestCreatedRevisionName", "")
    gameday_traffic = [t["revisionName"] for t in status.get("traffic", [])
                       if "gameday" in t.get("revisionName", "") and t.get("percent", 0) > 0]
    left = ([f"KESTREL_FAULT={plain['KESTREL_FAULT']} in the template"] if plain.get("KESTREL_FAULT") else []) + \
        ([f"the newest revision is {latest}"] if "gameday" in latest else []) + \
        ([f"traffic on {', '.join(gameday_traffic)}"] if gameday_traffic else [])
    add("no fault left behind", not left, "; ".join(left) or "no game day revision in the way", 29)

    missing_teardown = [t for t in TEARDOWN if t not in facts.down_plan] + \
        [deleted for deleted, gone in TEARDOWN_IF_CREATED if deleted not in facts.down_plan and gone not in facts.down_plan]
    add("teardown", not missing_teardown,
        f"down.sh would not run: {', '.join(missing_teardown)}" if missing_teardown else "down.sh --dry-run lists every resource",
        25)
    return checks


def gather_offline(folder: Path) -> Facts:
    folder = Path(folder)
    read = lambda name: json.loads((folder / name).read_text())  # noqa: E731
    smoke = read("smoke.json")
    return Facts(service=read("service.json"), budgets=read("budgets.json"), policies=read("policies.json"),
                 down_plan=(folder / "down.txt").read_text(), gates=read("gates.json"),
                 smoke=(smoke["ok"], smoke["detail"]))


def _gcloud_json(*args: str) -> object:
    out = subprocess.run(["gcloud", *args, "--format=json"], capture_output=True, text=True, check=True).stdout
    return json.loads(out or "null")


def gather_live(project: str, region: str = "us-central1") -> Facts:
    service = _gcloud_json("run", "services", "describe", "kestrel", f"--region={region}", f"--project={project}")
    account = subprocess.run(["gcloud", "billing", "projects", "describe", project,
                              "--format=value(billingAccountName)"],
                             capture_output=True, text=True, check=True).stdout.strip().split("/")[-1]
    budgets = _gcloud_json("billing", "budgets", "list", f"--billing-account={account}") or []
    policies = _gcloud_json("monitoring", "policies", "list", f"--project={project}") or []
    env = {**os.environ, "KESTREL_GCP_PROJECT": project}
    down = subprocess.run(["bash", "deploy/down.sh", "--dry-run", "--yes"], capture_output=True, text=True, env=env)
    gates = {}
    for name, steps in GATES.items():
        step_env = {**os.environ, **GATE_ENV}
        if "attack" in name:
            step_env["KESTREL_EXTRA_DOCS"] = "evals/attack-docs"
        gates[name] = all(subprocess.run(["uv", "run", *cmd], capture_output=True, env=step_env).returncode == 0
                          for cmd in steps)
    for run in scratch_runs():  # the gates' own runs: scratch, not history
        run.unlink(missing_ok=True)
    from kestrel.ops import smoke as smoke_module

    url = service["status"]["url"]
    report = smoke_module.smoke(url, smoke_module.load_cases(), post=smoke_module.http_post(url))
    return Facts(service=service, budgets=budgets, policies=policies, down_plan=down.stdout, gates=gates,
                 smoke=(report.ok, report.lines()[-1]))
