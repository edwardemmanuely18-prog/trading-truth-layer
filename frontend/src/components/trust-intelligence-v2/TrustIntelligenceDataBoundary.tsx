"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, type TrustIntelligenceDomainResponse, type TrustIntelligenceSubdomainResponse, type TrustIntelligenceSubdomainSlug } from "@/lib/api";
import { EmptyState } from "./TrustIntelligencePrimitives";
import { asRecord, stringValue } from "./TrustIntelligenceUtils";
import type { UnknownRecord } from "./TrustIntelligenceTypes";
import WorkspaceAccessNotice from "@/components/WorkspaceAccessNotice";
import WorkspacePageStateBanner from "@/components/WorkspacePageStateBanner";
import {
  resolveWorkspaceAccessError,
  type WorkspaceAccessError,
} from "@/lib/workspace-access-messaging";
import { decodeWorkspaceProjectionTransport } from "./trustIntelligenceWorkspaceProjectionTransport";

export type DomainPayload = UnknownRecord & {
  domain?: unknown; contract_version?: unknown; workspace_id?: unknown; claim_id?: unknown; version_number?: unknown;
  availability?: unknown; state?: unknown; canonical_state?: unknown; subdomains?: unknown; graphs?: unknown;
  pillar_intelligence?: unknown; pillar_relationships?: unknown; analytical_intelligence?: unknown; institutional_monitoring?: unknown; workspace_claim_monitoring?: unknown;
  temporal_context?: unknown; limitations?: unknown; provenance?: unknown; metadata?: unknown; overview_contract?: unknown;
};
export type SubdomainPayload = UnknownRecord & {
  domain?: unknown; contract_version?: unknown; workspace_id?: unknown; claim_id?: unknown; version_number?: unknown;
  subdomain?: unknown; canonical_state?: unknown; graphs?: unknown; metadata?: unknown;
};

function normalizeDomain(response: TrustIntelligenceDomainResponse): DomainPayload {
  const value = asRecord(response);
  const nested = asRecord(value.data);
  return Object.keys(nested).length ? { ...value, ...nested } : value;
}
function normalizeSubdomain(response: TrustIntelligenceSubdomainResponse): SubdomainPayload {
  const value = asRecord(response);
  const nested = asRecord(value.data);
  return Object.keys(nested).length ? { ...value, ...nested } : value;
}

function errorMessage(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  if (typeof error === "string") return error;
  if (error && typeof error === "object") {
    const record = error as Record<string, unknown>;
    return stringValue(record.detail ?? record.message, "Unable to load the governed Institutional Trust state.");
  }
  return "Unable to load the governed Institutional Trust state.";
}
export type TrustIntelligenceRequestFailure =
  | { kind: "access"; accessFailure: WorkspaceAccessError }
  | { kind: "authorization" }
  | { kind: "plan" }
  | { kind: "service" }
  | { kind: "neutral" };

type RequestSnapshot<T> = { key: string; payload: T };
type RequestFailureState = { key: string; failure: TrustIntelligenceRequestFailure };
type RequestLoadingState = { key: string; loading: boolean };

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function errorRecords(error: unknown): Record<string, unknown>[] {
  const records: Record<string, unknown>[] = [];
  const add = (value: unknown) => {
    if (!isRecord(value)) return;
    records.push(value);
    if (isRecord(value.detail)) records.push(value.detail);
    if (isRecord(value.payload)) {
      records.push(value.payload);
      if (isRecord(value.payload.detail)) records.push(value.payload.detail);
    }
  };
  add(error);
  if (isRecord(error)) {
    add(error.payload);
    if (typeof error.rawBody === "string" && error.rawBody.trim()) {
      try { add(JSON.parse(error.rawBody)); } catch { /* Keep malformed bodies neutral. */ }
    }
  }
  return records;
}

function isPlanUnavailable(error: unknown): boolean {
  return errorRecords(error).some((record) =>
    String(record.code ?? "").trim().toLowerCase() === "page_locked" ||
    String(record.code ?? "").trim().toLowerCase() === "plan_unavailable" ||
    record.upgrade_required === true
  );
}

