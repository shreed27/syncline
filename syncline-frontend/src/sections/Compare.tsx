import { AnimatePresence, motion, useMotionValueEvent, useScroll, useTransform, type MotionValue } from "motion/react";
import { useRef, useState, type Ref } from "react";
import { Mark } from "../components/Logo";
import { useFitZoom, useFollow } from "../components/scroll";

// Same change, two timelines, driven by scroll. On wide screens the race is pinned while you scroll
// through it; scroll position moves the time ruler, lights each event, fills the rails and runs the counters.
// The Syncline lane is done a third of the way in; the other one takes the whole scroll.
const WITHOUT = [
  { t: "Mon 6:12 PM", h: "checkout-sdk ships a 60s timeout", d: "The docs page still says 30s." },
  { t: "Day 4", h: "Integrations start timing out", d: "Developers followed the docs." },
  { t: "Day 9", h: "Support ticket #2291", d: "“Your docs are wrong.”" },
  { t: "Day 13", h: "Someone digs through 140 merged PRs", d: "Finally finds the change." },
  { t: "Day 20", h: "Page fixed by hand", d: "Until the next release." },
];
const WITH = [
  { t: "Mon 6:12 PM", h: "checkout-sdk ships a 60s timeout", d: "The docs page still says 30s." },
  { t: "Tue 7:00 AM", h: "Syncline flags /checkout/config", d: "With the line from both files." },
  { t: "Tue 7:03 AM", h: "Fix PR #482 lands in #docs", d: "Routed to @priya, who owns Checkout." },
  { t: "Tue 9:15 AM", h: "Merged. The page is right.", d: "Before a single customer noticed." },
];
// Where in the scroll (0–1) each event lights up.
const BAD_AT = [0.02, 0.2, 0.4, 0.6, 0.8];
const GOOD_AT = [0.02, 0.13, 0.25, 0.37];

function Event({ p, at, next, e, kind }: { p: MotionValue<number>; at: number; next: number; e: (typeof WITH)[number]; kind: "bad" | "good" }) {
  // The newest event is "now": it gets a tinted card and a pulsing ring until the next one arrives.
  const now = useTransform(p, next > 1 ? [at - 0.01, at + 0.02] : [at - 0.01, at + 0.02, next - 0.01, next + 0.02], next > 1 ? [0, 1] : [0, 1, 1, 0]);
  const opacity = useTransform(p, [at - 0.03, at + 0.02], [0.16, 1]);
  const x = useTransform(p, [at - 0.03, at + 0.02], [10, 0]);
  const scale = useTransform(p, [at - 0.02, at + 0.01, at + 0.04], [0.5, 1.4, 1]);
  const bg = useTransform(p, [at - 0.01, at + 0.01], ["#D4D4D8", kind === "good" ? "#14C98A" : "#FF5A1F"]);
  return (
    <motion.li style={{ opacity, x }}>
      <motion.span className="lane-now" style={{ opacity: now }} aria-hidden="true" />
      <motion.span className="lane-ping" style={{ opacity: now }} aria-hidden="true" />
      <motion.span className="lane-dot" style={{ scale, backgroundColor: bg }} />
      <span className="lane-t">{e.t}</span>
      <span className="lane-h">{e.h}</span>
      <span className="lane-d">{e.d}</span>
    </motion.li>
  );
}

function Counter({ p, at, values, unit }: { p: MotionValue<number>; at: number[]; values: number[]; unit: string }) {
  const n = useTransform(p, at, values);
  const [v, setV] = useState(0);
  useMotionValueEvent(n, "change", (x) => setV(Math.round(x)));
  return <b>{v} {unit}{v === 1 ? "" : "s"}</b>;
}

function Lane({ p, kind, laneRef }: { p: MotionValue<number>; kind: "bad" | "good"; laneRef?: Ref<HTMLDivElement> }) {
  const items = kind === "good" ? WITH : WITHOUT;
  const at = kind === "good" ? GOOD_AT : BAD_AT;
  const rail = useTransform(p, [at[0], at[at.length - 1]], [0, 1]);
  const [done, setDone] = useState(false);
  useMotionValueEvent(p, "change", (x) => setDone(x >= at[at.length - 1] + 0.03));
  return (
    <div className={`lane lane-${kind}`} ref={laneRef}>
      <div className="lane-head">
        <p className="lane-title">{kind === "good" ? <><Mark size={22} /> With Syncline</> : "Without Syncline"}</p>
        <div className="lane-clock">
          <span>Docs wrong for</span>
          {kind === "good"
            ? <Counter p={p} at={GOOD_AT} values={[0, 13, 13, 15]} unit="hour" />
            : <Counter p={p} at={BAD_AT} values={[0, 4, 9, 13, 20]} unit="day" />}
        </div>
      </div>
      <ol className="lane-list">
        <span className="lane-rail" aria-hidden="true"><motion.i style={{ scaleY: rail }} /></span>
        {items.map((e, i) => <Event key={e.t + e.h} p={p} at={at[i]} next={at[i + 1] ?? 2} e={e} kind={kind} />)}
      </ol>
      <AnimatePresence>
        {done && (
          <motion.p className="lane-result" initial={{ opacity: 0, scale: 0.85, y: 8 }} animate={{ opacity: 1, scale: 1, y: 0 }} exit={{ opacity: 0, scale: 0.9 }} transition={{ type: "spring", bounce: 0.45, duration: 0.6 }}>
            {kind === "good" ? "Fixed before standup" : "Found by a customer"}
          </motion.p>
        )}
      </AnimatePresence>
    </div>
  );
}

export default function Compare() {
  const runway = useRef<HTMLDivElement>(null);
  const fitRef = useRef<HTMLDivElement>(null);
  useFitZoom(fitRef, [], 84);
  const { scrollYProgress } = useScroll({ target: runway, offset: ["start 84px", "end end"] });
  // Capped follower: a fast scroll catches up over a couple of seconds instead of jumping, so every event plays.
  const p = useFollow(scrollYProgress, 0.6);
  return (
    <section className="section compare">
      <div className="race-runway" ref={runway} style={{ height: "230vh" }}>
        <div className="race-pin">
          <div className="wrap race-fit" ref={fitRef}>
            <div className="pin-intro">
              <p className="kicker">Why Syncline</p>
              <h2>Same change. Two very different weeks.</h2>
              <p>One SDK release, one docs page that didn't keep up. Scroll to watch it play out.</p>
            </div>
            <div className="race">
              <Lane p={p} kind="bad" />
              <Lane p={p} kind="good" />
            </div>
            <p className="race-note">Example timeline with a made-up company.</p>
          </div>
        </div>
      </div>
    </section>
  );
}
