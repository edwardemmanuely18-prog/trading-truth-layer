"use client";

import {
    useEffect,
    useMemo,
    useRef,
    useState,
} from "react";

import {
    RefreshCw,
} from "lucide-react";

import {
    useParams,
    useRouter,
} from "next/navigation";

import Navbar from "../../../../components/Navbar";
import WorkspacePageStateBanner from "../../../../components/WorkspacePageStateBanner";
import {
    resolveEvidenceRegistryPageFailure,
    type EvidenceRegistryPageFailure,
} from "../../../../components/evidence-registry/evidenceRegistryPageState";
import { useWorkspaceTime } from "../../../../components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "../../../../lib/workspace-time";

import {
    api,
    type V2EvidenceRegistryRecord,
    type V2EvidenceRegistrySummary,
} from "../../../../lib/api";

type SystemTab =
    | "TERMINAL"
    | "EXPERT_ADVISORS"
    | "INDICATORS"
    | "SCRIPTS"
    | "LOGS"
    | "CONFIGURATION"
    | "CHARTS"
    | "GATEWAYS"
    | "SESSIONS"
    | "AUTHENTICATIONS"
    | "ENDPOINTS"
    | "CONNECTIONS";

const TABS: Array<{
    key: SystemTab;
    label: string;
}> = [
    {
        key: "TERMINAL",
        label: "Terminal",
    },
    {
        key: "EXPERT_ADVISORS",
        label: "Expert Advisors",
    },
    {
        key: "INDICATORS",
        label: "Indicators",
    },
    {
        key: "SCRIPTS",
        label: "Scripts",
    },
    {
        key: "LOGS",
        label: "Logs",
    },
    {
        key: "CONFIGURATION",
        label: "Configuration",
    },
    {
        key: "CHARTS",
        label: "Charts",
    },
    {
        key: "GATEWAYS",
        label: "Gateways",
    },
    {
        key: "SESSIONS",
        label: "Sessions",
    },
    {
        key: "AUTHENTICATIONS",
        label: "Authentications",
    },
    {
        key: "ENDPOINTS",
        label: "Endpoints",
    },
    {
        key: "CONNECTIONS",
        label: "Connections",
    },
];

const SYSTEM_EVIDENCE_TYPES = [
    "GATEWAY",
    "SESSION",
    "AUTHENTICATION",
    "ENDPOINT",
    "CONNECTION",
];

function displayValue(
    value: unknown
) {
    if (
        value === null ||
        value === undefined ||
        value === ""
    ) {
        return "—";
    }

    return String(value);
}

function formatDate(
    value: string | null,
    timezone: string,
    locale: string,
    dateFormat: string,
) {
    if (!value) {
        return "—";
    }

    const date = new Date(value);

    if (Number.isNaN(date.getTime())) {
        return value;
    }

    return formatWorkspaceDateTime(date, timezone, { dateStyle: "medium", timeStyle: "short" }, locale, dateFormat);
}

function getRecordMetadataValue(
    record: V2EvidenceRegistryRecord,
    key: string
) {
    return record.metadata?.[
        key
    ];
}

function getProviderReference(
    record: V2EvidenceRegistryRecord,
) {
    const runtimeRecord = record as V2EvidenceRegistryRecord & {
        provider_id?: unknown;
        provider_reference?: unknown;
    };

    return (
        runtimeRecord.provider_reference ??
        runtimeRecord.provider_id ??
        record.metadata?.provider_reference ??
        record.metadata?.native_identifier ??
        record.provider?.broker_server
    );
}

function isTerminalRecord(
    record: V2EvidenceRegistryRecord
) {
    const metadata = record.metadata ?? {};

    const values = [
        metadata.evidence_category,
        metadata.category,
        metadata.system_category,
        metadata.source_category,
        metadata.object_type,
        metadata.native_object_type,
    ]
        .filter(
            (
                value
            ) =>
                value !== null &&
                value !== undefined &&
                value !== ""
        )
        .map(
            (
                value
            ) =>
                String(
                    value
                ).toLowerCase()
        );

    return (
        values.includes("terminal") ||
        values.includes("desktop") ||
        values.includes("trading_terminal")
    );
}