function isServiceFailure(error: unknown): boolean {
  const records = errorRecords(error);
  for (const record of records) {
    const statusValue = record.status ?? record.status_code ?? record.statusCode;
    const status = typeof statusValue === "number" ? statusValue : Number(statusValue);
    if (Number.isInteger(status) && (status === 408 || (status >= 500 && status <= 599))) return true;
    const code = String(record.code ?? "").trim().toLowerCase();
    if ([
      "service_unavailable",
      "upstream_service_error",
      "gateway_timeout",
      "bad_gateway",
      "internal_server_error",
      "request_timeout",
    ].includes(code)) return true;
  }
  if (error instanceof Error && error.name === "TypeError") {
    return /failed to fetch|network request failed|fetch failed|load failed|networkerror/i.test(error.message);
  }
  return false;
}

export function classifyTrustIntelligenceFailure(error: unknown): TrustIntelligenceRequestFailure {
  if (isPlanUnavailable(error)) return { kind: "plan" };
  const accessFailure = resolveWorkspaceAccessError(error);
  if (accessFailure) return { kind: "access", accessFailure };
  const status = errorRecords(error).map((record) => {
    const value = record.status ?? record.status_code ?? record.statusCode;
    return typeof value === "number" ? value : Number(value);
  }).find((value) => Number.isInteger(value));
  if (status === 403) return { kind: "authorization" };
  if (isServiceFailure(error)) return { kind: "service" };
  return { kind: "neutral" };
}

class TrustIntelligenceWorkspaceMismatchError extends Error {
  constructor() {
    super("The Trust Intelligence response could not be verified for the requested workspace.");
    this.name = "TrustIntelligenceWorkspaceMismatchError";
  }
}

function requireWorkspaceMatch<T extends UnknownRecord>(payload: T, requestedWorkspaceId: number): T {
  const responseWorkspaceId = payload.workspace_id;
  if (
    typeof responseWorkspaceId !== "number" ||
    !Number.isSafeInteger(responseWorkspaceId) ||
    responseWorkspaceId !== requestedWorkspaceId
  ) {
    throw new TrustIntelligenceWorkspaceMismatchError();
  }
  return payload;
}

function useTrustIntelligenceRequest<T>(
  workspaceId: number,
  resourceKey: string,
  request: () => Promise<T>,
) {
  const key = `${workspaceId}:${resourceKey}`;
  const activeKeyRef = useRef(key);
  const requestSequenceRef = useRef(0);
  activeKeyRef.current = key;

  const [snapshot, setSnapshot] = useState<RequestSnapshot<T> | null>(null);
  const [failureState, setFailureState] = useState<RequestFailureState | null>(null);
  const [loadingState, setLoadingState] = useState<RequestLoadingState | null>(null);

  const load = useCallback(async () => {
    const requestKey = key;
    const requestSequence = ++requestSequenceRef.current;
    const isCurrentRequest = () =>
      requestSequenceRef.current === requestSequence && activeKeyRef.current === requestKey;

    if (!Number.isInteger(workspaceId) || workspaceId < 1) {
      if (isCurrentRequest()) {
        setSnapshot(null);
        setFailureState({ key: requestKey, failure: { kind: "neutral" } });
        setLoadingState({ key: requestKey, loading: false });
      }
      return;
    }

    setLoadingState({ key: requestKey, loading: true });
    setFailureState((current) => current?.key === requestKey ? null : current);

    try {
      const payload = await request();
      if (!isCurrentRequest()) return;
      setSnapshot({ key: requestKey, payload });
      setFailureState((current) => current?.key === requestKey ? null : current);
    } catch (cause) {
      if (!isCurrentRequest()) return;
      const failure = classifyTrustIntelligenceFailure(cause);
      // Only transient network/service failures may retain a previously verified
      // snapshot, and the key binds that snapshot to this exact workspace/view.
      if (failure.kind !== "service") {
        setSnapshot((current) => current?.key === requestKey ? null : current);
      }
      setFailureState({ key: requestKey, failure });
    } finally {
      if (isCurrentRequest()) setLoadingState({ key: requestKey, loading: false });
    }
  }, [key, request, workspaceId]);

  useEffect(() => {
    void load();
    return () => { requestSequenceRef.current += 1; };
  }, [load]);

  const data = snapshot?.key === key ? snapshot.payload : null;
  const error = failureState?.key === key ? failureState.failure : null;
  const loading = loadingState?.key === key ? loadingState.loading : true;
  const snapshotRetained = Boolean(data && error?.kind === "service");

  return { data, error, loading, reload: load, snapshotRetained };
}

