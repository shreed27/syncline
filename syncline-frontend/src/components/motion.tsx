import { animate, motion, useInView, useReducedMotion, type Variants } from "motion/react";
import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";

// One motion vocabulary for the whole page. Springs are critically damped (no bounce)
// except where the user's own action carried momentum (press, hover).
export const spring = { type: "spring", bounce: 0, duration: 0.7 } as const;
export const springSoft = { type: "spring", bounce: 0, duration: 0.9 } as const;
export const springPress = { type: "spring", bounce: 0.25, duration: 0.35 } as const;

const VIEW = { once: true, margin: "0px 0px -12% 0px" } as const;

/** Fade + rise into place when scrolled into view. */
export function Reveal({ children, delay = 0, y = 28, className, as = "div" }: { children: ReactNode; delay?: number; y?: number; className?: string; as?: "div" | "p" | "figure" | "article" }) {
  const C = motion[as];
  return (
    <C className={className} initial={{ opacity: 0, y }} whileInView={{ opacity: 1, y: 0 }} viewport={VIEW} transition={{ ...spring, delay }}>
      {children}
    </C>
  );
}

const wordsParent: Variants = { hidden: {}, show: { transition: { staggerChildren: 0.06 } } };
const wordChild: Variants = {
  hidden: { opacity: 0, y: "0.45em" },
  show: { opacity: 1, y: 0, transition: springSoft },
};

/** Heading whose words rise in one after another. Screen readers get the plain text. */
export function SplitHeading({ text, as = "h2", className, immediate = false, mark }: { text: string; as?: "h1" | "h2"; className?: string; immediate?: boolean; mark?: string | string[] }) {
  const C = motion[as];
  const words = text.split(" ");
  const marks = (Array.isArray(mark) ? mark : mark ? [mark] : []).map((m) => m.replace(/[^\w-]/g, "").toLowerCase());
  const isMarked = (w: string) => marks.includes(w.replace(/[^\w-]/g, "").toLowerCase());
  return (
    <C
      className={className}
      aria-label={text}
      variants={wordsParent}
      initial="hidden"
      {...(immediate ? { animate: "show" } : { whileInView: "show", viewport: VIEW })}
    >
      {words.map((w, i) => (
        <Fragment key={i}>
          <span className={`word-mask ${isMarked(w) ? "word-hl" : ""}`} aria-hidden="true">
            <motion.span className="word" variants={wordChild}>{w}</motion.span>
          </span>
          {i < words.length - 1 ? " " : null}
        </Fragment>
      ))}
    </C>
  );
}

const listParent: Variants = { hidden: {}, show: { transition: { staggerChildren: 0.09, delayChildren: 0.05 } } };
export const listItem: Variants = { hidden: { opacity: 0, y: 22 }, show: { opacity: 1, y: 0, transition: spring } };

/** A list whose children (motion elements using `listItem`) arrive in sequence. */
export function Stagger({ children, className, as = "div" }: { children: ReactNode; className?: string; as?: "div" | "ol" | "ul" | "dl" }) {
  const C = motion[as];
  return (
    <C className={className} variants={listParent} initial="hidden" whileInView="show" viewport={VIEW}>
      {children}
    </C>
  );
}

/** Counts up to a number the first time it's seen. */
export function CountUp({ to, prefix = "" }: { to: number; prefix?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const seen = useInView(ref, { once: true });
  const reduce = useReducedMotion();
  const [val, setVal] = useState(reduce ? to : 0);
  useEffect(() => {
    if (!seen || reduce) return;
    const c = animate(0, to, { duration: 1.1, ease: [0.16, 1, 0.3, 1], onUpdate: (v) => setVal(Math.round(v)) });
    return () => c.stop();
  }, [seen, to, reduce]);
  return <span ref={ref} aria-label={`${prefix}${to}`}>{prefix}{val}</span>;
}