function isEvidenceTypeRecord(
    record: V2EvidenceRegistryRecord,
    evidenceType: string,
) {
    const target = String(
        evidenceType
    )
        .trim()
        .toUpperCase()
        .replace(/S$/, "");

    const metadata = record.metadata ?? {};

    const candidates = [
        record.evidence_type,
        metadata.evidence_type,
        metadata.evidence_category,
        metadata.category,
        metadata.system_category,
        metadata.source_category,
        metadata.object_type,
        metadata.native_object_type,
        metadata.gateway_evidence_type,
    ]
        .filter(
            (
                value
            ) =>
                value !== null &&
                value !== undefined &&
                value !== ""
        )
        .map(
            (
                value
            ) =>
                String(
                    value
                )
                    .trim()
                    .toUpperCase()
                    .replace(/S$/, "")
        );

    return candidates.includes(
        target
    );
}

function matchesSystemTab(
    record: V2EvidenceRegistryRecord,
    tab: SystemTab
) {
    const metadata = record.metadata ?? {};

    const searchable = [
        record.evidence_hash,
        record.canonical_evidence_id,
        metadata.evidence_category,
        metadata.category,
        metadata.system_category,
        metadata.source_category,
        metadata.object_type,
        metadata.native_object_type,
        metadata.component_type,
        metadata.component_name,
        metadata.gateway_evidence_type,
        metadata.provider_reference,
        metadata.native_identifier,
    ]
        .filter(
            (
                value
            ) =>
                value !== null &&
                value !== undefined &&
                value !== ""
        )
        .map(
            (
                value
            ) =>
                String(
                    value
                ).toLowerCase()
        );

    const matchesAny = (
        values: string[]
    ) =>
        values.some(
            (
                value
            ) =>
                searchable.some(
                    (
                        item
                    ) =>
                        item.includes(
                            value
                        )
                )
        );

    switch (tab) {
        case "TERMINAL":
            return (
                isTerminalRecord(
                    record
                )
            );

        case "EXPERT_ADVISORS":
            return matchesAny([
                "expert_advisor",
                "expert advisor",
                "ea",
            ]);

        case "INDICATORS":
            return matchesAny([
                "indicator",
                "technical_indicator",
            ]);

        case "SCRIPTS":
            return matchesAny([
                "script",
                "automation_script",
            ]);

        case "LOGS":
            return matchesAny([
                "log",
                "journal",
                "event_log",
            ]);

        case "CONFIGURATION":
            return matchesAny([
                "configuration",
                "config",
                "settings",
            ]);

        case "CHARTS":
            return matchesAny([
                "chart",
                "chart_state",
                "chart_configuration",
            ]);

        case "GATEWAYS":
            return isEvidenceTypeRecord(record, "GATEWAY");

        case "SESSIONS":
            return isEvidenceTypeRecord(record, "SESSION");

        case "AUTHENTICATIONS":
            return isEvidenceTypeRecord(record, "AUTHENTICATION");

        case "ENDPOINTS":
            return isEvidenceTypeRecord(record, "ENDPOINT");

        case "CONNECTIONS":
            return isEvidenceTypeRecord(record, "CONNECTION");

        default:
            return false;
    }
}

type SystemRecordsScope = {
    workspaceId: number;
    page: number;
};

type SystemSummaryScope = {
    workspaceId: number;
};

