"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { useParams } from "next/navigation";
import {
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  FileText,
  Fingerprint,
  RefreshCw,
  ShieldCheck,
  ShieldQuestion,
} from "lucide-react";

import Navbar from "../../../../components/Navbar";
import { useWorkspaceTime } from "../../../../components/WorkspaceTimeProvider";
import {
  closeAssuranceCase,
  createAssuranceReportSnapshot,
  decideAssuranceDisposition,
  getAssuranceCase,
  getAssuranceReportSnapshot,
  listAssuranceCases,
  listAssuranceReportSnapshots,
  openAssuranceCase,
  proposeAssuranceDisposition,
  submitAssuranceReview,
  verifyAssuranceCaseIntegrity,
  type AssuranceCaseBundle,
  type AssuranceCaseSummary,
  type AssuranceEvent,
  type AssuranceIntegrityResult,
  type AssuranceReportSummary,
  type AssuranceReportDetail,
} from "../../../../lib/artifact-integrity-assurance-api";

const PAGE_SIZE = 25;

type Feedback = { kind: "success" | "error" | "info"; message: string };

function messageFromError(error: unknown): string {
  if (error instanceof Error && error.message.trim()) return error.message;
  return "The request could not be completed. Refresh the case before retrying; the server may have received the previous request.";
}

function idempotencyKey(prefix: string): string {
  return `${prefix}-${window.crypto.randomUUID()}`;
}

function shortHash(value: unknown): string {
  if (typeof value !== "string" || !value) return "—";
  return value.length > 28 ? `${value.slice(0, 18)}…${value.slice(-8)}` : value;
}

function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function eventValue(event: AssuranceEvent, key: string): unknown {
  return event.event_payload_json?.[key];
}

