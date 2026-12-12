#!/bin/bash
# Deploy Kestrel to Cloud Run (chapter 25). Run from the repository root:
#   KESTREL_GCP_PROJECT=my-project KESTREL_MODEL=gpt-4o-mini KESTREL_PRICE_IN=0.15 KESTREL_PRICE_OUT=0.60 \
#     bash deploy/up.sh
# The first time, it asks for the model API key on standard input. The key never appears in a command line.
# Run deploy/budget.sh first, and deploy/down.sh when you're done.
. "$(dirname "$0")/lib.sh"

[ -n "${KESTREL_MODEL:-}" ] || die "set KESTREL_MODEL to the model name your provider uses"
# The model's published prices (dollars per million tokens), so the daily spend cap can count (chapter 26)
[ -n "${KESTREL_PRICE_IN:-}" ] && [ -n "${KESTREL_PRICE_OUT:-}" ] \
  || die "set KESTREL_PRICE_IN and KESTREL_PRICE_OUT from your provider's price page (e.g. 0.15 and 0.60)"
require_project

echo "== 1. APIs"
run gcloud services enable run.googleapis.com cloudbuild.googleapis.com secretmanager.googleapis.com \
  firestore.googleapis.com artifactregistry.googleapis.com cloudtrace.googleapis.com \
  monitoring.googleapis.com logging.googleapis.com iam.googleapis.com observability.googleapis.com \
  --project="$PROJECT"

# Traces are kept in a "_Trace" bucket. Spans from Cloud Run don't create it (chapter 27), and
# without it they are dropped, so make sure it exists. gcloud has no stable command for this yet:
# the REST call gets the token on standard input, never in a command line.
TRACE_BUCKETS="https://observability.googleapis.com/v1/projects/$PROJECT/locations/us/buckets"
if [ "${DRY_RUN:-0}" = 1 ]; then
  echo "+ create the _Trace bucket in us, if it's missing"
else
  token="$(gcloud auth print-access-token)"
  if printf 'Authorization: Bearer %s\n' "$token" \
      | curl -s -H @- -H "x-goog-user-project: $PROJECT" "$TRACE_BUCKETS" | grep -q '_Trace'; then
    echo "  (already there: _Trace bucket)"
  else
    echo "+ create the _Trace bucket in us"
    printf 'Authorization: Bearer %s\n' "$token" | curl -s -X POST -H @- -H "x-goog-user-project: $PROJECT" \
      -H 'content-type: application/json' -d '{}' "$TRACE_BUCKETS?bucketId=_Trace" > /dev/null || true
  fi
  unset token
fi

echo "== 2. Secrets (values from standard input, never from arguments)"
create_secret() {  # name, then the value on standard input
  echo "+ gcloud secrets create $1 --data-file=- (value from standard input)"
  if [ "${DRY_RUN:-0}" != 1 ]; then
    gcloud secrets create "$1" --data-file=- --replication-policy=automatic --labels=app=kestrel --project="$PROJECT"
  else
    cat > /dev/null
  fi
}
if ! exists gcloud secrets describe kestrel-openai-key --project="$PROJECT"; then
  if [ "${DRY_RUN:-0}" = 1 ]; then key="(not needed for a dry run)"
  elif [ -t 0 ]; then printf 'Model API key (not shown): ' >&2; IFS= read -rs key || true; echo >&2
  else IFS= read -r key || true; fi  # read fails at a last line with no newline, but still sets key
  [ -n "$key" ] || die "no API key given"
  printf '%s' "$key" | create_secret kestrel-openai-key
  unset key
fi
if ! exists gcloud secrets describe kestrel-session-secret --project="$PROJECT"; then
  # 32 random bytes, made here and sent straight to Secret Manager: nobody ever sees it.
  python3 -c 'import secrets, sys; sys.stdout.write(secrets.token_urlsafe(32))' | create_secret kestrel-session-secret
fi
# Pin each secret to its current version number (Cloud Run's advice): a new version reaches the
# service only through a deploy, so you can see when it changed.
version() {
  if [ "${DRY_RUN:-0}" = 1 ]; then echo N; return; fi  # a dry run on a fresh project has no versions yet
  local v; v="$(gcloud secrets versions describe latest --secret="$1" --project="$PROJECT" --format='value(name)')"; echo "${v##*/}"; }
KEY_VERSION="$(version kestrel-openai-key)"
SESSION_VERSION="$(version kestrel-session-secret)"

echo "== 3. Firestore"
if ! exists gcloud firestore databases describe --database='(default)' --project="$PROJECT"; then
  run gcloud firestore databases create --database='(default)' --location="$REGION" --type=firestore-native --project="$PROJECT"
fi

echo "== 4. The service's own account, allowed only what it needs"
if ! exists gcloud iam service-accounts describe "$RUN_SA" --project="$PROJECT"; then
  run gcloud iam service-accounts create "$RUN_SA_NAME" --display-name="Kestrel on Cloud Run" --project="$PROJECT"
fi
for role in roles/datastore.user roles/cloudtrace.agent roles/logging.logWriter; do
  run gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$RUN_SA" --role="$role" \
    --condition=None --quiet --format=none
done
for secret in $SECRETS; do  # each secret, not every secret in the project
  run gcloud secrets add-iam-policy-binding "$secret" --member="serviceAccount:$RUN_SA" \
    --role=roles/secretmanager.secretAccessor --project="$PROJECT" --quiet --format=none
done

echo "== 5. Build and deploy (Cloud Build makes the image from the Dockerfile)"
VERSION="$(git rev-parse --short HEAD 2>/dev/null || echo dev)"
ENV_VARS="KESTREL_ENV=production,KESTREL_PROVIDER=openai,KESTREL_MODEL=$KESTREL_MODEL,KESTREL_STORE=firestore"
ENV_VARS="$ENV_VARS,KESTREL_EMBEDDER=fastembed,KESTREL_RETRIEVER=rerank,KESTREL_VERSION=$VERSION"
ENV_VARS="$ENV_VARS,KESTREL_PRICE_IN=$KESTREL_PRICE_IN,KESTREL_PRICE_OUT=$KESTREL_PRICE_OUT"
ENV_VARS="$ENV_VARS,KESTREL_DAILY_CAP_USD=${KESTREL_DAILY_CAP_USD:-2}"
ENV_VARS="$ENV_VARS,KESTREL_TRACE=gcp,KESTREL_GCP_PROJECT=$PROJECT"
[ -z "${OPENAI_BASE_URL:-}" ] || ENV_VARS="$ENV_VARS,OPENAI_BASE_URL=$OPENAI_BASE_URL"
run gcloud run deploy "$SERVICE" --source=. --region="$REGION" --project="$PROJECT" \
  --service-account="$RUN_SA" \
  --max-instances=2 --min-instances=0 --concurrency=8 --cpu=1 --memory=2Gi --timeout=60 \
  --set-secrets="OPENAI_API_KEY=kestrel-openai-key:$KEY_VERSION,KESTREL_SESSION_SECRET=kestrel-session-secret:$SESSION_VERSION" \
  --set-env-vars="$ENV_VARS" \
  --labels=app=kestrel --allow-unauthenticated --quiet

[ "${DRY_RUN:-0}" != 1 ] || { echo "DRY RUN: nothing was changed."; exit 0; }
URL="$(gcloud run services describe "$SERVICE" --region="$REGION" --project="$PROJECT" --format='value(status.url)')"
echo "Kestrel is at $URL  (try: curl $URL/health)"
echo "When you're done: KESTREL_GCP_PROJECT=$PROJECT bash deploy/down.sh --yes"
