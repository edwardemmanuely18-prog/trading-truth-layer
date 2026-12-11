"use client";

import { useEffect, useRef, useState } from "react";
import { RefreshCw } from "lucide-react";
import { useParams } from "next/navigation";

import Navbar from "../../../../components/Navbar";
import WorkspacePageStateBanner from "../../../../components/WorkspacePageStateBanner";
import {
    resolveEvidenceRegistryPageFailure,
    type EvidenceRegistryPageFailure,
} from "../../../../components/evidence-registry/evidenceRegistryPageState";
import {
    api,
    type V2EvidenceRegistrySummary,
} from "../../../../lib/api";

type DocumentTab =
    | "STATEMENTS"
    | "TRADE_REPORTS"
    | "CONFIRMATIONS"
    | "CONTRACTS"
    | "IMAGES"
    | "OCR";

const TABS: Array<{
    key: DocumentTab;
    label: string;
}> = [
    { key: "STATEMENTS", label: "Statements" },
    { key: "TRADE_REPORTS", label: "Trade Reports" },
    { key: "CONFIRMATIONS", label: "Confirmations" },
    { key: "CONTRACTS", label: "Contracts" },
    { key: "IMAGES", label: "Images" },
    { key: "OCR", label: "OCR" },
];

type SummaryScope = {
    workspaceId: number;
};

function isValidSummary(
    value: V2EvidenceRegistrySummary,
    requestedWorkspaceId: number,
): boolean {
    if (
        !value ||
        value.workspace_id !== requestedWorkspaceId ||
        !Number.isFinite(value.total_records) ||
        value.total_records < 0 ||
        !value.evidence_type_counts ||
        typeof value.evidence_type_counts !== "object" ||
        Array.isArray(value.evidence_type_counts)
    ) {
        return false;
    }

    return Object.values(value.evidence_type_counts).every(
        (count) => Number.isFinite(count) && count >= 0,
    );
}

function DocumentRegistryFailureNotice({
    failure,
    onRetry,
}: {
    failure: EvidenceRegistryPageFailure;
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
                    nextStep: "Retry retrieving the Document Records registry summary.",
                }}
                context={failure.context}
            />
        );
    }

    return (
        <section
            role="status"
            aria-live="polite"
            data-evidence-registry-neutral="document-summary"
            className="rounded-2xl border border-slate-200 bg-slate-50 px-5 py-4 text-slate-800"
        >
            <h2 className="text-sm font-semibold">Registry response not verified</h2>
            <p className="mt-2 text-sm leading-6 text-slate-600">{failure.context}</p>
        </section>
    );
}

