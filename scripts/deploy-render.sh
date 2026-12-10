#!/usr/bin/env bash
# Launch on Render's free plan: push the API to a private GitHub repo, create the Render web service from it, wire the
# Dodo + GitHub webhooks, schedule hourly checks with GitHub Actions, and switch syncline.web.app to the real app with
# live payments. Secrets come from syncline-backend/.env and are never printed.
#
# Before the first run:
#   1. render login                       (once, in your own terminal)
#   2. Firebase key at ~/.syncline-secrets/firebase-sa.json
#      (Firebase console → Project settings → Service accounts → Generate new private key)
# Re-running pushes new code and redeploys.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=syncline-backend/.venv/bin/python
ENV_FILE=syncline-backend/.env
SA=${FIREBASE_SA:-$HOME/.syncline-secrets/firebase-sa.json}
PEM=syncline-backend/github-app.pem
NAME=${RENDER_SERVICE:-syncline-api-sx27}
GH_USER=$(gh api user -q .login)
REPO="$GH_USER/syncline-api"

# ---- Preflight ----
[ -f "$SA" ] || { echo "Missing the Firebase key at $SA (Firebase console → Project settings → Service accounts → Generate new private key)."; exit 1; }
[ -f "$PEM" ] || { echo "Missing $PEM (the GitHub App private key)."; exit 1; }
render whoami -o text > /dev/null 2>&1 || { echo "Sign in to Render first: render login"; exit 1; }

# ---- Secrets the hosted API needs that local dev didn't ----
for KEY in GITHUB_WEBHOOK_SECRET CRON_SECRET; do
  if ! grep -q "^$KEY=." "$ENV_FILE"; then
    "$PY" - "$ENV_FILE" "$KEY" <<'PY'
import re, secrets, sys
path, key = sys.argv[1], sys.argv[2]
text = open(path).read()
line = f"{key}={secrets.token_hex(32)}"
text = re.sub(rf"^{key}=.*$", line, text, flags=re.M) if re.search(rf"^{key}=", text, flags=re.M) else text.rstrip("\n") + "\n" + line + "\n"
open(path, "w").write(text)
PY
    echo "Created $KEY"
  fi
done

# ---- Code: a private repo with just the API ----
STAGE=.deploy/syncline-api
mkdir -p "$STAGE"
[ -d "$STAGE/.git" ] || git -C "$STAGE" init -q -b main
rsync -a --delete --exclude __pycache__ syncline-backend/app/ "$STAGE/app/"
cp syncline-backend/requirements.txt syncline-backend/Dockerfile syncline-backend/.dockerignore "$STAGE/"
cp syncline-frontend/shared/plans.json "$STAGE/plans.json"
printf '.env\n*.pem\nservice-account*.json\n__pycache__/\n.venv/\n' > "$STAGE/.gitignore"
mkdir -p "$STAGE/.github/workflows"
cat > "$STAGE/.github/workflows/hourly.yml" <<'YML'
# Hourly drift checks, PR sync and monthly reports. Free Render services sleep when idle, so the API can't run its own timer.
name: hourly
on:
  schedule: [{ cron: "5 * * * *" }]
  workflow_dispatch:
jobs:
  tick:
    runs-on: ubuntu-latest
    steps:
      - run: curl -fsS -m 120 --retry 4 --retry-delay 30 --retry-all-errors -X POST -H "X-Cron-Secret: $CRON_SECRET" "$API/cron/hourly"
        env:
          CRON_SECRET: ${{ secrets.CRON_SECRET }}
          API: ${{ secrets.SYNCLINE_API_URL }}
YML
git -C "$STAGE" add -A
git -C "$STAGE" -c user.name="$GH_USER" -c user.email="$GH_USER@users.noreply.github.com" commit -qm "Deploy $(date -u +%Y-%m-%dT%H:%MZ)" || true
gh repo view "$REPO" > /dev/null 2>&1 || gh repo create "$REPO" --private --description "Syncline API" > /dev/null
git -C "$STAGE" -c credential.helper='!gh auth git-credential' push -q "https://github.com/$REPO.git" main
echo "Code pushed to github.com/$REPO (private)"

