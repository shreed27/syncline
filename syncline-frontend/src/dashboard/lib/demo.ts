// In-memory backend used when no Firebase config is present, so the app can be
// previewed end to end. All data belongs to a made-up company, "Acme Pay".
import { AI_PROVIDERS } from "@shared/ai";
import type { Flag, Product, Repo, Run, Workspace } from "@shared/types";
import { PLANS, can, type PlanId } from "@shared/plans";
import type { Api, AppUser, WithId } from "./api";

const H = 3_600_000;
const now = Date.now();
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

class DemoError extends Error {}

const GH_REPOS = [
  ["101", "acme-pay/payments-api", "main"],
  ["102", "acme-pay/node-sdk", "main"],
  ["103", "acme-pay/python-sdk", "main"],
  ["104", "acme-pay/cli", "main"],
  ["105", "acme-pay/webhooks", "main"],
  ["106", "acme-pay/dashboard", "main"],
  ["107", "acme-pay/go-sdk", "main"],
  ["108", "acme-pay/terraform-provider", "main"],
  ["109", "acme-pay/mobile-sdk", "main"],
  ["110", "acme-pay/ledger", "main"],
  ["200", "acme-pay/docs", "main"],
] as const;

/** 90 days of flags Syncline already found and that were fixed or dismissed, so charts have history. */
function historyFlags(): WithId<Flag>[] {
  const D = 24 * H;
  const repoSet: [string, string, string][] = [
    ["101", "acme-pay/payments-api", "api"],
    ["102", "acme-pay/node-sdk", "sdks/node"],
    ["103", "acme-pay/python-sdk", "sdks/python"],
    ["104", "acme-pay/cli", "cli"],
    ["105", "acme-pay/webhooks", "webhooks"],
  ];
  const changes: [string, string, string, string][] = [
    ["Default page size is now 50, docs say 20", "limits", "Default page size is `20`.", "Default page size is `50`."],
    ["`amount` must be in paise, examples use rupees", "amounts", '"amount": 500,', '"amount": 50000,'],
    ["New required header `Idempotency-Key` not documented", "idempotency", "No special headers are needed.", "Send an `Idempotency-Key` header with every POST."],
    ["Rate limit raised to 200 requests per minute", "rate-limits", "You can make 100 requests per minute.", "You can make 200 requests per minute."],
    ["`customer_id` renamed to `customer`", "customers", "Pass `customer_id` to link the payment.", "Pass `customer` to link the payment."],
    ["Error code `card_declined` split into three codes", "errors", "Declined cards return `card_declined`.", "Declined cards return `insufficient_funds`, `do_not_honor` or `card_declined`."],
    ["Sandbox base URL moved to sandbox.acmepay.dev", "environments", "Use https://test.acmepay.dev in test mode.", "Use https://sandbox.acmepay.dev in test mode."],
    ["Retry backoff is now exponential", "retries", "Retries happen every 10 minutes.", "Retries back off exponentially, up to 1 hour apart."],
    ["Minimum supported Node version is 18", "install", "Requires Node 14 or newer.", "Requires Node 18 or newer."],
    ["`expand[]` now accepts up to 4 levels", "expanding", "You can expand 2 levels deep.", "You can expand up to 4 levels deep."],
  ];
  const sev = ["high", "medium", "medium", "low"] as const;
  const out: WithId<Flag>[] = [];
  // Deterministic spread: more drift in busy release weeks, a quieter stretch after fixes landed.
  for (let i = 0; i < 46; i++) {
    const daysAgo = 4 + Math.floor(((i * 37) % 86) * (0.6 + ((i * 13) % 7) / 14));
    const created = now - Math.min(89, daysAgo) * D - ((i * 7) % 20) * H;
    const [repoId, repo, area] = repoSet[(i * 3 + Math.floor(i / 4)) % repoSet.length];
    const [title, page, before, after] = changes[i % changes.length];
    const dismissed = i % 9 === 4;
    const fixAfter = (6 + ((i * 11) % 40)) * H;
    out.push({
      id: `h${i}`, repoId, repo, docsSiteId: "site-1", docsRepo: "acme-pay/docs", commitSha: (0x1a2b3c + i * 977).toString(16).slice(0, 7),
      docsPath: `docs/${area}/${page}.mdx`, docsUrl: `https://docs.acmepay.dev/${area}/${page}`,
      title, reason: `A change in ${repo} made this page out of date.`, severity: sev[i % sev.length], before, after,
      status: dismissed ? "dismissed" : "merged",
      ...(dismissed ? {} : { prNumber: 240 + i, prUrl: `https://github.com/acme-pay/docs/pull/${240 + i}` }),
      createdAt: created, updatedAt: Math.min(now - H, created + fixAfter),
      confidence: i % 6 === 5 ? "medium" : "high", source: i % 3 === 0 ? "rule" : "ai",
      checks: { rule: i % 3 !== 1, grounded: true, verified: i % 6 !== 5 },
      ...(dismissed ? { dismissReason: i % 18 === 4 ? "not_wrong" : "intentional" } : {}),
      ...(!dismissed && i % 7 === 2 ? { editedBy: "Priya" } : {}),
      ...(!dismissed && i % 15 === 7 ? { prClosedCount: 1 } : {}),
    });
  }
  return out;
}

