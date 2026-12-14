"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  ArrowUpRight,
  Globe2,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import Navbar from "@/components/Navbar";
import type {
  DashboardMarketEnvironmentContextData,
  DashboardMarketEnvironmentContextResponse,
} from "@/lib/dashboard-v2-api";
import { useMarketEnvironmentRegionalTime } from "@/components/market-environment/MarketEnvironmentUI";

type Props = { workspaceId: number };

function countLabel(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value)
    ? value.toLocaleString()
    : "Not reported";
}

function humanize(value: string | null | undefined): string {
  if (!value) return "Not reported";
  return value
    .toLowerCase()
    .replace(/[_-]+/g, " ")
    .replace(/\b[a-z]/g, (letter) => letter.toUpperCase());
}

function ScopeLabel({ children }: { children: string }) {
  return (
    <span className="inline-flex items-center rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[8px] font-bold uppercase tracking-[0.12em] text-slate-500">
      {children}
    </span>
  );
}

function SectionHeading({ eyebrow, title, detail }: { eyebrow: string; title: string; detail: string }) {
  return (
    <div className="mb-3">
      <p className="mb-1 text-[9px] font-bold uppercase tracking-[0.17em] text-slate-400">{eyebrow}</p>
      <h2 className="text-base font-semibold tracking-tight text-slate-950">{title}</h2>
      <p className="mt-1 max-w-5xl text-xs leading-5 text-slate-500">{detail}</p>
    </div>
  );
}

function MetricCard({ label, value, detail }: { label: string; value: number | string; detail: string }) {
  return (
    <article className="rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <p className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-400">{label}</p>
      <p className="mt-2 text-2xl font-semibold tabular-nums tracking-tight text-slate-950">{typeof value === "number" ? countLabel(value) : value}</p>
      <p className="mt-1 text-[10px] leading-4 text-slate-500">{detail}</p>
    </article>
  );
}

function CurrencyItem({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className="min-w-0 border-b border-slate-100 pb-3 last:border-b-0 last:pb-0">
      <p className="text-[9px] font-bold uppercase tracking-wide text-slate-400">{label}</p>
      <p className="mt-1 break-words text-xs font-semibold text-slate-900">{value}</p>
      <p className="mt-0.5 text-[10px] leading-4 text-slate-500">{detail}</p>
    </div>
  );
}

function StateCard({ state, formatDateOnly, formatTimestamp }: {
  state: DashboardMarketEnvironmentContextData["global_dimension_states"]["states"][number];
  formatDateOnly: (value?: string | null, fallback?: string) => string;
  formatTimestamp: (value?: string | Date | null) => string;
}) {
  const hasCoverage = typeof state.series_observed === "number" && typeof state.series_expected === "number";
  return (
    <article className="flex h-full min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.035)]">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-[8px] font-bold uppercase tracking-[0.13em] text-slate-400">{state.dimension_code}</p>
          <h3 className="mt-1 text-sm font-semibold text-slate-950">{state.display_name}</h3>
        </div>
        <span className={`shrink-0 rounded-md border px-2 py-1 text-[8px] font-bold uppercase tracking-wide ${state.has_current_global_state ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-amber-200 bg-amber-50 text-amber-900"}`}>
          {state.has_current_global_state ? "In latest snapshot" : "Not in latest snapshot"}
        </span>
      </div>
      {state.has_current_global_state ? (
        <>
          <div className="mt-3 grid grid-cols-2 gap-2">
            <div className="rounded-lg bg-slate-50 p-2.5">
              <p className="text-[8px] font-bold uppercase tracking-wide text-slate-400">Coverage state</p>
              <p className="mt-1 break-words text-xs font-semibold text-slate-900">{humanize(state.state_label)}</p>
            </div>
            <div className="rounded-lg bg-slate-50 p-2.5">
              <p className="text-[8px] font-bold uppercase tracking-wide text-slate-400">Freshness assessment</p>
              <p className="mt-1 break-words text-xs font-semibold text-slate-900">{humanize(state.freshness_status ?? "NOT_ASSESSED")}</p>
              {state.freshness_status === "NOT_ASSESSED" ? (
                <p className="mt-1 text-[9px] leading-4 text-slate-500">Frequency-based thresholds are not configured.</p>
              ) : null}
            </div>
            <div className="rounded-lg bg-slate-50 p-2.5">
              <p className="text-[8px] font-bold uppercase tracking-wide text-slate-400">Confidence band</p>
              <p className="mt-1 break-words text-xs font-semibold text-slate-900">{humanize(state.confidence_band)}</p>
            </div>
          </div>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 text-[10px] text-slate-500">
            <span>{hasCoverage ? `${countLabel(state.series_observed)} / ${countLabel(state.series_expected)} series observed` : "Series coverage not reported"}</span>
            <span>As of {formatDateOnly(state.as_of_date, "Not recorded")}</span>
          </div>
          <p className="mt-1 text-[9px] text-slate-400">Snapshot generated {formatTimestamp(state.generated_at)}</p>
        </>
      ) : (
        <p className="mt-3 rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-3 text-[10px] leading-4 text-slate-500">
          This dimension is not represented in the selected latest GLOBAL snapshot. Older snapshots are not merged into this view, and the Dashboard does not calculate or materialize a replacement state.
        </p>
      )}
    </article>
  );
}

