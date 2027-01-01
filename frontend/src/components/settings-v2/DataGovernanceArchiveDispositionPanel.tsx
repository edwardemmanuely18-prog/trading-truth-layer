"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  createDataGovernanceDispositionRequest,
  decideDataGovernanceDisposition,
  getDataGovernanceArchive,
  getDataGovernanceArchives,
  getDataGovernanceDisposition,
  getDataGovernanceDispositionEligibility,
  getDataGovernanceDispositions,
  type DataGovernanceArchive,
  type DataGovernanceAuditEvent,
  type DataGovernanceDisposition,
  type DataGovernanceDispositionEligibility,
  type DataGovernanceOverview,
} from "../../lib/workspace-data-governance-v2-api";

type Permissions = DataGovernanceOverview["permissions"];
type ArchiveDetail = DataGovernanceArchive & { events?: DataGovernanceAuditEvent[] };
type DispositionDetail = DataGovernanceDisposition & { events?: DataGovernanceAuditEvent[] };

const ARCHIVE_STATUSES = ["PREPARING", "ARCHIVED_UNVERIFIED", "VERIFIED", "RECONCILIATION_REQUIRED"] as const;
const DISPOSITION_STATUSES = ["PENDING_APPROVAL", "APPROVED", "REJECTED", "EXECUTION_BLOCKED", "REVALIDATION_REQUIRED", "EXECUTED", "CANCELLED"] as const;

function pretty(value: string | null | undefined): string {
  return value ? value.toLowerCase().replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase()) : "—";
}

function utc(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "UTC",
  }).format(date) + " UTC";
}

function HashValue({ value }: { value: string | null | undefined }) {
  return <span className="break-all font-mono text-[10px] text-slate-600">{value || "—"}</span>;
}

function EventHistory({ events, title }: { events: DataGovernanceAuditEvent[]; title: string }) {
  return (
    <section className="mt-4 rounded-lg border border-slate-200 p-3">
      <h5 className="text-xs font-semibold text-slate-900">{title}</h5>
      {events.length ? (
        <ol className="mt-3 space-y-3">
          {events.map((event) => (
            <li key={event.event_id} className="border-l-2 border-slate-200 pl-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-[11px] font-semibold text-slate-800">{event.sequence_number}. {pretty(event.event_type)}</span>
                <time className="text-[10px] text-slate-500">{utc(event.created_at)}</time>
              </div>
              <p className="mt-1 break-all text-[10px] text-slate-500">Actor {event.actor_user_id} · SHA-256 <HashValue value={event.event_sha256}/></p>
            </li>
          ))}
        </ol>
      ) : <p className="mt-2 text-[11px] text-slate-500">No immutable events are recorded.</p>}
    </section>
  );
}

