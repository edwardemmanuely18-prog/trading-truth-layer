"use client";

import { useMemo, useState } from "react";
import { SectionCard } from "./TrustIntelligencePrimitives";
import { asRecord, recordArray, stringValue } from "./TrustIntelligenceUtils";
import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";

type Props = {
  graphs: Record<string, unknown>;
  data: Record<string, unknown>;
  canonical: Record<string, unknown>;
  confidenceDimensions: Record<string, unknown>;
  coverage: Record<string, unknown>;
  dependencyHealth: Record<string, unknown>;
};

type ObservationKey = "state" | "confidence" | "readiness" | "stability" | "trend";
type StateObservation = {
  id: string;
  observationRole: string;
  timestamp: string | null;
  timestampMs: number | null;
  timestampBasis: string;
  timeAxisEligible: boolean;
  timeAxisExclusionReasons: string[];
  ledgerRecordedAt: string | null;
  state: string | null;
  confidence: string | null;
  readiness: string | null;
  stability: string | null;
  trend: string | null;
  stateId: string;
  claimId: string;
  versionNumber: string;
  methodologyVersion: string;
  source: string;
  owner: string;
  historical: boolean;
  basis: string;
};

type Track = {
  key: ObservationKey;
  label: string;
  description: string;
  categories: string[];
};

type TimeWindow = "ALL" | "30D" | "90D" | "1Y";

function numberValue(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function normalizeCode(value: unknown, fallback = "NOT_ESTABLISHED"): string {
  const raw = stringValue(value, fallback).trim();
  return raw ? raw.toUpperCase().replace(/[\s-]+/g, "_") : fallback;
}

function optionalCode(value: unknown): string | null {
  if (value === null || value === undefined || value === "") return null;
  const raw = stringValue(value, "").trim();
  return raw ? raw.toUpperCase().replace(/[\s-]+/g, "_") : null;
}

function graphArray(graphs: Record<string, unknown>, data: Record<string, unknown>): Record<string, unknown>[] {
  const embedded = asRecord(data.institutional_monitoring_graph ?? data.monitoring_graph);
  const graph = embedded ?? asRecord(graphs.institutional_trust_state_timeline);
  const candidates = [graph?.series, graph?.observations, graph?.points, graph?.data];
  for (const candidate of candidates) {
    if (Array.isArray(candidate)) {
      return candidate.filter((item): item is Record<string, unknown> =>
        !!item && typeof item === "object" && !Array.isArray(item),
      );
    }
  }
  return [];
}

function canonicalTimestamp(row: Record<string, unknown>): { value: string | null; basis: string } {
  // Never infer a canonical time basis from the mere presence of a timestamp.
  // A history record needs an explicit TI snapshot timestamp basis.
  const raw = row.timestamp ?? row.snapshot_generated_at ?? row.generated_at;
  const basis = normalizeCode(row.timestamp_basis, "NOT_SUPPLIED");
  const allowedBases = [
    "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
    "CANONICAL_TI_SNAPSHOT_GENERATED_AT",
    "CANONICAL_TI_SNAPSHOT_TIME",
  ];
  if (raw === null || raw === undefined || raw === "") return { value: null, basis };
  if (!allowedBases.includes(basis)) return { value: null, basis };
  const value = typeof raw === "string" ? raw : raw instanceof Date ? raw.toISOString() : String(raw);
  const parsed = Date.parse(value);
  if (!Number.isFinite(parsed)) return { value: null, basis: "INVALID_CANONICAL_TIMESTAMP" };
  const timezonePresent = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value);
  if (!timezonePresent) return { value: null, basis: "TIMEZONE_NOT_SUPPLIED" };
  return { value, basis };
}

