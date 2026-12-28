"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import EntitlementActionGate from "@/components/entitlement/EntitlementActionGate";
import {
  AlertCircle,
  CheckCircle2,
  Clipboard,
  Clock3,
  Download,
  FileCheck2,
  FileText,
  RefreshCw,
  ShieldCheck,
  ShieldX,
  Users,
} from "lucide-react";
import {
  issuePTLPrivateReportDistributionGrant,
  listPTLPrivateDistributionEligibleReports,
  listPTLPrivateReportDistributionGrants,
  listPTLRecipientRegistrations,
  revokePTLPrivateReportDistributionGrant,
  type PTLArtifactFileAccessRequest,
  type PTLPrivateDistributionEligibleReport,
  type PTLPrivateReportDistributionGrantResult,
  type PTLRecipientRegistration,
} from "@/lib/public-trust-layer-api";

type Props = { workspaceId: number };
type Notice = { tone: "success" | "error"; message: string };

const fieldClass = "mt-1.5 h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-800";
const buttonClass = "inline-flex min-h-9 items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40";
const primaryClass = "inline-flex min-h-9 items-center justify-center gap-2 rounded-lg bg-slate-950 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40";

function eligibleRegistration(item: PTLRecipientRegistration): boolean {
  return item.audience_class === "ALLOCATOR"
    && item.lifecycle_state === "VERIFIED"
    && (item.identity_assurance_level === "DOCUMENTED" || item.identity_assurance_level === "REGISTRY_CONFIRMED")
    && item.verified_by_user_id !== null
    && item.verified_by_user_id !== item.created_by_user_id
    && Boolean(item.verified_at)
    && item.evidence_source_type === "EVIDENCE_REGISTRY"
    && Boolean(item.evidence_sha256 && /^[0-9a-f]{64}$/.test(item.evidence_sha256))
    && !item.suspended_at
    && !item.revoked_at;
}

