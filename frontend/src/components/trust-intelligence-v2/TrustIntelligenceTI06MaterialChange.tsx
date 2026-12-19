"use client";

import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";
import EventIntelligenceRegister from "./EventIntelligenceRegister";
import EventIdentityAdjudications from "./EventIdentityAdjudications";

import { useEffect, useMemo, useState } from "react";
import {
  api,
  type TrustIntelligenceAnalyticalHistoryResponse,
  type TrustIntelligenceSubdomainSlug,
  type TrustIntelligenceTemporalEventsResponse,
} from "@/lib/api";
import {
  DefinitionGrid,
  EmptyState,
  Field,
  KeyValueTable,
  MetricCard,
  SectionCard,
  StateBadge,
} from "./TrustIntelligencePrimitives";

type Row = Record<string, unknown>;
type Metric = Row & {
  key: string;
  owner: string;
  label?: string;
  claim_type?: unknown;
  claim_types?: unknown;
  claim_name?: unknown;
  claim_names?: unknown;
  source_system_id?: unknown;
  source_schema_version?: unknown;
  metric_definition_id?: unknown;
  native_key?: unknown;
  source_metric_key?: unknown;
  mapping_status?: unknown;
  claim_disposition?: unknown;
  claim_dispositions?: unknown;
  scope_status?: unknown;
  scope_eligible?: unknown;
  value_disclosed?: unknown;
  eligible_for_claim?: unknown;
  source_reported_not_independently_verified?: unknown;
  source_evidence_record_count?: unknown;
  disclosed_source_record_count?: unknown;
  withheld_source_record_count?: unknown;
  scope_eligible_source_record_count?: unknown;
  claim_eligible_source_record_count?: unknown;
  diagnostic_graphable_source_record_count?: unknown;
  mapping_statuses?: unknown;
  observed_claim_versions?: unknown;
};
type EventRow = Row & {
  event_id?: unknown;
  event_type?: unknown;
  materiality?: unknown;
  observed_at?: unknown;
  effective_at?: unknown;
};
type HistoryPoint = Row & {
  timestamp?: unknown;
  observed_at?: unknown;
  effective_at?: unknown;
  value?: unknown;
  claim_id?: unknown;
  root_claim_id?: unknown;
  version_number?: unknown;
  unit?: unknown;
  display_unit?: unknown;
  currency_code?: unknown;
};
type HistorySeries = Row & {
  series_id?: unknown;
  points?: HistoryPoint[];
  comparable?: boolean;
  connected?: boolean;
  native_series?: boolean;
  native_series_group?: string;
  native_source_claim_id?: unknown;
  native_source_version_number?: unknown;
  lineage_class?: unknown;
  comparability_status?: unknown;
};
type ComparablePair = {
  series: HistorySeries;
  previous: HistoryPoint;
  current: HistoryPoint;
  previousValue: number;
  currentValue: number;
  delta: number;
  elapsedMs: number;
  pairId: string;
  pairOrdinal: number;
};
type SeriesDiagnostic = {
  series: HistorySeries;
  numericPoints: HistoryPoint[];
  eligible: boolean;
  reason: string;
};

const SUBDOMAIN: TrustIntelligenceSubdomainSlug = "material-change";
const PILLARS = [
  ["IDENTITY", "Identity"],
  ["INFRASTRUCTURE", "Infrastructure"],
  ["FINANCIAL", "Financial"],
  ["TRADING", "Trading"],
  ["RISK", "Risk"],
  ["GOVERNANCE", "Governance"],
  ["DUE_DILIGENCE", "Due Diligence"],
  ["TRANSPARENCY", "Transparency"],
  ["INTEGRITY", "Integrity"],
  ["COMPLIANCE", "Compliance"],
  ["REPUTATION", "Reputation"],
] as const;
const WINDOWS = [
  { label: "All history", value: "all" },
  { label: "90 days", value: "90" },
  { label: "30 days", value: "30" },
] as const;

function record(value: unknown): Row {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as Row)
    : {};
}

function list(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function safeText(value: unknown, fallback = "Not established"): string {
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    const candidate = String(value).trim();
    if (candidate && candidate !== "[object Object]") return candidate;
  }
  return fallback;
}

function normalized(value: unknown): string {
  return safeText(value, "").trim().toUpperCase().replace(/[\s-]+/g, "_");
}

/** Convert source enums and machine keys to readable UI labels without changing stored values. */
function humanLabel(value: unknown, fallback = "Not established"): string {
  const raw = safeText(value, "")
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (!raw) return fallback;
  const acronyms = new Set(["API", "DAS", "EAT", "EUR", "GBP", "ID", "JSON", "TTL", "TPS", "TVS", "UCS", "USD", "UTC"]);
  return raw.split(" ").map((part) => {
    const upper = part.toUpperCase();
    if (acronyms.has(upper)) return upper;
    if (/^\d+$/.test(part)) return part;
    return part.charAt(0).toUpperCase() + part.slice(1).toLowerCase();
  }).join(" ");
}

function displaySeriesName(series: HistorySeries): string {
  const group = humanLabel(series.native_series_group ?? series.series_id, "Source series");
  if (series.native_series === true) {
    const claimId = safeText(series.native_source_claim_id, "");
    return claimId ? `Claim ${claimId} · ${group}` : group;
  }
  return humanLabel(series.series_id, "Source series");
}

function humanizeDisplayValue(value: unknown, depth = 0): unknown {
  if (typeof value === "string") {
    if (value.startsWith("tevt:") || /^https?:\/\//i.test(value) || /^[a-f0-9]{32,}$/i.test(value)) return value;
    return /[A-Z0-9]+(?:_[A-Z0-9]+)+/.test(value) || value.includes("_") ? humanLabel(value, value) : value;
  }
  if (Array.isArray(value)) return value.map((item) => humanizeDisplayValue(item, depth + 1));
  if (value && typeof value === "object" && depth < 4) {
    return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([key, item]) => [key, humanizeDisplayValue(item, depth + 1)]));
  }
  return value;
}

function finiteNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() && Number.isFinite(Number(value))) {
    return Number(value);
  }
  return null;
}

function timestampOf(value: Row): number | null {
  const raw =
    value.timestamp ??
    value.observed_at ??
    value.effective_at ??
    value.time ??
    value.date ??
    value.period_end ??
    value.period_start ??
    value.generated_at;
  if (raw === null || raw === undefined || raw === "") return null;
  const parsed = typeof raw === "number" ? raw : Date.parse(String(raw));
  return Number.isFinite(parsed) ? parsed : null;
}



function formatElapsed(milliseconds: number): string {
  if (!Number.isFinite(milliseconds) || milliseconds < 0) return "Elapsed time not established";
  const minutes = Math.floor(milliseconds / 60_000);
  const hours = Math.floor(minutes / 60);
  const days = Math.floor(hours / 24);
  if (days >= 1) return `${days.toLocaleString("en-US")} day${days === 1 ? "" : "s"}`;
  if (hours >= 1) return `${hours} hour${hours === 1 ? "" : "s"}`;
  if (minutes >= 1) return `${minutes} minute${minutes === 1 ? "" : "s"}`;
  return "Less than one minute";
}

function metricId(metric: Metric): string {
  return `${metric.owner}::${metric.key}`;
}

function metricClaimTypes(metric: Metric): string[] {
  const declared = Array.isArray(metric.claim_types) ? metric.claim_types : [];
  const values = declared.length ? declared : [metric.claim_type];
  return [...new Set(values.map((value) => safeText(value, "").trim().toUpperCase()).filter(Boolean))].sort();
}

function metricClaimTypeLabel(metric: Metric): string {
  const values = metricClaimTypes(metric);
  return values.length ? values.map((value) => humanLabel(value)).join(" / ") : "Claim type not established";
}

function metricOwnerGroupLabel(owner: string, count: number): string {
  if (owner === "IEC") return `IEC · Source-reported metrics (${count})`;
  if (owner === "TPS") return `TPS · Trading Performance System (${count})`;
  if (owner === "DAS") return `DAS · Domain Analytics System (${count})`;
  return `${humanLabel(owner)} (${count})`;
}

function metricOptionLabel(metric: Metric): string {
  const title = humanLabel(metric.label ?? metric.native_key ?? metric.key, "Metric");
  const claimType = metricClaimTypeLabel(metric);
  if (normalized(metric.owner) === "IEC") {
    const source = safeText(metric.source_system_id, "Source not identified");
    const withheld = finiteNumber(metric.withheld_source_record_count) ?? 0;
    const total = finiteNumber(metric.source_evidence_record_count) ?? 0;
    const disclosure = total > 0 && withheld === total ? " · Values withheld" : "";
    return `${title} · ${claimType} · ${source}${disclosure}`;
  }
  return `${title} · ${claimType}`;
}

function metricOwnerCount(catalog: Metric[], owner: string): number {
  return catalog.filter((metric) => normalized(metric.owner) === owner).length;
}

function metricIdentity(event: EventRow): string {
  const metadata = record(event.metadata);
  return safeText(
    event.metric_key ??
      event.metric ??
      event.analytical_metric ??
      event.output_key ??
      metadata.metric_key ??
      metadata.metric ??
      metadata.analytical_metric ??
      metadata.output_key,
    "",
  );
}

