# Agent entry point

Before changing code, read [MEMORY.md](MEMORY.md). It is the current source of truth for the product goal, architecture decisions, implementation state and next steps. Then inspect the current working tree and relevant source files.

## Context order

1. `MEMORY.md` — authoritative current product and technical context.
2. `WORKING_LOG.md` — chronological history; its “Current status” note supersedes older statements below it.
3. `docconsoleapp.md` — Doc Console behavior notes. Its original separate-scan integration plan is superseded by `MEMORY.md`; verify all Doc Console facts against the source when it is added.
4. `syncline-backend/docs/architecture/technical-edge-cases.md` — detailed edge-case register and production criteria.
5. Backend/frontend READMEs and then the relevant implementation.

## Product rules

- The user-facing product is **Syncline**. Doc Console is an engine integrated behind Syncline’s UI and backend; do not frame this as two peer products or propose a second Doc Console scan/job.
- One Syncline check handles a merged product change. API/spec work belongs inside that check. Findings, preview, approval and go-live are part of the Syncline experience.
- Treat the Doc Console derived public spec for a country as the authority for API publication. AI can help compare and explain; it cannot decide visibility or make content live.
- Keep generated API-reference pages under Doc Console ownership. Syncline should not create guide fixes that Doc Console will overwrite.
- The initial Razorpay pilot is **Subscriptions**. Do not invent repo paths, route conventions, country filters, visibility behavior or Doc Console API calls before inspecting the supplied sources.
- Do not add files to product/vendor repos or create documentation there unless the user asks. Work in this Syncline repo by default.
- Preserve existing working-tree changes. Never reset, clean, or overwrite work merely to make the tree look tidy. Check `git status --short` first.

## Fresh-clone onboarding

When the Razorpay repositories are added, first inventory the checkout and report what is present: Syncline source, Doc Console source, Subscriptions implementation repo(s), vendor docs repo(s), branch/commit SHAs, and available run/configuration files. Compare those facts with `MEMORY.md`; mark assumptions as verified, changed or still unknown before implementation.

Do not copy `.env`, private keys, GitHub tokens, AI credentials, customer data or local database files into this repo or into context documents. Use Razorpay-approved remotes, access and secret-management practices.

## Keep context durable

At the end of a meaningful implementation or decision session, update `MEMORY.md` with verified state, decisions and the next actionable step. Append a dated entry to `WORKING_LOG.md` for chronology. Label assumptions and unresolved decisions; do not turn guesses into project facts. Keep product source repos and secrets out of these context notes.
