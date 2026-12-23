"use client";

import Link from "next/link";
import { Suspense, useState } from "react";
import type { FormEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { apiRequest } from "@/lib/api";
import type { SessionResponse } from "@/lib/api";

function LoginContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      await apiRequest<SessionResponse>("/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      const next = searchParams.get("next");
      const destination = next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
      router.replace(destination);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to sign in.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="auth-shell">
      <section className="auth-card">
        <Link href="/" className="brand-lockup">
          <span className="brand-mark">A</span>
          <span><strong>ANITHIUM</strong><small>SOCIAL</small></span>
        </Link>
        <div className="auth-heading">
          <p className="eyebrow">WELCOME BACK</p>
          <h1>Sign in to your workspace</h1>
          <p>Plan, manage and publish your social content from one place.</p>
        </div>
        <form onSubmit={handleSubmit} className="auth-form">
          <label>Email address<input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" /></label>
          <label>Password<input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Enter your password" /></label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="primary-button" disabled={loading}>{loading ? "Signing in…" : "Sign in"}</button>
        </form>
        <p className="auth-switch">New to Anithium Social? <Link href="/register">Create an account</Link></p>
        <p className="auth-footnote">Your workspace, your workflow.</p>
      </section>
      <aside className="auth-aside">
        <div className="aside-orb orb-one" /><div className="aside-orb orb-two" />
        <div className="aside-content"><span className="aside-kicker">ONE WORKSPACE. EVERY CHANNEL.</span><h2>Make every post<br />count.</h2><p>Bring your social workflow together with a calmer, clearer way to plan and publish.</p><div className="aside-chip-row"><span>Plan</span><span>Create</span><span>Publish</span><span>Measure</span></div></div>
      </aside>
    </main>
  );
}


export default function LoginPage() {
  return <Suspense fallback={<main className="grid min-h-screen place-items-center text-sm text-slate-500">Loading sign in…</main>}><LoginContent /></Suspense>;
}
