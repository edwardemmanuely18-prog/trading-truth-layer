"use client";

import { type FormEvent, type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertCircle,
  CalendarRange,
  ChevronLeft,
  ChevronRight,
  Clock3,
  History,
  LockKeyhole,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Waves,
} from "lucide-react";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import {
  getPTLClaimHistoricalProfileIntelligence,
  listPTLPublicClaims,
  type PTLHistoricalProfileIntelligence,
  type PTLHistoricalRegisterRecord,
  type PTLHistoricalSeries,
  type PTLPublicClaimRecord,
} from "@/lib/public-trust-layer-api";

type Props = { workspaceId: number };

type RecordTypeFilter = "" | PTLHistoricalRegisterRecord["record_type"];

function label(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not established";
  return String(value).replaceAll("_", " ");
}

function rawTime(value: unknown): string {
  if (typeof value !== "string" || !value.trim()) return "Not supplied";
  return value;
}

function valueLabel(value: unknown, unit?: string | null, scale = 1): string {
  if (typeof value === "number" && Number.isFinite(value)) {
    const shown = value * (Number.isFinite(scale) ? scale : 1);
    return `${shown.toLocaleString(undefined, { maximumFractionDigits: 4 })}${unit ? ` ${unit}` : ""}`;
  }
  if (value === null || value === undefined || value === "") return "Not established";
  return `${String(value)}${unit ? ` ${unit}` : ""}`;
}

function ratioLabel(value: number | null): string {
  return typeof value === "number" && Number.isFinite(value)
    ? `${(value * 100).toFixed(1)}%`
    : "Not assessed";
}

function Panel({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h2 className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">{title}</h2>
        {action}
      </div>
      <div className="mt-3">{children}</div>
    </section>
  );
}

function Metric({ name, value, note }: { name: string; value: ReactNode; note?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3">
      <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">{name}</div>
      <div className="mt-1 text-sm font-semibold text-slate-950">{value}</div>
      {note ? <div className="mt-1 text-[10px] leading-4 text-slate-500">{note}</div> : null}
    </div>
  );
}

function Status({ value }: { value: unknown }) {
  return <span className="inline-flex rounded-full border border-slate-300 bg-slate-50 px-2 py-1 text-[9px] font-semibold uppercase tracking-wide text-slate-700">{label(value)}</span>;
}

function ClaimKey({ claim }: { claim: PTLPublicClaimRecord }) {
  return (
    <>
      <div className="truncate text-xs font-semibold text-slate-950">{claim.claim.name ?? `Claim ${claim.claim.claim_number ?? claim.claim.claim_id}`}</div>
      <div className="mt-1 text-[10px] text-slate-500">{label(claim.claim.claim_type)} · Version {claim.claim.version}</div>
    </>
  );
}

