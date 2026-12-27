"use client";

import EntitlementActionGate from "@/components/entitlement/EntitlementActionGate";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clipboard,
  Clock3,
  FileArchive,
  FileText,
  RefreshCw,
  ShieldCheck,
  ShieldX,
  TicketCheck,
  XCircle,
} from "lucide-react";
import {
  createPTLArtifactFileAccessRequest,
  decidePTLArtifactFileAccessRequest,
  listPTLArtifactFileAccessRequests,
  listPTLArtifacts,
  listPTLRecipientRegistrations,
  revokePTLArtifactFileAccessGrant,
  type PTLArtifactFileAccessRequest,
  type PTLArtifactFileAccessDecisionResult,
  type PTLArtifactRecord,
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

function eligibleArtifact(item: PTLArtifactRecord): boolean {
  if (
    item.intended_audience !== "ALLOCATOR"
    || item.purpose_code !== "ALLOCATOR_DUE_DILIGENCE"
    || !["CONFIDENTIAL", "RESTRICTED"].includes(item.classification)
    || item.publication_authorized !== false
    || item.external_access_enabled !== false
    || item.artifact_status !== "GENERATED_INTERNAL_PREVIEW"
    || item.publication_readiness?.aiv2_link_present !== true
  ) return false;

  if (item.artifact_type === "ALLOCATOR_DUE_DILIGENCE_REPORT") {
    return item.media_type === "application/pdf" && item.file_name.toLowerCase().endsWith(".pdf");
  }
  if (item.artifact_type === "EVIDENCE_BUNDLE") {
    return item.media_type === "application/zip"
      && item.file_name.toLowerCase().endsWith(".zip")
      && item.scope?.recipient_access_ready === true;
  }
  return false;
}

function dateLabel(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function StateBadge({ value }: { value: string }) {
  const tone = value === "APPROVED" || value === "DOWNLOAD_CONSUMED"
    ? "border-emerald-200 bg-emerald-50 text-emerald-800"
    : value === "PENDING_APPROVAL" || value === "GRANT_ISSUED"
      ? "border-amber-200 bg-amber-50 text-amber-900"
      : value === "REJECTED" || value === "CANCELLED" || value === "GRANT_REVOKED"
        ? "border-rose-200 bg-rose-50 text-rose-800"
        : "border-slate-200 bg-slate-50 text-slate-700";
  return <span className={`inline-flex rounded-full border px-2 py-1 text-[10px] font-semibold ${tone}`}>{value.replaceAll("_", " ")}</span>;
}

export default function PTLRecipientFileAccessWorkspace({ workspaceId }: Props) {
  const [artifacts, setArtifacts] = useState<PTLArtifactRecord[]>([]);
  const [registrations, setRegistrations] = useState<PTLRecipientRegistration[]>([]);
  const [requests, setRequests] = useState<PTLArtifactFileAccessRequest[]>([]);
  const [selectedArtifactKey, setSelectedArtifactKey] = useState("");
  const [selectedRegistrationId, setSelectedRegistrationId] = useState("");
  const [purpose, setPurpose] = useState("Recipient-specific allocator due diligence review.");
  const [decisionReasons, setDecisionReasons] = useState<Record<string, string>>({});
  const [revokeReasons, setRevokeReasons] = useState<Record<string, string>>({});
  const [filter, setFilter] = useState("ALL");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [issuedCredential, setIssuedCredential] = useState<PTLArtifactFileAccessDecisionResult | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setNotice(null);
    try {
      const [artifactResult, registryResult, requestResult] = await Promise.all([
        listPTLArtifacts(workspaceId, { page: 1, pageSize: 100 }),
        listPTLRecipientRegistrations(workspaceId),
        listPTLArtifactFileAccessRequests(workspaceId, { limit: 200 }),
      ]);
      setArtifacts(artifactResult.items ?? []);
      setRegistrations(registryResult.items ?? []);
      setRequests(requestResult.items ?? []);
    } catch (error) {
      setNotice({
        tone: "error",
        message: error instanceof Error ? error.message : "The file-access governance register could not be loaded.",
      });
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => { void refresh(); }, [refresh]);

  const eligibleArtifacts = useMemo(() => artifacts.filter(eligibleArtifact), [artifacts]);
  const eligibleRecipients = useMemo(() => registrations.filter(eligibleRegistration), [registrations]);
  const selectedArtifact = useMemo(() => {
    const [artifactId, version] = selectedArtifactKey.split("|");
    return eligibleArtifacts.find((item) => item.artifact_id === artifactId && item.artifact_version === Number(version)) ?? null;
  }, [eligibleArtifacts, selectedArtifactKey]);

  const visibleRequests = useMemo(() => {
    return requests.filter((item) => filter === "ALL" || item.request_status === filter);
  }, [filter, requests]);

  const run = async (label: string, operation: () => Promise<void>) => {
    setSubmitting(true);
    setNotice(null);
    setIssuedCredential(null);
    try {
      await operation();
      if (!notice) setNotice({ tone: "success", message: label });
      await refresh();
    } catch (error) {
      setNotice({ tone: "error", message: error instanceof Error ? error.message : label + " failed." });
    } finally {
      setSubmitting(false);
    }
  };

  const createRequest = () => {
    if (!selectedArtifact || !selectedRegistrationId || !purpose.trim()) return;
    void run("The exact artifact version has been submitted for independent file-access approval.", async () => {
      await createPTLArtifactFileAccessRequest(workspaceId, {
        artifact_id: selectedArtifact.artifact_id,
        artifact_version: selectedArtifact.artifact_version,
        recipient_registration_id: selectedRegistrationId,
        purpose: purpose.trim(),
      });
      setSelectedArtifactKey("");
      setSelectedRegistrationId("");
    });
  };

  const decide = (request: PTLArtifactFileAccessRequest, decision: "APPROVED" | "REJECTED") => {
    const reason = (decisionReasons[request.request_id] ?? "").trim();
    if (!reason) {
      setNotice({ tone: "error", message: "Enter an independent decision reason before approving or rejecting this request." });
      return;
    }
    void run(decision === "APPROVED" ? "The recipient grant was issued." : "The request was rejected.", async () => {
      const result = await decidePTLArtifactFileAccessRequest(workspaceId, request.request_id, { decision, reason });
      if (decision === "APPROVED" && result.recipient_file_token && result.recipient_reference) {
        setIssuedCredential(result);
      }
    });
  };

  const revoke = (request: PTLArtifactFileAccessRequest) => {
    const reason = (revokeReasons[request.request_id] ?? "").trim();
    if (!request.grant || !reason) {
      setNotice({ tone: "error", message: "Enter a revocation reason before revoking the unused grant." });
      return;
    }
    void run("The unused recipient file grant was revoked.", async () => {
      await revokePTLArtifactFileAccessGrant(workspaceId, request.grant!.grant_id, { reason });
    });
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
            <h2 className="text-sm font-semibold text-slate-950">Recipient-specific private file access</h2>
            <p className="mt-1 text-xs leading-5 text-slate-600">
              Request, independently approve, time-limit, consume once, and revoke access to one exact allocator PDF or recipient-ready Evidence Bundle version.
              This does not publish the artifact or change its publication and external-access flags.
            </p>
          </div>
          <button type="button" className={buttonClass} onClick={() => void refresh()} disabled={loading || submitting}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
          </button>
        </div>
        <div className="mt-4 grid gap-2 sm:grid-cols-3">
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[10px] uppercase tracking-wide text-slate-500">Eligible exact artifacts</div><div className="mt-1 text-xl font-semibold text-slate-950">{eligibleArtifacts.length}</div></div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[10px] uppercase tracking-wide text-slate-500">Verified allocator recipients</div><div className="mt-1 text-xl font-semibold text-slate-950">{eligibleRecipients.length}</div></div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[10px] uppercase tracking-wide text-slate-500">Pending requests</div><div className="mt-1 text-xl font-semibold text-slate-950">{requests.filter((item) => item.request_status === "PENDING_APPROVAL").length}</div></div>
        </div>
      </section>

      {notice && (
        <div role={notice.tone === "error" ? "alert" : "status"} className={`flex items-start gap-2 rounded-xl border p-3 text-xs ${notice.tone === "error" ? "border-rose-200 bg-rose-50 text-rose-900" : "border-emerald-200 bg-emerald-50 text-emerald-900"}`}>
          {notice.tone === "error" ? <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" /> : <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />}
          <span>{notice.message}</span>
        </div>
      )}

      {issuedCredential?.recipient_file_token && issuedCredential.recipient_reference && (
        <section className="rounded-2xl border border-amber-300 bg-amber-50 p-4" aria-live="polite">
          <div className="flex items-start gap-2">
            <TicketCheck className="mt-0.5 h-4 w-4 shrink-0 text-amber-800" />
            <div className="min-w-0 flex-1">
              <h3 className="text-xs font-semibold text-amber-950">One-time recipient credential — shown once</h3>
              <p className="mt-2 text-[11px] leading-5 text-amber-900">
                Give the recipient this secure download page together with the two values below. The recipient page submits both values as request headers and downloads the authorized file without exposing credentials in the URL.
              </p>
              <a
                href="/external/ptl/recipient-file"
                target="_blank"
                rel="noopener noreferrer"
                className="mt-2 inline-flex items-center rounded-lg border border-amber-400 bg-white px-3 py-2 text-[11px] font-semibold text-amber-950 underline"
              >
                Open recipient download page
              </a>
              <p className="mt-1 text-[11px] leading-5 text-amber-900">
                Send both values to the named registered recipient through an approved out-of-band channel. The token is not stored in the register and cannot be retrieved again.
              </p>
              <div className="mt-3 space-y-2">
                <label className="block text-[10px] font-semibold text-amber-950">Recipient file token</label>
                <div className="flex gap-2">
                  <input readOnly value={issuedCredential.recipient_file_token} className="min-w-0 flex-1 rounded-lg border border-amber-300 bg-white px-3 py-2 font-mono text-[11px] text-slate-900" />
                  <button type="button" className={buttonClass} onClick={() => void copy(issuedCredential.recipient_file_token!)}><Clipboard className="h-3.5 w-3.5" /> Copy</button>
                </div>
                <label className="block text-[10px] font-semibold text-amber-950">Registered recipient reference</label>
                <div className="flex gap-2">
                  <input readOnly value={issuedCredential.recipient_reference} className="min-w-0 flex-1 rounded-lg border border-amber-300 bg-white px-3 py-2 font-mono text-[11px] text-slate-900" />
                  <button type="button" className={buttonClass} onClick={() => void copy(issuedCredential.recipient_reference!)}><Clipboard className="h-3.5 w-3.5" /> Copy</button>
                </div>
              </div>
              <p className="mt-2 text-[10px] text-amber-900">Expires in {Math.round((issuedCredential.token_expires_in_seconds ?? 840) / 60)} minutes. A consumed or revoked grant cannot be replayed.</p>
              <button type="button" className="mt-3 text-[10px] font-semibold text-amber-950 underline" onClick={() => setIssuedCredential(null)}>Hide one-time credential</button>
            </div>
          </div>
        </section>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-4 flex items-center gap-2">
          <FileText className="h-4 w-4 text-slate-600" />
          <h3 className="text-sm font-semibold text-slate-950">Create a file-access request</h3>
        </div>
        {loading ? <p className="text-xs text-slate-500">Loading exact artifacts and recipient registrations…</p> : (
          <div className="grid gap-3 lg:grid-cols-2">
            <label className="text-xs font-medium text-slate-700">
              Exact artifact and version
              <select value={selectedArtifactKey} onChange={(event) => setSelectedArtifactKey(event.target.value)} className={fieldClass}>
                <option value="">Select an eligible artifact version</option>
                {eligibleArtifacts.map((item) => (
                  <option key={item.artifact_id + "|" + item.artifact_version} value={item.artifact_id + "|" + item.artifact_version}>
                    {item.title} · v{item.artifact_version} · {item.artifact_type.replaceAll("_", " ")}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-xs font-medium text-slate-700">
              Verified allocator recipient
              <select value={selectedRegistrationId} onChange={(event) => setSelectedRegistrationId(event.target.value)} className={fieldClass}>
                <option value="">Select verified recipient</option>
                {eligibleRecipients.map((item) => (
                  <option key={item.registration_id} value={item.registration_id}>{item.legal_name} · {item.recipient_reference}</option>
                ))}
              </select>
            </label>
            <label className="text-xs font-medium text-slate-700 lg:col-span-2">
              Request purpose
              <textarea rows={2} maxLength={1000} value={purpose} onChange={(event) => setPurpose(event.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800" />
            </label>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-[10px] leading-5 text-slate-600 lg:col-span-2">
              Only AIV2-linked allocator due-diligence PDF artifacts and explicitly recipient-ready Evidence Bundles are eligible. Internal-only bundles, other audiences, and non-verified registrations are excluded.
            </div>
            <div className="lg:col-span-2">
              <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.disclosure.manage">
                <button type="button" className={primaryClass} onClick={createRequest} disabled={submitting || !selectedArtifact || !selectedRegistrationId || !purpose.trim()}>
                  <ShieldCheck className="h-3.5 w-3.5" /> Submit for independent approval
                </button>
              </EntitlementActionGate>
            </div>
          </div>
        )}
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-950">Request and access register</h3>
            <p className="mt-1 text-[10px] text-slate-500">Exact artifact binding, recipient identity, grant state and immutable audit events.</p>
          </div>
          <select value={filter} onChange={(event) => setFilter(event.target.value)} className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs">
            {["ALL", "PENDING_APPROVAL", "APPROVED", "REJECTED", "CANCELLED"].map((item) => <option key={item} value={item}>{item.replaceAll("_", " ")}</option>)}
          </select>
        </div>
        {loading ? <p className="mt-4 text-xs text-slate-500">Loading request register…</p> : visibleRequests.length === 0 ? (
          <div className="mt-4 rounded-xl border border-dashed border-slate-300 p-7 text-center text-xs text-slate-500">No file-access requests match this filter.</div>
        ) : (
          <div className="mt-4 space-y-3">
            {visibleRequests.map((item) => (
              <article key={item.request_id} className="rounded-xl border border-slate-200 p-4">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <StateBadge value={item.request_status} />
                      <span className="font-mono text-[10px] text-slate-500">{item.request_id}</span>
                    </div>
                    <h4 className="mt-2 text-xs font-semibold text-slate-900">{item.recipient_legal_name} · {item.recipient_reference}</h4>
                    <p className="mt-1 break-all text-[10px] text-slate-600">{item.artifact_type.replaceAll("_", " ")} · {item.artifact_id} · version {item.artifact_version}</p>
                    <p className="mt-1 text-[10px] text-slate-500">Requested {dateLabel(item.created_at)} by user {item.requester_user_id} · {item.purpose}</p>
                  </div>
                  {item.grant && (
                    <div className="text-right text-[10px] text-slate-500">
                      <div>Expires {dateLabel(item.grant.expires_at)}</div>
                      <div className="mt-1 flex items-center gap-1">
                        {item.grant.consumed ? <StateBadge value="DOWNLOAD_CONSUMED" /> : item.grant.revoked ? <StateBadge value="GRANT_REVOKED" /> : <StateBadge value="GRANT_ISSUED" />}
                      </div>
                    </div>
                  )}
                </div>

                {item.request_status === "PENDING_APPROVAL" && (
                  <div className="mt-3 space-y-2 rounded-lg bg-slate-50 p-3">
                    <label className="block text-[10px] font-semibold text-slate-700">
                      Independent decision reason
                      <textarea rows={2} maxLength={2000} value={decisionReasons[item.request_id] ?? ""} onChange={(event) => setDecisionReasons((current) => ({ ...current, [item.request_id]: event.target.value }))} className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-normal" placeholder="Document the basis for approving or rejecting this exact file request." />
                    </label>
                    <div className="flex flex-wrap gap-2">
                      <EntitlementActionGate workspaceId={workspaceId} entitlementKey="feature.public_trust.disclosure.manage">
                        <button type="button" className={primaryClass} disabled={submitting || !(decisionReasons[item.request_id] ?? "").trim()} onClick={() => decide(item, "APPROVED")}>
                          <ShieldCheck className="h-3.5 w-3.5" /> Approve and issue one-time grant
                        </button>
                        <button type="button" className={buttonClass} disabled={submitting || !(decisionReasons[item.request_id] ?? "").trim()} onClick={() => decide(item, "REJECTED")}>
                          <XCircle className="h-3.5 w-3.5" /> Reject
                        </button>
                      </EntitlementActionGate>
                    </div>
                    <p className="text-[10px] text-slate-500">The requester cannot approve their own request. Approval creates one recipient-bound token; the token is returned once and never stored in plaintext.</p>
                  </div>
                )}

                {item.grant && !item.grant.consumed && !item.grant.revoked && (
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
                        {typeof event.event_payload.reason === "string" && event.event_payload.reason.length > 0 && <div className="mt-1 text-slate-600">Reason: {event.event_payload.reason}</div>}
                      </div>
                    ))}
                  </div>
                </details>
              </article>
            ))}
          </div>
        )}
      </section>

      <p className="text-[10px] leading-5 text-slate-500">
        Tokens expire after fifteen minutes at most, are bound to the exact registered recipient reference and artifact version, and can be consumed only once.
        A successful file read also rechecks restricted sources, AIV2 signature trust, SHA-256 and byte length.
      </p>
    </div>
  );
}
