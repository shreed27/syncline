import { AnimatePresence, motion, useMotionValueEvent, useScroll, useTransform } from "motion/react";
import { useRef, useState } from "react";
import { useFitZoom, useFollow } from "../components/scroll";
import AppWindow from "../components/AppWindow";

// How it works, pinned: the step cards and the app stay on screen while the visitor scrolls,
// and the scroll moves through Connect → Check → Spot → Fix. Each card's bar fills with scroll.
const STEPS = [
  { panel: 0, title: "Connect", body: "Link your product repos and your docs repo. Takes five minutes.", live: "Switching on four repos and mapping each one to its docs section.", glow: "255, 90, 31",
    icon: <path d="M10 14a4 4 0 0 0 5.66 0l3-3a4 4 0 0 0-5.66-5.66l-1 1M14 10a4 4 0 0 0-5.66 0l-3 3a4 4 0 0 0 5.66 5.66l1-1" /> },
  { panel: 1, title: "Check", body: "Every morning Syncline reads what your team shipped overnight.", live: "7:00 AM. Reading only the repos whose docs changed overnight.", glow: "79, 123, 255",
    icon: <><circle cx="12" cy="12" r="8" /><path d="M12 8v4l2.5 2.5" /></> },
  { panel: 2, title: "Spot", body: "It finds the pages that no longer match, with proof from both sides.", live: "checkout-sdk says 60s. The live docs page still says 30s.", glow: "255, 90, 31",
    icon: <><circle cx="11" cy="11" r="6" /><path d="m20 20-4.5-4.5" /></> },
  { panel: 4, title: "Fix", body: "The fix arrives as a pull request. You review and merge.", live: "PR #482 is ready. Review it like any other pull request.", glow: "20, 201, 138",
    icon: <><circle cx="6" cy="6" r="2" /><circle cx="6" cy="18" r="2" /><circle cx="18" cy="18" r="2" /><path d="M6 8v8M8 6h5a5 5 0 0 1 5 5v5" /></> },
];
const N = STEPS.length;

function Line({ step }: { step: number }) {
  return (
    <span className="how-line" aria-hidden="true">
      <motion.i initial={false} animate={{ scaleX: step / (N - 1) }} transition={{ duration: 0.7, ease: [0.22, 1, 0.36, 1] }} />
    </span>
  );
}


export default function Flow() {
  const runway = useRef<HTMLDivElement>(null);
  const fitRef = useRef<HTMLDivElement>(null);
  // Scroll position, followed at a capped speed so a fast scroll still plays every step and every check inside it.
  // `active` is the step on screen; `sub` (0–1) is how far through that step's own actions we are.
  const [active, setActive] = useState(0);
  const [sub, setSub] = useState(0);
  useFitZoom(fitRef, [active]);
  const { scrollYProgress } = useScroll({ target: runway, offset: ["start 84px", "end end"] });
  const followed = useFollow(scrollYProgress, 0.6);
  useMotionValueEvent(followed, "change", (v) => {
    const x = Math.min(N - 0.001, Math.max(0, v * N));
    const step = Math.floor(x);
    setActive(step);
    setSub(Math.round((x - step) * 50) / 50);
  });
  // The window tilts up into place as the section arrives.
  const { scrollYProgress: enter } = useScroll({ target: runway, offset: ["start end", "start 84px"] });
  const rotateX = useTransform(enter, [0, 1], [22, 0]);
  const scale = useTransform(enter, [0, 1], [0.88, 1]);
  const y = useTransform(enter, [0, 1], [60, 0]);

  const jump = (i: number) => {
    const el = runway.current;
    if (!el) return;
    const top = el.getBoundingClientRect().top + window.scrollY;
    const distance = el.offsetHeight - window.innerHeight + 84;
    window.scrollTo({ top: top - 84 + distance * ((i + 0.05) / N), behavior: "smooth" });
  };

  return (
    <section className="how" id="flow">
      <div className="how-runway" ref={runway} style={{ height: `${N * 70 + 60}vh` }}>
        <div className="how-pin">
          <div className="wrap how-fit" ref={fitRef}>
            <div className="pin-intro">
              <p className="kicker">How it works</p>
              <h2>Set it up once. Wake up to fixes.</h2>
              <p>Keep scrolling to watch one morning, from connecting repos to merging the fix.</p>
            </div>
            <div className="how-steps" role="tablist" aria-label="How Syncline works">
              <Line step={active} />
              {STEPS.map((st, i) => (
                <button key={st.title} type="button" role="tab" aria-selected={active === i} className={`how-step ${active === i ? "on" : ""} ${active > i ? "done" : ""}`} onClick={() => jump(i)}>
                  <span className="how-node">
                    {active === i && <motion.span layoutId="how-ring" className="how-ring" transition={{ type: "spring", bounce: 0.25, duration: 0.6 }} />}
                    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      {active > i ? <path d="M5 12.5l4.5 4.5L19 7.5" /> : st.icon}
                    </svg>
                  </span>
                  <span className="how-t">{st.title}</span>
                  <span className="how-b">{st.body}</span>
                </button>
              ))}
            </div>
            <div className="how-stage-wrap">
              <motion.div className="how-glow" aria-hidden="true" animate={{ background: `radial-gradient(closest-side, rgba(${STEPS[active].glow}, .4), transparent)` }} transition={{ duration: 0.8 }} />
              <motion.div className="how-stage" style={{ rotateX, scale, y }}>
                <AppWindow step={STEPS[active].panel} sub={sub} />
              </motion.div>
            </div>
            <div className="how-live" aria-live="polite">
              <span className="how-live-n">Step {active + 1} of {N}</span>
              <AnimatePresence mode="wait">
                <motion.span key={active} className="how-live-t" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} transition={{ duration: 0.3 }}>
                  {STEPS[active].live}
                </motion.span>
              </AnimatePresence>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
