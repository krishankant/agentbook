"""deploy/*.sh against a stub gcloud that records each call (chapter 25). Nothing here reaches Google Cloud."""

import copy

import os
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
STUB = r'''#!/bin/bash
# records argv (one call per line) and, for --data-file=-, what arrived on stdin
printf '%s\n' "$*" >> "$GCLOUD_LOG"
for a in "$@"; do [ "$a" = "--data-file=-" ] && cat >> "$GCLOUD_STDIN" && printf '\n' >> "$GCLOUD_STDIN"; done
case "$*" in
  "config get-value project") printf '%s\n' "$STUB_PROJECT"; exit 0 ;;
  "projects describe "*"projectNumber"*) echo 123456789; exit 0 ;;
esac
if [ -n "${STUB_MISSING:-}" ] && printf '%s' "$*" | grep -q -- "$STUB_MISSING"; then exit 1; fi
case "$*" in
  *"secrets versions describe"*) echo "projects/p/secrets/x/versions/3" ;;
  *"billing projects describe"*) echo "billingAccounts/0000-1111-2222" ;;
  *"run services describe"*"--format=json"*) cat "$STUB_DESCRIBE_JSON" ;;
  *"run services describe"*) echo "https://kestrel-abc-uc.a.run.app" ;;
  "auth print-access-token") echo "ya29.TOKEN-XYZ" ;;
  *"monitoring policies list"*) [ -n "${STUB_POLICIES:-}" ] && echo "projects/p/alertPolicies/1" ;;
esac
exit 0
'''