function SeriesTable({ title, series }: { title: string; series: PTLHistoricalSeries }) {
  return (
    <div className="rounded-xl border border-slate-200 p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold text-slate-900">{title}</h3>
          <p className="mt-1 text-[10px] text-slate-500">{series.methodology ?? "Methodology not supplied"}</p>
        </div>
        <Status value={series.status} />
      </div>
      <div className="mt-3 grid grid-cols-2 gap-2 text-[10px] text-slate-600">
        <div><span className="font-semibold text-slate-500">Unit:</span> {series.display_unit ?? series.unit ?? "Not supplied"}</div>
        <div><span className="font-semibold text-slate-500">Points:</span> {series.point_count}</div>
        {series.currency_code ? <div><span className="font-semibold text-slate-500">Currency:</span> {series.currency_code}</div> : null}
      </div>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[300px] text-left text-[10px]">
          <thead><tr className="border-b border-slate-200 text-slate-500"><th className="py-2 pr-3 font-semibold">Timestamp</th><th className="py-2 pr-2 text-right font-semibold">Value</th></tr></thead>
          <tbody>
            {series.points.slice(0, 8).map((point, index) => (
              <tr key={`${point.timestamp}-${index}`} className="border-b border-slate-100 last:border-0">
                <td className="py-2 pr-3 font-mono text-slate-600">{point.timestamp}</td>
                <td className="py-2 pr-2 text-right font-semibold text-slate-900">{valueLabel(point.value, series.display_unit ?? series.unit, series.display_scale ?? 1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {series.points.length > 8 ? <p className="mt-2 text-[10px] text-slate-500">Showing the first 8 of {series.points.length} projected points.</p> : null}
      </div>
      {series.limitations?.length ? <ul className="mt-2 list-disc space-y-1 pl-4 text-[10px] leading-4 text-slate-500">{series.limitations.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul> : null}
    </div>
  );
}

function RecordDetails({ item }: { item: PTLHistoricalRegisterRecord }) {
  const entries = Object.entries(item).filter(([key]) => key !== "title" && key !== "record_type");
  return (
    <details className="mt-3 rounded-lg border border-slate-200 bg-slate-50/70 px-3 py-2">
      <summary className="cursor-pointer text-[10px] font-semibold text-slate-700">Inspect permitted record context</summary>
      <dl className="mt-2 grid gap-2 sm:grid-cols-2">
        {entries.map(([key, value]) => (
          <div key={key} className="min-w-0 rounded-md bg-white p-2">
            <dt className="text-[9px] font-bold uppercase tracking-wide text-slate-500">{label(key)}</dt>
            <dd className="mt-1 break-words text-[10px] leading-4 text-slate-800">{Array.isArray(value) ? value.map((entry) => String(entry)).join(", ") : value && typeof value === "object" ? JSON.stringify(value) : String(value ?? "Not supplied")}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

function RegisterItem({ item }: { item: PTLHistoricalRegisterRecord }) {
  const recordTime = item.occurred_at ?? item.current_timestamp ?? item.period_start ?? item.evidence_period_start ?? item.as_of_date ?? item.effective_at ?? item.published_at ?? item.source_observed_at ?? item.observed_at;
  return (
    <article className="rounded-xl border border-slate-200 p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-xs font-semibold text-slate-950">{item.title ?? label(item.record_type)}</h3>
          <div className="mt-1 text-[10px] text-slate-500">{rawTime(recordTime)}</div>
        </div>
        <Status value={item.record_type} />
      </div>
      <div className="mt-2 flex flex-wrap gap-2 text-[10px] text-slate-600">
        {item.evidence_type ? <span>Evidence: {label(item.evidence_type)}</span> : null}
        {item.metric_key ? <span>Metric: {label(item.metric_key)}</span> : null}
        {item.dimension ? <span>Dimension: {String(item.dimension)}</span> : null}
        {item.source_domain ? <span>Authority: {String(item.source_domain)}</span> : null}
        {item.source_authority ? <span>Source: {label(item.source_authority)}</span> : null}
      </div>
      <RecordDetails item={item} />
    </article>
  );
}

export default function HistoricalProfileIntelligenceWorkspace({ workspaceId }: Props) {
  const [claims, setClaims] = useState<PTLPublicClaimRecord[]>([]);
  const [claimSearch, setClaimSearch] = useState("");
  const [claimCursor, setClaimCursor] = useState<string | null>(null);
  const [claimsHasNext, setClaimsHasNext] = useState(false);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [history, setHistory] = useState<PTLHistoricalProfileIntelligence | null>(null);
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [recordType, setRecordType] = useState<RecordTypeFilter>("");
  const [registerSearch, setRegisterSearch] = useState("");
  const [page, setPage] = useState(1);
  const [loadingClaims, setLoadingClaims] = useState(true);
  const [loadingMoreClaims, setLoadingMoreClaims] = useState(false);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [claimsError, setClaimsError] = useState<unknown>(null);
  const [historyError, setHistoryError] = useState<unknown>(null);

  const selectedClaim = useMemo(
    () => claims.find((claim) => `${claim.claim.claim_id}:${claim.claim.version}` === selectedKey) ?? null,
    [claims, selectedKey],
  );

  const loadClaims = useCallback(async (search: string, cursor?: string | null, append = false) => {
    if (append) setLoadingMoreClaims(true);
    else setLoadingClaims(true);
    setClaimsError(null);
    try {
      const result = await listPTLPublicClaims(workspaceId, {
        search,
        pageSize: 50,
        sort: "NEWEST",
        cursor: cursor ?? null,
      });
      setClaims((current) => append ? [...current, ...result.items] : result.items);
      setClaimCursor(result.next_cursor);
      setClaimsHasNext(result.has_next);
      if (!append && result.items.length === 0) {
        setSelectedKey(null);
        setHistory(null);
      }
    } catch (failure) {
      setClaimsError(failure);
      if (!append) setClaims([]);
    } finally {
      setLoadingClaims(false);
      setLoadingMoreClaims(false);
    }
  }, [workspaceId]);

  const loadHistory = useCallback(async (claimId: number, version: number, options?: { page?: number; startDate?: string | null; endDate?: string | null; recordType?: string | null; search?: string | null }) => {
    setLoadingHistory(true);
    setHistoryError(null);
    try {
      const result = await getPTLClaimHistoricalProfileIntelligence(workspaceId, claimId, version, {
        startDate: options?.startDate ?? null,
        endDate: options?.endDate ?? null,
        recordType: options?.recordType ?? null,
        search: options?.search ?? null,
        page: options?.page ?? 1,
        pageSize: 25,
      });
      setHistory(result);
    } catch (failure) {
      setHistoryError(failure);
      setHistory(null);
    } finally {
      setLoadingHistory(false);
    }
  }, [workspaceId]);

  useEffect(() => { void loadClaims(""); }, [loadClaims]);

  const submitClaimSearch = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSelectedKey(null);
    setHistory(null);
    void loadClaims(claimSearch.trim());
  };

  const selectClaim = (claim: PTLPublicClaimRecord) => {
    const key = `${claim.claim.claim_id}:${claim.claim.version}`;
    setSelectedKey(key);
    setPage(1);
    void loadHistory(claim.claim.claim_id, claim.claim.version, {
      startDate: startDate || null,
      endDate: endDate || null,
      recordType: recordType || null,
      search: registerSearch.trim() || null,
      page: 1,
    });
  };

  const applyTimelineFilters = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedClaim) return;
    setPage(1);
    void loadHistory(selectedClaim.claim.claim_id, selectedClaim.claim.version, {
      startDate: startDate || null,
      endDate: endDate || null,
      recordType: recordType || null,
      search: registerSearch.trim() || null,
      page: 1,
    });
  };

  const changePage = (nextPage: number) => {
    if (!selectedClaim || nextPage < 1) return;
    setPage(nextPage);
    void loadHistory(selectedClaim.claim.claim_id, selectedClaim.claim.version, {
      startDate: startDate || null,
      endDate: endDate || null,
      recordType: recordType || null,
      search: registerSearch.trim() || null,
      page: nextPage,
    });
  };

  const retry = () => {
    if (selectedClaim) void loadHistory(selectedClaim.claim.claim_id, selectedClaim.claim.version, {
      startDate: startDate || null,
      endDate: endDate || null,
      recordType: recordType || null,
      search: registerSearch.trim() || null,
      page,
    });
    else void loadClaims(claimSearch.trim());
  };

  const tracks = history?.tracks;
  const register = history?.register;

  return (
    <main className="mx-auto w-full max-w-[1600px] space-y-6 p-4 md:p-6">
      <header className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
          <History className="h-4 w-4" /> Historical reconstruction and lineage
        </div>
        <h1 className="mt-2 text-2xl font-semibold tracking-[-0.035em] text-slate-950">Historical Profile Intelligence</h1>
        <p className="mt-2 max-w-5xl text-sm leading-6 text-slate-600">
          Inspect claim-scoped market context, canonical capital and drawdown series, source observations, analytical change history and evidence coverage on one date-filtered history view. Each record retains its own timestamp and source meaning.
        </p>
        <div className="mt-4 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50/70 px-3 py-3 text-xs leading-5 text-amber-950">
          <LockKeyhole className="mt-0.5 h-4 w-4 shrink-0" />
          <p><strong>Internal preview only.</strong> This view is restricted to exact locked, public claim versions and the separately authorized Claim Operations and Market Environment claim-context permissions. It does not publish a history, create findings, infer stress episodes, calculate returns or establish causality.</p>
        </div>
      </header>

      <div className="grid gap-5 xl:grid-cols-[minmax(300px,0.78fr)_minmax(0,1.8fr)]">
        <Panel title="Locked public claim versions" action={<span className="text-[10px] text-slate-500">Workspace scope</span>}>
          <form onSubmit={submitClaimSearch} className="flex gap-2">
            <div className="relative min-w-0 flex-1">
              <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input value={claimSearch} onChange={(event) => setClaimSearch(event.target.value)} placeholder="Search claim records" className="w-full rounded-xl border border-slate-300 bg-white py-2 pl-9 pr-3 text-xs outline-none focus:border-slate-500" />
            </div>
            <button type="submit" className="rounded-xl border border-slate-300 bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-700">Search</button>
          </form>
          {claimsError ? <div className="mt-3"><WorkspaceRequestFailureNotice error={claimsError} areaLabel="Public claim directory" /></div> : null}
          {loadingClaims ? <p className="py-8 text-center text-xs text-slate-500">Loading claim versions…</p> : null}
          {!loadingClaims && !claimsError && claims.length === 0 ? <p className="py-8 text-center text-xs text-slate-500">No locked, public claim versions were found in this workspace.</p> : null}
          <div className="mt-3 space-y-2">
            {claims.map((claim) => {
              const key = `${claim.claim.claim_id}:${claim.claim.version}`;
              const selected = key === selectedKey;
              return (
                <button key={key} type="button" onClick={() => selectClaim(claim)} className={`w-full rounded-xl border p-3 text-left transition ${selected ? "border-slate-700 bg-slate-100" : "border-slate-200 bg-white hover:border-slate-400"}`}>
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0"><ClaimKey claim={claim} /></div>
                    <span className="shrink-0 rounded-full border border-slate-300 px-2 py-1 text-[9px] font-semibold text-slate-600">LOCKED · PUBLIC</span>
                  </div>
                </button>
              );
            })}
          </div>
          {claimsHasNext ? <button type="button" disabled={loadingMoreClaims} onClick={() => void loadClaims(claimSearch.trim(), claimCursor, true)} className="mt-3 w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 disabled:opacity-50">{loadingMoreClaims ? "Loading…" : "Load more claims"}</button> : null}
        </Panel>

        <div className="min-w-0 space-y-5">
          {historyError ? <WorkspaceRequestFailureNotice error={historyError} areaLabel="Historical profile intelligence" /> : null}
          {!selectedClaim ? <Panel title="Select a claim"><p className="text-xs text-slate-600">Select a locked, public claim version to reconstruct its available historical context.</p></Panel> : null}
          {loadingHistory ? <Panel title="Historical projection"><div className="flex items-center gap-2 text-xs text-slate-500"><RefreshCw className="h-4 w-4 animate-spin" /> Loading exact claim-version history…</div></Panel> : null}
          {history && !loadingHistory ? (
            <>
              <Panel title="Claim scope and historical source snapshot" action={<Status value={`${history.claim.lifecycle} · ${history.claim.visibility}`} />}>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h2 className="text-base font-semibold text-slate-950">{history.claim.name ?? `Claim ${history.claim.claim_id}`}</h2>
                    <p className="mt-1 text-[11px] text-slate-500">{label(history.claim.claim_type)} · Claim {history.claim.claim_id} · Version {history.claim.version_number}</p>
                  </div>
                  <button type="button" onClick={retry} className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2 py-1.5 text-[10px] font-semibold text-slate-700"><RefreshCw className="h-3 w-3" /> Refresh</button>
                </div>
                <div className="mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                  <Metric name="Declared claim period" value={`${history.claim.declared_period_start ?? "Open"} → ${history.claim.declared_period_end ?? "Open"}`} />
                  <Metric name="Observed evidence period" value={`${history.claim.observed_period_start ?? "Not established"} → ${history.claim.observed_period_end ?? "Not established"}`} />
                  <Metric name="Analytics version" value={history.canonical_snapshot.analytics_version ?? "Not supplied"} />
                  <Metric name="Historical snapshot" value={history.canonical_snapshot.snapshot_generated_at ?? "Not supplied"} />
                </div>
                <div className="mt-3 flex flex-wrap items-start gap-2 rounded-lg border border-slate-200 bg-slate-50/70 px-3 py-2 text-[10px] leading-4 text-slate-600">
                  <Clock3 className="mt-0.5 h-3.5 w-3.5 shrink-0" /> {history.time_axis.chronology_precision.replaceAll("_", " ")}. {history.time_axis.mixed_timestamp_qualification_notice}
                </div>
              </Panel>

              <Panel title="Synchronized historical timeline" action={<span className="text-[10px] text-slate-500">Shared date filters across all tracks</span>}>
                <form onSubmit={applyTimelineFilters} className="grid gap-2 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_1.3fr_1.4fr_auto]">
                  <label className="text-[10px] font-semibold text-slate-600">Start date<input type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-2 text-xs font-normal text-slate-900" /></label>
                  <label className="text-[10px] font-semibold text-slate-600">End date<input type="date" value={endDate} onChange={(event) => setEndDate(event.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-2 text-xs font-normal text-slate-900" /></label>
                  <label className="text-[10px] font-semibold text-slate-600">Record family<select value={recordType} onChange={(event) => setRecordType(event.target.value as RecordTypeFilter)} className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-2 text-xs font-normal text-slate-900"><option value="">All register records</option><option value="SOURCE_EVIDENCE_OBSERVATION">Source evidence observation</option><option value="SOURCE_METRIC_REPORT">Source metric report</option><option value="MARKET_OBSERVATION">Market observation</option><option value="ANALYTICAL_OUTPUT_CHANGE_OBSERVED">Analytical output change</option></select></label>
                  <label className="text-[10px] font-semibold text-slate-600">Register search<input value={registerSearch} onChange={(event) => setRegisterSearch(event.target.value)} maxLength={100} placeholder="Search permitted record fields" className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-2 text-xs font-normal text-slate-900" /></label>
                  <button type="submit" className="self-end rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-700">Apply</button>
                </form>
                <div className="mt-4 grid gap-3 lg:grid-cols-2">
                  <section className="rounded-xl border border-slate-200 p-3">
                    <div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">1. Market-state history</h3><Status value={tracks?.market_state.status} /></div>
                    <p className="mt-1 text-[10px] leading-4 text-slate-500">Market Environment claim-context snapshots. State points are not inferred intervals.</p>
                    <div className="mt-3 space-y-2">
                      {tracks?.market_state.points.length ? tracks.market_state.points.map((point, index) => (
                        <div key={`${String(point.dimension)}-${String(point.as_of_date)}-${index}`} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 p-2 text-[10px]">
                          <div><div className="font-semibold text-slate-800">{String(point.dimension ?? "Market dimension")}</div><div className="mt-0.5 text-slate-500">As of {rawTime(point.as_of_date)} · {label(point.directional_state)}</div></div>
                          <div className="text-right"><Status value={point.canonical_state_label} /><div className="mt-1 text-slate-500">{label(point.freshness_status)}</div></div>
                        </div>
                      )) : <p className="text-[10px] text-slate-500">No exact-scope market-state points were established for this view.</p>}
                    </div>
                    <p className="mt-2 text-[10px] leading-4 text-slate-500">{tracks?.market_state.notice}</p>
                  </section>

                  <section className="rounded-xl border border-slate-200 p-3">
                    <div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">2. Strategy performance and capital path</h3><Status value={tracks?.strategy_performance.status} /></div>
                    <p className="mt-1 text-[10px] leading-4 text-slate-500">No return series is established by this projection. Canonical capital-base observations, when available, are shown separately.</p>
                    {tracks?.strategy_performance.capital_base_observations ? <div className="mt-3"><SeriesTable title="Capital base observations — not investment returns" series={tracks.strategy_performance.capital_base_observations} /></div> : <p className="mt-3 text-[10px] text-slate-500">Capital-base observations are not available in the selected window.</p>}
                    <p className="mt-2 text-[10px] leading-4 text-slate-500">{tracks?.strategy_performance.notice}</p>
                  </section>

                  <section className="rounded-xl border border-slate-200 p-3">
                    <div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">3. Drawdown and recovery</h3><Status value={tracks?.drawdown_recovery.status} /></div>
                    <p className="mt-1 text-[10px] leading-4 text-slate-500">Canonical DAS series and summaries only. No peaks, troughs or recovery duration are reconstructed by PTL.</p>
                    <div className="mt-3 space-y-2">
                      {tracks?.drawdown_recovery.series.length ? tracks.drawdown_recovery.series.map((series) => <SeriesTable key={series.metric_key} title={label(series.metric_key)} series={series} />) : <p className="text-[10px] text-slate-500">No method-complete, timestamped drawdown series is available.</p>}
                      {tracks?.drawdown_recovery.canonical_summaries.map((item, index) => <div key={`${String(item.metric_key)}-${index}`} className="rounded-lg bg-slate-50 p-2 text-[10px] text-slate-700"><strong>{label(item.metric_key)}:</strong> {valueLabel(item.value, typeof item.display_unit === "string" ? item.display_unit : typeof item.unit === "string" ? item.unit : null, typeof item.display_scale === "number" ? item.display_scale : 1)} · {String(item.methodology ?? "Method not supplied")}</div>)}
                    </div>
                    <p className="mt-2 text-[10px] leading-4 text-slate-500">{tracks?.drawdown_recovery.notice}</p>
                  </section>

                  <section className="rounded-xl border border-slate-200 p-3">
                    <div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">4. Material events and recorded observations</h3><Status value={tracks?.material_events.status} /></div>
                    <div className="mt-3 grid grid-cols-2 gap-2">
                      <Metric name="Source evidence observations" value={tracks?.material_events.source_evidence_observation_count ?? 0} />
                      <Metric name="Analytical output changes" value={tracks?.material_events.analytical_output_change_count ?? 0} />
                    </div>
                    <p className="mt-3 text-[10px] leading-4 text-slate-500">{tracks?.material_events.notice}</p>
                  </section>

                  <section className="rounded-xl border border-slate-200 p-3 lg:col-span-2">
                    <div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">5. Evidence coverage and temporal continuity</h3><Status value={tracks?.evidence_coverage.status} /></div>
                    <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                      <Metric name="Required evidence coverage" value={ratioLabel(tracks?.evidence_coverage.required_evidence_coverage_ratio ?? null)} />
                      <Metric name="Eligible evidence class coverage" value={ratioLabel(tracks?.evidence_coverage.eligible_evidence_class_coverage_ratio ?? null)} />
                      <Metric name="Registered / eligible objects" value={`${tracks?.evidence_coverage.registered_evidence_count ?? "Not assessed"} / ${tracks?.evidence_coverage.eligible_evidence_count ?? "Not assessed"}`} />
                      <Metric name="Missing requirements" value={tracks?.evidence_coverage.missing_required_requirement_count ?? "Not assessed"} note={`Required: ${tracks?.evidence_coverage.required_requirement_count ?? "Not assessed"}`} />
                    </div>
                    <div className="mt-2 text-[10px] text-slate-600">Assessment: {label(tracks?.evidence_coverage.assessment_state)} · Observed evidence period: {rawTime(tracks?.evidence_coverage.observed_period_start)} → {rawTime(tracks?.evidence_coverage.observed_period_end)}</div>
                    <p className="mt-2 text-[10px] leading-4 text-slate-500">{tracks?.evidence_coverage.notice}</p>
                  </section>
                </div>
              </Panel>

              <Panel title="Historical Findings & Activity Register" action={<span className="text-[10px] text-slate-500">{register?.pagination.total_filtered_records ?? 0} filtered records</span>}>
                <div className="mb-3 flex flex-wrap items-start gap-2 rounded-lg border border-blue-200 bg-blue-50/70 px-3 py-2 text-[10px] leading-4 text-blue-950"><AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" /><p>Record families remain distinct: source evidence observations, Market Environment observations and canonical analytical output changes are not generic verified activity or TVS outcomes. Chronology and co-movement do not establish cause.</p></div>
                {register?.pagination.source_history_truncated ? <p className="mb-3 text-[10px] text-amber-800">The source history is bounded or truncated. This page does not imply that the displayed register is the complete authorized history.</p> : null}
                {register?.items.length ? <div className="space-y-2">{register.items.map((item, index) => <RegisterItem key={`${item.record_type}-${String(item.title)}-${index}`} item={item} />)}</div> : <p className="py-6 text-center text-xs text-slate-500">No records match the current time window and register filters.</p>}
                <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-3">
                  <div className="text-[10px] text-slate-500">Page {register?.pagination.page ?? page} · {register?.pagination.page_size ?? 25} per page</div>
                  <div className="flex items-center gap-2">
                    <button type="button" onClick={() => changePage(page - 1)} disabled={page <= 1 || loadingHistory} className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 disabled:opacity-40"><ChevronLeft className="h-3 w-3" /> Previous</button>
                    <button type="button" onClick={() => changePage(page + 1)} disabled={!register?.pagination.has_next || loadingHistory} className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 disabled:opacity-40">Next <ChevronRight className="h-3 w-3" /></button>
                  </div>
                </div>
              </Panel>

              <Panel title="Historical interpretation boundaries">
                <div className="grid gap-2 sm:grid-cols-2">
                  <Metric name="Pre / during / post episode windows" value={label(history.episode_windows.status)} note={history.episode_windows.reason} />
                  <Metric name="Material findings" value={label(history.historical_findings.status)} note={history.historical_findings.reason} />
                  <Metric name="Causal attribution" value={label(history.interpretation_guardrails.causal_attribution)} />
                  <Metric name="PTL-calculated metrics" value={history.interpretation_guardrails.ptl_calculated_metrics ? "Yes" : "No"} />
                </div>
              </Panel>
            </>
          ) : null}
        </div>
      </div>

      <footer className="rounded-xl border border-slate-200 bg-white p-4 text-[10px] leading-5 text-slate-500">
        <div className="flex items-center gap-2 font-semibold text-slate-700"><ShieldAlert className="h-3.5 w-3.5" /> Controlled workspace projection · not publication</div>
        {history?.notices.map((notice, index) => <p key={`${index}-${notice}`} className="mt-1">{notice}</p>)}
      </footer>
    </main>
  );
}

