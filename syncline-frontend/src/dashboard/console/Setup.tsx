// First run: choose a plan → install the GitHub app → pick the docs and product repos → watch the first check.
import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import { PLANS } from "@shared/plans";
import type { DocsSite } from "@shared/types";
import { useAction, useStore, go } from "../lib/store";
import { usePlanPicker } from "../lib/plans";
import { Mark } from "../components/ui";
import { PlanGrid } from "./pages/Billing";
import { RunSteps, runSummary } from "./RunLog";
import { Avatar } from "./ui";
import { ArrowRightIcon, BookIcon, CheckIcon, CloseIcon, LockIcon, LogOutIcon, PullRequestIcon } from "./icons";
import "./console.css";
import "./syncline.css";

type GhRepo = { id: string; fullName: string; defaultBranch: string; private: boolean };

const STEPS = [
  { title: "Choose a plan", sub: "Launch prices, billed every 3 months" },
  { title: "Connect GitHub", sub: "Install the Syncline app" },
  { title: "Pick your repos", sub: "Your docs, the code they describe, and your Claude key" },
  { title: "First check", sub: "See what's out of date" },
];

export function GithubMark({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M12 .5a11.5 11.5 0 0 0-3.64 22.41c.58.1.79-.25.79-.56v-2c-3.2.7-3.88-1.37-3.88-1.37-.52-1.33-1.28-1.69-1.28-1.69-1.05-.71.08-.7.08-.7 1.16.08 1.77 1.19 1.77 1.19 1.03 1.77 2.7 1.26 3.36.96.1-.75.4-1.26.73-1.55-2.55-.29-5.24-1.28-5.24-5.68 0-1.26.45-2.28 1.19-3.09-.12-.29-.52-1.46.11-3.05 0 0 .97-.31 3.17 1.18a11 11 0 0 1 5.77 0c2.2-1.49 3.17-1.18 3.17-1.18.63 1.59.23 2.76.11 3.05.74.81 1.19 1.83 1.19 3.09 0 4.41-2.69 5.38-5.25 5.67.41.36.78 1.06.78 2.14v3.17c0 .31.21.67.8.56A11.5 11.5 0 0 0 12 .5Z" />
    </svg>
  );
}

function SparkIcon() {
  return (
    <svg width={15} height={15} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinejoin="round" aria-hidden="true">
      <path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z" />
    </svg>
  );
}

export function Setup({ route }: { route: string }) {
  const { w, user, api } = useStore();
  if (!w) return null;
  const active = w.planStatus === "active" || w.plan === "enterprise";
  const ready = active && Boolean(w.githubInstallationId) && w.docsSites.length > 0;
  const step = !active ? 0 : !w.githubInstallationId ? 1 : !ready || route === "edit-repos" ? 2 : 3;

  return (
    <div className="obsidian-analytics-dashboard syncline-console setup-root" data-variant="floating" style={{ "--accent": "#FF5A1F" } as CSSProperties}>
      <div className="setup">
        <aside className="setup-side">
          <a className="setup-brand" href="/"><Mark size={24} /><span>syncline</span></a>
          <ol className="setup-steps">
            {STEPS.map((s, i) => (
              <li key={s.title} data-state={i < step ? "done" : i === step ? "on" : "todo"}>
                <span className="setup-step-n">{i < step ? <CheckIcon size={13} strokeWidth={2.6} /> : i + 1}</span>
                <span className="setup-step-text"><b>{s.title}</b><small>{s.sub}</small></span>
              </li>
            ))}
          </ol>
          <div className="setup-side-foot">
            <Avatar src={user?.photoURL} name={user?.name} size={32} />
            <span className="setup-user"><b>{user?.name}</b><small>{user?.email}</small></span>
            <button type="button" className="icon-btn press has-tip tip-up" data-tip="Sign out" aria-label="Sign out" onClick={() => api?.signOut()}><LogOutIcon size={15} /></button>
          </div>
        </aside>
        <main className="setup-main">
          <div key={step} className="setup-content page">
            {step === 0 && <ChoosePlan />}
            {step === 1 && <ConnectGithub />}
            {step === 2 && <PickRepos editing={ready} />}
            {step === 3 && <FirstCheck />}
          </div>
        </main>
      </div>
    </div>
  );
}

