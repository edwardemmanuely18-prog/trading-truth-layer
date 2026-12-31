"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import { isLiveDesktopProviderName } from "@/lib/providerConnectionCatalogue";

import Navbar from "@/components/Navbar";
import {
    apiFetch,
    deleteProviderConnection,
    downloadDesktopBridge,
    getEvidenceAcquisitionOverview,
    getProviderConnections,
    getProviderConnectionsOverview,
    synchronizeProviderConnection,
    verifyProviderConnection,
    type EvidenceAcquisitionConnectionAggregate,
    type EvidenceAcquisitionEngineSummary,
    type EvidenceAcquisitionOverview,
    type EvidenceAcquisitionProviderDefinition,
    type ProviderConnectionRecord,
    type ProviderConnectionsOverview,
} from "@/lib/api";

export type ProviderEngineKey = "desktop" | "gateway" | "financial";

type Tone = "success" | "warning" | "danger" | "neutral" | "info";
type Action = "verify" | "synchronize" | "bridge" | "reconcile-authentication" | "delete";

const ENGINE_META: Record<ProviderEngineKey, {
    label: string;
    eyebrow: string;
    description: string;
    route: string;
}> = {
    desktop: {
        label: "Desktop Trading Engine",
        eyebrow: "Desktop engine",
        description: "Manage authenticated desktop trading platforms, terminal bridges and workspace-scoped connections.",
        route: "desktop",
    },
    gateway: {
        label: "Gateway Engine",
        eyebrow: "Gateway engine",
        description: "Manage broker APIs, exchange gateways and supported FIX, REST, WebSocket and session connections.",
        route: "gateway",
    },
    financial: {
        label: "Financial Engine",
        eyebrow: "Financial engine",
        description: "Manage supported institutional banking, custody, settlement and financial infrastructure connections.",
        route: "financial",
    },
};

function engineKey(value: string | null | undefined): ProviderEngineKey | null {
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
    if (!value) return "Not reported";
    const date = new Date(value);
    return Number.isNaN(date.getTime())
        ? "Not reported"
        : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
}

function toneForStatus(value: string | null | undefined): Tone {
    const normalized = String(value || "").trim().toLowerCase();
    if (["connected", "healthy", "verified", "active", "running", "ready", "success", "succeeded"].includes(normalized)) return "success";
    if (["synchronizing", "pending", "waiting_for_bridge", "warning", "degraded"].includes(normalized)) return "warning";
    if (["failed", "error", "unhealthy", "revoked"].includes(normalized)) return "danger";
    if (["registered", "available", "certified"].includes(normalized)) return "info";
    return "neutral";
}