export function useTrustIntelligenceDomain(workspaceId: number) {
  const request = useCallback(async () => {
    const payload = normalizeDomain(await api.getTrustIntelligence(workspaceId));
    return requireWorkspaceMatch(payload, workspaceId);
  }, [workspaceId]);
  return useTrustIntelligenceRequest(workspaceId, "overview", request);
}

export function useTrustIntelligenceWorkspaceProjection(workspaceId: number) {
  const request = useCallback(async (): Promise<UnknownRecord> => {
    const response = asRecord(await api.getTrustIntelligenceWorkspaceProjection(workspaceId));
    const metadata = asRecord(response.metadata);
    const responseWorkspaceId = metadata.workspace_id ?? asRecord(response.payload).workspace_id;
    requireWorkspaceMatch({ workspace_id: responseWorkspaceId }, workspaceId);

    // New production format returns the compact zlib blob so the memory-
    // constrained API never expands the duplicated legacy response graph.
    const transport = asRecord(response.payload_transport);
    if (Object.keys(transport).length) {
      const payload = await decodeWorkspaceProjectionTransport(transport);
      requireWorkspaceMatch({ workspace_id: payload.workspace_id }, workspaceId);
      return { ...response, payload };
    }

    // Backward compatibility for older deployments and explicit NOT_BUILT /
    // NOT_CONFIGURED responses.
    const payload = asRecord(response.payload);
    if (Object.keys(payload).length) {
      requireWorkspaceMatch({ workspace_id: payload.workspace_id }, workspaceId);
    }
    return response;
  }, [workspaceId]);
  return useTrustIntelligenceRequest(workspaceId, "workspace-projection", request);
}

export function useTrustIntelligenceWorkspaceMarketContext(workspaceId: number) {
  const request = useCallback(async (): Promise<UnknownRecord> => {
    const response = asRecord(await api.getTrustIntelligenceWorkspaceMarketContext(workspaceId));
    requireWorkspaceMatch(response, workspaceId);
    return response;
  }, [workspaceId]);
  return useTrustIntelligenceRequest(workspaceId, "workspace-market-context", request);
}

export function useTrustIntelligenceSubdomain(workspaceId: number, slug: TrustIntelligenceSubdomainSlug, pageIndex = 0) {
  const request = useCallback(async () => {
    const pageSize = 100;
    const payload = normalizeSubdomain(await api.getTrustIntelligenceSubdomain(
      workspaceId,
      slug,
      slug === "revalidation" ? {
        eventOffset: Math.max(0, pageIndex) * pageSize,
        requestOffset: Math.max(0, pageIndex) * pageSize,
        pageSize,
      } : undefined,
    ));
    return requireWorkspaceMatch(payload, workspaceId);
  }, [workspaceId, slug, pageIndex]);
  return useTrustIntelligenceRequest(workspaceId, `subdomain:${slug}:${pageIndex}`, request);
}

