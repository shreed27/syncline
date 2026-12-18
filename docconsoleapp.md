# Briefing: doc-console — what it does, and how the drift-scanner app integrates with it

> **Integration plan superseded:** Keep this file for its Doc Console service/pipeline notes, then verify them against the Go source when that source is added. Its original “two systems, sequential daily scans / scheduling is the only integration point” proposal is outdated. The current decision is one product, **Syncline**: Doc Console is called as an engine inside the same Syncline check and its preview/go-live workflow is presented in Syncline. See [MEMORY.md](MEMORY.md) for the authoritative end-to-end flow and current implementation gaps.

**Audience:** the agent working on the docs drift-scanner app.
**Purpose:** full technical picture of doc-console as it exists today, the integration
contract, and exactly what the scanner app must build.

---

## 1. What doc-console is

doc-console (`github.com/razorpay/doc-console`, Go 1.25, ~7.8k LOC) is the
**control plane for Razorpay's public API documentation**. It is an HTTP-only
service (no public gRPC) built on the Razorpay Foundation framework, backed by
PostgreSQL (goutils/spine, soft-delete everywhere). Its job: pull OpenAPI specs from
every product repo, turn them into per-country public specs, decide what is live,
and publish rendered docs to the Mintlify vendor docs repos as PRs.

It is **not** a scanner and **never writes to source repos**. It reads specs from
source repos and writes docs to vendor docs repos — nothing else.

### 1.1 The pipeline (what happens inside)

```
source repo docs/openapi/*.yaml
   │  FetchTree (GitHub API via GitHub App installation tokens, or local clones)
   ▼
Sync  ── SHA-256 manifest of sorted (rel_path, content-hash) pairs
   │     unchanged checksum → TouchSpec (no-op, no new version) — idempotent
   ▼
Bundle ── multi-file YAML → single self-contained OpenAPI doc
   │       (rejects specs with external $refs)
   ▼
Parse + Validate
   ▼
Derive per-country PUBLIC SPECS (IN / SG / MY / US)
   │   internal/publicspec (~2.6k LOC — the core IP):
   │   • filters paths/operations per country
   │   • resolves $refs, renames operations
   │   • normalizes HTML tables → markdown tables
   │   • enforces nav ordering (specorder manifest)
   ▼
Persist: immutable Spec version + PublicSpec per country + source SpecFiles
   │
   ▼  (manual or automated "go live")
LIVE POINTER: table openapi_live_specs, UNIQUE(repo, country)
   │   → exactly one live public spec version per repo per country
   ▼
CONSOLIDATED SPEC per country: merge of every repo's live spec
   │   (table openapi_consolidated_specs — one row per country)
   ▼
PUBLISH (docspr): render MDX pages (internal/mdx) → commit to vendor docs repo
   via GitHub git-data API (single tree commit, blobs inlined) → open/reuse PR on
   a deterministic branch; re-publish force-updates the branch.
   Country routing: IN → razorpay/docs `api/`, SG → razorpay/docs `sg/api/`,
   MY → docs-my. Updates docs.json navigation too.
```

### 1.2 Data model (6 migrations)

| Table                        | Role                                                                                 |
| ---------------------------- | ------------------------------------------------------------------------------------ |
| `openapi_specs`              | Immutable bundled spec versions per repo (version, checksum, spec_version, warnings) |
| `openapi_public_specs`       | Derived per-country public spec per spec version                                     |
| `openapi_spec_files`         | Source YAML files stored per spec version (browseable via API)                       |
| `openapi_live_specs`         | Live pointer, `UNIQUE(repo, country)`                                                |
| `openapi_consolidated_specs` | Merged live spec per country                                                         |
| `openapi_slashdocs_previews` | Preview publications                                                                 |

### 1.3 HTTP API surface (existing, all live today)

Sync/versions: `POST sync`, list versions, list repos, spec content, public spec
content/preview/MDX, spec-file browse.
Go-live: `goLive`, `revertLive`, **`GET pending-go-live`** (what's been derived but
not yet published), `listLive`, consolidated spec list/get, `reconcile`, `deleteRepo`,
playground preview, `healthz`. All behind an explicit CORS allowlist.

### 1.4 Key behavioral facts for integration

- **Sync is idempotent** (checksum dedup) — safe to call any time, no side effects
  when nothing changed.
