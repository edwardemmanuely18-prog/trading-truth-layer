"use client";

import { Fragment, type FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { Activity, AlertTriangle, CalendarClock, CheckCircle2, ChevronLeft, ChevronRight, Clock3, Database, Info, Play, RefreshCw, RotateCcw, Search, ShieldCheck } from "lucide-react";
import type {
  MarketEnvironmentAcquisitionRun,
  MarketEnvironmentAuditEvent,
  MarketEnvironmentAcquisitionIntelligence,
  MarketEnvironmentConnector,
  MarketEnvironmentDataset,
  MarketEnvironmentDimension,
  MarketEnvironmentAnalyticsBatch,
  MarketEnvironmentAnalyticsTimelinePage,
  MarketEnvironmentIndicator,
  MarketEnvironmentIndicatorMethod,
  MarketEnvironmentSeriesAvailability,
  MarketEnvironmentObservation,
  MarketEnvironmentRelease,
  MarketEnvironmentReleasePage,
  MarketEnvironmentReleaseQuery,
  MarketEnvironmentSeries,
  MarketEnvironmentSource,
  MarketEnvironmentState,
  MarketEnvironmentStateSnapshot,
  MarketEnvironmentContemporaneousStateMaterialization,
} from "../../lib/market-environment-api";
import { marketEnvironmentApi } from "../../lib/market-environment-api";
import WorkspaceRequestFailureNotice from "../WorkspaceRequestFailureNotice";
import {
  ActionButton,
  DataTable,
  EmptyState,
  ErrorNotice,
  ExternalLink,
  InfoNotice,
  LoadingState,
  MetricCard,
  PageHeading,
  Panel,
  StatusPill,
  SuccessMessage,
  useMarketEnvironmentRegionalTime,
  formatUiLabel,
} from "./MarketEnvironmentUI";
import type { MarketEnvironmentSection } from "./MarketEnvironmentUI";
import {
  filterVisibleMarketEnvironmentAcquisitionRuns,
  filterVisibleMarketEnvironmentAuditEvents,
  filterVisibleMarketEnvironmentConnectors,
  filterVisibleMarketEnvironmentDatasets,
  filterVisibleMarketEnvironmentIndicators,
  filterVisibleMarketEnvironmentObservations,
  filterVisibleMarketEnvironmentReleases,
  filterVisibleMarketEnvironmentSeries,
  filterVisibleMarketEnvironmentSources,
  getHiddenMarketEnvironmentDatasetIds,
  getHiddenMarketEnvironmentSeriesIds,
  getHiddenMarketEnvironmentSourceIds,
  hasHiddenMarketEnvironmentReference,
} from "./MarketEnvironmentVisibility";


const SECTION_META: Record<Exclude<MarketEnvironmentSection, "overview">, { title: string; eyebrow: string; description: string }> = {
  sources: { title: "Source authority registry", eyebrow: "Provenance foundation", description: "Review the origin, authority class, provider endpoint, authentication model and reuse terms associated with each registered market-data source." },
  connectors: { title: "Provider connectors", eyebrow: "Acquisition adapters", description: "Inspect connector readiness and non-secret credential environment-variable references. Secret values are never returned or configured from this interface." },
  datasets: { title: "Dataset catalog", eyebrow: "Provider data products", description: "Inspect the provider-specific datasets that define collection boundaries, source lineage and expected frequency." },
  series: { title: "Series catalog", eyebrow: "Canonical indicator definitions", description: "Browse explicit source series mapped to a controlled market dimension, including native units and frequency." },
  observations: { title: "Source observations", eyebrow: "Canonical time-series records", description: "Inspect current observations with source period, vintage and temporal-availability metadata. Ingestion time is not treated as publication time." },
  releases: { title: "Source releases", eyebrow: "Provider release and revision context", description: "Review source-supplied release or update timestamps, reference-period coverage and vintage dates independently of TTL ingestion time." },
  analytics: { title: "Deterministic analytics", eyebrow: "Versioned transformations", description: "Recompute only the backend-supported indicator methods. Results are derived from canonical observations and are not forecasts or causal claims." },
  states: { title: "Dimension states", eyebrow: "Coverage and data condition", description: "Review persisted dimension snapshots for observed-series coverage, freshness and coherence. A state snapshot does not produce a universal market regime." },
  acquisition: { title: "Acquisition operations", eyebrow: "Durable provider collection", description: "Create workspace-scoped acquisition requests, submit pending runs to the dedicated worker, and request retries within backend attempt limits." },
  "claim-context": { title: "Claim market context", eyebrow: "Point-in-time materialization", description: "Materialize or retrieve the market-context snapshot for a canonical Claim Operations claim and version." },
  audit: { title: "Market Environment audit events", eyebrow: "Operational governance", description: "Inspect persisted workspace audit records for connector-independent acquisition, analytical and state changes." },
};

const INDICATOR_METHODS = ["LEVEL", "ABSOLUTE_CHANGE", "PERCENT_CHANGE", "YEAR_OVER_YEAR"] as const;
const LICENSING_STATUSES = ["PUBLIC", "LICENSED_INTERNAL_USE", "LICENSED_RESEARCH", "ENTITLEMENT_REQUIRED", "REVIEW_REQUIRED"] as const;
const ACQUISITION_RUN_PAGE_SIZE = 50;

function errorText(error: unknown) {
  const message = error instanceof Error ? error.message : "The requested operation failed.";
  return message.replace(/_/g, " ").replace(/\s+/g, " ").trim();
}

function currentDateInputValue(): string {
  // Match the backend acquisition guard, which uses the canonical UTC calendar date.
  return new Date().toISOString().slice(0, 10);
}

function hasFutureAcquisitionWindow(run: MarketEnvironmentAcquisitionRun, today: string): boolean {
  return Boolean(
    (run.requested_start_date && run.requested_start_date > today) ||
    (run.requested_end_date && run.requested_end_date > today)
  );
}

function SelectField({ label, value, onChange, options, disabled = false }: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: Array<{ value: string; label: string }>;
  disabled?: boolean;
}) {
  return (
    <label className="block min-w-0">
      <span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">{label}</span>
      <select value={value} onChange={(event: { target: { value: string } }) => onChange(event.target.value)} disabled={disabled} className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-xs text-slate-800 outline-none transition focus:border-slate-400 focus:ring-2 focus:ring-slate-100 disabled:bg-slate-50">
        {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
      </select>
    </label>
  );
}

function TextField({ label, value, onChange, placeholder, type = "text", min, max }: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  type?: "text" | "date" | "number";
  min?: string;
  max?: string;
}) {
  return (
    <label className="block min-w-0">
      <span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">{label}</span>
      <input type={type} value={value} min={min} max={max} onChange={(event: { target: { value: string } }) => onChange(event.target.value)} placeholder={placeholder} className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-xs text-slate-800 outline-none transition placeholder:text-slate-300 focus:border-slate-400 focus:ring-2 focus:ring-slate-100" />
    </label>
  );
}

function sourceAuthorityTone(value: unknown) {
  const authority = String(value ?? "").trim().toUpperCase();
  if (authority.includes("MULTILATERAL")) {
    return {
      accent: "border-l-indigo-600",
      header: "bg-gradient-to-r from-indigo-50/90 via-white to-white",
      code: "border-indigo-200 bg-indigo-50 text-indigo-800",
      panel: "border-indigo-100 bg-indigo-50/40",
      eyebrow: "text-indigo-700",
    };
  }
  if (authority.includes("CENTRAL_BANK")) {
    return {
      accent: "border-l-blue-700",
      header: "bg-gradient-to-r from-blue-50/90 via-white to-white",
      code: "border-blue-200 bg-blue-50 text-blue-800",
      panel: "border-blue-100 bg-blue-50/40",
      eyebrow: "text-blue-700",
    };
  }
  if (authority.includes("GOVERNMENT")) {
    return {
      accent: "border-l-teal-700",
      header: "bg-gradient-to-r from-teal-50/90 via-white to-white",
      code: "border-teal-200 bg-teal-50 text-teal-800",
      panel: "border-teal-100 bg-teal-50/40",
      eyebrow: "text-teal-700",
    };
  }
  if (authority.includes("DISTRIBUTION")) {
    return {
      accent: "border-l-violet-600",
      header: "bg-gradient-to-r from-violet-50/90 via-white to-white",
      code: "border-violet-200 bg-violet-50 text-violet-800",
      panel: "border-violet-100 bg-violet-50/40",
      eyebrow: "text-violet-700",
    };
  }
  return {
    accent: "border-l-slate-700",
    header: "bg-gradient-to-r from-slate-100/90 via-white to-white",
    code: "border-slate-200 bg-slate-100 text-slate-800",
    panel: "border-slate-200 bg-slate-50/70",
    eyebrow: "text-slate-600",
  };
}

function formatAuthenticationLabel(value: unknown): string {
  const normalized = String(value ?? "").trim().toUpperCase();
  if (normalized === "NONE" || normalized === "NO_AUTH") return "No authentication required";
  if (normalized === "API_KEY") return "API key";
  if (normalized === "OAUTH2" || normalized === "OAUTH_2") return "OAuth 2.0";
  if (normalized === "BASIC") return "Username and password";
  return formatUiLabel(value);
}

function SourcesView({ rows }: { rows: MarketEnvironmentSource[] }) {
  const enabledCount = rows.filter((row) => row.enabled).length;
  const authenticatedCount = rows.filter((row) => row.authentication_type !== "NONE").length;
  const metrics = [
    {
      label: "Registered sources",
      value: rows.length,
      note: "Recognized authorities and distribution routes",
      accent: "bg-slate-800",
      surface: "border-slate-200 bg-slate-50/90",
      valueColor: "text-slate-950",
    },
    {
      label: "Enabled sources",
      value: enabledCount,
      note: "Available in the source registry",
      accent: "bg-teal-700",
      surface: "border-teal-200 bg-teal-50/65",
      valueColor: "text-teal-950",
    },
    {
      label: "Authenticated sources",
      value: authenticatedCount,
      note: "Require configured API or access credentials",
      accent: "bg-blue-700",
      surface: "border-blue-200 bg-blue-50/70",
      valueColor: "text-blue-950",
    },
  ];

  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-3">
        {metrics.map((metric) => (
          <div key={metric.label} className={`relative overflow-hidden rounded-2xl border p-4 shadow-sm shadow-slate-900/[0.025] ${metric.surface}`}>
            <div className={`absolute inset-x-0 top-0 h-1 ${metric.accent}`} />
            <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">{metric.label}</div>
            <div className={`mt-2 text-3xl font-semibold tabular-nums tracking-tight ${metric.valueColor}`}>{metric.value}</div>
            <p className="mt-1.5 text-xs leading-5 text-slate-600">{metric.note}</p>
          </div>
        ))}
      </div>

      <Panel
        title="Authority and source registry"
        description="Authority class and producer attribution are distinct: a distribution service is not necessarily the original producer. Each record identifies the source route, access model and applicable reuse terms."
      >
        {rows.length ? (
          <div className="space-y-4">
            {rows.map((row) => {
              const tone = sourceAuthorityTone(row.authority_class);
              return (
                <article key={row.id} className={`overflow-hidden rounded-2xl border border-slate-200 border-l-4 bg-white shadow-sm shadow-slate-900/[0.025] ${tone.accent}`}>
                  <div className={`flex flex-wrap items-start justify-between gap-3 px-4 py-3.5 ${tone.header}`}>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className={`inline-flex items-center rounded-md border px-2 py-1 text-[10px] font-bold tracking-[0.12em] ${tone.code}`}>{formatUiLabel(row.source_code)}</span>
                        <StatusPill value={row.enabled ? "ENABLED" : "DISABLED"} />
                      </div>
                      <h3 className="mt-2 text-sm font-semibold tracking-tight text-slate-950">{row.source_name}</h3>
                      <p className="mt-1 text-xs leading-5 text-slate-600">{row.producer_authority || "Original producer authority is recorded at dataset or series level."}</p>
                    </div>
                    <div className="flex max-w-full flex-wrap items-center justify-start gap-2 sm:justify-end">
                      <StatusPill value={row.authority_class} />
                      <StatusPill value={row.licensing_class} />
                    </div>
                  </div>

                  <div className="grid gap-3 border-t border-slate-100 p-4 sm:grid-cols-3">
                    <div className={`min-w-0 rounded-xl border p-3 ${tone.panel}`}>
                      <div className={`text-[9px] font-bold uppercase tracking-[0.13em] ${tone.eyebrow}`}>Authentication model</div>
                      <div className="mt-1.5 text-sm font-semibold text-slate-900">{formatAuthenticationLabel(row.authentication_type)}</div>
                      <p className="mt-1 text-[11px] leading-4 text-slate-600">Access method used by the registered provider route.</p>
                    </div>
                    <div className="min-w-0 rounded-xl border border-slate-200 bg-slate-50/75 p-3">
                      <div className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-500">Provider endpoint</div>
                      <div className="mt-1.5 break-all"><ExternalLink href={row.base_url}>{row.base_url}</ExternalLink></div>
                      <p className="mt-1 text-[11px] leading-4 text-slate-500">Configured source or distribution endpoint.</p>
                    </div>
                    <div className="min-w-0 rounded-xl border border-blue-100 bg-blue-50/55 p-3">
                      <div className="text-[9px] font-bold uppercase tracking-[0.13em] text-blue-700">Official documentation</div>
                      <div className="mt-1.5"><ExternalLink href={row.documentation_url}>Provider documentation</ExternalLink></div>
                      <p className="mt-1 text-[11px] leading-4 text-slate-600">Technical and access documentation supplied by the authority.</p>
                    </div>
                  </div>

                  {row.terms_url ? (
                    <div className="mx-4 mb-3 flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg border border-slate-100 bg-slate-50/75 px-3 py-2 text-xs text-slate-600">
                      <span className="shrink-0 font-semibold text-slate-700">Terms and permitted use</span>
                      <span className="min-w-0 break-all"><ExternalLink href={row.terms_url}><span className="break-all">{row.terms_url}</span></ExternalLink></span>
                    </div>
                  ) : null}

                  {Object.keys(row.source_metadata ?? {}).length ? (
                    <details className="border-t border-slate-100 px-4 py-3">
                      <summary className="cursor-pointer text-xs font-semibold text-slate-600 marker:text-slate-400 hover:text-slate-900">Technical source metadata</summary>
                      <pre className="mt-3 max-h-56 overflow-auto whitespace-pre-wrap break-words rounded-xl border border-slate-800 bg-slate-950 p-3 text-[10px] leading-4 text-slate-100">{JSON.stringify(row.source_metadata, null, 2)}</pre>
                    </details>
                  ) : null}
                </article>
              );
            })}
          </div>
        ) : (
          <EmptyState title="No source records" description="The backend returned an empty source registry." />
        )}
      </Panel>
    </div>
  );
}

type DatasetFilters = {
  search: string;
  source: string;
  frequency: string;
  status: string;
};

function datasetTone(sourceCode: string) {
  const code = sourceCode.trim().toUpperCase();
  if (code === "BIS") return { accent: "border-l-indigo-600", tint: "from-indigo-50/90 via-white to-white", chip: "border-indigo-200 bg-indigo-50 text-indigo-800", panel: "border-indigo-100 bg-indigo-50/45" };
  if (["ECB", "NYFED"].includes(code)) return { accent: "border-l-blue-600", tint: "from-blue-50/90 via-white to-white", chip: "border-blue-200 bg-blue-50 text-blue-800", panel: "border-blue-100 bg-blue-50/45" };
  if (code === "FRED") return { accent: "border-l-violet-600", tint: "from-violet-50/90 via-white to-white", chip: "border-violet-200 bg-violet-50 text-violet-800", panel: "border-violet-100 bg-violet-50/45" };
  return { accent: "border-l-teal-600", tint: "from-teal-50/90 via-white to-white", chip: "border-teal-200 bg-teal-50 text-teal-800", panel: "border-teal-100 bg-teal-50/45" };
}

function frequencyTone(value: unknown) {
  const frequency = String(value ?? "").trim().toUpperCase();
  if (frequency === "DAILY") return "border-blue-200 bg-blue-50 text-blue-800";
  if (frequency === "WEEKLY") return "border-violet-200 bg-violet-50 text-violet-800";
  if (frequency === "MONTHLY") return "border-teal-200 bg-teal-50 text-teal-800";
  if (frequency === "QUARTERLY") return "border-indigo-200 bg-indigo-50 text-indigo-800";
  if (["ANNUAL", "YEARLY"].includes(frequency)) return "border-amber-200 bg-amber-50 text-amber-800";
  return "border-slate-200 bg-slate-50 text-slate-700";
}