export default function DocumentRecordsPage() {
    const params = useParams<{
        workspaceId: string;
    }>();
    const workspaceId = Number(params.workspaceId);
    const validWorkspaceId = Number.isSafeInteger(workspaceId) && workspaceId > 0;

    const [activeTab, setActiveTab] = useState<DocumentTab>("STATEMENTS");
    const [summary, setSummary] = useState<V2EvidenceRegistrySummary | null>(null);
    const [summaryScope, setSummaryScope] = useState<SummaryScope | null>(null);
    const [loading, setLoading] = useState(true);
    const [summaryFailure, setSummaryFailure] = useState<EvidenceRegistryPageFailure | null>(null);
    const [summaryFailureScope, setSummaryFailureScope] = useState<SummaryScope | null>(null);
    const [workspaceProblem, setWorkspaceProblem] = useState<string | null>(null);
    const requestSequenceRef = useRef(0);

    async function loadSummary(requestedWorkspaceId: number = workspaceId) {
        const requestId = ++requestSequenceRef.current;
        const sameWorkspaceSnapshot = summaryScope?.workspaceId === requestedWorkspaceId;

        if (!Number.isSafeInteger(requestedWorkspaceId) || requestedWorkspaceId <= 0) {
            setSummary(null);
            setSummaryScope(null);
            setSummaryFailure(null);
            setSummaryFailureScope(null);
            setWorkspaceProblem("A valid workspace context is required to retrieve Document Records.");
            setLoading(false);
            return;
        }

        setWorkspaceProblem(null);
        setLoading(true);

        if (!sameWorkspaceSnapshot) {
            // Never expose a summary from a different workspace while switching context.
            setSummary(null);
            setSummaryScope(null);
            setSummaryFailure(null);
            setSummaryFailureScope(null);
        }

        try {
            const response = await api.getV2EvidenceRegistrySummary(requestedWorkspaceId);
            if (requestId !== requestSequenceRef.current) return;

            if (!isValidSummary(response, requestedWorkspaceId)) {
                throw new Error("The registry summary did not match the requested workspace or its expected data contract.");
            }

            setSummary(response);
            setSummaryScope({ workspaceId: requestedWorkspaceId });
            setSummaryFailure(null);
            setSummaryFailureScope(null);
        } catch (error) {
            if (requestId !== requestSequenceRef.current) return;

            console.error(error);
            const failure = resolveEvidenceRegistryPageFailure(error);
            setSummaryFailure(failure);
            setSummaryFailureScope({ workspaceId: requestedWorkspaceId });

            // Only a recognized transient service failure can retain a verified
            // summary, and only for the identical workspace scope.
            if (failure.kind !== "service" || !sameWorkspaceSnapshot) {
                setSummary(null);
                setSummaryScope(null);
            }
        } finally {
            if (requestId === requestSequenceRef.current) {
                setLoading(false);
            }
        }
    }

    useEffect(() => {
        if (!validWorkspaceId) {
            requestSequenceRef.current += 1;
            setSummary(null);
            setSummaryScope(null);
            setSummaryFailure(null);
            setSummaryFailureScope(null);
            setWorkspaceProblem("A valid workspace context is required to retrieve Document Records.");
            setLoading(false);
            return () => {
                requestSequenceRef.current += 1;
            };
        }

        void loadSummary(workspaceId);
        return () => {
            // Invalidate in-flight requests when workspace context changes or unmounts.
            requestSequenceRef.current += 1;
        };
    }, [workspaceId]);

    const hasCurrentSummarySnapshot =
        validWorkspaceId &&
        summary !== null &&
        summaryScope?.workspaceId === workspaceId;
    const visibleSummary = hasCurrentSummarySnapshot ? summary : null;
    const visibleSummaryFailure =
        summaryFailure && summaryFailureScope?.workspaceId === workspaceId
            ? summaryFailure
            : null;
    const showingRetainedSnapshot =
        hasCurrentSummarySnapshot && visibleSummaryFailure?.kind === "service";
    const activeTabLabel = TABS.find((tab) => tab.key === activeTab)?.label ?? "Documents";

    return (
        <div className="min-h-screen bg-slate-50">
            <Navbar workspaceId={workspaceId} />

            <main className="mx-auto max-w-7xl px-6 py-10">
                <div className="mb-8">
                    <div className="text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-400">
                        Evidence Registry
                    </div>

                    <div className="mt-2 flex items-center justify-between gap-6">
                        <div>
                            <h1 className="text-4xl font-bold text-slate-950">Document Records</h1>
                            <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-600">
                                Provider report and document artifact classification surface. Provider artifacts are preserved at acquisition time and mapped into canonical evidence types in the Evidence Registry.
                            </p>
                        </div>

                        <button
                            type="button"
                            onClick={() => void loadSummary(workspaceId)}
                            disabled={loading || !validWorkspaceId}
                            className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 shadow-sm transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
                            Refresh
                        </button>
                    </div>
                </div>

                {workspaceProblem ? (
                    <section
                        role="status"
                        aria-live="polite"
                        data-evidence-registry-neutral="workspace"
                        className="mb-6 rounded-2xl border border-slate-200 bg-slate-50 px-5 py-4 text-slate-800"
                    >
                        <h2 className="text-sm font-semibold">Workspace context not verified</h2>
                        <p className="mt-2 text-sm leading-6 text-slate-600">{workspaceProblem}</p>
                    </section>
                ) : null}

                {visibleSummaryFailure ? (
                    <div className="mb-6">
                        <DocumentRegistryFailureNotice
                            failure={visibleSummaryFailure}
                            onRetry={() => {
                                if (!loading) void loadSummary(workspaceId);
                            }}
                        />
                    </div>
                ) : null}

                <section className="overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">
                    <div className="border-b border-slate-200 px-6 pt-5">
                        <div className="flex flex-wrap gap-2">
                            {TABS.map((tab) => {
                                const active = activeTab === tab.key;
                                return (
                                    <button
                                        key={tab.key}
                                        type="button"
                                        aria-pressed={active}
                                        onClick={() => setActiveTab(tab.key)}
                                        className={[
                                            "rounded-lg px-4 py-2 text-sm font-semibold transition",
                                            active
                                                ? "bg-slate-950 text-white"
                                                : "border border-slate-200 text-slate-600 hover:bg-slate-50",
                                        ].join(" ")}
                                    >
                                        {tab.label}
                                    </button>
                                );
                            })}
                        </div>
                    </div>

                    <div className="px-6 py-8">
                        <div className="mb-6">
                            <div className="text-sm font-semibold text-slate-950">{activeTabLabel}</div>
                            <div className="mt-1 text-xs text-slate-500">
                                {visibleSummary
                                    ? `${visibleSummary.total_records.toLocaleString()} canonical evidence records in this workspace registry`
                                    : loading
                                        ? "Retrieving the verified workspace registry summary…"
                                        : "The workspace registry summary has not been verified."}
                            </div>
                            {showingRetainedSnapshot ? (
                                <p className="mt-2 text-xs text-slate-500" data-evidence-registry-retained-snapshot="document-summary">
                                    Showing the last successfully retrieved registry summary for this workspace while the service is unavailable.
                                </p>
                            ) : null}
                        </div>

                        <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-12 text-center">
                            <div className="text-sm font-semibold text-slate-900">
                                Document categories are artifact classifications, not canonical evidence types.
                            </div>

                            <p className="mx-auto mt-3 max-w-2xl text-sm leading-6 text-slate-500">
                                This view presents the registry summary and the document artifact taxonomy. The available summary contract does not return document-artifact rows or category-specific counts, so those values are not inferred from canonical evidence-type totals.
                            </p>

                            <p className="mx-auto mt-3 max-w-2xl text-sm leading-6 text-slate-500">
                                The Reporting Engine preserves provider report artifacts and then maps their contents into canonical evidence such as ACCOUNT, ORDER, DEAL, BALANCE, CASH/FUNDING, FEE/COMMISSION, DIVIDEND/INCOME, CORPORATE ACTION, and PROVIDER_SOURCE_RECORD. Artifact labels such as statements, trade reports, confirmations, contracts, images, and OCR remain outside the canonical semantic evidence vocabulary.
                            </p>

                            <div className="mx-auto mt-5 max-w-xl rounded-lg border border-slate-200 bg-white px-5 py-4 text-left">
                                <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                    Current registry evidence types
                                </div>

                                <div className="mt-3 flex flex-wrap gap-2" aria-live="polite">
                                    {visibleSummary ? (
                                        Object.entries(visibleSummary.evidence_type_counts)
                                            .sort(([left], [right]) => left.localeCompare(right))
                                            .map(([type, count]) => (
                                                <span
                                                    key={type}
                                                    className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-600"
                                                >
                                                    <span>{type}</span>
                                                    <span className="font-semibold tabular-nums">{count.toLocaleString()}</span>
                                                </span>
                                            ))
                                    ) : loading ? (
                                        <span className="text-xs text-slate-400">Loading verified registry summary…</span>
                                    ) : visibleSummaryFailure ? (
                                        <span className="text-xs text-slate-400">Registry evidence types are unavailable until the summary is verified.</span>
                                    ) : (
                                        <span className="text-xs text-slate-400">No verified registry summary is available.</span>
                                    )}
                                </div>

                                {visibleSummary && Object.keys(visibleSummary.evidence_type_counts).length === 0 ? (
                                    <p className="mt-3 text-xs text-slate-500">
                                        {visibleSummary.total_records === 0
                                            ? "No canonical evidence types are currently registered in this workspace."
                                            : "The summary did not include an evidence-type breakdown for the registered records."}
                                    </p>
                                ) : null}
                            </div>
                        </div>
                    </div>
                </section>

                <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
                    <div className="text-sm font-semibold text-slate-900">Provider Report / Document Artifact Pipeline</div>
                    <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-500">
                        Provider Reporting first preserves the raw report artifact, hashes it, records source authority and acquisition method, and then maps the report into canonical evidence. The same Evidence Detail contract is used to inspect the resulting semantic records.
                    </p>
                </section>
            </main>
        </div>
    );
}
