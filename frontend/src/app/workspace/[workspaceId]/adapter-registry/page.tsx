"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "next/navigation";

import Navbar from "@/components/Navbar";
import { useEvidenceAcquisitionAutoRefresh } from "@/lib/useEvidenceAcquisitionAutoRefresh";
import {
  getEvidenceAcquisitionOverview,
  getEvidenceAcquisitionSources,
  type EvidenceAcquisitionOverview,
  type EvidenceAcquisitionSource,
} from "@/lib/api";

type EngineKey = "desktop" | "gateway" | "financial";
type EngineFilter = "all" | EngineKey;
type Tone = "success" | "warning" | "danger" | "neutral" | "info";

const ENGINES: Array<{
  key: EngineKey;
  title: string;
  description: string;
}> = [
  {
    key: "desktop",
    title: "Desktop Trading Engine",
    description: "Desktop trading platforms, authenticated terminals and connection-scoped bridges.",
  },
  {
    key: "gateway",
    title: "Gateway Engine",
    description: "Broker APIs, exchange gateways and supported REST, FIX, WebSocket and session connectivity.",
  },
  {
    key: "financial",
    title: "Financial Engine",
    description: "Banking, custody, settlement, treasury and institutional financial infrastructure.",
  },
];

function engineKey(value: string | null | undefined): EngineKey | null {
  const normalized = String(value || "").trim().toLowerCase().replace(/[\s-]+/g, "_");
  if (["desktop", "desktop_trading", "desktop_trading_engine"].includes(normalized)) return "desktop";
  if (["gateway", "gateway_engine", "gateway_trading_engine"].includes(normalized)) return "gateway";
  if (["financial", "financial_engine"].includes(normalized)) return "financial";
  return null;
}

function humanize(value: string | null | undefined): string {
  if (!value) return "Not reported";
  return value.trim().replace(/[_-]+/g, " ").replace(/\s+/g, " ").toLowerCase()
    .replace(/\b[a-z]/g, (letter) => letter.toUpperCase());
}

function count(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value)
    ? new Intl.NumberFormat().format(value)
    : "Not reported";
}

function toneClass(tone: Tone): string {
  return {
    success: "border-emerald-200 bg-emerald-50 text-emerald-800",
    warning: "border-amber-200 bg-amber-50 text-amber-800",
    danger: "border-rose-200 bg-rose-50 text-rose-800",
    info: "border-blue-200 bg-blue-50 text-blue-800",
    neutral: "border-slate-200 bg-slate-100 text-slate-600",
  }[tone];
}

function StatusPill({ label, tone = "neutral" }: { label: string; tone?: Tone }) {
  return (
    <span className={"inline-flex max-w-full items-center rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-[0.1em] " + toneClass(tone)}>
      {label}
    </span>
  );
}

function MetricCard({
  label,
  value,
  detail,
  accent = "slate",
}: {
  label: string;
  value: string | number;
  detail: string;
  accent?: "slate" | "blue" | "teal" | "violet";
}) {
  const accentClass = {
    slate: "border-t-slate-400",
    blue: "border-t-blue-600",
    teal: "border-t-teal-600",
    violet: "border-t-violet-600",
  }[accent];
  return (
    <article className={"flex min-w-0 flex-col rounded-xl border border-slate-200 border-t-[3px] bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] " + accentClass}>
      <p className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-500">{label}</p>
      <p className="mt-2.5 text-[26px] font-semibold leading-none tracking-tight tabular-nums text-slate-950">{value}</p>
      <p className="mt-2 text-[10px] leading-4 text-slate-500">{detail}</p>
    </article>
  );
}

function MiniMetric({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="rounded-lg border border-slate-100 bg-slate-50 px-2.5 py-2">
      <p className="text-[8px] font-bold uppercase tracking-[0.1em] text-slate-400">{label}</p>
      <p className="mt-1 text-sm font-semibold tabular-nums text-slate-900">{value}</p>
    </div>
  );
}