function DatasetPortfolioView({
  rows,
  sources,
  filters,
  onFilterChange,
  onClear,
}: {
  rows: MarketEnvironmentDataset[];
  sources: MarketEnvironmentSource[];
  filters: DatasetFilters;
  onFilterChange: (key: keyof DatasetFilters, value: string) => void;
  onClear: () => void;
}) {
  const enabledCount = rows.filter((row) => row.enabled).length;
  const representedSources = new Set(rows.map((row) => row.source_id)).size;
  const frequencies = [...new Set(rows.map((row) => String(row.default_frequency ?? "NOT_REPORTED").trim().toUpperCase()))];
  const sourceById = new Map(sources.map((source) => [source.id, source]));
  const sourceOptions = [{ value: "", label: "All registered sources" }, ...sources.map((source) => ({ value: source.source_code, label: `${formatUiLabel(source.source_code)} · ${source.source_name}` }))];
  const frequencyOptions = [
    { value: "", label: "All frequencies" },
    ...frequencies.sort().map((frequency) => ({ value: frequency, label: formatUiLabel(frequency) })),
  ];
  const visibleRows = rows.filter((row) => {
    const source = sourceById.get(row.source_id);
    const query = filters.search.trim().toLowerCase();
    const searchable = [row.dataset_code, row.dataset_name, row.description, source?.source_code, source?.source_name]
      .filter(Boolean).join(" ").toLowerCase();
    const sourceMatches = !filters.source || source?.source_code === filters.source;
    const frequencyMatches = !filters.frequency || String(row.default_frequency ?? "NOT_REPORTED").toUpperCase() === filters.frequency;
    const statusMatches = filters.status === "all"
      || (filters.status === "enabled" && row.enabled)
      || (filters.status === "disabled" && !row.enabled);
    return (!query || searchable.includes(query)) && sourceMatches && frequencyMatches && statusMatches;
  });

  const summary = [
    { label: "Registered datasets", value: rows.length, note: "Provider-specific collection boundaries", tone: "indigo" as const },
    { label: "Enabled datasets", value: enabledCount, note: "Currently available in the catalog", tone: "emerald" as const },
    { label: "Providers represented", value: representedSources, note: "Visible source authorities and routes", tone: "blue" as const },
    { label: "Frequency profiles", value: frequencies.length, note: "Distinct catalog collection frequencies", tone: "violet" as const },
  ];

  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {summary.map((metric) => <MetricCard key={metric.label} label={metric.label} value={metric.value} note={metric.note} tone={metric.tone} />)}
      </div>

      <Panel title="Dataset discovery" description="Search dataset identifiers, names and descriptions, or narrow the portfolio by provider, frequency and operational status.">
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          <label className="block min-w-0 xl:col-span-1">
            <span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">Search catalog</span>
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input
                type="search"
                value={filters.search}
                onChange={(event) => onFilterChange("search", event.target.value)}
                placeholder="Dataset, code or provider"
                className="w-full rounded-lg border border-slate-200 bg-white py-2.5 pl-9 pr-3 text-xs text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-blue-300 focus:ring-2 focus:ring-blue-100"
              />
            </div>
          </label>
          <SelectField label="Provider source" value={filters.source} onChange={(value) => onFilterChange("source", value)} options={sourceOptions} />
          <SelectField label="Collection frequency" value={filters.frequency} onChange={(value) => onFilterChange("frequency", value)} options={frequencyOptions} />
          <div className="flex min-w-0 flex-col">
            <SelectField label="Catalog status" value={filters.status} onChange={(value) => onFilterChange("status", value)} options={[{ value: "all", label: "All statuses" }, { value: "enabled", label: "Enabled only" }, { value: "disabled", label: "Disabled only" }]} />
          </div>
        </div>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
          <p className="text-xs text-slate-500"><span className="font-semibold tabular-nums text-slate-800">{visibleRows.length}</span> of {rows.length} datasets shown</p>
          <button type="button" onClick={onClear} className="text-xs font-semibold text-blue-700 transition hover:text-blue-900">Clear filters</button>
        </div>
      </Panel>

      <Panel title="Registered dataset portfolio" description="Canonical dataset definitions, provider lineage and collection configuration. Dataset enablement does not by itself establish series coverage or successful acquisition." action={<span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] font-semibold text-slate-600">{visibleRows.length} records</span>}>
        {visibleRows.length ? (
          <div className="grid gap-4 xl:grid-cols-2">
            {visibleRows.map((row) => {
              const source = sourceById.get(row.source_id);
              const tone = datasetTone(source?.source_code ?? "");
              const frequency = row.default_frequency ? formatUiLabel(row.default_frequency) : "Not reported";
              const schedule = row.schedule_interval_minutes == null ? "Not configured" : `Every ${row.schedule_interval_minutes.toLocaleString()} minutes`;
              const revisionPolicy = row.revision_policy ? formatUiLabel(row.revision_policy) : "Not reported";
              return (
                <article key={row.id} className={`relative overflow-hidden rounded-2xl border border-slate-200 border-l-4 bg-white shadow-sm shadow-slate-900/[0.025] ${tone.accent}`}>
                  <div className={`flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 bg-gradient-to-r px-4 py-4 ${tone.tint}`}>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className={`inline-flex rounded-md border px-2 py-1 text-[10px] font-bold tracking-[0.04em] ${tone.chip}`}>{formatUiLabel(row.dataset_code)}</span>
                        <StatusPill value={row.enabled ? "ENABLED" : "DISABLED"} />
                      </div>
                      <h3 className="mt-2 text-[15px] font-semibold leading-5 tracking-tight text-slate-950">{row.dataset_name}</h3>
                      <p className="mt-1 text-xs font-medium text-slate-600">{source?.source_name ?? "Provider not reported"}{source ? <span className="ml-1.5 text-[10px] font-semibold uppercase tracking-[0.08em] text-slate-400">{formatUiLabel(source.source_code)}</span> : null}</p>
                    </div>
                  </div>
                  <div className="px-4 py-4">
                    <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-400">Dataset scope and description</div>
                    <p className="mt-1.5 whitespace-normal break-words text-xs leading-5 text-slate-700">{row.description?.trim() || "No dataset description has been supplied by the catalog."}</p>
                    <div className="mt-4 grid gap-2 sm:grid-cols-3">
                      <div className={`min-w-0 rounded-xl border p-3 ${tone.panel}`}>
                        <div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">Default frequency</div>
                        <div className="mt-2"><span className={`inline-flex rounded-full border px-2.5 py-1 text-[10px] font-semibold ${frequencyTone(row.default_frequency)}`}>{frequency}</span></div>
                      </div>
                      <div className="min-w-0 rounded-xl border border-slate-200 bg-slate-50/80 p-3">
                        <div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">Collection schedule</div>
                        <div className="mt-2 text-xs font-semibold leading-5 text-slate-800">{schedule}</div>
                      </div>
                      <div className="min-w-0 rounded-xl border border-slate-200 bg-slate-50/80 p-3">
                        <div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">Revision policy</div>
                        <div className="mt-2 text-xs font-semibold leading-5 text-slate-800">{revisionPolicy}</div>
                      </div>
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        ) : (
          <EmptyState title="No matching datasets" description="No registered dataset matches the current search and filter criteria. Clear the filters or choose another provider." action={<button type="button" onClick={onClear} className="text-xs font-semibold text-blue-700 hover:text-blue-900">Clear all filters</button>} />
        )}
      </Panel>
    </div>
  );
}

const CONNECTOR_DISPLAY_NAMES: Record<string, string> = {
  BEA: "U.S. Bureau of Economic Analysis",
  BIS: "Bank for International Settlements",
  BLS: "U.S. Bureau of Labor Statistics",
  ECB: "European Central Bank",
  EIA: "U.S. Energy Information Administration",
  FRED: "Federal Reserve Economic Data distribution connector",
  NYFED: "Federal Reserve Bank of New York",
  OFR: "U.S. Office of Financial Research",
  TREASURY: "U.S. Department of the Treasury",
};

function connectorTone(connectorCode: string) {
  const code = connectorCode.trim().toUpperCase();
  if (code === "BIS") return {
    accent: "border-l-indigo-600",
    tint: "from-indigo-50/90 via-white to-white",
    chip: "border-indigo-200 bg-indigo-50 text-indigo-800",
  };
  if (["ECB", "NYFED"].includes(code)) return {
    accent: "border-l-blue-600",
    tint: "from-blue-50/90 via-white to-white",
    chip: "border-blue-200 bg-blue-50 text-blue-800",
  };
  if (code === "FRED") return {
    accent: "border-l-violet-600",
    tint: "from-violet-50/90 via-white to-white",
    chip: "border-violet-200 bg-violet-50 text-violet-800",
  };
  return {
    accent: "border-l-teal-600",
    tint: "from-teal-50/90 via-white to-white",
    chip: "border-teal-200 bg-teal-50 text-teal-800",
  };
}

function ConnectorsView({ workspaceId, rows, onRefresh }: { workspaceId: number; rows: MarketEnvironmentConnector[]; onRefresh: () => Promise<void> }) {
  const { formatTimestamp } = useMarketEnvironmentRegionalTime();
  const [busyCode, setBusyCode] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [licenseDrafts, setLicenseDrafts] = useState<Record<string, string>>({});

  const enabledCount = rows.filter((row) => row.enabled).length;
  const credentialedCount = rows.filter((row) => row.credential_env_names.length > 0).length;
  const publicAccessCount = rows.filter((row) => !row.credential_env_names.length).length;
  const entitlementReviewCount = rows.filter((row) => ["ENTITLEMENT_REQUIRED", "REVIEW_REQUIRED"].includes(String(row.licensing_status).toUpperCase())).length;

  const update = async (row: MarketEnvironmentConnector, payload: { enabled?: boolean; licensing_status?: string }) => {
    setBusyCode(row.connector_code);
    setError("");
    setSuccess("");
    try {
      await marketEnvironmentApi.updateConnector(workspaceId, row.connector_code, payload);
      setSuccess(`${CONNECTOR_DISPLAY_NAMES[row.connector_code] ?? formatUiLabel(row.connector_code)} configuration updated.`);
      await onRefresh();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusyCode("");
    }
  };

  const summaryCards = [
    { label: "Registered connectors", value: rows.length, note: "Visible provider adapters", tone: "border-slate-200 bg-slate-50 text-slate-900", labelTone: "text-slate-500" },
    { label: "Enabled connectors", value: enabledCount, note: "Available to acquisition services", tone: "border-emerald-200 bg-emerald-50/80 text-emerald-950", labelTone: "text-emerald-800" },
    { label: "Credentialed connectors", value: credentialedCount, note: "Environment references configured", tone: "border-blue-200 bg-blue-50/80 text-blue-950", labelTone: "text-blue-800" },
    { label: "No-key connectors", value: publicAccessCount, note: "No API key reference required", tone: "border-indigo-200 bg-indigo-50/80 text-indigo-950", labelTone: "text-indigo-800" },
  ];

  return (
    <div className="space-y-5">
      {error ? <ErrorNotice message={error} onDismiss={() => setError("")} /> : null}
      {success ? <SuccessMessage>{success}</SuccessMessage> : null}

      <div className="rounded-2xl border border-blue-200 bg-gradient-to-r from-blue-50 via-white to-slate-50 px-4 py-4 shadow-sm shadow-blue-950/[0.02] sm:px-5">
        <div className="flex items-start gap-3">
          <span className="mt-0.5 inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-blue-200 bg-white text-blue-700">
            <ShieldCheck className="h-4 w-4" />
          </span>
          <div className="min-w-0">
            <div className="text-sm font-semibold text-slate-900">Controlled connector administration</div>
            <p className="mt-1 text-xs leading-5 text-slate-600">
              Connector changes require platform-administrator authorization. Workspace owner or operator status alone does not grant global configuration rights. This page displays credential references only; secret values are never returned, stored in the browser or edited here.
            </p>
          </div>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {summaryCards.map((card) => (
          <div key={card.label} className={`rounded-xl border p-4 shadow-sm shadow-slate-900/[0.02] ${card.tone}`}>
            <div className={`text-[10px] font-bold uppercase tracking-[0.13em] ${card.labelTone}`}>{card.label}</div>
            <div className="mt-2 text-2xl font-semibold tabular-nums tracking-tight">{card.value}</div>
            <div className="mt-1 text-[11px] leading-4 text-slate-500">{card.note}</div>
          </div>
        ))}
      </div>

      <Panel
        title="Connector registry and controls"
        description="Review provider adapter identity, configuration entitlement, credential references and recorded acquisition health."
      >
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-4">
          <div>
            <div className="text-sm font-semibold text-slate-900">Provider adapter inventory</div>
            <p className="mt-1 text-xs text-slate-500">Status indicators reflect the backend connector registry, not an independent live connectivity test.</p>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-[10px] font-semibold text-slate-600">
            {enabledCount} of {rows.length} enabled
          </div>
        </div>

        <div className="space-y-3">
          {rows.map((row) => {
            const selectedLicense = licenseDrafts[row.connector_code] ?? row.licensing_status;
            const tone = connectorTone(row.connector_code);
            const connectorName = CONNECTOR_DISPLAY_NAMES[row.connector_code] ?? formatUiLabel(row.connector_code);
            const credentialLabels = row.credential_env_names.map((name) => formatUiLabel(name));
            const lastError = row.last_error_code ? formatUiLabel(row.last_error_code) : "No recent connector error";
            const errorPresent = Boolean(row.last_error_code);

            return (
              <article key={row.id} className={`overflow-hidden rounded-2xl border border-slate-200 border-l-4 bg-white shadow-sm shadow-slate-900/[0.025] transition-shadow hover:shadow-md hover:shadow-slate-900/[0.05] ${tone.accent}`}>
                <div className={`flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 bg-gradient-to-r px-4 py-4 sm:px-5 ${tone.tint}`}>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className={`inline-flex min-w-12 items-center justify-center rounded-md border px-2 py-1 text-[10px] font-bold tracking-[0.08em] ${tone.chip}`}>{formatUiLabel(row.connector_code)}</span>
                      <span className="text-[10px] font-medium text-slate-400">Connector version {row.connector_version}</span>
                    </div>
                    <h3 className="mt-2 text-sm font-semibold tracking-tight text-slate-950">{connectorName}</h3>
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      <StatusPill value={row.enabled ? "ENABLED" : "DISABLED"} />
                      <StatusPill value={row.licensing_status} />
                    </div>
                  </div>

                  <div className="flex w-full flex-wrap items-end gap-2 sm:w-auto sm:justify-end">
                    <label className="min-w-[190px] flex-1 sm:flex-none">
                      <span className="mb-1 block text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">Data entitlement</span>
                      <select
                        aria-label={`${connectorName} data entitlement`}
                        value={selectedLicense}
                        onChange={(event: { target: { value: string } }) => setLicenseDrafts((current) => ({ ...current, [row.connector_code]: event.target.value }))}
                        className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-xs font-medium text-slate-700 outline-none transition focus:border-blue-300 focus:ring-2 focus:ring-blue-100"
                      >
                        {LICENSING_STATUSES.map((status) => <option key={status} value={status}>{formatUiLabel(status)}</option>)}
                      </select>
                    </label>
                    {selectedLicense !== row.licensing_status ? (
                      <ActionButton variant="light" disabled={busyCode === row.connector_code} onClick={() => void update(row, { licensing_status: selectedLicense })}>
                        Save entitlement
                      </ActionButton>
                    ) : null}
                    <ActionButton variant={row.enabled ? "danger" : "dark"} disabled={busyCode === row.connector_code} onClick={() => void update(row, { enabled: !row.enabled })}>
                      {busyCode === row.connector_code ? "Saving…" : row.enabled ? "Disable connector" : "Enable connector"}
                    </ActionButton>
                  </div>
                </div>

                <div className="grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-3 sm:p-5">
                  <div className="min-w-0 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
                    <div className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-500">Credential configuration</div>
                    {credentialLabels.length ? (
                      <>
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {credentialLabels.map((label) => <span key={label} className="rounded-md border border-blue-200 bg-blue-50 px-2 py-1 text-[11px] font-semibold text-blue-800">{label}</span>)}
                        </div>
                        <p className="mt-2 text-[10px] leading-4 text-slate-500">Environment variable references only. Secret values remain server-side.</p>
                      </>
                    ) : (
                      <div className="mt-2 text-xs font-medium text-slate-700">No API key reference required</div>
                    )}
                  </div>

                  <div className="min-w-0 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
                    <div className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-500">Last successful acquisition</div>
                    <div className="mt-2 text-xs font-semibold tabular-nums text-slate-800">{formatTimestamp(row.last_success_at)}</div>
                    <p className="mt-2 text-[10px] leading-4 text-slate-500">Most recent successful run recorded by the backend.</p>
                  </div>

                  <div className={`min-w-0 rounded-xl border p-3 ${errorPresent ? "border-amber-200 bg-amber-50/70" : "border-slate-200 bg-slate-50/70"}`}>
                    <div className={`text-[9px] font-bold uppercase tracking-[0.13em] ${errorPresent ? "text-amber-800" : "text-slate-500"}`}>Latest diagnostic</div>
                    <div className={`mt-2 text-xs font-semibold ${errorPresent ? "text-amber-900" : "text-slate-700"}`}>{lastError}</div>
                    <p className="mt-2 text-[10px] leading-4 text-slate-500">{errorPresent ? "A provider error code is recorded; inspect acquisition history for its run-level diagnostic." : "No connector-level error code is currently recorded."}</p>
                  </div>
                </div>
              </article>
            );
          })}
          {!rows.length ? <EmptyState title="No connector records" description="The connector registry returned no rows." /> : null}
        </div>
      </Panel>

      {entitlementReviewCount > 0 ? (
        <InfoNotice>{entitlementReviewCount} connector{entitlementReviewCount === 1 ? "" : "s"} require an entitlement or licensing review. A public endpoint does not automatically grant redistribution rights.</InfoNotice>
      ) : null}
    </div>
  );
}

function formatAcquisitionDate(
  value: string | null | undefined,
  formatDateOnly: (value?: string | null, fallback?: string) => string,
): string {
  if (!value) return "Provider default";
  return formatDateOnly(String(value).slice(0, 10), "Provider default");
}

function formatAcquisitionWindow(
  start: string | null | undefined,
  end: string | null | undefined,
  formatDateOnly: (value?: string | null, fallback?: string) => string,
): string {
  const from = start ? formatAcquisitionDate(start, formatDateOnly) : "Provider default";
  const to = end ? formatAcquisitionDate(end, formatDateOnly) : "Latest available";
  return `From ${from}\nto ${to}`;
}

function acquisitionProviderNotes(run: MarketEnvironmentAcquisitionRun): Array<{ series_code?: string; code?: string; message: string }> {
  return Array.isArray(run.provider_diagnostics)
    ? run.provider_diagnostics.filter((item) => item && typeof item.message === "string" && item.message.trim().length > 0)
    : [];
}

function humanizeAcquisitionDiagnostic(value?: string | null): string {
  return String(value ?? "").replace(/_/g, " ").replace(/\s+/g, " ").trim();
}

function AcquisitionView({ workspaceId, datasets, series, sources, runs, runTotal, runOffset, runLimit, runPaging, runHasNext, runHasPrevious, onPage, refresh }: {
  workspaceId: number;
  datasets: MarketEnvironmentDataset[];
  series: MarketEnvironmentSeries[];
  sources: MarketEnvironmentSource[];
  runs: MarketEnvironmentAcquisitionRun[];
  runTotal: number;
  runOffset: number;
  runLimit: number;
  runPaging: boolean;
  runHasNext: boolean;
  runHasPrevious: boolean;
  onPage: (offset: number) => Promise<void>;
  refresh: () => Promise<void>;
}) {
  const { formatTimestamp, formatDateOnly } = useMarketEnvironmentRegionalTime();
  const [datasetCode, setDatasetCode] = useState("");
  const [selectedSeries, setSelectedSeries] = useState<string[]>([]);
  const [acquisitionMode, setAcquisitionMode] = useState<"LATEST_COLLECTION" | "HISTORICAL_BACKFILL" | "CLAIM_PERIOD_SUPPORT">("HISTORICAL_BACKFILL");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [claimPeriodStart, setClaimPeriodStart] = useState("");
  const [claimPeriodEnd, setClaimPeriodEnd] = useState("");
  const [intelligence, setIntelligence] = useState<MarketEnvironmentAcquisitionIntelligence | null>(null);
  const [intelligenceLoading, setIntelligenceLoading] = useState(false);
  const [intelligenceError, setIntelligenceError] = useState("");
  const [busyRun, setBusyRun] = useState("");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const today = useMemo(() => currentDateInputValue(), []);
  const availableDatasets = useMemo(() => datasets.filter((row) => row.enabled), [datasets]);
  const selectedDataset = availableDatasets.find((row) => row.dataset_code === datasetCode) ?? availableDatasets[0];
  const availableSeries = useMemo(() => series.filter((row) => row.dataset_id === selectedDataset?.id), [series, selectedDataset]);
  const pageCount = Math.max(1, Math.ceil(runTotal / Math.max(runLimit, 1)));
  const currentPage = Math.floor(runOffset / Math.max(runLimit, 1)) + 1;
  const firstVisibleRun = runTotal > 0 ? runOffset + 1 : 0;
  const lastVisibleRun = Math.min(runOffset + runs.length, runTotal);
  const selectedSeriesCodes = useMemo(
    () => availableSeries.filter((row) => selectedSeries.includes(row.id)).map((row) => row.series_code),
    [availableSeries, selectedSeries],
  );
  const selectedSeriesCodesKey = selectedSeriesCodes.join("|");
  const seriesGuidanceByCode = useMemo(
    () => new Map((intelligence?.series ?? []).map((row) => [row.series_code, row])),
    [intelligence],
  );

  useEffect(() => {
    if (!availableDatasets.some((row) => row.dataset_code === datasetCode)) {
      setDatasetCode(availableDatasets[0]?.dataset_code ?? "");
      setSelectedSeries([]);
    }
  }, [datasetCode, availableDatasets]);
  useEffect(() => {
    setSelectedSeries((current) => current.filter((id) => availableSeries.some((row) => row.id === id)));
  }, [availableSeries]);

  useEffect(() => {
    if (!selectedDataset) {
      setIntelligence(null);
      setIntelligenceError("");
      return;
    }
    let cancelled = false;
    const loadIntelligence = async () => {
      setIntelligenceLoading(true);
      setIntelligence(null);
      setIntelligenceError("");
      try {
        const result = await marketEnvironmentApi.getAcquisitionIntelligence(workspaceId, selectedDataset.dataset_code, {
          ...(acquisitionMode === "HISTORICAL_BACKFILL" && startDate ? { start_date: startDate } : {}),
          ...(acquisitionMode === "HISTORICAL_BACKFILL" && endDate ? { end_date: endDate } : {}),
          ...(acquisitionMode === "CLAIM_PERIOD_SUPPORT" && claimPeriodStart && claimPeriodEnd ? { claim_period_start: claimPeriodStart } : {}),
          ...(acquisitionMode === "CLAIM_PERIOD_SUPPORT" && claimPeriodStart && claimPeriodEnd ? { claim_period_end: claimPeriodEnd } : {}),
          collection_mode: acquisitionMode,
          ...(acquisitionMode === "CLAIM_PERIOD_SUPPORT" && startDate ? { start_date: startDate } : {}),
          ...(acquisitionMode === "CLAIM_PERIOD_SUPPORT" && endDate ? { end_date: endDate } : {}),
          ...(selectedSeriesCodes.length ? { series_codes: selectedSeriesCodes } : {}),
        });
        if (!cancelled) setIntelligence(result);
      } catch (loadError) {
        if (!cancelled) {
          setIntelligence(null);
          setIntelligenceError(errorText(loadError));
        }
      } finally {
        if (!cancelled) setIntelligenceLoading(false);
      }
    };
    void loadIntelligence();
    return () => { cancelled = true; };
  }, [
    workspaceId,
    selectedDataset?.dataset_code,
    acquisitionMode,
    startDate,
    endDate,
    claimPeriodStart,
    claimPeriodEnd,
    selectedSeriesCodesKey,
  ]);

  const createRun = async (event: FormEvent) => {
    event.preventDefault(); setError(""); setSuccess("");
    if (!selectedDataset) { setError("Select a dataset before creating an acquisition run."); return; }
    if (!selectedSeries.length) { setError("Select at least one series for this run."); return; }
    if (intelligenceLoading || !intelligence) { setError("Acquisition guidance is still loading or unavailable. Refresh the guidance before creating a run."); return; }
    if (!intelligence.preflight.can_create_run) { setError(intelligence.preflight.blocking_issues.map((item) => item.message).join(" ") || "Resolve the acquisition preflight issues before creating a run."); return; }
    if (acquisitionMode === "HISTORICAL_BACKFILL" && (!startDate || !endDate)) {
      setError("Enter both start and end dates for a historical backfill. Use Latest collection when no date bounds are required."); return;
    }
    if (acquisitionMode === "CLAIM_PERIOD_SUPPORT") {
      if (!claimPeriodStart || !claimPeriodEnd) { setError("Enter both claim-period dates before preparing a claim-support acquisition."); return; }
      if (!startDate || !endDate) { setError("Apply the recommended acquisition window or enter both acquisition dates before creating this run."); return; }
    }
    const submittedStart = acquisitionMode === "LATEST_COLLECTION" ? "" : startDate;
    const submittedEnd = acquisitionMode === "LATEST_COLLECTION" ? "" : endDate;
    if (submittedStart && submittedEnd && submittedStart > submittedEnd) { setError("The start date must be on or before the end date."); return; }
    if ((submittedStart && submittedStart > today) || (submittedEnd && submittedEnd > today)) {
      setError(`Historical provider acquisition cannot use future dates. Choose dates on or before ${today}.`);
      return;
    }
    setCreating(true);
    try {
      const created = await marketEnvironmentApi.createAcquisitionRun(workspaceId, {
        dataset_code: selectedDataset.dataset_code,
        series_codes: selectedSeriesCodes,
        ...(submittedStart ? { start_date: submittedStart } : {}),
        ...(submittedEnd ? { end_date: submittedEnd } : {}),
      });
      setSuccess(`Run ${created.id.slice(0, 8)} was created as a pending request. Submit it for dedicated worker processing from the run register when ready.`);
      setSelectedSeries([]); setStartDate(""); setEndDate("");
      if (acquisitionMode === "CLAIM_PERIOD_SUPPORT") { setClaimPeriodStart(""); setClaimPeriodEnd(""); }
      await onPage(0);
    } catch (err) { setError(errorText(err)); }
    finally { setCreating(false); }
  };

  const actOnRun = async (run: MarketEnvironmentAcquisitionRun, action: "execute" | "retry") => {
    setBusyRun(run.id); setError(""); setSuccess("");
    try {
      const result = action === "execute"
        ? await marketEnvironmentApi.executeAcquisitionRun(workspaceId, run.id)
        : await marketEnvironmentApi.retryAcquisitionRun(workspaceId, run.id);
      const persistedStatus = formatUiLabel(result.status);
      const wasQueued = result.queued === true && result.execution_mode === "DEDICATED_WORKER";
      setSuccess(wasQueued
        ? `Run ${result.id.slice(0, 8)} was queued for dedicated worker processing. Persisted status: ${persistedStatus}.`
        : `Run ${result.id.slice(0, 8)} has persisted status ${persistedStatus}.`);
      try {
        await onPage(runOffset);
      } catch (refreshError) {
        setError(`The queue request was accepted, but the run history could not be refreshed: ${errorText(refreshError)}`);
      }
    } catch (err) {
      setError(errorText(err));
      // Refresh the persisted register after a rejected or ambiguous request; never infer provider execution from the API response.
      try { await onPage(runOffset); } catch { /* retain the operation error */ }
    } finally {
      setBusyRun("");
    }
  };

  const refreshCurrentPage = async () => {
    setError("");
    try { await refresh(); } catch (err) { setError(errorText(err)); }
  };

  return (
    <div className="space-y-5">
      {error ? <ErrorNotice message={error} onDismiss={() => setError("")} /> : null}
      {success ? <SuccessMessage>{success}</SuccessMessage> : null}

      <div className="grid gap-3 sm:grid-cols-3">
        <MetricCard label="Registered datasets" value={datasets.length} note="Visible provider collection definitions" tone="indigo" />
        <MetricCard label="Enabled series" value={series.length} note="Available canonical series" tone="blue" />
        <MetricCard label="Workspace runs" value={runTotal} note="All visible acquisition records" tone="emerald" />
      </div>

      <Panel
        title="Create acquisition run"
        description="Configure a workspace-scoped provider collection. Runs are persisted as pending requests; the dedicated worker claims queued runs and performs provider collection outside the API request."
      >
        {availableDatasets.length ? <form onSubmit={createRun} className="space-y-5">
          <div className="grid gap-4 lg:grid-cols-[minmax(260px,1fr)_minmax(0,1.6fr)]">
            <SelectField
              label="Enabled provider dataset"
              value={selectedDataset?.dataset_code ?? ""}
              onChange={(value) => { setDatasetCode(value); setSelectedSeries([]); setStartDate(""); setEndDate(""); }}
              options={availableDatasets.map((row) => ({ value: row.dataset_code, label: `${row.dataset_name} · ${formatUiLabel(row.dataset_code)}` }))}
            />
            <div className="min-w-0">
              <div className="mb-2 text-[11px] font-bold uppercase tracking-[0.13em] text-slate-600">Collection mode</div>
              <div className="grid gap-2 sm:grid-cols-3">
                {([
                  { code: "LATEST_COLLECTION", label: "Latest collection", detail: "Provider default" },
                  { code: "HISTORICAL_BACKFILL", label: "Historical backfill", detail: "Explicit date range" },
                  { code: "CLAIM_PERIOD_SUPPORT", label: "Claim-period support", detail: "Recommended lookback" },
                ] as const).map((mode) => {
                  const active = acquisitionMode === mode.code;
                  return (
                    <button
                      key={mode.code}
                      type="button"
                      aria-pressed={active}
                      onClick={() => {
                        setAcquisitionMode(mode.code);
                        setStartDate("");
                        setEndDate("");
                      }}
                      className={`min-w-0 rounded-lg border px-3 py-2.5 text-left transition ${active ? "border-slate-900 bg-slate-900 text-white shadow-sm" : "border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-50"}`}
                    >
                      <span className="block text-xs font-semibold">{mode.label}</span>
                      <span className={`mt-0.5 block text-[11px] ${active ? "text-slate-300" : "text-slate-600"}`}>{mode.detail}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>

          <section className="rounded-xl border border-slate-200 bg-gradient-to-br from-slate-50 to-white p-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="flex min-w-0 items-start gap-2.5">
                <span className="mt-0.5 rounded-lg border border-slate-200 bg-white p-2 text-slate-700"><Database className="h-4 w-4" /></span>
                <div className="min-w-0">
                  <div className="text-[11px] font-bold uppercase tracking-[0.13em] text-slate-600">Dataset collection intelligence</div>
                  <h3 className="mt-1 text-sm font-semibold text-slate-900">{intelligence?.provider.source_name ?? selectedDataset?.dataset_name ?? "Provider guidance"}</h3>
                  <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-600">{intelligence?.dataset_guidance.collection_summary ?? "Loading the registered provider and series guidance…"}</p>
                </div>
              </div>
              {intelligenceLoading ? <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-600">Refreshing guidance…</span> : null}
            </div>
            {intelligenceError ? <div className="mt-3"><ErrorNotice message={`Acquisition guidance could not be loaded: ${intelligenceError}`} onDismiss={() => setIntelligenceError("")} /></div> : null}
            <div className="mt-4 grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
              <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5">
                <div className="text-[11px] font-bold uppercase tracking-wide text-slate-600">Reference frequency</div>
                <div className="mt-1 text-xs font-semibold text-slate-900">{intelligence?.frequency_scope.length ? intelligence.frequency_scope.map((value) => formatUiLabel(value)).join(" · ") : "Not registered"}</div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5">
                <div className="text-[11px] font-bold uppercase tracking-wide text-slate-600">Temporal evidence</div>
                <div className="mt-1 text-xs font-semibold text-slate-900">{intelligence?.series.length ? `${intelligence.series.filter((row) => row.temporal_capability === "SOURCE_VINTAGE").length} vintage · ${intelligence.series.filter((row) => row.temporal_capability === "SOURCE_RELEASE_TIMESTAMP_CONDITIONAL").length} conditional` : "Series-level review"}</div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5">
                <div className="text-[11px] font-bold uppercase tracking-wide text-slate-600">Provider licensing</div>
                <div className="mt-1 text-xs font-semibold text-slate-900">{formatUiLabel(intelligence?.provider.licensing_status ?? "Loading")}</div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5">
                <div className="text-[11px] font-bold uppercase tracking-wide text-slate-600">Existing coverage</div>
                <div className="mt-1 text-xs font-semibold text-slate-900">{intelligence ? `${intelligence.stored_data_inventory.series_with_current_observations}/${intelligence.selected_series_count} series` : "Checking TTL records…"}</div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5">
                <div className="text-[11px] font-bold uppercase tracking-wide text-slate-600">Connector readiness</div>
                <div className="mt-1 text-xs font-semibold text-slate-900">{intelligence ? formatUiLabel(intelligence.provider.readiness_status) : "Checking configuration…"}</div>
              </div>
            </div>
            <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[11px] leading-5 text-slate-600">
              <span><strong className="text-slate-700">Authority:</strong> {formatUiLabel(intelligence?.provider.authority_class ?? "Not registered")}</span>
              <span><strong className="text-slate-700">Authentication:</strong> {formatUiLabel(intelligence?.provider.authentication_type ?? "Not registered")}</span>
              <span><strong className="text-slate-700">Revision policy:</strong> {formatUiLabel(intelligence?.dataset.revision_policy ?? "Provider defined")}</span>
              {intelligence?.dataset.schedule_interval_minutes ? <span><strong className="text-slate-700">Registered refresh:</strong> {intelligence.dataset.schedule_interval_minutes} minutes</span> : null}
            </div>
            <div className="mt-2 flex flex-wrap gap-4">
              {intelligence?.provider.documentation_url ? <a href={intelligence.provider.documentation_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[11px] font-semibold text-blue-700 hover:text-blue-900">Provider documentation <span aria-hidden="true">↗</span></a> : null}
              {intelligence?.provider.terms_url ? <a href={intelligence.provider.terms_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[11px] font-semibold text-blue-700 hover:text-blue-900">Provider terms <span aria-hidden="true">↗</span></a> : null}
            </div>
            <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11px] leading-5 text-slate-600">
              <span><strong className="text-slate-700">Last successful collection:</strong> {intelligence?.provider.last_success_at ? formatTimestamp(intelligence.provider.last_success_at) : "None recorded"}</span>
              <span><strong className="text-slate-700">Last failed collection:</strong> {intelligence?.provider.last_failure_at ? formatTimestamp(intelligence.provider.last_failure_at) : "None recorded"}</span>
              {intelligence?.provider.last_error_code ? <span><strong className="text-slate-700">Last connector diagnostic:</strong> {humanizeAcquisitionDiagnostic(intelligence.provider.last_error_code)}</span> : null}
            </div>
            <div className="mt-3 grid gap-2 border-t border-slate-200 pt-3 text-[11px] leading-5 text-slate-600 md:grid-cols-2">
              <p><strong className="text-slate-800">Collection method:</strong> {intelligence?.dataset_guidance.collection_method ?? "Provider connector guidance is loading."}</p>
              <p><strong className="text-slate-800">Period handling:</strong> {intelligence?.dataset_guidance.period_selection ?? "Series-specific."}</p>
              <p><strong className="text-slate-800">Availability assessment:</strong> {intelligence?.provider_availability_assessment.message ?? "Stored TTL inventory only; provider availability has not been probed."}</p>
              <p><strong className="text-slate-800">Endpoint limitations:</strong> {intelligence?.dataset_guidance.endpoint_limitations ?? "Provider-specific limits are not yet registered."}</p>
              <p><strong className="text-slate-800">Guidance basis:</strong> {formatUiLabel(intelligence?.dataset_guidance.metadata_basis ?? "Loading")}</p>
            </div>
          </section>

          {acquisitionMode === "LATEST_COLLECTION" ? (
            <div className="rounded-xl border border-blue-200 bg-blue-50/60 px-4 py-3">
              <div className="flex items-start gap-2.5"><Info className="mt-0.5 h-4 w-4 shrink-0 text-blue-700" /><div><div className="text-xs font-semibold text-blue-950">Provider default / latest collection</div><p className="mt-1 text-xs leading-5 text-blue-900">No date bounds will be submitted. The connector applies its configured default or latest-available behavior. The returned reference period is confirmed in run history after execution.</p></div></div>
            </div>
          ) : null}

          {acquisitionMode === "HISTORICAL_BACKFILL" ? (
            <div className="grid gap-4 rounded-xl border border-slate-200 bg-white p-3.5 sm:grid-cols-2">
              <TextField label="Acquisition start date" type="date" value={startDate} onChange={setStartDate} max={today} />
              <TextField label="Acquisition end date" type="date" value={endDate} onChange={setEndDate} min={startDate || undefined} max={today} />
              <p className="sm:col-span-2 text-[11px] leading-5 text-slate-600">Dates refer to observation periods requested from the provider. They are not publication dates or source vintages. The backend remains authoritative for supported ranges and date validation.</p>
              {intelligence?.recommended_window ? (
                <div className="sm:col-span-2 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-blue-200 bg-blue-50/50 px-3.5 py-3">
                  <div className="min-w-0">
                    <div className="text-[11px] font-bold uppercase tracking-wide text-blue-900">Suggested historical backfill</div>
                    <div className="mt-1 text-xs font-semibold tabular-nums text-slate-900">From {formatAcquisitionDate(intelligence.recommended_window.recommended_start_date, formatDateOnly)} to {formatAcquisitionDate(intelligence.recommended_window.recommended_end_date, formatDateOnly)}</div>
                    <p className="mt-1 text-[11px] leading-4 text-slate-600">{intelligence.recommended_window.explanation}</p>
                  </div>
                  <ActionButton variant="light" type="button" onClick={() => { setStartDate(intelligence.recommended_window!.recommended_start_date); setEndDate(intelligence.recommended_window!.recommended_end_date); }}>Apply suggested window</ActionButton>
                </div>
              ) : null}
            </div>
          ) : null}

          {acquisitionMode === "CLAIM_PERIOD_SUPPORT" ? (
            <div className="space-y-3 rounded-xl border border-indigo-200 bg-indigo-50/30 p-3.5">
              <div>
                <div className="text-[11px] font-bold uppercase tracking-[0.13em] text-indigo-800">Fixed claim scope</div>
                <p className="mt-1 text-xs leading-5 text-slate-600">Enter the claim's authoritative period. TTL calculates a series-aware acquisition lookback without changing that claim scope.</p>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <TextField label="Claim-period start" type="date" value={claimPeriodStart} max={today} onChange={(value) => { setClaimPeriodStart(value); setStartDate(""); setEndDate(""); }} />
                <TextField label="Claim-period end" type="date" value={claimPeriodEnd} min={claimPeriodStart || undefined} max={today} onChange={(value) => { setClaimPeriodEnd(value); setStartDate(""); setEndDate(""); }} />
              </div>
              {intelligence?.recommended_window ? (
                <div className="rounded-lg border border-indigo-200 bg-white p-3.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div><div className="text-[11px] font-bold uppercase tracking-wide text-indigo-800">Recommended acquisition window</div><div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">From {formatAcquisitionDate(intelligence.recommended_window.recommended_start_date, formatDateOnly)} to {formatAcquisitionDate(intelligence.recommended_window.recommended_end_date, formatDateOnly)}</div></div>
                    <ActionButton variant="light" type="button" onClick={() => { setStartDate(intelligence.recommended_window!.recommended_start_date); setEndDate(intelligence.recommended_window!.recommended_end_date); }}>Apply recommended window</ActionButton>
                  </div>
                  <p className="mt-2 text-[11px] leading-5 text-slate-600">{intelligence.recommended_window.explanation}</p>
                  <p className="mt-1 text-[11px] font-medium text-indigo-800">{selectedSeries.length ? "Longest selected-series lookback" : "Longest enabled-series lookback"}: {intelligence.recommended_window.lookback_days} days · {intelligence.recommended_window.lookback_basis} · {intelligence.recommended_window.frequency_scope.map((value) => formatUiLabel(value)).join(" / ")}</p>
                </div>
              ) : (
                <div className="rounded-lg border border-dashed border-indigo-200 bg-white/80 px-3 py-3 text-xs text-slate-600">Enter both claim-period dates to calculate the acquisition recommendation.</div>
              )}
              {intelligence?.recommended_window ? (
                <div className="grid gap-4 rounded-lg border border-slate-200 bg-white p-3 sm:grid-cols-2">
                  <TextField label="Acquisition start date" type="date" value={startDate} onChange={setStartDate} max={today} />
                  <TextField label="Acquisition end date" type="date" value={endDate} onChange={setEndDate} min={startDate || undefined} max={today} />
                  <p className="sm:col-span-2 text-[11px] text-slate-600">Apply the recommendation to prefill these dates, or adjust them. These acquisition dates do not replace the claim-period dates above.</p>
                </div>
              ) : null}
            </div>
          ) : null}

          {intelligence ? (
            <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
              <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5"><div className="text-[11px] font-bold uppercase tracking-wide text-slate-600">Stored observations</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-900">{intelligence.stored_data_inventory.current_observation_rows.toLocaleString()}</div><div className="text-[11px] text-slate-600">Current canonical rows</div></div>
              <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5"><div className="text-[11px] font-bold uppercase tracking-wide text-slate-600">Rows in inventory window</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-900">{intelligence.stored_data_inventory.collection_window_observation_rows.toLocaleString()}</div><div className="text-[11px] text-slate-600">By observation-period date</div></div>
              <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5"><div className="text-[11px] font-bold uppercase tracking-wide text-slate-600">Source-timed rows</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-900">{intelligence.stored_data_inventory.source_timed_observation_rows.toLocaleString()}</div><div className="text-[11px] text-slate-600">Observation or linked release timing</div></div>
              <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5"><div className="text-[11px] font-bold uppercase tracking-wide text-slate-600">Linked release evidence</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-900">{(intelligence.stored_data_inventory.linked_release_published_at_rows + intelligence.stored_data_inventory.linked_release_vintage_rows).toLocaleString()}</div><div className="text-[11px] text-slate-600">Publication timestamps + vintages; may overlap</div></div>
            </div>
          ) : null}

          {intelligence?.preflight.can_create_run ? (
            <div className="flex items-start gap-2.5 rounded-xl border border-emerald-200 bg-emerald-50/60 px-3.5 py-3 text-[11px] leading-5 text-emerald-950">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" />
              <div><strong>Pre-execution checks passed.</strong> Registered source, connector, licensing and form requirements currently pass. This does not confirm live provider availability or guarantee returned observations.</div>
            </div>
          ) : null}
          {intelligence?.preflight.warnings.length ? (
            <details className="rounded-xl border border-amber-200 bg-amber-50/60 px-3.5 py-3" open={intelligence.preflight.warnings.some((item) => item.severity === "WARNING")}>
              <summary className="flex cursor-pointer list-none items-center gap-2 text-xs font-semibold text-amber-950"><AlertTriangle className="h-4 w-4" />Pre-execution guidance · {intelligence.preflight.warnings.length} item{intelligence.preflight.warnings.length === 1 ? "" : "s"}</summary>
              <div className="mt-2 max-h-64 space-y-2 overflow-y-auto pr-1">{intelligence.preflight.warnings.map((item, index) => <div key={`${item.code}-${index}`} className="text-[11px] leading-5 text-amber-950"><strong>{formatUiLabel(item.code)}:</strong> {item.message}</div>)}</div>
            </details>
          ) : null}
          {intelligence?.preflight.blocking_issues.length ? (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-3 text-xs leading-5 text-rose-900"><strong>Resolve before creating the run.</strong>{intelligence.preflight.blocking_issues.map((item) => <p key={item.code} className="mt-1">{item.message}</p>)}</div>
          ) : null}

          <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-3.5">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
              <div>
                <div className="text-[11px] font-bold uppercase tracking-[0.13em] text-slate-600">Requested series</div>
                <p className="mt-1 text-xs text-slate-600">Select the exact provider series to include in this collection run.</p>
              </div>
              <div className="flex items-center gap-3">
                <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-semibold tabular-nums text-slate-600">{selectedSeries.length} selected</span>
                <button type="button" disabled={!availableSeries.length} onClick={() => setSelectedSeries(availableSeries.map((row) => row.id))} className="text-xs font-semibold text-blue-700 hover:text-blue-900 disabled:cursor-not-allowed disabled:opacity-40">Select all</button>
                <button type="button" disabled={!selectedSeries.length} onClick={() => setSelectedSeries([])} className="text-xs font-semibold text-slate-600 hover:text-slate-800 disabled:cursor-not-allowed disabled:opacity-40">Clear</button>
              </div>
            </div>
            {availableSeries.length ? (
              <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                {availableSeries.map((row) => {
                  const checked = selectedSeries.includes(row.id);
                  return (
                    <label key={row.id} className={`flex min-w-0 cursor-pointer items-start gap-3 rounded-xl border bg-white px-3.5 py-3 transition ${checked ? "border-blue-300 ring-1 ring-blue-100" : "border-slate-200 hover:border-slate-300"}`}>
                      <input type="checkbox" checked={checked} onChange={(event: { target: { checked: boolean } }) => setSelectedSeries((current) => event.target.checked ? [...current, row.id] : current.filter((id) => id !== row.id))} className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-300 text-blue-700 focus:ring-blue-200" />
                      <span className="min-w-0">
                        <span className="block text-xs font-semibold leading-5 text-slate-900">{row.series_name}</span>
                        <span className="mt-0.5 block text-[11px] leading-4 text-slate-600">{formatSeriesIdentifier(row.series_code)} · {seriesGuidanceByCode.get(row.series_code)?.frequency_label ?? (row.frequency ? formatUiLabel(row.frequency) : "Frequency not registered")}</span>
                        {seriesGuidanceByCode.get(row.series_code) ? <span className="mt-1 block text-[11px] leading-4 text-slate-600">{seriesGuidanceByCode.get(row.series_code)?.native_unit ?? "Unit not registered"} · {seriesGuidanceByCode.get(row.series_code)?.lookback_label ?? "Lookback not registered"} · {seriesGuidanceByCode.get(row.series_code)?.temporal_capability_label ?? "Timing not assessed"}</span> : null}
                      </span>
                    </label>
                  );
                })}
              </div>
            ) : <EmptyState title="No enabled series for this dataset" description="The selected dataset has no eligible series definitions. Review the provider dataset and canonical series catalog." />}
          </div>

          {intelligence?.series.length ? (
            <details className="rounded-xl border border-slate-200 bg-white">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-3 text-xs font-semibold text-slate-800"><span>Series metadata and stored coverage</span><span className="text-[11px] font-medium text-slate-600">{intelligence.series.length} {intelligence.guidance_scope === "ALL_ENABLED_SERIES" ? "enabled" : "selected"} series · expand for details</span></summary>
              <div className="grid gap-2 border-t border-slate-100 bg-slate-50/60 p-3 md:grid-cols-2">
                {intelligence.series.map((item) => (
                  <article key={item.series_code} className="min-w-0 rounded-lg border border-slate-200 bg-white p-3">
                    <div className="flex flex-wrap items-start justify-between gap-2"><div className="min-w-0"><div className="break-words text-xs font-semibold text-slate-900">{item.series_name}</div><div title={`Canonical series code: ${item.series_code} · Provider series key: ${item.source_series_key}`} className="mt-1 break-words font-mono text-[11px] font-medium text-slate-700">{formatSeriesIdentifier(item.series_code)} · {String(item.source_series_key ?? "Provider key not reported").replace(/_/g, " ")}</div></div><span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-semibold text-slate-600">{item.frequency_label}</span></div>
                    <div className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-[11px] leading-4 text-slate-600"><span>Unit: <strong className="text-slate-800">{item.native_unit ?? "Not registered"}</strong></span><span>Seasonal adjustment: <strong className="text-slate-800">{formatUiLabel(item.seasonal_adjustment)}</strong></span><span>Stored rows: <strong className="tabular-nums text-slate-800">{item.availability.current_observation_count}</strong></span><span>Rows in window: <strong className="tabular-nums text-slate-800">{item.availability.collection_window_count}</strong></span><span>Linked release dates: <strong className="tabular-nums text-slate-800">{item.availability.linked_release_published_at_count + item.availability.linked_release_vintage_count}</strong></span></div>
                    <div className="mt-2 rounded-md bg-slate-50 px-2.5 py-2 text-[11px] leading-4 text-slate-600"><strong className="text-slate-800">Temporal evidence:</strong> {item.temporal_capability_label}. {item.vintage_support}</div>
                    <p className="mt-1.5 text-[11px] leading-4 text-slate-600">{item.reference_period_definition} {item.lookback_label}. {item.collection_guidance}</p>
                    <p className="mt-1 text-[11px] leading-4 text-slate-600"><strong className="text-slate-700">Release schedule:</strong> {item.release_schedule}</p>
                    <p className="mt-1 text-[11px] leading-4 text-slate-600">Metadata basis: {formatUiLabel(item.metadata_basis)} · Coverage: {formatUiLabel(item.availability.coverage_status)}</p>
                    {item.availability.first_observation_period || item.availability.latest_observation_period ? <p className="mt-1 text-[11px] tabular-nums text-slate-600">Stored reference span: {item.availability.first_observation_period ?? "—"} to {item.availability.latest_observation_period ?? "—"}</p> : <p className="mt-1 text-[11px] text-slate-600">No current canonical observations stored.</p>}
                  </article>
                ))}
              </div>
              <p className="border-t border-slate-100 px-4 py-2.5 text-[11px] leading-4 text-slate-600">Coverage is an inventory of current records already stored in TTL. It does not query providers live and does not establish source publication timing or Claim Context eligibility.</p>
            </details>
          ) : null}

          <div className="flex flex-col gap-3 border-t border-slate-100 pt-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="max-w-3xl text-xs leading-5 text-slate-600">
              <p>{acquisitionMode === "LATEST_COLLECTION" ? "No date bounds will be sent; the provider connector determines its default/latest collection window." : "The acquisition window applies to observation-period dates. Publication/vintage dates are separate and are assessed from returned source evidence."} Historical requests cannot include future dates.</p>
              <p className="mt-1">Pre-execution guidance inventories records already stored in TTL; it is not a live provider availability check. Backend dataset membership, provider readiness, licensing and date validation remain authoritative.</p>
            </div>
            <ActionButton type="submit" disabled={creating || intelligenceLoading || !intelligence || Boolean(intelligenceError) || !intelligence.preflight.can_create_run || !selectedDataset || !selectedSeries.length || (acquisitionMode === "HISTORICAL_BACKFILL" && (!startDate || !endDate)) || (acquisitionMode === "CLAIM_PERIOD_SUPPORT" && (!claimPeriodStart || !claimPeriodEnd || !startDate || !endDate))}>
              <CalendarClock className="h-3.5 w-3.5" />{creating ? "Creating run…" : "Create acquisition run"}
            </ActionButton>
          </div>
        </form> : <EmptyState title="No enabled datasets" description="The dataset registry has no enabled provider datasets available for acquisition. Review source and dataset configuration before creating a run." />}
      </Panel>

      <InfoNotice>Execute and retry actions submit durable queue requests. The API does not perform provider writes; a dedicated worker claims pending runs. The persisted run status is the operational record of progress.</InfoNotice>

      <Panel
        title="Acquisition run history"
        description="Review durable collection requests, worker execution outcomes and provider diagnostics. Pending runs can be submitted to the dedicated worker; failed runs can be queued for retry within their configured attempt ceiling."
        action={<ActionButton variant="light" disabled={runPaging} onClick={() => void refreshCurrentPage()}><RefreshCw className={`h-3.5 w-3.5 ${runPaging ? "animate-spin" : ""}`} />Refresh</ActionButton>}
      >
        {runs.length ? (
          <>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
              <span>Showing <strong className="tabular-nums text-slate-900">{firstVisibleRun}–{lastVisibleRun}</strong> of <strong className="tabular-nums text-slate-900">{runTotal}</strong> runs</span>
              <span>Newest requests first · 50 records per page</span>
            </div>
            {/* Desktop register: fixed-width proportions and wrapped content eliminate horizontal scrolling. */}
            <div className="hidden overflow-hidden rounded-xl border border-slate-200 xl:block">
              <div className="max-h-[680px] overflow-y-auto overflow-x-hidden">
                <table className="w-full table-fixed border-separate border-spacing-0 text-left text-xs" style={{ tableLayout: "fixed" }}>
                  <colgroup>
                    <col style={{ width: "15%" }} />
                    <col style={{ width: "28%" }} />
                    <col style={{ width: "15%" }} />
                    <col style={{ width: "22%" }} />
                    <col style={{ width: "20%" }} />
                  </colgroup>
                  <thead className="sticky top-0 z-10 bg-slate-50 shadow-[0_1px_0_0_rgb(226,232,240)]">
                    <tr className="text-[11px] font-bold uppercase tracking-[0.12em] text-slate-600">
                      <th className="px-3 py-3">Run</th>
                      <th className="px-3 py-3">Provider collection</th>
                      <th className="px-3 py-3">Reference window</th>
                      <th className="px-3 py-3">Execution</th>
                      <th className="px-3 py-3">Record movement</th>
                    </tr>
                  </thead>
                  <tbody>
                    {runs.map((run) => {
                      const dataset = datasets.find((row) => row.id === run.dataset_id);
                      const source = dataset ? sources.find((row) => row.id === dataset.source_id) : undefined;
                      const requestedSeries = run.requested_series_codes.map((code) => series.find((row) => row.series_code === code)?.series_name ?? formatSeriesIdentifier(code));
                      const futureWindow = hasFutureAcquisitionWindow(run, today);
                      const maxAttempts = run.max_attempts ?? 5;
                      const attemptLimitReached = run.status === "FAILED" && run.attempt_count >= maxAttempts;
                      const hasDiagnostic = Boolean(run.error_code || run.error_message);
                      const providerNotes = acquisitionProviderNotes(run);
                      const completedOrStarted = run.completed_at ?? run.started_at;
                      return (
                        <Fragment key={run.id}>
                          <tr className="align-top transition hover:bg-slate-50/70">
                            <td className="min-w-0 border-b-2 border-slate-200 px-3 py-4">
                              <div title={`Full run ID: ${run.id}`} className="break-words font-mono text-[11px] font-semibold text-slate-800">Run {run.id.slice(0, 8)}</div>
                              <div className="mt-1.5 break-words text-[11px] leading-4 text-slate-600">Created {formatTimestamp(run.created_at)}</div>
                            </td>
                            <td className="min-w-0 border-b-2 border-slate-200 px-3 py-4">
                              <div className="break-words text-xs font-semibold leading-4 text-slate-900">{dataset?.dataset_name ?? "Dataset not available"}</div>
                              <div className="mt-1 break-words text-[11px] leading-4 text-slate-600">{source?.source_name ?? "Provider not available"} · {dataset ? formatUiLabel(dataset.dataset_code) : "Dataset identity unavailable"}</div>
                              <div className="mt-2 flex min-w-0 flex-wrap gap-1">
                                {requestedSeries.slice(0, 2).map((name, index) => <span key={`${run.id}-series-${index}`} className="max-w-full break-words rounded-md bg-slate-100 px-2 py-1 text-[11px] leading-4 font-medium text-slate-600" title={name}>{name}</span>)}
                                {requestedSeries.length > 2 ? <span className="rounded-md bg-slate-100 px-2 py-1 text-[11px] font-semibold text-slate-600" title={requestedSeries.slice(2).join(", ")}>+{requestedSeries.length - 2} more</span> : null}
                              </div>
                            </td>
                            <td className="min-w-0 border-b-2 border-slate-200 px-3 py-4">
                              <div className="whitespace-pre-line break-words text-xs font-medium leading-5 tabular-nums text-slate-800">{formatAcquisitionWindow(run.requested_start_date, run.requested_end_date, formatDateOnly)}</div>
                              {futureWindow ? <div className="mt-1.5 break-words text-[11px] font-semibold leading-4 text-amber-700">Future window · execution blocked</div> : null}
                            </td>
                            <td className="min-w-0 border-b-2 border-slate-200 px-3 py-4">
                              <div className="flex min-w-0 flex-wrap items-center gap-2">
                                <StatusPill value={run.status} />
                                <span className="text-[11px] font-medium tabular-nums text-slate-600">Attempts {run.attempt_count}/{maxAttempts}</span>
                              </div>
                              <div className="mt-2 break-words text-[11px] leading-4 text-slate-600">{completedOrStarted ? (run.completed_at ? "Completed" : "Started") : "Not executed"}</div>
                              {completedOrStarted ? <div className="break-words text-[11px] font-medium leading-4 text-slate-700">{formatTimestamp(completedOrStarted)}</div> : null}
                              <div className="mt-2 flex min-w-0 flex-wrap items-center gap-2">
                                {run.status === "PENDING" && !futureWindow ? <ActionButton disabled={busyRun === run.id || runPaging} onClick={() => void actOnRun(run, "execute")}><Play className="h-3 w-3" />{busyRun === run.id ? "Queueing…" : "Queue execution"}</ActionButton> : null}
                                {run.status === "FAILED" && !futureWindow && !attemptLimitReached ? <ActionButton variant="light" disabled={busyRun === run.id || runPaging} onClick={() => void actOnRun(run, "retry")}><RotateCcw className="h-3 w-3" />{busyRun === run.id ? "Queueing retry…" : "Queue retry"}</ActionButton> : null}
                                {attemptLimitReached ? <span className="break-words text-[11px] font-medium leading-4 text-rose-700">Attempt limit reached</span> : null}
                                {futureWindow ? <span className="break-words text-[11px] leading-4 text-amber-700">Review date range</span> : null}
                                {run.status === "SUCCEEDED" ? <span className="break-words text-[11px] leading-4 text-slate-600">No action required</span> : null}
                                {run.status === "PENDING" ? <span className="break-words text-[11px] leading-4 text-slate-600">Awaiting dedicated worker</span> : null}
                                {run.status === "RUNNING" ? <span className="break-words text-[11px] leading-4 text-blue-700">Worker execution in progress</span> : null}
                              </div>
                            </td>
                            <td className="min-w-0 border-b-2 border-slate-200 px-3 py-4">
                              <div className="grid grid-cols-2 gap-1.5">
                                {[
                                  ["Received", run.records_received],
                                  ["Inserted", run.records_inserted],
                                  ["Revised", run.records_revised],
                                  ["Unchanged", run.records_unchanged],
                                ].map(([label, value]) => (
                                  <div key={`${run.id}-${label}`} className="flex min-w-0 items-center justify-between gap-1.5 rounded-md bg-slate-50 px-2 py-1.5">
                                    <span className="break-words text-[11px] leading-3 text-slate-600">{label}</span>
                                    <span className="shrink-0 text-xs font-semibold tabular-nums text-slate-800">{value}</span>
                                  </div>
                                ))}
                              </div>
                            </td>
                          </tr>
                          {hasDiagnostic ? (
                            <tr className="border-b-2 border-rose-200 bg-rose-50/60">
                              <td colSpan={5} className="border-b border-rose-100 px-3 py-2.5">
                                <details>
                                  <summary className="cursor-pointer break-words text-[11px] font-semibold text-rose-800">Failure diagnostic · {formatUiLabel(run.error_code ?? "Provider detail")}</summary>
                                  <p className="mt-1.5 whitespace-normal break-words text-[11px] leading-5 text-rose-900">{humanizeAcquisitionDiagnostic(run.error_message) || "No additional provider message was supplied."}</p>
                                </details>
                              </td>
                            </tr>
                          ) : null}
                          {providerNotes.length ? (
                            <tr className="border-b-2 border-amber-200 bg-amber-50/70">
                              <td colSpan={5} className="border-b border-amber-100 px-3 py-2.5">
                                <details>
                                  <summary className="cursor-pointer break-words text-[11px] font-semibold text-amber-900">Provider availability note · {providerNotes.length} item{providerNotes.length === 1 ? "" : "s"}</summary>
                                  {providerNotes.map((note, index) => <p key={`${run.id}-provider-note-${index}`} className="mt-1.5 whitespace-normal break-words text-[11px] leading-5 text-amber-950">{note.message}</p>)}
                                </details>
                              </td>
                            </tr>
                          ) : null}
                        </Fragment>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Compact stacked register on tablet/mobile: content remains readable without horizontal scrolling. */}
            <div className="grid gap-3 xl:hidden">
              {runs.map((run) => {
                const dataset = datasets.find((row) => row.id === run.dataset_id);
                const source = dataset ? sources.find((row) => row.id === dataset.source_id) : undefined;
                const requestedSeries = run.requested_series_codes.map((code) => series.find((row) => row.series_code === code)?.series_name ?? formatSeriesIdentifier(code));
                const futureWindow = hasFutureAcquisitionWindow(run, today);
                const maxAttempts = run.max_attempts ?? 5;
                const attemptLimitReached = run.status === "FAILED" && run.attempt_count >= maxAttempts;
                const hasDiagnostic = Boolean(run.error_code || run.error_message);
                const providerNotes = acquisitionProviderNotes(run);
                const completedOrStarted = run.completed_at ?? run.started_at;
                return (
                  <article key={run.id} className="min-w-0 rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm sm:p-4">
                    <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div title={`Full run ID: ${run.id}`} className="break-words font-mono text-[11px] font-semibold text-slate-800">Run {run.id.slice(0, 8)}</div>
                        <div className="mt-1 break-words text-[11px] leading-4 text-slate-600">Created {formatTimestamp(run.created_at)}</div>
                      </div>
                      <StatusPill value={run.status} />
                    </div>
                    <div className="mt-3 border-t border-slate-100 pt-3">
                      <div className="break-words text-xs font-semibold leading-5 text-slate-900">{dataset?.dataset_name ?? "Dataset not available"}</div>
                      <div className="mt-0.5 break-words text-[11px] leading-4 text-slate-600">{source?.source_name ?? "Provider not available"} · {dataset ? formatUiLabel(dataset.dataset_code) : "Dataset identity unavailable"}</div>
                      <div className="mt-2 flex flex-wrap gap-1">
                        {requestedSeries.slice(0, 3).map((name, index) => <span key={`${run.id}-mobile-series-${index}`} className="max-w-full break-words rounded-md bg-slate-100 px-2 py-1 text-[11px] leading-4 text-slate-600">{name}</span>)}
                        {requestedSeries.length > 3 ? <span className="rounded-md bg-slate-100 px-2 py-1 text-[11px] text-slate-600">+{requestedSeries.length - 3} more</span> : null}
                      </div>
                    </div>
                    <div className="mt-3 grid grid-cols-2 gap-3 border-t border-slate-100 pt-3 sm:grid-cols-4">
                      <div className="min-w-0"><div className="text-[11px] font-bold uppercase tracking-wide text-slate-600">Reference window</div><div className="mt-1 whitespace-pre-line break-words text-[11px] leading-4 text-slate-700">{formatAcquisitionWindow(run.requested_start_date, run.requested_end_date, formatDateOnly)}</div></div>
                      <div className="min-w-0"><div className="text-[11px] font-bold uppercase tracking-wide text-slate-600">Attempts</div><div className="mt-1 text-xs font-semibold tabular-nums text-slate-800">{run.attempt_count} / {maxAttempts}</div></div>
                      <div className="min-w-0"><div className="text-[11px] font-bold uppercase tracking-wide text-slate-600">Record movement</div><div className="mt-1 text-[11px] leading-4 text-slate-700">{run.records_received} received · {run.records_inserted} inserted<br />{run.records_revised} revised · {run.records_unchanged} unchanged</div></div>
                      <div className="min-w-0"><div className="text-[11px] font-bold uppercase tracking-wide text-slate-600">Run timing</div><div className="mt-1 break-words text-[11px] leading-4 text-slate-700">{completedOrStarted ? `${run.completed_at ? "Completed" : "Started"}: ${formatTimestamp(completedOrStarted)}` : "Not executed"}</div></div>
                    </div>
                    {(futureWindow || attemptLimitReached || run.status === "PENDING" || run.status === "FAILED" || run.status === "SUCCEEDED" || run.status === "RUNNING") ? (
                      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
                        {run.status === "PENDING" && !futureWindow ? <ActionButton disabled={busyRun === run.id || runPaging} onClick={() => void actOnRun(run, "execute")}><Play className="h-3 w-3" />{busyRun === run.id ? "Queueing…" : "Queue execution"}</ActionButton> : null}
                        {run.status === "FAILED" && !futureWindow && !attemptLimitReached ? <ActionButton variant="light" disabled={busyRun === run.id || runPaging} onClick={() => void actOnRun(run, "retry")}><RotateCcw className="h-3 w-3" />{busyRun === run.id ? "Queueing retry…" : "Queue retry"}</ActionButton> : null}
                        {attemptLimitReached ? <span className="text-[11px] font-medium text-rose-700">Attempt limit reached</span> : null}
                        {futureWindow ? <span className="text-[11px] font-medium text-amber-700">Review date range</span> : null}
                        {run.status === "SUCCEEDED" ? <span className="text-[11px] text-slate-600">No action required</span> : null}
                        {run.status === "PENDING" ? <span className="text-[11px] text-slate-600">Awaiting dedicated worker</span> : null}
                        {run.status === "RUNNING" ? <span className="text-[11px] text-blue-700">Worker execution in progress</span> : null}
                      </div>
                    ) : null}
                    {hasDiagnostic ? <details className="mt-3 rounded-lg border border-rose-100 bg-rose-50/60 px-3 py-2"><summary className="cursor-pointer break-words text-[11px] font-semibold text-rose-800">Failure diagnostic · {formatUiLabel(run.error_code ?? "Provider detail")}</summary><p className="mt-1.5 break-words text-[11px] leading-5 text-rose-900">{humanizeAcquisitionDiagnostic(run.error_message) || "No additional provider message was supplied."}</p></details> : null}
                    {providerNotes.length ? <details className="mt-3 rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2"><summary className="cursor-pointer break-words text-[11px] font-semibold text-amber-900">Provider availability note · {providerNotes.length} item{providerNotes.length === 1 ? "" : "s"}</summary>{providerNotes.map((note, index) => <p key={`${run.id}-provider-note-${index}`} className="mt-1.5 break-words text-[11px] leading-5 text-amber-950">{note.message}</p>)}</details> : null}
                  </article>
                );
              })}
            </div>

            <div className="mt-4 flex flex-col gap-3 border-t border-slate-100 pt-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="text-xs text-slate-600">
                Page <strong className="tabular-nums text-slate-900">{currentPage}</strong> of <strong className="tabular-nums text-slate-900">{pageCount}</strong>
                <span className="mx-2 text-slate-300">·</span>
                Sorted by newest creation time
              </div>
              <div className="flex items-center gap-2">
                <ActionButton variant="light" disabled={!runOffset || runPaging} onClick={() => void onPage(Math.max(0, runOffset - runLimit)).catch((err) => setError(errorText(err)))}><ChevronLeft className="h-3.5 w-3.5" />Previous</ActionButton>
                <ActionButton variant="light" disabled={runOffset + runs.length >= runTotal || runPaging} onClick={() => void onPage(runOffset + runLimit).catch((err) => setError(errorText(err)))}>Next<ChevronRight className="h-3.5 w-3.5" /></ActionButton>
              </div>
            </div>
          </>
        ) : (
          <EmptyState title="No acquisition runs recorded" description="No collection run has been recorded for this workspace. Registered providers and enabled series do not imply that acquisition has occurred." />
        )}
      </Panel>
    </div>
  );
}
function formatAnalyticsValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not computed";
  const raw = String(value);
  if (!/^-?\d+(\.\d+)?$/.test(raw)) return raw;
  return raw.includes(".") ? raw.replace(/0+$/, "").replace(/\.$/, "") : raw;
}

function AnalyticsView({ workspaceId, series, datasets, sources, dimensions, indicators, hiddenSeriesIds, refresh }: {
  workspaceId: number;
  series: MarketEnvironmentSeries[];
  datasets: MarketEnvironmentDataset[];
  sources: MarketEnvironmentSource[];
  dimensions: MarketEnvironmentDimension[];
  indicators: MarketEnvironmentIndicator[];
  hiddenSeriesIds: Set<string>;
  refresh: () => Promise<void>;
}) {
  const { formatTimestamp } = useMarketEnvironmentRegionalTime();
  const [selected, setSelected] = useState<string[]>([]);
  const [method, setMethod] = useState("LEVEL");
  const [methods, setMethods] = useState<MarketEnvironmentIndicatorMethod[]>([]);
  const [availability, setAvailability] = useState<MarketEnvironmentSeriesAvailability[]>([]);
  const [busy, setBusy] = useState(false);
  const [loadingMetadata, setLoadingMetadata] = useState(true);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [seriesSearch, setSeriesSearch] = useState("");
  const [providerFilter, setProviderFilter] = useState("");
  const [dimensionFilter, setDimensionFilter] = useState("");
  const [frequencyFilter, setFrequencyFilter] = useState("");

  const [calculationScope, setCalculationScope] = useState<"LATEST" | "SINGLE_PERIOD" | "DATE_RANGE" | "FULL_HISTORY">("LATEST");
  const [targetPeriod, setTargetPeriod] = useState("");
  const [calculationStartDate, setCalculationStartDate] = useState("");
  const [calculationEndDate, setCalculationEndDate] = useState("");

  const [batches, setBatches] = useState<MarketEnvironmentAnalyticsBatch[]>([]);
  const [batchTotal, setBatchTotal] = useState(0);
  const [batchOffset, setBatchOffset] = useState(0);
  const [batchLimit] = useState(10);
  const [batchLoading, setBatchLoading] = useState(false);
  const [selectedBatchId, setSelectedBatchId] = useState("");
  const [timelinePage, setTimelinePage] = useState<MarketEnvironmentAnalyticsTimelinePage | null>(null);
  const [timelineOffset, setTimelineOffset] = useState(0);
  const [timelineLimit] = useState(50);
  const [timelineLoading, setTimelineLoading] = useState(false);
  const [expandedTimelineResult, setExpandedTimelineResult] = useState<number | null>(null);

  const [persistedItems, setPersistedItems] = useState<MarketEnvironmentIndicator[]>(indicators);
  const [persistedTotal, setPersistedTotal] = useState(0);
  const [persistedOffset, setPersistedOffset] = useState(0);
  const [persistedLimit, setPersistedLimit] = useState(50);
  const [persistedSearch, setPersistedSearch] = useState("");
  const [persistedMethodFilter, setPersistedMethodFilter] = useState("");
  const [persistedProviderFilter, setPersistedProviderFilter] = useState("");
  const [persistedDimensionFilter, setPersistedDimensionFilter] = useState("");
  const [persistedFrequencyFilter, setPersistedFrequencyFilter] = useState("");
  const [persistedFrom, setPersistedFrom] = useState("");
  const [persistedTo, setPersistedTo] = useState("");
  const [persistedLoading, setPersistedLoading] = useState(false);
  const [expandedIndicatorId, setExpandedIndicatorId] = useState<number | null>(null);

  useEffect(() => {
    let active = true;
    setLoadingMetadata(true);
    Promise.all([
      marketEnvironmentApi.getIndicatorMethods(workspaceId),
      series.length ? marketEnvironmentApi.getAnalyticsAvailability(workspaceId, series.map((item) => item.id)) : Promise.resolve([]),
    ]).then(([methodRows, availabilityRows]) => {
      if (!active) return;
      setMethods(methodRows);
      setAvailability(availabilityRows);
      if (methodRows.length && !methodRows.some((item) => item.code === method)) setMethod(methodRows[0].code);
    }).catch((err) => {
      if (active) setError(errorText(err));
    }).finally(() => {
      if (active) setLoadingMetadata(false);
    });
    return () => { active = false; };
  }, [workspaceId, series]);

  const availabilityBySeries = useMemo(
    () => new Map(availability.map((item) => [item.series_id, item])),
    [availability],
  );
  const seriesContext = useMemo(() => series.map((item) => {
    const dataset = datasets.find((candidate) => candidate.id === item.dataset_id);
    const source = sources.find((candidate) => candidate.id === dataset?.source_id);
    const dimension = dimensions.find((candidate) => candidate.dimension_code === item.dimension_code);
    return { item, dataset, source, dimension, coverage: availabilityBySeries.get(item.id) };
  }), [series, datasets, sources, dimensions, availabilityBySeries]);

  const providerOptions = useMemo(() => sources
    .slice().sort((a, b) => a.source_name.localeCompare(b.source_name))
    .map((item) => ({ value: item.id, label: item.source_name })), [sources]);
  const dimensionOptions = useMemo(() => dimensions
    .slice().sort((a, b) => a.display_order - b.display_order)
    .map((item) => ({ value: item.dimension_code, label: item.display_name })), [dimensions]);
  const frequencyOptions = useMemo(() => Array.from(new Set(series.map((item) => String(item.frequency ?? "").trim()).filter(Boolean)))
    .sort().map((value) => ({ value, label: formatUiLabel(value) })), [series]);
  const persistedProviderOptions = useMemo(() => sources
    .slice().sort((a, b) => a.source_name.localeCompare(b.source_name))
    .map((item) => ({ value: item.source_code, label: item.source_name })), [sources]);

  const filteredSeries = useMemo(() => {
    const query = seriesSearch.trim().toLowerCase();
    return seriesContext.filter(({ item, dataset, source, dimension }) => {
      const searchable = [item.series_code, item.source_series_key, item.series_name, item.dimension_code,
        dimension?.display_name, item.producer_authority, item.native_unit, dataset?.dataset_code,
        dataset?.dataset_name, source?.source_code, source?.source_name]
        .filter(Boolean).join(" ").toLowerCase();
      return (!query || searchable.includes(query))
        && (!providerFilter || source?.id === providerFilter)
        && (!dimensionFilter || item.dimension_code === dimensionFilter)
        && (!frequencyFilter || String(item.frequency ?? "") === frequencyFilter);
    });
  }, [seriesContext, seriesSearch, providerFilter, dimensionFilter, frequencyFilter]);

  const selectedMethod = methods.find((item) => item.code === method);
  const selectedCount = selected.length;
  const seriesWithInputs = availability.filter((item) => item.available_observations > 0).length;

  const toggleSeries = (seriesId: string) => {
    setSelected((current) => current.includes(seriesId)
      ? current.filter((id) => id !== seriesId)
      : current.length < 100 ? [...current, seriesId] : current);
  };

  const loadBatches = useCallback(async (offset = batchOffset) => {
    setBatchLoading(true);
    try {
      const page = await marketEnvironmentApi.getAnalyticsBatches(workspaceId, {
        limit: batchLimit,
        offset,
        exclude_series_ids: Array.from(hiddenSeriesIds),
      });
      setBatches(page.items);
      setBatchTotal(page.total);
      setBatchOffset(page.offset);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBatchLoading(false);
    }
  }, [workspaceId, batchLimit, batchOffset, hiddenSeriesIds]);

  const loadTimeline = useCallback(async (batchId: string, offset = 0) => {
    setTimelineLoading(true);
    try {
      const page = await marketEnvironmentApi.getAnalyticsBatchResults(workspaceId, batchId, {
        limit: timelineLimit,
        offset,
        exclude_series_ids: Array.from(hiddenSeriesIds),
      });
      setSelectedBatchId(batchId);
      setTimelinePage(page);
      setTimelineOffset(page.offset);
      setExpandedTimelineResult(null);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setTimelineLoading(false);
    }
  }, [workspaceId, timelineLimit, hiddenSeriesIds]);

  const loadPersistedPage = useCallback(async (offset = persistedOffset, limit = persistedLimit) => {
    setPersistedLoading(true);
    try {
      const page = await marketEnvironmentApi.getIndicatorPage(workspaceId, {
        limit,
        offset,
        search: persistedSearch.trim() || undefined,
        indicator_code: persistedMethodFilter || undefined,
        provider_code: persistedProviderFilter || undefined,
        dimension_code: persistedDimensionFilter || undefined,
        frequency: persistedFrequencyFilter || undefined,
        start_date: persistedFrom || undefined,
        end_date: persistedTo || undefined,
        exclude_series_ids: Array.from(hiddenSeriesIds),
      });
      setPersistedItems(page.items);
      setPersistedTotal(page.total);
      setPersistedOffset(page.offset);
      setPersistedLimit(page.limit);
      setExpandedIndicatorId(null);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setPersistedLoading(false);
    }
  }, [workspaceId, persistedOffset, persistedLimit, persistedSearch, persistedMethodFilter, persistedProviderFilter, persistedDimensionFilter, persistedFrequencyFilter, persistedFrom, persistedTo, hiddenSeriesIds]);

  useEffect(() => {
    void loadBatches(0);
  }, [workspaceId, hiddenSeriesIds]);

  useEffect(() => {
    void loadPersistedPage(0, 50);
  }, [workspaceId, hiddenSeriesIds]);

  const recompute = async () => {
    setError("");
    setSuccess("");
    if (!selected.length) {
      setError("Select at least one series before recomputing.");
      return;
    }
    if (!selectedMethod) {
      setError("The registered methodology definition could not be loaded. Refresh the page before recomputing.");
      return;
    }
    if (calculationScope === "SINGLE_PERIOD" && !targetPeriod) {
      setError("Select the target observation period for Single Period scope.");
      return;
    }
    if (calculationScope === "DATE_RANGE") {
      if (!calculationStartDate || !calculationEndDate) {
        setError("Select both the start and end dates for Date Range scope.");
        return;
      }
      if (calculationStartDate > calculationEndDate) {
        setError("The calculation start date must be on or before its end date.");
        return;
      }
    }
    setBusy(true);
    try {
      const response = await marketEnvironmentApi.recomputeAnalytics(workspaceId, {
        series_ids: selected,
        indicator_code: method,
        calculation_scope: calculationScope,
        ...(calculationScope === "SINGLE_PERIOD" ? { target_period: targetPeriod } : {}),
        ...(calculationScope === "DATE_RANGE" ? { start_date: calculationStartDate, end_date: calculationEndDate } : {}),
        comparison_basis: "REGISTERED_METHOD_DEFAULT",
        idempotency_key: `analytics-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`,
      });
      const summary = response.batch.summary ?? {};
      setSuccess(
        `Batch ${response.batch.id}: ${Number(summary.outputs_computed ?? 0)} outputs computed, ` +
        `${Number(summary.outputs_persisted ?? 0)} newly persisted, ` +
        `${Number(summary.outputs_skipped ?? 0)} skipped. Point-in-time eligibility remains not assessed.`,
      );
      setSelectedBatchId(response.batch.id);
      await Promise.all([
        loadTimeline(response.batch.id, 0),
        loadBatches(0),
        loadPersistedPage(0, persistedLimit),
        refresh(),
      ]);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const selectFiltered = () => {
    setSelected((current) => {
      const merged = new Set(current);
      filteredSeries.forEach(({ item }) => merged.add(item.id));
      return Array.from(merged).slice(0, 100);
    });
  };

  const formatScope = (batch: MarketEnvironmentAnalyticsBatch) => {
    if (batch.scope_code === "DATE_RANGE") return `Date range · ${batch.start_date ?? "?"} to ${batch.end_date ?? "?"}`;
    if (batch.scope_code === "SINGLE_PERIOD") return `Single period · ${batch.target_period ?? "Not supplied"}`;
    return formatUiLabel(batch.scope_code);
  };

  const batchPageEnd = Math.min(batchOffset + batchLimit, batchTotal);
  const timelinePageEnd = Math.min(timelineOffset + timelineLimit, timelinePage?.total ?? 0);
  const persistedPageEnd = Math.min(persistedOffset + persistedLimit, persistedTotal);

  return (
    <div className="space-y-5">
      {error ? <ErrorNotice message={error} onDismiss={() => setError("")} /> : null}
      {success ? <SuccessMessage>{success}</SuccessMessage> : null}

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="Enabled series" value={series.length} note="Visible canonical series in the current catalog" tone="blue" />
        <MetricCard label="Registered methods" value={loadingMetadata ? "…" : methods.length} note="Backend-approved deterministic transformations" tone="indigo" />
        <MetricCard label="Series with current inputs" value={loadingMetadata ? "…" : seriesWithInputs} note="At least one current numeric observation" tone="emerald" />
        <MetricCard label="Persisted output records" value={persistedLoading ? "…" : persistedTotal} note="Individual stored calculation records, not distinct series" tone="violet" />
      </div>

      <InfoNotice>
        <strong>Analytical boundary:</strong> historical timelines are retrospective transformations over the current canonical observation set. Each output preserves its exact input snapshot and methodology version, but this does not reconstruct what was publicly available at a historical decision time. Point-in-time eligibility and directional interpretation remain separately assessed.
      </InfoNotice>

      <Panel title="Historical analytical computation workspace" description="Select series, define a calculation timeline, execute a registered deterministic method and persist period-level outputs with input snapshots.">
        <div className="space-y-4">
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            <TextField label="Search series" value={seriesSearch} onChange={setSeriesSearch} placeholder="Name, code, source or identifier" />
            <SelectField label="Provider" value={providerFilter} onChange={setProviderFilter} options={[{ value: "", label: "All available providers" }, ...providerOptions]} />
            <SelectField label="Market dimension" value={dimensionFilter} onChange={setDimensionFilter} options={[{ value: "", label: "All dimensions" }, ...dimensionOptions]} />
            <SelectField label="Frequency" value={frequencyFilter} onChange={setFrequencyFilter} options={[{ value: "", label: "All frequencies" }, ...frequencyOptions]} />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5">
            <div className="text-xs text-slate-700">
              <strong className="tabular-nums">{filteredSeries.length}</strong> series match
              <span className="mx-2 text-slate-400">·</span>
              <strong className="tabular-nums">{selectedCount}</strong> selected
              <span className="mx-2 text-slate-400">·</span>
              Maximum 100 series and 10,000 period results per batch
            </div>
            <div className="flex flex-wrap gap-2">
              <button type="button" onClick={selectFiltered} disabled={!filteredSeries.length || selectedCount >= 100} className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-40">Select filtered</button>
              <button type="button" onClick={() => setSelected([])} disabled={!selectedCount} className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-40">Clear selection</button>
            </div>
          </div>

          <div className="overflow-hidden rounded-xl border border-slate-200">
            <div className="grid grid-cols-[minmax(0,1.7fr)_minmax(115px,0.8fr)_minmax(105px,0.7fr)_minmax(95px,0.6fr)] gap-3 border-b border-slate-200 bg-slate-100 px-4 py-2.5 text-[9px] font-bold uppercase tracking-[0.12em] text-slate-600">
              <span>Series and provider</span><span>Dimension</span><span>Current inputs</span><span>Latest period</span>
            </div>
            <div className="max-h-[390px] overflow-y-auto divide-y divide-slate-200">
              {filteredSeries.map(({ item, source, dimension, coverage }) => {
                const checked = selected.includes(item.id);
                const atLimit = !checked && selectedCount >= 100;
                return (
                  <label key={item.id} className={`grid cursor-pointer grid-cols-[minmax(0,1.7fr)_minmax(115px,0.8fr)_minmax(105px,0.7fr)_minmax(95px,0.6fr)] items-center gap-3 px-4 py-3 transition ${checked ? "bg-blue-50/70" : "bg-white hover:bg-slate-50"} ${atLimit ? "cursor-not-allowed opacity-50" : ""}`}>
                    <span className="flex min-w-0 items-start gap-3">
                      <input type="checkbox" checked={checked} disabled={atLimit} onChange={() => toggleSeries(item.id)} className="mt-1 h-4 w-4 rounded border-slate-300 text-blue-700 focus:ring-blue-600" />
                      <span className="min-w-0">
                        <span className="block truncate text-xs font-semibold text-slate-900">{item.series_name}</span>
                        <span className="mt-0.5 block text-[10px] font-semibold text-slate-700">{formatSeriesIdentifier(item.series_code)}</span>
                        <span className="mt-0.5 block truncate text-[10px] text-slate-600">{source?.source_name ?? item.producer_authority ?? "Provider not reported"} · {formatUiLabel(item.frequency)}</span>
                      </span>
                    </span>
                    <span className="min-w-0 text-[11px] font-medium leading-4 text-slate-700">{dimension?.display_name ?? formatUiLabel(item.dimension_code)}</span>
                    <span className="text-xs font-semibold tabular-nums text-slate-900">{coverage?.available_observations ?? "…"}</span>
                    <span className="text-[11px] tabular-nums text-slate-700">{coverage?.latest_period ?? "Not available"}</span>
                  </label>
                );
              })}
              {!filteredSeries.length ? <EmptyState title="No matching series" description="Change the search term or filters to find an enabled series." /> : null}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 p-4">
            <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-600">Calculation scope and timeline</div>
            <p className="mt-1 text-xs text-slate-600">The requested period selects target observations. Comparison inputs may precede the requested start date when the registered method requires them.</p>
            <div className="mt-3 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
              <SelectField label="Calculation scope" value={calculationScope} onChange={(value) => setCalculationScope(value as typeof calculationScope)} options={[
                { value: "LATEST", label: "Latest available period" },
                { value: "SINGLE_PERIOD", label: "Single selected period" },
                { value: "DATE_RANGE", label: "Selected historical date range" },
                { value: "FULL_HISTORY", label: "Full available history" },
              ]} />
              {calculationScope === "SINGLE_PERIOD" ? (
                <TextField label="Target observation period" type="date" value={targetPeriod} onChange={setTargetPeriod} />
              ) : null}
              {calculationScope === "DATE_RANGE" ? (
                <>
                  <TextField label="Evaluation start date" type="date" value={calculationStartDate} onChange={setCalculationStartDate} />
                  <TextField label="Evaluation end date" type="date" value={calculationEndDate} onChange={setCalculationEndDate} />
                </>
              ) : null}
              {calculationScope === "FULL_HISTORY" ? (
                <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] leading-5 text-amber-900">Full history is bounded to 20,000 current observations per selected series and 10,000 output periods per batch.</div>
              ) : null}
            </div>
            <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-[11px] text-slate-700">
              Comparison basis: <strong>Registered methodology default</strong>. Prior eligible observations may be outside the selected target window. No custom comparison override is enabled.
            </div>
          </div>

          <div className="space-y-2">
            <div className="flex flex-wrap items-end justify-between gap-2">
              <div>
                <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-600">Registered deterministic method</div>
                <p className="mt-1 text-xs text-slate-600">Method definitions, formulas, versions and minimum input requirements are supplied by the backend registry.</p>
              </div>
              {selectedMethod ? <StatusPill value={selectedMethod.version} /> : null}
            </div>
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
              {methods.map((item) => {
                const active = item.code === method;
                return (
                  <button key={item.code} type="button" onClick={() => setMethod(item.code)} className={`min-w-0 rounded-xl border p-3 text-left transition ${active ? "border-blue-400 bg-blue-50 shadow-sm ring-1 ring-blue-200" : "border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50"}`}>
                    <div className="flex items-start justify-between gap-2">
                      <span className="text-xs font-semibold text-slate-900">{item.name}</span>
                      <span className={`rounded-full px-2 py-0.5 text-[9px] font-semibold ${active ? "bg-blue-700 text-white" : "bg-slate-100 text-slate-700"}`}>{item.minimum_points} input{item.minimum_points === 1 ? "" : "s"}</span>
                    </div>
                    <div className="mt-2 rounded-md bg-slate-100 px-2 py-1.5 font-mono text-xs font-semibold text-slate-800">{item.formula}</div>
                    <p className="mt-2 text-[10px] leading-4 text-slate-700">{item.description}</p>
                    <p className="mt-2 border-t border-slate-200 pt-2 text-[10px] leading-4 text-slate-600">{item.input_requirements}</p>
                  </button>
                );
              })}
            </div>
          </div>

          {selectedMethod ? (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-blue-100 bg-blue-50/60 p-3">
              <div className="min-w-0">
                <div className="text-xs font-semibold text-slate-900">Ready to compute {selectedCount} selected series</div>
                <div className="mt-1 text-[10px] leading-4 text-slate-700">{formatUiLabel(calculationScope)} · {selectedMethod.name} · {selectedMethod.version} · Registered comparison basis</div>
              </div>
              <ActionButton onClick={() => void recompute()} disabled={busy || !selectedCount || loadingMetadata}>
                <Activity className="h-3.5 w-3.5" />{busy ? "Computing timeline…" : "Compute historical timeline"}
              </ActionButton>
            </div>
          ) : (
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">Registered methodology definitions are unavailable. Recomputations are disabled until the method registry can be loaded.</div>
          )}
        </div>
      </Panel>

      <Panel title="Computation timeline" description="Every batch preserves its requested scope, method version, execution-engine version, request hash, period-level outcomes and input snapshots." action={<ActionButton variant="light" onClick={() => void loadBatches(0)}><RefreshCw className="h-3.5 w-3.5" />Refresh</ActionButton>}>
        {batches.length ? (
          <>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[900px] border-separate border-spacing-0 text-left">
                <thead className="sticky top-0 z-10 bg-slate-100">
                  <tr>{["Created", "Scope", "Method", "Series", "Periods", "Computed", "Persisted", "Reused", "Skipped", "Status", "Timeline"].map((label) => <th key={label} className="border-b border-slate-300 px-3 py-3 text-[9px] font-bold uppercase tracking-wider text-slate-700">{label}</th>)}</tr>
                </thead>
                <tbody>
                  {batches.map((batch) => (
                    <tr key={batch.id} className="even:bg-slate-50/70">
                      <td className="border-b border-slate-200 px-3 py-3 text-[11px] text-slate-700">{batch.created_at ? formatTimestamp(batch.created_at) : "Not recorded"}</td>
                      <td className="border-b border-slate-200 px-3 py-3 text-[11px] font-semibold text-slate-800">{formatScope(batch)}</td>
                      <td className="border-b border-slate-200 px-3 py-3 text-[11px] text-slate-800">{methods.find((item) => item.code === batch.indicator_code)?.name ?? formatUiLabel(batch.indicator_code)}<div className="mt-1 text-[9px] text-slate-500">{formatUiLabel(batch.methodology_version)}</div></td>
                      <td className="border-b border-slate-200 px-3 py-3 text-xs tabular-nums text-slate-800">{batch.selected_series_count}</td>
                      <td className="border-b border-slate-200 px-3 py-3 text-xs tabular-nums text-slate-800">{batch.periods_evaluated}</td>
                      <td className="border-b border-slate-200 px-3 py-3 text-xs tabular-nums text-slate-800">{batch.outputs_computed}</td>
                      <td className="border-b border-slate-200 px-3 py-3 text-xs tabular-nums text-emerald-800">{batch.outputs_persisted}</td>
                      <td className="border-b border-slate-200 px-3 py-3 text-xs tabular-nums text-indigo-800">{batch.outputs_reused}</td>
                      <td className="border-b border-slate-200 px-3 py-3 text-xs tabular-nums text-amber-800">{batch.outputs_skipped}</td>
                      <td className="border-b border-slate-200 px-3 py-3"><StatusPill value={batch.status} /></td>
                      <td className="border-b border-slate-200 px-3 py-3"><button type="button" onClick={() => void loadTimeline(batch.id, 0)} className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-[10px] font-semibold text-blue-800 hover:bg-blue-50">View timeline</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-3">
              <span className="text-[11px] text-slate-600">Showing {batchTotal ? batchOffset + 1 : 0}–{batchPageEnd} of {batchTotal} batches</span>
              <div className="flex gap-2">
                <button type="button" disabled={batchOffset <= 0 || batchLoading} onClick={() => void loadBatches(Math.max(0, batchOffset - batchLimit))} className="rounded-lg border border-slate-300 px-3 py-1.5 text-[11px] font-semibold text-slate-700 disabled:opacity-40">Previous</button>
                <button type="button" disabled={batchOffset + batchLimit >= batchTotal || batchLoading} onClick={() => void loadBatches(batchOffset + batchLimit)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-[11px] font-semibold text-slate-700 disabled:opacity-40">Next</button>
              </div>
            </div>
          </>
        ) : (
          <EmptyState title={batchLoading ? "Loading computation history" : "No computation batches yet"} description="Historical calculations will appear here with their requested scope, methodology version, period counts and reproducibility hash." />
        )}
      </Panel>

      {timelinePage ? (
        <Panel title="Selected computation timeline" description={`Batch ${timelinePage.batch.id} · ${formatUiLabel(timelinePage.batch.scope_code)} · ${formatUiLabel(timelinePage.batch.indicator_code)} · ${formatUiLabel(timelinePage.batch.methodology_version)}`}>
          <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <MetricCard label="Periods evaluated" value={Number(timelinePage.batch.summary?.periods_evaluated ?? timelinePage.total)} note="Target periods represented in this batch" />
            <MetricCard label="Computed outputs" value={Number(timelinePage.batch.summary?.outputs_computed ?? 0)} note="Mathematical outputs produced" tone="blue" />
            <MetricCard label="Newly persisted" value={Number(timelinePage.batch.summary?.outputs_persisted ?? 0)} note="New immutable indicator records" tone="emerald" />
            <MetricCard label="Skipped outputs" value={Number(timelinePage.batch.summary?.outputs_skipped ?? 0)} note="Missing or ineligible inputs" tone="amber" />
          </div>
          <div className="mb-3 rounded-lg border border-indigo-100 bg-indigo-50/60 p-3 text-[11px] leading-5 text-slate-700">
            <strong>Reproducibility:</strong> engine {timelinePage.batch.execution_engine_version} · request hash <span className="break-all font-mono">{timelinePage.batch.request_hash}</span>. Calculation basis is current canonical history; point-in-time eligibility is not assessed.
          </div>
          {timelinePage.items.length ? (
            <>
              <div className="overflow-x-auto rounded-xl border border-slate-200">
                <table className="w-full min-w-[1000px] border-separate border-spacing-0 text-left">
                  <thead className="sticky top-0 z-10 bg-slate-100">
                    <tr>{["Series and provider", "Reference period", "Comparison period", "Output", "Change", "Status", "Inputs", "Persistence", "Provenance"].map((label) => <th key={label} className="border-b border-slate-300 px-3 py-3 text-[9px] font-bold uppercase tracking-wider text-slate-700">{label}</th>)}</tr>
                  </thead>
                  <tbody>
                    {timelinePage.items.map((item) => (
                      <Fragment key={item.id}>
                        <tr className="even:bg-slate-50/60">
                          <td className="border-b border-slate-200 px-3 py-3"><div className="text-xs font-semibold text-slate-950">{item.series_name}</div><div className="mt-1 text-[10px] text-slate-700">{formatSeriesIdentifier(item.series_code)} · {item.provider_name ?? "Provider not reported"}</div></td>
                          <td className="border-b border-slate-200 px-3 py-3 text-xs tabular-nums text-slate-800">{item.observation_period_start ?? "No target period"}</td>
                          <td className="border-b border-slate-200 px-3 py-3 text-xs tabular-nums text-slate-700">{item.comparison_period_start ?? "Not required / unavailable"}</td>
                          <td className="border-b border-slate-200 px-3 py-3 text-xs font-semibold tabular-nums text-slate-950">{formatAnalyticsValue(item.indicator_value)} <span className="text-[10px] font-medium text-slate-600">{item.unit ?? ""}</span></td>
                          <td className="border-b border-slate-200 px-3 py-3 text-[11px] text-slate-800">{formatUiLabel(item.change_sign)}</td>
                          <td className="border-b border-slate-200 px-3 py-3"><StatusPill value={item.result_status} /></td>
                          <td className="border-b border-slate-200 px-3 py-3 text-xs tabular-nums text-slate-800">{item.input_observation_ids.length}</td>
                          <td className="border-b border-slate-200 px-3 py-3 text-[11px] text-slate-800">{item.persisted_new ? "New record" : item.indicator_id ? "Existing record reused" : "Not persisted"}</td>
                          <td className="border-b border-slate-200 px-3 py-3"><button type="button" onClick={() => setExpandedTimelineResult(expandedTimelineResult === item.id ? null : item.id)} className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-[10px] font-semibold text-blue-800 hover:bg-blue-50">{expandedTimelineResult === item.id ? "Hide inputs" : "Inspect inputs"}</button></td>
                        </tr>
                        {expandedTimelineResult === item.id ? (
                          <tr>
                            <td colSpan={9} className="border-b-2 border-indigo-300 bg-slate-50 px-4 py-4">
                              <div className="grid gap-3 md:grid-cols-3">
                                <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase text-slate-600">Directional interpretation</div><div className="mt-1 text-xs font-semibold text-slate-900">Not assessed</div></div>
                                <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase text-slate-600">Source release timestamps</div><div className="mt-1 text-xs font-semibold text-slate-900">{Number(item.methodology_metadata.input_source_release_timestamp_count ?? 0)} / {item.input_observation_ids.length}</div></div>
                                <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase text-slate-600">Source vintages</div><div className="mt-1 text-xs font-semibold text-slate-900">{Number(item.methodology_metadata.input_source_vintage_count ?? 0)} / {item.input_observation_ids.length}</div></div>
                              </div>
                              {item.explanation ? <p className="mt-3 text-xs leading-5 text-slate-700">{item.explanation}</p> : null}
                              <div className="mt-3 grid gap-3 lg:grid-cols-2">
                                <div className="rounded-lg border border-slate-200 bg-white p-3">
                                  <div className="text-[9px] font-bold uppercase text-slate-600">Exact input observation IDs</div>
                                  <div className="mt-2 flex flex-wrap gap-2">{item.input_observation_ids.map((id) => <span key={id} className="rounded-md bg-slate-100 px-2 py-1 font-mono text-[10px] text-slate-800">Observation #{id}</span>)}</div>
                                </div>
                                <div className="rounded-lg border border-slate-200 bg-white p-3">
                                  <div className="text-[9px] font-bold uppercase text-slate-600">Input value snapshot</div>
                                  <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words font-mono text-[10px] leading-5 text-slate-700">{JSON.stringify(item.input_snapshot, null, 2)}</pre>
                                </div>
                              </div>
                            </td>
                          </tr>
                        ) : null}
                      </Fragment>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-3">
                <span className="text-[11px] text-slate-600">Showing {timelinePage.total ? timelineOffset + 1 : 0}–{timelinePageEnd} of {timelinePage.total} period results</span>
                <div className="flex gap-2">
                  <button type="button" disabled={timelineOffset <= 0 || timelineLoading} onClick={() => void loadTimeline(selectedBatchId, Math.max(0, timelineOffset - timelineLimit))} className="rounded-lg border border-slate-300 px-3 py-1.5 text-[11px] font-semibold text-slate-700 disabled:opacity-40">Previous</button>
                  <button type="button" disabled={timelineOffset + timelineLimit >= timelinePage.total || timelineLoading} onClick={() => void loadTimeline(selectedBatchId, timelineOffset + timelineLimit)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-[11px] font-semibold text-slate-700 disabled:opacity-40">Next</button>
                </div>
              </div>
            </>
          ) : (
            <EmptyState title="No period results in this batch" description="This batch contains no visible results for the selected providers." />
          )}
        </Panel>
      ) : null}

      <Panel title="Persisted indicator register" description="Historical derived outputs with batch identity, method versions, reference periods and immutable observation-input lineage." action={<ActionButton variant="light" onClick={() => void loadPersistedPage(0, persistedLimit)}><RefreshCw className="h-3.5 w-3.5" />Refresh</ActionButton>}>
        <div className="mb-4 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          <TextField label="Search persisted outputs" value={persistedSearch} onChange={setPersistedSearch} placeholder="Series, provider, method or dimension" />
          <SelectField label="Method" value={persistedMethodFilter} onChange={setPersistedMethodFilter} options={[{ value: "", label: "All methods" }, ...methods.map((item) => ({ value: item.code, label: item.name }))]} />
          <SelectField label="Provider" value={persistedProviderFilter} onChange={setPersistedProviderFilter} options={[{ value: "", label: "All providers" }, ...persistedProviderOptions]} />
          <SelectField label="Dimension" value={persistedDimensionFilter} onChange={setPersistedDimensionFilter} options={[{ value: "", label: "All dimensions" }, ...dimensionOptions]} />
          <SelectField label="Frequency" value={persistedFrequencyFilter} onChange={setPersistedFrequencyFilter} options={[{ value: "", label: "All frequencies" }, ...frequencyOptions]} />
          <TextField label="Reference period from" type="date" value={persistedFrom} onChange={setPersistedFrom} />
          <TextField label="Reference period to" type="date" value={persistedTo} onChange={setPersistedTo} />
        </div>
        <div className="mb-3 flex flex-wrap justify-end gap-2">
          <ActionButton variant="light" onClick={() => void loadPersistedPage(0, persistedLimit)} disabled={persistedLoading}>Apply filters</ActionButton>
          <button type="button" onClick={() => {
            setPersistedSearch(""); setPersistedMethodFilter(""); setPersistedProviderFilter("");
            setPersistedDimensionFilter(""); setPersistedFrequencyFilter(""); setPersistedFrom(""); setPersistedTo("");
            setPersistedLoading(true);
            void marketEnvironmentApi.getIndicatorPage(workspaceId, {
              limit: persistedLimit, offset: 0, exclude_series_ids: Array.from(hiddenSeriesIds),
            }).then((page) => {
              setPersistedItems(page.items); setPersistedTotal(page.total); setPersistedOffset(0); setExpandedIndicatorId(null);
            }).catch((err) => setError(errorText(err))).finally(() => setPersistedLoading(false));
          }} className="rounded-lg border border-slate-300 px-3 py-2 text-[11px] font-semibold text-slate-700">Clear filters</button>
        </div>
        {persistedItems.length ? (
          <>
            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full min-w-[1000px] border-separate border-spacing-0 text-left">
                <thead className="sticky top-0 z-10 bg-slate-100">
                  <tr>{["Series and provider", "Dimension", "Method", "Reference period", "Output", "Direction", "Lineage"].map((label) => <th key={label} className="border-b border-slate-300 px-3 py-3 text-[9px] font-bold uppercase tracking-wider text-slate-700">{label}</th>)}</tr>
                </thead>
                <tbody>
                  {persistedItems.map((item) => {
                    const linkedSeries = series.find((candidate) => candidate.id === item.series_id);
                    const isExpanded = expandedIndicatorId === item.id;
                    const metadata = item.methodology_metadata && typeof item.methodology_metadata === "object" ? item.methodology_metadata : {};
                    return (
                      <Fragment key={item.id}>
                        <tr className="even:bg-slate-50/60">
                          <td className="border-b border-slate-200 px-3 py-3"><div className="text-xs font-semibold text-slate-950">{item.series_name ?? linkedSeries?.series_name ?? "Series identity unavailable"}</div><div className="mt-1 text-[10px] text-slate-700">{formatSeriesIdentifier(item.series_code ?? linkedSeries?.series_code)} · {item.provider_name ?? "Provider not reported"}</div></td>
                          <td className="border-b border-slate-200 px-3 py-3 text-[11px] text-slate-700">{formatUiLabel(item.dimension_code)}</td>
                          <td className="border-b border-slate-200 px-3 py-3 text-[11px] font-semibold text-slate-800">{methods.find((candidate) => candidate.code === item.indicator_code)?.name ?? formatUiLabel(item.indicator_code)}<div className="mt-1 text-[9px] text-slate-500">{formatUiLabel(item.methodology_version)}</div></td>
                          <td className="border-b border-slate-200 px-3 py-3 text-xs tabular-nums text-slate-800">{item.observation_period_start}</td>
                          <td className="border-b border-slate-200 px-3 py-3 text-xs font-semibold tabular-nums text-slate-950">{formatAnalyticsValue(item.indicator_value)} <span className="text-[10px] font-medium text-slate-600">{item.unit ?? ""}</span></td>
                          <td className="border-b border-slate-200 px-3 py-3 text-[11px] text-slate-700">Not assessed</td>
                          <td className="border-b border-slate-200 px-3 py-3"><button type="button" onClick={() => setExpandedIndicatorId(isExpanded ? null : item.id)} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-[10px] font-semibold text-blue-800 hover:bg-blue-50">{isExpanded ? "Hide lineage" : "Inspect lineage"}</button></td>
                        </tr>
                        {isExpanded ? (
                          <tr><td colSpan={7} className="border-b-2 border-indigo-300 bg-slate-50 px-4 py-4">
                            <div className="grid gap-3 md:grid-cols-3">
                              <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase text-slate-600">Calculation batch</div><div className="mt-1 break-all font-mono text-[10px] text-slate-800">{String(metadata.batch_id ?? "Legacy record without batch ID")}</div></div>
                              <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase text-slate-600">Calculation engine</div><div className="mt-1 text-xs font-semibold text-slate-800">{String(metadata.execution_engine_version ?? "Legacy calculation")}</div></div>
                              <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase text-slate-600">Calculated at</div><div className="mt-1 text-xs font-semibold text-slate-800">{item.calculated_at ? formatTimestamp(item.calculated_at) : "Not recorded"}</div></div>
                            </div>
                            <div className="mt-3 grid gap-3 lg:grid-cols-2">
                              <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase text-slate-600">Input observation IDs</div><div className="mt-2 flex flex-wrap gap-2">{item.input_observation_ids.map((id) => <span key={id} className="rounded-md bg-slate-100 px-2 py-1 font-mono text-[10px] text-slate-800">Observation #{id}</span>)}</div></div>
                              <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[9px] font-bold uppercase text-slate-600">Methodology and reproducibility metadata</div><pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words font-mono text-[10px] leading-5 text-slate-700">{JSON.stringify(metadata, null, 2)}</pre></div>
                            </div>
                          </td></tr>
                        ) : null}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-3">
              <div className="flex items-center gap-3">
                <span className="text-[11px] text-slate-600">Showing {persistedTotal ? persistedOffset + 1 : 0}–{persistedPageEnd} of {persistedTotal}</span>
                <label className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-wider text-slate-600">
                  Rows per page
                  <select value={persistedLimit} onChange={(event) => void loadPersistedPage(0, Number(event.target.value))} className="rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs font-medium text-slate-800">
                    {[25, 50, 100].map((value) => <option key={value} value={value}>{value}</option>)}
                  </select>
                </label>
              </div>
              <div className="flex gap-2">
                <button type="button" disabled={persistedOffset <= 0 || persistedLoading} onClick={() => void loadPersistedPage(Math.max(0, persistedOffset - persistedLimit))} className="rounded-lg border border-slate-300 px-3 py-1.5 text-[11px] font-semibold text-slate-700 disabled:opacity-40">Previous</button>
                <button type="button" disabled={persistedOffset + persistedLimit >= persistedTotal || persistedLoading} onClick={() => void loadPersistedPage(persistedOffset + persistedLimit)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-[11px] font-semibold text-slate-700 disabled:opacity-40">Next</button>
              </div>
            </div>
          </>
        ) : (
          <EmptyState title={persistedLoading ? "Loading persisted indicators" : persistedTotal ? "No persisted outputs match these filters" : "No persisted indicator outputs"} description={persistedTotal ? "Adjust the search, methodology or reference-period filters." : "Computed period outputs will appear here with batch identity, methodology version and source-observation lineage."} />
        )}
      </Panel>
    </div>
  );
}

function StatesView({ workspaceId, dimensions, states, snapshots, totalSnapshots, refresh }: {
  workspaceId: number;
  dimensions: MarketEnvironmentDimension[];
  states: MarketEnvironmentState[];
  snapshots: MarketEnvironmentStateSnapshot[];
  totalSnapshots: number;
  refresh: () => Promise<void>;
}) {
  const { formatTimestamp, formatDateOnly } = useMarketEnvironmentRegionalTime();
  const [asOfDate, setAsOfDate] = useState("");
  const [selectedSnapshotId, setSelectedSnapshotId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [createdSnapshot, setCreatedSnapshot] = useState<{
    snapshotId: string;
    asOfDate: string;
    generatedAt: string;
    methodologyVersion: string;
    dimensionCount: number;
    stateRecordCount: number;
  } | null>(null);

  useEffect(() => {
    if (!snapshots.length) {
      setSelectedSnapshotId("");
      return;
    }
    if (!selectedSnapshotId || !snapshots.some((item) => item.snapshot_id === selectedSnapshotId)) {
      setSelectedSnapshotId(snapshots[0].snapshot_id);
    }
  }, [snapshots, selectedSnapshotId]);

  const latestSnapshot = snapshots[0] ?? null;
  const selectedSnapshot = snapshots.find((item) => item.snapshot_id === selectedSnapshotId) ?? latestSnapshot;
  const selectedStates = states
    .filter((item) => item.snapshot_id === selectedSnapshot?.snapshot_id)
    .sort((left, right) => {
      const leftOrder = dimensions.find((item) => item.dimension_code === left.dimension_code)?.display_order ?? 999;
      const rightOrder = dimensions.find((item) => item.dimension_code === right.dimension_code)?.display_order ?? 999;
      return leftOrder - rightOrder;
    });
  const selectedByDimension = new Map(selectedStates.map((item) => [item.dimension_code, item]));
  const latestStates = states.filter((item) => item.snapshot_id === latestSnapshot?.snapshot_id);
  const latestObserved = latestStates.reduce((sum, item) => sum + item.series_observed, 0);
  const latestExpected = latestStates.reduce((sum, item) => sum + item.series_expected, 0);
  const latestCoverage = latestExpected > 0 ? Math.round((latestObserved / latestExpected) * 100) : 0;
  const selectedObserved = selectedStates.reduce((sum, item) => sum + item.series_observed, 0);
  const selectedExpected = selectedStates.reduce((sum, item) => sum + item.series_expected, 0);
  const selectedCoverage = selectedExpected > 0 ? Math.round((selectedObserved / selectedExpected) * 100) : 0;

  const createSnapshot = async () => {
    setBusy(true); setError(""); setSuccess(""); setCreatedSnapshot(null);
    try {
      const result = await marketEnvironmentApi.createStateSnapshot(workspaceId, "GLOBAL", asOfDate || undefined);
      setCreatedSnapshot({
        snapshotId: result.snapshot_id,
        asOfDate: result.as_of_date,
        generatedAt: result.generated_at,
        methodologyVersion: result.methodology_version,
        dimensionCount: result.dimension_count,
        stateRecordCount: result.state_record_count,
      });
      setSuccess("The dimension-state snapshot was committed by the backend.");
      try {
        await refresh();
        setSelectedSnapshotId(result.snapshot_id);
      } catch (refreshError) {
        setSelectedSnapshotId(result.snapshot_id);
        setError(`Snapshot ${result.snapshot_id.slice(0, 8)}… was committed, but the history refresh failed: ${errorText(refreshError)}`);
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const formatPercent = (value: number) => `${Math.max(0, Math.min(100, value))}%`;
  const stateTone = (value: string) => {
    const normalized = value.toUpperCase();
    if (normalized === "OBSERVED" || normalized === "ESTABLISHED" || normalized === "COHERENT") return "border-emerald-200 bg-emerald-50 text-emerald-800";
    if (normalized === "PARTIAL_COVERAGE" || normalized === "PARTIAL" || normalized === "MIXED") return "border-amber-200 bg-amber-50 text-amber-800";
    return "border-slate-200 bg-slate-50 text-slate-600";
  };

  return (
    <div className="space-y-5">
      {error ? <ErrorNotice message={error} onDismiss={() => setError("")} /> : null}
      {success ? <SuccessMessage>{success}</SuccessMessage> : null}

      {createdSnapshot ? (
        <section className="overflow-hidden rounded-2xl border border-emerald-200 bg-white shadow-sm shadow-slate-900/[0.025]" role="status">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-emerald-100 bg-emerald-50/70 px-5 py-3">
            <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-[0.13em] text-emerald-900">
              <ShieldCheck className="h-4 w-4" /> Snapshot committed
            </div>
            <span className="rounded-full border border-emerald-200 bg-white px-2.5 py-1 text-[10px] font-semibold text-emerald-800">GLOBAL · {createdSnapshot.methodologyVersion}</span>
          </div>
          <div className="grid gap-4 px-5 py-4 sm:grid-cols-2 xl:grid-cols-4">
            <div><div className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-400">Snapshot ID</div><div className="mt-1 break-all font-mono text-[11px] font-semibold text-slate-800">{createdSnapshot.snapshotId}</div></div>
            <div><div className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-400">As-of date</div><div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">{createdSnapshot.asOfDate}</div></div>
            <div><div className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-400">Dimension records</div><div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">{createdSnapshot.dimensionCount} dimensions · {createdSnapshot.stateRecordCount} rows persisted</div></div>
            <div><div className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-400">Generated</div><div className="mt-1 text-xs font-semibold text-slate-800">{formatTimestamp(createdSnapshot.generatedAt)}</div></div>
          </div>
        </section>
      ) : null}

      <InfoNotice>
        Dimension states record canonical source coverage, data freshness and cross-series coherence as of a defined date. They do not constitute a market forecast, directional trading signal, universal trust score or validated market-regime classification. Snapshots are created and reviewed here; the Market Environment Overview displays the latest persisted state as a read-only summary.
      </InfoNotice>

      <Panel
        title="Snapshot materialization"
        description="Create an immutable GLOBAL dimension-state snapshot from the eligible canonical observation set. The selected as-of date controls temporal eligibility; leaving it blank uses the current UTC date."
        action={<span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.12em] text-slate-600">GLOBAL scope</span>}
      >
        <div className="grid items-end gap-3 md:grid-cols-[minmax(220px,320px)_1fr_auto]">
          <TextField label="Snapshot as-of date" type="date" value={asOfDate} onChange={setAsOfDate} />
          <div className="pb-2 text-[11px] leading-5 text-slate-500">
            {asOfDate ? `The snapshot will evaluate data eligible on or before ${asOfDate}.` : "No date selected. The backend will use the current UTC calendar date."}
          </div>
          <ActionButton onClick={() => void createSnapshot()} disabled={busy}>
            <CalendarClock className={`h-3.5 w-3.5 ${busy ? "animate-pulse" : ""}`} />
            {busy ? "Materializing snapshot…" : "Create dimension snapshot"}
          </ActionButton>
        </div>
      </Panel>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="Persisted snapshots" value={totalSnapshots} note={`Showing the latest ${snapshots.length} snapshot records`} tone="blue" />
        <MetricCard label="Latest dimension records" value={latestSnapshot?.dimension_count ?? 0} note={`Of ${dimensions.length} enabled dimensions`} tone="indigo" />
        <MetricCard label="Latest series coverage" value={formatPercent(latestCoverage)} note={`${latestObserved} of ${latestExpected} expected series observed`} tone="cyan" />
        <MetricCard label="Latest snapshot date" value={latestSnapshot?.as_of_date ? formatDateOnly(latestSnapshot.as_of_date, "—") : "—"} note={latestSnapshot ? `Generated ${formatTimestamp(latestSnapshot.generated_at)}` : "No state snapshot has been persisted"} tone="plain" />
      </div>

      <Panel
        title="Snapshot history"
        description="One row per committed snapshot. Select a record to inspect its dimension-level coverage state and persisted methodology."
        action={<span className="text-[10px] font-medium text-slate-400">{snapshots.length} shown of {totalSnapshots} · {snapshots.length ? `${snapshots[0].scope_code} scope` : "Awaiting first snapshot"}</span>}
      >
        {snapshots.length ? (
          <DataTable
            rows={snapshots as unknown[]}
            rowKey={(row) => String(row.snapshot_id)}
            columns={[
              { key: "as_of_date", label: "As-of date" },
              { key: "generated_at", label: "Generated", render: (value) => formatTimestamp(String(value ?? "")) },
              { key: "dimension_count", label: "Dimensions", className: "text-right", render: (value) => <span className="font-semibold tabular-nums">{String(value ?? 0)} / {dimensions.length}</span> },
              { key: "state_record_count", label: "State records", className: "text-right" },
              { key: "methodology_version", label: "Methodology" },
              { key: "coherence_status", label: "Coherence", render: (value) => <span className={`inline-flex rounded-full border px-2 py-1 text-[9px] font-semibold ${stateTone(String(value ?? "NOT_ASSESSED"))}`}>{formatUiLabel(String(value ?? "NOT_ASSESSED"))}</span> },
              { key: "snapshot_id", label: "Inspection", render: (value) => <button type="button" onClick={() => setSelectedSnapshotId(String(value ?? ""))} className={`rounded-lg border px-2.5 py-1.5 text-[10px] font-semibold transition ${String(value ?? "") === selectedSnapshot?.snapshot_id ? "border-slate-950 bg-slate-950 text-white" : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"}`}>{String(value ?? "").slice(0, 8)}… {String(value ?? "") === selectedSnapshot?.snapshot_id ? "· Selected" : "· Inspect"}</button> },
            ]}
            emptyTitle="No persisted snapshots"
          />
        ) : (
          <EmptyState title="No dimension snapshots yet" description="Materialize a GLOBAL snapshot after canonical observations have been acquired. The resulting snapshot and its dimension records will appear here." />
        )}
        {snapshots.length ? <div className="mt-3 border-t border-slate-100 pt-3 text-[10px] leading-5 text-slate-500">Snapshot identity is preserved independently of the as-of date. Multiple snapshots may legitimately share the same as-of date when methodology or source coverage is re-evaluated.</div> : null}
      </Panel>

      <Panel
        title={selectedSnapshot ? `Dimension record detail · ${selectedSnapshot.as_of_date}` : "Dimension record detail"}
        description={selectedSnapshot ? `Inspecting ${selectedSnapshot.dimension_count} dimension records from snapshot ${selectedSnapshot.snapshot_id}.` : "Select a persisted snapshot to inspect its individual dimension states."}
        action={selectedSnapshot ? <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 font-mono text-[9px] text-slate-600">{formatUiLabel(selectedSnapshot.methodology_version)}</span> : null}
      >
        {selectedSnapshot ? (
          <>
            <div className="mb-4 grid gap-3 sm:grid-cols-3">
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3"><div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Observed series</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{selectedObserved}<span className="text-xs font-medium text-slate-400"> / {selectedExpected}</span></div></div>
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3"><div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Aggregate coverage</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{formatPercent(selectedCoverage)}</div></div>
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3"><div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Snapshot generated</div><div className="mt-1 text-xs font-semibold text-slate-800">{formatTimestamp(selectedSnapshot.generated_at)}</div></div>
            </div>
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {dimensions.map((dimension) => {
                const state = selectedByDimension.get(dimension.dimension_code);
                const observed = state?.series_observed ?? 0;
                const expected = state?.series_expected ?? 0;
                const coverage = expected > 0 ? Math.round((observed / expected) * 100) : 0;
                return (
                  <article key={dimension.dimension_code} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm shadow-slate-900/[0.02]">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-400">{formatUiLabel(dimension.dimension_code)}</div>
                        <h4 className="mt-1 text-sm font-semibold text-slate-900">{dimension.display_name}</h4>
                      </div>
                      <span className={`shrink-0 rounded-full border px-2 py-1 text-[9px] font-semibold ${stateTone(state?.state_label ?? "NOT_ESTABLISHED")}`}>{formatUiLabel(state?.state_label ?? "NO_RECORD")}</span>
                    </div>
                    <p className="mt-2 min-h-8 text-[10px] leading-4 text-slate-500">{dimension.description}</p>
                    <div className="mt-3 flex items-center justify-between text-[10px]">
                      <span className="font-medium text-slate-500">Series observed</span>
                      <span className="font-semibold tabular-nums text-slate-900">{observed} / {expected}</span>
                    </div>
                    <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full bg-slate-800 transition-all" style={{ width: `${coverage}%` }} /></div>
                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2 text-[9px]">
                      <span className="text-slate-500">Freshness <strong className="font-semibold text-slate-700">{formatUiLabel(state?.freshness_status ?? "NOT_ESTABLISHED")}</strong></span>
                      <span className="text-slate-500">Confidence <strong className="font-semibold text-slate-700">{formatUiLabel(state?.confidence_band ?? "NOT_ESTABLISHED")}</strong></span>
                    </div>
                  </article>
                );
              })}
            </div>
            {selectedStates.length === 0 ? <div className="mt-4"><InfoNotice>The selected snapshot metadata is available, but no dimension rows were returned by the state-history endpoint. Refresh the page or inspect the backend state records.</InfoNotice></div> : null}
          </>
        ) : (
          <EmptyState title="No snapshot selected" description="Create a dimension snapshot to materialize a point-in-time coverage record for the enabled dimensions." />
        )}
      </Panel>
    </div>
  );
}

type ClaimContextPayloadView = {
  claim?: Record<string, unknown>;
  relevance?: Record<string, unknown>;
  market_context?: Record<string, unknown>;
};

function contextRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {};
}

function contextArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function contextText(value: unknown, fallback = "Not supplied"): string {
  return typeof value === "string" && value.trim() ? value.trim() : fallback;
}

function contextDate(
  value: unknown,
  formatDateOnly: (value?: string | null, fallback?: string) => string,
): string {
  const raw = typeof value === "string" ? value : "";
  if (!raw) return "Not supplied";
  return formatDateOnly(raw.slice(0, 10), "Not supplied");
}

function contextTimestamp(
  value: unknown,
  formatTimestamp: (value?: string | Date | null) => string,
): string {
  const raw = typeof value === "string" ? value : "";
  if (!raw) return "Not supplied";
  return formatTimestamp(raw);
}

function formatObservationValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not reported";
  const text = String(value).trim();
  if (!/^[+-]?\d+(?:\.\d+)?$/.test(text)) return text;
  const [whole, fraction = ""] = text.split(".");
  const trimmedFraction = fraction.replace(/0+$/, "");
  return trimmedFraction ? `${whole}.${trimmedFraction}` : whole;
}

function humanizeContextReason(reason: string): string {
  return reason.replace(/\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b/g, (token) => formatUiLabel(token));
}

function describeCanonicalMarketScope(descriptor?: Record<string, unknown>): string {
  if (!descriptor || descriptor.scope_type === "GLOBAL") return "Global market scope";
  const labels: Array<[string, string]> = [
    ["jurisdictions", "Jurisdictions"],
    ["asset_classes", "Asset classes"],
    ["symbols", "Symbols"],
    ["currencies", "Currencies"],
    ["strategies", "Strategies"],
  ];
  const parts = labels.flatMap(([field, label]) => {
    const raw = descriptor[field];
    const values = Array.isArray(raw) ? raw.map(String).filter(Boolean) : raw ? [String(raw)] : [];
    return values.length ? [`${label}: ${values.join(", ")}`] : [];
  });
  return parts.length ? parts.join(" · ") : "Scoped market scope";
}

function ClaimContextView({ workspaceId }: { workspaceId: number }) {
  const { formatTimestamp, formatDateOnly } = useMarketEnvironmentRegionalTime();
  const [claimId, setClaimId] = useState("");
  const [versionNumber, setVersionNumber] = useState("1");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [notFound, setNotFound] = useState(false);
  const [stateMaterializationBusy, setStateMaterializationBusy] = useState(false);
  const [stateMaterializationError, setStateMaterializationError] = useState("");
  const [stateMaterializationResult, setStateMaterializationResult] = useState<MarketEnvironmentContemporaneousStateMaterialization | null>(null);
  const [context, setContext] = useState<Awaited<ReturnType<typeof marketEnvironmentApi.getClaimContext>> | null>(null);

  const payload = contextRecord(context?.context_payload) as ClaimContextPayloadView;
  const claimPayload = contextRecord(payload.claim);
  const relevancePayload = contextRecord(payload.relevance);
  const marketContext = contextRecord(payload.market_context);
  const temporalEligibility = contextRecord(marketContext.temporal_eligibility);
  const reasons = contextArray(relevancePayload.reasons).filter((value): value is string => typeof value === "string");
  const limitations = contextArray(marketContext.limitations).filter((value): value is string => typeof value === "string");
  const selectedObservations = contextArray(marketContext.observations).map(contextRecord);
  const selectedStates = contextArray(marketContext.states).map(contextRecord);
  const selectedDimensions = context?.dimension_codes ?? [];
  const observationMetadataIncomplete = selectedObservations.some((observation) =>
    !observation.dimension_name || !observation.series_name || !observation.provider_name
  );
  const noEligibleObservations = context?.context_status === "NO_POINT_IN_TIME_ELIGIBLE_OBSERVATIONS";
  const statusGuidance = context?.context_status === "SCOPE_PERIOD_NOT_ESTABLISHED"
    ? "The canonical claim version does not provide both scope boundaries. The snapshot records that limitation; Market Environment will not invent or extend the period."
    : context?.context_status === "RELEVANCE_NOT_RESOLVED"
      ? "The versioned relevance policy did not select any market dimensions for this claim. Review the canonical claim type and scope inputs before changing the relevance methodology."
      : noEligibleObservations
        ? "No observation met the point-in-time eligibility requirements within this claim scope. The snapshot is persisted as a record of that evidence limitation, not as a failed materialization."
        : null;
  const hiddenProviderReferences = context
    ? hasHiddenMarketEnvironmentReference({
      relevance_basis: context.relevance_basis,
      context_payload: context.context_payload,
    })
    : false;

  const validate = () => {
    const claim = Number(claimId);
    const version = Number(versionNumber);
    if (!Number.isInteger(claim) || claim < 1) throw new Error("Enter a valid canonical claim ID.");
    if (!Number.isInteger(version) || version < 1) throw new Error("Version number must be a positive integer.");
    return { claim, version };
  };

  const clearResult = () => {
    setContext(null);
    setNotFound(false);
    setError("");
    setSuccess("");
    setStateMaterializationError("");
    setStateMaterializationResult(null);
  };

  const readContext = async () => {
    setBusy(true);
    setError("");
    setSuccess("");
    setNotFound(false);
    try {
      const { claim, version } = validate();
      const result = await marketEnvironmentApi.getClaimContext(workspaceId, claim, version);
      setContext(result);
    } catch (err) {
      const message = errorText(err);
      setContext(null);
      if (/No Market Environment context snapshot exists/i.test(message) || /\b404\b/.test(message)) {
        setNotFound(true);
      } else {
        setError(message);
      }
    } finally {
      setBusy(false);
    }
  };

  const materialize = async () => {
    setBusy(true);
    setError("");
    setSuccess("");
    setNotFound(false);
    try {
      const { claim, version } = validate();
      const result = await marketEnvironmentApi.materializeClaimContext(workspaceId, claim, version);
      setContext(result);
      setSuccess(`Snapshot ${result.snapshot_version} was committed for claim ${claim}, version ${version}.`);
    } catch (err) {
      setContext(null);
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const materializeCurrentStates = async () => {
    setStateMaterializationBusy(true);
    setStateMaterializationError("");
    setStateMaterializationResult(null);
    try {
      const { claim, version } = validate();
      const result = await marketEnvironmentApi.materializeContemporaneousClaimStates(workspaceId, claim, version);
      setStateMaterializationResult(result);
    } catch (err) {
      setStateMaterializationError(errorText(err));
    } finally {
      setStateMaterializationBusy(false);
    }
  };

  return (
    <div className="space-y-5">
      {error ? <ErrorNotice message={error} onDismiss={() => setError("")} /> : null}
      {success ? <SuccessMessage>{success}</SuccessMessage> : null}

      <div className="rounded-2xl border border-blue-200 bg-gradient-to-r from-blue-50/90 via-white to-slate-50 px-4 py-4 shadow-sm shadow-blue-950/[0.02] sm:px-5">
        <div className="flex items-start gap-3">
          <span className="mt-0.5 inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-blue-200 bg-white text-blue-700">
            <ShieldCheck className="h-4 w-4" />
          </span>
          <div className="min-w-0">
            <div className="text-sm font-semibold text-slate-900">Canonical claim scope is authoritative</div>
            <p className="mt-1 text-xs leading-5 text-slate-600">
              This operation resolves the claim and version from Claim Operations. Market Environment cannot replace, widen or reinterpret the claim scope. Materialization requires workspace operator or owner access; reading a stored snapshot requires workspace access.
            </p>
          </div>
        </div>
      </div>

      <Panel title="Claim version reference" description="Enter an existing canonical claim ID and version number from this workspace.">
        <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto_auto] sm:items-end">
          <div>
            <TextField
              label="Canonical claim ID"
              value={claimId}
              onChange={(value) => { setClaimId(value); clearResult(); }}
              placeholder="e.g. 58"
              type="number"
              min="1"
            />
            <p className="mt-1.5 text-[10px] leading-4 text-slate-500">Use the claim ID issued by Claim Operations.</p>
          </div>
          <div>
            <TextField
              label="Version number"
              value={versionNumber}
              onChange={(value) => { setVersionNumber(value); clearResult(); }}
              type="number"
              min="1"
            />
            <p className="mt-1.5 text-[10px] leading-4 text-slate-500">Snapshots are tied to one immutable claim version.</p>
          </div>
          <ActionButton variant="light" disabled={busy || !claimId} onClick={() => void readContext()}>
            <Search className="h-3.5 w-3.5" />{busy ? "Working…" : "Read snapshot"}
          </ActionButton>
          <ActionButton disabled={busy || !claimId} onClick={() => void materialize()}>
            <CalendarClock className="h-3.5 w-3.5" />{busy ? "Working…" : "Materialize snapshot"}
          </ActionButton>
        </div>
      </Panel>

      <Panel
        title="Contemporaneous environment states"
        description="Register this canonical market scope for daily dimension-state materialization."
      >
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="max-w-3xl text-xs leading-5 text-slate-600">
            Creates a state snapshot using the current UTC date and the claim's exact canonical scope. The scope is registered for daily materialization at 23:30 UTC, after the expected provider-collection window. Install the included Windows Task Scheduler helper to run the backend worker; registration alone does not start a background process. This operation never backdates a state: a snapshot generated after the claim-period end will not qualify as a reference for that earlier claim period.
          </div>
          <ActionButton variant="light" disabled={stateMaterializationBusy || !claimId} onClick={() => void materializeCurrentStates()}>
            <CalendarClock className="h-3.5 w-3.5" />{stateMaterializationBusy ? "Materializing states…" : "Materialize current states"}
          </ActionButton>
        </div>
        {stateMaterializationError ? <div className="mt-3"><ErrorNotice message={stateMaterializationError} onDismiss={() => setStateMaterializationError("")} /></div> : null}
        {stateMaterializationResult ? (
          <div className={`mt-3 rounded-xl border px-4 py-3 text-xs leading-5 ${stateMaterializationResult.status === "MATERIALIZED" || stateMaterializationResult.status === "ALREADY_MATERIALIZED" ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-amber-200 bg-amber-50 text-amber-950"}`}>
            <div className="font-semibold">
              {stateMaterializationResult.status === "MATERIALIZED" ? "Contemporaneous state snapshot created." : stateMaterializationResult.status === "ALREADY_MATERIALIZED" ? "A current-day state snapshot already exists for this scope." : "Scope materialization is not yet available."}
            </div>
            <div className="mt-1">Scope: {describeCanonicalMarketScope(stateMaterializationResult.scope_descriptor)} · As of: {contextDate(stateMaterializationResult.as_of_date, formatDateOnly)} · Generated: {contextTimestamp(stateMaterializationResult.generated_at, formatTimestamp)}</div>
            <div>State records: {stateMaterializationResult.state_record_count} · Daily profile: {stateMaterializationResult.daily_schedule_enabled ? `Registered · ${stateMaterializationResult.scheduled_time_utc ?? "23:30:00"} UTC · scheduler setup required` : "Not registered"}</div>
            {stateMaterializationResult.scope_mapping_summary ? <div>Scope mapping: {stateMaterializationResult.scope_mapping_summary.dimensions_with_applicable_series} of {stateMaterializationResult.scope_mapping_summary.dimensions_total} dimensions have applicable series · {stateMaterializationResult.scope_mapping_summary.applicable_series_total} series mapped.</div> : null}
            {stateMaterializationResult.eligible_for_claim_period ? (
              <p className="mt-1">The actual generation timestamp falls within this claim's period cutoff. Re-materialize Claim Context to resolve the new state references.</p>
            ) : (
              <p className="mt-1 font-medium">This snapshot was generated after the selected claim period ended. It is preserved for future claims and will not be inserted into this historical claim context.</p>
            )}
            {stateMaterializationResult.temporal_eligibility ? <div className="mt-1">Source-timed observations: {stateMaterializationResult.temporal_eligibility.eligible} · Unknown: {stateMaterializationResult.temporal_eligibility.unknown} · Future: {stateMaterializationResult.temporal_eligibility.future}</div> : null}
            {stateMaterializationResult.limitation ? <p className="mt-1">{stateMaterializationResult.limitation}</p> : null}
          </div>
        ) : null}
      </Panel>

      {notFound ? (
        <Panel title="No snapshot exists yet" description={`Claim ${claimId} · Version ${versionNumber}`}>
          <EmptyState
            title="No stored market context snapshot"
            description="The claim and version have not yet had a Market Environment context snapshot materialized. This is a normal first-use state, not an application failure. Materialize a snapshot to record the point-in-time context available under the claim's canonical scope."
            action={<ActionButton disabled={busy} onClick={() => void materialize()}><CalendarClock className="h-3.5 w-3.5" />Materialize this claim version</ActionButton>}
          />
        </Panel>
      ) : null}

      {context ? (
        <>
          {statusGuidance ? (
            <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs leading-5 text-amber-900">
              <div className="font-semibold">Snapshot recorded with a context limitation: {formatUiLabel(context.context_status)}.</div>
              <p className="mt-1">{statusGuidance}</p>
            </div>
          ) : null}

          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <MetricCard label="Snapshot version" value={context.snapshot_version} note={`Created ${formatTimestamp(context.created_at)}`} />
            <MetricCard label="Context status" value={<span className="text-base"><StatusPill value={context.context_status} /></span>} note={formatUiLabel(context.context_status)} tone={noEligibleObservations ? "amber" : "plain"} />
            <MetricCard label="Dimensions selected" value={selectedDimensions.length} note="Versioned relevance selection" />
            <MetricCard label="Eligible observations" value={Number(temporalEligibility.eligible ?? selectedObservations.length)} note={`${Number(temporalEligibility.unknown ?? 0)} unknown · ${Number(temporalEligibility.future ?? 0)} future`} tone={selectedObservations.length ? "emerald" : "amber"} />
          </div>

          <Panel
            title="Materialized claim market context"
            description={`Claim ${context.claim_id} · Version ${context.version_number} · ${contextDate(context.scope_period_start, formatDateOnly)} to ${contextDate(context.scope_period_end, formatDateOnly)}`}
          >
            <div className="grid gap-4 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1.9fr)]">
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
                <div className="text-[10px] font-bold uppercase tracking-[0.13em] text-slate-500">Canonical claim</div>
                <div className="mt-2 text-sm font-semibold text-slate-950">{contextText(claimPayload.claim_name, `Claim ${context.claim_id}`)}</div>
                <div className="mt-1 text-xs text-slate-500">{formatUiLabel(claimPayload.claim_type)} · {context.market_scope_code === "GLOBAL" ? "Global market scope" : formatUiLabel(context.market_scope_code)}</div>
                {typeof claimPayload.question === "string" && claimPayload.question.trim() ? <p className="mt-3 text-xs leading-5 text-slate-700">{claimPayload.question}</p> : null}
                <div className="mt-3 grid grid-cols-2 gap-2 border-t border-slate-200 pt-3">
                  <div><div className="text-[9px] font-bold uppercase tracking-[0.1em] text-slate-400">Scope start</div><div className="mt-1 text-xs font-semibold text-slate-800">{contextDate(context.scope_period_start, formatDateOnly)}</div></div>
                  <div><div className="text-[9px] font-bold uppercase tracking-[0.1em] text-slate-400">Scope end</div><div className="mt-1 text-xs font-semibold text-slate-800">{contextDate(context.scope_period_end, formatDateOnly)}</div></div>
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-[10px] font-bold uppercase tracking-[0.13em] text-slate-500">Selected market dimensions</div>
                  <span className="text-[10px] font-semibold text-slate-500">{selectedDimensions.length} selected</span>
                </div>
                {selectedDimensions.length ? (
                  <div className="mt-3 flex flex-wrap gap-2">
                    {selectedDimensions.map((code) => <span key={code} className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-[10px] font-semibold text-slate-700">{formatUiLabel(code)}</span>)}
                  </div>
                ) : <p className="mt-3 text-xs text-slate-500">No market dimensions were selected for this claim version.</p>}
                <div className="mt-4 border-t border-slate-100 pt-3">
                  <div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Selection methodology</div>
                  <div className="mt-1 text-xs font-semibold text-slate-800">{contextText(relevancePayload.relevance_methodology)}</div>
                  {reasons.length ? <ul className="mt-2 space-y-1.5">{reasons.map((reason, index) => <li key={`${index}-${reason}`} className="flex gap-2 text-xs leading-5 text-slate-600"><span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-slate-400" />{humanizeContextReason(reason)}</li>)}</ul> : null}
                </div>
              </div>
            </div>

            <div className="mt-4 grid gap-3 sm:grid-cols-3">
              <MetricCard label="Eligible observations" value={Number(temporalEligibility.eligible ?? selectedObservations.length)} note="Source-timed within claim scope" />
              <MetricCard label="Unknown timing" value={Number(temporalEligibility.unknown ?? 0)} note="Excluded from point-in-time selection" tone="amber" />
              <MetricCard label="Future evidence" value={Number(temporalEligibility.future ?? 0)} note="Not available by scope end" />
            </div>

            {observationMetadataIncomplete && selectedObservations.length ? (
              <div className="mt-5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs leading-5 text-amber-900">
                <div className="font-semibold">Some observation references predate expanded source and dimension identity.</div>
                <p className="mt-1">This stored snapshot has not been rewritten. Materialize a new snapshot version to capture the dimension, series and provider labels for each selected observation.</p>
              </div>
            ) : null}

            <div className="mt-5 grid gap-4 lg:grid-cols-2">
              <section className="min-w-0 rounded-xl border border-slate-200 p-4">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <h4 className="text-sm font-semibold text-slate-900">Selected observations</h4>
                    <p className="mt-0.5 text-xs text-slate-500">Dimension, series, provider and source-time lineage for each eligible record.</p>
                  </div>
                  <span className="shrink-0 text-xs font-medium text-slate-500">{selectedObservations.length.toLocaleString()} references</span>
                </div>
                {hiddenProviderReferences ? (
                  <p className="mt-3 rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-xs leading-5 text-slate-600">Provider-linked detail is restricted by the current visibility policy.</p>
                ) : selectedObservations.length ? (
                  <div className="mt-3 max-h-[34rem] overflow-y-auto overflow-x-hidden rounded-lg border border-slate-200">
                    <table className="w-full table-fixed text-left">
                      <thead className="sticky top-0 z-10 bg-slate-50 shadow-[0_1px_0_0_rgba(148,163,184,0.35)]">
                        <tr>
                          <th className="w-[35%] px-3 py-3 text-[10px] font-bold uppercase tracking-[0.1em] text-slate-600">Dimension and series</th>
                          <th className="w-[19%] px-2 py-3 text-[10px] font-bold uppercase tracking-[0.1em] text-slate-600">Reference period</th>
                          <th className="w-[17%] px-2 py-3 text-[10px] font-bold uppercase tracking-[0.1em] text-slate-600">Value</th>
                          <th className="w-[29%] px-3 py-3 text-[10px] font-bold uppercase tracking-[0.1em] text-slate-600">Source timing</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-200 bg-white">
                        {selectedObservations.map((observation, index) => {
                          const dimensionName = contextText(
                            observation.dimension_name,
                            observation.dimension_code ? formatUiLabel(observation.dimension_code) : "Dimension not captured",
                          );
                          const seriesName = contextText(
                            observation.series_name,
                            observation.series_code ? formatUiLabel(observation.series_code) : "Series identity not captured",
                          );
                          const providerName = contextText(
                            observation.provider_name,
                            observation.provider_code ? formatUiLabel(observation.provider_code) : "Provider not captured",
                          );
                          const periodStart = contextDate(observation.period, formatDateOnly);
                          const periodEnd = observation.period_end && observation.period_end !== observation.period
                            ? contextDate(observation.period_end, formatDateOnly)
                            : null;
                          const vintage = observation.vintage_date ? contextDate(observation.vintage_date, formatDateOnly) : null;
                          const released = observation.released_at ? contextTimestamp(observation.released_at, formatTimestamp) : null;
                          const linkedRelease = observation.release_published_at
                            ? `Linked release published ${contextTimestamp(observation.release_published_at, formatTimestamp)}`
                            : observation.release_vintage_date
                              ? `Linked release vintage ${contextDate(observation.release_vintage_date, formatDateOnly)}`
                              : null;
                          return (
                            <tr key={String(observation.observation_id ?? index)} className="align-top transition-colors hover:bg-slate-50/80">
                              <td className="break-words px-3 py-3">
                                <div className="text-xs font-semibold leading-5 text-slate-900">{dimensionName}</div>
                                <div className="mt-1 text-xs font-medium leading-5 text-slate-800">{seriesName}</div>
                                <div className="mt-1 text-[11px] leading-4 text-slate-600">{providerName}</div>
                                {observation.dataset_name ? <div className="mt-0.5 text-[10px] leading-4 text-slate-500">Dataset: {contextText(observation.dataset_name)}</div> : null}
                                <div className="mt-1 break-all text-[10px] leading-4 text-slate-500">
                                  {observation.series_code ? `${formatUiLabel(observation.series_code)} · ` : ""}
                                  {observation.frequency ? `${formatUiLabel(observation.frequency)} · ` : ""}
                                  Observation {String(observation.observation_id ?? index + 1)}
                                </div>
                              </td>
                              <td className="break-words px-2 py-3 text-xs leading-5 text-slate-700">
                                <div>{periodStart}</div>
                                {periodEnd ? <div className="mt-0.5 text-slate-500">Through {periodEnd}</div> : null}
                              </td>
                              <td className="break-words px-2 py-3">
                                <div className="text-xs font-semibold tabular-nums text-slate-950">{formatObservationValue(observation.value)}</div>
                                <div className="mt-1 text-[11px] leading-4 text-slate-600">{contextText(observation.unit, "Unit not supplied")}</div>
                                {observation.revision_number !== null && observation.revision_number !== undefined ? <div className="mt-1 text-[10px] text-slate-500">Revision {String(observation.revision_number)}</div> : null}
                              </td>
                              <td className="break-words px-3 py-3 text-[11px] leading-5 text-slate-600">
                                <div className="font-semibold text-slate-800">{formatUiLabel(observation.temporal_availability_basis ?? "UNKNOWN")}</div>
                                {vintage ? <div className="mt-1">Source vintage: {vintage}</div> : null}
                                {released ? <div className="mt-1">Released: {released}</div> : null}
                                {!released && !linkedRelease ? <div className="mt-1 text-slate-500">Release timestamp not supplied</div> : null}
                                {linkedRelease ? <div className="mt-1">{linkedRelease}</div> : null}
                                {observation.release_name ? <div className="mt-1 text-slate-500">{contextText(observation.release_name)}</div> : null}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <div className="mt-3 rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-xs leading-5 text-slate-600">No source-timed observations qualified for the claim period. Unknown-timing and future records remain excluded.</div>
                )}
              </section>

              <section className="min-w-0 rounded-xl border border-slate-200 p-4">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <h4 className="text-sm font-semibold text-slate-900">Environment state references</h4>
                    <p className="mt-0.5 text-xs text-slate-500">Precomputed dimension states generated by the claim-period cutoff.</p>
                  </div>
                  <span className="shrink-0 text-xs font-medium text-slate-500">{selectedStates.length.toLocaleString()} references</span>
                </div>
                <div className="mt-3 max-h-[34rem] overflow-y-auto overflow-x-hidden rounded-lg border border-slate-200">
                  <table className="w-full table-fixed text-left">
                    <thead className="sticky top-0 z-10 bg-slate-50 shadow-[0_1px_0_0_rgba(148,163,184,0.35)]">
                      <tr>
                        <th className="w-[34%] px-3 py-3 text-[10px] font-bold uppercase tracking-[0.1em] text-slate-600">Dimension</th>
                        <th className="w-[24%] px-2 py-3 text-[10px] font-bold uppercase tracking-[0.1em] text-slate-600">State</th>
                        <th className="w-[20%] px-2 py-3 text-[10px] font-bold uppercase tracking-[0.1em] text-slate-600">Direction</th>
                        <th className="w-[22%] px-3 py-3 text-[10px] font-bold uppercase tracking-[0.1em] text-slate-600">As of</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200 bg-white">
                      {selectedStates.length ? selectedStates.map((state, index) => (
                        <tr key={String(state.id ?? index)} className="align-top hover:bg-slate-50/80">
                          <td className="break-words px-3 py-3 text-xs font-semibold leading-5 text-slate-800">{contextText(state.dimension_name, formatUiLabel(state.dimension_code))}</td>
                          <td className="break-words px-2 py-3 text-xs leading-5 text-slate-700">{formatUiLabel(state.state_label)}</td>
                          <td className="break-words px-2 py-3 text-xs leading-5 text-slate-700">{formatUiLabel(state.directional_state)}</td>
                          <td className="break-words px-3 py-3 text-xs leading-5 text-slate-700">
                            <div>{contextDate(state.as_of_date, formatDateOnly)}</div>
                            {state.methodology_version ? <div className="mt-1 text-[10px] text-slate-500">{contextText(state.methodology_version)}</div> : null}
                          </td>
                        </tr>
                      )) : (
                        <tr>
                          <td colSpan={4} className="px-4 py-5 text-xs leading-5 text-slate-600">
                            <div className="font-semibold text-slate-800">No qualifying environment-state references.</div>
                            <p className="mt-1">No precomputed state met both the as-of date and generation-time cutoff for this claim period. Eligible market observations above remain independently available.</p>
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </section>
            </div>

            {limitations.length ? (
              <div className="mt-5 rounded-xl border border-slate-200 bg-slate-50/70 p-4">
                <div className="text-[10px] font-bold uppercase tracking-[0.13em] text-slate-500">Methodology and evidence limitations</div>
                <ul className="mt-2 space-y-1.5">{limitations.map((limitation, index) => <li key={`${index}-${limitation}`} className="flex gap-2 text-xs leading-5 text-slate-600"><span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-slate-400" />{humanizeContextReason(limitation)}</li>)}</ul>
              </div>
            ) : null}

            {hiddenProviderReferences ? <div className="mt-4"><InfoNotice>Some provider-linked references are not displayed under the current Market Environment visibility policy. The canonical snapshot, hash and backend records remain unchanged.</InfoNotice></div> : null}

            <details className="mt-5 rounded-xl border border-slate-200 bg-white">
              <summary className="cursor-pointer px-4 py-3 text-xs font-semibold text-slate-700">Inspect snapshot integrity and canonical payload</summary>
              <div className="space-y-3 border-t border-slate-100 p-4">
                <div className="grid gap-3 sm:grid-cols-3">
                  <div><div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Snapshot record ID</div><div className="mt-1 break-all font-mono text-[10px] text-slate-700">{context.id}</div></div>
                  <div><div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Created</div><div className="mt-1 text-xs text-slate-700">{formatTimestamp(context.created_at)}</div></div>
                  <div><div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Snapshot hash</div><div className="mt-1 break-all font-mono text-[10px] text-slate-700">{context.snapshot_hash}</div></div>
                </div>
                <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-slate-950 p-4 text-[10px] leading-5 text-slate-100">{JSON.stringify(context.context_payload, null, 2)}</pre>
              </div>
            </details>
          </Panel>
        </>
      ) : null}
    </div>
  );
}

const DEFAULT_RELEASE_PAGE_SIZE = 25;
const RELEASE_PAGE_SIZES = [10, 25, 50, 100];

type ReleaseFilters = Omit<MarketEnvironmentReleaseQuery, "limit" | "offset" | "exclude_source_ids">;

function formatReleaseDate(
  value: string | null | undefined,
  formatDateOnly: (value?: string | null, fallback?: string) => string,
): string {
  if (!value) return "Not supplied by source";
  return formatDateOnly(value.slice(0, 10), "Date unavailable");
}

function releaseNameBasis(release: MarketEnvironmentRelease): string {
  const basis = String(release.release_metadata?.release_name_basis ?? "").toUpperCase();
  if (basis.startsWith("DERIVED_")) return "Derived display identity";
  return release.release_name ? "Provider or registered title" : "Title not supplied";
}

function releasePeriodBasis(release: MarketEnvironmentRelease): string {
  const basis = String(release.release_metadata?.reference_period_basis ?? "").toUpperCase();
  if (basis === "OBSERVATION_COVERAGE_FOR_SOURCE_VINTAGE") return "Observation coverage for source vintage";
  if (basis === "OBSERVATION_COVERAGE_FOR_SOURCE_QUERY") return "Observation coverage for source query";
  if (basis === "SOURCE_OBSERVATION_PERIOD" || basis === "ASSOCIATED_SOURCE_OBSERVATION_PERIOD") return "Source observation period";
  return "Basis not recorded";
}

const DEFAULT_OBSERVATION_PAGE_SIZE = 10;
const OBSERVATION_PAGE_SIZES = [10, 25, 50, 100];

type ObservationQueryFilters = {
  series_id?: string;
  dimension_code?: string;
  start_date?: string;
  end_date?: string;
};



const SERIES_CODE_ACRONYMS = new Set([
  "US", "UST", "ECB", "USD", "EUR", "EIA", "WTI", "OFR", "BIS", "BLS", "BEA",
  "FRED", "NYFED", "DVP", "NFC", "GDP", "CPI", "PCE", "FX", "SOFR", "EFFR",
  "GT30", "FEDFUNDS", "DFF", "DGS10", "DGS2", "DFII10", "CPIAUCSL", "PCEPI", "GDPC1",
  "UNRATE", "NFCI", "DTWEXBGS", "DEXUSEU", "T10YIE", "T10Y2Y", "STLFSI4",
  "RWTC", "API", "VIX",
]);

/** Display catalog identifiers as readable labels without changing canonical values. */
function formatSeriesIdentifier(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Identifier not reported";
  const raw = String(value).trim();
  if (!raw) return "Identifier not reported";
  if (/^[0-9a-f]{8}-[0-9a-f-]{27,}$/i.test(raw)) return "Catalog identifier unavailable";
  return raw
    .split(/[_\s-]+/)
    .filter(Boolean)
    .map((part) => {
      const upper = part.toUpperCase();
      if (SERIES_CODE_ACRONYMS.has(upper)) return upper;
      const numericSuffix = part.match(/^(\d+)([A-Za-z]+)$/);
      if (numericSuffix) return `${numericSuffix[1]}${numericSuffix[2].toUpperCase()}`;
      return part.charAt(0).toUpperCase() + part.slice(1).toLowerCase();
    })
    .join(" ");
}

function observationAvailabilityLabel(value: unknown): string {
  switch (String(value ?? "UNKNOWN").trim().toUpperCase()) {
    case "SOURCE_VINTAGE": return "Source vintage";
    case "SOURCE_RELEASE_TIMESTAMP": return "Source release timestamp";
    case "OBSERVATION_DATE_ONLY": return "Observation date only";
    case "UNKNOWN": return "Unknown";
    default: return formatUiLabel(value);
  }
}

function observationAvailabilityTone(value: unknown): string {
  const basis = String(value ?? "UNKNOWN").trim().toUpperCase();
  if (basis === "SOURCE_VINTAGE" || basis === "SOURCE_RELEASE_TIMESTAMP") {
    return "border-emerald-200 bg-emerald-50 text-emerald-800";
  }
  if (basis === "OBSERVATION_DATE_ONLY") {
    return "border-amber-200 bg-amber-50 text-amber-800";
  }
  return "border-slate-200 bg-slate-100 text-slate-700";
}

function ObservationTable({
  rows,
  series,
  datasets,
  sources,
}: {
  rows: MarketEnvironmentObservation[];
  series: MarketEnvironmentSeries[];
  datasets: MarketEnvironmentDataset[];
  sources: MarketEnvironmentSource[];
}) {
  const { formatTimestamp } = useMarketEnvironmentRegionalTime();
  return (
    <div className="w-full">
      {rows.length === 0 ? (
        <EmptyState title="No current observations" description="No current source records match the selected dimension, series and observation-period filters." />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full table-fixed border-separate border-spacing-0 text-left">
            <colgroup>
              <col className="w-[9%]" />
              <col className="w-[22%]" />
              <col className="w-[9%]" />
              <col className="w-[9%]" />
              <col className="w-[8%]" />
              <col className="w-[8%]" />
              <col className="w-[15%]" />
              <col className="w-[6%]" />
              <col className="w-[14%]" />
            </colgroup>
            <thead>
              <tr>
                {["Observation period", "Series and source", "Normalized value", "Raw value", "Unit", "Vintage", "Temporal availability", "Revision", "Ingested at"].map((label) => (
                  <th key={label} className="border-b border-slate-300 bg-slate-50/80 px-2.5 py-3 text-[10px] font-bold uppercase tracking-[0.11em] text-slate-700">{label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((observation) => {
                const seriesRow = series.find((candidate) => candidate.id === observation.series_id);
                const dataset = datasets.find((candidate) => candidate.id === seriesRow?.dataset_id);
                const source = sources.find((candidate) => candidate.id === dataset?.source_id);
                const sourceTiming = observation.released_at
                  ? `Source release ${formatTimestamp(observation.released_at)}`
                  : observation.vintage_date
                    ? `Source vintage ${observation.vintage_date}`
                    : observation.observed_at
                      ? `Source observation time ${formatTimestamp(observation.observed_at)}`
                      : "No source release or vintage timestamp supplied";
                const ingestedTitle = observation.ingested_at
                  ? `TTL received at ${formatTimestamp(observation.ingested_at)} (workspace time)`
                  : undefined;
                return (
                  <tr key={observation.id} className="even:bg-slate-50/60 transition-colors hover:bg-blue-50/60">
                    <td className="border-b border-slate-200 px-2.5 py-3 align-top text-[12px] font-semibold tabular-nums text-slate-800">
                      <div>{observation.observation_period_start}</div>
                      {observation.observation_period_end && observation.observation_period_end !== observation.observation_period_start ? (
                        <div className="mt-1 text-[10px] font-medium text-slate-600">to {observation.observation_period_end}</div>
                      ) : null}
                    </td>
                    <td className="border-b border-slate-200 px-2.5 py-3 align-top">
                      <div className="break-words text-[12px] font-semibold leading-5 text-slate-950">{seriesRow?.series_name ?? "Series not present in catalog"}</div>
                      <div className="mt-1 break-words text-[10px] font-semibold tracking-[0.01em] text-slate-700">{formatSeriesIdentifier(seriesRow?.series_code ?? "")}</div>
                      <div className="mt-1.5 break-words text-[11px] leading-4 text-slate-700">{seriesRow?.producer_authority ?? source?.source_name ?? "Producer authority not reported"}</div>
                    </td>
                    <td className="border-b border-slate-200 px-2.5 py-3 align-top text-[12px] font-semibold tabular-nums text-slate-950" title={observation.normalized_value ?? undefined}>
                      {formatObservationValue(observation.normalized_value)}
                    </td>
                    <td className="border-b border-slate-200 px-2.5 py-3 align-top text-[12px] font-medium tabular-nums text-slate-800" title={observation.raw_value ?? undefined}>
                      {formatObservationValue(observation.raw_value)}
                    </td>
                    <td className="border-b border-slate-200 px-2.5 py-3 align-top text-[11px] font-medium leading-5 text-slate-800">{observation.unit || "Not reported"}</td>
                    <td className="border-b border-slate-200 px-2.5 py-3 align-top text-[11px] font-medium tabular-nums text-slate-800">{observation.vintage_date || "Not supplied"}</td>
                    <td className="border-b border-slate-200 px-2.5 py-3 align-top">
                      <span className={`inline-flex max-w-full rounded-full border px-2 py-1 text-[9px] font-semibold leading-3 ${observationAvailabilityTone(observation.temporal_availability_basis)}`}>
                        {observationAvailabilityLabel(observation.temporal_availability_basis)}
                      </span>
                      <div className="mt-1.5 break-words text-[10px] font-medium leading-4 text-slate-700">{sourceTiming}</div>
                    </td>
                    <td className="border-b border-slate-200 px-2.5 py-3 align-top text-[12px] font-semibold tabular-nums text-slate-800">{observation.revision_number}</td>
                    <td className="border-b border-slate-200 px-2.5 py-3 align-top text-[11px] font-medium leading-5 text-slate-800" title={ingestedTitle}>
                      {formatTimestamp(observation.ingested_at)}
                      <div className="mt-1 text-[10px] font-semibold text-slate-600">Workspace time</div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}


function auditEventFamily(eventType: string): string {
  const token = String(eventType ?? "").trim().toUpperCase();
  if (token.startsWith("ACQUISITION_")) return "Acquisition";
  if (token.startsWith("CLAIM_MARKET_CONTEXT_") || token.startsWith("CLAIM_CONTEXT_")) return "Claim Context";
  if (token.startsWith("ENVIRONMENT_STATE_") || token.startsWith("STATE_SCOPE_")) return "Dimension States";
  if (token.startsWith("INDICATOR_") || token.startsWith("ANALYTICS_")) return "Analytics";
  if (token.startsWith("CONNECTOR_")) return "Connector Governance";
  if (token.startsWith("SOURCE_") || token.startsWith("DATASET_") || token.startsWith("SERIES_")) return "Registry Governance";
  return "Other";
}

function auditEventOutcome(eventType: string): { label: string; tone: string } {
  const token = String(eventType ?? "").trim().toUpperCase();
  if (/(^|_)(FAILED|FAILURE|ERROR|REJECTED|BLOCKED)(_|$)/.test(token)) {
    return { label: "Exception", tone: "border-rose-200 bg-rose-50 text-rose-700" };
  }
  if (/(^|_)(SUCCEEDED|SUCCESS|COMPLETED|CREATED|MATERIALIZED|RECOMPUTED)(_|$)/.test(token)) {
    return { label: "Completed", tone: "border-emerald-200 bg-emerald-50 text-emerald-700" };
  }
  if (token.includes("REQUESTED")) {
    return { label: "Requested", tone: "border-amber-200 bg-amber-50 text-amber-800" };
  }
  if (token.includes("UPDATED") || token.includes("CHANGED") || token.includes("REVISED")) {
    return { label: "Changed", tone: "border-blue-200 bg-blue-50 text-blue-800" };
  }
  return { label: "Recorded", tone: "border-slate-200 bg-slate-50 text-slate-700" };
}

function auditWorkspaceDateKey(value: string, timezone: string): string {
  const timestampShape = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(value);
  const hasExplicitZone = /(?:Z|[+-]\d{2}:?\d{2}|\s+EAT|\s+UTC|\s+GMT[+-]\d{1,2})$/i.test(value);
  if (timestampShape && !hasExplicitZone) return value.slice(0, 10);
  const normalized = value
    .replace(/\s+EAT(?:\s*\(UTC\+03:00\))?$/i, "+03:00")
    .replace(/\s+UTC$/i, "+00:00")
    .replace(/\s+GMT([+-])(\d{1,2})(?::?(\d{2}))?$/i, (_match, sign: string, hours: string, minutes?: string) => `${sign}${hours.padStart(2, "0")}:${(minutes ?? "00").padStart(2, "0")}`);
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return "";
  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      calendar: "gregory",
      timeZone: timezone || "UTC",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).formatToParts(date);
    const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
    return `${part("year")}-${part("month")}-${part("day")}`;
  } catch {
    return date.toISOString().slice(0, 10);
  }
}

function safeAuditPayload(value: unknown, key = "", depth = 0): unknown {
  if (/(secret|password|token|api[_-]?key|authorization|credential[_-]?value)/i.test(key)) return "[REDACTED]";
  if (depth > 6) return "[Nested detail omitted]";
  if (Array.isArray(value)) return value.slice(0, 100).map((item) => safeAuditPayload(item, key, depth + 1));
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([childKey, childValue]) => [
      childKey, safeAuditPayload(childValue, childKey, depth + 1),
    ]));
  }
  return value;
}

function isAuditTimestampValue(key: string, value: unknown): value is string {
  if (typeof value !== "string" || !/(?:_at|_timestamp|_datetime)$/i.test(key)) return false;
  // Date-only fields (for example as_of_date) remain calendar dates; only
  // timestamp-shaped values are converted to the current workspace timezone.
  return /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(value) && !Number.isNaN(Date.parse(value));
}

function auditPayloadDisplayValue(
  value: unknown,
  formatTimestamp: (value?: string | Date | null) => string,
  key = "",
  depth = 0,
): unknown {
  if (depth > 6) return "[Nested detail omitted]";
  if (value === null || value === undefined || value === "") return "Not reported";
  if (isAuditTimestampValue(key, value)) return formatTimestamp(value);
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (Array.isArray(value)) return value.length
    ? value.slice(0, 100).map((item) => auditPayloadDisplayValue(item, formatTimestamp, key, depth + 1))
    : "None";
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([childKey, childValue]) => [
      childKey,
      auditPayloadDisplayValue(childValue, formatTimestamp, childKey, depth + 1),
    ]));
  }
  const text = String(value);
  return /^[A-Z][A-Z0-9]*(?:[_-][A-Z0-9]+)+$/.test(text) ? formatUiLabel(text) : text;
}

function auditPayloadDisplay(
  value: unknown,
  key: string,
  formatTimestamp: (value?: string | Date | null) => string,
): string {
  const displayValue = auditPayloadDisplayValue(value, formatTimestamp, key);
  return typeof displayValue === "string" ? displayValue : JSON.stringify(displayValue, null, 2);
}

function AuditEventDetailPanel({ event, formatTimestamp }: {
  event: MarketEnvironmentAuditEvent;
  formatTimestamp: (value?: string | Date | null) => string;
}) {
  const payload = (safeAuditPayload(event.event_payload ?? {}) || {}) as Record<string, unknown>;
  const entries = Object.entries(payload);
  return (
    <div className="space-y-4 rounded-xl border border-indigo-200 bg-gradient-to-r from-indigo-50/70 via-white to-white p-4 md:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-indigo-800">Audit record detail</div>
          <div className="mt-1 text-sm font-semibold text-slate-950">{formatUiLabel(event.event_type)}</div>
          <p className="mt-1 text-xs leading-5 text-slate-600">Original event identity and persisted payload. Sensitive-key values are masked in this display only.</p>
        </div>
        <span className="rounded-full border border-indigo-200 bg-white px-2.5 py-1 text-[10px] font-semibold text-indigo-800">Persisted record · #{event.id}</span>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[
          ["Event record ID", String(event.id)],
          ["Entity type", formatUiLabel(event.entity_type)],
          ["Entity identifier", String(event.entity_id)],
          ["Actor", event.actor_user_id == null ? "System / service" : `User ${event.actor_user_id}`],
        ].map(([label, value]) => (
          <div key={label} className="min-w-0 rounded-lg border border-slate-200 bg-white p-3">
            <div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-600">{label}</div>
            <div className="mt-1.5 break-all text-xs font-medium leading-5 text-slate-900">{value}</div>
          </div>
        ))}
      </div>
      <div>
        <div className="mb-2 flex items-center justify-between gap-2">
          <div className="text-[10px] font-bold uppercase tracking-[0.13em] text-slate-700">Event payload fields</div>
          <span className="text-[10px] text-slate-500">{entries.length} fields</span>
        </div>
        {entries.length ? (
          <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {entries.map(([key, value]) => (
              <div key={key} className="min-w-0 rounded-lg border border-slate-200 bg-white p-3">
                <div className="text-[9px] font-bold uppercase tracking-[0.1em] text-slate-600">{formatUiLabel(key)}</div>
                <div className="mt-1.5 break-words whitespace-pre-wrap text-xs leading-5 text-slate-800" title={isAuditTimestampValue(key, value) ? value : undefined}>{auditPayloadDisplay(value, key, formatTimestamp)}</div>
                {isAuditTimestampValue(key, value) ? <div className="mt-1 text-[10px] font-medium text-slate-500">Workspace time · original UTC retained in structured payload</div> : null}
              </div>
            ))}
          </div>
        ) : (
          <div className="rounded-lg border border-dashed border-slate-300 bg-white px-3 py-4 text-xs text-slate-600">This event has no additional payload fields.</div>
        )}
      </div>
      <details className="overflow-hidden rounded-lg border border-slate-300 bg-white">
        <summary className="cursor-pointer px-3 py-2.5 text-xs font-semibold text-blue-800 hover:bg-blue-50">Inspect structured payload</summary>
        <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words border-t border-slate-200 bg-slate-950 px-4 py-3 font-mono text-[11px] leading-5 text-slate-100">{JSON.stringify(payload, null, 2)}</pre>
      </details>
    </div>
  );
}

function AuditEventsView({ events }: { events: MarketEnvironmentAuditEvent[] }) {
  const { formatTimestamp, preferences } = useMarketEnvironmentRegionalTime();
  const [search, setSearch] = useState("");
  const [familyFilter, setFamilyFilter] = useState("all");
  const [entityFilter, setEntityFilter] = useState("all");
  const [outcomeFilter, setOutcomeFilter] = useState("all");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [pageSize, setPageSize] = useState(50);
  const [page, setPage] = useState(0);
  const [expandedEventId, setExpandedEventId] = useState<string | null>(null);

  const entityOptions = useMemo(() => Array.from(new Set(events.map((event) => String(event.entity_type ?? "").trim()).filter(Boolean))).sort(), [events]);
  const filteredEvents = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return [...events]
      .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())
      .filter((event) => {
        const family = auditEventFamily(event.event_type);
        const outcome = auditEventOutcome(event.event_type);
        const eventDate = auditWorkspaceDateKey(event.created_at, preferences.timezone);
        if (familyFilter !== "all" && family !== familyFilter) return false;
        if (entityFilter !== "all" && String(event.entity_type ?? "") !== entityFilter) return false;
        if (outcomeFilter !== "all" && outcome.label !== outcomeFilter) return false;
        if (dateFrom && (!eventDate || eventDate < dateFrom)) return false;
        if (dateTo && (!eventDate || eventDate > dateTo)) return false;
        if (!needle) return true;
        const searchable = [
          event.event_type, formatUiLabel(event.event_type), event.entity_type, formatUiLabel(event.entity_type),
          event.entity_id, event.actor_user_id == null ? "system service" : `user ${event.actor_user_id}`,
          JSON.stringify(safeAuditPayload(event.event_payload ?? {})),
        ].join(" ").toLowerCase();
        return searchable.includes(needle);
      });
  }, [events, search, familyFilter, entityFilter, outcomeFilter, dateFrom, dateTo, preferences.timezone]);

  const exceptionCount = events.filter((event) => auditEventOutcome(event.event_type).label === "Exception").length;
  const uniqueEntities = new Set(events.map((event) => `${event.entity_type}:${event.entity_id}`)).size;
  const familyCount = new Set(events.map((event) => auditEventFamily(event.event_type))).size;
  const pageCount = Math.max(1, Math.ceil(filteredEvents.length / pageSize));
  const safePage = Math.min(page, pageCount - 1);
  const pageEvents = filteredEvents.slice(safePage * pageSize, (safePage + 1) * pageSize);
  const from = filteredEvents.length ? safePage * pageSize + 1 : 0;
  const to = Math.min((safePage + 1) * pageSize, filteredEvents.length);
  const hasActiveFilters = Boolean(search || familyFilter !== "all" || entityFilter !== "all" || outcomeFilter !== "all" || dateFrom || dateTo);

  const clearFilters = () => {
    setSearch(""); setFamilyFilter("all"); setEntityFilter("all"); setOutcomeFilter("all");
    setDateFrom(""); setDateTo(""); setPage(0); setExpandedEventId(null);
  };

  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="Loaded audit events" value={events.length} note="Latest records returned by the workspace audit API" tone="blue" />
        <MetricCard label="Recorded exceptions" value={exceptionCount} note="Failure, rejection or blocked events in this register" tone={exceptionCount ? "amber" : "emerald"} />
        <MetricCard label="Entities affected" value={uniqueEntities} note="Distinct entity type and identifier pairs" tone="indigo" />
        <MetricCard label="Event categories" value={familyCount} note="Operational governance families represented" tone="violet" />
      </div>

      <Panel title="Find and filter audit events" description="Search the latest events by action, entity, actor or payload. Filters apply to the records loaded for this workspace.">
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-[1.6fr_1fr_1fr_1fr_1fr_1fr] xl:items-end">
          <label className="block min-w-0">
            <span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.12em] text-slate-600">Search audit records</span>
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
              <input value={search} onChange={(event) => { setSearch(event.target.value); setPage(0); }} placeholder="Event, entity ID, actor or payload" className="min-h-10 w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 outline-none placeholder:text-slate-400 focus:border-blue-500 focus:ring-2 focus:ring-blue-100" />
            </div>
          </label>
          <label className="block min-w-0">
            <span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.12em] text-slate-600">Event category</span>
            <select value={familyFilter} onChange={(event) => { setFamilyFilter(event.target.value); setPage(0); }} className="min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100">
              <option value="all">All categories</option>
              { ["Acquisition", "Claim Context", "Dimension States", "Analytics", "Connector Governance", "Registry Governance", "Other"].map((value) => <option key={value} value={value}>{value}</option>) }
            </select>
          </label>
          <label className="block min-w-0">
            <span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.12em] text-slate-600">Entity type</span>
            <select value={entityFilter} onChange={(event) => { setEntityFilter(event.target.value); setPage(0); }} className="min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100">
              <option value="all">All entity types</option>
              {entityOptions.map((value) => <option key={value} value={value}>{formatUiLabel(value)}</option>)}
            </select>
          </label>
          <label className="block min-w-0">
            <span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.12em] text-slate-600">Event outcome</span>
            <select value={outcomeFilter} onChange={(event) => { setOutcomeFilter(event.target.value); setPage(0); }} className="min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100">
              <option value="all">All outcomes</option><option value="Exception">Exceptions</option><option value="Completed">Completed</option><option value="Requested">Requests</option><option value="Changed">Changes</option><option value="Recorded">Other records</option>
            </select>
          </label>
          <label className="block min-w-0">
            <span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.12em] text-slate-600">Created from</span>
            <input type="date" value={dateFrom} onChange={(event) => { setDateFrom(event.target.value); setPage(0); }} className="min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100" />
          </label>
          <label className="block min-w-0">
            <span className="mb-1.5 block text-[10px] font-bold uppercase tracking-[0.12em] text-slate-600">Created to</span>
            <input type="date" min={dateFrom || undefined} value={dateTo} onChange={(event) => { setDateTo(event.target.value); setPage(0); }} className="min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100" />
          </label>
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-3">
          <p className="text-xs leading-5 text-slate-600">Times are displayed in the current workspace timezone. Original UTC timestamps remain in the persisted audit record.</p>
          <button type="button" onClick={clearFilters} disabled={!hasActiveFilters} className="text-xs font-semibold text-blue-800 hover:text-blue-950 disabled:cursor-not-allowed disabled:text-slate-400">Clear filters</button>
        </div>
      </Panel>

      <Panel title="Workspace audit register" description="Newest events first. Select a record to inspect its full identity and structured payload. Sensitive-key values are masked in this view." action={
        <label className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-600">
          Rows per page
          <select value={pageSize} onChange={(event) => { setPageSize(Number(event.target.value)); setPage(0); }} className="min-h-9 rounded-lg border border-slate-300 bg-white px-2.5 text-sm font-semibold normal-case tracking-normal text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100">
            {[25, 50, 100].map((size) => <option key={size} value={size}>{size}</option>)}
          </select>
        </label>
      }>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="text-xs text-slate-700">
            Showing <span className="font-semibold tabular-nums text-slate-950">{from}–{to}</span> of <span className="font-semibold tabular-nums text-slate-950">{filteredEvents.length}</span> matching events
            <span className="mx-2 text-slate-300">·</span>{events.length} events loaded
          </div>
          <div className="text-[11px] text-slate-600">Page {safePage + 1} of {pageCount}</div>
        </div>

        {pageEvents.length ? (
          <>
            <div className="hidden overflow-hidden rounded-xl border border-slate-200 md:block">
              <div className="max-h-[680px] overflow-y-auto overflow-x-hidden">
                <table className="w-full table-fixed border-separate border-spacing-0 text-left">
                  <colgroup>
                    <col style={{ width: "29%" }} /><col style={{ width: "23%" }} /><col style={{ width: "11%" }} /><col style={{ width: "20%" }} /><col style={{ width: "9%" }} /><col style={{ width: "8%" }} />
                  </colgroup>
                  <thead className="sticky top-0 z-20 bg-slate-100/95 backdrop-blur-sm">
                    <tr>{["Event", "Affected entity", "Actor", "Recorded at", "Outcome", "Details"].map((label) => <th key={label} className="sticky top-0 border-b border-slate-300 bg-slate-100 px-3 py-3 text-[10px] font-bold uppercase tracking-[0.12em] text-slate-700">{label}</th>)}</tr>
                  </thead>
                  <tbody>
                    {pageEvents.map((event, index) => {
                      const eventId = String(event.id);
                      const expanded = expandedEventId === eventId;
                      const outcome = auditEventOutcome(event.event_type);
                      return (
                        <Fragment key={eventId}>
                          <tr className={`transition-colors ${index % 2 ? "bg-slate-50/60" : "bg-white"} hover:bg-blue-50/50`}>
                            <td className="border-b border-slate-200 px-3 py-3.5 align-top">
                              <div className="text-sm font-semibold leading-5 text-slate-950">{formatUiLabel(event.event_type)}</div>
                              <div className="mt-1.5 inline-flex rounded-md border border-slate-200 bg-white px-2 py-1 text-[10px] font-semibold text-slate-700">{auditEventFamily(event.event_type)}</div>
                            </td>
                            <td className="border-b border-slate-200 px-3 py-3.5 align-top">
                              <div className="text-xs font-semibold text-slate-900">{formatUiLabel(event.entity_type)}</div>
                              <div className="mt-1 break-all font-mono text-[11px] leading-4 text-slate-700" title={String(event.entity_id)}>{String(event.entity_id).length > 30 ? `${String(event.entity_id).slice(0, 27)}…` : event.entity_id}</div>
                            </td>
                            <td className="border-b border-slate-200 px-3 py-3.5 align-top text-xs font-medium text-slate-800">{event.actor_user_id == null ? "System" : `User ${event.actor_user_id}`}</td>
                            <td className="border-b border-slate-200 px-3 py-3.5 align-top">
                              <div className="text-xs font-semibold leading-5 text-slate-900" title={event.created_at}>{formatTimestamp(event.created_at)}</div>
                              <div className="mt-1 text-[10px] text-slate-500">Workspace time</div>
                            </td>
                            <td className="border-b border-slate-200 px-3 py-3.5 align-top"><span className={`inline-flex rounded-full border px-2 py-1 text-[10px] font-semibold ${outcome.tone}`}>{outcome.label}</span></td>
                            <td className="border-b border-slate-200 px-2 py-3.5 align-top">
                              <button type="button" aria-expanded={expanded} onClick={() => setExpandedEventId(expanded ? null : eventId)} className="inline-flex min-h-8 items-center justify-center rounded-md border border-blue-200 bg-white px-2 py-1.5 text-[11px] font-semibold text-blue-800 hover:bg-blue-50 focus:outline-none focus:ring-2 focus:ring-blue-200">{expanded ? "Hide" : "View"}</button>
                            </td>
                          </tr>
                          {expanded ? <tr><td colSpan={6} className="border-b-2 border-slate-300 bg-slate-50 px-3 py-4"><AuditEventDetailPanel event={event} formatTimestamp={formatTimestamp} /></td></tr> : null}
                        </Fragment>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
            <div className="grid gap-3 md:hidden">
              {pageEvents.map((event) => {
                const eventId = String(event.id);
                const expanded = expandedEventId === eventId;
                const outcome = auditEventOutcome(event.event_type);
                return (
                  <article key={eventId} className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm shadow-slate-900/[0.02]">
                    <div className="space-y-3 p-3.5">
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0"><div className="text-sm font-semibold leading-5 text-slate-950">{formatUiLabel(event.event_type)}</div><div className="mt-1 text-[10px] text-slate-600">{auditEventFamily(event.event_type)}</div></div>
                        <span className={`shrink-0 rounded-full border px-2 py-1 text-[10px] font-semibold ${outcome.tone}`}>{outcome.label}</span>
                      </div>
                      <div className="grid grid-cols-2 gap-2 text-xs">
                        <div className="min-w-0"><div className="text-[9px] font-bold uppercase tracking-[0.1em] text-slate-500">Entity</div><div className="mt-1 font-semibold text-slate-900">{formatUiLabel(event.entity_type)}</div><div className="mt-1 break-all font-mono text-[10px] text-slate-600">{event.entity_id}</div></div>
                        <div><div className="text-[9px] font-bold uppercase tracking-[0.1em] text-slate-500">Actor</div><div className="mt-1 font-semibold text-slate-900">{event.actor_user_id == null ? "System" : `User ${event.actor_user_id}`}</div><div className="mt-1 text-[10px] text-slate-600">{formatTimestamp(event.created_at)}</div></div>
                      </div>
                      <button type="button" aria-expanded={expanded} onClick={() => setExpandedEventId(expanded ? null : eventId)} className="inline-flex min-h-9 items-center rounded-lg border border-blue-200 bg-white px-3 py-2 text-xs font-semibold text-blue-800 hover:bg-blue-50">{expanded ? "Hide event details" : "Inspect event details"}</button>
                    </div>
                    {expanded ? <div className="border-t border-slate-200 p-3"><AuditEventDetailPanel event={event} formatTimestamp={formatTimestamp} /></div> : null}
                  </article>
                );
              })}
            </div>
          </>
        ) : (
          <EmptyState title={events.length ? "No audit events match these filters" : "No audit events recorded"} description={events.length ? "Change or clear the filters to inspect other workspace events." : "No visible Market Environment audit events have been returned for this workspace."} />
        )}

        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-4">
          <p className="text-xs leading-5 text-slate-600">The register displays the latest {events.length < 250 ? events.length : 250} events returned by the current workspace endpoint. Older records require a future server-side cursor/page interface.</p>
          <div className="flex items-center gap-2">
            <ActionButton variant="light" disabled={safePage === 0} onClick={() => { setPage((value) => Math.max(0, value - 1)); setExpandedEventId(null); }}><ChevronLeft className="h-3.5 w-3.5" />Previous</ActionButton>
            <ActionButton variant="light" disabled={safePage + 1 >= pageCount} onClick={() => { setPage((value) => Math.min(pageCount - 1, value + 1)); setExpandedEventId(null); }}>Next<ChevronRight className="h-3.5 w-3.5" /></ActionButton>
          </div>
        </div>
      </Panel>
    </div>
  );
}

export default function MarketEnvironmentSectionPage({ workspaceId, section }: { workspaceId: number; section: Exclude<MarketEnvironmentSection, "overview"> }) {
  const { formatTimestamp, formatDateOnly } = useMarketEnvironmentRegionalTime();
  const [rows, setRows] = useState<unknown[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [requestFailure, setRequestFailure] = useState<unknown | null>(null);
  const [hasLoaded, setHasLoaded] = useState(false);
  const [sources, setSources] = useState<MarketEnvironmentSource[]>([]);
  const [connectors, setConnectors] = useState<MarketEnvironmentConnector[]>([]);
  const [datasets, setDatasets] = useState<MarketEnvironmentDataset[]>([]);
  const [series, setSeries] = useState<MarketEnvironmentSeries[]>([]);
  const [dimensions, setDimensions] = useState<MarketEnvironmentDimension[]>([]);
  const [runs, setRuns] = useState<MarketEnvironmentAcquisitionRun[]>([]);
  const [stateSnapshots, setStateSnapshots] = useState<MarketEnvironmentStateSnapshot[]>([]);
  const [stateSnapshotTotal, setStateSnapshotTotal] = useState(0);
  const [acquisitionRunTotal, setAcquisitionRunTotal] = useState(0);
  const [acquisitionRunOffset, setAcquisitionRunOffset] = useState(0);
  const [acquisitionRunLimit, setAcquisitionRunLimit] = useState(ACQUISITION_RUN_PAGE_SIZE);
  const [acquisitionRunPaging, setAcquisitionRunPaging] = useState(false);
  const [acquisitionRunHasNext, setAcquisitionRunHasNext] = useState(false);
  const [acquisitionRunHasPrevious, setAcquisitionRunHasPrevious] = useState(false);
  const [acquisitionExcludedSourceIds, setAcquisitionExcludedSourceIds] = useState<string[]>([]);
  const [acquisitionExcludedDatasetIds, setAcquisitionExcludedDatasetIds] = useState<string[]>([]);
  const [sourceFilter, setSourceFilter] = useState("");
  const [datasetSearch, setDatasetSearch] = useState("");
  const [datasetFrequencyFilter, setDatasetFrequencyFilter] = useState("");
  const [datasetStatusFilter, setDatasetStatusFilter] = useState("all");
  const [dimensionFilter, setDimensionFilter] = useState("");
  const [seriesFilter, setSeriesFilter] = useState("");
  const [seriesSearch, setSeriesSearch] = useState("");
  const [seriesSourceFilter, setSeriesSourceFilter] = useState("");
  const [seriesDatasetFilter, setSeriesDatasetFilter] = useState("");
  const [seriesFrequencyFilter, setSeriesFrequencyFilter] = useState("");
  const [seriesRoleFilter, setSeriesRoleFilter] = useState("all");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [hiddenSeriesIds, setHiddenSeriesIds] = useState<Set<string>>(new Set());
  const [observationPageSize, setObservationPageSize] = useState(DEFAULT_OBSERVATION_PAGE_SIZE);
  const [observationOffset, setObservationOffset] = useState(0);
  const [observationTotal, setObservationTotal] = useState(0);
  const [observationPaging, setObservationPaging] = useState(false);
  const [appliedObservationFilters, setAppliedObservationFilters] = useState<ObservationQueryFilters>({});
  const [releasePageSize, setReleasePageSize] = useState(DEFAULT_RELEASE_PAGE_SIZE);
  const [releaseOffset, setReleaseOffset] = useState(0);
  const [releaseTotal, setReleaseTotal] = useState(0);
  const [releaseSummary, setReleaseSummary] = useState<MarketEnvironmentReleasePage["summary"]>({
    total: 0, with_publication_timestamp: 0, with_reference_period: 0, with_vintage: 0, providers_represented: 0,
  });
  const [releasePaging, setReleasePaging] = useState(false);
  const [expandedReleaseId, setExpandedReleaseId] = useState<string | null>(null);
  const [releaseSearch, setReleaseSearch] = useState("");
  const [releaseSourceFilter, setReleaseSourceFilter] = useState("");
  const [releasePublishedFrom, setReleasePublishedFrom] = useState("");
  const [releasePublishedTo, setReleasePublishedTo] = useState("");
  const [releaseMetadataStatus, setReleaseMetadataStatus] = useState("all");
  const [appliedReleaseFilters, setAppliedReleaseFilters] = useState<ReleaseFilters>({});
  const [releaseExcludedSourceIds, setReleaseExcludedSourceIds] = useState<string[]>([]);
  const [releaseExcludedDatasetIds, setReleaseExcludedDatasetIds] = useState<string[]>([]);

  const fetchAcquisitionRunPage = useCallback(async (offset: number) => {
    setAcquisitionRunPaging(true);
    try {
      const page = await marketEnvironmentApi.getAcquisitionRunPage(workspaceId, {
        limit: ACQUISITION_RUN_PAGE_SIZE,
        offset: Math.max(0, offset),
        exclude_source_ids: acquisitionExcludedSourceIds,
        exclude_dataset_ids: acquisitionExcludedDatasetIds,
      });
      const visibleRows = filterVisibleMarketEnvironmentAcquisitionRuns(
        page.items,
        new Set(acquisitionExcludedSourceIds),
        new Set(acquisitionExcludedDatasetIds),
      );
      setRuns(visibleRows);
      setRows(visibleRows);
      setAcquisitionRunTotal(page.total);
      setAcquisitionRunOffset(page.offset);
      setAcquisitionRunLimit(page.limit);
      setAcquisitionRunHasNext(page.has_next);
      setAcquisitionRunHasPrevious(page.has_previous);
    } finally {
      setAcquisitionRunPaging(false);
    }
  }, [workspaceId, acquisitionExcludedSourceIds, acquisitionExcludedDatasetIds]);

  const load = useCallback(async (quiet = false) => {
    if (quiet) setRefreshing(true); else { setLoading(true); setHasLoaded(false); }
    setError("");
    setRequestFailure(null);
    try {
      switch (section) {
        case "sources": {
          const value = filterVisibleMarketEnvironmentSources(await marketEnvironmentApi.getSources(workspaceId));
          setSources(value); setRows(value); break;
        }
        case "connectors": {
          const [connectorRows, sourceRows] = await Promise.all([
            marketEnvironmentApi.getConnectors(workspaceId), marketEnvironmentApi.getSources(workspaceId),
          ]);
          const hiddenSourceIds = getHiddenMarketEnvironmentSourceIds(sourceRows);
          const value = filterVisibleMarketEnvironmentConnectors(connectorRows, hiddenSourceIds);
          setConnectors(value); setRows(value); break;
        }
        case "datasets": {
          const [datasetRows, sourceRows] = await Promise.all([
            marketEnvironmentApi.getDatasets(workspaceId), marketEnvironmentApi.getSources(workspaceId),
          ]);
          const value = filterVisibleMarketEnvironmentDatasets(datasetRows, sourceRows);
          setDatasets(value); setSources(filterVisibleMarketEnvironmentSources(sourceRows)); setRows(value); break;
        }
        case "series": {
          const [seriesRows, dimensionRows, datasetRows, sourceRows] = await Promise.all([
            marketEnvironmentApi.getSeries(workspaceId), marketEnvironmentApi.getDimensions(workspaceId),
            marketEnvironmentApi.getDatasets(workspaceId), marketEnvironmentApi.getSources(workspaceId),
          ]);
          const visibleSources = filterVisibleMarketEnvironmentSources(sourceRows);
          const value = filterVisibleMarketEnvironmentSeries(seriesRows, datasetRows, sourceRows);
          const visibleDatasets = filterVisibleMarketEnvironmentDatasets(datasetRows, sourceRows);
          setSeries(value); setDimensions(dimensionRows); setDatasets(visibleDatasets); setSources(visibleSources); setRows(value); break;
        }
        case "observations": {
          const [seriesRows, dimensionRows, datasetRows, sourceRows] = await Promise.all([
            marketEnvironmentApi.getSeries(workspaceId), marketEnvironmentApi.getDimensions(workspaceId),
            marketEnvironmentApi.getDatasets(workspaceId), marketEnvironmentApi.getSources(workspaceId),
          ]);
          const hiddenDatasetIds = getHiddenMarketEnvironmentDatasetIds(datasetRows, sourceRows);
          const hiddenIds = getHiddenMarketEnvironmentSeriesIds(seriesRows, hiddenDatasetIds);
          const visibleSeries = filterVisibleMarketEnvironmentSeries(seriesRows, datasetRows, sourceRows);
          const visibleDatasets = filterVisibleMarketEnvironmentDatasets(datasetRows, sourceRows);
          const visibleSources = filterVisibleMarketEnvironmentSources(sourceRows);
          const observationPage = await marketEnvironmentApi.getObservationPage(workspaceId, {
            limit: DEFAULT_OBSERVATION_PAGE_SIZE,
            offset: 0,
            exclude_series_ids: Array.from(hiddenIds),
          });
          const value = filterVisibleMarketEnvironmentObservations(observationPage.items, hiddenIds);
          setHiddenSeriesIds(hiddenIds); setSeries(visibleSeries); setDimensions(dimensionRows);
          setDatasets(visibleDatasets); setSources(visibleSources); setRows(value);
          setObservationPageSize(DEFAULT_OBSERVATION_PAGE_SIZE); setObservationOffset(0);
          setObservationTotal(observationPage.total); setAppliedObservationFilters({});
          setDimensionFilter(""); setSeriesFilter(""); setStartDate(""); setEndDate("");
          break;
        }
        case "releases": {
          const [sourceRows, datasetRows] = await Promise.all([
            marketEnvironmentApi.getSources(workspaceId), marketEnvironmentApi.getDatasets(workspaceId),
          ]);
          const hiddenSourceIds = Array.from(getHiddenMarketEnvironmentSourceIds(sourceRows));
          const hiddenDatasetIds = Array.from(getHiddenMarketEnvironmentDatasetIds(datasetRows, sourceRows));
          const visibleSources = filterVisibleMarketEnvironmentSources(sourceRows);
          const initialPage = await marketEnvironmentApi.getReleasePage(workspaceId, {
            limit: DEFAULT_RELEASE_PAGE_SIZE,
            offset: 0,
            exclude_source_ids: hiddenSourceIds,
          });
          const visibleRows = filterVisibleMarketEnvironmentReleases(initialPage.items, new Set(hiddenSourceIds), new Set(hiddenDatasetIds));
          setSources(visibleSources);
          setReleaseExcludedSourceIds(hiddenSourceIds);
          setReleaseExcludedDatasetIds(hiddenDatasetIds);
          setRows(visibleRows);
          setReleasePageSize(initialPage.limit);
          setReleaseOffset(initialPage.offset);
          setReleaseTotal(initialPage.total);
          setReleaseSummary(initialPage.summary);
          setReleaseSearch(""); setReleaseSourceFilter(""); setReleasePublishedFrom(""); setReleasePublishedTo("");
          setReleaseMetadataStatus("all"); setAppliedReleaseFilters({});
          break;
        }
        case "analytics": {
          const [seriesRows, datasetRows, sourceRows, dimensionRows] = await Promise.all([
            marketEnvironmentApi.getSeries(workspaceId),
            marketEnvironmentApi.getDatasets(workspaceId),
            marketEnvironmentApi.getSources(workspaceId),
            marketEnvironmentApi.getDimensions(workspaceId),
          ]);
          const hiddenDatasetIds = getHiddenMarketEnvironmentDatasetIds(datasetRows, sourceRows);
          const hiddenIds = getHiddenMarketEnvironmentSeriesIds(seriesRows, hiddenDatasetIds);
          const initialPage = await marketEnvironmentApi.getIndicatorPage(workspaceId, {
            limit: 50, offset: 0, exclude_series_ids: Array.from(hiddenIds),
          });
          const value = filterVisibleMarketEnvironmentIndicators(initialPage.items, hiddenIds);
          setHiddenSeriesIds(hiddenIds);
          setSeries(filterVisibleMarketEnvironmentSeries(seriesRows, datasetRows, sourceRows));
          setDatasets(filterVisibleMarketEnvironmentDatasets(datasetRows, sourceRows));
          setSources(filterVisibleMarketEnvironmentSources(sourceRows));
          setDimensions(dimensionRows);
          setRows(value);
          break;
        }
        case "states": {
          const [value, snapshotPage, dimensionRows] = await Promise.all([
            marketEnvironmentApi.getStates(workspaceId, "GLOBAL", 2000),
            marketEnvironmentApi.getStateSnapshots(workspaceId, "GLOBAL", 100),
            marketEnvironmentApi.getDimensions(workspaceId),
          ]);
          setDimensions(dimensionRows);
          setStateSnapshots(snapshotPage.items);
          setStateSnapshotTotal(snapshotPage.total);
          setRows(value);
          break;
        }
        case "acquisition": {
          const [datasetRows, seriesRows, sourceRows] = await Promise.all([
            marketEnvironmentApi.getDatasets(workspaceId),
            marketEnvironmentApi.getSeries(workspaceId),
            marketEnvironmentApi.getSources(workspaceId),
          ]);
          const hiddenSourceIds = getHiddenMarketEnvironmentSourceIds(sourceRows);
          const hiddenDatasetIds = getHiddenMarketEnvironmentDatasetIds(datasetRows, sourceRows);
          const excludedSources = Array.from(hiddenSourceIds);
          const excludedDatasets = Array.from(hiddenDatasetIds);
          setAcquisitionExcludedSourceIds(excludedSources);
          setAcquisitionExcludedDatasetIds(excludedDatasets);
          const page = await marketEnvironmentApi.getAcquisitionRunPage(workspaceId, {
            limit: ACQUISITION_RUN_PAGE_SIZE,
            offset: 0,
            exclude_source_ids: excludedSources,
            exclude_dataset_ids: excludedDatasets,
          });
          const value = filterVisibleMarketEnvironmentAcquisitionRuns(page.items, hiddenSourceIds, hiddenDatasetIds);
          setRuns(value);
          setAcquisitionRunTotal(page.total);
          setAcquisitionRunOffset(page.offset);
          setAcquisitionRunLimit(page.limit);
          setAcquisitionRunHasNext(page.has_next);
          setAcquisitionRunHasPrevious(page.has_previous);
          setSources(filterVisibleMarketEnvironmentSources(sourceRows));
          setDatasets(filterVisibleMarketEnvironmentDatasets(datasetRows, sourceRows));
          setSeries(filterVisibleMarketEnvironmentSeries(seriesRows, datasetRows, sourceRows));
          setRows(value);
          break;
        }
        case "audit": {
          const [eventRows, sourceRows, connectorRows, datasetRows, seriesRows, runRows] = await Promise.all([
            marketEnvironmentApi.getAuditEvents(workspaceId, 250), marketEnvironmentApi.getSources(workspaceId),
            marketEnvironmentApi.getConnectors(workspaceId), marketEnvironmentApi.getDatasets(workspaceId),
            marketEnvironmentApi.getSeries(workspaceId), marketEnvironmentApi.getAcquisitionRuns(workspaceId, 250),
          ]);
          const hiddenSourceIds = getHiddenMarketEnvironmentSourceIds(sourceRows);
          const hiddenDatasetIds = getHiddenMarketEnvironmentDatasetIds(datasetRows, sourceRows);
          const hiddenSeriesIds = getHiddenMarketEnvironmentSeriesIds(seriesRows, hiddenDatasetIds);
          const hiddenConnectorIds = new Set(connectorRows
            .filter((row) => String(row.connector_code ?? "").trim().toUpperCase() === "CBOE"
              || hiddenSourceIds.has(String(row.source_id ?? "")))
            .map((row) => String(row.id)));
          const hiddenRunIds = new Set(
            runRows
              .filter((run) => !filterVisibleMarketEnvironmentAcquisitionRuns([run], hiddenSourceIds, hiddenDatasetIds).length)
              .map((run) => String(run.id)),
          );
          const hiddenEntityIds = new Set([...hiddenSourceIds, ...hiddenDatasetIds, ...hiddenSeriesIds, ...hiddenConnectorIds, ...hiddenRunIds]);
          setRows(filterVisibleMarketEnvironmentAuditEvents(eventRows, hiddenEntityIds)); break;
        }
        case "claim-context":
          setRows([]); break;
      }
      setHasLoaded(true);
    } catch (err) { setRequestFailure(err); }
    finally { setLoading(false); setRefreshing(false); }
  }, [workspaceId, section]);

  const refreshStates = useCallback(async () => {
    const [stateRows, snapshotPage] = await Promise.all([
      marketEnvironmentApi.getStates(workspaceId, "GLOBAL", 2000),
      marketEnvironmentApi.getStateSnapshots(workspaceId, "GLOBAL", 100),
    ]);
    setRows(stateRows);
    setStateSnapshots(snapshotPage.items);
    setStateSnapshotTotal(snapshotPage.total);
  }, [workspaceId]);

  useEffect(() => { void load(); }, [load]);

  const filteredRows = useMemo(() => {
    if (section === "datasets") {
      const source = sources.find((item) => item.source_code === sourceFilter);
      const query = datasetSearch.trim().toLowerCase();
      return rows.filter((item) => {
        const dataset = item as MarketEnvironmentDataset;
        const provider = sources.find((candidate) => candidate.id === dataset.source_id);
        const searchable = [dataset.dataset_code, dataset.dataset_name, dataset.description, provider?.source_code, provider?.source_name]
          .filter(Boolean).join(" ").toLowerCase();
        const sourceMatches = !sourceFilter || dataset.source_id === source?.id;
        const frequencyMatches = !datasetFrequencyFilter || String(dataset.default_frequency ?? "NOT_REPORTED").toUpperCase() === datasetFrequencyFilter;
        const statusMatches = datasetStatusFilter === "all"
          || (datasetStatusFilter === "enabled" && dataset.enabled)
          || (datasetStatusFilter === "disabled" && !dataset.enabled);
        return (!query || searchable.includes(query)) && sourceMatches && frequencyMatches && statusMatches;
      });
    }
    if (section === "series") {
      const query = seriesSearch.trim().toLowerCase();
      return rows.filter((item) => {
        const itemSeries = item as MarketEnvironmentSeries;
        const dataset = datasets.find((candidate) => candidate.id === itemSeries.dataset_id);
        const source = sources.find((candidate) => candidate.id === dataset?.source_id);
        const dimension = dimensions.find((candidate) => candidate.dimension_code === itemSeries.dimension_code);
        const searchable = [
          itemSeries.series_code,
          itemSeries.source_series_key,
          itemSeries.series_name,
          itemSeries.dimension_code,
          dimension?.display_name,
          itemSeries.producer_authority,
          itemSeries.native_unit,
          itemSeries.currency_code,
          dataset?.dataset_code,
          dataset?.dataset_name,
          source?.source_code,
          source?.source_name,
        ].filter(Boolean).join(" ").toLowerCase();
        const configuredRole = Boolean(itemSeries.directional_role && itemSeries.directional_role.toUpperCase() !== "NOT_CONFIGURED");
        return (!query || searchable.includes(query))
          && (!dimensionFilter || itemSeries.dimension_code === dimensionFilter)
          && (!seriesSourceFilter || dataset?.source_id === seriesSourceFilter)
          && (!seriesDatasetFilter || itemSeries.dataset_id === seriesDatasetFilter)
          && (!seriesFrequencyFilter || String(itemSeries.frequency ?? "").toUpperCase() === seriesFrequencyFilter)
          && (seriesRoleFilter === "all" || (seriesRoleFilter === "configured" && configuredRole) || (seriesRoleFilter === "unconfigured" && !configuredRole));
      });
    }
    return rows;
  }, [rows, section, sourceFilter, sources, dimensions, datasets, dimensionFilter, seriesFilter, seriesSearch, seriesSourceFilter, seriesDatasetFilter, seriesFrequencyFilter, seriesRoleFilter, datasetSearch, datasetFrequencyFilter, datasetStatusFilter]);

  const fetchObservationPage = async (
    nextOffset: number,
    nextLimit: number,
    filters: ObservationQueryFilters,
  ) => {
    setObservationPaging(true);
    setError("");
    try {
      let page = await marketEnvironmentApi.getObservationPage(workspaceId, {
        ...filters,
        limit: nextLimit,
        offset: nextOffset,
        exclude_series_ids: Array.from(hiddenSeriesIds),
      });
      const lastValidOffset = page.total > 0 ? Math.floor((page.total - 1) / page.limit) * page.limit : 0;
      if (page.offset > lastValidOffset) {
        page = await marketEnvironmentApi.getObservationPage(workspaceId, {
          ...filters,
          limit: nextLimit,
          offset: lastValidOffset,
          exclude_series_ids: Array.from(hiddenSeriesIds),
        });
      }
      const visibleRows = filterVisibleMarketEnvironmentObservations(page.items, hiddenSeriesIds);
      setRows(visibleRows);
      setObservationTotal(page.total);
      setObservationOffset(page.offset);
      setObservationPageSize(page.limit);
      setAppliedObservationFilters(filters);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setObservationPaging(false);
    }
  };

  const queryObservations = async (event: FormEvent) => {
    event.preventDefault();
    if (startDate && endDate && startDate > endDate) {
      setError("Start date must be on or before end date.");
      return;
    }
    const filters: ObservationQueryFilters = {
      ...(seriesFilter ? { series_id: seriesFilter } : {}),
      ...(dimensionFilter ? { dimension_code: dimensionFilter } : {}),
      ...(startDate ? { start_date: startDate } : {}),
      ...(endDate ? { end_date: endDate } : {}),
    };
    await fetchObservationPage(0, observationPageSize, filters);
  };

  const refreshObservations = () => fetchObservationPage(observationOffset, observationPageSize, appliedObservationFilters);

  const fetchReleasePage = async (
    nextOffset: number,
    nextLimit: number,
    filters: ReleaseFilters,
  ) => {
    setExpandedReleaseId(null);
    setReleasePaging(true);
    setError("");
    try {
      let page = await marketEnvironmentApi.getReleasePage(workspaceId, {
        ...filters,
        limit: nextLimit,
        offset: nextOffset,
        exclude_source_ids: releaseExcludedSourceIds,
      });
      const lastValidOffset = page.total > 0 ? Math.floor((page.total - 1) / page.limit) * page.limit : 0;
      if (page.offset > lastValidOffset) {
        page = await marketEnvironmentApi.getReleasePage(workspaceId, {
          ...filters,
          limit: nextLimit,
          offset: lastValidOffset,
          exclude_source_ids: releaseExcludedSourceIds,
        });
      }
      const visibleRows = filterVisibleMarketEnvironmentReleases(
        page.items,
        new Set(releaseExcludedSourceIds),
        new Set(releaseExcludedDatasetIds),
      );
      setRows(visibleRows);
      setReleaseTotal(page.total);
      setReleaseSummary(page.summary);
      setReleaseOffset(page.offset);
      setReleasePageSize(page.limit);
      setAppliedReleaseFilters(filters);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setReleasePaging(false);
    }
  };

  const queryReleases = (event: FormEvent) => {
    event.preventDefault();
    if (releasePublishedFrom && releasePublishedTo && releasePublishedFrom > releasePublishedTo) {
      setError("Timestamp start date must be on or before timestamp end date.");
      return;
    }
    const filters: ReleaseFilters = {
      ...(releaseSourceFilter ? { source_code: releaseSourceFilter } : {}),
      ...(releaseSearch.trim() ? { search: releaseSearch.trim() } : {}),
      ...(releasePublishedFrom ? { published_from: releasePublishedFrom } : {}),
      ...(releasePublishedTo ? { published_to: releasePublishedTo } : {}),
      ...(releaseMetadataStatus !== "all" ? { metadata_status: releaseMetadataStatus } : {}),
    };
    void fetchReleasePage(0, releasePageSize, filters);
  };

  const refreshReleases = () => fetchReleasePage(releaseOffset, releasePageSize, appliedReleaseFilters);

  const meta = SECTION_META[section];
  return (
    <div className="space-y-5">
      <PageHeading eyebrow={meta.eyebrow} title={meta.title} description={meta.description} actions={<ActionButton variant="light" onClick={() => section === "observations" ? void refreshObservations() : section === "releases" ? void refreshReleases() : void load(true)} disabled={refreshing || (section === "observations" && observationPaging) || (section === "releases" && releasePaging)}><RefreshCw className={`h-3.5 w-3.5 ${refreshing || (section === "observations" && observationPaging) || (section === "releases" && releasePaging) ? "animate-spin" : ""}`} />Refresh</ActionButton>} />
      {requestFailure ? (
        <WorkspaceRequestFailureNotice
          error={requestFailure}
          areaLabel={`Market Environment ${meta.title}`}
          fallbackMessage={`TTL could not retrieve ${meta.title.toLowerCase()}.`}
          onRetry={() => void load(!hasLoaded)}
        />
      ) : null}
      {error ? <ErrorNotice message={error} onDismiss={() => setError("")} /> : null}
      {!hasLoaded && requestFailure ? null : loading ? <LoadingState /> : (
        <>
          {section === "sources" ? <SourcesView rows={sources} /> : null}
          {section === "connectors" ? <ConnectorsView workspaceId={workspaceId} rows={connectors} onRefresh={() => load(true)} /> : null}
          {section === "datasets" ? (
            <DatasetPortfolioView
              rows={datasets}
              sources={sources}
              filters={{ search: datasetSearch, source: sourceFilter, frequency: datasetFrequencyFilter, status: datasetStatusFilter }}
              onFilterChange={(key, value) => {
                if (key === "search") setDatasetSearch(value);
                else if (key === "source") setSourceFilter(value);
                else if (key === "frequency") setDatasetFrequencyFilter(value);
                else setDatasetStatusFilter(value);
              }}
              onClear={() => {
                setDatasetSearch("");
                setSourceFilter("");
                setDatasetFrequencyFilter("");
                setDatasetStatusFilter("all");
              }}
            />
          ) : null}
          {section === "series" ? (
            <>
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <MetricCard label="Enabled series" value={series.length} note="Registered active indicator definitions" tone="blue" />
                <MetricCard label="Dimensions represented" value={new Set(series.map((row) => row.dimension_code)).size} note="Canonical market dimensions" tone="indigo" />
                <MetricCard label="Currency denominations" value={series.filter((row) => Boolean(row.currency_code)).length} note="Series with an explicit ISO currency code" tone="emerald" />
                <MetricCard label="Directional methodologies" value={series.filter((row) => Boolean(row.directional_role && row.directional_role.toUpperCase() !== "NOT_CONFIGURED")).length} note="Approved interpretation roles recorded" tone="amber" />
              </div>
              <Panel
                title="Find and filter series"
                description="Search the canonical name, provider identifier, source authority or native unit. Narrow the catalog by dimension, provider, dataset, frequency or methodology status."
                action={<ActionButton variant="light" onClick={() => { setSeriesSearch(""); setDimensionFilter(""); setSeriesSourceFilter(""); setSeriesDatasetFilter(""); setSeriesFrequencyFilter(""); setSeriesRoleFilter("all"); }}>Clear filters</ActionButton>}
              >
                <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                  <TextField label="Search series" value={seriesSearch} onChange={setSeriesSearch} placeholder="Name, code, provider or source key" />
                  <SelectField label="Market dimension" value={dimensionFilter} onChange={setDimensionFilter} options={[{ value: "", label: "All dimensions" }, ...dimensions.map((row) => ({ value: row.dimension_code, label: row.display_name }))]} />
                  <SelectField label="Provider authority" value={seriesSourceFilter} onChange={setSeriesSourceFilter} options={[{ value: "", label: "All providers" }, ...sources.map((row) => ({ value: row.id, label: `${formatUiLabel(row.source_code)} · ${row.source_name}` }))]} />
                  <SelectField label="Dataset" value={seriesDatasetFilter} onChange={setSeriesDatasetFilter} options={[{ value: "", label: "All datasets" }, ...datasets.map((row) => ({ value: row.id, label: row.dataset_name }))]} />
                  <SelectField label="Observation frequency" value={seriesFrequencyFilter} onChange={setSeriesFrequencyFilter} options={[{ value: "", label: "All frequencies" }, ...Array.from(new Set(series.map((row) => row.frequency).filter((value): value is string => Boolean(value)))).sort().map((value) => ({ value, label: formatUiLabel(value) }))]} />
                  <SelectField label="Directional methodology" value={seriesRoleFilter} onChange={setSeriesRoleFilter} options={[{ value: "all", label: "All methodology states" }, { value: "configured", label: "Configured" }, { value: "unconfigured", label: "Awaiting methodology" }]} />
                </div>
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 text-xs text-slate-500">
                  <span>Showing <strong className="font-semibold text-slate-800">{filteredRows.length}</strong> of <strong className="font-semibold text-slate-800">{series.length}</strong> enabled series</span>
                  <span>Provider-native identifiers are retained for traceability.</span>
                </div>
              </Panel>
              <InfoNotice>
                <strong>Interpretation governance:</strong> directional roles are intentionally left unconfigured until a documented, series-specific methodology is approved. An increase or decrease is not automatically classified as favourable or adverse. Currency denomination is recorded only where the numeric unit supports an explicit ISO currency; FX quotation detail remains distinct from the currency code.
              </InfoNotice>
              <Panel title="Canonical series register" description="Each record preserves its source identity, market-dimension mapping, native unit, denomination and interpretation status.">
                {filteredRows.length ? (
                  <div className="grid gap-3 xl:grid-cols-2">
                    {(filteredRows as MarketEnvironmentSeries[]).map((itemSeries) => {
                      const dataset = datasets.find((candidate) => candidate.id === itemSeries.dataset_id);
                      const source = sources.find((candidate) => candidate.id === dataset?.source_id);
                      const dimension = dimensions.find((candidate) => candidate.dimension_code === itemSeries.dimension_code);
                      const authority = String(source?.authority_class ?? "").toUpperCase();
                      const accent = authority.includes("MULTILATERAL") ? "bg-indigo-500" : authority.includes("CENTRAL_BANK") ? "bg-blue-500" : authority.includes("DISTRIBUTION") ? "bg-violet-500" : "bg-teal-600";
                      const currencyMeta = itemSeries.series_metadata?.currency_metadata;
                      const currencyDetail = currencyMeta && typeof currencyMeta === "object" && "quotation_convention" in currencyMeta ? String((currencyMeta as Record<string, unknown>).quotation_convention) : "";
                      const nativeUnit = String(itemSeries.native_unit ?? "").trim();
                      const currencyRelevant = /\b(?:USD|EUR|GBP|JPY|CHF|CAD|AUD|CNY)\b|dollar|euro|pound|yen/i.test(nativeUnit);
                      const currencyValue = itemSeries.currency_code ? itemSeries.currency_code : currencyRelevant ? "Not configured" : nativeUnit ? "Not applicable" : "Not reported";
                      const roleConfigured = Boolean(itemSeries.directional_role && itemSeries.directional_role.toUpperCase() !== "NOT_CONFIGURED");
                      return (
                        <article key={itemSeries.id} className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm shadow-slate-900/[0.025] transition hover:border-slate-300 hover:shadow-md">
                          <div className={`h-1 ${accent}`} />
                          <div className="space-y-4 p-4 sm:p-5">
                            <div className="flex flex-wrap items-start justify-between gap-3">
                              <div className="min-w-0 flex-1">
                                <div className="mb-2 flex flex-wrap items-center gap-2">
                                  <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[10px] font-bold tracking-[0.08em] text-slate-600">{formatUiLabel(source?.source_code ?? "SOURCE")}</span>
                                  <span className="font-mono text-[11px] font-semibold text-slate-700">{formatSeriesIdentifier(itemSeries.series_code)}</span>
                                </div>
                                <h3 className="text-sm font-semibold leading-5 text-slate-950">{itemSeries.series_name}</h3>
                                <p className="mt-1 break-all font-mono text-[10px] leading-4 text-slate-400">Source identifier: {itemSeries.source_series_key}</p>
                              </div>
                              <StatusPill value="ENABLED" />
                            </div>
                            <div className="grid grid-cols-2 gap-3 border-t border-slate-100 pt-3 lg:grid-cols-4">
                              <div className="min-w-0"><div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Market dimension</div><div className="mt-1 text-xs font-medium leading-5 text-slate-800">{dimension?.display_name ?? formatUiLabel(itemSeries.dimension_code)}</div></div>
                              <div className="min-w-0"><div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Dataset</div><div className="mt-1 text-xs font-medium leading-5 text-slate-800">{dataset?.dataset_name ?? "Not reported"}</div></div>
                              <div className="min-w-0"><div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Frequency</div><div className="mt-1"><span className="inline-flex rounded-full border border-blue-100 bg-blue-50 px-2 py-1 text-[10px] font-semibold text-blue-800">{formatUiLabel(itemSeries.frequency)}</span></div></div>
                              <div className="min-w-0"><div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Native unit</div><div className="mt-1 text-xs font-medium leading-5 text-slate-800">{itemSeries.native_unit || "Not reported"}</div></div>
                            </div>
                            <div className="grid grid-cols-1 gap-3 border-t border-slate-100 pt-3 sm:grid-cols-2">
                              <div className="min-w-0"><div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Currency denomination</div><div className={`mt-1 text-xs font-semibold ${currencyValue === "Not configured" ? "text-amber-700" : "text-slate-800"}`}>{currencyValue}</div>{currencyDetail ? <p className="mt-1 text-[10px] text-slate-500">{currencyDetail}</p> : currencyValue === "Not applicable" ? <p className="mt-1 text-[10px] text-slate-400">The native unit is not currency-denominated.</p> : null}</div>
                              <div className="min-w-0"><div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Producer authority</div><div className="mt-1 text-xs font-medium leading-5 text-slate-800">{itemSeries.producer_authority || "Not reported"}</div><p className="mt-1 text-[10px] text-slate-500">Distributed through {source?.source_name ?? "unreported source"}</p></div>
                            </div>
                            <div className="flex flex-wrap items-start justify-between gap-2 border-t border-slate-100 pt-3">
                              <div className="min-w-0"><div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Directional interpretation</div><div className="mt-1"><StatusPill value={roleConfigured ? itemSeries.directional_role : "NOT_CONFIGURED"} /></div></div>
                              <div className="max-w-md text-right text-[10px] leading-4 text-slate-500">{roleConfigured ? "A methodology role is recorded; consult its approved definition before interpreting direction." : "Awaiting an approved, series-specific interpretation methodology."}</div>
                            </div>
                          </div>
                        </article>
                      );
                    })}
                  </div>
                ) : (
                  <EmptyState title="No matching series" description="No enabled series match the selected search and filters. Clear one or more filters to restore the full catalog." />
                )}
              </Panel>
            </>
          ) : null}
          {section === "observations" ? (
            <>
              <Panel title="Observation query" description="The default view returns current records only. Historical vintages are preserved separately and are not mixed into this current-record view.">
                <form onSubmit={queryObservations} className="grid gap-3 md:grid-cols-2 xl:grid-cols-[1.1fr_1.4fr_1fr_1fr_auto] xl:items-end">
                  <SelectField label="Market dimension" value={dimensionFilter} onChange={(value) => { setDimensionFilter(value); setSeriesFilter(""); }} options={[{ value: "", label: "All dimensions" }, ...dimensions.map((row) => ({ value: row.dimension_code, label: row.display_name }))]} />
                  <SelectField label="Series" value={seriesFilter} onChange={setSeriesFilter} options={[{ value: "", label: "All series" }, ...series.filter((row) => !dimensionFilter || row.dimension_code === dimensionFilter).map((row) => ({ value: row.id, label: `${formatSeriesIdentifier(row.series_code)} · ${row.series_name}` }))]} />
                  <TextField label="Observation start" type="date" value={startDate} onChange={setStartDate} />
                  <TextField label="Observation end" type="date" value={endDate} onChange={setEndDate} />
                  <ActionButton type="submit" disabled={observationPaging}><Search className="h-3.5 w-3.5" />Apply filters</ActionButton>
                </form>
              </Panel>
              <InfoNotice>
                Source-vintage dates and source-release timestamps provide point-in-time availability evidence. An observation date alone or an unknown availability basis does not establish that a record was available by a historical cutoff. “Ingested at” is TTL receipt time, displayed in the current workspace time zone; it is not a provider publication timestamp.
              </InfoNotice>
              <Panel
                title="Current observations"
                description={`Showing ${observationTotal === 0 ? 0 : observationOffset + 1}–${Math.min(observationOffset + rows.length, observationTotal)} of ${observationTotal.toLocaleString()} current observations`}
                action={(
                  <label className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-500">
                    Rows per page
                    <select
                      value={observationPageSize}
                      disabled={observationPaging}
                      onChange={(event) => void fetchObservationPage(0, Number(event.target.value), appliedObservationFilters)}
                      className="min-h-9 rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-medium normal-case tracking-normal text-slate-800 outline-none focus:border-slate-400 focus:ring-2 focus:ring-slate-100 disabled:opacity-50"
                    >
                      {OBSERVATION_PAGE_SIZES.map((size) => <option key={size} value={size}>{size}</option>)}
                    </select>
                  </label>
                )}
              >
                <ObservationTable rows={rows as MarketEnvironmentObservation[]} series={series} datasets={datasets} sources={sources} />
                <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
                  <div className="text-[11px] text-slate-500">
                    Page <span className="font-semibold tabular-nums text-slate-800">{Math.floor(observationOffset / observationPageSize) + 1}</span> of <span className="font-semibold tabular-nums text-slate-800">{Math.max(1, Math.ceil(observationTotal / observationPageSize))}</span>
                    <span className="mx-2 text-slate-300">|</span>
                    Current records only
                  </div>
                  <div className="flex items-center gap-2">
                    <ActionButton variant="light" disabled={observationOffset === 0 || observationPaging} onClick={() => void fetchObservationPage(Math.max(0, observationOffset - observationPageSize), observationPageSize, appliedObservationFilters)}>
                      <ChevronLeft className="h-3.5 w-3.5" />Previous
                    </ActionButton>
                    <ActionButton variant="light" disabled={observationOffset + observationPageSize >= observationTotal || observationPaging} onClick={() => void fetchObservationPage(observationOffset + observationPageSize, observationPageSize, appliedObservationFilters)}>
                      Next<ChevronRight className="h-3.5 w-3.5" />
                    </ActionButton>
                  </div>
                </div>
              </Panel>
            </>
          ) : null}
          {section === "releases" ? (
            <>
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <MetricCard label="Registered release records" value={releaseSummary.total} note={`${releaseSummary.providers_represented} providers represented in the current filter`} tone="blue" />
                <MetricCard label="With provider timestamp" value={releaseSummary.with_publication_timestamp} note="Provider-supplied release or update timestamp" tone="indigo" />
                <MetricCard label="With reference period" value={releaseSummary.with_reference_period} note="Both reference-period boundaries recorded" tone="emerald" />
                <MetricCard label="With source vintage" value={releaseSummary.with_vintage} note="Provider vintage date recorded" tone="violet" />
              </div>
              <Panel title="Find and filter release records" description="Search provider, dataset, series or source key. Date filters apply only to provider-supplied timestamps; TTL ingestion time is never substituted.">
                <form onSubmit={queryReleases} className="grid gap-3 md:grid-cols-2 xl:grid-cols-[1.55fr_1.2fr_1fr_1fr_1.25fr_auto] xl:items-end">
                  <TextField label="Search release records" value={releaseSearch} onChange={setReleaseSearch} placeholder="Release, provider, series or source key" />
                  <SelectField label="Provider authority" value={releaseSourceFilter} onChange={setReleaseSourceFilter} options={[{ value: "", label: "All available providers" }, ...sources.map((row) => ({ value: row.source_code, label: `${formatUiLabel(row.source_code)} · ${row.source_name}` }))]} />
                  <TextField label="Timestamp from" type="date" value={releasePublishedFrom} onChange={setReleasePublishedFrom} />
                  <TextField label="Timestamp to" type="date" value={releasePublishedTo} onChange={setReleasePublishedTo} />
                  <SelectField label="Metadata completeness" value={releaseMetadataStatus} onChange={setReleaseMetadataStatus} options={[{ value: "all", label: "All metadata states" }, { value: "publication_missing", label: "Provider timestamp not supplied" }, { value: "reference_period_missing", label: "Reference period incomplete" }, { value: "vintage_missing", label: "Vintage not supplied" }]} />
                  <ActionButton type="submit" disabled={releasePaging}><Search className="h-3.5 w-3.5" />Apply</ActionButton>
                </form>
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                  <p className="text-[11px] leading-5 text-slate-600">Provider release or update timestamps are shown only when supplied by the source. Missing metadata is identified explicitly.</p>
                  <button type="button" onClick={() => {
                    setReleaseSearch(""); setReleaseSourceFilter(""); setReleasePublishedFrom(""); setReleasePublishedTo(""); setReleaseMetadataStatus("all");
                    void fetchReleasePage(0, releasePageSize, {});
                  }} className="text-xs font-semibold text-blue-800 hover:text-blue-950">Clear filters</button>
                </div>
              </Panel>
              <Panel
                title="Provider release and vintage register"
                description="Provider release identity, source-supplied timestamp, reference-period coverage and source-vintage evidence. The original release key remains available in record provenance."
                action={
                  <label className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-600">
                    Rows per page
                    <select value={releasePageSize} onChange={(event) => void fetchReleasePage(0, Number(event.target.value), appliedReleaseFilters)} disabled={releasePaging} className="min-h-9 rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-semibold normal-case tracking-normal text-slate-800 outline-none focus:border-slate-400 focus:ring-2 focus:ring-slate-100 disabled:opacity-50">
                      {RELEASE_PAGE_SIZES.map((size) => <option key={size} value={size}>{size}</option>)}
                    </select>
                  </label>
                }
              >
                {rows.length ? (
                  <div className="overflow-hidden rounded-xl border border-slate-200">
                    <div className="max-h-[680px] overflow-y-auto overflow-x-hidden">
                      <table className="w-full table-fixed border-separate border-spacing-0 text-left">
                        <colgroup>
                          <col style={{ width: "24%" }} /><col style={{ width: "19%" }} /><col style={{ width: "15%" }} />
                          <col style={{ width: "18%" }} /><col style={{ width: "10%" }} /><col style={{ width: "14%" }} />
                        </colgroup>
                        <thead className="sticky top-0 z-20 bg-slate-100/95 backdrop-blur-sm">
                          <tr>
                            { ["Release identity", "Provider and data product", "Provider timestamp", "Reference period", "Source vintage", "Record provenance"].map((label) => (
                              <th key={label} className="sticky top-0 border-b border-slate-300 bg-slate-100 px-3 py-3 text-[9px] font-bold uppercase tracking-[0.13em] text-slate-700">{label}</th>
                            )) }
                          </tr>
                        </thead>
                        <tbody>
                          {(rows as MarketEnvironmentRelease[]).map((release) => {
                            const metadata = release.release_metadata ?? {};
                            const nameBasis = releaseNameBasis(release);
                            const periodBasis = releasePeriodBasis(release);
                            const hasPublished = Boolean(release.published_at);
                            const hasReference = Boolean(release.reference_period_start && release.reference_period_end);
                            const hasVintage = Boolean(release.vintage_date);
                            const isExpanded = expandedReleaseId === release.id;
                            const authority = String(sources.find((source) => source.id === release.source_id)?.authority_class ?? "").toUpperCase();
                            const accent = authority.includes("MULTILATERAL") ? "border-l-indigo-500" : authority.includes("CENTRAL_BANK") ? "border-l-blue-600" : authority.includes("DISTRIBUTION") ? "border-l-violet-500" : "border-l-teal-600";
                            const referenceText = release.reference_period_start && release.reference_period_end
                              ? release.reference_period_start === release.reference_period_end
                                ? formatReleaseDate(release.reference_period_start, formatDateOnly)
                                : `${formatReleaseDate(release.reference_period_start, formatDateOnly)} to ${formatReleaseDate(release.reference_period_end, formatDateOnly)}`
                              : release.reference_period_start
                                ? `${formatReleaseDate(release.reference_period_start, formatDateOnly)} to end not supplied`
                                : "Reference period not recovered";
                            return (
                              <Fragment key={release.id}>
                                <tr className={`align-top transition-colors ${isExpanded ? "bg-indigo-50/30" : "bg-white even:bg-slate-50/35 hover:bg-slate-50/80"}`}>
                                <td className={`border-b-2 border-slate-300 border-l-[3px] ${accent} px-3 py-3.5`}>
                                  <div className="break-words text-xs font-semibold leading-5 text-slate-950">{release.release_name || release.series_name || release.dataset_name || "Release identity not supplied"}</div>
                                  <div className="mt-1"><span className={`inline-flex rounded-full border px-2 py-0.5 text-[9px] font-semibold ${nameBasis.startsWith("Derived") ? "border-indigo-200 bg-indigo-50 text-indigo-800" : "border-slate-200 bg-slate-50 text-slate-700"}`}>{nameBasis}</span></div>
                                </td>
                                <td className="border-b-2 border-slate-300 px-3 py-3.5">
                                  <div className="break-words text-xs font-semibold leading-5 text-slate-900">{release.source_name || (release.source_code ? formatUiLabel(release.source_code) : "Provider not reported")}</div>
                                  <div className="mt-1 break-words text-[11px] font-medium leading-4 text-slate-700">{release.dataset_name || "Dataset not reported"}</div>
                                  <div className="mt-1 break-words text-[10px] leading-4 text-slate-600">{release.series_name || (release.series_code ? formatSeriesIdentifier(release.series_code) : "Series not linked")}</div>
                                </td>
                                <td className="border-b-2 border-slate-300 px-3 py-3.5">
                                  {hasPublished ? <><div className="text-xs font-semibold tabular-nums leading-5 text-slate-900">{formatTimestamp(release.published_at)}</div><div className="mt-1 text-[10px] font-medium leading-4 text-emerald-800">Source-supplied timestamp</div></> : <><div className="text-xs font-semibold leading-5 text-slate-700">Not supplied by source</div><div className="mt-1 text-[10px] leading-4 text-slate-600">TTL ingestion time is not used as a substitute.</div></>}
                                </td>
                                <td className="border-b-2 border-slate-300 px-3 py-3.5">
                                  <div className="text-xs font-semibold leading-5 text-slate-900">{referenceText}</div>
                                  <div className="mt-1 text-[10px] font-medium leading-4 text-slate-600">{periodBasis}</div>
                                  {!hasReference ? <div className="mt-1 text-[10px] leading-4 text-amber-800">Period boundary requires source metadata or linked observation evidence.</div> : null}
                                </td>
                                <td className="border-b-2 border-slate-300 px-3 py-3.5">
                                  {hasVintage ? <><div className="text-xs font-semibold tabular-nums text-slate-900">{formatReleaseDate(release.vintage_date, formatDateOnly)}</div><div className="mt-1 text-[10px] leading-4 text-emerald-800">Source vintage</div></> : <><div className="text-xs font-medium leading-5 text-slate-700">Not supplied</div><div className="mt-1 text-[10px] leading-4 text-slate-600">No source vintage recorded.</div></>}
                                </td>
                                <td className="border-b-2 border-slate-300 px-3 py-3.5">
                                  <div className="flex flex-wrap gap-1">
                                    <StatusPill value={hasPublished ? "PUBLICATION_RECORDED" : "PUBLICATION_NOT_SUPPLIED"} />
                                    <StatusPill value={hasReference ? "REFERENCE_PERIOD_RECORDED" : "REFERENCE_PERIOD_INCOMPLETE"} />
                                  </div>
                                  <button
                                    type="button"
                                    aria-expanded={isExpanded}
                                    aria-controls={`release-provenance-${release.id}`}
                                    onClick={() => setExpandedReleaseId(isExpanded ? null : release.id)}
                                    className="mt-2 inline-flex min-h-8 items-center gap-1.5 rounded-md px-2 py-1 text-[10px] font-semibold text-blue-800 transition-colors hover:bg-blue-50 hover:text-blue-950 focus:outline-none focus:ring-2 focus:ring-blue-200"
                                  >
                                    <span aria-hidden="true" className="inline-flex h-4 w-4 items-center justify-center rounded-full border border-blue-200 bg-white text-[11px] leading-none">{isExpanded ? "−" : "+"}</span>
                                    {isExpanded ? "Hide source key and metadata" : "Inspect source key and metadata"}
                                  </button>
                                </td>
                              </tr>
                              {isExpanded ? (
                                <tr className="bg-slate-50">
                                  <td colSpan={6} className="border-b-[3px] border-l-[3px] border-l-indigo-500 border-t border-t-indigo-200 bg-gradient-to-r from-indigo-50/70 via-slate-50 to-white px-4 py-4 md:px-5">
                                    <div id={`release-provenance-${release.id}`} className="space-y-3">
                                      <div className="flex flex-wrap items-center justify-between gap-2">
                                        <div>
                                          <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-indigo-800">Full-width record provenance</div>
                                          <div className="mt-1 text-xs font-semibold text-slate-900">Source identifiers and provider metadata</div>
                                        </div>
                                        <span className="rounded-full border border-indigo-200 bg-white px-2.5 py-1 text-[10px] font-semibold text-indigo-800">Original source values preserved</span>
                                      </div>
                                      <div className="grid gap-3 md:grid-cols-3">
                                        <div className="min-w-0 rounded-lg border border-slate-300 bg-white p-3">
                                          <div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-600">Source release key</div>
                                          <code className="mt-1.5 block break-all text-[11px] font-medium leading-5 text-slate-900">{release.source_release_key}</code>
                                        </div>
                                        <div className="min-w-0 rounded-lg border border-slate-300 bg-white p-3">
                                          <div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-600">Source record identifier</div>
                                          <code className="mt-1.5 block break-all text-[11px] font-medium leading-5 text-slate-900">{release.source_id}</code>
                                        </div>
                                        <div className="min-w-0 rounded-lg border border-slate-300 bg-white p-3">
                                          <div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-600">TTL record creation</div>
                                          <div className="mt-1.5 text-[11px] font-medium leading-5 text-slate-900">{release.created_at ? formatTimestamp(release.created_at) : "Not recorded"}</div>
                                          <div className="mt-1 text-[10px] leading-4 text-slate-600">TTL persistence time; not provider publication time.</div>
                                        </div>
                                      </div>
                                      <div className="overflow-hidden rounded-lg border border-slate-300 bg-white">
                                        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-3 py-2.5">
                                          <div className="text-[10px] font-bold uppercase tracking-[0.12em] text-slate-700">Raw provider metadata</div>
                                          <div className="text-[10px] text-slate-600">{Object.keys(metadata).length} metadata fields</div>
                                        </div>
                                        <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words bg-slate-50 px-4 py-3 font-mono text-[10px] leading-5 text-slate-800">{JSON.stringify(metadata, null, 2)}</pre>
                                      </div>
                                    </div>
                                  </td>
                                </tr>
                              ) : null}
                              </Fragment>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ) : (
                  <EmptyState title="No release records match this query" description="No source release records match the selected provider, timestamp window and metadata filters. Clear the filters or broaden the search period." />
                )}
                <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-4">
                  <div className="text-[11px] text-slate-600">
                    Showing <span className="font-semibold tabular-nums text-slate-900">{releaseTotal ? releaseOffset + 1 : 0}–{Math.min(releaseOffset + rows.length, releaseTotal)}</span> of <span className="font-semibold tabular-nums text-slate-900">{releaseTotal}</span> release records
                    <span className="mx-2 text-slate-400">|</span>
                    Page <span className="font-semibold tabular-nums text-slate-900">{Math.floor(releaseOffset / releasePageSize) + 1}</span> of <span className="font-semibold tabular-nums text-slate-900">{Math.max(1, Math.ceil(releaseTotal / releasePageSize))}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <ActionButton variant="light" disabled={releaseOffset === 0 || releasePaging} onClick={() => void fetchReleasePage(Math.max(0, releaseOffset - releasePageSize), releasePageSize, appliedReleaseFilters)}><ChevronLeft className="h-3.5 w-3.5" />Previous</ActionButton>
                    <ActionButton variant="light" disabled={releaseOffset + releasePageSize >= releaseTotal || releasePaging} onClick={() => void fetchReleasePage(releaseOffset + releasePageSize, releasePageSize, appliedReleaseFilters)}>Next<ChevronRight className="h-3.5 w-3.5" /></ActionButton>
                  </div>
                </div>
              </Panel>
            </>
          ) : null}
          {section === "analytics" ? <AnalyticsView workspaceId={workspaceId} series={series} datasets={datasets} sources={sources} dimensions={dimensions} indicators={rows as MarketEnvironmentIndicator[]} hiddenSeriesIds={hiddenSeriesIds} refresh={() => load(true)} /> : null}
          {section === "states" ? <StatesView workspaceId={workspaceId} dimensions={dimensions} states={rows as MarketEnvironmentState[]} snapshots={stateSnapshots} totalSnapshots={stateSnapshotTotal} refresh={refreshStates} /> : null}
          {section === "acquisition" ? <AcquisitionView
            workspaceId={workspaceId}
            datasets={datasets}
            series={series}
            sources={sources}
            runs={runs}
            runTotal={acquisitionRunTotal}
            runOffset={acquisitionRunOffset}
            runLimit={acquisitionRunLimit}
            runPaging={acquisitionRunPaging}
            runHasNext={acquisitionRunHasNext}
            runHasPrevious={acquisitionRunHasPrevious}
            onPage={fetchAcquisitionRunPage}
            refresh={() => fetchAcquisitionRunPage(acquisitionRunOffset)}
          /> : null}
          {section === "claim-context" ? <ClaimContextView workspaceId={workspaceId} /> : null}
          {section === "audit" ? <AuditEventsView events={rows as MarketEnvironmentAuditEvent[]} /> : null}
        </>
      )}
    </div>
  );
}
