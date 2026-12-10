#!/usr/bin/env bash
# Launch: host the API on Cloud Run, wire the Dodo + GitHub webhooks to it, and switch syncline.web.app from the
# preview (sample data) to the real app with live payments. Needs billing (Blaze) on the Firebase project.
# Secrets stay in syncline-backend/.env and are never printed.
set -euo pipefail
cd "$(dirname "$0")/.."
PROJECT=syncline-app-xj5b1 REGION=us-central1 SERVICE=syncline-api
ENV_FILE=syncline-backend/.env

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
OUT=$(syncline-backend/.venv/bin/python scripts/golive_hooks.py "$URL")
echo "$OUT"
if grep -q NEW_DODO_SECRET=1 <<< "$OUT"; then
  SECRET=$(grep '^DODO_WEBHOOK_SECRET=' "$ENV_FILE" | cut -d= -f2-)
  gcloud run services update $SERVICE --project $PROJECT --region $REGION --update-env-vars "DODO_WEBHOOK_SECRET=$SECRET" --quiet > /dev/null
  echo "Dodo signing secret added to the API"
fi

# 4. The website: real app, real data, live checkout.
sed -i '' 's/^VITE_PREVIEW=.*/VITE_PREVIEW=/' syncline-frontend/.env.production
(cd syncline-frontend && npm run deploy)
echo "Live: https://syncline.web.app"
