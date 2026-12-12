#!/bin/bash
# Deploy Kestrel to Cloud Run (chapter 25). Run from the repository root:
#   KESTREL_GCP_PROJECT=my-project KESTREL_MODEL=gpt-4o-mini KESTREL_PRICE_IN=0.15 KESTREL_PRICE_OUT=0.60 \
#     bash deploy/up.sh
# The first time, it asks for the model API key on standard input. The key never appears in a command line.
# Run deploy/budget.sh first, and deploy/down.sh when you're done.
. "$(dirname "$0")/lib.sh"

require_model_settings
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
deploy_kestrel  # in lib.sh: shared with deploy/release.sh, so both deploy with the same guards

[ "${DRY_RUN:-0}" != 1 ] || { echo "DRY RUN: nothing was changed."; exit 0; }
URL="$(gcloud run services describe "$SERVICE" --region="$REGION" --project="$PROJECT" --format='value(status.url)')"
echo "Kestrel is at $URL  (try: curl $URL/health)"
echo "When you're done: KESTREL_GCP_PROJECT=$PROJECT bash deploy/down.sh --yes"
