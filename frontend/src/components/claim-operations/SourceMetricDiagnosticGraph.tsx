"use client";

import { useMemo, useState } from "react";

type MetricItem = Record<string, unknown>;
type Inventory = { items?: unknown[]; summary?: Record<string, unknown>; contract_version?: string };
type TemporalValue = { timestamp: number; dateOnly: boolean; original: string };
type ObservationPoint = {
  item: MetricItem;
  time: number;
  dateOnly: boolean;
  value: number;
  label: string;
  contextKey: string;
  contextLabel: string;
};
type ObservationGroup = { key: string; label: string; items: MetricItem[]; contextCount: number; periodSemantics: string };

const CONTEXT_COLORS = ["#2563eb", "#0f766e", "#b45309", "#7c3aed", "#be123c", "#047857", "#c2410c", "#475569", "#4f46e5", "#0e7490"];

function record(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;
}

function text(value: unknown, fallback = "Not supplied"): string {
  if (value === null || value === undefined || value === "") return fallback;
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return String(value);
  return fallback;
}

function humanize(value: unknown, fallback = "Not supplied"): string {
  const raw = text(value, fallback).trim();
  if (!raw || raw === fallback) return fallback;
  const normalized = raw.replace(/[_-]+/g, " ").replace(/\s+/g, " ").replace(/\bV[12]\b/gi, "").replace(/\s+/g, " ").trim();
  const upper: Record<string, string> = { api: "API", mcc: "MCC", ttl: "TTL", tps: "TPS", das: "DAS", tvs: "TVS", ucs: "UCS", utc: "UTC", eat: "EAT", usd: "USD", eur: "EUR", gbp: "GBP", id: "ID" };
  if (!normalized) return fallback;
  return normalized.split(" ").map((part) => {
    const key = part.toLowerCase();
    if (upper[key]) return upper[key];
    // Source enum values often arrive as ALL_CAPS. Keep known acronyms, but
    // render ordinary words in readable title case rather than raw machine text.
    return part ? part[0].toUpperCase() + part.slice(1).toLowerCase() : part;
  }).join(" ");
}

function explicitTemporal(value: unknown): TemporalValue | null {
  if (typeof value !== "string" || !value.trim()) return null;
  const raw = value.trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) {
    const [year, month, day] = raw.split("-").map(Number);
    const timestamp = Date.UTC(year, month - 1, day);
    return Number.isFinite(timestamp) ? { timestamp, dateOnly: true, original: raw } : null;
  }
  // A source wall-clock timestamp without an explicit offset is not a reliable instant.
  if (!/(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw)) return null;
  const timestamp = Date.parse(raw);
  return Number.isFinite(timestamp) ? { timestamp, dateOnly: false, original: raw } : null;
}

function timeOf(item: MetricItem): TemporalValue | null {
  for (const candidate of [item.period_end, item.reported_at, item.period_start]) {
    const parsed = explicitTemporal(candidate);
    if (parsed) return parsed;
  }
  return null;
}

function normalizedScope(item: MetricItem): string {
  const scope = record(item.scope);
  if (!scope || !Object.keys(scope).length) return "SCOPE_NOT_SUPPLIED";
  return JSON.stringify(Object.fromEntries(Object.keys(scope).sort().map((key) => [key, scope[key]])));
}

function scopeLabel(item: MetricItem): string {
  const scope = record(item.scope);
  if (!scope || !Object.keys(scope).length) return "Scope not supplied";
  return Object.entries(scope).map(([key, value]) => `${humanize(key)}: ${humanize(value, "Not supplied")}`).join(" · ");
}

function contextOf(item: MetricItem): { key: string; label: string } {
  const environment = text(item.source_environment ?? item.environment, "ENVIRONMENT_NOT_SUPPLIED");
  const scope = normalizedScope(item);
  const producer = text(item.producer, "PRODUCER_NOT_SUPPLIED");
  const producerVersion = text(item.producer_version, "PRODUCER_VERSION_NOT_SUPPLIED");
  return {
    key: JSON.stringify([environment, scope, producer, producerVersion]),
    label: `Environment: ${humanize(environment)} · ${scopeLabel(item)} · Producer: ${humanize(producer)}${producerVersion !== "PRODUCER_VERSION_NOT_SUPPLIED" ? ` · Producer release: ${humanize(producerVersion)}` : ""}`,
  };
}

