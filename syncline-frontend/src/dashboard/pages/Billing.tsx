import { FEATURE_LABEL, PAID_PLANS, PLANS, type Feature } from "@shared/plans";
import { usePlanPicker } from "../lib/plans";
import { Err, Icon } from "../components/ui";

export const FOR: Record<string, string> = {
  starter: "One API with a couple of SDKs.",
  team: "A team shipping several products.",
  business: "Many products and several docs sites.",
};

// The features each card lists, in order. Starter shows what it lacks, so the upgrade is clear.
export const SHOW: Feature[] = ["dailyCheck", "fixPrs", "mergeChecks", "emailDigest", "slackDigest", "ownerRouting", "ask", "healthScore", "tickets", "apiSpecChecks", "styleRules", "monthlyReports", "prioritySupport"];

export function PlanCards({ onDone }: { onDone?: () => void }) {
  const { w, waiting, setWaiting, note, error, setError, choose, label, disabled, fmt, active } = usePlanPicker(onDone);

  if (waiting && !active) {
    return (
      <div className="plans-wait">
        <span className="spinner" aria-hidden="true" />
        <p><b>Confirming your payment…</b></p>
        <p className="muted small">This takes a few seconds. You'll go straight to the next step.</p>
        <Err text={error} />
        {error && <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setWaiting(false); setError(null); }}>Back to plans</button>}
      </div>
    );
  }

  return (
    <>
      <div className="plans">
        {PAID_PLANS.map((id) => {
          const p = PLANS[id];
          const featured = id === "team";
          return (
            <article key={id} className={`plan ${featured ? "plan-featured" : ""}`}>
              {featured && <span className="plan-ribbon">Most teams pick this</span>}
              <h3>{p.name}</h3>
              <p className="muted small">{FOR[id]}</p>
              <p className="plan-price">
                <b>${p.launchPrice}</b>
                <span>/3 months</span>
                <s>${p.price}</s>
              </p>
              <p className="plan-save">Launch price · save ${p.price - p.launchPrice}</p>
              <p className="plan-big">{p.repos} product repos · {p.docsSites} docs {p.docsSites === 1 ? "site" : "sites"}</p>
              <button type="button" className={`btn ${featured ? "btn-accent" : ""}`} disabled={disabled(id)} onClick={() => choose(id)}>
                {label(id)}
              </button>
              <ul>
                {SHOW.map((f) => {
                  const on = p.features.includes(f);
                  if (!on && id !== "starter") return null;
                  return (
                    <li key={f} className={on ? "" : "off"}>
                      <Icon name={on ? "check" : "x"} size={15} /> {FEATURE_LABEL[f]}
                    </li>
                  );
                }).filter(Boolean).slice(0, id === "starter" ? 6 : 13)}
              </ul>
            </article>
          );
        })}
      </div>
      <div className="plan-ent">
        <div>
          <b>Enterprise · custom</b>
          <p className="muted small">More than 15 repos, SSO and audit logs, runs in your own cloud.</p>
        </div>
        <a className="btn btn-ghost btn-sm" href="/#talk">Talk to us</a>
      </div>
      {w?.pendingPlan && !note && <p className="note">Switching to {PLANS[w.pendingPlan.plan].name} on {fmt(w.pendingPlan.at)}. You keep {PLANS[w.plan].name} until then.</p>}
      {note && <p className="note">{note}</p>}
      <Err text={error} />
      <p className="muted small plans-note">Prices in USD, billed every 3 months. Launch prices apply to your first 3 months, then the regular price. Cancel anytime.</p>
    </>
  );
}
