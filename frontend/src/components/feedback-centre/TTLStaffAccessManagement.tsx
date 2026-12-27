"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  FEEDBACK_CAPABILITY_GROUP_ORDER,
  feedbackAccessStatusLabel,
  feedbackCapabilityDescription,
  feedbackCapabilityGroup,
  feedbackCapabilityIsSensitive,
  feedbackCapabilityLabel,
} from "@/lib/feedback-centre-presentation";
import {
  decideTTLStaffAccessRequest,
  getMyTTLStaffAccess,
  getTTLStaffAccessRequests,
  requestTTLStaffAccess,
  revokeTTLStaffAccessGrant,
  type TTLMyStaffAccess,
  type TTLStaffAccessReview,
  type TTLStaffGrant,
  type TTLStaffCapability,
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
  const key = value.toUpperCase();
  const tones: Record<string, string> = {
    ACTIVE: "border-emerald-200 bg-emerald-50 text-emerald-800",
    MANAGER: "border-emerald-200 bg-emerald-50 text-emerald-800",
    PENDING: "border-amber-200 bg-amber-50 text-amber-800",
    BOOTSTRAP: "border-blue-200 bg-blue-50 text-blue-800",
    REJECTED: "border-rose-200 bg-rose-50 text-rose-800",
    REVOKED: "border-slate-200 bg-slate-100 text-slate-700",
    INACTIVE: "border-slate-200 bg-slate-100 text-slate-600",
    EXPIRED: "border-slate-200 bg-slate-100 text-slate-700",
  };
  return (
    <span className={"inline-flex items-center rounded-full border px-3 py-1 text-[11px] font-semibold " + (tones[key] || tones.INACTIVE)}>
      {feedbackAccessStatusLabel(value)}
    </span>
  );
}

function CapabilityName({ code, description, sensitive }: { code: string; description?: string; sensitive?: boolean }) {
  return (
    <div className="min-w-0">
      <div className="font-semibold text-slate-950">{feedbackCapabilityLabel(code)}</div>
      <p className="mt-1 text-xs leading-5 text-slate-600">{feedbackCapabilityDescription(code, description)}</p>
      {feedbackCapabilityIsSensitive(code, Boolean(sensitive)) ? (
        <span className="mt-2 inline-flex rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-[10px] font-semibold text-amber-800">Independent approval required</span>
      ) : null}
    </div>
  );
}