function AcquisitionPanel({ data, formatTimestamp }: {
  data: DashboardMarketEnvironmentContextData["workspace_acquisition"];
  formatTimestamp: (value?: string | Date | null) => string;
}) {
  const entries = Object.entries(data.status_counts).sort((left, right) => right[1] - left[1]);
  const total = entries.reduce((sum, [, count]) => sum + count, 0);
  return (
    <article className="rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-400">Workspace operational history</p>
          <h3 className="mt-1 text-sm font-semibold text-slate-950">Acquisition runs</h3>
          <p className="mt-1 text-[10px] leading-4 text-slate-500">Only runs requested by workspace {data.workspace_id} are included.</p>
        </div>
        <ScopeLabel>Workspace</ScopeLabel>
      </div>
      <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
        {[
          ["Total", data.total_runs],
          ["Succeeded", data.succeeded_runs],
          ["Failed", data.failed_runs],
          ["In progress", data.pending_runs + data.running_runs],
        ].map(([label, value]) => (
          <div key={String(label)} className="rounded-lg bg-slate-50 p-3">
            <p className="text-[8px] font-bold uppercase tracking-wide text-slate-400">{label}</p>
            <p className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{countLabel(Number(value))}</p>
          </div>
        ))}
      </div>
      {entries.length ? (
        <div className="mt-4 space-y-2.5">
          {entries.map(([status, count]) => (
            <div key={status}>
              <div className="flex items-center justify-between gap-3 text-[10px]">
                <span className="text-slate-600">{humanize(status)}</span>
                <span className="font-semibold tabular-nums text-slate-900">{countLabel(count)}</span>
              </div>
              <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-100">
                <div className="h-full rounded-full bg-blue-600" style={{ width: `${total > 0 ? Math.max(2, (count / total) * 100) : 0}%` }} />
              </div>
            </div>
          ))}
        </div>
      ) : (
        <p className="mt-4 rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-xs text-slate-500">No visible workspace acquisition runs have been recorded.</p>
      )}
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3 text-[10px] text-slate-500">
        <span>Last successful run: <strong className="font-semibold text-slate-800">{formatTimestamp(data.last_success_at)}</strong></span>
        <Link href={`/workspace/${data.workspace_id}/market-environment/acquisition`} className="inline-flex items-center gap-1 font-semibold text-blue-700 hover:text-blue-900">
          Open acquisition history <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
        </Link>
      </div>
    </article>
  );
}