function seedFlags(): WithId<Flag>[] {
  const base = { docsSiteId: "site-1", docsRepo: "acme-pay/docs", commitSha: "9f2c1ab", updatedAt: now };
  const f = (id: string, x: Partial<Flag>): WithId<Flag> => ({
    id, ...base, status: "open", createdAt: now - 3 * H,
    confidence: x.severity === "low" ? "medium" : "high", source: "ai",
    checks: { rule: x.severity === "high", grounded: true, verified: x.severity !== "low" },
    ...x,
  }) as WithId<Flag>;
  return [
    f("f1", {
      repoId: "101", repo: "acme-pay/payments-api", docsPath: "docs/api/checkout.mdx", docsUrl: "https://docs.acmepay.dev/api/checkout",
      title: "Default checkout timeout is now 10 seconds, docs say 30", severity: "high",
      reason: "PR #482 changed DEFAULT_TIMEOUT_SECONDS from 30 to 10 in src/checkout/session.ts.",
      before: "| `timeout` | integer | No | Seconds before the session expires. Default `30`. |",
      after: "| `timeout` | integer | No | Seconds before the session expires. Default `10`. |",
      owner: { name: "Priya (payments)", slackId: "U01" },
      codeFile: "src/checkout/session.ts", codeQuote: "export const DEFAULT_TIMEOUT_SECONDS = 10;",
      codeUrl: "https://github.com/acme-pay/payments-api/blob/9f2c1ab/src/checkout/session.ts#L14",
      docsSourceUrl: "https://github.com/acme-pay/docs/blob/main/docs/api/checkout.mdx#L42",
      alsoOn: ["docs/guides/checkout-quickstart.mdx"], commitAt: now - 5 * H,
    }),
    f("f2", {
      repoId: "101", repo: "acme-pay/payments-api", docsPath: "docs/payments/upi.mdx", docsUrl: "https://docs.acmepay.dev/payments/upi",
      title: "`upi_collect` was removed; examples still use it", severity: "high",
      reason: "The upi_collect method was deleted from the payment method enum in commit 9f2c1ab. Requests using it now return 400.",
      before: '  "method": "upi_collect",',
      after: '  "method": "upi_intent",',
      owner: { name: "Priya (payments)", slackId: "U01" }, kind: "example",
      codeFile: "src/payments/methods.ts", codeQuote: 'export type UpiMethod = "upi_intent" | "upi_qr";',
      codeUrl: "https://github.com/acme-pay/payments-api/blob/9f2c1ab/src/payments/methods.ts#L8",
      docsSourceUrl: "https://github.com/acme-pay/docs/blob/main/docs/payments/upi.mdx#L57",
    }),
    f("f3", {
      repoId: "101", repo: "acme-pay/payments-api", docsPath: "docs/api/refunds.mdx", docsUrl: "https://docs.acmepay.dev/api/refunds",
      title: "Refund `speed` no longer accepts `instant`", severity: "medium", createdAt: now - 26 * H,
      reason: "RefundSpeed now only allows normal and optimum (src/refunds/types.ts).",
      before: "`speed` can be `normal`, `optimum` or `instant`.",
      after: "`speed` can be `normal` or `optimum`.",
      status: "pr_open", prUrl: "https://github.com/acme-pay/docs/pull/318", prNumber: 318,
    }),
    f("f4", {
      repoId: "102", repo: "acme-pay/node-sdk", docsPath: "docs/sdks/node.mdx", docsUrl: "https://docs.acmepay.dev/sdks/node",
      title: "Node SDK renamed `createOrder()` to `orders.create()`", severity: "medium", createdAt: now - 5 * H,
      reason: "v4.0.0 moved order helpers under the orders namespace and removed the old export.",
      before: "const order = await acme.createOrder({ amount: 50000, currency: \"INR\" });",
      after: "const order = await acme.orders.create({ amount: 50000, currency: \"INR\" });", kind: "example",
      codeFile: "src/index.ts", codeQuote: "export const orders = { create, retrieve, list };",
      codeUrl: "https://github.com/acme-pay/node-sdk/blob/4e1d2aa/src/index.ts#L31",
      docsSourceUrl: "https://github.com/acme-pay/docs/blob/main/docs/sdks/node.mdx#L23",
      owner: { name: "Arjun (SDKs)", slackId: "U02" },
    }),
    f("f5", {
      repoId: "104", repo: "acme-pay/cli", docsPath: "docs/cli/overview.mdx", docsUrl: "https://docs.acmepay.dev/cli/overview",
      title: "CLI flag `--live` replaced by `--mode live`", severity: "low", createdAt: now - 30 * H,
      reason: "The --live boolean flag was removed in favour of --mode (test|live).",
      before: "acme listen --live",
      after: "acme listen --mode live",
    }),
    f("f6", {
      repoId: "105", repo: "acme-pay/webhooks", docsPath: "docs/webhooks/retries.mdx", docsUrl: "https://docs.acmepay.dev/webhooks/retries",
      title: "Webhook retries now stop after 24 hours", severity: "medium", createdAt: now - 72 * H, updatedAt: now - 50 * H,
      reason: "MAX_RETRY_WINDOW changed from 72h to 24h.",
      before: "We retry failed deliveries for up to 3 days.",
      after: "We retry failed deliveries for up to 24 hours.",
      status: "merged", prUrl: "https://github.com/acme-pay/docs/pull/311", prNumber: 311,
    }),
    f("f8", {
      kind: "undocumented", repoId: "101", repo: "acme-pay/payments-api", docsPath: "docs/api/checkout.mdx", docsUrl: "https://docs.acmepay.dev/api/checkout",
      title: "New `retry_limit` option isn't documented", severity: "low", createdAt: now - 4 * H,
      reason: "PR #486 added an optional retry_limit to CheckoutSessionParams (src/checkout/session.ts). No docs page mentions it.",
      before: "", after: "### `retry_limit`\n\nOptional. How many times a failed payment attempt is retried in the same session. Default `2`, maximum `5`.",
      codeFile: "src/checkout/session.ts", codeQuote: "retry_limit?: number; // default 2, max 5",
      codeUrl: "https://github.com/acme-pay/payments-api/blob/9f2c1ab/src/checkout/session.ts#L27",
      docsSourceUrl: "https://github.com/acme-pay/docs/blob/main/docs/api/checkout.mdx#L120",
    }),
    ...historyFlags(),
  ];
}

