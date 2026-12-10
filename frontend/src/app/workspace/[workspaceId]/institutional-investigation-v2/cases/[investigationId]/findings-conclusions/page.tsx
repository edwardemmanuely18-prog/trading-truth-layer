"use client";

import { useMemo } from "react";
import IISCaseSubpageLoader from "@/components/institutional-investigation-v2/shared/IISCaseSubpageLoader";
import IISOperationalWorkbench, {
  type IISDatasetSpec,
  type IISOperationSpec,
  type IISOperationFieldSpec,
  type IISSelectOption,
} from "@/components/institutional-investigation-v2/operations/IISOperationalWorkbench";
import { institutionalInvestigationV2Api as api, formatIISLabel } from "@/lib/institutional-investigation-v2-api";
import type { IISCaseApiContext, IISRecordPayload } from "@/lib/institutional-investigation-v2-api";

type RecordMap = Record<string, unknown>;
type BuildContext = { datasets: Record<string, unknown>; values: Record<string, unknown>; selectedContext: unknown; idempotencyKey: string };

const FINDING_OUTCOME_OPTIONS: IISSelectOption[] = [
  { value: "ESTABLISHED_WITHIN_SCOPE", label: "Established within scope" },
  { value: "PARTIALLY_ESTABLISHED", label: "Partially established" },
  { value: "NOT_ESTABLISHED", label: "Not established" },
  { value: "INCONCLUSIVE", label: "Inconclusive" },
  { value: "UNABLE_TO_ASSESS", label: "Unable to assess" },
];
const EPISTEMIC_SUPPORT_OPTIONS: IISSelectOption[] = [
  { value: "OBSERVED", label: "Observed" },
  { value: "CALCULATED", label: "Calculated" },
  { value: "CORROBORATED", label: "Corroborated" },
  { value: "INFERRED", label: "Inferred" },
  { value: "NOT_ESTABLISHED", label: "Not established" },
];
const EVIDENCE_CONDITION_OPTIONS: IISSelectOption[] = [
  { value: "COMPLETE", label: "Complete" },
  { value: "PARTIAL", label: "Partial" },
  { value: "GAP", label: "Gap" },
  { value: "CONFLICT", label: "Conflict" },
  { value: "STALE", label: "Stale" },
  { value: "REVISED", label: "Revised" },
  { value: "UNAVAILABLE", label: "Unavailable" },
];
const MATERIALITY_OPTIONS: IISSelectOption[] = [
  { value: "MATERIAL", label: "Material" },
  { value: "NON_MATERIAL", label: "Non-material" },
  { value: "UNKNOWN", label: "Unknown" },
  { value: "NOT_ASSESSED", label: "Not assessed" },
];
const REVIEW_DECISION_OPTIONS: IISSelectOption[] = [
  { value: "RECOMMEND", label: "Recommend" },
  { value: "CHALLENGE", label: "Challenge" },
  { value: "RETURN_FOR_REVISION", label: "Return for revision" },
];
const APPROVAL_DECISION_OPTIONS: IISSelectOption[] = [
  { value: "APPROVE", label: "Approve" },
  { value: "RETURN_FOR_REVISION", label: "Return for revision" },
  { value: "DECLINE_APPROVAL", label: "Decline approval" },
];
const MATERIALITY_POLICY_CODE = "IIS_MATERIALITY";
const MATERIALITY_POLICY_VERSION = "1.0";

