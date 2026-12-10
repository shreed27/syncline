import type { ReactNode } from "react";
import { FEATURE_LABEL, PLANS, planFor, type Feature } from "@shared/plans";
import { useStore, go } from "../lib/store";

export function Mark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 120 120" aria-hidden="true" focusable="false">
      <rect width="120" height="120" rx="30" fill="#0E1116" />
      <path d="M20 22 V54 A40 40 0 0 0 100 54 V22" fill="none" stroke="#2BEA9A" strokeWidth="13" strokeLinecap="round" />
      <path d="M38 22 V54 A22 22 0 0 0 82 54 V22" fill="none" stroke="#FFFFFF" strokeWidth="13" strokeLinecap="round" />
      <rect x="49.5" y="15.5" width="21" height="49" rx="10.5" fill="#2BEA9A" />
    </svg>
  );
}

export function Brand({ size = 28 }: { size?: number }) {
  return (
    <span className="brand">
      <Mark size={size} />
      <span className="wordmark">syncline</span>
    </span>
  );
}

const PATHS: Record<string, string> = {
  overview: "M3 13h8V3H3zm0 8h8v-6H3zm10 0h8V11h-8zm0-18v6h8V3z",
  repos: "M4 4h11a3 3 0 0 1 3 3v13H7a3 3 0 0 1-3-3zM4 17a3 3 0 0 1 3-3h11",
  flags: "M5 21V4m0 0h11l-2 4 2 4H5",
  prs: "M6 3v12m0 0a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM18 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zm0-6V9a3 3 0 0 0-3-3h-4m0 0 2-2m-2 2 2 2",
  settings: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zm7.4-3a7.4 7.4 0 0 0-.1-1.2l2-1.6-2-3.4-2.4 1a7 7 0 0 0-2-1.2L14.5 3h-5l-.4 2.6a7 7 0 0 0-2 1.2l-2.4-1-2 3.4 2 1.6a7.4 7.4 0 0 0 0 2.4l-2 1.6 2 3.4 2.4-1a7 7 0 0 0 2 1.2l.4 2.6h5l.4-2.6a7 7 0 0 0 2-1.2l2.4 1 2-3.4-2-1.6c.1-.4.1-.8.1-1.2z",
  billing: "M3 7h18v10H3zM3 10h18M7 14h3",
  lock: "M7 11V8a5 5 0 0 1 10 0v3M5 11h14v10H5z",
  check: "M5 12.5l4.5 4.5L19 7.5",
  play: "M8 5v14l11-7z",
  github: "M12 2a10 10 0 0 0-3.2 19.5c.5.1.7-.2.7-.5v-1.7c-2.8.6-3.4-1.3-3.4-1.3-.5-1.2-1.1-1.5-1.1-1.5-.9-.6.1-.6.1-.6 1 .1 1.5 1 1.5 1 .9 1.5 2.3 1.1 2.9.8.1-.6.3-1.1.6-1.3-2.2-.3-4.6-1.1-4.6-5a3.9 3.9 0 0 1 1-2.7 3.6 3.6 0 0 1 .1-2.6s.8-.3 2.7 1a9.4 9.4 0 0 1 5 0c1.9-1.3 2.7-1 2.7-1 .4.9.4 1.9.1 2.6a3.9 3.9 0 0 1 1 2.7c0 3.9-2.4 4.7-4.6 5 .4.3.7.9.7 1.9v2.8c0 .3.2.6.7.5A10 10 0 0 0 12 2z",
  out: "M14 4h6v6m0-6-9 9M18 14v6H4V6h6",
  x: "M6 6l12 12M18 6 6 18",
};

export function Icon({ name, size = 18, fill = false }: { name: keyof typeof PATHS | string; size?: number; fill?: boolean }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" focusable="false" className="ic">
      <path d={PATHS[name]} fill={fill ? "currentColor" : "none"} stroke={fill ? "none" : "currentColor"} strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/** Shows children when the plan includes the feature; otherwise an upgrade card. */
export function Gate({ feature, children, compact = false }: { feature: Feature; children: ReactNode; compact?: boolean }) {
  const { has } = useStore();
  if (has(feature)) return <>{children}</>;
  const need = PLANS[planFor(feature)];
  if (compact)
    return (
      <button type="button" className="lock-chip" onClick={() => go("billing")}>
        <Icon name="lock" size={14} /> {need.name}
      </button>
    );
  return (
    <div className="locked">
      <span className="locked-ic"><Icon name="lock" /></span>
      <div>
        <b>{FEATURE_LABEL[feature]}</b>
        <p>Included in {need.name} and above.</p>
      </div>
      <button type="button" className="btn btn-sm" onClick={() => go("billing")}>See plans</button>
    </div>
  );
}

export function Card({ title, desc, action, children, className = "" }: { title?: ReactNode; desc?: ReactNode; action?: ReactNode; children?: ReactNode; className?: string }) {
  return (
    <section className={`card ${className}`}>
      {(title || action) && (
        <header className="card-head">
          <div>
            {title && <h2>{title}</h2>}
            {desc && <p className="muted">{desc}</p>}
          </div>
          {action}
        </header>
      )}
      {children}
    </section>
  );
}

export function Err({ text }: { text: string | null }) {
  return text ? <p className="err" role="alert">{text}</p> : null;
}

export function ago(ms?: number) {
  if (!ms) return "never";
  const s = Math.round((Date.now() - ms) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

export function Sev({ s }: { s: "high" | "medium" | "low" }) {
  return <span className={`sev sev-${s}`}>{s}</span>;
}