function dateLabel(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function grantState(item: PTLArtifactFileAccessRequest): "ACTIVE" | "DOWNLOADED" | "REVOKED" | "EXPIRED" | "NO_GRANT" | "LEGACY_RETIRED" {
  if (item.request_status !== "DIRECT_AUTHORIZED") return "LEGACY_RETIRED";
  if (!item.grant) return "NO_GRANT";
  if (item.grant.consumed) return "DOWNLOADED";
  if (item.grant.revoked) return "REVOKED";
  if (new Date(item.grant.expires_at).getTime() <= Date.now()) return "EXPIRED";
  return "ACTIVE";
}

function StateBadge({ value }: { value: string }) {
  const tone = value === "ACTIVE" || value === "DOWNLOADED" || value === "PUBLISHED" || value === "VERIFIED"
    ? "border-emerald-200 bg-emerald-50 text-emerald-800"
    : value === "EXPIRED" || value === "REVOKED"
      ? "border-slate-200 bg-slate-100 text-slate-600"
      : "border-amber-200 bg-amber-50 text-amber-900";
  return <span className={`inline-flex rounded-full border px-2 py-1 text-[10px] font-semibold ${tone}`}>{value.replaceAll("_", " ")}</span>;
}

export default function PTLRecipientFileAccessWorkspace({ workspaceId }: Props) {
  const [reports, setReports] = useState<PTLPrivateDistributionEligibleReport[]>([]);
  const [registrations, setRegistrations] = useState<PTLRecipientRegistration[]>([]);
  const [grants, setGrants] = useState<PTLArtifactFileAccessRequest[]>([]);
  const [selectedReviewId, setSelectedReviewId] = useState("");
  const [selectedRegistrationId, setSelectedRegistrationId] = useState("");
  const [purpose, setPurpose] = useState("Controlled allocator distribution of the published report.");
  const [validityMinutes, setValidityMinutes] = useState("15");
  const [revokeReasons, setRevokeReasons] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [issuedCredential, setIssuedCredential] = useState<PTLPrivateReportDistributionGrantResult | null>(null);

  const refresh = useCallback(async (preserveNotice = false) => {
    setLoading(true);
    if (!preserveNotice) setNotice(null);
    try {
      const [reportResult, registryResult, grantResult] = await Promise.all([
        listPTLPrivateDistributionEligibleReports(workspaceId),
        listPTLRecipientRegistrations(workspaceId),
        listPTLPrivateReportDistributionGrants(workspaceId, 200),
      ]);
      setReports(reportResult.items ?? []);
      setRegistrations(registryResult.items ?? []);
      setGrants(grantResult.items ?? []);
      setSelectedReviewId((current) => current && reportResult.items.some((item) => item.publication_review_id === current)
        ? current
        : reportResult.items[0]?.publication_review_id ?? "");
    } catch (error) {
      setNotice({
        tone: "error",
        message: error instanceof Error ? error.message : "The published-report distribution register could not be loaded.",
      });
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => { void refresh(); }, [refresh]);

  const eligibleRecipients = useMemo(() => registrations.filter(eligibleRegistration), [registrations]);
  const selectedReport = useMemo(
    () => reports.find((item) => item.publication_review_id === selectedReviewId) ?? null,
    [reports, selectedReviewId],
  );
  const activeGrants = useMemo(
    () => grants.filter((item) => grantState(item) === "ACTIVE"),
    [grants],
  );

  const run = async (label: string, operation: () => Promise<void>) => {
    setSubmitting(true);
    setNotice(null);
    try {
      await operation();
      setNotice({ tone: "success", message: label });
      await refresh(true);
    } catch (error) {
      setNotice({ tone: "error", message: error instanceof Error ? error.message : label + " failed." });
    } finally {
      setSubmitting(false);
    }
  };

  const issueGrant = () => {
    if (!selectedReport || !selectedRegistrationId || !purpose.trim()) return;
    void run("Private distribution was authorized for this exact published report and recipient.", async () => {
      const result = await issuePTLPrivateReportDistributionGrant(
        workspaceId,
        selectedReport.publication_review_id,
        {
          recipient_registration_id: selectedRegistrationId,
          purpose: purpose.trim(),
          validity_minutes: Number(validityMinutes),
        },
      );
      setIssuedCredential(result);
      setSelectedRegistrationId("");
    });
  };

  const revoke = (item: PTLArtifactFileAccessRequest) => {
    const reason = (revokeReasons[item.request_id] ?? "").trim();
    if (!item.grant || !reason) {
      setNotice({ tone: "error", message: "A revocation reason is required before revoking an unused distribution grant." });
      return;
    }
    void run("The unused private-report distribution grant was revoked.", async () => {
      await revokePTLPrivateReportDistributionGrant(workspaceId, item.grant!.grant_id, { reason });
    });
  };

  const copy = async (value: string) => {
    try {
      await navigator.clipboard.writeText(value);
      setNotice({ tone: "success", message: "Copied to clipboard." });
    } catch {
      setNotice({ tone: "error", message: "Clipboard access is unavailable. Select and copy the value manually." });
    }
  };

  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="max-w-4xl">
            <h2 className="text-sm font-semibold text-slate-950">Private report distribution</h2>
            <p className="mt-1 text-xs leading-5 text-slate-600">
              Distribute an exact private PDF only after its existing Disclosure Review, Publication Authorization and final publication gates have completed.
              This page does not create another report-review workflow or publish the source file.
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
            <div className="text-[10px] uppercase tracking-wide text-slate-500">Verified allocator recipients</div>
            <div className="mt-1 text-xl font-semibold text-slate-950">{eligibleRecipients.length}</div>
          </div>
          <div className="rounded-xl border border-slate-200 p-3">
            <div className="text-[10px] uppercase tracking-wide text-slate-500">Active download grants</div>
            <div className="mt-1 text-xl font-semibold text-slate-950">{activeGrants.length}</div>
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
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-amber-800" />
            <div className="min-w-0 flex-1">
              <h3 className="text-xs font-semibold text-amber-950">One-time recipient credential — shown once</h3>
              <p className="mt-2 text-[11px] leading-5 text-amber-900">
                This authorization is bound to {issuedCredential.report_title}, report v{issuedCredential.report_version}, and one verified recipient.
                Send both values only to that recipient through your approved secure channel.
              </p>
              <a href="/external/ptl/recipient-file" target="_blank" rel="noopener noreferrer" className="mt-2 inline-flex items-center gap-2 rounded-lg border border-amber-400 bg-white px-3 py-2 text-[11px] font-semibold text-amber-950 underline">
                Open recipient download page <Download className="h-3.5 w-3.5" />
              </a>
              <div className="mt-3 space-y-2">
                <label className="block text-[10px] font-semibold text-amber-950">One-time file token</label>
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
              <p className="mt-2 text-[10px] text-amber-900">Expires {dateLabel(issuedCredential.expires_at)}. The credential is not stored in the register and cannot be retrieved again.</p>
              <button type="button" className="mt-3 text-[10px] font-semibold text-amber-950 underline" onClick={() => setIssuedCredential(null)}>Hide one-time credential</button>
            </div>
          </div>
        </section>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-4 flex items-center gap-2">
          <FileCheck2 className="h-4 w-4 text-slate-600" />
          <h3 className="text-sm font-semibold text-slate-950">Reports available for controlled distribution</h3>
        </div>
        {loading ? <p className="text-xs text-slate-500">Checking publication approvals and AIV2 registrations…</p> : reports.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 p-7 text-center">
            <FileText className="mx-auto h-5 w-5 text-slate-400" />
            <p className="mt-2 text-xs font-semibold text-slate-800">No reports currently cleared for distribution</p>
            <p className="mt-1 text-[10px] leading-5 text-slate-500">
              A report appears here only after its two independent publication approvals, final publication, active public registry status and exact AIV2 verification are confirmed.
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            {reports.map((report) => (
              <button
                type="button"
                key={report.publication_review_id}
                onClick={() => setSelectedReviewId(report.publication_review_id)}
                className={`w-full rounded-xl border p-4 text-left transition ${selectedReviewId === report.publication_review_id ? "border-slate-900 ring-1 ring-slate-900" : "border-slate-200 hover:border-slate-400"}`}
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-slate-950">{report.report_title}</div>
                    <div className="mt-1 text-[10px] text-slate-500">
                      {report.public_report_id} · Report v{report.report_version} · Artifact v{report.artifact_version}
                    </div>
                    <div className="mt-1 text-[10px] text-slate-600">{report.file_name} · {report.classification} · {report.byte_length.toLocaleString()} bytes</div>
                  </div>
                  {selectedReviewId === report.publication_review_id ? <StateBadge value="SELECTED" /> : <StateBadge value="PUBLISHED" />}
                </div>
                <div className="mt-3 flex flex-wrap gap-1">
                  <StateBadge value="DISCLOSURE REVIEW APPROVED" />
                  <StateBadge value="PUBLICATION AUTHORIZED" />
                  <StateBadge value="PUBLISHED" />
                  <StateBadge value="AIV2 VERIFIED" />
                </div>
                <div className="mt-2 break-all text-[9px] text-slate-400">AIV2 manifest SHA-256 {report.integrity_manifest_sha256}</div>
              </button>
            ))}
          </div>
        )}
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-4 flex items-center gap-2">
          <Users className="h-4 w-4 text-slate-600" />
          <h3 className="text-sm font-semibold text-slate-950">Authorize a verified recipient</h3>
        </div>
        {selectedReport ? (
          <>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Selected published report</div>
              <div className="mt-1 text-xs font-semibold text-slate-900">{selectedReport.report_title}</div>
              <div className="mt-1 text-[10px] text-slate-600">{selectedReport.public_report_id} · v{selectedReport.report_version} · exact PDF artifact v{selectedReport.artifact_version}</div>
            </div>
            <div className="mt-3 grid gap-3 lg:grid-cols-2">
              <label className="text-xs font-medium text-slate-700">
                Verified allocator recipient
                <select value={selectedRegistrationId} onChange={(event) => setSelectedRegistrationId(event.target.value)} className={fieldClass}>
                  <option value="">Select verified recipient</option>
                  {eligibleRecipients.map((item) => (
                    <option key={item.registration_id} value={item.registration_id}>{item.legal_name} · {item.recipient_reference}</option>
                  ))}
                </select>
              </label>
              <label className="text-xs font-medium text-slate-700">
                Download window
                <select value={validityMinutes} onChange={(event) => setValidityMinutes(event.target.value)} className={fieldClass}>
                  {[5, 10, 15].map((value) => <option key={value} value={String(value)}>{value} minutes · one download</option>)}
                </select>
              </label>
              <label className="text-xs font-medium text-slate-700 lg:col-span-2">
                Distribution purpose
                <textarea rows={2} maxLength={1000} value={purpose} onChange={(event) => setPurpose(event.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800" />
              </label>
            </div>
            <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-[10px] leading-5 text-slate-600">
              This action uses the existing Workspace Owner and report-publication permission. It does not create another approval workflow, modify the published summary, or enable public PDF access.
            </div>
            <div className="mt-3">
              <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.institutional_reports.publish">
                <button type="button" className={primaryClass} onClick={issueGrant} disabled={submitting || !selectedRegistrationId || !purpose.trim()}>
                  <ShieldCheck className="h-3.5 w-3.5" /> Authorize private download
                </button>
              </EntitlementActionGate>
            </div>
          </>
        ) : (
          <div className="rounded-lg bg-slate-50 p-4 text-xs text-slate-500">Select a report that has completed all publication gates before authorizing private distribution.</div>
        )}
        {eligibleRecipients.length === 0 && !loading && <p className="mt-3 text-[10px] text-amber-800">No independently verified, active allocator recipient registrations are currently eligible.</p>}
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-950">Private distribution register</h3>
            <p className="mt-1 text-[10px] text-slate-500">Published report binding, named recipient, active capabilities and retained legacy audit history.</p>
          </div>
          <StateBadge value={`${grants.length} RECORDS`} />
        </div>
        {loading ? <p className="mt-4 text-xs text-slate-500">Loading distribution grants…</p> : grants.length === 0 ? (
          <div className="mt-4 rounded-xl border border-dashed border-slate-300 p-7 text-center text-xs text-slate-500">No private distribution grants have been issued.</div>
        ) : (
          <div className="mt-4 space-y-3">
            {grants.map((item) => {
              const state = grantState(item);
              return (
                <article key={item.request_id} className="rounded-xl border border-slate-200 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <StateBadge value={state} />
                        <span className="font-mono text-[10px] text-slate-500">{item.grant?.grant_id ?? item.request_id}</span>
                      </div>
                      <h4 className="mt-2 text-xs font-semibold text-slate-900">{item.recipient_legal_name} · {item.recipient_reference}</h4>
                      <p className="mt-1 text-[10px] font-semibold text-slate-700">
                        {item.publication_review?.report_title ?? "Historical private-file access record"}
                        {item.publication_review && ` · Report v${item.publication_review.report_version}`}
                      </p>
                      <p className="mt-1 break-all text-[10px] text-slate-600">
                        {item.artifact_type.replaceAll("_", " ")} · artifact v{item.artifact_version} · public ID {item.publication_review?.public_report_id ?? "—"}
                      </p>
                      <p className="mt-1 text-[10px] text-slate-500">Authorized {dateLabel(item.created_at)} · {item.purpose}</p>
                    </div>
                    <div className="text-right text-[10px] text-slate-500">
                      <div>Expires {dateLabel(item.grant?.expires_at)}</div>
                      {state === "ACTIVE" && <StateBadge value="ONE-TIME DOWNLOAD" />}
                      {state === "LEGACY_RETIRED" && <StateBadge value="NOT REDEEMABLE" />}
                    </div>
                  </div>
                  {state === "ACTIVE" && item.grant && (
                    <div className="mt-3 flex flex-wrap items-end gap-2">
                      <label className="min-w-[220px] flex-1 text-[10px] font-semibold text-slate-700">
                        Revocation reason
                        <input value={revokeReasons[item.request_id] ?? ""} onChange={(event) => setRevokeReasons((current) => ({ ...current, [item.request_id]: event.target.value }))} className={fieldClass} maxLength={2000} />
                      </label>
                      <button type="button" className={buttonClass} disabled={submitting || !(revokeReasons[item.request_id] ?? "").trim()} onClick={() => revoke(item)}>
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
                        </div>
                      ))}
                    </div>
                  </details>
                </article>
              );
            })}
          </div>
        )}
      </section>

      <div className="flex items-start gap-2 rounded-lg border border-slate-200 bg-slate-50 p-3 text-[10px] leading-5 text-slate-600">
        <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0" />
        <p>Evidence Bundles are not part of this published-report register. They remain unpublished private packages with their own component-manifest, AIV2 and recipient-readiness controls. The original source PDF remains private even when its public verification summary is published.</p>
      </div>
    </div>
  );
}
