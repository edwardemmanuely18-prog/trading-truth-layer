"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import Navbar from "@/components/Navbar";
import {
  api,
  getEvidenceAcquisitionSources,
  getProviderConnections,
  getProviderReportingConnections,
  getProviderReportingCapabilities,
  institutionalEvidenceConnectivityApi,
} from "@/lib/api";

type Props = { workspaceId: number };

type ReadStatus = "available" | "partial" | "not_authorized" | "unavailable";

type ReadResult<T> = {
  status: Exclude<ReadStatus, "partial">;
  data: T | null;
  retrievedAt: string;
  error: string | null;
};

type CoverageSnapshot = {
  acquisitionSources: ReadResult<Awaited<ReturnType<typeof getEvidenceAcquisitionSources>>>;
  providerConnections: ReadResult<Awaited<ReturnType<typeof getProviderConnections>>>;
  reportingConnections: ReadResult<Awaited<ReturnType<typeof getProviderReportingConnections>>>;
  reportingCapabilities: ReadResult<Awaited<ReturnType<typeof getProviderReportingCapabilities>>>;
  iecProfiles: ReadResult<Awaited<ReturnType<typeof institutionalEvidenceConnectivityApi.listProfiles>>>;
  registrySummary: ReadResult<Awaited<ReturnType<typeof api.getV2EvidenceRegistrySummary>>>;
};

type EngineId = "desktop" | "gateway" | "financial";

const ENGINE_DEFINITIONS: Array<{
  id: EngineId;
  title: string;
  description: string;
}> = [
  {
    id: "desktop",
    title: "Desktop Trading Engine",
    description: "Desktop terminal and trading-platform acquisition connections.",
  },
  {
    id: "gateway",
    title: "Gateway Engine",
    description: "Broker and exchange gateway acquisition connections.",
  },
  {
    id: "financial",
    title: "Financial Engine",
    description: "Financial-source and account-data acquisition connections.",
  },
];

function formatCount(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value)
    ? new Intl.NumberFormat().format(value)
    : "Not reported";
}

function formatDate(value: string | null | undefined): string {
  if (!value) return "Not reported";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "Not reported";
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(parsed);
}

function valueLabel(value: string | null | undefined): string {
  if (!value || !value.trim()) return "Not reported";
  return value.replaceAll("_", " ").replaceAll("-", " ");
}

function booleanLabel(value: boolean | null | undefined): string {
  if (typeof value !== "boolean") return "Not reported";
  return value ? "Yes" : "No";
}

function errorText(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  if (typeof error === "string" && error.trim()) return error;
  return "The source request could not be completed.";
}

function classifyError(error: unknown): ReadResult<never>["status"] {
  const message = errorText(error);
  return /\b403\b|forbidden|not authorized|permission denied|access denied/i.test(message)
    ? "not_authorized"
    : "unavailable";
}

async function readSource<T>(reader: () => Promise<T>): Promise<ReadResult<T>> {
  try {
    const data = await reader();
    return {
      status: "available",
      data,
      retrievedAt: new Date().toISOString(),
      error: null,
    };
  } catch (error) {
    return {
      status: classifyError(error),
      data: null,
      retrievedAt: new Date().toISOString(),
      error: errorText(error),
    };
  }
}

function assertWorkspaceId(
  expectedWorkspaceId: number,
  actualWorkspaceId: number,
  sourceName: string,
): void {
  if (actualWorkspaceId !== expectedWorkspaceId) {
    throw new Error(`${sourceName} returned a workspace-scope mismatch.`);
  }
}

function normalizeEngine(value: string | null | undefined): EngineId | null {
  const engine = (value ?? "").trim().toLowerCase();
  if (["desktop", "desktop_trading", "desktop_trading_engine"].includes(engine)) {
    return "desktop";
  }
  if (["gateway", "gateway_trading", "gateway_trading_engine"].includes(engine)) {
    return "gateway";
  }
  if (["financial", "financial_engine"].includes(engine)) {
    return "financial";
  }
  return null;
}

function statusLabel(status: ReadStatus): string {
  switch (status) {
    case "available":
      return "Available";
    case "partial":
      return "Partial";
    case "not_authorized":
      return "Not authorized";
    default:
      return "Unavailable";
  }
}

function statusClass(status: ReadStatus): string {
  switch (status) {
    case "available":
      return "border-emerald-200 bg-emerald-50 text-emerald-800";
    case "partial":
      return "border-amber-200 bg-amber-50 text-amber-800";
    case "not_authorized":
      return "border-rose-200 bg-rose-50 text-rose-800";
    default:
      return "border-slate-200 bg-slate-100 text-slate-600";
  }
}

