"use client";

import { type FormEvent, type ReactNode, useCallback, useEffect, useState } from "react";
import {
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  FileCheck2,
  Filter,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import PublicVerificationLaunchButton from "@/components/claim-operations/PublicVerificationLaunchButton";
import { useOptionalWorkspaceTime } from "@/components/WorkspaceTimeProvider";
import { formatPublicDateValue, normalizePublicLabelSource } from "@/lib/ptl-public-display";
import {
  listPTLPublicClaims,
  type PTLPublicClaimRecord,
} from "@/lib/public-trust-layer-api";

const PAGE_SIZE = 50;

const CLAIM_TYPES = [
  "IDENTITY", "INFRASTRUCTURE", "FINANCIAL", "TRADING", "RISK", "GOVERNANCE",
  "DUE_DILIGENCE", "TRANSPARENCY", "INTEGRITY", "COMPLIANCE", "REPUTATION", "TRUST_INTELLIGENCE",
];

const ACRONYMS = new Set([
  "AUM", "API", "AML", "DAS/TPS", "ESG", "EUR", "GB", "GBP", "ID", "ISO",
  "KYC", "MCC", "NAV", "PTL", "SEC", "TPS", "TVS", "UCS", "UK", "URL",
  "USD", "USDT", "UTC",
]);

/** Convert enum-style identifiers for display without changing canonical values. */
function formatEnumLabel(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not supplied";
  const normalized = normalizePublicLabelSource(value).trim().replace(/_+/g, " ").replace(/\s+/g, " ");
  if (!normalized) return "Not supplied";
  return normalized.split(" ").map((word) => {
    const upper = word.toUpperCase();
    if (ACRONYMS.has(upper)) return upper;
    return `${word.charAt(0).toUpperCase()}${word.slice(1).toLowerCase()}`;
  }).join(" ");
}

function display(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not supplied";
  if (typeof value === "number") return Number.isFinite(value) ? String(value) : "Not supplied";
  return String(value);
}

function countDisplay(value: number | null | undefined, unit: string): string {
  return value === null || value === undefined ? "Not supplied" : `${display(value)} ${unit}`;
}

function dateDisplay(value: string | null | undefined, timezone?: string): string {
  return formatPublicDateValue(value, timezone);
}

function dateRange(start: string | null | undefined, end: string | null | undefined, timezone?: string): string {
  if (!start && !end) return "Not supplied";
  return `${dateDisplay(start, timezone)} – ${dateDisplay(end, timezone)}`;
}

function listDisplay(values: string[], humanize = false): string {
  if (!values.length) return "Not supplied";
  return values.map((value) => humanize ? formatEnumLabel(value) : value).join(", ");
}

function coverageDisplay(value: number | null): string {
  return value === null ? "Not supplied" : `${(value * 100).toFixed(1)}%`;
}

function InfoPanel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-3.5">
      <h3 className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">{title}</h3>
      <div className="mt-2 space-y-1.5 break-words text-xs leading-5 text-slate-700">{children}</div>
    </section>
  );
}

function StatusPill({ children, tone = "slate" }: { children: ReactNode; tone?: "slate" | "blue" | "green" }) {
  const tones = {
    slate: "border-slate-200 bg-slate-50 text-slate-700",
    blue: "border-blue-200 bg-blue-50 text-blue-800",
    green: "border-emerald-200 bg-emerald-50 text-emerald-800",
  };
  return <span className={`inline-flex items-center rounded-full border px-2.5 py-1 text-[10px] font-semibold ${tones[tone]}`}>{children}</span>;
}

