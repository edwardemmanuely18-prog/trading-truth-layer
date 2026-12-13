"use client";

import { useEffect, useMemo, useState } from "react";
import { useParams, useRouter, useSearchParams } from "next/navigation";

import Navbar from "../../../../../../components/Navbar";
import ConnectionProgressDialog from "../../../../../../components/provider-connections/ConnectionProgressDialog";

import {
    getInitialProviderFormValues,
    validateProviderConfiguration,
    type ProviderFormValues,
} from "../../../../../../components/provider-connections/forms";

import FinancialProviderForm, {
    getFinancialProviderFormDefinition,
} from "../../../../../../components/provider-connections/forms/financial/FinancialProviderForm";

import {
    createFinancialConnection,
    testFinancialConnection,
} from "../../../../../../lib/api";

type Environment = "demo" | "live";
type SynchronizationProfile =
    | "institutional"
    | "provider_scoped"
    | "custom";

type FinancialEvidenceCategory =
    | "institution"
    | "accounts"
    | "cash_balances"
    | "cash_transfers"
    | "settlement_instructions"
    | "settlement_confirmations"
    | "custody_holdings"
    | "funding_events"
    | "corporate_actions"
    | "bank_statements"
    | "letters_of_credit"
    | "bank_guarantees"
    | "collateral"
    | "margin"
    | "payments"
    | "kyc"
    | "compliance";

const PROVIDERS = [
    ["swift", "SWIFT"],
] as const;

const ALL_FINANCIAL_EVIDENCE_CATEGORIES: FinancialEvidenceCategory[] = [
    "institution",
    "accounts",
    "cash_balances",
    "cash_transfers",
    "settlement_instructions",
    "settlement_confirmations",
    "custody_holdings",
    "funding_events",
    "corporate_actions",
    "bank_statements",
    "letters_of_credit",
    "bank_guarantees",
    "collateral",
    "margin",
    "payments",
    "kyc",
    "compliance",
];

const EVIDENCE_GROUPS = [
    {
        title: "Institution & Account",
        description:
            "Institution and account identity evidence exposed by the provider.",
        items: [
            { label: "Institution", value: "institution" },
            { label: "Accounts", value: "accounts" },
        ],
    },
    {
        title: "Cash & Settlement",
        description:
            "Cash, transfer, settlement and funding observations.",
        items: [
            { label: "Cash Balances", value: "cash_balances" },
            { label: "Cash Transfers", value: "cash_transfers" },
            {
                label: "Settlement Instructions",
                value: "settlement_instructions",
            },
            {
                label: "Settlement Confirmations",
                value: "settlement_confirmations",
            },
            { label: "Funding Events", value: "funding_events" },
        ],
    },
    {
        title: "Custody & Corporate",
        description:
            "Custody, corporate-action and statement evidence.",
        items: [
            { label: "Custody Holdings", value: "custody_holdings" },
            { label: "Corporate Actions", value: "corporate_actions" },
            { label: "Bank Statements", value: "bank_statements" },
        ],
    },
    {
        title: "Credit & Risk",
        description:
            "Credit, guarantee, collateral and margin evidence.",
        items: [
            { label: "Letters of Credit", value: "letters_of_credit" },
            { label: "Bank Guarantees", value: "bank_guarantees" },
            { label: "Collateral", value: "collateral" },
            { label: "Margin", value: "margin" },
        ],
    },
    {
        title: "Payments & Compliance",
        description:
            "Payment and provider-controlled compliance evidence.",
        items: [
            { label: "Payments", value: "payments" },
            { label: "KYC", value: "kyc" },
            { label: "Compliance", value: "compliance" },
        ],
    },
] satisfies {
    title: string;
    description: string;
    items: {
        label: string;
        value: FinancialEvidenceCategory;
    }[];
}[];

const PROFILES = [
    {
        value: "institutional" as const,
        title: "Institutional",
        description:
            "Use the broad Financial Engine acquisition scope supported by the provider.",
        recommended: true,
    },
    {
        value: "provider_scoped" as const,
        title: "Provider-Scoped",
        description:
            "Constrain synchronization to categories supported and required by the selected provider.",
        recommended: false,
    },
    {
        value: "custom" as const,
        title: "Custom Profile",
        description:
            "Use the manually selected Financial evidence categories.",
        recommended: false,
    },
];