# ---- Render service ----
URL="https://$NAME.onrender.com"
ID=$(render services -o json 2>/dev/null | "$PY" -c "import json,sys; d=json.load(sys.stdin); print(next((s.get('service',s).get('id') for s in d if s.get('service',s).get('name')=='$NAME'), ''))" || true)
if [ -z "$ID" ]; then
  "$PY" scripts/golive_hooks.py dodo "$URL"   # the signing secret must exist before the service does
  ARGS=()
  while IFS= read -r -d '' a; do ARGS+=(--env-var "$a"); done < <("$PY" - "$ENV_FILE" <<'PY'
import sys
from dotenv import dotenv_values
v = {k: (x or "") for k, x in dotenv_values(sys.argv[1]).items()}
for k in ("GOOGLE_APPLICATION_CREDENTIALS", "PLANS_PATH", "ANTHROPIC_API_KEY", "GITHUB_APP_PRIVATE_KEY", "ENABLE_SCHEDULER", "APP_URL", "CORS_ORIGINS"):
    v.pop(k, None)
v.update(APP_URL="https://syncline.web.app/app", CORS_ORIGINS="https://syncline-app-xj5b1.web.app,http://localhost:5173",
         GOOGLE_APPLICATION_CREDENTIALS="/etc/secrets/firebase.json", GITHUB_APP_PRIVATE_KEY="/etc/secrets/github-app.pem",
         ENABLE_SCHEDULER="0", PLANS_PATH="/srv/plans.json")
sys.stdout.write("".join(f"{k}={x}\0" for k, x in v.items() if x))
PY
)
  OUT=$(render services create --name "$NAME" --type web_service --repo "https://github.com/$REPO" --branch main \
    --runtime docker --plan free --region oregon --health-check-path /health \
    "${ARGS[@]}" --secret-file "firebase.json:$SA" --secret-file "github-app.pem:$PEM" --confirm -o json)
  ID=$("$PY" -c "import json,sys; d=json.loads(sys.argv[1]); print(d.get('service',d).get('id',''))" "$OUT")
  REAL=$("$PY" -c "import json,sys; d=json.loads(sys.argv[1]); s=d.get('service',d); print((s.get('serviceDetails') or {}).get('url',''))" "$OUT")
  echo "Render service created: $ID"
  if [ -n "$REAL" ] && [ "$REAL" != "$URL" ]; then URL=$REAL; "$PY" scripts/golive_hooks.py dodo "$URL"; fi
else
  render deploys create "$ID" --confirm -o text > /dev/null
  echo "Redeploying $ID (env vars are only set on first create; change them in the Render dashboard)"
fi

# ---- Hourly checks ----
printf '%s' "$URL" | gh secret set SYNCLINE_API_URL --repo "$REPO" > /dev/null
grep '^CRON_SECRET=' "$ENV_FILE" | cut -d= -f2- | tr -d '\n' | gh secret set CRON_SECRET --repo "$REPO" > /dev/null
echo "Hourly checks scheduled (GitHub Actions on $REPO)"

# ---- Wait for the API ----
echo "Waiting for $URL to come up (the first Docker build takes a few minutes)…"
for _ in $(seq 1 90); do
  if curl -fsS -m 20 "$URL/health" > /dev/null 2>&1; then UP=1; break; fi
  sleep 10
done
[ "${UP:-}" = 1 ] || { echo "The API didn't come up. Check: render logs -r $ID"; exit 1; }
echo "API is up: $URL"

# ---- GitHub App webhook ----
"$PY" scripts/golive_hooks.py github "$URL"

# ---- Website: real app, live checkout ----
echo "VITE_API_URL=$URL" > syncline-frontend/.env.production.local
sed -i '' 's/^VITE_PREVIEW=.*/VITE_PREVIEW=/' syncline-frontend/.env.production
(cd syncline-frontend && npm run deploy > /dev/null)
echo "Live: https://syncline.web.app"
