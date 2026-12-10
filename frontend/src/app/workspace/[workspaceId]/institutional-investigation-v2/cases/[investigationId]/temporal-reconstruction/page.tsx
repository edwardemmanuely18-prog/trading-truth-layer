"use client";

import { useMemo, useState } from "react";
import IISCaseSubpageLoader from "@/components/institutional-investigation-v2/shared/IISCaseSubpageLoader";
import IISOperationalWorkbench, {
  type IISDatasetSpec,
  type IISOperationSpec,
} from "@/components/institutional-investigation-v2/operations/IISOperationalWorkbench";
import TemporalReconstructionRegisters from "@/components/institutional-investigation-v2/temporal/TemporalReconstructionRegisters";
import { browserIanaTimeZone, localPickerDateTimeToUtcIso } from "@/components/institutional-investigation-v2/temporal/temporalDateTime.mjs";
import { extractTemporalSourceFacts, matchingSupersessionCandidates, temporalPayloadFieldsFromSourceFacts } from "@/components/institutional-investigation-v2/temporal/temporalSourceFacts.mjs";
import { normalizeStrategyInvestigationId, resolveStrategyEvidenceIdentity } from "@/components/institutional-investigation-v2/temporal/temporalStrategyEvidence.mjs";
import { institutionalInvestigationV2Api as api } from "@/lib/institutional-investigation-v2-api";
import type { IISCaseApiContext, IISRecordPayload } from "@/lib/institutional-investigation-v2-api";

type DataRecord = Record<string, unknown>;
type TemporalSelectOption = { value: string; label: string; description?: string; data?: DataRecord };
type TemporalOperationField = {
  key: string;
  label: string;
  kind: "text" | "textarea" | "select" | "multi-select" | "list" | "datetime" | "checkbox" | "summary";
  target?: "path" | "payload";
  required?: boolean;
  placeholder?: string;
  description?: string;
  wide?: boolean;
  minSelections?: number;
  maxSelections?: number;
  minLength?: number;
  maxLength?: number;
  maxItemLength?: number;
  options?: (context: TemporalFieldContext) => TemporalSelectOption[];
  visibleWhen?: (context: TemporalFieldContext) => boolean;
  summary?: (context: TemporalFieldContext) => Array<{ label: string; value: string; detail?: string }>;
};
type TemporalFieldContext = { datasets: Record<string, unknown>; values: Record<string, unknown>; selectedContext: unknown; idempotencyKey: string };

const REGISTRATION_TIMESTAMP_BY_REQUEST = new Map<string, string>();

function registrationTimestampFor(idempotencyKey: string): string {
  const existing = REGISTRATION_TIMESTAMP_BY_REQUEST.get(idempotencyKey);
  if (existing) return existing;
  const value = new Date().toISOString();
  REGISTRATION_TIMESTAMP_BY_REQUEST.set(idempotencyKey, value);
  return value;
}

const RECORD_TYPES = [
  { value: "OBSERVED_EVENT", label: "Observed event", description: "An event explicitly stated by a source." },
  { value: "SOURCE_OBSERVATION", label: "Source observation", description: "A source-specific observation or dated statement." },
  { value: "ACQUISITION_ACTIVITY", label: "Acquisition activity", description: "An acquisition or availability event in the evidence lifecycle." },
  { value: "REGISTRY_ACTIVITY", label: "Registry activity", description: "A canonical evidence registry lifecycle event." },
  { value: "CALCULATED_METRIC", label: "Calculated metric", description: "A metric produced by an identified canonical calculation source." },
  { value: "FINDING_REFERENCE", label: "Finding reference", description: "A reference to an already established finding." },
];

const WINDOW_TYPES = [
  { value: "PRE_EVENT", label: "Pre-event" },
  { value: "DURING_EVENT", label: "During event" },
  { value: "POST_EVENT", label: "Post-event" },
];

const STRATEGY_PHASES = [
  { value: "PRE_SURVIVAL", label: "Pre-survival" },
  { value: "SURVIVAL", label: "Survival" },
  { value: "POST_SURVIVAL", label: "Post-survival" },
];

const RECONSTRUCTION_TYPES = [
  { value: "OBSERVED", label: "Observed" },
  { value: "INFERRED", label: "Inferred" },
  { value: "ESTIMATED", label: "Estimated" },
  { value: "RECONSTRUCTED", label: "Reconstructed" },
  { value: "UNRESOLVED", label: "Unresolved" },
];

const KNOWLEDGE_BASES = [
  { value: "INSTITUTIONAL_ACQUISITION", label: "Institutional acquisition", description: "When the institution acquired or registered the information." },
  { value: "PUBLIC_RELEASE", label: "Public release", description: "When the source made the information publicly available." },
];

const SAFE_CONTEXT_KEYS = [
  "calendar_code", "event_category", "market_scope_code", "dimension_code",
  "methodology_name", "methodology_version", "engine_version", "time_source",
  "source_timezone", "availability_basis", "revision_number", "source_hash",
] as const;

