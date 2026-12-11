"use client";

import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";
import type { ReactNode } from "react";

import TrustIntelligenceGraphGallery from "./TrustIntelligenceGraphGallery";

import {

  DefinitionGrid,

  EmptyState,

  Field,

  Limitations,

  MetricCard,

  ReadableValue,

  SectionCard,

  StateBadge,

} from "./TrustIntelligencePrimitives";

import { asRecord, arrayStrings, humanizeKey, sanitizeInternalVocabulary, titleCase } from "./TrustIntelligenceUtils";

type RecordValue = Record<string, unknown>;

const CONFIDENCE_RATIO_FIELDS = new Set([
  "evidence_availability",
  "verification_availability",
  "freshness",
  "cross_pillar_completeness",
  "dependency_health",
]);

function displayUiText(value: unknown, fallback = "Not supplied"): string {
  if (value === null || value === undefined || value === "") return fallback;
  const raw = String(value).trim();
  if (!raw) return fallback;
  const withoutInternalSubdomain = raw.replace(/\bTI[-_ ]?08\b/gi, "Decision Context");
  const sanitized = sanitizeInternalVocabulary(withoutInternalSubdomain.replace(/_/g, " ").replace(/\s+/g, " ").trim());
  if (!sanitized) return fallback;
  const codeLike = /^[A-Z0-9][A-Z0-9 .:/-]*$/.test(sanitized);
  const readable = codeLike ? humanizeKey(sanitized, fallback) : sanitized;
  return readable.replace(/\bTI\b/gi, "Trust Intelligence").replace(/:(?=\S)/g, ": ").replace(/\s+/g, " ").trim() || fallback;
}

function formatConfidenceRatio(value: number): string {
  return new Intl.NumberFormat("en", {
    style: "percent",
    maximumFractionDigits: 1,
  }).format(value);
}

type Props = {
  data: RecordValue;
  graphs?: RecordValue;
  eliteAnalytics?: RecordValue;
  decisionContextSupport?: RecordValue;
  canonicalState?: RecordValue;
  metadata?: RecordValue;
  temporalContext?: RecordValue;
  methodologyVersion?: unknown;
  workspaceId?: unknown;
  claimId?: unknown;
  versionNumber?: unknown;
};

const GRAPH_GROUPS = {

  chronology: ["institutional_trust_state_timeline", "trust_stability_timeline"],

  decisionBasis: [

    "trust_state_determination_trace_graph",

    "trust_driver_interaction_graph",

    "trust_layer_driver_heatmap",

  ],

  reliance: [

    "verification_coverage_graph",

    "confidence_evidence_quality_graph",

    "capital_allocation_readiness_state_graph",

    "revalidation_graph",

  ],

} as const;

const GRAPH_KEY_ALIASES: Record<string, string> = {
  institutional_state_timeline: "institutional_trust_state_timeline",
  institutional_state_history: "institutional_trust_state_timeline",
  institutional_state_history_graph: "institutional_trust_state_timeline",
  trust_state_timeline: "institutional_trust_state_timeline",
  trust_stability_graph: "trust_stability_timeline",
  decision_basis_trace_graph: "trust_state_determination_trace_graph",
  trust_state_determination_trace: "trust_state_determination_trace_graph",
  trust_driver_interaction: "trust_driver_interaction_graph",
  driver_interaction_graph: "trust_driver_interaction_graph",
  verification_coverage: "verification_coverage_graph",
  confidence_evidence_quality: "confidence_evidence_quality_graph",
  readiness_state_graph: "capital_allocation_readiness_state_graph",
  capital_allocation_readiness_graph: "capital_allocation_readiness_state_graph",
  revalidation_impact_graph: "revalidation_graph",
};

const CANONICAL_GRAPH_KEYS = new Set<string>(Object.values(GRAPH_GROUPS).flat());

const GRAPH_CONTAINER_KEYS = new Set([
  "graphs", "graph_payloads", "graph_data", "analytics_graphs",
  "visualizations", "visualization_payloads", "elite_analytics",
  "eliteanalytics", "analytics", "data", "subdomain", "decision_context",
  "decision-context",
  "decisioncontext", "subdomains", "projection", "payload", "result",
  "response", "trust_intelligence", "trustintelligence", "outputs",
]);

function collectGraphPayloads(...sources: unknown[]): RecordValue {
  const result: RecordValue = {};

  for (const source of sources) {
    const queue: Array<{ value: unknown; depth: number }> = [{ value: source, depth: 0 }];
    const visited = new Set<object>();

    while (queue.length) {
      const current = queue.shift()!;
      if (!isRecord(current.value) || visited.has(current.value)) continue;
      visited.add(current.value);

      for (const [rawKey, graphValue] of Object.entries(current.value)) {
        const key = rawKey.trim();
        const canonicalKey = GRAPH_KEY_ALIASES[key] ?? key;
        if (
          CANONICAL_GRAPH_KEYS.has(canonicalKey) &&
          graphValue !== undefined &&
          graphValue !== null &&
          !Object.prototype.hasOwnProperty.call(result, canonicalKey)
        ) {
          result[canonicalKey] = graphValue;
        }

        if (current.depth >= 7 || !GRAPH_CONTAINER_KEYS.has(key.toLowerCase())) continue;
        if (isRecord(graphValue)) {
          queue.push({ value: graphValue, depth: current.depth + 1 });
        } else if (Array.isArray(graphValue)) {
          for (const item of graphValue) {
            if (isRecord(item)) queue.push({ value: item, depth: current.depth + 1 });
          }
        }
      }
    }
  }

  return result;
}

const GRAPH_ARRAY_FIELDS = [

  "observations",

  "rows",

  "points",

  "data",

  "series",

  "history",

  "timeline",

  "values",

  "items",

  "cells",

] as const;

const NUMERIC_GRAPH_ARRAY_FIELDS = ["observations", "rows", "points", "data", "series"] as const;

const NUMERIC_GRAPH_FIELDS = [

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

] as const;

const RELATIONSHIP_GRAPH_KEYS = new Set([

  "trust_state_determination_trace_graph",

  "trust_driver_interaction_graph",

  "verification_coverage_graph",

  "revalidation_graph",

]);

const TIMELINE_GRAPH_KEYS = new Set([

  "institutional_trust_state_timeline",

  "trust_stability_timeline",

  "capital_allocation_readiness_state_graph",

]);

function isRecord(value: unknown): value is RecordValue {

  return Boolean(value) && typeof value === "object" && !Array.isArray(value);

}

function graphRows(value: unknown): unknown[] | null {

  if (Array.isArray(value)) return value;

  if (!isRecord(value)) return null;

  for (const field of GRAPH_ARRAY_FIELDS) {

    if (Array.isArray(value[field])) return value[field] as unknown[];

  }

  return null;

}

function normalizeGraphValue(key: string, value: unknown): unknown {

  // The gallery's state-timeline renderer consumes a list of timestamp/state

  // rows. Normalize only a source-provided envelope; do not create observations.

  if (TIMELINE_GRAPH_KEYS.has(key) && isRecord(value)) {

    const rows = graphRows(value);

    if (rows) return rows;

  }

  return value;

}

function hasRenderableGraphData(key: string, input: unknown): boolean {

  const value = normalizeGraphValue(key, input);

  if (RELATIONSHIP_GRAPH_KEYS.has(key)) {

    if (!isRecord(value)) return false;

    const nodes = Array.isArray(value.nodes) ? value.nodes.filter(isRecord) : [];

    const nodeIds = new Set(nodes.map((node) => String(node.id ?? "").trim()).filter(Boolean));

    const edges = Array.isArray(value.edges) ? value.edges : [];

    return nodes.length >= 2 && edges.some((edge) =>

      isRecord(edge) &&

      nodeIds.has(String(edge.source ?? "").trim()) &&

      nodeIds.has(String(edge.target ?? "").trim())

    );

  }

  if (TIMELINE_GRAPH_KEYS.has(key)) {

    const rows = Array.isArray(value) ? value : isRecord(value) ? [value] : [];

    const usable = rows.filter((item) => {

      if (!isRecord(item)) return false;

      const timestamp = item.timestamp ?? item.time ?? item.observed_at ?? item.recorded_at ?? item.generated_at ?? item.effective_at ?? item.occurred_at ?? item.date;

      const state = item.state ?? item.status ?? item.value ?? item.current_state ?? item.institutional_state ?? item.readiness_state ?? item.stability_state;

      return timestamp !== undefined && timestamp !== null && state !== undefined && state !== null;

    });

    return usable.length >= 2;

  }

  // Numeric category/composition views require at least two actual data points.

  // Metadata-only records and a single scalar are not chart data.

  let rows: unknown[] | null = null;

  if (Array.isArray(value)) rows = value;

  else if (isRecord(value)) {

    for (const field of NUMERIC_GRAPH_ARRAY_FIELDS) {

      if (Array.isArray(value[field])) {

        rows = value[field] as unknown[];

        break;

      }

    }

  }

  if (!rows && isRecord(value)) {

    rows = Object.entries(value).map(([label, item]) =>

      isRecord(item) ? { label, ...item } : { label, value: item },

    );

  }

  if (!rows) return false;

  const usable = rows.filter((item) => {

    if (typeof item === "number" && Number.isFinite(item)) return true;

    if (!isRecord(item)) return false;

    return NUMERIC_GRAPH_FIELDS.some((field) =>

      typeof item[field] === "number" && Number.isFinite(item[field])

    );

  });

  return usable.length >= 2;

}

