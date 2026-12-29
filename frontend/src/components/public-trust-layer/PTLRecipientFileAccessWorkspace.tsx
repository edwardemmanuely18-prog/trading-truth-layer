"use client";

import EntitlementActionGate from "@/components/entitlement/EntitlementActionGate";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clipboard,
  Clock3,
  FileText,
  RefreshCw,
  ShieldCheck,
  ShieldX,
  TicketCheck,
} from "lucide-react";
import {
  issuePTLPrivateReportDistributionGrant,
  listPTLPrivateDistributionEligibleReports,
  listPTLPrivateReportDistributionGrants,
  listPTLRecipientRegistrations,
  revokePTLPrivateReportDistributionGrant,
  type PTLPrivateDistributionEligibleReport,
  type PTLPrivateReportDistributionGrant,
  type PTLPrivateReportDistributionGrantIssue,
  type PTLRecipientRegistration,
} from "@/lib/public-trust-layer-api";

type Props = { workspaceId: number };
type Notice = { tone: "success" | "error"; message: string };

const fieldClass = "mt-1.5 h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-800";
const buttonClass = "inline-flex min-h-9 items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40";
const primaryClass = "inline-flex min-h-9 items-center justify-center gap-2 rounded-lg bg-slate-950 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40";

function isVerifiedAllocator(item: PTLRecipientRegistration): boolean {
  const hasIndependentApprover = item.verified_by_user_id !== null
    && item.verified_by_user_id !== item.created_by_user_id
    && Boolean(item.verified_at);
  const hasEvidenceHash = Boolean(item.evidence_sha256 && /^[0-9a-f]{64}$/.test(item.evidence_sha256));
  const documentedOrRegistryConfirmed = (
    (item.identity_assurance_level === "DOCUMENTED" || item.identity_assurance_level === "REGISTRY_CONFIRMED")
    && item.evidence_source_type === "EVIDENCE_REGISTRY"
    && Boolean(item.evidence_reference)
    && hasEvidenceHash
  );
  const approverAttested = item.identity_assurance_level === "APPROVER_ATTESTED"
    && item.evidence_source_type === "APPROVER_ATTESTATION"
    && Boolean(item.evidence_reference && /^[0-9a-f]{64}$/.test(item.evidence_reference))
    && item.evidence_reference === item.evidence_sha256
    && item.evidence_version === item.version_number
    && hasEvidenceHash
    && item.event_chain_integrity === "VERIFIED"
    && item.event_count > 0;
  return item.audience_class === "ALLOCATOR"
    && item.lifecycle_state === "VERIFIED"
    && hasIndependentApprover
    && (documentedOrRegistryConfirmed || approverAttested)
    && !item.suspended_at
    && !item.revoked_at;
}

function isClearedReport(item: PTLPrivateDistributionEligibleReport): boolean {
  return item.artifact.artifact_type === "ALLOCATOR_DUE_DILIGENCE_REPORT"
    && item.artifact.media_type === "application/pdf"
    && item.artifact.file_name.toLowerCase().endsWith(".pdf")
    && ["CONFIDENTIAL", "RESTRICTED"].includes(item.artifact.classification)
    && item.publication_review.disclosure_review_status === "APPROVED"
    && item.publication_review.publication_authorization_status === "APPROVED"
    && item.publication_review.publication_status === "PUBLISHED"
    && item.aiv2.verification_status === "VERIFIED"
    && item.aiv2.signing_key_trusted_at_issuance === true;
}

