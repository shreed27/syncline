# Syncline project memory

**Last consolidated:** 2026-12-18
**Purpose:** Give a new agent enough durable context to continue this project from a fresh clone without relying on chat history.

This file is the current source of truth. `WORKING_LOG.md` preserves the chronological conversation and older technical notes; where it conflicts with this file, this file wins. `docconsoleapp.md` contains a useful Doc Console service description but its initial integration plan has been superseded by the decisions below.

## Product goal

Build **one product named Syncline** for Razorpay documentation quality and publication. Syncline owns the user experience and coordinates code/documentation checks, review, preview and go-live. Razorpay Doc Console is an existing backend engine that Syncline will call for its OpenAPI derivation/rendering/publication behavior. Do not design or implement a second peer UI, separate Doc Console scan, or timer chained after another scan.

Start with the **Subscriptions** product. The intended eventual footprint includes many Razorpay products and their implementation repositories, country-specific documentation, and the vendor documentation repositories that feed the live site.

## Agreed workflow

### Existing Syncline scanner flow

The Doc Console integration extends this existing path; it does not replace it:

1. A merge/push, scheduled check, or manual action queues the workspace check in `app/jobs.py` / `app/drift.py`.
2. For each selected repo, Syncline loads the range from the repo's last checked SHA to the current head (or a bounded first-check history) and builds a path/patch diff.
3. The existing analysis extracts changed names/values, picks relevant docs pages, compares code and docs, and applies deterministic rules plus AI review where enabled.
4. A finding is saved only after its quoted existing docs text and supporting change evidence pass the current proof/grounding checks; existing flag dedupe and PR behavior follow.
5. In the same Syncline run, the optional graph supplies exact identifier/docs pointers, and the repository graph snapshot is refreshed. Optional oasdiff output is currently a discovery/review hint.
6. Results appear in Syncline's Flags/Run UI. The intended Doc Console rendered preview, approval, Go Live and vendor publication steps are not connected yet.

The full audit is a separate mode of the same Syncline check system: it indexes the current code/doc baseline and processes pages with resumable progress. Keep “merge check” and “full baseline audit” distinct; neither becomes a second Doc Console product scan.

## Repository layout

The actual git root is the directory containing this `MEMORY.md`. It currently contains:

```text
AGENTS.md / CLAUDE.md / MEMORY.md / WORKING_LOG.md / docconsoleapp.md
syncline-backend/   FastAPI app, graph adapters, backend tests and edge-case docs
syncline-frontend/  React/Vite app and dashboard
Syncline-brand-kit/ nested brand/landing-page files; not the application root
```

Confirm this layout again after cloning on the Razorpay laptop. Add the Doc Console and product sources in the approved checkout layout, then update this memory with their actual paths and pinned revisions.

### Day 0 baseline

1. Connect the selected product implementation repo(s), vendor docs repo(s), and Doc Console source/configuration.
2. Pin every input to a revision. Inventory code, OpenAPI specs, source Markdown, published/vendor pages, country scopes, generated content, and explicit exclusions.
3. Build the product knowledge graph from deterministic code/spec/docs facts. Report coverage and ambiguity. A person reviews the product/surface mapping and intentional API exclusions before “not found” can be treated as “does not exist.”
4. Use Doc Console’s per-country derived public spec to understand what is intended to appear. Raw product YAML is not by itself proof that an operation is public.

### One merged-change check

```text
Merged product change (base SHA + head SHA)
  → one existing Syncline check/job
  → read the product diff and graph links for changed files
  → run deterministic rules and semantic API-spec comparison inside that check
  → use Doc Console’s real derivation/public-spec behavior for country-specific API scope
  → compare against the correct vendor docs revision and check relevant hand-written guides
  → create only evidence-backed review flags; expose gaps as partial/unknown, never as clean
  → user reviews flags in Syncline and opens a rendered Doc Console preview
  → user approves Go Live in Syncline
  → execute Doc Console/vendor-repo publication flow and verify the resulting PR/live revision
```

All these actions belong to one Syncline product and its run/review surface. Internal substeps and external PRs are fine; they must not become a separate user-facing scan. Whether the real Doc Console flow needs one PR or two is unresolved until its source is inspected. If two PRs remain necessary, present and track them as one reviewed release, with partial-failure and retry handling.

Existing generated API-reference pages belong to Doc Console. Syncline should focus its own guide fixes on hand-written docs and must not overwrite generated pages. Nothing goes live without a person approving the preview/release.

## Determinism and safety decisions

