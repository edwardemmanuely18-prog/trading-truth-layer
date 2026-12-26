"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import Navbar from "../../../../../../components/Navbar";
import CTraderEnrollmentDesktopPanel from "../../../../../../components/provider-connections/CTraderEnrollmentDesktopPanel";
import NativeConnectorEnrollmentDesktopPanel from "@/components/provider-connections/NativeConnectorEnrollmentDesktopPanel";
import DesktopAgentEnrollmentPanel from "@/components/provider-connections/DesktopAgentEnrollmentPanel";
import DesktopAgentProviderSelectionPanel, { type DesktopAgentProviderSelection } from "@/components/provider-connections/DesktopAgentProviderSelectionPanel";
import ProviderSetupHeader from "../../../../../../components/provider-connections/ProviderSetupHeader";
import ProviderSetupUnavailable from "../../../../../../components/provider-connections/ProviderSetupUnavailable";


import { ProviderConnectionForm,
    getInitialProviderFormValues,
    getProviderFormDefinition,
    validateProviderConfiguration,
    type ProviderFormValues,
} from "../../../../../../components/provider-connections/forms";
import {
    apiFetch,
    testDesktopConnection,
    testPairedDesktopConnection,
    createDesktopConnection,
    bindDesktopAgentToProviderConnection,
    getTTLWindowsAgentInventory,
    enqueueTTLWindowsAgentMT5Command,
    getTTLWindowsAgentMT5CommandStatus,
    downloadDesktopBridge,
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

type EvidenceCategory =
    | "trades"
    | "orders"
    | "deals"
    | "positions"
    | "account"
    | "balance"
    | "equity"
    | "margin"
    | "buying_power"
    | "broker"
    | "server"
    | "terminal"
    | "user"
    | "symbols"
    | "prices"
    | "activity"
    | "history";


function normalizeDesktopProviderKey(value: string): string {
    return value.trim().toLowerCase().replace(/[_-]+/g, " ").replace(/\s+/g, " ");
}

const OPERATIONAL_DESKTOP_PROVIDERS = new Set([
    "MetaTrader 5",
    "MetaTrader 4",
    "cTrader",
    "NinjaTrader",
    "MotiveWave",
    "Sierra Chart",
    "MultiCharts",
    "Quantower",
    "TradeStation",
    "Trading Technologies",
    "MT4",
    "MT5",
].map(normalizeDesktopProviderKey));

export default function DesktopProviderConnectionPage() {

    const searchParams = useSearchParams();

    const router = useRouter();

    const params = useParams();

    const workspaceId = Number(params.workspaceId);

    const provider =
        searchParams.get("provider")?.trim() ?? "";

    const providerKey = normalizeDesktopProviderKey(provider);
    const providerAvailable = OPERATIONAL_DESKTOP_PROVIDERS.has(providerKey);
    const isMT5Provider = ["metatrader 5", "metatrader5", "mt5"].includes(providerKey);
    const isNinjaTraderProvider = ["ninjatrader", "ninja trader", "ninjatrader 8"].includes(providerKey);
    const isNativeEnrollmentProvider = isMT5Provider || isNinjaTraderProvider;

    function filterEvidenceCategoriesForProvider(categories: EvidenceCategory[]): EvidenceCategory[] {
        if (isNinjaTraderProvider) {
            return categories.filter((category) => ["orders", "executions", "account"].includes(category));
        }
        if (isMT5Provider) {
            return categories.filter((category) => category !== "user" && category !== "activity");
        }
        return categories;
    }

    // ============================================================
    // Desktop Connection Configuration
    // ============================================================

    type VerificationConfiguration = {
        validateProviderCredentials: boolean;
        verifyProviderIdentity: boolean;
        verifyTradingAccount: boolean;
        validateServerIdentity: boolean;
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

    type DesktopConnectionConfiguration = {
        connectionName: string;
        description: string;
        environment: Environment;

        synchronizationProfile: SynchronizationProfile;

        evidenceCategories: EvidenceCategory[];

        synchronization: SynchronizationConfiguration;

        verification: VerificationConfiguration;

        security: SecurityConfiguration;
    };

    const DEFAULT_CONNECTION_CONFIGURATION: DesktopConnectionConfiguration = {
        connectionName: "",
        description: "",
        environment: "demo",

        synchronizationProfile: "complete_verification",

        evidenceCategories: ([
            "trades",
            "orders",
            "deals",
            "positions",
            "account",
            "balance",
            "equity",
            "margin",
            "buying_power",
            "broker",
            "server",
            "terminal",
            "user",
            "symbols",
            "prices",
            "activity",
            "history",
        ] as EvidenceCategory[]).filter((category) => filterEvidenceCategoriesForProvider([category]).includes(category)),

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
            verifyTradingAccount: true,
            validateServerIdentity: true,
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

    const [configuration, setConfiguration] =
        useState<DesktopConnectionConfiguration>(
            DEFAULT_CONNECTION_CONFIGURATION,
        );

    // ============================================================
    // Provider Credentials
    // ============================================================

    const providerFormDefinition = useMemo(
        () => getProviderFormDefinition(provider, "desktop_engine"),
        [provider],
    );

    const [credentials, setCredentials] =
        useState<ProviderFormValues>(
            () => getInitialProviderFormValues(provider, "desktop_engine"),
        );

    const [credentialReference, setCredentialReference] = useState("");
    const [agentProviderSelection, setAgentProviderSelection] = useState<DesktopAgentProviderSelection | null>(null);
    const mt5LatestSelectionRef = useRef<DesktopAgentProviderSelection | null>(null);
    const handleAgentProviderSelectionChange = useCallback((selection: DesktopAgentProviderSelection | null) => {
        mt5LatestSelectionRef.current = selection;
        setAgentProviderSelection(selection);
    }, []);

    useEffect(() => {
        setCredentials(
            getInitialProviderFormValues(provider, "desktop_engine"),
        );
        // Environment-backed credential references are intentionally never
        // restored from or written into browser drafts.
        setCredentialReference("");
        mt5LatestSelectionRef.current = null;
        setAgentProviderSelection(null);
        setMt5AgentVerification(null);
        setConfiguration((previous) => ({
            ...previous,
            evidenceCategories: filterEvidenceCategoriesForProvider(previous.evidenceCategories),
        }));
    }, [provider, isMT5Provider, isNinjaTraderProvider]);

    // ============================================================
    // Runtime UI State
    // ============================================================

    type ConnectionWorkflowState =
        | "idle"
        | "testing"
        | "test_success"
        | "ready_to_create"
        | "test_failed"
        | "creating"
        | "created"
        | "waiting_for_bridge"
        | "create_failed";



    const [submitting, setSubmitting] = useState(false);

    const [workflowState, setWorkflowState] =
        useState<ConnectionWorkflowState>("idle");

    const [testResponse, setTestResponse] =
        useState<
            Awaited<ReturnType<typeof testDesktopConnection>> | null
        >(null);

    const [bridgePairingToken, setBridgePairingToken] =
        useState<string | null>(null);

    const [createdConnectionId, setCreatedConnectionId] =
        useState<string | null>(null);
    const [agentBindingOutcome, setAgentBindingOutcome] = useState<{ ok: boolean; message: string } | null>(null);
    const [mt5AgentVerification, setMt5AgentVerification] = useState<{
        accountLabel: string;
        brokerName: string | null;
        serverName: string | null;
        terminalVersion: string | null;
        checks: Array<{ name: string; passed: boolean }>;
    } | null>(null);

    const [bridgeDownloadUrl, setBridgeDownloadUrl] =
        useState<string | null>(null);

    // ============================================================
    // UI Action Feedback
    // ============================================================

    type ActionFeedbackState = "idle" | "working" | "success" | "error";

    const [actionFeedback, setActionFeedback] = useState<{
        state: ActionFeedbackState;
        message: string;
    }>({
        state: "idle",
        message: "",
    });

    function showActionFeedback(
        state: ActionFeedbackState,
        message: string,
    ) {
        setActionFeedback({
            state,
            message,
        });
    }


    async function runMT5AgentCommand(
        operation: "verify" | "acquire",
        providerConnectionId?: string,
    ) {
        if (!agentProviderSelection) {
            throw new Error("Select an approved Windows Agent, the exact MT5 installation and its account before continuing.");
        }
        if (agentProviderSelection.provider_key !== "mt5") {
            throw new Error("The selected Agent inventory entry is not a MetaTrader 5 installation.");
        }
        const selectedAccountRef = agentProviderSelection.account_ref;
        if (typeof selectedAccountRef !== "string" || selectedAccountRef.length === 0 || !agentProviderSelection.account_selection_required) {
            throw new Error("Select the exact MT5 account reported by the approved Agent before continuing.");
        }

        // Agent inventory is refreshed in the background. Never queue against
        // a stale snapshot hash or assume the selected account still belongs
        // to the same installation after a scan has advanced.
        const selection = { ...agentProviderSelection, account_ref: selectedAccountRef };
        const latest = await getTTLWindowsAgentInventory(workspaceId, selection.agent_id);
        if (!latest.available || !latest.inventory || !latest.inventory_sha256 || !/^[0-9a-f]{64}$/.test(latest.inventory_sha256)) {
            throw new Error("The approved Agent has no current, integrity-checked inventory snapshot. Keep the Agent online and reload its inventory.");
        }
        const mt5 = latest.inventory.providers.find((item) => item.provider_key === "mt5");
        const installation = mt5?.installations.find((item) => item.installation_id === selection.installation_id);
        const account = mt5?.accounts?.find((item) => item.account_ref === selection.account_ref && item.installation_ref === selection.installation_id);
        if (!installation || !account) {
            throw new Error("The selected MT5 installation or account is no longer present in the latest Agent snapshot. Reload the inventory and select it again.");
        }
        if (mt5?.readiness?.status !== "native_session_attached" || mt5.status !== "running" || account.connection_state !== "connected") {
            throw new Error("The selected MT5 terminal is installed but its explicitly consented connected session is not ready. Keep that exact terminal open, enable local read-only discovery and reload.");
        }
        if (account.environment !== "unknown" && account.environment !== configuration.environment) {
            throw new Error("The selected MT5 account environment does not match the Demo/Live connection environment.");
        }
        const refreshedSelection: DesktopAgentProviderSelection = {
            ...selection,
            provider_status: mt5.status,
            readiness: mt5.readiness,
            inventory_sha256: latest.inventory_sha256,
            account_label: account.account_label,
            account_environment: account.environment,
        };
        mt5LatestSelectionRef.current = refreshedSelection;
        setAgentProviderSelection(refreshedSelection);

        const receipt = await enqueueTTLWindowsAgentMT5Command(
            workspaceId,
            selection.agent_id,
            operation,
            {
                installation_id: selection.installation_id,
                account_ref: selection.account_ref,
                inventory_sha256: latest.inventory_sha256,
                environment: configuration.environment,
                evidence_categories: filterEvidenceCategoriesForProvider(configuration.evidenceCategories),
                history_days: 30,
                ...(providerConnectionId ? { provider_connection_id: providerConnectionId } : {}),
            },
        );

        const deadline = Date.now() + (operation === "acquire" ? 150_000 : 90_000);
        while (Date.now() < deadline) {
            const status = await getTTLWindowsAgentMT5CommandStatus(
                workspaceId,
                selection.agent_id,
                receipt.command_id,
            );
            if (status.status === "completed") {
                if (!status.result?.success || status.result.verified !== true) {
                    throw new Error(status.error_code || `The Windows Agent ${operation} operation did not pass verification.`);
                }
                if (operation === "verify") {
                    return status.result;
                }
                if (!status.result.ingestion_summary || status.result.ingestion_summary.failed > 0) {
                    throw new Error("The MT5 Agent returned evidence, but TTL did not confirm complete evidence registration.");
                }
                return status.result;
            }
            if (status.status === "failed" || status.status === "expired") {
                throw new Error(status.error_code || `The Windows Agent ${operation} command ${status.status}.`);
            }
            await new Promise((resolve) => window.setTimeout(resolve, 2000));
        }
        throw new Error(`The Windows Agent ${operation} operation did not finish before its safety timeout. The command remains auditable; refresh the Agent status before retrying.`);
    }

    function validateSelectedProvider(): boolean {
        if (!provider) {
            showActionFeedback(
                "error",
                "No desktop provider was selected. Return to Provider Connections and select a supported provider.",
            );

            return false;
        }

        return true;
    }

    function buildSubmittedCredentials(): ProviderFormValues {
        return Object.fromEntries(
            Object.entries(credentials).map(
                ([key, value]) => [
                    key,
                    typeof value === "string"
                        ? value.trim()
                        : value,
                ],
            ),
        );
    }

    function validateCredentialReference(): boolean {
        const reference = credentialReference.trim();
        const definition = providerFormDefinition.credentialReference;

        if (definition?.required && !reference) {
            showActionFeedback(
                "error",
                "A server-side credential reference is required for this provider. Do not enter passwords, API keys or tokens here.",
            );
            return false;
        }

        if (reference && !/^env:\/\/[A-Za-z_][A-Za-z0-9_]*$/.test(reference)) {
            showActionFeedback(
                "error",
                "Credential references must use the supported env://VARIABLE_NAME format.",
            );
            return false;
        }

        return true;
    }

    const providerKeyForFlow = provider.trim().toLowerCase();
    const isMT4 =
        providerKeyForFlow === "metatrader 4" ||
        providerKeyForFlow === "mt4";
    const isMT5 =
        providerKeyForFlow === "metatrader 5" ||
        providerKeyForFlow === "metatrader5" ||
        providerKeyForFlow === "mt5";
    const isMotiveWave = providerKeyForFlow === "motivewave";
    const isCTrader = providerKeyForFlow === "ctrader" || providerKeyForFlow === "c trader";
    const isTradeStation = ["tradestation", "trade station", "trade_station"].includes(providerKeyForFlow);

    async function handleDownloadBridge() {
        if (!createdConnectionId) {
            showActionFeedback("error", "Create the provider connection before downloading its bridge.");
            return;
        }
        try {
            setSubmitting(true);
            showActionFeedback("working", "Preparing your personalized bridge...");
            await downloadDesktopBridge(workspaceId, createdConnectionId, bridgeDownloadUrl ?? undefined);
            showActionFeedback("success", "Personalized bridge downloaded successfully.");
        } catch (error) {
            showActionFeedback(
                "error",
                error instanceof Error ? error.message : "Unable to download the bridge.",
            );
        } finally {
            setSubmitting(false);
        }
    }

    function toggleEvidenceCategory(
        category: EvidenceCategory,
    ) {
        if (!filterEvidenceCategoriesForProvider([category]).includes(category)) {
            return;
        }
        setConfiguration((previous) => {
            const exists = previous.evidenceCategories.includes(category);
            return {
                ...previous,
                synchronizationProfile: "custom",
                evidenceCategories: exists
                    ? previous.evidenceCategories.filter((item) => item !== category)
                    : [...previous.evidenceCategories, category],
            };
        });

        showActionFeedback(
            "success",
            `${category.replaceAll("_", " ")} evidence ${
                configuration.evidenceCategories.includes(category)
                    ? "disabled"
                    : "enabled"
            }.`,
        );
    }

    function handleSelectAllEvidence() {
        const allSelected =
            configuration.evidenceCategories.length ===
            availableEvidenceCategories.length;

        updateConfiguration({
            synchronizationProfile: "custom",
            evidenceCategories: allSelected ? [] : [...availableEvidenceCategories],
        });

        showActionFeedback(
            "success",
            allSelected
                ? "All evidence categories cleared."
                : "All evidence categories selected.",
        );
    }

    // ============================================================
    // Configuration Helpers
    // ============================================================

    function updateConfiguration(
        updates: Partial<DesktopConnectionConfiguration>,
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

    const ALL_EVIDENCE_CATEGORIES: EvidenceCategory[] = [
        "trades",
        "orders",
        "deals",
        "positions",

        "account",
        "balance",
        "equity",
        "margin",
        "buying_power",

        "broker",
        "server",
        "terminal",
        "user",

        "symbols",
        "prices",
        "activity",
        "history",
    ];

    const availableEvidenceCategories = filterEvidenceCategoriesForProvider(ALL_EVIDENCE_CATEGORIES);

    function formatSynchronizationMode(
        mode: SynchronizationMode,
    ): string {
        switch (mode) {
            case "manual":
                return "Manual";

            case "automatic":
                return "Automatic";

            case "scheduled":
                return "Scheduled";

            default:
                return mode;
        }
    }

    function formatEnvironment(
        environment: Environment,
    ): string {
        switch (environment) {
            case "demo":
                return "Demo";

            case "live":
                return "Live";

            default:
                return environment;
        }
    }

    function formatInitialSynchronization(
        mode: InitialSynchronization,
    ): string {
        switch (mode) {
            case "historical":
                return "Historical + Live";

            case "historical_only":
                return "Historical Only";

            case "live_only":
                return "Live Only";

            default:
                return mode;
        }
    }

    function formatBoolean(
        value: boolean,
    ): string {
        return value ? "Enabled" : "Disabled";
    }

    function formatProfile(
        profile: SynchronizationProfile,
    ): string {
        switch (profile) {
            case "complete_verification":
                return "Complete Verification";

            case "performance_analytics":
                return "Performance Analytics";

            case "risk_monitoring":
                return "Risk Monitoring";

            case "custom":
                return "Custom Profile";

            default:
                return profile;
        }
    }

    const EVIDENCE_GROUPS = [
        {
            title: "Trading Evidence",
            items: [
                { label: "Trades", value: "trades" },
                { label: "Orders", value: "orders" },
                { label: "Deals", value: "deals" },
                { label: "Positions", value: "positions" },
            ],
        },
        {
            title: "Account Evidence",
            items: [
                { label: "Account", value: "account" },
                { label: "Balance", value: "balance" },
                { label: "Equity", value: "equity" },
                { label: "Margin", value: "margin" },
                { label: "Buying Power", value: "buying_power" },
            ],
        },
        {
            title: "Infrastructure",
            items: [
                { label: "Broker", value: "broker" },
                { label: "Server", value: "server" },
                { label: "Terminal", value: "terminal" },
                { label: "User", value: "user" },
            ],
        },
        {
            title: "Market Evidence",
            items: [
                { label: "Symbols", value: "symbols" },
                { label: "Prices", value: "prices" },
                { label: "Activity", value: "activity" },
                { label: "History", value: "history" },
            ],
        },
    ] satisfies {
        title: string;
        items: {
            label: string;
            value: EvidenceCategory;
        }[];
    }[];

    const visibleEvidenceGroups = EVIDENCE_GROUPS.map((group) => ({
        ...group,
        items: group.items.filter((item) => filterEvidenceCategoriesForProvider([item.value]).includes(item.value)),
    })).filter((group) => group.items.length > 0);
    const PROFILE_EVIDENCE_CATEGORIES: Record<Exclude<SynchronizationProfile, "custom">, EvidenceCategory[]> = {
        complete_verification: [...ALL_EVIDENCE_CATEGORIES],
        performance_analytics: [
            "trades", "orders", "deals", "positions", "account", "balance",
            "equity", "symbols", "prices", "activity", "history",
        ],
        risk_monitoring: [
            "trades", "orders", "positions", "account", "balance", "equity",
            "margin", "buying_power", "broker", "server",
        ],
    };

    const SYNCHRONIZATION_PROFILES = [
        {
            value: "complete_verification" as const,
            title: "Complete Verification",
            description: "Acquire the full canonical evidence scope required for institutional verification and due diligence.",
            recommended: true,
        },
        {
            value: "performance_analytics" as const,
            title: "Performance Analytics",
            description: "Acquire trading activity, executions, account performance and portfolio history.",
            recommended: false,
        },
        {
            value: "risk_monitoring" as const,
            title: "Risk Monitoring",
            description: "Acquire account, balance, equity, margin, buying-power and exposure evidence.",
            recommended: false,
        },
    ];

    function selectSynchronizationProfile(profile: Exclude<SynchronizationProfile, "custom">) {
        updateConfiguration({
            synchronizationProfile: profile,
            evidenceCategories: PROFILE_EVIDENCE_CATEGORIES[profile].filter(
                (category) => availableEvidenceCategories.includes(category),
            ),
        });
        showActionFeedback("success", `${formatProfile(profile)} preset applied to the evidence selection.`);
    }

    function formatDiscoveryValue(
        value: string | null | undefined,
    ): string {
        if (value === null || value === undefined || value.trim() === "") {
            return "Not reported";
        }

        return value;
    }

    function resetForm() {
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
            getInitialProviderFormValues(provider, "desktop_engine"),
        );
        setCredentialReference("");

        setSubmitting(false);
        setWorkflowState("idle");
        setTestResponse(null);
        setBridgePairingToken(null);
        setCreatedConnectionId(null);
        setAgentBindingOutcome(null);
        setAgentProviderSelection(null);
        setMt5AgentVerification(null);
        setBridgeDownloadUrl(null);

        setActionFeedback({
            state: "idle",
            message: "",
        });
    }

    function getEnvironmentLabel(
        environment: Environment,
    ): string {
        return environment === "demo"
            ? "Demo"
            : "Live";
    }

    function getSynchronizationModeLabel(
        mode: SynchronizationMode,
    ): string {
        switch (mode) {
            case "automatic":
                return "Automatic";

            case "scheduled":
                return "Scheduled";

            case "manual":
            default:
                return "Manual";
        }
    }

    function getConnectionStatusLabel(): string {
        switch (workflowState) {
            case "testing":
                return "Testing";

            case "test_success":
                return "Test Successful";

            case "ready_to_create":
                return "Ready to Create";

            case "test_failed":
                return "Test Failed";

            case "creating":
                return "Creating";

            case "created":
                return "Created";

            case "waiting_for_bridge":
                return isMotiveWave
                    ? "Waiting for MotiveWave Bridge"
                    : "Waiting for MT4 Bridge";

            case "create_failed":
                return "Creation Failed";

            case "idle":
            default:
                return "Not Tested";
        }
    }



    async function handleTestConnection() {
        if (isNativeEnrollmentProvider) {
            showActionFeedback(
                "error",
                isNinjaTraderProvider
                    ? "Use the enrollment-first NinjaTrader panel to discover and explicitly select the account before evidence acquisition."
                    : "Use the enrollment-first native connector panel to verify account selection and complete the initial evidence-ingestion acceptance.",
            );
            return;
        }
        try {
            if (!validateSelectedProvider()) return;

            if (isMT5) {
                if (!configuration.connectionName.trim()) {
                    showActionFeedback("error", "Connection name is required before verifying the MT5 Agent session.");
                    return;
                }
                setSubmitting(true);
                setTestResponse(null);
                setMt5AgentVerification(null);
                setWorkflowState("testing");
                showActionFeedback("working", "Requesting consent-gated verification from the selected Windows Agent and MT5 terminal...");
                const result = await runMT5AgentCommand("verify");
                setMt5AgentVerification({
                    accountLabel: result.account_label || "Selected MT5 account",
                    brokerName: result.broker_name ?? null,
                    serverName: result.server_name ?? null,
                    terminalVersion: result.terminal_version ?? null,
                    checks: Array.isArray(result.checks) ? result.checks : [],
                });
                setWorkflowState("test_success");
                showActionFeedback("success", `MT5 Agent verification passed for ${result.account_label || "the selected account"}. Installation, local consent, connected session, account identity and environment checks passed.`);
                return;
            }

            if (isCTrader) {
                showActionFeedback(
                    "error",
                    "Complete cTrader OAuth authorization and explicitly select an account before running verification from the connection details page.",
                );
                return;
            }

            if (isTradeStation) {
                if (!configuration.connectionName.trim()) {
                    showActionFeedback("error", "Connection name is required before validating the TradeStation setup.");
                    return;
                }
                showActionFeedback(
                    "error",
                    "Complete TradeStation OAuth authorization and explicitly select an account before running verification from the connection details page.",
                );
                return;
            }

            if (isMT4) {
                if (!createdConnectionId) {
                    showActionFeedback("error", "Create the MT4 connection first.");
                    setWorkflowState("waiting_for_bridge");
                    return;
                }

                setTestResponse(null);
                setSubmitting(true);
                setWorkflowState("testing");
                showActionFeedback("working", "Checking the paired MT4 bridge and verifying the trading account...");

                const response = await testPairedDesktopConnection(workspaceId, createdConnectionId);


                if (!response.verified) {
                    setWorkflowState("test_failed");
                    showActionFeedback("error", response.error || "MT4 bridge verification failed.");
                    return;
                }

                setWorkflowState("test_success");
                showActionFeedback("success", "MT4 bridge paired and provider connection verified successfully.");
                return;
            }

            if (!configuration.connectionName.trim()) {
                showActionFeedback("error", "Connection name is required before testing the provider connection.");
                return;
            }

            if (!validateCredentialReference()) return;

            const providerValidationError = validateProviderConfiguration(provider, credentials, "desktop_engine");
            if (providerValidationError) {
                showActionFeedback("error", providerValidationError);
                return;
            }

            setTestResponse(null);
            setSubmitting(true);
            setWorkflowState("testing");
            showActionFeedback("working", "Testing provider connection...");

            const response = await testDesktopConnection(workspaceId, {
                provider,
                connection_name: configuration.connectionName,
                environment: configuration.environment,
                synchronization_profile: configuration.synchronizationProfile,
                evidence_categories: configuration.evidenceCategories,
                credentials: buildSubmittedCredentials(),
                credential_reference: credentialReference.trim() || undefined,
            });

            setTestResponse(response);
            if (!response.success) {
                setWorkflowState("test_failed");
                showActionFeedback("error", response.message || "Provider connection test failed.");
                return;
            }

            setWorkflowState("test_success");
            const accountSummary = response.discovery?.account_number
                ? ` Account ${response.discovery.account_number} authenticated successfully.`
                : "";
            showActionFeedback("success", `Provider connection test completed successfully.${accountSummary}`);
        } catch (error) {
            console.error("Desktop provider connection test failed:", error);
            setWorkflowState("test_failed");
            showActionFeedback("error", error instanceof Error ? error.message : "Unable to test provider connection.");
        } finally {
            setSubmitting(false);
        }
    }

    async function handleCreateConnection() {
        if (isNativeEnrollmentProvider) {
            showActionFeedback(
                "error",
                isNinjaTraderProvider
                    ? "Use the enrollment-first NinjaTrader panel to pair the Windows Agent, select an account and finalize this connection."
                    : "Use the enrollment-first native connector panel to pair the Windows Agent, select an account and finalize this MT5 connection.",
            );
            return;
        }
        if (isTradeStation) {
            showActionFeedback(
                "error",
                "TradeStation enrollment is unavailable in this release. The enrollment-first authorization, account-selection and finalization workflow is still being completed; do not create a legacy connection here.",
            );
            return;
        }
        let agentBindingFailedMessage: string | null = null;
        let selectedAgentBinding = agentProviderSelection;
        try {
            if (!validateSelectedProvider()) return;
            if (!isMT4 && !isCTrader && !isMotiveWave && workflowState !== "test_success") {
                showActionFeedback("error", "Run Test Connection successfully before creating this provider connection.");
                return;
            }
            if (!configuration.connectionName.trim()) {
                showActionFeedback("error", "Connection name is required before creating the provider connection.");
                return;
            }
            if (isMT5 && (!agentProviderSelection || !mt5AgentVerification)) {
                showActionFeedback("error", "Verify the selected MT5 installation and account through the Windows Agent before creating this connection.");
                return;
            }
            if (selectedAgentBinding?.account_selection_required && !selectedAgentBinding.account_ref) {
                showActionFeedback("error", "The selected computer reports trading accounts. Select the exact account that belongs to this new Provider Connection.");
                return;
            }
            if (selectedAgentBinding?.account_environment) {
                const accountEnvironment = selectedAgentBinding.account_environment.toLowerCase();
                const connectionEnvironment = String(configuration.environment || "").toLowerCase();
                const compatibleEnvironments: Record<string, string[]> = {
                    demo: ["demo", "sandbox", "paper"],
                    live: ["live"],
                    contest: ["contest"],
                };
                const compatible = accountEnvironment === "unknown"
                    || (compatibleEnvironments[accountEnvironment] ?? [accountEnvironment]).includes(connectionEnvironment);
                if (!compatible) {
                    showActionFeedback("error", "The selected Agent account environment does not match the connection environment. Choose a matching account or change the connection environment.");
                    return;
                }
            }

            if (isMT5) {
                setSubmitting(true);
                showActionFeedback("working", "Revalidating the exact MT5 terminal session and account immediately before creating the Provider Connection...");
                const verification = await runMT5AgentCommand("verify");
                setMt5AgentVerification({
                    accountLabel: verification.account_label || "Selected MT5 account",
                    brokerName: verification.broker_name ?? null,
                    serverName: verification.server_name ?? null,
                    terminalVersion: verification.terminal_version ?? null,
                    checks: Array.isArray(verification.checks) ? verification.checks : [],
                });
                selectedAgentBinding = mt5LatestSelectionRef.current ?? agentProviderSelection;
                if (!selectedAgentBinding) {
                    throw new Error("The MT5 Agent selection could not be refreshed. Reload the approved computer and try again.");
                }
            }

            setAgentBindingOutcome(null);
            setSubmitting(true);

            if (isCTrader) {
                const existingConnections = await apiFetch<Array<{
                    provider?: string;
                    connection_name?: string;
                }>>(
                    `/workspaces/${encodeURIComponent(String(workspaceId))}/provider-connections/connections`,
                    { cache: "no-store" },
                );
                const duplicateName = Array.isArray(existingConnections) && existingConnections.some((row) =>
                    ["ctrader", "c trader"].includes(String(row.provider || "").trim().toLowerCase())
                    && String(row.connection_name || "").trim().toLowerCase() === configuration.connectionName.trim().toLowerCase()
                );
                if (duplicateName) {
                    showActionFeedback("error", "A cTrader connection with this name already exists in this workspace. Use a distinct name for each cTrader identity/account.");
                    return;
                }
            }

            if (!isCTrader && !validateCredentialReference()) return;

            const providerValidationError = isCTrader
                ? null
                : validateProviderConfiguration(provider, credentials, "desktop_engine");
            if (providerValidationError) {
                showActionFeedback("error", providerValidationError);
                return;
            }

            setWorkflowState("creating");
            showActionFeedback(
                "working",
                isMT4
                    ? "Generating your personalized MT4 Bridge..."
                    : isMotiveWave
                        ? "Creating the MotiveWave Provider Connection and secure pairing credential..."
                        : "Creating provider connection...",
            );

            const response = await createDesktopConnection(workspaceId, {
                provider,
                connection_name: configuration.connectionName,
                environment: configuration.environment,
                synchronization_profile: configuration.synchronizationProfile,
                evidence_categories: filterEvidenceCategoriesForProvider(configuration.evidenceCategories),
                credentials: isCTrader ? {} : buildSubmittedCredentials(),
                credential_reference: isCTrader || isMT5
                    ? undefined
                    : credentialReference.trim() || undefined,
            });

            if (!response?.id) {
                setWorkflowState("create_failed");
                showActionFeedback("error", "Provider connection creation returned an invalid response.");
                return;
            }

            setCreatedConnectionId(response.id);
            setBridgePairingToken(response.bridge_pairing_token ?? null);
            setBridgeDownloadUrl(response.bridge_download_url ?? null);

            // Agent discovery is attached only after the canonical connection exists.
            // It does not authenticate, test, or verify the provider connection.
            if (selectedAgentBinding) {
                try {
                    await bindDesktopAgentToProviderConnection(workspaceId, response.id, {
                        agent_id: selectedAgentBinding.agent_id,
                        installation_id: selectedAgentBinding.installation_id,
                        account_ref: selectedAgentBinding.account_ref,
                        inventory_sha256: selectedAgentBinding.inventory_sha256,
                    });
                    setAgentBindingOutcome({
                        ok: true,
                        message: isMT5
                            ? "The verified Windows Agent, exact MT5 installation and opaque account reference were bound to this Provider Source Context."
                            : "The selected Windows computer, installation and account reference were saved to PSC. Provider authentication and verification remain separate.",
                    });
                } catch (bindingError) {
                    const message = bindingError instanceof Error
                        ? bindingError.message
                        : "The Agent selection could not be saved.";
                    agentBindingFailedMessage = message;
                    setAgentBindingOutcome({
                        ok: false,
                        message: `Provider Connection created, but Agent binding was not saved: ${message} Open the connection details page to retry.`,
                    });
                }
            }

            if (selectedAgentBinding && agentBindingFailedMessage !== null) {
                setWorkflowState("created");
                showActionFeedback(
                    "error",
                    `Provider Connection "${response.connection_name}" was created, but Agent binding was not saved: ${agentBindingFailedMessage} You can retry the binding from this connection's details page.`,
                );
                router.push(`/workspace/${workspaceId}/provider-connections/${encodeURIComponent(response.id)}`);
                return;
            }

            if (isCTrader) {
                setWorkflowState("created");
                showActionFeedback(
                    "success",
                    `cTrader connection "${response.connection_name}" created. Authorize this connection below, then explicitly select the permitted account.`,
                );
                return;
            }

            if (response.bridge_required) {
                setWorkflowState(response.bridge_pairing_state === "paired" ? "test_success" : "waiting_for_bridge");
                showActionFeedback(
                    "success",
                    response.bridge_download_url
                        ? "Your personalized bridge is ready. Download and install it on the trading terminal."
                        : isMotiveWave
                            ? "Provider connection created. Use the secure pairing credential with the existing TTL MotiveWave Bridge, then verify the provider connection."
                            : "Provider connection created. Complete the bridge setup before verification.",
                );
                return;
            }

            if (isMT5 && selectedAgentBinding) {
                setWorkflowState("creating");
                showActionFeedback("working", "Provider Connection created and Agent binding saved. Requesting the first MT5 evidence acquisition and registering its results in the Evidence Registry...");
                try {
                    const acquisition = await runMT5AgentCommand("acquire", response.id);
                    const summary = acquisition.ingestion_summary!;
                    setWorkflowState("created");
                    showActionFeedback(
                        "success",
                        `MT5 full workflow passed. ${summary.registered} evidence records registered and ${summary.duplicates} safely deduplicated; ${summary.failed} failures. Opening the new Provider Connection.`,
                    );
                } catch (acquisitionError) {
                    setWorkflowState("created");
                    const message = acquisitionError instanceof Error ? acquisitionError.message : "Initial MT5 evidence acquisition failed.";
                    showActionFeedback("error", `The MT5 Provider Connection and Agent binding were created, but the first evidence acquisition did not complete: ${message} Open the connection details to inspect and retry after resolving the issue.`);
                }
                router.push(`/workspace/${workspaceId}/provider-connections/${encodeURIComponent(response.id)}`);
                return;
            }

            setWorkflowState("created");
            showActionFeedback(
                selectedAgentBinding && agentBindingFailedMessage !== null
                    ? "error"
                    : "success",
                selectedAgentBinding && agentBindingFailedMessage !== null
                    ? `Provider Connection created, but Agent binding was not saved: ${agentBindingFailedMessage} Open the connection details page to retry.`
                    : `Provider connection "${response.connection_name}" created successfully.`,
            );
            router.push(`/workspace/${workspaceId}/provider-connections/${encodeURIComponent(response.id)}`);
        } catch (error) {
            console.error("Provider connection creation failed:", error);
            setWorkflowState("create_failed");
            showActionFeedback("error", error instanceof Error ? error.message : "Unable to create provider connection.");
        } finally {
            setSubmitting(false);
        }
    }

    if (!providerAvailable) {
        return (
            <div className="min-h-screen bg-slate-50">
                <Navbar />
                <main className="mx-auto max-w-[1440px] px-5 py-6 sm:px-7 lg:px-9">
                    <DesktopAgentEnrollmentPanel workspaceId={workspaceId} />
                    <ProviderSetupUnavailable
                        engineLabel="Desktop Trading Engine"
                        provider={provider}
                        backHref={`/workspace/${workspaceId}/provider-connections/desktop`}
                    />
                </main>
            </div>
        );
    }

    return (

        <div className="min-h-screen bg-slate-50">

            <Navbar />

            <div className="mx-auto max-w-[1440px] px-5 pb-12 pt-6 sm:px-7 lg:px-9">

                <ProviderSetupHeader
                    workspaceId={workspaceId}
                    engineLabel="Desktop Trading Engine"
                    provider={provider}
                    title="Create desktop provider connection"
                    description={
                        isCTrader
                            ? "Discover the installed cTrader application on an approved Windows computer, then use TTL’s existing Spotware OAuth and account authorization workflow."
                            : isNinjaTraderProvider
                                ? "Create a temporary enrollment, pair the Windows Agent, select the exact NinjaTrader installation/account, then acquire and ingest orders and executions through the UEA and Evidence Registry."
                            : isMT5Provider
                                ? "Create a temporary enrollment, pair the Windows Agent, choose the exact account, finalize the connection, and ingest historical evidence through the UEA and Evidence Registry."
                            : isMT5
                                ? "Select and verify an explicitly consented, connected MT5 terminal session through the approved Windows Agent, then create the connection and acquire its first evidence package."
                            : isMT4
                                ? "Discover the target MT4 installation on an approved Windows computer, then provision and verify its existing connection-scoped TTL bridge."
                                : isMotiveWave
                                    ? "Discover the target MotiveWave installation, then pair and verify the existing connection-scoped TTL bridge."
                                    : "Select an approved Windows Agent and inspect provider installation readiness, then authenticate and test through the existing provider-specific TTL integration before creating the connection."
                    }
                    backHref={`/workspace/${workspaceId}/provider-connections/desktop`}
                    steps={
                        isCTrader
                            ? [
                                { title: "Connection details", instruction: "Name the connection and choose the demo or live environment." },
                                { title: "Agent discovery", instruction: "Select an approved computer and inspect the cTrader installation. Detection does not authorize an account." },
                                { title: "Create connection", instruction: "Create the workspace record required by the existing Spotware OAuth flow." },
                                { title: "Authorize identity", instruction: "Complete the read-only OAuth authorization with Spotware." },
                                { title: "Select account", instruction: "Choose the exact permitted account from the OAuth callback, then verify the connection." },
                            ]
                            : isNinjaTraderProvider
                                ? [
                                    { title: "Connection details", instruction: "Name the connection, choose Demo or Live, and select Orders and Executions evidence." },
                                    { title: "Agent pairing", instruction: "Keep the approved Windows Agent online with the authenticated NinjaTrader AddOn bridge running." },
                                    { title: "Account discovery", instruction: "Match each account to its exact acknowledged NinjaTrader installation and explicitly select one account." },
                                    { title: "Finalize connection", instruction: "Create the canonical Provider Connection only after explicit account selection." },
                                    { title: "History and incremental sync", instruction: "Acquire account-scoped orders and executions, then ingest through UEA and the Evidence Registry before advancing the checkpoint." },
                                ]
                            : isMT5Provider
                                ? [
                                    { title: "Connection details", instruction: "Name the connection, choose Demo or Live, and select evidence categories." },
                                    { title: "Agent pairing", instruction: "Keep the approved Windows Agent online with local read-only discovery consent enabled." },
                                    { title: "Account discovery", instruction: "Request a fresh account snapshot and explicitly select the intended account." },
                                    { title: "Finalize connection", instruction: "Create the canonical Provider Connection only after account selection." },
                                    { title: "History and incremental sync", instruction: "Acquire locally and ingest through UEA and the Evidence Registry before advancing the checkpoint." },
                                ]
                            : isMT4
                                ? [
                                    { title: "Connection details", instruction: "Name the connection and select the environment." },
                                    { title: "Agent discovery", instruction: "Select an approved computer and inspect the target MT4 installation." },
                                    { title: "Create connection", instruction: "Provision a connection-scoped MT4 bridge credential." },
                                    { title: "Install bridge", instruction: "Download the personalized bridge, install it in MQL4/Experts and attach it to the target terminal." },
                                    { title: "Verify pairing", instruction: "Run Test Paired Connection after the terminal bridge is online." },
                                ]
                                : isMotiveWave
                                    ? [
                                        { title: "Connection details", instruction: "Name the connection, select the environment and connection mode." },
                                        { title: "Agent discovery", instruction: "Select an approved computer and inspect the MotiveWave installation and local bridge listener status." },
                                        { title: "Create connection", instruction: "Generate the connection-scoped MotiveWave pairing credential." },
                                        { title: "Pair bridge", instruction: "Configure the existing TTL MotiveWave Bridge with the displayed credential." },
                                        { title: "Verify session", instruction: "Run Test Connection after the bridge session is established." },
                                    ]
                                    : [
                                        { title: "Connection details", instruction: "Name the connection and select the demo or live environment." },
                                        { title: "Agent discovery", instruction: "Select an approved Windows computer, choose the detected installation and inspect provider-specific readiness." },
                                        { title: "Provider authentication", instruction: "Complete this provider’s existing TTL-managed OAuth, bridge, SDK or secure runtime credential flow." },
                                        { title: "Test connection", instruction: "Run the canonical provider test and inspect the actual authentication and discovery result." },
                                        { title: "Create connection", instruction: "Create the workspace connection only after its provider-specific requirements and test gate succeed." },
                                    ]
                    }
                />

                {/* Connection Details */}
                <section className="mt-5 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:p-5">
                    <div className="mb-4">
                        <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">Connection identity</p>
                        <h2 className="mt-1 text-base font-semibold tracking-tight text-slate-950">Name and environment</h2>
                        <p className="mt-1 text-xs leading-5 text-slate-500">Use a clear name to identify this provider connection in the workspace.</p>
                    </div>
                    <div className="grid gap-4 lg:grid-cols-2">
                        <div>
                            <label className="mb-2 block text-xs font-semibold text-slate-700" htmlFor="desktop-connection-name">Connection name</label>
                            <input
                                id="desktop-connection-name"
                                type="text"
                                placeholder="Example: MT5 Primary Demo"
                                value={configuration.connectionName}
                                onChange={(event) => updateConfiguration({ connectionName: event.target.value })}
                                className="w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100"
                            />
                        </div>
                        <fieldset>
                            <legend className="mb-2 block text-xs font-semibold text-slate-700">Provider environment</legend>
                            <div className="grid grid-cols-2 gap-2">
                                <label className={"cursor-pointer rounded-lg border p-3 text-xs transition " + (configuration.environment === "demo" ? "border-blue-300 bg-blue-50" : "border-slate-200 bg-white hover:border-slate-300")}>
                                    <input type="radio" name="environment" value="demo" checked={configuration.environment === "demo"} onChange={() => updateConfiguration({ environment: "demo" })} className="mr-2" />
                                    <span className="font-semibold text-slate-900">Demo</span>
                                    <span className="mt-1 block pl-5 text-[10px] leading-4 text-slate-500">Test or simulated account.</span>
                                </label>
                                <label className={"cursor-pointer rounded-lg border p-3 text-xs transition " + (configuration.environment === "live" ? "border-blue-300 bg-blue-50" : "border-slate-200 bg-white hover:border-slate-300")}>
                                    <input type="radio" name="environment" value="live" checked={configuration.environment === "live"} onChange={() => updateConfiguration({ environment: "live" })} className="mr-2" />
                                    <span className="font-semibold text-slate-900">Live</span>
                                    <span className="mt-1 block pl-5 text-[10px] leading-4 text-slate-500">Production trading account.</span>
                                </label>
                            </div>
                        </fieldset>
                    </div>
                </section>

                {!isCTrader && !isTradeStation && !isNativeEnrollmentProvider ? (
                    <>
                        <DesktopAgentEnrollmentPanel workspaceId={workspaceId} />
                        <DesktopAgentProviderSelectionPanel
                            workspaceId={workspaceId}
                            provider={provider}
                            onSelectionChange={handleAgentProviderSelectionChange}
                        />
                        {agentBindingOutcome ? (
                            <div className={`mt-3 rounded-lg border p-3 text-xs leading-5 ${agentBindingOutcome.ok ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-amber-200 bg-amber-50 text-amber-950"}`} role="status">
                                {agentBindingOutcome.message}
                            </div>
                        ) : null}
                        {agentProviderSelection ? (
                            <section className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 p-4" aria-live="polite">
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                    <div>
                                        <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-emerald-800">Agent discovery context</p>
                                        <h2 className="mt-1 text-sm font-semibold text-emerald-950">{agentProviderSelection.installation_name}</h2>
                                        <p className="mt-1 text-[10px] text-emerald-800">{agentProviderSelection.agent_label} · {agentProviderSelection.integration_kind.replaceAll("_", " ")} · {agentProviderSelection.provider_status.replaceAll("_", " ")}</p>
                                        {agentProviderSelection.account_ref ? (
                                            <p className="mt-1 text-[10px] text-emerald-800">
                                                Account preview: {agentProviderSelection.account_label} · {agentProviderSelection.account_environment}
                                            </p>
                                        ) : null}
                                    </div>
                                    <span className="rounded-md border border-emerald-300 bg-white px-2.5 py-1 text-[9px] font-bold uppercase tracking-wide text-emerald-800">Selected for connection binding</span>
                                </div>
                                <p className="mt-2 text-[10px] leading-5 text-emerald-900">
                                    {isMT5
                                        ? "The selected installation and opaque account reference are checked against a fresh local scan. Verification attaches read-only to the already-running terminal; no login, order or trade command is issued."
                                        : "The selected installation and opaque account reference will be attached to the Provider Connection after it is created. TTL rechecks the current Agent heartbeat, inventory checksum, installation/account relationship and environment. This selection does not authenticate, test, or verify the provider."}
                                </p>
                            </section>
                        ) : null}
                    </>
                ) : null}
                {isMT5 && mt5AgentVerification ? (
                    <section className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50 p-4" aria-live="polite">
                        <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-emerald-800">MT5 Agent verification</p>
                        <h2 className="mt-1 text-sm font-semibold text-emerald-950">{mt5AgentVerification.accountLabel}</h2>
                        <p className="mt-1 text-[10px] text-emerald-800">{[mt5AgentVerification.brokerName, mt5AgentVerification.serverName, mt5AgentVerification.terminalVersion].filter(Boolean).join(" · ") || "Native terminal session verified"}</p>
                        <div className="mt-3 flex flex-wrap gap-2">
                            {mt5AgentVerification.checks.map((check) => (
                                <span key={check.name} className="rounded-md border border-emerald-200 bg-white px-2 py-1 text-[9px] font-semibold text-emerald-800">✓ {check.name.replaceAll("_", " ")}</span>
                            ))}
                        </div>
                    </section>
                ) : null}

                {/* ====================================================== */}
                {/* Provider Credentials */}
                {/* ====================================================== */}

                <div className="mt-5 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:p-5">

                    <div className="flex items-center justify-between">

                        <div>

                            <h2 className="text-base font-semibold tracking-tight">

                                {isCTrader ? "cTrader OAuth Authorization" : isTradeStation ? "TradeStation Enrollment Status" : isMT4 ? "MT4 Bridge Setup" : isMT5 ? "MT5 Native Windows Session" : isMotiveWave ? "MotiveWave Bridge Setup" : "Provider Authentication & Adapter Setup"}

                            </h2>

                            <p className="mt-1.5 max-w-4xl text-xs leading-5 text-slate-500">

                                {isCTrader
                                    ? "TTL manages the cTrader application credentials on the backend. Authorize each cTrader identity through Spotware, then choose the exact demo or live trading account. Access tokens and refresh tokens are exchanged and encrypted server-side; they are never entered or displayed here."
                                    : isTradeStation
                                        ? "TradeStation is not yet enabled in this release. TTL is completing the enrollment-first authorization and explicit account-binding workflow. Do not use a legacy credential reference or create a connection before that workflow is available."
                                    : isMT5
                                        ? "MT5 uses the selected, explicitly consented Windows Agent session. No terminal path, broker password or server-side credential reference is entered here. Verify the exact running installation and account before creating the connection."
                                    : provider.trim().toLowerCase() === "metatrader 4" ||
                                      provider.trim().toLowerCase() === "mt4"
                                        ? "MT4 broker credentials are not entered into TTL. Create the connection first, then download the personalized TTLBridge.mq4 artifact. The pairing credential is already embedded in the downloaded bridge; no token copy or manual token entry is required. The authenticated MT4 terminal supplies the broker, server, account and terminal context."
                                        : "Use the approved Windows Agent discovery result above to inspect the installed provider application and readiness. Then complete only the existing provider-specific TTL authentication path shown below. Browser and Agent must never receive broker passwords, private API keys, OAuth secrets or access tokens; those remain in the customer terminal or the authorized backend credential/OAuth/SDK boundary. Installation detection and local health are not provider authentication."}

                            </p>

                        </div>

                        <div className="rounded-full bg-amber-100 px-4 py-2 text-sm font-semibold text-amber-700">

                            {provider}

                        </div>

                    </div>

                    <div className="mt-10">

                        {isCTrader ? (
                            <CTraderEnrollmentDesktopPanel
                                workspaceId={workspaceId}
                                connectionName={configuration.connectionName}
                                environment={configuration.environment}
                                synchronizationProfile={configuration.synchronizationProfile}
                                evidenceCategories={configuration.evidenceCategories}
                            />
                        ) : isNinjaTraderProvider ? (
                            <div className="space-y-4">
                                <DesktopAgentEnrollmentPanel workspaceId={workspaceId} />
                                <NativeConnectorEnrollmentDesktopPanel
                                    workspaceId={workspaceId}
                                    providerKey="ninjatrader"
                                    providerLabel="NinjaTrader"
                                    connectionName={configuration.connectionName}
                                    environment={configuration.environment}
                                    synchronizationProfile={configuration.synchronizationProfile}
                                    evidenceCategories={filterEvidenceCategoriesForProvider(configuration.evidenceCategories)}
                                />
                            </div>
                        ) : isMT5Provider ? (
                            <div className="space-y-4">
                                <DesktopAgentEnrollmentPanel workspaceId={workspaceId} />
                                <NativeConnectorEnrollmentDesktopPanel
                                    workspaceId={workspaceId}
                                    providerKey="metatrader_5"
                                    providerLabel="MetaTrader 5"
                                    connectionName={configuration.connectionName}
                                    environment={configuration.environment}
                                    synchronizationProfile={configuration.synchronizationProfile}
                                    evidenceCategories={configuration.evidenceCategories.filter(
                                        (category) => category !== "user" && category !== "activity",
                                    )}
                                />
                            </div>
                        ) : isTradeStation ? (
                            <section className="rounded-xl border border-amber-200 bg-amber-50 p-5" role="status">
                                <h3 className="text-sm font-semibold text-amber-950">TradeStation enrollment is not available yet</h3>
                                <p className="mt-2 text-xs leading-5 text-amber-900">
                                    The approved workflow requires authorization and account discovery first, followed by your explicit account selection and only then Provider Connection creation. That enrollment-first flow is not yet complete, so this legacy form is disabled.
                                </p>
                            </section>
                        ) : (
                            <ProviderConnectionForm
                                provider={provider}
                                values={credentials}
                                onChange={setCredentials}
                                definition={providerFormDefinition}
                                credentialReference={credentialReference}
                                onCredentialReferenceChange={setCredentialReference}
                            />
                        )}

                    </div>

                    {isMT4 && (createdConnectionId || bridgePairingToken) ? (
                        <section className="mt-8 rounded-2xl border border-blue-200 bg-blue-50 p-8">
                            <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                                <div>
                                    <div className="text-xs font-semibold uppercase tracking-[0.18em] text-blue-700">
                                        MT4 BRIDGE SETUP
                                    </div>
                                    <h2 className="mt-2 text-sm font-semibold text-slate-900">
                                        Your personalized bridge is ready
                                    </h2>
                                    <p className="mt-2 max-w-3xl leading-7 text-slate-600">
                                        Download the bridge generated for this Provider Connection. The pairing credential is already embedded, so you do not need to copy or edit a token manually.
                                    </p>
                                </div>
                                <div className="rounded-full bg-white px-4 py-2 text-sm font-semibold text-blue-700">
                                    {workflowState === "test_success" ? "VERIFIED" : "WAITING FOR BRIDGE"}
                                </div>
                            </div>

                            <div className="mt-6 grid gap-4 md:grid-cols-3">
                                <div className="rounded-xl bg-white p-5">
                                    <div className="font-semibold text-slate-900">1. Download</div>
                                    <div className="mt-2 text-sm leading-6 text-slate-600">Download the personalized TTL MT4 Bridge file.</div>
                                    <button
                                        type="button"
                                        onClick={handleDownloadBridge}
                                        disabled={submitting || !bridgeDownloadUrl}
                                        className="mt-4 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
                                    >
                                        Download MT4 Bridge
                                    </button>
                                </div>
                                <div className="rounded-xl bg-white p-5">
                                    <div className="font-semibold text-slate-900">2. Install</div>
                                    <div className="mt-2 text-sm leading-6 text-slate-600">Open MT4 → File → Open Data Folder → MQL4 → Experts, then place the file there and compile it.</div>
                                </div>
                                <div className="rounded-xl bg-white p-5">
                                    <div className="font-semibold text-slate-900">3. Attach</div>
                                    <div className="mt-2 text-sm leading-6 text-slate-600">Attach TTLBridge to the target MT4 chart. TTL will pair and discover the account automatically.</div>
                                </div>
                            </div>
                        </section>
                    ) : null}

                    {isMotiveWave && (createdConnectionId || bridgePairingToken) ? (
                        <section className="mt-8 rounded-2xl border border-amber-200 bg-amber-50 p-8">
                            <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                                <div>
                                    <div className="text-xs font-semibold uppercase tracking-[0.18em] text-amber-700">
                                        MOTIVEWAVE PAIRING SETUP
                                    </div>
                                    <h2 className="mt-2 text-sm font-semibold text-slate-900">
                                        Connect the existing TTL MotiveWave Bridge
                                    </h2>
                                    <p className="mt-2 max-w-3xl leading-7 text-slate-600">
                                        MotiveWave uses the validated TTL pairing-agent transport. No replacement bridge artifact is generated by the connection service. Use the existing TTL MotiveWave Bridge on the target terminal and provide the pairing credential below.
                                    </p>
                                </div>
                                <div className="rounded-full bg-white px-4 py-2 text-sm font-semibold text-amber-700">
                                    {workflowState === "test_success" ? "VERIFIED" : "WAITING FOR BRIDGE"}
                                </div>
                            </div>

                            <div className="mt-6 grid gap-4 lg:grid-cols-3">
                                <div className="rounded-xl bg-white p-5">
                                    <div className="font-semibold text-slate-900">1. Pair</div>
                                    <div className="mt-2 text-sm leading-6 text-slate-600">
                                        Configure the existing TTL MotiveWave Bridge with the connection-scoped pairing credential for this Provider Connection.
                                    </div>
                                    {bridgePairingToken ? (
                                        <div className="mt-4">
                                            <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                                                Pairing Credential
                                            </div>
                                            <div className="flex items-start gap-2">
                                                <code className="min-w-0 flex-1 break-all rounded-lg border bg-slate-50 px-3 py-2 text-sm font-semibold text-slate-900">
                                                    {bridgePairingToken}
                                                </code>
                                                <button
                                                    type="button"
                                                    onClick={() => {
                                                        void navigator.clipboard?.writeText(bridgePairingToken);
                                                        showActionFeedback("success", "MotiveWave pairing credential copied.");
                                                    }}
                                                    className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
                                                >
                                                    Copy
                                                </button>
                                            </div>
                                        </div>
                                    ) : null}
                                </div>

                                <div className="rounded-xl bg-white p-5">
                                    <div className="font-semibold text-slate-900">2. Transport Endpoint</div>
                                    <div className="mt-2 text-sm leading-6 text-slate-600">
                                        Demo/development connections use the local MotiveWave bridge endpoint. Live connections use the production TTL MotiveWave rendezvous endpoint configured by the backend.
                                    </div>
                                    <div className="mt-4 rounded-lg border bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700">
                                        {configuration.environment === "live"
                                            ? "Production rendezvous endpoint"
                                            : "127.0.0.1:17841"}
                                    </div>
                                </div>

                                <div className="rounded-xl bg-white p-5">
                                    <div className="font-semibold text-slate-900">3. Verify</div>
                                    <div className="mt-2 text-sm leading-6 text-slate-600">
                                        After the bridge establishes its authenticated session, run Test Connection. The existing account, environment and provider verification gates remain authoritative.
                                    </div>
                                </div>
                            </div>
                        </section>
                    ) : null}

                    {testResponse && !isMT4 ? (
                        <section className="mt-5 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:p-5" aria-live="polite">
                            <div className="flex flex-wrap items-start justify-between gap-3">
                                <div>
                                    <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-400">Provider test result</p>
                                    <h2 className="mt-1 text-sm font-semibold text-slate-950">Discovered provider and terminal state</h2>
                                    <p className="mt-1 text-xs leading-5 text-slate-500">These values are returned by the live Desktop Engine test. No discovery values are assumed before the test runs.</p>
                                </div>
                                <span className={"rounded-md border px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.1em] " + (testResponse.success ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-rose-200 bg-rose-50 text-rose-800")}>
                                    {testResponse.success ? "Test successful" : "Test failed"}
                                </span>
                            </div>
                            {testResponse.message ? <p className="mt-3 rounded-lg bg-slate-50 p-3 text-xs leading-5 text-slate-600">{testResponse.message}</p> : null}
                            <dl className="mt-4 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                                {[
                                    ["Provider", formatDiscoveryValue(testResponse.discovery?.provider)],
                                    ["Registration", testResponse.discovery?.provider_registered ? "Registered" : "Not registered"],
                                    ["Broker", formatDiscoveryValue(testResponse.discovery?.broker_name)],
                                    ["Server", formatDiscoveryValue(testResponse.discovery?.server)],
                                    ["Account", formatDiscoveryValue(testResponse.discovery?.account_number)],
                                    ["Terminal version", formatDiscoveryValue(testResponse.discovery?.terminal_version)],
                                    ["Engine", testResponse.discovery?.engine_running ? "Running" : "Not running"],
                                    ["Health", testResponse.discovery?.healthy ? "Healthy" : "Unhealthy"],
                                ].map(([label, value]) => (
                                    <div key={label} className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2.5">
                                        <dt className="text-[8px] font-bold uppercase tracking-[0.1em] text-slate-400">{label}</dt>
                                        <dd className="mt-1 break-words text-xs font-semibold text-slate-800">{value}</dd>
                                    </div>
                                ))}
                            </dl>
                            {testResponse.discovery?.supported_evidence?.length ? (
                                <div className="mt-3">
                                    <p className="text-[8px] font-bold uppercase tracking-[0.1em] text-slate-400">Reported evidence capabilities</p>
                                    <p className="mt-1 text-xs leading-5 text-slate-700">{testResponse.discovery.supported_evidence.join(", ")}</p>
                                </div>
                            ) : null}
                        </section>
                    ) : null}


                </div>

                {/* ====================================================== */}
                {/* Synchronization Preset */}
                {/* ====================================================== */}

                <div className="mt-5 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:p-5">

                    <div className="flex items-center justify-between">

                        <div>

                            <h2 className="text-base font-semibold tracking-tight">

                                Synchronization Preset

                            </h2>

                            <p className="mt-1.5 max-w-4xl text-xs leading-5 text-slate-500">

                                Choose a preset to populate the evidence scope below. The preset is a starting configuration; you can refine individual categories in Evidence Selection, which becomes a Custom scope when edited.

                            </p>

                        </div>

                    </div>

                    <div className="mt-6 grid gap-4 lg:grid-cols-3">
                        {SYNCHRONIZATION_PROFILES.map((profile) => (
                            <ProfileCard
                                key={profile.value}
                                title={profile.title}
                                description={profile.description}
                                recommended={profile.recommended}
                                selected={
                                    configuration.synchronizationProfile ===
                                    profile.value
                                }
                                onSelect={() => selectSynchronizationProfile(profile.value)}
                            />
                        ))}
                    </div>
                    {configuration.synchronizationProfile === "custom" ? (
                        <p className="mt-3 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-[10px] leading-5 text-blue-900">
                            Custom scope is active. The evidence categories below are the authoritative acquisition selection.
                        </p>
                    ) : null}

                </div>

                {/* ====================================================== */}
                {/* Evidence Selection */}
                {/* ====================================================== */}

                <div className="mt-5 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:p-5">

                    <div className="flex items-center justify-between">

                        <div>

                            <h2 className="text-base font-semibold tracking-tight">

                                Evidence Selection

                            </h2>

                            <p className="mt-1.5 max-w-4xl text-xs leading-5 text-slate-500">

                                This is the authoritative set of canonical evidence categories that TTL will request from the provider. A preset above populates this list; editing any category changes the profile to Custom.

                            </p>

                        </div>

                        <button
                            type="button"
                            onClick={handleSelectAllEvidence}
                            className="rounded-lg border px-5 py-2 text-sm font-medium hover:bg-slate-100"
                        >
                            {configuration.evidenceCategories.length ===
                            ALL_EVIDENCE_CATEGORIES.length
                                ? "Clear All"
                                : "Select All"}
                        </button>

                    </div>

                    <div className="mt-10 grid gap-6 lg:grid-cols-2 xl:grid-cols-4">
                        {visibleEvidenceGroups.map((group) => (
                            <EvidenceGroup
                                key={group.title}
                                title={group.title}
                                items={group.items}
                                selectedCategories={
                                    configuration.evidenceCategories
                                }
                                onToggle={toggleEvidenceCategory}
                            />
                        ))}
                    </div>

                </div>

                {/* ====================================================== */}
                {/* Connection Actions */}
                {/* ====================================================== */}

                <div className="mt-5 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:p-5">

                    <div className="flex items-center justify-between">

                        <div>

                            <h2 className="text-base font-semibold tracking-tight">

                                Connection Actions

                            </h2>

                            <p className="mt-1.5 max-w-4xl text-xs leading-5 text-slate-500">

                                Execute the Desktop Trading Engine connection workflow.
                                Test provider connectivity, validate credentials and
                                create an authenticated provider connection capable of
                                synchronizing canonical evidence into the Trading Truth
                                Layer Evidence Acquisition Runtime.

                            </p>

                        </div>

                    </div>





                    {/* ====================================================== */}
                    {/* Actions */}
                    {/* ====================================================== */}

                    {actionFeedback.state !== "idle" && (
                        <div
                            className={`mb-6 rounded-xl border p-5 ${
                                actionFeedback.state === "working"
                                    ? "border-blue-200 bg-blue-50 text-blue-800"
                                    : actionFeedback.state === "success"
                                    ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                                    : "border-red-200 bg-red-50 text-red-800"
                            }`}
                        >
                            <div className="flex items-center gap-3">
                                {actionFeedback.state === "working" && (
                                    <span className="h-3 w-3 animate-pulse rounded-full bg-blue-600" />
                                )}

                                {actionFeedback.state === "success" && (
                                    <span className="font-bold">✓</span>
                                )}

                                {actionFeedback.state === "error" && (
                                    <span className="font-bold">!</span>
                                )}

                                <span className="font-medium">
                                    {actionFeedback.message}
                                </span>
                            </div>
                        </div>
                    )}

                    <div className="mt-10 flex flex-wrap gap-4">

                        {!isCTrader && !isTradeStation && !isNativeEnrollmentProvider ? (
                            <button
                                type="button"
                                onClick={handleTestConnection}
                                className="rounded-xl border px-6 py-3 font-medium hover:bg-slate-100 disabled:opacity-50"
                                disabled={submitting || (isMT4 && !createdConnectionId)}
                            >
                                {isMT4 ? "Test Paired Connection" : isMT5 ? "Verify MT5 Agent Session" : isTradeStation ? "Validate Setup" : "Test Connection"}
                            </button>
                        ) : null}

                        {!isCTrader && !isNativeEnrollmentProvider ? (
                                                    <button
                            
                                                        onClick={handleCreateConnection}
                            
                                                        className="rounded-xl bg-slate-900 px-8 py-3 font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                            
                                                        disabled={submitting || isTradeStation || (!isMT4 && !isCTrader && !isMotiveWave && workflowState !== "test_success")}
                            
                                                    >
                            
                                                        {isTradeStation ? "TradeStation Enrollment Unavailable" : isMT4 ? "Create MT4 Connection" : isMT5 ? "Create MT5 Connection & Acquire Evidence" : isCTrader ? "Create cTrader Connection" : "Create Provider Connection"}
                            
                                                    </button>
                        ) : null}

                        </div>



                </div>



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

        <div className="flex items-center justify-between border-b pb-3 last:border-none">

            <span className="text-sm text-slate-500">

                {label}

            </span>

            <span className="font-semibold">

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

            <div className="mt-3 text-2xl font-bold">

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

        <div className="flex items-center justify-between border-b pb-2 last:border-none">

            <span className="text-slate-500">

                {label}

            </span>

            <span className="font-semibold">

                {value}

            </span>

        </div>

    );

}

function DiscoveryRow({
    label,
    value,
}: {
    label: string;
    value: string;
}) {

    return (

        <div className="rounded-xl border bg-white p-5">

            <div className="text-sm text-slate-500">

                {label}

            </div>

            <div className="mt-3 font-semibold text-slate-800">

                {value}

            </div>

        </div>

    );

}

function EvidenceGroup({
    title,
    items,
    selectedCategories,
    onToggle,
}: {
    title: string;
    items: {
        label: string;
        value: EvidenceCategory;
    }[];
    selectedCategories: EvidenceCategory[];
    onToggle: (category: EvidenceCategory) => void;
}) {
    return (
        <div className="rounded-xl border bg-slate-50 p-6">
            <div className="text-xl font-semibold">
                {title}
            </div>

            <div className="mt-6 space-y-4">
                {items.map((item) => (
                    <label
                        key={item.value}
                        className="flex cursor-pointer items-center justify-between"
                    >
                        <span>
                            {item.label}
                        </span>

                        <input
                            type="checkbox"
                            checked={selectedCategories.includes(
                                item.value,
                            )}
                            onChange={() =>
                                onToggle(item.value)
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
            <div className="flex items-center justify-between">
                <div className="text-xl font-semibold">
                    {title}
                </div>

                {recommended && (
                    <div className="rounded-full bg-emerald-100 px-3 py-1 text-xs font-semibold text-emerald-700">
                        RECOMMENDED
                    </div>
                )}
            </div>

            <div className="mt-4 text-sm leading-7 text-slate-600">
                {description}
            </div>

            <button
                type="button"
                onClick={onSelect}
                className="mt-8 rounded-lg bg-slate-900 px-5 py-2 text-sm font-medium text-white hover:bg-slate-800"
            >
                {selected ? "Selected" : "Select Profile"}
            </button>
        </div>
    );
}

function ToggleRow({
    title,
    description,
    enabled = false,
    onChange,
}: {
    title: string;
    description: string;
    enabled?: boolean;
    onChange: (enabled: boolean) => void;
}) {
    return (
        <div className="rounded-xl border bg-slate-50 p-5">
            <div className="flex items-center justify-between">
                <div>
                    <div className="font-semibold">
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
                        onChange(event.target.checked)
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
    enabled = false,
    onChange,
}: {
    title: string;
    description: string;
    enabled?: boolean;
    onChange: (enabled: boolean) => void;
}) {
    return (
        <div className="rounded-xl border bg-slate-50 p-5">
            <div className="flex items-start justify-between gap-6">
                <div>
                    <div className="text-lg font-semibold">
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
                        onChange(event.target.checked)
                    }
                    className="mt-1 h-5 w-5"
                />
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

            <div className="text-xl font-semibold">

                {title}

            </div>

            <div className="mt-6 space-y-3">

                {rows.map(([label, value]) => (

                    <div
                        key={label}
                        className="flex items-center justify-between border-b pb-2 last:border-none"
                    >

                        <span className="text-sm text-slate-500">

                            {label}

                        </span>

                        <span className="font-semibold">

                            {value}

                        </span>

                    </div>

                ))}

            </div>

        </div>

    );

}

function WorkflowStep({
    label,
}: {
    label: string;
}) {

    return (

        <div className="rounded-lg border bg-white p-4 text-center">

            <div className="mx-auto mb-3 h-3 w-3 rounded-full bg-slate-300" />

            <div className="text-sm font-medium">

                {label}

            </div>

        </div>

    );

}