"use client";

import { type FormEvent, type ReactNode, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  FileCheck2,
  Filter,
  Layers3,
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
  type PTLClaimCEISummary,
  type PTLClaimPortfolioSummary,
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
  if (typeof value === "number") return Number.isFinite(value) ? value.toLocaleString() : "Not supplied";
  return String(value);
}

function dateDisplay(value: string | null | undefined, timezone?: string): string {
  return formatPublicDateValue(value, timezone);
}

function dateRange(start: string | null | undefined, end: string | null | undefined, timezone?: string): string {
  if (!start && !end) return "Not supplied";
  return `${dateDisplay(start, timezone)} – ${dateDisplay(end, timezone)}`;
}

function coverageDisplay(value: number | null): string {
  return value === null ? "Not supplied" : `${(value * 100).toFixed(1)}%`;
}

function sectionCount(cei: PTLClaimCEISummary, key: string): string {
  const value = cei.sections?.[key]?.item_count;
  return value === null || value === undefined ? "Not supplied" : display(value);
}

function ceiSummaryStatus(cei: PTLClaimCEISummary): string {
  switch (cei.availability) {
    case "CURRENT_HASH_MATCH": return "Current CEI projection";
    case "NO_CURRENT_HASH_MATCH": return "No current hash match";
    case "CEI_NOT_MATERIALIZED": return "Not materialized";
    case "IDENTITY_MISMATCH": return "Identity mismatch · withheld";
    default: return "Unsupported schema · withheld";
  }
}

function ceiTone(cei: PTLClaimCEISummary): "slate" | "green" | "amber" {
  if (cei.availability === "CURRENT_HASH_MATCH") return "green";
  if (cei.availability === "IDENTITY_MISMATCH" || cei.availability === "UNSUPPORTED_CEI_SCHEMA") return "amber";
  return "slate";
}

function StatusPill({ children, tone = "slate" }: { children: ReactNode; tone?: "slate" | "blue" | "green" | "amber" }) {
  const tones = {
    slate: "border-slate-200 bg-slate-50 text-slate-700",
    blue: "border-blue-200 bg-blue-50 text-blue-800",
    green: "border-emerald-200 bg-emerald-50 text-emerald-800",
    amber: "border-amber-200 bg-amber-50 text-amber-900",
  };
  return <span className={`inline-flex max-w-full items-center rounded-full border px-2.5 py-1 text-[10px] font-semibold leading-4 ${tones[tone]}`}>{children}</span>;
}

