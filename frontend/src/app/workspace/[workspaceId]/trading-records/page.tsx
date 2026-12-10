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

type TradingTab =
  | "TRADE"
  | "ORDER"
  | "POSITION"
  | "EXECUTION"
  | "DEAL"
  | "INSTRUMENT"
  | "MARKET_DATA"
  | "QUOTE";

const TABS: Array<{
  key: TradingTab;
  label: string;
}> = [
  { key: "TRADE", label: "Trades" },
  { key: "ORDER", label: "Orders" },
  { key: "POSITION", label: "Positions" },
  { key: "EXECUTION", label: "Executions" },
  { key: "DEAL", label: "Deals" },
  { key: "INSTRUMENT", label: "Instruments" },
  { key: "MARKET_DATA", label: "Market Data" },
  { key: "QUOTE", label: "Quotes" },
];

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

function displayValue(value: unknown) {
  if (value === null || value === undefined || value === "") {
    return "—";
  }

  return String(value);
}

type EvidenceRegistryRecordWithProviderReference =
  V2EvidenceRegistryRecord & {
    provider_id?: string | null;
    provider_reference?: string | null;
  };

function getProviderReference(
  record: V2EvidenceRegistryRecord,
): string | null {
  const current =
    record as EvidenceRegistryRecordWithProviderReference;

  return (
    current.provider_reference ??
    current.provider_id ??
    record.provider.original_ticket_id ??
    record.provider.original_order_id ??
    record.provider.original_position_id ??
    record.provider.original_execution_id ??
    record.provider.original_deal_id ??
    null
  );
}

type TradingRecordsScope = {
  workspaceId: number;
  page: number;
  tab: TradingTab;
};

type TradingSummaryScope = {
  workspaceId: number;
};

function TradingRecordsFailureNotice({
  failure,
  area,
  onRetry,
}: {
  failure: EvidenceRegistryPageFailure;
  area: "records" | "summary";
  onRetry: () => void;
}) {
  const context = failure.context;

  if (failure.kind === "authorization") {
    return (
      <WorkspacePageStateBanner
        state={{ state: "authorization_restricted" }}
        context={context}
      />
    );
  }

  if (failure.kind === "plan") {
    return (
      <WorkspacePageStateBanner
        state={{ state: "plan_unavailable" }}
        context={context}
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
            ? "Retry loading this trading-record page."
            : "Retry retrieving the trading-record summary.",
        }}
        context={context}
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
      <p className="mt-2 text-sm leading-6 text-slate-600">{context}</p>
    </section>
  );
}

