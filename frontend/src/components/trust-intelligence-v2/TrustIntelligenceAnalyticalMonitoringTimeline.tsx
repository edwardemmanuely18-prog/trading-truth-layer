"use client";

import React, { useMemo, useState } from "react";
import { SectionCard } from "./TrustIntelligencePrimitives";
import { titleCase } from "./TrustIntelligenceUtils";
import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";

type RecordValue = Record<string, unknown>;
type Owner = "TPS" | "DAS" | "TVS" | "IEC" | "OTHER";
type OwnerFilter = "ALL" | "TPS" | "DAS" | "TVS" | "IEC";
type WindowFilter = "ALL" | "7D" | "30D" | "90D" | "1Y";

type Point = {
  timestamp: string;
  key: string;
  label: string;
  owner: Owner;
  state: string;
  claim_id?: number | null;
  version_number?: number | null;
  generated_at?: string | null;
  claim_type?: string | null;
  value?: unknown;
  unit?: string | null;
  methodology?: string | null;
  change_status?: string | null;
  prior_value?: unknown;
  previous_value?: unknown;
  materiality?: string | null;
  event_type?: string | null;
  revalidation_required?: boolean;
  evidence_id?: string | null;
  source_system_id?: string | null;
  value_disclosed?: boolean;
  scope_status?: string | null;
  mapping_status?: string | null;
};

type Pillar = {
  pillar: string;
  label: string;
  points: Point[];
};

type EventGranularity = "DAY" | "WEEK" | "MONTH" | "QUARTER";

type ObservationRef = {
  owner: Owner;
  label: string;
  key: string;
  timestamp: string;
  claimId: number | null;
  versionNumber: number | null;
  evidenceId?: string | null;
  sourceSystemId?: string | null;
  state: string;
  value?: unknown;
  valueDisclosed?: boolean;
  unit?: string | null;
  methodology?: string | null;
  changeStatus?: string | null;
  priorValue?: unknown;
  previousValue?: unknown;
  scopeStatus?: string | null;
  mappingStatus?: string | null;
};

type EventBucket = {
  pillar: string;
  key: string;
  start: number;
  end: number;
  total: number;
  tps: number;
  das: number;
  tvs: number;
  iec: number;
  other: number;
  computed: number;
  unavailable: number;
  changeCount: number;
  materialChangeCount: number;
  revalidationCount: number;
  sampleLabels: string[];
  observationRefs: ObservationRef[];
};

type EventColumn = {
  key: string;
  start: number;
  end: number;
};

type Inspection = {
  bucket: EventBucket;
  pillarLabel: string;
  rowIndex: number;
  columnIndex: number;
  xPercent: number;
  yPercent: number;
};

const EXPLICIT_ANALYTICAL_CHANGE_STATES = new Set([
  "CHANGED",
  "VALUE_CHANGED",
  "INCREASED",
  "DECREASED",
  "MOVED",
  "DIFFERENT",
  "MATERIAL_CHANGE",
]);

const OWNER_META: Record<Owner, { label: string; segment: string; accent: string; soft: string }> = {
  TPS: { label: "TPS", segment: "bg-sky-400", accent: "text-sky-300", soft: "bg-sky-400/10" },
  DAS: { label: "DAS", segment: "bg-teal-400", accent: "text-teal-300", soft: "bg-teal-400/10" },
  TVS: { label: "TVS", segment: "bg-amber-400", accent: "text-amber-300", soft: "bg-amber-400/10" },
  IEC: { label: "IEC", segment: "bg-violet-400", accent: "text-violet-300", soft: "bg-violet-400/10" },
  OTHER: { label: "Other", segment: "bg-slate-400", accent: "text-slate-300", soft: "bg-slate-400/10" },
};

function record(value: unknown): RecordValue {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as RecordValue)
    : {};
}

function text(value: unknown, fallback = "—"): string {
  if (typeof value === "string" && value.trim()) return value.trim();
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return fallback;
}

function epoch(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) {
    return value < 10_000_000_000 ? value * 1000 : value;
  }
  if (typeof value !== "string" || !value.trim()) return null;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function normalizeOwner(value: unknown): Owner {
  const normalized = text(value, "OTHER").toUpperCase();
  if (normalized === "TPS") return "TPS";
  if (normalized === "DAS") return "DAS";
  if (normalized === "TVS") return "TVS";
  if (normalized === "IEC") return "IEC";
  return "OTHER";
}

