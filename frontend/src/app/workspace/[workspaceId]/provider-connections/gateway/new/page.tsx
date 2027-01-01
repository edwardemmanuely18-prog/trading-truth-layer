
"use client";

import { useEffect, useMemo, useState } from "react";
import { useParams, useRouter, useSearchParams } from "next/navigation";

import Navbar from "../../../../../../components/Navbar";
import { getGatewayProviderFormDefinition } from "../../../../../../components/provider-connections/forms/gateway/GatewayEngineProviderForm";
import ProviderSetupHeader from "../../../../../../components/provider-connections/ProviderSetupHeader";
import ProviderSetupUnavailable from "../../../../../../components/provider-connections/ProviderSetupUnavailable";


import {
    getInitialProviderFormValues,
    getProviderFormDefinition,
    ProviderConnectionForm,
    validateProviderConfiguration,
    type ProviderFormValues,
} from "../../../../../../components/provider-connections/forms";

import {
    testGatewayConnection,
    createGatewayConnection,
} from "../../../../../../lib/api";
import { evaluateProviderRuntimeReadiness } from "../../../../../../lib/providerRuntimeCapability";

type Environment = "demo" | "live";

type SynchronizationMode =
    | "manual"
    | "automatic"
    | "scheduled";

type InitialSynchronization =
    | "historical"
    | "historical_only"
    | "live_only";

type SynchronizationFrequency =
    | "5"
    | "15"
    | "30"
    | "60"
    | "daily";

type SynchronizationProfile =
    | "complete_verification"
    | "performance_analytics"
    | "risk_monitoring"
    | "custom";

type GatewayEvidenceCategory =
    | "gateways"
    | "sessions"
    | "authentications"
    | "endpoints"
    | "connections"
    | "accounts"
    | "instruments"
    | "market_data"
    | "quotes"
    | "orders"
    | "executions"
    | "positions"
    | "trades";

type VerificationConfiguration = {
    validateProviderCredentials: boolean;
    verifyProviderIdentity: boolean;
    verifyGatewaySession: boolean;
    validateEndpointIdentity: boolean;
    verifyEvidenceTranslation: boolean;
};

type SecurityConfiguration = {
    encryptedCredentialStorage: boolean;
    secureConnectorSession: boolean;
    enableRuntimeHealthMonitoring: boolean;
    publishVerificationEvents: boolean;
    requireSuccessfulVerification: boolean;
};

type SynchronizationConfiguration = {
    mode: SynchronizationMode;
    frequency: SynchronizationFrequency;
    initialSynchronization: InitialSynchronization;
    incrementalSynchronization: boolean;
    automaticRetry: boolean;
    healthMonitoring: boolean;
    publishEvidenceAutomatically: boolean;
    notifyVerificationRuntime: boolean;
};

type GatewayConnectionConfiguration = {
    connectionName: string;
    description: string;
    environment: Environment;

    synchronizationProfile: SynchronizationProfile;

    evidenceCategories: GatewayEvidenceCategory[];

    synchronization: SynchronizationConfiguration;

    verification: VerificationConfiguration;

    security: SecurityConfiguration;
};

const PROVIDERS = [
    ["interactive_brokers", "Interactive Brokers"],
    ["binance", "Binance"],
    ["bybit", "Bybit"],
    ["kraken", "Kraken"],
    ["tradestation", "TradeStation"],
] as const;



const ALL_GATEWAY_EVIDENCE_CATEGORIES: GatewayEvidenceCategory[] = [
    "gateways",
    "sessions",
    "authentications",
    "endpoints",
    "connections",
    "accounts",
    "instruments",
    "market_data",
    "quotes",
    "orders",
    "executions",
    "positions",
    "trades",
];

const GATEWAY_EVIDENCE_OPTIONS: {
    label: string;
    value: GatewayEvidenceCategory;
}[] = [
    { label: "Gateways", value: "gateways" },
    { label: "Sessions", value: "sessions" },
    { label: "Authentications", value: "authentications" },
    { label: "Endpoints", value: "endpoints" },
    { label: "Connections", value: "connections" },
    { label: "Accounts", value: "accounts" },
    { label: "Instruments", value: "instruments" },
    { label: "Market Data", value: "market_data" },
    { label: "Quotes", value: "quotes" },
    { label: "Orders", value: "orders" },
    { label: "Executions", value: "executions" },
    { label: "Positions", value: "positions" },
    { label: "Trades", value: "trades" },
];

const SYNCHRONIZATION_PROFILES = [
    {
        value: "complete_verification" as const,
        title: "Complete Verification",
    },
    {
        value: "performance_analytics" as const,
        title: "Performance Analytics",
    },
    {
        value: "risk_monitoring" as const,
        title: "Risk Monitoring",
    },
    {
        value: "custom" as const,
        title: "Custom Profile",
    },
];