export default function InstitutionalAssurancePage() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);
  const { timezone, locale } = useWorkspaceTime();

  const [cases, setCases] = useState<AssuranceCaseSummary[]>([]);
  const [totalCases, setTotalCases] = useState(0);
  const [offset, setOffset] = useState(0);
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null);
  const [bundle, setBundle] = useState<AssuranceCaseBundle | null>(null);
  const [loadingCases, setLoadingCases] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [integrity, setIntegrity] = useState<AssuranceIntegrityResult | null>(null);
  const [reportDetail, setReportDetail] = useState<AssuranceReportDetail | null>(null);

  const [sourceRunId, setSourceRunId] = useState("");
  const [reviewDecision, setReviewDecision] = useState("CONCUR");
  const [reviewRationale, setReviewRationale] = useState("");
  const [reviewAssessment, setReviewAssessment] = useState("");
  const [findingId, setFindingId] = useState("");
  const [dispositionCode, setDispositionCode] = useState("ACCEPT_RISK");
  const [dispositionRationale, setDispositionRationale] = useState("");
  const [decisionRationale, setDecisionRationale] = useState("");
  const [closeOutcome, setCloseOutcome] = useState("ASSURANCE_WITH_RESERVATIONS");
  const [closeRationale, setCloseRationale] = useState("");
  const [reportType, setReportType] = useState("INTERIM_ASSURANCE");
  const [reportCommentary, setReportCommentary] = useState("");
  const [reportItems, setReportItems] = useState<AssuranceReportSummary[]>([]);

  const validWorkspace = Number.isSafeInteger(workspaceId) && workspaceId > 0;
  const formatDate = useCallback((value: unknown) => {
    if (typeof value !== "string" || !value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    return new Intl.DateTimeFormat(locale, {
      dateStyle: "medium",
      timeStyle: "short",
      timeZoneName: "short",
      timeZone: timezone,
    }).format(date);
  }, [timezone, locale]);

  const loadCaseDetail = useCallback(async (caseId: string) => {
    setLoadingDetail(true);
    setIntegrity(null);
    setReportDetail(null);
    try {
      const [nextBundle, reportList] = await Promise.all([
        getAssuranceCase(workspaceId, caseId),
        listAssuranceReportSnapshots(workspaceId, caseId),
      ]);
      if (nextBundle.case.assurance_case_id !== caseId) {
        throw new Error("The API returned an assurance case that does not match the selected case.");
      }
      if (Number(nextBundle.case.workspace_id) !== workspaceId) {
        throw new Error("The assurance response does not match the requested workspace. Data remains hidden.");
      }
      if (!nextBundle.event_chain_verified || !nextBundle.finding_snapshot_verified) {
        throw new Error("The case source or event chain was not verified. The detail view is withheld.");
      }
      setBundle(nextBundle);
      setCloseOutcome(nextBundle.case.source_result_status === "LIMITED" ? "LIMITED_CLOSED" : "ASSURANCE_WITH_RESERVATIONS");
      setDispositionCode(nextBundle.case.source_result_status === "LIMITED" ? "ESCALATE" : "ACCEPT_RISK");
      setReportType(nextBundle.current_lifecycle_state === "CLOSED"
        ? (nextBundle.case.source_result_status === "LIMITED" ? "LIMITED_ASSURANCE" : "FINAL_ASSURANCE")
        : "INTERIM_ASSURANCE");
      if (reportList.workspace_id !== workspaceId || reportList.assurance_case_id !== caseId ||
          reportList.report_storage_status !== "IMMUTABLE_JSON_SNAPSHOTS_ONLY") {
        throw new Error("The report list does not match the selected workspace, case, or immutable-storage contract.");
      }
      setReportItems(reportList.items);
      setFindingId((current) =>
        nextBundle.findings.some((item) => item.finding_id === current)
          ? current
          : nextBundle.findings[0]?.finding_id ?? "",
      );
      return true;
    } catch (error) {
      setBundle(null);
      setReportItems([]);
      setFeedback({ kind: "error", message: messageFromError(error) });
      return false;
    } finally {
      setLoadingDetail(false);
    }
  }, [workspaceId]);

  const loadCases = useCallback(async (requestedOffset = 0, preferredCaseId?: string | null) => {
    setLoadingCases(true);
    try {
      const response = await listAssuranceCases(workspaceId, PAGE_SIZE, requestedOffset);
      if (response.workspace_id !== workspaceId || response.items.length > PAGE_SIZE) {
        throw new Error("The assurance case page does not match the requested workspace or page bounds.");
      }
      setCases(response.items);
      setTotalCases(response.total);
      setOffset(requestedOffset);
      const preferred = preferredCaseId && response.items.some((item) => item.assurance_case_id === preferredCaseId)
        ? preferredCaseId
        : response.items[0]?.assurance_case_id ?? null;
      setSelectedCaseId(preferred);
      if (preferred) {
        const detailLoaded = await loadCaseDetail(preferred);
        if (detailLoaded) setFeedback(null);
        return detailLoaded;
      }
      setBundle(null);
      setReportItems([]);
      setIntegrity(null);
      setReportDetail(null);
      setFeedback(null);
      return true;
    } catch (error) {
      setCases([]);
      setTotalCases(0);
      setSelectedCaseId(null);
      setBundle(null);
      setReportItems([]);
      setIntegrity(null);
      setReportDetail(null);
      setFeedback({ kind: "error", message: messageFromError(error) });
      return false;
    } finally {
      setLoadingCases(false);
    }
  }, [workspaceId, loadCaseDetail]);

  useEffect(() => {
    if (!validWorkspace) {
      setLoadingCases(false);
      setFeedback({ kind: "error", message: "The workspace identifier is invalid. Open Institutional Assurance from a valid workspace." });
      return;
    }
    void loadCases(0, null);
  }, [validWorkspace, loadCases]);

  const refreshCurrent = useCallback(async () => {
    if (!validWorkspace) return;
    await loadCases(offset, selectedCaseId);
  }, [validWorkspace, loadCases, offset, selectedCaseId]);

  async function runOperation(label: string, operation: () => Promise<unknown>, caseId = selectedCaseId): Promise<boolean> {
    if (!caseId) return false;
    setBusy(true);
    setFeedback(null);
    try {
      await operation();
      const refreshed = await loadCases(offset, caseId);
      if (!refreshed) {
        setFeedback({
          kind: "error",
          message: `${label} was accepted by the server, but the refreshed case state could not be verified. Refresh before attempting another action; do not repeat the submission blindly.`,
        });
        return true;
      }
      setFeedback({ kind: "success", message: `${label} recorded. The immutable case ledger has been refreshed and verified.` });
      return true;
    } catch (error) {
      setFeedback({
        kind: "error",
        message: `${messageFromError(error)} Refresh the case before retrying; do not assume an interrupted response means the operation failed.`,
      });
      await loadCaseDetail(caseId).catch(() => undefined);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function handleOpenCase(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const runId = sourceRunId.trim();
    if (!runId) return;
    setBusy(true);
    setFeedback(null);
    try {
      const receipt = await openAssuranceCase(workspaceId, {
        reconciliation_run_id: runId,
        idempotency_key: idempotencyKey("assurance-open"),
      });
      setSourceRunId("");
      const refreshed = await loadCases(0, receipt.assurance_case_id);
      setFeedback(refreshed
        ? { kind: "success", message: "Assurance case opened against the exact B4.2 reconciliation run and its source/event snapshot was verified." }
        : { kind: "error", message: "The server accepted case creation, but the returned case could not be verified. Refresh the case list before attempting another submission." });
    } catch (error) {
      setFeedback({ kind: "error", message: `${messageFromError(error)} Confirm the source run UUID and refresh the case list before retrying.` });
    } finally {
      setBusy(false);
    }
  }

  async function handleReview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!bundle || reviewRationale.trim().length < 16 || !reviewAssessment.trim()) return;
    const succeeded = await runOperation("Independent review", () => submitAssuranceReview(workspaceId, bundle.case.assurance_case_id, {
      decision: reviewDecision,
      rationale: reviewRationale.trim(),
      assessment: { reviewer_assessment: reviewAssessment.trim() },
      idempotency_key: idempotencyKey("assurance-review"),
    }));
    if (succeeded) {
      setReviewRationale("");
      setReviewAssessment("");
    }
  }

  async function handlePropose(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!bundle || !findingId || dispositionRationale.trim().length < 16) return;
    const succeeded = await runOperation("Disposition proposal", () => proposeAssuranceDisposition(workspaceId, bundle.case.assurance_case_id, {
      finding_id: findingId,
      disposition_code: dispositionCode,
      rationale: dispositionRationale.trim(),
      idempotency_key: idempotencyKey("assurance-disposition"),
    }));
    if (succeeded) setDispositionRationale("");
  }

  async function handleDecision(proposalEventId: string, decision: "APPROVE" | "REJECT") {
    if (!bundle || decisionRationale.trim().length < 16) return;
    const succeeded = await runOperation(`Disposition ${decision.toLowerCase()}`, () => decideAssuranceDisposition(
      workspaceId,
      bundle.case.assurance_case_id,
      proposalEventId,
      {
        decision,
        rationale: decisionRationale.trim(),
        idempotency_key: idempotencyKey(`assurance-${decision.toLowerCase()}`),
      },
    ));
    if (succeeded) setDecisionRationale("");
  }

  async function handleClose(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!bundle || closeRationale.trim().length < 16) return;
    const succeeded = await runOperation("Case closure", () => closeAssuranceCase(workspaceId, bundle.case.assurance_case_id, {
      outcome: closeOutcome,
      rationale: closeRationale.trim(),
      idempotency_key: idempotencyKey("assurance-close"),
    }));
    if (succeeded) setCloseRationale("");
  }

  async function handleCreateReport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!bundle) return;
    const succeeded = await runOperation("Assurance report snapshot", () => createAssuranceReportSnapshot(
      workspaceId,
      bundle.case.assurance_case_id,
      {
        report_type: reportType,
        report_body: reportCommentary.trim() ? { commentary: reportCommentary.trim() } : {},
        idempotency_key: idempotencyKey("assurance-report"),
      },
    ));
    if (succeeded) setReportCommentary("");
  }

  async function handleIntegrityCheck() {
    if (!bundle) return;
    setBusy(true);
    setFeedback(null);
    try {
      const result = await verifyAssuranceCaseIntegrity(workspaceId, bundle.case.assurance_case_id);
      if (result.workspace_id !== workspaceId || result.assurance_case_id !== bundle.case.assurance_case_id ||
          result.integrity_status !== "VERIFIED" || !result.event_chain_verified ||
          !result.finding_snapshot_verified || result.automatic_object_disposition !== false) {
        throw new Error("The integrity response failed its workspace, case, or non-disposition contract.");
      }
      setIntegrity(result);
      setFeedback({ kind: "success", message: "The server verified the exact source snapshot and complete assurance event chain." });
    } catch (error) {
      setIntegrity(null);
      setFeedback({ kind: "error", message: messageFromError(error) });
    } finally {
      setBusy(false);
    }
  }

  async function handleOpenReport(reportId: string) {
    if (!bundle) return;
    setBusy(true);
    setReportDetail(null);
    try {
      const result = await getAssuranceReportSnapshot(workspaceId, bundle.case.assurance_case_id, reportId);
      if (result.workspace_id !== workspaceId || result.assurance_case_id !== bundle.case.assurance_case_id ||
          result.pdf_rendered !== false || result.artifact_integrity_registered !== false ||
          result.report_body_classification !== "AUTHOR_SUPPLIED_COMMENTARY_NOT_EVIDENCE") {
        throw new Error("The report response failed its source-binding or reporting-boundary checks.");
      }
      setReportDetail(result);
    } catch (error) {
      setFeedback({ kind: "error", message: messageFromError(error) });
    } finally {
      setBusy(false);
    }
  }

  const pendingProposals = useMemo(() => {
    if (!bundle) return [];
    const decisions = new Set(
      bundle.events
        .filter((item) => item.event_type === "DISPOSITION_APPROVED" || item.event_type === "DISPOSITION_REJECTED")
        .map((item) => item.related_event_id)
        .filter((value): value is string => Boolean(value)),
    );
    return bundle.events.filter((item) => item.event_type === "DISPOSITION_PROPOSED" && !decisions.has(item.event_id));
  }, [bundle]);

  if (!validWorkspace) {
    return <div className="min-h-screen bg-slate-50 p-8 text-sm text-slate-700">Invalid workspace context.</div>;
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <Navbar workspaceId={workspaceId} />
      <main className="mx-auto max-w-7xl px-5 py-8 sm:px-6 lg:px-8">
        <header className="mb-7 flex flex-col gap-4 border-b border-slate-200 pb-6 md:flex-row md:items-end md:justify-between">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-400">Evidence Registry · Artifact Integrity V2</div>
            <h1 className="mt-2 text-3xl font-bold tracking-tight text-slate-950">Institutional Assurance</h1>
            <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">
              Govern independent review and controlled dispositions against an exact B4.2 reconciliation snapshot. Every displayed case detail is returned only after server-side source and event-chain verification.
            </p>
          </div>
          <button type="button" onClick={() => void refreshCurrent()} disabled={loadingCases || busy}
            className="inline-flex items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 shadow-sm disabled:opacity-50">
            <RefreshCw className={`h-4 w-4 ${loadingCases ? "animate-spin" : ""}`} /> Refresh
          </button>
        </header>

        <section className="mb-6 rounded-2xl border border-amber-200 bg-amber-50 px-5 py-4">
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-700" />
            <div>
              <h2 className="text-sm font-semibold text-amber-950">Operational boundary</h2>
              <p className="mt-1 text-sm leading-6 text-amber-900">
                This workspace creates immutable canonical JSON report snapshots only. PDF rendering and preserved Artifact Integrity report-object registration are not available in this release. Assurance actions never delete, repair, relocate, rebind, or change retention on source objects.
              </p>
            </div>
          </div>
        </section>

        {feedback && (
          <div role="status" aria-live="polite" className={`mb-6 rounded-xl border px-4 py-3 text-sm ${feedback.kind === "success" ? "border-emerald-200 bg-emerald-50 text-emerald-900" : feedback.kind === "error" ? "border-red-200 bg-red-50 text-red-900" : "border-slate-200 bg-slate-50 text-slate-800"}`}>
            {feedback.message}
          </div>
        )}

        <section className="mb-7 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-5 w-5 text-slate-700" />
            <h2 className="text-base font-semibold text-slate-950">Open assurance case</h2>
          </div>
          <p className="mt-1 max-w-3xl text-sm leading-6 text-slate-600">
            Enter the exact UUID of a completed B4.2 reconciliation run visible in this workspace. The server rechecks source scope, evidence status and the complete finding snapshot before creating a case.
          </p>
          <form onSubmit={handleOpenCase} className="mt-4 flex flex-col gap-3 sm:flex-row">
            <input value={sourceRunId} onChange={(event) => setSourceRunId(event.target.value)} placeholder="B4.2 reconciliation run UUID" aria-label="B4.2 reconciliation run UUID"
              className="min-w-0 flex-1 rounded-xl border border-slate-300 px-3 py-2.5 font-mono text-sm text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200" />
            <button type="submit" disabled={busy || sourceRunId.trim().length < 36}
              className="rounded-xl bg-slate-950 px-5 py-2.5 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40">Open case</button>
          </form>
          <p className="mt-2 text-xs text-slate-500">Case opening requires the existing Authorization V2 evidence-registry operating grant. A workspace or actor ID is never supplied in the request body.</p>
        </section>

        <div className="grid gap-6 lg:grid-cols-[340px_minmax(0,1fr)]">
          <aside className="space-y-4">
            <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
              <div className="flex items-center justify-between border-b border-slate-200 px-4 py-4">
                <div>
                  <h2 className="text-sm font-semibold text-slate-950">Assurance cases</h2>
                  <p className="mt-1 text-xs text-slate-500">{totalCases.toLocaleString()} in this workspace</p>
                </div>
                <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-600">{PAGE_SIZE} / page</span>
              </div>
              {loadingCases ? <div className="p-6 text-sm text-slate-500">Loading assurance cases…</div> : cases.length === 0 ? (
                <div className="p-6 text-sm leading-6 text-slate-500">No assurance cases are recorded in this workspace. Open a case using an eligible B4.2 reconciliation run above.</div>
              ) : (
                <div className="divide-y divide-slate-100">
                  {cases.map((item) => (
                    <button key={item.assurance_case_id} type="button" onClick={() => { setSelectedCaseId(item.assurance_case_id); void loadCaseDetail(item.assurance_case_id); }}
                      className={`w-full px-4 py-4 text-left transition hover:bg-slate-50 ${selectedCaseId === item.assurance_case_id ? "bg-slate-100" : "bg-white"}`}>
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold uppercase tracking-wide text-slate-700">{item.source_result_status}</span>
                        <span className="text-[11px] text-slate-500">{item.source_finding_count} findings</span>
                      </div>
                      <div className="mt-2 break-all font-mono text-xs font-semibold text-slate-900">{item.assurance_case_id}</div>
                      <div className="mt-2 text-xs text-slate-500">Opened {formatDate(item.opened_at)}</div>
                    </button>
                  ))}
                </div>
              )}
              <div className="flex items-center justify-between border-t border-slate-200 px-4 py-3">
                <button type="button" onClick={() => void loadCases(Math.max(0, offset - PAGE_SIZE), selectedCaseId)} disabled={offset <= 0 || loadingCases}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-slate-600 disabled:opacity-30"><ChevronLeft className="h-4 w-4" /> Previous</button>
                <span className="text-[11px] text-slate-500">{totalCases === 0 ? 0 : offset + 1}–{Math.min(offset + cases.length, totalCases)} of {totalCases}</span>
                <button type="button" onClick={() => void loadCases(offset + PAGE_SIZE, null)} disabled={offset + PAGE_SIZE >= totalCases || loadingCases}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-slate-600 disabled:opacity-30">Next <ChevronRight className="h-4 w-4" /></button>
              </div>
            </section>
          </aside>

          <section className="min-w-0 space-y-5">
            {loadingDetail ? <div className="rounded-2xl border border-slate-200 bg-white p-8 text-sm text-slate-500">Verifying the selected case, B4.2 finding snapshot, review ledger and event chain…</div> : !bundle ? (
              <div className="rounded-2xl border border-dashed border-slate-300 bg-white px-6 py-16 text-center">
                <ShieldQuestion className="mx-auto h-9 w-9 text-slate-400" />
                <h2 className="mt-3 text-base font-semibold text-slate-900">Select an assurance case</h2>
                <p className="mx-auto mt-2 max-w-lg text-sm leading-6 text-slate-500">Case details remain hidden until the API returns a verified source snapshot and complete event chain.</p>
              </div>
            ) : (
              <>
                <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                  <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-800">Source and event chain verified</span>
                        <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${bundle.case.source_result_status === "LIMITED" ? "bg-amber-100 text-amber-900" : "bg-slate-100 text-slate-700"}`}>{bundle.case.source_result_status}</span>
                        <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-700">{bundle.current_lifecycle_state}</span>
                      </div>
                      <h2 className="mt-3 break-all font-mono text-lg font-semibold text-slate-950">{bundle.case.assurance_case_id}</h2>
                      <p className="mt-1 text-sm text-slate-600">Exact B4.2 run: <span className="font-mono text-xs">{bundle.case.reconciliation_run_id}</span></p>
                    </div>
                    <button type="button" onClick={() => void handleIntegrityCheck()} disabled={busy}
                      className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 disabled:opacity-50"><Fingerprint className="h-4 w-4" /> Verify integrity</button>
                  </div>
                  <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                    <Metric label="Source findings" value={bundle.case.source_finding_count} />
                    <Metric label="Independent reviews" value={bundle.reviews.length} />
                    <Metric label="Event-chain records" value={bundle.events.length} />
                    <Metric label="Report versions" value={bundle.reports.length} />
                  </div>
                  <div className="mt-4 grid gap-3 sm:grid-cols-2">
                    <HashCard label="Reconciliation digest" value={String(bundle.case.source_reconciliation_digest_sha256)} />
                    <HashCard label="Finding snapshot" value={String(bundle.case.source_finding_snapshot_sha256)} />
                  </div>
                  {integrity && <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-900">Integrity verification confirmed: {integrity.event_count} events, {integrity.review_count} reviews, {integrity.report_count} reports; automatic object disposition is disabled.</div>}
                </section>

                <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                  <h3 className="text-sm font-semibold text-slate-950">Source findings</h3>
                  <p className="mt-1 text-xs leading-5 text-slate-500">These are immutable finding references copied from the exact reconciliation snapshot. Proposal actions append governance events; they do not modify source findings.</p>
                  {bundle.findings.length === 0 ? <p className="mt-4 text-sm text-slate-500">This reconciliation contains no findings.</p> : (
                    <div className="mt-4 space-y-2">
                      {bundle.findings.map((finding) => (
                        <div key={finding.finding_id} className="rounded-xl border border-slate-200 p-3">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="text-sm font-semibold text-slate-900">{finding.finding_code}</div>
                            <div className="flex gap-2 text-[11px] font-semibold"><span className="rounded-full bg-slate-100 px-2 py-1 text-slate-700">{finding.severity}</span><span className="rounded-full bg-slate-100 px-2 py-1 text-slate-700">{finding.certainty}</span></div>
                          </div>
                          <div className="mt-1 break-all font-mono text-[11px] text-slate-500">{finding.finding_id}</div>
                          <div className="mt-2 grid gap-2 text-xs text-slate-600 sm:grid-cols-2">
                            <div><span className="text-slate-400">Provider:</span> {finding.provider_id}</div>
                            <div><span className="text-slate-400">Version:</span> {displayValue(finding.version_id)}</div>
                            <div className="break-all sm:col-span-2"><span className="text-slate-400">Object key:</span> {displayValue(finding.object_key)}</div>
                          </div>
                          <details className="mt-2"><summary className="cursor-pointer text-xs font-semibold text-slate-600">Finding detail</summary><pre className="mt-2 max-h-48 overflow-auto rounded-lg bg-slate-50 p-3 text-[11px] text-slate-700">{JSON.stringify(finding.detail, null, 2)}</pre></details>
                        </div>
                      ))}
                    </div>
                  )}
                </section>

                <div className="grid gap-5 xl:grid-cols-2">
                  <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                    <h3 className="text-sm font-semibold text-slate-950">Independent review</h3>
                    <p className="mt-1 text-xs leading-5 text-slate-500">Reviewer identity is derived by Authorization V2. The case opener cannot review their own case.</p>
                    <form onSubmit={handleReview} className="mt-4 space-y-3">
                      <FieldLabel label="Review decision"><select value={reviewDecision} onChange={(event) => setReviewDecision(event.target.value)} className={fieldClass}><option value="CONCUR">Concur</option><option value="CHALLENGE">Challenge</option><option value="INSUFFICIENT_EVIDENCE">Insufficient evidence</option><option value="REQUEST_REASSESSMENT">Request reassessment</option></select></FieldLabel>
                      <FieldLabel label="Rationale (minimum 16 characters)"><textarea value={reviewRationale} onChange={(event) => setReviewRationale(event.target.value)} minLength={16} maxLength={4000} rows={3} required className={fieldClass} /></FieldLabel>
                      <FieldLabel label="Reviewer assessment"><textarea value={reviewAssessment} onChange={(event) => setReviewAssessment(event.target.value)} rows={3} required className={fieldClass} placeholder="Summarize the independent assessment of source scope, integrity and evidence sufficiency." /></FieldLabel>
                      <button type="submit" disabled={busy || bundle.current_lifecycle_state === "CLOSED" || reviewRationale.trim().length < 16 || !reviewAssessment.trim()} className={primaryButtonClass}>Record independent review</button>
                    </form>
                    <div className="mt-5 space-y-2 border-t border-slate-100 pt-4">
                      <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Review ledger</div>
                      {bundle.reviews.length === 0 ? <p className="text-xs text-slate-500">No independent reviews recorded.</p> : bundle.reviews.map((review) => (
                        <div key={review.review_id} className="rounded-lg bg-slate-50 p-3 text-xs">
                          <div className="flex justify-between gap-2"><span className="font-semibold text-slate-800">#{review.review_number} · {review.review_decision}</span><span className="text-slate-500">Actor {review.reviewer_user_id}</span></div>
                          <p className="mt-1 text-slate-600">{review.rationale}</p>
                          <p className="mt-1 font-mono text-[10px] text-slate-400">{shortHash(review.review_sha256)}</p>
                        </div>
                      ))}
                    </div>
                  </section>

                  <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                    <h3 className="text-sm font-semibold text-slate-950">Disposition governance</h3>
                    <p className="mt-1 text-xs leading-5 text-slate-500">Proposals and decisions are append-only. Approvers must be independent of the case opener and proposer and have a prior CONCUR review.</p>
                    <form onSubmit={handlePropose} className="mt-4 space-y-3">
                      <FieldLabel label="Source finding"><select value={findingId} onChange={(event) => setFindingId(event.target.value)} required className={fieldClass}><option value="">Select finding</option>{bundle.findings.map((item) => <option key={item.finding_id} value={item.finding_id}>{item.finding_code} · {item.severity} · {item.finding_id.slice(0, 8)}</option>)}</select></FieldLabel>
                      <FieldLabel label="Proposed disposition"><select value={dispositionCode} onChange={(event) => setDispositionCode(event.target.value)} className={fieldClass}>{bundle.case.source_result_status !== "LIMITED" && <><option value="ACCEPT_RISK">Accept risk</option><option value="NO_ACTION_REQUIRED">No action required</option><option value="REMEDIATION_REQUIRED">Remediation required</option></>}<option value="ESCALATE">Escalate</option><option value="EVIDENCE_INSUFFICIENT">Evidence insufficient</option></select></FieldLabel>
                      <FieldLabel label="Proposal rationale (minimum 16 characters)"><textarea value={dispositionRationale} onChange={(event) => setDispositionRationale(event.target.value)} minLength={16} maxLength={4000} rows={3} required className={fieldClass} /></FieldLabel>
                      <button type="submit" disabled={busy || bundle.current_lifecycle_state === "CLOSED" || !findingId || dispositionRationale.trim().length < 16} className={primaryButtonClass}>Submit disposition proposal</button>
                    </form>
                    <div className="mt-5 space-y-3 border-t border-slate-100 pt-4">
                      <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Pending decisions</div>
                      {pendingProposals.length === 0 ? <p className="text-xs text-slate-500">No pending disposition proposals.</p> : pendingProposals.map((proposal) => (
                        <div key={proposal.event_id} className="rounded-lg border border-amber-200 bg-amber-50 p-3">
                          <div className="text-xs font-semibold text-amber-950">Proposal · finding {displayValue(eventValue(proposal, "finding_id"))}</div>
                          <p className="mt-1 text-xs text-amber-900">{displayValue(eventValue(proposal, "disposition_code"))} · {displayValue(eventValue(proposal, "rationale"))}</p>
                          <div className="mt-1 break-all font-mono text-[10px] text-amber-800">Proposal event: {proposal.event_id}</div>
                          <textarea value={decisionRationale} onChange={(event) => setDecisionRationale(event.target.value)} minLength={16} maxLength={4000} rows={2} placeholder="Independent decision rationale (minimum 16 characters)" className="mt-3 w-full rounded-lg border border-amber-300 bg-white px-3 py-2 text-xs text-slate-800" />
                          <div className="mt-2 flex flex-wrap gap-2">
                            <button type="button" onClick={() => void handleDecision(proposal.event_id, "APPROVE")} disabled={busy || bundle.current_lifecycle_state === "CLOSED" || decisionRationale.trim().length < 16} className="rounded-lg bg-slate-950 px-3 py-2 text-xs font-semibold text-white disabled:opacity-40">Approve</button>
                            <button type="button" onClick={() => void handleDecision(proposal.event_id, "REJECT")} disabled={busy || bundle.current_lifecycle_state === "CLOSED" || decisionRationale.trim().length < 16} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 disabled:opacity-40">Reject</button>
                          </div>
                        </div>
                      ))}
                    </div>
                  </section>
                </div>

                <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                  <h3 className="text-sm font-semibold text-slate-950">Controlled case closure</h3>
                  <p className="mt-1 text-xs leading-5 text-slate-500">The server requires an independent review and one approved disposition for every source finding. LIMITED evidence can only close as LIMITED_CLOSED.</p>
                  <form onSubmit={handleClose} className="mt-4 grid gap-3 md:grid-cols-[240px_minmax(0,1fr)_auto] md:items-end">
                    <FieldLabel label="Closure outcome"><select value={closeOutcome} onChange={(event) => setCloseOutcome(event.target.value)} className={fieldClass}>{bundle.case.source_result_status === "LIMITED" ? <option value="LIMITED_CLOSED">Limited closed</option> : <><option value="ASSURANCE_CONFIRMED">Assurance confirmed</option><option value="ASSURANCE_WITH_RESERVATIONS">Assurance with reservations</option></>}</select></FieldLabel>
                    <FieldLabel label="Closure rationale (minimum 16 characters)"><input value={closeRationale} onChange={(event) => setCloseRationale(event.target.value)} minLength={16} maxLength={4000} required className={fieldClass} /></FieldLabel>
                    <button type="submit" disabled={busy || bundle.current_lifecycle_state === "CLOSED" || closeRationale.trim().length < 16} className={primaryButtonClass}>Close case</button>
                  </form>
                  {bundle.case.source_result_status === "LIMITED" && <p className="mt-3 text-xs font-medium text-amber-800">This source is LIMITED. The server will reject confirmed or reservation-based closure outcomes.</p>}
                </section>

                <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                  <div className="flex items-center gap-2"><FileText className="h-4 w-4 text-slate-700" /><h3 className="text-sm font-semibold text-slate-950">Institutional report snapshots</h3></div>
                  <p className="mt-1 text-xs leading-5 text-slate-500">Reports are immutable canonical JSON versions bound to the exact B4.2 source digest and verified event-chain prefix. Author-supplied commentary is never evidence.</p>
                  <form onSubmit={handleCreateReport} className="mt-4 grid gap-3 md:grid-cols-[220px_minmax(0,1fr)_auto] md:items-end">
                    <FieldLabel label="Report type"><select value={reportType} onChange={(event) => setReportType(event.target.value)} className={fieldClass}><option value="INTERIM_ASSURANCE">Interim assurance</option>{bundle.current_lifecycle_state === "CLOSED" && (bundle.case.source_result_status === "LIMITED" ? <option value="LIMITED_ASSURANCE">Limited assurance</option> : <option value="FINAL_ASSURANCE">Final assurance</option>)}</select></FieldLabel>
                    <FieldLabel label="Author commentary (optional, not evidence)"><input value={reportCommentary} onChange={(event) => setReportCommentary(event.target.value)} maxLength={4000} className={fieldClass} placeholder="Contextual commentary for the report snapshot" /></FieldLabel>
                    <button type="submit" disabled={busy || bundle.reviews.length === 0 || (reportType !== "INTERIM_ASSURANCE" && bundle.current_lifecycle_state !== "CLOSED")} className={primaryButtonClass}>Create JSON snapshot</button>
                  </form>
                  <div className="mt-5 space-y-2">
                    {reportItems.length === 0 ? <p className="text-xs text-slate-500">No report versions recorded.</p> : reportItems.map((report) => (
                      <div key={report.report_id} className="flex flex-col gap-2 rounded-xl border border-slate-200 p-3 sm:flex-row sm:items-center sm:justify-between">
                        <div><div className="text-xs font-semibold text-slate-900">Version {report.version_number} · {report.report_type}</div><div className="mt-1 font-mono text-[10px] text-slate-500">{shortHash(report.report_sha256)} · Event #{report.source_event_sequence_number}</div></div>
                        <button type="button" onClick={() => void handleOpenReport(report.report_id)} disabled={busy} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 disabled:opacity-40">Open exact version</button>
                      </div>
                    ))}
                  </div>
                  {reportDetail && <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4"><div className="flex flex-wrap items-center justify-between gap-2"><div className="text-xs font-semibold text-slate-900">Report version {reportDetail.version_number} · {reportDetail.report_type}</div><button type="button" onClick={() => setReportDetail(null)} className="text-xs font-semibold text-slate-500">Close</button></div><div className="mt-2 text-[11px] text-slate-500">SHA-256: {reportDetail.report_sha256}</div><pre className="mt-3 max-h-96 overflow-auto rounded-lg bg-white p-3 text-[11px] leading-5 text-slate-700">{JSON.stringify(reportDetail.report_document, null, 2)}</pre></div>}
                </section>

                <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                  <div className="flex items-center gap-2"><Fingerprint className="h-4 w-4 text-slate-700" /><h3 className="text-sm font-semibold text-slate-950">Append-only event history</h3></div>
                  <p className="mt-1 text-xs leading-5 text-slate-500">Each event is hash-linked to the preceding event. Full-chain verification is performed by the backend before the case bundle is returned.</p>
                  <div className="mt-4 space-y-2">
                    {bundle.events.map((item) => (
                      <div key={item.event_id} className="grid gap-2 rounded-xl border border-slate-200 p-3 sm:grid-cols-[70px_minmax(0,1fr)_minmax(0,1fr)]">
                        <div className="text-xs font-semibold text-slate-700">#{item.sequence_number}</div>
                        <div>
                          <div className="text-xs font-semibold text-slate-900">{item.event_type}</div>
                          <div className="mt-1 text-[10px] text-slate-500">Actor {item.actor_user_id} · {formatDate(item.created_at)}</div>
                          <details className="mt-2"><summary className="cursor-pointer text-[10px] font-semibold text-slate-500">Event payload</summary><pre className="mt-2 max-h-40 overflow-auto rounded-lg bg-slate-50 p-2 text-[10px] text-slate-700">{JSON.stringify(item.event_payload_json, null, 2)}</pre></details>
                        </div>
                        <div className="min-w-0 break-all font-mono text-[10px] text-slate-500">{shortHash(item.event_sha256)}</div>
                      </div>
                    ))}
                  </div>
                </section>
              </>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}

const fieldClass = "w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200";
const primaryButtonClass = "inline-flex items-center justify-center rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40";

function FieldLabel({ label, children }: { label: string; children: ReactNode }) {
  return <label className="block space-y-1.5"><span className="block text-xs font-semibold text-slate-700">{label}</span>{children}</label>;
}

function Metric({ label, value }: { label: string; value: string | number }) {
  return <div className="rounded-xl border border-slate-200 bg-slate-50 p-3"><div className="text-[11px] font-medium text-slate-500">{label}</div><div className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{value}</div></div>;
}

function HashCard({ label, value }: { label: string; value: string }) {
  return <div className="rounded-xl border border-slate-200 p-3"><div className="text-[11px] font-medium text-slate-500">{label}</div><div className="mt-1 break-all font-mono text-[11px] text-slate-800">{shortHash(value)}</div></div>;
}
