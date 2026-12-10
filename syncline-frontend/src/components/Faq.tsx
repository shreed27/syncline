import { AnimatePresence, motion } from "motion/react";
import { useId, useState } from "react";
import { listItem, Stagger } from "./motion";

// Accordion: one answer open at a time, height and text animate open and closed.
export default function Faq({ items }: { items: { q: string; a: string }[] }) {
  const [open, setOpen] = useState<number | null>(0);
  const base = useId();
  return (
    <Stagger className="faq">
      {items.map((f, i) => {
        const isOpen = open === i;
        return (
          <motion.div key={f.q} className="faq-item" variants={listItem}>
            <h3>
              <button
                type="button"
                className="faq-q"
                aria-expanded={isOpen}
                aria-controls={`${base}-${i}`}
                id={`${base}-q-${i}`}
                onClick={() => setOpen(isOpen ? null : i)}
              >
                <span>{f.q}</span>
                <motion.span className="faq-icon" animate={{ rotate: isOpen ? 45 : 0 }} transition={{ type: "spring", bounce: 0, duration: 0.4 }} aria-hidden="true" />
              </button>
            </h3>
            <AnimatePresence initial={false}>
              {isOpen && (
                <motion.div
                  id={`${base}-${i}`}
                  role="region"
                  aria-labelledby={`${base}-q-${i}`}
                  key="a"
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: "auto", opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  transition={{ type: "spring", bounce: 0, duration: 0.45 }}
                  style={{ overflow: "hidden" }}
                >
                  <p>{f.a}</p>
                </motion.div>
              )}
            </AnimatePresence>
          </motion.div>
        );
      })}
    </Stagger>
  );
}
