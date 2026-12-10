import { AnimatePresence, animate, motion, useMotionTemplate, useMotionValue, useTransform } from "motion/react";
import { useEffect, useRef, useState, type PointerEvent as RPointerEvent } from "react";
import { spring } from "../components/motion";
import LogoCloud from "../components/LogoCloud";
import { Mark } from "../components/Logo";

const ease = [0.16, 1, 0.3, 1] as const;

// One docs page, twice: as it is after a release nobody documented (left), and after Syncline (right).
// The divider sweeps across on its own; drag it to compare. Made-up company.
function Page({ fixed }: { fixed: boolean }) {
  return (
    <div className={`ba-page ${fixed ? "ba-fixed" : "ba-stale"}`}>
      <p className="ba-crumb">Checkout / Guides</p>
      <p className="ba-h">Create a checkout</p>
      <p className="ba-p">Pass these options when you create a session. Sessions expire after the timeout.</p>
      <pre className="ba-code">
        <span>checkout.create({"{"}</span>
        <span>  amount: 49900,</span>
        <span>  timeout: <b className={fixed ? "ok" : "bad"}>{fixed ? "60" : "30"}</b>,</span>
        <span>  upi_intent: {fixed ? <b className="ok">true</b> : <b className="bad">???</b>},</span>
        <span>{"})"}</span>
      </pre>
      <div className="ba-table">
        <div className="ba-tr ba-th"><span>Option</span><span>Default</span></div>
        <div className="ba-tr"><span>currency</span><span>INR</span></div>
        <div className={`ba-tr ${fixed ? "ok" : "bad"}`}>
          <span>timeout</span>
          <span><b>{fixed ? "60s" : "30s"}</b><em>{fixed ? "Matches checkout-sdk" : "Wrong since v4.2"}</em></span>
        </div>
        <div className={`ba-tr ${fixed ? "ok" : "bad"}`}>
          <span>upi_intent</span>
          <span><b>{fixed ? "true" : "not documented"}</b><em>{fixed ? "Newly documented" : "Shipped in v4.2"}</em></span>
        </div>
        <div className={`ba-tr ${fixed ? "ok" : "bad"}`}>
          <span>speed</span>
          <span><b>{fixed ? "removed" : '"optimum"'}</b><em>{fixed ? "Gone from the API" : "Removed in v4"}</em></span>
        </div>
      </div>
    </div>
  );
}

function BeforeAfter() {
  const box = useRef<HTMLDivElement>(null);
  const pos = useMotionValue(78);
  const userAt = useRef(0);
  const clip = useMotionTemplate`inset(0 0 0 ${pos}%)`;
  const left = useMotionTemplate`${pos}%`;
  const beforeOpacity = useTransform(pos, [10, 30], [0, 1]);
  const afterOpacity = useTransform(pos, [70, 90], [1, 0]);

  // Sweep back and forth on its own; pause while the visitor drags, resume a few seconds later.
  useEffect(() => {
    let stop = false;
    let ctl: ReturnType<typeof animate> | null = null;
    const run = async () => {
      while (!stop) {
        if (Date.now() - userAt.current < 3500) { await new Promise((r) => setTimeout(r, 400)); continue; }
        ctl = animate(pos, 22, { duration: 2.4, ease: [0.65, 0, 0.35, 1] });
        await ctl; if (stop) break;
        await new Promise((r) => setTimeout(r, 1400));
        if (Date.now() - userAt.current < 3500) continue;
        ctl = animate(pos, 78, { duration: 2.4, ease: [0.65, 0, 0.35, 1] });
        await ctl;
        await new Promise((r) => setTimeout(r, 1400));
      }
    };
    run();
    return () => { stop = true; ctl?.stop(); };
  }, [pos]);

  const move = (e: RPointerEvent<HTMLDivElement>) => {
    const r = box.current?.getBoundingClientRect();
    if (!r) return;
    userAt.current = Date.now();
    pos.stop();
    pos.set(Math.min(96, Math.max(4, ((e.clientX - r.left) / r.width) * 100)));
  };

  return (
    <motion.div
      className="ba"
      initial={{ opacity: 0, y: 48 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 1.1, delay: 0.45, ease }}
    >
      <div className="ba-chrome">
        <span className="ba-lights"><i /><i /><i /></span>
        <span className="ba-url">docs.acmepay.dev/checkout/create</span>
      </div>
      <div
        className="ba-view"
        ref={box}
        role="img"
        aria-label="Before and after: on the left the docs page shows a 30 second timeout and a removed option; on the right, after Syncline, it shows 60 seconds and documents the new upi_intent option"
        onPointerDown={(e) => { (e.target as HTMLElement).setPointerCapture?.(e.pointerId); move(e); }}
        onPointerMove={(e) => { if (e.buttons) move(e); }}
      >
        <Page fixed={false} />
        <motion.div className="ba-top" style={{ clipPath: clip }}><Page fixed /></motion.div>
        <motion.span className="ba-tag ba-tag-l" style={{ opacity: beforeOpacity }}>Before · after a release</motion.span>
        <motion.span className="ba-tag ba-tag-r" style={{ opacity: afterOpacity }}>After Syncline</motion.span>
        <motion.div className="ba-handle" style={{ left }}>
          <span className="ba-knob"><Mark size={26} /></span>
        </motion.div>
      </div>
    </motion.div>
  );
}

const WORDS = ["fix themselves.", "stay accurate.", "never go stale."];

function Rotator() {
  const [i, setI] = useState(0);
  useEffect(() => {
    const t = setTimeout(() => setI((v) => (v + 1) % WORDS.length), i === 0 ? 3200 : 2600);
    return () => clearTimeout(t);
  }, [i]);
  return (
    <motion.span className="rot" layout transition={{ type: "spring", bounce: 0.2, duration: 0.6 }}>
      <AnimatePresence mode="popLayout" initial={false}>
        <motion.span
          key={WORDS[i]}
          className="rot-word"
          initial={{ y: "70%", opacity: 0 }}
          animate={{ y: "0%", opacity: 1 }}
          exit={{ y: "-70%", opacity: 0 }}
          transition={{ type: "spring", bounce: 0.15, duration: 0.6 }}
        >
          {WORDS[i]}
        </motion.span>
      </AnimatePresence>
    </motion.span>
  );
}

const TRUST = ["Runs every morning", "Writes the fix for you", "Nothing merges without your OK"];

export default function Hero() {
  // Mouse position drives a soft spotlight and a little parallax on the floating cards.
  const mx = useMotionValue(0.5);
  const my = useMotionValue(0.3);
  const lx = useTransform(mx, [0, 1], [-14, 14]);
  const ly = useTransform(my, [0, 1], [-10, 10]);
  const rx = useTransform(mx, [0, 1], [14, -14]);
  const ry = useTransform(my, [0, 1], [10, -10]);
  const onMove = (e: RPointerEvent<HTMLElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    mx.set((e.clientX - r.left) / r.width);
    my.set((e.clientY - r.top) / r.height);
  };
  return (
    <section className="hero" id="top" onPointerMove={onMove}>
      <div className="wrap hero-copy">
        <motion.a href="#report" className="pill" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ ...spring, delay: 0.1 }}>
          <span className="pill-new">Sample</span>
          <span className="pill-text">Your docs are wrong somewhere.<span className="pill-more"> See exactly where</span></span>
          <span className="pill-arrow" aria-hidden="true">→</span>
        </motion.a>

        <div className="hero-stage">
          <motion.div className="float float-l" style={{ x: lx, y: ly }} initial={{ opacity: 0, scale: 0.85, rotate: -8 }} animate={{ opacity: 1, scale: 1, rotate: -6 }} transition={{ type: "spring", bounce: 0.4, duration: 0.9, delay: 0.9 }} aria-hidden="true">
            <span className="float-tag bad">Drift found</span>
            <b>/checkout/create</b>
            <span>timeout says <s>30s</s>, code says 60s</span>
          </motion.div>
          <motion.div className="float float-r" style={{ x: rx, y: ry }} initial={{ opacity: 0, scale: 0.85, rotate: 8 }} animate={{ opacity: 1, scale: 1, rotate: 5 }} transition={{ type: "spring", bounce: 0.4, duration: 0.9, delay: 1.1 }} aria-hidden="true">
            <span className="float-tag ok">PR #482 merged</span>
            <b>Docs back in sync</b>
            <span>before standup, 9:15 AM</span>
          </motion.div>

          <h1 aria-label="Ship code. Your docs fix themselves.">
            <motion.span className="h1-line" initial={{ opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.8, ease }}>Ship code.</motion.span>
            <motion.span className="h1-line" initial={{ opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.8, delay: 0.15, ease }}>Your docs <Rotator /></motion.span>
          </h1>
        </div>

        <motion.p className="hero-lead" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ ...spring, delay: 0.35 }}>
          Syncline catches every doc page your last release broke, and opens the fix as a pull request.
        </motion.p>
        <motion.div className="hero-ctas" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ ...spring, delay: 0.5 }}>
          <motion.a href="#pricing" className="btn btn-primary btn-lg btn-shine" whileHover={{ y: -2 }} whileTap={{ scale: 0.97 }}>Get started</motion.a>
          <motion.a href="#report" className="btn btn-ghost btn-lg" whileHover={{ y: -2 }} whileTap={{ scale: 0.97 }}>See a sample report</motion.a>
        </motion.div>
        <motion.div className="hero-trust-wrap" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.7 }}>
          <ul className="hero-trust">
            {TRUST.map((t) => <li key={t}>{t}</li>)}
          </ul>
          {/* On small screens the line scrolls slowly so it stays on one line. */}
          <ul className="hero-trust hero-trust-copy" aria-hidden="true">
            {TRUST.map((t) => <li key={t}>{t}</li>)}
          </ul>
        </motion.div>
      </div>
      <div className="wrap">
        <BeforeAfter />
      </div>
      <LogoCloud />
    </section>
  );
}
