"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import type { ChangeEvent } from "react";
import { apiRequest } from "@/lib/api";
import type { MediaAsset, Workspace } from "@/lib/api";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
  return (bytes / (1024 * 1024)).toFixed(1) + " MB";
}

export default function MediaLibraryPage() {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [workspaceId, setWorkspaceId] = useState("");
  const [assets, setAssets] = useState<MediaAsset[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [deletingId, setDeletingId] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);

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
    apiRequest<MediaAsset[]>("/workspaces/" + workspaceId + "/media?limit=100&offset=0")
      .then((items) => { if (active) { setAssets(items); setHasMore(items.length === 100); } })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : "Unable to load media.");
      });
    return () => { active = false; };
  }, [workspaceId]);

  async function uploadFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files || []);
    event.target.value = "";
    if (!workspaceId || files.length === 0) return;
    setUploading(true);
    setError("");
    setNotice("");
    let uploaded = 0;
    try {
      for (const file of files) {
        const body = new FormData();
        body.append("file", file);
        const asset = await apiRequest<MediaAsset>("/workspaces/" + workspaceId + "/media", {
          method: "POST",
          body,
        });
        setAssets((current) => [asset, ...current]);
        uploaded += 1;
      }
      setNotice(uploaded + " file" + (uploaded === 1 ? "" : "s") + " uploaded successfully.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to upload media.");
      if (uploaded > 0) setNotice(uploaded + " file" + (uploaded === 1 ? "" : "s") + " uploaded before the error.");
    } finally {
      setUploading(false);
    }
  }

  async function deleteAsset(assetId: string) {
    if (!workspaceId) return;
    setDeletingId(assetId);
    setError("");
    try {
      await apiRequest<void>("/workspaces/" + workspaceId + "/media/" + assetId, { method: "DELETE" });
      setAssets((items) => items.filter((asset) => asset.id !== assetId));
      setNotice("Media file deleted.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to delete media.");
    } finally {
      setDeletingId("");
    }
  }

  const filteredAssets = assets.filter((asset) => {
    const matchesSearch = asset.original_filename.toLowerCase().includes(search.trim().toLowerCase());
    const matchesType = typeFilter === "all" || (typeFilter === "images" ? asset.content_type.startsWith("image/") : asset.content_type.startsWith("video/"));
    return matchesSearch && matchesType;
  });

  async function loadMore() {
    if (!workspaceId || loadingMore || !hasMore) return;
    setLoadingMore(true);
    try {
      const next = await apiRequest<MediaAsset[]>(`/workspaces/${workspaceId}/media?limit=100&offset=${assets.length}`);
      setAssets((current) => [...current, ...next]);
      setHasMore(next.length === 100);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load more media.");
    } finally {
      setLoadingMore(false);
    }
  }

  if (loading) return <main className="grid min-h-screen place-items-center text-sm text-slate-500">Loading media library…</main>;

  return (
    <main className="min-h-screen bg-[var(--background)] px-4 py-8 md:px-8">
      <div className="mx-auto max-w-5xl">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <Link href="/" className="text-sm font-medium text-violet-600 hover:text-violet-800">← Back to dashboard</Link>
            <p className="mt-5 text-xs font-bold uppercase tracking-[.18em] text-violet-600">Content studio</p>
            <h1 className="mt-2 text-3xl font-semibold tracking-tight">Media library</h1>
            <p className="mt-2 text-sm text-slate-500">Store and manage images and videos for your workspace.</p>
          </div>
          <label className="grid min-w-52 gap-2 text-xs font-semibold text-slate-600">
            Workspace
            <select aria-label="Select workspace" value={workspaceId} onChange={(event) => setWorkspaceId(event.target.value)} className="h-11 rounded-xl border border-slate-200 bg-white px-3 text-sm font-normal">
              {workspaces.map((workspace) => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}
            </select>
          </label>
        </header>

        {error && <p role="alert" className="mt-6 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</p>}
        {notice && <p role="status" className="mt-6 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{notice}</p>}

        <section className="mt-8 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div><h2 className="font-semibold">Upload media</h2><p className="mt-1 text-xs text-slate-500">JPG, PNG, GIF, WebP, MP4 and MOV · Images up to 20 MB · Videos up to 100 MB</p></div>
            <label className="inline-flex cursor-pointer items-center rounded-xl bg-violet-600 px-5 py-3 text-sm font-semibold text-white hover:bg-violet-700">
              {uploading ? "Uploading…" : "Choose files"}
              <input type="file" className="sr-only" accept=".jpg,.jpeg,.png,.gif,.webp,.mp4,.mov,image/jpeg,image/png,image/gif,image/webp,video/mp4,video/quicktime" multiple disabled={uploading || !workspaceId} onChange={uploadFiles} />
            </label>
          </div>
          <p className="mt-5 rounded-xl bg-violet-50 p-4 text-xs leading-5 text-violet-800">Files are checked by their actual file signatures, renamed to generated storage keys, and kept inside the selected workspace. Unsupported file types are rejected.</p>
        </section>

        <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-3"><div><h2 className="font-semibold">Your files</h2><p className="mt-1 text-xs text-slate-500">{assets.length}{hasMore ? "+" : ""} file{assets.length === 1 ? "" : "s"} loaded in this workspace</p></div><span className="text-xl text-violet-500">▧</span></div>
          <div className="mt-4 grid gap-3 sm:grid-cols-[1fr_180px]">
            <label className="grid gap-1.5 text-xs font-semibold text-slate-600">Search files
              <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search by filename…" className="h-10 rounded-lg border border-slate-200 px-3 text-sm font-normal outline-none focus:border-violet-400" />
            </label>
            <label className="grid gap-1.5 text-xs font-semibold text-slate-600">File type
              <select value={typeFilter} onChange={(event) => setTypeFilter(event.target.value)} className="h-10 rounded-lg border border-slate-200 bg-white px-3 text-sm font-normal">
                <option value="all">All files</option><option value="images">Images</option><option value="videos">Videos</option>
              </select>
            </label>
          </div>
          {filteredAssets.length === 0 ? (
            <div className="mt-5 rounded-xl border border-dashed border-slate-200 px-4 py-12 text-center"><p className="text-sm font-medium text-slate-600">Your media library is empty</p><p className="mt-2 text-xs text-slate-400">Upload an image or video to get started.</p></div>
          ) : (
            <div className="mt-5 divide-y divide-slate-100">
              {filteredAssets.map((asset) => (
                <article key={asset.id} className="flex flex-wrap items-center justify-between gap-4 py-4">
                  <div className="flex min-w-0 items-center gap-3">
                    <div className="grid size-14 shrink-0 place-items-center overflow-hidden rounded-xl bg-violet-50 text-lg text-violet-600">{asset.content_type.startsWith("image/") ? <img src={(process.env.NEXT_PUBLIC_API_URL || "http://localhost:8001") + asset.content_url} alt={asset.original_filename} className="h-full w-full object-cover" loading="lazy" /> : "▶"}</div>
                    <div className="min-w-0"><p className="truncate text-sm font-medium text-slate-800">{asset.original_filename}</p><p className="mt-1 text-xs text-slate-400">{asset.content_type} · {formatBytes(asset.size_bytes)}</p></div>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <a href={"http://localhost:8001" + asset.content_url} target="_blank" rel="noreferrer" className="rounded-lg bg-slate-100 px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-200">Open</a>
                    <button type="button" onClick={() => deleteAsset(asset.id)} disabled={deletingId === asset.id} className="rounded-lg border border-red-100 px-3 py-2 text-xs font-semibold text-red-600 hover:bg-red-50 disabled:opacity-50">{deletingId === asset.id ? "Deleting…" : "Delete"}</button>
                  </div>
                </article>
              ))}
            </div>
          )}
          {hasMore && <div className="mt-5 flex justify-center"><button type="button" onClick={() => void loadMore()} disabled={loadingMore} className="rounded-xl border border-slate-200 px-5 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">{loadingMore ? "Loading…" : "Load more files"}</button></div>}
        </section>
      </div>
    </main>
  );
}
