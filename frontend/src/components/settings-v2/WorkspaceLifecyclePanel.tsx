"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import {
  AlertTriangle,
  ArrowDownToLine,
  ArrowRight,
  CheckCircle2,
  Clock3,
  FileClock,
  LockKeyhole,
  RefreshCw,
  ShieldCheck,
  Workflow,
} from "lucide-react";
import {
  assessWorkspaceLifecycleRequest,
  approveWorkspaceLifecycleRequest,
  createWorkspaceLifecycleRequest,
  executeWorkspaceLifecycleRequest,
  getWorkspaceLifecycleEvents,
  getWorkspaceLifecycleRequest,
  getWorkspaceLifecycleRequests,
  getWorkspaceLifecycleStatus,
  rejectWorkspaceLifecycleRequest,
  type WorkspaceLifecycleAssessment,
  type WorkspaceLifecycleOperationalState,
  type WorkspaceLifecycleRequestDetail,
  type WorkspaceLifecycleRequestSummary,
  type WorkspaceLifecycleRequestType,
  type WorkspaceLifecycleState,
  type WorkspaceLifecycleEvent,
} from "../../lib/workspace-settings-v2-api";

type Props = {
  workspaceId: number;
  formatDate: (value: string | null | undefined) => string;
};

type RequestDraft = {
  request_type: WorkspaceLifecycleRequestType;
  reason_code: string;
  reason_text: string;
  security_alert_id: string;
};

type OutcomeTone = "success" | "warning" | "danger" | "neutral";

const REQUEST_TYPES_BY_STATE: Record<WorkspaceLifecycleOperationalState, WorkspaceLifecycleRequestType[]> = {
  ACTIVE: ["SUSPEND", "QUARANTINE"],
  SUSPENDED: ["RESTORE", "DISPOSITION"],
  QUARANTINED: ["RELEASE_QUARANTINE"],
  DECOMMISSIONED: [],
};

const REQUEST_LABELS: Record<WorkspaceLifecycleRequestType, string> = {
  SUSPEND: "Suspend workspace",
  RESTORE: "Restore workspace",
  QUARANTINE: "Quarantine workspace",
  RELEASE_QUARANTINE: "Release quarantine",
  DISPOSITION: "Logical decommission review",
};

const PRESERVED_DISPLAY_TERMS: Record<string, string> = {
  api: "API",
  id: "ID",
  iis: "IIS",
  sha256: "SHA-256",
  ttl: "TTL",
  v2: "V2",
};

/** Convert internal enum/reason tokens into readable UI text without changing stored values. */
function formatLifecycleCode(value: string | null | undefined, fallback = "Not recorded"): string {
  const normalized = String(value ?? "").trim();
  if (!normalized) return fallback;
  const words = normalized.replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim().split(" ");
  return words.map((word, index) => {
    const lower = word.toLowerCase();
    if (PRESERVED_DISPLAY_TERMS[lower]) return PRESERVED_DISPLAY_TERMS[lower];
    return index === 0
      ? `${lower.charAt(0).toUpperCase()}${lower.slice(1)}`
      : lower;
  }).join(" ");
}

/** Normalize a human-entered reason into the canonical API/audit code format. */
function toCanonicalReasonCode(value: string): string {
  return value
    .normalize("NFKC")
    .trim()
    .replace(/[^A-Za-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .toUpperCase()
    .slice(0, 64);
}

/** Humanize enum-like tokens in user-visible error/detail text only. */
function formatLifecycleDisplayText(value: string): string {
  return value.replace(/\b[A-Za-z0-9]+(?:_[A-Za-z0-9]+)+\b/g, (token) => formatLifecycleCode(token));
}

function formatAssessmentEvidenceForDisplay(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(formatAssessmentEvidenceForDisplay);
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>).map(([key, nested]) => [
        formatLifecycleCode(key),
        formatAssessmentEvidenceForDisplay(nested),
      ]),
    );
  }
  if (typeof value === "string") return formatLifecycleDisplayText(value);
  return value;
}

function errorMessage(error: unknown): string {
  if (error instanceof Error) return formatLifecycleDisplayText(error.message);
  return "The lifecycle operation could not be completed.";
}

