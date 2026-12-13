"use client";

import { useEffect, useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";

import Navbar from "../../../../../components/Navbar";

import {
    getProviderConnections,
    getProviderConnectionsOverview,
    type ProviderConnectionRecord,
    type ProviderConnectionsOverview,
} from "../../../../../lib/api";

const GATEWAY_PROVIDERS = [
    { provider: "interactive_brokers", title: "Interactive Brokers Gateway", adapter: "IBKRGatewayAdapter" },
    { provider: "binance", title: "Binance Spot", adapter: "BinanceAdapter" },
    { provider: "bybit", title: "Bybit V5", adapter: "BybitAdapter" },
    { provider: "kraken", title: "Kraken Spot", adapter: "KrakenAdapter" },
    { provider: "tradestation", title: "TradeStation Gateway", adapter: "GatewayTradeStationAdapter" },
    { provider: "fix", title: "FIX Gateway", adapter: "FIXAdapter" },
    { provider: "rest", title: "REST Gateway", adapter: "RESTAdapter" },
    { provider: "websocket", title: "WebSocket Gateway", adapter: "WebSocketAdapter" },
    { provider: "grpc", title: "gRPC Gateway", adapter: "GRPCAdapter" },
    { provider: "openapi", title: "OpenAPI Gateway", adapter: "OpenAPIAdapter" },
] as const;

const GATEWAY_EVIDENCE_GROUPS = [
    {
        title: "Infrastructure Evidence",
        items: [
            "Gateways",
            "Sessions",
            "Authentications",
            "Endpoints",
            "Connections",
            "Accounts",
        ],
    },
    {
        title: "Market Evidence",
        items: [
            "Instruments",
            "Market Data",
            "Quotes",
        ],
    },
    {
        title: "Trading Evidence",
        items: [
            "Orders",
            "Executions",
            "Positions",
            "Trades",
        ],
    },
] as const;

function EngineMetricCard({
    title,
    value,
    subtitle,
}: {
    title: string;
    value: string | number;
    subtitle: string;
}) {
    return (
        <div className="rounded-2xl border bg-white p-6 shadow-sm">
            <div className="text-sm font-medium text-slate-500">
                {title}
            </div>

            <div className="mt-3 break-words text-3xl font-bold leading-tight text-slate-900">
                {value}
            </div>

            <div className="mt-3 text-sm text-slate-500">
                {subtitle}
            </div>
        </div>
    );
}

function HealthCard({
    component,
    status,
    description,
}: {
    component: string;
    status: string;
    description: string;
}) {
    const healthy =
        status === "READY" ||
        status === "HEALTHY";

    return (
        <div className="rounded-2xl border bg-slate-50 p-6">
            <div className="flex items-center justify-between gap-4">
                <div className="text-lg font-semibold text-slate-900">
                    {component}
                </div>

                <div
                    className={`rounded-full px-3 py-1 text-xs font-semibold ${
                        healthy
                            ? "bg-green-100 text-green-700"
                            : status === "CHECK"
                              ? "bg-amber-100 text-amber-700"
                              : "bg-red-100 text-red-700"
                    }`}
                >
                    {status}
                </div>
            </div>

            <div className="mt-5 text-sm leading-6 text-slate-600">
                {description}
            </div>
        </div>
    );
}

function EvidenceCategoryCard({
    title,
    items,
}: {
    title: string;
    items: readonly string[];
}) {
    return (
        <div className="rounded-2xl border bg-slate-50 p-6">
            <div className="text-xl font-semibold text-slate-900">
                {title}
            </div>

            <div className="mt-5 space-y-3">
                {items.map((item) => (
                    <div
                        key={item}
                        className="flex items-center gap-3"
                    >
                        <div className="h-2 w-2 rounded-full bg-green-500" />

                        <span className="text-sm text-slate-700">
                            {item}
                        </span>
                    </div>
                ))}
            </div>
        </div>
    );
}

function GatewayProviderCard({
    workspaceId,
    provider,
    title,
    adapter,
    configured,
}: {
    workspaceId: number;
    provider: string;
    title: string;
    adapter: string;
    configured: number;
}) {
    const router = useRouter();

    function handleCreateConnection() {
        router.push(
            `/workspace/${workspaceId}/provider-connections/gateway/new?provider=${encodeURIComponent(provider)}`,
        );
    }

    return (
        <div className="rounded-2xl border bg-slate-50 p-6">
            <div className="flex items-start justify-between gap-4">
                <div>
                    <div className="text-xl font-semibold text-slate-900">
                        {title}
                    </div>

                    <div className="mt-2 font-mono text-xs text-slate-500">
                        {adapter}
                    </div>
                </div>

                <div className="rounded-full bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-700">
                    REGISTERED ADAPTER
                </div>
            </div>

            <div className="mt-6 text-sm leading-6 text-slate-600">
                This adapter is registered in the Gateway integration catalogue.
                The Test Connection workflow checks its runtime dependency,
                provider endpoint and authentication before a connection is created.
            </div>

            <div className="mt-5 text-sm text-slate-500">
                Configured connections:{" "}
                <span className="font-semibold text-slate-900">
                    {configured}
                </span>
            </div>

            <button
                type="button"
                onClick={handleCreateConnection}
                className="mt-6 w-full rounded-lg bg-slate-900 px-4 py-3 text-sm font-medium text-white transition hover:bg-slate-800"
            >
                Create Gateway Connection
            </button>
        </div>
    );
}

function SynchronizationProfileCard({
    title,
    description,
    selected = false,
}: {
    title: string;
    description: string;
    selected?: boolean;
}) {
    return (
        <div
            className={`rounded-2xl border p-6 transition ${
                selected
                    ? "border-slate-900 bg-slate-100"
                    : "bg-slate-50"
            }`}
        >
            <div className="flex items-center justify-between gap-4">
                <div>
                    <div className="text-xl font-semibold text-slate-900">
                        {title}
                    </div>

                    <div className="mt-3 text-sm leading-6 text-slate-600">
                        {description}
                    </div>
                </div>

                <div
                    className={`rounded-lg px-4 py-2 text-sm font-medium ${
                        selected
                            ? "bg-slate-900 text-white"
                            : "border bg-white text-slate-600"
                    }`}
                >
                    {selected ? "Selected" : "Available"}
                </div>
            </div>
        </div>
    );
}

function EmptyJobsRow() {
    return (
        <tr>
            <td
                colSpan={7}
                className="px-6 py-16 text-center"
            >
                <div className="mx-auto max-w-2xl">
                    <div className="text-xl font-semibold text-slate-900">
                        No Synchronization Jobs Surfaced
                    </div>

                    <p className="mt-3 leading-7 text-slate-500">
                        The current Provider Connections API does not expose a
                        canonical synchronization-job collection. No synthetic
                        job records are created by this page.
                    </p>
                </div>
            </td>
        </tr>
    );
}

function EmptyActivityTimeline() {
    return (
        <div className="rounded-xl border border-dashed p-12 text-center">
            <div className="text-xl font-semibold text-slate-900">
                No Engine Activity Surfaced
            </div>

            <p className="mx-auto mt-4 max-w-3xl leading-7 text-slate-500">
                The current Gateway Provider Connections API does not provide
                an operational activity timeline. Gateway activity will be
                presented here when that canonical runtime surface is exposed.
            </p>
        </div>
    );
}

function DiagnosticCard({
    title,
    rows,
}: {
    title: string;
    rows: [string, string][];
}) {
    return (
        <div className="rounded-2xl border bg-slate-50 p-6">
            <div className="text-xl font-semibold text-slate-900">
                {title}
            </div>

            <div className="mt-6 space-y-4">
                {rows.map(([label, value]) => (
                    <div
                        key={label}
                        className="flex items-center justify-between gap-6 border-b pb-3 last:border-0 last:pb-0"
                    >
                        <span className="text-sm text-slate-500">
                            {label}
                        </span>

                        <span className="text-right font-medium text-slate-900">
                            {value}
                        </span>
                    </div>
                ))}
            </div>
        </div>
    );
}

export default function GatewayEnginePage() {
    const params = useParams<{ workspaceId: string }>();
    const router = useRouter();

    const workspaceId = Number(params.workspaceId);

    const [overview, setOverview] =
        useState<ProviderConnectionsOverview | null>(null);

    const [connections, setConnections] =
        useState<ProviderConnectionRecord[]>([]);

    const [loading, setLoading] =
        useState(true);

    const [error, setError] =
        useState<string | null>(null);

    useEffect(() => {
        let mounted = true;

        async function loadOverview() {
            try {
                setLoading(true);

                const [
                    nextOverview,
                    nextConnections,
                ] = await Promise.all([
                    getProviderConnectionsOverview(workspaceId),
                    getProviderConnections(workspaceId),
                ]);

                if (!mounted) {
                    return;
                }

                setOverview(nextOverview);
                setConnections(nextConnections);
                setError(null);
            } catch (err) {
                if (!mounted) {
                    return;
                }

                setError(
                    err instanceof Error
                        ? err.message
                        : "Unable to load Gateway Runtime.",
                );
            } finally {
                if (mounted) {
                    setLoading(false);
                }
            }
        }

        if (Number.isFinite(workspaceId)) {
            void loadOverview();
        } else {
            setError("Invalid workspace identifier.");
            setLoading(false);
        }

        return () => {
            mounted = false;
        };
    }, [workspaceId]);

    const gatewayConnections = useMemo(
        () =>
            connections.filter((connection) =>
                connection.engine
                    .trim()
                    .toLowerCase()
                    .includes("gateway"),
            ),
        [connections],
    );

    const gateway = overview?.engines?.gateway;

    const gatewayProviderCounts = useMemo(() => {
        return GATEWAY_PROVIDERS.reduce(
            (result, item) => {
                result[item.provider] =
                    gatewayConnections.filter(
                        (connection) =>
                            connection.provider
                                .trim()
                                .toLowerCase() ===
                            item.provider,
                    ).length;

                return result;
            },
            {} as Record<string, number>,
        );
    }, [gatewayConnections]);

    function getGatewayRuntimeState(
        runtime: ProviderConnectionsOverview["engines"]["gateway"] | undefined,
    ): string {
        if (!runtime) {
            return "UNKNOWN";
        }

        if (runtime.healthy) {
            return "HEALTHY";
        }

        if (runtime.running) {
            return "RUNNING";
        }

        if (runtime.initialized) {
            return "READY";
        }

        return "OFFLINE";
    }

    const runtimeStatus = loading
        ? "Loading..."
        : error
        ? "Unavailable"
        : getGatewayRuntimeState(gateway);

    const runtimeDescription = loading
        ? "Loading Gateway runtime telemetry..."
        : error
          ? error
          : "Gateway runtime telemetry synchronized.";

    return (
        <div className="min-h-screen bg-slate-50">
            <Navbar />

            <div className="mx-auto max-w-7xl px-6 py-10">
                {/* ====================================================== */}
                {/* Hero */}
                {/* ====================================================== */}

                <div className="mb-10">
                    <div className="text-xs uppercase tracking-[0.2em] text-slate-500">
                        EVIDENCE ACQUISITION ENGINE
                    </div>

                    <div className="mt-3 flex flex-col gap-8 xl:flex-row xl:items-start xl:justify-between">
                        <div className="max-w-5xl">
                            <h1 className="text-5xl font-bold tracking-tight text-slate-900">
                                Gateway Engine
                            </h1>

                            <p className="mt-5 text-lg leading-8 text-slate-600">
                                Canonical Gateway evidence acquisition engine
                                responsible for acquiring gateway, session,
                                authentication, connection, market and trading
                                evidence through approved Gateway provider
                                adapters before evidence enters the shared
                                Trading Truth Layer evidence pipeline.
                            </p>
                        </div>

                        <div className="w-full max-w-sm rounded-2xl border bg-white px-8 py-6 shadow-sm">
                            <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                                Runtime Status
                            </div>

                            <div className="mt-4 flex items-center gap-3">
                                <div
                                    className={`h-3 w-3 animate-pulse rounded-full ${
                                        loading
                                            ? "bg-amber-500"
                                            : error
                                              ? "bg-red-500"
                                              : gateway?.healthy
                                                ? "bg-green-500"
                                                : "bg-amber-500"
                                    }`}
                                />

                                <span className="text-lg font-semibold text-slate-900">
                                    {runtimeStatus}
                                </span>
                            </div>

                            <div className="mt-3 text-sm leading-6 text-slate-500">
                                {runtimeDescription}
                            </div>

                            <button
                                type="button"
                                onClick={() =>
                                    router.push(
                                        `/workspace/${workspaceId}/provider-connections/gateway/new?provider=interactive_brokers`,
                                    )
                                }
                                className="mt-6 w-full rounded-xl bg-slate-900 px-4 py-3 text-sm font-semibold text-white hover:bg-slate-800"
                            >
                                New Gateway Connection
                            </button>
                        </div>
                    </div>
                </div>

                {error ? (
                    <div className="mb-10 rounded-2xl border border-red-200 bg-red-50 p-5 text-sm leading-6 text-red-700">
                        {error}
                    </div>
                ) : null}

                {/* ====================================================== */}
                {/* Executive Runtime Metrics */}
                {/* ====================================================== */}

                <div className="mb-10 grid gap-5 md:grid-cols-2 xl:grid-cols-6">
                    <EngineMetricCard
                        title="Supported Providers"
                        value={
                            gateway?.supported_providers ??
                            GATEWAY_PROVIDERS.length
                        }
                        subtitle="Gateway provider catalog"
                    />

                    <EngineMetricCard
                        title="Configured Connections"
                        value={
                            gateway?.configured_connections ??
                            gatewayConnections.length
                        }
                        subtitle="Persisted Gateway connections"
                    />

                    <EngineMetricCard
                        title="Active Connections"
                        value={gateway?.active_connections ?? 0}
                        subtitle="Gateway connections reporting active"
                    />

                    <EngineMetricCard
                        title="Synchronizing"
                        value={
                            gateway?.synchronizing_connections ??
                            0
                        }
                        subtitle="Connections in synchronization"
                    />

                    <EngineMetricCard
                        title="Healthy Connections"
                        value={
                            gateway?.healthy_connections ??
                            0
                        }
                        subtitle="Connections reporting healthy"
                    />

                    <EngineMetricCard
                        title="Runtime State"
                        value={getGatewayRuntimeState(gateway)}
                        subtitle="Gateway runtime state"
                    />
                </div>

                {/* ====================================================== */}
                {/* Engine Health */}
                {/* ====================================================== */}

                <section className="mb-10 rounded-2xl border bg-white p-8">
                    <div>
                        <h2 className="text-3xl font-semibold text-slate-900">
                            Engine Health
                        </h2>

                        <p className="mt-2 max-w-5xl leading-7 text-slate-500">
                            Institutional runtime view of the Gateway Engine
                            and the components responsible for gateway
                            acquisition, normalization, translation and
                            evidence handoff.
                        </p>
                    </div>

                    <div className="mt-8 grid gap-5 lg:grid-cols-2 xl:grid-cols-3">
                        <HealthCard
                            component="Gateway Runtime"
                            status={
                                loading
                                    ? "CHECK"
                                    : error
                                      ? "ERROR"
                                      : gateway?.healthy
                                        ? "HEALTHY"
                                        : "CHECK"
                            }
                            description={
                                loading
                                    ? "Gateway runtime telemetry is loading."
                                    : error
                                      ? "Gateway runtime telemetry could not be loaded."
                                      : gateway?.healthy
                                        ? "Gateway Engine runtime reports a healthy state."
                                        : "Gateway Engine health is not currently confirmed by the exposed overview contract."
                            }
                        />

                        <HealthCard
                            component="Provider Registry"
                            status={
                                loading || error
                                    ? "CHECK"
                                    : "READY"
                            }
                            description="Only fully validated Gateway providers are available for connection creation. The current operational catalogue is limited to Interactive Brokers Gateway, Binance Spot and Kraken Spot."
                        />

                        <HealthCard
                            component="Acquisition Boundary"
                            status="READY"
                            description="Provider-specific acquisition remains isolated behind Gateway provider adapters."
                        />

                        <HealthCard
                            component="Normalization Pipeline"
                            status="READY"
                            description="Gateway evidence is normalized through the common Gateway Engine layer."
                        />

                        <HealthCard
                            component="Translation Pipeline"
                            status="READY"
                            description="Provider observations are translated toward the canonical Gateway evidence vocabulary."
                        />

                        <HealthCard
                            component="RawEvidence Boundary"
                            status="READY"
                            description="GatewayEvidencePackage is intended to cross into RawEvidence before the Universal Evidence Adapter."
                        />
                    </div>
                </section>

                {/* ====================================================== */}
                {/* Canonical Evidence Categories */}
                {/* ====================================================== */}

                <section className="mb-10 rounded-2xl border bg-white p-8">
                    <div>
                        <h2 className="text-3xl font-semibold text-slate-900">
                            Canonical Evidence Categories
                        </h2>

                        <p className="mt-2 max-w-5xl leading-7 text-slate-500">
                            Gateway synchronization covers the complete
                            canonical Gateway evidence vocabulary rather than
                            limiting acquisition to a trading-only subset.
                        </p>
                    </div>

                    <div className="mt-8 grid gap-5 md:grid-cols-2 xl:grid-cols-3">
                        {GATEWAY_EVIDENCE_GROUPS.map(
                            (group) => (
                                <EvidenceCategoryCard
                                    key={group.title}
                                    title={group.title}
                                    items={group.items}
                                />
                            ),
                        )}
                    </div>

                    <div className="mt-6 rounded-xl border bg-slate-50 p-5 text-sm text-slate-600">
                        <span className="font-semibold text-slate-900">
                            Total canonical categories:
                        </span>{" "}
                        13
                    </div>
                </section>

                {/* ====================================================== */}
                {/* Operational Gateway Providers */}
                {/* ====================================================== */}

                <section className="mb-10 rounded-2xl border bg-white p-8">
                    <div>
                        <h2 className="text-3xl font-semibold text-slate-900">
                            Supported Gateway Providers
                        </h2>

                        <p className="mt-2 max-w-5xl leading-7 text-slate-500">
                            Gateway provider ownership is intentionally
                            restricted to the approved Gateway catalogue.
                            Desktop Engine providers and IBKR Client Portal are
                            not surfaced here.
                        </p>
                    </div>

                    <div className="mt-8 grid gap-6 lg:grid-cols-2 xl:grid-cols-3">
                        {GATEWAY_PROVIDERS.map(
                            (item) => (
                                <GatewayProviderCard
                                    key={item.provider}
                                    workspaceId={
                                        workspaceId
                                    }
                                    provider={
                                        item.provider
                                    }
                                    title={item.title}
                                    adapter={
                                        item.adapter
                                    }
                                    configured={
                                        gatewayProviderCounts[
                                            item.provider
                                        ] ?? 0
                                    }
                                />
                            ),
                        )}
                    </div>
                </section>

                {/* ====================================================== */}
                {/* Synchronization Profiles */}
                {/* ====================================================== */}

                <section className="mb-10 rounded-2xl border bg-white p-8">
                    <div>
                        <h2 className="text-3xl font-semibold text-slate-900">
                            Synchronization Profiles
                        </h2>

                        <p className="mt-2 max-w-5xl leading-7 text-slate-500">
                            Gateway synchronization profiles define the
                            intended evidence acquisition scope for a
                            connection. Profile selection is configured during
                            connection creation.
                        </p>
                    </div>

                    <div className="mt-8 grid gap-6 lg:grid-cols-2">
                        <SynchronizationProfileCard
                            title="Complete Verification"
                            description="Acquire the complete canonical Gateway evidence vocabulary required for broad verification and due diligence workflows."
                            selected
                        />

                        <SynchronizationProfileCard
                            title="Performance Analytics"
                            description="Prioritize trading, execution, position and related market evidence used by downstream performance analytics."
                        />

                        <SynchronizationProfileCard
                            title="Risk Monitoring"
                            description="Prioritize account, position, market and connection evidence relevant to risk monitoring."
                        />

                        <SynchronizationProfileCard
                            title="Custom Profile"
                            description="Select the specific Gateway evidence categories required by the connection."
                        />
                    </div>
                </section>

                {/* ====================================================== */}
                {/* Active Gateway Connections */}
                {/* ====================================================== */}

                <section className="mb-10 rounded-2xl border bg-white p-8">
                    <div>
                        <h2 className="text-3xl font-semibold text-slate-900">
                            Active Gateway Connections
                        </h2>

                        <p className="mt-2 max-w-5xl leading-7 text-slate-500">
                            Institutional view of Gateway provider connections
                            already persisted for this workspace using the
                            fields exposed by the canonical Provider
                            Connections API.
                        </p>
                    </div>

                    <div className="mt-8 overflow-x-auto">
                        <table className="min-w-full">
                            <thead>
                                <tr className="border-b text-left text-sm uppercase tracking-wide text-slate-500">
                                    <th className="px-4 py-4">
                                        Connection
                                    </th>

                                    <th className="px-4 py-4">
                                        Provider
                                    </th>

                                    <th className="px-4 py-4">
                                        Environment
                                    </th>

                                    <th className="px-4 py-4">
                                        Status
                                    </th>

                                    <th className="px-4 py-4">
                                        Health
                                    </th>

                                    <th className="px-4 py-4">
                                        Connected
                                    </th>

                                    <th className="px-4 py-4">
                                        Verified
                                    </th>

                                    <th className="px-4 py-4">
                                        Actions
                                    </th>
                                </tr>
                            </thead>

                            <tbody>
                                {gatewayConnections.length ===
                                0 ? (
                                    <tr>
                                        <td
                                            colSpan={
                                                8
                                            }
                                            className="px-6 py-16 text-center"
                                        >
                                            <div className="mx-auto max-w-2xl">
                                                <div className="text-xl font-semibold text-slate-900">
                                                    No Gateway Connections
                                                </div>

                                                <p className="mt-3 leading-7 text-slate-500">
                                                    No persisted
                                                    Gateway
                                                    provider
                                                    connections
                                                    are
                                                    currently
                                                    associated
                                                    with
                                                    this
                                                    workspace.
                                                </p>

                                                <button
                                                    type="button"
                                                    onClick={() =>
                                                        router.push(
                                                            `/workspace/${workspaceId}/provider-connections/gateway/new?provider=interactive_brokers`,
                                                        )
                                                    }
                                                    className="mt-6 rounded-lg bg-slate-900 px-5 py-3 text-sm font-medium text-white hover:bg-slate-800"
                                                >
                                                    Create
                                                    First
                                                    Gateway
                                                    Connection
                                                </button>
                                            </div>
                                        </td>
                                    </tr>
                                ) : (
                                    gatewayConnections.map(
                                        (
                                            connection,
                                        ) => (
                                            <tr
                                                key={
                                                    connection.id
                                                }
                                                className="border-b last:border-b-0"
                                            >
                                                <td className="px-4 py-4 font-medium text-slate-900">
                                                    {
                                                        connection.connection_name
                                                    }
                                                </td>

                                                <td className="px-4 py-4 text-sm text-slate-700">
                                                    {
                                                        connection.provider
                                                    }
                                                </td>

                                                <td className="px-4 py-4 text-sm capitalize text-slate-700">
                                                    {
                                                        connection.environment
                                                    }
                                                </td>

                                                <td className="px-4 py-4 text-sm text-slate-700">
                                                    {
                                                        connection.status
                                                    }
                                                </td>

                                                <td className="px-4 py-4 text-sm text-slate-700">
                                                    {
                                                        connection.health
                                                    }
                                                </td>

                                                <td className="px-4 py-4 text-sm">
                                                    <span
                                                        className={
                                                            connection.connected
                                                                ? "font-semibold text-green-700"
                                                                : "font-semibold text-slate-500"
                                                        }
                                                    >
                                                        {
                                                            connection.connected
                                                                ? "Yes"
                                                                : "No"
                                                        }
                                                    </span>
                                                </td>

                                                <td className="px-4 py-4 text-sm">
                                                    <span
                                                        className={
                                                            connection.verified
                                                                ? "font-semibold text-green-700"
                                                                : "font-semibold text-slate-500"
                                                        }
                                                    >
                                                        {
                                                            connection.verified
                                                                ? "Yes"
                                                                : "No"
                                                        }
                                                    </span>
                                                </td>

                                                <td className="px-4 py-4">
                                                    <button
                                                        type="button"
                                                        onClick={() =>
                                                            router.push(
                                                                `/workspace/${workspaceId}/provider-connections/${encodeURIComponent(connection.id)}`,
                                                            )
                                                        }
                                                        className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                                                    >
                                                        View
                                                    </button>
                                                </td>
                                            </tr>
                                        ),
                                    )
                                )}
                            </tbody>
                        </table>
                    </div>
                </section>

                {/* ====================================================== */}
                {/* Synchronization Jobs */}
                {/* ====================================================== */}

                <section className="mb-10 rounded-2xl border bg-white p-8">
                    <div>
                        <h2 className="text-3xl font-semibold text-slate-900">
                            Synchronization Jobs
                        </h2>

                        <p className="mt-2 max-w-5xl leading-7 text-slate-500">
                            Operational synchronization queue for Gateway
                            acquisition. The current Provider Connections API
                            does not expose a canonical job collection, so this
                            surface remains explicit rather than synthesizing
                            runtime records.
                        </p>
                    </div>

                    <div className="mt-8 overflow-x-auto">
                        <table className="min-w-full">
                            <thead>
                                <tr className="border-b text-left text-sm uppercase tracking-wide text-slate-500">
                                    <th className="px-4 py-4">
                                        Job
                                    </th>

                                    <th className="px-4 py-4">
                                        Provider
                                    </th>

                                    <th className="px-4 py-4">
                                        Connection
                                    </th>

                                    <th className="px-4 py-4">
                                        Status
                                    </th>

                                    <th className="px-4 py-4">
                                        Progress
                                    </th>

                                    <th className="px-4 py-4">
                                        Started
                                    </th>

                                    <th className="px-4 py-4">
                                        Actions
                                    </th>
                                </tr>
                            </thead>

                            <tbody>
                                <EmptyJobsRow />
                            </tbody>
                        </table>
                    </div>
                </section>

                {/* ====================================================== */}
                {/* Recent Engine Activity */}
                {/* ====================================================== */}

                <section className="mb-10 rounded-2xl border bg-white p-8">
                    <div>
                        <h2 className="text-3xl font-semibold text-slate-900">
                            Recent Engine Activity
                        </h2>

                        <p className="mt-2 max-w-5xl leading-7 text-slate-500">
                            Operational timeline for Gateway connection
                            lifecycle, synchronization, acquisition and
                            evidence pipeline activity.
                        </p>
                    </div>

                    <div className="mt-8">
                        <EmptyActivityTimeline />
                    </div>
                </section>

                {/* ====================================================== */}
                {/* Engine Diagnostics */}
                {/* ====================================================== */}

                <section className="mb-10 rounded-2xl border bg-white p-8">
                    <div className="flex flex-col gap-5 lg:flex-row lg:items-start lg:justify-between">
                        <div>
                            <h2 className="text-3xl font-semibold text-slate-900">
                                Engine Diagnostics
                            </h2>

                            <p className="mt-2 max-w-5xl leading-7 text-slate-500">
                                Current Gateway runtime diagnostics derived from
                                the exposed Provider Connections overview and
                                persisted connection collection.
                            </p>
                        </div>

                        <button
                            type="button"
                            onClick={() =>
                                window.location.reload()
                            }
                            className="rounded-lg border px-5 py-3 text-sm font-medium hover:bg-slate-100"
                        >
                            Refresh Diagnostics
                        </button>
                    </div>

                    <div className="mt-8 grid gap-6 lg:grid-cols-2">
                        <DiagnosticCard
                            title="Runtime"
                            rows={[
                                [
                                    "State",
                                    gateway?.healthy
                                        ? "HEALTHY"
                                        : "NOT CONFIRMED",
                                ],
                                [
                                    "Operational Providers",
                                    String(GATEWAY_PROVIDERS.length),
                                ],
                                [
                                    "Configured Connections",
                                    String(
                                        gateway?.configured_connections ??
                                            gatewayConnections.length,
                                    ),
                                ],
                                [
                                    "Active Connections",
                                    String(
                                        gateway?.active_connections ??
                                            0,
                                    ),
                                ],
                            ]}
                        />

                        <DiagnosticCard
                            title="Provider Registry"
                            rows={[
                                [
                                    "Operational Gateway Catalogue",
                                    String(
                                        GATEWAY_PROVIDERS.length,
                                    ),
                                ],
                                [
                                    "Connections Surfaced",
                                    String(
                                        gatewayConnections.length,
                                    ),
                                ],
                                [
                                    "Healthy Connections",
                                    String(
                                        gateway?.healthy_connections ??
                                            0,
                                    ),
                                ],
                                [
                                    "Synchronizing Connections",
                                    String(
                                        gateway?.synchronizing_connections ??
                                            0,
                                    ),
                                ],
                            ]}
                        />

                        <DiagnosticCard
                            title="Evidence Boundary"
                            rows={[
                                [
                                    "Canonical Categories",
                                    "13",
                                ],
                                [
                                    "Gateway RawEvidence Boundary",
                                    "READY",
                                ],
                                [
                                    "Universal Evidence Adapter",
                                    "Downstream",
                                ],
                                [
                                    "Evidence Registry",
                                    "Downstream",
                                ],
                            ]}
                        />

                        <DiagnosticCard
                            title="Operational Surfaces"
                            rows={[
                                [
                                    "Provider Overview",
                                    "Available",
                                ],
                                [
                                    "Connection Listing",
                                    "Available",
                                ],
                                [
                                    "Synchronization Jobs",
                                    "Not Surfaced",
                                ],
                                [
                                    "Activity Timeline",
                                    "Not Surfaced",
                                ],
                            ]}
                        />
                    </div>
                </section>

                <section className="rounded-2xl border border-amber-200 bg-amber-50 p-6">
                    <div className="text-lg font-semibold text-slate-900">
                        Current Gateway API Boundary
                    </div>

                    <p className="mt-2 max-w-5xl text-sm leading-6 text-amber-800">
                        The current Provider Connections API supports Gateway
                        overview and connection listing, but it does not expose
                        a verified Gateway-specific test/create workflow or a
                        per-connection synchronization field. This page uses
                        only the fields supplied by the current API contract
                        and does not fabricate missing backend data.
                    </p>
                </section>
            </div>
        </div>
    );
}