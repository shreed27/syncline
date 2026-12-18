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
  { at: 55, label: "Refreshing product knowledge and checking Doc Console when connected" },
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
        const graphDone = run.stages?.knowledgeGraph === "complete";
        const graphNotRequired = run.stages?.knowledgeGraph === "disabled" || run.stages?.knowledgeGraph === "skipped";
        const consoleDone = run.stages?.docConsole === "complete";
        const integrationStep = i === STEPS.length - 1;
        const verification = run.previewVerification?.status;
        const state = (run.error && i === current) || (done && integrationStep && verification === "fail") ? "error"
          : done && integrationStep && (run.stages?.knowledgeGraph === "partial" || run.stages?.previewVerification === "not_configured" || verification === "blocked") ? "warn"
          : done && integrationStep && (graphDone || graphNotRequired) && consoleDone && verification === "pass" ? "done"
          : i < current ? "done" : i === current ? "active" : "todo";
        const label = integrationStep && run.stages?.knowledgeGraph === "partial"
          ? "Product knowledge refresh · coverage is partial"
          : integrationStep && run.stages?.previewVerification === "not_configured"
          ? "Doc Console preview verification · hookup pending"
          : integrationStep && verification === "pass"
          ? "Doc Console preview verification · passed"
          : integrationStep && verification === "fail"
          ? "Doc Console preview verification · regression found"
          : integrationStep && verification === "blocked"
          ? "Doc Console preview verification · blocked"
          : s.label;
        return (
          <li key={s.label} data-state={state} style={{ "--i": i } as CSSProperties}>
            <span className="run-step-ic" aria-hidden="true">
              {state === "done" ? <CheckIcon size={12} strokeWidth={2.6} /> : state === "error" ? <CloseIcon size={12} strokeWidth={2.6} /> : state === "warn" ? "!" : null}
            </span>
            {label}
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
  const result = run.flagsFound
    ? `Checked ${repos} · ${run.flagsFound} ${run.flagsFound === 1 ? "page needs" : "pages need"} a fix`
    : `Checked ${repos} · no docs drift found by the checks that ran`;
  const coverageLabels: Record<string, string> = {
    semantic_parser_unavailable: "some code uses an unsupported semantic parser",
    openapi_scan_limit: "OpenAPI scan limit reached",
    openapi_parse_error: "some OpenAPI files could not be parsed",
    unresolved_openapi_ref: "some OpenAPI references are unresolved",
    markdown_block_limit: "a docs page exceeded the graph block limit",
    markdown_page_text_limit: "a docs page exceeded the graph analysis limit",
  };
  const coverage = [...new Set((run.knowledgeGraphCoverage ?? []).map((x) => x.slice(x.lastIndexOf(":") + 1)))];
  const parts = [result];
  if (run.stages?.knowledgeGraph === "partial") {
    parts.push(`graph coverage partial: ${coverage.map((x) => coverageLabels[x] ?? x).join("; ") || "see run details"}`);
  }
  if (!run.previewVerification || run.previewVerification.status !== "pass") {
    parts.push("Doc Console preview verification has not cleared this release");
  }
  return parts.join(" · ");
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
      {run.previewVerification && <PreviewVerification result={run.previewVerification} />}
      {!done && <div className="run-log-bar" aria-hidden="true"><span /></div>}
    </aside>
  );
}

function PreviewVerification({ result }: { result: NonNullable<Run["previewVerification"]> }) {
  const title = result.status === "pass" ? "Preview checks passed"
    : result.status === "fail" ? "Preview checks found a regression" : "Preview verification is blocked";
  return (
    <section className="preview-verification" data-state={result.status} aria-label="Preview verification results">
      <h3>{title}</h3>
      <ul>
        {result.checks.map((check) => (
          <li key={check.id} data-state={check.status}>
            <b>{check.id.replaceAll("_", " ")}</b><span>{check.status.toUpperCase()}</span>
            {check.detail && <small>{check.detail}</small>}
          </li>
        ))}
      </ul>
      {!result.baselineCompared && <p>Baseline comparison was unavailable; this preview is not cleared for release.</p>}
      {!!result.issues?.length && <p>{result.issues.map((issue) => issue.replaceAll("_", " ")).join(" · ")}</p>}
      {result.artifactFingerprint && <small>Preview evidence · {result.artifactFingerprint.slice(0, 12)}</small>}
    </section>
  );
}