export default function DataGovernanceArchiveDispositionPanel({
  workspaceId,
  permissions,
}: {
  workspaceId: number;
  permissions: Permissions;
}) {
  const [archives, setArchives] = useState<DataGovernanceArchive[]>([]);
  const [dispositions, setDispositions] = useState<DataGovernanceDisposition[]>([]);
  const [archivePage, setArchivePage] = useState<{ has_more: boolean; next_offset: number | null; offset: number } | null>(null);
  const [dispositionPage, setDispositionPage] = useState<{ has_more: boolean; next_offset: number | null; offset: number } | null>(null);
  const [archiveOffset, setArchiveOffset] = useState(0);
  const [dispositionOffset, setDispositionOffset] = useState(0);
  const loadSequence = useRef(0);
  const activeWorkspaceId = useRef(workspaceId);
  activeWorkspaceId.current = workspaceId;
  const [archiveFilter, setArchiveFilter] = useState("");
  const [dispositionFilter, setDispositionFilter] = useState("");
  const [archiveDetail, setArchiveDetail] = useState<ArchiveDetail | null>(null);
  const [eligibility, setEligibility] = useState<DataGovernanceDispositionEligibility | null>(null);
  const [dispositionDetail, setDispositionDetail] = useState<DispositionDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [requestReason, setRequestReason] = useState("");
  const [legalBasisType, setLegalBasisType] = useState<"LAW" | "REGULATION" | "COURT_ORDER" | "CONTRACT" | "INSTITUTIONAL_POLICY" | "OTHER">("INSTITUTIONAL_POLICY");
  const [legalBasisReference, setLegalBasisReference] = useState("");
  const [decisionReason, setDecisionReason] = useState("");

  const load = useCallback(async () => {
    const sequence = ++loadSequence.current;
    setLoading(true);
    setError(null);
    try {
      const [archiveResult, dispositionResult] = await Promise.all([
        getDataGovernanceArchives(workspaceId, archiveFilter || undefined, undefined, 50, archiveOffset),
        getDataGovernanceDispositions(workspaceId, dispositionFilter || undefined, 50, dispositionOffset),
      ]);
      if (sequence !== loadSequence.current || activeWorkspaceId.current !== workspaceId) return;
      if (archiveResult.workspace_id !== workspaceId || dispositionResult.workspace_id !== workspaceId) {
        throw new Error("Data Governance register returned a different workspace.");
      }
      setArchives(archiveResult.items);
      setDispositions(dispositionResult.items);
      setArchivePage(archiveResult.pagination);
      setDispositionPage(dispositionResult.pagination);
    } catch (err) {
      if (sequence === loadSequence.current && activeWorkspaceId.current === workspaceId) {
        setError(err instanceof Error ? err.message : "Unable to load archive and disposition registers.");
      }
    } finally {
      if (sequence === loadSequence.current && activeWorkspaceId.current === workspaceId) setLoading(false);
    }
  }, [workspaceId, archiveFilter, dispositionFilter, archiveOffset, dispositionOffset]);

  useEffect(() => {
    setArchives([]);
    setDispositions([]);
    setArchivePage(null);
    setDispositionPage(null);
    setArchiveOffset(0);
    setDispositionOffset(0);
    setArchiveDetail(null);
    setEligibility(null);
    setDispositionDetail(null);
    setError(null);
    setNotice(null);
    setRequestReason("");
    setLegalBasisReference("");
    setDecisionReason("");
    setBusy(false);
    loadSequence.current += 1;
  }, [workspaceId]);

  useEffect(() => { void load(); }, [load]);

  async function openArchive(archiveId: string) {
    setBusy(true);
    setError(null);
    setEligibility(null);
    try {
      const [detail, review] = await Promise.all([
        getDataGovernanceArchive(workspaceId, archiveId),
        getDataGovernanceDispositionEligibility(workspaceId, archiveId),
      ]);
      if (activeWorkspaceId.current !== workspaceId) return;
      if (detail.workspace_id !== workspaceId || review.workspace_id !== workspaceId) {
        throw new Error("Archive detail returned a different workspace.");
      }
      setArchiveDetail(detail);
      setEligibility(review);
      setRequestReason("");
      setLegalBasisReference("");
    } catch (err) {
      if (activeWorkspaceId.current === workspaceId) {
        setError(err instanceof Error ? err.message : "Unable to load archive review.");
      }
    } finally {
      if (activeWorkspaceId.current === workspaceId) setBusy(false);
    }
  }

  async function openDisposition(dispositionId: string) {
    setBusy(true);
    setError(null);
    try {
      const detail = await getDataGovernanceDisposition(workspaceId, dispositionId);
      if (activeWorkspaceId.current !== workspaceId) return;
      if (detail.workspace_id !== workspaceId) throw new Error("Disposition detail returned a different workspace.");
      setDispositionDetail(detail);
      setDecisionReason("");
    } catch (err) {
      if (activeWorkspaceId.current === workspaceId) {
        setError(err instanceof Error ? err.message : "Unable to load disposition review history.");
      }
    } finally {
      if (activeWorkspaceId.current === workspaceId) setBusy(false);
    }
  }

  async function submitRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!archiveDetail || !eligibility?.eligible_for_review || !permissions.request_disposition) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const created = await createDataGovernanceDispositionRequest(workspaceId, {
        archive_id: archiveDetail.archive_id,
        idempotency_key: "settings-dg10-" + crypto.randomUUID(),
        request_reason: requestReason.trim(),
        legal_basis_type: legalBasisType,
        legal_basis_reference: legalBasisReference.trim(),
      });
      if (activeWorkspaceId.current !== workspaceId) return;
      await load();
      await openDisposition(created.disposition_id);
      if (activeWorkspaceId.current === workspaceId) {
        setNotice("Disposition request recorded. No source record was deleted or changed.");
      }
    } catch (err) {
      if (activeWorkspaceId.current === workspaceId) {
        setError(err instanceof Error ? err.message : "Unable to create the disposition review request.");
      }
    } finally {
      if (activeWorkspaceId.current === workspaceId) setBusy(false);
    }
  }

  async function rejectRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!dispositionDetail || dispositionDetail.status !== "PENDING_APPROVAL" || !permissions.decide_disposition) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await decideDataGovernanceDisposition(
        workspaceId,
        dispositionDetail.disposition_id,
        "REJECT",
        decisionReason.trim(),
      );
      if (activeWorkspaceId.current !== workspaceId) return;
      await load();
      await openDisposition(dispositionDetail.disposition_id);
      if (activeWorkspaceId.current === workspaceId) {
        setNotice("Independent rejection recorded in the disposition event history.");
      }
    } catch (err) {
      if (activeWorkspaceId.current === workspaceId) {
        setError(err instanceof Error ? err.message : "Unable to record the disposition decision.");
      }
    } finally {
      if (activeWorkspaceId.current === workspaceId) setBusy(false);
    }
  }

  const attempts = (dispositionDetail?.events ?? []).filter((event) =>
    ["EXECUTION_BLOCKED", "REVALIDATION_REQUIRED", "EXECUTED"].includes(event.event_type),
  );

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-slate-950">Archive register and controlled disposition · DG-09 / DG-10</h3>
          <p className="mt-1 text-xs leading-5 text-slate-500">Workspace-scoped archive inventory, disposition decisions and immutable execution-attempt events. Source record keys are never displayed; only fingerprints are shown.</p>
        </div>
        <button type="button" onClick={() => void load()} disabled={loading || busy} className="rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 disabled:opacity-50">Refresh registers</button>
      </div>
      {error ? <p role="alert" className="mt-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">{error}</p> : null}
      {notice ? <p role="status" className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800">{notice}</p> : null}

      <div className="mt-5 grid gap-5 xl:grid-cols-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-xs font-semibold text-slate-900">DG-09 · Archive register ({archives.length})</h4>
            <select aria-label="Filter archives by status" value={archiveFilter} onChange={(event) => { setArchiveOffset(0); setArchiveFilter(event.target.value); }} className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-[11px]">
              <option value="">All archive statuses</option>
              {ARCHIVE_STATUSES.map((status) => <option key={status} value={status}>{pretty(status)}</option>)}
            </select>
          </div>
          <div className="mt-3 space-y-2">
            {archives.map((item) => (
              <button type="button" key={item.archive_id} onClick={() => void openArchive(item.archive_id)} className={"w-full rounded-lg border p-3 text-left " + (archiveDetail?.archive_id === item.archive_id ? "border-slate-900 bg-slate-50" : "border-slate-200 hover:bg-slate-50")}>
                <span className="flex flex-wrap items-center justify-between gap-2 text-xs font-semibold text-slate-900"><span>{item.record_type_code} · {pretty(item.archive_status)}</span><span className="text-[10px] font-normal text-slate-500">{utc(item.created_at)}</span></span>
                <span className="mt-1 block text-[10px] text-slate-500">{item.source_relation} · Inventory {pretty(item.inventory_consistency)}</span>
              </button>
            ))}
            {!loading && archives.length === 0 ? <p className="rounded-lg bg-slate-50 p-3 text-[11px] text-slate-500">No archive records match this workspace and filter.</p> : null}
            {archivePage ? <div className="flex items-center justify-between gap-2 pt-2 text-[10px] text-slate-500"><span>Showing {archivePage.offset + 1}–{archivePage.offset + archives.length} of {archivePage.has_more ? "more than " : ""}{archivePage.has_more ? archivePage.offset + archives.length + 1 : archivePage.offset + archives.length} records</span><div className="flex gap-2"><button type="button" disabled={loading || archiveOffset === 0} onClick={() => setArchiveOffset((value) => Math.max(0, value - 50))} className="rounded border border-slate-300 px-2 py-1 disabled:opacity-40">Previous</button><button type="button" disabled={loading || !archivePage.has_more} onClick={() => setArchiveOffset(archivePage.next_offset ?? archiveOffset + 50)} className="rounded border border-slate-300 px-2 py-1 disabled:opacity-40">Next</button></div></div> : null}
          </div>
        </div>

        <div className="min-w-0">
          <h4 className="text-xs font-semibold text-slate-900">Archive detail and eligibility</h4>
          {archiveDetail ? (
            <div className="mt-3 rounded-lg border border-slate-200 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2"><p className="text-xs font-semibold text-slate-900">{archiveDetail.record_type_code} · {pretty(archiveDetail.archive_status)}</p><button type="button" onClick={() => { setArchiveDetail(null); setEligibility(null); }} className="text-[11px] underline">Close</button></div>
              <dl className="mt-3 grid gap-2 text-[10px] sm:grid-cols-2">
                <div><dt className="text-slate-500">Archive ID</dt><dd className="break-all font-mono">{archiveDetail.archive_id}</dd></div>
                <div><dt className="text-slate-500">Source fingerprint (SHA-256)</dt><dd><HashValue value={archiveDetail.source_record_key_sha256}/></dd></div>
                <div><dt className="text-slate-500">Evaluation fingerprint</dt><dd><HashValue value={archiveDetail.evaluation_sha256}/></dd></div>
                <div><dt className="text-slate-500">Source artifact</dt><dd className="break-all font-mono">{archiveDetail.source_artifact_id} · v{archiveDetail.source_artifact_version}</dd></div>
                <div><dt className="text-slate-500">Archive manifest</dt><dd><HashValue value={archiveDetail.archive_manifest_sha256}/></dd></div>
                <div><dt className="text-slate-500">Inventory consistency</dt><dd>{pretty(archiveDetail.inventory_consistency)}</dd></div>
                <div><dt className="text-slate-500">Verified at</dt><dd>{utc(archiveDetail.verified_at)}</dd></div>
                <div><dt className="text-slate-500">Created at</dt><dd>{utc(archiveDetail.created_at)}</dd></div>
              </dl>
              <p className="mt-3 rounded-lg bg-slate-50 p-3 text-[10px] leading-5 text-slate-600">{eligibility ? (eligibility.eligible_for_review ? "This verified archive currently satisfies the review prerequisite checks." : "Review is blocked by one or more current eligibility checks.") : "Checking current retention, archive and preservation-hold eligibility…"}</p>
              {eligibility?.blockers.length ? <ul className="mt-2 list-disc space-y-1 pl-5 text-[10px] text-amber-800">{eligibility.blockers.map((blocker) => <li key={blocker}>{pretty(blocker)}</li>)}</ul> : null}
              <EventHistory events={archiveDetail.events ?? []} title="Immutable archive event history"/>
              {permissions.request_disposition && eligibility?.eligible_for_review ? (
                <form onSubmit={submitRequest} className="mt-4 space-y-3 border-t border-slate-200 pt-4">
                  <h5 className="text-xs font-semibold text-slate-900">Request independent disposition review</h5>
                  <p className="text-[10px] leading-5 text-slate-500">A request creates a review record only. It does not authorize source mutation. Approval remains unavailable until a code-bound source-specific executor is registered.</p>
                  <label className="block text-[10px] font-medium text-slate-700">Request reason<textarea required minLength={10} maxLength={2000} value={requestReason} onChange={(event) => setRequestReason(event.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-xs"/></label>
                  <div className="grid gap-2 sm:grid-cols-2">
                    <label className="block text-[10px] font-medium text-slate-700">Legal basis<select value={legalBasisType} onChange={(event) => setLegalBasisType(event.target.value as typeof legalBasisType)} className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-xs"><option value="LAW">Law</option><option value="REGULATION">Regulation</option><option value="COURT_ORDER">Court order</option><option value="CONTRACT">Contract</option><option value="INSTITUTIONAL_POLICY">Institutional policy</option><option value="OTHER">Other</option></select></label>
                    <label className="block text-[10px] font-medium text-slate-700">Legal basis reference<input required minLength={3} maxLength={300} value={legalBasisReference} onChange={(event) => setLegalBasisReference(event.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-xs"/></label>
                  </div>
                  <button type="submit" disabled={busy || requestReason.trim().length < 10 || legalBasisReference.trim().length < 3} className="rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white disabled:opacity-40">{busy ? "Recording…" : "Record disposition request"}</button>
                </form>
              ) : null}
            </div>
          ) : <p className="mt-3 rounded-lg bg-slate-50 p-3 text-[11px] text-slate-500">Select an archive to inspect its evidence, integrity inventory and current disposition eligibility.</p>}
        </div>
      </div>

      <div className="mt-7 border-t border-slate-200 pt-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-xs font-semibold text-slate-900">DG-10 · Disposition review and execution-attempt history ({dispositions.length})</h4>
          <select aria-label="Filter dispositions by status" value={dispositionFilter} onChange={(event) => { setDispositionOffset(0); setDispositionFilter(event.target.value); }} className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-[11px]">
            <option value="">All disposition statuses</option>
            {DISPOSITION_STATUSES.map((status) => <option key={status} value={status}>{pretty(status)}</option>)}
          </select>
        </div>
        <div className="mt-3 grid gap-4 xl:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
          <div className="space-y-2">
            {dispositions.map((item) => (
              <button type="button" key={item.disposition_id} onClick={() => void openDisposition(item.disposition_id)} className={"w-full rounded-lg border p-3 text-left " + (dispositionDetail?.disposition_id === item.disposition_id ? "border-slate-900 bg-slate-50" : "border-slate-200 hover:bg-slate-50")}>
                <span className="flex flex-wrap justify-between gap-2 text-xs font-semibold text-slate-900"><span>{item.record_type_code} · {pretty(item.status)}</span><span className="text-[10px] font-normal text-slate-500">{utc(item.created_at)}</span></span>
                <span className="mt-1 block break-all text-[10px] text-slate-500">Request {item.disposition_id}</span>
              </button>
            ))}
            {!loading && dispositions.length === 0 ? <p className="rounded-lg bg-slate-50 p-3 text-[11px] text-slate-500">No disposition requests match this workspace and filter.</p> : null}
            {dispositionPage ? <div className="flex items-center justify-between gap-2 pt-2 text-[10px] text-slate-500"><span>Showing {dispositionPage.offset + 1}–{dispositionPage.offset + dispositions.length} of {dispositionPage.has_more ? "more than " : ""}{dispositionPage.has_more ? dispositionPage.offset + dispositions.length + 1 : dispositionPage.offset + dispositions.length} records</span><div className="flex gap-2"><button type="button" disabled={loading || dispositionOffset === 0} onClick={() => setDispositionOffset((value) => Math.max(0, value - 50))} className="rounded border border-slate-300 px-2 py-1 disabled:opacity-40">Previous</button><button type="button" disabled={loading || !dispositionPage.has_more} onClick={() => setDispositionOffset(dispositionPage.next_offset ?? dispositionOffset + 50)} className="rounded border border-slate-300 px-2 py-1 disabled:opacity-40">Next</button></div></div> : null}
          </div>
          <div className="min-w-0">
            {dispositionDetail ? (
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="flex flex-wrap items-start justify-between gap-2"><div><h5 className="text-xs font-semibold text-slate-900">Disposition review · {pretty(dispositionDetail.status)}</h5><p className="mt-1 break-all text-[10px] text-slate-500">{dispositionDetail.disposition_id}</p></div><button type="button" onClick={() => setDispositionDetail(null)} className="text-[11px] underline">Close</button></div>
                <dl className="mt-3 grid gap-2 text-[10px] sm:grid-cols-2">
                  <div><dt className="text-slate-500">Archive</dt><dd className="break-all font-mono">{dispositionDetail.archive_id}</dd></div>
                  <div><dt className="text-slate-500">Source fingerprint</dt><dd><HashValue value={dispositionDetail.source_record_key_sha256}/></dd></div>
                  <div><dt className="text-slate-500">Requested by</dt><dd>{dispositionDetail.requested_by_user_id}</dd></div>
                  <div><dt className="text-slate-500">Decided by</dt><dd>{dispositionDetail.decided_by_user_id ?? "—"}</dd></div>
                  <div><dt className="text-slate-500">Decision</dt><dd>{pretty(dispositionDetail.decision_value)}</dd></div>
                  <div><dt className="text-slate-500">Approval expiry</dt><dd>{utc(dispositionDetail.approval_expires_at)}</dd></div>
                  <div><dt className="text-slate-500">Execution receipt</dt><dd><HashValue value={dispositionDetail.execution_receipt_sha256}/></dd></div>
                  <div><dt className="text-slate-500">Affected rows</dt><dd>{dispositionDetail.affected_rows ?? "—"}</dd></div>
                </dl>
                <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[10px] leading-5 text-amber-900">Source execution is disabled. No compiled source-specific adapter is registered; this Settings experience has no source-delete control.</p>
                {attempts.length ? <EventHistory events={attempts} title="Execution-attempt history"/> : <div className="mt-4 rounded-lg border border-slate-200 p-3"><h5 className="text-xs font-semibold">Execution-attempt history</h5><p className="mt-1 text-[10px] text-slate-500">No execution or revalidation attempt events have been recorded.</p></div>}
                <EventHistory events={dispositionDetail.events ?? []} title="Complete immutable disposition event history"/>
                {permissions.decide_disposition && dispositionDetail.status === "PENDING_APPROVAL" ? (
                  <form onSubmit={rejectRequest} className="mt-4 border-t border-slate-200 pt-4">
                    <h5 className="text-xs font-semibold text-slate-900">Independent review decision</h5>
                    <p className="mt-1 text-[10px] leading-5 text-slate-500">Approval is unavailable while no source-specific executor is code-bound. A reviewer may reject the request with a recorded reason.</p>
                    <label className="mt-2 block text-[10px] font-medium text-slate-700">Rejection reason<textarea required minLength={5} maxLength={1000} value={decisionReason} onChange={(event) => setDecisionReason(event.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-xs"/></label>
                    <button type="submit" disabled={busy || decisionReason.trim().length < 5} className="mt-2 rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-800 disabled:opacity-40">{busy ? "Recording…" : "Reject disposition request"}</button>
                  </form>
                ) : null}
              </div>
            ) : <p className="rounded-lg bg-slate-50 p-3 text-[11px] text-slate-500">Select a disposition request to review independent decisions and immutable execution-attempt events.</p>}
          </div>
        </div>
      </div>
      {!permissions.read ? <p className="mt-4 text-[10px] text-slate-500">Read access is restricted. The backend will enforce workspace authorization for all requests.</p> : null}
    </section>
  );
}