const DEFAULT_CONNECTION_CONFIGURATION: GatewayConnectionConfiguration = {
    connectionName: "",
    description: "",
    environment: "demo",

    synchronizationProfile: "complete_verification",

    evidenceCategories: [
        ...ALL_GATEWAY_EVIDENCE_CATEGORIES,
    ],

    synchronization: {
        mode: "manual",
        frequency: "15",
        initialSynchronization: "historical",
        incrementalSynchronization: true,
        automaticRetry: true,
        healthMonitoring: true,
        publishEvidenceAutomatically: true,
        notifyVerificationRuntime: true,
    },

    verification: {
        validateProviderCredentials: true,
        verifyProviderIdentity: true,
        verifyGatewaySession: true,
        validateEndpointIdentity: true,
        verifyEvidenceTranslation: true,
    },

    security: {
        encryptedCredentialStorage: true,
        secureConnectorSession: true,
        enableRuntimeHealthMonitoring: true,
        publishVerificationEvents: true,
        requireSuccessfulVerification: true,
    },
};

export default function GatewayProviderConnectionNewPage() {
    const params = useParams<{ workspaceId: string }>();
    const searchParams = useSearchParams();
    const router = useRouter();

    const workspaceId = Number(params.workspaceId);

    const queryProvider =
        searchParams.get("provider")?.trim() ?? "interactive_brokers";
    const gatewayProviderDefinition = useMemo(
        () => getGatewayProviderFormDefinition(queryProvider),
        [queryProvider],
    );
    const providerReadiness = useMemo(
        () => evaluateProviderRuntimeReadiness(queryProvider, "gateway"),
        [queryProvider],
    );
    const providerAvailable =
        gatewayProviderDefinition.fields.length > 0 &&
        providerReadiness.new_connection_eligible;
    const initialProvider = providerAvailable
        ? gatewayProviderDefinition.provider
        : queryProvider;

    const [provider, setProvider] =
        useState<string>(initialProvider);

    const [configuration, setConfiguration] =
        useState<GatewayConnectionConfiguration>(
            DEFAULT_CONNECTION_CONFIGURATION,
        );

    const [credentials, setCredentials] =
        useState<ProviderFormValues>(() =>
            getInitialProviderFormValues(
                initialProvider,
                "gateway",
            ),
        );
    const [credentialReference, setCredentialReference] = useState("");

    const [actionFeedback, setActionFeedback] =
        useState<{
            state:
                | "idle"
                | "working"
                | "success"
                | "error";
            message: string;
        }>({
            state: "idle",
            message: "",
        });

    type ConnectionWorkflowState =
        | "idle"
        | "testing"
        | "test_success"
        | "test_failed"
        | "creating"
        | "created"
        | "create_failed";

    const [submitting, setSubmitting] =
        useState(false);



    const [workflowState, setWorkflowState] =
        useState<ConnectionWorkflowState>("idle");

    const [testResponse, setTestResponse] =
        useState<
            Awaited<
                ReturnType<typeof testGatewayConnection>
            > | null
        >(null);

    useEffect(() => {
        setProvider(initialProvider);

        setCredentials(
            getInitialProviderFormValues(
                initialProvider,
                "gateway",
            ),
        );
        setCredentialReference("");

        setSubmitting(false);
        setWorkflowState("idle");
        setTestResponse(null);
    }, [initialProvider]);

    const providerFormDefinition = useMemo(
        () =>
            getProviderFormDefinition(
                provider,
                "gateway",
            ),
        [provider],
    );

    const normalizedProvider = provider.trim().toLowerCase().replace(/[\s-]+/g, "_");
    const isIbkrProvider = [
        "interactive_brokers",
        "interactive_brokers_gateway",
        "ibkr",
        "ibkr_gateway",
        "tws",
        "trader_workstation",
    ].includes(normalizedProvider);
    const isPairedIbkr = isIbkrProvider && !String(credentials.host ?? "").trim();

    function updateProviderEnvironment(nextEnvironment: Environment) {
        const previousEnvironment = configuration.environment;
        if (nextEnvironment === previousEnvironment) return;

        setConfiguration((previous) => ({
            ...previous,
            environment: nextEnvironment,
        }));

        if (isIbkrProvider) {
            const previousDefaultPort = previousEnvironment === "live" ? "4001" : "4002";
            const nextDefaultPort = nextEnvironment === "live" ? "4001" : "4002";
            setCredentials((previous) => {
                const currentPort = String(previous.port ?? "").trim();
                // Switch only an empty or untouched environment default. An
                // institution's explicitly configured non-default API port is
                // retained when the environment selector changes.
                if (currentPort && currentPort !== previousDefaultPort) {
                    return previous;
                }
                return { ...previous, port: nextDefaultPort };
            });
        }

        // A Gateway test is environment-specific. Never carry a Paper test
        // result forward after the customer selects Live, or vice versa.
        setWorkflowState("idle");
        setTestResponse(null);
    }

    function showFeedback(
        state: "idle" | "working" | "success" | "error",
        message: string,
    ) {
        setActionFeedback({
            state,
            message,
        });
    }

    function changeProvider(
        nextProvider: string,
    ) {
        setProvider(nextProvider);

        setCredentials(
            getInitialProviderFormValues(
                nextProvider,
                "gateway",
            ),
        );
        setCredentialReference("");

        setWorkflowState("idle");
        setTestResponse(null);

        showFeedback(
            "success",
            "Gateway provider selection updated.",
        );
    }

    function updateConfiguration(
        updates: Partial<GatewayConnectionConfiguration>,
    ) {
        setConfiguration((previous) => ({
            ...previous,
            ...updates,
        }));
    }

    function updateSynchronization(
        updates: Partial<SynchronizationConfiguration>,
    ) {
        setConfiguration((previous) => ({
            ...previous,
            synchronization: {
                ...previous.synchronization,
                ...updates,
            },
        }));
    }

    function updateVerification(
        updates: Partial<VerificationConfiguration>,
    ) {
        setConfiguration((previous) => ({
            ...previous,
            verification: {
                ...previous.verification,
                ...updates,
            },
        }));
    }

    function updateSecurity(
        updates: Partial<SecurityConfiguration>,
    ) {
        setConfiguration((previous) => ({
            ...previous,
            security: {
                ...previous.security,
                ...updates,
            },
        }));
    }

    function toggleEvidenceCategory(
        category: GatewayEvidenceCategory,
    ) {
        setConfiguration((previous) => {
            const exists =
                previous.evidenceCategories.includes(
                    category,
                );

            return {
                ...previous,
                synchronizationProfile: "custom",
                evidenceCategories: exists
                    ? previous.evidenceCategories.filter(
                          (item) =>
                              item !== category,
                      )
                    : [
                          ...previous.evidenceCategories,
                          category,
                      ],
            };
        });
    }

    function handleSelectAllEvidence() {
        const allSelected =
            configuration.evidenceCategories.length ===
            ALL_GATEWAY_EVIDENCE_CATEGORIES.length;

        updateConfiguration({
            synchronizationProfile: "custom",
            evidenceCategories: allSelected
                ? []
                : [
                      ...ALL_GATEWAY_EVIDENCE_CATEGORIES,
                  ],
        });
        setActionFeedback({ state: "idle", message: "" });
    }

    function handleSelectProfile(
        profile: SynchronizationProfile,
    ) {
        const profileCategories: Record<
            SynchronizationProfile,
            GatewayEvidenceCategory[]
        > = {
            complete_verification: [
                ...ALL_GATEWAY_EVIDENCE_CATEGORIES,
            ],

            performance_analytics: [
                "instruments",
                "market_data",
                "quotes",
                "orders",
                "executions",
                "positions",
                "trades",
            ],

            risk_monitoring: [
                "gateways",
                "sessions",
                "connections",
                "accounts",
                "market_data",
                "quotes",
                "positions",
            ],

            custom: configuration.evidenceCategories,
        };

        updateConfiguration({
            synchronizationProfile: profile,
            evidenceCategories: [
                ...profileCategories[profile],
            ],
        });

        setActionFeedback({ state: "idle", message: "" });
    }

    function formatEnvironment(
        value: Environment,
    ) {
        return value === "demo"
            ? "Demo"
            : "Live";
    }

    function formatSynchronizationMode(
        value: SynchronizationMode,
    ) {
        switch (value) {
            case "automatic":
                return "Automatic";

            case "scheduled":
                return "Scheduled";

            case "manual":
            default:
                return "Manual";
        }
    }

    function formatInitialSynchronization(
        value: InitialSynchronization,
    ) {
        switch (value) {
            case "historical":
                return "Historical + Live";

            case "historical_only":
                return "Historical Only";

            case "live_only":
                return "Live Only";

            default:
                return value;
        }
    }

    function formatProfile(
        value: SynchronizationProfile,
    ) {
        switch (value) {
            case "complete_verification":
                return "Complete Verification";

            case "performance_analytics":
                return "Performance Analytics";

            case "risk_monitoring":
                return "Risk Monitoring";

            case "custom":
                return "Custom Profile";

            default:
                return value;
        }
    }

    function formatBoolean(
        value: boolean,
    ) {
        return value
            ? "Enabled"
            : "Disabled";
    }

    function getProviderDisplayName() {
        return (
            PROVIDERS.find(
                ([value]) =>
                    value === provider,
            )?.[1] ?? provider
        );
    }

    function validateCurrentConfiguration() {
        if (!Number.isFinite(workspaceId)) {
            showFeedback(
                "error",
                "Invalid workspace identifier.",
            );

            return false;
        }

        if (!provider) {
            showFeedback(
                "error",
                "No Gateway provider has been selected.",
            );

            return false;
        }

        if (!configuration.connectionName.trim()) {
            showFeedback(
                "error",
                "Connection name is required.",
            );

            return false;
        }

        if (
            configuration.evidenceCategories.length ===
            0
        ) {
            showFeedback(
                "error",
                "At least one Gateway evidence category must be selected.",
            );

            return false;
        }

        const providerValidationError =
            validateProviderConfiguration(
                provider,
                credentials,
                "gateway",
            );

        if (providerValidationError) {
            showFeedback(
                "error",
                providerValidationError,
            );

            return false;
        }

        if (
            providerFormDefinition.credentialReference?.required &&
            !credentialReference.trim()
        ) {
            showFeedback(
                "error",
                "A server-side credential reference is required. Do not enter passwords, API keys or tokens here.",
            );
            return false;
        }

        return true;
    }

    function buildSubmittedCredentials(): ProviderFormValues {
        const sensitiveName = /password|passwd|username|user_name|login|api.?key|api.?secret|client.?secret|access.?token|refresh.?token|authorization|private.?key|passphrase|flex.?token|secret/i;
        const sensitiveFields = new Set(
            providerFormDefinition.fields
                .filter((field) => field.sensitive || field.type === "password")
                .map((field) => field.name),
        );
        return Object.fromEntries(
            Object.entries(credentials)
                .filter(([key]) => !sensitiveFields.has(key) && !sensitiveName.test(key))
                .map(([key, value]) => [
                    key,
                    typeof value === "string" ? value.trim() : value,
                ]),
        );
    }

    async function handleTestConnection() {
        try {
            if (!validateCurrentConfiguration()) {
                return;
            }

            setTestResponse(null);
            setSubmitting(true);
            setWorkflowState("testing");

            showFeedback(
                "working",
                "Testing Gateway provider connection...",
            );

            const response =
                await testGatewayConnection(
                    workspaceId,
                    {
                        provider,
                        connection_name:
                            configuration.connectionName.trim(),
                        environment:
                            configuration.environment,
                        synchronization_profile:
                            configuration.synchronizationProfile,
                        evidence_categories:
                            configuration.evidenceCategories,
                        credentials:
                            buildSubmittedCredentials(),
                        credential_reference: credentialReference.trim() || undefined,
                    },
                );

            console.log(
                "Gateway provider connection test response:",
                response,
            );

            setTestResponse(response);

            if (!response.success) {
                setWorkflowState("test_failed");

                showFeedback(
                    "error",
                    response.message ||
                        "Gateway provider connection test failed.",
                );

                return;
            }

            setWorkflowState("test_success");

            showFeedback(
                "success",
                response.message ||
                    "Gateway provider connection test completed successfully.",
            );
        } catch (error) {
            console.error(
                "Gateway provider connection test failed:",
                error,
            );

            setWorkflowState("test_failed");

            showFeedback(
                "error",
                error instanceof Error
                    ? error.message
                    : "Unable to test Gateway provider connection.",
            );
        } finally {
            setSubmitting(false);
        }
    }

    async function handleCreateConnection() {
        try {
            if (!validateCurrentConfiguration()) {
                return;
            }

            if (!isPairedIbkr && workflowState !== "test_success") {
                showFeedback(
                    "error",
                    "Test the Gateway connection successfully before creating a direct connection.",
                );
                return;
            }

            setSubmitting(true);
            setWorkflowState("creating");

            showFeedback(
                "working",
                "Creating Gateway provider connection...",
            );

            const response =
                await createGatewayConnection(
                    workspaceId,
                    {
                        provider,
                        connection_name:
                            configuration.connectionName.trim(),
                        environment:
                            configuration.environment,
                        synchronization_profile:
                            configuration.synchronizationProfile,
                        evidence_categories:
                            configuration.evidenceCategories,
                        credentials:
                            buildSubmittedCredentials(),
                        credential_reference: credentialReference.trim() || undefined,
                    },
                );

            console.log(
                "Gateway provider connection created:",
                response,
            );

            if (!response?.id) {
                setWorkflowState("create_failed");

                showFeedback(
                    "error",
                    "Gateway provider connection creation returned an invalid response.",
                );

                return;
            }

            setWorkflowState("created");

            // The backend is authoritative: an environment-backed IBKR_HOST
            // or credential reference may keep this connection on direct mode
            // even when the browser host field is empty.
            const responseIsPairedIbkr = response.bridge_mode === "paired_https";
            showFeedback(
                "success",
                responseIsPairedIbkr
                    ? `Gateway connection "${response.connection_name}" created. Download and run the TTL IBKR Bridge, then verify the saved connection.`
                    : `Gateway provider connection "${response.connection_name}" created successfully.`,
            );

            router.push(
                responseIsPairedIbkr
                    ? `/workspace/${workspaceId}/provider-connections/${encodeURIComponent(response.id)}`
                    : `/workspace/${workspaceId}/provider-connections`,
            );
        } catch (error) {
            console.error(
                "Gateway provider connection creation failed:",
                error,
            );

            setWorkflowState("create_failed");

            showFeedback(
                "error",
                error instanceof Error
                    ? error.message
                    : "Unable to create Gateway provider connection.",
            );
        } finally {
            setSubmitting(false);
        }
    }

    function getConnectionStatusLabel(): string {
        switch (workflowState) {
            case "testing":
                return "Testing";

            case "test_success":
                return "Test Successful";

            case "test_failed":
                return "Test Failed";

            case "creating":
                return "Creating";

            case "created":
                return "Created";

            case "create_failed":
                return "Creation Failed";

            case "idle":
            default:
                return "Not Tested";
        }
    }




    function handleReset() {
        setConfiguration({
            ...DEFAULT_CONNECTION_CONFIGURATION,
            synchronization: {
                ...DEFAULT_CONNECTION_CONFIGURATION.synchronization,
            },
            verification: {
                ...DEFAULT_CONNECTION_CONFIGURATION.verification,
            },
            security: {
                ...DEFAULT_CONNECTION_CONFIGURATION.security,
            },
            evidenceCategories: [
                ...DEFAULT_CONNECTION_CONFIGURATION.evidenceCategories,
            ],
        });

        setCredentials(
            getInitialProviderFormValues(
                provider,
                "gateway",
            ),
        );

        setSubmitting(false);
        setWorkflowState("idle");
        setTestResponse(null);

        showFeedback(
            "success",
            "Gateway connection form reset to its default configuration.",
        );
    }

    if (!providerAvailable) {
        return (
            <div className="min-h-screen bg-slate-50">
                <Navbar />
                <main className="mx-auto max-w-[1440px] px-5 py-6 sm:px-7 lg:px-9">
                    <ProviderSetupUnavailable
                        engineLabel="Gateway Engine"
                        provider={queryProvider}
                        backHref={`/workspace/${workspaceId}/provider-connections/gateway`}
                    />
                </main>
            </div>
        );
    }

    return (
        <div className="min-h-screen bg-slate-50">
            <Navbar />

            <div className="mx-auto max-w-[1440px] px-5 pb-12 pt-6 sm:px-7 lg:px-9">
                {/* ====================================================== */}
                <ProviderSetupHeader
                    workspaceId={workspaceId}
                    engineLabel="Gateway Engine"
                    provider={getProviderDisplayName()}
                    title="Create gateway provider connection"
                    description="Configure the provider endpoint and its server-side credential reference, test the connection, then create the workspace connection."
                    backHref={`/workspace/${workspaceId}/provider-connections/gateway`}
                    steps={[
                        { title: "Connection identity", instruction: "Give the connection a recognizable name and select the provider environment." },
                        { title: "Provider configuration", instruction: "Enter only the provider-specific endpoint fields and a server-side credential reference when required." },
                        { title: "Test connection", instruction: "Run the Gateway test and review its authentication, endpoint and discovery result." },
                        { title: "Create connection", instruction: "Create the workspace record after the provider test succeeds." },
                    ]}
                />

                {/* Connection Details */}
                <section className="mt-5 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:p-5">
                    <div className="mb-4">
                        <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">Connection identity</p>
                        <h2 className="mt-1 text-base font-semibold tracking-tight text-slate-950">Name and environment</h2>
                        <p className="mt-1 text-xs leading-5 text-slate-500">This identifies the connection in the current workspace. Provider-specific endpoint values are configured below.</p>
                    </div>
                    <div className="grid gap-4 lg:grid-cols-2">
                        <div>
                            <label className="mb-2 block text-xs font-semibold text-slate-700" htmlFor="gateway-connection-name">Connection name</label>
                            <input id="gateway-connection-name" type="text" value={configuration.connectionName}
                                onChange={(event) => updateConfiguration({ connectionName: event.target.value })}
                                placeholder="Example: IBKR Gateway Main"
                                className="w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100" />
                        </div>
                        <fieldset>
                            <legend className="mb-2 block text-xs font-semibold text-slate-700">Provider environment</legend>
                            <div className="grid grid-cols-2 gap-2">
                                <label className={"cursor-pointer rounded-lg border p-3 text-xs transition " + (configuration.environment === "demo" ? "border-blue-300 bg-blue-50" : "border-slate-200 bg-white hover:border-slate-300")}>
                                    <input type="radio" name="environment" value="demo" checked={configuration.environment === "demo"}
                                        onChange={() => updateProviderEnvironment("demo")} className="mr-2" />
                                    <span className="font-semibold text-slate-900">Development / demo</span>
                                    <span className="mt-1 block pl-5 text-[10px] leading-4 text-slate-500">Provider test, sandbox or paper endpoint.</span>
                                </label>
                                <label className={"cursor-pointer rounded-lg border p-3 text-xs transition " + (configuration.environment === "live" ? "border-blue-300 bg-blue-50" : "border-slate-200 bg-white hover:border-slate-300")}>
                                    <input type="radio" name="environment" value="live" checked={configuration.environment === "live"}
                                        onChange={() => updateProviderEnvironment("live")} className="mr-2" />
                                    <span className="font-semibold text-slate-900">Live</span>
                                    <span className="mt-1 block pl-5 text-[10px] leading-4 text-slate-500">Production provider endpoint.</span>
                                </label>
                            </div>
                        </fieldset>
                    </div>
                </section>

                {/* Provider Credentials */}
                {/* ====================================================== */}

                <section className="mt-5 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:p-5">
                    <div className="flex flex-col gap-5 lg:flex-row lg:items-start lg:justify-between">
                        <div>
                            <h2 className="text-base font-semibold tracking-tight text-slate-950">
                                Provider Credentials
                            </h2>

                            <p className="mt-1.5 max-w-4xl text-xs leading-5 text-slate-500">
                                Enter only the fields defined by the registered
                                Gateway provider form. Provider-specific
                                authentication and endpoint requirements remain
                                encapsulated in the Gateway provider form
                                implementation.
                            </p>
                        </div>

                        <div className="rounded-full bg-amber-100 px-4 py-2 text-sm font-semibold text-amber-700">
                            {getProviderDisplayName()}
                        </div>
                    </div>

                    <div className="mt-10">
                        <ProviderConnectionForm
                            provider={provider}
                            values={credentials}
                            onChange={setCredentials}
                            definition={providerFormDefinition}
                            credentialReference={credentialReference}
                            onCredentialReferenceChange={setCredentialReference}
                        />
                    </div>

                </section>

                {/* Evidence acquisition scope */}
                <section className="mt-5 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                    <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_280px] sm:items-end">
                        <div>
                            <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">
                                Evidence acquisition scope
                            </p>
                            <h2 className="mt-1 text-base font-semibold text-slate-950">
                                Synchronization preset
                            </h2>
                            <p className="mt-1 text-xs leading-5 text-slate-500">
                                Choose the canonical Gateway evidence TTL should acquire. Selecting individual categories changes the preset to Custom.
                            </p>
                        </div>
                        <label className="block">
                            <span className="mb-1.5 block text-xs font-semibold text-slate-700">
                                Synchronization preset
                            </span>
                            <select
                                aria-label="Synchronization preset"
                                value={configuration.synchronizationProfile}
                                onChange={(event) =>
                                    handleSelectProfile(
                                        event.target.value as SynchronizationProfile,
                                    )
                                }
                                disabled={submitting}
                                className="min-h-10 w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none transition focus:border-blue-400 focus:ring-2 focus:ring-blue-100 disabled:cursor-not-allowed disabled:bg-slate-50"
                            >
                                {SYNCHRONIZATION_PROFILES.map((profile) => (
                                    <option key={profile.value} value={profile.value}>
                                        {profile.value === "custom" ? "Custom" : profile.title}
                                    </option>
                                ))}
                            </select>
                        </label>
                    </div>

                    <div className="mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
                        {GATEWAY_EVIDENCE_OPTIONS.map((item) => (
                            <label
                                key={item.value}
                                className="flex min-h-10 cursor-pointer items-center gap-2 rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 text-xs text-slate-700 transition hover:border-slate-200"
                            >
                                <input
                                    type="checkbox"
                                    checked={configuration.evidenceCategories.includes(item.value)}
                                    onChange={() => toggleEvidenceCategory(item.value)}
                                    disabled={submitting}
                                    className="h-4 w-4 shrink-0 accent-blue-700"
                                />
                                <span>{item.label}</span>
                            </label>
                        ))}
                    </div>

                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                        <p className="text-[10px] text-slate-500" aria-live="polite">
                            {configuration.evidenceCategories.length} of {ALL_GATEWAY_EVIDENCE_CATEGORIES.length} evidence categories selected.
                        </p>
                        <button
                            type="button"
                            onClick={handleSelectAllEvidence}
                            disabled={submitting}
                            className="min-h-8 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-[10px] font-semibold text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                            {configuration.evidenceCategories.length === ALL_GATEWAY_EVIDENCE_CATEGORIES.length
                                ? "Clear All"
                                : "Select All"}
                        </button>
                    </div>
                </section>

                {/* ====================================================== */}
                {/* Connection Actions */}
                {/* ====================================================== */}

                <section className="mt-5 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                    <div>
                        <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">
                            Gateway workflow
                        </p>
                        <h2 className="mt-1 text-base font-semibold text-slate-950">
                            Connection actions
                        </h2>
                        <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-500">
                            {isPairedIbkr
                                ? "Create the connection first. Then download and run the TTL IBKR Bridge beside IB Gateway; verification will discover the authenticated IBKR managed accounts."
                                : "Test the configured TWS or IB Gateway endpoint first. Creating a direct connection is enabled only after the authenticated Gateway test succeeds."}
                        </p>
                    </div>





                    {actionFeedback.state !== "idle" ? (
                        <div
                            className={`mt-4 rounded-lg border p-3 text-sm ${
                                actionFeedback.state === "working"
                                    ? "border-blue-200 bg-blue-50 text-blue-800"
                                    : actionFeedback.state === "success"
                                        ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                                        : "border-red-200 bg-red-50 text-red-800"
                            }`}
                        >
                            <div className="flex items-center gap-3">
                                {actionFeedback.state === "working" ? (
                                    <span className="h-3 w-3 animate-pulse rounded-full bg-blue-600" />
                                ) : (
                                    <span className="font-bold">
                                        {actionFeedback.state === "success" ? "✓" : "!"}
                                    </span>
                                )}

                                <span className="font-medium">
                                    {actionFeedback.message}
                                </span>
                            </div>
                        </div>
                    ) : null}

                    {testResponse ? (
                        <div className="mt-4 rounded-lg border border-slate-200 bg-white p-4">
                            <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
                                <div>
                                    <div className="text-lg font-semibold text-slate-900">
                                        Gateway Test Result
                                    </div>

                                    <p className="mt-1 text-sm leading-6 text-slate-500">
                                        Backend response from the Gateway provider
                                        connection test.
                                    </p>
                                </div>

                                <div
                                    className={`rounded-full px-3 py-1 text-xs font-semibold ${
                                        testResponse.success
                                            ? "bg-emerald-100 text-emerald-700"
                                            : "bg-red-100 text-red-700"
                                    }`}
                                >
                                    {testResponse.success
                                        ? "TEST SUCCESSFUL"
                                        : "TEST FAILED"}
                                </div>
                            </div>

                            <div className="mt-4 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                                <ResultCard
                                    label="Provider"
                                    value={
                                        testResponse.discovery?.provider ||
                                        provider
                                    }
                                />

                                <ResultCard
                                    label="Gateway"
                                    value={
                                        testResponse.discovery?.gateway_type ||
                                        "Not reported"
                                    }
                                />

                                <ResultCard
                                    label="Connection"
                                    value={
                                        testResponse.connection
                                            ?.connection_status ||
                                        "Not reported"
                                    }
                                />

                                <ResultCard
                                    label="Synchronization"
                                    value={
                                        testResponse.synchronization
                                            ?.synchronization_id ||
                                        "Not reported"
                                    }
                                />
                            </div>

                            {testResponse.message ? (
                                <div className="mt-5 rounded-lg bg-slate-50 p-4 text-sm leading-6 text-slate-600">
                                    {testResponse.message}
                                </div>
                            ) : null}
                        </div>
                    ) : null}

                    <div className="mt-5 flex flex-wrap items-center gap-2">
                        {!isPairedIbkr ? (
                            <button
                                                        type="button"
                                                        onClick={handleTestConnection}
                                                        disabled={submitting}
                                                        className="inline-flex min-h-10 items-center justify-center rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                                                    >
                                                        {workflowState === "testing"
                                                            ? "Testing Connection…"
                                                            : "Test Connection"}
                                                    </button>
                        ) : null}

                        <button
                            type="button"
                            onClick={handleCreateConnection}
                            disabled={
                                submitting ||
                                (!isPairedIbkr && workflowState !== "test_success")
                            }
                            aria-describedby="gateway-create-connection-help"
                            className="inline-flex min-h-10 items-center justify-center rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
                        >
                            {workflowState === "creating"
                                ? "Creating Connection…"
                                : "Create Provider Connection"}
                        </button>

                        <button
                            type="button"
                            onClick={() =>
                                router.push(
                                    `/workspace/${workspaceId}/provider-connections/gateway`,
                                )
                            }
                            disabled={submitting}
                            className="inline-flex min-h-10 items-center justify-center rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                            Cancel
                        </button>

                        <button
                            type="button"
                            onClick={handleReset}
                            disabled={submitting}
                            className="inline-flex min-h-10 items-center justify-center rounded-lg border border-rose-200 bg-white px-4 py-2.5 text-sm font-semibold text-rose-700 transition hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                            Reset Form
                        </button>
                    </div>
                    <p id="gateway-create-connection-help" className="mt-2 text-[10px] leading-4 text-slate-500">
                        {isPairedIbkr
                            ? "Paired IBKR: no pre-create socket test is attempted from the hosted TTL backend. Install the bridge and verify after creation."
                            : "Direct Gateway connections can be created after Test Connection succeeds."}
                    </p>


                </section>
            </div>

            
        </div>
    );
}

