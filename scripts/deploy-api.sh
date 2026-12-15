#!/usr/bin/env bash
# Deploys the API to Cloud Run and points the hourly check, the dashboard and the GitHub/Dodo webhooks at it.
# Needs billing on the Firebase project (Blaze). Secrets come from syncline-backend/.env and are never printed.
set -euo pipefail
cd "$(dirname "$0")/.."
PROJECT=syncline-app-xj5b1 REGION=us-central1 SERVICE=syncline-api
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com cloudscheduler.googleapis.com --project $PROJECT

STAGE=$(mktemp -d); trap 'rm -rf "$STAGE"' EXIT
cp -R syncline-backend/{app,requirements.txt,Dockerfile,.dockerignore} "$STAGE/"
cp syncline-frontend/shared/plans.json "$STAGE/plans.json"

# Env for the service: everything in .env except local-only values; the GitHub key file is inlined.
syncline-backend/.venv/bin/python - "$STAGE/env.yaml" <<'PY'
import json, pathlib, sys
from dotenv import dotenv_values
v = {k: (x or "") for k, x in dotenv_values("syncline-backend/.env").items()}
for k in ("GOOGLE_APPLICATION_CREDENTIALS", "PLANS_PATH"): v.pop(k, None)
key = v.get("GITHUB_APP_PRIVATE_KEY", "")
if key and not key.startswith("-----"): v["GITHUB_APP_PRIVATE_KEY"] = pathlib.Path(key).expanduser().read_text()
if not v.get("CRON_SECRET"):
    import secrets; v["CRON_SECRET"] = secrets.token_urlsafe(32)
v.update(APP_URL="https://syncline.web.app/app", CORS_ORIGINS="http://localhost:5173", ENABLE_SCHEDULER="0")
pathlib.Path(sys.argv[1]).write_text("\n".join(f"{k}: {json.dumps(x)}" for k, x in v.items() if x) + "\n")
PY

# One instance, always on, with CPU between requests: checks run in the background from a queue, and rate limits are kept in memory.
gcloud run deploy $SERVICE --source "$STAGE" --project $PROJECT --region $REGION \
  --allow-unauthenticated --env-vars-file "$STAGE/env.yaml" --memory 2Gi --timeout 900 --min-instances 1 --max-instances 1 --no-cpu-throttling --quiet
URL=$(gcloud run services describe $SERVICE --project $PROJECT --region $REGION --format 'value(status.url)')
echo "API: $URL"

# Hourly drift checks
CRON=$(grep '^CRON_SECRET:' "$STAGE/env.yaml" | cut -d' ' -f2- | tr -d '"')
gcloud scheduler jobs delete syncline-hourly --location $REGION --project $PROJECT --quiet >/dev/null 2>&1 || true
gcloud scheduler jobs create http syncline-hourly --location $REGION --project $PROJECT \
  --schedule "0 * * * *" --uri "$URL/cron/hourly" --http-method POST --headers "X-Cron-Secret=$CRON" --quiet >/dev/null
echo "Hourly checks scheduled"

# Dashboard talks to the hosted API
# Production builds talk to the hosted API (.env.production.local wins over .env.local, which stays on localhost for dev)
echo "VITE_API_URL=$URL" > syncline-frontend/.env.production.local
echo "API URL saved for production builds"
