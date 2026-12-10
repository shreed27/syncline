import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { Mark } from "../components/Logo";
import { ToolDockTile } from "../components/ui/techstack";
import { SplitHeading } from "../components/motion";
import slack from "../assets/logos/slack.svg";
import claude from "../assets/logos/claude.svg";
import cursor from "../assets/logos/cursor.svg";
import docusaurus from "../assets/logos/docusaurus.svg";
import mintlify from "../assets/logos/mintlify.svg";
import nextra from "../assets/logos/nextra.svg";
import mkdocs from "../assets/logos/mkdocs.svg";
import openapi from "../assets/logos/openapi.svg";
import github from "../assets/logos/github.svg";

// Feature highlights grid: six cards, each with one small moving picture of the feature.
const ease = [0.22, 1, 0.36, 1] as const;
const card = {
  hidden: { opacity: 0, y: 24 },
  show: (i: number) => ({ opacity: 1, y: 0, transition: { duration: 0.7, ease, delay: i * 0.06 } }),
};

/* 1. Reads only what changed: a morning check sweeping six repos */
const REPOS = [
  { name: "payments-api", file: "" },
  { name: "checkout-sdk", file: "README.md" },
  { name: "refunds-api", file: "" },
  { name: "payment-links", file: "openapi.yaml" },
  { name: "payouts", file: "" },
  { name: "webhooks", file: "" },
];
function MorningCheck() {
  const ref = useRef<HTMLDivElement>(null);
  const inView = true; // always playing, not only when on screen
  const [step, setStep] = useState(-1);
  useEffect(() => {
    if (!inView) return;
    if (step >= REPOS.length) {
      const t = setTimeout(() => setStep(-1), 3200);
      return () => clearTimeout(t);
    }
    const t = setTimeout(() => setStep((v) => v + 1), step < 0 ? 500 : 520);
    return () => clearTimeout(t);
  }, [inView, step]);
  const done = REPOS.slice(0, Math.max(0, step));
  const read = done.filter((r) => r.file).length;
  return (
    <div className="mc" ref={ref} aria-hidden="true">
      <ul className="mc-grid">
        {REPOS.map((r, i) => {
          const state = step > i ? (r.file ? "read" : "skip") : step === i ? "scan" : "idle";
          return (
            <li key={r.name} className={`mc-repo mc-${state}`}>
              {state === "scan" && <motion.span layoutId="mc-beam" className="mc-beam" transition={{ type: "spring", bounce: 0, duration: 0.45 }} />}
              <span className="mc-name">{r.name}</span>
              <span className="mc-state">
                {state === "read" ? <><i className="mc-dot" />{r.file}</> : state === "skip" ? "Skipped" : state === "scan" ? "Reading…" : "Waiting"}
              </span>
            </li>
          );
        })}
      </ul>
      <div className="mc-foot">
        <span className="mc-time">7:00 AM</span>
        <span><b>{read}</b> read · <b>{done.length - read}</b> skipped</span>
        <span className="mc-cost">{step >= REPOS.length ? "Done in 41s" : "Checking…"}</span>
      </div>
    </div>
  );
}

