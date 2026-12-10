"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Activity, Database, RefreshCw, ShieldCheck } from "lucide-react";
import Link from "next/link";
import type {
  MarketEnvironmentAcquisitionRun,
  MarketEnvironmentDataset,
  MarketEnvironmentDimension,
  MarketEnvironmentOverview as OverviewData,
  MarketEnvironmentProviderReadiness,
  MarketEnvironmentSource,
  MarketEnvironmentSeries,
  MarketEnvironmentState,
} from "../../lib/market-environment-api";
import { marketEnvironmentApi } from "../../lib/market-environment-api";
import WorkspaceRequestFailureNotice from "../WorkspaceRequestFailureNotice";
import {
  filterProviderReadinessSummary,
  filterVisibleMarketEnvironmentAcquisitionRuns,
  filterVisibleMarketEnvironmentDatasets,
  filterVisibleMarketEnvironmentSeries,
  filterVisibleMarketEnvironmentSources,
  filterVisibleProviderReadiness,
  getHiddenMarketEnvironmentDatasetIds,
  getHiddenMarketEnvironmentSourceIds,
} from "./MarketEnvironmentVisibility";
import {
  ActionButton,
  DataTable,
  ExternalLink,
  InfoNotice,
  LoadingState,
  MetricCard,
  PageHeading,
  Panel,
  StatusPill,
  useMarketEnvironmentRegionalTime,
  formatUiLabel,
} from "./MarketEnvironmentUI";

function safeCount(value: number | undefined | null) {
  return typeof value === "number" && Number.isFinite(value) ? value.toLocaleString() : "Not reported";
}

function providerHealthLabel(value: string) {
  const labels: Record<string, string> = {
    LAST_SUCCESSFUL: "Successful acquisition recorded",
    NOT_TESTED: "Not yet tested",
    CREDENTIALS_MISSING: "Credentials missing",
    LICENSE_REQUIRED: "Entitlement required",
    RECENT_FAILURE: "Most recent outcome failed",
    DISABLED: "Disabled",
    NOT_CONFIGURED: "Connector not configured",
  };
  return labels[value] ?? formatUiLabel(value);
}

function runPeriod(
  run: MarketEnvironmentAcquisitionRun,
  formatDateOnly: (value?: string | null, fallback?: string) => string,
): string {
  const start = run.requested_start_date ? formatDateOnly(run.requested_start_date, "Start not supplied") : "Start not supplied";
  const end = run.requested_end_date ? formatDateOnly(run.requested_end_date, "Latest available") : "Latest available";
  return `${start} – ${end}`;
}

function RunMetric({ label, value, tone = "slate" }: { label: string; value: number | string; tone?: "slate" | "blue" | "emerald" | "amber" }) {
  const tones = {
    slate: "bg-slate-50 text-slate-900",
    blue: "bg-blue-50 text-blue-950",
    emerald: "bg-emerald-50 text-emerald-950",
    amber: "bg-amber-50 text-amber-950",
  };
  return (
    <div className={`min-w-0 rounded-lg px-3 py-2.5 ${tones[tone]}`}>
      <div className="text-[9px] font-bold uppercase tracking-[0.1em] opacity-65">{label}</div>
      <div className="mt-1 text-lg font-semibold tabular-nums">{value}</div>
    </div>
  );
}

