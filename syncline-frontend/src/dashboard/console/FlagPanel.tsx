// The selected flag: what's wrong, the exact fix, and what to do about it.
import { useEffect, useId, useRef, useState, type CSSProperties, type FormEvent, type KeyboardEvent, type ReactNode, type RefObject } from "react";
import type { DismissReason, Flag } from "@shared/types";
import { can, FEATURE_LABEL, PLANS, planFor, type Feature } from "@shared/plans";
import type { WithId } from "../lib/api";
import { useAction, useStore, go } from "../lib/store";
import { useConsole } from "./context";
import { ArrowUpIcon, ExternalIcon, LockIcon, PanelIcon, PullRequestIcon, TriangleIcon } from "./icons";
import { FlagPill, SevTag } from "./ui";
import { agoText } from "./model";

export type Phase = "in" | "out" | "pre";

type Message = { id: number; role: "user" | "assistant"; text: string; pending?: boolean; failed?: boolean };

type Props = {
  flag: WithId<Flag>;
  phase: Phase;
  open: boolean;
  visible: boolean;
  panelRef: RefObject<HTMLElement | null>;
  hideRef: RefObject<HTMLButtonElement | null>;
  onHide: () => void;
};

export function FlagPanel({ flag, phase, open, visible, panelRef, hideRef, onHide }: Props) {
  const { uid } = useConsole();
  const { api, workspaceId, w } = useStore();
  const scrollRef = useRef<HTMLDivElement>(null);
  const [threads, setThreads] = useState<Record<string, Message[]>>({});
  const nextId = useRef(1);
  const timers = useRef<number[]>([]);
  const messages = threads[flag.id] ?? [];

  useEffect(() => {
    const pending = timers.current;
    return () => pending.forEach((t) => window.clearTimeout(t));
  }, []);

  function scrollToEnd() {
    requestAnimationFrame(() => scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" }));
  }

  function ask(question: string) {
    const target = flag;
    const userId = nextId.current++;
    const botId = nextId.current++;
    const history = (threads[target.id] ?? []).filter((m) => !m.pending && !m.failed).map((m) => ({ role: m.role, text: m.text }));
    setThreads((t) => ({ ...t, [target.id]: [...(t[target.id] ?? []), { id: userId, role: "user", text: question }, { id: botId, role: "assistant", text: "", pending: true }] }));
    scrollToEnd();
    const settle = (text: string, failed = false) => {
      setThreads((t) => ({ ...t, [target.id]: (t[target.id] ?? []).map((m) => (m.id === botId ? { ...m, pending: false, text, failed } : m)) }));
      scrollToEnd();
    };
    // With the workspace's own AI key, the model answers from the page and the code; without it, from what the flag records.
    if (api && workspaceId && w?.settings.ownAiKey) {
      api.call<{ answer: string }>("askFlag", { workspaceId, flagId: target.id, question, history })
        .then((r) => settle(r.answer))
        .catch((e: { message?: string }) => settle(e.message ?? "Syncline couldn't answer that right now.", true));
    } else {
      timers.current.push(window.setTimeout(() => settle(`${answerFor(question, target)}\n\nAdd your AI key in Settings → AI and Syncline answers from the page and the code itself.`), 500));
    }
  }

  function onScroll() {
    const el = scrollRef.current;
    if (el) el.dataset.scrolled = String(el.scrollTop > 4);
  }

  const panelId = `${uid}-details`;
  const titleId = `${uid}-details-title`;

  return (
    <aside ref={panelRef} id={panelId} className="details" data-open={open} inert={!visible} aria-labelledby={titleId}>
      <header className="details-bar enter" style={{ "--i": 1 } as CSSProperties}>
        <button ref={hideRef} type="button" className="icon-btn press has-tip tip-below details-hide" data-tip="Hide flag" aria-label="Hide flag" aria-expanded={visible} aria-controls={panelId} onClick={onHide}>
          <PanelIcon side="right" open size={15} />
        </button>
        <span id={titleId} className="details-bar-title">
          <span key={flag.id} className="swap-in">{flag.docsPath.split("/").pop()}</span>
        </span>
      </header>

      <div className="details-scroll" ref={scrollRef} onScroll={onScroll}>
        <div className="details-body enter" style={{ "--i": 2 } as CSSProperties}>
          <div className="details-swap" data-phase={phase}>
            <p className="flag-status">
              <FlagPill status={flag.status} />
              <SevTag s={flag.severity} />
              <KindTag flag={flag} />
              <ConfTag flag={flag} />
            </p>
            <h2 className="details-title"><Rich text={flag.title} /></h2>
            {flag.status === "merged" && flag.fixedBy === "manual" && (
              <p className="also-on">Fixed on the page {agoText(flag.mergedAt ?? flag.updatedAt)} without a Syncline PR, so this flag closed itself.</p>
            )}

            <dl className="kv">
              <div>
                <dt>Docs page</dt>
                <dd>{flag.docsUrl ? <a className="kv-link" href={flag.docsUrl} target="_blank" rel="noreferrer">{flag.docsPath}<ExternalIcon size={12} /></a> : flag.docsPath}</dd>
              </div>

              <div>
                <dt>Caused by</dt>
                <dd>{flag.commitUrl ? <a className="kv-link" href={flag.commitUrl} target="_blank" rel="noreferrer">{flag.repo} @ {flag.commitSha.slice(0, 7)}</a> : <>{flag.repo} <code className="code-chip">{flag.commitSha.slice(0, 7)}</code></>}</dd>
              </div>
              <div>
                <dt>Found</dt>
                <dd>{agoText(flag.createdAt)}</dd>
              </div>
              {flag.owner && (
                <div>
                  <dt>Owner</dt>
                  <dd>{flag.owner.name}</dd>
                </div>
              )}
            </dl>

            {flag.alsoOn && flag.alsoOn.length > 0 && (
              <p className="also-on">
                Same text on {flag.alsoOn.length} more {flag.alsoOn.length === 1 ? "page" : "pages"}, fixed in the same PR:{" "}
                {flag.alsoOn.map((p) => <code key={p} className="code-chip">{p}</code>)}
              </p>
            )}
            <Disclosure key={`w-${flag.id}`} title="Why it's out of date">
              <p><Rich text={flag.reason} /></p>
              {checkList(flag).length > 0 && (
                <ul className="checks" aria-label="How Syncline checked this">
                  {checkList(flag).map(([ok, text]) => <li key={text} data-ok={ok}>{text}</li>)}
                </ul>
              )}
              {flag.reviewNote && <p className="muted">Second review: {flag.reviewNote}</p>}
            </Disclosure>
            {(flag.codeUrl || flag.docsSourceUrl) && (
              <Disclosure key={`p-${flag.id}`} title="Proof from both sides">
                <div className="proof">
                  {flag.codeUrl && (
                    <a className="proof-side" href={flag.codeUrl} target="_blank" rel="noreferrer">
                      <span className="proof-label">The code says <ExternalIcon size={11} /></span>
                      <span className="proof-file">{flag.repo}/{flag.codeFile}{lineOf(flag.codeUrl)}</span>
                      <code className="proof-quote">{flag.codeQuote}</code>
                    </a>
                  )}
                  {flag.docsSourceUrl && (
                    <a className="proof-side" href={flag.docsSourceUrl} target="_blank" rel="noreferrer">
                      <span className="proof-label">{flag.kind === "undocumented" ? "No page covers it" : "The docs say"} <ExternalIcon size={11} /></span>
                      <span className="proof-file">{flag.docsPath}{lineOf(flag.docsSourceUrl)}</span>
                      {flag.kind !== "undocumented" && <code className="proof-quote">{flag.before}</code>}
                    </a>
                  )}
                </div>
              </Disclosure>
            )}
            <Disclosure key={`f-${flag.id}`} title={flag.kind === "undocumented" ? `New section for ${flag.docsPath}` : "The fix"}>
              <FixEditor key={flag.id} flag={flag} />
            </Disclosure>

            {flag.kind !== "undocumented" && (
              <Disclosure key={`a-${flag.id}`} title="Tested with an agent">
                <AgentTest flag={flag} />
              </Disclosure>
            )}

            <FlagActions flag={flag} />

            {messages.length > 0 && (
              <ol className="thread" aria-label="Conversation" aria-live="polite">
                {messages.map((m) => (
                  <li key={m.id} className={`msg msg-${m.role}`}>
                    {m.pending ? <span className="shimmer">Syncline is reading the page and the code…</span> : <Answer text={m.text} failed={m.failed} />}
                  </li>
                ))}
              </ol>
            )}
          </div>
        </div>
      </div>

      <div className="enter composer-slot" style={{ "--i": 3 } as CSSProperties}>
        <Composer onSubmit={ask} />
      </div>
    </aside>
  );
}

/** Whether a coding agent gets a task right from the page, before and after the fix. */
function AgentTest({ flag }: { flag: WithId<Flag> }) {
  const { run, busy, error } = useAction();
  const t = flag.agentTest;
  const test = () => run("agentTest", { flagId: flag.id });
  return (
    <>
      {t?.before && t.after ? (
        <>
          <p>{t.task}</p>
          <ul className="checks" aria-label="Agent results">
            {([["Before the fix", t.before], ["After the fix", t.after]] as const).map(([when, a]) => (
              <li key={when} data-ok={a.ok}>{when}: {a.ok ? "right" : "wrong"} <code className="code-chip">{a.answer}</code></li>
            ))}
          </ul>
        </>
      ) : <p>{t?.skipped ?? "Syncline gives a coding agent a small task and this page only, once as it is and once with the fix, and checks both answers."}</p>}
      <button type="button" className="btn press" disabled={Boolean(busy)} onClick={test}>{busy ? "Testing…" : t ? "Test again" : "Run the test"}</button>
      {error && <p className="form-error" role="alert">{error}</p>}
    </>
  );
}

/** A plan-gated action: the button when the plan has it, a lock chip that goes to Billing when it doesn't. */
function Gated({ feature, children }: { feature: Feature; children: ReactNode }) {
  const { has } = useStore();
  if (has(feature)) return <>{children}</>;
  return (
    <button type="button" className="btn lock-btn press" onClick={() => go("billing")} title={`${FEATURE_LABEL[feature]} is on ${PLANS[planFor(feature)].name}`}>
      <LockIcon size={13} /> {PLANS[planFor(feature)].name}
    </button>
  );
}

const KIND_LABEL = { example: "Broken example", undocumented: "Not documented" } as const;

const CONF_LABEL = { high: "Sure", medium: "Likely", low: "Check this" } as const;
const CONF_TONE = { high: "ok", medium: "warn", low: "bad" } as const;

/** How Syncline checked this flag, in words. */
function checkList(flag: Flag): [boolean, string][] {
  const c = flag.checks;
  if (!c) return [];
  const out: [boolean, string][] = [];
  if (flag.source === "parser") out.push([true, "Proven by parsing the example against the code"]);
  else if (flag.source === "names") out.push([true, "The name appears nowhere in the code"]);
  else if (flag.source === "rule") out.push([true, "Found by reading the code change directly"]);
  else if (c.rule) out.push([true, "Confirmed by reading the code change directly"]);
  if (flag.source === "rule-value") out.push([true, "Changed value read from the code"]);
  if (c.grounded) out.push([true, "The fix only uses values from the change"]);
  else if (c.grounded === false) out.push([false, "The fix uses something that isn't in the change"]);
  if (c.verified) out.push([true, "A second review agreed"]);
  else if (c.verified === false) out.push([false, "A second review doubted it"]);
  return out;
}

function ConfTag({ flag }: { flag: Flag }) {
  if (!flag.confidence) return null;
  return <span className="tag" data-tone={CONF_TONE[flag.confidence]}>{CONF_LABEL[flag.confidence]}</span>;
}

function KindTag({ flag }: { flag: Flag }) {
  if (!flag.kind || flag.kind === "statement") return null;
  return <span className="tag" data-tone={flag.kind === "example" ? "bad" : "accent"}>{KIND_LABEL[flag.kind]}</span>;
}

function lineOf(url?: string) {
  const m = url?.match(/#L(\d+)$/);
  return m ? `:${m[1]}` : "";
}

const REASONS: { id: DismissReason; label: string }[] = [
  { id: "not_wrong", label: "The docs are right" },
  { id: "intentional", label: "Different on purpose" },
  { id: "internal", label: "Internal, not for users" },
  { id: "other", label: "Something else" },
];

/** Dismissing asks why, so Syncline stops reporting the same kind of thing in this repo. */
function DismissForm({ flag, onDone }: { flag: WithId<Flag>; onDone: () => void }) {
  const { run, busy } = useAction();
  const [reason, setReason] = useState<DismissReason | null>(null);
  const [note, setNote] = useState("");
  return (
    <form className="dismiss-form swap-in" onSubmit={async (e) => {
      e.preventDefault();
      if ((await run("setFlagStatus", { flagId: flag.id, status: "dismissed", reason: reason ?? undefined, note: note.trim() || undefined })) !== undefined) onDone();
    }}>
      <p className="dismiss-q">Why isn't this a problem? Syncline learns from it for {flag.repo}.</p>
      <div className="dismiss-reasons" role="radiogroup" aria-label="Reason">
        {REASONS.map((r) => (
          <button key={r.id} type="button" role="radio" aria-checked={reason === r.id} className="chip-btn press" data-on={reason === r.id} onClick={() => setReason(r.id)}>{r.label}</button>
        ))}
      </div>
      <input className="input" value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} placeholder="Add a note (optional)" aria-label="Note" />
      <div className="flag-actions-row">
        <button type="submit" className="btn btn-primary press" disabled={Boolean(busy)}>{busy ? "Dismissing…" : "Dismiss"}</button>
        <button type="button" className="btn press" onClick={onDone}>Cancel</button>
      </div>
    </form>
  );
}

function FlagActions({ flag }: { flag: WithId<Flag> }) {
  const { w } = useStore();
  const { run, busy, error } = useAction();
  const [dismissing, setDismissing] = useState(false);
  const [copied, setCopied] = useState(false);
  const [rechecked, setRechecked] = useState<string | null>(null);
  const ticketsOn = Boolean(w?.settings.ticketsProvider);
  const site = w?.docsSites.find((x) => x.id === flag.docsSiteId);
  const editable = !site || Boolean(site.repo);
  if (dismissing) return <div className="flag-actions"><DismissForm flag={flag} onDone={() => setDismissing(false)} /></div>;
  return (
    <div className="flag-actions">
      <div className="flag-actions-row">
        {!editable && flag.status === "open" ? (
          <button type="button" className="btn btn-primary press" onClick={async () => {
            await navigator.clipboard.writeText(flag.kind === "undocumented" ? flag.after : `Replace:\n${flag.before}\n\nWith:\n${flag.after}`);
            setCopied(true);
            window.setTimeout(() => setCopied(false), 1600);
          }}>{copied ? "Copied" : "Copy fix"}</button>
        ) : flag.prUrl ? (
          <a className="btn btn-primary press" href={flag.prUrl} target="_blank" rel="noreferrer">
            <PullRequestIcon size={14} /> View PR #{flag.prNumber}
          </a>
        ) : flag.status === "open" ? (
          <Gated feature="fixPrs">
            <button type="button" className="btn btn-primary press" disabled={Boolean(busy)} onClick={() => run("openPr", { flagId: flag.id })}>
              <PullRequestIcon size={14} /> {busy === "openPr" ? "Opening PR…" : "Open fix PR"}
            </button>
          </Gated>
        ) : null}
        {flag.status === "open" && <button type="button" className="btn press" disabled={Boolean(busy)} onClick={() => setDismissing(true)}>Dismiss</button>}
        {flag.status === "open" && (
          <button type="button" className="btn press" disabled={Boolean(busy)} title="Read the docs page again: if the wrong text is gone, the flag closes" onClick={async () => {
            setRechecked(null);
            const r = await run<{ stillWrong: boolean }>("recheckFlag", { flagId: flag.id });
            if (r?.stillWrong) setRechecked("Still on the page. The fix is still needed.");
          }}>{busy === "recheckFlag" ? "Checking…" : "Check again"}</button>
        )}
        {flag.status === "dismissed" && <button type="button" className="btn press" disabled={Boolean(busy)} onClick={() => run("setFlagStatus", { flagId: flag.id, status: "open" })}>Reopen</button>}
        {flag.ticketUrl ? (
          <a className="btn press" href={flag.ticketUrl} target="_blank" rel="noreferrer">View ticket</a>
        ) : (
          (flag.status === "open" || flag.status === "pr_open") &&
          (w && can(w.plan, "tickets") ? (
            <button type="button" className="btn press" disabled={Boolean(busy) || !ticketsOn} title={ticketsOn ? "" : "Connect Jira or Linear in Settings"} onClick={() => run("ticketForFlag", { flagId: flag.id })}>
              {busy === "ticketForFlag" ? "Creating…" : "Create ticket"}
            </button>
          ) : (
            <Gated feature="tickets"><span /></Gated>
          ))
        )}
      </div>
      {flag.status === "dismissed" && flag.dismissReason && <p className="muted dismiss-why">Dismissed: {REASONS.find((r) => r.id === flag.dismissReason)?.label}{flag.dismissNote ? ` · ${flag.dismissNote}` : ""}</p>}
      {rechecked && flag.status === "open" && <p className="muted dismiss-why swap-in">{rechecked}</p>}
      {!editable && <p className="muted dismiss-why">These docs are a published site, so Syncline can't open a PR. Copy the fix into your docs tool.</p>}
      {error && <p className="form-error" role="alert">{error}</p>}
    </div>
  );
}

/** The suggested change, editable while the flag is open: the PR commits exactly what's here. */
function FixEditor({ flag }: { flag: WithId<Flag> }) {
  const { run, busy, error, setError } = useAction();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(flag.after);
  const formRef = useRef<HTMLFormElement>(null);
  const canEdit = flag.status === "open";
  // Bring the whole editor, Save included, above the floating composer.
  useEffect(() => {
    if (editing) requestAnimationFrame(() => formRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
  }, [editing]);
  if (editing) {
    return (
      <form ref={formRef} className="fix-edit swap-in" onSubmit={async (e) => {
        e.preventDefault();
        if ((await run("editFix", { flagId: flag.id, after: draft })) !== undefined) setEditing(false);
      }}>
        {flag.kind !== "undocumented" && (
          <div className="fix-diff" aria-label="Text on the page now">
            {flag.before.split("\n").map((l, i) => <code key={`b${i}`} data-kind="del"><i>−</i>{l}</code>)}
          </div>
        )}
        <label className="sr-only" htmlFor={`fix-${flag.id}`}>Replacement text</label>
        <textarea id={`fix-${flag.id}`} className="input textarea fix-textarea" rows={Math.min(14, Math.max(3, draft.split("\n").length + 1))} value={draft} onChange={(e) => setDraft(e.target.value)} spellCheck autoFocus />
        <div className="flag-actions-row">
          <button type="submit" className="btn btn-primary press" disabled={Boolean(busy) || !draft.trim() || draft === flag.after}>{busy ? "Saving…" : "Save fix"}</button>
          <button type="button" className="btn press" onClick={() => { setEditing(false); setDraft(flag.after); setError(null); }}>Cancel</button>
          {flag.originalAfter !== undefined && flag.originalAfter !== draft && (
            <button type="button" className="link fix-reset" onClick={() => setDraft(flag.originalAfter!)}>Use Syncline's suggestion</button>
          )}
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
      </form>
    );
  }
  return (
    <>
      <div className="fix-diff" aria-label="Suggested change">
        {flag.kind !== "undocumented" && flag.before.split("\n").map((l, i) => <code key={`b${i}`} data-kind="del"><i>−</i>{l}</code>)}
        {flag.after.split("\n").map((l, i) => <code key={`a${i}`} data-kind="add"><i>+</i>{l}</code>)}
      </div>
      {(canEdit || flag.editedBy) && (
        <p className="fix-foot">
          {flag.editedBy && <span className="muted">Edited by {flag.editedBy}</span>}
          {canEdit && <button type="button" className="link" onClick={() => { setDraft(flag.after); setEditing(true); }}>Edit fix</button>}
        </p>
      )}
    </>
  );
}

/** An answer: paragraphs, `code`, and ``` fenced blocks. */
function Answer({ text, failed }: { text: string; failed?: boolean }) {
  const parts = text.split(/```[a-z]*\n?/);
  return (
    <span className="answer" data-failed={failed || undefined}>
      {parts.map((part, i) =>
        i % 2 === 1
          ? <pre key={i} className="answer-code"><code>{part.replace(/\n$/, "")}</code></pre>
          : part.split(/\n{2,}/).filter((p) => p.trim()).map((p, j) => <span key={`${i}-${j}`} className="answer-p"><Rich text={p.trim()} /></span>),
      )}
    </span>
  );
}

function Composer({ onSubmit }: { onSubmit: (text: string) => void }) {
  const { uid } = useConsole();
  const [value, setValue] = useState("");
  const hasValue = value.trim().length > 0;
  const inputId = `${uid}-composer`;

  function submit(e?: FormEvent) {
    e?.preventDefault();
    if (!hasValue) return;
    onSubmit(value.trim());
    setValue("");
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  }

  return (
    <form className="composer" onSubmit={submit} data-has-value={hasValue}>
      <label htmlFor={inputId} className="sr-only">Ask about this flag</label>
      <textarea id={inputId} className="composer-input" rows={1} placeholder="Ask about this flag: why, who, what changes" value={value} onChange={(e) => setValue(e.target.value)} onKeyDown={onKeyDown} />
      <div className="composer-row">
        <span className="chip chip-syncline"><span className="chip-dot" aria-hidden="true" />Syncline</span>
        <button type="submit" className="send press" aria-label="Send" disabled={!hasValue}>
          <ArrowUpIcon size={15} />
        </button>
      </div>
    </form>
  );
}

function Disclosure({ title, children }: { title: string; children: ReactNode }) {
  const [open, setOpen] = useState(true);
  const id = useId();
  return (
    <div className="acc" data-open={open}>
      <button type="button" className="acc-head" aria-expanded={open} aria-controls={id} onClick={() => setOpen((o) => !o)}>
        <TriangleIcon size={10} className="acc-tri" />
        {title}
      </button>
      <div className="acc-panel" id={id}>
        <div className="acc-inner">{children}</div>
      </div>
    </div>
  );
}

/** Text with `backticks` shown as code. */
export function Rich({ text }: { text: string }) {
  return <>{text.split("`").map((part, i) => (i % 2 === 1 ? <code key={i} className="code-chip">{part}</code> : part))}</>;
}

/** Answers from what the flag records: the reason, the fix, the owner, the source and the status. */
function answerFor(q: string, f: Flag) {
  const s = q.toLowerCase();
  const plain = (t: string) => t.replace(/`/g, "");
  if (/who|owner|assign|ping/.test(s)) return f.owner ? `${f.owner.name} owns ${f.repo}, so this flag went to them.` : `No owner is set for ${f.repo}. Set one in Repositories and flags like this go straight to them.`;
  if (/fix|change|chang|replace|should|after|new text|what.*(say|read)/.test(s)) return `Replace "${plain(f.before).trim()}" with "${plain(f.after).trim()}" on ${f.docsPath}.`;
  if (/when|found|how long|old/.test(s)) return `Syncline found this ${agoText(f.createdAt)}${f.status === "merged" ? `, and the fix merged ${agoText(f.updatedAt)}` : ""}.`;
  if (/pr|pull|merge/.test(s)) return f.prUrl ? `The fix is in PR #${f.prNumber} on ${f.docsRepo}${f.status === "merged" ? ", already merged" : ", waiting for review"}.` : `No PR yet. Open one from this panel and Syncline commits the fix to a new branch on ${f.docsRepo}.`;
  if (/where|commit|cause|source|code/.test(s)) return `It comes from commit ${f.commitSha.slice(0, 7)} in ${f.repo}. ${plain(f.reason)}`;
  return `${plain(f.reason)} The page to fix is ${f.docsPath}, and the change is ready below.`;
}
