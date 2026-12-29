"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { Workspace } from "@/lib/api";

type MediaInsight = {
  name: string;
  title?: string;
  period?: string;
  group?: string;
  values: { value?: number | string }[];
};

type MediaInsightsResponse = {
  job_id: string;
  account_name: string;
  provider_media_id?: string;
  provider_post_id?: string;
  post_id?: string;
  metrics: MediaInsight[];
  source: string;
};

type PublishingAttemptEvent = {
  attempt: number;
  event: string;
  occurred_at: string;
  retry_delay_seconds?: number;
};

type PublishingRecord = {
  id: string;
  post_id: string;
  caption: string;
  platform: string;
  account_name: string;
  status: string;
  scheduled_at: string;
  attempts: number;
  max_attempts: number;
  provider_post_id: string | null;
  last_error: string | null;
  attempt_history: PublishingAttemptEvent[];
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
};

const statusStyle: Record<string, string> = {
  scheduled: "bg-amber-50 text-amber-700",
  processing: "bg-blue-50 text-blue-700",
  published: "bg-emerald-50 text-emerald-700",
  failed: "bg-red-50 text-red-700",
  unknown: "bg-orange-50 text-orange-700",
  cancelled: "bg-slate-100 text-slate-600",
};

export default function PublishedPage() {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [workspaceId, setWorkspaceId] = useState("");
  const [records, setRecords] = useState<PublishingRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retryingId, setRetryingId] = useState("");
  const [insightsByJob, setInsightsByJob] = useState<Record<string, MediaInsightsResponse>>({});
  const [insightsLoadingId, setInsightsLoadingId] = useState("");
  const [insightsError, setInsightsError] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [search, setSearch] = useState("");

  useEffect(() => {
    let active = true;
    apiRequest<Workspace[]>("/workspaces")
      .then((items) => {
        if (!active) return;
        setWorkspaces(items);
        setWorkspaceId(items[0]?.id || "");
      })
      .catch((err: unknown) => { if (active) setError(err instanceof Error ? err.message : "Unable to load workspaces."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!workspaceId) return;
    let active = true;
    apiRequest<PublishingRecord[]>(`/workspaces/${workspaceId}/posts/publishing-history?limit=100`)
      .then((items) => { if (active) setRecords(items); })
      .catch((err: unknown) => { if (active) setError(err instanceof Error ? err.message : "Unable to load publishing history."); });
    return () => { active = false; };
  }, [workspaceId]);

  async function retryJob(jobId: string) {
    if (!workspaceId || retryingId) return;
    setRetryingId(jobId);
    setError("");
    try {
      await apiRequest("/workspaces/" + workspaceId + "/posts/publishing-history/" + jobId + "/retry", { method: "POST" });
      const items = await apiRequest<PublishingRecord[]>("/workspaces/" + workspaceId + "/posts/publishing-history?limit=100");
      setRecords(items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to retry this publishing job.");
    } finally {
      setRetryingId("");
    }
  }
  async function loadMediaInsights(jobId: string) {
    if (!workspaceId || insightsLoadingId) return;
    setInsightsLoadingId(jobId);
    setInsightsError("");
    try {
      const record = records.find((item) => item.id === jobId);
      if (!record || !["instagram", "x"].includes(record.platform)) {
        throw new Error("Post analytics are not available for this platform yet.");
      }
      const endpoint = record.platform === "x"
        ? "x"
        : "instagram";
      const result = await apiRequest<MediaInsightsResponse>(
        `/workspaces/${workspaceId}/analytics/${endpoint}/publishing-jobs/${jobId}`,
      );
      setInsightsByJob((current) => ({ ...current, [jobId]: result }));
    } catch (err) {
      setInsightsError(err instanceof Error ? err.message : "Unable to load Instagram media insights.");
    } finally {
      setInsightsLoadingId("");
    }
  }

  const filteredRecords = records.filter((record) => {
    const matchesStatus = statusFilter === "all" || record.status === statusFilter;
    const matchesSearch = !search.trim() || record.caption.toLowerCase().includes(search.trim().toLowerCase()) || record.account_name.toLowerCase().includes(search.trim().toLowerCase());
    return matchesStatus && matchesSearch;
  });
  const statusCounts = records.reduce<Record<string, number>>((counts, record) => {
    counts[record.status] = (counts[record.status] || 0) + 1;
    return counts;
  }, {});

  if (loading) return <main className="grid min-h-screen place-items-center text-sm text-slate-500">Loading publishing history…</main>;

  return (
    <main className="min-h-screen bg-[var(--background)] px-4 py-8 md:px-8">
      <div className="mx-auto max-w-5xl">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <Link href="/" className="text-sm font-medium text-violet-600 hover:text-violet-800">← Back to dashboard</Link>
            <p className="mt-5 text-xs font-bold uppercase tracking-[.18em] text-violet-600">Publishing activity</p>
            <h1 className="mt-2 text-3xl font-semibold tracking-tight">Publishing history</h1>
            <p className="mt-2 text-sm text-slate-500">Track scheduled jobs, successful posts and publishing errors.</p>
          </div>
          <label className="grid min-w-52 gap-2 text-xs font-semibold text-slate-600">Workspace
            <select value={workspaceId} onChange={(event) => setWorkspaceId(event.target.value)} className="h-11 rounded-xl border border-slate-200 bg-white px-3 text-sm font-normal">
              {workspaces.map((workspace) => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}
            </select>
          </label>
        </header>
        {error && <p className="mt-6 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700" role="alert">{error}</p>}
        {insightsError && <p className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800" role="alert">{insightsError}</p>}
        <section className="mt-8 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm md:p-7">
          <div className="flex flex-wrap items-center justify-between gap-3"><div><h2 className="font-semibold">Publishing jobs</h2><p className="mt-1 text-xs text-slate-500">{records.length} recent jobs · {statusCounts.published || 0} published · {statusCounts.failed || 0} failed · {statusCounts.unknown || 0} unknown</p></div><Link href="/calendar" className="text-xs font-semibold text-violet-600 hover:text-violet-800">Open calendar →</Link></div>
          <div className="mt-4 grid gap-3 sm:grid-cols-[1fr_190px]">
            <label className="grid gap-1.5 text-xs font-semibold text-slate-600">Search history
              <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search caption or account…" className="h-10 rounded-lg border border-slate-200 px-3 text-sm font-normal outline-none focus:border-violet-400" />
            </label>
            <label className="grid gap-1.5 text-xs font-semibold text-slate-600">Filter status
              <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)} className="h-10 rounded-lg border border-slate-200 bg-white px-3 text-sm font-normal">
                <option value="all">All statuses</option>
                {["scheduled", "processing", "published", "failed", "unknown", "cancelled"].map((status) => <option key={status} value={status}>{status[0].toUpperCase() + status.slice(1)}</option>)}
              </select>
            </label>
          </div>
          <div className="mt-5 space-y-3">
            {filteredRecords.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 px-4 py-12 text-center"><p className="text-sm font-medium text-slate-600">{records.length === 0 ? "No publishing activity yet" : "No matching publishing jobs"}</p><p className="mt-2 text-xs text-slate-400">{records.length === 0 ? "Scheduled posts will appear here, including their final status." : "Try a different search or status filter."}</p></div>
            ) : filteredRecords.map((record) => (
              <article key={record.id} className="rounded-xl border border-slate-100 p-4">
                <div className="flex flex-wrap items-center justify-between gap-3"><p className="text-sm font-semibold text-slate-800">{record.account_name} · {record.platform}</p><span className={`rounded-full px-3 py-1 text-xs font-medium ${statusStyle[record.status] || "bg-slate-100 text-slate-600"}`}>{record.status}</span></div>
                <p className="mt-3 whitespace-pre-wrap break-words text-sm text-slate-700">{record.caption || "Untitled post"}</p>
                <div className="mt-3 grid gap-2 text-xs text-slate-500 sm:grid-cols-2">
                  <p>Scheduled: {new Date(record.scheduled_at).toLocaleString()}</p>
                  <p>Attempts: {record.attempts} / {record.max_attempts}</p>
                  {record.finished_at && <p>Finished: {new Date(record.finished_at).toLocaleString()}</p>}
                  {record.provider_post_id && <p className="break-all">{record.platform === "instagram" ? "Instagram media ID" : "Provider post ID"}: {record.provider_post_id}</p>}
                </div>
                {record.attempt_history?.length > 0 && (
                  <div className="mt-4 rounded-xl bg-slate-50 p-3">
                    <div className="flex items-center justify-between gap-3">
                      <p className="text-xs font-semibold text-slate-700">Attempt timeline</p>
                      <span className="text-[11px] text-slate-400">{record.attempt_history.length} events</span>
                    </div>
                    <ol className="mt-3 space-y-3">
                      {record.attempt_history.map((event, index) => {
                        const labels: Record<string, string> = {
                          started: "Publishing started",
                          retry_scheduled: "Retry scheduled",
                          published: "Published successfully",
                          failed: "Publishing failed",
                          unknown: "Outcome unknown",
                        };
                        const label = labels[event.event] || event.event.replaceAll("_", " ");
                        return (
                          <li key={index} className="flex gap-3 text-xs">
                            <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-violet-500" aria-hidden="true" />
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                                <p className="font-medium capitalize text-slate-700">{label}</p>
                                <time className="text-[11px] text-slate-400" dateTime={event.occurred_at}>
                                  {new Date(event.occurred_at).toLocaleString()}
                                </time>
                              </div>
                              <p className="mt-1 text-[11px] text-slate-500">
                                Attempt {event.attempt}
                                {event.retry_delay_seconds ? ` · retry in ${event.retry_delay_seconds}s` : ""}
                              </p>
                            </div>
                          </li>
                        );
                      })}
                    </ol>
                  </div>
                )}
                {record.last_error && <p className="mt-3 rounded-lg border border-red-100 bg-red-50 p-3 text-xs text-red-700">{record.last_error}</p>}
                {record.status === "published" && ["instagram", "x"].includes(record.platform) && (
                  <div className="mt-3">
                    <button
                      type="button"
                      disabled={insightsLoadingId !== ""}
                      onClick={() => loadMediaInsights(record.id)}
                      className="rounded-lg border border-violet-200 px-3 py-2 text-xs font-semibold text-violet-700 hover:bg-violet-50 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {insightsLoadingId === record.id ? "Loading insights…" : insightsByJob[record.id] ? "Refresh post insights" : "View post insights"}
                    </button>
                    {insightsByJob[record.id] && (
                      <div className="mt-3 grid gap-2 sm:grid-cols-3 lg:grid-cols-4">
                        {insightsByJob[record.id].metrics.map((metric) => {
                          const value = metric.values[metric.values.length - 1]?.value;
                          return (
                            <div key={metric.name} className="rounded-lg bg-slate-50 px-3 py-2">
                              <p className="text-[11px] text-slate-500">{metric.title || metric.name}{metric.group ? ` · ${metric.group.replaceAll("_", " ")}` : ""}</p>
                              <p className="mt-1 text-lg font-semibold text-slate-800">{typeof value === "number" ? value.toLocaleString() : value ?? "—"}</p>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}
                {record.status === "unknown" && <p className="mt-2 text-xs font-medium text-orange-700">Check the platform before attempting another publish to avoid duplicates.</p>}
                {record.status === "failed" && (
                  <button type="button" disabled={retryingId !== ""} onClick={() => retryJob(record.id)} className="mt-3 rounded-lg bg-violet-600 px-3 py-2 text-xs font-semibold text-white hover:bg-violet-700 disabled:cursor-not-allowed disabled:opacity-50">
                    {retryingId === record.id ? "Queueing retry…" : "Retry publishing"}
                  </button>
                )}
              </article>
            ))}
          </div>
        </section>
      </div>
    </main>
  );
}