function ReadinessDetail({ row }: { row: MarketEnvironmentProviderReadiness }) {
  return (
    <details className="min-w-[180px]">
      <summary className="cursor-pointer text-xs font-semibold text-blue-700">Inspect readiness</summary>
      <div className="mt-2 space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3 text-[11px] leading-5 text-slate-600">
        <div><span className="font-semibold text-slate-800">Source authority:</span> {row.producer_authority || "Not separately specified"}</div>
        <div><span className="font-semibold text-slate-800">Authority class:</span> {formatUiLabel(row.authority_class)}</div>
        <div><span className="font-semibold text-slate-800">Authentication:</span> {formatUiLabel(row.authentication_type)}</div>
        <div><span className="font-semibold text-slate-800">Licensing:</span> {formatUiLabel(row.licensing_class)} / {formatUiLabel(row.licensing_status)}</div>
        <div><span className="font-semibold text-slate-800">Connector:</span> {row.connector_present ? (row.connector_enabled ? "Registered and enabled" : "Registered but disabled") : "No connector record"}</div>
        <div><span className="font-semibold text-slate-800">Credential configuration:</span> {formatUiLabel(row.credential_status)}</div>
        {row.required_env_names.length ? <div><span className="font-semibold text-slate-800">Environment variables:</span> <span className="font-mono">{row.required_env_names.join(", ")}</span></div> : null}
        {row.missing_env_names.length ? <div className="text-amber-800"><span className="font-semibold">Missing variables:</span> <span className="font-mono">{row.missing_env_names.join(", ")}</span></div> : null}
        {row.last_error_code ? <div className="text-rose-700"><span className="font-semibold">Last recorded error:</span> {formatUiLabel(row.last_error_code)}</div> : null}
        <div className="flex flex-wrap gap-3 border-t border-slate-200 pt-2">
          <ExternalLink href={row.documentation_url}>Documentation</ExternalLink>
          {row.terms_url ? <ExternalLink href={row.terms_url}>Terms</ExternalLink> : null}
          <ExternalLink href={row.base_url}>Provider endpoint</ExternalLink>
        </div>
      </div>
    </details>
  );
}

