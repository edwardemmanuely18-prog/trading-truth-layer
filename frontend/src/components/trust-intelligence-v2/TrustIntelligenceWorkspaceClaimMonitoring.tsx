"use client";

import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";
import { SectionCard, StateBadge } from "./TrustIntelligencePrimitives";
import {
  asRecord,
  isRecord,
  pick,
  recordArray,
  stringValue,
  titleCase,
} from "./TrustIntelligenceUtils";
import type { DomainPayload } from "./TrustIntelligenceDataBoundary";

const PILLARS = [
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

type RecordValue = Record<string, unknown>;

function formatValue(value: unknown, fallback = "Unavailable"): string {
  if (value === null || value === undefined || value === "") return fallback;
  if (typeof value === "number" && Number.isFinite(value)) {
    return value.toLocaleString("en-US");
  }
  return stringValue(value, fallback);
}

function chronologyLabel(value: unknown, formatTs: (value: unknown, fallback?: string) => string): string {
  return formatTs(value, "Date not recorded");
}

function profileMap(data: DomainPayload): Record<string, RecordValue> {
  const value = data.pillar_intelligence;
  if (!isRecord(value)) return {};
  return Object.fromEntries(
    Object.entries(value).filter(([, item]) => isRecord(item)),
  ) as Record<string, RecordValue>;
}

function sortSeries(series: RecordValue[]): RecordValue[] {
  return [...series].sort((a, b) => {
    const aTime = String(a.chronology_at ?? "");
    const bTime = String(b.chronology_at ?? "");
    if (aTime && bTime) return aTime.localeCompare(bTime);
    if (aTime) return -1;
    if (bTime) return 1;
    return Number(a.series_id ?? 0) - Number(b.series_id ?? 0);
  });
}

function sortVersions(versions: RecordValue[]): RecordValue[] {
  return [...versions].sort((a, b) => {
    const av = Number(a.version_number ?? 0);
    const bv = Number(b.version_number ?? 0);
    if (av !== bv) return av - bv;
    const at = String(a.created_at ?? a.updated_at ?? "");
    const bt = String(b.created_at ?? b.updated_at ?? "");
    return at.localeCompare(bt);
  });
}

function seriesCountLabel(profile: RecordValue): string {
  const linked = formatValue(profile.linked_succession_series_count, "Not supplied");
  const independent = formatValue(profile.independent_series_count, "Not supplied");
  return `${linked} linked · ${independent} independent`;
}

function currentSeriesSummary(sorted: RecordValue[]) {
  let latestTimestamp: unknown = null;
  let latestSeries: RecordValue | null = null;
  for (const series of sorted) {
    const current = asRecord(series.current);
    const timestamp = series.chronology_at ?? current.created_at ?? current.updated_at;
    if (timestamp && (!latestTimestamp || Date.parse(String(timestamp)) > Date.parse(String(latestTimestamp)))) {
      latestTimestamp = timestamp;
      latestSeries = series;
    }
  }
  return { latestTimestamp, latestSeries };
}

export default function TrustIntelligenceWorkspaceClaimMonitoring({
  data,
  historyLoading = false,
  historyError = null,
  historyLoaded = false,
  historyHasMore = false,
  historyComplete = false,
  historyPageSeriesCount = 0,
  onLoadHistory,
  onLoadMoreHistory,
}: {
  data: DomainPayload;
  historyLoading?: boolean;
  historyError?: string | null;
  historyLoaded?: boolean;
  historyHasMore?: boolean;
  historyComplete?: boolean;
  historyPageSeriesCount?: number;
  onLoadHistory?: () => void;
  onLoadMoreHistory?: () => void;
}) {
  const presentation = useTIWorkspacePresentation();
  const profiles = profileMap(data);
  const temporalEnvelope = asRecord(data.workspace_temporal_monitoring);
  const temporalDistribution = asRecord(temporalEnvelope.temporal_state_distribution);
  const temporalLedgerSupplied = Array.isArray(temporalDistribution.state_records);
  const temporalStateByClaimVersion = new Map<string, RecordValue>();
  for (const rawState of temporalLedgerSupplied ? temporalDistribution.state_records as unknown[] : []) {
    if (!isRecord(rawState) || rawState.claim_id == null || rawState.version_number == null) continue;
    temporalStateByClaimVersion.set(`${String(rawState.claim_id)}:${String(rawState.version_number)}`, rawState);
  }
  const temporalFor = (claim: RecordValue): RecordValue => {
    const key = claim.claim_id != null && claim.version_number != null
      ? `${String(claim.claim_id)}:${String(claim.version_number)}`
      : "";
    if (!temporalLedgerSupplied) return asRecord(claim.temporal);
    return key ? temporalStateByClaimVersion.get(key) ?? { current_state: "NOT_OBSERVED", revalidation_required: null, owner: "TEMPORAL_TRUST" } : { current_state: "NOT_OBSERVED", revalidation_required: null, owner: "TEMPORAL_TRUST" };
  };
  const temporalLabel = (value: RecordValue): string => {
    const state = titleCase(value.current_state, temporalLedgerSupplied ? "Not observed" : "Not established");
    const revalidation = value.revalidation_required === true ? "Revalidation required" : value.revalidation_required === false ? "Not required" : "Revalidation not established";
    return `${state} · ${revalidation}`;
  };
  const available = PILLARS.filter((pillar) => {
    const profile = profiles[pillar];
    if (!isRecord(profile)) return false;
    const suppliedCount = typeof profile.claim_series_count === "number" && Number.isFinite(profile.claim_series_count)
      ? profile.claim_series_count
      : null;
    const suppliedSeries = Array.isArray(profile.claim_series) && profile.claim_series.length > 0;
    return (suppliedCount !== null && suppliedCount > 0) || suppliedSeries;
  });

  if (!available.length && !Object.keys(asRecord(data.workspace_claim_monitoring)).length) return null;

  return (
    <SectionCard
      title="Workspace claim monitoring hierarchy"
      description="A progressive monitoring map: institution → pillar → claim series → canonical versions. Claim series are ordered from oldest to newest, while version lineage preserves canonical version order. No succession is inferred across independent roots."
    >
      <div className="space-y-4">
        <div className="rounded-xl border border-blue-100 bg-blue-50/60 px-4 py-3">
          <div className="text-[11px] font-semibold uppercase tracking-[0.13em] text-blue-800">Workspace history population</div>
          {!historyLoaded ? (
            <div className="mt-1 flex flex-wrap items-center justify-between gap-3">
              <p className="text-xs leading-5 text-blue-950">{historyError ? "The live canonical workspace population could not be confirmed. The hierarchy will not present partial claim or version history as complete." : "The Overview is resolving the complete canonical workspace population from the Claim Operations read model. Partial populations are never presented as complete."}</p>
              {onLoadHistory ? <button type="button" onClick={onLoadHistory} disabled={historyLoading} className="rounded-lg bg-slate-950 px-3.5 py-2 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50">{historyLoading ? "Loading first page…" : "Load workspace claim history"}</button> : null}
            </div>
          ) : (
            <div className="mt-1 flex flex-wrap items-center justify-between gap-3">
              <p className="text-xs leading-5 text-blue-950">Loaded {formatValue(historyPageSeriesCount, "0")} canonical claim series of {formatValue(asRecord(data.workspace_claim_monitoring).claim_series_count, "not supplied")}. Each series preserves its complete canonical version lineage; independent roots are never joined.</p>
              {historyHasMore ? <button type="button" onClick={onLoadMoreHistory} disabled={historyLoading || !onLoadMoreHistory} className="rounded-lg bg-slate-950 px-3.5 py-2 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50">{historyLoading ? "Loading next page…" : "Load next page"}</button> : historyComplete ? <span className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-[11px] font-semibold text-slate-700">All canonical series loaded</span> : null}
            </div>
          )}
          {historyError ? <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-rose-800" role="alert"><span>{historyError}</span>{historyLoaded ? (onLoadMoreHistory ? <button type="button" onClick={onLoadMoreHistory} disabled={historyLoading} className="font-semibold underline disabled:opacity-50">Retry</button> : null) : (onLoadHistory ? <button type="button" onClick={onLoadHistory} disabled={historyLoading} className="font-semibold underline disabled:opacity-50">Retry</button> : null)}</div> : null}
        </div>
        <div className="grid gap-3 xl:grid-cols-[1.15fr_0.85fr]">
          <div className="rounded-2xl border border-slate-800 bg-slate-950 p-5 text-white shadow-[0_18px_45px_-30px_rgba(15,23,42,0.8)]">
            <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-400">Workspace command surface</div>
            <div className="mt-3 min-w-0">
              <div className="flex min-w-0 flex-col gap-2 md:flex-row md:items-start md:justify-between">
                <div className="min-w-0">
                  <div className="flex min-w-0 flex-wrap items-center gap-2">
                    <div className="break-words text-xl font-semibold tracking-tight">Institutional Trust</div>
                    <span className="rounded-full border border-cyan-300/25 bg-cyan-300/10 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-cyan-200">Institutional hierarchy</span>
                  </div>
                  <div className="mt-1 max-w-3xl break-words text-xs leading-5 text-slate-400">
                    {formatValue(asRecord(data.workspace_claim_monitoring).lower_pillar_claim_versions)} lower-pillar claim versions across {formatValue(asRecord(data.workspace_claim_monitoring).claim_series_count)} canonical series. This inventory describes claim populations and lineage, not posture or verification quality.
                  </div>
                </div>
              </div>
              <div className="mt-4 grid min-w-0 grid-cols-2 gap-2 text-center sm:grid-cols-4">
                {[
                  ["Workspace claims", asRecord(data.workspace_claim_monitoring).total_workspace_claims],
                  ["Claim series", asRecord(data.workspace_claim_monitoring).claim_series_count],
                  ["Independent roots", asRecord(data.workspace_claim_monitoring).independent_series_count],
                  ["Materialized versions", asRecord(data.workspace_claim_monitoring).materialized_claim_versions],
                ].map(([label, value]) => (
                  <div key={String(label)} className="min-w-0 rounded-xl border border-white/10 bg-white/[0.035] px-2.5 py-3 sm:px-3">
                    <div className="break-words text-[10px] uppercase tracking-[0.13em] text-slate-400">{String(label)}</div>
                    <div className="mt-1 text-base font-semibold tabular-nums text-white">{formatValue(value, "Not supplied")}</div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="rounded-2xl border border-blue-100 bg-blue-50/65 p-5">
            <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-blue-700">Monitoring boundary</div>
            <div className="mt-2 text-sm font-semibold text-blue-950">Institution → pillar → claim series → canonical version</div>
            <div className="mt-1 text-xs leading-5 text-blue-900/70">Independent claim roots remain separate unless canonical UCS version metadata establishes continuity.</div>
          </div>
        </div>

        <div className="grid min-w-0 grid-cols-1 gap-4">
          {available.map((pillar) => {
            const profile = profiles[pillar];
            const seriesCount = typeof profile.claim_series_count === "number" && Number.isFinite(profile.claim_series_count)
              ? profile.claim_series_count
              : null;
            const latest = recordArray(profile.claim_series, ["claim_series"]);
            const sorted = sortSeries(latest);
            const summary = currentSeriesSummary(sorted);
            return (
              <details
                key={pillar}
                id={`claim-series-${pillar.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`}
                className="group min-w-0 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-[0_16px_42px_-34px_rgba(15,23,42,0.45)] transition-shadow hover:shadow-[0_20px_48px_-34px_rgba(15,23,42,0.55)]"
              >
                <summary className="min-w-0 cursor-pointer list-none px-4 py-4 sm:px-5 [&::-webkit-details-marker]:hidden">
                  <div className="flex items-start justify-between gap-4">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <div className="text-sm font-semibold text-slate-950">{titleCase(pillar)}</div>
                        <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-500">{seriesCount === null ? "Count not supplied" : `${seriesCount} claim series`}</span>
                      </div>
                      <div className="mt-1 text-[10px] uppercase tracking-[0.12em] text-slate-400">{formatValue(profile.page_claim_series_count, String(sorted.length))} loaded in retrieved pages · {seriesCountLabel(profile)} across workspace</div>
                    </div>
                    <div className="flex min-w-0 items-start gap-3">
                      <div className="hidden text-right sm:block">
                        <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-400">Lineage inventory</div>
                        <div className="mt-1 text-[10px] font-semibold text-slate-800">{formatValue(profile.linked_succession_series_count, "—")} linked · {formatValue(profile.independent_series_count, "—")} independent</div>
                      </div>
                      <span className="mt-0.5 text-slate-400 transition-transform group-open:rotate-180">⌄</span>
                    </div>
                  </div>

                  <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
                    {[
                      ["Claim series", seriesCount],
                      ["Linked series", profile.linked_succession_series_count],
                      ["Independent series", profile.independent_series_count],
                      ["Historical versions", profile.historical_version_count],
                    ].map(([label, value]) => (
                      <div key={String(label)} className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2">
                        <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-400">{String(label)}</div>
                        <div className="mt-1 text-sm font-semibold text-slate-900">{formatValue(value, "Not supplied")}</div>
                      </div>
                    ))}
                  </div>

                  <div className="mt-3 grid min-w-0 gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(220px,0.55fr)]">
                    <div className="rounded-xl border border-slate-200 bg-white px-3 py-2.5">
                      <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-400">Claim-series structure</div>
                      <div className="mt-2 flex flex-wrap gap-2 text-[11px] text-slate-700">
                        <span className="rounded-md bg-cyan-50 px-2.5 py-1.5">{formatValue(profile.linked_succession_series_count, "—")} explicitly linked</span>
                        <span className="rounded-md bg-slate-100 px-2.5 py-1.5">{formatValue(profile.independent_series_count, "—")} independent roots</span>
                        <span className="rounded-md bg-slate-100 px-2.5 py-1.5">{formatValue(profile.historical_version_count, "—")} historical versions</span>
                      </div>
                      <div className="mt-2 text-[10px] leading-4 text-slate-500">This section inventories claim series and canonical versions. Current posture and source-owned analytics/TVS distributions are summarized in Pillar Intelligence.</div>
                    </div>
                    <div className="min-w-0 rounded-xl border border-cyan-100 bg-cyan-50/60 px-3 py-2.5">
                      <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-cyan-700">Latest loaded series</div>
                      <div className="mt-1 text-[10px] font-semibold text-cyan-950">{summary.latestSeries ? stringValue(summary.latestSeries.current_name ?? asRecord(summary.latestSeries.current).name, "Unnamed series") : "None"}</div>
                      <div className="mt-1 text-[10px] text-cyan-900/70">{summary.latestSeries ? `Claim ${formatValue(summary.latestSeries.current_claim_id ?? asRecord(summary.latestSeries.current).claim_id)} · Version ${formatValue(summary.latestSeries.current_version_number ?? asRecord(summary.latestSeries.current).version_number)}` : "No current series observed"}</div>
                    </div>
                  </div>
                </summary>

                <div className="border-t border-slate-100 bg-slate-50/50 px-3 py-3">
                  {summary.latestSeries ? (() => {
                    const latestCurrent = asRecord(summary.latestSeries?.current);
                    const latestVerification = asRecord(latestCurrent.verification);
                    const latestAnalytics = asRecord(latestCurrent.analytics);
                    const latestTemporal = temporalFor({
                      ...latestCurrent,
                      claim_id: summary.latestSeries?.current_claim_id ?? latestCurrent.claim_id,
                      version_number: summary.latestSeries?.current_version_number ?? latestCurrent.version_number,
                    });
                    return (
                      <div className="mb-3 rounded-2xl border border-slate-300 bg-white p-4 shadow-[0_14px_36px_-28px_rgba(15,23,42,0.55)]">
                        <div className="flex flex-wrap items-start justify-between gap-4">
                          <div>
                            <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-cyan-700">Latest canonical series in loaded history</div>
                            <div className="mt-1 text-sm font-semibold text-slate-950">{stringValue(summary.latestSeries.current_name ?? latestCurrent.name, "Unnamed series")}</div>
                            <div className="mt-1 text-[10px] text-slate-500">Claim {formatValue(summary.latestSeries.current_claim_id ?? latestCurrent.claim_id)} · Version {formatValue(summary.latestSeries.current_version_number ?? latestCurrent.version_number)} · {chronologyLabel(summary.latestTimestamp, presentation.formatTimestamp)}</div>
                          </div>
                          <StateBadge value={pick(latestVerification, "band", "state")} />
                        </div>
                        <div className="mt-3 grid gap-2 sm:grid-cols-4">
                          <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2"><div className="text-[10px] uppercase tracking-[0.12em] text-slate-400">Analytics</div><div className="mt-1 text-[10px] font-semibold text-slate-800">{formatValue(latestAnalytics.signal_count ?? latestAnalytics.domain_output_count, "Not supplied")} signals</div></div>
                          <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2"><div className="text-[10px] uppercase tracking-[0.12em] text-slate-400">Temporal</div><div className="mt-1 text-[10px] font-semibold text-slate-800">{temporalLabel(latestTemporal)}</div></div>
                          <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2"><div className="text-[10px] uppercase tracking-[0.12em] text-slate-400">Timeframe</div><div className="mt-1 text-[10px] text-slate-700">{formatValue(pick(latestCurrent.timeframe, "scope_summary"), "Claim-defined timeframe")}</div></div>
                          <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2"><div className="text-[10px] uppercase tracking-[0.12em] text-slate-400">Continuity</div><div className="mt-1 text-[10px] font-semibold text-slate-800">{summary.latestSeries?.linked_version_lineage === true ? "Version linked" : "Independent root"}</div></div>
                        </div>
                      </div>
                    );
                  })() : null}

                  <div className="mb-2 flex items-center justify-between gap-3">
                    <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-400">Claim-series population</div>
                    <div className="text-[10px] text-slate-400">Ordered chronologically · no succession inferred</div>
                  </div>
                  <div className="min-w-0 space-y-3">
                    {sorted.map((series, index) => {
                      const versions = sortVersions(recordArray(series.versions, ["versions"]));
                      const current = asRecord(series.current);
                      const currentTemporal = temporalFor({
                        ...current,
                        claim_id: series.current_claim_id ?? current.claim_id,
                        version_number: series.current_version_number ?? current.version_number,
                      });
                      const currentVerification = asRecord(current.verification);
                      const currentAnalytics = asRecord(current.analytics);
                      const linked = series.linked_version_lineage === true;

                      return (
                        <div key={`${String(series.series_id)}-${index}`} className={`relative min-w-0 rounded-xl border border-slate-200 bg-white p-4 pl-5 shadow-[0_10px_28px_-26px_rgba(15,23,42,0.65)] ${linked ? "ring-1 ring-blue-100" : ""}`}>
                          <span className={`absolute bottom-3 left-0 top-3 w-1 rounded-r-full ${linked ? "bg-cyan-400" : "bg-slate-200"}`} aria-hidden="true" />
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="min-w-0 break-words text-[12px] font-semibold leading-5 text-slate-950">{stringValue(series.current_name ?? current.name, "Unnamed series")}</span>
                            <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-[0.1em] ${linked ? "border-blue-200 bg-blue-50 text-blue-700" : "border-slate-200 bg-slate-50 text-slate-500"}`}>{linked ? "Version lineage" : "Independent series"}</span>
                          </div>

                          <div className="mt-3 grid gap-3 sm:grid-cols-2">
                            <div>
                              <div className="text-[10px] uppercase tracking-[0.12em] text-slate-400">Canonical timing</div>
                              <div className="mt-1 text-[10px] text-slate-700">{chronologyLabel(series.chronology_at ?? current.created_at, presentation.formatTimestamp)}</div>
                            </div>
                            <div>
                              <div className="text-[10px] uppercase tracking-[0.12em] text-slate-400">Current version</div>
                              <div className="mt-1 text-[10px] text-slate-700">Claim {formatValue(series.current_claim_id ?? current.claim_id)} · Version {formatValue(series.current_version_number ?? current.version_number)}</div>
                            </div>
                            <div>
                              <div className="text-[10px] uppercase tracking-[0.12em] text-slate-400">TVS</div>
                              <div className="mt-1"><StateBadge value={pick(currentVerification, "verification_band", "band")} /></div>
                            </div>
                            <div>
                              <div className="text-[10px] uppercase tracking-[0.12em] text-slate-400">Analytics</div>
                              <div className="mt-1 text-[10px] font-semibold text-slate-800">{formatValue(currentAnalytics.signal_count ?? currentAnalytics.domain_output_count, "Not supplied")} canonical signals</div>
                              <div className="mt-1 text-[10px] text-slate-500">{Array.isArray(currentAnalytics.owners) ? currentAnalytics.owners.join(" + ") : "Unavailable"}</div>
                            </div>
                            <div>
                              <div className="text-[10px] uppercase tracking-[0.12em] text-slate-400">Claim timeframe</div>
                              <div className="mt-1 text-[10px] text-slate-700">{formatValue(pick(current.timeframe, "scope_summary") ?? (pick(current.timeframe, "period_start") ? `${formatValue(pick(current.timeframe, "period_start"))} → ${formatValue(pick(current.timeframe, "period_end"))}` : null), "Claim-defined timeframe")}</div>
                            </div>
                            <div>
                              <div className="text-[10px] uppercase tracking-[0.12em] text-slate-400">Temporal Trust</div>
                              <div className="mt-1"><StateBadge value={currentTemporal.revalidation_required === true ? "REVALIDATION_REQUIRED" : pick(currentTemporal, "current_state")} /></div>
                              <div className="mt-1 text-[10px] text-slate-500">Observed {chronologyLabel(currentTemporal.observed_at, presentation.formatTimestamp)}</div>
                            </div>
                          </div>

                          {versions.length > 0 ? (
                            <details className="mt-3 rounded-lg border border-slate-200">
                              <summary className="cursor-pointer list-none px-3 py-2 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500 [&::-webkit-details-marker]:hidden">Version history · {versions.length}</summary>
                              <div className="space-y-2 border-t border-slate-100 px-3 py-3">
                                {versions.map((version, versionIndex) => (
                                  <div key={`${String(version.claim_id)}-${String(version.version_number)}-${versionIndex}`} className="flex flex-col gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 sm:flex-row sm:items-center sm:justify-between">
                                    <div>
                                      <div className="text-[10px] font-semibold text-slate-800">Version {formatValue(version.version_number)} · {stringValue(version.name, "Unnamed claim")}</div>
                                      <div className="mt-1 text-[10px] text-slate-500">Claim #{formatValue(version.claim_number ?? version.claim_id)} · {chronologyLabel(version.created_at ?? version.updated_at, presentation.formatTimestamp)}</div>
                                    </div>
                                    <div className="flex items-center gap-2">
                                      {version.is_latest_version ? <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-[0.1em] text-emerald-700">Current</span> : null}
                                      <span className="text-[10px] text-slate-500">{stringValue(version.version_relationship, "Canonical link")}</span>
                                    </div>
                                  </div>
                                ))}
                              </div>
                            </details>
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                </div>
              </details>
            );
          })}
        </div>

        <div className="border-t border-slate-100 pt-4">
          <div className="mb-3 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Monitoring semantics</div>
          <div className="grid gap-3 xl:grid-cols-3">
            {[
              ["Level 1 · Claim intelligence", "One exact claim/version retains its lifecycle, TVS, analytics, timeframe and Temporal Trust context."],
              ["Level 2 · Pillar intelligence", "All claim series belonging to a pillar remain visible as a population; no “best claim” is selected."],
              ["Level 3 · Institutional intelligence", "The canonical institutional trust claim remains the authoritative institutional synthesis while workspace population provides traceability and monitoring context."],
            ].map(([heading, detail]) => (
              <div key={heading} className="rounded-2xl border border-slate-200 bg-slate-50 px-4 py-4">
                <div className="text-sm font-semibold text-slate-950">{heading}</div>
                <div className="mt-1.5 text-xs leading-5 text-slate-500">{detail}</div>
              </div>
            ))}
          </div>
          <div className="mt-3 rounded-2xl border border-blue-100 bg-blue-50/60 px-4 py-3 text-xs leading-5 text-blue-950">
            Independent claim roots remain independent. Institutional Trust does not infer institutional succession from naming similarity, dates or shared questions.
          </div>
        </div>
      </div>
    </SectionCard>
  );
}