- **Reconcile** iterates the specorder manifest (the registry of managed repos +
  presentation order) and re-syncs all of them — this is the daily cron entry point.
- **Derivation is lossy by design**: the published docs are _not_ the raw spec —
  operations are renamed, tables normalized, paths filtered per country. Any
  spec↔site comparison must account for this (compare against published MDX, or
  against doc-console's public spec — never raw source YAML vs live site).
- **Publishing is PR-based and human-gated**: a derived spec can sit in
  "pending go-live" while its docs PR awaits merge. During that window the live
  site legitimately lags the spec.

---

## 2. The integration — overall flow

Two systems, one daily pipeline, strictly sequential:

```
DAILY, T+0h ── doc-console reconcile cron (UNCHANGED, runs as today)
      syncs all repos → new spec versions → derived public specs
      → go-live as configured → docs PRs to vendor repos

DAILY, T+Nh ── scanner app daily cron (offset AFTER doc-console)
      scans: (a) OpenAPI docs        [NEW MODULE]
             (b) code changes affecting specs/docs   [exists]
             (c) non-OpenAPI docs (guides, markdown) [exists]
      compares ALL findings against the vendor integration docs repo
      (razorpay/docs / docs-my), which the scanner already holds as its base
      → differences flagged in the scanner's UI  [single flagging surface]
```

**Design decisions (locked):**

- doc-console's pipeline is **unchanged** — no new endpoints, no webhooks, no
  writes back to source repos.
- The **vendor docs repo remains the scanner's comparison base** — the question
  being answered is "is the live site correct?", and the vendor repo is what the
  live site renders.
- The **only integration point is scheduling**: scanner cron offset after
  doc-console's daily sync. No live handshake.
- Flagging stays in the scanner's UI; no auto-remediation at launch.

---

## 3. What the scanner app must build / change

### 3.1 New: OpenAPI scan module

- Include each repo's OpenAPI docs in the daily diff scope (alongside existing
  code/docs scans).
- **Compare against published MDX in the vendor repo, not raw spec YAML** —
  doc-console's derivation (op renames, table normalization, country filtering)
  means raw-spec-vs-site diffs will false-positive.
- For country-scoped drift, remember the site is partitioned: `api/` (IN),
  `sg/api/` (SG), docs-my (MY). A path present in the spec but absent in one
  country's tree may be intentional filtering, not drift.

### 3.2 Scheduling (ops config)

- Set the scanner's daily cron N hours after doc-console's reconcile completes.
  Verify doc-console's actual cron schedule before picking the offset.

### 3.3 Flagging UX

- Extend findings model to render spec-drift items alongside existing
  code/docs findings.

### 3.4 Phase 2 (optional, high value, no doc-console change needed)

False-positive killer: when a finding is "spec says X, live site says Y", the cause
may be an unmerged doc-console docs PR — i.e. a fix already in flight, not new
drift. Call doc-console's existing **`GET /pending-go-live`** and label such flags
**"publish pending"** instead of raw drift. This call must **fail open**: if
doc-console is unreachable, render the flag without the label. Never block flagging
on doc-console availability.

### 3.5 Explicitly NOT in the scanner's scope

- Triggering doc-console syncs (reconcile cron owns freshness; daily cadence is
  the agreed freshness bound).
- Auto-fix PRs to source repos (deferred).
- Any write access to doc-console's database.

---

## 4. Failure modes & expectations

| Situation                                            | Behavior                                                                                    |
| ---------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| doc-console sync fails / hasn't run                  | Scanner still runs vs vendor repo; that day's spec flags are noisier; self-heals next cycle |
| Vendor repo fetch fails                              | Abort day's run, alert, retry next cycle (existing scanner behavior)                        |
| `pending-go-live` unreachable (phase 2)              | Flags render unlabeled — fail open                                                          |
| Hand-edit directly to vendor docs repo (out-of-band) | Scanner catches it — this is exactly the class the vendor-repo base exists for              |

## 5. Reference

- Design spec (approved shape): `.slash-cli/specs/2026-12-15-doc-drift-integration-design.md`
  in the doc-console repo, requirements R1–R5.
- doc-console key sources: `internal/spec/service/service.go` (Sync, GoLive,
  Reconcile, PendingGoLive), `internal/spec/handler.go` (routes),
  `internal/publicspec/` (derivation), `internal/docspr/` (vendor-repo publishing),
  `internal/specorder/` (managed-repo manifest).
