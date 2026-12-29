"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { apiRequest } from "@/lib/api";
import type { MediaAsset, Post, PostMedia, Workspace } from "@/lib/api";

type SocialAccount = { id: string; platform: string; account_name: string; status: string };
type PostVariant = { id: string; social_account_id: string; platform: string; caption?: string };

function platformLabel(platform: string): string {
  return ({ instagram: "Instagram", facebook: "Facebook Page", linkedin: "LinkedIn", x: "X" } as Record<string, string>)[platform] || platform;
}

function isMediaAllowedForPlatform(platform: string, asset: MediaAsset): boolean {
  if (platform === "instagram") return asset.content_type === "image/jpeg" || asset.content_type === "video/mp4";
  if (platform === "facebook") return asset.content_type === "image/jpeg" || asset.content_type === "image/png" || asset.content_type === "video/mp4";
  if (platform === "linkedin") {
    if (asset.content_type === "image/jpeg" || asset.content_type === "image/png" || asset.content_type === "image/gif") {
      return asset.size_bytes <= 20 * 1024 * 1024;
    }
    return asset.content_type === "video/mp4" && asset.size_bytes >= 75 * 1024 && asset.size_bytes <= 500 * 1024 * 1024;
  }
  if (platform === "x") {
    if (asset.content_type === "video/mp4") return asset.size_bytes <= 512 * 1024 * 1024;
    if (asset.content_type === "image/gif") return asset.size_bytes <= 5 * 1024 * 1024;
    return ["image/jpeg", "image/png", "image/webp"].includes(asset.content_type) && asset.size_bytes <= 5 * 1024 * 1024;
  }
  return false;
}

function maxMediaCount(platform: string): number {
  return platform === "x" ? 4 : 1;
}

function platformMediaHint(platform: string): string {
  return ({
    instagram: "Instagram supports one JPEG image or one MP4 Reel. Public HTTPS media delivery must be configured.",
    facebook: "Facebook Pages support text, one JPEG/PNG image, or one MP4 video.",
    linkedin: "LinkedIn supports text, one JPEG/PNG/GIF image, or one MP4 video.",
    x: "X supports text, up to four JPEG/PNG/WebP images, one GIF, or one MP4 video. Publishing must be enabled and API credits configured.",
  } as Record<string, string>)[platform] || "Media support depends on the selected platform.";
}

