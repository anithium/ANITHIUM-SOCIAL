"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { Workspace } from "@/lib/api";

type PlatformDefinition = {
  key: string;
  name: string;
  status: "available" | "setup" | "planned";
  account_targets: string[];
  publishing_formats: string[];
  supports_scheduling: boolean;
  supports_analytics: boolean;
  supports_media: boolean;
  notes: string;
};

type ConnectedAccount = {
  id: string;
  workspace_id: string;
  platform: string;
  account_name: string;
  status: string;
  token_expires_at: string | null;
  token_data_access_expires_at: string | null;
  token_type: string | null;
  last_token_checked_at: string | null;
  scopes: string[];
  created_at: string;
};

export default function AccountsPage() {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [workspaceId, setWorkspaceId] = useState("");
  const [accounts, setAccounts] = useState<ConnectedAccount[]>([]);
  const [platforms, setPlatforms] = useState<PlatformDefinition[]>([]);
  const [loading, setLoading] = useState(true);
  const [connecting, setConnecting] = useState(false);
  const [disconnecting, setDisconnecting] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    let active = true;
    apiRequest<PlatformDefinition[]>("/platforms")
      .then((items) => { if (active) setPlatforms(items); })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : "Unable to load platform availability.");
      });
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
    apiRequest<ConnectedAccount[]>("/workspaces/" + workspaceId + "/social-accounts")
      .then((items) => { if (active) setAccounts(items); })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : "Unable to load connected accounts.");
      });
    return () => { active = false; };
  }, [workspaceId]);

  async function connectPlatform(platform: "instagram" | "facebook" | "linkedin" | "x") {
    if (!workspaceId) return;
    setConnecting(true);
    setError("");
    setNotice("");
    try {
      const result = await apiRequest<{ authorization_url: string }>(
        "/integrations/" + platform + "/connect?workspace_id=" + encodeURIComponent(workspaceId),
      );
      window.location.assign(result.authorization_url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to start platform authorization.");
      setConnecting(false);
    }
  }

  async function connectInstagram() {
    return connectPlatform("instagram");
  }

  async function connectFacebook() {
    return connectPlatform("facebook");
  }

  async function connectLinkedIn() {
    return connectPlatform("linkedin");
  }

  async function connectX() {
    return connectPlatform("x");
  }

  async function disconnectAccount(account: ConnectedAccount) {
    if (!workspaceId || !window.confirm(
      "Disconnect " + account.account_name + "? The saved credential will be cleared. Publishing history will remain.",
    )) return;

    setDisconnecting(account.id);
    setError("");
    setNotice("");
    try {
      await apiRequest<void>(
        "/workspaces/" + workspaceId + "/social-accounts/" + account.id,
        { method: "DELETE" },
      );
      setAccounts((current) => current.map((item) =>
        item.id === account.id
          ? { ...item, status: "disconnected", token_expires_at: null, token_data_access_expires_at: null, token_type: null, last_token_checked_at: null }
          : item,
      ));
      setNotice(account.account_name + " has been disconnected. Publishing history was preserved.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to disconnect this account.");
    } finally {
      setDisconnecting("");
    }
  }

  if (loading) return <main className="grid min-h-screen place-items-center text-sm text-slate-500">Loading connected accounts…</main>;

  return (
    <main className="min-h-screen bg-[var(--background)] px-4 py-8 md:px-8">
      <div className="mx-auto max-w-5xl">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <Link href="/" className="text-sm font-medium text-violet-600 hover:text-violet-800">← Back to dashboard</Link>
            <p className="mt-5 text-xs font-bold uppercase tracking-[.18em] text-violet-600">Publishing setup</p>
            <h1 className="mt-2 text-3xl font-semibold tracking-tight">Social accounts</h1>
            <p className="mt-2 text-sm text-slate-500">Connect professional accounts to prepare platform-specific publishing.</p>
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
          <div>
            <h2 className="font-semibold">Connect a platform</h2>
            <p className="mt-1 text-sm text-slate-500">Platform availability is explicit: only integrations that are implemented and verified can be connected.</p>
          </div>
          <div className="mt-5 grid gap-3 sm:grid-cols-2">
            {platforms.map((platform) => (
              <article key={platform.key} className="flex flex-col justify-between rounded-xl border border-slate-200 p-4">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="font-semibold text-slate-900">{platform.name}</h3>
                  <span className={platform.status === "available" ? "rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700" : "rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-semibold text-slate-500"}>
                    {platform.status === "available" ? "Available" : platform.status === "setup" ? (platform.key === "x" ? "Connection beta" : "Publishing beta") : "Coming soon"}
                  </span>
                </div>
                <p className="mt-2 min-h-10 text-xs leading-5 text-slate-500">{platform.notes}</p>
                <p className="mt-3 text-[11px] text-slate-400">Targets: {platform.account_targets.join(", ")} · Formats: {platform.publishing_formats.join(", ")}</p>
                {platform.key === "instagram" && platform.status === "available" ? (
                  <button type="button" onClick={connectInstagram} disabled={!workspaceId || connecting} className="mt-4 rounded-xl bg-gradient-to-r from-fuchsia-600 to-orange-500 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50">
                    {connecting ? "Redirecting…" : "Connect Instagram"}
                  </button>
                ) : platform.key === "facebook" && platform.status === "setup" ? (
                  <button type="button" onClick={connectFacebook} disabled={!workspaceId || connecting} className="mt-4 rounded-xl bg-[#1877F2] px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50">
                    {connecting ? "Redirecting…" : "Connect Facebook Page"}
                  </button>
                ) : platform.key === "linkedin" && platform.status === "setup" ? (
                  <button type="button" onClick={connectLinkedIn} disabled={!workspaceId || connecting} className="mt-4 rounded-xl bg-[#0A66C2] px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50">
                    {connecting ? "Redirecting…" : "Connect LinkedIn"}
                  </button>
                ) : platform.key === "x" && platform.status === "setup" ? (
                  <button type="button" onClick={connectX} disabled={!workspaceId || connecting} className="mt-4 rounded-xl bg-black px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50">
                    {connecting ? "Redirecting…" : "Connect X"}
                  </button>
                ) : (
                  <button type="button" disabled className="mt-4 cursor-not-allowed rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 text-sm font-semibold text-slate-400">
                    Coming soon
                  </button>
                )}
              </article>
            ))}
          </div>
          <p className="mt-5 rounded-xl bg-violet-50 p-4 text-xs leading-5 text-violet-800">
            Instagram professional accounts are required for API publishing. Your Meta Unified Login configuration must include instagram_basic, instagram_content_publish and instagram_manage_insights. Grant insights access during authorization; reconnect existing accounts after updating the configuration.
          </p>
        </section>

        <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex items-center justify-between gap-3">
            <div><h2 className="font-semibold">Connected accounts</h2><p className="mt-1 text-xs text-slate-500">{accounts.length} account{accounts.length === 1 ? "" : "s"} in this workspace</p></div>
            <span className="text-xl text-violet-500">◎</span>
          </div>
          {accounts.length === 0 ? (
            <div className="mt-5 rounded-xl border border-dashed border-slate-200 px-4 py-12 text-center">
              <p className="text-sm font-medium text-slate-600">No social accounts connected</p>
              <p className="mt-2 text-xs text-slate-400">Connect Instagram to get started.</p>
            </div>
          ) : (
            <div className="mt-4 divide-y divide-slate-100">
              {accounts.map((account) => (
                <article key={account.id} className="flex flex-wrap items-center justify-between gap-3 py-4">
                  <div>
                    <p className="text-sm font-semibold text-slate-800">{account.account_name}</p>
                    <p className="mt-1 text-xs capitalize text-slate-500">{account.platform} · {account.status.replaceAll("_", " ")}</p>
                    {account.token_expires_at && account.status === "active" && <p className="mt-1 text-[11px] text-slate-400">Token expires: {new Date(account.token_expires_at).toLocaleDateString()}</p>}
                    {account.last_token_checked_at && <p className="mt-1 text-[11px] text-slate-400">Last checked: {new Date(account.last_token_checked_at).toLocaleString()}</p>}
                  </div>
                  <div className="flex items-center gap-3">
                    <span className={account.status === "active" ? "rounded-full bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-700" : "rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-600"}>
                      {account.status === "active" ? "Connected" : account.status === "reauth_required" ? "Reconnect required" : "Disconnected"}
                    </span>
                    {account.status === "active" && (
                      <button
                        type="button"
                        onClick={() => disconnectAccount(account)}
                        disabled={disconnecting === account.id}
                        className="rounded-lg border border-red-200 px-3 py-2 text-xs font-semibold text-red-700 transition hover:bg-red-50 disabled:opacity-50"
                      >
                        {disconnecting === account.id ? "Disconnecting…" : "Disconnect"}
                      </button>
                    )}
                    {account.status !== "active" && (
                      <button
                        type="button"
                        onClick={() => account.platform === "facebook" ? connectFacebook() : account.platform === "linkedin" ? connectLinkedIn() : account.platform === "x" ? connectX() : connectInstagram()}
                        disabled={connecting}
                        className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                      >
                        Reconnect
                      </button>
                    )}
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>
      </div>
    </main>
  );
}
