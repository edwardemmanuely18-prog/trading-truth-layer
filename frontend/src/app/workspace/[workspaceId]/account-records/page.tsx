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
import { useWorkspaceTime } from "../../../../components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "../../../../lib/workspace-time";
import {
    api,
    type V2EvidenceRegistryRecord,
} from "../../../../lib/api";

type AccountTab =
    | "ACCOUNT"
    | "BALANCE"
    | "PORTFOLIO"
    | "MARGIN"
    | "EQUITY"
    | "BUYING_POWER"
    | "COLLATERAL"
    | "CASH_FUNDING_TRANSACTION"
    | "DEPOSIT"
    | "WITHDRAWAL"
    | "FEE_COMMISSION"
    | "DIVIDEND_INCOME"
    | "CORPORATE_ACTION"
    | "ADJUSTMENT"
    | "RISK";

const TABS: Array<{
    key: AccountTab;
    label: string;
    evidenceTypes: string[];
}> = [
    { key: "ACCOUNT", label: "Accounts", evidenceTypes: ["ACCOUNT"] },
    { key: "BALANCE", label: "Balances", evidenceTypes: ["BALANCE"] },
    { key: "PORTFOLIO", label: "Portfolio", evidenceTypes: ["POSITION"] },
    { key: "EQUITY", label: "Equity", evidenceTypes: ["EQUITY"] },
    { key: "MARGIN", label: "Margin", evidenceTypes: ["MARGIN"] },
    { key: "BUYING_POWER", label: "Buying Power", evidenceTypes: ["BUYING_POWER"] },
    { key: "COLLATERAL", label: "Collateral", evidenceTypes: ["COLLATERAL"] },
    { key: "CASH_FUNDING_TRANSACTION", label: "Cash / Funding", evidenceTypes: ["CASH_FUNDING_TRANSACTION"] },
    { key: "DEPOSIT", label: "Deposits", evidenceTypes: ["DEPOSIT"] },
    { key: "WITHDRAWAL", label: "Withdrawals", evidenceTypes: ["WITHDRAWAL"] },
    { key: "FEE_COMMISSION", label: "Fees / Commissions", evidenceTypes: ["FEE_COMMISSION"] },
    { key: "DIVIDEND_INCOME", label: "Dividends / Income", evidenceTypes: ["DIVIDEND_INCOME"] },
    { key: "CORPORATE_ACTION", label: "Corporate Actions", evidenceTypes: ["CORPORATE_ACTION"] },
    { key: "ADJUSTMENT", label: "Adjustments", evidenceTypes: ["ADJUSTMENT"] },
    {
        key: "RISK",
        label: "Risk",
        evidenceTypes: ["EQUITY", "MARGIN", "BUYING_POWER", "COLLATERAL"],
    },
];

