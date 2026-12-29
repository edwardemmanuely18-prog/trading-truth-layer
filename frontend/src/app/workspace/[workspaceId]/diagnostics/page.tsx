"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "next/navigation";

import Navbar from "@/components/Navbar";
import { useEvidenceAcquisitionAutoRefresh } from "@/lib/useEvidenceAcquisitionAutoRefresh";
import {
  buildEvidenceAcquisitionHealthChecks,
  summarizeEvidenceAcquisitionHealthChecks,
} from "@/lib/evidence-acquisition-diagnostics-projection";
import {
  getEvidenceAcquisitionDiagnostics,
  getEvidenceAcquisitionOverview,
  type EvidenceAcquisitionDiagnostics,
  type EvidenceAcquisitionOverview,
} from "@/lib/api";

type EngineKey = "desktop" | "gateway" | "financial";
type Tone = "success" | "warning" | "danger" | "neutral" | "info";

const ENGINES: Array<{ key: EngineKey; title: string; description: string }> = [
  { key: "desktop", title: "Desktop Trading Engine", description: "Customer-side trading terminals, authenticated sessions and paired bridges." },
  { key: "gateway", title: "Gateway Engine", description: "Hosted broker APIs, exchange gateways and institutional network protocols." },
  { key: "financial", title: "Financial Engine", description: "Banking, custody, settlement, treasury and institutional financial infrastructure." },
];

function count(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value)
    ? new Intl.NumberFormat().format(value)
    : "Not reported";
}

function dateLabel(value: string | null | undefined): string {
  if (!value) return "Not recorded";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? "Not recorded"
    : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(parsed);
}

function humanize(value: string | null | undefined): string {
  if (!value) return "Not reported";
  return value.trim().replace(/[_-]+/g, " ").replace(/\s+/g, " ").toLowerCase()
    .replace(/\b[a-z]/g, (letter) => letter.toUpperCase());
}

function toneFor(value: string | null | undefined): Tone {
  const state = String(value || "").trim().toLowerCase();
  if (["healthy", "running", "ready", "success", "workspace_healthy"].includes(state)) return "success";
  if (["degraded", "partial", "attention", "warning"].includes(state)) return "warning";
  if (["unhealthy", "failed", "error"].includes(state)) return "danger";
  if (["registered", "connected", "workspace_configured", "configured", "verified"].includes(state)) return "info";
  if (["not_configured", "not_registered", "not_applicable", "not_certified", "not_recorded"].includes(state)) return "neutral";
  if (state === "unknown") return "warning";
  return "neutral";
}

function StatusPill({ label, tone }: { label: string; tone: Tone }) {
  const styles: Record<Tone, string> = {
    success: "border-emerald-200 bg-emerald-50 text-emerald-800",
    warning: "border-amber-200 bg-amber-50 text-amber-800",
    danger: "border-rose-200 bg-rose-50 text-rose-800",
    info: "border-blue-200 bg-blue-50 text-blue-800",
    neutral: "border-slate-200 bg-slate-100 text-slate-600",
  };
  return <span className={"inline-flex items-center rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-[0.1em] " + styles[tone]}>{label}</span>;
}

function MetricCard({ label, value, detail, accent = "slate" }: {
  label: string;
  value: string | number;
  detail: string;
  accent?: "slate" | "blue" | "teal" | "violet";
}) {
  const accents = {
    slate: "border-t-slate-400",
    blue: "border-t-blue-600",
    teal: "border-t-teal-600",
    violet: "border-t-violet-600",
  };
  return (
    <article className={"flex min-w-0 flex-col rounded-xl border border-slate-200 border-t-[3px] bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] " + accents[accent]}>
      <p className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-500">{label}</p>
      <p className="mt-2.5 text-[26px] font-semibold leading-none tracking-tight tabular-nums text-slate-950">{value}</p>
      <p className="mt-2 text-[10px] leading-4 text-slate-500">{detail}</p>
    </article>
  );
}

