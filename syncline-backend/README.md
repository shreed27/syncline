# Syncline API

FastAPI + Firebase Admin + Dodo Payments. The dashboard reads Firestore directly; every write goes through this API.

## Run it

```bash
gcloud auth application-default login                        # once: lets the API use Firestore
gcloud auth application-default set-quota-project syncline-app-xj5b1
cp .env.example .env                                          # then fill in the Dodo values
.venv/bin/uvicorn app.main:app --reload --port 8000
```

First time only: `/opt/homebrew/bin/python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt`

## Sign-up flow

1. Landing page "Start with Team" → `APP_URL/?plan=team`
2. Google sign-in → `POST /api/bootstrap` creates the user and workspace
3. The dashboard calls `POST /api/startCheckout` → Dodo checkout page
4. Dodo sends the buyer back to `APP_URL/?checkout=done&subscription_id=…` → `POST /api/confirmCheckout` reads the subscription from Dodo and switches the plan on
5. `POST /webhooks/dodo` keeps the plan in step after that: renewals, failed payments, cancellations

## Dodo Payments setup (test mode first)

1. **Developer → API keys**: create a test key → `DODO_API_KEY`
2. **Products**: create three *subscription* products billed every 3 months: Starter $49, Team $149, Business $499. Put their ids (`pdt_…`) in `DODO_PRODUCT_STARTER/TEAM/BUSINESS`
3. **Discounts** (launch price): flat $30, $90 and $300 off, limited to 1 subscription cycle, each restricted to its product. Put the codes in `DODO_LAUNCH_CODE_*`
4. **Developer → Webhooks**: add `https://<your-api>/webhooks/dodo` with the subscription events; copy the signing secret → `DODO_WEBHOOK_SECRET`. Locally, Dodo can't reach `localhost`, but step 4 of the flow above confirms the payment without it

## GitHub App setup

