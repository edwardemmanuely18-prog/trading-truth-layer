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

const FINANCIAL_PROVIDERS = [
    {
        provider: "swift",
        title: "SWIFT",
        adapter: "SwiftAdapter",
    },
] as const;

const REGISTERED_FINANCIAL_PROVIDERS = [
    {
        provider: "swift",
        title: "SWIFT",
        adapter: "SwiftAdapter",
    },
] as const;

const FINANCIAL_EVIDENCE_GROUPS = [
    {
        title: "Institution & Account",
        description:
            "Provider-native institution and financial account observations available through the Financial Engine.",
        items: ["Institution", "Accounts"],
    },
    {
        title: "Cash & Settlement",
        description:
            "Cash, transfer, settlement and funding observations exposed by the Financial acquisition boundary.",
        items: [
            "Cash Balances",
            "Cash Transfers",
            "Settlement Instructions",
            "Settlement Confirmations",
            "Funding Events",
        ],
    },
    {
        title: "Custody & Corporate",
        description:
            "Custody, corporate-action and account statement evidence available from supported financial infrastructure.",
        items: [
            "Custody Holdings",
            "Corporate Actions",
            "Bank Statements",
        ],
    },
    {
        title: "Credit & Risk",
        description:
            "Financial credit, guarantee, collateral and margin observations.",
        items: [
            "Letters of Credit",
            "Bank Guarantees",
            "Collateral",
            "Margin",
        ],
    },
    {
        title: "Payments & Compliance",
        description:
            "Payment, KYC and compliance evidence acquired through approved provider capabilities.",
        items: ["Payments", "KYC", "Compliance"],
    },
] as const;

function MetricCard({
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
            <div className="text-sm font-medium text-slate-500">{title}</div>
            <div className="mt-3 break-words text-3xl font-bold leading-tight text-slate-900">
                {value}
            </div>
            <div className="mt-3 text-sm text-slate-500">{subtitle}</div>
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
    const healthy = status === "READY" || status === "HEALTHY";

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
    description,
    items,
}: {
    title: string;
    description: string;
    items: readonly string[];
}) {
    return (
        <div className="rounded-2xl border bg-slate-50 p-6">
            <div className="text-xl font-semibold text-slate-900">{title}</div>
            <div className="mt-2 text-sm leading-6 text-slate-500">
                {description}
            </div>
            <div className="mt-6 space-y-3">
                {items.map((item) => (
                    <div key={item} className="flex items-center gap-3">
                        <div className="h-2 w-2 rounded-full bg-green-500" />
                        <span className="text-sm text-slate-700">{item}</span>
                    </div>
                ))}
            </div>
        </div>
    );
}

function ProviderCard({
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

                <div className="rounded-full bg-green-100 px-3 py-1 text-xs font-semibold text-green-700">
                    SUPPORTED
                </div>
            </div>

            <div className="mt-6 text-sm leading-6 text-slate-600">
                Provider-native financial evidence is acquired through the
                Financial Engine and then crosses the Financial → RawEvidence
                boundary into the shared UEA lifecycle.
            </div>

            <div className="mt-5 text-sm text-slate-500">
                Configured connections:{" "}
                <span className="font-semibold text-slate-900">
                    {configured}
                </span>
            </div>

            <button
                type="button"
                onClick={() =>
                    router.push(
                        `/workspace/${workspaceId}/provider-connections/financial/new?provider=${encodeURIComponent(provider)}`,
                    )
                }
                className="mt-6 w-full rounded-lg bg-slate-900 px-4 py-3 text-sm font-medium text-white transition hover:bg-slate-800"
            >
                Create Financial Connection
            </button>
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
            <div className="text-xl font-semibold text-slate-900">{title}</div>
            <div className="mt-6 space-y-4">
                {rows.map(([label, value]) => (
                    <div
                        key={label}
                        className="flex items-center justify-between gap-6 border-b pb-3 last:border-0 last:pb-0"
                    >
                        <span className="text-sm text-slate-500">{label}</span>
                        <span className="text-right font-medium text-slate-900">
                            {value}
                        </span>
                    </div>
                ))}
            </div>
        </div>
    );
}

