"use client";
import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";
import { useMemo, useState, type ReactNode } from "react";
import {
  Limitations,
  MetricCard,
  SectionCard,
  StateBadge,
} from "./TrustIntelligencePrimitives";
import TrustIntelligenceAnalyticalProfile from "./TrustIntelligenceAnalyticalProfile";
import {
  arrayStrings,
  asRecord,
  pick,
  recordArray,
  stringValue,
  titleCase,
} from "./TrustIntelligenceUtils";
type RecordValue = Record<string, unknown>;
type Props = {
  workspaceId: number;
  data: RecordValue;
  canonicalState?: RecordValue;
  graphs?: RecordValue;
};
const PILLAR_ORDER = [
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
const NODE_POSITIONS: Record<string, { x: number; y: number }> = {
  IDENTITY: { x: 150, y: 95 },
  INFRASTRUCTURE: { x: 420, y: 70 },
  FINANCIAL: { x: 690, y: 95 },
  COMPLIANCE: { x: 300, y: 175 },
  REPUTATION: { x: 565, y: 175 },
  INTEGRITY: { x: 100, y: 270 },
  TRADING: { x: 740, y: 270 },
  TRANSPARENCY: { x: 145, y: 445 },
  RISK: { x: 695, y: 445 },
  DUE_DILIGENCE: { x: 335, y: 530 },
  GOVERNANCE: { x: 500, y: 530 },
};
function pillarKey(value: unknown): string {
  return stringValue(value, "").toUpperCase().replace(/[\s-]+/g, "_");
}
function displayPillar(value: unknown): string {
  return titleCase(pillarKey(value).replace(/_/g, " "), stringValue(value, "Unknown pillar"));
}
function compactDate(value: unknown, formatTs: (value: unknown, fallback?: string) => string): string {
  if (!value) return "Not supplied";
  return formatTs(value, "Not supplied");
}
function statusColor(value: unknown): string {
  const normalized = pillarKey(value);
  if (["TRUSTED", "ESTABLISHED"].includes(normalized)) return "#10b981";
  if (normalized === "DEVELOPING") return "#0ea5e9";
  if (["LIMITED", "LIMITED_OR_CONDITIONAL"].includes(normalized)) return "#f59e0b";
  if (["INSUFFICIENT", "UNAVAILABLE", "MISSING", "PROJECTION_ERROR", "UNRESOLVED"].includes(normalized)) return "#fb7185";
  return "#64748b";
}
function statusText(value: unknown): string {
  return titleCase(value, "Not established");
}
function canonicalCount(record: RecordValue, key: string): number | string {
  const value = record[key];
  return typeof value === "number" || typeof value === "string" ? value : "Not supplied";
}
function pillarRecords(data: RecordValue): RecordValue[] {
  const raw = recordArray(data.pillars, ["items", "pillar_states"]);
  const byPillar = new Map(raw.map((item) => [pillarKey(pick(item, "pillar", "name")), item]));
  return PILLAR_ORDER.map((name) => byPillar.get(name)).filter(Boolean) as RecordValue[];
}
function graphFromPayload(data: RecordValue, graphs: RecordValue): RecordValue {
  return (
    asRecord(data.dependency_graph) ||
    asRecord(graphs.cross_pillar_dependency_graph) ||
    asRecord(graphs.dependency_graph) ||
    {}
  );
}
function relationshipList(data: RecordValue): RecordValue[] {
  return recordArray(data.pillar_relationships, ["items", "relationships"]);
}
function continuityRecords(data: RecordValue): RecordValue {
  return asRecord(data.continuity) ?? {};
}
function continuityPillars(continuity: RecordValue): RecordValue[] {
  return recordArray(continuity.pillars, ["items", "series"]);
}
function stateDotClass(value: unknown): string {
  const normalized = pillarKey(value);
  if (["TRUSTED", "ESTABLISHED"].includes(normalized)) return "bg-emerald-500";
  if (normalized === "DEVELOPING") return "bg-sky-500";
  if (["LIMITED", "LIMITED_OR_CONDITIONAL"].includes(normalized)) return "bg-amber-500";
  if (["INSUFFICIENT", "UNAVAILABLE", "MISSING", "PROJECTION_ERROR", "UNRESOLVED"].includes(normalized)) return "bg-rose-500";
  return "bg-slate-400";
}
function stateDotBorder(value: unknown): string {
  const normalized = pillarKey(value);
  if (["TRUSTED", "ESTABLISHED"].includes(normalized)) return "border-emerald-500/40";
  if (normalized === "DEVELOPING") return "border-sky-500/40";
  if (["LIMITED", "LIMITED_OR_CONDITIONAL"].includes(normalized)) return "border-amber-500/40";
  if (["INSUFFICIENT", "UNAVAILABLE", "MISSING", "PROJECTION_ERROR", "UNRESOLVED"].includes(normalized)) return "border-rose-500/40";
  return "border-slate-400/40";
}
type ContinuitySeries = {
  pillar: string;
  seriesId: string;
  lineageClass: string;
  connected: boolean;
  latestObservedAt: unknown;
  latestRecordAt: unknown;
  latestRecordTimestampBasis: string;
  latestSnapshotGeneratedAt: unknown;
  points: RecordValue[];
};
function timestampSortValue(value: unknown): number {
  if (typeof value !== "string" || !value.trim()) return Number.NEGATIVE_INFINITY;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : Number.NEGATIVE_INFINITY;
}
function flattenContinuitySeries(continuityPillarRows: RecordValue[]): ContinuitySeries[] {
  const result: ContinuitySeries[] = [];
  for (const pillarRow of continuityPillarRows) {
    const pillar = pillarKey(pick(pillarRow, "pillar"));
    const grouped = new Map<string, ContinuitySeries>();
    for (const point of recordArray(pillarRow.points, ["items"])) {
      const seriesId = stringValue(point.series_id, `CLAIM:${stringValue(point.claim_id, "unknown")}`);
      const existing = grouped.get(seriesId);
      if (existing) {
        existing.points.push(point);
      } else {
        grouped.set(seriesId, {
          pillar,
          seriesId,
          lineageClass: stringValue(point.lineage_class, "INDEPENDENT_CLAIM_SERIES"),
          connected: point.connected === true,
          latestObservedAt: null,
          latestRecordAt: null,
          latestRecordTimestampBasis: "NOT_SUPPLIED",
          latestSnapshotGeneratedAt: null,
          points: [point],
        });
      }
    }
    result.push(...grouped.values());
  }
  return result.map((series) => {
    const points = [...series.points].sort((a, b) =>
      String(a.timestamp ?? "").localeCompare(String(b.timestamp ?? "")) ||
      Number(a.version_number ?? 0) - Number(b.version_number ?? 0),
    );
    const latestObserved = points
      .filter((point) => point.observation_timestamp || point.timestamp)
      .sort((a, b) => timestampSortValue(b.observation_timestamp ?? b.timestamp) - timestampSortValue(a.observation_timestamp ?? a.timestamp))[0];
    const latestRecord = points
      .filter((point) => point.record_timestamp)
      .sort((a, b) => timestampSortValue(b.record_timestamp) - timestampSortValue(a.record_timestamp))[0];
    const latestSnapshot = points
      .filter((point) => point.projection_generated_at)
      .sort((a, b) => timestampSortValue(b.projection_generated_at) - timestampSortValue(a.projection_generated_at))[0];
    return {
      ...series,
      points,
      latestObservedAt: latestObserved?.observation_timestamp ?? latestObserved?.timestamp ?? null,
      latestRecordAt: latestRecord?.record_timestamp ?? null,
      latestRecordTimestampBasis: stringValue(latestRecord?.record_timestamp_basis, "NOT_SUPPLIED"),
      latestSnapshotGeneratedAt: latestSnapshot?.projection_generated_at ?? null,
    };
  });
}
function analyticalProfileForClaim(
  roots: RecordValue[],
  pillar: string,
  claimId: unknown,
  versionNumber: unknown,
): RecordValue {
  const claimProfiles: RecordValue[] = [];
  const fallbackProfiles: RecordValue[] = [];
  let claimPopulationCount = 0;

  for (const root of roots) {
    const direct = asRecord(asRecord(asRecord(root.intelligence).analytics).analytical_profile);
    if (Object.keys(direct).length) fallbackProfiles.push(direct);
    const rowProfile = asRecord(root.analytical_profile);
    if (Object.keys(rowProfile).length) fallbackProfiles.push(rowProfile);
    const canonicalPillarProfile = asRecord(
      asRecord(asRecord(root.analytical_intelligence).pillar_profiles)[pillar],
    );
    if (Object.keys(canonicalPillarProfile).length) fallbackProfiles.push(canonicalPillarProfile);

    const sources = [
      asRecord(root.pillar_intelligence),
      asRecord(asRecord(root.canonical_state).pillar_intelligence),
      asRecord(asRecord(root.workspace_claim_monitoring).pillar_intelligence),
      asRecord(asRecord(asRecord(root.canonical_state).workspace_claim_monitoring).pillar_intelligence),
    ];
    for (const source of sources) {
      const pillarProfile = asRecord(source[pillar]);
      const claims = recordArray(pillarProfile.claims, ["items"]);
      if (!claims.length) continue;
      claimPopulationCount = Math.max(claimPopulationCount, claims.length);
      for (const claim of claims) {
        const claimAnalytics = asRecord(claim.analytics);
        const candidateProfile = asRecord(claimAnalytics.analytical_profile);
        if (Object.keys(candidateProfile).length) claimProfiles.push(candidateProfile);
      }
    }
  }

  const profiles = claimProfiles.length ? claimProfiles : fallbackProfiles;
  if (!profiles.length) return {};
  const base = profiles.find((profile) =>
    (Array.isArray(profile.observations) && profile.observations.length > 0) ||
    (Array.isArray(profile.source_reported_metrics) && profile.source_reported_metrics.length > 0)
  ) ?? profiles[0];

  // Aggregate record identities across the selected pillar's claim/version
  // population. Values remain attached to their exact claim/version; this is
  // a catalogue aggregation, not a recalculation of TPS/DAS metrics.
  const observationMap = new Map<string, RecordValue>();
  const iecMap = new Map<string, RecordValue>();
  const generatedTimes: string[] = [];
  let currentClaimObservations = 0;
  for (const profile of profiles) {
    if (typeof profile.generated_at === "string" && profile.generated_at.trim()) generatedTimes.push(profile.generated_at);
    for (const observation of recordArray(profile.observations, ["items"])) {
      const owner = stringValue(observation.owner, "UNKNOWN").toUpperCase();
      const key = stringValue(observation.key, "");
      const claim = stringValue(observation.claim_id, "UNSCOPED");
      const version = stringValue(observation.version_number, "UNSCOPED");
      const identity = `${owner}::${key}::${claim}::${version}`;
      if (!observationMap.has(identity)) observationMap.set(identity, { ...observation, owner, key });
    }
    for (const metric of recordArray(profile.source_reported_metrics, ["items"])) {
      const evidence = stringValue(metric.evidence_id, "NO_EVIDENCE_ID");
      const source = stringValue(metric.source_system_id, "UNKNOWN_SOURCE");
      const definition = stringValue(metric.metric_definition_id ?? metric.native_key ?? metric.key, "UNKNOWN_METRIC");
      const claim = stringValue(metric.claim_id, "UNSCOPED");
      const version = stringValue(metric.version_number, "UNSCOPED");
      const identity = `${source}::${definition}::${evidence}::${claim}::${version}`;
      const disclosed = metric.value_disclosed === true && metric.scope_eligible === true;
      const copied: RecordValue = {
        ...metric,
        owner: "IEC",
        claim_id: metric.claim_id ?? claim,
        version_number: metric.version_number ?? version,
        value: disclosed ? (metric.value ?? metric.source_reported_value ?? null) : null,
      };
      if (!disclosed) delete copied.source_reported_value;
      if (!iecMap.has(identity)) iecMap.set(identity, copied);
    }
  }
  const observations = [...observationMap.values()];
  const sourceReportedMetrics = [...iecMap.values()];
  const owners: Record<string, number> = {};
  for (const item of observations) {
    const owner = stringValue(item.owner, "UNKNOWN").toUpperCase();
    owners[owner] = (owners[owner] ?? 0) + 1;
  }
  const computedCount = observations.filter((item) => stringValue(item.state, "").toUpperCase() === "COMPUTED").length;
  const sourceReportedSummary = {
    ...asRecord(base.source_reported_metric_summary),
    record_count: sourceReportedMetrics.length,
    scope_eligible_count: sourceReportedMetrics.filter((item) => item.scope_eligible === true).length,
    disclosed_count: sourceReportedMetrics.filter((item) => item.value_disclosed === true && item.scope_eligible === true).length,
  };
  generatedTimes.sort((a, b) => Date.parse(a) - Date.parse(b));
  const latestGeneratedAt = generatedTimes.length ? generatedTimes[generatedTimes.length - 1] : base.generated_at;
  return {
    ...base,
    observations,
    observation_count: observations.length,
    computed_observation_count: computedCount,
    owners,
    source_reported_metrics: sourceReportedMetrics,
    source_reported_metric_summary: sourceReportedSummary,
    claim_version_population_count: claimPopulationCount || profiles.length,
    analytical_catalogue_basis: "PILLAR_CLAIM_VERSION_OBSERVATIONS; EACH RECORD RETAINS ITS SOURCE CLAIM/VERSION",
    generated_at: latestGeneratedAt,
  };
}
function continuityGroups(continuityPillarRows: RecordValue[], series: ContinuitySeries[]): RecordValue[] {
  const rowsByPillar = new Map<string, RecordValue>();
  for (const row of continuityPillarRows) {
    const key = pillarKey(row.pillar);
    rowsByPillar.set(key, row);
  }
  const seriesByPillar = new Map<string, ContinuitySeries[]>();
  for (const item of series) {
    const bucket = seriesByPillar.get(item.pillar) ?? [];
    bucket.push(item);
    seriesByPillar.set(item.pillar, bucket);
  }
  return PILLAR_ORDER
    .filter((pillar) => seriesByPillar.has(pillar) || rowsByPillar.has(pillar))
    .map((pillar) => {
      const row = rowsByPillar.get(pillar) ?? {};
      return {
        ...row,
        pillar,
        series: seriesByPillar.get(pillar) ?? [],
      };
    });
}
function FieldCard({ label, value, className = "" }: { label: string; value: ReactNode; className?: string }) {
  return (
    <div className={`rounded-xl border border-slate-200 bg-slate-50 px-3 py-3 ${className}`}>
      <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">{label}</div>
      <div className="mt-1 text-sm font-semibold text-slate-950 break-words">{value}</div>
    </div>
  );
}
function MatrixState({ value }: { value: unknown }) {
  return (
    <span className={`inline-flex max-w-full items-center rounded-md border px-2 py-1 text-[10px] font-bold uppercase leading-4 tracking-[0.04em] ${stateDotBorder(value)} bg-white text-slate-900 break-words`}>
      {titleCase(value, "Not supplied")}
    </span>
  );
}
function MatrixStackCell({
  label,
  items,
}: {
  label: string;
  items: Array<{ label: string; value: unknown; badge?: boolean }>;
}) {
  return (
    <div className="min-w-0 rounded-xl border border-slate-300 bg-white px-3 py-3 shadow-sm">
      <div className="text-[10px] font-bold uppercase tracking-[0.1em] text-slate-700">{label}</div>
      <div className="mt-2 space-y-2">
        {items.map((item) => (
          <div key={item.label} className="flex min-w-0 flex-wrap items-start justify-between gap-x-2 gap-y-1">
            <span className="text-[11px] font-medium leading-5 text-slate-700">{item.label}</span>
            <span className="min-w-0 max-w-full text-right text-[12px] font-bold leading-5 text-slate-950 break-words">
              {item.badge ? <MatrixState value={item.value} /> : (
                typeof item.value === "string" && /\b(?:EAT|UTC|GMT)\b/.test(item.value)
                  ? item.value
                  : titleCase(item.value, "Not supplied")
              )}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
function GraphNode({
  pillar,
  posture,
  position,
  selected,
  onClick,
  onHoverStart,
  onHoverEnd,
}: {
  pillar: string;
  posture: unknown;
  position: { x: number; y: number };
  selected: boolean;
  onClick: () => void;
  onHoverStart: () => void;
  onHoverEnd: () => void;
}) {
  const color = statusColor(posture);
  return (
    <g
      transform={`translate(${position.x} ${position.y})`}
      onClick={(event) => {
        event.stopPropagation();
        onClick();
      }}
      onMouseEnter={onHoverStart}
      onMouseLeave={onHoverEnd}
      className="cursor-pointer"
      role="button"
      tabIndex={0}
      aria-label={`Inspect ${displayPillar(pillar)}`}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onClick();
        }
      }}
    >
      <rect
        x="-82"
        y="-31"
        width="164"
        height="62"
        rx="16"
        fill="#ffffff"
        stroke={color}
        strokeWidth={selected ? 4 : 2}
      />
      <circle cx="-61" cy="-10" r="4" fill={color} />
      <text x="-49" y="-7" fill="#0f172a" fontSize="12" fontWeight="700">
        {displayPillar(pillar)}
      </text>
      <text x="0" y="14" textAnchor="middle" fill={color} fontSize="10" fontWeight="700">
        {statusText(posture)}
      </text>
    </g>
  );
}
function RelianceLimitationRegister({ items, fallback }: { items: unknown; fallback: unknown }) {
  const records = recordArray(items);
  if (!records.length) return <Limitations items={fallback} />;
  return (
    <section className="rounded-2xl border border-amber-200 bg-amber-50/70 p-4">
      <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-amber-800">Reliance limitation register</div>
      <p className="mt-2 text-[11px] leading-5 text-amber-950">Each limitation remains attached to the pillar and canonical claim/version projection that supplied it. These records are not combined into a universal trust score.</p>
      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        {records.map((item, index) => (
          <article key={`${item.pillar}:${item.claim_id}:${item.version_number}:${index}`} className="rounded-xl border border-amber-200 bg-white p-3 text-[11px] leading-5 text-slate-700">
            <div className="font-semibold text-slate-950">{displayPillar(item.pillar)} · Claim {stringValue(item.claim_id, "Not supplied")} · Version {stringValue(item.version_number, "Not supplied")}</div>
            <div className="mt-1 text-amber-950">{stringValue(item.limitation, "Limitation detail not supplied")}</div>
            <div className="mt-2 grid gap-1 text-[10px] text-slate-500">
              <span>Snapshot: {stringValue(item.snapshot_id, "Not supplied")}</span>
              <span>Projection source: {stringValue(item.projection_source, "Not supplied")}</span>
              {item.source_system ? <span>Source system: {stringValue(item.source_system)}</span> : null}
              {item.source_owner ? <span>Limitation owner: {stringValue(item.source_owner)}</span> : null}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}

export default function TrustIntelligenceTI01CrossPillarState({
  workspaceId,
  data,
  canonicalState = {},
  graphs = {},
}: Props) {
  const presentation = useTIWorkspacePresentation();
  const pillars = useMemo(() => pillarRecords(data), [data]);
  const relationships = useMemo(() => relationshipList(data), [data]);
  const [selectedPillar, setSelectedPillar] = useState<string | null>(null);
  const [hoveredPillar, setHoveredPillar] = useState<string | null>(null);
  const [hoveredEdgeTarget, setHoveredEdgeTarget] = useState<string | null>(null);
  const selected = selectedPillar
    ? pillars.find((pillar) => pillarKey(pick(pillar, "pillar", "name")) === selectedPillar) ?? null
    : null;
  const graph = graphFromPayload(data, graphs);
  const graphNodes = recordArray(graph.nodes, ["items"]);
  const graphEdges = recordArray(graph.edges, ["items"]);
  const graphPillarNodes = graphNodes.filter((node) => pillarKey(pick(node, "kind")) === "PILLAR");
  const nodeSet = new Set(
    (graphPillarNodes.length ? graphPillarNodes : pillars).map((node) => pillarKey(pick(node, "pillar", "id", "name"))),
  );
  const distribution = asRecord(data.state_distribution) ?? {};
  const required = distribution.required ?? data.required_pillar_count;
  const represented = distribution.represented ?? data.pillar_count;
  const complete = typeof distribution.complete === "boolean" ? distribution.complete : data.complete;
  const completenessLabel = complete === true ? "Complete" : complete === false ? "Partial" : "Not supplied";
  const postureDistribution = asRecord(distribution.posture);
  const verificationDistribution = asRecord(distribution.verification);
  const established = canonicalCount(postureDistribution, "established");
  const developing = canonicalCount(postureDistribution, "developing");
  const limited = canonicalCount(postureDistribution, "limited");
  const insufficient = canonicalCount(postureDistribution, "insufficient");
  const unavailable = canonicalCount(postureDistribution, "unavailable");
  const notEstablished = canonicalCount(postureDistribution, "not_established");
  const verificationTrusted = canonicalCount(verificationDistribution, "trusted");
  const verificationEstablished = canonicalCount(verificationDistribution, "established");
  const verificationDeveloping = canonicalCount(verificationDistribution, "developing");
  const verificationLimited = canonicalCount(verificationDistribution, "limited");
  const verificationInsufficient = canonicalCount(verificationDistribution, "insufficient");
  const verificationUnavailable = canonicalCount(verificationDistribution, "unavailable");
  const verificationNotEstablished = canonicalCount(verificationDistribution, "not_established");
  const coverageProfile = asRecord(data.coverage_profile) ?? {};
  const constrained = arrayStrings(distribution.constrained_pillars);
  const generatedAt = data.generated_at ?? canonicalState.generated_at;
  const hasExplicitEdges = graphEdges.length > 0;
  const continuity = useMemo(() => continuityRecords(data), [data]);
  const continuityPillarRows = useMemo(() => continuityPillars(continuity), [continuity]);
  const continuitySeries = useMemo(() => flattenContinuitySeries(continuityPillarRows), [continuityPillarRows]);
  const continuityGroupsByPillar = useMemo(
    () => continuityGroups(continuityPillarRows, continuitySeries),
    [continuityPillarRows, continuitySeries],
  );
  const [expandedContinuityPillars, setExpandedContinuityPillars] = useState<Set<string>>(new Set());
  const selectedContinuitySeries = useMemo(
    () => continuitySeries.filter((series) => series.pillar === selectedPillar),
    [continuitySeries, selectedPillar],
  );
  const continuityClaimVersions = continuity.claim_version_count;
  const continuityMaterialized = continuity.materialized_claim_versions;
  const continuityUnresolved = continuity.unresolved_claim_versions;
  const continuitySeriesCount = continuity.claim_series_count;
  const continuityLinked = continuity.linked_succession_series_count;
  const continuityIndependent = continuity.independent_series_count;
  const selectedAnalyticalProfile = useMemo(
    () => selected
      ? analyticalProfileForClaim(
          [
            selected,
            data,
            canonicalState,
          ],
          pillarKey(pick(selected, "pillar", "name")),
          selected.claim_id,
          selected.version_number,
        )
      : {},
    [selected, data, canonicalState],
  );
  return (
    <div className="space-y-6">
      <section className="overflow-hidden rounded-3xl border border-slate-300 bg-white shadow-[0_24px_70px_-52px_rgba(15,23,42,0.8)]">
        <div className="relative overflow-hidden bg-[#020617] px-6 py-7 text-white sm:px-8">
          <div className="absolute inset-0 opacity-70 [background-image:linear-gradient(rgba(148,163,184,0.07)_1px,transparent_1px),linear-gradient(90deg,rgba(148,163,184,0.07)_1px,transparent_1px)] [background-size:32px_32px]" />
          <div className="absolute -right-16 -top-20 h-60 w-60 rounded-full bg-cyan-400/10 blur-3xl" />
          <div className="absolute -bottom-24 left-1/3 h-48 w-48 rounded-full bg-sky-400/10 blur-3xl" />
          <div className="relative grid gap-6 xl:grid-cols-[1fr_auto] xl:items-end">
            <div className="max-w-4xl">
              <div className="text-[10px] font-semibold uppercase tracking-[0.24em] text-cyan-300">Cross-Pillar State Reconstruction</div>
              <div className="mt-3 flex flex-wrap items-center gap-3">
                <h2 className="text-2xl font-semibold tracking-[-0.03em] sm:text-3xl">Institutional state architecture</h2>
                <span className="rounded-full border border-emerald-300/30 bg-emerald-400/10 px-3 py-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-emerald-200">
                  {completenessLabel}
                </span>
              </div>
              <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-300">
                A canonical reconstruction of the eleven lower pillars. Eleven represented pillars establish structural coverage, not evidential sufficiency. State, verification, dependency, snapshot and analytical context retain their source owners.
              </p>
              <div className="mt-4 flex flex-wrap gap-2 text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-400">
                <span className="rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1">No browser synthesis</span>
                <span className="rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1">No pillar ranking</span>
                <span className="rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1">No universal score</span>
              </div>
            </div>
            <div className="min-w-[240px] rounded-2xl border border-white/10 bg-white/[0.05] px-4 py-4 backdrop-blur">
              <div className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">Projection basis</div>
              <div className="mt-2 text-sm font-semibold text-white">{titleCase(data.basis, "Canonical Cross Pillar Projection")}</div>
              <div className="mt-1 text-xs text-slate-400">{generatedAt ? `Generated ${compactDate(generatedAt, presentation.formatTimestamp)}` : "Materialized governed read model"}</div>
            </div>
          </div>
        </div>
        <div className="grid gap-px bg-slate-200 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-8">
          <div className="bg-white p-5"><MetricCard label="Required pillars" value={stringValue(required, "Not supplied")} accent="blue" /></div>
          <div className="bg-white p-5"><MetricCard label="Represented" value={stringValue(represented, "Not supplied")} accent="teal" /></div>
          <div className="min-w-0 bg-white p-5"><MetricCard label="Completeness" value={completenessLabel} accent="cyan" valueClassName="whitespace-nowrap" /></div>
          <div className="bg-white p-5"><MetricCard label="Established" value={stringValue(established, "Not supplied")} accent="teal" /></div>
          <div className="bg-white p-5"><MetricCard label="Developing" value={stringValue(developing, "Not supplied")} accent="blue" /></div>
          <div className="bg-white p-5"><MetricCard label="Limited" value={stringValue(limited, "Not supplied")} accent="amber" /></div>
          <div className="bg-white p-5"><MetricCard label="Insufficient" value={stringValue(insufficient, "Not supplied")} accent="amber" /></div>
          <div className="bg-white p-5"><MetricCard label="Unavailable" value={stringValue(unavailable, "Not supplied")} accent="slate" /></div>
        </div>
      </section>
      <section className="grid gap-5 xl:grid-cols-[1.15fr_0.85fr]">
        <SectionCard title="Cross-pillar state distribution" description="Canonical categorical state counts are shown without averaging or ranking pillars. Verification-band distribution is shown separately so Trusted never gets conflated with pillar posture.">
          <div className="grid gap-6 lg:grid-cols-2">
            <div>
              <div className="mb-3 text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">Pillar posture</div>
              <div className="space-y-2.5">
                {[
                  ["Established", established, "bg-emerald-500"],
                  ["Developing", developing, "bg-sky-500"],
                  ["Limited", limited, "bg-amber-500"],
                  ["Insufficient", insufficient, "bg-rose-500"],
                  ["Unavailable", unavailable, "bg-slate-400"],
                  ["Not established", notEstablished, "bg-slate-300"],
                ].map(([label, value, color]) => (
                  <div key={String(label)} className="flex items-center gap-3">
                    <div className="w-24 text-[10px] font-medium text-slate-600">{label}</div>
                    <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100"><div className={`h-full rounded-full ${color}`} style={{ width: typeof value === "number" && typeof represented === "number" && represented > 0 ? `${Math.min(100, (value / represented) * 100)}%` : "0%" }} /></div>
                    <div className="w-8 text-right text-xs font-semibold text-slate-900">{value}</div>
                  </div>
                ))}
              </div>
            </div>
            <div>
              <div className="mb-3 text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">Verification context</div>
              <div className="space-y-2.5">
                {[
                  ["Trusted", verificationTrusted, "bg-emerald-500"],
                  ["Established", verificationEstablished, "bg-teal-500"],
                  ["Developing", verificationDeveloping, "bg-sky-500"],
                  ["Limited", verificationLimited, "bg-amber-500"],
                  ["Insufficient", verificationInsufficient, "bg-rose-500"],
                  ["Unavailable", verificationUnavailable, "bg-slate-300"],
                  ["Not established", verificationNotEstablished, "bg-slate-300"],
                ].map(([label, value, color]) => (
                  <div key={String(label)} className="flex items-center gap-3">
                    <div className="w-24 text-[10px] font-medium text-slate-600">{label}</div>
                    <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100"><div className={`h-full rounded-full ${color}`} style={{ width: typeof value === "number" && typeof represented === "number" && represented > 0 ? `${Math.min(100, (value / represented) * 100)}%` : "0%" }} /></div>
                    <div className="w-8 text-right text-xs font-semibold text-slate-900">{value}</div>
                  </div>
                ))}
              </div>
            </div>
          </div>
          <div className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <FieldCard label="Required" value={stringValue(coverageProfile.required, "Not supplied")} />
            <FieldCard label="Current" value={stringValue(coverageProfile.current, "Not supplied")} />
            <FieldCard label="Unresolved" value={stringValue(coverageProfile.unresolved, "Not supplied")} />
            <FieldCard label="Projection errors" value={stringValue(coverageProfile.projection_error, "Not supplied")} />
          </div>
        </SectionCard>
        <SectionCard title="Cross-pillar control signals" description="High-signal facts directly supported by the canonical cross-pillar projection. No browser-derived trust arithmetic is performed.">
          <div className="grid gap-3 sm:grid-cols-2">
            <FieldCard label="Coverage" value={`${stringValue(coverageProfile.selected, "Not supplied")} selected of ${stringValue(coverageProfile.required, "Not supplied")}`} />
            <FieldCard label="Dependency topology" value={hasExplicitEdges ? `${graphEdges.length} explicit canonical dependencies` : "No dependency topology supplied"} />
            <FieldCard label="Constrained pillars" value={constrained.length ? constrained.map(displayPillar).join(", ") : "None"} />
            <FieldCard label="Posture authority" value="Institutional State" />
          </div>
        </SectionCard>
      </section>
      <section className="overflow-hidden rounded-3xl border border-slate-300 bg-white shadow-[0_20px_55px_-44px_rgba(15,23,42,0.7)]">
        <div className="border-b border-slate-200 px-6 py-5 sm:px-7">
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-cyan-700">Continuous cross-pillar state</div>
          <h2 className="mt-1 text-xl font-semibold text-slate-950">Claim-series continuity ledger</h2>
          <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-500">Every available lower-pillar claim/version observation is retained under its canonical claim series. This ledger supports cross-pillar state reconstruction; it does not make succession inferences. Version-linked progressions may connect; independent roots remain separate and are never treated as succession.</p>
        </div>
        <div className="grid gap-px bg-slate-200 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
          <div className="bg-white p-4"><MetricCard label="Claim / version records" value={stringValue(continuityClaimVersions, "Not supplied")} accent="blue" /></div>
          <div className="bg-white p-4"><MetricCard label="Materialized observations" value={stringValue(continuityMaterialized, "Not supplied")} accent="teal" /></div>
          <div className="bg-white p-4"><MetricCard label="Unresolved" value={stringValue(continuityUnresolved, "Not supplied")} accent="amber" /></div>
          <div className="bg-white p-4"><MetricCard label="Claim series" value={stringValue(continuitySeriesCount, "Not supplied")} accent="cyan" /></div>
          <div className="bg-white p-4"><MetricCard label="Linked succession" value={stringValue(continuityLinked, "Not supplied")} accent="blue" /></div>
          <div className="bg-white p-4"><MetricCard label="Independent roots" value={stringValue(continuityIndependent, "Not supplied")} accent="slate" /></div>
        </div>
        <div className="grid gap-4 p-6 xl:grid-cols-[minmax(220px,1fr)_repeat(3,minmax(190px,0.72fr))]">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Continuity coverage</div>
            <div className="mt-2 text-sm font-semibold text-slate-950">{stringValue(continuityMaterialized, "Not supplied")} materialized of {stringValue(continuityClaimVersions, "Not supplied")} claim/version records</div>
            <div className="mt-2 text-xs text-slate-500">The unresolved portion is shown explicitly. Observation time, claim-record chronology and snapshot generation are separate timestamp channels.</div>
          </div>
          <div className="min-w-0 rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3">
            <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">Latest source observation</div>
            <div className="mt-1 text-sm font-semibold text-slate-950">{compactDate(continuity.latest_observed_at, presentation.formatTimestamp)}</div>
            <div className="mt-1 text-[11px] leading-5 text-slate-500">Temporal Trust observation time only</div>
          </div>
          <div className="min-w-0 rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3">
            <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">Latest claim-record timestamp</div>
            <div className="mt-1 text-sm font-semibold text-slate-950">{compactDate(continuity.latest_record_at, presentation.formatTimestamp)}</div>
            <div className="mt-1 text-[11px] leading-5 text-slate-500">Basis: {titleCase(continuity.latest_record_timestamp_basis, "Not supplied")}</div>
          </div>
          <div className="min-w-0 rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3">
            <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">Latest snapshot generated</div>
            <div className="mt-1 text-sm font-semibold text-slate-950">{compactDate(continuity.latest_snapshot_generated_at, presentation.formatTimestamp)}</div>
            <div className="mt-1 text-[11px] leading-5 text-slate-500">Projection materialization time; not observation time</div>
          </div>
        </div>
        <div className="space-y-3 px-6 pb-6">
          {continuityGroupsByPillar.map((group) => {
            const pillar = pillarKey(group.pillar);
            const series = Array.isArray(group.series) ? group.series as ContinuitySeries[] : [];
            const expanded = expandedContinuityPillars.has(pillar);
            const observationCount = stringValue(group.observation_count, "Not supplied");
            const seriesCount = stringValue(group.series_count, "Not supplied");
            const currentCount = stringValue(group.current_version_count ?? group.current_observation_count, "Not supplied");
            const historicalCount = stringValue(group.historical_version_count ?? group.historical_observation_count, "Not supplied");
            return (
              <div key={pillar} className="overflow-hidden rounded-2xl border border-slate-200 bg-slate-50">
                <button
                  type="button"
                  onClick={() => setExpandedContinuityPillars((previous) => {
                    const next = new Set(previous);
                    if (next.has(pillar)) next.delete(pillar); else next.add(pillar);
                    return next;
                  })}
                  className="flex w-full items-center justify-between gap-4 px-4 py-4 text-left transition hover:bg-white"
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-slate-950">{displayPillar(pillar)}</span>
                      <span className="rounded-full border border-slate-200 bg-white px-2 py-1 text-[9px] font-semibold uppercase tracking-[0.1em] text-slate-600">{seriesCount} series</span>
                      <span className="rounded-full border border-slate-200 bg-white px-2 py-1 text-[9px] font-semibold uppercase tracking-[0.1em] text-slate-600">{observationCount} observations</span>
                    </div>
                    <div className="mt-1 text-[10px] leading-5 text-slate-500">Current versions: {currentCount} · Earlier versions: {historicalCount}</div>
                    <div className="text-[10px] leading-5 text-slate-500">Latest source observation: {compactDate(group.latest_observed_at, presentation.formatTimestamp)} · Latest claim-record timestamp: {compactDate(group.latest_record_at, presentation.formatTimestamp)} ({titleCase(group.latest_record_timestamp_basis, "Basis not supplied")}) · Snapshot: {compactDate(group.latest_snapshot_generated_at, presentation.formatTimestamp)}</div>
                  </div>
                  <span className="shrink-0 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">{expanded ? "Collapse" : "Expand"}</span>
                </button>
                {expanded ? (
                  <div className="border-t border-slate-200 bg-white p-3 sm:p-4">
                    <div className="space-y-3">
                      {series.map((item) => {
                        const latest = item.points[item.points.length - 1];
                        return (
                          <button
                            type="button"
                            key={`${item.pillar}:${item.seriesId}`}
                            onClick={() => setSelectedPillar(item.pillar)}
                            className="block w-full rounded-xl border border-slate-200 bg-slate-50 p-3 text-left transition hover:bg-white"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-3">
                              <div>
                                <div className="text-xs font-semibold text-slate-950">{item.seriesId}</div>
                                <div className="mt-1 text-[11px] font-medium uppercase tracking-[0.08em] text-slate-700">{item.connected ? "Version-linked progression" : "Independent claim root"}</div>
                              </div>
                              <div className="text-right text-[10px] leading-5 text-slate-500">
                                <div>Source observation: {compactDate(item.latestObservedAt, presentation.formatTimestamp)}</div>
                                <div>Claim-record timestamp: {compactDate(item.latestRecordAt, presentation.formatTimestamp)} · {titleCase(item.latestRecordTimestampBasis, "Basis not supplied")}</div>
                                <div>Snapshot generated: {compactDate(item.latestSnapshotGeneratedAt, presentation.formatTimestamp)}</div>
                              </div>
                            </div>
                            <div className="mt-3 flex flex-wrap items-center gap-2">
                              {item.points.map((point, index) => (
                                <div key={`${item.seriesId}:grouped:${point.version_number}:${index}`} className="flex items-center gap-2">
                                  <span className={`inline-flex max-w-full items-center gap-1 rounded-full border ${stateDotBorder(point.state)} bg-white px-2.5 py-1.5 text-[9px] font-semibold uppercase tracking-[0.08em] text-slate-700`}>
                                    <span className={`h-1.5 w-1.5 rounded-full ${stateDotClass(point.state)}`} />
                                    Version {stringValue(point.version_number, "—")} · {titleCase(point.state)}
                                  </span>
                                  {index < item.points.length - 1 ? <span className="text-slate-300">→</span> : null}
                                </div>
                              ))}
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ) : null}
              </div>
            );
          })}
          {!continuityGroupsByPillar.length ? (
            <div className="rounded-2xl border border-slate-200 bg-slate-50 px-4 py-10 text-center text-sm text-slate-500">No canonical claim-series history is currently supplied.</div>
          ) : null}
          {recordArray(continuity.unresolved_records).length ? (
            <details className="overflow-hidden rounded-2xl border border-amber-200 bg-amber-50/60">
              <summary className="flex cursor-pointer items-center justify-between gap-3 px-4 py-3 text-left">
                <span className="text-sm font-semibold text-amber-950">Unresolved claim/version records ({stringValue(continuity.unresolved_record_count, String(recordArray(continuity.unresolved_records).length))})</span>
                <span className="text-[10px] font-semibold uppercase tracking-[0.1em] text-amber-800">Inspect records</span>
              </summary>
              <div className="grid gap-2 border-t border-amber-200 p-3 sm:grid-cols-2">
                {recordArray(continuity.unresolved_records).map((item, index) => (
                  <div key={`${item.pillar}:${item.claim_id}:${item.version_number}:${index}`} className="rounded-xl border border-amber-200 bg-white p-3 text-[11px] leading-5 text-slate-600">
                    <div className="font-semibold text-slate-950">{displayPillar(item.pillar)} · Claim {stringValue(item.claim_id, 'Not supplied')} · Version {stringValue(item.version_number, 'Not supplied')}</div>
                    <div>Status: {titleCase(item.resolution_status ?? item.snapshot_state, 'Not supplied')}</div>
                    <div>Snapshot: {stringValue(item.snapshot_id, 'Not supplied')}</div>
                    <div>Reason: {stringValue(item.resolution_reason, 'Not supplied')}</div>
                  </div>
                ))}
              </div>
            </details>
          ) : null}
        </div>
      </section>
      <section className="overflow-hidden rounded-3xl border border-slate-800 bg-[#020617] text-white shadow-[0_24px_70px_-48px_rgba(15,23,42,0.9)]">
        <div className="border-b border-white/10 px-6 py-5 sm:px-7">
          <div className="flex flex-col gap-3 xl:flex-row xl:items-end xl:justify-between">
            <div>
              <div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-cyan-300">Institutional topology</div>
              <h2 className="mt-2 text-xl font-semibold">Cross-pillar dependency architecture</h2>
              <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-400">Institutional Trust is the synthesis node. Every lower pillar is a governed dependency. The graph expresses dependency/state relationships only; it does not infer causal influence.</p>
            </div>
            <div className="grid grid-cols-2 gap-x-3 gap-y-2 text-[8px] font-semibold uppercase tracking-[0.11em] text-slate-400 sm:grid-cols-4 xl:flex xl:flex-wrap xl:items-center xl:justify-end">
              {[
                ["Established", "bg-emerald-400"],
                ["Developing", "bg-sky-400"],
                ["Limited", "bg-amber-400"],
                ["Insufficient", "bg-rose-400"],
                ["Unavailable", "bg-slate-500"],
                ["Not established", "bg-slate-600"],
              ].map(([label, dotClass]) => (
                <span key={label} className="inline-flex items-center whitespace-nowrap">
                  <span className={`mr-1.5 inline-block h-2 w-2 rounded-full ${dotClass}`} />{label}
                </span>
              ))}
            </div>
          </div>
        </div>
        <div className="grid items-start gap-0 xl:grid-cols-[minmax(0,1.42fr)_minmax(340px,0.58fr)]">
          <div className="min-w-0 p-4 sm:p-6">
            <div className="relative w-full overflow-hidden rounded-2xl border border-white/10 bg-slate-950/90">
              <div className="absolute inset-0 opacity-30 [background-image:linear-gradient(rgba(148,163,184,0.08)_1px,transparent_1px),linear-gradient(90deg,rgba(148,163,184,0.08)_1px,transparent_1px)] [background-size:28px_28px]" />
              <svg viewBox="0 0 840 568" className="relative block h-auto w-full aspect-[840/568]" role="img" aria-label="Cross-pillar dependency architecture" preserveAspectRatio="xMidYMid meet" onClick={() => setSelectedPillar(null)}>
                <defs>
                  <filter id="ti17-shadow" x="-50%" y="-50%" width="200%" height="200%"><feDropShadow dx="0" dy="9" stdDeviation="10" floodColor="#000" floodOpacity="0.35" /></filter>
                  <linearGradient id="ti17-hub" x1="0" x2="1"><stop offset="0%" stopColor="#020617" /><stop offset="100%" stopColor="#0f172a" /></linearGradient>
                </defs>
                {graphEdges.map((edge, index) => {
                  const target = pillarKey(edge.target);
                  const position = NODE_POSITIONS[target];
                  if (!position) return null;
                  const targetRow = pillars.find((row) => pillarKey(pick(row, "pillar", "name")) === target);
                  const targetColor = statusColor(pick(targetRow, "pillar_posture", "posture", "state"));
                  const selectedEdge = selectedPillar === target;
                  const isHovered = hoveredEdgeTarget === target;
                  return (
                    <g key={`${target}-${index}`}>
                      {/* The visible stroke never participates in hit testing. A separate,
                          constant-width transparent target prevents hover-width feedback. */}
                      <line
                        x1="420" y1="315" x2={position.x} y2={position.y}
                        stroke={targetColor}
                        strokeWidth={isHovered || selectedEdge ? 4 : 1.8}
                        strokeOpacity={selectedPillar && !selectedEdge && !isHovered ? 0.18 : isHovered ? 1 : 0.72}
                        strokeLinecap="round"
                        pointerEvents="none"
                      />
                      <line
                        x1="420" y1="315" x2={position.x} y2={position.y}
                        stroke="transparent"
                        strokeWidth="18"
                        strokeLinecap="round"
                        pointerEvents="stroke"
                        vectorEffect="non-scaling-stroke"
                        className="cursor-pointer"
                        onPointerEnter={() => setHoveredEdgeTarget(target)}
                        onPointerLeave={() => setHoveredEdgeTarget((current) => current === target ? null : current)}
                      />
                    </g>
                  );
                })}
                <g filter="url(#ti17-shadow)">
                  <rect x="318" y="275" width="204" height="82" rx="22" fill="url(#ti17-hub)" stroke="#22d3ee" strokeOpacity="0.55" />
                  <text x="420" y="308" textAnchor="middle" fill="#fff" fontSize="15" fontWeight="700">Institutional Trust</text>
                  <text x="420" y="329" textAnchor="middle" fill="#94a3b8" fontSize="10">Institutional synthesis</text>
                </g>
                {(graphPillarNodes.length ? graphPillarNodes : pillars).map((nodeOrPillar) => {
                  const key = pillarKey(pick(nodeOrPillar, "pillar", "id", "name"));
                  if (!nodeSet.has(key)) return null;
                  const pillar = pillars.find((item) => pillarKey(pick(item, "pillar", "name")) === key) ?? nodeOrPillar;
                  const position = NODE_POSITIONS[key];
                  if (!position) return null;
                  const posture = pick(pillar, "pillar_posture", "posture", "state");
                  return <GraphNode
                    key={key}
                    pillar={key}
                    posture={posture}
                    position={position}
                    selected={selectedPillar === key}
                    onClick={() => setSelectedPillar(key)}
                    onHoverStart={() => setHoveredPillar(key)}
                    onHoverEnd={() => setHoveredPillar(null)}
                  />;
                })}
              </svg>
            </div>
          </div>
          <div className="flex h-full min-h-0 flex-col border-t border-white/10 p-5 xl:border-l xl:border-t-0 sm:p-6">
            <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-cyan-300">Topology status</div>
            <div className="mt-2 text-2xl font-semibold text-white">{hasExplicitEdges ? `${graphEdges.length} explicit canonical dependencies` : "No dependency topology supplied"}</div>
            <p className="mt-2 text-xs leading-5 text-slate-400">{hasExplicitEdges ? "Edges express explicit Institutional Trust → pillar dependencies; no pillar-to-pillar or causal influence is inferred." : "The projection supplies the pillar set but no dependency edges. No links are inferred."}</p>
            <div className="mt-4 h-[164px] overflow-y-auto rounded-2xl border border-cyan-400/20 bg-cyan-400/[0.06] p-4">
              <div className="text-[9px] font-semibold uppercase tracking-[0.17em] text-cyan-300">Governed context</div>
              {(hoveredPillar || hoveredEdgeTarget) ? (
                hoveredEdgeTarget ? (
                  (() => {
                    const edge = graphEdges.find((item) => pillarKey(item.target) === hoveredEdgeTarget) ?? {};
                    return <div className="mt-2 space-y-2 text-xs text-slate-200">
                      <div className="font-semibold">{displayPillar(hoveredEdgeTarget)} ← Institutional Trust</div>
                      <div className="grid grid-cols-2 gap-2 text-[10px] text-slate-400">
                        <span>Relationship: <b className="text-slate-200">Explicit dependency</b></span>
                        <span>Basis: <b className="text-slate-200">Canonical projection</b></span>
                        <span>Posture: <b className="text-slate-200">{statusText(edge.pillar_state)}</b></span>
                        <span>Dependency health: <b className="text-slate-200">{titleCase(edge.dependency_health)}</b></span>
                        <span>Projection availability: <b className="text-slate-200">{titleCase(edge.snapshot_state)}</b></span>
                        <span>Verification: <b className="text-slate-200">{titleCase(edge.verification_band || edge.verification_state)}</b></span>
                        <span>Causal inference: <b className="text-slate-200">Not performed</b></span>
                      </div>
                    </div>;
                  })()
                ) : (
                  (() => {
                    const item = pillars.find((row) => pillarKey(pick(row, "pillar", "name")) === hoveredPillar);
                    return item ? (
                      <div className="mt-2 space-y-2 text-xs text-slate-200">
                        <div className="font-semibold">{displayPillar(hoveredPillar)}</div>
                        <div className="grid grid-cols-2 gap-2 text-[10px] text-slate-400">
                          <span>Posture: <b className="text-slate-200">{statusText(pick(item, "pillar_posture", "posture", "state"))}</b></span>
                          <span>Lifecycle: <b className="text-slate-200">{titleCase(item.lifecycle)}</b></span>
                          <span>Verification: <b className="text-slate-200">{titleCase(item.verification_band || item.verification_state)}</b></span>
                          <span>Dependency health: <b className="text-slate-200">{titleCase(item.dependency_health)}</b></span>
                          <span>Projection availability: <b className="text-slate-200">{titleCase(item.snapshot_state)}</b></span>
                          <span>Coverage: <b className="text-slate-200">{titleCase(item.coverage_state)}</b></span>
                          <span>Revalidation: <b className="text-slate-200">{titleCase(item.revalidation_state)}</b></span>
                        </div>
                      </div>
                    ) : null;
                  })()
                )
              ) : (
                <div className="mt-2 text-[10px] leading-5 text-slate-400">Hover a pillar or dependency edge for governed context. Click a pillar to pin inspection; click the center or empty graph space to release it.</div>
              )}
            </div>
            <div className="mt-4 max-h-[290px] flex-1 space-y-2 overflow-auto pr-1">
              {PILLAR_ORDER.map((pillar) => {
                const item = pillars.find((row) => pillarKey(pick(row, "pillar", "name")) === pillar);
                const posture = item ? pick(item, "pillar_posture", "posture", "state") : undefined;
                const selectedState = selectedPillar === pillar;
                return (
                  <button key={pillar} onClick={() => setSelectedPillar(pillar)} className={`flex w-full items-center justify-between rounded-xl border px-3 py-2 text-left transition ${selectedState ? "border-cyan-400/70 bg-cyan-400/10" : "border-white/10 bg-white/[0.03] hover:bg-white/[0.06]"}`}>
                    <span className="text-xs font-medium text-slate-200">{displayPillar(pillar)}</span>
                    <span className="text-[10px] font-semibold uppercase tracking-[0.1em]" style={{ color: statusColor(posture) }}>{statusText(posture)}</span>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </section>
      {selected ? (
        <section className="overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-[0_20px_55px_-46px_rgba(15,23,42,0.7)]">
          <div className="border-b border-slate-200 px-6 py-5 sm:px-7">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-slate-500">Selected pillar inspection</div>
                <div className="mt-1 flex flex-wrap items-center gap-3"><h2 className="text-xl font-semibold text-slate-950">{displayPillar(pick(selected, "pillar", "name"))}</h2><StateBadge value={pick(selected, "pillar_posture", "posture", "state")} /></div>
              </div>
              <div className="text-right"><div className="text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">Selected canonical dependency claim/version</div><div className="mt-1 text-sm font-semibold text-slate-950">Claim #{stringValue(selected.claim_id, "Not supplied")} · Version {stringValue(selected.version_number, "—")}</div><div className="mt-1 text-[10px] text-slate-500">Pillar-wide claim population is shown separately in continuity.</div></div>
            </div>
          </div>
          <div className="grid gap-3 p-6 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-7">
            <FieldCard label="Posture" value={titleCase(pick(selected, "pillar_posture", "posture", "state"))} />
            <FieldCard label="Lifecycle" value={titleCase(selected.lifecycle)} />
            <FieldCard label="Verification" value={titleCase(pick(selected, "verification_state", "verification"))} />
            <FieldCard label="Verification band" value={titleCase(selected.verification_band)} />
            <FieldCard label="Analytics availability" value={titleCase(selected.analytics_state ?? (selected.analytics_materialized === true ? "AVAILABLE" : "UNAVAILABLE"))} />
            <FieldCard label="Dependency health" value={titleCase(selected.dependency_health, "Not supplied")} />
            <FieldCard label="Projection availability" value={titleCase(selected.projection_availability ?? selected.snapshot_state, "Not supplied")} />
            <FieldCard label="Source freshness" value={titleCase(selected.source_freshness_state, "Not supplied")} />
            <FieldCard label="Coverage" value={titleCase(selected.coverage_state)} />
            <FieldCard label="Claim authority requirement" value={titleCase(selected.authority_state)} />
            <FieldCard label="Revalidation" value={titleCase(selected.revalidation_state)} />
            <FieldCard label="Snapshot generated" value={compactDate(pick(selected, "snapshot_generated_at", "generated_at"), presentation.formatTimestamp)} />
            <FieldCard label="Snapshot" value={stringValue(selected.snapshot_id, "Not supplied")} className="xl:col-span-2" />
            <FieldCard label="Certificate" value={stringValue(selected.certificate_id, "Not supplied")} className="xl:col-span-2" />
          </div>
          <div className="border-t border-slate-200 px-6 py-4 sm:px-7">
            <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">Provenance</div>
            <div className="mt-2 grid gap-2 text-[11px] text-slate-600 sm:grid-cols-2 lg:grid-cols-4">
              <span>Claim state: <b className="text-slate-900">Claim Operations</b></span>
              <span>Verification: <b className="text-slate-900">TVS</b></span>
              <span>Analytics: <b className="text-slate-900">DAS / TPS</b></span>
              <span>Temporal: <b className="text-slate-900">Temporal Trust</b></span>
            </div>
          </div>
          {selectedContinuitySeries.length ? (
            <div className="border-t border-slate-200 px-5 py-5 sm:px-7">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="text-[11px] font-bold uppercase tracking-[0.15em] text-slate-700">Claim-series continuity</div>
                  <h3 className="mt-1 text-lg font-semibold text-slate-950">Selected pillar claim/version register</h3>
                  <p className="mt-1 max-w-3xl text-[13px] leading-6 text-slate-700">Each canonical series is shown separately. Only explicitly linked revisions share a series; independent claim roots are never joined. Source observation time, claim-record chronology and snapshot generation remain distinct.</p>
                </div>
                <div className="flex flex-wrap gap-2 text-[11px] font-bold uppercase tracking-[0.06em] text-slate-800">
                  <span className="rounded-lg border border-slate-300 bg-slate-100 px-3 py-1.5">{selectedContinuitySeries.length} series</span>
                  <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1">{selectedContinuitySeries.reduce((total, item) => total + item.points.length, 0)} version records</span>
                  <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1">{selectedContinuitySeries.filter((item) => item.connected).length} linked series</span>
                  <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1">{selectedContinuitySeries.filter((item) => !item.connected).length} independent roots</span>
                </div>
              </div>
              <div className="mt-4 overflow-hidden rounded-xl border border-slate-200 bg-white">
                <div className="hidden items-center gap-3 border-b border-slate-300 bg-slate-100 px-4 py-3 text-[10px] font-bold uppercase tracking-[0.1em] text-slate-700 xl:grid xl:grid-cols-[minmax(115px,0.9fr)_minmax(170px,1.25fr)_minmax(150px,1fr)_minmax(160px,1.05fr)_minmax(190px,1.2fr)]">
                  <div>Canonical series</div><div>Claim / version</div><div>Source observation</div><div>Claim record</div><div>Snapshot projection</div>
                </div>
                <div className="divide-y divide-slate-200">
                  {selectedContinuitySeries.map((series) => (
                    <section key={series.seriesId} className="min-w-0">
                      <div className="flex flex-wrap items-center justify-between gap-2 bg-slate-100 px-4 py-3">
                        <div className="flex min-w-0 flex-wrap items-center gap-2">
                          <span className="text-sm font-bold text-slate-950">{series.connected ? `Series root ${series.seriesId}` : `Independent claim root ${series.seriesId}`}</span>
                          <span className={`rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.06em] ${series.connected ? 'border-sky-200 bg-sky-50 text-sky-800' : 'border-slate-200 bg-white text-slate-600'}`}>{series.connected ? 'Explicit version lineage' : 'Independent root'}</span>
                        </div>
                        <span className="text-xs font-semibold text-slate-700">{series.points.length} version record{series.points.length === 1 ? '' : 's'}</span>
                      </div>
                      <div className="divide-y divide-slate-100">
                        {series.points.map((point, index) => (
                          <div key={`${series.seriesId}:${point.claim_id}:${point.version_number}:${index}`} className="grid min-w-0 grid-cols-1 gap-3 p-4 sm:grid-cols-2 xl:grid-cols-[minmax(115px,0.9fr)_minmax(170px,1.25fr)_minmax(150px,1fr)_minmax(160px,1.05fr)_minmax(190px,1.2fr)]">
                            <div className="min-w-0">
                              <div className="text-[10px] font-bold uppercase tracking-[0.1em] text-slate-700 xl:hidden">Canonical series</div>
                              <div className="mt-1 text-[13px] font-bold text-slate-950">{series.connected ? `Version ${stringValue(point.version_number, '—')} in linked series` : `Root ${stringValue(point.claim_id, series.seriesId)}`}</div>
                              <div className="mt-1 text-[11px] font-medium text-slate-700">{titleCase(point.lineage_class, series.connected ? 'Version lineage' : 'Independent claim series')}</div>
                            </div>
                            <div className="min-w-0">
                              <div className="text-[10px] font-bold uppercase tracking-[0.1em] text-slate-700 xl:hidden">Claim / version</div>
                              <div className="mt-1 break-words text-[13px] font-bold text-slate-950">{stringValue(point.claim_name, `Claim ${stringValue(point.claim_id, 'Not supplied')}`)}</div>
                              <div className="mt-1 text-xs leading-5 text-slate-800">Claim {stringValue(point.claim_id, 'Not supplied')} · Version {stringValue(point.version_number, 'Not supplied')}</div>
                              <div className="mt-1 flex flex-wrap items-center gap-1.5">
                                <span className={`rounded-md border px-2.5 py-1 text-[10px] font-bold uppercase ${stateDotBorder(point.state)} text-slate-700`}>{titleCase(point.state)}</span>
                                <span className="text-[11px] font-medium text-slate-700">{titleCase(point.lifecycle, 'Lifecycle not supplied')} · {titleCase(point.snapshot_state, 'Projection not supplied')}</span>
                              </div>
                            </div>
                            <div className="min-w-0">
                              <div className="text-[10px] font-bold uppercase tracking-[0.1em] text-slate-700 xl:hidden">Source observation</div>
                              <div className="mt-1 text-[13px] font-bold text-slate-950">{compactDate(point.observation_timestamp ?? point.timestamp, presentation.formatTimestamp)}</div>
                              <div className="mt-1 text-[11px] leading-5 text-slate-700">Basis: {titleCase(point.timestamp_basis, 'Not supplied')}</div>
                            </div>
                            <div className="min-w-0">
                              <div className="text-[10px] font-bold uppercase tracking-[0.1em] text-slate-700 xl:hidden">Claim record</div>
                              <div className="mt-1 text-[13px] font-bold text-slate-950">{compactDate(point.record_timestamp, presentation.formatTimestamp)}</div>
                              <div className="mt-1 text-[11px] leading-5 text-slate-700">Basis: {titleCase(point.record_timestamp_basis, 'Not supplied')}</div>
                            </div>
                            <div className="min-w-0">
                              <div className="text-[10px] font-bold uppercase tracking-[0.1em] text-slate-700 xl:hidden">Snapshot projection</div>
                              <div className="mt-1 text-[13px] font-bold text-slate-950">{compactDate(point.projection_generated_at, presentation.formatTimestamp)}</div>
                              <div className="mt-1 break-all text-[11px] leading-5 text-slate-700">{stringValue(point.snapshot_id, 'Snapshot ID not supplied')}</div>
                            </div>
                            <details className="min-w-0 rounded-xl border border-slate-300 bg-slate-50 px-4 py-3 sm:col-span-2 xl:col-span-5">
                              <summary className="cursor-pointer text-xs font-bold text-slate-800">Additional claim lifecycle timestamps and resolution context</summary>
                              <div className="mt-3 grid gap-x-4 gap-y-2 text-xs leading-5 text-slate-800 sm:grid-cols-2 xl:grid-cols-3">
                                <div>Claim effective at: <b className="font-bold text-slate-950">{compactDate(point.claim_effective_at, presentation.formatTimestamp)}</b></div>
                                <div>Claim created at: <b className="font-bold text-slate-950">{compactDate(point.claim_created_at, presentation.formatTimestamp)}</b></div>
                                <div>Claim updated at: <b className="font-bold text-slate-950">{compactDate(point.claim_updated_at, presentation.formatTimestamp)}</b></div>
                                <div>Claim verified at: <b className="font-bold text-slate-950">{compactDate(point.claim_verified_at, presentation.formatTimestamp)}</b></div>
                                <div>Claim published at: <b className="font-bold text-slate-950">{compactDate(point.claim_published_at, presentation.formatTimestamp)}</b></div>
                                <div>Claim locked at: <b className="font-bold text-slate-950">{compactDate(point.claim_locked_at, presentation.formatTimestamp)}</b></div>
                                {point.resolution_reason ? <div className="sm:col-span-2 xl:col-span-3">Resolution reason: <b className="font-bold text-slate-950">{stringValue(point.resolution_reason)}</b></div> : null}
                              </div>
                            </details>
                          </div>
                        ))}
                      </div>
                    </section>
                  ))}
                </div>
              </div>
            </div>
          ) : null}
          <div className="border-t border-slate-200 px-6 py-5 sm:px-7">
            <TrustIntelligenceAnalyticalProfile
              workspaceId={workspaceId}
              pillar={pillarKey(pick(selected, "pillar", "name"))}
              profile={selectedAnalyticalProfile}
            />
          </div>
        </section>
      ) : null}
      <section className="overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-[0_20px_55px_-46px_rgba(15,23,42,0.65)]">
        <div className="border-b border-slate-200 px-6 py-5 sm:px-7">
          <div className="text-[11px] font-bold uppercase tracking-[0.17em] text-slate-700">Governed pillar matrix</div>
          <h2 className="mt-1 text-xl font-semibold text-slate-950">Eleven-pillar state matrix</h2>
          <p className="mt-1 text-[13px] leading-6 text-slate-700">Direct comparison of canonical state dimensions. Dependency health, projection availability and source freshness remain separate; specialist domains retain ownership of lifecycle, verification, analytics and temporal state.</p>
        </div>
        <div className="space-y-2 p-4 sm:p-5">
          <div className="hidden items-center gap-2 px-3 pb-1 text-[10px] font-bold uppercase tracking-[0.1em] text-slate-700 lg:grid lg:grid-cols-[minmax(120px,1.05fr)_minmax(0,1fr)_minmax(0,1.12fr)_minmax(0,1.18fr)_minmax(0,1fr)_minmax(0,1.3fr)]">
            <div>Pillar</div><div>Institutional state</div><div>Verification & analytics</div><div>Dependency & projection</div><div>Evidence & coverage</div><div>Governance & temporal</div>
          </div>
          <div className="space-y-2">
            {pillars.map((pillar) => {
              const key = pillarKey(pick(pillar, "pillar", "name"));
              const active = selectedPillar === key;
              return (
                <button
                  type="button"
                  key={key}
                  onClick={() => setSelectedPillar(key)}
                  aria-pressed={active}
                  className={`grid w-full min-w-0 grid-cols-2 gap-2 rounded-xl border p-3 text-left shadow-sm transition sm:grid-cols-3 lg:grid-cols-[minmax(120px,1.05fr)_minmax(0,1fr)_minmax(0,1.12fr)_minmax(0,1.18fr)_minmax(0,1fr)_minmax(0,1.3fr)] ${active ? "border-cyan-400 bg-cyan-50 ring-2 ring-cyan-100 shadow-md" : "border-slate-300 bg-white hover:border-slate-400 hover:bg-slate-50"}`}
                >
                  <div className="col-span-2 flex min-w-0 items-center justify-between gap-2 sm:col-span-3 lg:col-span-1">
                    <div className="min-w-0">
                      <div className="text-sm font-bold text-slate-950">{displayPillar(key)}</div>
                      <div className="mt-1 text-[10px] font-bold uppercase tracking-[0.1em] text-slate-700">{active ? "Selected pillar" : "Inspect pillar"}</div>
                    </div>
                  </div>
                  <MatrixStackCell label="Institutional state" items={[
                    { label: "Posture", value: pick(pillar, "pillar_posture", "posture", "state"), badge: true },
                    { label: "Lifecycle", value: pillar.lifecycle },
                  ]} />
                  <MatrixStackCell label="Verification & analytics" items={[
                    { label: "Verification", value: pick(pillar, "verification_state", "verification"), badge: true },
                    { label: "Analytics", value: pillar.analytics_state ?? (pillar.analytics_materialized === true ? "AVAILABLE" : "UNAVAILABLE") },
                  ]} />
                  <MatrixStackCell label="Dependency & projection" items={[
                    { label: "Dependency health", value: pillar.dependency_health, badge: true },
                    { label: "Projection availability", value: pillar.projection_availability ?? pillar.snapshot_state },
                  ]} />
                  <MatrixStackCell label="Evidence & coverage" items={[
                    { label: "Source freshness", value: pillar.source_freshness_state },
                    { label: "Coverage", value: pillar.coverage_state },
                  ]} />
                  <MatrixStackCell label="Governance & temporal" items={[
                    { label: "Claim authority", value: pillar.authority_state },
                    { label: "Revalidation", value: pillar.revalidation_state },
                    { label: "Snapshot generated", value: compactDate(pick(pillar, "snapshot_generated_at", "generated_at"), presentation.formatTimestamp) },
                  ]} />
                </button>
              );
            })}
          </div>
          <div className="pt-2 text-xs font-medium leading-5 text-slate-700">All eleven canonical dimensions remain visible in grouped cells. The matrix reflows from two-column cards to a six-column desktop layout; it does not require horizontal scrolling.</div>
        </div>
      </section>
      <section className="grid gap-5 xl:grid-cols-2">
        <SectionCard title="Dependency and relationship semantics" description="Separate what is explicitly governed from what the interface is prohibited from inferring.">
          <div className="grid gap-3 sm:grid-cols-2">
            <FieldCard label="Dependency topology" value={hasExplicitEdges ? `${graphEdges.length} explicit institutional trust → pillar edges` : "Not supplied"} />
            <FieldCard label="Pillar-to-pillar relationships" value={relationships.length ? `${relationships.length} explicit relationships` : "Not supplied"} />
            <FieldCard label="Causal inference" value="Not performed" />
            <FieldCard label="Claim succession inference" value="Not performed" />
          </div>
          <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs leading-5 text-slate-600">
            The dependency graph is authoritative TI topology. Absence of pillar-to-pillar relationships does not become a reason to invent them.
          </div>
        </SectionCard>
        <SectionCard title="Governance boundary" description="This is a synthesis surface, not a replacement for specialist truth owners.">
          <div className="grid gap-3 sm:grid-cols-2">
            <FieldCard label="Projection owner" value="Institutional Trust" />
            <FieldCard label="Lower-pillar truth owner" value="Specialist pillar domains" />
            <FieldCard label="Verification owner" value="TVS" />
            <FieldCard label="Analytics owner" value="DAS / TPS" />
            <FieldCard label="Temporal owner" value="Temporal Trust" />
            <FieldCard label="Institutional posture" value="Institutional State" />
          </div>
        </SectionCard>
      </section>
      <RelianceLimitationRegister items={data.reliance_limitation_register} fallback={data.limitations} />
    </div>
  );
}