@pytest.fixture
def stub(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gcloud = bin_dir / "gcloud"
    gcloud.write_text(STUB)
    gcloud.chmod(gcloud.stat().st_mode | stat.S_IEXEC)
    curl = bin_dir / "curl"  # records its arguments and stdin; lists no buckets unless STUB_TRACE_BUCKET is set
    curl.write_text('#!/bin/bash\nprintf \'%s\\n\' "$*" >> "$CURL_LOG"; cat >> "$CURL_STDIN"\n'
                    '[ -n "${STUB_TRACE_BUCKET:-}" ] && echo \'{"buckets":[{"name":"x/buckets/_Trace"}]}\'\nexit 0\n')
    curl.chmod(curl.stat().st_mode | stat.S_IEXEC)
    return tmp_path


def run(stub, script, *args, stdin="", **env):
    base = {"PATH": f"{stub / 'bin'}:/usr/bin:/bin", "HOME": str(stub), "GCLOUD_LOG": str(stub / "log"),
            "GCLOUD_STDIN": str(stub / "stdin"), "CURL_LOG": str(stub / "curl"), "CURL_STDIN": str(stub / "curl-stdin"), "STUB_PROJECT": "kestrel-demo", "KESTREL_GCP_PROJECT": "kestrel-demo",
            "KESTREL_MODEL": "gpt-x-mini", "KESTREL_PRICE_IN": "0.15", "KESTREL_PRICE_OUT": "0.60"}
    p = subprocess.run(["/bin/bash", str(ROOT / "deploy" / script), *args], input=stdin, capture_output=True,
                       text=True, env={**base, **env}, cwd=ROOT, timeout=60)
    calls = (stub / "log").read_text().splitlines() if (stub / "log").exists() else []
    return p, calls


def _changes(calls):
    return [c for c in calls if any(w in c.split() for w in ("delete", "create", "deploy", "add-iam-policy-binding"))]


def test_down_refuses_blank_project(stub):
    p, calls = run(stub, "down.sh", "--yes", KESTREL_GCP_PROJECT="  ")
    assert p.returncode != 0 and "KESTREL_GCP_PROJECT" in p.stderr and _changes(calls) == []


def test_down_refuses_project_mismatch(stub):
    p, calls = run(stub, "down.sh", "--yes", STUB_PROJECT="someone-elses-project")
    assert p.returncode != 0 and "someone-elses-project" in p.stderr and _changes(calls) == []


def test_down_requires_yes(stub):
    p, calls = run(stub, "down.sh")
    assert p.returncode != 0 and "--yes" in p.stderr and _changes(calls) == []


def test_down_dry_run_lists_only_kestrel(stub):
    p, calls = run(stub, "down.sh", "--dry-run", "--yes")
    assert p.returncode == 0, p.stderr
    assert _changes(calls) == []  # a dry run changes nothing
    planned = [l for l in p.stdout.splitlines() if l.startswith("+ gcloud") and " delete" in l]
    assert len(planned) >= 4 and all("kestrel" in l for l in planned)
    assert not any("firestore" in l for l in planned)  # data stays unless --delete-data
    assert "budget" in p.stdout.lower()


def test_down_deletes_data_only_when_asked(stub):
    p, _ = run(stub, "down.sh", "--dry-run", "--yes", "--delete-data")
    assert any(l.startswith("+ gcloud firestore databases delete") for l in p.stdout.splitlines())


def test_down_real_run_deletes(stub):
    p, calls = run(stub, "down.sh", "--yes")
    assert p.returncode == 0, p.stderr
    deleted = [c for c in calls if " delete" in c]
    assert any(c.startswith("run services delete kestrel") for c in deleted)
    assert all("kestrel" in c for c in deleted)


def test_up_never_puts_secret_in_argv(stub):
    p, calls = run(stub, "up.sh", stdin="sk-SECRET-123\n", STUB_MISSING="secrets describe")
    assert p.returncode == 0, p.stderr
    assert not any("sk-SECRET-123" in c for c in calls) and "sk-SECRET-123" not in p.stdout + p.stderr
    stdin = (stub / "stdin").read_text().splitlines()
    assert "sk-SECRET-123" in stdin
    session = [s for s in stdin if s != "sk-SECRET-123"]
    assert len(session) == 1 and len(session[0]) >= 43 and not any(session[0] in c for c in calls)


def test_up_sets_max_instances_and_labels(stub):
    p, calls = run(stub, "up.sh")
    assert p.returncode == 0, p.stderr
    deploy, = [c for c in calls if c.startswith("run deploy kestrel")]
    for flag in ("--max-instances=2", "--min-instances=0", "--labels=app=kestrel", "--source=.",
                 "--service-account=kestrel-run@kestrel-demo.iam.gserviceaccount.com", "--timeout=60"):
        assert flag in deploy.split(), flag
    assert "KESTREL_STORE=firestore" in deploy and "KESTREL_MODEL=gpt-x-mini" in deploy
    assert "kestrel-openai-key:3" in deploy and ":latest" not in deploy  # secrets pinned to a version
    assert not any(c.startswith("secrets create") for c in calls)  # they existed already


def test_up_requires_model(stub):
    p, calls = run(stub, "up.sh", KESTREL_MODEL="")
    assert p.returncode != 0 and "KESTREL_MODEL" in p.stderr and _changes(calls) == []


def test_up_grants_secret_access_per_secret(stub):
    _, calls = run(stub, "up.sh")
    grants = [c for c in calls if "secretmanager.secretAccessor" in c]
    assert grants and all(c.startswith("secrets add-iam-policy-binding kestrel-") for c in grants)


def test_budget_has_three_alerts_and_amount(stub):
    p, calls = run(stub, "budget.sh", KESTREL_BUDGET_USD="15", STUB_MISSING="budgets list")
    assert p.returncode == 0, p.stderr
    create, = [c for c in calls if c.startswith("billing budgets create")]
    assert "--budget-amount=15USD" in create.split()
    assert [a for a in create.split() if a.startswith("--threshold-rule")] == [
        "--threshold-rule=percent=0.5", "--threshold-rule=percent=0.9", "--threshold-rule=percent=1.0"]
    assert "--filter-projects=projects/kestrel-demo" in create.split()
    assert "does not stop" in p.stdout


def test_up_dry_run_on_a_fresh_project_changes_nothing(stub):
    # nothing exists yet: no secrets, so no versions to look up either
    p, calls = run(stub, "up.sh", stdin="sk-SECRET-123\n", DRY_RUN="1", STUB_MISSING="describe")
    assert p.returncode == 0, p.stderr
    assert _changes(calls) == [] and not any("enable" in c.split() for c in calls)
    assert "+ gcloud run deploy kestrel" in p.stdout and "sk-SECRET-123" not in p.stdout
    assert p.stdout.count("add-iam-policy-binding") == 5  # every grant is shown, not hidden with its output


def test_down_dry_run_shows_role_removals(stub):
    p, _ = run(stub, "down.sh", "--dry-run", "--yes")
    runtime = [l for l in p.stdout.splitlines() if "remove-iam-policy-binding" in l and "kestrel-run@" in l]
    assert len(runtime) == 3  # the runtime account's three roles (the deployer's five are their own test)


def test_up_accepts_a_key_without_a_final_newline(stub):
    # printf '%s' "$K" > file writes no newline; read returns 1 at end of input but has the key
    p, calls = run(stub, "up.sh", stdin="sk-SECRET-123", STUB_MISSING="secrets describe")
    assert p.returncode == 0, p.stderr
    assert "sk-SECRET-123" in (stub / "stdin").read_text().splitlines()


def test_up_passes_prices_and_cap(stub):
    p, calls = run(stub, "up.sh", KESTREL_DAILY_CAP_USD="1.50")
    assert p.returncode == 0, p.stderr
    deploy, = [c for c in calls if c.startswith("run deploy kestrel")]
    for setting in ("KESTREL_PRICE_IN=0.15", "KESTREL_PRICE_OUT=0.60", "KESTREL_DAILY_CAP_USD=1.50"):
        assert setting in deploy, setting


def test_up_requires_prices(stub):
    p, calls = run(stub, "up.sh", KESTREL_PRICE_IN="")
    assert p.returncode != 0 and "KESTREL_PRICE_IN" in p.stderr and _changes(calls) == []


def test_alerts_creates_metrics_and_policies_named_kestrel(stub):
    p, calls = run(stub, "alerts.sh", KESTREL_DAILY_CAP_USD="2", STUB_MISSING="metrics describe")
    assert p.returncode == 0, p.stderr
    metrics = [c for c in calls if c.startswith("logging metrics create")]
    assert {c.split()[3] for c in metrics} == {"kestrel-not-done", "kestrel-guard-actions", "kestrel-cost",
                                               "kestrel-spend-warning"}
    policies = [c for c in calls if c.startswith("monitoring policies create")]
    assert len(policies) == 3


def test_alerts_dry_run_changes_nothing(stub):
    p, calls = run(stub, "alerts.sh", DRY_RUN="1", STUB_MISSING="metrics describe")
    assert p.returncode == 0, p.stderr
    assert _changes(calls) == [] and p.stdout.count("+ gcloud logging metrics create") == 4


def test_down_deletes_alerts_and_metrics(stub):
    p, _ = run(stub, "down.sh", "--dry-run", "--yes", STUB_POLICIES="1")
    planned = [l for l in p.stdout.splitlines() if l.startswith("+ gcloud")]
    for metric in ("kestrel-not-done", "kestrel-guard-actions", "kestrel-cost", "kestrel-spend-warning"):
        assert any(f"logging metrics delete {metric}" in l for l in planned), metric
    assert any("monitoring policies delete" in l for l in planned)


def test_alerts_email_channel_only_when_asked(stub):
    p, calls = run(stub, "alerts.sh", STUB_MISSING="metrics describe")
    assert not any("channels create" in c for c in calls)
    p, calls = run(stub, "alerts.sh", STUB_MISSING="metrics describe", KESTREL_ALERT_EMAIL="ops@shop.example")
    assert p.returncode == 0, p.stderr
    assert any("channels create" in c and "email_address=ops@shop.example" in c for c in calls)


def test_up_turns_on_tracing(stub):
    p, calls = run(stub, "up.sh")
    deploy, = [c for c in calls if c.startswith("run deploy kestrel")]
    assert "KESTREL_TRACE=gcp" in deploy and "KESTREL_GCP_PROJECT=kestrel-demo" in deploy


def test_alert_policies_are_valid_json_with_documentation_type():
    import json
    import re

    text = (ROOT / "deploy" / "alerts.sh").read_text()
    bodies = re.findall(r"<<JSON\n(.*?)\nJSON\n", text, re.S)
    assert len(bodies) == 3
    for body in bodies:
        policy = json.loads(body.replace("$CHANNELS", "[]").replace("${KESTREL_DAILY_CAP_USD:-2}", "2"))
        assert policy["displayName"].startswith("kestrel-") and policy["userLabels"] == {"app": "kestrel"}
        if "documentation" in policy:  # Cloud Monitoring refuses content without a MIME type
            assert policy["documentation"]["mimeType"] == "text/markdown"


def test_up_creates_the_trace_bucket_when_missing(stub):
    p, calls = run(stub, "up.sh")
    assert p.returncode == 0, p.stderr
    assert any("services enable" in c and "observability.googleapis.com" in c for c in calls)
    curl = (stub / "curl").read_text()
    assert "buckets?bucketId=_Trace" in curl and "-X POST" in curl
    assert "TOKEN-XYZ" not in curl  # the token goes on stdin, never in a command line
    assert "TOKEN-XYZ" in (stub / "curl-stdin").read_text()


def test_up_leaves_an_existing_trace_bucket(stub):
    p, _ = run(stub, "up.sh", STUB_TRACE_BUCKET="1")
    assert p.returncode == 0, p.stderr
    assert "-X POST" not in (stub / "curl").read_text() and "already there: _Trace" in p.stdout


SERVING = {"status": {"url": "https://kestrel-abc-uc.a.run.app", "traffic": [
    {"revisionName": "kestrel-00009-new", "percent": 100, "latestRevision": True},
    {"revisionName": "kestrel-00007-old", "percent": 0, "tag": "stable"},
    {"revisionName": "kestrel-00005-capdemo", "percent": 0}]}}


def describe(stub, data):
    import json

    path = stub / "describe.json"
    path.write_text(json.dumps(data))
    return str(path)


def test_rollback_targets_the_revision_tagged_stable(stub):
    p, calls = run(stub, "release.sh", "rollback", STUB_DESCRIBE_JSON=describe(stub, SERVING))
    assert p.returncode == 0, p.stderr
    moves = [c for c in calls if "update-traffic" in c]
    assert len(moves) == 1 and "--to-revisions=kestrel-00007-old=100" in moves[0]


def test_rollback_refuses_without_a_stable_revision(stub):
    data = {"status": {"traffic": [{"revisionName": "kestrel-00009-new", "percent": 100}]}}
    p, calls = run(stub, "release.sh", "rollback", STUB_DESCRIBE_JSON=describe(stub, data))
    assert p.returncode != 0 and "stable" in p.stderr
    assert not any("update-traffic" in c for c in calls)


def test_canary_tags_stable_deploys_without_traffic_smokes_then_shifts(stub):
    p, calls = run(stub, "release.sh", "canary", "10", KESTREL_SMOKE="true",
                   STUB_DESCRIBE_JSON=describe(stub, SERVING))
    assert p.returncode == 0, p.stderr
    tag = [i for i, c in enumerate(calls) if "--update-tags=stable=kestrel-00009-new" in c]
    deploy = [i for i, c in enumerate(calls) if c.startswith("run deploy kestrel")]
    shift = [i for i, c in enumerate(calls) if "--to-tags=canary=10" in c]
    assert tag and deploy and shift and tag[0] < deploy[0] < shift[0]
    assert "--no-traffic" in calls[deploy[0]] and "--tag=canary" in calls[deploy[0]]
    assert "--max-instances=2" in calls[deploy[0]]  # the same guards as up.sh
    assert "https://canary---kestrel-abc-uc.a.run.app" in p.stdout


def test_release_never_shifts_traffic_when_smoke_fails(stub):
    p, calls = run(stub, "release.sh", "canary", "10", KESTREL_SMOKE="false",
                   STUB_DESCRIBE_JSON=describe(stub, SERVING))
    assert p.returncode != 0 and "smoke" in p.stderr.lower()
    assert any(c.startswith("run deploy kestrel") for c in calls)
    assert not any("--to-tags" in c or "--to-latest" in c for c in calls)


CANARY_AT_10 = {"status": {"latestCreatedRevisionName": "kestrel-v-new-0101", "traffic": [
    {"revisionName": "kestrel-00009-old", "percent": 90, "tag": "stable"},
    {"revisionName": "kestrel-v-new-0101", "percent": 10, "tag": "canary"}]}}


def test_promote_sends_all_traffic_to_the_canary_by_name(stub):
    # Final review: --to-latest goes to the latest *ready* revision, which need not be the canary.
    p, calls = run(stub, "release.sh", "promote", STUB_DESCRIBE_JSON=describe(stub, CANARY_AT_10))
    assert p.returncode == 0, p.stderr
    moves = [c for c in calls if "update-traffic" in c]
    assert len(moves) == 1 and "--to-revisions=kestrel-v-new-0101=100" in moves[0]
    assert not any("--to-latest" in c for c in calls)


def test_promote_refuses_a_canary_with_no_traffic(stub):
    # A canary whose smoke test failed never got its 10%; promoting it would skip the gate.
    data = copy.deepcopy(CANARY_AT_10)
    data["status"]["traffic"] = [{"revisionName": "kestrel-00009-old", "percent": 100, "tag": "stable"},
                                 {"revisionName": "kestrel-v-new-0101", "tag": "canary"}]
    p, calls = run(stub, "release.sh", "promote", STUB_DESCRIBE_JSON=describe(stub, data))
    assert p.returncode != 0 and "no traffic" in p.stderr
    assert not any("update-traffic" in c for c in calls)


def test_canary_percent_must_be_1_to_50(stub):
    for bad in ("0", "51", "ten"):
        p, calls = run(stub, "release.sh", "canary", bad, KESTREL_SMOKE="true")
        assert p.returncode != 0 and _changes(calls) == []


def test_wif_condition_pins_repo_and_branch(stub):
    p, calls = run(stub, "wif.sh", STUB_MISSING="describe")
    assert p.returncode == 0, p.stderr
    provider, = [c for c in calls if "workload-identity-pools providers create-oidc" in c]
    assert "assertion.repository=='krishankant/agentbook'" in provider
    assert "assertion.ref=='refs/heads/main'" in provider
    assert "--issuer-uri=https://token.actions.githubusercontent.com" in provider
    binding, = [c for c in calls if "iam.workloadIdentityUser" in c]
    assert "attribute.repository/krishankant/agentbook" in binding  # only this repository may act as it
    assert not any("keys create" in c for c in calls)  # no key file, ever


def test_wif_repo_can_be_changed_for_a_fork(stub):
    p, calls = run(stub, "wif.sh", STUB_MISSING="describe", KESTREL_GITHUB_REPO="someone/agentbook")
    provider, = [c for c in calls if "providers create-oidc" in c]
    assert "assertion.repository=='someone/agentbook'" in provider


def test_deploy_workflow_is_gated_and_keyless():
    import yaml

    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "deploy.yml").read_text())
    on = wf.get("on") or wf.get(True)  # YAML reads a bare `on:` key as True
    assert "workflow_dispatch" in on and on["push"]["branches"] == ["main"]
    release = wf["jobs"]["release"]
    assert release["needs"] == "ci" and "vars.DEPLOY_ENABLED == 'true'" in release["if"]
    assert release["permissions"] == {"contents": "read", "id-token": "write"}
    steps = {s.get("uses", "").split("@")[0]: s for s in release["steps"]}
    auth = steps["google-github-actions/auth"]["with"]
    assert set(auth) == {"workload_identity_provider", "service_account"}  # no credentials_json: no key
    assert any("deploy/release.sh canary 10" in s.get("run", "") for s in release["steps"])
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
    assert "workflow_call" in (ci.get("on") or ci.get(True))  # so deploy.yml can require it