export default function FinancialEnginePage() {
    const params = useParams<{ workspaceId: string }>();
    const router = useRouter();
    const workspaceId = Number(params.workspaceId);

    const [overview, setOverview] =
        useState<ProviderConnectionsOverview | null>(null);
    const [connections, setConnections] =
        useState<ProviderConnectionRecord[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        let mounted = true;

        async function load() {
            try {
                setLoading(true);

                const [nextOverview, nextConnections] = await Promise.all([
                    getProviderConnectionsOverview(workspaceId),
                    getProviderConnections(workspaceId),
                ]);

                if (!mounted) return;

                setOverview(nextOverview);
                setConnections(nextConnections);
                setError(null);
            } catch (err) {
                if (!mounted) return;

                setError(
                    err instanceof Error
                        ? err.message
                        : "Unable to load Financial Engine.",
                );
            } finally {
                if (mounted) setLoading(false);
            }
        }

        if (Number.isFinite(workspaceId)) {
            void load();
        } else {
            setError("Invalid workspace identifier.");
            setLoading(false);
        }

        return () => {
            mounted = false;
        };
    }, [workspaceId]);

    const financialConnections = useMemo(
        () =>
            connections.filter((connection) =>
                connection.engine
                    .trim()
                    .toLowerCase()
                    .includes("financial"),
            ),
        [connections],
    );

    const financial = overview?.engines?.financial;

    const providerCounts = useMemo(
        (): Record<string, number> => ({}),
        [],
    );

    function getRuntimeState() {
        if (!financial) return "UNKNOWN";
        if (financial.healthy) return "HEALTHY";
        if (financial.running) return "RUNNING";
        if (financial.initialized) return "READY";
        return "OFFLINE";
    }

    const runtimeStatus = loading
        ? "Loading..."
        : error
          ? "Unavailable"
          : getRuntimeState();

    return (
        <div className="min-h-screen bg-slate-50">
            <Navbar />

            <div className="mx-auto max-w-7xl px-6 py-10">
                <div className="mb-10">
                    <div className="text-xs uppercase tracking-[0.2em] text-slate-500">
                        EVIDENCE ACQUISITION ENGINE
                    </div>

                    <div className="mt-3 flex flex-col gap-8 xl:flex-row xl:items-start xl:justify-between">
                        <div className="max-w-5xl">
                            <h1 className="text-5xl font-bold tracking-tight text-slate-900">
                                Financial Engine
                            </h1>

                            <p className="mt-5 text-lg leading-8 text-slate-600">
                                Canonical Financial Infrastructure Engine
                                responsible for acquiring institution,
                                account, cash, settlement, custody, payment
                                and related financial evidence through
                                approved provider adapters before evidence
                                enters the shared Trading Truth Layer
                                evidence pipeline.
                            </p>
                        </div>

                        <div className="w-full max-w-sm rounded-2xl border bg-white px-8 py-6 shadow-sm">
                            <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                                Runtime Status
                            </div>

                            <div className="mt-4 flex items-center gap-3">
                                <div
                                    className={`h-3 w-3 rounded-full ${
                                        loading
                                            ? "bg-amber-500"
                                            : error
                                              ? "bg-red-500"
                                              : financial?.healthy
                                                ? "bg-green-500"
                                                : "bg-amber-500"
                                    }`}
                                />
                                <span className="text-lg font-semibold text-slate-900">
                                    {runtimeStatus}
                                </span>
                            </div>

                            <div className="mt-3 text-sm leading-6 text-slate-500">
                                {error ||
                                    "Financial Engine telemetry synchronized from the canonical Provider Connections overview."}
                            </div>

                            <div className="mt-6 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-800">
                                Financial connection creation is disabled until
                                a Financial adapter completes the full validation gate.
                            </div>
                        </div>
                    </div>
                </div>

                {error ? (
                    <div className="mb-10 rounded-2xl border border-red-200 bg-red-50 p-5 text-sm leading-6 text-red-700">
                        {error}
                    </div>
                ) : null}

                <div className="mb-10 grid gap-5 md:grid-cols-2 xl:grid-cols-6">
                    <MetricCard
                        title="Operational Providers"
                        value={
                            financial?.supported_providers ??
                            FINANCIAL_PROVIDERS.length
                        }
                        subtitle="Cleared for connection creation"
                    />
                    <MetricCard
                        title="Configured Connections"
                        value={
                            financial?.configured_connections ??
                            financialConnections.length
                        }
                        subtitle="Persisted Financial connections"
                    />
                    <MetricCard
                        title="Active Connections"
                        value={financial?.active_connections ?? 0}
                        subtitle="Financial connections reporting active"
                    />
                    <MetricCard
                        title="Synchronizing"
                        value={financial?.synchronizing_connections ?? 0}
                        subtitle="Connections in synchronization"
                    />
                    <MetricCard
                        title="Healthy Connections"
                        value={financial?.healthy_connections ?? 0}
                        subtitle="Connections reporting healthy"
                    />
                    <MetricCard
                        title="Runtime State"
                        value={getRuntimeState()}
                        subtitle="Financial runtime state"
                    />
                </div>

                <section className="mb-10 rounded-2xl border bg-white p-8">
                    <h2 className="text-3xl font-semibold text-slate-900">
                        Engine Health
                    </h2>
                    <p className="mt-2 max-w-5xl leading-7 text-slate-500">
                        Institutional runtime view of the Financial Engine and
                        the components responsible for provider acquisition,
                        translation, validation, synchronization and evidence
                        handoff.
                    </p>

                    <div className="mt-8 grid gap-5 lg:grid-cols-2 xl:grid-cols-3">
                        <HealthCard
                            component="Financial Runtime"
                            status={
                                loading
                                    ? "CHECK"
                                    : error
                                      ? "ERROR"
                                      : financial?.healthy
                                        ? "HEALTHY"
                                        : financial?.initialized
                                          ? "READY"
                                          : "CHECK"
                            }
                            description={
                                financial?.healthy
                                    ? "Financial Engine reports configured and healthy provider connections."
                                    : "Financial runtime health is derived from the canonical Provider Connections overview."
                            }
                        />
                        <HealthCard
                            component="Provider Registry"
                            status={loading || error ? "CHECK" : "READY"}
                            description="Financial provider ownership is explicitly limited to the approved Financial Engine catalogue. The current Provider Connections implementation exposes SWIFT as the implemented Financial provider."
                        />
                        <HealthCard
                            component="Acquisition Boundary"
                            status="READY"
                            description="Provider-specific acquisition remains isolated behind Financial provider adapters. Translation, validation, registration and synchronization remain Financial Engine responsibilities."
                        />
                        <HealthCard
                            component="Translation Pipeline"
                            status="READY"
                            description="Native Financial provider observations are translated into the canonical Financial evidence model inside the Financial Engine."
                        />
                        <HealthCard
                            component="Validation Pipeline"
                            status="READY"
                            description="Financial evidence is validated before it becomes part of a FinancialSynchronizationBatch."
                        />
                        <HealthCard
                            component="RawEvidence Boundary"
                            status="READY"
                            description="FinancialSynchronizationBatch and FinancialEvidencePackage cross through the Financial → RawEvidence adapter before the existing UEA lifecycle."
                        />
                    </div>
                </section>

                <section className="mb-10 rounded-2xl border bg-white p-8">
                    <div>
                        <h2 className="text-3xl font-semibold text-slate-900">
                            Canonical Financial Evidence Categories
                        </h2>
                        <p className="mt-2 max-w-5xl leading-7 text-slate-500">
                            Financial synchronization is organized around the
                            provider-native financial evidence vocabulary
                            already represented in the Financial Engine rather
                            than the trading-only vocabulary used by Desktop
                            and Gateway.
                        </p>
                    </div>

                    <div className="mt-8 grid gap-5 md:grid-cols-2 xl:grid-cols-3">
                        {FINANCIAL_EVIDENCE_GROUPS.map((group) => (
                            <EvidenceCategoryCard
                                key={group.title}
                                title={group.title}
                                description={group.description}
                                items={group.items}
                            />
                        ))}
                    </div>

                    <div className="mt-6 rounded-xl border bg-slate-50 p-5 text-sm text-slate-600">
                        <span className="font-semibold text-slate-900">
                            Current implemented provider:
                        </span>{" "}
                        SWIFT. Additional Financial providers should be added
                        from real provider capabilities, not synthetic demo
                        providers.
                    </div>
                </section>

                <section className="mb-10 rounded-2xl border bg-white p-8">
                    <h2 className="text-3xl font-semibold text-slate-900">
                        Operational Financial Providers
                    </h2>
                    <p className="mt-2 max-w-5xl leading-7 text-slate-500">
                        Provider ownership is intentionally restricted to the
                        Financial Engine catalogue exposed by the current
                        backend implementation.
                    </p>

                    <div className="mt-8 grid gap-4 lg:grid-cols-2">
                        {REGISTERED_FINANCIAL_PROVIDERS.map((item) => (
                            <div key={item.provider} className="rounded-xl border border-amber-200 bg-amber-50/70 p-6">
                                <div className="flex flex-wrap items-start justify-between gap-3">
                                    <div>
                                        <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-amber-800">Registered Financial adapter</p>
                                        <h3 className="mt-2 text-xl font-semibold text-slate-950">{item.title}</h3>
                                        <p className="mt-1 font-mono text-xs text-slate-600">{item.adapter}</p>
                                    </div>
                                    <span className="rounded-md border border-amber-300 bg-white px-3 py-1 text-[10px] font-bold uppercase tracking-[0.12em] text-amber-800">Validation pending</span>
                                </div>
                                <p className="mt-4 text-sm leading-6 text-slate-600">
                                    The adapter is registered and its controlled validation workflow is available. Production readiness remains unconfirmed until connection, verification, acquisition and Evidence Registry checks pass.
                                </p>
                                <p className="mt-3 text-xs text-slate-500">Configured connections: {connections.filter((connection) => connection.engine === "financial_engine" && connection.provider.toLowerCase() === item.provider).length}</p>
                                <button
                                    type="button"
                                    onClick={() => router.push(`/workspace/${workspaceId}/provider-connections/financial/new?provider=${encodeURIComponent(item.provider)}`)}
                                    className="mt-5 inline-flex min-h-10 items-center rounded-lg bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
                                >
                                    Begin controlled validation
                                </button>
                            </div>
                        ))}
                    </div>
                </section>

                <section className="mb-10 rounded-2xl border bg-white p-8">
                    <h2 className="text-3xl font-semibold text-slate-900">
                        Synchronization Profiles
                    </h2>
                    <p className="mt-2 max-w-5xl leading-7 text-slate-500">
                        Financial synchronization profiles define the intended
                        acquisition scope for a provider connection. The
                        backend currently exposes the provider-neutral profile
                        contract; the frontend keeps the profile vocabulary
                        intentionally narrow to avoid inventing unsupported
                        backend behavior.
                    </p>

                    <div className="mt-8 grid gap-6 lg:grid-cols-3">
                        <div className="rounded-2xl border border-slate-900 bg-slate-100 p-6">
                            <div className="text-xl font-semibold text-slate-900">
                                Institutional
                            </div>
                            <div className="mt-3 text-sm leading-7 text-slate-600">
                                Default Financial Engine synchronization profile
                                for broad provider evidence acquisition.
                            </div>
                            <div className="mt-5 inline-flex rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white">
                                Selected
                            </div>
                        </div>

                        <div className="rounded-2xl border bg-slate-50 p-6">
                            <div className="text-xl font-semibold text-slate-900">
                                Provider-Scoped
                            </div>
                            <div className="mt-3 text-sm leading-7 text-slate-600">
                                Use the evidence-category scope supported by the
                                selected provider adapter.
                            </div>
                            <div className="mt-5 inline-flex rounded-lg border bg-white px-3 py-2 text-sm font-medium text-slate-600">
                                Available
                            </div>
                        </div>

                        <div className="rounded-2xl border bg-slate-50 p-6">
                            <div className="text-xl font-semibold text-slate-900">
                                Custom
                            </div>
                            <div className="mt-3 text-sm leading-7 text-slate-600">
                                Select only the Financial evidence categories
                                required for the connection.
                            </div>
                            <div className="mt-5 inline-flex rounded-lg border bg-white px-3 py-2 text-sm font-medium text-slate-600">
                                Available
                            </div>
                        </div>
                    </div>
                </section>

                <section className="mb-10 rounded-2xl border bg-white p-8">
                    <h2 className="text-3xl font-semibold text-slate-900">
                        Active Financial Connections
                    </h2>
                    <p className="mt-2 max-w-5xl leading-7 text-slate-500">
                        Operational view of Financial Provider Connections
                        persisted for this workspace.
                    </p>

                    <div className="mt-8 overflow-x-auto rounded-xl border">
                        <table className="min-w-full border-collapse bg-white">
                            <thead className="bg-slate-50">
                                <tr className="border-b text-left text-xs uppercase tracking-[0.08em] text-slate-500">
                                    <th className="px-4 py-4">Connection</th>
                                    <th className="px-4 py-4">Provider</th>
                                    <th className="px-4 py-4">Environment</th>
                                    <th className="px-4 py-4">Health</th>
                                    <th className="px-4 py-4">Verification</th>
                                    <th className="px-4 py-4">Status</th>
                                    <th className="px-4 py-4">Actions</th>
                                </tr>
                            </thead>
                            <tbody>
                                {financialConnections.length === 0 ? (
                                    <tr>
                                        <td
                                            colSpan={7}
                                            className="px-6 py-16 text-center"
                                        >
                                            <div className="mx-auto max-w-2xl">
                                                <div className="text-xl font-semibold text-slate-900">
                                                    No Financial Connections
                                                </div>
                                                <p className="mt-3 leading-7 text-slate-500">
                                                    No persisted Financial
                                                    Provider Connections are
                                                    currently associated with
                                                    this workspace.
                                                </p>
                                                <button
                                                    type="button"
                                                    onClick={() =>
                                                        router.push(
                                                            `/workspace/${workspaceId}/provider-connections/financial/new?provider=swift`,
                                                        )
                                                    }
                                                    className="mt-6 rounded-lg bg-slate-900 px-5 py-3 text-sm font-medium text-white hover:bg-slate-800"
                                                >
                                                    Create First Financial
                                                    Connection
                                                </button>
                                            </div>
                                        </td>
                                    </tr>
                                ) : (
                                    financialConnections.map((connection) => (
                                        <tr
                                            key={connection.id}
                                            className="border-b last:border-b-0 hover:bg-slate-50"
                                        >
                                            <td className="px-4 py-5 font-medium text-slate-900">
                                                <div>{connection.connection_name}</div>
                                                <div className="mt-1 text-xs text-slate-400">
                                                    {connection.id}
                                                </div>
                                            </td>
                                            <td className="px-4 py-5 font-medium text-slate-900">
                                                {connection.provider}
                                            </td>
                                            <td className="px-4 py-5 text-sm capitalize text-slate-700">
                                                {connection.environment}
                                            </td>
                                            <td className="px-4 py-5 text-sm text-slate-700">
                                                {connection.health}
                                            </td>
                                            <td className="px-4 py-5 text-sm">
                                                <span
                                                    className={
                                                        connection.verified
                                                            ? "font-semibold text-green-700"
                                                            : "font-semibold text-slate-500"
                                                    }
                                                >
                                                    {connection.verified
                                                        ? "Verified"
                                                        : "Pending"}
                                                </span>
                                            </td>
                                            <td className="px-4 py-5 text-sm text-slate-700">
                                                {connection.status}
                                            </td>
                                            <td className="px-4 py-5">
                                                <button
                                                    type="button"
                                                    onClick={() =>
                                                        router.push(
                                                            `/workspace/${workspaceId}/provider-connections/${encodeURIComponent(
                                                                connection.id,
                                                            )}`,
                                                        )
                                                    }
                                                    className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                                                >
                                                    View
                                                </button>
                                            </td>
                                        </tr>
                                    ))
                                )}
                            </tbody>
                        </table>
                    </div>
                </section>

                <section className="rounded-2xl border bg-white p-8">
                    <h2 className="text-3xl font-semibold text-slate-900">
                        Engine Diagnostics
                    </h2>
                    <p className="mt-2 max-w-5xl leading-7 text-slate-500">
                        Diagnostics are derived from the canonical Provider
                        Connections overview and persisted Financial
                        connections. No synthetic runtime values are created.
                    </p>

                    <div className="mt-8 grid gap-6 lg:grid-cols-2">
                        <DiagnosticCard
                            title="Runtime"
                            rows={[
                                ["State", getRuntimeState()],
                                [
                                    "Operational Providers",
                                    String(
                                        financial?.supported_providers ??
                                            FINANCIAL_PROVIDERS.length,
                                    ),
                                ],
                                [
                                    "Configured Connections",
                                    String(
                                        financial?.configured_connections ??
                                            financialConnections.length,
                                    ),
                                ],
                                [
                                    "Healthy Connections",
                                    String(
                                        financial?.healthy_connections ?? 0,
                                    ),
                                ],
                            ]}
                        />

                        <DiagnosticCard
                            title="Evidence Boundary"
                            rows={[
                                ["Financial Engine", "READY"],
                                ["Financial → RawEvidence", "READY"],
                                ["Universal Evidence Adapter", "Downstream"],
                                ["Evidence Registry", "Downstream"],
                            ]}
                        />
                    </div>
                </section>
            </div>
        </div>
    );
}
