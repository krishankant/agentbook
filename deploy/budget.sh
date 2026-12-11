#!/bin/bash
# A monthly budget with email alerts at 50%, 90% and 100% (chapter 25). Run it before the first deploy.
#   KESTREL_GCP_PROJECT=my-project KESTREL_BUDGET_USD=10 bash deploy/budget.sh
# A budget ALERTS. It does not stop spending. What limits spending is --max-instances (deploy/up.sh)
# and Kestrel's own spend cap (chapter 26).
. "$(dirname "$0")/lib.sh"
require_project
AMOUNT="${KESTREL_BUDGET_USD:-10}"
case "$AMOUNT" in ''|*[!0-9]*) die "KESTREL_BUDGET_USD must be a whole number of dollars" ;; esac

run gcloud services enable billingbudgets.googleapis.com --project="$PROJECT"
ACCOUNT="$(gcloud billing projects describe "$PROJECT" --format='value(billingAccountName)')"
ACCOUNT="${ACCOUNT#billingAccounts/}"
[ -n "$ACCOUNT" ] || die "project $PROJECT has no billing account"
NAME="kestrel-$PROJECT"
EXISTING="$(gcloud billing budgets list --billing-account="$ACCOUNT" --filter="displayName=$NAME" --format='value(name)' 2>/dev/null || true)"
if [ -n "$EXISTING" ]; then
  echo "budget $NAME already exists"
else
  run gcloud billing budgets create --billing-account="$ACCOUNT" --display-name="$NAME" \
    --budget-amount="${AMOUNT}USD" --filter-projects="projects/$PROJECT" \
    --threshold-rule=percent=0.5 --threshold-rule=percent=0.9 --threshold-rule=percent=1.0
fi
echo "Budget: $AMOUNT USD a month for $PROJECT, emails at 50%, 90% and 100%."
echo "Remember: a budget does not stop spending. It only sends the emails."