function SummaryPanel({ data, workspaceId }: { data: DashboardMarketEnvironmentContextData; workspaceId: number }) {
  const { formatTimestamp, formatDateOnly } = useMarketEnvironmentRegionalTime();
  const c = data.catalogue;
  const readiness = data.provider_readiness;
  const observations = data.observation_currency;
  const releases = data.release_currency;
  const dimensions = data.global_dimension_states;

  const quickLinks = [
    ["Sources", "sources", "Source authority and provenance"],
    ["Datasets", "datasets", "Dataset coverage and lineage"],
    ["Series", "series", "Canonical indicators and frequency"],
    ["Observations", "observations", "Current observations and vintages"],
    ["Releases", "releases", "Publisher release history"],
    ["Dimension states", "states", "Persisted GLOBAL snapshots"],
    ["Acquisition", "acquisition", "Workspace collection history"],
    ["Claim context", "claim-context", "Exact claim/version snapshots"],
    ["Audit events", "audit", "Domain change history"],
  ] as const;

  return (
    <div className="space-y-6" aria-live="polite">
      <section>
        <SectionHeading
          eyebrow="Canonical catalogue coverage"
          title="Market Environment source and series footprint"
          detail="Catalogue counts represent visible platform-global domain configuration. They are not workspace-specific entitlements or evidence of current provider connectivity."
        />
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <MetricCard label="Enabled dimensions" value={c.enabled_dimensions} detail="Canonical Market Environment dimensions" />
          <MetricCard label="Enabled sources" value={c.sources_enabled} detail={`${countLabel(c.sources_total)} visible catalogue sources`} />
          <MetricCard label="Enabled datasets" value={c.datasets_enabled} detail={`${countLabel(c.datasets_total)} visible catalogue datasets`} />
          <MetricCard label="Enabled series" value={c.series_enabled} detail={`${countLabel(c.series_total)} visible canonical series`} />
        </div>
      </section>

      <section className="grid items-start gap-3 xl:grid-cols-2">
        <article className="rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-400">Source configuration and recorded evidence</p>
              <h3 className="mt-1 text-sm font-semibold text-slate-950">Provider readiness</h3>
              <p className="mt-1 text-[10px] leading-4 text-slate-500">Connector presence and recorded acquisition history only. Credential readiness is not assessed.</p>
            </div>
            <ScopeLabel>Platform global</ScopeLabel>
          </div>
          <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3">
            {[
              ["Connectors configured", readiness.connectors_configured],
              ["Recorded success", readiness.last_recorded_success],
              ["Recent failure", readiness.recent_failure],
              ["Not tested", readiness.not_tested],
              ["Not configured", readiness.not_configured],
              ["Disabled", readiness.disabled],
              ["Credential readiness not assessed", readiness.credential_readiness_not_assessed],
            ].map(([label, value]) => (
              <div key={String(label)} className="rounded-lg bg-slate-50 p-3">
                <p className="text-[8px] font-bold uppercase tracking-wide text-slate-400">{label}</p>
                <p className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{countLabel(Number(value))}</p>
              </div>
            ))}
          </div>
          <p className="mt-3 text-[10px] leading-4 text-slate-500">{readiness.interpretation}</p>
        </article>

        <article className="rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-400">Temporal provenance</p>
              <h3 className="mt-1 text-sm font-semibold text-slate-950">Observation and release currency</h3>
              <p className="mt-1 text-[10px] leading-4 text-slate-500">Reference periods, source publication/vintage, and TTL ingestion are distinct timestamps.</p>
            </div>
            <ScopeLabel>Platform global</ScopeLabel>
          </div>
          <div className="mt-4 grid gap-4 sm:grid-cols-2">
            <div className="space-y-3">
              <p className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Current observations</p>
              <div className="rounded-lg bg-slate-50 p-3">
                <p className="text-2xl font-semibold tabular-nums text-slate-950">{countLabel(observations.current_observations)}</p>
                <p className="mt-1 text-[10px] text-slate-500">Across {countLabel(observations.series_with_current_observations)} series</p>
              </div>
              <CurrencyItem label="Observation period" value={formatDateOnly(observations.latest_observation_period_start, "Not established")} detail="When the underlying market value applies" />
              <CurrencyItem label="Observed at" value={formatTimestamp(observations.latest_observed_at)} detail="Source observation timestamp" />
              <CurrencyItem label="Released at" value={formatTimestamp(observations.latest_released_at)} detail="Source-reported observation release time" />
              <CurrencyItem label="TTL ingested at" value={formatTimestamp(observations.latest_ingested_at)} detail="When TTL persisted the current observation" />
            </div>
            <div className="space-y-3">
              <p className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Source releases</p>
              <div className="rounded-lg bg-slate-50 p-3">
                <p className="text-2xl font-semibold tabular-nums text-slate-950">{countLabel(releases.total_releases)}</p>
                <p className="mt-1 text-[10px] text-slate-500">Visible release records</p>
              </div>
              <CurrencyItem label="Latest publication" value={formatTimestamp(releases.latest_published_at)} detail="Publisher publication timestamp" />
              <CurrencyItem label="Reference period end" value={formatDateOnly(releases.latest_reference_period_end, "Not established")} detail="Period represented by the release" />
              <CurrencyItem label="Latest vintage date" value={formatDateOnly(releases.latest_vintage_date, "Not established")} detail="Source revision/vintage marker" />
              <CurrencyItem label="Release recorded" value={formatTimestamp(releases.latest_recorded_at)} detail="TTL release-register record time" />
            </div>
          </div>
        </article>
      </section>

      <section>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <SectionHeading
            eyebrow="Persisted dimension snapshots"
            title="Global market dimension coverage"
            detail="Coverage states come from one source-owned, persisted GLOBAL snapshot. They are not directional market conditions, workspace-specific assessments, an aggregated market score, or a Dashboard-generated regime verdict."
          />
          <ScopeLabel>GLOBAL scope only</ScopeLabel>
        </div>
        <div className="mb-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <MetricCard label="Enabled dimensions" value={dimensions.enabled_dimensions} detail="Canonical dimension catalogue" />
          <MetricCard label="Dimensions with snapshot" value={dimensions.dimensions_with_state} detail="Latest persisted GLOBAL state exists" />
          <MetricCard label="Dimensions without snapshot" value={Math.max(0, dimensions.enabled_dimensions - dimensions.dimensions_with_state)} detail="No latest GLOBAL state returned" />
          <MetricCard
            label="Latest snapshot date"
            value={formatDateOnly(dimensions.latest_snapshot_as_of_date, "Not available")}
            detail={dimensions.latest_snapshot_id ? `${countLabel(dimensions.snapshot_dimension_count)} dimensions represented in the selected GLOBAL snapshot` : "No GLOBAL snapshot is available"}
          />
        </div>
        {dimensions.latest_snapshot_id ? (
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3">
            <div>
              <p className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-400">Snapshot-level coherence</p>
              <p className="mt-1 text-xs font-semibold text-slate-900">{humanize(dimensions.snapshot_coherence_status)}</p>
            </div>
            <p className="max-w-2xl text-[10px] leading-4 text-slate-500">This is one cross-dimension result for the selected GLOBAL snapshot, not an independent assessment of each dimension.</p>
          </div>
        ) : null}
        {dimensions.latest_snapshot_id && !dimensions.snapshot_is_complete ? (
          <div className="mb-3 rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-3 text-[10px] leading-5 text-amber-950">
            The latest GLOBAL snapshot contains {countLabel(dimensions.snapshot_dimension_count)} of {countLabel(dimensions.enabled_dimensions)} enabled dimensions. Missing dimensions are intentionally shown without state; older snapshots are not mixed into this view. A complete view requires a new GLOBAL materialization from the enabled dimension catalogue.
          </div>
        ) : null}
        {dimensions.states.length ? (
          <div className="grid items-stretch gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {dimensions.states.map((state) => (
              <StateCard key={state.dimension_code} state={state} formatDateOnly={formatDateOnly} formatTimestamp={formatTimestamp} />
            ))}
          </div>
        ) : (
          <p className="rounded-xl border border-dashed border-slate-300 bg-white px-4 py-6 text-center text-xs text-slate-500">No enabled canonical dimensions were returned.</p>
        )}
      </section>

      <section>
        <SectionHeading
          eyebrow="Workspace operating activity"
          title="Acquisition activity"
          detail="Acquisition status is read from records requested by this workspace only. It is not the platform-global provider catalogue or a live connector status."
        />
        <AcquisitionPanel data={data.workspace_acquisition} formatTimestamp={formatTimestamp} />
      </section>

      <section className="rounded-xl border border-blue-100 bg-blue-50/60 p-5">
        <div className="flex items-start gap-3">
          <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-blue-800" aria-hidden="true" />
          <div className="min-w-0">
            <h2 className="text-[10px] font-bold uppercase tracking-[0.14em] text-blue-950">Interpretation and ownership boundary</h2>
            <div className="mt-3 grid gap-2 sm:grid-cols-2">
              {[
                ["Universal market score", humanize(data.governance_boundaries.universal_market_score)],
                ["Causal attribution", humanize(data.governance_boundaries.causal_attribution)],
                ["Regime classification", humanize(data.governance_boundaries.regime_classification)],
                ["Claim scope authority", humanize(data.governance_boundaries.claim_scope_authority)],
                ["Provider connectivity basis", humanize(data.governance_boundaries.provider_connectivity_basis)],
              ].map(([label, value]) => (
                <div key={label} className="flex items-start justify-between gap-3 border-b border-blue-100/80 py-2 last:border-b-0">
                  <span className="text-[10px] text-blue-900/70">{label}</span>
                  <span className="text-right text-[10px] font-semibold text-blue-950">{value}</span>
                </div>
              ))}
            </div>
            <p className="mt-3 text-[10px] leading-5 text-blue-950/80">Market Environment contributes externally observed context. It does not verify an institutional claim, establish causation, set investment suitability or make capital-allocation decisions. Claim Operations owns claim scope, and exact claim/version context remains in its governed workflow.</p>
          </div>
        </div>
        {data.limitations.length ? (
          <ul className="mt-4 list-disc space-y-1 rounded-lg border border-blue-100 bg-white/70 px-4 py-3 pl-8 text-[10px] leading-5 text-blue-950/80">
            {data.limitations.map((item) => <li key={item}>{item}</li>)}
          </ul>
        ) : null}
      </section>

      <section>
        <SectionHeading
          eyebrow="Domain drill-down"
          title="Continue to Market Environment"
          detail="Open the owning Market Environment module for source records, provider configuration, observation and release registers, acquisition workflows and exact claim-context snapshots. Dashboard does not invoke those workflows."
        />
        <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
          {quickLinks.map(([label, section, detail]) => (
            <Link key={section} href={`/workspace/${workspaceId}/market-environment/${section}`} className="group flex min-w-0 items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-3 shadow-[0_1px_2px_rgba(15,23,42,0.03)] transition hover:border-blue-300 hover:bg-blue-50/30">
              <span className="min-w-0">
                <span className="block text-xs font-semibold text-slate-900">{label}</span>
                <span className="mt-0.5 block text-[9px] text-slate-500">{detail}</span>
              </span>
              <ArrowUpRight className="h-4 w-4 shrink-0 text-slate-400 group-hover:text-blue-700" aria-hidden="true" />
            </Link>
          ))}
        </div>
      </section>
    </div>
  );
}

