// Turns flags into what the dashboard draws: metric cards, the drift chart and the repo ranking.
import type { Flag, Workspace } from "@shared/types";
import type { WithId } from "../lib/api";

export type RangeId = "7d" | "30d" | "90d";

export const RANGES: { id: RangeId; label: string; caption: string; days: number; cols: number }[] = [
  { id: "7d", label: "7 days", caption: "Last 7 days", days: 7, cols: 7 },
  { id: "30d", label: "30 days", caption: "Last 30 days", days: 30, cols: 10 },
  { id: "90d", label: "90 days", caption: "Last 90 days", days: 90, cols: 13 },
];

const DAY = 86_400_000;

/** One color per repo, in the order repos are ranked. */
export const REPO_COLORS = ["#10b981", "#f97316", "#6366f1", "#0ea5e9", "#eab308", "#ec4899", "#14b8a6", "#8b5cf6", "#64748b", "#ef4444"];

/** When a flag stopped being open: fixed or dismissed. */
export const closedAt = (f: Flag) => (f.status === "merged" || f.status === "dismissed" ? f.updatedAt : Infinity);
const isOpenAt = (f: Flag, t: number) => f.createdAt <= t && closedAt(f) > t;

type Bucket = { start: number; end: number; label: string };

function bucketsFor(range: RangeId, now: number): Bucket[] {
  const r = RANGES.find((x) => x.id === range)!;
  const today = new Date(now);
  today.setHours(0, 0, 0, 0);
  const start = today.getTime() - (r.days - 1) * DAY;
  const size = (r.days * DAY) / r.cols;
  return Array.from({ length: r.cols }, (_, i) => {
    const s = start + i * size;
    const d = new Date(s);
    const label = range === "7d" ? d.toLocaleDateString(undefined, { weekday: "short" }) : d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
    return { start: s, end: s + size, label };
  });
}

const pct = (from: number, to: number) => (from === 0 ? (to === 0 ? 0 : 100) : Math.round(((to - from) / from) * 100));

export type KpiIcon = "health" | "flag" | "found" | "fixed";
export type Kpi = { id: string; label: string; icon: KpiIcon; value: string; delta: number; lowerIsBetter?: boolean; spark: number[]; locked?: boolean };

export type RepoStat = { repo: string; color: string; found: number; open: number; fixed: number; perCol: number[] };

export type Analytics = {
  labels: string[];
  kpis: Kpi[];
  /** Flags found per column, per repo. */
  repos: RepoStat[];
  totals: number[];
};

export function analyze(w: Workspace, flags: WithId<Flag>[], range: RangeId, canHealth: boolean, now = Date.now()): Analytics {
  const bs = bucketsFor(range, now);
  const days = RANGES.find((x) => x.id === range)!.days;
  const at = bs.map((b) => Math.min(b.end, now));

  const openSeries = at.map((t) => flags.filter((f) => isOpenAt(f, t)).length);
  const openNow = flags.filter((f) => f.status === "open" || f.status === "pr_open").length;
  openSeries[openSeries.length - 1] = openNow;

  const score = w.health?.score ?? 100;
  const per = openNow ? (100 - score) / openNow : 3;
  const health = openSeries.map((n) => Math.max(0, Math.min(100, Math.round(100 - n * per))));
  health[health.length - 1] = score;

  const inB = (t: number, b: Bucket) => t >= b.start && t < b.end;
  const found = bs.map((b) => flags.filter((f) => inB(f.createdAt, b)).length);
  const fixed = bs.map((b) => flags.filter((f) => f.status === "merged" && inB(f.updatedAt, b)).length);

  const rangeStart = bs[0].start;
  const prevStart = rangeStart - days * DAY;
  const inPrev = (t: number) => t >= prevStart && t < rangeStart;
  const foundTotal = found.reduce((a, b) => a + b, 0);
  const fixedTotal = fixed.reduce((a, b) => a + b, 0);
  const foundPrev = flags.filter((f) => inPrev(f.createdAt)).length;
  const fixedPrev = flags.filter((f) => f.status === "merged" && inPrev(f.updatedAt)).length;

  const kpis: Kpi[] = [
    { id: "health", label: "Docs health", icon: "health", value: canHealth ? `${score}%` : "—", delta: canHealth ? pct(health[0], score) : 0, spark: health, locked: !canHealth },
    { id: "open", label: "Open flags", icon: "flag", value: String(openNow), delta: pct(openSeries[0], openNow), lowerIsBetter: true, spark: openSeries },
    { id: "found", label: "Drift found", icon: "found", value: String(foundTotal), delta: pct(foundPrev, foundTotal), lowerIsBetter: true, spark: found },
    { id: "fixed", label: "Pages fixed", icon: "fixed", value: String(fixedTotal), delta: pct(fixedPrev, fixedTotal), spark: fixed },
  ];

  const names = [...new Set(flags.map((f) => f.repo))];
  const repos = names
    .map((repo) => {
      const mine = flags.filter((f) => f.repo === repo);
      return {
        repo,
        color: "",
        found: mine.filter((f) => f.createdAt >= rangeStart).length,
        open: mine.filter((f) => f.status === "open" || f.status === "pr_open").length,
        fixed: mine.filter((f) => f.status === "merged" && f.updatedAt >= rangeStart).length,
        perCol: bs.map((b) => mine.filter((f) => inB(f.createdAt, b)).length),
      };
    })
    .sort((a, b) => b.found - a.found || b.open - a.open || a.repo.localeCompare(b.repo))
    .map((r, i) => ({ ...r, color: REPO_COLORS[i % REPO_COLORS.length] }));

  return { labels: bs.map((b) => b.label), kpis, repos, totals: found };
}

/** Flags found per day over the last `days`, oldest first, for a repo's mini chart. */
export function dailyFound(flags: Flag[], repo: string, days = 21, now = Date.now()) {
  const today = new Date(now);
  today.setHours(0, 0, 0, 0);
  const start = today.getTime() - (days - 1) * DAY;
  return Array.from({ length: days }, (_, i) => flags.filter((f) => f.repo === repo && f.createdAt >= start + i * DAY && f.createdAt < start + (i + 1) * DAY).length);
}

export function ago(ms?: number) {
  if (!ms) return "never";
  const s = Math.round((Date.now() - ms) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)}m`;
  if (s < 86400) return `${Math.round(s / 3600)}h`;
  return `${Math.round(s / 86400)}d`;
}

/** "just now", "5m ago", "never". */
export function agoText(ms?: number) {
  const a = ago(ms);
  return a === "never" || a === "just now" ? a : `${a} ago`;
}

export function nextCheck(hour: number, tz: string) {
  const local = Number(new Intl.DateTimeFormat("en-US", { hour: "numeric", hourCycle: "h23", timeZone: tz }).format(new Date()));
  const label = new Date(2000, 0, 1, hour).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return `${local < hour ? "today" : "tomorrow"} at ${label}`;
}
