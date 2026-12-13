
"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";

import Navbar from "../../../../../components/Navbar";
import {
    createProviderReportingConnection,
    downloadProviderReportingBridge,
    getProviderConnections,
    getProviderReportingCapabilities,
    getProviderReportingConnections,
    getProviderReportingReports,
    synchronizeProviderReport,
    type ProviderConnectionRecord,
    type ProviderReportingCapability,
    type ProviderReportingConnection,
    type ProviderReportingReport,
} from "../../../../../lib/api";

type ReportingConnectionView = ProviderReportingConnection & {
    provider_connection_id?: string | null;
    last_successful_sync?: string | null;
    last_sync?: {
        status?: string | null;
        report_id?: string | null;
        artifact_id?: string | null;
        package_id?: string | null;
        evidence_count?: number | null;
    } | null;
};


export default function ProviderReportingPage() {
    const params = useParams<{ workspaceId: string }>();
    const workspaceId = Number(params.workspaceId);

    const [providerConnections, setProviderConnections] =
        useState<ProviderConnectionRecord[]>([]);
    const [capabilities, setCapabilities] = useState<
        ProviderReportingCapability[]
    >([]);
    const [reportingConnections, setReportingConnections] = useState<
        ReportingConnectionView[]
    >([]);

    const [selectedProviderConnectionId, setSelectedProviderConnectionId] =
        useState("");
    const [selectedProvider, setSelectedProvider] = useState("");
    const [selectedMethod, setSelectedMethod] = useState("");
    const [selectedAuthMethod, setSelectedAuthMethod] = useState("");

    const [selectedReportingConnectionId, setSelectedReportingConnectionId] =
        useState("");
    const [reports, setReports] = useState<ProviderReportingReport[]>([]);
    const [selectedReportId, setSelectedReportId] = useState("");
    const [binanceSpotSymbols, setBinanceSpotSymbols] = useState("BTCUSDT");
    const [binancePeriodStart, setBinancePeriodStart] = useState("");
    const [binancePeriodEnd, setBinancePeriodEnd] = useState("");
    const [binanceProduct, setBinanceProduct] = useState("SPOT");

    const [loading, setLoading] = useState(true);
    const [loadingReports, setLoadingReports] = useState(false);
    const [creating, setCreating] = useState(false);
    const [synchronizing, setSynchronizing] = useState(false);
    const [downloadingBridge, setDownloadingBridge] = useState(false);

    const [error, setError] = useState<string | null>(null);
    const [success, setSuccess] = useState<string | null>(null);
    const [lastSyncResult, setLastSyncResult] = useState<any | null>(null);

    const selectedCapability = useMemo(
        () =>
            capabilities.find(
                (capability) =>
                    capability.provider_id === selectedProvider,
            ) ?? null,
        [capabilities, selectedProvider],
    );

    const selectedReportingConnection = useMemo<ReportingConnectionView | null>(
        () =>
            reportingConnections.find(
                (connection) =>
                    connection.connection_id === selectedReportingConnectionId,
            ) ?? null,
        [reportingConnections, selectedReportingConnectionId],
    );

    const selectedReport = useMemo(
        () =>
            reports.find((report) => report.report_id === selectedReportId) ?? null,
        [reports, selectedReportId],
    );

    const selectedReportSupportsConnection = Boolean(
        selectedReportingConnection &&
        selectedReport &&
        selectedReport.acquisition_methods.includes(
            selectedReportingConnection.acquisition_method,
        ),
    );

    const isBinanceProvider =
        String(selectedReportingConnection?.provider_id ?? "").toLowerCase() ===
        "binance";

    const isBinanceSpotHistoryReport =
        isBinanceProvider &&
        selectedReportId === "binance_spot_order_trade_history";

    const isBinanceTransactionHistoryReport =
        isBinanceProvider &&
        selectedReportId === "binance_transaction_history";

    const isBinanceProductReport =
        isBinanceProvider &&
        selectedReportId === "binance_product_specific";

    const compatibleProviderConnections = useMemo<ProviderConnectionRecord[]>(
        () =>
            providerConnections.filter((connection: ProviderConnectionRecord) => {
                const capability = capabilities.find(
                    (item) =>
                        capabilityMatchesConnection(
                            item,
                            connection,
                        ),
                );

                return Boolean(
                    capability &&
                        connection.connected &&
                        connection.verified,
                );
            }),
        [providerConnections, capabilities],
    );

    function clearMessages() {
        setError(null);
        setSuccess(null);
    }

    function localDateTimeValue(date: Date): string {
        const local = new Date(
            date.getTime() - date.getTimezoneOffset() * 60_000,
        );
        return local.toISOString().slice(0, 16);
    }

    function initializeBinanceHistoryPeriod() {
        const end = new Date();
        const start = new Date(
            end.getTime() - 30 * 24 * 60 * 60 * 1000,
        );
        setBinancePeriodStart(localDateTimeValue(start));
        setBinancePeriodEnd(localDateTimeValue(end));
    }

    async function load() {
        setLoading(true);
        setError(null);

        try {
            const [
                currentProviderConnections,
                capabilityResponse,
                reportingConnectionResponse,
            ] = await Promise.all([
                getProviderConnections(workspaceId),
                getProviderReportingCapabilities(workspaceId),
                getProviderReportingConnections(workspaceId),
            ]);

            const typedProviderConnections: ProviderConnectionRecord[] =
                currentProviderConnections;

            setProviderConnections(typedProviderConnections);
            setCapabilities(capabilityResponse.providers);
            setReportingConnections(
                reportingConnectionResponse.connections,
            );
        } catch (caught) {
            console.error(caught);
            setError(
                "Unable to load Provider Reporting capabilities and connections.",
            );
        } finally {
            setLoading(false);
        }
    }

    useEffect(() => {
        void load();
    }, [workspaceId]);

    useEffect(() => {
        if (isBinanceSpotHistoryReport && (!binancePeriodStart || !binancePeriodEnd)) {
            initializeBinanceHistoryPeriod();
        }
    }, [
        isBinanceSpotHistoryReport,
        binancePeriodStart,
        binancePeriodEnd,
    ]);

    useEffect(() => {
        if (!selectedProviderConnectionId) {
            setSelectedProvider("");
            setSelectedMethod("");
            setSelectedAuthMethod("");
            return;
        }

        const providerConnection = providerConnections.find(
            (connection) =>
                connection.id === selectedProviderConnectionId,
        );

        if (!providerConnection) {
            return;
        }

        const capability = capabilities.find(
            (item) =>
                capabilityMatchesConnection(
                    item,
                    providerConnection,
                ),
        );

        setSelectedProvider(
            capability?.provider_id ?? providerConnection.provider,
        );

        const firstMethod =
            capability?.acquisition_methods?.[0] ?? "";

        const firstAuth =
            capability?.authentication_methods?.[0] ?? "";

        setSelectedMethod(firstMethod);
        setSelectedAuthMethod(firstAuth);
    }, [
        selectedProviderConnectionId,
        providerConnections,
        capabilities,
    ]);

    async function handleCreate(
        event: FormEvent<HTMLFormElement>,
    ) {
        event.preventDefault();
        clearMessages();

        if (
            !selectedProviderConnectionId ||
            !selectedProvider ||
            !selectedMethod ||
            !selectedAuthMethod
        ) {
            setError(
                "Select an existing verified provider connection and a supported reporting method.",
            );
            return;
        }

        setCreating(true);

        try {
            const created = await createProviderReportingConnection(
                workspaceId,
                {
                    provider_connection_id:
                        selectedProviderConnectionId,
                    acquisition_method: selectedMethod,
                    authentication_method:
                        selectedAuthMethod,
                },
            );

            setSuccess(
                "Provider Reporting connection created from the existing authenticated provider connection.",
            );

            await load();

            setSelectedReportingConnectionId(created.connection_id);
            setReports([]);
            setSelectedReportId("");
            await handleReportingConnectionChange(created.connection_id);
        } catch (caught) {
            console.error(caught);
            setError(
                "Unable to create the Provider Reporting connection.",
            );
        } finally {
            setCreating(false);
        }
    }

    async function handleReportingConnectionChange(
        reportingConnectionId: string,
    ) {
        clearMessages();
        setSelectedReportingConnectionId(
            reportingConnectionId,
        );
        setReports([]);
        setSelectedReportId("");
        setLastSyncResult(null);

        if (!reportingConnectionId) {
            return;
        }

        setLoadingReports(true);

        try {
            const response =
                await getProviderReportingReports(
                    workspaceId,
                    reportingConnectionId,
                );

            setReports(response.reports);
            setSelectedReportId(
                response.reports[0]?.report_id ?? "",
            );
        } catch (caught) {
            console.error(caught);
            setError(
                "Unable to load the reporting catalog for this connection.",
            );
        } finally {
            setLoadingReports(false);
        }
    }

    async function handleDownloadReportingBridge() {
        clearMessages();
        if (!selectedReportingConnectionId || !selectedReportingConnection) {
            setError("Select an MT4 Provider Reporting connection first.");
            return;
        }
        if (!isMetaTrader4(selectedReportingConnection.provider_id)) {
            setError("The MT4 Provider Reporting bridge is only available for MetaTrader 4.");
            return;
        }
        setDownloadingBridge(true);
        try {
            await downloadProviderReportingBridge(workspaceId, selectedReportingConnectionId);
            setSuccess("Personalized MT4 Provider Reporting bridge downloaded. The existing connection-scoped pairing credential is embedded; no token copying is required.");
        } catch (caught) {
            console.error(caught);
            setError(caught instanceof Error ? caught.message : "Unable to download the MT4 Provider Reporting bridge.");
        } finally {
            setDownloadingBridge(false);
        }
    }

    async function handleSynchronize() {
        clearMessages();

        if (!selectedReportingConnectionId || !selectedReportId) {
            setError("Select a Provider Reporting connection and a report.");
            return;
        }

        if (!selectedReportSupportsConnection) {
            setError(
                "The selected report is not supported by the acquisition method configured on this reporting connection.",
            );
            return;
        }

        setSynchronizing(true);

        try {
            const parameters: Record<string, any> = {};
            let periodStart: string | null = null;
            let periodEnd: string | null = null;

            if (isBinanceSpotHistoryReport) {
                const symbols = binanceSpotSymbols
                    .split(",")
                    .map((value) => value.trim().toUpperCase())
                    .filter(Boolean);

                if (symbols.length === 0) {
                    setError(
                        "Enter at least one Binance Spot symbol, for example BTCUSDT.",
                    );
                    setSynchronizing(false);
                    return;
                }

                if (!binancePeriodStart || !binancePeriodEnd) {
                    setError(
                        "Select a start and end date/time for Binance Spot history.",
                    );
                    setSynchronizing(false);
                    return;
                }

                const startDate = new Date(binancePeriodStart);
                const endDate = new Date(binancePeriodEnd);
                if (
                    Number.isNaN(startDate.getTime()) ||
                    Number.isNaN(endDate.getTime()) ||
                    endDate <= startDate
                ) {
                    setError(
                        "The Binance Spot history end date/time must be after the start date/time.",
                    );
                    setSynchronizing(false);
                    return;
                }

                parameters.symbols = symbols;
                periodStart = startDate.toISOString();
                periodEnd = endDate.toISOString();
            }

            if (isBinanceProductReport) {
                parameters.product = binanceProduct;
            }

            const result = await synchronizeProviderReport(
                workspaceId,
                selectedReportingConnectionId,
                {
                    report_id: selectedReportId,
                    period_start: periodStart,
                    period_end: periodEnd,
                    parameters,
                },
            );

            setLastSyncResult(result);
            setSuccess(
                "Provider report synchronization completed and was handed to the canonical evidence pipeline.",
            );

            await load();
        } catch (caught) {
            console.error(caught);
            setError(
                caught instanceof Error
                    ? caught.message
                    : "Provider report synchronization failed.",
            );
        } finally {
            setSynchronizing(false);
        }
    }

    if (loading) {
        return (
            <div className="min-h-screen bg-slate-50">
                <Navbar />
                <div className="mx-auto max-w-[1440px] px-5 py-6 sm:px-7 lg:px-9">
                    <div className="rounded-2xl border bg-white p-16 text-center">
                        <div className="text-lg font-semibold text-slate-700">
                            Loading Provider Reporting...
                        </div>
                        <div className="mt-2 text-sm text-slate-500">
                            Resolving authenticated provider connections and
                            reporting capabilities.
                        </div>
                    </div>
                </div>
            </div>
        );
    }

    return (
        <div className="min-h-screen bg-slate-50">
            <Navbar />

            <main className="mx-auto max-w-[1440px] px-5 py-6 sm:px-7 lg:px-9">
                <div className="mb-10">
                    <div className="text-xs uppercase tracking-[0.2em] text-slate-500">
                        EVIDENCE ACQUISITION
                    </div>

                    <h1 className="mt-2 text-2xl font-semibold tracking-tight sm:text-3xl">
                        Provider Reporting
                    </h1>

                    <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">
                        Create reporting access from a verified provider connection, select a supported provider report and synchronize its evidence.
                        Provider credentials remain managed by the existing connection.
                    </p>
                </div>
                <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
                    <div className="text-[10px] text-slate-500">
                        {capabilities.length} registered reporting providers · {reportingConnections.length} reporting connections
                    </div>
                    <button
                        type="button"
                        onClick={() => void load()}
                        disabled={loading || creating || synchronizing || downloadingBridge}
                        className="inline-flex min-h-9 items-center justify-center rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                        {loading ? "Refreshing…" : "Refresh reporting data"}
                    </button>
                </div>

                {error ? (
                    <div className="mb-6 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
                        {error}
                    </div>
                ) : null}

                {success ? (
                    <div className="mb-6 rounded-xl border border-green-200 bg-green-50 p-4 text-sm text-green-700">
                        {success}
                    </div>
                ) : null}
                <ReportingStatusBanner
                    connections={reportingConnections}
                    capabilities={capabilities}
                    lastSyncResult={lastSyncResult}
                />

                <section className="mb-5 rounded-xl border border-slate-200 bg-white p-4">
                    <div>
                        <h2 className="text-base font-semibold tracking-tight">
                            Establish Reporting Access
                        </h2>
                        <p className="mt-2 max-w-4xl text-slate-500">
                            Provider Reporting must attach to an existing
                            authenticated and verified Provider Connection.
                        </p>
                    </div>

                    <form
                        onSubmit={handleCreate}
                        className="mt-5 grid gap-4 lg:grid-cols-2"
                    >
                        <Field label="Existing Provider Connection">
                            <select
                                value={selectedProviderConnectionId}
                                onChange={(event) =>
                                    setSelectedProviderConnectionId(
                                        event.target.value,
                                    )
                                }
                                className="w-full rounded-lg border border-slate-300 bg-white px-4 py-3 text-sm"
                            >
                                <option value="">
                                    Select a verified connection
                                </option>
                                {compatibleProviderConnections.map(
                                    (connection) => (
                                        <option
                                            key={connection.id}
                                            value={connection.id}
                                        >
                                            {connection.connection_name} —{" "}
                                            {connection.provider} —{" "}
                                            {connection.environment}
                                        </option>
                                    ),
                                )}
                            </select>
                        </Field>

                        <Field label="Provider">
                            <div className="rounded-lg border bg-slate-50 px-4 py-3 text-sm text-slate-700">
                                {selectedCapability?.provider_name ??
                                    "Resolved from connection"}
                            </div>
                        </Field>

                        <Field label="Acquisition Method">
                            <select
                                value={selectedMethod}
                                onChange={(event) =>
                                    setSelectedMethod(
                                        event.target.value,
                                    )
                                }
                                className="w-full rounded-lg border border-slate-300 bg-white px-4 py-3 text-sm"
                                disabled={!selectedCapability}
                            >
                                {!selectedCapability ? (
                                    <option value="">
                                        Select provider first
                                    </option>
                                ) : null}
                                {selectedCapability?.acquisition_methods.map(
                                    (method) => (
                                        <option
                                            key={method}
                                            value={method}
                                        >
                                            {formatAuthorizationMethod(method)}
                                        </option>
                                    ),
                                )}
                            </select>
                        </Field>

                        <Field label="Authorization Method">
                            <select
                                value={selectedAuthMethod}
                                onChange={(event) =>
                                    setSelectedAuthMethod(
                                        event.target.value,
                                    )
                                }
                                className="w-full rounded-lg border border-slate-300 bg-white px-4 py-3 text-sm"
                                disabled={!selectedCapability}
                            >
                                {!selectedCapability ? (
                                    <option value="">
                                        Select provider first
                                    </option>
                                ) : null}
                                {selectedCapability?.authentication_methods.map(
                                    (method) => (
                                        <option
                                            key={method}
                                            value={method}
                                        >
                                            {formatEnum(method)}
                                        </option>
                                    ),
                                )}
                            </select>
                        </Field>

                        <div className="lg:col-span-2 flex justify-end">
                            <button
                                type="submit"
                                disabled={
                                    creating ||
                                    compatibleProviderConnections.length ===
                                        0
                                }
                                className="rounded-lg bg-slate-900 px-6 py-3 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
                            >
                                {creating
                                    ? "Creating..."
                                    : "Create Reporting Access"}
                            </button>
                        </div>
                    </form>

                    {compatibleProviderConnections.length === 0 ? (
                        <div className="mt-6 rounded-xl border border-yellow-200 bg-yellow-50 p-4 text-sm text-yellow-800">
                            No connected and verified provider connection is
                            currently eligible for Provider Reporting.
                        </div>
                    ) : null}
                </section>

                <section className="mb-5 rounded-xl border border-slate-200 bg-white p-4">
                    <div className="flex flex-col gap-2 md:flex-row md:items-end md:justify-between">
                        <div>
                            <h2 className="text-base font-semibold tracking-tight">
                                Reporting Connections
                            </h2>
                            <p className="mt-2 text-slate-500">
                                Each reporting connection is attached to an
                                existing Provider Connection.
                            </p>
                        </div>

                        <div className="text-sm text-slate-500">
                            {capabilities.length} providers registered
                            {" · "}
                            {reportingConnections.length} configured
                        </div>
                    </div>

                    {reportingConnections.length === 0 ? (
                        <div className="mt-8 rounded-xl border bg-slate-50 p-8 text-sm text-slate-600">
                            No Provider Reporting connections have been
                            configured yet.
                        </div>
                    ) : (
                        <div className="mt-5 overflow-x-auto">
                            <table className="w-full min-w-[900px] border-collapse">
                                <thead>
                                    <tr className="border-b text-left text-xs uppercase tracking-wide text-slate-500">
                                        <th className="pb-3 pr-4 font-semibold">
                                            Provider
                                        </th>
                                        <th className="pb-3 pr-4 font-semibold">
                                            Account
                                        </th>
                                        <th className="pb-3 pr-4 font-semibold">
                                            Acquisition
                                        </th>
                                        <th className="pb-3 pr-4 font-semibold">
                                            Authorization
                                        </th>
                                        <th className="pb-3 pr-4 font-semibold">
                                            Health
                                        </th>
                                        <th className="pb-3 pr-4 font-semibold">
                                            Action
                                        </th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {reportingConnections.map(
                                        (connection) => (
                                            <tr
                                                key={
                                                    connection.connection_id
                                                }
                                                className="border-b last:border-b-0"
                                            >
                                                <td className="py-3 pr-4 font-medium">
                                                    {connection.provider_id}
                                                </td>
                                                <td className="py-3 pr-4">
                                                    {connection.provider_account_id ??
                                                        "Not reported"}
                                                </td>
                                                <td className="py-3 pr-4">
                                                    <div className="flex flex-col gap-2">
                                                        <StatusPill
                                                            label={formatEnum(connection.acquisition_method)}
                                                            tone={isConnectionMethodCurrent(connection, capabilities) ? "green" : "amber"}
                                                        />
                                                        {!isConnectionMethodCurrent(connection, capabilities) ? (
                                                            <span className="text-[11px] text-amber-700">
                                                                Not declared by the current provider catalog
                                                            </span>
                                                        ) : null}
                                                    </div>
                                                </td>
                                                <td className="py-3 pr-4">
                                                    <StatusPill
                                                        label={formatAuthorizationMethod(connection.authentication_method)}
                                                        tone={connection.authentication_method === "NONE" ? "green" : "slate"}
                                                    />
                                                </td>
                                                <td className="py-3 pr-4">
                                                    <StatusPill
                                                        label={formatEnum(connection.health)}
                                                        tone={healthTone(connection.health)}
                                                    />
                                                </td>
                                                <td className="py-3 pr-4">
                                                    <button
                                                        onClick={() =>
                                                            handleReportingConnectionChange(
                                                                connection.connection_id,
                                                            )
                                                        }
                                                        className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
                                                    >
                                                        Select
                                                    </button>
                                                </td>
                                            </tr>
                                        ),
                                    )}
                                </tbody>
                            </table>
                        </div>
                    )}
                </section>

                <section className="mb-5 rounded-xl border border-slate-200 bg-white p-4">
                    <div>
                        <h2 className="text-base font-semibold tracking-tight">
                            Synchronize Provider Report
                        </h2>
                        <p className="mt-2 text-slate-500">
                            Select an existing reporting connection and a provider report
                            from the capability-defined catalog, then synchronize the
                            report through the canonical evidence pipeline.
                        </p>
                    </div>

                    <div className="mt-5 grid gap-4 lg:grid-cols-2">
                        <Field label="Reporting Connection">
                            <select
                                value={selectedReportingConnectionId}
                                onChange={(event) =>
                                    void handleReportingConnectionChange(
                                        event.target.value,
                                    )
                                }
                                className="w-full rounded-lg border border-slate-300 bg-white px-4 py-3 text-sm"
                            >
                                <option value="">
                                    Select reporting connection
                                </option>
                                {reportingConnections.map(
                                    (connection) => (
                                        <option
                                            key={
                                                connection.connection_id
                                            }
                                            value={
                                                connection.connection_id
                                            }
                                        >
                                            {connection.provider_id} —{" "}
                                            {connection.provider_account_id ??
                                                "Account not reported"}
                                        </option>
                                    ),
                                )}
                            </select>
                        </Field>

                        <Field label="Provider Report">
                            <select
                                value={selectedReportId}
                                onChange={(event) => {
                                    const nextReportId = event.target.value;
                                    setSelectedReportId(nextReportId);
                                    setBinanceSpotSymbols("BTCUSDT");
                                    setBinanceProduct("SPOT");
                                    if (
                                        nextReportId ===
                                        "binance_spot_order_trade_history"
                                    ) {
                                        initializeBinanceHistoryPeriod();
                                    } else {
                                        setBinancePeriodStart("");
                                        setBinancePeriodEnd("");
                                    }
                                    clearMessages();
                                }}
                                className="w-full rounded-lg border border-slate-300 bg-white px-4 py-3 text-sm"
                                disabled={
                                    loadingReports ||
                                    reports.length === 0
                                }
                            >
                                <option value="">
                                    {loadingReports
                                        ? "Loading reports..."
                                        : reports.length === 0
                                          ? "Select reporting connection first"
                                          : "Select provider report"}
                                </option>
                                {reports.map((report) => (
                                    <option
                                        key={report.report_id}
                                        value={report.report_id}
                                    >
                                        {report.display_name}
                                    </option>
                                ))}
                            </select>
                        </Field>
                    </div>

                    {selectedReportId ? (
                        <ReportSummary
                            report={reports.find(
                                (report) =>
                                    report.report_id ===
                                    selectedReportId,
                            )}
                        />
                    ) : null}

                    {selectedReport && selectedReportingConnection && !selectedReportSupportsConnection ? (
                        <div className="mt-6 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-800">
                            <div className="font-semibold">Report acquisition method mismatch</div>
                            <div className="mt-1">
                                This reporting connection uses {formatEnum(selectedReportingConnection.acquisition_method)}, while {selectedReport.display_name} declares {selectedReport.acquisition_methods.map(formatEnum).join(" or ")}. Create or select a reporting connection using one of the declared methods.
                            </div>
                        </div>
                    ) : null}

                    {selectedReportingConnection && isMetaTrader4(selectedReportingConnection.provider_id) ? (
                        <section className="mt-8 rounded-2xl border border-blue-200 bg-blue-50 p-6">
                            <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                                <div>
                                    <div className="text-xs font-semibold uppercase tracking-[0.18em] text-blue-700">MT4 REPORTING BRIDGE</div>
                                    <h3 className="mt-2 text-2xl font-semibold text-slate-900">Personalized reporting bridge</h3>
                                    <p className="mt-2 max-w-4xl leading-7 text-slate-600">Provider Reporting uses the same connection-scoped pairing credential as the canonical MT4 Provider Connection. TTL embeds that credential into this personalized download. Nothing is copied or edited manually in the browser.</p>
                                </div>
                                <StatusPill label="Connection-scoped" tone="green" />
                            </div>
                            <div className="mt-6 grid gap-4 md:grid-cols-3">
                                <div className="rounded-xl bg-white p-5">
                                    <div className="font-semibold text-slate-900">1. Download</div>
                                    <div className="mt-2 text-sm leading-6 text-slate-600">Download the personalized TTLProviderReportingBridge for this reporting connection.</div>
                                    <button type="button" onClick={() => void handleDownloadReportingBridge()} disabled={downloadingBridge} className="mt-4 rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60">{downloadingBridge ? "Preparing..." : "Download Reporting Bridge"}</button>
                                </div>
                                <div className="rounded-xl bg-white p-5">
                                    <div className="font-semibold text-slate-900">2. Install & Compile</div>
                                    <div className="mt-2 text-sm leading-6 text-slate-600">Place the file in MT4 → File → Open Data Folder → MQL4 → Experts, then compile it in MetaEditor.</div>
                                </div>
                                <div className="rounded-xl bg-white p-5">
                                    <div className="font-semibold text-slate-900">3. Attach to the Same Account</div>
                                    <div className="mt-2 text-sm leading-6 text-slate-600">Attach it to the authenticated MT4 terminal/account represented by this Provider Connection, then run Synchronize. The Reporting Bridge is read-only.</div>
                                </div>
                            </div>
                            <div className="mt-5 rounded-xl border border-blue-200 bg-white p-4 text-sm leading-6 text-slate-600"><span className="font-semibold text-slate-900">Security boundary:</span>{" "}the bridge will only serve requests addressed to the configured account and carrying the canonical connection pairing credential.</div>
                        </section>
                    ) : null}

                    <div className="mt-8 flex justify-end">
                        <button
                            onClick={() =>
                                void handleSynchronize()
                            }
                            disabled={
                                synchronizing ||
                                downloadingBridge ||
                                !selectedReportingConnectionId ||
                                !selectedReportId ||
                                !selectedReportSupportsConnection
                            }
                            className="rounded-lg bg-slate-900 px-6 py-3 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
                        >
                            {synchronizing
                                ? "Synchronizing..."
                                : "Synchronize Provider Report"}
                        </button>
                    </div>
                </section>

                {lastSyncResult ? (
                    <section className="rounded-xl border border-slate-200 bg-white p-4">
                        <h2 className="text-2xl font-semibold">
                            Last Synchronization Result
                        </h2>

                        <div className="mt-6 grid gap-4 md:grid-cols-4">
                            <ResultCard
                                label="Status"
                                value={
                                    formatEnum(lastSyncResult.status ?? "Unknown")
                                }
                            />
                            <ResultCard
                                label="Evidence"
                                value={String(
                                    lastSyncResult.evidence_count ??
                                        0,
                                )}
                            />
                            <ResultCard
                                label="Artifact"
                                value={
                                    lastSyncResult.artifact_id ??
                                    "Not returned"
                                }
                            />
                            <ResultCard
                                label="Report"
                                value={
                                    formatEnum(lastSyncResult.report_id ?? "Not returned")
                                }
                            />
                        </div>

                    </section>
                ) : null}
            </main>
        </div>
    );
}

