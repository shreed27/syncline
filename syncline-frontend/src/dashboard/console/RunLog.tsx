// A check, step by step: the steps follow the time since it started, and the result comes from the run itself.
import { useEffect, useState, type CSSProperties } from "react";
import type { Run } from "@shared/types";
import { CheckIcon, CloseIcon } from "./icons";

const STEPS: { at: number; label: string }[] = [
  { at: 0, label: "Reading what changed in your repos" },
  { at: 4, label: "Picking the docs pages each change could touch" },
  { at: 11, label: "Comparing the code with your docs" },
  { at: 28, label: "Checking every quote against the page" },
  { at: 42, label: "Writing the exact fixes" },
];

function useNow(on: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!on) return;
    const t = window.setInterval(() => setNow(Date.now()), 250);
    return () => window.clearInterval(t);
  }, [on]);
  return now;
}

export function RunSteps({ run }: { run: Run }) {
  const done = Boolean(run.finishedAt);
  const now = useNow(!done);
  const secs = ((done ? run.finishedAt! : now) - run.startedAt) / 1000;
  const current = done && !run.error ? STEPS.length : Math.max(0, STEPS.filter((s) => secs >= s.at).length - 1);
  return (
    <ol className="run-steps">
      {STEPS.map((s, i) => {
        const state = run.error && i === current ? "error" : i < current ? "done" : i === current ? "active" : "todo";
        return (
          <li key={s.label} data-state={state} style={{ "--i": i } as CSSProperties}>
            <span className="run-step-ic" aria-hidden="true">
              {state === "done" ? <CheckIcon size={12} strokeWidth={2.6} /> : state === "error" ? <CloseIcon size={12} strokeWidth={2.6} /> : null}
            </span>
            {s.label}
          </li>
        );
      })}
    </ol>
  );
}

export function runSummary(run: Run) {
  if (run.error) return run.error;
  if (!run.finishedAt) return null;
  const repos = `${run.reposChecked} ${run.reposChecked === 1 ? "repo" : "repos"}`;
  return run.flagsFound
    ? `Checked ${repos} · ${run.flagsFound} ${run.flagsFound === 1 ? "page needs" : "pages need"} a fix`
    : `Checked ${repos} · your docs match your code`;
}

/** Floats over the dashboard while a check runs, then shows the result for a few seconds. */
export function RunLog({ run, error, onClose }: { run: Run | undefined; error: string | null; onClose: () => void }) {
  const now = useNow(Boolean(run && !run.finishedAt));
  if (error && !run) {
    return (
      <aside className="run-log" data-state="error" role="status">
        <header className="run-log-head"><span className="run-log-title">Couldn't start the check</span><button type="button" className="icon-btn press" aria-label="Close" onClick={onClose}><CloseIcon size={14} /></button></header>
        <p className="run-log-result">{error}</p>
      </aside>
    );
  }
  if (!run) return null;
  const done = Boolean(run.finishedAt);
  const secs = Math.max(0, Math.round(((done ? run.finishedAt! : now) - run.startedAt) / 1000));
  return (
    <aside className="run-log" data-state={run.error ? "error" : done ? (run.flagsFound ? "found" : "clean") : "running"} role="status" aria-live="polite">
      <header className="run-log-head">
        <span className="run-log-pulse" aria-hidden="true" />
        <span className="run-log-title">{done ? (run.error ? "Check failed" : "Check finished") : "Checking your docs"}</span>
        <span className="run-log-time">{secs}s</span>
        <button type="button" className="icon-btn press" aria-label="Close" onClick={onClose}><CloseIcon size={14} /></button>
      </header>
      <RunSteps run={run} />
      {done && <p className="run-log-result">{runSummary(run)}</p>}
      {!done && <div className="run-log-bar" aria-hidden="true"><span /></div>}
    </aside>
  );
}