function StatusRow({
    label,
    value,
}: {
    label: string;
    value: string;
}) {
    return (
        <div className="flex items-center justify-between gap-5 border-b pb-3 last:border-none">
            <span className="text-sm text-slate-500">
                {label}
            </span>

            <span className="text-right font-semibold text-slate-900">
                {value}
            </span>
        </div>
    );
}

function SummaryCard({
    title,
    value,
    subtitle,
}: {
    title: string;
    value: string;
    subtitle: string;
}) {
    return (
        <div className="rounded-xl border bg-slate-50 p-6">
            <div className="text-sm text-slate-500">
                {title}
            </div>

            <div className="mt-3 text-2xl font-bold text-slate-900">
                {value}
            </div>

            <div className="mt-2 text-sm text-slate-500">
                {subtitle}
            </div>
        </div>
    );
}

function PreviewRow({
    label,
    value,
}: {
    label: string;
    value: string;
}) {
    return (
        <div className="flex items-center justify-between gap-5 border-b pb-2 last:border-none">
            <span className="text-slate-500">
                {label}
            </span>

            <span className="text-right font-semibold text-slate-900">
                {value}
            </span>
        </div>
    );
}

function BoundaryStep({
    number,
    title,
    description,
}: {
    number: string;
    title: string;
    description: string;
}) {
    return (
        <div className="rounded-xl border bg-white p-5">
            <div className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                {number}
            </div>

            <div className="mt-2 text-lg font-semibold text-slate-900">
                {title}
            </div>

            <div className="mt-2 text-sm leading-6 text-slate-500">
                {description}
            </div>
        </div>
    );
}