function familyFor(item: MetricItem, index: number): { key: string; label: string; periodSemantics: string } {
  const native = text(item.native_key, "");
  const source = text(item.source_system_id ?? item.source_system, "");
  const schema = text(item.source_schema_version, "");
  const unit = text(item.source_reported_unit, "");
  const dimension = text(item.quantity_dimension, "");
  const methodName = text(item.methodology_name ?? item.methodology, "");
  const methodVersion = text(item.methodology_version, "");
  // These fields define the metric's identity. If any essential identity is absent,
  // keep the record isolated rather than claiming compatibility by label similarity.
  const essential = [native, source, schema, unit, dimension, methodName || methodVersion];
  const complete = essential.every((value) => value.trim() && !["UNKNOWN", "NOT SUPPLIED", "NONE"].includes(value.trim().toUpperCase()));
  const periodSemantics = text(item.period_semantics, "PERIOD_SEMANTICS_NOT_SUPPLIED");
  const identity = [
    native, source, text(item.source_adapter_family, "ADAPTER_NOT_SUPPLIED"), schema, unit,
    text(item.source_reported_currency, "CURRENCY_NOT_SUPPLIED"),
    text(item.metric_definition_id, "METRIC_DEFINITION_NOT_SUPPLIED"), dimension,
    periodSemantics, text(item.granularity, "GRANULARITY_NOT_SUPPLIED"),
    text(item.input_basis, "INPUT_BASIS_NOT_SUPPLIED"), methodName || "METHODOLOGY_NAME_NOT_SUPPLIED",
    methodVersion || "METHODOLOGY_VERSION_NOT_SUPPLIED",
  ];
  const recordIdentity = text(item.evidence_id, `ROW_${index}`);
  const key = JSON.stringify(complete ? identity : [...identity, "ISOLATED_INCOMPLETE_IDENTITY", recordIdentity]);
  // Keep schema/version tokens out of the default selector. Exact schema
  // information remains available in the metric inventory's technical details.
  const label = `${humanize(native, "Source metric")} · ${humanize(source, "Source not supplied")} · ${humanize(unit, "Unit not supplied")}`;
  return { key, label, periodSemantics };
}

function formatZoneLabel(timestamp: number, timeZone: string): string {
  try {
    const date = new Date(timestamp);
    const zone = new Intl.DateTimeFormat("en-US", { timeZone, timeZoneName: "short" })
      .formatToParts(date).find((part) => part.type === "timeZoneName")?.value ?? "";
    const rawOffset = new Intl.DateTimeFormat("en-US", { timeZone, timeZoneName: "longOffset" })
      .formatToParts(date).find((part) => part.type === "timeZoneName")?.value ?? "";
    const offset = rawOffset.startsWith("GMT") ? rawOffset.replace(/^GMT/i, "UTC") : rawOffset;
    const key = timeZone.trim().toLowerCase();

    // East Africa uses one stable regional abbreviation. Do not display the
    // runtime's generic "GMT+3" beside the equivalent numeric UTC offset.
    if (["africa/dar_es_salaam", "africa/nairobi", "africa/kampala"].includes(key)) {
      return "EAT (UTC+03:00)";
    }
    if (key === "utc" || key === "etc/utc" || key === "gmt") return "UTC";
    // For zones where Intl returns only a generic GMT offset, display the
    // canonical numeric offset once (e.g. UTC+03:00), not GMT+3 (UTC+03:00).
    if (/^GMT[+-]/i.test(zone)) return offset || zone.replace(/^GMT/i, "UTC");
    if (zone && offset && zone !== offset && offset !== "UTC") return `${zone} (${offset})`;
    return zone || offset;
  } catch {
    return "";
  }
}

function formatClockTime(timestamp: number, timeZone: string): string {
  try {
    const time = new Intl.DateTimeFormat("en-GB", {
      timeZone, hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
    }).format(new Date(timestamp));
    const zone = formatZoneLabel(timestamp, timeZone);
    return `${time}${zone ? ` ${zone}` : ""}`;
  } catch {
    return "Workspace timezone unavailable";
  }
}

