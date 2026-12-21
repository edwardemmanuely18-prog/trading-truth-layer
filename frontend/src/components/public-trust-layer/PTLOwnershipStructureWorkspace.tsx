"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertTriangle, CirclePlus, LoaderCircle, Save, Send, ShieldCheck, Trash2 } from "lucide-react";
import PTLOperationPendingGate from "@/components/entitlement/PTLOperationPendingGate";
import {
  getPTLOwnershipStructure,
  reviewPTLOwnershipStructure,
  savePTLOwnershipStructureDraft,
  submitPTLOwnershipStructure,
  withdrawPTLOwnershipStructure,
  type PTLOwnershipEntity,
  type PTLOwnershipRelationship,
  type PTLOwnershipStructurePayload,
  type PTLOwnershipStructureResponse,
} from "@/lib/public-trust-layer-api";

const RELATIONSHIP_TYPES: PTLOwnershipRelationship["relationship_type"][] = [
  "SHAREHOLDER_OF",
  "BENEFICIAL_OWNER_OF",
  "CONTROLS",
  "PARENT_OF",
  "VOTING_RIGHTS_HOLDER_OF",
  "NOMINEE_FOR",
  "TRUSTEE_OF",
  "SETTLOR_OF",
  "BENEFICIARY_OF",
];

const inputClass = "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800";
const labelClass = "block space-y-1 text-[11px] font-medium text-slate-700";

function todayLocal(): string {
  const now = new Date();
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
}

function displayLabel(value: string): string {
  return value.toLowerCase().split("_").map((part) => part.charAt(0).toUpperCase() + part.slice(1)).join(" ");
}

function errorMessage(value: unknown): string {
  if (value instanceof Error) return value.message;
  if (typeof value === "string") return value;
  return "The ownership operation could not be completed.";
}

function newId(): string {
  return crypto.randomUUID();
}

function emptyPayload(asOfDate = ""): PTLOwnershipStructurePayload {
  return { as_of_date: asOfDate, entities: [], relationships: [], evidence_references: [] };
}

