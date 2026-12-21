"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Filter,
  Layers3,
  RefreshCw,
  Search,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import Navbar from "../../../../components/Navbar";
import {
  getEvidenceAcquisitionAdapterRegistry,
  type EvidenceAcquisitionAdapterRecord,
  type EvidenceAcquisitionAdapterRegistry,
} from "../../../../lib/api";

type StateTone = "success" | "warning" | "danger" | "neutral";

function toneFor(value: string): StateTone {
  const normalized = value.trim().toLowerCase();
  if (["passed", "active", "connected", "certified", "healthy"].includes(normalized)) return "success";
  if (["warning", "pending", "running", "registered", "stopped", "not attached"].includes(normalized)) return "warning";
  if (["failed", "unhealthy", "revoked", "error"].includes(normalized)) return "danger";
  return "neutral";
}

function StateBadge({ value }: { value: string }) {
  const tone = toneFor(value);
  const styles: Record<StateTone, string> = {
    success: "border-emerald-200 bg-emerald-50 text-emerald-800",
    warning: "border-amber-200 bg-amber-50 text-amber-800",
    danger: "border-rose-200 bg-rose-50 text-rose-800",
    neutral: "border-slate-200 bg-slate-50 text-slate-600",
  };
  const Icon = tone === "success" ? CheckCircle2 : tone === "danger" ? XCircle : tone === "warning" ? AlertTriangle : Activity;
  return (
    <span className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-[0.09em] ${styles[tone]}`}>
      <Icon className="h-3 w-3" /> {value.replace(/_/g, " ")}
    </span>
  );
}

function dateLabel(value: string | null | undefined): string {
  if (!value) return "Not recorded";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Not recorded"
    : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" }).format(date) + " UTC";
}

function ProviderRow({ provider }: { provider: EvidenceAcquisitionAdapterRecord }) {
  const result = provider.certification_result;
  return (
    <tr className="border-t border-slate-100 align-top">
      <td className="px-3 py-3">
        <p className="text-xs font-semibold text-slate-950">{provider.provider}</p>
        <p className="mt-1 text-[9px] text-slate-400">Runtime provider record</p>
      </td>
      <td className="px-3 py-3 text-xs capitalize text-slate-700">{provider.engine.replace(/_/g, " ")}</td>
      <td className="px-3 py-3"><StateBadge value={provider.runtime_state} /></td>
      <td className="px-3 py-3"><StateBadge value={provider.active ? "active" : "inactive"} /></td>
      <td className="px-3 py-3"><StateBadge value={provider.connected ? "connected" : "not connected"} /></td>
      <td className="px-3 py-3">
        <StateBadge value={provider.runtime_certified_flag ? "true" : "false"} />
        <p className="mt-1 text-[9px] leading-4 text-slate-400">Runtime flag only</p>
      </td>
      <td className="px-3 py-3">
        {result ? (
          <>
            <StateBadge value={result.status} />
            <p className="mt-1 text-[9px] leading-4 text-slate-500">{result.level.replace(/_/g, " ")} · {result.mode.replace(/_/g, " ")}</p>
          </>
        ) : (
          <>
            <StateBadge value="not recorded" />
            <p className="mt-1 text-[9px] leading-4 text-slate-400">No completed result in this process registry</p>
          </>
        )}
      </td>
      <td className="px-3 py-3">
        {result?.summary ? (
          <div className="space-y-1 text-[10px] tabular-nums text-slate-700">
            <p>{result.summary.passed_checks} / {result.summary.total_checks} passed</p>
            <p className={result.summary.failed_checks > 0 ? "text-rose-700" : "text-slate-500"}>{result.summary.failed_checks} failed · {result.summary.warning_checks} warnings</p>
          </div>
        ) : <span className="text-[10px] text-slate-400">Not available</span>}
      </td>
      <td className="px-3 py-3 text-[9px] leading-4 text-slate-500">
        {result ? dateLabel(result.completed_at) : "No result"}
      </td>
    </tr>
  );
}

function MetricCard({ label, value, detail }: { label: string; value: number; detail: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <p className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-500">{label}</p>
      <p className="mt-2 text-2xl font-semibold tabular-nums text-slate-950">{value.toLocaleString()}</p>
      <p className="mt-1 text-[10px] leading-4 text-slate-500">{detail}</p>
    </div>
  );
}

export default function AdapterRegistryPage() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);
  const [data, setData] = useState<EvidenceAcquisitionAdapterRegistry | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [search, setSearch] = useState("");
  const [engineFilter, setEngineFilter] = useState("all");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await getEvidenceAcquisitionAdapterRegistry(workspaceId));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The Adapter Registry could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    if (Number.isSafeInteger(workspaceId) && workspaceId > 0) void load();
    else {
      setError("A valid workspace could not be identified.");
      setLoading(false);
    }
  }, [workspaceId, attempt, load]);

  const providers = data?.providers ?? [];
  const engines = useMemo(() => [...new Set(providers.map((item) => item.engine))].sort(), [providers]);
  const filtered = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return providers.filter((item) => {
      const matchesEngine = engineFilter === "all" || item.engine === engineFilter;
      const text = [item.provider, item.engine, item.runtime_state, item.certification_result?.status ?? ""].join(" ").toLowerCase();
      return matchesEngine && (!needle || text.includes(needle));
    });
  }, [providers, search, engineFilter]);

  const certifiedResults = providers.filter((item) => item.certification_result?.status === "passed").length;
  const failedResults = providers.filter((item) => item.certification_result?.status === "failed").length;
  const activeProviders = providers.filter((item) => item.active).length;
  const connectedProviders = providers.filter((item) => item.connected).length;

  return (
    <div className="min-h-screen bg-slate-50 text-slate-950">
      <Navbar workspaceId={workspaceId} />
      <main className="mx-auto max-w-[1440px] px-5 pb-12 pt-6 sm:px-7 lg:px-9">
        <header className="overflow-hidden rounded-2xl bg-slate-950 text-white shadow-[0_16px_40px_rgba(15,23,42,0.12)]">
          <div className="grid gap-5 px-5 py-5 sm:px-7 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end lg:px-9 lg:py-7">
            <div>
              <p className="text-[9px] font-bold uppercase tracking-[0.18em] text-cyan-200">Evidence Acquisition / Runtime catalogue</p>
              <h1 className="mt-2 text-2xl font-semibold tracking-tight sm:text-3xl">Adapter Registry</h1>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">
                Providers registered in the active Evidence Acquisition runtime, with separately recorded certification outcomes where available.
              </p>
              <p className="mt-3 text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-400">Workspace / {workspaceId} · Runtime process scope</p>
            </div>
            <button
              type="button"
              onClick={() => setAttempt((value) => value + 1)}
              disabled={loading}
              className="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg bg-blue-500 px-4 py-2 text-xs font-semibold text-white transition hover:bg-blue-400 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              {loading ? "Refreshing…" : "Refresh registry"}
            </button>
          </div>
        </header>

        <div className="mt-4 rounded-xl border border-blue-200 bg-blue-50/80 p-4">
          <div className="flex items-start gap-2.5">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-blue-700" />
            <div>
              <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-blue-900">Registry interpretation</p>
              <p className="mt-1 text-xs leading-5 text-blue-950">
                This catalogue is process-local. A registered provider is not necessarily connected or certified. The runtime certification flag is not the same as a stored Certification Engine result. Workspace connection configuration, verification and synchronization remain on Provider Connections.
              </p>
            </div>
          </div>
        </div>

        {error ? (
          <section className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-4" role="alert">
            <p className="text-xs font-semibold text-rose-900">Adapter Registry could not be refreshed</p>
            <p className="mt-1 text-xs leading-5 text-rose-800">{error}</p>
            <button type="button" onClick={() => setAttempt((value) => value + 1)} disabled={loading} className="mt-3 min-h-9 rounded-lg border border-rose-300 bg-white px-3 py-2 text-xs font-semibold text-rose-900 hover:bg-rose-100 disabled:opacity-50">
              Retry registry
            </button>
          </section>
        ) : null}

        {loading && !data ? (
          <section className="mt-5 rounded-xl border border-slate-200 bg-white p-5" role="status" aria-busy="true">
            <div className="h-4 w-48 animate-pulse rounded bg-slate-100" />
            <p className="mt-3 text-xs text-slate-500">Reading the runtime provider and certification registries…</p>
          </section>
        ) : null}

        {data ? (
          <>
            <section className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <MetricCard label="Registered providers" value={providers.length} detail="Provider records in the current runtime." />
              <MetricCard label="Active providers" value={activeProviders} detail="Provider runtime records marked active." />
              <MetricCard label="Connected providers" value={connectedProviders} detail="Provider runtime records marked connected." />
              <MetricCard label="Passed certification results" value={certifiedResults} detail="Recorded results with passed status." />
            </section>

            <section className="mt-5 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
              <div className="flex flex-col gap-3 border-b border-slate-100 px-4 py-4 lg:flex-row lg:items-end lg:justify-between">
                <div>
                  <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Runtime catalogue</p>
                  <h2 className="mt-1 text-sm font-semibold text-slate-950">Registered providers and certification</h2>
                  <p className="mt-1 text-[10px] leading-4 text-slate-500">
                    {providers.length.toLocaleString()} runtime providers · {failedResults.toLocaleString()} recorded failed certification results.
                  </p>
                </div>
                <div className="flex flex-col gap-2 sm:flex-row">
                  <label className="relative block">
                    <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                    <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search provider or state…" className="min-h-9 w-full rounded-lg border border-slate-200 bg-white py-2 pl-9 pr-3 text-xs text-slate-800 outline-none focus:border-slate-400 sm:w-56" />
                  </label>
                  <label className="flex min-h-9 items-center gap-2 rounded-lg border border-slate-200 px-3">
                    <Filter className="h-3.5 w-3.5 text-slate-400" />
                    <select value={engineFilter} onChange={(event) => setEngineFilter(event.target.value)} aria-label="Filter by engine" className="bg-transparent text-xs text-slate-700 outline-none">
                      <option value="all">All engines</option>
                      {engines.map((engine) => <option key={engine} value={engine}>{engine.replace(/_/g, " ")}</option>)}
                    </select>
                  </label>
                </div>
              </div>
              <div className="overflow-x-auto">
                <table className="min-w-[1100px] w-full border-collapse">
                  <thead className="bg-slate-50">
                    <tr className="text-left text-[8px] font-bold uppercase tracking-[0.12em] text-slate-500">
                      {["Provider", "Engine", "Runtime state", "Active", "Connected", "Runtime certified flag", "Certification result", "Validation checks", "Completed"].map((label) => <th key={label} className="px-3 py-3">{label}</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.length ? filtered.map((provider) => <ProviderRow key={provider.engine + ":" + provider.provider} provider={provider} />) : (
                      <tr><td colSpan={9} className="px-4 py-9 text-center text-xs text-slate-500">
                        {providers.length ? "No providers match the current search and engine filter." : "No providers are registered in the current runtime process."}
                      </td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            </section>

            <footer className="mt-4 flex flex-wrap justify-between gap-2 border-t border-slate-200 pt-3 text-[9px] text-slate-400">
              <span>Runtime state: {data.runtime_state.replace(/_/g, " ")}</span>
              <span>Certification Engine {data.certification_engine_attached ? "attached" : "not attached"} · Process-local view</span>
            </footer>
          </>
        ) : null}
      </main>
    </div>
  );
}