export default function CreatePostPage() {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [workspaceId, setWorkspaceId] = useState("");
  const [posts, setPosts] = useState<Post[]>([]);
  const [media, setMedia] = useState<MediaAsset[]>([]);
  const [socialAccounts, setSocialAccounts] = useState<SocialAccount[]>([]);
  const [selectedAccountId, setSelectedAccountId] = useState("");
  const [scheduledAt, setScheduledAt] = useState("");
  const [selectedMediaIds, setSelectedMediaIds] = useState<string[]>([]);
  const [caption, setCaption] = useState("");
  const [editingPostId, setEditingPostId] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const selectedPlatform = socialAccounts.find((account) => account.id === selectedAccountId)?.platform || "instagram";
  const maxCaptionLength = selectedPlatform === "instagram" ? 2200 : selectedPlatform === "linkedin" ? 3000 : selectedPlatform === "x" ? 280 : 20000;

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
    Promise.all([
      apiRequest<Post[]>(`/workspaces/${workspaceId}/posts?limit=50`),
      apiRequest<MediaAsset[]>(`/workspaces/${workspaceId}/media?limit=100`),
      apiRequest<SocialAccount[]>(`/workspaces/${workspaceId}/social-accounts`),
    ]).then(([items, assets, accounts]) => {
      if (!active) return;
      setPosts(items);
      setMedia(assets);
      const activeAccounts = accounts.filter((account) => ["instagram", "facebook", "linkedin", "x"].includes(account.platform) && account.status === "active");
      setSocialAccounts(activeAccounts);
      setSelectedAccountId((current) => activeAccounts.some((account) => account.id === current) ? current : activeAccounts[0]?.id || "");
    }).catch((err: unknown) => {
      if (active) setError(err instanceof Error ? err.message : "Unable to load drafts and media.");
    });
    return () => { active = false; };
  }, [workspaceId]);

  async function ensureSingleTargetVariant(postId: string, accountId: string, variantCaption: string) {
    const variants = await apiRequest<PostVariant[]>(`/workspaces/${workspaceId}/posts/${postId}/variants`);
    const selected = variants.find((variant) => variant.social_account_id === accountId);
    for (const variant of variants) {
      if (variant.social_account_id !== accountId) {
        await apiRequest<void>(`/workspaces/${workspaceId}/posts/${postId}/variants/${variant.id}`, { method: "DELETE" });
      }
    }
    if (!accountId) return;
    if (selected) {
      await apiRequest<PostVariant>(`/workspaces/${workspaceId}/posts/${postId}/variants/${selected.id}`, {
        method: "PATCH",
        body: JSON.stringify({ caption: variantCaption }),
      });
    } else {
      await apiRequest<PostVariant>(`/workspaces/${workspaceId}/posts/${postId}/variants`, {
        method: "POST",
        body: JSON.stringify({ social_account_id: accountId, caption: variantCaption }),
      });
    }
  }

  async function saveDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspaceId) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
      let saved: Post;
      if (editingPostId) {
        saved = await apiRequest<Post>(`/workspaces/${workspaceId}/posts/${editingPostId}`, {
          method: "PATCH",
          body: JSON.stringify({ caption }),
        });
        setPosts((items) => items.map((post) => post.id === saved.id ? saved : post));
      } else {
        saved = await apiRequest<Post>(`/workspaces/${workspaceId}/posts`, {
          method: "POST",
          body: JSON.stringify({ caption, timezone }),
        });
        setPosts((items) => [saved, ...items]);
      }
      const current = await apiRequest<PostMedia[]>(`/workspaces/${workspaceId}/posts/${saved.id}/media`);
      const currentIds = new Set(current.map((item) => item.media_asset_id));
      const selectedIds = new Set(selectedMediaIds);
      for (const attachment of current) {
        if (!selectedIds.has(attachment.media_asset_id)) {
          await apiRequest<void>(`/workspaces/${workspaceId}/posts/${saved.id}/media/${attachment.media_asset_id}`, { method: "DELETE" });
        }
      }
      for (const assetId of selectedMediaIds) {
        if (!currentIds.has(assetId)) {
          await apiRequest<PostMedia>(`/workspaces/${workspaceId}/posts/${saved.id}/media`, {
            method: "POST",
            body: JSON.stringify({ media_asset_id: assetId }),
          });
        }
      }
      await ensureSingleTargetVariant(saved.id, selectedAccountId, caption);
      setNotice(editingPostId ? "Draft, attachments and account target updated." : "Draft, attachments and account target saved.");
      setCaption("");
      setSelectedMediaIds([]);
      setEditingPostId("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to save this draft.");
    } finally {
      setSaving(false);
    }
  }


  async function reviewPost(post: Post, decision: "submit-for-approval" | "approve" | "reject") {
    if (!workspaceId) return;
    setDeletingId(post.id);
    setError("");
    setNotice("");
    try {
      await apiRequest(`/workspaces/${workspaceId}/posts/${post.id}/${decision}`, {
        method: "POST",
        body: JSON.stringify({ comment: "" }),
      });
      const approval_status = decision === "submit-for-approval" ? "pending" : decision === "approve" ? "approved" : "rejected";
      setPosts((items) => items.map((item) => item.id === post.id ? { ...item, approval_status } : item));
      setNotice(decision === "submit-for-approval" ? "Post submitted for approval." : decision === "approve" ? "Post approved." : "Post rejected.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to update post approval.");
    } finally {
      setDeletingId("");
    }
  }

  async function publishDraft(post: Post) {
    if (!workspaceId || !selectedAccountId) {
      setError("Connect and select a supported social account first.");
      return;
    }
    setError("");
    setNotice("");
    setDeletingId(post.id);
    try {
      await ensureSingleTargetVariant(post.id, selectedAccountId, post.caption);
      const result = await apiRequest<{ status: string; provider_post_id: string }>(
        `/workspaces/${workspaceId}/posts/${post.id}/publish`,
        { method: "POST" },
      );
      setPosts((items) => items.map((item) => item.id === post.id ? { ...item, status: "published" } : item));
      setNotice(`Published successfully to ${platformLabel(socialAccounts.find((account) => account.id === selectedAccountId)?.platform || "social account")}. Provider post ID: ${result.provider_post_id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to publish this post.");
    } finally {
      setDeletingId("");
    }
  }

  async function scheduleDraft(post: Post) {
    if (!workspaceId || !selectedAccountId || !scheduledAt) {
      setError("Select a social account and a future publishing time.");
      return;
    }
    const date = new Date(scheduledAt);
    if (Number.isNaN(date.getTime()) || date.getTime() <= Date.now()) {
      setError("Choose a future date and time.");
      return;
    }
    setDeletingId(post.id);
    setError("");
    setNotice("");
    try {
      const variants = await apiRequest<PostVariant[]>(`/workspaces/${workspaceId}/posts/${post.id}/variants`);
      if (!variants.some((variant) => variant.social_account_id === selectedAccountId)) {
        await apiRequest<PostVariant>(`/workspaces/${workspaceId}/posts/${post.id}/variants`, {
          method: "POST",
          body: JSON.stringify({ social_account_id: selectedAccountId, caption: post.caption }),
        });
      }
      const result = await apiRequest<{ status: string; scheduled_at: string }>(
        `/workspaces/${workspaceId}/posts/${post.id}/schedule`,
        { method: "POST", body: JSON.stringify({ scheduled_at: date.toISOString() }) },
      );
      setPosts((items) => items.map((item) => item.id === post.id ? { ...item, status: "scheduled", scheduled_at: result.scheduled_at } : item));
      setNotice(`Post scheduled for ${new Date(result.scheduled_at).toLocaleString()}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to schedule this post.");
    } finally {
      setDeletingId("");
    }
  }

  async function cancelSchedule(post: Post) {
    if (!workspaceId) return;
    setDeletingId(post.id);
    setError("");
    setNotice("");
    try {
      await apiRequest(`/workspaces/${workspaceId}/posts/${post.id}/schedule`, { method: "DELETE" });
      setPosts((items) => items.map((item) => item.id === post.id ? { ...item, status: "draft", scheduled_at: null } : item));
      setNotice("Scheduled post cancelled and returned to drafts.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to cancel this schedule.");
    } finally {
      setDeletingId("");
    }
  }

  function editDraft(post: Post) {
    setEditingPostId(post.id);
    setCaption(post.caption);
    setSelectedMediaIds([]);
    void apiRequest<PostMedia[]>(`/workspaces/${workspaceId}/posts/${post.id}/media`)
      .then((items) => setSelectedMediaIds(items.map((item) => item.media_asset_id)))
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Unable to load post attachments."));
    setNotice("");
    setError("");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  async function deleteDraft(postId: string) {
    if (!workspaceId) return;
    setDeletingId(postId);
    setError("");
    try {
      await apiRequest<void>(`/workspaces/${workspaceId}/posts/${postId}`, { method: "DELETE" });
      setPosts((items) => items.filter((post) => post.id !== postId));
      if (editingPostId === postId) {
        setEditingPostId("");
        setCaption("");
        setSelectedMediaIds([]);
      }
      setNotice("Draft deleted.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to delete this draft.");
    } finally {
      setDeletingId("");
    }
  }

  if (loading) {
    return <main className="grid min-h-screen place-items-center text-sm text-slate-500">Loading composer…</main>;
  }

  return (
    <main className="min-h-screen bg-[var(--background)] px-4 py-8 md:px-8">
      <div className="mx-auto max-w-5xl">
        <header className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <Link href="/" className="text-sm font-medium text-violet-600 hover:text-violet-800">← Back to dashboard</Link>
            <p className="mt-5 text-xs font-bold uppercase tracking-[.18em] text-violet-600">Content studio</p>
            <h1 className="mt-2 text-3xl font-semibold tracking-tight">Create a post</h1>
            <p className="mt-2 text-sm text-slate-500">Write and save content as a workspace draft.</p>
          </div>
          <label className="grid min-w-52 gap-2 text-xs font-semibold text-slate-600">
            Workspace
            <select
              aria-label="Select workspace"
              value={workspaceId}
              onChange={(event) => { setWorkspaceId(event.target.value); setEditingPostId(""); setCaption(""); setSelectedMediaIds([]); }}
              className="h-11 rounded-xl border border-slate-200 bg-white px-3 text-sm font-normal"
            >
              {workspaces.map((workspace) => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}
            </select>
          </label>
        </header>

        {error && <p className="mt-6 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700" role="alert">{error}</p>}
        {notice && <p className="mt-6 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700" role="status">{notice}</p>}

        <div className="mt-8 grid gap-6 lg:grid-cols-[1.35fr_.85fr]">
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm md:p-7">
            <div className="flex items-center justify-between gap-3">
              <h2 className="font-semibold">{editingPostId ? "Edit draft" : "Post content"}</h2>
              <span className="rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-500">Draft</span>
            </div>
            <form onSubmit={saveDraft} className="mt-5">
              <label htmlFor="post-caption" className="text-sm font-medium text-slate-700">Caption</label>
              <textarea
                id="post-caption"
                value={caption}
                onChange={(event) => setCaption(event.target.value)}
                maxLength={maxCaptionLength}
                rows={12}
                placeholder="What would you like to share with your audience?"
                className="mt-3 min-h-64 w-full resize-y rounded-xl border border-slate-200 bg-white p-4 text-sm leading-7 outline-none transition focus:border-violet-400 focus:ring-4 focus:ring-violet-100"
              />
              <section className="mt-5 rounded-xl border border-slate-200 p-4">
                <div className="mb-3 flex items-center justify-between gap-3">
                  <label htmlFor="publish-account" className="text-sm font-semibold text-slate-700">Publish to a social account</label>
                  <span className="text-xs tabular-nums text-slate-400">{caption.length.toLocaleString()} / {maxCaptionLength.toLocaleString()}</span>
                </div>
                <label htmlFor="publish-account" className="sr-only">Choose a social account</label>
                <select id="publish-account" value={selectedAccountId} onChange={(event) => {
                  const nextAccountId = event.target.value;
                  const nextPlatform = socialAccounts.find((account) => account.id === nextAccountId)?.platform || "instagram";
                  setSelectedAccountId(nextAccountId);
                  setSelectedMediaIds((ids) => ids.filter((id) => {
                    const asset = media.find((item) => item.id === id);
                    return asset && isMediaAllowedForPlatform(nextPlatform, asset);
                  }).slice(0, maxMediaCount(nextPlatform)));
                }} disabled={socialAccounts.length === 0} className="mt-2 h-11 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm">
                  {socialAccounts.length === 0 ? <option value="">No active social account connected</option> : socialAccounts.map((account) => <option key={account.id} value={account.id}>{platformLabel(account.platform)} · {account.account_name}</option>)}
                </select>
                <p className="mt-2 text-xs text-slate-500">Select one connected account. Each post currently targets one platform at a time.</p>
              </section>
              <section className="mt-5 rounded-xl border border-slate-200 p-4">
                <div className="flex items-center justify-between gap-3">
                  <div><h3 className="text-sm font-semibold text-slate-700">Media attachments</h3><p className="mt-1 text-xs text-slate-400">Select files from this workspace media library.</p></div>
                  <Link href="/media" className="text-xs font-semibold text-violet-600 hover:text-violet-800">Open library</Link>
                </div>
                {media.length === 0 ? (
                  <p className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-500">No media files yet. Upload images or videos in the media library first.</p>
                ) : (
                  <div className="mt-3 grid gap-2 sm:grid-cols-2">
                    {media.map((asset) => {
                      const selected = selectedMediaIds.includes(asset.id);
                      return <label key={asset.id} className={`flex cursor-pointer items-center gap-3 rounded-lg border p-3 transition ${selected ? "border-violet-400 bg-violet-50" : "border-slate-100 hover:border-slate-300"}`}>
                        <input
                          type="checkbox"
                          checked={selected}
                          disabled={!isMediaAllowedForPlatform(selectedPlatform, asset) || (!selected && selectedMediaIds.length >= maxMediaCount(selectedPlatform)) || (selectedPlatform === "x" && !selected && selectedMediaIds.some((id) => {
                            const chosen = media.find((item) => item.id === id);
                            return Boolean(chosen && (chosen.content_type === "video/mp4" || chosen.content_type === "image/gif" || asset.content_type === "video/mp4" || asset.content_type === "image/gif"));
                          }))}
                          onChange={(event) => setSelectedMediaIds((ids) => event.target.checked ? [...ids, asset.id] : ids.filter((id) => id !== asset.id))}
                        />
                        <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-white text-violet-600">{asset.content_type.startsWith("video/") ? "▶" : "▧"}</span>
                        <span className="min-w-0"><span className="block truncate text-xs font-semibold text-slate-700">{asset.original_filename}</span><span className="mt-1 block text-[10px] text-slate-400">{(asset.size_bytes / (1024 * 1024)).toFixed(1)} MB</span></span>
                      </label>;
                    })}
                  </div>
                )}
                <p className="mt-3 text-xs text-slate-400">{selectedMediaIds.length} file{selectedMediaIds.length === 1 ? "" : "s"} selected · Up to {maxMediaCount(selectedPlatform)} for {platformLabel(selectedPlatform)}</p>
              </section>
              <div className="mt-2 flex items-center justify-between text-xs text-slate-400">
                <span>Up to {maxCaptionLength.toLocaleString()} characters</span>
                <span>{Math.max(0, maxCaptionLength - caption.length).toLocaleString()} remaining</span>
              </div>
              <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
                <div className={`h-full rounded-full ${caption.length > maxCaptionLength * 0.95 ? "bg-amber-500" : "bg-violet-500"}`} style={{ width: `${Math.min(100, caption.length / maxCaptionLength * 100)}%` }} />
              </div>
              <section className="mt-5 rounded-xl border border-slate-200 p-4">
                <label htmlFor="schedule-at" className="text-sm font-semibold text-slate-700">Schedule publishing</label>
                <input id="schedule-at" type="datetime-local" value={scheduledAt} onChange={(event) => setScheduledAt(event.target.value)} className="mt-2 h-11 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm" />
                <p className="mt-2 text-xs text-slate-500">Time is interpreted in your device timezone and stored in UTC.</p>
              </section>
              <div className="mt-6 flex flex-wrap gap-3">
                <button type="submit" disabled={saving || !workspaceId} className="rounded-xl bg-violet-600 px-5 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-violet-700 disabled:cursor-not-allowed disabled:opacity-50">
                  {saving ? "Saving…" : editingPostId ? "Update draft" : "Save draft"}
                </button>
                {editingPostId && <button type="button" onClick={() => { setEditingPostId(""); setCaption(""); setSelectedMediaIds([]); }} className="rounded-xl border border-slate-200 px-5 py-3 text-sm font-semibold text-slate-600 hover:bg-slate-50">Cancel edit</button>}
              </div>
            </form>
            <p className="mt-6 rounded-xl bg-violet-50 p-4 text-xs leading-5 text-violet-800">
              {platformMediaHint(selectedPlatform)} Schedule times use your device timezone.
            </p>
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm md:p-6">
            <div className="flex items-center justify-between gap-3">
              <div><h2 className="font-semibold">Live preview</h2><p className="mt-1 text-xs text-slate-500">A quick read-through of your caption before publishing.</p></div>
              <span className="rounded-full bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-700">Preview</span>
            </div>
            <div className="mt-5 overflow-hidden rounded-xl border border-slate-200 bg-white">
              <div className="flex items-center gap-3 border-b border-slate-100 p-3">
                <span className="grid size-9 place-items-center rounded-full bg-violet-100 text-xs font-bold text-violet-700">{(socialAccounts.find((account) => account.id === selectedAccountId)?.platform || "IG").slice(0, 2).toUpperCase()}</span>
                <div className="min-w-0"><p className="truncate text-xs font-semibold text-slate-800">{socialAccounts.find((account) => account.id === selectedAccountId) ? `${platformLabel(socialAccounts.find((account) => account.id === selectedAccountId)!.platform)} · ${socialAccounts.find((account) => account.id === selectedAccountId)!.account_name}` : "Select an account"}</p><p className="text-[10px] text-slate-400">Post preview</p></div>
              </div>
              <div className="min-h-36 whitespace-pre-wrap break-words p-4 text-sm leading-6 text-slate-700">{caption || <span className="text-slate-400">Your caption will appear here as you write…</span>}</div>
              <div className="border-t border-slate-100 px-4 py-3 text-[11px] text-slate-400">{selectedMediaIds.length} media attachment{selectedMediaIds.length === 1 ? "" : "s"} selected</div>
            </div>
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm md:p-6">
            <div className="flex items-center justify-between gap-3">
              <div><h2 className="font-semibold">Recent drafts</h2><p className="mt-1 text-xs text-slate-500">{posts.length} saved in this workspace</p></div>
              <span className="text-xl text-violet-500">▤</span>
            </div>
            <div className="mt-5 space-y-3">
              {posts.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-200 px-4 py-10 text-center">
                  <p className="text-sm font-medium text-slate-600">No drafts yet</p>
                  <p className="mt-2 text-xs text-slate-400">Your saved posts will appear here.</p>
                </div>
              ) : posts.map((post) => (
                <article key={post.id} className="rounded-xl border border-slate-100 p-4">
                  <p className="line-clamp-3 whitespace-pre-wrap break-words text-sm leading-6 text-slate-700">{post.caption || "Untitled draft"}</p>
                  <p className="mt-3 text-[11px] text-slate-400">Updated {new Date(post.updated_at).toLocaleString()} · Status: {post.status} · Approval: {post.approval_status || "not_required"}</p>{post.review_comment && <p className="mt-2 rounded-lg bg-rose-50 p-2 text-xs text-rose-700">Review note: {post.review_comment}</p>}
                  <div className="mt-3 flex flex-wrap gap-2">
                    <button type="button" onClick={() => editDraft(post)} className="rounded-lg bg-slate-100 px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-200">Edit</button>
                    {post.status === "draft" && post.approval_status !== "pending" && post.approval_status !== "approved" && <button type="button" onClick={() => reviewPost(post, "submit-for-approval")} disabled={deletingId === post.id} className="rounded-lg border border-indigo-200 px-3 py-2 text-xs font-semibold text-indigo-700 hover:bg-indigo-50 disabled:opacity-50">Submit for approval</button>}{post.status === "draft" && post.approval_status === "pending" && <><button type="button" onClick={() => reviewPost(post, "approve")} disabled={deletingId === post.id} className="rounded-lg border border-emerald-200 px-3 py-2 text-xs font-semibold text-emerald-700 hover:bg-emerald-50 disabled:opacity-50">Approve</button><button type="button" onClick={() => reviewPost(post, "reject")} disabled={deletingId === post.id} className="rounded-lg border border-rose-200 px-3 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50">Reject</button></>}{(post.status === "draft" || post.status === "failed") && post.approval_status !== "pending" && post.approval_status !== "rejected" && <>
                      <button type="button" onClick={() => publishDraft(post)} disabled={deletingId === post.id || !selectedAccountId} className="rounded-lg bg-violet-600 px-3 py-2 text-xs font-semibold text-white hover:bg-violet-700 disabled:opacity-50">{deletingId === post.id ? "Working…" : "Publish now"}</button>
                      <button type="button" onClick={() => scheduleDraft(post)} disabled={deletingId === post.id || !selectedAccountId || !scheduledAt} className="rounded-lg border border-violet-200 px-3 py-2 text-xs font-semibold text-violet-700 hover:bg-violet-50 disabled:opacity-50">Schedule</button>
                    </>}
                    {post.status === "scheduled" && <button type="button" onClick={() => cancelSchedule(post)} disabled={deletingId === post.id} className="rounded-lg border border-amber-200 px-3 py-2 text-xs font-semibold text-amber-700 hover:bg-amber-50 disabled:opacity-50">Cancel schedule</button>}
                    <button type="button" onClick={() => deleteDraft(post.id)} disabled={deletingId === post.id || post.status !== "draft"} className="rounded-lg border border-red-100 px-3 py-2 text-xs font-semibold text-red-600 hover:bg-red-50 disabled:opacity-50">{deletingId === post.id ? "Working…" : "Delete"}</button>
                  </div>
                </article>
              ))}
            </div>
          </section>
        </div>
      </div>
    </main>
  );
}
