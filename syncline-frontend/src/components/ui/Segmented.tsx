import { motion } from "motion/react";
import { useId } from "react";

// A two-or-more option switch with a sliding pill (radio semantics for keyboard and screen readers).
export function Segmented<T extends string>({ options, value, onChange, label }: { options: { value: T; label: string; note?: string }[]; value: T; onChange: (v: T) => void; label: string }) {
  const id = useId();
  return (
    <div className="seg" role="radiogroup" aria-label={label}>
      {options.map((o) => {
        const on = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={on}
            className={`seg-opt ${on ? "seg-on" : ""}`}
            onClick={() => onChange(o.value)}
            onKeyDown={(e) => {
              if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
              const i = options.findIndex((x) => x.value === value);
              const n = options[(i + (e.key === "ArrowRight" ? 1 : options.length - 1)) % options.length];
              onChange(n.value);
            }}
          >
            {on && <motion.span layoutId={`${id}-pill`} className="seg-pill" transition={{ type: "spring", bounce: 0.2, duration: 0.45 }} />}
            <span className="seg-label">{o.label}</span>
            {o.note && <span className="seg-note">{o.note}</span>}
          </button>
        );
      })}
    </div>
  );
}
