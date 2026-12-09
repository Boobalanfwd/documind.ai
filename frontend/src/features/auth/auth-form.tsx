"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, ArrowRight, LoaderCircle, ShieldCheck } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { useAuth } from "@/features/auth/auth-provider";
import { errorMessage } from "@/lib/api";
import { ThemeToggle } from "@/components/ui/theme-toggle";

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const { signIn, register, user, loading, sessionError, retrySession } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    if (password.length < 12) {
      setError("Use at least 12 characters for your password.");
      return;
    }
    setBusy(true);
    try {
      if (mode === "login") await signIn(email, password);
      else await register(email, password);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  }
  const registering = mode === "register";
  useEffect(() => {
    if (!loading && user) router.replace("/workspace");
  }, [loading, router, user]);
  return (
    <main className="auth-page">
      <header className="auth-header">
        <Link className="brand" href="/">
          <span className="brand-mark">D</span>
          <span>
            DocuMind<span className="brand-light"> AI</span>
          </span>
        </Link>
        <ThemeToggle />
      </header>
      <div className="auth-content">
        <Link className="back-link" href="/">
          <ArrowLeft size={15} /> Back to home
        </Link>
        <div className="auth-card">
          <div className="auth-symbol">
            <span className="brand-mark">D</span>
          </div>
          <p className="eyebrow">
            {registering ? "A CALMER WAY TO FIND ANSWERS" : "WELCOME BACK"}
          </p>
          <h1>{registering ? "Create your workspace" : "Sign in to DocuMind"}</h1>
          <p className="auth-subtitle">
            {registering
              ? "Your documents are ready to make more sense."
              : "Continue where your documents left off."}
          </p>
          {sessionError && (
            <div className="form-error" role="alert">
              {sessionError}{" "}
              <button type="button" onClick={retrySession}>
                Try again
              </button>
            </div>
          )}
          <form className="auth-form" onSubmit={submit} aria-busy={busy || loading}>
            <label htmlFor="email">Work email</label>
            <input
              autoComplete="email"
              id="email"
              onChange={(event) => setEmail(event.target.value)}
              placeholder="you@company.com"
              required
              type="email"
              value={email}
            />
            <label htmlFor="password">Password</label>
            <input
              autoComplete={registering ? "new-password" : "current-password"}
              id="password"
              minLength={12}
              onChange={(event) => setPassword(event.target.value)}
              placeholder="At least 12 characters"
              required
              type="password"
              value={password}
            />
            {error && (
              <div className="form-error" role="alert">
                {error}
              </div>
            )}
            <button
              className="button button-primary button-lg auth-submit"
              disabled={busy || loading}
              type="submit"
            >
              {busy || loading ? <LoaderCircle className="spin" size={17} /> : null}
              {loading
                ? "Checking session…"
                : busy
                  ? registering
                    ? "Creating account…"
                    : "Signing in…"
                  : registering
                    ? "Create account"
                    : "Sign in"}
              {!busy && !loading && <ArrowRight size={16} />}
            </button>
          </form>
          <p className="auth-switch">
            {registering ? "Already have an account?" : "New to DocuMind?"}{" "}
            <Link href={registering ? "/login" : "/register"}>
              {registering ? "Sign in" : "Create an account"}
            </Link>
          </p>
        </div>
        <p className="auth-foot">
          <ShieldCheck size={15} /> Your content is only available to authorized workspace
          members.
        </p>
      </div>
    </main>
  );
}
