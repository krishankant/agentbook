#!/bin/bash
# Let GitHub Actions deploy Kestrel without a key file (chapter 28): Workload Identity Federation.
#   KESTREL_GCP_PROJECT=my-project bash deploy/wif.sh
#   KESTREL_GITHUB_REPO=you/agentbook ...   for a fork (default krishankant/agentbook)
# GitHub gives each workflow run a short-lived signed token saying which repository and branch it
# came from. Google accepts it only when the repository AND the branch match, and then lets the run
# act as one service account, kestrel-deployer, for that run only. Nothing secret is stored anywhere.
. "$(dirname "$0")/lib.sh"
require_project

REPO="${KESTREL_GITHUB_REPO:-krishankant/agentbook}"
POOL=kestrel-github
PROVIDER=github
DEPLOYER="kestrel-deployer@$PROJECT.iam.gserviceaccount.com"
NUMBER="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"

run gcloud services enable iamcredentials.googleapis.com sts.googleapis.com --project="$PROJECT"

if ! exists gcloud iam workload-identity-pools describe "$POOL" --location=global --project="$PROJECT"; then
  run gcloud iam workload-identity-pools create "$POOL" --location=global --project="$PROJECT" \
    --display-name="GitHub Actions (Kestrel)"
fi
if ! exists gcloud iam workload-identity-pools providers describe "$PROVIDER" --workload-identity-pool="$POOL" \
    --location=global --project="$PROJECT"; then
  # The condition is the lock: a token from any other repository or branch is refused.
  run gcloud iam workload-identity-pools providers create-oidc "$PROVIDER" --workload-identity-pool="$POOL" \
    --location=global --project="$PROJECT" --issuer-uri=https://token.actions.githubusercontent.com \
    --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
    --attribute-condition="assertion.repository=='$REPO' && assertion.ref=='refs/heads/main'"
fi

if ! exists gcloud iam service-accounts describe "$DEPLOYER" --project="$PROJECT"; then
  run gcloud iam service-accounts create kestrel-deployer --project="$PROJECT" \
    --display-name="Deploys Kestrel from GitHub Actions"
fi
# What a deploy from source and a traffic change need, and no more.
for role in roles/run.admin roles/run.sourceDeveloper roles/cloudbuild.builds.editor \
    roles/serviceusage.serviceUsageConsumer roles/secretmanager.viewer; do
  run gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$DEPLOYER" --role="$role" \
    --condition=None --quiet --format=none
done
# It may start Kestrel as kestrel-run, and nothing else.
run gcloud iam service-accounts add-iam-policy-binding "$RUN_SA" --project="$PROJECT" \
  --member="serviceAccount:$DEPLOYER" --role=roles/iam.serviceAccountUser --quiet --format=none
# Only workflow runs from this repository may act as the deployer.
run gcloud iam service-accounts add-iam-policy-binding "$DEPLOYER" --project="$PROJECT" \
  --role=roles/iam.workloadIdentityUser --quiet --format=none \
  --member="principalSet://iam.googleapis.com/projects/$NUMBER/locations/global/workloadIdentityPools/$POOL/attribute.repository/$REPO"

echo "Set these as repository variables in GitHub (Settings > Secrets and variables > Actions > Variables):"
echo "  GCP_PROJECT=$PROJECT"
echo "  GCP_WIF_PROVIDER=projects/$NUMBER/locations/global/workloadIdentityPools/$POOL/providers/$PROVIDER"
echo "  GCP_DEPLOYER=$DEPLOYER"
echo "and DEPLOY_ENABLED=true only when you want every push to main to release."