function buildStateObservations(
  graphs: Record<string, unknown>,
  data: Record<string, unknown>,
  canonical: Record<string, unknown>,
): StateObservation[] {
  const rows = graphArray(graphs, data);
  if (rows.length) {
    return rows.map((row, index) => {
      const timestamp = canonicalTimestamp(row);
      const ledger = row.ledger_recorded_at ?? row.observed_at;
      const state = optionalCode(row.state ?? row.current_state);
      const reasons = Array.isArray(row.time_axis_exclusion_reasons)
        ? row.time_axis_exclusion_reasons.filter((item): item is string => typeof item === "string")
        : [
            ...(!state ? ["STATE_VALUE_NOT_SUPPLIED"] : []),
            ...(!timestamp.value ? [timestamp.basis === "NOT_SUPPLIED" ? "CANONICAL_SNAPSHOT_TIME_NOT_SUPPLIED" : timestamp.basis] : []),
          ];
      const timestampEligible = timestamp.value !== null && state !== null;
      const explicitEligibility = typeof row.time_axis_eligible === "boolean" ? row.time_axis_eligible : timestampEligible;
      const observationRole = stringValue(row.observation_role, row.historical === true ? "RETAINED_TEMPORAL_EVENT" : "CURRENT_CANONICAL_SNAPSHOT");
      return {
        id: stringValue(row.observation_id ?? row.event_id ?? row.state_id, `state-observation-${index + 1}`),
        observationRole,
        timestamp: timestamp.value,
        timestampMs: timestamp.value ? Date.parse(timestamp.value) : null,
        timestampBasis: timestamp.basis,
        timeAxisEligible: explicitEligibility && timestampEligible,
        timeAxisExclusionReasons: reasons,
        ledgerRecordedAt: ledger == null ? null : String(ledger),
        state,
        confidence: optionalCode(row.confidence ?? row.confidence_state),
        readiness: optionalCode(row.readiness ?? row.readiness_state),
        stability: optionalCode(row.stability),
        trend: optionalCode(row.trend),
        stateId: stringValue(row.state_id ?? row.event_id, "Not supplied"),
        claimId: stringValue(row.claim_id, "Not supplied"),
        versionNumber: stringValue(row.version_number, "Not supplied"),
        methodologyVersion: stringValue(row.methodology_version, "Not supplied"),
        source: stringValue(row.source, "Not supplied"),
        owner: stringValue(row.owner, "TRUST_INTELLIGENCE"),
        historical: row.historical === true || observationRole === "RETAINED_TEMPORAL_EVENT",
        basis: stringValue(row.basis, "Canonical institutional-state observation"),
      };
    });
  }

  // Compatibility fallback for a page response that predates the embedded
  // subdomain monitoring graph. It represents only the current snapshot.
  const currentState = optionalCode(data.current_state ?? canonical.current_state);
  if (!currentState) return [];
  const currentTime = data.generated_at ?? canonical.generated_at;
  const timestamp = canonicalTimestamp({
    timestamp: currentTime,
    timestamp_basis: currentTime == null ? "NOT_SUPPLIED" : "CANONICAL_TI_SNAPSHOT_GENERATED_AT",
  });
  return [{
    id: stringValue(data.state_id ?? canonical.state_id, "current-canonical-state"),
    observationRole: "CURRENT_CANONICAL_SNAPSHOT",
    timestamp: timestamp.value,
    timestampMs: timestamp.value ? Date.parse(timestamp.value) : null,
    timestampBasis: timestamp.basis,
    timeAxisEligible: timestamp.value !== null,
    timeAxisExclusionReasons: timestamp.value ? [] : [timestamp.basis],
    ledgerRecordedAt: null,
    state: currentState,
    confidence: optionalCode(data.confidence ?? canonical.confidence),
    readiness: optionalCode(data.readiness ?? canonical.readiness),
    stability: optionalCode(data.stability ?? canonical.stability),
    trend: optionalCode(data.trend ?? canonical.trend),
    stateId: stringValue(data.state_id ?? canonical.state_id, "Not supplied"),
    claimId: stringValue(data.claim_id ?? canonical.claim_id, "Not supplied"),
    versionNumber: stringValue(data.version_number ?? canonical.version_number, "Not supplied"),
    methodologyVersion: stringValue(data.methodology_version ?? canonical.methodology_version, "Not supplied"),
    source: "TRUST_INTELLIGENCE",
    owner: "TRUST_INTELLIGENCE",
    historical: false,
    basis: stringValue(data.basis ?? canonical.basis, "Current canonical TI snapshot"),
  }];
}

function dictionaryCategories(data: Record<string, unknown>, dimension: string): string[] {
  const dictionary = asRecord(data.classification_dictionary);
  const groups = recordArray(dictionary.dimensions);
  const group = groups.find((item) => normalizeCode(item.key, "") === normalizeCode(dimension, ""));
  const entries = recordArray(group?.entries);
  return entries.map((item) => normalizeCode(item.value, "")).filter(Boolean);
}

function valueTone(dimension: ObservationKey, value: string): string {
  const code = value.toUpperCase();
  if (dimension === "state") {
    if (code === "ESTABLISHED" || code === "SUPPORTED") return "fill-emerald-400";
    if (code === "DEVELOPING") return "fill-sky-400";
    if (code === "LIMITED") return "fill-amber-400";
    return "fill-rose-400";
  }
  if (dimension === "confidence") {
    if (code === "HIGH") return "fill-emerald-400";
    if (code === "MODERATE") return "fill-sky-400";
    return "fill-amber-400";
  }
  if (dimension === "readiness") {
    if (code === "READY") return "fill-emerald-400";
    if (code === "CONDITIONAL") return "fill-amber-400";
    return "fill-rose-400";
  }
  if (dimension === "stability") {
    if (code === "STABLE") return "fill-teal-400";
    if (code === "STATE_CHANGED") return "fill-violet-400";
    return "fill-slate-400";
  }
  if (code === "STABLE") return "fill-cyan-400";
  return "fill-slate-400";
}

