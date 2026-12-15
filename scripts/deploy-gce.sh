#!/usr/bin/env bash
# Host the Syncline API on a Google Cloud e2-micro server (free tier) and launch syncline.web.app with live payments.
#
# The server is always on: the API's own scheduler runs the hourly checks, and background checks are never cut short.
# HTTPS comes from Caddy with a Let's Encrypt certificate for <ip>.sslip.io (no domain needed).
# Firebase access uses the server's own Google identity, so no key file is needed. Other secrets come from
# syncline-backend/.env, are copied to the server with owner-only permissions, and are never printed.
#
# The free e2-micro has 1 GB of memory: enough for small repos. For large ones: GCE_MACHINE=e2-medium (about $25 a month).
# Needs billing (Blaze) on the Firebase project. Re-running ships the current code and restarts the API.
set -euo pipefail
cd "$(dirname "$0")/.."
PROJECT=syncline-app-xj5b1 REGION=us-central1 ZONE=us-central1-a VM=syncline-api
PY=syncline-backend/.venv/bin/python
ENV_FILE=syncline-backend/.env
PEM=syncline-backend/github-app.pem
G="gcloud --project $PROJECT --quiet"
# Stop before changing anything when the project can't be billed.
[ "$(gcloud billing projects describe $PROJECT --billing-project $PROJECT --format 'value(billingEnabled)' < /dev/null 2> /dev/null)" = True ] || {
  echo "Billing is off for $PROJECT. Turn it on at https://console.cloud.google.com/billing/linkedaccount?project=$PROJECT and run this again."; exit 1; }

[ -f "$PEM" ] || { echo "Missing $PEM (the GitHub App private key)."; exit 1; }

# ---- Secrets the hosted API needs that local dev didn't ----
for KEY in GITHUB_WEBHOOK_SECRET CRON_SECRET; do
  grep -q "^$KEY=." "$ENV_FILE" || "$PY" - "$ENV_FILE" "$KEY" <<'PY'
import re, secrets, sys
path, key = sys.argv[1], sys.argv[2]
text = open(path).read()
line = f"{key}={secrets.token_hex(32)}"
text = re.sub(rf"^{key}=.*$", line, text, flags=re.M) if re.search(rf"^{key}=", text, flags=re.M) else text.rstrip("\n") + "\n" + line + "\n"
open(path, "w").write(text)
print("Created", key)
PY
done

# ---- Infrastructure (only created once) ----
$G services enable compute.googleapis.com > /dev/null
$G compute addresses describe $VM-ip --region $REGION > /dev/null 2>&1 || $G compute addresses create $VM-ip --region $REGION > /dev/null
IP=$($G compute addresses describe $VM-ip --region $REGION --format 'value(address)')
HOST="${IP//./-}.sslip.io"
URL="https://$HOST"
$G compute firewall-rules describe $VM-web > /dev/null 2>&1 || \
  $G compute firewall-rules create $VM-web --allow tcp:80,tcp:443 --target-tags $VM-web > /dev/null
if ! $G compute instances describe $VM --zone $ZONE > /dev/null 2>&1; then
  $G compute instances create $VM --zone $ZONE --machine-type "${GCE_MACHINE:-e2-micro}" \
    --image-family debian-12 --image-project debian-cloud --boot-disk-size 30GB --boot-disk-type pd-standard \
    --address "$IP" --tags $VM-web --scopes cloud-platform > /dev/null
  SA=$($G compute instances describe $VM --zone $ZONE --format 'value(serviceAccounts[0].email)')
  $G projects add-iam-policy-binding $PROJECT --member "serviceAccount:$SA" --role roles/datastore.user --condition None > /dev/null
  echo "Server created at $IP"
  sleep 30  # let it boot before the first SSH
fi
echo "API address: $URL"

# ---- Dodo webhook (its signing secret has to be in the env file we upload) ----
"$PY" scripts/golive_hooks.py dodo "$URL"

