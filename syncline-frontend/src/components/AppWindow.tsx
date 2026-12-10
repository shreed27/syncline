import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Mark } from "./Logo";

// A Syncline app window that plays one step of the morning. Every step auto-runs shortly after it
// appears, and every button in it works, so the visitor can replay or drive it themselves.

const PROMPTS = [
  "Connect the acme-pay repos to our docs",
  "Run this morning's drift check",
  "Compare checkout-sdk with /checkout/config",
  "Verify both flags before you show me",
  "Open a fix PR for the checkout page",
  "Merge PR #482",
];
const TABS = ["Setup", "Morning check", "checkout-sdk ↔ docs", "Flags", "PR #482", "PR #482"];
// What the dashboard shows on each step: page, breadcrumb, sidebar item and the headline numbers.
const PAGES = [
  { nav: 1, crumb: "Setup", title: "Connect your repositories", health: "—", flags: "—", prs: "—", repos: "4" },
  { nav: 0, crumb: "Overview", title: "This morning's check", health: "100%", flags: "0", prs: "0", repos: "6" },
  { nav: 2, crumb: "Flags", title: "checkout-sdk ↔ /checkout/config", health: "88%", flags: "2", prs: "0", repos: "6" },
  { nav: 2, crumb: "Flags", title: "Verify both flags", health: "88%", flags: "2", prs: "0", repos: "6" },
  { nav: 3, crumb: "Pull requests", title: "Fix PR #482", health: "88%", flags: "2", prs: "1", repos: "6" },
  { nav: 3, crumb: "Pull requests", title: "Fix PR #482", health: "96%", flags: "0", prs: "0", repos: "6" },
];
const NAV = ["Overview", "Repositories", "Flags", "Pull requests", "Settings"];
const spring = { type: "spring", bounce: 0, duration: 0.45 } as const;
const pop = { type: "spring", bounce: 0.4, duration: 0.5 } as const;

/** Runs `fn` once after `ms` unless the visitor already acted. */
function useAutoRun(fn: () => void, ms: number, done: boolean) {
  const ref = useRef(fn);
  ref.current = fn;
  useEffect(() => {
    if (done) return;
    const t = setTimeout(() => ref.current(), ms);
    return () => clearTimeout(t);
  }, [ms, done]);
}

const Btn = ({ children, onClick, hot = false, done = false }: { children: ReactNode; onClick: () => void; hot?: boolean; done?: boolean }) => (
  <motion.button type="button" className={`aw-btn ${hot ? "aw-btn-hot" : ""} ${done ? "aw-btn-done" : ""}`} onClick={onClick} whileTap={{ scale: 0.94 }} whileHover={{ y: -1 }}>
    {children}
  </motion.button>
);

/* Step 1: connect repos. Scrolling switches them on one by one; clicking takes over. */
function Connect({ sub }: { sub: number }) {
  const repos = [["payments-api", "/payments"], ["payment-links", "/payment-links"], ["checkout-sdk", "/checkout"], ["refunds-api", "/refunds"]];
  const [manual, setManual] = useState<boolean[] | null>(null);
  const on = manual ?? repos.map((_, i) => sub >= (i + 0.5) / 4.6);
  const count = on.filter(Boolean).length;
  return (
    <div className="aw-panel">
      <ul className="aw-rows">
        {repos.map(([r, d], i) => (
          <li key={r}>
            <span className="aw-mono">acme-pay/{r}</span>
            <span className="aw-map">
              <motion.i className="aw-link" initial={false} animate={{ scaleX: on[i] ? 1 : 0 }} transition={{ duration: 0.45, ease: [0.22, 1, 0.36, 1] }} />
              <motion.span className="aw-to" initial={false} animate={{ opacity: on[i] ? 1 : 0.25, x: on[i] ? 0 : -6 }} transition={{ duration: 0.3, delay: on[i] ? 0.3 : 0 }}>docs{d}</motion.span>
            </span>
            <button type="button" role="switch" aria-checked={on[i]} aria-label={`Connect ${r}`} className={`aw-switch ${on[i] ? "on" : ""}`} onClick={() => setManual(on.map((v, k) => (k === i ? !v : v)))}>
              <motion.span layout transition={pop} />
            </button>
          </li>
        ))}
      </ul>
      <p className="aw-foot">{count} of 4 repos connected · keep scrolling, or click a switch</p>
    </div>
  );
}

