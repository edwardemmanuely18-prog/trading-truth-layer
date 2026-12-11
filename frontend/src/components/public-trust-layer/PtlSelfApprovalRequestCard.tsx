"use client";

import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api, type SelfWorkspacePtlApprovalStatusV2 } from "@/lib/api";

type Props = { workspaceId: number };

export default function PtlSelfApprovalRequestCard({ workspaceId }: Props) {
  const [status, setStatus] = useState<SelfWorkspacePtlApprovalStatusV2 | null>(null);
  const [ready, setReady] = useState(false);
  const [saving, setSaving] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const result = await api.getSelfWorkspacePtlApprovalStatusV2(workspaceId);
      setStatus(result);
      setReady(true);
    } catch {
      // Fail closed: users without current PTL Operating access do not see a request action.
      setStatus(null);
      setReady(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!status?.eligible || !status.can_request || reason.trim().length < 10) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const result = await api.requestSelfWorkspacePtlApprovalV2(workspaceId, { reason: reason.trim() });
      setReason("");
      setNotice(`PTL Approve request #${result.grant_id} was submitted for independent review.`);
      await refresh();
    } catch (err) {
      await refresh();
      setError(err instanceof Error ? err.message : "PTL Approve request failed.");
    } finally {
      setSaving(false);
    }
  }

  if (!ready || !status?.eligible) return null;

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="text-xs font-semibold uppercase tracking-wider text-slate-500">Your workspace authority</div>
      <h2 className="mt-1 text-lg font-semibold text-slate-950">Public Trust Layer - Approve</h2>
      <p className="mt-1 text-sm leading-6 text-slate-600">PTL Operating is your base access. Approve is a separate elevated permission and becomes effective only after an independent authorized reviewer approves the request.</p>
      {status.status === "pending_approval" || status.status === "active" ? (
        <div className="mt-3 rounded-xl bg-slate-50 p-3 text-sm">
          <div className="font-medium">{status.status === "active" ? "PTL Approve is active" : "PTL Approve request pending independent approval"}</div>
          <div className="mt-1 text-xs text-slate-500">Grant #{status.grant_id} | {status.status}</div>
        </div>
      ) : (
        <>
          {status.status ? <p className="mt-3 text-xs text-slate-500">Previous request #{status.grant_id}: {status.status}. A new request may be submitted.</p> : null}
          <form onSubmit={handleSubmit} className="mt-3 space-y-3">
            <label className="block text-sm">
              <span className="mb-1 block font-medium">Business justification *</span>
              <textarea required minLength={10} maxLength={2000} rows={3} value={reason} onChange={(event) => setReason(event.target.value)} className="w-full rounded-lg border border-slate-300 px-3 py-2" placeholder="Explain why PTL approval authority is required for your workspace responsibilities." />
            </label>
            <button type="submit" disabled={saving || reason.trim().length < 10} className="rounded-xl bg-slate-900 px-5 py-2.5 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50">{saving ? "Submitting..." : "Request PTL Approve"}</button>
          </form>
        </>
      )}
      {notice ? <p role="status" className="mt-3 text-xs text-emerald-700">{notice}</p> : null}
      {error ? <p role="alert" className="mt-3 text-xs text-rose-700">{error}</p> : null}
      <p className="mt-3 text-xs text-slate-500">The request uses your current PTL workspace scope. It does not replace your assignment, alter existing grants or approve itself.</p>
    </section>
  );
}