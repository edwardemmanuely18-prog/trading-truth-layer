"use client";

import { useMemo, useState } from "react";
import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";

type Row = Record<string, unknown>;
type AxisMode = "ELAPSED_TIME" | "OBSERVATION_SPACING";
type ViewMode = "AUTO" | "FULL_RANGE" | "FOCUS_TRANSITIONS";
type PeriodMode = "30D" | "60D" | "90D" | "1Y" | "CUSTOM";
type Inspection = { id: string; kind: "OBSERVATION" | "INTERVAL"; record: Row };
type Props = { graph?: Row | null };
type IntervalSegment = {
  key: string;
  interval: Row;
  index: number;
  x1: number;
  x2: number;
  y: number;
  status: string;
  durationMs: number;
};

const FALLBACK_LANES = ["DEVELOPING", "ESTABLISHED", "INSUFFICIENT", "LIMITED", "SUPPORTED"];
const SVG_WIDTH = 1200;
const PLOT_LEFT = 225;
const PLOT_RIGHT = 1165;
const PLOT_WIDTH = PLOT_RIGHT - PLOT_LEFT;
const STATE_TOP = 72;
const STATE_STEP = 30;
const STABLE_Y = 296;
const CHANGED_Y = 338;
const UNESTABLISHED_Y = 380;
const TREND_Y = 464;
const AXIS_Y = 510;
const SVG_HEIGHT = 540;
const PERIOD_OPTIONS: Array<{ value: PeriodMode; label: string; days?: number }> = [
  { value: "30D", label: "Last 30 days", days: 30 },
  { value: "60D", label: "Last 60 days", days: 60 },
  { value: "90D", label: "Last 90 days", days: 90 },
  { value: "1Y", label: "1 year" },
  { value: "CUSTOM", label: "Custom" },
];

function asRecord(value: unknown): Row {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? value as Row : {};
}

function asRows(value: unknown): Row[] {
  return Array.isArray(value)
    ? value.filter((item): item is Row => item !== null && typeof item === "object" && !Array.isArray(item)) as Row[]
    : [];
}

function asText(value: unknown, fallback = "Not supplied"): string {
  if (value === null || value === undefined || value === "") return fallback;
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return String(value);
  return fallback;
}

