import { useEffect, useState } from "react";
import { motion } from "motion/react";
import { PLANS } from "@shared/plans";
import { useStore } from "../lib/store";
import { pendingPlan } from "../lib/intent";
import { Brand } from "../components/ui";

// Shown when someone signs in but the API is offline: keep their place instead of an endless spinner.
async function joinWaitlist(email: string, plan: string | null) {
  const env = import.meta.env;
  const fields: Record<string, unknown> = {
    email: { stringValue: email },
    source: { stringValue: "waitlist" },
    createdAt: { timestampValue: new Date().toISOString() },
  };
  if (plan) fields.plan = { stringValue: plan };
  const res = await fetch(`https://firestore.googleapis.com/v1/projects/${env.VITE_FIREBASE_PROJECT_ID}/databases/(default)/documents/leads?key=${env.VITE_FIREBASE_API_KEY}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ fields }),
  });
  if (!res.ok) throw new Error(String(res.status));
}

export function Waitlist() {
  const { user, api, retry } = useStore();
  const plan = pendingPlan();
  const [saved, setSaved] = useState<"saving" | "saved" | "failed">("saving");

  useEffect(() => {
    if (!user?.email) return setSaved("failed");
    const key = `syncline.waitlist.${user.email}`;
    if (localStorage.getItem(key)) return setSaved("saved");
    joinWaitlist(user.email, plan)
      .then(() => { localStorage.setItem(key, "1"); setSaved("saved"); })
      .catch(() => setSaved("failed"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.email]);

  return (
    <div className="login">
      <div className="login-pane">
        <a href="/" className="login-brand"><Brand size={32} /></a>
        <motion.div className="login-box" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ type: "spring", bounce: 0, duration: 0.6 }}>
          <h1>{saved === "failed" ? "Syncline isn't open to everyone yet" : "You're on the list"}</h1>
          <p className="muted">
            Syncline is opening workspaces in small batches. {saved === "failed" ? "" : <>We'll email <b>{user?.email}</b> as soon as yours is ready{plan ? <>, with the <b>{PLANS[plan].name}</b> launch price kept for you</> : null}.</>}
          </p>
          {saved === "failed" && <p className="muted">We couldn't save your place just now. Try again in a minute.</p>}
          <div className="waitlist-actions">
            <button type="button" className="btn" onClick={retry}>Try again</button>
            <button type="button" className="btn btn-ghost" onClick={() => api?.signOut()}>Sign out</button>
          </div>
        </motion.div>
      </div>
    </div>
  );
}