function formatDate(timestamp: number, timeZone: string, withTime: boolean): string {
  try {
    const date = new Date(timestamp);
    const readable = new Intl.DateTimeFormat("en-GB", {
      year: "numeric", month: "short", day: "2-digit", timeZone,
      ...(withTime ? { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" as const } : {}),
    }).format(date);
    return withTime ? `${readable} ${formatZoneLabel(timestamp, timeZone)}`.trim() : readable;
  } catch {
    const readable = new Intl.DateTimeFormat("en-GB", { year: "numeric", month: "short", day: "2-digit", timeZone: "UTC" }).format(new Date(timestamp));
    return withTime ? `${readable} · Workspace timezone unavailable` : readable;
  }
}

function formatDateValue(value: unknown, timeZone: string): string {
  const parsed = explicitTemporal(value);
  if (!parsed) return typeof value === "string" && value.trim() ? `${value.trim()} · Timezone not provided by source` : "Date not supplied";
  return parsed.dateOnly ? formatDate(parsed.timestamp, "UTC", false) : formatDate(parsed.timestamp, timeZone, true);
}

function formatValue(value: number): string {
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: 8 }).format(value);
}

const REVIEW_REASON_LABELS: Record<string, string> = {
  CLAIM_APPLICABILITY_NOT_APPROVED: "Claim applicability not approved",
  PERIOD_SEMANTICS_NOT_SUPPLIED: "Period semantics not supplied",
  SCOPE_NOT_SUPPLIED: "Scope not supplied",
  ENVIRONMENT_NOT_SUPPLIED: "Environment not supplied",
  SOURCE_SCHEMA_NOT_SUPPLIED: "Source schema not supplied",
  SOURCE_SCHEMA_NOT_APPROVED: "Source schema not approved",
  METRIC_DEFINITION_NOT_SUPPLIED: "Metric definition not supplied",
  METHODOLOGY_NOT_SUPPLIED: "Methodology not supplied",
  UNIT_NOT_SUPPLIED: "Measurement unit not supplied",
  VALUE_NOT_DISCLOSED: "Source value not disclosed",
  SOURCE_REPORTED_DIAGNOSTIC_ONLY: "Source-reported diagnostic only",
  SOURCE_REPORTED_NOT_INDEPENDENTLY_VERIFIED: "Source-reported; independent verification not established",
  ELIGIBILITY_NOT_ESTABLISHED: "Eligibility not established",
};

const MAPPING_STATE_LABELS: Record<string, string> = {
  IN_SCOPE_UNCLASSIFIED_SOURCE_METRIC: "In scope · classification pending",
  MAPPED_BUT_EXCLUDED: "Mapped · excluded",
  ELIGIBLE_SUPPORTING: "Eligible supporting metric",
  SOURCE_REPORTED: "Source-reported",
  SOURCE_REPORTED_DIAGNOSTIC_ONLY: "Diagnostic only",
  UNRESOLVED: "Unresolved",
  NOT_MAPPED: "Not mapped",
  NOT_APPLICABLE: "Not applicable",
  EXCLUDED: "Excluded",
  UNKNOWN: "Not determined",
};

function normalizedStateKey(value: unknown): string {
  return text(value, "NOT_SUPPLIED").trim().replace(/[\s-]+/g, "_").toUpperCase();
}

function mappingStateLabel(value: unknown): string {
  const key = normalizedStateKey(value);
  return MAPPING_STATE_LABELS[key] ?? humanize(value, "Not supplied");
}

function reviewReasonLabels(item: MetricItem): string[] {
  const values = Array.isArray(item.diagnostic_visualization_reasons) ? item.diagnostic_visualization_reasons : [];
  const readable = values.map((value) => {
    const key = normalizedStateKey(value);
    return REVIEW_REASON_LABELS[key] ?? humanize(value, "");
  }).filter(Boolean);
  return readable.length ? Array.from(new Set(readable)) : ["Diagnostic only; no evidence or verification credit"];
}

function reasons(item: MetricItem): string {
  return reviewReasonLabels(item).join(" · ");
}

function compactText(value: string, maxLength: number): string {
  const normalized = value.replace(/\s+/g, " ").trim();
  return normalized.length > maxLength ? `${normalized.slice(0, maxLength - 1).trimEnd()}…` : normalized;
}

function contextDetails(item: MetricItem): Array<[string, string]> {
  const scope = record(item.scope) ?? {};
  const details: Array<[string, string]> = [
    ["Environment", humanize(item.source_environment ?? item.environment, "Not supplied")],
    ...Object.entries(scope).map(([key, value]) => [humanize(key), contextValue(value)] as [string, string]),
    ["Producer", humanize(item.producer, "Not supplied")],
  ];
  if (item.producer_version != null && String(item.producer_version).trim()) {
    details.push(["Producer release", humanize(item.producer_version)]);
  }
  return details.filter(([, value]) => value && value !== "Not supplied");
}

