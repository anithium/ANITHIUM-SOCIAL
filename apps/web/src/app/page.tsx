"use client";

import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { apiRequest } from "@/lib/api";
import type { User, Workspace } from "@/lib/api";

const navigation = ["Overview", "Analytics", "Calendar", "Create post", "Published", "Drafts", "Media library"];

type NotificationItem = { id: string; event_type: string; title: string; message: string; read_at: string | null; created_at: string };
type NotificationResponse = { items: NotificationItem[]; unread_count: number };
type DashboardAnalytics = { posts: { total: number; draft: number; scheduled: number; published: number; failed: number; unknown: number; pending_approvals: number }; publishing: { total_jobs: number; published: number; failed: number; scheduled: number; unknown: number } };
type DashboardAccount = { id: string; platform: string; status: string };
type WorkerJobState = { last_status?: string; last_started_at?: string; last_finished_at?: string; last_duration_ms?: string; last_error?: string; is_stale?: string };
type PublishingQueueHealth = { jobs_by_status: Record<string, number>; overdue_scheduled: number; stale_processing: number; needs_attention: number; stale_after_minutes: number; generated_at: string; worker: { status: "healthy" | "unavailable"; last_seen_at: string | null; jobs: Record<string, WorkerJobState> } };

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
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [notificationBusy, setNotificationBusy] = useState(false);
  const [notificationError, setNotificationError] = useState("");
  const [dashboardStats, setDashboardStats] = useState<DashboardAnalytics | null>(null);
  const [connectedChannels, setConnectedChannels] = useState(0);
  const [pendingApprovals, setPendingApprovals] = useState(0);
  const [statsLoading, setStatsLoading] = useState(false);
  const [queueHealth, setQueueHealth] = useState<PublishingQueueHealth | null>(null);
  const [queueWorkspaceId, setQueueWorkspaceId] = useState("");
  const [queueError, setQueueError] = useState("");
  const queueLoading = Boolean(activeWorkspaceId) && queueWorkspaceId !== activeWorkspaceId;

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

  useEffect(() => {
    if (!activeWorkspaceId) return;
    let active = true;
    Promise.all([
      apiRequest<DashboardAnalytics>("/workspaces/" + activeWorkspaceId + "/analytics/overview"),
      apiRequest<DashboardAccount[]>("/workspaces/" + activeWorkspaceId + "/social-accounts"),
    ]).then(([analytics, accounts]) => {
      if (!active) return;
      setDashboardStats(analytics);
      setConnectedChannels(accounts.filter((account) => account.status === "active").length);
      setPendingApprovals(analytics.posts.pending_approvals ?? 0);
    }).catch(() => {
      if (active) {
        setDashboardStats(null);
        setConnectedChannels(0);
        setPendingApprovals(0);
      }
    }).finally(() => { if (active) setStatsLoading(false); });
    return () => { active = false; };
  }, [activeWorkspaceId]);

  useEffect(() => {
    if (!activeWorkspaceId) return;
    let active = true;
    const loadQueueHealth = () => {
      apiRequest<PublishingQueueHealth>(`/workspaces/${activeWorkspaceId}/publishing/health`)
        .then((data) => { if (active) { setQueueHealth(data); setQueueError(""); setQueueWorkspaceId(activeWorkspaceId); } })
        .catch((error) => { if (active) { setQueueHealth(null); setQueueError(error instanceof Error ? error.message : "Queue health is unavailable."); setQueueWorkspaceId(activeWorkspaceId); } });
    };
    loadQueueHealth();
    const interval = window.setInterval(loadQueueHealth, 30_000);
    return () => { active = false; window.clearInterval(interval); };
  }, [activeWorkspaceId]);

  useEffect(() => {
    if (!activeWorkspaceId) return;
    let active = true;
    apiRequest<NotificationResponse>(`/workspaces/${activeWorkspaceId}/notifications`)
      .then((data) => { if (active) { setNotifications(data.items); setUnreadCount(data.unread_count); } })
      .catch(() => { if (active) { setNotifications([]); setUnreadCount(0); } });
    return () => { active = false; };
  }, [activeWorkspaceId]);

  async function markNotificationRead(id: string) {
    if (!activeWorkspaceId) return;
    const target = notifications.find((item) => item.id === id);
    if (!target || target.read_at) return;
    setNotificationBusy(true);
    setNotificationError("");
    try {
      await apiRequest(`/workspaces/${activeWorkspaceId}/notifications/${id}/read`, { method: "POST" });
      setNotifications((items) => items.map((item) => item.id === id ? { ...item, read_at: new Date().toISOString() } : item));
      setUnreadCount((count) => Math.max(0, count - 1));
    } catch (error) {
      setNotificationError(error instanceof Error ? error.message : "Unable to mark notification as read.");
    } finally { setNotificationBusy(false); }
  }

  async function markAllNotificationsRead() {
    if (!activeWorkspaceId || unreadCount === 0) return;
    setNotificationBusy(true);
    setNotificationError("");
    try {
      await apiRequest(`/workspaces/${activeWorkspaceId}/notifications/read-all`, { method: "POST" });
      setNotifications((items) => items.map((item) => ({ ...item, read_at: item.read_at || new Date().toISOString() })));
      setUnreadCount(0);
    } catch (error) {
      setNotificationError(error instanceof Error ? error.message : "Unable to mark notifications as read.");
    } finally { setNotificationBusy(false); }
  }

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
      <label className="workspace-switcher"><span className="workspace-avatar">{activeWorkspace?.name?.slice(0, 1).toUpperCase() || "W"}</span><select aria-label="Active workspace" value={activeWorkspace?.id || ""} onChange={(event) => { setStatsLoading(true); setActiveWorkspaceId(event.target.value); }} className="min-w-0 flex-1 truncate bg-transparent text-sm outline-none"><option value="" disabled>Select workspace</option>{workspaces.map((workspace) => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}</select></label>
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
      <p className="section-label mt-8">WORKSPACE</p><div className="px-3 text-sm"><Link href="/team" className="flex items-center gap-2 hover:text-violet-600"><span className="size-2 rounded-full bg-violet-500" /> Team management <span className="ml-auto text-xs text-violet-600">Manage</span></Link></div><p className="section-label mt-8">CHANNELS</p>
      <div className="space-y-4 px-3 text-sm"><Link href="/accounts" className="flex items-center gap-2 hover:text-violet-600"><span className="size-2 rounded-full bg-fuchsia-500" /> Social accounts <span className="ml-auto text-xs text-violet-600">Manage</span></Link><p className="text-slate-400">Facebook <span className="float-right text-xs">Soon</span></p><p className="text-slate-400">LinkedIn <span className="float-right text-xs">Soon</span></p><p className="text-slate-400">X <span className="float-right text-xs">Soon</span></p></div>
      <div className="sidebar-bottom"><div className="user-avatar">{(user.full_name || user.email).slice(0, 1).toUpperCase()}</div><div className="min-w-0 flex-1"><p className="truncate text-sm font-medium">{user.full_name || "Account"}</p><p className="truncate text-xs text-[var(--muted)]">{user.email}</p></div><button className="icon-button" onClick={handleLogout} disabled={loggingOut} aria-label="Sign out" title="Sign out">↗</button></div>
    </aside>
    <section className="min-w-0 flex-1 p-5 md:p-9">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div><p className="text-sm text-[var(--muted)]">Workspace overview</p><h1 className="mt-1 text-2xl font-semibold tracking-tight md:text-3xl">Good to see you, {(user.full_name || "there").split(" ")[0]}.</h1><p className="mt-2 text-sm text-[var(--muted)]">Here’s what’s happening with your social content.</p></div>
        <div className="relative flex items-center gap-3">
          <button type="button" className="icon-button relative" aria-label={`Notifications, ${unreadCount} unread`} onClick={() => setNotificationsOpen((open) => !open)}>♧{unreadCount > 0 && <span className="absolute -right-1 -top-1 grid min-w-5 place-items-center rounded-full bg-rose-600 px-1 text-[10px] font-bold text-white">{unreadCount > 99 ? "99+" : unreadCount}</span>}</button>
          <span className="status-pill">● Setup in progress</span>
          {notificationsOpen && <div className="absolute right-0 top-12 z-20 w-[min(22rem,calc(100vw-2.5rem))] rounded-xl border border-slate-200 bg-white p-3 text-slate-900 shadow-xl">
            <div className="flex items-center justify-between gap-3 border-b border-slate-100 pb-3"><p className="font-semibold">Notifications</p><button type="button" className="text-xs font-semibold text-violet-600 disabled:opacity-40" disabled={notificationBusy || unreadCount === 0} onClick={() => void markAllNotificationsRead()}>Mark all read</button></div>
            {notificationError && <p role="alert" className="mt-2 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{notificationError}</p>}
            <div className="max-h-80 overflow-y-auto">
              {notifications.length === 0 ? <p className="py-6 text-center text-sm text-slate-500">No notifications yet.</p> : notifications.map((item) => <button key={item.id} type="button" disabled={notificationBusy || Boolean(item.read_at)} onClick={() => void markNotificationRead(item.id)} className={`block w-full rounded-lg px-3 py-3 text-left hover:bg-slate-50 ${item.read_at ? "opacity-60" : "bg-violet-50/60"}`}>
                <span className="flex items-center justify-between gap-2 text-sm font-semibold">{item.title}{!item.read_at && <span className="size-2 rounded-full bg-violet-600" />}</span>
                <span className="mt-1 block text-xs leading-5 text-slate-600">{item.message}</span>
                <span className="mt-1 block text-[10px] text-slate-400">{new Date(item.created_at).toLocaleString()}</span>
              </button>)}
            </div>
          </div>}
        </div>
      </header>
      <div className="mt-8 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="Published posts" value={statsLoading ? "…" : String(dashboardStats?.posts.published ?? 0)} hint="Confirmed published posts" />
        <MetricCard label="Scheduled" value={statsLoading ? "…" : String(dashboardStats?.publishing.scheduled ?? dashboardStats?.posts.scheduled ?? 0)} hint="Upcoming publishing jobs" />
        <MetricCard label="Connected channels" value={statsLoading ? "…" : String(connectedChannels)} hint="Active social accounts" />
        <MetricCard label="Failed posts" value={statsLoading ? "…" : String(dashboardStats?.publishing.failed ?? 0)} hint="Jobs requiring attention" />
        <MetricCard label="Pending approvals" value={statsLoading ? "…" : String(pendingApprovals)} hint="Posts waiting for review" />
      </div>
      <section className="panel-card mt-7 p-6" aria-labelledby="publishing-health-title">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div><h2 id="publishing-health-title" className="font-semibold">Publishing queue health</h2><p className="mt-1 text-sm text-[var(--muted)]">Monitor scheduled jobs and publishing tasks that may need attention.</p></div>
          {queueWorkspaceId === activeWorkspaceId && queueHealth && <span className="text-xs text-[var(--muted)]">Updated {new Date(queueHealth.generated_at).toLocaleTimeString()}</span>}
        </div>
        {queueLoading ? <p className="mt-5 text-sm text-[var(--muted)]">Checking publishing queue…</p> : queueWorkspaceId === activeWorkspaceId && queueError ? <p className="mt-5 text-sm text-rose-600" role="status">{queueError}</p> : queueWorkspaceId === activeWorkspaceId && queueHealth ? <>
          <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {[
              ["Scheduled", queueHealth.jobs_by_status.scheduled ?? 0],
              ["Processing", queueHealth.jobs_by_status.processing ?? 0],
              ["Overdue", queueHealth.overdue_scheduled],
              ["Stuck jobs", queueHealth.stale_processing],
            ].map(([label, value]) => <div key={label} className="rounded-xl border border-slate-100 bg-slate-50/70 p-4"><p className="text-xs text-[var(--muted)]">{label}</p><p className="mt-2 text-2xl font-semibold">{value}</p></div>)}
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-3 text-xs">
            {(() => {
              const workerNeedsAttention = queueHealth.worker.status !== "healthy"
                || Object.values(queueHealth.worker.jobs).some((state) =>
                  state.last_status === "failed"
                  || (state.last_status === "running" && state.is_stale === "true"),
                );
              const needsAttention = queueHealth.needs_attention > 0
                || queueHealth.overdue_scheduled > 0
                || queueHealth.stale_processing > 0
                || workerNeedsAttention;
              return (
                <>
                  <span className={`rounded-full px-3 py-1.5 font-semibold ${needsAttention ? "bg-amber-50 text-amber-700" : "bg-emerald-50 text-emerald-700"}`}>
                    {needsAttention ? "Attention recommended" : "Queue looks healthy"}
                  </span>
                  <span className="text-[var(--muted)]">
                    {queueHealth.needs_attention} failed/unknown publishing jobs · stale threshold {queueHealth.stale_after_minutes} min
                    {workerNeedsAttention ? " · worker issue detected" : ""}
                  </span>
                </>
              );
            })()}
          </div>
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-100 bg-slate-50/70 px-4 py-3">
            <div>
              <p className="text-xs font-semibold text-slate-700">Background worker</p>
              <p className="mt-1 text-[11px] text-[var(--muted)]">
                {queueHealth.worker.last_seen_at
                  ? `Last heartbeat ${new Date(queueHealth.worker.last_seen_at).toLocaleString()}`
                  : "No recent heartbeat received from the worker."}
              </p>
            </div>
            <span className={`rounded-full px-3 py-1.5 text-xs font-semibold ${queueHealth.worker.status === "healthy" ? "bg-emerald-50 text-emerald-700" : "bg-rose-50 text-rose-700"}`}>
              {queueHealth.worker.status === "healthy" ? "Worker online" : "Worker unavailable"}
            </span>
          </div>
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            {Object.entries(queueHealth.worker.jobs).map(([jobName, state]) => {
              const labels: Record<string, string> = {
                publishing: "Scheduled publishing",
                "stale-job-recovery": "Stale job recovery",
                "instagram-insights": "Instagram insights sync",
                "instagram-token-health": "Instagram token health",
              };
              const status = state.last_status || "never_run";
              const isStale = status === "running" && state.is_stale === "true";
              const statusLabel = isStale ? "Possibly stuck" : status === "succeeded" ? "Succeeded" : status === "failed" ? "Failed" : status === "running" ? "Running" : status === "never_run" ? "Never run" : status;
              const statusClass = isStale ? "bg-amber-50 text-amber-700" : status === "succeeded" ? "bg-emerald-50 text-emerald-700" : status === "failed" ? "bg-rose-50 text-rose-700" : status === "running" ? "bg-blue-50 text-blue-700" : "bg-slate-100 text-slate-600";
              const lastRun = status === "running"
                ? state.last_started_at
                : state.last_finished_at || state.last_started_at;
              return (
                <div key={jobName} className="rounded-xl border border-slate-100 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-xs font-semibold text-slate-700">{labels[jobName] || jobName}</p>
                    <span className={`rounded-full px-2.5 py-1 text-[10px] font-semibold ${statusClass}`}>{statusLabel}</span>
                  </div>
                  <p className="mt-2 text-[11px] text-[var(--muted)]">
                    {lastRun ? `Last activity ${new Date(lastRun).toLocaleString()}` : "No execution recorded yet"}
                    {status !== "running" && state.last_duration_ms ? ` · ${(Number(state.last_duration_ms) / 1000).toFixed(1)}s` : ""}
                  </p>
                  {isStale && <p className="mt-1 text-[11px] text-amber-700">No completion recorded for over 15 minutes. Check worker logs before taking action.</p>}
                  {status === "failed" && state.last_error && <p className="mt-1 text-[11px] text-rose-600">Error type: {state.last_error}</p>}
                </div>
              );
            })}
          </div>
          <p className="mt-2 text-[11px] text-[var(--muted)]">Worker heartbeat confirms process availability. Job status shows the last recorded execution; it does not guarantee that a future scheduled run will succeed.</p>
        </> : <p className="mt-5 text-sm text-[var(--muted)]">Queue health data is not available yet.</p>}
      </section>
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
