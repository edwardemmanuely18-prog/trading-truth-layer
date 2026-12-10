"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import {
  formatIISDateTime, formatIISLabel,
  institutionalInvestigationV2Api, type IISCaseApiContext,
  type IISCaseRecord, type IISRecordPayload,
} from "@/lib/institutional-investigation-v2-api";
import { IISLoadingState, IISErrorState, classifyIISFailure, IISAccessDeniedState, IISAuthenticationState } from "../shared/IISStates";
import IISRegisterTable, { type IISRegisterColumn } from "../shared/IISRegisterTable";
import IISActionButton from "../shared/IISActionButton";

const card = "rounded-2xl border border-slate-200 bg-white p-5 shadow-sm";
const label = "mb-1 block text-xs font-semibold text-slate-700";
const input = "w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-800 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200";
const button = "inline-flex min-h-10 items-center justify-center rounded-xl bg-slate-950 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50";
const secondary = "inline-flex min-h-9 items-center justify-center rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50";
function iso(value: string): string { const d = new Date(value); if (!value || Number.isNaN(d.getTime())) throw new Error("Enter a valid date and time."); return d.toISOString(); }
function showError(error: unknown): string { return error instanceof Error ? error.message : "The operation could not be completed. Retry or inspect the backend response."; }
function SectionTitle({ eyebrow, title, description }: { eyebrow: string; title: string; description?: string }) {
  return <div className="mb-4"><div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400">{eyebrow}</div><h3 className="mt-1 text-base font-semibold text-slate-950">{title}</h3>{description ? <p className="mt-1 text-xs leading-5 text-slate-500">{description}</p> : null}</div>;
}
function Field({ label: fieldLabel, value, onChange, type = "text", placeholder, required = false, rows }: { label: string; value: string; onChange: (value: string) => void; type?: string; placeholder?: string; required?: boolean; rows?: number }) {
  return <label className="block"><span className={label}>{fieldLabel}{required ? " *" : ""}</span>{rows ? <textarea rows={rows} required={required} value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} className={`${input} resize-y`} /> : <input type={type} required={required} value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} className={input} />}</label>;
}
function StateNotice({ message, success = false, pending = false }: { message: string; success?: boolean; pending?: boolean }) {
  if (!message) return null;
  const tone = success
    ? "border-emerald-200 bg-emerald-50 text-emerald-800"
    : pending
      ? "border-sky-200 bg-sky-50 text-sky-900"
      : "border-rose-200 bg-rose-50 text-rose-800";
  return <div role="status" aria-live="polite" aria-busy={pending || undefined} className={`rounded-xl border px-3 py-2 text-xs leading-5 ${tone}`}>{pending ? <span className="mr-2 inline-block h-3 w-3 animate-spin rounded-full border-2 border-current/30 border-t-current align-[-2px]" aria-hidden="true" /> : null}{message}</div>;
}
function recordString(value: unknown, fallback = "—"): string {
  return value === null || value === undefined || value === "" ? fallback : String(value);
}