function ToggleRow({
    title,
    description,
    enabled,
    onChange,
}: {
    title: string;
    description: string;
    enabled: boolean;
    onChange: (
        enabled: boolean,
    ) => void;
}) {
    return (
        <div className="rounded-xl border bg-slate-50 p-5">
            <div className="flex items-center justify-between gap-6">
                <div>
                    <div className="font-semibold text-slate-900">
                        {title}
                    </div>

                    <div className="mt-2 text-sm leading-6 text-slate-500">
                        {description}
                    </div>
                </div>

                <input
                    type="checkbox"
                    checked={enabled}
                    onChange={(event) =>
                        onChange(
                            event.target.checked,
                        )
                    }
                    className="h-5 w-5"
                />
            </div>
        </div>
    );
}

function VerificationOption({
    title,
    description,
    enabled,
    onChange,
}: {
    title: string;
    description: string;
    enabled: boolean;
    onChange: (
        enabled: boolean,
    ) => void;
}) {
    return (
        <div className="rounded-xl border bg-slate-50 p-5">
            <div className="flex items-start justify-between gap-6">
                <div>
                    <div className="text-lg font-semibold text-slate-900">
                        {title}
                    </div>

                    <div className="mt-2 text-sm leading-6 text-slate-500">
                        {description}
                    </div>
                </div>

                <input
                    type="checkbox"
                    checked={enabled}
                    onChange={(event) =>
                        onChange(
                            event.target.checked,
                        )
                    }
                    className="mt-1 h-5 w-5"
                />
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
        <div className="rounded-xl border bg-slate-50 p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                {label}
            </div>

            <div className="mt-2 break-words text-sm font-semibold text-slate-900">
                {value}
            </div>
        </div>
    );
}

function ReviewCard({
    title,
    rows,
}: {
    title: string;
    rows: [string, string][];
}) {
    return (
        <div className="rounded-xl border bg-slate-50 p-6">
            <div className="text-xl font-semibold text-slate-900">
                {title}
            </div>

            <div className="mt-6 space-y-3">
                {rows.map(
                    ([label, value]) => (
                        <div
                            key={label}
                            className="flex items-center justify-between gap-5 border-b pb-2 last:border-none"
                        >
                            <span className="text-sm text-slate-500">
                                {label}
                            </span>

                            <span className="text-right font-semibold text-slate-900">
                                {value}
                            </span>
                        </div>
                    ),
                )}
            </div>
        </div>
    );
}

function WorkflowStep({
    label,
    active = false,
}: {
    label: string;
    active?: boolean;
}) {
    return (
        <div
            className={`rounded-lg border p-4 text-center ${
                active
                    ? "border-slate-900 bg-white"
                    : "bg-white"
            }`}
        >
            <div
                className={`mx-auto mb-3 h-3 w-3 rounded-full ${
                    active
                        ? "bg-slate-900"
                        : "bg-slate-300"
                }`}
            />

            <div className="text-sm font-medium text-slate-700">
                {label}
            </div>
        </div>
    );
}
