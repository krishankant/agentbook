"""Chapter 30: the production-readiness checklist, as code."""

import copy
import json
import shutil
from pathlib import Path

import pytest

from kestrel.ops.launch_check import Facts, gather_offline, launch_check

FIXTURE = Path(__file__).parent / "fixtures" / "launch"


@pytest.fixture
def facts() -> Facts:
    return gather_offline(FIXTURE)


def failing(facts):
    return [c.name for c in launch_check(facts) if not c.ok]


def env_of(facts):
    return facts.service["spec"]["template"]["spec"]["containers"][0]["env"]


def test_launch_check_all_green_fixture(facts):
    checks = launch_check(facts)
    assert failing(facts) == [], [(c.name, c.detail) for c in checks if not c.ok]
    assert len(checks) >= 10 and all(c.chapter for c in checks)  # each names the chapter that taught it


def test_launch_check_flags_plain_env_secret(facts):
    env = env_of(facts)
    env[:] = [e for e in env if e["name"] != "OPENAI_API_KEY"] + [{"name": "OPENAI_API_KEY", "value": "sk-live"}]
    assert "secrets" in failing(facts)
    check, = [c for c in launch_check(facts) if c.name == "secrets"]
    assert "sk-live" not in check.detail  # never print the value it found


def test_launch_check_flags_missing_budget(facts):
    facts.budgets = []
    assert failing(facts) == ["budget"]


def test_launch_check_flags_scaling(facts):
    facts.service["spec"]["template"]["metadata"]["annotations"]["autoscaling.knative.dev/maxScale"] = "10"
    facts.service["spec"]["template"]["metadata"]["annotations"]["autoscaling.knative.dev/minScale"] = "1"
    assert failing(facts) == ["scaling"]


def test_launch_check_flags_a_fault_left_in_the_template(facts):
    env_of(facts).append({"name": "KESTREL_FAULT", "value": "error"})
    facts.service["status"]["latestCreatedRevisionName"] = "kestrel-gameday-054807"
    assert "no fault left behind" in failing(facts)


def test_launch_check_flags_missing_alert_tracing_gate_smoke_teardown(facts):
    facts.policies = [p for p in facts.policies if p["displayName"] != "kestrel-not-done"]
    env = env_of(facts)
    env[:] = [e for e in env if e["name"] != "KESTREL_TRACE"]
    facts.gates["attack gate, live"] = False
    facts.smoke = (False, "smoke: 4/5 passed")
    facts.down_plan = facts.down_plan.replace("secrets delete", "secrets keep")
    assert set(failing(facts)) == {"alerts", "tracing", "gates", "smoke test", "teardown"}


def test_launch_check_flags_bad_production_settings(facts):
    env = env_of(facts)
    env[:] = [e for e in env if e["name"] != "KESTREL_PRICE_IN"]
    assert "production settings" in failing(facts)


def test_cli_offline_exits_1_on_failure(tmp_path, capsys):
    from kestrel.cli import main

    assert main(["launch-check", "--offline", str(FIXTURE)]) == 0
    out = capsys.readouterr().out
    assert "PASS" in out and "(ch. 25)" in out
    broken = tmp_path / "launch"
    shutil.copytree(FIXTURE, broken)
    (broken / "budgets.json").write_text("[]")
    assert main(["launch-check", "--offline", str(broken)]) == 1
    assert "FAIL budget" in capsys.readouterr().out


def test_gates_run_with_the_same_settings_as_ci():
    from kestrel.ops.launch_check import GATE_ENV

    ci = (Path(__file__).parent.parent / ".github" / "workflows" / "ci.yml").read_text()
    job_env = {}
    for line in ci.split("    env:\n", 1)[1].splitlines():
        if not line.startswith("      ") or line.startswith("      -"):
            break
        key, value = line.strip().split(":", 1)
        job_env[key] = value.split("#")[0].strip()
    job_env.pop("FASTEMBED_CACHE_PATH")  # a CI cache folder, not a setting
    assert GATE_ENV == job_env  # replay needs the provider and model the recordings were made with


def test_only_the_gates_own_runs_are_deleted():
    from kestrel.ops.launch_check import scratch_runs

    names = sorted(p.name for p in scratch_runs())
    assert names == ["attacks-launch-live.jsonl", "attacks-launch-worst.jsonl", "launch.jsonl"]  # never "prelaunch"


def test_teardown_check_needs_the_keyless_deploy_identity_deleted_or_gone(facts):
    assert "teardown" not in failing(facts)  # the fixture's plan reports both as already gone
    facts.down_plan = "\n".join(l for l in facts.down_plan.splitlines() if "kestrel-deployer" not in l
                                 and "kestrel-github" not in l)  # an old down.sh that doesn't know about them
    assert "teardown" in failing(facts)
