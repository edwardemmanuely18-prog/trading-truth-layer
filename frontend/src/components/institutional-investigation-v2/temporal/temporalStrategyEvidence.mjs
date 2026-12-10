
/**
 * Normalizes a Next.js investigation route parameter and a server-returned
 * case identifier to the same opaque case-ID representation. Next.js may
 * retain one encoded route layer (for example, iis%3A...); the case matrix
 * returns the decoded identifier (iis:...). Double encoding and path
 * separators fail closed.
 */
export function normalizeStrategyInvestigationId(value) {
  const raw = typeof value === "string" ? value.trim() : "";
  if (!raw) return undefined;

  let normalized;
  try {
    normalized = decodeURIComponent(raw);
  } catch {
    return undefined;
  }

  if (!normalized
      || normalized.trim() !== normalized
      || normalized.includes("%")
      || normalized === "."
      || normalized === ".."
      || /[\/\\\u0000-\u001F\u007F]/.test(normalized)) {
    return undefined;
  }
  return normalized;
}

function asRecord(value) {
  if (value && typeof value === "object" && !Array.isArray(value)) return value;
  if (typeof value === "string" && value.trim()) {
    try {
      const parsed = JSON.parse(value);
      return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
    } catch {
      return {};
    }
  }
  return {};
}

function textAt(record, keys) {
  for (const key of keys) {
    const value = record?.[key];
    if (typeof value === "string" && value.trim()) return value.trim();
    if (typeof value === "number" && Number.isFinite(value)) return String(value);
  }
  return undefined;
}

function sourceContainers(record) {
  const snapshot = asRecord(record.registry_identity_snapshot_json ?? record.source_snapshot_json);
  const sourceContext = asRecord(snapshot.source_context ?? snapshot.sourceContext);
  const provenanceSnapshot = asRecord(snapshot.provenance_reference ?? snapshot.provenance ?? snapshot.provenance_context);

  // Full Registry detail is returned by the existing Evidence Registry record
  // inspection route. Its source-native fields are carried in canonical_payload,
  // not in the compact immutable case-link identity snapshot.
  const inspection = asRecord(record.canonical_record_inspection);
  const canonical = asRecord(inspection.canonical_payload);
  const canonicalIdentity = asRecord(canonical.source_identity ?? canonical.identity);
  const canonicalMetadata = asRecord(canonical.metadata);
  const canonicalCustom = asRecord(canonical.custom_fields);
  const canonicalScope = asRecord(
    canonical.institutional_source_scope ?? canonical.source_scope ?? canonical.scope
      ?? canonicalCustom.institutional_source_scope ?? canonicalMetadata.institutional_source_scope,
  );
  const canonicalFields = asRecord(
    canonical.institutional_source_fields ?? canonical.source_fields ?? canonical.fields
      ?? canonicalCustom.institutional_source_fields ?? canonicalMetadata.institutional_source_fields,
  );
  const canonicalRaw = asRecord(
    canonical.institutional_source_raw_payload ?? canonical.source_native_payload ?? canonical.raw_payload
      ?? canonicalCustom.institutional_source_raw_payload ?? canonicalMetadata.institutional_source_raw_payload,
  );
  const provenancePayload = asRecord(inspection.provenance_payload);
  const provenance = { ...provenanceSnapshot, ...provenancePayload };

  const roots = [
    record, snapshot, sourceContext, provenanceSnapshot,
    inspection, canonical, canonicalIdentity, canonicalMetadata, canonicalCustom,
    canonicalScope, canonicalFields, canonicalRaw, provenancePayload,
  ];
  const nestedKeys = [
    "institutional_source_scope", "source_scope", "scope",
    "institutional_source_fields", "source_fields", "fields",
    "institutional_source_raw_payload", "source_native_payload", "raw_payload",
    "source_payload", "canonical_payload", "source_identity", "identity",
    "metadata", "custom_fields",
  ];
  const containers = [...roots];
  for (const root of roots) {
    for (const key of nestedKeys) {
      const nested = asRecord(root?.[key]);
      if (Object.keys(nested).length) containers.push(nested);
    }
  }
  return { snapshot, sourceContext, provenance, inspection, containers };
}

