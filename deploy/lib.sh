# Shared by deploy/*.sh (chapter 25). Works in bash 3.2 (macOS) and later.
set -euo pipefail
# Never stop silently: name the line (not the command, which could hold a value).
trap 'echo "deploy: stopped at line $LINENO of $(basename "$0") (exit $?)" >&2' ERR

REGION="${KESTREL_REGION:-us-central1}"
SERVICE=kestrel
RUN_SA_NAME=kestrel-run
SECRETS="kestrel-openai-key kestrel-session-secret"

die() { echo "deploy: $*" >&2; exit 1; }

# Every script acts on exactly one project, named twice: in KESTREL_GCP_PROJECT and in gcloud's
# own setting. If the two disagree, nothing runs. A blank name never means "whatever is current".
require_project() {
  local wanted="${KESTREL_GCP_PROJECT:-}" current
  [ -n "${wanted// /}" ] || die "set KESTREL_GCP_PROJECT to the project id to use"
  current="$(gcloud config get-value project 2>/dev/null || true)"
  [ "$current" = "$wanted" ] || die "gcloud is set to project '$current' but KESTREL_GCP_PROJECT is '$wanted'; run: gcloud config set project $wanted"
  PROJECT="$wanted"
  RUN_SA="$RUN_SA_NAME@$PROJECT.iam.gserviceaccount.com"
}

# Print each command that changes something, then run it, unless DRY_RUN=1.
run() {
  echo "+ $*"
  if [ "${DRY_RUN:-0}" != 1 ]; then "$@"; fi
}

exists() { "$@" > /dev/null 2>&1; }

# The model and its published prices (dollars per million tokens), so the daily spend cap can count.
require_model_settings() {
  [ -n "${KESTREL_MODEL:-}" ] || die "set KESTREL_MODEL to the model name your provider uses"
  [ -n "${KESTREL_PRICE_IN:-}" ] && [ -n "${KESTREL_PRICE_OUT:-}" ] \
    || die "set KESTREL_PRICE_IN and KESTREL_PRICE_OUT from your provider's price page (e.g. 0.15 and 0.60)"
}

# Pin each secret to its current version number (Cloud Run's advice): a new version reaches the
# service only through a deploy, so you can see when it changed.
version() {
  if [ "${DRY_RUN:-0}" = 1 ]; then echo N; return; fi  # a dry run on a fresh project has no versions yet
  local v; v="$(gcloud secrets versions describe latest --secret="$1" --project="$PROJECT" --format='value(name)')"
  echo "${v##*/}"
}

# Build the image from the Dockerfile (Cloud Build) and deploy it, with every guard from chapters
# 25 to 27. Extra arguments are added to the deploy: deploy/release.sh adds --no-traffic and a tag.
deploy_kestrel() {
  local key_version session_version env_vars
  VERSION="$(git rev-parse --short HEAD 2>/dev/null || echo dev)"
  key_version="$(version kestrel-openai-key)"
  session_version="$(version kestrel-session-secret)"
  env_vars="KESTREL_ENV=production,KESTREL_PROVIDER=openai,KESTREL_MODEL=$KESTREL_MODEL,KESTREL_STORE=firestore"
  env_vars="$env_vars,KESTREL_EMBEDDER=fastembed,KESTREL_RETRIEVER=rerank,KESTREL_VERSION=$VERSION"
  env_vars="$env_vars,KESTREL_PRICE_IN=$KESTREL_PRICE_IN,KESTREL_PRICE_OUT=$KESTREL_PRICE_OUT"
  env_vars="$env_vars,KESTREL_DAILY_CAP_USD=${KESTREL_DAILY_CAP_USD:-2}"
  env_vars="$env_vars,KESTREL_TRACE=gcp,KESTREL_GCP_PROJECT=$PROJECT"
  [ -z "${OPENAI_BASE_URL:-}" ] || env_vars="$env_vars,OPENAI_BASE_URL=$OPENAI_BASE_URL"
  # Chapter 29: only release.sh gameday sets this (never read from your shell), and the app refuses it
  # unless the revision's name says gameday.
  [ -z "${GAMEDAY_FAULT:-}" ] || env_vars="$env_vars,KESTREL_FAULT=$GAMEDAY_FAULT"
  run gcloud run deploy "$SERVICE" --source=. --region="$REGION" --project="$PROJECT" \
    --service-account="$RUN_SA" \
    --max-instances=2 --min-instances=0 --concurrency=8 --cpu=1 --memory=2Gi --timeout=60 \
    --set-secrets="OPENAI_API_KEY=kestrel-openai-key:$key_version,KESTREL_SESSION_SECRET=kestrel-session-secret:$session_version" \
    --set-env-vars="$env_vars" \
    --labels=app=kestrel --allow-unauthenticated --quiet "$@"
}
