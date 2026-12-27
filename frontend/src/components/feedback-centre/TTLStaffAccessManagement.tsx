"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  decideTTLStaffAccessRequest,
  getMyTTLStaffAccess,
  getTTLStaffAccessRequests,
  requestTTLStaffAccess,
  revokeTTLStaffAccessGrant,
  type TTLMyStaffAccess,
  type TTLStaffAccessReview,
  type TTLStaffGrant,
} from "@/lib/platform-ttl-staff-access-api";

const INPUT = "w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-950 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200";
const PRIMARY = "rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50";
const SECONDARY = "rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50";

function dateLabel(value: string | null | undefined) {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "—" : parsed.toLocaleString();
}

function messageOf(error: unknown) {
  return error instanceof Error ? error.message : "The request could not be completed.";
}

function Status({ value }: { value: string }) {
  const tones: Record<string, string> = {
    ACTIVE: "border-emerald-200 bg-emerald-50 text-emerald-800",
    PENDING: "border-amber-200 bg-amber-50 text-amber-800",
    REJECTED: "border-rose-200 bg-rose-50 text-rose-800",
    REVOKED: "border-slate-300 bg-slate-100 text-slate-700",
    INACTIVE: "border-slate-300 bg-slate-100 text-slate-600",
    EXPIRED: "border-slate-300 bg-slate-100 text-slate-700",
  };
  return <span className={"inline-flex rounded-full border px-2.5 py-1 text-[11px] font-semibold " + (tones[value] || tones.REVOKED)}>{value}</span>;
}