/* 2. Ask it from anywhere: the same question asked in three places, answered the same way */
const CHANNELS = [
  { id: "slack", name: "Slack", icon: slack, tile: "#FFFFFF", who: "Ananya", q: "@syncline is the refunds page up to date?", a: "1 open flag on /refunds: speed=optimum was removed from refunds-api.", act: "Fix with a PR" },
  { id: "claude", name: "Claude", icon: claude, tile: "#D97757", who: "You", q: "Which checkout docs are out of date?", a: "/checkout/config says timeout is 30s. checkout-sdk says 60s.", act: "Open PR #482" },
  { id: "cursor", name: "Cursor", icon: cursor, tile: "#14120B", who: "You", q: "I renamed expire_by. Which docs break?", a: "2 pages mention expire_by: /payment-links/create and /payment-links/api.", act: "Draft both fixes" },
];
function TypedText({ text, speed = 24 }: { text: string; speed?: number }) {
  const [n, setN] = useState(0);
  useEffect(() => {
    setN(0);
    const t = setInterval(() => setN((v) => (v >= text.length ? v : v + 1)), speed);
    return () => clearInterval(t);
  }, [text, speed]);
  return <>{text.slice(0, n)}</>;
}
function AskAnywhere() {
  // per channel: 0 question, 1 thinking, 2 answer
  const [ref, s] = useSequence([1500, 900, 2600, 1500, 900, 2600, 1500, 900], 2600);
  const c = Math.floor(s / 3);
  const phase = s % 3;
  const ch = CHANNELS[c];
  return (
    <div className="ask" ref={ref} aria-hidden="true">
      <div className="ask-tabs">
        {CHANNELS.map((x, i) => (
          <span key={x.id} className={`ask-tab ${i === c ? "on" : ""}`}>
            {i === c && <motion.span layoutId="ask-pill" className="ask-pill" transition={{ type: "spring", bounce: 0.25, duration: 0.5 }} />}
            <span className="ask-ico" style={{ background: x.tile }}><img src={x.icon} alt="" /></span>
            <span className="ask-name">{x.name}</span>
          </span>
        ))}
      </div>
      <AnimatePresence mode="wait">
        <motion.div key={ch.id} className={`ask-win ask-${ch.id}`} initial={{ opacity: 0, y: 14, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: -10, scale: 0.98 }} transition={{ duration: 0.35, ease }}>
          <div className="ask-msg ask-q">
            <span className="ask-av">{ch.who[0]}</span>
            <div><b>{ch.who}</b><p><TypedText text={ch.q} /></p></div>
          </div>
          {phase >= 1 && (
            <motion.div className="ask-msg ask-a" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.3 }}>
              <span className="ask-av ask-av-s"><Mark size={26} /></span>
              <div>
                <b>Syncline</b>
                {phase === 1 ? (
                  <p className="ask-dots"><i /><i /><i /></p>
                ) : (
                  <>
                    <p><TypedText text={ch.a} speed={14} /></p>
                    <motion.span className="ask-btn" initial={{ opacity: 0, scale: 0.8 }} animate={{ opacity: 1, scale: 1 }} transition={{ type: "spring", bounce: 0.5, duration: 0.5, delay: 1.1 }}>{ch.act}</motion.span>
                  </>
                )}
              </div>
            </motion.div>
          )}
        </motion.div>
      </AnimatePresence>
    </div>
  );
}


/* Steps through a sequence while the card is on screen, then holds and starts again. */
function useSequence(durations: number[], hold: number) {
  const ref = useRef<HTMLDivElement>(null);
  const inView = true; // always playing, not only when on screen
  const [step, setStep] = useState(0);
  useEffect(() => {
    if (!inView) return;
    const last = step >= durations.length;
    const t = setTimeout(() => setStep(last ? 0 : step + 1), last ? hold : durations[step]);
    return () => clearTimeout(t);
  }, [inView, step]);
  return [ref, step] as const;
}