function Head({ kicker, title, sub }: { kicker: string; title: string; sub: string }) {
  return (
    <header className="setup-head enter" style={{ "--i": 1 } as CSSProperties}>
      <p className="setup-kicker">{kicker}</p>
      <h1 className="setup-title">{title}</h1>
      <p className="setup-sub">{sub}</p>
    </header>
  );
}

function ChoosePlan() {
  const picker = usePlanPicker();
  if (picker.waiting && !picker.active) {
    return (
      <div className="setup-wait">
        <span className="spinner" aria-hidden="true" />
        <p className="setup-title">Confirming your payment…</p>
        <p className="setup-sub">This takes a few seconds.</p>
        {picker.error && <p className="form-error">{picker.error}</p>}
      </div>
    );
  }
  return (
    <>
      <Head kicker="Step 1 of 4" title="Pick a plan to start" sub="Every plan checks your docs every day and opens the fixes as pull requests you approve. Cancel anytime." />
      <PlanGrid picker={picker} base={2} />
    </>
  );
}

function ConnectGithub() {
  const { api, workspaceId } = useStore();
  const { run, busy, error } = useAction();
  const slug = import.meta.env.VITE_GITHUB_APP_SLUG || "syncline";
  const url = `https://github.com/apps/${slug}/installations/new?state=${encodeURIComponent(workspaceId ?? "")}`;
  return (
    <>
      <Head kicker="Step 2 of 4" title="Connect GitHub" sub="Install the Syncline app on the account or organization that owns your code and your docs. You choose which repos it can see." />

      <div className="gh-flow card enter" style={{ "--i": 2 } as CSSProperties} aria-hidden="true">
        <div className="gh-node"><span className="gh-node-ic"><GithubMark size={22} /></span><b>Your repos</b><small>a PR is merged</small></div>
        <span className="gh-wire"><i /></span>
        <div className="gh-node gh-node-core"><span className="gh-node-ic"><Mark size={30} /></span><b>Syncline</b><small>finds pages it broke</small></div>
        <span className="gh-wire"><i /></span>
        <div className="gh-node"><span className="gh-node-ic gh-node-pr"><PullRequestIcon size={20} /></span><b>Fix PR</b><small>on your docs repo</small></div>
      </div>

      <ul className="gh-perms enter" style={{ "--i": 3 } as CSSProperties}>
        <li><span className="gh-perm-ic"><BookIcon size={15} /></span><span><b>Contents · read and write</b><small>Reads code changes and docs pages. Writes only to its own fix branches, never to main.</small></span></li>
        <li><span className="gh-perm-ic"><PullRequestIcon size={15} /></span><span><b>Pull requests · read and write</b><small>Opens each fix as a pull request for you to review, and sees when it's merged.</small></span></li>
        <li><span className="gh-perm-ic"><LockIcon size={15} /></span><span><b>Only the repos you pick</b><small>Change or remove access anytime from GitHub's settings.</small></span></li>
      </ul>

      <div className="setup-actions enter" style={{ "--i": 4 } as CSSProperties}>
        {api?.demo ? (
          <button type="button" className="btn btn-gh press" disabled={Boolean(busy)} onClick={() => run("linkGithub", { installationId: 1, code: "demo" })}>
            <GithubMark /> {busy ? "Connecting…" : "Connect GitHub (sample data)"}
          </button>
        ) : (
          <a className="btn btn-gh press" href={url}><GithubMark /> Install on GitHub <ArrowRightIcon size={14} /></a>
        )}
        <p className="setup-note">GitHub brings you back here when it's done.</p>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
    </>
  );
}

type Preview = { folder: string; pages: number; sample: string[] };

