export type UnknownRecord = Record<string, unknown>;

export function isRecord(value: unknown): value is UnknownRecord {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function normalizedErrorRecord(error: unknown): UnknownRecord {
  if (!isRecord(error)) return {};
  const payload = isRecord(error.payload) ? error.payload : {};
  const detail = isRecord(payload.detail) ? payload.detail : isRecord(error.detail) ? error.detail : {};
  return { ...error, ...payload, ...detail };
}

export function isTransientReadFailure(error: unknown): boolean {
  const record = normalizedErrorRecord(error);
  const statusValue = Number(record.status);
  const status = Number.isFinite(statusValue) ? statusValue : 0;
  if (status >= 500 && status <= 599) return true;
  const name = String(record.name ?? (isRecord(error) ? error.name : "") ?? "");
  const message = String(record.message ?? (isRecord(error) ? error.message : "") ?? "");
  return name === "TypeError" && /(failed to fetch|networkerror|load failed|fetch failed|network request failed)/i.test(message);
}

function isSafeNonNegativeInteger(value: unknown): boolean {
  const number = Number(value);
  return Number.isSafeInteger(number) && number >= 0;
}

function workspaceMatches(value: unknown, workspaceId: number): boolean {
  return Number(value) === workspaceId;
}

export function isValidAuditEventsResponse(value: unknown, workspaceId: number): boolean {
  return Array.isArray(value) && value.every((event) =>
    isRecord(event) &&
    workspaceMatches(event.workspace_id, workspaceId) &&
    isSafeNonNegativeInteger(event.id) &&
    typeof event.event_type === "string" &&
    typeof event.event_category === "string"
  );
}

export function isValidEvidenceRegistryPageResponse(
  value: unknown,
  workspaceId: number,
  expectedPage = 1,
  expectedPageSize = 50,
): boolean {
  if (!isRecord(value) || !workspaceMatches(value.workspace_id, workspaceId) || !Array.isArray(value.records) || !isRecord(value.pagination)) {
    return false;
  }
  const pagination = value.pagination;
  if (
    Number(pagination.page) !== expectedPage ||
    Number(pagination.page_size) !== expectedPageSize ||
    !isSafeNonNegativeInteger(pagination.total_records) ||
    !isSafeNonNegativeInteger(pagination.total_pages) ||
    typeof pagination.has_previous !== "boolean" ||
    typeof pagination.has_next !== "boolean"
  ) return false;
  return value.records.every((record) =>
    isRecord(record) &&
    typeof record.canonical_evidence_id === "string" &&
    record.canonical_evidence_id.trim().length > 0 &&
    (record.workspace_id === null || record.workspace_id === undefined || workspaceMatches(record.workspace_id, workspaceId)) &&
    isRecord(record.provider)
  );
}

export function isValidEvidenceRegistrySummaryResponse(value: unknown, workspaceId: number): boolean {
  return isRecord(value) &&
    workspaceMatches(value.workspace_id, workspaceId) &&
    isSafeNonNegativeInteger(value.total_records) &&
    isRecord(value.lifecycle_counts) &&
    isRecord(value.provider_counts) &&
    isRecord(value.evidence_type_counts);
}