function displayLabel(value: unknown): string {
  const normalized = text(value, "Unknown").replace(/[_-]+/g, " ").trim();
  return normalized
    .toLowerCase()
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

function formatDate(value: unknown, presentation: ReturnType<typeof useTIWorkspacePresentation>): string {
  if (value === null || value === undefined || value === "") return "Not established";
  return presentation.formatDate(value, "Not established");
}

function formatDateTime(value: unknown, presentation: ReturnType<typeof useTIWorkspacePresentation>): string {
  if (value === null || value === undefined || value === "") return "Timestamp not supplied";
  return presentation.formatTimestamp(value, "Timestamp not supplied");
}

function formatEventPeriod(start: number, end: number, granularity: EventGranularity, presentation: ReturnType<typeof useTIWorkspacePresentation>): string {
  const startDate = new Date(start);
  const endDate = new Date(end);
  if (granularity === "DAY") {
    return presentation.formatDate(start);
  }
  if (granularity === "WEEK") {
    return `${presentation.formatAxisDate(start, { month: "short", day: "numeric" })} – ${presentation.formatDate(end)}`;
  }
  if (granularity === "MONTH") {
    return presentation.formatAxisDate(start, { month: "short", year: "numeric" });
  }
  const quarter = Math.floor(startDate.getUTCMonth() / 3) + 1;
  return `Q${quarter} ${startDate.getUTCFullYear()}`;
}

function eventLabel(start: number, granularity: EventGranularity, presentation: ReturnType<typeof useTIWorkspacePresentation>): string {
  const date = new Date(start);
  if (granularity === "DAY") {
    return presentation.formatAxisDate(start, { month: "short", day: "2-digit" });
  }
  if (granularity === "WEEK") {
    return presentation.formatAxisDate(start, { month: "short", day: "numeric" });
  }
  if (granularity === "MONTH") {
    return presentation.formatAxisDate(start, { month: "short" });
  }
  return `Q${Math.floor(date.getUTCMonth() / 3) + 1}`;
}

function eventDayKey(timestamp: number): number {
  const date = new Date(timestamp);
  date.setHours(0, 0, 0, 0);
  return date.getTime();
}

function startOfWeek(timestamp: number): number {
  const date = new Date(timestamp);
  date.setHours(0, 0, 0, 0);
  const day = date.getDay();
  const delta = day === 0 ? 6 : day - 1;
  date.setDate(date.getDate() - delta);
  return date.getTime();
}

function startOfMonth(timestamp: number): number {
  const date = new Date(timestamp);
  date.setHours(0, 0, 0, 0);
  date.setDate(1);
  return date.getTime();
}

function startOfQuarter(timestamp: number): number {
  const date = new Date(timestamp);
  date.setHours(0, 0, 0, 0);
  date.setMonth(Math.floor(date.getMonth() / 3) * 3, 1);
  return date.getTime();
}

function nextBucketStart(start: number, granularity: EventGranularity): number {
  const date = new Date(start);
  if (granularity === "DAY") date.setDate(date.getDate() + 1);
  else if (granularity === "WEEK") date.setDate(date.getDate() + 7);
  else if (granularity === "MONTH") date.setMonth(date.getMonth() + 1);
  else date.setMonth(date.getMonth() + 3);
  return date.getTime();
}

function bucketBounds(timestamp: number, granularity: EventGranularity): EventColumn {
  const start = granularity === "DAY"
    ? eventDayKey(timestamp)
    : granularity === "WEEK"
      ? startOfWeek(timestamp)
      : granularity === "MONTH"
        ? startOfMonth(timestamp)
        : startOfQuarter(timestamp);
  return { key: `${granularity}:${start}`, start, end: nextBucketStart(start, granularity) - 1 };
}

function chooseGranularity(points: Point[]): EventGranularity {
  const days = new Set<number>();
  for (const point of points) {
    const time = epoch(point.timestamp);
    if (time != null) days.add(eventDayKey(time));
  }
  const eventDays = days.size;
  if (eventDays <= 45) return "DAY";
  if (eventDays <= 180) return "WEEK";
  if (eventDays <= 730) return "MONTH";
  return "QUARTER";
}

function buildEventColumns(points: Point[], granularity: EventGranularity): EventColumn[] {
  const unique = new Map<string, EventColumn>();
  for (const point of points) {
    const time = epoch(point.timestamp);
    if (time == null) continue;
    const bucket = bucketBounds(time, granularity);
    unique.set(bucket.key, bucket);
  }
  return [...unique.values()].sort((a, b) => a.start - b.start);
}

function buildEventBuckets(
  points: Point[],
  columns: EventColumn[],
  pillar: string,
  granularity: EventGranularity,
): EventBucket[] {
  const byKey = new Map<string, EventBucket>();
  for (const column of columns) {
    byKey.set(column.key, {
      pillar,
      key: column.key,
      start: column.start,
      end: column.end,
      total: 0,
      tps: 0,
      das: 0,
      tvs: 0,
      iec: 0,
      other: 0,
      computed: 0,
      unavailable: 0,
      changeCount: 0,
      materialChangeCount: 0,
      revalidationCount: 0,
      sampleLabels: [],
      observationRefs: [],
    });
  }

  for (const point of points) {
    const time = epoch(point.timestamp);
    if (time == null) continue;
    const key = bucketBounds(time, granularity).key;
    const bucket = byKey.get(key);
    if (!bucket) continue;
    bucket.total += 1;
    if (point.owner === "TPS") bucket.tps += 1;
    else if (point.owner === "DAS") bucket.das += 1;
    else if (point.owner === "TVS") bucket.tvs += 1;
    else if (point.owner === "IEC") bucket.iec += 1;
    else bucket.other += 1;
    if (point.owner !== "IEC" && (point.state === "COMPUTED" || point.state === "ASSESSED")) bucket.computed += 1;
    if (point.owner !== "IEC" && (point.state === "UNAVAILABLE" || point.state === "INSUFFICIENT" || point.state === "NOT_ASSESSED")) bucket.unavailable += 1;
    if (point.owner !== "IEC" && EXPLICIT_ANALYTICAL_CHANGE_STATES.has(String(point.change_status ?? "").trim().toUpperCase())) bucket.changeCount += 1;
    // IEC source-native flags are not Temporal Trust material events or
    // specialist analytical changes; keep those populations separate.
    if (point.owner !== "IEC" && String(point.materiality ?? "").trim().toUpperCase() === "MATERIAL") bucket.materialChangeCount += 1;
    if (point.owner !== "IEC" && point.revalidation_required === true) bucket.revalidationCount += 1;
    if (bucket.sampleLabels.length < 5 && point.label) bucket.sampleLabels.push(point.label);
    bucket.observationRefs.push({
      owner: point.owner,
      label: point.label,
      key: point.key,
      timestamp: point.timestamp,
      claimId: point.claim_id ?? null,
      versionNumber: point.version_number ?? null,
      evidenceId: point.evidence_id ?? null,
      sourceSystemId: point.source_system_id ?? null,
      state: point.state,
      value: point.value,
      valueDisclosed: point.value_disclosed === true,
      unit: point.unit ?? null,
      methodology: point.methodology ?? null,
      changeStatus: point.change_status ?? null,
      priorValue: point.prior_value,
      previousValue: point.previous_value,
      scopeStatus: point.scope_status ?? null,
      mappingStatus: point.mapping_status ?? null,
    });
  }

  return columns.map((column) => byKey.get(column.key)!).filter(Boolean);
}

function windowLabel(start: number | null, end: number | null, presentation: ReturnType<typeof useTIWorkspacePresentation>): string {
  if (start == null || end == null) return "Observation window not established";
  return `${formatDate(start, presentation)} → ${formatDate(end, presentation)}`;
}

function segmentCount(bucket: EventBucket, owner: Owner): number {
  if (owner === "TPS") return bucket.tps;
  if (owner === "DAS") return bucket.das;
  if (owner === "TVS") return bucket.tvs;
  if (owner === "IEC") return bucket.iec;
  return bucket.other;
}
export default function TrustIntelligenceAnalyticalMonitoringTimeline({
  analytical,
}: {
  analytical: RecordValue;
}) {
  const presentation = useTIWorkspacePresentation();
  const [ownerFilter, setOwnerFilter] = useState<OwnerFilter>("ALL");
  const [windowFilter, setWindowFilter] = useState<WindowFilter>("ALL");
  const [hovered, setHovered] = useState<Inspection | null>(null);
  const [pinned, setPinned] = useState<Inspection | null>(null);

  const timeline = record(analytical.monitoring_timeline);
  const rawPillars = Array.isArray(timeline.pillars) ? timeline.pillars : [];
  const iecTimeline = record(timeline.iec_source_metric_timeline);
  const iecPillars = Array.isArray(iecTimeline.pillars) ? iecTimeline.pillars.map(record) : [];
  const iecChartRows: RecordValue[] = iecPillars.map((pillar) => {
    const points = (Array.isArray(pillar.points) ? pillar.points : []).map((rawPoint) => {
      const item = record(rawPoint);
      const disclosed = item.value_disclosed === true;
      const reportedValue = item.source_reported_value ?? item.value;
      return {
        ...item,
        timestamp: text(item.timestamp, text(item.reported_at, "")),
        key: text(item.metric_key, text(item.native_metric_key, text(item.evidence_id, "IEC source metric"))),
        label: text(item.label, text(item.metric_label, text(item.metric_key, "IEC source metric"))),
        owner: "IEC",
        state: "SOURCE_REPORTED",
        claim_id: typeof item.claim_id === "number" ? item.claim_id : null,
        version_number: typeof item.version_number === "number" ? item.version_number : null,
        value: disclosed ? reportedValue : null,
        unit: item.source_reported_currency ?? item.currency ?? item.unit ?? null,
        value_disclosed: disclosed,
        evidence_id: item.evidence_id == null ? null : String(item.evidence_id),
        source_system_id: item.source_system_id == null ? null : String(item.source_system_id),
        scope_status: item.scope_status == null ? (item.eligible_for_claim === true ? "IN_SCOPE" : item.eligible_for_claim === false ? "OUT_OF_SCOPE" : null) : String(item.scope_status),
        mapping_status: item.mapping_status == null ? null : String(item.mapping_status),
      };
    });
    return { pillar: text(pillar.pillar, "UNKNOWN"), points };
  });

  const combinedPillarRows = useMemo(() => {
    const merged = new Map<string, { pillar: string; points: unknown[] }>();
    for (const raw of rawPillars) {
      const value = record(raw);
      const pillar = text(value.pillar, "UNKNOWN").toUpperCase();
      const existing = merged.get(pillar) ?? { pillar, points: [] };
      existing.points.push(...(Array.isArray(value.points) ? value.points : []));
      merged.set(pillar, existing);
    }
    for (const value of iecChartRows) {
      const pillar = text(value.pillar, "UNKNOWN").toUpperCase();
      const existing = merged.get(pillar) ?? { pillar, points: [] };
      existing.points.push(...(Array.isArray(value.points) ? value.points : []));
      merged.set(pillar, existing);
    }
    return [...merged.values()];
  }, [rawPillars, iecChartRows]);

  const pillars = useMemo<Pillar[]>(() => combinedPillarRows
    .map((raw) => {
      const value = record(raw);
      const points = (Array.isArray(value.points) ? value.points : [])
        .map((point) => {
          const item = record(point);
          return {
            timestamp: text(item.timestamp, ""),
            key: text(item.key, "Observation"),
            label: text(item.label, text(item.key, "Observation")),
            owner: normalizeOwner(item.owner),
            state: text(item.state, "UNKNOWN").toUpperCase(),
            claim_id: typeof item.claim_id === "number" ? item.claim_id : null,
            version_number: typeof item.version_number === "number" ? item.version_number : null,
            generated_at: item.generated_at == null ? null : String(item.generated_at),
            claim_type: item.claim_type == null ? null : String(item.claim_type),
            value: item.value,
            unit: item.unit == null ? null : String(item.unit),
            methodology: item.methodology == null ? null : String(item.methodology),
            change_status: item.change_status == null ? null : String(item.change_status),
            prior_value: item.prior_value,
            previous_value: item.previous_value,
            materiality: item.materiality == null ? null : String(item.materiality),
            event_type: item.event_type == null ? null : String(item.event_type),
            revalidation_required: item.revalidation_required === true,
            evidence_id: item.evidence_id == null ? null : String(item.evidence_id),
            source_system_id: item.source_system_id == null ? null : String(item.source_system_id),
            value_disclosed: item.value_disclosed === true,
            scope_status: item.scope_status == null ? null : String(item.scope_status),
            mapping_status: item.mapping_status == null ? null : String(item.mapping_status),
          } satisfies Point;
        })
        .filter((point) => epoch(point.timestamp) != null)
        .filter((point) => ownerFilter === "ALL" || point.owner === ownerFilter)
        .sort((a, b) => (epoch(a.timestamp) ?? 0) - (epoch(b.timestamp) ?? 0));

      return {
        pillar: text(value.pillar, "UNKNOWN").toUpperCase(),
        label: displayLabel(value.pillar),
        points,
      } satisfies Pillar;
    })
    .filter((pillar) => pillar.points.length > 0), [combinedPillarRows, ownerFilter]);

  const canonicalPoints = pillars.flatMap((pillar) => pillar.points);
  const canonicalTimes = canonicalPoints
    .map((point) => epoch(point.timestamp))
    .filter((value): value is number => value != null);
  const canonicalEnd = canonicalTimes.length ? Math.max(...canonicalTimes) : null;

  const windowMilliseconds =
    windowFilter === "7D" ? 7 * 24 * 60 * 60 * 1000 :
    windowFilter === "30D" ? 30 * 24 * 60 * 60 * 1000 :
    windowFilter === "90D" ? 90 * 24 * 60 * 60 * 1000 :
    windowFilter === "1Y" ? 365 * 24 * 60 * 60 * 1000 : null;

  const filteredStart = canonicalEnd != null && windowMilliseconds != null
    ? canonicalEnd - windowMilliseconds
    : null;

  const visiblePillars = pillars
    .map((pillar) => ({
      ...pillar,
      points: pillar.points.filter((point) => {
        const timestamp = epoch(point.timestamp);
        return timestamp != null && (filteredStart == null || timestamp >= filteredStart);
      }),
    }))
    .filter((pillar) => pillar.points.length > 0);

  const allPoints = visiblePillars.flatMap((pillar) => pillar.points);
  const times = allPoints
    .map((point) => epoch(point.timestamp))
    .filter((value): value is number => value != null);
  const start = times.length ? Math.min(...times) : null;
  const end = times.length ? Math.max(...times) : null;
  const granularity = chooseGranularity(allPoints);
  const eventDayCount = new Set(
    allPoints
      .map((point) => epoch(point.timestamp))
      .filter((value): value is number => value != null)
      .map(eventDayKey),
  ).size;
  const columns = buildEventColumns(allPoints, granularity);

  const pillarBuckets = useMemo(() => {
    const map = new Map<string, EventBucket[]>();
    for (const pillar of visiblePillars) {
      map.set(pillar.pillar, buildEventBuckets(pillar.points, columns, pillar.pillar, granularity));
    }
    return map;
  }, [visiblePillars, columns, granularity]);

  const ownerPeaks = useMemo(() => {
    const peaks: Record<"TPS" | "DAS" | "TVS" | "IEC", number> = { TPS: 0, DAS: 0, TVS: 0, IEC: 0 };
    for (const buckets of pillarBuckets.values()) {
      for (const bucket of buckets) {
        peaks.TPS = Math.max(peaks.TPS, bucket.tps);
        peaks.DAS = Math.max(peaks.DAS, bucket.das);
        peaks.TVS = Math.max(peaks.TVS, bucket.tvs);
        peaks.IEC = Math.max(peaks.IEC, bucket.iec);
      }
    }
    return peaks;
  }, [pillarBuckets]);

  const tvsComponentClasses = new Set(
    allPoints
      .filter((point) => point.owner === "TVS")
      .map((point) => point.key)
      .filter((value) => Boolean(value && value !== "Observation")),
  ).size;

  const iecVisibleCount = allPoints.filter((point) => point.owner === "IEC").length;
  const specialistVisibleCount = allPoints.length - iecVisibleCount;

  const densityLabel = granularity === "DAY"
    ? "Event day"
    : granularity === "WEEK"
      ? "Event week"
      : granularity === "MONTH"
        ? "Event month"
        : "Event quarter";

  const axisLabelStep = Math.max(1, Math.ceil(columns.length / 12));
  const graphHeight = Math.max(380, visiblePillars.length * 78 + 92);

  function inspect(
    bucket: EventBucket,
    rowIndex: number,
    columnIndex: number,
    event: React.MouseEvent<HTMLButtonElement>,
    pin: boolean,
  ) {
    const parent = event.currentTarget.closest("[data-analytical-viewport]") as HTMLElement | null;
    const rect = parent?.getBoundingClientRect();
    const targetRect = event.currentTarget.getBoundingClientRect();
    const xPercent = rect
      ? ((targetRect.left + targetRect.width / 2 - rect.left) / rect.width) * 100
      : ((columnIndex + 0.5) / Math.max(1, columns.length)) * 100;
    const yPercent = rect
      ? ((targetRect.top + targetRect.height / 2 - rect.top) / rect.height) * 100
      : ((rowIndex + 0.5) / Math.max(1, visiblePillars.length)) * 100;
    const detail = {
      bucket,
      pillarLabel: visiblePillars[rowIndex]?.label ?? displayLabel(bucket.pillar),
      rowIndex,
      columnIndex,
      xPercent,
      yPercent,
    } satisfies Inspection;
    if (pin) {
      setPinned((current) => (current?.bucket.key === bucket.key && current?.rowIndex === rowIndex ? null : detail));
      setHovered(null);
    } else if (pinned == null) {
      setHovered(detail);
    }
  }

  const active = pinned ?? hovered;

  return (
    <SectionCard
      title="Analytical monitoring over time"
      description="An event-driven timeline across all lower pillars. TPS, DAS and TVS specialist outputs share the visual with a separate IEC source-reported channel. Omitted dates are not zero observations and are not interpolated; IEC values are not treated as independently verified or mixed into specialist computed-coverage counts."
      className="mt-5"
    >
      <div className="mb-4 grid gap-2 sm:grid-cols-3 xl:grid-cols-4 2xl:grid-cols-4">
        {[
          ["Window", windowLabel(start, end, presentation)],
          ["Pillars", `${visiblePillars.length} / 11 observed`],
          ["Specialist observations", String(specialistVisibleCount)],
          ["IEC source records", String(iecVisibleCount)],
          ["Observed event days", String(eventDayCount)],
          ["Explicit analytical changes", String(Array.from(pillarBuckets.values()).flat().reduce((sum, bucket) => sum + bucket.changeCount, 0))],
          ["Material events", String(Array.from(pillarBuckets.values()).flat().reduce((sum, bucket) => sum + bucket.materialChangeCount, 0))],
          ["Resolution", densityLabel],
        ].map(([heading, value]) => (
          <div key={heading} className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-3">
            <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">{heading}</div>
            <div className="mt-1 text-sm font-semibold text-slate-950">{value}</div>
          </div>
        ))}
      </div>

      {visiblePillars.length && start != null && end != null && columns.length ? (
        <>
          <div
            data-analytical-viewport
            className="relative overflow-visible rounded-2xl border border-slate-800 bg-[#020617]"
            style={{ minHeight: graphHeight }}
            onClick={() => { setPinned(null); setHovered(null); }}
          >
            <div className="px-3 pb-3 pt-4 sm:px-4 sm:pt-5">
              <div className="grid grid-cols-[118px_minmax(0,1fr)_118px] items-end gap-2 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">
                <div>Lower pillar</div>
                <div className="min-w-0">
                  <div className="flex min-w-0" style={{ display: "grid", gridTemplateColumns: `repeat(${columns.length}, minmax(0, 1fr))` }}>
                    {columns.map((column, index) => (
                      <span key={column.key} className={`min-w-0 text-center text-[9px] ${index % axisLabelStep === 0 ? "text-slate-500" : "text-transparent"}`}>
                        {index % axisLabelStep === 0 ? eventLabel(column.start, granularity, presentation) : "·"}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="text-right">Latest observation</div>
              </div>

              <div className="mt-3 space-y-1.5">
                {visiblePillars.map((pillar, rowIndex) => {
                  const buckets = pillarBuckets.get(pillar.pillar) ?? [];
                  const bucketByKey = new Map(buckets.map((bucket) => [bucket.key, bucket]));
                  const latest = pillar.points[pillar.points.length - 1];
                  return (
                    <div
                      key={pillar.pillar}
                      className="grid grid-cols-[118px_minmax(0,1fr)_118px] items-center gap-2 rounded-xl border border-white/[0.045] bg-white/[0.012] px-2 py-2"
                    >
                      <div className="min-w-0">
                        <div className="truncate text-[10px] font-semibold text-slate-200">{pillar.label}</div>
                        <div className="mt-0.5 text-[9px] uppercase tracking-[0.12em] text-slate-500">{pillar.points.length} observations</div>
                      </div>

                      <div className="grid min-w-0 gap-1" style={{ gridTemplateColumns: `repeat(${columns.length}, minmax(0,1fr))` }}>
                        {columns.map((column, columnIndex) => {
                          const bucket = bucketByKey.get(column.key);
                          const count = bucket?.total ?? 0;
                          const isActive = active?.bucket.key === column.key && active?.rowIndex === rowIndex;
                          return count > 0 && bucket ? (
                            <button
                              key={column.key}
                              type="button"
                              aria-label={`${pillar.label}, ${formatEventPeriod(bucket.start, bucket.end, granularity, presentation)}, ${count} observations`}
                              className={`relative min-w-0 rounded-md border px-0.5 py-1.5 text-left transition ${
                                isActive
                                  ? "border-cyan-300/70 bg-cyan-300/[0.10] shadow-[0_0_0_1px_rgba(34,211,238,0.12)]"
                                  : "border-white/[0.045] bg-white/[0.012] hover:border-white/[0.12] hover:bg-white/[0.028]"
                              }`}
                              onMouseEnter={(event) => inspect(bucket, rowIndex, columnIndex, event, false)}
                              onFocus={(event) => inspect(bucket, rowIndex, columnIndex, event as unknown as React.MouseEvent<HTMLButtonElement>, false)}
                              onMouseLeave={() => { if (pinned == null) setHovered(null); }}
                              onBlur={() => { if (pinned == null) setHovered(null); }}
                              onClick={(event) => { event.stopPropagation(); inspect(bucket, rowIndex, columnIndex, event, true); }}
                            >
                              <div className="text-center text-[9px] font-semibold tabular-nums text-slate-500">{count}</div>
                              <div className="mt-1 space-y-0.5 px-0.5">
                                {(['TPS', 'DAS', 'TVS', 'IEC'] as const).map((owner) => {
                                  const ownerCount = segmentCount(bucket, owner);
                                  const scale = Math.max(1, ownerPeaks[owner]);
                                  const width = Math.max(0, Math.min(100, (ownerCount / scale) * 100));
                                  return (
                                    <div key={owner} className="h-1 overflow-hidden rounded-full bg-slate-900/90">
                                      <div className={`h-full rounded-full ${OWNER_META[owner].segment}`} style={{ width: `${width}%` }} />
                                    </div>
                                  );
                                })}
                              </div>
                              {bucket.changeCount > 0 || bucket.materialChangeCount > 0 || bucket.revalidationCount > 0 ? (
                                <div className="mt-1 flex items-center justify-center gap-1 text-[9px] font-semibold uppercase tracking-[0.08em]">
                                  {bucket.changeCount > 0 ? <span className="rounded-sm bg-blue-500/20 px-1 py-0.5 text-blue-500">Δ{bucket.changeCount}</span> : null}
                                  {bucket.materialChangeCount > 0 ? <span className="rounded-sm bg-amber-500/20 px-1 py-0.5 text-amber-500">M{bucket.materialChangeCount}</span> : null}
                                  {bucket.revalidationCount > 0 ? <span className="rounded-sm bg-rose-500/20 px-1 py-0.5 text-rose-500">R{bucket.revalidationCount}</span> : null}
                                </div>
                              ) : null}
                            </button>
                          ) : (
                            <div
                              key={column.key}
                              aria-hidden="true"
                              className="min-w-0 rounded-md border border-white/[0.025] bg-white/[0.006] px-0.5 py-1.5"
                            >
                              <div className="h-[8px]" />
                              <div className="mt-1 space-y-0.5 px-0.5">
                                {(['TPS', 'DAS', 'TVS', 'IEC'] as const).map((owner) => <div key={owner} className="h-1 rounded-full bg-slate-950" />)}
                              </div>
                            </div>
                          );
                        })}
                      </div>

                      <div className="min-w-0 text-right">
                        {latest ? (
                          <>
                            <div className={`text-[9px] font-semibold uppercase tracking-[0.12em] ${OWNER_META[latest.owner].accent}`}>{latest.owner}</div>
                            <div className="mt-0.5 truncate text-[9px] text-slate-500">{latest.label}</div>
                            <div className="mt-0.5 text-[9px] text-slate-600">{formatDate(latest.timestamp, presentation)}</div>
                          </>
                        ) : <div className="text-[9px] uppercase tracking-[0.14em] text-slate-700">No observation</div>}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            {active ? (
              <div
                className="pointer-events-auto absolute z-[60] w-[330px] max-w-[calc(100%-1.5rem)]"
                style={{
                  left: `${Math.min(78, Math.max(4, active.xPercent))}%`,
                  top: `${Math.min(82, Math.max(7, active.yPercent + 4))}%`,
                  transform: active.xPercent > 70 ? "translateX(-100%)" : active.xPercent < 30 ? "translateX(0)" : "translateX(-50%)",
                }}
                onClick={(event) => event.stopPropagation()}
              >
                <div className="rounded-xl border border-cyan-400/30 bg-slate-950/98 p-3 text-left shadow-2xl backdrop-blur">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-cyan-300">{pinned ? "Pinned event bucket" : "Event bucket"}</div>
                      <div className="mt-1 text-xs font-semibold text-white">{active.pillarLabel} · {formatEventPeriod(active.bucket.start, active.bucket.end, granularity, presentation)}</div>
                      <div className="mt-1 text-[9px] text-slate-500">{titleCase(densityLabel)} · {active.bucket.observationRefs.length < active.bucket.total ? `showing ${active.bucket.observationRefs.length} of ${active.bucket.total}` : `${active.bucket.total} observations`}</div>
                    </div>
                    <div className="text-right">
                      <div className="text-[9px] uppercase tracking-[0.12em] text-slate-500">Observations</div>
                      <div className="mt-1 text-sm font-semibold tabular-nums text-white">{active.bucket.total}</div>
                    </div>
                  </div>
                  <div className="mt-3 grid grid-cols-4 gap-2">
                    {(['TPS', 'DAS', 'TVS', 'IEC'] as const).map((owner) => (
                      <div key={owner} className={`rounded-lg ${OWNER_META[owner].soft} px-2 py-1.5`}>
                        <div className={`text-[9px] uppercase tracking-[0.12em] ${OWNER_META[owner].accent}`}>{owner}</div>
                        <div className="mt-0.5 text-xs font-semibold text-white">{segmentCount(active.bucket, owner)}</div>
                      </div>
                    ))}
                  </div>
                  <div className="mt-2 grid grid-cols-2 gap-2 text-[9px]">
                    <div className="rounded-lg border border-white/5 bg-white/[0.025] px-2 py-1.5 text-slate-300"><span className="text-slate-500">Computed / assessed</span><span className="ml-2 font-semibold text-white">{active.bucket.computed}</span></div>
                    <div className="rounded-lg border border-white/5 bg-white/[0.025] px-2 py-1.5 text-slate-300"><span className="text-slate-500">Unavailable</span><span className="ml-2 font-semibold text-white">{active.bucket.unavailable}</span></div>
                    <div className="rounded-lg border border-blue-400/10 bg-blue-400/[0.04] px-2 py-1.5 text-blue-100"><span className="text-blue-300/70">Analytical changes</span><span className="ml-2 font-semibold text-white">{active.bucket.changeCount}</span></div>
                    <div className="rounded-lg border border-amber-400/10 bg-amber-400/[0.04] px-2 py-1.5 text-amber-100"><span className="text-amber-300/70">Material / revalidation</span><span className="ml-2 font-semibold text-white">{active.bucket.materialChangeCount} / {active.bucket.revalidationCount}</span></div>
                  </div>
                  {active.bucket.observationRefs.length ? (
                    <div className="mt-3 border-t border-white/10 pt-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-400">Observation details</div>
                        <div className="text-[9px] tabular-nums text-slate-500">{active.bucket.observationRefs.length} records</div>
                      </div>
                      <div className="mt-2 max-h-[min(42vh,360px)] space-y-2 overflow-y-auto pr-1">
                        {active.bucket.observationRefs.map((ref, index) => (
                          <div key={`${ref.owner}:${ref.claimId ?? "c"}:${ref.versionNumber ?? "v"}:${ref.key}:${index}`} className="min-w-0 rounded-lg border border-white/[0.08] bg-white/[0.025] p-2.5 text-[10px]">
                            <div className="flex flex-wrap items-start justify-between gap-2">
                              <div className="min-w-0 flex-1">
                                <div className={`text-[9px] font-semibold uppercase tracking-[0.12em] ${OWNER_META[ref.owner].accent}`}>{ref.owner} · {titleCase(ref.state)}</div>
                                <div className="mt-0.5 break-words font-semibold leading-4 text-slate-100">{ref.label}</div>
                                <div className="mt-0.5 break-all text-[9px] leading-4 text-slate-500">{ref.claimId != null ? `Claim ${ref.claimId}` : "Claim not supplied"}{ref.versionNumber != null ? ` · Version ${ref.versionNumber}` : ""}{ref.evidenceId ? ` · Evidence ${ref.evidenceId}` : ""}</div>
                              </div>
                              {ref.owner === "IEC" ? <span className="shrink-0 rounded border border-violet-400/20 bg-violet-400/10 px-1.5 py-1 text-[8px] font-semibold uppercase text-violet-200">Source reported</span> : null}
                            </div>
                            <div className="mt-2 grid min-w-0 grid-cols-2 gap-x-3 gap-y-1.5 border-t border-white/[0.06] pt-2 text-[9px]">
                              <div className="min-w-0"><div className="text-slate-500">Value</div><div className="break-words text-slate-200">{ref.owner === "IEC" && ref.valueDisclosed !== true ? "Value not disclosed" : ref.value == null ? "Not supplied" : String(ref.value)}{ref.unit ? ` ${ref.unit}` : ""}</div></div>
                              <div className="min-w-0"><div className="text-slate-500">Observed at</div><div className="break-words text-slate-200">{formatDateTime(ref.timestamp, presentation)}</div></div>
                              <div className="min-w-0"><div className="text-slate-500">Source system</div><div className="break-all text-slate-200">{ref.sourceSystemId ?? "Not supplied"}</div></div>
                              <div className="min-w-0"><div className="text-slate-500">Method / change</div><div className="break-words text-slate-200">{ref.methodology ?? ref.changeStatus ?? "Not supplied"}</div></div>
                              {ref.owner === "IEC" ? <>
                                <div className="min-w-0"><div className="text-slate-500">Scope</div><div className="break-words text-slate-200">{titleCase(ref.scopeStatus, "Not established")}</div></div>
                                <div className="min-w-0"><div className="text-slate-500">Mapping</div><div className="break-words text-slate-200">{titleCase(ref.mappingStatus, "Not supplied")}</div></div>
                              </> : null}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null}
                  <div className="mt-3 border-t border-white/10 pt-2 text-[9px] uppercase tracking-[0.12em] text-slate-500">
                    {pinned ? "Pinned event · click empty chart space to release" : "Hover event · click event to pin"}
                  </div>
                </div>
              </div>
            ) : null}

            <div className="pointer-events-none absolute bottom-2 left-3 right-3 text-[9px] uppercase tracking-[0.13em] text-slate-700 sm:left-4 sm:right-4">
              Event-driven spacing · only observed periods are rendered · hover for inspection · click to pin · click empty chart space to release
            </div>
          </div>

          <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2 text-[9px] uppercase tracking-[0.12em] text-slate-500">
              {(['TPS', 'DAS', 'TVS', 'IEC'] as const).map((owner) => (
                <span key={owner} className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-white px-2.5 py-1.5">
                  <i className={`h-2 w-2 rounded-sm ${OWNER_META[owner].segment}`} />{OWNER_META[owner].label}
                </span>
              ))}
              <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1.5">{densityLabel} columns</span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {(['ALL', 'TPS', 'DAS', 'TVS', 'IEC'] as const).map((owner) => (
                <button
                  key={owner}
                  type="button"
                  onClick={() => { setOwnerFilter(owner); setPinned(null); setHovered(null); }}
                  className={`rounded-full border px-3 py-1.5 text-[9px] font-semibold uppercase tracking-[0.14em] transition ${ownerFilter === owner ? "border-slate-900 bg-slate-900 text-white" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}
                >{owner === "ALL" ? "All owners" : owner}</button>
              ))}
              {(['ALL', '7D', '30D', '90D', '1Y'] as const).map((window) => (
                <button
                  key={window}
                  type="button"
                  onClick={() => { setWindowFilter(window); setPinned(null); setHovered(null); }}
                  className={`rounded-full border px-3 py-1.5 text-[9px] font-semibold uppercase tracking-[0.14em] transition ${windowFilter === window ? "border-cyan-600 bg-cyan-600 text-white" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}
                >{window === "ALL" ? "All history" : window}</button>
              ))}
            </div>
          </div>
        </>
      ) : (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">
          No timestamped TPS, DAS, TVS or IEC observations are currently supplied to this Institutional Trust read model.
        </div>
      )}

      <div className="mt-4 rounded-xl border border-violet-200 bg-violet-50/50 px-3 py-2.5 text-[11px] leading-5 text-violet-900">
        IEC source-reported observations are included in the violet timeline channel. Select any populated pillar/time bucket to inspect its complete returned records, including source system, evidence ID, disclosed value, reporting time, scope and mapping. IEC records remain separate from TPS/DAS computed coverage and are not represented as independently verified.
      </div>
    </SectionCard>
  );
}
