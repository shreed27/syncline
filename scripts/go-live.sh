#!/usr/bin/env bash
# Launch: host the API on Cloud Run, wire the Dodo + GitHub webhooks to it, and switch syncline.web.app from the
# preview (sample data) to the real app with live payments. Needs billing (Blaze) on the Firebase project.
# Secrets stay in syncline-backend/.env and are never printed.
set -euo pipefail
cd "$(dirname "$0")/.."
PROJECT=syncline-app-xj5b1 REGION=us-central1 SERVICE=syncline-api
ENV_FILE=syncline-backend/.env
# Stop before changing anything when the project can't be billed.
[ "$(gcloud billing projects describe $PROJECT --billing-project $PROJECT --format 'value(billingEnabled)' < /dev/null 2> /dev/null)" = True ] || {
  echo "Billing is off for $PROJECT. Turn it on at https://console.cloud.google.com/billing/linkedaccount?project=$PROJECT and run this again."; exit 1; }

# 1. A GitHub webhook secret, so the hosted API can verify GitHub's events.
if ! grep -q '^GITHUB_WEBHOOK_SECRET=.' "$ENV_FILE"; then
  S=$(syncline-backend/.venv/bin/python -c 'import secrets; print(secrets.token_hex(32))')
  if grep -q '^GITHUB_WEBHOOK_SECRET=' "$ENV_FILE"; then
    sed -i '' "s/^GITHUB_WEBHOOK_SECRET=.*/GITHUB_WEBHOOK_SECRET=$S/" "$ENV_FILE"
  else
    echo "GITHUB_WEBHOOK_SECRET=$S" >> "$ENV_FILE"
  fi
  echo "GitHub webhook secret created"
fi

# 2. Host the API (also schedules the hourly checks and saves the API URL for production builds).
scripts/deploy-api.sh
URL=$(gcloud run services describe $SERVICE --project $PROJECT --region $REGION --format 'value(status.url)')
curl -fsS "$URL/health" > /dev/null && echo "API is up: $URL"

# 3. Webhooks: Dodo (payments, renewals, cancellations) and the GitHub App (merges, PR warnings).
PY=syncline-backend/.venv/bin/python
$PY scripts/golive_hooks.py dodo "$URL"   # saves the signing secret to .env
scripts/deploy-api.sh   # again, now with the signing secret
$PY scripts/golive_hooks.py github "$URL"

# 4. The website: real app, real data, live checkout.
sed -i '' 's/^VITE_PREVIEW=.*/VITE_PREVIEW=/' syncline-frontend/.env.production
(cd syncline-frontend && npm run deploy)
echo "Live: https://syncline.web.app"