function StatusPill({ status }: { status: ReadStatus }) {
  return (
    <span
      className={`inline-flex shrink-0 items-center rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-[0.1em] ${statusClass(status)}`}
    >
      {statusLabel(status)}
    </span>
  );
}

function Metric({
  label,
  value,
  detail,
}: {
  label: string;
  value: string;
  detail?: string;
}) {
  return (
    <div className="min-w-0 rounded-lg bg-slate-50 px-3 py-2.5">
      <p className="text-[8px] font-bold uppercase tracking-[0.12em] text-slate-400">
        {label}
      </p>
      <p className="mt-1 break-words text-lg font-semibold leading-none tabular-nums text-slate-950">
        {value}
      </p>
      {detail ? (
        <p className="mt-1 text-[9px] leading-4 text-slate-500">{detail}</p>
      ) : null}
    </div>
  );
}

function SectionHeading({
  eyebrow,
  title,
  detail,
  action,
}: {
  eyebrow: string;
  title: string;
  detail: string;
  action?: ReactNode;
}) {
  return (
    <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <p className="mb-1 text-[9px] font-bold uppercase tracking-[0.17em] text-slate-400">
          {eyebrow}
        </p>
        <h2 className="text-base font-semibold tracking-tight text-slate-950">
          {title}
        </h2>
        <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-500">{detail}</p>
      </div>
      {action}
    </div>
  );
}

function combineStatus(
  first: ReadStatus | undefined,
  second: ReadStatus | undefined,
): ReadStatus {
  const statuses = [first, second].filter(
    (value): value is ReadStatus => Boolean(value),
  );
  if (statuses.length === 0) return "unavailable";
  if (statuses.every((value) => value === "available")) return "available";
  if (statuses.some((value) => value === "available")) return "partial";
  if (statuses.some((value) => value === "not_authorized")) return "not_authorized";
  return "unavailable";
}

