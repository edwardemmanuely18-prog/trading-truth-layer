"use client";
import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";
import { useEffect, useMemo } from "react";
import TrustIntelligenceGraphGallery from "./TrustIntelligenceGraphGallery";
import TrustIntelligencePillarIntelligence from "./TrustIntelligencePillarIntelligence";
import TrustIntelligenceWorkspaceClaimMonitoring from "./TrustIntelligenceWorkspaceClaimMonitoring";
import TrustIntelligenceAnalyticalOverview from "./TrustIntelligenceAnalyticalOverview";
import {
  DefinitionGrid,
  Field,
  KeyValueTable,
  Limitations,
  MetricCard,
  SectionCard,
  StateBadge,
  TagList,
} from "./TrustIntelligencePrimitives";
import {
  asRecord,
  isRecord,
  pick,
  recordArray,
  stringValue,
  summarizeCount,
  titleCase,
} from "./TrustIntelligenceUtils";
import {
  useTrustIntelligenceWorkspaceClaims,
  useTrustIntelligenceWorkspaceProjection,
  useTrustIntelligenceWorkspaceMarketContext,
  type DomainPayload,
} from "./TrustIntelligenceDataBoundary";
const LOWER_PILLARS = [
  "IDENTITY",
  "INFRASTRUCTURE",
  "FINANCIAL",
  "TRADING",
  "RISK",
  "GOVERNANCE",
  "DUE_DILIGENCE",
  "TRANSPARENCY",
  "INTEGRITY",
  "COMPLIANCE",
  "REPUTATION",
] as const;
function temporalMonitoringStatus(value: unknown): string {
  if (!isRecord(value)) return "Unavailable";
  const status = String(value.status ?? "").trim().toUpperCase();
  if (["UNAVAILABLE", "ERROR"].includes(status)) return "Unavailable";
  const distribution = asRecord(value.temporal_state_distribution);
  const hasStatePopulation = typeof distribution.population_count === "number";
  const hasRequests = typeof value.request_count === "number" || Array.isArray(value.requests);
  const hasEvents = typeof value.trigger_event_count === "number" || Array.isArray(value.trigger_events);
  if (hasStatePopulation && typeof distribution.population_count === "number" && distribution.population_count > 0) return "Workspace ledger available";
  if (hasRequests || hasEvents) return "Workspace ledger available · no state records";
  if (hasStatePopulation) return "No temporal states recorded";
  return "Not established";
}
function temporalRevalidationStatus(value: unknown): string {
  if (!isRecord(value)) return "Not established";
  const determination = asRecord(value.determination);
  const raw = String(determination.state ?? value.determination_state ?? "").trim().toUpperCase();
  if (["REQUIRED", "REVALIDATION_REQUIRED"].includes(raw) || determination.required === true || value.required === true) return "Required";
  if (["NOT_REQUIRED", "NO_MATERIAL_TRIGGER_OBSERVED"].includes(raw) || determination.required === false || value.required === false) return "Not required";
  if (raw === "REVIEW_RECOMMENDED") return "Review recommended";
  if (raw === "UNAVAILABLE" || value.status === "UNAVAILABLE") return "Unavailable";
  return "Not established";
}
function temporalOpenRequestCount(value: unknown): string | number {
  if (!isRecord(value)) return "Not supplied";
  if (typeof value.open_request_count === "number" && Number.isFinite(value.open_request_count)) return value.open_request_count;
  if (Array.isArray(value.requests)) return value.requests.filter((request) => isRecord(request) && String(request.status ?? "").toUpperCase() === "OPEN").length;
  return "Not supplied";
}
function temporalStateSummary(value: unknown): Array<[string, number]> {
  const distribution = asRecord(asRecord(value).temporal_state_distribution);
  return Object.entries(asRecord(distribution.state_distribution)).filter(([, count]) => Number(count) > 0).map(([state, count]) => [state, Number(count)] as [string, number]).sort((a,b) => b[1]-a[1]);
}
function temporalLatestEvent(value: unknown, formatTs: (value: unknown, fallback?: string) => string): string {
  if (!isRecord(value)) return "Not supplied";
  const events = Array.isArray(value.trigger_events) ? value.trigger_events.filter(isRecord) : [];
  const latest = [...events].sort((a, b) => {
    const aTime = Date.parse(String(a.effective_at ?? a.observed_at ?? ""));
    const bTime = Date.parse(String(b.effective_at ?? b.observed_at ?? ""));
    return (Number.isFinite(bTime) ? bTime : -Infinity) - (Number.isFinite(aTime) ? aTime : -Infinity);
  })[0];
  if (!latest) return "No formal events recorded";
  const label = titleCase(latest.event_type ?? latest.event_id, "Temporal event");
  const stamp = latest.effective_at ?? latest.observed_at;
  return stamp ? `${label} · ${formatTs(stamp, "Timestamp not supplied")}` : label;
}

