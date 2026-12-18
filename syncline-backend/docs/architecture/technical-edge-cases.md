# Syncline technical edge-case register

**Purpose:** Track failure modes that can make a product graph incomplete, create a false API-doc change, or publish the wrong country/API surface. “Covered in scaffold” means code handles the general case; it does not mean validated against Razorpay repos. Repo-specific behavior must be checked after the product, vendor-doc and Doc Console sources are connected.

## Architecture and file ownership

```text
app/
  codeindex.py                  bounded repo snapshot and exact lexical index
  symbols.py                    current tree-sitter parsers
  drift.py                      one Syncline check, flags, graph orchestration
  knowledge/
    graph.py                    Neo4j schema, provenance, snapshot publication
    extract.py                  code/docs facts, scopes, Markdown evidence blocks
    openapi.py                  OpenAPI/Swagger graph extraction
    api_diff.py                 optional semantic OpenAPI change adapter
    scip.py                     optional commit-pinned SCIP JSON ingestion
    __init__.py                 stable import surface for the rest of app/
```

The graph is a provenance and discovery index. It does not decide what is public, whether a claim is wrong, or whether a finding may be published. Current code and docs are re-read for each check; graph links only guide discovery. `drift.py` continues to use the single Syncline run/job.

## OSS patterns reviewed and how they apply