/* Step 2: the check. Each bit of scroll reads the next repo; "Run again" replays it on a timer. */
function Check({ sub }: { sub: number }) {
  const repos = ["payments-api", "payment-links", "checkout-sdk", "refunds-api", "payouts-api", "webhooks"];
  const [manualPos, setManualPos] = useState<number | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const run = () => {
    if (timer.current) clearInterval(timer.current);
    setManualPos(0);
    timer.current = setInterval(() => setManualPos((p) => { if (p === null || p >= repos.length) { clearInterval(timer.current!); return p; } return p + 1; }), 380);
  };
  useEffect(() => () => { if (timer.current) clearInterval(timer.current); }, []);
  const pos = manualPos ?? Math.min(repos.length, Math.floor(sub * (repos.length + 2)) - 1);
  const finished = pos >= repos.length;
  return (
    <div className="aw-panel">
      <div className="aw-bar"><span className="aw-time">7:00 AM</span><Btn onClick={run} hot={pos < 0} done={finished}>{pos < 0 ? "Run check" : finished ? "Run again" : "Checking…"}</Btn></div>
      <ul className="aw-rows">
        {repos.map((r, i) => {
          const state = pos > i ? (r === "checkout-sdk" ? "hit" : "ok") : pos === i ? "scan" : "wait";
          return (
            <li key={r} className={`aw-${state}`}>
              {state === "scan" && <motion.span className="aw-scan" layoutId="scan" transition={spring} />}
              <span className="aw-mono">{r}</span>
              <span className="aw-state">{state === "hit" ? "README.md changed" : state === "ok" ? "no doc changes" : state === "scan" ? "reading…" : "waiting"}</span>
            </li>
          );
        })}
      </ul>
      <p className="aw-foot">{finished ? "1 repo changed overnight. 5 skipped at no cost." : pos < 0 ? "Scroll to run the morning check." : `Reading ${repos[Math.max(0, pos)]}…`}</p>
    </div>
  );
}

/* Step 3: compare. Scroll highlights the timeout mismatch, then the missing option. */
function Compare({ sub }: { sub: number }) {
  const [manual, setManual] = useState<number | null | undefined>(undefined);
  const sel = manual !== undefined ? manual : sub < 0.25 ? null : sub < 0.62 ? 0 : 1;
  const notes = ["The SDK raised the default to 60s. The docs page still says 30s.", "upi_intent shipped in the SDK. The docs page doesn't mention it."];
  const row = (i: number, text: string, kind: "add" | "bad") => (
    <button type="button" className={`aw-line aw-${kind} ${sel === i ? "sel" : ""}`} onClick={() => setManual(i)}>{text}</button>
  );
  return (
    <div className="aw-panel">
      <div className="aw-cmp">
        <div>
          <p className="aw-cap">checkout-sdk/README.md</p>
          <span className="aw-line">| currency   | INR  |</span>
          {row(0, "| timeout    | 60s  |", "add")}
          <span className="aw-line">| retries    | 3    |</span>
          {row(1, "| upi_intent | true |", "add")}
        </div>
        <div>
          <p className="aw-cap">docs /checkout/config</p>
          <span className="aw-line">| currency   | INR  |</span>
          {row(0, "| timeout    | 30s  |", "bad")}
          <span className="aw-line">| retries    | 3    |</span>
          {row(1, "  missing: upi_intent", "bad")}
        </div>
      </div>
      <AnimatePresence mode="wait">
        <motion.p key={sel ?? -1} className="aw-explain" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={spring}>
          {sel === null ? "Scroll on, or click a highlighted line to see what changed." : notes[sel]}
        </motion.p>
      </AnimatePresence>
    </div>
  );
}