- The graph is a structured provenance/discovery index, not an LLM-authored truth store and not a replacement for the existing scanner.
- The existing exact lookup, parsers, deterministic rules, quoted evidence, grounding and review gates remain important. Graph/API-diff hints may direct discovery; they do not prove a finding.
- API visibility is deterministic. Doc Console’s derived public spec per country is the intended authority. Spec markers and reviewed policy can refine this. The AI never widens publication scope.
- Unknown, malformed, missing, stale or partially indexed input must be shown as unknown/partial and must not silently become “no change,” “not public,” or “live.”
- Preserve source commit, country/surface, policy revision, generated spec revision, docs revision, evidence location and release state for any actionable finding.
- Never compare raw OpenAPI YAML directly with rendered live pages without accounting for Doc Console’s country filtering, operation renaming, normalization and generated MDX.
- Do not add product-repo Markdown or code as a workaround. The repositories will be supplied for inspection.

## Current repository state (verified in this checkout)

The current workspace contains Syncline backend/frontend plus the knowledge-graph scaffold. The Razorpay product repos and Doc Console source are **not present/configured here**. Therefore the following is implementation scaffolding, not a validated Subscriptions integration or production-ready release flow.

### Present

- Existing Syncline app: React/Vite dashboard and FastAPI backend, GitHub/Firestore-backed checks, flags and PR-related behavior.
- Product and country/content-surface configuration in the UI/backend.
- `syncline-backend/app/knowledge/`: Neo4j graph storage, deterministic code/docs extractors, OpenAPI structure extraction, optional oasdiff CLI adapter, and optional SCIP JSON artifact ingestion.
- Graph refresh and graph hints run as auxiliary work inside the existing Syncline check. They do not create a second scan.
- OASDiff can compare changed, self-contained spec files at base/head revisions when `OASDIFF_BIN` is configured. The result is currently a bounded hint to the existing AI docs review.
- SCIP can ingest commit-addressed `scip print --json` artifacts when `SCIP_INDEX_ROOT` is configured. Syncline does not run language indexers.
- Existing preview endpoints inspect docs folders or published sites for setup. They are **not** Doc Console’s rendered spec preview or Go Live integration.
- A deterministic preview-verification core now exists in `syncline-backend/app/preview_verify.py`. It accepts revision-pinned Doc Console render evidence, enforces artifact limits/path safety, validates emitted OpenAPI structure without network access or code execution, fingerprints artifacts, and classifies results PASS/FAIL/BLOCKED against a same-product/surface/country baseline. Backend run records/frontend types and Run Log can carry these results.
- The preview-verification core is not yet called by an actual Doc Console adapter, endpoint, or release flow. The existing Syncline run explicitly marks `stages.previewVerification` as `not_configured`; it cannot clear a preview for release. Current preview evidence schema is an internal adapter contract pending inspection of Doc Console source.
- `technical-edge-cases.md` records parser, source, graph, policy and release edge cases.

### Not present or not yet proven

- No Razorpay Subscriptions source repo, vendor docs repo or Doc Console source is attached to this checkout.
- No Doc Console client, real endpoint wiring, Specs/Go Live product views, rendered preview integration, vendor PR coordination or live-pointer verification is implemented.
- The preview-verification core has no trusted Doc Console caller, persisted evidence writer, baseline-selection service, actual renderer/example checks, or publication gate yet. It is an integration-ready validator scaffold, not a verified Doc Console preview.
- Product `apiVisibility` allow/deny configuration is saved but is not yet applied to API findings/publication decisions.
- The current `apiSpec` setting is a workspace-level single repo/path value, not a verified product/country spec registry.
- OpenAPI extraction is structural and bounded. OASDiff is optional and only compares changed self-contained files; derived country specs, split-file bundles and rendered MDX are not connected.
- OASDiff/SCIP binaries and real CI-produced SCIP artifacts are not included or configured by default. Adapter tests use a fake CLI, not the actual Razorpay specs/toolchain.
- API diff coverage is written to run data but is not fully surfaced in the UI. A run can therefore hide API-diff incompleteness from the user.
- Docs repo reads currently use configured branch names; they need to be pinned to immutable revisions for reproducible comparisons and citations.
- Current graph links use exact identifier mentions and are discovery hints. They do not yet provide a verified route→handler→schema→SDK/domain call graph.
- Concurrency locks, production Neo4j restore/migration exercises, Razorpay-scale coverage and the two-PR/rollback behavior remain unverified.

## Highest-priority technical work

### Before the Subscriptions pilot

