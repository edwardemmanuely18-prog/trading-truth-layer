"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";

import Navbar from "@/components/Navbar";
import {
    deleteProviderConnection,
    getEvidenceAcquisitionOverview,
    getProviderConnections,
    getProviderConnectionsOverview,
    synchronizeProviderConnection,
    verifyProviderConnection,
    type EvidenceAcquisitionOverview,
    type ProviderConnectionRecord,
    type ProviderConnectionsOverview,
} from "@/lib/api";

type EngineKey = "desktop" | "gateway" | "financial";
type Tone = "success" | "warning" | "danger" | "neutral" | "info";

const ENGINES: Array<{
    key: EngineKey;
    title: string;
    description: string;
    route: string;
}> = [
    {
        key: "desktop",
        title: "Desktop Trading Engine",
        description: "Desktop trading platforms, authenticated terminal sessions and bridge-based connectivity.",
        route: "desktop",
    },
    {
        key: "gateway",
        title: "Gateway Engine",
        description: "Broker APIs, exchange gateways and supported REST, FIX, WebSocket and session connections.",
        route: "gateway",
    },
    {
        key: "financial",
        title: "Financial Engine",
        description: "Supported banking, custody, settlement and institutional financial infrastructure.",
        route: "financial",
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

function dateLabel(value: string | null | undefined): string {
    if (!value) return "Not recorded";
    const date = new Date(value);
    return Number.isNaN(date.getTime())
        ? "Not recorded"
        : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
}

function toneFor(value: string | null | undefined): Tone {
    const normalized = String(value || "").trim().toLowerCase();
    if (["connected", "healthy", "verified", "active", "running", "ready", "success", "succeeded"].includes(normalized)) return "success";
    if (["synchronizing", "pending", "waiting_for_bridge", "warning", "degraded"].includes(normalized)) return "warning";
    if (["failed", "error", "unhealthy", "revoked"].includes(normalized)) return "danger";
    if (["registered", "available", "certified"].includes(normalized)) return "info";
    return "neutral";
}

function StatusPill({ label, tone = "neutral" }: { label: string; tone?: Tone }) {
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
    const styles = {
        slate: "border-t-slate-400",
        blue: "border-t-blue-600",
        teal: "border-t-teal-600",
        violet: "border-t-violet-600",
    };
    return (
        <article className={"flex min-w-0 flex-col rounded-xl border border-slate-200 border-t-[3px] bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] " + styles[accent]}>
            <p className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-500">{label}</p>
            <p className="mt-2.5 text-[26px] font-semibold leading-none tracking-tight text-slate-950 tabular-nums">{value}</p>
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

export default function ProviderConnectionsOverviewClient() {
    const params = useParams<{ workspaceId: string }>();
    const workspaceId = Number(params.workspaceId);
    const [overview, setOverview] = useState<ProviderConnectionsOverview | null>(null);
    const [acquisition, setAcquisition] = useState<EvidenceAcquisitionOverview | null>(null);
    const [connections, setConnections] = useState<ProviderConnectionRecord[]>([]);
    const [loading, setLoading] = useState(true);
    const [refreshing, setRefreshing] = useState(false);
    const [search, setSearch] = useState("");
    const [engineFilter, setEngineFilter] = useState<"all" | EngineKey>("all");
    const [pendingAction, setPendingAction] = useState<string | null>(null);
    const [feedback, setFeedback] = useState<{ tone: "success" | "error"; message: string } | null>(null);
    const [error, setError] = useState<string | null>(null);

    const load = useCallback(async (quiet = false) => {
        if (quiet) setRefreshing(true);
        else setLoading(true);
        setError(null);
        try {
            const [nextOverview, nextAcquisition, nextConnections] = await Promise.all([
                getProviderConnectionsOverview(workspaceId),
                getEvidenceAcquisitionOverview(workspaceId),
                getProviderConnections(workspaceId),
            ]);
            setOverview(nextOverview);
            setAcquisition(nextAcquisition);
            setConnections(nextConnections);
        } catch (caught) {
            setError(caught instanceof Error ? caught.message : "Provider Connections could not be loaded.");
        } finally {
            setLoading(false);
            setRefreshing(false);
        }
    }, [workspaceId]);

    useEffect(() => {
        if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
            setError("A valid workspace could not be identified.");
            setLoading(false);
            return;
        }
        void load();
    }, [workspaceId, load]);

    const filteredConnections = useMemo(() => {
        const needle = search.trim().toLowerCase();
        return connections.filter((connection) => {
            const matchesEngine = engineFilter === "all" || engineKey(connection.engine) === engineFilter;
            const searchable = [
                connection.connection_name,
                connection.provider,
                connection.engine,
                connection.environment,
                connection.status,
                connection.health,
            ].join(" ").toLowerCase();
            return matchesEngine && (!needle || searchable.includes(needle));
        });
    }, [connections, engineFilter, search]);

    const providerCount = acquisition?.provider_definitions?.length ?? overview?.summary.supported_providers ?? 0;
    const failedConnections = connections.filter((connection) => ["failed", "error"].includes(connection.status.toLowerCase())).length;
    const connectedConnections = connections.filter((connection) => connection.connected).length;
    const verifiedConnections = connections.filter((connection) => connection.verified).length;

    async function handleAction(connection: ProviderConnectionRecord, action: "verify" | "synchronize" | "delete") {
        const key = connection.id + ":" + action;
        if (action === "delete" && !window.confirm(
            "Delete \"" + connection.connection_name + "\"? This removes the workspace connection and requests its associated runtime cleanup.",
        )) return;

        setPendingAction(key);
        setFeedback(null);
        try {
            if (action !== "delete") {
                const connectionEngine = engineKey(connection.engine);
                if (!connectionEngine || acquisition?.engines[connectionEngine]?.entitled !== true) {
                    throw new Error("Operational actions are unavailable until this engine entitlement is confirmed.");
                }
            }
            if (action === "verify") {
                const result = await verifyProviderConnection(workspaceId, connection.id);
                setFeedback({
                    tone: result?.verified ? "success" : "error",
                    message: result?.verified
                        ? connection.connection_name + " passed provider verification."
                        : connection.connection_name + " was checked but is not verified. Review its verification details.",
                });
            } else if (action === "synchronize") {
                if (!connection.verified) throw new Error("Verify this connection before requesting synchronization.");
                await synchronizeProviderConnection(workspaceId, connection.id);
                setFeedback({ tone: "success", message: "Synchronization was requested for " + connection.connection_name + "." });
            } else {
                const result = await deleteProviderConnection(workspaceId, connection.id);
                setFeedback({
                    tone: "success",
                    message: result.cleanup_status === "complete"
                        ? connection.connection_name + " was deleted and cleanup completed."
                        : connection.connection_name + " was deleted. Runtime cleanup remains queued for retry.",
                });
            }
            await load(true);
        } catch (caught) {
            setFeedback({ tone: "error", message: caught instanceof Error ? caught.message : "The provider action could not be completed." });
        } finally {
            setPendingAction(null);
        }
    }

    if (loading && !overview) {
        return (
            <div className="min-h-screen bg-slate-50">
                <Navbar />
                <main className="mx-auto max-w-[1440px] px-5 py-6 sm:px-7 lg:px-9">
                    <section className="rounded-xl border border-slate-200 bg-white p-5" role="status" aria-busy="true">
                        <div className="h-4 w-56 animate-pulse rounded bg-slate-100" />
                        <p className="mt-3 text-xs text-slate-500">Loading persisted provider connections and engine status…</p>
                        <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{[0, 1, 2, 3].map((item) => <div key={item} className="h-24 animate-pulse rounded-lg bg-slate-100" />)}</div>
                    </section>
                </main>
            </div>
        );
    }

    return (
        <div className="min-h-screen bg-slate-50">
            <Navbar />
            <main className="mx-auto max-w-[1440px] px-5 pb-12 pt-6 sm:px-7 lg:px-9">
                <header className="overflow-hidden rounded-2xl bg-slate-950 text-white shadow-[0_16px_40px_rgba(15,23,42,0.12)]">
                    <div className="grid gap-5 px-5 py-5 sm:px-7 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end lg:px-9 lg:py-7">
                        <div>
                            <div className="flex flex-wrap items-center gap-2">
                                <span className="rounded border border-white/20 bg-white/10 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.18em] text-slate-200">Trading Truth Layer</span>
                                <span className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">Institutional provider registry</span>
                            </div>
                            <h1 className="mt-4 text-2xl font-semibold tracking-tight sm:text-3xl lg:text-[34px]">Provider Connections</h1>
                            <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">Workspace-scoped provider identities, authenticated connections, verification and synchronization operations.</p>
                            <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-[9px] font-medium uppercase tracking-[0.13em] text-slate-400">
                                <span>Workspace / {workspaceId}</span>
                                <span>Connection operations</span>
                            </div>
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                            <Link href={"/workspace/" + workspaceId + "/provider-connections/windows-agent"} className="inline-flex min-h-10 items-center justify-center rounded-lg border border-white/20 px-4 py-2 text-xs font-semibold text-slate-100 hover:bg-white/10">
                                Windows Agent
                            </Link>
                            <Link href={"/workspace/" + workspaceId + "/provider-connections/reporting"} className="inline-flex min-h-10 items-center justify-center rounded-lg border border-white/20 px-4 py-2 text-xs font-semibold text-slate-100 hover:bg-white/10">
                                Provider Reporting
                            </Link>
                            <button type="button" onClick={() => void load(true)} disabled={refreshing || pendingAction !== null} className="inline-flex min-h-10 items-center justify-center rounded-lg bg-blue-500 px-4 py-2 text-xs font-semibold text-white transition hover:bg-blue-400 disabled:cursor-not-allowed disabled:opacity-50">
                                {refreshing ? "Refreshing…" : "Refresh overview"}
                            </button>
                        </div>
                    </div>
                    <div className="grid grid-cols-2 border-t border-white/10 bg-white/[0.035] sm:grid-cols-4">
                        <HeroMetric label="Provider identities" value={providerCount} />
                        <HeroMetric label="Configured connections" value={connections.length} />
                        <HeroMetric label="Connected" value={connectedConnections} />
                        <HeroMetric label="Verified" value={verifiedConnections} />
                    </div>
                </header>

                {error ? (
                    <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-4" role="alert">
                        <p className="text-xs font-semibold text-rose-900">Provider registry could not be loaded</p>
                        <p className="mt-1 text-xs leading-5 text-rose-800">{error}</p>
                        <button type="button" onClick={() => void load()} className="mt-3 rounded-lg border border-rose-300 bg-white px-3 py-2 text-[10px] font-semibold text-rose-800">Retry loading</button>
                    </div>
                ) : null}
                {feedback ? (
                    <div className={"mt-4 rounded-xl border p-3 text-xs " + (feedback.tone === "success" ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-rose-200 bg-rose-50 text-rose-800")} role="status">{feedback.message}</div>
                ) : null}

                <section className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                    <MetricCard label="Healthy connections" value={count(overview?.summary.healthy_connections)} detail="Connections reporting healthy status." accent="teal" />
                    <MetricCard label="Verified connections" value={count(overview?.summary.verified_connections)} detail="Connections with a recorded verification result." accent="blue" />
                    <MetricCard label="Synchronizing" value={count(overview?.summary.synchronizing)} detail="Connections currently synchronizing." accent="violet" />
                    <MetricCard label="Evidence packages" value={count(overview?.summary.evidence_packages)} detail="Packages attributed to provider connections." />
                </section>

                <div className="mt-3 flex flex-wrap items-center justify-end gap-2 text-[10px] text-slate-500">
                    <span>Last successful synchronization</span>
                    <span className="font-semibold text-slate-700">{dateLabel(overview?.summary.last_successful_sync)}</span>
                </div>

                <section className="mt-7">
                    <div className="mb-3">
                        <p className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">Connection engines</p>
                        <h2 className="mt-1 text-base font-semibold tracking-tight text-slate-950">Engine workspaces</h2>
                    </div>
                    <div className="grid gap-3 lg:grid-cols-3">
                        {ENGINES.map((engine) => {
                            const summary = overview?.engines[engine.key];
                            const engineEntitlement = acquisition?.engines[engine.key];
                            const engineEntitled = engineEntitlement?.entitled === true;
                            const registeredProviders = (acquisition?.provider_definitions ?? []).filter((item) => engineKey(item.engine) === engine.key).length;
                            const engineConnections = connections.filter((item) => engineKey(item.engine) === engine.key);
                            return (
                                <article key={engine.key} className="flex min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                                    <div className="flex flex-wrap items-start justify-between gap-2">
                                        <div>
                                            <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Provider engine</p>
                                            <h3 className="mt-1 text-sm font-semibold text-slate-950">{engine.title}</h3>
                                        </div>
                                        <div className="flex flex-wrap items-center gap-1.5">
                                            <StatusPill label={summary?.running ? "Running" : "Runtime not confirmed"} tone={summary?.running ? "success" : "warning"} />
                                            <StatusPill
                                                label={engineEntitled ? "Entitled" : engineEntitlement ? "Not included in current plan" : "Entitlement status not confirmed"}
                                                tone={engineEntitled ? "success" : "warning"}
                                            />
                                        </div>
                                    </div>
                                    <p className="mt-2 min-h-8 text-[10px] leading-4 text-slate-500">{engine.description}</p>
                                    <div className="mt-4 grid grid-cols-2 gap-2">
                                        <MiniMetric label="Provider identities" value={count(registeredProviders || summary?.supported_providers)} />
                                        <MiniMetric label="Configured" value={count(engineConnections.length)} />
                                        <MiniMetric label="Connected" value={count(engineConnections.filter((item) => item.connected).length)} />
                                        <MiniMetric label="Verified" value={count(engineConnections.filter((item) => item.verified).length)} />
                                    </div>
                                    {engineEntitled ? (
                                        <Link href={"/workspace/" + workspaceId + "/provider-connections/" + engine.route} className="mt-auto inline-flex min-h-9 items-center self-start pt-3 text-[10px] font-semibold text-blue-700 hover:text-blue-900">
                                            Open engine workspace <span aria-hidden="true" className="ml-1">→</span>
                                        </Link>
                                    ) : (
                                        <p className="mt-auto pt-3 text-[10px] leading-4 text-slate-500">
                                            {engineEntitlement ? "This engine is not included in the current plan." : "Engine entitlement status is not confirmed."}
                                        </p>
                                    )}
                                </article>
                            );
                        })}
                    </div>
                </section>

                <section className="mt-7">
                    <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
                        <div>
                            <p className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">Workspace register</p>
                            <h2 className="mt-1 text-base font-semibold tracking-tight text-slate-950">Configured provider connections</h2>
                            <p className="mt-1 text-xs leading-5 text-slate-500">Use verification before synchronization. Raw provider credentials are not shown in this table.</p>
                        </div>
                        <div className="flex w-full flex-wrap gap-2 sm:w-auto">
                            <select value={engineFilter} onChange={(event) => setEngineFilter(event.target.value as "all" | EngineKey)} className="min-h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs text-slate-700">
                                <option value="all">All engines</option>
                                {ENGINES.map((engine) => <option key={engine.key} value={engine.key}>{engine.title}</option>)}
                            </select>
                            <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search connections…" aria-label="Search provider connections" className="min-h-9 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100 sm:w-64" />
                        </div>
                    </div>
                    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                        <div className="overflow-x-auto">
                            <table className="min-w-[1040px] w-full text-left">
                                <thead className="bg-slate-50">
                                    <tr>{["Connection", "Engine", "Status", "Health", "Verification", "Actions"].map((label) => <th key={label} className="px-3 py-2.5 text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">{label}</th>)}</tr>
                                </thead>
                                <tbody>
                                    {filteredConnections.length ? filteredConnections.map((connection) => {
                                        const busy = pendingAction?.startsWith(connection.id + ":") ?? false;
                                        const detailHref = "/workspace/" + workspaceId + "/provider-connections/" + encodeURIComponent(connection.id);
                                        return (
                                            <tr key={connection.id} className="border-t border-slate-100 align-top">
                                                <td className="px-3 py-3">
                                                    <Link href={detailHref} className="text-xs font-semibold text-slate-950 hover:text-blue-700">{connection.connection_name}</Link>
                                                    <p className="mt-1 text-[9px] text-slate-500">{humanize(connection.provider)} · {humanize(connection.environment)}</p>
                                                </td>
                                                <td className="px-3 py-3 text-[10px] text-slate-700">{humanize(connection.engine)}</td>
                                                <td className="px-3 py-3"><StatusPill label={humanize(connection.status)} tone={toneFor(connection.status)} /></td>
                                                <td className="px-3 py-3"><StatusPill label={humanize(connection.health)} tone={toneFor(connection.health)} /></td>
                                                <td className="px-3 py-3"><StatusPill label={connection.verified ? "Verified" : "Not verified"} tone={connection.verified ? "success" : "warning"} /></td>
                                                <td className="px-3 py-3">
                                                    <div className="flex flex-wrap gap-1.5">
                                                        <Link href={detailHref} className="rounded-md border border-slate-200 px-2.5 py-1.5 text-[9px] font-semibold text-slate-700 hover:bg-slate-50">Open</Link>
                                                        <button type="button" disabled={busy || pendingAction !== null} onClick={() => void handleAction(connection, "verify")} className="rounded-md border border-blue-200 bg-blue-50 px-2.5 py-1.5 text-[9px] font-semibold text-blue-800 disabled:opacity-50">{pendingAction === connection.id + ":verify" ? "Verifying…" : "Verify"}</button>
                                                        <button type="button" disabled={busy || pendingAction !== null || !connection.verified} title={!connection.verified ? "Verification is required before synchronization." : "Synchronize this provider connection"} onClick={() => void handleAction(connection, "synchronize")} className="rounded-md bg-slate-900 px-2.5 py-1.5 text-[9px] font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40">{pendingAction === connection.id + ":synchronize" ? "Syncing…" : "Sync"}</button>
                                                        <button type="button" disabled={busy || pendingAction !== null} onClick={() => void handleAction(connection, "delete")} className="rounded-md border border-rose-200 px-2.5 py-1.5 text-[9px] font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50">{pendingAction === connection.id + ":delete" ? "Deleting…" : "Delete"}</button>
                                                    </div>
                                                </td>
                                            </tr>
                                        );
                                    }) : (
                                        <tr><td colSpan={6} className="px-4 py-12 text-center">
                                            <p className="text-sm font-semibold text-slate-900">{connections.length ? "No connections match this search" : "No provider connections configured"}</p>
                                            <p className="mt-1 text-xs text-slate-500">{connections.length ? "Change the search term or engine filter." : "Open an engine workspace and configure a registered provider identity."}</p>
                                        </td></tr>
                                    )}
                                </tbody>
                            </table>
                        </div>
                    </div>
                    <p className="mt-2 text-[9px] text-slate-400">{filteredConnections.length} of {connections.length} connections shown.</p>
                </section>
            </main>
        </div>
    );
}

function HeroMetric({ label, value }: { label: string; value: number }) {
    return (
        <div className="border-r border-white/10 px-4 py-3 last:border-r-0 sm:px-6 sm:py-4">
            <p className="text-[8px] font-bold uppercase tracking-[0.15em] text-slate-400">{label}</p>
            <p className="mt-1.5 text-xl font-semibold tabular-nums text-white sm:text-2xl">{count(value)}</p>
        </div>
    );
}
