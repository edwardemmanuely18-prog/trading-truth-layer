"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Search, RefreshCw, ChevronRight } from "lucide-react";
import { useParams } from "next/navigation";

import Navbar from "../../../../components/Navbar";
import WorkspacePageStateBanner from "../../../../components/WorkspacePageStateBanner";
import {
  resolveEvidenceRegistryPageFailure,
  type EvidenceRegistryPageFailure,
} from "../../../../components/evidence-registry/evidenceRegistryPageState";
import { useWorkspaceTime } from "../../../../components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "../../../../lib/workspace-time";
import { api } from "../../../../lib/api";

type RegistryRecord = {
  canonical_evidence_id: string;
  evidence_type: string;
  workspace_id: number | null;
  provider_id: string | null;
  evidence_hash: string;
  evidence_version: number;
  lifecycle: string;
  synchronization_batch: string | null;
  synchronization_session: string | null;
  registered_at: string | null;
  registered_at_utc: string | null;
  registered_at_timezone: string;

  provider: {
    provider_name: string;
    provider_platform: string;
    broker_server: string | null;
    broker_account_id: string | null;
    broker_account_name: string | null;
    account_state: string | null;
    account_currency: string | null;
    original_ticket_id: string | null;
    original_deal_id: string | null;
    original_order_id: string | null;
    original_position_id: string | null;
    original_execution_id: string | null;
  };

  metadata: Record<string, unknown>;
};

type RegistrySummary = {
  total_records: number;
  lifecycle_counts: Record<string, number>;
  provider_counts: Record<string, number>;
  evidence_type_counts: Record<string, number>;
};

type RegistryPagination = {
  page: number;
  page_size: number;
  total_records: number;
  total_pages: number;
  has_previous: boolean;
  has_next: boolean;
};

type RegistryFailedRead =
  | { kind: "registry"; workspaceId: number; page: number }
  | { kind: "search"; workspaceId: number; query: string; page: number };

const GATEWAY_EVIDENCE_TYPES = [
  "GATEWAY",
  "SESSION",
  "AUTHENTICATION",
  "ENDPOINT",
  "CONNECTION",
] as const;

const MARKET_EVIDENCE_TYPES = [
  "INSTRUMENT",
  "MARKET_DATA",
  "QUOTE",
  "PRICE",
  "SYMBOL",
] as const;

const COMMON_EVIDENCE_TYPES = [
  "ACCOUNT",
  "BALANCE",
  "BUYING_POWER",
  "COLLATERAL",
  "CASH_FUNDING_TRANSACTION",
  "CORPORATE_ACTION",
  "CUSTOM",
  "DEAL",
  "DEPOSIT",
  "DIVIDEND_INCOME",
  "EQUITY",
  "EXECUTION",
  "FEE_COMMISSION",
  "HISTORY",
  "MARGIN",
  "ORDER",
  "POSITION",
  "PROVIDER_SOURCE_RECORD",
  "TRADE",
  "WITHDRAWAL",
  "ADJUSTMENT",
] as const;

const EVIDENCE_CLASS_OPTIONS = [
  "PROVIDER_SOURCE",
  "PROVIDER_DERIVED",
  "TTL_RECONCILED",
  "UNCLASSIFIED",
] as const;

function evidenceClass(record: RegistryRecord): string {
  const metadataClass = record.metadata?.evidence_class;
  return metadataClass === null || metadataClass === undefined || String(metadataClass).trim() === ""
    ? "UNCLASSIFIED"
    : String(metadataClass).trim().toUpperCase();
}


function formatUtcDate(value: string | null) {
  if (!value) {
    return "—";
  }

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) {
    return value;
  }

  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "UTC",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
    timeZoneName: "short",
  }).format(date);
}

function formatLocalDate(value: string | null, timezone: string, locale: string, dateFormat: string) {
  if (!value) {
    return "—";
  }

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) {
    return value;
  }

  return formatWorkspaceDateTime(date, timezone, {
    year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit",
    hour12: false, timeZoneName: "short",
  }, locale, dateFormat);
}

function localTimezoneLabel(timezone: string) {
  return timezone || "UTC";
}

function displayValue(value: unknown) {
  if (value === null || value === undefined || value === "") {
    return "—";
  }

  return String(value);
}

function humanizeEnumLabel(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  const token = String(value).trim();
  if (!/^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$/.test(token)) {
    // Common single-token registry states should read like labels, not constants.
    if (/^[A-Z]{4,}$/.test(token) && ["INSTITUTIONAL", "REGISTERED", "VERIFIED", "DRAFT", "LOCKED", "PUBLISHED", "REVOKED", "ACTIVE", "EXPIRED", "FAILED", "PARTIAL"].includes(token)) {
      return token.charAt(0) + token.slice(1).toLowerCase();
    }
    return token;
  }

  const acronyms = new Set(["API", "HTTP", "HTTPS", "JSON", "XML", "URL", "UTC", "FX", "OMS", "EMS", "TTL", "UCS", "UEA", "TVS", "VAR", "MT4", "MT5", "IBKR", "PNL"]);
  return token.split("_").map((part) =>
    acronyms.has(part) ? part : part.charAt(0) + part.slice(1).toLowerCase(),
  ).join(" ");
}