function MiniMetric({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2.5">
      <p className="text-[8px] font-bold uppercase tracking-[0.1em] text-slate-400">{label}</p>
      <p className="mt-1 text-sm font-semibold tabular-nums text-slate-900">{value}</p>
    </div>
  );
}

export default function EvidenceAcquisitionDiagnosticsPage() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);
  const [diagnostics, setDiagnostics] = useState<EvidenceAcquisitionDiagnostics | null>(null);
  const [overview, setOverview] = useState<EvidenceAcquisitionOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const refreshInProgress = useRef(false);
  const refreshQueued = useRef(false);
  const requestSequence = useRef(0);
  const loadRef = useRef<(quiet?: boolean) => Promise<void>>(async () => undefined);

  const load = useCallback(async (quiet = false) => {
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
      const [nextDiagnostics, nextOverview] = await Promise.all([
        getEvidenceAcquisitionDiagnostics(workspaceId),
        getEvidenceAcquisitionOverview(workspaceId),
      ]);
      if (requestId === requestSequence.current && requestedWorkspaceId === workspaceId) {
        setDiagnostics(nextDiagnostics);
        setOverview(nextOverview);
      }
    } catch (caught) {
      if (requestId === requestSequence.current && requestedWorkspaceId === workspaceId) {
        setError(caught instanceof Error ? caught.message : "The authorized diagnostics projection could not be loaded.");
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
    if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
      setError("A valid workspace could not be identified.");
      setLoading(false);
      return;
    }
    setDiagnostics(null);
    setOverview(null);
    setLoading(true);
    setError(null);
    void load();
  }, [workspaceId, load]);

  useEvidenceAcquisitionAutoRefresh(workspaceId, () => {
    void load(true);
  });

  const catalogueByEngine = useMemo(() => {
    const rows = overview?.provider_definitions ?? [];
    return {
      desktop: rows.filter((item) => item.catalogue_registered && ["desktop", "desktop_trading", "desktop_trading_engine"].includes(item.engine.toLowerCase())).length,
      gateway: rows.filter((item) => item.catalogue_registered && ["gateway", "gateway_engine", "gateway_trading_engine"].includes(item.engine.toLowerCase())).length,
      financial: rows.filter((item) => item.catalogue_registered && ["financial", "financial_engine"].includes(item.engine.toLowerCase())).length,
    };
  }, [overview]);

  const healthChecks = useMemo(
    () => buildEvidenceAcquisitionHealthChecks(diagnostics),
    [diagnostics],
  );
  const healthCounts = useMemo(
    () => summarizeEvidenceAcquisitionHealthChecks(healthChecks),
    [healthChecks],
  );
  const bridge = diagnostics?.bridge;

  if (loading && !diagnostics) {
    return (
      <div className="min-h-screen bg-slate-50">
        <Navbar />
        <main className="mx-auto max-w-[1440px] px-4 py-6 sm:px-6 lg:px-8">
          <section className="rounded-xl border border-slate-200 bg-white p-6" role="status" aria-busy="true">
            <div className="h-4 w-56 animate-pulse rounded bg-slate-100" />
            <p className="mt-3 text-xs text-slate-500">Reading process-local runtime and workspace-persisted acquisition state…</p>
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
                <StatusPill label="Read-only diagnostics" tone="info" />
              </div>
              <p className="mt-4 text-[9px] font-bold uppercase tracking-[0.2em] text-cyan-200">Runtime and bridge observability</p>
              <h1 className="mt-1 text-3xl font-semibold tracking-tight sm:text-4xl">Diagnostics</h1>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">
                Process-local acquisition runtime, engine registration, bridge readiness and persisted workspace coverage. Diagnostics do not replace provider verification or a live synchronization.
              </p>
              <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-[9px] font-medium uppercase tracking-[0.13em] text-slate-400">
                <span>Workspace / {workspaceId}</span>
                <span>Operational snapshot</span>
                <span>Runtime version / {diagnostics?.runtime_version ?? "Not reported"}</span>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-3 lg:justify-end">
              <div className="rounded-lg border border-white/15 bg-white/5 px-3 py-2">
                <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Runtime state</p>
                <div className="mt-1"><StatusPill label={humanize(diagnostics?.runtime_state)} tone={toneFor(diagnostics?.runtime_state)} /></div>
              </div>
              <button type="button" onClick={() => void load(true)} disabled={refreshing} className="inline-flex min-h-10 items-center justify-center rounded-lg border border-blue-300/30 bg-blue-500 px-4 py-2 text-xs font-semibold text-white transition hover:bg-blue-400 disabled:opacity-50">
                {refreshing ? "Refreshing…" : "Refresh diagnostics"}
              </button>
            </div>
          </div>
        </header>

        {error ? (
          <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-4" role="alert">
            <p className="text-xs font-semibold text-rose-900">Diagnostics could not be refreshed</p>
            <p className="mt-1 text-xs leading-5 text-rose-800">{error}</p>
            <button type="button" onClick={() => void load()} className="mt-3 rounded-lg border border-rose-300 bg-white px-3 py-2 text-[10px] font-semibold text-rose-800">Retry loading</button>
          </div>
        ) : null}

        <section className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <MetricCard label="Registered engines" value={count(diagnostics?.registered_engines)} detail={count(diagnostics?.running_engines) + " engines currently running in this process."} accent="blue" />
          <MetricCard label="Runtime providers" value={count(diagnostics?.registered_providers)} detail="Process-local provider registry records, not catalogue identities." accent="teal" />
          <MetricCard label="Runtime active connections" value={count(diagnostics?.active_connections)} detail="Process-local runtime records; workspace totals are shown below." />
          <MetricCard label="Process sync jobs" value={count(diagnostics?.synchronization_jobs)} detail="Current runtime coordinator jobs, not historical workspace attempts." accent="violet" />
        </section>

        <section className="mt-5">
          <div className="mb-3">
            <p className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">Persisted workspace operations</p>
            <h2 className="mt-1 text-base font-semibold tracking-tight text-slate-950">Provider connection and synchronization coverage</h2>
            <p className="mt-1 text-xs leading-5 text-slate-500">Workspace-scoped persisted totals. These are separate from process-local runtime and coordinator counters above.</p>
          </div>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <MetricCard label="Configured connections" value={count(diagnostics?.workspace_summary?.configured_connections)} detail="Saved provider connection records in this workspace." accent="blue" />
            <MetricCard label="Connected" value={count(diagnostics?.workspace_summary?.connected_connections)} detail="Persisted connections currently reporting connected." accent="teal" />
            <MetricCard label="Healthy" value={count(diagnostics?.workspace_summary?.healthy_connections)} detail="Connections with a persisted healthy state." />
            <MetricCard label="Verified" value={count(diagnostics?.workspace_summary?.verified_connections)} detail="Connections with a successful verification result." accent="violet" />
            <MetricCard label="Sync attempts" value={count(diagnostics?.workspace_summary?.synchronization_attempts)} detail="All recorded workspace synchronization attempts." />
            <MetricCard label="Successful syncs" value={count(diagnostics?.workspace_summary?.successful_synchronizations)} detail={count(diagnostics?.workspace_summary?.successful_synchronization_provider_group_coverage) + " configured provider groups with a successful sync."} accent="teal" />
            <MetricCard label="Failed syncs" value={count(diagnostics?.workspace_summary?.failed_synchronizations)} detail="Historical failed attempts remain visible after recovery." accent="violet" />
            <MetricCard label="Active syncs" value={count(diagnostics?.workspace_summary?.active_synchronizations)} detail="Workspace connections currently synchronizing." />
          </div>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-[10px] text-slate-500">
            <span>Configured provider groups / {count(diagnostics?.workspace_summary?.configured_provider_groups)}</span>
            <span>Certified provider groups / {count(diagnostics?.workspace_summary?.certified_provider_groups)}</span>
            <span>Latest synchronization / {dateLabel(diagnostics?.workspace_summary?.latest_synchronization)}</span>
          </div>
        </section>

        <section className="mt-7">
          <div className="mb-3">
            <p className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">Runtime components</p>
            <h2 className="mt-1 text-base font-semibold tracking-tight text-slate-950">Engine registration and readiness</h2>
            <p className="mt-1 text-xs leading-5 text-slate-500">Catalogue support, engine-native registry entries, central runtime records and workspace connections are separate signals.</p>
          </div>
          <div className="grid gap-3 lg:grid-cols-3">
            {ENGINES.map((engine) => {
              const check = diagnostics?.engine_checks.find((item) => item.engine === engine.key);
              const workspaceCheck = diagnostics?.workspace_engine_checks?.find((item) => item.engine === engine.key);
              const summary = overview?.engines[engine.key];
              const engineRows = (overview?.provider_definitions ?? []).filter((item) => {
                const normalized = item.engine.toLowerCase();
                if (engine.key === "desktop") return ["desktop", "desktop_trading", "desktop_trading_engine"].includes(normalized);
                if (engine.key === "gateway") return ["gateway", "gateway_engine", "gateway_trading_engine"].includes(normalized);
                return ["financial", "financial_engine"].includes(normalized);
              });
              return (
                <article key={engine.key} className="flex min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Acquisition engine</p>
                      <h3 className="mt-1 text-sm font-semibold text-slate-950">{engine.title}</h3>
                    </div>
                    <StatusPill label={humanize(workspaceCheck?.status ?? check?.status)} tone={toneFor(workspaceCheck?.status ?? check?.status)} />
                  </div>
                  <p className="mt-2 min-h-8 text-[10px] leading-4 text-slate-500">{engine.description}</p>
                  <div className="mt-4 grid grid-cols-2 gap-2">
                    <MiniMetric label="Supported identities" value={count(catalogueByEngine[engine.key])} />
                    <MiniMetric label="Engine registry entries" value={count(engineRows.filter((item) => item.engine_registry_registered).length)} />
                    <MiniMetric label="Central runtime records" value={count(engineRows.filter((item) => item.registry_registered).length)} />
                    <MiniMetric label="Certified adapters" value={count(engineRows.filter((item) => item.certified).length)} />
                    <MiniMetric label="Engine health providers" value={count(check?.provider_count)} />
                    <MiniMetric label="Configured connections" value={count(summary?.configured_connections)} />
                    <MiniMetric label="Connected" value={count(summary?.connected_connections)} />
                    <MiniMetric label="Healthy" value={count(summary?.healthy_connections)} />
                    <MiniMetric label="Evidence packages" value={count(summary?.evidence_packages)} />
                  </div>
                  <div className="mt-3 flex flex-wrap gap-2 border-t border-slate-100 pt-3">
                    <StatusPill label={check?.registered ? "Runtime registered" : "Runtime not registered"} tone={check?.registered ? "success" : "neutral"} />
                    <StatusPill label={summary?.entitled ? "Workspace entitled" : "Entitlement not confirmed"} tone={summary?.entitled ? "info" : "neutral"} />
                    {workspaceCheck?.detail ? <p className="w-full text-[9px] leading-4 text-slate-500">{workspaceCheck.detail}</p> : null}
                  </div>
                </article>
              );
            })}
          </div>
        </section>

        <section className="mt-7 grid gap-3 lg:grid-cols-2">
          <article className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Transport composition</p>
                <h2 className="mt-1 text-sm font-semibold text-slate-950">Acquisition bridge</h2>
              </div>
              <StatusPill label={bridge?.healthy ? "Healthy" : "Not healthy / incomplete"} tone={bridge?.healthy ? "success" : "warning"} />
            </div>
            <div className="mt-4 grid grid-cols-2 gap-2">
              <MiniMetric label="Registered engines" value={count(bridge?.registered_engines)} />
              <MiniMetric label="Desktop registered" value={bridge?.desktop_registered ? "Yes" : "No"} />
              <MiniMetric label="Gateway registered" value={bridge?.gateway_registered ? "Yes" : "No"} />
              <MiniMetric label="Financial registered" value={bridge?.financial_registered ? "Yes" : "No"} />
            </div>
            <p className="mt-3 text-[10px] leading-5 text-slate-500">A bridge engine marked not registered is a composition/deployment state. It does not imply a failed workspace provider connection.</p>
          </article>

          <article className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Health monitor</p>
                <h2 className="mt-1 text-sm font-semibold text-slate-950">Component health checks</h2>
              </div>
              <StatusPill label={humanize(diagnostics?.runtime_health)} tone={toneFor(diagnostics?.runtime_health)} />
            </div>
            <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
              <MiniMetric label="Total" value={count(healthCounts?.total)} />
              <MiniMetric label="Healthy" value={count(healthCounts?.healthy)} />
              <MiniMetric label="Degraded" value={count(healthCounts?.degraded)} />
              <MiniMetric label="Unhealthy" value={count(healthCounts?.unhealthy)} />
              <MiniMetric label="Informational" value={count(healthCounts?.informational)} />
              <MiniMetric label="Not recorded" value={count(healthCounts?.not_recorded)} />
              <MiniMetric label="Unknown" value={count(healthCounts?.unknown)} />
            </div>
            <div className="mt-4 flex flex-wrap gap-2 text-[9px] text-slate-500">
              <span>Started / {dateLabel(diagnostics?.started_at)}</span>
              <span>Last check / {dateLabel(diagnostics?.last_health_check)}</span>
            </div>
          </article>
        </section>

        <section className="mt-7">
          <div className="mb-3">
            <p className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">Health detail</p>
            <h2 className="mt-1 text-base font-semibold tracking-tight text-slate-950">Recorded component checks</h2>
          </div>
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
            <div className="overflow-x-auto">
              <table className="min-w-[700px] w-full text-left">
                <thead className="bg-slate-50">
                  <tr>{["Component", "Status", "Details", "Last checked"].map((item) => <th key={item} className="px-3 py-2.5 text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">{item}</th>)}</tr>
                </thead>
                <tbody>
                  {healthChecks.map((check) => (
                    <tr key={check.component} className="border-t border-slate-100">
                      <td className="px-3 py-3 text-xs font-semibold text-slate-900">{humanize(check.component)}</td>
                      <td className="px-3 py-3"><StatusPill label={humanize(check.status)} tone={toneFor(check.status)} /></td>
                      <td className="max-w-[620px] px-3 py-3 text-[10px] leading-5 text-slate-600">{check.detail ?? "Process-local health monitor status."}</td>
                      <td className="px-3 py-3 text-xs text-slate-600">{dateLabel(check.checked_at)}</td>
                    </tr>
                  ))}
                  {healthChecks.length === 0 ? <tr><td colSpan={4} className="px-4 py-10 text-center text-xs text-slate-500">The runtime has not recorded component health checks yet.</td></tr> : null}
                </tbody>
              </table>
            </div>
          </div>
        </section>

        <section className="mt-7 rounded-xl border border-amber-200 bg-amber-50/70 p-4">
          <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-amber-800">Reporting boundaries</p>
          <h2 className="mt-1 text-sm font-semibold text-amber-950">Diagnostics are observational, not a provider test</h2>
          <div className="mt-3 grid gap-2 text-[10px] leading-5 text-amber-950 sm:grid-cols-2">
            <p className="rounded-lg border border-amber-200/80 bg-white/70 p-3">Runtime and bridge metrics describe the current API process. They are not historical counts and do not replace persisted workspace connection records.</p>
            <p className="rounded-lg border border-amber-200/80 bg-white/70 p-3">Workspace connection and evidence-package totals are read separately. No provider is authenticated, pinged or synchronized by this page.</p>
          </div>
          <p className="mt-3 text-[10px] leading-5 text-amber-900">A healthy process or bridge does not prove a specific provider account is verified or able to acquire evidence. Use Provider Connections for connection-specific verification and synchronization.</p>
        </section>
      </main>
    </div>
  );
}