function ClaimRecordRow({ record }: { record: PTLPublicClaimRecord }) {
  const [expanded, setExpanded] = useState(false);
  const workspaceTime = useOptionalWorkspaceTime();
  const displayTimezone = workspaceTime?.timezone || undefined;
  const { claim, claim_lifecycle: lifecycle, observed_scope: scope, evidence_basis: evidence, verification } = record;
  const score = verification.score === null
    ? "Not supplied"
    : `${verification.score}${verification.maximum === null ? "" : ` / ${verification.maximum}`}`;
  const snapshotId = record.canonical_snapshot.snapshot_id;

  return (
    <>
      <tr className="align-top transition-colors hover:bg-slate-50/80">
        <td className="px-4 py-4 sm:px-5">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-md bg-slate-100 px-2 py-1 text-[10px] font-semibold text-slate-700">{formatEnumLabel(claim.claim_type)}</span>
            <span className="text-[10px] text-slate-500">Claim #{display(claim.claim_number ?? claim.claim_id)} · Version {claim.version}</span>
          </div>
          <div className="mt-1.5 font-semibold leading-5 text-slate-950">{claim.name ?? "Untitled canonical claim"}</div>
          {claim.institutional_question ? <p className="mt-1 line-clamp-2 text-xs leading-5 text-slate-600">{claim.institutional_question}</p> : null}
          {claim.purpose ? <p className="mt-1 text-[11px] leading-4 text-slate-500">{claim.purpose}</p> : null}
        </td>
        <td className="px-4 py-4 sm:px-5">
          <div className="font-semibold leading-5 text-slate-900">{verification.state ? formatEnumLabel(verification.state) : "No result available"}</div>
          <div className="mt-1 text-xs text-slate-600">Band: {formatEnumLabel(verification.band)}</div>
          <div className="text-xs text-slate-600">Score: {score}</div>
        </td>
        <td className="px-4 py-4 sm:px-5">
          <div className="font-semibold text-slate-900">{countDisplay(evidence.evidence_count, "records")}</div>
          <div className="mt-1 text-xs text-slate-600">{countDisplay(evidence.evidence_type_count, "evidence types")}</div>
          <div className="text-xs text-slate-600">Coverage: {coverageDisplay(evidence.coverage_ratio)}</div>
        </td>
        <td className="px-4 py-4 sm:px-5 text-xs leading-5 text-slate-700">{dateRange(scope.period_start, scope.period_end, displayTimezone)}</td>
        <td className="px-4 py-4 sm:px-5">
          <div className="flex flex-wrap gap-1.5">
            <StatusPill tone="green">{formatEnumLabel(lifecycle.status)}</StatusPill>
            <StatusPill tone="blue">{formatEnumLabel(lifecycle.visibility)}</StatusPill>
          </div>
        </td>
        <td className="px-4 py-4 text-right">
          <button
            type="button"
            aria-expanded={expanded}
            onClick={() => setExpanded((current) => !current)}
            className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:border-slate-400 hover:bg-slate-50"
          >
            {expanded ? "Hide details" : "View details"}
            <ChevronDown className={`h-3.5 w-3.5 transition-transform ${expanded ? "rotate-180" : ""}`} />
          </button>
        </td>
      </tr>
      {expanded ? (
        <tr className="bg-slate-50/70">
          <td colSpan={6} className="border-t border-slate-100 px-4 py-4 sm:px-5">
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <InfoPanel title="Canonical TVS context">
                <div className="font-semibold text-slate-950">{verification.state ? formatEnumLabel(verification.state) : "No result available"}</div>
                <div>Band: {formatEnumLabel(verification.band)}</div>
                <div>Score: {score}</div>
                <div>TVS version: {display(verification.version)}</div>
                <div>TVS generated: {dateDisplay(verification.generated_at, displayTimezone)}</div>
                <div>Verification authority: {formatEnumLabel(verification.authority)}</div>
              </InfoPanel>
              <InfoPanel title="Observed evidence scope">
                <div>Period: {dateRange(scope.period_start, scope.period_end, displayTimezone)}</div>
                <div>Symbols: {listDisplay(scope.symbols)}</div>
                <div>Strategies: {listDisplay(scope.strategies)}</div>
                <div>Asset classes: {listDisplay(scope.asset_classes, true)}</div>
                <div>Currencies: {listDisplay(scope.currencies, true)}</div>
                <div>Jurisdictions: {listDisplay(scope.jurisdictions, true)}</div>
                <div>Evidence types: {listDisplay(scope.evidence_types, true)}</div>
                <div className="pt-1 text-[11px] text-slate-500">Observed evidence scope is not a substitute for the full declared claim scope.</div>
              </InfoPanel>
              <InfoPanel title="Evidence basis">
                <div>Evidence records: {display(evidence.evidence_count)}</div>
                <div>Evidence types: {display(evidence.evidence_type_count)}</div>
                <div>Sources: {display(evidence.source_count)}</div>
                <div>Reported quality: {formatEnumLabel(evidence.quality)}</div>
                <div>Coverage: {coverageDisplay(evidence.coverage_ratio)}</div>
                <div>Required coverage: {coverageDisplay(evidence.required_coverage_ratio)}</div>
                <div>Evidence condition: {formatEnumLabel(evidence.condition_status)}</div>
              </InfoPanel>
              <InfoPanel title="Canonical identity">
                <div>Claim ID: {claim.claim_id}</div>
                <div>Claim hash: {claim.claim_hash ? `${claim.claim_hash.slice(0, 16)}…` : "Not supplied"}</div>
                <div>Snapshot reference: Claim {claim.claim_id} · {formatEnumLabel(claim.claim_type)} · Version {claim.version}</div>
                <details className="pt-1">
                  <summary className="cursor-pointer text-[11px] font-semibold text-slate-600 hover:text-slate-900">Show exact canonical identifiers</summary>
                  <div className="mt-2 space-y-2">
                    {claim.claim_hash ? <div><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Claim hash</div><code className="mt-1 block break-all rounded bg-slate-100 p-2 text-[10px]">{claim.claim_hash}</code></div> : null}
                    {snapshotId ? <div><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Snapshot identifier</div><code className="mt-1 block break-all rounded bg-slate-100 p-2 text-[10px]">{snapshotId}</code></div> : null}
                  </div>
                </details>
              </InfoPanel>
            </div>

            <div className="mt-3 grid gap-3 sm:grid-cols-3">
              <InfoPanel title="Evidence condition"><div className="font-semibold text-slate-900">{formatEnumLabel(evidence.condition_status)}</div></InfoPanel>
              <InfoPanel title="PTL publication"><div className="font-semibold text-slate-900">{formatEnumLabel(record.ptl_publication.status)}</div><div>External access: {record.ptl_publication.external_access_enabled ? "Enabled" : "Disabled"}</div></InfoPanel>
              <InfoPanel title="Temporal validity"><div className="font-semibold text-slate-900">{formatEnumLabel(record.temporal_validity.status)}</div></InfoPanel>
            </div>

            {verification.limitations.length || verification.notes.length || record.notices.length ? (
              <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50/70 p-3">
                <div className="flex items-center gap-2 text-xs font-semibold text-amber-950"><ShieldAlert className="h-4 w-4" /> Limitations and source notices</div>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-xs leading-5 text-amber-950">
                  {[...verification.limitations, ...verification.notes, ...record.notices].map((notice, index) => <li key={`${index}-${notice}`}>{notice}</li>)}
                </ul>
              </div>
            ) : null}

            <div className="mt-3 flex flex-col gap-3 border-t border-slate-200 pt-3 sm:flex-row sm:items-center sm:justify-between">
              <p className="text-[11px] leading-5 text-slate-500">The TVS outcome is canonical for this claim version. It is not an endorsement; the verification route is a locator, not proof of artifact integrity. No PTL publication or profile-subject association is inferred.</p>
              {record.verification_path && verification.available ? (
                <PublicVerificationLaunchButton
                  href={record.verification_path}
                  variant="canonical"
                />
              ) : (
                <span role="status" className="shrink-0 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-500">Canonical verification route unavailable</span>
              )}
            </div>
          </td>
        </tr>
      ) : null}
    </>
  );
}