export default function CaseGovernanceWorkbench({ context, record, onRefresh }: { context: IISCaseApiContext; record: IISCaseRecord; onRefresh: () => void }) {
  const apiContext = useMemo<IISCaseApiContext>(() => ({
    workspaceId: context.workspaceId,
    investigationId: context.investigationId,
    accessPurpose: context.accessPurpose,
  }), [context.workspaceId, context.investigationId, context.accessPurpose]);
  const [assignments, setAssignments] = useState<IISRecordPayload[]>([]);
  const [conflicts, setConflicts] = useState<IISRecordPayload[]>([]);
  const [canReviewConflicts, setCanReviewConflicts] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [success, setSuccess] = useState(false);
  const [pendingAction, setPendingAction] = useState<string | null>(null);
  const [userId, setUserId] = useState("");
  const [role, setRole] = useState("CASE_MANAGER");
  const [clearance, setClearance] = useState(String(record.case_classification || "CONFIDENTIAL"));
  const [assignmentReason, setAssignmentReason] = useState("");
  const [effectiveAt, setEffectiveAt] = useState("");
  const [expiresAt, setExpiresAt] = useState("");
  const [revokeId, setRevokeId] = useState("");
  const [revokeReason, setRevokeReason] = useState("");
  const [assignmentPreflight, setAssignmentPreflight] = useState<IISRecordPayload | null>(null);
  const [conflictType, setConflictType] = useState("FINANCIAL_INTEREST");
  const [declaration, setDeclaration] = useState("");
  const [reviewRationale, setReviewRationale] = useState("");
  const [reviewTarget, setReviewTarget] = useState("");
  const authorized = String(record.authority_status || "").toUpperCase() === "AUTHORIZED";

  const load = useCallback(async () => {
    if (!authorized) { setAssignments([]); setConflicts([]); setCanReviewConflicts(false); setLoading(false); return; }
    setLoading(true); setError(null);
    try {
      const [assignmentResult, conflictResult] = await Promise.all([
        institutionalInvestigationV2Api.listAssignments(apiContext),
        institutionalInvestigationV2Api.listConflicts(apiContext),
      ]);
      setAssignments(assignmentResult.assignments || []);
      setConflicts(conflictResult.conflicts || []);
      setCanReviewConflicts(conflictResult.can_review_conflicts === true);
    } catch (loadError) { setCanReviewConflicts(false); setError(loadError); }
    finally { setLoading(false); }
  }, [authorized, apiContext]);
  useEffect(() => { void load(); }, [load]);
  const refresh = () => { void load(); onRefresh(); };

  async function action(
    fn: () => Promise<unknown>,
    message: string,
    actionKey: string,
    pendingLabel: string,
  ): Promise<boolean> {
    if (busy) return false;
    setBusy(true); setPendingAction(actionKey); setNotice(pendingLabel); setSuccess(false);
    try { await fn(); setNotice(message); setSuccess(true); refresh(); return true; }
    catch (cause) { setNotice(showError(cause)); setSuccess(false); return false; }
    finally { setBusy(false); setPendingAction(null); }
  }
  function assignmentPayload(): IISRecordPayload {
    return {
      user_id: Number(userId), role, assignment_reason: assignmentReason, clearance_level: clearance,
      effective_at: effectiveAt ? iso(effectiveAt) : null, expires_at: expiresAt ? iso(expiresAt) : null,
    };
  }

  async function checkAssignmentEligibility() {
    if (busy) return;
    setBusy(true); setPendingAction("check-eligibility"); setNotice(`Checking eligibility for User ${userId}…`); setSuccess(false); setAssignmentPreflight(null);
    try {
      const result = await institutionalInvestigationV2Api.preflightAssignment(apiContext, assignmentPayload());
      setAssignmentPreflight(result.preflight);
      const eligible = result.preflight?.eligible === true;
      setNotice(eligible
        ? "Eligibility checks passed. The create endpoint will revalidate all conditions before committing the assignment."
        : String(result.preflight?.blocking_reason || "The target is not eligible for this assignment."));
      setSuccess(eligible);
    } catch (cause) {
      setNotice(showError(cause));
      setSuccess(false);
    } finally {
      setBusy(false);
      setPendingAction(null);
    }
  }

  async function addAssignment(event: FormEvent) {
    event.preventDefault();
    if (assignmentPreflight?.eligible !== true) {
      setNotice("Run and pass the assignment eligibility check before creating this assignment.");
      setSuccess(false);
      return;
    }
    const created = await action(
      () => institutionalInvestigationV2Api.createAssignment(apiContext, assignmentPayload()),
      "Case assignment recorded. The backend revalidated active membership, capabilities, clearance, role separation and conflicts.",
      "create-assignment",
      "Creating case assignment…",
    );
    if (created) { setUserId(""); setAssignmentReason(""); setAssignmentPreflight(null); }
  }
  async function declareConflict(event: FormEvent) {
    event.preventDefault();
    const created = await action(
      () => institutionalInvestigationV2Api.createConflict(apiContext, { conflict_type: conflictType, declaration }),
      "Conflict declaration recorded. The declaring principal remains access-restricted pending the governed review outcome.",
      "declare-conflict",
      "Submitting conflict declaration…",
    );
    if (created) setDeclaration("");
  }

  const assignmentColumns: IISRegisterColumn<IISRecordPayload>[] = [
    {
      key: "assignment",
      label: "Assignment / principal",
      className: "min-w-[230px]",
      render: (item) => <div><div className="font-semibold text-slate-900">{formatIISLabel(recordString(item.role, "Unspecified role"))} · {recordString(item.principal_id, "Principal not returned")}</div><div className="mt-1 break-all font-mono text-[9px] text-slate-400">{recordString(item.assignment_id)}</div></div>,
    },
    {
      key: "status",
      label: "Assignment state",
      className: "min-w-[125px]",
      render: (item) => {
        const revoked = Boolean(item.revoked_at);
        return <span className={`inline-flex rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-wide ${revoked ? "border-slate-200 bg-slate-100 text-slate-500" : "border-emerald-200 bg-emerald-50 text-emerald-800"}`}>{revoked ? "Revoked" : "Not revoked"}</span>;
      },
    },
    {
      key: "clearance",
      label: "Clearance / actions",
      className: "min-w-[210px]",
      render: (item) => {
        const assignmentRole = String(item.role || "").toUpperCase();
        const configuredActions = Array.isArray(item.actions_json) ? (item.actions_json as string[]) : [];
        const actionLabels = configuredActions.map((action) => (
          assignmentRole === "WORKPLAN_REVIEWER" && action === "REVIEW"
            ? "REVIEW (WORKPLAN + CONFLICT ONLY)"
            : formatIISLabel(action)
        ));
        return <div className="space-y-1 text-[10px] text-slate-600"><div>Clearance: <strong>{formatIISLabel(recordString(item.clearance_level, "Not recorded"))}</strong></div><div className="max-w-[230px] whitespace-normal">Configured action ceilings: {actionLabels.length ? actionLabels.join(", ") : recordString(item.actions_json, "Not returned")}</div></div>;
      },
    },
    {
      key: "effective",
      label: "Effective / expiry · EAT",
      className: "min-w-[220px]",
      render: (item) => <div className="space-y-1 whitespace-nowrap text-[10px] tabular-nums text-slate-600"><div>From: {formatIISDateTime(item.effective_at)}</div><div>Until: {formatIISDateTime(item.expires_at)}</div><div>Revoked: {formatIISDateTime(item.revoked_at)}</div></div>,
    },
    {
      key: "revoke",
      label: "Governed action",
      className: "min-w-[300px]",
      render: (item) => {
        const assignmentId = String(item.assignment_id || "");
        const revoked = Boolean(item.revoked_at);
        if (revoked) return <span className="text-[10px] text-slate-400">Historical assignment retained.</span>;
        return <div className="space-y-2"><input aria-label="Assignment ID to revoke" className={input} value={revokeId === assignmentId ? revokeId : ""} onChange={(event) => setRevokeId(event.target.value)} placeholder="Confirm assignment ID" /><input aria-label="Revocation rationale" className={input} value={revokeId === assignmentId ? revokeReason : ""} onFocus={() => setRevokeId(assignmentId)} onChange={(event) => { setRevokeId(assignmentId); setRevokeReason(event.target.value); }} placeholder="Reason (minimum 16 characters)" /><IISActionButton type="button" className={secondary} pending={pendingAction === `revoke-assignment:${assignmentId}`} pendingLabel="Revoking assignment…" disabled={busy || revokeId !== assignmentId || revokeReason.trim().length < 16} onClick={() => void action(
          () => institutionalInvestigationV2Api.revokeAssignment(apiContext, assignmentId, { rationale: revokeReason }),
          "Assignment revoked. Historical record retained.",
          `revoke-assignment:${assignmentId}`,
          "Revoking assignment…",
        )}>Revoke assignment</IISActionButton></div>;
      },
    },
  ];

  const conflictColumns: IISRegisterColumn<IISRecordPayload>[] = [
    {
      key: "conflict",
      label: "Conflict / declaring principal",
      className: "min-w-[230px]",
      render: (item) => <div><div className="font-semibold text-slate-900">{formatIISLabel(recordString(item.conflict_type, "Unspecified conflict"))}</div><div className="mt-1 text-[10px] text-slate-600">{formatIISLabel(recordString(item.principal_type, "Principal"))} {recordString(item.principal_id)}</div><div className="mt-1 break-all font-mono text-[9px] text-slate-400">{recordString(item.conflict_id)}</div></div>,
    },
    {
      key: "status",
      label: "Review state",
      className: "min-w-[140px]",
      render: (item) => <span className="inline-flex rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[9px] font-bold uppercase tracking-wide text-slate-700">{formatIISLabel(recordString(item.conflict_status, "Not recorded"))}</span>,
    },
    {
      key: "declaration",
      label: "Declaration / recorded · EAT",
      className: "min-w-[280px] max-w-[420px]",
      render: (item) => <div><p className="line-clamp-4 whitespace-pre-wrap text-[11px] leading-5 text-slate-700">{recordString(item.declaration)}</p><div className="mt-2 text-[10px] tabular-nums text-slate-400">Declared {formatIISDateTime(item.declared_at)}</div></div>,
    },
    {
      key: "review",
      label: "Independent review",
      className: "min-w-[320px]",
      render: (item) => {
        const conflictId = String(item.conflict_id || "");
        const reviewable = ["DECLARED", "UNDER_REVIEW"].includes(String(item.conflict_status || "").toUpperCase());
        if (!reviewable) return <span className="text-[10px] leading-5 text-slate-500">This conflict is not in a reviewable state. No access restoration is inferred from its status.</span>;
        if (!canReviewConflicts) return <span className="text-[10px] leading-5 text-slate-500">You can view this declaration, but your active case assignment does not grant independent conflict-review authority.</span>;
        return <div className="space-y-2"><Field label="Independent reviewer rationale (minimum 16 characters)" value={reviewTarget === conflictId ? reviewRationale : ""} onChange={(value) => { setReviewTarget(conflictId); setReviewRationale(value); }} rows={3} required /><div className="flex flex-wrap gap-2"><IISActionButton type="button" className={secondary} pending={pendingAction === `review-conflict-clear:${conflictId}`} pendingLabel="Clearing conflict…" disabled={busy || reviewTarget !== conflictId || reviewRationale.trim().length < 16} onClick={() => void action(
            () => institutionalInvestigationV2Api.reviewConflict(apiContext, conflictId, { decision: "CLEAR", rationale: reviewRationale }),
            "Conflict cleared by the independent reviewer. Access remains subject to all other case controls.",
            `review-conflict-clear:${conflictId}`,
            "Clearing conflict…",
          )}>Clear conflict</IISActionButton><IISActionButton type="button" className={secondary} pending={pendingAction === `review-conflict-recusal:${conflictId}`} pendingLabel="Recording recusal…" disabled={busy || reviewTarget !== conflictId || reviewRationale.trim().length < 16} onClick={() => void action(
            () => institutionalInvestigationV2Api.reviewConflict(apiContext, conflictId, { decision: "RECUSAL_REQUIRED", rationale: reviewRationale }),
            "Recusal required. The conflict remains access-blocking.",
            `review-conflict-recusal:${conflictId}`,
            "Recording recusal…",
          )}>Require recusal</IISActionButton></div></div>;
      },
    },
  ];

  if (!authorized) return <section className={card}><SectionTitle eyebrow="IIS-03 · Governance & access" title="Case governance is gated by approved authority"/><div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-900">This case has authority status <strong>{formatIISLabel(String(record.authority_status || "PENDING"))}</strong>. Case assignments, conflict administration and investigation planning cannot be used until IIS-02 authority and scope have been independently approved.</div></section>;
  if (loading) return <IISLoadingState label="Loading case assignments and conflict register"/>;
  if (error) { const kind = classifyIISFailure(error); if (kind === "access_denied") return <IISAccessDeniedState title="Governance access denied" error={error}/>; if (kind === "authentication") return <IISAuthenticationState/>; return <IISErrorState message={showError(error)} onRetry={load}/>; }

  return <div className="space-y-5">
    <section className={card}>
      <SectionTitle eyebrow="IIS-03 · Case access" title="Assignments and responsibility" description="Authorization supplies workspace identity and capabilities. IIS case policy independently enforces assignment, role/action, conflict, clearance and case-boundary controls."/>
      <div className="mb-4 rounded-xl border border-blue-100 bg-blue-50 p-3 text-xs leading-5 text-blue-900">Approver is deliberately not assignable here. Authority approver provisioning remains in the Authority & Scope workflow. The first case assignment must establish a Case Manager, subject to the backend bootstrap rules. Workplan Reviewer is limited to submitted workplan review and independent conflict review; it does not receive general review, analysis, evidence or report review authority.</div>
      <form onSubmit={addAssignment} className="rounded-xl border border-slate-200 p-4"><div className="text-sm font-semibold text-slate-900">Assign internal workspace member</div><div className="mt-3 grid gap-3 md:grid-cols-2"><Field label="Internal user ID" value={userId} onChange={(value)=>{setUserId(value);setAssignmentPreflight(null);}} type="number" required/><label className="block"><span className={label}>Case role *</span><select className={input} value={role} onChange={(event)=>{setRole(event.target.value);setAssignmentPreflight(null);}}><option value="CASE_MANAGER">{formatIISLabel("CASE_MANAGER")}</option><option value="CASE_LEAD">{formatIISLabel("CASE_LEAD")}</option><option value="INVESTIGATOR">{formatIISLabel("INVESTIGATOR")}</option><option value="REVIEWER">{formatIISLabel("REVIEWER")}</option><option value="WORKPLAN_REVIEWER">{formatIISLabel("WORKPLAN_REVIEWER")}</option><option value="OBSERVER">{formatIISLabel("OBSERVER")}</option></select></label><label className="block"><span className={label}>Classification clearance *</span><select className={input} value={clearance} onChange={(event)=>{setClearance(event.target.value);setAssignmentPreflight(null);}}><option>INTERNAL</option><option>CONFIDENTIAL</option><option>RESTRICTED</option></select></label><Field label="Assignment reason" value={assignmentReason} onChange={(value)=>{setAssignmentReason(value);setAssignmentPreflight(null);}} rows={3} required/><Field label="Effective at (optional local time)" type="datetime-local" value={effectiveAt} onChange={(value)=>{setEffectiveAt(value);setAssignmentPreflight(null);}}/><Field label="Expires at (optional local time)" type="datetime-local" value={expiresAt} onChange={(value)=>{setExpiresAt(value);setAssignmentPreflight(null);}}/></div><div className="mt-3 flex flex-wrap gap-2"><IISActionButton type="button" className={secondary} pending={pendingAction === "check-eligibility"} pendingLabel="Checking eligibility…" disabled={busy || !userId || assignmentReason.trim().length < 16} onClick={()=>void checkAssignmentEligibility()}>Check eligibility</IISActionButton><IISActionButton type="submit" className={button} pending={pendingAction === "create-assignment"} pendingLabel="Creating assignment…" disabled={busy || assignmentPreflight?.eligible !== true}>Create case assignment</IISActionButton></div>{assignmentPreflight ? <div role="status" aria-live="polite" className={`mt-3 rounded-xl border p-3 text-xs ${assignmentPreflight.eligible === true ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-rose-200 bg-rose-50 text-rose-800"}`}><div className="font-semibold">{assignmentPreflight.eligible === true ? "Assignment prerequisites passed" : "Assignment blocked"}</div>{Array.isArray(assignmentPreflight.checks) ? <ul className="mt-2 list-disc space-y-1 pl-4">{(assignmentPreflight.checks as IISRecordPayload[]).map((check, index)=><li key={`${String(check.check || "check")}-${index}`}>{String(check.check || "Eligibility check")}: {String(check.detail || check.status || "")}</li>)}</ul> : null}</div> : null}</form>
      <div className="mt-4"><SectionTitle eyebrow="Assignment register" title="Assigned investigators and roles" description="Fifty rows are shown per page. Revocation remains an explicit case-governed operation."/><IISRegisterTable rows={assignments} columns={assignmentColumns} rowKey={(item) => String(item.assignment_id)} caption="Case assignment register" emptyText="The first operational assignment should establish a CASE_MANAGER. A CASE_MANAGER is needed before later assignment administration." minWidthClass="min-w-[1150px]" loadedScopeNote="50 per page within the returned authorized assignment result."/></div>
    </section>
    <section className={card}>
      <SectionTitle eyebrow="Conflict declaration" title="Declare a conflict of interest" description="A participant can declare their own conflict. Declared, under-review and recusal statuses remain access-blocking until an independent review clears the conflict."/>
      <form onSubmit={declareConflict} className="space-y-3"><Field label="Conflict type" value={conflictType} onChange={setConflictType} required placeholder="FINANCIAL_INTEREST / PERSONAL_RELATIONSHIP / OTHER"/><Field label="Declaration and relevant context" value={declaration} onChange={setDeclaration} rows={4} required placeholder="Describe the potential conflict and relevant facts."/><IISActionButton type="submit" className={button} pending={pendingAction === "declare-conflict"} pendingLabel="Submitting declaration…" disabled={busy}>Submit conflict declaration</IISActionButton></form>
    </section>
    <section className={card}>
      <SectionTitle eyebrow="Conflict register" title="Conflict review and resolution" description="Review declarations independently. The backend remains authoritative for conflict clearance, access restriction and separation of duties."/>
      <IISRegisterTable rows={conflicts} columns={conflictColumns} rowKey={(item) => String(item.conflict_id)} caption="Conflict declaration register" emptyText="No conflict declarations have been recorded." minWidthClass="min-w-[1100px]" loadedScopeNote="50 per page within the returned authorized conflict result."/>
    </section>
    <StateNotice message={notice} success={success} pending={Boolean(pendingAction)}/>
  </div>;
}