function Field({
    label,
    children,
}: {
    label: string;
    children: React.ReactNode;
}) {
    return (
        <label className="block">
            <div className="mb-2 text-sm font-semibold text-slate-700">
                {label}
            </div>
            {children}
        </label>
    );
}

function ReportSummary({
    report,
}: {
    report?: ProviderReportingReport;
}) {
    if (!report) {
        return null;
    }

    const supportedMethods = report.acquisition_methods ?? [];
    const isCore = String(report.status ?? "").toUpperCase() === "CORE";

    return (
        <div className="mt-6 rounded-2xl border border-slate-200 bg-slate-50 p-5">
            <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                <div>
                    <div className="text-lg font-semibold text-slate-900">
                        {report.display_name}
                    </div>
                    {report.description ? (
                        <div className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">
                            {report.description}
                        </div>
                    ) : null}
                </div>
                <div className="flex flex-wrap gap-2">
                    <StatusPill
                        label={formatEnum(report.status)}
                        tone={isCore ? "green" : "slate"}
                    />
                </div>
            </div>

            <div className="mt-5 grid gap-4 md:grid-cols-3">
                <DetailCard label="Source Authority">
                    <StatusPill
                        label={formatEnum(report.source_authority)}
                        tone="green"
                    />
                </DetailCard>

                <DetailCard label="Evidence Types">
                    <div className="flex flex-wrap gap-1.5">
                        {report.evidence_types.length > 0 ? (
                            report.evidence_types.map((evidenceType) => (
                                <span
                                    key={evidenceType}
                                    className="inline-flex rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700"
                                >
                                    {formatEnum(evidenceType)}
                                </span>
                            ))
                        ) : (
                            <span className="text-sm text-slate-400">Not declared</span>
                        )}
                    </div>
                </DetailCard>

                <DetailCard label="Machine Readable">
                    <StatusPill
                        label={report.machine_readable ? "Yes" : "No"}
                        tone={report.machine_readable ? "green" : "slate"}
                    />
                </DetailCard>
            </div>

            <div className="mt-4">
                <DetailCard label="Declared Acquisition Methods">
                    <div className="flex flex-wrap gap-1.5">
                        {supportedMethods.length > 0 ? (
                            supportedMethods.map((method) => (
                                <span
                                    key={method}
                                    className="inline-flex rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700"
                                >
                                    {formatEnum(method)}
                                </span>
                            ))
                        ) : (
                            <span className="text-sm text-slate-400">
                                Not declared
                            </span>
                        )}
                    </div>
                </DetailCard>
            </div>

            <div className="mt-4 text-xs leading-5 text-slate-500">
                Synchronization is permitted only when the selected reporting connection uses a method declared by the report catalog.
            </div>
        </div>
    );
}

