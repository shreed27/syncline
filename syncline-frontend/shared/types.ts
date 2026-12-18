import type { PlanId } from "./plans.js";

// Firestore document shapes. Paths are noted on each type.

/** workspaces/{workspaceId} */
export interface Workspace {
  name: string;
  ownerUid: string;
  /** uid -> role */
  members: Record<string, "owner" | "admin" | "member">;
  plan: PlanId;
  planStatus: "none" | "active" | "past_due" | "cancelled";
  /** When the current 3-month cycle ends (ms). */
  periodEnd?: number;
  subscriptionId?: string;
  /** A downgrade scheduled for the end of the paid period. */
  pendingPlan?: { plan: PlanId; at?: number };
  githubInstallationId?: number;
  githubAccount?: string;
  docsSites: DocsSite[];
  settings: WorkspaceSettings;
  health?: { score: number; openFlags: number; pagesChecked: number; updatedAt: number };
  lastRun?: { at: number; reposChecked: number; flagsFound: number; trigger: RunTrigger };
  /** When the last full baseline audit finished. */
  auditedAt?: number;
  /** Estimated AI spend on the workspace's own key, by month ("2026-12"). */
  aiUsage?: Record<string, { calls: number; inputTokens: number; outputTokens: number; costUsd: number }>;
  createdAt: number;
}

export interface DocsSite {
  id: string;
  /** owner/name of the repo that holds the pages; empty for a published site read by URL */
  repo: string;
  branch: string;
  /** folder inside the repo that holds the pages, e.g. "docs" */
  path: string;
  /** public URL of the site: for links, or the site itself when `repo` is empty */
  baseUrl?: string;
}

/** A product can span multiple implementation repositories and multiple docs surfaces. */
export interface Product {
  id: string;
  name: string;
  repoIds: string[];
  docSurfaces: ProductDocSurface[];
  enabled: boolean;
  updatedAt: number;
}

export interface ProductDocSurface {
  docsSiteId: string;
  /** ISO country/locale key, or shared when the source has no regional split. */
  country: string;
  /** Folder below the configured docs-site path; required to map a regional tree deterministically. */
  pathPrefix?: string;
  /** Explicit doc-page folders for this surface; used to avoid guessing which content is API reference. */
  contentPaths?: string[];
  contentScope: "all" | "guides" | "api_reference" | "generated_api";
  /** Deterministic visibility policy; AI findings cannot make an excluded API public. */
  apiVisibility: {
    mode: "allowlist" | "denylist" | "review_required";
    includeTags: string[];
    excludeTags: string[];
    includePaths: string[];
    excludePaths: string[];
  };
}

export interface WorkspaceSettings {
  /** Hour of day (0-23) in the workspace time zone for the daily check. */
  checkHour: number;
  timeZone: string;
  digestEmails: string[];
  slackConnected: boolean;
  /** The workspace has connected its own AI key. */
  ownAiKey?: boolean;
  /** Which provider and model it runs on. Missing for keys saved before this could be chosen. */
  ai?: { provider: string; label: string; model: string };
  ticketsProvider?: "jira" | "linear";
  ticketsAuto: boolean;
  styleRules?: string;
  /** Path of the OpenAPI file inside a product repo, e.g. "acme/api:openapi.yaml" */
  apiSpec?: string;
  /** Open fix PRs on their own after each check. */
  autoPr?: boolean;
  /** Comment on open code PRs that would make docs wrong (default on). */
  prComments?: boolean;
  /** Stop AI calls for the month once the estimated spend reaches this (USD). */
  aiMonthlyCapUsd?: number;
  /** Docs pages and code paths every check skips: globs like "docs/internal/**" or "*.generated.ts". */
  ignorePaths?: string[];
}

/** workspaces/{id}/private/secrets — never readable from the browser */
export interface WorkspaceSecrets {
  slackWebhookUrl?: string;
  linear?: { apiKey: string; teamId: string };
  jira?: { site: string; email: string; apiToken: string; projectKey: string };
  /** sha256 of the workspace API key used by the ask endpoint */
  askKeyHash?: string;
}

/** workspaces/{id}/repos/{repoId} — repoId is the GitHub repo id */
export interface Repo {
  fullName: string;
  defaultBranch: string;
  docsSiteId: string;
  enabled: boolean;
  owner?: { name: string; email?: string; slackId?: string };
  lastCheckedSha?: string;
  lastCheckedAt?: number;
  openFlags: number;
}

