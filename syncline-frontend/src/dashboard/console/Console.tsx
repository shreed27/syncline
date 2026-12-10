// The signed-in dashboard: a rail on the left, the page in the middle, and the selected flag in a panel on the right.
// Layout follows the dashboard's own width (container queries in console.css).
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";
import { PLANS, type PlanId } from "@shared/plans";
import { useAction, useStore, go } from "../lib/store";
import { Mark } from "../components/ui";
import { ConsoleContext, type Route } from "./context";
import { FlagPanel, type Phase } from "./FlagPanel";
import { CardIcon, FlagIcon, HomeIcon, LayersIcon, PanelIcon, PlayIcon, PullRequestIcon, SearchIcon, SettingsIcon } from "./icons";
import { CommandMenu } from "./CommandMenu";
import { RunLog } from "./RunLog";
import { Avatar } from "./ui";
import { OverviewPage } from "./pages/Overview";
import { FlagsPage } from "./pages/Flags";
import { ReposPage } from "./pages/Repos";
import { SettingsPage } from "./pages/Settings";
import { BillingPage } from "./pages/Billing";
import "./console.css";
import "./syncline.css";

const OVERLAY_WIDTH = 1180;
const COMPACT_WIDTH = 760;
const EXIT_MS = 150;

const NAV = [
  { route: "overview", label: "Overview", Icon: HomeIcon },
  { route: "flags", label: "Flags", Icon: FlagIcon },
  { route: "prs", label: "Pull requests", Icon: PullRequestIcon },
  { route: "repos", label: "Repositories", Icon: LayersIcon },
  { route: "settings", label: "Settings", Icon: SettingsIcon },
  { route: "billing", label: "Billing", Icon: CardIcon },
] as const satisfies readonly { route: Route; label: string; Icon: typeof HomeIcon }[];

/** Pages that list flags keep the flag panel beside them. */
const WITH_PANEL: Route[] = ["overview", "flags", "prs"];

function useContainerWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState<number | null>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(el.clientWidth);
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

