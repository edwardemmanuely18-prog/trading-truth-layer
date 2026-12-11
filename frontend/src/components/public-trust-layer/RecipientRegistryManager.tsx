"use client";

import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import { AlertTriangle, CheckCircle2, RefreshCw, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import {
  createPTLRecipientRegistration,
  listPTLRecipientRegistrations,
  revokePTLRecipientRegistration,
  suspendPTLRecipientRegistration,
  verifyPTLRecipientRegistration,
  type PTLRecipientRegistration,
  type PTLRecipientRegistrationCreate,
  type PTLRecipientRegistryAudienceClass,
} from "@/lib/public-trust-layer-api";

type Props = {
  workspaceId: number;
  audienceClass: string | null;
  value: string;
  onChange: (value: string) => void;
};

const AUDIENCES: PTLRecipientRegistryAudienceClass[] = [
  "ALLOCATOR",
  "REGULATOR",
  "INDEPENDENT_AUDITOR",
  "MANAGEMENT_REPRESENTATIVE",
];

const inputClass = "mt-1.5 h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-800";
const textareaClass = "mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800";
const buttonClass = "rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50";
const primaryButtonClass = "rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50";

type EvidenceSearchResults = Awaited<ReturnType<typeof api.searchV2EvidenceRegistry>>["results"];
type EvidenceDetailContract = {
  workspace_id?: number | null;
  canonical_evidence_id?: string;
  evidence_type?: string;
  evidence_hash?: string;
  evidence_version?: number;
  lifecycle?: string;
  metadata?: unknown;
};
type SelectedEvidence = {
  canonicalEvidenceId: string;
  evidenceVersion: number;
  evidenceSha256: string;
  providerSourceContextId: string;
};

function asRecord(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {};
}

function normalizedIdentity(value: unknown): string {
  return String(value ?? "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLocaleLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

function readable(value: string | null | undefined): string {
  return String(value ?? "").toLowerCase().replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function isGrantEligible(
  registration: PTLRecipientRegistration,
  audienceClass: PTLRecipientRegistryAudienceClass,
): boolean {
  return registration.audience_class === audienceClass
    && registration.lifecycle_state === "VERIFIED"
    && (registration.identity_assurance_level === "DOCUMENTED"
      || registration.identity_assurance_level === "REGISTRY_CONFIRMED")
    && registration.verified_by_user_id !== null
    && registration.verified_by_user_id !== registration.created_by_user_id
    && Boolean(registration.verified_at)
    && registration.evidence_source_type === "EVIDENCE_REGISTRY"
    && Boolean(registration.evidence_sha256 && /^[0-9a-f]{64}$/.test(registration.evidence_sha256))
    && !registration.suspended_at
    && !registration.revoked_at;
}

export default function RecipientRegistryManager({
  workspaceId,
  audienceClass,
  value,
  onChange,
}: Props) {
  const [registrations, setRegistrations] = useState<PTLRecipientRegistration[]>([]);
  const [loading, setLoading] = useState(true);
  const [registryAvailable, setRegistryAvailable] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: "success" | "error"; message: string } | null>(null);  const [creating, setCreating] = useState(false);

  const [showCreate, setShowCreate] = useState(false);
  const [createAudience, setCreateAudience] = useState<PTLRecipientRegistryAudienceClass>("ALLOCATOR");
  const [createMode, setCreateMode] = useState<"new" | "existing">("new");
  const [existingReference, setExistingReference] = useState("");
  const [legalName, setLegalName] = useState("");
  const [institutionType, setInstitutionType] = useState("");
  const [jurisdiction, setJurisdiction] = useState("");
  const [registryAuthority, setRegistryAuthority] = useState("");
  const [externalRegistryReference, setExternalRegistryReference] = useState("");
  const [createReason, setCreateReason] = useState("");
  const [verifyTarget, setVerifyTarget] = useState<string | null>(null);
  const [assurance, setAssurance] = useState<"DOCUMENTED" | "REGISTRY_CONFIRMED">("DOCUMENTED");
  const [evidenceReference, setEvidenceReference] = useState("");
  const [evidenceVersion, setEvidenceVersion] = useState("");
  const [evidenceSha256, setEvidenceSha256] = useState("");
  const [evidenceCandidates, setEvidenceCandidates] = useState<EvidenceSearchResults>([]);
  const [evidenceSearching, setEvidenceSearching] = useState(false);
  const [evidenceLoading, setEvidenceLoading] = useState(false);
  const [evidenceError, setEvidenceError] = useState<string | null>(null);
  const [selectedEvidence, setSelectedEvidence] = useState<SelectedEvidence | null>(null);
  const [verifyReason, setVerifyReason] = useState("");
  const [transitionReason, setTransitionReason] = useState("");
  const [registryQuery, setRegistryQuery] = useState("");
  const [registryAudienceFilter, setRegistryAudienceFilter] = useState("ALL");
  const [registryLifecycleFilter, setRegistryLifecycleFilter] = useState("ALL");
  const evidenceLookupSequence = useRef(0);
  const [busyId, setBusyId] = useState<string | null>(null);  const createInFlightRef = useRef(false);

  const onChangeRef = useRef(onChange);

  useEffect(() => {
    onChangeRef.current = onChange;
  }, [onChange]);

  const refresh = useCallback(async () => {
    setLoading(true);
    setRegistryAvailable(false);
    setRegistrations([]);
    setLoadError(null);
    onChangeRef.current("");
    try {
      const result = await listPTLRecipientRegistrations(workspaceId);
      setRegistrations(Array.isArray(result.items) ? result.items : []);
      setRegistryAvailable(true);
    } catch (error) {
      setRegistrations([]);
      setRegistryAvailable(false);
      const message = error instanceof Error ? error.message.trim() : "";
      setLoadError(!message || /^internal server error$/i.test(message)
        ? "The workspace Recipient Registry could not be read from the primary application database. The registration count is unknown; this does not mean the registry is empty. Confirm that the Recipient Registry schema and runtime role permissions are available on the primary database."
        : message);
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (audienceClass && AUDIENCES.includes(audienceClass as PTLRecipientRegistryAudienceClass)) {
      setCreateAudience(audienceClass as PTLRecipientRegistryAudienceClass);
    }
  }, [audienceClass]);

  const eligible = useMemo(() => {
    if (!audienceClass || !AUDIENCES.includes(audienceClass as PTLRecipientRegistryAudienceClass)) return [];
    return registrations.filter((registration) =>
      isGrantEligible(registration, audienceClass as PTLRecipientRegistryAudienceClass),
    );
  }, [audienceClass, registrations]);

  const filteredRegistrations = useMemo(() => {
    const query = registryQuery.trim().toLocaleLowerCase();
    return registrations.filter((registration) => {
      const matchesQuery = !query
        || registration.legal_name.toLocaleLowerCase().includes(query)
        || registration.recipient_reference.toLocaleLowerCase().includes(query);
      const matchesAudience = registryAudienceFilter === "ALL"
        || registration.audience_class === registryAudienceFilter;
      const matchesLifecycle = registryLifecycleFilter === "ALL"
        || registration.lifecycle_state === registryLifecycleFilter;
      return matchesQuery && matchesAudience && matchesLifecycle;
    });
  }, [registrations, registryQuery, registryAudienceFilter, registryLifecycleFilter]);

  useEffect(() => {
    if (value && (!registryAvailable || !eligible.some((registration) => registration.recipient_reference === value))) {
      onChangeRef.current("");
    }
  }, [eligible, registryAvailable, value]);

  const registrationCountLabel = loading
    ? "Loading registrations..."
    : loadError
      ? "Registration count unavailable"
      : `${registrations.length} workspace registrations`;
  const createMissingFields = [
    ...(createMode === "new"
      ? [
          !legalName.trim() ? "Legal name" : null,
          !institutionType.trim() ? "Institution type" : null,
        ]
      : [
          !/^PTLR-[A-F0-9]{24}$/.test(existingReference.trim())
            ? "valid canonical recipient reference"
            : null,
        ]),
    !createReason.trim() ? "registration reason" : null,
  ].filter((field): field is string => Boolean(field));
  const createBlocked = creating || !registryAvailable || loading || createMissingFields.length > 0;
  const createBlockMessage = loading
    ? "Wait for the Recipient Registry to finish loading."
    : !registryAvailable
      ? loadError ?? "Recipient Registry is currently unavailable."
      : createMissingFields.length > 0
        ? `Complete the following before creating the registration: ${createMissingFields.join(", ")}.`
        : null;

  const runCreate = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (createInFlightRef.current) return;
    createInFlightRef.current = true;
    setCreating(true);
    setNotice(null);
    const payload: PTLRecipientRegistrationCreate = createMode === "existing"
      ? {
          audience_class: createAudience,
          reason: createReason.trim(),
          recipient_reference: existingReference.trim().toUpperCase(),
        }
      : {
          audience_class: createAudience,
          reason: createReason.trim(),
          legal_name: legalName.trim(),
          institution_type: institutionType.trim(),
          ...(jurisdiction.trim() ? { jurisdiction: jurisdiction.trim() } : {}),
          ...(registryAuthority.trim() ? { registry_authority: registryAuthority.trim() } : {}),
          ...(externalRegistryReference.trim()
            ? { external_registry_reference: externalRegistryReference.trim() }
            : {}),
        };

    try {
      await createPTLRecipientRegistration(workspaceId, payload);
      setNotice({ tone: "success", message: "Recipient registration created in PENDING VERIFICATION. A different authorized actor must verify it." });
      setShowCreate(false);
      setCreateReason("");
      setExistingReference("");
      setLegalName("");
      setInstitutionType("");
      setJurisdiction("");
      setRegistryAuthority("");
      setExternalRegistryReference("");
      await refresh();
    } catch (error) {
      setNotice({ tone: "error", message: error instanceof Error ? error.message : "Recipient registration could not be created." });
    } finally {
      createInFlightRef.current = false;
      setCreating(false);
    }
  };

  const clearEvidenceSelection = () => {
    setSelectedEvidence(null);
    setEvidenceReference("");
    setEvidenceVersion("");
    setEvidenceSha256("");
    setEvidenceError(null);
  };

  const searchEvidenceForRegistration = async (registration: PTLRecipientRegistration) => {
    const requestId = ++evidenceLookupSequence.current;
    setEvidenceSearching(true);
    setEvidenceCandidates([]);
    setEvidenceError(null);
    clearEvidenceSelection();
    try {
      const response = await api.searchV2EvidenceRegistry(workspaceId, registration.legal_name);
      if (requestId !== evidenceLookupSequence.current) return;
      if (response.workspace_id !== workspaceId) {
        throw new Error("Evidence Registry search returned a different workspace. Results were withheld.");
      }
      const candidates = (Array.isArray(response.results) ? response.results : []).filter((item) =>
        String(item.evidence_type ?? "").toUpperCase() === "INSTITUTIONAL_SOURCE_RECORD"
        && String(item.lifecycle ?? "").toUpperCase() === "REGISTERED"
        && Number.isInteger(Number(item.evidence_version))
        && Number(item.evidence_version) >= 1
        && /^[0-9a-f]{64}$/i.test(String(item.evidence_hash ?? "")),
      );
      setEvidenceCandidates(candidates);
      if (candidates.length === 0) {
        setEvidenceError(`No registered institutional source evidence was found for ${registration.legal_name} in this workspace. Register suitable legal-entity evidence in Evidence Registry before verification.`);
      }
    } catch (error) {
      if (requestId !== evidenceLookupSequence.current) return;
      setEvidenceError(error instanceof Error ? error.message : "Evidence Registry search failed.");
    } finally {
      if (requestId === evidenceLookupSequence.current) setEvidenceSearching(false);
    }
  };

  const selectEvidenceRecord = async (registration: PTLRecipientRegistration, canonicalEvidenceId: string) => {
    const reference = canonicalEvidenceId.trim();
    if (!reference) {
      evidenceLookupSequence.current += 1;
      setEvidenceLoading(false);
      clearEvidenceSelection();
      return;
    }
    const requestId = ++evidenceLookupSequence.current;
    setEvidenceLoading(true);
    setEvidenceError(null);
    clearEvidenceSelection();
    try {
      const detail = await api.getV2EvidenceRecord(workspaceId, reference) as unknown as EvidenceDetailContract;
      if (requestId !== evidenceLookupSequence.current) return;
      if (detail.workspace_id !== workspaceId || detail.canonical_evidence_id !== reference) {
        throw new Error("The Evidence Registry detail did not match the selected workspace and canonical evidence identifier.");
      }
      if (String(detail.evidence_type ?? "").toUpperCase() !== "INSTITUTIONAL_SOURCE_RECORD") {
        throw new Error("Recipient verification requires an institutional source record.");
      }
      if (String(detail.lifecycle ?? "").toUpperCase() !== "REGISTERED") {
        throw new Error("The selected Evidence Registry record is not in REGISTERED lifecycle.");
      }
      const version = Number(detail.evidence_version);
      const digest = String(detail.evidence_hash ?? "").toLowerCase();
      if (!Number.isInteger(version) || version < 1 || !/^[0-9a-f]{64}$/.test(digest)) {
        throw new Error("The selected Evidence Registry record has an invalid canonical version or SHA-256 fingerprint.");
      }
      const metadata = asRecord(detail.metadata);
      const sourceFields = asRecord(metadata.institutional_source_fields);
      if (String(metadata.institutional_source_record_type ?? "").toUpperCase() !== "LEGAL_ENTITY") {
        throw new Error("The selected evidence does not contain a legal-entity identity projection.");
      }
      if (normalizedIdentity(sourceFields.legal_name) !== normalizedIdentity(registration.legal_name)) {
        throw new Error("The selected evidence legal name does not match this recipient registration.");
      }
      if (registration.jurisdiction
        && normalizedIdentity(sourceFields.jurisdiction) !== normalizedIdentity(registration.jurisdiction)) {
        throw new Error("The selected evidence jurisdiction does not match this recipient registration.");
      }
      const providerSourceContextId = String(metadata.provider_source_context_id ?? "").trim();
      if (!providerSourceContextId) {
        throw new Error("The selected evidence has no linked Provider Source Context. It cannot be used for recipient verification.");
      }
      setSelectedEvidence({
        canonicalEvidenceId: reference,
        evidenceVersion: version,
        evidenceSha256: digest,
        providerSourceContextId,
      });
      setEvidenceReference(reference);
      setEvidenceVersion(String(version));
      setEvidenceSha256(digest);
    } catch (error) {
      if (requestId !== evidenceLookupSequence.current) return;
      setEvidenceError(error instanceof Error ? error.message : "The selected Evidence Registry record could not be validated.");
    } finally {
      if (requestId === evidenceLookupSequence.current) setEvidenceLoading(false);
    }
  };

  const openVerification = (registration: PTLRecipientRegistration) => {
    if (verifyTarget === registration.registration_id) {
      evidenceLookupSequence.current += 1;
      setVerifyTarget(null);
      setEvidenceCandidates([]);
      setEvidenceSearching(false);
      setEvidenceLoading(false);
      clearEvidenceSelection();
      return;
    }
    setVerifyTarget(registration.registration_id);
    setNotice(null);
    setVerifyReason("");
    setAssurance(registration.registry_authority?.trim() && registration.external_registry_reference?.trim()
      ? "REGISTRY_CONFIRMED"
      : "DOCUMENTED");
    void searchEvidenceForRegistration(registration);
  };

  const runVerify = async (registration: PTLRecipientRegistration) => {
    if (!verifyReason.trim() || !selectedEvidence
      || !evidenceReference.trim()
      || !/^[0-9a-f]{64}$/.test(evidenceSha256)
      || !Number.isInteger(Number(evidenceVersion))
      || Number(evidenceVersion) < 1) return;

    setBusyId(registration.registration_id);
    setNotice(null);
    try {
      await verifyPTLRecipientRegistration(workspaceId, registration.registration_id, {
        identity_assurance_level: assurance,
        evidence_source_type: "EVIDENCE_REGISTRY",
        evidence_reference: selectedEvidence.canonicalEvidenceId,
        evidence_version: selectedEvidence.evidenceVersion,
        evidence_sha256: selectedEvidence.evidenceSha256,
        reason: verifyReason.trim(),
      });
      setNotice({ tone: "success", message: "Independent recipient verification recorded." });
      setVerifyTarget(null);
      setVerifyReason("");
      clearEvidenceSelection();
      setEvidenceCandidates([]);
      await refresh();
    } catch (error) {
      setNotice({ tone: "error", message: error instanceof Error ? error.message : "Recipient verification failed." });
    } finally {
      setBusyId(null);
    }
  };

  const runTransition = async (registration: PTLRecipientRegistration, transition: "suspend" | "revoke") => {
    if (!transitionReason.trim()) return;
    if (transition === "revoke"
      && !window.confirm("Revoke this recipient registration permanently? This is terminal and cannot be reversed.")) return;

    setBusyId(registration.registration_id);
    setNotice(null);
    try {
      const payload = { reason: transitionReason.trim() };
      if (transition === "suspend") {
        await suspendPTLRecipientRegistration(workspaceId, registration.registration_id, payload);
        setNotice({ tone: "success", message: "Recipient registration suspended. It is no longer eligible for new grants." });
      } else {
        await revokePTLRecipientRegistration(workspaceId, registration.registration_id, payload);
        setNotice({ tone: "success", message: "Recipient registration revoked permanently." });
        if (value === registration.recipient_reference) onChange("");
      }
      setTransitionReason("");
      await refresh();
    } catch (error) {
      setNotice({ tone: "error", message: error instanceof Error ? error.message : "Recipient lifecycle transition failed." });
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-3">
      <div>
        <label className="block text-xs font-medium text-slate-700">
          Verified registered recipient
          <select
            value={value}
            onChange={(event) => onChange(event.target.value)}
            disabled={!registryAvailable || loading || !audienceClass || audienceClass === "INTERNAL_USER"}
            className={inputClass}
          >
            <option value="">
              {!audienceClass
                ? "Select a disclosure snapshot first"
                : loading
                  ? "Loading verified registrations..."
                  : "Select an active verified recipient matching this audience"}
            </option>
            {eligible.map((registration) => (
              <option key={registration.registration_id} value={registration.recipient_reference}>
                {registration.legal_name} · {registration.recipient_reference}
              </option>
            ))}
          </select>
        </label>
        {eligible.find((registration) => registration.recipient_reference === value) && (
          <div className="mt-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-[11px] text-emerald-950">
            <div className="flex items-center gap-2 font-semibold">
              <CheckCircle2 className="h-3.5 w-3.5" /> Verified registration selected
            </div>
            {(() => {
              const selected = eligible.find((registration) => registration.recipient_reference === value)!;
              return (
                <>
                  <div className="mt-1 font-mono">{selected.recipient_reference}</div>
                  <div className="mt-1">{selected.legal_name} · {readable(selected.audience_class)} · {readable(selected.identity_assurance_level)}</div>
                  <div className="mt-1">Evidence: {selected.evidence_source_type} · {selected.event_count} lifecycle events · Chain {selected.event_chain_integrity}</div>
                </>
              );
            })()}
          </div>
        )}
        {registryAvailable && !loading && eligible.length === 0 && audienceClass !== "INTERNAL_USER" && (
          <p role="note" className="mt-2 text-[11px] leading-5 text-amber-800">
            No independently verified, active Evidence Registry-backed registration currently matches {readable(audienceClass)}.
            Register and independently verify the recipient before issuing an external grant.
          </p>
        )}
      </div>

      {notice && (
        <div
          role={notice.tone === "success" ? "status" : "alert"}
          aria-live={notice.tone === "success" ? "polite" : "assertive"}
          aria-atomic="true"
          className={`rounded-lg border p-3 text-xs ${
            notice.tone === "success"
              ? "border-emerald-200 bg-emerald-50 text-emerald-900"
              : "border-rose-200 bg-rose-50 text-rose-900"
          }`}
        >
          {notice.message}
        </div>
      )}
      <details className="rounded-lg border border-slate-200 bg-slate-50 p-3" open>
        <summary className="cursor-pointer text-xs font-semibold text-slate-800">
          Recipient Registry management · {registrationCountLabel}
        </summary>
        <div className="mt-3 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-[11px] text-slate-600">
              Workspace-scoped canonical identities, independent evidence verification and append-only lifecycle governance.
            </p>
            <button type="button" className={buttonClass} onClick={() => void refresh()} disabled={loading}>
              <RefreshCw className="mr-1 inline h-3.5 w-3.5" /> Refresh registry
            </button>
          </div>

          {loading && <p className="text-xs text-slate-500">Loading workspace recipient registrations…</p>}
          {loadError && (
            <div role="alert" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs leading-5 text-amber-950">
              <div className="flex items-center gap-2 font-semibold">
                <AlertTriangle className="h-4 w-4" /> Recipient Registry unavailable
              </div>
              <p className="mt-1">{loadError}</p>
              <p className="mt-1">No manual or unverified-reference fallback is available. Confirm the Recipient Registry schema and runtime permissions on the production primary database.</p>
            </div>
          )}


          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-semibold text-slate-800">Registration register</span>
            <button
              type="button"
              className={primaryButtonClass}
              onClick={() => setShowCreate((current) => !current)}
              disabled={!registryAvailable || loading}
            >
              {showCreate ? "Close registration form" : "Register recipient"}
            </button>
          </div>

          {showCreate && (
            <form onSubmit={(event) => void runCreate(event)} aria-busy={creating} className="space-y-3 rounded-lg border border-slate-200 bg-white p-3">
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block text-xs font-medium text-slate-700">
                  Recipient audience
                  <select value={createAudience} onChange={(event) => setCreateAudience(event.target.value as PTLRecipientRegistryAudienceClass)} className={inputClass}>
                    {AUDIENCES.map((item) => <option key={item} value={item}>{readable(item)}</option>)}
                  </select>
                </label>
                <label className="block text-xs font-medium text-slate-700">
                  Identity source
                  <select value={createMode} onChange={(event) => setCreateMode(event.target.value as "new" | "existing")} className={inputClass}>
                    <option value="new">Create a new canonical recipient identity</option>
                    <option value="existing">Register an existing canonical PTLR reference</option>
                  </select>
                </label>
              </div>

              {createMode === "existing" ? (
                <label className="block text-xs font-medium text-slate-700">
                  Canonical recipient reference
                  <input
                    required
                    minLength={29}
                    maxLength={29}
                    pattern="PTLR-[A-Fa-f0-9]{24}"
                    value={existingReference}
                    onChange={(event) => setExistingReference(event.target.value.toUpperCase())}
                    className={inputClass}
                    placeholder="PTLR- followed by 24 hexadecimal characters"
                  />
                </label>
              ) : (
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block text-xs font-medium text-slate-700">
                    Legal name
                    <input required maxLength={512} value={legalName} onChange={(event) => setLegalName(event.target.value)} className={inputClass} />
                  </label>
                  <label className="block text-xs font-medium text-slate-700">
                    Institution type
                    <input required maxLength={128} value={institutionType} onChange={(event) => setInstitutionType(event.target.value)} className={inputClass} placeholder="e.g. Pension Fund" />
                  </label>
                  <label className="block text-xs font-medium text-slate-700">
                    Jurisdiction
                    <input maxLength={128} value={jurisdiction} onChange={(event) => setJurisdiction(event.target.value)} className={inputClass} />
                  </label>
                  <label className="block text-xs font-medium text-slate-700">
                    Registry authority
                    <input maxLength={256} value={registryAuthority} onChange={(event) => setRegistryAuthority(event.target.value)} className={inputClass} />
                  </label>
                  <label className="block text-xs font-medium text-slate-700 sm:col-span-2">
                    External registry reference
                    <input maxLength={256} value={externalRegistryReference} onChange={(event) => setExternalRegistryReference(event.target.value)} className={inputClass} />
                  </label>
                </div>
              )}

              <label className="block text-xs font-medium text-slate-700">
                Registration reason
                <textarea required minLength={1} maxLength={2000} rows={2} value={createReason} onChange={(event) => setCreateReason(event.target.value)} className={textareaClass} />
              </label>
              <p className="text-[11px] leading-5 text-slate-500">
                New registrations begin in PENDING VERIFICATION. The creating actor cannot verify their own registration.
              </p>              {createBlockMessage && !creating && (
                <p
                  id="recipient-registration-create-hint"
                  role="status"
                  aria-live="polite"
                  className="text-[11px] leading-5 text-amber-800"
                >
                  {createBlockMessage}
                </p>
              )}
              <button
                type="submit"
                className={primaryButtonClass}
                disabled={createBlocked}
                aria-describedby={createBlockMessage && !creating ? "recipient-registration-create-hint" : undefined}
              >
                {creating ? (
                  <>
                    <RefreshCw className="mr-1 inline h-3.5 w-3.5 animate-spin" />
                    Creating registrationâ€¦
                  </>
                ) : "Create pending registration"}
              </button>
            </form>
          )}

          {!loading && registryAvailable && registrations.length === 0 && (
            <p className="text-xs text-slate-500">No recipient registrations exist in this workspace.</p>
          )}

          <div className="space-y-2">
            <div className="grid gap-2 md:grid-cols-[minmax(0,1fr)_170px_190px]">
              <label className="block text-[11px] font-medium text-slate-700">
                Search registrations
                <input type="search" value={registryQuery} onChange={(event) => setRegistryQuery(event.target.value)} className={inputClass} placeholder="Legal name or canonical PTLR reference" aria-label="Search recipient registrations" />
              </label>
              <label className="block text-[11px] font-medium text-slate-700">
                Audience
                <select value={registryAudienceFilter} onChange={(event) => setRegistryAudienceFilter(event.target.value)} className={inputClass}>
                  <option value="ALL">All audiences</option>
                  {AUDIENCES.map((item) => <option key={item} value={item}>{readable(item)}</option>)}
                </select>
              </label>
              <label className="block text-[11px] font-medium text-slate-700">
                Lifecycle status
                <select value={registryLifecycleFilter} onChange={(event) => setRegistryLifecycleFilter(event.target.value)} className={inputClass}>
                  <option value="ALL">All statuses</option>
                  <option value="PENDING_VERIFICATION">Pending verification</option>
                  <option value="VERIFIED">Verified</option>
                  <option value="SUSPENDED">Suspended</option>
                  <option value="REVOKED">Revoked</option>
                </select>
              </label>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-slate-500">
              <span>Showing {filteredRegistrations.length} of {registrations.length} workspace registrations</span>
              <span>Scroll within the register to review additional recipients</span>
            </div>
            <div className="max-h-[460px] overflow-y-auto overflow-x-hidden rounded-lg border border-slate-200 bg-white">
              <table className="w-full table-fixed border-collapse text-left text-xs"><colgroup><col style={{ width: "22%" }} /><col style={{ width: "20%" }} /><col style={{ width: "14%" }} /><col style={{ width: "16%" }} /><col style={{ width: "28%" }} /></colgroup>
                <thead className="sticky top-0 z-20 bg-slate-950 text-white">
                  <tr className="text-[10px] font-semibold uppercase tracking-wide">
                    <th scope="col" className="min-w-0 whitespace-normal break-words px-2 py-3 text-[9px] leading-3 sm:px-3">Recipient</th>
                    <th scope="col" className="min-w-0 whitespace-normal break-words px-2 py-3 text-[9px] leading-3 sm:px-3">Canonical reference</th>
                    <th scope="col" className="min-w-0 whitespace-normal break-words px-2 py-3 text-[9px] leading-3 sm:px-3">Audience</th>
                    <th scope="col" className="min-w-0 whitespace-normal break-words px-2 py-3 text-[9px] leading-3 sm:px-3">Lifecycle</th>
                    <th scope="col" className="min-w-0 whitespace-normal break-words px-2 py-3 text-[9px] leading-3 sm:px-3">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredRegistrations.map((registration) => (
                    <Fragment key={registration.registration_id}>
                      <tr className="border-b border-slate-200 align-top last:border-0">
                        <td className="min-w-0 break-words px-2 py-3 sm:px-3">
                          <div className="min-w-0 break-words font-semibold text-slate-900 [overflow-wrap:anywhere]">{registration.legal_name}</div>
                          <div className="mt-1 text-[10px] text-slate-500">
                            Created by #{registration.created_by_user_id}
                            {registration.verified_by_user_id !== null ? ` · Verified by #${registration.verified_by_user_id}` : " · Awaiting independent verification"}
                            {" · "}{registration.event_count} events · Chain {registration.event_chain_integrity}
                          </div>
                        </td>
                        <td className="min-w-0 break-all px-2 py-3 font-mono text-[10px] text-slate-600 sm:px-3">{registration.recipient_reference}</td>
                        <td className="min-w-0 break-words px-2 py-3 text-slate-700 [overflow-wrap:anywhere] sm:px-3">{readable(registration.audience_class)}</td>
                        <td className="min-w-0 px-2 py-3 sm:px-3">
                          <span className={`inline-flex max-w-full whitespace-normal break-words rounded-full px-2 py-1 text-[10px] font-semibold ${
                            registration.lifecycle_state === "VERIFIED" ? "bg-emerald-100 text-emerald-800"
                              : registration.lifecycle_state === "REVOKED" ? "bg-rose-100 text-rose-800"
                                : "bg-amber-100 text-amber-900"
                          }`}>{readable(registration.lifecycle_state)}</span>
                          <div className="mt-1 text-[10px] text-slate-500">{readable(registration.identity_assurance_level)} · v{registration.version_number}</div>
                        </td>
                        <td className="min-w-0 px-2 py-3 sm:px-3">
                          <div className="flex min-w-0 flex-wrap gap-1.5">
                            {(registration.lifecycle_state === "PENDING_VERIFICATION" || registration.lifecycle_state === "SUSPENDED") && (
                              <button type="button" className={`${buttonClass} max-w-full whitespace-normal break-words`} onClick={() => openVerification(registration)} disabled={!registryAvailable || busyId !== null || evidenceSearching || evidenceLoading}>
                                <ShieldCheck className="mr-1 inline h-3.5 w-3.5" />{registration.lifecycle_state === "SUSPENDED" ? "Reverify" : "Verify"}
                              </button>
                            )}
                            {registration.lifecycle_state === "VERIFIED" && (
                              <button type="button" className={`${buttonClass} max-w-full whitespace-normal break-words`} onClick={() => void runTransition(registration, "suspend")} disabled={!registryAvailable || busyId !== null || !transitionReason.trim()}>Suspend</button>
                            )}
                            {registration.lifecycle_state !== "REVOKED" && (
                              <button type="button" className="max-w-full whitespace-normal break-words rounded-lg border border-rose-200 px-2.5 py-2 text-[10px] font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50" onClick={() => void runTransition(registration, "revoke")} disabled={!registryAvailable || busyId !== null || !transitionReason.trim()}>Revoke</button>
                            )}
                          </div>
                        </td>
                      </tr>
                      {verifyTarget === registration.registration_id && (
                        <tr className="border-b border-slate-200 bg-slate-50">
                          <td colSpan={5} className="min-w-0 p-2 sm:p-3">
                            <div className="w-full min-w-0 max-w-full space-y-3 rounded-lg border border-slate-200 bg-white p-3">
                              <div>
                                <div className="text-xs font-semibold text-slate-800">Independent Evidence Registry verification</div>
                                <p className="mt-1 text-[10px] leading-4 text-slate-500">TTL searches this workspace for registered institutional source evidence matching {registration.legal_name}. Select the canonical record; its reference, version and SHA-256 are populated automatically.</p>
                              </div>
                              <div className="grid min-w-0 gap-2 sm:grid-cols-2">
                                <div className="rounded-lg border border-slate-200 bg-slate-50 p-2">
                                  <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Identity assurance</div>
                                  <div className="mt-1 text-xs font-semibold text-slate-800">{assurance === "REGISTRY_CONFIRMED" ? "Registry confirmed" : "Documented"}</div>
                                  <div className="mt-1 text-[10px] text-slate-500">Derived from the registration's recorded registry authority and external reference.</div>
                                </div>
                                <div className="rounded-lg border border-slate-200 bg-slate-50 p-2">
                                  <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Evidence source</div>
                                  <div className="mt-1 text-xs font-semibold text-slate-800">EVIDENCE_REGISTRY</div>
                                  <div className="mt-1 text-[10px] text-slate-500">Canonical workspace Evidence Registry</div>
                                </div>
                              </div>
                              <label className="block text-[11px] font-medium text-slate-700">
                                Matching Evidence Registry record
                                <select className={inputClass + " w-full min-w-0 max-w-full"} value={selectedEvidence?.canonicalEvidenceId ?? ""} onChange={(event) => void selectEvidenceRecord(registration, event.target.value)} disabled={evidenceSearching || evidenceLoading || evidenceCandidates.length === 0}>
                                  <option value="">{evidenceSearching ? "Searching Evidence Registry…" : evidenceCandidates.length ? "Select the matching legal-entity evidence record" : "No eligible search results"}</option>
                                  {evidenceCandidates.map((candidate) => (
                                    <option key={candidate.canonical_evidence_id} value={candidate.canonical_evidence_id}>
                                      {candidate.canonical_evidence_id} · v{candidate.evidence_version} · {candidate.registered_at ?? "Registered date unavailable"}
                                    </option>
                                  ))}
                                </select>
                              </label>
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <p className="text-[10px] text-slate-500">Search scope: current workspace · recipient legal name: {registration.legal_name}</p>
                                <button type="button" className={buttonClass} onClick={() => void searchEvidenceForRegistration(registration)} disabled={evidenceSearching || evidenceLoading}>
                                  {evidenceSearching ? "Searching…" : "Refresh evidence matches"}
                                </button>
                              </div>
                              {evidenceLoading && <p role="status" className="text-[11px] text-slate-500">Retrieving and validating the selected canonical record…</p>}
                              {evidenceError && <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 p-2 text-[11px] leading-5 text-amber-900">{evidenceError}</p>}
                              {selectedEvidence && (
                                <div className="grid min-w-0 gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-[10px] text-emerald-950 sm:grid-cols-2">
                                  <div><div className="font-semibold">Canonical evidence reference</div><div className="mt-1 break-all font-mono">{selectedEvidence.canonicalEvidenceId}</div></div>
                                  <div><div className="font-semibold">Evidence version</div><div className="mt-1">{selectedEvidence.evidenceVersion}</div></div>
                                  <div className="sm:col-span-2"><div className="font-semibold">Canonical SHA-256</div><div className="mt-1 break-all font-mono">{selectedEvidence.evidenceSha256}</div></div>
                                  <div className="sm:col-span-2"><div className="font-semibold">Provider Source Context</div><div className="mt-1 break-all font-mono">{selectedEvidence.providerSourceContextId}</div></div>
                                </div>
                              )}
                              <label className="block text-[11px] font-medium text-slate-700">
                                Verification reason
                                <textarea required minLength={1} maxLength={2000} rows={2} value={verifyReason} onChange={(event) => setVerifyReason(event.target.value)} className={textareaClass} placeholder="Explain why the selected evidence independently substantiates this recipient identity." />
                              </label>
                              <div className="flex flex-wrap gap-2">
                                <button type="button" className={primaryButtonClass} onClick={() => void runVerify(registration)} disabled={busyId !== null || evidenceLoading || !selectedEvidence || !verifyReason.trim()}>
                                  {busyId === registration.registration_id ? "Submitting verification…" : "Submit independent verification"}
                                </button>
                                <button type="button" className={buttonClass} onClick={() => openVerification(registration)} disabled={busyId !== null}>Cancel</button>
                              </div>
                              <p className="text-[10px] leading-4 text-slate-500">The backend independently revalidates workspace, registered lifecycle, legal-entity identity, evidence version and hash, established Provider Source Context, production source environment, assurance requirements and maker-checker separation before accepting verification.</p>
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
                  {filteredRegistrations.length === 0 && (
                    <tr><td colSpan={5} className="px-3 py-8 text-center text-xs text-slate-500">No recipient registrations match the current search and filters.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          {registrations.length > 0 && (
            <label className="block text-xs font-medium text-slate-700">
              Reason for suspension or terminal revocation
              <textarea rows={2} maxLength={2000} value={transitionReason} onChange={(event) => setTransitionReason(event.target.value)} className={textareaClass} placeholder="Provide a reason before suspending or revoking a registration." />
            </label>
          )}
          <p className="text-[10px] leading-4 text-slate-500">
            Registry lifecycle is workspace-scoped. Suspension can be reversed through a new independent verification; revocation is terminal.
            Lifecycle actions are recorded in the append-only hash-chained registry event ledger.
          </p>
        </div>
      </details>
    </div>
  );
}