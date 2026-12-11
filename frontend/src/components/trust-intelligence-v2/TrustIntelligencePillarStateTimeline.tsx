"use client";

import { useMemo, useState } from "react";
import type { CSSProperties } from "react";
import { isRecord, titleCase, stringValue } from "./TrustIntelligenceUtils";
import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";

const PILLARS = [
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

const STATE_ORDER = [
  "INSUFFICIENT",
  "LIMITED",
  "DEVELOPING",
  "ESTABLISHED",
  "SUPPORTED",
  "UNAVAILABLE",
  "NOT_ESTABLISHED",
] as const;

type StateValue = (typeof STATE_ORDER)[number] | string;
type WindowPreset = "7D" | "30D" | "90D" | "1Y" | "5Y" | "MAX" | "CUSTOM";
type Channel = "POSTURE" | "TVS" | "TEMPORAL";
type SelectedCluster = { channel: Channel; observations: Observation[] };

type Observation = {
  pillar: string;
  claimId: number | null;
  versionNumber: number | null;
  seriesId: number | null;
  state: StateValue;
  timestamp: string | null;
  verificationTimestamp: string | null;
  verificationTimestampBasis: string;
  temporalTimestamp: string | null;
  snapshotGeneratedAt: string | null;
  claimTitle: string | null;
  timeframe: Record<string, unknown>;
  verification: Record<string, unknown>;
  analytics: Record<string, unknown>;
  temporal: Record<string, unknown>;
  isCurrent: boolean;
  lineageKey: string;
  independent: boolean;
  lifecycle: unknown;
  snapshotState: unknown;
  source: unknown;
  methodology: unknown;
  claimScopeLabel: unknown;
  versionRelationship: unknown;
  parentClaimId: number | null;
  rootClaimId: number | null;
  explicitLineage: boolean;
  linkedVersionLineage: boolean;
};

type PackedMarker = {
  key: string;
  channel: Channel;
  x: number;
  anchorX: number;
  yOffset: number;
  members: Observation[];
  category: string;
  latest: boolean;
  jittered: boolean;
};

const STATE_META: Record<string, { label: string; colorClass: string; textClass: string; dotClass: string }> = {
  INSUFFICIENT: { label: "Insufficient", colorClass: "bg-rose-500", textClass: "text-rose-300", dotClass: "bg-rose-500" },
  LIMITED: { label: "Limited", colorClass: "bg-orange-500", textClass: "text-orange-300", dotClass: "bg-orange-500" },
  DEVELOPING: { label: "Developing", colorClass: "bg-sky-500", textClass: "text-sky-300", dotClass: "bg-sky-500" },
  ESTABLISHED: { label: "Established", colorClass: "bg-teal-500", textClass: "text-teal-300", dotClass: "bg-teal-500" },
  SUPPORTED: { label: "Supported", colorClass: "bg-emerald-500", textClass: "text-emerald-300", dotClass: "bg-emerald-500" },
  UNAVAILABLE: { label: "Unavailable", colorClass: "bg-slate-500", textClass: "text-slate-300", dotClass: "bg-slate-500" },
  NOT_ESTABLISHED: { label: "Not established", colorClass: "bg-pink-400", textClass: "text-pink-300", dotClass: "bg-pink-400" },
};

const WINDOW_DAYS: Record<Exclude<WindowPreset, "MAX" | "CUSTOM">, number> = {
  "7D": 7,
  "30D": 30,
  "90D": 90,
  "1Y": 365,
  "5Y": 365 * 5,
};

const DAY_MS = 24 * 60 * 60 * 1000;
const PILLAR_COLUMN = 112;
const CURRENT_COLUMN = 210;
const PLOT_EDGE_PADDING = 1.2;
const PILLAR_ROW_HEIGHT = 78;
const POSTURE_CENTER_Y = 36;
const SCOPE_TRACK_Y = 70;
const CHANNEL_LANE_HEIGHT = 60;
const POSTURE_BEE_SWARM_SPREAD = 24;
const CHANNEL_BEE_SWARM_SPREAD = 14;

function asArray(value: unknown): Record<string, unknown>[] {
  if (!Array.isArray(value)) return [];
  return value.filter(isRecord) as Record<string, unknown>[];
}

function text(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  const result = String(value).trim();
  return result || null;
}

function asNumber(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function normalizeState(value: unknown): StateValue {
  const normalized = String(value ?? "NOT_ESTABLISHED").trim().toUpperCase().replace(/[-\s]+/g, "_");
  return normalized || "NOT_ESTABLISHED";
}

function epoch(value: string | null): number {
  if (!value) return Number.NaN;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : Number.NaN;
}

function firstTimestamp(record: Record<string, unknown>, keys: string[]): string | null {
  for (const key of keys) {
    const candidate = text(record[key]);
    if (candidate && Number.isFinite(Date.parse(candidate))) return candidate;
  }
  return null;
}

function chronology(row: Record<string, unknown>): string | null {
  return firstTimestamp(row, [
    "effective_at",
    "observed_at",
    "created_at",
    "updated_at",
    "verified_at",
    "published_at",
    "locked_at",
    "snapshot_generated_at",
  ]);
}

function pillarLabel(value: string): string {
  return value.toLowerCase().split("_").map((part) => part.charAt(0).toUpperCase() + part.slice(1)).join(" ");
}

function formatDate(value: string | null, presentation: ReturnType<typeof useTIWorkspacePresentation>): string {
  if (!value) return "Not supplied";
  return presentation.formatDate(value, value);
}

function formatDateTime(value: string | null, presentation: ReturnType<typeof useTIWorkspacePresentation>): string {
  if (!value) return "Not supplied";
  return presentation.formatTimestamp(value, value);
}

function analyticsSummary(analytics: Record<string, unknown>): string {
  const signalCount = asNumber(analytics.signal_count);
  if (signalCount !== null) return `${signalCount} canonical signal${signalCount === 1 ? "" : "s"}`;
  return analytics.available === true ? "Available" : "Not available";
}

function claimScope(timeframe: Record<string, unknown>): { start: number | null; end: number | null } {
  const startValue = [timeframe.period_start, timeframe.start, timeframe.from, timeframe.scope_start, timeframe.effective_from, timeframe.valid_from].map(text).find(Boolean) ?? null;
  const endValue = [timeframe.period_end, timeframe.end, timeframe.to, timeframe.scope_end, timeframe.effective_to, timeframe.valid_to].map(text).find(Boolean) ?? null;
  const start = startValue ? Date.parse(startValue) : Number.NaN;
  const end = endValue ? Date.parse(endValue) : Number.NaN;
  return { start: Number.isFinite(start) ? start : null, end: Number.isFinite(end) ? end : null };
}

function eventMarkers(temporal: Record<string, unknown>) {
  const prior = text(temporal.prior_state);
  const current = text(temporal.current_state);
  const currentEstablished = Boolean(current && !["NOT_OBSERVED", "NOT_ESTABLISHED", "UNAVAILABLE"].includes(current.toUpperCase()));
  const materiality = text(temporal.materiality ?? temporal.material_change);
  return {
    stateChanged: Boolean(currentEstablished && prior && current && prior.toUpperCase() !== current.toUpperCase()),
    material: materiality?.toUpperCase() === "MATERIAL",
    revalidation: temporal.revalidation_required === true,
  };
}

function buildObservations(
  workspaceClaimMonitoring: Record<string, unknown>,
  workspaceTemporalMonitoring?: Record<string, unknown>,
): Observation[] {
  const pillarIntelligence = isRecord(workspaceClaimMonitoring.pillar_intelligence) ? workspaceClaimMonitoring.pillar_intelligence : {};
  const temporalEnvelope: Record<string, unknown> = workspaceTemporalMonitoring ?? {};
  const temporalDistribution = isRecord(temporalEnvelope.temporal_state_distribution) ? temporalEnvelope.temporal_state_distribution : {};
  const workspaceLedgerSupplied = Array.isArray(temporalDistribution.state_records);
  const temporalStateByClaimVersion = new Map<string, Record<string, unknown>>();

  for (const rawState of asArray(temporalDistribution.state_records)) {
    const claimId = asNumber(rawState.claim_id);
    const versionNumber = asNumber(rawState.version_number);
    if (claimId !== null && versionNumber !== null) temporalStateByClaimVersion.set(`${claimId}:${versionNumber}`, rawState);
  }

  const materialEventsByClaimVersion = new Map<string, Record<string, unknown>>();
  for (const event of asArray(temporalEnvelope.trigger_events)) {
    if (String(event.materiality ?? "").toUpperCase() !== "MATERIAL") continue;
    for (const resolution of asArray(event.revalidation_resolutions)) {
      const claimId = asNumber(resolution.claim_id);
      const versionNumber = asNumber(resolution.version_number);
      if (claimId !== null && versionNumber !== null) {
        materialEventsByClaimVersion.set(`${claimId}:${versionNumber}`, {
          materiality: "MATERIAL",
          event_type: event.event_type,
          event_id: event.event_id,
          observed_at: event.observed_at,
          effective_at: event.effective_at,
          owner: "TEMPORAL_TRUST",
        });
      }
    }
  }

  const openRequestsByClaimVersion = new Set<string>();
  for (const request of asArray(temporalEnvelope.requests)) {
    if (String(request.status ?? "").toUpperCase() !== "OPEN") continue;
    const claimId = asNumber(request.claim_id);
    const versionNumber = asNumber(request.version_number);
    if (claimId !== null && versionNumber !== null) openRequestsByClaimVersion.add(`${claimId}:${versionNumber}`);
  }

  const result: Observation[] = [];
  for (const pillar of PILLARS) {
    const profile = pillarIntelligence[pillar];
    if (!isRecord(profile)) continue;

    for (const row of asArray(profile.claims)) {
      const state = normalizeState(row.pillar_posture ?? (isRecord(row.state) ? row.state.posture : null));
      const claimId = asNumber(row.claim_id);
      const versionNumber = asNumber(row.version_number);
      const seriesId = asNumber(row.series_id);
      const timestamp = chronology(row);
      const temporalKey = claimId !== null && versionNumber !== null ? `${claimId}:${versionNumber}` : "";
      const temporalState = temporalKey ? temporalStateByClaimVersion.get(temporalKey) : undefined;
      const temporalEvent = temporalKey ? materialEventsByClaimVersion.get(temporalKey) : undefined;
      const temporal: Record<string, unknown> = workspaceLedgerSupplied
        ? {
            current_state: temporalState?.current_state ?? "NOT_OBSERVED",
            revalidation_required: typeof temporalState?.revalidation_required === "boolean"
              ? temporalState.revalidation_required
              : temporalKey && openRequestsByClaimVersion.has(temporalKey) ? true : null,
            updated_at: temporalState?.updated_at ?? null,
            owner: "TEMPORAL_TRUST",
            ...(temporalEvent ?? {}),
          }
        : isRecord(row.temporal) ? row.temporal : {};
      const verification = isRecord(row.verification) ? row.verification : {};
      const analytics: Record<string, unknown> = isRecord(row.analytics) ? { ...row.analytics } : {};
      if (!isRecord(analytics.source_metric_inventory)) {
        const directInventory = isRecord(row.source_metric_inventory)
          ? row.source_metric_inventory
          : isRecord(row.iec_source_metric_inventory)
            ? row.iec_source_metric_inventory
            : null;
        if (directInventory) analytics.source_metric_inventory = directInventory;
      }
      const rawEventTimestamp = firstTimestamp(temporal, ["effective_at", "observed_at", "event_at", "updated_at"]);
      const marker = eventMarkers(temporal);
      const explicitVerificationTimestamp = firstTimestamp(verification, ["verified_at", "observed_at", "assessed_at", "generated_at"]);

      result.push({
        pillar,
        claimId,
        versionNumber,
        seriesId,
        state,
        timestamp,
        verificationTimestamp: explicitVerificationTimestamp ?? timestamp,
        verificationTimestampBasis: explicitVerificationTimestamp ? "TVS supplied timestamp" : timestamp ? "Claim-record timestamp; separate TVS timestamp not supplied" : "Timestamp not supplied",
        temporalTimestamp: (marker.material || marker.revalidation) ? rawEventTimestamp : null,
        snapshotGeneratedAt: firstTimestamp(row, ["snapshot_generated_at"]) ?? (isRecord(row.provenance) ? text(row.provenance.generated_at) : null),
        claimTitle: text(row.title ?? row.claim_title ?? row.name),
        timeframe: isRecord(row.timeframe) ? row.timeframe : {},
        verification,
        analytics,
        temporal,
        isCurrent: row.is_latest_version === true,
        lineageKey: `${pillar}:${asNumber(row.root_claim_id ?? row.series_id ?? row.claim_id) ?? "unknown"}`,
        independent: Boolean(row.is_independent_series ?? row.lineage_class === "INDEPENDENT_SERIES"),
        lifecycle: row.lifecycle ?? row.lifecycle_state,
        snapshotState: row.snapshot_state ?? row.snapshot,
        source: row.source ?? row.source_system,
        methodology: row.methodology ?? row.calculation_methodology,
        claimScopeLabel: row.scope_summary ?? row.claim_scope,
        versionRelationship: row.version_relationship,
        parentClaimId: asNumber(row.parent_claim_id),
        rootClaimId: asNumber(row.root_claim_id ?? row.series_id),
        explicitLineage: Boolean(
          row.linked_version_lineage === true ||
          (row.is_independent_series !== true && row.lineage_class !== "INDEPENDENT_SERIES" && (
            (typeof row.version_relationship === "string" && row.version_relationship.trim() !== "" && !["ROOT", "INDEPENDENT"].includes(row.version_relationship.trim().toUpperCase())) ||
            (row.parent_claim_id !== null && row.parent_claim_id !== undefined)
          )),
        ),
        linkedVersionLineage: Boolean(row.linked_version_lineage === true || (row.parent_claim_id !== null && row.parent_claim_id !== undefined)),
      });
    }
  }

  return result.filter((item) => Number.isFinite(epoch(item.timestamp))).sort((a, b) => epoch(a.timestamp) - epoch(b.timestamp));
}

function stateMeta(state: StateValue) {
  return STATE_META[state] ?? STATE_META.NOT_ESTABLISHED;
}

function countLinkedSeries(observations: Observation[]): number {
  return new Set(observations.filter((item) => item.explicitLineage).map((item) => item.lineageKey)).size;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

function windowLabel(start: number, end: number, presentation: ReturnType<typeof useTIWorkspacePresentation>): string {
  const startText = presentation.formatAxisDate(start, { month: "short", day: "numeric", year: "numeric" });
  const endText = presentation.formatAxisDate(end, { month: "short", day: "numeric", year: "numeric" });
  return `${startText} → ${endText}`;
}

function dateInputValue(value: number): string {
  const date = new Date(value);
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function parseDateInput(value: string, endOfDay = false): number | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const date = endOfDay ? new Date(year, month - 1, day, 23, 59, 59, 999) : new Date(year, month - 1, day, 0, 0, 0, 0);
  return Number.isFinite(date.getTime()) ? date.getTime() : null;
}

function tickStepMonths(spanDays: number): number {
  if (spanDays <= 14) return 0;
  if (spanDays <= 35) return 0.25;
  if (spanDays <= 110) return 0.5;
  if (spanDays <= 430) return 1;
  if (spanDays <= 1100) return 3;
  if (spanDays <= 2200) return 6;
  return 12;
}

function tickDates(start: number, end: number): number[] {
  const spanDays = Math.max(1, (end - start) / DAY_MS);
  const dates: number[] = [];
  if (spanDays <= 14) {
    const cursor = new Date(start);
    cursor.setHours(0, 0, 0, 0);
    while (cursor.getTime() <= end) {
      dates.push(cursor.getTime());
      cursor.setDate(cursor.getDate() + 1);
    }
    return dates;
  }

  const monthStep = tickStepMonths(spanDays);
  const cursor = new Date(start);
  cursor.setDate(1);
  cursor.setHours(0, 0, 0, 0);

  if (monthStep === 0.25) {
    const stepDays = 7;
    cursor.setTime(start);
    cursor.setHours(0, 0, 0, 0);
    while (cursor.getTime() <= end) {
      dates.push(cursor.getTime());
      cursor.setDate(cursor.getDate() + stepDays);
    }
  } else if (monthStep === 0.5) {
    cursor.setTime(start);
    cursor.setHours(0, 0, 0, 0);
    while (cursor.getTime() <= end) {
      dates.push(cursor.getTime());
      cursor.setDate(cursor.getDate() + 14);
    }
  } else {
    const step = monthStep || 1;
    const monthIndex = cursor.getMonth();
    cursor.setMonth(Math.floor(monthIndex / step) * step, 1);
    if (cursor.getTime() < start) cursor.setMonth(cursor.getMonth() + step, 1);
    while (cursor.getTime() <= end) {
      dates.push(cursor.getTime());
      cursor.setMonth(cursor.getMonth() + step, 1);
    }
  }
  if (!dates.length || dates[dates.length - 1] < end - DAY_MS) dates.push(end);
  return Array.from(new Set(dates));
}

function tickLabel(value: number, spanDays: number, presentation: ReturnType<typeof useTIWorkspacePresentation>): string {
  return presentation.formatAxisDate(value, spanDays > 300 ? { month: "short", year: "2-digit" } : { month: "short", day: "numeric" });
}

function verificationColor(band: unknown): string {
  const value = normalizeState(band);
  if (value === "TRUSTED") return "bg-emerald-300";
  if (value === "LIMITED") return "bg-orange-300";
  if (value === "DEVELOPING") return "bg-sky-300";
  if (value === "VERIFIED") return "bg-teal-300";
  if (value === "NOT_AVAILABLE" || value === "UNAVAILABLE") return "bg-slate-400";
  return "bg-amber-300";
}

function beeswarmOffsets(count: number, spread: number, reserveCenter: boolean): number[] {
  const offsets: number[] = [];
  // Keep marker centres at least one marker-height apart. The posture lane is
  // taller than the shared TVS/Temporal lanes, so each uses its own step size.
  const step = spread >= 20 ? 17 : 12;
  const sequence = reserveCenter
    ? [-1, 1, -2, 2, -3, 3, -4, 4]
    : [0, -1, 1, -2, 2, -3, 3, -4, 4];
  for (let index = 0; index < count; index += 1) {
    const multiplier = sequence[index] ?? (index % 2 === 0 ? -(index + 1) / 2 : (index + 1) / 2);
    offsets.push(clamp(multiplier * step, -spread, spread));
  }
  return offsets;
}

function markerCategory(item: Observation, channel: Channel): string {
  if (channel === "POSTURE") return item.state;
  if (channel === "TVS") return normalizeState(item.verification.verification_band ?? item.verification.band);
  const marker = eventMarkers(item.temporal);
  return marker.material ? "MATERIAL" : "REVALIDATION";
}


function markerTimeRangeLabel(members: Observation[], channel: Channel, presentation: ReturnType<typeof useTIWorkspacePresentation>): string {
  const getTimestamp = (item: Observation) => channel === "POSTURE"
    ? item.timestamp
    : channel === "TVS"
      ? item.verificationTimestamp
      : item.temporalTimestamp;
  const times = members.map((item) => epoch(getTimestamp(item))).filter(Number.isFinite).sort((a, b) => a - b);
  if (!times.length) return "date range not supplied";
  const first = times[0];
  const last = times[times.length - 1];
  return first === last
    ? formatDate(new Date(first).toISOString(), presentation)
    : `${formatDate(new Date(first).toISOString(), presentation)} – ${formatDate(new Date(last).toISOString(), presentation)}`;
}

/**
 * Collision-aware beeswarm packing.
 * The true observation timestamp always determines x. Only y is displaced
 * within the pillar/channel swimlane; no observation is moved to a synthetic date.
 */
function buildPackedMarkers(
  observations: Observation[],
  channel: Channel,
  getTimestamp: (item: Observation) => string | null,
  xForTime: (value: number) => number,
  clusterEnabled: boolean,
  latestObservations: Set<Observation>,
  spread = channel === "POSTURE" ? POSTURE_BEE_SWARM_SPREAD : CHANNEL_BEE_SWARM_SPREAD,
): PackedMarker[] {
  const sorted = observations
    .filter((item) => Number.isFinite(epoch(getTimestamp(item))))
    .sort((a, b) => epoch(getTimestamp(a)) - epoch(getTimestamp(b)) || (a.claimId ?? 0) - (b.claimId ?? 0) || (a.versionNumber ?? 0) - (b.versionNumber ?? 0));
  if (!sorted.length) return [];

  // Group records that would collide at common display widths. Grouping is
  // purely visual; every member retains its original timestamp and identity.
  const collisionThreshold = clusterEnabled ? 1.45 : 0.75;
  const groups: Observation[][] = [];
  for (const item of sorted) {
    const x = xForTime(epoch(getTimestamp(item)));
    const last = groups[groups.length - 1];
    if (!last) {
      groups.push([item]);
      continue;
    }
    const firstX = xForTime(epoch(getTimestamp(last[0])));
    if (Math.abs(x - firstX) <= collisionThreshold) last.push(item);
    else groups.push([item]);
  }

  const packed: PackedMarker[] = [];
  groups.forEach((group, groupIndex) => {
    const latest = group.filter((item) => latestObservations.has(item));
    const historical = group.filter((item) => !latestObservations.has(item));
    const groupTimes = group.map((item) => xForTime(epoch(getTimestamp(item))));
    const anchorX = groupTimes.reduce((sum, value) => sum + value, 0) / groupTimes.length;
    const shortWindowThreshold = channel === "POSTURE"
      ? (latest.length > 0 ? 5 : 6)
      : 4;
    const shouldClusterHistorical = historical.length >= (clusterEnabled ? 3 : shortWindowThreshold);

    if (shouldClusterHistorical) {
      const categories = new Set(historical.map((item) => markerCategory(item, channel)));
      packed.push({
        key: `${channel}:cluster:${groupIndex}:${historical.map((item) => `${item.pillar}-${item.claimId}-${item.versionNumber}`).join("_")}`,
        channel,
        x: anchorX,
        anchorX,
        yOffset: 0,
        members: historical,
        category: categories.size === 1 ? [...categories][0] : "MIXED",
        latest: false,
        jittered: false,
      });
    } else {
      const offsets = beeswarmOffsets(historical.length, spread, latest.length > 0);
      historical.forEach((item, index) => {
        const trueX = xForTime(epoch(getTimestamp(item)));
        const yOffset = offsets[index] ?? 0;
        packed.push({
          key: `${channel}:point:${item.pillar}:${item.claimId}:${item.versionNumber}:${groupIndex}:${index}`,
          channel,
          x: trueX,
          anchorX: trueX,
          yOffset,
          members: [item],
          category: markerCategory(item, channel),
          latest: false,
          jittered: Math.abs(yOffset) > 0.1,
        });
      });
    }

    if (latest.length >= 4) {
      const categories = new Set(latest.map((item) => markerCategory(item, channel)));
      packed.push({
        key: `${channel}:latest-cluster:${groupIndex}:${latest.map((item) => `${item.pillar}-${item.claimId}-${item.versionNumber}`).join("_")}`,
        channel,
        x: anchorX,
        anchorX,
        yOffset: 0,
        members: latest,
        category: categories.size === 1 ? [...categories][0] : "MIXED",
        latest: true,
        jittered: false,
      });
      return;
    }

    const latestOffsets = beeswarmOffsets(latest.length, Math.min(spread, 12), false);
    latest.forEach((item, index) => {
      const trueX = xForTime(epoch(getTimestamp(item)));
      const yOffset = latest.length > 1 ? latestOffsets[index] : 0;
      packed.push({
        key: `${channel}:latest:${item.pillar}:${item.claimId}:${item.versionNumber}`,
        channel,
        x: trueX,
        anchorX: trueX,
        yOffset,
        members: [item],
        category: markerCategory(item, channel),
        latest: true,
        jittered: Math.abs(yOffset) > 0.1,
      });
    });
  });

  return packed.sort((a, b) => a.x - b.x || a.yOffset - b.yOffset);
}

function maxTimestamp(values: Array<string | null | undefined>): string | null {
  const valid = values.filter((value): value is string => Boolean(value && Number.isFinite(Date.parse(value))));
  if (!valid.length) return null;
  return valid.reduce((latest, value) => Date.parse(value) > Date.parse(latest) ? value : latest);
}

export default function TrustIntelligencePillarStateTimeline({
  workspaceClaimMonitoring,
  workspaceTemporalMonitoring,
}: {
  workspaceClaimMonitoring: Record<string, unknown>;
  workspaceTemporalMonitoring?: Record<string, unknown>;
}) {
  const presentation = useTIWorkspacePresentation();
  const [hovered, setHovered] = useState<Observation | null>(null);
  const [pinned, setPinned] = useState<Observation | null>(null);
  const [selectedCluster, setSelectedCluster] = useState<SelectedCluster | null>(null);
  const [preset, setPreset] = useState<WindowPreset>("30D");
  const [windowEnd, setWindowEnd] = useState<number | null>(null);
  const [customStart, setCustomStart] = useState("");
  const [customEnd, setCustomEnd] = useState("");

  const observations = useMemo(
    () => buildObservations(workspaceClaimMonitoring, workspaceTemporalMonitoring),
    [workspaceClaimMonitoring, workspaceTemporalMonitoring],
  );

  if (!observations.length) return null;

  const timestamps = observations.map((item) => epoch(item.timestamp)).filter(Number.isFinite);
  const absoluteMin = Math.min(...timestamps);
  const absoluteMax = Math.max(...timestamps);
  const effectiveEnd = windowEnd ?? absoluteMax;
  const parsedCustomStart = parseDateInput(customStart, false);
  const parsedCustomEnd = parseDateInput(customEnd, true);
  const customRangeValid = parsedCustomStart !== null && parsedCustomEnd !== null && parsedCustomStart <= parsedCustomEnd;
  const requestedSpan = preset === "MAX"
    ? Math.max(DAY_MS, absoluteMax - absoluteMin)
    : preset === "CUSTOM"
      ? customRangeValid ? Math.max(DAY_MS, parsedCustomEnd - parsedCustomStart) : Math.max(DAY_MS, absoluteMax - absoluteMin)
      : WINDOW_DAYS[preset] * DAY_MS;
  const viewEnd = preset === "CUSTOM"
    ? customRangeValid ? parsedCustomEnd : absoluteMax
    : preset === "MAX" ? absoluteMax : clamp(effectiveEnd, absoluteMin, absoluteMax);
  const viewStart = preset === "CUSTOM"
    ? customRangeValid ? parsedCustomStart : absoluteMin
    : preset === "MAX" ? absoluteMin : viewEnd - requestedSpan;
  const visibleWindowStart = Math.min(viewStart, viewEnd);
  const visibleWindowEnd = Math.max(viewEnd, visibleWindowStart + DAY_MS);
  const spanDays = Math.max(1, (visibleWindowEnd - visibleWindowStart) / DAY_MS);
  const longWindow = spanDays > 180;
  const xForTime = (value: number): number => {
    const span = Math.max(visibleWindowEnd - visibleWindowStart, DAY_MS);
    const normalized = clamp((value - visibleWindowStart) / span, 0, 1);
    return PLOT_EDGE_PADDING + normalized * (100 - PLOT_EDGE_PADDING * 2);
  };

  const isInWindow = (value: string | null) => {
    const time = epoch(value);
    return Number.isFinite(time) && time >= visibleWindowStart && time <= visibleWindowEnd;
  };
  const visiblePostureObservations = observations.filter((item) => isInWindow(item.timestamp));
  const visibleTvsObservations = observations.filter((item) => {
    const band = item.verification.verification_band ?? item.verification.band;
    return band !== null && band !== undefined && String(band).trim() !== "" && isInWindow(item.verificationTimestamp);
  });
  const visibleTemporalObservations = observations.filter((item) => {
    const marker = eventMarkers(item.temporal);
    return (marker.material || marker.revalidation) && isInWindow(item.temporalTimestamp);
  });

  const stateCounts = STATE_ORDER.map((state) => ({ state, count: visiblePostureObservations.filter((item) => item.state === state).length })).filter((item) => item.count > 0);
  const verificationBandCounts = new Map<string, number>();
  for (const item of visibleTvsObservations) {
    const rawBand = item.verification.verification_band ?? item.verification.band;
    if (rawBand == null || String(rawBand).trim() === "") continue;
    const band = normalizeState(rawBand);
    verificationBandCounts.set(band, (verificationBandCounts.get(band) ?? 0) + 1);
  }
  const trustedVerificationCount = verificationBandCounts.get("TRUSTED") ?? 0;
  const verificationBands = [...verificationBandCounts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));

  const latestByPillar = new Map<string, Observation>();
  const latestTvsByPillar = new Map<string, Observation>();
  const latestTemporalByPillar = new Map<string, Observation>();
  for (const pillar of PILLARS) {
    const postureCandidates = observations.filter((item) => item.pillar === pillar).sort((a, b) => epoch(b.timestamp) - epoch(a.timestamp));
    if (postureCandidates[0]) latestByPillar.set(pillar, postureCandidates[0]);
    const tvsCandidates = observations
      .filter((item) => item.pillar === pillar && (item.verification.verification_band ?? item.verification.band) != null && String(item.verification.verification_band ?? item.verification.band).trim() !== "")
      .sort((a, b) => epoch(b.verificationTimestamp) - epoch(a.verificationTimestamp));
    if (tvsCandidates[0]) latestTvsByPillar.set(pillar, tvsCandidates[0]);
    const temporalCandidates = observations
      .filter((item) => item.pillar === pillar && item.temporalTimestamp)
      .sort((a, b) => epoch(b.temporalTimestamp) - epoch(a.temporalTimestamp));
    if (temporalCandidates[0]) latestTemporalByPillar.set(pillar, temporalCandidates[0]);
  }

  const latestTvsSet = new Set<Observation>(latestTvsByPillar.values());
  const latestTemporalSet = new Set<Observation>(latestTemporalByPillar.values());

  const globalTvsMarkers = buildPackedMarkers(
    visibleTvsObservations,
    "TVS",
    (item) => item.verificationTimestamp,
    xForTime,
    longWindow,
    latestTvsSet,
    CHANNEL_BEE_SWARM_SPREAD,
  );
  const globalTemporalMarkers = buildPackedMarkers(
    visibleTemporalObservations,
    "TEMPORAL",
    (item) => item.temporalTimestamp,
    xForTime,
    longWindow,
    latestTemporalSet,
    CHANNEL_BEE_SWARM_SPREAD,
  );

  const latestCanonicalObservationAt = maxTimestamp(observations.map((item) => item.timestamp));
  const latestProjectionGeneratedAt = maxTimestamp([
    text(workspaceClaimMonitoring.projection_generated_at),
    text(workspaceClaimMonitoring.projection_refreshed_at),
    text(workspaceClaimMonitoring.read_model_generated_at),
    ...observations.map((item) => item.snapshotGeneratedAt),
  ]);
  const explicitWorkspaceRefresh = Boolean(
    text(workspaceClaimMonitoring.projection_generated_at) ||
    text(workspaceClaimMonitoring.projection_refreshed_at) ||
    text(workspaceClaimMonitoring.read_model_generated_at),
  );

  const linkedSeriesCount = asNumber(workspaceClaimMonitoring.linked_succession_series_count) ?? countLinkedSeries(observations);
  const independentSeriesCount = asNumber(workspaceClaimMonitoring.independent_series_count);
  const temporalLedger: Record<string, unknown> = workspaceTemporalMonitoring ?? {};
  const materialEventCount = typeof temporalLedger.material_event_count === "number"
    ? temporalLedger.material_event_count
    : observations.reduce((count, item) => count + (eventMarkers(item.temporal).material ? 1 : 0), 0);
  const revalidationCount = typeof temporalLedger.open_request_count === "number"
    ? temporalLedger.open_request_count
    : observations.reduce((count, item) => count + (eventMarkers(item.temporal).revalidation ? 1 : 0), 0);

  const selectPreset = (next: WindowPreset) => {
    setPreset(next);
    if (next === "CUSTOM") {
      setCustomStart(dateInputValue(visibleWindowStart));
      setCustomEnd(dateInputValue(visibleWindowEnd));
    } else {
      setWindowEnd(absoluteMax);
    }
    setPinned(null);
    setHovered(null);
    setSelectedCluster(null);
  };

  const shiftWindow = (direction: number) => {
    if (preset === "MAX" || preset === "CUSTOM") return;
    const step = Math.max(DAY_MS, requestedSpan * 0.78);
    const nextEnd = clamp(viewEnd + direction * step, absoluteMin, absoluteMax);
    setWindowEnd(nextEnd);
    setPinned(null);
    setHovered(null);
    setSelectedCluster(null);
  };

  const jumpLatest = () => {
    setWindowEnd(absoluteMax);
    if (preset === "CUSTOM") {
      setPreset("30D");
      setWindowEnd(absoluteMax);
    }
    setPinned(null);
    setHovered(null);
    setSelectedCluster(null);
  };

  const ticks = tickDates(visibleWindowStart, visibleWindowEnd);
  const activeObservation = pinned ?? hovered;
  const clusterEnabled = longWindow;

  const scopeGeometry = (observation: Observation) => {
    const scope = claimScope(observation.timeframe);
    const observedAt = epoch(observation.timestamp);
    const rawStart = scope.start ?? observedAt;
    const rawEnd = scope.end ?? observedAt;
    if (!Number.isFinite(rawStart) || !Number.isFinite(rawEnd)) return null;
    const start = Math.min(rawStart, rawEnd);
    const end = Math.max(rawStart, rawEnd);
    const clippedStart = clamp(start, visibleWindowStart, visibleWindowEnd);
    const clippedEnd = clamp(end, visibleWindowStart, visibleWindowEnd);
    return { left: xForTime(clippedStart), width: Math.max(0, xForTime(clippedEnd) - xForTime(clippedStart)) };
  };

  const renderInspection = (observation: Observation, isPinned: boolean) => {
    const meta = stateMeta(observation.state);
    const verificationState = titleCase(observation.verification.verification_state ?? observation.verification.state, "Not established");
    const verificationBand = titleCase(observation.verification.verification_band ?? observation.verification.band, "Not supplied");
    const analyticsOwner = titleCase(observation.analytics.owner ?? observation.analytics.owners, "Not supplied");
    const materiality = titleCase(observation.temporal.materiality ?? observation.temporal.material_change, "Not established");
    const temporalState = titleCase(observation.temporal.current_state ?? observation.temporal.state ?? observation.temporal.trend ?? observation.temporal.stability, "Not established");
    const revalidation = observation.temporal.revalidation_required === true ? "Required" : observation.temporal.revalidation_required === false ? "Not required" : "Not established";
    const sourceMetricInventory = isRecord(observation.analytics.source_metric_inventory)
      ? observation.analytics.source_metric_inventory
      : {};
    const sourceMetricItems = asArray(sourceMetricInventory.items);
    const sourceMetricStatus = titleCase(
      sourceMetricInventory.status ?? observation.analytics.source_metric_inventory_status,
      sourceMetricItems.length ? "Records supplied" : "Not materialized",
    );
    return (
      <div className="w-[min(350px,calc(100vw-44px))] rounded-2xl border border-cyan-400/25 bg-[#071327]/[0.98] p-4 shadow-[0_24px_60px_-24px_rgba(0,0,0,0.98)] backdrop-blur-xl" onClick={(event) => event.stopPropagation()}>
        <div className="flex items-start justify-between gap-3 border-b border-white/10 pb-3">
          <div className="min-w-0">
            <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-cyan-300">{isPinned ? "Pinned observation" : "Canonical observation"}</div>
            <div className="mt-1 text-sm font-semibold text-white">{pillarLabel(observation.pillar)}</div>
            {observation.claimTitle ? <div className="mt-1 break-words text-[10px] text-slate-400">{stringValue(observation.claimTitle, "Unnamed claim")}</div> : null}
          </div>
          <span className={`shrink-0 rounded-full px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.1em] text-white ${meta.colorClass}`}>{meta.label}</span>
        </div>
        <div className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-[10px]">
          <div><div className="text-slate-500">Claim</div><div className="mt-0.5 text-slate-200">{observation.claimId != null ? `Claim ${observation.claimId}` : "Not established"}</div></div>
          <div><div className="text-slate-500">Canonical version</div><div className="mt-0.5 text-slate-200">{observation.versionNumber != null ? `Version ${observation.versionNumber}` : "Not established"}</div></div>
          <div><div className="text-slate-500">Series</div><div className="mt-0.5 text-slate-200">{observation.seriesId != null ? `Series ${observation.seriesId}` : "Not established"}</div></div>
          <div><div className="text-slate-500">Posture observation</div><div className="mt-0.5 text-slate-200">{formatDateTime(observation.timestamp, presentation)}</div></div>
        </div>
        <div className="mt-3 grid gap-2 border-t border-white/10 pt-3 text-[10px]">
          <div className="grid grid-cols-2 gap-2">
            <div><span className="text-slate-500">Verification state</span><div className="mt-0.5 text-slate-200">{verificationState}</div></div>
            <div><span className="text-slate-500">Verification band</span><div className="mt-0.5 text-slate-200">{verificationBand}</div></div>
          </div>
          <div><span className="text-slate-500">TVS timestamp</span><span className="text-slate-200"> · {formatDateTime(observation.verificationTimestamp, presentation)}</span><div className="text-[9px] text-slate-500">{observation.verificationTimestampBasis}</div></div>
          <div><span className="text-slate-500">Analytics</span><span className="text-slate-200"> · {analyticsSummary(observation.analytics)}</span></div>
          <div><span className="text-slate-500">Analytics owner</span><span className="text-slate-200"> · {analyticsOwner}</span></div>
          <div><span className="text-slate-500">Lifecycle</span><span className="text-slate-200"> · {titleCase(observation.lifecycle, "Not established")}</span></div>
          <div><span className="text-slate-500">Claim timeframe</span><span className="text-slate-200"> · {text(observation.timeframe.period_start ?? observation.timeframe.start) ?? "—"} → {text(observation.timeframe.period_end ?? observation.timeframe.end) ?? "—"}</span></div>
          <div><span className="text-slate-500">Temporal state</span><span className="text-slate-200"> · {temporalState}</span></div>
          <div><span className="text-slate-500">Temporal event time</span><span className="text-slate-200"> · {formatDateTime(observation.temporalTimestamp, presentation)}</span></div>
          <div><span className="text-slate-500">Materiality</span><span className="text-slate-200"> · {materiality}</span></div>
          <div><span className="text-slate-500">Revalidation</span><span className="text-slate-200"> · {revalidation}</span></div>
          {observation.snapshotGeneratedAt ? <div><span className="text-slate-500">Claim projection generated</span><span className="text-slate-200"> · {formatDateTime(observation.snapshotGeneratedAt, presentation)}</span></div> : null}
          {observation.methodology ? <div><span className="text-slate-500">Methodology</span><span className="text-slate-200"> · {stringValue(observation.methodology, "Not supplied")}</span></div> : null}
          {observation.source ? <div><span className="text-slate-500">Source</span><span className="text-slate-200"> · {titleCase(observation.source, "Not supplied")}</span></div> : null}
          {observation.snapshotState ? <div><span className="text-slate-500">Snapshot state</span><span className="text-slate-200"> · {titleCase(observation.snapshotState)}</span></div> : null}
        </div>
        {sourceMetricItems.length > 0 ? (
          <div className="mt-3 border-t border-violet-300/20 pt-3">
            <div className="flex items-center justify-between gap-2">
              <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-violet-200">IEC source-reported metrics</div>
              <span className="rounded-full border border-violet-300/25 bg-violet-300/10 px-2 py-0.5 text-[9px] font-semibold text-violet-100">{sourceMetricItems.length} records</span>
            </div>
            <div className="mt-1 text-[9px] text-slate-400">Inventory status · {sourceMetricStatus}. Source-reported values are not independently verified by their presence here.</div>
            <div className="mt-2 max-h-44 space-y-1.5 overflow-y-auto pr-1">
              {sourceMetricItems.map((item, index) => {
                const label = text(item.label ?? item.metric_label ?? item.metric_definition_name ?? item.native_key) ?? `Source metric ${index + 1}`;
                const evidenceId = text(item.evidence_id);
                const sourceId = text(item.source_system_id ?? item.producer);
                const reportedAt = firstTimestamp(item, ["reported_at", "period_end", "period_start"]);
                const disclosed = item.value_disclosed === true
                  && (typeof item.source_reported_value === "number" || typeof item.source_reported_value === "string")
                  && String(item.source_reported_value).trim() !== "";
                const unit = text(item.source_reported_unit ?? item.source_reported_currency ?? item.unit);
                const mapping = titleCase(item.mapping_status, "Mapping not supplied");
                const disposition = titleCase(item.claim_disposition, "Disposition not supplied");
                const eligibility = item.eligible_for_claim === true ? "Eligible for claim" : item.eligible_for_claim === false ? "Not eligible for claim" : "Eligibility not supplied";
                return (
                  <div key={`${evidenceId ?? item.native_key ?? "iec"}:${index}`} className="rounded-lg border border-violet-300/15 bg-violet-300/[0.045] px-2.5 py-2">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 break-words text-[10px] font-semibold text-slate-100">{label}</div>
                      <span className="shrink-0 rounded-md border border-violet-300/20 px-1.5 py-0.5 text-[8px] text-violet-100">{mapping}</span>
                    </div>
                    <div className="mt-1 break-all text-[9px] text-slate-400">Source · {sourceId ?? "Not supplied"}{evidenceId ? ` · Evidence ${evidenceId}` : ""}</div>
                    <div className="mt-1 text-[10px] font-semibold text-slate-100">
                      {disclosed ? `${String(item.source_reported_value)}${unit ? ` ${unit}` : ""}` : "Value withheld / not disclosed"}
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center justify-between gap-x-2 text-[8px] text-slate-500">
                      <span>Reported · {reportedAt ? formatDateTime(reportedAt, presentation) : "Timestamp not supplied"}</span>
                      <span>{eligibility} · {disposition}</span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        ) : null}\n        {isPinned ? <div className="mt-3 border-t border-white/10 pt-3 text-[9px] uppercase tracking-[0.12em] text-slate-500">Click empty chart space to release</div> : null}
      </div>
    );
  };

  const selectObservation = (observation: Observation) => {
    setSelectedCluster(null);
    setPinned((current) => current === observation ? null : observation);
    setHovered(observation);
  };

  const latestOutsideWindowCount = PILLARS.filter((pillar) => {
    const latest = latestByPillar.get(pillar);
    return latest && !isInWindow(latest.timestamp);
  }).length;

  return (
    <section className="overflow-hidden rounded-[26px] border border-slate-900 bg-[#020817] shadow-[0_24px_70px_-44px_rgba(15,23,42,0.95)]">
      <div className="border-b border-white/10 px-5 py-5 sm:px-7">
        <div className="flex flex-col gap-4 xl:flex-row xl:items-start xl:justify-between">
          <div className="max-w-3xl">
            <div className="flex flex-wrap items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-400">
              <span>Institutional monitoring graph</span>
              <span className="rounded-full border border-cyan-400/30 bg-cyan-400/10 px-2 py-1 text-cyan-200">Categorical pillar swimlanes</span>
            </div>
            <h2 className="mt-2 text-lg font-semibold tracking-[-0.03em] text-white">Pillar state timeline</h2>
            <p className="mt-1.5 max-w-2xl text-sm leading-6 text-slate-300">
              Each pillar has one horizontal swimlane. Marker colour encodes canonical institutional posture; vertical marker displacement only resolves collisions and never changes the source timestamp. TVS verification and Temporal Trust events use separate aligned workspace lanes. Dense historical observations become selectable clusters, while the latest observation remains identifiable independently of the selected window.
            </p>
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <div className="rounded-xl border border-white/10 bg-white/[0.035] px-3 py-2"><div className="text-[9px] uppercase tracking-[0.18em] text-slate-500">Pillars</div><div className="mt-0.5 text-base font-semibold text-white">{PILLARS.length}</div></div>
            <div className="rounded-xl border border-white/10 bg-white/[0.035] px-3 py-2"><div className="text-[9px] uppercase tracking-[0.18em] text-slate-500">Posture observations</div><div className="mt-0.5 text-base font-semibold text-white">{visiblePostureObservations.length} <span className="text-[10px] font-normal text-slate-400">/ {observations.length}</span></div></div>
            <div className="rounded-xl border border-emerald-400/25 bg-emerald-400/[0.06] px-3 py-2"><div className="text-[9px] uppercase tracking-[0.18em] text-emerald-300">TVS Trusted</div><div className="mt-0.5 text-base font-semibold text-emerald-200">{trustedVerificationCount}</div></div>
            <div className="rounded-xl border border-white/10 bg-white/[0.035] px-3 py-2"><div className="text-[9px] uppercase tracking-[0.18em] text-slate-500">Window</div><div className="mt-0.5 text-[9px] font-semibold text-white">{windowLabel(visibleWindowStart, visibleWindowEnd, presentation)}</div></div>
          </div>
        </div>
        <div className="mt-4 grid gap-2 sm:grid-cols-2">
          <div className="rounded-xl border border-white/10 bg-white/[0.025] px-3 py-2.5">
            <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">Latest canonical claim/version observation</div>
            <div className="mt-1 text-xs font-semibold text-slate-100">{formatDateTime(latestCanonicalObservationAt, presentation)}</div>
            <div className="mt-0.5 text-[9px] text-slate-500">Latest canonical claim/version timeline timestamp across the supplied population; not the projection generation time.</div>
          </div>
          <div className="rounded-xl border border-white/10 bg-white/[0.025] px-3 py-2.5">
            <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">{explicitWorkspaceRefresh ? "Workspace projection generated / refreshed" : "Latest claim snapshot generated"}</div>
            <div className="mt-1 text-xs font-semibold text-slate-100">{formatDateTime(latestProjectionGeneratedAt, presentation)}</div>
            <div className="mt-0.5 text-[9px] text-slate-500">{explicitWorkspaceRefresh ? "Explicit workspace read-model metadata supplied by the source." : "Derived from the newest supplied claim snapshot generation timestamp; this is not represented as a workspace-wide refresh."}</div>
          </div>
        </div>
      </div>

      <div className="grid gap-2 border-b border-white/10 px-5 py-3 sm:grid-cols-2 lg:grid-cols-4 sm:px-7">
        <div className="flex items-center gap-3 rounded-xl border border-white/10 bg-white/[0.02] p-3">
          <span className="h-5 w-3 rounded-full border border-white/30 bg-sky-500" />
          <div><div className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">Pillar swimlanes</div><div className="mt-0.5 text-[10px] leading-4 text-slate-300">One horizontal lane per pillar. Marker colour identifies posture; vertical separation resolves collisions.</div></div>
        </div>
        <div className="flex items-center gap-3 rounded-xl border border-white/10 bg-white/[0.02] p-3">
          <span className="inline-flex h-7 w-10 items-center justify-center"><span className="h-3 w-3 rounded-full bg-emerald-300 ring-2 ring-white/70" /></span>
          <div><div className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">TVS verification lane</div><div className="mt-0.5 text-[10px] leading-4 text-slate-300">Separate verification timestamps and bands; never mapped into pillar posture.</div></div>
        </div>
        <div className="flex items-center gap-3 rounded-xl border border-white/10 bg-white/[0.02] p-3">
          <span className="inline-flex h-7 w-10 items-center justify-center"><span className="h-3 w-3 rotate-45 rounded-[2px] bg-amber-300" /></span>
          <div><div className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">Temporal event lane</div><div className="mt-0.5 text-[10px] leading-4 text-slate-300">Only formal material events and explicit revalidation attention are plotted.</div></div>
        </div>
        <div className="flex items-center gap-3 rounded-xl border border-white/10 bg-white/[0.02] p-3">
          <span className="inline-flex h-7 w-10 items-center justify-center"><span className="h-5 w-3 rounded-full border-2 border-white bg-sky-500 shadow-[0_0_0_2px_rgba(34,211,238,.45)]" /></span>
          <div><div className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">Latest overall observation</div><div className="mt-0.5 text-[10px] leading-4 text-slate-300">Double outline identifies the latest observation, even when it is outside the selected window.</div></div>
        </div>
      </div>

      <div className="border-b border-white/10 px-5 py-3 sm:px-7">
        <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Selected-window institutional posture distribution</div>
        <div className="mt-2 flex h-2.5 overflow-hidden rounded-full border border-white/10 bg-white/[0.035]">
          {stateCounts.map(({ state, count }) => <div key={state} className={`${stateMeta(state).colorClass} h-full`} style={{ width: `${(count / Math.max(1, visiblePostureObservations.length)) * 100}%` }} title={`${stateMeta(state).label}: ${count}`} />)}
        </div>
        <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1.5 text-[9px] text-slate-300">
          {stateCounts.map(({ state, count }) => <div key={state} className="flex items-center gap-1.5"><span className={`h-1.5 w-1.5 rounded-full ${stateMeta(state).dotClass}`} /><span>{stateMeta(state).label}</span><span className="font-semibold text-white">{count}</span></div>)}
          {!visiblePostureObservations.length ? <span className="text-slate-400">No posture observations in this selected window.</span> : null}
        </div>
      </div>

      <div className="border-b border-white/10 px-5 py-3 sm:px-7">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-400">TVS verification-band distribution · selected window</div>
          <div className="text-[10px] text-slate-500">{visibleTvsObservations.length} verification observations · separate from pillar posture</div>
        </div>
        <div className="mt-2 flex flex-wrap gap-2">
          {verificationBands.length ? verificationBands.map(([band, count]) => <span key={band} className={`inline-flex items-center gap-2 rounded-lg border px-3 py-2 text-[11px] font-semibold ${band === "TRUSTED" ? "border-emerald-300/40 bg-emerald-400/10 text-emerald-200" : "border-white/10 bg-white/[0.035] text-slate-200"}`}><span>{titleCase(band)}</span><span className="tabular-nums text-white">{count}</span></span>) : <span className="text-[11px] text-slate-500">No TVS verification-band observations supplied in this window.</span>}
        </div>
      </div>

      <div className="border-b border-white/10 px-5 py-3 sm:px-7">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[9px] text-slate-300">
          <span className="mr-1 text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-500">Posture classifications · marker colour</span>
          {STATE_ORDER.map((state) => <span key={state} className="inline-flex items-center gap-1.5"><span className={`inline-block h-3 w-2 rounded-sm ${stateMeta(state).colorClass}`} />{stateMeta(state).label}</span>)}
        </div>
        <p className="mt-1.5 text-[10px] leading-4 text-slate-400">Each pillar is one swimlane. Marker colour identifies its categorical posture; vertical beeswarm separation resolves collisions without changing observation dates. Historical markers use a standard outline and the latest overall marker uses a double outline. Claim scopes remain dashed and do not imply version succession. Dense historical groups become selectable clusters; all original records remain available.</p>
      </div>

      <div className="border-b border-white/10 px-5 py-3 sm:px-7">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[9px] text-slate-300">
          <span className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-500">Monitoring basis</span>
          <span>Linked progressions <strong className="text-white">{linkedSeriesCount}</strong></span>
          <span>Independent roots <strong className="text-white">{independentSeriesCount ?? "Not supplied"}</strong></span>
          <span>Material events <strong className="text-white">{materialEventCount}</strong></span>
          <span>Open revalidation requests <strong className="text-white">{revalidationCount}</strong></span>
          <span className="ml-auto rounded-full border border-white/10 bg-white/[0.03] px-3 py-1 text-[9px] text-slate-500">{linkedSeriesCount ? `${linkedSeriesCount} explicit progression${linkedSeriesCount === 1 ? "" : "s"}` : "No explicit version continuity in current canonical lineage"}</span>
        </div>
      </div>

      <div className="px-5 pb-3 pt-4 sm:px-7" onClick={() => { setPinned(null); setHovered(null); setSelectedCluster(null); }}>
        <div className="grid gap-2 text-[9px] uppercase tracking-[0.18em] text-slate-500" style={{ gridTemplateColumns: `${PILLAR_COLUMN}px minmax(0,1fr) ${CURRENT_COLUMN}px` }}>
          <div>Pillar</div>
          <div className="relative h-7 border-b border-white/10">
            {ticks.map((tick) => <div key={tick} className="absolute bottom-0 -translate-x-1/2" style={{ left: `${xForTime(tick)}%` }}><div className="h-2 w-px bg-slate-700" /><div className="mt-1.5 whitespace-nowrap text-[9px] normal-case tracking-normal text-slate-500">{tickLabel(tick, spanDays, presentation)}</div></div>)}
          </div>
          <div className="text-right">Latest overall</div>
        </div>

        <div className="mt-3 space-y-1.5">
          {PILLARS.map((pillar) => {
            const postureLane = visiblePostureObservations.filter((item) => item.pillar === pillar);
            const latest = latestByPillar.get(pillar);
            const latestTvs = latestTvsByPillar.get(pillar);
            const latestTemporal = latestTemporalByPillar.get(pillar);
            const hasUntimedTemporalEvent = observations.some((item) => {
              if (item.pillar !== pillar || item.temporalTimestamp) return false;
              const marker = eventMarkers(item.temporal);
              return marker.material || marker.revalidation;
            });
            const latestInWindow = Boolean(latest && isInWindow(latest.timestamp));
            const latestTvsInWindow = Boolean(latestTvs && isInWindow(latestTvs.verificationTimestamp));
            const latestMeta = latest ? stateMeta(latest.state) : null;
            const latestTvsBand = latestTvs ? titleCase(latestTvs.verification.verification_band ?? latestTvs.verification.band, "Not supplied") : "Not supplied";
            const selectedPillarObservation = activeObservation?.pillar === pillar ? activeObservation : null;
            const postureMarkers = buildPackedMarkers(
              postureLane,
              "POSTURE",
              (item) => item.timestamp,
              xForTime,
              clusterEnabled,
              latest ? new Set([latest]) : new Set<Observation>(),
              POSTURE_BEE_SWARM_SPREAD,
            );
            const scopeObservations = postureLane.filter((item) => item.timeframe && (claimScope(item.timeframe).start !== null || claimScope(item.timeframe).end !== null));
            const linkedLines = Array.from(new Set(postureLane.filter((item) => item.explicitLineage || item.linkedVersionLineage).map((item) => item.lineageKey))).flatMap((lineageKey) => {
              const lineage = postureLane.filter((item) => item.lineageKey === lineageKey && (item.explicitLineage || item.linkedVersionLineage)).sort((a, b) => epoch(a.timestamp) - epoch(b.timestamp));
              const versions = new Set(lineage.map((item) => item.versionNumber).filter((value): value is number => value !== null));
              if (lineage.length < 2 || versions.size < 2 || lineage.some((item) => item.independent && !item.linkedVersionLineage)) return [];
              return lineage.slice(0, -1).map((from, index) => ({ from, to: lineage[index + 1] }));
            });
            const markerForObservation = new Map<Observation, PackedMarker>();
            postureMarkers.forEach((marker) => marker.members.forEach((member) => markerForObservation.set(member, marker)));

            return (
              <div key={pillar} className="grid gap-2 border-b border-white/[0.045] pb-1.5 last:border-b-0" style={{ gridTemplateColumns: `${PILLAR_COLUMN}px minmax(0,1fr) ${CURRENT_COLUMN}px` }} onClick={(event) => event.stopPropagation()}>
                <div className="flex flex-col items-end justify-center pr-2 text-right">
                  <div className="text-[10px] font-semibold text-slate-200">{pillarLabel(pillar)}</div>
                  <div className="mt-1 text-[8px] uppercase tracking-[0.12em] text-slate-600">{postureLane.length} observations in view</div>
                </div>

                <div className="relative overflow-visible rounded-lg border border-[#1E344F] bg-[#081426]" style={{ height: `${PILLAR_ROW_HEIGHT}px` }} onClick={() => { setPinned(null); setHovered(null); setSelectedCluster(null); }}>
                  <div className="pointer-events-none absolute inset-x-0 border-t border-dashed border-white/[0.12]" style={{ top: `${POSTURE_CENTER_Y}px` }} />
                  <div className="pointer-events-none absolute inset-x-0 border-t border-dashed border-white/[0.17]" style={{ top: `${SCOPE_TRACK_Y}px` }} />
                  {ticks.map((tick) => <div key={`guide:${pillar}:${tick}`} className="pointer-events-none absolute bottom-0 top-0 border-l border-dashed border-white/[0.045]" style={{ left: `${xForTime(tick)}%` }} />)}

                  {scopeObservations.map((observation) => {
                    const geometry = scopeGeometry(observation);
                    if (!geometry || geometry.width < 0.1) return null;
                    return <span key={`scope:${pillar}:${observation.claimId}:${observation.versionNumber}`} aria-hidden="true" title={`Claim scope: ${formatDate(text(observation.timeframe.period_start ?? observation.timeframe.start), presentation)} → ${formatDate(text(observation.timeframe.period_end ?? observation.timeframe.end), presentation)}`} className="pointer-events-none absolute border-t border-dashed border-orange-300/35" style={{ left: `${geometry.left}%`, width: `${geometry.width}%`, top: `${SCOPE_TRACK_Y}px` }} />;
                  })}

                  {linkedLines.map(({ from, to }) => {
                    const fromMarker = markerForObservation.get(from);
                    const toMarker = markerForObservation.get(to);
                    if (!fromMarker || !toMarker || fromMarker === toMarker) return null;
                    const fromX = fromMarker.x;
                    const toX = toMarker.x;
                    const fromY = POSTURE_CENTER_Y + fromMarker.yOffset;
                    const toY = POSTURE_CENTER_Y + toMarker.yOffset;
                    return <svg key={`link:${from.claimId}:${from.versionNumber}:${to.claimId}:${to.versionNumber}`} className="pointer-events-none absolute inset-0 h-full w-full overflow-visible" aria-hidden="true"><line x1={`${fromX}%`} y1={fromY} x2={`${toX}%`} y2={toY} stroke="rgb(103 232 249 / 0.8)" strokeWidth="1.4" strokeDasharray="3 4" /></svg>;
                  })}

                  {postureMarkers.map((marker) => {
                    const observation = marker.members[0];
                    const meta = stateMeta(observation.state);
                    const markerHeight = marker.latest ? 19 : 14;
                    const markerWidth = marker.latest ? 12 : 9;
                    const markerTop = POSTURE_CENTER_Y + marker.yOffset - markerHeight / 2;
                    const showTooltip = marker.members.length === 1 && selectedPillarObservation === observation;
                    const tooltipWidth = 310;
                    const tooltipStyle: CSSProperties = marker.x < 64
                      ? { left: `clamp(10px, calc(${marker.x}% + 15px), calc(100% - ${tooltipWidth + 10}px))` }
                      : { left: `clamp(10px, calc(${marker.x}% - ${tooltipWidth + 15}px), calc(100% - ${tooltipWidth + 10}px))` };
                    return (
                      <div key={marker.key} className="pointer-events-none absolute inset-0" style={{ zIndex: showTooltip ? 90 : marker.latest ? 60 : 30 }}>
                        {marker.jittered ? <span aria-hidden="true" className="pointer-events-none absolute border-l border-dotted border-white/35" style={{ left: `${marker.anchorX}%`, top: `${Math.min(POSTURE_CENTER_Y, POSTURE_CENTER_Y + marker.yOffset)}px`, height: `${Math.abs(marker.yOffset)}px` }} /> : null}
                        {marker.members.length > 1 ? (
                          <button type="button" aria-label={`Open cluster of ${marker.members.length} posture observations for ${pillarLabel(pillar)}`} title={`${marker.members.length} posture observations · ${markerTimeRangeLabel(marker.members, "POSTURE", presentation)} · select to inspect`} onClick={(event) => { event.stopPropagation(); setPinned(null); setHovered(null); setSelectedCluster({ channel: "POSTURE", observations: marker.members }); }} className="pointer-events-auto absolute -translate-x-1/2 -translate-y-1/2 rounded-full border border-cyan-300/70 bg-[#10233D] px-2.5 py-1 text-[10px] font-bold tabular-nums text-cyan-100 shadow-[0_0_0_2px_rgba(2,8,23,.9)] hover:bg-cyan-950 focus:outline-none focus:ring-2 focus:ring-cyan-300" style={{ left: `${marker.x}%`, top: `${POSTURE_CENTER_Y + marker.yOffset}px` }}>{marker.members.length}</button>
                        ) : (
                          <button type="button" aria-label={`${pillarLabel(pillar)} ${meta.label} posture observation, ${formatDate(observation.timestamp, presentation)}, claim ${observation.claimId ?? "not supplied"} version ${observation.versionNumber ?? "not supplied"}`} aria-pressed={pinned === observation} onMouseEnter={() => { if (!pinned) setHovered(observation); }} onFocus={() => { if (!pinned) setHovered(observation); }} onMouseLeave={(event) => { const next = event.relatedTarget; if (next instanceof Node && event.currentTarget.parentElement?.contains(next)) return; if (!pinned) setHovered(null); }} onBlur={() => { if (!pinned) setHovered(null); }} onClick={(event) => { event.stopPropagation(); selectObservation(observation); }} className={`pointer-events-auto absolute block -translate-x-1/2 rounded-[6px] border ${meta.colorClass} transition-[filter,transform] duration-150 hover:brightness-125 focus:outline-none focus:ring-2 focus:ring-cyan-300/70 ${marker.latest ? "z-10 border-white ring-2 ring-white ring-offset-2 ring-offset-[#081426] shadow-[0_0_0_3px_rgba(34,211,238,.35)]" : "border-white/55 opacity-95"}`} style={{ left: `${marker.x}%`, top: `${markerTop}px`, height: `${markerHeight}px`, width: `${markerWidth}px` }} title={`${meta.label} · ${formatDateTime(observation.timestamp, presentation)}${marker.latest ? " · Latest overall" : " · Historical"}`}>
                            {marker.latest ? <span className="absolute inset-x-[3px] top-1/2 h-px -translate-y-1/2 bg-white" /> : <span className="absolute inset-x-[3px] top-1/2 h-px -translate-y-1/2 bg-white/75" />}
                          </button>
                        )}
                        {showTooltip ? <div className="pointer-events-auto absolute top-1/2 z-[95] -translate-y-1/2" style={tooltipStyle} onMouseEnter={() => { if (!pinned) setHovered(observation); }} onMouseLeave={() => { if (!pinned) setHovered(null); }} onClick={(event) => event.stopPropagation()}>{renderInspection(observation, pinned === observation)}</div> : null}
                      </div>
                    );
                  })}
                </div>

                <div className="min-w-0 border-l border-white/[0.06] pl-2 text-left">
                  <div className="grid grid-cols-2 gap-x-2 gap-y-1">
                    <div className="min-w-0">
                      <div className={`text-[9px] font-semibold uppercase tracking-[0.06em] ${latestMeta?.textClass ?? "text-slate-600"}`}>{latestMeta?.label ?? "No posture"}</div>
                      {latest ? <>
                        <div className="mt-0.5 text-[8px] text-slate-500">{formatDate(latest.timestamp, presentation)}</div>
                        <div className="mt-0.5 text-[8px] text-slate-400">Claim {latest.claimId ?? "—"} · V{latest.versionNumber ?? "—"}</div>
                        <div className={`mt-1 text-[7px] font-semibold ${latestInWindow ? "text-cyan-200" : "text-amber-200"}`}>{latestInWindow ? "LATEST IN VIEW" : "OUTSIDE WINDOW"}</div>
                      </> : <div className="text-[8px] text-slate-600">No posture observation</div>}
                    </div>
                    <div className="min-w-0 border-l border-white/[0.06] pl-2">
                      <div className="text-[8px] uppercase tracking-[0.08em] text-slate-500">TVS</div>
                      {latestTvs ? <>
                        <div className={`mt-0.5 break-words text-[9px] font-semibold ${normalizeState(latestTvs.verification.verification_band ?? latestTvs.verification.band) === "TRUSTED" ? "text-emerald-300" : "text-slate-200"}`}>{latestTvsBand}</div>
                        <div className="text-[8px] text-slate-500">{formatDate(latestTvs.verificationTimestamp, presentation)}</div>
                        {!latestTvsInWindow ? <div className="text-[7px] text-amber-300">Outside window</div> : null}
                      </> : <div className="text-[8px] text-slate-600">Not supplied</div>}
                    </div>
                    <div className="col-span-2 min-w-0 border-t border-white/[0.06] pt-1">
                      <div className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[8px]">
                        <span className="uppercase tracking-[0.08em] text-slate-500">Temporal Trust</span>
                        {latestTemporal ? <>
                          <span className="font-semibold text-amber-200">{eventMarkers(latestTemporal.temporal).material ? "Material event" : "Revalidation required"}</span>
                          <span className="text-slate-500">{formatDate(latestTemporal.temporalTimestamp, presentation)}</span>
                          {!isInWindow(latestTemporal.temporalTimestamp) ? <span className="text-amber-300">Outside window</span> : null}
                        </> : <span className="text-slate-600">{hasUntimedTemporalEvent ? "Event · timestamp not supplied" : "No event supplied"}</span>}
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>

        <div className="mt-4 space-y-2">
          {([
            { channel: "TVS" as const, label: "TVS verification", caption: "Independent source-owned verification observations", markers: globalTvsMarkers, baseY: CHANNEL_LANE_HEIGHT / 2, color: "emerald" },
            { channel: "TEMPORAL" as const, label: "Temporal Trust", caption: "Formal material and revalidation events", markers: globalTemporalMarkers, baseY: CHANNEL_LANE_HEIGHT / 2, color: "amber" },
          ]).map((lane) => (
            <div key={lane.channel} className="grid gap-2" style={{ gridTemplateColumns: `${PILLAR_COLUMN}px minmax(0,1fr) ${CURRENT_COLUMN}px` }}>
              <div className="flex flex-col items-end justify-center pr-2 text-right">
                <div className="text-[10px] font-semibold uppercase tracking-[0.08em] text-slate-200">{lane.label}</div>
                <div className="mt-1 text-[8px] text-slate-500">{lane.caption}</div>
              </div>
              <div className="relative rounded-lg border border-[#1E344F] bg-[#081426]" style={{ height: `${CHANNEL_LANE_HEIGHT}px` }}>
                <div className="pointer-events-none absolute inset-x-0 border-t border-white/[0.13]" style={{ top: `${lane.baseY}px` }} />
                {ticks.map((tick) => <div key={`${lane.channel}:guide:${tick}`} className="pointer-events-none absolute bottom-0 top-0 border-l border-dashed border-white/[0.045]" style={{ left: `${xForTime(tick)}%` }} />)}
                {lane.markers.map((marker) => {
                  const observation = marker.members[0];
                  const isTvs = lane.channel === "TVS";
                  const rawBand = observation.verification.verification_band ?? observation.verification.band;
                  const temporalEvent = eventMarkers(observation.temporal);
                  const showTooltip = marker.members.length === 1 && activeObservation === observation;
                  const markerColor = isTvs ? verificationColor(rawBand) : temporalEvent.revalidation ? "bg-rose-400" : "bg-amber-300";
                  const markerTop = lane.baseY + marker.yOffset - (marker.latest ? 6 : 5);
                  const tooltipWidth = 310;
                  const tooltipStyle: CSSProperties = marker.x < 64
                    ? { left: `clamp(10px, calc(${marker.x}% + 15px), calc(100% - ${tooltipWidth + 10}px))` }
                    : { left: `clamp(10px, calc(${marker.x}% - ${tooltipWidth + 15}px), calc(100% - ${tooltipWidth + 10}px))` };
                  return (
                    <div key={marker.key} className="pointer-events-none absolute inset-0" style={{ zIndex: showTooltip ? 90 : marker.latest ? 60 : 30 }}>
                      {marker.jittered ? <span aria-hidden="true" className="pointer-events-none absolute border-l border-dotted border-white/35" style={{ left: `${marker.anchorX}%`, top: `${Math.min(lane.baseY, lane.baseY + marker.yOffset)}px`, height: `${Math.abs(marker.yOffset)}px` }} /> : null}
                      {marker.members.length > 1 ? (
                        <button type="button" aria-label={`Open cluster of ${marker.members.length} ${lane.label} observations`} title={`${marker.members.length} ${lane.label} observations · ${markerTimeRangeLabel(marker.members, lane.channel, presentation)} · select to inspect`} onClick={(event) => { event.stopPropagation(); setPinned(null); setHovered(null); setSelectedCluster({ channel: lane.channel, observations: marker.members }); }} className={`pointer-events-auto absolute -translate-x-1/2 rounded-full border bg-[#10233D] px-2.5 py-1 text-[9px] font-bold tabular-nums shadow-[0_0_0_2px_rgba(2,8,23,.9)] focus:outline-none focus:ring-2 ${isTvs ? "border-emerald-300/60 text-emerald-100 focus:ring-emerald-300" : "border-amber-300/60 text-amber-100 focus:ring-amber-300"} ${marker.latest ? "ring-2 ring-white" : ""}`} style={{ left: `${marker.x}%`, top: `${lane.baseY + marker.yOffset - 10}px` }}>{marker.members.length}</button>
                      ) : (
                        <button type="button" aria-label={`${pillarLabel(observation.pillar)} ${lane.label} observation for claim ${observation.claimId ?? "not supplied"}, ${formatDateTime(isTvs ? observation.verificationTimestamp : observation.temporalTimestamp, presentation)}`} aria-pressed={pinned === observation} onMouseEnter={() => { if (!pinned) setHovered(observation); }} onFocus={() => { if (!pinned) setHovered(observation); }} onMouseLeave={(event) => { const next = event.relatedTarget; if (next instanceof Node && event.currentTarget.parentElement?.contains(next)) return; if (!pinned) setHovered(null); }} onBlur={() => { if (!pinned) setHovered(null); }} onClick={(event) => { event.stopPropagation(); selectObservation(observation); }} className={`pointer-events-auto absolute -translate-x-1/2 border ${marker.latest ? "h-[13px] w-[13px] border-white ring-2 ring-white ring-offset-1 ring-offset-[#081426]" : isTvs ? "h-[10px] w-[10px] border-white/60" : "h-[10px] w-[10px] border-white/60"} ${isTvs ? markerColor : `${markerColor} rotate-45 rounded-[2px]`} rounded-full focus:outline-none focus:ring-2 ${isTvs ? "focus:ring-emerald-300" : "focus:ring-amber-300"}`} style={{ left: `${marker.x}%`, top: `${markerTop}px` }} title={`${lane.label}: ${isTvs ? titleCase(rawBand) : temporalEvent.material ? "Material event" : "Revalidation required"} · ${formatDateTime(isTvs ? observation.verificationTimestamp : observation.temporalTimestamp, presentation)}`} />
                      )}
                      {showTooltip ? <div className="pointer-events-auto absolute top-1/2 z-[95] -translate-y-1/2" style={tooltipStyle} onMouseEnter={() => { if (!pinned) setHovered(observation); }} onMouseLeave={() => { if (!pinned) setHovered(null); }} onClick={(event) => event.stopPropagation()}>{renderInspection(observation, pinned === observation)}</div> : null}
                    </div>
                  );
                })}
              </div>
              <div />
            </div>
          ))}
        </div>

        <div className="grid gap-2 pt-3" style={{ gridTemplateColumns: `${PILLAR_COLUMN}px minmax(0,1fr) ${CURRENT_COLUMN}px` }}>
          <div className="pt-1 text-right text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-500">Time</div>
          <div className="relative h-7 border-t border-white/10">
            {ticks.map((tick) => <div key={`bottom:${tick}`} className="absolute top-0 -translate-x-1/2" style={{ left: `${xForTime(tick)}%` }}><div className="h-2 w-px bg-slate-700" /><div className="mt-1 whitespace-nowrap text-[9px] font-medium text-slate-400">{tickLabel(tick, spanDays, presentation)}</div></div>)}
          </div>
          <div />
        </div>

        {selectedCluster ? (
          <div className="mt-4 rounded-xl border border-cyan-300/25 bg-cyan-300/[0.05] p-3" onClick={(event) => event.stopPropagation()}>
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 pb-2">
              <div><div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-cyan-200">Observation cluster inspection</div><div className="mt-0.5 text-xs text-slate-200">{selectedCluster.observations.length} original claim/version records · no observations discarded</div></div>
              <button type="button" onClick={() => setSelectedCluster(null)} className="rounded-md border border-white/15 px-2.5 py-1 text-[9px] text-slate-300 hover:bg-white/5">Close cluster</button>
            </div>
            <div className="mt-2 max-h-64 space-y-1 overflow-y-auto">
              {[...selectedCluster.observations].sort((a, b) => {
                const getTime = (item: Observation) => selectedCluster.channel === "TVS" ? item.verificationTimestamp : selectedCluster.channel === "TEMPORAL" ? item.temporalTimestamp : item.timestamp;
                return epoch(getTime(a)) - epoch(getTime(b));
              }).map((item) => {
                const itemTime = selectedCluster.channel === "TVS" ? item.verificationTimestamp : selectedCluster.channel === "TEMPORAL" ? item.temporalTimestamp : item.timestamp;
                const channelDetail = selectedCluster.channel === "TVS"
                  ? `TVS ${titleCase(item.verification.verification_band ?? item.verification.band, "Not supplied")}`
                  : selectedCluster.channel === "TEMPORAL"
                    ? (eventMarkers(item.temporal).material ? "Material event" : "Revalidation required")
                    : stateMeta(item.state).label;
                return <button key={`${item.claimId}:${item.versionNumber}:${item.pillar}`} type="button" onClick={() => selectObservation(item)} className="grid w-full gap-2 rounded-lg border border-white/[0.06] bg-white/[0.025] px-3 py-2 text-left hover:border-cyan-300/30 sm:grid-cols-[1fr_1fr_1fr_auto] sm:items-center">
                  <span className="text-[10px] font-semibold text-white">Claim {item.claimId ?? "—"} · Version {item.versionNumber ?? "—"}</span>
                  <span className="text-[10px] text-slate-300">{formatDateTime(itemTime, presentation)}</span>
                  <span className="text-[10px] text-slate-300">{channelDetail} · {pillarLabel(item.pillar)}</span>
                  <span className="text-[9px] font-semibold text-cyan-200">Inspect →</span>
                </button>;
              })}
            </div>
          </div>
        ) : null}
      </div>

      <div className="border-t border-white/10 px-5 py-3 sm:px-7">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
          <div className="flex flex-wrap items-center gap-2">
            <span className="mr-1 text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-500">Time window</span>
            {(["7D", "30D", "90D", "1Y", "5Y", "MAX"] as WindowPreset[]).map((option) => <button key={option} type="button" onClick={() => selectPreset(option)} className={`rounded-md border px-2.5 py-1.5 text-[9px] font-semibold tracking-[0.08em] transition-colors ${preset === option ? "border-cyan-300/40 bg-cyan-300/10 text-cyan-100" : "border-white/10 bg-white/[0.02] text-slate-400 hover:bg-white/[0.05] hover:text-white"}`}>{option}</button>)}
            <button type="button" onClick={() => selectPreset("CUSTOM")} className={`rounded-md border px-2.5 py-1.5 text-[9px] font-semibold tracking-[0.08em] transition-colors ${preset === "CUSTOM" ? "border-cyan-300/40 bg-cyan-300/10 text-cyan-100" : "border-white/10 bg-white/[0.02] text-slate-400 hover:bg-white/[0.05] hover:text-white"}`}>Custom</button>
          </div>
          {preset !== "MAX" && preset !== "CUSTOM" ? <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={() => shiftWindow(-1)} disabled={viewEnd <= absoluteMin} className="rounded-md border border-white/10 px-3 py-1.5 text-[9px] font-semibold text-slate-300 disabled:cursor-not-allowed disabled:opacity-40">← Earlier</button>
            <button type="button" onClick={jumpLatest} className="rounded-md border border-cyan-300/25 bg-cyan-300/10 px-3 py-1.5 text-[9px] font-semibold text-cyan-100">Latest</button>
            <button type="button" onClick={() => shiftWindow(1)} disabled={viewEnd >= absoluteMax} className="rounded-md border border-white/10 px-3 py-1.5 text-[9px] font-semibold text-slate-300 disabled:cursor-not-allowed disabled:opacity-40">Later →</button>
          </div> : <button type="button" onClick={jumpLatest} className="self-start rounded-md border border-cyan-300/25 bg-cyan-300/10 px-3 py-1.5 text-[9px] font-semibold text-cyan-100">Return to latest</button>}
        </div>
        {preset === "CUSTOM" ? <div className="mt-3 grid gap-3 rounded-xl border border-white/10 bg-white/[0.025] p-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
          <label className="block"><span className="mb-1 block text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-400">From date</span><input type="date" value={customStart} onChange={(event) => { setCustomStart(event.target.value); setPinned(null); setHovered(null); setSelectedCluster(null); }} className="w-full rounded-lg border border-white/15 bg-[#071327] px-3 py-2 text-xs text-white outline-none focus:border-cyan-300" /></label>
          <label className="block"><span className="mb-1 block text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-400">To date</span><input type="date" value={customEnd} onChange={(event) => { setCustomEnd(event.target.value); setPinned(null); setHovered(null); setSelectedCluster(null); }} className="w-full rounded-lg border border-white/15 bg-[#071327] px-3 py-2 text-xs text-white outline-none focus:border-cyan-300" /></label>
          <div className="pb-2 text-[9px] text-slate-400">{customRangeValid ? `${windowLabel(visibleWindowStart, visibleWindowEnd, presentation)} · ${visiblePostureObservations.length} posture observations` : <span className="text-rose-300">Enter valid dates; the start date must not be after the end date.</span>}</div>
        </div> : null}
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[9px] text-slate-500">
          <span>{latestOutsideWindowCount} pillar latest observation{latestOutsideWindowCount === 1 ? " is" : "s are"} outside this selected window; the latest rail remains all-history.</span>
          <span>{clusterEnabled ? "Historical density clustering enabled; click a count marker to inspect every record." : "Individual observations with collision-aware beeswarm separation; no synthetic dates."}</span>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-white/10 px-5 py-3 text-[9px] text-slate-300 sm:px-7">
        <span className="mr-1 font-semibold uppercase tracking-[0.18em] text-slate-500">Channels</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-3 w-2 rounded-sm bg-sky-500" />Institutional posture</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-emerald-300" />TVS verification</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rotate-45 bg-amber-300" />Temporal Trust</span>
        <span className="ml-auto text-right text-slate-400">Latest overall is independent of the selected window · 1Y/5Y/MAX cluster by display density · custom ranges retain exact source dates · no history is interpolated.</span>
      </div>
    </section>
  );
}
