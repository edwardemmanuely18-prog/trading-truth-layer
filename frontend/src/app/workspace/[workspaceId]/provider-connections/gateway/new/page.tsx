
"use client";

import { useEffect, useMemo, useState } from "react";
import { useParams, useRouter, useSearchParams } from "next/navigation";

import Navbar from "../../../../../../components/Navbar";
import ProviderSetupHeader from "../../../../../../components/provider-connections/ProviderSetupHeader";

import ConnectionProgressDialog from "../../../../../../components/provider-connections/ConnectionProgressDialog";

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
    ["interactive_brokers", "Interactive Brokers Gateway"],
    ["binance", "Binance Spot"],
    ["bybit", "Bybit V5"],
    ["kraken", "Kraken Spot"],
    ["tradestation", "TradeStation Gateway"],
    ["fix", "FIX Gateway"],
    ["rest", "REST Gateway"],
    ["websocket", "WebSocket Gateway"],
    ["grpc", "gRPC Gateway"],
    ["openapi", "OpenAPI Gateway"],
] as const;

const OPERATIONAL_GATEWAY_PROVIDERS: ReadonlySet<string> =
    new Set<string>(
        PROVIDERS.map(([value]) => value),
    );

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

const EVIDENCE_GROUPS = [
    {
        title: "Infrastructure Evidence",
        description:
            "Gateway runtime, authentication, endpoint and account observations.",
        items: [
            { label: "Gateways", value: "gateways" },
            { label: "Sessions", value: "sessions" },
            { label: "Authentications", value: "authentications" },
            { label: "Endpoints", value: "endpoints" },
            { label: "Connections", value: "connections" },
            { label: "Accounts", value: "accounts" },
        ],
    },
    {
        title: "Market Evidence",
        description:
            "Canonical market observations available from the Gateway acquisition path.",
        items: [
            { label: "Instruments", value: "instruments" },
            { label: "Market Data", value: "market_data" },
            { label: "Quotes", value: "quotes" },
        ],
    },
    {
        title: "Trading Evidence",
        description:
            "Canonical orders, executions, positions and trade observations.",
        items: [
            { label: "Orders", value: "orders" },
            { label: "Executions", value: "executions" },
            { label: "Positions", value: "positions" },
            { label: "Trades", value: "trades" },
        ],
    },
] satisfies {
    title: string;
    description: string;
    items: {
        label: string;
        value: GatewayEvidenceCategory;
    }[];
}[];