function MetricCard({
  label,
  value,
  detail,
  icon,
  tone = "slate",
}: {
  label: string;
  value: number | string;
  detail: string;
  icon: ReactNode;
  tone?: "slate" | "green" | "amber";
}) {
  const iconTone = tone === "green" ? "text-emerald-700 bg-emerald-50" : tone === "amber" ? "text-amber-800 bg-amber-50" : "text-slate-700 bg-slate-100";
  return (
    <section className="flex min-w-0 items-center gap-3 rounded-xl border border-slate-200 bg-white px-3.5 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
      <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${iconTone}`}>{icon}</span>
      <div className="min-w-0">
        <div className="text-[10px] font-semibold uppercase tracking-[0.09em] text-slate-500">{label}</div>
        <div className="mt-0.5 text-2xl font-semibold leading-none tracking-tight text-slate-950 tabular-nums">{typeof value === "number" ? value.toLocaleString() : value}</div>
        <div className="mt-1 truncate text-[10px] text-slate-500" title={detail}>{detail}</div>
      </div>
    </section>
  );
}

function SummaryBlock({ label, children }: { label: string; children: ReactNode }) {
  return (
    <section className="min-w-0 rounded-lg border border-slate-100 bg-slate-50/75 px-3 py-2.5">
      <h3 className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">{label}</h3>
      <div className="mt-1.5 min-w-0">{children}</div>
    </section>
  );
}

function CEISummary({ cei }: { cei: PTLClaimCEISummary }) {
  if (cei.availability !== "CURRENT_HASH_MATCH") {
    return (
      <div className="min-w-0 space-y-1.5">
        <div className="flex flex-wrap items-center gap-2">
          <StatusPill tone={ceiTone(cei)}>{ceiSummaryStatus(cei)}</StatusPill>
          {cei.schema_version ? <span className="text-[10px] text-slate-500">Schema {display(cei.schema_version)}</span> : null}
        </div>
        <p className="line-clamp-2 text-[10px] leading-4 text-slate-500">{cei.notice || "No current source-hash-matched CEI projection is available for this exact claim version."}</p>
      </div>
    );
  }

  const evaluated = cei.evaluated_applicable_requirement_count;
  const applicable = cei.applicable_requirement_count;
  const requirementLine = evaluated === null || applicable === null
    ? "Requirement coverage not supplied"
    : `${display(evaluated)} / ${display(applicable)} applicable requirements assessed`;

  return (
    <div className="min-w-0 space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <StatusPill tone="green">Current CEI projection</StatusPill>
        <span className="text-[10px] text-slate-500">Schema {display(cei.schema_version)}</span>
      </div>
      <div className="break-words text-xs font-semibold leading-4 text-slate-900">{cei.decision_title ?? formatEnumLabel(cei.decision_state)}</div>
      <div className="text-[10px] leading-4 text-slate-600">
        {requirementLine}
        {cei.requirements_with_evidence_gaps !== null ? <span> · {display(cei.requirements_with_evidence_gaps)} evidence gaps</span> : null}
      </div>
      <div className="grid grid-cols-2 gap-x-3 gap-y-1.5 border-t border-slate-200/80 pt-2 sm:grid-cols-4">
        <div className="min-w-0"><span className="block text-[9px] font-semibold uppercase tracking-wide text-slate-500">Assessment</span><span className="block break-words text-[10px] leading-4 text-slate-800">{formatEnumLabel(cei.decision_state)}</span></div>
        <div className="min-w-0"><span className="block text-[9px] font-semibold uppercase tracking-wide text-slate-500">Decision Intelligence</span><span className="block text-[10px] leading-4 text-slate-800">{sectionCount(cei, "key_findings")} key findings</span></div>
        <div className="min-w-0"><span className="block text-[9px] font-semibold uppercase tracking-wide text-slate-500">Evidence Quality</span><span className="block text-[10px] leading-4 text-slate-800">{sectionCount(cei, "weaknesses_limitations")} limitations</span></div>
        <div className="min-w-0"><span className="block text-[9px] font-semibold uppercase tracking-wide text-slate-500">Continuous Assurance</span><span className="block break-words text-[10px] leading-4 text-slate-800">{cei.revalidation_required === null ? formatEnumLabel(cei.revalidation_temporal_state) : cei.revalidation_required ? "Revalidation required" : "Current"}</span></div>
      </div>
    </div>
  );
}

function ClaimRecordCard({ record, workspaceId }: { record: PTLPublicClaimRecord; workspaceId: number }) {
  const workspaceTime = useOptionalWorkspaceTime();
  const displayTimezone = workspaceTime?.timezone || undefined;
  const { claim, claim_lifecycle: lifecycle, observed_scope: scope, evidence_basis: evidence, verification } = record;
  const cei = record.claim_evidence_intelligence;
  const score = verification.score === null
    ? "Not supplied"
    : `${verification.score}${verification.maximum === null ? "" : ` / ${verification.maximum}`}`;
  const claimHref = `/workspace/${workspaceId}/ucs/${claim.claim_id}?version_number=${claim.version}`;
  const claimLabel = claim.name ?? "Untitled canonical claim";

  return (
    <article aria-label={`Claim ${claim.claim_number ?? claim.claim_id}, version ${claim.version}: ${claimLabel}`} className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.035)] transition hover:border-slate-300 hover:shadow-sm">
      <div className="flex flex-col gap-3 border-b border-slate-100 px-3.5 py-3 sm:px-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[9px] font-semibold text-slate-700">{formatEnumLabel(claim.claim_type)}</span>
            <span className="text-[10px] font-medium text-slate-500">Claim #{display(claim.claim_number ?? claim.claim_id)} · Version {claim.version}</span>
          </div>
          <h3 className="mt-1.5 line-clamp-2 break-words text-sm font-semibold leading-5 text-slate-950">{claimLabel}</h3>
          {claim.institutional_question ? <p className="mt-1 line-clamp-1 text-[10px] leading-4 text-slate-500">{claim.institutional_question}</p> : null}
          <div className="mt-1.5 flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-1 text-[10px] text-slate-500">
            <CalendarDays className="h-3 w-3 shrink-0" aria-hidden="true" />
            <span>Observed scope:</span>
            <span className="min-w-0 break-words">{dateRange(scope.period_start, scope.period_end, displayTimezone)}</span>
          </div>
        </div>

        <div className="flex shrink-0 flex-col gap-2 sm:flex-row sm:items-center lg:w-[206px] lg:flex-col lg:items-stretch">
          <div className="flex flex-wrap gap-1.5 lg:justify-start">
            <StatusPill tone="green">{formatEnumLabel(lifecycle.status)}</StatusPill>
            <StatusPill tone="blue">{formatEnumLabel(lifecycle.visibility)}</StatusPill>
          </div>
          <Link href={claimHref} className="inline-flex min-h-9 items-center justify-center gap-1.5 rounded-lg bg-slate-950 px-3 py-2 text-center text-[10px] font-semibold leading-4 text-white transition hover:bg-slate-800 focus:outline-none focus:ring-2 focus:ring-blue-300 focus:ring-offset-2">
            Open claim view <ExternalLink className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          </Link>
          {record.verification_path && verification.available ? (
            <div className="flex justify-start lg:justify-end">
              <PublicVerificationLaunchButton href={record.verification_path} variant="canonical" />
            </div>
          ) : (
            <span role="status" className="text-[10px] leading-4 text-slate-500">Canonical verification route unavailable</span>
          )}
        </div>
      </div>

      <div className="grid min-w-0 gap-2.5 p-3 sm:p-3.5 md:grid-cols-2 xl:grid-cols-[minmax(0,0.86fr)_minmax(0,0.9fr)_minmax(0,2.45fr)]">
        <SummaryBlock label="TVS verification">
          <div className="text-xs font-semibold leading-4 text-slate-900">{verification.state ? formatEnumLabel(verification.state) : "No result available"}</div>
          <div className="mt-1 text-[11px] font-semibold tabular-nums text-slate-800">{score}</div>
          <div className="text-[10px] leading-4 text-slate-500">{formatEnumLabel(verification.band)} band · TVS</div>
        </SummaryBlock>
        <SummaryBlock label="Evidence basis">
          <div className="text-xs font-semibold leading-4 text-slate-900">{display(evidence.evidence_count)} <span className="font-normal text-slate-600">records</span></div>
          <div className="mt-1 text-[10px] leading-4 text-slate-600">{display(evidence.evidence_type_count)} evidence types</div>
          <div className="text-[10px] leading-4 text-slate-500">Coverage: {coverageDisplay(evidence.coverage_ratio)}</div>
        </SummaryBlock>
        <SummaryBlock label="CEI assessment · summary">
          <CEISummary cei={cei} />
        </SummaryBlock>
      </div>
    </article>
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
  pillarNumberValue: number | null;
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
  const [activePillarNumber, setActivePillarNumber] = useState<number | null>(null);
  const [portfolioSummary, setPortfolioSummary] = useState<PTLClaimPortfolioSummary | null>(null);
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
        pillarNumber: options.pillarNumberValue ?? undefined,
        includeSummary: options.pageIndexValue === 0,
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
      setActivePillarNumber(options.pillarNumberValue);
      if (options.pageIndexValue === 0) setPortfolioSummary(result.portfolio_summary ?? null);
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
    void fetchPage({ searchValue: "", claimTypeValue: "", pillarNumberValue: null, sortValue: "NEWEST", pageIndexValue: 0, resetHistory: true });
  }, [fetchPage]);

  const submitFilters = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void fetchPage({
      searchValue: searchInput.trim(),
      claimTypeValue: claimType,
      pillarNumberValue: activePillarNumber,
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

  const runPillarFilter = (nextPillar: number | null) => {
    void fetchPage({
      searchValue: activeSearch,
      claimTypeValue: activeClaimType,
      pillarNumberValue: nextPillar,
      sortValue: activeSort,
      pageIndexValue: 0,
      resetHistory: true,
    });
  };

  const refresh = () => {
    const cursorValue = pageIndex === 0 ? null : pages[pageIndex - 1]?.nextCursor ?? null;
    void fetchPage({
      searchValue: activeSearch,
      claimTypeValue: activeClaimType,
      pillarNumberValue: activePillarNumber,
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
      pillarNumberValue: activePillarNumber,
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

  const summary = portfolioSummary;
  const noCurrentCeiCount = summary
    ? Math.max(0, summary.eligible_claim_version_count - summary.current_cei_projection_count)
    : "—";

  return (
    <div className="space-y-5">
      <header className="flex flex-col gap-3 border-b border-slate-200 pb-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="max-w-4xl">
          <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
            <FileCheck2 className="h-4 w-4" aria-hidden="true" /> Public Trust Layer <span className="text-slate-300">/</span> Canonical claim records
          </div>
          <h1 className="mt-1.5 text-2xl font-semibold tracking-[-0.035em] text-slate-950">Public Claims &amp; Verification Records</h1>
          <p className="mt-1.5 text-sm leading-5 text-slate-600">A browsable register of locked and public institutional claims. Compare canonical claims, TVS verification and Claim Evidence Intelligence (CEI) assessment summaries.</p>
        </div>
        <button type="button" onClick={refresh} disabled={loading} className="inline-flex shrink-0 items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
        </button>
      </header>

      <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="Locked & Public claims" value={summary?.eligible_claim_version_count ?? (loading ? "—" : total)} detail="Workspace-wide eligible claim versions" icon={<Layers3 className="h-5 w-5" />} />
        <MetricCard label="Current snapshots" value={summary?.current_hash_matched_snapshot_count ?? "—"} detail="Latest snapshot matches the canonical claim hash" icon={<Layers3 className="h-5 w-5" />} />
        <MetricCard label="Current CEI" value={summary?.current_cei_projection_count ?? "—"} detail="Exact-version, hash-matched CEI projections" icon={<ShieldCheck className="h-5 w-5" />} tone="green" />
        <MetricCard label="No current CEI" value={noCurrentCeiCount} detail="Versions without a current CEI projection" icon={<ShieldAlert className="h-5 w-5" />} tone="amber" />
      </div>

      <div className="rounded-xl border border-blue-100 bg-blue-50/50 px-3.5 py-2.5 text-[11px] leading-5 text-blue-950">
        <div className="flex items-start gap-2"><ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" /><p><span className="font-semibold">Read-only canonical directory.</span> LOCKED/PUBLIC describes Claim Operations lifecycle and visibility; it does not create a PTL publication or authorize external CEI disclosure. TVS verification and CEI assessment remain separate authorities.</p></div>
      </div>

      {error ? <WorkspaceRequestFailureNotice error={error} areaLabel="PTL public claim records" onRetry={refresh} /> : null}

      <div className="grid items-start gap-4 xl:grid-cols-[218px_minmax(0,1fr)]">
        <aside
          aria-label="Twelve canonical pillars"
          className="z-20 self-start rounded-xl border border-slate-200 bg-white p-3 shadow-[0_4px_18px_rgba(15,23,42,0.06)] xl:sticky xl:top-3 xl:max-h-[calc(100dvh-1.5rem)] xl:overflow-y-auto xl:overscroll-contain"
        >
          <div className="mb-2 flex items-center justify-between gap-2 px-1">
            <h2 className="text-xs font-semibold text-slate-950">Twelve Pillars</h2>
            <span className="text-[9px] text-slate-400">{summary?.represented_pillar_count ?? 12} represented</span>
          </div>
          <button type="button" onClick={() => runPillarFilter(null)} aria-pressed={activePillarNumber === null} className={`mb-1 flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left text-[11px] transition ${activePillarNumber === null ? "bg-slate-950 font-semibold text-white" : "text-slate-600 hover:bg-slate-50"}`}>
            <span>All pillars</span><span className={activePillarNumber === null ? "text-slate-200" : "text-slate-400"}>{summary?.eligible_claim_version_count ?? total}</span>
          </button>
          <div className="space-y-0.5">
            {(summary?.pillars ?? []).map((pillar) => {
              const selected = activePillarNumber === pillar.pillar_number;
              return (
                <button key={pillar.pillar_number} type="button" onClick={() => runPillarFilter(selected ? null : pillar.pillar_number)} aria-pressed={selected} className={`flex w-full items-center justify-between gap-2 rounded-lg border-l-2 px-2.5 py-2 text-left transition ${selected ? "border-blue-600 bg-blue-50 text-slate-950" : "border-transparent text-slate-700 hover:bg-slate-50"}`}>
                  <span className="min-w-0"><span className="mr-2 text-[9px] font-bold text-slate-400">P{String(pillar.pillar_number).padStart(2, "0")}</span><span className="text-[11px] font-medium">{pillar.title}</span>{pillar.role === "CROSS_PILLAR_SYNTHESIS" ? <span className="mt-0.5 block pl-7 text-[9px] text-violet-700">Cross-pillar synthesis · P01–P11</span> : null}</span>
                  <span className="shrink-0 rounded-full bg-slate-100 px-1.5 py-0.5 text-[9px] font-semibold tabular-nums text-slate-600">{pillar.eligible_claim_version_count}</span>
                </button>
              );
            })}
          </div>
          <div className="mt-3 border-t border-slate-100 px-1 pt-2 text-[9px] leading-4 text-slate-500">P12 is the canonical Trust Intelligence synthesis of P01–P11, not an ordinary raw-evidence pillar.</div>
        </aside>

        <main className="min-w-0 space-y-3">
          <form onSubmit={submitFilters} className="grid min-w-0 gap-2 rounded-xl border border-slate-200 bg-white p-3 shadow-[0_1px_2px_rgba(15,23,42,0.03)] lg:grid-cols-[minmax(220px,1.5fr)_minmax(140px,0.9fr)_minmax(145px,0.9fr)_auto] lg:items-end">
            <label className="min-w-0 space-y-1 text-[10px] font-semibold text-slate-600">
              Search claims
              <span className="relative block">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input value={searchInput} onChange={(event) => setSearchInput(event.target.value)} maxLength={200} placeholder="Claim name, ID or text" className="w-full min-w-0 rounded-lg border border-slate-300 py-2.5 pl-9 pr-3 text-xs font-normal text-slate-900 outline-none transition focus:border-blue-400 focus:ring-2 focus:ring-blue-100" />
              </span>
            </label>
            <label className="min-w-0 space-y-1 text-[10px] font-semibold text-slate-600">
              Claim type
              <select value={claimType} onChange={(event) => setClaimType(event.target.value)} className="w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs font-normal text-slate-900 outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100">
                <option value="">All claim types</option>
                {CLAIM_TYPES.map((value) => <option key={value} value={value}>{formatEnumLabel(value)}</option>)}
              </select>
            </label>
            <label className="min-w-0 space-y-1 text-[10px] font-semibold text-slate-600">
              Sort records
              <select value={sort} onChange={(event) => setSort(event.target.value as "NEWEST" | "OLDEST")} className="w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs font-normal text-slate-900 outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100">
                <option value="NEWEST">Newest first</option>
                <option value="OLDEST">Oldest first</option>
              </select>
            </label>
            <button type="submit" disabled={loading} className="inline-flex items-center justify-center gap-2 rounded-lg bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50">
              <Filter className="h-3.5 w-3.5" /> Apply filters
            </button>
          </form>

          <div className="flex flex-wrap items-end justify-between gap-2 px-0.5">
            <div>
              <h2 className="text-sm font-semibold text-slate-950">{activePillarNumber ? `P${String(activePillarNumber).padStart(2, "0")} · ${formatEnumLabel(CLAIM_TYPES[activePillarNumber - 1])}` : "Canonical Claims Register"}</h2>
              <p className="mt-0.5 text-[10px] text-slate-500">{loading ? "Retrieving eligible records…" : `${total.toLocaleString()} matching LOCKED/PUBLIC claim versions`}</p>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-[10px] text-slate-500"><span>{PAGE_SIZE} records per page</span><span>·</span><span>Source: Claim Operations / UCS</span><span>·</span><span>TVS authority</span></div>
          </div>

          {loading ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white px-4 py-14 text-center">
              <RefreshCw className="mx-auto h-5 w-5 animate-spin text-slate-400" />
              <p className="mt-3 text-sm font-medium text-slate-700">Loading canonical claim records</p>
              <p className="mt-1 text-xs text-slate-500">Retrieving one workspace-scoped page of up to 50 eligible versions.</p>
            </div>
          ) : records.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white px-4 py-14 text-center">
              <FileCheck2 className="mx-auto h-7 w-7 text-slate-400" />
              <p className="mt-2 text-sm font-semibold text-slate-800">No matching Locked and Public claim versions</p>
              <p className="mt-1 text-xs text-slate-500">Only canonical Claim Operations records already in the Locked lifecycle with Public visibility are listed.</p>
            </div>
          ) : (
            <>
              <section aria-label="Canonical claims register" className="space-y-2.5">
                {records.map((record) => <ClaimRecordCard key={`${record.claim.claim_id}:${record.claim.version}`} record={record} workspaceId={workspaceId} />)}
              </section>
              <div className="rounded-lg border border-slate-100 bg-slate-50/70 px-3 py-2 text-[10px] leading-4 text-slate-500">CEI is summarized here only. Open the internal claim view for requirement assessments, detailed findings, evidence timeline, relationship dependencies and continuous-assurance detail.</div>
              {pagination}
            </>
          )}
        </main>
      </div>

      <div className="flex flex-wrap items-start justify-between gap-2 border-t border-slate-200 pt-3 text-[10px] leading-5 text-slate-500">
        <p>LOCKED/PUBLIC is the canonical Claim Operations lifecycle and visibility state. It does not imply PTL publication or external CEI access. The displayed period is the observed evidence scope, not the full declared claim scope; no profile-subject association is inferred.</p>
        <span className="shrink-0">TVS and CEI remain independent authorities.</span>
      </div>
    </div>
  );
}