function parseTimestamp(value: unknown): number | null {
  if (typeof value !== "string" || !value.trim()) return null;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function dateLabel(value: unknown, withTime = false, format?: (value: unknown, options?: Intl.DateTimeFormatOptions, fallback?: string) => string): string {
  const parsed = typeof value === "number" ? value : parseTimestamp(value);
  if (parsed === null) return "Timestamp not supplied";
  const instant = new Date(parsed);
  return format
    ? format(instant, {
        day: "2-digit", month: "short",
        ...(withTime ? { year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" as const } : {}),
      }, "Timestamp not supplied")
    : instant.toISOString();
}

function humanize(value: unknown): string {
  return asText(value, "Not supplied").replace(/_/g, " ").toLowerCase().replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function stableId(record: Row, fallback: string): string {
  return asText(record.observation_id ?? record.event_id ?? record.state_id, fallback);
}

function laneY(state: string, lanes: string[]): number {
  const index = lanes.indexOf(state.toUpperCase());
  return STATE_TOP + (index < 0 ? lanes.length : index) * STATE_STEP;
}

function buttonClass(active: boolean): string {
  return active
    ? "rounded-lg border border-cyan-300 bg-cyan-50 px-3 py-2 text-xs font-semibold text-cyan-950 shadow-sm"
    : "rounded-lg border border-slate-600 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 hover:border-cyan-700 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40";
}

function dateInputClass(): string {
  return "rounded-lg border border-slate-600 bg-slate-900 px-2.5 py-2 text-xs text-slate-100 outline-none focus:border-cyan-400";
}

function DetailField({ label, value }: { label: string; value: unknown }) {
  return (
    <div className="min-w-0">
      <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-400">{label}</div>
      <div className="mt-1 break-words text-xs font-medium text-white">{asText(value)}</div>
    </div>
  );
}

function SummaryCard({ label, value, detail, accent = "cyan" }: { label: string; value: unknown; detail?: string; accent?: "cyan" | "green" | "violet" | "amber" }) {
  const accentClass = accent === "green" ? "text-emerald-300" : accent === "violet" ? "text-violet-300" : accent === "amber" ? "text-amber-300" : "text-cyan-300";
  return (
    <div className="min-w-0 rounded-xl border border-white/10 bg-slate-900/70 px-3.5 py-3">
      <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-400">{label}</div>
      <div className={`mt-1 text-base font-bold ${accentClass}`}>{asText(value)}</div>
      {detail ? <div className="mt-1 text-[10px] leading-4 text-slate-400">{detail}</div> : null}
    </div>
  );
}

function durationLabel(milliseconds: number): string {
  const totalSeconds = Math.max(0, Math.round(milliseconds / 1000));
  const days = Math.floor(totalSeconds / 86400);
  const hours = Math.floor((totalSeconds % 86400) / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  const parts: string[] = [];
  if (days) parts.push(`${days}d`);
  if (hours) parts.push(`${hours}h`);
  if (minutes) parts.push(`${minutes}m`);
  if (!days && !hours && seconds) parts.push(`${seconds}s`);
  return parts.slice(0, 2).join(" ") || "Less than 1s";
}

function localDateBoundary(value: string, endOfDay: boolean): number | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const [year, month, day] = value.split("-").map(Number);
  const date = endOfDay
    ? new Date(year, month - 1, day, 23, 59, 59, 999)
    : new Date(year, month - 1, day, 0, 0, 0, 0);
  return Number.isFinite(date.getTime()) ? date.getTime() : null;
}

export default function TrustIntelligenceInstitutionalStabilityTrendGraph({ graph }: Props) {
  const presentation = useTIWorkspacePresentation();
  const dateLabelForWorkspace = (value: unknown, withTime = false) => dateLabel(value, withTime, presentation.formatDateTime);
  const source = asRecord(graph);
  const series = asRows(source.series);
  const manifest = asRecord(source.history_manifest);
  const eligibility = asRecord(source.connection_eligibility ?? manifest.connection_eligibility);
  const connectionEstablished = String(eligibility.status ?? "NOT_ESTABLISHED").toUpperCase() === "ESTABLISHED";
  const stability = asRecord(source.stability_determination);
  const trend = asRecord(source.trend_determination);
  const stabilitySummary = asRecord(source.stability_summary);
  const trendSummary = asRecord(source.trend_summary);
  const lanes = (Array.isArray(source.state_lanes) ? source.state_lanes : FALLBACK_LANES)
    .map((item) => String(item).toUpperCase())
    .filter((item, index, all) => FALLBACK_LANES.includes(item) && all.indexOf(item) === index);
  const effectiveLanes = lanes.length ? lanes : FALLBACK_LANES;

  const [periodMode, setPeriodMode] = useState<PeriodMode>("30D");
  const [customStart, setCustomStart] = useState("");
  const [customEnd, setCustomEnd] = useState("");
  const [anchorNow] = useState(() => Date.now());
  const [viewMode, setViewMode] = useState<ViewMode>("AUTO");
  const [axisMode, setAxisMode] = useState<AxisMode>("ELAPSED_TIME");
  const [zoom, setZoom] = useState(1);
  const [hovered, setHovered] = useState<Inspection | null>(null);
  const [pinned, setPinned] = useState<Inspection | null>(null);

  const periodWindow = useMemo(() => {
    if (periodMode === "CUSTOM") {
      const start = localDateBoundary(customStart, false);
      const end = localDateBoundary(customEnd, true);
      return { start, end, valid: start !== null && end !== null && start <= end };
    }
    if (periodMode === "1Y") {
      const startDate = new Date(anchorNow);
      startDate.setFullYear(startDate.getFullYear() - 1);
      return { start: startDate.getTime(), end: anchorNow, valid: true };
    }
    const selected = PERIOD_OPTIONS.find((option) => option.value === periodMode);
    const days = selected?.days ?? 30;
    return { start: anchorNow - days * 24 * 60 * 60 * 1000, end: anchorNow, valid: true };
  }, [periodMode, customStart, customEnd, anchorNow]);

  const periodLabel = PERIOD_OPTIONS.find((option) => option.value === periodMode)?.label ?? "Selected period";
  const periodReady = periodMode !== "CUSTOM" || periodWindow.valid;
  const periodStart = periodWindow.start;
  const periodEnd = periodWindow.end;

  const allStatePoints = useMemo(() => series
    .map((record, index) => ({
      record,
      index,
      id: stableId(record, `state-observation-${index + 1}`),
      sequenceIndex: typeof record.sequence_index === "number" ? record.sequence_index : index,
      state: String(record.state ?? "").toUpperCase(),
      timestamp: parseTimestamp(record.timestamp),
      eligible: record.time_axis_eligible === true && parseTimestamp(record.timestamp) !== null && Boolean(record.state),
      isCurrent: record.is_current_snapshot === true || record.current_snapshot_merged === true,
    }))
    .filter((point): point is typeof point & { timestamp: number } => point.eligible && point.timestamp !== null)
    .sort((left, right) => left.timestamp - right.timestamp), [series]);

  const filteredStatePoints = useMemo(() => {
    if (!periodReady || periodStart === null || periodEnd === null) return [];
    return allStatePoints.filter((point) => point.timestamp >= periodStart && point.timestamp <= periodEnd);
  }, [allStatePoints, periodReady, periodStart, periodEnd]);

  const unplacedStatePoints = series.filter((record) => record.time_axis_eligible !== true || parseTimestamp(record.timestamp) === null || !record.state);
  const rawIntervals = asRows(source.stability_intervals);
  const selectedIntervals = useMemo(() => {
    const pointById = new Map(filteredStatePoints.map((point) => [point.id, point]));
    return rawIntervals.filter((interval) => {
      const fromId = asText(interval.from_observation_id, "");
      const toId = asText(interval.to_observation_id, "");
      const fromPoint = pointById.get(fromId);
      const toPoint = pointById.get(toId);
      if (fromPoint && toPoint) return true;
      const start = parseTimestamp(interval.from_timestamp);
      const end = parseTimestamp(interval.to_timestamp);
      return start !== null && end !== null && periodStart !== null && periodEnd !== null
        && start >= periodStart && end <= periodEnd
        && filteredStatePoints.some((point) => point.timestamp === start)
        && filteredStatePoints.some((point) => point.timestamp === end);
    }).sort((left, right) => (parseTimestamp(left.from_timestamp) ?? 0) - (parseTimestamp(right.from_timestamp) ?? 0));
  }, [rawIntervals, filteredStatePoints, periodStart, periodEnd]);

  const changedIntervals = selectedIntervals.filter((interval) => String(interval.status ?? "").toUpperCase() === "STATE_CHANGED");
  const stableIntervals = selectedIntervals.filter((interval) => String(interval.status ?? "").toUpperCase() === "STABLE");
  const windowComparisonReady = periodReady && connectionEstablished && filteredStatePoints.length >= 2 && selectedIntervals.length > 0;
  const windowStabilityStatus = !periodReady
    ? "NOT_ESTABLISHED"
    : !connectionEstablished
      ? String(stability.status ?? "NOT_ESTABLISHED").toUpperCase()
      : filteredStatePoints.length < 2 || selectedIntervals.length === 0
        ? "INSUFFICIENT_HISTORY"
        : changedIntervals.length > 0
          ? "STATE_CHANGED"
          : stableIntervals.length === selectedIntervals.length
            ? "STABLE"
            : "NOT_ESTABLISHED";
  const windowTrendStatus = !periodReady
    ? "NOT_ESTABLISHED"
    : !connectionEstablished
      ? String(trend.trend ?? trendSummary.trend ?? "NOT_ESTABLISHED").toUpperCase()
      : filteredStatePoints.length < 2 || selectedIntervals.length === 0
        ? "INSUFFICIENT_HISTORY"
        : changedIntervals.length > 0
          ? "STATE_CHANGED"
          : stableIntervals.length === selectedIntervals.length
            ? "STABLE"
            : "NOT_ESTABLISHED";

  const transitions = changedIntervals;
  const excludedStatePoints = unplacedStatePoints;
  const historyCount = filteredStatePoints.length;
  const unplacedCount = excludedStatePoints.length;
  const currentSnapshotIncluded = filteredStatePoints.some((point) => point.isCurrent);
  const currentSnapshotMerged = manifest.current_snapshot_merged_with_retained_observation === true
    || Boolean(stabilitySummary.current_snapshot_merged_with_retained_observation)
    || filteredStatePoints.some((point) => point.record.current_snapshot_merged === true);
  const stableIntervalCount = stableIntervals.length;
  const changedIntervalCount = changedIntervals.length;
  const comparisonCount = windowComparisonReady ? selectedIntervals.length : null;
  const connectionReasons = Array.isArray(eligibility.reasons) ? eligibility.reasons.map(String) : [];
  const fullMin = filteredStatePoints.length ? filteredStatePoints[0].timestamp : null;
  const fullMax = filteredStatePoints.length ? filteredStatePoints[filteredStatePoints.length - 1].timestamp : null;
  const transitionTimes = transitions.flatMap((record) => [parseTimestamp(record.from_timestamp), parseTimestamp(record.to_timestamp)]).filter((value): value is number => value !== null);

  let viewMin = fullMin;
  let viewMax = fullMax;
  if (viewMode === "FOCUS_TRANSITIONS" && transitionTimes.length) {
    const min = Math.min(...transitionTimes);
    const max = Math.max(...transitionTimes);
    const padding = Math.max((max - min) * 0.18, 60 * 60 * 1000);
    viewMin = min - padding;
    viewMax = max + padding;
  }
  if (viewMin !== null && viewMax !== null) {
    if (viewMin === viewMax) {
      viewMin -= 12 * 60 * 60 * 1000;
      viewMax += 12 * 60 * 60 * 1000;
    }
    if (viewMode === "AUTO") {
      const padding = (viewMax - viewMin) * 0.035;
      viewMin -= padding;
      viewMax += padding;
    }
    if (viewMode === "FULL_RANGE") {
      viewMin = fullMin;
      viewMax = fullMax;
      if (viewMin !== null && viewMax !== null && viewMin === viewMax) {
        viewMin -= 12 * 60 * 60 * 1000;
        viewMax += 12 * 60 * 60 * 1000;
      }
    }
    if (viewMin !== null && viewMax !== null) {
      const center = (viewMin + viewMax) / 2;
      const span = (viewMax - viewMin) / zoom;
      viewMin = center - span / 2;
      viewMax = center + span / 2;
    }
  }

  const visibleStatePoints = filteredStatePoints.filter((point) => viewMin === null || viewMax === null || (point.timestamp >= viewMin && point.timestamp <= viewMax));
  const xForTime = (timestamp: number): number => {
    if (axisMode === "OBSERVATION_SPACING") {
      const visibleIndex = visibleStatePoints.findIndex((point) => point.timestamp === timestamp);
      const count = Math.max(visibleStatePoints.length, 2);
      const resolvedIndex = visibleIndex >= 0 ? visibleIndex : 0;
      return PLOT_LEFT + (resolvedIndex / (count - 1)) * PLOT_WIDTH;
    }
    if (viewMin === null || viewMax === null || viewMax === viewMin) return PLOT_LEFT + PLOT_WIDTH / 2;
    return PLOT_LEFT + ((timestamp - viewMin) / (viewMax - viewMin)) * PLOT_WIDTH;
  };

  const stepPath = useMemo(() => {
    if (!windowComparisonReady || visibleStatePoints.length < 2) return "";
    let path = "";
    let previous: (typeof visibleStatePoints)[number] | null = null;
    for (const point of visibleStatePoints) {
      if (!effectiveLanes.includes(point.state)) {
        previous = null;
        continue;
      }
      const x = xForTime(point.timestamp);
      const y = laneY(point.state, effectiveLanes);
      if (!previous || point.sequenceIndex !== previous.sequenceIndex + 1) path += `${path ? " " : ""}M ${x} ${y}`;
      else path += ` H ${x} V ${y}`;
      previous = point;
    }
    return path;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [windowComparisonReady, visibleStatePoints, effectiveLanes, axisMode, viewMin, viewMax]);

  const ticks = useMemo(() => {
    if (axisMode === "OBSERVATION_SPACING") {
      if (!visibleStatePoints.length) return [];
      const count = Math.min(6, visibleStatePoints.length);
      return Array.from({ length: count }, (_, index) => {
        const selectedIndex = count === 1 ? 0 : Math.round((index / (count - 1)) * (visibleStatePoints.length - 1));
        const point = visibleStatePoints[selectedIndex];
        return { x: PLOT_LEFT + (selectedIndex / Math.max(visibleStatePoints.length - 1, 1)) * PLOT_WIDTH, label: `Obs. ${point.sequenceIndex + 1}` };
      });
    }
    if (viewMin === null || viewMax === null) return [];
    return Array.from({ length: 6 }, (_, index) => {
      const value = viewMin! + ((viewMax! - viewMin!) * index) / 5;
      return { x: PLOT_LEFT + (index / 5) * PLOT_WIDTH, label: dateLabelForWorkspace(value) };
    });
  }, [axisMode, visibleStatePoints, viewMin, viewMax]);

  const intervalSegments: IntervalSegment[] = selectedIntervals.flatMap((interval, index) => {
    const start = parseTimestamp(interval.from_timestamp);
    const end = parseTimestamp(interval.to_timestamp);
    if (start === null || end === null || start > end || viewMin === null || viewMax === null || end < viewMin || start > viewMax) return [];
    const status = String(interval.status ?? "NOT_ESTABLISHED").toUpperCase();
    if (!["STABLE", "STATE_CHANGED", "NOT_ESTABLISHED"].includes(status)) return [];
    const clippedStart = Math.max(start, viewMin);
    const clippedEnd = Math.min(end, viewMax);
    let x1 = xForTime(clippedStart);
    let x2 = xForTime(clippedEnd);
    if (axisMode === "OBSERVATION_SPACING") {
      const fromId = asText(interval.from_observation_id, "");
      const toId = asText(interval.to_observation_id, "");
      const fromIndex = visibleStatePoints.findIndex((point) => point.id === fromId);
      const toIndex = visibleStatePoints.findIndex((point) => point.id === toId);
      const count = Math.max(visibleStatePoints.length, 2);
      x1 = fromIndex >= 0
        ? PLOT_LEFT + (fromIndex / (count - 1)) * PLOT_WIDTH
        : start < (viewMin ?? start) ? PLOT_LEFT : xForTime(clippedStart);
      x2 = toIndex >= 0
        ? PLOT_LEFT + (toIndex / (count - 1)) * PLOT_WIDTH
        : end > (viewMax ?? end) ? PLOT_RIGHT : xForTime(clippedEnd);
    }
    const width = Math.max(3, x2 - x1);
    const y = status === "STABLE" ? STABLE_Y : status === "STATE_CHANGED" ? CHANGED_Y : UNESTABLISHED_Y;
    return [{ key: asText(interval.interval_id, `interval-${index + 1}`), interval, index, x1, x2: x1 + width, y, status, durationMs: end - start }];
  });

  const trendStart = visibleStatePoints.length ? xForTime(visibleStatePoints[0].timestamp) : PLOT_LEFT;
  const trendEnd = visibleStatePoints.length ? xForTime(visibleStatePoints[visibleStatePoints.length - 1].timestamp) : PLOT_RIGHT;
  const trendColour = windowTrendStatus === "STABLE" ? "#16a36f" : windowTrendStatus === "STATE_CHANGED" ? "#3b82f6" : "#64748b";
  const trendLabel = windowTrendStatus === "STABLE"
    ? "STABLE — NO CATEGORICAL STATE CHANGE"
    : windowTrendStatus === "STATE_CHANGED"
      ? "STATE CHANGED — DIRECTION NOT INFERRED"
      : windowTrendStatus === "INSUFFICIENT_HISTORY"
        ? "INSUFFICIENT HISTORY"
        : "NOT ESTABLISHED";

  const currentInspection = hovered ?? pinned;
  const pinObservation = (record: Row, fallback: string) => setPinned({ id: stableId(record, fallback), kind: "OBSERVATION", record });
  const pinInterval = (segment: IntervalSegment) => setPinned({ id: segment.key, kind: "INTERVAL", record: segment.interval });
  const intervalY = (status: string) => status === "STABLE" ? STABLE_Y : status === "STATE_CHANGED" ? CHANGED_Y : UNESTABLISHED_Y;
  const selectedStateNames = Array.from(new Set(filteredStatePoints.map((point) => point.state))).filter(Boolean);
  const currentStateLabel = selectedStateNames.length === 1 ? humanize(selectedStateNames[0]) : selectedStateNames.length > 1 ? "Multiple states" : "Not established";
  const trendDetail = windowTrendStatus === "STABLE"
    ? `${stableIntervalCount} of ${comparisonCount} selected comparisons retain the same state.`
    : windowTrendStatus === "STATE_CHANGED"
      ? `${changedIntervalCount} categorical state changes observed in the selected period.`
      : "A comparable adjacent-observation basis is not available for this period.";
  const intervalCountLabel = windowComparisonReady ? String(selectedIntervals.length) : "Not established";

  return (
    <section className="overflow-hidden rounded-2xl border border-slate-800 bg-[#07111f] shadow-[0_18px_48px_-30px_rgba(2,8,23,0.8)]">
      <div className="border-b border-white/10 bg-gradient-to-r from-slate-950 via-slate-900 to-cyan-950 px-5 py-5 text-white md:px-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="text-[9px] font-semibold uppercase tracking-[0.2em] text-cyan-300">Institutional monitoring · TI-05</div>
            <h2 className="mt-1 text-lg font-semibold">Institutional Stability &amp; Trend Monitor</h2>
            <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-300">Canonical institutional-state history, elapsed stability intervals and categorical trend across the selected observation window.</p>
          </div>
          <div className="rounded-lg border border-cyan-800 bg-cyan-950/60 px-3 py-2 text-[10px] text-cyan-100">Categorical state · not a numeric trust score</div>
        </div>
        <div className="mt-4 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
          <SummaryCard label="Observations in selected period" value={periodReady ? historyCount : "Not established"} detail={periodReady ? `${dateLabelForWorkspace(periodStart ?? null)} — ${dateLabelForWorkspace(periodEnd ?? null)}` : "Select a valid custom date range"} />
          <SummaryCard label="Stability" value={humanize(windowStabilityStatus)} detail={windowComparisonReady ? `${stableIntervalCount} of ${comparisonCount} comparisons stable` : "Selected-period comparison basis"} accent="green" />
          <SummaryCard label="State trend" value={humanize(windowTrendStatus)} detail={trendDetail} accent="violet" />
          <SummaryCard label="Eligible comparisons" value={intervalCountLabel} detail={windowComparisonReady ? `${changedIntervalCount} state changes` : "Requires two eligible observations"} accent="amber" />
        </div>
      </div>

      <div className="space-y-4 p-4 md:p-5">
        <div className="rounded-xl border border-slate-700 bg-slate-900/80 p-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-cyan-300">Observation window</div>
              <div className="mt-1 text-xs text-slate-300">Filter the institutional history, stability intervals and selected-period determination.</div>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {PERIOD_OPTIONS.map((option) => (
                <button key={option.value} type="button" className={buttonClass(periodMode === option.value)} onClick={() => { setPeriodMode(option.value); setViewMode("AUTO"); setZoom(1); setPinned(null); setHovered(null); }}>{option.label}</button>
              ))}
            </div>
          </div>
          {periodMode === "CUSTOM" ? (
            <div className="mt-3 flex flex-wrap items-end gap-3 border-t border-slate-700 pt-3">
              <label className="grid gap-1 text-[10px] font-medium text-slate-300">From <input aria-label="Custom range start date" type="date" value={customStart} max={customEnd || undefined} onChange={(event) => { setCustomStart(event.target.value); setViewMode("AUTO"); setZoom(1); }} className={dateInputClass()} /></label>
              <label className="grid gap-1 text-[10px] font-medium text-slate-300">To <input aria-label="Custom range end date" type="date" value={customEnd} min={customStart || undefined} onChange={(event) => { setCustomEnd(event.target.value); setViewMode("AUTO"); setZoom(1); }} className={dateInputClass()} /></label>
              {!periodReady ? <span className="pb-2 text-[10px] text-amber-300">Choose valid start and end dates; the end date must not precede the start date.</span> : <span className="pb-2 text-[10px] text-slate-400">Custom dates use your browser&apos;s local calendar day.</span>}
            </div>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" className={buttonClass(viewMode === "AUTO")} onClick={() => { setViewMode("AUTO"); setZoom(1); }}>Auto view</button>
            <button type="button" className={buttonClass(viewMode === "FULL_RANGE")} onClick={() => { setViewMode("FULL_RANGE"); setZoom(1); }}>Full range</button>
            <button type="button" className={buttonClass(viewMode === "FOCUS_TRANSITIONS")} onClick={() => { setViewMode("FOCUS_TRANSITIONS"); setZoom(1); }} disabled={!transitions.length}>Focus transitions</button>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" className={buttonClass(axisMode === "ELAPSED_TIME")} onClick={() => setAxisMode("ELAPSED_TIME")}>Elapsed time</button>
            <button type="button" className={buttonClass(axisMode === "OBSERVATION_SPACING")} onClick={() => setAxisMode("OBSERVATION_SPACING")}>Observation spacing</button>
            <div className="inline-flex items-center overflow-hidden rounded-lg border border-slate-600 bg-slate-900">
              <button type="button" className="px-3 py-2 text-sm text-slate-200 hover:bg-slate-800" aria-label="Zoom out" onClick={() => setZoom((value) => Math.max(0.5, value / 1.25))}>−</button>
              <span className="border-x border-slate-700 px-2 py-2 text-[10px] text-slate-300">{zoom.toFixed(2)}×</span>
              <button type="button" className="px-3 py-2 text-sm text-slate-200 hover:bg-slate-800" aria-label="Zoom in" onClick={() => setZoom((value) => Math.min(8, value * 1.25))}>+</button>
              <button type="button" className="border-l border-slate-700 px-3 py-2 text-[10px] text-slate-300 hover:bg-slate-800" onClick={() => { setZoom(1); setViewMode("AUTO"); setPinned(null); setHovered(null); }}>Reset</button>
            </div>
          </div>
        </div>

        {viewMode === "FOCUS_TRANSITIONS" && transitions.length === 0 ? (
          <div className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-300">No established categorical state transitions are available in this selected period. The selected-period history remains in view.</div>
        ) : null}

        <div className="rounded-xl border border-slate-700 bg-[#030a16] p-2 md:p-3">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 px-1 text-[10px] text-slate-300">
            <div className="flex flex-wrap items-center gap-4">
              <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-cyan-400" />TI state observation</span>
              <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rotate-45 bg-amber-400" />Current snapshot</span>
              <span className="inline-flex items-center gap-1.5"><span className="h-2 w-4 rounded-sm bg-emerald-500" />Stable interval</span>
              <span className="inline-flex items-center gap-1.5"><span className="h-2 w-4 rounded-sm bg-blue-500" />State changed</span>
            </div>
            <span>{axisMode === "ELAPSED_TIME" ? "Elapsed canonical time" : "Equal observation spacing · not elapsed time"}</span>
          </div>

          {!periodReady ? (
            <div className="rounded-lg border border-dashed border-slate-700 px-4 py-12 text-center text-xs text-amber-200">Select a valid custom start and end date to display the institutional history.</div>
          ) : visibleStatePoints.length ? (
            <svg viewBox={`0 0 ${SVG_WIDTH} ${SVG_HEIGHT}`} className="block h-auto w-full select-none" role="img" aria-label="Institutional state trajectory, stability interval bars and categorical trend" onClick={() => { setPinned(null); setHovered(null); }}>
              <rect x="0" y="0" width={SVG_WIDTH} height={SVG_HEIGHT} rx="10" fill="#030a16" />

              <text x="14" y="19" fill="#67e8f9" fontSize="10" fontWeight="700" letterSpacing="1.3">INSTITUTIONAL STATE HISTORY</text>
              {effectiveLanes.map((lane) => {
                const y = laneY(lane, effectiveLanes);
                const selectedLane = selectedStateNames.includes(lane);
                return <g key={lane}><line x1={PLOT_LEFT} y1={y} x2={PLOT_RIGHT} y2={y} stroke={selectedLane ? "#42556f" : "#26364d"} strokeDasharray="3 6" strokeWidth="1"/><text x="14" y={y + 4} fill={selectedLane ? "#fcd34d" : "#a9b8cc"} fontSize="11" fontWeight={selectedLane ? "700" : "500"} letterSpacing="0.4">{lane}</text></g>;
              })}
              {windowComparisonReady && stepPath ? <path d={stepPath} fill="none" stroke="#22d3ee" strokeWidth="3" strokeLinejoin="round" strokeLinecap="round" opacity="0.95" /> : null}
              {visibleStatePoints.map((point, index) => {
                const x = xForTime(point.timestamp);
                const y = laneY(point.state, effectiveLanes);
                const isPinned = pinned?.id === point.id && pinned.kind === "OBSERVATION";
                return (
                  <g key={point.id} role="button" tabIndex={0} aria-label={`${point.state} observation ${point.sequenceIndex + 1} at ${dateLabelForWorkspace(point.timestamp, true)}; click to pin`} onMouseEnter={() => setHovered({ id: point.id, kind: "OBSERVATION", record: point.record })} onMouseLeave={() => setHovered(null)} onFocus={() => setHovered({ id: point.id, kind: "OBSERVATION", record: point.record })} onBlur={() => setHovered(null)} onClick={(event) => { event.stopPropagation(); pinObservation(point.record, `state-${index + 1}`); }} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); pinObservation(point.record, `state-${index + 1}`); } }} className="cursor-pointer outline-none">
                    {isPinned ? <circle cx={x} cy={y} r="13" fill="none" stroke="#f8fafc" strokeWidth="1.5" /> : null}
                    {point.isCurrent ? <polygon points={`${x},${y - 8} ${x + 8},${y} ${x},${y + 8} ${x - 8},${y}`} fill="#fbbf24" stroke="#fff7ed" strokeWidth="1.2" /> : <circle cx={x} cy={y} r="6.5" fill="#22d3ee" stroke="#cffafe" strokeWidth="1.2" />}
                    <circle cx={x} cy={y} r="13" fill="transparent" />
                  </g>
                );
              })}

              <line x1="0" y1="218" x2={SVG_WIDTH} y2="218" stroke="#334155" strokeWidth="1" />
              <text x="14" y="242" fill="#5eead4" fontSize="11" fontWeight="800" letterSpacing="1.3">STABILITY INTERVAL BARS</text>
              <text x="14" y="258" fill="#94a3b8" fontSize="9">{selectedIntervals.length} adjacent comparisons · interval width follows selected axis mode</text>
              {(["STABLE", "STATE_CHANGED", "NOT_ESTABLISHED"] as const).map((status) => {
                const y = intervalY(status);
                const label = status === "STATE_CHANGED" ? "STATE CHANGED" : status;
                return <g key={status}><line x1={PLOT_LEFT} y1={y} x2={PLOT_RIGHT} y2={y} stroke="#27364a" strokeDasharray="3 6"/><text x="14" y={y + 4} fill={status === "STABLE" ? "#86efac" : status === "STATE_CHANGED" ? "#93c5fd" : "#a8b3c4"} fontSize="10" fontWeight="600">{label}</text></g>;
              })}
              {intervalSegments.map((segment) => {
                const colour = segment.status === "STABLE" ? "#16a36f" : segment.status === "STATE_CHANGED" ? "#3b82f6" : "#64748b";
                const isPinned = pinned?.id === segment.key && pinned.kind === "INTERVAL";
                const width = Math.max(3, segment.x2 - segment.x1);
                return (
                  <g key={segment.key} role="button" tabIndex={0} aria-label={`${segment.key}, ${segment.status}, duration ${durationLabel(segment.durationMs)}`} onMouseEnter={() => setHovered({ id: segment.key, kind: "INTERVAL", record: segment.interval })} onMouseLeave={() => setHovered(null)} onFocus={() => setHovered({ id: segment.key, kind: "INTERVAL", record: segment.interval })} onBlur={() => setHovered(null)} onClick={(event) => { event.stopPropagation(); pinInterval(segment); }} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); pinInterval(segment); } }} className="cursor-pointer outline-none">
                    {isPinned ? <rect x={segment.x1 - 3} y={segment.y - 15} width={width + 6} height="30" rx="7" fill="none" stroke="#f8fafc" strokeWidth="1.2" /> : null}
                    <rect x={segment.x1} y={segment.y - 10} width={width} height="20" rx="5" fill={colour} opacity={segment.status === "STABLE" ? 0.95 : 0.9} />
                    {width > 34 ? <text x={segment.x1 + width / 2} y={segment.y + 3.5} textAnchor="middle" fill="#ecfdf5" fontSize="9" fontWeight="800">S{segment.index + 1}</text> : null}
                    <rect x={segment.x1 - 3} y={segment.y - 15} width={width + 6} height="30" rx="6" fill="transparent" />
                  </g>
                );
              })}
              {!intervalSegments.length ? <text x={PLOT_LEFT + 10} y={STABLE_Y + 4} fill="#94a3b8" fontSize="10">{humanize(windowStabilityStatus)} · no eligible adjacent interval in this selected period</text> : null}
              {intervalSegments.length ? <text x={PLOT_RIGHT} y="258" textAnchor="end" fill="#94a3b8" fontSize="9">Short elapsed intervals retain a minimum visibility marker; exact duration is shown on inspection.</text> : null}

              <line x1="0" y1="418" x2={SVG_WIDTH} y2="418" stroke="#334155" strokeWidth="1" />
              <text x="14" y="444" fill="#c4b5fd" fontSize="11" fontWeight="800" letterSpacing="1.2">CATEGORICAL TREND</text>
              <line x1={PLOT_LEFT} y1={TREND_Y} x2={PLOT_RIGHT} y2={TREND_Y} stroke="#27364a" strokeDasharray="3 6" />
              {windowComparisonReady ? (
                <g><rect x={Math.max(PLOT_LEFT, trendStart)} y={TREND_Y - 12} width={Math.max(6, Math.min(PLOT_RIGHT, trendEnd) - Math.max(PLOT_LEFT, trendStart))} height="24" rx="8" fill={trendColour} /><text x={(Math.max(PLOT_LEFT, trendStart) + Math.min(PLOT_RIGHT, Math.max(trendStart + 6, trendEnd))) / 2} y={TREND_Y + 4} textAnchor="middle" fill="white" fontSize="10" fontWeight="800">{trendLabel}</text></g>
              ) : <text x={PLOT_LEFT + 10} y={TREND_Y + 4} fill="#94a3b8" fontSize="10">{trendLabel}</text>}

              <line x1={PLOT_LEFT} y1={AXIS_Y} x2={PLOT_RIGHT} y2={AXIS_Y} stroke="#475569" />
              {ticks.map((tick, index) => <g key={`${tick.x}-${index}`}><line x1={tick.x} y1={AXIS_Y} x2={tick.x} y2={AXIS_Y + 5} stroke="#64748b"/><text x={tick.x} y={AXIS_Y + 18} textAnchor={index === 0 ? "start" : index === ticks.length - 1 ? "end" : "middle"} fill="#94a3b8" fontSize="9">{tick.label}</text></g>)}
            </svg>
          ) : (
            <div className="rounded-lg border border-dashed border-slate-700 px-4 py-12 text-center text-xs text-slate-300">
              {periodReady ? `No eligible institutional-state observations fall within ${periodLabel.toLowerCase()}. Choose a wider period or a different custom range.` : "Select a valid custom date range."}
            </div>
          )}

          <div className="mt-3 flex flex-wrap justify-between gap-2 px-1 text-[10px] text-slate-400">
            <span>{axisMode === "ELAPSED_TIME" ? "Elapsed-time mode: interval widths follow actual timestamp duration." : "Observation-spacing mode: intervals have equal spacing; elapsed durations are not represented."}</span>
            <span>{windowComparisonReady ? "Selected-period comparisons established" : "Selected-period comparison basis not established"}</span>
          </div>
        </div>

        {currentInspection ? (
          <div className="rounded-xl border border-cyan-800 bg-slate-950 p-4 text-white shadow-sm">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="text-[9px] font-bold uppercase tracking-[0.18em] text-cyan-300">{currentInspection.kind === "INTERVAL" ? `Stability interval · ${asText(currentInspection.record.interval_id, currentInspection.id)}` : currentInspection.record.is_current_snapshot === true || currentInspection.record.current_snapshot_merged === true ? "Current canonical snapshot · retained observation" : "Retained TI observation"}</div>
                <div className="mt-1 text-sm font-semibold">{currentInspection.kind === "INTERVAL" ? humanize(currentInspection.record.status) : humanize(currentInspection.record.state)}</div>
                <div className="mt-1 text-xs text-slate-300">{currentInspection.kind === "INTERVAL" ? `${dateLabelForWorkspace(currentInspection.record.from_timestamp, true)} → ${dateLabelForWorkspace(currentInspection.record.to_timestamp, true)}` : dateLabelForWorkspace(currentInspection.record.timestamp, true)}</div>
              </div>
              {pinned ? <button type="button" onClick={() => setPinned(null)} className="rounded-lg border border-slate-600 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800">Unpin</button> : null}
            </div>
            {currentInspection.kind === "INTERVAL" ? (
              <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <DetailField label="Previous state" value={currentInspection.record.from_state}/>
                <DetailField label="Resulting state" value={currentInspection.record.to_state}/>
                <DetailField label="Exact interval duration" value={durationLabel((parseTimestamp(currentInspection.record.to_timestamp) ?? 0) - (parseTimestamp(currentInspection.record.from_timestamp) ?? 0))}/>
                <DetailField label="Comparison basis" value={currentInspection.record.comparison_basis}/>
                <DetailField label="From observation" value={currentInspection.record.from_observation_id}/>
                <DetailField label="To observation" value={currentInspection.record.to_observation_id}/>
                <DetailField label="From event" value={currentInspection.record.from_event_id}/>
                <DetailField label="To event" value={currentInspection.record.to_event_id}/>
              </div>
            ) : (
              <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <DetailField label="Observation identity" value={currentInspection.record.observation_id}/>
                <DetailField label="Source event reference" value={currentInspection.record.event_id}/>
                <DetailField label="Canonical state ID" value={currentInspection.record.state_id}/>
                <DetailField label="Claim / version" value={`${asText(currentInspection.record.claim_id)} / ${asText(currentInspection.record.version_number)}`}/>
                <DetailField label="Methodology version" value={currentInspection.record.methodology_version}/>
                <DetailField label="Timestamp basis" value={humanize(currentInspection.record.timestamp_basis)}/>
                <DetailField label="Determination owner" value={currentInspection.record.owner}/>
                <DetailField label="Ledger recorded at" value={currentInspection.record.ledger_recorded_at ? dateLabelForWorkspace(currentInspection.record.ledger_recorded_at, true) : "Not supplied"}/>
              </div>
            )}
          </div>
        ) : (
          <div className="rounded-xl border border-slate-700 bg-slate-900 px-4 py-3 text-xs text-slate-300">Hover over an observation or stability bar to preview its canonical record. Click to pin its details; click the plot background to clear a pin.</div>
        )}

        {!connectionEstablished ? (
          <div className="rounded-xl border border-amber-700/60 bg-amber-950/30 p-3">
            <div className="text-xs font-semibold text-amber-200">Historical comparison eligibility is not established</div>
            <p className="mt-1 text-xs leading-5 text-amber-100/90">Individual eligible points remain inspectable, but stability interval bars and categorical trend are withheld until chronology, observation identity and methodology comparability are established.</p>
            {connectionReasons.length ? <ul className="mt-2 list-disc space-y-1 pl-5 text-[10px] text-amber-100/90">{connectionReasons.map((reason) => <li key={reason}>{humanize(reason)}</li>)}</ul> : null}
          </div>
        ) : null}

        {excludedStatePoints.length ? (
          <details className="rounded-xl border border-slate-700 bg-slate-900 p-3">
            <summary className="cursor-pointer text-xs font-semibold text-slate-100">Inspect observations not placed on the time axis ({unplacedCount})</summary>
            <div className="mt-3 space-y-2">
              {excludedStatePoints.map((record, index) => <div key={stableId(record, `unplaced-state-${index}`)} className="rounded-lg border border-slate-700 bg-slate-950 p-2 text-[10px] text-slate-300"><strong>{humanize(record.state)}</strong> · {asText(record.observation_id)} · {dateLabelForWorkspace(record.timestamp, true)}<div className="mt-1">{Array.isArray(record.time_axis_exclusion_reasons) ? record.time_axis_exclusion_reasons.map(humanize).join(" · ") : "Canonical time or state not established"}</div></div>)}
            </div>
          </details>
        ) : null}

        <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
          <SummaryCard label="State observed" value={currentStateLabel} detail={`${historyCount} observations in selected period`} accent="amber" />
          <SummaryCard label="State transitions" value={windowComparisonReady ? changedIntervalCount : "Not established"} detail={windowComparisonReady ? (changedIntervalCount === 0 ? "No categorical state change observed" : "State changes; direction not inferred") : "Selected-period transition basis"} accent="violet" />
          <SummaryCard label="Stability intervals" value={windowComparisonReady ? stableIntervalCount : "Not established"} detail={windowComparisonReady ? "Adjacent canonical comparisons classified Stable" : "No eligible interval population"} accent="green" />
          <SummaryCard label="Current snapshot" value={currentSnapshotIncluded ? (currentSnapshotMerged ? "Included · merged" : "Included · separate") : "Outside selected period / not supplied"} detail="Scoped to the selected date range, not the zoom viewport" />
        </div>

        <div className="text-[10px] leading-5 text-slate-400">Stability bars represent adjacent canonical observations, not continuous elapsed state. In elapsed-time mode, segment width follows actual timestamp duration; very short intervals receive a minimum visibility marker, while their exact duration remains available on inspection. Observation-spacing mode uses equal spacing and does not represent elapsed duration. State lanes are categorical, not a quality ranking. A categorical state change does not imply improvement or deterioration. No values are smoothed or interpolated.</div>
      </div>
    </section>
  );
}