function lifecycleLabel(value: string) {
  return humanizeEnumLabel(value);
}

function evidenceType(record: RegistryRecord) {
  if (!record.evidence_type) {
    return "—";
  }

  return record.evidence_type;
}

function readMetadataPath(root: unknown, path: string): unknown {
  let current = root;
  for (const part of path.split(".")) {
    if (current === null || current === undefined || typeof current !== "object") return undefined;
    current = (current as Record<string, unknown>)[part];
  }
  return current;
}

function evidenceEnvironmentLabel(record: RegistryRecord): string {
  const paths = [
    "institutional_source_environment_label",
    "institutional_source_environment",
    "source_environment_label",
    "source_environment",
    "source_native_payload.source_identity.environment",
    "institutional_source_raw_payload.source_identity.environment",
    "source_native_payload.environment",
    "institutional_source_raw_payload.environment",
    "environment",
  ];

  for (const path of paths) {
    const candidate = readMetadataPath(record.metadata, path);
    if (candidate === null || candidate === undefined || candidate === "") continue;
    const normalized = String(candidate).trim().toUpperCase().replace(/[^A-Z0-9]+/g, "_").replace(/^_+|_+$/g, "");
    if (["TEST", "TESTING", "DEMO", "PAPER", "PAPER_TRADING", "SANDBOX", "STAGING", "STAGE", "DEVELOPMENT", "DEV", "SIMULATED", "SIMULATION"].includes(normalized)) return "DEMO";
    if (["LIVE", "PRODUCTION", "PROD", "REAL", "PROD_LIVE"].includes(normalized)) return "LIVE";
    if (!['INSTITUTIONAL', 'UNKNOWN', 'UNSPECIFIED'].includes(normalized)) return humanizeEnumLabel(candidate);
  }

  return humanizeEnumLabel(record.provider.account_state);
}

function RegistryDistributionPanel({
  title,
  description,
  counts,
  totalRecords,
  maxEntries = 5,
}: {
  title: string;
  description: string;
  counts: Record<string, number> | null;
  totalRecords: number | null;
  maxEntries?: number;
}) {
  const entries = Object.entries(counts ?? {}).sort(
    (left, right) => right[1] - left[1] || left[0].localeCompare(right[0]),
  );
  const visibleEntries = entries.slice(0, maxEntries);
  const maximum = visibleEntries.reduce((value, [, count]) => Math.max(value, count), 0);

  return (
    <article className="min-w-0 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-slate-950">{title}</h2>
          <p className="mt-1 text-xs leading-5 text-slate-500">{description}</p>
        </div>
        <span className="shrink-0 rounded-md bg-slate-50 px-2 py-1 font-mono text-[10px] text-slate-500">
          {totalRecords === null ? "Not reported" : `${totalRecords.toLocaleString()} records`}
        </span>
      </div>
      {counts === null ? (
        <p className="mt-4 rounded-lg bg-slate-50 p-3 text-xs text-slate-500">No canonical distribution was returned.</p>
      ) : entries.length === 0 ? (
        <p className="mt-4 rounded-lg bg-slate-50 p-3 text-xs text-slate-500">The canonical registry returned no categories for this workspace.</p>
      ) : (
        <div className="mt-4 space-y-3">
          {visibleEntries.map(([name, count]) => (
            <div key={name}>
              <div className="mb-1 flex items-center justify-between gap-3">
                <span className="truncate text-xs font-medium text-slate-700">{humanizeEnumLabel(name)}</span>
                <span className="shrink-0 font-mono text-xs font-semibold tabular-nums text-slate-900">{count.toLocaleString()}</span>
              </div>
              <div className="h-1.5 overflow-hidden rounded-full bg-slate-100">
                <div
                  className="h-full rounded-full bg-gradient-to-r from-slate-700 to-blue-600"
                  style={{ width: `${maximum > 0 ? Math.max(1, (count / maximum) * 100) : 0}%` }}
                  aria-hidden="true"
                />
              </div>
            </div>
          ))}
        </div>
      )}
      {entries.length > visibleEntries.length && (
        <p className="mt-3 border-t border-slate-100 pt-3 text-[10px] text-slate-400">
          Showing {visibleEntries.length} of {entries.length} categories in the canonical summary.
        </p>
      )}
    </article>
  );
}

