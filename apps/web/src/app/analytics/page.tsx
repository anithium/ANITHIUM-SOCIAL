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

type SocialAccount = { id: string; platform: string; account_name: string; status: string; scopes: string[]; token_type?: string | null };
type InsightValue = { value?: number | string | Record<string, unknown>; end_time?: string };
type InsightMetric = { name: string; title?: string; description?: string; period: string; values: InsightValue[] };
type InstagramInsights = { account_id: string; account_name: string; period: string; metrics: InsightMetric[]; source: string };
type HistoricalInsights = InstagramInsights & { latest_captured_at: string | null };
type LinkedInAnalytics = { account_id: string; account_name: string; totals: Record<string, number>; shares: Array<{ share: string | null; statistics: Record<string, number> }> };

function TrendCard({ metric }: { metric: InsightMetric }) {
  const points = metric.values
    .map((item) => typeof item.value === "number" ? item.value : Number(item.value))
    .filter((value) => Number.isFinite(value));
  const maximum = Math.max(1, ...points);
  const latestValue = points.length > 0 ? points[points.length - 1] : null;
  const previousValue = points.length > 1 ? points[points.length - 2] : null;
  const change = latestValue !== null && previousValue !== null ? latestValue - previousValue : null;
  const changePercent = change !== null && previousValue !== null && previousValue !== 0
    ? (change / Math.abs(previousValue)) * 100
    : null;
  const coordinates = points.map((value, index) => {
    const x = points.length < 2 ? 160 : (index / (points.length - 1)) * 320;
    const y = 82 - (value / maximum) * 70;
    return `${x},${y}`;
  }).join(" ");

  return (
    <article className="rounded-xl border border-slate-200 p-4">
      <div className="flex items-center justify-between gap-2">
        <p className="text-sm font-semibold capitalize text-slate-800">{(metric.title || metric.name).replaceAll("_", " ")}</p>
        <div className="text-right">
          <p className="text-xs text-slate-500">{points.length} data points</p>
          {change !== null ? (
            <p className="mt-1 text-xs font-medium text-slate-600">
              {change > 0 ? "+" : ""}{change.toLocaleString()}
              {changePercent !== null ? ` (${changePercent > 0 ? "+" : ""}${changePercent.toFixed(1)}%)` : ""}
              <span className="font-normal text-slate-400"> vs previous</span>
            </p>
          ) : points.length === 1 ? (
            <p className="mt-1 text-xs text-slate-400">Baseline captured</p>
          ) : null}
        </div>
      </div>
      {points.length === 0 ? (
        <p className="mt-6 text-xs text-slate-400">No historical values collected yet.</p>
      ) : (
        <>
          <svg viewBox="0 0 320 90" role="img" aria-label={`${metric.name} historical trend`} className="mt-3 h-24 w-full overflow-visible">
            <line x1="0" y1="83" x2="320" y2="83" stroke="#e2e8f0" strokeWidth="1" />
            <polyline points={coordinates} fill="none" stroke="#7c3aed" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
            {points.map((value, index) => {
              const x = points.length < 2 ? 160 : (index / (points.length - 1)) * 320;
              const y = 82 - (value / maximum) * 70;
              return <circle key={`${metric.name}-${index}`} cx={x} cy={y} r="2.5" fill="#7c3aed" />;
            })}
          </svg>
          <div className="mt-1 flex justify-between text-[11px] text-slate-400">
            <span>{metric.values[0]?.end_time ? new Date(metric.values[0].end_time).toLocaleDateString() : "Start"}</span>
            <span>{points[points.length - 1].toLocaleString()}</span>
          </div>
        </>
      )}
    </article>
  );
}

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
  const [socialAccounts, setSocialAccounts] = useState<SocialAccount[]>([]);
  const [selectedAccountId, setSelectedAccountId] = useState("");
  const [insights, setInsights] = useState<InstagramInsights | null>(null);
  const [insightsLoading, setInsightsLoading] = useState(false);
  const [insightsError, setInsightsError] = useState("");
  const [historical, setHistorical] = useState<HistoricalInsights | null>(null);
  const [historicalLoadedFor, setHistoricalLoadedFor] = useState("");
  const [historicalError, setHistoricalError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);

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
  }, [workspaceId, since, until, refreshKey]);

  useEffect(() => {
    if (!workspaceId) return;
    let active = true;
    apiRequest<SocialAccount[]>(`/workspaces/${workspaceId}/social-accounts`)
      .then((items) => {
        if (!active) return;
        const supportedAccounts = items.filter((item) => (["instagram", "facebook"].includes(item.platform) || (item.platform === "linkedin" && item.token_type === "ORGANIZATION")) && item.status === "active");
        setSocialAccounts(supportedAccounts);
        setSelectedAccountId((current) => supportedAccounts.some((item) => item.id === current) ? current : (supportedAccounts[0]?.id || ""));
        setInsights(null);
        setInsightsLoading(supportedAccounts.length > 0);
        setInsightsError("");
      })
      .catch((err: unknown) => {
        if (active) {
          setSocialAccounts([]);
          setSelectedAccountId("");
          setInsights(null);
          setInsightsLoading(false);
          setInsightsError(err instanceof Error ? err.message : "Unable to load connected accounts.");
        }
      });
    return () => { active = false; };
  }, [workspaceId]);

  const selectedAccount = socialAccounts.find((account) => account.id === selectedAccountId);
  const selectedPlatform = selectedAccount?.platform || "instagram";

  useEffect(() => {
    if (!workspaceId || !selectedAccountId) return;
    let active = true;
    const params = new URLSearchParams({ period: "day" });
    if (since) params.set("since", since);
    if (until) params.set("until", until);
    const request = selectedPlatform === "linkedin"
      ? apiRequest<LinkedInAnalytics>(`/workspaces/${workspaceId}/analytics/linkedin/${selectedAccountId}?${params.toString()}`).then((result) => ({
          account_id: result.account_id,
          account_name: result.account_name,
          period: "day",
          source: "LinkedIn Community Management API",
          metrics: Object.entries(result.totals).map(([name, value]) => ({
            name,
            period: "lifetime",
            values: [{ value }],
          })),
        }))
      : apiRequest<InstagramInsights>(`/workspaces/${workspaceId}/analytics/${selectedPlatform}/${selectedAccountId}?${params.toString()}`);
    request.then((result) => {
        if (active) {
          setInsights(result);
          setInsightsError("");
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setInsights(null);
          setInsightsError(err instanceof Error ? err.message : `Unable to load ${selectedPlatform} insights.`);
        }
      })
      .finally(() => { if (active) setInsightsLoading(false); });
    return () => { active = false; };
  }, [workspaceId, selectedAccountId, selectedPlatform, since, until, refreshKey]);

  useEffect(() => {
    if (!workspaceId || !selectedAccountId) return;
    if (selectedPlatform !== "instagram") return;
    let active = true;
    const params = new URLSearchParams({ period: "day" });
    if (since) params.set("since", since);
    if (until) params.set("until", until);
    apiRequest<HistoricalInsights>(`/workspaces/${workspaceId}/analytics/instagram/${selectedAccountId}/history?${params.toString()}`)
      .then((result) => {
        if (active) {
          setHistorical(result);
          setHistoricalError("");
          setHistoricalLoadedFor(selectedAccountId);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setHistoricalError(err instanceof Error ? err.message : "Unable to load historical insights.");
          setHistoricalLoadedFor(selectedAccountId);
        }
      })
    return () => { active = false; };
  }, [workspaceId, selectedAccountId, selectedPlatform, since, until]);

  const insightMetricValue = (name: string): string => {
    const metric = insights?.metrics.find((item) => item.name === name);
    const latest = metric?.values?.[metric.values.length - 1]?.value;
    if (typeof latest === "number") return latest.toLocaleString();
    if (typeof latest === "string") return latest;
    return "—";
  };

  const historicalMetricValue = (name: string): string => {
    const metric = historical?.metrics.find((item) => item.name === name);
    const latest = metric?.values?.[metric.values.length - 1]?.value;
    if (typeof latest === "number") return latest.toLocaleString();
    if (typeof latest === "string") return latest;
    return "—";
  };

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
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" onClick={() => { setLoading(true); setInsightsLoading(Boolean(selectedAccountId)); setHistoricalLoadedFor(""); setRefreshKey((value) => value + 1); }} disabled={loading || insightsLoading} className="h-11 rounded-xl border border-slate-200 bg-white px-4 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">{loading || insightsLoading ? "Refreshing…" : "Refresh data"}</button>
            <Link href="/published" className="text-xs font-semibold text-violet-600 hover:text-violet-800">Publishing history →</Link>
          </div>
          <label className="grid min-w-52 gap-2 text-xs font-semibold text-slate-600">Workspace
            <select value={workspaceId} onChange={(event) => { setData(null); setError(""); setLoading(true); setInsights(null); setHistorical(null); setHistoricalError(""); setHistoricalLoadedFor(""); setInsightsLoading(true); setWorkspaceId(event.target.value); }} className="h-11 rounded-xl border border-slate-200 bg-white px-3 text-sm font-normal">
              {workspaces.map((workspace) => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}
            </select>
          </label>
        </header>

        <section className="mt-6 flex flex-wrap items-end gap-3 rounded-2xl border border-slate-200 bg-white p-4">
          <label className="grid gap-1.5 text-xs font-semibold text-slate-600">From (UTC)
            <input type="date" value={since} max={until || undefined} onChange={(event) => { setLoading(true); setError(""); setInsightsLoading(true); setHistorical(null); setHistoricalError(""); setHistoricalLoadedFor(""); setSince(event.target.value); }} className="h-10 rounded-lg border border-slate-200 px-3 text-sm font-normal" />
          </label>
          <label className="grid gap-1.5 text-xs font-semibold text-slate-600">To (UTC)
            <input type="date" value={until} min={since || undefined} onChange={(event) => { setLoading(true); setError(""); setInsightsLoading(true); setHistorical(null); setHistoricalError(""); setHistoricalLoadedFor(""); setUntil(event.target.value); }} className="h-10 rounded-lg border border-slate-200 px-3 text-sm font-normal" />
          </label>
          <button type="button" onClick={() => { setLoading(true); setError(""); setInsightsLoading(true); setHistorical(null); setHistoricalError(""); setHistoricalLoadedFor(""); setSince(""); setUntil(""); }} className="h-10 rounded-lg border border-slate-200 px-4 text-xs font-semibold text-slate-600 hover:bg-slate-50">Clear dates</button>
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

            <section className="mt-5 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex flex-wrap items-end justify-between gap-3">
                <div>
                  <h2 className="font-semibold text-slate-900">{selectedPlatform === "linkedin" ? "LinkedIn Page analytics" : selectedPlatform === "facebook" ? "Facebook Page insights" : "Instagram audience insights"}</h2>
                  <p className="mt-1 text-xs text-slate-500">Live account metrics returned by the connected platform API.</p>
                </div>
                {socialAccounts.length > 0 && (
                  <label className="grid gap-1.5 text-xs font-semibold text-slate-600">Social account
                    <select value={selectedAccountId} onChange={(event) => { setInsights(null); setInsightsError(""); setHistoricalError(""); setHistorical(null); setHistoricalLoadedFor(""); setInsightsLoading(Boolean(event.target.value)); setSelectedAccountId(event.target.value); }} className="h-10 min-w-48 rounded-lg border border-slate-200 bg-white px-3 text-sm font-normal">
                      {socialAccounts.map((account) => <option key={account.id} value={account.id}>{account.account_name}</option>)}
                    </select>
                  </label>
                )}
              </div>
              {insightsError && <p role="alert" className="mt-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">{insightsError} If permission is missing, check the required insights permission for this platform and reconnect the account.</p>}
              {!selectedAccountId && <p className="mt-5 text-sm text-slate-500">Connect an active Instagram professional account, Facebook Page, or LinkedIn organization Page to load live insights.</p>}
              {insightsLoading && <p className="mt-5 text-sm text-slate-500">Fetching metrics from Meta…</p>}
              {insights && (
                <>
                  <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                    {selectedPlatform === "linkedin" ? (
                      <>
                        <Metric label="Impressions" value={insightMetricValue("impressionCount")} note="Organic Page share impressions" />
                        <Metric label="Unique impressions" value={insightMetricValue("uniqueImpressionsCount")} note="Organic unique impressions" />
                        <Metric label="Engagement" value={insightMetricValue("engagement") === "—" ? "—" : `${(Number(insightMetricValue("engagement")) * 100).toFixed(2)}%`} note="Clicks, likes, comments and shares / impressions" />
                        <Metric label="Clicks" value={insightMetricValue("clickCount")} note="Organic share clicks" />
                        <Metric label="Likes" value={insightMetricValue("likeCount")} note="Organic share likes" />
                        <Metric label="Comments" value={insightMetricValue("commentCount")} note="Organic share comments" />
                        <Metric label="Shares" value={insightMetricValue("shareCount")} note="Organic reshares" />
                        <Metric label="Posts with activity" value={insights.metrics.length} note="Returned metric groups" />
                      </>
                    ) : selectedPlatform === "facebook" ? (
                      <>
                        <Metric label="Post impressions" value={insightMetricValue("page_posts_impressions")} note="Latest daily Page value" />
                        <Metric label="Post engagements" value={insightMetricValue("page_post_engagements")} note="Latest daily Page value" />
                        <Metric label="Daily follows" value={insightMetricValue("page_daily_follows_unique")} note="Latest daily Page value" />
                        <Metric label="Media views" value={insightMetricValue("page_media_view")} note="Latest daily Page value" />
                      </>
                    ) : (
                      <>
                        <Metric label="Reach" value={insightMetricValue("reach")} note="Latest daily value from Meta" />
                        <Metric label="Profile views" value={insightMetricValue("profile_views")} note="Latest daily value from Meta" />
                        <Metric label="Total interactions" value={insightMetricValue("total_interactions")} note="Latest daily value from Meta" />
                        <Metric label="Followers" value={historicalMetricValue("followers_count") !== "—" ? historicalMetricValue("followers_count") : insightMetricValue("follower_count")} note="Latest saved profile snapshot" />
                        <Metric label="Media count" value={historicalMetricValue("media_count")} note="Latest saved profile snapshot" />
                      </>
                    )}
                  </div>
                  <p className="mt-3 text-right text-[11px] text-slate-400">Source: {insights.source}. {selectedPlatform === "linkedin" ? "Organic statistics only; sponsored activity is excluded." : `Daily period. Facebook Page Insights may be unavailable for Pages with fewer than 100 likes.`}</p>
                </>
              )}
            </section>

            {selectedPlatform === "instagram" && <section className="mt-5 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex flex-wrap items-end justify-between gap-3">
                <div>
                  <h2 className="font-semibold text-slate-900">Historical Instagram trends</h2>
                  <p className="mt-1 text-xs text-slate-500">Daily snapshots collected automatically by Anithium Social.</p>
                </div>
                {historical?.latest_captured_at && (
                  <p className="text-[11px] text-slate-400">
                    Last collected {new Date(historical.latest_captured_at).toLocaleString()}
                  </p>
                )}
              </div>
              {selectedAccountId && historicalLoadedFor !== selectedAccountId && <p className="mt-5 text-sm text-slate-500">Loading saved history…</p>}
              {historicalError && <p role="alert" className="mt-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">{historicalError}</p>}
              {selectedAccountId && historicalLoadedFor === selectedAccountId && !historicalError && (!historical || historical.account_id !== selectedAccountId || historical.metrics.length === 0) && (
                <p className="mt-5 rounded-xl border border-dashed border-slate-200 p-6 text-center text-sm text-slate-500">
                  No historical snapshots yet. The background worker collects Instagram insights daily at 04:15 UTC. Keep the worker running to start building your history.
                </p>
              )}
              {historical && historical.account_id === selectedAccountId && historical.metrics.length > 0 && (
                <div className="mt-4 grid gap-3 md:grid-cols-2">
                  {historical.metrics.map((metric) => <TrendCard key={metric.name} metric={metric} />)}
                </div>
              )}
            </section>}
          </>
        )}
      </div>
    </main>
  );
}
