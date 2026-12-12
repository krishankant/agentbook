#!/bin/bash
# Release a new version of Kestrel in small, reversible steps (chapter 28).
#   bash deploy/release.sh canary 10   # deploy with no traffic, smoke-test it, then give it 10%
#   bash deploy/release.sh promote     # give the canary (by name) all the traffic
#   bash deploy/release.sh rollback    # give all the traffic back to the revision tagged "stable"
#   bash deploy/release.sh gameday error   # chapter 29: a revision that fails on purpose, with no traffic
#   bash deploy/release.sh gameday-end     # take the gameday address away
# Needs KESTREL_GCP_PROJECT, and for canary the same settings as deploy/up.sh (model and prices).
. "$(dirname "$0")/lib.sh"

SMOKE="${KESTREL_SMOKE:-uv run kestrel smoke}"   # tests replace it with true or false
GAMEDAY_FAULT=""   # set only by the gameday command below, never from the environment

describe_json() {
  gcloud run services describe "$SERVICE" --region="$REGION" --project="$PROJECT" --format=json
}

# Read one fact out of the service's description. Never guessed: if it isn't there, we stop.
from_service() {  # what: serving | stable | url
  describe_json | python3 -c '
import json, sys
what, status = sys.argv[1], json.load(sys.stdin).get("status", {})
traffic = status.get("traffic", [])
if what == "url":
    print(status.get("url", ""))
elif what == "latest":    # the newest revision, with or without traffic
    print(status.get("latestCreatedRevisionName", ""))
elif what == "canary":    # the revision tagged "canary", and its share of traffic now
    c = next((t for t in traffic if t.get("tag") == "canary" and t.get("revisionName")), None)
    print(c["revisionName"], c.get("percent", 0)) if c else print("")
elif what == "serving":   # the revision with the largest share of traffic now
    live = [t for t in traffic if t.get("percent", 0) > 0 and t.get("revisionName")]
    print(max(live, key=lambda t: t["percent"])["revisionName"] if live else "")
elif what == "stable":    # the revision tagged "stable" by the last canary
    print(next((t["revisionName"] for t in traffic if t.get("tag") == "stable" and t.get("revisionName")), ""))
' "$1"
}

case "${1:-}" in
  canary)
    pct="${2:-}"
    case "$pct" in ''|*[!0-9]*) die "canary needs a percentage from 1 to 50, e.g.: release.sh canary 10" ;; esac
    [ "$pct" -ge 1 ] && [ "$pct" -le 50 ] || die "canary needs a percentage from 1 to 50"
    require_model_settings
    require_project

    echo "== 1. Remember what serves now, so rollback knows where to go"
    serving="$(from_service serving)"
    [ -n "$serving" ] || die "no revision is serving traffic; deploy with deploy/up.sh first"
    run gcloud run services update-traffic "$SERVICE" --region="$REGION" --project="$PROJECT" \
      --update-tags="stable=$serving" --quiet

    echo "== 2. Deploy the new version with no traffic, at its own address"
    deploy_kestrel --no-traffic --tag=canary --revision-suffix="v-$(git rev-parse --short HEAD 2>/dev/null || echo dev)-$(date -u +%H%M%S)"
    url="$(from_service url)"
    canary="${url/https:\/\//https://canary---}"
    echo "The new revision answers at $canary (no customer traffic yet)"

    echo "== 3. Smoke test: five questions it must answer properly"
    if [ "${DRY_RUN:-0}" = 1 ]; then echo "+ $SMOKE $canary"
    elif ! $SMOKE "$canary"; then
      die "smoke test failed: traffic was NOT shifted. $serving still serves everyone. Fix it, or look at $canary"
    fi

    echo "== 4. Give it $pct% of the traffic"
    run gcloud run services update-traffic "$SERVICE" --region="$REGION" --project="$PROJECT" \
      --to-tags="canary=$pct" --quiet
    echo "Now watch it (chapter 27). Then: release.sh promote, or release.sh rollback."
    ;;
  promote)
    require_project
    # By name, never "latest": --to-latest means the newest *ready* revision, which may be a game day
    # revision or anything but the canary that passed its smoke test (final review).
    read -r canary canary_pct <<< "$(from_service canary)"
    [ -n "${canary:-}" ] || die "no revision is tagged canary; release one with: release.sh canary 10"
    case "$canary" in
      *gameday*) die "the canary is a game day revision; release a real version with: release.sh canary 10" ;;
    esac
    [ "${canary_pct:-0}" -gt 0 ] || die "$canary has no traffic: its smoke test failed, or step 4 never ran"
    run gcloud run services update-traffic "$SERVICE" --region="$REGION" --project="$PROJECT" \
      --to-revisions="$canary=100" --quiet
    echo "All traffic is on $canary."
    ;;
  rollback)
    require_project
    stable="$(from_service stable)"
    [ -n "$stable" ] || die "no revision is tagged stable; list them with: gcloud run revisions list --service=$SERVICE --region=$REGION"
    run gcloud run services update-traffic "$SERVICE" --region="$REGION" --project="$PROJECT" \
      --to-revisions="$stable=100" --quiet
    echo "All traffic is back on $stable."
    ;;
  gameday)
    case "${2:-}" in slow|error|unavailable) ;; *) die "gameday needs a fault: slow, error or unavailable" ;; esac
    require_model_settings
    require_project
    echo "== Game day: deploy a revision that fails on purpose ($2), with no traffic"
    GAMEDAY_FAULT="$2"
    deploy_kestrel --no-traffic --tag=gameday --revision-suffix="gameday-$(date -u +%H%M%S)"
    url="$(from_service url)"
    echo "It answers only at ${url/https:\/\//https://gameday---}. Customers stay where they were."
    ;;
  gameday-end)
    require_project
    run gcloud run services update-traffic "$SERVICE" --region="$REGION" --project="$PROJECT" \
      --remove-tags=gameday --quiet
    echo "The gameday address is gone. The revision stays in the list, with no traffic."
    ;;
  *) die "usage: release.sh canary <percent> | promote | rollback | gameday <slow|error|unavailable> | gameday-end" ;;
esac
