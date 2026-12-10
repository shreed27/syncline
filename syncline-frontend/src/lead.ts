// Saves a lead (Enterprise enquiry, waitlist) straight to Firestore over REST.
// The Firestore rules let anyone add a lead with these fields and nobody read them from a browser.
const PROJECT = import.meta.env.VITE_FIREBASE_PROJECT_ID;
const KEY = import.meta.env.VITE_FIREBASE_API_KEY;

export type Lead = { email: string; repos?: string; docs?: string; message?: string; source: "report" | "enterprise" };

export async function saveLead(lead: Lead) {
  if (!PROJECT || !KEY) throw new Error("Lead storage isn't configured.");
  const fields: Record<string, unknown> = { createdAt: { timestampValue: new Date().toISOString() } };
  for (const [k, v] of Object.entries(lead)) if (v) fields[k] = { stringValue: String(v).trim().slice(0, k === "message" ? 1000 : 300) };
  const res = await fetch(`https://firestore.googleapis.com/v1/projects/${PROJECT}/databases/(default)/documents/leads?key=${KEY}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ fields }),
  });
  if (!res.ok) throw new Error(String(res.status));
}