function isRecord(value: unknown): value is DataRecord {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function readArray(source: unknown, key: string): unknown[] {
  return isRecord(source) && Array.isArray(source[key]) ? source[key] as unknown[] : [];
}

function textValue(source: unknown, keys: string[]): string | undefined {
  if (!isRecord(source)) return undefined;
  for (const key of keys) {
    const value = source[key];
    if (typeof value === "string" && value.trim()) return value.trim();
    if (typeof value === "number" && Number.isFinite(value)) return String(value);
  }
  return undefined;
}

function parseObject(value: unknown): DataRecord {
  if (isRecord(value)) return value;
  if (typeof value === "string" && value.trim()) {
    try {
      const parsed: unknown = JSON.parse(value);
      return isRecord(parsed) ? parsed : {};
    } catch {
      return {};
    }
  }
  return {};
}

function sourceSnapshot(record: DataRecord): DataRecord {
  return parseObject(record.registry_identity_snapshot_json ?? record.source_snapshot_json);
}

function sourceContext(record: DataRecord): DataRecord {
  const snapshot = sourceSnapshot(record);
  return parseObject(snapshot.source_context ?? snapshot.sourceContext);
}

function provenanceContext(record: DataRecord): DataRecord {
  const snapshot = sourceSnapshot(record);
  return parseObject(snapshot.provenance_reference ?? snapshot.provenance ?? snapshot.provenance_context);
}

function safeContextFromSource(record: DataRecord): DataRecord {
  const snapshot = sourceSnapshot(record);
  const source = sourceContext(record);
  const provenance = provenanceContext(record);
  const merged: DataRecord = { ...source, ...provenance };
  const result: DataRecord = {};
  for (const key of SAFE_CONTEXT_KEYS) {
    const value = merged[key] ?? snapshot[key];
    if (value === null || value === undefined) continue;
    if (["string", "number", "boolean"].includes(typeof value)) result[key] = value;
  }
  return result;
}

function evidenceRows(datasets: DataRecord): DataRecord[] {
  return readArray(datasets.evidence, "evidence_links").filter(isRecord);
}

function evidenceLabel(record: DataRecord): string {
  const canonicalId = textValue(record, ["canonical_evidence_id"]) || "Canonical evidence";
  const sourceType = textValue(sourceContext(record), ["institutional_source_record_type", "record_type"]);
  const rawType = textValue(record, ["evidence_type"]) || "Evidence";
  // Native source record type distinguishes multiple institutional records that
  // otherwise share the generic INSTITUTIONAL_SOURCE_RECORD Evidence Registry type.
  return `${(sourceType || rawType).replaceAll("_", " ")} · ${canonicalId}`;
}

function evidenceOptions(datasets: DataRecord): TemporalSelectOption[] {
  return evidenceRows(datasets).flatMap((record) => {
    const linkId = textValue(record, ["evidence_link_id"]);
    const canonicalId = textValue(record, ["canonical_evidence_id"]);
    const version = textValue(record, ["evidence_version"]);
    if (!linkId || !canonicalId || !version) return [];
    return [{
      value: linkId,
      label: evidenceLabel(record),
      description: [
        textValue(record, ["registry_lifecycle", "lifecycle_status", "status"]),
        textValue(record, ["relationship_type"])?.replaceAll("_", " "),
      ].filter(Boolean).join(" · ") || "Authorized evidence link in this investigation",
      data: record,
    }];
  });
}

function temporalRecords(datasets: DataRecord): DataRecord[] {
  const timeline = isRecord(datasets.timeline) ? datasets.timeline : {};
  return readArray(timeline, "temporal_records").filter(isRecord);
}

function temporalOptions(datasets: DataRecord): TemporalSelectOption[] {
  return temporalRecords(datasets).flatMap((record) => {
    const id = textValue(record, ["temporal_record_id"]);
    if (!id) return [];
    return [{
      value: id,
      label: textValue(record, ["title"]) || textValue(record, ["record_type"]) || id,
      description: [
        textValue(record, ["record_type"])?.replaceAll("_", " "),
        textValue(record, ["event_occurred_at"]),
        textValue(record, ["epistemic_support"])?.replaceAll("_", " "),
      ].filter(Boolean).join(" · "),
      data: record,
    }];
  });
}

function isStrategyEvidenceInspectionCandidate(record: DataRecord, identity: ReturnType<typeof resolveStrategyEvidenceIdentity>): boolean {
  const linkId = textValue(record, ["evidence_link_id"]);
  const canonicalId = textValue(record, ["canonical_evidence_id"]);
  const version = textValue(record, ["evidence_version"]);
  if (!linkId || !canonicalId || !version) return false;
  if (identity.eligible) return true;

  // The case evidence matrix intentionally carries a compact immutable identity
  // snapshot, not the full Registry canonical_payload. Governance decision and
  // investment-policy records can declare strategy/portfolio scope only inside
  // that full payload, so expose likely source candidates for exact lazy readback.
  const sourceType = textValue(sourceContext(record), ["institutional_source_record_type", "record_type", "source_record_type"]) || "";
  const evidenceType = textValue(record, ["evidence_type"]) || "";
  return evidenceType.toUpperCase() === "INSTITUTIONAL_SOURCE_RECORD"
    && /STRATEGY|PORTFOLIO|INVESTMENT|MANDATE|DECISION|POLICY/i.test(sourceType);
}

function strategyEvidenceOptions(datasets: DataRecord): TemporalSelectOption[] {
  return evidenceRows(datasets).flatMap((record) => {
    const identity = resolveStrategyEvidenceIdentity(record);
    const linkId = textValue(record, ["evidence_link_id"]);
    if (!linkId || !isStrategyEvidenceInspectionCandidate(record, identity)) return [];

    const declaredSubjects = [
      identity.strategyId ? `Strategy ${identity.strategyId}` : undefined,
      identity.portfolioId ? `Portfolio ${identity.portfolioId}` : undefined,
    ].filter(Boolean).join(" · ");

    return [{
      value: linkId,
      label: evidenceLabel(record),
      description: identity.eligible
        ? (declaredSubjects || "Case-linked canonical strategy or portfolio reference")
        : "Case-linked candidate · full canonical Registry detail is inspected before acceptance",
      data: record,
    }];
  });
}

function approvedMethodologyOptions(datasets: DataRecord): TemporalSelectOption[] {
  const planning = isRecord(datasets.planning) ? datasets.planning : {};
  const bundle = isRecord(planning.planning) ? planning.planning : planning;
  const workplan = isRecord(bundle.current_approved_workplan) ? bundle.current_approved_workplan : null;
  if (!workplan) return [];
  const version = Number(workplan.version_number);
  const workplanId = textValue(workplan, ["workplan_id"]);
  if (!Number.isInteger(version) || version < 1 || !workplanId) return [];
  return readArray(workplan, "methodology_procedures").flatMap((item) => {
    if (!isRecord(item)) return [];
    const code = textValue(item, ["procedure_code"]);
    const title = textValue(item, ["title"]);
    const method = textValue(item, ["method"]);
    if (!code || !title || !method) return [];
    return [{
      value: code,
      label: title,
      description: `${method} · Approved Workplan v${version}`,
      data: { ...item, workplan_id: workplanId, workplan_version: version },
    }];
  });
}

function methodologyFromSelection(datasets: DataRecord, procedureCode: string): { name: string; version: string } {
  const selected = approvedMethodologyOptions(datasets).find((option) => option.value === procedureCode);
  const record = selected?.data;
  if (!isRecord(record)) {
    throw new Error("Select the approved methodology procedure actually applied. TTL cannot invent a methodology or version.");
  }
  const title = textValue(record, ["title"]);
  const workplanVersion = Number(record.workplan_version);
  if (!title || !Number.isInteger(workplanVersion) || workplanVersion < 1) {
    throw new Error("The selected approved methodology is incomplete. Refresh the approved planning references.");
  }
  return { name: title, version: `WORKPLAN-${workplanVersion}/${procedureCode}` };
}

function getSelectedEvidence(datasets: DataRecord, linkId: string): DataRecord {
  const found = evidenceRows(datasets).find((row) => textValue(row, ["evidence_link_id"]) === linkId);
  if (!found) throw new Error("Select a source from the authorized evidence links attached to this investigation.");
  return found;
}

function canonicalEvidenceReference(record: DataRecord): DataRecord {
  const canonicalId = textValue(record, ["canonical_evidence_id"]);
  const version = textValue(record, ["evidence_version"]);
  const type = textValue(record, ["evidence_type"]);
  if (!canonicalId || !version || !type) {
    throw new Error("The selected evidence link does not expose an exact canonical evidence identity and version.");
  }
  return {
    domain: "EVIDENCE_REGISTRY",
    object_type: type.toUpperCase(),
    canonical_id: canonicalId,
    version,
  };
}

function formatSourceTimestamp(value: string | undefined): string {
  if (!value) return "Not declared by source";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Not declared by source";
  const zone = browserIanaTimeZone();
  const formatted = new Intl.DateTimeFormat(undefined, {
    day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
    timeZone: zone, timeZoneName: "short",
  }).format(date);
  return `${formatted} (${zone})`;
}

function selectedInspection(context: unknown, source: DataRecord): DataRecord {
  const inspection = parseObject(context);
  const linked = parseObject(inspection.__caseLink);
  const expectedId = textValue(source, ["canonical_evidence_id"]);
  const expectedVersion = Number(source.evidence_version);
  const expectedHash = textValue(source, ["evidence_hash"]);
  if (!expectedId || !Number.isInteger(expectedVersion) || expectedVersion < 1 || !expectedHash) {
    throw new Error("The selected case evidence link is missing its canonical ID, version or integrity hash.");
  }
  if (textValue(inspection, ["canonical_evidence_id"]) !== expectedId
      || Number(inspection.evidence_version) !== expectedVersion
      || String(inspection.evidence_hash || "").toLowerCase() !== expectedHash.toLowerCase()
      || (linked.workspace_id !== undefined && Number(inspection.workspace_id) !== Number(linked.workspace_id))) {
    throw new Error("The inspected Evidence Registry record no longer matches the selected case-linked evidence identity, version and hash. Refresh the evidence references.");
  }
  return inspection;
}

function sourceTemporalPreview(context: TemporalFieldContext): Array<{ label: string; value: string; detail?: string }> {
  if (!context.selectedContext) return [];
  const source = getSelectedEvidence(context.datasets as DataRecord, String(context.values.evidence_link_id || ""));
  const inspection = selectedInspection(context.selectedContext, source);
  const facts = extractTemporalSourceFacts(inspection);
  return [
    { label: "Canonical Evidence Registry source", value: textValue(source, ["canonical_evidence_id"]) || "Not available", detail: `Version ${textValue(source, ["evidence_version"]) || "unknown"} · ${textValue(source, ["evidence_type"]) || "Evidence"}` },
    { label: "Decision / event date", value: formatSourceTimestamp(facts.eventOccurredAt), detail: [facts.decisionId ? `Source decision ${facts.decisionId}` : undefined, facts.eventOccurredAt ? `Source timestamp: ${facts.eventOccurredAt}` : undefined].filter(Boolean).join(" · ") || undefined },
    { label: "Effective from", value: formatSourceTimestamp(facts.effectiveFrom), detail: facts.effectiveFrom ? `Source timestamp: ${facts.effectiveFrom}` : undefined },
    { label: "Source observed at", value: formatSourceTimestamp(facts.sourceObservedAt), detail: [facts.sourceObservedAt ? `Source timestamp: ${facts.sourceObservedAt}` : undefined, "Observation time is displayed separately; it is not substituted for source-as-of time."].filter(Boolean).join(" · ") },
    { label: "Decision status", value: facts.decisionStatus || "Not declared by source", detail: [facts.committeeName, facts.strategyName].filter(Boolean).join(" · ") || undefined },
  ];
}

function supersessionOptions(datasets: DataRecord, linkId: string): TemporalSelectOption[] {
  if (!linkId) return [];
  const source = getSelectedEvidence(datasets, linkId);
  const sourceReference = canonicalEvidenceReference(source);
  return matchingSupersessionCandidates(temporalRecords(datasets), sourceReference).flatMap((record) => {
    const id = textValue(record, ["temporal_record_id"]);
    if (!id) return [];
    const title = textValue(record, ["title"]) || textValue(record, ["record_type"]) || "Prior temporal record";
    const occurred = textValue(record, ["event_occurred_at"]);
    const when = occurred ? formatSourceTimestamp(occurred) : "Event time not recorded";
    return [{ value: id, label: title, description: `${when} · ${id}`, data: record }];
  }).sort((a, b) => Date.parse(String(b.data?.created_at || "")) - Date.parse(String(a.data?.created_at || "")));
}

function buildTemporalRecordPayload(values: Record<string, unknown>, buildContext: { datasets: Record<string, unknown>; selectedContext: unknown; idempotencyKey: string }): IISRecordPayload {
  const datasets = buildContext.datasets as DataRecord;
  const source = getSelectedEvidence(datasets, String(values.evidence_link_id || ""));
  if (!buildContext.selectedContext) {
    throw new Error("TTL has not inspected the selected Evidence Registry record. Re-select the source and wait for source verification to complete.");
  }
  const inspection = selectedInspection(buildContext.selectedContext, source);
  const facts = extractTemporalSourceFacts(inspection);

  // Keep decision/event time, effective time and source observation time distinct.
  const enteredOccurredAt = localPickerDateTimeToUtcIso(values.event_occurred_at);
  const occurredAt = facts.eventOccurredAt || enteredOccurredAt;
  const effectiveFrom = facts.effectiveFrom;
  const effectiveTo = facts.effectiveTo;
  const observationStart = facts.observationPeriodStart;
  const observationEnd = facts.observationPeriodEnd;
  const vintageDate = facts.sourceVintageDate;
  const sourcePublished = facts.sourcePublishedAt;
  const sourceAsOf = facts.sourceAsOfAt;
  const acquiredAt = facts.acquiredAt;

  if (effectiveFrom && effectiveTo && Date.parse(effectiveFrom) >= Date.parse(effectiveTo)) {
    throw new Error("The source metadata contains an invalid effective interval. Review the source record before registering it.");
  }
  if (observationStart && observationEnd && observationStart > observationEnd) {
    throw new Error("The source metadata contains an invalid observation period. Review the source record before registering it.");
  }
  const hasExactEventTime = Boolean(occurredAt || effectiveFrom);
  const hasDateOnlyBasis = Boolean(observationStart || vintageDate);
  const precision = hasExactEventTime ? "EXACT" : hasDateOnlyBasis ? "DATE_ONLY" : facts.eventTimePrecision;
  if (!occurredAt && !effectiveFrom && !observationStart && !observationEnd && !vintageDate
      && !sourcePublished && !sourceAsOf && !acquiredAt) {
    throw new Error("The selected source has no usable temporal value. Provide the event date and time only when it is genuinely absent from the source.");
  }

  const sourceTimezone = facts.sourceTimezone || textValue(sourceContext(source), ["source_timezone", "timezone"]) || "UTC";
  const payload: DataRecord = {
    record_type: String(values.record_type || "").toUpperCase(),
    title: String(values.title || "").trim(),
    description: String(values.description || "").trim(),
    source_event_id: facts.decisionId || textValue(sourceContext(source), ["source_event_id", "event_id"]),
    canonical_reference: canonicalEvidenceReference(source),
    source_timezone: sourceTimezone,
    event_time_precision: precision,
    // Current IIS-05 create_record contract requires this non-null field. Batch B should make it server-owned.
    registered_at: registrationTimestampFor(buildContext.idempotencyKey),
    epistemic_support: "NOT_ESTABLISHED",
    evidence_condition: "PARTIAL",
    safe_context: safeContextFromSource(source),
    idempotency_key: buildContext.idempotencyKey,
  };
  const sourceDomain = textValue(source, ["source_domain"]) || textValue(sourceContext(source), ["source_domain"]);
  if (sourceDomain) payload.source_domain = sourceDomain.toUpperCase();
  Object.assign(payload, temporalPayloadFieldsFromSourceFacts(facts));
  // The event-time picker is a fallback only; a source-declared decision/event
  // timestamp always wins and remains the exact UTC instant supplied by source.
  if (!facts.eventOccurredAt && enteredOccurredAt) payload.event_occurred_at = enteredOccurredAt;

  if (values.supersedes_prior_record === true) {
    const candidates = supersessionOptions(datasets, String(values.evidence_link_id || ""));
    const predecessorId = String(values.supersedes_record_id || "").trim();
    if (!predecessorId || !candidates.some((option) => option.value === predecessorId)) {
      throw new Error("Select an existing temporal record for the same canonical evidence ID and version to supersede.");
    }
    payload.supersedes_record_id = predecessorId;
  }
  return payload as IISRecordPayload;
}

function buildStrategyReference(record: DataRecord): DataRecord {
  const reference = canonicalEvidenceReference(record);
  return { ...reference, domain: "EVIDENCE_REGISTRY" };
}

function buildWindowPayload(values: Record<string, unknown>, buildContext: { datasets: Record<string, unknown>; idempotencyKey: string }): IISRecordPayload {
  const datasets = buildContext.datasets as DataRecord;
  const selected = temporalRecords(datasets).find((row) => textValue(row, ["temporal_record_id"]) === String(values.temporalRecordId || ""));
  if (!selected) throw new Error("Select a temporal record from this investigation.");

  const startsAt = localPickerDateTimeToUtcIso(values.starts_at);
  const endsAt = localPickerDateTimeToUtcIso(values.ends_at);
  if (!startsAt || !endsAt) throw new Error("Select both the episode start and end using the date-and-time picker.");
  if (Date.parse(startsAt) >= Date.parse(endsAt)) throw new Error("The episode end must be later than its start.");

  const procedure = methodologyFromSelection(datasets, String(values.methodology_procedure_code || ""));
  const safeContext = parseObject(selected.safe_context_json);
  // datetime-local is interpreted in the browser's IANA timezone; persist that
  // same timezone alongside the UTC-converted bounds for unambiguous display.
  const timezone = browserIanaTimeZone();
  const calendarCode = textValue(safeContext, ["calendar_code"]) || "UTC_24X7";

  const window: DataRecord = {
    window_type: String(values.window_type || "").toUpperCase(),
    starts_at: startsAt,
    ends_at: endsAt,
    timezone,
    calendar_code: calendarCode,
    methodology_name: procedure.name,
    methodology_version: procedure.version,
    allow_overlap: false,
  };
  return { windows: [window], idempotency_key: buildContext.idempotencyKey } as IISRecordPayload;
}

function buildStrategyPayload(values: Record<string, unknown>, buildContext: { datasets: Record<string, unknown>; selectedContext?: unknown; idempotencyKey: string }): IISRecordPayload {
  const datasets = buildContext.datasets as DataRecord;
  const selectedLinkId = String(values.strategy_evidence_link_id || "");
  const strategy = strategyEvidenceOptions(datasets).find((option) => option.value === selectedLinkId);
  if (!isRecord(strategy?.data)) throw new Error("Select a case-linked canonical strategy or portfolio evidence reference.");

  const selectedContext = parseObject(buildContext.selectedContext);
  const verifiedLink = parseObject(selectedContext.__caseLink);
  const verifiedIdentity = parseObject(selectedContext.__strategyIdentity);
  if (textValue(verifiedLink, ["evidence_link_id"]) !== selectedLinkId
      || verifiedIdentity.eligible !== true
      || textValue(verifiedLink, ["canonical_evidence_id"]) !== textValue(strategy.data, ["canonical_evidence_id"])
      || Number(verifiedLink.evidence_version) !== Number(strategy.data.evidence_version)) {
    throw new Error("Select and verify the exact case-linked canonical Registry record before recording its strategy lifecycle.");
  }

  const startsAt = localPickerDateTimeToUtcIso(values.starts_at);
  const endsAt = localPickerDateTimeToUtcIso(values.ends_at);
  if (!startsAt) throw new Error("Select the strategy phase start using the date-and-time picker.");
  if (endsAt && Date.parse(startsAt) >= Date.parse(endsAt)) throw new Error("Strategy lifecycle end must be later than its start.");

  const procedure = methodologyFromSelection(datasets, String(values.methodology_procedure_code || ""));
  // Strategy phase picker values are entered in browser-local time and
  // stored in UTC, so this timezone must match the picker interpretation.
  const timezone = browserIanaTimeZone();

  // The backend conservatively defaults epistemic support to NOT_ESTABLISHED
  // and limitations to an empty list when the source does not justify more.
  return {
    strategy_reference: buildStrategyReference(strategy.data),
    phase: String(values.phase || "").toUpperCase(),
    starts_at: startsAt,
    ...(endsAt ? { ends_at: endsAt } : {}),
    timezone,
    methodology_name: procedure.name,
    methodology_version: procedure.version,
    rationale: String(values.rationale || "").trim(),
    idempotency_key: buildContext.idempotencyKey,
  } as IISRecordPayload;
}

function buildReconstructionPayload(values: Record<string, unknown>, buildContext: { datasets: Record<string, unknown>; idempotencyKey: string }): IISRecordPayload {
  const datasets = buildContext.datasets as DataRecord;
  const procedure = methodologyFromSelection(datasets, String(values.methodology_procedure_code || ""));
  const reconstructionType = String(values.reconstruction_type || "").toUpperCase();
  const assumptions = Array.isArray(values.assumptions) ? values.assumptions : [];
  const limitations = Array.isArray(values.limitations) ? values.limitations : [];
  if (["INFERRED", "ESTIMATED", "RECONSTRUCTED"].includes(reconstructionType) && !assumptions.length) {
    throw new Error("Inferred, estimated and reconstructed outputs must disclose at least one assumption.");
  }
  if (["INFERRED", "ESTIMATED", "RECONSTRUCTED", "UNRESOLVED"].includes(reconstructionType) && !limitations.length) {
    throw new Error("This reconstruction type must disclose at least one limitation.");
  }
  const supportingIds = Array.isArray(values.supporting_temporal_record_ids) ? values.supporting_temporal_record_ids as string[] : [];
  return {
    reconstruction_type: reconstructionType,
    statement: String(values.statement || "").trim(),
    methodology_name: procedure.name,
    methodology_version: procedure.version,
    assumptions,
    limitations,
    supporting_temporal_record_ids: supportingIds,
    epistemic_support: "NOT_ESTABLISHED",
    evidence_condition: "PARTIAL",
    idempotency_key: buildContext.idempotencyKey,
  } as IISRecordPayload;
}

function buildReplayPayload(values: Record<string, unknown>, buildContext: { datasets: Record<string, unknown>; idempotencyKey: string }): IISRecordPayload {
  const datasets = buildContext.datasets as DataRecord;
  const cutoff = localPickerDateTimeToUtcIso(values.as_of_cutoff);
  if (!cutoff) throw new Error("Select the historical knowledge cutoff using the date-and-time picker.");

  const temporalIds = Array.isArray(values.temporal_record_ids) ? values.temporal_record_ids as string[] : [];
  const evidenceIds = Array.isArray(values.evidence_link_ids) ? values.evidence_link_ids as string[] : [];
  if (!temporalIds.length && !evidenceIds.length) throw new Error("Select at least one authorized temporal record or case-linked evidence reference for this replay.");

  const knownTemporalIds = new Set(temporalRecords(datasets).map((row) => textValue(row, ["temporal_record_id"])));
  const knownEvidenceIds = new Set(evidenceRows(datasets).map((row) => textValue(row, ["evidence_link_id"])));
  if (temporalIds.some((id) => !knownTemporalIds.has(id))) throw new Error("A selected temporal record is not in the current authorized case register. Refresh the page and select it again.");
  if (evidenceIds.some((id) => !knownEvidenceIds.has(id))) throw new Error("A selected evidence link is not in the current authorized case evidence register. Refresh and select it again.");

  return {
    as_of_cutoff: cutoff,
    cutoff_timezone: browserIanaTimeZone(),
    cutoff_granularity: "INSTANT",
    knowledge_basis: String(values.knowledge_basis || "INSTITUTIONAL_ACQUISITION").toUpperCase(),
    temporal_record_ids: temporalIds,
    evidence_link_ids: evidenceIds,
    market_observation_ids: [],
    market_state_snapshot_ids: [],
    market_analytics_result_ids: [],
    methodology_name: "IIS_TEMPORAL_AS_OF_REPLAY",
    methodology_version: "1.0.0",
    idempotency_key: buildContext.idempotencyKey,
  } as IISRecordPayload;
}

function TemporalWorkspace({ context, reload }: { context: IISCaseApiContext; reload: () => void }) {
  const [refreshKey, setRefreshKey] = useState(0);

  const datasets = useMemo<IISDatasetSpec[]>(() => [
    { id: "timeline", title: "Authorized temporal references", description: "Case temporal records and reconstruction references used by selectors.", visible: false, load: () => api.getInvestigationTimeline(context) },
    { id: "evidence", title: "Authorized evidence references", description: "Case-linked Evidence Registry records used by temporal selectors.", visible: false, load: () => api.getCaseEvidenceMatrix(context, { includeAcquisitions: false }) },
    { id: "planning", title: "Approved methodology references", description: "Current approved workplan and its methodology procedures.", visible: false, load: () => api.getPlanningBundle(context) },
  ], [context]);

  const operations = useMemo<IISOperationSpec[]>(() => {
    const evidenceSelector = (ctx: { datasets: Record<string, unknown> }) => evidenceOptions(ctx.datasets);
    const strategySelector = (ctx: { datasets: Record<string, unknown> }) => strategyEvidenceOptions(ctx.datasets);
    const temporalSelector = (ctx: { datasets: Record<string, unknown> }) => temporalOptions(ctx.datasets);
    const methodologySelector = (ctx: { datasets: Record<string, unknown> }) => approvedMethodologyOptions(ctx.datasets);

    const createTemporalFields: TemporalOperationField[] = [
      { key: "record_type", label: "Observation / event type", kind: "select", required: true, wide: true, options: () => RECORD_TYPES },
      { key: "title", label: "Record title", kind: "text", required: true, minLength: 4, maxLength: 240, placeholder: "Describe the event or observation", wide: true },
      { key: "description", label: "Description", kind: "textarea", maxLength: 4000, placeholder: "Optional source-grounded context", wide: true },
      { key: "evidence_link_id", label: "Authorized source / evidence reference", kind: "select", target: "path", required: true, wide: true, placeholder: "Select a case-linked Evidence Registry record", options: evidenceSelector, description: "TTL inspects the canonical Evidence Registry record after you select this case-linked reference, then resolves its source-declared temporal facts." },
      { key: "source_temporal_facts", label: "Source-declared temporal facts", kind: "summary", wide: true, visibleWhen: (ctx) => Boolean(ctx.selectedContext), description: "Select a case-linked source to inspect its declared event, effective and observation timestamps.", summary: sourceTemporalPreview },
      { key: "event_occurred_at", label: "Event date and time (only when not declared by the source)", kind: "datetime", description: "Use only when the selected source does not declare an event timestamp. The browser's local timezone is converted to an explicit UTC instant.", visibleWhen: (ctx) => {
        if (!ctx.selectedContext) return true;
        const source = getSelectedEvidence(ctx.datasets as DataRecord, String(ctx.values.evidence_link_id || ""));
        const inspection = selectedInspection(ctx.selectedContext, source);
        return !extractTemporalSourceFacts(inspection).eventOccurredAt;
      } },
      { key: "supersedes_prior_record", label: "This record supersedes an earlier temporal record", kind: "checkbox", wide: true, description: "Use this only to create an explicit, immutable successor relationship. The prior temporal record remains preserved.", visibleWhen: (ctx) => Boolean(ctx.values.evidence_link_id) && supersessionOptions(ctx.datasets as DataRecord, String(ctx.values.evidence_link_id)).length > 0 },
      { key: "supersedes_record_id", label: "Prior temporal record to supersede", kind: "select", wide: true, options: (ctx) => supersessionOptions(ctx.datasets as DataRecord, String(ctx.values.evidence_link_id || "")), description: "Only earlier records in this investigation with the same canonical Evidence Registry ID and version are selectable.", visibleWhen: (ctx) => ctx.values.supersedes_prior_record === true },
      { key: "supersession_preview", label: "Successor relationship preview", kind: "summary", wide: true, visibleWhen: (ctx) => ctx.values.supersedes_prior_record === true && Boolean(ctx.values.supersedes_record_id), summary: (ctx) => {
        const selectedId = String(ctx.values.supersedes_record_id || "");
        const predecessor = supersessionOptions(ctx.datasets as DataRecord, String(ctx.values.evidence_link_id || "")).find((option) => option.value === selectedId);
        const source = getSelectedEvidence(ctx.datasets as DataRecord, String(ctx.values.evidence_link_id || ""));
        return predecessor ? [
          { label: "New successor record", value: String(ctx.values.title || "Untitled temporal record") },
          { label: "Supersedes prior record", value: predecessor.label, detail: selectedId },
          { label: "Shared canonical source", value: textValue(source, ["canonical_evidence_id"]) || "Not available", detail: `Evidence version ${textValue(source, ["evidence_version"]) || "unknown"}` },
          { label: "Historical preservation", value: "Prior record remains immutable", detail: "The new temporal record will carry the explicit supersedes_record_id relationship." },
        ] : [];
      } },
    ];

    const windowFields: TemporalOperationField[] = [
      { key: "temporalRecordId", label: "Parent temporal record", kind: "select", target: "path", required: true, wide: true, placeholder: "Select an existing temporal record", options: temporalSelector },
      { key: "window_type", label: "Episode window", kind: "select", required: true, options: () => WINDOW_TYPES },
      { key: "starts_at", label: "Window starts", kind: "datetime", required: true, description: "Select the inclusive start date and time. The picker uses this browser's local timezone; TTL stores the instant in UTC." },
      { key: "ends_at", label: "Window ends", kind: "datetime", required: true, description: "Select the exclusive end date and time in this browser's local timezone. It must be later than the start." },
      { key: "methodology_procedure_code", label: "Approved methodology", kind: "select", required: true, wide: true, options: methodologySelector, description: "Resolved from the current approved workplan. TTL supplies the procedure name and version; the calendar is taken from source context when declared." },
    ];

    const strategyFields: TemporalOperationField[] = [
      { key: "strategy_evidence_link_id", label: "Canonical strategy / portfolio reference", kind: "select", target: "path", required: true, wide: true, placeholder: "Select a case-linked strategy or portfolio source", options: strategySelector, description: "Case-linked candidates are re-read from the canonical Evidence Registry. Only records whose full source payload declares strategy_id or portfolio_id are accepted." },
      { key: "strategy_source_preview", label: "Verified strategy / portfolio source", kind: "summary", wide: true, visibleWhen: (ctx) => Boolean(ctx.selectedContext), summary: (ctx) => {
        const selected = parseObject(ctx.selectedContext);
        const linked = parseObject(selected.__caseLink);
        const identity = parseObject(selected.__strategyIdentity);
        return [
          { label: "Canonical Evidence Registry source", value: textValue(linked, ["canonical_evidence_id"]) || "Not available", detail: `Version ${textValue(linked, ["evidence_version"]) || "unknown"} · ${textValue(linked, ["evidence_link_id"]) || ""}` },
          { label: "Strategy ID", value: textValue(identity, ["strategyId"]) || "Not declared" },
          { label: "Portfolio ID", value: textValue(identity, ["portfolioId"]) || "Not declared" },
          { label: "Source record type", value: textValue(identity, ["sourceRecordType"]) || "Not established" },
        ];
      } },
      { key: "phase", label: "Strategy phase", kind: "select", required: true, options: () => STRATEGY_PHASES },
      { key: "starts_at", label: "Phase starts", kind: "datetime", required: true, description: "Select the source-supported phase start using this browser's local timezone." },
      { key: "ends_at", label: "Phase ends (optional)", kind: "datetime", description: "Select the source-supported end in this browser's local timezone. Leave empty only when the source supports an open-ended phase." },
      { key: "methodology_procedure_code", label: "Approved methodology", kind: "select", required: true, wide: true, options: methodologySelector, description: "Methodology identity and version are pinned to the approved procedure. Selected date/time values use this browser's local timezone." },
      { key: "rationale", label: "Lifecycle rationale", kind: "textarea", required: true, minLength: 12, maxLength: 4000, wide: true, placeholder: "Explain the source-supported basis for this phase interval" },
    ];

    const reconstructionFields: TemporalOperationField[] = [
      { key: "temporalRecordId", label: "Anchor temporal record", kind: "select", target: "path", required: true, wide: true, options: temporalSelector },
      { key: "reconstruction_type", label: "Reconstruction type", kind: "select", required: true, options: () => RECONSTRUCTION_TYPES },
      { key: "statement", label: "Reconstruction statement", kind: "textarea", required: true, minLength: 12, maxLength: 8000, wide: true, placeholder: "State what can be reconstructed from the selected records and sources" },
      { key: "methodology_procedure_code", label: "Approved methodology", kind: "select", required: true, wide: true, options: methodologySelector },
      { key: "supporting_temporal_record_ids", label: "Supporting temporal records", kind: "multi-select", wide: true, options: temporalSelector, description: "Select only records already registered in this investigation." },
      { key: "assumptions", label: "Assumptions", kind: "list", maxItemLength: 1000, wide: true, placeholder: "One explicit assumption per line" },
      { key: "limitations", label: "Limitations", kind: "list", maxItemLength: 1000, wide: true, placeholder: "One limitation per line" },
    ];

    const replayFields: TemporalOperationField[] = [
      { key: "as_of_cutoff", label: "Historical as-of date and time", kind: "datetime", required: true, wide: true, description: "Choose the point-in-time knowledge cutoff. TTL applies the browser's IANA timezone and stores the cutoff as an explicit UTC instant." },
      { key: "knowledge_basis", label: "Knowledge basis", kind: "select", required: true, options: () => KNOWLEDGE_BASES, description: "Institutional acquisition and public release are different availability tests." },
      { key: "temporal_record_ids", label: "Temporal records", kind: "multi-select", wide: true, options: temporalSelector, description: "Select records already registered in this investigation." },
      { key: "evidence_link_ids", label: "Evidence Registry links", kind: "multi-select", wide: true, options: evidenceSelector, description: "Select evidence relationships already attached to this investigation." },
    ];

    return [
      {
        id: "create-temporal-record",
        group: "Chronology management",
        title: "Register temporal observation / event",
        description: "Capture the event, its source and the investigator assessment. TTL derives source publication, vintage, acquisition and registration provenance wherever declared by the selected evidence.",
        fields: createTemporalFields,
        loadSelectionContext: async (_fieldKey, evidenceLinkId) => {
          // Re-read the authorized case evidence matrix, then inspect only the
          // canonical record attached to the selected case link.
          const matrix = parseObject(await api.getCaseEvidenceMatrix(context, { includeAcquisitions: false }));
          const linked = readArray(matrix, "evidence_links").filter(isRecord)
            .find((row) => textValue(row, ["evidence_link_id"]) === evidenceLinkId);
          if (!linked) throw new Error("The selected evidence link is no longer attached to this investigation. Refresh the evidence references.");
          const canonicalId = textValue(linked, ["canonical_evidence_id"]);
          if (!canonicalId) throw new Error("The selected case evidence link has no canonical Evidence Registry ID.");
          const inspection = await api.inspectCaseEvidenceRegistryRecord(context, canonicalId);
          const inspected = parseObject(inspection as unknown);
          const version = Number(linked.evidence_version);
          if (Number(inspected.workspace_id) !== Number(context.workspaceId)
              || textValue(inspected, ["canonical_evidence_id"]) !== canonicalId
              || Number(inspected.evidence_version) !== version
              || String(inspected.evidence_hash || "").toLowerCase() !== String(linked.evidence_hash || "").toLowerCase()
              || String(inspected.lifecycle || "").toUpperCase() !== String(linked.registry_lifecycle || "").toUpperCase()) {
            throw new Error("The inspected Evidence Registry record did not match the selected case link's workspace, canonical ID, version, hash and lifecycle.");
          }
          return { ...inspected, __caseLink: linked };
        },
        buildPayload: (values, buildContext) => buildTemporalRecordPayload(values, buildContext),
        execute: (_ids, body) => api.createTemporalRecord(context, body),
      },
      {
        id: "create-episode-windows",
        group: "Chronology management",
        title: "Create temporal episode window",
        description: "Select the parent record and episode type, then choose the start and end in the calendar/time picker. TTL derives the timezone, calendar and approved methodology metadata.",
        fields: windowFields,
        buildPayload: (values, buildContext) => buildWindowPayload(values, buildContext),
        execute: (ids, body) => api.createTemporalEpisodeWindows(context, ids.temporalRecordId, body),
      },
      {
        id: "strategy-lifecycle",
        group: "Chronology management",
        title: "Record strategy lifecycle segment",
        description: "Record a source-supported strategy phase interval using an authorized canonical strategy or portfolio reference.",
        fields: strategyFields,
        loadSelectionContext: async (fieldKey, evidenceLinkId) => {
          if (fieldKey !== "strategy_evidence_link_id") throw new Error("Unexpected strategy lifecycle selection field.");
          // Re-read the case evidence matrix, then inspect only the exact canonical
          // Registry record attached to the selected case link. The compact case
          // snapshot alone is not treated as a full source-payload projection.
          const matrix = parseObject(await api.getCaseEvidenceMatrix(context, { includeAcquisitions: false }));
          const linked = readArray(matrix, "evidence_links").filter(isRecord)
            .find((row) => textValue(row, ["evidence_link_id"]) === evidenceLinkId);
          if (!linked) throw new Error("The selected evidence link is no longer attached to this investigation.");
          const activeInvestigationId = normalizeStrategyInvestigationId(context.investigationId);
          const linkedInvestigationId = normalizeStrategyInvestigationId(textValue(linked, ["investigation_id"]));
          if (!Number.isSafeInteger(Number(context.workspaceId))
              || Number(linked.workspace_id) !== Number(context.workspaceId)
              || !activeInvestigationId
              || !linkedInvestigationId
              || linkedInvestigationId !== activeInvestigationId) {
            throw new Error("The selected evidence link does not belong to the active workspace and investigation.");
          }
          const canonicalId = textValue(linked, ["canonical_evidence_id"]);
          if (!canonicalId) throw new Error("The selected case evidence link has no canonical Evidence Registry ID.");
          const inspection = parseObject(await api.inspectCaseEvidenceRegistryRecord(context, canonicalId));
          const version = Number(linked.evidence_version);
          if (Number(inspection.workspace_id) !== Number(context.workspaceId)
              || textValue(inspection, ["canonical_evidence_id"]) !== canonicalId
              || Number(inspection.evidence_version) !== version
              || String(inspection.evidence_hash || "").toLowerCase() !== String(linked.evidence_hash || "").toLowerCase()
              || String(inspection.lifecycle || "").toUpperCase() !== String(linked.registry_lifecycle || "").toUpperCase()) {
            throw new Error("The inspected Registry record did not match the selected case link's workspace, canonical ID, version, hash and lifecycle.");
          }
          const enrichedLink = { ...linked, canonical_record_inspection: inspection };
          const identity = resolveStrategyEvidenceIdentity(enrichedLink);
          if (!identity.eligible) {
            throw new Error("The selected canonical source does not explicitly declare strategy_id or portfolio_id in its full Registry source payload. It cannot be used as a strategy lifecycle subject.");
          }
          return { ...inspection, __caseLink: linked, __strategyIdentity: identity };
        },
        buildPayload: (values, buildContext) => buildStrategyPayload(values, buildContext),
        execute: (_ids, body) => api.createStrategyLifecycleSegment(context, body),
      },
      {
        id: "reconstruction",
        group: "Reconstruction and replay",
        title: "Create historical reconstruction",
        description: "Create a bounded reconstruction anchored to an existing temporal record, with explicit method, assumptions, uncertainty and limitations.",
        fields: reconstructionFields,
        buildPayload: (values, buildContext) => buildReconstructionPayload(values, buildContext),
        execute: (ids, body) => api.createTemporalReconstruction(context, ids.temporalRecordId, body),
      },
      {
        id: "replay",
        group: "Reconstruction and replay",
        title: "Create historical as-of replay",
        description: "Evaluate which selected authorized inputs were available at a declared historical cutoff. TTL performs availability classification and records the immutable replay snapshot.",
        fields: replayFields,
        buildPayload: (values, buildContext) => buildReplayPayload(values, buildContext),
        execute: (_ids, body) => api.createHistoricalTemporalReplay(context, body),
      },
    ];
  }, [context]);

  const handleCompleted = () => {
    setRefreshKey((current) => current + 1);
    reload();
  };

  return (
    <div className="space-y-5">
      <TemporalReconstructionRegisters context={context} refreshKey={refreshKey} />
      <div className="rounded-xl border border-slate-200 bg-slate-50/80 p-4">
        <div className="text-[10px] font-bold uppercase tracking-[0.15em] text-slate-400">Temporal operating boundary</div>
        <p className="mt-1 text-xs leading-5 text-slate-600">
          Missing intervals remain unknown, event occurrence does not establish source availability, and chronology does not establish causation. TTL derives identifiers and lineage from authorized case sources; investigators remain responsible for the actual temporal facts and professional assessments they submit.
        </p>
      </div>
      <IISOperationalWorkbench
        context={context}
        title="Governed temporal operations"
        subtitle="Capture source facts and investigator judgments through structured case-scoped operations. System identities, canonical reference objects and idempotency metadata are assembled by TTL."
        datasets={datasets}
        operations={operations}
        onCaseRefresh={handleCompleted}
        fullWidthDatasets
      />
    </div>
  );
}

export default function TemporalReconstructionPage() {
  return (
    <IISCaseSubpageLoader activeModule="temporal-reconstruction">
      {({ context, reload }) => <TemporalWorkspace context={context} reload={reload} />}
    </IISCaseSubpageLoader>
  );
}
