"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";

import Navbar from "../../../../components/Navbar";
import WorkspacePageStateBanner from "../../../../components/WorkspacePageStateBanner";
import WorkspaceAccessNotice from "../../../../components/WorkspaceAccessNotice";
import {
    getUserFacingWorkspaceError,
    resolveWorkspaceAccessError,
    type WorkspaceAccessError,
} from "../../../../lib/workspace-access-messaging";
import {
    getEvidenceAcquisitionOverview,
    type EvidenceAcquisitionOverview,
    type EvidenceAcquisitionConnectionAggregate,
    type EvidenceAcquisitionEngineSummary,
} from "../../../../lib/api";

function isNetworkOrServiceFailure(error: unknown): boolean {
    if (!error || typeof error !== "object") return false;

    const record = error as {
        name?: unknown;
        message?: unknown;
        status?: unknown;
        statusCode?: unknown;
        code?: unknown;
        payload?: unknown;
    };

    const statusValue = record.status ?? record.statusCode;
    const status = Number(statusValue);
    if (Number.isInteger(status) && status >= 500 && status <= 599) return true;

    const payload = record.payload && typeof record.payload === "object"
        ? record.payload as Record<string, unknown>
        : null;
    const code = String(payload?.code ?? record.code ?? "").trim().toLowerCase();
    if ([
        "service_unavailable",
        "upstream_service_error",
        "gateway_timeout",
        "bad_gateway",
        "internal_server_error",
    ].includes(code)) return true;

    const name = typeof record.name === "string" ? record.name : "";
    const message = typeof record.message === "string" ? record.message : "";
    return name === "TypeError" && /failed to fetch|network request failed|fetch failed|load failed/i.test(message);
}

function count(value: number | null | undefined): string {
    return typeof value === "number" && Number.isFinite(value)
        ? value.toLocaleString()
        : "Not reported";
}

function dateLabel(value: string | null | undefined): string {
    if (!value) return "Not recorded";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "Not recorded";
    return new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
    }).format(date);
}

function engineLabel(engine: string): string {
    const value = engine.trim().toLowerCase();
    if (value === "desktop_trading" || value === "desktop_trading_engine") return "Desktop Trading";
    if (value === "gateway" || value === "gateway_trading_engine") return "Gateway";
    if (value === "financial" || value === "financial_engine") return "Financial";
    return engine.replaceAll("_", " ");
}

function providerLabel(provider: string): string {
    const normalized = provider.trim().toLowerCase();
    if (normalized === "interactive_broker" || normalized === "interactive_brokers") {
        return "Interactive Brokers";
    }
    return provider;
}

function statusTone(status: "positive" | "warning" | "neutral" | "danger"): string {
    switch (status) {
        case "positive":
            return "border-emerald-200 bg-emerald-50 text-emerald-800";
        case "warning":
            return "border-amber-200 bg-amber-50 text-amber-800";
        case "danger":
            return "border-rose-200 bg-rose-50 text-rose-800";
        default:
            return "border-slate-200 bg-slate-50 text-slate-600";
    }
}

function StatusPill({
    children,
    tone = "neutral",
}: {
    children: React.ReactNode;
    tone?: "positive" | "warning" | "neutral" | "danger";
}) {
    return (
        <span className={`inline-flex items-center rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-[0.08em] ${statusTone(tone)}`}>
            {children}
        </span>
    );
}

function MetricCard({
    index,
    label,
    value,
    detail,
    accent = "slate",
}: {
    index: string;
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
        <article className={`flex h-full min-w-0 flex-col rounded-xl border border-slate-200 border-t-[3px] ${accentClass} bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]`}>
            <div className="flex items-center justify-between gap-2">
                <p className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-500">{label}</p>
                <span className="font-mono text-[9px] text-slate-300">{index}</span>
            </div>
            <p className="mt-2.5 text-[26px] font-semibold leading-none tracking-tight text-slate-950 tabular-nums">{value}</p>
            <p className="mt-auto pt-2 text-[10px] leading-4 text-slate-500">{detail}</p>
        </article>
    );
}

function SectionHeading({
    eyebrow,
    title,
    description,
    id,
}: {
    eyebrow: string;
    title: string;
    description: string;
    id?: string;
}) {
    return (
        <div id={id} className="scroll-mt-24">
            <p className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">{eyebrow}</p>
            <h2 className="mt-1 text-base font-semibold tracking-tight text-slate-950">{title}</h2>
            <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-500">{description}</p>
        </div>
    );
}