function StatusPill({ label, tone = "neutral" }: { label: string; tone?: Tone }) {
    const classes: Record<Tone, string> = {
        success: "border-emerald-200 bg-emerald-50 text-emerald-800",
        warning: "border-amber-200 bg-amber-50 text-amber-800",
        danger: "border-rose-200 bg-rose-50 text-rose-800",
        info: "border-blue-200 bg-blue-50 text-blue-800",
        neutral: "border-slate-200 bg-slate-100 text-slate-600",
    };
    return (
        <span className={"inline-flex max-w-full items-center rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-[0.1em] " + classes[tone]}>
            {label}
        </span>
    );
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

function isMt5(provider: string): boolean {
    const normalized = provider.trim().toLowerCase().replace(/[\\s_-]+/g, "");
    return normalized === "metatrader5" || normalized === "mt5";
}

function isMt4(provider: string): boolean {
    const value = provider.trim().toLowerCase();
    return value === "mt4" || value === "metatrader 4" || value === "metatrader4";
}

function aggregateFor(
    definition: EvidenceAcquisitionProviderDefinition,
    aggregates: EvidenceAcquisitionConnectionAggregate[],
): EvidenceAcquisitionConnectionAggregate | undefined {
    const name = definition.name.trim().toLowerCase();
    const targetEngine = engineKey(definition.engine);
    return aggregates.find((item) =>
        item.provider.trim().toLowerCase() === name &&
        engineKey(item.engine) === targetEngine,
    );
}

function ProviderCard({
    definition,
    aggregate,
    workspaceId,
    engine,
    canConfigure,
}: {
    definition: EvidenceAcquisitionProviderDefinition;
    aggregate?: EvidenceAcquisitionConnectionAggregate;
    workspaceId: number;
    engine: ProviderEngineKey;
    canConfigure: boolean;
}) {
    const configured = aggregate?.configured_connections ?? 0;
    const certifiedTone: Tone = definition.certified ? "info" : "neutral";
    const registryTone: Tone = definition.registry_registered ? "success" : "warning";
    const href = "/workspace/" + workspaceId + "/provider-connections/" + engine + "/new?provider=" + encodeURIComponent(definition.name);
    return (
        <article className="flex h-full min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
            <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                    <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">{definition.provider_type || ENGINE_META[engine].eyebrow}</p>
                    <h3 className="mt-1 break-words text-sm font-semibold text-slate-950">{humanize(definition.name)}</h3>
                </div>
                <StatusPill label={definition.registry_registered ? "Registered" : "Not registered"} tone={registryTone} />
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
                <StatusPill label={definition.certified ? "Adapter certified" : "Certification not reported"} tone={certifiedTone} />
                <StatusPill label={humanize(definition.registry_state)} tone={toneForStatus(definition.registry_state)} />
            </div>
            <div className="mt-4 grid grid-cols-2 gap-2">
                <MiniMetric label="Configured" value={count(configured)} />
                <MiniMetric label="Connected" value={count(aggregate?.connected_connections)} />
                <MiniMetric label="Healthy" value={count(aggregate?.healthy_connections)} />
                <MiniMetric label="Verified" value={count(aggregate?.verified_connections)} />
            </div>
            {canConfigure ? (
                <Link
                    href={href}
                    className="mt-auto inline-flex min-h-9 items-center justify-center self-start pt-4 text-[10px] font-semibold text-blue-700 transition hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
                >
                    Configure provider <span aria-hidden="true" className="ml-1">→</span>
                </Link>
            ) : (
                <p className="mt-auto pt-4 text-[10px] leading-4 text-slate-500">
                    Provider configuration is unavailable on this plan.
                </p>
            )}
        </article>
    );
}

function ConnectionRow({
    connection,
    workspaceId,
    pendingAction,
    onAction,
}: {
    connection: ProviderConnectionRecord;
    workspaceId: number;
    pendingAction: string | null;
    onAction: (connection: ProviderConnectionRecord, action: Action) => void;
}) {
    const isBusy = pendingAction?.startsWith(connection.id + ":") ?? false;
    const detailHref = "/workspace/" + workspaceId + "/provider-connections/" + encodeURIComponent(connection.id);
    const mt4 = isMt4(connection.provider);
    return (
        <tr className="border-t border-slate-100 align-top">
            <td className="px-3 py-3">
                <Link href={detailHref} className="text-xs font-semibold text-slate-950 hover:text-blue-700">
                    {connection.connection_name}
                </Link>
                <p className="mt-1 text-[9px] text-slate-500">{humanize(connection.provider)}</p>
                <p className="mt-1 font-mono text-[8px] text-slate-400">Record key · {connection.id}</p>
            </td>
            <td className="px-3 py-3">
                <p className="text-[10px] font-medium text-slate-700">{humanize(connection.engine)}</p>
                <p className="mt-1 text-[9px] text-slate-400">{humanize(connection.environment)}</p>
            </td>
            <td className="px-3 py-3"><StatusPill label={humanize(connection.status)} tone={toneForStatus(connection.status)} /></td>
            <td className="px-3 py-3"><StatusPill label={humanize(connection.health)} tone={toneForStatus(connection.health)} /></td>
            <td className="px-3 py-3"><StatusPill label={connection.verified ? "Verified" : "Not verified"} tone={connection.verified ? "success" : "warning"} /></td>
            <td className="px-3 py-3">
                <div className="flex flex-wrap gap-1.5">
                    <Link href={detailHref} className="rounded-md border border-slate-200 px-2.5 py-1.5 text-[9px] font-semibold text-slate-700 hover:bg-slate-50">Open</Link>
                    {mt4 ? (
                        <button type="button" disabled={isBusy} onClick={() => onAction(connection, "bridge")} className="rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-[9px] font-semibold text-emerald-800 disabled:opacity-50">
                            {pendingAction === connection.id + ":bridge" ? "Preparing…" : "Bridge"}
                        </button>
                    ) : null}
                    <button type="button" disabled={isBusy} onClick={() => onAction(connection, "verify")} className="rounded-md border border-blue-200 bg-blue-50 px-2.5 py-1.5 text-[9px] font-semibold text-blue-800 disabled:opacity-50">
                        {pendingAction === connection.id + ":verify" ? "Verifying…" : connection.verified ? "Re-verify" : "Verify"}
                    </button>
                    <button type="button" disabled={isBusy || !connection.verified} title={!connection.verified ? "Verification is required before synchronization." : "Synchronize this provider connection"} onClick={() => onAction(connection, "synchronize")} className="rounded-md bg-slate-900 px-2.5 py-1.5 text-[9px] font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40">
                        {pendingAction === connection.id + ":synchronize" ? "Syncing…" : "Sync"}
                    </button>
                    <button type="button" disabled={isBusy} onClick={() => onAction(connection, "delete")} className="rounded-md border border-rose-200 bg-white px-2.5 py-1.5 text-[9px] font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50">
                        {pendingAction === connection.id + ":delete" ? "Deleting…" : "Delete"}
                    </button>
                </div>
            </td>
        </tr>
    );
}

export default function ProviderConnectionsEngineClient({ engine }: { engine: ProviderEngineKey }) {
    const params = useParams<{ workspaceId: string }>();
    const workspaceId = Number(params.workspaceId);
    const [overview, setOverview] = useState<ProviderConnectionsOverview | null>(null);
    const [acquisition, setAcquisition] = useState<EvidenceAcquisitionOverview | null>(null);
    const [connections, setConnections] = useState<ProviderConnectionRecord[]>([]);
    const [loading, setLoading] = useState(true);
    const [refreshing, setRefreshing] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [search, setSearch] = useState("");
    const [pendingAction, setPendingAction] = useState<string | null>(null);
    const [feedback, setFeedback] = useState<{ tone: "success" | "error"; message: string } | null>(null);

    const load = useCallback(async (quiet = false) => {
        if (!quiet) setLoading(true);
        else setRefreshing(true);
        setError(null);
        try {
            const [nextOverview, nextAcquisition, nextConnections] = await Promise.all([
                getProviderConnectionsOverview(workspaceId),
                getEvidenceAcquisitionOverview(workspaceId),
                getProviderConnections(workspaceId),
            ]);
            setOverview(nextOverview);
            setAcquisition(nextAcquisition);
            setConnections(nextConnections.filter((connection) => engineKey(connection.engine) === engine));
        } catch (caught) {
            setError(caught instanceof Error ? caught.message : "The provider engine could not be loaded.");
        } finally {
            setLoading(false);
            setRefreshing(false);
        }
    }, [workspaceId, engine]);

    useEffect(() => {
        if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
            setError("A valid workspace could not be identified.");
            setLoading(false);
            return;
        }
        void load();
    }, [workspaceId, load]);

    const engineSummary = overview?.engines[engine];
    const acquisitionSummary: EvidenceAcquisitionEngineSummary | undefined = acquisition?.engines[engine];
    const canManageEngine = acquisitionSummary?.entitled === true;

    const definitions = useMemo(() => {
        const entries = (acquisition?.provider_definitions ?? [])
            .filter((item) => engineKey(item.engine) === engine)
            // cTrader uses direct OAuth; MT4 and MT5 use provider-native Expert Advisors.
            // Other Agent-dependent providers remain out of the live release.
            .filter((item) => engine !== "desktop" || isLiveDesktopProviderName(item.name));
        const unique = new Map<string, EvidenceAcquisitionProviderDefinition>();
        entries.forEach((item) => {
            const key = item.name.trim().toLowerCase();
            if (key && !unique.has(key)) unique.set(key, item);
        });
        return Array.from(unique.values()).sort((a, b) => a.name.localeCompare(b.name));
    }, [acquisition, engine]);

    const visibleDefinitions = useMemo(() => {
        const needle = search.trim().toLowerCase();
        if (!needle) return definitions;
        return definitions.filter((item) =>
            (item.name + " " + item.provider_type + " " + item.registry_state).toLowerCase().includes(needle),
        );
    }, [definitions, search]);

    const visibleConnections = useMemo(() => {
        const needle = search.trim().toLowerCase();
        if (!needle) return connections;
        return connections.filter((item) =>
            (item.connection_name + " " + item.provider + " " + item.environment + " " + item.status).toLowerCase().includes(needle),
        );
    }, [connections, search]);

    async function handleAction(connection: ProviderConnectionRecord, action: Action) {
        const key = connection.id + ":" + action;
        setPendingAction(key);
        setFeedback(null);
        try {
            if (action !== "delete" && !canManageEngine) {
                throw new Error("Operational actions are unavailable under the current subscription.");
            }
            if (action === "reconcile-authentication") {
                if (engine !== "desktop" || !["ctrader", "c trader"].includes(connection.provider.trim().toLowerCase())) {
                    throw new Error("Authentication reconciliation is available only for completed cTrader OAuth connections.");
                }
                const result = await apiFetch<{
                    evidence_type: string;
                    canonical_evidence_id?: string | null;
                    status: string;
                    provider_source_context_linked?: boolean;
                }>(
                    `/workspaces/${encodeURIComponent(String(workspaceId))}/provider-connections/connections/${encodeURIComponent(connection.id)}/reconcile-authentication-evidence`,
                    { method: "POST" },
                );
                const alreadyRegistered = result.status === "already_registered";
                setFeedback({
                    tone: result.status === "registered" || alreadyRegistered ? "success" : "error",
                    message: alreadyRegistered
                        ? "Canonical AUTHENTICATION evidence is already registered for " + connection.connection_name + ". Refresh the claim snapshot before retrying Verify."
                        : result.status === "registered"
                            ? "Canonical AUTHENTICATION evidence was registered for " + connection.connection_name + ". Refresh the claim snapshot before retrying Verify."
                            : "Authentication evidence reconciliation returned status: " + humanize(result.status) + ".",
                });
            } else if (action === "verify") {
                const result = await verifyProviderConnection(workspaceId, connection.id);
                setFeedback({
                    tone: result?.verified ? "success" : "error",
                    message: result?.verified
                        ? connection.connection_name + " passed provider verification."
                        : connection.connection_name + " was checked but is not verified. Review the verification result and bridge state.",
                });
            } else if (action === "synchronize") {
                if (!connection.verified) throw new Error("Verify this provider connection before synchronization.");
                await synchronizeProviderConnection(workspaceId, connection.id);
                setFeedback({ tone: "success", message: "Synchronization was requested for " + connection.connection_name + "." });
            } else if (action === "bridge") {
                if (!isMt4(connection.provider) && !isMt5(connection.provider)) throw new Error("A downloadable bridge is only available for MetaTrader 4 or MetaTrader 5.");
                await downloadDesktopBridge(workspaceId, connection.id, undefined, isMt5(connection.provider) ? "TTLBridge.mq5" : "TTLBridge.mq4");
                setFeedback({ tone: "success", message: "The personalized Desktop Bridge download was started." });
            } else {
                if (!window.confirm("Delete \"" + connection.connection_name + "\"? This removes the workspace connection and requests its configured runtime cleanup.")) return;
                const result = await deleteProviderConnection(workspaceId, connection.id);
                setFeedback({
                    tone: result.cleanup_status === "complete" ? "success" : "error",
                    message: result.cleanup_status === "complete"
                        ? connection.connection_name + " was deleted and cleanup completed."
                        : connection.connection_name + " was deleted. Runtime cleanup is queued for retry.",
                });
            }
            await load(true);
        } catch (caught) {
            setFeedback({
                tone: "error",
                message: caught instanceof Error ? caught.message : "The provider action could not be completed.",
            });
        } finally {
            setPendingAction(null);
        }
    }

    const meta = ENGINE_META[engine];

    if (loading && !overview) {
        return (
            <div className="min-h-screen bg-slate-50">
                <Navbar />
                <main className="mx-auto max-w-[1440px] px-5 py-6 sm:px-7 lg:px-9">
                    <section className="rounded-xl border border-slate-200 bg-white p-5" role="status" aria-busy="true">
                        <div className="h-4 w-56 animate-pulse rounded bg-slate-100" />
                        <p className="mt-3 text-xs text-slate-500">Loading workspace engine status and registered provider identities…</p>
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
                                <span className="rounded border border-white/20 bg-white/10 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.18em] text-slate-200">Provider Connections</span>
                                <span className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">{meta.eyebrow}</span>
                            </div>
                            <h1 className="mt-4 text-2xl font-semibold tracking-tight sm:text-3xl lg:text-[34px]">{meta.label}</h1>
                            <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">{meta.description}</p>
                            <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-[9px] font-medium uppercase tracking-[0.13em] text-slate-400">
                                <span>Workspace / {workspaceId}</span>
                                <span>{engineSummary?.running ? "Runtime running" : "Runtime not confirmed"}</span>
                            </div>
                        </div>
                        <div className="flex flex-wrap items-center gap-3 lg:justify-end">
                            <Link href={"/workspace/" + workspaceId + "/provider-connections"} className="inline-flex min-h-10 items-center justify-center rounded-lg border border-white/20 px-4 py-2 text-xs font-semibold text-slate-100 hover:bg-white/10">All connections</Link>
                            <button type="button" onClick={() => void load(true)} disabled={refreshing || pendingAction !== null} className="inline-flex min-h-10 items-center justify-center rounded-lg bg-blue-500 px-4 py-2 text-xs font-semibold text-white transition hover:bg-blue-400 disabled:cursor-not-allowed disabled:opacity-50">
                                {refreshing ? "Refreshing…" : "Refresh engine"}
                            </button>
                        </div>
                    </div>
                    <div className="grid grid-cols-2 border-t border-white/10 bg-white/[0.035] sm:grid-cols-4">
                        <HeroMetric label="Provider identities" value={engineSummary?.supported_providers ?? definitions.length} />
                        <HeroMetric label="Configured" value={engineSummary?.configured_connections ?? connections.length} />
                        <HeroMetric label="Connected" value={acquisitionSummary?.connected_connections ?? engineSummary?.active_connections ?? 0} />
                        <HeroMetric label="Verified" value={acquisitionSummary?.verified_connections ?? 0} />
                    </div>
                </header>

                {error ? (
                    <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-4" role="alert">
                        <p className="text-xs font-semibold text-rose-900">Engine data could not be loaded</p>
                        <p className="mt-1 text-xs leading-5 text-rose-800">{error}</p>
                        <button type="button" onClick={() => void load()} className="mt-3 rounded-lg border border-rose-300 bg-white px-3 py-2 text-[10px] font-semibold text-rose-800">Retry loading</button>
                    </div>
                ) : null}

                {feedback ? (
                    <div className={"mt-4 rounded-xl border p-3 text-xs " + (feedback.tone === "success" ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-rose-200 bg-rose-50 text-rose-800")} role="status">
                        {feedback.message}
                    </div>
                ) : null}

                {!canManageEngine ? (
                    <div className="mt-5 rounded-xl border border-amber-200 bg-amber-50 p-4" role="status">
                        <p className="text-sm font-semibold text-amber-950">
                            {acquisitionSummary ? "This engine is not included in the current plan." : "Engine entitlement status is not confirmed."}
                        </p>
                        <p className="mt-1 text-xs leading-5 text-amber-900">
                            Provider configuration, verification, synchronization and bridge operations require an effective engine entitlement.
                            Connection deletion remains subject to separate workspace-operator and provider-connection management permissions.
                        </p>
                    </div>
                ) : null}

                <section className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                    <MetricCard label="Healthy connections" value={count(acquisitionSummary?.healthy_connections ?? engineSummary?.healthy_connections)} detail="Connection records reporting a healthy state." accent="teal" />
                    <MetricCard label="Synchronizing" value={count(acquisitionSummary?.synchronizing_connections ?? engineSummary?.synchronizing_connections)} detail="Current connection synchronization state." accent="blue" />
                    <MetricCard label="Failed connections" value={count(acquisitionSummary?.failed_connections)} detail="Connection records reporting failure." accent="violet" />
                    <MetricCard label="Evidence packages" value={count(acquisitionSummary?.evidence_packages)} detail="Packages attributed to this engine." />
                </section>

                <section className="mt-7">
                    <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
                        <div>
                            <p className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">Registered provider catalogue</p>
                            <h2 className="mt-1 text-base font-semibold tracking-tight text-slate-950">Available provider identities</h2>
                            <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-500">Only provider identities returned by the authorized workspace registry are listed here.</p>
                        </div>
                        <label className="w-full max-w-xs">
                            <span className="sr-only">Search providers and connections</span>
                            <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search providers or connections…" className="min-h-9 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100" />
                        </label>
                    </div>
                    {visibleDefinitions.length ? (
                        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                            {visibleDefinitions.map((definition) => (
                                <ProviderCard key={definition.name.toLowerCase()} definition={definition} aggregate={aggregateFor(definition, acquisition?.workspace_connections ?? [])} workspaceId={workspaceId} engine={engine} canConfigure={canManageEngine} />
                            ))}
                        </div>
                    ) : (
                        <div className="rounded-xl border border-slate-200 bg-white p-5">
                            <p className="text-sm font-semibold text-slate-900">No registered providers match this search</p>
                            <p className="mt-1 text-xs leading-5 text-slate-500">{definitions.length === 0 ? "The authorized provider registry returned no identities for this engine. No providers have been invented or substituted." : "Clear or change the search term to see the registered provider identities."}</p>
                        </div>
                    )}
                </section>

                <section className="mt-7">
                    <div className="mb-3">
                        <p className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">Workspace connection registry</p>
                        <h2 className="mt-1 text-base font-semibold tracking-tight text-slate-950">Configured connections</h2>
                        <p className="mt-1 text-xs leading-5 text-slate-500">Verify a connection before requesting synchronization. Provider secrets are not displayed in this register.</p>
                    </div>
                    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                        <div className="overflow-x-auto">
                            <table className="min-w-[980px] w-full text-left">
                                <thead className="bg-slate-50">
                                    <tr>
                                        {["Connection", "Provider", "Environment", "Status", "Health", "Verification", "Actions"].map((label) => <th key={label} className="px-3 py-2.5 text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">{label}</th>)}
                                    </tr>
                                </thead>
                                <tbody>
                                    {visibleConnections.length ? visibleConnections.map((connection) => (
                                        <tr key={connection.id} className="border-t border-slate-100">
                                            <td className="px-3 py-3">
                                                <Link href={"/workspace/" + workspaceId + "/provider-connections/" + encodeURIComponent(connection.id)} className="text-xs font-semibold text-slate-950 hover:text-blue-700">{connection.connection_name}</Link>
                                                <p className="mt-1 font-mono text-[8px] text-slate-400">{connection.id}</p>
                                            </td>
                                            <td className="px-3 py-3 text-xs text-slate-700">{humanize(connection.provider)}</td>
                                            <td className="px-3 py-3 text-xs text-slate-700">{humanize(connection.environment)}</td>
                                            <td className="px-3 py-3"><StatusPill label={humanize(connection.status)} tone={toneForStatus(connection.status)} /></td>
                                            <td className="px-3 py-3"><StatusPill label={humanize(connection.health)} tone={toneForStatus(connection.health)} /></td>
                                            <td className="px-3 py-3"><StatusPill label={connection.verified ? "Verified" : "Not verified"} tone={connection.verified ? "success" : "warning"} /></td>
                                            <td className="px-3 py-3">
                                                <div className="flex flex-wrap gap-1.5">
                                                    <Link href={"/workspace/" + workspaceId + "/provider-connections/" + encodeURIComponent(connection.id)} className="rounded-md border border-slate-200 px-2.5 py-1.5 text-[9px] font-semibold text-slate-700 hover:bg-slate-50">Open</Link>
                                                    {canManageEngine && engine === "desktop" && ["ctrader", "c trader"].includes(connection.provider.trim().toLowerCase()) ? (
                                                        <button
                                                            type="button"
                                                            disabled={pendingAction !== null}
                                                            title="Reconcile the existing OAuth authorization as canonical AUTHENTICATION evidence. Does not reauthorize or change provider credentials."
                                                            onClick={() => void handleAction(connection, "reconcile-authentication")}
                                                            className="rounded-md border border-violet-200 bg-violet-50 px-2.5 py-1.5 text-[9px] font-semibold text-violet-800 disabled:cursor-not-allowed disabled:opacity-50"
                                                        >
                                                            {pendingAction === connection.id + ":reconcile-authentication" ? "Reconciling…" : "Reconcile authentication"}
                                                        </button>
                                                    ) : null}
                                                    {canManageEngine && engine === "desktop" && isMt4(connection.provider) ? (
                                                        <button type="button" disabled={pendingAction !== null} onClick={() => void handleAction(connection, "bridge")} className="rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-[9px] font-semibold text-emerald-800 disabled:opacity-50">
                                                            {pendingAction === connection.id + ":bridge" ? "Preparing…" : "Bridge"}
                                                        </button>
                                                    ) : null}
                                                    {canManageEngine ? (
                                                        <>
                                                        <button type="button" disabled={pendingAction !== null} onClick={() => void handleAction(connection, "verify")} className="rounded-md border border-blue-200 bg-blue-50 px-2.5 py-1.5 text-[9px] font-semibold text-blue-800 disabled:opacity-50">{pendingAction === connection.id + ":verify" ? "Verifying…" : "Verify"}</button>
                                                        <button type="button" disabled={pendingAction !== null || !connection.verified} title={!connection.verified ? "Verification is required before synchronization." : "Synchronize this connection"} onClick={() => void handleAction(connection, "synchronize")} className="rounded-md bg-slate-900 px-2.5 py-1.5 text-[9px] font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40">{pendingAction === connection.id + ":synchronize" ? "Syncing…" : "Sync"}</button>
                                                        </>
                                                    ) : null}
                                                    <button type="button" disabled={pendingAction !== null} onClick={() => void handleAction(connection, "delete")} className="rounded-md border border-rose-200 bg-white px-2.5 py-1.5 text-[9px] font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50">{pendingAction === connection.id + ":delete" ? "Deleting…" : "Delete"}</button>
                                                </div>
                                            </td>
                                        </tr>
                                    )) : (
                                        <tr><td colSpan={7} className="px-4 py-12 text-center">
                                            <p className="text-sm font-semibold text-slate-900">No configured connections</p>
                                            <p className="mt-1 text-xs text-slate-500">Choose a registered provider above to create the first connection.</p>
                                        </td></tr>
                                    )}
                                </tbody>
                            </table>
                        </div>
                    </div>
                    <p className="mt-2 text-[9px] text-slate-400">Last refresh reflects the latest authorized API response. Registry and runtime states are reported separately.</p>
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