function sourceOf(event: EventRow): string {
  const metadata = record(event.metadata);
  return safeText(
    event.source_domain ??
      event.source_system ??
      event.source_type ??
      event.source ??
      metadata.source_domain ??
      metadata.source_system ??
      metadata.source_type,
    "Unknown source",
  );
}

function eventPillars(event: EventRow): string[] {
  const metadata = record(event.metadata);
  const resolution = record(metadata.temporal_resolution);
  const values = [
    ...list(event.affected_pillars),
    ...list(resolution.affected_pillars),
    ...list(metadata.affected_pillars),
  ];
  return [...new Set(values.map((value) => normalized(value)).filter(Boolean))];
}

function unitSignature(point: HistoryPoint, allowUnspecifiedNativeCurrency = false): string | null {
  const unit = safeText(
    point.unit ?? point.display_unit ?? point.unit_label ?? point.unit_symbol ?? point.measure_unit,
    "",
  ).trim();
  const code = safeText(point.currency_code ?? point.denomination ?? point.currency, "")
    .trim()
    .toUpperCase();
  const canonical = normalized(point.measurement_dimension ?? point.quantity_kind ?? point.unit);
  const scale = finiteNumber(point.display_scale) ?? 1;
  if (/^[A-Z]{3}$/.test(code)) return `CURRENCY:${code}:SCALE=${scale}`;
  if (/CURRENCY|MONEY|MONETARY/.test(`${canonical} ${normalized(unit)}`)) {
    // A native series can be compared against itself when the source contract
    // consistently identifies a monetary quantity, even if the ISO code is
    // absent. That does not establish comparability with another series.
    return allowUnspecifiedNativeCurrency ? `CURRENCY:UNSPECIFIED:SCALE=${scale}` : null;
  }
  if (!unit && !canonical) return null;
  if (/RATIO|MULTIPLE|DIMENSIONLESS/.test(`${canonical} ${normalized(unit)}`) || unit === "×" || unit.toUpperCase() === "X") {
    return `RATIO:SCALE=${scale}`;
  }
  if (/RATE_PER_TIME|RATE_PER_SECOND/.test(`${canonical} ${normalized(unit)}`) || unit === "%/s") {
    return `RATE_PER_TIME:SCALE=${scale}`;
  }
  if (unit === "%" || canonical === "RATE" || /PERCENT|PROPORTION/.test(`${canonical} ${normalized(unit)}`)) {
    return `RATE:SCALE=${scale}`;
  }
  return `${canonical || normalized(unit)}:SCALE=${scale}`;
}

function unitLabel(point: HistoryPoint | Metric): string {
  const code = safeText(point.currency_code ?? point.denomination ?? point.currency, "")
    .trim()
    .toUpperCase();
  if (/^[A-Z]{3}$/.test(code)) return code;
  const unit = safeText(
    point.display_unit ?? point.unit_symbol ?? point.unit_label ?? point.measure_unit ?? point.unit,
    "",
  );
  const canonical = normalized(point.measurement_dimension ?? point.quantity_kind ?? point.unit ?? unit);
  if (/CURRENCY|MONEY|MONETARY/.test(`${canonical} ${normalized(unit)}`)) {
    return "Currency · denomination not established";
  }
  if (["RATIO", "MULTIPLE", "DIMENSIONLESS"].includes(canonical) || unit === "×" || unit.toUpperCase() === "X") {
    return "×";
  }
  if (canonical === "RATE" || unit === "%") return "%";
  if (canonical === "RATE_PER_SECOND" || unit === "%/s") return "%/s";
  return unit || "Unit not established";
}

function formatMetricValue(value: unknown, point: HistoryPoint | Metric): string {
  const numeric = finiteNumber(value);
  if (numeric === null) return safeText(value, "Value not established");
  const scale = finiteNumber(point.display_scale) ?? 1;
  const scaled = numeric * scale;
  const precision = finiteNumber(point.decimal_places ?? point.precision);
  const decimals = precision !== null && Number.isInteger(precision) && precision >= 0 && precision <= 8
    ? precision
    : Math.abs(scaled) >= 1000
      ? 2
      : Math.abs(scaled) >= 1
        ? 4
        : 6;
  const formatted = new Intl.NumberFormat("en-US", {
    maximumFractionDigits: decimals,
    minimumFractionDigits: 0,
  }).format(scaled);
  const unit = unitLabel(point);
  if (/^[A-Z]{3}$/.test(unit)) return `${unit} ${formatted}`;
  if (unit === "×") return `${formatted}×`;
  if (unit === "%") return `${formatted}%`;
  if (unit === "%/s") return `${formatted} %/s`;
  if (unit.toLowerCase().startsWith("currency")) return `${formatted} ${unit}`;
  return unit === "Unit not established" ? `${formatted} · Unit not established` : `${formatted} ${unit}`;
}

function eventKey(event: EventRow, index: number): string {
  return safeText(event.event_id ?? event.observation_id, `event-${index}`);
}

function eventMateriality(event: EventRow): string {
  return normalized(event.materiality) || "UNKNOWN";
}

function eventType(event: EventRow): string {
  return safeText(event.event_type ?? event.type ?? event.name, "Unclassified event");
}

function metricRank(metric: Metric): number {
  const state = normalized(metric.state);
  const kind = normalized(metric.value_kind);
  if (state === "COMPUTED" && kind === "TIMESTAMPED_SERIES") return 0;
  if (state === "COMPUTED" && kind === "SCALAR") return 1;
  if (state === "COMPUTED") return 2;
  if (state === "INSUFFICIENT") return 3;
  return 4;
}

function normalizeCatalog(value: unknown): Metric[] {
  return list(value)
    .map((item) => record(item) as Metric)
    .filter((item) => typeof item.key === "string" && typeof item.owner === "string")
    .sort(
      (a, b) =>
        metricRank(a) - metricRank(b) ||
        (finiteNumber(b.point_count) ?? 0) - (finiteNumber(a.point_count) ?? 0) ||
        (a.label ?? a.key).localeCompare(b.label ?? b.key) ||
        a.key.localeCompare(b.key),
    );
}

function normalizeEvents(value: unknown): EventRow[] {
  return list(value)
    .map((item) => record(item) as EventRow)
    .filter((item) => Object.keys(item).length > 0)
    .sort((left, right) => (timestampOf(right) ?? 0) - (timestampOf(left) ?? 0));
}

function nativePointArray(value: unknown): HistoryPoint[] | null {
  const raw = list(value);
  if (!raw.length) return null;
  const points = raw.map((item) => record(item) as HistoryPoint);
  // Native-series history is accepted only when every supplied point has its
  // own timestamp and numeric value. Never invent a timestamp for array items.
  if (points.some((point) => timestampOf(point) === null || finiteNumber(point.value) === null)) return null;
  return points;
}

function nativePointGroupKey(point: HistoryPoint): string {
  return safeText(
    point.series_id ?? point.source_series_id ?? point.account_id ?? point.account_reference ?? point.source_id,
    "NATIVE_SOURCE_SERIES",
  );
}

function inheritNativePointMetadata(point: HistoryPoint, parent: HistoryPoint, seriesId: string): HistoryPoint {
  const inherited: HistoryPoint = { ...parent, ...point };
  const metadataFields = [
    "claim_id", "root_claim_id", "version_number", "snapshot_id", "unit", "display_unit",
    "unit_label", "unit_symbol", "measure_unit", "measurement_dimension", "quantity_kind",
    "currency_code", "denomination", "currency", "display_scale", "precision", "decimal_places",
    "display_format", "value_format", "number_format", "methodology", "methodology_id",
    "methodology_version", "methodology_hash", "owner", "source", "state",
  ] as const;
  for (const field of metadataFields) {
    if (point[field] === undefined || point[field] === null || point[field] === "") {
      inherited[field] = parent[field] as never;
    }
  }
  inherited.series_id = point.series_id ?? seriesId;
  inherited.native_series_point = true;
  return inherited;
}

