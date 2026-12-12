#!/bin/bash
# Delete everything deploy/up.sh and deploy/alerts.sh made (chapters 25, 27), and nothing else.
#   KESTREL_GCP_PROJECT=my-project bash deploy/down.sh --dry-run --yes   # show what would be deleted
#   KESTREL_GCP_PROJECT=my-project bash deploy/down.sh --yes             # delete it
# Firestore data (conversations, returns) is kept unless you add --delete-data.
. "$(dirname "$0")/lib.sh"

YES=0; DELETE_DATA=0
for arg in "$@"; do
  case "$arg" in
    --yes) YES=1 ;;
    --dry-run) DRY_RUN=1 ;;
    --delete-data) DELETE_DATA=1 ;;
    *) die "unknown option $arg (use --dry-run, --yes, --delete-data)" ;;
  esac
done
[ "$YES" = 1 ] || die "this deletes Kestrel's cloud resources; add --yes to go ahead (or --dry-run --yes to just list them)"
require_project
[ "${DRY_RUN:-0}" = 1 ] && echo "DRY RUN: nothing will be deleted. Project: $PROJECT, region: $REGION"

gone() { echo "  (already gone: $1)"; }

if exists gcloud run services describe "$SERVICE" --region="$REGION" --project="$PROJECT"; then
  run gcloud run services delete "$SERVICE" --region="$REGION" --project="$PROJECT" --quiet
else gone "service $SERVICE"; fi

for secret in $SECRETS; do
  if exists gcloud secrets describe "$secret" --project="$PROJECT"; then
    run gcloud secrets delete "$secret" --project="$PROJECT" --quiet
  else gone "secret $secret"; fi
done

if exists gcloud iam service-accounts describe "$RUN_SA" --project="$PROJECT"; then
  for role in roles/datastore.user roles/cloudtrace.agent roles/logging.logWriter; do
    run gcloud projects remove-iam-policy-binding "$PROJECT" --member="serviceAccount:$RUN_SA" --role="$role" \
      --condition=None --quiet --format=none || true
  done
  run gcloud iam service-accounts delete "$RUN_SA" --project="$PROJECT" --quiet
else gone "service account $RUN_SA"; fi

# Chapter 28's keyless deploy identity (deploy/wif.sh), if it was ever created: the deployer can change
# the service, so it must not outlive it (final review).
DEPLOYER="kestrel-deployer@$PROJECT.iam.gserviceaccount.com"
if exists gcloud iam service-accounts describe "$DEPLOYER" --project="$PROJECT"; then
  for role in roles/run.admin roles/run.sourceDeveloper roles/cloudbuild.builds.editor \
      roles/serviceusage.serviceUsageConsumer roles/secretmanager.viewer; do
    run gcloud projects remove-iam-policy-binding "$PROJECT" --member="serviceAccount:$DEPLOYER" --role="$role" \
      --condition=None --quiet --format=none || true
  done
  run gcloud iam service-accounts delete "$DEPLOYER" --project="$PROJECT" --quiet
else gone "service account $DEPLOYER"; fi
if exists gcloud iam workload-identity-pools describe kestrel-github --location=global --project="$PROJECT"; then
  run gcloud iam workload-identity-pools providers delete github --workload-identity-pool=kestrel-github \
    --location=global --project="$PROJECT" --quiet
  run gcloud iam workload-identity-pools delete kestrel-github --location=global --project="$PROJECT" --quiet
else gone "workload identity pool kestrel-github"; fi

# The images Cloud Build made for this service (the repository is shared with other source deploys)
if exists gcloud artifacts packages describe "$SERVICE" --repository=cloud-run-source-deploy --location="$REGION" --project="$PROJECT"; then
  run gcloud artifacts packages delete "$SERVICE" --repository=cloud-run-source-deploy --location="$REGION" \
    --project="$PROJECT" --quiet
else gone "images of $SERVICE"; fi

# Chapter 27's signals and alerts (deploy/alerts.sh)
# The alerts first: Google won't delete a metric an alert still uses (the first real teardown, chapter 30).
for policy in $(gcloud monitoring policies list --filter='userLabels.app="kestrel"' --format='value(name)' \
    --project="$PROJECT" 2>/dev/null || true); do
  run gcloud monitoring policies delete "$policy" --project="$PROJECT" --quiet
done
for channel in $(gcloud beta monitoring channels list --filter='displayName="kestrel-email"' --format='value(name)' \
    --project="$PROJECT" 2>/dev/null || true); do
  run gcloud beta monitoring channels delete "$channel" --project="$PROJECT" --quiet
done
for metric in kestrel-not-done kestrel-guard-actions kestrel-spend-warning kestrel-cost; do
  if exists gcloud logging metrics describe "$metric" --project="$PROJECT"; then
    run gcloud logging metrics delete "$metric" --project="$PROJECT" --quiet
  else gone "log metric $metric"; fi
done

if [ "$DELETE_DATA" = 1 ]; then
  echo "Deleting the (default) Firestore database: every collection in it, Kestrel's and any other."
  run gcloud firestore databases delete --database='(default)' --project="$PROJECT" --quiet
else
  echo "Kept: the Firestore database (conversations, returns). Add --delete-data to delete it."
fi

echo "Not deleted here: the _Trace bucket (traces expire after 30 days; it goes when the project is deleted)."
echo "Not deleted here: the budget (it costs nothing). To remove it:"
echo "  gcloud billing budgets list --billing-account=\$(gcloud billing projects describe $PROJECT --format='value(billingAccountName)' | cut -d/ -f2)"
echo "  gcloud billing budgets delete BUDGET_ID --billing-account=..."
echo "Also left: the source uploads in gs://${PROJECT}_cloudbuild (small; delete the bucket if you want)."
