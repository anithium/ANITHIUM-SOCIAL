"use client";

import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { apiRequest } from "@/lib/api";
import type { User, Workspace } from "@/lib/api";

const navigation = ["Overview", "Analytics", "Calendar", "Create post", "Published", "Drafts", "Media library"];

function MetricCard({ label, value, hint }: { label: string; value: string; hint: string }) {
  return <div className="metric-card">
    <p className="text-sm text-[var(--muted)]">{label}</p>
    <p className="mt-3 text-3xl font-semibold tracking-tight">{value}</p>
    <p className="mt-2 text-xs text-[var(--muted)]">{hint}</p>
  </div>;
}

export default function Home() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [loading, setLoading] = useState(true);
  const [loggingOut, setLoggingOut] = useState(false);
  const [activeWorkspaceId, setActiveWorkspaceId] = useState("");
  const [newWorkspaceName, setNewWorkspaceName] = useState("");
  const [workspaceSaving, setWorkspaceSaving] = useState(false);
  const [workspaceError, setWorkspaceError] = useState("");

  useEffect(() => {
    let active = true;
    async function loadDashboard() {
      try {
        const [currentUser, userWorkspaces] = await Promise.all([
          apiRequest<User>("/auth/me"),
          apiRequest<Workspace[]>("/workspaces"),
        ]);
        if (active) {
          setUser(currentUser);
          setWorkspaces(userWorkspaces);
          setActiveWorkspaceId(userWorkspaces[0]?.id || "");
        }
      } catch {
        if (active) router.replace("/login");
      } finally {
        if (active) setLoading(false);
      }
    }
    void loadDashboard();
    return () => { active = false; };
  }, [router]);

  async function handleLogout() {
    setLoggingOut(true);
    try {
      await apiRequest<void>("/auth/logout", { method: "POST" });
    } catch {
      // Redirect even if the server session has already expired.
    } finally {
      router.replace("/login");
      router.refresh();
    }
  }

  if (loading) {
    return <main className="grid min-h-screen place-items-center"><div className="text-center"><div className="loading-mark">A</div><p className="mt-4 text-sm text-[var(--muted)]">Loading your workspace…</p></div></main>;
  }

  if (!user) return null;

  const activeWorkspace = workspaces.find((workspace) => workspace.id === activeWorkspaceId) || workspaces[0];

  async function handleCreateWorkspace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setWorkspaceError("");
    setWorkspaceSaving(true);
    try {
      const created = await apiRequest<Workspace>("/workspaces", {
        method: "POST",
        body: JSON.stringify({ name: newWorkspaceName }),
      });
      setWorkspaces((current) => [...current, created]);
      setActiveWorkspaceId(created.id);
      setNewWorkspaceName("");
    } catch (err) {
      setWorkspaceError(err instanceof Error ? err.message : "Unable to create workspace.");
    } finally {
      setWorkspaceSaving(false);
    }
  }

  return <main className="min-h-screen md:flex">
    <aside className="sidebar">
      <div className="flex items-center gap-3">
        <div className="brand-mark">A</div>
        <div><p className="font-semibold tracking-tight">ANITHIUM</p><p className="text-xs text-[var(--muted)]">SOCIAL</p></div>
      </div>
      <p className="section-label">WORKSPACE</p>
      <label className="workspace-switcher"><span className="workspace-avatar">{activeWorkspace?.name?.slice(0, 1).toUpperCase() || "W"}</span><select aria-label="Active workspace" value={activeWorkspace?.id || ""} onChange={(event) => setActiveWorkspaceId(event.target.value)} className="min-w-0 flex-1 truncate bg-transparent text-sm outline-none"><option value="" disabled>Select workspace</option>{workspaces.map((workspace) => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}</select></label>
      <p className="section-label mt-8">PUBLISHING</p>
      <nav className="grid gap-1">{navigation.map((item, index) => item === "Create post" ? (
        <Link key={item} href="/create" className="nav-item"><span className="nav-dot">＋</span>{item}</Link>
      ) : item === "Published" ? (
        <Link key={item} href="/published" className="nav-item"><span className="nav-dot">↗</span>{item}</Link>
      ) : item === "Analytics" ? (
        <Link key={item} href="/analytics" className="nav-item"><span className="nav-dot">▥</span>{item}</Link>
      ) : item === "Calendar" ? (
        <Link key={item} href="/calendar" className="nav-item"><span className="nav-dot">▦</span>{item}</Link>
      ) : item === "Media library" ? (
        <Link key={item} href="/media" className="nav-item"><span className="nav-dot">▧</span>{item}</Link>
      ) : (
        <div key={item} className={`nav-item ${index === 0 ? "nav-item-active" : ""}`}><span className="nav-dot">{["◫", "▥", "▦", "＋", "↗", "▤", "▧"][index]}</span>{item}{index === 0 && <span className="ml-auto size-1.5 rounded-full bg-violet-600" />}</div>
      ))}</nav>
      <p className="section-label mt-8">CHANNELS</p>
      <div className="space-y-4 px-3 text-sm"><Link href="/accounts" className="flex items-center gap-2 hover:text-violet-600"><span className="size-2 rounded-full bg-fuchsia-500" /> Social accounts <span className="ml-auto text-xs text-violet-600">Manage</span></Link><p className="text-slate-400">Facebook <span className="float-right text-xs">Soon</span></p><p className="text-slate-400">LinkedIn <span className="float-right text-xs">Soon</span></p><p className="text-slate-400">X <span className="float-right text-xs">Soon</span></p></div>
      <div className="sidebar-bottom"><div className="user-avatar">{(user.full_name || user.email).slice(0, 1).toUpperCase()}</div><div className="min-w-0 flex-1"><p className="truncate text-sm font-medium">{user.full_name || "Account"}</p><p className="truncate text-xs text-[var(--muted)]">{user.email}</p></div><button className="icon-button" onClick={handleLogout} disabled={loggingOut} aria-label="Sign out" title="Sign out">↗</button></div>
    </aside>
    <section className="min-w-0 flex-1 p-5 md:p-9">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div><p className="text-sm text-[var(--muted)]">Workspace overview</p><h1 className="mt-1 text-2xl font-semibold tracking-tight md:text-3xl">Good to see you, {(user.full_name || "there").split(" ")[0]}.</h1><p className="mt-2 text-sm text-[var(--muted)]">Here’s what’s happening with your social content.</p></div>
        <span className="status-pill">● Setup in progress</span>
      </header>
      <div className="mt-8 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="Published posts" value="0" hint="No posts published yet" />
        <MetricCard label="Scheduled" value="0" hint="Your upcoming content" />
        <MetricCard label="Connected channels" value="0" hint="Instagram connected" />
        <MetricCard label="Failed posts" value="0" hint="No publishing jobs yet" />
      </div>
      <div className="mt-7 grid gap-5 xl:grid-cols-[1.5fr_1fr]">
        <div className="panel-card p-6">
          <h2 className="font-semibold">Your next steps</h2><p className="mt-1 text-sm text-[var(--muted)]">A few things to get your publishing workflow ready.</p>
          <div className="mt-6 space-y-4">
            {[
              ["01", "Your workspace is ready", activeWorkspace?.name || "Create a workspace to get started.", "complete"],
              ["02", "Connect an Instagram professional account", "Link your account through Meta's official authorization flow.", "pending"],
              ["03", "Create your first post", "Draft content and prepare it for scheduling.", "pending"]
            ].map(([number, title, description, state]) => <div key={number} className="flex gap-4 rounded-xl border border-slate-100 p-4">
              <span className={`step-number ${state === "complete" ? "step-complete" : ""}`}>{state === "complete" ? "✓" : number}</span>
              <div><p className="text-sm font-medium">{title}</p><p className="mt-1 text-xs leading-5 text-[var(--muted)]">{description}</p></div>
              {state === "complete" && <span className="ml-auto text-xs font-medium text-emerald-600">Done</span>}
            </div>)}
          </div>
        </div>
        <div className="panel-card p-6">
          <h2 className="font-semibold">Workspaces</h2>
          <p className="mt-1 text-sm text-[var(--muted)]">Keep separate brands and teams in their own workspaces.</p>
          <form onSubmit={handleCreateWorkspace} className="mt-5 grid gap-3">
            <label className="grid gap-2 text-xs font-semibold text-slate-600">Create a workspace
              <input className="h-10 rounded-lg border border-slate-200 px-3 text-sm font-normal outline-none focus:border-violet-400" required minLength={2} maxLength={120} value={newWorkspaceName} onChange={(event) => setNewWorkspaceName(event.target.value)} placeholder="e.g. Anithium Studio" />
            </label>
            {workspaceError && <p className="form-error" role="alert">{workspaceError}</p>}
            <button className="primary-button" disabled={workspaceSaving || newWorkspaceName.trim().length < 2}>{workspaceSaving ? "Creating…" : "Create workspace"}</button>
          </form>
          <p className="mt-3 text-xs text-[var(--muted)]">{workspaces.length} workspace{workspaces.length === 1 ? "" : "s"} available.</p>
        </div>
        <div className="panel-card p-6">
          <h2 className="font-semibold">Channel connections</h2><p className="mt-1 text-sm text-[var(--muted)]">Manage the social accounts linked to this workspace.</p>
          <div className="mt-6 rounded-xl border border-dashed border-slate-200 p-5 text-center">
            <div className="mx-auto grid size-11 place-items-center rounded-xl bg-fuchsia-50 text-xl text-fuchsia-600">◎</div>
            <p className="mt-3 text-sm font-medium">Instagram is up first</p>
            <p className="mt-1 text-xs leading-5 text-[var(--muted)]">Instagram is connected. You can publish image posts and Reels, and schedule upcoming content.</p>
            <Link href="/accounts" className="mt-4 inline-flex rounded-lg bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-700">Manage social accounts</Link>
          </div>
        </div>
      </div>
      <p className="mt-8 text-center text-xs text-slate-400">Anithium Social · Built for your workflow</p>
    </section>
  </main>;
}
