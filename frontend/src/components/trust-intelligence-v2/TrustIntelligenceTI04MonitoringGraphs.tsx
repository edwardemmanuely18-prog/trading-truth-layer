"use client";

import { type ReactNode } from "react";

type Value = Record<string, unknown>;
type Props = {
  coverage: Value;
  confidence: Value;
  readiness: Value;
  coverageGraph?: Value;
  coverageHeatmapGraph?: Value;
  confidenceGraph?: Value;
  readinessGraph?: Value;
  coverageOnly?: boolean;
  confidenceOnly?: boolean;
  readinessOnly?: boolean;
};

function isRecord(value: unknown): value is Value {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

function arrayValues(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function text(value: unknown, fallback = "Not established"): string {
  if (value === null || value === undefined || value === "") return fallback;
  return typeof value === "string" ? value : String(value);
}

function display(value: unknown, fallback = "Not established"): string {
  const source = text(value, "").trim();
  if (!source) return fallback;
  const machineToken = source.includes("_") || source === source.toUpperCase();
  const raw = (machineToken ? source.replace(/[_-]+/g, " ") : source.replace(/_/g, " "))
    .replace(/\bV[12]\b/gi, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (!raw) return fallback;
  return raw
    .toLowerCase()
    .replace(/\b\w/g, (character) => character.toUpperCase())
    .replace(/\bTvs\b/g, "TVS")
    .replace(/\bUcs\b/g, "UCS")
    .replace(/\bDas\b/g, "DAS")
    .replace(/\bTps\b/g, "TPS")
    .replace(/\bTi\b/g, "TI");
}

function sentenceCase(value: string): string {
  const cleaned = value.replace(/_/g, " ").replace(/\bV[12]\b/gi, " ").replace(/\s+/g, " ").trim();
  if (!cleaned) return "";
  return cleaned.toLowerCase().replace(/^./, (character) => character.toUpperCase())
    .replace(/\btvs\b/gi, "TVS")
    .replace(/\bucs\b/gi, "UCS")
    .replace(/\bdas\b/gi, "DAS")
    .replace(/\btps\b/gi, "TPS")
    .replace(/\bti\b/gi, "TI")
    .replace(/\btemporal trust\b/gi, "Temporal Trust")
    .replace(/\btrust intelligence\b/gi, "Trust Intelligence")
    .replace(/\bclaim operations\b/gi, "Claim Operations");
}

function readableText(value: unknown, fallback = "Not established"): string {
  const raw = text(value, "").trim();
  if (!raw) return fallback;
  const normalized = raw.replace(/_/g, " ").replace(/\bV[12]\b/gi, " ").replace(/\s+/g, " ").trim();
  if (!normalized) return fallback;
  const isMachineToken = raw.includes("_") || raw === raw.toUpperCase() || /^[A-Z0-9]+(?:[-:][A-Z0-9]+)+$/.test(raw);
  const isLongSentence = normalized.length > 55 && /[.!?;:]/.test(normalized);
  if (isMachineToken) return display(normalized, fallback);
  if (isLongSentence) return sentenceCase(normalized);
  return normalized;
}

function readableReference(value: unknown, fallback = "Reference not supplied"): string {
  const raw = text(value, "").trim();
  if (!raw) return fallback;
  const ucs = raw.match(/^ucs-v\d+:(\d+):(\d+):registry-workspace-(\d+):claim-(\d+):type-([a-z_]+)/i);
  if (ucs) return `Canonical snapshot · Claim ${ucs[4] || ucs[1]} · Record ${ucs[2]} · Workspace ${ucs[3]} · ${display(ucs[5])}`;
  const state = raw.match(/^state:([a-f0-9-]+)/i);
  if (state) return `Assessment state reference · ${state[1].slice(0, 12)}`;
  const certificate = raw.match(/^(?:TVS\d*|VERIFICATION)[-:]([a-f0-9]{8,})$/i);
  if (certificate) return `Verification certificate · ${certificate[1].slice(0, 12)}`;
  const cleaned = raw.replace(/_/g, " ").replace(/(?:^|[-\s])v[12](?=[-\s:.]|$)/gi, " ").replace(/\s+/g, " ").trim();
  return display(cleaned, fallback);
}

function numberValue(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function countText(value: unknown): string {
  const parsed = numberValue(value);
  return parsed === null ? "Not established" : String(parsed);
}

function humanizeDetail(value: unknown, fallback = "Not established"): string {
  const raw = text(value, "").trim();
  if (!raw) return fallback;
  const pillarTrace = raw.match(/every required pillar posture is ESTABLISHED:\s*observed\s+(\d+),\s*required\s+(\d+)\.?\s*(\d+)\s+pillar\(s\)\s+have\s+a\s+LIMITED\s+canonical\s+posture\.?/i);
  if (pillarTrace) {
    const affected = Number(pillarTrace[3]);
    return `Pillars with an established posture: ${pillarTrace[1]} of ${pillarTrace[2]}. ${affected} ${affected === 1 ? "pillar has" : "pillars have"} a limited canonical posture.`;
  }
  const cleaned = raw.replace(/_/g, " ").replace(/\bV[12]\b/gi, " ").replace(/\s+/g, " ").trim();
  if (cleaned.length > 55 && /[.!?;:]/.test(cleaned)) return sentenceCase(cleaned);
  if (cleaned === cleaned.toUpperCase()) return display(cleaned, fallback);
  return cleaned || fallback;
}

function readField(primary: Value, primaryKey: string, fallback: Value, fallbackKey: string): unknown {
  if (Object.prototype.hasOwnProperty.call(primary, primaryKey)) return primary[primaryKey];
  if (Object.prototype.hasOwnProperty.call(fallback, fallbackKey)) return fallback[fallbackKey];
  return undefined;
}

function formatTimestamp(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not established";
  const date = new Date(String(value));
  if (Number.isNaN(date.getTime())) return display(value);
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Nairobi",
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
  return `${part("day")} ${part("month")} ${part("year")}, ${part("hour")}:${part("minute")} GMT+3`;
}

function percent(value: unknown): number | null {
  const numeric = numberValue(value);
  if (numeric === null) return null;
  if (numeric >= 0 && numeric <= 1) return Math.round(numeric * 100);
  if (numeric >= 0 && numeric <= 100) return Math.round(numeric);
  return null;
}

function tone(value: unknown): string {
  const key = text(value, "").toUpperCase().replace(/[\s-]+/g, "_");
  if (["CURRENT", "COMPLETE", "AVAILABLE", "HEALTHY", "READY", "SUPPORTED", "ESTABLISHED", "STRONG", "NONE_ESTABLISHED", "NOT_REQUIRED"].includes(key)) {
    return "border-emerald-200 bg-emerald-50 text-emerald-900";
  }
  if (["LIMITED", "CONDITIONAL", "MODERATE", "DEVELOPING", "STALE", "WATCH", "ATTENTION_REQUIRED", "REQUIRED", "REVIEW_RECOMMENDED", "PARTIAL"].includes(key)) {
    return "border-amber-200 bg-amber-50 text-amber-950";
  }
  if (["MISSING", "UNAVAILABLE", "UNRESOLVED", "INSUFFICIENT", "BLOCKED", "ERROR", "NOT_ESTABLISHED", "PROJECTION_ERROR", "NOT_REPRESENTED", "NOT_SUPPORTED"].includes(key)) {
    return "border-rose-200 bg-rose-50 text-rose-950";
  }
  return "border-slate-200 bg-slate-50 text-slate-800";
}

function Badge({ value }: { value: unknown }) {
  return <span className={`inline-flex rounded-full border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.09em] ${tone(value)}`}>{display(value)}</span>;
}

function Frame({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <section className="rounded-3xl border border-slate-200 bg-slate-50/60 p-5 sm:p-6">
      <header className="flex flex-col gap-2 border-b border-slate-200 pb-4 sm:flex-row sm:items-end sm:justify-between">
        <h4 className="text-base font-semibold text-slate-950">{title}</h4>
        <p className="max-w-3xl text-xs leading-5 text-slate-500">{description}</p>
      </header>
      <div className="pt-5">{children}</div>
    </section>
  );
}

function Metric({ label, value, tone: valueTone = "text-slate-950" }: { label: string; value: ReactNode; tone?: string }) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4">
      <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">{label}</div>
      <div className={`mt-2 break-words text-xl font-semibold tracking-tight ${valueTone}`}>{value}</div>
    </div>
  );
}

export default function TrustIntelligenceTI04MonitoringGraphs({
  coverage,
  confidence,
  readiness,
  coverageGraph = {},
  coverageHeatmapGraph = {},
  confidenceGraph = {},
  readinessGraph = {},
  coverageOnly,
  confidenceOnly,
  readinessOnly,
}: Props) {
  const showCoverage = coverageOnly || (!confidenceOnly && !readinessOnly);
  const showConfidence = confidenceOnly || (!coverageOnly && !readinessOnly);
  const showReadiness = readinessOnly || (!coverageOnly && !confidenceOnly);
  return (
    <div className="space-y-5">
      {showCoverage ? (
        <Frame
          title="Coverage distribution and required-dependency matrix"
          description="Counts describe the declared lower-pillar dependency scope. An unknown count is shown as not established, never as zero; verification sufficiency is assessed separately."
        >
          <CoverageDistributionGraph coverage={coverage} graph={coverageGraph} />
          <PillarCoverageHeatmap coverage={coverage} graph={coverageHeatmapGraph} />
        </Frame>
      ) : null}
      {showConfidence ? (
        <Frame
          title="Five-dimension confidence diagnostic"
          description="Every dimension separates input availability from its canonical condition, exposes its owner, and identifies the lineage available in the materialized projection. No weighted confidence score is calculated."
        >
          <ConfidenceDimensionGraph confidence={confidence} graph={confidenceGraph} />
        </Frame>
      ) : null}
      {showReadiness ? (
        <Frame
          title="Institutional readiness state"
          description="Readiness is interpreted only for an established reliance purpose. Retained transitions appear only when canonical history exists; current state is shown without synthetic history otherwise."
        >
          <ReadinessStateGraph readiness={readiness} graph={readinessGraph} />
        </Frame>
      ) : null}
    </div>
  );
}

function CoverageDistributionGraph({ coverage, graph }: { coverage: Value; graph: Value }) {
  const sourceSeries = Array.isArray(graph.series) ? graph.series.filter(isRecord) : [];
  const graphDistribution = isRecord(graph.distribution) && Object.keys(graph.distribution).length > 0 ? graph.distribution : {};
  const coverageDistribution = isRecord(coverage.distribution) ? coverage.distribution : {};
  const distribution = Object.keys(graphDistribution).length > 0 ? graphDistribution : coverageDistribution;
  const groups = [
    ["CURRENT", "Current"],
    ["STALE", "Stale"],
    ["MISSING", "Missing snapshot"],
    ["UNAVAILABLE", "Unavailable"],
    ["UNRESOLVED", "Unresolved"],
    ["PROJECTION_ERROR", "Projection errors"],
    ["NOT_ESTABLISHED", "State not established"],
    ["UNREPRESENTED", "Unrepresented requirements"],
  ] as const;
  const entries = groups.map(([key, label]) => {
    const fromSeries = sourceSeries.find((item) => text(item.status, "") === key);
    const rawCount = fromSeries && Object.prototype.hasOwnProperty.call(fromSeries, "count")
      ? fromSeries.count
      : Object.prototype.hasOwnProperty.call(distribution, key)
        ? distribution[key]
        : undefined;
    return { key, label, count: numberValue(rawCount) };
  });
  const required = numberValue(readField(graph, "required", coverage, "required"));
  const selected = numberValue(readField(graph, "selected", coverage, "selected"));
  const represented = numberValue(readField(graph, "represented", coverage, "represented"));
  const current = numberValue(readField(graph, "current", coverage, "current"));
  const exceptionSummary = isRecord(coverage.exception_summary) ? coverage.exception_summary : {};
  const exceptionCount = numberValue(Object.prototype.hasOwnProperty.call(coverage, "coverage_exception_count") ? coverage.coverage_exception_count : exceptionSummary.count);
  const evaluationStatus = graph.evaluation_status ?? coverage.evaluation_status ?? "NOT_ESTABLISHED";
  const max = Math.max(required ?? 0, ...entries.map((entry) => entry.count ?? 0), 1);
  const state = graph.coverage_state ?? coverage.coverage_state ?? "NOT_ESTABLISHED";
  const metrics = [
    { label: "Required", value: countText(required) },
    { label: "Selected", value: countText(selected) },
    { label: "Represented", value: countText(represented) },
    { label: "Current", value: countText(current), tone: "text-emerald-700" },
    { label: "Coverage exceptions", value: countText(exceptionCount), tone: exceptionCount !== null && exceptionCount > 0 ? "text-amber-700" : "text-slate-950" },
    { label: "Determination", value: <Badge value={state} /> },
  ];
  return (
    <div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {metrics.map((item) => <Metric key={item.label} label={item.label} value={item.value} tone={item.tone} />)}
      </div>
      {text(evaluationStatus, "NOT_ESTABLISHED").toUpperCase().replace(/[\s-]+/g, "_") !== "ESTABLISHED" ? (
        <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm leading-5 text-amber-950">
          The canonical requirement count is not established. The distribution below is not interpreted as evidence that zero exceptions exist.
        </div>
      ) : null}
      {text(graph.current_count_consistency, "NOT_ESTABLISHED").toUpperCase().replace(/[\s-]+/g, "_") === "MISMATCH" ? (
        <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm leading-5 text-amber-950">
          The canonical current-count field differs from the observed per-pillar snapshot states. Both values are preserved for investigation; the page does not silently reconcile the discrepancy.
        </div>
      ) : null}
      <div className="mt-5 space-y-3">
        {entries.map((entry) => {
          const width = entry.count === null ? undefined : `${Math.max(0, Math.min(100, (entry.count / max) * 100))}%`;
          return (
            <div key={entry.key} className="grid grid-cols-[150px_minmax(0,1fr)_118px] items-center gap-3">
              <div className="text-xs font-semibold text-slate-700">{entry.label}</div>
              {entry.count === null ? (
                <div className="flex h-7 items-center justify-center rounded-full border border-dashed border-slate-300 bg-slate-50 text-[10px] font-medium text-slate-500">Count not established</div>
              ) : (
                <div className="h-3 overflow-hidden rounded-full border border-slate-200 bg-slate-100">
                  <div className={`h-full rounded-full ${entry.key === "CURRENT" ? "bg-emerald-500" : entry.count > 0 ? "bg-amber-400" : "bg-slate-300"}`} style={{ width }} />
                </div>
              )}
              <div className="text-right text-xs font-semibold tabular-nums text-slate-700">{countText(entry.count)}</div>
            </div>
          );
        })}
      </div>
      <div className="mt-4 rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs leading-5 text-slate-600">
        <strong className="text-slate-800">Scope:</strong> {humanizeDetail((coverage.scope as Value | undefined)?.explanation, "Required lower-pillar dependency scope is not established.")}
      </div>
    </div>
  );
}

function heatCell(value: unknown, dimension: "coverage" | "freshness" | "exception"): string {
  const key = text(value, "NOT_ESTABLISHED").toUpperCase().replace(/[\s-]+/g, "_");
  if (["MISSING", "UNAVAILABLE", "UNRESOLVED", "INSUFFICIENT", "BLOCKED", "PROJECTION_ERROR", "ERROR", "NOT_REPRESENTED"].includes(key)) {
    return "border-rose-700 bg-rose-600 text-white";
  }
  if (["LIMITED", "DEVELOPING", "STALE", "WATCH", "CONDITIONAL", "PARTIAL", "ATTENTION_REQUIRED"].includes(key)) {
    return "border-amber-400 bg-amber-300 text-amber-950";
  }
  if (["NOT_ESTABLISHED", "NOT_REPORTED", "UNKNOWN"].includes(key)) {
    return "border-slate-300 bg-slate-200 text-slate-800";
  }
  if (dimension === "freshness" && ["CURRENT", "COMPLETE", "HEALTHY"].includes(key)) {
    return "border-sky-700 bg-sky-600 text-white";
  }
  if (dimension === "exception" && ["NONE_ESTABLISHED", "NONE", "FALSE"].includes(key)) {
    return "border-emerald-700 bg-emerald-600 text-white";
  }
  if (dimension === "coverage" && ["COMPLETE", "CURRENT", "SUPPORTED", "ESTABLISHED", "STRONG"].includes(key)) {
    return "border-emerald-700 bg-emerald-600 text-white";
  }
  return "border-slate-300 bg-slate-100 text-slate-800";
}

function PillarCoverageHeatmap({ coverage, graph }: { coverage: Value; graph: Value }) {
  const projectedRows = Array.isArray(graph.rows) ? graph.rows.filter(isRecord) : [];
  const fallbackRows = Array.isArray(coverage.pillar_rows) ? coverage.pillar_rows.filter(isRecord) : [];
  const graphEvaluation = text(graph.evaluation_status, "NOT_ESTABLISHED").toUpperCase();
  const coverageEvaluation = text(coverage.evaluation_status, "NOT_ESTABLISHED").toUpperCase();
  const usesDedicatedGraph = projectedRows.length > 0;
  const usesCanonicalCoverageRows = !usesDedicatedGraph && fallbackRows.length > 0 && coverageEvaluation === "ESTABLISHED";
  const rows = usesDedicatedGraph ? projectedRows : usesCanonicalCoverageRows ? fallbackRows : [];
  const evaluationStatus = usesDedicatedGraph ? graphEvaluation : usesCanonicalCoverageRows ? coverageEvaluation : "NOT_ESTABLISHED";
  if (!rows.length) {
    return (
      <div className="mt-5 rounded-2xl border border-dashed border-slate-300 bg-white px-4 py-7 text-center text-sm text-slate-600">
        The required-dependency coverage matrix is not established for this materialized state. This is not interpreted as zero exceptions.
      </div>
    );
  }
  return (
    <div className="mt-6 rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
      <div className="flex flex-col gap-1 border-b border-slate-200 pb-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-cyan-700">Required dependency coverage matrix</div>
          <div className="mt-1 text-xs leading-5 text-slate-500">Representation and snapshot currency are assessed separately from source freshness policy and evaluation. Verification quality stays in Confidence.</div>
        </div>
        <div className="flex items-center gap-2 text-xs text-slate-500"><Badge value={evaluationStatus} />{rows.length} observed requirement rows</div>
      </div>
      {usesCanonicalCoverageRows && graphEvaluation === "ESTABLISHED" && projectedRows.length === 0 ? (
        <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-950">The dedicated coverage visualization has no rows. Canonical coverage rows are shown instead; review the materialized assessment if this persists.</div>
      ) : null}
      {coverage.selected_count_consistency === "MISMATCH" || coverage.current_count_consistency === "MISMATCH" || arrayValues(coverage.duplicate_pillars).length || arrayValues(coverage.unknown_pillars).length ? (
        <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-950">
          Population reconciliation requires attention. Selected count: {display(coverage.selected_count_consistency)} · Current count: {display(coverage.current_count_consistency)}. Duplicate identities: {arrayValues(coverage.duplicate_pillars).map((value) => display(value)).join(", ") || "None recorded"}. Unknown identities: {arrayValues(coverage.unknown_pillars).map((value) => display(value)).join(", ") || "None recorded"}.
        </div>
      ) : null}
      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-2 text-[11px] text-slate-600">
        <span className="inline-flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-sm bg-emerald-600" />Coverage complete</span>
        <span className="inline-flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-sm bg-sky-600" />Snapshot current</span>
        <span className="inline-flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-sm bg-amber-300" />Attention / stale</span>
        <span className="inline-flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-sm bg-rose-600" />Missing / unresolved</span>
      </div>
      <div className="mt-4 overflow-x-auto">
        <div className="min-w-[900px] space-y-2">
          <div className="grid grid-cols-[minmax(180px,1.4fr)_0.9fr_0.9fr_1fr_0.9fr_minmax(200px,1.3fr)] items-center gap-3 px-3 py-2 text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">
            <div>Required dependency</div><div>Representation</div><div>Snapshot currency</div><div>Source freshness policy</div><div>Coverage exception</div><div>Source / lineage</div>
          </div>
          {rows.map((row, index) => {
            const coverageState = row.coverage_state ?? row.snapshot_state;
            const snapshotCurrencyState = row.snapshot_currency_state ?? row.snapshot_state ?? "NOT_ESTABLISHED";
            const freshnessPolicyStatus = row.freshness_policy_status ?? "NOT_ESTABLISHED";
            const freshnessEvaluationStatus = row.freshness_policy_evaluation_status ?? "NOT_PERFORMED";
            const exceptionKnown = typeof row.coverage_exception === "boolean";
            const exceptionState = exceptionKnown ? (row.coverage_exception ? row.exception_state ?? "ATTENTION_REQUIRED" : "NONE_ESTABLISHED") : "NOT_ESTABLISHED";
            const source = display(row.source_system, "Source not established").replace(/\bTI04\b/gi, "Institutional assessment");
            const reference = row.source_reference ?? row.snapshot_id;
            const lineage = [source, reference ? readableReference(reference) : "Reference not established"].join(" · ");
            return (
              <div key={`${text(row.requirement_id ?? row.pillar, "requirement")}-${index}`} className="rounded-xl border border-slate-100 bg-slate-50/60 px-3 py-3"> 
                <div className="grid grid-cols-[minmax(180px,1.4fr)_0.9fr_0.9fr_1fr_0.9fr_minmax(200px,1.3fr)] items-center gap-3">
                <div>
                  <div className="text-sm font-semibold text-slate-950">{display(row.requirement_label ?? row.pillar, "Unknown requirement")}</div>
                  {row.requirement_id ? <div className="mt-1 text-[10px] text-slate-500">{display(row.requirement_id)}</div> : null}
                  {row.claim_id !== null && row.claim_id !== undefined ? <div className="mt-1 text-[10px] text-slate-500">Claim {text(row.claim_id)}</div> : null}
                </div>
                <div className={`rounded-lg border px-3 py-2.5 text-center text-[10px] font-bold uppercase tracking-[0.08em] shadow-sm ${heatCell(coverageState, "coverage")}`}>{display(coverageState)}</div>
                <div className={`rounded-lg border px-3 py-2.5 text-center text-[10px] font-bold uppercase tracking-[0.08em] shadow-sm ${heatCell(snapshotCurrencyState, "freshness")}`}>{display(snapshotCurrencyState)}</div>
                <div className={`rounded-lg border px-3 py-2.5 text-center text-[10px] font-bold uppercase tracking-[0.08em] shadow-sm ${heatCell(freshnessPolicyStatus, "freshness")}`}>{display(freshnessPolicyStatus)}<div className="mt-1 text-[9px] font-medium normal-case tracking-normal">Eval: {display(freshnessEvaluationStatus)}</div></div>
                <div className={`rounded-lg border px-3 py-2.5 text-center text-[10px] font-bold uppercase tracking-[0.08em] shadow-sm ${heatCell(exceptionState, "exception")}`}>{exceptionKnown ? (row.coverage_exception ? display(exceptionState) : "None established") : "Not established"}</div>
                <div className="text-xs leading-5 text-slate-600">
                  <div>{lineage}</div>
                  <div className="mt-1 text-[10px] text-slate-500">Snapshot generated: {formatTimestamp(row.snapshot_generated_at)}</div>
                  {row.last_successful_refresh ? <div className="mt-1 text-[10px] text-slate-500">Last refresh: {formatTimestamp(row.last_successful_refresh)}</div> : null}
                  <div className="mt-1 text-[10px] text-slate-500">Source observed: {formatTimestamp(row.source_observed_at)} · Basis: {display(row.source_observation_timestamp_basis, "Not supplied")}</div>
                  <div className="mt-1 text-[10px] text-slate-500">Verification observed: {formatTimestamp(row.verification_verified_at)} · Basis: {display(row.verification_timestamp_basis, "Not supplied")}</div>
                  {row.constraint ? <div className="mt-1 text-xs text-amber-800">{humanizeDetail(row.constraint)}</div> : null}
                </div>
                </div>
                <details className="mt-3 rounded-lg border border-slate-200 bg-white px-3 py-2">
                  <summary className="cursor-pointer text-xs font-semibold text-slate-700">Inspect canonical dependency record</summary>
                  <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                    <div className="text-xs"><div className="text-slate-500">Claim / version</div><div className="font-medium text-slate-800">{text(row.claim_id, "Not supplied")} / {text(row.version_number, "Not supplied")}</div></div>
                    <div className="text-xs"><div className="text-slate-500">Canonical snapshot</div><div className="break-words font-medium text-slate-800">{readableReference(row.snapshot_id, "Not supplied")}</div></div>
                    <div className="text-xs"><div className="text-slate-500">Policy owner / source</div><div className="font-medium text-slate-800">{display(row.freshness_policy_owner)} / {display(row.freshness_policy_source)}</div></div>
                    <div className="text-xs"><div className="text-slate-500">Policy evaluation authority</div><div className="font-medium text-slate-800">{display(row.freshness_policy_evaluation_authority, "Not supplied")}</div></div>
                  </div>
                  {row.freshness_policy ? <pre className="mt-3 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-slate-50 p-3 text-[10px] leading-4 text-slate-600">{JSON.stringify(row.freshness_policy, null, 2)}</pre> : <div className="mt-3 text-xs text-slate-500">No source-authored freshness policy object is supplied for this dependency.</div>}
                  <div className="mt-2 text-[10px] leading-4 text-slate-500">Snapshot generated time is not substituted for source-observation time. TVS verification time is shown separately and is not treated as source freshness.</div>
                </details>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function ConfidenceDimensionGraph({ confidence, graph }: { confidence: Value; graph: Value }) {
  const measurements = Array.isArray(graph.measurements)
    ? graph.measurements.filter(isRecord)
    : Array.isArray(confidence.dimensions)
      ? confidence.dimensions.filter(isRecord)
      : [];
  if (!measurements.length) {
    return <div className="rounded-2xl border border-dashed border-slate-300 bg-white px-4 py-8 text-center text-sm text-slate-600">Canonical confidence dimensions are not established in this materialized projection.</div>;
  }
  return (
    <div className="space-y-3">
      {measurements.map((measurement, index) => {
        const value = percent(measurement.availability_percent ?? measurement.percent ?? measurement.value);
        const condition = measurement.condition ?? measurement.status ?? "NOT_ESTABLISHED";
        const conditionKey = text(condition, "NOT_ESTABLISHED").trim().toUpperCase().replace(/[\s-]+/g, "_");
        const label = display(measurement.label ?? measurement.dimension ?? measurement.key ?? `Dimension ${index + 1}`);
        const sourceOwner = display(measurement.source_owner ?? measurement.source, "Owner not established");
        const sourceRefCount = numberValue(measurement.source_reference_count);
        const sourceReference = measurement.source_reference;
        const observedAt = measurement.observed_at ?? measurement.as_of;
        const role = text(measurement.role, ["LIMITED", "WATCH", "INSUFFICIENT", "NOT_ESTABLISHED", "BLOCKED"].includes(conditionKey) ? "CONSTRAINT" : "NOT_ESTABLISHED");
        const constrained = role.toUpperCase() === "CONSTRAINT";
        const limitation = measurement.limitation ?? measurement.implication;
        const width = value === null ? "0%" : `${Math.max(0, Math.min(100, value))}%`;
        return (
          <article key={text(measurement.key ?? measurement.dimension, `${index}`)} className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
            <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <h5 className="text-sm font-semibold text-slate-950">{label}</h5>
                  <Badge value={condition} />
                  <span className={`rounded-full px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.1em] ${constrained ? "bg-amber-100 text-amber-900" : "bg-slate-100 text-slate-700"}`}>{display(role)}</span>
                </div>
                <div className="mt-2 grid gap-2 sm:grid-cols-2">
                  <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5">
                    <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Measured value</div>
                    <div className="mt-1 text-base font-semibold text-slate-950">{value === null ? "Not established" : `${value}%`}</div>
                    <div className="mt-1 text-[11px] text-slate-500">Numerator: {countText(measurement.numerator)} · Denominator: {countText(measurement.denominator)}</div>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5">
                    <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Canonical condition</div>
                    <div className="mt-1"><Badge value={condition} /></div>
                    <div className="mt-1 text-[11px] text-slate-500">Owner: {sourceOwner}</div>
                  </div>
                </div>
                <p className="mt-3 text-xs leading-5 text-slate-600">{humanizeDetail(measurement.measurement_definition, "The canonical measurement definition is not supplied.")}</p>
                {measurement.selector_input_explanation ? <p className="mt-2 text-xs leading-5 text-slate-600"><strong className="text-slate-700">Selector relationship:</strong> {humanizeDetail(measurement.selector_input_explanation)}</p> : null}
                {limitation ? <p className="mt-2 text-xs leading-5 text-amber-900"><strong>Limitation:</strong> {humanizeDetail(limitation)}</p> : null}
                {measurement.freshness_policy_status ? <div className="mt-2 flex flex-wrap gap-2 text-[10px] text-slate-500"><span>Source policy: {display(measurement.freshness_policy_status)}</span><span>Evaluation: {display(measurement.freshness_policy_evaluation_status)}</span><span>Policies missing: {arrayValues(measurement.freshness_policy_missing_pillars).map((value) => display(value)).join(", ") || "None listed"}</span></div> : null}
                {measurement.requirement_coverage_status ? <div className="mt-2 text-xs text-slate-600">Claim Operations requirement matching: {countText(measurement.requirement_numerator)} / {countText(measurement.requirement_denominator)} ({display(measurement.requirement_coverage_percent, "Not established")}{measurement.requirement_coverage_percent !== undefined && measurement.requirement_coverage_percent !== null ? "%" : ""}) · {display(measurement.requirement_coverage_status)}</div> : null}
              </div>
              <div className="w-full shrink-0 lg:w-44">
                <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Availability reference</div>
                <div className="mt-1 text-sm font-semibold text-slate-900">{sourceRefCount === null ? "Reference count not established" : `${sourceRefCount} ${sourceRefCount === 1 ? "source observation" : "source observations"}`}</div>
                <div className="mt-1 break-words text-[11px] leading-4 text-slate-500">{sourceReference ? readableReference(sourceReference) : "Aggregate source reference not supplied"}</div>
                <div className="mt-1 text-[11px] leading-4 text-slate-500">As of: {formatTimestamp(observedAt)}</div>
              </div>
            </div>
            {value !== null ? (
              <div className="mt-4 h-2 overflow-hidden rounded-full bg-slate-100" aria-label={`${label} availability ${value}%`}>
                <div className={`h-full rounded-full ${constrained ? "bg-amber-400" : "bg-emerald-500"}`} style={{ width }} />
              </div>
            ) : null}
            {(() => {
              const references = Array.isArray(measurement.source_references) ? measurement.source_references.filter(isRecord) : [];
              const observationTimes = Array.isArray(measurement.source_observation_times) ? measurement.source_observation_times.filter(isRecord) : [];
              const detailCount = Math.max(references.length, observationTimes.length);
              if (!detailCount) return null;
              return (
                <details className="mt-4 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5">
                  <summary className="cursor-pointer text-xs font-semibold text-slate-700">Inspect source lineage ({detailCount} {detailCount === 1 ? "retained item" : "retained items"})</summary>
                  <div className="mt-3 space-y-2">
                    {references.map((source, sourceIndex) => (
                      <div key={`${text(source.pillar, "source")}-${text(source.snapshot_id)}-${sourceIndex}`} className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs leading-5">
                        <div className="font-semibold text-slate-800">{display(source.pillar ?? source.label, `Source ${sourceIndex + 1}`)}</div>
                        <div className="text-slate-600">Owner/source: {display(source.source_system ?? source.source_owner)}</div>
                        <div className="break-words text-slate-600">Reference: {readableReference(source.source_reference ?? source.snapshot_id ?? source.certificate_id, "Not supplied")}</div>
                        <div className="text-slate-600">Claim: {text(source.claim_id, "Not supplied")}</div>
                        <div className="text-slate-500">Source observed: {formatTimestamp(source.source_observed_at ?? source.observed_at)} · Snapshot generated: {formatTimestamp(source.snapshot_generated_at)}</div>
                      </div>
                    ))}
                    {!references.length ? observationTimes.map((item, index) => (
                      <div key={`${text(item.pillar, "observation")}-${index}`} className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs leading-5">
                        <div className="font-semibold text-slate-800">{display(item.pillar, `Observation ${index + 1}`)}</div>
                        <div className="break-words text-slate-600">Reference: {readableReference(item.source_reference ?? item.snapshot_id, "Not supplied")}</div>
                        <div className="text-slate-500">Observed: {formatTimestamp(item.observed_at)}</div>
                      </div>
                    )) : null}
                  </div>
                </details>
              );
            })()}
          </article>
        );
      })}
    </div>
  );
}

function ReadinessStateGraph({ readiness, graph }: { readiness: Value; graph: Value }) {
  const series = Array.isArray(graph.series) ? graph.series.filter(isRecord) : [];
  const historicalCount = numberValue(graph.historical_observation_count);
  const historicalAvailable = graph.historical_available === true || (historicalCount !== null && historicalCount > 0);
  const currentState = graph.current_state ?? readiness.state ?? "NOT_ESTABLISHED";
  const revalidation = isRecord(readiness.revalidation) ? readiness.revalidation : {};
  const observed = graph.current_observed_at ?? graph.observed_at ?? readiness.observed_at;
  const blockerCount = Object.prototype.hasOwnProperty.call(readiness, "blocker_count")
    ? numberValue(readiness.blocker_count)
    : Array.isArray(readiness.blockers) ? readiness.blockers.length : null;
  const limitationCount = Object.prototype.hasOwnProperty.call(readiness, "limitation_count")
    ? numberValue(readiness.limitation_count)
    : Array.isArray(readiness.limitations) ? readiness.limitations.length : null;
  const revalidationStatus = revalidation.status ?? revalidation.state ?? "NOT_ESTABLISHED";
  if (!historicalAvailable || series.length <= 1) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-5">
        <div className="grid gap-4 lg:grid-cols-[1.2fr_1fr] lg:items-start">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Current canonical readiness</div>
            <div className="mt-2 flex flex-wrap items-center gap-3">
              <div className="text-2xl font-semibold tracking-tight text-slate-950">{display(currentState)}</div>
              <Badge value={currentState} />
            </div>
            <p className="mt-3 text-sm leading-6 text-slate-600">Retained readiness history is not established for this state. The monitor therefore shows the current canonical observation without fabricating a timeline.</p>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <Metric label="Hard blockers" value={countText(blockerCount)} />
            <Metric label="Material limitations" value={countText(limitationCount)} tone="text-amber-700" />
            <Metric label="Temporal Trust status" value={<Badge value={revalidationStatus} />} />
          </div>
        </div>
        <div className="mt-5 grid gap-3 sm:grid-cols-2">
          <Metric label="Observed at" value={formatTimestamp(observed)} />
          <Metric label="Historical continuity" value="Not established" />
        </div>
        <div className="mt-4 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-4 py-3 text-xs leading-5 text-slate-600">
          The displayed revalidation status is read from the canonical Temporal Trust trigger state. Missing retained history affects timeline availability only; it does not change a separately established Required, Not required, or Review recommended status.
        </div>
      </div>
    );
  }
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Retained readiness observations</div>
          <div className="mt-1 text-xs text-slate-500">Only canonical retained observations are displayed; identical consecutive states are not presented as state transitions.</div>
        </div>
        <Badge value={currentState} />
      </div>
      <div className="mt-7 overflow-x-auto pb-2">
        <div className="relative min-w-[720px]">
          <div className="absolute left-8 right-8 top-4 h-px bg-slate-200" />
          <div className="relative flex items-start justify-between gap-5">
            {series.map((point, index) => (
              <div key={`${text(point.state)}-${text(point.timestamp)}-${index}`} className="min-w-[130px] flex-1 text-center">
                <div className="mx-auto flex h-8 w-8 items-center justify-center rounded-full border-4 border-white bg-cyan-500 shadow-[0_0_0_1px_rgba(14,165,233,0.2)]" />
                <div className="mt-3 text-sm font-semibold text-slate-950">{display(point.state)}</div>
                <div className="mt-1 text-[11px] leading-4 text-slate-500">{formatTimestamp(point.timestamp)}</div>
                <div className="mt-1 text-[10px] text-slate-400">{point.historical === false ? "Current canonical state" : "Retained observation"}</div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