1. **Pin run inputs:** capture product base/head SHA, docs repo SHA or published-page fingerprints, Doc Console version/public-spec revision, surface-policy revision and relevant tool versions. Read the same pinned inputs for analysis, graphing and evidence URLs.
2. **Apply visibility policy:** implement deterministic per-country API inclusion/exclusion using actual Doc Console output and actual Subscriptions rules. Make excluded/internal endpoints ineligible for public-doc coverage findings. Add reviewable decisions with owner/reason/revision.
3. **Make check completeness visible:** report API diff and source coverage states in the Syncline Run Log. The UI must distinguish complete, partial, disabled and failed checks; never show a clean result when a required input or adapter was unavailable.
4. **Persist an evidence record:** retain stable API change IDs/locations, exact source and docs revisions, policy decision, affected pages, and the final human decision. Do not make the model prompt the only place where API diff results exist.
5. **Connect preview verification to Doc Console:** verify its actual render contract and baseline selection, call `preview_verify.verify_preview` only with trusted pinned outputs, persist results on the Syncline run/release, and gate Go Live on PASS plus human approval. Keep repository-code execution outside the Syncline API process.
6. **Create a Day 0 inventory/review surface:** detected repos/specs/pages/scopes/exclusions/parser coverage/unresolved refs and why each source was included or omitted.

### Before expanding across Razorpay products or enabling publication

7. Add graph-scope coordination, monotonic revision handling, abandoned-build cleanup, retries and restore/migration drills.
8. Match symbol identity across repos and reconcile SCIP coverage with existing parsers; indexers/artifact provenance and supported-language coverage need explicit reporting.
9. Build a product-scoped adapter for Doc Console’s actual APIs, preview, go-live, PR state and live-pointer verification. Make retries idempotent and model split/partial releases and rollback.
10. Add a real golden corpus from Subscriptions: hidden APIs, country filters, split `$ref`s, generated vs authored pages, MDX/Mintlify constructs, route/handler examples, deletions/moves, failed source reads, duplicate/out-of-order webhooks and partial publication.
11. Run production-like Neo4j and Doc Console integration tests before enabling any automatic PR/publication behavior.

## Recommended onboarding when source repos arrive

1. Read `AGENTS.md`, this file, `WORKING_LOG.md`, `docconsoleapp.md` and `syncline-backend/docs/architecture/technical-edge-cases.md`.
2. Check `git status --short`, recent commit, tracked/untracked files and directory layout. Do not reset or clean the checkout.
3. Inventory the newly supplied code: identify Doc Console root, Subscriptions repo(s), vendor docs repo(s), branches/SHAs, OpenAPI source/bundle paths, country configuration and generated-page ownership.
4. Verify Doc Console briefing claims against actual Go routes/services, migrations, renderer and GitHub write behavior. Treat briefing endpoint names and the old integration section as hypotheses until verified.
5. Produce a source-of-truth map and a Day 0 coverage report before adding domain-specific parsers or policy logic.
6. Implement the pilot narrowly for Subscriptions, preserving the single Syncline run and the review/preview/Go Live user journey. Add fixtures from real source examples.
7. Report what is verified, what is still partial, and which external credentials/services are required. Do not put credentials in Git or Markdown.

## Key files

- `syncline-backend/app/drift.py` — Syncline check orchestration, docs sources, flag persistence, current graph/API-diff calls.
- `syncline-backend/app/analyze.py`, `app/ai.py`, `app/facts.py`, `app/checks.py` — analysis and evidence gates.
- `syncline-backend/app/codeindex.py`, `app/symbols.py` — repo snapshots and parsers.
- `syncline-backend/app/knowledge/graph.py` — graph storage/snapshot lifecycle.
- `syncline-backend/app/knowledge/extract.py` — deterministic code/docs entities and Markdown evidence blocks.
- `syncline-backend/app/knowledge/openapi.py` — structural OpenAPI/Swagger graph extraction.
- `syncline-backend/app/knowledge/api_diff.py` — optional oasdiff adapter.
- `syncline-backend/app/knowledge/scip.py` — optional SCIP JSON adapter.
- `syncline-backend/app/main.py` — API endpoints, product/surface setup and existing setup previews.
- `syncline-frontend/src/dashboard/console/RunLog.tsx` — current run progress/results UI.
- `syncline-backend/docs/architecture/technical-edge-cases.md` — full risk/coverage register.
- `docconsoleapp.md` — Doc Console service briefing; integration decisions in this memory supersede its original plan.

## Test and handoff state

On 2026-12-18, the backend suite passed **210 tests** (18 existing deprecation/Firestore query warnings) after the stale live-test stub was updated for the current `missing_passages(..., repo=...)` signature. The run used real Firestore/GitHub test fixtures and required network access. This does not test real Razorpay repos, actual oasdiff/SCIP binaries, or production Neo4j/Doc Console behavior.

At consolidation time, many code and documentation changes in this workspace were still uncommitted. Files in this memory travel to the Razorpay office laptop only after they are committed and pushed to an approved remote. Before doing that, review the complete diff and follow Razorpay’s repository/security policy. Never copy local `.env` files or secrets.

## Missing legacy context files

`working-log-doc.md` and `MEMORY.md` did not exist at the start of this handoff. This file now supplies the durable project memory. Do not wait for a hidden local memory file to restore context.
