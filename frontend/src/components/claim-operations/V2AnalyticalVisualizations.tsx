"use client";

import { useEffect, useMemo, useState } from "react";

type UnknownRecord = Record<string, unknown>;

export type V2VisualizationKind =
  | "TIME_SERIES"
  | "RETURN_SERIES"
  | "DISTRIBUTION"
  | "CATEGORY_VALUE"
  | "COMPOSITION"
  | "STATE_TIMELINE"
  | "COVERAGE_SERIES"
  | "RELATIONSHIP_GRAPH";

export type V2VisualizationDescriptor = {
  kind: V2VisualizationKind;
  x_field?: string | null;
  y_field?: string | null;
  label_field?: string | null;
  value_field?: string | null;
  unit?: string | null;
  display_unit?: string | null;
  currency?: string | null;
  source_system?: string | null;
};

type V2RawVisualizationDescriptor = {
  kind?: string | null;
  x_field?: string | null;
  y_field?: string | null;
  label_field?: string | null;
  value_field?: string | null;
  unit?: string | null;
  display_unit?: string | null;
  currency?: string | null;
  source_system?: string | null;
};

export type V2AnalyticalOutput = {
  key: string;
  label?: string;
  value: unknown;
  source_system?: string | null;
  domain?: string | null;
  methodology?: string | null;
  measurement?: {
    unit?: string | null;
    display_unit?: string | null;
    currency?: string | null;
    currency_source?: string | null;
  } | null;
  /**
   * Backend visualization metadata is intentionally treated as an open
   * string contract at the API boundary. The renderer validates the kind
   * before using it, so stale/new backend values cannot break TypeScript or
   * silently become an unsupported renderer.
   */
  visualization?: V2RawVisualizationDescriptor | null;
};

export type V2IntelligenceContext = {
  analytical_interpretations?: unknown;
  findings?: unknown;
  decision_dimensions?: unknown;
};

type NumericPoint = {
  label: string;
  value: number;
  secondary?: string | null;
};

type HoverContext = {
  label: string;
  value: number;
  output: V2AnalyticalOutput;
  insight?: UnknownRecord | null;
};

const KEY_KINDS: Record<string, V2VisualizationKind> = {
  equity_curve: "TIME_SERIES",
  equity_return_series: "RETURN_SERIES",
  periodic_returns: "RETURN_SERIES",
  pnl_distribution: "DISTRIBUTION",
  p_and_l_distribution: "DISTRIBUTION",
  fill_distribution: "DISTRIBUTION",
  symbol_performance: "CATEGORY_VALUE",
  symbol_attribution: "CATEGORY_VALUE",
  strategy_performance: "CATEGORY_VALUE",
  strategy_attribution: "CATEGORY_VALUE",
  currency_by_symbol: "CATEGORY_VALUE",
  currency_by_strategy: "CATEGORY_VALUE",
  evidence_coverage: "COVERAGE_SERIES",
  coverage_ratio: "COVERAGE_SERIES",
  required_coverage_ratio: "COVERAGE_SERIES",
  identity_evidence_coverage: "COVERAGE_SERIES",
  identity_relationship_graph: "RELATIONSHIP_GRAPH",

  // Integrity claim-specific analytical visualizations.
  integrity_alert_severity_profile: "COMPOSITION",
  integrity_control_graph: "RELATIONSHIP_GRAPH",

  // Compliance evidence/control observability profiles.
  compliance_control_coverage_profile: "COMPOSITION",
  compliance_evidence_class_profile: "CATEGORY_VALUE",
  compliance_control_graph: "RELATIONSHIP_GRAPH",

  // Governance evidence-grounded analytical profiles.
  governance_evidence_composition: "CATEGORY_VALUE",
  governance_control_surface_profile: "CATEGORY_VALUE",
  governance_activity_mix: "CATEGORY_VALUE",
  governance_coverage_profile: "COVERAGE_SERIES",

  // Transparency evidence-visibility profiles.
  transparency_evidence_composition_profile: "CATEGORY_VALUE",
  transparency_audit_source_profile: "CATEGORY_VALUE",
  transparency_traceability_profile: "COVERAGE_SERIES",
  transparency_visibility_graph: "RELATIONSHIP_GRAPH",

  // Reputation evidence / provenance profiles.
  reputation_evidence_coverage_profile: "CATEGORY_VALUE",
  reputation_signal_composition_profile: "COMPOSITION",
  reputation_source_profile: "CATEGORY_VALUE",
  reputation_source_diversity_count: "CATEGORY_VALUE",
  reputation_independent_source_count: "CATEGORY_VALUE",
  reputation_independence_state: "CATEGORY_VALUE",
  reputation_review_requirement_state: "CATEGORY_VALUE",
  reputation_temporal_profile: "TIME_SERIES",
  reputation_relationship_graph: "RELATIONSHIP_GRAPH",

  // Due Diligence evidence / dependency profiles.
  pillar_coverage_profile: "CATEGORY_VALUE",
  verification_band_profile: "CATEGORY_VALUE",
  evidence_composition_profile: "CATEGORY_VALUE",
  due_diligence_dependency_graph: "RELATIONSHIP_GRAPH",

  // Trust Intelligence cross-pillar analytical profiles. These render only
  // already-materialized canonical state; they never calculate a new score.
  trust_intelligence_pillar_state_profile: "CATEGORY_VALUE",
  trust_intelligence_snapshot_state_distribution: "CATEGORY_VALUE",
  trust_intelligence_verification_distribution: "CATEGORY_VALUE",
  trust_intelligence_verification_state_distribution: "CATEGORY_VALUE",
  trust_intelligence_dependency_health_profile: "CATEGORY_VALUE",
  trust_intelligence_revalidation_scope_profile: "CATEGORY_VALUE",
  trust_intelligence_lifecycle_distribution: "CATEGORY_VALUE",
  trust_intelligence_analytics_materialization_profile: "CATEGORY_VALUE",
  trust_intelligence_dependency_graph: "RELATIONSHIP_GRAPH",
  trust_intelligence_revalidation_graph: "RELATIONSHIP_GRAPH",
  trust_intelligence_trust_state_timeline: "STATE_TIMELINE",
  trust_intelligence_current_trust_state_timeline: "STATE_TIMELINE",
  trust_intelligence_historical_trust_state_timeline: "STATE_TIMELINE",
  trust_intelligence_trust_trend_timeline: "STATE_TIMELINE",

  // Risk analytical series / bounded composition outputs.
  exposure_series: "TIME_SERIES",
  gross_exposure_series: "TIME_SERIES",
  net_exposure_series: "TIME_SERIES",
  exposure_utilization_series: "TIME_SERIES",
  net_to_gross_exposure_ratio: "TIME_SERIES",
  concentration_series: "TIME_SERIES",
  long_exposure_ratio: "TIME_SERIES",
  short_exposure_ratio: "TIME_SERIES",
  leverage_series: "TIME_SERIES",
  capital_base_series: "TIME_SERIES",
  capital_to_exposure_series: "TIME_SERIES",
  margin_series: "TIME_SERIES",
  margin_utilization_series: "TIME_SERIES",
  margin_headroom_series: "TIME_SERIES",
  margin_stress_series: "TIME_SERIES",
  drawdown_series: "TIME_SERIES",
  rolling_drawdown: "TIME_SERIES",
  drawdown_velocity: "TIME_SERIES",

  symbol_exposure_composition: "COMPOSITION",
  position_size_distribution: "DISTRIBUTION",
  symbol_concentration: "CATEGORY_VALUE",
  top_n_exposure_concentration: "CATEGORY_VALUE",
  max_position_exposure: "CATEGORY_VALUE",
  median_position_exposure: "CATEGORY_VALUE",
  position_size_dispersion: "CATEGORY_VALUE",
  relative_spread: "CATEGORY_VALUE",
  spread_bps: "CATEGORY_VALUE",

  gateway_connectivity_timeline: "STATE_TIMELINE",
  session_authentication_timeline: "STATE_TIMELINE",

  // Financial claim funding / capital series. These use the canonical DAS
  // output shape and inherit the same hover + expanded analytical view used
  // by Risk and Infrastructure visualizations.
  funding_flow_series: "TIME_SERIES",
  balance_series: "TIME_SERIES",
  cash_balance_series: "TIME_SERIES",
};

function isRecord(value: unknown): value is UnknownRecord {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

function normalizedKey(value: string): string {
  return String(value ?? "")
    .trim()
    .toLowerCase()
    .replace(/[-\s]+/g, "_");
}

function numeric(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function readableLabel(value: unknown, fallback: string): string {
  if (typeof value === "string" && value.trim()) return value.trim();
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return fallback;
}

function formatChartTimestamp(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) return value;
  if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) return trimmed.split("-").reverse().join("/");
  const parsed = new Date(/Z$|[+-]\d{2}:\d{2}$/.test(trimmed) ? trimmed : `${trimmed}Z`);
  if (Number.isNaN(parsed.getTime())) return value;
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Nairobi",
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(parsed) + " EAT";
}

function formatChartLabel(value: string): string {
  if (/^\d{4}-\d{2}-\d{2}T/.test(value) || /^\d{10,13}$/.test(value)) {
    return /^\d{10,13}$/.test(value)
      ? formatChartTimestamp(new Date(Number(value.length === 10 ? Number(value) * 1000 : Number(value))).toISOString())
      : formatChartTimestamp(value);
  }
  return value;
}

function readableOutputLabel(value: string): string {
  return String(value || "Analytical output")
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/\b\w/g, (match) => match.toUpperCase());
}

function chartTimeframe(points: NumericPoint[]): { start: string; end: string } | null {
  const temporal = points
    .map((point) => point.label)
    .filter((label) => /^\d{4}-\d{2}-\d{2}T/.test(label) || /^\d{10,13}$/.test(label) || /^\d{4}-\d{2}-\d{2}$/.test(label));
  if (temporal.length < 2) return null;
  return {
    start: formatChartLabel(temporal[0]),
    end: formatChartLabel(temporal[temporal.length - 1]),
  };
}

function chartObservationLabel(output: V2AnalyticalOutput, points: NumericPoint[]): string {
  const frame = chartTimeframe(points);
  if (frame) return `${formatCount(points.length)} observations · ${frame.start} → ${frame.end}`;
  return `${formatCount(points.length)} plotted observations`;
}

