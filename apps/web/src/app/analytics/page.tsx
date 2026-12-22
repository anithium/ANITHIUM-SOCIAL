"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { Workspace } from "@/lib/api";

type AccountAnalytics = {
  account_id: string;
  platform: string;
  account_name: string;
  jobs: Record<string, number>;
};

type AnalyticsOverview = {
  range: { since: string | null; until: string | null; timezone: string };
  posts: { total: number; draft: number; scheduled: number; published: number; failed: number; unknown: number };
  publishing: {
    total_jobs: number;
    published: number;
    failed: number;
    scheduled: number;
    processing: number;
    cancelled: number;
    unknown: number;
    success_rate: number | null;
  };
  accounts: AccountAnalytics[];
  external_insights: { available: boolean; reason: string };
};

const jobStatuses = [
  { key: "published", label: "Published", color: "bg-emerald-500" },
  { key: "failed", label: "Failed", color: "bg-rose-500" },
  { key: "scheduled", label: "Scheduled", color: "bg-amber-500" },
  { key: "processing", label: "Processing", color: "bg-sky-500" },
  { key: "cancelled", label: "Cancelled", color: "bg-slate-400" },
  { key: "unknown", label: "Unknown", color: "bg-orange-500" },
];

function Metric({ label, value, note }: { label: string; value: string | number; note: string }) {
  return (
    <article className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <p className="text-sm text-slate-500">{label}</p>
      <p className="mt-3 text-3xl font-semibold tracking-tight text-slate-900">{value}</p>
      <p className="mt-2 text-xs text-slate-400">{note}</p>
    </article>
  );
}

