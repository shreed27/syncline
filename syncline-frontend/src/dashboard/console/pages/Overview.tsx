import { useEffect, useId, useMemo, useState, type CSSProperties } from "react";
import { PLANS } from "@shared/plans";
import { useAction, useStore } from "../../lib/store";
import { useConsole } from "../context";
import { analyze, nextCheck, RANGES, agoText, type Analytics, type Kpi, type KpiIcon, type RangeId } from "../model";
import { ArrowRightIcon, CheckIcon, CloseIcon, FlagIcon, LockIcon, MergeIcon, PlayIcon, PulseIcon, PullRequestIcon, TrendIcon } from "../icons";
import type { Flag, Run } from "@shared/types";
import type { WithId } from "../../lib/api";
import { Digits, FlagDot, Segmented, SevTag, Sparkline } from "../ui";
import { Rich } from "../FlagPanel";

const KPI_ICONS: Record<KpiIcon, typeof FlagIcon> = { health: PulseIcon, flag: FlagIcon, found: TrendIcon, fixed: CheckIcon };

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

export function OverviewPage() {
  const { w, user, flags, repos, runs, has } = useStore();
  const { selected, openFlag, navigate, runCheck } = useConsole();
  const id = useId();
  const [range, setRange] = useState<RangeId>("30d");
  const data = useMemo(() => (w ? analyze(w, flags, range, has("healthScore")) : null), [w, flags, range, has]);
  if (!w || !data) return null;

  const plan = PLANS[w.plan];
  const running = runs[0] && !runs[0].finishedAt;
  const toFix = flags.filter((f) => f.status === "open").sort((a, b) => sevRank(a.severity) - sevRank(b.severity) || b.createdAt - a.createdAt);
  const first = user?.name?.split(" ")[0];

  return (
    <div className="page-content">
      <header className="page-head enter" style={{ "--i": 1 } as CSSProperties}>
        <div className="page-head-text">
          <p className="live-chip" data-running={Boolean(running)}><span className="live-dot" aria-hidden="true" />{running ? "Checking now" : `Live · watching ${repos.length} ${repos.length === 1 ? "repo" : "repos"}`}</p>
          <h1 className="page-title">{greeting()}{first ? `, ${first}` : ""}</h1>
          <p className="page-sub">
            {running ? "Checking your repos now…" : `Last check ${agoText(w.lastRun?.at)} · next ${nextCheck(w.settings.checkHour, w.settings.timeZone)}`}
            {has("mergeChecks") && " · and on every merged PR"}
          </p>
        </div>
        <Segmented label="Date range" options={RANGES.map((r) => ({ id: r.id, label: r.label }))} value={range} onChange={setRange} />
      </header>
      {!w.settings.ownAiKey && (
        <p className="notice ai-missing enter" style={{ "--i": 1.5 } as CSSProperties}>
          Checks are paused: connect your AI (any provider, any model) to run them.
          <button type="button" className="btn btn-run press" onClick={() => navigate("settings")}>Add your key</button>
        </p>
      )}

      {w.settings.ownAiKey && !w.auditedAt && !running && (
        <p className="notice ai-missing enter" style={{ "--i": 1.5 } as CSSProperties}>
          <span><b>Run your first full audit.</b> Daily checks read new changes; an audit compares every docs page with your code as it is today, so older drift shows up too.</span>
          <button type="button" className="btn btn-run press" onClick={() => runCheck("audit")}>Run full audit</button>
        </p>
      )}

      {plan.repos !== Infinity && repos.length > plan.repos && (
        <p className="notice enter" style={{ "--i": 1.5 } as CSSProperties}>
          {plan.name} checks {plan.repos} repos, so only the first {plan.repos} are checked. <a href="#/start">Choose which</a> or <button type="button" className="link" onClick={() => navigate("billing")}>upgrade</button>.
        </p>
      )}

      <ul className="stats" aria-label="Key numbers">
        {data.kpis.map((k, i) => <KpiCard key={k.id} kpi={k} range={range} index={i} />)}
      </ul>

      <div className="overview-grid">
        <section className="card enter" style={{ "--i": 3 } as CSSProperties} aria-labelledby={`${id}-chart`}>
          <header className="card-head">
            <h2 id={`${id}-chart`} className="card-title">Drift found</h2>
            <ul className="legend" aria-label="Repos">
              {data.repos.filter((r) => r.found > 0).slice(0, 5).map((r) => (
                <li key={r.repo}><i style={{ "--c": r.color } as CSSProperties} aria-hidden="true" />{r.repo.split("/").pop()}</li>
              ))}
            </ul>
          </header>
          <DriftChart key={range} data={data} />
        </section>

        <section className="card enter" style={{ "--i": 3.5 } as CSSProperties} aria-labelledby={`${id}-repos`}>
          <header className="card-head">
            <h2 id={`${id}-repos`} className="card-title">Where drift comes from</h2>
          </header>
          <RepoBoard key={range} data={data} />
        </section>
      </div>

      <Impact />

      <section className="block enter" style={{ "--i": 4.5 } as CSSProperties} aria-labelledby={`${id}-fix`}>
        <div className="block-head">
          <h2 id={`${id}-fix`} className="block-title">Needs a fix <span className="block-count">{toFix.length}</span></h2>
          <button type="button" className="link-more" onClick={() => navigate("flags")}>
            All flags
            <ArrowRightIcon size={14} />
          </button>
        </div>
        {toFix.length === 0 ? (
          <div className="all-clear">
            <span className="all-clear-mark"><CheckIcon size={18} strokeWidth={2.4} /></span>
            <div>
              <p className="all-clear-t">Your docs match your code</p>
              <p className="all-clear-s">Nothing to fix right now. Syncline checks again {nextCheck(w.settings.checkHour, w.settings.timeZone)}.</p>
            </div>
          </div>
        ) : (
          <ul className="pr-list">
            {toFix.slice(0, 5).map((f) => (
              <li key={f.id} className="pr-row">
                <FlagDot status={f.status} size={16} />
                <div className="pr-text">
                  <p className="pr-title"><Rich text={f.title} /></p>
                  <p className="pr-sub">{f.docsPath} · {f.repo}</p>
                </div>
                <SevTag s={f.severity} />
                <button type="button" className="btn-details press" aria-pressed={selected === f.id} aria-label={`Details for ${f.title}`} onClick={() => openFlag(f.id)}>Details</button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <Activity flags={flags} runs={runs} onOpen={openFlag} />
    </div>
  );
}

type Event = { key: string; at: number; kind: "found" | "pr" | "merged" | "dismissed" | "run"; text: string; sub: string; flag?: string };

const TRIGGER: Record<string, string> = { daily: "Daily check", merge: "Merge check", manual: "Check you ran", audit: "Full audit" };

type ImpactNums = {
  caught: number; high: number; examples: number; undocumented: number; fixed: number; dismissed: number;
  medianHoursToFix: number | null; medianHoursCodeToDocs: number | null; pagesFixed: number;
  acceptance?: number | null; wrongFlagRate?: number | null; editedBeforeMerge?: number | null;
  highConfidenceShare?: number | null; highConfidenceAccepted?: number | null;
  openNow?: number; staleDaysTotal?: number; oldestOpenDays?: number; pagesChecked?: number; freshness?: number | null;
  agentTasks?: number; agentBefore?: number | null; agentAfter?: number | null;
};

const pctText = (x: number | null | undefined) => (x === null || x === undefined ? "—" : `${Math.round(x * 100)}%`);

function hoursText(h: number | null) {
  if (h === null) return "—";
  return h < 1 ? `${Math.max(1, Math.round(h * 60))}m` : h < 48 ? `${Math.round(h)}h` : `${(h / 24).toFixed(1)}d`;
}

/** What Syncline caught and how fast fixes landed: the number that justifies the renewal. */
function Impact() {
  const { flags } = useStore();
  const { run } = useAction();
  const [data, setData] = useState<{ month: ImpactNums; allTime: ImpactNums } | null>(null);
  const key = flags.map((f) => f.status).join();
  useEffect(() => {
    run<{ month: ImpactNums; allTime: ImpactNums }>("impact").then((d) => d && setData(d));
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!data || !data.allTime.caught) return null;
  const m = data.month, a = data.allTime;
  const cells = [
    { label: "Caught this month", value: String(m.caught), sub: `${a.caught} all time · ${m.high} high` },
    { label: "Fixes merged", value: String(m.fixed), sub: `${a.fixed} all time · ${a.pagesFixed} pages corrected` },
    { label: "Flag to merged fix", value: hoursText(a.medianHoursToFix), sub: "median, all time" },
    { label: "Code change to docs fix", value: hoursText(a.medianHoursCodeToDocs), sub: "median, all time" },
    { label: "Broken examples", value: String(a.examples), sub: "code samples that would fail" },
    { label: "Undocumented features", value: String(a.undocumented), sub: "new things no page covered" },
  ];
  const trust = [
    { label: "Docs up to date", value: pctText(a.freshness), sub: a.pagesChecked ? `of ${a.pagesChecked} pages checked` : "after the first check" },
    { label: "Wrong right now", value: String(a.openNow ?? 0), sub: a.openNow ? `oldest ${Math.round(a.oldestOpenDays ?? 0)}d · ${Math.round(a.staleDaysTotal ?? 0)} stale days` : "nothing open" },
    { label: "Fixes accepted", value: pctText(a.acceptance), sub: "fix PRs merged of PRs decided" },
    { label: "Sure flags accepted", value: pctText(a.highConfidenceAccepted), sub: `${pctText(a.highConfidenceShare)} of flags were sure` },
    { label: "Wrong flags", value: pctText(a.wrongFlagRate), sub: "dismissed as “the docs are right”" },
    { label: "Edited before merge", value: pctText(a.editedBeforeMerge), sub: "fixes people reworded" },
    ...(a.agentTasks ? [{ label: "Agent tasks right", value: `${pctText(a.agentBefore)} → ${pctText(a.agentAfter)}`, sub: `before and after the fix · ${a.agentTasks} tested` }] : []),
  ];
  return (
    <section className="card impact enter" style={{ "--i": 4 } as CSSProperties} aria-label="Bugs prevented">
      <header className="card-head"><h2 className="card-title">Bugs prevented</h2><span className="muted">Docs your users would have followed into an error</span></header>
      <ul className="impact-grid">
        {cells.map((c) => (
          <li key={c.label}><span className="impact-v">{c.value}</span><span className="impact-l">{c.label}</span><span className="impact-s">{c.sub}</span></li>
        ))}
      </ul>
      <h3 className="impact-sub">Accuracy and freshness</h3>
      <ul className="impact-grid">
        {trust.map((c) => (
          <li key={c.label}><span className="impact-v">{c.value}</span><span className="impact-l">{c.label}</span><span className="impact-s">{c.sub}</span></li>
        ))}
      </ul>
    </section>
  );
}

function Activity({ flags, runs, onOpen }: { flags: WithId<Flag>[]; runs: WithId<Run>[]; onOpen: (id: string) => void }) {
  const events = useMemo(() => {
    const list: Event[] = [];
    for (const f of flags) {
      list.push({ key: `${f.id}-found`, at: f.createdAt, kind: "found", text: f.title, sub: `Found on ${f.docsPath}`, flag: f.id });
      if (f.status === "pr_open") list.push({ key: `${f.id}-pr`, at: f.updatedAt, kind: "pr", text: f.title, sub: `Fix PR${f.prNumber ? ` #${f.prNumber}` : ""} opened`, flag: f.id });
      if (f.status === "merged") list.push({ key: `${f.id}-m`, at: f.updatedAt, kind: "merged", text: f.title, sub: `Fix${f.prNumber ? ` #${f.prNumber}` : ""} merged · docs updated`, flag: f.id });
      if (f.status === "dismissed") list.push({ key: `${f.id}-d`, at: f.updatedAt, kind: "dismissed", text: f.title, sub: "Dismissed", flag: f.id });
    }
    for (const r of runs) {
      if (!r.finishedAt) continue;
      list.push({ key: `run-${r.startedAt}`, at: r.finishedAt, kind: "run", text: TRIGGER[r.trigger] ?? "Check",
        sub: r.error ? r.error : `${r.reposChecked} ${r.reposChecked === 1 ? "repo" : "repos"} · ${r.flagsFound ? `${r.flagsFound} found` : "all in sync"}` });
    }
    return list.sort((a, b) => b.at - a.at).slice(0, 8);
  }, [flags, runs]);
  if (!events.length) return null;
  const Icon = { found: FlagIcon, pr: PullRequestIcon, merged: MergeIcon, dismissed: CloseIcon, run: PlayIcon };
  return (
    <section className="block enter" style={{ "--i": 5 } as CSSProperties}>
      <div className="block-head"><h2 className="block-title">Activity</h2></div>
      <ol className="feed">
        {events.map((e, i) => {
          const I = Icon[e.kind];
          return (
            <li key={e.key} className="feed-row" data-kind={e.kind} style={{ "--row": i } as CSSProperties}>
              <span className="feed-ic" aria-hidden="true"><I size={13} strokeWidth={2} /></span>
              {e.flag ? (
                <button type="button" className="feed-text" onClick={() => onOpen(e.flag!)}><b><Rich text={e.text} /></b><small>{e.sub}</small></button>
              ) : (
                <span className="feed-text"><b>{e.text}</b><small>{e.sub}</small></span>
              )}
              <time className="feed-time" dateTime={new Date(e.at).toISOString()}>{agoText(e.at)}</time>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

const sevRank = (s: string) => (s === "high" ? 0 : s === "medium" ? 1 : 2);

function KpiCard({ kpi, range, index }: { kpi: Kpi; range: string; index: number }) {
  const { navigate } = useConsole();
  const Icon = KPI_ICONS[kpi.icon];
  const good = kpi.delta === 0 ? true : kpi.lowerIsBetter ? kpi.delta < 0 : kpi.delta > 0;
  return (
    <li className="stat enter" style={{ "--i": 2 + index * 0.4 } as CSSProperties}>
      <span className="stat-label">
        <Icon size={16} strokeWidth={1.7} className="stat-icon" />
        {kpi.label}
      </span>
      {kpi.locked ? (
        <button type="button" className="stat-locked press" onClick={() => navigate("billing")}>
          <LockIcon size={14} /> On Team and up
        </button>
      ) : (
        <>
          <div className="stat-row">
            <Digits value={kpi.value} delay={420 + index * 70} className="stat-value" />
            <span className="delta" data-good={good}>
              <TrendIcon size={13} strokeWidth={2} down={kpi.delta < 0} />
              <Digits value={`${kpi.delta < 0 ? "−" : "+"}${Math.abs(kpi.delta)}%`} delay={500 + index * 70} />
            </span>
          </div>
          <Sparkline key={range} data={kpi.spark} tone={good ? "good" : "bad"} />
        </>
      )}
    </li>
  );
}

function niceCeil(n: number) {
  const step = n <= 5 ? 1 : n <= 10 ? 2 : n <= 40 ? 10 : 20;
  return Math.max(step * 2, Math.ceil(n / step) * step);
}

function DriftChart({ data }: { data: Analytics }) {
  const ceil = niceCeil(Math.max(0, ...data.totals));
  const summary = data.labels.map((label, i) => `${label} ${data.totals[i]}`).join(", ");
  return (
    <figure className="chart" role="img" aria-label={`Drift found per period: ${summary}`}>
      <div className="chart-grid" aria-hidden="true">
        {[1, 0.5, 0].map((f) => <span key={f} data-value={Math.round(ceil * f)} />)}
      </div>
      <ol className="chart-cols" aria-hidden="true" style={{ "--cols": Math.max(1, data.labels.length) } as CSSProperties}>
        {data.labels.map((label, i) => (
          <li key={`${label}-${i}`} className="chart-col" style={{ "--col": i } as CSSProperties}>
            <div className="bar-wrap has-tip tip-top" data-tip={`${label} · ${data.totals[i]} found`} style={{ height: `${(data.totals[i] / ceil) * 100}%` }}>
              <div className="bar">
                {data.repos.map((r) => (r.perCol[i] ? <span key={r.repo} className="bar-seg" style={{ flexGrow: r.perCol[i], "--c": r.color } as CSSProperties} /> : null))}
              </div>
            </div>
            <span className="chart-label">{label}</span>
          </li>
        ))}
      </ol>
    </figure>
  );
}

function RepoBoard({ data }: { data: Analytics }) {
  const rows = data.repos.slice(0, 5);
  const total = rows.reduce((s, r) => s + r.found, 0) || 1;
  const top = rows[0]?.found || 1;
  if (!rows.length) return <p className="card-empty">No drift yet. Each repo shows here once Syncline finds something.</p>;
  return (
    <ol className="leaders">
      {rows.map((r, i) => (
        <li key={r.repo} className="leader" style={{ "--row": i, "--c": r.color } as CSSProperties}>
          <span className="repo-avatar" style={{ "--c": r.color } as CSSProperties} aria-hidden="true">{r.repo.split("/").pop()?.[0]?.toUpperCase()}</span>
          <div className="leader-main">
            <div className="leader-line">
              <span className="leader-name">{r.repo.split("/").pop()}</span>
              <span className="leader-count"><Digits value={r.found} delay={560 + i * 80} /> found</span>
            </div>
            <div className="share" aria-hidden="true">
              <span className="share-fill" style={{ "--share": r.found / top } as CSSProperties} />
            </div>
            <div className="leader-meta">
              <span className="badge badge-del"><Digits value={`${r.open} open`} delay={620 + i * 80} /></span>
              <span className="badge badge-add"><Digits value={`${r.fixed} fixed`} delay={660 + i * 80} /></span>
              <span className="leader-pct"><Digits value={Math.round((r.found / total) * 100)} delay={700 + i * 80} />% of drift</span>
            </div>
          </div>
        </li>
      ))}
    </ol>
  );
}