function selectGraphs(source: RecordValue, keys: readonly string[]): RecordValue {

  return Object.fromEntries(

    keys

      .map((key) => [key, normalizeGraphValue(key, source[key])] as const)

      .filter(([key, value]) => hasRenderableGraphData(key, value)),

  );

}

function stringList(value: unknown): string[] {

  return arrayStrings(value)

    .map((item) => item.trim())

    .filter(Boolean);

}

function uniqueStrings(...values: unknown[]): string[] {

  const rows = values.flatMap(stringList);

  const seen = new Set<string>();

  return rows.filter((item) => {

    const key = item.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

    if (!key || seen.has(key)) return false;

    seen.add(key);

    return true;

  });

}

function valueText(value: unknown, fallback = "Not established"): string {

  if (typeof value === "string" && value.trim()) return value.trim();

  if (typeof value === "number" || typeof value === "boolean") return String(value);

  if (Array.isArray(value)) return stringList(value).join(" · ") || fallback;

  return fallback;

}

function chooseValue(...values: unknown[]): unknown {

  return values.find((value) => value !== undefined && value !== null && value !== "");

}

type DriverBand = "developing" | "limited" | "established" | "insufficient" | "source";

type DriverRow = {
  id: string;
  label: string;
  detail: string;
  sourceState: string;
  displayState: string;
  band: DriverBand;
  sourceWording: string;
  verificationState: string;
  verificationBand: string;
  snapshotState: string;
  snapshotGeneratedAt: string;
  dependencyHealth: string;
  lifecycle: string;
  snapshotId: string;
  certificateId: string;
  verifiedAt: string;
  source: string;
  analyticsMaterialized: string;
  analyticsState: string;
  freshnessState: string;
  dependencyState: string;
  coverageState: string;
  authorityState: string;
  revalidationState: string;
  provenance: RecordValue;
  limitations: string[];
};

function classifyDriverBand(value: string): { band: DriverBand; label: string } {
  const normalized = value.toLowerCase().replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();
  if (/developing|not yet established/.test(normalized)) {
    return { band: "developing", label: "Developing / not yet established" };
  }
  if (/limited|conditional/.test(normalized)) {
    return { band: "limited", label: "Limited / conditional" };
  }
  if (/insufficient|unknown|not established/.test(normalized)) {
    return { band: "insufficient", label: "Insufficient / not established" };
  }
  if (/\bestablished\b|\bverified\b|\bsupported\b/.test(normalized)) {
    return { band: "established", label: "Established / supported" };
  }
  return { band: "source", label: "Source wording retained" };
}

function driverRow(value: unknown, index: number): DriverRow | null {
  let label = "";
  let detail = "";
  let sourceState = "";
  let sourceWording = "";
  let verificationState = "";
  let verificationBand = "";
  let snapshotState = "";
  let snapshotGeneratedAt = "";
  let dependencyHealth = "";
  let lifecycle = "";
  let snapshotId = "";
  let certificateId = "";
  let verifiedAt = "";
  let source = "";
  let analyticsMaterialized = "";
  let analyticsState = "";
  let freshnessState = "";
  let dependencyState = "";
  let coverageState = "";
  let authorityState = "";
  let revalidationState = "";
  let provenance: RecordValue = {};
  let limitations: string[] = [];

  if (typeof value === "string") {
    const separator = value.indexOf(":");
    if (separator >= 0) {
      label = value.slice(0, separator).trim();
      detail = value.slice(separator + 1).trim().replace(/[.;\s]+$/, "");
    } else {
      label = `Driver ${index + 1}`;
      detail = value.trim();
    }
    sourceWording = detail;
  } else if (isRecord(value)) {
    label = valueText(value.pillar ?? value.driver ?? value.name ?? value.label ?? value.key, `Driver ${index + 1}`);
    sourceState = valueText(value.pillar_posture ?? value.state ?? value.status ?? value.band ?? value.state_label ?? value.classification, "");
    detail = valueText(value.description ?? value.detail ?? value.basis ?? value.rationale ?? value.reason, "");
    verificationState = valueText(value.verification_state, "");
    verificationBand = valueText(value.verification_band, "");
    snapshotState = valueText(value.snapshot_state, "");
    snapshotGeneratedAt = valueText(value.snapshot_generated_at, "");
    dependencyHealth = valueText(value.dependency_health, "");
    lifecycle = valueText(value.lifecycle, "");
    snapshotId = valueText(value.snapshot_id, "");
    certificateId = valueText(value.certificate_id, "");
    verifiedAt = valueText(value.verified_at, "");
    source = valueText(value.source, "");
    analyticsMaterialized = valueText(value.analytics_materialized, "");
    analyticsState = valueText(value.analytics_state, "");
    freshnessState = valueText(value.freshness_state, "");
    dependencyState = valueText(value.dependency_state, "");
    coverageState = valueText(value.coverage_state, "");
    authorityState = valueText(value.authority_state, "");
    revalidationState = valueText(value.revalidation_state, "");
    provenance = asRecord(value.provenance);
    limitations = stringList(value.limitations);
    sourceWording = sourceState ? `Canonical Trust Intelligence pillar posture: ${sourceState}` : detail;
    if (!sourceWording) sourceWording = valueText(value.value ?? value.assessment ?? value.summary, "");
  } else {
    return null;
  }

  const classification = classifyDriverBand(sourceState || detail || sourceWording);
  return {
    id: `${label}-${index}`,
    label: titleCase(label, label || `Driver ${index + 1}`),
    detail,
    sourceState,
    displayState: sourceState ? titleCase(sourceState, sourceState) : classification.label,
    band: classification.band,
    sourceWording: sourceWording || detail || sourceState || "No canonical Trust Intelligence posture was supplied.",
    verificationState,
    verificationBand,
    snapshotState,
    snapshotGeneratedAt,
    dependencyHealth,
    lifecycle,
    snapshotId,
    certificateId,
    verifiedAt,
    source,
    analyticsMaterialized,
    analyticsState,
    freshnessState,
    dependencyState,
    coverageState,
    authorityState,
    revalidationState,
    provenance,
    limitations,
  };
}

function parseDriverRows(value: unknown): DriverRow[] {
  let rows: unknown[] = [];

  if (Array.isArray(value)) {
    rows = value;
  } else if (isRecord(value)) {
    rows = Object.entries(value).map(([label, item]) => {
      if (typeof item === "string") return `${label}: ${item}`;
      if (isRecord(item)) return { label, ...item };
      return null;
    }).filter((item) => item !== null);
  } else if (typeof value === "string" && value.trim()) {
    rows = value.split(/\r?\n/).map((item) => item.trim()).filter(Boolean);
  }

  return rows.map((item, index) => driverRow(item, index))
    .filter((item): item is DriverRow => Boolean(item));
}

