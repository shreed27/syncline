import { AnimatePresence, motion, useMotionValueEvent, useScroll, useSpring } from "motion/react";
import { useEffect, useState, type ReactNode } from "react";
import { Mark, Wordmark } from "./Logo";
import { CONFIG } from "../config";

const LINKS = [
  { id: "flow", href: "#flow", label: "How it works", desc: "One morning, from connect to merged fix" },
  { id: "features", href: "#features", label: "Features", desc: "Owners, chat, PRs, docs health" },
  { id: "pricing", href: "#pricing", label: "Pricing", desc: "From $19 a month, cancel anytime" },
  { id: "report", href: "#report", label: "Sample report", desc: "What Syncline finds in your docs" },
];
const SECTION_NAME: Record<string, string> = { top: "Home", flow: "How it works", report: "Sample report", features: "Features", pricing: "Pricing" };

const glide = { type: "spring", bounce: 0, duration: 0.5 } as const;

/** Which page section is in the middle of the screen right now. */
function useCurrentSection() {
  const [id, setId] = useState("top");
  useEffect(() => {
    const ids = ["top", "flow", "report", "features", "pricing"];
    const els = ids.map((i) => document.getElementById(i)).filter(Boolean) as HTMLElement[];
    const io = new IntersectionObserver(
      (entries) => entries.forEach((e) => e.isIntersecting && setId(e.target.id)),
      { rootMargin: "-45% 0px -50% 0px" },
    );
    els.forEach((el) => io.observe(el));
    return () => io.disconnect();
  }, []);
  return id;
}

function Magnetic({ children, className, href }: { children: ReactNode; className: string; href: string }) {
  return <motion.a href={href} className={className} whileTap={{ scale: 0.97 }}>{children}</motion.a>;
}

// At the top: a full-width bar whose highlight slides to the section you're on (or the link you hover).
// Once you scroll: a floating pill with the logo, a live clock and the current section, the main action,
// and a menu button ringed by your progress down the page. The menu opens a two-column panel.
export default function Header() {
  const { scrollY, scrollYProgress } = useScroll();
  const ring = useSpring(scrollYProgress, { stiffness: 120, damping: 24 });
  const [scrolled, setScrolled] = useState(false);
  const [open, setOpen] = useState(false);
  const [hover, setHover] = useState<string | null>(null);
  const current = useCurrentSection();
  useMotionValueEvent(scrollY, "change", (y) => { setScrolled(y > 120); if (y <= 120) setOpen(false); });

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const lit = hover ?? current;

  return (
    <header className={`nav ${scrolled ? "nav-pill" : "nav-full"}`}>
      <motion.div className="nav-box" layout transition={glide} style={{ borderRadius: scrolled ? 999 : 0 }}>
        <motion.a layout="position" transition={glide} href="#top" className="brand nav-brand" aria-label="Syncline, back to top" whileHover="hop">
          <motion.span variants={{ hop: { rotate: [0, -12, 10, 0], y: [0, -3, 0], transition: { duration: 0.5 } } }} style={{ display: "inline-flex" }}>
            <Mark size={32} />
          </motion.span>
          <Wordmark />
        </motion.a>

        <AnimatePresence mode="popLayout" initial={false}>
          {scrolled ? (
            <motion.span key="clock" className="nav-clock" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={glide}>
              <span className="pulse" aria-hidden="true" />
              <span className="nav-where">
                <AnimatePresence mode="popLayout" initial={false}>
                  <motion.span key={current} initial={{ y: 14, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: -14, opacity: 0 }} transition={{ type: "spring", bounce: 0.2, duration: 0.45 }}>
                    {SECTION_NAME[current] ?? "Home"}
                  </motion.span>
                </AnimatePresence>
              </span>
            </motion.span>
          ) : (
            <motion.nav key="links" aria-label="Main" className="nav-links" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={glide} onPointerLeave={() => setHover(null)}>
              {LINKS.map((l) => (
                <a key={l.label} href={l.href} onPointerEnter={() => setHover(l.id)} aria-current={current === l.id ? "true" : undefined} className={lit === l.id ? "on" : ""}>
                  {lit === l.id && <motion.span layoutId="nav-hi" className="nav-hi" transition={{ type: "spring", bounce: 0.2, duration: 0.45 }} />}
                  <span>{l.label}</span>
                </a>
              ))}
            </motion.nav>
          )}
        </AnimatePresence>

        <motion.div layout="position" transition={glide} className="nav-actions">
          {!scrolled && <a className="nav-ghost" href={CONFIG.salesUrl}>Talk to us</a>}
          <Magnetic href={CONFIG.signupUrl} className="nav-cta">
            Get started
            <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8h10M9 4l4 4-4 4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" /></svg>
          </Magnetic>
          <button className={`nav-menu ${scrolled ? "show" : ""}`} type="button" aria-expanded={open} aria-controls="nav-sheet" aria-label={open ? "Close menu" : "Open menu"} onClick={() => setOpen((o) => !o)}>
            <svg className="nav-ring" viewBox="0 0 50 50" aria-hidden="true">
              <circle cx="25" cy="25" r="23" className="nav-ring-bg" />
              <motion.circle cx="25" cy="25" r="23" className="nav-ring-fg" style={{ pathLength: ring }} />
            </svg>
            <motion.i animate={open ? { rotate: 45, y: 3.5 } : { rotate: 0, y: 0 }} />
            <motion.i animate={open ? { rotate: -45, y: -3.5 } : { rotate: 0, y: 0 }} />
          </button>
        </motion.div>
      </motion.div>

      <AnimatePresence>
        {open && (
          <motion.div id="nav-sheet" className="nav-sheet" initial={{ opacity: 0, y: -12, scale: 0.97 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: -8, scale: 0.98 }} transition={glide}>
            <nav aria-label="Menu" className="nav-sheet-links">
              {LINKS.map((l, i) => (
                <motion.a key={l.label} href={l.href} onClick={() => setOpen(false)} className={current === l.id ? "on" : ""} initial={{ opacity: 0, x: -10 }} animate={{ opacity: 1, x: 0 }} transition={{ ...glide, delay: 0.04 * i }}>
                  <b>{l.label}</b>
                  <span>{l.desc}</span>
                </motion.a>
              ))}
            </nav>
            <motion.a href="#pricing" onClick={() => setOpen(false)} className="nav-sheet-card" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ ...glide, delay: 0.15 }}>
              <span className="nav-sheet-tag">From $19</span>
              <b>Catch what your docs missed</b>
              <span>Every mismatch we can prove, each with its fix as a pull request.</span>
              <em>Choose a plan →</em>
            </motion.a>
          </motion.div>
        )}
      </AnimatePresence>
    </header>
  );
}
