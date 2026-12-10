import { AnimatePresence, motion } from "motion/react";
import { useEffect, useState } from "react";
import { SplitHeading } from "../components/motion";
import { Mark } from "../components/Logo";

// A sample drift report: what Syncline finds, with its findings arriving one by one.
const FINDINGS = [
  { sev: "High", page: "/checkout/create", text: "timeout says 30s, checkout-sdk says 60s" },
  { sev: "High", page: "/refunds/api", text: "documents speed=optimum, removed in v4" },
  { sev: "Medium", page: "/payment-links", text: "expire_by is now optional, docs say required" },
  { sev: "Low", page: "/webhooks", text: "new event payment.dispute not documented" },
];

function SampleReport({ org }: { org: string }) {
  const [n, setN] = useState(0);
  useEffect(() => {
    const t = setTimeout(() => setN((v) => (v >= FINDINGS.length + 3 ? 0 : v + 1)), n === 0 ? 700 : 900);
    return () => clearTimeout(t);
  }, [n]);
  const name = org.trim().replace(/^https?:\/\//, "").replace(/^github\.com\//, "").replace(/\/$/, "") || "acme-pay";
  const shown = Math.min(n, FINDINGS.length);
  const health = 100 - shown * 4;
  return (
    <div className="rp" aria-label="Sample drift report">
      <div className="rp-head">
        <Mark size={30} />
        <div>
          <p className="rp-t">Drift report</p>
          <p className="rp-s">github.com/<b>{name}</b></p>
        </div>
        <span className="rp-score"><b>{health}%</b>in sync</span>
      </div>
      <ul className="rp-list">
        {FINDINGS.map((f, i) => (
          <motion.li key={f.page} initial={false} animate={i < shown ? { opacity: 1, y: 0 } : { opacity: 0.18, y: 4 }} transition={{ duration: 0.35 }}>
            <span className={`rp-sev rp-${f.sev.toLowerCase()}`}>{f.sev}</span>
            <span className="rp-txt"><code>{f.page}</code>{f.text}</span>
            <AnimatePresence>{i < shown && <motion.span className="rp-fix" initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={{ type: "spring", bounce: 0.5, duration: 0.5, delay: 0.25 }}>Fix ready</motion.span>}</AnimatePresence>
          </motion.li>
        ))}
      </ul>
      <p className="rp-foot">{shown < FINDINGS.length ? "Scanning your repos…" : `${FINDINGS.length} mismatches found, each with its fix.`}<span>Sample report</span></p>
    </div>
  );
}

export default function Report() {
  return (
    <section className="section report" id="report">
      <div className="wrap report-grid">
        <div className="report-copy">
          <p className="kicker">Sample report</p>
          <SplitHeading text="See what your docs missed, every morning" mark={["missed"]} />
          <p className="intro-lead">Connect GitHub and Syncline checks <b className="hl-t">every change you ship</b> against your docs. You get every mismatch it can prove, each with its fix as a pull request.</p>
          <div className="report-card">
            <ol className="free-steps">
              <li><span>1</span>Choose a plan and sign in with Google</li>
              <li><span>2</span>Connect GitHub and pick your repos</li>
              <li><span>3</span>Get every mismatch in your dashboard, with its fix</li>
            </ol>
            <a className="btn btn-accent scan-btn" href="#pricing">Choose a plan <span aria-hidden="true">→</span></a>
          </div>
        </div>
        <SampleReport org="" />
      </div>
    </section>
  );
}