function ResultCard({
    label,
    value,
}: {
    label: string;
    value: string;
}) {
    return (
        <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                {label}
            </div>
            <div className="mt-2 break-words text-sm font-semibold text-slate-800">
                {value}
            </div>
        </div>
    );
}

function DetailCard({
    label,
    children,
}: {
    label: string;
    children: React.ReactNode;
}) {
    return (
        <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                {label}
            </div>
            <div className="mt-3">
                {children}
            </div>
        </div>
    );
}

function StatusPill({
    label,
    tone = "slate",
}: {
    label: string;
    tone?: "green" | "amber" | "red" | "slate";
}) {
    const className = {
        green: "border-emerald-200 bg-emerald-50 text-emerald-700",
        amber: "border-amber-200 bg-amber-50 text-amber-700",
        red: "border-red-200 bg-red-50 text-red-700",
        slate: "border-slate-200 bg-slate-50 text-slate-700",
    }[tone];

    return (
        <span className={`inline-flex w-fit items-center rounded-full border px-3 py-1 text-xs font-semibold ${className}`}>
            {label}
        </span>
    );
}

function ReportingStatusBanner({
    connections,
    capabilities,
    lastSyncResult,
}: {
    connections: ReportingConnectionView[];
    capabilities: ProviderReportingCapability[];
    lastSyncResult: any | null;
}) {
    const currentConnections = connections.filter((connection) =>
        isConnectionMethodCurrent(connection, capabilities),
    );
    const successful = currentConnections.some((connection) =>
        Boolean(connection.last_successful_sync),
    );
    const healthy = currentConnections.some(
        (connection) => String(connection.health).toLowerCase() === "healthy",
    );
    const staleConnections = connections.length > currentConnections.length;
    const syncSucceeded =
        String(lastSyncResult?.status ?? "").toUpperCase() === "SYNCHRONIZED" ||
        String(lastSyncResult?.status ?? "").toUpperCase() === "SUCCESS";

    if (healthy && (successful || syncSucceeded)) {
        return (
            <div className="mb-6 flex flex-col gap-3 rounded-xl border border-emerald-200 bg-emerald-50 p-4 md:flex-row md:items-center md:justify-between">
                <div>
                    <div className="text-sm font-semibold text-emerald-800">
                        Provider Reporting operational
                    </div>
                    <div className="mt-1 text-sm leading-6 text-emerald-700">
                        A healthy reporting connection has completed a successful synchronization through the canonical evidence pipeline.
                    </div>
                </div>
                <StatusPill label="Operational" tone="green" />
            </div>
        );
    }

    if (healthy) {
        return (
            <div className="mb-6 flex flex-col gap-3 rounded-xl border border-blue-200 bg-blue-50 p-4 md:flex-row md:items-center md:justify-between">
                <div>
                    <div className="text-sm font-semibold text-blue-800">
                        Provider Reporting connected
                    </div>
                    <div className="mt-1 text-sm leading-6 text-blue-700">
                        The current Provider Reporting catalog is available on a healthy connection. No successful report synchronization is recorded yet for a catalog-compatible reporting connection.
                    </div>
                </div>
                <StatusPill label="Connected" tone="green" />
            </div>
        );
    }

    return (
        <div className="mb-6 flex flex-col gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 md:flex-row md:items-center md:justify-between">
            <div>
                <div className="text-sm font-semibold text-amber-800">
                    {staleConnections
                        ? "Provider Reporting catalog mismatch"
                        : "Provider Reporting requires attention"}
                </div>
                <div className="mt-1 text-sm leading-6 text-amber-700">
                    {staleConnections
                        ? "One or more saved reporting connections use an acquisition method no longer declared by the current provider adapter. Existing synchronized evidence remains intact; create a current catalog-compatible reporting connection before synchronizing again."
                        : "No healthy Provider Reporting connection is currently available."}
                </div>
            </div>
            <StatusPill label={staleConnections ? "Update required" : "Attention"} tone="amber" />
        </div>
    );
}


