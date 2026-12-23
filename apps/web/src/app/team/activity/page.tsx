"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { apiRequest } from "@/lib/api";

type ActivityItem = {
  id: string;
  action: string;
  entity_type: string;
  entity_id: string | null;
  summary: string;
  details: Record<string, unknown>;
  actor: { id: string; email: string; full_name: string | null } | null;
  created_at: string;
};

const actionLabels: Record<string, string> = {
  "team.member_added": "Member added",
  "team.member_removed": "Member removed",
  "team.role_changed": "Role changed",
  "workspace.approval_policy_changed": "Approval policy changed",
  "workspace.renamed": "Workspace renamed",
};

function TeamActivityContent() {
  const searchParams = useSearchParams();
  const workspaceId = searchParams.get("workspace") || "";
  const [items, setItems] = useState<ActivityItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [offset, setOffset] = useState(0);
  const [hasMore, setHasMore] = useState(false);

  useEffect(() => {
    let active = true;
    apiRequest<{ items: ActivityItem[]; limit: number; offset: number }>(
      `/workspaces/${workspaceId}/activity?limit=50&offset=${offset}`
    ).then((data) => {
      if (!active) return;
      setItems((current) => offset === 0 ? data.items : [...current, ...data.items]);
      setHasMore(data.items.length === 50);
      setError("");
    }).catch((err) => {
      if (active) setError(err instanceof Error ? err.message : "Unable to load activity history.");
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [workspaceId, offset]);

  return <main className="min-h-screen bg-[var(--background)] p-5 md:p-10">
    <div className="mx-auto max-w-4xl">
      <Link href="/team" className="text-sm font-medium text-violet-600 hover:underline">← Team management</Link>
      <header className="mt-6"><p className="text-sm text-[var(--muted)]">Workspace security</p><h1 className="mt-1 text-3xl font-semibold">Activity history</h1><p className="mt-2 text-sm text-[var(--muted)]">A chronological record of workspace and team administration changes.</p></header>
      {error && <p role="alert" className="mt-5 rounded-xl bg-rose-50 p-3 text-sm text-rose-700">{error}</p>}
      <section className="mt-7 divide-y divide-slate-100 rounded-2xl border border-slate-200 bg-white px-5 shadow-sm">
        {items.map((item) => <article key={item.id} className="flex gap-4 py-5">
          <span className="mt-1 grid size-9 shrink-0 place-items-center rounded-full bg-violet-50 text-violet-700">•</span>
          <div className="min-w-0 flex-1"><div className="flex flex-wrap items-center gap-2"><h2 className="text-sm font-semibold text-slate-900">{actionLabels[item.action] || item.action.replaceAll(".", " ")}</h2><time className="text-xs text-slate-400">{new Date(item.created_at).toLocaleString()}</time></div><p className="mt-1 text-sm text-slate-600">{item.summary}</p><p className="mt-1 text-xs text-slate-400">By {item.actor?.full_name || item.actor?.email || "Former member"}</p></div>
        </article>)}
        {!loading && items.length === 0 && <p className="py-12 text-center text-sm text-slate-500">No activity has been recorded yet.</p>}
        {loading && <p className="py-8 text-center text-sm text-slate-500">Loading activity…</p>}
      </section>
      {hasMore && !loading && <div className="mt-5 text-center"><button onClick={() => { setLoading(true); setOffset((value) => value + 50); }} className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700">Load more</button></div>}
    </div>
  </main>;
}


export default function TeamActivityPage() {
  return <Suspense fallback={<main className="min-h-screen grid place-items-center text-sm text-slate-500">Loading activity…</main>}><TeamActivityContent /></Suspense>;
}