export default function EvidenceSourceCoverageClient({ workspaceId }: Props) {
  const [snapshot, setSnapshot] = useState<CoverageSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshedAt, setRefreshedAt] = useState<string | null>(null);
  const requestSequence = useRef(0);
  const hasLoaded = useRef(false);

  const loadCoverage = useCallback(async () => {
    const requestId = ++requestSequence.current;
    if (hasLoaded.current) {
      setRefreshing(true);
    } else {
      setLoading(true);
    }

    const [
      acquisitionSources,
      providerConnections,
      reportingConnections,
      reportingCapabilities,
      iecProfiles,
      registrySummary,
    ] = await Promise.all([
      readSource(() => getEvidenceAcquisitionSources(workspaceId)),
      readSource(async () => {
        const rows = await getProviderConnections(workspaceId);
        if (rows.some((row) => row.workspace_id !== workspaceId)) {
          throw new Error("Provider Connections returned a workspace-scope mismatch.");
        }
        return rows;
      }),
      readSource(async () => {
        const result = await getProviderReportingConnections(workspaceId);
        assertWorkspaceId(workspaceId, result.workspace_id, "Provider Reporting");
        if (result.connections.some((row) => row.workspace_id !== workspaceId)) {
          throw new Error("Provider Reporting returned a workspace-scope mismatch.");
        }
        return result;
      }),
      readSource(async () => {
        const result = await getProviderReportingCapabilities(workspaceId);
        assertWorkspaceId(workspaceId, result.workspace_id, "Provider Reporting catalogue");
        return result;
      }),
      readSource(async () => {
        const result = await institutionalEvidenceConnectivityApi.listProfiles(workspaceId);
        assertWorkspaceId(workspaceId, result.workspace_id, "Institutional Evidence Connectivity");
        if (result.profiles.some((profile) => profile.workspace_id !== workspaceId)) {
          throw new Error("Institutional Evidence Connectivity returned a workspace-scope mismatch.");
        }
        return result;
      }),
      readSource(async () => {
        const result = await api.getV2EvidenceRegistrySummary(workspaceId);
        assertWorkspaceId(workspaceId, result.workspace_id, "Evidence Registry");
        return result;
      }),
    ]);

    if (requestId !== requestSequence.current) return;

    setSnapshot({
      acquisitionSources,
      providerConnections,
      reportingConnections,
      reportingCapabilities,
      iecProfiles,
      registrySummary,
    });
    setRefreshedAt(new Date().toISOString());
    hasLoaded.current = true;
    setLoading(false);
    setRefreshing(false);
  }, [workspaceId]);

  useEffect(() => {
    let active = true;
    queueMicrotask(() => {
      if (!active) return;
      hasLoaded.current = false;
      setSnapshot(null);
      setLoading(true);
      setRefreshedAt(null);
      void loadCoverage();
    });
    return () => {
      active = false;
      requestSequence.current += 1;
    };
  }, [loadCoverage]);

  const engineCards = useMemo(() => {
    const sourceRows = snapshot?.acquisitionSources.data ?? [];
    const connectionRows = snapshot?.providerConnections.data ?? [];

    return ENGINE_DEFINITIONS.map((engine) => {
      const adapters = sourceRows.filter(
        (source) => normalizeEngine(source.engine) === engine.id,
      );
      const connections = connectionRows.filter(
        (connection) => normalizeEngine(connection.engine) === engine.id,
      );
      const status = combineStatus(
        snapshot?.acquisitionSources.status,
        snapshot?.providerConnections.status,
      );

      return {
        ...engine,
        status,
        adapterRows: adapters,
        connectionRows: connections,
        adapterCount:
          snapshot?.acquisitionSources.status === "available"
            ? formatCount(adapters.length)
            : "Not reported",
        configured: snapshot?.providerConnections.status === "available"
          ? formatCount(connections.length)
          : "Not reported",
        connected: snapshot?.providerConnections.status === "available"
          ? formatCount(connections.filter((item) => item.connected).length)
          : "Not reported",
        healthy: snapshot?.providerConnections.status === "available"
          ? formatCount(connections.filter((item) => item.health.trim().toLowerCase() === "healthy").length)
          : "Not reported",
        verified: snapshot?.providerConnections.status === "available"
          ? formatCount(connections.filter((item) => item.verified).length)
          : "Not reported",
      };
    });
  }, [snapshot]);

  const reporting = snapshot?.reportingConnections.data?.connections ?? [];
  const reportingProviders = snapshot?.reportingCapabilities.data?.providers ?? [];
  const reportingStatus: ReadStatus = combineStatus(
    snapshot?.reportingConnections.status,
    snapshot?.reportingCapabilities.status,
  );
  const reportingHealthy = reporting.filter(
    (item) => item.health.trim().toLowerCase() === "healthy",
  ).length;
  const reportingWithSuccessfulSync = reporting.filter(
    (item) => Boolean(item.last_successful_sync),
  ).length;
  const latestReportingSync = reporting
    .map((item) => item.last_successful_sync)
    .filter((value): value is string => Boolean(value))
    .sort((left, right) => new Date(right).getTime() - new Date(left).getTime())[0];

  const providerConnections = snapshot?.providerConnections.data ?? [];
  const coreConnectionsAvailable = snapshot?.providerConnections.status === "available";
  const reportingConnectionsAvailable = snapshot?.reportingConnections.status === "available";
  const totalConfiguredConnections =
    coreConnectionsAvailable && reportingConnectionsAvailable
      ? providerConnections.filter((item) => normalizeEngine(item.engine) !== null).length + reporting.length
      : null;

  const registry = snapshot?.registrySummary.data ?? null;
  const acquisitionSources = snapshot?.acquisitionSources.data ?? [];
  const iecProfiles = snapshot?.iecProfiles.data?.profiles ?? [];

  const registryStatus = snapshot?.registrySummary.status ?? "unavailable";
  const iecStatus = snapshot?.iecProfiles.status ?? "unavailable";

  return (
    <>
      <Navbar />
      <main className="min-h-screen bg-slate-50">
        <div className="mx-auto w-full max-w-[1680px] px-4 py-6 sm:px-6 lg:px-8">
          <header className="overflow-hidden rounded-2xl bg-slate-950 text-white shadow-[0_16px_40px_rgba(15,23,42,0.12)]">
            <div className="grid gap-6 px-5 py-6 sm:px-7 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end lg:px-9 lg:py-8">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded border border-white/20 bg-white/10 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.18em] text-slate-200">
                    Trading Truth Layer
                  </span>
                  <span className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">
                    Evidence governance
                  </span>
                </div>
                <h1 className="mt-5 text-2xl font-semibold tracking-tight sm:text-3xl lg:text-[34px]">
                  Evidence &amp; Source Coverage
                </h1>
                <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">
                  Workspace-scoped oversight across the four acquisition engines and Institutional Evidence Connectivity. Detailed evidence records remain in the Evidence Registry.
                </p>
                <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-2 text-[10px] font-medium uppercase tracking-[0.13em] text-slate-400">
                  <span>Workspace / {workspaceId}</span>
                  <span>Read-only oversight</span>
                  <span>Retrieved / {formatDate(refreshedAt)}</span>
                </div>
              </div>
              <div className="flex items-center gap-3 lg:pb-1">
                <div className="rounded-lg border border-white/15 bg-white/[0.04] px-3 py-2.5">
                  <p className="text-[8px] font-bold uppercase tracking-[0.13em] text-slate-400">
                    Access mode
                  </p>
                  <p className="mt-1 text-xs font-semibold text-white">Read only</p>
                </div>
                <button
                  type="button"
                  onClick={() => void loadCoverage()}
                  disabled={loading || refreshing}
                  aria-busy={loading || refreshing}
                  className="rounded-lg bg-blue-600 px-4 py-3 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-950 disabled:cursor-wait disabled:opacity-60"
                >
                  {refreshing ? "Refreshing…" : loading ? "Loading…" : "Refresh coverage"}
                </button>
              </div>
            </div>

            <div className="grid grid-cols-2 border-t border-white/10 bg-white/[0.03] sm:grid-cols-4">
              <div className="border-r border-white/10 px-5 py-3 sm:px-7">
                <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">
                  Registered records
                </p>
                <p className="mt-1 text-lg font-semibold tabular-nums text-white">
                  {formatCount(registry?.total_records)}
                </p>
              </div>
              <div className="border-r border-white/10 px-5 py-3 sm:px-7">
                <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">
                  Visible runtime provider definitions
                </p>
                <p className="mt-1 text-lg font-semibold tabular-nums text-white">
                  {snapshot?.acquisitionSources.status === "available"
                    ? formatCount(acquisitionSources.length)
                    : "Not reported"}
                </p>
              </div>
              <div className="border-r border-white/10 px-5 py-3 sm:px-7">
                <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">
                  Configured engine connections
                </p>
                <p className="mt-1 text-lg font-semibold tabular-nums text-white">
                  {totalConfiguredConnections === null
                    ? "Not reported"
                    : formatCount(totalConfiguredConnections)}
                </p>
              </div>
              <div className="px-5 py-3 sm:px-7">
                <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">
                  IEC profiles
                </p>
                <p className="mt-1 text-lg font-semibold tabular-nums text-white">
                  {snapshot?.iecProfiles.status === "available"
                    ? formatCount(iecProfiles.length)
                    : "Not reported"}
                </p>
              </div>
            </div>
          </header>

          <nav
            aria-label="Evidence coverage navigation"
            className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-[10px]"
          >
            <Link
              href={`/workspace/${workspaceId}/dashboard`}
              className="font-semibold text-blue-700 hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
            >
              Institutional Overview
            </Link>
            <span className="text-slate-300" aria-hidden="true">/</span>
            <span className="font-semibold text-slate-700">Evidence &amp; Source Coverage</span>
            <span className="ml-auto text-slate-400">
              Acquired ≠ Registered ≠ Claim-sufficient
            </span>
          </nav>

          {loading && !snapshot ? (
            <section className="mt-5 rounded-xl border border-slate-200 bg-white p-6" aria-live="polite">
              <p className="text-sm font-semibold text-slate-900">
                Retrieving workspace source coverage
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Reading the four acquisition engines, IEC profile coverage and registry aggregates.
              </p>
              <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                {[0, 1, 2, 3].map((item) => (
                  <div key={item} className="h-28 animate-pulse rounded-lg bg-slate-100" />
                ))}
              </div>
            </section>
          ) : null}

          {snapshot ? (
            <>
              <section className="mt-5">
                <SectionHeading
                  eyebrow="Acquisition coverage"
                  title="Four acquisition engines"
                  detail="Each engine is shown separately. Provider-definition counts represent entries returned by the Evidence Acquisition application-runtime catalogue and may be filtered by workspace access or entitlements; they are not validated-adapter counts. Connection counts come from workspace-scoped Provider Connections records."
                  action={
                    <Link
                      href={`/workspace/${workspaceId}/provider-connections`}
                      className="rounded-sm text-[10px] font-semibold text-blue-700 hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
                    >
                      Open Provider Connections →
                    </Link>
                  }
                />

                <div className="grid items-start gap-3 sm:grid-cols-2 xl:grid-cols-4">
                  {engineCards.map((engine) => (
                    <article
                      key={engine.id}
                      className="min-w-0 self-start rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <h3 className="text-sm font-semibold text-slate-950">
                            {engine.title}
                          </h3>
                          <p className="mt-1 text-[10px] leading-4 text-slate-500">
                            {engine.description}
                          </p>
                        </div>
                        <StatusPill status={engine.status} />
                      </div>
                      <div className="mt-4 grid grid-cols-2 gap-2">
                        <Metric label="Visible provider definitions" value={engine.adapterCount} />
                        <Metric label="Configured connections" value={engine.configured} />
                        <Metric label="Connected" value={engine.connected} />
                        <Metric label="Healthy" value={engine.healthy} />
                        <Metric label="Verified" value={engine.verified} />
                      </div>
                      <div className="mt-3 space-y-2">
                        <details className="rounded-lg border border-slate-200 bg-white">
                          <summary className="cursor-pointer list-none px-3 py-2.5 text-[10px] font-semibold text-slate-700 marker:hidden focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">
                            <span className="flex items-center justify-between gap-2">
                              <span>Configured connections</span>
                              <span className="text-slate-400">{engine.configured}</span>
                            </span>
                          </summary>
                          <div className="border-t border-slate-100 px-3 py-2">
                            {snapshot.providerConnections.status !== "available" ? (
                              <p className="text-[9px] leading-4 text-slate-500">
                                Connection details are {statusLabel(snapshot.providerConnections.status).toLowerCase()} for this workspace.
                              </p>
                            ) : engine.connectionRows.length === 0 ? (
                              <p className="text-[9px] leading-4 text-slate-500">
                                No configured connections were returned for this engine in this workspace.
                              </p>
                            ) : (
                              <ul className="divide-y divide-slate-100">
                                {engine.connectionRows.map((connection) => (
                                  <li key={connection.id} className="py-2 first:pt-0 last:pb-0">
                                    <div className="flex flex-wrap items-start justify-between gap-2">
                                      <div className="min-w-0">
                                        <p className="break-words text-[10px] font-semibold text-slate-900">
                                          {connection.connection_name || "Unnamed connection"}
                                        </p>
                                        <p className="mt-0.5 break-words text-[9px] text-slate-500">
                                          {connection.provider || "Provider not reported"} · {valueLabel(connection.environment)}
                                        </p>
                                      </div>
                                      <span className="rounded border border-slate-200 bg-slate-50 px-2 py-1 text-[8px] font-semibold uppercase tracking-wide text-slate-600">
                                        {valueLabel(connection.status)}
                                      </span>
                                    </div>
                                    <p className="mt-1 text-[9px] leading-4 text-slate-500">
                                      Connection: {connection.connected ? "Connected" : "Not connected"} · Health: {valueLabel(connection.health)} · Verified: {booleanLabel(connection.verified)}
                                    </p>
                                  </li>
                                ))}
                              </ul>
                            )}
                          </div>
                        </details>
                        <details className="rounded-lg border border-slate-200 bg-white">
                          <summary className="cursor-pointer list-none px-3 py-2.5 text-[10px] font-semibold text-slate-700 marker:hidden focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">
                            <span className="flex items-center justify-between gap-2">
                              <span>Visible runtime provider definitions</span>
                              <span className="text-slate-400">{engine.adapterCount}</span>
                            </span>
                          </summary>
                          <div className="border-t border-slate-100 px-3 py-2">
                            {snapshot.acquisitionSources.status !== "available" ? (
                              <p className="text-[9px] leading-4 text-slate-500">
                                Runtime provider catalogue is {statusLabel(snapshot.acquisitionSources.status).toLowerCase()} for this workspace.
                              </p>
                            ) : engine.adapterRows.length === 0 ? (
                              <p className="text-[9px] leading-4 text-slate-500">
                                No provider definitions were returned for this engine by the Evidence Acquisition runtime catalogue under this workspace's current access rules. This does not establish that the engine has no other adapter implementations or validated adapters.
                              </p>
                            ) : (
                              <ul className="divide-y divide-slate-100">
                                {engine.adapterRows.map((adapter) => (
                                  <li key={`${adapter.engine}:${adapter.name}`} className="py-2 first:pt-0 last:pb-0">
                                    <p className="break-words text-[10px] font-semibold text-slate-900">{adapter.name}</p>
                                    <p className="mt-0.5 text-[9px] text-slate-500">{valueLabel(adapter.provider_type)}</p>
                                    <p className="mt-1 text-[9px] leading-4 text-slate-500">
                                      Provider capability certified: {booleanLabel(adapter.certified)} · Active connection: {booleanLabel(adapter.active)} · Connected: {booleanLabel(adapter.connected)} · Reported state: {valueLabel(adapter.state)}
                                    </p>
                                  </li>
                                ))}
                              </ul>
                            )}
                          </div>
                        </details>
                      </div>
                    </article>
                  ))}

                  <article className="min-w-0 self-start rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <h3 className="text-sm font-semibold text-slate-950">
                          Provider Reporting Engine
                        </h3>
                        <p className="mt-1 text-[10px] leading-4 text-slate-500">
                          Provider-generated statements, reports and source artifacts.
                        </p>
                      </div>
                      <StatusPill status={reportingStatus} />
                    </div>
                    <div className="mt-4 grid grid-cols-2 gap-2">
                      <Metric
                        label="Reporting connections"
                        value={snapshot.reportingConnections.status === "available"
                          ? formatCount(reporting.length)
                          : "Not reported"}
                      />
                      <Metric
                        label="Healthy connections"
                        value={snapshot.reportingConnections.status === "available"
                          ? formatCount(reportingHealthy)
                          : "Not reported"}
                      />
                      <Metric
                        label="Successful sync reported"
                        value={snapshot.reportingConnections.status === "available"
                          ? formatCount(reportingWithSuccessfulSync)
                          : "Not reported"}
                      />
                      <Metric
                        label="Latest successful sync"
                        value={formatDate(latestReportingSync)}
                      />
                    </div>
                    <div className="mt-3 space-y-2">
                      <details className="rounded-lg border border-slate-200 bg-white">
                        <summary className="cursor-pointer list-none px-3 py-2.5 text-[10px] font-semibold text-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">
                          <span className="flex items-center justify-between gap-2">
                            <span>Reporting connections</span>
                            <span className="text-slate-400">{snapshot.reportingConnections.status === "available" ? formatCount(reporting.length) : "Not reported"}</span>
                          </span>
                        </summary>
                        <div className="border-t border-slate-100 px-3 py-2">
                          {snapshot.reportingConnections.status !== "available" ? (
                            <p className="text-[9px] leading-4 text-slate-500">Reporting connection details are {statusLabel(snapshot.reportingConnections.status).toLowerCase()} for this workspace.</p>
                          ) : reporting.length === 0 ? (
                            <p className="text-[9px] leading-4 text-slate-500">No reporting connections were returned for this workspace.</p>
                          ) : (
                            <ul className="divide-y divide-slate-100">
                              {reporting.map((connection) => (
                                <li key={connection.connection_id} className="py-2 first:pt-0 last:pb-0">
                                  <p className="break-words text-[10px] font-semibold text-slate-900">{valueLabel(connection.provider_id)}</p>
                                  <p className="mt-0.5 break-words text-[9px] text-slate-500">Account: {connection.provider_account_id || "Not reported"} · Method: {valueLabel(connection.acquisition_method)}</p>
                                  <p className="mt-1 text-[9px] leading-4 text-slate-500">Status: {valueLabel(connection.status)} · Health: {valueLabel(connection.health)} · Last successful sync: {formatDate(connection.last_successful_sync)}</p>
                                  {connection.last_sync ? (
                                    <p className="mt-0.5 text-[9px] text-slate-500">Last report: {connection.last_sync.report_id || "Not reported"} · Evidence count: {formatCount(connection.last_sync.evidence_count)}</p>
                                  ) : null}
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                      </details>
                      <details className="rounded-lg border border-slate-200 bg-white">
                        <summary className="cursor-pointer list-none px-3 py-2.5 text-[10px] font-semibold text-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">
                          <span className="flex items-center justify-between gap-2">
                            <span>Available reporting providers</span>
                            <span className="text-slate-400">{snapshot.reportingCapabilities.status === "available" ? formatCount(reportingProviders.length) : "Not reported"}</span>
                          </span>
                        </summary>
                        <div className="border-t border-slate-100 px-3 py-2">
                          {snapshot.reportingCapabilities.status !== "available" ? (
                            <p className="text-[9px] leading-4 text-slate-500">Reporting provider catalogue is {statusLabel(snapshot.reportingCapabilities.status).toLowerCase()} for this workspace.</p>
                          ) : reportingProviders.length === 0 ? (
                            <p className="text-[9px] leading-4 text-slate-500">No provider entries were returned by the reporting catalogue.</p>
                          ) : (
                            <ul className="divide-y divide-slate-100">
                              {reportingProviders.map((provider) => (
                                <li key={provider.provider_id} className="py-2 first:pt-0 last:pb-0">
                                  <p className="break-words text-[10px] font-semibold text-slate-900">{provider.provider_name}</p>
                                  <p className="mt-0.5 text-[9px] text-slate-500">{valueLabel(provider.platform_kind)} · {formatCount(provider.reports.length)} report definitions</p>
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                      </details>
                    </div>
                    <div className="mt-3 flex items-center justify-between gap-2 border-t border-slate-100 pt-3">
                      <span className="text-[9px] text-slate-400">
                        Retrieved / {formatDate(snapshot.reportingConnections.retrievedAt)}
                      </span>
                      <Link
                        href={`/workspace/${workspaceId}/provider-connections/reporting`}
                        className="text-[10px] font-semibold text-blue-700 hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
                      >
                        Open Reporting →
                      </Link>
                    </div>
                    {snapshot.reportingConnections.error ? (
                      <p className="mt-2 break-words text-[9px] leading-4 text-amber-800">
                        {snapshot.reportingConnections.error}
                      </p>
                    ) : null}
                  </article>
                </div>

                {snapshot.acquisitionSources.error ? (
                  <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[10px] leading-4 text-amber-900">
                    Evidence Acquisition source catalogue: {snapshot.acquisitionSources.error}
                  </p>
                ) : null}
                {snapshot.providerConnections.error ? (
                  <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[10px] leading-4 text-amber-900">
                    Provider Connections: {snapshot.providerConnections.error}
                  </p>
                ) : null}
              </section>

              <section className="mt-6">
                <SectionHeading
                  eyebrow="Institution-owned connectivity"
                  title="Institutional Evidence Connectivity"
                  detail="IEC governs institution-owned source profiles, source relationships and authorization context. It is shown separately from the four acquisition engines and does not create a duplicate provider-connection registry."
                  action={
                    <Link
                      href={`/workspace/${workspaceId}/institutional-evidence-connectivity`}
                      className="rounded-sm text-[10px] font-semibold text-blue-700 hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
                    >
                      Open IEC →
                    </Link>
                  }
                />
                <article className="rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <h3 className="text-sm font-semibold text-slate-950">
                        Institutional source profiles
                      </h3>
                      <p className="mt-1 max-w-3xl text-[10px] leading-4 text-slate-500">
                        Workspace-owned institutional profiles. Source-node topology, grants and relationship detail remain in IEC.
                      </p>
                    </div>
                    <StatusPill status={iecStatus} />
                  </div>
                  <div className="mt-4 grid gap-2 sm:grid-cols-3">
                    <Metric
                      label="Institutional profiles"
                      value={snapshot.iecProfiles.status === "available"
                        ? formatCount(iecProfiles.length)
                        : "Not reported"}
                    />
                    <Metric
                      label="Source-node topology"
                      value="Managed in IEC"
                    />
                    <Metric
                      label="Authorization grants"
                      value="Managed in IEC"
                    />
                  </div>
                  <details className="mt-3 rounded-lg border border-slate-200 bg-white">
                    <summary className="cursor-pointer list-none px-3 py-2.5 text-[10px] font-semibold text-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">
                      <span className="flex items-center justify-between gap-2">
                        <span>Institutional source profiles</span>
                        <span className="text-slate-400">{snapshot.iecProfiles.status === "available" ? formatCount(iecProfiles.length) : "Not reported"}</span>
                      </span>
                    </summary>
                    <div className="border-t border-slate-100 px-3 py-2">
                      {snapshot.iecProfiles.status !== "available" ? (
                        <p className="text-[9px] leading-4 text-slate-500">IEC profile details are {statusLabel(snapshot.iecProfiles.status).toLowerCase()} for this workspace.</p>
                      ) : iecProfiles.length === 0 ? (
                        <p className="text-[9px] leading-4 text-slate-500">No institutional profiles were returned for this workspace.</p>
                      ) : (
                        <ul className="divide-y divide-slate-100">
                          {iecProfiles.map((profile) => (
                            <li key={profile.institutional_profile_id} className="py-2 first:pt-0 last:pb-0">
                              <div className="flex flex-wrap items-start justify-between gap-2">
                                <div className="min-w-0">
                                  <p className="break-words text-[10px] font-semibold text-slate-900">{profile.legal_name}</p>
                                  <p className="mt-0.5 break-words text-[9px] text-slate-500">{valueLabel(profile.institution_type)} · {profile.jurisdiction || "Jurisdiction not reported"}</p>
                                </div>
                                <Link
                                  href={`/workspace/${workspaceId}/institutional-evidence-connectivity/${encodeURIComponent(profile.institutional_profile_id)}`}
                                  className="shrink-0 text-[9px] font-semibold text-blue-700 hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
                                >
                                  Open profile →
                                </Link>
                              </div>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </details>
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                    <span className="text-[9px] text-slate-400">
                      Retrieved / {formatDate(snapshot.iecProfiles.retrievedAt)}
                    </span>
                    <Link
                      href={`/workspace/${workspaceId}/institutional-evidence-connectivity`}
                      className="text-[10px] font-semibold text-blue-700 hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
                    >
                      Review institutional sources →
                    </Link>
                  </div>
                  {snapshot.iecProfiles.error ? (
                    <p className="mt-2 break-words text-[9px] leading-4 text-amber-800">
                      {snapshot.iecProfiles.error}
                    </p>
                  ) : null}
                </article>
              </section>

              <section className="mt-6">
                <SectionHeading
                  eyebrow="Canonical registration"
                  title="Evidence Registry coverage"
                  detail="This dashboard reports only workspace-level registry aggregates. Individual evidence records, evidence packages, search, full payloads and lineage are owned by the Evidence Registry domain."
                  action={
                    <Link
                      href={`/workspace/${workspaceId}/evidence-explorer`}
                      className="rounded-sm text-[10px] font-semibold text-blue-700 hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
                    >
                      Open Evidence Registry →
                    </Link>
                  }
                />
                <article className="rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <h3 className="text-sm font-semibold text-slate-950">
                        Canonical registration summary
                      </h3>
                      <p className="mt-1 text-[10px] leading-4 text-slate-500">
                        Counts are read from the canonical workspace registry summary; no record list is loaded here.
                      </p>
                    </div>
                    <StatusPill status={registryStatus} />
                  </div>
                  <div className="mt-4 grid gap-2 sm:grid-cols-3">
                    <Metric
                      label="Registered evidence records"
                      value={formatCount(registry?.total_records)}
                    />
                    <Metric
                      label="Provider labels"
                      value={formatCount(registry ? Object.keys(registry.provider_counts).length : null)}
                    />
                    <Metric
                      label="Evidence categories"
                      value={formatCount(registry ? Object.keys(registry.evidence_type_counts).length : null)}
                    />
                  </div>
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                    <span className="text-[9px] text-slate-400">
                      Retrieved / {formatDate(snapshot.registrySummary.retrievedAt)}
                    </span>
                    <Link
                      href={`/workspace/${workspaceId}/evidence-explorer`}
                      className="text-[10px] font-semibold text-blue-700 hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
                    >
                      Explore registered evidence →
                    </Link>
                  </div>
                  {snapshot.registrySummary.error ? (
                    <p className="mt-2 break-words text-[9px] leading-4 text-amber-800">
                      {snapshot.registrySummary.error}
                    </p>
                  ) : null}
                </article>
              </section>

              <section className="mt-4 rounded-xl border border-slate-200 bg-white p-4">
                <h3 className="text-sm font-semibold text-slate-900">
                  Coverage interpretation boundaries
                </h3>
                <div className="mt-3 grid gap-2 sm:grid-cols-3">
                  <div className="rounded-lg bg-slate-50 p-3">
                    <p className="text-[9px] font-bold uppercase tracking-[0.1em] text-slate-500">
                      Acquired
                    </p>
                    <p className="mt-1 text-[10px] leading-4 text-slate-700">
                      Source and connection capability reported by the owning acquisition engine.
                    </p>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-3">
                    <p className="text-[9px] font-bold uppercase tracking-[0.1em] text-slate-500">
                      Registered
                    </p>
                    <p className="mt-1 text-[10px] leading-4 text-slate-700">
                      Canonical evidence records persisted in the Evidence Registry.
                    </p>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-3">
                    <p className="text-[9px] font-bold uppercase tracking-[0.1em] text-slate-500">
                      Claim-sufficient
                    </p>
                    <p className="mt-1 text-[10px] leading-4 text-slate-700">
                      Not determined here; owned by Claim Operations and TVS.
                    </p>
                  </div>
                </div>
                <Link
                  href={`/workspace/${workspaceId}/dashboard/claims-verification-oversight`}
                  className="mt-3 inline-flex rounded-sm text-[10px] font-semibold text-blue-700 hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
                >
                  Open Claims &amp; Verification Oversight →
                </Link>
              </section>

              <footer className="mt-6 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 py-4 text-[9px] text-slate-400">
                <span>Workspace / {workspaceId} · Read-only source coverage</span>
                <span>Retrieved / {formatDate(refreshedAt)} · Source domains remain authoritative</span>
              </footer>
            </>
          ) : null}
        </div>
      </main>
    </>
  );
}