function EngineCard({
    name,
    description,
    engine,
}: {
    name: string;
    description: string;
    engine: EvidenceAcquisitionEngineSummary;
}) {
    const runtimeTone = engine.registered
        ? engine.healthy ? "positive" : "warning"
        : "neutral";
    const runtimeLabel = engine.registered
        ? engine.healthy ? "Runtime healthy" : "Runtime needs attention"
        : "Runtime not registered";

    return (
        <article className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
            <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                    <h3 className="text-sm font-semibold text-slate-950">{name}</h3>
                    <p className="mt-1 text-[10px] leading-4 text-slate-500">{description}</p>
                </div>
                <StatusPill tone={engine.entitled ? "positive" : "warning"}>
                    {engine.entitled ? "Included" : "Not included"}
                </StatusPill>
            </div>
            <div className="mt-4 flex flex-wrap items-center gap-2">
                <StatusPill tone={runtimeTone}>{runtimeLabel}</StatusPill>
                <StatusPill tone={engine.connected_connections > 0 ? "positive" : "neutral"}>
                    {count(engine.connected_connections)} connected
                </StatusPill>
            </div>
            <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3">
                <SmallMetric label="Configured" value={count(engine.configured_connections)} />
                <SmallMetric label="Verified" value={count(engine.verified_connections)} />
                <SmallMetric label="Healthy" value={count(engine.healthy_connections)} />
                <SmallMetric label="Synchronizing" value={count(engine.synchronizing_connections)} />
                <SmallMetric label="Failed connections" value={count(engine.failed_connections)} />
                <SmallMetric label="Evidence packages" value={count(engine.evidence_packages)} />
            </div>
            <p className="mt-3 text-[9px] leading-4 text-slate-400">
                Runtime registration is reported separately from persisted workspace connections.
            </p>
        </article>
    );
}

function SmallMetric({ label, value }: { label: string; value: string }) {
    return (
        <div className="rounded-lg bg-slate-50 px-2.5 py-2">
            <p className="text-[8px] font-bold uppercase tracking-[0.1em] text-slate-400">{label}</p>
            <p className="mt-1 text-sm font-semibold tabular-nums text-slate-900">{value}</p>
        </div>
    );
}

function SourceRow({ row }: { row: EvidenceAcquisitionConnectionAggregate }) {
    const connectionTone = row.connected_connections > 0 ? "positive" : "neutral";
    const registryStatus = row.registry_registered
        ? row.certified ? "Certified" : "Registered"
        : "Persisted only";
    const registryTone = row.certified ? "positive" : row.registry_registered ? "warning" : "neutral";

    return (
        <tr className="border-t border-slate-100 align-top">
            <td className="px-3 py-3">
                <p className="text-[10px] font-semibold capitalize text-slate-500">{engineLabel(row.engine)}</p>
            </td>
            <td className="px-3 py-3">
                <p className="text-xs font-semibold text-slate-950">{providerLabel(row.provider)}</p>
                <p className="mt-1 text-[9px] text-slate-400">{registryStatus}</p>
            </td>
            <td className="px-3 py-3 text-right text-xs tabular-nums text-slate-700">{count(row.configured_connections)}</td>
            <td className="px-3 py-3 text-right">
                <StatusPill tone={connectionTone}>{count(row.connected_connections)}</StatusPill>
            </td>
            <td className="px-3 py-3 text-right text-xs tabular-nums text-slate-700">{count(row.verified_connections)}</td>
            <td className="px-3 py-3 text-right text-xs tabular-nums text-slate-700">{count(row.healthy_connections)}</td>
            <td className="px-3 py-3 text-right text-xs tabular-nums text-slate-700">{count(row.evidence_packages)}</td>
            <td className="px-3 py-3 text-right text-xs tabular-nums text-slate-700">
                <span className="text-emerald-700">{count(row.successful_synchronizations)}</span>
                <span className="px-1 text-slate-300">/</span>
                <span className={row.failed_synchronizations > 0 ? "text-rose-700" : "text-slate-500"}>
                    {count(row.failed_synchronizations)}
                </span>
            </td>
            <td className="px-3 py-3">
                <StatusPill tone={registryTone}>{registryStatus}</StatusPill>
            </td>
        </tr>
    );
}

