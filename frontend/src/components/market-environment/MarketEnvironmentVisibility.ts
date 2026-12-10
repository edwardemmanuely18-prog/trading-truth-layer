/**
 * User-facing provider visibility policy for Market Environment.
 *
 * Cboe is temporarily hidden pending contractual market-data entitlement.
 * This is a presentation filter only. It does not mutate backend records,
 * catalog state, acquisition history, observations, or audit history.
 */
export const HIDDEN_MARKET_ENVIRONMENT_PROVIDER_CODES = new Set(["CBOE"]);
export const HIDDEN_MARKET_ENVIRONMENT_DATASET_CODES = new Set([
  "CBOE_LICENSED_VOLATILITY",
]);

function token(value: unknown): string {
  return String(value ?? "").trim().toUpperCase().replace(/[\s-]+/g, "_");
}

export function isHiddenMarketEnvironmentProviderCode(value: unknown): boolean {
  const normalized = token(value);
  return HIDDEN_MARKET_ENVIRONMENT_PROVIDER_CODES.has(normalized)
    || normalized.startsWith("CBOE_");
}

export function filterVisibleMarketEnvironmentSources<T extends { source_code?: unknown }>(rows: T[]): T[] {
  return rows.filter((row) => !isHiddenMarketEnvironmentProviderCode(row.source_code));
}

export function getHiddenMarketEnvironmentSourceIds<T extends { id: unknown; source_code?: unknown }>(sources: T[]): Set<string> {
  return new Set(
    sources
      .filter((row) => isHiddenMarketEnvironmentProviderCode(row.source_code))
      .map((row) => String(row.id)),
  );
}

export function filterVisibleMarketEnvironmentConnectors<T extends { connector_code?: unknown; source_id?: unknown }>(
  rows: T[],
  hiddenSourceIds: Set<string> = new Set(),
): T[] {
  return rows.filter((row) =>
    !isHiddenMarketEnvironmentProviderCode(row.connector_code)
    && !hiddenSourceIds.has(String(row.source_id ?? "")),
  );
}

export function getHiddenMarketEnvironmentDatasetIds<
  S extends { id: unknown; source_code?: unknown },
  D extends { id: unknown; source_id?: unknown; dataset_code?: unknown },
>(datasets: D[], sources: S[]): Set<string> {
  const hiddenSourceIds = getHiddenMarketEnvironmentSourceIds(sources);
  return new Set(
    datasets
      .filter((row) =>
        hiddenSourceIds.has(String(row.source_id ?? ""))
        || HIDDEN_MARKET_ENVIRONMENT_DATASET_CODES.has(token(row.dataset_code)),
      )
      .map((row) => String(row.id)),
  );
}

export function getHiddenMarketEnvironmentSeriesIds<
  R extends { id: unknown; dataset_id?: unknown; series_code?: unknown },
>(series: R[], hiddenDatasetIds: Set<string>): Set<string> {
  return new Set(
    series
      .filter((row) =>
        hiddenDatasetIds.has(String(row.dataset_id ?? ""))
        || isHiddenMarketEnvironmentProviderCode(row.series_code),
      )
      .map((row) => String(row.id)),
  );
}

export function filterVisibleMarketEnvironmentDatasets<
  S extends { id: unknown; source_code?: unknown },
  D extends { id: unknown; source_id?: unknown; dataset_code?: unknown },
>(datasets: D[], sources: S[]): D[] {
  const hiddenIds = getHiddenMarketEnvironmentDatasetIds(datasets, sources);
  return datasets.filter((row) => !hiddenIds.has(String(row.id)));
}

export function filterVisibleMarketEnvironmentSeries<
  S extends { id: unknown; source_code?: unknown },
  D extends { id: unknown; source_id?: unknown; dataset_code?: unknown },
  R extends { id: unknown; dataset_id?: unknown; series_code?: unknown },
>(series: R[], datasets: D[], sources: S[]): R[] {
  const hiddenDatasetIds = getHiddenMarketEnvironmentDatasetIds(datasets, sources);
  const hiddenSeriesIds = getHiddenMarketEnvironmentSeriesIds(series, hiddenDatasetIds);
  return series.filter((row) => !hiddenSeriesIds.has(String(row.id)));
}

export function filterVisibleMarketEnvironmentObservations<T extends { series_id?: unknown }>(
  rows: T[], hiddenSeriesIds: Set<string>,
): T[] {
  return rows.filter((row) => !hiddenSeriesIds.has(String(row.series_id ?? "")));
}