function isObjectRecord(value: unknown): value is Record<string, unknown> {
    return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function isNonNegativeInteger(value: unknown): value is number {
    return typeof value === "number" && Number.isInteger(value) && value >= 0;
}

function isValidSystemRecordsPageResponse(
    value: unknown,
    requestedWorkspaceId: number,
    requestedPage: number,
): value is {
    workspace_id: number;
    records: V2EvidenceRegistryRecord[];
    pagination: {
        page: number;
        page_size: number;
        total_records: number;
        total_pages: number;
        has_previous: boolean;
        has_next: boolean;
    };
} {
    if (!isObjectRecord(value) || value.workspace_id !== requestedWorkspaceId) return false;
    if (!Array.isArray(value.records) || !isObjectRecord(value.pagination)) return false;
    const pagination = value.pagination;
    return pagination.page === requestedPage &&
        pagination.page_size === 50 &&
        isNonNegativeInteger(pagination.total_records) &&
        isNonNegativeInteger(pagination.total_pages) &&
        typeof pagination.has_previous === "boolean" &&
        typeof pagination.has_next === "boolean";
}

function isValidSystemSummaryResponse(
    value: unknown,
    requestedWorkspaceId: number,
): value is V2EvidenceRegistrySummary {
    if (!isObjectRecord(value) || value.workspace_id !== requestedWorkspaceId) return false;
    if (!isNonNegativeInteger(value.total_records)) return false;
    if (!isObjectRecord(value.evidence_type_counts)) return false;
    return Object.values(value.evidence_type_counts).every(isNonNegativeInteger);
}

function SystemRecordsFailureNotice({
    failure,
    area,
    onRetry,
}: {
    failure: EvidenceRegistryPageFailure;
    area: "records" | "summary";
    onRetry: () => void;
}) {
    if (failure.kind === "authorization") {
        return (
            <WorkspacePageStateBanner
                state={{ state: "authorization_restricted" }}
                context={failure.context}
            />
        );
    }

    if (failure.kind === "plan") {
        return (
            <WorkspacePageStateBanner
                state={{ state: "plan_unavailable" }}
                context={failure.context}
            />
        );
    }

    if (failure.kind === "service") {
        return (
            <WorkspacePageStateBanner
                state={{
                    state: "service_unavailable",
                    onRetry,
                    nextStep: area === "records"
                        ? "Retry loading this system-record page."
                        : "Retry retrieving the system-record summary.",
                }}
                context={failure.context}
            />
        );
    }

    return (
        <section
            role="status"
            aria-live="polite"
            data-evidence-registry-neutral={area}
            className="rounded-2xl border border-slate-200 bg-slate-50 px-5 py-4 text-slate-800"
        >
            <h2 className="text-sm font-semibold">Registry response not verified</h2>
            <p className="mt-2 text-sm leading-6 text-slate-600">{failure.context}</p>
        </section>
    );
}

export default function SystemRecordsPage() {
    const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat } = useWorkspaceTime();
    const params = useParams<{
        workspaceId: string;
    }>();

    const workspaceId = Number(
        params.workspaceId
    );

    const router = useRouter();

    const [records, setRecords] = useState<V2EvidenceRegistryRecord[]>([]);
    const [recordsScope, setRecordsScope] = useState<SystemRecordsScope | null>(null);

    const [summary, setSummary] = useState<V2EvidenceRegistrySummary | null>(null);
    const [summaryScope, setSummaryScope] = useState<SystemSummaryScope | null>(null);

    const [activeTab, setActiveTab] = useState<SystemTab>("TERMINAL");
    const [page, setPage] = useState(1);
    const pageSize = 50;

    const [pagination, setPagination] = useState<{
        page: number;
        page_size: number;
        total_records: number;
        total_pages: number;
        has_previous: boolean;
        has_next: boolean;
    } | null>(null);

    const [loading, setLoading] = useState(true);
    const [summaryLoading, setSummaryLoading] = useState(false);
    const [pageFailure, setPageFailure] = useState<EvidenceRegistryPageFailure | null>(null);
    const [pageFailureScope, setPageFailureScope] = useState<SystemRecordsScope | null>(null);
    const [summaryFailure, setSummaryFailure] = useState<EvidenceRegistryPageFailure | null>(null);
    const [summaryFailureScope, setSummaryFailureScope] = useState<SystemSummaryScope | null>(null);
    const [workspaceProblem, setWorkspaceProblem] = useState<string | null>(null);

    const requestSequenceRef = useRef(0);
    const summaryRequestSequenceRef = useRef(0);

    async function loadSystemRecords(requestedPage: number = page) {
        const requestId = ++requestSequenceRef.current;
        const requestedScope: SystemRecordsScope = { workspaceId, page: requestedPage };
        const sameSnapshotScope =
            recordsScope?.workspaceId === workspaceId &&
            recordsScope?.page === requestedPage &&
            pagination !== null;

        setLoading(true);
        if (!sameSnapshotScope) {
            // The page request always covers the same five system evidence types;
            // client-side tab changes do not alter the server query scope.
            setRecords([]);
            setPagination(null);
            setRecordsScope(null);
            setPageFailure(null);
            setPageFailureScope(null);
        }

        try {
            const pageResponse = await api.getV2EvidenceRegistryPage(
                workspaceId,
                requestedPage,
                pageSize,
                undefined,
                SYSTEM_EVIDENCE_TYPES,
            );
            if (requestId !== requestSequenceRef.current) return;

            if (!isValidSystemRecordsPageResponse(pageResponse, workspaceId, requestedPage)) {
                setPageFailure({
                    kind: "neutral",
                    context: "The Evidence Registry returned a page response that did not match the requested workspace, page, or expected response structure. System records remain hidden until the response can be verified.",
                });
                setPageFailureScope(requestedScope);
                setRecords([]);
                setPagination(null);
                setRecordsScope(null);
                return;
            }

            setRecords(pageResponse.records);
            setPagination(pageResponse.pagination);
            setRecordsScope(requestedScope);
            setPageFailure(null);
            setPageFailureScope(null);
        } catch (err) {
            if (requestId !== requestSequenceRef.current) return;
            console.error(err);
            const failure = resolveEvidenceRegistryPageFailure(err);
            setPageFailure(failure);
            setPageFailureScope(requestedScope);

            // Retain records only for a recognized transient failure of the
            // exact same workspace/page query. Any other decision invalidates it.
            if (failure.kind !== "service" || !sameSnapshotScope) {
                setRecords([]);
                setPagination(null);
                setRecordsScope(null);
            }
        } finally {
            if (requestId === requestSequenceRef.current) setLoading(false);
        }
    }

    async function loadSystemSummary(requestedWorkspaceId: number = workspaceId) {
        const requestId = ++summaryRequestSequenceRef.current;
        const sameWorkspaceSnapshot =
            summaryScope?.workspaceId === requestedWorkspaceId && summary !== null;

        setSummaryLoading(true);
        if (!sameWorkspaceSnapshot) {
            setSummary(null);
            setSummaryScope(null);
            setSummaryFailure(null);
            setSummaryFailureScope(null);
        }

        try {
            const summaryResponse = await api.getV2EvidenceRegistrySummary(requestedWorkspaceId);
            if (requestId !== summaryRequestSequenceRef.current) return;

            if (!isValidSystemSummaryResponse(summaryResponse, requestedWorkspaceId)) {
                setSummaryFailure({
                    kind: "neutral",
                    context: "The Evidence Registry summary did not match the requested workspace or its expected canonical totals structure. Summary counts remain unavailable until the response can be verified.",
                });
                setSummaryFailureScope({ workspaceId: requestedWorkspaceId });
                setSummary(null);
                setSummaryScope(null);
                return;
            }

            setSummary(summaryResponse);
            setSummaryScope({ workspaceId: requestedWorkspaceId });
            setSummaryFailure(null);
            setSummaryFailureScope(null);
        } catch (err) {
            if (requestId !== summaryRequestSequenceRef.current) return;
            console.error(err);
            const failure = resolveEvidenceRegistryPageFailure(err);
            setSummaryFailure(failure);
            setSummaryFailureScope({ workspaceId: requestedWorkspaceId });

            // The summary survives only a transient refresh failure for the
            // same workspace. Other decisions invalidate the previous totals.
            if (failure.kind !== "service" || !sameWorkspaceSnapshot) {
                setSummary(null);
                setSummaryScope(null);
            }
        } finally {
            if (requestId === summaryRequestSequenceRef.current) setSummaryLoading(false);
        }
    }

    useEffect(() => {
        if (!Number.isInteger(workspaceId) || workspaceId <= 0) {
            setWorkspaceProblem("Invalid workspace ID.");
            setRecords([]);
            setPagination(null);
            setRecordsScope(null);
            setSummary(null);
            setSummaryScope(null);
            setLoading(false);
            setSummaryLoading(false);
            return () => {
                requestSequenceRef.current += 1;
                summaryRequestSequenceRef.current += 1;
            };
        }

        setWorkspaceProblem(null);
        setPage(1);
        void Promise.all([
            loadSystemRecords(1),
            loadSystemSummary(workspaceId),
        ]);

        return () => {
            requestSequenceRef.current += 1;
            summaryRequestSequenceRef.current += 1;
        };
    }, [workspaceId]);

    const hasCurrentRecordsSnapshot =
        recordsScope?.workspaceId === workspaceId &&
        recordsScope?.page === page &&
        pagination !== null;
    const visibleRecords = hasCurrentRecordsSnapshot ? records : [];
    const visiblePagination = hasCurrentRecordsSnapshot ? pagination : null;
    const visiblePageFailure =
        pageFailureScope?.workspaceId === workspaceId &&
        pageFailureScope?.page === page
            ? pageFailure
            : null;

    const hasCurrentSummarySnapshot =
        summaryScope?.workspaceId === workspaceId && summary !== null;
    const visibleSummary = hasCurrentSummarySnapshot ? summary : null;
    const visibleSummaryFailure =
        summaryFailureScope?.workspaceId === workspaceId
            ? summaryFailure
            : null;

    const filteredRecords = useMemo(
        () => visibleRecords.filter((record) => matchesSystemTab(record, activeTab)),
        [visibleRecords, activeTab],
    );

    const activeTabLabel =
        TABS.find((tab) => tab.key === activeTab)?.label ?? "System Records";
    const systemTypeCounts = visibleSummary?.evidence_type_counts ?? null;

    function getSystemTabCount(tab: SystemTab): number | null {
        const typeMap: Partial<Record<SystemTab, string>> = {
            GATEWAYS: "GATEWAY",
            SESSIONS: "SESSION",
            AUTHENTICATIONS: "AUTHENTICATION",
            ENDPOINTS: "ENDPOINT",
            CONNECTIONS: "CONNECTION",
        };
        const evidenceType = typeMap[tab];
        if (evidenceType) {
            if (!systemTypeCounts) return null;
            const count = systemTypeCounts[evidenceType];
            return typeof count === "number" && Number.isFinite(count) && count >= 0
                ? count
                : 0;
        }

        if (!hasCurrentRecordsSnapshot) return null;
        return visibleRecords.filter((record) => matchesSystemTab(record, tab)).length;
    }

    return (
        <div className="min-h-screen bg-slate-50">
            <Navbar
                workspaceId={
                    workspaceId
                }
            />

            <main className="mx-auto max-w-7xl px-6 py-10">

                <div className="mb-8">
                    <div className="text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-400">
                        Evidence Registry
                    </div>

                    <div className="mt-2 flex items-center justify-between gap-6">
                        <div>
                            <h1 className="text-4xl font-bold text-slate-950">
                                System Records
                            </h1>

                            <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-600">
                                Operational evidence from trading
                                terminals, configurations, software
                                components, logs, and trading-system
                                activity, Gateway Engine
                                infrastructure, sessions,
                                authentications, endpoints,
                                and connection evidence.
                            </p>
                        </div>

                        <button
                            type="button"
                            onClick={() =>
                                void Promise.all([
                                    loadSystemRecords(page),
                                    loadSystemSummary(workspaceId),
                                ])
                            }
                            disabled={loading || summaryLoading}
                            className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 shadow-sm transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                            <RefreshCw
                                className={
                                    loading || summaryLoading
                                        ? "h-4 w-4 animate-spin"
                                        : "h-4 w-4"
                                }
                            />

                            Refresh
                        </button>
                    </div>
                </div>

                {workspaceProblem && (
                    <section role="status" aria-live="polite" className="mb-6 rounded-2xl border border-slate-200 bg-slate-50 px-5 py-4">
                        <div className="text-sm font-semibold text-slate-800">Workspace context not verified</div>
                        <p className="mt-1 text-sm text-slate-600">{workspaceProblem}</p>
                    </section>
                )}

                {visiblePageFailure && (
                    <div className="mb-4">
                        <SystemRecordsFailureNotice
                            failure={visiblePageFailure}
                            area="records"
                            onRetry={() => void loadSystemRecords(page)}
                        />
                        {visiblePageFailure.kind === "service" && hasCurrentRecordsSnapshot && (
                            <p className="mt-2 text-xs text-slate-500">Showing the last successfully retrieved system-record page for this workspace and page.</p>
                        )}
                    </div>
                )}

                {visibleSummaryFailure && (
                    <div className="mb-4">
                        <SystemRecordsFailureNotice
                            failure={visibleSummaryFailure}
                            area="summary"
                            onRetry={() => void loadSystemSummary(workspaceId)}
                        />
                        {visibleSummaryFailure.kind === "service" && hasCurrentSummarySnapshot && (
                            <p className="mt-2 text-xs text-slate-500">Showing the last successfully retrieved system summary for this workspace.</p>
                        )}
                    </div>
                )}

                <section className="overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">

                    <div className="border-b border-slate-200 px-6 pt-5">
                        <div className="flex flex-wrap gap-2">
                            {TABS.map(
                                (
                                    tab
                                ) => {
                                    const active =
                                        activeTab ===
                                        tab.key;

                                    const count = getSystemTabCount(tab.key);

                                    return (
                                        <button
                                            key={
                                                tab.key
                                            }
                                            type="button"
                                            onClick={() => {
                                                setActiveTab(tab.key);
                                                setPage(1);
                                                void loadSystemRecords(1);
                                            }}
                                            className={[
                                                "rounded-lg px-4 py-2 text-sm font-semibold transition",
                                                active
                                                    ? "bg-slate-950 text-white"
                                                    : "border border-slate-200 text-slate-600 hover:bg-slate-50",
                                            ].join(
                                                " "
                                            )}
                                        >
                                            {
                                                tab.label
                                            }

                                            <span
                                                className={[
                                                    "ml-2 rounded-full px-2 py-0.5 text-[10px]",
                                                    active
                                                        ? "bg-white/15 text-white"
                                                        : "bg-slate-100 text-slate-500",
                                                ].join(
                                                    " "
                                                )}
                                            >
                                                {count === null ? "—" : count.toLocaleString()}
                                            </span>
                                        </button>
                                    );
                                }
                            )}
                        </div>
                    </div>

                    <div className="px-6 py-8">

                        {loading && hasCurrentRecordsSnapshot && (
                            <p className="mb-3 text-xs text-slate-500">Refreshing this page; the last verified records remain visible until the refresh completes.</p>
                        )}

                        <div className="mb-5">
                            <div className="text-sm font-semibold text-slate-950">
                                {
                                    activeTabLabel
                                }
                            </div>

                            <div className="mt-1 text-xs text-slate-500">
                                {hasCurrentRecordsSnapshot ? filteredRecords.length.toLocaleString() : "—"}{" "}
                                records
                            </div>
                        </div>

                        {loading && !hasCurrentRecordsSnapshot ? (
                            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-16 text-center">
                                <RefreshCw className="mx-auto h-5 w-5 animate-spin text-slate-400" />
                                <div className="mt-3 text-sm font-medium text-slate-600">Loading system evidence...</div>
                            </div>
                        ) : !hasCurrentRecordsSnapshot ? (
                            <div role="status" aria-live="polite" className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-16 text-center">
                                <div className="text-sm font-semibold text-slate-900">System records not verified</div>
                                <p className="mx-auto mt-3 max-w-2xl text-sm leading-6 text-slate-500">The system-record page is not displayed until a response for this workspace and page has been verified.</p>
                            </div>
                        ) : filteredRecords.length === 0 ? (
                            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-16 text-center">
                                <div className="text-sm font-semibold text-slate-900">
                                    No{" "}
                                    {
                                        activeTabLabel.toLowerCase()
                                    }{" "}
                                    records found
                                </div>

                                <p className="mx-auto mt-3 max-w-2xl text-sm leading-6 text-slate-500">
                                    This workspace currently has no
                                    registered evidence whose
                                    canonical metadata identifies it as{" "}
                                    {
                                        activeTabLabel.toLowerCase()
                                    }.
                                    Provider connections or system
                                    capability alone do not create a
                                    registry record.
                                </p>
                            </div>
                        ) : (
                            <div className="overflow-x-auto rounded-xl border border-slate-200">
                                <table className="min-w-full text-left">
                                    <thead className="bg-slate-50">
                                        <tr className="border-b border-slate-200">
                                            <th className="px-4 py-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Evidence
                                            </th>

                                            <th className="px-4 py-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Provider / Reference
                                            </th>

                                            <th className="px-4 py-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Platform
                                            </th>

                                            <th className="px-4 py-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Lifecycle
                                            </th>

                                            <th className="px-4 py-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Registered
                                            </th>
                                        </tr>
                                    </thead>

                                    <tbody>
                                        {filteredRecords.map(
                                            (
                                                record
                                            ) => (
                                                <tr
                                                    key={
                                                        record.canonical_evidence_id
                                                    }
                                                    className="border-b border-slate-100 last:border-b-0"
                                                >
                                                    <td className="px-4 py-4">
                                                        <button
                                                            type="button"
                                                            onClick={() =>
                                                                router.push(
                                                                    `/workspace/${workspaceId}/evidence-explorer/${encodeURIComponent(
                                                                        record.canonical_evidence_id
                                                                    )}`
                                                                )
                                                            }
                                                            className="font-mono text-left text-xs font-semibold text-blue-700 underline decoration-blue-200 underline-offset-2 transition hover:text-blue-900 hover:decoration-blue-500"
                                                            title="Open canonical evidence"
                                                        >
                                                            {
                                                                record.canonical_evidence_id
                                                            }
                                                        </button>

                                                        <div className="mt-1 max-w-md break-all text-[10px] text-slate-400">
                                                            {
                                                                record.evidence_hash
                                                            }
                                                        </div>
                                                    </td>

                                                    <td className="px-4 py-4">
                                                        <div className="text-sm font-semibold text-slate-900">
                                                            {
                                                                displayValue(
                                                                    record.provider
                                                                        ?.provider_name
                                                                )
                                                            }
                                                        </div>

                                                        <div className="mt-1 max-w-sm break-all font-mono text-[10px] text-slate-500">
                                                            {
                                                                displayValue(
                                                                    getProviderReference(
                                                                        record
                                                                    )
                                                                )
                                                            }
                                                        </div>
                                                    </td>

                                                    <td className="px-4 py-4 text-sm text-slate-700">
                                                        {
                                                            displayValue(
                                                                record.provider
                                                                    ?.provider_platform
                                                            )
                                                        }
                                                    </td>

                                                    <td className="px-4 py-4">
                                                        <span className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-600">
                                                            {
                                                                displayValue(
                                                                    record.lifecycle
                                                                )
                                                            }
                                                        </span>
                                                    </td>

                                                    <td className="px-4 py-4 text-sm text-slate-600">
                                                        {
                                                            formatDate(
                                                                record.registered_at,
                                                                workspaceTimezone, workspaceLocale, workspaceDateFormat,
                                                            )
                                                        }
                                                    </td>
                                                </tr>
                                            )
                                        )}
                                    </tbody>
                                </table>
                            </div>
                        )}

                    </div>
                </section>

                <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">

                    <div className="flex flex-wrap items-start justify-between gap-6">
                        <div>
                            <div className="text-sm font-semibold text-slate-900">
                                Current Registry Evidence
                            </div>

                            <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-500">
                                These totals are read from the same
                                authoritative registry used by the
                                Evidence Explorer, Trading Records, and
                                Account Records pages.
                            </p>
                        </div>

                        <div className="text-right">
                            <div className="text-xs uppercase tracking-wider text-slate-400">
                                Total Evidence
                            </div>

                            <div className="mt-1 text-2xl font-bold text-slate-950">
                                {visibleSummary?.total_records.toLocaleString() ?? "—"}
                            </div>
                        </div>
                    </div>

                    <div className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                        {systemTypeCounts ? Object.entries(systemTypeCounts)
                            .sort(([, a], [, b]) => b - a)
                            .map(([type, count]) => (
                                <div key={type} className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
                                    <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">{type}</div>
                                    <div className="mt-1 text-lg font-bold text-slate-900">{count.toLocaleString()}</div>
                                </div>
                            )) : (
                                <div className="sm:col-span-2 lg:col-span-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 px-4 py-5 text-sm text-slate-500">
                                    {summaryLoading ? "Retrieving verified registry totals..." : "Canonical summary totals are unavailable until the workspace response is verified."}
                                </div>
                            )}
                    </div>
                </section>

                {visiblePagination && visiblePagination.total_pages > 0 && (
                    <div className="mt-5 flex items-center justify-between border-t border-slate-200 pt-4">
                        <div className="text-xs text-slate-500">
                            Page <span className="font-semibold text-slate-700">{visiblePagination.page.toLocaleString()}</span> of <span className="font-semibold text-slate-700">{visiblePagination.total_pages.toLocaleString()}</span>
                            {" · "}
                            {visiblePagination.total_records.toLocaleString()} system records
                        </div>

                        <div className="flex gap-2">
                            <button
                                type="button"
                                disabled={!visiblePagination.has_previous || loading}
                                onClick={() => {
                                    const previousPage = visiblePagination.page - 1;
                                    setPage(previousPage);
                                    void loadSystemRecords(previousPage);
                                }}
                                className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
                            >
                                Previous
                            </button>

                            <button
                                type="button"
                                disabled={!visiblePagination.has_next || loading}
                                onClick={() => {
                                    const nextPage = visiblePagination.page + 1;
                                    setPage(nextPage);
                                    void loadSystemRecords(nextPage);
                                }}
                                className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
                            >
                                Next
                            </button>
                        </div>
                    </div>
                )}

            </main>
        </div>
    );
}
