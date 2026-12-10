import { useEffect, useState, type CSSProperties, type ReactNode } from "react";
import { FEATURE_LABEL, PLANS, planFor, type Feature } from "@shared/plans";
import type { Repo } from "@shared/types";
import type { WithId } from "../../lib/api";
import { useAction, useStore, go } from "../../lib/store";
import { useConsole } from "../context";
import { BookIcon, CheckIcon, ExternalIcon, FlagIcon, LockIcon, SearchIcon } from "../icons";
import { Digits, Segmented } from "../ui";
import { agoText, dailyFound } from "../model";

type SortId = "drift" | "name" | "recent";
const SORTS: { id: SortId; label: string }[] = [
  { id: "drift", label: "Most drift" },
  { id: "name", label: "Name" },
  { id: "recent", label: "Recent" },
];

export function ReposPage() {
  const { w, repos, flags } = useStore();
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<SortId>("drift");
  if (!w) return null;
  const plan = PLANS[w.plan];

  const q = query.trim().toLowerCase();
  const list = repos
    .filter((r) => !q || r.fullName.toLowerCase().includes(q))
    .sort((a, b) => (sort === "name" ? a.fullName.localeCompare(b.fullName) : sort === "recent" ? (b.lastCheckedAt ?? 0) - (a.lastCheckedAt ?? 0) : b.openFlags - a.openFlags || a.fullName.localeCompare(b.fullName)));

  return (
    <div className="page-content">
      <header className="page-head enter" style={{ "--i": 1 } as CSSProperties}>
        <div className="page-head-text">
          <h1 className="page-title">Repositories</h1>
          <p className="page-sub">
            {repos.length} of {plan.repos === Infinity ? "unlimited" : plan.repos} product repos watched · {w.docsSites.every((s) => repos.some((r) => r.fullName === s.repo)) ? "docs read from each repo" : `checked against ${w.docsSites.map((s) => s.repo).join(", ")}`}
          </p>
        </div>
        <button type="button" className="btn press" onClick={() => go("edit-repos")}>Change repos</button>
      </header>

      <div className="toolbar enter" style={{ "--i": 2 } as CSSProperties}>
        <label className="search">
          <SearchIcon size={15} className="search-icon" />
          <span className="sr-only">Find a repository</span>
          <input type="search" value={query} placeholder="Find a repository…" onChange={(e) => setQuery(e.target.value)} spellCheck={false} autoComplete="off" />
        </label>
        <Segmented label="Sort repositories" options={SORTS} value={sort} onChange={setSort} />
      </div>

      {list.length === 0 ? (
        <div className="empty enter" style={{ "--i": 3 } as CSSProperties}>
          <p className="empty-title">{q ? `No repositories match “${query.trim()}”` : "No repositories yet"}</p>
          <p className="empty-sub">{q ? "Try a different name or clear the search." : "Pick the product repos Syncline should watch."}</p>
          {q ? <button type="button" className="btn press" onClick={() => setQuery("")}>Clear search</button> : <button type="button" className="btn btn-primary press" onClick={() => go("edit-repos")}>Pick repos</button>}
        </div>
      ) : (
        <ul className="repo-grid" aria-label="Repositories">
          {list.map((r, i) => <RepoCard key={r.id} repo={r} index={i} activity={dailyFound(flags, r.fullName)} fixed={flags.filter((f) => f.repo === r.fullName && f.status === "merged").length} />)}
        </ul>
      )}

      <section className="block enter" style={{ "--i": 4 } as CSSProperties}>
        <div className="block-head">
          <h2 className="block-title">Docs {(() => {
            const separate = w.docsSites.filter((s) => !repos.some((r) => r.fullName === s.repo)).length;
            return separate ? <span className="block-count">{separate} of {plan.docsSites === Infinity ? "∞" : plan.docsSites} docs sites</span> : null;
          })()}</h2>
        </div>
        <ul className="site-list">
          {w.docsSites.map((s) => (
            <li key={s.id} className="site-row">
              <span className="site-icon"><BookIcon size={16} /></span>
              <div className="site-main">
                <p className="site-repo">{s.repo || (s.baseUrl ?? "").replace(/^https?:\/\//, "")}</p>
                <p className="site-meta">{!s.repo ? "Published docs site, read by URL · fixes are copied, not PR'd" : <>{s.path ? `${s.path}/` : "Whole repo"} on {s.branch}{repos.some((r) => r.fullName === s.repo) ? " · docs inside the code repo" : " · separate docs repo"}</>}</p>
              </div>
              {s.baseUrl && <a className="btn-details press" href={s.baseUrl} target="_blank" rel="noreferrer">{s.baseUrl.replace(/^https?:\/\//, "")} <ExternalIcon size={12} /></a>}
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

function RepoCard({ repo, index, activity, fixed }: { repo: WithId<Repo>; index: number; activity: number[]; fixed: number }) {
  const { has, runs } = useStore();
  const { navigate } = useConsole();
  // The last finished check failed for this repo (or for everything, e.g. no AI key): don't call it "In sync".
  const lastErr = runs.find((r) => r.finishedAt)?.error;
  const failed = Boolean(lastErr && (lastErr.includes(repo.fullName) || !/^[\w.-]+\/[\w.-]+: /.test(lastErr)));
  const state = repo.openFlags ? { tone: "warn", text: `${repo.openFlags} to fix` }
    : failed ? { tone: "bad", text: "Check failed" }
    : !repo.lastCheckedSha ? { tone: "", text: "Not checked yet" }
    : { tone: "ok", text: "In sync" };
  const { run, busy, error } = useAction();
  const [editing, setEditing] = useState(false);
  const [tool, setTool] = useState<"coverage" | "changelog" | "pr" | null>(null);
  const [owner, setOwner] = useState({ name: repo.owner?.name ?? "", slackId: repo.owner?.slackId ?? "" });
  const [org, name] = repo.fullName.includes("/") ? [repo.fullName.split("/")[0] + "/", repo.fullName.split("/")[1]] : ["", repo.fullName];
  const peak = Math.max(1, ...activity);

  const save = async () => {
    const o = owner.name.trim() ? { name: owner.name.trim(), slackId: owner.slackId.trim() || undefined } : null;
    if ((await run("setRepoOwner", { repoId: repo.id, owner: o })) !== undefined) setEditing(false);
  };

  return (
    <li className="card repo enter" style={{ "--i": 3 + Math.min(index, 10) * 0.3 } as CSSProperties}>
      <div className="repo-head">
        <BookIcon size={15} strokeWidth={1.8} className="repo-vis-icon" />
        <h2 className="repo-name">{org && <span className="repo-org">{org}</span>}{name}</h2>
        <span className="tag" data-tone={state.tone} title={failed ? lastErr : undefined}>{state.text}</span>
      </div>
      <p className="repo-desc">Branch {repo.defaultBranch} · {repo.lastCheckedSha ? `checked ${agoText(repo.lastCheckedAt)}` : "not checked yet"}{repo.lastCheckedSha ? ` at ${repo.lastCheckedSha.slice(0, 7)}` : ""}</p>

      <div className="mini-bars" role="img" aria-label={`Drift found per day over the last ${activity.length} days, peak ${peak}`}>
        {activity.map((v, i) => <span key={i} style={{ "--h": v ? Math.max(0.18, v / peak) : 0.06, "--bar": i } as CSSProperties} data-zero={v === 0} />)}
      </div>

      <div className="repo-foot">
        <button type="button" className="repo-stat repo-stat-btn" onClick={() => navigate("flags")}>
          <FlagIcon size={13} strokeWidth={1.9} />
          <Digits value={repo.openFlags} delay={420 + index * 80} /> open
        </button>
        <span className="repo-stat">
          <CheckIcon size={13} strokeWidth={2.2} />
          {fixed} fixed
        </span>
        <span className="repo-owner">
          {!has("ownerRouting") ? (
            <button type="button" className="owner-btn press" onClick={() => navigate("billing")}><LockIcon size={12} /> Owner on Team</button>
          ) : editing ? null : (
            <button type="button" className="owner-btn press" onClick={() => setEditing(true)}>{repo.owner?.name ?? "Set owner"}</button>
          )}
        </span>
      </div>

      <div className="repo-tools" role="group" aria-label={`Tools for ${repo.fullName}`}>
        {([["coverage", "Docs coverage"], ["changelog", "Draft changelog"], ["pr", "Check a PR"]] as const).map(([id, label]) => (
          <button key={id} type="button" className="chip-btn press" data-on={tool === id} aria-expanded={tool === id} onClick={() => setTool(tool === id ? null : id)}>{label}</button>
        ))}
      </div>
      {tool === "coverage" && <CoveragePanel repo={repo} />}
      {tool === "changelog" && <Gate feature="changelog"><ChangelogPanel repo={repo} /></Gate>}
      {tool === "pr" && <Gate feature="prComments"><PrCheckPanel repo={repo} /></Gate>}

      {editing && (
        <div className="owner-form">
          <input value={owner.name} placeholder="Owner name or team" onChange={(e) => setOwner({ ...owner, name: e.target.value })} aria-label="Owner name" />
          <input value={owner.slackId} placeholder="Slack member ID" onChange={(e) => setOwner({ ...owner, slackId: e.target.value })} aria-label="Slack member ID" />
          <button type="button" className="btn btn-primary press" disabled={Boolean(busy)} onClick={save}>Save</button>
          <button type="button" className="btn press" onClick={() => setEditing(false)}>Cancel</button>
          {error && <p className="form-error" role="alert">{error}</p>}
        </div>
      )}
    </li>
  );
}

function Gate({ feature, children }: { feature: Feature; children: ReactNode }) {
  const { has } = useStore();
  if (has(feature)) return <>{children}</>;
  return (
    <div className="repo-tool-panel swap-in">
      <p className="muted">{FEATURE_LABEL[feature]} is on {PLANS[planFor(feature)].name}. <button type="button" className="link" onClick={() => go("billing")}>Upgrade</button></p>
    </div>
  );
}

type Coverage = { dirs: { path: string; files: number; documented: number; pct: number }[]; files: number; documented: number; pct: number; pagesRead: number; computedAt: number };

/** Which folders of the code the docs name. */
function CoveragePanel({ repo }: { repo: WithId<Repo> }) {
  const { run, busy, error } = useAction();
  const [data, setData] = useState<Coverage | null>(null);
  const load = (refresh = false) => run<Coverage>("coverage", { repoId: repo.id, refresh }).then((d) => d && setData(d));
  useEffect(() => { load(); }, [repo.id]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="repo-tool-panel swap-in">
      {!data ? <p className="muted">{error ?? "Reading the code and docs…"}</p> : (
        <>
          <p className="cov-head"><b>{data.pct}%</b> of {data.files} source files are named in the docs <span className="muted">· {data.pagesRead} pages read · {agoText(data.computedAt)}</span>
            <button type="button" className="link" disabled={Boolean(busy)} onClick={() => load(true)}>{busy ? "Refreshing…" : "Refresh"}</button></p>
          <ul className="cov-list">
            {data.dirs.slice(0, 12).map((d) => (
              <li key={d.path}>
                <code>{d.path}</code>
                <span className="cov-bar" aria-hidden="true"><span style={{ width: `${d.pct}%` } as CSSProperties} data-low={d.pct < 30} /></span>
                <span className="cov-n">{d.documented}/{d.files}</span>
              </li>
            ))}
          </ul>
          <p className="muted">A file counts when the docs mention its module name, import path or file path. Red folders are where users are most likely on their own.</p>
        </>
      )}
    </div>
  );
}

/** Release notes from what merged since the last release. Copy only: Syncline never writes to product repos. */
function ChangelogPanel({ repo }: { repo: WithId<Repo> }) {
  const { run, busy, error } = useAction();
  const [data, setData] = useState<{ markdown: string; since: string; commits: number } | null>(null);
  const [copied, setCopied] = useState(false);
  return (
    <div className="repo-tool-panel swap-in">
      {!data ? (
        <div className="repo-tool-row">
          <p className="muted">Drafts release notes for {repo.fullName.split("/").pop()} from everything merged since its latest GitHub release (or the last 30 days).</p>
          <button type="button" className="btn btn-primary press" disabled={Boolean(busy)} onClick={() => run<{ markdown: string; since: string; commits: number }>("draftChangelog", { repoId: repo.id }).then((d) => d && setData(d))}>
            {busy ? "Reading the changes…" : "Draft it"}
          </button>
        </div>
      ) : !data.markdown ? (
        <p className="muted">No commits to draft from {data.since}.</p>
      ) : (
        <>
          <p className="muted">Drafted from {data.commits} commits {data.since}. Edit before you publish.</p>
          <pre className="changelog-md">{data.markdown}</pre>
          <div className="repo-tool-row">
            <button type="button" className="btn btn-primary press" onClick={async () => { await navigator.clipboard.writeText(data.markdown); setCopied(true); window.setTimeout(() => setCopied(false), 1600); }}>{copied ? "Copied" : "Copy markdown"}</button>
            <button type="button" className="btn press" onClick={() => setData(null)}>Start over</button>
          </div>
        </>
      )}
      {error && <p className="form-error" role="alert">{error}</p>}
    </div>
  );
}

/** Run the pull-request docs warning by hand (when hosted, it runs on every PR by itself). */
function PrCheckPanel({ repo }: { repo: WithId<Repo> }) {
  const { run, busy, error } = useAction();
  const [n, setN] = useState("");
  const [res, setRes] = useState<{ number: number; found: number } | null>(null);
  return (
    <div className="repo-tool-panel swap-in">
      <form className="repo-tool-row" onSubmit={async (e) => {
        e.preventDefault();
        const num = Number(n);
        const r = await run<{ found: number }>("reviewPr", { repoId: repo.id, number: num });
        if (r) setRes({ number: num, found: r.found });
      }}>
        <p className="muted">Syncline comments on open pull requests that would make docs wrong, before they merge. Check one now:</p>
        <input className="input pr-num" inputMode="numeric" value={n} onChange={(e) => setN(e.target.value.replace(/\D/g, ""))} placeholder="PR #" aria-label="Pull request number" />
        <button type="submit" className="btn btn-primary press" disabled={Boolean(busy) || !n}>{busy ? "Reading the PR…" : "Check"}</button>
      </form>
      {res && (
        <p className="notice swap-in">
          <a className="text-link" href={`https://github.com/${repo.fullName}/pull/${res.number}`} target="_blank" rel="noreferrer">PR #{res.number}</a>{" "}
          {res.found ? `would make ${res.found} docs ${res.found === 1 ? "statement" : "statements"} out of date. Syncline left a comment on it.` : "doesn't make any docs out of date."}
        </p>
      )}
      {error && <p className="form-error" role="alert">{error}</p>}
    </div>
  );
}