/* 3. The right owner: each flag travels down a wire to the person who owns it */
const ROUTE_FLAGS = [
  { p: "Checkout", t: "timeout is 60s, docs say 30s", to: 2 },
  { p: "Payments", t: "expire_by is optional now", to: 0 },
  { p: "Refunds", t: "speed=optimum was removed", to: 1 },
];
const OWNERS = [
  { h: "ananya", p: "Payments", via: "Slack", y: 34 },
  { h: "rahul", p: "Refunds", via: "Jira", y: 105 },
  { h: "priya", p: "Checkout", via: "Slack", y: 176 },
];
const wire = (y: number) => `M128 105 C 158 105, 152 ${y}, 184 ${y}`;
function Router() {
  const [ref, k] = useSequence([2300, 2300], 2300);
  const f = ROUTE_FLAGS[k];
  return (
    <div className="rt" ref={ref} aria-hidden="true">
      <svg className="rt-wires" viewBox="0 0 320 210">
        {OWNERS.map((o, i) => <path key={o.h} d={wire(o.y)} className={f.to === i ? "on" : ""} />)}
      </svg>
      <motion.span key={`dot-${k}`} className="rt-dot" style={{ offsetPath: `path("${wire(OWNERS[f.to].y)}")` }} initial={{ offsetDistance: "0%", opacity: 0 }} animate={{ offsetDistance: "100%", opacity: [0, 1, 1, 0] }} transition={{ duration: 0.8, delay: 0.45, ease: "easeInOut" }} />
      <AnimatePresence mode="popLayout">
        <motion.div key={`flag-${k}`} className="rt-flag" initial={{ x: -30, opacity: 0, rotate: -4 }} animate={{ x: 0, opacity: 1, rotate: 0 }} exit={{ x: 24, opacity: 0, scale: 0.9 }} transition={{ type: "spring", bounce: 0.3, duration: 0.6 }}>
          <span className="rt-tag">New flag</span>
          <b>{f.p}</b>
          <span>{f.t}</span>
        </motion.div>
      </AnimatePresence>
      <ul className="rt-owners">
        {OWNERS.map((o, i) => {
          const hit = f.to === i;
          return (
            <li key={o.h} className={hit ? "hit" : ""} style={{ top: o.y }}>
              <motion.span className="rt-av" animate={hit ? { scale: [1, 1.18, 1] } : { scale: 1 }} transition={{ duration: 0.5, delay: hit ? 1.2 : 0 }}>{o.h[0].toUpperCase()}</motion.span>
              <span className="rt-who"><b>@{o.h}</b><em>{o.p}</em></span>
              <AnimatePresence>
                {hit && (
                  <motion.span key={`t-${k}`} className="rt-via" initial={{ opacity: 0, y: 6, scale: 0.8 }} animate={{ opacity: 1, y: 0, scale: 1, transition: { type: "spring", bounce: 0.5, duration: 0.5, delay: 1.2 } }} exit={{ opacity: 0, transition: { duration: 0.12 } }}>
                    via {o.via}
                  </motion.span>
                )}
              </AnimatePresence>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/* 4. Fixes arrive as pull requests: the page gets corrected, the PR slides in, a cursor merges it */
function FixFlow() {
  const [ref, s] = useSequence([1000, 1300, 900, 1100, 1000], 3000);
  const merged = s >= 5;
  return (
    <div className="ff" ref={ref} aria-hidden="true">
      <div className="ff-page">
        <div className="ff-url">
          <span>docs.acmepay.dev/checkout/config</span>
          <AnimatePresence>{merged && <motion.em initial={{ opacity: 0, scale: 0.7 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0 }} transition={{ type: "spring", bounce: 0.5, duration: 0.5 }}>Live</motion.em>}</AnimatePresence>
        </div>
        <div className="ff-row"><span>currency</span><span>INR</span></div>
        <div className={`ff-row ${s === 0 ? "ff-bad" : ""} ${merged ? "ff-fixed" : ""}`}>
          <span>timeout</span>
          <span>
            <span className={s >= 1 ? "ff-old struck" : "ff-old"}>30s</span>
            {s >= 1 && <motion.span className="ff-new" initial={{ clipPath: "inset(0 100% 0 0)" }} animate={{ clipPath: "inset(0 0% 0 0)" }} transition={{ duration: 0.5, delay: 0.25, ease: "linear" }}>60s</motion.span>}
          </span>
        </div>
        <div className="ff-row"><span>retries</span><span>3</span></div>
        <AnimatePresence initial={false}>
          {s >= 2 && (
            <motion.div className={`ff-row ff-added ${merged ? "ff-fixed" : ""}`} initial={{ height: 0, opacity: 0 }} animate={{ height: 30, opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.4, ease }}>
              <span>upi_intent</span><span>true</span>
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      <AnimatePresence>
        {s >= 3 && (
          <motion.div className="ff-pr" initial={{ y: 40, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: 20, opacity: 0 }} transition={{ type: "spring", bounce: 0.25, duration: 0.6 }}>
            <div className="ff-pr-l">
              <span className={`ff-state ${merged ? "m" : ""}`}>{merged ? "Merged" : "Open"}</span>
              <span className="ff-title">PR #482 · fix checkout config</span>
              <span className="ff-meta"><b className="add">+2</b> <b className="del">−1</b> · quotes verified</span>
            </div>
            <motion.span className={`ff-merge ${merged ? "done" : ""}`} animate={s === 5 ? { scale: [1, 0.92, 1] } : {}} transition={{ duration: 0.25 }}>{merged ? "✓ Merged" : "Merge"}</motion.span>
          </motion.div>
        )}
      </AnimatePresence>

      <motion.svg
        className="ff-cursor"
        width="22" height="22" viewBox="0 0 24 24"
        initial={false}
        animate={s === 4 ? { left: "84%", top: "82%", opacity: 1 } : s === 5 ? { left: "84%", top: "82%", opacity: 0 } : { left: "46%", top: "10%", opacity: 0 }}
        transition={s === 4 ? { duration: 0.8, ease } : s === 5 ? { duration: 0.3, delay: 0.9 } : { duration: 0 }}
      >
        <path d="M5 3l14 8-6 1.5L10 19z" fill="#111114" stroke="#FFF" strokeWidth="1.5" strokeLinejoin="round" />
      </motion.svg>
    </div>
  );
}

/* 5. Works with your docs stack: tiles slide through a scanner that names what it finds */
const STACK = [
  { name: "Docusaurus", src: docusaurus, bg: "#FFFFFF", file: "docusaurus.config.js" },
  { name: "Mintlify", src: mintlify, bg: "#0B0D0E", file: "mint.json" },
  { name: "GitHub", src: github, bg: "#0D1117", file: "README.md + /docs" },
  { name: "Nextra", src: nextra, bg: "#FFFFFF", file: "theme.config.tsx" },
  { name: "MkDocs", src: mkdocs, bg: "#526CFE", file: "mkdocs.yml" },
  { name: "OpenAPI", src: openapi, bg: "#FFFFFF", file: "openapi.yaml" },
];
const TILE = 72;
const STEP = TILE + 22;
function StackScanner() {
  const N = STACK.length;
  const ref = useRef<HTMLDivElement>(null);
  const inView = true; // always playing, not only when on screen
  const [k, setK] = useState(N);
  const [instant, setInstant] = useState(false);
  useEffect(() => {
    if (!inView) return;
    if (k >= 2 * N) {
      const t = setTimeout(() => { setInstant(true); setK(N); }, 700);
      return () => clearTimeout(t);
    }
    if (instant) {
      const t = requestAnimationFrame(() => setInstant(false));
      return () => cancelAnimationFrame(t);
    }
    const t = setTimeout(() => setK((v) => v + 1), 1700);
    return () => clearTimeout(t);
  }, [inView, k, instant]);
  const row = [...STACK, ...STACK, ...STACK];
  const cur = STACK[k % N];
  return (
    <div className="sc" ref={ref} aria-hidden="true">
      <div className="sc-lens"><i /><i /><i /><i /><span className="sc-beam" key={k} /></div>
      <motion.div className="sc-track" initial={false} animate={{ x: -(k * STEP + TILE / 2) }} transition={instant ? { duration: 0 } : { type: "spring", bounce: 0.15, duration: 0.7 }}>
        {row.map((t, i) => {
          const on = i === k;
          return (
            <motion.span key={i} className={`sc-tile ${on ? "on" : ""}`} animate={{ scale: on ? 1.12 : 0.86, rotate: on ? 0 : (i % 2 ? 7 : -7), y: on ? -4 : 0 }} transition={instant ? { duration: 0 } : { type: "spring", bounce: 0.3, duration: 0.6 }}>
              <ToolDockTile style={{ background: t.bg }}><img src={t.src} alt="" style={{ width: "54%", height: "54%" }} /></ToolDockTile>
            </motion.span>
          );
        })}
      </motion.div>
      <AnimatePresence mode="wait">
        <motion.div key={cur.name} className="sc-label" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.25, delay: 0.25 }}>
          <span className="sc-ok">✓</span><b>{cur.name}</b><code>{cur.file}</code>
        </motion.div>
      </AnimatePresence>
    </div>
  );
}


/* 6. Docs health: a gauge filling up across the week while open flags drain away */
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri"];
const SCORES = [62, 71, 80, 89, 96];
const OPEN = [9, 6, 4, 2, 0];
function HealthGauge() {
  const [ref, d] = useSequence([1300, 1300, 1300, 1300], 3000);
  const C = 2 * Math.PI * 54;
  const score = SCORES[d];
  return (
    <div className="hg" ref={ref} aria-hidden="true">
      <div className="hg-gauge">
        <svg viewBox="0 0 140 140">
          <circle cx="70" cy="70" r="54" className="hg-track" />
          <motion.circle cx="70" cy="70" r="54" className="hg-arc" strokeDasharray={C} initial={false} animate={{ strokeDashoffset: C * (1 - score / 100) }} transition={{ duration: 0.9, ease }} />
        </svg>
        <div className="hg-num">
          <AnimatePresence mode="popLayout" initial={false}>
            <motion.b key={score} initial={{ y: 14, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: -14, opacity: 0 }} transition={{ type: "spring", bounce: 0, duration: 0.45 }}>{score}%</motion.b>
          </AnimatePresence>
          <span>docs health</span>
        </div>
      </div>
      <div className="hg-week">
        <p className="hg-h"><b>{OPEN[d]}</b> open flags</p>
        <ul>
          {DAYS.map((day, i) => (
            <li key={day} className={i === d ? "on" : ""}>
              <span className="hg-bar"><motion.i initial={false} animate={{ height: i <= d ? `${12 + OPEN[i] * 8}px` : "0px", backgroundColor: OPEN[i] === 0 ? "#14C98A" : "#FF5A1F" }} transition={{ duration: 0.5, ease }} /></span>
              {i === d && <motion.span layoutId="hg-day" className="hg-pill" transition={{ type: "spring", bounce: 0.2, duration: 0.5 }} />}
              <span className="hg-day">{day}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

const CARDS = [
  { cls: "fg-a", title: "Reads only what changed overnight", sub: "Repos with doc changes get read. The rest are skipped.", art: <MorningCheck />, top: true },
  { cls: "fg-b", title: "Ask it from anywhere", sub: "Slack, Claude, ChatGPT or Cursor over MCP. Same answer, wherever your team asks.", art: <AskAnywhere />, top: true },
  { cls: "fg-c", title: "The right owner, every time", sub: "Every flag lands with the person who owns that product, where they already work.", art: <Router />, top: true },
  { cls: "fg-d", title: "Fixes arrive as pull requests", sub: "Syncline corrects the page, opens the PR, and you merge it.", art: <FixFlow />, top: true },
  { cls: "fg-e", title: "Works with your docs stack", sub: "Syncline spots your docs framework and the files that matter on its own.", art: <StackScanner />, top: true },
  { cls: "fg-f", title: "Watch docs health climb", sub: "Open flags drain away as fixes merge. Example figures.", art: <HealthGauge />, top: true },
];

type Card = (typeof CARDS)[number];

function Grid({ cards, offset }: { cards: Card[]; offset: number }) {
  return (
    <motion.div className="fg" initial="hidden" whileInView="show" viewport={{ once: true, margin: "0px 0px -10% 0px" }}>
      {cards.map((c, i) => (
        <motion.article key={c.title} custom={i + offset} variants={card} className={`fg-card ${c.cls} ${c.top ? "fg-top" : "fg-bottom"}`}>
          <div className="fg-text">
            <h3>{c.title}</h3>
            <p>{c.sub}</p>
          </div>
          <div className="fg-art">{c.art}</div>
        </motion.article>
      ))}
    </motion.div>
  );
}

export default function Bento() {
  return (
    <section className="section" id="features">
      <div className="wrap">
        <div className="intro">
          <p className="kicker">Features</p>
          <SplitHeading text="Everything your docs need to keep up" />
          <p className="intro-lead">Built for teams that ship fast and still want docs customers can trust.</p>
        </div>
        <Grid cards={CARDS} offset={0} />
      </div>
    </section>
  );
}
