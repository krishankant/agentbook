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
