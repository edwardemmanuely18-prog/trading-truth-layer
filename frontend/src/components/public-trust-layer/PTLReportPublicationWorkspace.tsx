"use client";

import EntitlementActionGate from "@/components/entitlement/EntitlementActionGate";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import {
  CheckCircle2,
  ExternalLink,
  FileLock2,
  RefreshCw,
} from "lucide-react";
import {
  createPTLReportPublicationReview,
  decidePTLReportPublicationReview,
  getPTLArtifact,
  getPTLReportPublicationReview,
  listPTLArtifacts,
  listPTLReportPublicationReviews,
  publishPTLReportPublicationReview,
  type PTLArtifactRecord,
  type PTLArtifactDetail,
  type PTLArtifactType,
  type PTLReportPublicationReview,
} from "@/lib/public-trust-layer-api";

type Props = { workspaceId: number };
type Notice = { tone: "success" | "error"; message: string };

const REPORT_TYPES: Array<{
  value: PTLArtifactType;
  label: string;
  description: string;
  limitation: string;
}> = [
  {
    value: "VERIFICATION_CERTIFICATE",
    label: "Verification Certificate",
    description: "One exact canonical claim version and its TVS verification result.",
    limitation: "Claim-specific report-publication adapter and RPT2 locator generation are not yet available.",
  },
  {
    value: "INSTITUTIONAL_CLAIM_REPORT",
    label: "Institutional Claim Report",
    description: "An individual claim assessment with evidence context, verification and limitations.",
    limitation: "Claim-specific report-publication adapter and RPT2 locator generation are not yet available.",
  },
  {
    value: "ALLOCATOR_DUE_DILIGENCE_REPORT",
    label: "Allocator Due-Diligence Report",
    description: "An institutional assessment using explicit canonical claim versions and evidence projections.",
    limitation: "Eligible exact versions can enter the current two-stage summary-publication review.",
  },
  {
    value: "INVESTIGATION_REPORT_PROJECTION",
    label: "Investigation Report Projection",
    description: "An accepted, restricted IIS-to-PTL disclosure handoff.",
    limitation: "Requires the exact accepted IIS handoff, a pending RPT2 locator and a verified AIV2 registration.",
  },
];

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <h2 className="mb-3 text-sm font-semibold text-slate-950">{title}</h2>
      {children}
    </section>
  );
}

function statusClass(status: string) {
  if (status === "PUBLISHED" || status === "APPROVED_FOR_PUBLICATION" || status === "READY") {
    return "border-emerald-200 bg-emerald-50 text-emerald-800";
  }
  if (status === "REVOKED" || status.startsWith("REJECTED")) {
    return "border-rose-200 bg-rose-50 text-rose-800";
  }
  return "border-amber-200 bg-amber-50 text-amber-900";
}