def test_alert_on_chats_that_did_not_finish_points_to_the_runbook():
    import json
    import re

    text = (ROOT / "deploy" / "alerts.sh").read_text()
    body, = [b for b in re.findall(r"<<JSON\n(.*?)\nJSON\n", text, re.S) if "kestrel-not-done" in b]
    policy = json.loads(body.replace("$CHANNELS", "[]"))
    condition = policy["conditions"][0]["conditionThreshold"]
    assert "logging.googleapis.com/user/kestrel-not-done" in condition["filter"]
    assert condition["thresholdValue"] == 3 and condition["aggregations"][0]["alignmentPeriod"] == "300s"
    assert "docs/runbook.md" in policy["documentation"]["content"]


def test_gameday_deploys_a_faulty_revision_with_no_traffic(stub):
    p, calls = run(stub, "release.sh", "gameday", "error", STUB_DESCRIBE_JSON=describe(stub, SERVING))
    assert p.returncode == 0, p.stderr
    deploy, = [c for c in calls if c.startswith("run deploy kestrel")]
    assert "--no-traffic" in deploy and "--tag=gameday" in deploy and "--revision-suffix=gameday-" in deploy
    assert "KESTREL_FAULT=error" in deploy
    assert not any("--to-tags" in c or "--to-latest" in c for c in calls)  # customers never reach it
    assert "gameday---kestrel-abc-uc.a.run.app" in p.stdout