export default function EvidenceExplorerPage() {
  const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat } = useWorkspaceTime();
  const params = useParams<{
    workspaceId: string;
  }>();

  const workspaceId = Number(params.workspaceId);

  const [records, setRecords] = useState<RegistryRecord[]>([]);
  const [summary, setSummary] = useState<RegistrySummary | null>(null);
  const [pagination, setPagination] =
  useState<RegistryPagination | null>(null);
  const [page, setPage] = useState(1);

  const pageSize = 50;

  const [query, setQuery] = useState("");
  const [submittedQuery, setSubmittedQuery] = useState("");

  const [loading, setLoading] = useState(true);
  const [searching, setSearching] = useState(false);
  const [pageFailure, setPageFailure] = useState<EvidenceRegistryPageFailure | null>(null);
  const [failedRead, setFailedRead] = useState<RegistryFailedRead | null>(null);
  const [recordsWorkspaceId, setRecordsWorkspaceId] = useState<number | null>(null);
  const [summaryWorkspaceId, setSummaryWorkspaceId] = useState<number | null>(null);
  const readSequence = useRef(0);

  const [selectedProvider, setSelectedProvider] = useState("ALL");
  const [selectedLifecycle, setSelectedLifecycle] = useState("ALL");
  const [selectedEvidenceType, setSelectedEvidenceType] = useState("ALL");
  const [selectedEvidenceClass, setSelectedEvidenceClass] = useState("ALL");

  async function loadRegistry(
    requestedPage: number = page,
  ) {
    const requestId = ++readSequence.current;
    const requestWorkspaceId = workspaceId;

    try {
      setLoading(true);
      setSearching(false);

      const [registryResponse, summaryResponse] =
        await Promise.all([
          api.getV2EvidenceRegistryPage(
            requestWorkspaceId,
            requestedPage,
            pageSize,
            selectedEvidenceType === "ALL" ? undefined : selectedEvidenceType,
            undefined,
            {
              providerName: selectedProvider === "ALL" ? undefined : selectedProvider,
              lifecycle: selectedLifecycle === "ALL" ? undefined : selectedLifecycle,
              evidenceClass: selectedEvidenceClass === "ALL" ? undefined : selectedEvidenceClass,
            },
          ),
          api.getV2EvidenceRegistrySummary(
            requestWorkspaceId,
          ),
        ]);

      if (requestId !== readSequence.current) return;

      setRecords(registryResponse.records);
      setRecordsWorkspaceId(requestWorkspaceId);
      setPagination(registryResponse.pagination);
      setSummary(summaryResponse);
      setSummaryWorkspaceId(requestWorkspaceId);
      setSubmittedQuery("");
      setPageFailure(null);
      setFailedRead(null);
    } catch (err) {
      if (requestId !== readSequence.current) return;
      console.error(err);
      setPageFailure(resolveEvidenceRegistryPageFailure(err));
      setFailedRead({
        kind: "registry",
        workspaceId: requestWorkspaceId,
        page: requestedPage,
      });
    } finally {
      if (requestId === readSequence.current) {
        setLoading(false);
      }
    }
  }

  async function executeSearch(
    searchValue: string = query.trim(),
    requestedPage: number = 1,
  ) {
    const trimmed = searchValue.trim();

    if (!trimmed) {
      if (page !== 1) {
        setPage(1);
      } else {
        void loadRegistry(1);
      }
      return;
    }

    const requestId = ++readSequence.current;
    const requestWorkspaceId = workspaceId;

    try {
      setSearching(true);
      setLoading(false);

      const response = await api.searchV2EvidenceRegistry(
        requestWorkspaceId,
        trimmed,
        requestedPage,
        pageSize,
        {
          evidenceType: selectedEvidenceType === "ALL" ? undefined : selectedEvidenceType,
          providerName: selectedProvider === "ALL" ? undefined : selectedProvider,
          lifecycle: selectedLifecycle === "ALL" ? undefined : selectedLifecycle,
          evidenceClass: selectedEvidenceClass === "ALL" ? undefined : selectedEvidenceClass,
        },
      );

      if (requestId !== readSequence.current) return;

      setPagination(response.pagination);
      setRecords(response.results);
      setRecordsWorkspaceId(requestWorkspaceId);
      setSubmittedQuery(trimmed);
      setPageFailure(null);
      setFailedRead(null);
    } catch (err) {
      if (requestId !== readSequence.current) return;
      console.error(err);
      setPageFailure(resolveEvidenceRegistryPageFailure(err));
      setFailedRead({
        kind: "search",
        workspaceId: requestWorkspaceId,
        query: trimmed,
        page: requestedPage,
      });
    } finally {
      if (requestId === readSequence.current) {
        setSearching(false);
      }
    }
  }

  function retryFailedRead() {
    const retry = failedRead;
    if (!retry || retry.workspaceId !== workspaceId || loading || searching) return;

    if (retry.kind === "registry") {
      void loadRegistry(retry.page);
      return;
    }

    void executeSearch(retry.query, retry.page);
  }

  useEffect(() => {
    // A prior workspace/page failure must never carry into a new request scope.
    setPageFailure(null);
    setFailedRead(null);

    if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
      setPageFailure({
        kind: "neutral",
        context: "A valid workspace context could not be resolved. Return to the workspace selector and reopen Evidence Explorer.",
      });
      setFailedRead(null);
      setLoading(false);
      setSearching(false);
      return;
    }

    void loadRegistry(page);

    return () => {
      // Ignore any read response belonging to a previous page/workspace render.
      readSequence.current += 1;
    };
  }, [workspaceId, page, selectedProvider, selectedLifecycle, selectedEvidenceType, selectedEvidenceClass]);

  const providers = useMemo(() => {
    return Object.keys(summary?.provider_counts ?? {}).sort();
  }, [summary]);

  const lifecycles = useMemo(() => {
    return Object.keys(summary?.lifecycle_counts ?? {}).sort();
  }, [summary]);

  const evidenceTypes = useMemo(() => {
    const discovered = Object.keys(
      summary?.evidence_type_counts ?? {},
    );

    return Array.from(
      new Set([
        ...COMMON_EVIDENCE_TYPES,
        ...MARKET_EVIDENCE_TYPES,
        ...GATEWAY_EVIDENCE_TYPES,
        ...discovered,
      ]),
    ).sort();
  }, [summary]);

  const filteredRecords = useMemo(() => {
    return records.filter((record) => {
      if (
        selectedProvider !== "ALL" &&
        record.provider.provider_name !== selectedProvider
      ) {
        return false;
      }

      if (
        selectedLifecycle !== "ALL" &&
        record.lifecycle !== selectedLifecycle
      ) {
        return false;
      }

      if (
        selectedEvidenceType !== "ALL" &&
        evidenceType(record) !== selectedEvidenceType
      ) {
        return false;
      }

      if (
        selectedEvidenceClass !== "ALL" &&
        evidenceClass(record) !== selectedEvidenceClass
      ) {
        return false;
      }

      return true;
    });
  }, [
    records,
    selectedProvider,
    selectedLifecycle,
    selectedEvidenceType,
    selectedEvidenceClass,
  ]);

  // Retain an old snapshot only during a recognized transient service failure.
  // Authorization, entitlement, configuration and unclassified failures hide
  // prior data so a revoked or unverified read is never shown as current.
  const retainSameWorkspaceSnapshot = pageFailure === null || pageFailure.kind === "service";
  const hasCurrentRecords = recordsWorkspaceId === workspaceId && retainSameWorkspaceSnapshot;
  const hasCurrentSummary = summaryWorkspaceId === workspaceId && retainSameWorkspaceSnapshot;

  return (
    <div className="min-h-screen bg-slate-50">
      <Navbar workspaceId={workspaceId} />

      <main className="mx-auto max-w-7xl px-6 py-10">
        {/* Header */}
        <div className="mb-8">
          <div className="text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-400">
            Evidence Registry
          </div>

          <div className="mt-2 flex items-center justify-between gap-6">
            <div>
              <h1 className="text-4xl font-bold text-slate-950">
                Evidence Registry Dashboard
              </h1>

              <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-600">
                Workspace-scoped oversight of canonical registered evidence, lifecycle composition, provider labels, evidence types and record-level discovery.
                Canonical payloads and advanced lineage remain protected by the owning Registry access controls.
              </p>
            </div>

            <button
              type="button"
              onClick={() => {
                if (submittedQuery) {
                  void executeSearch(submittedQuery, pagination?.page ?? 1);
                } else if (page === 1) {
                  void loadRegistry(1);
                } else {
                  setPage(1);
                }
              }}
              disabled={loading || searching}
              className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 shadow-sm transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <RefreshCw
                className={`h-4 w-4 ${
                  loading ? "animate-spin" : ""
                }`}
              />
              Refresh
            </button>
          </div>
        </div>

        {/* Search */}
        <section className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
          <div className="flex flex-col gap-3 lg:flex-row">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />

              <input
                type="text"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    void executeSearch();
                  }
                }}
                placeholder="Search evidence, provider, account, order, position, hash..."
                className="w-full rounded-xl border border-slate-300 bg-slate-50 py-3 pl-11 pr-4 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:bg-white"
              />
            </div>

            <button
              type="button"
              onClick={() => void executeSearch()}
              disabled={searching}
              className="inline-flex items-center justify-center gap-2 rounded-xl bg-slate-950 px-6 py-3 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {searching ? "Searching..." : "Search Evidence"}
            </button>
          </div>

          {submittedQuery && hasCurrentRecords && (
            <div className="mt-3 text-xs text-slate-500">
              Search results for{" "}
              <span className="font-semibold text-slate-700">
                “{submittedQuery}”
              </span>
            </div>
          )}
        </section>

        {/* Verified access and read state */}
        {pageFailure?.kind === "authorization" && (
          <div className="mt-5">
            <WorkspacePageStateBanner
              state={{ state: "authorization_restricted" }}
              context={pageFailure.context}
            />
          </div>
        )}

        {pageFailure?.kind === "plan" && (
          <div className="mt-5">
            <WorkspacePageStateBanner
              state={{ state: "plan_unavailable" }}
              context={pageFailure.context}
            />
          </div>
        )}

        {pageFailure?.kind === "service" && (
          <div className="mt-5">
            <WorkspacePageStateBanner
              state={{
                state: "service_unavailable",
                onRetry: retryFailedRead,
                nextStep: "Retry the registry read. The requested workspace, page and search term are preserved.",
              }}
              context={pageFailure.context}
            />
          </div>
        )}

        {(pageFailure?.kind === "configuration" || pageFailure?.kind === "neutral") && (
          <section
            className="mt-5 rounded-2xl border border-slate-200 bg-slate-50 px-5 py-4"
            role="status"
            aria-live="polite"
            data-evidence-registry-state={pageFailure.kind}
          >
            <div className="text-sm font-semibold text-slate-900">
              {pageFailure.kind === "configuration"
                ? "Evidence Registry access is not configured"
                : "Evidence Registry response could not be verified"}
            </div>
            <p className="mt-1 text-sm leading-6 text-slate-700">{pageFailure.context}</p>
            <p className="mt-2 text-sm leading-6 text-slate-600">
              Next step: Contact your workspace administrator to review the registry state.
            </p>
          </section>
        )}

        {hasCurrentSummary && (
          <>
        <section className="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          <div className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Registered Evidence Records
            </div>

            <div className="mt-2 text-3xl font-bold text-slate-950">
              {summary?.total_records ?? 0}
            </div>
          </div>

          <div className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Provider Labels
            </div>

            <div className="mt-2 text-3xl font-bold text-slate-950">
              {providers.length}
            </div>
          </div>

          <div className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Evidence Types
            </div>

            <div className="mt-2 text-3xl font-bold text-slate-950">
              {Object.keys(summary?.evidence_type_counts ?? {}).length}
            </div>
          </div>

          <div className="rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Verified Lifecycle Records
            </div>

            <div className="mt-2 text-3xl font-bold text-slate-950">
              {summary?.lifecycle_counts?.VERIFIED ?? 0}
            </div>
            <p className="mt-2 text-[10px] leading-4 text-slate-500">VERIFIED is a Registry lifecycle state; it does not establish claim sufficiency or substitute for a separate integrity verification proof.</p>
          </div>
        </section>
        <section className="mt-6" aria-label="Canonical Registry composition">
          <div className="mb-3">
            <h2 className="text-sm font-semibold text-slate-950">Canonical Registry composition</h2>
            <p className="mt-1 text-xs leading-5 text-slate-500">Workspace-scoped counts from the canonical Evidence Registry V2 summary. Provider values are labels, not unique provider identities; evidence-type totals count values actually present in registered records.</p>
          </div>
          <div className="grid gap-4 xl:grid-cols-3">
            <RegistryDistributionPanel
              title="Lifecycle distribution"
              description="Canonical Registry lifecycle counts. Lifecycle state is separate from claim sufficiency and publication authorization."
              counts={summary?.lifecycle_counts ?? null}
              totalRecords={summary?.total_records ?? null}
              maxEntries={5}
            />
            <RegistryDistributionPanel
              title="Provider-label distribution"
              description="Top provider-name labels represented in workspace Registry records."
              counts={summary?.provider_counts ?? null}
              totalRecords={summary?.total_records ?? null}
              maxEntries={5}
            />
            <RegistryDistributionPanel
              title="Evidence-type distribution"
              description="Top evidence types present in canonical registered records. Static filter options are not included in this count."
              counts={summary?.evidence_type_counts ?? null}
              totalRecords={summary?.total_records ?? null}
              maxEntries={5}
            />
          </div>
        </section>
          </>
        )}

        {hasCurrentSummary && (
          <>
        <section className="mt-6 rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
          <div className="mb-4 text-sm font-semibold text-slate-950">
            Registry filters
          </div>
          <p className="mb-4 text-xs leading-5 text-slate-500">Filters are applied by the canonical workspace-scoped Registry page query before pagination. Changing a filter resets the record list to page one.</p>

          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
            <label className="block">
              <span className="mb-2 block text-xs font-semibold uppercase tracking-wider text-slate-400">
                Provider
              </span>

              <select
                value={selectedProvider}
                onChange={(event) => {
                  setQuery("");
                  setPage(1);
                  setSelectedProvider(event.target.value);
                }}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-800 outline-none focus:border-slate-500"
              >
                <option value="ALL">All Providers</option>

                {providers.map((provider) => (
                  <option key={provider} value={provider}>
                    {provider}
                  </option>
                ))}
              </select>
            </label>

            <label className="block">
              <span className="mb-2 block text-xs font-semibold uppercase tracking-wider text-slate-400">
                Lifecycle
              </span>

              <select
                value={selectedLifecycle}
                onChange={(event) => {
                  setQuery("");
                  setPage(1);
                  setSelectedLifecycle(event.target.value);
                }}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-800 outline-none focus:border-slate-500"
              >
                <option value="ALL">All Lifecycle States</option>

                {lifecycles.map((lifecycle) => (
                  <option key={lifecycle} value={lifecycle}>
                    {lifecycleLabel(lifecycle)}
                  </option>
                ))}
              </select>
            </label>

            <label className="block">
              <span className="mb-2 block text-xs font-semibold uppercase tracking-wider text-slate-400">
                Evidence Type
              </span>

              <select
                value={selectedEvidenceType}
                onChange={(event) => {
                  setQuery("");
                  setPage(1);
                  setSelectedEvidenceType(event.target.value);
                }}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-800 outline-none focus:border-slate-500"
              >
                <option value="ALL">All Evidence Types</option>

                <optgroup label="Common Evidence">
                  {evidenceTypes
                    .filter(
                      (type) =>
                        !GATEWAY_EVIDENCE_TYPES.includes(
                          type as (typeof GATEWAY_EVIDENCE_TYPES)[number],
                        ),
                    )
                    .map((type) => (
                      <option key={type} value={type}>
                        {humanizeEnumLabel(type)}
                        {summary?.evidence_type_counts?.[type] !== undefined
                          ? ` (${summary.evidence_type_counts[type]})`
                          : ""}
                      </option>
                    ))}
                </optgroup>

                <optgroup label="Gateway Engine Evidence">
                  {GATEWAY_EVIDENCE_TYPES.map((type) => {
                    const count =
                      summary?.evidence_type_counts?.[type] ?? 0;

                    return (
                      <option key={type} value={type}>
                        {humanizeEnumLabel(type)} ({count})
                      </option>
                    );
                  })}
                </optgroup>
              </select>
            </label>

            <label className="block">
              <span className="mb-2 block text-xs font-semibold uppercase tracking-wider text-slate-400">
                Evidence Class
              </span>

              <select
                value={selectedEvidenceClass}
                onChange={(event) => {
                  setQuery("");
                  setPage(1);
                  setSelectedEvidenceClass(event.target.value);
                }}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-800 outline-none focus:border-slate-500"
              >
                <option value="ALL">All Evidence Classes</option>
                {EVIDENCE_CLASS_OPTIONS.map((classification) => (
                  <option key={classification} value={classification}>
                    {humanizeEnumLabel(classification)}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </section>
          </>
        )}

        {/* Results */}
        <section className="mt-6 overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">
          <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
            <div>
              <div className="text-sm font-semibold text-slate-950">
                Registered Evidence
              </div>
              {loading && hasCurrentRecords && (
                <div className="mt-1 text-xs text-slate-500">
                  Refreshing registry data. The last successfully retrieved snapshot remains visible.
                </div>
              )}

              <div className="mt-1 text-xs text-slate-500">
                {hasCurrentRecords
                  ? pagination
                    ? submittedQuery
                      ? `${pagination.total_records.toLocaleString()} matching records`
                      : `${pagination.total_records.toLocaleString()} records matching the current Registry filters`
                    : `${filteredRecords.length.toLocaleString()} search result${filteredRecords.length === 1 ? "" : "s"}`
                  : "Registry totals appear after a successful read"}
              </div>
            </div>
          </div>

          {(!hasCurrentRecords && (loading || searching)) ? (
            <div className="px-5 py-16 text-center text-sm text-slate-500">
              Loading canonical evidence...
            </div>
          ) : !hasCurrentRecords ? (
            <div className="px-5 py-16 text-center">
              <div className="text-sm font-semibold text-slate-800">
                Registry records are not currently available
              </div>
              <p className="mx-auto mt-2 max-w-lg text-sm leading-6 text-slate-500">
                No verified registry snapshot is available for this workspace. Records and summary metrics will appear after a successful read.
              </p>
            </div>
          ) : filteredRecords.length === 0 ? (
            <div className="px-5 py-16 text-center">
              <div className="text-sm font-semibold text-slate-800">
                No registered evidence found
              </div>

              <p className="mx-auto mt-2 max-w-lg text-sm leading-6 text-slate-500">
                Connected providers do not automatically create registry
                records. Evidence appears here after it has passed through
                the synchronization and registry pipeline.
              </p>
            </div>
          ) : (
            <>
              <div className="hidden w-full overflow-hidden md:block">
                <table className="w-full table-fixed divide-y divide-slate-200">
                  <colgroup>
                    <col style={{ width: "16%" }} />
                    <col style={{ width: "10%" }} />
                    <col style={{ width: "15%" }} />
                    <col style={{ width: "10%" }} />
                    <col style={{ width: "12%" }} />
                    <col style={{ width: "7%" }} />
                    <col style={{ width: "8%" }} />
                    <col style={{ width: "18%" }} />
                    <col style={{ width: "4%" }} />
                  </colgroup>
                  <thead className="bg-slate-50">
                    <tr>
                      {[
                        "Evidence",
                        "Type",
                        "Provider",
                        "Evidence Class",
                        "Account",
                        "Environment",
                        "Lifecycle",
                        "Registered At",
                        "",
                      ].map((heading, index) => (
                        <th
                          key={`${heading || "open"}-${index}`}
                          className={`px-2.5 py-3 text-left text-[10px] font-semibold uppercase tracking-wide text-slate-500 ${index === 8 ? "text-right" : ""}`}
                        >
                          {heading}
                        </th>
                      ))}
                    </tr>
                  </thead>

                  <tbody className="divide-y divide-slate-200">
                    {filteredRecords.map((record) => (
                      <tr
                        key={record.canonical_evidence_id}
                        className="transition hover:bg-slate-50"
                      >
                        <td className="min-w-0 px-2.5 py-3 align-top">
                          <div
                            className="max-w-full truncate font-mono text-[11px] font-semibold text-slate-900"
                            title={record.canonical_evidence_id}
                          >
                            {record.canonical_evidence_id}
                          </div>
                          <div
                            className="mt-1 max-w-full truncate font-mono text-[10px] text-slate-400"
                            title={record.evidence_hash}
                          >
                            {record.evidence_hash}
                          </div>
                        </td>

                        <td className="min-w-0 px-2.5 py-3 align-top">
                          <span
                            className="inline-flex max-w-full whitespace-normal break-words rounded-lg bg-slate-100 px-2 py-1 text-[10px] font-semibold leading-4 text-slate-700"
                            title={record.evidence_type}
                          >
                            {humanizeEnumLabel(evidenceType(record))}
                          </span>
                        </td>

                        <td className="min-w-0 px-2.5 py-3 align-top">
                          <div
                            className="break-words text-xs font-semibold leading-4 text-slate-900"
                            title={record.provider.provider_name}
                          >
                            {record.provider.provider_name}
                          </div>
                          <div
                            className="mt-1 break-words text-[10px] leading-4 text-slate-500"
                            title={record.provider.provider_platform}
                          >
                            {humanizeEnumLabel(record.provider.provider_platform)}
                          </div>
                        </td>

                        <td className="min-w-0 px-2.5 py-3 align-top">
                          <span
                            className="inline-flex max-w-full whitespace-normal break-words rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-[10px] font-semibold leading-4 text-slate-700"
                            title={evidenceClass(record)}
                          >
                            {humanizeEnumLabel(evidenceClass(record))}
                          </span>
                        </td>

                        <td className="min-w-0 px-2.5 py-3 align-top">
                          <div
                            className="max-w-full truncate font-mono text-[10px] leading-4 text-slate-800"
                            title={displayValue(record.provider.broker_account_id)}
                          >
                            {displayValue(record.provider.broker_account_id)}
                          </div>
                          {record.provider.broker_account_name && (
                            <div
                              className="mt-1 max-w-full truncate text-[10px] leading-4 text-slate-500"
                              title={record.provider.broker_account_name}
                            >
                              {record.provider.broker_account_name}
                            </div>
                          )}
                        </td>

                        <td className="min-w-0 px-2.5 py-3 align-top">
                          <span
                            className="break-words text-[10px] font-semibold leading-4 text-slate-700"
                            title={evidenceEnvironmentLabel(record)}
                          >
                            {evidenceEnvironmentLabel(record)}
                          </span>
                        </td>

                        <td className="min-w-0 px-2.5 py-3 align-top">
                          <span className="inline-flex max-w-full whitespace-normal break-words rounded-lg border border-slate-200 px-2 py-1 text-[10px] font-semibold leading-4 text-slate-700">
                            {lifecycleLabel(record.lifecycle)}
                          </span>
                        </td>

                        <td className="min-w-0 px-2.5 py-3 align-top">
                          <div
                            className="break-words text-[10px] font-semibold leading-4 text-slate-700"
                            title={formatLocalDate(record.registered_at_utc, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                          >
                            {formatLocalDate(record.registered_at_utc, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                          </div>
                          <div className="mt-1 break-words text-[10px] leading-4 text-slate-500">
                            Local · {localTimezoneLabel(workspaceTimezone)}
                          </div>
                          <div
                            className="mt-1 break-words text-[10px] leading-4 text-slate-400"
                            title={formatUtcDate(record.registered_at_utc)}
                          >
                            UTC · {formatUtcDate(record.registered_at_utc)}
                          </div>
                        </td>

                        <td className="px-2 py-3 text-right align-top">
                          <a
                            href={`/workspace/${workspaceId}/evidence-explorer/${encodeURIComponent(record.canonical_evidence_id)}`}
                            className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-slate-200 text-slate-500 transition hover:bg-slate-100 hover:text-slate-900"
                            aria-label={`Open ${record.canonical_evidence_id}`}
                            title="Open evidence details"
                          >
                            <ChevronRight className="h-4 w-4" />
                          </a>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="space-y-3 p-3 md:hidden">
                {filteredRecords.map((record) => (
                  <article
                    key={`mobile-${record.canonical_evidence_id}`}
                    className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Evidence ID</div>
                        <div className="mt-1 break-all font-mono text-xs font-semibold text-slate-900">{record.canonical_evidence_id}</div>
                      </div>
                      <a
                        href={`/workspace/${workspaceId}/evidence-explorer/${encodeURIComponent(record.canonical_evidence_id)}`}
                        className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50"
                        aria-label={`Open ${record.canonical_evidence_id}`}
                        title="Open evidence details"
                      >
                        <ChevronRight className="h-4 w-4" />
                      </a>
                    </div>
                    <div className="mt-3 grid grid-cols-2 gap-3">
                      <div className="min-w-0">
                        <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Type</div>
                        <div className="mt-1 break-words text-xs text-slate-800">{humanizeEnumLabel(evidenceType(record))}</div>
                      </div>
                      <div className="min-w-0">
                        <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Provider</div>
                        <div className="mt-1 break-words text-xs font-semibold text-slate-800">{record.provider.provider_name}</div>
                        <div className="mt-1 break-words text-[10px] text-slate-500">{humanizeEnumLabel(record.provider.provider_platform)}</div>
                      </div>
                      <div className="min-w-0">
                        <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Evidence class</div>
                        <div className="mt-1 break-words text-xs text-slate-800">{humanizeEnumLabel(evidenceClass(record))}</div>
                      </div>
                      <div className="min-w-0">
                        <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Environment</div>
                        <div className="mt-1 break-words text-xs text-slate-800">{evidenceEnvironmentLabel(record)}</div>
                      </div>
                      <div className="min-w-0">
                        <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Account</div>
                        <div className="mt-1 break-words font-mono text-xs text-slate-800">{displayValue(record.provider.broker_account_id)}</div>
                      </div>
                      <div className="min-w-0">
                        <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Lifecycle</div>
                        <div className="mt-1 break-words text-xs text-slate-800">{lifecycleLabel(record.lifecycle)}</div>
                      </div>
                    </div>
                    <div className="mt-3 border-t border-slate-100 pt-3">
                      <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Registered at</div>
                      <div className="mt-1 break-words text-xs font-semibold text-slate-700">{formatLocalDate(record.registered_at_utc, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div>
                      <div className="mt-1 break-words text-[10px] text-slate-500">Local · {localTimezoneLabel(workspaceTimezone)}</div>
                      <div className="mt-1 break-words text-[10px] text-slate-400">UTC · {formatUtcDate(record.registered_at_utc)}</div>
                    </div>
                  </article>
                ))}
              </div>
            </>
          )}
        </section>

        {hasCurrentRecords && pagination && pagination.total_pages > 0 && (
          <div className="flex items-center justify-between border-t border-slate-200 px-5 py-4">
            <div className="text-xs text-slate-500">
              Page{" "}
              <span className="font-semibold text-slate-700">
                {pagination.page.toLocaleString()}
              </span>{" "}
              of{" "}
              <span className="font-semibold text-slate-700">
                {pagination.total_pages.toLocaleString()}
              </span>
              {" · "}
              {pagination.total_records.toLocaleString()} {submittedQuery ? "matching records" : "records matching the current filters"}
            </div>

            <div className="flex gap-2">
              <button
                type="button"
                disabled={
                  loading ||
                  searching ||
                  !pagination.has_previous
                }
                onClick={() => {
                  const previousPage = pagination.page - 1;
                  if (submittedQuery) {
                    void executeSearch(submittedQuery, previousPage);
                  } else {
                    setPage(previousPage);
                  }
                  window.scrollTo({ top: 0, behavior: "smooth" });
                }}
                className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
              >
                Previous
              </button>

              <button
                type="button"
                disabled={
                  loading ||
                  searching ||
                  !pagination.has_next
                }
                onClick={() => {
                  const nextPage = pagination.page + 1;
                  if (submittedQuery) {
                    void executeSearch(submittedQuery, nextPage);
                  } else {
                    setPage(nextPage);
                  }
                  window.scrollTo({ top: 0, behavior: "smooth" });
                }}
                className="rounded-lg border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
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
