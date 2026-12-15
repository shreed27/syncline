import { useState, type FormEvent } from "react";
import { motion } from "motion/react";
import { useStore } from "../lib/store";
import { Err, Mark } from "../components/ui";
import { PLANS } from "@shared/plans";
import { pendingPlan } from "../lib/intent";

export function Login() {
  const { api } = useStore();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const plan = pendingPlan();
  // Demo accounts: local dashboard only, never on the live site.
  const emailSignIn = import.meta.env.DEV ? api?.signInWithEmail : undefined;

  const signInEmail = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await emailSignIn?.(email.trim(), password);
    } catch {
      setError("That email and password didn't work.");
    } finally {
      setBusy(false);
    }
  };

  const signIn = async () => {
    setBusy(true);
    setError(null);
    try {
      await api?.signInWithGoogle();
    } catch (e) {
      const code = (e as { code?: string }).code ?? "";
      if (!code.includes("popup-closed")) setError(code.includes("popup-blocked") ? "Your browser blocked the sign-in window. Allow pop-ups for this site and try again." : "Sign-in didn't work. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login">
      <motion.div className="login-card" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ type: "spring", bounce: 0, duration: 0.5 }}>
        <div className="login-main">
          <a href="/" className="login-logo" aria-label="Syncline home"><Mark size={52} /></a>
          <h1>Sign in to Syncline</h1>
          <p className="muted">Docs that keep up with what you ship.</p>
          {plan && <p className="login-plan">Starting the <b>{PLANS[plan].name}</b> plan. After you sign in, you'll go straight to payment.</p>}
          <button type="button" className="google" onClick={signIn} disabled={busy}>
            <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true">
              <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3 0 5.8 1.1 7.9 3l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z" />
              <path fill="#FF3D00" d="M6.3 14.7l6.6 4.8C14.7 15.1 19 12 24 12c3 0 5.8 1.1 7.9 3l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
              <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z" />
              <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z" />
            </svg>
            {busy ? "Opening Google…" : "Continue with Google"}
          </button>
          {emailSignIn && (
            <form className="login-email" onSubmit={signInEmail}>
              <input type="email" aria-label="Email" placeholder="Email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
              <input type="password" aria-label="Password" placeholder="Password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
              <button type="submit" className="btn" disabled={busy}>Sign in with email</button>
            </form>
          )}
          <Err text={error} />
          {api?.demo && !api.preview && <p className="login-demo">Demo mode: no Google account needed. This preview uses a made-up company.</p>}
          <p className="login-fine">By signing in, you agree to our <a href="/terms" target="_blank" rel="noreferrer">Terms</a> and <a href="/privacy" target="_blank" rel="noreferrer">Privacy Policy</a>.</p>
        </div>
        <p className="login-help">Need help? <a href="/#talk">Contact us</a></p>
      </motion.div>
    </div>
  );
}