def test_gameday_refuses_an_unknown_fault(stub):
    p, calls = run(stub, "release.sh", "gameday", "explode", STUB_DESCRIBE_JSON=describe(stub, SERVING))
    assert p.returncode != 0 and "slow, error or unavailable" in p.stderr
    assert not any(c.startswith("run deploy") for c in calls)


def test_an_ordinary_release_never_carries_a_fault(stub):
    p, calls = run(stub, "release.sh", "canary", "10", KESTREL_SMOKE="true", KESTREL_FAULT="error",
                   STUB_DESCRIBE_JSON=describe(stub, SERVING))
    deploy, = [c for c in calls if c.startswith("run deploy kestrel")]
    assert "KESTREL_FAULT" not in deploy


def test_gameday_end_removes_the_tag(stub):
    p, calls = run(stub, "release.sh", "gameday-end", STUB_DESCRIBE_JSON=describe(stub, SERVING))
    assert p.returncode == 0, p.stderr
    assert any("update-traffic" in c and "--remove-tags=gameday" in c for c in calls)


def test_promote_refuses_when_the_latest_revision_is_a_gameday(stub):
    data = {"status": {"latestCreatedRevisionName": "kestrel-gameday-061500", "traffic": [
        {"revisionName": "kestrel-00009-new", "percent": 90},
        {"revisionName": "kestrel-gameday-061500", "percent": 10, "tag": "canary"}]}}
    p, calls = run(stub, "release.sh", "promote", STUB_DESCRIBE_JSON=describe(stub, data))
    assert p.returncode != 0 and "game day" in p.stderr
    assert not any("update-traffic" in c for c in calls)