function mergeWorkspaceAnalyticalPages(leftValue: unknown, rightValue: unknown): UnknownRecord {
  const mergeRecords = (left: unknown, right: unknown): UnknownRecord => {
    const result: UnknownRecord = { ...asRecord(left) };
    for (const [key, value] of Object.entries(asRecord(right))) {
      const previous = result[key];
      if (typeof value === "number" && Number.isFinite(value) && typeof previous === "number" && Number.isFinite(previous)) {
        result[key] = previous + value;
      } else if (Array.isArray(value) && Array.isArray(previous)) {
        const combined = [...previous, ...value];
        const seen = new Set<string>();
        result[key] = combined.filter((item) => {
          const record = asRecord(item);
          const evidenceIdentity = record.evidence_id ?? record.id;
          const hasCanonicalClaimVersion = record.claim_id != null && record.version_number != null;
          const identity = evidenceIdentity != null
            ? `E:${String(evidenceIdentity)}:${String(record.claim_id ?? "")}:${String(record.version_number ?? "")}`
            : hasCanonicalClaimVersion
              ? `C:${String(record.claim_id)}:${String(record.version_number)}`
              : Object.keys(record).length ? JSON.stringify(item) : String(item);
          if (seen.has(identity)) return false;
          seen.add(identity);
          return true;
        });
      } else if (value && typeof value === "object" && !Array.isArray(value) && previous && typeof previous === "object" && !Array.isArray(previous)) {
        result[key] = mergeRecords(previous, value);
      } else if (key.endsWith("_at") && typeof previous === "string" && typeof value === "string") {
        result[key] = previous >= value ? previous : value;
      } else {
        result[key] = value;
      }
    }
    return result;
  };
  const mergeTimeline = (left: unknown, right: unknown): UnknownRecord => {
    const a = asRecord(left);
    const b = asRecord(right);
    const merged: UnknownRecord = { ...a, ...b };
    const mergePillars = (leftRows: unknown, rightRows: unknown) => {
      const byPillar = new Map<string, UnknownRecord>();
      for (const raw of [...(Array.isArray(leftRows) ? leftRows : []), ...(Array.isArray(rightRows) ? rightRows : [])]) {
        const item = asRecord(raw);
        const key = String(item.pillar ?? "").toUpperCase();
        if (!key) continue;
        const prior = byPillar.get(key) ?? {};
        const priorPoints = Array.isArray(prior.points) ? prior.points : [];
        const incomingPoints = Array.isArray(item.points) ? item.points : [];
        const pointMap = new Map<string, UnknownRecord>();
        for (const rawPoint of [...priorPoints, ...incomingPoints]) {
          const point = asRecord(rawPoint);
          const evidenceIdentity = point.evidence_id ?? point.id ?? point.event_id;
          const hasClaimVersion = point.claim_id != null && point.version_number != null;
          const metricIdentity = point.key ?? point.metric_key ?? point.source_metric_key;
          const pointKey = evidenceIdentity != null
            ? `E:${String(evidenceIdentity)}`
            : hasClaimVersion
              ? `C:${String(point.claim_id)}:${String(point.version_number)}:${String(point.timestamp ?? point.reported_at ?? "")}:${String(point.owner ?? "")}:${String(metricIdentity ?? "")}`
              : JSON.stringify(point);
          pointMap.set(pointKey, point);
        }
        const points = Array.from(pointMap.values()).sort((x, y) => String(x.timestamp ?? x.reported_at ?? "").localeCompare(String(y.timestamp ?? y.reported_at ?? ""))).slice(-180);
        byPillar.set(key, { ...prior, ...item, observation_count: points.length, points });
      }
      return Array.from(byPillar.values()).sort((x, y) => String(x.pillar).localeCompare(String(y.pillar)));
    };
    if (Array.isArray(a.pillars) || Array.isArray(b.pillars)) merged.pillars = mergePillars(a.pillars, b.pillars);
    const leftIec = asRecord(a.iec_source_metric_timeline);
    const rightIec = asRecord(b.iec_source_metric_timeline);
    if (Object.keys(leftIec).length || Object.keys(rightIec).length) {
      merged.iec_source_metric_timeline = { ...leftIec, ...rightIec, pillars: mergePillars(leftIec.pillars, rightIec.pillars) };
    }
    return merged;
  };

  const left = asRecord(leftValue);
  const right = asRecord(rightValue);
  const merged = mergeRecords(left, right);
  const priorComplete = Object.keys(left).length === 0 || left.analytics_owners_population_complete !== false;
  merged.analytics_owners_population_complete = priorComplete && right.analytics_owners_population_complete !== false;
  // These are non-additive across page boundaries. Keep them explicitly
  // unreported rather than adding duplicate pillar counts or partial rates.
  merged.pillar_count = 11;
  merged.pillars_with_analytics = null;
  const coverage = asRecord(merged.computed_coverage);
  if (Object.keys(coverage).length) coverage.percentage = null;
  const iec = asRecord(merged.iec_source_metrics);
  if (Object.keys(iec).length) {
    const summary = asRecord(iec.summary);
    const items = Array.isArray(iec.items) ? iec.items : [];
    const orderedItems = items.map((item) => asRecord(item)).sort((a, b) => String(b.reported_at ?? b.generated_at ?? "").localeCompare(String(a.reported_at ?? a.generated_at ?? "")));
    iec.items = orderedItems.slice(0, 500);
    iec.items_returned = orderedItems.slice(0, 500).length;
    const totalItemsCandidate = Number(iec.items_total ?? summary.source_metric_records ?? items.length);
    const totalItems = Number.isFinite(totalItemsCandidate) ? totalItemsCandidate : orderedItems.length;
    iec.items_total = totalItems;
    iec.items_truncated = totalItems > orderedItems.slice(0, 500).length;
    const statuses = [String(asRecord(left.iec_source_metrics).status ?? ""), String(asRecord(right.iec_source_metrics).status ?? "")].map((value) => value.toUpperCase());
    iec.status = statuses.includes("PARTIAL") ? "PARTIAL" : statuses.includes("AVAILABLE") ? "AVAILABLE" : "NOT_YET_MATERIALIZED";
    merged.iec_source_metrics = iec;
  }
  merged.monitoring_timeline = mergeTimeline(left.monitoring_timeline, right.monitoring_timeline);
  return merged;
}

