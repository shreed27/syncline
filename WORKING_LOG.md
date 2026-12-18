# Syncline + doc-console: working log

As of 2026-12-18. Updated at the end of every working session; newest changes are in the [Change log](#change-log).

> **Current status correction (2026-12-18):** This file contains historical notes that predate the RKG work and final single-product flow. Read [MEMORY.md](MEMORY.md) first. The product graph scaffold and optional API-diff/SCIP adapters now exist, but they have not been validated on Razorpay source repositories. Doc Console is planned as an engine inside the one Syncline product; the old separate-scan/scheduler plan in [docconsoleapp.md](docconsoleapp.md) is superseded. Changes in this checkout are still uncommitted.

## Contents

1. [Where things stand](#where-things-stand)
2. [How Syncline reads code today](#how-syncline-reads-code-today)
3. [Accuracy on real repos](#accuracy-on-real-repos)
4. [doc-console and how it joins Syncline](#doc-console-and-how-it-joins-syncline)
5. [Knowledge graph and Day 0](#knowledge-graph-and-day-0)
6. [One merged PR, end to end](#one-merged-pr-end-to-end)
7. [What can go wrong (edge-case audit)](#what-can-go-wrong-edge-case-audit-2026-12-17)
8. [Decisions](#decisions)
9. [Next steps and open items](#next-steps-and-open-items)
10. [Change log](#change-log)

## Where things stand

Syncline finds docs that no longer match the code and proposes fixes. It is being shaped into the main product for Razorpay's docs, with Doc Console behind it. The core engine works end to end. Since the original entry below, the knowledge-graph scaffold and optional API-diff/SCIP adapters have been added; the Razorpay-specific baseline and Doc Console integration are still unbuilt. See `MEMORY.md` for current, verified state and priorities.

| Part | State |
| --- | --- |
| Frontend | Vite + React dashboard at syncline.web.app, still in preview mode |
| Backend | Python FastAPI, runs only on the local machine; hosting blocked until GCP billing is turned on |
| Check on every merged PR | Built: a push to a repo's main branch checks that repo only, from its last checked commit |
| Several repos merging at once | Fixed 2026-12-17: waiting checks now combine every repo asked for instead of dropping some |
| Full audit (whole docs site vs code) | Built: names pass, rule checks, AI page compare, four proof steps, page fingerprints |
| Agent test (does a fix help an AI agent answer correctly?) | Built: runs after a fix PR |
| Model scorecard | Built; gpt-oss-120b scored 11/12 with 0 wrong flags; two smaller Groq models finished scoring and need adding |
| Real-repo accuracy | 6 hand-checked flags so far, 5 right; target is 100 at 95% or better |
| Knowledge graph | Scaffold implemented: Neo4j snapshot storage, deterministic source/docs/OpenAPI extraction, optional oasdiff and SCIP adapters; no Razorpay data or production graph validation yet |
| Doc Console link | Product flow agreed; real client, preview, go-live and vendor PR integration are not implemented |
| Subscriptions pilot | Chosen; implementation/vendor repos have not yet been connected |

Nothing from this work is committed or pushed yet; that waits for an explicit go-ahead.

## How Syncline reads code today

The existing Syncline check downloads product code at an exact commit and builds an exact word index plus a parser view. It now also has an auxiliary structured knowledge graph; no vector database is used. The graph supports page discovery and coverage reporting, while the existing proof gates still decide whether a flag survives.

1. **Fetch:** the GitHub App downloads the repo as one archive at the exact commit (no clone).
2. **Index (no AI):** a word index (word to files), a definitions index (where a name is declared) and the docs kept apart, so a name only the docs mention still counts as missing. Binaries, very large files, `node_modules` and `.git` are skipped; tests rank lower.
3. **Parse (no AI):** tree-sitter reads each function's arguments, each class's fields and parents, and each module's exports. Python, JS/TS and Go are covered; PHP and Java are not yet.
4. **Rule checks (no AI):**
    - Names pass: names the page uses that the code never defines.
    - Code examples on the page: imports, keyword arguments, missing required arguments, methods, TS options, OpenAPI paths and methods, CLI flags. The rules stay quiet when they can't see everything.
5. **Choose the code the AI sees:** exact lines where each name gets its value (names next to numbers or defaults first), then files sharing the page's rare names, then files whose folder matches the page; about 30k characters.
6. **AI compare, then four checks before a flag survives:** proof (the quoted code exists), grounding (the corrected page passes the parser), a second pass that tries to disprove it using a search of the whole repo, and a blind re-check.
7. **Memory:** each page gets a fingerprint of page, code shown and model; unchanged pages are skipped next time.

Why exact lookup instead of embeddings: drift is about exact names and values, and only an exact index can prove something is missing. It is also why the rule checks had 0 false alarms across about 3,200 pages.

The graph scaffold now stores commit-pinned code/docs/OpenAPI structure and exact identifier links. An optional oasdiff adapter supplies semantic spec-change hints; optional SCIP JSON artifacts enrich symbol identity. These are not yet wired to Razorpay’s derived country specs or Doc Console publication policy. The actual Doc Console client, rendered preview and Go Live flow still require the source repo.

Key code: [codeindex.py](syncline-backend/app/codeindex.py), [symbols.py](syncline-backend/app/symbols.py), [checks.py](syncline-backend/app/checks.py), [audit.py](syncline-backend/app/audit.py), [drift.py](syncline-backend/app/drift.py).

## Accuracy on real repos

Of the 6 real flags hand-checked so far, 5 were right. Both wrong ones came from the names check misreading where a name comes from, and both causes are fixed with tests. Real audits run through the app's own pipeline in throwaway sandbox workspaces, one per public project, with Claude Opus via the command line as the AI ([evals/sandbox_audit.py](syncline-backend/evals/sandbox_audit.py)).

Sandbox projects: httpx, fastify, MCP Python SDK, MCP TypeScript SDK, openai-agents-python (each pinned to a commit, 12 AI-checked pages per run). The 5-project run finished on 2026-12-17; its flags still need hand-checking.

| Repo · page | Flag | Label | Why |
| --- | --- | --- | --- |
| httpx · advanced/transports.md | `httpx.Mounts` doesn't exist | Right | The API is `Client(mounts=...)`; fix also adds a missing comma |
| httpx · advanced/extensions.md | Event `http11.receive_response` | Right | Real event is `receive_response_headers`, as the page's own trace shows |
| httpx · advanced/transports.md | Old `handle_request(method, url, ...)` signature | Right | It is now `handle_request(self, request)` returning a `Response` |
| openai-agents · sessions/advanced_sqlite_session.md | `branch_reservations` schema | Right | Code adds 3 columns after creating the table |
| openai-agents · running_agents.md line 538 | `run_batch` doesn't exist | Wrong | The page defines `run_batch` itself in its own example (line 517) |
| openai-agents · tools.md line 67 | Web search fields `thumbnail_url` etc. | Wrong | Fields belong to OpenAI's API; the line links to OpenAI's guide; the model's evidence was invented |

Fixes from these:

- Names a page defines in its own examples no longer count as missing.
- Names on a line that links to another site belong to that site and are skipped (links to the project's own GitHub still count).
- A fix that repeated the neighbouring line is trimmed; a slow pattern that could hang is replaced.

Other measured results:

- Planted mistakes, rule checks only: imports caught 89%, keyword arguments 85%, TS options 5 of 53.
- Generated eval set: 54 of 66 caught (82%), 100% precision, 36 of 36 clean changes left alone.
- Backend tests: 177 pass without live services; job tests pass against real Firestore.

## doc-console and how it joins Syncline

Syncline is the product people use, under its own UI and name. doc-console runs behind it as a headless spec engine, called only from Syncline's backend through its existing API. Background: [docconsoleapp.md](docconsoleapp.md).

**What doc-console is:** Razorpay's Go service (about 7.8k lines). It pulls OpenAPI specs from each product repo, bundles them, and derives a public spec per country (IN, SG, MY, US). It keeps one live version per repo and country, and publishes rendered Mintlify pages to the vendor docs repos as PRs: IN to `razorpay/docs` `api/`, SG to `razorpay/docs` `sg/api/`, MY to `docs-my`. It never checks whether anything is correct and never writes to source repos.

Facts that shape the integration:

- Sync is idempotent (checksum), so calling it is always safe.
- Derivation is lossy on purpose: operations renamed, tables reformatted, paths filtered per country. Comparing raw spec YAML with the live site would flag false differences everywhere.
- Publishing is PR-based and human-gated; while a docs PR waits, the live site lags the spec on purpose.
- Republishing force-updates doc-console's branch, so any other edit to generated pages gets overwritten.

**How it appears inside Syncline:**

| Syncline page | Shows | doc-console endpoint used |
| --- | --- | --- |
| Specs (new) | Repos, spec versions, warnings, Sync now | list repos, list versions, `POST sync` |
| Specs, one version | Source files, per-country public spec, page preview, plus Syncline findings | spec files, public spec content, preview, MDX |
| Go live (new) | What's waiting, what's live per country, go live and revert | `pending-go-live`, `listLive`, `goLive`, `revertLive` |
| Flags | Drift findings, now with spec-vs-code and live-site-vs-spec | Syncline plus consolidated spec |
| Overview | Live version and publish-pending counts per product | `listLive`, `pending-go-live` |
| Settings | Product registry: repos, spec path, docs paths per country, rules file | Syncline config plus the specorder manifest |

Ownership rule: generated API reference pages belong to doc-console's renderer and are never edited by Syncline. If they're wrong, the fix goes to the spec or the derivation rules. Hand-written guides belong to Syncline's fix PRs.

PRs:
- **Phase 1:** two PRs that never touch the same files (doc-console's for generated pages, Syncline's for guides), shown as one release.
- **Phase 2:** one PR written by Syncline, using doc-console's rendered pages. This only works if go-live can happen without doc-console publishing on its own, which needs checking in doc-console's GoLive and docspr code.
- **Open question:** start with phase 1, or go straight to one combined PR?

This replaces the briefing's original plan (doc-console unchanged, scanner runs on a timer after it, flags only). The doc-console owners need to agree to it running behind Syncline's UI.

## Knowledge graph and Day 0

On Day 0 Syncline builds a saved knowledge graph for each product from its repo, plus a graph of the vendor docs. It links each doc claim to the code fact it describes. After that, each merged PR only updates and re-checks what changed. The graph is stored in Neo4j, with the build code kept separate from storage so the same commit always rebuilds the same graph. Pilot product: Subscriptions.

**Layer 1, code graph per product**

| Node | Example | Taken from |
| --- | --- | --- |
| Product | Payments, Subscriptions | Repo-to-product map (given once) |
| Endpoint | `POST /v1/payments/{id}/capture` | doc-console public spec plus routes in code |
| Parameter or field | `amount`: integer, required, min 100 | Spec plus request structs |
| Function or class | `CapturePayment(ctx, req)` | tree-sitter parser |
| Value | Default timeout, page limit | Constants and config |
| Error code | `BAD_REQUEST_ERROR` and its message | Error definitions |
| Webhook event | `payment.captured` and its payload | Event definitions |
| SDK method | `payments.capture(id, amount)` | SDK repos |

Edges: endpoint to handler to request struct to fields; calls and imports; where a default is set; which product owns what. Every node keeps file, line and commit so a flag can quote proof.

**Layer 2, docs graph:** page (with its country), section, claim ("amount is optional", a code example).

**Layer 3, links:** claim to code fact. This layer makes merges cheap: a changed fact leads straight to the claims and pages that mention it.

Day 0 output:
- a drift baseline per product and country;
- a coverage list: code facts with no page, and pages whose facts no longer exist;
- the links.

**Determinism comes from extraction and matching, not from the database.** Neo4j and Postgres both return exactly what is stored; Neo4j was chosen because following relationships across services is one query.

| Layer | Rule |
| --- | --- |
| Facts | Parsers, OpenAPI and config only, no AI; same commit gives the same graph (tested) |
| Claims | Tables, parameter lists and code examples parsed exactly; free prose extracted by AI but must quote the page's exact words |
| Tier 1, Certain | A rule proves it with no AI; shown as drift |
| Tier 2, Needs review | The AI was involved; must pass all four proof steps; shown separately, never acted on automatically |
| Human gate | Nothing reaches the live site without a person approving it |

**What must not be flagged (intentionally undocumented or hidden):** findings split into drift (a page contradicts the code) and coverage (code exists with no page); coverage never appears as drift. What should be public is decided by, in order:
1. doc-console's public spec per country;
2. OpenAPI tags such as `x-internal`, `x-beta` and `deprecated`;
3. a reviewed rules file per product kept in git (ignore lists, country-only);
4. saved "intended" decisions.

The AI never decides what is public.

## One merged PR, end to end

A merge updates the knowledge graph, sends spec changes through doc-console, and runs Syncline's checks. It reaches the live site only after a person approves and both PRs merge.

```mermaid
flowchart TD
    A["PR merged in a product repo<br/><small>push to main; only that repo is checked</small>"] --> B["Update the knowledge graph<br/><small>re-parse changed files, get the fact diff</small>"]
    B --> C{"OpenAPI files<br/>changed?"}
    C -- yes --> D["doc-console: sync and derive<br/><small>new spec version, pages per country</small>"]
    D -- derived output --> E
    C -- no --> E["Syncline runs the checks<br/><small>spec vs code: wrong spec blocks go-live<br/>API reference pages: re-render needed<br/>guides: proposed fixes with proof<br/>new facts with no page: coverage list</small>"]
    E --> F["Review in Syncline<br/><small>flags with proof, page preview, Go live</small>"]
    F --> G["A person approves"]
    G --> H["Publish to the vendor repo<br/><small>doc-console PR: generated pages<br/>Syncline PR: guide fixes</small>"]
    H --> I["PRs merged, Syncline re-checks<br/><small>finding marked Verified</small>"]

    classDef dc fill:#fdebe4,stroke:#e8673c,stroke-width:2px;
    classDef person fill:#e5eefb,stroke:#2f6fd6,stroke-width:2px;
    class D,H dc;
    class G person;
```

Orange boxes are doc-console steps; the blue box is where a person decides.

- A spec that contradicts the code blocks go-live until it is fixed.
- Code-only changes skip doc-console and go straight to the checks.
- If doc-console is down, Syncline still flags but nothing can be published.
- The daily check stays as a safety net for missed GitHub events and hand edits to the vendor repo.

## What can go wrong (edge-case audit, 2026-12-17)

The most serious gaps are code changes skipped silently: in five confirmed cases the merge check moves its bookmark past work it never read. "Confirmed" means traced in the code; "Risk" depends on Razorpay's setup or needs a test. Nothing here is fixed yet.

**Changes skipped silently**

| # | Case | What happens | |
| --- | --- | --- | --- |
| A1 | Force-push on main | Old commit gone, compare returns 404, treated as no change, bookmark jumps ahead | Confirmed |
| A2 | Very large merge | Diff cut at 400k characters, bookmark still moves; the rest is never checked | Confirmed |
| A3 | Over 300 files changed | GitHub lists only 300; the rest is never seen | Confirmed |
| A4 | One large file changed | GitHub omits its patch; the file is skipped | Confirmed |
| A5 | Default branch renamed | Branch returns 404 forever, no error shown | Confirmed |
| A6 | Repo with no docs site set | Falls back to the first site, so may compare with the wrong vendor repo | Confirmed |
| A7 | More repos than the plan allows | Sorted by name and cut, silently | Confirmed |
| A8 | Code change reverted | Earlier flag stays open | Risk |

**Scale (15 repos)**

| # | Case | What happens | |
| --- | --- | --- | --- |
| B1 | Run longer than 1 hour | GitHub token expires mid-run, 401 errors | Confirmed |
| B2 | GitHub rate limits | No wait or retry on 403/429 | Confirmed |
| B3 | Memory | Whole index in memory; big repos sharing a site may not fit | Risk |
| B4 | One check per workspace at a time | Merges wait behind a long audit (now combined, not lost) | Confirmed |
| B5 | Error text cut to 500 characters | Many repo errors get hidden | Confirmed |
| B6 | Model change | Every page re-audited, cost spike | Confirmed |

**Razorpay specifics not handled yet**

| # | Gap | What it means |
| --- | --- | --- |
| C1 | Merged is not live | Release branches, tags and feature flags mean merged code may not be deployed. Needs a "merged, not released" label or a deploy signal. Biggest gap in "merged means good" |
| C2 | Spec split across many files | Only one spec file can be set, cut at 120k characters |
| C3 | Mintlify components not parsed | Drift in components such as `ParamField` is caught only by the AI |
| C4 | Language coverage | Go functions aren't marked as definitions; Java and PHP aren't parsed |
| C5 | Same page per country | `api/` and `sg/api/` give duplicate flags, and a fix may land in one country only |
| C6 | Units and formats | Rupees vs paise, hours vs seconds: no rule |
| C7 | Long pages | Pages over 120k characters are cut |
| C8 | Internal, beta or partner-only APIs | No rules file yet |
| C9 | Per repo, not per product | Checks don't know which product a change belongs to |
| C10 | Generated code | Adds noise to evidence and missing-name checks |
| C11 | Sample keys | Keys like `rzp_test_` aren't recognised as placeholders |

**AI and determinism**

| # | Gap | What it means |
| --- | --- | --- |
| D1 | Merge checks aren't cached | Re-running can change tier-2 flags |
| D2 | Dismissals are permanent by text | A dismissed flag never returns, even when the code changes again |
| D3 | Instructions hidden in code or docs | Could suppress a flag without trace |
| D4 | Accuracy at Razorpay's scale | Not proven yet |
| D5 | Long AI outages | Pile up a diff that later hits the 400k cut |
| D6 | AI spending | No spending cap per workspace found |

**doc-console integration**

| # | Gap | What it means |
| --- | --- | --- |
| E1 | Fixes on generated pages | Overwritten by doc-console's republish |
| E2 | No `pending-go-live` check | Every waiting docs PR shows as false drift |
| E3 | Timing | Syncline must wait for doc-console's sync, or it compares stale output |
| E4 | doc-console's own derivation changes | Must show as "re-render", not hundreds of flags |
| E5 | API formats | doc-console's request and response formats are assumptions until its route code is read |

**Operations and security**

| # | Gap | What it means |
| --- | --- | --- |
| F1 | Not hosted | No merge events arrive |
| F2 | Webhook does blocking work | GitHub gives up after 10 seconds |
| F3 | Restart mid-run | Confusing double run record |
| F4 | Razorpay code to an AI provider | Needs security approval, or tier-1-only mode |
| F5 | GitHub App on the Razorpay org | Needs admin approval |
| F6 | Secrets | A key pasted in chat earlier still needs rotating; `SECRETS_KEY` has no backup |

## Decisions

Ten decisions shape the build; the doc-console ones still need its owners' agreement.

| Date | Decision |
| --- | --- |
| 2026-12-17 | Syncline is the product and UI; doc-console runs headless behind it, called from Syncline's backend |
| 2026-12-17 | Checks run on every merged PR, per repo; unmerged PRs are not analysed for drift; the daily check stays as a safety net |
| 2026-12-17 | Generated API reference pages belong to doc-console; Syncline fixes only hand-written guides |
| 2026-12-17 | Pilot product: Subscriptions |
| 2026-12-17 | Knowledge graph stored in Neo4j; the build code stays separate from storage |
| 2026-12-17 | Determinism through tiers: tier 1 rule-proven, tier 2 AI-assisted and always human-reviewed |
| 2026-12-17 | What is public is decided by doc-console's public spec, spec tags, a reviewed rules file and saved decisions, never by the AI |
| 2026-12-17 | Compare doc-console's derived output with the vendor repo, never raw spec YAML with the live site |
| Earlier | Exact word index and parser instead of embeddings, so missing names can be proven |
| Earlier | No fix PR or upstream PR without a person checking it first |

## Next steps and open items

The next build step is fixing the silent-skip bugs (A1 to A5), then the Subscriptions pilot once its repo and docs paths are available.

**Build order**

- [ ] Never move the bookmark past unchecked work: force-push, cut diffs, over 300 files, missing patches (A1 to A4)
- [ ] Refresh the GitHub token during long runs and wait-and-retry on rate limits (B1, B2)
- [ ] Visible errors for a missing branch, a repo with no docs site, repos over the plan limit (A5 to A7)
- [ ] Dismissals tied to the code fact so they return when the code changes (D2)
- [ ] Hand-check every flag from the 5-project sandbox run and fix the causes of wrong ones
- [ ] Rebuild the model scorecard with the two smaller Groq models
- [ ] Subscriptions: knowledge graph and Day 0 drift list, hand-checked
- [ ] doc-console client, Specs page and Go live page
- [ ] Spec-vs-code check with a "blocked" state
- [ ] Full merge flow on a real Subscriptions commit
- [ ] Add Go functions to the definitions index, and Java and PHP parsing (C4)

**Needed from Shreed**

- [ ] Subscriptions repo: name, language, branch, and any shared repos it depends on
- [ ] Paths of Subscriptions pages in `razorpay/docs` and `docs-my`
- [ ] doc-console route list (`internal/spec/handler.go`) or repo access, and a running copy with URL and token
- [ ] How Razorpay ships: release branches, tags, feature flags (for C1)
- [ ] Which AI provider Razorpay security allows, or run tier 1 only
- [ ] GitHub App install on the Razorpay org (admin approval)
- [ ] Agreement from doc-console's owners that it runs behind Syncline's UI
- [ ] Turn on GCP billing for hosting, then a go-ahead before any deploy
- [ ] Go-ahead to commit and push (leaving out `Flags.tsx` and the two videos)
- [ ] Rotate the key pasted in chat earlier; back up `SECRETS_KEY`
- [ ] Decide on acme PRs 2 and 3 (close or revert)
- [ ] Phase 1 two PRs, or straight to one combined PR?

## Change log

One row per working session, newest first.

| Date | What happened |
| --- | --- |
| 2026-12-18 | Added a deterministic, non-executing preview-verification core with pinned provenance, bounded artifact validation, OpenAPI checks, baseline regression classification and PASS/FAIL/BLOCKED results; exposed result types in the Syncline Run Log. It remains unconnected until Doc Console source/preview contract is supplied. |
| 2026-12-18 | Consolidated durable agent handoff in `MEMORY.md`; added root `AGENTS.md`; marked earlier Doc Console scheduling plan as superseded; clarified RKG/OASDiff/SCIP scaffold state and pilot limits |
| 2026-12-18 | This working log created, as a Claude Doc and as this file |
| 2026-12-17 | The two wrong flags explained; doc-console briefing read; integration settled (Syncline as the product, doc-console behind it); knowledge graph and Day 0 plan with Neo4j and determinism tiers; Subscriptions chosen as pilot; end-to-end merged-PR flow; merge-check bug fixed so merges in several repos are all checked, with tests; edge-case audit written |
| 2026-12-15 | Real sandbox audits through the app's pipeline; 6 flags hand-checked (5 right); fix for names from linked sites; error wording fixed; 5-project sandbox run started |
| Before 2026-12-15 | 17 improvements: static checks, rotation and caching of audits, parallel runs, agent tests, generated eval set, model scorecard, frontend tests, CI |