type Configuration = {
    connectionName: string;
    description: string;
    environment: Environment;
    synchronizationProfile: SynchronizationProfile;
    evidenceCategories: FinancialEvidenceCategory[];
};

const DEFAULT_CONFIGURATION: Configuration = {
    connectionName: "",
    description: "",
    environment: "demo",
    synchronizationProfile: "institutional",
    evidenceCategories: [...ALL_FINANCIAL_EVIDENCE_CATEGORIES],
};

type WorkflowState =
    | "idle"
    | "testing"
    | "test_success"
    | "test_failed"
    | "creating"
    | "created"
    | "create_failed";

const OPERATIONAL_FINANCIAL_PROVIDERS = new Set<string>(["swift"]);

export default function FinancialProviderConnectionNewPage() {
    const params = useParams<{ workspaceId: string }>();
    const searchParams = useSearchParams();
    const router = useRouter();

    const workspaceId = Number(params.workspaceId);
    const queryProvider =
        searchParams.get("provider")?.trim().toLowerCase() ?? "swift";

    const initialProvider =
        PROVIDERS.some(([value]) => value === queryProvider)
            ? queryProvider
            : "swift";

    const [provider, setProvider] = useState<string>(initialProvider);

    useEffect(() => {
        if (
            provider &&
            !OPERATIONAL_FINANCIAL_PROVIDERS.has(
                provider.toLowerCase(),
            )
        ) {
            router.replace(
                `/workspace/${workspaceId}/provider-connections/financial`,
            );
        }
    }, [provider, router, workspaceId]);
    const [configuration, setConfiguration] =
        useState<Configuration>(DEFAULT_CONFIGURATION);
    const [credentials, setCredentials] = useState<ProviderFormValues>(() =>
        getInitialProviderFormValues(initialProvider, "financial"),
    );
    const [credentialReference, setCredentialReference] = useState("");

    const [workflowState, setWorkflowState] =
        useState<WorkflowState>("idle");
    const [submitting, setSubmitting] = useState(false);
    const [progressOpen, setProgressOpen] = useState(false);
    const [feedback, setFeedback] = useState<string>("");
    const [feedbackType, setFeedbackType] =
        useState<"success" | "error" | "idle">("idle");
    const [testResponse, setTestResponse] = useState<unknown>(null);

    useEffect(() => {
        setProvider(initialProvider);
        setCredentials(
            getInitialProviderFormValues(initialProvider, "financial"),
        );
        setCredentialReference("");
        setWorkflowState("idle");
        setTestResponse(null);
        setFeedback("");
        setFeedbackType("idle");
    }, [initialProvider]);

    const providerFormDefinition = useMemo(
        () => getFinancialProviderFormDefinition(provider),
        [provider],
    );

    const providerDisplayName =
        useMemo(
            () =>
                PROVIDERS.find(([value]) => value === provider)?.[1] ??
                provider,
            [provider],
        );

    function showFeedback(
        type: "success" | "error",
        message: string,
    ) {
        setFeedbackType(type);
        setFeedback(message);
    }

    function updateConfiguration(updates: Partial<Configuration>) {
        setConfiguration((previous) => ({
            ...previous,
            ...updates,
        }));
    }

    function toggleCategory(category: FinancialEvidenceCategory) {
        setConfiguration((previous) => ({
            ...previous,
            evidenceCategories: previous.evidenceCategories.includes(category)
                ? previous.evidenceCategories.filter(
                      (item) => item !== category,
                  )
                : [...previous.evidenceCategories, category],
        }));
    }

    function selectProfile(profile: SynchronizationProfile) {
        let categories: FinancialEvidenceCategory[];

        if (profile === "institutional") {
            categories = [
                ...ALL_FINANCIAL_EVIDENCE_CATEGORIES,
            ];
        } else if (profile === "provider_scoped") {
            categories = [
                "institution",
                "accounts",
                "cash_balances",
                "cash_transfers",
                "settlement_instructions",
                "settlement_confirmations",
                "funding_events",
                "payments",
                "kyc",
                "compliance",
            ];
        } else {
            categories = [
                ...configuration.evidenceCategories,
            ];
        }

        updateConfiguration({
            synchronizationProfile: profile,
            evidenceCategories: categories,
        });

        showFeedback(
            "success",
            `${PROFILES.find((item) => item.value === profile)?.title ?? profile} profile selected.`,
        );
    }

    function validateCurrentConfiguration() {
        if (!Number.isFinite(workspaceId)) {
            showFeedback("error", "Invalid workspace identifier.");
            return false;
        }

        if (!provider) {
            showFeedback("error", "No Financial provider has been selected.");
            return false;
        }

        if (!configuration.connectionName.trim()) {
            showFeedback("error", "Connection name is required.");
            return false;
        }

        if (configuration.evidenceCategories.length === 0) {
            showFeedback(
                "error",
                "At least one Financial evidence category must be selected.",
            );
            return false;
        }

        const validationError = validateProviderConfiguration(
            provider,
            credentials,
            "financial",
        );

        if (validationError) {
            showFeedback("error", validationError);
            return false;
        }

        if (providerFormDefinition.credentialReference?.required && !credentialReference.trim()) {
            showFeedback("error", "A server-side credential reference is required. Do not enter passwords or tokens here.");
            return false;
        }

        return true;
    }

    function buildSubmittedCredentials(): ProviderFormValues {
        return Object.fromEntries(
            Object.entries(credentials).map(([key, value]) => [
                key,
                typeof value === "string" ? value.trim() : value,
            ]),
        );
    }

    async function handleTestConnection() {
        if (!validateCurrentConfiguration()) return;

        try {
            setSubmitting(true);
            setWorkflowState("testing");
            setTestResponse(null);
            showFeedback("success", "Testing Financial provider connection...");

            const response = await testFinancialConnection(workspaceId, {
                provider,
                connection_name: configuration.connectionName.trim(),
                environment: configuration.environment,
                synchronization_profile: configuration.synchronizationProfile,
                evidence_categories: configuration.evidenceCategories,
                credentials: buildSubmittedCredentials(),
                credential_reference: credentialReference.trim() || undefined,
            });

            setTestResponse(response);

            if (!response.success) {
                setWorkflowState("test_failed");
                showFeedback(
                    "error",
                    response.message ||
                        "Financial provider connection test failed.",
                );
                return;
            }

            setWorkflowState("test_success");
            showFeedback(
                "success",
                response.message ||
                    "Financial provider connection test completed successfully.",
            );
        } catch (error) {
            setWorkflowState("test_failed");
            showFeedback(
                "error",
                error instanceof Error
                    ? error.message
                    : "Unable to test Financial provider connection.",
            );
        } finally {
            setSubmitting(false);
        }
    }

    async function handleCreateConnection() {
        if (!validateCurrentConfiguration()) return;

        if (workflowState !== "test_success") {
            showFeedback(
                "error",
                "Test the Financial connection successfully before creating it.",
            );
            return;
        }

        try {
            setSubmitting(true);
            setProgressOpen(true);
            setWorkflowState("creating");
            showFeedback(
                "success",
                "Creating Financial provider connection...",
            );

            const response = await createFinancialConnection(workspaceId, {
                provider,
                connection_name: configuration.connectionName.trim(),
                environment: configuration.environment,
                synchronization_profile: configuration.synchronizationProfile,
                evidence_categories: configuration.evidenceCategories,
                credentials: buildSubmittedCredentials(),
                credential_reference: credentialReference.trim() || undefined,
            });

            if (!response?.id) {
                setWorkflowState("create_failed");
                showFeedback(
                    "error",
                    "Financial provider connection creation returned an invalid response.",
                );
                return;
            }

            setWorkflowState("created");
            showFeedback(
                "success",
                `Financial provider connection "${response.connection_name}" created successfully.`,
            );

            setProgressOpen(false);
            router.push(
                `/workspace/${workspaceId}/provider-connections`,
            );
        } catch (error) {
            setWorkflowState("create_failed");
            showFeedback(
                "error",
                error instanceof Error
                    ? error.message
                    : "Unable to create Financial provider connection.",
            );
        } finally {
            setSubmitting(false);
            setProgressOpen(false);
        }
    }

    function buildDraftCredentials(): ProviderFormValues {
        const sensitiveNames = /password|passwd|username|user_name|login|api.?key|api.?secret|client.?secret|access.?token|refresh.?token|authorization|private.?key|passphrase|flex.?token/i;
        const sensitiveFields = new Set(
            providerFormDefinition.fields
                .filter((field) => field.sensitive || field.type === "password")
                .map((field) => field.name),
        );
        return Object.fromEntries(
            Object.entries(credentials).filter(([key]) =>
                !sensitiveFields.has(key) && !sensitiveNames.test(key),
            ),
        );
    }

    function handleSaveDraft() {
        try {
            localStorage.setItem(
                `ttl:financial-provider-connection-draft:${workspaceId}:${provider}`,
                JSON.stringify({
                    provider,
                    workspaceId,
                    configuration,
                    credentials: buildDraftCredentials(),
                }),
            );
            showFeedback(
                "success",
                "Financial provider connection draft saved locally.",
            );
        } catch {
            showFeedback(
                "error",
                "Unable to save Financial provider connection draft.",
            );
        }
    }

    function handleReset() {
        setConfiguration({
            ...DEFAULT_CONFIGURATION,
            evidenceCategories: [...ALL_FINANCIAL_EVIDENCE_CATEGORIES],
        });
        setCredentials(
            getInitialProviderFormValues(provider, "financial"),
        );
        setCredentialReference("");
        setWorkflowState("idle");
        setSubmitting(false);
        setProgressOpen(false);
        setTestResponse(null);
        setFeedback("");
        setFeedbackType("idle");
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
            title: "Financial Provider Processing",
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
            title: "Authentication",
            status:
                workflowState === "created"
                    ? "completed"
                    : workflowState === "creating"
                    ? "running"
                    : workflowState === "create_failed"
                        ? "failed"
                        : "pending",
        },
        {
            title: "Provider Verification",
            status:
                workflowState === "created"
                    ? "completed"
                    : workflowState === "creating"
                    ? "running"
                    : workflowState === "create_failed"
                        ? "failed"
                        : "pending",
        },
        {
            title: "Evidence Acquisition",
            status:
                workflowState === "created"
                    ? "completed"
                    : workflowState === "creating"
                    ? "running"
                    : workflowState === "create_failed"
                        ? "failed"
                        : "pending",
        },
        {
            title: "Financial Evidence Package",
            status:
                workflowState === "created"
                    ? "completed"
                    : workflowState === "creating"
                    ? "running"
                    : workflowState === "create_failed"
                        ? "failed"
                        : "pending",
        },
        {
            title: "UEA / Evidence Registry",
            status:
                workflowState === "created"
                    ? "completed"
                    : workflowState === "create_failed"
                    ? "failed"
                    : "pending",
        },
    ];

    return (
        <div className="min-h-screen bg-slate-50">
            <Navbar />

            <div className="mx-auto max-w-7xl px-6 py-10">
                <div className="flex flex-col gap-8 xl:flex-row xl:items-start xl:justify-between">
                    <div className="max-w-5xl">
                        <button
                            type="button"
                            onClick={() =>
                                router.push(
                                    `/workspace/${workspaceId}/provider-connections/financial`,
                                )
                            }
                            className="text-sm font-medium text-slate-500 hover:text-slate-900"
                        >
                            ← Back to Financial Engine
                        </button>

                        <div className="mt-8 text-xs uppercase tracking-[0.22em] text-slate-500">
                            FINANCIAL INFRASTRUCTURE ENGINE
                        </div>

                        <h1 className="mt-3 text-5xl font-bold tracking-tight text-slate-900">
                            Financial Provider Connection
                        </h1>

                        <p className="mt-6 text-lg leading-8 text-slate-600">
                            Configure a Financial provider connection using
                            the same institutional Provider Connections workflow
                            used by Desktop and Gateway, while preserving the
                            Financial Engine's provider-native acquisition,
                            translation, validation and evidence handoff
                            boundaries.
                        </p>
                    </div>

                    <div className="w-full max-w-sm rounded-2xl border bg-white p-8 shadow-sm">
                        <div className="text-sm uppercase tracking-wider text-slate-500">
                            Selected Provider
                        </div>

                        <div className="mt-4 text-3xl font-bold text-slate-900">
                            {providerDisplayName}
                        </div>

                        <div className="mt-8 space-y-4">
                            <StatusRow
                                label="Engine"
                                value="Financial Engine"
                            />
                            <StatusRow
                                label="Environment"
                                value={
                                    configuration.environment === "demo"
                                        ? "Development / Provider Test"
                                        : "Live"
                                }
                            />
                            <StatusRow
                                label="Evidence"
                                value={`${configuration.evidenceCategories.length} / ${ALL_FINANCIAL_EVIDENCE_CATEGORIES.length}`}
                            />
                            <StatusRow
                                label="Workspace"
                                value={`Workspace #${workspaceId}`}
                            />
                        </div>
                    </div>
                </div>

                <section className="mt-10 rounded-2xl border bg-white p-8">
                    <div className="flex flex-col gap-5 lg:flex-row lg:items-start lg:justify-between">
                        <div>
                            <h2 className="text-3xl font-semibold text-slate-900">
                                Provider Summary
                            </h2>
                            <p className="mt-2 max-w-5xl leading-7 text-slate-600">
                                Provider identity remains distinct from the
                                persisted ProviderConnection and credentials.
                            </p>
                        </div>

                        <div className="rounded-full bg-emerald-100 px-4 py-2 text-sm font-semibold text-emerald-700">
                            FINANCIAL PROVIDER
                        </div>
                    </div>

                    <div className="mt-8 grid gap-6 md:grid-cols-2 xl:grid-cols-4">
                        <SummaryCard
                            title="Provider"
                            value={providerDisplayName}
                            subtitle="Selected Financial provider"
                        />
                        <SummaryCard
                            title="Engine"
                            value="Financial Engine"
                            subtitle="Canonical acquisition engine"
                        />
                        <SummaryCard
                            title="Adapter"
                            value="SwiftAdapter"
                            subtitle="Provider-specific integration boundary"
                        />
                        <SummaryCard
                            title="Ownership"
                            value="Financial"
                            subtitle="Financial provider catalogue"
                        />
                        <SummaryCard
                            title="Evidence"
                            value={`${configuration.evidenceCategories.length} Categories`}
                            subtitle="Financial evidence acquisition scope"
                        />
                        <SummaryCard
                            title="Raw Evidence"
                            value="Boundary"
                            subtitle="Financial package to RawEvidence"
                        />
                        <SummaryCard
                            title="Synchronization"
                            value="Configurable"
                            subtitle="Financial synchronization profile"
                        />
                        <SummaryCard
                            title="Verification"
                            value="Backend Controlled"
                            subtitle="Provider verification remains server-side"
                        />
                    </div>
                </section>

                <section className="mt-10 rounded-2xl border bg-white p-8">
                    <h2 className="text-3xl font-semibold text-slate-900">
                        Connection Details
                    </h2>
                    <p className="mt-2 max-w-5xl leading-7 text-slate-600">
                        Define the institutional identity of this Financial
                        connection separately from provider credentials.
                    </p>

                    <div className="mt-10 grid gap-8 lg:grid-cols-2">
                        <div className="space-y-6">
                            <div>
                                <label className="mb-2 block text-sm font-semibold text-slate-900">
                                    Connection Name
                                </label>
                                <input
                                    type="text"
                                    value={configuration.connectionName}
                                    onChange={(event) =>
                                        updateConfiguration({
                                            connectionName:
                                                event.target.value,
                                        })
                                    }
                                    placeholder="Example: SWIFT Institutional"
                                    className="w-full rounded-xl border px-4 py-3 outline-none focus:border-slate-900"
                                />
                            </div>

                            <div>
                                <label className="mb-2 block text-sm font-semibold text-slate-900">
                                    Description
                                </label>
                                <textarea
                                    rows={5}
                                    value={configuration.description}
                                    onChange={(event) =>
                                        updateConfiguration({
                                            description:
                                                event.target.value,
                                        })
                                    }
                                    placeholder="Optional institutional description for this Financial connection."
                                    className="w-full rounded-xl border px-4 py-3 outline-none focus:border-slate-900"
                                />
                            </div>

                            <div>
                                <label className="mb-2 block text-sm font-semibold text-slate-900">
                                    Workspace
                                </label>
                                <input
                                    type="text"
                                    value={`Workspace #${workspaceId}`}
                                    readOnly
                                    className="w-full rounded-xl border bg-slate-100 px-4 py-3"
                                />
                            </div>
                        </div>

                        <div className="space-y-8">
                            <div>
                                <label className="mb-4 block text-sm font-semibold text-slate-900">
                                    Provider Environment
                                </label>

                                <div className="grid grid-cols-2 gap-4">
                                    <label className="cursor-pointer rounded-xl border p-5 hover:border-slate-900">
                                        <input
                                            type="radio"
                                            name="environment"
                                            value="demo"
                                            checked={
                                                configuration.environment ===
                                                "demo"
                                            }
                                            onChange={() =>
                                                updateConfiguration({
                                                    environment: "demo",
                                                })
                                            }
                                            className="mr-3"
                                        />
                                        <span className="font-semibold text-slate-900">
                                            Development / Test
                                        </span>
                                        <div className="mt-2 text-sm leading-6 text-slate-500">
                                            Use only when the provider has
                                            explicitly supplied a development,
                                            sandbox or certification endpoint.
                                        </div>
                                    </label>

                                    <label className="cursor-pointer rounded-xl border p-5 hover:border-slate-900">
                                        <input
                                            type="radio"
                                            name="environment"
                                            value="live"
                                            checked={
                                                configuration.environment ===
                                                "live"
                                            }
                                            onChange={() =>
                                                updateConfiguration({
                                                    environment: "live",
                                                })
                                            }
                                            className="mr-3"
                                        />
                                        <span className="font-semibold text-slate-900">
                                            Live
                                        </span>
                                        <div className="mt-2 text-sm leading-6 text-slate-500">
                                            Use the provider-issued production
                                            endpoint and production credentials.
                                        </div>
                                    </label>
                                </div>
                            </div>

                            <div className="rounded-xl border bg-slate-50 p-6">
                                <div className="text-lg font-semibold text-slate-900">
                                    Connection Preview
                                </div>
                                <div className="mt-5 space-y-3 text-sm">
                                    <PreviewRow
                                        label="Provider"
                                        value={providerDisplayName}
                                    />
                                    <PreviewRow
                                        label="Engine"
                                        value="Financial Engine"
                                    />
                                    <PreviewRow
                                        label="Environment"
                                        value={
                                            configuration.environment ===
                                            "demo"
                                                ? "Development / Test"
                                                : "Live"
                                        }
                                    />
                                    <PreviewRow
                                        label="Profile"
                                        value={
                                            PROFILES.find(
                                                (item) =>
                                                    item.value ===
                                                    configuration.synchronizationProfile,
                                            )?.title ??
                                            configuration.synchronizationProfile
                                        }
                                    />
                                    <PreviewRow
                                        label="Evidence Scope"
                                        value={`${configuration.evidenceCategories.length} of ${ALL_FINANCIAL_EVIDENCE_CATEGORIES.length} categories`}
                                    />
                                </div>
                            </div>
                        </div>
                    </div>
                </section>

                <section className="mt-10 rounded-2xl border bg-white p-8">
                    <div className="flex flex-col gap-5 lg:flex-row lg:items-start lg:justify-between">
                        <div>
                            <h2 className="text-3xl font-semibold text-slate-900">
                                Provider Credentials
                            </h2>
                            <p className="mt-2 max-w-5xl leading-7 text-slate-600">
                                Enter only provider fields defined by the
                                registered Financial provider form.
                            </p>
                        </div>

                        <div className="rounded-full bg-amber-100 px-4 py-2 text-sm font-semibold text-amber-700">
                            {providerDisplayName}
                        </div>
                    </div>

                    <div className="mt-10">
                        <FinancialProviderForm
                            provider={provider}
                            values={credentials}
                            onChange={setCredentials}
                            credentialReference={credentialReference}
                            onCredentialReferenceChange={setCredentialReference}
                        />
                    </div>

                    <div className="mt-10 rounded-2xl border bg-slate-50 p-8">
                        <div className="flex flex-col gap-5 lg:flex-row lg:items-start lg:justify-between">
                            <div>
                                <h3 className="text-2xl font-semibold text-slate-900">
                                    Financial Acquisition Boundary
                                </h3>
                                <p className="mt-2 max-w-4xl leading-7 text-slate-600">
                                    Provider-specific acquisition belongs to the
                                    Financial provider adapter. The Financial
                                    Engine then performs translation,
                                    validation and FinancialSynchronizationBatch
                                    assembly before the Financial → RawEvidence
                                    boundary.
                                </p>
                            </div>
                            <div className="rounded-full bg-blue-100 px-4 py-2 text-sm font-semibold text-blue-700">
                                PROVIDER → FINANCIAL ENGINE
                            </div>
                        </div>

                        <div className="mt-8 grid gap-4 md:grid-cols-2 xl:grid-cols-6">
                            <BoundaryStep
                                number="01"
                                title="Provider Adapter"
                                description="Native provider acquisition."
                            />
                            <BoundaryStep
                                number="02"
                                title="Translation"
                                description="Project provider objects into canonical Financial evidence."
                            />
                            <BoundaryStep
                                number="03"
                                title="Validation"
                                description="Validate Financial evidence before registration."
                            />
                            <BoundaryStep
                                number="04"
                                title="Synchronization Batch"
                                description="Assemble the FinancialSynchronizationBatch."
                            />
                            <BoundaryStep
                                number="05"
                                title="RawEvidence"
                                description="Cross the Financial → RawEvidence boundary."
                            />
                            <BoundaryStep
                                number="06"
                                title="UEA Registry"
                                description="Continue through the existing UEA lifecycle."
                            />
                        </div>
                    </div>
                </section>

                <section className="mt-10 rounded-2xl border bg-white p-8">
                    <div className="flex flex-col gap-5 lg:flex-row lg:items-start lg:justify-between">
                        <div>
                            <h2 className="text-3xl font-semibold text-slate-900">
                                Evidence Selection
                            </h2>
                            <p className="mt-2 max-w-5xl leading-7 text-slate-600">
                                Select the Financial evidence categories that
                                should be included in the provider connection's
                                acquisition scope.
                            </p>
                        </div>

                        <button
                            type="button"
                            onClick={() =>
                                updateConfiguration({
                                    evidenceCategories:
                                        configuration.evidenceCategories
                                            .length ===
                                        ALL_FINANCIAL_EVIDENCE_CATEGORIES.length
                                            ? []
                                            : [...ALL_FINANCIAL_EVIDENCE_CATEGORIES],
                                })
                            }
                            className="rounded-lg border px-5 py-2 text-sm font-medium hover:bg-slate-100"
                        >
                            {configuration.evidenceCategories.length ===
                            ALL_FINANCIAL_EVIDENCE_CATEGORIES.length
                                ? "Clear All"
                                : "Select All"}
                        </button>
                    </div>

                    <div className="mt-10 grid gap-6 lg:grid-cols-2 xl:grid-cols-3">
                        {EVIDENCE_GROUPS.map((group) => (
                            <EvidenceGroup
                                key={group.title}
                                title={group.title}
                                description={group.description}
                                items={group.items}
                                selectedCategories={
                                    configuration.evidenceCategories
                                }
                                onToggle={toggleCategory}
                            />
                        ))}
                    </div>
                </section>

                <section className="mt-10 rounded-2xl border bg-white p-8">
                    <h2 className="text-3xl font-semibold text-slate-900">
                        Synchronization Profile
                    </h2>

                    <p className="mt-2 max-w-5xl leading-7 text-slate-600">
                        Profile selection controls the intended Financial
                        evidence acquisition scope without moving provider
                        parsing or synchronization logic into the frontend.
                    </p>

                    <div className="mt-10 grid gap-6 lg:grid-cols-3">
                        {PROFILES.map((profile) => (
                            <button
                                key={profile.value}
                                type="button"
                                onClick={() => selectProfile(profile.value)}
                                className={`rounded-xl border p-6 text-left ${
                                    configuration.synchronizationProfile ===
                                    profile.value
                                        ? "border-slate-900 bg-slate-100"
                                        : "bg-slate-50 hover:border-slate-900"
                                }`}
                            >
                                <div className="flex items-center justify-between gap-4">
                                    <div className="text-xl font-semibold text-slate-900">
                                        {profile.title}
                                    </div>
                                    {profile.recommended ? (
                                        <div className="rounded-full bg-emerald-100 px-3 py-1 text-xs font-semibold text-emerald-700">
                                            RECOMMENDED
                                        </div>
                                    ) : null}
                                </div>

                                <div className="mt-4 text-sm leading-7 text-slate-600">
                                    {profile.description}
                                </div>

                                <div className="mt-6 text-sm font-medium text-slate-900">
                                    {configuration.synchronizationProfile ===
                                    profile.value
                                        ? "Selected"
                                        : "Select Profile"}
                                </div>
                            </button>
                        ))}
                    </div>
                </section>

                <section className="mt-10 rounded-2xl border bg-white p-8">
                    <h2 className="text-3xl font-semibold text-slate-900">
                        Connection Workflow
                    </h2>

                    <p className="mt-2 max-w-5xl leading-7 text-slate-600">
                        Financial connection admission follows the same
                        provider-test-before-create control used by the other
                        acquisition engines.
                    </p>

                    <div className="mt-8 grid gap-4 md:grid-cols-3 xl:grid-cols-7">
                        {[
                            ["Provider", true],
                            [
                                "Credentials",
                                workflowState !== "idle",
                            ],
                            [
                                "Authentication",
                                ["test_success", "creating", "created"].includes(
                                    workflowState,
                                ),
                            ],
                            [
                                "Verification",
                                ["test_success", "creating", "created"].includes(
                                    workflowState,
                                ),
                            ],
                            [
                                "Acquisition",
                                ["creating", "created"].includes(workflowState),
                            ],
                            [
                                "Evidence Package",
                                ["creating", "created"].includes(workflowState),
                            ],
                            ["Evidence Registry", workflowState === "created"],
                        ].map(([label, active]) => (
                            <WorkflowStep
                                key={String(label)}
                                label={String(label)}
                                active={Boolean(active)}
                            />
                        ))}
                    </div>

                    <div className="mt-8 rounded-xl border border-dashed p-6">
                        <div className="text-lg font-semibold text-slate-900">
                            Runtime Status
                        </div>
                        <div className="mt-4 leading-7 text-slate-500">
                            {feedback ||
                                `Ready for Financial provider configuration. Status: ${
                                    workflowState === "idle"
                                        ? "Not Tested"
                                        : workflowState.replace("_", " ")
                                }.`}
                        </div>
                    </div>

                    {feedbackType !== "idle" ? (
                        <div
                            className={`mt-6 rounded-xl border p-5 ${
                                feedbackType === "success"
                                    ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                                    : "border-red-200 bg-red-50 text-red-800"
                            }`}
                        >
                            {feedback}
                        </div>
                    ) : null}

                    {testResponse ? (
                        <div className="mt-6 rounded-xl border bg-white p-6">
                            <div className="text-lg font-semibold text-slate-900">
                                Financial Test Result
                            </div>
                            <div className="mt-4 rounded-lg bg-slate-50 p-4">
                                <pre className="overflow-x-auto whitespace-pre-wrap text-xs leading-6 text-slate-600">
                                    {JSON.stringify(testResponse, null, 2)}
                                </pre>
                            </div>
                        </div>
                    ) : null}

                    <div className="mt-10 flex flex-wrap gap-4">
                        <button
                            type="button"
                            onClick={handleSaveDraft}
                            disabled={submitting}
                            className="rounded-xl border px-6 py-3 font-medium hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                            Save Draft
                        </button>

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
                                    `/workspace/${workspaceId}/provider-connections/financial`,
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

                    <div className="mt-10 rounded-xl border border-blue-200 bg-blue-50 p-6">
                        <div className="text-lg font-semibold text-slate-900">
                            Financial Backend Workflow
                        </div>
                        <p className="mt-2 max-w-5xl text-sm leading-6 text-blue-800">
                            Test Connection and Create Provider Connection
                            use the dedicated Financial API contract. The
                            backend is responsible for provider authentication,
                            Financial Engine acquisition, translation,
                            validation and downstream evidence persistence.
                        </p>
                    </div>
                </section>
            </div>

            <ConnectionProgressDialog
                open={progressOpen}
                title="Creating Financial Provider Connection"
                message="Financial Engine is executing the institutional provider connection workflow."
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
            <span className="text-sm text-slate-500">{label}</span>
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
            <div className="text-sm text-slate-500">{title}</div>
            <div className="mt-3 text-2xl font-bold text-slate-900">
                {value}
            </div>
            <div className="mt-2 text-sm text-slate-500">{subtitle}</div>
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
            <span className="text-slate-500">{label}</span>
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
        value: FinancialEvidenceCategory;
    }[];
    selectedCategories: FinancialEvidenceCategory[];
    onToggle: (category: FinancialEvidenceCategory) => void;
}) {
    return (
        <div className="rounded-xl border bg-slate-50 p-6">
            <div className="text-xl font-semibold text-slate-900">{title}</div>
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
                            checked={selectedCategories.includes(item.value)}
                            onChange={() => onToggle(item.value)}
                            className="h-4 w-4"
                        />
                    </label>
                ))}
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
                active ? "border-slate-900 bg-white" : "bg-white"
            }`}
        >
            <div
                className={`mx-auto mb-3 h-3 w-3 rounded-full ${
                    active ? "bg-slate-900" : "bg-slate-300"
                }`}
            />
            <div className="text-sm font-medium text-slate-700">{label}</div>
        </div>
    );
}