export default function AnalyticsPage() {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [workspaceId, setWorkspaceId] = useState("");
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const [data, setData] = useState<AnalyticsOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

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
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!workspaceId) return;
    let active = true;
    const params = new URLSearchParams();
    if (since) params.set("since", since);
    if (until) params.set("until", until);
    const query = params.toString();
    apiRequest<AnalyticsOverview>(`/workspaces/${workspaceId}/analytics/overview${query ? `?${query}` : ""}`)
      .then((result) => { if (active) setData(result); })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : "Unable to load analytics.");
      })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [workspaceId, since, until]);

  const maxJobs = useMemo(
    () => Math.max(1, ...(data ? jobStatuses.map((item) => data.publishing[item.key as keyof typeof data.publishing] as number) : [1])),
    [data],
  );

  if (loading && !data) {
    return <main className="grid min-h-screen place-items-center text-sm text-slate-500">Loading analytics…</main>;
  }

  return (
    <main className="min-h-screen bg-[var(--background)] px-4 py-8 md:px-8">
      <div className="mx-auto max-w-6xl">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <Link href="/" className="text-sm font-medium text-violet-600 hover:text-violet-800">← Back to dashboard</Link>
            <p className="mt-5 text-xs font-bold uppercase tracking-[.18em] text-violet-600">Performance</p>
            <h1 className="mt-2 text-3xl font-semibold tracking-tight">Analytics</h1>
            <p className="mt-2 text-sm text-slate-500">Publishing performance from your workspace activity.</p>
          </div>
          <label className="grid min-w-52 gap-2 text-xs font-semibold text-slate-600">Workspace
            <select value={workspaceId} onChange={(event) => { setData(null); setError(""); setLoading(true); setWorkspaceId(event.target.value); }} className="h-11 rounded-xl border border-slate-200 bg-white px-3 text-sm font-normal">
              {workspaces.map((workspace) => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}
            </select>
          </label>
        </header>

        <section className="mt-6 flex flex-wrap items-end gap-3 rounded-2xl border border-slate-200 bg-white p-4">
          <label className="grid gap-1.5 text-xs font-semibold text-slate-600">From (UTC)
            <input type="date" value={since} max={until || undefined} onChange={(event) => { setLoading(true); setError(""); setSince(event.target.value); }} className="h-10 rounded-lg border border-slate-200 px-3 text-sm font-normal" />
          </label>
          <label className="grid gap-1.5 text-xs font-semibold text-slate-600">To (UTC)
            <input type="date" value={until} min={since || undefined} onChange={(event) => { setLoading(true); setError(""); setUntil(event.target.value); }} className="h-10 rounded-lg border border-slate-200 px-3 text-sm font-normal" />
          </label>
          <button type="button" onClick={() => { setLoading(true); setError(""); setSince(""); setUntil(""); }} className="h-10 rounded-lg border border-slate-200 px-4 text-xs font-semibold text-slate-600 hover:bg-slate-50">Clear dates</button>
          {workspaceId && <a href={`${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8001"}/api/v1/workspaces/${workspaceId}/analytics/export.csv${since || until ? `?${new URLSearchParams({ ...(since ? { since } : {}), ...(until ? { until } : {}) }).toString()}` : ""}`} className="inline-flex h-10 items-center rounded-lg bg-violet-600 px-4 text-xs font-semibold text-white hover:bg-violet-700">Export CSV</a>}
          <p className="ml-auto text-xs text-slate-400">Date filters use UTC calendar days.</p>
        </section>

        {error && <p className="mt-5 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700" role="alert">{error}</p>}

        {data && (
          <>
            <div className="mt-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <Metric label="Total posts" value={data.posts.total} note="Posts created in selected range" />
              <Metric label="Published posts" value={data.posts.published} note="Post records marked published" />
              <Metric label="Scheduled posts" value={data.posts.scheduled} note="Currently scheduled posts" />
              <Metric label="Publishing success rate" value={data.publishing.success_rate === null ? "—" : `${data.publishing.success_rate}%`} note="Successful jobs / completed jobs" />
            </div>

            <div className="mt-6 grid gap-5 xl:grid-cols-[1.1fr_1fr]">
              <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm md:p-6">
                <h2 className="font-semibold text-slate-900">Publishing activity</h2>
                <p className="mt-1 text-xs text-slate-500">{data.publishing.total_jobs} jobs in selected range</p>
                <div className="mt-6 space-y-4">
                  {jobStatuses.map((item) => {
                    const count = data.publishing[item.key as keyof typeof data.publishing] as number;
                    return (
                      <div key={item.key}>
                        <div className="mb-1.5 flex justify-between text-xs"><span className="font-medium text-slate-600">{item.label}</span><span className="tabular-nums text-slate-500">{count}</span></div>
                        <div className="h-2.5 overflow-hidden rounded-full bg-slate-100"><div className={`h-full rounded-full ${item.color}`} style={{ width: `${(count / maxJobs) * 100}%` }} /></div>
                      </div>
                    );
                  })}
                </div>
              </section>

              <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm md:p-6">
                <h2 className="font-semibold text-slate-900">Account performance</h2>
                <p className="mt-1 text-xs text-slate-500">Publishing jobs grouped by connected account</p>
                {data.accounts.length === 0 ? (
                  <p className="mt-8 rounded-xl border border-dashed border-slate-200 p-6 text-center text-sm text-slate-400">No publishing jobs in this date range.</p>
                ) : (
                  <div className="mt-4 divide-y divide-slate-100">
                    {data.accounts.map((account) => (
                      <article key={account.account_id} className="py-4 first:pt-1 last:pb-0">
                        <div className="flex items-center justify-between gap-3"><div><p className="text-sm font-semibold text-slate-800">{account.account_name}</p><p className="mt-1 text-xs capitalize text-slate-400">{account.platform}</p></div><span className="text-xs text-slate-500">{Object.values(account.jobs).reduce((sum, count) => sum + count, 0)} jobs</span></div>
                        <div className="mt-3 flex flex-wrap gap-2">{jobStatuses.map((item) => account.jobs[item.key] > 0 && <span key={item.key} className="rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-600">{item.label}: {account.jobs[item.key]}</span>)}</div>
                      </article>
                    ))}
                  </div>
                )}
              </section>
            </div>

            <section className="mt-5 rounded-2xl border border-amber-200 bg-amber-50 p-5">
              <h2 className="text-sm font-semibold text-amber-900">Instagram audience insights are not connected yet</h2>
              <p className="mt-1 text-sm leading-6 text-amber-800">{data.external_insights.reason} Reach, impressions, follower growth and engagement from Instagram will appear only after the required Meta permission and metrics sync are implemented.</p>
            </section>
          </>
        )}
      </div>
    </main>
  );
}