function formatVisualizationText(value: unknown): string {
  if (value == null) return "";
  if (Array.isArray(value)) {
    return value
      .slice(0, 8)
      .map((item) => formatVisualizationText(item))
      .filter(Boolean)
      .join(" · ");
  }
  if (typeof value === "object") {
    return Object.entries(value as Record<string, unknown>)
      .slice(0, 8)
      .map(([key, item]) => `${key.replace(/_/g, " ")}: ${formatVisualizationText(item)}`)
      .join(" · ");
  }
  let text = String(value).replace(/\s+/g, " ").trim();
  if (!text) return "";

  text = text.replace(
    /\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?\b/g,
    (match) => formatChartTimestamp(match),
  );
  text = text.replace(
    /\{\s*['"]timestamp['"]\s*:\s*['"]([^'"]+)['"]\s*,\s*['"]value['"]\s*:\s*([^,}]+)[^}]*\}/g,
    (_m, timestamp, itemValue) =>
      `Observation ${formatChartTimestamp(String(timestamp))} · value ${String(itemValue).trim()}`,
  );
  text = text.replace(
    /\{\s*['"]([^'"]+)['"]\s*:\s*['"]([^'"]*)['"]\s*\}/g,
    (_m, key, itemValue) =>
      `${key.replace(/_/g, " ")}: ${String(itemValue).trim()}`,
  );

  return text
    .replace(/[{}\[\]]/g, "")
    .replace(/\s*,\s*(?!\d)/g, " · ")
    .replace(/\b([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\b/gi, (match) =>
      match.replace(/[_-]+/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase())
    )
    .replace(/\s+·\s*;\s*/g, " · ")
    .replace(/\s{2,}/g, " ")
    .trim();
}

function firstNumeric(record: UnknownRecord, keys: string[]): number | null {
  for (const key of keys) {
    const candidate = numeric(record[key]);
    if (candidate !== null) return candidate;
  }
  return null;
}

function firstLabel(record: UnknownRecord, keys: string[], fallback: string): string {
  for (const key of keys) {
    const candidate = record[key];
    if (typeof candidate === "string" && candidate.trim()) return formatChartLabel(candidate.trim());
    if (typeof candidate === "number" || typeof candidate === "boolean") return String(candidate);
  }
  return fallback;
}

function extractPoints(
  value: unknown,
  descriptor: V2VisualizationDescriptor,
): NumericPoint[] {
  const kind = descriptor.kind;
  let raw: unknown[] = [];

  if (Array.isArray(value)) {
    raw = value;
  } else if (isRecord(value)) {
    const fieldCandidates = [
      descriptor.value_field,
      descriptor.y_field,
      descriptor.x_field,
    ].filter((item): item is string => Boolean(item));

    const nestedCandidates = [
      value.observations,
      value.rows,
      value.points,
      value.data,
      value.series,
    ];

    const nestedArray = nestedCandidates.find(Array.isArray);
    if (nestedArray) {
      raw = nestedArray;
    } else if (fieldCandidates.some((field) => Object.prototype.hasOwnProperty.call(value, field))) {
      raw = [value];
    } else {
      raw = Object.entries(value).map(([label, item]) =>
        isRecord(item) ? { label, ...item } : { label, value: item },
      );
    }
  }

  return raw.flatMap((item, index) => {
    const fallbackLabel = String(index + 1);

    if (!isRecord(item)) {
      const direct = numeric(item);
      return direct === null ? [] : [{ label: fallbackLabel, value: direct }];
    }

    const labelCandidates = [
      descriptor.label_field,
      descriptor.x_field,
      "label",
      "period",
      "date",
      "timestamp",
      "time",
      "bucket",
      "bin",
      "symbol",
      "strategy",
      "name",
      "key",
    ].filter((item): item is string => Boolean(item));

    const valueCandidates = [
      descriptor.value_field,
      descriptor.y_field,
      kind === "TIME_SERIES" ? "value" : null,
      kind === "RETURN_SERIES" ? "return" : null,
      kind === "DISTRIBUTION" ? "count" : null,
      "value",
      "amount",
      "performance",
      "net_pnl",
      "pnl",
      "rate",
      "score",
      "frequency",
      "observations",
      "y",
    ].filter((item): item is string => Boolean(item));

    const valueNumber = firstNumeric(item, valueCandidates);
    if (valueNumber === null) return [];

    return [{
      label: firstLabel(item, labelCandidates, fallbackLabel),
      value: valueNumber,
      secondary: firstLabel(item, ["description", "category", "unit", "state"], "") || null,
    }];
  });
}

type StateTimelinePoint = {
  label: string;
  state: string;
  source?: string | null;
};

function stateTimelinePoints(
  value: unknown,
  descriptor: V2VisualizationDescriptor,
): StateTimelinePoint[] {
  const raw = Array.isArray(value)
    ? value
    : isRecord(value)
      ? [value]
      : [];

  return raw.flatMap((item, index) => {
    if (!isRecord(item)) return [];
    const timestampKey = descriptor.x_field || "timestamp";
    const stateKey = descriptor.value_field || "state";
    const timestamp = item[timestampKey] ?? item.timestamp ?? item.time ?? item.observed_at;
    const state = item[stateKey] ?? item.state ?? item.status ?? item.value;
    if (timestamp == null || state == null) return [];
    const label = typeof timestamp === "string" || typeof timestamp === "number"
      ? formatChartLabel(String(timestamp))
      : String(index + 1);
    return [{
      label,
      state: String(state),
      source: typeof item.source === "string" ? item.source : null,
    }];
  });
}

function isVisualizationKind(value: string | null | undefined): value is V2VisualizationKind {
  return value === "TIME_SERIES" ||
    value === "RETURN_SERIES" ||
    value === "DISTRIBUTION" ||
    value === "CATEGORY_VALUE" ||
    value === "COMPOSITION" ||
    value === "STATE_TIMELINE" ||
    value === "COVERAGE_SERIES" ||
    value === "RELATIONSHIP_GRAPH";
}

function descriptorFor(output: V2AnalyticalOutput): V2VisualizationDescriptor | null {
  const raw = output.visualization;
  if (raw?.kind && isVisualizationKind(raw.kind)) {
    return {
      ...raw,
      kind: raw.kind,
    };
  }
  const kind = KEY_KINDS[normalizedKey(output.key)];
  return kind ? { kind } : null;
}

function findInsight(intelligence: V2IntelligenceContext | null | undefined, outputKey: string): UnknownRecord | null {
  if (!intelligence || !Array.isArray(intelligence.analytical_interpretations)) return null;
  const target = normalizedKey(outputKey);
  const match = intelligence.analytical_interpretations.find((item) => {
    if (!isRecord(item)) return false;
    const metric = item.metric;
    return typeof metric === "string" && normalizedKey(metric) === target;
  });
  return isRecord(match) ? match : null;
}

function formatValue(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1_000_000_000) return `${(value / 1_000_000_000).toFixed(2)}B`;
  if (abs >= 1_000_000) return `${(value / 1_000_000).toFixed(2)}M`;
  if (abs >= 1_000) return `${(value / 1_000).toFixed(2)}k`;
  if (abs >= 100) return value.toFixed(1);
  if (abs >= 1) return value.toFixed(2);
  return value.toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
}

function formatCount(value: number): string {
  if (!Number.isFinite(value)) return "0";
  return Math.trunc(value).toLocaleString("en-US").replace(/,/g, "\u202f");
}

function axisTicks(min: number, max: number, count = 4): number[] {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return [];
  if (min === max) return [min];
  return Array.from({ length: count + 1 }, (_, index) => min + ((max - min) * index) / count);
}

function ExpandVisualizationButton({
  onExpand,
  expanded,
}: {
  onExpand?: () => void;
  expanded: boolean;
}) {
  if (!onExpand || expanded) return null;
  return (
    <button
      type="button"
      onClick={(event) => {
        event.stopPropagation();
        onExpand();
      }}
      className="shrink-0 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-300 transition-colors hover:border-sky-500/60 hover:bg-slate-800 hover:text-white focus:outline-none focus:ring-1 focus:ring-sky-500/60"
      aria-label="Expand analytical visualization"
    >
      Expand
    </button>
  );
}

const PERCENTAGE_CATEGORICAL_OUTPUT_KEYS = new Set([
  // Evidence / control composition profiles.
  "integrity_alert_severity_profile",
  "compliance_control_coverage_profile",
  "compliance_evidence_class_profile",
  "governance_evidence_composition",
  "governance_control_surface_profile",
  "governance_activity_mix",
  "transparency_evidence_composition_profile",
  "transparency_audit_source_profile",
  // Reputation evidence / source composition. Keep explicit source-count metrics
  // such as diversity/independence counts as counts rather than percentages.
  "reputation_evidence_coverage_profile",
  "reputation_signal_composition_profile",
  "reputation_source_profile",
  "reputation_independence_state",
  "reputation_review_requirement_state",
  // Due diligence composition profiles.
  "pillar_coverage_profile",
  "verification_band_profile",
  "evidence_composition_profile",
  // Trust Intelligence cross-pillar distributions.
  "trust_intelligence_pillar_state_profile",
  "trust_intelligence_snapshot_state_distribution",
  "trust_intelligence_verification_distribution",
  "trust_intelligence_verification_state_distribution",
  "trust_intelligence_dependency_health_profile",
  "trust_intelligence_lifecycle_distribution",
  "trust_intelligence_analytics_materialization_profile",
]);

function isTrustIntelligenceDistributionOutput(output: V2AnalyticalOutput): boolean {
  const key = normalizedKey(output.key);
  return key.startsWith("trust_intelligence_") &&
    key !== "trust_intelligence_revalidation_scope_profile" &&
    !key.endsWith("_graph");
}

function isPercentageCategoricalOutput(output: V2AnalyticalOutput): boolean {
  return PERCENTAGE_CATEGORICAL_OUTPUT_KEYS.has(normalizedKey(output.key));
}

function categoricalDistributionShare(
  points: NumericPoint[],
  value: number,
): number {
  const total = points.reduce((sum, point) => sum + Math.max(0, point.value), 0);
  if (!Number.isFinite(total) || total <= 0 || !Number.isFinite(value)) return 0;
  return Math.max(0, value) / total;
}

function formatCategoricalPercentage(
  points: NumericPoint[],
  value: number,
): string {
  const share = categoricalDistributionShare(points, value);
  return `${(share * 100).toFixed(1)}%`;
}

function formatTrustIntelligenceDistributionValue(
  points: NumericPoint[],
  value: number,
): string {
  return formatCategoricalPercentage(points, value);
}

function Tooltip({
  hover,
  className = "",
  interactive = false,
  valueFormatter,
  percentagePoints,
}: {
  hover: HoverContext | null;
  className?: string;
  interactive?: boolean;
  valueFormatter?: (value: number) => string;
  percentagePoints?: NumericPoint[];
}) {
  if (!hover) return null;
  const measurement = hover.output.measurement ?? {};
  const insight = hover.insight;
  const trustDistribution = isTrustIntelligenceDistributionOutput(hover.output);
  const percentageCategory = isPercentageCategoricalOutput(hover.output);

  return (
    <div
      className={`${interactive ? "pointer-events-auto" : "pointer-events-none"} absolute right-3 top-3 z-20 w-[min(280px,calc(100%-1.5rem))] max-h-[240px] overflow-y-auto overscroll-contain rounded-xl border border-slate-700 bg-slate-950/95 p-3 text-white shadow-xl backdrop-blur ${className}`}
      onClick={(event) => {
        if (interactive) event.stopPropagation();
      }}
    >
      <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-400">
        {hover.output.domain || hover.output.source_system || "Canonical analytical output"}
      </div>
      <div className="mt-1 break-words text-xs font-semibold">{hover.label}</div>
      <div className="mt-3 flex items-baseline gap-2">
        <span className="text-lg font-semibold">{
          percentageCategory
            ? formatCategoricalPercentage(percentagePoints ?? [], hover.value)
            : valueFormatter
              ? valueFormatter(hover.value)
              : formatValue(hover.value)
        }</span>
        {percentageCategory || trustDistribution || measurement.display_unit || measurement.unit ? (
          <span className="text-xs text-slate-400">
            {percentageCategory || trustDistribution ? "PERCENT" : (measurement.display_unit || measurement.unit)}
            {!percentageCategory && !trustDistribution && measurement.currency ? ` · ${measurement.currency}` : ""}
          </span>
        ) : null}
      </div>
      {interactive ? (
        <div className="mb-2 rounded-md border border-slate-800 bg-slate-900/70 px-2 py-1 text-[9px] leading-4 text-slate-400">
          Pinned details · scroll to inspect full context
        </div>
      ) : null}
      <div className="mt-2.5 grid gap-1 text-[10px] leading-4 text-slate-300">
        <div>Observation: {hover.label}</div>
        <div>Source: {hover.output.source_system || "Canonical subsystem"}</div>
        {hover.output.methodology ? <div>Methodology: {hover.output.methodology}</div> : null}
      </div>
      {insight ? (
        <div className="mt-2.5 border-t border-slate-700 pt-2.5">
          <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-emerald-300">
            Claim intelligence context
          </div>
          {typeof insight.interpretation === "string" && insight.interpretation ? (
            <div className="mt-1 text-xs leading-5 text-slate-200">{formatVisualizationText(insight.interpretation)}</div>
          ) : null}
          <div className="mt-2 flex flex-wrap gap-2">
            {typeof insight.materiality === "string" ? <span className="rounded-full border border-slate-600 px-2 py-1 text-[10px] text-slate-300">Materiality · {insight.materiality}</span> : null}
            {typeof insight.decision_impact === "string" ? <span className="rounded-full border border-slate-600 px-2 py-1 text-[10px] text-slate-300">Impact · {insight.decision_impact}</span> : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}

const ANALYTICAL_CARD_HEIGHT = "h-[320px] min-h-[320px]";
const TRUST_INTELLIGENCE_TIMELINE_CARD_HEIGHT = ANALYTICAL_CARD_HEIGHT;
const COMPLIANCE_ANALYTICAL_CARD_HEIGHT = "h-[300px] min-h-[300px]";
const ANALYTICAL_EXPANDED_CARD_HEIGHT = "h-[min(84vh,860px)] min-h-[620px]";
const ANALYTICAL_PLOT_HEIGHT = 260;
const ANALYTICAL_EXPANDED_PLOT_HEIGHT = 580;

function formatPlotValue(output: V2AnalyticalOutput, value: number): string {
  const unit = String(output.measurement?.unit ?? output.measurement?.display_unit ?? "").trim().toUpperCase();
  if (unit === "RATE" && Number.isFinite(value) && Math.abs(value) <= 1.5) {
    return `${(value * 100).toFixed(1)}%`;
  }
  if (unit === "COUNT" || unit === "OBSERVATIONS") return formatCount(value);
  return formatValue(value);
}

function AnalyticalDetailStrip({
  output,
  points,
}: {
  output: V2AnalyticalOutput;
  points: NumericPoint[];
}) {
  if (!points.length) return null;
  const first = points[0];
  const latest = points[points.length - 1];
  const isPercentageCategory = isPercentageCategoricalOutput(output);
  const unit = isPercentageCategory || isTrustIntelligenceDistributionOutput(output)
    ? "PERCENT"
    : output.measurement?.display_unit || output.measurement?.unit || "Not specified";
  const source = output.source_system || output.domain || "Canonical analytical output";
  const valueFormatter = isPercentageCategory || isTrustIntelligenceDistributionOutput(output)
    ? (value: number) => formatCategoricalPercentage(points, value)
    : (value: number) => formatPlotValue(output, value);
  return (
    <div className="mt-2 grid gap-2 sm:grid-cols-3">
      <div className="rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2">
        <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-500">First</div>
        <div className="mt-1 text-xs font-semibold text-slate-100">{valueFormatter(first.value)}</div>
        <div className="mt-0.5 truncate text-[9px] text-slate-500">{formatChartLabel(first.label)}</div>
      </div>
      <div className="rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2">
        <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-500">Latest</div>
        <div className="mt-1 text-xs font-semibold text-slate-100">{valueFormatter(latest.value)}</div>
        <div className="mt-0.5 truncate text-[9px] text-slate-500">{formatChartLabel(latest.label)}</div>
      </div>
      <div className="rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2">
        <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-500">Unit · Source</div>
        <div className="mt-1 truncate text-xs font-semibold text-slate-100">{unit}</div>
        <div className="mt-0.5 truncate text-[9px] text-slate-500">{source}</div>
      </div>
    </div>
  );
}

function LineSeriesChart({
  points,
  output,
  intelligence,
  onExpand,
  expanded = false,
}: {
  points: NumericPoint[];
  output: V2AnalyticalOutput;
  intelligence?: V2IntelligenceContext | null;
  onExpand?: () => void;
  expanded?: boolean;
}) {
  const [hovered, setHovered] = useState<number | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const isReputationTemporal = normalizedKey(output.key) === "reputation_temporal_profile";
  const displayedHoverIndex = selected ?? hovered;
  const width = isReputationTemporal
    ? expanded ? 1280 : 1000
    : expanded ? 1200 : 900;
  const height = isReputationTemporal
    ? expanded ? 620 : 300
    : expanded ? ANALYTICAL_EXPANDED_PLOT_HEIGHT : ANALYTICAL_PLOT_HEIGHT;
  const plot = isReputationTemporal
    ? expanded
      ? { left: 86, right: 42, top: 62, bottom: 82 }
      : { left: 62, right: 34, top: 38, bottom: 58 }
    : { left: 56, right: 26, top: 28, bottom: 44 };
  const values = points.map((item) => item.value);
  const rawMin = Math.min(...values);
  const rawMax = Math.max(...values);
  const rawRange = rawMax - rawMin;
  const flatPad = Math.max(Math.abs(rawMax) * 0.2, 1);
  const min = rawRange === 0 ? rawMin - flatPad : rawMin;
  const max = rawRange === 0 ? rawMax + flatPad : rawMax;
  const range = max - min || 1;
  const innerWidth = width - plot.left - plot.right;
  const innerHeight = height - plot.top - plot.bottom;
  const xFor = (index: number) => plot.left + (points.length === 1 ? innerWidth / 2 : (index / (points.length - 1)) * innerWidth);
  const yFor = (value: number) => plot.top + innerHeight - ((value - min) / range) * innerHeight;
  const path = points.map((point, index) => `${index === 0 ? "M" : "L"} ${xFor(index).toFixed(2)} ${yFor(point.value).toFixed(2)}`).join(" ");
  const areaPath = `${path} L ${xFor(points.length - 1).toFixed(2)} ${(plot.top + innerHeight).toFixed(2)} L ${xFor(0).toFixed(2)} ${(plot.top + innerHeight).toFixed(2)} Z`;
  const ticks = axisTicks(min, max);

  return (
    <div className={`relative ${
      isReputationTemporal
        ? expanded
          ? "h-[min(84vh,760px)] min-h-[580px]"
          : "h-[340px] min-h-[340px]"
        : expanded
          ? ANALYTICAL_EXPANDED_CARD_HEIGHT
          : ANALYTICAL_CARD_HEIGHT
    } flex min-w-0 cursor-zoom-in flex-col overflow-hidden rounded-3xl border border-slate-800 bg-[#030817] p-4 shadow-sm transition-shadow hover:shadow-xl sm:p-5 ${expanded ? "cursor-default" : ""}`}
      onClick={(event) => {
        if (!onExpand || isReputationTemporal) return;
        if (event.target === event.currentTarget) onExpand();
      }}
      onKeyDown={(event) => {
        if (!onExpand || isReputationTemporal) return;
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onExpand();
        }
      }}
      role={onExpand && !isReputationTemporal ? "button" : undefined}
      tabIndex={onExpand && !isReputationTemporal ? 0 : undefined}
      aria-label={onExpand && !isReputationTemporal ? `Expand ${readableOutputLabel(output.label || output.key)} analytical visualization` : undefined}
    >
      <Tooltip
        interactive={selected !== null}
        hover={
          displayedHoverIndex === null || !points[displayedHoverIndex]
            ? null
            : {
                label: points[displayedHoverIndex].label,
                value: points[displayedHoverIndex].value,
                output,
                insight: findInsight(intelligence, output.key),
              }
        }
      />
      <div className="flex flex-wrap items-end justify-between gap-3 px-2 pb-3">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">Interactive analytical series</div>
          <div className="mt-1 text-sm font-semibold text-white">{readableOutputLabel(output.label || output.key)}</div>
          <div className={`${isReputationTemporal ? "mt-1 text-[11px] leading-5 text-slate-400" : "mt-1 text-[10px] leading-5 text-slate-500"}`}>{chartObservationLabel(output, points)}</div>
          <AnalyticalDetailStrip output={output} points={points} />
        </div>
        <div className="flex items-center gap-2">
          <div className={`${isReputationTemporal ? "text-[11px]" : "text-[10px]"} text-right uppercase tracking-[0.16em] text-slate-500`}>{expanded ? "Expanded view · hover points for context · click point to pin" : "Hover for context · click point to pin"}</div>
          <ExpandVisualizationButton onExpand={onExpand} expanded={expanded} />
        </div>
      </div>
      <div className={`${isReputationTemporal ? (expanded ? "h-[480px]" : "h-[220px]") : (expanded ? "h-[520px]" : "h-[260px]")} w-full overflow-hidden rounded-2xl`}>
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="block h-full w-full"
          role="img"
          aria-label={`${readableOutputLabel(output.label || output.key)} analytical series`}
          onClick={(event) => {
            if (isReputationTemporal && event.target === event.currentTarget) {
              event.stopPropagation();
              setSelected(null);
              setHovered(null);
            }
          }}
        >
          {ticks.map((tick) => {
            const y = yFor(tick);
            return (
              <g key={tick}>
                <line x1={plot.left} x2={width - plot.right} y1={y} y2={y} stroke="#253047" strokeWidth="1" />
                <text x={plot.left - 12} y={y + 5} textAnchor="end" fill={isReputationTemporal ? "#94a3b8" : "#64748b"} fontSize={isReputationTemporal ? 13 : 11} fontWeight={isReputationTemporal ? 600 : 400}>{formatPlotValue(output, tick)}</text>
              </g>
            );
          })}
          <path d={areaPath} fill="rgba(59,130,246,0.12)" stroke="none" />
          <path d={path} fill="none" stroke="#60a5fa" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
          {points.map((point, index) => {
            const x = xFor(index);
            const y = yFor(point.value);
            const showValueLabel = points.length <= 8 || index === 0 || index === points.length - 1;
            return (
              <g key={`${point.label}-${index}`}>
                <circle
                  cx={x}
                  cy={y}
                  r={displayedHoverIndex === index ? 6 : 4}
                  fill="#dbeafe"
                  stroke="#60a5fa"
                  strokeWidth="2"
                  onMouseEnter={() => {
                    if (selected === null) setHovered(index);
                  }}
                  onMouseLeave={() => {
                    if (selected === null) setHovered(null);
                  }}
                  onClick={(event) => {
                    if (!isReputationTemporal) return;
                    event.stopPropagation();
                    setSelected(index);
                    setHovered(null);
                  }}
                />
                {showValueLabel ? (
                  <text
                    x={x}
                    y={Math.max(18, y - (isReputationTemporal ? 16 : 10))}
                    textAnchor="middle"
                    fill={isReputationTemporal ? "#f1f5f9" : "#cbd5e1"}
                    fontSize={isReputationTemporal ? 13 : 10}
                    fontWeight="600"
                  >
                    {formatPlotValue(output, point.value)}
                  </text>
                ) : null}
                <title>{`${point.label}: ${formatPlotValue(output, point.value)}`}</title>
              </g>
            );
          })}
          {chartTimeframe(points) ? (
            <>
              {[0, Math.floor((points.length - 1) / 2), points.length - 1]
                .filter((index, position, values) => values.indexOf(index) === position)
                .map((index) => (
                  <text key={`x-label-${index}`} x={xFor(index)} y={height - 18} textAnchor={index === 0 ? "start" : index === points.length - 1 ? "end" : "middle"} fill={isReputationTemporal ? "#94a3b8" : "#64748b"} fontSize={isReputationTemporal ? 12 : 10} fontWeight={isReputationTemporal ? 500 : 400}>
                    {formatChartLabel(points[index].label)}
                  </text>
                ))}
            </>
          ) : points.length <= 8 ? (
            <>
              {points.map((point, index) => (
                <text
                  key={`x-category-${point.label}-${index}`}
                  x={xFor(index)}
                  y={height - (isReputationTemporal ? 18 : 10)}
                  textAnchor={index === 0 ? "start" : index === points.length - 1 ? "end" : "middle"}
                  fill={isReputationTemporal ? "#94a3b8" : "#64748b"}
                  fontSize={isReputationTemporal ? 11 : 9}
                >
                  {readableLabel(point.label, String(index + 1))}
                </text>
              ))}
            </>
          ) : null}
        </svg>
      </div>
      {isReputationTemporal ? (
        <div className="mt-2 flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950 px-3 py-1.5 text-[8px] leading-4 text-slate-500">
          <span>{selected == null ? "Hover for preview · click a point to pin" : "Selection pinned · click another point to change or empty plot space to clear"}</span>
          {selected != null ? (
            <button
              type="button"
              className="text-sky-300 hover:text-white"
              onClick={(event) => {
                event.stopPropagation();
                setSelected(null);
                setHovered(null);
              }}
            >
              Clear
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function ZeroBarChart({
  points,
  output,
  intelligence,
  onExpand,
  expanded = false,
}: {
  points: NumericPoint[];
  output: V2AnalyticalOutput;
  intelligence?: V2IntelligenceContext | null;
  onExpand?: () => void;
  expanded?: boolean;
}) {
  const [hovered, setHovered] = useState<number | null>(null);
  const width = expanded ? 1200 : 900;
  const height = expanded ? ANALYTICAL_EXPANDED_PLOT_HEIGHT : ANALYTICAL_PLOT_HEIGHT;
  const plot = { left: 56, right: 26, top: 28, bottom: 54 };
  const values = points.map((item) => item.value);
  const min = Math.min(0, ...values);
  const max = Math.max(0, ...values);
  const range = max - min || 1;
  const innerWidth = width - plot.left - plot.right;
  const innerHeight = height - plot.top - plot.bottom;
  const barWidth = Math.max(5, innerWidth / points.length - 5);
  const zeroY = plot.top + innerHeight - ((0 - min) / range) * innerHeight;
  const yFor = (value: number) => plot.top + innerHeight - ((value - min) / range) * innerHeight;
  const ticks = axisTicks(min, max);

  return (
    <div className={`relative ${expanded ? ANALYTICAL_EXPANDED_CARD_HEIGHT : ANALYTICAL_CARD_HEIGHT} flex min-w-0 cursor-zoom-in flex-col overflow-hidden rounded-3xl border border-slate-800 bg-[#030817] p-4 shadow-sm transition-shadow hover:shadow-xl sm:p-5 ${expanded ? "cursor-default" : ""}`}
      onClick={onExpand}
      onKeyDown={(event) => {
        if (!onExpand) return;
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onExpand();
        }
      }}
      role={onExpand ? "button" : undefined}
      tabIndex={onExpand ? 0 : undefined}
      aria-label={onExpand ? `Expand ${readableOutputLabel(output.label || output.key)} analytical visualization` : undefined}
    >
      <Tooltip
        hover={
          hovered === null
            ? null
            : {
                label: points[hovered].label,
                value: points[hovered].value,
                output,
                insight: findInsight(intelligence, output.key),
              }
        }
      />
      <div className="flex flex-wrap items-end justify-between gap-3 px-2 pb-3">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">Period / return analysis</div>
          <div className="mt-1 text-sm font-semibold text-white">{readableOutputLabel(output.label || output.key)}</div>
        </div>
        <div className="text-right text-[10px] uppercase tracking-[0.16em] text-slate-500">{expanded ? "Expanded view" : "Zero-centered · click to expand"}</div>
      </div>
      <AnalyticalDetailStrip output={output} points={points} />
      <div className={`${expanded ? "h-[520px]" : "h-[260px]"} w-full overflow-hidden rounded-2xl`}>
        <svg viewBox={`0 0 ${width} ${height}`} className="block h-full w-full" role="img" aria-label={`${readableOutputLabel(output.label || output.key)} return series`}>
          {ticks.map((tick) => {
            const y = yFor(tick);
            return (
              <g key={tick}>
                <line x1={plot.left} x2={width - plot.right} y1={y} y2={y} stroke="#253047" strokeWidth="1" />
                <text x={plot.left - 10} y={y + 4} textAnchor="end" fill="#64748b" fontSize="11">{formatPlotValue(output, tick)}</text>
              </g>
            );
          })}
          <line x1={plot.left} x2={width - plot.right} y1={zeroY} y2={zeroY} stroke="#94a3b8" strokeWidth="1.5" />
          {points.map((point, index) => {
            const x = plot.left + (index / Math.max(points.length, 1)) * innerWidth + 2;
            const y = yFor(point.value);
            const rectY = point.value >= 0 ? y : zeroY;
            const rectHeight = Math.max(1, Math.abs(zeroY - y));
            return (
              <g key={`${point.label}-${index}`}>
                <rect
                  x={x}
                  y={rectY}
                  width={Math.max(3, barWidth)}
                  height={rectHeight}
                  rx="2"
                  fill={point.value >= 0 ? "#34d399" : "#fb7185"}
                  opacity={hovered === index ? 1 : 0.82}
                  onMouseEnter={() => setHovered(index)}
                  onMouseLeave={() => setHovered(null)}
                />
                <title>{`${point.label}: ${formatPlotValue(output, point.value)}`}</title>
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
}

function CategoryBarChart({
  points,
  output,
  intelligence,
  onExpand,
  expanded = false,
}: {
  points: NumericPoint[];
  output: V2AnalyticalOutput;
  intelligence?: V2IntelligenceContext | null;
  onExpand?: () => void;
  expanded?: boolean;
}) {
  const [hovered, setHovered] = useState<number | null>(null);
  const [selected, setSelected] = useState<number | null>(null);

  const normalizedOutputKey = normalizedKey(output.key);
  const isIntegritySeverityProfile =
    normalizedOutputKey === "integrity_alert_severity_profile";
  const isComplianceControlCoverageProfile =
    normalizedOutputKey === "compliance_control_coverage_profile";
  const isComplianceEvidenceClassProfile =
    normalizedOutputKey === "compliance_evidence_class_profile";
  const isComplianceInteractiveProfile =
    (isComplianceControlCoverageProfile || isComplianceEvidenceClassProfile) && !expanded;
  const isReputationInteractiveProfile = normalizedOutputKey.startsWith("reputation_");
  const isTrustIntelligenceDistribution = isTrustIntelligenceDistributionOutput(output);
  const isPercentageCategory = isPercentageCategoricalOutput(output);
  const formatCategoryValue = (value: number): string =>
    isPercentageCategory || isTrustIntelligenceDistribution
      ? formatCategoricalPercentage(points, value)
      : formatPlotValue(output, value);

  const sorted = useMemo(
    () =>
      [...points]
        .sort((a, b) => Math.abs(b.value) - Math.abs(a.value))
        .slice(0, isComplianceEvidenceClassProfile ? 15 : 12),
    [points, isComplianceEvidenceClassProfile],
  );

  const max = Math.max(1, ...sorted.map((point) => Math.abs(point.value)));
  const displayedHoverIndex = selected ?? hovered;

  const cardHeight = expanded
    ? ANALYTICAL_EXPANDED_CARD_HEIGHT
    : isComplianceControlCoverageProfile || isComplianceEvidenceClassProfile
      ? COMPLIANCE_ANALYTICAL_CARD_HEIGHT
      : ANALYTICAL_CARD_HEIGHT;

  return (
    <div
      className={`relative ${cardHeight} flex min-w-0 flex-col overflow-hidden rounded-3xl border border-slate-800 bg-[#030817] p-4 shadow-sm transition-shadow hover:shadow-xl sm:p-5 ${
        onExpand && !isComplianceInteractiveProfile ? "cursor-zoom-in" : ""
      }`}
      onClick={(event) => {
        if (isComplianceInteractiveProfile || isReputationInteractiveProfile) {
          if (event.target === event.currentTarget) {
            setSelected(null);
            setHovered(null);
          }
          return;
        }
        if (onExpand && event.target === event.currentTarget) onExpand();
      }}
      onKeyDown={(event) => {
        if (isComplianceInteractiveProfile || isReputationInteractiveProfile) return;
        if (!onExpand) return;
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onExpand();
        }
      }}
      role={onExpand && !isComplianceInteractiveProfile && !isReputationInteractiveProfile ? "button" : undefined}
      tabIndex={onExpand && !isComplianceInteractiveProfile && !isReputationInteractiveProfile ? 0 : undefined}
      aria-label={
        onExpand && !isComplianceInteractiveProfile && !isReputationInteractiveProfile
          ? `Expand ${readableOutputLabel(output.label || output.key)} analytical visualization`
          : undefined
      }
    >
      <Tooltip
        interactive={(isComplianceInteractiveProfile || isReputationInteractiveProfile) && selected !== null}
        valueFormatter={formatCategoryValue}
        percentagePoints={points}
        hover={
          displayedHoverIndex === null || !sorted[displayedHoverIndex]
            ? null
            : {
                label: sorted[displayedHoverIndex].label,
                value: sorted[displayedHoverIndex].value,
                output,
                insight: findInsight(intelligence, output.key),
              }
        }
      />

      <div className="flex min-w-0 flex-col gap-2 px-2 pb-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0 flex-1">
          <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">
            Categorical analytical comparison
          </div>
          <div className="mt-1 break-words text-sm font-semibold leading-5 text-white">
            {readableOutputLabel(output.label || output.key)}
          </div>
        </div>

        <div className="flex min-w-0 w-full shrink-0 flex-wrap items-center justify-between gap-2 sm:w-auto sm:max-w-[58%] sm:justify-end">
          <div className="min-w-0 text-[9px] leading-4 uppercase tracking-[0.14em] text-slate-500 sm:text-right">
            {expanded ? "Expanded view · " : isComplianceEvidenceClassProfile ? "Top 15 by magnitude · " : "Top 12 by magnitude · "}
            {formatCount(points.length)} categories
            {!expanded ? " · click category to pin" : ""}
          </div>
          <ExpandVisualizationButton onExpand={onExpand} expanded={expanded} />
        </div>
      </div>

      {isComplianceControlCoverageProfile ? (
        <div
          className="mt-2 flex min-h-0 flex-1 flex-col overflow-hidden rounded-2xl border border-slate-800 bg-slate-950/50 p-3"
          onClick={(event) => {
            if (event.target === event.currentTarget) {
              setSelected(null);
              setHovered(null);
            }
          }}
        >
          <div className="mb-2 flex items-center justify-between gap-3 text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">
            <span>Control coverage profile</span>
            <span>{formatCount(sorted.length)} surfaces</span>
          </div>
          <div className="grid min-h-0 flex-1 grid-cols-3 gap-1.5 content-center">
            {sorted.map((point, index) => {
              const ratio = isPercentageCategory || isTrustIntelligenceDistribution
                ? categoricalDistributionShare(points, point.value)
                : Math.abs(point.value) / max;
              const active = displayedHoverIndex === index;
              return (
                <button
                  key={`${point.label}-${index}`}
                  type="button"
                  className={`min-w-0 rounded-lg border px-2 py-1.5 text-left transition-colors ${active ? "border-sky-500/40 bg-sky-500/10 ring-1 ring-sky-500/20" : "border-slate-800 bg-slate-900/45 hover:border-slate-700 hover:bg-white/5"}`}
                  onMouseEnter={() => setHovered(index)}
                  onMouseLeave={() => setHovered(null)}
                  onClick={(event) => {
                    event.stopPropagation();
                    setSelected(index);
                    setHovered(null);
                  }}
                >
                  <div className="truncate text-[8px] font-semibold uppercase tracking-[0.08em] text-slate-400">
                    {point.label}
                  </div>
                  <div className="mt-1 flex items-center justify-between gap-2">
                    <span className="h-1.5 min-w-0 flex-1 overflow-hidden rounded-full bg-slate-800">
                      <span
                        className="block h-full rounded-full bg-sky-400 transition-[width] duration-150"
                        style={{ width: `${point.value > 0 ? Math.max(2, ratio * 100) : 0}%` }}
                      />
                    </span>
                    <span className="shrink-0 text-[9px] font-semibold tabular-nums text-white">
                      {formatCategoryValue(point.value)}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
          <div className="mt-2 flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950 px-3 py-1.5 text-[8px] leading-4 text-slate-500">
            <span>{selected == null ? "Hover for preview · click to pin" : "Selection pinned · click another surface to change"}</span>
            {selected != null ? (
              <button
                type="button"
                className="text-sky-300 hover:text-white"
                onClick={(event) => {
                  event.stopPropagation();
                  setSelected(null);
                  setHovered(null);
                }}
              >
                Clear
              </button>
            ) : null}
          </div>
        </div>
      ) : isIntegritySeverityProfile && !expanded ? (
        <div className="mt-2 flex min-h-0 flex-1 flex-col overflow-hidden rounded-2xl border border-slate-800 bg-slate-950/50 p-3">
          <div className="mb-3 flex items-center justify-between text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">
            <span>Current alert counts</span>
            <span>
              {formatCount(
                sorted.reduce(
                  (sum, point) => sum + Math.max(0, point.value),
                  0,
                ),
              )}{" "}
              total
            </span>
          </div>

          <div className="grid flex-1 content-center gap-2.5">
            {sorted.map((point, index) => {
              const ratio = isPercentageCategory || isTrustIntelligenceDistribution
                ? categoricalDistributionShare(points, point.value)
                : Math.abs(point.value) / max;
              return (
                <div
                  key={`${point.label}-${index}`}
                  className="grid grid-cols-[64px_1fr_auto] items-center gap-2"
                >
                  <div className="text-xs font-medium text-slate-300">
                    {point.label}
                  </div>
                  <div className="h-1.5 overflow-hidden rounded-full bg-slate-800">
                    <div
                      className="h-full rounded-full bg-sky-400"
                      style={{
                        width:
                          point.value > 0
                            ? `${Math.max(3, ratio * 100)}%`
                            : 0,
                      }}
                    />
                  </div>
                  <div className="min-w-[40px] text-right text-xs font-semibold text-white">
                    {formatCount(point.value)}
                  </div>
                </div>
              );
            })}
          </div>

          <div className="mt-3 rounded-xl border border-slate-800 bg-slate-950 px-3 py-2 text-[9px] leading-4 text-slate-500">
            Zero values are displayed exactly as emitted by the canonical
            Integrity Monitor; this profile does not infer hidden alerts.
          </div>
        </div>
      ) : (
        <>
          {!isComplianceInteractiveProfile ? (
            <AnalyticalDetailStrip output={output} points={points} />
          ) : null}

          <div
            className={`mt-2 flex min-h-0 flex-1 flex-col gap-1.5 py-1 ${
              isComplianceEvidenceClassProfile && !expanded
                ? "overflow-y-auto pr-1"
                : "overflow-hidden"
            }`}
            onClick={
              isComplianceInteractiveProfile || isReputationInteractiveProfile
                ? (event) => {
                    if (event.target !== event.currentTarget) return;
                    event.stopPropagation();
                    setSelected(null);
                    setHovered(null);
                  }
                : undefined
            }
          >
            {sorted.map((point, index) => {
              const ratio = isPercentageCategory || isTrustIntelligenceDistribution
                ? categoricalDistributionShare(points, point.value)
                : Math.abs(point.value) / max;
              const active = displayedHoverIndex === index;

              if (isComplianceInteractiveProfile) {
                return (
                  <button
                    key={`${point.label}-${index}`}
                    type="button"
                    className={`grid grid-cols-[minmax(110px,0.55fr)_1fr_auto] items-center gap-3 rounded-xl px-2 py-1.5 text-left transition-colors ${
                      active ? "bg-white/5" : "hover:bg-white/5"
                    }`}
                    onMouseEnter={() => {
                      if (selected === null) setHovered(index);
                    }}
                    onMouseLeave={() => {
                      if (selected === null) setHovered(null);
                    }}
                    onClick={(event) => {
                      event.stopPropagation();
                      setSelected(index);
                      setHovered(null);
                    }}
                  >
                    <span className="truncate text-xs font-medium text-slate-300">
                      {point.label}
                    </span>
                    <span className="h-2 overflow-hidden rounded-full bg-slate-800">
                      <span
                        className="block h-full rounded-full bg-sky-400"
                        style={{ width: `${Math.max(2, ratio * 100)}%` }}
                      />
                    </span>
                    <span className="text-right text-xs font-semibold tabular-nums text-white">
                      {formatCategoryValue(point.value)}
                    </span>
                  </button>
                );
              }

              return (
                <button
                  key={`${point.label}-${index}`}
                  type="button"
                  className={`grid w-full grid-cols-[minmax(110px,0.55fr)_1fr_auto] items-center gap-3 rounded-xl px-2 py-1.5 text-left transition-colors ${
                    active ? "bg-white/8 ring-1 ring-sky-500/25" : "hover:bg-white/5"
                  }`}
                  onMouseEnter={() => {
                    if (selected === null) setHovered(index);
                  }}
                  onMouseLeave={() => {
                    if (selected === null) setHovered(null);
                  }}
                  onClick={(event) => {
                    event.stopPropagation();
                    setSelected(index);
                    setHovered(null);
                  }}
                >
                  <span className="truncate text-xs font-medium text-slate-300">
                    {point.label}
                  </span>
                  <span className="h-2 overflow-hidden rounded-full bg-slate-800">
                    <span
                      className="block h-full rounded-full bg-sky-400"
                      style={{ width: `${Math.max(2, ratio * 100)}%` }}
                    />
                  </span>
                  <span className="text-right text-xs font-semibold tabular-nums text-white">
                    {formatCategoryValue(point.value)}
                  </span>
                </button>
              );
            })}
          </div>
          {isReputationInteractiveProfile ? (
            <div className="mt-2 flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950 px-3 py-1.5 text-[8px] leading-4 text-slate-500">
              <span>{selected == null ? "Hover for preview · click a category to pin" : "Selection pinned · click another category to change or empty graph space to clear"}</span>
              {selected != null ? (
                <button
                  type="button"
                  className="text-sky-300 hover:text-white"
                  onClick={(event) => {
                    event.stopPropagation();
                    setSelected(null);
                    setHovered(null);
                  }}
                >
                  Clear
                </button>
              ) : null}
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}

function DistributionChart({
  points,
  output,
  intelligence,
  onExpand,
  expanded = false,
}: {
  points: NumericPoint[];
  output: V2AnalyticalOutput;
  intelligence?: V2IntelligenceContext | null;
  onExpand?: () => void;
  expanded?: boolean;
}) {
  const [hovered, setHovered] = useState<number | null>(null);
  const max = Math.max(1, ...points.map((point) => point.value));
  const displayed = points.slice(0, 18);

  return (
    <div className={`relative ${expanded ? ANALYTICAL_EXPANDED_CARD_HEIGHT : ANALYTICAL_CARD_HEIGHT} flex min-w-0 cursor-zoom-in flex-col overflow-hidden rounded-3xl border border-slate-800 bg-[#030817] p-4 shadow-sm transition-shadow hover:shadow-xl sm:p-5 ${expanded ? "cursor-default" : ""}`}
      onClick={onExpand}
      onKeyDown={(event) => {
        if (!onExpand) return;
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onExpand();
        }
      }}
      role={onExpand ? "button" : undefined}
      tabIndex={onExpand ? 0 : undefined}
      aria-label={onExpand ? `Expand ${readableOutputLabel(output.label || output.key)} analytical visualization` : undefined}
    >
      <Tooltip
        percentagePoints={displayed}
        hover={
          hovered === null
            ? null
            : {
                label: displayed[hovered].label,
                value: displayed[hovered].value,
                output,
                insight: findInsight(intelligence, output.key),
              }
        }
      />
      <div className="flex items-end justify-between gap-3 px-2 pb-4">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">Distribution view</div>
          <div className="mt-1 text-sm font-semibold text-white">{readableOutputLabel(output.label || output.key)}</div>
        </div>
        <div className="text-right text-[10px] uppercase tracking-[0.16em] text-slate-500">{expanded ? "Expanded view · " : "Canonical bins · "}{formatCount(displayed.length)} shown / {formatCount(points.length)} total{!expanded ? " · click to expand" : ""}</div>
      </div>
      <AnalyticalDetailStrip output={output} points={points} />
      <div className={`${expanded ? "h-[520px]" : "h-[260px]"} w-full overflow-hidden rounded-2xl border border-slate-800 bg-slate-950/50 px-3 py-4`}>
        <div className="flex h-full items-end gap-1">
          {displayed.map((point, index) => (
          <div key={`${point.label}-${index}`} className="flex h-full min-w-0 flex-1 flex-col justify-end" onMouseEnter={() => setHovered(index)} onMouseLeave={() => setHovered(null)}>
            <div className="relative flex h-full min-w-0 flex-1 flex-col justify-end">
              <div
                className="w-full rounded-t-md bg-violet-400 transition-[height,opacity] duration-150"
                style={{ height: `${Math.max(3, (point.value / max) * 88)}%`, opacity: hovered === index ? 1 : 0.78 }}
                title={`${point.label}: ${formatPlotValue(output, point.value)}`}
              />
              {(displayed.length <= 12 || hovered === index) ? (
                <div className="pointer-events-none absolute bottom-full left-1/2 mb-1 -translate-x-1/2 whitespace-nowrap text-[9px] font-semibold text-slate-300">
                  {formatPlotValue(output, point.value)}
                </div>
              ) : null}
            </div>
          </div>
          ))}
        </div>
      </div>
    </div>
  );
}


type RelationshipGraphNode = {
  id: string;
  type: string;
  label: string;
  details?: UnknownRecord | null;
};

type RelationshipGraphEdge = {
  id?: string;
  source: string;
  target: string;
  relationship?: string;
  label?: string;
  evidence_type?: string;
  explicit?: boolean;
  details?: UnknownRecord | null;
};

function relationshipGraphData(value: unknown): {
  nodes: RelationshipGraphNode[];
  edges: RelationshipGraphEdge[];
} {
  if (!isRecord(value)) return { nodes: [], edges: [] };

  const nodes = Array.isArray(value.nodes)
    ? value.nodes.flatMap((item): RelationshipGraphNode[] => {
        if (!isRecord(item)) return [];
        const id = typeof item.id === "string" ? item.id.trim() : "";
        const type = typeof item.type === "string" ? item.type.trim() : "NODE";
        const label = typeof item.label === "string" ? item.label.trim() : id;
        if (!id || !label) return [];
        return [{
          id,
          type,
          label,
          details: isRecord(item.details) ? item.details : null,
        }];
      })
    : [];

  const edges = Array.isArray(value.edges)
    ? value.edges.flatMap((item): RelationshipGraphEdge[] => {
        if (!isRecord(item)) return [];
        const source = typeof item.source === "string" ? item.source.trim() : "";
        const target = typeof item.target === "string" ? item.target.trim() : "";
        if (!source || !target) return [];
        return [{
          id: typeof item.id === "string" ? item.id : undefined,
          source,
          target,
          relationship: typeof item.relationship === "string" ? item.relationship : undefined,
          label: typeof item.label === "string" ? item.label : undefined,
          evidence_type: typeof item.evidence_type === "string" ? item.evidence_type : undefined,
          explicit: item.explicit !== false,
          details: isRecord(item.details) ? item.details : null,
        }];
      })
    : [];

  return { nodes, edges };
}

function hasRenderableRelationshipGraph(value: unknown): boolean {
  const { nodes, edges } = relationshipGraphData(value);
  if (!edges.length) return false;

  const nodeIds = new Set(nodes.map((node) => node.id));
  return edges.some(
    (edge) => nodeIds.has(edge.source) && nodeIds.has(edge.target),
  );
}

function compactRelationshipLabel(value: string): string {
  const normalized = normalizedKey(value);
  const labels: Record<string, string> = {
    account_to_provider: "Account → Provider",
    account_to_platform: "Account → Platform",
    account_to_environment: "Account → Environment",
    subject_to_account: "Subject → Account",
    subject_to_authentication: "Subject → Authentication",
    authentication_to_account: "Authentication → Account",
    required_dependency: "Required dependency",
    supporting_dependency: "Supporting dependency",
    registry_contains_evidence: "Registry → Evidence",
    audit_records_evidence: "Audit → Evidence",
    governance_oversees_audit: "Governance → Audit",
    registry_audit_boundary: "Registry → Audit",
    verification_evidence: "Verification → Evidence",
    evidence_supports_account_context: "Evidence → Account context",
    evidence_supports_access_controls: "Evidence → Access controls",
    evidence_supports_provider_context: "Evidence → Provider context",
    evidence_supports_operational_monitoring: "Evidence → Operations",
    evidence_supports_account_controls: "Evidence → Account controls",
    evidence_supports_system_controls: "Evidence → System controls",
    contextual_input: "Contextual input",
    bounded_verification_context: "Bounded verification context",
    required: "Required",
    supporting: "Supporting",
  };
  return labels[normalized] ?? readableOutputLabel(value);
}

type RelationshipLabelPlacement = {
  x: number;
  y: number;
  width: number;
  height: number;
  label: string;
};

function relationshipLabelPlacements(
  edges: RelationshipGraphEdge[],
  positions: Map<string, { x: number; y: number }>,
  width: number,
  height: number,
): Map<string, RelationshipLabelPlacement> {
  const placements = new Map<string, RelationshipLabelPlacement>();
  const occupied: Array<{ x: number; y: number; width: number; height: number }> = [];
  const candidates = [
    0.26, 0.34, 0.42, 0.50, 0.58, 0.66, 0.74,
  ];
  const perpendicularOffsets = [-84, -60, -36, -12, 12, 36, 60, 84];
  const left = 8;
  const right = width - 8;
  const top = 12;
  const bottom = height - 12;

  const overlaps = (candidate: { x: number; y: number; width: number; height: number }) =>
    occupied.some((item) =>
      Math.abs(candidate.x - item.x) < (candidate.width + item.width) / 2 + 6 &&
      Math.abs(candidate.y - item.y) < (candidate.height + item.height) / 2 + 6,
    );

  edges.forEach((edge, edgeIndex) => {
    const source = positions.get(edge.source);
    const target = positions.get(edge.target);
    if (!source || !target) return;

    const label = compactRelationshipLabel(edge.label || edge.relationship || "explicit relation");
    const labelWidth = Math.max(92, Math.min(148, 22 + label.length * 4.7));
    const labelHeight = 20;
    const dx = target.x - source.x;
    const dy = target.y - source.y;
    const length = Math.sqrt(dx * dx + dy * dy) || 1;
    const perpendicularX = -dy / length;
    const perpendicularY = dx / length;

    let chosen: RelationshipLabelPlacement | null = null;

    for (const t of candidates) {
      const baseX = source.x + dx * t;
      const baseY = source.y + dy * t;
      const orderedOffsets = perpendicularOffsets
        .map((offset) => ({ offset, distance: Math.abs(offset) + Math.abs((edgeIndex % 3) - 1) * 6 }))
        .sort((a, b) => a.distance - b.distance)
        .map((item) => item.offset);

      for (const offset of orderedOffsets) {
        const candidate: RelationshipLabelPlacement = {
          x: Math.max(left + labelWidth / 2, Math.min(right - labelWidth / 2, baseX + perpendicularX * offset)),
          y: Math.max(top + labelHeight / 2, Math.min(bottom - labelHeight / 2, baseY + perpendicularY * offset)),
          width: labelWidth,
          height: labelHeight,
          label,
        };
        if (!overlaps(candidate)) {
          chosen = candidate;
          break;
        }
      }
      if (chosen) break;
    }

    if (!chosen) {
      const t = 0.5;
      chosen = {
        x: Math.max(left + labelWidth / 2, Math.min(right - labelWidth / 2, source.x + dx * t)),
        y: Math.max(top + labelHeight / 2, Math.min(bottom - labelHeight / 2, source.y + dy * t)),
        width: labelWidth,
        height: labelHeight,
        label,
      };
    }

    occupied.push(chosen);
    placements.set(`${edge.id ?? `${edge.source}-${edge.target}`}-${edgeIndex}`, chosen);
  });

  return placements;
}

function integrityRelationshipLabelPlacements(
  edges: RelationshipGraphEdge[],
  positions: Map<string, { x: number; y: number }>,
  width: number,
  height: number,
): Map<string, RelationshipLabelPlacement> {
  const placements = new Map<string, RelationshipLabelPlacement>();

  const offsetByPair: Record<string, { t: number; offset: number }> = {
    "registry->provenance": { t: 0.44, offset: -20 },
    "registry->hash": { t: 0.44, offset: 20 },
    "registry->scan": { t: 0.50, offset: -24 },
    "provenance->scan": { t: 0.56, offset: -20 },
    "hash->scan": { t: 0.56, offset: 20 },
    "scan->alerts": { t: 0.50, offset: -20 },
    "alerts->tvs": { t: 0.50, offset: -20 },
  };

  edges.forEach((edge, edgeIndex) => {
    const source = positions.get(edge.source);
    const target = positions.get(edge.target);
    if (!source || !target) return;

    const label = compactRelationshipLabel(edge.label || edge.relationship || "explicit relation");
    const labelWidth = Math.max(78, Math.min(126, 16 + label.length * 4));
    const labelHeight = 18;
    const dx = target.x - source.x;
    const dy = target.y - source.y;
    const length = Math.sqrt(dx * dx + dy * dy) || 1;
    const perpendicularX = -dy / length;
    const perpendicularY = dx / length;
    const rule = offsetByPair[`${edge.source}->${edge.target}`] ?? {
      t: 0.5,
      offset: edgeIndex % 2 === 0 ? -18 : 18,
    };

    const baseX = source.x + dx * rule.t;
    const baseY = source.y + dy * rule.t;

    const x = Math.max(
      8 + labelWidth / 2,
      Math.min(width - 8 - labelWidth / 2, baseX + perpendicularX * rule.offset),
    );
    const y = Math.max(
      10 + labelHeight / 2,
      Math.min(height - 10 - labelHeight / 2, baseY + perpendicularY * rule.offset),
    );

    placements.set(`${edge.id ?? `${edge.source}-${edge.target}`}-${edgeIndex}`, {
      x, y, width: labelWidth, height: labelHeight, label,
    });
  });

  return placements;
}


function RelationshipGraphVisualization({
  output,
  onExpand,
  expanded = false,
}: {
  output: V2AnalyticalOutput;
  onExpand?: () => void;
  expanded?: boolean;
}) {
  const { nodes, edges } = relationshipGraphData(output.value);
  const normalizedOutputKey = normalizedKey(output.key);
  const isDueDiligenceDependencyGraph =
    normalizedOutputKey === "due_diligence_dependency_graph";
  const isTransparencyVisibilityGraph =
    normalizedOutputKey === "transparency_visibility_graph";
  const isIntegrityControlGraph =
    normalizedOutputKey === "integrity_control_graph";
  const isComplianceControlGraph =
    normalizedOutputKey === "compliance_control_graph";
  const isReputationRelationshipGraph =
    normalizedOutputKey === "reputation_relationship_graph";
  const isTrustIntelligenceDependencyGraph =
    normalizedOutputKey === "trust_intelligence_dependency_graph";
  const isDetailRelationshipGraph =
    isIntegrityControlGraph ||
    isComplianceControlGraph ||
    isReputationRelationshipGraph ||
    isTrustIntelligenceDependencyGraph;

  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null);
  // Selection is explicit: a node becomes pinned only after a click.
  // Integrity retains its existing first-node fallback in the details panel;
  // Compliance starts empty so clicking blank canvas clears the detail state.
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);

  const detailWidth = expanded ? 470 : 320;
  const width = expanded ? 1180 : 960;
  const height = expanded
    ? isReputationRelationshipGraph
      ? 840
      : isTrustIntelligenceDependencyGraph
        ? 520
        : 760
    : isReputationRelationshipGraph
      ? 430
      : isTrustIntelligenceDependencyGraph
        ? 360
        : 300;
  const graphCanvasWidth = isDetailRelationshipGraph
    ? Math.max(430, width - detailWidth)
    : width;
  const marginX = expanded ? 62 : 36;
  const marginY = expanded ? 72 : 44;
  const usableWidth = graphCanvasWidth - marginX * 2;
  const usableHeight = height - marginY * 2;

  const layerOrder = isTransparencyVisibilityGraph
    ? ["REGISTRY", "EVIDENCE", "AUDIT", "GOVERNANCE", "VERIFICATION", "ACCOUNT"]
    : isDueDiligenceDependencyGraph
      ? ["DUE_DILIGENCE", "PILLAR"]
      : isIntegrityControlGraph
        ? ["EVIDENCE_REGISTRY", "INTEGRITY_CONTROL", "INTEGRITY_MONITOR", "INTEGRITY_FINDINGS", "TVS"]
        : isComplianceControlGraph
          ? ["CLAIM_EVIDENCE", "ACCOUNT_CONTEXT", "ACCESS_CONTROL", "PROVIDER_CONTEXT", "OPERATIONAL_CONTROLS", "ACCOUNT_CONTROLS", "SYSTEM_CONTROLS", "COMPLIANCE_BOUNDARY", "TVS"]
          : isReputationRelationshipGraph
            ? ["REPUTATION_CLAIM", "REVIEW", "REFERENCE", "COUNTERPARTY_RECORD", "EXTERNAL_VALIDATION", "SOURCE", "RELATIONSHIP", "IDENTITY"]
            : isTrustIntelligenceDependencyGraph
              ? ["SYNTHESIS", "PILLAR"]
              : ["SUBJECT", "USER", "AUTHENTICATION", "ACCOUNT", "PROVIDER", "PLATFORM", "ENVIRONMENT"];

  const layerMap = new Map<string, RelationshipGraphNode[]>();
  for (const node of nodes) {
    const normalizedType = String(node.type || "NODE").trim().toUpperCase();
    let canonicalLayer = "OTHER";
    if (isTransparencyVisibilityGraph) {
      canonicalLayer = layerOrder.includes(normalizedType) ? normalizedType : "OTHER";
    } else if (isDueDiligenceDependencyGraph) {
      canonicalLayer = normalizedType === "DUE_DILIGENCE" ? "DUE_DILIGENCE" : "PILLAR";
    } else if (isDetailRelationshipGraph) {
      canonicalLayer = layerOrder.includes(normalizedType) ? normalizedType : "OTHER";
    } else {
      canonicalLayer = layerOrder.includes(normalizedType) ? normalizedType : "OTHER";
    }
    const bucket = layerMap.get(canonicalLayer) ?? [];
    bucket.push(node);
    layerMap.set(canonicalLayer, bucket);
  }

  const orderedLayers = [
    ...layerOrder.filter((layer) => layerMap.has(layer)),
    ...(layerMap.has("OTHER") ? ["OTHER"] : []),
  ];

  const positions = new Map<string, { x: number; y: number }>();

  if (isIntegrityControlGraph) {
    const integrityPositions: Record<string, { x: number; y: number }> = {
      registry: { x: Math.round(marginX + usableWidth * 0.06), y: Math.round(height * 0.50) },
      provenance: { x: Math.round(marginX + usableWidth * 0.30), y: Math.round(height * 0.22) },
      hash: { x: Math.round(marginX + usableWidth * 0.30), y: Math.round(height * 0.78) },
      scan: { x: Math.round(marginX + usableWidth * 0.55), y: Math.round(height * 0.50) },
      alerts: { x: Math.round(marginX + usableWidth * 0.76), y: Math.round(height * 0.50) },
      tvs: { x: Math.round(marginX + usableWidth * 0.94), y: Math.round(height * 0.50) },
    };
    nodes.forEach((node) => {
      positions.set(node.id, integrityPositions[node.id] ?? {
        x: Math.round(marginX + usableWidth * 0.50),
        y: Math.round(height * 0.50),
      });
    });
  } else if (isComplianceControlGraph) {
    const compliancePositions: Record<string, { x: number; y: number }> = {
      claim_evidence: { x: Math.round(marginX + usableWidth * 0.06), y: Math.round(height * 0.50) },
      account_context: { x: Math.round(marginX + usableWidth * 0.26), y: Math.round(height * 0.19) },
      authentication_access: { x: Math.round(marginX + usableWidth * 0.26), y: Math.round(height * 0.50) },
      provider_context: { x: Math.round(marginX + usableWidth * 0.26), y: Math.round(height * 0.81) },
      operational_monitoring: { x: Math.round(marginX + usableWidth * 0.50), y: Math.round(height * 0.17) },
      account_controls: { x: Math.round(marginX + usableWidth * 0.50), y: Math.round(height * 0.50) },
      system_controls: { x: Math.round(marginX + usableWidth * 0.50), y: Math.round(height * 0.83) },
      regulatory_boundary: { x: Math.round(marginX + usableWidth * 0.77), y: Math.round(height * 0.50) },
      tvs: { x: Math.round(marginX + usableWidth * 0.95), y: Math.round(height * 0.50) },
    };
    nodes.forEach((node) => {
      positions.set(node.id, compliancePositions[node.id] ?? {
        x: Math.round(marginX + usableWidth * 0.50),
        y: Math.round(height * 0.50),
      });
    });
  } else if (isTrustIntelligenceDependencyGraph) {
    const degreeByNode = new Map<string, number>();
    edges.forEach((edge) => {
      degreeByNode.set(edge.source, (degreeByNode.get(edge.source) ?? 0) + 1);
      degreeByNode.set(edge.target, (degreeByNode.get(edge.target) ?? 0) + 1);
    });
    const semanticCenter = nodes.find((node) => {
      const haystack = [node.id, node.type, node.label]
        .map((value) => String(value ?? "").trim().toUpperCase())
        .join(" ");
      return haystack.includes("TRUST_INTELLIGENCE") ||
        haystack.includes("TRUST INTELLIGENCE") ||
        haystack.includes("SYNTHESIS");
    });
    const center = semanticCenter ?? [...nodes].sort(
      (a, b) => (degreeByNode.get(b.id) ?? 0) - (degreeByNode.get(a.id) ?? 0),
    )[0];
    const pillarNodes = nodes.filter((node) => node.id !== center?.id);

    if (center) {
      // Keep the Trust Intelligence synthesis node safely inside the compact
      // SVG viewport. The graph uses the same presentation scale as other
      // analytical surfaces instead of an oversized relationship canvas.
      positions.set(center.id, {
        x: Math.round(marginX + usableWidth * 0.50),
        y: Math.round(height * 0.50),
      });
    }

    // Deterministic compact topology: five dependencies on the upper lane
    // and six on the lower lane, with Trust Intelligence centered between
    // them. The row positions are inset so node circles and labels stay
    // fully inside the graph viewport.
    const topRow = pillarNodes.slice(0, Math.min(5, pillarNodes.length));
    const bottomRow = pillarNodes.slice(topRow.length);
    const assignRow = (row: RelationshipGraphNode[], yRatio: number, xStart: number, xEnd: number) => {
      if (!row.length) return;
      row.forEach((node, index) => {
        const ratio = row.length === 1
          ? 0.5
          : index / Math.max(1, row.length - 1);
        positions.set(node.id, {
          x: Math.round(marginX + usableWidth * (xStart + ratio * (xEnd - xStart))),
          y: Math.round(height * yRatio),
        });
      });
    };

    // Keep both rows clearly inside the compact graph viewport. The rows are
    // intentionally inset from the top/bottom boundaries so the full node
    // circles and labels remain visible inside the graph frame.
    assignRow(topRow, 0.24, 0.11, 0.89);
    assignRow(bottomRow, 0.76, 0.11, 0.89);
  } else if (isReputationRelationshipGraph) {
    const assignAt = (node: RelationshipGraphNode, xRatio: number, yRatio: number) => {
      positions.set(node.id, {
        x: Math.round(marginX + usableWidth * xRatio),
        y: Math.round(height * yRatio),
      });
    };
    const placeGroup = (group: RelationshipGraphNode[], xRatio: number, yStart = 0.34, yEnd = 0.78) => {
      if (!group.length) return;
      if (group.length === 1) {
        assignAt(group[0], xRatio, 0.56);
        return;
      }
      group.forEach((node, index) => {
        const yRatio = yStart + (index / Math.max(1, group.length - 1)) * (yEnd - yStart);
        assignAt(node, xRatio, yRatio);
      });
    };
    const byType = (type: string) =>
      nodes.filter((node) => String(node.type || "").trim().toUpperCase() === type);
    const reputationClaimNodes = byType("REPUTATION_CLAIM");
    const reviewNodes = byType("REVIEW");
    const referenceNodes = byType("REFERENCE");
    const counterpartyNodes = byType("COUNTERPARTY_RECORD");
    const externalValidationNodes = byType("EXTERNAL_VALIDATION");
    const sourceNodes = byType("SOURCE");
    const relationshipNodes = nodes.filter((node) =>
      ["RELATIONSHIP", "IDENTITY"].includes(String(node.type || "").trim().toUpperCase()),
    );
    const placed = new Set<string>();

    // Keep the graph topology visually orthogonal. The central evidence chain
    // gets its own horizontal lane, while review/source pairs occupy upper
    // and lower lanes. This prevents labels from colliding at identical
    // coordinates while preserving the explicit relationship geometry.
    placeGroup(reputationClaimNodes, 0.10, 0.51, 0.51);
    placeGroup(referenceNodes, 0.34, 0.51, 0.51);
    placeGroup(counterpartyNodes, 0.58, 0.51, 0.51);
    placeGroup(externalValidationNodes, 0.82, 0.51, 0.51);

    reviewNodes.forEach((node, index) => {
      assignAt(node, index % 2 === 0 ? 0.26 : 0.64, index % 2 === 0 ? 0.26 : 0.76);
      placed.add(node.id);
    });
    sourceNodes.forEach((node, index) => {
      const sourceAnchors = [0.26, 0.64, 0.91];
      assignAt(node, sourceAnchors[index % sourceAnchors.length], index % 2 === 0 ? 0.26 : 0.76);
      placed.add(node.id);
    });

    [reputationClaimNodes, referenceNodes, counterpartyNodes, externalValidationNodes]
      .flat()
      .forEach((node) => placed.add(node.id));

    relationshipNodes.forEach((node, index) => {
      assignAt(node, 0.50, index % 2 === 0 ? 0.34 : 0.68);
      placed.add(node.id);
    });

    const unplaced = nodes.filter((node) => !placed.has(node.id));
    unplaced.forEach((node, index) => assignAt(node, 0.18 + (index * 0.12), 0.88));
  } else {
    orderedLayers.forEach((layer, columnIndex) => {
      const members = layerMap.get(layer) ?? [];
      const x = marginX + (columnIndex / Math.max(1, orderedLayers.length - 1)) * usableWidth;
      members.forEach((node, rowIndex) => {
        const spacing = members.length === 1 ? usableHeight / 2 : usableHeight / Math.max(1, members.length - 1);
        const y = marginY + (members.length === 1 ? usableHeight / 2 : rowIndex * spacing);
        positions.set(node.id, { x, y });
      });
    });
  }

  const visibleEdges = edges.filter(
    (edge) => positions.has(edge.source) && positions.has(edge.target),
  );

  const edgeLabelPositions = useMemo(
    () =>
      isDetailRelationshipGraph
        ? new Map<string, RelationshipLabelPlacement>()
        : relationshipLabelPlacements(
            visibleEdges,
            positions,
            graphCanvasWidth,
            height,
          ),
    [visibleEdges, positions, graphCanvasWidth, height, isDetailRelationshipGraph],
  );

  const hoveredNode = nodes.find((node) => node.id === hoveredNodeId) ?? null;
  const selectedNode = nodes.find((node) => node.id === selectedNodeId) ?? null;
  // Once a node is clicked, its details are pinned. Hover must never replace a
  // pinned selection; only another node click or an explicit empty-space click
  // may change/clear the selected node. Before the first click, hover remains
  // available as the transient inspection state.
  const detailNode = selectedNode ?? (selectedNodeId === null ? hoveredNode : null);
  const detailNodeId = detailNode ? detailNode.id : "";

  const detailEdges = detailNode
    ? visibleEdges.filter(
        (edge) => edge.source === detailNode.id || edge.target === detailNode.id,
      )
    : [];

  const nodeDisplayName = (node: RelationshipGraphNode): string => {
    const explicit = String(node.label || "").trim();
    return explicit || readableOutputLabel(node.type || node.id);
  };

  const nodeTypeLabel = (node: RelationshipGraphNode): string =>
    readableOutputLabel(node.type || "NODE");

  const nodeDetailEntries = detailNode?.details
    ? Object.entries(detailNode.details).filter(
        ([, value]) => value != null && String(value).trim() !== "",
      )
    : [];

  const integrityNodeText: Record<string, string> = {
    registry: "REGISTRY",
    provenance: "PROVENANCE",
    hash: "HASH",
    scan: "MONITOR",
    alerts: "FINDINGS",
    tvs: "TVS",
  };

  const complianceNodeText: Record<string, string> = {
    claim_evidence: "EVIDENCE",
    account_context: "ACCOUNT",
    authentication_access: "ACCESS",
    provider_context: "PROVIDER",
    operational_monitoring: "OPS",
    account_controls: "ACCOUNT",
    system_controls: "SYSTEM",
    regulatory_boundary: "BOUNDARY",
    tvs: "TVS",
  };

  const renderGraphNode = (node: RelationshipGraphNode) => {
    const position = positions.get(node.id);
    if (!position) return null;

    const active =
      node.id === hoveredNodeId || node.id === selectedNodeId;

    const reputationNodeText: Record<string, string> = {
      REPUTATION_CLAIM: "CLAIM",
      REVIEW: "REVIEW",
      REFERENCE: "REF",
      COUNTERPARTY_RECORD: "CP",
      EXTERNAL_VALIDATION: "EXT",
      SOURCE: "SOURCE",
      RELATIONSHIP: "REL",
      IDENTITY: "ID",
    };
    const trustIntelligenceNodeText: Record<string, string> = {
      SYNTHESIS: "TRUST INTELLIGENCE",
      IDENTITY: "IDENTITY",
      INFRASTRUCTURE: "INFRASTRUCTURE",
      INFRASTRUCT: "INFRASTRUCTURE",
      FINANCIAL: "FINANCIAL",
      TRADING: "TRADING",
      RISK: "RISK",
      GOVERNANCE: "GOVERNANCE",
      DUE_DILIGENCE: "DUE DILIGENCE",
      TRANSPARENCY: "TRANSPARENCY",
      INTEGRITY: "INTEGRITY",
      COMPLIANCE: "COMPLIANCE",
      REPUTATION: "REPUTATION",
    };
    const trustIntelligenceKey = [node.id, node.type, node.label]
      .map((value) => String(value ?? "").trim().toUpperCase())
      .find((value) => Object.prototype.hasOwnProperty.call(trustIntelligenceNodeText, value));

    const shortText = isIntegrityControlGraph
      ? integrityNodeText[node.id] ?? readableOutputLabel(node.type).slice(0, 12)
      : isComplianceControlGraph
        ? complianceNodeText[node.id] ?? readableOutputLabel(node.type).slice(0, 11)
        : isReputationRelationshipGraph
          ? reputationNodeText[String(node.type || "").trim().toUpperCase()] ?? readableOutputLabel(node.type).slice(0, 14)
          : isTrustIntelligenceDependencyGraph
            ? (trustIntelligenceKey ? trustIntelligenceNodeText[trustIntelligenceKey] : readableOutputLabel(node.label || node.type || node.id))
            : readableOutputLabel(node.type).slice(0, 15);

    const radius = isReputationRelationshipGraph
      ? active
        ? expanded ? 44 : 38
        : expanded ? 39 : 33
      : isTrustIntelligenceDependencyGraph
        ? active
          ? expanded ? 42 : 36
          : expanded ? 38 : 34
        : isDetailRelationshipGraph
          ? active
            ? expanded ? 38 : 32
            : expanded ? 34 : 28
          : active ? 30 : 27;

    return (
      <g
        key={node.id}
        transform={`translate(${position.x},${position.y})`}
        className="cursor-pointer"
        onMouseEnter={() => {
          if (selectedNodeId === null) setHoveredNodeId(node.id);
        }}
        onMouseLeave={() => {
          if (selectedNodeId === null) setHoveredNodeId(null);
        }}
        onClick={(event) => {
          event.stopPropagation();
          setSelectedNodeId(node.id);
          setHoveredNodeId(null);
        }}
      >
        <circle
          r={radius}
          className={
            active
              ? "fill-indigo-400 stroke-indigo-100"
              : "fill-slate-800 stroke-slate-500"
          }
          strokeWidth={active ? 3 : 2}
        />
        <text
          textAnchor="middle"
          className={
            expanded
              ? isReputationRelationshipGraph
                ? "fill-white text-[13px] font-semibold"
                : "fill-white text-[11px] font-semibold"
              : isReputationRelationshipGraph
                ? "fill-white text-[12px] font-bold"
                : "fill-white text-[9px] font-semibold"
          }
          fontSize={
            isTrustIntelligenceDependencyGraph
              ? expanded
                ? shortText === "TRUST INTELLIGENCE" ? 7.4 : shortText.length > 12 ? 7.4 : 9.2
                : shortText === "TRUST INTELLIGENCE" ? 6.7 : shortText.length > 12 ? 6.5 : shortText.length > 8 ? 7.2 : 8.4
              : undefined
          }
        >
          {isTrustIntelligenceDependencyGraph ? (() => {
            const tiLabelLines: Record<string, string[]> = {
              INFRASTRUCTURE: ["INFRASTRUCTURE"],
              "DUE DILIGENCE": ["DUE", "DILIGENCE"],
              TRANSPARENCY: ["TRANSPARENCY"],
              "TRUST INTELLIGENCE": ["TRUST", "INTELLIGENCE"],
            };
            const lines = tiLabelLines[shortText] ?? [shortText];
            return lines.map((line, index) => (
              <tspan
                key={`${node.id}-label-${index}`}
                x="0"
                dy={lines.length === 1 ? 3 : index === 0 ? -3.5 : 10}
              >
                {line}
              </tspan>
            ));
          })() : (
            <tspan x="0" dy={3}>{shortText}</tspan>
          )}
        </text>
        <title>{`${nodeDisplayName(node)} · ${nodeTypeLabel(node)}`}</title>
      </g>
    );
  };

  if (!nodes.length || !visibleEdges.length) return null;

  return (
    <div
      className={`relative ${
        expanded
          ? isReputationRelationshipGraph
            ? "h-[min(84vh,860px)] min-h-[680px]"
            : ANALYTICAL_EXPANDED_CARD_HEIGHT
          : isComplianceControlGraph
            ? "h-[410px] min-h-[410px]"
            : isReputationRelationshipGraph
              ? "h-[430px] min-h-[430px]"
              : isTrustIntelligenceDependencyGraph
                ? "h-[420px] min-h-[420px]"
                : ANALYTICAL_CARD_HEIGHT
      } flex min-w-0 flex-col overflow-hidden rounded-3xl border border-slate-800 bg-[#030817] p-4 shadow-sm transition-shadow hover:shadow-xl sm:p-5 ${
        onExpand && !expanded ? "cursor-zoom-in" : ""
      }`}
      onClick={(event) => {
        if (event.target === event.currentTarget) onExpand?.();
      }}
      onKeyDown={(event) => {
        if (!onExpand) return;
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onExpand();
        }
      }}
      role={onExpand ? "button" : undefined}
      tabIndex={onExpand ? 0 : undefined}
      aria-label={
        onExpand
          ? `Expand ${readableOutputLabel(output.label || output.key)} relationship graph`
          : undefined
      }
    >
      <div className="flex min-w-0 flex-wrap items-end justify-between gap-3 px-2 pb-3">
        <div className="min-w-0">
          <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">
            Relationship graph
          </div>
          <div className="mt-1 break-words text-sm font-semibold text-white">
            {readableOutputLabel(output.label || output.key)}
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <div className="text-right text-[10px] uppercase tracking-[0.16em] text-slate-500">
            {formatCount(nodes.length)} nodes · {formatCount(visibleEdges.length)} explicit edges
          </div>
          <ExpandVisualizationButton onExpand={onExpand} expanded={expanded} />
        </div>
      </div>

      {isDetailRelationshipGraph ? (
        <div
          className={`grid min-h-0 flex-1 overflow-hidden rounded-2xl border border-slate-800 bg-slate-950/60 ${
            expanded
              ? "grid-cols-[minmax(0,1fr)_420px]"
              : "grid-cols-[minmax(0,1fr)_315px]"
          }`}
        >
          <div
            className={`relative min-h-0 min-w-0 overflow-hidden border-r border-slate-800 bg-slate-950/40 ${isReputationRelationshipGraph ? "flex flex-col" : ""}`}
            onClick={(event) => {
              if (event.target === event.currentTarget) {
                event.stopPropagation();
                setSelectedNodeId(null);
                setHoveredNodeId(null);
                if (!expanded) onExpand?.();
              }
            }}
          >
            {isReputationRelationshipGraph ? (
              <div className="shrink-0 border-b border-slate-800 bg-slate-950 px-4 py-3">
                <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                  <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-200">
                    Reputation evidence topology
                  </div>
                  <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                    {formatCount(visibleEdges.length)} explicit edges · {formatCount(nodes.length)} nodes
                  </div>
                </div>
                <div className="mt-1 text-[11px] leading-5 text-slate-300">
                  Only explicitly represented evidence relationships are rendered. Source diversity is not treated as independence.
                </div>
              </div>
            ) : null}

            <div className="relative min-h-0 min-w-0 flex-1 overflow-hidden">
            <svg
              viewBox={`0 0 ${graphCanvasWidth} ${height}`}
              preserveAspectRatio="xMidYMid meet"
              className="block h-full w-full"
              role="img"
              aria-label={`${readableOutputLabel(output.label || output.key)} explicit relationship graph`}
              onClick={(event) => {
                if (event.target === event.currentTarget) {
                  event.stopPropagation();
                  setSelectedNodeId(null);
                  setHoveredNodeId(null);
                  if (!expanded) onExpand?.();
                }
              }}
            >
              {visibleEdges.map((edge, index) => {
                const source = positions.get(edge.source)!;
                const target = positions.get(edge.target)!;
                const dx = target.x - source.x;
                const dy = target.y - source.y;
                const length = Math.sqrt(dx * dx + dy * dy) || 1;
                const sourceNode = nodes.find((node) => node.id === edge.source);
                const targetNode = nodes.find((node) => node.id === edge.target);
                const sourceActive = sourceNode
                  ? sourceNode.id === hoveredNodeId || sourceNode.id === selectedNodeId
                  : false;
                const targetActive = targetNode
                  ? targetNode.id === hoveredNodeId || targetNode.id === selectedNodeId
                  : false;
                const sourceRadius = isReputationRelationshipGraph
                  ? sourceActive
                    ? expanded ? 44 : 38
                    : expanded ? 39 : 33
                  : isTrustIntelligenceDependencyGraph
                    ? (sourceActive ? (expanded ? 40 : 32) : (expanded ? 36 : 29))
                    : sourceActive
                      ? expanded ? 38 : 32
                      : expanded ? 34 : 28;
                const targetRadius = isReputationRelationshipGraph
                  ? targetActive
                    ? expanded ? 44 : 38
                    : expanded ? 39 : 33
                  : isTrustIntelligenceDependencyGraph
                    ? (targetActive ? (expanded ? 40 : 32) : (expanded ? 36 : 29))
                    : targetActive
                      ? expanded ? 38 : 32
                      : expanded ? 34 : 28;

                const startX = source.x + (dx / length) * sourceRadius;
                const startY = source.y + (dy / length) * sourceRadius;
                const endX = target.x - (dx / length) * targetRadius;
                const endY = target.y - (dy / length) * targetRadius;

                return (
                  <line
                    key={`${edge.id ?? `${edge.source}-${edge.target}`}-${index}`}
                    x1={startX}
                    y1={startY}
                    x2={endX}
                    y2={endY}
                    stroke="currentColor"
                    strokeWidth={expanded ? 3.25 : 2.75}
                    strokeDasharray={edge.explicit === false ? "6 6" : undefined}
                    className="pointer-events-none text-sky-300/90"
                  />
                );
              })}
              {nodes.map(renderGraphNode)}
            </svg>

            </div>

            {!isReputationRelationshipGraph && !isTrustIntelligenceDependencyGraph ? (
              <div className="pointer-events-none absolute left-3 top-3 max-w-[58%] rounded-xl border border-slate-700 bg-slate-950/95 px-3 py-2 text-[10px] leading-4 text-slate-300 shadow-lg">
                <div className="font-semibold text-slate-200">
                  {isComplianceControlGraph ? "Declared control topology" : "Canonical topology"}
                </div>
                <div>
                  {formatCount(visibleEdges.length)} edges · {formatCount(nodes.length)} nodes
                </div>
                <div>
                  {isComplianceControlGraph
                    ? "Edges express analytical/control dependencies, not legal compliance findings."
                    : "Relationships are rendered only from canonical explicit evidence."}
                </div>
              </div>
            ) : null}
          </div>

          <aside
            className="min-h-0 min-w-0 overflow-y-auto overscroll-contain bg-slate-950 p-4 text-white"
            aria-label="Canonical relationship graph details"
            onClick={(event) => event.stopPropagation()}
          >
            <div className={`${isReputationRelationshipGraph ? "text-[11px]" : "text-[10px]"} font-semibold uppercase tracking-[0.18em] text-slate-300`}>
              Canonical graph details
            </div>

            {detailNode ? (
              <div className="mt-3 space-y-4">
                <section className="rounded-2xl border border-slate-700 bg-slate-900/80 p-3">
                  <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-sky-300">
                    Selected node
                  </div>
                  <div className={`${isReputationRelationshipGraph ? "text-lg" : "text-base"} mt-1 break-words font-semibold leading-6 text-white`}>
                    {nodeDisplayName(detailNode)}
                  </div>
                  <div className={`${isReputationRelationshipGraph ? "text-[11px]" : "text-[10px]"} mt-1.5 uppercase tracking-[0.12em] text-slate-300`}>

                    {nodeTypeLabel(detailNode)}
                  </div>
                </section>

                <section>
                  <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-300">
                    Canonical node fields
                  </div>
                  {nodeDetailEntries.length ? (
                    <div className="mt-2 space-y-2">
                      {nodeDetailEntries.map(([key, value]) => (
                        <div
                          key={key}
                          className="rounded-xl border border-slate-800 bg-slate-900/70 px-3 py-2.5"
                        >
                          <div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-500">
                            {readableOutputLabel(key)}
                          </div>
                          <div className={`${isReputationRelationshipGraph ? "text-[13px]" : "text-[12px]"} mt-1 break-words leading-5 text-slate-100`}>

                            {formatVisualizationText(value) || "Not supplied"}
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="mt-2 rounded-xl border border-slate-800 bg-slate-900/60 px-3 py-3 text-[10px] leading-5 text-slate-400">
                      No additional structured node fields were emitted by the canonical graph output.
                    </div>
                  )}
                </section>

                <section>
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                      Explicit relationships
                    </div>
                    <div className="rounded-full border border-slate-700 px-2 py-0.5 text-[8px] font-semibold text-slate-400">
                      {formatCount(detailEdges.length)}
                    </div>
                  </div>
                  <div className="mt-2 space-y-2">
                    {detailEdges.map((edge, index) => {
                      const outgoing = edge.source === detailNode.id;
                      const relatedId = outgoing ? edge.target : edge.source;
                      const relatedNode = nodes.find((node) => node.id === relatedId);
                      return (
                        <button
                          key={`${edge.id ?? `${edge.source}-${edge.target}`}-${index}`}
                          type="button"
                          className="block w-full rounded-xl border border-slate-800 bg-slate-900/75 px-3 py-2.5 text-left transition-colors hover:border-sky-500/50 hover:bg-slate-800/80"
                          onClick={() => {
                            setSelectedNodeId(relatedId);
                            setHoveredNodeId(null);
                          }}
                        >
                          <div className="text-[10px] font-semibold leading-4 text-white">
                            {outgoing ? "→" : "←"}{" "}
                            {relatedNode ? nodeDisplayName(relatedNode) : readableOutputLabel(relatedId)}
                          </div>
                          <div className="mt-1 text-[9px] font-semibold uppercase tracking-[0.1em] text-sky-300">
                            {compactRelationshipLabel(edge.label || edge.relationship || "explicit relation")}
                          </div>
                          {edge.details && Object.entries(edge.details).length ? (
                            <div className="mt-1 break-words text-[9px] leading-4 text-slate-400">
                              {Object.entries(edge.details)
                                .map(([key, value]) =>
                                  `${readableOutputLabel(key)}: ${formatVisualizationText(value)}`,
                                )
                                .join(" · ")}
                            </div>
                          ) : null}
                        </button>
                      );
                    })}
                  </div>
                </section>

                <section>
                  <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                    Graph node register
                  </div>
                  <div className="mt-2 space-y-1.5">
                    {nodes.map((node) => {
                      const active = node.id === detailNode.id;
                      const summaryEntries = node.details
                        ? Object.entries(node.details)
                            .filter(([, value]) => value != null && String(value).trim() !== "")
                            .slice(0, 3)
                        : [];
                      return (
                        <button
                          key={`node-register-${node.id}`}
                          type="button"
                          className={`block w-full rounded-xl border px-3 py-2 text-left transition-colors ${
                            active
                              ? "border-sky-500/50 bg-sky-500/10"
                              : "border-slate-800 bg-slate-900/55 hover:border-slate-600"
                          }`}
                          onClick={() => {
                            setSelectedNodeId(node.id);
                            setHoveredNodeId(null);
                          }}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0">
                              <div className="break-words text-[10px] font-semibold text-white">
                                {nodeDisplayName(node)}
                              </div>
                              <div className="mt-0.5 text-[8px] uppercase tracking-[0.1em] text-slate-500">
                                {nodeTypeLabel(node)}
                              </div>
                            </div>
                            <span className="shrink-0 text-[8px] text-slate-500">
                              {formatCount(
                                visibleEdges.filter(
                                  (edge) =>
                                    edge.source === node.id ||
                                    edge.target === node.id,
                                ).length,
                              )}{" "}
                              edges
                            </span>
                          </div>

                          {summaryEntries.length ? (
                            <div className="mt-1.5 space-y-0.5 text-[9px] leading-4 text-slate-400">
                              {summaryEntries.map(([key, value]) => (
                                <div key={key} className="break-words">
                                  <span className="text-slate-500">
                                    {readableOutputLabel(key)}:
                                  </span>{" "}
                                  {formatVisualizationText(value)}
                                </div>
                              ))}
                            </div>
                          ) : null}
                        </button>
                      );
                    })}
                  </div>
                </section>
              </div>
            ) : isTrustIntelligenceDependencyGraph ? (
              <div className="mt-3 space-y-2">
                <div className="rounded-lg border border-slate-800 bg-slate-900/70 px-2.5 py-2 text-[9px] leading-4 text-slate-400">
                  Hover a lower pillar for canonical context. Click a node to pin its full details.
                </div>
                <section>
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                      Dependency register · 11 lower pillars
                    </div>
                    <span className="rounded-full border border-slate-700 px-1.5 py-0.5 text-[8px] font-semibold text-slate-400">
                      {formatCount(nodes.length - 1)}
                    </span>
                  </div>
                  <div className="mt-2 grid grid-cols-2 gap-1.5">
                    {nodes
                      .filter(
                        (node: RelationshipGraphNode) =>
                          node.id !== detailNodeId &&
                          node.id !== nodes.find((candidate) => {
                            const haystack = [candidate.id, candidate.type, candidate.label]
                              .map((value) => String(value ?? "").trim().toUpperCase())
                              .join(" ");
                            return haystack.includes("TRUST_INTELLIGENCE") ||
                              haystack.includes("TRUST INTELLIGENCE") ||
                              haystack.includes("SYNTHESIS");
                          })?.id,
                      )
                      .map((node) => {
                        const edgeCount = visibleEdges.filter(
                          (edge) => edge.source === node.id || edge.target === node.id,
                        ).length;
                        const summaryEntry = node.details
                          ? Object.entries(node.details).find(
                              ([, value]) => value != null && String(value).trim() !== "",
                            )
                          : null;
                        return (
                          <button
                            key={`ti-register-${node.id}`}
                            type="button"
                            className="min-w-0 rounded-lg border border-slate-800 bg-slate-900/55 px-2 py-1.5 text-left transition-colors hover:border-sky-500/50 hover:bg-slate-800/80"
                            onClick={() => {
                              setSelectedNodeId(node.id);
                              setHoveredNodeId(null);
                            }}
                          >
                            <div className="flex items-center justify-between gap-1.5">
                              <div className="min-w-0">
                                <div className="truncate text-[9px] font-semibold text-white">{nodeDisplayName(node)}</div>
                                <div className="mt-0.5 truncate text-[7px] uppercase tracking-[0.1em] text-slate-500">{nodeTypeLabel(node)}</div>
                              </div>
                              <span className="shrink-0 text-[7px] tabular-nums text-slate-500">{edgeCount}</span>
                            </div>
                            {summaryEntry ? (
                              <div className="mt-1 truncate text-[7px] leading-3 text-slate-400">
                                {readableOutputLabel(summaryEntry[0])}: {formatVisualizationText(summaryEntry[1])}
                              </div>
                            ) : null}
                          </button>
                        );
                      })}
                  </div>
                </section>
              </div>
            ) : (
              <div className="mt-3 rounded-xl border border-slate-800 bg-slate-900/70 px-3 py-4 text-[11px] leading-5 text-slate-300">
                Hover a node to preview details. Click a node to pin its details until another node or empty graph space is clicked.
              </div>
            )}
          </aside>
        </div>
      ) : (
        <div
          className="relative min-h-0 flex-1 overflow-hidden rounded-2xl border border-slate-800 bg-slate-950/60"
          onClick={(event) => {
            if (event.target === event.currentTarget) {
              event.stopPropagation();
              setSelectedNodeId(null);
              setHoveredNodeId(null);
            }
          }}
        >
          <svg
            viewBox={`0 0 ${width} ${height}`}
            className="h-full w-full"
            role="img"
            aria-label={`${readableOutputLabel(output.label || output.key)} explicit relationship graph`}
            onClick={(event) => {
              if (event.target === event.currentTarget) {
                event.stopPropagation();
                setSelectedNodeId(null);
                setHoveredNodeId(null);
              }
            }}
          >
            <defs>
              <marker
                id={`identity-arrow-${output.key}`}
                viewBox="0 0 10 10"
                refX="9"
                refY="5"
                markerWidth="7"
                markerHeight="7"
                orient="auto-start-reverse"
              >
                <path d="M 0 0 L 10 5 L 0 10 z" fill="currentColor" />
              </marker>
            </defs>

            {visibleEdges.map((edge, index) => {
              const source = positions.get(edge.source)!;
              const target = positions.get(edge.target)!;
              const dx = target.x - source.x;
              const dy = target.y - source.y;
              const length = Math.sqrt(dx * dx + dy * dy) || 1;
              const startX = source.x + (dx / length) * 24;
              const startY = source.y + (dy / length) * 24;
              const endX = target.x - (dx / length) * 28;
              const endY = target.y - (dy / length) * 28;
              const placement = edgeLabelPositions.get(
                `${edge.id ?? `${edge.source}-${edge.target}`}-${index}`,
              );
              return (
                <g
                  key={`${edge.id ?? `${edge.source}-${edge.target}`}-${index}`}
                  className="pointer-events-none"
                >
                  <line
                    x1={startX}
                    y1={startY}
                    x2={endX}
                    y2={endY}
                    stroke="currentColor"
                    strokeWidth={2}
                    strokeDasharray={edge.explicit === false ? "5 5" : undefined}
                    className="text-sky-400/70"
                    markerEnd={`url(#identity-arrow-${output.key})`}
                  />
                  {placement ? (
                    <>
                      <rect
                        x={placement.x - placement.width / 2}
                        y={placement.y - placement.height / 2}
                        width={placement.width}
                        height={placement.height}
                        rx={10}
                        className="fill-slate-950/95 stroke-slate-700"
                      />
                      <text
                        x={placement.x}
                        y={placement.y + 3}
                        textAnchor="middle"
                        className="fill-slate-200 text-[8px] font-semibold"
                      >
                        {placement.label}
                      </text>
                    </>
                  ) : null}
                </g>
              );
            })}

            {nodes.map((node) => {
              const position = positions.get(node.id);
              if (!position) return null;
              const active =
                node.id === hoveredNodeId || node.id === selectedNodeId;
              return (
                <g
                  key={node.id}
                  transform={`translate(${position.x},${position.y})`}
                  className="cursor-pointer"
                  onMouseEnter={() => {
                    if (selectedNodeId === null) setHoveredNodeId(node.id);
                  }}
                  onMouseLeave={() => {
                    if (selectedNodeId === null) setHoveredNodeId(null);
                  }}
                  onClick={(event) => {
                    event.stopPropagation();
                    setSelectedNodeId(node.id);
                    setHoveredNodeId(null);
                  }}
                >
                  <circle
                    r={active ? 30 : 27}
                    className={
                      active
                        ? "fill-indigo-400 stroke-indigo-100"
                        : "fill-slate-800 stroke-slate-500"
                    }
                    strokeWidth={active ? 3 : 2}
                  />
                  <text
                    y={3}
                    textAnchor="middle"
                    className="fill-white text-[9px] font-semibold"
                  >
                    {readableOutputLabel(node.type).slice(0, 15)}
                  </text>
                </g>
              );
            })}
          </svg>

          <div className="pointer-events-none absolute bottom-3 left-3 max-w-[55%] rounded-xl border border-slate-700 bg-slate-950/90 px-3 py-2 text-[9px] leading-4 text-slate-400">
            <div className="font-semibold text-slate-300">
              Explicit topology
            </div>
            <div>
              {formatCount(visibleEdges.length)} edges ·{" "}
              {formatCount(nodes.length)} nodes
            </div>
            <div>
              Relationships are rendered only from canonical explicit evidence.
            </div>
          </div>
          <div className="pointer-events-none absolute bottom-3 right-3 rounded-xl border border-slate-700 bg-slate-950/90 px-3 py-2 text-[9px] leading-4 text-slate-400">
            <div>Hover or click a node for explicit context.</div>
            <div>No inferred relationship edges are rendered.</div>
          </div>
        </div>
      )}
    </div>
  );
}

function StateTimelineTooltip({
  output,
  point,
  insight,
}: {
  output: V2AnalyticalOutput;
  point: StateTimelinePoint | null;
  insight?: UnknownRecord | null;
}) {
  if (!point) return null;

  const interpretation =
    typeof insight?.interpretation === "string"
      ? formatVisualizationText(insight.interpretation)
      : "";

  return (
    <div className="pointer-events-none absolute right-3 top-3 z-10 w-[min(280px,calc(100%-1.5rem))] max-h-[220px] overflow-y-auto rounded-xl border border-slate-700 bg-slate-950/95 p-3 text-white shadow-xl backdrop-blur">
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0 truncate text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">
          {output.domain || output.source_system || "Canonical output"}
        </div>
        <span className="shrink-0 rounded-full border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-400">
          Hover context
        </span>
      </div>

      <div className="mt-1 truncate text-xs font-semibold text-white">
        {readableOutputLabel(output.label || output.key)}
      </div>

      <div className="mt-2 flex items-center justify-between gap-2 rounded-lg border border-slate-700 bg-slate-900/70 px-2.5 py-2">
        <div className="min-w-0">
          <div className="text-[8px] font-semibold uppercase tracking-[0.14em] text-slate-500">Observed state</div>
          <div className="mt-0.5 truncate text-sm font-semibold text-white">{readableOutputLabel(point.state)}</div>
        </div>
        <div className="shrink-0 text-right text-[9px] leading-4 text-slate-400">
          {formatChartLabel(point.label)}
        </div>
      </div>

      <div className="mt-2 grid gap-0.5 text-[9px] leading-4 text-slate-300">
        <div className="truncate">Source · {point.source || output.source_system || "Canonical subsystem"}</div>
        {output.methodology ? (
          <div className="truncate">Method · {output.methodology}</div>
        ) : null}
      </div>

      {insight && (interpretation || typeof insight.materiality === "string" || typeof insight.decision_impact === "string") ? (
        <div className="mt-2 border-t border-slate-800 pt-2">
          <div className="text-[8px] font-semibold uppercase tracking-[0.14em] text-emerald-300">Claim intelligence</div>
          {interpretation ? (
            <div className="mt-1 line-clamp-3 text-[9px] leading-4 text-slate-300">{interpretation}</div>
          ) : null}
          <div className="mt-1.5 flex flex-wrap gap-1">
            {typeof insight.materiality === "string" ? <span className="rounded-full border border-slate-700 px-1.5 py-0.5 text-[8px] text-slate-400">Materiality · {insight.materiality}</span> : null}
            {typeof insight.decision_impact === "string" ? <span className="rounded-full border border-slate-700 px-1.5 py-0.5 text-[8px] text-slate-400">Impact · {insight.decision_impact}</span> : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}

function StateTimelineUnavailableCard({
  output,
  message,
  onExpand,
  expanded = false,
}: {
  output: V2AnalyticalOutput;
  message: string;
  onExpand?: () => void;
  expanded?: boolean;
}) {
  const isTrustIntelligenceTimeline = normalizedKey(output.key).startsWith("trust_intelligence_");
  const cardHeight = expanded
    ? ANALYTICAL_EXPANDED_CARD_HEIGHT
    : isTrustIntelligenceTimeline
      ? TRUST_INTELLIGENCE_TIMELINE_CARD_HEIGHT
      : ANALYTICAL_CARD_HEIGHT;

  return (
    <div
      className={`relative ${cardHeight} flex min-w-0 flex-col overflow-hidden rounded-3xl border border-slate-800 bg-[#030817] p-2.5 shadow-sm`}
    >
      <div className="flex min-h-0 flex-wrap items-end justify-between gap-2 px-2 pb-2">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">Explicit state history</div>
          <div className="mt-1 text-sm font-semibold text-white">{readableOutputLabel(output.label || output.key)}</div>
        </div>
        <ExpandVisualizationButton onExpand={onExpand} expanded={expanded} />
      </div>
      <div className="h-[260px] min-h-[260px] flex-none items-center justify-center rounded-2xl border border-slate-800 bg-slate-950/60 p-5 text-center flex">
        <div className="max-w-xl">
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">Historical series unavailable</div>
          <div className="mt-2 text-sm font-semibold text-white">No historical state is being invented.</div>
          <div className="mt-2 text-xs leading-5 text-slate-400">{message}</div>
        </div>
      </div>
    </div>
  );
}

function StateTimelineChart({
  output,
  points,
  intelligence,
  onExpand,
  expanded = false,
}: {
  output: V2AnalyticalOutput;
  points: StateTimelinePoint[];
  intelligence?: V2IntelligenceContext | null;
  onExpand?: () => void;
  expanded?: boolean;
}) {
  const [hovered, setHovered] = useState<number | null>(null);
  const visiblePoints = points.slice(-60);
  const uniqueStates = Array.from(new Set(visiblePoints.map((point) => point.state)));
  const isTrustIntelligenceTimeline = normalizedKey(output.key).startsWith("trust_intelligence_");
  const width = expanded ? 1200 : 900;
  const height = expanded ? 560 : ANALYTICAL_PLOT_HEIGHT;
  const cardHeight = expanded ? ANALYTICAL_EXPANDED_CARD_HEIGHT : ANALYTICAL_CARD_HEIGHT;
  const left = 150;
  const right = 28;
  const top = 34;
  const bottom = 44;
  const innerWidth = width - left - right;
  const laneHeight = Math.max(46, (height - top - bottom) / Math.max(uniqueStates.length, 1));
  const stateIndex = new Map(uniqueStates.map((state, index) => [state, index]));
  const xFor = (index: number) => left + (visiblePoints.length === 1 ? innerWidth / 2 : (index / Math.max(1, visiblePoints.length - 1)) * innerWidth);
  const palette = ["#60a5fa", "#34d399", "#fbbf24", "#fb7185", "#a78bfa", "#22d3ee"];

  return (
    <div
      className={`relative ${cardHeight} flex min-w-0 cursor-zoom-in flex-col overflow-hidden rounded-3xl border border-slate-800 bg-[#030817] p-2.5 shadow-sm transition-shadow hover:shadow-xl ${expanded ? "cursor-default" : ""}`}
      onClick={onExpand}
      onKeyDown={(event) => {
        if (!onExpand) return;
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onExpand();
        }
      }}
      role={onExpand ? "button" : undefined}
      tabIndex={onExpand ? 0 : undefined}
      aria-label={onExpand ? `Expand ${readableOutputLabel(output.label || output.key)} state timeline` : undefined}
    >
      <StateTimelineTooltip
        output={output}
        point={hovered === null ? null : visiblePoints[hovered] ?? null}
        insight={findInsight(intelligence, output.key)}
      />

      <div className="flex min-h-0 flex-wrap items-end justify-between gap-2 px-2 pb-2">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">Explicit state timeline</div>
          <div className="mt-1 text-sm font-semibold text-white">{readableOutputLabel(output.label || output.key)}</div>
          <div className="mt-1 text-[10px] leading-5 text-slate-500">{formatCount(points.length)} observed state events{points.length > visiblePoints.length ? ` · showing latest ${formatCount(visiblePoints.length)}` : ""}</div>
        </div>
        <div className="text-right text-[10px] uppercase tracking-[0.16em] text-slate-500">{expanded ? "Expanded view · hover observations for context" : "Hover observations for context · click to expand"}</div>
      </div>

      <div className="h-[260px] min-h-[260px] flex-none overflow-hidden rounded-2xl border border-slate-800 bg-slate-950/60 p-2">
        <svg viewBox={`0 0 ${width} ${height}`} className="h-full w-full" role="img" aria-label={`${readableOutputLabel(output.label || output.key)} state timeline`}>
          {uniqueStates.map((state, index) => {
            const y = top + index * laneHeight + laneHeight / 2;
            return (
              <g key={state}>
                <line x1={left} x2={width - right} y1={y} y2={y} stroke="#253047" strokeWidth="1" />
                <text x={left - 10} y={y + 4} textAnchor="end" fill="#94a3b8" fontSize={expanded ? 11 : 10}>{readableOutputLabel(state)}</text>
              </g>
            );
          })}

          {visiblePoints.map((point, index) => {
            const lane = stateIndex.get(point.state) ?? 0;
            const y = top + lane * laneHeight + laneHeight / 2;
            const x = xFor(index);
            const fill = palette[lane % palette.length];
            return (
              <g
                key={`${point.label}-${index}-${point.state}`}
                onMouseEnter={() => setHovered(index)}
                onMouseLeave={() => setHovered(null)}
                className="cursor-crosshair"
              >
                <circle
                  cx={x}
                  cy={y}
                  r={hovered === index ? (expanded ? 10 : 8) : (expanded ? 8 : 6)}
                  fill={fill}
                  stroke={hovered === index ? "#ffffff" : "#e2e8f0"}
                  strokeWidth={hovered === index ? 2 : 1.5}
                />
                <title>{`${formatChartLabel(point.label)} · ${readableOutputLabel(point.state)}${point.source ? ` · ${point.source}` : ""}`}</title>
                {(visiblePoints.length <= 12 || index === 0 || index === visiblePoints.length - 1) ? (
                  <text x={x} y={height - 14} textAnchor={index === 0 ? "start" : index === visiblePoints.length - 1 ? "end" : "middle"} fill="#64748b" fontSize={expanded ? 9 : 8}>
                    {formatChartLabel(point.label)}
                  </text>
                ) : null}
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
}

export function V2AnalyticalVisualization({
  output,
  intelligence,
  className = "",
  onExpand,
  expanded = false,
}: {
  output: V2AnalyticalOutput;
  intelligence?: V2IntelligenceContext | null;
  className?: string;
  onExpand?: () => void;
  expanded?: boolean;
}) {
  const descriptor = descriptorFor(output);
  if (!descriptor) return null;

  if (descriptor.kind === "RELATIONSHIP_GRAPH") {
    const graph = relationshipGraphData(output.value);
    if (!graph.edges.length) return null;
    return (
      <div className={`h-full min-w-0 ${className}`}>
        <RelationshipGraphVisualization output={output} onExpand={onExpand} expanded={expanded} />
      </div>
    );
  }

  if (descriptor.kind === "STATE_TIMELINE") {
    const statePoints = stateTimelinePoints(output.value, descriptor);
    const normalizedOutputKey = normalizedKey(output.key);
    const allowSinglePointTrustState =
      normalizedOutputKey === "trust_intelligence_current_trust_state_timeline" ||
      normalizedOutputKey === "trust_intelligence_trust_trend_timeline";
    const allowEmptyHistoricalTrustState =
      normalizedOutputKey === "trust_intelligence_historical_trust_state_timeline";
    if (statePoints.length < 2 && !(allowSinglePointTrustState && statePoints.length === 1)) {
      if (!allowEmptyHistoricalTrustState) return null;
      return (
        <div className={`h-full min-w-0 ${className}`}>
          <StateTimelineUnavailableCard
            output={output}
            message="No canonical historical Trust Intelligence state observations are currently available. Historical history will render here when governed observations exist."
            onExpand={onExpand}
            expanded={expanded}
          />
        </div>
      );
    }
    return (
      <div className={`h-full min-w-0 ${className}`}>
        <StateTimelineChart output={output} points={statePoints} intelligence={intelligence} onExpand={onExpand} expanded={expanded} />
      </div>
    );
  }

  const points = extractPoints(output.value, descriptor);
  if (points.length < 2) return null;

  const content =
    descriptor.kind === "TIME_SERIES" || descriptor.kind === "RETURN_SERIES" || descriptor.kind === "COVERAGE_SERIES" ? (
      <LineSeriesChart points={points} output={output} intelligence={intelligence} onExpand={onExpand} expanded={expanded} />
    ) : descriptor.kind === "DISTRIBUTION" ? (
      <DistributionChart points={points} output={output} intelligence={intelligence} onExpand={onExpand} expanded={expanded} />
    ) : descriptor.kind === "CATEGORY_VALUE" || descriptor.kind === "COMPOSITION" ? (
      <CategoryBarChart points={points} output={output} intelligence={intelligence} onExpand={onExpand} expanded={expanded} />
    ) : null;

  return content ? <div className={`h-full min-w-0 ${className}`}>{content}</div> : null;
}

export type V2AnalyticalVisualizationGalleryLayout = "standard" | "profile_deck" | "compliance_deck";

export function V2AnalyticalVisualizationGallery({
  outputs,
  intelligence,
  title = "Interactive analytical intelligence",
  description = "Canonical analytical series are visualized without recalculation. Hover a point to inspect value, source, methodology and available claim-intelligence context. Click a graph to open an expanded analytical view.",
  className = "",
  layout = "standard",
}: {
  outputs: V2AnalyticalOutput[];
  intelligence?: V2IntelligenceContext | null;
  title?: string;
  description?: string;
  className?: string;
  layout?: V2AnalyticalVisualizationGalleryLayout;
}) {
  const [expandedKey, setExpandedKey] = useState<string | null>(null);
  const seenSemanticFamilies = new Set<string>();
  const isRemovedTrustIntelligenceTimeline = (output: V2AnalyticalOutput): boolean => {
    const key = normalizedKey(output.key);
    return (
      key === "trust_intelligence_trust_state_timeline" ||
      key === "trust_intelligence_current_trust_state_timeline" ||
      key === "trust_intelligence_historical_trust_state_timeline" ||
      key === "trust_intelligence_trust_trend_timeline"
    );
  };
  const renderable = outputs
    .filter((output) => !isRemovedTrustIntelligenceTimeline(output))
    .filter((output) => {
      const descriptor = descriptorFor(output);
      if (!descriptor) return false;
      if (descriptor.kind === "RELATIONSHIP_GRAPH") {
        return relationshipGraphData(output.value).edges.length > 0;
      }
      if (descriptor.kind === "STATE_TIMELINE") {
        const normalizedOutputKey = normalizedKey(output.key);
        const count = stateTimelinePoints(output.value, descriptor).length;
        return count >= 2 ||
          count === 1 && (
            normalizedOutputKey === "trust_intelligence_current_trust_state_timeline" ||
            normalizedOutputKey === "trust_intelligence_trust_trend_timeline"
          ) ||
          normalizedOutputKey === "trust_intelligence_historical_trust_state_timeline";
      }
      return extractPoints(output.value, descriptor).length >= 2;
    })
    .filter((output) => {
      const normalized = `${output.key} ${output.label}`
        .toLowerCase()
        .replace(/[_-]+/g, " ")
        .replace(/&/g, "and")
        .replace(/\s+/g, " ")
        .trim();

      const semanticFamily =
        normalized.includes("pnl distribution") ||
        normalized.includes("p and l distribution")
          ? "pnl-distribution"
          : `${output.source_system}:${output.key}`;

      if (seenSemanticFamilies.has(semanticFamily)) return false;
      seenSemanticFamilies.add(semanticFamily);
      return true;
    });

  const expandedOutput =
    expandedKey == null
      ? null
      : renderable.find(
          (output) => `${output.source_system}-${output.key}` === expandedKey,
        ) ?? null;

  useEffect(() => {
    if (!expandedOutput) return;

    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setExpandedKey(null);
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [expandedOutput]);

  if (!renderable.length) return null;

  const expandedTitle = expandedOutput
    ? readableOutputLabel(expandedOutput.label || expandedOutput.key)
    : "";

  return (
    <>
      <section
        className={`space-y-4 ${className}`}
        data-analytical-gallery-layout={layout}
      >
        <div className="rounded-3xl border border-slate-200 bg-slate-50 p-5 sm:p-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">
                Analytical intelligence
              </div>
              <h3 className="mt-1 text-xl font-semibold tracking-tight text-slate-950">
                {title}
              </h3>
              <p className="mt-2 max-w-5xl text-sm leading-6 text-slate-600">
                {description}
              </p>
            </div>
            <div className="shrink-0 rounded-xl border border-slate-300 bg-white px-3 py-2 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
              Click graph · expand
            </div>
          </div>
        </div>

        {layout === "compliance_deck" ? (
          <div className="space-y-4">
            {(() => {
              const complianceProfiles = renderable.filter((output) => {
                const normalizedOutputKey = normalizedKey(output.key);
                return (
                  normalizedOutputKey === "compliance_control_coverage_profile" ||
                  normalizedOutputKey === "compliance_evidence_class_profile"
                );
              });

              const complianceGraph = renderable.find(
                (output) =>
                  normalizedKey(output.key) === "compliance_control_graph",
              );

              const otherOutputs = renderable.filter((output) => {
                const normalizedOutputKey = normalizedKey(output.key);
                return !(
                  normalizedOutputKey === "compliance_control_coverage_profile" ||
                  normalizedOutputKey === "compliance_evidence_class_profile" ||
                  normalizedOutputKey === "compliance_control_graph"
                );
              });

              return (
                <>
                  {complianceProfiles.length ? (
                    <div className="grid grid-cols-1 items-stretch gap-6 lg:grid-cols-2">
                      {complianceProfiles.map((output) => {
                        const key = `${output.source_system}-${output.key}`;
                        return (
                          <div
                            key={key}
                            className="min-w-0 h-[340px]"
                          >
                            <V2AnalyticalVisualization
                              output={output}
                              intelligence={intelligence}
                              onExpand={() => setExpandedKey(key)}
                              className="h-full min-w-0"
                            />
                          </div>
                        );
                      })}
                    </div>
                  ) : null}

                  {complianceGraph ? (
                    <div className="min-w-0 h-[430px]">
                      <V2AnalyticalVisualization
                        output={complianceGraph}
                        intelligence={intelligence}
                        onExpand={() =>
                          setExpandedKey(
                            `${complianceGraph.source_system}-${complianceGraph.key}`,
                          )
                        }
                        className="h-full min-w-0"
                      />
                    </div>
                  ) : null}

                  {otherOutputs.length ? (
                    <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-2">
                      {otherOutputs.map((output) => {
                        const key = `${output.source_system}-${output.key}`;
                        const normalizedOutputKey = normalizedKey(output.key);
                        const isCompactSeverityProfile =
                          normalizedOutputKey === "integrity_alert_severity_profile";
                        const wrapperHeight = isCompactSeverityProfile
                          ? "h-[260px]"
                          : "h-[320px]";
                        return (
                          <div
                            key={key}
                            className={`${wrapperHeight} min-w-0`}
                          >
                            <V2AnalyticalVisualization
                              output={output}
                              intelligence={intelligence}
                              onExpand={() => setExpandedKey(key)}
                              className="h-full min-w-0"
                            />
                          </div>
                        );
                      })}
                    </div>
                  ) : null}
                </>
              );
            })()}
          </div>
        ) : (
          (() => {
            const isTrustIntelligenceGallery =
              layout === "profile_deck" &&
              renderable.length > 0 &&
              renderable.every((output) =>
                normalizedKey(output.key).startsWith("trust_intelligence_"),
              );

            if (isTrustIntelligenceGallery) {
              const trustProfiles = renderable.filter((output) => {
                const kind = descriptorFor(output)?.kind;
                return kind !== "RELATIONSHIP_GRAPH" && kind !== "STATE_TIMELINE";
              });

              const trustRelationshipGraphs = renderable.filter(
                (output) => descriptorFor(output)?.kind === "RELATIONSHIP_GRAPH",
              );
              const trustDependencyGraph = trustRelationshipGraphs.find(
                (output) => normalizedKey(output.key) === "trust_intelligence_dependency_graph",
              );
              const trustOtherRelationshipGraphs = trustRelationshipGraphs.filter(
                (output) =>
                  normalizedKey(output.key) !== "trust_intelligence_dependency_graph" &&
                  hasRenderableRelationshipGraph(output.value),
              );

              const renderOutput = (output: V2AnalyticalOutput, className: string) => {
                const key = `${output.source_system}-${output.key}`;
                return (
                  <div key={key} className={`${className} min-w-0`}>
                    <V2AnalyticalVisualization
                      output={output}
                      intelligence={intelligence}
                      onExpand={() => setExpandedKey(key)}
                      className="h-full min-w-0"
                    />
                  </div>
                );
              };

              return (
                <div className="space-y-6">
                  {trustProfiles.length ? (
                    <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-2">
                      {trustProfiles.map((output) =>
                        renderOutput(output, "h-[320px]"),
                      )}
                    </div>
                  ) : null}

                  {trustDependencyGraph ? (
                    <div className="h-[420px] min-h-[420px] min-w-0">
                      <V2AnalyticalVisualization
                        output={trustDependencyGraph}
                        intelligence={intelligence}
                        onExpand={() =>
                          setExpandedKey(
                            `${trustDependencyGraph.source_system}-${trustDependencyGraph.key}`,
                          )
                        }
                        className="h-full min-w-0"
                      />
                    </div>
                  ) : null}

                  {trustOtherRelationshipGraphs.length ? (
                    <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-2">
                      {trustOtherRelationshipGraphs.map((output) =>
                        renderOutput(output, "h-[430px] xl:col-span-2"),
                      )}
                    </div>
                  ) : null}

                </div>
              );
            }

            return (
              <div
                className={
                  layout === "profile_deck"
                    ? "grid grid-cols-1 items-start gap-4 xl:grid-cols-4"
                    : "grid grid-cols-1 items-start gap-4 xl:grid-cols-2"
                }
              >
                {renderable.map((output) => {
              const key = `${output.source_system}-${output.key}`;
              const normalizedOutputKey = normalizedKey(output.key);
              const isCompactSeverityProfile =
                normalizedOutputKey === "integrity_alert_severity_profile";
              const isComplianceProfile =
                normalizedOutputKey === "compliance_control_coverage_profile" ||
                normalizedOutputKey === "compliance_evidence_class_profile";
              const isReputationOutput =
                layout === "profile_deck" &&
                normalizedOutputKey.startsWith("reputation_");
              const isReputationTemporal = normalizedOutputKey === "reputation_temporal_profile";
              const isReputationGraph = normalizedOutputKey === "reputation_relationship_graph";
              const isTrustIntelligenceOutput = normalizedOutputKey.startsWith("trust_intelligence_");
              const isTrustIntelligenceGraph =
                isTrustIntelligenceOutput &&
                descriptorFor(output)?.kind === "RELATIONSHIP_GRAPH";
              const isTrustIntelligenceTimeline = false;
              const wrapperHeight =
                isCompactSeverityProfile
                  ? "h-[260px]"
                  : isComplianceProfile
                    ? "h-[320px]"
                    : isReputationOutput
                      ? isReputationGraph
                        ? "h-[480px] xl:col-span-4"
                        : isReputationTemporal
                          ? "h-[360px] xl:col-span-4"
                          : "h-[330px] xl:col-span-2"
                      : isTrustIntelligenceOutput
                        ? isTrustIntelligenceGraph
                          ? "h-[480px] xl:col-span-4"
                          : isTrustIntelligenceTimeline
                            ? "h-[360px] xl:col-span-4"
                            : "h-[300px] xl:col-span-2"
                        : "h-[320px]";
              return (
                <div key={key} className={`${wrapperHeight} min-w-0`}>
                  <V2AnalyticalVisualization
                    output={output}
                    intelligence={intelligence}
                    onExpand={() => setExpandedKey(key)}
                    className="h-full min-w-0"
                  />
                </div>
              );
                })}
              </div>
            );
          })()
        )}
      </section>

      {expandedOutput ? (
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-sm sm:p-6"
          role="dialog"
          aria-modal="true"
          aria-label={`${expandedTitle} expanded analytical visualization`}
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) {
              setExpandedKey(null);
            }
          }}
        >
          <div className="flex max-h-[94vh] w-full max-w-7xl flex-col overflow-hidden rounded-3xl border border-slate-700 bg-slate-950 shadow-2xl">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 bg-slate-950 px-5 py-4 sm:px-6">
              <div className="min-w-0">
                <div className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">
                  Expanded analytical view
                </div>
                <div className="mt-1 break-words text-lg font-semibold text-white">
                  {expandedTitle}
                </div>
                <div className="mt-1 text-xs text-slate-500">
                  Hover remains active. Press Escape or Close to return to the gallery.
                </div>
              </div>
              <button
                type="button"
                onClick={() => setExpandedKey(null)}
                className="shrink-0 rounded-xl border border-slate-700 bg-slate-900 px-4 py-2.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-200 hover:bg-slate-800"
              >
                Close
              </button>
            </div>

            <div className="min-h-0 overflow-auto p-3 sm:p-5">
              <V2AnalyticalVisualization
                output={expandedOutput}
                intelligence={intelligence}
                expanded
                className={`${normalizedKey(expandedOutput.key) === "reputation_temporal_profile" ? "h-[min(84vh,760px)] min-h-[580px]" : "h-[min(84vh,860px)] min-h-[620px]"} min-w-0`}
              />
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