export default function TTLStaffAccessManagement() {
  const [mine, setMine] = useState<TTLMyStaffAccess | null>(null);
  const [review, setReview] = useState<TTLStaffAccessReview | null>(null);
  const [activeGrants, setActiveGrants] = useState<TTLStaffGrant[]>([]);
  const [capability, setCapability] = useState("feedback.triage");
  const [requestReason, setRequestReason] = useState("");
  const [decisionReason, setDecisionReason] = useState("");
  const [revocationReason, setRevocationReason] = useState("");
  const [decisionDays, setDecisionDays] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reviewUnavailable, setReviewUnavailable] = useState(false);

  const refresh = useCallback(async () => {
    const current = await getMyTTLStaffAccess();
    setMine(current);
    try {
      const next = await getTTLStaffAccessRequests();
      setReview(next);
      if (next.review_mode === "MANAGER") {
        const active = await getTTLStaffAccessRequests("ACTIVE");
        setActiveGrants(active.requests);
      } else {
        setActiveGrants([]);
      }
      setReviewUnavailable(false);
    } catch (cause) {
      setReview(null);
      setReviewUnavailable(true);
      const message = messageOf(cause);
      const status = cause && typeof cause === "object" && "status" in cause
        ? Number((cause as { status?: unknown }).status)
        : null;
      if (status !== 403 && !message.includes("403") && !message.includes("TTL_STAFF_ACCESS_REVIEW_REQUIRED")) {
        throw cause;
      }
    }
  }, []);

  useEffect(() => {
    void refresh().catch((cause) => setError(messageOf(cause)));
  }, [refresh]);

  const activeCount = useMemo(
    () => mine?.capabilities.filter((item) => item.active).length ?? 0,
    [mine],
  );
  const pendingCount = mine?.grants.filter((item) => item.grant_status === "PENDING").length ?? 0;

  async function submitRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy("request");
    setError(null);
    setNotice(null);
    try {
      await requestTTLStaffAccess({ capability_code: capability, reason: requestReason });
      setRequestReason("");
      setNotice("Your request has been submitted for independent review. No access has been activated.");
      await refresh();
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy(null);
    }
  }

  async function decide(grant: TTLStaffGrant, decision: "APPROVE" | "REJECT") {
    setBusy(grant.grant_id);
    setError(null);
    setNotice(null);
    try {
      const configuredDays = Number(decisionDays[grant.grant_id] || (grant.capability_code === "feedback.access.manage" ? 90 : 180));
      await decideTTLStaffAccessRequest(grant.grant_id, {
        decision,
        decision_reason: decisionReason,
        expires_in_days: decision === "APPROVE" ? configuredDays : null,
      });
      setDecisionReason("");
      setNotice("The access decision was recorded and audited.");
      await refresh();
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy(null);
    }
  }

  async function revoke(grant: TTLStaffGrant) {
    setBusy(grant.grant_id);
    setError(null);
    setNotice(null);
    try {
      await revokeTTLStaffAccessGrant(grant.grant_id, { revocation_reason: revocationReason });
      setRevocationReason("");
      setNotice("The grant was revoked and the decision was audited.");
      await refresh();
    } catch (cause) {
      setError(messageOf(cause));
    } finally {
      setBusy(null);
    }
  }

  return (
    <main className="min-h-screen bg-slate-50 text-slate-950">
      <div className="mx-auto max-w-6xl px-4 py-8 sm:px-7 lg:px-10">
        <header className="border-b border-slate-200 pb-6">
          <div className="text-[11px] font-bold uppercase tracking-[0.18em] text-slate-500">TTL · Platform governance</div>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight sm:text-3xl">TTL Staff Access Management</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">
            Request internal Feedback Centre capabilities for your verified TTL account. Workspace membership and Workspace Owner status do not grant platform-staff permissions.
          </p>
        </header>

        {error ? <div role="alert" className="mt-5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div> : null}
        {notice ? <div role="status" className="mt-5 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{notice}</div> : null}

        <section className="mt-6 grid gap-3 sm:grid-cols-3">
          <div className="rounded-2xl border border-slate-200 bg-white p-4"><div className="text-xs text-slate-500">Active capabilities</div><div className="mt-1 text-2xl font-semibold tabular-nums">{activeCount}</div></div>
          <div className="rounded-2xl border border-slate-200 bg-white p-4"><div className="text-xs text-slate-500">Your pending requests</div><div className="mt-1 text-2xl font-semibold tabular-nums">{pendingCount}</div></div>
          <div className="rounded-2xl border border-slate-200 bg-white p-4"><div className="text-xs text-slate-500">Review access</div><div className="mt-1 text-sm font-semibold">{review?.review_mode === "MANAGER" ? "Access manager" : review?.review_mode === "BOOTSTRAP" ? "Configured first reviewer" : reviewUnavailable ? "Not assigned" : "Checking…"}</div></div>
        </section>

        <section className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <h2 className="text-lg font-semibold">Request a capability</h2>
            <p className="mt-1 text-sm leading-6 text-slate-600">Requests remain pending until an independent reviewer approves them. Sensitive capabilities require a separate reviewer.</p>
            <form className="mt-5 space-y-4" onSubmit={submitRequest}>
              <label className="block">
                <span className="mb-1.5 block text-xs font-semibold text-slate-700">Capability</span>
                <select className={INPUT} value={capability} onChange={(event) => setCapability(event.target.value)}>
                  {mine?.capabilities.map((item) => (
                    <option key={item.code} value={item.code}>{item.code} — {item.description}{item.sensitive ? " · dual control" : ""}</option>
                  ))}
                </select>
              </label>
              <label className="block">
                <span className="mb-1.5 block text-xs font-semibold text-slate-700">Business justification</span>
                <textarea className={INPUT + " min-h-28"} minLength={10} maxLength={1000} value={requestReason} onChange={(event) => setRequestReason(event.target.value)} placeholder="Explain the responsibilities that require this capability." required />
              </label>
              <button className={PRIMARY} type="submit" disabled={busy !== null || requestReason.trim().length < 10 || !mine}>Submit access request</button>
            </form>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <h2 className="text-lg font-semibold">Your capability status</h2>
            <div className="mt-4 space-y-2">
              {mine?.capabilities.map((item) => (
                <div key={item.code} className="flex items-start justify-between gap-3 rounded-xl border border-slate-100 px-3 py-2.5">
                  <div className="min-w-0"><div className="break-all text-sm font-semibold">{item.code}</div><div className="mt-0.5 text-xs leading-5 text-slate-500">{item.description}{item.sensitive ? " · Independent approval required" : ""}</div></div>
                  <Status value={item.active ? "ACTIVE" : "INACTIVE"} />
                </div>
              ))}
              {!mine ? <p className="text-sm text-slate-500">Loading your access profile…</p> : null}
            </div>
          </div>
        </section>

        <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-5">
          <h2 className="text-lg font-semibold">Your request and grant history</h2>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[720px] text-left text-sm">
              <thead className="border-b border-slate-200 text-xs text-slate-500"><tr><th className="py-2 pr-3">Capability</th><th className="py-2 pr-3">Status</th><th className="py-2 pr-3">Requested</th><th className="py-2 pr-3">Expires</th><th className="py-2">Decision / reason</th></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {mine?.grants.map((grant) => <tr key={grant.grant_id}>
                  <td className="py-3 pr-3"><div className="font-semibold">{grant.capability_code}</div><div className="mt-1 text-xs text-slate-500">{grant.reason}</div></td>
                  <td className="py-3 pr-3"><Status value={grant.effective_status} /></td>
                  <td className="py-3 pr-3 text-xs text-slate-600">{dateLabel(grant.created_at)}</td>
                  <td className="py-3 pr-3 text-xs text-slate-600">{dateLabel(grant.expires_at)}</td>
                  <td className="py-3 text-xs text-slate-600">{grant.decision_reason || grant.revocation_reason || "Awaiting independent review"}</td>
                </tr>)}
                {mine && mine.grants.length === 0 ? <tr><td className="py-5 text-sm text-slate-500" colSpan={5}>No staff access requests yet.</td></tr> : null}
              </tbody>
            </table>
          </div>
        </section>

        {review ? (
          <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div><h2 className="text-lg font-semibold">Access review queue</h2><p className="mt-1 text-sm text-slate-600">{review.review_mode === "BOOTSTRAP" ? "First-reviewer mode: only the initial feedback.access.manage request is available." : "Independent access-manager review. Reviewers cannot approve their own requests."}</p></div>
              <Status value={review.review_mode} />
            </div>
            <label className="mt-4 block max-w-xl"><span className="mb-1.5 block text-xs font-semibold text-slate-700">Decision reason</span><textarea className={INPUT + " min-h-20"} value={decisionReason} onChange={(event) => setDecisionReason(event.target.value)} minLength={10} maxLength={1000} placeholder="Document the approval or rejection rationale." /></label>
            <div className="mt-4 space-y-3">
              {review.requests.map((grant) => (
                <div key={grant.grant_id} className="rounded-xl border border-slate-200 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2"><div className="font-semibold">{grant.capability_code}</div><Status value={grant.grant_status} /></div>
                  <p className="mt-2 text-sm leading-6 text-slate-600">{grant.reason}</p>
                  <div className="mt-1 text-xs text-slate-500">User #{grant.user_id} · Requested {dateLabel(grant.created_at)}</div>
                  {grant.grant_status === "PENDING" ? (
                    <div className="mt-4 flex flex-wrap items-end gap-2">
                      <label className="w-36"><span className="mb-1 block text-[11px] font-semibold text-slate-600">Expiry (days)</span><input className={INPUT} type="number" min={1} max={grant.capability_code === "feedback.access.manage" ? 90 : 365} value={decisionDays[grant.grant_id] || (grant.capability_code === "feedback.access.manage" ? "90" : "180")} onChange={(event) => setDecisionDays((previous) => ({ ...previous, [grant.grant_id]: event.target.value }))} /></label>
                      <button className={PRIMARY} type="button" disabled={busy !== null || decisionReason.trim().length < 10 || (review.review_mode === "BOOTSTRAP" && grant.capability_code !== "feedback.access.manage")} onClick={() => void decide(grant, "APPROVE")}>{busy === grant.grant_id ? "Saving…" : "Approve"}</button>
                      <button className={SECONDARY} type="button" disabled={busy !== null || decisionReason.trim().length < 10} onClick={() => void decide(grant, "REJECT")}>Reject</button>
                    </div>
                  ) : null}
                  {review.review_mode === "MANAGER" && grant.grant_status === "ACTIVE" ? (
                    <div className="mt-4 flex flex-wrap items-end gap-2">
                      <label className="min-w-[220px] flex-1"><span className="mb-1 block text-[11px] font-semibold text-slate-600">Revocation reason</span><input className={INPUT} value={revocationReason} onChange={(event) => setRevocationReason(event.target.value)} minLength={10} maxLength={1000} placeholder="Required audit reason" /></label>
                      <button className={SECONDARY} type="button" disabled={busy !== null || revocationReason.trim().length < 10} onClick={() => void revoke(grant)}>Revoke grant</button>
                    </div>
                  ) : null}
                </div>
              ))}
              {review.review_mode === "MANAGER" ? (
                <div className="mt-6 border-t border-slate-200 pt-5">
                  <h3 className="font-semibold">Active grants</h3>
                  <div className="mt-3 space-y-3">
                    {activeGrants.map((grant) => (
                      <div key={grant.grant_id} className="rounded-xl border border-slate-200 p-4">
                        <div className="flex flex-wrap items-center justify-between gap-2"><div className="font-semibold">{grant.capability_code}</div><Status value={grant.effective_status} /></div>
                        <div className="mt-1 text-xs text-slate-500">User #{grant.user_id} · Expires {dateLabel(grant.expires_at)}</div>
                        <div className="mt-3 flex flex-wrap items-end gap-2">
                          <label className="min-w-[220px] flex-1"><span className="mb-1 block text-[11px] font-semibold text-slate-600">Revocation reason</span><input className={INPUT} value={revocationReason} onChange={(event) => setRevocationReason(event.target.value)} minLength={10} maxLength={1000} placeholder="Required audit reason" /></label>
                          <button className={SECONDARY} type="button" disabled={busy !== null || revocationReason.trim().length < 10 || grant.effective_status !== "ACTIVE"} onClick={() => void revoke(grant)}>Revoke grant</button>
                        </div>
                      </div>
                    ))}
                    {activeGrants.length === 0 ? <p className="text-sm text-slate-500">No active grants.</p> : null}
                  </div>
                </div>
              ) : null}
              {review.requests.length === 0 ? <p className="rounded-xl border border-dashed border-slate-300 px-4 py-6 text-center text-sm text-slate-500">No matching access requests.</p> : null}
            </div>
          </section>
        ) : null}

        <p className="mt-6 text-xs leading-5 text-slate-500">Access is global to TTL platform operations and separate from any customer workspace role. Sensitive permissions require independent approval, reasons are retained in the audit history, and grants have explicit expiry.</p>
      </div>
    </main>
  );
}
