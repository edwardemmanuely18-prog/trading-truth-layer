"use client";

import EntitlementActionGate from "@/components/entitlement/EntitlementActionGate";
import { api, type WorkspaceMemberV2 } from "@/lib/api";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clipboard,
  Clock3,
  FileCheck2,
  GitBranch,
  LockKeyhole,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Users,
  XCircle,
} from "lucide-react";
import {
  createPTLDisclosureSnapshot,
  createPTLPublicationRevision,
  getPTLPublicationGovernance,
  issuePTLRecipientGrant,
  listPTLGovernancePublications,
  publishPTLPublication,
  recordPTLPublicationApproval,
  requestPTLPublicationApproval,
  revokePTLRecipientGrant,
  submitPTLPublicationForReview,
  transitionPTLPublication,
  type PTLAudienceClass,
  type PTLGovernancePublication,
  type PTLPublicationGovernanceDetail,
  type PTLPurposeCode,
  type PTLRecipientGrantIssueResult,
  type PTLRecipientRegistration,
} from "@/lib/public-trust-layer-api";
// TTL-PTL-RECIPIENT-REGISTRY-WORKSPACE-V5
import RecipientRegistryManager from "./RecipientRegistryManager";
import PTLReportPublicationWorkspace from "./PTLReportPublicationWorkspace";
import PTLRecipientFileAccessWorkspace from "./PTLRecipientFileAccessWorkspace";

type Props = { workspaceId: number };

type Notice = { tone: "success" | "error" | "info"; message: string };
type DisclosureAction = "create" | "submit" | "requestApproval" | "recordApproval" | "publish" | "recipientGrant";
type DisclosureActionFeedback = Notice & { action: DisclosureAction };

const AUDIENCES: PTLAudienceClass[] = [
  "ALLOCATOR",
  "REGULATOR",
  "INDEPENDENT_AUDITOR",
  "MANAGEMENT_REPRESENTATIVE",
  "INTERNAL_USER",
];

const PURPOSES: Record<PTLAudienceClass, PTLPurposeCode[]> = {
  ALLOCATOR: ["ALLOCATOR_DUE_DILIGENCE", "LEGAL_PROCESS"],
  REGULATOR: ["REGULATORY_REQUEST", "LEGAL_PROCESS"],
  INDEPENDENT_AUDITOR: ["INDEPENDENT_AUDIT", "LEGAL_PROCESS"],
  MANAGEMENT_REPRESENTATIVE: ["INTERNAL_OVERSIGHT", "MANAGEMENT_RESPONSE", "LEGAL_PROCESS"],
  INTERNAL_USER: ["INTERNAL_OVERSIGHT"],
};

const IDENTITY_FIELDS = [
  { key: "display_name", label: "Display name", required: true },
  { key: "legal_name", label: "Legal name", required: false },
  { key: "jurisdiction", label: "Jurisdiction", required: false },
  { key: "website_url", label: "Website", required: false },
  { key: "description", label: "Description", required: false },
] as const;

function localDateTime(daysFromNow = 0): string {
  const date = new Date(Date.now() + daysFromNow * 24 * 60 * 60 * 1000);
  date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
  return date.toISOString().slice(0, 16);
}

function readable(value: string | null | undefined): string {
  return String(value ?? "—").replaceAll("_", " ");
}

function Panel({ title, children, icon }: { title: string; children: ReactNode; icon?: ReactNode }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="mb-4 flex items-center gap-2">
        <span className="text-slate-600">{icon}</span>
        <h2 className="text-sm font-semibold text-slate-950">{title}</h2>
      </div>
      {children}
    </section>
  );
}