# ---- Bundle: code, the server's env file, the GitHub App key ----
STAGE=$(mktemp -d); trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/src/syncline-backend" "$STAGE/src/syncline-frontend/shared"
rsync -a --exclude __pycache__ syncline-backend/app syncline-backend/requirements.txt "$STAGE/src/syncline-backend/"
cp syncline-frontend/shared/plans.json "$STAGE/src/syncline-frontend/shared/"
cp Dockerfile .dockerignore "$STAGE/src/"
"$PY" - "$ENV_FILE" "$STAGE/server.env" <<'PY'
import sys
from dotenv import dotenv_values
v = {k: (x or "") for k, x in dotenv_values(sys.argv[1]).items()}
for k in ("GOOGLE_APPLICATION_CREDENTIALS", "PLANS_PATH", "ANTHROPIC_API_KEY", "GITHUB_APP_PRIVATE_KEY", "ENABLE_SCHEDULER", "APP_URL", "CORS_ORIGINS"):
    v.pop(k, None)
v.update(APP_URL="https://syncline.web.app/app", CORS_ORIGINS="https://syncline-app-xj5b1.web.app,http://localhost:5173",
         GITHUB_APP_PRIVATE_KEY="/srv/secrets/github-app.pem", ENABLE_SCHEDULER="1", PLANS_PATH="/srv/plans.json")
bad = [k for k, x in v.items() if "\n" in x]
if bad:
    sys.exit(f"These .env values span several lines, which the server's env file can't hold: {bad}")
open(sys.argv[2], "w").write("".join(f"{k}={x}\n" for k, x in v.items() if x))
PY
cp "$PEM" "$STAGE/github-app.pem"
cat > "$STAGE/setup.sh" <<SH
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
if ! command -v docker > /dev/null || ! command -v caddy > /dev/null; then
  sudo apt-get update -qq && sudo apt-get install -y -qq docker.io caddy > /dev/null
fi
if [ ! -f /swapfile ]; then  # 1 GB of RAM is tight for pip; swap keeps builds from failing
  sudo fallocate -l 1G /swapfile && sudo chmod 600 /swapfile && sudo mkswap -q /swapfile && sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab > /dev/null
fi
sudo mkdir -p /srv/syncline/secrets
sudo rm -rf /srv/syncline/src && sudo mkdir -p /srv/syncline/src
sudo tar -xzf /tmp/syncline-src.tgz -C /srv/syncline/src
sudo install -m 600 /tmp/server.env /srv/syncline/.env
sudo install -m 600 /tmp/github-app.pem /srv/syncline/secrets/github-app.pem
rm -f /tmp/server.env /tmp/github-app.pem /tmp/syncline-src.tgz
sudo docker build -q -t syncline-api /srv/syncline/src > /dev/null
sudo docker rm -f syncline-api > /dev/null 2>&1 || true
sudo docker run -d --name syncline-api --restart unless-stopped --env-file /srv/syncline/.env \
  -v /srv/syncline/secrets:/srv/secrets:ro -p 127.0.0.1:8000:8080 syncline-api > /dev/null
printf '%s {\n  reverse_proxy 127.0.0.1:8000\n}\n' "$HOST" | sudo tee /etc/caddy/Caddyfile > /dev/null
sudo systemctl enable -q caddy && sudo systemctl reload-or-restart caddy
sudo docker image prune -f > /dev/null
echo "API container running"
SH
tar -czf "$STAGE/syncline-src.tgz" -C "$STAGE/src" .
$G compute scp --zone $ZONE "$STAGE/syncline-src.tgz" "$STAGE/server.env" "$STAGE/github-app.pem" "$STAGE/setup.sh" "$VM:/tmp/"
$G compute ssh $VM --zone $ZONE --command "bash /tmp/setup.sh && rm -f /tmp/setup.sh"

# ---- Wait for HTTPS (the first certificate takes a minute) ----
for _ in $(seq 1 40); do
  curl -fsS -m 15 "$URL/health" > /dev/null 2>&1 && { UP=1; break; }
  sleep 8
done
[ "${UP:-}" = 1 ] || { echo "The API didn't answer on $URL. Logs: gcloud compute ssh $VM --zone $ZONE --command 'sudo docker logs --tail 50 syncline-api'"; exit 1; }
echo "API is up: $URL"

# ---- GitHub App webhook ----
"$PY" scripts/golive_hooks.py github "$URL"

# ---- Website: real app, live checkout ----
echo "VITE_API_URL=$URL" > syncline-frontend/.env.production.local
sed -i '' 's/^VITE_PREVIEW=.*/VITE_PREVIEW=/' syncline-frontend/.env.production
(cd syncline-frontend && npm run deploy > /dev/null)
echo "Live: https://syncline.web.app"