export default function EvidenceAcquisitionOverviewPage() {
    const params = useParams<{ workspaceId: string }>();
    const workspaceId = Number(params.workspaceId);

    const [overview, setOverview] = useState<EvidenceAcquisitionOverview | null>(null);
    const [loading, setLoading] = useState(true);
    const [accessFailure, setAccessFailure] = useState<WorkspaceAccessError | null>(null);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [serviceFailure, setServiceFailure] = useState(false);
    const [loadAttempt, setLoadAttempt] = useState(0);

    function retryLoad() {
        setAccessFailure(null);
        setLoadError(null);
        setServiceFailure(false);
        setLoadAttempt((current) => current + 1);
    }

    useEffect(() => {
        let active = true;

        async function load() {
            setLoading(true);
            setAccessFailure(null);
            setLoadError(null);
            setServiceFailure(false);
            try {
                const response = await getEvidenceAcquisitionOverview(workspaceId);
                if (active) setOverview(response);
            } catch (error) {
                if (!active) return;
                const access = resolveWorkspaceAccessError(error);
                const service = !access && isNetworkOrServiceFailure(error);
                setAccessFailure(access);
                setServiceFailure(service);
                setLoadError(
                    access || service
                        ? null
                        : getUserFacingWorkspaceError(
                            error,
                            "Evidence Acquisition could not be loaded. Please retry or contact your workspace administrator if the issue continues.",
                        ),
                );
            } finally {
                if (active) setLoading(false);
            }
        }

        if (Number.isSafeInteger(workspaceId) && workspaceId > 0) {
            void load();
        } else {
            setOverview(null);
            setLoading(false);
            setLoadError("A valid workspace could not be identified for this request.");
        }

        return () => {
            active = false;
        };
    }, [workspaceId, loadAttempt]);

    if (loading && !overview) {
        return (
            <div className="min-h-screen bg-slate-50">
                <Navbar workspaceId={workspaceId} />
                <main className="mx-auto max-w-[1440px] px-5 py-6 sm:px-7 lg:px-9">
                    <section className="rounded-xl border border-slate-200 bg-white p-5" role="status" aria-live="polite" aria-busy="true">
                        <div className="h-4 w-48 animate-pulse rounded bg-slate-100" />
                        <p className="mt-3 text-xs text-slate-500">Reading persisted workspace connections and canonical Evidence Registry aggregates...</p>
                        <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                            {[0, 1, 2, 3].map((item) => <div key={item} className="h-24 animate-pulse rounded-lg bg-slate-100" />)}
                        </div>
                    </section>
                </main>
            </div>
        );
    }

    if (!overview) {
        return (
            <div className="min-h-screen bg-slate-50">
                <Navbar workspaceId={workspaceId} />
                <main className="mx-auto max-w-[1440px] px-5 py-6 sm:px-7 lg:px-9">
                    {accessFailure ? (
                        <WorkspaceAccessNotice failure={accessFailure} />
                    ) : serviceFailure ? (
                        <WorkspacePageStateBanner state={{ state: "service_unavailable", onRetry: retryLoad }} />
                    ) : (
                        <section role="alert" className="rounded-xl border border-slate-200 bg-white p-5">
                            <h2 className="text-sm font-semibold text-slate-950">Evidence Acquisition could not be loaded</h2>
                            <p className="mt-2 text-xs leading-5 text-slate-600">{loadError ?? "The request could not be completed."}</p>
                            <button type="button" onClick={retryLoad} className="mt-4 rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50">
                                Retry overview
                            </button>
                        </section>
                    )}
                </main>
            </div>
        );
    }

    const { summary, runtime, providers, engines, evidence_registry: registry } = overview;
    const connections = overview.workspace_connections ?? [];
    return (
        <div className="min-h-screen bg-slate-50">
            <Navbar workspaceId={workspaceId} />

            <main className="mx-auto max-w-[1440px] px-5 pb-12 pt-6 sm:px-7 lg:px-9">
                <header className="overflow-hidden rounded-2xl bg-slate-950 text-white shadow-[0_16px_40px_rgba(15,23,42,0.12)]">
                    <div className="grid gap-5 px-5 py-5 sm:px-7 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end lg:px-9 lg:py-7">
                        <div>
                            <div className="flex flex-wrap items-center gap-2">
                                <span className="rounded border border-white/20 bg-white/10 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.18em] text-slate-200">Trading Truth Layer</span>
                                <span className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">Institutional evidence acquisition</span>
                            </div>
                            <h1 className="mt-4 text-2xl font-semibold tracking-tight sm:text-3xl lg:text-[34px]">Evidence Acquisition</h1>
                            <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">
                                Workspace-scoped acquisition coverage, provider connectivity, synchronization outcomes and canonical evidence registration.
                            </p>
                            <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-[9px] font-medium uppercase tracking-[0.13em] text-slate-400">
                                <span>Workspace / {workspaceId}</span>
                                <span>Read-only oversight</span>
                            </div>
                        </div>

                        <div className="flex flex-wrap items-center gap-3 lg:justify-end">
                            <div className="rounded-lg border border-white/15 bg-white/5 px-3 py-2">
                                <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Access mode</p>
                                <p className="mt-1 text-xs font-semibold text-slate-100">Read only</p>
                            </div>
                            <button
                                type="button"
                                onClick={retryLoad}
                                disabled={loading}
                                aria-busy={loading}
                                className="inline-flex min-h-10 items-center justify-center rounded-lg border border-blue-300/30 bg-blue-500 px-4 py-2 text-xs font-semibold text-white transition hover:bg-blue-400 disabled:cursor-not-allowed disabled:opacity-50"
                            >
                                {loading ? "Refreshing..." : "Refresh overview"}
                            </button>
                        </div>
                    </div>

                    <div className="grid grid-cols-2 border-t border-white/10 bg-white/[0.035] sm:grid-cols-4">
                        <HeroMetric label="Configured connections" value={summary.configured_connections} />
                        <HeroMetric label="Connected connections" value={summary.connected_connections} />
                        <HeroMetric label="Registered evidence records" value={registry.registered_records} />
                        <HeroMetric label="Evidence packages" value={summary.evidence_packages} />
                    </div>
                </header>

                {loadError || serviceFailure ? (
                    <section className="mt-4 rounded-xl border border-amber-200 bg-amber-50/80 p-4" role="status">
                        <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-amber-800">Refresh issue</p>
                        <p className="mt-1 text-xs leading-5 text-amber-900">
                            The last successful workspace projection remains visible. {loadError ?? "The latest refresh did not complete."}
                        </p>
                    </section>
                ) : null}

                <nav aria-label="Evidence Acquisition sections" className="mt-3 flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2.5">
                    <span className="mr-1 text-[9px] font-bold uppercase tracking-[0.14em] text-slate-400">Jump to</span>
                    {[
                        ["acquisition-coverage", "Coverage"],
                        ["acquisition-engines", "Engines"],
                        ["acquisition-sources", "Source register"],
                        ["acquisition-registry", "Evidence registry"],
                        ["acquisition-sync", "Synchronization"],
                        ["acquisition-runtime", "Runtime"],
                    ].map(([id, label]) => (
                        <a key={id} href={`#${id}`} className="rounded-md px-2 py-1 text-[10px] font-semibold text-slate-600 transition hover:bg-slate-100 hover:text-blue-800">
                            {label}
                        </a>
                    ))}
                    <span className="ml-auto flex flex-wrap gap-2">
                        <Link href={`/workspace/${workspaceId}/provider-connections`} className="text-[10px] font-semibold text-blue-700 hover:text-blue-900">Provider Connections →</Link>
                        <Link href={`/workspace/${workspaceId}/evidence-explorer`} className="text-[10px] font-semibold text-blue-700 hover:text-blue-900">Evidence Registry →</Link>
                    </span>
                </nav>

                <section id="acquisition-coverage" className="mt-6 scroll-mt-24">
                    <SectionHeading
                        eyebrow="Workspace at a glance"
                        title="Persisted acquisition coverage"
                        description="Counts are derived from saved workspace connections and the canonical V2 Evidence Registry. They are not inferred from the process-local adapter registry."
                    />
                    <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                        <MetricCard index="01" label="Healthy connections" value={count(summary.healthy_connections)} detail="Saved connections whose recorded health is healthy." accent="teal" />
                        <MetricCard index="02" label="Verified connections" value={count(summary.verified_connections)} detail="Saved connections with a successful recorded verification state." accent="blue" />
                        <MetricCard index="03" label="Configured provider types" value={count(summary.configured_provider_types)} detail="Distinct engine and provider combinations with saved connections." accent="violet" />
                        <MetricCard index="04" label="Connected source groups" value={count(summary.connected_sources)} detail="Provider groups with at least one recorded connected connection." />
                    </div>
                </section>

                <section id="acquisition-engines" className="mt-7 scroll-mt-24">
                    <SectionHeading
                        eyebrow="Core acquisition infrastructure"
                        title="Engine coverage and runtime state"
                        description="Persisted provider connections, workspace entitlement and live process readiness are separate signals."
                    />
                    <div className="mt-3 grid gap-3 xl:grid-cols-3">
                        <EngineCard name="Desktop Trading Engine" description="Customer-side trading terminals, authenticated desktop agents and paired bridges." engine={engines.desktop} />
                        <EngineCard name="Gateway Engine" description="Hosted broker APIs and institutional network protocols." engine={engines.gateway} />
                        <EngineCard name="Financial Engine" description="Reserved financial acquisition capability; no operational provider count is inferred." engine={engines.financial} />
                    </div>
                </section>

                <section id="acquisition-sources" className="mt-7 scroll-mt-24">
                    <SectionHeading
                        eyebrow="Workspace source register"
                        title="Configured provider coverage"
                        description="One row per engine/provider pair. Connection counts are persisted aggregates; certification and runtime registration remain separate."
                    />
                    <div className="mt-3 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3">
                            <div>
                                <h3 className="text-xs font-semibold text-slate-950">Persisted provider connections</h3>
                                <p className="mt-0.5 text-[10px] text-slate-500">{count(connections.length)} engine/provider groups in the authorized workspace projection.</p>
                            </div>
                            <StatusPill tone="positive">Workspace scoped</StatusPill>
                        </div>
                        <div className="overflow-x-auto">
                            <table className="min-w-[980px] w-full border-collapse">
                                <thead className="bg-slate-50">
                                    <tr className="text-left text-[8px] font-bold uppercase tracking-[0.12em] text-slate-500">
                                        <th className="px-3 py-2.5">Engine</th>
                                        <th className="px-3 py-2.5">Provider</th>
                                        <th className="px-3 py-2.5 text-right">Configured</th>
                                        <th className="px-3 py-2.5 text-right">Connected</th>
                                        <th className="px-3 py-2.5 text-right">Verified</th>
                                        <th className="px-3 py-2.5 text-right">Healthy</th>
                                        <th className="px-3 py-2.5 text-right">Packages</th>
                                        <th className="px-3 py-2.5 text-right">Sync success / fail</th>
                                        <th className="px-3 py-2.5">Registry</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {connections.length > 0 ? connections.map((row) => (
                                        <SourceRow key={`${row.engine}:${row.provider}`} row={row} />
                                    )) : (
                                        <tr>
                                            <td colSpan={9} className="px-4 py-8 text-center text-xs text-slate-500">
                                                No persisted provider connections are available in this workspace projection.
                                            </td>
                                        </tr>
                                    )}
                                </tbody>
                            </table>
                        </div>
                    </div>
                </section>

                <div className="mt-7 grid gap-3 xl:grid-cols-[1.05fr_0.95fr]">
                    <section id="acquisition-registry" className="scroll-mt-24 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                        <SectionHeading
                            eyebrow="Canonical V2 Evidence Registry"
                            title="Evidence registration and lifecycle"
                            description="Registry volume is distinct from verification or publication state."
                        />
                        <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
                            <SmallMetric label="Registered records" value={count(registry.registered_records)} />
                            <SmallMetric label="Sync batches" value={count(registry.synchronization_batches)} />
                            <SmallMetric label="Sync sessions" value={count(registry.synchronization_sessions)} />
                            <SmallMetric label="Latest registration" value={dateLabel(registry.latest_registered_at)} />
                        </div>
                        <div className="mt-4">
                            <p className="text-[8px] font-bold uppercase tracking-[0.12em] text-slate-400">Lifecycle distribution</p>
                            <div className="mt-2 grid grid-cols-3 gap-2">
                                <LifecycleMetric label="Registered" value={registry.lifecycle_counts.registered} tone="blue" />
                                <LifecycleMetric label="Verified" value={registry.lifecycle_counts.verified} tone="teal" />
                                <LifecycleMetric label="Published" value={registry.lifecycle_counts.published} tone="violet" />
                            </div>
                        </div>
                        <p className="mt-3 rounded-lg bg-slate-50 p-3 text-[10px] leading-4 text-slate-600">
                            Registry records remain in their recorded lifecycle state. A registered record is not represented as verified or published unless the canonical Registry reports that transition.
                        </p>
                    </section>

                    <section id="acquisition-sync" className="scroll-mt-24 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                        <SectionHeading
                            eyebrow="Provider connection statistics"
                            title="Synchronization outcomes"
                            description="Historical counters persisted on Provider Connection records. These are not counts from the separate legacy sync_jobs table."
                        />
                        <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
                            <SmallMetric label="Attempts" value={count(summary.synchronization_count)} />
                            <SmallMetric label="Successful" value={count(summary.successful_synchronizations)} />
                            <SmallMetric label="Failed" value={count(summary.failed_synchronizations)} />
                            <SmallMetric label="Active connections" value={count(summary.active_synchronizations)} />
                        </div>
                        <div className="mt-4 flex items-center justify-between rounded-lg border border-slate-100 px-3 py-2.5">
                            <span className="text-[10px] font-semibold text-slate-600">Evidence packages reported by connections</span>
                            <span className="text-sm font-semibold tabular-nums text-slate-950">{count(summary.evidence_packages)}</span>
                        </div>
                        <p className="mt-3 text-[10px] leading-4 text-slate-500">
                            Verification and synchronization remain separate operations. The overview is read-only and does not trigger either action.
                        </p>
                    </section>
                </div>

                <section id="acquisition-runtime" className="mt-7 scroll-mt-24">
                    <SectionHeading
                        eyebrow="Live process diagnostics"
                        title="Runtime and bridge readiness"
                        description="These indicators describe the current backend process. They do not replace persisted workspace connection or Registry counts."
                    />
                    <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                        <MetricCard index="R1" label="Runtime state" value={runtime.state || "Not reported"} detail="Current Evidence Acquisition process state." accent="blue" />
                        <MetricCard index="R2" label="Registered engines" value={count(runtime.registered_engines)} detail="Engine instances registered in the current process." />
                        <MetricCard index="R3" label="Running engines" value={count(runtime.running_engines)} detail="Engines currently reported as running by the process." accent="teal" />
                        <MetricCard index="R4" label="Process sync jobs" value={count(runtime.synchronization_jobs)} detail="Runtime process counter only; not historical connection sync attempts." accent="violet" />
                    </div>
                    <div className="mt-3 grid gap-3 sm:grid-cols-2">
                        <RuntimeCard label="Acquisition bridge" ready={overview.bridge.healthy} detail={overview.bridge.healthy ? "The registered acquisition bridge reports healthy." : "The current process does not report a healthy acquisition bridge."} />
                        <RuntimeCard label="Universal Evidence Adapter" ready={true} detail="Canonical evidence abstraction and normalization layer." />
                    </div>
                </section>

                <footer className="mt-6 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-4 text-[9px] text-slate-400">
                    <span>Read-only workspace projection · No verification or synchronization is triggered by this page.</span>
                    <span>Workspace / {workspaceId}</span>
                </footer>
            </main>
        </div>
    );
}