/** Asks the server which docs pages it would read in a repo, and remembers the answers. */
function useDocsPreview() {
  const { api, workspaceId } = useStore();
  const [cache, setCache] = useState<Record<string, Preview | "loading" | "error">>({});
  const asked = useRef(new Set<string>());
  const get = useCallback((repo: string, path?: string) => {
    const key = `${repo}|${path ?? "*"}`;
    if (asked.current.has(key)) return;
    asked.current.add(key);
    setCache((c) => ({ ...c, [key]: "loading" }));
    api?.call<Preview>("previewDocs", { workspaceId, repo, ...(path !== undefined ? { path } : {}) })
      .then((r) => setCache((x) => ({ ...x, [key]: r, ...(path === undefined ? { [`${repo}|${r.folder}`]: r } : {}) })))
      .catch(() => { asked.current.delete(key); setCache((x) => ({ ...x, [key]: "error" })); });
  }, [api, workspaceId]);
  const read = (repo: string, path?: string) => cache[`${repo}|${path ?? "*"}`];
  return { get, read };
}

function PagesFound({ p }: { p: Preview | "loading" | "error" | undefined }) {
  if (!p || p === "loading") return <span className="pages-found" data-state="loading"><span className="spinner" aria-hidden="true" /> Looking for docs…</span>;
  if (p === "error") return <span className="pages-found" data-state="none">Couldn't read this repo.</span>;
  if (!p.pages) return <span className="pages-found" data-state="none">No docs pages here. Try another folder.</span>;
  return (
    <span className="pages-found" data-state="ok" title={p.sample.join("\n")}>
      <CheckIcon size={12} strokeWidth={2.6} /> {p.pages} {p.pages === 1 ? "page" : "pages"} · {p.sample.slice(0, 3).join(", ")}{p.pages > 3 ? "…" : ""}
    </span>
  );
}