function contextValue(value: unknown): string {
  if (value == null || value === "") return "Not supplied";
  if (Array.isArray(value)) return value.map((entry) => contextValue(entry)).join(", ");
  if (typeof value === "object") {
    return Object.entries(value as Record<string, unknown>)
      .map(([key, entry]) => `${humanize(key)}: ${contextValue(entry)}`)
      .join(" · ");
  }
  if (typeof value === "string") return value.replace(/[_]+/g, " ").replace(/\s+/g, " ").trim();
  return String(value);
}

export default function SourceMetricDiagnosticGraph({
  inventory,
  claimType,
  workspaceTimezone = "Africa/Dar_es_Salaam",
}: {
  inventory?: Record<string, unknown> | null;
  claimType?: string | null;
  workspaceTimezone?: string;
}) {
  const data = record(inventory) as Inventory | null;
  const [selectedGroupKey, setSelectedGroupKey] = useState("");
  const [hoveredPointIndex, setHoveredPointIndex] = useState<number | null>(null);
  const diagnosticItems = useMemo(() => {
    const raw = Array.isArray(data?.items) ? data.items : [];
    return raw.map(record).filter((item): item is MetricItem => item !== null)
      .filter((item) => item.diagnostic_visualization_state === "SOURCE_REPORTED_DIAGNOSTIC_ONLY"
        && item.diagnostic_visualization_graphable === true
        && item.scope_eligible === true && item.value_disclosed === true
        && typeof item.source_reported_value === "number" && Number.isFinite(item.source_reported_value)
        && timeOf(item) !== null);
  }, [data]);

  const groups = useMemo(() => {
    const grouped = new Map<string, ObservationGroup>();
    diagnosticItems.forEach((item, index) => {
      const family = familyFor(item, index);
      const current = grouped.get(family.key) ?? { key: family.key, label: family.label, items: [], contextCount: 0, periodSemantics: family.periodSemantics };
      current.items.push(item);
      grouped.set(family.key, current);
    });
    const groupedRows = Array.from(grouped.values()).map((group) => ({
      ...group,
      contextCount: new Set(group.items.map((item) => contextOf(item).key)).size,
    }));
    const baseLabelCounts = new Map<string, number>();
    groupedRows.forEach((group) => baseLabelCounts.set(group.label, (baseLabelCounts.get(group.label) ?? 0) + 1));
    const duplicateLabelIndex = new Map<string, number>();
    return groupedRows.map((group) => {
      if ((baseLabelCounts.get(group.label) ?? 0) <= 1) return group;
      const index = (duplicateLabelIndex.get(group.label) ?? 0) + 1;
      duplicateLabelIndex.set(group.label, index);
      // These records have different compatibility metadata (e.g. schema,
      // definition, method, dimension or period semantics) and must not be
      // merged. Provide a readable disambiguator without exposing raw V1/V2.
      return { ...group, label: `${group.label} · Compatibility group ${index}` };
    }).sort((a, b) => a.label.localeCompare(b.label));
  }, [diagnosticItems]);

  const selectedGroup = groups.find((group) => group.key === selectedGroupKey) ?? groups[0] ?? null;
  const points = useMemo<ObservationPoint[]>(() => {
    if (!selectedGroup) return [];
    return selectedGroup.items.map((item) => {
      const temporal = timeOf(item);
      const value = item.source_reported_value;
      if (!temporal || typeof value !== "number" || !Number.isFinite(value)) return null;
      const context = contextOf(item);
      return {
        item, time: temporal.timestamp, dateOnly: temporal.dateOnly, value,
        label: temporal.original, contextKey: context.key, contextLabel: context.label,
      } as ObservationPoint;
    }).filter((point): point is ObservationPoint => point !== null)
      .sort((a, b) => a.time - b.time || a.value - b.value || text(a.item.evidence_id).localeCompare(text(b.item.evidence_id)))
      .slice(-200);
  }, [selectedGroup]);

  if (!data || !Array.isArray(data.items) || data.items.length === 0) return null;
  const diagnosticCandidates = data.items.map(record).filter((item): item is MetricItem => item !== null)
    .filter((item) => item.diagnostic_visualization_state === "SOURCE_REPORTED_DIAGNOSTIC_ONLY").length;

  if (!diagnosticItems.length || !selectedGroup || !points.length) {
    return <section className="mb-6 rounded-3xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3"><div><div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-amber-700">Source-reported diagnostic view</div><h3 className="mt-1 text-xl font-semibold tracking-tight text-slate-950">Metric observations</h3></div><span className="rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-amber-800">Diagnostic only</span></div>
      <p className="mt-3 text-sm leading-6 text-slate-700">No in-scope source-reported observation meets the current plotting contract of disclosed numeric value, eligible scope and an explicit source timestamp. This does not mean the Registry contains no metrics.</p>
      <p className="mt-2 text-xs leading-5 text-slate-500">Claim type: {humanize(claimType, "Claim type unknown")} · Diagnostic candidates identified: {diagnosticCandidates.toLocaleString("en-US")}.</p>
    </section>;
  }

  const values = points.map((point) => point.value);
  const times = points.map((point) => point.time);
  const minValue = Math.min(...values), maxValue = Math.max(...values);
  const valuePad = maxValue === minValue ? Math.max(Math.abs(maxValue) * 0.1, 1) : (maxValue - minValue) * 0.1;
  const minY = minValue - valuePad, maxY = maxValue + valuePad;
  const minTime = Math.min(...times), maxTime = Math.max(...times);
  const withTime = (maxTime - minTime) <= 48 * 60 * 60 * 1000;
  const plot = { left: 82, right: 24, top: 28, bottom: 58, width: 1040, height: 380 };
  const plotWidth = plot.width - plot.left - plot.right;
  const plotHeight = plot.height - plot.top - plot.bottom;
  const xAt = (timestamp: number, _index: number) => minTime === maxTime
    ? plot.left + plotWidth / 2
    : plot.left + ((timestamp - minTime) / (maxTime - minTime)) * plotWidth;
  const yAt = (value: number) => plot.top + ((maxY - value) / (maxY - minY)) * plotHeight;
  const contexts = Array.from(new Map<string, string>(points.map((point) => [point.contextKey, point.contextLabel] as [string, string])).entries());
  const contextIndex = new Map<string, number>(contexts.map(([key], index) => [key, index] as [string, number]));
  const unit = humanize(selectedGroup.items[0]?.source_reported_unit, "Unit not supplied");
  const envUnknown = selectedGroup.items.some((item) => !String(item.source_environment ?? item.environment ?? "").trim() || String(item.source_environment ?? item.environment ?? "").toUpperCase() === "UNKNOWN");
  const scopeUnknown = selectedGroup.items.some((item) => !record(item.scope) || !Object.keys(record(item.scope) ?? {}).length);
  const semanticsUnknown = selectedGroup.periodSemantics === "PERIOD_SEMANTICS_NOT_SUPPLIED" || selectedGroup.periodSemantics.toUpperCase().includes("UNKNOWN");
  const hasIntervalBoundaries = selectedGroup.items.some((item) => {
    const start = item.period_start;
    const end = item.period_end;
    if (start == null || end == null) return false;
    if (String(start).trim() === String(end).trim()) return false;
    const explicit = (value: unknown) => typeof value === "string" && /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value.trim());
    if (!explicit(start) || !explicit(end)) return true;
    const startMs = Date.parse(String(start));
    const endMs = Date.parse(String(end));
    return !Number.isFinite(startMs) || !Number.isFinite(endMs) || startMs !== endMs;
  });

  // When identical timestamp/value pairs overlap, nudge the markers horizontally only
  // to make separate source records visible. Their numeric values are never combined.
  const coordinates = points.map((point, index) => {
    const coincident = points.map((candidate, candidateIndex) => ({ candidate, candidateIndex }))
      .filter(({ candidate }) => candidate.time === point.time && candidate.value === point.value);
    const offsetIndex = coincident.findIndex(({ candidateIndex }) => candidateIndex === index);
    const offset = coincident.length > 1 ? (offsetIndex - (coincident.length - 1) / 2) * 9 : 0;
    return { point, index, x: xAt(point.time, index) + offset, y: yAt(point.value), coincidentCount: coincident.length };
  });

  return <section className="mb-6 space-y-4 rounded-3xl border border-amber-200 bg-white p-5 shadow-sm sm:p-6">
    <div className="flex flex-wrap items-start justify-between gap-3"><div className="max-w-4xl"><div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-amber-700">Source-reported diagnostic view</div><h3 className="mt-1 text-xl font-semibold tracking-tight text-slate-950">Metric observation comparison</h3><p className="mt-2 text-sm leading-6 text-slate-600">Compatible metric definitions share one inspection canvas. Each dot remains an individual source report; contexts are distinguished, never averaged, and no trend line is inferred.</p></div><span className="rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-amber-800">Diagnostic only</span></div>

    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <div className="rounded-2xl border border-slate-200 bg-slate-50 p-3"><div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Source observations</div><div className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{points.length.toLocaleString("en-US")}</div><div className="text-xs text-slate-500">Up to 200 individual records in this view.</div></div>
      <div className="rounded-2xl border border-slate-200 bg-slate-50 p-3"><div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Measurement unit</div><div className="mt-1 text-sm font-semibold text-slate-950">{unit}</div><div className="text-xs text-slate-500">No unit conversion or aggregation.</div></div>
      <div className="rounded-2xl border border-slate-200 bg-slate-50 p-3"><div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Distinct contexts</div><div className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{contexts.length}</div><div className="text-xs text-slate-500">Environment and scope shown separately.</div></div>
      <div className={`rounded-2xl border p-3 ${envUnknown || scopeUnknown || semanticsUnknown ? "border-amber-200 bg-amber-50/60" : "border-emerald-200 bg-emerald-50/60"}`}><div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-600">Comparability metadata</div><div className="mt-1 text-sm font-semibold text-slate-950">{envUnknown || scopeUnknown || semanticsUnknown ? "Incomplete" : "Present"}</div><div className="text-xs text-slate-600">{[envUnknown ? "Environment not supplied" : "", scopeUnknown ? "Scope not supplied" : "", semanticsUnknown ? "Period semantics not supplied" : ""].filter(Boolean).join(" · ") || "Required descriptive fields are present; values remain source-reported."}</div></div>
    </div>

    {groups.length > 1 ? <div className="max-w-4xl"><label className="mb-1 block text-xs font-semibold uppercase tracking-[0.12em] text-slate-600" htmlFor="source-metric-diagnostic-group">Metric family</label><select id="source-metric-diagnostic-group" value={selectedGroup.key} onChange={(event) => { setSelectedGroupKey(event.target.value); setHoveredPointIndex(null); }} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100">{groups.map((group) => <option key={group.key} value={group.key}>{group.label} · {group.items.length} records · {group.contextCount} contexts</option>)}</select><p className="mt-1 text-xs text-slate-500">Metric families are separated by native key, source, schema, unit/dimension and methodology. Environment and scope become distinct contexts within a family.</p></div> : null}

    {contexts.length ? <details className="rounded-xl border border-slate-200 bg-slate-50" data-testid="source-metric-context-legend">
      <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-2 px-3 py-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
        <span className="min-w-0"><span className="block text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-700">Context legend</span><span className="mt-1 block text-xs leading-5 text-slate-500">{contexts.length} distinct contexts · Each marker represents a separate source report</span></span>
        <span className="rounded-full border border-slate-300 bg-white px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-600">Show / hide legend</span>
      </summary>
      <div className="border-t border-slate-200 px-3 py-3"><div className="flex flex-wrap gap-x-4 gap-y-2">{contexts.map(([key, label], index) => <div key={key} className="flex max-w-full items-start gap-2 text-xs leading-5 text-slate-700"><span className="mt-1 inline-block h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: CONTEXT_COLORS[index % CONTEXT_COLORS.length] }} /><span className="break-words">{label}</span></div>)}</div></div>
    </details> : null}

    <div className="rounded-2xl border border-slate-200 bg-slate-50 p-2 sm:p-4">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2 px-1"><div className="text-xs font-semibold text-slate-700">Observation plot</div><div className="text-[11px] text-slate-500">Hover over or keyboard-focus a marker to inspect its source record.</div></div>
      <svg viewBox={`0 0 ${plot.width} ${plot.height}`} role="group" aria-label={`Independent source-reported observations for ${selectedGroup.label}; no aggregation or connecting line`} onMouseLeave={() => setHoveredPointIndex(null)} className="h-auto w-full overflow-visible">
        {Array.from({ length: 5 }, (_, index) => { const value = maxY - ((maxY - minY) * index / 4); const y = yAt(value); return <g key={`grid-${index}`}><line x1={plot.left} y1={y} x2={plot.width - plot.right} y2={y} stroke="#dbe3ee" strokeDasharray="4 5" /><text x={plot.left - 10} y={y + 4} fill="#64748b" textAnchor="end" fontSize="11">{formatValue(value)}</text></g>; })}
        <line x1={plot.left} y1={plot.top} x2={plot.left} y2={plot.height - plot.bottom} stroke="#94a3b8" /><line x1={plot.left} y1={plot.height - plot.bottom} x2={plot.width - plot.right} y2={plot.height - plot.bottom} stroke="#94a3b8" />
        <text x={18} y={plot.top + plotHeight / 2} fill="#475569" fontSize="11" textAnchor="middle" transform={`rotate(-90 18 ${plot.top + plotHeight / 2})`}>{unit}</text>
        {coordinates.map(({ point, index, x, y, coincidentCount }) => {
          const evidenceId = text(point.item.evidence_id, "Evidence identifier not supplied");
          const mapping = mappingStateLabel(point.item.claim_disposition ?? point.item.mapping_status);
          const title = `${formatDateValue(point.label, workspaceTimezone)} · ${formatValue(point.value)} ${unit} · ${point.contextLabel} · ${mapping} · ${evidenceId}${coincidentCount > 1 ? ` · ${coincidentCount} coincident reports; marker offset only for visibility` : ""}`;
          const color = CONTEXT_COLORS[(contextIndex.get(point.contextKey) ?? 0) % CONTEXT_COLORS.length];
          const active = hoveredPointIndex === index;
          return <circle key={`${evidenceId}-${index}`} cx={x} cy={y} r={active ? 7 : 5} fill={color} fillOpacity={active ? 1 : 0.9} stroke={active ? "#0f172a" : "#ffffff"} strokeWidth={active ? 2 : 1.5} tabIndex={0} role="img" aria-label={title} onMouseEnter={() => setHoveredPointIndex(index)} onFocus={() => setHoveredPointIndex(index)} onBlur={() => setHoveredPointIndex((current) => current === index ? null : current)} style={{ cursor: "help", outline: "none" }}><title>{title}</title></circle>;
        })}
        {hoveredPointIndex !== null && coordinates[hoveredPointIndex] ? (() => {
          const active = coordinates[hoveredPointIndex];
          const tooltipWidth = 356;
          const tooltipHeight = 94;
          const tooltipX = Math.max(plot.left + 6, Math.min(active.x + 12, plot.width - plot.right - tooltipWidth));
          const aboveY = active.y - tooltipHeight - 12;
          const tooltipY = aboveY >= plot.top ? aboveY : Math.min(active.y + 12, plot.height - plot.bottom - tooltipHeight);
          const tooltipLines = [
            compactText(`${formatDateValue(active.point.label, workspaceTimezone)} · ${formatValue(active.point.value)} ${unit}`, 58),
            compactText(active.point.contextLabel, 58),
            compactText(`Mapping · ${mappingStateLabel(active.point.item.claim_disposition ?? active.point.item.mapping_status)}`, 58),
            compactText(`Evidence ID · ${text(active.point.item.evidence_id, "Not supplied")}`, 58),
          ];
          return <g pointerEvents="none" aria-hidden="true"><rect x={tooltipX} y={tooltipY} width={tooltipWidth} height={tooltipHeight} rx={9} fill="#0f172a" fillOpacity="0.97" stroke="#475569" strokeWidth={1}/>{tooltipLines.map((line, lineIndex) => <text key={`${lineIndex}-${line}`} x={tooltipX + 12} y={tooltipY + 19 + lineIndex * 21} fill={lineIndex === 0 ? "#ffffff" : "#e2e8f0"} fontSize={lineIndex === 0 ? 11 : 10} fontWeight={lineIndex === 0 ? 600 : 400}>{line}</text>)}</g>;
        })() : null}
        <text x={plot.left} y={plot.height - 22} fill="#64748b" fontSize="11">{formatDate(minTime, workspaceTimezone, withTime)}</text><text x={plot.width - plot.right} y={plot.height - 22} fill="#64748b" fontSize="11" textAnchor="end">{formatDate(maxTime, workspaceTimezone, withTime)}</text><text x={plot.left + plotWidth / 2} y={plot.height - 4} fill="#475569" fontSize="11" textAnchor="middle">{hasIntervalBoundaries ? "Measurement period end" : "Source-reported timestamp"} · workspace timezone: {workspaceTimezone}</text>
      </svg>
    </div>

    <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3 text-xs leading-5 text-amber-950"><strong>Governance boundary:</strong> values remain source-reported. The graph does not connect dots, smooth, average, convert units, infer missing scope or award decision/eligibility credit. If period semantics are missing, the plot is a side-by-side observation view—not a validated time series. Overlapping markers may be spaced horizontally only to reveal distinct records.</div>

    <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white" aria-label="Observation records" data-testid="source-metric-observation-table">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-3 py-3 sm:px-4"><div><h4 className="text-xs font-semibold text-slate-900">Source observation records</h4><p className="mt-1 text-[11px] text-slate-500">Most recent first · all plotted records are available below.</p></div><span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] font-semibold tabular-nums text-slate-600">{points.length.toLocaleString("en-US")} records</span></div>
      <div className="max-h-[30rem] overflow-auto overscroll-contain">
        <table className="w-full min-w-[1000px] table-fixed border-separate border-spacing-0 text-left text-xs">
          <colgroup><col className="w-[18%]"/><col className="w-[9%]"/><col className="w-[25%]"/><col className="w-[15%]"/><col className="w-[20%]"/><col className="w-[13%]"/></colgroup>
          <thead className="sticky top-0 z-20 bg-slate-50 text-[10px] uppercase tracking-[0.1em] text-slate-600 shadow-sm"><tr><th scope="col" className="border-b border-slate-200 px-3 py-3 font-semibold">Observation time / period end</th><th scope="col" className="border-b border-slate-200 px-3 py-3 font-semibold">Source value</th><th scope="col" className="border-b border-slate-200 px-3 py-3 font-semibold">Context</th><th scope="col" className="border-b border-slate-200 px-3 py-3 font-semibold">Mapping state</th><th scope="col" className="border-b border-slate-200 px-3 py-3 font-semibold">Review reasons</th><th scope="col" className="border-b border-slate-200 px-3 py-3 font-semibold">Evidence ID</th></tr></thead>
          <tbody className="divide-y divide-slate-100 bg-white">{points.slice().reverse().map((point, index) => {
            const context = contextDetails(point.item);
            const mapping = mappingStateLabel(point.item.claim_disposition ?? point.item.mapping_status);
            const reviewReasons = reviewReasonLabels(point.item);
            const evidenceId = text(point.item.evidence_id, "Identifier not supplied");
            return <tr key={`${evidenceId}-${index}`} className="align-top transition-colors hover:bg-slate-50/80">
              <td className="border-b border-slate-100 px-3 py-3 text-slate-700"><time dateTime={point.label} title={formatDateValue(point.label, workspaceTimezone)} className="block min-w-0 whitespace-normal break-words font-medium leading-5"><span className="block">{formatDate(point.time, point.dateOnly ? "UTC" : workspaceTimezone, false)}</span>{point.dateOnly ? <span className="mt-1 block text-[10px] font-normal text-slate-400">Date only · no instant</span> : <span className="mt-1 block break-words text-[11px] font-medium text-slate-600">{formatClockTime(point.time, workspaceTimezone)}</span>}</time></td>
              <td className="border-b border-slate-100 px-3 py-3"><span className="font-semibold tabular-nums text-slate-950">{formatValue(point.value)}</span><span className="ml-1 text-[10px] text-slate-500">{unit}</span></td>
              <td className="border-b border-slate-100 px-3 py-3"><dl className="space-y-1.5">{context.map(([label, value]) => <div key={`${label}-${value}`} className="grid grid-cols-[5.25rem_minmax(0,1fr)] gap-2"><dt className="min-w-0 break-words text-[10px] font-medium text-slate-500">{label}</dt><dd className="min-w-0 break-words leading-4 text-slate-700">{value}</dd></div>)}</dl></td>
              <td className="border-b border-slate-100 px-3 py-3"><span className="inline-flex max-w-full break-words rounded-lg border border-slate-200 bg-slate-50 px-2 py-1.5 leading-4 text-slate-700">{mapping}</span></td>
              <td className="border-b border-slate-100 px-3 py-3"><div className="space-y-1.5">{reviewReasons.map((reason) => <div key={reason} className="min-w-0 break-words rounded-md border border-amber-100 bg-amber-50/70 px-2 py-1.5 leading-4 text-amber-900">{reason}</div>)}</div></td>
              <td className="border-b border-slate-100 px-3 py-3"><code title={evidenceId} className="block break-all rounded-md bg-slate-50 px-2 py-1.5 font-mono text-[10px] leading-4 text-slate-600">{evidenceId}</code></td>
            </tr>;
          })}</tbody>
        </table>
      </div>
    </section>
  </section>;
}