function HeroMetric({ label, value }: { label: string; value: number }) {
    return (
        <div className="border-r border-white/10 px-5 py-3 last:border-r-0 sm:px-7">
            <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">{label}</p>
            <p className="mt-1 text-lg font-semibold tabular-nums text-white">{count(value)}</p>
        </div>
    );
}

function LifecycleMetric({ label, value, tone }: { label: string; value: number; tone: "blue" | "teal" | "violet" }) {
    const classes = {
        blue: "border-t-blue-600",
        teal: "border-t-teal-600",
        violet: "border-t-violet-600",
    }[tone];
    return (
        <div className={`rounded-lg border border-slate-200 border-t-[3px] ${classes} bg-white px-3 py-3`}>
            <p className="text-[8px] font-bold uppercase tracking-[0.1em] text-slate-400">{label}</p>
            <p className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{count(value)}</p>
        </div>
    );
}

function RuntimeCard({ label, ready, detail }: { label: string; ready: boolean; detail: string }) {
    return (
        <article className="flex min-w-0 items-start justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4">
            <div>
                <h3 className="text-xs font-semibold text-slate-950">{label}</h3>
                <p className="mt-1 text-[10px] leading-4 text-slate-500">{detail}</p>
            </div>
            <StatusPill tone={ready ? "positive" : "warning"}>{ready ? "Ready" : "Attention"}</StatusPill>
        </article>
    );
}