function getProviderConnectionId(connection: ReportingConnectionView) {
    return connection.provider_connection_id ?? null;
}

function isConnectionMethodCurrent(
    connection: ReportingConnectionView,
    capabilities: ProviderReportingCapability[],
) {
    const capability = capabilities.find(
        (item) =>
            item.provider_id === connection.provider_id ||
            item.provider_aliases?.some(
                (alias) => normalizeProviderIdentity(alias) === normalizeProviderIdentity(connection.provider_id),
            ),
    );

    return Boolean(
        capability?.acquisition_methods?.includes(connection.acquisition_method),
    );
}

function formatAuthorizationMethod(value: string) {
    if (value === "NONE") {
        return "Inherited from Provider Connection";
    }
    return formatEnum(value);
}

function healthTone(value: string) {
    const normalized = String(value ?? "").trim().toLowerCase();
    if (normalized === "healthy" || normalized === "operational") {
        return "green" as const;
    }
    if (normalized === "failed" || normalized === "unhealthy" || normalized === "error") {
        return "red" as const;
    }
    return "slate" as const;
}

function normalizeProviderIdentity(value: string | null | undefined) {
    return String(value ?? "")
        .trim()
        .toLowerCase()
        .replace(/_/g, " ")
        .replace(/-/g, " ")
        .replace(/\s+/g, " ");
}

function capabilityMatchesConnection(
    capability: ProviderReportingCapability,
    connection: ProviderConnectionRecord,
) {
    const connectionIdentity = normalizeProviderIdentity(
        connection.provider,
    );

    return [
        capability.provider_id,
        capability.provider_name,
        ...(capability.provider_aliases ?? []),
    ].some(
        (identity) =>
            normalizeProviderIdentity(identity) ===
            connectionIdentity,
    );
}

function formatEnum(value: string | null | undefined) {
    if (value === null || value === undefined || value === "") {
        return "Not reported";
    }

    return String(value)
        .toLowerCase()
        .replace(/_/g, " ")
        .replace(/\b\w/g, (character) =>
            character.toUpperCase(),
        );
}


function isMetaTrader4(value: string | null | undefined) {
    const normalized = normalizeProviderIdentity(value);
    return normalized === "mt4" || normalized === "metatrader 4";
}