function isRecord(value: unknown): value is RecordMap {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function readArray(source: unknown, key: string): unknown[] {
  return isRecord(source) && Array.isArray(source[key]) ? source[key] as unknown[] : [];
}

function textValue(record: RecordMap, keys: string[]): string | undefined {
  for (const key of keys) {
    const value = record[key];
    if (typeof value === "string" && value.trim()) return value.trim();
    if (typeof value === "number") return String(value);
  }
  return undefined;
}

function numberValue(record: RecordMap, keys: string[]): number | null {
  for (const key of keys) {
    const value = record[key];
    const number = typeof value === "number" ? value : typeof value === "string" && value.trim() ? Number(value) : NaN;
    if (Number.isInteger(number) && number > 0) return number;
  }
  return null;
}

function recordsFor(datasets: Record<string, unknown>, dataset: "findings" | "conclusions" | "evidence" | "workpapers" | "case_events"): unknown[] {
  const key = dataset === "evidence" ? "evidence_links" : dataset;
  return readArray(datasets[dataset], key);
}

function getCaseRecord(datasets: Record<string, unknown>): RecordMap {
  const response = datasets.case;
  return isRecord(response) && isRecord(response.case) ? response.case : {};
}

function getEntityRecord(value: unknown, entity: "finding" | "conclusion"): RecordMap {
  return isRecord(value) && isRecord(value[entity]) ? value[entity] as RecordMap : isRecord(value) ? value : {};
}

function entityId(record: RecordMap, entity: "finding" | "conclusion"): string | undefined {
  return textValue(record, [entity === "finding" ? "finding_id" : "conclusion_id", "id", "record_id"]);
}

function entityVersion(record: RecordMap, entity: "finding" | "conclusion"): number | null {
  return numberValue(record, [entity === "finding" ? "finding_version" : "conclusion_version", "version_number", "version"]);
}

function exactVersionValue(id: string, version: number): string {
  return JSON.stringify({ id, version });
}

function parseExactVersion(value: string): { id: string; version: number } {
  let parsed: unknown;
  try { parsed = JSON.parse(value); } catch { throw new Error("Select an exact registered record version."); }
  if (!isRecord(parsed) || typeof parsed.id !== "string" || !parsed.id.trim() || !Number.isInteger(parsed.version) || Number(parsed.version) < 1) {
    throw new Error("The selected record version reference is invalid. Refresh the register and select it again.");
  }
  return { id: parsed.id, version: Number(parsed.version) };
}

function titleFor(record: RecordMap, entity: "finding" | "conclusion"): string {
  const title = textValue(record, ["title"]);
  if (title) return title;
  const fallback = textValue(record, entity === "finding" ? ["finding_type", "finding_id"] : ["conclusion_id"]);
  return fallback ? formatIISLabel(fallback) : `${entity === "finding" ? "Finding" : "Conclusion"} record`;
}

function uniqueEntityOptions(datasets: Record<string, unknown>, entity: "finding" | "conclusion"): IISSelectOption[] {
  const dataset = entity === "finding" ? "findings" : "conclusions";
  const latestById = new Map<string, RecordMap>();
  for (const item of recordsFor(datasets, dataset)) {
    if (!isRecord(item)) continue;
    const id = entityId(item, entity);
    if (!id) continue;
    const current = latestById.get(id);
    const version = entityVersion(item, entity) || 0;
    const currentVersion = current ? entityVersion(current, entity) || 0 : -1;
    if (!current || version >= currentVersion) latestById.set(id, item);
  }
  return [...latestById.entries()].map(([id, record]) => {
    const version = entityVersion(record, entity);
    const status = textValue(record, ["workflow_status", "status", "lifecycle"]);
    const details = [status ? formatIISLabel(status) : undefined, version ? `Version ${version}` : undefined].filter(Boolean).join(" · ");
    return { value: id, label: titleFor(record, entity), description: details || id, data: record };
  }).sort((a, b) => a.label.localeCompare(b.label));
}

function exactEntityVersionOptions(datasets: Record<string, unknown>, entity: "finding" | "conclusion"): IISSelectOption[] {
  const dataset = entity === "finding" ? "findings" : "conclusions";
  const options: IISSelectOption[] = [];
  const seen = new Set<string>();
  for (const item of recordsFor(datasets, dataset)) {
    if (!isRecord(item)) continue;
    const id = entityId(item, entity);
    const version = entityVersion(item, entity);
    if (!id || !version) continue;
    const value = exactVersionValue(id, version);
    if (seen.has(value)) continue;
    seen.add(value);
    const status = textValue(item, ["workflow_status", "status", "lifecycle"]);
    options.push({
      value,
      label: `${titleFor(item, entity)} · v${version}`,
      description: [status ? formatIISLabel(status) : undefined, id].filter(Boolean).join(" · "),
      data: item,
    });
  }
  return options.sort((a, b) => a.label.localeCompare(b.label));
}

function evidenceOptions(datasets: Record<string, unknown>): IISSelectOption[] {
  return recordsFor(datasets, "evidence").flatMap((item) => {
    if (!isRecord(item)) return [];
    const id = textValue(item, ["evidence_link_id"]);
    if (!id) return [];
    const evidenceId = textValue(item, ["canonical_evidence_id"]);
    const type = textValue(item, ["evidence_type"]);
    const version = textValue(item, ["evidence_version"]);
    const relationship = textValue(item, ["relationship_type"]);
    return [{
      value: id,
      label: `${type ? formatIISLabel(type) : "Evidence"} · ${evidenceId || id}`,
      description: ["Linked to this investigation", version ? `Version ${version}` : undefined, relationship ? formatIISLabel(relationship) : undefined].filter(Boolean).join(" · "),
      data: item,
    }];
  });
}

function caseEventOptions(datasets: Record<string, unknown>): IISSelectOption[] {
  return recordsFor(datasets, "case_events").flatMap((item) => {
    if (!isRecord(item)) return [];
    const id = textValue(item, ["event_id"]);
    const sequence = numberValue(item, ["event_sequence"]);
    const type = textValue(item, ["event_type"]);
    if (!id || !sequence || !type) return [];
    const occurredAt = textValue(item, ["occurred_at"]);
    return [{
      value: id,
      label: `${formatIISLabel(type)} · Event ${sequence}`,
      description: [occurredAt, id].filter(Boolean).join(" · "),
      data: item,
    }];
  });
}

function canonicalSubjectReference(value: unknown): RecordMap {
  if (!isRecord(value)) throw new Error("The authorized case has no structured canonical subject reference. Resolve the subject reference in Case Identity before creating a finding or conclusion.");
  const type = textValue(value, ["type"])?.trim().toUpperCase() || "";
  const id = textValue(value, ["id"])?.trim() || "";
  if (!type || !id) throw new Error("The authorized case subject reference must contain its canonical type and ID.");
  // The IIS finding contract accepts only { type, id }. Display metadata such
  // as reported_label and resolution remains in the case context, not payloads.
  return { type, id };
}

function scopeContext(datasets: Record<string, unknown>): { id: string; version: number; statement?: string; subjectReference: RecordMap } {
  const caseRecord = getCaseRecord(datasets);
  const authority = isRecord(datasets.authority) ? datasets.authority : {};
  const authorityCase = isRecord(authority.case) ? authority.case : {};
  const planning = isRecord(datasets.planning) ? datasets.planning : {};
  const currentPlan = isRecord(planning.current_approved_workplan) ? planning.current_approved_workplan : {};
  const version = numberValue(caseRecord, ["current_scope_version"])
    || numberValue(authorityCase, ["current_scope_version"])
    || numberValue(planning, ["current_scope_version"])
    || numberValue(currentPlan, ["scope_version_number"]);
  const scopeRows = readArray(authority, "scope_versions");
  const selectedScope = scopeRows.find((item) => isRecord(item)
    && numberValue(item, ["version_number", "scope_version_number"]) === version);
  const selected = isRecord(selectedScope) ? selectedScope : {};
  const scopeId = textValue(currentPlan, ["scope_version_id"])
    || textValue(selected, ["scope_version_id", "id"]);
  const subjectReferenceSource = isRecord(caseRecord.subject_reference_json)
    ? caseRecord.subject_reference_json
    : isRecord(selected.subject_reference_json) ? selected.subject_reference_json : {};
  const subjectReference = canonicalSubjectReference(subjectReferenceSource);
  const statement = textValue(selected, ["scope_statement", "scope_objective", "investigative_objective", "objective", "scope_description"])
    || textValue(caseRecord, ["scope_statement", "scope_objective"]);
  if (!version || !scopeId) throw new Error("TTL could not resolve the current approved scope version from the authorized case and authority registers. Refresh the references before creating a new record.");
  if (Object.keys(subjectReference).length === 0) throw new Error("The authorized case has no structured subject reference. Resolve the subject reference in Case Identity before creating a finding or conclusion.");
  return { id: scopeId, version, statement, subjectReference };
}

function claimSnapshotContext(datasets: Record<string, unknown>): { claimId: string; version: string; snapshotId: string } | undefined {
  const caseRecord = getCaseRecord(datasets);
  const claimId = textValue(caseRecord, ["claim_id"]);
  const version = textValue(caseRecord, ["version_number"]);
  const snapshotId = textValue(caseRecord, ["composite_snapshot_id"]);
  if (!claimId || !version || !snapshotId) return undefined;
  return { claimId, version, snapshotId };
}

function normalizeClaimVerificationReference(value: unknown): RecordMap | undefined {
  if (!isRecord(value)) return undefined;
  const domain = textValue(value, ["domain"])?.toUpperCase();
  const objectType = textValue(value, ["object_type"])?.toUpperCase();
  const canonicalId = textValue(value, ["canonical_id"]);
  const version = textValue(value, ["version"]);
  const snapshotId = textValue(value, ["snapshot_id"]);
  if (domain !== "TVS" || objectType !== "VERIFICATION_CERTIFICATE" || !canonicalId || (!version && !snapshotId)) return undefined;
  return { domain, object_type: objectType, canonical_id: canonicalId, version: version || null, snapshot_id: snapshotId || null };
}

function claimVerificationReference(datasets: Record<string, unknown>, existingReference?: unknown): RecordMap | undefined {
  return normalizeClaimVerificationReference(existingReference)
    || normalizeClaimVerificationReference(getCaseRecord(datasets).claim_verification_reference);
}

function ttlDerivedContextSummary(context: { datasets: Record<string, unknown> }): Array<{ label: string; value: string; detail?: string }> {
  const caseRecord = getCaseRecord(context.datasets);
  const caseResponse = isRecord(context.datasets.case) ? context.datasets.case : {};
  let scope: ReturnType<typeof scopeContext> | null = null;
  try { scope = scopeContext(context.datasets); } catch { scope = null; }
  const claim = claimSnapshotContext(context.datasets);
  const subject = scope?.subjectReference || (isRecord(caseRecord.subject_reference_json) ? caseRecord.subject_reference_json : {});
  const subjectLabel = textValue(subject, ["subject_name", "name", "subject_id", "canonical_subject_id", "id"]);
  return [
    { label: "Investigation", value: textValue(caseRecord, ["title"]) || textValue(caseResponse, ["investigation_id"]) || "Current authorized case" },
    { label: "Investigation ID", value: textValue(caseRecord, ["investigation_id"]) || "Resolved from active case route" },
    { label: "Approved scope", value: scope ? `Version ${scope.version}` : "Not resolved", detail: scope?.id || "Refresh the authorized scope and planning registers." },
    { label: "Subject reference", value: subjectLabel || (Object.keys(subject).length ? "Structured subject reference attached" : "Not available") },
    { label: "Claim snapshot context", value: claim ? `Claim ${claim.claimId} · v${claim.version}` : "No linked canonical claim snapshot", detail: claim?.snapshotId },
  ];
}

function generatedRecordId(prefix: "iis-finding" | "iis-conclusion" | "iis-materiality", idempotencyKey: string): string {
  const token = idempotencyKey.split(":").filter(Boolean).at(-1);
  if (!token) throw new Error("TTL could not derive a stable record identifier. Refresh the form before retrying.");
  return `${prefix}:${token}`;
}

function normalizeCanonicalCodeInput(value: unknown, fieldLabel: string): string {
  const raw = String(value ?? "").trim();
  const normalized = raw
    .replace(/([a-z0-9])([A-Z])/g, "$1_$2")
    .toUpperCase()
    .replace(/[^A-Z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
  if (!/^[A-Z][A-Z0-9_]{1,63}$/.test(normalized)) {
    throw new Error(`${fieldLabel} must contain 2 to 64 letters or digits. Uppercase or lowercase letters, spaces and hyphens are accepted.`);
  }
  return normalized;
}

function textOrExisting(values: Record<string, unknown>, key: string, existing: RecordMap, sourceKey = key): string {
  const next = String(values[key] || "").trim();
  const previous = textValue(existing, [sourceKey]);
  const result = next || previous || "";
  if (!result) throw new Error(`Complete ${key.replace(/_/g, " ")}.`);
  return result;
}

function listOrExisting(values: Record<string, unknown>, key: string, existing: RecordMap): unknown[] {
  const next = values[key];
  if (Array.isArray(next) && next.length) return next;
  return Array.isArray(existing[key]) ? existing[key] as unknown[] : [];
}

function latestMaterialityAssessment(existing?: RecordMap): RecordMap {
  if (isRecord(existing?.materiality_assessment)) return existing.materiality_assessment;
  const rows = Array.isArray(existing?.materiality_assessments)
    ? existing.materiality_assessments.filter(isRecord)
    : [];
  if (!rows.length) return {};
  const ordered = [...rows].sort((left, right) => {
    const leftTime = Date.parse(textValue(left, ["assessed_at"]) || "") || 0;
    const rightTime = Date.parse(textValue(right, ["assessed_at"]) || "") || 0;
    if (leftTime !== rightTime) return rightTime - leftTime;
    return (numberValue(right, ["assessment_version"]) || 0) - (numberValue(left, ["assessment_version"]) || 0);
  });
  return ordered[0] || {};
}

function materialityAssessment(
  values: Record<string, unknown>,
  context: BuildContext,
  existing: RecordMap | undefined,
  scopeVersionId: string,
  scopeVersionNumber: number,
): RecordMap {
  const previous = latestMaterialityAssessment(existing);
  const assessment = String(values.materiality_assessment || textValue(previous, ["assessment"]) || "").trim().toUpperCase();
  const suppliedReasonCodes = Array.isArray(values.materiality_reason_codes)
    ? (values.materiality_reason_codes as unknown[]).map((item) => String(item).trim()).filter(Boolean)
    : [];
  const reasonCodes = suppliedReasonCodes.length
    ? suppliedReasonCodes
    : Array.isArray(previous.reason_codes) ? previous.reason_codes.map((item) => String(item).trim()).filter(Boolean) : [];
  const rationale = String(values.materiality_rationale || textValue(previous, ["rationale"]) || "").trim();
  if (!MATERIALITY_OPTIONS.some((option) => option.value === assessment)) {
    throw new Error("Select a supported materiality assessment.");
  }
  if (reasonCodes.length < 1 || reasonCodes.length > 30) {
    throw new Error("Enter between 1 and 30 materiality reasons.");
  }
  const normalizedReasonCodes = reasonCodes.map((code) => normalizeCanonicalCodeInput(code, "Materiality reason"));
  if (new Set(normalizedReasonCodes).size !== normalizedReasonCodes.length) {
    throw new Error("Materiality reason codes cannot contain duplicates.");
  }
  if (rationale.length < 12 || rationale.length > 4000) {
    throw new Error("Materiality rationale must contain 12 to 4000 characters.");
  }
  if (!scopeVersionId || !Number.isInteger(scopeVersionNumber) || scopeVersionNumber < 1) {
    throw new Error("TTL could not bind materiality to the exact approved scope version.");
  }
  return {
    assessment_id: generatedRecordId("iis-materiality", context.idempotencyKey),
    assessment_version: 1,
    assessment,
    scope_version_id: scopeVersionId,
    scope_version_number: scopeVersionNumber,
    reason_codes: normalizedReasonCodes,
    rationale,
    policy_code: textValue(previous, ["policy_code"]) || MATERIALITY_POLICY_CODE,
    policy_version: textValue(previous, ["policy_version"]) || MATERIALITY_POLICY_VERSION,
    assessed_at: new Date().toISOString(),
  };
}

function canonicalRelationshipPayload(value: unknown): RecordMap | null {
  if (!isRecord(value)) return null;
  const referenceCandidate = isRecord(value.canonical_reference)
    ? value.canonical_reference
    : isRecord(value.canonical_reference_json) ? value.canonical_reference_json
    : (textValue(value, ["canonical_domain"]) && textValue(value, ["canonical_object_type"]) && textValue(value, ["canonical_id"]))
      ? {
          domain: value.canonical_domain,
          object_type: value.canonical_object_type,
          canonical_id: value.canonical_id,
          version: value.canonical_version,
          snapshot_id: value.canonical_snapshot_id,
        }
      : null;
  if (!referenceCandidate) return null;
  const relationshipType = textValue(value, ["relationship_type"])?.toUpperCase();
  const domain = textValue(referenceCandidate, ["domain"])?.toUpperCase();
  const objectType = textValue(referenceCandidate, ["object_type"])?.toUpperCase();
  const canonicalId = textValue(referenceCandidate, ["canonical_id"]);
  const version = textValue(referenceCandidate, ["version"]);
  const snapshotId = textValue(referenceCandidate, ["snapshot_id"]);
  const rationale = textValue(value, ["rationale"]);
  if (!relationshipType || !domain || !objectType || !canonicalId || !rationale) return null;
  return {
    relationship_type: relationshipType,
    canonical_reference: { domain, object_type: objectType, canonical_id: canonicalId, version: version || null, snapshot_id: snapshotId || null },
    rationale,
  };
}

function evidenceRelationships(values: Record<string, unknown>, context: BuildContext, existing?: RecordMap): RecordMap[] {
  const supporting = Array.isArray(values.supporting_evidence_ids) ? values.supporting_evidence_ids as string[] : [];
  const contradictory = Array.isArray(values.contradictory_evidence_ids) ? values.contradictory_evidence_ids as string[] : [];
  const supportingEvents = Array.isArray(values.supporting_case_event_ids) ? values.supporting_case_event_ids as string[] : [];
  const contradictoryEvents = Array.isArray(values.contradictory_case_event_ids) ? values.contradictory_case_event_ids as string[] : [];
  const limitingEvents = Array.isArray(values.limiting_case_event_ids) ? values.limiting_case_event_ids as string[] : [];
  if (supporting.length + contradictory.length + supportingEvents.length + contradictoryEvents.length + limitingEvents.length === 0) {
    const prior = Array.isArray(existing?.evidence_relationships) ? existing.evidence_relationships : [];
    return prior.map(canonicalRelationshipPayload).filter((item): item is RecordMap => Boolean(item));
  }
  const selected = new Map<string, string>();
  for (const id of supporting) selected.set(id, "SUPPORTS");
  for (const id of contradictory) {
    if (selected.has(id)) throw new Error("An evidence record cannot be both supporting and contradictory in the same finding version.");
    selected.set(id, "CONTRADICTS");
  }
  const selectedEvents = new Map<string, string>();
  const addEventSelections = (ids: string[], relationship: string) => {
    for (const id of ids) {
      if (selectedEvents.has(id)) throw new Error("A case event can have only one relationship type in the same finding version.");
      selectedEvents.set(id, relationship);
    }
  };
  addEventSelections(supportingEvents, "SUPPORTS");
  addEventSelections(contradictoryEvents, "CONTRADICTS");
  addEventSelections(limitingEvents, "LIMITS");
  const rationale = String(values.evidence_relationship_rationale || "").trim();
  if (rationale.length < 8 || rationale.length > 2000) {
    throw new Error("Evidence and case-event relationship rationale must contain 8 to 2000 characters.");
  }
  const evidenceByLink = new Map<string, RecordMap>();
  for (const item of recordsFor(context.datasets, "evidence")) {
    if (!isRecord(item)) continue;
    const linkId = textValue(item, ["evidence_link_id"]);
    if (linkId) evidenceByLink.set(linkId, item);
  }
  const eventsById = new Map<string, RecordMap>();
  for (const item of recordsFor(context.datasets, "case_events")) {
    if (!isRecord(item)) continue;
    const eventId = textValue(item, ["event_id"]);
    if (eventId) eventsById.set(eventId, item);
  }
  const merged = new Map<string, RecordMap>();
  const prior = Array.isArray(existing?.evidence_relationships) ? existing.evidence_relationships : [];
  for (const item of prior) {
    const normalized = canonicalRelationshipPayload(item);
    if (!normalized) continue;
    const reference = normalized.canonical_reference as RecordMap;
    const key = [normalized.relationship_type, reference.domain, reference.object_type, reference.canonical_id, reference.version || "", reference.snapshot_id || ""].join("|");
    merged.set(key, normalized);
  }
  for (const [linkId, relationshipType] of selected.entries()) {
    const evidence = evidenceByLink.get(linkId);
    if (!evidence) throw new Error("A selected evidence reference is no longer available in this investigation. Refresh the Evidence Registry list.");
    const canonicalId = textValue(evidence, ["canonical_evidence_id"]);
    const version = textValue(evidence, ["evidence_version"]);
    const evidenceType = textValue(evidence, ["evidence_type"]);
    if (!canonicalId || !version || !evidenceType) throw new Error("The selected case evidence link does not expose its canonical Registry type, identity and exact version.");
    const canonicalReference = { domain: "EVIDENCE_REGISTRY", object_type: "EVIDENCE_RECORD", canonical_id: canonicalId, version };
    const key = [relationshipType, canonicalReference.domain, canonicalReference.object_type, canonicalReference.canonical_id, canonicalReference.version, ""].join("|");
    merged.set(key, { relationship_type: relationshipType, canonical_reference: canonicalReference, rationale });
  }
  for (const [eventId, relationshipType] of selectedEvents.entries()) {
    const event = eventsById.get(eventId);
    if (!event) throw new Error("A selected case event is no longer available in this investigation. Refresh the case-event register.");
    const sequence = numberValue(event, ["event_sequence"]);
    if (!sequence) throw new Error("The selected case event does not expose its exact positive event sequence.");
    const canonicalReference = { domain: "IIS", object_type: "CASE_EVENT", canonical_id: eventId, version: String(sequence) };
    const key = [relationshipType, canonicalReference.domain, canonicalReference.object_type, canonicalReference.canonical_id, canonicalReference.version, ""].join("|");
    merged.set(key, { relationship_type: relationshipType, canonical_reference: canonicalReference, rationale });
  }
  return [...merged.values()];
}

function findingRelationshipOptions(context: { datasets: Record<string, unknown>; values: Record<string, unknown>; selectedContext: unknown }): IISSelectOption[] {
  const finding = getEntityRecord(context.selectedContext, "finding");
  const relationships = Array.isArray(finding.evidence_relationships) ? finding.evidence_relationships : [];
  return relationships.flatMap((item) => {
    if (!isRecord(item)) return [];
    const id = textValue(item, ["relationship_id"]);
    if (!id) return [];
    const reference = isRecord(item.canonical_reference)
      ? item.canonical_reference
      : isRecord(item.canonical_reference_json) ? item.canonical_reference_json : item;
    const relationshipType = textValue(item, ["relationship_type"]) || "Evidence relationship";
    const canonicalId = textValue(reference, ["canonical_id"]) || "Canonical source";
    const rationale = textValue(item, ["rationale"]);
    return [{ value: id, label: `${formatIISLabel(relationshipType)} · ${canonicalId}`, description: rationale || "Registered relationship for this exact finding version" }];
  });
}

function conclusionChallengeOptions(context: { datasets: Record<string, unknown>; values: Record<string, unknown>; selectedContext: unknown }): IISSelectOption[] {
  const conclusion = getEntityRecord(context.selectedContext, "conclusion");
  const references = Array.isArray(conclusion.finding_references) ? conclusion.finding_references : [];
  const allowed = new Set(references.flatMap((item) => {
    if (!isRecord(item)) return [];
    const id = textValue(item, ["finding_id"]);
    const version = numberValue(item, ["finding_version"]);
    return id && version ? [exactVersionValue(id, version)] : [];
  }));
  return exactEntityVersionOptions(context.datasets, "finding").filter((option) => allowed.has(option.value));
}

function buildFindingPayload(
  values: Record<string, unknown>,
  context: BuildContext,
  existing?: RecordMap,
  existingId?: string,
): IISRecordPayload {
  const scope = existing ? null : scopeContext(context.datasets);
  const caseRecord = getCaseRecord(context.datasets);
  const currentVersion = existing ? entityVersion(existing, "finding") : null;
  if (existing && !currentVersion) throw new Error("The selected finding response does not expose its exact version. Refresh the register and retrieve the record again.");
  const scopeVersionId = existing ? textValue(existing, ["scope_version_id"]) || "" : scope!.id;
  const scopeVersionNumber = existing ? numberValue(existing, ["scope_version_number"]) || 0 : scope!.version;
  const relationships = evidenceRelationships(values, context, existing);
  const findingType = normalizeCanonicalCodeInput(
    textOrExisting(values, "finding_type", existing || {}),
    "Finding type",
  );
  const title = textOrExisting(values, "title", existing || {});
  if (title.length < 5 || title.length > 240) throw new Error("Finding title must contain 5 to 240 characters.");
  const statement = textOrExisting(values, "statement", existing || {});
  if (statement.length < 24 || statement.length > 10000) throw new Error("Finding statement must contain 24 to 10000 characters.");
  const scopeStatement = String(values.scope_statement || "").trim() || (existing ? textValue(existing, ["scope_statement"]) : scope!.statement) || "";
  if (scopeStatement.length < 12 || scopeStatement.length > 4000) throw new Error("Finding scope statement must contain 12 to 4000 characters.");
  const criteria = listOrExisting(values, "criteria", existing || {}).map((item) => String(item).trim());
  if (criteria.length < 1 || criteria.length > 50 || criteria.some((item) => item.length < 8 || item.length > 2000)) {
    throw new Error("Finding criteria must contain 1 to 50 entries, each 8 to 2000 characters.");
  }
  const payload: RecordMap = {
    finding_id: existingId || (existing ? entityId(existing, "finding") : generatedRecordId("iis-finding", context.idempotencyKey)),
    finding_version: existing ? currentVersion! + 1 : 1,
    investigation_id: textValue(existing || {}, ["investigation_id"]) || textValue(caseRecord, ["investigation_id"]) || "",
    scope_version_id: scopeVersionId,
    scope_version_number: scopeVersionNumber,
    finding_type: findingType,
    title,
    statement,
    subject_reference: canonicalSubjectReference(existing && isRecord(existing.subject_reference) ? existing.subject_reference : scope!.subjectReference),
    scope_statement: scopeStatement,
    criteria,
    epistemic_support: textOrExisting(values, "epistemic_support", existing || {}),
    evidence_condition: textOrExisting(values, "evidence_condition", existing || {}),
    outcome: textOrExisting(values, "outcome", existing || {}),
    workflow_status: "DRAFT",
    materiality_assessment: materialityAssessment(values, context, existing, scopeVersionId, scopeVersionNumber),
    evidence_relationships: relationships,
    limitations: listOrExisting(values, "limitations", existing || {}),
    unresolved_matters: listOrExisting(values, "unresolved_matters", existing || {}),
    idempotency_key: context.idempotencyKey,
  };
  if (!payload.investigation_id) payload.investigation_id = context.datasets.case && textValue(caseRecord, ["investigation_id"]);
  if (!payload.investigation_id) throw new Error("TTL could not resolve the investigation identifier from the authorized case context.");
  if (!payload.scope_statement) throw new Error("The approved scope has no scope statement. Add a concise scope statement to this finding version.");
  const claim = claimVerificationReference(context.datasets, existing?.claim_verification_reference);
  if (claim) payload.claim_verification_reference = claim;
  if (existing) payload.supersedes_version = currentVersion;
  return payload;
}

function buildConclusionPayload(values: Record<string, unknown>, context: BuildContext, existing?: RecordMap, existingId?: string): IISRecordPayload {
  const scope = existing ? null : scopeContext(context.datasets);
  const caseRecord = getCaseRecord(context.datasets);
  const currentVersion = existing ? entityVersion(existing, "conclusion") : null;
  if (existing && !currentVersion) throw new Error("The selected conclusion response does not expose its exact version. Refresh the register and retrieve the record again.");
  const rawRefs = Array.isArray(values.finding_version_refs) ? values.finding_version_refs as string[] : [];
  // Revisions must send canonical reference keys only. Retrieved references also
  // contain server-owned audit metadata (created_at, created_by_user_id), which
  // must never be echoed back in a write payload.
  const existingFindingReferences = Array.isArray(existing?.finding_references)
    ? existing.finding_references.filter(isRecord).map((reference) => {
        const findingId = textValue(reference, ["finding_id"]);
        const findingVersion = numberValue(reference, ["finding_version"]);
        if (!findingId || !findingVersion) {
          throw new Error("The existing conclusion contains an incomplete exact finding reference. Retrieve it again and verify the reference before revising.");
        }
        return { finding_id: findingId, finding_version: findingVersion };
      })
    : [];
  const findingReferences = rawRefs.length
    ? rawRefs.map((value) => {
        const ref = parseExactVersion(value);
        return { finding_id: ref.id, finding_version: ref.version };
      })
    : existingFindingReferences;
  if (!findingReferences.length) throw new Error("Select at least one exact approved-scope finding version for this conclusion.");
  const scopeVersionId = existing ? textValue(existing, ["scope_version_id"]) || "" : scope!.id;
  const scopeVersionNumber = existing ? numberValue(existing, ["scope_version_number"]) || 0 : scope!.version;
  const title = textOrExisting(values, "title", existing || {});
  const statement = textOrExisting(values, "statement", existing || {});
  const conclusionBasis = textOrExisting(values, "conclusion_basis", existing || {});
  if (title.length < 5 || title.length > 240) throw new Error("Conclusion title must contain 5 to 240 characters.");
  if (statement.length < 24 || statement.length > 10000) throw new Error("Conclusion statement must contain 24 to 10000 characters.");
  if (conclusionBasis.length < 16 || conclusionBasis.length > 8000) throw new Error("Conclusion basis must contain 16 to 8000 characters.");
  const payload: RecordMap = {
    conclusion_id: existingId || (existing ? entityId(existing, "conclusion") : generatedRecordId("iis-conclusion", context.idempotencyKey)),
    conclusion_version: existing ? currentVersion! + 1 : 1,
    investigation_id: textValue(existing || {}, ["investigation_id"]) || textValue(caseRecord, ["investigation_id"]) || "",
    scope_version_id: scopeVersionId,
    scope_version_number: scopeVersionNumber,
    title,
    statement,
    conclusion_basis: conclusionBasis,
    finding_references: findingReferences,
    outcome: textOrExisting(values, "outcome", existing || {}),
    workflow_status: "DRAFT",
    materiality_assessment: materialityAssessment(values, context, existing, scopeVersionId, scopeVersionNumber),
    limitations: listOrExisting(values, "limitations", existing || {}),
    unresolved_matters: listOrExisting(values, "unresolved_matters", existing || {}),
    idempotency_key: context.idempotencyKey,
  };
  if (!payload.investigation_id) throw new Error("TTL could not resolve the investigation identifier from the authorized case context.");
  const claim = claimVerificationReference(context.datasets, existing?.claim_verification_reference);
  if (claim) payload.claim_verification_reference = claim;
  if (existing) payload.supersedes_version = currentVersion;
  return payload;
}

function field(key: string, label: string, kind: IISOperationFieldSpec["kind"], extra: Partial<IISOperationFieldSpec> = {}): IISOperationFieldSpec {
  return { key, label, kind, ...extra };
}

function buildChallengeReferences(values: Record<string, unknown>, entity: "finding" | "conclusion", selectedContext: unknown): RecordMap[] {
  const decision = String(values.review_decision || "").trim().toUpperCase();
  if (decision !== "CHALLENGE") return [];
  const selected = Array.isArray(values.challenge_references) ? values.challenge_references as string[] : [];
  if (selected.length === 0) throw new Error("CHALLENGE requires at least one exact challenge reference.");
  if (entity === "finding") {
    const finding = getEntityRecord(selectedContext, "finding");
    const known = new Set((Array.isArray(finding.evidence_relationships) ? finding.evidence_relationships : [])
      .filter(isRecord)
      .map((item) => textValue(item, ["relationship_id"]))
      .filter((id): id is string => Boolean(id)));
    return selected.map((relationshipId) => {
      const id = relationshipId.trim();
      if (!id || !known.has(id)) throw new Error("Select an evidence relationship belonging to the exact finding version under review.");
      return { reference_type: "EVIDENCE_RELATIONSHIP", reference_id: id };
    });
  }
  const conclusion = getEntityRecord(selectedContext, "conclusion");
  const allowed = new Set((Array.isArray(conclusion.finding_references) ? conclusion.finding_references : [])
    .filter(isRecord)
    .flatMap((item) => {
      const id = textValue(item, ["finding_id"]);
      const version = numberValue(item, ["finding_version"]);
      return id && version ? [exactVersionValue(id, version)] : [];
    }));
  return selected.map((value) => {
    const ref = parseExactVersion(value);
    if (!allowed.has(exactVersionValue(ref.id, ref.version))) {
      throw new Error("Select a finding version already referenced by the exact conclusion version under review.");
    }
    return { reference_type: "FINDING_VERSION", reference_id: ref.id, reference_version: ref.version };
  });
}

function versionPair(ids: Record<string, string>, key: string): { id: string; version: number } {
  return parseExactVersion(ids[key] || "");
}

function revisionFields(entity: "finding" | "conclusion", selectorKey: string): IISOperationFieldSpec[] {
  return [
    field(selectorKey, entity === "finding" ? "Finding" : "Conclusion", "select", {
      target: "path", required: true,
      options: entity === "finding" ? findingIdOptions : conclusionIdOptions,
      description: "Select an existing record from this investigation's authorized register.",
    }),
    field("title", "New version title (leave blank to retain current)", "text", { maxLength: 240, wide: true }),
    field("statement", "New version statement (leave blank to retain current)", "textarea", { maxLength: 10000, wide: true }),
    ...(entity === "finding" ? [
      field("scope_statement", "Scope statement (leave blank to retain current)", "textarea", { maxLength: 4000, wide: true }),
      field("finding_type", "Finding type (leave blank to retain current)", "text", { maxLength: 64, placeholder: "e.g. Evidence gap", description: "Plain-language entry is accepted; TTL normalizes the value to the canonical code." }),
      field("epistemic_support", "Epistemic support (leave blank to retain current)", "select", { options: () => EPISTEMIC_SUPPORT_OPTIONS }),
      field("evidence_condition", "Evidence condition (leave blank to retain current)", "select", { options: () => EVIDENCE_CONDITION_OPTIONS }),
      field("outcome", "Outcome (leave blank to retain current)", "select", { options: () => FINDING_OUTCOME_OPTIONS }),
      field("criteria", "Criteria (one per line; blank retains current)", "list", { maxItemLength: 2000, wide: true }),
      field("supporting_evidence_ids", "Additional supporting evidence references", "multi-select", { options: (ctx) => evidenceOptions(ctx.datasets), wide: true }),
      field("contradictory_evidence_ids", "Additional contradictory evidence references", "multi-select", { options: (ctx) => evidenceOptions(ctx.datasets), wide: true }),
      field("supporting_case_event_ids", "Additional supporting case events", "multi-select", { options: (ctx) => caseEventOptions(ctx.datasets), wide: true, description: "Select exact case-ledger events that support this finding. TTL submits each event ID with its exact event sequence." }),
      field("contradictory_case_event_ids", "Additional contradictory case events", "multi-select", { options: (ctx) => caseEventOptions(ctx.datasets), wide: true, description: "Select exact case-ledger events that contradict this finding. TTL submits each event ID with its exact event sequence." }),
      field("limiting_case_event_ids", "Case events that limit the finding", "multi-select", { options: (ctx) => caseEventOptions(ctx.datasets), wide: true, description: "Use LIMITS for events that qualify or constrain what the finding can establish, such as an independent review event that does not prove execution." }),
      field("evidence_relationship_rationale", "Rationale for additional evidence or case-event relationships", "textarea", { maxLength: 2000, wide: true, visibleWhen: (ctx) => ["supporting_evidence_ids", "contradictory_evidence_ids", "supporting_case_event_ids", "contradictory_case_event_ids", "limiting_case_event_ids"].some((key) => Array.isArray(ctx.values[key]) && (ctx.values[key] as unknown[]).length > 0) }),
    ] : [
      field("conclusion_basis", "Conclusion basis (leave blank to retain current)", "textarea", { maxLength: 8000, wide: true }),
      field("outcome", "Outcome (leave blank to retain current)", "select", { options: () => FINDING_OUTCOME_OPTIONS }),
      field("finding_version_refs", "Exact finding versions (leave empty to retain current references)", "multi-select", { options: (ctx) => exactEntityVersionOptions(ctx.datasets, "finding"), wide: true }),
    ]),
    field("materiality_assessment", "Materiality assessment (leave blank to retain current)", "select", { options: () => MATERIALITY_OPTIONS }),
    field("materiality_reason_codes", "Materiality reason codes (one per line; blank retains current)", "list", { maxItemLength: 64, wide: true, placeholder: "e.g. Decision impact", description: "Enter reasons in plain language; TTL converts them to canonical codes." }),
    field("materiality_rationale", "Materiality rationale (leave blank to retain current)", "textarea", { maxLength: 4000, wide: true }),
    field("limitations", "Limitations (one per line; blank retains current)", "list", { maxItemLength: 4000, wide: true }),
    field("unresolved_matters", "Unresolved matters (one per line; blank retains current)", "list", { maxItemLength: 4000, wide: true }),
  ];
}

function findingIdOptions(context: { datasets: Record<string, unknown> }): IISSelectOption[] {
  return uniqueEntityOptions(context.datasets, "finding");
}
function conclusionIdOptions(context: { datasets: Record<string, unknown> }): IISSelectOption[] {
  return uniqueEntityOptions(context.datasets, "conclusion");
}

function FindingsWorkspace({ context, reload }: { context: IISCaseApiContext; reload: () => void }) {
  const datasets = useMemo<IISDatasetSpec[]>(() => [
    { id: "findings", title: "Findings register", description: "Versioned evidence-supported findings, outcomes, materiality, limitations and workflow states.", load: () => api.listFindings(context) },
    { id: "conclusions", title: "Conclusions register", description: "Versioned conclusions explicitly tied to finding versions and the approved scope basis.", load: () => api.listConclusions(context) },
    { id: "case", title: "Case identity lookup", description: "Authorized case identity and current subject / claim snapshot context used for derived fields.", visible: false, load: () => api.getCase(context) },
    { id: "authority", title: "Approved scope lookup", description: "Authorized mandate and scope versions used to pin finding and conclusion versions.", visible: false, load: () => api.getAuthorityBundle(context) },
    { id: "planning", title: "Approved planning lookup", description: "Authorized planning bundle used to resolve the active scope version.", visible: false, load: () => api.getPlanningBundle(context) },
    { id: "evidence", title: "Evidence link lookup", description: "Only evidence links already attached to this investigation are offered as finding support.", visible: false, load: () => api.getCaseEvidenceMatrix(context, { includeAcquisitions: false }) },
    { id: "case_events", title: "Case event lookup", description: "Read-only case-ledger events, scoped to this investigation and authorized case access.", visible: false, load: () => api.listCaseEvents(context, 200) },
  ], [context]);

  const operations = useMemo<IISOperationSpec[]>(() => {
    const createFindingFields: IISOperationFieldSpec[] = [
      field("ttl_context", "TTL-derived case and scope context", "summary", { wide: true, summary: ttlDerivedContextSummary, description: "Refresh case identity and approved scope references if any required context is unavailable." }),
      field("finding_type", "Finding type", "text", { required: true, minLength: 2, maxLength: 64, placeholder: "e.g. Evidence gap", description: "Enter a finding type in plain language. Uppercase or lowercase letters, spaces and hyphens are accepted; TTL converts it to the canonical code." }),
      field("title", "Finding title", "text", { required: true, minLength: 5, maxLength: 240, wide: true, placeholder: "Give the finding a clear, bounded title" }),
      field("statement", "Finding statement", "textarea", { required: true, minLength: 24, maxLength: 10000, wide: true, placeholder: "State only what the source-backed evidence establishes" }),
      field("scope_statement", "Finding scope statement", "textarea", { maxLength: 4000, wide: true, placeholder: "Leave blank to use the approved scope statement when available" }),
      field("criteria", "Assessment criteria (one per line)", "list", { required: true, maxItemLength: 2000, wide: true, placeholder: "One applicable assessment criterion per line" }),
      field("epistemic_support", "Epistemic support", "select", { required: true, options: () => EPISTEMIC_SUPPORT_OPTIONS }),
      field("evidence_condition", "Evidence condition", "select", { required: true, options: () => EVIDENCE_CONDITION_OPTIONS }),
      field("outcome", "Finding outcome", "select", { required: true, options: () => FINDING_OUTCOME_OPTIONS }),
      field("supporting_evidence_ids", "Supporting evidence references", "multi-select", { options: (ctx) => evidenceOptions(ctx.datasets), wide: true, description: "Only already-linked Evidence Registry records from this investigation are selectable." }),
      field("contradictory_evidence_ids", "Contradictory evidence references", "multi-select", { options: (ctx) => evidenceOptions(ctx.datasets), wide: true, description: "Only already-linked Evidence Registry records from this investigation are selectable." }),
      field("supporting_case_event_ids", "Supporting case events", "multi-select", { options: (ctx) => caseEventOptions(ctx.datasets), wide: true, description: "Select exact case-ledger events that support this finding. TTL submits each event ID with its exact event sequence." }),
      field("contradictory_case_event_ids", "Contradictory case events", "multi-select", { options: (ctx) => caseEventOptions(ctx.datasets), wide: true, description: "Select exact case-ledger events that contradict this finding. TTL submits each event ID with its exact event sequence." }),
      field("limiting_case_event_ids", "Case events that limit the finding", "multi-select", { options: (ctx) => caseEventOptions(ctx.datasets), wide: true, description: "Use LIMITS for events that qualify or constrain what the finding can establish, such as an independent review event that does not prove execution." }),
      field("evidence_relationship_rationale", "Evidence relationship rationale", "textarea", { maxLength: 2000, wide: true, visibleWhen: (ctx) => ["supporting_evidence_ids", "contradictory_evidence_ids", "supporting_case_event_ids", "contradictory_case_event_ids", "limiting_case_event_ids"].some((key) => Array.isArray(ctx.values[key]) && (ctx.values[key] as unknown[]).length > 0), placeholder: "Explain why the selected evidence or case event supports, contradicts or limits this finding." }),
      field("materiality_assessment", "Materiality assessment", "select", { required: true, options: () => MATERIALITY_OPTIONS }),
      field("materiality_reason_codes", "Materiality reason codes (one per line)", "list", { required: true, maxItemLength: 64, wide: true, placeholder: "e.g. Decision impact", description: "Enter each reason in plain language. Uppercase or lowercase letters, spaces and hyphens are accepted; TTL converts each entry to its canonical code." }),
      field("materiality_rationale", "Materiality rationale", "textarea", { required: true, minLength: 12, maxLength: 4000, wide: true, placeholder: "Explain the materiality assessment within the exact approved scope." }),
      field("limitations", "Limitations (one per line)", "list", { maxItemLength: 4000, wide: true, placeholder: "One limitation per line" }),
      field("unresolved_matters", "Unresolved matters (one per line)", "list", { maxItemLength: 4000, wide: true, placeholder: "One unresolved matter per line" }),
    ];

    const createConclusionFields: IISOperationFieldSpec[] = [
      field("ttl_context", "TTL-derived case and scope context", "summary", { wide: true, summary: ttlDerivedContextSummary, description: "Refresh case identity and approved scope references if any required context is unavailable." }),
      field("title", "Conclusion title", "text", { required: true, minLength: 5, maxLength: 240, wide: true }),
      field("statement", "Conclusion statement", "textarea", { required: true, minLength: 24, maxLength: 10000, wide: true, placeholder: "State the conclusion and keep it within what the approved finding versions support" }),
      field("conclusion_basis", "Conclusion basis", "textarea", { required: true, minLength: 16, maxLength: 8000, wide: true, placeholder: "Explain how the exact finding versions support this conclusion" }),
      field("finding_version_refs", "Finding versions referenced", "multi-select", { required: true, minSelections: 1, options: (ctx) => exactEntityVersionOptions(ctx.datasets, "finding"), wide: true, description: "Select exact finding versions from this investigation. IDs and versions are assembled into the canonical reference payload." }),
      field("outcome", "Conclusion outcome", "select", { required: true, options: () => FINDING_OUTCOME_OPTIONS }),
      field("materiality_assessment", "Materiality assessment", "select", { required: true, options: () => MATERIALITY_OPTIONS }),
      field("materiality_reason_codes", "Materiality reason codes (one per line)", "list", { required: true, maxItemLength: 64, wide: true, placeholder: "e.g. Decision impact", description: "Enter each reason in plain language. Uppercase or lowercase letters, spaces and hyphens are accepted; TTL converts each entry to its canonical code." }),
      field("materiality_rationale", "Materiality rationale", "textarea", { required: true, minLength: 12, maxLength: 4000, wide: true }),
      field("limitations", "Limitations (one per line)", "list", { maxItemLength: 4000, wide: true, placeholder: "One limitation per line" }),
      field("unresolved_matters", "Unresolved matters (one per line)", "list", { maxItemLength: 4000, wide: true, placeholder: "One unresolved matter per line" }),
    ];

    const fieldsForExactVersion = (entity: "finding" | "conclusion"): IISOperationFieldSpec[] => [
      field("exactVersionRef", entity === "finding" ? "Exact finding version" : "Exact conclusion version", "select", {
        target: "path", required: true,
        options: (ctx) => exactEntityVersionOptions(ctx.datasets, entity),
        description: "Select the record and exact immutable version from the authorized case register. No manual ID or version entry is required.",
      }),
    ];

    const fieldsForCurrentEntity = (entity: "finding" | "conclusion", key: string): IISOperationFieldSpec[] => [
      field(key, entity === "finding" ? "Finding" : "Conclusion", "select", {
        target: "path", required: true, options: entity === "finding" ? findingIdOptions : conclusionIdOptions,
        description: "Select an existing record from this investigation's authorized register.",
      }),
    ];

    const reviewFields = (entity: "finding" | "conclusion"): IISOperationFieldSpec[] => [
      ...fieldsForExactVersion(entity),
      field("review_decision", "Review decision", "select", { required: true, options: () => REVIEW_DECISION_OPTIONS }),
      field("rationale", "Review rationale", "textarea", { required: true, minLength: 16, maxLength: 5000, wide: true, placeholder: "Explain the independent review recommendation" }),
      field("reviewer_comments", "Reviewer comments (one per line)", "list", { maxItemLength: 2000, wide: true }),
      field("challenge_references", entity === "finding" ? "Exact evidence relationships to challenge" : "Exact finding versions to challenge", "multi-select", {
        options: entity === "finding" ? findingRelationshipOptions : conclusionChallengeOptions,
        wide: true,
        visibleWhen: (ctx) => String(ctx.values.review_decision || "").trim().toUpperCase() === "CHALLENGE",
        description: entity === "finding"
          ? "Select relationship IDs from the exact finding version selected above."
          : "Select exact immutable finding versions that challenge the conclusion.",
      }),
    ];

    const decisionFields = (entity: "finding" | "conclusion"): IISOperationFieldSpec[] => [
      ...fieldsForExactVersion(entity),
      field("decision", "Approval decision", "select", { required: true, options: () => APPROVAL_DECISION_OPTIONS }),
      field("rationale", "Decision rationale", "textarea", { required: true, minLength: 16, maxLength: 5000, wide: true }),
    ];

    return [
      {
        id: "create-finding", group: "Finding lifecycle", title: "Register new finding",
        description: "Register a distinct new finding as its first DRAFT version. Use this operation only when the issue is not already represented by an existing finding; TTL derives its identity and case/scope/subject context from authorized case records.",
        fields: createFindingFields,
        buildPayload: (values, buildContext) => buildFindingPayload(values, buildContext),
        execute: (_ids, body) => api.createFinding(context, body),
      },
      {
        id: "get-finding", group: "Finding lifecycle", title: "Retrieve finding",
        description: "Retrieve an exact immutable finding version selected from this investigation's register.",
        fields: fieldsForExactVersion("finding"), body: false, refreshOnSuccess: false,
        execute: (ids) => { const ref = versionPair(ids, "exactVersionRef"); return api.getFinding(context, ref.id, ref.version); },
      },
      {
        id: "submit-finding", group: "Finding lifecycle", title: "Submit finding for review",
        description: "Submit the selected finding record's current version into independent review.",
        fields: fieldsForCurrentEntity("finding", "findingId"), body: false,
        execute: (ids) => api.submitFinding(context, ids.findingId),
      },
      {
        id: "revise-finding", group: "Finding lifecycle", title: "Revise existing finding",
        description: "Create the next immutable version of an existing finding. Select the finding to revise; TTL retains its identity and case/scope/subject lineage, advances its version, and preserves unchanged content and evidence relationships. Enter only what is changing.",
        fields: revisionFields("finding", "findingId"),
        loadSelectionContext: (_key, value) => api.getFinding(context, value),
        buildPayload: (values, buildContext) => buildFindingPayload(values, buildContext, getEntityRecord(buildContext.selectedContext, "finding"), String(values.findingId || "")),
        execute: (ids, body) => api.reviseFinding(context, ids.findingId, body),
      },
      {
        id: "review-finding", group: "Finding review & approval", title: "Independent finding review",
        description: "Record the independent reviewer recommendation. CHALLENGE requires exact finding-version references; backend reviewer separation remains authoritative.",
        fields: reviewFields("finding"),
        loadSelectionContext: (_key, value) => { const ref = parseExactVersion(value); return api.getFinding(context, ref.id, ref.version); },
        buildPayload: (values, buildContext) => ({
          review_decision: values.review_decision,
          rationale: values.rationale,
          reviewer_comments: values.reviewer_comments,
          challenge_references: buildChallengeReferences(values, "finding", buildContext.selectedContext),
          idempotency_key: buildContext.idempotencyKey,
        }),
        execute: (ids, body) => { const ref = versionPair(ids, "exactVersionRef"); return api.reviewFinding(context, ref.id, ref.version, body); },
      },
      {
        id: "decide-finding", group: "Finding review & approval", title: "Finding approval decision",
        description: "Record the independent decision for one exact finding version. The approver must use the decision code permitted by the active IIS decision contract.",
        fields: decisionFields("finding"),
        buildPayload: (values, buildContext) => ({ decision: values.decision, rationale: values.rationale, idempotency_key: buildContext.idempotencyKey }),
        execute: (ids, body) => { const ref = versionPair(ids, "exactVersionRef"); return api.decideFinding(context, ref.id, ref.version, body); },
      },
      {
        id: "finding-review-history", group: "Finding review & approval", title: "Finding review history",
        description: "Read immutable review and decision history for an exact finding version.",
        fields: fieldsForExactVersion("finding"), body: false, refreshOnSuccess: false,
        execute: (ids) => { const ref = versionPair(ids, "exactVersionRef"); return api.getFindingReviewHistory(context, ref.id, ref.version); },
      },
      {
        id: "create-conclusion", group: "Conclusion lifecycle", title: "Create conclusion version",
        description: "Create a DRAFT conclusion. TTL generates the identity, version, case/scope linkage and exact finding-version references from authorized registers.",
        fields: createConclusionFields,
        buildPayload: (values, buildContext) => buildConclusionPayload(values, buildContext),
        execute: (_ids, body) => api.createConclusion(context, body),
      },
      {
        id: "get-conclusion", group: "Conclusion lifecycle", title: "Retrieve conclusion",
        description: "Retrieve an exact immutable conclusion version selected from this investigation's register.",
        fields: fieldsForExactVersion("conclusion"), body: false, refreshOnSuccess: false,
        execute: (ids) => { const ref = versionPair(ids, "exactVersionRef"); return api.getConclusion(context, ref.id, ref.version); },
      },
      {
        id: "submit-conclusion", group: "Conclusion lifecycle", title: "Submit conclusion for review",
        description: "Submit the selected conclusion record's current version into independent review.",
        fields: fieldsForCurrentEntity("conclusion", "conclusionId"), body: false,
        execute: (ids) => api.submitConclusion(context, ids.conclusionId),
      },
      {
        id: "revise-conclusion", group: "Conclusion lifecycle", title: "Create conclusion revision",
        description: "Create a new immutable conclusion version. TTL preserves the exact finding-version references and scope lineage unless you explicitly update those references.",
        fields: revisionFields("conclusion", "conclusionId"),
        loadSelectionContext: (_key, value) => api.getConclusion(context, value),
        buildPayload: (values, buildContext) => buildConclusionPayload(values, buildContext, getEntityRecord(buildContext.selectedContext, "conclusion"), String(values.conclusionId || "")),
        execute: (ids, body) => api.reviseConclusion(context, ids.conclusionId, body),
      },
      {
        id: "review-conclusion", group: "Conclusion review & approval", title: "Independent conclusion review",
        description: "Record the independent reviewer recommendation. CHALLENGE is limited to exact finding versions referenced by the selected conclusion; backend reviewer separation remains authoritative.",
        fields: reviewFields("conclusion"),
        loadSelectionContext: (_key, value) => { const ref = parseExactVersion(value); return api.getConclusion(context, ref.id, ref.version); },
        buildPayload: (values, buildContext) => ({
          review_decision: values.review_decision,
          rationale: values.rationale,
          reviewer_comments: values.reviewer_comments,
          challenge_references: buildChallengeReferences(values, "conclusion", buildContext.selectedContext),
          idempotency_key: buildContext.idempotencyKey,
        }),
        execute: (ids, body) => { const ref = versionPair(ids, "exactVersionRef"); return api.reviewConclusion(context, ref.id, ref.version, body); },
      },
      {
        id: "decide-conclusion", group: "Conclusion review & approval", title: "Conclusion approval decision",
        description: "Record an independent decision for one exact conclusion version. The approver must use the decision code permitted by the active IIS decision contract.",
        fields: decisionFields("conclusion"),
        buildPayload: (values, buildContext) => ({ decision: values.decision, rationale: values.rationale, idempotency_key: buildContext.idempotencyKey }),
        execute: (ids, body) => { const ref = versionPair(ids, "exactVersionRef"); return api.decideConclusion(context, ref.id, ref.version, body); },
      },
      {
        id: "conclusion-review-history", group: "Conclusion review & approval", title: "Conclusion review history",
        description: "Read immutable review and decision history for an exact conclusion version.",
        fields: fieldsForExactVersion("conclusion"), body: false, refreshOnSuccess: false,
        execute: (ids) => { const ref = versionPair(ids, "exactVersionRef"); return api.getConclusionReviewHistory(context, ref.id, ref.version); },
      },
    ];
  }, [context]);

  return <IISOperationalWorkbench
    context={context}
    title="Findings, Conclusions & Independent Review"
    subtitle="Convert reviewed investigative analysis into bounded, evidence-supported findings and conclusions. Preserve support, contradiction, materiality, uncertainty, independent review, immutable versions and approval lineage."
    datasets={datasets}
    operations={operations}
    onCaseRefresh={reload}
    fullWidthDatasets
    collapsibleDatasets
  />;
}

export default function FindingsConclusionsPage() {
  return <IISCaseSubpageLoader activeModule="findings-conclusions">{({ context, reload }) => <FindingsWorkspace context={context} reload={reload} />}</IISCaseSubpageLoader>;
}