export default function TradingRecordsPage() {
  const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat } = useWorkspaceTime();
  const params = useParams<{
    workspaceId: string;
  }>();

  const workspaceId = Number(params.workspaceId);

  const [records, setRecords] =
    useState<V2EvidenceRegistryRecord[]>([]);

  const [recordsScope, setRecordsScope] =
    useState<TradingRecordsScope | null>(null);

  const [activeTab, setActiveTab] =
    useState<TradingTab>("TRADE");

  const [page, setPage] =
    useState(1);

  const pageSize = 50;

  const [pagination, setPagination] =
    useState<{
      page: number;
      page_size: number;
      total_records: number;
      total_pages: number;
      has_previous: boolean;
      has_next: boolean;
    } | null>(null);

  const [tabCounts, setTabCounts] =
    useState<Record<TradingTab, number> | null>(null);
  const [summaryScope, setSummaryScope] =
    useState<TradingSummaryScope | null>(null);

  const [loading, setLoading] = useState(true);
  const [summaryLoading, setSummaryLoading] = useState(false);
  const [pageFailure, setPageFailure] =
    useState<EvidenceRegistryPageFailure | null>(null);
  const [pageFailureScope, setPageFailureScope] =
    useState<TradingRecordsScope | null>(null);
  const [summaryFailure, setSummaryFailure] =
    useState<EvidenceRegistryPageFailure | null>(null);
  const [summaryFailureScope, setSummaryFailureScope] =
    useState<TradingSummaryScope | null>(null);

  const requestSequenceRef = useRef(0);
  const summaryRequestSequenceRef = useRef(0);

  async function loadTradingRecords(
    requestedPage: number = page,
    requestedTab: TradingTab = activeTab,
  ) {
    const requestId = ++requestSequenceRef.current;
    const requestedScope: TradingRecordsScope = {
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
      // A tab, page, or workspace change must never display records from a
      // different query context while the new scoped read is in flight.
      setRecords([]);
      setPagination(null);
      setRecordsScope(null);
      setPageFailure(null);
      setPageFailureScope(null);
    }

    try {
      const pageResponse =
        await api.getV2EvidenceRegistryPage(
          workspaceId,
          requestedPage,
          pageSize,
          requestedTab,
        );

      if (requestId !== requestSequenceRef.current) {
        return;
      }

      setRecords(pageResponse.records);
      setPagination(pageResponse.pagination);
      setRecordsScope(requestedScope);
      setPageFailure(null);
      setPageFailureScope(null);
    } catch (err) {
      if (requestId !== requestSequenceRef.current) {
        return;
      }

      console.error(err);
      const failure = resolveEvidenceRegistryPageFailure(err);
      setPageFailure(failure);
      setPageFailureScope(requestedScope);

      // Only a transient service failure on the exact same workspace/tab/page
      // may retain a previously verified snapshot. All other failures clear it.
      if (failure.kind !== "service" || !sameSnapshotScope) {
        setRecords([]);
        setPagination(null);
        setRecordsScope(null);
      }
    } finally {
      if (requestId === requestSequenceRef.current) {
        setLoading(false);
      }
    }
  }

  async function loadTradingSummary(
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
      const summaryResponse =
        await api.getV2EvidenceRegistrySummary(
          requestedWorkspaceId,
        );

      if (requestId !== summaryRequestSequenceRef.current) {
        return;
      }

      const counts = summaryResponse.evidence_type_counts;
      setTabCounts({
        TRADE: counts.TRADE ?? 0,
        ORDER: counts.ORDER ?? 0,
        POSITION: counts.POSITION ?? 0,
        EXECUTION: counts.EXECUTION ?? 0,
        DEAL: counts.DEAL ?? 0,
        INSTRUMENT: counts.INSTRUMENT ?? 0,
        MARKET_DATA: counts.MARKET_DATA ?? 0,
        QUOTE: counts.QUOTE ?? 0,
      });
      setSummaryScope({ workspaceId: requestedWorkspaceId });
      setSummaryFailure(null);
      setSummaryFailureScope(null);
    } catch (err) {
      if (requestId !== summaryRequestSequenceRef.current) {
        return;
      }

      console.error(err);
      const failure = resolveEvidenceRegistryPageFailure(err);
      setSummaryFailure(failure);
      setSummaryFailureScope({ workspaceId: requestedWorkspaceId });

      // A summary snapshot can survive only a transient failure in the same
      // workspace. Other decisions invalidate the old counts immediately.
      if (failure.kind !== "service" || !sameWorkspaceSnapshot) {
        setTabCounts(null);
        setSummaryScope(null);
      }
    } finally {
      if (requestId === summaryRequestSequenceRef.current) {
        setSummaryLoading(false);
      }
    }
  }

  useEffect(() => {
    if (!Number.isFinite(workspaceId) || workspaceId <= 0) {
      setRecords([]);
      setPagination(null);
      setRecordsScope(null);
      setPageFailure({
        kind: "neutral",
        context: "The workspace identifier is not valid. Trading records could not be requested.",
      });
      setPageFailureScope(null);
      setTabCounts(null);
      setSummaryScope(null);
      setSummaryFailure({
        kind: "neutral",
        context: "The workspace identifier is not valid. Registry summary counts could not be requested.",
      });
      setSummaryFailureScope(null);
      setLoading(false);
      setSummaryLoading(false);
      return () => {
        requestSequenceRef.current += 1;
        summaryRequestSequenceRef.current += 1;
      };
    }

    setPage(1);
    void Promise.all([
      loadTradingRecords(1, activeTab),
      loadTradingSummary(workspaceId),
    ]);

    return () => {
      // Invalidate reads started for a workspace that is no longer active.
      requestSequenceRef.current += 1;
      summaryRequestSequenceRef.current += 1;
    };
  }, [workspaceId]);

  const hasCurrentRecordsSnapshot =
    recordsScope?.workspaceId === workspaceId &&
    recordsScope?.page === page &&
    recordsScope?.tab === activeTab;
  const visibleRecords = hasCurrentRecordsSnapshot ? records : [];
  const visiblePagination = hasCurrentRecordsSnapshot ? pagination : null;
  const visibleTabCounts = summaryScope?.workspaceId === workspaceId
    ? tabCounts
    : null;
  const visiblePageFailure =
    pageFailureScope?.workspaceId === workspaceId &&
    pageFailureScope?.page === page &&
    pageFailureScope?.tab === activeTab
      ? pageFailure
      : null;
  const visibleSummaryFailure =
    summaryFailureScope?.workspaceId === workspaceId
      ? summaryFailure
      : null;

  const filteredRecords = visibleRecords;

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
              <h1 className="text-4xl font-bold text-slate-950">
                Trading Records
              </h1>

              <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-600">
                Canonical trading evidence workspace containing
                trades, orders, positions, executions, deals,
                instruments, market data, and quotes registered
                through the evidence pipeline.
              </p>
            </div>

            <button
              type="button"
              onClick={() =>
                void Promise.all([
                  loadTradingRecords(page, activeTab),
                  loadTradingSummary(workspaceId),
                ])
              }
              disabled={loading || summaryLoading}
              className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 shadow-sm transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <RefreshCw
                className={`h-4 w-4 ${
                  loading || summaryLoading ? "animate-spin" : ""
                }`}
              />
              Refresh
            </button>
          </div>
        </div>

        <div className="mb-6 space-y-3">
          {!Number.isFinite(workspaceId) || workspaceId <= 0 ? (
            <section
              role="status"
              aria-live="polite"
              data-evidence-registry-neutral="workspace"
              className="rounded-2xl border border-slate-200 bg-slate-50 px-5 py-4 text-slate-800"
            >
              <h2 className="text-sm font-semibold">Trading Records unavailable</h2>
              <p className="mt-2 text-sm leading-6 text-slate-600">The workspace identifier is not valid. No registry data has been displayed.</p>
            </section>
          ) : null}
          {visiblePageFailure ? (
            <TradingRecordsFailureNotice
              failure={visiblePageFailure}
              area="records"
              onRetry={() => void loadTradingRecords(page, activeTab)}
            />
          ) : null}
          {visibleSummaryFailure ? (
            <TradingRecordsFailureNotice
              failure={visibleSummaryFailure}
              area="summary"
              onRetry={() => void loadTradingSummary(workspaceId)}
            />
          ) : null}
        </div>

        <section className="overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">
          <div className="border-b border-slate-200 px-6 pt-5">
            <div className="flex flex-wrap gap-2">
              {TABS.map((tab) => {
                const active = activeTab === tab.key;

                return (
                  <button
                    key={tab.key}
                    type="button"
                    onClick={() => {
                      setActiveTab(tab.key);
                      setPage(1);
                      void loadTradingRecords(
                        1,
                        tab.key,
                      );
                    }}
                    className={[
                      "rounded-lg px-4 py-2 text-sm font-semibold transition",
                      active
                        ? "bg-slate-950 text-white"
                        : "border border-slate-200 text-slate-600 hover:bg-slate-50",
                    ].join(" ")}
                  >
                    {tab.label}
                    <span
                      className={[
                        "ml-2 rounded-full px-2 py-0.5 text-[10px]",
                        active
                          ? "bg-white/15 text-white"
                          : "bg-slate-100 text-slate-500",
                      ].join(" ")}
                    >
                      {visibleTabCounts
                        ? visibleTabCounts[tab.key].toLocaleString()
                        : "—"}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="px-6 py-5">
            <div className="mb-5">
              <div className="text-sm font-semibold text-slate-950">
                {TABS.find((tab) => tab.key === activeTab)?.label}
              </div>

              <div className="mt-1 text-xs text-slate-500">
                {visiblePagination
                  ? visiblePagination.total_records.toLocaleString()
                  : "—"}{" "}
                record
                {pagination?.total_records === 1
                  ? ""
                  : "s"}
              </div>
            </div>

            {loading && !hasCurrentRecordsSnapshot ? (
              <div className="py-16 text-center text-sm text-slate-500">
                Loading trading evidence...
              </div>
            ) : hasCurrentRecordsSnapshot && filteredRecords.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-14 text-center">
                <div className="text-sm font-semibold text-slate-800">
                  No {TABS.find(
                    (tab) => tab.key === activeTab
                  )?.label.toLowerCase()} found
                </div>

                <p className="mx-auto mt-2 max-w-xl text-sm leading-6 text-slate-500">
                  This workspace displays trading evidence that has
                  actually entered the Evidence Registry. A provider
                  connection alone does not create a trading record.
                </p>
              </div>
            ) : hasCurrentRecordsSnapshot ? (
              <div className="overflow-x-auto">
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
                        Provider Reference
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
                    {filteredRecords.map((record) => (
                      <tr
                        key={record.canonical_evidence_id}
                        className="transition hover:bg-slate-50"
                      >
                        <td className="px-5 py-4">
                          <a
                            href={`/workspace/${workspaceId}/evidence-explorer/${encodeURIComponent(
                              record.canonical_evidence_id
                            )}`}
                            className="font-mono text-xs font-semibold text-slate-900 hover:text-blue-700 hover:underline"
                          >
                            {record.canonical_evidence_id}
                          </a>

                          <div className="mt-1 text-[10px] text-slate-400">
                            {record.evidence_hash}
                          </div>
                        </td>

                        <td className="px-5 py-4">
                          <div className="text-sm font-semibold text-slate-900">
                            {record.provider.provider_name}
                          </div>

                          <div className="mt-1 text-xs text-slate-500">
                            {record.provider.provider_platform}
                          </div>
                        </td>

                        <td className="px-5 py-4">
                          <div className="font-mono text-xs text-slate-800">
                            {displayValue(
                              record.provider.broker_account_id
                            )}
                          </div>

                          {record.provider.account_state && (
                            <div className="mt-1 text-xs text-slate-500">
                              {record.provider.account_state}
                            </div>
                          )}
                        </td>

                        <td className="px-5 py-4">
                          <div className="font-mono text-xs text-slate-700">
                            {displayValue(
                              getProviderReference(record)
                            )}
                          </div>
                        </td>

                        <td className="px-5 py-4">
                          <span className="inline-flex rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-semibold text-slate-700">
                            {record.lifecycle.replace(
                              /_/g,
                              " "
                            )}
                          </span>
                        </td>

                        <td className="whitespace-nowrap px-5 py-4 text-xs text-slate-500">
                          {formatDate(record.registered_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : null}
          </div>
        </section>

        {visiblePagination && visiblePagination.total_pages > 0 && (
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
              {visiblePagination.total_records.toLocaleString()} records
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
                    visiblePagination.page - 1;

                  setPage(previousPage);

                  void loadTradingRecords(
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
                    visiblePagination.page + 1;

                  setPage(nextPage);

                  void loadTradingRecords(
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