function normalizedHistorySeries(value: unknown, windowDays: string): HistorySeries[] {
  const raw = list(record(value).series);
  const prepared: HistorySeries[] = [];
  for (const item of raw) {
    const source = record(item) as HistorySeries;
    const outerPoints = list(source.points)
      .map((point) => record(point) as HistoryPoint)
      .sort((a, b) => (timestampOf(a) ?? 0) - (timestampOf(b) ?? 0));
    if (!outerPoints.length) {
      prepared.push({ ...source, points: [] });
      continue;
    }

    // `build_metric_history()` represents a non-scalar native output as the
    // value of its materialized claim-version point. Use the latest materialized
    // output and unpack only its explicitly timestamped native observations.
    // This mirrors TI-05's established native-series interpretation and avoids
    // double-counting repeated copies of the same array across claim versions.
    const latestOuter = outerPoints[outerPoints.length - 1];
    const nativePoints = nativePointArray(latestOuter.value);
    if (nativePoints) {
      const baseSeriesId = safeText(source.series_id, `series-${safeText(latestOuter.claim_id, "unknown")}`);
      const groups = new Map<string, HistoryPoint[]>();
      for (const point of nativePoints) {
        const groupKey = nativePointGroupKey(point);
        const enriched = inheritNativePointMetadata(point, latestOuter, `${baseSeriesId}:native:${groupKey}`);
        const bucket = groups.get(groupKey) ?? [];
        bucket.push(enriched);
        groups.set(groupKey, bucket);
      }
      for (const [groupKey, points] of groups) {
        const ordered = [...points].sort((a, b) => (timestampOf(a) ?? 0) - (timestampOf(b) ?? 0));
        prepared.push({
          ...source,
          series_id: `${baseSeriesId}:native:${groupKey}`,
          points: ordered,
          native_series: true,
          native_series_group: groupKey,
          native_source_claim_id: latestOuter.claim_id,
          native_source_version_number: latestOuter.version_number,
          lineage_class: "NATIVE_SOURCE_SERIES",
          comparability_status: "CHECK_NATIVE_SERIES_OBSERVATIONS",
        });
      }
      continue;
    }

    // Scalar claim-version points stay on the cross-version pathway. The
    // comparison contract must explicitly establish lineage and methodology.
    const scalarPoints = outerPoints.filter((point) => timestampOf(point) !== null && finiteNumber(point.value) !== null);
    prepared.push({ ...source, points: scalarPoints, native_series: false });
  }

  const allTimes = prepared.flatMap((series) =>
    (series.points ?? []).map((point) => timestampOf(point)).filter((item): item is number => item !== null),
  );
  if (windowDays === "all" || !allTimes.length) return prepared;
  const cutoff = Math.max(...allTimes) - Number(windowDays) * 86_400_000;
  return prepared.map((series) => ({
    ...series,
    points: (series.points ?? []).filter((point) => (timestampOf(point) ?? 0) >= cutoff),
  }));
}

function methodologySignature(point: HistoryPoint): string {
  return safeText(
    point.methodology_version ?? point.methodology_id ?? point.methodology_hash ?? point.methodology,
    "",
  ).trim();
}

function seriesComparisonCheck(series: HistorySeries): { eligible: boolean; reason: string; points: HistoryPoint[] } {
  const points = (series.points ?? [])
    .filter((point) => timestampOf(point) !== null && finiteNumber(point.value) !== null)
    .sort((a, b) => (timestampOf(a) ?? 0) - (timestampOf(b) ?? 0));
  const native = series.native_series === true;

  // Native observations already belong to one source-owned time series. They
  // do not need to pretend to be revisions of one claim root, but must still
  // have explicit unique timestamps, compatible units/scales and a stable
  // methodology where one is declared. Separate native series remain separate.
  if (!native && series.comparable !== true) {
    const reason = safeText(
      series.comparability_reason ?? series.comparison_reason ?? series.comparability_status,
      "Canonical history has not established this source series as comparable.",
    );
    return { eligible: false, reason, points };
  }
  if (!native) {
    const lineage = normalized(series.lineage_class);
    if (lineage.includes("INDEPENDENT") || lineage === "CLONE" || lineage === "UNKNOWN") {
      return {
        eligible: false,
        reason: "The source identifies an independent or non-established lineage; it cannot be treated as a revision sequence.",
        points,
      };
    }
  }
  if (points.length < 2) {
    return { eligible: false, reason: "Fewer than two timestamped numeric observations are available within this source series.", points };
  }
  const times = points.map((point) => timestampOf(point));
  if (times.some((value) => value === null) || new Set(times).size !== times.length) {
    return { eligible: false, reason: "Distinct chronological observation times are not established.", points };
  }
  const signatures = points.map((point) => unitSignature(point, native));
  if (signatures.some((signature) => !signature) || new Set(signatures).size !== 1) {
    return { eligible: false, reason: "Unit, denomination or display scale is missing or changes within the series.", points };
  }
  const methods = points.map(methodologySignature);
  if (new Set(methods).size > 1) {
    return { eligible: false, reason: "The methodology identity changes within the source series.", points };
  }
  if (!native && !methods[0]) {
    return { eligible: false, reason: "A source methodology identity is not established for cross-version comparison.", points };
  }
  return {
    eligible: true,
    reason: native
      ? "A source-owned native series has explicit chronology and internally compatible measurements. This does not join it to other claims."
      : "Canonical claim-version comparability is established for this source series.",
    points,
  };
}

function buildComparablePairs(series: HistorySeries[]): ComparablePair[] {
  return series.flatMap((group) => {
    const check = seriesComparisonCheck(group);
    if (!check.eligible || check.points.length < 2) return [];
    const sorted = [...check.points].sort((a, b) => (timestampOf(a) ?? 0) - (timestampOf(b) ?? 0));
    const pairs: ComparablePair[] = [];
    for (let index = 1; index < sorted.length; index += 1) {
      const previous = sorted[index - 1];
      const current = sorted[index];
      const previousValue = finiteNumber(previous.value);
      const currentValue = finiteNumber(current.value);
      const previousTime = timestampOf(previous);
      const currentTime = timestampOf(current);
      if (previousValue === null || currentValue === null || previousTime === null || currentTime === null) continue;
      pairs.push({
        series: group,
        previous,
        current,
        previousValue,
        currentValue,
        delta: currentValue - previousValue,
        elapsedMs: currentTime - previousTime,
        pairId: `${safeText(group.series_id, "series")}:${previousTime}:${currentTime}`,
        pairOrdinal: index,
      });
    }
    return pairs;
  });
}

function seriesLatestPoint(series: HistorySeries): HistoryPoint | null {
  const points = [...(series.points ?? [])].sort((a, b) => (timestampOf(a) ?? 0) - (timestampOf(b) ?? 0));
  return points.length ? points[points.length - 1] : null;
}

function seriesReasonForDisplay(series: HistorySeries, eligible: boolean, reason: string): string {
  if (eligible && series.native_series) return "Comparable observations within source-native series";
  if (eligible) return "Comparable previous/current pair available";
  const code = normalized(series.lineage_class);
  if (code.includes("INDEPENDENT")) return "Independent claim series; not joined";
  if ((series.points ?? []).length < 2) return "Only one numeric observation";
  return safeText(series.comparability_reason ?? series.comparison_reason ?? series.limitation, reason);
}

function Detail({ label, value }: { label: string; value: unknown }) {
  return (
    <div className="min-w-0">
      <div className="text-[9px] uppercase tracking-[0.13em] text-slate-500">{label}</div>
      <div className="mt-1 break-words text-sm text-slate-800">{safeText(value)}</div>
    </div>
  );
}