export default function MarketEnvironmentOverview({ workspaceId }: { workspaceId: number }) {
  const { formatTimestamp, formatDateOnly } = useMarketEnvironmentRegionalTime();
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [dimensions, setDimensions] = useState<MarketEnvironmentDimension[]>([]);
  const [sources, setSources] = useState<MarketEnvironmentSource[]>([]);
  const [datasets, setDatasets] = useState<MarketEnvironmentDataset[]>([]);
  const [series, setSeries] = useState<MarketEnvironmentSeries[]>([]);
  const [states, setStates] = useState<MarketEnvironmentState[]>([]);
  const [runs, setRuns] = useState<MarketEnvironmentAcquisitionRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [requestFailure, setRequestFailure] = useState<unknown | null>(null);

  const load = useCallback(async (quiet = false) => {
    if (quiet) setRefreshing(true);
    else setLoading(true);
    setRequestFailure(null);
    try {
      const [overviewResult, dimensionRows, stateRows, runRows, sourceRows, datasetRows, seriesRows] = await Promise.all([
        marketEnvironmentApi.getOverview(workspaceId),
        marketEnvironmentApi.getDimensions(workspaceId),
        marketEnvironmentApi.getStates(workspaceId, "GLOBAL", 12),
        marketEnvironmentApi.getAcquisitionRuns(workspaceId, 8),
        marketEnvironmentApi.getSources(workspaceId),
        marketEnvironmentApi.getDatasets(workspaceId),
        marketEnvironmentApi.getSeries(workspaceId),
      ]);
      setOverview(overviewResult);
      setDimensions(dimensionRows);
      setStates(overviewResult.latest_states?.length ? overviewResult.latest_states : stateRows);
      setRuns(runRows);
      setSources(sourceRows);
      setDatasets(datasetRows);
      setSeries(seriesRows);
    } catch (err) {
      setRequestFailure(err);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [workspaceId]);

  useEffect(() => { void load(); }, [load]);

  const visibleSources = useMemo(() => filterVisibleMarketEnvironmentSources(sources), [sources]);
  const visibleDatasets = useMemo(() => filterVisibleMarketEnvironmentDatasets(datasets, sources), [datasets, sources]);
  const visibleSeries = useMemo(() => filterVisibleMarketEnvironmentSeries(series, datasets, sources), [series, datasets, sources]);
  const hiddenSourceIds = useMemo(() => getHiddenMarketEnvironmentSourceIds(sources), [sources]);
  const hiddenDatasetIds = useMemo(() => getHiddenMarketEnvironmentDatasetIds(datasets, sources), [datasets, sources]);
  const visibleRuns = useMemo(() => filterVisibleMarketEnvironmentAcquisitionRuns(runs, hiddenSourceIds, hiddenDatasetIds), [runs, hiddenSourceIds, hiddenDatasetIds]);
  const sourceById = useMemo(() => new Map(visibleSources.map((item) => [item.id, item])), [visibleSources]);
  const datasetById = useMemo(() => new Map(visibleDatasets.map((item) => [item.id, item])), [visibleDatasets]);
  const stateByDimension = useMemo(() => new Map(states.map((item) => [item.dimension_code, item])), [states]);
  const readiness = overview?.provider_readiness;
  const allReadinessItems = readiness?.items ?? [];
  const readinessItems = useMemo(() => filterVisibleProviderReadiness(allReadinessItems), [allReadinessItems]);
  const readinessSummary = useMemo(
    () => filterProviderReadinessSummary(readiness?.summary, allReadinessItems, readinessItems),
    [readiness?.summary, allReadinessItems, readinessItems],
  );

  if (loading) return <LoadingState label="Loading Market Environment operating picture…" />;

  if (!overview) {
    return (
      <div className="space-y-4">
        <WorkspaceRequestFailureNotice
          error={requestFailure ?? new Error("Market Environment overview could not be loaded.")}
          areaLabel="Market Environment overview"
          fallbackMessage="TTL could not retrieve the Market Environment operating picture."
          onRetry={() => void load()}
        />
      </div>
    );
  }

  const dataHealth = overview.data_health;
  const acquisitionSummary = overview.acquisition_summary;
  const latestStateAsOf = states.reduce<string | null>((latest, state) => {
    const candidate = String(state.as_of_date || "").slice(0, 10);
    return candidate && (!latest || candidate > latest) ? candidate : latest;
  }, null);
  const latestObservationPeriod = dataHealth?.latest_observation_period
    ? String(dataHealth.latest_observation_period).slice(0, 10)
    : null;
  const stateSnapshotBehindObservations = Boolean(
    latestStateAsOf && latestObservationPeriod && latestStateAsOf < latestObservationPeriod,
  );
  const inProgressRuns = (acquisitionSummary?.pending ?? 0) + (acquisitionSummary?.running ?? 0);

  return (
    <div className="space-y-6">
      <PageHeading
        eyebrow="Institutional macro and market-data infrastructure"
        title="Market data operating picture"
        description="A governed view of source authority, provider configuration, observed market data, dimension coverage and workspace acquisition activity. External context is descriptive; it does not establish claim truth, causality or investment decisions."
        actions={<ActionButton variant="light" onClick={() => void load(true)} disabled={refreshing}><RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />Refresh</ActionButton>}
      />
      {requestFailure ? (
        <WorkspaceRequestFailureNotice
          error={requestFailure}
          areaLabel="Market Environment overview"
          fallbackMessage="TTL could not refresh the Market Environment operating picture."
          onRetry={() => void load(true)}
        />
      ) : null}

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        <MetricCard tone="blue" label="Market dimensions" value={safeCount(overview.dimensions)} note="Enabled canonical dimensions · platform catalog" />
        <MetricCard tone="indigo" label="Available sources" value={safeCount(visibleSources.length)} note="Authorities and distribution routes available in this interface" />
        <MetricCard tone="violet" label="Datasets" value={safeCount(visibleDatasets.length)} note="Available provider-specific acquisition units" />
        <MetricCard tone="cyan" label="Catalogued series" value={safeCount(visibleSeries.length)} note="Available configured series definitions" />
        <MetricCard tone="emerald" label="Current observations" value={safeCount(dataHealth?.current_observations)} note="Platform-wide current source records" />
        <MetricCard tone="amber" label="Series with observations" value={safeCount(dataHealth?.series_with_observations)} note="Distinct series represented by current records" />
      </div>

      <Panel
        title="Provider readiness and source authority"
        description="Platform-global source and connector configuration. Credential presence is not a connectivity test; a successful recorded acquisition is the evidence of provider operation."
        action={<Link href={`/workspace/${workspaceId}/market-environment/connectors`} className="text-xs font-semibold text-blue-700">Manage connectors →</Link>}
      >
        {readinessSummary ? (
          <div className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-4">
            <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Sources</div><div className="mt-1 text-lg font-semibold tabular-nums">{safeCount(readinessSummary.total)}</div></div>
            <div className="rounded-lg bg-emerald-50/70 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-emerald-700">Successful</div><div className="mt-1 text-lg font-semibold tabular-nums text-emerald-800">{safeCount(readinessSummary.last_successful)}</div></div>
            <div className="rounded-lg bg-blue-50/70 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-blue-700">Credentials configured</div><div className="mt-1 text-lg font-semibold tabular-nums text-blue-900">{safeCount(readinessSummary.credentials_configured)}</div></div>
            <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">No key required</div><div className="mt-1 text-lg font-semibold tabular-nums">{safeCount(readinessSummary.credentials_not_required)}</div></div>
            <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Not tested</div><div className="mt-1 text-lg font-semibold tabular-nums">{safeCount(readinessSummary.not_tested)}</div></div>
            <div className="rounded-lg bg-amber-50 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-amber-800">Credentials missing</div><div className="mt-1 text-lg font-semibold tabular-nums text-amber-900">{safeCount(readinessSummary.credentials_missing)}</div></div>
            <div className="rounded-lg bg-amber-50 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-amber-800">Entitlement required</div><div className="mt-1 text-lg font-semibold tabular-nums text-amber-900">{safeCount(readinessSummary.license_required)}</div></div>
            <div className="rounded-lg bg-rose-50 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-rose-700">Recent failure</div><div className="mt-1 text-lg font-semibold tabular-nums text-rose-800">{safeCount(readinessSummary.recent_failure)}</div></div>
          </div>
        ) : (
          <InfoNotice>The backend has not supplied a provider-readiness projection yet. Source registration must not be interpreted as a successful connection.</InfoNotice>
        )}
        {readinessItems.length ? (
          <DataTable
            rows={readinessItems as unknown[]}
            rowKey={(row) => String(row.source_id)}
            columns={[
              { key: "source_name", label: "Source / distribution route", className: "min-w-[210px]", render: (value, row) => <div><div className="font-semibold text-slate-900">{String(value ?? "—")}</div><div className="mt-0.5 text-[10px] text-slate-400">{formatUiLabel(row.source_code ?? "")}</div></div> },
              { key: "producer_authority", label: "Producer authority", className: "min-w-[190px]" },
              { key: "credential_status", label: "Credential setup", render: (value) => <StatusPill value={value} /> },
              { key: "health_status", label: "Recorded operating status", className: "min-w-[190px]", render: (value) => <div className="space-y-1"><StatusPill value={value} /><div className="text-[10px] text-slate-500">{providerHealthLabel(String(value ?? ""))}</div></div> },
              { key: "last_success_at", label: "Last successful acquisition", className: "min-w-[170px]", render: (value) => value ? formatTimestamp(String(value)) : <span className="text-slate-400">Not established</span> },
              { key: "source_id", label: "Inspection", render: (_value, row) => <ReadinessDetail row={row as unknown as MarketEnvironmentProviderReadiness} /> },
            ]}
            emptyTitle="No provider readiness records"
          />
        ) : null}
        <div className="mt-4 space-y-2"><InfoNotice>{readiness?.interpretation ?? "A connector marked enabled is configured for use; that status does not prove an external endpoint is currently reachable."} This view performs no live provider calls and never returns credential values.</InfoNotice><p className="text-[10px] text-slate-400">Provider records and linked market-data objects shown here are limited to sources currently available for use in this interface.</p></div>
      </Panel>

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1.45fr)_minmax(310px,0.75fr)]">
        <Panel
          title="Market dimension coverage"
          description="The twelve dimensions describe observed data coverage and condition. They are not a composite market score or a directional market call."
          action={<Link href={`/workspace/${workspaceId}/market-environment/states`} className="text-xs font-semibold text-blue-700">Inspect dimension states →</Link>}
        >
          {stateSnapshotBehindObservations ? (
            <div role="status" className="mb-4 rounded-xl border border-amber-200 bg-amber-50/80 px-4 py-3">
              <div className="text-xs font-semibold text-amber-950">Persisted dimension states predate the latest observations.</div>
              <p className="mt-1 text-xs leading-5 text-amber-900/80">
                The latest available state snapshot is {latestStateAsOf}; the latest observed market period is {latestObservationPeriod}. Observations acquired after the snapshot are not reflected in its coverage figures. Create a new global snapshot before interpreting current dimension coverage.
              </p>
              <Link href={`/workspace/${workspaceId}/market-environment/states`} className="mt-2 inline-flex text-xs font-semibold text-amber-950 underline underline-offset-2">Open Dimension States →</Link>
            </div>
          ) : null}
          {dimensions.length ? (
            <div className="grid gap-3 md:grid-cols-2">
              {dimensions.map((dimension) => {
                const state = stateByDimension.get(dimension.dimension_code);
                return (
                  <Link key={dimension.dimension_code} href={`/workspace/${workspaceId}/market-environment/states?dimension=${encodeURIComponent(dimension.dimension_code)}`} className="block rounded-xl border border-slate-200 p-3.5 transition hover:border-slate-300 hover:bg-slate-50/60">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="text-[10px] font-bold uppercase tracking-[0.1em] text-slate-400">{dimension.display_name}</div>
                        <div className="mt-1 text-sm font-semibold text-slate-900">{state ? formatUiLabel(state.state_label) : "No state snapshot"}</div>
                      </div>
                      <StatusPill value={state?.freshness_status ?? "NOT_ESTABLISHED"} />
                    </div>
                    <p className="mt-2 line-clamp-2 text-[11px] leading-4 text-slate-500">{dimension.description}</p>
                    <div className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-[10px] text-slate-500">
                      <span>{state ? `${state.series_observed}/${state.series_expected} series observed` : "Coverage snapshot not materialized"}</span>
                      {state ? <><span>·</span><span>Confidence: {formatUiLabel(state.confidence_band)}</span><span>·</span><span>Coherence: {formatUiLabel(state.coherence_status)}</span></> : null}
                    </div>
                    {state ? <div className="mt-2 truncate text-[9px] text-slate-400">As of {formatUiLabel(state.scope_code)} · {formatDateOnly(String(state.as_of_date))} · Snapshot {state.snapshot_id ? `${state.snapshot_id.slice(0, 8)}…` : "ID not supplied"}</div> : null}
                  </Link>
                );
              })}
            </div>
          ) : (
            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-5 py-8 text-center">
              <Database className="mx-auto h-5 w-5 text-slate-400" />
              <div className="mt-2 text-sm font-semibold text-slate-800">Canonical dimension catalog unavailable</div>
              <p className="mt-1 text-xs leading-5 text-slate-500">The dimensions endpoint returned no enabled dimensions.</p>
            </div>
          )}
        </Panel>

        <div className="space-y-5">
          <Panel title="Data currency and operating scope" description="Platform-global observation coverage is distinct from workspace acquisition history.">
            <div className="space-y-3">
              <div className="flex items-start justify-between gap-3 border-b border-slate-100 pb-3"><div><div className="text-xs text-slate-500">Latest observation period</div><div className="mt-1 text-sm font-semibold text-slate-900">{dataHealth?.latest_observation_period ? formatDateOnly(String(dataHealth.latest_observation_period)) : "Not established"}</div><div className="text-[10px] text-slate-400">When the underlying market value was measured</div></div><Activity className="h-4 w-4 text-slate-400" /></div>
              <div className="border-b border-slate-100 pb-3"><div className="text-xs text-slate-500">Latest ingestion</div><div className="mt-1 text-sm font-semibold text-slate-900">{dataHealth?.latest_ingested_at ? formatTimestamp(dataHealth.latest_ingested_at) : "Not established"}</div><div className="text-[10px] text-slate-400">When TTL retrieved and persisted a current observation</div></div>
              <div className="flex items-start justify-between gap-3"><div><div className="text-xs text-slate-500">Workspace acquisition history</div><div className="mt-1 text-sm font-semibold text-slate-900">{safeCount(acquisitionSummary?.total)} runs</div><div className="text-[10px] text-slate-400">{safeCount(acquisitionSummary?.succeeded)} succeeded · {safeCount(acquisitionSummary?.failed)} failed</div></div><Link href={`/workspace/${workspaceId}/market-environment/acquisition`} className="text-xs font-semibold text-blue-700">Open runs →</Link></div>
            </div>
          </Panel>

          <Panel title="Interpretation and governance boundaries" description="Enforced limits on what this domain is permitted to conclude.">
            <div className="space-y-3">
              <div className="flex items-start justify-between gap-3 border-b border-slate-100 pb-2"><span className="text-xs text-slate-500">Universal market score</span><span className="text-right text-xs font-semibold text-slate-800">Rejected for core V2</span></div>
              <div className="flex items-start justify-between gap-3 border-b border-slate-100 pb-2"><span className="text-xs text-slate-500">Causal attribution</span><span className="text-right text-xs font-semibold text-slate-800">Not established by context</span></div>
              <div className="flex items-start justify-between gap-3 border-b border-slate-100 pb-2"><span className="text-xs text-slate-500">Regime classification</span><span className="text-right text-xs font-semibold text-slate-800">Research-gated</span></div>
              <div className="flex items-start justify-between gap-3"><span className="text-xs text-slate-500">Claim scope authority</span><span className="text-right text-xs font-semibold text-slate-800">Claim Operations</span></div>
            </div>
            <div className="mt-4"><InfoNotice>Market context is attached only when relevant to a defined institutional claim. External conditions do not verify a claim, establish causation or make capital-allocation decisions.</InfoNotice></div>
          </Panel>
        </div>
      </div>

      <section
        aria-label="Recent acquisition activity"
        className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm shadow-slate-900/[0.02]"
      >
        <div
          role="region"
          aria-label="Scrollable recent acquisition activity"
          tabIndex={0}
          className="max-h-[680px] overflow-y-auto overflow-x-hidden overscroll-contain [scrollbar-gutter:stable]"
        >
          <div
            className="sticky top-0 z-30 border-b border-slate-200 bg-white shadow-sm"
            style={{ position: "sticky", top: 0, zIndex: 30 }}
          >
            <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-5 py-4">
              <div className="min-w-0">
                <h3 className="text-sm font-semibold text-slate-900">Recent acquisition activity</h3>
                <p className="mt-1 text-xs leading-5 text-slate-500">
                  The eight most recent workspace-scoped collection runs. Each record shows its provider, dataset, requested period, execution metrics and any failure diagnostic.
                </p>
              </div>
              <Link href={`/workspace/${workspaceId}/market-environment/acquisition`} className="shrink-0 text-xs font-semibold text-blue-700">Manage acquisition →</Link>
            </div>
            <div className="px-5 pb-4 pt-3">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-5">
                <RunMetric label="Total runs" value={safeCount(acquisitionSummary?.total)} />
                <RunMetric label="Succeeded" value={safeCount(acquisitionSummary?.succeeded)} tone="emerald" />
                <RunMetric label="Failed" value={safeCount(acquisitionSummary?.failed)} tone="amber" />
                <RunMetric label="Pending / running" value={safeCount(inProgressRuns)} tone="blue" />
                <div className="min-w-0 rounded-lg bg-slate-50 px-3 py-2.5">
                  <div className="text-[9px] font-bold uppercase tracking-[0.1em] text-slate-500">Last success</div>
                  <div className="mt-1 text-xs font-semibold leading-5 text-slate-900">{acquisitionSummary?.last_success_at ? formatTimestamp(acquisitionSummary.last_success_at) : "Not established"}</div>
                </div>
              </div>
            </div>
          </div>
          <div className="p-5 pt-4">
            {visibleRuns.length ? (
              <div className="space-y-3">
                {visibleRuns.map((run) => {
                  const source = run.source_id ? sourceById.get(run.source_id) : undefined;
                  const dataset = run.dataset_id ? datasetById.get(run.dataset_id) : undefined;
                  const hasDiagnostic = Boolean(run.error_code || run.error_message);
                  const seriesText = run.requested_series_codes?.length
                    ? run.requested_series_codes.map((code) => formatUiLabel(code)).join(", ")
                    : "Series not supplied";
                  return (
                    <article key={run.id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm shadow-slate-900/[0.015]">
                      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                            <span className="text-sm font-semibold text-slate-950">{source?.source_name ?? "Provider not supplied"}</span>
                            <span className="text-slate-300">/</span>
                            <span className="text-sm text-slate-700">{dataset?.dataset_name ?? "Dataset not supplied"}</span>
                          </div>
                          <div className="mt-2 grid grid-cols-1 gap-x-6 gap-y-1.5 md:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)]">
                            <div className="min-w-0">
                              <span className="mr-2 text-[10px] font-semibold uppercase tracking-[0.08em] text-slate-400">Run ID</span>
                              <code title={`Full run ID: ${run.id}`} className="font-mono text-[12px] font-semibold tracking-[0.01em] text-slate-800 sm:text-[13px]">Run {run.id.slice(0, 8)}</code>
                            </div>
                            <div className="min-w-0">
                              <span className="mr-2 text-[10px] font-semibold uppercase tracking-[0.08em] text-slate-400">Requested period</span>
                              <span className="text-[13px] font-semibold tabular-nums text-slate-800">{runPeriod(run, formatDateOnly)}</span>
                            </div>
                          </div>
                        </div>
                        <div className="shrink-0"><StatusPill value={run.status} /></div>
                      </div>
                      <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-5">
                        <RunMetric label="Attempts" value={run.attempt_count} />
                        <RunMetric label="Received" value={run.records_received} tone="blue" />
                        <RunMetric label="Inserted" value={run.records_inserted} tone="emerald" />
                        <RunMetric label="Revised" value={run.records_revised} />
                        <RunMetric label="Unchanged" value={run.records_unchanged} />
                      </div>
                      <div className="mt-3 flex flex-col gap-1 border-t border-slate-100 pt-2 text-[10px] leading-4 text-slate-500 sm:flex-row sm:items-start sm:justify-between">
                        <span className="min-w-0 break-words">Requested series: <span className="text-slate-700">{seriesText}</span></span>
                        <span className="shrink-0">{run.completed_at ? `Completed ${formatTimestamp(run.completed_at)}` : run.started_at ? `Started ${formatTimestamp(run.started_at)}` : "Not yet executed"}</span>
                      </div>
                      {hasDiagnostic ? (
                        <details className="mt-3 rounded-lg border border-rose-200 bg-rose-50/70 px-3 py-2">
                          <summary className="cursor-pointer text-xs font-semibold text-rose-800">View failure diagnostic · {formatUiLabel(run.error_code ?? "Failure detail")}</summary>
                          <p className="mt-2 whitespace-normal break-words text-[11px] leading-5 text-rose-900">{String(run.error_message || "No additional provider message was supplied.").replace(/_/g, " ")}</p>
                        </details>
                      ) : null}
                    </article>
                  );
                })}
              </div>
            ) : (
              <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-5 py-8 text-center">
                <div className="text-sm font-semibold text-slate-800">No workspace acquisition runs</div>
                <p className="mt-1 text-xs leading-5 text-slate-500">No collection run has been recorded for this workspace. A registered source or series does not imply that acquisition has occurred.</p>
              </div>
            )}
          </div>
        </div>
      </section>

      <Panel title="Canonical market-dimension catalog" description="The controlled vocabulary and methodology stage of the twelve dimensions. Operational coverage is reported separately above." action={<Link href={`/workspace/${workspaceId}/market-environment/series`} className="text-xs font-semibold text-blue-700">Browse configured series →</Link>}>
        <DataTable
          rows={dimensions as unknown[]}
          columns={[
            { key: "display_order", label: "#", className: "w-12" },
            { key: "display_name", label: "Dimension", className: "min-w-[190px]", render: (value) => <span className="font-semibold text-slate-900">{String(value ?? "—")}</span> },
            { key: "description", label: "Scope / definition", className: "min-w-[340px]", render: (value) => <p className="max-w-[620px] whitespace-normal break-words text-xs leading-5 text-slate-600">{String(value ?? "Definition not supplied")}</p> },
            { key: "methodology_status", label: "Methodology stage", render: (value) => <StatusPill value={value} /> },
            { key: "core_dimension", label: "Classification", render: (value) => <StatusPill value={value === true ? "CORE" : "NON_CORE"} /> },
          ]}
          emptyTitle="Dimension catalog unavailable"
        />
      </Panel>

      <div className="flex items-start gap-2 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-[11px] leading-5 text-slate-600">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-slate-500" />
        <p><span className="font-semibold text-slate-800">Data-scope note.</span> Source, connector and catalog readiness is platform-global; current observation counts are platform-global; acquisition history shown here is workspace-specific. The Overview does not perform live endpoint checks or substitute sample observations.</p>
      </div>
    </div>
  );
}
