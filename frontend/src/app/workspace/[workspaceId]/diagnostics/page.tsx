"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock3,
  Layers3,
  Network,
  RefreshCw,
  Server,
  ShieldCheck,
  XCircle,
  type LucideIcon,
} from "lucide-react";
import Navbar from "../../../../components/Navbar";
import {
  getEvidenceAcquisitionDiagnostics,
  type EvidenceAcquisitionDiagnostics,
  type EvidenceAcquisitionHealthCheck,
} from "../../../../lib/api";

function display(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "Not reported";
  return typeof value === "number" ? value.toLocaleString() : value.replace(/_/g, " ");
}

function dateLabel(value: string | null | undefined): string {
  if (!value) return "Not recorded";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Not recorded";
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "medium",
    timeZone: "UTC",
  }).format(date) + " UTC";
}

function healthTone(value: string): "success" | "warning" | "danger" | "neutral" {
  const state = value.toLowerCase();
  if (["healthy", "ready", "running", "passed", "success"].includes(state)) return "success";
  if (["degraded", "warning", "pending", "initializing", "stopped"].includes(state)) return "warning";
  if (["unhealthy", "failed", "error"].includes(state)) return "danger";
  return "neutral";
}

function StateBadge({ value }: { value: string }) {
  const tone = healthTone(value);
  const styles = {
    success: "border-emerald-200 bg-emerald-50 text-emerald-800",
    warning: "border-amber-200 bg-amber-50 text-amber-800",
    danger: "border-rose-200 bg-rose-50 text-rose-800",
    neutral: "border-slate-200 bg-slate-50 text-slate-600",
  };
  const Icon = tone === "success" ? CheckCircle2 : tone === "danger" ? XCircle : tone === "warning" ? AlertTriangle : Activity;
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.1em] ${styles[tone]}`}>
      <Icon className="h-3 w-3" /> {display(value)}
    </span>
  );
}

function MetricCard({ label, value, detail, icon: Icon }: {
  label: string;
  value: string | number;
  detail: string;
  icon: LucideIcon;
}) {
  return (
    <article className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <div className="flex items-center gap-2 text-[9px] font-bold uppercase tracking-[0.13em] text-slate-500">
        <Icon className="h-3.5 w-3.5 text-slate-400" /> {label}
      </div>
      <div className="mt-2 text-2xl font-semibold tracking-tight text-slate-950 tabular-nums">{display(value)}</div>
      <p className="mt-1 text-[10px] leading-4 text-slate-500">{detail}</p>
    </article>
  );
}

function HealthCheckRow({ item }: { item: EvidenceAcquisitionHealthCheck }) {
  return (
    <div className="flex flex-col gap-2 border-t border-slate-100 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0">
        <p className="text-xs font-semibold capitalize text-slate-900">{display(item.component)}</p>
        <p className="mt-1 text-[9px] text-slate-400">Last check: {dateLabel(item.checked_at)}</p>
      </div>
      <StateBadge value={item.status} />
    </div>
  );
}

export default function EvidenceAcquisitionDiagnosticsPage() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);
  const [data, setData] = useState<EvidenceAcquisitionDiagnostics | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await getEvidenceAcquisitionDiagnostics(workspaceId);
      setData(result);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Diagnostics could not be loaded.");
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

  const runtime = data?.runtime_state ?? "not_loaded";
  const health = data?.runtime_health ?? "unknown";
  const bridge = data?.bridge;
  const certification = data?.certification_engine;

  return (
    <div className="min-h-screen bg-slate-50 text-slate-950">
      <Navbar workspaceId={workspaceId} />
      <main className="mx-auto max-w-[1440px] px-5 pb-12 pt-6 sm:px-7 lg:px-9">
        <header className="overflow-hidden rounded-2xl bg-slate-950 text-white shadow-[0_16px_40px_rgba(15,23,42,0.12)]">
          <div className="grid gap-5 px-5 py-5 sm:px-7 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end lg:px-9 lg:py-7">
            <div>
              <p className="text-[9px] font-bold uppercase tracking-[0.18em] text-cyan-200">Evidence Acquisition / Runtime observability</p>
              <h1 className="mt-2 text-2xl font-semibold tracking-tight sm:text-3xl">Acquisition Diagnostics</h1>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">
                Read-only process health, engine registration, provider runtime and bridge diagnostics for the active API process.
              </p>
              <p className="mt-3 text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-400">Workspace / {workspaceId} · Runtime process scope</p>
            </div>
            <div className="flex flex-wrap items-center gap-2 lg:justify-end">
              <div className="rounded-lg border border-white/15 bg-white/5 px-3 py-2">
                <p className="text-[8px] font-bold uppercase tracking-[0.15em] text-slate-400">Runtime</p>
                <div className="mt-1"><StateBadge value={runtime} /></div>
              </div>
              <div className="rounded-lg border border-white/15 bg-white/5 px-3 py-2">
                <p className="text-[8px] font-bold uppercase tracking-[0.15em] text-slate-400">Health</p>
                <div className="mt-1"><StateBadge value={health} /></div>
              </div>
              <button
                type="button"
                onClick={() => setAttempt((value) => value + 1)}
                disabled={loading}
                className="inline-flex min-h-10 items-center gap-2 rounded-lg bg-blue-500 px-4 py-2 text-xs font-semibold text-white transition hover:bg-blue-400 disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
                {loading ? "Refreshing…" : "Refresh diagnostics"}
              </button>
            </div>
          </div>
        </header>

        <div className="mt-4 rounded-xl border border-blue-200 bg-blue-50/80 p-4">
          <div className="flex items-start gap-2.5">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-blue-700" />
            <div>
              <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-blue-900">Interpretation boundary</p>
              <p className="mt-1 text-xs leading-5 text-blue-950">
                These metrics describe the current process, not workspace-persisted provider connections. They do not prove that a customer connection is verified, that evidence was acquired, or that a Registry record was created.
              </p>
            </div>
          </div>
        </div>

        {error ? (
          <section className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-4" role="alert">
            <p className="text-xs font-semibold text-rose-900">Diagnostics could not be refreshed</p>
            <p className="mt-1 text-xs leading-5 text-rose-800">{error}</p>
            <button
              type="button"
              onClick={() => setAttempt((value) => value + 1)}
              disabled={loading}
              className="mt-3 min-h-9 rounded-lg border border-rose-300 bg-white px-3 py-2 text-xs font-semibold text-rose-900 hover:bg-rose-100 disabled:opacity-50"
            >
              Retry diagnostics
            </button>
          </section>
        ) : null}

        {loading && !data ? (
          <div className="mt-5 rounded-xl border border-slate-200 bg-white p-5" role="status" aria-busy="true">
            <div className="h-4 w-48 animate-pulse rounded bg-slate-100" />
            <p className="mt-3 text-xs text-slate-500">Reading runtime and bridge diagnostics…</p>
          </div>
        ) : null}

        {data ? (
          <>
            <section className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <MetricCard label="Registered engines" value={data.registered_engines} detail="Acquisition engines registered in this process." icon={Server} />
              <MetricCard label="Running engines" value={data.running_engines} detail="Engines currently reporting as running." icon={Activity} />
              <MetricCard label="Registered providers" value={data.registered_providers} detail="Provider records in the process registry." icon={Layers3} />
              <MetricCard label="Active connections" value={data.active_connections} detail="Runtime provider connections reported active." icon={Network} />
              <MetricCard label="Synchronizing providers" value={data.synchronizing_providers} detail="Runtime providers currently synchronizing." icon={RefreshCw} />
              <MetricCard label="Failed providers" value={data.failed_providers} detail="Runtime provider records with failed state." icon={AlertTriangle} />
              <MetricCard label="Failed engines" value={data.failed_engines} detail="Engines reporting a failed runtime state." icon={XCircle} />
              <MetricCard label="Synchronization jobs" value={data.synchronization_jobs} detail="Process-local synchronization coordinator count." icon={Clock3} />
            </section>

            <section className="mt-6 grid gap-4 xl:grid-cols-2">
              <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                <div className="border-b border-slate-100 px-4 py-4">
                  <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Runtime health monitor</p>
                  <h2 className="mt-1 text-sm font-semibold text-slate-950">Component checks</h2>
                  <p className="mt-1 text-[10px] leading-4 text-slate-500">Unknown checks remain unknown; the page does not substitute missing observations with healthy status.</p>
                </div>
                {data.health_checks.length ? data.health_checks.map((item) => <HealthCheckRow key={item.component} item={item} />) : <p className="p-5 text-xs text-slate-500">No runtime health checks are registered.</p>}
              </div>

              <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                <div className="border-b border-slate-100 px-4 py-4">
                  <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Acquisition bridge</p>
                  <h2 className="mt-1 text-sm font-semibold text-slate-950">Engine registration and health</h2>
                  <p className="mt-1 text-[10px] leading-4 text-slate-500">Bridge health is a process-level adapter check, separate from per-workspace provider connection health.</p>
                </div>
                <div className="grid grid-cols-2 gap-2 p-4 sm:grid-cols-4">
                  {(["desktop", "financial", "gateway", "reporting"] as const).map((engine) => (
                    <div key={engine} className="rounded-lg border border-slate-100 bg-slate-50 p-3">
                      <p className="text-[9px] font-bold uppercase text-slate-500">{engine}</p>
                      {bridge?.statistics[`${engine}_registered`] === true ? (
                        <>
                          <p className="mt-2 text-[10px] font-semibold text-slate-800">Registered</p>
                          <div className="mt-2"><StateBadge value={bridge.health[engine] === true ? "healthy" : "unhealthy"} /></div>
                        </>
                      ) : (
                        <>
                          <p className="mt-2 text-[10px] font-semibold text-slate-500">Not registered</p>
                          <div className="mt-2"><StateBadge value="not applicable" /></div>
                        </>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            </section>

            <section className="mt-4 rounded-xl border border-slate-200 bg-white p-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Certification Engine</p>
                  <h2 className="mt-1 text-sm font-semibold text-slate-950">Certification result availability</h2>
                  <p className="mt-1 text-[10px] leading-4 text-slate-500">Certification results are distinct from runtime provider flags. This diagnostics view does not initiate a certification run.</p>
                </div>
                <StateBadge value={certification?.attached ? "attached" : "not attached"} />
              </div>
              <div className="mt-4 grid gap-2 sm:grid-cols-3">
                <MetricCard label="Recorded results" value={certification?.results_recorded ?? 0} detail="Provider certification results stored in this process registry." icon={ShieldCheck} />
                <MetricCard label="Passed results" value={certification?.summary?.passed ?? 0} detail="Completed results with passed status." icon={CheckCircle2} />
                <MetricCard label="Failed results" value={certification?.summary?.failed ?? 0} detail="Completed results with failed status." icon={XCircle} />
              </div>
            </section>

            <footer className="mt-5 flex flex-wrap justify-between gap-2 border-t border-slate-200 pt-3 text-[9px] text-slate-400">
              <span>Runtime version {data.runtime_version} · Started {dateLabel(data.started_at)}</span>
              <span>Last health check {dateLabel(data.last_health_check)}</span>
            </footer>
          </>
        ) : null}
      </main>
    </div>
  );
}