export function Console({ route }: { route: Route }) {
  const { w, user, flags, runs, api } = useStore();
  const { run, busy, error: runError, setError: setRunError } = useAction();
  const { workspaceId } = useStore();
  const [cmdOpen, setCmdOpen] = useState(false);

  // Fix PRs merged or closed on GitHub show up here without waiting for the next check:
  // ask GitHub on open, on route change, when the tab regains focus, and every minute while any PR is waiting.
  const waitingPrs = flags.some((f) => f.status === "pr_open");
  useEffect(() => {
    if (!api || !workspaceId || !waitingPrs) return;
    const sync = () => { if (document.visibilityState === "visible") api.call("syncPrs", { workspaceId }).catch(() => {}); };
    sync();
    const t = window.setInterval(sync, 60_000);
    window.addEventListener("focus", sync);
    return () => { window.clearInterval(t); window.removeEventListener("focus", sync); };
  }, [api, workspaceId, waitingPrs, route]);
  const [logFor, setLogFor] = useState<number | null>(null);
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const [rootRef, width] = useContainerWidth();

  const focus = new URLSearchParams(window.location.hash.split("?")[1] ?? "").get("f");
  const firstOpen = flags.find((f) => f.status === "open")?.id ?? flags[0]?.id ?? null;
  const [selected, setSelected] = useState<string | null>(focus);
  const [shown, setShown] = useState<string | null>(focus);
  const [phase, setPhase] = useState<Phase>("in");
  const [panelOpen, setPanelOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [navOpen, setNavOpen] = useState(false);
  const [booted, setBooted] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const scrollRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLElement>(null);
  const reopenRef = useRef<HTMLButtonElement>(null);
  const hideRef = useRef<HTMLButtonElement>(null);

  // Show the first open flag until someone picks one.
  useEffect(() => {
    if (selected === null && firstOpen) {
      setSelected(firstOpen);
      setShown(firstOpen);
    }
  }, [firstOpen, selected]);

  const overlay = width !== null && width <= OVERLAY_WIDTH;
  const compact = width !== null && width <= COMPACT_WIDTH;
  const layout = useRef({ overlay, compact });
  useEffect(() => {
    layout.current = { overlay, compact };
  }, [overlay, compact]);

  const shownFlag = flags.find((f) => f.id === shown) ?? null;
  const panelHere = WITH_PANEL.includes(route) && Boolean(shownFlag);
  const detailsVisible = panelHere && (overlay ? panelOpen : !collapsed);
  const navFloating = compact && navOpen;

  useEffect(() => {
    const t = window.setTimeout(() => setBooted(true), 900);
    return () => window.clearTimeout(t);
  }, []);

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = 0;
    if (layout.current.overlay) setPanelOpen(false);
  }, [route]);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdOpen((o) => !o);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // The check log follows the newest run: it opens when one starts and closes a while after it ends.
  const latest = runs[0];
  useEffect(() => {
    if (!latest) return;
    if (!latest.finishedAt) setLogFor(latest.startedAt);
    else if (logFor === latest.startedAt) {
      const t = window.setTimeout(() => setLogFor(null), 9000);
      return () => window.clearTimeout(t);
    }
  }, [latest?.startedAt, latest?.finishedAt]); // eslint-disable-line react-hooks/exhaustive-deps

  const runCheck = useCallback(async (mode?: "audit") => {
    setRunError(null);
    const ok = await run("runNow", mode ? { mode } : {});
    if (!ok) setLogFor(-1);
  }, [run, setRunError]);

  const navigate = useCallback((next: Route) => {
    go(next);
    if (layout.current.compact) setNavOpen(false);
  }, []);

  const hideDetails = useCallback(() => {
    const hadFocus = panelRef.current?.contains(document.activeElement) ?? false;
    if (layout.current.overlay) setPanelOpen(false);
    else setCollapsed(true);
    if (hadFocus) requestAnimationFrame(() => reopenRef.current?.focus({ preventScroll: true }));
  }, []);

  function showDetails() {
    if (layout.current.overlay) setPanelOpen(true);
    else setCollapsed(false);
    requestAnimationFrame(() => hideRef.current?.focus({ preventScroll: true }));
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key !== "Escape" || event.defaultPrevented) return;
    if (overlay && panelOpen) hideDetails();
    else if (navFloating) setNavOpen(false);
    else return;
    event.preventDefault();
  }

  const ctx = useMemo(() => {
    function openFlag(id: string) {
      setSelected(id);
      if (layout.current.overlay) setPanelOpen(true);
      else setCollapsed(false);
      window.clearTimeout(timer.current);
      if (id === shown) {
        setPhase("in");
        return;
      }
      setPhase("out");
      timer.current = window.setTimeout(() => {
        setShown(id);
        setPhase("pre");
        requestAnimationFrame(() => requestAnimationFrame(() => setPhase("in")));
      }, EXIT_MS);
    }
    return { uid, selected, openFlag, navigate, runCheck };
  }, [uid, selected, shown, navigate, runCheck]);

  if (!w) return null;

  const activeIndex = NAV.findIndex((item) => item.route === route);
  const title = NAV[activeIndex]?.label ?? "";
  const open = flags.filter((f) => f.status === "open").length;
  const prs = flags.filter((f) => f.status === "pr_open").length;
  const running = Boolean(runs[0] && !runs[0].finishedAt);
  const navId = `${uid}-nav`;
  const detailsId = `${uid}-details`;
  const badge: Partial<Record<Route, number>> = { flags: open, prs };

  const page: Record<Route, ReactNode> = {
    overview: <OverviewPage />,
    flags: <FlagsPage key="flags" />,
    prs: <FlagsPage key="prs" prsOnly />,
    repos: <ReposPage />,
    settings: <SettingsPage />,
    billing: <BillingPage />,
  };

  return (
    <ConsoleContext value={ctx}>
      <div ref={rootRef} className="obsidian-analytics-dashboard syncline-console" data-compact={compact} data-variant="floating" style={{ "--accent": "#FF5A1F" } as CSSProperties} onKeyDown={onKeyDown}>
        <div className="window" data-panel-open={panelOpen && panelHere} data-collapsed={collapsed || !panelHere} data-nav-open={navOpen} data-scrim={(overlay && panelOpen && panelHere) || navFloating} data-booted={booted}>
          <nav id={navId} className="rail" aria-label="Primary" data-expanded={navOpen}>
            <button type="button" className="rail-brand press" aria-label="Syncline overview" onClick={() => navigate("overview")}>
              <span className="rail-logo-custom"><Mark size={21} /></span>
              <span className="rail-label rail-brand-name" aria-hidden="true">syncline</span>
            </button>

            <div className="rail-nav" style={{ "--active": Math.max(0, activeIndex) } as CSSProperties}>
              <span className="rail-indicator" aria-hidden="true" data-hidden={activeIndex < 0} />
              <ul className="rail-list">
                {NAV.map(({ route: target, label, Icon }, i) => {
                  const active = i === activeIndex;
                  const n = badge[target];
                  return (
                    <li key={target}>
                      <button type="button" className="rail-btn press has-tip tip-right" data-tip={n ? `${label} · ${n}` : label} aria-label={n ? `${label}, ${n}` : label} aria-current={active ? "page" : undefined} data-active={active} onClick={() => navigate(target)}>
                        <Icon size={19} strokeWidth={1.7} className="rail-icon" />
                        {n ? <span className="rail-count" aria-hidden="true">{n}</span> : null}
                        <span className="rail-label" aria-hidden="true">{label}</span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>

            <button type="button" className="rail-account press has-tip tip-right" data-tip={`${user?.name ?? "You"} · Settings`} aria-label={`${user?.name ?? "You"}, settings`} onClick={() => navigate("settings")}>
              <Avatar src={user?.photoURL} name={user?.name} size={22} className="rail-icon" />
              <span className="rail-label rail-account-text" aria-hidden="true">
                <span className="rail-account-name">{user?.name}</span>
                <span className="rail-account-mail">{user?.email}</span>
              </span>
            </button>
          </nav>

          <main className="main">
            <header className="main-bar enter" style={{ "--i": 0 } as CSSProperties}>
              <button type="button" className="icon-btn press has-tip tip-below" data-tip={navOpen ? "Collapse sidebar" : "Expand sidebar"} aria-label="Sidebar" aria-expanded={navOpen} aria-controls={navId} onClick={() => setNavOpen((o) => !o)}>
                <PanelIcon side="left" open={navOpen} size={15} />
              </button>
              <span className="main-bar-title">
                <span key={title} className="swap-in">{title}</span>
              </span>
              <span className="bar-actions">
                <button type="button" className="search-chip press" onClick={() => setCmdOpen(true)} aria-label="Search, Command K">
                  <SearchIcon size={13} /><span className="search-chip-text">Search</span><kbd>⌘K</kbd>
                </button>
                <button type="button" className="plan-chip press" data-plan={w.plan} onClick={() => navigate("billing")}>{PLANS[w.plan].name}</button>
                <button type="button" className="btn btn-run press" disabled={running || Boolean(busy)} onClick={() => runCheck()} data-running={running}>
                  {running ? <span className="run-dot" aria-hidden="true" /> : <PlayIcon size={12} />}
                  {running ? "Checking…" : "Run check"}
                </button>
              </span>
              {panelHere && (
                <button ref={reopenRef} type="button" className="icon-btn press has-tip tip-below tip-end details-reopen" data-tip="Show flag" data-visible={!detailsVisible} inert={detailsVisible} aria-label="Show flag" aria-expanded={detailsVisible} aria-controls={detailsId} onClick={showDetails}>
                  <PanelIcon side="right" size={15} />
                </button>
              )}
            </header>
            {running && <div className="run-progress" aria-hidden="true"><span /></div>}
            <div className="main-scroll" ref={scrollRef}>
              <div key={route} className="page">{page[route]}</div>
            </div>
          </main>

          {shownFlag && <FlagPanel flag={shownFlag} phase={phase} open={panelOpen && panelHere} visible={detailsVisible} panelRef={panelRef} hideRef={hideRef} onHide={hideDetails} />}
          <button type="button" className="scrim" aria-label="Close panel" tabIndex={-1} onMouseDown={(e) => e.preventDefault()} onClick={() => { if (panelOpen) hideDetails(); if (layout.current.compact) setNavOpen(false); }} />
        </div>
        {logFor !== null && (
          <RunLog run={logFor === -1 ? undefined : latest} error={logFor === -1 ? runError : null} onClose={() => { setLogFor(null); setRunError(null); }} />
        )}
        <CommandMenu open={cmdOpen} onClose={() => setCmdOpen(false)} navigate={navigate} openFlag={ctx.openFlag} runCheck={() => runCheck()} runAudit={() => runCheck("audit")} />
        {api?.demo && <PreviewBar />}
      </div>
    </ConsoleContext>
  );
}

/** Sample-data mode: switch plans to see what each one unlocks. */
function PreviewBar() {
  const { w, api } = useStore();
  const { run } = useAction();
  return (
    <div className="preview-bar" role="region" aria-label="Preview controls">
      <span><b>{api?.preview ? "Preview" : "Demo"}</b> · sample data</span>
      {(["starter", "team", "business", "none"] as PlanId[]).map((p) => (
        <button key={p} type="button" className="press" data-on={w?.plan === p} onClick={async () => { await run("demoSetPlan", { plan: p }); go(p === "none" ? "start" : "overview"); }}>
          {p === "none" ? "New user" : PLANS[p].name}
        </button>
      ))}
    </div>
  );
}