export function useTrustIntelligenceWorkspaceClaims(workspaceId: number) {
  type Cursor = { pillar: string; series_id: number };
  const [pillarIntelligence, setPillarIntelligence] = useState<UnknownRecord>({});
  const [monitoring, setMonitoring] = useState<UnknownRecord>({});
  const [analyticalIntelligence, setAnalyticalIntelligence] = useState<UnknownRecord>({});
  const [nextCursor, setNextCursor] = useState<Cursor | null>(null);
  const [pageSeriesCount, setPageSeriesCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [stateWorkspaceId, setStateWorkspaceId] = useState(workspaceId);
  const activeWorkspaceId = useRef(workspaceId);
  const requestInFlight = useRef(false);
  const workspaceMatches = Object.is(stateWorkspaceId, workspaceId);

  useEffect(() => {
    activeWorkspaceId.current = workspaceId;
    requestInFlight.current = false;
    setStateWorkspaceId(workspaceId);
    setPillarIntelligence({});
    setMonitoring({});
    setAnalyticalIntelligence({});
    setNextCursor(null);
    setPageSeriesCount(0);
    setLoading(false);
    setError(null);
    setLoaded(false);
    setHasMore(false);
  }, [workspaceId]);

  const fetchPage = useCallback(async (cursor?: Cursor) => {
    const requestWorkspaceId = workspaceId;
    if (!Object.is(activeWorkspaceId.current, requestWorkspaceId) || requestInFlight.current) return;
    if (!Number.isInteger(workspaceId) || workspaceId < 1) {
      if (Object.is(activeWorkspaceId.current, requestWorkspaceId)) setError("Invalid workspace identifier.");
      return;
    }
    requestInFlight.current = true;
    setLoading(true);
    setError(null);
    try {
      const response = asRecord(await api.getTrustIntelligenceWorkspaceClaimPage(workspaceId, {
        limit: 10,
        cursorPillar: cursor?.pillar,
        cursorSeriesId: cursor?.series_id,
      }));
      if (!Object.is(activeWorkspaceId.current, requestWorkspaceId)) return;
      const pageProfiles = asRecord(response.pillar_intelligence);
      setPillarIntelligence((current) => {
        const mergedProfiles: UnknownRecord = { ...current };
        const mergeRows = (left: unknown, right: unknown, keyOf: (row: UnknownRecord) => string) => {
          const rows = new Map<string, UnknownRecord>();
          for (const raw of [...(Array.isArray(left) ? left : []), ...(Array.isArray(right) ? right : [])]) {
            const row = asRecord(raw);
            const key = keyOf(row);
            if (key) rows.set(key, row);
          }
          return Array.from(rows.values());
        };
        const mergeCounts = (left: unknown, right: unknown): UnknownRecord => {
          const result: UnknownRecord = { ...asRecord(left) };
          for (const [key, value] of Object.entries(asRecord(right))) {
            const previous = result[key];
            if (typeof value === "number" && Number.isFinite(value) && typeof previous === "number" && Number.isFinite(previous)) {
              result[key] = previous + value;
            } else if (value && typeof value === "object" && !Array.isArray(value) && previous && typeof previous === "object" && !Array.isArray(previous)) {
              result[key] = mergeCounts(previous, value);
            } else if (key.endsWith("_at") && typeof previous === "string" && typeof value === "string") {
              result[key] = previous >= value ? previous : value;
            } else {
              result[key] = value;
            }
          }
          return result;
        };
        for (const [pillar, rawProfile] of Object.entries(pageProfiles)) {
          const previous = asRecord(current[pillar]);
          const incoming = asRecord(rawProfile);
          mergedProfiles[pillar] = {
            ...previous,
            ...incoming,
            claim_count: Number(previous.claim_count ?? 0) + Number(incoming.claim_count ?? 0),
            version_count: Number(previous.version_count ?? 0) + Number(incoming.version_count ?? 0),
            current_claim_count: Number(previous.current_claim_count ?? 0) + Number(incoming.current_claim_count ?? 0),
            page_claim_series_count: Number(previous.page_claim_series_count ?? 0) + Number(incoming.page_claim_series_count ?? 0),
            page_version_count: Number(previous.page_version_count ?? 0) + Number(incoming.page_version_count ?? 0),
            page_claim_count: Number(previous.page_claim_count ?? 0) + Number(incoming.page_claim_count ?? 0),
            analytics: mergeCounts(previous.analytics, incoming.analytics),
            state_distribution: mergeCounts(previous.state_distribution, incoming.state_distribution),
            verification_distribution: mergeCounts(previous.verification_distribution, incoming.verification_distribution),
            temporal: mergeCounts(previous.temporal, incoming.temporal),
            claims: mergeRows(previous.claims, incoming.claims, (row) => `${String(row.claim_id ?? "")}:${String(row.version_number ?? "")}`),
            claim_series: mergeRows(previous.claim_series, incoming.claim_series, (row) => String(row.series_id ?? "")),
          };
        }
        return mergedProfiles;
      });

      const page = asRecord(response.page);
      const incomingMonitoring = asRecord(response.workspace_claim_monitoring);
      const addedSeries = Number(page.count ?? response.count ?? 0);
      const addedVersions = Number(page.version_count_loaded ?? incomingMonitoring.page_version_count ?? 0);
      const addedClaims = Number(incomingMonitoring.page_claim_count ?? 0);
      const hasMoreAfterPage = response.has_more === true || page.has_more === true;
      setAnalyticalIntelligence((current) => mergeWorkspaceAnalyticalPages(current, response.analytical_intelligence));

      setMonitoring((current) => {
        const materialized = Number(current.page_materialized_claim_versions ?? 0) + Number(incomingMonitoring.page_materialized_claim_versions ?? 0);
        const unresolved = Number(current.page_unresolved_claim_versions ?? 0) + Number(incomingMonitoring.page_unresolved_claim_versions ?? 0);
        const revalidation = Number(current.page_revalidation_required_claim_versions ?? 0) + Number(incomingMonitoring.page_revalidation_required_claim_versions ?? 0);
        const priorLatest = String(current.page_latest_observed_at ?? "");
        const incomingLatest = String(incomingMonitoring.page_latest_observed_at ?? "");
        const latestObserved = priorLatest >= incomingLatest ? (priorLatest || null) : (incomingLatest || null);
        return {
          ...current,
          ...incomingMonitoring,
          page_series_count: Number(current.page_series_count ?? 0) + (Number.isFinite(addedSeries) ? addedSeries : 0),
          page_version_count: Number(current.page_version_count ?? 0) + (Number.isFinite(addedVersions) ? addedVersions : 0),
          page_claim_count: Number(current.page_claim_count ?? 0) + (Number.isFinite(addedClaims) ? addedClaims : 0),
          page_materialized_claim_versions: materialized,
          page_unresolved_claim_versions: unresolved,
          page_revalidation_required_claim_versions: revalidation,
          page_latest_observed_at: latestObserved,
          materialized_claim_versions: hasMoreAfterPage ? null : materialized,
          unresolved_claim_versions: hasMoreAfterPage ? null : unresolved,
          revalidation_required_claim_versions: hasMoreAfterPage ? null : revalidation,
          latest_observed_at: hasMoreAfterPage ? null : latestObserved,
          projection_population_status: hasMoreAfterPage ? "PARTIALLY_LOADED" : "COMPLETE",
        };
      });

      const cursorValue = asRecord(response.next_cursor ?? page.next_cursor);
      setNextCursor(
        response.has_more === true || page.has_more === true
          ? { pillar: String(cursorValue.pillar ?? ""), series_id: Number(cursorValue.series_id) }
          : null,
      );
      setHasMore(response.has_more === true || page.has_more === true);
      setPageSeriesCount((current) => current + (Number.isFinite(addedSeries) ? addedSeries : 0));
      setLoaded(true);
    } catch (cause) {
      if (Object.is(activeWorkspaceId.current, requestWorkspaceId)) setError(errorMessage(cause));
    } finally {
      if (Object.is(activeWorkspaceId.current, requestWorkspaceId)) {
        requestInFlight.current = false;
        setLoading(false);
      }
    }
  }, [workspaceId]);

  const loadFirstPage = useCallback(async () => {
    if (requestInFlight.current) return;
    activeWorkspaceId.current = workspaceId;
    setStateWorkspaceId(workspaceId);
    setPillarIntelligence({});
    setMonitoring({});
    setAnalyticalIntelligence({});
    setNextCursor(null);
    setPageSeriesCount(0);
    setHasMore(false);
    setLoaded(false);
    await fetchPage();
  }, [fetchPage, workspaceId]);

  const loadMore = useCallback(async () => {
    if (!nextCursor || !hasMore || loading || requestInFlight.current) return;
    await fetchPage(nextCursor);
  }, [fetchPage, hasMore, loading, nextCursor]);

  return {
    pillarIntelligence: workspaceMatches ? pillarIntelligence : {},
    monitoring: workspaceMatches ? monitoring : {},
    analyticalIntelligence: workspaceMatches ? analyticalIntelligence : {},
    loading: workspaceMatches && loading,
    error: workspaceMatches ? error : null,
    loaded: workspaceMatches && loaded,
    hasMore: workspaceMatches && hasMore,
    complete: workspaceMatches && loaded && !hasMore,
    pageSeriesCount: workspaceMatches ? pageSeriesCount : 0,
    loadFirstPage,
    loadMore,
  };
}
export function PageLoading({ label = "Loading governed institutional state…" }: { label?: string }) {
  return <div className="space-y-4"><div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">{Array.from({ length: 5 }).map((_, index) => <div key={index} className="h-24 animate-pulse rounded-2xl bg-slate-200/70" />)}</div><div className="h-72 animate-pulse rounded-2xl bg-slate-200/60" /><div className="text-xs text-slate-500">{label}</div></div>;
}

export function PageError({
  failure,
  onRetry,
  snapshotRetained = false,
}: {
  failure: TrustIntelligenceRequestFailure;
  onRetry?: () => void;
  snapshotRetained?: boolean;
}) {
  if (failure.kind === "access") {
    return <WorkspaceAccessNotice failure={failure.accessFailure} title="Trust Intelligence access is restricted" />;
  }
  if (failure.kind === "authorization") {
    return (
      <WorkspacePageStateBanner
        state={{ state: "authorization_restricted" }}
        context="The workspace service confirmed that this Trust Intelligence request is not permitted."
      />
    );
  }
  if (failure.kind === "plan") {
    return (
      <WorkspacePageStateBanner
        state={{ state: "plan_unavailable" }}
        context="This Trust Intelligence functionality is not available under the current workspace plan."
      />
    );
  }
  if (failure.kind === "service") {
    return (
      <WorkspacePageStateBanner
        state={{
          state: "service_unavailable",
          onRetry,
          nextStep: "Retry the request. If the service remains unavailable, contact your workspace administrator.",
        }}
        context={snapshotRetained
          ? "The last successfully retrieved state for this same workspace and view is retained below. It may be out of date."
          : "Trust Intelligence could not retrieve the requested information because of a temporary network or service problem."}
      />
    );
  }
  return (
    <section role="status" aria-live="polite" className="rounded-2xl border border-slate-200 bg-white px-5 py-4 text-slate-900 shadow-sm">
      <h2 className="text-sm font-semibold">Trust Intelligence request could not be completed</h2>
      <p className="mt-2 text-sm leading-6 text-slate-700">
        The requested workspace information could not be verified or classified. No new institutional state has been inferred.
      </p>
      <p className="mt-3 text-xs leading-5 text-slate-600">
        Retry the request. Contact your workspace administrator if the issue continues.
      </p>
      {onRetry ? (
        <button type="button" onClick={onRetry} className="mt-4 rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-50">
          Retry request
        </button>
      ) : null}
    </section>
  );
}

export function NoCanonicalState({ scope }: { scope: string }) {
  return <EmptyState title="Governed state is not yet established" description={`The ${scope} is available, but there is not yet enough governed state to establish the institutional synthesis. The interface preserves that uncertainty rather than inferring it in the browser.`} />;
}

export function unwrapSubdomainData(payload: SubdomainPayload | null): UnknownRecord {
  if (!payload) return {};
  const nested = asRecord(payload.subdomain);
  if (Object.keys(nested).length) return nested;
  const data = asRecord(payload.data);
  if (Object.keys(data).length) return data;
  return payload;
}
export function unwrapDomainSubdomains(payload: DomainPayload | null): UnknownRecord { return asRecord(payload?.subdomains); }
export function payloadWorkspace(payload: UnknownRecord): string { return stringValue(payload.workspace_id, "—"); }
