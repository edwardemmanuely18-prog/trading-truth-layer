"use client";

import React, { useMemo, useState } from "react";
import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";

type RecordValue = Record<string, unknown>;
type ObservationRef = {
  seriesId: string;
  point: RecordValue;
  pointIndex: number;
  value: number | null;
  time: number | null;
};
type SeriesPoints = {
  seriesId: string;
  connected: boolean;
  comparable: boolean;
  comparabilityStatus: string;
  points: ObservationRef[];
};
type ObservationSelection = {
  seriesId: string;
  point: RecordValue;
  plotBasis: "SOURCE_TIME" | "CLAIM_VERSION_INDEX";
};

const DAY_MS = 24 * 60 * 60 * 1000;

function text(value: unknown, fallback = "Not supplied"): string {
  if (typeof value === "string" && value.trim()) return value.trim();
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return fallback;
}
function number(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}
function record(value: unknown): RecordValue {
  return value && typeof value === "object" && !Array.isArray(value)
    ? value as RecordValue
    : {};
}
function recordRows(value: unknown): RecordValue[] {
  return Array.isArray(value)
    ? value.filter((item): item is RecordValue => Boolean(item && typeof item === "object" && !Array.isArray(item)))
    : [];
}
function parseTimestamp(value: unknown): number | null {
  if (typeof value !== "string" || !value.trim()) return null;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
}
function pointTimestamp(point: RecordValue): number | null {
  // Only source/period fields are eligible for the observation axis.
  // Producer and projection generated_at values are deliberately excluded.
  for (const key of ["timestamp", "observation_timestamp", "observed_at", "reported_at", "period_end", "period_start"]) {
    const parsed = parseTimestamp(point[key]);
    if (parsed !== null) return parsed;
  }
  return null;
}
function pointTimestampValue(point: RecordValue): string {
  for (const key of ["timestamp", "observation_timestamp", "observed_at", "reported_at", "period_end", "period_start"]) {
    if (typeof point[key] === "string" && String(point[key]).trim()) return String(point[key]);
  }
  return "";
}
function pointTimestampBasis(point: RecordValue): string {
  const explicit = text(point.timestamp_basis, "");
  if (explicit) return explicit;
  if (point.observed_at || point.observation_timestamp) return "SOURCE_OBSERVED_AT";
  if (point.reported_at) return "SOURCE_REPORTED_AT";
  if (point.period_end) return "SOURCE_PERIOD_END";
  if (point.period_start) return "SOURCE_PERIOD_START";
  return "NOT_SUPPLIED";
}
function displayValue(value: number): string {
  return Number.isInteger(value)
    ? value.toLocaleString()
    : value.toLocaleString(undefined, { maximumFractionDigits: 5 });
}
function humanize(value: unknown, fallback = "Not supplied"): string {
  return text(value, fallback)
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase()
    .replace(/\b\w/g, (char) => char.toUpperCase());
}
function formatObservedTime(value: unknown, presentation: ReturnType<typeof useTIWorkspacePresentation>): string {
  if (typeof value !== "string" || !value.trim()) return "Timestamp not supplied";
  return presentation.formatDateTime(value, {
    day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
    timeZoneName: "short",
  }, value);
}
function structuredValue(value: unknown): string {
  if (value === null || value === undefined) return "Not supplied";
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) return `${value.length} structured item${value.length === 1 ? "" : "s"}`;
  if (typeof value === "object") return `${Object.keys(value as RecordValue).length} structured field${Object.keys(value as RecordValue).length === 1 ? "" : "s"}`;
  return String(value);
}
function isIec(point: RecordValue): boolean {
  return text(point.owner, "").toUpperCase() === "IEC";
}
function ownerColor(owner: unknown, fallbackIndex = 0): string {
  const normalized = text(owner, "").toUpperCase();
  if (normalized === "IEC") return "#a78bfa";
  if (normalized === "TPS") return "#38bdf8";
  if (normalized === "DAS") return "#f59e0b";
  return fallbackIndex % 2 === 0 ? "#2dd4bf" : "#f472b6";
}
function isIecValueWithheld(point: RecordValue): boolean {
  return isIec(point) && !(point.value_disclosed === true && point.scope_eligible === true);
}
function pointValueLabel(point: RecordValue): string {
  if (isIecValueWithheld(point)) return "Value withheld / not scope eligible";
  if (point.value === null || point.value === undefined) return "Not supplied";
  if (typeof point.value === "number") return displayValue(point.value);
  if (typeof point.value === "string" || typeof point.value === "boolean") return String(point.value);
  return structuredValue(point.value);
}
function pointSelectionKey(selection: ObservationSelection): string {
  const point = selection.point;
  return [
    selection.seriesId,
    text(point.claim_id, "claim"),
    text(point.version_number, "version"),
    text(point.evidence_id, "evidence"),
    pointTimestampValue(point),
    text(point.label ?? point.key, "metric"),
  ].join("|");
}
function sourceDisplayLabel(point: RecordValue, index: number): string {
  return text(point.label ?? point.key ?? point.native_key, `Observation ${index + 1}`);
}
function eventLane(point: RecordValue): string {
  if (isIecValueWithheld(point)) return "Value withheld";
  const state = text(point.state ?? point.claim_disposition, "");
  if (state) return humanize(state);
  if (isIec(point)) return "Source reported";
  return "Observation";
}
function xForIndex(index: number, count: number, left: number, width: number): number {
  return count <= 1 ? left + width / 2 : left + 22 + (index / (count - 1)) * (width - 44);
}
type InspectHandlers = Pick<
  React.SVGProps<SVGCircleElement>,
  "onMouseEnter" | "onMouseLeave" | "onFocus" | "onBlur" | "onClick" | "onKeyDown"