function inspectionMatchesCaseLink(record, inspection) {
  if (!inspection || !Object.keys(inspection).length) return true;
  const canonicalEvidenceId = textAt(record, ["canonical_evidence_id"]);
  const evidenceVersion = textAt(record, ["evidence_version"]);
  const evidenceHash = textAt(record, ["evidence_hash"]);
  const workspaceId = Number(record.workspace_id);
  const lifecycle = textAt(record, ["registry_lifecycle", "lifecycle"]);
  return Boolean(canonicalEvidenceId && evidenceVersion && evidenceHash)
    && textAt(inspection, ["canonical_evidence_id"]) === canonicalEvidenceId
    && textAt(inspection, ["evidence_version"]) === evidenceVersion
    && Number(inspection.workspace_id) === workspaceId
    && String(inspection.evidence_hash || "").toLowerCase() === evidenceHash.toLowerCase()
    && (!lifecycle || String(inspection.lifecycle || "").toUpperCase() === lifecycle.toUpperCase());
}

/**
 * Resolves a source-declared strategy/portfolio subject from an existing
 * case-linked Evidence Registry record. The case-link matrix is intentionally
 * compact; when canonical_record_inspection is attached, its exact Registry
 * identity is checked before any full canonical_payload fields are trusted.
 * No canonical subject ID is minted or inferred.
 */
export function resolveStrategyEvidenceIdentity(record) {
  if (!record || typeof record !== "object" || Array.isArray(record)) {
    return { eligible: false, reason: "INVALID_RECORD" };
  }

  const evidenceLinkId = textAt(record, ["evidence_link_id"]);
  const canonicalEvidenceId = textAt(record, ["canonical_evidence_id"]);
  const evidenceVersion = textAt(record, ["evidence_version"]);
  if (!evidenceLinkId || !canonicalEvidenceId || !evidenceVersion) {
    return { eligible: false, reason: "MISSING_CASE_LINK_IDENTITY" };
  }

  const { sourceContext, inspection, containers } = sourceContainers(record);
  if (inspection && Object.keys(inspection).length && !inspectionMatchesCaseLink(record, inspection)) {
    return { eligible: false, reason: "CANONICAL_REGISTRY_IDENTITY_MISMATCH" };
  }

  const sourceType = [
    textAt(record, ["evidence_type"]),
    ...containers.map((item) => textAt(item, [
      "institutional_source_record_type", "native_record_type", "record_type", "object_type", "source_type",
      "domain", "source_domain",
    ])),
  ].filter(Boolean).join(" ").toUpperCase();

  const strategyId = containers.map((item) => textAt(item, ["strategy_id", "strategyId", "canonical_strategy_id"]))
    .find(Boolean);
  const portfolioId = containers.map((item) => textAt(item, ["portfolio_id", "portfolioId", "canonical_portfolio_id"]))
    .find(Boolean);

  const explicitlyScoped = Boolean(strategyId || portfolioId);
  const recognizedSourceType = /STRATEGY|PORTFOLIO|INVESTMENT_POLICY|MANDATE/.test(sourceType);
  if (!explicitlyScoped && !recognizedSourceType) {
    return {
      eligible: false,
      reason: "NO_SOURCE_DECLARED_STRATEGY_OR_PORTFOLIO_SCOPE",
    };
  }

  return {
    eligible: true,
    reason: strategyId ? "STRATEGY_SCOPE_DECLARED" : portfolioId ? "PORTFOLIO_SCOPE_DECLARED" : "RECOGNIZED_SOURCE_TYPE",
    strategyId,
    portfolioId,
    evidenceLinkId,
    canonicalEvidenceId,
    evidenceVersion,
    sourceRecordType: textAt(sourceContext, ["institutional_source_record_type", "record_type", "object_type", "source_type"])
      || textAt(inspection?.canonical_payload, ["institutional_source_record_type", "record_type"]),
  };
}
