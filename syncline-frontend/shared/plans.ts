// Typed view of plans.json for the dashboard. Edit plans.json, not this file.
import data from "./plans.json";

export type PlanId = "none" | "starter" | "team" | "business" | "enterprise";
export type Feature = keyof typeof data.featureLabels;

export interface Plan {
  id: PlanId;
  name: string;
  price: number;
  launchPrice: number;
  repos: number; // Infinity = unlimited
  docsSites: number;
  historyDays: number;
  features: Feature[];
}

export const FEATURE_LABEL = data.featureLabels as Record<Feature, string>;
export const PAID_PLANS = data.paid as PlanId[];
export const PLANS = Object.fromEntries(
  Object.entries(data.plans).map(([id, p]) => [
    id,
    { id, ...p, repos: p.repos ?? Infinity, docsSites: p.docsSites ?? Infinity, features: p.features as Feature[] },
  ]),
) as Record<PlanId, Plan>;

export const can = (plan: PlanId | undefined, f: Feature) => PLANS[plan ?? "none"].features.includes(f);

export function planFor(f: Feature): PlanId {
  for (const id of ["starter", "team", "business", "enterprise"] as PlanId[]) if (PLANS[id].features.includes(f)) return id;
  return "enterprise";
}