export default function AdapterRegistryPage() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);
  const [sources, setSources] = useState<EvidenceAcquisitionSource[]>([]);
  const [overview, setOverview] = useState<EvidenceAcquisitionOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [engineFilter, setEngineFilter] = useState<EngineFilter>("all");
  const refreshInProgress = useRef(false);
  const refreshQueued = useRef(false);
  const requestSequence = useRef(0);
  const loadRef = useRef<(quiet?: boolean) => Promise<void>>(async () => undefined);

  const load = useCallback(async (quiet = false) => {
    if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) return;
    if (refreshInProgress.current) {
      refreshQueued.current = true;
      return;
    }
    refreshInProgress.current = true;
    const requestId = ++requestSequence.current;
    const requestedWorkspaceId = workspaceId;
    if (quiet) setRefreshing(true);
    else setLoading(true);
    setError(null);
    try {
      const [nextSources, nextOverview] = await Promise.all([
        getEvidenceAcquisitionSources(workspaceId),
        getEvidenceAcquisitionOverview(workspaceId),
      ]);
      if (requestId === requestSequence.current && requestedWorkspaceId === workspaceId) {
        setSources(nextSources);
        setOverview(nextOverview);
      }
    } catch (caught) {
      if (requestId === requestSequence.current && requestedWorkspaceId === workspaceId) {
        setError(caught instanceof Error ? caught.message : "The authorized adapter catalogue could not be loaded.");
      }
    } finally {
      refreshInProgress.current = false;
      if (requestId === requestSequence.current) {
        setLoading(false);
        setRefreshing(false);
      }
      if (refreshQueued.current) {
        refreshQueued.current = false;
        void loadRef.current(true);
      }
    }
  }, [workspaceId]);

  useEffect(() => {
    loadRef.current = load;
  }, [load]);

  useEffect(() => {
    requestSequence.current += 1;
    requestSequence.current += 1;
    setSources([]);
    setOverview(null);
    requestSequence.current += 1;
    setSources([]);
    setOverview(null);
    if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
      setError("A valid workspace could not be identified.");
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    void load();
  }, [workspaceId, load]);

  useEvidenceAcquisitionAutoRefresh(workspaceId, () => {
    void load(true);
  });

  const filtered = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return sources.filter((source) => {
      const bucket = engineKey(source.engine);
      const matchesEngine = engineFilter === "all" || bucket === engineFilter;
      const searchable = [source.name, source.provider_type, source.engine, source.registry_state].join(" ").toLowerCase();
      return matchesEngine && (!needle || searchable.includes(needle));
    });
  }, [sources, search, engineFilter]);

  const supportedTotal = overview?.providers.catalogue_total
    ?? sources.filter((item) => item.catalogue_registered).length;
  const engineRegistryEntries = sources.filter((item) => item.engine_registry_registered).length;
  const centralRuntimeRecords = sources.filter((item) => item.registry_registered).length;
  const certificationRecords = sources.filter((item) => item.certified).length;
  const configured = sources.reduce((sum, item) => sum + item.configured_connections, 0);
  const connected = sources.reduce((sum, item) => sum + item.connected_connections, 0);

  if (loading && sources.length === 0) {
    return (
      <div className="min-h-screen bg-slate-50">
        <Navbar />
        <main className="mx-auto max-w-[1440px] px-4 py-6 sm:px-6 lg:px-8">
          <section className="rounded-xl border border-slate-200 bg-white p-6" role="status" aria-busy="true">
            <div className="h-4 w-56 animate-pulse rounded bg-slate-100" />
            <p className="mt-3 text-xs text-slate-500">Loading provider catalogue and workspace connection aggregates…</p>
            <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{[0, 1, 2, 3].map((item) => <div key={item} className="h-24 animate-pulse rounded-lg bg-slate-100" />)}</div>
          </section>
        </main>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <Navbar />
      <main className="mx-auto max-w-[1440px] px-4 pb-12 pt-6 sm:px-6 lg:px-8">
        <header className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-950 text-white shadow-sm">
          <div className="flex flex-col gap-5 px-5 py-6 sm:px-7 sm:py-7 lg:flex-row lg:items-end lg:justify-between">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-200">Trading Truth Layer</span>
                <span className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-400">Evidence Acquisition</span>
                <StatusPill label="Workspace-scoped catalogue" tone="info" />
              </div>
              <p className="mt-4 text-[9px] font-bold uppercase tracking-[0.2em] text-cyan-200">Adapter governance and capability directory</p>
              <h1 className="mt-1 text-3xl font-semibold tracking-tight sm:text-4xl">Adapter Registry</h1>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">
                Supported provider identities, process-local registry presence, adapter certification and persisted workspace connections. Each is reported as a separate operational fact.
              </p>
              <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-[9px] font-medium uppercase tracking-[0.13em] text-slate-400">
                <span>Workspace / {workspaceId}</span>
                <span>Read-only catalogue</span>
                <span>Supported identities / {count(supportedTotal)}</span>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-3 lg:justify-end">
              <div className="rounded-lg border border-white/15 bg-white/5 px-3 py-2">
                <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Page mode</p>
                <p className="mt-1 text-xs font-semibold text-slate-100">Read only</p>
              </div>
              <button type="button" onClick={() => void load(true)} disabled={refreshing} className="inline-flex min-h-10 items-center justify-center rounded-lg border border-blue-300/30 bg-blue-500 px-4 py-2 text-xs font-semibold text-white transition hover:bg-blue-400 disabled:opacity-50">
                {refreshing ? "Refreshing…" : "Refresh catalogue"}
              </button>
            </div>
          </div>
        </header>

        {error ? (
          <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-4" role="alert">
            <p className="text-xs font-semibold text-rose-900">Adapter Registry could not be refreshed</p>
            <p className="mt-1 text-xs leading-5 text-rose-800">{error}</p>
            <button type="button" onClick={() => void load()} className="mt-3 rounded-lg border border-rose-300 bg-white px-3 py-2 text-[10px] font-semibold text-rose-800">Retry loading</button>
          </div>
        ) : null}

        <section className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
          <MetricCard label="Supported identities" value={count(supportedTotal)} detail="Canonical identities across Desktop, Gateway and Financial catalogues." accent="blue" />
          <MetricCard label="Engine registry entries" value={count(engineRegistryEntries)} detail="Provider descriptors or providers present in their engine-owned registries." accent="teal" />
          <MetricCard label="Central runtime records" value={count(centralRuntimeRecords)} detail="Provider records in the shared process-local registry." />
          <MetricCard label="Certification records" value={count(certificationRecords)} detail="Provider records with a positive certification flag." accent="violet" />
          <MetricCard label="Configured connections" value={count(configured)} detail={count(connected) + " connected workspace connection instances."} />
        </section>

        <section className="mt-7">
          <div className="mb-3">
            <p className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">Engine catalogue coverage</p>
            <h2 className="mt-1 text-base font-semibold tracking-tight text-slate-950">Provider identities by acquisition engine</h2>
          </div>
          <div className="grid gap-3 lg:grid-cols-3">
            {ENGINES.map((engine) => {
              const rows = sources.filter((item) => engineKey(item.engine) === engine.key);
              const summary = overview?.engines[engine.key];
              return (
                <article key={engine.key} className="flex min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Acquisition engine</p>
                      <h3 className="mt-1 text-sm font-semibold text-slate-950">{engine.title}</h3>
                    </div>
                    <StatusPill label={summary?.registered ? "Runtime registered" : "Not runtime registered"} tone={summary?.registered ? "success" : "neutral"} />
                  </div>
                  <p className="mt-2 min-h-8 text-[10px] leading-4 text-slate-500">{engine.description}</p>
                  <div className="mt-4 grid grid-cols-2 gap-2">
                    <MiniMetric label="Supported identities" value={count(rows.filter((item) => item.catalogue_registered).length)} />
                    <MiniMetric label="Engine registry" value={count(rows.filter((item) => item.engine_registry_registered).length)} />
                    <MiniMetric label="Central records" value={count(rows.filter((item) => item.registry_registered).length)} />
                    <MiniMetric label="Certified" value={count(rows.filter((item) => item.certified).length)} />
                    <MiniMetric label="Configured" value={count(summary?.configured_connections)} />
                    <MiniMetric label="Connected" value={count(summary?.connected_connections)} />
                    <MiniMetric label="Healthy" value={count(summary?.healthy_connections)} />
                  </div>
                  <button type="button" onClick={() => setEngineFilter(engine.key)} className="mt-auto inline-flex min-h-9 items-center self-start pt-3 text-[10px] font-semibold text-blue-700 hover:text-blue-900">
                    View {engine.title} identities <span aria-hidden="true" className="ml-1">→</span>
                  </button>
                </article>
              );
            })}
          </div>
        </section>

        <section className="mt-7">
          <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
            <div>
              <p className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">Provider directory</p>
              <h2 className="mt-1 text-base font-semibold tracking-tight text-slate-950">Supported provider identities</h2>
              <p className="mt-1 text-xs leading-5 text-slate-500">Catalogue presence does not imply runtime availability, adapter certification or a configured workspace connection.</p>
            </div>
            <div className="flex w-full flex-wrap gap-2 sm:w-auto">
              <select value={engineFilter} onChange={(event) => setEngineFilter(event.target.value as EngineFilter)} aria-label="Filter by acquisition engine" className="min-h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs text-slate-700">
                <option value="all">All engines</option>
                {ENGINES.map((engine) => <option key={engine.key} value={engine.key}>{engine.title}</option>)}
              </select>
              <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search providers…" aria-label="Search provider identities" className="min-h-9 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100 sm:w-64" />
            </div>
          </div>
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
            <div className="overflow-x-auto">
              <table className="min-w-[1200px] w-full text-left">
                <thead className="bg-slate-50">
                  <tr>{["Provider", "Engine", "Catalogue", "Engine registry", "Central runtime", "Certification", "Configured", "Connected"].map((item) => <th key={item} className="px-3 py-2.5 text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">{item}</th>)}</tr>
                </thead>
                <tbody>
                  {filtered.map((source) => (
                    <tr key={source.engine + ":" + source.name} className="border-t border-slate-100">
                      <td className="px-3 py-3">
                        <p className="text-xs font-semibold text-slate-950">{source.name}</p>
                        <p className="mt-1 text-[9px] text-slate-500">{source.provider_type}</p>
                      </td>
                      <td className="px-3 py-3 text-[10px] text-slate-700">{humanize(source.engine)}</td>
                      <td className="px-3 py-3"><StatusPill label={source.catalogue_registered ? "Supported" : "Not catalogued"} tone={source.catalogue_registered ? "info" : "neutral"} /></td>
                      <td className="px-3 py-3"><StatusPill label={source.engine_registry_registered ? "Present" : "Not present"} tone={source.engine_registry_registered ? "success" : "neutral"} /></td>
                      <td className="px-3 py-3"><StatusPill label={source.registry_registered ? "Present" : "Not present"} tone={source.registry_registered ? "info" : "neutral"} /></td>
                      <td className="px-3 py-3"><StatusPill label={source.certified ? "Certified" : "Not recorded"} tone={source.certified ? "success" : "neutral"} /></td>
                      <td className="px-3 py-3 text-xs font-semibold tabular-nums text-slate-800">{count(source.configured_connections)}</td>
                      <td className="px-3 py-3 text-xs font-semibold tabular-nums text-slate-800">{count(source.connected_connections)}</td>
                    </tr>
                  ))}
                  {!loading && filtered.length === 0 ? <tr><td colSpan={8} className="px-4 py-10 text-center text-xs text-slate-500">No provider identities match the current filters.</td></tr> : null}
                </tbody>
              </table>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 bg-slate-50 px-4 py-3 text-[10px] text-slate-500">
              <span>Showing {count(filtered.length)} of {count(sources.length)} provider identities.</span>
              <span>Workspace / {workspaceId}</span>
            </div>
          </div>
        </section>

        <section className="mt-7 rounded-xl border border-amber-200 bg-amber-50/70 p-4">
          <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-amber-800">Reporting boundaries</p>
          <h2 className="mt-1 text-sm font-semibold text-amber-950">Catalogue identity is not operational readiness</h2>
          <div className="mt-3 grid gap-2 text-[10px] leading-5 text-amber-950 sm:grid-cols-2">
            <p className="rounded-lg border border-amber-200/80 bg-white/70 p-3">Supported identities describe the catalogue. Engine registry entries describe each engine’s native provider registry; central runtime records describe the shared process registry.</p>
            <p className="rounded-lg border border-amber-200/80 bg-white/70 p-3">Certification, configured connections, connected sessions and healthy connections are separate facts. A catalogue entry can have zero configured connections.</p>
          </div>
          <p className="mt-3 text-[10px] leading-5 text-amber-900">This page is read-only. It does not probe providers, authenticate connections, initiate synchronization or perform evidence acquisition.</p>
        </section>
      </main>
    </div>
  );
}
