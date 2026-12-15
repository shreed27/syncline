import { useMemo, useState, type CSSProperties } from "react";
import type { Flag, FlagStatus } from "@shared/types";
import type { WithId } from "../../lib/api";
import { useAction, useStore } from "../../lib/store";
import { useConsole } from "../context";
import { ExternalIcon, PullRequestIcon, SearchIcon } from "../icons";
import { FlagDot, FlagPill, Segmented, SevTag } from "../ui";
import { agoText } from "../model";
import { Rich } from "../FlagPanel";

type FilterId = "open" | "pr_open" | "merged" | "dismissed" | "all";

const FLAG_FILTERS: { id: FilterId; label: string }[] = [
  { id: "open", label: "To fix" },
  { id: "pr_open", label: "PR open" },
  { id: "merged", label: "Fixed" },
  { id: "dismissed", label: "Dismissed" },
  { id: "all", label: "All" },
];
const PR_FILTERS: { id: FilterId; label: string }[] = [
  { id: "pr_open", label: "Open" },
  { id: "merged", label: "Merged" },
  { id: "all", label: "All" },
];

export function FlagsPage({ prsOnly = false }: { prsOnly?: boolean }) {
  const { flags, repos, has } = useStore();
  const { run, busy, error } = useAction();
  const [made, setMade] = useState<{ prUrl: string; prNumber: number; flagIds: string[] }[] | null>(null);
  const { selected, openFlag } = useConsole();
  const [filter, setFilter] = useState<FilterId>(prsOnly ? "pr_open" : "open");
  const [query, setQuery] = useState("");
  const [repo, setRepo] = useState("all");

  const pool = useMemo(() => (prsOnly ? flags.filter((f) => f.prUrl) : flags), [flags, prsOnly]);
  const repoNames = useMemo(
    () => [...new Set([...repos.map((r) => r.fullName), ...pool.map((f) => f.repo)])].sort(),
    [repos, pool],
  );
  const activeRepo = repo !== "all" && repoNames.includes(repo) ? repo : "all";
  const scoped = useMemo(
    () => (activeRepo === "all" ? pool : pool.filter((f) => f.repo === activeRepo)),
    [pool, activeRepo],
  );
  const count = (id: FilterId) => (id === "all" ? scoped.length : scoped.filter((f) => f.status === id).length);
  const options = (prsOnly ? PR_FILTERS : FLAG_FILTERS).map((o) => ({ id: o.id, label: <>{o.label}<span className="seg-count">{count(o.id)}</span></> }));

  const q = query.trim().toLowerCase();
  const list = scoped
    .filter((f) => filter === "all" || f.status === filter)
    .filter((f) => !q || `${f.title} ${f.docsPath} ${f.repo}`.toLowerCase().includes(q))
    .sort((a, b) => (filter === "merged" || filter === "dismissed" ? b.updatedAt - a.updatedAt : b.createdAt - a.createdAt));

  const toFix = count("open");
  const repoLabel = activeRepo === "all" ? "" : ` in ${activeRepo.split("/").pop()}`;
  const sub = prsOnly
    ? `${count("pr_open")} ${count("pr_open") === 1 ? "fix is" : "fixes are"} waiting for review on your docs repo${repoLabel}. Merge them on GitHub.`
    : toFix
      ? `${toFix} doc ${toFix === 1 ? "page needs" : "pages need"} a fix${repoLabel}. Each flag has the exact change.`
      : `Nothing to fix${repoLabel}. Every page matches your code.`;

  return (
    <div className="page-content">
      <header className="page-head enter" style={{ "--i": 1 } as CSSProperties}>
        <div className="page-head-text">
          <h1 className="page-title">{prsOnly ? "Pull requests" : "Flags"}</h1>
          <p className="page-sub">{sub}</p>
        </div>
        <div className="page-head-actions">
        <button type="button" className="btn press" disabled={list.length === 0} onClick={() => downloadCsv(list, prsOnly ? "syncline-pull-requests" : `syncline-flags-${filter}`)} title="Download the flags shown here as a spreadsheet">
          Export CSV
        </button>
        {!prsOnly && toFix > 1 && has("fixPrs") && (
          <button type="button" className="btn btn-run press" disabled={Boolean(busy)} onClick={async () => {
            const r = await run<{ prs: { prUrl: string; prNumber: number; flagIds: string[] }[] }>("openPrBatch", activeRepo === "all" ? {} : { flagIds: scoped.filter((f) => f.status === "open").map((f) => f.id) });
            if (r) setMade(r.prs);
          }}>
            <PullRequestIcon size={14} /> {busy === "openPrBatch" ? "Opening one PR…" : `Fix ${activeRepo === "all" ? `all ${toFix}` : "these"} in one PR`}
          </button>
        )}
        </div>
      </header>
      {made && (
        <p className="notice swap-in">
          {made.map((p) => <a key={p.prUrl} className="text-link" href={p.prUrl} target="_blank" rel="noreferrer">PR #{p.prNumber} fixes {p.flagIds.length} {p.flagIds.length === 1 ? "flag" : "flags"} </a>)}
          · review and merge it on GitHub.
        </p>
      )}
      {error && <p className="form-error" role="alert">{error}</p>}

      <div className="toolbar enter" style={{ "--i": 2 } as CSSProperties}>
        <Segmented label="Filter by status" options={options} value={filter} onChange={setFilter} className="seg-wide" />
        <div className="toolbar-end">
          <label className="search">
            <SearchIcon size={15} className="search-icon" />
            <span className="sr-only">Search flags</span>
            <input type="search" value={query} placeholder="Search pages…" onChange={(e) => setQuery(e.target.value)} spellCheck={false} autoComplete="off" />
          </label>
          {repoNames.length > 0 && (
            <select className="select" value={activeRepo} onChange={(e) => setRepo(e.target.value)} aria-label="Filter by repo">
              <option value="all">All repos</option>
              {repoNames.map((r) => <option key={r} value={r}>{r.split("/").pop()}</option>)}
            </select>
          )}
        </div>
      </div>

      {list.length === 0 ? (
        <div className="empty enter" style={{ "--i": 3 } as CSSProperties}>
          <p className="empty-title">{q ? `Nothing matches “${query.trim()}”` : filter === "open" ? "Nothing to fix" : prsOnly ? "No pull requests here" : "Nothing here yet"}</p>
          <p className="empty-sub">{q ? "Try another word or clear the search." : filter === "open" ? "Your docs match your code. Syncline keeps checking every day." : prsOnly ? "Open a fix PR from any flag and it shows up here." : "Flags land here as their status changes."}</p>
          {q && <button type="button" className="btn press" onClick={() => setQuery("")}>Clear search</button>}
        </div>
      ) : (
        <ul key={`${filter}-${activeRepo}`} className="review-list" aria-label="Flags">
          {list.map((f, i) => <FlagRow key={f.id} f={f} index={i} selected={selected === f.id} onOpen={openFlag} prsOnly={prsOnly} />)}
        </ul>
      )}
    </div>
  );
}

function FlagRow({ f, index, selected, onOpen, prsOnly }: { f: WithId<Flag>; index: number; selected: boolean; onOpen: (id: string) => void; prsOnly: boolean }) {
  const del = f.before.split("\n").length;
  const add = f.after.split("\n").length;
  const total = add + del || 1;
  const green = Math.round((add / total) * 5);
  return (
    <li className="review-row enter" data-selected={selected} style={{ "--i": 2.6 + Math.min(index, 12) * 0.2 } as CSSProperties}>
      <FlagDot status={f.status as FlagStatus} />
      <div className="review-main">
        <p className="pr-title">{prsOnly && f.prNumber ? `#${f.prNumber} ` : ""}<Rich text={f.title} /></p>
        <p className="review-meta">
          <span className="review-repo">{f.docsPath}</span>
          <span aria-hidden="true">·</span>
          <span>{f.repo.split("/").pop()}</span>
          <span aria-hidden="true">·</span>
          <span>{agoText(f.status === "merged" || f.status === "dismissed" ? f.updatedAt : f.createdAt)}</span>
          {f.owner && (
            <>
              <span aria-hidden="true">·</span>
              <span>{f.owner.name}</span>
            </>
          )}
        </p>
      </div>
      {f.kind === "example" && <span className="tag" data-tone="bad">Example</span>}
      {f.kind === "undocumented" && <span className="tag" data-tone="accent">New</span>}
      <SevTag s={f.severity} />
      <div className="diffstat">
        <span className="diff-add">+{add}</span>
        <span className="diff-del">−{del}</span>
        <span className="diff-blocks" aria-hidden="true">
          {Array.from({ length: 5 }, (_, i) => <i key={i} data-kind={i < green ? "add" : "del"} />)}
        </span>
      </div>
      <FlagPill status={f.status} />
      {prsOnly && f.prUrl ? (
        <a className="btn-details press" href={f.prUrl} target="_blank" rel="noreferrer" aria-label={`Open PR #${f.prNumber} on GitHub`}>
          GitHub <ExternalIcon size={12} />
        </a>
      ) : null}
      <button type="button" className="btn-details press" aria-pressed={selected} aria-label={`Details for ${f.title}`} onClick={() => onOpen(f.id)}>Details</button>
    </li>
  );
}

const STATUS_TEXT: Record<FlagStatus, string> = { open: "To fix", pr_open: "PR open", merged: "Fixed", dismissed: "Dismissed" };

/** The flags shown, as a CSV file: one row each, with the exact fix. */
function downloadCsv(list: WithId<Flag>[], name: string) {
  const cols: [string, (f: WithId<Flag>) => string | number | undefined][] = [
    ["Title", (f) => f.title.replace(/`/g, "")],
    ["Status", (f) => STATUS_TEXT[f.status] + (f.fixedBy === "manual" ? " (by hand)" : "")],
    ["Severity", (f) => f.severity],
    ["Kind", (f) => f.kind ?? "statement"],
    ["Docs page", (f) => f.docsPath],
    ["Also on", (f) => (f.alsoOn ?? []).join(" ")],
    ["Repo", (f) => f.repo],
    ["Commit", (f) => f.commitUrl ?? f.commitSha],
    ["Code proof", (f) => f.codeUrl],
    ["Text now", (f) => f.before],
    ["Fix", (f) => f.after],
    ["Why", (f) => f.reason.replace(/`/g, "")],
    ["Owner", (f) => f.owner?.name],
    ["PR", (f) => f.prUrl],
    ["Ticket", (f) => f.ticketUrl],
    ["Found", (f) => new Date(f.createdAt).toISOString()],
    ["Fixed", (f) => (f.mergedAt ? new Date(f.mergedAt).toISOString() : "")],
  ];
  const cell = (v: string | number | undefined) => {
    let t = v === undefined || v === null ? "" : String(v);
    if (/^[=+\-@\t\r]/.test(t)) t = `'${t}`; // never let a spreadsheet run docs text as a formula
    return /[",\n\r]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
  };
  const csv = [cols.map(([h]) => h).join(","), ...list.map((f) => cols.map(([, get]) => cell(get(f))).join(","))].join("\r\n");
  const url = URL.createObjectURL(new Blob(["\ufeff" + csv], { type: "text/csv;charset=utf-8" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: `${name}-${new Date().toISOString().slice(0, 10)}.csv` });
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