function displayValue(value: unknown) {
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

    return formatWorkspaceDateTime(
        date,
        timezone,
        { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", timeZoneName: "short", hour12: false },
        locale,
        dateFormat,
    );
}

type AccountRecordsScope = {
    workspaceId: number;
    page: number;
    tab: AccountTab;
};

type AccountSummaryScope = {
    workspaceId: number;
};

function AccountRecordsFailureNotice({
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
                        ? "Retry loading this account-record page."
                        : "Retry retrieving the account-record summary.",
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

export default function AccountRecordsPage() {
    const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat } = useWorkspaceTime();
    const params = useParams<{
        workspaceId: string;
    }>();

    const workspaceId = Number(
        params.workspaceId,
    );

    const [records, setRecords] = useState<V2EvidenceRegistryRecord[]>([]);
    const [recordsScope, setRecordsScope] = useState<AccountRecordsScope | null>(null);

    const [activeTab, setActiveTab] = useState<AccountTab>("ACCOUNT");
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

    const [tabCounts, setTabCounts] = useState<Record<AccountTab, number> | null>(null);
    const [summaryScope, setSummaryScope] = useState<AccountSummaryScope | null>(null);

    const [loading, setLoading] = useState(true);
    const [summaryLoading, setSummaryLoading] = useState(false);
    const [pageFailure, setPageFailure] = useState<EvidenceRegistryPageFailure | null>(null);
    const [pageFailureScope, setPageFailureScope] = useState<AccountRecordsScope | null>(null);
    const [summaryFailure, setSummaryFailure] = useState<EvidenceRegistryPageFailure | null>(null);
    const [summaryFailureScope, setSummaryFailureScope] = useState<AccountSummaryScope | null>(null);
    const [workspaceProblem, setWorkspaceProblem] = useState<string | null>(null);

    const requestSequenceRef = useRef(0);
    const summaryRequestSequenceRef = useRef(0);

    async function loadAccountRecords(
        requestedPage: number = page,
        requestedTab: AccountTab = activeTab,
    ) {
        const requestId = ++requestSequenceRef.current;
        const requestedScope: AccountRecordsScope = {
            workspaceId,
            page: requestedPage,
            tab: requestedTab,
        };
        const sameSnapshotScope =
            recordsScope?.workspaceId === workspaceId &&
            recordsScope?.page === requestedPage &&
            recordsScope?.tab === requestedTab;

        setLoading(true);
        if (!sameSnapshotScope) {
            // A tab, page, or workspace change must never show records from a
            // different server-filtered scope while the new read is pending.
            setRecords([]);
            setPagination(null);
            setRecordsScope(null);
            setPageFailure(null);
            setPageFailureScope(null);
        }

        try {
            const tab = TABS.find((item) => item.key === requestedTab);
            const pageResponse = await api.getV2EvidenceRegistryPage(
                workspaceId,
                requestedPage,
                pageSize,
                undefined,
                tab?.evidenceTypes,
            );

            if (requestId !== requestSequenceRef.current) return;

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

            // Retain a snapshot only for a recognized transient read failure
            // on the exact same workspace, tab and page.
            if (failure.kind !== "service" || !sameSnapshotScope) {
                setRecords([]);
                setPagination(null);
                setRecordsScope(null);
            }
        } finally {
            if (requestId === requestSequenceRef.current) setLoading(false);
        }
    }

    async function loadAccountSummary(
        requestedWorkspaceId: number = workspaceId,
    ) {
        const requestId = ++summaryRequestSequenceRef.current;
        const sameWorkspaceSnapshot =
            summaryScope?.workspaceId === requestedWorkspaceId &&
            tabCounts !== null;

        setSummaryLoading(true);
        if (!sameWorkspaceSnapshot) {
            setTabCounts(null);
            setSummaryScope(null);
            setSummaryFailure(null);
            setSummaryFailureScope(null);
        }

        try {
            const summaryResponse = await api.getV2EvidenceRegistrySummary(requestedWorkspaceId);
            if (requestId !== summaryRequestSequenceRef.current) return;

            const counts = summaryResponse.evidence_type_counts;
            const accountCount = counts.ACCOUNT ?? 0;
            const balanceCount = counts.BALANCE ?? 0;
            const equityCount = counts.EQUITY ?? 0;
            const marginCount = counts.MARGIN ?? 0;
            const buyingPowerCount = counts.BUYING_POWER ?? 0;
            const collateralCount = counts.COLLATERAL ?? 0;
            const cashFundingCount = counts.CASH_FUNDING_TRANSACTION ?? 0;
            const depositCount = counts.DEPOSIT ?? 0;
            const withdrawalCount = counts.WITHDRAWAL ?? 0;
            const feeCommissionCount = counts.FEE_COMMISSION ?? 0;
            const dividendIncomeCount = counts.DIVIDEND_INCOME ?? 0;
            const corporateActionCount = counts.CORPORATE_ACTION ?? 0;
            const adjustmentCount = counts.ADJUSTMENT ?? 0;

            setTabCounts({
                ACCOUNT: accountCount,
                BALANCE: balanceCount,
                PORTFOLIO: counts.POSITION ?? 0,
                MARGIN: marginCount,
                EQUITY: equityCount,
                BUYING_POWER: buyingPowerCount,
                COLLATERAL: collateralCount,
                CASH_FUNDING_TRANSACTION: cashFundingCount,
                DEPOSIT: depositCount,
                WITHDRAWAL: withdrawalCount,
                FEE_COMMISSION: feeCommissionCount,
                DIVIDEND_INCOME: dividendIncomeCount,
                CORPORATE_ACTION: corporateActionCount,
                ADJUSTMENT: adjustmentCount,
                RISK: equityCount + marginCount + buyingPowerCount + collateralCount,
            });
            setSummaryScope({ workspaceId: requestedWorkspaceId });
            setSummaryFailure(null);
            setSummaryFailureScope(null);
        } catch (err) {
            if (requestId !== summaryRequestSequenceRef.current) return;

            console.error(err);
            const failure = resolveEvidenceRegistryPageFailure(err);
            setSummaryFailure(failure);
            setSummaryFailureScope({ workspaceId: requestedWorkspaceId });

            // Counts can survive only a transient refresh failure in the same
            // workspace. A different decision invalidates the snapshot.
            if (failure.kind !== "service" || !sameWorkspaceSnapshot) {
                setTabCounts(null);
                setSummaryScope(null);
            }
        } finally {
            if (requestId === summaryRequestSequenceRef.current) setSummaryLoading(false);
        }
    }

    useEffect(() => {
        if (!Number.isFinite(workspaceId) || workspaceId <= 0) {
            setWorkspaceProblem("Invalid workspace ID.");
            setRecords([]);
            setPagination(null);
            setRecordsScope(null);
            setTabCounts(null);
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
            loadAccountRecords(1, activeTab),
            loadAccountSummary(workspaceId),
        ]);

        return () => {
            requestSequenceRef.current += 1;
            summaryRequestSequenceRef.current += 1;
        };
    }, [workspaceId]);

    const hasCurrentRecordsSnapshot =
        recordsScope?.workspaceId === workspaceId &&
        recordsScope?.page === page &&
        recordsScope?.tab === activeTab &&
        pagination !== null;
    const visibleRecords = hasCurrentRecordsSnapshot ? records : [];
    const visiblePagination = hasCurrentRecordsSnapshot ? pagination : null;
    const visiblePageFailure =
        pageFailureScope?.workspaceId === workspaceId &&
        pageFailureScope?.page === page &&
        pageFailureScope?.tab === activeTab
            ? pageFailure
            : null;

    const hasCurrentSummarySnapshot =
        summaryScope?.workspaceId === workspaceId && tabCounts !== null;
    const visibleTabCounts = hasCurrentSummarySnapshot ? tabCounts : null;
    const visibleSummaryFailure =
        summaryFailureScope?.workspaceId === workspaceId
            ? summaryFailure
            : null;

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
                                Account Records
                            </h1>

                            <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-600">
                                Canonical account and portfolio
                                evidence including balances,
                                equity, margin, portfolio
                                state, and risk, including account
                                observations supplied by Gateway
                                Engine providers.
                            </p>
                        </div>

                        <button
                            type="button"
                            onClick={() =>
                                void Promise.all([
                                    loadAccountRecords(page, activeTab),
                                    loadAccountSummary(),
                                ])
                            }
                            disabled={
                                loading || summaryLoading
                            }
                            className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 shadow-sm transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                            <RefreshCw
                                className={`h-4 w-4 ${
                                    loading
                                        ? "animate-spin"
                                        : ""
                                }`}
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
                        <AccountRecordsFailureNotice
                            failure={visiblePageFailure}
                            area="records"
                            onRetry={() => void loadAccountRecords(page, activeTab)}
                        />
                    </div>
                )}

                {visibleSummaryFailure && (
                    <div className="mb-4">
                        <AccountRecordsFailureNotice
                            failure={visibleSummaryFailure}
                            area="summary"
                            onRetry={() => void loadAccountSummary(workspaceId)}
                        />
                        {visibleSummaryFailure.kind === "service" && hasCurrentSummarySnapshot && (
                            <p className="mt-2 text-xs text-slate-500">Showing the last successfully retrieved tab counts for this workspace.</p>
                        )}
                    </div>
                )}

                <section className="overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">
                    <div className="border-b border-slate-200 px-6 pt-5">
                        <div className="flex flex-wrap gap-2">
                            {TABS.map(
                                (tab) => {
                                    const active =
                                        activeTab ===
                                        tab.key;

                                    return (
                                        <button
                                            key={
                                                tab.key
                                            }
                                            type="button"
                                            onClick={() => {
                                                setActiveTab(
                                                    tab.key,
                                                );

                                                setPage(
                                                    1,
                                                );

                                                void loadAccountRecords(
                                                    1,
                                                    tab.key,
                                                );
                                            }}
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
                                                {
                                                    visibleTabCounts
                                                        ? visibleTabCounts[tab.key].toLocaleString()
                                                        : "—"
                                                }
                                            </span>
                                        </button>
                                    );
                                },
                            )}
                        </div>
                    </div>

                    <div className="px-6 py-5">
                        <div className="mb-5">
                            <div className="text-sm font-semibold text-slate-950">
                                {
                                    TABS.find(
                                        (tab) =>
                                            tab.key ===
                                            activeTab,
                                    )?.label
                                }
                            </div>

                            <div className="mt-1 text-xs text-slate-500">
                                {visiblePagination
                                    ? visiblePagination.total_records.toLocaleString()
                                    : "—"}{" "}
                                record
                                {visiblePagination?.total_records ===
                                1
                                    ? ""
                                    : "s"}
                            </div>
                        </div>

                        {loading && !hasCurrentRecordsSnapshot ? (
                            <div className="py-16 text-center text-sm text-slate-500">
                                Loading account evidence...
                            </div>
                        ) : hasCurrentRecordsSnapshot && visibleRecords.length === 0 ? (
                            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-14 text-center">
                                <div className="text-sm font-semibold text-slate-800">
                                    No account evidence found
                                </div>

                                <p className="mx-auto mt-2 max-w-xl text-sm leading-6 text-slate-500">
                                    This workspace displays
                                    account evidence that has
                                    actually entered the Evidence Registry.
                                </p>
                            </div>
                        ) : !hasCurrentRecordsSnapshot ? (
                            <div role="status" aria-live="polite" className="rounded-xl border border-slate-200 bg-slate-50 px-6 py-10 text-center text-sm text-slate-600">
                                Account records are not currently available because the requested registry read has not been verified.
                            </div>
                        ) : (
                            <div className="overflow-x-auto">
                                {visiblePageFailure?.kind === "service" && hasCurrentRecordsSnapshot && (
                                    <p className="mb-3 text-xs text-slate-500">Showing the last successfully retrieved account-record snapshot for this workspace, tab and page.</p>
                                )}
                                <table className="min-w-full divide-y divide-slate-200">
                                    <thead className="bg-slate-50">
                                        <tr>
                                            <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Evidence
                                            </th>

                                            <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Provider
                                            </th>

                                            <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Account
                                            </th>

                                            <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Type
                                            </th>

                                            <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Lifecycle
                                            </th>

                                            <th className="px-5 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                                                Registered
                                            </th>
                                        </tr>
                                    </thead>

                                    <tbody className="divide-y divide-slate-200">
                                        {visibleRecords.map(
                                            (
                                                record,
                                            ) => (
                                                <tr
                                                    key={
                                                        record.canonical_evidence_id
                                                    }
                                                    className="transition hover:bg-slate-50"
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

                                                        <div className="mt-1 text-[10px] text-slate-400">
                                                            {
                                                                record.evidence_hash
                                                            }
                                                        </div>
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

                                                    <td className="px-5 py-4">
                                                        <div className="font-mono text-xs text-slate-800">
                                                            {displayValue(
                                                                record.provider
                                                                    .broker_account_id,
                                                            )}
                                                        </div>

                                                        <div className="mt-1 text-xs text-slate-500">
                                                            {displayValue(
                                                                record.provider
                                                                    .account_state,
                                                            )}
                                                        </div>
                                                    </td>

                                                    <td className="px-5 py-4">
                                                        <span className="inline-flex rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-700">
                                                            {
                                                                record.evidence_type
                                                            }
                                                        </span>
                                                    </td>

                                                    <td className="px-5 py-4">
                                                        <span className="inline-flex rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-700">
                                                            {record.lifecycle.replace(
                                                                /_/g,
                                                                " ",
                                                            )}
                                                        </span>
                                                    </td>

                                                    <td className="whitespace-nowrap px-5 py-4 text-xs text-slate-500">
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
                    </div>
                </section>

                {visiblePagination &&
                    visiblePagination.total_pages >
                        0 && (
                        <div className="mt-5 flex items-center justify-between border-t border-slate-200 pt-4">
                            <div className="text-xs text-slate-500">
                                Page{" "}
                                <span className="font-semibold text-slate-700">
                                    {visiblePagination.page.toLocaleString()}
                                </span>{" "}
                                of{" "}
                                <span className="font-semibold text-slate-700">
                                    {visiblePagination.total_pages.toLocaleString()}
                                </span>
                                {" · "}
                                {visiblePagination.total_records.toLocaleString()}{" "}
                                records
                            </div>

                            <div className="flex gap-2">
                                <button
                                    type="button"
                                    disabled={
                                        loading ||
                                        !visiblePagination.has_previous
                                    }
                                    onClick={() => {
                                        const previousPage =
                                            visiblePagination.page -
                                            1;

                                        setPage(
                                            previousPage,
                                        );

                                        void loadAccountRecords(
                                            previousPage,
                                            activeTab,
                                        );
                                    }}
                                    className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 disabled:opacity-40"
                                >
                                    Previous
                                </button>

                                <button
                                    type="button"
                                    disabled={
                                        loading ||
                                        !visiblePagination.has_next
                                    }
                                    onClick={() => {
                                        const nextPage =
                                            visiblePagination.page +
                                            1;

                                        setPage(
                                            nextPage,
                                        );

                                        void loadAccountRecords(
                                            nextPage,
                                            activeTab,
                                        );
                                    }}
                                    className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 disabled:opacity-40"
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
