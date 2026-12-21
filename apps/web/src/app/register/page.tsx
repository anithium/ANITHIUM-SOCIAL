"use client";

import Link from "next/link";
import { useState } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";
import { apiRequest } from "@/lib/api";
import type { SessionResponse } from "@/lib/api";

export default function RegisterPage() {
  const router = useRouter();
  const [fullName, setFullName] = useState("");
  const [workspaceName, setWorkspaceName] = useState("My Workspace");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      await apiRequest<SessionResponse>("/auth/register", {
        method: "POST",
        body: JSON.stringify({
          full_name: fullName,
          workspace_name: workspaceName,
          email,
          password,
        }),
      });
      router.replace("/");
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to create your account.");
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
          <p className="eyebrow">GET STARTED</p>
          <h1>Create your workspace</h1>
          <p>Set up your account and bring your social channels together.</p>
        </div>
        <form onSubmit={handleSubmit} className="auth-form">
          <label>Full name<input autoComplete="name" value={fullName} onChange={(e) => setFullName(e.target.value)} placeholder="Your name" /></label>
          <label>Workspace name<input required minLength={2} maxLength={120} value={workspaceName} onChange={(e) => setWorkspaceName(e.target.value)} placeholder="My Workspace" /></label>
          <label>Email address<input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" /></label>
          <label>Password<input type="password" autoComplete="new-password" required minLength={12} maxLength={128} value={password} onChange={(e) => setPassword(e.target.value)} placeholder="At least 12 characters" /></label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="primary-button" disabled={loading}>{loading ? "Creating workspace…" : "Create account"}</button>
        </form>
        <p className="auth-switch">Already have an account? <Link href="/login">Sign in</Link></p>
        <p className="auth-footnote">By continuing, you agree to use the platform responsibly.</p>
      </section>
      <aside className="auth-aside">
        <div className="aside-orb orb-one" /><div className="aside-orb orb-two" />
        <div className="aside-content"><span className="aside-kicker">YOUR SOCIAL HQ</span><h2>Less juggling.<br />More creating.</h2><p>Build a consistent publishing routine with your content and channels in one focused workspace.</p><div className="aside-chip-row"><span>One calendar</span><span>One workflow</span><span>One home</span></div></div>
      </aside>
    </main>
  );
}