export default function MarketEnvironmentContextClient({ workspaceId }: Props) {
  const [response, setResponse] = useState<DashboardMarketEnvironmentContextResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadSequence, setReloadSequence] = useState(0);
  const { formatTimestamp } = useMarketEnvironmentRegionalTime();

  const load = useCallback(async (isActive: () => boolean) => {
    setLoading(true);
    setError(null);
    try {
      if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
        throw new Error("A valid workspace ID is required.");
      }
      // Use the shared authenticated transport directly. This avoids the
      // stale/mismatched named export observed in the Market Environment page.
      const result = await apiFetch<DashboardMarketEnvironmentContextResponse>(
        `/workspaces/${workspaceId}/dashboard/v2/market-environment-context`,
        { method: "GET", cache: "no-store" },
      );
      if (isActive()) setResponse(result);
    } catch (caught) {
      if (isActive()) {
        // Keep the last successful projection visible when a refresh fails.
        setError(caught instanceof Error ? caught.message : "The Market Environment context could not be loaded.");
      }
    } finally {
      if (isActive()) setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    let current = true;
    void load(() => current);
    return () => { current = false; };
  }, [load, reloadSequence]);

  const source = response?.source;
  const data = response?.data;
  const sourceUnavailable = Boolean(source && source.status !== "available");
  const requestTime = source?.retrieved_at ?? data?.generated_at ?? null;
  const metricValue = (value: number | null | undefined) =>
    data ? countLabel(value) : loading ? "Loading" : "Not reported";

  return (
    <>
      <a
        href="#market-environment-context-main"
        className="sr-only z-50 rounded-md bg-white px-3 py-2 text-sm font-semibold text-blue-800 shadow focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
      >
        Skip to main content
      </a>
      <Navbar workspaceId={workspaceId} />
      <main
        id="market-environment-context-main"
        tabIndex={-1}
        className="min-h-screen scroll-mt-4 bg-slate-50"
      >
        <div className="mx-auto w-full max-w-[1680px] px-4 py-5 sm:px-6 lg:px-8">
          <div className="space-y-4 pb-8">
            <header className="overflow-hidden rounded-2xl bg-slate-950 text-white shadow-[0_16px_40px_rgba(15,23,42,0.12)]">
              <div className="grid gap-5 px-5 py-5 sm:px-7 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end lg:px-9 lg:py-7">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded border border-white/20 bg-white/10 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.18em] text-slate-200">Trading Truth Layer</span>
                    <span className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">Market Environment</span>
                    <span className="rounded border border-emerald-300/30 bg-emerald-300/10 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.16em] text-emerald-200">Read-only context</span>
                  </div>
                  <h1 className="mt-4 text-2xl font-semibold tracking-tight sm:text-3xl lg:text-[34px]">Market Environment Context</h1>
                  <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">
                    Governed visibility into macroeconomic and market observations, source coverage, release vintages and persisted dimension conditions. Global data coverage remains separate from this workspace&apos;s acquisition activity.
                  </p>
                  <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-[9px] font-medium uppercase tracking-[0.13em] text-slate-400">
                    <span>Workspace / {workspaceId}</span>
                    <span>Platform-global catalogue and observations</span>
                    {requestTime ? <span>Retrieved / {formatTimestamp(requestTime)}</span> : <span>Projection / Awaiting source response</span>}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-3 lg:justify-end">
                  <div className="rounded-lg border border-white/15 bg-white/5 px-3 py-2">
                    <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Access mode</p>
                    <p className="mt-1 text-xs font-semibold text-slate-100">Read only</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setReloadSequence((value) => value + 1)}
                    disabled={loading}
                    aria-busy={loading}
                    aria-describedby="market-context-refresh-status"
                    aria-label={loading ? "Refreshing Market Environment context" : "Refresh Market Environment context"}
                    className="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg border border-blue-300/30 bg-blue-500 px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-950 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
                    {loading ? "Refreshing..." : "Refresh context"}
                  </button>
                  <span id="market-context-refresh-status" className="sr-only" role="status" aria-live="polite" aria-atomic="true">
                    {loading
                      ? response
                        ? "Refreshing Market Environment context. The last successful projection remains visible."
                        : "Loading Market Environment context."
                      : error
                        ? "The Market Environment context refresh failed."
                        : ""}
                  </span>
                </div>
              </div>
              <div className="grid grid-cols-2 border-t border-white/10 bg-white/[0.035] sm:grid-cols-4">
                <div className="border-r border-white/10 px-5 py-3 sm:px-7">
                  <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Enabled sources</p>
                  <p className="mt-1 text-lg font-semibold tabular-nums text-white">{metricValue(data?.catalogue.sources_enabled)}</p>
                  <p className="mt-1 text-[9px] text-slate-500">Platform global</p>
                </div>
                <div className="border-r border-white/10 px-5 py-3 sm:px-7">
                  <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Enabled datasets</p>
                  <p className="mt-1 text-lg font-semibold tabular-nums text-white">{metricValue(data?.catalogue.datasets_enabled)}</p>
                  <p className="mt-1 text-[9px] text-slate-500">Platform global</p>
                </div>
                <div className="border-r border-white/10 px-5 py-3 sm:px-7">
                  <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Enabled series</p>
                  <p className="mt-1 text-lg font-semibold tabular-nums text-white">{metricValue(data?.catalogue.series_enabled)}</p>
                  <p className="mt-1 text-[9px] text-slate-500">Platform global</p>
                </div>
                <div className="px-5 py-3 sm:px-7">
                  <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Workspace runs</p>
                  <p className="mt-1 text-lg font-semibold tabular-nums text-white">{metricValue(data?.workspace_acquisition.total_runs)}</p>
                  <p className="mt-1 text-[9px] text-slate-500">Workspace scoped</p>
                </div>
              </div>
            </header>

            <nav aria-label="Breadcrumb" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-[10px]">
              <div className="flex flex-wrap items-center gap-2">
                <Link href={`/workspace/${workspaceId}/dashboard`} className="font-medium text-blue-700 hover:text-blue-900">Institutional Overview</Link>
                <span className="text-slate-300" aria-hidden="true">/</span>
                <span className="font-medium text-slate-800" aria-current="page">Market Environment Context</span>
              </div>
              <span className="text-slate-400">Platform-global catalogue ≠ institution-specific assessment</span>
            </nav>

            {error ? (
              <section className="rounded-xl border border-rose-200 bg-white p-5 shadow-sm" role="alert">
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div>
                    <p className="text-[10px] font-bold uppercase tracking-[0.16em] text-rose-700">Data retrieval issue</p>
                    <h2 className="mt-1 text-sm font-semibold text-slate-950">The Market Environment projection could not be refreshed</h2>
                    <p className="mt-2 max-w-3xl text-xs leading-5 text-slate-600">
                      {error}
                      {response ? " The last successfully retrieved projection remains visible; its source timestamp has not changed." : " No projection values are inferred."}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setReloadSequence((value) => value + 1)}
                    disabled={loading}
                    className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    Retry request
                  </button>
                </div>
              </section>
            ) : null}

            {loading && !response ? (
              <div className="rounded-xl border border-slate-200 bg-white px-5 py-10 text-center" role="status" aria-live="polite">
                <RefreshCw className="mx-auto h-5 w-5 animate-spin text-blue-600" aria-hidden="true" />
                <p className="mt-3 text-sm font-semibold text-slate-800">Loading Market Environment context</p>
                <p className="mt-1 text-xs text-slate-500">Retrieving one authorized, read-only Dashboard projection.</p>
              </div>
            ) : null}

            {sourceUnavailable ? (
              <section className="rounded-xl border border-amber-200 bg-amber-50 p-5" role="status">
                <p className="text-xs font-semibold text-amber-950">{source?.status === "not_authorized" ? "Market Environment access restricted" : "Market Environment source unavailable"}</p>
                <p className="mt-1 text-xs leading-5 text-amber-900">{source?.limitation_message || "No Market Environment metrics are reported for this request."}</p>
                {source?.limitation_code ? <p className="mt-2 text-[9px] font-semibold uppercase tracking-wide text-amber-800">{source.limitation_code}</p> : null}
              </section>
            ) : null}

            {data ? (
              <div aria-busy={loading}>
                <SummaryPanel data={data} workspaceId={workspaceId} />
              </div>
            ) : null}

            {!loading && !data && !error && !sourceUnavailable ? (
              <div className="rounded-xl border border-dashed border-slate-300 bg-white px-5 py-8 text-center text-xs text-slate-500">The source did not return a Market Environment projection. No counts are inferred.</div>
            ) : null}

            <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-3 text-[9px] text-slate-400">
              <span className="inline-flex items-center gap-1.5"><Globe2 className="h-3 w-3" aria-hidden="true" /> Platform-global context is not an institution-specific assessment.</span>
              <span>Workspace / {workspaceId} · Dashboard V2 · Source-owned projections</span>
            </footer>
          </div>
        </div>
      </main>
    </>
  );
}