/* Step 4: verify quotes */
function Prove(_: { sub: number }) {
  const [n, setN] = useState(0);
  const run = () => { setN(0); [1, 2, 3].forEach((k) => setTimeout(() => setN(k), k * 450)); };
  useAutoRun(run, 700, n > 0);
  const items = [
    { q: "“timeout | 60s”", src: "checkout-sdk/README.md · line 41", ok: true },
    { q: "“timeout | 30s”", src: "docs/checkout/config.mdx · line 18", ok: true },
    { q: "“retry limit is 5”", src: "suggested by the model", ok: false },
  ];
  return (
    <div className="aw-panel">
      <div className="aw-bar"><span className="aw-tag-o">Conflict · timeout default</span><Btn onClick={run} hot={n === 0} done={n === 3}>{n === 3 ? "Verify again" : "Verify quotes"}</Btn></div>
      <ul className="aw-quotes">
        {items.map((it, i) => (
          <li key={it.q} className={n > i ? (it.ok ? "ok" : "drop") : ""}>
            <span className="aw-src">{it.src}</span>
            <span className="aw-q">{it.q}</span>
            <AnimatePresence>
              {n > i && (
                <motion.span className={`aw-verdict ${it.ok ? "v-ok" : "v-drop"}`} initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={pop}>
                  {it.ok ? "Quote found" : "Not in any file. Dropped"}
                </motion.span>
              )}
            </AnimatePresence>
          </li>
        ))}
      </ul>
    </div>
  );
}

/* Step 5: open PR. Scroll creates the PR, then reveals each line of the diff and the Slack post. */
function OpenPr({ sub }: { sub: number }) {
  const [manual, setManual] = useState<boolean | null>(null);
  const open = manual ?? sub >= 0.2;
  const shown = manual ? 4 : Math.max(0, Math.floor((sub - 0.2) / 0.16) + 1);
  const lines = ["- | timeout    | 30s  |", "+ | timeout    | 60s  |", "+ | upi_intent | true |"];
  return (
    <div className="aw-panel">
      <div className="aw-bar"><span className="aw-tag-o">2 fixes ready</span><Btn onClick={() => setManual(!open)} hot={!open} done={open}>{open ? "PR #482 opened" : "Create docs PR"}</Btn></div>
      <AnimatePresence>
        {open && (
          <motion.div className="aw-pr" initial={{ opacity: 0, y: 14, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 10 }} transition={spring}>
            <p className="aw-pr-t"><span className="aw-pill">Open</span> docs: checkout timeout is 60s, add upi_intent</p>
            <div className="aw-diff">
              {lines.map((l, i) => (
                <motion.span key={l} className={l.startsWith("-") ? "d-del" : "d-add"} initial={false} animate={{ opacity: shown > i ? 1 : 0.15, x: shown > i ? 0 : -8 }} transition={spring}>{l}</motion.span>
              ))}
            </div>
            <motion.p className="aw-toast" initial={false} animate={{ opacity: shown > 3 ? 1 : 0, y: shown > 3 ? 0 : 8 }} transition={spring}>
              <Mark size={20} /><span>Posted to <b>#docs</b>: 1 fix ready for checkout</span>
            </motion.p>
          </motion.div>
        )}
      </AnimatePresence>
      {!open && <p className="aw-foot">Keep scrolling, or click “Create docs PR”.</p>}
    </div>
  );
}