function toneForState(value: string): OutcomeTone {
  switch (value.toUpperCase()) {
    case "ACTIVE":
    case "READY":
    case "APPROVED":
    case "EXECUTED":
      return "success";
    case "REVIEW_REQUIRED":
    case "SUSPENDED":
    case "REQUESTED":
    case "ASSESSED":
      return "warning";
    case "BLOCKED":
    case "REJECTED":
    case "QUARANTINED":
      return "danger";
    default:
      return "neutral";
  }
}

function StatusPill({ value }: { value: string }) {
  const tone = toneForState(value);
  const classes: Record<OutcomeTone, string> = {
    success: "border-emerald-200 bg-emerald-50 text-emerald-800",
    warning: "border-amber-200 bg-amber-50 text-amber-800",
    danger: "border-rose-200 bg-rose-50 text-rose-800",
    neutral: "border-slate-200 bg-slate-100 text-slate-700",
  };
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase tracking-wide ${classes[tone]}`}>
      {formatLifecycleCode(value)}
    </span>
  );
}

function parseAssessmentDetails(value: unknown): Record<string, unknown> | null {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  if (typeof value === "string") {
    try {
      const parsed: unknown = JSON.parse(value);
      return parsed && typeof parsed === "object" && !Array.isArray(parsed)
        ? parsed as Record<string, unknown>
        : null;
    } catch {
      return null;
    }
  }
  return null;
}

function latestAssessment(detail: WorkspaceLifecycleRequestDetail | null): WorkspaceLifecycleAssessment | null {
  if (!detail?.assessments.length) return null;
  const ordered = [...detail.assessments].sort((a, b) => a.assessment_number - b.assessment_number);
  return ordered.length ? ordered[ordered.length - 1] : null;
}

function shortId(value: string): string {
  return value.length > 18 ? `${value.slice(0, 8)}…${value.slice(-6)}` : value;
}

function ActionButton({
  children,
  onClick,
  disabled = false,
  danger = false,
}: {
  children: ReactNode;
  onClick: () => void;
  disabled?: boolean;
  danger?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={`inline-flex items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-xs font-semibold shadow-sm transition disabled:cursor-not-allowed disabled:opacity-40 ${danger ? "border border-rose-200 bg-white text-rose-700 hover:bg-rose-50" : "bg-slate-950 text-white hover:bg-slate-800"}`}
    >
      {children}
    </button>
  );
}

export default function WorkspaceLifecyclePanel({ workspaceId, formatDate }: Props) {
  const [status, setStatus] = useState<WorkspaceLifecycleState | null>(null);
  const [events, setEvents] = useState<WorkspaceLifecycleEvent[]>([]);
  const [requests, setRequests] = useState<WorkspaceLifecycleRequestSummary[]>([]);
  const [detail, setDetail] = useState<WorkspaceLifecycleRequestDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [requestDraft, setRequestDraft] = useState<RequestDraft>({
    request_type: "SUSPEND",
    reason_code: "OPERATOR_REQUEST",
    reason_text: "",
    security_alert_id: "",
  });
  const [actionReason, setActionReason] = useState("");

  const availableRequestTypes = useMemo(
    () => status ? REQUEST_TYPES_BY_STATE[status.operational_state] ?? [] : [],
    [status],
  );

  useEffect(() => {
    if (!availableRequestTypes.includes(requestDraft.request_type)) {
      setRequestDraft((current) => ({ ...current, request_type: availableRequestTypes[0] ?? "SUSPEND" }));
    }
  }, [availableRequestTypes, requestDraft.request_type]);

  const loadLifecycle = useCallback(async (requestId: string | null = null, quiet = false) => {
    if (!quiet) setLoading(true);
    else setRefreshing(true);
    setError(null);
    try {
      const [nextStatus, eventResult, requestResult] = await Promise.all([
        getWorkspaceLifecycleStatus(workspaceId),
        getWorkspaceLifecycleEvents(workspaceId),
        getWorkspaceLifecycleRequests(workspaceId),
      ]);
      setStatus(nextStatus);
      setEvents(eventResult.events ?? []);
      setRequests(requestResult.requests ?? []);

      if (requestId) {
        const nextDetail = await getWorkspaceLifecycleRequest(workspaceId, requestId);
        setDetail(nextDetail);
      } else {
        setDetail(null);
      }
    } catch (loadError) {
      setError(errorMessage(loadError));
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    void loadLifecycle();
  }, [loadLifecycle]);

  async function runAction(actionKey: string, action: () => Promise<unknown>, successMessage: string) {
    if (!detail || actionReason.trim().length < 12) return;
    setBusyAction(actionKey);
    setError(null);
    setNotice(null);
    try {
      await action();
      setNotice(successMessage);
      await loadLifecycle(detail.request.request_id, true);
      setActionReason("");
    } catch (actionError) {
      setError(errorMessage(actionError));
      await loadLifecycle(detail.request.request_id, true);
    } finally {
      setBusyAction(null);
    }
  }

  async function submitNewRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!status || !availableRequestTypes.includes(requestDraft.request_type)) return;
    if (requestDraft.reason_code.trim().length < 3 || requestDraft.reason_text.trim().length < 12) return;
    const needsAlert = requestDraft.request_type === "QUARANTINE" || requestDraft.request_type === "RELEASE_QUARANTINE";
    const alertId = requestDraft.security_alert_id.trim();
    if (needsAlert && (!/^[1-9][0-9]*$/.test(alertId))) {
      setError("A positive integrity alert ID is required for this request type.");
      return;
    }

    setBusyAction("create");
    setError(null);
    setNotice(null);
    try {
      const created = await createWorkspaceLifecycleRequest(workspaceId, {
        request_type: requestDraft.request_type,
        expected_state_version: status.state_version,
        reason_code: toCanonicalReasonCode(requestDraft.reason_code),
        reason_text: requestDraft.reason_text.trim(),
        idempotency_key: crypto.randomUUID(),
        ...(needsAlert ? { security_alert_id: Number(alertId) } : {}),
      });
      setNotice("Lifecycle request recorded. Assessment, approval and execution remain separate controlled operations.");
      setRequestDraft((current) => ({ ...current, reason_text: "", security_alert_id: "" }));
      await loadLifecycle(created.request_id ?? null, true);
    } catch (createError) {
      setError(errorMessage(createError));
      await loadLifecycle();
    } finally {
      setBusyAction(null);
    }
  }

  async function openRequest(requestId: string) {
    setError(null);
    setNotice(null);
    setBusyAction(`read:${requestId}`);
    try {
      setDetail(await getWorkspaceLifecycleRequest(workspaceId, requestId));
    } catch (readError) {
      setError(errorMessage(readError));
    } finally {
      setBusyAction(null);
    }
  }

  const selectedRequest = detail?.request ?? null;
  const assessment = latestAssessment(detail);
  const canAssess = selectedRequest !== null && (
    selectedRequest.status === "REQUESTED"
    || (selectedRequest.request_type === "DISPOSITION" && selectedRequest.status === "REVIEW_REQUIRED")
  );
  const canApprove = selectedRequest?.status === "ASSESSED" && assessment?.outcome === "READY";
  const canReject = selectedRequest?.status === "ASSESSED";
  const canExecute = selectedRequest?.status === "APPROVED";

  if (loading && !status) {
    return <div role="status" className="mt-7 rounded-xl border border-slate-200 bg-slate-50 p-5 text-xs text-slate-500">Loading canonical workspace lifecycle state and request history…</div>;
  }

  return (
    <div className="mt-7 space-y-6">
      {error ? (
        <div role="alert" className="flex items-start gap-3 rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs leading-5 text-rose-800">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" />
          <div className="min-w-0 flex-1">{error}</div>
          <button type="button" onClick={() => void loadLifecycle(detail?.request.request_id ?? null, true)} className="shrink-0 font-semibold underline">Retry</button>
        </div>
      ) : null}
      {notice ? (
        <div role="status" className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-xs text-emerald-800">
          <CheckCircle2 size={15} />{notice}
        </div>
      ) : null}

      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div className="flex items-start gap-3">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-100 text-slate-700"><Workflow size={19} /></span>
            <div>
              <h3 className="text-sm font-semibold text-slate-950">Canonical lifecycle state</h3>
              <p className="mt-1 text-xs leading-5 text-slate-600">Read directly from the workspace lifecycle state register. State changes are made only through the controlled lifecycle operations.</p>
            </div>
          </div>
          <button type="button" onClick={() => void loadLifecycle(detail?.request.request_id ?? null, true)} disabled={refreshing} className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-[11px] font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
            <RefreshCw size={13} className={refreshing ? "animate-spin" : ""} />Refresh state
          </button>
        </div>
        {status ? (
          <div className="mt-5 grid gap-3 sm:grid-cols-3">
            <div className="rounded-lg border border-slate-200 p-3">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">Operational state</p>
              <div className="mt-2"><StatusPill value={status.operational_state} /></div>
            </div>
            <div className="rounded-lg border border-slate-200 p-3">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">State version</p>
              <p className="mt-2 text-lg font-semibold tabular-nums text-slate-950">{status.state_version}</p>
            </div>
            <div className="rounded-lg border border-slate-200 p-3">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">Last lifecycle update</p>
              <p className="mt-2 text-xs font-semibold text-slate-800">{formatDate(status.updated_at)}</p>
            </div>
          </div>
        ) : null}
        {status ? (
          <div className="mt-4 rounded-lg bg-slate-50 p-3 text-xs leading-5 text-slate-600">
            <span className="font-semibold text-slate-800">Last recorded reason · </span>
            {formatLifecycleCode(status.last_reason_code)}{status.last_reason_text ? ` — ${status.last_reason_text}` : ""}
          </div>
        ) : null}
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="flex items-start gap-3">
          <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-slate-100 text-slate-700"><FileClock size={17} /></span>
          <div>
            <h3 className="text-sm font-semibold text-slate-950">Request a lifecycle operation</h3>
            <p className="mt-1 text-xs leading-5 text-slate-600">A request records intent only. Assessment, independent approval and execution are distinct operations with server-side authorization and separation-of-duties checks.</p>
          </div>
        </div>

        {status && availableRequestTypes.length > 0 ? (
          <form onSubmit={submitNewRequest} className="mt-5 space-y-4">
            <div className="grid gap-4 md:grid-cols-2">
              <div>
                <label htmlFor="wlc-request-type" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Operation</label>
                <select id="wlc-request-type" value={requestDraft.request_type} onChange={(event) => setRequestDraft((current) => ({ ...current, request_type: event.target.value as WorkspaceLifecycleRequestType, security_alert_id: "" }))} disabled={busyAction !== null} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs text-slate-900 disabled:bg-slate-100">
                  {availableRequestTypes.map((requestType) => <option key={requestType} value={requestType}>{REQUEST_LABELS[requestType]}</option>)}
                </select>
                <p className="mt-1.5 text-[10px] leading-4 text-slate-500">Expected state version · {status.state_version}. The server rejects stale requests.</p>
              </div>
              <div>
                <label htmlFor="wlc-reason-code" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Reason</label>
                <input id="wlc-reason-code" value={formatLifecycleCode(requestDraft.reason_code, "")} onChange={(event) => setRequestDraft((current) => ({ ...current, reason_code: toCanonicalReasonCode(event.target.value) }))} minLength={3} maxLength={64} required disabled={busyAction !== null} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs text-slate-900 disabled:bg-slate-100" pattern="[A-Za-z0-9][A-Za-z0-9 .-]*" aria-describedby="wlc-reason-code-help" />
                <p id="wlc-reason-code-help" className="mt-1.5 text-[10px] leading-4 text-slate-500">Use a readable reason. The system stores its canonical audit code automatically.</p>
              </div>
            </div>
            {requestDraft.request_type === "QUARANTINE" || requestDraft.request_type === "RELEASE_QUARANTINE" ? (
              <div>
                <label htmlFor="wlc-security-alert-id" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Integrity alert ID</label>
                <input id="wlc-security-alert-id" type="number" min={1} step={1} value={requestDraft.security_alert_id} onChange={(event) => setRequestDraft((current) => ({ ...current, security_alert_id: event.target.value }))} required disabled={busyAction !== null} className="w-full max-w-xs rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs text-slate-900 disabled:bg-slate-100" />
                <p className="mt-1.5 text-[10px] text-slate-500">The alert must belong to this workspace and satisfy the server-side quarantine policy.</p>
              </div>
            ) : null}
            <div>
              <label htmlFor="wlc-request-reason" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Justification</label>
              <textarea id="wlc-request-reason" value={requestDraft.reason_text} onChange={(event) => setRequestDraft((current) => ({ ...current, reason_text: event.target.value }))} minLength={12} maxLength={2000} rows={3} required disabled={busyAction !== null} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs leading-5 text-slate-900 disabled:bg-slate-100" placeholder="Provide the business reason and scope for this lifecycle request." />
            </div>
            <div className="flex flex-col gap-3 border-t border-slate-100 pt-4 sm:flex-row sm:items-center sm:justify-between">
              <p className="text-[10px] leading-4 text-slate-500">A unique idempotency key is generated for each submission. No workspace records or memberships are deleted.</p>
              <button type="submit" disabled={busyAction !== null || requestDraft.reason_code.trim().length < 3 || requestDraft.reason_text.trim().length < 12} className="inline-flex items-center justify-center gap-2 rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40">
                <ArrowRight size={14} />{busyAction === "create" ? "Submitting request…" : "Submit lifecycle request"}
              </button>
            </div>
          </form>
        ) : (
          <div className="mt-5 rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs leading-5 text-slate-600">
            {status?.operational_state === "DECOMMISSIONED"
              ? "This workspace has been decommissioned. The lifecycle panel is read-only."
              : "No lifecycle request type is available for the current state. Contact an authorized lifecycle operator if a recovery or review operation is required."}
          </div>
        )}
      </section>

      {status?.operational_state === "SUSPENDED" ? (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4">
          <div className="flex items-start gap-3">
            <AlertTriangle size={17} className="mt-0.5 shrink-0 text-amber-700" />
            <div>
              <p className="text-xs font-semibold text-amber-950">Logical decommission is not physical deletion</p>
              <p className="mt-1 text-xs leading-5 text-amber-900">A logical decommission review can only be assessed against authoritative dependency evidence. If evidence is incomplete, unresolved or stale, the request remains in review or becomes blocked. A successful operation only transitions a suspended workspace to decommissioned; workspace records, memberships, evidence, claims, audit history and provider relationships are preserved. No archive execution, hard delete, cascade or Billing V2 / Entitlements V2 mutation is performed.</p>
            </div>
          </div>
        </div>
      ) : null}

      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="flex items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-950">Lifecycle requests</h3>
            <p className="mt-1 text-xs text-slate-500">{requests.length} request record{requests.length === 1 ? "" : "s"} returned for this workspace.</p>
          </div>
          <span className="text-[10px] text-slate-500">Newest first</span>
        </div>
        {requests.length ? (
          <div className="mt-4 divide-y divide-slate-100 rounded-lg border border-slate-200">
            {requests.map((request) => (
              <div key={request.request_id} className={`flex flex-col gap-3 p-4 sm:flex-row sm:items-center ${detail?.request.request_id === request.request_id ? "bg-slate-50" : "bg-white"}`}>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="text-xs font-semibold text-slate-900">{REQUEST_LABELS[request.request_type] ?? formatLifecycleCode(request.request_type)}</p>
                    <StatusPill value={request.status} />
                  </div>
                  <p className="mt-1 font-mono text-[10px] text-slate-500">{shortId(request.request_id)} · expected state version {request.expected_state_version}</p>
                  <p className="mt-1 text-[11px] leading-5 text-slate-600">{request.reason_text}</p>
                  <p className="mt-1 text-[10px] text-slate-500">Requested · {formatDate(request.created_at)} · Actor ID {request.requested_by_user_id}</p>
                </div>
                <button type="button" onClick={() => void openRequest(request.request_id)} disabled={busyAction !== null} className="inline-flex shrink-0 items-center justify-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-[11px] font-semibold text-slate-700 hover:bg-white disabled:opacity-40">
                  {busyAction === `read:${request.request_id}` ? "Loading…" : "Open record"}<ArrowRight size={13} />
                </button>
              </div>
            ))}
          </div>
        ) : (
          <div className="mt-4 rounded-lg border border-dashed border-slate-300 p-5 text-center text-xs text-slate-500">No lifecycle requests have been recorded for this workspace.</div>
        )}
      </section>

      {detail && selectedRequest ? (
        <section className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
            <div>
              <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Selected request record</p>
              <h3 className="mt-1 text-sm font-semibold text-slate-950">{REQUEST_LABELS[selectedRequest.request_type] ?? formatLifecycleCode(selectedRequest.request_type)}</h3>
              <p className="mt-1 font-mono text-[10px] text-slate-500">{selectedRequest.request_id}</p>
            </div>
            <StatusPill value={selectedRequest.status} />
          </div>

          <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg bg-slate-50 p-3"><p className="text-[10px] text-slate-500">Expected version</p><p className="mt-1 text-sm font-semibold text-slate-900">{selectedRequest.expected_state_version}</p></div>
            <div className="rounded-lg bg-slate-50 p-3"><p className="text-[10px] text-slate-500">Requested by</p><p className="mt-1 text-sm font-semibold text-slate-900">User {selectedRequest.requested_by_user_id}</p></div>
            <div className="rounded-lg bg-slate-50 p-3"><p className="text-[10px] text-slate-500">Assessments</p><p className="mt-1 text-sm font-semibold text-slate-900">{detail.assessments.length}</p></div>
            <div className="rounded-lg bg-slate-50 p-3"><p className="text-[10px] text-slate-500">Approvals</p><p className="mt-1 text-sm font-semibold text-slate-900">{detail.approvals.length}</p></div>
          </div>

          {assessment ? (
            <div className="mt-4 rounded-lg border border-slate-200 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div><p className="text-xs font-semibold text-slate-900">Latest assessment · #{assessment.assessment_number}</p><p className="mt-1 text-[10px] text-slate-500">Assessed by user {assessment.assessed_by_user_id} · {formatDate(assessment.created_at)}</p></div>
                <StatusPill value={assessment.outcome} />
              </div>
              {parseAssessmentDetails(assessment.details_json) ? (
                <details className="mt-3">
                  <summary className="cursor-pointer text-[11px] font-semibold text-slate-700">View assessment evidence details</summary>
                  <pre className="mt-2 max-h-72 overflow-auto rounded-lg bg-slate-950 p-3 text-[10px] leading-4 text-slate-100">{JSON.stringify(formatAssessmentEvidenceForDisplay(parseAssessmentDetails(assessment.details_json)), null, 2)}</pre>
                </details>
              ) : null}
            </div>
          ) : null}

          {detail.approvals.length ? (
            <div className="mt-4 space-y-2">
              <h4 className="text-xs font-semibold text-slate-900">Approval record</h4>
              {detail.approvals.map((approval) => (
                <div key={approval.approval_id} className="rounded-lg border border-slate-200 p-3">
                  <div className="flex flex-wrap items-center gap-2"><StatusPill value={approval.decision} /><span className="text-[10px] text-slate-500">Approver user {approval.approver_user_id} · {formatDate(approval.created_at)}</span></div>
                  <p className="mt-2 text-[11px] leading-5 text-slate-700">{approval.reason_text}</p>
                  {approval.dependency_snapshot_sha256 ? <p className="mt-2 break-all font-mono text-[9px] text-slate-500">Evidence SHA-256 · {approval.dependency_snapshot_sha256}</p> : null}
                  {approval.approved_state_version ? <p className="mt-1 text-[10px] text-slate-500">Approved state version · {approval.approved_state_version}</p> : null}
                </div>
              ))}
            </div>
          ) : null}

          {(canAssess || canApprove || canReject || canExecute) ? (
            <div className="mt-5 border-t border-slate-100 pt-5">
              <label htmlFor="wlc-action-reason" className="mb-1.5 block text-[11px] font-semibold text-slate-700">Reason for next operation</label>
              <textarea id="wlc-action-reason" value={actionReason} onChange={(event) => setActionReason(event.target.value)} minLength={12} maxLength={2000} rows={2} disabled={busyAction !== null} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs leading-5 text-slate-900 disabled:bg-slate-100" placeholder="Record the reason for this assessment, decision or execution." />
              <div className="mt-3 flex flex-wrap gap-2">
                {canAssess ? <ActionButton onClick={() => void runAction("assess", () => assessWorkspaceLifecycleRequest(workspaceId, selectedRequest.request_id, { reason_text: actionReason.trim() }), "Assessment operation completed. Review the latest result before any decision.")} disabled={actionReason.trim().length < 12 || busyAction !== null}><ShieldCheck size={13} />{busyAction === "assess" ? "Assessing…" : "Assess dependencies"}</ActionButton> : null}
                {canApprove ? <ActionButton onClick={() => void runAction("approve", () => approveWorkspaceLifecycleRequest(workspaceId, selectedRequest.request_id, { decision: "APPROVED", reason_text: actionReason.trim() }), "Approval operation submitted. Review the persisted approval record.")} disabled={actionReason.trim().length < 12 || busyAction !== null}><CheckCircle2 size={13} />Approve READY assessment</ActionButton> : null}
                {canReject ? <ActionButton danger onClick={() => void runAction("reject", () => rejectWorkspaceLifecycleRequest(workspaceId, selectedRequest.request_id, { decision: "REJECTED", reason_text: actionReason.trim() }), "Request rejected and recorded.")} disabled={actionReason.trim().length < 12 || busyAction !== null}>Reject request</ActionButton> : null}
                {canExecute ? <ActionButton onClick={() => void runAction("execute", () => executeWorkspaceLifecycleRequest(workspaceId, selectedRequest.request_id, { reason_text: actionReason.trim() }), "Execution operation returned. Verify the canonical state and event history.")} disabled={actionReason.trim().length < 12 || busyAction !== null}><ArrowDownToLine size={13} />{busyAction === "execute" ? "Executing…" : "Execute approved operation"}</ActionButton> : null}
              </div>
              {selectedRequest.request_type === "DISPOSITION" && assessment?.outcome !== "READY" ? <p className="mt-3 text-[10px] leading-5 text-amber-800">Approval is unavailable because the latest disposition assessment is not READY. New evidence must be collected and reassessed; the UI cannot override this gate.</p> : null}
              <p className="mt-3 text-[10px] leading-5 text-slate-500">The backend enforces requester / approver / executor separation, route authorization, current state version and evidence revalidation. The buttons do not grant privileges.</p>
            </div>
          ) : null}
        </section>
      ) : null}

      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="flex items-center gap-2"><Clock3 size={16} className="text-slate-500" /><h3 className="text-sm font-semibold text-slate-950">Immutable lifecycle event history</h3></div>
        <p className="mt-1 text-xs leading-5 text-slate-500">The most recent 50 state and lifecycle events are shown. Historical event records are not editable from Settings.</p>
        {events.length ? (
          <ol className="mt-4 space-y-3">
            {events.map((event) => (
              <li key={event.event_id} className="flex gap-3">
                <span className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-slate-100 text-slate-600"><LockKeyhole size={13} /></span>
                <div className="min-w-0 flex-1 border-b border-slate-100 pb-3">
                  <div className="flex flex-wrap items-center gap-2"><p className="text-xs font-semibold text-slate-900">{formatLifecycleCode(event.event_type)}</p><span className="text-[10px] text-slate-500">Version {event.state_version}</span></div>
                  <p className="mt-1 text-[11px] leading-5 text-slate-600">{event.from_state ? `${formatLifecycleCode(event.from_state)} → ` : ""}{event.to_state ? formatLifecycleCode(event.to_state) : "No state transition"} · {formatLifecycleCode(event.reason_code)}</p>
                  {event.reason_text ? <p className="mt-1 text-[11px] leading-5 text-slate-500">{event.reason_text}</p> : null}
                  <p className="mt-1 text-[10px] text-slate-400">{formatDate(event.created_at)} · {formatLifecycleCode(event.actor_kind)}{event.actor_user_id ? ` · user ${event.actor_user_id}` : ""}</p>
                </div>
              </li>
            ))}
          </ol>
        ) : (
          <div className="mt-4 rounded-lg border border-dashed border-slate-300 p-5 text-center text-xs text-slate-500">No lifecycle events were returned for this workspace.</div>
        )}
      </section>

      <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
        <div className="flex items-start gap-3"><ShieldCheck size={17} className="mt-0.5 shrink-0 text-slate-600" /><div>
          <p className="text-xs font-semibold text-slate-800">Preservation and commercial boundaries</p>
          <p className="mt-1 text-[11px] leading-5 text-slate-600">Workspace lifecycle operations never provide physical deletion, database cascade, archive execution or commercial account management. Memberships, audit history, evidence, claims, investigation records and provider relationships remain preserved. Billing V2 and Entitlements V2 remain outside this control surface.</p>
        </div></div>
      </div>
    </div>
  );
}