function InlineActionFeedback({ notice }: { notice: Notice }) {
  const styles = notice.tone === "success"
    ? "border-emerald-200 bg-emerald-50 text-emerald-900"
    : notice.tone === "error"
      ? "border-rose-200 bg-rose-50 text-rose-900"
      : "border-blue-200 bg-blue-50 text-blue-900";

  return (
    <div className={`flex items-start gap-2 rounded-lg border px-3 py-2 text-xs ${styles}`} role={notice.tone === "error" ? "alert" : "status"} aria-live={notice.tone === "error" ? "assertive" : "polite"}>
      {notice.tone === "success"
        ? <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
        : notice.tone === "error"
          ? <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          : <RefreshCw className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin" />}
      <span>{notice.message}</span>
    </div>
  );
}

function ActionButton({
  children,
  onClick,
  disabled,
  tone = "dark",
  type = "button",
}: {
  children: ReactNode;
  onClick?: () => void;
  disabled?: boolean;
  tone?: "dark" | "light" | "danger";
  type?: "button" | "submit";
}) {
  const base = "inline-flex min-h-9 items-center justify-center rounded-lg px-3 py-2 text-xs font-semibold transition disabled:cursor-not-allowed disabled:opacity-40";
  const styles = {
    dark: "bg-slate-900 text-white hover:bg-slate-700",
    light: "border border-slate-300 bg-white text-slate-800 hover:bg-slate-50",
    danger: "border border-rose-200 bg-rose-50 text-rose-800 hover:bg-rose-100",
  };
  return <button type={type} onClick={onClick} disabled={disabled} className={`${base} ${styles[tone]}`}>{children}</button>;
}

export default function PublicationGovernanceWorkspace({ workspaceId }: Props) {
  const [activeArea, setActiveArea] = useState<"identity" | "reports" | "fileAccess">("identity");
  const [items, setItems] = useState<PTLGovernancePublication[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [detail, setDetail] = useState<PTLPublicationGovernanceDetail | null>(null);
  const [selectedDisclosureId, setSelectedDisclosureId] = useState("");
  const [audience, setAudience] = useState<PTLAudienceClass>("ALLOCATOR");
  const [purpose, setPurpose] = useState<PTLPurposeCode>("ALLOCATOR_DUE_DILIGENCE");
  const [permittedFields, setPermittedFields] = useState<string[]>(["display_name"]);
  const [recipientReference, setRecipientReference] = useState("");
  const [selectedExternalRegistration, setSelectedExternalRegistration] = useState<PTLRecipientRegistration | null>(null);
  const [recipientIdentityAttested, setRecipientIdentityAttested] = useState(false);
  const [recipientAttestationReason, setRecipientAttestationReason] = useState("");
  const [selectedRecipientUserId, setSelectedRecipientUserId] = useState("");
  const [workspaceMembers, setWorkspaceMembers] = useState<WorkspaceMemberV2[]>([]);
  const [membersLoading, setMembersLoading] = useState(false);
  const [memberLoadError, setMemberLoadError] = useState<string | null>(null);
  const [grantReferenceToDeliver, setGrantReferenceToDeliver] = useState("");
  const [grantExpiry, setGrantExpiry] = useState(localDateTime(7));
  const [validFrom, setValidFrom] = useState(localDateTime(0));
  const [validTo, setValidTo] = useState(localDateTime(90));
  const [reason, setReason] = useState("");
  const [approvalStage, setApprovalStage] = useState<"INSTITUTIONAL_ATTESTATION" | "TTL_PUBLICATION_APPROVAL">("INSTITUTIONAL_ATTESTATION");
  const [approvalDecision, setApprovalDecision] = useState<"APPROVED" | "REJECTED">("APPROVED");
  const [revalidationOutcome, setRevalidationOutcome] = useState<"PASS" | "FAIL">("PASS");
  const [grantResult, setGrantResult] = useState<PTLRecipientGrantIssueResult | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [disclosureActionFeedback, setDisclosureActionFeedback] = useState<DisclosureActionFeedback | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);

  const selectedPublication = useMemo(
    () => items.find((item) => item.publication_id === selectedId) ?? null,
    [items, selectedId],
  );

  const eligiblePurposes = PURPOSES[audience];
  const selectedDisclosure = useMemo(
    () => detail?.disclosure_snapshots.find((item) => item.snapshot_id === selectedDisclosureId) ?? null,
    [detail, selectedDisclosureId],
  );
  const isInternalRecipient = selectedDisclosure?.audience_class === "INTERNAL_USER";

  useEffect(() => {
    setRecipientReference("");
    setSelectedExternalRegistration(null);
    setRecipientIdentityAttested(false);
    setRecipientAttestationReason("");
    setGrantResult(null);
    setGrantReferenceToDeliver("");
  }, [selectedId, selectedDisclosureId]);

  const selectedInternalMember = useMemo(
    () => workspaceMembers.find((member) =>
      member.workspace_id === workspaceId &&
      member.user_id === Number(selectedRecipientUserId) &&
      member.membership_status.toLowerCase() === "active"
    ) ?? null,
    [workspaceId, workspaceMembers, selectedRecipientUserId],
  );
  const hasValidRecipientSelection = isInternalRecipient
    ? Boolean(selectedInternalMember && !membersLoading && !memberLoadError)
    : Boolean(selectedExternalRegistration
      && selectedExternalRegistration.recipient_reference === recipientReference
      && selectedExternalRegistration.audience_class === selectedDisclosure?.audience_class
      && ["PENDING_VERIFICATION", "VERIFIED"].includes(selectedExternalRegistration.lifecycle_state));
  const recipientAttestationRequired = !isInternalRecipient && Boolean(selectedExternalRegistration);
  const recipientAttestationReady = !recipientAttestationRequired
    || (recipientIdentityAttested && recipientAttestationReason.trim().length >= 6);

  useEffect(() => {
    let cancelled = false;
    setSelectedRecipientUserId("");
    setWorkspaceMembers([]);
    setMemberLoadError(null);

    if (!isInternalRecipient) {
      setMembersLoading(false);
      return () => { cancelled = true; };
    }

    setMembersLoading(true);
    void api.listWorkspaceMembersV2(workspaceId)
      .then((members) => {
        if (cancelled) return;
        const activeMembers = members
          .filter((member) =>
            member.workspace_id === workspaceId &&
            member.membership_status.toLowerCase() === "active"
          )
          .sort((left, right) => left.name.localeCompare(right.name));
        setWorkspaceMembers(activeMembers);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setMemberLoadError(error instanceof Error ? error.message : "Unable to load active workspace members.");
      })
      .finally(() => {
        if (!cancelled) setMembersLoading(false);
      });

    return () => { cancelled = true; };
  }, [workspaceId, isInternalRecipient, selectedDisclosureId]);

  const refreshList = useCallback(async (preferredId?: string) => {
    setLoading(true);
    try {
      const response = await listPTLGovernancePublications(workspaceId);
      setItems(response.items ?? []);
      const nextId = preferredId && response.items.some((item) => item.publication_id === preferredId)
        ? preferredId
        : selectedId && response.items.some((item) => item.publication_id === selectedId)
          ? selectedId
          : response.items[0]?.publication_id ?? "";
      setSelectedId(nextId);
      if (nextId) {
        const nextDetail = await getPTLPublicationGovernance(workspaceId, nextId);
        setDetail(nextDetail);
        setSelectedDisclosureId((current) =>
          current && nextDetail.disclosure_snapshots.some((snapshot) => snapshot.snapshot_id === current)
            ? current
            : nextDetail.disclosure_snapshots[0]?.snapshot_id ?? "",
        );
      } else {
        setDetail(null);
        setSelectedDisclosureId("");
      }
    } catch (error) {
      setNotice({ tone: "error", message: error instanceof Error ? error.message : "Unable to load publication governance." });
    } finally {
      setLoading(false);
    }
  }, [workspaceId, selectedId]);

  const loadPublication = useCallback(async (publicationId: string) => {
    setSelectedId(publicationId);
    setDetail(null);
    setGrantResult(null);
    setDisclosureActionFeedback(null);
    setLoading(true);
    try {
      const nextDetail = await getPTLPublicationGovernance(workspaceId, publicationId);
      setDetail(nextDetail);
      setSelectedDisclosureId(nextDetail.disclosure_snapshots[0]?.snapshot_id ?? "");
      setNotice(null);
    } catch (error) {
      setNotice({ tone: "error", message: error instanceof Error ? error.message : "Unable to load this publication." });
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    void refreshList();
  }, [refreshList]);

  useEffect(() => {
    if (!eligiblePurposes.includes(purpose)) setPurpose(eligiblePurposes[0]);
  }, [audience, eligiblePurposes, purpose]);

  const execute = useCallback(async (label: string, operation: () => Promise<unknown>, disclosureAction?: DisclosureAction) => {
    setBusy(true);
    setNotice(null);
    setDisclosureActionFeedback(disclosureAction
      ? { action: disclosureAction, tone: "info", message: `${label} in progress...` }
      : null);
    try {
      await operation();
      const message = `${label} completed.`;
      setNotice({ tone: "success", message });
      if (disclosureAction) setDisclosureActionFeedback({ action: disclosureAction, tone: "success", message });
      await refreshList(selectedId);
    } catch (error) {
      const rawMessage = error instanceof Error ? error.message : `${label} failed.`;
      const message = rawMessage.includes("PTL_PUBLICATION_REQUIRES_TWO_DISTINCT_APPROVED_STAGES_BOUND_TO_CURRENT_DISCLOSURE")
        ? "Publication is blocked: this exact disclosure snapshot requires two distinct approved stages - Institutional Attestation and TTL Publication Approval. Record the missing stage for this same snapshot, then retry."
        : rawMessage.includes("elevated_permission_denied")
          ? "Authorization denied: this operation requires PTL Operating, an active PTL Publish elevated grant, and the applicable disclosure-management entitlement. PTL Approve alone does not authorize publication or recipient-grant issuance."
          : rawMessage;
      setNotice({ tone: "error", message });
      if (disclosureAction) setDisclosureActionFeedback({ action: disclosureAction, tone: "error", message });
    } finally {
      setBusy(false);
    }
  }, [refreshList, selectedId]);

  const publication = detail?.publication ?? selectedPublication;
  const lifecycle = publication?.lifecycle_state ?? "";
  const isDraft = lifecycle === "DRAFT";
  const isReview = lifecycle === "DISCLOSURE_REVIEW";
  const isApproval = lifecycle === "APPROVAL";
  const isPublished = lifecycle === "PUBLISHED";
  const sourceSnapshotId = publication?.latest_source_snapshot?.snapshot_id ?? "";

  const fieldToggle = (field: string, checked: boolean) => {
    setPermittedFields((current) => {
      if (checked) return Array.from(new Set([...current, field]));
      if (field === "display_name") return current;
      return current.filter((item) => item !== field);
    });
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap gap-2 rounded-xl border border-slate-200 bg-white p-2" role="tablist" aria-label="Publication governance areas">
        <button
          type="button"
          role="tab"
          aria-selected={activeArea === "identity"}
          onClick={() => setActiveArea("identity")}
          className={`rounded-lg px-4 py-2 text-xs font-semibold ${activeArea === "identity" ? "bg-slate-950 text-white" : "text-slate-600 hover:bg-slate-100"}`}
        >
          Institutional profile &amp; recipients
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeArea === "reports"}
          onClick={() => setActiveArea("reports")}
          className={`rounded-lg px-4 py-2 text-xs font-semibold ${activeArea === "reports" ? "bg-slate-950 text-white" : "text-slate-600 hover:bg-slate-100"}`}
        >
          Report publication
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeArea === "fileAccess"}
          onClick={() => setActiveArea("fileAccess")}
          className={`rounded-lg px-4 py-2 text-xs font-semibold ${activeArea === "fileAccess" ? "bg-slate-950 text-white" : "text-slate-600 hover:bg-slate-100"}`}
        >
          Private file access
        </button>
      </div>
      {activeArea === "reports" ? (
        <PTLReportPublicationWorkspace workspaceId={workspaceId} />
      ) : activeArea === "fileAccess" ? (
        <PTLRecipientFileAccessWorkspace workspaceId={workspaceId} />
      ) : (
        <>
      {notice && (
        <div className={`flex items-start gap-2 rounded-xl border px-4 py-3 text-sm ${notice.tone === "success" ? "border-emerald-200 bg-emerald-50 text-emerald-900" : notice.tone === "error" ? "border-rose-200 bg-rose-50 text-rose-900" : "border-blue-200 bg-blue-50 text-blue-900"}`} role="status">
          {notice.tone === "success" ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" /> : <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />}
          <span>{notice.message}</span>
        </div>
      )}

      <Panel title="Publication register" icon={<GitBranch className="h-4 w-4" />}>
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
          <label className="min-w-0 flex-1 text-xs font-medium text-slate-700">
            Publication candidate
            <select
              value={selectedId}
              onChange={(event) => void loadPublication(event.target.value)}
              className="mt-1.5 h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm"
              disabled={loading || items.length === 0}
            >
              {items.length === 0 && <option value="">No publication candidates found</option>}
              {items.map((item) => <option key={item.publication_id} value={item.publication_id}>{item.publication_id.slice(0, 8)} · {readable(item.lifecycle_state)} · v{item.publication_version}</option>)}
            </select>
          </label>
          <ActionButton tone="light" onClick={() => void refreshList(selectedId)} disabled={loading || busy}>
            <RefreshCw className={`mr-2 h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh register
          </ActionButton>
        </div>
        {publication && (
          <div className="mt-4 grid gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 sm:grid-cols-2 xl:grid-cols-4">
            <div><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Lifecycle</div><div className="mt-1 text-sm font-semibold text-slate-900">{readable(lifecycle)}</div></div>
            <div><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Publication version</div><div className="mt-1 text-sm font-semibold text-slate-900">{publication.publication_version}</div></div>
            <div><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Source profile version</div><div className="mt-1 text-sm font-semibold text-slate-900">{publication.source_profile_version ?? "—"}</div></div>
            <div><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">External access</div><div className="mt-1 text-sm font-semibold text-slate-900">{publication.external_access_enabled ? "Enabled by active grants" : "Not available"}</div></div>
            <div className="sm:col-span-2 xl:col-span-4 break-all text-[11px] text-slate-500">Publication {publication.publication_id} · Subject {publication.subject_id}</div>
          </div>
        )}
      </Panel>

      {publication && detail && (
        <>
          <div className="grid gap-5 xl:grid-cols-2">
            <Panel title="Publication eligibility and source readiness" icon={<ShieldCheck className="h-4 w-4" />}>
              <div className="space-y-3 text-xs text-slate-700">
                <div className="flex items-center justify-between gap-3">
                  <span>Source profile state</span>
                  <span className={`font-semibold ${publication.source_profile_current ? "text-emerald-700" : "text-rose-700"}`}>{publication.source_profile_current ? "Current" : "Drift / unavailable"}</span>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <span>Latest source snapshot</span>
                  <span className="font-mono text-[11px]">{sourceSnapshotId ? sourceSnapshotId.slice(0, 12) : "Not generated"}</span>
                </div>
                {detail.eligibility && (
                  <>
                    <div className={`rounded-lg border p-3 ${detail.eligibility.eligible ? "border-emerald-200 bg-emerald-50" : "border-amber-200 bg-amber-50"}`}>
                      <div className="flex items-center gap-2 font-semibold">
                        {detail.eligibility.eligible ? <CheckCircle2 className="h-4 w-4" /> : <ShieldAlert className="h-4 w-4" />}
                        {detail.eligibility.eligible ? "Eligible for disclosure preparation" : "Disclosure preparation blocked"}
                      </div>
                      {detail.eligibility.reasons.length > 0 && <ul className="mt-2 list-disc space-y-1 pl-5">{detail.eligibility.reasons.map((item) => <li key={item}>{item}</li>)}</ul>}
                    </div>
                    <div className="text-[11px] text-slate-500">Supported section: {detail.eligibility.supported_sections.map(readable).join(", ")}</div>
                    <div className="text-[11px] text-slate-500">Supported fields: {detail.eligibility.supported_fields.join(", ")}</div>
                  </>
                )}
                {isDraft && (
                  <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.disclosure.manage">
                    <ActionButton tone="light" onClick={() => void execute("Draft preview regeneration", async () => {
                      const { createPTLDraftSnapshot } = await import("@/lib/public-trust-layer-api");
                      await createPTLDraftSnapshot(workspaceId, publication.publication_id);
                    })} disabled={busy}>
                      <RefreshCw className="mr-2 h-3.5 w-3.5" /> Generate current draft preview
                    </ActionButton>
                  </EntitlementActionGate>
                )}
              </div>
            </Panel>

            <Panel title="Prepare audience-specific disclosure snapshot" icon={<FileCheck2 className="h-4 w-4" />}>
              <div className="space-y-3">
                <label className="block text-xs font-medium text-slate-700">Audience class
                  <select value={audience} onChange={(event) => setAudience(event.target.value as PTLAudienceClass)} className="mt-1.5 h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm">
                    {AUDIENCES.map((item) => <option key={item} value={item}>{readable(item)}</option>)}
                  </select>
                </label>
                <label className="block text-xs font-medium text-slate-700">Purpose
                  <select value={purpose} onChange={(event) => setPurpose(event.target.value as PTLPurposeCode)} className="mt-1.5 h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm">
                    {eligiblePurposes.map((item) => <option key={item} value={item}>{readable(item)}</option>)}
                  </select>
                </label>
                <div>
                  <div className="mb-2 text-xs font-medium text-slate-700">Permitted identity fields</div>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {IDENTITY_FIELDS.map((field) => (
                      <label key={field.key} className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-700">
                        <input type="checkbox" checked={permittedFields.includes(field.key)} disabled={field.required} onChange={(event) => fieldToggle(field.key, event.target.checked)} className="rounded border-slate-300" />
                        {field.label}{field.required ? " (required)" : ""}
                      </label>
                    ))}
                  </div>
                </div>
                <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] leading-5 text-amber-950">
                  The current source snapshot materializes identity only. Claims, evidence, verification, Trust Intelligence, market context, relationships, IIS workpapers and PTL-07 artifacts are excluded from recipient content.
                </div>
                <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.disclosure.manage">
                <ActionButton onClick={() => void execute("Disclosure snapshot creation", async () => {
                  if (!sourceSnapshotId) throw new Error("Generate a current DRAFT_PREVIEW before creating a disclosure snapshot.");
                  const created = await createPTLDisclosureSnapshot(workspaceId, publication.publication_id, {
                    source_snapshot_id: sourceSnapshotId,
                    audience_class: audience,
                    purpose_code: purpose,
                    permitted_fields: permittedFields,
                  });
                  setSelectedDisclosureId(created.snapshot_id);
                }, "create")} disabled={!isDraft || busy || !sourceSnapshotId || permittedFields.length === 0}>
                  {disclosureActionFeedback?.action === "create" && disclosureActionFeedback.tone === "info" ? (
                    <><RefreshCw className="mr-2 h-3.5 w-3.5 animate-spin" /> Creating disclosure snapshot...</>
                  ) : "Create immutable disclosure snapshot"}
                </ActionButton>
                </EntitlementActionGate>
                {disclosureActionFeedback?.action === "create" && (
                  <InlineActionFeedback notice={disclosureActionFeedback} />
                )}
              </div>
            </Panel>
          </div>

          <Panel title="Disclosure snapshots and independent approvals" icon={<LockKeyhole className="h-4 w-4" />}>
            <div className="grid gap-4 xl:grid-cols-2">
              <div className="space-y-3">
                <label className="block text-xs font-medium text-slate-700">Exact disclosure snapshot
                  <select value={selectedDisclosureId} onChange={(event) => {
                    setSelectedDisclosureId(event.target.value);
                    setRecipientReference("");
                    setSelectedExternalRegistration(null);
                    setRecipientIdentityAttested(false);
                    setRecipientAttestationReason("");
                    setGrantResult(null);
                    setGrantReferenceToDeliver("");
                  }} className="mt-1.5 h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm">
                    <option value="">Select a disclosure snapshot</option>
                    {detail.disclosure_snapshots.map((snapshot) => <option key={snapshot.snapshot_id} value={snapshot.snapshot_id}>{readable(snapshot.audience_class)} / {readable(snapshot.purpose_code)} · {snapshot.snapshot_id.slice(0, 8)}</option>)}
                  </select>
                </label>
                {selectedDisclosure && (
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-[11px]">
                    <div className="font-semibold text-slate-800">Disclosure integrity reference</div>
                    <div className="mt-1 break-all font-mono text-slate-600">{selectedDisclosure.disclosure_sha256}</div>
                    <div className="mt-2 text-slate-600">Policy {selectedDisclosure.policy_version} · {selectedDisclosure.permitted_fields.join(", ")}</div>
                    <pre className="mt-3 max-h-48 overflow-auto rounded-lg bg-white p-3 text-[10px] leading-4 text-slate-600">{JSON.stringify(selectedDisclosure.disclosure_payload, null, 2)}</pre>
                  </div>
                )}
                {isDraft && selectedDisclosure && (
                  <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.disclosure.manage">
                    <ActionButton tone="light" onClick={() => void execute("Disclosure review submission", () => submitPTLPublicationForReview(workspaceId, publication.publication_id, selectedDisclosure.snapshot_id), "submit")} disabled={busy}>
                      {disclosureActionFeedback?.action === "submit" && disclosureActionFeedback.tone === "info" ? (
                        <><RefreshCw className="mr-2 h-3.5 w-3.5 animate-spin" /> Submitting exact snapshot...</>
                      ) : "Submit exact snapshot for disclosure review"}
                    </ActionButton>
                  </EntitlementActionGate>
                )}
                {disclosureActionFeedback?.action === "submit" && (
                  <InlineActionFeedback notice={disclosureActionFeedback} />
                )}
                {isReview && selectedDisclosure && (
                  <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.disclosure.manage">
                    <ActionButton
                      tone="light"
                      onClick={() => void execute(
                        "Approval request",
                        () => requestPTLPublicationApproval(workspaceId, publication.publication_id, selectedDisclosure.snapshot_id),
                        "requestApproval",
                      )}
                      disabled={busy}
                    >
                      {disclosureActionFeedback?.action === "requestApproval" && disclosureActionFeedback.tone === "info" ? (
                        <><RefreshCw className="mr-2 h-3.5 w-3.5 animate-spin" /> Requesting independent approval...</>
                      ) : "Request independent approval"}
                    </ActionButton>
                  </EntitlementActionGate>
                )}
                {disclosureActionFeedback?.action === "requestApproval" && (
                  <InlineActionFeedback notice={disclosureActionFeedback} />
                )}
              </div>
              <div className="space-y-3">
                <div className="grid gap-2 sm:grid-cols-2">
                  <label className="block text-xs font-medium text-slate-700">Approval stage
                    <select value={approvalStage} onChange={(event) => setApprovalStage(event.target.value as typeof approvalStage)} className="mt-1.5 h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm">
                      <option value="INSTITUTIONAL_ATTESTATION">Institutional attestation</option>
                      <option value="TTL_PUBLICATION_APPROVAL">TTL publication approval</option>
                    </select>
                  </label>
                  <label className="block text-xs font-medium text-slate-700">Decision
                    <select value={approvalDecision} onChange={(event) => setApprovalDecision(event.target.value as typeof approvalDecision)} className="mt-1.5 h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm">
                      <option value="APPROVED">Approve</option>
                      <option value="REJECTED">Reject</option>
                    </select>
                  </label>
                </div>
                <label className="block text-xs font-medium text-slate-700">Decision / publication reason
                  <textarea value={reason} onChange={(event) => setReason(event.target.value)} rows={3} maxLength={2000} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white p-3 text-sm" placeholder="Record the decision rationale or lifecycle reason." />
                </label>
                {isApproval && selectedDisclosure && (
                  <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.disclosure.manage">
                    <ActionButton
                      onClick={() => void execute(
                        "Independent approval decision",
                        () => recordPTLPublicationApproval(workspaceId, publication.publication_id, {
                          disclosure_snapshot_id: selectedDisclosure.snapshot_id,
                          approval_stage: approvalStage,
                          decision: approvalDecision,
                          decision_reason: reason.trim() || null,
                        }),
                        "recordApproval",
                      )}
                      disabled={busy || (approvalDecision === "REJECTED" && reason.trim().length < 6)}
                    >
                      {disclosureActionFeedback?.action === "recordApproval" && disclosureActionFeedback.tone === "info" ? (
                        <><RefreshCw className="mr-2 h-3.5 w-3.5 animate-spin" /> Recording approval decision...</>
                      ) : `Record ${approvalDecision.toLowerCase()} decision`}
                    </ActionButton>
                  </EntitlementActionGate>
                )}
                {disclosureActionFeedback?.action === "recordApproval" && (
                  <InlineActionFeedback notice={disclosureActionFeedback} />
                )}
                <div className="space-y-2">
                  <div className="text-xs font-semibold text-slate-700">Recorded decisions</div>
                  {detail.approvals.length === 0 ? <p className="text-xs text-slate-500">No approval records yet.</p> : detail.approvals.map((approval) => (
                    <div key={approval.approval_id} className="flex items-start justify-between gap-3 rounded-lg border border-slate-200 p-3 text-[11px]">
                      <div><div className="font-semibold text-slate-800">{readable(approval.approval_stage)}</div><div className="mt-1 text-slate-500">Actor {approval.actor_user_id} · {approval.created_at ? new Date(approval.created_at).toLocaleString() : "—"}</div></div>
                      <span className={`font-semibold ${approval.decision === "APPROVED" ? "text-emerald-700" : "text-rose-700"}`}>{approval.decision}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </Panel>

          <div className="grid gap-5 xl:grid-cols-2">
            <Panel title="Publication lifecycle" icon={<ShieldAlert className="h-4 w-4" />}>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="text-xs font-medium text-slate-700">Valid from
                  <input type="datetime-local" value={validFrom} onChange={(event) => setValidFrom(event.target.value)} className="mt-1.5 h-10 w-full rounded-lg border border-slate-300 px-3 text-sm" />
                </label>
                <label className="text-xs font-medium text-slate-700">Valid until (optional)
                  <input type="datetime-local" value={validTo} onChange={(event) => setValidTo(event.target.value)} className="mt-1.5 h-10 w-full rounded-lg border border-slate-300 px-3 text-sm" />
                </label>
              </div>
              <label className="mt-3 block text-xs font-medium text-slate-700">Lifecycle reason
                <textarea value={reason} onChange={(event) => setReason(event.target.value)} rows={2} maxLength={2000} className="mt-1.5 w-full rounded-lg border border-slate-300 p-3 text-sm" placeholder="Reason for publication, suspension, withdrawal or revision." />
              </label>
              <div className="mt-3 flex flex-wrap gap-2">
                {isApproval && selectedDisclosure && (
                  <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.disclosure.manage">
                    <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.profile.publish">
                      <ActionButton
                        onClick={() => void execute(
                          "Publication",
                          () => publishPTLPublication(workspaceId, publication.publication_id, {
                            disclosure_snapshot_id: selectedDisclosure.snapshot_id,
                            valid_from: new Date(validFrom).toISOString(),
                            valid_to: validTo ? new Date(validTo).toISOString() : null,
                            reason,
                          }),
                          "publish",
                        )}
                        disabled={busy || reason.trim().length < 6 || !validFrom}
                      >
                        {disclosureActionFeedback?.action === "publish" && disclosureActionFeedback.tone === "info" ? (
                          <><RefreshCw className="mr-2 h-3.5 w-3.5 animate-spin" /> Publishing approved snapshot...</>
                        ) : "Publish approved snapshot"}
                      </ActionButton>
                    </EntitlementActionGate>
                  </EntitlementActionGate>
                )}
                {disclosureActionFeedback?.action === "publish" && (
                  <InlineActionFeedback notice={disclosureActionFeedback} />
                )}
                {isPublished && <ActionButton tone="danger" onClick={() => void execute("Publication suspension", () => transitionPTLPublication(workspaceId, publication.publication_id, "suspend", { reason }))} disabled={busy || reason.trim().length < 6}>Suspend</ActionButton>}
                {(isPublished || lifecycle === "SUSPENDED" || lifecycle === "UNDER_REVALIDATION") && <ActionButton tone="danger" onClick={() => void execute("Publication withdrawal", () => transitionPTLPublication(workspaceId, publication.publication_id, "withdraw", { reason }))} disabled={busy || reason.trim().length < 6}>Withdraw</ActionButton>}
                {isPublished && <ActionButton tone="light" onClick={() => void execute("Revalidation start", () => transitionPTLPublication(workspaceId, publication.publication_id, "revalidate", { reason: reason || "Scheduled governance revalidation." }))} disabled={busy}>Begin revalidation</ActionButton>}
                {lifecycle === "UNDER_REVALIDATION" && (
                  <div className="w-full space-y-2 rounded-lg border border-slate-200 p-3">
                    <label className="block text-xs font-medium text-slate-700">Revalidation outcome
                      <select value={revalidationOutcome} onChange={(event) => setRevalidationOutcome(event.target.value as "PASS" | "FAIL")} className="mt-1.5 h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm"><option value="PASS">Pass</option><option value="FAIL">Fail and suspend</option></select>
                    </label>
                    {revalidationOutcome === "PASS" ? (
                      <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.disclosure.manage">
                        <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.profile.publish">
                          <ActionButton onClick={() => void execute("Revalidation result", () => transitionPTLPublication(workspaceId, publication.publication_id, "revalidation-result", { outcome: revalidationOutcome, reason }))} disabled={busy || reason.trim().length < 6}>Record revalidation pass</ActionButton>
                        </EntitlementActionGate>
                      </EntitlementActionGate>
                    ) : (
                      <ActionButton onClick={() => void execute("Revalidation result", () => transitionPTLPublication(workspaceId, publication.publication_id, "revalidation-result", { outcome: revalidationOutcome, reason }))} disabled={busy || reason.trim().length < 6}>Record revalidation failure and suspend</ActionButton>
                    )}
                  </div>
                )}
                {isPublished && publication.valid_to && <ActionButton tone="light" onClick={() => void execute("Publication expiry", () => transitionPTLPublication(workspaceId, publication.publication_id, "expire"))} disabled={busy || new Date(publication.valid_to) > new Date()}>Record elapsed expiry</ActionButton>}
                {(isPublished || (lifecycle === "APPROVAL" && detail.approvals.some((approval) => approval.decision === "REJECTED")) || lifecycle === "SUSPENDED" || lifecycle === "UNDER_REVALIDATION" || lifecycle === "EXPIRED" || lifecycle === "WITHDRAWN") && (
                  <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.disclosure.manage">
                    <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.profile.publish">
                      <ActionButton tone="light" onClick={() => void execute("Revision draft creation", () => createPTLPublicationRevision(workspaceId, publication.publication_id, reason))} disabled={busy || reason.trim().length < 6}>Create revision draft</ActionButton>
                    </EntitlementActionGate>
                  </EntitlementActionGate>
                )}
              </div>
              <p className="mt-3 text-[11px] leading-5 text-slate-500">A revision creates a new DRAFT publication. The existing publication remains unchanged until its approved successor is published. Source-profile drift blocks recipient access immediately and cannot be cleared by revalidation alone.</p>
            </Panel>

            <Panel title="Recipient grants and access control" icon={<Users className="h-4 w-4" />}>
              <div className="space-y-3">
                <label className="block text-xs font-medium text-slate-700">Disclosure snapshot for the grant
                  <select value={selectedDisclosureId} onChange={(event) => {
                    setSelectedDisclosureId(event.target.value);
                    setRecipientReference("");
                    setSelectedExternalRegistration(null);
                    setRecipientIdentityAttested(false);
                    setRecipientAttestationReason("");
                    setGrantResult(null);
                    setGrantReferenceToDeliver("");
                  }} className="mt-1.5 h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm">
                    <option value="">Select a disclosure snapshot</option>
                    {detail.disclosure_snapshots.map((snapshot) => <option key={snapshot.snapshot_id} value={snapshot.snapshot_id}>{readable(snapshot.audience_class)} / {readable(snapshot.purpose_code)} · {snapshot.snapshot_id.slice(0, 8)}</option>)}
                  </select>
                </label>
                {isInternalRecipient ? (
                  <label className="block text-xs font-medium text-slate-700">Active workspace member
                    <select
                      value={selectedRecipientUserId}
                      onChange={(event) => {
                        setSelectedRecipientUserId(event.target.value);
                        setGrantResult(null);
                        setGrantReferenceToDeliver("");
                      }}
                      disabled={membersLoading || Boolean(memberLoadError)}
                      className="mt-1.5 h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm"
                    >
                      <option value="">Select an active workspace member</option>
                      {workspaceMembers.map((member) => (
                        <option key={member.user_id} value={member.user_id}>
                          {member.name} ({member.email})
                        </option>
                      ))}
                    </select>
                    {membersLoading && <span className="mt-1 block text-[11px] text-slate-500">Loading active workspace members...</span>}
                    {memberLoadError && <span role="alert" className="mt-1 block text-[11px] text-rose-700">{memberLoadError}</span>}
                    {!membersLoading && !memberLoadError && workspaceMembers.length === 0 && (
                      <span className="mt-1 block text-[11px] text-slate-500">No active members are available in this workspace.</span>
                    )}
                  </label>
                ) : (
                  <RecipientRegistryManager
                    workspaceId={workspaceId}
                    audienceClass={selectedDisclosure?.audience_class ?? null}
                    value={recipientReference}
                    onChange={(nextReference) => {
                      setRecipientReference(nextReference);
                      setSelectedExternalRegistration(null);
                      setRecipientIdentityAttested(false);
                      setRecipientAttestationReason("");
                      setGrantResult(null);
                      setGrantReferenceToDeliver("");
                    }}
                    onRegistrationSelect={(registration) => {
                      setSelectedExternalRegistration(registration);
                      setRecipientIdentityAttested(false);
                      setRecipientAttestationReason("");
                      setGrantResult(null);
                      setGrantReferenceToDeliver("");
                    }}
                  />
                )}
                {!isInternalRecipient && selectedExternalRegistration && (
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                    <div className="text-xs font-semibold text-slate-800">Recipient identity attestation</div>
                    {recipientAttestationRequired ? (
                      <div className="mt-2 space-y-2">
                        <p className="text-[11px] leading-5 text-slate-600">Confirm that the registered institution is the exact intended recipient for this audience and disclosure. Your authenticated approver identity and rationale will be bound to the immutable grant and recipient event. The registration creator cannot attest their own entry.</p>
                        <label className="flex items-start gap-2 text-xs leading-5 text-slate-800">
                          <input type="checkbox" checked={recipientIdentityAttested} onChange={(event) => setRecipientIdentityAttested(event.target.checked)} className="mt-1 h-4 w-4 rounded border-slate-300" />
                          I attest that I have independently checked the legal identity, audience classification and intended disclosure recipient.
                        </label>
                        <label className="block text-xs font-medium text-slate-700">Attestation rationale
                          <textarea rows={2} maxLength={2000} value={recipientAttestationReason} onChange={(event) => setRecipientAttestationReason(event.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs" placeholder="State the basis for identifying this registered institution as the intended recipient." />
                        </label>
                      </div>
                    ) : (
                      <p className="mt-1 text-[11px] leading-5 text-slate-600">This registration is already verified. The grant remains bound to its current registration version and existing verification evidence.</p>
                    )}
                  </div>
                )}
                <label className="block text-xs font-medium text-slate-700">Grant expiry
                  <input type="datetime-local" value={grantExpiry} onChange={(event) => setGrantExpiry(event.target.value)} className="mt-1.5 h-10 w-full rounded-lg border border-slate-300 px-3 text-sm" />
                </label>
                <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.disclosure.manage">
                  <ActionButton
                    onClick={() => void execute("Recipient grant issuance", async () => {
                      if (!selectedDisclosure) throw new Error("Select the exact disclosure snapshot for this grant.");
                      const grantBase = {
                        disclosure_snapshot_id: selectedDisclosure.snapshot_id,
                        expires_at: new Date(grantExpiry).toISOString(),
                      };
                      let issued: PTLRecipientGrantIssueResult;
                      let referenceToDeliver: string;
                      if (selectedDisclosure.audience_class === "INTERNAL_USER") {
                        if (!selectedInternalMember) throw new Error("Select an active member of this workspace.");
                        issued = await issuePTLRecipientGrant(workspaceId, publication.publication_id, {
                          ...grantBase,
                          recipient_user_id: selectedInternalMember.user_id,
                        });
                        referenceToDeliver = `TTL-INTERNAL-USER:${workspaceId}:${selectedInternalMember.user_id}`;
                      } else {
                        const externalReference = recipientReference.trim().toUpperCase();
                        if (!selectedExternalRegistration || selectedExternalRegistration.recipient_reference !== externalReference) {
                          throw new Error("Select a current recipient registration from the workspace Recipient Registry.");
                        }
                        if (!recipientIdentityAttested || recipientAttestationReason.trim().length < 6) {
                          throw new Error("An independent approver attestation and rationale of at least six characters are required for every external recipient grant.");
                        }
                        issued = await issuePTLRecipientGrant(workspaceId, publication.publication_id, {
                          ...grantBase,
                          recipient_reference: externalReference,
                          recipient_identity_attested: true,
                          recipient_attestation_reason: recipientAttestationReason.trim(),
                        });
                        referenceToDeliver = externalReference;
                      }
                      setGrantResult(issued);
                      setGrantReferenceToDeliver(referenceToDeliver);
                    }, "recipientGrant")}
                    disabled={busy || !isPublished || !selectedDisclosure || !grantExpiry || !hasValidRecipientSelection || !recipientAttestationReady}
                  >
                    {disclosureActionFeedback?.action === "recipientGrant" && disclosureActionFeedback.tone === "info" ? (
                      <><RefreshCw className="mr-2 h-3.5 w-3.5 animate-spin" /> Issuing recipient grant...</>
                    ) : "Issue recipient grant"}
                  </ActionButton>
                </EntitlementActionGate>
                {disclosureActionFeedback?.action === "recipientGrant" && (
                  <InlineActionFeedback notice={disclosureActionFeedback} />
                )}
                {!isPublished && (
                  <p role="note" className="text-[11px] leading-5 text-slate-500">
                    Recipient grants are unavailable until this publication reaches PUBLISHED. Select an active workspace registration matching the disclosure audience and attest to the exact recipient as part of the grant; internal recipients must be selected from active workspace membership.
                  </p>
                )}
                {isPublished && !isInternalRecipient && !hasValidRecipientSelection && (
                  <p role="note" className="text-[11px] leading-5 text-slate-500">
                    Select an active workspace registration matching this disclosure audience. Pending registrations are attested by a different authorized approver as part of this grant decision; manual references are not accepted.
                  </p>
                )}
                {grantResult && (
                  <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3">
                    <div className="flex items-center gap-2 text-xs font-semibold text-emerald-900"><CheckCircle2 className="h-4 w-4" /> Grant issued — token shown once</div>
                    <div className="mt-2 break-all rounded-lg bg-white p-3 font-mono text-[11px] text-slate-800">{grantResult.recipient_token}</div>
                    <div className="mt-2 text-[11px] leading-5 text-emerald-900">Deliver this bearer value using the `X-PTL-Recipient-Token` HTTP header. It is not placed in a URL and cannot be retrieved after this response. The recipient must also provide the matching recipient reference in the `X-PTL-Recipient-Reference` header.</div>
                    {selectedDisclosure && <div className="mt-2 rounded-lg bg-white p-2 text-[11px] text-slate-700">Recipient reference to deliver separately: <span className="font-mono font-semibold">{grantReferenceToDeliver}</span></div>}
                    <ActionButton tone="light" onClick={() => void navigator.clipboard.writeText(grantResult.recipient_token).then(() => setNotice({ tone: "success", message: "Bearer token copied. It will not be shown again after leaving this view." })).catch(() => setNotice({ tone: "error", message: "Clipboard access was blocked. Copy the token manually before leaving this view." }))}><Clipboard className="mr-2 h-3.5 w-3.5" /> Copy bearer token</ActionButton>
                  </div>
                )}
                <div className="space-y-2">
                  <div className="text-xs font-semibold text-slate-700">Grant register</div>
                  {detail.recipient_grants.length === 0 ? <p className="text-xs text-slate-500">No recipient grants issued.</p> : detail.recipient_grants.map((grant) => (
                    <div key={grant.grant_id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 p-3 text-[11px]">
                      <div><div className="font-semibold text-slate-800">{grant.grant_id.slice(0, 8)} · {readable(grant.audience_class)}</div><div className="mt-1 text-slate-500">Expires {grant.expires_at ? new Date(grant.expires_at).toLocaleString() : "—"} · {grant.revoked ? "Revoked" : "Not revoked"}</div></div>
                      {!grant.revoked && <ActionButton tone="danger" onClick={() => void execute("Recipient grant revocation", () => revokePTLRecipientGrant(workspaceId, grant.grant_id, reason.trim() || "Recipient access revoked by publication governance."))} disabled={busy}>Revoke</ActionButton>}
                    </div>
                  ))}
                </div>
                <div className="space-y-2 border-t border-slate-200 pt-3">
                  <div className="text-xs font-semibold text-slate-700">Successful recipient access register</div>
                  {detail.recipient_access_events.length === 0 ? <p className="text-xs text-slate-500">No successful recipient-content reads have been recorded.</p> : detail.recipient_access_events.map((event) => (
                    <div key={event.event_id} className="grid gap-2 rounded-lg border border-slate-200 p-3 text-[11px] sm:grid-cols-[150px_1fr_145px]">
                      <div className="font-medium text-slate-700">{event.accessed_at ? new Date(event.accessed_at).toLocaleString() : "—"}</div>
                      <div>
                        <div className="font-semibold text-slate-800">{readable(event.audience_class)} / {readable(event.purpose_code)}</div>
                        <div className="mt-1 text-slate-500">Grant {event.grant_id.slice(0, 8)} · Version {event.publication_version}</div>
                        <div className="mt-1 font-mono text-slate-500">Recipient fingerprint {event.recipient_reference_fingerprint}</div>
                      </div>
                      <div className="text-slate-500">Snapshot {event.disclosure_snapshot_id.slice(0, 8)}</div>
                    </div>
                  ))}
                </div>
                <p className="text-[11px] leading-5 text-slate-500">Recipient access is evaluated at request time against publication state, source-profile version, disclosure hash, audience, purpose, grant expiry and revocation events. Access events record successful payload resolutions only and exclude bearer tokens, plaintext recipient references, client IP addresses and user-agent values.</p>
              </div>
            </Panel>
          </div>

          <Panel title="Immutable governance event history" icon={<Clock3 className="h-4 w-4" />}>
            <div className="mb-3 flex items-center gap-2 text-xs text-emerald-700"><ShieldCheck className="h-4 w-4" /> Publication event chain {detail.event_chain_integrity}</div>
            {detail.events.length === 0 ? <p className="text-xs text-slate-500">No governance events recorded.</p> : (
              <div className="max-h-[460px] overflow-auto rounded-lg border border-slate-200">
                <table className="min-w-[980px] w-full border-collapse text-left text-xs">
                  <thead className="sticky top-0 z-20 bg-slate-950 text-white">
                    <tr className="text-[10px] font-semibold uppercase tracking-wide">
                      <th scope="col" className="px-3 py-3">Sequence</th>
                      <th scope="col" className="px-3 py-3">Governance event</th>
                      <th scope="col" className="px-3 py-3">Actor</th>
                      <th scope="col" className="px-3 py-3">Timestamp</th>
                      <th scope="col" className="px-3 py-3">Event SHA-256</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.events.slice().reverse().map((event) => (
                      <tr key={event.event_id} className="border-b border-slate-200 align-top last:border-0">
                        <td className="whitespace-nowrap px-3 py-3 font-semibold tabular-nums text-slate-600">#{event.event_sequence}</td>
                        <td className="px-3 py-3 font-semibold text-slate-900">{readable(event.event_type)}</td>
                        <td className="whitespace-nowrap px-3 py-3 text-slate-600">Actor {event.actor_user_id}</td>
                        <td className="whitespace-nowrap px-3 py-3 text-slate-600">{event.created_at ? new Date(event.created_at).toLocaleString() : "—"}</td>
                        <td className="max-w-[420px] break-all px-3 py-3 font-mono text-[10px] leading-4 text-slate-500">{event.event_sha256}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </>
      )}

      {!publication && !loading && (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center">
          <XCircle className="mx-auto h-6 w-6 text-slate-400" />
          <h2 className="mt-3 text-sm font-semibold text-slate-900">No publication candidates</h2>
          <p className="mt-1 text-xs text-slate-500">Create an internal publication draft from a profile subject before beginning disclosure governance.</p>
        </div>
      )}

      <div className="flex items-start gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-[11px] leading-5 text-slate-500">
        <LockKeyhole className="mt-0.5 h-4 w-4 shrink-0" />
        <span>Identity grants authorize only fields in their approved disclosure snapshot. Public summaries remain governed separately in Report publication. Private PDFs and explicitly recipient-ready Evidence Bundles require a verified allocator registration and an independently approved, one-time file grant in Private file access.</span>
      </div>
        </>
      )}
    </div>
  );
}
