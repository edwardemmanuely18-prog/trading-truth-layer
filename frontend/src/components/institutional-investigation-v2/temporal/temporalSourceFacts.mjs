const record = (value) => value && typeof value === "object" && !Array.isArray(value) ? value : {};

function firstValue(...values) {
  for (const value of values) {
    if (typeof value === "string" && value.trim()) return value.trim();
    if (typeof value === "number" && Number.isFinite(value)) return String(value);
  }
  return undefined;
}

function explicitTimestamp(value) {
  if (typeof value !== "string") return undefined;
  const candidate = value.trim();
  if (!candidate || !/(?:Z|[+-]\d{2}:?\d{2})$/i.test(candidate)) return undefined;
  return Number.isNaN(Date.parse(candidate)) ? undefined : candidate;
}

function dateOnly(value) {
  if (typeof value !== "string") return undefined;
  const candidate = value.trim();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(candidate)) return undefined;
  return Number.isNaN(Date.parse(`${candidate}T00:00:00Z`)) ? undefined : candidate;
}

/**
 * Extracts only the source-declared temporal facts needed by IIS-05.
 * Values are read from the selected canonical Evidence Registry inspection;
 * callers must verify that the inspection matches the current case-linked ID,
 * version and hash before presenting or submitting these facts.
 */
export function extractTemporalSourceFacts(inspection) {
  const root = record(inspection);
  const metadata = record(root.metadata);
  const canonicalPayload = record(root.canonical_payload);
  const payloadMetadata = record(canonicalPayload.metadata);
  const institutional = record(
    metadata.institutional_source_fields
      ?? payloadMetadata.institutional_source_fields
      ?? canonicalPayload.institutional_source_fields,
  );

  const decisionDate = explicitTimestamp(firstValue(
    institutional.decision_date,
    institutional.event_occurred_at,
    institutional.occurred_at,
    institutional.event_time,
  ));
  const effectiveFrom = explicitTimestamp(firstValue(
    institutional.effective_at,
    institutional.effective_from,
  ));
  const observedAt = explicitTimestamp(firstValue(
    institutional.observed_at,
    institutional.source_observed_at,
  ));
  const sourceAsOfAt = explicitTimestamp(firstValue(
    institutional.source_as_of_at,
    institutional.as_of_at,
    institutional.snapshot_as_of,
  ));
  const sourcePublishedAt = explicitTimestamp(firstValue(
    institutional.source_published_at,
    institutional.published_at,
    institutional.public_release_at,
    institutional.publicly_released_at,
  ));
  const acquiredAt = explicitTimestamp(firstValue(
    institutional.acquired_at,
    institutional.acquisition_completed_at,
  ));
  const effectiveTo = explicitTimestamp(firstValue(
    institutional.effective_to,
    institutional.expires_at,
  ));
  const observationPeriodStart = dateOnly(firstValue(
    institutional.observation_period_start,
    institutional.period_start,
  ));
  const observationPeriodEnd = dateOnly(firstValue(
    institutional.observation_period_end,
    institutional.period_end,
  ));
  const sourceVintageDate = dateOnly(firstValue(
    institutional.source_vintage_date,
    institutional.vintage_date,
  ));

  return {
    decisionId: firstValue(institutional.decision_id, institutional.event_id, institutional.source_event_id),
    committeeName: firstValue(institutional.committee_name),
    strategyName: firstValue(institutional.strategy_name),
    decisionStatus: firstValue(institutional.decision_status, institutional.status),
    eventOccurredAt: decisionDate,
    effectiveFrom,
    sourceObservedAt: observedAt,
    sourceAsOfAt,
    sourcePublishedAt,
    acquiredAt,
    effectiveTo,
    observationPeriodStart,
    observationPeriodEnd,
    sourceVintageDate,
    sourceTimezone: firstValue(institutional.source_timezone, metadata.source_timezone) ?? "UTC",
    eventTimePrecision: decisionDate || effectiveFrom ? "EXACT"
      : observationPeriodStart || observationPeriodEnd || sourceVintageDate ? "DATE_ONLY" : "UNKNOWN",
    hasSourceTemporalFacts: Boolean(
      decisionDate || effectiveFrom || observedAt || sourceAsOfAt || sourcePublishedAt
      || acquiredAt || effectiveTo || observationPeriodStart || observationPeriodEnd || sourceVintageDate,
    ),
  };
}


/**
 * Builds only the IIS temporal payload fields that are explicitly declared by
 * the inspected source. The source observation timestamp is intentionally
 * exposed for display but is not mapped to source_as_of_at.
 */
export function temporalPayloadFieldsFromSourceFacts(facts) {
  const source = record(facts);
  const output = {};
  const mappings = [
    ["event_occurred_at", "eventOccurredAt"],
    ["effective_from", "effectiveFrom"],
    ["effective_to", "effectiveTo"],
    ["source_published_at", "sourcePublishedAt"],
    ["source_as_of_at", "sourceAsOfAt"],
    ["acquired_at", "acquiredAt"],
    ["observation_period_start", "observationPeriodStart"],
    ["observation_period_end", "observationPeriodEnd"],
    ["source_vintage_date", "sourceVintageDate"],
  ];
  for (const [payloadKey, factKey] of mappings) {
    const value = source[factKey];
    if (typeof value === "string" && value.trim()) output[payloadKey] = value.trim();
  }
  return output;
}

/** A strict same-source identity comparison; version is part of the identity. */
export function canonicalReferencesMatch(left, right) {
  const a = record(left);
  const b = record(right);
  const value = (source, keys) => firstValue(...keys.map((key) => source[key]))?.toUpperCase();
  return Boolean(
    value(a, ["domain"]) === value(b, ["domain"])
    && value(a, ["object_type", "evidence_type"]) === value(b, ["object_type", "evidence_type"])
    && value(a, ["canonical_id", "canonical_evidence_id"]) === value(b, ["canonical_id", "canonical_evidence_id"])
    && value(a, ["version", "evidence_version"]) === value(b, ["version", "evidence_version"]),
  );
}

/**
 * Returns same-source, same-version temporal records that have not themselves
 * already been superseded within the supplied investigation projection.
 * Callers must pass records from the currently authorized case timeline.
 */
export function matchingSupersessionCandidates(records, sourceReference) {
  const rows = Array.isArray(records) ? records.map(record) : [];
  const alreadySuperseded = new Set(rows
    .map((item) => firstValue(item.supersedes_record_id))
    .filter(Boolean));
  return rows.filter((item) => {
    const id = firstValue(item.temporal_record_id);
    if (!id || alreadySuperseded.has(id)) return false;
    let reference = item.canonical_reference_json ?? item.canonical_reference;
    if (typeof reference === "string") {
      try { reference = JSON.parse(reference); } catch { return false; }
    }
    return canonicalReferencesMatch(sourceReference, reference);
  });
}
