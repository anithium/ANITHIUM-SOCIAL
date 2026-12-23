"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { apiRequest } from "@/lib/api";

function AcceptInvitationContent() {
  const searchParams = useSearchParams();
  const token = searchParams.get("token") || "";
  const [status, setStatus] = useState<"loading" | "success" | "error">("loading");
  const [message, setMessage] = useState("Validating your invitation…");

  useEffect(() => {
    let active = true;
    if (!token) {
      setStatus("error");
      setMessage("This invitation link is missing its token.");
      return () => { active = false; };
    }
    apiRequest<{ workspace_id: string; role: string }>("/workspaces/invitations/accept", {
      method: "POST",
      body: JSON.stringify({ token }),
    }).then((result) => {
      if (!active) return;
      setStatus("success");
      setMessage(`You joined the workspace with the ${result.role} role.`);
    }).catch((error) => {
      if (!active) return;
      setStatus("error");
      setMessage(error instanceof Error ? error.message : "Unable to accept this invitation.");
    });
    return () => { active = false; };
  }, [token]);

  return <main className="grid min-h-screen place-items-center bg-[var(--background)] p-5">
    <section className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-7 text-center shadow-sm">
      <div className={`mx-auto grid size-12 place-items-center rounded-full text-xl font-semibold ${status === "success" ? "bg-emerald-50 text-emerald-700" : status === "error" ? "bg-rose-50 text-rose-700" : "bg-violet-50 text-violet-700"}`}>{status === "success" ? "✓" : status === "error" ? "!" : "…"}</div>
      <h1 className="mt-5 text-2xl font-semibold text-slate-900">{status === "success" ? "Invitation accepted" : status === "error" ? "Unable to join workspace" : "Accepting invitation"}</h1>
      <p role={status === "error" ? "alert" : "status"} className="mt-3 text-sm leading-6 text-slate-600">{message}</p>
      {status === "error" && <Link href={`/login?next=${encodeURIComponent("/invitations/accept?token=" + token)}`} className="mt-5 inline-flex text-sm font-semibold text-violet-600">Sign in with the invited email</Link>}\n      {status !== "loading" && <Link href={status === "success" ? "/team" : "/"} className="mt-6 inline-flex rounded-lg bg-violet-600 px-4 py-2.5 text-sm font-semibold text-white">{status === "success" ? "Open team management" : "Back to dashboard"}</Link>}
    </section>
  </main>;
}

export default function AcceptInvitationPage() {
  return <Suspense fallback={<main className="grid min-h-screen place-items-center text-sm text-slate-500">Loading invitation…</main>}><AcceptInvitationContent /></Suspense>;
}