export type Severity = "high" | "medium" | "low";
export type FlagStatus = "open" | "pr_open" | "merged" | "dismissed";
/** statement: prose that's wrong · example: a code sample that would fail · undocumented: a new feature no page covers */
export type FlagKind = "statement" | "example" | "undocumented";
export type DismissReason = "not_wrong" | "intentional" | "internal" | "other";

export interface AgentAnswer { ok: boolean; answer: string }

/** workspaces/{id}/flags/{flagId} */
export interface Flag {
  kind?: FlagKind;
  /** Set when the watched repo is mapped into a configured product. */
  productId?: string;
  country?: string;
  contentScope?: ProductDocSurface["contentScope"];
  repoId: string;
  repo: string;
  commitSha: string;
  commitUrl?: string;
  docsSiteId: string;
  docsRepo: string;
  docsPath: string;
  docsUrl?: string;
  title: string;
  reason: string;
  severity: Severity;
  /** Exact text on the page that is wrong, and the text it should become. */
  before: string;
  after: string;
  status: FlagStatus;
  /** Proof from the code: the file, the exact line, and a link to it. */
  codeFile?: string;
  codeQuote?: string;
  codeUrl?: string;
  /** The wrong line in the docs source, linked. */
  docsSourceUrl?: string;
  /** Other pages with the same wrong text; the fix PR corrects them too. */
  alsoOn?: string[];
  /** When the code change landed, and when the docs fix merged. */
  commitAt?: number;
  mergedAt?: number;
  /** "manual": the wrong text disappeared from the page without a Syncline PR, so the flag closed itself. */
  fixedBy?: "manual";
  /** The AI's first suggestion, kept when someone edits the fix; who edited it. */
  originalAfter?: string;
  editedBy?: string;
  /** Last time someone asked Syncline to look at the page again and it was still wrong. */
  recheckedAt?: number;
  dismissReason?: DismissReason;
  dismissNote?: string;
  /** How sure Syncline is. high: the rules agreed, or the second review passed and the fix only uses values from
   *  the change. Automatic PRs only include high. */
  confidence?: "high" | "medium" | "low";
  /** "rule": found by reading the diff without AI; "rule-value": a changed value found the same way. */
  source?: "ai" | "rule" | "rule-value" | "names" | "parser";
  checks?: { rule: boolean; grounded?: boolean | null; verified?: boolean | null };
  /** Why the second review doubted it, when it did. */
  reviewNote?: string;
  /** A coding agent did the same small task from the page before and after the fix. Scored by text, not by the AI. */
  agentTest?: { at: number; task?: string; model?: string; before?: AgentAnswer; after?: AgentAnswer; skipped?: string };
  /** Fix PRs for this flag that were closed without merging. */
  prClosedCount?: number;
  owner?: { name: string; email?: string; slackId?: string };
  prUrl?: string;
  prNumber?: number;
  ticketUrl?: string;
  createdAt: number;
  updatedAt: number;
}

export type RunTrigger = "daily" | "merge" | "manual" | "audit";

/** workspaces/{id}/runs/{runId} */
export interface Run {
  trigger: RunTrigger;
  startedAt: number;
  finishedAt?: number;
  reposChecked: number;
  flagsFound: number;
  error?: string;
  stages?: {
    syncline?: "queued" | "running" | "complete" | "partial" | "disabled" | "skipped";
    knowledgeGraph?: "queued" | "running" | "complete" | "partial" | "disabled" | "skipped";
    docConsole?: "queued" | "running" | "complete" | "partial" | "disabled" | "skipped" | "not_configured";
    previewVerification?: "queued" | "running" | "complete" | "partial" | "disabled" | "skipped" | "not_configured";
  };
  /** Explicit graph limits/parser gaps, such as unresolved OpenAPI refs or unsupported source languages. */
  knowledgeGraphCoverage?: string[];
  /** Evidence returned by the deterministic Doc Console preview gate. */
  previewVerification?: {
    status: "pass" | "fail" | "blocked";
    baselineCompared: boolean;
    artifactFingerprint?: string;
    issues?: string[];
    checks: { id: string; status: "pass" | "fail" | "blocked"; detail: string }[];
  };
}

/** users/{uid} */
export interface UserDoc {
  email: string;
  name: string;
  photoURL?: string;
  workspaceIds: string[];
  createdAt: number;
}
