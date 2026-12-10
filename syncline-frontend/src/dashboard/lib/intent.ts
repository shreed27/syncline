// Remembers what the visitor came to do across the Google sign-in and the trip to the payment page.
//   Landing page "Start with Team"  ->  app/?plan=team
//   Dodo sends them back            ->  app/?checkout=done&subscription_id=…&status=…#/start
import { PAID_PLANS, type PlanId } from "@shared/plans";

const PLAN_KEY = "syncline.plan";
const RETURN_PARAMS = ["plan", "checkout", "subscription_id", "payment_id", "status", "email", "license_key"];

export interface CheckoutReturn {
  result: "done" | "cancelled";
  subscriptionId?: string;
  status?: string;
}

let checkoutReturn: CheckoutReturn | null = null;

/** Run once at startup: read the query string, keep what matters, and tidy the URL. */
export function captureIntent() {
  const url = new URL(window.location.href);
  const q = url.searchParams;
  const plan = q.get("plan");
  if (plan && (PAID_PLANS as string[]).includes(plan)) sessionStorage.setItem(PLAN_KEY, plan);
  const checkout = q.get("checkout");
  if (checkout === "done" || checkout === "cancelled") {
    checkoutReturn = { result: checkout, subscriptionId: q.get("subscription_id") ?? undefined, status: q.get("status") ?? undefined };
    if (checkout === "done") sessionStorage.removeItem(PLAN_KEY);
  }
  if (RETURN_PARAMS.some((k) => q.has(k))) {
    RETURN_PARAMS.forEach((k) => q.delete(k));
    window.history.replaceState(null, "", url.pathname + (q.size ? `?${q}` : "") + url.hash);
  }
}

export const pendingPlan = () => sessionStorage.getItem(PLAN_KEY) as PlanId | null;
export const clearPendingPlan = () => sessionStorage.removeItem(PLAN_KEY);

/** How the visitor came back from the payment page, if they just did. */
export const getCheckoutReturn = () => checkoutReturn;
export const clearCheckoutReturn = () => { checkoutReturn = null; };