function PickRepos({ editing = false }: { editing?: boolean }) {
  const { w, repos: watched } = useStore();
  const { run, busy, error, setError } = useAction();
  const preview = useDocsPreview();
  const [all, setAll] = useState<GhRepo[] | null>(null);
  const existing = w?.docsSites ?? [];
  const webBefore = existing.find((s) => !s.repo);
  const separateBefore = !webBefore && existing.some((s) => !watched.some((r) => r.fullName === s.repo));
  const [mode, setMode] = useState<"same" | "separate" | "site">(webBefore ? "site" : existing.length && separateBefore ? "separate" : "same");
  const [siteUrl, setSiteUrl] = useState(webBefore?.baseUrl ?? "");
  const [sitePreview, setSitePreview] = useState<{ url: string; state: "loading" | "error" | Preview; msg?: string } | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set(watched.map((r) => r.id)));
  const [folders, setFolders] = useState<Record<string, string>>(() => Object.fromEntries(existing.map((s) => [s.repo, s.path])));
  const [site, setSite] = useState<DocsSite | null>(separateBefore ? existing[0] : null);
  const [q, setQ] = useState("");
  const [aiKey, setAiKey] = useState("");
  const hasAi = Boolean(w?.settings.ownAiKey);
  const plan = PLANS[w!.plan];

  useEffect(() => {
    run<{ repos: GhRepo[] }>("listRepos").then((r) => r && setAll(r.repos));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const chosen = (all ?? []).filter((r) => picked.has(r.id));
  const full = picked.size >= plan.repos;

  // Suggest the docs folder for each picked repo (same-repo docs) or for the docs repo.
  useEffect(() => {
    if (mode === "same") for (const r of chosen) if (folders[r.fullName] === undefined) preview.get(r.fullName);
    if (mode === "separate" && site && folders[site.repo] === undefined) preview.get(site.repo);
  }, [mode, chosen.map((r) => r.id).join(), site?.repo]); // eslint-disable-line react-hooks/exhaustive-deps
  const folderOf = (repo: string) => {
    if (folders[repo] !== undefined) return folders[repo];
    const p = preview.read(repo);
    return p && typeof p === "object" ? p.folder : undefined;
  };
  const pagesOf = (repo: string) => {
    const f = folderOf(repo);
    if (f === undefined) return preview.read(repo);
    return preview.read(repo, f) ?? (preview.read(repo) && typeof preview.read(repo) === "object" && (preview.read(repo) as Preview).folder === f ? preview.read(repo) : undefined);
  };
  const setFolder = (repo: string, f: string) => {
    setFolders((x) => ({ ...x, [repo]: f }));
  };
  useEffect(() => {
    const t = window.setTimeout(() => { for (const [repo, f] of Object.entries(folders)) preview.get(repo, f); }, 450);
    return () => window.clearTimeout(t);
  }, [folders]); // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = (id: string) => {
    setError(null);
    const next = new Set(picked);
    if (next.has(id)) next.delete(id);
    else if (!full) next.add(id);
    setPicked(next);
  };

  // Find the pages on a published docs site as its URL is typed.
  useEffect(() => {
    const url = siteUrl.trim().replace(/\/+$/, "");
    if (mode !== "site" || !/^https:\/\/[^/\s]+\.[^/\s]+/.test(url)) return setSitePreview(null);
    const t = window.setTimeout(() => {
      setSitePreview({ url, state: "loading" });
      run<{ pages: number; sample: string[] }>("previewSite", { url }).then((r) =>
        setSitePreview(r ? { url, state: { folder: "", pages: r.pages, sample: r.sample } } : { url, state: "error" }));
    }, 600);
    return () => window.clearTimeout(t);
  }, [siteUrl, mode]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = async () => {
    if (!chosen.length) return setError("Pick at least one repo.");
    let sites: DocsSite[];
    let siteFor: (r: GhRepo) => string;
    if (mode === "same") {
      sites = chosen.map((r) => ({ id: `site-${r.id}`, repo: r.fullName, branch: r.defaultBranch, path: folderOf(r.fullName) ?? "", baseUrl: "" }));
      siteFor = (r) => `site-${r.id}`;
    } else if (mode === "site") {
      const url = siteUrl.trim().replace(/\/+$/, "");
      if (!/^https:\/\//.test(url)) return setError("Enter your docs site's address, starting with https://");
      sites = [{ id: "site-web", repo: "", branch: "", path: "", baseUrl: url }];
      siteFor = () => "site-web";
    } else {
      if (!site) return setError("Choose the repo your docs live in.");
      sites = [{ ...site, path: folderOf(site.repo) ?? site.path }];
      siteFor = () => site.id;
    }
    if (!hasAi) {
      const k = aiKey.trim();
      if (!k) return setError("Add your Anthropic API key so Syncline can run the check.");
      if ((await run("saveSettings", { anthropicKey: k })) === undefined) return;
      setAiKey("");
    }
    go("start");
    const repos = chosen.map((r) => ({ id: r.id, fullName: r.fullName, defaultBranch: r.defaultBranch, docsSiteId: siteFor(r) }));
    // The first check of a new workspace is a full audit, so drift from before Syncline shows up too.
    if (await run("saveSetup", { repos, docsSites: sites })) await run("runNow", w?.auditedAt ? {} : { mode: "audit" });
  };

  if (!all) {
    return (
      <div className="setup-wait">
        {error ? <p className="form-error" role="alert">{error}</p> : <><span className="spinner" aria-hidden="true" /><p className="setup-sub">Loading your repos from GitHub…</p></>}
      </div>
    );
  }
  if (!all.length) {
    return (
      <>
        <Head kicker="Step 3 of 4" title="No repos yet" sub="The Syncline app can't see any repos. Give it access on GitHub, then come back." />
        <a className="btn btn-gh press" href={`https://github.com/apps/${import.meta.env.VITE_GITHUB_APP_SLUG || "syncline"}/installations/new`}><GithubMark /> Choose repos on GitHub</a>
      </>
    );
  }

  const shown = all.filter((r) => !q || r.fullName.toLowerCase().includes(q.toLowerCase()));
  const docsCandidates = all;

  return (
    <>
      <Head kicker="Step 3 of 4" title="Pick your repos" sub="Choose the code Syncline should watch, and show it where the docs for that code live." />

      <section className="setup-card-plain enter" style={{ "--i": 2 } as CSSProperties}>
        <h2 className="setup-card-title"><BookIcon size={15} /> Where are your docs?</h2>
        <div className="docs-mode" role="radiogroup" aria-label="Where your docs are">
          <button type="button" role="radio" aria-checked={mode === "same"} className="docs-mode-opt press" data-on={mode === "same"} onClick={() => setMode("same")}>
            <b>In my code repos</b><small>A README, a docs/ folder, or .md files next to the code. Most projects.</small>
          </button>
          <button type="button" role="radio" aria-checked={mode === "separate"} className="docs-mode-opt press" data-on={mode === "separate"} onClick={() => setMode("separate")}>
            <b>In a separate docs repo</b><small>One repo builds your docs site, for several code repos.</small>
          </button>
          <button type="button" role="radio" aria-checked={mode === "site"} className="docs-mode-opt press" data-on={mode === "site"} onClick={() => setMode("site")}>
            <b>A published docs site</b><small>Mintlify, ReadMe, GitBook… read by URL. Fixes are copied, not PR'd.</small>
          </button>
        </div>
      </section>

      {mode === "separate" && (
        <section className="card setup-card enter" style={{ "--i": 2.5 } as CSSProperties}>
          <div className="docs-row">
            <label className="field">
              <span>Docs repo</span>
              <select className="select" value={site?.repo ?? ""} onChange={(e) => {
                const r = all.find((x) => x.fullName === e.target.value);
                setSite(r ? { id: "site-docs", repo: r.fullName, branch: r.defaultBranch, path: "", baseUrl: site?.baseUrl ?? "" } : null);
              }}>
                <option value="" disabled>Choose a repo…</option>
                {docsCandidates.map((r) => <option key={r.id} value={r.fullName}>{r.fullName}</option>)}
              </select>
            </label>
            <label className="field">
              <span>Docs folder <em>empty = whole repo</em></span>
              <input className="input" value={site ? folderOf(site.repo) ?? "" : ""} disabled={!site} onChange={(e) => site && setFolder(site.repo, e.target.value)} placeholder="docs" />
            </label>
            <label className="field">
              <span>Public URL <em>optional</em></span>
              <input className="input" value={site?.baseUrl ?? ""} disabled={!site} onChange={(e) => site && setSite({ ...site, baseUrl: e.target.value })} placeholder="https://docs.example.com" />
            </label>
          </div>
          {site && <PagesFound p={pagesOf(site.repo)} />}
        </section>
      )}

      {mode === "site" && (
        <section className="card setup-card enter" style={{ "--i": 2.5 } as CSSProperties}>
          <label className="field">
            <span>Docs site address</span>
            <input className="input" type="url" value={siteUrl} onChange={(e) => { setSiteUrl(e.target.value); setError(null); }} placeholder="https://docs.example.com" />
          </label>
          {sitePreview && (sitePreview.state === "error"
            ? <span className="pages-found" data-state="none">{error ?? "Couldn't read that site."}</span>
            : <PagesFound p={sitePreview.state} />)}
        </section>
      )}

      <section className="setup-card-plain enter" style={{ "--i": 3 } as CSSProperties}>
        <h2 className="setup-card-title">
          <GithubMark size={15} /> {mode === "same" ? "Repos to watch" : "Code repos to check against those docs"}
          <span className="repo-meter" data-full={full}>{picked.size} of {plan.repos === Infinity ? "unlimited" : plan.repos}</span>
        </h2>

        {mode === "same" && chosen.length > 0 && (
          <ul className="picked-list">
            {chosen.map((r) => (
              <li key={r.id} className="picked-row">
                <span className="picked-name"><small>{r.fullName.split("/")[0]}/</small>{r.fullName.split("/")[1]}</span>
                <label className="picked-folder">
                  <span>Docs folder</span>
                  <input className="input" value={folderOf(r.fullName) ?? ""} onChange={(e) => setFolder(r.fullName, e.target.value)} placeholder="whole repo" aria-label={`Docs folder in ${r.fullName}`} />
                </label>
                <PagesFound p={pagesOf(r.fullName)} />
                <button type="button" className="icon-btn press" aria-label={`Remove ${r.fullName}`} onClick={() => toggle(r.id)}><CloseIcon size={13} /></button>
              </li>
            ))}
          </ul>
        )}

        {all.length > 9 && (
          <label className="repo-search">
            <input className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Search ${all.length} repos…`} aria-label="Search repos" />
          </label>
        )}
        <div className="repo-pick-grid">
          {shown.map((r, i) => {
            const on = picked.has(r.id);
            return (
              <button key={r.id} type="button" className="repo-pick press" data-on={on} disabled={!on && full} onClick={() => toggle(r.id)} aria-pressed={on} style={{ "--row": Math.min(i, 20) } as CSSProperties}>
                <span className="repo-pick-box">{on && <CheckIcon size={12} strokeWidth={2.8} />}</span>
                <span className="repo-pick-name"><small>{r.fullName.split("/")[0]}/</small>{r.fullName.split("/")[1]}</span>
                {r.private && <LockIcon size={13} className="repo-pick-lock" />}
              </button>
            );
          })}
        </div>
        {full && plan.repos !== Infinity && <p className="notice">You've picked all {plan.repos} repos on {plan.name}. Upgrade later in Billing to watch more.</p>}
      </section>

      <section className="setup-card-plain enter" style={{ "--i": 3.5 } as CSSProperties}>
        <h2 className="setup-card-title">
          <SparkIcon /> Your Claude API key
          {hasAi && <span className="ok-chip"><CheckIcon size={12} strokeWidth={2.6} /> Connected</span>}
        </h2>
        {hasAi ? (
          <p className="setup-sub">Checks and fixes run on your Anthropic key. Change it any time in Settings → AI.</p>
        ) : (
          <>
            <p className="setup-sub">Syncline runs on your own Anthropic account, so AI usage is billed to you with your own limits. Create a key at <a className="text-link" href="https://platform.claude.com/settings/keys" target="_blank" rel="noreferrer">platform.claude.com → API keys</a>. It's kept on the server only, never shown again.</p>
            <input className="input ai-key-input" type="password" autoComplete="off" spellCheck={false} value={aiKey} onChange={(e) => { setAiKey(e.target.value); setError(null); }} placeholder="sk-ant-…" aria-label="Anthropic API key" />
          </>
        )}
      </section>

      <div className="setup-actions enter" style={{ "--i": 4 } as CSSProperties}>
        <button type="button" className="btn btn-run btn-lg press" disabled={Boolean(busy)} onClick={save}>
          {busy === "saveSettings" ? "Checking your key…" : busy === "saveSetup" ? "Saving…" : busy === "runNow" ? "Starting the check…" : <>{editing ? "Save and run a check" : "Save and run the first check"} <ArrowRightIcon size={14} /></>}
        </button>
        {editing && <button type="button" className="btn btn-lg press" disabled={Boolean(busy)} onClick={() => go("repos")}>Cancel</button>}
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
    </>
  );
}

function FirstCheck() {
  const { runs, repos } = useStore();
  const run = runs[0];
  const done = Boolean(run?.finishedAt);
  return (
    <>
      <Head kicker="Step 4 of 4" title={done ? (run?.error ? "The check hit a problem" : "Your first check is done") : "Running your first check"}
        sub={done ? (runSummary(run!) ?? "") : run?.trigger === "audit"
          ? `Syncline is comparing every docs page with the code in ${repos.length} ${repos.length === 1 ? "repo" : "repos"} as it is today. This takes a few minutes.`
          : `Syncline is reading the last two weeks of changes in ${repos.length} ${repos.length === 1 ? "repo" : "repos"} and comparing them with your docs. This takes a minute or two.`} />
      <section className="card setup-card first-check enter" data-done={done} style={{ "--i": 2 } as CSSProperties}>
        {run ? <RunSteps run={run} /> : <p className="setup-sub">Starting…</p>}
        {!done && <div className="run-log-bar" aria-hidden="true"><span /></div>}
      </section>
      <div className="setup-actions enter" style={{ "--i": 3 } as CSSProperties}>
        <button type="button" className={`btn btn-lg press ${done ? "btn-run" : ""}`} onClick={() => go(run && run.flagsFound ? "flags" : "overview")}>
          {done ? (run?.flagsFound ? "See what needs a fix" : "Open your dashboard") : "Go to the dashboard while it runs"} <ArrowRightIcon size={14} />
        </button>
      </div>
    </>
  );
}