function Metric({ label, value, hint }: { label: string; value: string | number; hint: string }) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="text-xs font-medium text-slate-500">{label}</div>
      <div className="mt-2 text-2xl font-semibold tracking-tight text-slate-950 tabular-nums">{value}</div>
      <p className="mt-1 text-[11px] leading-5 text-slate-500">{hint}</p>
    </div>
  );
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

  const capabilityGroups = useMemo(() => {
    if (!mine) return [];
    return FEEDBACK_CAPABILITY_GROUP_ORDER
      .map((group) => ({
        group,
        capabilities: mine.capabilities.filter((item) => feedbackCapabilityGroup(item.code) === group),
      }))
      .filter((entry) => entry.capabilities.length > 0);
  }, [mine]);

  const selectedCapability = mine?.capabilities.find((item) => item.code === capability) || null;

  const reviewLabel = review?.review_mode === "MANAGER"
    ? "Access manager"
    : review?.review_mode === "BOOTSTRAP"
      ? "First reviewer"
      : reviewUnavailable
        ? "No review role"
        : "Checking access";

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
    <main className="min-h-screen bg-[#f3f6fa] text-slate-950">
      <div className="mx-auto max-w-7xl px-4 py-6 sm:px-7 lg:px-10">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <Link href="/internal/feedback-operations" className="inline-flex items-center gap-2 text-sm font-semibold text-slate-600 transition hover:text-slate-950">
            <span aria-hidden="true">←</span> Feedback Operations
          </Link>
          <span className="rounded-full border border-slate-200 bg-white px-3 py-1.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500">
            Platform access governance
          </span>
        </div>

        <header className="overflow-hidden rounded-[26px] bg-[#071426] px-6 py-7 text-white shadow-sm sm:px-8 sm:py-9">
          <div className="flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
            <div className="max-w-3xl">
              <div className="text-[11px] font-bold uppercase tracking-[0.2em] text-sky-200">Trading Truth Layer · Internal governance</div>
              <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-4xl">Staff access</h1>
              <p className="mt-3 max-w-2xl text-sm leading-6 text-slate-300">
                Manage the capabilities people need to operate the TTL Feedback Centre. Access is attached to verified staff accounts, never inherited from workspace ownership.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Link href="/internal/feedback-operations" className="rounded-xl border border-white/20 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-white/10">
                Open operations
              </Link>
              <button type="button" onClick={() => void refresh().catch((cause) => setError(messageOf(cause)))} disabled={busy !== null} className="rounded-xl bg-white px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-slate-100 disabled:opacity-50">
                Refresh access
              </button>
            </div>
          </div>
          <div className="mt-7 flex flex-wrap gap-2 text-xs">
            <span className="rounded-full border border-white/15 bg-white/10 px-3 py-1.5">Verified identity required</span>
            <span className="rounded-full border border-white/15 bg-white/10 px-3 py-1.5">Independent approval</span>
            <span className="rounded-full border border-white/15 bg-white/10 px-3 py-1.5">Time-limited grants</span>
            <span className="rounded-full border border-white/15 bg-white/10 px-3 py-1.5">Audited decisions</span>
          </div>
        </header>

        {error ? <div role="alert" className="mt-5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"><strong>Could not complete the action.</strong> {error}</div> : null}
        {notice ? <div role="status" className="mt-5 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{notice}</div> : null}

        <section aria-label="Access summary" className="mt-5 grid gap-3 sm:grid-cols-3">
          <Metric label="Active capabilities" value={activeCount} hint="Permissions currently available to your account" />
          <Metric label="Pending requests" value={pendingCount} hint="Your requests waiting for independent review" />
          <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="text-xs font-medium text-slate-500">Your review role</div>
            <div className="mt-2 flex items-center gap-2">
              <span className="text-base font-semibold text-slate-950">{reviewLabel}</span>
              {review?.review_mode ? <Status value={review.review_mode} /> : null}
            </div>
            <p className="mt-1 text-[11px] leading-5 text-slate-500">
              {review?.review_mode === "BOOTSTRAP" ? "Can review the first access-administrator request only." : review?.review_mode === "MANAGER" ? "Can independently review other staff access requests." : reviewUnavailable ? "A platform access manager must be appointed before you can review requests." : "Checking your current review permissions."}
            </p>
          </div>
        </section>

        <section className="mt-5 grid gap-5 xl:grid-cols-[minmax(0,0.88fr)_minmax(0,1.12fr)]">
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-slate-950 text-sm font-bold text-white">+</div>
              <div>
                <h2 className="text-lg font-semibold">Request access</h2>
                <p className="mt-1 text-sm leading-6 text-slate-600">Choose the work you need to perform. Your request remains inactive until an independent reviewer approves it.</p>
              </div>
            </div>
            <form className="mt-6 space-y-4" onSubmit={submitRequest}>
              <label className="block">
                <span className="mb-1.5 block text-xs font-semibold text-slate-700">Capability</span>
                <select className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-950 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200" value={capability} onChange={(event) => setCapability(event.target.value)} disabled={!mine || busy !== null}>
                  {capabilityGroups.map((group) => (
                    <optgroup key={group.group} label={group.group}>
                      {group.capabilities.map((item) => (
                        <option key={item.code} value={item.code}>
                          {feedbackCapabilityLabel(item.code)}
                        </option>
                      ))}
                    </optgroup>
                  ))}
                </select>
              </label>

              {selectedCapability ? (
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">{feedbackCapabilityGroup(selectedCapability.code)}</span>
                    {feedbackCapabilityIsSensitive(selectedCapability.code, selectedCapability.sensitive) ? (
                      <span className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-[10px] font-semibold text-amber-800">Sensitive permission</span>
                    ) : null}
                  </div>
                  <h3 className="mt-2 text-sm font-semibold text-slate-950">{feedbackCapabilityLabel(selectedCapability.code)}</h3>
                  <p className="mt-1 text-sm leading-6 text-slate-600">{feedbackCapabilityDescription(selectedCapability.code, selectedCapability.description)}</p>
                  <p className="mt-3 text-xs font-medium text-slate-500">
                    {selectedCapability.active ? "Already active for your account." : "Approval is required before this permission becomes active."}
                  </p>
                </div>
              ) : null}

              <label className="block">
                <span className="mb-1.5 block text-xs font-semibold text-slate-700">Business justification</span>
                <textarea className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-950 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200 min-h-32 resize-y" minLength={10} maxLength={1000} value={requestReason} onChange={(event) => setRequestReason(event.target.value)} placeholder="Describe the responsibilities you will perform and why this access is required." required />
                <span className="mt-1.5 block text-[11px] text-slate-500">10–1,000 characters. This explanation is retained with the access decision.</span>
              </label>
              <button className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50 w-full sm:w-auto" type="submit" disabled={busy !== null || requestReason.trim().length < 10 || !mine}>
                {busy === "request" ? "Submitting request…" : "Submit for independent review"}
              </button>
            </form>
            <div className="mt-5 rounded-xl border border-blue-100 bg-blue-50 px-4 py-3 text-xs leading-5 text-blue-900">
              <strong>Need to administer staff?</strong> Request <strong>Staff access administration</strong>. The first request is reviewed by the separately designated bootstrap reviewer.
            </div>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <h2 className="text-lg font-semibold">Your capability overview</h2>
                <p className="mt-1 text-sm text-slate-600">Permissions are grouped by operational responsibility.</p>
              </div>
              <span className="text-xs text-slate-500">{mine?.capabilities.length ?? 0} available capability types</span>
            </div>
            <div className="mt-5 space-y-5">
              {capabilityGroups.map((group) => (
                <section key={group.group} aria-label={group.group}>
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <h3 className="text-[11px] font-bold uppercase tracking-[0.14em] text-slate-500">{group.group}</h3>
                    <span className="text-[11px] text-slate-400">{group.capabilities.filter((item) => item.active).length} active</span>
                  </div>
                  <div className="space-y-2">
                    {group.capabilities.map((item) => (
                      <div key={item.code} className="flex items-start justify-between gap-3 rounded-xl border border-slate-100 p-3 transition hover:border-slate-200 hover:bg-slate-50/70">
                        <CapabilityName code={item.code} description={item.description} sensitive={item.sensitive} />
                        <Status value={item.active ? "ACTIVE" : "INACTIVE"} />
                      </div>
                    ))}
                  </div>
                </section>
              ))}
              {!mine ? <div className="rounded-xl border border-dashed border-slate-300 px-4 py-8 text-center text-sm text-slate-500">Loading your permissions…</div> : null}
            </div>
          </div>
        </section>

        <section className="mt-5 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold">Request and grant history</h2>
              <p className="mt-1 text-sm text-slate-600">A record of access you have requested, received or lost.</p>
            </div>
            <span className="text-xs text-slate-500">{mine?.grants.length ?? 0} records</span>
          </div>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[760px] text-left text-sm">
              <thead className="border-b border-slate-200 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                <tr><th className="py-3 pr-4">Capability</th><th className="py-3 pr-4">Status</th><th className="py-3 pr-4">Requested</th><th className="py-3 pr-4">Expires</th><th className="py-3">Decision / reason</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {mine?.grants.map((grant) => (
                  <tr key={grant.grant_id}>
                    <td className="py-3 pr-4">
                      <div className="font-semibold text-slate-900">{feedbackCapabilityLabel(grant.capability_code)}</div>
                      <p className="mt-1 max-w-xs text-xs leading-5 text-slate-500">{feedbackCapabilityDescription(grant.capability_code, grant.capability_description)}</p>
                    </td>
                    <td className="py-3 pr-4"><Status value={grant.effective_status} /></td>
                    <td className="py-3 pr-4 text-xs text-slate-600">{dateLabel(grant.created_at)}</td>
                    <td className="py-3 pr-4 text-xs text-slate-600">{dateLabel(grant.expires_at)}</td>
                    <td className="max-w-sm py-3 text-xs leading-5 text-slate-600">{grant.decision_reason || grant.revocation_reason || "Awaiting independent review"}</td>
                  </tr>
                ))}
                {mine && mine.grants.length === 0 ? <tr><td className="py-8 text-center text-sm text-slate-500" colSpan={5}>No access requests or grants yet.</td></tr> : null}
              </tbody>
            </table>
          </div>
        </section>

        {review ? (
          <section className="mt-5 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="text-[11px] font-bold uppercase tracking-[0.14em] text-slate-500">Independent review</div>
                <h2 className="mt-1 text-lg font-semibold">Access review queue</h2>
                <p className="mt-1 max-w-2xl text-sm leading-6 text-slate-600">
                  {review.review_mode === "BOOTSTRAP"
                    ? "You are the designated first reviewer. Only the initial Staff access administration request can be approved in this mode. You cannot approve your own request."
                    : "Review requests from other verified TTL staff. Every approval, rejection and revocation requires a reason and is recorded in the audit history."}
                </p>
              </div>
              <Status value={review.review_mode} />
            </div>

            {review.review_mode === "BOOTSTRAP" && review.requests.length === 0 ? (
              <div className="mt-5 flex gap-3 rounded-2xl border border-blue-200 bg-blue-50 p-4">
                <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-blue-100 text-lg text-blue-800">i</div>
                <div>
                  <h3 className="text-sm font-semibold text-blue-950">Waiting for the first administrator request</h3>
                  <p className="mt-1 text-sm leading-6 text-blue-900">
                    The designated TTL administrator must sign in with their own verified account and request <strong>Staff access administration</strong>. Their request will appear here for your independent review.
                  </p>
                </div>
              </div>
            ) : null}

            {review.requests.length > 0 ? (
              <>
                <label className="mt-5 block max-w-2xl">
                  <span className="mb-1.5 block text-xs font-semibold text-slate-700">Decision rationale</span>
                  <textarea className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-950 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200 min-h-24 resize-y" value={decisionReason} onChange={(event) => setDecisionReason(event.target.value)} minLength={10} maxLength={1000} placeholder="Explain why this access should be approved or declined." />
                </label>
                <div className="mt-4 space-y-3">
                  {review.requests.map((grant) => (
                    <article key={grant.grant_id} className="rounded-2xl border border-slate-200 p-4 sm:p-5">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                          <CapabilityName code={grant.capability_code} description={grant.capability_description} />
                          <p className="mt-3 text-xs text-slate-500">Requested by TTL user #{grant.user_id} · {dateLabel(grant.created_at)}</p>
                        </div>
                        <Status value={grant.grant_status} />
                      </div>
                      <div className="mt-4 rounded-xl bg-slate-50 p-3">
                        <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Business justification</div>
                        <p className="mt-1 whitespace-pre-wrap text-sm leading-6 text-slate-700">{grant.reason}</p>
                      </div>
                      {grant.grant_status === "PENDING" ? (
                        <div className="mt-4 flex flex-wrap items-end gap-3">
                          <label className="w-40">
                            <span className="mb-1.5 block text-[11px] font-semibold text-slate-600">Access duration</span>
                            <select className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-950 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200" value={decisionDays[grant.grant_id] || (grant.capability_code === "feedback.access.manage" ? "90" : "180")} onChange={(event) => setDecisionDays((previous) => ({ ...previous, [grant.grant_id]: event.target.value }))}>
                              <option value="30">30 days</option>
                              <option value="60">60 days</option>
                              <option value="90">90 days</option>
                              {grant.capability_code !== "feedback.access.manage" ? <option value="180">180 days</option> : null}
                              {grant.capability_code !== "feedback.access.manage" ? <option value="365">365 days</option> : null}
                            </select>
                          </label>
                          <button className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50" type="button" disabled={busy !== null || decisionReason.trim().length < 10 || (review.review_mode === "BOOTSTRAP" && grant.capability_code !== "feedback.access.manage")} onClick={() => void decide(grant, "APPROVE")}>
                            {busy === grant.grant_id ? "Saving…" : "Approve access"}
                          </button>
                          <button className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50" type="button" disabled={busy !== null || decisionReason.trim().length < 10} onClick={() => void decide(grant, "REJECT")}>Decline request</button>
                        </div>
                      ) : null}
                    </article>
                  ))}
                </div>
              </>
            ) : null}

            {review.review_mode === "MANAGER" ? (
              <div className="mt-6 border-t border-slate-200 pt-5">
                <div className="flex flex-wrap items-end justify-between gap-2">
                  <div><h3 className="text-base font-semibold">Active staff access</h3><p className="mt-1 text-xs text-slate-500">Review currently active grants and revoke access when responsibilities change.</p></div>
                  <span className="text-xs text-slate-500">{activeGrants.filter((grant) => grant.effective_status === "ACTIVE").length} active grants</span>
                </div>
                <div className="mt-3 grid gap-3 md:grid-cols-2">
                  {activeGrants.map((grant) => (
                    <article key={grant.grant_id} className="rounded-xl border border-slate-200 p-4">
                      <div className="flex items-start justify-between gap-3">
                        <CapabilityName code={grant.capability_code} description={grant.capability_description} />
                        <Status value={grant.effective_status} />
                      </div>
                      <p className="mt-2 text-xs text-slate-500">TTL user #{grant.user_id} · Expires {dateLabel(grant.expires_at)}</p>
                      <label className="mt-3 block">
                        <span className="mb-1 block text-[11px] font-semibold text-slate-600">Revocation reason</span>
                        <input className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-950 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200" value={revocationReason} onChange={(event) => setRevocationReason(event.target.value)} minLength={10} maxLength={1000} placeholder="Required audit reason" />
                      </label>
                      <button className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50 mt-3" type="button" disabled={busy !== null || revocationReason.trim().length < 10 || grant.effective_status !== "ACTIVE"} onClick={() => void revoke(grant)}>Revoke access</button>
                    </article>
                  ))}
                  {activeGrants.length === 0 ? <p className="rounded-xl border border-dashed border-slate-300 px-4 py-6 text-center text-sm text-slate-500 md:col-span-2">There are no active staff grants to manage yet.</p> : null}
                </div>
              </div>
            ) : null}
          </section>
        ) : null}

        <footer className="mt-6 rounded-2xl border border-slate-200 bg-white px-5 py-4 text-xs leading-5 text-slate-500">
          Platform access is global to TTL operations and separate from customer workspace roles. Sensitive permissions require independent approval, reasons are retained in the audit history, and every grant has an explicit expiry.
        </footer>
      </div>
    </main>
  );
}