/** Sample workspace in memory. Pass the real API to keep its Google sign-in and use sample data behind it. */
export function demoApi(auth?: Api): Api {
  const user: AppUser = { uid: "demo", name: "Demo user", email: "you@acmepay.dev" };
  let signedIn = false;
  let w: Workspace = {
    name: "Acme Pay",
    ownerUid: "demo",
    members: { demo: "owner" },
    plan: "team",
    planStatus: "active",
    periodEnd: now + 80 * 24 * H,
    subscriptionId: "sub_demo",
    githubInstallationId: 1,
    githubAccount: "acme-pay",
    docsSites: [{ id: "site-1", repo: "acme-pay/docs", branch: "main", path: "docs", baseUrl: "https://docs.acmepay.dev" }],
    settings: { checkHour: 7, timeZone: "Asia/Kolkata", digestEmails: ["you@acmepay.dev"], slackConnected: true, ticketsAuto: false, ownAiKey: true, aiMonthlyCapUsd: 40 },
    aiUsage: { [new Date().toISOString().slice(0, 7)]: { calls: 182, inputTokens: 2_410_000, outputTokens: 196_000, costUsd: 13.56 } },
    health: { score: 82, openFlags: 5, pagesChecked: 64, updatedAt: now - 2 * H },
    lastRun: { at: now - 2 * H, reposChecked: 5, flagsFound: 2, trigger: "daily" },
    createdAt: now - 20 * 24 * H,
  };
  let repos: WithId<Repo>[] = [
    { id: "101", fullName: "acme-pay/payments-api", defaultBranch: "main", docsSiteId: "site-1", enabled: true, openFlags: 3, lastCheckedAt: now - 2 * H, lastCheckedSha: "9f2c1ab", owner: { name: "Priya (payments)", slackId: "U01" } },
    { id: "102", fullName: "acme-pay/node-sdk", defaultBranch: "main", docsSiteId: "site-1", enabled: true, openFlags: 1, lastCheckedAt: now - 2 * H, owner: { name: "Arjun (SDKs)", slackId: "U02" } },
    { id: "103", fullName: "acme-pay/python-sdk", defaultBranch: "main", docsSiteId: "site-1", enabled: true, openFlags: 0, lastCheckedAt: now - 2 * H },
    { id: "104", fullName: "acme-pay/cli", defaultBranch: "main", docsSiteId: "site-1", enabled: true, openFlags: 1, lastCheckedAt: now - 2 * H },
    { id: "105", fullName: "acme-pay/webhooks", defaultBranch: "main", docsSiteId: "site-1", enabled: true, openFlags: 0, lastCheckedAt: now - 2 * H },
  ];
  let flags = seedFlags();
  let runs: WithId<Run>[] = [
    { id: "r1", trigger: "daily", startedAt: now - 2 * H, finishedAt: now - 2 * H + 94_000, reposChecked: 5, flagsFound: 2 },
    { id: "r2", trigger: "merge", startedAt: now - 5 * H, finishedAt: now - 5 * H + 31_000, reposChecked: 1, flagsFound: 1 },
    // A morning check every day before that.
    ...Array.from({ length: 89 }, (_, i): WithId<Run> => ({ id: `d${i}`, trigger: "daily", startedAt: now - (i + 1) * 24 * H - 2 * H, finishedAt: now - (i + 1) * 24 * H - 2 * H + 80_000 + (i % 5) * 4000, reposChecked: 5, flagsFound: (i * 7) % 5 === 0 ? 2 : (i * 3) % 4 === 0 ? 1 : 0 })),
  ];
  const integrations: { slack: boolean; linear: boolean; jira: boolean; askKey: boolean; aiKey: string | null } = { slack: true, linear: false, jira: false, askKey: false, aiKey: "…a1b2" };

  const userL = new Set<(u: AppUser | null) => void>();
  const wsL = new Set<(w: Workspace | null) => void>();
  const repoL = new Set<(r: WithId<Repo>[]) => void>();
  let products: Product[] = [];
  const productL = new Set<(p: Product[]) => void>();
  const flagL = new Set<(f: WithId<Flag>[]) => void>();
  const runL = new Set<(r: WithId<Run>[]) => void>();
  const emit = () => {
    wsL.forEach((cb) => cb({ ...w }));
    repoL.forEach((cb) => cb(repos.filter((r) => r.enabled)));
    productL.forEach((cb) => cb(products));
    flagL.forEach((cb) => cb([...flags].sort((a, b) => b.createdAt - a.createdAt)));
    runL.forEach((cb) => cb([...runs]));
  };
  const sub = <T,>(set: Set<T>, cb: T) => {
    set.add(cb);
    setTimeout(emit, 0);
    return () => void set.delete(cb);
  };
  const need = (feature: Parameters<typeof can>[1]) => {
    if (!can(w.plan, feature)) throw new DemoError(`This needs a higher plan. Switch plans in the demo bar to try it.`);
  };
  const health = () => {
    const open = flags.filter((f) => f.status === "open" || f.status === "pr_open");
    const penalty = open.reduce((n, f) => n + { high: 6, medium: 3, low: 1 }[f.severity], 0);
    w.health = { score: Math.max(0, Math.round(100 - (penalty / 64) * 40)), openFlags: open.length, pagesChecked: 64, updatedAt: Date.now() };
    repos = repos.map((r) => ({ ...r, openFlags: open.filter((f) => f.repoId === r.id).length }));
  };
  health();

  const signIn: Pick<Api, "onUser" | "signInWithGoogle" | "signOut"> = auth
    ? {
        onUser: (cb) => auth.onUser((u) => {
          if (u) w = { ...w, ownerUid: u.uid, members: { [u.uid]: "owner" }, settings: { ...w.settings, digestEmails: [u.email] } };
          cb(u);
        }),
        signInWithGoogle: () => auth.signInWithGoogle(),
        signOut: () => auth.signOut(),
      }
    : {
        onUser: (cb) => {
          userL.add(cb);
          setTimeout(() => cb(signedIn ? user : null), 0);
          return () => void userL.delete(cb);
        },
        signInWithGoogle: async () => {
          await wait(500);
          signedIn = true;
          userL.forEach((cb) => cb(user));
        },
        signOut: async () => {
          signedIn = false;
          userL.forEach((cb) => cb(null));
        },
      };

  return {
    demo: true,
    preview: Boolean(auth),
    ...signIn,
    bootstrap: async () => ({ workspaceId: "demo-ws" }),
    watchWorkspace: (_id, cb) => sub(wsL, cb),
    watchRepos: (_id, cb) => sub(repoL, cb),
    watchProducts: (_id, cb) => sub(productL, cb),
    watchFlags: (_id, cb) => sub(flagL, cb),
    watchRuns: (_id, cb) => sub(runL, cb),

    call: async (name, data) => {
      await wait(350);
      const d = data as Record<string, never>;
      switch (name) {
        case "demoSetPlan": {
          const plan = d.plan as PlanId;
          w = { ...w, plan, planStatus: plan === "none" ? "none" : "active" };
          if (plan !== "none") { let n = 0; repos = repos.map((r) => ({ ...r, enabled: r.enabled && n++ < PLANS[plan].repos })); w.docsSites = w.docsSites.slice(0, PLANS[plan].docsSites); }
          if (plan === "none") { w.githubInstallationId = undefined; w.githubAccount = undefined; w.docsSites = []; repos = repos.map((r) => ({ ...r, enabled: false })); }
          break;
        }
        case "startCheckout": {
          await wait(600);
          w = { ...w, plan: d.plan, planStatus: "active", subscriptionId: "sub_demo", periodEnd: Date.now() + 90 * 24 * H };
          break;
        }
        case "changePlan": {
          const plan = d.plan as PlanId;
          const order: PlanId[] = ["starter", "team", "business"];
          if (plan === w.plan) { w = { ...w, pendingPlan: undefined }; break; }
          if (order.indexOf(plan) > order.indexOf(w.plan)) { w = { ...w, plan, pendingPlan: undefined }; emit(); return { changed: true } as never; }
          w = { ...w, pendingPlan: { plan, at: w.periodEnd } };
          emit();
          return { scheduled: true, at: w.periodEnd } as never;
        }
        case "sendMonthlyReport":
          need("monthlyReports");
          return { ok: true, email: true, slack: integrations.slack } as never;
        case "cancelPlan":
          return { ok: true, until: w.periodEnd } as never;
        case "linkGithub":
          w = { ...w, githubInstallationId: 1, githubAccount: "acme-pay" };
          break;
        case "previewDocs": {
          const repo = String(d.repo ?? "");
          const name = repo.split("/").pop() ?? "";
          const folder = d.path !== undefined && d.path !== null ? String(d.path).replace(/^\/+|\/+$/g, "") : /docs/.test(name) ? "" : "docs";
          const sample = folder ? [`${folder}/index.md`, `${folder}/quickstart.md`, `${folder}/api/reference.md`] : ["README.md", "guides/setup.md"];
          return { folder, pages: name.length % 7 + sample.length, sample } as never;
        }
        case "listRepos":
          return { repos: GH_REPOS.map(([id, fullName, defaultBranch]) => ({ id, fullName, defaultBranch, private: true })) } as never;
        case "saveSetup": {
          const p = PLANS[w.plan];
          const chosen = d.repos as unknown as { id: string; fullName: string; defaultBranch: string; docsSiteId: string }[];
          const sites = d.docsSites as unknown as Workspace["docsSites"];
          if (chosen.length > p.repos) throw new DemoError(`${p.name} includes ${p.repos} product repos. Upgrade to add more.`);
          if (sites.filter((s) => !chosen.some((r) => r.fullName === s.repo)).length > p.docsSites) throw new DemoError(`${p.name} includes ${p.docsSites} docs ${p.docsSites === 1 ? "site" : "sites"}.`);
          if (!sites.length) throw new DemoError("Tell Syncline where your docs are.");
          w = { ...w, docsSites: sites };
          const keep = new Set(chosen.map((r) => r.id));
          repos = repos.map((r) => ({ ...r, enabled: keep.has(r.id) }));
          for (const r of chosen) if (!repos.some((x) => x.id === r.id)) repos.push({ ...r, enabled: true, openFlags: 0 });
          break;
        }
        case "saveProducts":
          products = d.products as unknown as Product[];
          break;
        case "runNow": {
          need("dailyCheck");
          const trigger = d.mode === "audit" ? "audit" : "manual";
          const run: WithId<Run> = { id: `r${Date.now()}`, trigger, startedAt: Date.now(), reposChecked: 0, flagsFound: 0 };
          runs = [run, ...runs];
          emit();
          setTimeout(() => {
            const fresh = !flags.some((f) => f.id === "f7");
            if (fresh)
              flags.push({
                id: "f7", repoId: "103", repo: "acme-pay/python-sdk", docsSiteId: "site-1", docsRepo: "acme-pay/docs", commitSha: "c41d0e2",
                docsPath: "docs/sdks/python.mdx", docsUrl: "https://docs.acmepay.dev/sdks/python", severity: "medium",
                title: "Python SDK now needs Python 3.10 or newer", reason: "pyproject.toml raised requires-python from >=3.8 to >=3.10.",
                before: "Requires Python 3.8 or newer.", after: "Requires Python 3.10 or newer.", status: "open",
                owner: can(w.plan, "ownerRouting") ? { name: "Arjun (SDKs)", slackId: "U02" } : undefined,
                createdAt: Date.now(), updatedAt: Date.now(),
              });
            runs = runs.map((r) => (r.id === run.id ? { ...r, finishedAt: Date.now(), reposChecked: repos.filter((x) => x.enabled).length, flagsFound: fresh ? 1 : 0 } : r));
            w = { ...w, lastRun: { at: Date.now(), reposChecked: repos.filter((x) => x.enabled).length, flagsFound: fresh ? 1 : 0, trigger }, ...(trigger === "audit" ? { auditedAt: Date.now() } : {}) };
            health();
            emit();
          }, 2200);
          return { queued: true } as never;
        }
        case "openPr": {
          need("fixPrs");
          const n = 319 + flags.filter((f) => f.prNumber).length;
          flags = flags.map((f) => (f.id === d.flagId ? { ...f, status: "pr_open", prNumber: n, prUrl: `https://github.com/acme-pay/docs/pull/${n}`, updatedAt: Date.now() } : f));
          health();
          break;
        }
        case "setFlagStatus":
          flags = flags.map((f) => (f.id === d.flagId ? { ...f, status: d.status, updatedAt: Date.now(), dismissReason: d.status === "dismissed" ? d.reason : undefined, dismissNote: d.status === "dismissed" ? d.note : undefined } : f));
          health();
          break;
        case "editFix": {
          const f = flags.find((x) => x.id === d.flagId);
          if (!f || f.status !== "open") throw new DemoError("Only a flag that's still to fix can be edited.");
          const after = String(d.after ?? "");
          if (!after.trim()) throw new DemoError("The fix can't be empty. Dismiss the flag if nothing should change.");
          if (f.kind !== "undocumented" && after === f.before) throw new DemoError("That's the same as the text on the page now.");
          flags = flags.map((x) => (x.id === f.id ? { ...x, after, originalAfter: x.originalAfter ?? x.after, editedBy: user.name || "you", updatedAt: Date.now() } : x));
          break;
        }
        case "recheckFlag": {
          const f = flags.find((x) => x.id === d.flagId);
          if (!f || f.status !== "open") throw new DemoError("Only a flag that's still to fix can be checked again.");
          await wait(500);
          // Sample data: the pages still say what the flags quote.
          flags = flags.map((x) => (x.id === f.id ? { ...x, recheckedAt: Date.now() } : x));
          emit();
          return { stillWrong: true, status: "open" } as never;
        }
        case "agentTest":
          throw new DemoError("This is sample data. Connect your repos and AI key to test real fixes with an agent.");
        case "askFlag": {
          const f = flags.find((x) => x.id === d.flagId);
          if (!f) throw new DemoError("That flag doesn't exist anymore.");
          if (!w.settings.ownAiKey) throw new DemoError("Add your AI key in Settings → AI to ask Syncline about flags.");
          await wait(700);
          const plain = (t: string) => t.replace(/`/g, "");
          const proof = f.codeQuote ? ` In \`${f.codeFile}\` the code now reads \`${f.codeQuote}\`, while \`${f.docsPath}\` still says \`${plain(f.before).trim()}\`.` : "";
          const q = String(d.question ?? "").toLowerCase();
          const answer = /reword|different|shorter|rewrite|alternative/.test(q)
            ? `Here's a tighter version you can paste into the fix:\n\n\`\`\`\n${f.after.trim()}\n\`\`\``
            : `${plain(f.reason)}${proof}\n\nThis is sample data: with your own key, Syncline reads the live page and code to answer.`;
          return { answer } as never;
        }
        case "openPrBatch": {
          need("fixPrs");
          const ids: string[] = d.flagIds ?? flags.filter((f) => f.status === "open").map((f) => f.id);
          const n = 330 + flags.filter((f) => f.prNumber).length;
          const prUrl = `https://github.com/acme-pay/docs/pull/${n}`;
          flags = flags.map((f) => (ids.includes(f.id) && f.status === "open" ? { ...f, status: "pr_open", prNumber: n, prUrl, updatedAt: Date.now() } : f));
          health();
          emit();
          return { prs: [{ prUrl, prNumber: n, flagIds: ids }], skipped: 0 } as never;
        }
        case "impact": {
          const nums = (since: number) => {
            const fs = flags.filter((f) => f.createdAt >= since);
            const open = flags.filter((f) => f.status === "open" || f.status === "pr_open");
            const merged = fs.filter((f) => f.status === "merged");
            const med = (xs: number[]) => (xs.length ? xs.sort((a, b) => a - b)[Math.floor(xs.length / 2)] / H : null);
            return {
              caught: fs.length, high: fs.filter((f) => f.severity === "high").length, examples: fs.filter((f) => f.kind === "example").length,
              undocumented: fs.filter((f) => f.kind === "undocumented").length, fixed: merged.length, dismissed: fs.filter((f) => f.status === "dismissed").length,
              medianHoursToFix: med(merged.map((f) => f.updatedAt - f.createdAt)), medianHoursCodeToDocs: med(merged.map((f) => f.updatedAt - f.createdAt + 3 * H)),
              pagesFixed: new Set(merged.map((f) => f.docsPath)).size,
              acceptance: merged.length ? merged.length / (merged.length + fs.reduce((n, f) => n + (f.prClosedCount ?? 0), 0)) : null,
              wrongFlagRate: fs.length ? fs.filter((f) => f.status === "dismissed" && f.dismissReason === "not_wrong").length / fs.length : null,
              editedBeforeMerge: merged.length ? merged.filter((f) => f.editedBy).length / merged.length : null,
              highConfidenceShare: fs.length ? fs.filter((f) => f.confidence === "high").length / fs.length : null,
              highConfidenceAccepted: (() => { const d = fs.filter((f) => f.confidence === "high" && (f.status === "merged" || f.status === "dismissed")); return d.length ? d.filter((f) => f.status === "merged").length / d.length : null; })(),
              openNow: open.length, oldestOpenDays: open.length ? Math.max(...open.map((f) => (Date.now() - (f.commitAt ?? f.createdAt)) / (24 * H))) : 0,
              staleDaysTotal: open.reduce((n, f) => n + (Date.now() - (f.commitAt ?? f.createdAt)) / (24 * H), 0),
              pagesChecked: 48, freshness: (48 - new Set(open.map((f) => f.docsPath)).size) / 48,
            };
          };
          const m0 = new Date(); m0.setDate(1); m0.setHours(0, 0, 0, 0);
          return { month: nums(m0.getTime()), allTime: nums(0) } as never;
        }
        case "syncPrs":
          return { changed: 0 } as never;
        case "coverage":
          return { files: 214, documented: 131, pct: 61, pagesRead: 48, computedAt: Date.now(), dirs: [
            { path: "src/checkout", files: 38, documented: 31, pct: 82 }, { path: "src/payments", files: 44, documented: 33, pct: 75 },
            { path: "src/refunds", files: 21, documented: 15, pct: 71 }, { path: "src/webhooks", files: 27, documented: 14, pct: 52 },
            { path: "src/payouts", files: 33, documented: 9, pct: 27 }, { path: "src/internal", files: 51, documented: 29, pct: 57 },
          ] } as never;
        case "draftChangelog":
          need("changelog");
          return { since: "since v4.2.0", commits: 23, markdown: "### Breaking changes\n- `upi_collect` is no longer a payment method. Use `upi_intent` or `upi_qr`.\n- Checkout sessions now expire after 10 seconds by default (was 30). Pass `timeout` to keep the old behaviour.\n\n### New\n- `retry_limit` on checkout sessions: retry a failed attempt up to 5 times in the same session.\n\n### Fixed\n- Refunds with `speed: optimum` no longer fall back to `normal` on weekends." } as never;
        case "reviewPr":
          need("prComments");
          return { found: 2, commentId: 1 } as never;
        case "previewSite":
          if (!/^https:\/\//.test(String(d.url ?? ""))) throw new DemoError("The docs site URL should start with https://");
          return { pages: 64, sample: ["/docs", "/docs/quickstart", "/docs/api/checkout", "/docs/api/refunds", "/docs/sdks/node", "/docs/webhooks"], readable: true } as never;
        case "ticketForFlag": {
          need("tickets");
          if (!w.settings.ticketsProvider) throw new DemoError("Connect Jira or Linear in Settings.");
          flags = flags.map((f) => (f.id === d.flagId ? { ...f, ticketUrl: w.settings.ticketsProvider === "linear" ? "https://linear.app/acme-pay/issue/DOC-42" : "https://acmepay.atlassian.net/browse/DOC-42" } : f));
          break;
        }
        case "setRepoOwner":
          need("ownerRouting");
          repos = repos.map((r) => (r.id === d.repoId ? { ...r, owner: d.owner ?? undefined } : r));
          break;
        case "aiModels":
          return { models: ["sample-model-large", "sample-model-small"] } as never;
        case "integrationStatus":
          return { ...integrations } as never;
        case "createAskKey":
          need("ask");
          integrations.askKey = true;
          return { key: "syn_demo_3fK9xQ2LmP7aV1cR8tY0wZ5bN6" } as never;
        case "inviteMember":
          return { ok: true } as never;
        case "saveSettings": {
          const s = { ...w.settings };
          if (d.name !== undefined) w.name = d.name;
          if (d.checkHour !== undefined) s.checkHour = d.checkHour;
          if (d.timeZone !== undefined) s.timeZone = d.timeZone;
          if (d.digestEmails !== undefined) { need("emailDigest"); s.digestEmails = d.digestEmails; }
          if (d.slackWebhookUrl !== undefined) { if (d.slackWebhookUrl) need("slackDigest"); integrations.slack = Boolean(d.slackWebhookUrl); s.slackConnected = integrations.slack; }
          if (d.ai !== undefined) {
            const ai = d.ai as { provider: string; key: string; model: string } | null;
            integrations.aiKey = ai ? `…${ai.key.slice(-4)}` : null;
            s.ownAiKey = Boolean(ai);
            s.ai = ai ? { provider: ai.provider, label: AI_PROVIDERS.find((x) => x.id === ai.provider)?.label ?? "Your AI service", model: ai.model } : undefined;
          }
          if (d.linear !== undefined) { need("tickets"); integrations.linear = Boolean(d.linear); }
          if (d.jira !== undefined) { need("tickets"); integrations.jira = Boolean(d.jira); }
          if (d.ticketsProvider !== undefined) { need("tickets"); s.ticketsProvider = d.ticketsProvider ?? undefined; }
          if (d.ticketsAuto !== undefined) { need("tickets"); s.ticketsAuto = d.ticketsAuto; }
          if (d.styleRules !== undefined) { need("styleRules"); s.styleRules = d.styleRules; }
          if (d.apiSpec !== undefined) { need("apiSpecChecks"); s.apiSpec = d.apiSpec; }
          if (d.autoPr !== undefined) { need("fixPrs"); s.autoPr = Boolean(d.autoPr); }
          if (d.ignorePaths !== undefined) {
            const pats = (d.ignorePaths as string[]).map((x) => String(x).trim()).filter(Boolean);
            const bad = pats.find((x) => ["*", "**", "**/*", "/"].includes(x) || x.includes(".."));
            if (bad) throw new DemoError(`“${bad}” would skip everything or isn't a path. Use something like docs/internal/** or *.generated.ts`);
            s.ignorePaths = [...new Set(pats)];
          }
          if (d.prComments !== undefined) { need("prComments"); s.prComments = Boolean(d.prComments); }
          if (d.aiMonthlyCapUsd !== undefined) {
            const c = d.aiMonthlyCapUsd;
            if (c !== null && !(typeof c === "number" && c >= 1 && c <= 100000)) throw new DemoError("Set a monthly cap between $1 and $100,000, or leave it empty for no cap.");
            s.aiMonthlyCapUsd = c ?? undefined;
          }
          w = { ...w, settings: s };
          break;
        }
        default:
          throw new DemoError(`Unknown action ${name}`);
      }
      emit();
      return { ok: true } as never;
    },
  };
}