const SYNCHRONIZATION_PROFILES = [
    {
        value: "complete_verification" as const,
        title: "Complete Verification",
        description:
            "Acquire the complete canonical Gateway evidence vocabulary required for institutional verification and due diligence.",
        recommended: true,
    },
    {
        value: "performance_analytics" as const,
        title: "Performance Analytics",
        description:
            "Prioritize trading, execution, position and market evidence used by downstream performance analytics.",
        recommended: false,
    },
    {
        value: "risk_monitoring" as const,
        title: "Risk Monitoring",
        description:
            "Prioritize account, connection, position and market evidence relevant to ongoing risk monitoring.",
        recommended: false,
    },
    {
        value: "custom" as const,
        title: "Custom Profile",
        description:
            "Use the manually selected Gateway evidence categories from the Evidence Selection section.",
        recommended: false,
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
        searchParams.get("provider")?.trim().toLowerCase() ??
        "interactive_brokers";

    const initialProvider: string =
        OPERATIONAL_GATEWAY_PROVIDERS.has(queryProvider)
            ? queryProvider
            : "interactive_brokers";

    const [provider, setProvider] =
        useState<string>(initialProvider);

    useEffect(() => {
        if (
            queryProvider &&
            !OPERATIONAL_GATEWAY_PROVIDERS.has(queryProvider)
        ) {
            router.replace(
                `/workspace/${workspaceId}/provider-connections/gateway`,
            );
        }
    }, [queryProvider, router, workspaceId]);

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

    const [creating, setCreating] =
        useState(false);

    const [progressOpen, setProgressOpen] =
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
        setCreating(false);
        setProgressOpen(false);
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
    );function showFeedback(
        state: "idle" | "success" | "error",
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
            evidenceCategories: allSelected
                ? []
                : [
                      ...ALL_GATEWAY_EVIDENCE_CATEGORIES,
                  ],
        });

        showFeedback(
            "success",
            allSelected
                ? "All Gateway evidence categories cleared."
                : "All Gateway evidence categories selected.",
        );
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

        showFeedback(
            "success",
            `${
                SYNCHRONIZATION_PROFILES.find(
                    (item) =>
                        item.value === profile,
                )?.title ?? profile
            } profile selected.`,
        );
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

    function buildDraftCredentials(): ProviderFormValues {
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
                    typeof value === "string"
                        ? value.trim()
                        : value,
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
                "success",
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

            if (workflowState !== "test_success") {
                showFeedback(
                    "error",
                    "Test the Gateway connection successfully before creating it.",
                );

                return;
            }

            setSubmitting(true);
            setCreating(true);
            setProgressOpen(true);
            setWorkflowState("creating");

            showFeedback(
                "success",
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

            showFeedback(
                "success",
                `Gateway provider connection "${response.connection_name}" created successfully.`,
            );

            setCreating(false);
            setProgressOpen(false);

            router.push(
                `/workspace/${workspaceId}/provider-connections`,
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
            setCreating(false);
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

    const progressSteps: {
        title: string;
        status:
            | "pending"
            | "running"
            | "completed"
            | "failed";
    }[] = [
        {
            title: "Submit Connection Request",
            status:
                workflowState === "creating"
                    ? "running"
                    : workflowState === "created"
                        ? "completed"
                        : workflowState === "create_failed"
                            ? "failed"
                            : "pending",
        },
        {
            title: "Gateway Processing",
            status:
                workflowState === "created"
                    ? "completed"
                    : workflowState === "create_failed"
                        ? "failed"
                        : workflowState === "creating"
                            ? "running"
                            : "pending",
        },
        {
            title: "Verification",
            status:
                workflowState === "created"
                    ? "completed"
                    : workflowState === "create_failed"
                        ? "failed"
                        : "pending",
        },
        {
            title: "Evidence Synchronization",
            status:
                workflowState === "created"
                    ? "completed"
                    : workflowState === "create_failed"
                        ? "failed"
                        : workflowState === "creating"
                            ? "running"
                            : "pending",
        },
        {
            title: "Provider Connection",
            status:
                workflowState === "created"
                    ? "completed"
                    : workflowState === "create_failed"
                        ? "failed"
                        : "pending",
        },
    ];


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
        setCreating(false);
        setProgressOpen(false);
        setWorkflowState("idle");
        setTestResponse(null);

        showFeedback(
            "success",
            "Gateway connection form reset to its default configuration.",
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
                                        onChange={() => updateConfiguration({ environment: "demo" })} className="mr-2" />
                                    <span className="font-semibold text-slate-900">Development / demo</span>
                                    <span className="mt-1 block pl-5 text-[10px] leading-4 text-slate-500">Provider test, sandbox or paper endpoint.</span>
                                </label>
                                <label className={"cursor-pointer rounded-lg border p-3 text-xs transition " + (configuration.environment === "live" ? "border-blue-300 bg-blue-50" : "border-slate-200 bg-white hover:border-slate-300")}>
                                    <input type="radio" name="environment" value="live" checked={configuration.environment === "live"}
                                        onChange={() => updateConfiguration({ environment: "live" })} className="mr-2" />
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

                {/* ====================================================== */}
                {/* Evidence Selection */}
                {/* ====================================================== */}

                <section className="mt-5 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:p-5">
                    <div className="flex flex-col gap-5 lg:flex-row lg:items-start lg:justify-between">
                        <div>
                            <h2 className="text-base font-semibold tracking-tight text-slate-950">
                                Evidence Selection
                            </h2>

                            <p className="mt-1.5 max-w-4xl text-xs leading-5 text-slate-500">
                                Select the canonical Gateway evidence categories
                                that should be included in the connection's
                                acquisition scope.
                            </p>
                        </div>

                        <button
                            type="button"
                            onClick={handleSelectAllEvidence}
                            className="rounded-lg border px-5 py-2 text-sm font-medium hover:bg-slate-100"
                        >
                            {configuration.evidenceCategories.length ===
                            ALL_GATEWAY_EVIDENCE_CATEGORIES.length
                                ? "Clear All"
                                : "Select All"}
                        </button>
                    </div>

                    <div className="mt-10 grid gap-6 lg:grid-cols-3">
                        {EVIDENCE_GROUPS.map(
                            (group) => (
                                <EvidenceGroup
                                    key={group.title}
                                    title={group.title}
                                    description={
                                        group.description
                                    }
                                    items={group.items}
                                    selectedCategories={
                                        configuration.evidenceCategories
                                    }
                                    onToggle={
                                        toggleEvidenceCategory
                                    }
                                />
                            ),
                        )}
                    </div>
                </section>

                {/* ====================================================== */}
                {/* Synchronization Profile */}
                {/* ====================================================== */}

                <section className="mt-5 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:p-5">
                    <div>
                        <h2 className="text-base font-semibold tracking-tight text-slate-950">
                            Synchronization Profile
                        </h2>

                        <p className="mt-1.5 max-w-4xl text-xs leading-5 text-slate-500">
                            Profiles provide a predefined Gateway evidence
                            acquisition scope. Selecting a profile updates the
                            evidence selection above.
                        </p>
                    </div>

                    <div className="mt-10 grid gap-6 lg:grid-cols-2">
                        {SYNCHRONIZATION_PROFILES.map(
                            (profile) => (
                                <ProfileCard
                                    key={profile.value}
                                    title={profile.title}
                                    description={
                                        profile.description
                                    }
                                    recommended={
                                        profile.recommended
                                    }
                                    selected={
                                        configuration.synchronizationProfile ===
                                        profile.value
                                    }
                                    onSelect={() =>
                                        handleSelectProfile(
                                            profile.value,
                                        )
                                    }
                                />
                            ),
                        )}
                    </div>
                </section>

                {/* ====================================================== */}
                {/* Connection Actions */}
                {/* ====================================================== */}

                <section className="mt-5 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:p-5">
                    <div>
                        <h2 className="text-base font-semibold tracking-tight text-slate-950">
                            Connection Actions
                        </h2>

                        <p className="mt-1.5 max-w-4xl text-xs leading-5 text-slate-500">
                            Execute the Gateway Engine provider connection workflow.
                            Test Connection performs the authenticated backend test
                            against the selected provider. Create Provider Connection
                            is enabled only after a successful provider test.
                        </p>
                    </div>





                    {actionFeedback.state !== "idle" ? (
                        <div
                            className={`mt-6 rounded-xl border p-5 ${
                                actionFeedback.state === "success"
                                    ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                                    : "border-red-200 bg-red-50 text-red-800"
                            }`}
                        >
                            <div className="flex items-center gap-3">
                                <span className="font-bold">
                                    {actionFeedback.state === "success"
                                        ? "✓"
                                        : "!"}
                                </span>

                                <span className="font-medium">
                                    {actionFeedback.message}
                                </span>
                            </div>
                        </div>
                    ) : null}

                    {testResponse ? (
                        <div className="mt-6 rounded-xl border border-slate-200 bg-white p-6">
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

                            <div className="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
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

                    <div className="mt-10 flex flex-wrap gap-4">
                        <button
                            type="button"
                            onClick={handleTestConnection}
                            disabled={submitting}
                            className="rounded-xl border px-6 py-3 font-medium hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                            {workflowState === "testing"
                                ? "Testing Connection..."
                                : "Test Connection"}
                        </button>

                        <button
                            type="button"
                            onClick={handleCreateConnection}
                            disabled={
                                submitting ||
                                workflowState !== "test_success"
                            }
                            className="rounded-xl bg-slate-900 px-8 py-3 font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                            {workflowState === "creating"
                                ? "Creating Connection..."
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
                            className="rounded-xl border px-6 py-3 font-medium hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                            Cancel
                        </button>

                        <button
                            type="button"
                            onClick={handleReset}
                            disabled={submitting}
                            className="rounded-xl border border-red-300 px-6 py-3 font-medium text-red-600 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                            Reset Form
                        </button>
                    </div>


                </section>
            </div>

            <ConnectionProgressDialog
                open={progressOpen && creating}
                title="Creating Gateway Provider Connection"
                message="Gateway Engine is executing the institutional provider connection workflow."
                onClose={() => setProgressOpen(false)}
                steps={progressSteps}
            />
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

function EvidenceGroup({
    title,
    description,
    items,
    selectedCategories,
    onToggle,
}: {
    title: string;
    description: string;
    items: {
        label: string;
        value: GatewayEvidenceCategory;
    }[];
    selectedCategories: GatewayEvidenceCategory[];
    onToggle: (
        category: GatewayEvidenceCategory,
    ) => void;
}) {
    return (
        <div className="rounded-xl border bg-slate-50 p-6">
            <div className="text-xl font-semibold text-slate-900">
                {title}
            </div>

            <div className="mt-2 text-sm leading-6 text-slate-500">
                {description}
            </div>

            <div className="mt-6 space-y-4">
                {items.map((item) => (
                    <label
                        key={item.value}
                        className="flex cursor-pointer items-center justify-between gap-4"
                    >
                        <span className="text-sm font-medium text-slate-700">
                            {item.label}
                        </span>

                        <input
                            type="checkbox"
                            checked={selectedCategories.includes(
                                item.value,
                            )}
                            onChange={() =>
                                onToggle(
                                    item.value,
                                )
                            }
                            className="h-4 w-4"
                        />
                    </label>
                ))}
            </div>
        </div>
    );
}

function ProfileCard({
    title,
    description,
    recommended = false,
    selected = false,
    onSelect,
}: {
    title: string;
    description: string;
    recommended?: boolean;
    selected?: boolean;
    onSelect: () => void;
}) {
    return (
        <div
            className={`rounded-xl border p-6 ${
                selected
                    ? "border-slate-900 bg-slate-100"
                    : "bg-slate-50"
            }`}
        >
            <div className="flex items-center justify-between gap-4">
                <div className="text-xl font-semibold text-slate-900">
                    {title}
                </div>

                {recommended ? (
                    <div className="rounded-full bg-emerald-100 px-3 py-1 text-xs font-semibold text-emerald-700">
                        RECOMMENDED
                    </div>
                ) : null}
            </div>

            <div className="mt-4 text-sm leading-7 text-slate-600">
                {description}
            </div>

            <button
                type="button"
                onClick={onSelect}
                className="mt-8 rounded-lg bg-slate-900 px-5 py-2 text-sm font-medium text-white hover:bg-slate-800"
            >
                {selected
                    ? "Selected"
                    : "Select Profile"}
            </button>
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
