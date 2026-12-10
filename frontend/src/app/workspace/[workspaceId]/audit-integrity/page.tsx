"use client";

import {
    useCallback,
    useEffect,
    useMemo,
    useRef,
    useState,
} from "react";

import { RefreshCw } from "lucide-react";

import { useParams } from "next/navigation";

import Navbar from "../../../../components/Navbar";
import WorkspacePageStateBanner, {
    type WorkspacePageState,
} from "../../../../components/WorkspacePageStateBanner";
import {
    resolveEvidenceRegistryPageFailure,
} from "../../../../components/evidence-registry/evidenceRegistryPageState";
import {
    isTransientReadFailure,
    isValidAuditEventsResponse,
    isValidEvidenceRegistryPageResponse,
    isValidEvidenceRegistrySummaryResponse,
} from "../../../../components/evidence-registry/auditIntegrityPageState";
import {
    getWorkspaceAccessErrorMessage,
    resolveWorkspaceAccessError,
} from "../../../../lib/workspace-access-messaging";
import { useWorkspaceTime } from "../../../../components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "../../../../lib/workspace-time";

import {
    api,
    type V2AuditEvent,
    type V2EvidenceRegistryRecord,
    type V2EvidenceRegistrySummary,
} from "../../../../lib/api";

type AuditTab =
    | "AUDIT_TIMELINE"
    | "INTEGRITY_REGISTRY"
    | "CHAIN_OF_CUSTODY"
    | "DIGITAL_SIGNATURES"
    | "VERIFICATION_EVENTS";

const TABS: Array<{
    key: AuditTab;
    label: string;
}> = [
    {
        key: "AUDIT_TIMELINE",
        label: "Audit Timeline",
    },
    {
        key: "INTEGRITY_REGISTRY",
        label: "Integrity Registry",
    },
    {
        key: "CHAIN_OF_CUSTODY",
        label: "Chain of Custody",
    },
    {
        key: "DIGITAL_SIGNATURES",
        label: "Digital Signatures",
    },
    {
        key: "VERIFICATION_EVENTS",
        label: "Verification Events",
    },
];

