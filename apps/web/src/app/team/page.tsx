"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { apiRequest, type Workspace } from "@/lib/api";

type Member = { id: string; user_id: string; email: string; full_name: string; role: string };
type Invitation = { id: string; email: string; role: string; expires_at: string; accepted_at: string | null; revoked_at: string | null; status: "pending" | "accepted" | "revoked" | "expired" };


export default function TeamPage() {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [currentUserId, setCurrentUserId] = useState("");
  const [workspaceId, setWorkspaceId] = useState("");
  const [members, setMembers] = useState<Member[]>([]);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("editor");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [approvalRequired, setApprovalRequired] = useState(false);
  const [approvalSettingsBusy, setApprovalSettingsBusy] = useState(false);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState("editor");
  const [invitations, setInvitations] = useState<Invitation[]>([]);
  const [invitationsWorkspaceId, setInvitationsWorkspaceId] = useState("");
  const [inviteLinkWorkspaceId, setInviteLinkWorkspaceId] = useState("");
  const [inviteBusy, setInviteBusy] = useState(false);
  const [inviteLink, setInviteLink] = useState("");
  const isOwner = workspaces.find((workspace) => workspace.id === workspaceId)?.owner_id === currentUserId;

  const loadMembers = useCallback(async (id: string) => {
    if (!id) return;
    const data = await apiRequest<Member[]>(`/workspaces/${id}/members`);
    setMembers(data);
  }, []);

  useEffect(() => {
    let active = true;
    Promise.all([apiRequest<Workspace[]>("/workspaces"), apiRequest<{ id: string }>("/auth/me")]).then(([data, currentUser]) => {
      if (!active) return;
      setWorkspaces(data);
      setCurrentUserId(currentUser.id);
      setWorkspaceId(data[0]?.id || "");
    }).catch((err) => {
      if (active) setError(err instanceof Error ? err.message : "Unable to load workspaces.");
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    if (workspaceId) {
      apiRequest<{ require_post_approval: boolean }>(`/workspaces/${workspaceId}`).then((data) => {
        if (active) setApprovalRequired(data.require_post_approval);
      }).catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Unable to load workspace settings.");
      });
      apiRequest<Member[]>(`/workspaces/${workspaceId}/members`).then((data) => {
        if (active) setMembers(data);
      }).catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Unable to load team members.");
      });
    }
    return () => { active = false; };
  }, [workspaceId]);


  useEffect(() => {
    let active = true;
    if (workspaceId && isOwner) {
      apiRequest<Invitation[]>("/workspaces/" + workspaceId + "/invitations").then((data) => {
        if (active) {
          setInvitations(data);
          setInvitationsWorkspaceId(workspaceId);
        }
      }).catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Unable to load invitations.");
      });
    }
    return () => { active = false; };
  }, [workspaceId, isOwner]);

  async function updateApprovalRequirement(enabled: boolean) {
    if (!workspaceId) return;
    setApprovalSettingsBusy(true); setError(""); setNotice("");
    try {
      const result = await apiRequest<{ workspace_id: string; require_post_approval: boolean }>(`/workspaces/${workspaceId}/approval-settings`, {
        method: "PATCH", body: JSON.stringify({ require_post_approval: enabled }),
      });
      setApprovalRequired(result.require_post_approval);
      setNotice(result.require_post_approval ? "Mandatory post approval enabled." : "Mandatory post approval disabled.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to update approval settings.");
    } finally { setApprovalSettingsBusy(false); }
  }

  async function addMember(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspaceId) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await apiRequest(`/workspaces/${workspaceId}/members`, {
        method: "POST", body: JSON.stringify({ email: email.trim().toLowerCase(), role }),
      });
      await loadMembers(workspaceId);
      setEmail("");
      setNotice("Team member added successfully.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to add team member.");
    } finally { setBusy(false); }
  }

  async function createInvitation(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspaceId) return;
    setInviteBusy(true); setError(""); setNotice(""); setInviteLink("");
    try {
      const result = await apiRequest<{ id: string; token: string; expires_at: string }>(`/workspaces/${workspaceId}/invitations`, {
        method: "POST",
        body: JSON.stringify({ email: inviteEmail.trim().toLowerCase(), role: inviteRole, expires_in_days: 7 }),
      });
      const link = `${window.location.origin}/invitations/accept?token=${encodeURIComponent(result.token)}`;
      setInviteLink(link);
      setInviteLinkWorkspaceId(workspaceId);
      setInvitations((items) => [{ id: result.id, email: inviteEmail.trim().toLowerCase(), role: inviteRole, expires_at: result.expires_at, accepted_at: null, revoked_at: null, status: "pending" }, ...(invitationsWorkspaceId === workspaceId ? items : [])]);
      setInvitationsWorkspaceId(workspaceId);
      setInviteEmail("");
      setNotice("Invitation created. Copy and share the secure link with the invitee.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to create invitation.");
    } finally { setInviteBusy(false); }
  }

  async function copyInvitationLink() {
    if (!inviteLink) return;
    try {
      await navigator.clipboard.writeText(inviteLink);
      setNotice("Invitation link copied.");
    } catch {
      setError("Clipboard access was blocked. Select and copy the invitation link manually.");
    }
  }

  async function revokeInvitation(invitation: Invitation) {
    if (!workspaceId || !window.confirm(`Revoke the invitation for ${invitation.email}?`)) return;
    setInviteBusy(true); setError(""); setNotice("");
    try {
      await apiRequest(`/workspaces/${workspaceId}/invitations/${invitation.id}`, { method: "DELETE" });
      setInvitations((items) => items.map((item) => item.id === invitation.id ? { ...item, status: "revoked", revoked_at: new Date().toISOString() } : item));
      setNotice("Invitation revoked.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to revoke invitation.");
    } finally { setInviteBusy(false); }
  }

  async function updateMemberRole(member: Member, nextRole: string) {
    if (!workspaceId || member.role === nextRole) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await apiRequest(`/workspaces/${workspaceId}/members/${member.id}`, {
        method: "PATCH", body: JSON.stringify({ role: nextRole }),
      });
      setMembers((items) => items.map((item) => item.id === member.id ? { ...item, role: nextRole } : item));
      setNotice(`Updated ${member.email}'s role to ${nextRole}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to update member role.");
    } finally { setBusy(false); }
  }

  async function removeMember(member: Member) {
    if (!workspaceId || !window.confirm(`Remove ${member.email} from this workspace?`)) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await apiRequest(`/workspaces/${workspaceId}/members/${member.id}`, { method: "DELETE" });
      setMembers((items) => items.filter((item) => item.id !== member.id));
      setNotice("Member removed.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to remove member.");
    } finally { setBusy(false); }
  }

  const visibleInvitations = isOwner && invitationsWorkspaceId === workspaceId ? invitations : [];
  const visibleInviteLink = isOwner && inviteLinkWorkspaceId === workspaceId ? inviteLink : "";

  if (loading) return <main className="min-h-screen grid place-items-center text-sm text-slate-500">Loading team…</main>;
  if (workspaces.length === 0) return <main className="min-h-screen grid place-items-center p-5 text-center"><div><h1 className="text-xl font-semibold text-slate-900">No workspace yet</h1><p className="mt-2 text-sm text-slate-500">Create a workspace before managing its team.</p><Link href="/" className="mt-4 inline-flex text-sm font-semibold text-violet-600">Back to dashboard</Link></div></main>;

  return <main className="min-h-screen bg-[var(--background)] p-5 md:p-10">
    <div className="mx-auto max-w-5xl">
      <Link href="/" className="text-sm font-medium text-violet-600 hover:underline">← Back to dashboard</Link>
      <header className="mt-6 flex flex-wrap items-end justify-between gap-4">
        <div><p className="text-sm text-[var(--muted)]">Workspace settings</p><h1 className="mt-1 text-3xl font-semibold">Team management</h1><p className="mt-2 text-sm text-[var(--muted)]">Invite existing Anithium Social users and assign workspace roles.</p></div>
        <select aria-label="Workspace" value={workspaceId} onChange={(event) => setWorkspaceId(event.target.value)} className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800">{workspaces.map((workspace) => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}</select>
      </header>
      {error && <p role="alert" className="mt-5 rounded-xl bg-rose-50 p-3 text-sm text-rose-700">{error}</p>}
      {notice && <p role="status" className="mt-5 rounded-xl bg-emerald-50 p-3 text-sm text-emerald-700">{notice}</p>}
      <div className="mt-5 flex justify-end"><Link href={`/team/activity?workspace=${workspaceId}`} className="text-sm font-semibold text-violet-600 hover:underline">View activity history →</Link></div>
      <section className="mt-7 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div><h2 className="font-semibold text-slate-900">Mandatory post approval</h2><p className="mt-1 max-w-2xl text-xs leading-5 text-slate-500">When enabled, every post must be approved by an owner or approver before it can be scheduled or published. Only workspace owners can change this setting.</p></div>
          <label className="flex items-center gap-3 text-sm font-medium text-slate-700"><span>{approvalRequired ? "Enabled" : "Disabled"}</span><input aria-label="Require approval before publishing" type="checkbox" checked={approvalRequired} disabled={approvalSettingsBusy || !isOwner} onChange={(event) => void updateApprovalRequirement(event.target.checked)} className="size-5 accent-violet-600" /></label>
        </div>
      </section>
      {isOwner && <section className="mt-7 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div><h2 className="font-semibold text-slate-900">Invite a teammate</h2><p className="mt-1 text-xs leading-5 text-slate-500">Create a secure, single-use invitation link. The recipient must sign in with the invited email address. Links expire after 7 days.</p></div>
        <form onSubmit={createInvitation} className="mt-4 grid gap-3 md:grid-cols-[1fr_180px_auto]">
          <input aria-label="Invitee email" type="email" required maxLength={320} value={inviteEmail} onChange={(event) => setInviteEmail(event.target.value)} placeholder="teammate@example.com" className="h-11 rounded-lg border border-slate-200 px-3 text-sm" />
          <select aria-label="Invitation role" value={inviteRole} onChange={(event) => setInviteRole(event.target.value)} className="h-11 rounded-lg border border-slate-200 bg-white px-3 text-sm"><option value="editor">Editor</option><option value="approver">Approver</option><option value="viewer">Viewer</option></select>
          <button disabled={inviteBusy || !workspaceId || !inviteEmail.trim()} className="rounded-lg bg-violet-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">{inviteBusy ? "Please wait…" : "Create invitation"}</button>
        </form>
        {visibleInviteLink && <div className="mt-4 rounded-xl bg-violet-50 p-3"><p className="text-xs font-semibold text-violet-900">Share this invitation link</p><p className="mt-2 break-all text-xs text-violet-800">{visibleInviteLink}</p><button type="button" onClick={() => void copyInvitationLink()} className="mt-3 rounded-lg bg-violet-600 px-3 py-2 text-xs font-semibold text-white">Copy invitation link</button></div>}
        <div className="mt-5"><h3 className="text-sm font-semibold text-slate-800">Recent invitations</h3><div className="mt-2 divide-y divide-slate-100">
          {visibleInvitations.map((invitation) => <div key={invitation.id} className="flex flex-wrap items-center gap-3 py-3"><div className="min-w-0 flex-1"><p className="truncate text-sm font-medium text-slate-800">{invitation.email}</p><p className="text-xs text-slate-500">{invitation.role} · expires {new Date(invitation.expires_at).toLocaleDateString()}</p></div><span className={`rounded-full px-2.5 py-1 text-xs font-medium capitalize ${invitation.status === "pending" ? "bg-amber-50 text-amber-700" : invitation.status === "accepted" ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-600"}`}>{invitation.status}</span>{invitation.status === "pending" && <button type="button" disabled={inviteBusy} onClick={() => void revokeInvitation(invitation)} className="text-xs font-semibold text-rose-600">Revoke</button>}</div>)}
          {invitationsWorkspaceId === workspaceId && visibleInvitations.length === 0 && <p className="py-4 text-xs text-slate-500">No invitations created yet.</p>}
        </div></div>
      </section>}
      <section className="mt-7 grid gap-6 lg:grid-cols-[1fr_1.4fr]">
        {isOwner && <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h2 className="font-semibold">Add an existing user</h2>
          <p className="mt-1 text-xs leading-5 text-slate-500">Add someone who already has an Anithium Social account. Use the invitation link above for new teammates.</p>
          <form onSubmit={addMember} className="mt-5 grid gap-4">
            <label className="grid gap-2 text-sm font-medium">Account email
              <input type="email" required maxLength={320} value={email} onChange={(event) => setEmail(event.target.value)} placeholder="teammate@example.com" className="h-11 rounded-lg border border-slate-200 px-3 text-sm outline-none focus:border-violet-500" />
            </label>
            <label className="grid gap-2 text-sm font-medium">Workspace role
              <select value={role} onChange={(event) => setRole(event.target.value)} className="h-11 rounded-lg border border-slate-200 bg-white px-3 text-sm"><option value="editor">Editor — create and edit content</option><option value="approver">Approver — review submitted posts</option><option value="viewer">Viewer — view workspace content</option></select>
            </label>
            <button disabled={busy || !workspaceId || !email.trim()} className="rounded-lg bg-violet-600 px-4 py-3 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Please wait…" : "Add member"}</button>
          </form>
          <div className="mt-5 rounded-lg bg-slate-50 p-3 text-xs leading-5 text-slate-600"><strong>Roles:</strong> Owner manages the workspace. Approver reviews content. Editor prepares content. Viewer has read access.</div>
        </div>}
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex items-center justify-between"><div><h2 className="font-semibold">Workspace members</h2><p className="mt-1 text-xs text-slate-500">{members.length} member{members.length === 1 ? "" : "s"}</p></div><button type="button" disabled={busy || !workspaceId} onClick={() => void loadMembers(workspaceId)} className="text-xs font-semibold text-violet-600 disabled:opacity-50">Refresh</button></div>
          <div className="mt-5 divide-y divide-slate-100">
            {members.map((member) => <div key={member.id} className="flex flex-wrap items-center gap-3 py-4">
              <div className="grid size-10 shrink-0 place-items-center rounded-full bg-violet-100 font-semibold text-violet-700">{(member.full_name || member.email).slice(0, 1).toUpperCase()}</div>
              <div className="min-w-0 flex-1"><p className="truncate text-sm font-medium text-slate-900">{member.full_name || member.email}</p><p className="truncate text-xs text-slate-500">{member.email}</p></div>
              {member.role === "owner" ? <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium capitalize text-slate-700">Owner</span> : isOwner ? <>
                <select aria-label={`Role for ${member.email}`} value={member.role} disabled={busy} onChange={(event) => void updateMemberRole(member, event.target.value)} className="rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-xs">
                  <option value="editor">Editor</option><option value="approver">Approver</option><option value="viewer">Viewer</option>
                </select>
                <button type="button" disabled={busy} onClick={() => void removeMember(member)} className="text-xs font-semibold text-rose-600 disabled:opacity-50">Remove</button>
              </> : <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium capitalize text-slate-600">{member.role}</span>}
            </div>)}
            {members.length === 0 && <p className="py-8 text-center text-sm text-slate-500">No workspace members found.</p>}
          </div>
        </div>
      </section>
      <p className="mt-5 text-xs text-slate-500">Workspace permissions are enforced by the API: owners manage the team, editors manage content, approvers review submissions, and viewers have read-only access.</p>
    </div>
  </main>;
}