def test_down_deletes_alert_policies_before_the_metrics_they_use(stub):
    # The real teardown failed: "Cannot delete metric kestrel-not-done. That metric is still used in an
    # alerting policy." Policies (and their channel) go first.
    p, _ = run(stub, "down.sh", "--dry-run", "--yes", STUB_POLICIES="1")
    planned = [l for l in p.stdout.splitlines() if l.startswith("+ gcloud")]
    policy = min(i for i, l in enumerate(planned) if "monitoring policies delete" in l)
    metric = min(i for i, l in enumerate(planned) if "logging metrics delete" in l)
    assert policy < metric


def test_down_deletes_the_keyless_deploy_identity(stub):
    # Final review: wif.sh's deployer (run.admin, cloudbuild editor…) and the pool trusting the repo were left.
    p, _ = run(stub, "down.sh", "--dry-run", "--yes")
    planned = "\n".join(l for l in p.stdout.splitlines() if l.startswith("+ gcloud"))
    deployer = "kestrel-deployer@kestrel-demo.iam.gserviceaccount.com"
    for role in ("roles/run.admin", "roles/cloudbuild.builds.editor", "roles/secretmanager.viewer"):
        assert f"remove-iam-policy-binding kestrel-demo --member=serviceAccount:{deployer} --role={role}" in planned
    assert f"iam service-accounts delete {deployer}" in planned
    assert "workload-identity-pools providers delete github --workload-identity-pool=kestrel-github" in planned
    assert "workload-identity-pools delete kestrel-github" in planned
    # the provider before its pool
    assert planned.index("providers delete github") < planned.index("workload-identity-pools delete kestrel-github")


def test_down_says_the_deploy_identity_is_gone_when_wif_was_never_run(stub):
    p, _ = run(stub, "down.sh", "--dry-run", "--yes", STUB_MISSING="kestrel-github\\|kestrel-deployer")
    assert "workload-identity-pools delete" not in p.stdout
    assert "already gone: workload identity pool kestrel-github" in p.stdout
    assert "already gone: service account kestrel-deployer" in p.stdout


def test_not_done_alert_text_agrees_with_the_corrected_runbook():
    # Final review: the alert still said "roll back if it is new", the rule the game day proved harmful.
    import json
    import re

    text = (ROOT / "deploy" / "alerts.sh").read_text()
    body, = [b for b in re.findall(r"<<JSON\n(.*?)\nJSON\n", text, re.S) if "kestrel-not-done" in b]
    doc = json.loads(body.replace("$CHANNELS", "[]"))["documentation"]["content"]
    assert "if it is new" not in doc and "serves customers" in doc