type ClaimPage = {
  items: PTLPublicClaimRecord[];
  nextCursor: string | null;
  hasNext: boolean;
};

type FetchPageOptions = {
  searchValue: string;
  claimTypeValue: string;
  sortValue: "NEWEST" | "OLDEST";
  cursorValue?: string | null;
  pageIndexValue: number;
  resetHistory?: boolean;
};

export default function PublicClaimsVerificationWorkspace({ workspaceId }: { workspaceId: number }) {
  const [pages, setPages] = useState<ClaimPage[]>([]);
  const [pageIndex, setPageIndex] = useState(0);
  const [searchInput, setSearchInput] = useState("");
  const [activeSearch, setActiveSearch] = useState("");
  const [claimType, setClaimType] = useState("");
  const [activeClaimType, setActiveClaimType] = useState("");
  const [sort, setSort] = useState<"NEWEST" | "OLDEST">("NEWEST");
  const [activeSort, setActiveSort] = useState<"NEWEST" | "OLDEST">("NEWEST");
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const fetchPage = useCallback(async (options: FetchPageOptions) => {
    setLoading(true);
    setError(null);
    try {
      const result = await listPTLPublicClaims(workspaceId, {
        search: options.searchValue,
        claimType: options.claimTypeValue || undefined,
        sort: options.sortValue,
        pageSize: PAGE_SIZE,
        cursor: options.cursorValue,
      });
      const nextPage: ClaimPage = {
        items: result.items,
        nextCursor: result.next_cursor,
        hasNext: result.has_next,
      };
      setPages((current) => {
        const next = options.resetHistory ? [] : current.slice(0, options.pageIndexValue);
        next[options.pageIndexValue] = nextPage;
        return next;
      });
      setPageIndex(options.pageIndexValue);
      setTotal(result.total);
      setActiveSearch(options.searchValue);
      setActiveClaimType(options.claimTypeValue);
      setActiveSort(options.sortValue);
    } catch (failure) {
      setError(failure);
      if (options.resetHistory) {
        setPages([]);
        setPageIndex(0);
      }
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    void fetchPage({ searchValue: "", claimTypeValue: "", sortValue: "NEWEST", pageIndexValue: 0, resetHistory: true });
  }, [fetchPage]);

  const submitFilters = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void fetchPage({
      searchValue: searchInput.trim(),
      claimTypeValue: claimType,
      sortValue: sort,
      pageIndexValue: 0,
      resetHistory: true,
    });
  };

  const currentPage = pages[pageIndex];
  const records = currentPage?.items ?? [];
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const startRecord = total === 0 || records.length === 0 ? 0 : (pageIndex * PAGE_SIZE) + 1;
  const endRecord = startRecord === 0 ? 0 : Math.min(pageIndex * PAGE_SIZE + records.length, total);
  const canGoPrevious = pageIndex > 0;
  const canGoNext = Boolean(currentPage?.hasNext && currentPage.nextCursor);

  const refresh = () => {
    const cursorValue = pageIndex === 0 ? null : pages[pageIndex - 1]?.nextCursor ?? null;
    void fetchPage({
      searchValue: activeSearch,
      claimTypeValue: activeClaimType,
      sortValue: activeSort,
      cursorValue,
      pageIndexValue: pageIndex,
    });
  };

  const goPrevious = () => {
    if (!canGoPrevious || loading) return;
    setPageIndex((current) => Math.max(0, current - 1));
  };

  const goNext = () => {
    if (!canGoNext || loading || !currentPage?.nextCursor) return;
    const nextIndex = pageIndex + 1;
    const cachedPage = pages[nextIndex];
    if (cachedPage) {
      setPageIndex(nextIndex);
      return;
    }
    void fetchPage({
      searchValue: activeSearch,
      claimTypeValue: activeClaimType,
      sortValue: activeSort,
      cursorValue: currentPage.nextCursor,
      pageIndexValue: nextIndex,
    });
  };

  const pagination = (
    <nav aria-label="Claim records pagination" className="flex flex-col gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
      <div className="text-xs text-slate-600">
        <span className="font-semibold text-slate-900">Showing {startRecord.toLocaleString()}–{endRecord.toLocaleString()}</span>
        <span> of {total.toLocaleString()} matching canonical claims</span>
        <span className="ml-2 text-slate-400">· {PAGE_SIZE} per page</span>
      </div>
      <div className="flex items-center justify-between gap-3 sm:justify-end">
        <span className="text-xs font-medium text-slate-500">Page {pageIndex + 1} of {pageCount}</span>
        <div className="flex items-center gap-2">
          <button type="button" onClick={goPrevious} disabled={!canGoPrevious || loading} className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40">
            <ChevronLeft className="h-3.5 w-3.5" /> Previous
          </button>
          <button type="button" onClick={goNext} disabled={!canGoNext || loading} className="inline-flex items-center gap-1 rounded-lg bg-slate-950 px-3 py-2 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40">
            Next <ChevronRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </nav>
  );

  return (
    <div className="space-y-5">
      <header className="flex flex-col gap-4 border-b border-slate-200 pb-5 lg:flex-row lg:items-end lg:justify-between">
        <div className="max-w-4xl">
          <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
            <FileCheck2 className="h-4 w-4" aria-hidden="true" /> Public Trust Layer · Canonical claim records
          </div>
          <h1 className="mt-2 text-2xl font-semibold tracking-[-0.035em] text-slate-950">Public Claims &amp; Verification Records</h1>
          <p className="mt-2 text-sm leading-6 text-slate-600">Read-only directory of Claim Operations versions already marked Locked and Public, with their exact canonical TVS context and links to the existing verification records.</p>
        </div>
        <button type="button" onClick={refresh} disabled={loading} className="inline-flex items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
        </button>
      </header>

      <div className="rounded-2xl border border-blue-200 bg-blue-50/70 px-4 py-3 text-sm text-blue-950">
        <div className="flex items-start gap-3">
          <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0" />
          <div>
            <p className="font-semibold">Read-only canonical directory — not a PTL publication</p>
            <p className="mt-1 text-xs leading-5 text-blue-900">PTL does not create claim identifiers, verification outcomes, approval or public access here. Claim lifecycle, TVS verification, evidence condition, PTL publication and temporal validity remain separate. The displayed period and scope are observed evidence scope, not a substitute for the full declared claim scope. No profile-subject association is inferred.</p>
          </div>
        </div>
      </div>

      {error ? <WorkspaceRequestFailureNotice error={error} areaLabel="PTL public claim records" onRetry={refresh} /> : null}

      <form onSubmit={submitFilters} className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm md:grid-cols-[minmax(0,1fr)_220px_160px_auto] md:items-end">
        <label className="space-y-1 text-xs font-medium text-slate-700">
          Search canonical claim library
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input value={searchInput} onChange={(event) => setSearchInput(event.target.value)} maxLength={200} placeholder="Claim name or text" className="w-full rounded-xl border border-slate-300 py-2.5 pl-9 pr-3 text-sm outline-none transition focus:border-blue-400 focus:ring-2 focus:ring-blue-100" />
          </div>
        </label>
        <label className="space-y-1 text-xs font-medium text-slate-700">
          Claim type
          <select value={claimType} onChange={(event) => setClaimType(event.target.value)} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100">
            <option value="">All claim types</option>
            {CLAIM_TYPES.map((value) => <option key={value} value={value}>{formatEnumLabel(value)}</option>)}
          </select>
        </label>
        <label className="space-y-1 text-xs font-medium text-slate-700">
          Sort records
          <select value={sort} onChange={(event) => setSort(event.target.value as "NEWEST" | "OLDEST")} className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100">
            <option value="NEWEST">Newest first</option>
            <option value="OLDEST">Oldest first</option>
          </select>
        </label>
        <button type="submit" disabled={loading} className="inline-flex items-center justify-center gap-2 rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50">
          <Filter className="h-3.5 w-3.5" /> Apply filters
        </button>
      </form>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="text-sm font-semibold text-slate-950">Canonical claim directory</div>
          <div className="mt-0.5 text-xs text-slate-500">{loading ? "Retrieving eligible records…" : `${total.toLocaleString()} matching Locked and Public claim versions`}</div>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
          <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">50 records per page</span>
          <span>Source: Claim Operations / UCS</span>
          <span>·</span>
          <span>Verification authority: TVS</span>
        </div>
      </div>

      {loading ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white px-4 py-14 text-center">
          <RefreshCw className="mx-auto h-5 w-5 animate-spin text-slate-400" />
          <p className="mt-3 text-sm font-medium text-slate-700">Loading canonical claim records</p>
          <p className="mt-1 text-xs text-slate-500">Retrieving one workspace-scoped page of up to 50 eligible versions.</p>
        </div>
      ) : records.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white px-4 py-14 text-center">
          <FileCheck2 className="mx-auto h-7 w-7 text-slate-400" />
          <p className="mt-2 text-sm font-semibold text-slate-800">No matching Locked and Public claim versions</p>
          <p className="mt-1 text-xs text-slate-500">Only canonical Claim Operations records already in the Locked lifecycle with Public visibility are listed.</p>
        </div>
      ) : (
        <>
          <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[1080px] border-collapse text-left">
                <thead className="bg-slate-50">
                  <tr className="border-b border-slate-200 text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">
                    <th scope="col" className="w-[32%] px-4 py-3 sm:px-5">Canonical claim</th>
                    <th scope="col" className="w-[17%] px-4 py-3 sm:px-5">TVS verification</th>
                    <th scope="col" className="w-[17%] px-4 py-3 sm:px-5">Evidence basis</th>
                    <th scope="col" className="w-[15%] px-4 py-3 sm:px-5">Observed period</th>
                    <th scope="col" className="w-[12%] px-4 py-3 sm:px-5">Canonical state</th>
                    <th scope="col" className="w-[7%] px-4 py-3 text-right">Details</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {records.map((record) => <ClaimRecordRow key={`${record.claim.claim_id}:${record.claim.version}`} record={record} />)}
                </tbody>
              </table>
            </div>
            <div className="border-t border-slate-200 bg-slate-50/70 px-4 py-2.5 text-[11px] text-slate-500 sm:px-5">Select <span className="font-semibold text-slate-700">View details</span> to inspect the full evidence scope, canonical identifiers, limitations and verification reference for an individual claim version.</div>
          </div>
          {pagination}
        </>
      )}
    </div>
  );
}