type PillarRow = Record<string, unknown>;
function mappedPillarRows(value: unknown): PillarRow[] {
  if (!isRecord(value)) return [];
  const allowed = new Set<string>(LOWER_PILLARS);
  return Object.entries(value)
    .filter(([key, item]) => {
      return (
        allowed.has(key.toUpperCase()) &&
        isRecord(item)
      );
    })
    .map(([key, item]) => ({
      pillar: key,
      ...(item as PillarRow),
    }));
}
function resolveCrossPillarData(
  subdomains: Record<string, unknown>,
  data: DomainPayload,
): Record<string, unknown> {
  const publicCrossPillar = asRecord(
    subdomains["cross-pillar-state"],
  );
  const eliteAnalytics = asRecord(
    data.elite_analytics,
  );
  const eliteSubdomains = asRecord(
    eliteAnalytics.subdomains,
  );
  const eliteCrossPillar = asRecord(
    eliteSubdomains["TI-01"],
  );
  const trustIntelligence = asRecord(
    data.trust_intelligence,
  );
  const trustSubdomains = asRecord(
    trustIntelligence.subdomains,
  );
  const trustCrossPillar = asRecord(
    trustSubdomains["TI-01"],
  );
  const candidates: unknown[] = [
    publicCrossPillar.data,
    publicCrossPillar.subdomain,
    publicCrossPillar,
    eliteCrossPillar.data,
    eliteCrossPillar.subdomain,
    eliteCrossPillar,
    trustCrossPillar.data,
    trustCrossPillar.subdomain,
    trustCrossPillar,
    asRecord(data.canonical_state).cross_pillar,
    asRecord(data.canonical_state).cross_pillar_state,
    asRecord(data.state).cross_pillar,
    asRecord(data.state).cross_pillar_state,
  ];
  for (const candidate of candidates) {
    if (isRecord(candidate)) {
      const candidateRecord = candidate as Record<string, unknown>;
      if (
        candidateRecord.pillars !== undefined ||
        candidateRecord.pillar_states !== undefined ||
        candidateRecord.items !== undefined ||
        candidateRecord.complete !== undefined
      ) {
        return candidateRecord;
      }
    }
  }
  return {};
}
function resolvePillarRows(
  data: DomainPayload,
): PillarRow[] {
  const state = asRecord(data.state);
  const canonicalState = asRecord(data.canonical_state);
  const subdomains = asRecord(data.subdomains);
  const elite = asRecord(data.elite_analytics);
  const trustIntelligence = asRecord(
    data.trust_intelligence,
  );
  const publicCrossPillar = asRecord(
    subdomains["cross-pillar-state"],
  );
  const eliteSubdomains = asRecord(
    elite.subdomains,
  );
  const trustSubdomains = asRecord(
    trustIntelligence.subdomains,
  );
  const eliteCross = asRecord(
    eliteSubdomains["TI-01"],
  );
  const trustCross = asRecord(
    trustSubdomains["TI-01"],
  );
  const publicCrossData = asRecord(
    publicCrossPillar.data ??
      publicCrossPillar.subdomain ??
      publicCrossPillar,
  );
  const eliteCrossData = asRecord(
    eliteCross.data ??
      eliteCross.subdomain ??
      eliteCross,
  );
  const trustCrossData = asRecord(
    trustCross.data ??
      trustCross.subdomain ??
      trustCross,
  );
  const dedupeByPillar = (items: PillarRow[]): PillarRow[] => {
    const seen = new Set<string>();
    return items.filter((item) => {
      const key = String(pick(item, "pillar", "key", "name") ?? "").trim().toUpperCase();
      if (!key) return true;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  };
  const candidates: unknown[] = [
    publicCrossData.pillars,
    publicCrossData.pillar_states,
    publicCrossData.items,
    publicCrossPillar.pillars,
    publicCrossPillar.pillar_states,
    eliteCrossData.pillars,
    eliteCrossData.pillar_states,
    eliteCrossData.items,
    trustCrossData.pillars,
    trustCrossData.pillar_states,
    trustCrossData.items,
    canonicalState.pillars,
    canonicalState.pillar_states,
    state.pillars,
    state.pillar_states,
    elite.pillars,
    elite.pillar_states,
    trustIntelligence.pillars,
    trustIntelligence.pillar_states,
  ];
  for (const candidate of candidates) {
    const direct = recordArray(
      candidate,
      ["items", "pillar_states", "pillars"],
    );
    if (direct.length) {
      return dedupeByPillar(direct);
    }
    const mapped = mappedPillarRows(candidate);
    if (mapped.length) {
      return dedupeByPillar(mapped);
    }
  }
  return [];
}
function normalizeLimitations(
  value: unknown,
): string[] {
  if (Array.isArray(value)) {
    return value
      .map((item) => {
        if (typeof item === "string") {
          return item.trim();
        }
        if (isRecord(item)) {
          return stringValue(item, "");
        }
        return String(item ?? "").trim();
      })
      .filter(Boolean);
  }
  if (typeof value === "string") {
    const cleaned = value.trim();
    if (!cleaned) return [];
    return [cleaned];
  }
  if (isRecord(value)) {
    return Object.entries(value)
      .map(([key, item]) => {
        const rendered = stringValue(item, "");
        if (!rendered) return "";
        return `${titleCase(key)}: ${rendered}`;
      })
      .filter(Boolean);
  }
  return [];
}
function resolveSnapshotState(
  pillar: PillarRow,
): string {
  return titleCase(
    pick(
      pillar,
      "snapshot_state",
      "snapshot_status",
    ),
    "Not established",
  );
}
function resolvePillarPosture(
  pillar: PillarRow,
): unknown {
  return pick(
    pillar,
    "pillar_posture",
    "posture",
    "current_state",
    "state",
  );
}
function parseObservationTime(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) {
    return value < 10_000_000_000 ? value * 1000 : value;
  }
  if (typeof value !== "string" || !value.trim()) return null;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? null : parsed.getTime();
}
function resolveLastObservedAt(
  data: DomainPayload,
  workspaceClaimMonitoring: Record<string, unknown>,
): unknown {
  const temporal = asRecord(data.temporal_context);
  const candidates: unknown[] = [
    workspaceClaimMonitoring.last_observed_at,
    workspaceClaimMonitoring.latest_observed_at,
    workspaceClaimMonitoring.latest_observation_at,
    workspaceClaimMonitoring.last_observed,
    workspaceClaimMonitoring.observed_at,
    temporal.last_observed_at,
    temporal.latest_observed_at,
    temporal.latest_observation_at,
    temporal.observed_at,
  ];
  for (const candidate of candidates) {
    if (candidate !== null && candidate !== undefined && candidate !== "") {
      return candidate;
    }
  }
  const nestedCollections = [
    workspaceClaimMonitoring.series,
    workspaceClaimMonitoring.claim_series,
    workspaceClaimMonitoring.observations,
    workspaceClaimMonitoring.events,
    workspaceClaimMonitoring.items,
  ];
  let latest: { raw: unknown; time: number } | null = null;
  for (const collection of nestedCollections) {
    if (!Array.isArray(collection)) continue;
    for (const entry of collection) {
      if (!isRecord(entry)) continue;
      const directCandidates: unknown[] = [
        entry.last_observed_at,
        entry.latest_observed_at,
        entry.latest_observation_at,
        entry.observed_at,
        entry.timestamp,
        entry.recorded_at,
        entry.last_recorded_at,
        entry.latest_recorded_at,
      ];
      for (const candidate of directCandidates) {
        const time = parseObservationTime(candidate);
        if (time === null) continue;
        if (!latest || time > latest.time) {
          latest = { raw: candidate, time };
        }
      }
      const points = entry.points;
      if (Array.isArray(points)) {
        for (const point of points) {
          if (!isRecord(point)) continue;
          const pointCandidates: unknown[] = [
            point.observed_at,
            point.timestamp,
            point.recorded_at,
            point.last_observed_at,
          ];
          for (const candidate of pointCandidates) {
            const time = parseObservationTime(candidate);
            if (time === null) continue;
            if (!latest || time > latest.time) {
              latest = { raw: candidate, time };
            }
          }
        }
      }
    }
  }
  return latest?.raw ?? null;
}
export default function TrustIntelligenceOverview({
  data,
}: {
  data: DomainPayload;
}) {
  const presentation = useTIWorkspacePresentation();
  const workspaceId = Number(data.workspace_id);
  const workspaceProjection = useTrustIntelligenceWorkspaceProjection(workspaceId);
  const workspaceMarketContextQuery = useTrustIntelligenceWorkspaceMarketContext(workspaceId);
  const projectionResponse = asRecord(workspaceProjection.data);
  const projectionPayload = asRecord(projectionResponse.payload);
  const projectionMetadata = asRecord(projectionResponse.metadata);
  const projectionStatus = String(projectionResponse.projection_status ?? "NOT_BUILT").toUpperCase();
  const projectionAvailable =
    ["CURRENT", "STALE", "REFRESHING"].includes(projectionStatus) &&
    Number(projectionPayload.workspace_id) === workspaceId &&
    projectionPayload.projection_population_complete === true;
  const projectionRequestFailed = Boolean(workspaceProjection.error);
  // The canonical history fallback is a deliberate compatibility mode only
  // when the projection API successfully reports that no generation exists.
  // Do not fan out page reads after a 5xx, network, access or integrity failure.
  const projectionFallbackAllowed =
    !workspaceProjection.loading &&
    !projectionRequestFailed &&
    ["NOT_BUILT", "NOT_CONFIGURED"].includes(projectionStatus);
  const overviewSource = useMemo<DomainPayload>(() => {
    if (!projectionAvailable) return data;
    const canonicalPillars = asRecord(data.pillar_intelligence);
    const projectedPillars = asRecord(projectionPayload.pillar_intelligence);
    const mergedPillars: Record<string, unknown> = { ...projectedPillars };
    for (const [pillar, canonicalProfile] of Object.entries(canonicalPillars)) {
      if (!isRecord(canonicalProfile)) continue;
      const projectedProfile = asRecord(mergedPillars[pillar]);
      mergedPillars[pillar] = {
        ...projectedProfile,
        canonical_ti: asRecord(canonicalProfile).canonical_ti ?? canonicalProfile,
      };
    }
    return {
      ...data,
      ...projectionPayload,
      pillar_intelligence: mergedPillars,
      graphs: {
        ...asRecord(data.graphs),
        ...asRecord(projectionPayload.graphs),
      },
      workspace_projection: {
        projection_status: projectionStatus,
        metadata: projectionMetadata,
      },
    };
  }, [data, projectionAvailable, projectionPayload, projectionStatus, projectionMetadata]);
  const workspaceHistory = useTrustIntelligenceWorkspaceClaims(workspaceId);
  const loadFirstWorkspaceHistoryPage = workspaceHistory.loadFirstPage;
  const inlineMonitoring = asRecord(overviewSource.workspace_claim_monitoring);
  const inlineHistoryComplete =
    projectionAvailable ||
    inlineMonitoring.projection_population_complete === true ||
    String(inlineMonitoring.projection_population_status ?? "").toUpperCase() === "COMPLETE";
  useEffect(() => {
    if (projectionFallbackAllowed && !inlineHistoryComplete) void loadFirstWorkspaceHistoryPage();
  }, [projectionFallbackAllowed, inlineHistoryComplete, loadFirstWorkspaceHistoryPage]);

  // Fallback only: until a complete durable projection is available, retain
  // the existing bounded keyset history path without changing its semantics.
  useEffect(() => {
    if (
      projectionFallbackAllowed &&
      !inlineHistoryComplete &&
      workspaceHistory.loaded &&
      workspaceHistory.hasMore &&
      !workspaceHistory.loading &&
      !workspaceHistory.error
    ) {
      void workspaceHistory.loadMore();
    }
  }, [
    projectionFallbackAllowed,
    inlineHistoryComplete,
    workspaceHistory.loaded,
    workspaceHistory.hasMore,
    workspaceHistory.loading,
    workspaceHistory.error,
    workspaceHistory.loadMore,
  ]);

  const workspaceHistoryLoaded = inlineHistoryComplete || workspaceHistory.loaded;
  const workspaceHistoryHasMore = inlineHistoryComplete ? false : workspaceHistory.hasMore;
  const workspacePagesComplete = inlineHistoryComplete || workspaceHistory.complete;
  const loadedSeriesCount = inlineHistoryComplete
    ? Number(inlineMonitoring.claim_series_count ?? 0)
    : workspaceHistory.pageSeriesCount;
  const pageMonitoring = asRecord(workspaceHistory.monitoring);
  const workspaceClaimMonitoring = useMemo(() => {
    if (inlineHistoryComplete) return inlineMonitoring;
    if (!workspaceHistory.loaded) return inlineMonitoring;
    const totalSeries = Number(pageMonitoring.claim_series_count ?? 0);
    const pageSeries = Number(pageMonitoring.page_series_count ?? workspaceHistory.pageSeriesCount);
    return {
      ...inlineMonitoring,
      ...pageMonitoring,
      workspace_id: workspaceId,
      owner: "CLAIM_OPERATIONS",
      population_scope: "WORKSPACE_CANONICAL_CLAIM_POPULATION",
      status: "AVAILABLE",
      read_mode: "KEYSET_PAGINATED_CANONICAL_CLAIM_SERIES",
      projection_population_status: workspacePagesComplete ? "COMPLETE" : "PARTIALLY_LOADED",
      projection_population_complete: workspacePagesComplete,
      claim_series_count: totalSeries,
      page_series_count: pageSeries,
      pillar_intelligence: workspaceHistory.pillarIntelligence,
    };
  }, [
    inlineHistoryComplete,
    inlineMonitoring,
    pageMonitoring,
    workspacePagesComplete,
    workspaceHistory.loaded,
    workspaceHistory.pageSeriesCount,
    workspaceHistory.pillarIntelligence,
    workspaceId,
  ]);
  const populationWorkspaceId = Number(workspaceClaimMonitoring.workspace_id);
  const workspaceHistoryComplete =
    workspacePagesComplete &&
    Number.isInteger(workspaceId) &&
    workspaceId > 0 &&
    populationWorkspaceId === workspaceId &&
    workspaceClaimMonitoring.owner === "CLAIM_OPERATIONS" &&
    workspaceClaimMonitoring.population_scope === "WORKSPACE_CANONICAL_CLAIM_POPULATION";
  const overviewData = useMemo<DomainPayload>(() => {
    if (inlineHistoryComplete) return overviewSource;
    if (!workspaceHistory.loaded) return overviewSource;
    return {
      ...overviewSource,
      pillar_intelligence: workspaceHistory.pillarIntelligence,
      workspace_claim_monitoring: workspaceClaimMonitoring,
      analytical_intelligence: workspaceHistory.analyticalIntelligence,
    };
  }, [
    overviewSource,
    inlineHistoryComplete,
    workspaceClaimMonitoring,
    workspaceHistory.analyticalIntelligence,
    workspaceHistory.loaded,
    workspaceHistory.pillarIntelligence,
  ]);
  const workspaceProjectionState = asRecord(overviewData.workspace_projection);
  const workspaceProjectionMeta = asRecord(workspaceProjectionState.metadata);
  const workspaceProjectionFreshness = projectionRequestFailed
    ? "UNAVAILABLE"
    : String(
        workspaceProjectionState.projection_status ?? "NOT_CONFIGURED",
      ).toUpperCase();
  const marketContextResponse = asRecord(workspaceMarketContextQuery.data);
  const marketContextSummary = asRecord(marketContextResponse.market_context);
  const marketContextStatuses = asRecord(marketContextSummary.status_counts);
  const marketContextStatus = String(
    marketContextSummary.status ??
      (workspaceMarketContextQuery.loading
        ? "CHECKING_ACCESS"
        : workspaceMarketContextQuery.error?.kind === "authorization" ||
            workspaceMarketContextQuery.error?.kind === "access"
          ? "ACCESS_NOT_GRANTED"
          : workspaceMarketContextQuery.error?.kind === "plan"
            ? "FEATURE_NOT_AVAILABLE"
            : workspaceMarketContextQuery.error?.kind === "service"
              ? "TEMPORARILY_UNAVAILABLE"
              : "NOT_MATERIALIZED"),
  ).toUpperCase();
  const state = asRecord(overviewData.state);
  const canonicalState = asRecord(overviewData.canonical_state);
  const subdomains = asRecord(overviewData.subdomains);
  const provenance = asRecord(overviewData.provenance);
  const metadata = asRecord(overviewData.metadata);
  const trustIntelligence = asRecord(overviewData.trust_intelligence);
  const eliteAnalytics = asRecord(overviewData.elite_analytics);
  const nestedEliteGraphs = asRecord(trustIntelligence.elite_analytics);
  const graphs = {
    ...asRecord(overviewData.graphs),
    // Compatibility fallback only: these are already-canonical graph outputs.
    ...nestedEliteGraphs,
    ...eliteAnalytics,
  };
  const workspaceTemporalMonitoring = asRecord(overviewData.workspace_temporal_monitoring);

  // The API carries the complete workspace pillar population once. The graph
  // timeline consumes that same population through this local wrapper rather
  // than requiring a second copy in workspace_claim_monitoring.
  const workspaceClaimMonitoringForGraphs = useMemo(() => {
    if (!inlineHistoryComplete && !workspaceHistory.loaded) return {};
    const pillarIntelligence = asRecord(overviewData.pillar_intelligence);
    if (!Object.keys(pillarIntelligence).length) return {};
    return {
      ...workspaceClaimMonitoring,
      pillar_intelligence: pillarIntelligence,
      projection_population_complete: workspaceHistoryComplete,
      projection_population_status: workspaceHistoryComplete ? "COMPLETE" : "PARTIALLY_LOADED",
      page_series_count: loadedSeriesCount,
    };
  }, [
    inlineHistoryComplete,
    workspaceHistory.loaded,
    workspaceHistoryComplete,
    workspaceClaimMonitoring,
    overviewData.pillar_intelligence,
    loadedSeriesCount,
  ]);
  const crossPillarData = resolveCrossPillarData(
    subdomains,
    overviewData,
  );
  const pillars = resolvePillarRows(overviewData);
  const readiness = asRecord(
    state.readiness ??
      canonicalState.readiness,
  );
  const coverage = asRecord(
    canonicalState.coverage ??
      state.coverage,
  );
  const dependencyHealth = asRecord(
    canonicalState.dependency_health ??
      state.dependency_health,
  );
  const confidence = asRecord(
    canonicalState.confidence_dimensions ??
      state.confidence_dimensions,
  );
  const reliance = asRecord(
    metadata.reliance_boundary,
  );
  const limitations = normalizeLimitations(
    overviewData.limitations,
  );
  const analyticalIntelligence = asRecord(
    overviewData.analytical_intelligence ??
      eliteAnalytics.analytical_intelligence ??
      asRecord(overviewData.trust_intelligence).analytical_intelligence,
  );
  const pillarCounts = useMemo(() => {
    const represented = new Set(
      pillars
        .map((pillar) =>
          String(
            pick(
              pillar,
              "pillar",
              "key",
              "name",
            ) ?? "",
          ).toUpperCase(),
        )
        .filter(Boolean),
    );
    return {
      represented: represented.size,
      missing: LOWER_PILLARS.filter(
        (pillar) =>
          !represented.has(pillar),
      ).length,
    };
  }, [pillars]);
  const crossPillarComplete =
    crossPillarData.complete === true ||
    crossPillarData.cross_pillar_complete === true ||
    (
      pillarCounts.represented === LOWER_PILLARS.length &&
      pillarCounts.missing === 0
    );
  return (
    <div className="space-y-5">
      <nav aria-label="Overview sections" className="flex flex-wrap gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 shadow-[0_8px_22px_-18px_rgba(15,23,42,0.35)]">
        {[
          ["overview-posture", "Posture"],
          ["overview-analytical", "Analytical coverage"],
          ["overview-monitoring", "Monitoring"],
          ["overview-claims", "Claims & pillars"],
          ["overview-context", "Governance & provenance"],
        ].map(([id, label]) => (
          <a key={id} href={`#${id}`} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-[9px] font-semibold text-slate-600 transition-colors hover:border-cyan-200 hover:bg-cyan-50 hover:text-cyan-800">
            {label}
          </a>
        ))}
      </nav>
      <section id="overview-posture" className="scroll-mt-24">
      <SectionCard
        title="Current institutional posture"
        description="The governed state received from the institutional synthesis layer. Confidence, readiness, stability and trend remain separate dimensions."
      >
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
          <MetricCard
            label="Current state"
            value={pick(
              state,
              "current",
              "current_state",
            )}
            accent="blue"
            detail="Present governed posture"
          />
          <MetricCard
            label="Confidence"
            value={state.confidence}
            accent="teal"
            detail="Strength of the current basis"
          />
          <MetricCard
            label="Readiness"
            value={pick(
              state,
              "readiness",
            ) ?? readiness.state}
            accent="teal"
            detail="Present institutional reliance condition"
          />
          <MetricCard
            label="Stability"
            value={state.stability}
            accent="slate"
            detail="Persistence of the current state"
          />
          <MetricCard
            label="Trend"
            value={state.trend}
            accent="amber"
            detail="Directional context supported by history"
          />
        </div>
        <div className="mt-4 grid gap-3 xl:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-700">Workspace projection</div>
              <span className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[10px] font-semibold text-slate-700">{titleCase(workspaceProjectionFreshness)}</span>
            </div>
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              <Field label="Published generation" value={workspaceProjectionMeta.generation ?? "Not built"} />
              <Field label="Last prepared at" value={workspaceProjectionMeta.built_at ?? "Not available"} />
            </div>
            <p className="mt-2 text-[10px] leading-4 text-slate-500">
              The Overview uses the last complete workspace generation. A stale or refreshing generation remains readable while a newer one is prepared; canonical claim records are not changed.
            </p>
            {projectionRequestFailed ? (
              <p className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-2.5 py-2 text-[10px] leading-4 text-amber-900" role="status">
                The prepared projection could not be read. Canonical history fallback is paused to avoid overloading the API.
              </p>
            ) : null}
          </div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-700">Market Context availability</div>
              <span className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[10px] font-semibold text-slate-700">{titleCase(marketContextStatus)}</span>
            </div>
            {marketContextResponse.market_context && Object.keys(marketContextSummary).length ? (
              <>
                <div className="mt-2 grid gap-2 sm:grid-cols-3">
                  <Field label="Claim versions with snapshots" value={marketContextSummary.claim_version_count_with_snapshot ?? 0} />
                  <Field label="Available/partial snapshots" value={marketContextSummary.available_snapshot_count ?? 0} />
                  <Field label="Observation references" value={marketContextSummary.observation_reference_count ?? 0} />
                </div>
                {Object.keys(marketContextStatuses).length ? (
                  <p className="mt-2 text-[10px] text-slate-500">
                    Snapshot statuses: {Object.entries(marketContextStatuses).map(([status, count]) => `${titleCase(status)} ${Number(count).toLocaleString("en-US")}`).join(" · ")}
                  </p>
                ) : null}
                <p className="mt-2 text-[10px] leading-4 text-slate-500">Owned by Market Environment. Context does not verify claims, establish causality, or alter canonical posture, confidence, trend or revalidation rules.</p>
              </>
            ) : (
              <p className="mt-2 text-[10px] leading-4 text-slate-500">
                {workspaceMarketContextQuery.loading
                  ? "Checking Market Environment and Claim Operations access…"
                  : workspaceMarketContextQuery.error?.kind === "authorization" || workspaceMarketContextQuery.error?.kind === "access"
                    ? "Market Context details are restricted by the current workspace access grants."
                    : workspaceMarketContextQuery.error?.kind === "plan"
                      ? "Market Context is not included in the active workspace feature grant."
                      : workspaceMarketContextQuery.error?.kind === "service"
                        ? "Market Context metadata is temporarily unavailable. The canonical Trust Intelligence projection is unaffected."
                        : "No Market Context snapshot population has been materialized for this workspace."}
              </p>
            )}
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
              <p className="text-[10px] leading-4 text-slate-500">Observation details, publication vintages and point-in-time eligibility remain owned by Market Environment.</p>
              <a href={`/workspace/${workspaceId}/market-environment/claim-context`} className="shrink-0 text-[10px] font-semibold text-cyan-800 underline underline-offset-2">Open Claim Context</a>
            </div>
          </div>
        </div>
        <details className="mt-4 rounded-xl border border-slate-200 bg-white">
          <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-3 [&::-webkit-details-marker]:hidden">
            <div><div className="text-[12px] font-semibold text-slate-900">Institutional determination reference</div><div className="mt-0.5 text-[11px] text-slate-600">Explore the canonical classifications and the meaning of each available position.</div></div>
            <span className="rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] font-semibold text-slate-600">Expand</span>
          </summary>
          <div className="grid gap-3 border-t border-slate-100 bg-slate-50/60 p-3 md:grid-cols-2 xl:grid-cols-3">
            {[
              { title: "Institutional posture", current: String(pick(state, "current", "current_state") ?? "NOT_ESTABLISHED").toUpperCase(), items: [["INSUFFICIENT", "Required basis is insufficient or blocked."], ["LIMITED", "An explicit limitation constrains institutional reliance."], ["DEVELOPING", "No higher-priority block is present, but one or more pillars remain developing."], ["ESTABLISHED", "All required lower-pillar states meet the canonical established condition."], ["SUPPORTED", "Required lower-pillar snapshots are current and no higher-priority limiting condition was observed, but the full Established-state condition is not met."]] },
              { title: "Confidence", current: String(state.confidence ?? "NOT_ESTABLISHED").toUpperCase(), items: [["LIMITED", "The canonical confidence branch has material unmet criteria."], ["MODERATE", "No pillar is Insufficient; all required dependencies are selected; at least ten of eleven snapshots are current; and verification is available for at least ten pillars."], ["HIGH", "All eleven pillar postures are Established, all eleven have a supplied verification state or band, and all eleven snapshots are Current."]] },
              { title: "Readiness", current: String(pick(state, "readiness") ?? readiness.state ?? "NOT_ESTABLISHED").toUpperCase(), items: [["NOT_READY", "Blocking dependency or insufficient pillar condition is present."], ["CONDITIONAL", "No blocking condition exists, but a Limited or Developing posture or another stated limitation constrains reliance."], ["READY", "There are no blocking snapshot or insufficient verification conditions, and no stale or Limited lower-pillar condition remains."]] },
              { title: "Stability", current: String(state.stability ?? "NOT_ESTABLISHED").toUpperCase(), items: [["NO_PRIOR_GOVERNED_TRUST_STATE", "No prior governed state is available for comparison."], ["NOT_ESTABLISHED", "A comparable chronological basis is not established."], ["STABLE", "Comparable prior and current governed states are equal."], ["STATE_CHANGED", "Comparable, chronologically ordered governed states differ; direction is not implied."]] },
              { title: "Trend", current: String(state.trend ?? "NOT_ESTABLISHED").toUpperCase(), items: [["INSUFFICIENT_HISTORY", "There is no adequate prior history for comparison."], ["NOT_ESTABLISHED", "A comparable basis or governed directional determination is unavailable."], ["STABLE", "Comparable categorical state remains unchanged."]] },
            ].map((dimension) => <div key={dimension.title} className="rounded-lg border border-slate-200 bg-white p-3">
              <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-600">{dimension.title}</div>
              <div className="mt-1 text-[10px] text-slate-500">Current: <strong className="text-slate-900">{titleCase(dimension.current)}</strong></div>
              <div className="mt-2 space-y-2">{dimension.items.map(([status, definition]) => <div key={status} className={`rounded-md border px-2.5 py-2 ${dimension.current === status ? "border-cyan-300 bg-cyan-50" : "border-slate-100 bg-slate-50"}`}><div className="flex items-center justify-between gap-2"><span className="text-[11px] font-semibold text-slate-900">{titleCase(status)}</span>{dimension.current === status ? <span className="text-[9px] font-semibold uppercase tracking-wide text-cyan-800">Current</span> : null}</div><p className="mt-0.5 text-[11px] leading-4 text-slate-600">{definition}</p></div>)}</div>
            </div>)}
            <div className="rounded-lg border border-blue-100 bg-blue-50/70 p-3 md:col-span-2 xl:col-span-3"><div className="text-[11px] font-semibold text-blue-950">Classification boundary</div><p className="mt-1 text-[11px] leading-5 text-blue-900">TVS verification bands such as Trusted are separate from institutional posture. Unavailable, Not Reported and Not Established are information or determination states; they are not additional posture grades. No universal numeric score or browser-side ranking is applied.</p></div>
          </div>
        </details>
        <div className="mt-4 grid gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3 sm:grid-cols-2 xl:grid-cols-4">
          <Field label="Canonical snapshot" value={pick(provenance, "snapshot_id") ?? pick(overviewData.metadata, "snapshot_id") ?? pick(data, "snapshot_id")} />
          <Field label="Projection version" value={pick(provenance, "projection_version") ?? pick(overviewData.metadata, "projection_version")} />
          <Field label="Projection generated at" value={pick(provenance, "generated_at") ?? pick(overviewData.metadata, "generated_at")} />
          <Field label="Methodology version" value={pick(provenance, "methodology_version") ?? pick(overviewData.metadata, "methodology_version")} />
        </div>
      </SectionCard>
      </section>
      <section id="overview-analytical" className="scroll-mt-24 space-y-3">
        {!workspaceHistoryComplete && workspaceHistory.loaded ? (
          <div className="rounded-xl border border-cyan-100 bg-cyan-50/70 px-4 py-2.5 text-xs text-cyan-950" role="status" aria-live="polite">
            Workspace analytical charts are updating automatically · showing {loadedSeriesCount.toLocaleString("en-US")} of {Number(workspaceClaimMonitoring.claim_series_count ?? 0).toLocaleString("en-US")} canonical claim series.
          </div>
        ) : null}
        {workspaceHistory.loaded && Object.keys(analyticalIntelligence).length > 0 ? (
          <TrustIntelligenceAnalyticalOverview analytical={analyticalIntelligence} data={overviewData} />
        ) : workspaceHistoryComplete && Object.keys(analyticalIntelligence).length > 0 ? (
          <TrustIntelligenceAnalyticalOverview analytical={analyticalIntelligence} data={overviewData} />
        ) : (
          <SectionCard
            title="Workspace analytical intelligence"
            description="Workspace analytical and verification coverage is loading automatically from bounded canonical history reads."
          >
            <div className="flex items-center gap-2 text-xs leading-5 text-slate-600" role="status" aria-live="polite">
              <span className="inline-block h-2 w-2 animate-pulse rounded-full bg-cyan-600" />
              {projectionRequestFailed
                ? "The prepared workspace projection could not be read. Automatic history fallback is paused to protect the API while the service recovers."
                : workspaceHistory.error
                  ? stringValue(workspaceHistory.error, "Workspace analytical history is temporarily unavailable. Refresh the page to retry.")
                  : `Preparing workspace analytical coverage · ${loadedSeriesCount.toLocaleString("en-US")} of ${Number(workspaceClaimMonitoring.claim_series_count ?? 0).toLocaleString("en-US")} claim series loaded.`}
            </div>
          </SectionCard>
        )}
      </section>
      <section id="overview-monitoring" className="scroll-mt-24 space-y-5">
      <TrustIntelligenceGraphGallery
        graphs={graphs}
        workspaceClaimMonitoring={workspaceClaimMonitoringForGraphs}
        analytical={workspaceHistoryLoaded && Object.keys(asRecord(analyticalIntelligence)).length > 0 ? analyticalIntelligence : undefined}
        data={overviewData}
        overviewMode
        title="Institutional monitoring"
      />
      <SectionCard
        title="Continuous trust monitoring"
        description="The latest canonical monitoring projection supplied by Temporal Trust. This is a projection status, not a promise of continuous real-time recalculation; source observation and projection refresh times are distinct."
      >
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
          <MetricCard
            label="Monitoring projection"
            value={temporalMonitoringStatus(workspaceTemporalMonitoring)}
            accent="slate"
            detail="Workspace Temporal Trust ledger availability; does not imply live recalculation"
          />
          <MetricCard
            label="Claim state records"
            value={asRecord(workspaceTemporalMonitoring.temporal_state_distribution).population_count ?? "Not supplied"}
            accent="blue"
            detail="Persisted claim/version temporal states in the workspace ledger"
          />
          <MetricCard
            label="Open requests"
            value={temporalOpenRequestCount(workspaceTemporalMonitoring)}
            accent="teal"
            detail="Targeted revalidation requests; see the request register for per-claim lineage"
          />
          <MetricCard
            label="Material events"
            value={typeof workspaceTemporalMonitoring.material_event_count === "number" ? workspaceTemporalMonitoring.material_event_count : "Not supplied"}
            accent="amber"
            detail="Formal material events supplied by Temporal Trust"
          />
          <MetricCard
            label="Revalidation determination"
            value={temporalRevalidationStatus(workspaceTemporalMonitoring)}
            accent={
              ["Required", "Review recommended"].includes(temporalRevalidationStatus(workspaceTemporalMonitoring))
                ? "amber"
                : temporalRevalidationStatus(workspaceTemporalMonitoring) === "Not required"
                  ? "teal"
                  : "slate"
            }
            detail="Formal status supplied by Temporal Trust; unknown is not converted to Not required"
          />
        </div>
        <div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          <Field
            label="Last Temporal Trust state update"
            value={asRecord(workspaceTemporalMonitoring.temporal_state_distribution).latest_state_updated_at}
          />
          <Field
            label="Latest formal event"
            value={temporalLatestEvent(workspaceTemporalMonitoring, presentation.formatTimestamp)}
          />
          <Field
            label="Projection refreshed at"
            value={pick(provenance, "generated_at") ?? pick(metadata, "generated_at")}
          />
          <Field
            label="Affected pillars"
            value={pick(
              workspaceTemporalMonitoring,
              "affected_pillars",
            )}
          />
        </div>
        {workspaceTemporalMonitoring.requests_may_be_truncated === true || workspaceTemporalMonitoring.events_may_be_truncated === true ? <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900">The workspace Temporal Trust event or request register reached its bounded read limit. Counts refer to the returned projection; inspect the Temporal Trust domain for the complete ledger.</div> : null}
        <div className="mt-4 grid gap-3 md:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3"><div className="text-[11px] font-semibold uppercase tracking-wide text-slate-700">Workspace claim temporal states</div><div className="mt-2 flex flex-wrap gap-2">{temporalStateSummary(workspaceTemporalMonitoring).length ? temporalStateSummary(workspaceTemporalMonitoring).map(([status, count]) => <span key={status} className="rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-medium text-slate-700">{titleCase(status)} · {count}</span>) : <span className="text-[11px] text-slate-500">No temporal-state population is currently recorded in the workspace ledger.</span>}</div><div className="mt-2 text-[10px] text-slate-500">Source: {stringValue(asRecord(workspaceTemporalMonitoring.temporal_state_distribution).source, "Temporal Trust canonical ledger")}</div></div>
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3"><div className="text-[11px] font-semibold uppercase tracking-wide text-slate-700">Revalidation request statuses</div><div className="mt-2 flex flex-wrap gap-2">{Object.entries(asRecord(workspaceTemporalMonitoring.request_status_counts)).length ? Object.entries(asRecord(workspaceTemporalMonitoring.request_status_counts)).map(([status, count]) => <span key={status} className="rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-medium text-slate-700">{titleCase(status)} · {Number(count).toLocaleString("en-US")}</span>) : typeof workspaceTemporalMonitoring.request_count === "number" ? <span className="text-[11px] text-slate-600">No revalidation requests recorded in this workspace.</span> : <span className="text-[11px] text-slate-500">Request register not supplied or unavailable.</span>}</div></div>
        </div>
      </SectionCard>
      </section>
      <section id="overview-claims" className="scroll-mt-24 space-y-5">
      {/* Exhaustive claim, series and version populations are presented once in Workspace claim monitoring hierarchy below. */}
      <div className="grid gap-5 xl:grid-cols-[1.45fr_0.85fr]">
        <SectionCard
          title="Canonical Institutional Trust state"
          description="The institutional posture above is anchored to the canonical Institutional Trust claim, while workspace monitoring provides the underlying claim-population context."
        >
          <DefinitionGrid
            entries={[
              {
                label: "State identity",
                value: pick(
                  state,
                  "state_id",
                  "id",
                ),
                emphasize: true,
              },
              {
                label: "Historical relationship",
                value: pick(
                  state,
                  "historical",
                  "historical_state",
                ),
              },
              {
                label: "State basis",
                value: pick(
                  canonicalState,
                  "basis",
                  "state_basis",
                ),
              },
              {
                label: "Latest governed observation",
                value: resolveLastObservedAt(
                  data,
                  workspaceClaimMonitoring,
                ),
              },
              {
                label: "Claim",
                value: overviewData.claim_id,
              },
              {
                label: "Version",
                value: overviewData.version_number,
              },
            ]}
          />
        </SectionCard>
        <SectionCard
          title="Institutional reliance"
          description="What this domain supports and what it deliberately does not decide."
        >
          <div className="space-y-3">
            <Field
              label="Institutional use"
              value={
                reliance.institutional_use === false
                  ? "Not supported"
                  : "Supported"
              }
              emphasize
            />
            <Field
              label="Investment recommendation"
              value={
                reliance.investment_recommendation ===
                false
                  ? "Not provided"
                  : reliance.investment_recommendation
              }
            />
            <Field
              label="Universal numeric trust score"
              value={
                reliance.universal_numeric_trust_score ===
                false
                  ? "Not used"
                  : reliance.universal_numeric_trust_score
              }
            />
            <div className="rounded-xl border border-blue-100 bg-blue-50/60 px-3.5 py-3 text-xs leading-5 text-blue-950">
              This surface explains governed institutional
              state. It does not make an investment
              recommendation.
            </div>
          </div>
        </SectionCard>
      </div>
      <SectionCard
        title="Lower-pillar coverage"
        description="Canonical posture is the institutional classification received for each pillar. Projection availability describes whether its read-model snapshot is current, stale, missing or unresolved; it is not a second trust rating or a verification band."
      >
        <div className="mb-4 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          <MetricCard
            label="Required pillars"
            value={LOWER_PILLARS.length}
          />
          <MetricCard
            label="Represented"
            value={pillarCounts.represented}
          />
          <MetricCard
            label="Unrepresented"
            value={pillarCounts.missing}
          />
          <MetricCard
            label="Cross-pillar complete"
            value={
              crossPillarComplete
                ? "Yes"
                : "No"
            }
          />
        </div>
        {pillars.length ? (
          <div className="overflow-x-auto rounded-xl border border-slate-200">
            <table className="w-full table-fixed text-left text-sm">
              <thead className="bg-slate-50">
                <tr>
                  {[
                    "Pillar",
                    "Canonical posture",
                    "Claim lifecycle",
                    "Projection availability",
                  ].map((header) => (
                    <th
                      key={header}
                      className={`px-3 py-3 text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500 ${
                        header === "Pillar" ? "w-[28%]" :
                        header === "Canonical posture" ? "w-[24%]" :
                        header === "Claim lifecycle" ? "w-[20%]" : "w-[28%]"
                      }`}
                    >
                      {header}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {pillars.map(
                  (pillar, index) => {
                    const pillarName = String(
                      pick(
                        pillar,
                        "pillar",
                        "name",
                        "key",
                      ) ?? `Pillar ${index + 1}`,
                    );
                    return (
                      <tr
                        key={`${pillarName}-${index}`}
                        className="align-top hover:bg-slate-50/70"
                      >
                        <td className="px-3 py-3 break-words font-semibold text-slate-900">
                          <div>{titleCase(pillarName)}</div>
                          <div className="mt-1 text-[10px] font-normal text-slate-500">Institutional pillar projection</div>
                        </td>
                        <td className="px-3 py-3">
                          <StateBadge
                            value={resolvePillarPosture(
                              pillar,
                            )}
                          />
                        </td>
                        <td className="px-3 py-3 break-words text-slate-700">
                          {titleCase(
                            pick(
                              pillar,
                              "lifecycle",
                              "lifecycle_state",
                            ),
                            "Not established",
                          )}
                        </td>
                        <td className="px-3 py-3 break-words">
                          <StateBadge value={resolveSnapshotState(pillar)} />
                          <div className="mt-1 text-[10px] leading-4 text-slate-500">Materialized projection state, not a trust rating</div>
                        </td>
                      </tr>
                    );
                  },
                )}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">
            No lower-pillar state is currently available
            in the canonical Institutional Trust projection.
          </div>
        )}
        <p className="mt-3 text-xs leading-5 text-slate-600">This layer is intentionally limited to the received canonical posture, claim lifecycle and projection availability. Projection availability reflects read-model materialization/freshness only; it is not derived from posture or TVS verification. Specialist analytics, IEC source-reported metrics and Temporal Trust diagnostics remain in their dedicated sections.</p>
      </SectionCard>
      <div className="grid gap-5 xl:grid-cols-3">
        <SectionCard
          title="Coverage"
          description="What required information is currently represented."
        >
          <details className="rounded-lg border border-slate-200 bg-white"><summary className="cursor-pointer list-none px-3 py-2.5 text-[12px] font-semibold text-slate-800 [&::-webkit-details-marker]:hidden">Expand coverage determination and source detail</summary><div className="border-t border-slate-100 p-3"><KeyValueTable value={coverage} /></div></details>
        </SectionCard>
        <SectionCard
          title="Confidence"
          description="How dependable the current basis is, kept separate from coverage and readiness."
        >
          <details className="rounded-lg border border-slate-200 bg-white"><summary className="cursor-pointer list-none px-3 py-2.5 text-[12px] font-semibold text-slate-800 [&::-webkit-details-marker]:hidden">Expand confidence determination and rule trace</summary><div className="border-t border-slate-100 p-3"><KeyValueTable value={confidence} /></div></details>
        </SectionCard>
        <SectionCard
          title="Dependency health"
          description="Whether the dependencies supporting this synthesis remain intact."
        >
          <details className="rounded-lg border border-slate-200 bg-white"><summary className="cursor-pointer list-none px-3 py-2.5 text-[12px] font-semibold text-slate-800 [&::-webkit-details-marker]:hidden">Expand dependency-health evidence and exceptions</summary><div className="border-t border-slate-100 p-3"><KeyValueTable value={dependencyHealth} /></div></details>
        </SectionCard>
      </div>
      {inlineHistoryComplete || workspaceHistory.loaded ? (
        <div className="space-y-2">
          {!workspaceHistoryComplete ? (
            <div className="rounded-xl border border-cyan-100 bg-cyan-50/70 px-4 py-2.5 text-xs text-cyan-950" role="status" aria-live="polite">
              Pillar diagnostics are progressively populated · {loadedSeriesCount.toLocaleString("en-US")} of {Number(workspaceClaimMonitoring.claim_series_count ?? 0).toLocaleString("en-US")} canonical claim series loaded. Workspace totals remain marked as incomplete until reconciliation finishes.
            </div>
          ) : null}
          <TrustIntelligencePillarIntelligence data={overviewData} />
        </div>
      ) : (
        <SectionCard
          title="Pillar intelligence"
          description="The complete pillar diagnostic population is being assembled automatically from canonical claim histories."
        >
          <p className="text-xs leading-5 text-slate-600" role="status" aria-live="polite">
            {workspaceHistory.error
              ? stringValue(workspaceHistory.error, "Pillar diagnostics are temporarily unavailable. Refresh the page to retry.")
              : "Loading the eleven canonical pillar populations automatically…"}
          </p>
        </SectionCard>
      )}
      <TrustIntelligenceWorkspaceClaimMonitoring
        data={overviewData}
        historyLoading={workspaceHistory.loading}
        historyLoaded={workspaceHistoryLoaded}
        historyComplete={workspaceHistoryComplete}
        historyHasMore={workspaceHistoryHasMore}
        historyPageSeriesCount={loadedSeriesCount}
        historyError={workspaceHistory.error}
      />

      </section>
      <section id="overview-context" className="scroll-mt-24 space-y-5">
      <SectionCard
        title="Institutional drivers"
        description="State-based drivers are descriptive context, not arbitrary numeric pillar contributions."
      >
        <TagList
          title="Canonical driver findings"
          items={
            pick(
              overviewData,
              "drivers",
              "primary_drivers",
            ) ??
            pick(
              trustIntelligence,
              "trust_drivers",
            ) ??
            pick(
              canonicalState,
              "trust_drivers",
            ) ??
            pick(
              state,
              "trust_drivers",
            )
          }
        />
      </SectionCard>
      <div className="grid gap-5 xl:grid-cols-2">
        <SectionCard
          title="Temporal context"
          description="The temporal basis supporting the present state."
        >
          <KeyValueTable
            value={overviewData.temporal_context}
          />
        </SectionCard>
        <SectionCard
          title="Provenance"
          description="Origin and ownership information for the governed synthesis."
        >
          <KeyValueTable
            value={provenance}
          />
        </SectionCard>
      </div>
      
      <Limitations
         items={limitations.map((item) => item.toUpperCase())}
      />
      <div className="text-xs text-slate-500">
        Governed state record{" "}
        {stringValue(
          pick(
            canonicalState,
            "state_id",
          ),
          "not established",
        )}{" "}
        ·{" "}
        {summarizeCount(
          pillars.length,
        )}{" "}
        lower-pillar records represented.
      </div>
      </section>
    </div>
  );
}
