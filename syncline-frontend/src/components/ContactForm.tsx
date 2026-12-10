import { motion } from "motion/react";
import { useState, type FormEvent } from "react";
import { Mark } from "./Logo";
import { saveLead } from "../lead";

// "Talk to us": an email and a note, saved as a lead in Firestore.
export default function ContactForm({ id }: { id: string }) {
  const [state, setState] = useState<"idle" | "sending" | "done" | "failed">("idle");
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = Object.fromEntries(new FormData(e.currentTarget).entries()) as Record<string, string>;
    if (!/^\S+@\S+\.\S+$/.test(data.email ?? "")) return setError("Add your work email so we can reply.");
    setError(null);
    setState("sending");
    try {
      await saveLead({ email: data.email, message: data.message, source: "enterprise" });
      setState("done");
    } catch {
      setState("failed");
    }
  }

  if (state === "done") {
    return (
      <motion.div className="scan-done" role="status" initial={{ opacity: 0, scale: 0.96, y: 8 }} animate={{ opacity: 1, scale: 1, y: 0 }} transition={{ type: "spring", bounce: 0.2, duration: 0.5 }}>
        <Mark size={44} />
        <div>
          <p className="scan-done-title">Got it</p>
          <p>We'll reply by email within one working day.</p>
        </div>
      </motion.div>
    );
  }

  return (
    <form className="scan" onSubmit={submit} noValidate>
      <div className="scan-field">
        <label htmlFor={`${id}-email`}>Work email</label>
        <input id={`${id}-email`} name="email" type="email" placeholder="you@company.com" autoComplete="email" aria-invalid={error ? true : undefined} aria-describedby={error ? `${id}-err` : undefined} />
        {error && <p className="field-err" id={`${id}-err`}>{error}</p>}
      </div>
      <div className="scan-field">
        <label htmlFor={`${id}-message`}>What do you need? <span className="muted">(optional)</span></label>
        <textarea id={`${id}-message`} name="message" rows={3} maxLength={1000} placeholder="We have 30 repos and two docs sites…" />
      </div>
      <button className="btn btn-primary scan-btn" type="submit" disabled={state === "sending"}>{state === "sending" ? "Sending…" : "Send"}</button>
      {state === "failed" && <p className="form-err" role="alert">That didn't go through. Check your connection and try again.</p>}
    </form>
  );
}