function displayValue(
    value: unknown,
): string {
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
    value: string | null | undefined,
    timezone: string,
    locale: string,
    dateFormat: string,
): string {
    if (!value) {
        return "—";
    }

    const date = new Date(value);

    if (Number.isNaN(date.getTime())) {
        return value;
    }

    return formatWorkspaceDateTime(
        date,
        timezone,
        { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", timeZoneName: "short", hour12: false },
        locale,
        dateFormat,
    );
}

function auditField(
    event: V2AuditEvent,
    key: string,
): unknown {
    return (
        event as unknown as Record<
            string,
            unknown
        >
    )[key];
}

function parseAuditObject(
    value: unknown,
): Record<string, unknown> | null {
    if (
        value === null ||
        value === undefined ||
        value === ""
    ) {
        return null;
    }

    if (
        typeof value === "object" &&
        !Array.isArray(value)
    ) {
        return value as Record<string, unknown>;
    }

    if (typeof value !== "string") {
        return null;
    }

    try {
        const parsed = JSON.parse(value);

        if (
            parsed &&
            typeof parsed === "object" &&
            !Array.isArray(parsed)
        ) {
            return parsed as Record<
                string,
                unknown
            >;
        }
    } catch {
        return null;
    }

    return null;
}

function humanizeAuditKey(
    key: string,
): string {
    return key
        .replace(/_/g, " ")
        .replace(/\b\w/g, (letter) =>
            letter.toUpperCase()
        );
}

function formatAuditObjectValue(
    key: string,
    value: unknown,
): string {
    if (
        value === null ||
        value === undefined
    ) {
        return "—";
    }

    if (
        typeof value === "boolean"
    ) {
        return value ? "Yes" : "No";
    }

    if (
        typeof value === "object"
    ) {
        return JSON.stringify(
            value,
        );
    }

    const text = String(value);

    const looksLikeHash =
        key.toLowerCase().includes("hash");

    if (
        looksLikeHash &&
        text.length > 32
    ) {
        return `${text.slice(0, 20)}…${text.slice(-8)}`;
    }

    return text;
}

function resolveAuditActor(
    event: V2AuditEvent,
): string {
    const directActor =
        auditField(
            event,
            "actor_id",
        );

    if (
        directActor !== null &&
        directActor !== undefined &&
        String(directActor).trim() !== ""
    ) {
        return String(
            directActor,
        );
    }

    const metadata =
        parseAuditObject(
            auditField(
                event,
                "metadata",
            ),
        );

    const metadataActor =
        metadata?.actor_user_id ??
        metadata?.actor_id ??
        metadata?.user_id;

    if (
        metadataActor !== null &&
        metadataActor !== undefined &&
        String(metadataActor).trim() !== ""
    ) {
        return `User #${metadataActor}`;
    }

    return "System / Unattributed";
}

function AuditObjectPanel({
    label,
    value,
}: {
    label: string;
    value: unknown;
}) {
    const parsed =
        parseAuditObject(
            value,
        );

    if (!parsed) {
        return (
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                    {label}
                </div>

                <div className="mt-2 break-words text-sm text-slate-700">
                    {displayValue(
                        value,
                    )}
                </div>
            </div>
        );
    }

    const entries =
        Object.entries(parsed);

    if (entries.length === 0) {
        return (
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                    {label}
                </div>

                <div className="mt-2 text-sm text-slate-500">
                    No recorded values.
                </div>
            </div>
        );
    }

    return (
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                {label}
            </div>

            <div className="mt-3 space-y-2">
                {entries.map(
                    ([key, entryValue]) => (
                        <div
                            key={key}
                            className="flex flex-col gap-1 border-b border-slate-200 pb-2 last:border-b-0 last:pb-0 sm:flex-row sm:items-start sm:justify-between sm:gap-6"
                        >
                            <div className="text-xs font-medium text-slate-500">
                                {humanizeAuditKey(
                                    key,
                                )}
                            </div>

                            <div
                                className="break-words text-right text-sm font-medium text-slate-800"
                                title={
                                    typeof entryValue ===
                                    "string"
                                        ? entryValue
                                        : undefined
                                }
                            >
                                {formatAuditObjectValue(
                                    key,
                                    entryValue,
                                )}
                            </div>
                        </div>
                    ),
                )}
            </div>
        </div>
    );
}

type AuditReadFailure = {
    kind: "authorization" | "service" | "neutral";
    context: string;
};

type ReadFailure = AuditReadFailure | ReturnType<typeof resolveEvidenceRegistryPageFailure>;

function resolveAuditReadFailure(error: unknown): AuditReadFailure {
    const accessFailure = resolveWorkspaceAccessError(error);
    if (accessFailure) {
        return {
            kind: "authorization",
            context: getWorkspaceAccessErrorMessage(accessFailure).description,
        };
    }
    if (isTransientReadFailure(error)) {
        return {
            kind: "service",
            context: "A network or server failure interrupted the audit-history read. A previously verified snapshot is retained only for this workspace.",
        };
    }
    return {
        kind: "neutral",
        context: "TTL could not verify the audit-history response. No registry plan or workspace authorization decision has been inferred from this response.",
    };
}

function toWorkspaceBannerState(
    kind: ReadFailure["kind"],
    onRetry: () => void,
): WorkspacePageState | null {
    if (kind === "authorization") {
        return { state: "authorization_restricted" };
    }
    if (kind === "plan") {
        return { state: "plan_unavailable" };
    }
    if (kind === "service") {
        return { state: "service_unavailable", onRetry };
    }
    return null;
}

function NeutralReadNotice({
    title,
    context,
}: {
    title: string;
    context: string;
}) {
    return (
        <div role="status" className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
            <div className="text-sm font-semibold text-slate-800">{title}</div>
            <p className="mt-1 text-sm leading-6 text-slate-600">{context}</p>
        </div>
    );
}

function DataUnavailableNotice({ label }: { label: string }) {
    return (
        <div role="status" className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-14 text-center text-sm text-slate-600">
            {label} are not available until TTL verifies a response for this workspace.
        </div>
    );
}

function StaleSnapshotNotice({ label }: { label: string }) {
    return (
        <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm leading-6 text-amber-900">
            Showing the last successfully retrieved {label} for this workspace. The latest refresh was interrupted by a service failure.
        </div>
    );
}

function FailurePresentation({
    label,
    failure,
    onRetry,
}: {
    label: string;
    failure: ReadFailure;
    onRetry: () => void;
}) {
    const sharedState = toWorkspaceBannerState(failure.kind, onRetry);
    return (
        <section className="space-y-2">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-500">{label}</div>
            {sharedState ? (
                <WorkspacePageStateBanner state={sharedState} context={failure.context} />
            ) : (
                <NeutralReadNotice title={`${label} could not be verified`} context={failure.context} />
            )}
        </section>
    );
}

export default function AuditIntegrityPage() {
    const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat } = useWorkspaceTime();
    const params = useParams<{
        workspaceId: string;
    }>();

    const workspaceId = Number(
        params.workspaceId,
    );

    const [activeTab, setActiveTab] = useState<AuditTab>("AUDIT_TIMELINE");

    const [auditEvents, setAuditEvents] = useState<V2AuditEvent[]>([]);
    const [evidenceRecords, setEvidenceRecords] = useState<V2EvidenceRegistryRecord[]>([]);
    const [summary, setSummary] = useState<V2EvidenceRegistrySummary | null>(null);

    const [auditEventsReady, setAuditEventsReady] = useState(false);
    const [evidenceRecordsReady, setEvidenceRecordsReady] = useState(false);
    const [summaryReady, setSummaryReady] = useState(false);

    const [auditLoading, setAuditLoading] = useState(false);
    const [evidenceLoading, setEvidenceLoading] = useState(false);
    const [summaryLoading, setSummaryLoading] = useState(false);

    const [auditFailure, setAuditFailure] = useState<AuditReadFailure | null>(null);
    const [evidenceFailure, setEvidenceFailure] = useState<ReturnType<typeof resolveEvidenceRegistryPageFailure> | null>(null);
    const [summaryFailure, setSummaryFailure] = useState<ReturnType<typeof resolveEvidenceRegistryPageFailure> | null>(null);

    const [auditSnapshotStale, setAuditSnapshotStale] = useState(false);
    const [evidenceSnapshotStale, setEvidenceSnapshotStale] = useState(false);
    const [summarySnapshotStale, setSummarySnapshotStale] = useState(false);

    const currentWorkspaceIdRef = useRef(workspaceId);
    currentWorkspaceIdRef.current = workspaceId;
    const auditRequestSequence = useRef(0);
    const evidenceRequestSequence = useRef(0);
    const summaryRequestSequence = useRef(0);
    const auditSnapshotWorkspaceRef = useRef<number | null>(null);
    const evidenceSnapshotWorkspaceRef = useRef<number | null>(null);
    const summarySnapshotWorkspaceRef = useRef<number | null>(null);

    const loadAuditEvents = useCallback(async () => {
        const requestWorkspaceId = workspaceId;
        const requestId = ++auditRequestSequence.current;
        if (!Number.isSafeInteger(requestWorkspaceId) || requestWorkspaceId <= 0) return;
        setAuditLoading(true);
        try {
            const response = await api.getUcsV2AuditEventsForWorkspace(
                requestWorkspaceId,
                { limit: 100 },
            );
            if (
                requestId !== auditRequestSequence.current ||
                currentWorkspaceIdRef.current !== requestWorkspaceId
            ) return;
            if (!isValidAuditEventsResponse(response, requestWorkspaceId)) {
                throw new Error("The audit-history response did not match the requested workspace or expected event structure.");
            }
            setAuditEvents(response);
            setAuditEventsReady(true);
            auditSnapshotWorkspaceRef.current = requestWorkspaceId;
            setAuditSnapshotStale(false);
            setAuditFailure(null);
        } catch (error) {
            if (
                requestId !== auditRequestSequence.current ||
                currentWorkspaceIdRef.current !== requestWorkspaceId
            ) return;
            const failure = resolveAuditReadFailure(error);
            const sameWorkspaceSnapshot = auditSnapshotWorkspaceRef.current === requestWorkspaceId;
            if (failure.kind !== "service" || !sameWorkspaceSnapshot) {
                setAuditEvents([]);
                setAuditEventsReady(false);
                auditSnapshotWorkspaceRef.current = null;
                setAuditSnapshotStale(false);
            } else {
                setAuditSnapshotStale(true);
            }
            setAuditFailure(failure);
        } finally {
            if (
                requestId === auditRequestSequence.current &&
                currentWorkspaceIdRef.current === requestWorkspaceId
            ) setAuditLoading(false);
        }
    }, [workspaceId]);

    const loadEvidenceRecords = useCallback(async () => {
        const requestWorkspaceId = workspaceId;
        const requestId = ++evidenceRequestSequence.current;
        if (!Number.isSafeInteger(requestWorkspaceId) || requestWorkspaceId <= 0) return;
        setEvidenceLoading(true);
        try {
            const response = await api.getV2EvidenceRegistryPage(
                requestWorkspaceId,
                1,
                50,
            );
            if (
                requestId !== evidenceRequestSequence.current ||
                currentWorkspaceIdRef.current !== requestWorkspaceId
            ) return;
            if (!isValidEvidenceRegistryPageResponse(response, requestWorkspaceId, 1, 50)) {
                throw new Error("The canonical evidence response did not match the requested workspace/page or expected pagination structure.");
            }
            setEvidenceRecords(response.records);
            setEvidenceRecordsReady(true);
            evidenceSnapshotWorkspaceRef.current = requestWorkspaceId;
            setEvidenceSnapshotStale(false);
            setEvidenceFailure(null);
        } catch (error) {
            if (
                requestId !== evidenceRequestSequence.current ||
                currentWorkspaceIdRef.current !== requestWorkspaceId
            ) return;
            const failure = resolveEvidenceRegistryPageFailure(error);
            const sameWorkspaceSnapshot = evidenceSnapshotWorkspaceRef.current === requestWorkspaceId;
            if (failure.kind !== "service" || !sameWorkspaceSnapshot) {
                setEvidenceRecords([]);
                setEvidenceRecordsReady(false);
                evidenceSnapshotWorkspaceRef.current = null;
                setEvidenceSnapshotStale(false);
            } else {
                setEvidenceSnapshotStale(true);
            }
            setEvidenceFailure(failure);
        } finally {
            if (
                requestId === evidenceRequestSequence.current &&
                currentWorkspaceIdRef.current === requestWorkspaceId
            ) setEvidenceLoading(false);
        }
    }, [workspaceId]);

    const loadSummary = useCallback(async () => {
        const requestWorkspaceId = workspaceId;
        const requestId = ++summaryRequestSequence.current;
        if (!Number.isSafeInteger(requestWorkspaceId) || requestWorkspaceId <= 0) return;
        setSummaryLoading(true);
        try {
            const response = await api.getV2EvidenceRegistrySummary(requestWorkspaceId);
            if (
                requestId !== summaryRequestSequence.current ||
                currentWorkspaceIdRef.current !== requestWorkspaceId
            ) return;
            if (!isValidEvidenceRegistrySummaryResponse(response, requestWorkspaceId)) {
                throw new Error("The Evidence Registry summary did not match the requested workspace or expected summary structure.");
            }
            setSummary(response);
            setSummaryReady(true);
            summarySnapshotWorkspaceRef.current = requestWorkspaceId;
            setSummarySnapshotStale(false);
            setSummaryFailure(null);
        } catch (error) {
            if (
                requestId !== summaryRequestSequence.current ||
                currentWorkspaceIdRef.current !== requestWorkspaceId
            ) return;
            const failure = resolveEvidenceRegistryPageFailure(error);
            const sameWorkspaceSnapshot = summarySnapshotWorkspaceRef.current === requestWorkspaceId;
            if (failure.kind !== "service" || !sameWorkspaceSnapshot) {
                setSummary(null);
                setSummaryReady(false);
                summarySnapshotWorkspaceRef.current = null;
                setSummarySnapshotStale(false);
            } else {
                setSummarySnapshotStale(true);
            }
            setSummaryFailure(failure);
        } finally {
            if (
                requestId === summaryRequestSequence.current &&
                currentWorkspaceIdRef.current === requestWorkspaceId
            ) setSummaryLoading(false);
        }
    }, [workspaceId]);

    const refreshAll = useCallback(() => {
        void loadAuditEvents();
        void loadEvidenceRecords();
        void loadSummary();
    }, [loadAuditEvents, loadEvidenceRecords, loadSummary]);

    useEffect(() => {
        auditRequestSequence.current += 1;
        evidenceRequestSequence.current += 1;
        summaryRequestSequence.current += 1;
        auditSnapshotWorkspaceRef.current = null;
        evidenceSnapshotWorkspaceRef.current = null;
        summarySnapshotWorkspaceRef.current = null;
        setAuditEvents([]);
        setEvidenceRecords([]);
        setSummary(null);
        setAuditEventsReady(false);
        setEvidenceRecordsReady(false);
        setSummaryReady(false);
        setAuditLoading(false);
        setEvidenceLoading(false);
        setSummaryLoading(false);
        setAuditFailure(null);
        setEvidenceFailure(null);
        setSummaryFailure(null);
        setAuditSnapshotStale(false);
        setEvidenceSnapshotStale(false);
        setSummarySnapshotStale(false);

        if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
            const context = "A valid workspace identifier is required before audit and integrity data can be retrieved.";
            setAuditFailure({ kind: "neutral", context });
            setEvidenceFailure({ kind: "neutral", context });
            setSummaryFailure({ kind: "neutral", context });
            return;
        }

        refreshAll();
        return () => {
            auditRequestSequence.current += 1;
            evidenceRequestSequence.current += 1;
            summaryRequestSequence.current += 1;
        };
    }, [workspaceId, refreshAll]);

    const verificationEvents =
        useMemo(() => {
            return auditEvents.filter(
                (event) => {
                    const eventType =
                        displayValue(
                            auditField(
                                event,
                                "event_type",
                            ),
                        ).toLowerCase();

                    const metadata =
                        displayValue(
                            auditField(
                                event,
                                "metadata",
                            ),
                        ).toLowerCase();

                    return (
                        eventType.includes(
                            "verif",
                        ) ||
                        metadata.includes(
                            "verif",
                        )
                    );
                },
            );
        }, [auditEvents]);

    const activeTabLabel =
        TABS.find(
            (tab) =>
                tab.key ===
                activeTab,
        )?.label ?? "Audit & Integrity";

    const integrityCount = summaryReady ? summary?.total_records ?? null : null;
    const auditCount = auditEventsReady ? auditEvents.length : null;
    const verificationCount = auditEventsReady ? verificationEvents.length : null;
    const evidenceCount = evidenceRecordsReady ? evidenceRecords.length : null;
    const activeTabLoading =
        activeTab === "AUDIT_TIMELINE" || activeTab === "VERIFICATION_EVENTS"
            ? auditLoading
            : activeTab === "INTEGRITY_REGISTRY" || activeTab === "CHAIN_OF_CUSTODY"
                ? evidenceLoading
                : false;
    const isRefreshing = auditLoading || evidenceLoading || summaryLoading;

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
                                Audit & Integrity
                            </h1>

                            <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-600">
                                Governance workspace for audit history,
                                evidence integrity, chain of custody,
                                signatures, and verification events.
                            </p>
                        </div>

                        <button
                            type="button"
                            onClick={refreshAll}
                            disabled={isRefreshing}
                            className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 shadow-sm disabled:cursor-not-allowed disabled:opacity-50"
                        >
                            <RefreshCw
                                className={
                                    isRefreshing
                                        ? "h-4 w-4 animate-spin"
                                        : "h-4 w-4"
                                }
                            />

                            Refresh
                        </button>
                    </div>
                </div>

                {(auditFailure || evidenceFailure || summaryFailure) && (
                    <div className="mb-6 space-y-4">
                        {auditFailure && (
                            <FailurePresentation
                                label="Audit history"
                                failure={auditFailure}
                                onRetry={() => void loadAuditEvents()}
                            />
                        )}
                        {evidenceFailure && (
                            <FailurePresentation
                                label="Canonical evidence and chain of custody"
                                failure={evidenceFailure}
                                onRetry={() => void loadEvidenceRecords()}
                            />
                        )}
                        {summaryFailure && (
                            <FailurePresentation
                                label="Registry summary"
                                failure={summaryFailure}
                                onRetry={() => void loadSummary()}
                            />
                        )}
                    </div>
                )}

                <section className="mb-6 grid gap-4 md:grid-cols-3">

                    <div className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
                        <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                            Audit Events Loaded
                        </div>

                        <div className="mt-2 text-3xl font-bold text-slate-950">
                            {auditCount === null ? "—" : auditCount.toLocaleString()}
                        </div>

                        <div className="mt-1 text-xs text-slate-500">
                            Latest workspace events
                        </div>
                    </div>

                    <div className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
                        <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                            Canonical Evidence
                        </div>

                        <div className="mt-2 text-3xl font-bold text-slate-950">
                            {integrityCount === null ? "—" : integrityCount.toLocaleString()}
                        </div>

                        <div className="mt-1 text-xs text-slate-500">
                            Records in the durable registry
                        </div>
                        {summarySnapshotStale && (
                            <div className="mt-2 text-xs font-medium text-amber-700">
                                Previously verified workspace summary; latest refresh failed.
                            </div>
                        )}
                    </div>

                    <div className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
                        <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                            Verification Events
                        </div>

                        <div className="mt-2 text-3xl font-bold text-slate-950">
                            {verificationCount === null ? "—" : verificationCount.toLocaleString()}
                        </div>

                        <div className="mt-1 text-xs text-slate-500">
                            Matching verification events
                        </div>
                    </div>

                </section>

                <section className="overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">

                    <div className="border-b border-slate-200 px-6 pt-5">
                        <div className="flex flex-wrap gap-2">
                            {TABS.map(
                                (
                                    tab,
                                ) => {
                                    const active =
                                        activeTab ===
                                        tab.key;

                                    let count: number | null = null;

                                    if (
                                        tab.key ===
                                        "AUDIT_TIMELINE"
                                    ) {
                                        count =
                                            auditCount;
                                    } else if (
                                        tab.key ===
                                        "INTEGRITY_REGISTRY"
                                    ) {
                                        count =
                                            integrityCount;
                                    } else if (
                                        tab.key ===
                                        "CHAIN_OF_CUSTODY"
                                    ) {
                                        count = evidenceCount;
                                    } else if (
                                        tab.key ===
                                        "VERIFICATION_EVENTS"
                                    ) {
                                        count =
                                            verificationCount;
                                    }

                                    return (
                                        <button
                                            key={
                                                tab.key
                                            }
                                            type="button"
                                            onClick={() =>
                                                setActiveTab(
                                                    tab.key,
                                                )
                                            }
                                            className={[
                                                "rounded-lg px-4 py-2 text-sm font-semibold transition",
                                                active
                                                    ? "bg-slate-950 text-white"
                                                    : "border border-slate-200 text-slate-600 hover:bg-slate-50",
                                            ].join(
                                                " ",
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
                                                    " ",
                                                )}
                                            >
                                                {count === null ? "—" : count}
                                            </span>
                                        </button>
                                    );
                                },
                            )}
                        </div>
                    </div>

                    <div className="px-6 py-7">

                        <div className="mb-5">
                            <div className="text-sm font-semibold text-slate-950">
                                {
                                    activeTabLabel
                                }
                            </div>
                        </div>

                        {activeTabLoading ? (
                            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-16 text-center">
                                <RefreshCw className="mx-auto h-5 w-5 animate-spin text-slate-400" />
                                <div className="mt-3 text-sm text-slate-600">
                                    Loading {activeTabLabel.toLowerCase()}...
                                </div>
                            </div>
                        ) : (
                            <>
                                {activeTab ===
                                    "AUDIT_TIMELINE" && (
                                    <div className="space-y-3">
                                        {auditSnapshotStale && <StaleSnapshotNotice label="audit events" />}
                                        {!auditEventsReady ? (
                                            <DataUnavailableNotice label="Audit events" />
                                        ) : auditEvents.length === 0 ? (
                                            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-14 text-center text-sm text-slate-500">
                                                No audit events were returned.
                                            </div>
                                        ) : (
                                            auditEvents.map(
                                                (
                                                    event,
                                                    index,
                                                ) => (
                                                    <div
                                                        key={
                                                            String(
                                                                auditField(
                                                                    event,
                                                                    "id",
                                                                ) ??
                                                                    index,
                                                            )
                                                        }
                                                        className="rounded-xl border border-slate-200 bg-white p-4"
                                                    >
                                                        <div className="flex flex-wrap items-start justify-between gap-4">
                                                            <div>
                                                                <div className="flex flex-wrap items-center gap-2">
                                                                    <span className="rounded-full border border-slate-200 bg-slate-100 px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-slate-600">
                                                                        {displayValue(auditField(event, "event_category"))}
                                                                    </span>
                                                                    <div className="font-semibold text-slate-900">
                                                                        {displayValue(auditField(event, "event_type"))}
                                                                    </div>
                                                                </div>

                                                                <div className="mt-2 text-xs text-slate-500">
                                                                    Claim {displayValue(auditField(event, "claim_id"))}
                                                                    {" · V"}
                                                                    {displayValue(auditField(event, "version_number"))}
                                                                    {" · "}
                                                                    {displayValue(auditField(event, "entity_type"))}
                                                                    {" · "}
                                                                    {displayValue(auditField(event, "entity_id"))}
                                                                </div>
                                                            </div>

                                                            <div className="text-right text-xs text-slate-500">
                                                                {formatDate(
                                                                    displayValue(
                                                                        auditField(
                                                                            event,
                                                                            "created_at",
                                                                        ),
                                                                    ),
                                                                    workspaceTimezone,
                                                                    workspaceLocale,
                                                                    workspaceDateFormat,
                                                                )}
                                                            </div>
                                                        </div>

                                                        {displayValue(auditField(event, "summary")) !== "—" && (
                                                            <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
                                                                <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                                                                    Summary
                                                                </div>
                                                                <div className="mt-1 text-sm leading-6 text-slate-700">
                                                                    {displayValue(auditField(event, "summary"))}
                                                                </div>
                                                            </div>
                                                        )}

                                                        <div className="mt-3 grid gap-3 md:grid-cols-3">
                                                            <div>
                                                                <div className="text-[10px] uppercase tracking-wider text-slate-400">
                                                                    Actor
                                                                </div>
                                                                <div className="mt-1 text-sm text-slate-700">
                                                                    {resolveAuditActor(event)}
                                                                </div>
                                                            </div>

                                                            <div>
                                                                <div className="text-[10px] uppercase tracking-wider text-slate-400">
                                                                    Source
                                                                </div>
                                                                <div className="mt-1 text-sm text-slate-700">
                                                                    {displayValue(auditField(event, "source_system"))}
                                                                </div>
                                                            </div>

                                                            <div>
                                                                <div className="text-[10px] uppercase tracking-wider text-slate-400">
                                                                    Entity
                                                                </div>

                                                                <div className="mt-1 text-sm text-slate-700">
                                                                    {displayValue(
                                                                        auditField(
                                                                            event,
                                                                            "entity_type",
                                                                        ),
                                                                    )}
                                                                    {" · "}
                                                                    {displayValue(
                                                                        auditField(
                                                                            event,
                                                                            "entity_id",
                                                                        ),
                                                                    )}
                                                                </div>
                                                            </div>

                                                            <div>
                                                                <div className="text-[10px] uppercase tracking-wider text-slate-400">
                                                                    Workspace
                                                                </div>

                                                                <div className="mt-1 text-sm text-slate-700">
                                                                    {displayValue(
                                                                        auditField(
                                                                            event,
                                                                            "workspace_id",
                                                                        ),
                                                                    )}
                                                                </div>
                                                            </div>
                                                        </div>

                                                        <div className="mt-4 grid gap-3 md:grid-cols-2">
                                                            <AuditObjectPanel
                                                                label="Previous State"
                                                                value={auditField(
                                                                    event,
                                                                    "old_state",
                                                                )}
                                                            />

                                                            <AuditObjectPanel
                                                                label="New State"
                                                                value={auditField(
                                                                    event,
                                                                    "new_state",
                                                                )}
                                                            />
                                                        </div>

                                                        {displayValue(
                                                            auditField(
                                                                event,
                                                                "metadata",
                                                            ),
                                                        ) !== "—" && (
                                                            <details className="mt-3 rounded-lg border border-slate-200 bg-slate-50">
                                                                <summary className="cursor-pointer px-3 py-2 text-xs font-semibold text-slate-600">
                                                                    Event Metadata
                                                                </summary>

                                                                <div className="border-t border-slate-200 p-3">
                                                                    <AuditObjectPanel
                                                                        label="Metadata"
                                                                        value={auditField(
                                                                            event,
                                                                            "metadata",
                                                                        )}
                                                                    />
                                                                </div>
                                                            </details>
                                                        )}
                                                    </div>
                                                ),
                                            )
                                        )}
                                    </div>
                                )}

                                {activeTab ===
                                    "INTEGRITY_REGISTRY" && (
                                    <>
                                    {evidenceSnapshotStale && <StaleSnapshotNotice label="canonical evidence records" />}
                                    {!evidenceRecordsReady ? (
                                        <DataUnavailableNotice label="Canonical evidence records" />
                                    ) : evidenceRecords.length === 0 ? (
                                        <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-14 text-center text-sm text-slate-500">
                                            No canonical evidence records were returned.
                                        </div>
                                    ) : (
                                    <div className="overflow-x-auto rounded-xl border border-slate-200">
                                        <table className="min-w-full">
                                            <thead className="bg-slate-50">
                                                <tr className="border-b border-slate-200">
                                                    <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                        Evidence
                                                    </th>

                                                    <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                        Type
                                                    </th>

                                                    <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                        Evidence Hash
                                                    </th>

                                                    <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                        Version
                                                    </th>

                                                    <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                        Lifecycle
                                                    </th>
                                                </tr>
                                            </thead>

                                            <tbody>
                                                {evidenceRecords.map(
                                                    (
                                                        record,
                                                    ) => (
                                                        <tr
                                                            key={
                                                                record.canonical_evidence_id
                                                            }
                                                            className="border-b border-slate-100 hover:bg-slate-50"
                                                        >
                                                            <td className="px-5 py-4">
                                                                <a
                                                                    href={`/workspace/${workspaceId}/evidence-explorer/${encodeURIComponent(
                                                                        record.canonical_evidence_id,
                                                                    )}`}
                                                                    className="font-mono text-xs font-semibold text-slate-900 hover:text-blue-700 hover:underline"
                                                                >
                                                                    {
                                                                        record.canonical_evidence_id
                                                                    }
                                                                </a>
                                                            </td>

                                                            <td className="px-5 py-4">
                                                                <span className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-700">
                                                                    {
                                                                        record.evidence_type
                                                                    }
                                                                </span>
                                                            </td>

                                                            <td className="max-w-sm break-all px-5 py-4 font-mono text-[11px] text-slate-600">
                                                                {
                                                                    record.evidence_hash
                                                                }
                                                            </td>

                                                            <td className="px-5 py-4 text-sm text-slate-700">
                                                                {
                                                                    record.evidence_version
                                                                }
                                                            </td>

                                                            <td className="px-5 py-4">
                                                                <span className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-700">
                                                                    {
                                                                        record.lifecycle
                                                                    }
                                                                </span>
                                                            </td>
                                                        </tr>
                                                    ),
                                                )}
                                            </tbody>
                                        </table>
                                    </div>
                                    )}
                                    </>
                                )}

                                {activeTab ===
                                    "CHAIN_OF_CUSTODY" && (
                                    <>
                                    {evidenceSnapshotStale && <StaleSnapshotNotice label="chain-of-custody records" />}
                                    {!evidenceRecordsReady ? (
                                        <DataUnavailableNotice label="Chain-of-custody records" />
                                    ) : evidenceRecords.length === 0 ? (
                                        <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-14 text-center text-sm text-slate-500">
                                            No canonical evidence records were returned for chain-of-custody review.
                                        </div>
                                    ) : (
                                    <div className="overflow-x-auto rounded-xl border border-slate-200">
                                        <table className="min-w-full">
                                            <thead className="bg-slate-50">
                                                <tr className="border-b border-slate-200">
                                                    <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                        Evidence
                                                    </th>

                                                    <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                        Session
                                                    </th>

                                                    <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                        Batch
                                                    </th>

                                                    <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                        Provider
                                                    </th>

                                                    <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                        Registered
                                                    </th>
                                                </tr>
                                            </thead>

                                            <tbody>
                                                {evidenceRecords.map(
                                                    (
                                                        record,
                                                    ) => (
                                                        <tr
                                                            key={
                                                                record.canonical_evidence_id
                                                            }
                                                            className="border-b border-slate-100"
                                                        >
                                                            <td className="px-5 py-4 font-mono text-xs text-slate-800">
                                                                {
                                                                    record.canonical_evidence_id
                                                                }
                                                            </td>

                                                            <td className="max-w-xs break-all px-5 py-4 font-mono text-[11px] text-slate-600">
                                                                {displayValue(
                                                                    record.synchronization_session,
                                                                )}
                                                            </td>

                                                            <td className="max-w-xs break-all px-5 py-4 font-mono text-[11px] text-slate-600">
                                                                {displayValue(
                                                                    record.synchronization_batch,
                                                                )}
                                                            </td>

                                                            <td className="px-5 py-4">
                                                                <div className="text-sm font-semibold text-slate-900">
                                                                    {
                                                                        record.provider
                                                                            .provider_name
                                                                    }
                                                                </div>

                                                                <div className="mt-1 text-xs text-slate-500">
                                                                    {
                                                                        record.provider
                                                                            .provider_platform
                                                                    }
                                                                </div>
                                                            </td>

                                                            <td className="whitespace-nowrap px-5 py-4 text-xs text-slate-600">
                                                                {formatDate(
                                                                    record.registered_at,
                                                                    workspaceTimezone, workspaceLocale, workspaceDateFormat,
                                                                )}
                                                            </td>
                                                        </tr>
                                                    ),
                                                )}
                                            </tbody>
                                        </table>
                                    </div>
                                    )}
                                    </>
                                )}

                                {activeTab ===
                                    "DIGITAL_SIGNATURES" && (
                                    <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-16 text-center">
                                        <div className="text-sm font-semibold text-slate-900">
                                            No dedicated digital-signature registry is currently exposed.
                                        </div>

                                        <p className="mx-auto mt-2 max-w-2xl text-sm leading-6 text-slate-500">
                                            This surface is intentionally not
                                            synthesizing signature records from
                                            hashes. When the signature contract
                                            is introduced, this tab can consume
                                            it directly.
                                        </p>
                                    </div>
                                )}

                                {activeTab ===
                                    "VERIFICATION_EVENTS" && (
                                    <div className="space-y-3">
                                        {auditSnapshotStale && <StaleSnapshotNotice label="verification events" />}
                                        <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm leading-6 text-slate-600">
                                            Showing canonical verification events for this workspace.
                                        </div>

                                        {!auditEventsReady ? (
                                            <DataUnavailableNotice label="Verification events" />
                                        ) : verificationEvents.length === 0 ? (
                                            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-14 text-center text-sm text-slate-500">
                                                No matching verification audit
                                                events were returned.
                                            </div>
                                        ) : (
                                            verificationEvents.map(
                                                (
                                                    event,
                                                    index,
                                                ) => (
                                                    <div
                                                        key={
                                                            String(
                                                                auditField(
                                                                    event,
                                                                    "id",
                                                                ) ??
                                                                    index,
                                                            )
                                                        }
                                                        className="rounded-xl border border-slate-200 p-4"
                                                    >
                                                        <div className="flex items-start justify-between gap-4">
                                                            <div>
                                                                <div className="text-sm font-semibold text-slate-900">
                                                                    {
                                                                        displayValue(
                                                                            auditField(
                                                                                event,
                                                                                "event_type",
                                                                            ),
                                                                        )
                                                                    }
                                                                </div>

                                                                <div className="mt-1 text-xs text-slate-500">
                                                                    {
                                                                        displayValue(
                                                                            auditField(
                                                                                event,
                                                                                "entity_type",
                                                                            ),
                                                                        )
                                                                    }
                                                                    {" · "}
                                                                    {
                                                                        displayValue(
                                                                            auditField(
                                                                                event,
                                                                                "entity_id",
                                                                            ),
                                                                        )
                                                                    }
                                                                </div>
                                                            </div>

                                                            <div className="text-xs text-slate-500">
                                                                {formatDate(
                                                                    displayValue(
                                                                        auditField(
                                                                            event,
                                                                            "created_at",
                                                                        ),
                                                                    ),
                                                                    workspaceTimezone,
                                                                    workspaceLocale,
                                                                    workspaceDateFormat,
                                                                )}
                                                            </div>
                                                        </div>
                                                    </div>
                                                ),
                                            )
                                        )}
                                    </div>
                                )}

                            </>
                        )}
                    </div>
                </section>

            </main>
        </div>
    );
}