export default function PTLOwnershipStructureWorkspace({
  workspaceId,
  subjectId,
}: {
  workspaceId: number;
  subjectId: string;
}) {
  const [record, setRecord] = useState<PTLOwnershipStructureResponse | null>(null);
  const [payload, setPayload] = useState<PTLOwnershipStructurePayload>(emptyPayload);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [entityType, setEntityType] = useState<PTLOwnershipEntity["entity_type"]>("LEGAL_ENTITY");
  const [entityName, setEntityName] = useState("");
  const [entityLegalName, setEntityLegalName] = useState("");
  const [entityJurisdiction, setEntityJurisdiction] = useState("");
  const [entityRegistrationAuthority, setEntityRegistrationAuthority] = useState("");
  const [entityRegistrationReference, setEntityRegistrationReference] = useState("");
  const [relationshipSource, setRelationshipSource] = useState("");
  const [relationshipTargetKind, setRelationshipTargetKind] = useState<"ENTITY" | "SUBJECT">("SUBJECT");
  const [relationshipTarget, setRelationshipTarget] = useState("");
  const [relationshipType, setRelationshipType] = useState<PTLOwnershipRelationship["relationship_type"]>("SHAREHOLDER_OF");
  const [ownershipNature, setOwnershipNature] = useState<PTLOwnershipRelationship["ownership_nature"]>("DIRECT");
  const [percentageBasis, setPercentageBasis] = useState<PTLOwnershipRelationship["percentage_basis"]>("SHARE_CAPITAL");
  const [percentage, setPercentage] = useState("");
  const [effectiveFrom, setEffectiveFrom] = useState("");
  const [effectiveTo, setEffectiveTo] = useState("");
  const [evidenceId, setEvidenceId] = useState("");
  const [evidenceVersion, setEvidenceVersion] = useState("1");
  const [evidenceHash, setEvidenceHash] = useState("");
  const [evidenceRole, setEvidenceRole] = useState<PTLOwnershipStructurePayload["evidence_references"][number]["evidentiary_role"]>("SUPPORTS_OWNERSHIP");
  const [evidenceReferencesExpanded, setEvidenceReferencesExpanded] = useState(false);
  const [declarantCapacity, setDeclarantCapacity] = useState("");
  const [attestationStatement, setAttestationStatement] = useState("I confirm that this ownership declaration is complete and accurate to the best of my knowledge and authority.");
  const [reviewReason, setReviewReason] = useState("");
  const [withdrawReason, setWithdrawReason] = useState("");
  const current = record?.current ?? null;

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await getPTLOwnershipStructure(workspaceId, subjectId);
      if (result.workspace_id !== workspaceId || result.subject_id !== subjectId || result.subject_type !== "INSTITUTION") {
        throw new Error("The ownership response did not match the requested workspace and institution subject.");
      }
      setRecord(result);
      setPayload(result.current?.structure_payload ?? emptyPayload(todayLocal()));
      setDirty(false);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setLoading(false);
    }
  }, [workspaceId, subjectId]);

  useEffect(() => { void refresh(); }, [refresh]);

  const entityNames = useMemo(() => new Map(payload.entities.map((entity) => [entity.entity_ref, entity.display_name])), [payload.entities]);

  const markDirty = (next: PTLOwnershipStructurePayload) => {
    setPayload(next);
    setDirty(true);
    setNotice(null);
  };

  const addEntity = () => {
    if (!entityName.trim()) return;
    const entity: PTLOwnershipEntity = {
      entity_ref: newId(),
      entity_type: entityType,
      display_name: entityName.trim(),
      legal_name: entityLegalName.trim() || null,
      jurisdiction: entityJurisdiction.trim() || null,
      registration_authority: entityRegistrationAuthority.trim() || null,
      registration_reference: entityRegistrationReference.trim() || null,
    };
    markDirty({ ...payload, entities: [...payload.entities, entity] });
    setEntityName("");
    setEntityLegalName("");
    setEntityJurisdiction("");
    setEntityRegistrationAuthority("");
    setEntityRegistrationReference("");
  };

  const addRelationship = () => {
    if (!relationshipSource || (relationshipSource === "PTL_SUBJECT" && relationshipTargetKind === "SUBJECT") || (relationshipTargetKind === "ENTITY" && !relationshipTarget)) return;
    const relationship: PTLOwnershipRelationship = {
      relationship_ref: newId(),
      source_kind: relationshipSource === "PTL_SUBJECT" ? "SUBJECT" : "ENTITY",
      source_entity_ref: relationshipSource === "PTL_SUBJECT" ? null : relationshipSource,
      target_kind: relationshipTargetKind,
      target_entity_ref: relationshipTargetKind === "ENTITY" ? relationshipTarget : null,
      relationship_type: relationshipType,
      ownership_nature: ownershipNature,
      percentage_basis: percentage ? percentageBasis : "NOT_STATED",
      percentage: percentage.trim() || null,
      effective_from: effectiveFrom || null,
      effective_to: effectiveTo || null,
    };
    markDirty({ ...payload, relationships: [...payload.relationships, relationship] });
    setRelationshipSource("");
    setRelationshipTarget("");
    setPercentage("");
    setEffectiveFrom("");
    setEffectiveTo("");
  };

  const addEvidenceReference = () => {
    if (!evidenceId.trim() || !evidenceHash.trim() || !/^\d+$/.test(evidenceVersion)) return;
    markDirty({
      ...payload,
      evidence_references: [...payload.evidence_references, {
        canonical_evidence_id: evidenceId.trim(),
        evidence_version: Number(evidenceVersion),
        evidence_hash: evidenceHash.trim(),
        evidentiary_role: evidenceRole,
      }],
    });
    setEvidenceId("");
    setEvidenceHash("");
    setEvidenceVersion("1");
  };

  const saveDraft = async () => {
    setBusy(true); setError(null); setNotice(null);
    try {
      const response = await savePTLOwnershipStructureDraft(workspaceId, subjectId, {
        ...payload,
        expected_version: current?.record_version ?? 0,
      });
      setRecord(response);
      setPayload(response.current?.structure_payload ?? emptyPayload());
      setDirty(false);
      setNotice(`Ownership declaration draft saved as version ${response.current?.record_version ?? "—"}.`);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  };

  const submit = async () => {
    if (!current || dirty) return;
    setBusy(true); setError(null); setNotice(null);
    try {
      const response = await submitPTLOwnershipStructure(workspaceId, subjectId, {
        expected_version: current.record_version,
        attestation_confirmed: true,
        declarant_capacity: declarantCapacity,
        declaration_statement: attestationStatement,
      });
      setRecord(response);
      setPayload(response.current?.structure_payload ?? emptyPayload());
      setNotice(`Ownership declaration submitted as version ${response.current?.record_version ?? "—"}. A separate workspace reviewer is required.`);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  };

  const review = async (decision: "ACCEPTED" | "CONFLICTED") => {
    if (!current) return;
    setBusy(true); setError(null); setNotice(null);
    try {
      const response = await reviewPTLOwnershipStructure(workspaceId, subjectId, {
        expected_version: current.record_version,
        decision,
        review_reason: reviewReason,
      });
      setRecord(response);
      setPayload(response.current?.structure_payload ?? emptyPayload());
      setReviewReason("");
      setNotice(decision === "ACCEPTED" ? "Workspace review recorded. This is not independent legal verification." : "Workspace review conflict recorded; the declaration remains unverified.");
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  };

  const withdraw = async () => {
    if (!current || dirty) return;
    setBusy(true); setError(null); setNotice(null);
    try {
      const response = await withdrawPTLOwnershipStructure(workspaceId, subjectId, {
        expected_version: current.record_version,
        reason: withdrawReason,
      });
      setRecord(response);
      setPayload(response.current?.structure_payload ?? emptyPayload());
      setWithdrawReason("");
      setNotice("Withdrawal recorded as a new immutable version. Earlier versions remain in history.");
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  };

  const status = current?.lifecycle_state ?? "NOT_RECORDED";
  const canSubmit = current?.lifecycle_state === "DRAFT" && !dirty;
  const canReview = current?.lifecycle_state === "SUBMITTED" && !dirty;

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6" data-testid="ptl-ownership-structure-workspace">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-[10px] font-bold uppercase tracking-wide text-blue-700">Institutional profile · Section 02</div>
          <h2 className="mt-1 text-sm font-semibold text-slate-950">Ownership &amp; Structure</h2>
          <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-600">Record the institution&apos;s declared ownership, beneficial ownership, parent structure and control relationships. This is a TTL-managed subject declaration, not an external registry integration or independent verification.</p>
        </div>
        <span className="rounded-full border border-slate-300 bg-slate-50 px-2.5 py-1 text-[9px] font-bold uppercase tracking-wide text-slate-700">{displayLabel(status)}</span>
      </div>

      {error ? <div role="alert" className="mt-4 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800"><AlertTriangle className="mr-1 inline h-3.5 w-3.5" />{error}</div> : null}
      {notice ? <div role="status" className="mt-4 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800">{notice}</div> : null}
      {loading ? <div className="mt-5 flex items-center gap-2 text-xs text-slate-500"><LoaderCircle className="h-4 w-4 animate-spin" /> Loading ownership declaration…</div> : (
        <>
          <div className="mt-4 grid gap-3 sm:grid-cols-[200px_minmax(0,1fr)]">
            <label className={labelClass}>Declaration as of
              <input className={inputClass} type="date" value={payload.as_of_date} onChange={(event) => markDirty({ ...payload, as_of_date: event.target.value })} />
            </label>
            <label className={labelClass}>Declaration notes / limitations
              <input className={inputClass} value={payload.declaration_notes ?? ""} onChange={(event) => markDirty({ ...payload, declaration_notes: event.target.value })} placeholder="Scope, limitations, missing ownership layers…" />
            </label>
          </div>

          <div className="mt-5 rounded-xl border border-slate-200 p-4">
            <h3 className="text-xs font-semibold text-slate-900">Ownership entities</h3>
            <p className="mt-1 text-[10px] leading-4 text-slate-500">Add each shareholder, beneficial owner, intermediate legal entity, parent, trust or controlling person as a distinct entity. These entries are declared identity records.</p>
            <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
              <label className={labelClass}>Entity type
                <select className={inputClass} value={entityType} onChange={(event) => setEntityType(event.target.value as PTLOwnershipEntity["entity_type"])}>
                  <option value="LEGAL_ENTITY">Legal entity</option><option value="NATURAL_PERSON">Natural person</option><option value="TRUST">Trust</option><option value="OTHER">Other</option>
                </select>
              </label>
              <label className={labelClass}>Display name<input className={inputClass} value={entityName} onChange={(event) => setEntityName(event.target.value)} maxLength={200} /></label>
              <label className={labelClass}>Legal name (optional)<input className={inputClass} value={entityLegalName} onChange={(event) => setEntityLegalName(event.target.value)} maxLength={256} /></label>
              <label className={labelClass}>Jurisdiction<input className={inputClass} value={entityJurisdiction} onChange={(event) => setEntityJurisdiction(event.target.value)} maxLength={120} placeholder="Country / jurisdiction" /></label>
              <label className={labelClass}>Registration authority (optional)<input className={inputClass} value={entityRegistrationAuthority} onChange={(event) => setEntityRegistrationAuthority(event.target.value)} maxLength={160} /></label>
              <label className={labelClass}>Registration reference (optional)<input className={inputClass} value={entityRegistrationReference} onChange={(event) => setEntityRegistrationReference(event.target.value)} maxLength={160} /></label>
            </div>
            <div className="mt-3 flex justify-end"><button type="button" onClick={addEntity} disabled={!entityName.trim() || busy} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-2 text-[11px] font-semibold text-slate-700 disabled:opacity-50"><CirclePlus className="h-3.5 w-3.5" /> Add entity</button></div>
            <div className="mt-3 space-y-2">
              {payload.entities.length ? payload.entities.map((entity) => <div key={entity.entity_ref} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2.5">
                <div className="min-w-0"><div className="text-xs font-semibold text-slate-900">{entity.display_name}</div><div className="text-[10px] text-slate-500">{displayLabel(entity.entity_type)} · {entity.jurisdiction || "Jurisdiction not supplied"}{entity.legal_name ? ` · ${entity.legal_name}` : ""}{entity.registration_authority ? ` · ${entity.registration_authority}` : ""}{entity.registration_reference ? ` · Ref ${entity.registration_reference}` : ""}</div></div>
                <button type="button" aria-label={`Remove ${entity.display_name}`} onClick={() => markDirty({ ...payload, entities: payload.entities.filter((item) => item.entity_ref !== entity.entity_ref), relationships: payload.relationships.filter((item) => item.source_entity_ref !== entity.entity_ref && item.target_entity_ref !== entity.entity_ref) })} className="rounded-md p-1.5 text-slate-500 hover:bg-rose-50 hover:text-rose-700"><Trash2 className="h-3.5 w-3.5" /></button>
              </div>) : <p className="rounded-lg border border-dashed border-slate-300 p-3 text-center text-[11px] text-slate-500">No ownership entities added to this draft.</p>}
            </div>
          </div>

          <div className="mt-4 rounded-xl border border-slate-200 p-4">
            <h3 className="text-xs font-semibold text-slate-900">Ownership and control relationships</h3>
            <p className="mt-1 text-[10px] leading-4 text-slate-500">Direction is owner/controller to the owned or controlled entity. Select “Institution subject” as the terminal target; intermediate entities can be linked to build indirect ownership chains.</p>
            <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
              <label className={labelClass}>Source owner / controller
                <select className={inputClass} value={relationshipSource} onChange={(event) => setRelationshipSource(event.target.value)}><option value="">Select source</option><option value="PTL_SUBJECT">This institution profile subject</option>{payload.entities.map((entity) => <option key={entity.entity_ref} value={entity.entity_ref}>{entity.display_name}</option>)}</select>
              </label>
              <label className={labelClass}>Target kind
                <select className={inputClass} value={relationshipTargetKind} onChange={(event) => { setRelationshipTargetKind(event.target.value as "ENTITY" | "SUBJECT"); setRelationshipTarget(""); }}><option value="SUBJECT">Institution subject</option><option value="ENTITY">Another entity</option></select>
              </label>
              <label className={labelClass}>Target entity
                <select className={inputClass} value={relationshipTarget} onChange={(event) => setRelationshipTarget(event.target.value)} disabled={relationshipTargetKind !== "ENTITY"}><option value="">Select target entity</option>{payload.entities.filter((entity) => entity.entity_ref !== relationshipSource).map((entity) => <option key={entity.entity_ref} value={entity.entity_ref}>{entity.display_name}</option>)}</select>
              </label>
              <label className={labelClass}>Relationship type
                <select className={inputClass} value={relationshipType} onChange={(event) => setRelationshipType(event.target.value as PTLOwnershipRelationship["relationship_type"])}>{RELATIONSHIP_TYPES.map((item) => <option key={item} value={item}>{displayLabel(item)}</option>)}</select>
              </label>
              <label className={labelClass}>Ownership nature
                <select className={inputClass} value={ownershipNature} onChange={(event) => setOwnershipNature(event.target.value as PTLOwnershipRelationship["ownership_nature"])}><option value="DIRECT">Direct</option><option value="INDIRECT">Indirect</option><option value="NOT_APPLICABLE">Not applicable</option><option value="UNKNOWN">Unknown</option></select>
              </label>
              <label className={labelClass}>Percentage basis
                <select className={inputClass} value={percentageBasis} onChange={(event) => setPercentageBasis(event.target.value as PTLOwnershipRelationship["percentage_basis"])}><option value="SHARE_CAPITAL">Share capital</option><option value="VOTING_RIGHTS">Voting rights</option><option value="PROFIT_OR_ECONOMIC_INTEREST">Profit / economic interest</option><option value="OTHER">Other</option><option value="NOT_STATED">Not stated</option></select>
              </label>
              <label className={labelClass}>Percentage (optional)
                <input className={inputClass} value={percentage} onChange={(event) => setPercentage(event.target.value)} inputMode="decimal" placeholder="e.g. 25.0000" />
              </label>
              <label className={labelClass}>Effective from<input className={inputClass} type="date" value={effectiveFrom} onChange={(event) => setEffectiveFrom(event.target.value)} /></label>
              <label className={labelClass}>Effective to (optional)<input className={inputClass} type="date" value={effectiveTo} onChange={(event) => setEffectiveTo(event.target.value)} /></label>
            </div>
            <div className="mt-3 flex justify-end"><button type="button" onClick={addRelationship} disabled={!relationshipSource || (relationshipSource === "PTL_SUBJECT" && relationshipTargetKind === "SUBJECT") || (relationshipTargetKind === "ENTITY" && !relationshipTarget) || busy} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-2 text-[11px] font-semibold text-slate-700 disabled:opacity-50"><CirclePlus className="h-3.5 w-3.5" /> Add relationship</button></div>
            <div className="mt-3 space-y-2">
              {payload.relationships.length ? payload.relationships.map((relationship) => <div key={relationship.relationship_ref} className="rounded-lg bg-slate-50 px-3 py-2.5 text-[11px]">
                <div className="font-semibold text-slate-900">{relationship.source_kind === "SUBJECT" ? "Institution subject" : entityNames.get(relationship.source_entity_ref ?? "") ?? "Unknown entity"} → {relationship.target_kind === "SUBJECT" ? "Institution subject" : entityNames.get(relationship.target_entity_ref ?? "") ?? "Unknown entity"}</div>
                <div className="mt-1 text-slate-600">{displayLabel(relationship.relationship_type)} · {displayLabel(relationship.ownership_nature)}{relationship.percentage ? ` · ${relationship.percentage}% (${displayLabel(relationship.percentage_basis)})` : " · Percentage not stated"}</div>
                <div className="mt-1 text-[10px] text-slate-500">{relationship.effective_from || "Start date not stated"} – {relationship.effective_to || "Current / end date not stated"}</div>
                <button type="button" onClick={() => markDirty({ ...payload, relationships: payload.relationships.filter((item) => item.relationship_ref !== relationship.relationship_ref) })} className="mt-1 text-[10px] font-semibold text-rose-700 hover:underline">Remove relationship</button>
              </div>) : <p className="rounded-lg border border-dashed border-slate-300 p-3 text-center text-[11px] text-slate-500">No ownership relationships added to this draft.</p>}
            </div>
          </div>

          <div className="mt-4 rounded-xl border border-slate-200 p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0">
                <h3 className="text-xs font-semibold text-slate-900">Supporting Evidence Registry links <span className="font-normal text-slate-500">· Optional</span></h3>
                <p className="mt-1 max-w-3xl text-[10px] leading-4 text-slate-500">
                  This is not a second evidence register. Attach an existing canonical record to support the ownership, control or effective-period statements in this declaration. The source record remains owned by Evidence Registry.
                </p>
              </div>
              <button
                type="button"
                aria-expanded={evidenceReferencesExpanded}
                aria-controls="ptl-ownership-evidence-reference-fields"
                onClick={() => setEvidenceReferencesExpanded((expanded) => !expanded)}
                className="inline-flex shrink-0 items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50"
              >
                {evidenceReferencesExpanded ? "Hide evidence links" : "Add / view evidence links"}
                {payload.evidence_references.length ? <span className="rounded-full bg-slate-100 px-2 py-0.5 tabular-nums">{payload.evidence_references.length}</span> : null}
              </button>
            </div>
            {evidenceReferencesExpanded ? (
              <div id="ptl-ownership-evidence-reference-fields" className="mt-4 border-t border-slate-100 pt-4">
                <p className="mb-3 text-[10px] leading-4 text-slate-500">
                  Links are bound to the exact workspace Evidence Registry ID, version and SHA-256. This verifies record identity only; it does not determine legal sufficiency or independently verify the declaration.
                </p>
                <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                  <label className={labelClass}>Canonical evidence ID<input className={inputClass} value={evidenceId} onChange={(event) => setEvidenceId(event.target.value)} /></label>
                  <label className={labelClass}>Evidence version<input className={inputClass} type="number" min="1" step="1" value={evidenceVersion} onChange={(event) => setEvidenceVersion(event.target.value)} /></label>
                  <label className={labelClass}>Evidence SHA-256<input className={inputClass} value={evidenceHash} onChange={(event) => setEvidenceHash(event.target.value)} maxLength={64} /></label>
                  <label className={labelClass}>Evidentiary role<select className={inputClass} value={evidenceRole} onChange={(event) => setEvidenceRole(event.target.value as typeof evidenceRole)}><option value="SUPPORTS_IDENTITY">Supports identity</option><option value="SUPPORTS_OWNERSHIP">Supports ownership</option><option value="SUPPORTS_CONTROL">Supports control</option><option value="SUPPORTS_EFFECTIVE_PERIOD">Supports effective period</option><option value="OTHER">Other</option></select></label>
                </div>
                <div className="mt-3 flex justify-end"><button type="button" onClick={addEvidenceReference} disabled={!evidenceId.trim() || !evidenceHash.trim() || busy} className="rounded-lg border border-slate-300 px-3 py-2 text-[11px] font-semibold text-slate-700 disabled:opacity-50">Add Registry reference</button></div>
                {payload.evidence_references.length ? <ul className="mt-3 space-y-1">{payload.evidence_references.map((reference) => <li key={reference.canonical_evidence_id} className="flex items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2 text-[10px]"><span className="min-w-0 break-all text-slate-700">{reference.canonical_evidence_id} · v{reference.evidence_version} · {reference.evidence_hash.slice(0, 12)}… · {displayLabel(reference.evidentiary_role)}</span><button type="button" onClick={() => markDirty({ ...payload, evidence_references: payload.evidence_references.filter((item) => item.canonical_evidence_id !== reference.canonical_evidence_id) })} className="shrink-0 text-rose-700">Remove</button></li>)}</ul> : <p className="mt-2 text-[10px] text-slate-500">No supporting evidence references attached.</p>}
              </div>
            ) : null}
          </div>

          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
            <div><div className="text-xs font-semibold text-slate-900">Draft version control</div><p className="mt-1 text-[10px] text-slate-500">Current version: {current?.record_version ?? 0} · Payload status: {displayLabel(status)}{dirty ? " · Unsaved changes" : ""}</p></div>
            <PTLOperationPendingGate workspaceId={workspaceId} entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access" operationLabel="Ownership structure declaration changes">
              <button type="button" onClick={() => void saveDraft()} disabled={busy || !dirty} className="inline-flex items-center gap-1.5 rounded-lg bg-slate-950 px-3 py-2 text-[11px] font-semibold text-white disabled:opacity-40">{busy ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />} Save draft version</button>
            </PTLOperationPendingGate>
          </div>

          {current?.lifecycle_state === "DRAFT" ? <div className="mt-4 rounded-xl border border-blue-200 p-4">
            <h3 className="text-xs font-semibold text-slate-900">Submit subject declaration</h3>
            <div className="mt-3 grid gap-2 sm:grid-cols-2">
              <label className={labelClass}>Declarant capacity<input className={inputClass} value={declarantCapacity} onChange={(event) => setDeclarantCapacity(event.target.value)} placeholder="e.g. Authorized company officer" /></label>
              <label className={labelClass}>Declaration statement<input className={inputClass} value={attestationStatement} onChange={(event) => setAttestationStatement(event.target.value)} /></label>
            </div>
            <p className="mt-2 text-[10px] leading-4 text-slate-600">Submitting attests that the declarant is authorized to provide this information. It does not independently validate the declared structure. Save all edits before submission.</p>
            <div className="mt-3 flex justify-end"><PTLOperationPendingGate workspaceId={workspaceId} entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access" operationLabel="Ownership declaration submission"><button type="button" onClick={() => void submit()} disabled={!canSubmit || busy || declarantCapacity.trim().length < 2 || attestationStatement.trim().length < 10} className="inline-flex items-center gap-1.5 rounded-lg bg-blue-900 px-3 py-2 text-[11px] font-semibold text-white disabled:opacity-40"><Send className="h-3.5 w-3.5" /> Submit declaration</button></PTLOperationPendingGate></div>
          </div> : null}

          {canReview ? <div className="mt-4 rounded-xl border border-amber-200 p-4">
            <h3 className="text-xs font-semibold text-slate-900">Workspace review</h3>
            <p className="mt-1 text-[10px] leading-4 text-slate-600">A separate workspace user must review the submitted declaration. This review is procedural and is not independent legal verification.</p>
            <label className={`${labelClass} mt-3`}>Review reason<input className={inputClass} value={reviewReason} onChange={(event) => setReviewReason(event.target.value)} placeholder="Describe the scope and basis of the review" /></label>
            <div className="mt-3 flex flex-wrap justify-end gap-2"><PTLOperationPendingGate workspaceId={workspaceId} entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access" operationLabel="Ownership declaration review"><button type="button" onClick={() => void review("CONFLICTED")} disabled={busy || reviewReason.trim().length < 10} className="rounded-lg border border-amber-300 px-3 py-2 text-[11px] font-semibold text-amber-900 disabled:opacity-40">Record conflict</button><button type="button" onClick={() => void review("ACCEPTED")} disabled={busy || reviewReason.trim().length < 10} className="inline-flex items-center gap-1.5 rounded-lg bg-slate-950 px-3 py-2 text-[11px] font-semibold text-white disabled:opacity-40"><ShieldCheck className="h-3.5 w-3.5" /> Record workspace review</button></PTLOperationPendingGate></div>
          </div> : null}

          {current && current.lifecycle_state !== "WITHDRAWN" ? <div className="mt-4 rounded-xl border border-slate-200 p-4">
            <h3 className="text-xs font-semibold text-slate-900">Withdraw current declaration</h3>
            <div className="mt-2 flex flex-col gap-2 sm:flex-row"><input className={inputClass} value={withdrawReason} onChange={(event) => setWithdrawReason(event.target.value)} placeholder="Reason for withdrawal" /><PTLOperationPendingGate workspaceId={workspaceId} entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access" operationLabel="Ownership declaration withdrawal"><button type="button" onClick={() => void withdraw()} disabled={busy || dirty || withdrawReason.trim().length < 6} className="shrink-0 rounded-lg border border-slate-300 px-3 py-2 text-[11px] font-semibold text-slate-700 disabled:opacity-40">Withdraw version</button></PTLOperationPendingGate></div>
          </div> : null}

          <div className="mt-5 border-t border-slate-100 pt-4">
            <div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">Version and review history</h3><button type="button" onClick={() => void refresh()} disabled={busy || loading} className="text-[10px] font-semibold text-blue-700 hover:underline">Refresh</button></div>
            <div className="mt-2 space-y-2">{record?.history.length ? record.history.map((version) => <div key={version.record_id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2"><div><div className="text-[11px] font-semibold text-slate-900">Version {version.record_version} · {displayLabel(version.lifecycle_state)}</div><div className="mt-0.5 text-[10px] text-slate-500">{version.created_at ? new Date(version.created_at).toLocaleString() : "Timestamp unavailable"} · {version.payload_sha256.slice(0, 16)}…</div>{version.review ? <div className="mt-1 text-[10px] text-slate-600">Review: {String(version.review.decision)} · {String(version.review.review_reason ?? "")}</div> : null}</div>{version.record_id === current?.record_id ? <span className="rounded-full bg-blue-50 px-2 py-1 text-[9px] font-semibold text-blue-800">Current</span> : <span className="text-[9px] text-slate-500">Historical</span>}</div>) : <p className="text-[10px] text-slate-500">No ownership declaration versions have been saved.</p>}</div>
            {record?.history_truncated ? <p className="mt-2 text-[10px] text-slate-500">History display is limited to the latest 25 versions.</p> : null}
          </div>

          <div className="mt-4 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50/60 p-3 text-[10px] leading-5 text-amber-950"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /><span>Ownership data is reported by the subject. Evidence Registry references are identity-bound, not treated as proof. Workspace review is not independent legal verification. TTL does not infer ownership from IEC source topology, fund/strategy management relationships or Entity Discovery candidates.</span></div>
        </>
      )}
    </section>
  );
}
