import { useEffect, useRef, useState } from "react";
import { PAID_PLANS, PLANS, type PlanId } from "@shared/plans";
import { useStore, useAction } from "./store";
import { clearCheckoutReturn, clearPendingPlan, getCheckoutReturn, pendingPlan } from "./intent";

/** Choosing, paying for and switching plans. Shared by setup and the Billing page. */
export function usePlanPicker(onDone?: () => void) {
  const { api, w } = useStore();
  const { run, busy, error, setError } = useAction();
  const back = getCheckoutReturn();
  const [waiting, setWaiting] = useState(back?.result === "done");
  const [note, setNote] = useState<string | null>(back?.result === "cancelled" ? "Payment cancelled. Pick a plan whenever you're ready." : null);
  const started = useRef(false);
  const active = w?.planStatus === "active";

  const subscribed = active && Boolean(w?.subscriptionId);
  const fmt = (ms?: number) => (ms ? new Date(ms).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "the end of this period");
  const rank = (p?: string) => (PAID_PLANS as string[]).indexOf(p ?? "");

  // Already paying: upgrade now (difference for the rest of this period) or downgrade at renewal.
  const switchPlan = async (plan: PlanId) => {
    const name = PLANS[plan].name;
    const msg = plan === w?.plan
      ? `Stay on ${name}? Your scheduled change will be cancelled.`
      : rank(plan) > rank(w?.plan)
        ? `Upgrade to ${name} now? You'll be charged the difference for the rest of this 3-month period on your saved card, and your renewal date stays ${fmt(w?.periodEnd)}.`
        : `Switch to ${name} on ${fmt(w?.periodEnd)}? You keep ${PLANS[w!.plan].name} until then, and won't be charged now.`;
    if (!confirm(msg)) return;
    setNote(null);
    const r = await run<{ changed?: boolean; scheduled?: boolean; processing?: boolean; at?: number }>("changePlan", { plan }, plan);
    if (!r) return;
    setNote(r.scheduled ? `${name} starts on ${fmt(r.at)}.` : r.processing ? "Payment is processing. Your plan switches as soon as it clears." : plan === w?.plan ? `You're staying on ${name}.` : `You're on ${name} now.`);
  };

  // Creates a Dodo checkout on the backend and goes to the payment page.
  const choose = async (plan: PlanId) => {
    if (subscribed && !api?.demo) return switchPlan(plan);
    clearPendingPlan();
    setNote(null);
    const r = await run<{ checkoutUrl?: string }>("startCheckout", { plan }, plan);
    if (!r) return;
    if (api?.demo || !r.checkoutUrl) return onDone?.();
    window.location.assign(r.checkoutUrl);
  };

  useEffect(() => {
    if (started.current || !api || !w) return;
    started.current = true;
    // Back from the payment page: confirm with the backend; the workspace listener then flips the plan on.
    if (back?.result === "done" && back.subscriptionId && !api.demo) {
      const subscriptionId = back.subscriptionId;
      (async () => {
        // Payments can take a moment to settle, so ask a few times before giving up.
        for (let i = 0; i < 6; i++) {
          const r = await run<{ status?: string }>("confirmCheckout", { subscriptionId });
          if (!r || r.status === "active") break;
          await new Promise((ok) => setTimeout(ok, 2500));
        }
        clearCheckoutReturn();
      })();
      return;
    }
    clearCheckoutReturn();
    // Came from a "Start with …" button on the landing page: go straight to paying for that plan.
    const plan = pendingPlan();
    if (plan && !active && back?.result !== "cancelled") void choose(plan);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, w]);

  /** Button text for a plan card. */
  const label = (id: PlanId) => {
    const p = PLANS[id];
    const pendingHere = w?.pendingPlan?.plan === id;
    const current = w?.plan === id && w.planStatus === "active" && !w?.pendingPlan;
    return current ? "Your plan"
      : busy === id ? (subscribed ? "Switching…" : "Opening payment…")
      : pendingHere ? `Starts ${fmt(w?.pendingPlan?.at)}`
      : w?.pendingPlan && w.plan === id ? `Stay on ${p.name}`
      : subscribed ? (rank(id) > rank(w?.plan) ? `Upgrade to ${p.name}` : `Switch to ${p.name}`)
      : `Choose ${p.name}`;
  };
  const disabled = (id: PlanId) => (w?.plan === id && w.planStatus === "active" && !w?.pendingPlan) || w?.pendingPlan?.plan === id || Boolean(busy);

  return { w, active, subscribed, waiting, setWaiting, note, error, setError, busy, choose, label, disabled, fmt };
}
