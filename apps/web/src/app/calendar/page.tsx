"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { Post, User, Workspace } from "@/lib/api";

type Member = { user_id: string; role: string };

function platformLabel(platform: string): string {
  return ({ instagram: "Instagram", facebook: "Facebook", linkedin: "LinkedIn", x: "X" } as Record<string, string>)[platform] || platform;
}

function localDateKey(value: Date): string {
  const year = value.getFullYear();
  const month = String(value.getMonth() + 1).padStart(2, "0");
  const day = String(value.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function calendarWeekDays(anchor: Date): Date[] {
  const mondayOffset = (anchor.getDay() + 6) % 7;
  const start = new Date(anchor.getFullYear(), anchor.getMonth(), anchor.getDate() - mondayOffset);
  return Array.from({ length: 7 }, (_, index) =>
    new Date(start.getFullYear(), start.getMonth(), start.getDate() + index),
  );
}

function calendarGridDays(month: Date): Date[] {
  const first = new Date(month.getFullYear(), month.getMonth(), 1);
  const mondayOffset = (first.getDay() + 6) % 7;
  const start = new Date(first.getFullYear(), first.getMonth(), 1 - mondayOffset);
  return Array.from({ length: 42 }, (_, index) =>
    new Date(start.getFullYear(), start.getMonth(), start.getDate() + index),
  );
}


const statusStyles: Record<string, string> = {
  draft: "bg-slate-100 text-slate-600",
  scheduled: "bg-amber-50 text-amber-700",
  published: "bg-emerald-50 text-emerald-700",
  failed: "bg-red-50 text-red-700",
  unknown: "bg-orange-50 text-orange-700",
};

export default function CalendarPage() {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [workspaceId, setWorkspaceId] = useState("");
  const [posts, setPosts] = useState<Post[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [currentRole, setCurrentRole] = useState("");
  const [busyPostId, setBusyPostId] = useState("");
  const [reschedulePostId, setReschedulePostId] = useState("");
  const [rescheduleAt, setRescheduleAt] = useState("");
  const [rescheduleMinAt, setRescheduleMinAt] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [calendarView, setCalendarView] = useState<"month" | "week">("month");
  const [selectedDateKey, setSelectedDateKey] = useState("");
  const [calendarMonth, setCalendarMonth] = useState(() => {
    const today = new Date();
    return today;
  });
  const [searchQuery, setSearchQuery] = useState("");
  const [hasMorePosts, setHasMorePosts] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadedWorkspaceId, setLoadedWorkspaceId] = useState("");
  const requestVersion = useRef(0);

  useEffect(() => {
    let active = true;
    apiRequest<Workspace[]>("/workspaces")
      .then((items) => {
        if (!active) return;
        setWorkspaces(items);
        setWorkspaceId(items[0]?.id || "");
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : "Unable to load workspaces.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!workspaceId) return;
    let active = true;
    const version = ++requestVersion.current;
    Promise.all([
      apiRequest<Post[]>(`/workspaces/${workspaceId}/posts?limit=50&offset=0`),
      apiRequest<User>("/auth/me"),
      apiRequest<Member[]>(`/workspaces/${workspaceId}/members`),
    ]).then(([items, currentUser, members]) => {
      if (!active || version !== requestVersion.current) return;
      setPosts(items);
      setLoadedWorkspaceId(workspaceId);
      setHasMorePosts(items.length === 50);
      setCurrentRole(members.find((member) => member.user_id === currentUser.id)?.role || "");
    }).catch((err: unknown) => { if (active && version === requestVersion.current) setError(err instanceof Error ? err.message : "Unable to load workspace content."); });
    return () => { active = false; };
  }, [workspaceId]);

  async function loadMorePosts() {
    if (!workspaceId || loadedWorkspaceId !== workspaceId || loadingMore || !hasMorePosts) return;
    const requestedWorkspaceId = workspaceId;
    const requestedOffset = posts.length;
    const version = requestVersion.current;
    setLoadingMore(true);
    setError("");
    try {
      const items = await apiRequest<Post[]>(`/workspaces/${requestedWorkspaceId}/posts?limit=50&offset=${requestedOffset}`);
      if (version !== requestVersion.current) return;
      setPosts((current) => current.length === requestedOffset ? [...current, ...items] : current);
      setHasMorePosts(items.length === 50);
    } catch (err) {
      if (version === requestVersion.current) setError(err instanceof Error ? err.message : "Unable to load more posts.");
    } finally {
      setLoadingMore(false);
    }
  }

  async function reschedulePost(post: Post) {
    if (!workspaceId || !rescheduleAt || busyPostId) return;
    const nextDate = new Date(rescheduleAt);
    if (Number.isNaN(nextDate.getTime()) || nextDate.getTime() <= Date.now()) {
      setError("Choose a future date and time.");
      return;
    }
    setBusyPostId(post.id);
    setError("");
    setNotice("");
    try {
      // The API currently exposes cancellation and scheduling as separate
      // state transitions. If the second request fails, keep the post as a
      // draft and tell the user rather than pretending it is still scheduled.
      await apiRequest(`/workspaces/${workspaceId}/posts/${post.id}/schedule`, { method: "DELETE" });
      setPosts((items) => items.map((item) => item.id === post.id
        ? { ...item, status: "draft", scheduled_at: null }
        : item));
      try {
        const result = await apiRequest<{ status: string; scheduled_at: string }>(
          `/workspaces/${workspaceId}/posts/${post.id}/schedule`,
          { method: "POST", body: JSON.stringify({ scheduled_at: nextDate.toISOString() }) },
        );
        setPosts((items) => items.map((item) => item.id === post.id
          ? { ...item, status: "scheduled", scheduled_at: result.scheduled_at }
          : item));
        setNotice(`Post rescheduled for ${new Date(result.scheduled_at).toLocaleString()}.`);
      } catch (scheduleError) {
        setNotice("The previous schedule was cancelled, but the new time could not be saved. The post is now a draft; please schedule it again.");
        throw scheduleError;
      }
      setReschedulePostId("");
      setRescheduleAt("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to reschedule this post.");
    } finally {
      setBusyPostId("");
    }
  }

  async function reviewPost(post: Post, decision: "approve" | "reject") {
    if (!workspaceId || busyPostId) return;
    if (decision === "reject" && !window.confirm("Reject this post submission?")) return;
    setBusyPostId(post.id); setError("");
    try {
      await apiRequest(`/workspaces/${workspaceId}/posts/${post.id}/${decision}`, {
        method: "POST", body: JSON.stringify({ comment: "" }),
      });
      setPosts((items) => items.map((item) => item.id === post.id
        ? { ...item, approval_status: decision === "approve" ? "approved" : "rejected" }
        : item));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to review this post.");
    } finally { setBusyPostId(""); }
  }

  const visiblePosts = useMemo(
    () => loadedWorkspaceId === workspaceId ? posts : [],
    [loadedWorkspaceId, posts, workspaceId],
  );

  const orderedPosts = useMemo(() => [...visiblePosts].sort((a, b) => {
    const aDate = a.scheduled_at || a.published_at || a.updated_at;
    const bDate = b.scheduled_at || b.published_at || b.updated_at;
    return new Date(aDate).getTime() - new Date(bDate).getTime();
  }), [visiblePosts]);

  const filteredPosts = useMemo(() => orderedPosts.filter((post) => {
    const matchesStatus = statusFilter === "all" || post.status === statusFilter || (statusFilter === "pending" && post.approval_status === "pending");
    const matchesSearch = !searchQuery.trim() || post.caption.toLowerCase().includes(searchQuery.trim().toLowerCase());
    const dateValue = post.scheduled_at || post.published_at || post.updated_at;
    const matchesDate = !selectedDateKey || localDateKey(new Date(dateValue)) === selectedDateKey;
    return matchesStatus && matchesSearch && matchesDate;
  }), [orderedPosts, searchQuery, selectedDateKey, statusFilter]);

  const monthDays = useMemo(() => calendarGridDays(calendarMonth), [calendarMonth]);
  const weekDays = useMemo(() => calendarWeekDays(calendarMonth), [calendarMonth]);
  const displayedDays = calendarView === "week" ? weekDays : monthDays;
  const postsByDay = useMemo(() => {
    const grouped = new Map<string, Post[]>();
    for (const post of visiblePosts) {
      const dateValue = post.scheduled_at || post.published_at || post.updated_at;
      const key = localDateKey(new Date(dateValue));
      grouped.set(key, [...(grouped.get(key) || []), post]);
    }
    return grouped;
  }, [visiblePosts]);
  const monthLabel = calendarMonth.toLocaleDateString(undefined, { month: "long", year: "numeric" });
  const weekLabel = `${weekDays[0].toLocaleDateString(undefined, { month: "short", day: "numeric" })} – ${weekDays[6].toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" })}`;
  const calendarLabel = calendarView === "week" ? weekLabel : monthLabel;
  const scheduledCount = visiblePosts.filter((post) => post.status === "scheduled").length;
  const publishedCount = visiblePosts.filter((post) => post.status === "published").length;
  const pendingCount = visiblePosts.filter((post) => post.approval_status === "pending").length;

  if (loading) return <main className="grid min-h-screen place-items-center text-sm text-slate-500">Loading content calendar…</main>;

  return (
    <main className="min-h-screen bg-[var(--background)] px-4 py-8 md:px-8">
      <div className="mx-auto max-w-5xl">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <Link href="/" className="text-sm font-medium text-violet-600 hover:text-violet-800">← Back to dashboard</Link>
            <p className="mt-5 text-xs font-bold uppercase tracking-[.18em] text-violet-600">Publishing planner</p>
            <h1 className="mt-2 text-3xl font-semibold tracking-tight">Content calendar</h1>
            <p className="mt-2 text-sm text-slate-500">Review scheduled, published and draft content for your workspace.</p>
          </div>
          <label className="grid min-w-52 gap-2 text-xs font-semibold text-slate-600">Workspace
            <select value={workspaceId} onChange={(event) => { setError(""); setWorkspaceId(event.target.value); }} className="h-11 rounded-xl border border-slate-200 bg-white px-3 text-sm font-normal">
              {workspaces.map((workspace) => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}
            </select>
          </label>
        </header>

        {error && <p className="mt-6 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700" role="alert">{error}</p>}
        {notice && <p className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700" role="status">{notice}</p>}

        <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-2xl border border-slate-200 bg-white p-5"><p className="text-sm text-slate-500">All posts</p><p className="mt-2 text-3xl font-semibold">{visiblePosts.length}{hasMorePosts && loadedWorkspaceId === workspaceId ? "+" : ""}</p></div>
          <div className="rounded-2xl border border-slate-200 bg-white p-5"><p className="text-sm text-slate-500">Scheduled</p><p className="mt-2 text-3xl font-semibold">{scheduledCount}</p></div>
          <div className="rounded-2xl border border-slate-200 bg-white p-5"><p className="text-sm text-slate-500">Published</p><p className="mt-2 text-3xl font-semibold">{publishedCount}</p></div>
          <div className="rounded-2xl border border-slate-200 bg-white p-5"><p className="text-sm text-slate-500">Pending approval</p><p className="mt-2 text-3xl font-semibold">{pendingCount}</p></div>
        </div>

        <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm md:p-7">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="font-semibold">{calendarView === "week" ? "Weekly calendar" : "Monthly calendar"}</h2>
              <p className="mt-1 text-xs text-slate-500">Posts are grouped by their scheduled, published or last-updated date.</p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <div className="flex rounded-lg border border-slate-200 p-0.5">
                <button type="button" aria-pressed={calendarView === "month"} onClick={() => setCalendarView("month")} className={`rounded-md px-2.5 py-1.5 text-xs font-semibold ${calendarView === "month" ? "bg-violet-600 text-white" : "text-slate-600"}`}>Month</button>
                <button type="button" aria-pressed={calendarView === "week"} onClick={() => setCalendarView("week")} className={`rounded-md px-2.5 py-1.5 text-xs font-semibold ${calendarView === "week" ? "bg-violet-600 text-white" : "text-slate-600"}`}>Week</button>
              </div>
              <button type="button" onClick={() => setCalendarMonth((month) => calendarView === "week" ? new Date(month.getFullYear(), month.getMonth(), month.getDate() - 7) : new Date(month.getFullYear(), month.getMonth() - 1, 1))} aria-label="Previous period" className="grid h-9 w-9 place-items-center rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50">←</button>
              <span className="min-w-36 text-center text-sm font-semibold text-slate-800">{calendarLabel}</span>
              <button type="button" onClick={() => setCalendarMonth((month) => calendarView === "week" ? new Date(month.getFullYear(), month.getMonth(), month.getDate() + 7) : new Date(month.getFullYear(), month.getMonth() + 1, 1))} aria-label="Next period" className="grid h-9 w-9 place-items-center rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50">→</button>
              <button type="button" onClick={() => setCalendarMonth(new Date())} className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50">Today</button>
            </div>
          </div>
          <div className="mt-5 grid grid-cols-7 gap-px overflow-hidden rounded-xl border border-slate-200 bg-slate-200">
            {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((day) => (
              <div key={day} className="bg-slate-50 px-1 py-2 text-center text-[11px] font-semibold uppercase tracking-wide text-slate-500 sm:px-3">{day}</div>
            ))}
            {displayedDays.map((day) => {
              const key = localDateKey(day);
              const dayPosts = postsByDay.get(key) || [];
              const inMonth = day.getMonth() === calendarMonth.getMonth();
              const isToday = key === localDateKey(new Date());
              return (
                <div key={key} className={`min-h-24 bg-white p-1.5 sm:min-h-28 sm:p-2 ${calendarView === "month" && !inMonth ? "opacity-40" : ""}`}>
                  <div className="flex items-center justify-between">
                    <span className={`grid h-6 w-6 place-items-center rounded-full text-xs ${isToday ? "bg-violet-600 font-semibold text-white" : "text-slate-600"}`}>{day.getDate()}</span>
                    {dayPosts.length > 0 && <span className="text-[10px] font-medium text-slate-400">{dayPosts.length}</span>}
                  </div>
                  <div className="mt-1 space-y-1">
                    {dayPosts.slice(0, 2).map((post) => (
                      <button type="button" key={post.id} title={post.caption || "Untitled post"} onClick={() => setSelectedDateKey(key)} className={`block w-full truncate rounded px-1.5 py-1 text-left text-[10px] font-medium ${post.status === "published" ? "bg-emerald-50 text-emerald-700" : post.status === "scheduled" ? "bg-amber-50 text-amber-700" : post.status === "failed" || post.status === "unknown" ? "bg-rose-50 text-rose-700" : "bg-slate-100 text-slate-600"}`}>
                        {post.targets?.[0] ? `${platformLabel(post.targets[0].platform)} · ` : ""}{post.caption || "Untitled post"}
                      </button>
                    ))}
                    {dayPosts.length > 2 && <p className="px-1 text-[10px] text-slate-400">+{dayPosts.length - 2} more</p>}
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm md:p-7">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div><h2 className="font-semibold">Publishing timeline</h2><p className="mt-1 text-xs text-slate-500">Times are displayed in your browser&apos;s local timezone.{selectedDateKey ? ` Showing ${new Date(`${selectedDateKey}T12:00:00`).toLocaleDateString()}.` : ""}</p></div>
            <div className="flex items-center gap-2">{selectedDateKey && <button type="button" onClick={() => setSelectedDateKey("")} className="rounded-xl border border-slate-200 px-3 py-2.5 text-xs font-semibold text-slate-600 hover:bg-slate-50">Clear day filter</button>}<Link href="/create" className="rounded-xl bg-violet-600 px-4 py-2.5 text-xs font-semibold text-white hover:bg-violet-700">Create post</Link></div>
          </div>
          <div className="mt-5 grid gap-3 sm:grid-cols-[1fr_220px]">
            <label className="grid gap-1.5 text-xs font-semibold text-slate-600">Search captions
              <input value={searchQuery} onChange={(event) => setSearchQuery(event.target.value)} placeholder="Search post captions…" className="h-10 rounded-xl border border-slate-200 px-3 text-sm font-normal outline-none focus:border-violet-400 focus:ring-2 focus:ring-violet-100" />
            </label>
            <label className="grid gap-1.5 text-xs font-semibold text-slate-600">Filter by status
              <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)} className="h-10 rounded-xl border border-slate-200 bg-white px-3 text-sm font-normal">
                <option value="all">All statuses</option>
                <option value="draft">Draft</option>
                <option value="scheduled">Scheduled</option>
                <option value="published">Published</option>
                <option value="failed">Failed</option>
                <option value="unknown">Unknown</option>
                <option value="pending">Pending approval</option>
              </select>
            </label>
          </div>
          <div className="mt-5 space-y-3">
            {filteredPosts.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 px-4 py-12 text-center"><p className="text-sm font-medium text-slate-600">{visiblePosts.length ? "No matching posts" : "No content yet"}</p><p className="mt-2 text-xs text-slate-400">{visiblePosts.length ? "Try another search term or status filter." : "Create a post and schedule it to see it here."}</p></div>
            ) : filteredPosts.map((post) => {
              const date = post.scheduled_at || post.published_at || post.updated_at;
              return <article key={post.id} className="flex flex-col gap-3 rounded-xl border border-slate-100 p-4 sm:flex-row sm:items-center">
                <div className="min-w-40"><p className="text-sm font-semibold text-slate-800">{new Date(date).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}</p><p className="mt-1 text-xs text-slate-500">{new Date(date).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}</p></div>
                <div className="min-w-0 flex-1">
                  <p className="whitespace-pre-wrap break-words text-sm text-slate-700">{post.caption || "Untitled post"}</p>
                  {post.targets && post.targets.length > 0 ? <div className="mt-2 flex flex-wrap gap-1.5">
                    {post.targets.map((target) => <span key={target.social_account_id} className="rounded-md bg-violet-50 px-2 py-1 text-[10px] font-semibold text-violet-700">{platformLabel(target.platform)} · {target.account_name}</span>)}
                  </div> : <span className="mt-2 inline-block rounded-md bg-slate-100 px-2 py-1 text-[10px] font-medium text-slate-500">No publishing account selected</span>}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className={`w-fit rounded-full px-3 py-1 text-xs font-medium ${statusStyles[post.status] || statusStyles.draft}`}>{post.status}</span>
                  {post.approval_status !== "not_required" && <span className={`w-fit rounded-full px-3 py-1 text-xs font-medium ${post.approval_status === "approved" ? "bg-emerald-50 text-emerald-700" : post.approval_status === "pending" ? "bg-violet-50 text-violet-700" : "bg-rose-50 text-rose-700"}`}>{post.approval_status.replace("_", " ")}</span>}
                  {post.status === "scheduled" && (currentRole === "owner" || currentRole === "editor") && <button type="button" disabled={Boolean(busyPostId)} onClick={() => {
                    setReschedulePostId(reschedulePostId === post.id ? "" : post.id);
                    setRescheduleAt(post.scheduled_at ? new Date(new Date(post.scheduled_at).getTime() - new Date(post.scheduled_at).getTimezoneOffset() * 60000).toISOString().slice(0, 16) : "");
                    setRescheduleMinAt(new Date(Date.now() + 60000 - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16));
                    setError("");
                  }} className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-50 disabled:opacity-50">Reschedule</button>}
                  {post.approval_status === "pending" && (currentRole === "owner" || currentRole === "approver") && <div className="flex gap-2">
                    <button type="button" disabled={Boolean(busyPostId)} onClick={() => void reviewPost(post, "approve")} className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50">{busyPostId === post.id ? "Saving…" : "Approve"}</button>
                    <button type="button" disabled={Boolean(busyPostId)} onClick={() => void reviewPost(post, "reject")} className="rounded-lg border border-rose-200 px-3 py-1.5 text-xs font-semibold text-rose-600 disabled:opacity-50">Reject</button>
                  </div>}
                </div>
                {reschedulePostId === post.id && <div className="w-full rounded-xl border border-violet-100 bg-violet-50/50 p-3 sm:basis-full">
                  <label className="grid gap-1.5 text-xs font-semibold text-slate-600">New publishing time
                    <input type="datetime-local" value={rescheduleAt} onChange={(event) => setRescheduleAt(event.target.value)} min={rescheduleMinAt} className="h-10 rounded-lg border border-slate-200 bg-white px-3 text-sm font-normal" />
                  </label>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <button type="button" disabled={busyPostId === post.id || !rescheduleAt} onClick={() => void reschedulePost(post)} className="rounded-lg bg-violet-600 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50">{busyPostId === post.id ? "Saving…" : "Save new time"}</button>
                    <button type="button" disabled={busyPostId === post.id} onClick={() => setReschedulePostId("")} className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-600">Cancel</button>
                  </div>
                  <p className="mt-2 text-[11px] text-slate-500">Uses your device timezone. The current schedule is cancelled before the new time is submitted.</p>
                </div>}
              </article>;
            })}
          </div>
          {hasMorePosts && loadedWorkspaceId === workspaceId && <div className="mt-5 flex justify-center"><button type="button" onClick={() => void loadMorePosts()} disabled={loadingMore} className="rounded-xl border border-slate-200 px-5 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">{loadingMore ? "Loading…" : "Load more posts"}</button></div>}
          {hasMorePosts && (statusFilter !== "all" || searchQuery.trim()) && <p className="mt-3 text-center text-xs text-slate-500">Search and filters apply to posts loaded so far. Load more to include older posts.</p>}
        </section>
      </div>
    </main>
  );
}