function dateLabel(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function grantState(grant: PTLPrivateReportDistributionGrant): "ACTIVE" | "DOWNLOADED" | "REVOKED" | "EXPIRED" {
  if (grant.grant?.consumed) return "DOWNLOADED";
  if (grant.grant?.revoked) return "REVOKED";
  if (!grant.grant || new Date(grant.grant.expires_at).getTime() <= Date.now()) return "EXPIRED";
  return "ACTIVE";
}

function StateBadge({ value }: { value: string }) {
  const tone = value === "ACTIVE" || value === "PUBLISHED" || value === "VERIFIED" || value === "APPROVED"
    ? "border-emerald-200 bg-emerald-50 text-emerald-800"
    : value === "DOWNLOADED"
      ? "border-sky-200 bg-sky-50 text-sky-800"
      : value === "REVOKED" || value === "EXPIRED"
        ? "border-rose-200 bg-rose-50 text-rose-800"
        : "border-slate-200 bg-slate-50 text-slate-700";
  return <span className={`inline-flex rounded-full border px-2 py-1 text-[10px] font-semibold ${tone}`}>{value.replaceAll("_", " ")}</span>;
}

export default function PTLRecipientFileAccessWorkspace({ workspaceId }: Props) {
  const [reports, setReports] = useState<PTLPrivateDistributionEligibleReport[]>([]);
  const [registrations, setRegistrations] = useState<PTLRecipientRegistration[]>([]);
  const [grants, setGrants] = useState<PTLPrivateReportDistributionGrant[]>([]);
  const [selectedReviewId, setSelectedReviewId] = useState("");
  const [selectedRegistrationId, setSelectedRegistrationId] = useState("");
  const [purpose, setPurpose] = useState("Recipient-specific allocator due-diligence distribution.");
  const [validityMinutes, setValidityMinutes] = useState("14");
  const [reportPage, setReportPage] = useState(1);
  const [grantPage, setGrantPage] = useState(1);
  const [revokeReasons, setRevokeReasons] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [issuedCredential, setIssuedCredential] = useState<PTLPrivateReportDistributionGrantIssue | null>(null);

  const refresh = useCallback(async (showLoading = true, clearNotice = true) => {
    if (showLoading) setLoading(true);
    if (clearNotice) setNotice(null);
    try {
      const [reportResult, recipientResult, grantResult] = await Promise.all([
        listPTLPrivateDistributionEligibleReports(workspaceId),
        listPTLRecipientRegistrations(workspaceId),
        listPTLPrivateReportDistributionGrants(workspaceId, 200),
      ]);
      setReports((reportResult.items ?? []).filter(isClearedReport));
      setRegistrations((recipientResult.items ?? []).filter(isVerifiedAllocator));
      setGrants(grantResult.items ?? []);
    } catch (error) {
      setNotice({
        tone: "error",
        message: error instanceof Error ? error.message : "The private report distribution register could not be loaded.",
      });
    } finally {
      if (showLoading) setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => { void refresh(); }, [refresh]);

  const selectedReport = useMemo(
    () => reports.find((item) => item.publication_review_id === selectedReviewId) ?? null,
    [reports, selectedReviewId],
  );
  const activeGrantCount = useMemo(
    () => grants.filter((item) => grantState(item) === "ACTIVE").length,
    [grants],
  );
  const reportsPerPage = 4;
  const totalReportPages = Math.max(1, Math.ceil(reports.length / reportsPerPage));
  const safeReportPage = Math.min(reportPage, totalReportPages);
  const visibleReports = useMemo(
    () => reports.slice((safeReportPage - 1) * reportsPerPage, safeReportPage * reportsPerPage),
    [reports, safeReportPage],
  );
  const grantsPerPage = 4;
  const totalGrantPages = Math.max(1, Math.ceil(grants.length / grantsPerPage));
  const safeGrantPage = Math.min(grantPage, totalGrantPages);
  const visibleGrants = useMemo(
    () => grants.slice((safeGrantPage - 1) * grantsPerPage, safeGrantPage * grantsPerPage),
    [grants, safeGrantPage],
  );

  const run = async (label: string, operation: () => Promise<void>) => {
    setSubmitting(true);
    setNotice(null);
    try {
      await operation();
      setNotice({ tone: "success", message: label });
      await refresh(false, false);
    } catch (error) {
      setNotice({ tone: "error", message: error instanceof Error ? error.message : label + " failed." });
    } finally {
      setSubmitting(false);
    }
  };

  const authorize = () => {
    if (!selectedReport || !selectedRegistrationId || !purpose.trim()) return;
    const duration = Number(validityMinutes);
    if (!Number.isInteger(duration) || duration < 1 || duration > 60) {
      setNotice({ tone: "error", message: "Grant validity must be between 1 and 60 minutes." });
      return;
    }
    void run("Private report distribution was authorized. The one-time credential is displayed below.", async () => {
      const result = await issuePTLPrivateReportDistributionGrant(
        workspaceId,
        selectedReport.publication_review_id,
        {
          recipient_registration_id: selectedRegistrationId,
          purpose: purpose.trim(),
          validity_minutes: duration,
        },
      );
      setIssuedCredential(result);
      setSelectedReviewId("");
      setSelectedRegistrationId("");
    });
  };

  const revoke = (grant: PTLPrivateReportDistributionGrant) => {
    const reason = (revokeReasons[grant.request_id] ?? "").trim();
    if (!grant.grant || !reason) {
      setNotice({ tone: "error", message: "Enter a revocation reason before revoking this unused grant." });
      return;
    }
    void run("The unused recipient download authorization was revoked.", async () => {
      await revokePTLPrivateReportDistributionGrant(workspaceId, grant.grant!.grant_id, { reason });
    });
  };

  const openRecipientDownloadPage = () => {
    if (!issuedCredential || typeof window === "undefined") return;

    const nonceBytes = new Uint8Array(16);
    window.crypto.getRandomValues(nonceBytes);
    const nonce = Array.from(nonceBytes, (value) => value.toString(16).padStart(2, "0")).join("");
    const target = new URL("/external/ptl/recipient-file", window.location.origin);
    // The fragment contains only a short-lived correlation nonce, never either credential.
    target.hash = `ptl_handoff=${nonce}`;

    let popup: Window | null = null;
    let sent = false;
    let completed = false;
    let timeoutId: number | null = null;

    const cleanup = () => {
      window.removeEventListener("message", onMessage);
      if (timeoutId !== null) window.clearTimeout(timeoutId);
    };

    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin || event.source !== popup || !event.data) return;
      const data = event.data as { type?: unknown; nonce?: unknown };
      if (data.nonce !== nonce) return;

      if (data.type === "TTL_PTL_RECIPIENT_FILE_HANDOFF_READY" && !sent && popup && !popup.closed) {
        sent = true;
        popup.postMessage({
          type: "TTL_PTL_RECIPIENT_FILE_HANDOFF",
          nonce,
          recipient_file_token: issuedCredential.recipient_file_token,
          recipient_reference: issuedCredential.recipient_reference,
        }, window.location.origin);
        return;
      }

      if (data.type === "TTL_PTL_RECIPIENT_FILE_HANDOFF_ACCEPTED" && sent && !completed) {
        completed = true;
        cleanup();
        setNotice({
          tone: "success",
          message: "The one-time credentials were transferred securely to the recipient page in this browser. Review the populated fields there and click Download authorized file.",
        });
      }

      if (data.type === "TTL_PTL_RECIPIENT_FILE_HANDOFF_REJECTED" && !completed) {
        completed = true;
        cleanup();
        setNotice({
          tone: "error",
          message: "The recipient page rejected the secure handoff. The credential values remain available here; use the Copy controls to deliver them through an approved secure channel.",
        });
      }
    };

    // Register before opening so a fast page load cannot race the ready message.
    window.addEventListener("message", onMessage);
    popup = window.open(target.toString(), "_blank");
    if (!popup) {
      cleanup();
      setNotice({
        tone: "error",
        message: "The browser blocked the recipient page popup. Allow popups for TTL and try again, or use the existing Copy controls.",
      });
      return;
    }

    timeoutId = window.setTimeout(() => {
      if (completed) return;
      cleanup();
      setNotice({
        tone: "error",
        message: "The secure handoff did not complete. No credentials were placed in the page address or browser storage. Use the Copy controls or reopen the recipient page.",
      });
    }, 20_000);
  };

  const copy = async (value: string) => {
    try {
      await navigator.clipboard.writeText(value);
      setNotice({ tone: "success", message: "Copied to clipboard." });
    } catch {
      setNotice({ tone: "error", message: "Clipboard access is unavailable in this browser. Select and copy the value manually." });
    }
  };

  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="max-w-4xl">
            <h2 className="text-sm font-semibold text-slate-950">Private Report Distribution</h2>
            <p className="mt-1 text-xs leading-5 text-slate-600">
              Controlled distribution of published reports that have completed independent Disclosure Review,
              Publication Authorization and final publication, with trusted AIV2 integrity. This register does not
              initiate or repeat report-review approvals and does not change public-summary publication or source-PDF flags.
            </p>
          </div>
          <button type="button" className={buttonClass} onClick={() => void refresh()} disabled={loading || submitting}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
          </button>
        </div>
        <div className="mt-4 grid gap-2 sm:grid-cols-3">
          <div className="rounded-xl border border-slate-200 p-3">
            <div className="text-[10px] uppercase tracking-wide text-slate-500">Reports cleared for distribution</div>
            <div className="mt-1 text-xl font-semibold text-slate-950">{reports.length}</div>
          </div>
          <div className="rounded-xl border border-slate-200 p-3">
            <div className="text-[10px] uppercase tracking-wide text-slate-500">Independently verified recipients</div>
            <div className="mt-1 text-xl font-semibold text-slate-950">{registrations.length}</div>
          </div>
          <div className="rounded-xl border border-slate-200 p-3">
            <div className="text-[10px] uppercase tracking-wide text-slate-500">Active access grants</div>
            <div className="mt-1 text-xl font-semibold text-slate-950">{activeGrantCount}</div>
          </div>
        </div>
      </section>

      {notice && (
        <div role={notice.tone === "error" ? "alert" : "status"} className={`flex items-start gap-2 rounded-xl border p-3 text-xs ${notice.tone === "error" ? "border-rose-200 bg-rose-50 text-rose-900" : "border-emerald-200 bg-emerald-50 text-emerald-900"}`}>
          {notice.tone === "error" ? <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" /> : <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />}
          <span>{notice.message}</span>
        </div>
      )}

      {issuedCredential && (
        <section className="rounded-2xl border border-amber-300 bg-amber-50 p-4" aria-live="polite">
          <div className="flex items-start gap-2">
            <TicketCheck className="mt-0.5 h-4 w-4 shrink-0 text-amber-800" />
            <div className="min-w-0 flex-1">
              <h3 className="text-xs font-semibold text-amber-950">One-time recipient credential — shown once</h3>
              <p className="mt-2 text-[11px] leading-5 text-amber-900">
                This authorization is bound to the exact published report and verified allocator recipient.
                Send both values through an approved out-of-band channel. The token is not retrievable from the register.
              </p>
              <button type="button" onClick={openRecipientDownloadPage}
                className="mt-2 inline-flex items-center rounded-lg border border-amber-400 bg-white px-3 py-2 text-[11px] font-semibold text-amber-950 underline">
                Open recipient download page
              </button>
              <div className="mt-3 space-y-2">
                <label className="block text-[10px] font-semibold text-amber-950">Recipient file token</label>
                <div className="flex gap-2">
                  <input readOnly value={issuedCredential.recipient_file_token} className="min-w-0 flex-1 rounded-lg border border-amber-300 bg-white px-3 py-2 font-mono text-[11px] text-slate-900" />
                  <button type="button" className={buttonClass} onClick={() => void copy(issuedCredential.recipient_file_token)}><Clipboard className="h-3.5 w-3.5" /> Copy</button>
                </div>
                <label className="block text-[10px] font-semibold text-amber-950">Registered recipient reference</label>
                <div className="flex gap-2">
                  <input readOnly value={issuedCredential.recipient_reference} className="min-w-0 flex-1 rounded-lg border border-amber-300 bg-white px-3 py-2 font-mono text-[11px] text-slate-900" />
                  <button type="button" className={buttonClass} onClick={() => void copy(issuedCredential.recipient_reference)}><Clipboard className="h-3.5 w-3.5" /> Copy</button>
                </div>
              </div>
              <div className="mt-2 text-[10px] text-amber-900">
                {issuedCredential.artifact.title} · expires in {Math.ceil(issuedCredential.token_expires_in_seconds / 60)} minutes.
              </div>
              <button type="button" className="mt-3 text-[10px] font-semibold text-amber-950 underline" onClick={() => setIssuedCredential(null)}>
                Hide one-time credential
              </button>
            </div>
          </div>
        </section>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-4 flex items-center gap-2">
          <FileText className="h-4 w-4 text-slate-600" />
          <h3 className="text-sm font-semibold text-slate-950">Reports available for controlled distribution</h3>
        </div>
        {loading ? <p className="text-xs text-slate-500">Checking publication ledger and AIV2 integrity…</p>
          : reports.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 p-7 text-center text-xs text-slate-500">
              No reports currently satisfy all publication and integrity requirements.
            </div>
          ) : (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-[10px] text-slate-500">
                  Showing {(safeReportPage - 1) * reportsPerPage + 1}–{Math.min(safeReportPage * reportsPerPage, reports.length)} of {reports.length} reports
                </p>
                <div className="flex items-center gap-2">
                  <button type="button" className={buttonClass} onClick={() => setReportPage(Math.max(1, safeReportPage - 1))} disabled={safeReportPage <= 1}>
                    Previous
                  </button>
                  <span className="text-[10px] tabular-nums text-slate-500">Page {safeReportPage} of {totalReportPages}</span>
                  <button type="button" className={buttonClass} onClick={() => setReportPage(Math.min(totalReportPages, safeReportPage + 1))} disabled={safeReportPage >= totalReportPages}>
                    Next
                  </button>
                </div>
              </div>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {visibleReports.map((item) => (
                  <article key={item.publication_review_id} className={`min-w-0 rounded-xl border p-4 ${selectedReviewId === item.publication_review_id ? "border-slate-900 bg-slate-50" : "border-slate-200"}`}>
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0">
                        <h4 className="text-xs font-semibold text-slate-950">{item.artifact.title}</h4>
                        <p className="mt-1 text-[11px] text-slate-600">Exact report · {item.artifact.classification} PDF</p>
                        <p className="mt-1 break-all font-mono text-[10px] text-slate-500">{item.artifact.artifact_id}</p>
                      </div>
                      <StateBadge value="AIV2 VERIFIED" />
                    </div>
                    <div className="mt-3 flex flex-wrap gap-2">
                      <StateBadge value="DISCLOSURE REVIEW APPROVED" />
                      <StateBadge value="PUBLICATION AUTHORIZED" />
                      <StateBadge value="PUBLISHED" />
                    </div>
                    <div className="mt-3 grid gap-2 text-[10px] text-slate-500">
                      <div>Publication review: <span className="font-mono break-all">{item.publication_review_id}</span></div>
                      <div>Manifest SHA-256: <span className="font-mono">{item.aiv2.manifest_sha256.slice(0, 16)}…</span></div>
                    </div>
                    <button type="button" className={`${selectedReviewId === item.publication_review_id ? primaryClass : buttonClass} mt-3`}
                      onClick={() => setSelectedReviewId(selectedReviewId === item.publication_review_id ? "" : item.publication_review_id)}
                      disabled={submitting}>
                      <ShieldCheck className="h-3.5 w-3.5" /> {selectedReviewId === item.publication_review_id ? "Selected for distribution" : "Select report for distribution"}
                    </button>
                  </article>
                ))}
              </div>
            </div>
          )}
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <h3 className="text-sm font-semibold text-slate-950">Authorize recipient distribution</h3>
        <p className="mt-1 text-[10px] leading-5 text-slate-500">
          Only the designated Workspace Owner with the existing PTL report-publication entitlement may issue a recipient grant.
          This action authorizes delivery of an already-published source PDF; it is not another report approval.
        </p>
        <div className="mt-4 grid gap-3 lg:grid-cols-2">
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
            <div className="text-[10px] uppercase tracking-wide text-slate-500">Selected exact report</div>
            {selectedReport ? (
              <>
                <div className="mt-1 font-semibold text-slate-900">{selectedReport.artifact.title}</div>
                <div className="mt-1 text-[10px] text-slate-600">{selectedReport.artifact.classification} report</div>
              </>
            ) : <div className="mt-1 text-slate-500">Select a cleared report above.</div>}
          </div>
          <label className="text-xs font-medium text-slate-700">
            Verified allocator recipient
            <select value={selectedRegistrationId} onChange={(event) => setSelectedRegistrationId(event.target.value)} className={fieldClass}>
              <option value="">Select verified recipient</option>
              {registrations.map((item) => (
                <option key={item.registration_id} value={item.registration_id}>{item.legal_name} · {item.recipient_reference}</option>
              ))}
            </select>
          </label>
          <label className="text-xs font-medium text-slate-700 lg:col-span-2">
            Distribution purpose
            <textarea rows={2} maxLength={1000} value={purpose} onChange={(event) => setPurpose(event.target.value)}
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800" />
          </label>
          <label className="text-xs font-medium text-slate-700">
            Grant validity
            <select value={validityMinutes} onChange={(event) => setValidityMinutes(event.target.value)} className={fieldClass}>
              {[5, 10, 14, 15, 30, 60].map((minutes) => <option key={minutes} value={minutes}>{minutes} minutes</option>)}
            </select>
          </label>
          <div className="flex items-end lg:col-span-2">
            <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.institutional_reports.publish">
              <button type="button" className={primaryClass} onClick={authorize}
                disabled={submitting || !selectedReport || !selectedRegistrationId || !purpose.trim()}>
                <ShieldCheck className="h-3.5 w-3.5" /> Authorize recipient download
              </button>
            </EntitlementActionGate>
          </div>
        </div>
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-950">Private distribution access register</h3>
            <p className="mt-1 text-[10px] text-slate-500">Current grant state and immutable recipient-distribution audit history.</p>
          </div>
          <span className="text-[10px] text-slate-500">{grants.length} recorded authorizations</span>
        </div>
        {loading ? <p className="mt-4 text-xs text-slate-500">Loading distribution register…</p>
          : grants.length === 0 ? (
            <div className="mt-4 rounded-xl border border-dashed border-slate-300 p-7 text-center text-xs text-slate-500">
              No private report distribution grants have been issued.
            </div>
          ) : (
            <div className="mt-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-[10px] text-slate-500">
                  Showing {(safeGrantPage - 1) * grantsPerPage + 1}–{Math.min(safeGrantPage * grantsPerPage, grants.length)} of {grants.length} authorizations
                </p>
                <div className="flex items-center gap-2">
                  <button type="button" className={buttonClass}
                    onClick={() => setGrantPage(Math.max(1, safeGrantPage - 1))}
                    disabled={safeGrantPage <= 1}>
                    Previous
                  </button>
                  <span className="text-[10px] tabular-nums text-slate-500">Page {safeGrantPage} of {totalGrantPages}</span>
                  <button type="button" className={buttonClass}
                    onClick={() => setGrantPage(Math.min(totalGrantPages, safeGrantPage + 1))}
                    disabled={safeGrantPage >= totalGrantPages}>
                    Next
                  </button>
                </div>
              </div>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {visibleGrants.map((item) => {
                const state = grantState(item);
                return (
                  <article key={item.request_id} className="min-w-0 rounded-xl border border-slate-200 p-4">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <StateBadge value={state} />
                          <span className="font-mono text-[10px] text-slate-500">{item.request_id}</span>
                        </div>
                        <h4 className="mt-2 text-xs font-semibold text-slate-900">{item.artifact_title}</h4>
                        <p className="mt-1 text-[10px] text-slate-600">{item.recipient_legal_name} · {item.recipient_reference}</p>
                        <p className="mt-1 break-all text-[10px] text-slate-500">Publication review {item.publication_review_id}</p>
                        <p className="mt-1 text-[10px] text-slate-500">Authorized {dateLabel(item.created_at)} by user {item.requester_user_id} · {item.purpose}</p>
                      </div>
                      <div className="text-right text-[10px] text-slate-500">
                        <div>Expires {dateLabel(item.grant?.expires_at)}</div>
                        <div className="mt-1"><StateBadge value={item.classification} /></div>
                      </div>
                    </div>

                    {state === "ACTIVE" && (
                      <div className="mt-3 flex flex-wrap items-end gap-2">
                        <label className="min-w-[220px] flex-1 text-[10px] font-semibold text-slate-700">
                          Revocation reason
                          <input value={revokeReasons[item.request_id] ?? ""}
                            onChange={(event) => setRevokeReasons((current) => ({ ...current, [item.request_id]: event.target.value }))}
                            className={fieldClass} maxLength={2000} />
                        </label>
                        <button type="button" className={buttonClass}
                          disabled={submitting || !(revokeReasons[item.request_id] ?? "").trim()}
                          onClick={() => revoke(item)}>
                          <ShieldX className="h-3.5 w-3.5" /> Revoke unused grant
                        </button>
                      </div>
                    )}

                    <details className="mt-3 border-t border-slate-100 pt-3">
                      <summary className="flex cursor-pointer items-center gap-2 text-[10px] font-semibold text-slate-700">
                        <Clock3 className="h-3.5 w-3.5" /> Audit history ({item.audit_events.length})
                      </summary>
                      <div className="mt-2 space-y-2">
                        {item.audit_events.map((event) => (
                          <div key={event.event_id} className="rounded-lg bg-slate-50 p-2 text-[10px]">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-semibold text-slate-800">#{event.event_sequence} · {event.event_type.replaceAll("_", " ")}</span>
                              <span className="text-slate-500">{dateLabel(event.created_at)}</span>
                            </div>
                            <div className="mt-1 break-all font-mono text-slate-500">SHA-256 {event.event_sha256}</div>
                            {event.previous_event_sha256 && <div className="mt-0.5 break-all font-mono text-slate-400">Previous {event.previous_event_sha256}</div>}
                            {event.actor_user_id !== null && <div className="mt-1 text-slate-500">Actor user {event.actor_user_id}</div>}
                            {typeof event.event_payload.reason === "string" && event.event_payload.reason.length > 0 && <div className="mt-1 text-slate-600">Reason: {event.event_payload.reason}</div>}
                          </div>
                        ))}
                      </div>
                    </details>
                  </article>
                );
              })}
              </div>
            </div>
          )}
      </section>

      <p className="text-[10px] leading-5 text-slate-500">
        Credentials are time-limited, recipient-bound and single-use. Redemption rechecks the publication approval chain,
        live PUBLISHED/not-REVOKED registry state, recipient identity, exact AIV2 signature, immutable storage reference,
        restricted source state, SHA-256 and byte length before the private file read is committed.
      </p>
    </div>
  );
}