/* Step 6: merge */
function Merge(_: { sub: number }) {
  const [merged, setMerged] = useState(false);
  useAutoRun(() => setMerged(true), 1300, merged);
  return (
    <div className="aw-panel">
      <div className="aw-bar"><span className={`aw-pill ${merged ? "aw-pill-blue" : ""}`}>{merged ? "Merged" : "Open"}</span><Btn onClick={() => setMerged((m) => !m)} hot={!merged} done={merged}>{merged ? "Undo merge" : "Merge PR #482"}</Btn></div>
      <table className="aw-table">
        <tbody>
          <tr><td>currency</td><td>INR</td></tr>
          <tr className={merged ? "fixed" : "stale"}><td>timeout</td><td><AnimatePresence mode="wait"><motion.span key={String(merged)} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} transition={spring}>{merged ? "60s" : "30s"}</motion.span></AnimatePresence></td></tr>
          <tr><td>retries</td><td>3</td></tr>
          <tr className={merged ? "fixed" : "stale"}><td>upi_intent</td><td>{merged ? "true" : "not documented"}</td></tr>
        </tbody>
      </table>
      <AnimatePresence>
        {merged && <motion.p className="aw-sync" initial={{ opacity: 0, scale: 0.8 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0 }} transition={pop}>/checkout/config is in sync</motion.p>}
      </AnimatePresence>
    </div>
  );
}

const PANELS = [Connect, Check, Compare, Prove, OpenPr, Merge];

export default function AppWindow({ step, sub = 1 }: { step: number; sub?: number }) {
  const Panel = PANELS[step];
  const page = PAGES[step];
  const flagged = step >= 2 && step <= 4;
  const fixed = step === 5;
  const products = [
    { name: "Payments", s: step >= 1 ? "ok" : "" },
    { name: "Payment Links", s: step >= 1 ? "ok" : "" },
    { name: "Checkout", s: fixed ? "ok" : flagged ? "flag" : step >= 1 ? "ok" : "" },
    { name: "Refunds", s: step >= 1 ? "ok" : "" },
  ];
  return (
    <div className="aw" aria-label={`Syncline app, step ${step + 1}: ${PROMPTS[step]}`}>
      <div className="aw-chrome">
        <span className="aw-lights" aria-hidden="true"><i /><i /><i /></span>
        <div className="aw-tabs">
          <span className="aw-tab on">{TABS[step]}</span>
          <span className="aw-tab">Docs health</span>
        </div>
      </div>
      <div className="aw-body">
        <aside className="aw-side" aria-hidden="true">
          <p className="aw-brand"><Mark size={20} tileColor="#2A2C31" /> acme-pay</p>
          <nav className="aw-nav">
            {NAV.map((n, i) => (
              <p key={n} className={`aw-navi ${page.nav === i ? "on" : ""}`}>
                {page.nav === i && <motion.span layoutId="aw-nav" className="aw-navbg" transition={spring} />}
                <span>{n}</span>
                {i === 2 && <b className={flagged ? "o" : ""}>{flagged ? 2 : 0}</b>}
                {i === 3 && <b>{step === 4 ? 1 : 0}</b>}
              </p>
            ))}
          </nav>
          <p className="aw-h">Products</p>
          {products.map((p) => (
            <p key={p.name} className="aw-item"><span className={`aw-dot ${p.s}`} />{p.name}</p>
          ))}
        </aside>
        <div className="aw-main">
          <div className="aw-head">
            <div>
              <p className="aw-crumb">acme-pay / {page.crumb}</p>
              <AnimatePresence mode="wait">
                <motion.p key={page.title} className="aw-title" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.2 }}>{page.title}</motion.p>
              </AnimatePresence>
            </div>
            <span className="aw-status"><i />Next check 7:00 AM</span>
          </div>
          <div className="aw-kpis">
            {[["Docs health", page.health], ["Open flags", page.flags], ["Fix PRs", page.prs], ["Repos", page.repos]].map(([k, v]) => (
              <div key={k} className={`aw-kpi ${k === "Open flags" && v !== "0" && v !== "—" ? "warn" : ""}`}>
                <span>{k}</span>
                <AnimatePresence mode="popLayout" initial={false}>
                  <motion.b key={v} initial={{ y: 10, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: -10, opacity: 0 }} transition={spring}>{v}</motion.b>
                </AnimatePresence>
              </div>
            ))}
          </div>
          <motion.div key={step} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={spring}>
            <Panel sub={sub} />
          </motion.div>
        </div>
      </div>
    </div>
  );
}
