// ⌘K: jump to a page, find a flag, or run an action, from the keyboard.
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useStore } from "../lib/store";
import type { Route } from "./context";
import { FlagDot } from "./ui";
import { CardIcon, FlagIcon, HomeIcon, LayersIcon, LogOutIcon, PlayIcon, PullRequestIcon, SearchIcon, SettingsIcon } from "./icons";

type Item = { id: string; group: string; label: string; hint?: string; icon: ReactNode; run: () => void };

export function CommandMenu({ open, onClose, navigate, openFlag, runCheck, runAudit }: {
  open: boolean;
  onClose: () => void;
  navigate: (r: Route) => void;
  openFlag: (id: string) => void;
  runCheck: () => void;
  runAudit: () => void;
}) {
  const { flags, api } = useStore();
  const [q, setQ] = useState("");
  const [at, setAt] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);

  useEffect(() => {
    if (!open) return;
    setQ("");
    setAt(0);
    requestAnimationFrame(() => input.current?.focus());
  }, [open]);

  const items = useMemo<Item[]>(() => {
    const go = (r: Route) => () => navigate(r);
    const pages: Item[] = [
      { id: "p-overview", group: "Go to", label: "Overview", icon: <HomeIcon size={15} />, run: go("overview") },
      { id: "p-flags", group: "Go to", label: "Flags", icon: <FlagIcon size={15} />, run: go("flags") },
      { id: "p-prs", group: "Go to", label: "Pull requests", icon: <PullRequestIcon size={15} />, run: go("prs") },
      { id: "p-repos", group: "Go to", label: "Repositories", icon: <LayersIcon size={15} />, run: go("repos") },
      { id: "p-settings", group: "Go to", label: "Settings", icon: <SettingsIcon size={15} />, run: go("settings") },
      { id: "p-billing", group: "Go to", label: "Billing", icon: <CardIcon size={15} />, run: go("billing") },
    ];
    const actions: Item[] = [
      { id: "a-run", group: "Actions", label: "Run a check now", icon: <PlayIcon size={13} />, run: runCheck },
      { id: "a-audit", group: "Actions", label: "Run a full audit of every docs page", icon: <PlayIcon size={13} />, run: runAudit },
      { id: "a-out", group: "Actions", label: "Sign out", icon: <LogOutIcon size={15} />, run: () => api?.signOut() },
    ];
    const live = flags
      .filter((f) => f.status === "open" || f.status === "pr_open")
      .map<Item>((f) => ({
        id: `f-${f.id}`, group: "Flags", label: f.title, hint: f.docsPath, icon: <FlagDot status={f.status} size={15} />,
        run: () => { navigate(f.status === "pr_open" ? "prs" : "flags"); openFlag(f.id); },
      }));
    const all = [...live, ...pages, ...actions];
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    return words.length ? all.filter((i) => words.every((w) => `${i.label} ${i.hint ?? ""} ${i.group}`.toLowerCase().includes(w))) : all;
  }, [flags, q, navigate, openFlag, runCheck, runAudit, api]);

  useEffect(() => setAt(0), [q]);
  useEffect(() => {
    list.current?.querySelector(`[data-at="true"]`)?.scrollIntoView({ block: "nearest" });
  }, [at]);

  if (!open) return null;

  const choose = (i: Item | undefined) => {
    if (!i) return;
    onClose();
    i.run();
  };

  let lastGroup = "";
  return (
    <div className="cmd-scrim" onMouseDown={onClose}>
      <div className="cmd" role="dialog" aria-modal="true" aria-label="Command menu" onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setAt((a) => Math.min(items.length - 1, a + 1)); }
          else if (e.key === "ArrowUp") { e.preventDefault(); setAt((a) => Math.max(0, a - 1)); }
          else if (e.key === "Enter") { e.preventDefault(); choose(items[at]); }
          else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); }
        }}>
        <label className="cmd-input">
          <SearchIcon size={16} />
          <input ref={input} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search flags, pages and actions…" aria-label="Search" />
          <kbd>esc</kbd>
        </label>
        <ul ref={list} className="cmd-list" role="listbox">
          {items.length === 0 && <li className="cmd-empty">Nothing matches “{q}”.</li>}
          {items.map((i, n) => {
            const head = i.group !== lastGroup ? (lastGroup = i.group) : null;
            return (
              <li key={i.id} role="presentation">
                {head && <p className="cmd-group">{head}</p>}
                <button type="button" role="option" aria-selected={n === at} data-at={n === at} className="cmd-item" onMouseMove={() => setAt(n)} onClick={() => choose(i)}>
                  <span className="cmd-ic">{i.icon}</span>
                  <span className="cmd-label">{i.label}</span>
                  {i.hint && <span className="cmd-hint">{i.hint}</span>}
                </button>
              </li>
            );
          })}
        </ul>
        <footer className="cmd-foot"><span><kbd>↑</kbd><kbd>↓</kbd> move</span><span><kbd>↵</kbd> open</span><span><kbd>⌘</kbd><kbd>K</kbd> anywhere</span></footer>
      </div>
    </div>
  );
}