>;

function callInspect(
  onHover: (selection: ObservationSelection) => void,
  onLeave: () => void,
  onPin: (selection: ObservationSelection) => void,
  selection: ObservationSelection,
): InspectHandlers {
  return {
    onMouseEnter: () => onHover(selection),
    // The monitor root owns pointer-leave cleanup. Keeping the selection while
    // the pointer moves from a marker into the inspection dock makes the dock
    // genuinely hover-inspectable rather than requiring an immediate click.
    onMouseLeave: () => undefined,
    onFocus: () => onHover(selection),
    onBlur: onLeave,
    onClick: (event: React.MouseEvent<SVGCircleElement>) => {
      event.stopPropagation();
      onPin(selection);
    },
    onKeyDown: (event: React.KeyboardEvent<SVGCircleElement>) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        event.stopPropagation();
        onPin(selection);
      }
    },
  };
}

function NumericTimeMonitor({
  series,
  onHover,
  onLeave,
  onPin,
  presentation,
}: {
  series: SeriesPoints[];
  onHover: (selection: ObservationSelection) => void;
  onLeave: () => void;
  onPin: (selection: ObservationSelection) => void;
  presentation: ReturnType<typeof useTIWorkspacePresentation>;
}) {
  const allPoints = series.flatMap((item) => item.points);
  if (!allPoints.length) return null;
  const values = allPoints.map((item) => item.value).filter((value): value is number => value !== null);
  if (!values.length) return null;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const rawRange = max - min;
  const valuePadding = rawRange > 0 ? rawRange * 0.1 : Math.max(Math.abs(max) * 0.08, 0.5);
  const domainMin = min - valuePadding;
  const domainMax = max + valuePadding;
  const domainRange = Math.max(domainMax - domainMin, 0.000001);
  const times = allPoints.map((item) => item.time).filter((value): value is number => value !== null).sort((a, b) => a - b);
  const minTime = times[0];
  const maxTime = times[times.length - 1];
  const rawTimeRange = maxTime - minTime;
  const timePadding = rawTimeRange > 0 ? Math.max(rawTimeRange * 0.05, 60 * 60 * 1000) : 12 * 60 * 60 * 1000;
  const visualMinTime = minTime - timePadding;
  const visualMaxTime = maxTime + timePadding;
  const visualTimeRange = Math.max(visualMaxTime - visualMinTime, 1);
  const width = 900;
  const height = 360;
  const left = 78;
  const right = 30;
  const top = 30;
  const bottom = 68;
  const plotWidth = width - left - right;
  const plotHeight = height - top - bottom;
  const xFor = (time: number) => left + ((time - visualMinTime) / visualTimeRange) * plotWidth;
  const yFor = (value: number) => top + 12 + ((domainMax - value) / domainRange) * (plotHeight - 24);
  const unit = text(allPoints[0]?.point.display_unit ?? allPoints[0]?.point.unit, "");
  const dateTicks = rawTimeRange === 0
    ? [minTime]
    : [0, 0.25, 0.5, 0.75, 1].map((ratio) => visualMinTime + ratio * visualTimeRange);
  const formatTickDate = (value: number) => presentation.formatAxisDate(value, {
    day: rawTimeRange <= 7 * DAY_MS ? "2-digit" : undefined,
    month: "short", year: "2-digit",
  });

  return (
    <section className="overflow-hidden rounded-2xl border border-slate-800 bg-[#020617] p-4 text-slate-100">
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-cyan-300">Numeric monitoring graph</div>
          <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-400">Source-observed and period-based numeric values are plotted on their actual source time axis. Lines connect only explicitly comparable canonical series; independent roots remain separate points. TPS, DAS and IEC retain distinct owner lanes.</p>
          <div className="mt-2 flex flex-wrap gap-3 text-[9px] font-semibold uppercase tracking-[0.08em] text-slate-400">
            {[...new Set(allPoints.map((item) => text(item.point.owner, "Unknown").toUpperCase()))].map((owner) => (
              <span key={owner} className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full" style={{ backgroundColor: ownerColor(owner) }} />{owner}</span>
            ))}
          </div>
        </div>
        <div className="text-right text-[10px] text-slate-500">
          <div>{allPoints.length} observation{allPoints.length === 1 ? "" : "s"}</div>
          <div>{unit || "Unit not supplied"}</div>
        </div>
      </div>
      <div className="overflow-x-auto">
        <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Timestamped numeric monitoring graph">
          <line x1={left} x2={width - right} y1={height - bottom} y2={height - bottom} stroke="#64748b" strokeWidth="1.2" />
          <line x1={left} x2={left} y1={top} y2={height - bottom} stroke="#64748b" strokeWidth="1.2" />
          {[0, 1 / 3, 2 / 3, 1].map((ratio) => {
            const value = domainMax - ratio * domainRange;
            const y = top + 12 + ratio * (plotHeight - 24);
            return <g key={`y:${ratio}`}>
              <line x1={left} x2={width - right} y1={y} y2={y} stroke="#1e293b" strokeDasharray="4 5" />
              <text x={left - 10} y={y + 4} fill="#94a3b8" fontSize="11" textAnchor="end">{displayValue(value)}</text>
            </g>;
          })}
          {dateTicks.map((time, index) => {
            const x = xFor(time);
            return <g key={`x:${index}`}>
              <line x1={x} x2={x} y1={height - bottom} y2={height - bottom + 5} stroke="#64748b" />
              <text x={x} y={height - bottom + 22} fill="#94a3b8" fontSize="10" textAnchor="middle">{formatTickDate(time)}</text>
            </g>;
          })}
          <text x={width - right} y={height - 10} fill="#64748b" fontSize="10" textAnchor="end">Workspace timezone · {presentation.timezone}</text>
          <text x={12} y={18} fill="#64748b" fontSize="10">{unit || "Value"}</text>
          {series.map((seriesItem, seriesIndex) => {
            const plotted = seriesItem.points.map((item) => ({ ...item, x: xFor(item.time as number), y: yFor(item.value as number) }));
            const linePoints = plotted.map(({ x, y }) => `${x},${y}`).join(" ");
            const stroke = ownerColor(seriesItem.points[0]?.point.owner, seriesIndex);
            const mayConnect = seriesItem.points.length > 1 && seriesItem.connected && seriesItem.comparable;
            return <g key={`${seriesItem.seriesId}:${seriesIndex}`}>
              {mayConnect ? <polyline points={linePoints} fill="none" stroke={stroke} strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" /> : null}
              {plotted.map((point, pointIndex) => {
                const selection: ObservationSelection = { seriesId: seriesItem.seriesId, point: point.point, plotBasis: "SOURCE_TIME" };
                return <g key={`${seriesItem.seriesId}:${point.pointIndex}:${pointIndex}`}>
                  <circle cx={point.x} cy={point.y} r="15" fill="transparent" className="cursor-pointer" {...callInspect(onHover, onLeave, onPin, selection)} role="button" tabIndex={0} aria-label={`${seriesItem.seriesId}, ${displayValue(point.value as number)} ${unit}, ${formatObservedTime(point.point.timestamp, presentation)}`} />
                  <circle cx={point.x} cy={point.y} r="6.5" fill={stroke} stroke="#020617" strokeWidth="2.5" pointerEvents="none" />
                </g>;
              })}
            </g>;
          })}
        </svg>
      </div>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[10px] text-slate-500">
        <span>Min {displayValue(min)} · Max {displayValue(max)} · {series.length} canonical series</span>
        {allPoints.length === 1 ? <span className="rounded-lg border border-cyan-900/70 bg-cyan-950/20 px-3 py-1.5 font-medium text-cyan-100">Single observation — trend not established</span> : null}
      </div>
    </section>
  );
}

function RecordIndexedNumericMonitor({
  points,
  onHover,
  onLeave,
  onPin,
}: {
  points: ObservationRef[];
  onHover: (selection: ObservationSelection) => void;
  onLeave: () => void;
  onPin: (selection: ObservationSelection) => void;
}) {
  if (!points.length) return null;
  const values = points.map((item) => item.value).filter((value): value is number => value !== null);
  if (!values.length) return null;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const rawRange = max - min;
  const padding = rawRange > 0 ? rawRange * 0.1 : Math.max(Math.abs(max) * 0.08, 0.5);
  const lower = min - padding;
  const upper = max + padding;
  const span = Math.max(upper - lower, 0.000001);
  const width = 900;
  const height = 300;
  const left = 76;
  const right = 30;
  const top = 28;
  const bottom = 76;
  const plotWidth = width - left - right;
  const plotHeight = height - top - bottom;
  const yFor = (value: number) => top + 12 + ((upper - value) / span) * (plotHeight - 24);
  const unit = text(points[0]?.point.display_unit ?? points[0]?.point.unit, "");
  const labelStride = Math.max(1, Math.ceil(points.length / 10));

  return (
    <section className="overflow-hidden rounded-2xl border border-slate-800 bg-[#020617] p-4 text-slate-100">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-cyan-300">Undated numeric monitoring graph</div>
          <p className="mt-1 text-xs leading-5 text-slate-400">These source values have no governed observation/period timestamp. The horizontal axis identifies claim/version records for inspection only; it is not a time axis. Points are not connected.</p>
          <div className="mt-2 flex flex-wrap gap-3 text-[9px] font-semibold uppercase tracking-[0.08em] text-slate-400">
            {[...new Set(points.map((item) => text(item.point.owner, "Unknown").toUpperCase()))].map((owner) => (
              <span key={owner} className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full" style={{ backgroundColor: ownerColor(owner) }} />{owner}</span>
            ))}
          </div>
        </div>
        <div className="text-right text-[10px] text-slate-500">{points.length} record point{points.length === 1 ? "" : "s"} · {unit || "Unit not supplied"}</div>
      </div>
      <div className="mt-3 overflow-x-auto">
        <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Undated numeric observations indexed by claim and version">
          <line x1={left} x2={width - right} y1={height - bottom} y2={height - bottom} stroke="#64748b" strokeWidth="1.2" />
          <line x1={left} x2={left} y1={top} y2={height - bottom} stroke="#64748b" strokeWidth="1.2" />
          {[0, 1 / 3, 2 / 3, 1].map((ratio) => {
            const value = upper - ratio * span;
            const y = top + 12 + ratio * (plotHeight - 24);
            return <g key={ratio}>
              <line x1={left} x2={width - right} y1={y} y2={y} stroke="#1e293b" strokeDasharray="4 5" />
              <text x={left - 10} y={y + 4} fill="#94a3b8" fontSize="11" textAnchor="end">{displayValue(value)}</text>
            </g>;
          })}
          {points.map((item, index) => {
            if (item.value === null) return null;
            const x = xForIndex(index, points.length, left, plotWidth);
            const y = yFor(item.value);
            const selection: ObservationSelection = { seriesId: item.seriesId, point: item.point, plotBasis: "CLAIM_VERSION_INDEX" };
            return <g key={`${item.seriesId}:${item.pointIndex}:${index}`}>
              <circle cx={x} cy={y} r="15" fill="transparent" className="cursor-pointer" {...callInspect(onHover, onLeave, onPin, selection)} role="button" tabIndex={0} aria-label={`Claim ${text(item.point.claim_id)}, version ${text(item.point.version_number)}, value ${displayValue(item.value)}`} />
              <circle cx={x} cy={y} r="6.5" fill={ownerColor(item.point.owner, index)} stroke="#020617" strokeWidth="2.5" pointerEvents="none" />
              {index % labelStride === 0 || index === points.length - 1 ? <>
                <text x={x} y={height - bottom + 18} fill="#cbd5e1" fontSize="10" textAnchor="middle">{`C${text(item.point.claim_id, "?")}`}</text>
                <text x={x} y={height - bottom + 32} fill="#64748b" fontSize="9" textAnchor="middle">{`V${text(item.point.version_number, "?")}`}</text>
              </> : null}
            </g>;
          })}
          <text x={width - right} y={height - 8} fill="#64748b" fontSize="10" textAnchor="end">Claim/version record index · not chronological</text>
          <text x={12} y={18} fill="#64748b" fontSize="10">{unit || "Value"}</text>
        </svg>
      </div>
      {points.length === 1 ? <div className="mt-2 rounded-lg border border-cyan-900/70 bg-cyan-950/20 px-3 py-2 text-xs font-medium text-cyan-100">Single observation — trend not established. The value is monitored as a retained claim/version record; no date is inferred.</div> : null}
    </section>
  );
}

function EventMonitoringTrack({
  title,
  description,
  points,
  basis,
  onHover,
  onLeave,
  onPin,
  presentation,
}: {
  title: string;
  description: string;
  points: ObservationRef[];
  basis: "SOURCE_TIME" | "CLAIM_VERSION_INDEX";
  onHover: (selection: ObservationSelection) => void;
  onLeave: () => void;
  onPin: (selection: ObservationSelection) => void;
  presentation: ReturnType<typeof useTIWorkspacePresentation>;
}) {
  if (!points.length) return null;
  const lanes = [...new Set(points.map((item) => eventLane(item.point)))];
  const laneIndex = new Map(lanes.map((lane, index) => [lane, index]));
  const width = 900;
  const left = 150;
  const right = 30;
  const top = 26;
  const rowHeight = 38;
  const bottom = 58;
  const height = Math.max(132, top + lanes.length * rowHeight + bottom);
  const plotWidth = width - left - right;
  const labelStride = Math.max(1, Math.ceil(points.length / 10));
  const times = basis === "SOURCE_TIME"
    ? points.map((item) => item.time).filter((value): value is number => value !== null).sort((a, b) => a - b)
    : [];
  const minTime = times[0] ?? 0;
  const maxTime = times[times.length - 1] ?? minTime;
  const rawTimeRange = maxTime - minTime;
  const padding = rawTimeRange > 0 ? Math.max(rawTimeRange * 0.05, 60 * 60 * 1000) : 12 * 60 * 60 * 1000;
  const visualMin = minTime - padding;
  const visualMax = maxTime + padding;
  const span = Math.max(visualMax - visualMin, 1);
  const xForTime = (value: number) => left + ((value - visualMin) / span) * plotWidth;
  const ticks = basis === "SOURCE_TIME"
    ? rawTimeRange === 0 ? [minTime] : [0, 0.25, 0.5, 0.75, 1].map((ratio) => visualMin + ratio * span)
    : [];
  const formatTick = (value: number) => presentation.formatAxisDate(value, {
    day: rawTimeRange <= 7 * DAY_MS ? "2-digit" : undefined,
    month: "short", year: "2-digit",
  });

  return (
    <section className="overflow-hidden rounded-2xl border border-slate-800 bg-[#020617] p-4 text-slate-100">
      <div>
        <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-cyan-300">{title}</div>
        <p className="mt-1 text-xs leading-5 text-slate-400">{description}</p>
        <div className="mt-2 flex flex-wrap gap-3 text-[9px] font-semibold uppercase tracking-[0.08em] text-slate-400">
          {[...new Set(points.map((item) => text(item.point.owner, "Unknown").toUpperCase()))].map((owner) => (
            <span key={owner} className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full" style={{ backgroundColor: ownerColor(owner) }} />{owner}</span>
          ))}
        </div>
      </div>
      <div className="mt-3 overflow-x-auto">
        <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={title}>
          {lanes.map((lane, index) => {
            const y = top + index * rowHeight + rowHeight / 2;
            return <g key={lane}>
              <text x={left - 12} y={y + 4} fill="#94a3b8" fontSize="10" textAnchor="end">{lane.length > 21 ? `${lane.slice(0, 18)}…` : lane}</text>
              <line x1={left} x2={width - right} y1={y} y2={y} stroke="#1e293b" strokeDasharray="3 5" />
            </g>;
          })}
          {basis === "SOURCE_TIME" ? (
            <>
              <line x1={left} x2={width - right} y1={height - bottom} y2={height - bottom} stroke="#64748b" strokeWidth="1.2" />
              {ticks.map((time, index) => {
                const x = xForTime(time);
                return <g key={`tick:${index}`}>
                  <line x1={x} x2={x} y1={height - bottom} y2={height - bottom + 5} stroke="#64748b" />
                  <text x={x} y={height - bottom + 20} fill="#94a3b8" fontSize="10" textAnchor="middle">{formatTick(time)}</text>
                </g>;
              })}
              <text x={width - right} y={height - 8} fill="#64748b" fontSize="10" textAnchor="end">Source / period timestamp · Workspace timezone ({presentation.timezone})</text>
            </>
          ) : (
            <>
              <line x1={left} x2={width - right} y1={height - bottom} y2={height - bottom} stroke="#64748b" strokeWidth="1.2" />
              {points.map((item, index) => {
                const x = xForIndex(index, points.length, left, plotWidth);
                return <g key={`idx:${index}`}>
                  {index % labelStride === 0 || index === points.length - 1 ? <>
                    <text x={x} y={height - bottom + 18} fill="#cbd5e1" fontSize="9" textAnchor="middle">{`C${text(item.point.claim_id, "?")}`}</text>
                    <text x={x} y={height - bottom + 30} fill="#64748b" fontSize="8" textAnchor="middle">{`V${text(item.point.version_number, "?")}`}</text>
                  </> : null}
                </g>;
              })}
              <text x={width - right} y={height - 8} fill="#64748b" fontSize="10" textAnchor="end">Claim/version record index · not chronological</text>
            </>
          )}
          {points.map((item, index) => {
            const lane = laneIndex.get(eventLane(item.point)) ?? 0;
            const y = top + lane * rowHeight + rowHeight / 2;
            const x = basis === "SOURCE_TIME"
              ? xForTime(item.time ?? minTime)
              : xForIndex(index, points.length, left, plotWidth);
            const selection: ObservationSelection = { seriesId: item.seriesId, point: item.point, plotBasis: basis };
            const color = isIec(item.point) ? "#a78bfa" : "#2dd4bf";
            return <g key={`${item.seriesId}:${item.pointIndex}:${index}`}>
              <circle cx={x} cy={y} r="15" fill="transparent" className="cursor-pointer" {...callInspect(onHover, onLeave, onPin, selection)} role="button" tabIndex={0} aria-label={`${sourceDisplayLabel(item.point, index)}, claim ${text(item.point.claim_id)}, version ${text(item.point.version_number)}`} />
              <circle cx={x} cy={y} r="6.5" fill={color} stroke="#020617" strokeWidth="2.5" pointerEvents="none" />
            </g>;
          })}
        </svg>
      </div>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[10px] text-slate-500">
        <span>{points.length} non-numeric / withheld record{points.length === 1 ? "" : "s"}</span>
        <span>{basis === "SOURCE_TIME" ? "Source timestamp basis retained" : "Record index is not a time axis"}</span>
      </div>
      {points.length === 1 ? <div className="mt-2 rounded-lg border border-cyan-900/70 bg-cyan-950/20 px-3 py-2 text-xs font-medium text-cyan-100">Single observation — state / record inspection only; no numeric trend is inferred.</div> : null}
    </section>
  );
}

function ObservationInspectionDock({
  selection,
  pinned,
  onClear,
  hasObservations,
  presentation,
}: {
  selection: ObservationSelection | null;
  pinned: boolean;
  onClear: () => void;
  hasObservations: boolean;
  presentation: ReturnType<typeof useTIWorkspacePresentation>;
}) {
  if (!hasObservations) return null;
  const point = selection?.point;
  const owner = text(point?.owner, "Unknown owner").toUpperCase();
  const disclosed = !isIec(point ?? {}) || (point?.value_disclosed === true && point?.scope_eligible === true);
  const value = point ? pointValueLabel(point) : "No observation selected";
  const fields: Array<[string, string]> = point ? [
    ["Metric / source label", sourceDisplayLabel(point, 0)],
    ["Value", value],
    ["Owner", humanize(point.owner, "Unknown owner")],
    ["State", humanize(point.state)],
    ["Claim/version", `${text(point.claim_id)} · Version ${text(point.version_number)}`],
    ["Lineage", humanize(point.lineage_class, "Independent claim series")],
    ["Source observation time", formatObservedTime(pointTimestampValue(point), presentation)],
    ["Observation timestamp basis", humanize(pointTimestampBasis(point))],
    ["Claim-record time", formatObservedTime(point.record_timestamp, presentation)],
    ["Claim-record timestamp basis", humanize(point.record_timestamp_basis)],
    ["Producer generated at", formatObservedTime(point.producer_generated_at ?? point.generated_at, presentation)],
    ["Snapshot generated at", formatObservedTime(point.snapshot_generated_at, presentation)],
    ["Period", `${formatObservedTime(point.period_start, presentation)} → ${formatObservedTime(point.period_end, presentation)}`],
    ["Unit", humanize(point.display_unit ?? point.unit, "Not supplied")],
  ] : [];
  const iecFields: Array<[string, string]> = point && owner === "IEC" ? [
    ["Source system", text(point.source_system_id)],
    ["Evidence ID", text(point.evidence_id)],
    ["Source schema", text(point.source_schema_version)],
    ["Metric definition / native key", `${text(point.metric_definition_id)} · ${text(point.native_key ?? point.source_metric_key)}`],
    ["Mapping", humanize(point.mapping_status)],
    ["Scope / disposition", `${humanize(point.scope_status)} · ${humanize(point.claim_disposition)}`],
    ["Disclosure", disclosed ? "Disclosed and scope eligible" : "Value withheld / not scope eligible"],
    ["Independent verification", "Not established by IEC source reporting"],
  ] : [];

  return (
    <section className="overflow-hidden rounded-2xl border border-cyan-900/60 bg-[#020617] p-4 text-slate-100" onClick={(event) => event.stopPropagation()}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-cyan-300">Observation inspection</div>
          <p className="mt-1 text-xs leading-5 text-slate-400">Hover or focus a monitoring marker to inspect it. Click a marker to pin its details here. The canonical observation register below remains the complete record population.</p>
        </div>
        {selection ? <div className="flex items-center gap-2">
          <span className={`rounded-full border px-2.5 py-1 text-[9px] font-semibold uppercase ${pinned ? "border-cyan-700 bg-cyan-950/50 text-cyan-200" : "border-slate-700 bg-slate-900 text-slate-300"}`}>{pinned ? "Pinned" : "Hovering"}</span>
          {pinned ? <button type="button" onClick={onClear} className="rounded-lg border border-slate-700 px-2.5 py-1 text-[9px] font-semibold uppercase text-slate-300 hover:bg-slate-800">Release</button> : null}
        </div> : null}
      </div>
      {selection && point ? (
        <>
          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-white/10 pt-3">
            <div className="text-sm font-semibold text-white">{selection.seriesId}</div>
            {owner === "IEC" ? <span className="rounded-full border border-violet-800 bg-violet-950/40 px-2 py-1 text-[9px] font-semibold text-violet-200">IEC source report</span> : null}
            <span className="rounded-full border border-slate-700 bg-slate-900 px-2 py-1 text-[9px] font-semibold text-slate-300">{selection.plotBasis === "SOURCE_TIME" ? "Source time axis" : "Claim/version record index"}</span>
          </div>
          <div className="mt-3 grid gap-x-5 gap-y-2 text-[10px] leading-4 sm:grid-cols-2 lg:grid-cols-4">
            {[...fields, ...iecFields].map(([label, fieldValue]) => <div key={label} className="min-w-0">
              <div className="text-slate-500">{label}</div>
              <div className="mt-0.5 break-words font-semibold text-slate-100">{fieldValue}</div>
            </div>)}
            {point.methodology || point.methodology_version ? <div className="sm:col-span-2 lg:col-span-4"><div className="text-slate-500">Methodology</div><div className="mt-0.5 break-words font-semibold text-slate-100">{text(point.methodology ?? point.methodology_version)}</div></div> : null}
            {point.comparability_status ? <div className="sm:col-span-2 lg:col-span-4"><div className="text-slate-500">Comparability</div><div className="mt-0.5 font-semibold text-slate-100">{humanize(point.comparability_status)}</div></div> : null}
          </div>
          {point.value && typeof point.value === "object" && disclosed ? <details className="mt-3 rounded-xl border border-white/10 bg-white/[0.03] p-3">
            <summary className="cursor-pointer text-[10px] font-semibold text-cyan-200">Inspect structured source value</summary>
            <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words text-[10px] leading-4 text-slate-300">{JSON.stringify(point.value, null, 2)}</pre>
          </details> : null}
        </>
      ) : (
        <div className="mt-3 rounded-xl border border-dashed border-slate-700 bg-white/[0.02] px-4 py-5 text-center text-xs text-slate-400">No marker is selected. Move the pointer over a point, or use Tab and Enter to inspect one. No observation details are duplicated here until selected.</div>
      )}
    </section>
  );
}

export default function TrustIntelligenceAnalyticalTimeline({ history }: { history: RecordValue }) {
  const presentation = useTIWorkspacePresentation();
  const [hoveredObservation, setHoveredObservation] = useState<ObservationSelection | null>(null);
  const [pinnedObservation, setPinnedObservation] = useState<ObservationSelection | null>(null);
  const rawSeries = useMemo(() => recordRows(history.series), [history.series]);
  const series = useMemo(() => rawSeries.map((seriesItem, seriesIndex) => {
    const seriesId = humanize(seriesItem.series_id, `Series ${seriesIndex + 1}`);
    const points = recordRows(seriesItem.points).map((point, pointIndex): ObservationRef => ({
      seriesId,
      point,
      pointIndex,
      value: number(point.value),
      time: pointTimestamp(point),
    }));
    const numericTimePoints = points.filter((item) => item.value !== null && item.time !== null)
      .sort((a, b) => (a.time as number) - (b.time as number) || a.pointIndex - b.pointIndex);
    return {
      seriesId,
      connected: seriesItem.connected === true,
      comparable: seriesItem.comparable === true,
      comparabilityStatus: text(seriesItem.comparability_status, "COMPARABILITY_NOT_ESTABLISHED"),
      points: numericTimePoints,
    } satisfies SeriesPoints;
  }).filter((item) => item.points.length > 0), [rawSeries]);

  const allRefs = useMemo(() => rawSeries.flatMap((seriesItem, seriesIndex) => {
    const seriesId = humanize(seriesItem.series_id, `Series ${seriesIndex + 1}`);
    return recordRows(seriesItem.points).map((point, pointIndex): ObservationRef => ({
      seriesId,
      point,
      pointIndex,
      value: number(point.value),
      time: pointTimestamp(point),
    }));
  }), [rawSeries]);
  const undatedNumericPoints = allRefs.filter((item) => item.value !== null && item.time === null);
  const timestampedEventPoints = allRefs.filter((item) => item.value === null && item.time !== null)
    .sort((a, b) => (a.time as number) - (b.time as number) || a.pointIndex - b.pointIndex);
  const undatedEventPoints = allRefs.filter((item) => item.value === null && item.time === null);
  const hasObservations = allRefs.length > 0;
  const activeObservation = pinnedObservation ?? hoveredObservation;

  const onHover = (selection: ObservationSelection) => setHoveredObservation(selection);
  const onLeave = () => { if (!pinnedObservation) setHoveredObservation(null); };
  const onPin = (selection: ObservationSelection) => {
    setPinnedObservation(selection);
    setHoveredObservation(selection);
  };
  const releasePinnedObservation = () => {
    setPinnedObservation(null);
    setHoveredObservation(null);
  };

  if (!hasObservations) {
    return <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50 p-5 text-sm text-slate-600">No canonical observation points are available for this metric.</div>;
  }

  return (
    <div
      className="space-y-4"
      onClick={releasePinnedObservation}
      onMouseLeave={() => { if (!pinnedObservation) setHoveredObservation(null); }}
    >
      {series.length ? <NumericTimeMonitor series={series} onHover={onHover} onLeave={onLeave} onPin={onPin} presentation={presentation} /> : null}
      {undatedNumericPoints.length ? <RecordIndexedNumericMonitor points={undatedNumericPoints} onHover={onHover} onLeave={onLeave} onPin={onPin} /> : null}
      {timestampedEventPoints.length ? <EventMonitoringTrack
        title="Timestamped categorical / structured monitoring"
        description="These records have source or period timestamps but do not supply a numeric value for this metric. Markers preserve their discrete state/value type; no numeric trend or interpolation is inferred."
        points={timestampedEventPoints}
        basis="SOURCE_TIME"
        onHover={onHover}
        onLeave={onLeave}
        onPin={onPin}
        presentation={presentation}
      /> : null}
      {undatedEventPoints.length ? <EventMonitoringTrack
        title="Undated categorical / structured monitoring"
        description="These observations have no source/period timestamp or disclosed numeric value. The horizontal axis identifies claim/version records only; it is not a chronological axis. Withheld IEC records remain visible as source events without exposing their values."
        points={undatedEventPoints}
        basis="CLAIM_VERSION_INDEX"
        onHover={onHover}
        onLeave={onLeave}
        onPin={onPin}
        presentation={presentation}
      /> : null}
      <ObservationInspectionDock
        selection={activeObservation}
        pinned={Boolean(pinnedObservation)}
        onClear={releasePinnedObservation}
        hasObservations={hasObservations}
        presentation={presentation}
      />
    </div>
  );
}
