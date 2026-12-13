"use client";

import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";

import Navbar from "../../../../../components/Navbar";

import {
    getEvidenceAcquisitionOverview,
    getProviderConnections,
    synchronizeProviderConnection,
    verifyProviderConnection,
    downloadDesktopBridge,
    type EvidenceAcquisitionOverview,
    type ProviderConnectionRecord,
} from "../../../../../lib/api";

export default function DesktopTradingEnginePage() {

    const router = useRouter();

    const params = useParams<{ workspaceId: string }>();
    const workspaceId = Number(params.workspaceId);

    const [overview, setOverview] =
        useState<EvidenceAcquisitionOverview | null>(null);

    const [loading, setLoading] =
        useState(true);

    const [error, setError] =
        useState<string | null>(null);

    const [connections, setConnections] =
        useState<ProviderConnectionRecord[]>([]);

    const [downloadingBridgeConnectionId, setDownloadingBridgeConnectionId] =
        useState<string | null>(null);

    const [verifyingConnectionId, setVerifyingConnectionId] =
        useState<string | null>(null);

    const [synchronizingConnectionId, setSynchronizingConnectionId] =
        useState<string | null>(null);

    const [selectedSynchronizationProfile, setSelectedSynchronizationProfile] =
        useState("complete_verification");

    useEffect(() => {

        let mounted = true;

        async function loadOverview() {

            try {

                setLoading(true);

                const [data, providerConnections] =
                    await Promise.all([
                        getEvidenceAcquisitionOverview(
                            workspaceId,
                        ),
                        getProviderConnections(
                            workspaceId,
                        ),
                    ]);

                if (mounted) {

                    setOverview(data);

                    setConnections(
                        providerConnections.filter(
                            (connection) =>
                                connection.engine ===
                                    "desktop_trading_engine" ||
                                connection.engine === "desktop",
                        ),
                    );

                    setError(null);

                }

            } catch (err) {

                if (mounted) {

                    setError(

                        err instanceof Error
                            ? err.message
                            : "Unable to load Desktop Runtime.",

                    );

                }

            } finally {

                if (mounted) {

                    setLoading(false);

                }

            }

        }

        loadOverview();

        return () => {

            mounted = false;

        };

    }, [workspaceId]);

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

                    <div className="mt-3 flex items-center justify-between">

                        <div>

                            <h1 className="text-5xl font-bold text-slate-900">

                                Desktop Trading Engine

                            </h1>

                            <p className="mt-5 max-w-5xl text-slate-600 leading-8">

                                Canonical evidence acquisition engine responsible
                                for synchronizing institutional desktop trading
                                evidence from supported trading platforms into
                                the Trading Truth Layer Evidence Acquisition
                                Runtime. The engine provides a unified
                                synchronization pipeline for desktop trading
                                providers while exposing a single canonical
                                evidence model to the remainder of the
                                Trading Truth Layer platform.

                            </p>

                        </div>

                        <div className="rounded-2xl border bg-white px-8 py-6 shadow-sm">

                            <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">

                                Runtime Status

                            </div>

                            <div className="mt-4 flex items-center gap-3">

                                <div
                                    className={`h-3 w-3 rounded-full animate-pulse ${
                                        loading
                                            ? "bg-amber-500"
                                            : error
                                            ? "bg-red-500"
                                            : "bg-green-500"
                                    }`}
                                />

                                <span className="text-lg font-semibold text-slate-900">

                                    {loading
                                        ? "Loading..."
                                        : error
                                        ? "Unavailable"
                                        : overview?.runtime.state ?? "Unknown"}

                                </span>

                            </div>

                            <div className="mt-3 text-sm text-slate-500">

                                {loading
                                    ? "Loading runtime telemetry..."
                                    : error
                                    ? error
                                    : "Runtime telemetry synchronized."}

                            </div>

                        </div>

                    </div>

                </div>

                {/* ====================================================== */}
                {/* Executive Runtime Metrics */}
                {/* ====================================================== */}

                <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-6 mb-10">
                    <EngineMetricCard
                        title="Provider Identities"
                        value={String(new Set((overview?.provider_definitions ?? [])
                            .filter((item) => ["desktop", "desktop_trading", "desktop_trading_engine"].includes(item.engine.toLowerCase()))
                            .map((item) => item.name.toLowerCase())).size || new Set(connections.map((item) => item.provider.toLowerCase())).size)}
                        subtitle="Registered or persisted Desktop providers"
                    />
                    <EngineMetricCard
                        title="Configured Connections"
                        value={String(overview?.engines.desktop.configured_connections ?? connections.length)}
                        subtitle="Persisted Desktop connection records"
                    />
                    <EngineMetricCard
                        title="Healthy Connections"
                        value={String(overview?.engines.desktop.healthy_connections ?? connections.filter((item) => item.health.toLowerCase() === "healthy").length)}
                        subtitle="Connection instances reporting healthy"
                    />
                    <EngineMetricCard
                        title="Verified Connections"
                        value={String(overview?.engines.desktop.verified_connections ?? connections.filter((item) => item.verified).length)}
                        subtitle="Connection instances with recorded verification"
                    />
                    <EngineMetricCard
                        title="Synchronizing"
                        value={String(overview?.engines.desktop.synchronizing_connections ?? 0)}
                        subtitle="Desktop connection instances in synchronization"
                    />
                    <EngineMetricCard
                        title="Runtime State"
                        value={overview?.runtime.state ?? "Not reported"}
                        subtitle="Evidence Acquisition runtime process state"
                    />
                </div>

                {/* ====================================================== */}
                {/* Engine Health */}
                {/* ====================================================== */}

                <div className="rounded-2xl border bg-white p-8 mb-10">

                    <div className="flex items-center justify-between">

                        <div>

                            <h2 className="text-3xl font-semibold">

                                Engine Health

                            </h2>

                            <p className="mt-2 text-slate-500">

                                Institutional runtime health of the Desktop
                                Trading Engine and its core operational
                                components responsible for evidence
                                acquisition.

                            </p>

                        </div>

                    </div>

                    <div className="mt-8 grid gap-5 lg:grid-cols-2 xl:grid-cols-3">

                        <HealthCard
                            component="Runtime"
                            status="READY"
                            description="Evidence Acquisition Runtime is operational."
                        />

                        <HealthCard
                            component="Provider Registry"
                            status="READY"
                            description="Desktop provider catalog successfully loaded."
                        />

                        <HealthCard
                            component="Connector Factory"
                            status="READY"
                            description="Connector construction infrastructure available."
                        />

                        <HealthCard
                            component="Synchronization Pipeline"
                            status="READY"
                            description="Synchronization pipeline ready for acquisition."
                        />

                        <HealthCard
                            component="Translation Pipeline"
                            status="READY"
                            description="Canonical evidence translation pipeline operational."
                        />

                        <HealthCard
                            component="Evidence Pipeline"
                            status="READY"
                            description="Canonical evidence publication pipeline available."
                        />

                    </div>

                </div>

                                {/* ====================================================== */}
                {/* Evidence Categories */}
                {/* ====================================================== */}

                <div className="rounded-2xl border bg-white p-8 mb-10">

                    <div className="flex items-center justify-between">

                        <div>

                            <h2 className="text-3xl font-semibold">

                                Canonical Evidence Categories

                            </h2>

                            <p className="mt-2 max-w-4xl text-slate-500">

                                The Desktop Trading Engine synchronizes a
                                standardized set of institutional evidence
                                categories from supported desktop trading
                                platforms. Every provider is translated into
                                these canonical evidence models before entering
                                the Trading Truth Layer Evidence Acquisition
                                Runtime.

                            </p>

                        </div>

                    </div>

                    <div className="mt-8 grid gap-5 md:grid-cols-2 xl:grid-cols-4">

                        <EvidenceCategoryCard
                            title="Trading Evidence"
                            items={[
                                "Trades",
                                "Orders",
                                "Deals",
                                "Positions",
                            ]}
                        />

                        <EvidenceCategoryCard
                            title="Account Evidence"
                            items={[
                                "Account",
                                "Balance",
                                "Equity",
                                "Margin",
                            ]}
                        />

                        <EvidenceCategoryCard
                            title="Infrastructure Evidence"
                            items={[
                                "Broker",
                                "Server",
                                "Terminal",
                                "User",
                            ]}
                        />

                        <EvidenceCategoryCard
                            title="Market Evidence"
                            items={[
                                "Symbols",
                                "Prices",
                                "Activity",
                                "History",
                            ]}
                        />

                    </div>

                </div>

                {/* ====================================================== */}
                {/* Operational Desktop Providers */}
                {/* ====================================================== */}

                <div className="rounded-2xl border bg-white p-8 mb-10">

                    <div className="flex items-center justify-between">

                        <div>

                            <h2 className="text-3xl font-semibold">

                                Supported Desktop Providers

                            </h2>

                            <p className="mt-2 max-w-4xl text-slate-500">

                                Only fully validated desktop providers are available for connection
                                creation. Each operational provider has completed the
                                connection, acquisition and canonical evidence validation
                                required for the current TTL release.

                            </p>

                        </div>

                    </div>

                    <div className="mt-8 grid gap-8 md:grid-cols-2 2xl:grid-cols-3">

                        <DesktopProviderCard
                            workspaceId={workspaceId}
                            provider="MetaTrader 5"
                            adapter="MT5 Adapter"
                            status="OPERATIONAL"
                        />

                        <DesktopProviderCard
                            workspaceId={workspaceId}
                            provider="MetaTrader 4"
                            adapter="MT4 Adapter"
                            status="OPERATIONAL"
                        />

                        <DesktopProviderCard
                            workspaceId={workspaceId}
                            provider="cTrader"
                            adapter="cTrader Adapter"
                            status="OPERATIONAL"
                        />

                        <DesktopProviderCard
                            workspaceId={workspaceId}
                            provider="NinjaTrader"
                            adapter="NinjaTrader Adapter"
                            status="OPERATIONAL"
                        />

                        <DesktopProviderCard
                            workspaceId={workspaceId}
                            provider="MotiveWave"
                            adapter="MotiveWave Adapter"
                            status="OPERATIONAL"
                        />

                        <DesktopProviderCard
                            workspaceId={workspaceId}
                            provider="Sierra Chart"
                            adapter="Sierra Chart Adapter"
                            status="OPERATIONAL"
                        />

                    </div>

                </div>

                {/* ====================================================== */}
                {/* Synchronization Profiles */}
                {/* ====================================================== */}

                <div className="rounded-2xl border bg-white p-8 mb-10">

                    <div className="flex items-center justify-between">

                        <div>

                            <h2 className="text-3xl font-semibold">

                                Synchronization Profiles

                            </h2>

                            <p className="mt-2 max-w-5xl text-slate-500">

                                Define which categories of canonical evidence will be
                                synchronized when creating a provider connection.
                                Profiles standardize evidence acquisition across all
                                supported desktop trading platforms.

                            </p>

                        </div>

                    </div>

                    <div className="mt-8 grid gap-4 lg:grid-cols-2">
                        <SynchronizationProfileCard
                            profile="complete_verification"
                            title="Complete Verification"
                            description="Acquire every canonical evidence category required for institutional verification."
                            selected={selectedSynchronizationProfile === "complete_verification"}
                            onSelect={setSelectedSynchronizationProfile}
                        />
                        <SynchronizationProfileCard
                            profile="performance_analytics"
                            title="Performance Analytics"
                            description="Acquire trading, execution and account-performance evidence."
                            selected={selectedSynchronizationProfile === "performance_analytics"}
                            onSelect={setSelectedSynchronizationProfile}
                        />
                        <SynchronizationProfileCard
                            profile="risk_monitoring"
                            title="Risk Monitoring"
                            description="Acquire balance, equity, margin and exposure evidence."
                            selected={selectedSynchronizationProfile === "risk_monitoring"}
                            onSelect={setSelectedSynchronizationProfile}
                        />
                        <SynchronizationProfileCard
                            profile="custom"
                            title="Custom Profile"
                            description="Open the creation form to choose individual evidence categories."
                            selected={selectedSynchronizationProfile === "custom"}
                            onSelect={setSelectedSynchronizationProfile}
                        />
                    </div>
                    <div className="mt-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
                        <div>
                            <p className="text-xs font-semibold text-slate-900">Selected profile</p>
                            <p className="mt-1 text-xs text-slate-500">{selectedSynchronizationProfile.replace(/_/g, " ")}</p>
                        </div>
                        <button
                            type="button"
                            onClick={() => router.push(
                                `/workspace/${workspaceId}/provider-connections/desktop/new?provider=MetaTrader%205&synchronization_profile=${encodeURIComponent(selectedSynchronizationProfile)}`,
                            )}
                            className="rounded-lg bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
                        >
                            Create connection with this profile
                        </button>
                    </div>

                </div>

                {/* ====================================================== */}
                {/* Active Desktop Connections */}
                {/* ====================================================== */}

                <div className="rounded-2xl border bg-white p-8 mb-10">

                    <div className="flex items-center justify-between">

                        <div>

                            <h2 className="text-3xl font-semibold">

                                Active Desktop Connections

                            </h2>

                            <p className="mt-2 max-w-4xl text-slate-500">

                                Institutional view of configured desktop
                                provider connections participating in the
                                Evidence Acquisition Runtime.

                            </p>

                        </div>

                    </div>

                    <div className="mt-8 overflow-x-auto">

                        <table className="min-w-[1250px] w-full">

                            <thead>

                                <tr className="border-b text-left text-sm uppercase tracking-wide text-slate-500">

                                    <th className="px-4 py-4">
                                        Connection
                                    </th>

                                    <th className="px-4 py-4">
                                        Provider
                                    </th>

                                    <th className="px-4 py-4">
                                        Account
                                    </th>

                                    <th className="px-4 py-4">
                                        Environment
                                    </th>

                                    <th className="px-4 py-4">
                                        Status
                                    </th>

                                    <th className="px-4 py-4">
                                        Synchronization
                                    </th>

                                    <th className="px-4 py-4">
                                        Actions
                                    </th>

                                </tr>

                            </thead>

                            <tbody>

                                {connections.length === 0 ? (
                                    <EmptyDesktopConnectionRow />
                                ) : (
                                    connections.map((connection) => (
                                        <DesktopConnectionRow
                                            key={connection.id}
                                            workspaceId={workspaceId}
                                            connection={connection}
                                            downloadingBridgeConnectionId={
                                                downloadingBridgeConnectionId
                                            }
                                            verifyingConnectionId={
                                                verifyingConnectionId
                                            }
                                            synchronizingConnectionId={
                                                synchronizingConnectionId
                                            }
                                            onDownloadBridge={async (target) => {
                                                try {
                                                    setDownloadingBridgeConnectionId(
                                                        target.id,
                                                    );

                                                    await downloadDesktopBridge(
                                                        workspaceId,
                                                        target.id,
                                                    );
                                                } catch (err) {
                                                    console.error(err);

                                                    window.alert(
                                                        err instanceof Error
                                                            ? err.message
                                                            : "Unable to download the MT4 Bridge.",
                                                    );
                                                } finally {
                                                    setDownloadingBridgeConnectionId(
                                                        null,
                                                    );
                                                }
                                            }}
                                            onVerify={async (target) => {
                                                try {
                                                    setVerifyingConnectionId(
                                                        target.id,
                                                    );

                                                    const result =
                                                        await verifyProviderConnection(
                                                            workspaceId,
                                                            target.id,
                                                        );

                                                    const updatedConnections =
                                                        await getProviderConnections(
                                                            workspaceId,
                                                        );

                                                    setConnections(
                                                        updatedConnections.filter(
                                                            (item) =>
                                                                item.engine ===
                                                                    "desktop_trading_engine" ||
                                                                item.engine ===
                                                                    "desktop",
                                                        ),
                                                    );

                                                    window.alert(
                                                        result.verified
                                                            ? `Verification successful for ${target.connection_name}.`
                                                            : `Verification failed for ${target.connection_name}.`,
                                                    );
                                                } catch (err) {
                                                    console.error(err);

                                                    window.alert(
                                                        err instanceof Error
                                                            ? err.message
                                                            : `Unable to verify ${target.connection_name}.`,
                                                    );
                                                } finally {
                                                    setVerifyingConnectionId(
                                                        null,
                                                    );
                                                }
                                            }}
                                            onSynchronize={async (target) => {
                                                try {
                                                    setSynchronizingConnectionId(
                                                        target.id,
                                                    );

                                                    await synchronizeProviderConnection(
                                                        workspaceId,
                                                        target.id,
                                                    );

                                                    const updatedConnections =
                                                        await getProviderConnections(
                                                            workspaceId,
                                                        );

                                                    setConnections(
                                                        updatedConnections.filter(
                                                            (item) =>
                                                                item.engine ===
                                                                    "desktop_trading_engine" ||
                                                                item.engine ===
                                                                    "desktop",
                                                        ),
                                                    );

                                                    const openTradingRecords =
                                                        window.confirm(
                                                            `Synchronization started for ${target.connection_name}.\n\nOpen Trading Records to monitor the synchronized evidence?`,
                                                        );

                                                    if (
                                                        openTradingRecords
                                                    ) {
                                                        router.push(
                                                            `/workspace/${workspaceId}/trading-records`,
                                                        );
                                                    }
                                                } catch (err) {
                                                    console.error(err);

                                                    window.alert(
                                                        err instanceof Error
                                                            ? err.message
                                                            : `Unable to start synchronization for ${target.connection_name}.`,
                                                    );
                                                } finally {
                                                    setSynchronizingConnectionId(
                                                        null,
                                                    );
                                                }
                                            }}
                                            onRefresh={async () => {
                                                try {
                                                    const [
                                                        updatedOverview,
                                                        updatedConnections,
                                                    ] =
                                                        await Promise.all([
                                                            getEvidenceAcquisitionOverview(
                                                                workspaceId,
                                                            ),
                                                            getProviderConnections(
                                                                workspaceId,
                                                            ),
                                                        ]);

                                                    setOverview(
                                                        updatedOverview,
                                                    );

                                                    setConnections(
                                                        updatedConnections.filter(
                                                            (item) =>
                                                                item.engine ===
                                                                    "desktop_trading_engine" ||
                                                                item.engine ===
                                                                    "desktop",
                                                        ),
                                                    );
                                                } catch (err) {
                                                    console.error(err);
                                                }
                                            }}
                                        />
                                    ))
                                )}

                            </tbody>

                        </table>

                    </div>

                </div>

                {/* ====================================================== */}
                {/* Synchronization Jobs */}
                {/* ====================================================== */}

                <div className="rounded-2xl border bg-white p-8 mb-10">

                    <div className="flex items-center justify-between">

                        <div>

                            <h2 className="text-3xl font-semibold">

                                Synchronization Jobs

                            </h2>

                            <p className="mt-2 max-w-4xl text-slate-500">

                                Operational synchronization queue executed by the
                                Desktop Trading Engine. Every acquisition session is
                                tracked from scheduling through evidence publication.

                            </p>

                        </div>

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

                                <EmptySynchronizationRow />

                            </tbody>

                        </table>

                    </div>

                </div>

                {/* ====================================================== */}
                {/* Recent Engine Activity */}
                {/* ====================================================== */}

                <div className="rounded-2xl border bg-white p-8 mb-10">

                    <div className="flex items-center justify-between">

                        <div>

                            <h2 className="text-3xl font-semibold">

                                Recent Engine Activity

                            </h2>

                            <p className="mt-2 max-w-4xl text-slate-500">

                                Institutional operational timeline showing
                                connection lifecycle events, synchronization
                                execution, evidence acquisition and runtime
                                activities performed by the Desktop Trading
                                Engine.

                            </p>

                        </div>

                    </div>

                    <div className="mt-8">

                        <EmptyActivityTimeline />

                    </div>

                </div>

                {/* ====================================================== */}
                {/* Engine Diagnostics */}
                {/* ====================================================== */}

                <div className="rounded-2xl border bg-white p-8 mb-10">

                    <div className="flex items-center justify-between">

                        <div>

                            <h2 className="text-3xl font-semibold">

                                Engine Diagnostics

                            </h2>

                            <p className="mt-2 max-w-5xl text-slate-500">

                                Institutional runtime diagnostics exposing the
                                operational state of the Desktop Trading Engine,
                                connector infrastructure, provider registry and
                                synchronization pipeline.

                            </p>

                        </div>

                        <button
                            type="button"
                            onClick={() => window.location.reload()}
                            className="rounded-lg border px-5 py-3 text-sm font-medium hover:bg-slate-100"
                        >

                            Refresh Diagnostics

                        </button>

                    </div>

                    <div className="mt-8 grid gap-6 lg:grid-cols-2">

                        <DiagnosticCard
                            title="Desktop Runtime"
                            rows={[
                                ["Runtime State", overview?.runtime.state ?? "Not reported"],
                                ["Engine Registered", overview?.engines.desktop.registered ? "Yes" : "No / not reported"],
                                ["Engine Healthy", overview?.engines.desktop.healthy ? "Yes" : "Not confirmed"],
                                ["Engine Entitled", overview?.engines.desktop.entitled ? "Yes" : "No"],
                            ]}
                        />

                        <DiagnosticCard
                            title="Desktop Provider Registry"
                            rows={[
                                ["Provider Definitions", String((overview?.provider_definitions ?? []).filter((item) => ["desktop", "desktop_trading", "desktop_trading_engine"].includes(item.engine.toLowerCase())).length)],
                                ["Persisted Connections", String(connections.length)],
                                ["Healthy Connections", String(overview?.engines.desktop.healthy_connections ?? 0)],
                                ["Failed Connections", String(overview?.engines.desktop.failed_connections ?? 0)],
                            ]}
                        />

                        <DiagnosticCard
                            title="Connection Verification"
                            rows={[
                                ["Verified Connections", String(overview?.engines.desktop.verified_connections ?? 0)],
                                ["Connected Connections", String(overview?.engines.desktop.connected_connections ?? 0)],
                                ["Configured Connections", String(overview?.engines.desktop.configured_connections ?? 0)],
                                ["Synchronizing Connections", String(overview?.engines.desktop.synchronizing_connections ?? 0)],
                            ]}
                        />

                        <DiagnosticCard
                            title="Evidence Footprint"
                            rows={[
                                ["Evidence Packages", String(overview?.engines.desktop.evidence_packages ?? 0)],
                                ["Workspace Evidence Packages", String(overview?.summary.evidence_packages ?? 0)],
                                ["Synchronization Attempts", String(overview?.summary.synchronization_count ?? 0)],
                                ["Successful Synchronizations", String(overview?.summary.successful_synchronizations ?? 0)],
                            ]}
                        />

                    </div>

                </div>

            </div>

        </div>

    );

}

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

            <div className="mt-3 text-4xl font-bold text-slate-900">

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

    const healthy = status === "READY";

    return (

        <div className="rounded-2xl border bg-slate-50 p-6">

            <div className="flex items-center justify-between">

                <div>

                    <div className="text-lg font-semibold text-slate-900">

                        {component}

                    </div>

                </div>

                <div
                    className={`rounded-full px-3 py-1 text-xs font-semibold ${
                        healthy
                            ? "bg-green-100 text-green-700"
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
    items: string[];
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

function DesktopProviderCard({

    workspaceId,

    provider,

    adapter,

    status,

}: {

    workspaceId: number;

    provider: string;

    adapter: string;

    status: string;

}) {

    const router = useRouter();

    function handleCreateConnection() {

        router.push(

            `/workspace/${workspaceId}/provider-connections/desktop/new?provider=${encodeURIComponent(provider)}`,

        );

    }

    return (

        <div className="rounded-2xl border bg-slate-50 p-6">

            <div className="flex items-center justify-between">

                <div>

                    <div className="text-xl font-semibold text-slate-900">

                        {provider}

                    </div>

                    <div className="mt-2 text-sm text-slate-500">

                        {adapter}

                    </div>

                </div>

                <div className="rounded-full bg-green-100 px-3 py-1 text-xs font-semibold text-green-700">

                    {status}

                </div>

            </div>

            <div className="mt-6 text-sm leading-6 text-slate-600">

                Synchronize canonical desktop trading evidence including
                trades, orders, positions, account information and market
                activity through the Desktop Trading Engine.

            </div>

            <button

                onClick={handleCreateConnection}

                className="mt-6 w-full rounded-lg bg-slate-900 px-4 py-3 text-sm font-medium text-white transition hover:bg-slate-800"

            >

                Create Connection

            </button>

        </div>

    );

}

function DesktopConnectionRow({
    workspaceId,
    connection,
    downloadingBridgeConnectionId,
    verifyingConnectionId,
    synchronizingConnectionId,
    onDownloadBridge,
    onVerify,
    onSynchronize,
    onRefresh,
}: {
    workspaceId: number;
    connection: ProviderConnectionRecord;
    downloadingBridgeConnectionId: string | null;
    verifyingConnectionId: string | null;
    synchronizingConnectionId: string | null;
    onDownloadBridge: (
        connection: ProviderConnectionRecord,
    ) => Promise<void>;
    onVerify: (
        connection: ProviderConnectionRecord,
    ) => Promise<void>;
    onSynchronize: (
        connection: ProviderConnectionRecord,
    ) => Promise<void>;
    onRefresh: () => Promise<void>;
}) {
    const router = useRouter();

    const providerKey = connection.provider
        .trim()
        .toLowerCase();

    const isMT4 =
        providerKey === "metatrader 4" ||
        providerKey === "mt4";

    const isLocalBridgeProvider =
        providerKey === "ninjatrader" ||
        providerKey === "sierra chart" ||
        providerKey === "sierrachart" ||
        providerKey === "multicharts";

    const bridgeRequired =
        Boolean(
            (connection as ProviderConnectionRecord & { bridge_required?: boolean }).bridge_required,
        ) || isMT4 || isLocalBridgeProvider;

    const isDownloading =
        downloadingBridgeConnectionId === connection.id;

    const isVerifying =
        verifyingConnectionId === connection.id;

    const isSynchronizing =
        synchronizingConnectionId === connection.id ||
        connection.status === "synchronizing";

    const statusLabel =
        connection.status === "waiting_for_bridge"
            ? "Waiting for Bridge"
            : connection.status === "synchronizing"
              ? "Synchronizing"
              : connection.status === "failed"
                ? "Failed"
                : connection.verified
                  ? "Verified"
                  : connection.connected
                    ? "Connected"
                    : "Disconnected";

    const statusClass =
        connection.status === "waiting_for_bridge"
            ? "bg-amber-100 text-amber-800"
            : connection.status === "failed"
              ? "bg-red-100 text-red-700"
              : connection.verified
                ? "bg-green-100 text-green-700"
                : connection.connected
                  ? "bg-slate-100 text-slate-700"
                  : "bg-slate-100 text-slate-700";

    return (
        <tr className="border-b last:border-0 hover:bg-slate-50/70">
            <td className="px-4 py-5 align-middle">
                <div className="font-semibold text-slate-900">
                    {connection.connection_name}
                </div>

                <div className="mt-1 text-xs text-slate-500">
                    {connection.id}
                </div>
            </td>

            <td className="px-4 py-5 align-middle">
                <div className="font-medium text-slate-900">
                    {connection.provider}
                </div>
            </td>

            <td className="px-4 py-5 align-middle">
                <span className="text-sm text-slate-500">
                    Not captured
                </span>
            </td>

            <td className="px-4 py-5 align-middle">
                <span className="capitalize text-sm text-slate-700">
                    {connection.environment || "Not captured"}
                </span>
            </td>

            <td className="px-4 py-5 align-middle">
                <span
                    className={`inline-flex rounded-full px-3 py-1 text-xs font-semibold ${statusClass}`}
                >
                    {statusLabel}
                </span>
            </td>

            <td className="px-4 py-5 align-middle">
                <span className="text-sm text-slate-500">
                    Managed by Desktop Engine
                </span>
            </td>

            <td className="px-4 py-5 align-middle">
                <div className="flex flex-wrap items-center gap-2">
                    <button
                        type="button"
                        className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                        onClick={() =>
                            router.push(
                                `/workspace/${workspaceId}/provider-connections/${encodeURIComponent(
                                    connection.id,
                                )}`,
                            )
                        }
                    >
                        View
                    </button>

                    {isMT4 ? (
                        <button
                            type="button"
                            className="rounded-lg border border-emerald-600 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-700 hover:bg-emerald-100 disabled:cursor-not-allowed disabled:opacity-50"
                            onClick={() => onDownloadBridge(connection)}
                            disabled={
                                isDownloading ||
                                isVerifying ||
                                isSynchronizing
                            }
                        >
                            {isDownloading
                                ? "Downloading..."
                                : "Download Bridge"}
                        </button>
                    ) : null}

                    {isLocalBridgeProvider ? (
                        <span
                            className={`inline-flex items-center rounded-lg border px-3 py-2 text-xs font-semibold ${
                                connection.verified
                                    ? "border-emerald-300 bg-emerald-50 text-emerald-700"
                                    : connection.status === "waiting_for_bridge"
                                      ? "border-amber-300 bg-amber-50 text-amber-800"
                                      : "border-slate-300 bg-slate-50 text-slate-700"
                            }`}
                            title={
                                connection.verified
                                    ? "The existing local provider bridge was verified successfully."
                                    : "Uses the provider's existing local TTL bridge. No bridge download is required."
                            }
                        >
                            {connection.verified
                                ? "Local Bridge Connected"
                                : connection.status === "waiting_for_bridge"
                                  ? "Waiting for Local Bridge"
                                  : "Local Bridge"}
                        </span>
                    ) : null}

                    <button
                        type="button"
                        className="rounded-lg border border-blue-600 px-3 py-2 text-xs font-semibold text-blue-700 hover:bg-blue-50 disabled:cursor-not-allowed disabled:opacity-50"
                        onClick={() => onVerify(connection)}
                        disabled={
                            isVerifying ||
                            isDownloading ||
                            isSynchronizing
                        }
                        title={
                            bridgeRequired
                                ? "Check the existing provider local bridge and run the canonical connection verification gates."
                                : undefined
                        }
                    >
                        {isVerifying
                            ? "Verifying..."
                            : connection.verified
                              ? "Re-verify"
                              : bridgeRequired
                              ? "Verify Bridge"
                              : "Verify"}
                    </button>

                    <button
                        type="button"
                        className="rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
                        onClick={() => onSynchronize(connection)}
                        disabled={
                            isSynchronizing ||
                            isDownloading ||
                            isVerifying ||
                            !connection.verified
                        }
                        title={
                            !connection.verified
                                ? "Verification is required before synchronization."
                                : undefined
                        }
                    >
                        {isSynchronizing
                            ? "Synchronizing..."
                            : "Synchronize"}
                    </button>

                    <button
                        type="button"
                        className="rounded-lg border px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
                        onClick={onRefresh}
                        disabled={
                            isDownloading ||
                            isVerifying ||
                            isSynchronizing
                        }
                    >
                        Refresh
                    </button>
                </div>
            </td>
        </tr>
    );
}

function EmptyDesktopConnectionRow() {

    return (

        <tr>

            <td
                colSpan={7}
                className="px-6 py-16 text-center"
            >

                <div className="mx-auto max-w-2xl">

                    <div className="text-xl font-semibold text-slate-900">

                        No Desktop Connections

                    </div>

                    <p className="mt-3 text-slate-500 leading-7">

                        No desktop trading platforms have been connected to
                        this workspace.

                        Create your first authenticated provider connection
                        above to begin synchronizing canonical desktop
                        trading evidence into the Trading Truth Layer
                        Evidence Acquisition Runtime.

                    </p>

                </div>

            </td>

        </tr>

    );

}

function SynchronizationProfileCard({
    profile,
    title,
    description,
    selected = false,
    onSelect,
}: {
    profile: string;
    title: string;
    description: string;
    selected?: boolean;
    onSelect: (profile: string) => void;
}) {

    return (

        <div
            className={`rounded-2xl border p-6 transition ${
                selected
                    ? "border-slate-900 bg-slate-100"
                    : "bg-slate-50"
            }`}
        >

            <div className="flex items-center justify-between">

                <div>

                    <div className="text-xl font-semibold">

                        {title}

                    </div>

                    <div className="mt-3 text-sm leading-6 text-slate-600">

                        {description}

                    </div>

                </div>

                <button
                    type="button"
                    aria-pressed={selected}
                    onClick={() => onSelect(profile)}
                    className={`rounded-lg px-4 py-2 text-sm font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 ${
                        selected
                            ? "bg-slate-900 text-white"
                            : "border bg-white hover:bg-slate-100"
                    }`}
                >

                    {selected ? "Selected" : "Select"}

                </button>

            </div>

        </div>

    );

}

function EmptySynchronizationRow() {

    return (

        <tr>

            <td
                colSpan={7}
                className="px-6 py-16 text-center"
            >

                <div className="mx-auto max-w-2xl">

                    <div className="text-xl font-semibold text-slate-900">

                        No Synchronization Jobs

                    </div>

                    <p className="mt-3 text-slate-500 leading-7">

                        No synchronization sessions have been executed by
                        the Desktop Trading Engine.

                        Create a provider connection and begin evidence
                        acquisition to monitor synchronization activity.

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

                No Engine Activity

            </div>

            <p className="mt-4 max-w-3xl mx-auto text-slate-500 leading-7">

                The Desktop Trading Engine has not yet processed any
                provider connection events, synchronization requests,
                evidence acquisition sessions or runtime operations.

                Engine activity will automatically appear once provider
                connections begin operating.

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
                        className="flex items-center justify-between border-b pb-3 last:border-0 last:pb-0"
                    >

                        <span className="text-sm text-slate-500">

                            {label}

                        </span>

                        <span className="font-medium text-slate-900">

                            {value}

                        </span>

                    </div>

                ))}

            </div>

        </div>

    );

}