const DRIVER_BAND_STYLE: Record<DriverBand, {
  card: string;
  panel: string;
  badge: string;
  bar: string;
}> = {
  developing: {
    card: "border-blue-200 bg-blue-50/40",
    panel: "border-blue-200 bg-blue-50",
    badge: "border-blue-200 bg-white text-blue-900",
    bar: "bg-blue-500",
  },
  limited: {
    card: "border-amber-200 bg-amber-50/40",
    panel: "border-amber-200 bg-amber-50",
    badge: "border-amber-200 bg-white text-amber-900",
    bar: "bg-amber-500",
  },
  established: {
    card: "border-teal-200 bg-teal-50/40",
    panel: "border-teal-200 bg-teal-50",
    badge: "border-teal-200 bg-white text-teal-900",
    bar: "bg-teal-500",
  },
  insufficient: {
    card: "border-orange-200 bg-orange-50/40",
    panel: "border-orange-200 bg-orange-50",
    badge: "border-orange-200 bg-white text-orange-900",
    bar: "bg-orange-500",
  },
  source: {
    card: "border-slate-200 bg-slate-50",
    panel: "border-slate-200 bg-white",
    badge: "border-slate-200 bg-white text-slate-800",
    bar: "bg-cyan-500",
  },
};

function DriverStateProfileGraph({ drivers }: { drivers: DriverRow[] }) {
  const labels: Array<{ band: DriverBand; label: string }> = [
    { band: "established", label: "Established / supported" },
    { band: "developing", label: "Developing / not yet established" },
    { band: "limited", label: "Limited / conditional" },
    { band: "insufficient", label: "Insufficient / not established" },
    { band: "source", label: "Other source wording" },
  ];
  const total = drivers.length;
  const counts = labels.map((item) => ({
    ...item,
    count: drivers.filter((driver) => driver.band === item.band).length,
  })).filter((item) => item.count > 0);

  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-950 p-4 text-white sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-white/10 pb-3">
        <div>
          <div className="text-[9px] font-semibold uppercase tracking-[0.18em] text-cyan-300">Canonical Trust Intelligence pillar-posture profile</div>
          <h4 className="mt-1 text-sm font-semibold text-white">Lower-pillar posture classifications</h4>
        </div>
        <div className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-right">
          <div className="text-[9px] uppercase tracking-[0.12em] text-slate-400">Evaluated pillars</div>
          <div className="mt-0.5 text-lg font-semibold tabular-nums text-white">{total}</div>
        </div>
      </div>

      {counts.length ? (
        <div className="mt-4 space-y-3">
          {counts.map((item) => {
            const width = total > 0 ? (item.count / total) * 100 : 0;
            return (
              <div key={item.band} className="grid gap-2 sm:grid-cols-[minmax(0,220px)_minmax(0,1fr)_32px] sm:items-center">
                <div className="text-xs leading-5 text-slate-200">{item.label}</div>
                <div className="h-2.5 overflow-hidden rounded-full bg-slate-800">
                  <div
                    className={`h-full rounded-full ${DRIVER_BAND_STYLE[item.band].bar}`}
                    style={{ width: `${width}%` }}
                    aria-label={`${item.label}: ${item.count} of ${total} driver statements`}
                  />
                </div>
                <div className="text-right text-xs font-semibold tabular-nums text-white">{item.count}</div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="mt-4 rounded-xl border border-dashed border-slate-700 p-4 text-sm text-slate-300">
          No primary-driver statements were supplied, so no distribution can be calculated.
        </div>
      )}

      <p className="mt-4 border-t border-white/10 pt-3 text-[11px] leading-5 text-slate-400">
        Bands summarize Trust Intelligence-derived lower-pillar posture classifications. They are not source quotations, independent verification results, rankings, confidence values or a universal trust score.
      </p>
    </div>
  );
}

function RelianceContextProfile({
  currentState, currentConfidence, currentReadiness, formalTemporalState, affectedPillars, contextualSignals, stateBasis,
}: {
  currentState: unknown;
  currentConfidence: unknown;
  currentReadiness: unknown;
  formalTemporalState: unknown;
  affectedPillars: string[];
  contextualSignals: string[];
  stateBasis: string[];
}) {
  const dimensions = [
    { label: "Institutional posture", value: currentState, tone: "border-cyan-800 bg-cyan-950/50 text-cyan-100" },
    { label: "Confidence", value: currentConfidence, tone: "border-teal-800 bg-teal-950/50 text-teal-100" },
    { label: "Readiness", value: currentReadiness, tone: "border-blue-800 bg-blue-950/50 text-blue-100" },
    { label: "Temporal revalidation", value: formalTemporalState, tone: "border-amber-800 bg-amber-950/40 text-amber-100" },
  ];

  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-950 p-4 text-white sm:p-5">
      <div className="border-b border-white/10 pb-3">
        <div className="text-[9px] font-semibold uppercase tracking-[0.18em] text-cyan-300">Reliance context</div>
        <h4 className="mt-1 text-sm font-semibold text-white">Distinct institutional dimensions</h4>
        <p className="mt-1 text-xs leading-5 text-slate-400">Each dimension is presented independently; contextual pressure is not formal Temporal Trust scope and no combined readiness or trust score is calculated.</p>
      </div>

      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        {dimensions.map((dimension) => (
          <div key={dimension.label} className={`min-w-0 rounded-xl border p-3 ${dimension.tone}`}>
            <div className="text-[9px] font-semibold uppercase tracking-[0.13em] opacity-80">{dimension.label}</div>
            <div className="mt-1.5 break-words text-sm font-semibold"><ReadableValue value={dimension.value ?? "Not established"} /></div>
          </div>
        ))}
      </div>

      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <div className="rounded-xl border border-slate-700 bg-slate-900 p-3">
          <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-400">Contextual affected pillars</div>
          {affectedPillars.length ? (
            <div className="mt-2 flex flex-wrap gap-2">
              {affectedPillars.map((pillar) => <span key={pillar} className="rounded-full border border-cyan-800 bg-cyan-950 px-2.5 py-1 text-xs text-cyan-100">{titleCase(pillar, pillar)}</span>)}
            </div>
          ) : <div className="mt-2 text-xs text-slate-400">No affected pillars explicitly supplied.</div>}
        </div>
        <div className="rounded-xl border border-slate-700 bg-slate-900 p-3">
          <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-400">Diagnostic reconsideration signals</div>
          {contextualSignals.length ? (
            <ul className="mt-2 space-y-1.5">
              {contextualSignals.map((reason, index) => <li key={`${reason}-${index}`} className="break-words text-xs leading-5 text-slate-200">{displayUiText(reason)}</li>)}
            </ul>
          ) : <div className="mt-2 text-xs text-slate-400">No reason explicitly supplied.</div>}
        </div>
      </div>

      {stateBasis.length ? (
        <div className="mt-3 rounded-xl border border-slate-700 bg-slate-900 p-3">
          <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-400">Canonical decision basis</div>
          <ul className="mt-2 space-y-1">
            {stateBasis.map((basis, index) => <li key={`${basis}-${index}`} className="break-words text-xs leading-5 text-slate-200">{displayUiText(basis)}</li>)}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

function ComparisonTile({

  label,

  prior,

  current,

}: {

  label: string;

  prior: unknown;

  current: unknown;

}) {

  return (

    <article className="min-w-0 rounded-xl border border-slate-200 bg-white p-4">

      <div className="text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">{label}</div>

      <div className="mt-3 grid min-w-0 gap-3 sm:grid-cols-2">

        <div className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-3">

          <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Prior</div>

          <div className="mt-1.5 break-words text-sm font-semibold leading-5 text-slate-800">

            <ReadableValue value={prior} />

          </div>

        </div>

        <div className="min-w-0 rounded-lg border border-cyan-200 bg-cyan-50/50 p-3">

          <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-cyan-800">Current</div>

          <div className="mt-1.5 break-words text-sm font-semibold leading-5 text-slate-900">

            <ReadableValue value={current} />

          </div>

        </div>

      </div>

    </article>

  );

}

function PillarTags({ title, values }: { title: string; values: string[] }) {

  return (

    <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-4">

      <div className="text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">{title}</div>

      {values.length ? (

        <div className="mt-3 flex flex-wrap gap-2">

          {values.map((value) => (

            <span

              key={value}

              className="inline-flex max-w-full items-center rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-700"

            >

              {titleCase(value, value)}

            </span>

          ))}

        </div>

      ) : (

        <div className="mt-3 text-sm text-slate-500">None explicitly supplied.</div>

      )}

    </div>

  );

}

function GraphGroup({
  graphs, keys, title, description, fallbackTitle, fallbackDescription, fallback,
}: {
  graphs: RecordValue;
  keys: readonly string[];
  title: string;
  description: string;
  fallbackTitle?: string;
  fallbackDescription?: string;
  fallback?: ReactNode;
}) {
  const selected = selectGraphs(graphs, keys);
  if (!Object.keys(selected).length) {
    return (
      <SectionCard title={fallbackTitle ?? title} description={fallbackDescription ?? description}>
        {fallback ?? (
          <EmptyState
            title="No governed graph payload supplied"
            description="No source graph is available for this view. Decision Context does not invent historical observations or causal relationships."
          />
        )}
      </SectionCard>
    );
  }

  return (
    <TrustIntelligenceGraphGallery
      graphs={selected}
      title={title}
      visualizationTitle="Source graph details"
    />
  );
}

function TraceNode({

  index,

  label,

  value,

  detail,

  emphasis = "neutral",

}: {

  index: string;

  label: string;

  value: unknown;

  detail: string;

  emphasis?: "neutral" | "cyan" | "amber";

}) {

  const emphasisClass = emphasis === "cyan"

    ? "border-cyan-200 bg-cyan-50/45"

    : emphasis === "amber"

      ? "border-amber-200 bg-amber-50/40"

      : "border-slate-200 bg-white";

  return (

    <article className={`min-w-0 rounded-xl border p-3.5 shadow-[0_8px_24px_-24px_rgba(15,23,42,0.4)] ${emphasisClass}`}>

      <div className="flex items-center gap-2 text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">

        <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-slate-300 bg-white text-[9px] text-slate-700">{index}</span>

        <span>{label}</span>

      </div>

      <div className="mt-2 break-words text-sm font-semibold leading-5 text-slate-900">

        <ReadableValue value={value} />

      </div>

      <p className="mt-2 break-words text-[11px] leading-5 text-slate-600">{detail}</p>

    </article>

  );

}

function TraceArrow() {

  return (

    <div className="flex items-center justify-center text-lg text-slate-400" aria-hidden="true">

      <span className="hidden xl:inline">→</span>

      <span className="xl:hidden">↓</span>

    </div>

  );

}

function DiligenceDeltaTrace({

  priorState,

  currentState,

  deltaStatus,

  changedDimensions,

  affectedPillars,

  affectedClaimIds,

  formalTemporalState,

  contextualSignals,

  priorObservedAt,

  currentObservedAt,

}: {

  priorState: unknown;

  currentState: unknown;

  deltaStatus: unknown;

  changedDimensions: string[];

  affectedPillars: string[];

  affectedClaimIds: string[];

  formalTemporalState: unknown;

  contextualSignals: string[];

  priorObservedAt: unknown;

  currentObservedAt: unknown;

}) {

  const presentation = useTIWorkspacePresentation();
  const normalizedDelta = String(deltaStatus ?? "").trim().toUpperCase();

  const deltaDetail = changedDimensions.length

    ? `${changedDimensions.length} source-recorded changed dimension${changedDimensions.length === 1 ? "" : "s"}: ${changedDimensions.map((item) => titleCase(item, item)).join(" · ")}`

    : normalizedDelta === "NO_CHANGE"

      ? "The canonical diligence delta records no changed dimensions."

      : "No changed-dimension list was supplied by the comparison contract.";

  const scopeParts = [

    affectedPillars.length ? `Pillars: ${affectedPillars.map((item) => titleCase(item, item)).join(" · ")}` : "No affected pillars explicitly supplied",

    affectedClaimIds.length ? `Claims: ${affectedClaimIds.join(" · ")}` : "No affected claim IDs explicitly supplied",

  ];

  const revalidationDetail = contextualSignals.length

    ? `${contextualSignals.length} Trust Intelligence-derived contextual reconsideration signal${contextualSignals.length === 1 ? "" : "s"}: ${contextualSignals.map((item) => displayUiText(item)).join(" · ")}`

    : "No separately classified Trust Intelligence reconsideration signals supplied. Temporal Trust remains authoritative for formal revalidation state.";

  return (

    <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-[0_14px_34px_-30px_rgba(15,23,42,0.5)]" aria-label="Diligence delta trace">

      <div className="border-b border-slate-200 bg-slate-50/80 px-4 py-4 sm:px-5">

        <div className="text-[9px] font-semibold uppercase tracking-[0.18em] text-cyan-800">Institutional decision trace</div>

        <h3 className="mt-1 text-base font-semibold tracking-tight text-slate-950">Diligence delta and reliance path</h3>

        <p className="mt-1 max-w-5xl text-xs leading-5 text-slate-600">

          A source-grounded inspection sequence from the prior relying state to the current context, contextual pillar pressure and formal temporal review. Connectors indicate reading order only; they do not assert causality or create a revalidation decision.

        </p>

      </div>

      <div className="grid grid-cols-1 gap-2 p-3 sm:p-4 xl:grid-cols-[minmax(0,1fr)_18px_minmax(0,1fr)_18px_minmax(0,1fr)_18px_minmax(0,1fr)_18px_minmax(0,1fr)]">

        <TraceNode

          index="01"

          label="Prior relying state"

          value={priorState}

          detail={`Prior observation: ${presentation.formatTimestamp(priorObservedAt, "Not supplied")}`}

        />

        <TraceArrow />

        <TraceNode

          index="02"

          label="Current canonical state"

          value={currentState}

          detail={`Current observation: ${presentation.formatTimestamp(currentObservedAt, "Not supplied")}`}

          emphasis="cyan"

        />

        <TraceArrow />

        <TraceNode

          index="03"

          label="Recorded diligence delta"

          value={deltaStatus}

          detail={deltaDetail}

        />

        <TraceArrow />

        <TraceNode

          index="04"

          label="Contextual scope"

          value={affectedPillars.length ? affectedPillars.map((item) => titleCase(item, item)).join(" · ") : "Not established"}

          detail={scopeParts.join(". ")}

        />

        <TraceArrow />

        <TraceNode

          index="05"

          label="Formal temporal determination"

          value={formalTemporalState}

          detail={revalidationDetail}

          emphasis="amber"

        />

      </div>

      <div className="border-t border-slate-100 px-4 py-3 text-[10px] leading-5 text-slate-500 sm:px-5">

        Canonical owners remain unchanged: Trust Intelligence presents the diligence context; Temporal Trust owns formal materiality and revalidation determinations. Missing history or relationships are not inferred.

      </div>

    </section>

  );

}

export default function TrustIntelligenceTI08DecisionContext({
  data,
  graphs: suppliedGraphs,
  eliteAnalytics: suppliedEliteAnalytics,
  decisionContextSupport: suppliedDecisionContextSupport,
  canonicalState: suppliedCanonicalState,
  metadata: suppliedMetadata,
  temporalContext: suppliedTemporalContext,
  methodologyVersion: suppliedMethodologyVersion,
  workspaceId,
  claimId,
  versionNumber,
}: Props) {
  const presentation = useTIWorkspacePresentation();
  // Support flattened projections and domain/subdomain API envelopes.
  // Canonical projection values take precedence over wrapper metadata.
  const root = asRecord(data);
  const nestedData = asRecord(root.data);
  const nestedSubdomain = asRecord(root.subdomain);
  const nestedSubdomainData = asRecord(nestedSubdomain.data);
  const rootSubdomains = asRecord(root.subdomains);
  const decisionSubdomain = asRecord(
    rootSubdomains["decision-context"] ?? rootSubdomains.decision_context,
  );
  const view = {
    ...root,
    ...nestedData,
    ...nestedSubdomain,
    ...decisionSubdomain,
    ...nestedSubdomainData,
  };
  const context = asRecord(view.decision_context ?? view.context ?? view);

  const delta = asRecord(view.diligence_delta ?? context.diligence_delta);

  const canonical = suppliedCanonicalState && Object.keys(suppliedCanonicalState).length

    ? suppliedCanonicalState

    : asRecord(view.canonical_state);

  const canonicalReadiness = asRecord(canonical.readiness);

  const eliteAnalytics = suppliedEliteAnalytics && Object.keys(suppliedEliteAnalytics).length
    ? suppliedEliteAnalytics
    : asRecord(view.elite_analytics);

  const metadata = suppliedMetadata && Object.keys(suppliedMetadata).length

    ? suppliedMetadata

    : asRecord(view.metadata);

  const provenance = asRecord(view.provenance);

  const temporalContext = suppliedTemporalContext && Object.keys(suppliedTemporalContext).length

    ? suppliedTemporalContext

    : asRecord(canonical.temporal_context ?? metadata.temporal_context ?? view.temporal_context);

  const graphs = {
    ...collectGraphPayloads(view),
    ...collectGraphPayloads(suppliedEliteAnalytics),
    ...collectGraphPayloads(suppliedGraphs),
  };

  const currentState = chooseValue(delta.current_state, canonical.current_state, view.current_state);

  const priorState = chooseValue(delta.prior_state, canonical.historical_state, temporalContext.prior_state);

  const currentConfidence = chooseValue(delta.current_confidence, canonical.confidence);

  const priorConfidence = delta.prior_confidence;

  const currentReadiness = chooseValue(

    delta.current_readiness,

    canonicalReadiness.state,

    view.readiness_state,

    canonical.readiness_state,

  );

  const priorReadiness = delta.prior_readiness;

  const revalidationState = chooseValue(

    delta.revalidation_state,

    temporalContext.revalidation_trigger_state,

    temporalContext.revalidation_state,

    view.revalidation_state,

  );

  const deltaStatus = chooseValue(delta.status, context.diligence_delta_status);

  const changedDimensions = stringList(delta.changed_dimensions);

  const decisionContextSupport = suppliedDecisionContextSupport && Object.keys(suppliedDecisionContextSupport).length
    ? suppliedDecisionContextSupport
    : asRecord(view.decision_context_support ?? root.decision_context_support);
  const stateDetermination = asRecord(
    context.state_determination ??
    view.state_determination ??
    decisionContextSupport.state_determination ??
    canonical.state_determination ??
    eliteAnalytics.state_determination,
  );
  const confidenceContext = asRecord(
    context.confidence_context ?? view.confidence_context ?? decisionContextSupport.confidence_context,
  );
  const confidenceDimensions = asRecord(
    confidenceContext.dimensions ??
    canonical.confidence_dimensions ??
    decisionContextSupport.confidence_dimensions ??
    asRecord(eliteAnalytics.confidence).dimensions,
  );
  const confidenceTrace = asRecord(
    confidenceContext.determination_trace ?? confidenceDimensions._determination_trace,
  );
  const confidenceTraceInputs = asRecord(confidenceTrace.inputs);
  const confidenceRequiredPillars = typeof confidenceTraceInputs.required === "number" && Number.isFinite(confidenceTraceInputs.required)
    ? confidenceTraceInputs.required
    : null;
  const readinessContext = asRecord(
    context.readiness_context ?? view.readiness_context ?? decisionContextSupport.readiness_context ?? canonicalReadiness,
  );
  const driverInventory = asRecord(context.primary_driver_inventory ?? view.primary_driver_inventory);
  const primaryDriverPayload = chooseValue(
    context.primary_driver_register,
    view.primary_driver_register,
    canonical.pillar_states,
    context.primary_drivers,
    view.primary_drivers,
    canonical.primary_drivers,
    asRecord(view.driver_context).primary_drivers,
  );
  const parsedDrivers = parseDriverRows(primaryDriverPayload);

  const affectedPillars = uniqueStrings(
    context.contextual_affected_pillars,
    context.affected_pillars,
    delta.affected_pillars,
    view.affected_pillars,
  );
  const formalTemporal = asRecord(context.formal_temporal_revalidation ?? view.formal_temporal_revalidation);
  const formalTemporalState = chooseValue(
    formalTemporal.state,
    revalidationState,
    temporalContext.revalidation_trigger_state,
    "NOT_ESTABLISHED",
  );
  const contextualSignalsValue = chooseValue(
    context.contextual_reconsideration_signals,
    view.contextual_reconsideration_signals,
  );
  const contextualSignalsSupplied = Array.isArray(contextualSignalsValue);
  const contextualSignals = contextualSignalsSupplied ? uniqueStrings(contextualSignalsValue) : [];
  const legacyCombinedReasons = contextualSignalsSupplied
    ? []
    : uniqueStrings(
        context.legacy_combined_reconsideration_reasons,
        view.legacy_combined_reconsideration_reasons,
        context.revalidation_reasons,
        view.revalidation_reasons,
        delta.revalidation_reasons,
      );
  const formalAffectedPillars = uniqueStrings(formalTemporal.affected_pillars, temporalContext.affected_pillars);
  const formalMinimumScopes = uniqueStrings(formalTemporal.minimum_revalidation_scopes, temporalContext.minimum_revalidation_scopes);
  const formalTriggerReferences = uniqueStrings(formalTemporal.formal_trigger_references, context.formal_trigger_references);
  const formalTriggerReasons = uniqueStrings(
    formalTemporal.formal_trigger_reasons,
    context.formal_temporal_trigger_reasons,
    view.formal_temporal_trigger_reasons,
  );

  const stateBasis = uniqueStrings(context.state_basis, view.state_basis, canonical.state_basis);

  const limitations = uniqueStrings(

    context.material_limitations,

    delta.limitations,

    view.limitations,

    metadata.limitations,

  );

  const generatedAt = chooseValue(provenance.generated_at, metadata.generated_at, view.generated_at);

  const temporalComparison = asRecord(context.temporal_comparison ?? view.temporal_comparison);
  const priorObservedAt = chooseValue(delta.prior_observed_at, temporalContext.prior_observed_at);

  const currentObservedAt = chooseValue(delta.current_observed_at, temporalContext.current_observed_at);
  const priorGeneratedAt = chooseValue(temporalComparison.prior_generated_at, temporalContext.prior_generated_at);
  const currentGeneratedAt = chooseValue(temporalComparison.current_generated_at, provenance.generated_at, metadata.generated_at, view.generated_at, temporalContext.current_generated_at);

  const snapshotId = chooseValue(metadata.snapshot_id, metadata.composite_snapshot_id, view.snapshot_id);

  const projectionVersion = chooseValue(metadata.projection_version, view.projection_version);

  const methodologyVersion = chooseValue(
    suppliedMethodologyVersion,
    metadata.methodology_version,
    canonical.methodology_version,
    view.methodology_version,
  );

  const deltaBasis = chooseValue(delta.basis, view.basis, provenance.basis);

  const institutionalUse = chooseValue(view.institutional_use, asRecord(metadata.reliance_boundary).institutional_use);

  const recommendation = view.investment_recommendation;

  const relianceBoundary = asRecord(metadata.reliance_boundary);

  const universalScorePolicy = chooseValue(

    relianceBoundary.universal_numeric_trust_score,

    view.universal_numeric_trust_score,

    false,

  );

  const browserSynthesisPolicy = chooseValue(

    relianceBoundary.browser_side_synthesis,

    view.browser_side_synthesis,

    false,

  );

  const availability = asRecord(view.availability);

  const currentConfidenceLabel = valueText(currentConfidence, "Not established");

  const currentReadinessLabel = valueText(currentReadiness, "Not established");

  return (

    <div className="space-y-5">

      <section className="overflow-hidden rounded-3xl border border-slate-800 bg-gradient-to-br from-slate-950 via-slate-900 to-slate-800 shadow-[0_22px_60px_-48px_rgba(8,145,178,0.55)]">

        <div className="grid gap-5 p-5 md:p-6 xl:grid-cols-[minmax(0,1fr)_300px] xl:items-start">

          <div className="min-w-0">

            <div className="text-[9px] font-semibold uppercase tracking-[0.2em] text-cyan-300">Institutional decision brief</div>

            <div className="mt-2 flex flex-wrap items-center gap-2.5">

              <h3 className="text-xl font-semibold tracking-[-0.025em] text-white">Institutional decision and reliance context</h3>

              {deltaStatus ? <StateBadge value={deltaStatus} /> : <StateBadge value="NOT_ESTABLISHED" />}

            </div>

            <p className="mt-3 max-w-4xl text-sm leading-6 text-slate-300">

              A governed explanation of the present institutional posture, recorded prior-to-current comparison, principal drivers, review context and limits on reliance. This surface presents source determinations; it does not issue an investment recommendation.

            </p>

            <div className="mt-4 flex flex-wrap gap-2 text-xs text-slate-600">

              {workspaceId !== undefined && workspaceId !== null ? <span className="rounded-full border border-slate-200 bg-white px-3 py-1.5">Workspace {String(workspaceId)}</span> : null}

              {claimId !== undefined && claimId !== null ? <span className="rounded-full border border-slate-200 bg-white px-3 py-1.5">Claim {String(claimId)}</span> : null}

              {versionNumber !== undefined && versionNumber !== null ? <span className="rounded-full border border-slate-200 bg-white px-3 py-1.5">Version {String(versionNumber)}</span> : null}

              {generatedAt ? <span className="rounded-full border border-slate-200 bg-white px-3 py-1.5">As of {presentation.formatTimestamp(generatedAt, String(generatedAt))}</span> : null}

            </div>

          </div>

          <div className="min-w-0 rounded-2xl border border-slate-700 bg-slate-900 p-4 text-white">

            <div className="text-[9px] font-semibold uppercase tracking-[0.17em] text-cyan-300">Current institutional posture</div>

            <div className="mt-2 break-words text-2xl font-semibold tracking-tight">{titleCase(currentState)}</div>

            <div className="mt-4 grid grid-cols-2 gap-3 border-t border-white/10 pt-3">

              <div className="min-w-0">

                <div className="text-[9px] uppercase tracking-[0.13em] text-slate-400">Confidence</div>

                <div className="mt-1 break-words text-sm font-semibold text-slate-100">{titleCase(currentConfidenceLabel)}</div>

              </div>

              <div className="min-w-0">

                <div className="text-[9px] uppercase tracking-[0.13em] text-slate-400">Readiness</div>

                <div className="mt-1 break-words text-sm font-semibold text-slate-100">{titleCase(currentReadinessLabel)}</div>

              </div>

            </div>

            <p className="mt-3 text-[11px] leading-5 text-slate-400">

              Posture, confidence and readiness remain distinct canonical dimensions; no combined score is produced here.

            </p>

          </div>

        </div>

      </section>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">

        <MetricCard label="Diligence delta status" value={deltaStatus} accent={String(deltaStatus ?? "").toUpperCase() === "NO_CHANGE" ? "teal" : "blue"} />

        <MetricCard label="Prior institutional state" value={priorState} accent="slate" />

        <MetricCard label="Current institutional state" value={currentState} accent="blue" />

        <MetricCard label="Current confidence" value={currentConfidence} accent="teal" />

        <MetricCard label="Temporal revalidation state" value={revalidationState} accent="amber" />

      </div>

      <SectionCard

        title="Prior-to-current institutional assessment"

        description="Only the values and change dimensions supplied by the canonical diligence delta are presented. The interface does not infer a better or worse direction from categorical labels."

      >

        <div className="grid gap-3 xl:grid-cols-3">

          <ComparisonTile label="Institutional state" prior={priorState} current={currentState} />

          <ComparisonTile label="Confidence" prior={priorConfidence} current={currentConfidence} />

          <ComparisonTile label="Readiness" prior={priorReadiness} current={currentReadiness} />

        </div>

        <div className="mt-4 grid gap-3 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,0.85fr)]">

          <div className="min-w-0 rounded-xl border border-slate-200 bg-slate-50 p-4">

            <div className="text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">Changed dimensions recorded by source</div>

            {changedDimensions.length ? (

              <div className="mt-3 flex flex-wrap gap-2">

                {changedDimensions.map((dimension) => <span key={dimension} className="rounded-full border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-950">{titleCase(dimension, dimension)}</span>)}

              </div>

            ) : (

              <p className="mt-3 text-sm leading-6 text-slate-600">

                {String(deltaStatus ?? "").toUpperCase() === "NO_CHANGE"

                  ? "The canonical diligence delta reports no changed dimensions."

                  : "No changed-dimension list was supplied by the canonical diligence delta."}

              </p>

            )}

          </div>

          <div className="min-w-0 rounded-xl border border-slate-200 bg-slate-50 p-4">

            <div className="text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">Comparison basis</div>

            <div className="mt-2 break-words text-sm font-semibold leading-6 text-slate-900"><ReadableValue value={deltaBasis} /></div>

            <div className="mt-2 text-xs leading-5 text-slate-500">

              Prior observation: {presentation.formatTimestamp(priorObservedAt, "Not supplied by the comparison contract")}.

              {" "}Current observation: {presentation.formatTimestamp(currentObservedAt, "Not supplied by the comparison contract")}.

            </div>

          </div>

        </div>

      </SectionCard>

      <div className="space-y-5">
        <SectionCard
          title="Canonical institutional state determination"
          description="The selected posture and its rule trace come from the canonical Trust Intelligence state-selection engine. This page explains the determination; it does not recompute it."
        >
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Field label="Selected institutional state" value={stateDetermination.selected_state ?? currentState} emphasize />
            <Field label="Determination rule" value={displayUiText(chooseValue(stateDetermination.rule_name, "Not supplied by this materialized record"))} />
            <Field label="Rule version" value={chooseValue(stateDetermination.rule_version, "Not supplied by this materialized record")} />
            <Field label="Rule code" value={displayUiText(chooseValue(stateDetermination.rule_code, "Not supplied by this materialized record"))} />
            <Field label="Evaluated lower pillars" value={stateDetermination.evaluated_pillar_count ?? driverInventory.evaluated_lower_pillar_count} />
            <Field label="Current dependencies" value={chooseValue(stateDetermination.current_dependency_count, "Not supplied by this materialized record")} />
            <Field label="Determination owner" value={stateDetermination.owner ?? "TRUST_INTELLIGENCE"} />
            <Field label="Methodology version" value={methodologyVersion} />
          </div>
          {stateDetermination.interpretation ? (
            <div className="mt-4 rounded-xl border border-cyan-200 bg-cyan-50/60 p-4">
              <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-cyan-900">Canonical interpretation</div>
              <p className="mt-2 text-sm leading-6 text-slate-800">{displayUiText(stateDetermination.interpretation)}</p>
            </div>
          ) : (
            <EmptyState title="Detailed determination trace not included" description="The selected posture is available from the canonical state. The rule name, version, code and interpretation were not included in this materialized record, so they are not reconstructed from the displayed posture or driver cards." />
          )}
          <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            <PillarTags title="Blocking pillars" values={stringList(stateDetermination.blocking_pillars)} />
            <PillarTags title="Limiting pillars" values={stringList(stateDetermination.limiting_pillars)} />
            <PillarTags title="Stale pillars" values={stringList(stateDetermination.stale_pillars)} />
            <PillarTags title="Developing pillars" values={stringList(stateDetermination.developing_pillars)} />
            <PillarTags title="Established pillars" values={stringList(stateDetermination.established_pillars)} />
            <PillarTags title="Supported pillars" values={stringList(stateDetermination.supported_pillars)} />
          </div>
          {stringList(stateDetermination.selection_basis).length ? (
            <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Selection basis</div>
              <ul className="mt-2 space-y-1.5">
                {stringList(stateDetermination.selection_basis).map((item, index) => <li key={`${item}-${index}`} className="text-xs leading-5 text-slate-700">• {displayUiText(item)}</li>)}
              </ul>
            </div>
          ) : null}
        </SectionCard>

        <div className="grid items-start gap-5 xl:grid-cols-2">
          <SectionCard
            title="Confidence basis and evidence dimensions"
            description="Confidence remains the canonical Trust Intelligence classification. Its availability proportions, selection trace and binding conditions are exposed separately; they are not a weighted evidence score."
          >
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Current confidence" value={confidenceContext.state ?? currentConfidence} emphasize />
              <Field label="Selection rule" value={displayUiText(confidenceTrace.rule_id ?? "CANONICAL_TI_CONFIDENCE_SELECTION")} />
              <Field label="Rule version" value={confidenceTrace.rule_version} />
              <Field label="Selected rule branch" value={confidenceTrace.selected_branch} />
            </div>
            <div className="mt-4 grid gap-3 sm:grid-cols-2">
              {Object.entries(confidenceDimensions).filter(([key, value]) => !key.startsWith("_") && value !== null && value !== undefined).map(([key, value]) => {
                const isRatio = CONFIDENCE_RATIO_FIELDS.has(key) && typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 1;
                const ratioDetail = isRatio
                  ? confidenceRequiredPillars && confidenceRequiredPillars > 0
                    ? `${Math.round(value * confidenceRequiredPillars)} of ${confidenceRequiredPillars} required canonical pillar inputs; availability or coverage only, not confidence strength.`
                    : "Availability or coverage proportion; not confidence strength."
                  : undefined;
                return <Field key={key} label={titleCase(key.replace(/_/g, " "))} value={isRatio ? formatConfidenceRatio(value) : value} detail={ratioDetail} />;
              })}
            </div>
            <div className="mt-4 grid gap-3 sm:grid-cols-2">
              <PillarTags title="Positive conditions" values={stringList(confidenceTrace.positive_conditions)} />
              <PillarTags title="Binding / constraining conditions" values={uniqueStrings(confidenceTrace.binding_conditions, confidenceTrace.constraining_conditions)} />
            </div>
            {confidenceTrace.interpretation ? <p className="mt-3 rounded-lg border border-cyan-100 bg-cyan-50/50 p-3 text-xs leading-5 text-slate-700">{displayUiText(confidenceTrace.interpretation)}</p> : null}
          </SectionCard>

          <SectionCard
            title="Readiness basis, blockers and limitations"
            description="Readiness is an independent canonical determination. The interface displays its supplied basis and constraints without deriving a new readiness result."
          >
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Current readiness" value={readinessContext.state ?? currentReadiness} emphasize />
              <Field label="Readiness basis owner" value={readinessContext.owner ?? "TRUST_INTELLIGENCE"} />
            </div>
            <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Basis statements</div>
              {stringList(readinessContext.basis).length ? <ul className="mt-2 space-y-1.5">{stringList(readinessContext.basis).map((item, index) => <li key={`${item}-${index}`} className="text-xs leading-5 text-slate-700">• {displayUiText(item)}</li>)}</ul> : <p className="mt-2 text-xs text-slate-500">Readiness basis not supplied.</p>}
            </div>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <PillarTags title="Readiness blockers" values={stringList(readinessContext.blockers)} />
              <PillarTags title="Readiness limitations" values={stringList(readinessContext.limitations)} />
            </div>
          </SectionCard>
        </div>

        <SectionCard
          title="Institutional decision basis"
          description="Canonical state-basis statements supporting the selected institutional posture. These statements are presented separately from verification inputs and do not become weights or a new score."
        >
          {stateBasis.length ? (
            <div className="grid gap-2 md:grid-cols-2">
              {stateBasis.map((basis, index) => (
                <div key={`${basis}-${index}`} className="grid min-w-0 gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3 sm:grid-cols-[minmax(90px,0.24fr)_minmax(0,1fr)]">
                  <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Basis {String(index + 1).padStart(2, "0")}</div>
                  <div className="break-words text-sm leading-6 text-slate-800">{displayUiText(basis)}</div>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState title="Decision basis not established" description="No explicit state-basis list was supplied in the current decision-context projection." />
          )}
        </SectionCard>

        <SectionCard
          title="Canonical lower-pillar driver register"
          description="These are Trust Intelligence-derived posture classifications for the eleven lower-pillar dependencies. Trust Intelligence is the synthesis node and is intentionally excluded from its own driver denominator. Upstream verification states and source lineage are shown separately."
        >
          <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Field label="Lower-pillar inventory" value={driverInventory.expected_lower_pillar_count ?? 11} />
            <Field label="Evaluated pillar records" value={driverInventory.evaluated_lower_pillar_count ?? parsedDrivers.length} />
            <Field label="Missing driver records" value={stringList(driverInventory.missing_pillars).length} />
            <Field label="Driver classification owner" value={context.primary_driver_owner ?? "TRUST_INTELLIGENCE"} />
          </div>
          {parsedDrivers.length ? (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {parsedDrivers.map((driver, index) => {
                const style = DRIVER_BAND_STYLE[driver.band];
                return (
                  <article key={driver.id} className={`min-w-0 rounded-xl border p-4 ${style.card}`}>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-700">{driver.label}</div>
                      <span className="rounded-full border border-slate-300 bg-white px-2 py-1 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Pillar {String(index + 1).padStart(2, "0")}</span>
                    </div>
                    <div className={`mt-3 rounded-lg border p-3 ${style.panel}`}>
                      <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">Trust Intelligence-derived pillar posture</div>
                      <div className="mt-1.5"><span className={`inline-flex max-w-full items-center rounded-full border px-3 py-1.5 text-xs font-semibold ${style.badge}`}>{driver.displayState}</span></div>
                      {driver.detail ? <div className="mt-2 break-words text-xs leading-5 text-slate-600">Classification basis: {displayUiText(driver.detail)}</div> : <div className="mt-2 text-xs leading-5 text-slate-600">Posture supplied by the canonical institutional pillar model.</div>}
                    </div>
                    <details className="mt-3 rounded-lg border border-white/80 bg-white/80 p-3">
                      <summary className="cursor-pointer text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-600">Verification and source lineage</summary>
                      <div className="mt-3 grid gap-2">
                        <Field label="Verification state" value={driver.verificationState} />
                        <Field label="Verification band" value={driver.verificationBand} />
                        <Field label="Snapshot state" value={driver.snapshotState} />
                        <Field label="Dependency health" value={driver.dependencyHealth} />
                        <Field label="Dependency state" value={driver.dependencyState} />
                        <Field label="Freshness state" value={driver.freshnessState} />
                        <Field label="Coverage state" value={driver.coverageState} />
                        <Field label="Analytics state" value={driver.analyticsState} />
                        <Field label="Analytics materialized" value={driver.analyticsMaterialized} />
                        <Field label="Authority state" value={driver.authorityState} />
                        <Field label="Temporal revalidation state" value={driver.revalidationState} />
                        <Field label="Lifecycle" value={driver.lifecycle} />
                        <Field label="Snapshot identity" value={driver.snapshotId} />
                        <Field label="Snapshot generated at" value={driver.snapshotGeneratedAt} />
                        <Field label="Certificate reference" value={driver.certificateId} />
                        <Field label="Verified at" value={driver.verifiedAt} />
                        <Field label="Upstream source" value={driver.source} />
                        {Object.entries(driver.provenance).length ? Object.entries(driver.provenance).map(([key, value]) => <Field key={key} label={`Provenance · ${titleCase(key.replace(/_/g, " "))}`} value={value} />) : null}
                      </div>
                      {driver.limitations.length ? <div className="mt-2"><PillarTags title="Pillar limitations" values={driver.limitations} /></div> : null}
                    </details>
                  </article>
                );
              })}
            </div>
          ) : (
            <EmptyState title="Canonical lower-pillar driver register unavailable" description="No structured pillar posture records were supplied. The page does not infer driver states from the institutional posture or other summary values." />
          )}
          {stringList(driverInventory.missing_pillars).length ? <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">Missing lower-pillar records: {stringList(driverInventory.missing_pillars).map((item) => titleCase(item)).join(" · ")}. Missing records are a coverage condition, not an inferred adverse posture.</div> : null}
        </SectionCard>
      </div>

      <SectionCard
        title="Contextual affected scope and reconsideration signals"
        description="Trust Intelligence identifies contextual pillar pressure and diagnostic signals. These are not Temporal Trust event classifications, formal materiality determinations or minimum reassessment scope."
      >
        <div className="grid gap-3 xl:grid-cols-2">
          <PillarTags title="Contextual pillar pressure · Trust Intelligence-derived" values={affectedPillars} />
          <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">Diagnostic reconsideration signals</div>
            {contextualSignalsSupplied ? (
              contextualSignals.length ? (
                <ul className="mt-3 space-y-2">
                  {contextualSignals.map((signal, index) => <li key={`${signal}-${index}`} className="flex min-w-0 gap-2 rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm leading-6 text-slate-700"><span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" /><span className="min-w-0 break-words">{displayUiText(signal)}</span></li>)}
                </ul>
              ) : <div className="mt-3 text-sm text-slate-500">No contextual reconsideration signals supplied.</div>
            ) : legacyCombinedReasons.length ? (
              <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3">
                <div className="text-xs font-semibold text-amber-950">Legacy reason list · classification not established</div>
                <p className="mt-1 text-xs leading-5 text-amber-900">The retained projection combines diagnostic and temporal reason fields. These values cannot safely be assigned to either category from this payload alone.</p>
                <ul className="mt-2 space-y-1">{legacyCombinedReasons.map((reason, index) => <li key={`${reason}-${index}`} className="text-xs leading-5 text-amber-950">• {displayUiText(reason)}</li>)}</ul>
              </div>
            ) : <div className="mt-3 text-sm text-slate-500">No separately classified reconsideration signals supplied.</div>}
            <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs leading-5 text-slate-600">Contextual signals are owned by Trust Intelligence. They do not independently establish formal reassessment.</div>
          </div>
        </div>
      </SectionCard>

      <SectionCard
        title="Formal Temporal Trust determination"
        description="Formal materiality, revalidation requirement, triggering events and minimum scope remain owned by Temporal Trust. Missing values are not interpreted as a negative decision."
      >
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <Field label="Formal revalidation state" value={formalTemporalState} emphasize />
          <Field label="Authoritative owner" value={formalTemporal.owner ?? "TEMPORAL_TRUST"} />
          <Field label="Evaluation status" value={formalTemporal.evaluation_status ?? temporalContext.evaluation_status} />
          <Field label="Requirement supplied" value={formalTemporal.required_supplied === true ? (formalTemporal.required === true ? "Required" : formalTemporal.required === false ? "Not required" : "Not established") : "Not established"} />
        </div>
        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <PillarTags title="Formal affected pillars" values={formalAffectedPillars} />
          <PillarTags title="Minimum reassessment scopes" values={formalMinimumScopes} />
          <PillarTags title="Formal trigger reasons" values={formalTriggerReasons} />
          <PillarTags title="Formal event references" values={formalTriggerReferences} />
        </div>
        <p className="mt-3 rounded-lg border border-cyan-100 bg-cyan-50/50 p-3 text-xs leading-5 text-slate-700">A contextual affected pillar is not automatically a formal reassessment scope. Temporal Trust must supply the formal determination and its scope.</p>
      </SectionCard>

      <div className="space-y-5">

        <DiligenceDeltaTrace

          priorState={priorState}

          currentState={currentState}

          deltaStatus={deltaStatus}

          changedDimensions={changedDimensions}

          affectedPillars={affectedPillars}

          affectedClaimIds={uniqueStrings(

            context.affected_claim_ids,

            delta.affected_claim_ids,

            context.affected_claims,

            delta.affected_claims,

            view.affected_claim_ids,

            view.affected_claims,

          )}

          formalTemporalState={formalTemporalState}

          contextualSignals={contextualSignals}

          priorObservedAt={priorObservedAt}

          currentObservedAt={currentObservedAt}

        />

        <GraphGroup
          graphs={graphs}
          keys={GRAPH_GROUPS.chronology}
          title="Retained institutional state history"
          description="Source-provided dated observations, when available. A true timeline is rendered only from a governed timeline payload with sufficient dated state points."
          fallbackTitle="Dated institutional history unavailable"
          fallbackDescription="No governed timeline payload with usable dated state observations was supplied. The prior/current comparison is presented above; no historical sequence is reconstructed."
          fallback={<EmptyState title="No dated institutional history supplied" description="The available prior/current categorical values are not converted into a historical timeline without retained, timestamped canonical observations." />}
        />

        <GraphGroup
          graphs={graphs}
          keys={GRAPH_GROUPS.decisionBasis}
          title="Canonical decision-basis trace"
          description="Canonical Trust Intelligence state-determination and driver-interaction relationships. Cross-pillar dependency maps remain the responsibility of the Cross-Pillar State subdomain."
          fallbackTitle="Primary driver state distribution"
          fallbackDescription="A transparent distribution of canonical Trust Intelligence lower-pillar posture classifications. Counts are not weights, scores or institutional rankings."
          fallback={<DriverStateProfileGraph drivers={parsedDrivers} />}
        />

        <GraphGroup
          graphs={graphs}
          keys={GRAPH_GROUPS.reliance}
          title="Reliance evidence context"
          description="Source-provided coverage, confidence, readiness and revalidation graph outputs are rendered when present."
          fallbackTitle="Institutional reliance profile"
          fallbackDescription="A source-grounded view of distinct posture, confidence, readiness and temporal-review dimensions. No combined score or unsupported relationships are created."
          fallback={
            <RelianceContextProfile
              currentState={currentState}
              currentConfidence={currentConfidence}
              currentReadiness={currentReadiness}
              formalTemporalState={formalTemporalState}
              affectedPillars={affectedPillars}
              contextualSignals={contextualSignals}
              stateBasis={stateBasis}
            />
          }
        />

      </div>

      <SectionCard

        title="Institutional reliance boundary"

        description="What this context is intended to support, and which interpretations remain outside its authority."

      >

        <DefinitionGrid

          entries={[

            { label: "Institutional use", value: institutionalUse ?? "Not established" },

            { label: "Investment recommendation", value: recommendation === false ? "Not provided" : recommendation ?? "Not provided" },

            { label: "Universal numeric trust score", value: universalScorePolicy === false ? "Not introduced" : universalScorePolicy },

            { label: "Browser-side synthesis", value: browserSynthesisPolicy === false ? "Not performed" : browserSynthesisPolicy },

            { label: "Interpretation boundary", value: chooseValue(relianceBoundary.interpretation, view.interpretation) },

            { label: "Canonical decision-context owner", value: chooseValue(view.owner, provenance.owner, "TRUST_INTELLIGENCE") },
            { label: "Formal temporal decision owner", value: formalTemporal.owner ?? "TEMPORAL_TRUST" },
            { label: "Market context publication owner", value: "PUBLIC_TRUST_LAYER" },
            { label: "Direct market-context acquisition", value: "Not performed" },

          ]}

        />

      </SectionCard>

      <SectionCard

        title="Source lineage and projection identity"

        description="Identity and provenance fields are displayed only when they are present in the API projection."

      >

        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">

          <Field label="Workspace" value={chooseValue(workspaceId, view.workspace_id, metadata.workspace_id)} />

          <Field label="Claim" value={chooseValue(claimId, view.claim_id, metadata.claim_id)} />

          <Field label="Version" value={chooseValue(versionNumber, view.version_number, metadata.version_number)} />

          <Field label="Snapshot identity" value={snapshotId} />

          <Field label="Projection version" value={projectionVersion} />

          <Field label="Methodology version" value={methodologyVersion} />

          <Field
            label={String(temporalComparison.prior_timestamp_basis ?? "").toUpperCase().includes("EFFECTIVE_AT") ? "Prior canonical state effective at" : "Prior state timestamp reference"}
            value={priorGeneratedAt}
            detail={temporalComparison.prior_timestamp_basis ? `Timestamp basis: ${displayUiText(temporalComparison.prior_timestamp_basis)}` : "Canonical timestamp basis was not supplied."}
          />

          <Field
            label={temporalComparison.current_timestamp_basis && String(temporalComparison.current_timestamp_basis).toUpperCase() !== "NOT_SUPPLIED" ? "Current canonical state generated at" : "Read-model generated at"}
            value={currentGeneratedAt}
            detail={temporalComparison.current_timestamp_basis && String(temporalComparison.current_timestamp_basis).toUpperCase() !== "NOT_SUPPLIED"
              ? `Timestamp basis: ${displayUiText(temporalComparison.current_timestamp_basis)}`
              : "This is the read-model generation time; a canonical state timestamp basis was not supplied."}
          />

          <Field label="Temporal comparison status" value={temporalComparison.comparison_status} />

          <Field label="Prior methodology version" value={temporalComparison.prior_methodology_version} />

          <Field label="Projection source" value={displayUiText(chooseValue(provenance.source, metadata.source, metadata.contract_family))} />

          <Field label="Read-model availability" value={chooseValue(availability.status, view.status)} />

          <Field label="Canonical owner" value={chooseValue(provenance.owner, view.owner, metadata.owner, "TRUST_INTELLIGENCE")} />

          <Field label="Verification owner" value={metadata.verification_owner ?? "TVS"} />

          <Field label="Performance analytics owner" value={metadata.performance_owner ?? "TPS"} />

          <Field label="Domain analytics owner" value={metadata.analytics_owner ?? "DAS"} />

        </div>
        <div className="mt-4 rounded-xl border border-cyan-200 bg-cyan-50/50 p-4">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-cyan-900">Market and operating context boundary</div>
          <p className="mt-2 text-xs leading-5 text-slate-700">Market Environment remains the canonical market-context provider. Authorized market-context publication is routed through the Public Trust Layer. Decision Context does not directly acquire or materialize market data, and does not substitute current conditions for historical claim-period context.</p>
          <div className="mt-2 grid gap-2 sm:grid-cols-3">
            <Field label="Market data owner" value="Market Environment" />
            <Field label="Publication integration owner" value="Public Trust Layer" />
            <Field label="Direct market-context integration" value="Not integrated" />
          </div>
        </div>

      </SectionCard>

      <Limitations items={limitations} />

    </div>

  );

}
