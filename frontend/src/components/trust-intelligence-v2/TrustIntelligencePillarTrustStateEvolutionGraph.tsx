"use client";
import { useMemo, useState } from "react";
import { asRecord, recordArray, stringValue, titleCase } from "./TrustIntelligenceUtils";
type UnknownRecord = Record<string, unknown>;
type Point = {
  timestamp: string;
  state: string;
  pillar: string;
  pillar_label: string;
  series_id?: string | number | null;
  claim_id?: string | number | null;
  version_number?: string | number | null;
  claim_name?: string | null;
  current?: boolean;
  historical?: boolean;
  connected?: boolean;
  lineage_class?: string;
};
type Series = {
  pillar: string;
  label: string;
  points: Point[];
};
const PILLAR_LANES = [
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
  "TRUSTED",
  "ESTABLISHED",
  "DEVELOPING",
  "LIMITED",
  "INSUFFICIENT",
  "UNAVAILABLE",
  "NOT_ESTABLISHED",
] as const;
const STATE_BAR_HEIGHTS: Record<string, number> = {
  TRUSTED: 56,
  ESTABLISHED: 48,
  DEVELOPING: 40,
  LIMITED: 32,
  INSUFFICIENT: 24,
  UNAVAILABLE: 16,
  NOT_AVAILABLE: 16,
  NOT_ESTABLISHED: 10,
  UNKNOWN: 8,
};
const STATE_COLORS: Record<string, string> = {
  TRUSTED: "#10b981",
  ESTABLISHED: "#14b8a6",
  DEVELOPING: "#f59e0b",
  LIMITED: "#f97316",
  INSUFFICIENT: "#ef4444",
  UNAVAILABLE: "#64748b",
  NOT_AVAILABLE: "#64748b",
  NOT_ESTABLISHED: "#fb7185",
  UNKNOWN: "#94a3b8",
};
function stateColor(value: string): string {
  return STATE_COLORS[value.trim().toUpperCase()] ?? STATE_COLORS.UNKNOWN;
}
function parseTimestamp(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) {
    return value < 10_000_000_000 ? value * 1000 : value;
  }
  if (typeof value !== "string" || !value.trim()) return null;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? null : parsed.getTime();
}
function formatDate(value: number): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Nairobi",
    day: "2-digit",
    month: "short",
    year: "numeric",
  }).format(new Date(value));
}
function formatDateTime(value: number): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Nairobi",
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}
function humanState(value: string): string {
  return titleCase(value, "Not established");
}
function normalizeSeries(graph: UnknownRecord): Series[] {
  const raw = recordArray(graph.series, ["series"]);
  return raw.flatMap((entry) => {
    const record = asRecord(entry);
    const pillar = String(record.pillar ?? "").trim().toUpperCase();
    if (!pillar) return [];
    const points = recordArray(record.points, ["points"]).flatMap((candidate) => {
      const item = asRecord(candidate);
      const timestamp = stringValue(item.timestamp, "");
      const state = stringValue(item.state, "UNKNOWN").trim().toUpperCase();
      if (!timestamp || !state) return [];
      return [{
        timestamp,
        state,
        pillar,
        pillar_label: stringValue(item.pillar_label, titleCase(pillar)),
        series_id: item.series_id as string | number | null | undefined,
        claim_id: item.claim_id as string | number | null | undefined,
        version_number: item.version_number as string | number | null | undefined,
        claim_name: stringValue(item.claim_name, "") || null,
        current: item.current === true,
        historical: item.historical === true,
        connected: item.connected === true,
        lineage_class: stringValue(item.lineage_class, "INDEPENDENT_CLAIM_SERIES"),
      } satisfies Point];
    });
    points.sort((a, b) => (parseTimestamp(a.timestamp) ?? 0) - (parseTimestamp(b.timestamp) ?? 0));
    return [{
      pillar,
      label: stringValue(record.label, titleCase(pillar)),
      points,
    } satisfies Series];
  });
}
export default function TrustIntelligencePillarTrustStateEvolutionGraph({
  graph,
}: {
  graph: unknown;
}) {
  const normalized = asRecord(graph);
  const series = useMemo(() => normalizeSeries(normalized), [normalized]);
  const [hovered, setHovered] = useState<{ point: Point; x: number; y: number } | null>(null);
  const byPillar = useMemo(() => {
    const map = new Map<string, Series>();
    for (const item of series) map.set(item.pillar, item);
    return map;
  }, [series]);
  const allPoints = series.flatMap((item) => item.points).map((point) => ({
    point,
    time: parseTimestamp(point.timestamp),
  })).filter((item) => item.time !== null) as Array<{ point: Point; time: number }>;
  if (allPoints.length < 1) return null;
  const minTime = Math.min(...allPoints.map((item) => item.time));
  const maxTime = Math.max(...allPoints.map((item) => item.time));
  const span = Math.max(1, maxTime - minTime);
  const width = 1320;
  const left = 180;
  const right = 125;
  const top = 48;
  const laneHeight = 78;
  const bottom = 48;
  const height = top + laneHeight * PILLAR_LANES.length + bottom;
  const plotWidth = width - left - right;
  const baselineOffset = 12;
  const baselineY = (laneY: number) => laneY + laneHeight - baselineOffset;
  const xFor = (time: number) => left + ((time - minTime) / span) * plotWidth;
  const lanes = PILLAR_LANES.map((pillar, index) => ({
    pillar,
    index,
    y: top + index * laneHeight,
  }));
  const ticks = Array.from({ length: 6 }, (_, index) => minTime + (span * index) / 5);
  const pointLayout = (point: Point, laneY: number) => {
    const x = xFor(parseTimestamp(point.timestamp) ?? minTime);
    const height = STATE_BAR_HEIGHTS[point.state] ?? STATE_BAR_HEIGHTS.UNKNOWN;
    const baseline = baselineY(laneY);
    const barY = baseline - height;
    return { x, height, baseline, barY, top: barY };
  };
  const currentState = (pillar: string): string | null => {
    const points = byPillar.get(pillar)?.points ?? [];
    const current = points.find((item) => item.current) ?? [...points].reverse()[0];
    return current?.state ?? null;
  };
  const stateCounts = STATE_ORDER.reduce<Record<string, number>>((acc, state) => {
    acc[state] = allPoints.filter(({ point }) => point.state === state).length;
    return acc;
  }, {});
  return (
    <section className="overflow-hidden rounded-[1.25rem] border border-slate-800 bg-slate-950 shadow-[0_24px_70px_-34px_rgba(15,23,42,0.8)]">
      <div className="border-b border-slate-800 px-5 py-5 sm:px-6">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div className="max-w-4xl">
            <div className="flex flex-wrap items-center gap-2">
              <div className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-500">Institutional monitoring graph</div>
              <span className="rounded-full border border-cyan-400/20 bg-cyan-400/10 px-2 py-0.5 text-[8px] font-semibold uppercase tracking-[0.14em] text-cyan-300">State-zone timeline</span>
            </div>
            <h2 className="mt-1.5 text-base font-semibold tracking-tight text-white">Pillar trust-state evolution</h2>
            <p className="mt-1.5 text-xs leading-5 text-slate-400">
              Vertical bars mark canonical observations on a categorical state scale. Time runs horizontally; state runs vertically. Only explicit version-linked claims receive progression connectors.
            </p>
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
            {[
              { label: "Pillars", value: String(PILLAR_LANES.length) },
              { label: "Observations", value: String(allPoints.length) },
              { label: "Window", value: maxTime === minTime ? "Single day" : `${formatDate(minTime)} → ${formatDate(maxTime)}` },
            ].map((item) => (
              <div key={item.label} className="min-w-[92px] rounded-xl border border-slate-800 bg-white/[0.03] px-3 py-2.5">
                <div className="text-[8px] font-semibold uppercase tracking-[0.14em] text-slate-500">{item.label}</div>
                <div className="mt-1 text-sm font-semibold text-slate-100">{item.value}</div>
              </div>
            ))}
          </div>
        </div>
        <div className="mt-5 grid gap-2 md:grid-cols-3">
          <div className="rounded-xl border border-slate-800 bg-white/[0.025] px-3.5 py-3">
            <div className="text-[8px] font-semibold uppercase tracking-[0.16em] text-slate-500">Observation bar</div>
            <div className="mt-1.5 flex items-center gap-2 text-[10px] text-slate-300">
              <span className="inline-block h-5 w-2.5 rounded-sm bg-orange-500" />
              One canonical claim/version observation at its recorded time and governed state.
            </div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-white/[0.025] px-3.5 py-3">
            <div className="text-[8px] font-semibold uppercase tracking-[0.16em] text-slate-500">Version-linked progression</div>
            <div className="mt-1.5 flex items-center gap-2 text-[10px] text-slate-300">
              <span className="inline-block w-8 border-t-2 border-dashed border-cyan-400" />
              Only explicit canonical version continuity is connected.
            </div>
          </div>
          <div className="rounded-xl border border-slate-800 bg-white/[0.025] px-3.5 py-3">
            <div className="text-[8px] font-semibold uppercase tracking-[0.16em] text-slate-500">Current observation</div>
            <div className="mt-1.5 flex items-center gap-2 text-[10px] text-slate-300">
              <span className="inline-block h-3.5 w-3.5 rounded-full border-2 border-white bg-orange-500" />
              Latest/current canonical observation for that claim series.
            </div>
          </div>
        </div>
      </div>
      <div className="border-b border-slate-800 px-5 py-4 sm:px-6">
        <div className="text-[8px] font-semibold uppercase tracking-[0.16em] text-slate-500">Workspace state distribution</div>
        <div className="mt-2 flex h-2 overflow-hidden rounded-full border border-slate-800 bg-slate-900">
          {STATE_ORDER.filter((state) => stateCounts[state] > 0).map((state) => (
            <div
              key={state}
              style={{ backgroundColor: stateColor(state), flexGrow: stateCounts[state] }}
              title={`${humanState(state)}: ${stateCounts[state]} observations`}
            />
          ))}
        </div>
        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1.5 text-[9px] text-slate-400">
          {STATE_ORDER.filter((state) => stateCounts[state] > 0).map((state) => (
            <span key={state} className="inline-flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full" style={{ backgroundColor: stateColor(state) }} />
              {humanState(state)} {stateCounts[state]}
            </span>
          ))}
        </div>
      </div>
      <div className="border-b border-slate-800 px-5 py-3.5 sm:px-6">
        <div className="flex flex-wrap items-end gap-x-5 gap-y-3">
          <div className="mr-1 text-[8px] font-semibold uppercase tracking-[0.16em] text-slate-500">State height</div>
          {STATE_ORDER.map((state) => {
            const height = Math.max(7, Math.round((STATE_BAR_HEIGHTS[state] ?? STATE_BAR_HEIGHTS.UNKNOWN) * 0.48));
            return (
              <div key={`height-legend-${state}`} className="flex items-end gap-2 text-[9px] text-slate-400">
                <span
                  className="inline-block w-2 rounded-sm"
                  style={{ height, backgroundColor: stateColor(state) }}
                  aria-hidden="true"
                />
                <span>{humanState(state)}</span>
              </div>
            );
          })}
        </div>
        <div className="mt-2 text-[8px] text-slate-500">Bar height is an ordinal visual encoding of the governed state, not a numeric trust score.</div>
      </div>
      <div className="mx-5 my-5 overflow-x-auto rounded-xl border border-slate-800 bg-slate-950/80 sm:mx-6">
        <div className="min-w-[1080px] p-3">
          <svg viewBox={`0 0 ${width} ${height}`} className="block h-auto w-full" role="img" aria-label="Pillar trust-state evolution with vertical observation bars over time">
            {/* Pillar lanes and categorical state-height guide */}
            {lanes.map(({ pillar, y }) => (
              <g key={pillar}>
                <rect x={left} y={y} width={plotWidth} height={laneHeight - 4} rx={9} fill="#020617" stroke="#0f172a" />
                {STATE_ORDER.map((state) => {
                  const guideHeight = STATE_BAR_HEIGHTS[state] ?? STATE_BAR_HEIGHTS.UNKNOWN;
                  const guideY = baselineY(y) - guideHeight;
                  return (
                    <line
                      key={`${pillar}-${state}`}
                      x1={left + 1}
                      x2={width - right - 1}
                      y1={guideY}
                      y2={guideY}
                      stroke={state === "TRUSTED" ? "#16261f" : "#101827"}
                      strokeWidth="1"
                      strokeDasharray="2 6"
                      opacity="0.75"
                    />
                  );
                })}
                <line x1={left + 1} x2={width - right - 1} y1={baselineY(y)} y2={baselineY(y)} stroke="#223047" strokeWidth="1.25" />
                <text x={left - 14} y={y + laneHeight - 1} textAnchor="end" fill="#cbd5e1" fontSize="10" fontWeight="700">
                  {titleCase(pillar)}
                </text>
                <line x1={left} x2={width - right} y1={y + laneHeight - 2} y2={y + laneHeight - 2} stroke="#0f172a" strokeWidth="1" />
              </g>
            ))}
            {ticks.map((tick) => {
              const x = xFor(tick);
              return (
                <g key={tick}>
                  <line x1={x} x2={x} y1={top - 10} y2={height - bottom + 2} stroke="#172033" strokeWidth="1" />
                  <text x={x} y={height - 16} textAnchor="middle" fill="#64748b" fontSize="9">
                    {formatDate(tick)}
                  </text>
                </g>
              );
            })}
            {series.map((pillarSeries) => {
              const lane = lanes.find((item) => item.pillar === pillarSeries.pillar);
              if (!lane) return null;
              const connectedGroups = new Map<string, Point[]>();
              for (const point of pillarSeries.points) {
                if (!point.connected || point.series_id == null) continue;
                const key = String(point.series_id);
                connectedGroups.set(key, [...(connectedGroups.get(key) ?? []), point]);
              }
              return (
                <g key={pillarSeries.pillar}>
                  {[...connectedGroups.entries()].map(([seriesId, points]) => {
                    const sorted = [...points].sort((a, b) => (parseTimestamp(a.timestamp) ?? 0) - (parseTimestamp(b.timestamp) ?? 0));
                    if (sorted.length < 2) return null;
                    const commands = sorted.map((point, index) => {
                      const layout = pointLayout(point, lane.y);
                      const command = index === 0 ? "M" : "L";
                      return `${command} ${layout.x} ${layout.top}`;
                    }).join(" ");
                    return (
                      <path
                        key={`${pillarSeries.pillar}-${seriesId}`}
                        d={commands}
                        fill="none"
                        stroke="#38bdf8"
                        strokeWidth="2"
                        strokeLinecap="round"
                        strokeDasharray="5 5"
                        opacity="0.85"
                      />
                    );
                  })}
                  {pillarSeries.points.map((point, index) => {
                    const time = parseTimestamp(point.timestamp);
                    if (time === null) return null;
                    const { x, height, barY } = pointLayout(point, lane.y);
                    const fill = stateColor(point.state);
                    const current = point.current === true;
                    const barHeight = height;
                    const barWidth = current ? 12 : 9;
                    return (
                      <g
                        key={`${pillarSeries.pillar}-${String(point.claim_id)}-${String(point.version_number)}-${index}`}
                        tabIndex={0}
                        role="img"
                        aria-label={`${pillarSeries.label} ${humanState(point.state)} ${formatDate(time)}`}
                        onMouseEnter={() => setHovered({ point, x, y: barY })}
                        onMouseLeave={() => setHovered(null)}
                        onFocus={() => setHovered({ point, x, y: barY })}
                        onBlur={() => setHovered(null)}
                        style={{ cursor: "pointer", outline: "none" }}
                      >
                        <rect
                          x={x - barWidth / 2}
                          y={barY}
                          width={barWidth}
                          height={barHeight}
                          rx={3}
                          fill={fill}
                          opacity={current ? 1 : 0.92}
                          stroke={current ? "#ffffff" : "#172033"}
                          strokeWidth={current ? 2 : 1.25}
                        />
                        {current ? (
                          <rect
                            x={x - barWidth / 2 - 2}
                            y={barY - 3}
                            width={barWidth + 4}
                            height={barHeight + 6}
                            rx={4}
                            fill="none"
                            stroke="#ffffff"
                            strokeWidth="1.5"
                            opacity="0.95"
                          />
                        ) : null}
                      </g>
                    );
                  })}
                </g>
              );
            })}
            {/* Current state rail */}
            <g>
              <text x={width - right + 10} y={top - 18} fill="#64748b" fontSize="8" fontWeight="700" letterSpacing="1">CURRENT STATE</text>
              {lanes.map(({ pillar, y }) => {
                const current = currentState(pillar);
                return (
                  <g key={`current-${pillar}`}>
                    <text x={width - right + 10} y={y + laneHeight / 2 + 4} fill={current ? stateColor(current) : "#64748b"} fontSize="9" fontWeight="800">
                      {humanState(current ?? "UNKNOWN").toUpperCase()}
                    </text>
                  </g>
                );
              })}
            </g>
            {hovered ? (() => {
              const tooltipWidth = 270;
              const tooltipHeight = 144;
              const tooltipX = Math.min(Math.max(left + 8, hovered.x + 16), width - right - tooltipWidth - 8);
              const tooltipY = Math.min(Math.max(10, hovered.y - tooltipHeight - 10), height - bottom - tooltipHeight - 4);
              const timestamp = parseTimestamp(hovered.point.timestamp) ?? minTime;
              return (
                <g pointerEvents="none">
                  <foreignObject x={tooltipX} y={tooltipY} width={tooltipWidth} height={tooltipHeight}>
                    <div style={{ width: "100%", height: "100%", padding: "10px", background: "rgba(2,6,23,0.97)", border: "1px solid rgba(71,85,105,0.72)", borderRadius: "12px", boxShadow: "0 18px 35px rgba(0,0,0,0.4)", color: "#e2e8f0", fontFamily: "inherit" }}>
                      <div style={{ fontSize: 9, letterSpacing: "0.13em", textTransform: "uppercase", color: "#64748b", fontWeight: 700 }}>Canonical observation</div>
                      <div style={{ marginTop: 5, fontSize: 14, fontWeight: 700, color: "#fff" }}>{hovered.point.pillar_label}</div>
                      <div style={{ marginTop: 6, display: "grid", gridTemplateColumns: "92px 1fr", rowGap: 4, fontSize: 10 }}>
                        <span style={{ color: "#64748b" }}>State</span><span style={{ color: stateColor(hovered.point.state), fontWeight: 700 }}>{humanState(hovered.point.state)}</span>
                        <span style={{ color: "#64748b" }}>Recorded</span><span>{formatDateTime(timestamp)} EAT</span>
                        <span style={{ color: "#64748b" }}>Claim</span><span>#{String(hovered.point.claim_id ?? "—")} · v{String(hovered.point.version_number ?? "—")}</span>
                        <span style={{ color: "#64748b" }}>Series</span><span>{String(hovered.point.series_id ?? "Independent series")}</span>
                        <span style={{ color: "#64748b" }}>Lineage</span><span>{hovered.point.lineage_class === "INDEPENDENT_CLAIM_SERIES" ? "Independent claim series" : "Version-linked"}</span>
                      </div>
                    </div>
                  </foreignObject>
                </g>
              );
            })() : null}
          </svg>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-slate-800 px-5 py-4 text-[10px] text-slate-400 sm:px-6">
        {STATE_ORDER.map((state) => (
          <span key={state} className="inline-flex items-center gap-2">
            <span className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: stateColor(state) }} />
            {humanState(state)}
          </span>
        ))}
        <span className="inline-flex items-center gap-2"><span className="w-6 border-t-2 border-dashed border-sky-400" /> version-linked progression</span>
        <span className="ml-auto text-slate-500">Hover an observation for canonical claim/version context.</span>
      </div>
    </section>
  );
}