export function filterVisibleMarketEnvironmentReleases<T extends { source_id?: unknown; dataset_id?: unknown }>(
  rows: T[], hiddenSourceIds: Set<string>, hiddenDatasetIds: Set<string>,
): T[] {
  return rows.filter((row) =>
    !hiddenSourceIds.has(String(row.source_id ?? ""))
    && !hiddenDatasetIds.has(String(row.dataset_id ?? "")),
  );
}

export function filterVisibleMarketEnvironmentIndicators<T extends { series_id?: unknown }>(
  rows: T[], hiddenSeriesIds: Set<string>,
): T[] {
  return rows.filter((row) => !hiddenSeriesIds.has(String(row.series_id ?? "")));
}

export function filterVisibleMarketEnvironmentAcquisitionRuns<
  T extends { source_id?: unknown; dataset_id?: unknown; requested_series_codes?: unknown },
>(rows: T[], hiddenSourceIds: Set<string>, hiddenDatasetIds: Set<string>): T[] {
  return rows.filter((row) => {
    if (hiddenSourceIds.has(String(row.source_id ?? ""))) return false;
    if (hiddenDatasetIds.has(String(row.dataset_id ?? ""))) return false;
    const codes = Array.isArray(row.requested_series_codes) ? row.requested_series_codes : [];
    return !codes.some((code) => isHiddenMarketEnvironmentProviderCode(code));
  });
}

function containsHiddenProviderReference(value: unknown, hiddenIds: Set<string>, depth = 0): boolean {
  if (depth > 8 || value === null || value === undefined) return false;
  if (typeof value === "string" || typeof value === "number") {
    const text = String(value);
    return hiddenIds.has(text) || /\bCBOE\b|CBOE_/i.test(text) || /Cboe Global Markets/i.test(text);
  }
  if (Array.isArray(value)) {
    return value.some((item) => containsHiddenProviderReference(item, hiddenIds, depth + 1));
  }
  if (typeof value === "object") {
    return Object.entries(value as Record<string, unknown>).some(([key, item]) =>
      isHiddenMarketEnvironmentProviderCode(key)
      || containsHiddenProviderReference(item, hiddenIds, depth + 1),
    );
  }
  return false;
}

export function hasHiddenMarketEnvironmentReference(value: unknown, hiddenEntityIds: Set<string> = new Set()): boolean {
  return containsHiddenProviderReference(value, hiddenEntityIds);
}

export function filterVisibleMarketEnvironmentAuditEvents<T extends object>(
  rows: T[], hiddenEntityIds: Set<string>,
): T[] {
  return rows.filter((row) => !containsHiddenProviderReference(row, hiddenEntityIds));
}

export function filterVisibleProviderReadiness<T extends { source_code?: unknown }>(rows: T[]): T[] {
  return rows.filter((row) => !isHiddenMarketEnvironmentProviderCode(row.source_code));
}

/** Remove the hidden provider's contribution from aggregate readiness buckets. */
export function filterProviderReadinessSummary<T extends object, R extends {
  source_code?: unknown; health_status?: unknown; credential_status?: unknown; licensing_status?: unknown;
}>(summary: T | undefined, allItems: R[], visibleItems: R[]): T | undefined {
  if (!summary) return summary;
  const hiddenItems = allItems.filter((row) => isHiddenMarketEnvironmentProviderCode(row.source_code));
  const result: Record<string, unknown> = { ...(summary as Record<string, unknown>), total: visibleItems.length };
  const health = (row: R) => token(row.health_status);
  const credential = (row: R) => token(row.credential_status);
  const decrement = (field: string, count: number) => {
    const value = result[field];
    if (typeof value === "number") result[field] = Math.max(0, value - count);
  };
  decrement("last_successful", hiddenItems.filter((row) => health(row) === "LAST_SUCCESSFUL").length);
  decrement("not_tested", hiddenItems.filter((row) => health(row) === "NOT_TESTED").length);
  decrement("recent_failure", hiddenItems.filter((row) => health(row) === "RECENT_FAILURE").length);
  decrement("license_required", hiddenItems.filter((row) =>
    health(row) === "LICENSE_REQUIRED" || token(row.licensing_status) === "ENTITLEMENT_REQUIRED",
  ).length);
  decrement("credentials_configured", hiddenItems.filter((row) =>
    ["CONFIGURED", "PRESENT", "CREDENTIALS_CONFIGURED"].includes(credential(row)),
  ).length);
  decrement("credentials_not_required", hiddenItems.filter((row) =>
    ["NOT_REQUIRED", "NO_KEY_REQUIRED"].includes(credential(row)),
  ).length);
  decrement("credentials_missing", hiddenItems.filter((row) =>
    ["MISSING", "CREDENTIALS_MISSING", "NOT_CONFIGURED"].includes(credential(row)),
  ).length);
  return result as T;
}
