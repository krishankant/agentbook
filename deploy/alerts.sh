#!/bin/bash
# Signals and alerts for the deployed Kestrel (chapter 27). Run after deploy/up.sh.
#   KESTREL_GCP_PROJECT=my-project bash deploy/alerts.sh
#   KESTREL_ALERT_EMAIL=you@example.com ...   also email the alerts (otherwise they show in the console)
#   DRY_RUN=1 ...                             print what would be created, change nothing
# Everything is named kestrel-..., and deploy/down.sh deletes it.
. "$(dirname "$0")/lib.sh"
require_project

# Kestrel's own log lines (one JSON object per chat; see kestrel/telemetry.py)
BASE='resource.type="cloud_run_revision" AND resource.labels.service_name="kestrel"'
CHAT="$BASE AND jsonPayload.event=\"chat\""
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT

# A counter: how many log lines match the filter.
counter() {  # name, description, filter
  if exists gcloud logging metrics describe "$1" --project="$PROJECT"; then
    run gcloud logging metrics update "$1" --description="$2" --log-filter="$3" --project="$PROJECT"
  else
    run gcloud logging metrics create "$1" --description="$2" --log-filter="$3" --project="$PROJECT"
  fi
}

counter kestrel-not-done "Chats that stopped without an answer (stopped is not done)" \
  "$CHAT AND jsonPayload.stopped!=\"done\""
counter kestrel-guard-actions "Chats where the output guard removed something" "$CHAT AND jsonPayload.guard>0"
counter kestrel-spend-warning "Today's model spending passed 80% of the daily cap" \
  "$BASE AND jsonPayload.event=\"spend_warning\""

# A distribution: the cost of each chat, to chart spending by the hour.
cat > "$TMP/cost.yaml" <<YAML
description: Model cost of each chat, in US dollars
filter: '$CHAT'
valueExtractor: EXTRACT(jsonPayload.cost_usd)
metricDescriptor: {metricKind: DELTA, valueType: DISTRIBUTION, unit: USD}
bucketOptions: {exponentialBuckets: {numFiniteBuckets: 20, growthFactor: 2, scale: 0.00001}}
YAML
if exists gcloud logging metrics describe kestrel-cost --project="$PROJECT"; then
  run gcloud logging metrics update kestrel-cost --config-from-file="$TMP/cost.yaml" --project="$PROJECT"
else
  run gcloud logging metrics create kestrel-cost --config-from-file="$TMP/cost.yaml" --project="$PROJECT"
fi

# Where alerts go: an email, if you give one; without it they appear in the console's Alerting page.
CHANNELS="[]"
if [ -n "${KESTREL_ALERT_EMAIL:-}" ]; then
  run gcloud beta monitoring channels create --display-name=kestrel-email --type=email \
    --channel-labels="email_address=$KESTREL_ALERT_EMAIL" --project="$PROJECT" --format=none
  if [ "${DRY_RUN:-0}" != 1 ]; then
    channel="$(gcloud beta monitoring channels list --filter='displayName="kestrel-email"' \
      --format='value(name)' --project="$PROJECT" | head -1)"
    CHANNELS="[\"$channel\"]"
  fi
fi

policy() {  # display name, then the policy's JSON on stdin
  cat > "$TMP/$1.json"
  if [ -n "$(gcloud monitoring policies list --filter="displayName=\"$1\"" --format='value(name)' \
      --project="$PROJECT" 2>/dev/null || true)" ]; then
    echo "  (already there: alert $1)"
  else
    run gcloud monitoring policies create --policy-from-file="$TMP/$1.json" --project="$PROJECT" --format=none
  fi
}

# 1. Errors: more than 3 server errors (5xx) in 5 minutes.
policy kestrel-5xx <<JSON
{"displayName": "kestrel-5xx", "userLabels": {"app": "kestrel"}, "combiner": "OR",
 "notificationChannels": $CHANNELS,
 "conditions": [{"displayName": "5xx responses",
   "conditionThreshold": {
     "filter": "resource.type=\"cloud_run_revision\" AND resource.labels.service_name=\"kestrel\" AND metric.type=\"run.googleapis.com/request_count\" AND metric.labels.response_code_class=\"5xx\"",
     "aggregations": [{"alignmentPeriod": "300s", "perSeriesAligner": "ALIGN_SUM", "crossSeriesReducer": "REDUCE_SUM"}],
     "comparison": "COMPARISON_GT", "thresholdValue": 3, "duration": "0s"}}]}
JSON

# 2. Cost: today's model spending passed 80% of the cap (the app logs this once a day).
policy kestrel-spend-80 <<JSON
{"displayName": "kestrel-spend-80", "userLabels": {"app": "kestrel"}, "combiner": "OR",
 "notificationChannels": $CHANNELS,
 "documentation": {"mimeType": "text/markdown", "content": "Kestrel's model spending today passed 80% of KESTREL_DAILY_CAP_USD (${KESTREL_DAILY_CAP_USD:-2}). At 100% it stops answering until midnight UTC."},
 "conditions": [{"displayName": "spend warning logged",
   "conditionThreshold": {
     "filter": "resource.type=\"cloud_run_revision\" AND metric.type=\"logging.googleapis.com/user/kestrel-spend-warning\"",
     "aggregations": [{"alignmentPeriod": "300s", "perSeriesAligner": "ALIGN_SUM", "crossSeriesReducer": "REDUCE_SUM"}],
     "comparison": "COMPARISON_GT", "thresholdValue": 0, "duration": "0s"}}]}
JSON

# 3. Quality: more than 3 chats in 5 minutes that ended without a proper answer (chapter 29). The model
#    failing comes back as a polite apology with HTTP 200, so the 5xx alert never sees it; this one does.
policy kestrel-not-done <<JSON
{"displayName": "kestrel-not-done", "userLabels": {"app": "kestrel"}, "combiner": "OR",
 "notificationChannels": $CHANNELS,
 "documentation": {"mimeType": "text/markdown", "content": "More than 3 chats in 5 minutes ended without an answer (model errors, step limits, budget). Follow docs/runbook.md: find which revision fails, then roll back only if that revision serves customers (a revision with 0% traffic needs its tag removed, not a rollback)."},
 "conditions": [{"displayName": "chats not finished",
   "conditionThreshold": {
     "filter": "resource.type=\"cloud_run_revision\" AND metric.type=\"logging.googleapis.com/user/kestrel-not-done\"",
     "aggregations": [{"alignmentPeriod": "300s", "perSeriesAligner": "ALIGN_SUM", "crossSeriesReducer": "REDUCE_SUM"}],
     "comparison": "COMPARISON_GT", "thresholdValue": 3, "duration": "0s"}}]}
JSON

echo "Signals and alerts are set. See them at https://console.cloud.google.com/monitoring/alerting?project=$PROJECT"