github.com/settings/apps/new (or your org's settings → Developer settings → GitHub Apps):

- **Callback URL** and **Setup URL**: `APP_URL` with a trailing slash (`https://syncline.web.app/app/` in production, `http://localhost:5173/app/` locally). Tick **Request user authorization (OAuth) during installation**.
- **Webhook URL**: `https://<your-api>/webhooks/github`, with a secret → `GITHUB_WEBHOOK_SECRET`. Locally, use a tunnel (e.g. `cloudflared tunnel --url http://localhost:8000`) or leave webhooks off: merge checks and PR-merged updates need them, the daily check and Run now don't.
- **Repository permissions**: Contents: Read and write · Pull requests: Read and write · Metadata: Read.
- **Subscribe to events**: Push, Pull request.
- After creating it: App ID → `GITHUB_APP_ID`, Client ID/secret → `GITHUB_CLIENT_ID/SECRET`, generate a private key → `GITHUB_APP_PRIVATE_KEY` (path to the .pem).
- Its URL name (github.com/apps/**<slug>**) → `VITE_GITHUB_APP_SLUG` in the dashboard's `.env.local`.

## How a drift check works

For each watched repo: diff since the last checked commit (the last 14 days on the first check, lockfiles and build output skipped) → Claude picks up to 10 docs pages the change could affect → Claude compares the diff with those pages and returns flags → a flag is kept only if its quoted `before` text appears on the page exactly, and isn't already open. Then: health score, Slack/email digest, automatic tickets (per plan and settings).

Runs: daily at each workspace's hour (built-in scheduler or `/cron/hourly`), on every push to a watched repo's default branch (Team and up), and from Run now.

## Slack slash command

Each customer makes a Slack app with a slash command whose request URL is `<API>/ask?key=<workspace key>`, and pastes the app's **signing secret** in Settings → Ask from anywhere. The key picks the workspace; every request must also carry a valid Slack signature (`X-Slack-Signature`, timestamp within 5 minutes) or it's refused.

## Endpoints

| | |
|---|---|
| `POST /api/bootstrap` | first sign-in: user + workspace |
| `POST /api/startCheckout` | `{workspaceId, plan}` → `{checkoutUrl}` |
| `POST /api/confirmCheckout` | `{workspaceId, subscriptionId}` |
| `POST /api/changePlan` | upgrade now (difference for the rest of the period, same renewal date) or downgrade at renewal |
| `POST /api/cancelPlan` | cancels at the end of the paid period |
| `POST /webhooks/dodo` | Standard Webhooks signature checked |
| `POST /api/linkGithub`, `listRepos`, `saveSetup` | GitHub connection and repo choice |
| `POST /api/runNow`, `openPr`, `agentTest`, `setFlagStatus`, `ticketForFlag`, `setRepoOwner` | checks and flags |
| `POST /api/saveSettings`, `integrationStatus`, `createAskKey`, `inviteMember` | settings, Slack, Linear, Jira, members |
| `POST /api/sendMonthlyReport` | this month's health report so far, sent now (scheduled ones go out on the 1st) |
| `POST /webhooks/github` | push → merge check; fix PR merged/closed → flag status |
| `POST /ask` | MCP server (Bearer key) and Slack slash command (`?key=`) |
| `POST /cron/hourly` | daily checks for hosts without a long-running process |
| `GET /health` | |

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest                 # everything (about 45s)
.venv/bin/python -m pytest -m "not live"   # unit tests only: offline, no credentials
```

The `live` tests run on a throwaway workspace in the real Firestore project and read from the GitHub installation in
`.env` (set `SYNCLINE_TEST_INSTALLATION`, `SYNCLINE_TEST_REPO` and friends to point them elsewhere). They never write to
GitHub, since every branch, commit, PR and comment is recorded instead of sent, and the AI is stubbed, so they cost nothing.
The workspace is deleted afterwards.

## Accuracy eval

`evals/` measures how well a check finds docs that a code change made wrong, on 16 labelled cases (10 changes that
break docs, 12 breakages in all, and 6 that break nothing):

    .venv/bin/python -m evals.run            # about 52 AI calls on ANTHROPIC_MODEL
    .venv/bin/python -m evals.run --no-agent # about 32

It reports recall (breakages caught), precision (flags that were right), false alarms on harmless changes, whether
the right page was picked, whether each fix is correct and applies cleanly in a PR, and how often a coding agent
completes a task from the docs before and after Syncline's fixes. Each run is saved in `evals/results/` and appended
to `evals/history.csv`, so a prompt or model change can be compared with the last run. Add a case to `evals/cases.py`
for every miss or false alarm a customer reports.

Two more sets:

- `python -m evals.run --set generated`: 102 cases from templates, 17 kinds of change in 6 languages, scored by kind and
  by language. They show what works where; they aren't a sample of real docs.
- `python -m evals.real_repos run`: audits public projects at fixed commits and writes every flag to
  `evals/real/flags.jsonl`, to be labelled by hand. `… score` scores the labels: 100 labelled flags, 95% right.

`python -m evals.scorecard` writes the dashboard's model scorecard from saved runs of the 16 cases. Only models with a
full run are listed. CI (`.github/workflows/ci.yml`) runs the tests, the image and the rule scores on every pull request and
fails when they drop; add the `EVAL_AI_KEY` secret to score the AI on main too.

`--rules-only` scores the rule layer with no AI calls. `python -m evals.harvest` collects what customers did with
flags (dismissed as wrong, fixes reworded, PRs closed) into the git-ignored `evals/feedback/`, to turn into cases.

## How a check decides (app/analyze.py)

1. **Facts** (`facts.py`, no AI): renames and changed values read straight from the diff.
2. **Pages**: the AI's pick, plus every page that mentions a changed fact.
3. **Findings**: the AI compares those pages with the change; large changes are reviewed in parts.
4. **Safety net**: docs code still using a removed name, or stating a changed value, is flagged even if the AI missed it.
5. **Proof**: the quoted docs text must be on the page, exactly.
6. **Grounding**: every number, quoted value and code name a fix introduces must appear in the change.
7. **Second review**: an independent AI pass confirms, corrects or rejects each finding.
8. **Confidence**: high when the rules and the review agree, or the review passes and the fix is grounded. Automatic
   PRs only include high; PR warnings leave out low.

A finding with nothing behind it but the first AI pass (no rule, no grounding, no review) is dropped, not shown.

## How a full audit decides (app/audit.py, app/codeindex.py)

A full audit compares the docs with the code as it is now. It downloads each watched repo once and indexes every word.

1. **Names** (all pages): names the docs mention that appear nowhere in the code, found without AI. Nothing is called
   missing unless the whole codebase was read. The AI then sets aside other products' names and placeholders.
2. **Examples, API calls and commands** (all pages, `checks.py`): code samples are parsed, never run, and their imports,
   arguments, options and methods are resolved against the repos' own packages. Endpoints are checked against OpenAPI
   files and flags against the repos' own commands. It says nothing when it can't see every place a name could come from.
3. **Values and behaviour** (up to `AUDIT_PAGES` per repo and audit, 300 by default): for each name on the page, Syncline looks up the line where it
   gets its value, following constants, and shows the AI that code.
4. **Proof**: the docs text and the code line must exist, exactly.
5. **Grounding**: values a fix adds must be in the cited file, names must be in the code, and the parser must find nothing
   wrong with the corrected page.
6. **Counter-evidence**: the whole codebase is searched for the old and new text, and a second review tries to
   disprove the finding.
7. **Blind check**: shown both versions without being told which is the docs, the AI must pick the fix.

A page is sent to the AI again only when its text, the code it's about, or the model has changed. Syncline remembers a
fingerprint per page, never the page or the code. Pages never compared go first, then the ones compared longest ago, so
an audit cut short by a plan's limit, a restart or `AUDIT_PAGES` carries on where it stopped. Several pages run at once
(`AI_PARALLEL`, 6), fewer on plans with a small per-minute limit.

## Agent tests (app/agenttest.py)

After a fix PR opens, or on request from a flag, the AI writes a small task that needs the corrected fact and does it
twice: from the page as it was, and from the page with the fix. Answers are scored by looking for the names and values the
fix adds and removes, so the AI never marks its own work. Fixes that only change wording aren't tested.

## Jobs, secrets and limits

- **Jobs** (`jobs.py`): checks, PR reviews and agent tests are Firestore documents with a lease. If the server stops, another
  worker picks the job up; after three tries it's closed with a note in the dashboard. Run one API process per queue.
- **Secrets** (`vault.py`): customers' keys are encrypted with `SECRETS_KEY` (AES-GCM, bound to the workspace and field).
  `python -m app.vault new` makes a key. Keep a copy somewhere safe: without it, stored keys can't be read. To change it,
  put the new key first, then the old one after a comma, and run `python -m app.vault`.
- **Limits** (`limits.py`): 240 calls a minute per person, 20 for actions that start AI work. Kept in memory.
- **Custom AI URLs** (`netsafe.py`): the address is checked and connected to in one step, so it can't change in between.

## AI providers (app/providers.py)

Workspaces can use any provider, key and model. Anthropic, OpenAI, Google, Groq, OpenRouter, Mistral, DeepSeek, xAI,
Together and Fireworks are built in; "Other" takes any public https URL that speaks the OpenAI chat or Anthropic
Messages format. Options a model refuses are dropped, and requests shrink to fit its limits. The monthly cap works only
where cost is known: Claude models and OpenRouter.