export default function PTLReportPublicationWorkspace({ workspaceId }: Props) {
  const [artifacts, setArtifacts] = useState<PTLArtifactRecord[]>([]);
  const [reviews, setReviews] = useState<PTLReportPublicationReview[]>([]);
  const [bundleCount, setBundleCount] = useState(0);
  const [selectedArtifactKey, setSelectedArtifactKey] = useState("");
  const [artifactDetail, setArtifactDetail] = useState<PTLArtifactDetail | null>(null);
  const [selectedReviewId, setSelectedReviewId] = useState("");
  const [selectedReview, setSelectedReview] = useState<PTLReportPublicationReview | null>(null);
  const [reportTitle, setReportTitle] = useState("");
  const [publicSummary, setPublicSummary] = useState("");
  const [disclosureMode, setDisclosureMode] = useState<"SUMMARY_ONLY" | "REDACTED_SUMMARY">("REDACTED_SUMMARY");
  const [decision, setDecision] = useState<"APPROVED" | "REJECTED">("APPROVED");
  const [decisionReason, setDecisionReason] = useState("");
  const [publishReason, setPublishReason] = useState("");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);

  const selectedArtifact = useMemo(
    () => artifacts.find((item) => item.artifact_id + ":" + item.artifact_version === selectedArtifactKey) ?? null,
    [artifacts, selectedArtifactKey],
  );

  const refresh = useCallback(async () => {
    setLoading(true);
    setNotice(null);
    try {
      const [artifactPage, reviewPage] = await Promise.all([
        listPTLArtifacts(workspaceId, { page: 1, pageSize: 100 }),
        listPTLReportPublicationReviews(workspaceId, { page: 1, pageSize: 100 }),
      ]);
      const reportTypeSet = new Set<PTLArtifactType>(REPORT_TYPES.map((item) => item.value));
      const reportArtifacts = artifactPage.items.filter((item) => reportTypeSet.has(item.artifact_type));
      setArtifacts(reportArtifacts);
      setBundleCount(artifactPage.items.filter((item) => item.artifact_type === "EVIDENCE_BUNDLE").length);
      setReviews(reviewPage.items);
      setSelectedArtifactKey((current) => {
        if (reportArtifacts.some((item) => item.artifact_id + ":" + item.artifact_version === current)) {
          return current;
        }
        const preferred = reportArtifacts.find((item) => item.publication_readiness?.candidate_for_review)
          ?? reportArtifacts[0];
        return preferred ? preferred.artifact_id + ":" + preferred.artifact_version : "";
      });
      setSelectedReviewId((current) =>
        reviewPage.items.some((item) => item.review_id === current)
          ? current
          : reviewPage.items[0]?.review_id ?? "",
      );
    } catch (error) {
      setNotice({ tone: "error", message: error instanceof Error ? error.message : "Unable to load report publication records." });
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (!selectedArtifact) {
      setArtifactDetail(null);
      return;
    }
    let cancelled = false;
    setArtifactDetail(null);
    void getPTLArtifact(workspaceId, selectedArtifact.artifact_id, selectedArtifact.artifact_version)
      .then((detail) => {
        if (!cancelled) setArtifactDetail(detail);
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setNotice({
            tone: "error",
            message: error instanceof Error ? error.message : "Unable to verify the selected artifact.",
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId, selectedArtifactKey, selectedArtifact?.artifact_id, selectedArtifact?.artifact_version]);

  useEffect(() => {
    if (!selectedReviewId) {
      setSelectedReview(null);
      return;
    }
    let cancelled = false;
    setSelectedReview(null);
    void getPTLReportPublicationReview(workspaceId, selectedReviewId)
      .then((review) => {
        if (!cancelled) setSelectedReview(review);
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setNotice({
            tone: "error",
            message: error instanceof Error ? error.message : "Unable to load report review.",
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId, selectedReviewId, reviews]);

  useEffect(() => {
    if (selectedArtifact) {
      setReportTitle(selectedArtifact.title);
      setDisclosureMode(selectedArtifact.classification === "INTERNAL" ? "SUMMARY_ONLY" : "REDACTED_SUMMARY");
      setPublicSummary("");
    }
  }, [selectedArtifact?.artifact_id, selectedArtifact?.artifact_version, selectedArtifact?.title, selectedArtifact?.classification]);

  const artifactCounts = useMemo(
    () => Object.fromEntries(
      REPORT_TYPES.map((item) => [
        item.value,
        artifacts.filter((artifact) => artifact.artifact_type === item.value).length,
      ]),
    ) as Record<string, number>,
    [artifacts],
  );

  const readiness = artifactDetail?.publication_readiness;
  const candidate = Boolean(
    selectedArtifact &&
    artifactDetail &&
    readiness?.candidate_for_review &&
    artifactDetail.integrity_verification?.verification_status === "VERIFIED" &&
    artifactDetail.artifact_status === "GENERATED_INTERNAL_PREVIEW" &&
    artifactDetail.publication_authorized === false &&
    artifactDetail.external_access_enabled === false,
  );
  const summaryModeValid = selectedArtifact?.classification === "INTERNAL" || disclosureMode === "REDACTED_SUMMARY";
  const canSubmit = Boolean(candidate && reportTitle.trim() && publicSummary.trim() && summaryModeValid);

  const run = async (operation: () => Promise<unknown>, successMessage: string): Promise<unknown | null> => {
    setBusy(true);
    setNotice(null);
    try {
      const result = await operation();
      await refresh();
      setNotice({ tone: "success", message: successMessage });
      return result;
    } catch (error) {
      setNotice({ tone: "error", message: error instanceof Error ? error.message : "The report governance action failed." });
      return null;
    } finally {
      setBusy(false);
    }
  };

  const createReview = async () => {
    if (!selectedArtifact || !readiness?.candidate_for_review) return;
    const sourceKind = selectedArtifact.artifact_type === "INVESTIGATION_REPORT_PROJECTION" ? "IIS_HANDOFF" : "PTL_ARTIFACT";
    const result = await run(() => createPTLReportPublicationReview(workspaceId, {
      source_kind: sourceKind,
      ptl_artifact_id: selectedArtifact.artifact_id,
      ptl_artifact_version: selectedArtifact.artifact_version,
      ...(sourceKind === "IIS_HANDOFF" && readiness.handoff_id ? { handoff_id: readiness.handoff_id } : {}),
      report_title: reportTitle.trim(),
      public_summary: publicSummary.trim(),
      disclosure_mode: disclosureMode,
    }), "Report submitted for independent disclosure review. It has not been published.");
    if (result && typeof result === "object" && "review_id" in result && typeof result.review_id === "string") {
      setSelectedReviewId(result.review_id);
    }
  };

  const nextApprovalStage = selectedReview?.review_status === "PENDING_DISCLOSURE_REVIEW"
    ? "DISCLOSURE_REVIEW"
    : selectedReview?.review_status === "PENDING_PUBLICATION_AUTHORIZATION"
      ? "PUBLICATION_AUTHORIZATION"
      : null;

  const recordDecision = async () => {
    if (!selectedReview || !nextApprovalStage || !decisionReason.trim()) return;
    await run(async () => {
      await decidePTLReportPublicationReview(workspaceId, selectedReview.review_id, {
        approval_stage: nextApprovalStage,
        decision,
        reason: decisionReason.trim(),
      });
      setDecisionReason("");
    }, "Independent report-publication decision recorded.");
  };

  const publish = async () => {
    if (!selectedReview || !publishReason.trim()) return;
    await run(async () => {
      await publishPTLReportPublicationReview(workspaceId, selectedReview.review_id, publishReason.trim());
      setPublishReason("");
    }, "Approved public summary published. The source PDF remains private.");
  };

  const publicUrl = selectedReview
    ? "/verify/report/" + encodeURIComponent(selectedReview.public_report_id)
    : "";

  return (
    <div className="space-y-5">
      {notice && (
        <div
          role={notice.tone === "error" ? "alert" : "status"}
          className={"rounded-lg border px-3 py-2 text-xs " + (notice.tone === "success" ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-rose-200 bg-rose-50 text-rose-900")}
        >
          {notice.message}
        </div>
      )}

      <Panel title="Report types and readiness">
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {REPORT_TYPES.map((item) => {
            const count = artifactCounts[item.value] ?? 0;
            const supported = item.value === "ALLOCATOR_DUE_DILIGENCE_REPORT" || item.value === "INVESTIGATION_REPORT_PROJECTION";
            const candidateCount = artifacts.filter((artifact) =>
              artifact.artifact_type === item.value && artifact.publication_readiness?.candidate_for_review
            ).length;
            const status = !supported
              ? "SOURCE ADAPTER REQUIRED"
              : candidateCount > 0
                ? candidateCount + (candidateCount === 1 ? " VERSION LINKED" : " VERSIONS LINKED")
                : "NEW VERSION REQUIRED";
            return (
              <div key={item.value} className="rounded-xl border border-slate-200 p-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="text-xs font-semibold text-slate-900">{item.label}</div>
                  <span className={"shrink-0 rounded-full border px-2 py-1 text-[9px] font-semibold " + statusClass(candidateCount > 0 ? "READY" : "BLOCKED")}>
                    {status}
                  </span>
                </div>
                <p className="mt-2 text-[11px] leading-5 text-slate-600">{item.description}</p>
                <p className="mt-2 text-[10px] leading-4 text-slate-500">{item.limitation}</p>
                <div className="mt-3 text-[10px] font-semibold text-slate-700">
                  {count} artifact version(s)
                  {candidateCount > 0 ? <span className="ml-1 font-normal text-emerald-700">· {candidateCount} with RPT2 + AIV2 links</span> : null}
                </div>
              </div>
            );
          })}
        </div>
      </Panel>

      <Panel title="Evidence Bundle — private package">
        <div className="flex items-start gap-3">
          <FileLock2 className="mt-0.5 h-5 w-5 shrink-0 text-slate-500" />
          <div>
            <div className="text-xs font-semibold text-slate-900">
              {bundleCount} package version(s) · Not a public report
            </div>
            <p className="mt-1 text-[11px] leading-5 text-slate-600">
              Evidence Bundles require their own component manifest review, AIV2 registration and recipient file-access grant. They are not submitted to the public-summary workflow.
            </p>
          </div>
        </div>
      </Panel>

      <div className="grid gap-5 xl:grid-cols-[1fr_1fr]">
        <Panel title="1. Select an exact report version">
          <div className="space-y-3">
            <label className="block text-xs font-medium text-slate-700">
              PTL report artifact
              <select
                value={selectedArtifactKey}
                onChange={(event) => setSelectedArtifactKey(event.target.value)}
                disabled={loading || artifacts.length === 0}
                className="mt-1.5 h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs"
              >
                {artifacts.length === 0 && <option value="">No report artifacts found</option>}
                {artifacts.map((artifact) => (
                  <option key={artifact.artifact_id + ":" + artifact.artifact_version} value={artifact.artifact_id + ":" + artifact.artifact_version}>
                    {artifact.artifact_type.replaceAll("_", " ")} · {artifact.title} · v{artifact.artifact_version}{artifact.publication_readiness?.candidate_for_review ? " · RPT2 + AIV2 linked (verify on select)" : " · Not review-ready"}
                  </option>
                ))}
              </select>
            </label>

            {selectedArtifact && (
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                <div className="text-xs font-semibold text-slate-900">{selectedArtifact.title}</div>
                <div className="mt-2 grid gap-2 text-[10px] text-slate-600 sm:grid-cols-2">
                  <div>Artifact version <strong>v{selectedArtifact.artifact_version}</strong></div>
                  <div>Classification <strong>{selectedArtifact.classification}</strong></div>
                  <div>Content SHA-256 <code>{selectedArtifact.content_sha256.slice(0, 16)}…</code></div>
                  <div>AIV2 link <strong>{artifactDetail?.integrity?.manifest_sha256 ? "Present" : "Missing"}</strong></div>
                </div>
                {artifactDetail && (
                  <div className="mt-3 rounded-lg bg-white p-3 text-[11px]">
                    <div className="font-semibold text-slate-800">Readiness checks</div>
                    <div className="mt-1">RPT2 locator: <strong>{readiness?.rpt2_locator_status.replaceAll("_", " ") ?? "Unknown"}</strong></div>
                    <div className="mt-1">AIV2 signature: <strong>{artifactDetail.integrity_verification?.verification_status ?? "Not verified"}</strong></div>
                    <div className="mt-1">PDF file access: <strong>{readiness?.pdf_file_access_authorized ? "Authorized" : "Not authorized"}</strong></div>
                    {readiness?.blockers.length ? (
                      <ul className="mt-2 list-disc space-y-1 pl-4 text-slate-600">
                        {readiness.blockers.map((blocker) => <li key={blocker}>{blocker}</li>)}
                      </ul>
                    ) : null}
                  </div>
                )}
                {candidate && (
                  <div className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-[11px] text-emerald-900">
                    <CheckCircle2 className="mr-1 inline h-3.5 w-3.5" />
                    Exact RPT2 locator and AIV2 signature verified. This immutable version can enter independent summary review.
                  </div>
                )}
              </div>
            )}
          </div>
        </Panel>

        <Panel title="2. Prepare public summary">
          <div className="space-y-3">
            <label className="block text-xs font-medium text-slate-700">
              Public report title
              <input value={reportTitle} onChange={(event) => setReportTitle(event.target.value)} maxLength={240} className="mt-1.5 h-10 w-full rounded-lg border border-slate-300 px-3 text-xs" />
            </label>
            <label className="block text-xs font-medium text-slate-700">
              Disclosure mode
              <select value={disclosureMode} onChange={(event) => setDisclosureMode(event.target.value as "SUMMARY_ONLY" | "REDACTED_SUMMARY")} className="mt-1.5 h-10 w-full rounded-lg border border-slate-300 px-3 text-xs">
                <option value="REDACTED_SUMMARY">Redacted summary</option>
                <option value="SUMMARY_ONLY">Summary only (INTERNAL source only)</option>
              </select>
            </label>
            <label className="block text-xs font-medium text-slate-700">
              Proposed public summary
              <textarea
                value={publicSummary}
                onChange={(event) => setPublicSummary(event.target.value)}
                maxLength={4000}
                rows={6}
                placeholder="Only include facts and limitations approved for public disclosure. Never include raw evidence or private source material."
                className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs leading-5"
              />
            </label>
            {selectedArtifact && selectedArtifact.classification !== "INTERNAL" && disclosureMode !== "REDACTED_SUMMARY" && (
              <p className="text-[11px] text-rose-700">CONFIDENTIAL and RESTRICTED artifacts require a redacted summary.</p>
            )}
            <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.disclosure.manage">
              <button
                type="button"
                onClick={() => void createReview()}
                disabled={busy || !canSubmit}
                className="inline-flex min-h-9 items-center rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40"
              >
                Submit for independent review
              </button>
            </EntitlementActionGate>
            <p className="text-[10px] leading-4 text-slate-500">Submission creates an immutable proposal only. It does not publish a public URL or enable PDF access.</p>
          </div>
        </Panel>
      </div>

      <Panel title="3. Independent review and publication register">
        <div className="grid gap-4 lg:grid-cols-[0.85fr_1.15fr]">
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-slate-700">{reviews.length} review record(s)</span>
              <button type="button" onClick={() => void refresh()} disabled={loading || busy} className="text-[11px] font-semibold text-slate-700 hover:underline">
                <RefreshCw className="mr-1 inline h-3 w-3" /> Refresh
              </button>
            </div>
            {reviews.length === 0 ? (
              <p className="rounded-lg border border-dashed border-slate-300 p-4 text-xs text-slate-500">No report-publication reviews have been submitted.</p>
            ) : reviews.map((review) => (
              <button
                type="button"
                key={review.review_id}
                onClick={() => setSelectedReviewId(review.review_id)}
                className={"w-full rounded-xl border p-3 text-left " + (selectedReviewId === review.review_id ? "border-slate-900 bg-slate-50" : "border-slate-200 hover:bg-slate-50")}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-slate-900">{review.report_title}</span>
                  <span className={"rounded-full border px-2 py-1 text-[9px] font-semibold " + statusClass(review.publication_status === "NOT_PUBLISHED" ? review.review_status : review.publication_status)}>
                    {(review.publication_status === "NOT_PUBLISHED" ? review.review_status : review.publication_status).replaceAll("_", " ")}
                  </span>
                </div>
                <div className="mt-1 text-[10px] text-slate-500">
                  {review.report_type.replaceAll("_", " ")} · Artifact v{review.ptl_artifact_version} · {review.review_id.slice(0, 8)}
                </div>
              </button>
            ))}
          </div>

          <div className="space-y-3 rounded-xl border border-slate-200 p-3">
            {!selectedReview ? (
              <p className="text-xs text-slate-500">Select a review record to inspect its approval history and next action.</p>
            ) : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs font-semibold text-slate-900">{selectedReview.report_title}</div>
                  <span className={"rounded-full border px-2 py-1 text-[9px] font-semibold " + statusClass(selectedReview.publication_status === "NOT_PUBLISHED" ? selectedReview.review_status : selectedReview.publication_status)}>
                    {(selectedReview.publication_status === "NOT_PUBLISHED" ? selectedReview.review_status : selectedReview.publication_status).replaceAll("_", " ")}
                  </span>
                </div>
                <div className="text-[10px] text-slate-500">
                  RPT2 {selectedReview.public_report_id} · Projection SHA-256 {selectedReview.projection_sha256}
                </div>
                <div className="space-y-2">
                  {selectedReview.events.map((event) => (
                    <div key={event.event_id} className="rounded-lg border border-slate-200 p-2 text-[10px]">
                      <div className="flex justify-between gap-2">
                        <strong>{event.event_type.replaceAll("_", " ")} · {event.approval_stage ?? "SUBMISSION"}</strong>
                        <span>{event.decision ?? "—"}</span>
                      </div>
                      <div className="mt-1 text-slate-500">Actor {event.actor_user_id} · {new Date(event.created_at).toLocaleString()}</div>
                      <div className="mt-1 text-slate-600">{event.reason}</div>
                    </div>
                  ))}
                </div>

                {nextApprovalStage && (
                  <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.disclosure.manage">
                    <div className="space-y-2 border-t border-slate-200 pt-3">
                      <div className="text-xs font-semibold text-slate-800">Next stage: {nextApprovalStage.replaceAll("_", " ")}</div>
                      <select value={decision} onChange={(event) => setDecision(event.target.value as "APPROVED" | "REJECTED")} className="h-9 w-full rounded-lg border border-slate-300 px-3 text-xs">
                        <option value="APPROVED">Approve</option>
                        <option value="REJECTED">Reject</option>
                      </select>
                      <textarea value={decisionReason} onChange={(event) => setDecisionReason(event.target.value)} rows={2} maxLength={1000} placeholder="Decision reason is required." className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs" />
                      <button type="button" onClick={() => void recordDecision()} disabled={busy || !decisionReason.trim()} className="rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white disabled:opacity-40">
                        Record {nextApprovalStage === "DISCLOSURE_REVIEW" ? "disclosure review" : "publication authorization"}
                      </button>
                      <p className="text-[10px] text-slate-500">The submitter cannot approve. The two approval stages require different reviewers. The designated Workspace Owner is the separate final publisher and must differ from the submitter and both approvers.</p>
                    </div>
                  </EntitlementActionGate>
                )}

                {selectedReview.review_status === "APPROVED_FOR_PUBLICATION" && selectedReview.publication_status === "NOT_PUBLISHED" && (
                  <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.institutional_reports.publish">
                    <div className="space-y-2 border-t border-slate-200 pt-3">
                      <p className="rounded-lg border border-blue-200 bg-blue-50 p-3 text-[10px] leading-4 text-blue-950">
                        Final publication is reserved for the designated Workspace Owner, who must be different from the submitter and both approvers. The owner must also hold the explicit public_trust_layer:publish permission and institutional-reports publication entitlement.
                      </p>
                      <label className="block text-xs font-medium text-slate-700">
                        Publication reason
                        <textarea value={publishReason} onChange={(event) => setPublishReason(event.target.value)} rows={2} maxLength={500} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs" />
                      </label>
                      <button type="button" onClick={() => void publish()} disabled={busy || !publishReason.trim()} className="rounded-lg bg-emerald-700 px-3 py-2 text-xs font-semibold text-white disabled:opacity-40">
                        Publish approved summary
                      </button>
                    </div>
                  </EntitlementActionGate>
                )}

                {selectedReview.publication_status === "PUBLISHED" && (
                  <a href={publicUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 text-xs font-semibold text-blue-700 hover:underline">
                    Open public verification summary <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                )}
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-[10px] leading-4 text-amber-950">
                  Public verification summary only. The source PDF is still internal and requires a separate recipient-file-access grant.
                </div>
              </>
            )}
          </div>
        </div>
      </Panel>

      <Panel title="4. Report-file access">
        <div className="flex items-start gap-3">
          <FileLock2 className="mt-0.5 h-5 w-5 shrink-0 text-slate-500" />
          <p className="text-[11px] leading-5 text-slate-600">
            Report PDF and Evidence Bundle file-access grants are not enabled by this upgrade. Identity-publication grants do not authorize report files. A separate exact-artifact recipient grant and download endpoint must be implemented and validated before file sharing is enabled.
          </p>
        </div>
      </Panel>
    </div>
  );
}
