import { useAnimationFrame, useMotionValue, useMotionValueEvent, useScroll, type MotionValue } from "motion/react";
import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";

/** Follows a scroll value but never faster than `speed` per second, so a fast scroll still plays every step in order. */
export function useFollow(source: MotionValue<number>, speed = 0.4) {
  const out = useMotionValue(source.get());
  useAnimationFrame((_, dt) => {
    const cur = out.get();
    const goal = source.get();
    if (Math.abs(goal - cur) < 0.0005) { if (cur !== goal) out.set(goal); return; }
    const step = (speed * Math.min(dt, 64)) / 1000;
    out.set(cur + Math.max(-step, Math.min(step, goal - cur)));
  });
  return out;
}

type Offset = NonNullable<Parameters<typeof useScroll>[0]>["offset"];

/** Splits an element's trip through the screen into `count` steps: scroll down to go forward, up to rewind. */
export function useScrollSteps(count: number, speed = 0.45, offset: Offset = ["start 85%", "end 62%"]) {
  const ref = useRef<HTMLDivElement>(null);
  const shared = useContext(ScrollProgress);
  const { scrollYProgress } = useScroll({ target: ref, offset });
  const p = useFollow(shared ?? scrollYProgress, speed);
  const [step, setStep] = useState(0);
  useMotionValueEvent(p, "change", (v) => setStep(Math.min(count - 1, Math.max(0, Math.floor(v * count)))));
  return [ref, step] as const;
}

/** When set, cards inside take their progress from this (a pinned row) instead of their own trip through the screen. */
export const ScrollProgress = createContext<MotionValue<number> | null>(null);

/** True on screens wide enough to pin sections while scrolling. */
export function useWide(q = "(min-width: 861px)") {
  const [wide, setWide] = useState(() => typeof window !== "undefined" && window.matchMedia(q).matches);
  useEffect(() => {
    const m = window.matchMedia(q);
    const on = () => setWide(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, [q]);
  return wide;
}

/**
 * Scales a pinned block down (CSS zoom) when it is taller than the screen space under the header,
 * so short laptops and small phones never cut off its bottom. Never scales up, never below `min`.
 * Measures with zoom removed and re-applies it in the same frame, so nothing flickers; reruns only
 * when the window resizes or one of `deps` changes (e.g. the step on screen).
 */
export function useFitZoom(ref: RefObject<HTMLElement | null>, deps: unknown[] = [], top = 72, pad = 16, min = 0.62) {
  // Tallest height seen at the current screen size, so the scale stays put from step to step.
  const tallest = useRef({ h: 0, w: 0, vh: 0 });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const fit = () => {
      const prev = el.style.zoom;
      el.style.zoom = "";
      const t = tallest.current;
      if (t.w !== window.innerWidth || t.vh !== window.innerHeight) { t.h = 0; t.w = window.innerWidth; t.vh = window.innerHeight; }
      t.h = Math.max(t.h, el.getBoundingClientRect().height);
      const natural = t.h;
      const parent = el.parentElement;
      const cs = parent ? getComputedStyle(parent) : null;
      const stickyTop = cs && cs.position === "sticky" ? (parseFloat(cs.top) || top) + (parseFloat(cs.paddingTop) || 0) : top;
      const avail = window.innerHeight - stickyTop - pad;
      const next = natural > avail ? Math.max(min, avail / natural) : 1;
      // Snap to steps of 0.02 so tiny height changes don't nudge the scale.
      const snapped = next >= 1 ? "" : (Math.floor(next * 50) / 50).toFixed(2);
      el.style.zoom = snapped || "";
      if (prev === el.style.zoom) return;
    };
    fit();
    const late = setTimeout(fit, 450); // once the step's own entrance has settled
    window.addEventListener("resize", fit);
    return () => { clearTimeout(late); window.removeEventListener("resize", fit); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ref, top, pad, min, ...deps]);
}