export default function TrustIntelligenceTI06MaterialChange({
  workspaceId,
  payload,
}: {
  workspaceId: number;
  payload: Row;
}) {
  const presentation = useTIWorkspacePresentation();
  const formatDate = (value: unknown, includeTime = true) => includeTime
    ? presentation.formatDateTime(value, { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23", timeZoneName: "short" }, "Timestamp not supplied")
    : presentation.formatDate(value, "Timestamp not supplied");
  const subdomain = record(payload.subdomain ?? payload.data ?? payload);
  const materializedEvents = useMemo(() => normalizeEvents(subdomain.observations), [subdomain.observations]);

  const [events, setEvents] = useState<EventRow[]>(materializedEvents);
  const [eventsLoading, setEventsLoading] = useState(true);
  const [eventsError, setEventsError] = useState<string | null>(null);
  const [eventsReload, setEventsReload] = useState(0);
  const [reconcileLoading, setReconcileLoading] = useState(false);
  const [reconcileMessage, setReconcileMessage] = useState<string | null>(null);
  const [reconcileError, setReconcileError] = useState<string | null>(null);
  const [reconcileCursor, setReconcileCursor] = useState<{ claimId: number; versionNumber: number } | null>(null);
  const [reconcileHasMore, setReconcileHasMore] = useState(false);
  const [reconcileTotals, setReconcileTotals] = useState({ snapshots: 0, candidates: 0, confirmed: 0, missingProjection: 0 });
  const [search, setSearch] = useState("");
  const [materialityFilter, setMaterialityFilter] = useState("ALL");
  const [eventPillarFilter, setEventPillarFilter] = useState("ALL");
  const [selectedEventId, setSelectedEventId] = useState<string | null>(null);
  const [eventIdentityView, setEventIdentityView] = useState<"events" | "adjudications">("events");

  const [pillar, setPillar] = useState("RISK");
  const [catalog, setCatalog] = useState<Metric[]>([]);
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [catalogReload, setCatalogReload] = useState(0);
  const [selectedMetricId, setSelectedMetricId] = useState("");
  const [pendingMetricJump, setPendingMetricJump] = useState<{ pillar: string; key: string } | null>(null);
  const [windowDays, setWindowDays] = useState("90");
  const [history, setHistory] = useState<TrustIntelligenceAnalyticalHistoryResponse | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [historyReload, setHistoryReload] = useState(0);

  const selectedMetric = catalog.find((metric) => metricId(metric) === selectedMetricId) ?? null;
  const selectedMetricKey = selectedMetric?.key ?? "";
  const selectedMetricOwner = selectedMetric?.owner ?? "";
  const metricOwnerCounts = useMemo(() => ({
    TPS: metricOwnerCount(catalog, "TPS"),
    DAS: metricOwnerCount(catalog, "DAS"),
    IEC: metricOwnerCount(catalog, "IEC"),
    other: catalog.filter((metric) => !["TPS", "DAS", "IEC"].includes(normalized(metric.owner))).length,
  }), [catalog]);

  // TI-06 is a workspace-level observatory. It must not inherit the current
  // aggregate TI claim filter, or relevant events scoped to lower-pillar claims
  // can disappear from the register. Claim-scoped reads remain available via
  // the same API for contexts that explicitly need them.
  useEffect(() => {
    let current = true;
    setEventsLoading(true);
    setEventsError(null);
    setSelectedEventId(null);
    api.getTrustIntelligenceTemporalEvents(workspaceId, undefined, undefined, 500, "workspace")
      .then((response: TrustIntelligenceTemporalEventsResponse) => {
        if (!current) return;
        setEvents(normalizeEvents(response.events));
      })
      .catch((cause: unknown) => {
        if (!current) return;
        const detail = cause instanceof Error
          ? cause.message
          : safeText(cause, "Unable to retrieve the Temporal Trust event ledger.");
        setEvents(materializedEvents);
        setEventsError(detail);
      })
      .finally(() => {
        if (current) setEventsLoading(false);
      });
    return () => { current = false; };
  }, [workspaceId, eventsReload, materializedEvents]);

  useEffect(() => {
    let current = true;
    setCatalogLoading(true);
    setCatalogError(null);
    setCatalog([]);
    setSelectedMetricId("");
    setHistory(null);
    setHistoryError(null);
    api.getTrustIntelligenceAnalyticalHistory(workspaceId, SUBDOMAIN, pillar, undefined, undefined, 500)
      .then((response) => {
        if (!current) return;
        const nextCatalog = normalizeCatalog(response.metric_catalog);
        setCatalog(nextCatalog);
        const jump = pendingMetricJump && normalized(pendingMetricJump.pillar) === normalized(pillar)
          ? nextCatalog.find((item) => {
              const target = normalized(pendingMetricJump.key.replace(/^[^:]+::/, ""));
              return normalized(item.key) === target || normalized(item.label) === target;
            })
          : undefined;
        const preferred = jump ?? nextCatalog[0];
        if (preferred) setSelectedMetricId(metricId(preferred));
        if (pendingMetricJump && normalized(pendingMetricJump.pillar) === normalized(pillar)) {
          setPendingMetricJump(null);
        }
      })
      .catch((cause: unknown) => {
        if (!current) return;
        setCatalogError(cause instanceof Error ? cause.message : "Unable to load the canonical metric catalogue.");
      })
      .finally(() => {
        if (current) setCatalogLoading(false);
      });
    return () => { current = false; };
  }, [workspaceId, pillar, catalogReload]);

  useEffect(() => {
    if (!selectedMetricKey || !selectedMetricOwner) {
      setHistory(null);
      setHistoryLoading(false);
      setHistoryError(null);
      return;
    }
    let current = true;
    setHistory(null);
    setHistoryLoading(true);
    setHistoryError(null);
    api.getTrustIntelligenceAnalyticalHistory(workspaceId, SUBDOMAIN, pillar, selectedMetricKey, selectedMetricOwner, 500)
      .then((response) => {
        if (current) setHistory(response);
      })
      .catch((cause: unknown) => {
        if (current) setHistoryError(cause instanceof Error ? cause.message : "Unable to load canonical metric history.");
      })
      .finally(() => {
        if (current) setHistoryLoading(false);
      });
    return () => { current = false; };
  }, [workspaceId, pillar, selectedMetricKey, selectedMetricOwner, historyReload]);

  const eventPillarOptions = useMemo(() => {
    const found = new Set<string>();
    events.forEach((event) => eventPillars(event).forEach((item) => found.add(item)));
    return [...found].sort();
  }, [events]);

  const filteredEvents = useMemo(() => {
    const query = search.trim().toLowerCase();
    return events.filter((event) => {
      if (materialityFilter !== "ALL" && eventMateriality(event) !== materialityFilter) return false;
      if (eventPillarFilter !== "ALL" && !eventPillars(event).includes(eventPillarFilter)) return false;
      if (!query) return true;
      const metadata = record(event.metadata);
      const resolution = record(metadata.temporal_resolution);
      const haystack = [
        eventType(event), sourceOf(event), event.dependency_key, metricIdentity(event), event.source_reference,
        eventMateriality(event), event.event_id, event.actor_id,
        ...eventPillars(event), ...list(event.affected_claim_ids), ...list(resolution.affected_claim_ids),
      ].map((value) => safeText(value, "").toLowerCase()).join(" ");
      return haystack.includes(query);
    });
  }, [events, materialityFilter, eventPillarFilter, search]);

  const selectedEvent = filteredEvents.find((event, index) => eventKey(event, index) === selectedEventId)
    ?? filteredEvents[0]
    ?? null;

  function inspectMetricForEvent(event: EventRow) {
    const key = metricIdentity(event);
    if (!key) return;
    const sourcePillar = eventPillars(event).find((candidate) => PILLARS.some(([value]) => normalized(value) === candidate));
    const nextPillar = sourcePillar ?? pillar;
    const target = key.replace(/^[^:]+::/, "");
    if (normalized(nextPillar) === normalized(pillar)) {
      const match = catalog.find((item) => normalized(item.key) === normalized(target) || normalized(item.label) === normalized(target));
      if (match) {
        setSelectedMetricId(metricId(match));
        setHistory(null);
        setHistoryError(null);
        document.getElementById("ti06-metric-change-analysis")?.scrollIntoView({ behavior: "smooth", block: "start" });
        return;
      }
    }
    setPendingMetricJump({ pillar: nextPillar, key: target });
    if (normalized(nextPillar) === normalized(pillar)) {
      setCatalogReload((value) => value + 1);
    }
    setPillar(nextPillar);
    setSelectedMetricId("");
    setHistory(null);
    setHistoryError(null);
    document.getElementById("ti06-metric-change-analysis")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function reconcileHistoricalChanges() {
    setReconcileLoading(true);
    setReconcileError(null);
    setReconcileMessage(null);

    // Process a bounded number of pages per click. The server also bounds each
    // request. This guarantees visible progress and prevents one long HTTP call
    // from appearing to scan forever in a large workspace.
    const maxPagesPerClick = 8;
    const pageSize = 5;
    let cursor = reconcileCursor;
    let totals = reconcileHasMore
      ? { ...reconcileTotals }
      : { snapshots: 0, candidates: 0, confirmed: 0, missingProjection: 0 };
    let hasMore = true;
    let pagesCompleted = 0;

    try {
      while (hasMore && pagesCompleted < maxPagesPerClick) {
        const response = await api.reconcileTrustIntelligenceAnalyticalChanges(workspaceId, {
          cursorClaimId: cursor?.claimId,
          cursorVersionNumber: cursor?.versionNumber,
          batchSize: pageSize,
        });
        const scanned = finiteNumber(response.snapshots_scanned) ?? 0;
        const candidates = finiteNumber(response.candidate_observations) ?? 0;
        const confirmed = finiteNumber(response.recorded_or_already_present) ?? 0;
        const missingProjection = finiteNumber(response.snapshots_without_projection) ?? 0;
        totals = {
          snapshots: totals.snapshots + scanned,
          candidates: totals.candidates + candidates,
          confirmed: totals.confirmed + confirmed,
          missingProjection: totals.missingProjection + missingProjection,
        };
        pagesCompleted += 1;

        const next = record(response.next_cursor);
        const nextClaimId = finiteNumber(next.claim_id);
        const nextVersionNumber = finiteNumber(next.version_number);
        cursor = response.has_more === true && nextClaimId !== null && nextVersionNumber !== null
          ? { claimId: nextClaimId, versionNumber: nextVersionNumber }
          : null;
        hasMore = response.has_more === true && cursor !== null;

        // Persist progress after each successful page so a later failed request
        // can resume at the last committed cursor instead of rescanning from zero.
        setReconcileCursor(cursor);
        setReconcileHasMore(hasMore);
        setReconcileTotals(totals);
        const missingProjectionNote = totals.missingProjection > 0
          ? `; ${totals.missingProjection.toLocaleString()} snapshots skipped because the compact projection is missing`
          : "";
        setReconcileMessage(
          `Progress: ${totals.snapshots.toLocaleString()} snapshots scanned; ${totals.candidates.toLocaleString()} candidate changes identified; ${totals.confirmed.toLocaleString()} records written or already present${missingProjectionNote}${hasMore ? ". Continuing through the next bounded page…" : ". Historical reconciliation complete."}`,
        );
      }

      if (hasMore) {
        const missingProjectionNote = totals.missingProjection > 0
          ? ` ${totals.missingProjection.toLocaleString()} snapshots were skipped because the compact projection is missing.`
          : "";
        setReconcileMessage(
          `Progress saved: ${totals.snapshots.toLocaleString()} snapshots scanned; ${totals.candidates.toLocaleString()} candidate changes identified; ${totals.confirmed.toLocaleString()} records written or already present.${missingProjectionNote} More history remains. Select Continue reconciliation to process the next bounded batch. Materiality was not assessed and revalidation was not triggered.`,
        );
      } else {
        setReconcileCursor(null);
        setReconcileHasMore(false);
        const missingProjectionNote = totals.missingProjection > 0
          ? ` ${totals.missingProjection.toLocaleString()} snapshots were skipped because the compact projection is missing; those records require projection backfill before reconciliation.`
          : "";
        setReconcileMessage(
          `Completed: ${totals.snapshots.toLocaleString()} snapshots scanned; ${totals.candidates.toLocaleString()} candidate changes identified; ${totals.confirmed.toLocaleString()} records written or already present.${missingProjectionNote} Materiality was not assessed and revalidation was not triggered.`,
        );
      }
      setEventsReload((value) => value + 1);
    } catch (cause) {
      setReconcileError(cause instanceof Error ? cause.message : "Historical change reconciliation failed. The last successful cursor has been preserved; retry to continue.");
    } finally {
      setReconcileLoading(false);
    }
  }

  const metricHistory = record(history?.history);
  const filteredSeries = useMemo(() => normalizedHistorySeries(metricHistory, windowDays), [metricHistory, windowDays]);
  const numericPointCount = filteredSeries.reduce((total, series) => total + (series.points?.length ?? 0), 0);
  const comparablePairs = useMemo(() => buildComparablePairs(filteredSeries), [filteredSeries]);
  const seriesDiagnostics = useMemo<SeriesDiagnostic[]>(() => filteredSeries.map((series) => {
    const check = seriesComparisonCheck(series);
    return { series, numericPoints: check.points, eligible: check.eligible, reason: check.reason };
  }), [filteredSeries]);

  const materialCount = events.filter((event) => eventMateriality(event) === "MATERIAL").length;
  const nonMaterialCount = events.filter((event) => eventMateriality(event) === "NON_MATERIAL").length;
  const unknownMaterialityCount = events.length - materialCount - nonMaterialCount;
  const affectedPillarsCount = new Set(events.flatMap(eventPillars)).size;
  const changedPairCount = comparablePairs.filter((pair) => pair.delta !== 0).length;
  const independentSeriesCount = seriesDiagnostics.filter((item) => normalized(item.series.lineage_class).includes("INDEPENDENT")).length;

  const eventCounterValue = eventsLoading && events.length === 0
    ? "Loading…"
    : eventsError && events.length === 0
      ? "Unavailable"
      : events.length;
  const materialCounterValue = eventsLoading && events.length === 0
    ? "Loading…"
    : eventsError && events.length === 0
      ? "Unavailable"
      : materialCount;
  const pointCounterValue = catalogLoading || historyLoading
    ? "Loading…"
    : historyError
      ? "Unavailable"
      : selectedMetric
        ? numericPointCount
        : "—";
  const pairCounterValue = catalogLoading || historyLoading
    ? "Loading…"
    : historyError
      ? "Unavailable"
      : history
        ? comparablePairs.length
        : "—";

  return (
    <div className="relative space-y-5 rounded-3xl border border-cyan-200/80 bg-gradient-to-b from-slate-50 via-white to-blue-50/35 p-3 shadow-[0_22px_60px_-48px_rgba(8,145,178,0.55)] sm:p-4 md:p-5">
      <section className="rounded-2xl border border-cyan-200 bg-gradient-to-r from-white via-cyan-50/60 to-blue-50/50 p-4 sm:p-5">
        <div className="flex flex-col gap-3 xl:flex-row xl:items-start xl:justify-between">
          <div className="max-w-4xl">
            <div className="text-[9px] font-semibold uppercase tracking-[0.2em] text-cyan-800">Institutional change observatory</div>
            <h2 className="mt-2 text-xl font-semibold tracking-[-0.025em] text-slate-950">What changed, what is affected, and what is established?</h2>
            <p className="mt-2 text-sm leading-6 text-slate-600">
              This observatory distinguishes recorded Temporal Trust events from source-observed metric changes. Historical trend charts and exact point inspection remain available in Stability &amp; Trend.
            </p>
          </div>
          <div className="rounded-xl border border-cyan-200 bg-white/90 px-3 py-2 text-xs text-slate-600">
            <div className="font-semibold text-cyan-950">Canonical ownership</div>
            <div className="mt-1">Events · Temporal Trust</div>
            <div className="mt-1">Metric values · TPS / DAS</div>
            <div className="mt-1">Historical snapshots · Claim Operations</div>
          </div>
        </div>
      </section>

      <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4" aria-label="Change observatory summary">
        <MetricCard label="Temporal events returned" value={eventCounterValue} detail={eventsLoading ? "Reading workspace ledger…" : eventsError ? "Live read failed; see status below" : "Workspace-wide records · latest 500 maximum"} accent="blue" />
        <MetricCard label="Material events" value={materialCounterValue} detail="Recorded MATERIAL classifications within returned events" accent="amber" />
        <MetricCard label="Metric observations" value={pointCounterValue} detail={selectedMetric ? `Timestamped numeric observations · ${humanLabel(selectedMetric.label ?? selectedMetric.key, "Selected metric")}` : "Select a metric to inspect its history"} accent="cyan" />
        <MetricCard label="Comparable observation intervals" value={pairCounterValue} detail={catalogLoading || historyLoading ? "Evaluating comparable intervals…" : historyError ? "Comparison history unavailable" : `${changedPairCount} changed · ${comparablePairs.length - changedPairCount} unchanged`} accent={comparablePairs.length ? "teal" : "amber"} />
      </section>

      {eventsError ? (
        <div className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
          <div className="font-semibold">Live event ledger could not be refreshed</div>
          <p className="mt-1 leading-6">{eventsError} {materializedEvents.length ? "Previously materialized observations remain visible, but may not include workspace-wide or newer records." : "The event counts are unavailable; they must not be interpreted as zero."}</p>
          <button type="button" onClick={() => setEventsReload((value) => value + 1)} className="mt-3 rounded-lg border border-amber-400 bg-white px-3 py-1.5 text-xs font-semibold hover:bg-amber-100">Retry live event read</button>
        </div>
      ) : null}

      {!eventsLoading && !eventsError && events.length >= 500 ? (
        <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3 text-xs leading-5 text-amber-950">
          The event query reached its 500-record limit. The counters describe the returned set; additional workspace events may exist beyond this bounded read.
        </div>
      ) : null}

      {!eventsLoading && !eventsError && events.length === 0 ? (
        <div className="rounded-xl border border-blue-200 bg-blue-50/70 p-4 text-sm leading-6 text-blue-950">
          <div className="font-semibold">No recorded change events returned for this workspace</div>
          <p className="mt-1">This is the current Temporal Trust ledger result, not proof that no metric moved. Use the reconciliation action in the register below to check older durable snapshots; a numeric difference is not automatically a formal material event.</p>
        </div>
      ) : null}

      <SectionCard title="Canonical change register" description="Workspace-wide Temporal Trust event ledger. Select an event to inspect its recorded before/after state, source reference, affected scope and revalidation resolution." className="border-cyan-200">
        <div className="mb-4 flex flex-col gap-3 rounded-xl border border-blue-200 bg-gradient-to-r from-blue-50/80 via-white to-cyan-50/60 p-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="max-w-3xl">
            <div className="text-xs font-semibold text-blue-950">Recover earlier change observations</div>
            <p className="mt-1 text-xs leading-5 text-blue-900">Scan durable workspace snapshots for source-observed changes created before automatic recording was enabled. This operation is idempotent; it does not assess materiality or trigger revalidation.</p>
          </div>
          <button type="button" disabled={reconcileLoading} onClick={() => { void reconcileHistoricalChanges(); }} className="shrink-0 rounded-lg border border-blue-300 bg-white px-3.5 py-2.5 text-xs font-semibold text-blue-950 transition hover:bg-blue-100 disabled:cursor-wait disabled:opacity-60">
            {reconcileLoading ? "Scanning bounded batch…" : reconcileHasMore ? "Continue reconciliation" : "Reconcile historical changes"}
          </button>
        </div>
        {reconcileMessage ? <div className="mb-4 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-3 text-xs leading-5 text-emerald-950" role="status">{reconcileMessage}</div> : null}
        {reconcileError ? <div className="mb-4 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-3 text-xs leading-5 text-rose-950" role="alert">{reconcileError}</div> : null}
        <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_210px_210px_auto]">
          <label className="block">
            <span className="mb-1.5 block text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-500">Find an event</span>
            <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search event, source, metric, claim or reference" className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none transition focus:border-cyan-500 focus:ring-2 focus:ring-cyan-100" />
          </label>
          <label className="block">
            <span className="mb-1.5 block text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-500">Materiality</span>
            <select value={materialityFilter} onChange={(event) => setMaterialityFilter(event.target.value)} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-cyan-500 focus:ring-2 focus:ring-cyan-100">
              <option value="ALL">All determinations</option><option value="MATERIAL">Material</option><option value="NON_MATERIAL">Non-material</option><option value="UNKNOWN">Unknown / not established</option>
            </select>
          </label>
          <label className="block">
            <span className="mb-1.5 block text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-500">Affected pillar</span>
            <select value={eventPillarFilter} onChange={(event) => setEventPillarFilter(event.target.value)} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-cyan-500 focus:ring-2 focus:ring-cyan-100">
              <option value="ALL">All pillars</option>
              {eventPillarOptions.map((value) => <option key={value} value={value}>{humanLabel(value)}</option>)}
            </select>
          </label>
          <div className="flex items-end">
            <button type="button" onClick={() => { setSearch(""); setMaterialityFilter("ALL"); setEventPillarFilter("ALL"); setSelectedEventId(null); }} className="w-full rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50 lg:w-auto">Reset</button>
          </div>
        </div>

        <div className="mt-4 space-y-4">
          <div className="grid max-h-[360px] gap-3 overflow-y-auto pr-1 sm:grid-cols-2 xl:grid-cols-3" aria-label="Recorded event selection">
            {eventsLoading && !events.length ? (
              <div className="col-span-full space-y-2" aria-live="polite"><div className="h-20 animate-pulse rounded-xl bg-slate-100"/><div className="h-20 animate-pulse rounded-xl bg-slate-100"/><div className="text-xs text-slate-500">Loading workspace Temporal Trust events…</div></div>
            ) : filteredEvents.length ? filteredEvents.map((event, index) => {
              const key = eventKey(event, index);
              const active = selectedEvent ? eventKey(selectedEvent, filteredEvents.indexOf(selectedEvent)) === key : false;
              const materiality = eventMateriality(event);
              const pillars = eventPillars(event);
              return (
                <button type="button" key={key} onClick={() => setSelectedEventId(key)} className={`block w-full rounded-xl border p-4 text-left transition ${active ? "border-cyan-500 bg-cyan-50/70 shadow-sm ring-1 ring-cyan-100" : "border-slate-200 bg-white hover:border-cyan-300 hover:bg-slate-50"}`}>
                  <div className="flex flex-wrap items-start justify-between gap-2"><div className="font-semibold text-slate-950">{humanLabel(eventType(event))}</div><StateBadge value={humanLabel(materiality)}/></div>
                  <div className="mt-1 text-xs text-slate-500">{formatDate(event.observed_at ?? event.effective_at)} · {humanLabel(sourceOf(event))}</div>
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {metricIdentity(event) ? <span className="rounded-full border border-violet-200 bg-violet-50 px-2.5 py-1 text-[10px] font-medium text-violet-900">Metric · {metricIdentity(event)}</span> : null}
                    {pillars.slice(0, 4).map((item) => <span key={item} className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[10px] text-slate-600">{humanLabel(item)}</span>)}
                    {event.dependency_key ? <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[10px] text-slate-600">{humanLabel(event.dependency_key).replace(/:/g, " · ")}</span> : null}
                  </div>
                </button>
              );
            }) : (
              <div className="col-span-full">
                <EmptyState
                  title={events.length ? "No matching events" : eventsError ? "Event register unavailable" : "No recorded Temporal Trust events"}
                  description={events.length ? "Change the search or filters to inspect other workspace events." : eventsError ? "The live ledger could not be read. Retry the request; unavailable data is not counted as zero." : "No non-state-observation change events were returned for this workspace. This does not imply that metric observations are unchanged or that materiality was assessed."}
                />
              </div>
            )}
          </div>

          <section aria-label="Event inspection" className="w-full min-w-0 rounded-2xl border border-slate-200 bg-slate-50/70 p-4 sm:p-6">
            <div className="text-[9px] font-semibold uppercase tracking-[0.18em] text-cyan-800">Event inspection</div>
            {selectedEvent ? <>
              <div className="mt-2 flex flex-wrap items-start justify-between gap-2"><h3 className="text-base font-semibold text-slate-950">{humanLabel(eventType(selectedEvent))}</h3><StateBadge value={humanLabel(eventMateriality(selectedEvent))}/></div>
              <p className="mt-2 break-all text-xs text-slate-500">Event ID · {safeText(selectedEvent.event_id ?? selectedEvent.observation_id)}</p>
              <DefinitionGrid entries={[
                { label: "Observed at", value: formatDate(selectedEvent.observed_at) },
                { label: "Effective at", value: formatDate(selectedEvent.effective_at) },
                { label: "Source owner", value: sourceOf(selectedEvent) },
                { label: "Dependency key", value: humanLabel(selectedEvent.dependency_key) },
                { label: "Metric identity", value: metricIdentity(selectedEvent) || "Not explicitly supplied" },
                { label: "Source reference", value: selectedEvent.source_reference },
                { label: "Actor reference", value: selectedEvent.actor_id },
                { label: "Payload hash", value: selectedEvent.payload_hash },
                { label: "Revalidation required", value: selectedEvent.revalidation_required ?? record(selectedEvent.metadata).revalidation_required },
              ]}/>
              {metricIdentity(selectedEvent) ? (
                <div className="mt-3 rounded-lg border border-violet-200 bg-violet-50/70 p-3">
                  <div className="text-xs font-semibold text-violet-950">Linked analytical output</div>
                  <p className="mt-1 text-xs leading-5 text-violet-900">This event names metric <strong>{metricIdentity(selectedEvent)}</strong>. Use the action below to open its change analysis; the metric owner remains authoritative for the output.</p>
                  <button type="button" onClick={() => inspectMetricForEvent(selectedEvent)} className="mt-2 rounded-lg border border-violet-300 bg-white px-3 py-2 text-xs font-semibold text-violet-950 hover:bg-violet-100">Inspect linked metric</button>
                </div>
              ) : null}
              <div className="mt-5 grid min-w-0 gap-4 xl:grid-cols-2">
                <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-3 sm:p-4">
                  <div className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-500">Previous state / payload</div>
                  <KeyValueTable value={humanizeDisplayValue(selectedEvent.before_state)}/>
                </div>
                <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-3 sm:p-4">
                  <div className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-500">Current state / payload</div>
                  <KeyValueTable value={humanizeDisplayValue(selectedEvent.after_state)}/>
                </div>
              </div>
              <div className="mt-4 min-w-0">
                <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Affected scope and resolution</div>
                <div className="grid min-w-0 gap-3 lg:grid-cols-[minmax(150px,0.8fr)_minmax(150px,0.8fr)_minmax(0,2.4fr)]">
                  <Field
                    label="Affected pillars"
                    value={eventPillars(selectedEvent).map((item) => humanLabel(item)).join(" · ") || "Not established"}
                  />
                  <Field
                    label="Affected claim IDs"
                    value={selectedEvent.affected_claim_ids ?? record(record(selectedEvent.metadata).temporal_resolution).affected_claim_ids ?? "Not established"}
                  />
                  <Field
                    label="Revalidation resolution"
                    value={humanizeDisplayValue(selectedEvent.revalidation_resolutions ?? record(record(selectedEvent.metadata).temporal_resolution).resolutions ?? "Not established")}
                  />
                </div>
              </div>
              <div className="mt-4 rounded-xl border border-blue-200 bg-blue-50/70 p-3 text-xs leading-5 text-blue-950">This is a recorded event, not an independent materiality calculation. Temporal Trust remains authoritative for materiality, affected-scope resolution and formal revalidation.</div>
            </> : <EmptyState title="Select an event" description="Choose a row to inspect the canonical event envelope and its recorded impact context."/>}
          </section>
        </div>
        {!eventsLoading && !eventsError && events.length > 0 ? (
          <div className="mt-4 flex flex-wrap gap-2 border-t border-slate-100 pt-3 text-xs text-slate-500">
            <span className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5">Material · {materialCount}</span>
            <span className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5">Non-material · {nonMaterialCount}</span>
            <span className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5">Materiality unknown · {unknownMaterialityCount}</span>
            <span className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5">Pillars explicitly referenced · {affectedPillarsCount}</span>
          </div>
        ) : null}
      </SectionCard>

      <SectionCard
        title="Canonical event identity and source lineage"
        description="Source-native event identity, immutable source observations, governed relationships and auditable identity decisions. This register complements the Temporal Trust change ledger above; the two records retain their separate ownership and semantics."
        className="border-cyan-200"
      >
        <div className="mb-4 flex flex-wrap gap-2 border-b border-slate-100 pb-3" role="tablist" aria-label="Canonical event identity views">
          <button type="button" role="tab" aria-selected={eventIdentityView === "events"} onClick={() => setEventIdentityView("events")} className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${eventIdentityView === "events" ? "border-slate-900 bg-slate-950 text-white" : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"}`}>
            Source event register
          </button>
          <button type="button" role="tab" aria-selected={eventIdentityView === "adjudications"} onClick={() => setEventIdentityView("adjudications")} className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${eventIdentityView === "adjudications" ? "border-slate-900 bg-slate-950 text-white" : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"}`}>
            Identity adjudications
          </button>
        </div>
        {eventIdentityView === "events"
          ? <EventIntelligenceRegister workspaceId={workspaceId} />
          : <EventIdentityAdjudications workspaceId={workspaceId} />}
      </SectionCard>

      <div id="ti06-metric-change-analysis" className="scroll-mt-24">
      <SectionCard title="Pillar and metric change analysis" description="Review observed changes across the selected period. Each interval preserves source chronology and lineage; this section focuses on differences rather than duplicating the historical trend chart." className="border-cyan-200">
        <div className="grid gap-3 lg:grid-cols-[minmax(200px,0.8fr)_minmax(280px,1.4fr)_190px]">
          <label className="block">
            <span className="mb-1.5 block text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-500">Pillar</span>
            <select value={pillar} onChange={(event) => { setPillar(event.target.value); setHistory(null); setSelectedMetricId(""); }} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-cyan-500 focus:ring-2 focus:ring-cyan-100">
              {PILLARS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          <label className="block">
            <span className="mb-1.5 block text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-500">Metric</span>
            <select value={selectedMetricId} onChange={(event) => { setSelectedMetricId(event.target.value); setHistory(null); setHistoryError(null); }} disabled={catalogLoading || !catalog.length} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-cyan-500 focus:ring-2 focus:ring-cyan-100 disabled:bg-slate-100">
              {catalog.length ? <>
                {["TPS", "DAS", "IEC"].map((owner) => {
                  const ownerMetrics = catalog.filter((metric) => normalized(metric.owner) === owner);
                  if (!ownerMetrics.length) return null;
                  return (
                    <optgroup key={owner} label={metricOwnerGroupLabel(owner, ownerMetrics.length)}>
                      {ownerMetrics.map((metric) => (
                        <option key={metricId(metric)} value={metricId(metric)}>
                          {metricOptionLabel(metric)}{metric.state && normalized(metric.state) !== "COMPUTED" ? ` · ${humanLabel(metric.state)}` : ""}
                        </option>
                      ))}
                    </optgroup>
                  );
                })}
                {metricOwnerCounts.other > 0 ? (
                  <optgroup label={`Other metric owners (${metricOwnerCounts.other})`}>
                    {catalog.filter((metric) => !["TPS", "DAS", "IEC"].includes(normalized(metric.owner))).map((metric) => (
                      <option key={metricId(metric)} value={metricId(metric)}>{metricOptionLabel(metric)}</option>
                    ))}
                  </optgroup>
                ) : null}
              </> : <option value="">{catalogLoading ? "Loading metric catalogue…" : "No metrics available"}</option>}
            </select>
          </label>
          <label className="block">
            <span className="mb-1.5 block text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-500">Observation window</span>
            <select value={windowDays} onChange={(event) => setWindowDays(event.target.value)} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-cyan-500 focus:ring-2 focus:ring-cyan-100">
              {WINDOWS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
            </select>
          </label>
        </div>

        {!catalogLoading && !catalogError ? (
          <div className="mt-3 rounded-xl border border-cyan-200 bg-cyan-50/60 px-3.5 py-3">
            <div className="flex flex-wrap items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-700">
              <span>Claim-type metric catalogue</span>
              <span className="rounded-full border border-blue-200 bg-white px-2.5 py-1 text-blue-900">TPS · {metricOwnerCounts.TPS}</span>
              <span className="rounded-full border border-violet-200 bg-white px-2.5 py-1 text-violet-900">DAS · {metricOwnerCounts.DAS}</span>
              <span className="rounded-full border border-cyan-300 bg-white px-2.5 py-1 text-cyan-950">IEC · {metricOwnerCounts.IEC}</span>
              {metricOwnerCounts.other > 0 ? <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-slate-700">Other · {metricOwnerCounts.other}</span> : null}
            </div>
            <p className="mt-2 text-xs leading-5 text-slate-700">
              The selector includes IEC source-reported metrics found in retained versions of the selected claim type, alongside TPS/DAS outputs. IEC entries remain separately identified; their presence does not establish independent verification or make them TPS/DAS-computed metrics.
            </p>
          </div>
        ) : null}

        {catalogLoading ? (
          <div className="mt-4 grid gap-3 md:grid-cols-3" aria-live="polite"><div className="h-20 animate-pulse rounded-xl bg-slate-100"/><div className="h-20 animate-pulse rounded-xl bg-slate-100"/><div className="h-20 animate-pulse rounded-xl bg-slate-100"/><div className="mt-1 text-xs text-slate-500">Loading canonical metric catalogue…</div></div>
        ) : catalogError ? (
          <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900"><div className="font-semibold">Metric catalogue unavailable</div><p className="mt-1">{catalogError}</p><button type="button" onClick={() => setCatalogReload((value) => value + 1)} className="mt-3 rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs font-semibold">Retry catalogue</button></div>
        ) : !catalog.length ? (
          <div className="mt-4"><EmptyState title="No metric catalogue entries for this pillar" description="No canonical metric definitions were returned for this pillar. This is not proof that the pillar has no activity."/></div>
        ) : null}

        {selectedMetric ? <>
          <div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            <MetricCard
              label="Metric owner"
              value={normalized(selectedMetric.owner) === "IEC" ? "IEC · Source-reported" : selectedMetric.owner}
              detail={normalized(selectedMetric.owner) === "IEC" ? "Institutional Evidence Connectivity · not independently verified by presence in this view" : safeText(selectedMetric.source ?? selectedMetric.domain, "Canonical specialist output")}
              accent={normalized(selectedMetric.owner) === "IEC" ? "cyan" : "blue"}
            />
            <MetricCard label="Metric state" value={humanLabel(selectedMetric.state)} detail={humanLabel(selectedMetric.value_kind, "Output type not specified")} accent="teal"/>
            <MetricCard label="Timestamped numeric observations" value={catalogLoading || historyLoading ? "Loading…" : historyError ? "Unavailable" : numericPointCount} detail={`${filteredSeries.length} source series in the selected window`} accent="cyan"/>
            <MetricCard label="Eligible prior/current pairs" value={catalogLoading || historyLoading ? "Loading…" : historyError ? "Unavailable" : comparablePairs.length} detail={`${changedPairCount} pair${changedPairCount === 1 ? "" : "s"} with a numeric difference`} accent={comparablePairs.length ? "teal" : "amber"}/>
          </div>

          <div className="mt-4 flex flex-wrap items-start justify-between gap-3 border-b border-cyan-100 pb-3">
            <div>
              <div className="text-[9px] font-semibold uppercase tracking-[0.18em] text-cyan-800">Selected {normalized(selectedMetric.owner) === "IEC" ? "source-reported metric" : "canonical metric"}</div>
              <h3 className="mt-1 text-lg font-semibold text-slate-950">{humanLabel(selectedMetric.label ?? selectedMetric.native_key ?? selectedMetric.key, "Selected metric")}</h3>
              <p className="mt-1 text-xs text-slate-500">
                {normalized(selectedMetric.owner) === "IEC" ? `${humanLabel(selectedMetric.native_key ?? selectedMetric.source_metric_key ?? selectedMetric.key)} · ` : `${humanLabel(selectedMetric.key)} · `}
                Owner {humanLabel(selectedMetric.owner)} · Claim type {metricClaimTypeLabel(selectedMetric)} · Unit {unitLabel(selectedMetric)}
              </p>
            </div>
            <StateBadge value={humanLabel(selectedMetric.temporal_eligibility ?? selectedMetric.state)}/>
          </div>

          {normalized(selectedMetric.owner) === "IEC" ? (
            <div className="mt-4 rounded-2xl border border-cyan-200 bg-cyan-50/45 p-4 sm:p-5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-cyan-900">IEC source provenance</div>
                  <h4 className="mt-1 text-sm font-semibold text-slate-950">Source-reported metric inventory</h4>
                  <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-700">This metric is supplied through the source inventory attached to the claim type. Its inclusion is a discovery and traceability signal, not an independent verification outcome.</p>
                </div>
                <StateBadge value="SOURCE_REPORTED · NOT_INDEPENDENTLY_VERIFIED" />
              </div>
              <div className="mt-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                <Detail label="Claim type" value={metricClaimTypeLabel(selectedMetric)} />
                <Detail label="Claim name" value={Array.isArray(selectedMetric.claim_names) ? selectedMetric.claim_names.join(" · ") : selectedMetric.claim_name} />
                <Detail label="Source system" value={selectedMetric.source_system_id} />
                <Detail label="Source schema" value={selectedMetric.source_schema_version} />
                <Detail label="Metric definition" value={selectedMetric.metric_definition_id} />
                <Detail label="Native source key" value={selectedMetric.native_key ?? selectedMetric.source_metric_key} />
                <Detail label="Mapping status" value={selectedMetric.mapping_status ?? (Array.isArray(selectedMetric.mapping_statuses) ? selectedMetric.mapping_statuses.join(" · ") : null)} />
                <Detail label="Claim disposition" value={selectedMetric.claim_disposition ?? (Array.isArray(selectedMetric.claim_dispositions) ? selectedMetric.claim_dispositions.join(" · ") : null)} />
                <Detail label="Scope status" value={selectedMetric.scope_status} />
                <Detail label="Scope-eligible records" value={`${safeText(selectedMetric.scope_eligible_source_record_count, "0")} / ${safeText(selectedMetric.source_evidence_record_count, "0")}`} />
                <Detail label="Disclosed records" value={`${safeText(selectedMetric.disclosed_source_record_count, "0")} / ${safeText(selectedMetric.source_evidence_record_count, "0")}`} />
                <Detail label="Claim-eligible records" value={selectedMetric.claim_eligible_source_record_count} />
                <Detail label="Diagnostic-graphable records" value={selectedMetric.diagnostic_graphable_source_record_count} />
                <Detail label="Withheld records" value={selectedMetric.withheld_source_record_count} />
                <Detail label="Observed claim versions" value={selectedMetric.observed_claim_versions} />
              </div>
              <div className="mt-4 rounded-xl border border-cyan-200 bg-white/90 px-3.5 py-3 text-xs leading-5 text-slate-700">
                Only explicitly disclosed and scope-eligible source values can appear in the numeric history. Undisclosed values remain withheld; source observation time is taken from reported time or explicit period boundaries, never from projection-generation time. IEC records do not enter TPS/DAS computed outputs or coverage.
              </div>
            </div>
          ) : null}

          {historyLoading ? (
            <div className="mt-4 space-y-3" aria-live="polite"><div className="grid gap-3 sm:grid-cols-3"><div className="h-20 animate-pulse rounded-xl bg-slate-100"/><div className="h-20 animate-pulse rounded-xl bg-slate-100"/><div className="h-20 animate-pulse rounded-xl bg-slate-100"/></div><div className="h-36 animate-pulse rounded-2xl bg-slate-100"/><div className="text-xs text-slate-500">Loading previous/current observations for the selected metric…</div></div>
          ) : historyError ? (
            <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900"><div className="font-semibold">Metric change history unavailable</div><p className="mt-1">{historyError}</p><button type="button" onClick={() => setHistoryReload((value) => value + 1)} className="mt-3 rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs font-semibold">Retry metric history</button></div>
          ) : history ? <>
            <div className="mt-4 flex flex-col gap-3 rounded-xl border border-blue-200 bg-gradient-to-r from-blue-50/80 via-white to-cyan-50/70 p-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="max-w-3xl"><div className="text-xs font-semibold uppercase tracking-wide text-blue-950">Change analysis across the selected period</div><p className="mt-1 text-sm leading-6 text-blue-950">Every row compares adjacent observations within one eligible source series. Differences are descriptive; materiality and whether a direction is favourable remain owner-governed.</p></div>
              <a href={`/workspace/${workspaceId}/trust-intelligence/stability-trend`} className="shrink-0 rounded-lg border border-blue-300 bg-white px-3 py-2 text-xs font-semibold text-blue-950 hover:bg-blue-100">Open Stability &amp; Trend history</a>
            </div>

            {comparablePairs.length ? (
              <div className="mt-4 max-h-[640px] space-y-3 overflow-y-auto pr-1" aria-label="Comparable observation intervals">
                {comparablePairs.map((pair) => {
                  const seriesLabel = displaySeriesName(pair.series);
                  const changed = pair.delta !== 0;
                  return (
                    <article key={pair.pairId} className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
                      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 bg-gradient-to-r from-white to-cyan-50/50 px-4 py-3 sm:px-5">
                        <div><div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-cyan-800">{changed ? "Observed numerical change" : "No numerical difference observed"} · Interval {pair.pairOrdinal}</div><h4 className="mt-1 text-sm font-semibold text-slate-950">{seriesLabel}</h4><p className="mt-1 text-xs text-slate-500">{humanLabel(pair.series.lineage_class, "Canonical lineage")}</p></div>
                        <StateBadge value={humanLabel(changed ? "VALUE_CHANGED" : "NO_NUMERIC_DIFFERENCE")}/>
                      </div>
                      <div className="grid gap-3 p-4 md:grid-cols-[1fr_auto_1fr] sm:p-5">
                        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Previous observation</div><div className="mt-2 break-words text-lg font-semibold text-slate-900">{formatMetricValue(pair.previousValue, pair.previous)}</div><div className="mt-1 text-xs text-slate-500">{formatDate(timestampOf(pair.previous))}</div><div className="mt-2 text-[10px] text-slate-500">Claim {safeText(pair.previous.claim_id)} · version {safeText(pair.previous.version_number)}</div></div>
                        <div className="flex items-center justify-center text-slate-400"><span className="rounded-full border border-slate-200 bg-white px-3 py-1 text-[10px] font-semibold uppercase tracking-wide">to</span></div>
                        <div className="rounded-xl border border-cyan-200 bg-cyan-50/50 p-4"><div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-cyan-800">Current observation</div><div className="mt-2 break-words text-lg font-semibold text-slate-950">{formatMetricValue(pair.currentValue, pair.current)}</div><div className="mt-1 text-xs text-slate-500">{formatDate(timestampOf(pair.current))}</div><div className="mt-2 text-[10px] text-slate-500">Claim {safeText(pair.current.claim_id)} · version {safeText(pair.current.version_number)}</div></div>
                      </div>
                      <div className="grid gap-3 border-t border-slate-100 bg-slate-50/70 p-4 sm:grid-cols-2 xl:grid-cols-4 sm:px-5">
                        <Detail label="Absolute observed difference · display only" value={`${pair.delta > 0 ? "+" : ""}${formatMetricValue(pair.delta, pair.current)}`}/>
                        <Detail label="Relative change vs prior · display only" value={pair.previousValue > 0 ? `${(((pair.currentValue - pair.previousValue) / pair.previousValue) * 100).toFixed(2)}%` : "Not established (prior value is not positive)"}/>
                        <Detail label="Elapsed observation interval" value={formatElapsed(pair.elapsedMs)}/>
                        <Detail label="Materiality / direction" value="Not inferred by this observatory"/>
                      </div>
                    </article>
                  );
                })}
              </div>
            ) : (
              <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-sm leading-6 text-amber-950">
                <div className="font-semibold">No comparable previous/current pair established</div>
                <p className="mt-1">{numericPointCount === 0 ? "No timestamped numeric observations are available in the selected window." : `The selected metric has ${numericPointCount} timestamped numeric observation${numericPointCount === 1 ? "" : "s"} across ${filteredSeries.length} source series, but none currently supports an eligible before/after comparison.`} No numerical change or materiality determination is inferred across independent or incompatible series.</p>
                {independentSeriesCount > 0 ? <p className="mt-2">{independentSeriesCount} source series are explicitly identified as independent; they remain separate and are not joined into a revision sequence.</p> : null}
              </div>
            )}

            <SectionCard title="Comparison eligibility register" description="One row per source series. Full historical charting and exact point inspection remain available in Stability &amp; Trend." className="mt-4 border-slate-200">
              {seriesDiagnostics.length ? (
                <div className="overflow-x-auto"><table className="min-w-full text-left text-sm"><thead><tr className="border-b border-slate-200 bg-cyan-50/70 text-[9px] uppercase tracking-[0.13em] text-slate-600"><th className="px-3 py-3">Source series</th><th className="px-3 py-3">Numeric observations</th><th className="px-3 py-3">Latest observed</th><th className="px-3 py-3">Lineage</th><th className="px-3 py-3">Comparison status</th></tr></thead><tbody className="divide-y divide-slate-100">{seriesDiagnostics.map((item, index) => { const latest = seriesLatestPoint(item.series); return <tr key={safeText(item.series.series_id, String(index))} className="align-top"><td className="px-3 py-3 text-xs font-semibold text-slate-800">{displaySeriesName(item.series)}</td><td className="px-3 py-3 text-xs text-slate-700">{item.numericPoints.length}</td><td className="px-3 py-3 text-xs text-slate-600">{latest ? formatDate(timestampOf(latest)) : "Not established"}</td><td className="px-3 py-3 text-xs text-slate-600">{humanLabel(item.series.lineage_class, "Lineage unknown")}</td><td className="px-3 py-3"><div><StateBadge value={humanLabel(item.eligible ? "COMPARABLE_PAIR_AVAILABLE" : item.series.comparability_status ?? "NOT_ESTABLISHED")}/><p className="mt-1 max-w-sm text-[11px] leading-5 text-slate-500">{seriesReasonForDisplay(item.series, item.eligible, item.reason)}</p></div></td></tr>; })}</tbody></table></div>
              ) : <EmptyState title="No source series returned" description="The selected metric remains in the catalogue, but the history projection returned no source series for this observation window."/>}
            </SectionCard>
          </> : null}
        </> : !catalogLoading && !catalogError ? (
          <div className="mt-4"><EmptyState title="Select a metric to inspect changes" description="Choose a canonical TPS/DAS metric to load its source history and determine whether a valid previous/current comparison exists."/></div>
        ) : null}

        <div className="mt-4 rounded-xl border border-blue-200 bg-blue-50/70 p-4 text-xs leading-5 text-blue-950"><div className="font-semibold">Interpretation boundary</div><p className="mt-1">A numerical difference is an observed comparison, not automatically a material event. Materiality, affected-scope resolution and revalidation status are shown only when recorded by Temporal Trust. This page does not recalculate TPS/DAS metrics, infer missing lineage or classify a change as favourable or adverse without an owned methodology.</p></div>
      </SectionCard>
      </div>

      <SectionCard title="Data ownership and current limitations" description="Read-path provenance and the boundary between recorded events and metric observations." className="border-blue-200">
        <DefinitionGrid entries={[
          { label: "Event source", value: "Temporal change event ledger" },
          { label: "Event scope", value: "Workspace-wide recorded analytical change observations; trust-state snapshots excluded" },
          { label: "Event owner", value: "Temporal Trust" },
          { label: "Metric history source", value: humanLabel(history?.source ?? "Canonical Claim Operations analytical history") },
          { label: "Metric owners", value: "TPS / DAS" },
          { label: "Event materiality", value: "Source-recorded; not recalculated here" },
          { label: "History basis", value: "Materialized canonical Claim Operations projections" },
        ]}/>
        <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-sm leading-6 text-amber-950"><div className="font-semibold">Known limitations</div><ul className="mt-2 list-disc space-y-1 pl-5"><li>The event register displays events already recorded in the workspace Temporal Trust ledger; an empty register does not establish that no underlying metric changed.</li><li>Metric comparisons use materialized Claim Operations projections. Updated TPS/DAS outputs must pass through the existing canonical materialization workflow.</li><li>A pair is withheld unless the source contract and the observed points support compatible units, chronology and lineage.</li><li>Unknown materiality, missing source references and incomparable methodologies remain unresolved rather than being inferred in this interface.</li></ul></div>
      </SectionCard>
    </div>
  );
}
