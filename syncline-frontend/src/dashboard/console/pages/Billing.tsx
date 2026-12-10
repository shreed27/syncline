import { useState, type CSSProperties } from "react";
import { FEATURE_LABEL, PAID_PLANS, PLANS } from "@shared/plans";
import { useAction, useStore } from "../../lib/store";
import { usePlanPicker } from "../../lib/plans";
import { FOR, SHOW } from "../../pages/Billing";
import { CheckIcon, CloseIcon } from "../icons";

export function BillingPage() {
  const { w, repos } = useStore();
  const { run, busy, error } = useAction();
  const picker = usePlanPicker();
  const [cancelled, setCancelled] = useState<number | null>(null);
  if (!w) return null;
  const p = PLANS[w.plan];
  const active = w.planStatus === "active";
  const used = repos.length;
  const cap = p.repos === Infinity ? null : p.repos;

  return (
    <div className="page-content">
      <header className="page-head enter" style={{ "--i": 1 } as CSSProperties}>
        <div className="page-head-text">
          <h1 className="page-title">Billing</h1>
          <p className="page-sub">Your plan decides how many repos and docs sites Syncline watches, and which features are on.</p>
        </div>
      </header>

      <section className="card plan-now enter" style={{ "--i": 2 } as CSSProperties}>
        <div className="plan-now-main">
          <p className="plan-now-label">{active ? "Current plan" : w.planStatus === "past_due" ? "Payment needed" : "No plan yet"}</p>
          <p className="plan-now-name">{active ? p.name : "—"}</p>
          <p className="plan-now-sub">
            {active
              ? `${w.periodEnd ? `Renews ${picker.fmt(w.periodEnd)} · ` : ""}$${p.launchPrice} every 3 months`
              : w.planStatus === "past_due"
                ? "Your last payment didn't go through. Update your card from the Dodo Payments email to keep checks running."
                : "Choose a plan below to start checking your docs."}
          </p>
        </div>
        {active && (
          <div className="plan-now-usage">
            <p className="usage-label">Product repos <b>{used}{cap ? ` of ${cap}` : ""}</b></p>
            {cap && <div className="usage-bar"><span style={{ "--u": Math.min(1, used / cap) } as CSSProperties} /></div>}
            <p className="usage-label">Docs sites <b>{w.docsSites.length}{p.docsSites === Infinity ? "" : ` of ${p.docsSites}`}</b></p>
          </div>
        )}
        {active && w.subscriptionId && (
          <button type="button" className="btn press plan-now-cancel" disabled={Boolean(busy) || cancelled !== null} onClick={async () => {
            if (!confirm("Cancel your plan? Checks keep running until the end of the 3 months you paid for.")) return;
            const r = await run<{ until?: number }>("cancelPlan");
            if (r) setCancelled(r.until ?? 0);
          }}>
            {cancelled !== null ? "Cancelled" : "Cancel plan"}
          </button>
        )}
      </section>
      {cancelled !== null && <p className="notice">Cancelled. Syncline keeps running until {cancelled ? new Date(cancelled).toLocaleDateString() : "the end of this cycle"}.</p>}
      {error && <p className="form-error" role="alert">{error}</p>}

      {picker.waiting && !picker.active ? (
        <div className="empty">
          <span className="spinner" aria-hidden="true" />
          <p className="empty-title">Confirming your payment…</p>
          <p className="empty-sub">This takes a few seconds.</p>
          {picker.error && <button type="button" className="btn press" onClick={() => { picker.setWaiting(false); picker.setError(null); }}>Back to plans</button>}
        </div>
      ) : (
        <>
          <h2 className="section-label enter" style={{ "--i": 3 } as CSSProperties}>{active ? "Change plan" : "Plans"}</h2>
          <PlanGrid picker={picker} />
        </>
      )}
    </div>
  );
}

type Picker = ReturnType<typeof usePlanPicker>;

/** The three paid plans with launch prices; used by Billing and by the setup wizard. */
export function PlanGrid({ picker, base = 3 }: { picker: Picker; base?: number }) {
  const { w } = useStore();
  if (!w) return null;
  const p = PLANS[w.plan];
  const active = w.planStatus === "active";
  return (
    <>
      <ul className="plan-grid">
        {PAID_PLANS.map((id, i) => {
          const plan = PLANS[id];
          const featured = id === "team";
          const current = w.plan === id && active;
          return (
            <li key={id} className="card plan-card enter" data-featured={featured} data-current={current} style={{ "--i": base + 0.4 + i * 0.3 } as CSSProperties}>
              <div className="plan-card-head">
                <p className="plan-card-name">{plan.name}</p>
                {featured && <span className="tag" data-tone="accent">Most teams pick this</span>}
                {current && <span className="tag" data-tone="ok">Current</span>}
              </div>
              <p className="plan-card-for">{FOR[id]}</p>
              <p className="plan-card-price">
                <b>${plan.launchPrice}</b>
                <span>/3 months</span>
                <s>${plan.price}</s>
              </p>
              <p className="plan-card-save">Launch price · save ${plan.price - plan.launchPrice}</p>
              <p className="plan-card-limits">{plan.repos} product repos · {plan.docsSites} docs {plan.docsSites === 1 ? "site" : "sites"}</p>
              <button type="button" className={`btn press ${featured || !active ? "btn-primary" : ""}`} disabled={picker.disabled(id)} onClick={() => picker.choose(id)}>
                {picker.label(id)}
              </button>
              <ul className="plan-card-list">
                {SHOW.filter((f) => plan.features.includes(f) || id === "starter").slice(0, id === "starter" ? 6 : 13).map((f) => {
                  const on = plan.features.includes(f);
                  return (
                    <li key={f} data-on={on}>
                      {on ? <CheckIcon size={14} strokeWidth={2.4} /> : <CloseIcon size={14} strokeWidth={2} />}
                      {FEATURE_LABEL[f]}
                    </li>
                  );
                })}
              </ul>
            </li>
          );
        })}
      </ul>
      <div className="card plan-ent enter" style={{ "--i": base + 1.4 } as CSSProperties}>
        <div>
          <p className="setting-title">Enterprise · custom</p>
          <p className="setting-detail">More than 15 repos, SSO and audit logs, runs in your own cloud.</p>
        </div>
        <a className="btn press" href="/#talk">Talk to us</a>
      </div>
      {w.pendingPlan && !picker.note && <p className="notice">Switching to {PLANS[w.pendingPlan.plan].name} on {picker.fmt(w.pendingPlan.at)}. You keep {p.name} until then.</p>}
      {picker.note && <p className="notice">{picker.note}</p>}
      {picker.error && <p className="form-error" role="alert">{picker.error}</p>}
      <p className="fine-print">Prices in USD, billed every 3 months. Launch prices apply to your first 3 months, then the regular price. Cancel anytime.</p>
    </>
  );
}