| Project | Useful technical pattern | Syncline treatment |
| --- | --- | --- |
| [NotebookLlama](https://github.com/run-llama/notebookllama) | Answers carry source citations; claims can be checked against structured evidence. | Adapted as exact, line-addressable Markdown blocks and symbol-to-block links. No LlamaCloud or hosted vector dependency. |
| [Agentrail](https://github.com/agentrail-co/agentrail) | Report what was checked, what was omitted, and why; do not turn unavailable checks into passes. | Adapted as graph coverage issue categories and a visible `partial` graph stage. |
| [Coldstack](https://github.com/coldstack-dev/coldstack) | Verify file/line citations against current files so deleted or stale material stops being cited. | Adapted: graph doc hints carry a line hash and are checked against the current docs page before use. |
| [oasdiff](https://github.com/oasdiff/oasdiff) | Semantic OpenAPI diff, breaking-change classes, stable change fingerprints and source locations. | Optional `OASDIFF_BIN` adapter compares changed specs at base/head SHAs in the existing Syncline merge check. Its bounded output guides docs review; it cannot decide publication or visibility. |
| [SCIP](https://github.com/scip-code/scip) / [Sourcegraph precise navigation](https://sourcegraph.com/docs/code-navigation/precise-code-navigation) | Symbol identity, definition/reference links and cross-repo navigation, beyond matching identifier spelling. | Optional `SCIP_INDEX_ROOT` ingestion stores bounded, commit-pinned `scip print --json` identities and references; indexing remains in CI and no hosted Sourcegraph dependency is required. |
| [Optic](https://github.com/opticdev/optic/wiki/Diff-and-Lint-OpenAPI) | Forward-only governance avoids applying new rules retroactively to existing APIs. | Useful policy principle for API visibility and lint rules: introduce reviewed policy for changed/new operations first, and do not suddenly flag the full legacy API. Verify maintenance status before considering code reuse. |

## Rendered preview verification gate

`app/preview_verify.py` is the deterministic verification core for a future Doc Console adapter. It accepts a
revision-pinned render envelope, validates artifact paths and size limits, parses emitted OpenAPI documents without
network access, checks duplicate operation IDs, and records a stable artifact fingerprint. It never executes code
from a product or docs repository and never invokes shell commands. The adapter must provide the Doc Console render
revision and named deterministic check results (for example, its renderer and example validator); those results are
evidence inputs, not model-generated verdicts. Its authenticated server-side adapter can call
`verify_and_record(run_ref, candidate, baseline)` to attach the result to the existing Syncline run rather than
creating another scan/job.

The gate reports `pass`, `fail`, or `blocked`. A baseline must be pinned to the same product, surface, country, docs
revision, policy revision and Doc Console revision; only the product source SHA should differ.
Candidate failures already present in a complete baseline are classified as `blocked` (pre-existing); newly failing
checks are `fail`. Missing render, provenance, artifact, check or baseline evidence is `blocked`, never `pass`. A
failure in OpenAPI syntax/shape or duplicate operation IDs is an artifact check failure. This gate is not connected to
Doc Console yet because its source and preview contract have not been supplied. Syncline marks the preview stage as
`not_configured`; no current scan result should be read as approval to publish. Doc Console remains responsible for
rendering. If future checks need to run repository code, they must run in a separately isolated ephemeral worker,
outside the Syncline API process, with pinned toolchains and strict resource/network limits.

## Edge-case register

### 1. Source identity, repository reads and snapshots

| Case | Current handling | Remaining decision or work |
| --- | --- | --- |
| Repo changes during a run | GitHub reads are pinned to commit SHAs; graph keys include commit/source/scope. | Confirm every product repo and docs branch can be fetched at immutable refs with the installed GitHub App. |
| Retry of same complete revision | Reuses completed snapshot; deterministic keys make retries idempotent. | Add production Neo4j integration/restore exercise before rollout. |
| Failure halfway through batch writes | New snapshot remains `building`; prior complete snapshot is kept; next successful snapshot removes old/building snapshots for that scope. | Alert/cleanup for abandoned `building` snapshots when no later successful run occurs. |
| Incomplete archive, read error, null bytes, unsupported links, unsafe archive paths | Existing codeindex marks snapshot incomplete; graph write refuses it. | Validate GitHub archive behavior on actual large/private repos and submodules. |
| Large repo/file/page, too many docs/specs/blocks | Explicit limits; graph stage records partial coverage or refuses whole docs snapshot. Published-site bodies over the fetch cap now fail instead of being parsed as silently truncated content; URL site discovery reports when it hits the sitemap/page cap. | Tune against real Subscriptions size; expose counts and limits in UI/ops. |
| Duplicate/case-colliding paths, Unicode normalization, encoded paths | Case-fold and traversal checks exist in archive indexing; POSIX scope joins are used. | Add NFC/NFD and percent-encoded path fixtures; define path canonicalization for Mintlify routes. |
| Git LFS pointer files, submodules, generated code, vendored SDKs | Text may be lexically indexed; symlinks/hardlinks make snapshot incomplete. | Decide whether LFS, submodules, generated sources and vendored code are authoritative per repo; support explicit include/exclude policy. |
| GitHub pagination, rate limits, API outages, default-branch rename | Existing GitHub client/check paths handle normal reads; a failed graph read leaves prior snapshot. | Audit retry/backoff, secondary rate limits, ETag/conditional reads and branch race handling with real installation. |
| Multiple repos in one product; same symbol name in several languages/repos | Product and repo provenance are distinct; concept names are product-scoped. | Add identity based on fully qualified symbol + language/package/module; never use bare name as a proof of equivalence. |
| Monorepo with several products | Current setup assigns a repo to one product. | If Razorpay maps subdirectories of one repo to different products, add subdirectory ownership and reject overlapping roots explicitly. |
| Deleted files/symbols/docs pages/scopes | New complete snapshot replaces prior scope and detaches old sources; removed regional scopes are pruned. | Confirm hard-delete and “empty but valid” source semantics; test after pilot. |
| Shared repo referenced by multiple workspaces/products | Keys include workspace/product; graph queries are workspace/product scoped. | Validate Neo4j database roles, TLS, backup and tenant-isolation controls in deployed configuration. |
| Graph DB unavailable/schema migration | Graph is optional; run reports disabled/partial while Syncline continues. | Define production fail-open policy, migration lock/concurrency, restore and retention strategy. Separate user-visible “scan succeeded / graph incomplete” from overall check failure. |

### 2. Code parsing and graph meaning

| Case | Current handling | Remaining decision or work |
| --- | --- | --- |
| Python/JS/TS/Go semantic parsing | Tree-sitter symbols/signatures are recorded; source files in other known languages are marked as parser coverage gaps. | Add parsers or SCIP only for languages present in the actual product repo set. |
| Same name, overloads, generics, re-exports, aliases, macros, dynamic dispatch | Source location/owner helps distinguish some declarations; fallback is lexical. | SCIP or build-aware index may be needed for identity/reference/call edges. Treat unresolved identity as unknown, never as absence. |
| Calls, imports, dependency injection, route-to-handler, SDK-to-server mapping | Not fully linked by current RKG. | Add evidence-backed edge extractors from repo idioms (routes, routers, DI, event registries, SDK generation). Start from the Subscriptions repo. |
| Defaults, environment overrides, configuration precedence | Parsed literal values only; no complete cross-file execution semantics. | Model precedence chains with source locations and confidence; don’t infer runtime value from a single constant. |
| Generated code vs authored source; test fixtures vs production | Existing index excludes some tests/build outputs from checks, but graph snapshot is broader. | Define graph retention and authority rules per path; mark generated/test artifacts instead of treating them as public product facts. |
| Common identifiers (`id`, `status`, `type`) cause noisy links | Block terms are capped and links are exact identifier matches; still can be ambiguous. | Add rarity/type/context scoring and full symbol identities; track ambiguity as coverage, not a guessed link. |
| Identifier casing, Unicode, punctuation, language normalization | Lowercased mention matching is used for graph links. | Preserve exact spelling and normalized variants separately; add false-link fixtures for case-sensitive identifiers and localized docs. |
| Secret/private source text | Graph stores hashes, paths, identifiers and metadata, not full source prose/code. | Paths and symbol names may still be sensitive; classify/redact paths, configure retention and verify logs/errors never include raw source. |

### 3. OpenAPI and API-reference edge cases

| Case | Current handling | Remaining decision or work |
| --- | --- | --- |
| Multiple OpenAPI files/specs in one repo | Bounded JSON/YAML discovery; candidate limit becomes a coverage issue. | Identify canonical spec paths per product; do not pick a random matching YAML file. |
| OpenAPI 2.0, 3.0, 3.1/3.2, JSON Schema dialect differences | Swagger 2 and OpenAPI 3 roots are recognized. | Validate full feature/version support; 3.1+ schema semantics need a standards-compliant parser. |
| Local, split-file, cyclic, encoded-pointer and external `$ref`s | Local refs are resolved without network; unresolved refs become coverage issues. | Handle URI percent encoding, nested relative refs, `$ref` siblings and cycles with tested resolver semantics. External refs must be explicitly vendored or remain unresolved; never fetch arbitrary URLs. |
| Path-item refs, operation refs, callbacks, webhooks, path-level parameters | Unresolved path/operation refs are surfaced; core operations/parameters are modeled. | Complete callback/webhook and inherited path parameter semantics. Compare against Doc Console’s bundling/derivation rules. |
| `allOf`/`oneOf`/`anyOf`, nullable, `additionalProperties`, discriminator, recursive schema | Schema refs are linked; graph does not yet compute effective schema. | Use standards-aware parser/diff adapter; do not invent compatibility conclusions from shallow schema nodes. |
| Request bodies, response content/media types, headers, examples, encoding | Responses/parameters/schema links are captured in a basic form. | Preserve direction (request vs response), media type, requiredness, headers, content negotiation and schema provenance. |
| Security inheritance, OAuth scopes, server variables, auth changes | Security schemes and operation security names are recorded. | Resolve inherited security precisely and include server/base URL and versioning changes. |
| Deprecated/beta/internal/hidden extensions and allow/deny decisions | `x-internal`/`x-public=false` are extracted; per-surface policy is stored but Doc Console rules are not connected. | Make Doc Console’s derived public spec the authority. Add explicit reviewed overrides with owner/reason/expiry; AI must never widen visibility. |
| Breaking vs non-breaking spec changes; operation/field rename; enum/nullability/default changes | Optional oasdiff adapter classifies changed specs and feeds bounded hints into the current review. Add/delete, malformed input, missing base and tool failures report partial coverage. | Pin the binary version; validate change IDs, source locations and breaking severity against Doc Console’s derived per-country public spec. Capture approved exceptions. |
| Legacy API policies | No legacy-suppressions ledger yet. | Adopt forward-only governance for new/changed operations; don’t apply new lint rules retroactively without a migration plan. |
| OpenAPI duplicate operationIds/tags, malformed YAML, YAML aliases/bombs | Parse failures are recorded and coverage becomes partial; loader is bounded by bytes/files. | Add duplicate-key/schema validation, alias expansion limits, operationId uniqueness and resource limits from the real specs. |

### 4. Docs sites, regions and rendered truth

| Case | Current handling | Remaining decision or work |
| --- | --- | --- |
| Shared docs plus country-specific paths/content scopes | Product surfaces validate overlap and use deterministic path filtering. | Reconcile country keys/route rules with Doc Console’s actual IN/SG/MY/US derivation. |
| Same country split by guides/API reference/generated API paths | Explicit content paths and scopes are stored. | Validate scopes against actual nav manifests, generated output and nested routes; prohibit ambiguous overlap. |
| Markdown/MDX frontmatter, includes, imports, tabs, code groups, tables, HTML, anchors | Line-addressable blocks are extracted with bounded simple Markdown parsing. | Replace/augment with a parser compatible with Mintlify/MDX; resolve imports/includes and retain exact source maps. |
| Redirects, aliases, index pages, locale prefixes, trailing slashes, case-sensitive URLs | Path membership is deterministic. | Compare source path to published route map (`docs.json`/Mintlify); do not equate file path with live URL. |
| Published site differs from vendor repo due build/runtime/config | Vendor repo or URL is indexed, depending setup; URL fetch rejects oversized/over-redirect responses and marks sitemap/page discovery caps. | Define canonical check target: Doc Console derived public spec + vendor repo revision + rendered preview/live site. Track each revision separately. |
| Vendor repo PR open but not merged; Doc Console pending go-live; live pointer lags | Current Syncline setup does not model Doc Console states. | Introduce explicit `spec_synced`, `derived`, `previewed`, `go_live_requested`, `vendor_pr_open`, `vendor_pr_merged`, `live_verified`, `failed` states with source SHAs and idempotency keys. |
| Two repos/PRs needed for one release; one merges and one fails | Not yet integrated. | Define partial-release/rollback/retry semantics; never report the pair as live until both required PR/pointer transitions are confirmed. |
| Human decides an endpoint should remain hidden or a docs page should be omitted | API policy fields exist, but no policy enforcement adapter. | Add auditable decision record: product, operation identity, country, include/exclude, reason, owner, created/expiry, source revision. Exclusions must suppress coverage flags. |
| Page is deleted/moved after graph baseline | Current page list and line hash are checked before graph hint use. | Route aliases and move history need explicit canonical page identity to prevent duplicate findings. |

### 5. Scan correctness, persistence and release safety

| Case | Current handling | Remaining decision or work |
| --- | --- | --- |
| Graph says “no page” when parse/index coverage is partial | Graph stage now reports partial categories. | All negative findings must carry coverage basis and fail closed when required source coverage is not complete. |
| Stale graph citation points at moved/edited/deleted line | Current docs path and line hash are checked before using the hint. | Store full block revision/line range; verify whole cited block when a block is used as evidence, not merely a discovery hint. |
| Model follows prompt-like text in docs/code/spec | Existing proof/grounding/review gates exist. | Treat all source text as untrusted data; escaped structured inputs, no tool permissions in the comparison model, injection fixtures. |
| Duplicate flags from aliases/countries/repos/merged PRs | Existing flag dedupe is page/quote scoped; product metadata is attached. | Fingerprint findings by canonical product, API operation/page, country, evidence hash and rule version; keep separate regional issues when content truly differs. |
| Missed merge event, duplicate webhook, out-of-order pushes, force push | Jobs combine queued repo checks; scans use SHA pins. | Add event idempotency, base/head graph reconciliation, periodic full rebuild and force-push handling with monotonic source revision selection. |
| Multiple workers write same product/scope simultaneously | Workspace job queue reduces duplicate workspace checks. | Add DB-level lease/lock per graph scope; unique snapshot constraint is not a writer lock. Verify Firestore queue semantics under restart. |
| One source succeeds and another fails | Graph stage can be partial; prior complete scope is preserved for failed writes. | Persist per-source outcomes, not only one run-level graph status; avoid accidental “complete” when one of several product repos was skipped. |
| Flag previews, PR creation, Doc Console go-live retries | Existing PR actions are separate Syncline operations. | All external write calls need idempotency, actor audit, request/response IDs, retry classification, and a preview hash pinned to exact input revisions. |
| Rollback/revert after publish | Not modeled for integrated Doc Console. | Keep immutable source/spec/derived/live revisions and provide deterministic revert to prior live pointer; reconcile vendor PR after rollback. |
| User permissions and policy edits during scan | API admin authorization exists for product setup. | Pin policy version/hash to run; a policy change mid-run must trigger a new review, not silently change meaning of old flags. |
| Retention/deletion of product or workspace | Workspace graph isolation exists in keys. | Add graph deletion workflow, retention period, backup deletion, and verifiable tenant erasure. |
| Telemetry/operational diagnosis | Run has stage and partial coverage notes. | Add structured per-stage timings/counts, retry reason, source SHA, Neo4j transaction metrics, trace IDs and alerts without logging source content or secrets. |

## Highest-value next technical work

1. **Pin down true sources of truth:** real Subscriptions code repo(s), vendor docs repo(s), Doc Console source, route/nav manifests and the exact environment/branch being called “live”.
2. **Run the first Day 0 inventory:** report files/specs/pages detected, parser coverage, unresolved refs, country mapping, generated vs authored pages, and every excluded path. Require human approval of that manifest before treating absences as findings.
3. **Validate semantic API diffs on real specs:** pin `oasdiff`, compare the Doc Console derived public spec per country, and verify change IDs/source locations and self-contained versus split-spec behavior. Current raw-spec hints are not a publication decision.
4. **Validate precise symbol ingestion:** produce a SCIP JSON artifact for Subscriptions and verify identity/reference coverage against the existing tree-sitter extractor. The adapter is optional; deploy it only where build-aware relationships add useful evidence.
5. **Connect Doc Console as an explicit state machine:** sync → derived public spec per country → preview → human review → go-live request → vendor PR → merge/live pointer verified. The whole workflow stays within one Syncline product/run; retries and partial failures are visible.
6. **Create a golden edge-case corpus from real files:** base/head OpenAPI fixtures, split refs, hidden APIs, country derivations, MDX includes, code route/handler pairs, deletions/moves, failed ingestion, force pushes and partial release. Run as unit/integration and end-to-end gates before enabling production writes.

## The larger product move: an API change evidence chain

The high-value step beyond “put everything in a graph” is to make each merged change traceable from source code to what customers will see. Model a versioned `ApiChangeSet` with the exact base/head commits, semantic OpenAPI change IDs, Doc Console derived public-spec revisions per country, policy decisions, linked handler/schema/SDK symbols, exact vendor-doc blocks, preview hash, vendor PR and live pointer revision. One Syncline finding then answers: **what changed, is it meant to be public here, which docs/routes does it affect, what will preview look like, and which exact revision is live?**

```mermaid
flowchart LR
    A[Product PR merged<br/>base + head SHA] --> B[Semantic OpenAPI diff<br/>stable change IDs]
    A --> C[Code graph delta<br/>handler · schema · event · SDK]
    B --> D[Doc Console derivation<br/>public spec per country]
    C --> E[Evidence links<br/>code ↔ API change]
    D --> F[Visibility policy<br/>include · exclude · review]
    E --> G[Syncline findings<br/>exact docs line evidence]
    F --> G
    G --> H[One review surface<br/>flags + rendered preview]
    H --> I[Human Go Live]
    I --> J[Vendor PR + live pointer verification]
```

Unknown policy, unparsed public spec, ambiguous operation identity, stale docs citation, failed preview or a vendor PR that has not merged must stop the chain at a visible review state. They must never silently become “API removed”, “API is public”, or “live”. This is where Doc Console’s country-specific derived spec becomes an explicit authority in Syncline, while the vendor repository/live pointer remains the release evidence.

## Exit criteria for calling the RKG production-ready

- Every configured repo and docs surface has a pinned source SHA/revision and an approved scope manifest.
- A full baseline reports explicit `complete`, `partial`, `not applicable` or `failed` coverage per source/parser/rule; no unknown gap is treated as “not present”.
- Product/country/publication policy is deterministic, auditable and cannot be overridden by model output.
- API diffs compare equivalent public specs, not raw spec against transformed docs; every operation-level result has exact evidence and a stable fingerprint.
- Source citations are checked against the current revision before being shown or used.
- Retries, deletions, force pushes, DB failures and partial two-PR releases are idempotent and recoverable.
- Golden edge-case suites and production-like Neo4j/Doc Console integration runs pass; metrics and rollback are in place.

Until product and Doc Console sources are available, this register is a technically grounded checklist, not proof that each domain-specific case is already solved.