function formatCategory(value: string | null): string {
  if (!value) return "Not supplied";
  return value.toLowerCase().split("_").map((part) => part.charAt(0).toUpperCase() + part.slice(1)).join(" ");
}

function trackDescription(key: ObservationKey): string {
  const descriptions: Record<ObservationKey, string> = {
    state: "Canonical institutional posture. Categorical position only; not a numeric score.",
    confidence: "Trust Intelligence confidence classification, distinct from the five availability conditions.",
    readiness: "Institutional reliance readiness under the canonical blocker and limitation rule.",
    stability: "Persistence or change only when prior/current snapshots are comparable and the source supplied a determination.",
    trend: "Categorical comparison only. No improving/deteriorating direction is inferred from state ordering.",
  };
  return descriptions[key];
}

function formatWindowLabel(value: TimeWindow): string {
  if (value === "30D") return "Last 30 days";
  if (value === "90D") return "Last 90 days";
  if (value === "1Y") return "Last year";
  return "All retained";
}

function reasonLabel(value: string): string {
  return value.toLowerCase().split("_").map((part) => part.charAt(0).toUpperCase() + part.slice(1)).join(" ");
}

export default function TrustIntelligenceInstitutionalMonitoringGraphs({
  graphs,
  data,
  canonical,
  confidenceDimensions,
  coverage,
  dependencyHealth,
}: Props) {
  const presentation = useTIWorkspacePresentation();
  const { formatTimestamp } = presentation;
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [pinnedId, setPinnedId] = useState<string | null>(null);
  const [showUnplaced, setShowUnplaced] = useState(false);
  const [timeWindow, setTimeWindow] = useState<TimeWindow>("ALL");
  const [hiddenTracks, setHiddenTracks] = useState<string[]>([]);
  const observations = useMemo(() => buildStateObservations(graphs, data, canonical), [graphs, data, canonical]);
  const embeddedGraph = asRecord(data.institutional_monitoring_graph ?? data.monitoring_graph) ?? asRecord(graphs.institutional_trust_state_timeline);
  const historyManifest = asRecord(embeddedGraph?.history_manifest ?? data.monitoring_history_manifest);
  const connectionEligibility = asRecord(historyManifest.connection_eligibility);
  const connectionEstablished = normalizeCode(connectionEligibility.status, "NOT_ESTABLISHED") === "ESTABLISHED";
  const dated = observations
    .filter((item) => item.timeAxisEligible && item.timestampMs !== null)
    .sort((left, right) => (left.timestampMs as number) - (right.timestampMs as number));
  const unplaced = observations.filter((item) => !item.timeAxisEligible || item.timestampMs === null);
  const cutoffMs = timeWindow === "ALL" ? null : Date.now() - (timeWindow === "30D" ? 30 : timeWindow === "90D" ? 90 : 365) * 86_400_000;
  const visibleDated = dated.filter((item) => cutoffMs === null || (item.timestampMs as number) >= cutoffMs);
  const hoveredObservation = hoveredId ? observations.find((item) => item.id === hoveredId) ?? null : null;
  const pinnedObservation = pinnedId ? observations.find((item) => item.id === pinnedId) ?? null : null;
  const activeObservation = hoveredObservation ?? pinnedObservation;
  const activePinned = !!activeObservation && activeObservation.id === pinnedId;

  const tracks: Track[] = [
    { key: "state", label: "Institutional posture", description: trackDescription("state"), categories: dictionaryCategories(data, "institutional_state") },
    { key: "confidence", label: "Confidence classification", description: trackDescription("confidence"), categories: dictionaryCategories(data, "confidence") },
    { key: "readiness", label: "Readiness", description: trackDescription("readiness"), categories: dictionaryCategories(data, "readiness") },
    { key: "stability", label: "Stability", description: trackDescription("stability"), categories: dictionaryCategories(data, "stability") },
    { key: "trend", label: "Trend", description: trackDescription("trend"), categories: dictionaryCategories(data, "trend") },
  ];

  const chartWidth = 1080;
  const left = 210;
  const right = 30;
  const plotWidth = chartWidth - left - right;
  const minTime = visibleDated.length ? Math.min(...visibleDated.map((item) => item.timestampMs as number)) : 0;
  const maxTime = visibleDated.length ? Math.max(...visibleDated.map((item) => item.timestampMs as number)) : 0;
  const xFor = (item: StateObservation, visibleIndex: number) => {
    if (item.timestampMs === null) return left + plotWidth / 2;
    const sameTime = visibleDated.filter((candidate) => candidate.timestampMs === item.timestampMs);
    const sameTimeBefore = visibleDated.slice(0, visibleIndex).filter((prior) => prior.timestampMs === item.timestampMs).length;
    const duplicateOffset = (sameTimeBefore - (sameTime.length - 1) / 2) * 10;
    const baseX = visibleDated.length <= 1 || maxTime === minTime
      ? left + plotWidth / 2
      : left + (((item.timestampMs - minTime) / (maxTime - minTime)) * plotWidth);
    return Math.max(left + 8, Math.min(chartWidth - right - 8, baseX + duplicateOffset));
  };
  const retainedEventCount = numberValue(historyManifest.retained_history_event_count) ?? observations.filter((item) => item.historical).length;
  const currentSnapshotCount = numberValue(historyManifest.current_snapshot_count) ?? observations.filter((item) => !item.historical).length;
  const timeAxisEligibleCount = numberValue(historyManifest.total_time_axis_eligible_count) ?? dated.length;
  const unplacedCount = numberValue(historyManifest.not_placed_on_time_axis_count) ?? unplaced.length;
  const connectionReasons = recordArray(connectionEligibility.reasons).length
    ? recordArray(connectionEligibility.reasons).map((item) => String(item))
    : Array.isArray(connectionEligibility.reasons) ? connectionEligibility.reasons.map(String) : [];

  const detailSource = asRecord(data.confidence_dimension_details);
  const confidenceKeys = [
    ["evidence_availability", "Evidence availability"],
    ["verification_availability", "Verification availability"],
    ["freshness", "Current snapshot availability"],
    ["cross_pillar_completeness", "Cross-pillar completeness"],
    ["dependency_health", "Dependency health"],
  ] as const;
  const confidenceEntries = confidenceKeys.map(([key, fallbackLabel]) => {
    const detail = asRecord(detailSource[key]);
    return {
      key,
      label: stringValue(detail.label, fallbackLabel),
      value: detail.value ?? confidenceDimensions[key],
      numerator: detail.numerator,
      denominator: detail.denominator,
      meaning: stringValue(detail.meaning, "Canonical availability condition; not a confidence-quality score."),
      owner: stringValue(detail.owner, "TRUST_INTELLIGENCE"),
    };
  });

  const currencyItems = [
    ["Current", numberValue(coverage.current), "bg-emerald-500"],
    ["Stale", numberValue(coverage.stale), "bg-rose-400"],
    ["Missing", numberValue(coverage.missing), "bg-rose-600"],
    ["Unavailable", numberValue(coverage.unavailable), "bg-slate-500"],
    ["Projection error", numberValue(coverage.projection_error), "bg-orange-500"],
    ["Unresolved", numberValue(coverage.unresolved), "bg-violet-500"],
  ] as const;
  const required = numberValue(coverage.required);
  const currencyKnown = currencyItems.every(([, value]) => value !== null);
  const currencySum = currencyItems.reduce((sum, [, value]) => sum + (value ?? 0), 0);
  const unclassifiedCount = required !== null && currencyKnown ? Math.max(0, required - currencySum) : null;
  const postureCounts = new Map<string, number>();
  const pillarStates = recordArray(data.pillar_states ?? canonical.pillar_states);
  for (const item of pillarStates) {
    const posture = normalizeCode(item.posture ?? item.pillar_posture, "NOT_ESTABLISHED");
    postureCounts.set(posture, (postureCounts.get(posture) ?? 0) + 1);
  }
  const postureItems = Array.from(postureCounts.entries()).sort((a, b) => a[0].localeCompare(b[0]));
  const postureTotal = postureItems.reduce((sum, [, value]) => sum + value, 0);

  const toggleTrack = (key: ObservationKey) => {
    setHiddenTracks((current) => current.includes(key) ? current.filter((item) => item !== key) : [...current, key]);
  };

  return (
    <SectionCard
      title="Institutional monitoring"
      description="Canonical institutional state event-time monitoring. Each lane uses its own governed categorical vocabulary; only canonical TI snapshot timestamps position observations on the time axis; ledger-recorded time is shown only as audit metadata."
    >
      <div className="space-y-4">
        <div
          className="space-y-3"
          onMouseLeave={() => setHoveredId(null)}
          onBlurCapture={(event) => {
            const nextTarget = event.relatedTarget;
            if (!(nextTarget instanceof Node) || !event.currentTarget.contains(nextTarget)) setHoveredId(null);
          }}
        >
          <div className="rounded-2xl border border-slate-700 bg-slate-950 p-4 shadow-inner">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-300">Canonical institutional state event-time monitor</div>
                <div className="mt-1 text-base font-semibold text-white">Institutional condition across retained observations</div>
                <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-300">Five independently governed categorical monitoring tracks share one canonical time axis. Connectors are shown only when every retained record has a timezone-aware canonical snapshot timestamp, unique chronological ordering and one methodology version. No numeric trust score or directional ranking is inferred.</p>
              </div>
              <div className="flex flex-wrap gap-2">
                <div className="rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-right">
                  <div className="text-[10px] uppercase tracking-wider text-slate-400">Retained temporal events</div>
                  <div className="text-xl font-semibold text-white">{retainedEventCount}</div>
                </div>
                <div className="rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-right">
                  <div className="text-[10px] uppercase tracking-wider text-slate-400">Current snapshot</div>
                  <div className="text-xl font-semibold text-white">{currentSnapshotCount}</div>
                </div>
              </div>
            </div>

            <div className="mt-4 grid gap-2 sm:grid-cols-3">
              <div className="rounded-lg border border-slate-700 bg-slate-900/80 px-3 py-2">
                <div className="text-[9px] uppercase tracking-wider text-slate-400">Time-axis eligible</div>
                <div className="mt-1 text-lg font-semibold text-white tabular-nums">{timeAxisEligibleCount}</div>
              </div>
              <div className="rounded-lg border border-slate-700 bg-slate-900/80 px-3 py-2">
                <div className="text-[9px] uppercase tracking-wider text-slate-400">Retained, not placed</div>
                <div className="mt-1 text-lg font-semibold text-white tabular-nums">{unplacedCount}</div>
              </div>
              <div className="rounded-lg border border-slate-700 bg-slate-900/80 px-3 py-2">
                <div className="text-[9px] uppercase tracking-wider text-slate-400">Chronological connection</div>
                <div className={`mt-1 text-sm font-semibold ${connectionEstablished ? "text-emerald-300" : "text-amber-200"}`}>{connectionEstablished ? "Established" : "Not established"}</div>
              </div>
            </div>

            <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2">
                <label htmlFor="ti-institutional-monitoring-window" className="text-[11px] font-semibold text-slate-300">Observation window</label>
                <select
                  id="ti-institutional-monitoring-window"
                  value={timeWindow}
                  onChange={(event) => setTimeWindow(event.target.value as TimeWindow)}
                  className="rounded-lg border border-slate-600 bg-slate-900 px-3 py-2 text-xs font-semibold text-white outline-none focus:border-cyan-400"
                >
                  <option value="ALL">All retained</option>
                  <option value="30D">Last 30 days</option>
                  <option value="90D">Last 90 days</option>
                  <option value="1Y">Last year</option>
                </select>
                <span className="text-[10px] text-slate-400">{visibleDated.length} of {dated.length} timestamped record(s) in view</span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {tracks.map((track) => {
                  const hidden = hiddenTracks.includes(track.key);
                  return (
                    <button
                      key={`toggle-${track.key}`}
                      type="button"
                      aria-pressed={!hidden}
                      onClick={() => toggleTrack(track.key)}
                      className={`rounded-full border px-2.5 py-1.5 text-[10px] font-semibold transition ${hidden ? "border-slate-600 bg-slate-900 text-slate-400" : "border-cyan-300 bg-cyan-950 text-cyan-100"}`}
                    >
                      {hidden ? "Show" : "Hide"} {track.label}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="mt-4 space-y-3">
              {tracks.filter((track) => !hiddenTracks.includes(track.key)).map((track) => {
                if (!track.categories.length) {
                  return (
                    <div key={track.key} className="rounded-xl border border-amber-800/70 bg-amber-950/20 p-3">
                      <div className="text-sm font-semibold text-white">{track.label}</div>
                      <p className="mt-1 text-xs text-amber-100">The canonical classification dictionary for this dimension is not supplied. No frontend category vocabulary or marker position is substituted.</p>
                    </div>
                  );
                }
                const height = Math.max(78, track.categories.length * 22 + 22);
                const top = 12;
                const laneGap = (height - 24) / Math.max(track.categories.length - 1, 1);
                const yFor = (value: string) => top + (Math.max(0, track.categories.indexOf(value)) * laneGap);
                const explicitValues = observations.filter((item) => item[track.key] !== null);
                const plotted = visibleDated
                  .map((item, visibleIndex) => ({ item, visibleIndex }))
                  .filter(({ item }) => item[track.key] !== null && track.categories.includes(item[track.key] as string));
                const trackComparable = connectionEstablished
                  && visibleDated.length > 1
                  && visibleDated.every((item) => item[track.key] !== null && track.categories.includes(item[track.key] as string));
                const linePoints = trackComparable
                  ? plotted.map(({ item, visibleIndex }) => `${xFor(item, visibleIndex)},${yFor(item[track.key] as string)}`).join(" ")
                  : "";
                return (
                  <div key={track.key} className="rounded-xl border border-slate-700 bg-slate-900/80 p-3">
                    <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2">
                      <div className="text-sm font-semibold text-white">{track.label}</div>
                      <div className="text-[10px] text-slate-400">{explicitValues.length} supplied · {plotted.length} plotted in window</div>
                    </div>
                    <div className="text-[11px] text-slate-400">{track.description}</div>
                    <svg viewBox={`0 0 ${chartWidth} ${height + 18}`} className="mt-2 block w-full" role="img" aria-label={`${track.label} categorical event-time monitoring lane`}>
                      {track.categories.map((category) => {
                        const y = yFor(category);
                        return (
                          <g key={category}>
                            <line x1={left} x2={chartWidth - right} y1={y} y2={y} stroke="rgba(148,163,184,0.22)" strokeWidth="1" />
                            <text x={8} y={y + 4} fill="#e2e8f0" fontSize="11" fontWeight="600">{category.toLowerCase().split("_").map((part) => part.charAt(0).toUpperCase() + part.slice(1)).join(" ")}</text>
                          </g>
                        );
                      })}
                      {trackComparable && linePoints ? <polyline points={linePoints} fill="none" stroke="#7dd3fc" strokeWidth="2" strokeDasharray="5 5" opacity="0.9" /> : null}
                      {plotted.map(({ item, visibleIndex }) => {
                        const x = xFor(item, visibleIndex);
                        const y = yFor(item[track.key] as string);
                        const isActive = activeObservation?.id === item.id;
                        return (
                          <g
                            key={`${track.key}-${item.id}`}
                            role="button"
                            tabIndex={0}
                            aria-label={`${track.label}: ${formatCategory(item[track.key])} at ${item.timestamp ?? "timestamp not supplied"}`}
                            onMouseEnter={() => setHoveredId(item.id)}
                            onFocus={() => setHoveredId(item.id)}
                            onClick={() => setPinnedId((current) => current === item.id ? null : item.id)}
                            onKeyDown={(event) => {
                              if (event.key === "Enter" || event.key === " ") {
                                event.preventDefault();
                                setPinnedId((current) => current === item.id ? null : item.id);
                              }
                            }}
                            className="cursor-pointer outline-none"
                          >
                            <title>{`${track.label}: ${formatCategory(item[track.key])} · ${formatTimestamp(item.timestamp)}`}</title>
                            <circle cx={x} cy={y} r={isActive ? 9 : 6.5} className={valueTone(track.key, item[track.key] as string)} stroke={isActive ? "#ffffff" : "#0f172a"} strokeWidth={isActive ? 3 : 2} />
                            <circle cx={x} cy={y} r="14" fill="transparent" stroke="transparent" />
                          </g>
                        );
                      })}
                      {visibleDated.length > 0 ? (
                        <text x={left} y={height + 13} fill="#cbd5e1" fontSize="10">{formatTimestamp(new Date(minTime).toISOString())}</text>
                      ) : null}
                      {visibleDated.length > 1 ? (
                        <text x={chartWidth - right} y={height + 13} textAnchor="end" fill="#cbd5e1" fontSize="10">{formatTimestamp(new Date(maxTime).toISOString())}</text>
                      ) : visibleDated.length === 1 ? (
                        <text x={chartWidth - right} y={height + 13} textAnchor="end" fill="#cbd5e1" fontSize="10">Single canonical timestamp</text>
                      ) : (
                        <text x={left} y={height + 13} fill="#cbd5e1" fontSize="10">No timestamped observations in selected window</text>
                      )}
                    </svg>
                  </div>
                );
              })}
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-3 text-[11px] text-slate-300">
              <span className="inline-flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-full bg-sky-400" />Canonical observation</span>
              <span className="inline-flex items-center gap-2"><span className="h-0.5 w-5 border-t-2 border-dashed border-sky-300" />Chronological connection · only when eligible</span>
              <span>Hover/focus to inspect · click to pin · click again to release</span>
            </div>
            {connectionEstablished ? (
              <div className="mt-3 rounded-lg border border-emerald-800/70 bg-emerald-950/30 px-3 py-2 text-xs text-emerald-100">Chronological connection is established for the complete retained observation set under one methodology and strictly ordered canonical TI snapshot timestamps. A connector indicates sequence only, not improvement, deterioration or causality.</div>
            ) : (
              <div className="mt-3 rounded-lg border border-amber-800/70 bg-amber-950/30 px-3 py-2 text-xs text-amber-100">
                Observations remain independently inspectable. No chronological connector is drawn because the complete retained set has not passed the canonical time, ordering and methodology comparability checks.
                {connectionReasons.length ? <div className="mt-1 text-[10px] text-amber-200">{connectionReasons.map(reasonLabel).join(" · ")}</div> : null}
              </div>
            )}
            {visibleDated.length === 1 ? (
              <div className="mt-2 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-200">One canonical observation is visible in this window. A historical trajectory is not asserted from a single point.</div>
            ) : null}
          </div>

          {activeObservation ? (
            <div className="rounded-xl border border-cyan-300 bg-cyan-50 p-4 text-slate-900">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-cyan-900">{activePinned ? "Pinned canonical observation" : "Observation inspection"}</div>
                  <div className="mt-1 text-base font-semibold">{formatCategory(activeObservation.state)}</div>
                  <div className="mt-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">{activeObservation.observationRole.replace(/_/g, " ")}</div>
                </div>
                <div className="flex gap-2">
                  <button type="button" className="rounded-lg border border-cyan-800 bg-white px-3 py-1.5 text-xs font-semibold text-cyan-950" onClick={() => setPinnedId((current) => current === activeObservation.id ? null : activeObservation.id)}>{activePinned ? "Unpin" : "Pin details"}</button>
                  <button type="button" className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700" onClick={() => { setHoveredId(null); setPinnedId(null); }}>Close</button>
                </div>
              </div>
              <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                {[
                  ["Canonical snapshot time", activeObservation.timestamp ? formatTimestamp(activeObservation.timestamp) : "Not supplied"],
                  ["Timestamp basis", activeObservation.timestampBasis],
                  ["Confidence", formatCategory(activeObservation.confidence)],
                  ["Readiness", formatCategory(activeObservation.readiness)],
                  ["Stability", formatCategory(activeObservation.stability)],
                  ["Trend", formatCategory(activeObservation.trend)],
                  ["Claim / version", `${activeObservation.claimId} / ${activeObservation.versionNumber}`],
                  ["Source owner", activeObservation.owner],
                ].map(([label, value]) => (
                  <div key={label} className="rounded-lg border border-cyan-200 bg-white p-3">
                    <div className="text-[9px] font-semibold uppercase tracking-wider text-slate-500">{label}</div>
                    <div className="mt-1 break-words text-xs font-semibold text-slate-900">{value}</div>
                  </div>
                ))}
              </div>
              <div className="mt-3 grid gap-2 text-xs sm:grid-cols-2">
                <div><span className="font-semibold">Observation ID:</span> {activeObservation.id}</div>
                <div><span className="font-semibold">State reference:</span> {activeObservation.stateId}</div>
                <div><span className="font-semibold">Methodology:</span> {activeObservation.methodologyVersion}</div>
                <div><span className="font-semibold">Source:</span> {activeObservation.source}</div>
                <div><span className="font-semibold">Projection basis:</span> {activeObservation.basis}</div>
                <div><span className="font-semibold">Time-axis eligibility:</span> {activeObservation.timeAxisEligible ? "Eligible" : `Not eligible · ${activeObservation.timeAxisExclusionReasons.map(reasonLabel).join(" · ")}`}</div>
                <div className="sm:col-span-2"><span className="font-semibold">Temporal Trust ledger-recorded time (audit only):</span> {activeObservation.ledgerRecordedAt ? formatTimestamp(activeObservation.ledgerRecordedAt) : "Not supplied / not applicable"}</div>
              </div>
            </div>
          ) : null}
        </div>

        {unplaced.length ? (
          <div className="rounded-xl border border-slate-300 bg-slate-50 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-600">Retained records not placed on the time axis</div>
                <div className="mt-1 text-sm font-semibold text-slate-950">{unplaced.length} record(s) retained for inspection</div>
              </div>
              <button type="button" className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800" onClick={() => setShowUnplaced((current) => !current)}>{showUnplaced ? "Hide records" : "Inspect records"}</button>
            </div>
            <p className="mt-1 text-xs text-slate-700">These records remain in the retained population. They are not positioned chronologically because canonical TI snapshot time and/or a state value is not established. Ledger-recorded time remains audit metadata only.</p>
            {showUnplaced ? (
              <div className="mt-3 space-y-2">
                {unplaced.map((item) => (
                  <button key={item.id} type="button" onClick={() => setPinnedId(item.id)} className="block w-full rounded-lg border border-slate-300 bg-white p-3 text-left text-xs hover:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-500">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold text-slate-950">{formatCategory(item.state)} · {item.stateId}</span>
                      <span className="text-[10px] font-semibold uppercase text-amber-800">Not time-axis eligible</span>
                    </div>
                    <div className="mt-1 text-slate-700">Claim/version: {item.claimId} / {item.versionNumber} · Timestamp basis: {item.timestampBasis}</div>
                    <div className="mt-1 text-slate-700">Reason: {item.timeAxisExclusionReasons.map(reasonLabel).join(" · ") || "Canonical eligibility not established"}</div>
                    <div className="mt-1 text-slate-700">Ledger-recorded time: {item.ledgerRecordedAt ? formatTimestamp(item.ledgerRecordedAt) : "Not supplied"}</div>
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        ) : null}

        <div className="grid items-start gap-4 xl:grid-cols-2">
          <div className="rounded-2xl border border-slate-200 bg-white p-4">
            <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Confidence availability conditions</div>
            <div className="mt-1 text-sm font-semibold text-slate-950">Canonical inputs, not confidence-quality scores</div>
            <p className="mt-1 text-xs leading-5 text-slate-600">Overall confidence classification is determined separately by its canonical rule. Each bar below shows its declared availability numerator and denominator.</p>
            <div className="mt-4 space-y-4">
              {confidenceEntries.map((entry) => {
                const numeric = numberValue(entry.value);
                const pct = numeric === null ? null : Math.max(0, Math.min(100, numeric >= 0 && numeric <= 1 ? numeric * 100 : numeric));
                const numerator = numberValue(entry.numerator);
                const denominator = numberValue(entry.denominator);
                return (
                  <div key={entry.key}>
                    <div className="flex flex-wrap items-baseline justify-between gap-2 text-xs">
                      <span className="font-semibold text-slate-800">{entry.label}</span>
                      <span className="font-semibold tabular-nums text-slate-950">{pct === null ? "Not supplied" : `${pct.toLocaleString("en-US", { maximumFractionDigits: 1 })}%`}</span>
                    </div>
                    <div className="mt-1.5 h-2.5 overflow-hidden rounded-full bg-slate-100">
                      {pct !== null ? <div className="h-full rounded-full bg-sky-500" style={{ width: `${pct}%` }} /> : null}
                    </div>
                    <div className="mt-1 flex flex-wrap justify-between gap-2 text-[10px] text-slate-500">
                      <span>{numerator !== null && denominator !== null ? `${numerator} / ${denominator} required pillars` : "Numerator / denominator not supplied"}</span>
                      <span>{entry.owner}</span>
                    </div>
                    <div className="mt-1 text-[11px] leading-5 text-slate-600">{entry.meaning}</div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="space-y-4">
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Dependency currency</div>
              <div className="mt-1 text-sm font-semibold text-slate-950">Snapshot availability distribution</div>
              <p className="mt-1 text-xs text-slate-600">Mutually exclusive snapshot states; this panel does not mix pillar posture with currency.</p>
              {currencyKnown && required !== null && required > 0 && currencySum <= required ? (
                <div className="mt-4 flex h-4 overflow-hidden rounded-full bg-slate-100">
                  {currencyItems.filter(([, value]) => (value ?? 0) > 0).map(([label, value, tone]) => (
                    <span key={label} className={`h-full ${tone}`} title={`${label}: ${value}`} style={{ width: `${((value ?? 0) / required) * 100}%` }} />
                  ))}
                  {unclassifiedCount && unclassifiedCount > 0 ? <span className="h-full bg-slate-300" title={`Unclassified: ${unclassifiedCount}`} style={{ width: `${(unclassifiedCount / required) * 100}%` }} /> : null}
                </div>
              ) : (
                <div className="mt-4 rounded-lg border border-dashed border-slate-300 p-3 text-xs text-slate-600">A complete mutually exclusive snapshot-state distribution is not supplied; no distribution bar is inferred.</div>
              )}
              <div className="mt-3 grid grid-cols-2 gap-2">
                {currencyItems.map(([label, value, tone]) => (
                  <div key={label} className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2 text-xs">
                    <span className="inline-flex items-center gap-2 text-slate-600"><span className={`h-2.5 w-2.5 rounded-full ${tone}`} />{label}</span>
                    <span className="font-semibold tabular-nums text-slate-950">{value === null ? "—" : value}</span>
                  </div>
                ))}
                {unclassifiedCount !== null && unclassifiedCount > 0 ? <div className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2 text-xs"><span className="text-slate-600">Unclassified</span><span className="font-semibold text-slate-950">{unclassifiedCount}</span></div> : null}
              </div>
              <div className="mt-2 text-[10px] text-slate-500">Required population: {required === null ? "Not supplied" : required}</div>
              <div className="mt-1 text-[11px] text-slate-700">Dependency-health classified as healthy: <span className="font-semibold tabular-nums">{numberValue(dependencyHealth.healthy_count) ?? "Not supplied"}</span>. This count is separate from snapshot currency and pillar posture.</div>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Institutional posture distribution</div>
              <div className="mt-1 text-sm font-semibold text-slate-950">Current lower-pillar posture</div>
              <p className="mt-1 text-xs text-slate-600">Separate from snapshot currency: a current snapshot may have Developing or Limited posture.</p>
              {postureTotal > 0 ? (
                <div className="mt-4 flex h-4 overflow-hidden rounded-full bg-slate-100">
                  {postureItems.map(([label, value]) => (
                    <span key={label} className={valueTone("state", label).replace("fill-", "bg-")} title={`${formatCategory(label)}: ${value}`} style={{ width: `${(value / postureTotal) * 100}%` }} />
                  ))}
                </div>
              ) : null}
              <div className="mt-3 grid grid-cols-2 gap-2">
                {postureItems.map(([label, value]) => (
                  <div key={label} className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2 text-xs">
                    <span className="text-slate-600">{formatCategory(label)}</span>
                    <span className="font-semibold tabular-nums text-slate-950">{value}</span>
                  </div>
                ))}
                {!postureItems.length ? <div className="col-span-2 text-xs text-slate-500">Pillar posture distribution not supplied.</div> : null}
              </div>
              <div className="mt-2 text-[10px] text-slate-500">Pillars represented: {postureTotal || "Not supplied"}</div>
            </div>
          </div>
        </div>
      </div>
    </SectionCard>
  );
}
