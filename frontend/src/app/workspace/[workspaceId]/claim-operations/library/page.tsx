"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";

import {
  api,
  type UCSClaimLibraryResponse,
} from "@/lib/api";
import {
  resolveClaimOperationsReadFailure,
  type ClaimOperationsReadFailure,
} from "@/components/claim-operations/claimOperationsPageState";
import ClaimOperationsPageShell, {
  Badge,
  Metric,
  Panel,
} from "@/components/claim-operations/ClaimOperationsShell";
import {
  CLAIM_PROFILES,
  type UcsClaimType,
} from "../../../../../components/claim-operations/ucsV2Model";

type CapabilityRecord = {
  tps: string[];
  das: string[];
};

type ClaimRecord = {
  id: number;
  workspace_id: number;
  claim_number?: number | null;
  name: string;
  status: string;
  visibility: string;
  version_number: number;
  claim_hash?: string | null;
  claim_type?: string | null;
  layer?: string | null;
  pillar_number?: number | null;
  snapshot_id?: string | null;
  state_available?: boolean | null;
  tvs_certificate_id?: string | null;
  analytical_capabilities: CapabilityRecord;
};

const TYPE_MAP = new Map(
  CLAIM_PROFILES.map((profile) => [profile.type, profile]),
);

const PAGE_SIZES = [25, 50, 100] as const;
const CLAIM_TYPES = CLAIM_PROFILES.map((profile) => profile.type);

function humanizeLabel(value: string): string {
  return value
    .replace(/[_-]+/g, " ")
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^./, (character) => character.toUpperCase());
}

function formatNumber(value: unknown, maximumFractionDigits = 0): string {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return "0";
  return new Intl.NumberFormat(undefined, { maximumFractionDigits }).format(numeric);
}

function normalizeClaim(row: Record<string, unknown>): ClaimRecord {
  const rawCapabilities = row.analytical_capabilities;
  const capabilities = rawCapabilities && typeof rawCapabilities === "object"
    ? rawCapabilities as Record<string, unknown>
    : {};

  return {
    id: Number(row.id ?? 0) || 0,
    workspace_id: Number(row.workspace_id ?? 0) || 0,
    claim_number: row.claim_number == null ? null : Number(row.claim_number),
    name: String(row.name ?? "Unnamed Claim"),
    status: String(row.lifecycle ?? row.status ?? "UNKNOWN").toUpperCase(),
    visibility: String(row.visibility ?? "UNKNOWN").toUpperCase(),
    version_number: Number(row.version_number ?? 1) || 1,
    claim_hash: row.claim_hash == null ? null : String(row.claim_hash),
    claim_type: row.claim_type == null ? null : String(row.claim_type).toUpperCase(),
    layer: row.layer == null ? null : humanizeLabel(String(row.layer)),
    pillar_number: row.pillar_number == null ? null : Number(row.pillar_number),
    snapshot_id: row.snapshot_id == null ? null : String(row.snapshot_id),
    state_available: typeof row.state_available === "boolean" ? row.state_available : null,
    tvs_certificate_id:
      row.tvs_certificate_id == null ? null : String(row.tvs_certificate_id),
    analytical_capabilities: {
      tps: Array.isArray(capabilities.tps)
        ? capabilities.tps.map(String)
        : [],
      das: Array.isArray(capabilities.das)
        ? capabilities.das.map(String)
        : [],
    },
  };
}

async function fetchClaimLibrary(
  workspaceId: number,
  filters: {
    search: string;
    lifecycle: string;
    claimType: string;
    visibility: string;
    pillar: string;
    materialization: string;
    sort: "NEWEST" | "OLDEST";
    pageSize: number;
    cursor: string | null;
  },
): Promise<UCSClaimLibraryResponse> {
  return api.getUcsV2ClaimLibrary(workspaceId, filters);
}

function CapabilityList({
  title,
  metrics,
  tone,
  emptyText,
}: {
  title: string;
  metrics: string[];
  tone: "info" | "success";
  emptyText: string;
}) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4">
      <div className="flex items-center justify-between gap-3">
        <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500">
          {title}
        </div>
        <Badge value={`${metrics.length} applicable`} tone={tone} />
      </div>

      {metrics.length ? (
        <div className="mt-3 max-h-40 overflow-y-auto pr-1">
          <div className="flex flex-wrap gap-2">
          {metrics.map((metric) => (
            <span
              key={metric}
              className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-700"
            >
              {metric}
            </span>
          ))}
          </div>
        </div>
      ) : (
        <div className="mt-3 text-xs leading-5 text-slate-500">
          {emptyText}
        </div>
      )}
    </section>
  );
}

export default function ClaimLibraryPage() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);

  const [claims, setClaims] = useState<ClaimRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [readFailure, setReadFailure] = useState<ClaimOperationsReadFailure | null>(null);
  const [searchDraft, setSearchDraft] = useState("");
  const [search, setSearch] = useState("");
  const [lifecycle, setLifecycle] = useState("ALL");
  const [claimType, setClaimType] = useState("ALL");
  const [visibility, setVisibility] = useState("ALL");
  const [pillar, setPillar] = useState("ALL");
  const [materialization, setMaterialization] = useState("ALL");
  const [sort, setSort] = useState<"NEWEST" | "OLDEST">("NEWEST");
  const [pageSize, setPageSize] = useState(50);
  const [cursor, setCursor] = useState<string | null>(null);
  const [cursorHistory, setCursorHistory] = useState<string[]>([]);
  const [hasNext, setHasNext] = useState(false);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [filteredTotal, setFilteredTotal] = useState(0);
  const [workspaceTotal, setWorkspaceTotal] = useState(0);
  const [lifecycleCounts, setLifecycleCounts] = useState({
    DRAFT: 0,
    VERIFIED: 0,
    PUBLISHED: 0,
    LOCKED: 0,
  });

  const resetPagination = useCallback(() => {
    setCursor(null);
    setCursorHistory([]);
  }, []);

  const load = useCallback(async () => {
    if (!Number.isInteger(workspaceId) || workspaceId < 1) {
      setLoading(false);
      setError("Invalid workspace identifier.");
      return;
    }

    try {
      setLoading(true);
      setError("");

      const payload = await fetchClaimLibrary(workspaceId, {
        search,
        lifecycle,
        claimType,
        visibility,
        pillar,
        materialization,
        sort,
        pageSize,
        cursor,
      });

      // Keep an existing service/access banner visible until the read succeeds.
      setReadFailure(null);
      setClaims(
        payload.claims.map((row) => normalizeClaim(row as Record<string, unknown>)),
      );
      setWorkspaceTotal(Number(payload.total ?? 0));
      setFilteredTotal(Number(payload.filtered_total ?? 0));
      setHasNext(Boolean(payload.has_next));
      setNextCursor(payload.next_cursor ?? null);

      const metadata = payload.metadata ?? {};
      const rawCounts = metadata.lifecycle_counts;
      if (rawCounts && typeof rawCounts === "object") {
        const counts = rawCounts as Record<string, unknown>;
        setLifecycleCounts({
          DRAFT: Number(counts.DRAFT ?? 0),
          VERIFIED: Number(counts.VERIFIED ?? 0),
          PUBLISHED: Number(counts.PUBLISHED ?? 0),
          LOCKED: Number(counts.LOCKED ?? 0),
        });
      }
    } catch (cause) {
      setClaims([]);
      setHasNext(false);
      setNextCursor(null);

      const pageFailure = resolveClaimOperationsReadFailure(cause, "Claim Library");
      if (pageFailure) {
        setReadFailure(pageFailure);
        setError("");
      } else {
        setReadFailure(null);
        setError(
          cause instanceof Error ? cause.message : "Unable to load the claim library.",
        );
      }
    } finally {
      setLoading(false);
    }
  }, [
    workspaceId,
    search,
    lifecycle,
    claimType,
    visibility,
    pillar,
    materialization,
    sort,
    pageSize,
    cursor,
  ]);

  useEffect(() => {
    void load();
  }, [load]);

  const applyFilters = useCallback(() => {
    setSearch(searchDraft.trim());
    resetPagination();
  }, [resetPagination, searchDraft]);

  const clearFilters = useCallback(() => {
    setSearchDraft("");
    setSearch("");
    setLifecycle("ALL");
    setClaimType("ALL");
    setVisibility("ALL");
    setPillar("ALL");
    setMaterialization("ALL");
    setSort("NEWEST");
    resetPagination();
  }, [resetPagination]);

  const goNext = useCallback(() => {
    if (!hasNext || !nextCursor) return;
    setCursorHistory((history) => [...history, cursor ?? ""]);
    setCursor(nextCursor);
  }, [cursor, hasNext, nextCursor]);

  const goPrevious = useCallback(() => {
    if (!cursorHistory.length) return;
    const history = [...cursorHistory];
    const previous = history.pop() ?? "";
    setCursorHistory(history);
    setCursor(previous || null);
  }, [cursorHistory]);

  const pageState = readFailure
    ? readFailure.state === "service_unavailable"
      ? { state: "service_unavailable" as const }
      : { state: "authorization_restricted" as const }
    : null;
  const retryPageState = useCallback(() => {
    // This refreshes the read-only claim registry; it never replays a mutation.
    void load();
  }, [load]);

  const lifecycleFilterCounts = useMemo(() => [
    ["ALL", workspaceTotal],
    ["DRAFT", lifecycleCounts.DRAFT],
    ["VERIFIED", lifecycleCounts.VERIFIED],
    ["PUBLISHED", lifecycleCounts.PUBLISHED],
    ["LOCKED", lifecycleCounts.LOCKED],
  ] as const, [workspaceTotal, lifecycleCounts]);

  return (
    <ClaimOperationsPageShell
      workspaceId={workspaceId}
      current="library"
      pageState={pageState}
      pageStateContext={readFailure?.context}
      onPageStateRetry={readFailure?.state === "service_unavailable" ? retryPageState : undefined}
      eyebrow="Institutional Claim Governance"
      title="Claim Library"
      description="Institutional claim registry with bounded server-side pagination. Each record shows its governed TPS/DAS analytical capabilities without exposing metric values; locked claims surface their TVS verification certificate when issued."
    >
      {readFailure ? null : (
        <>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <Metric label="Workspace Claims" value={formatNumber(workspaceTotal)} detail="All canonical UCS claim records" />
        <Metric label="Draft" value={formatNumber(lifecycleCounts.DRAFT)} detail="Current workspace lifecycle aggregate" />
        <Metric label="Verified" value={formatNumber(lifecycleCounts.VERIFIED)} detail="Current workspace lifecycle aggregate" />
        <Metric label="Published" value={formatNumber(lifecycleCounts.PUBLISHED)} detail="Current workspace lifecycle aggregate" />
      </div>

      <div className="mt-4 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <Metric label="Locked" value={formatNumber(lifecycleCounts.LOCKED)} detail="Current workspace lifecycle aggregate" />
        <Metric label="Filtered Claims" value={formatNumber(filteredTotal)} detail="Matches current server-side filters" />
        <Metric label="Current Page" value={String(claims.length)} detail={`Bounded page size ${pageSize}`} />
        <Metric label="Sort" value={sort === "NEWEST" ? "Newest" : "Oldest"} detail="Keyset-paginated ordering" />
      </div>

      <div className="mt-4 rounded-2xl border border-blue-100 bg-blue-50 p-4 text-sm text-blue-900">
        <div className="font-semibold">Analytical capability contract</div>
        <div className="mt-1 leading-6">
          Each claim card shows only the TPS and DAS metrics that its canonical claim type can produce. Metric values are intentionally excluded from the Library; values remain in Internal Claim View and its canonical materialized snapshot.
        </div>
      </div>

      <div className="mt-6">
        <Panel
          title="Registry Controls"
          description="Use server-side filters to narrow large claim inventories before the records reach the browser. Filter changes reset the page cursor."
        >
          <div className="grid gap-3 xl:grid-cols-[2fr_1fr_1fr_1fr]">
            <div className="flex gap-2">
              <input
                value={searchDraft}
                onChange={(event) => setSearchDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") applyFilters();
                }}
                placeholder="Search claim name, ID, hash, type..."
                className="min-w-0 flex-1 rounded-2xl border border-slate-300 px-4 py-3 text-sm"
              />
              <button type="button" onClick={applyFilters} className="rounded-2xl bg-slate-950 px-4 py-3 text-sm font-semibold text-white hover:bg-slate-800">
                Search
              </button>
            </div>

            <select value={claimType} onChange={(event) => { setClaimType(event.target.value); resetPagination(); }} className="rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm">
              <option value="ALL">All claim types</option>
              {CLAIM_TYPES.map((type) => <option key={type} value={type}>{humanizeLabel(type)}</option>)}
            </select>

            <select value={lifecycle} onChange={(event) => { setLifecycle(event.target.value); resetPagination(); }} className="rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm">
              <option value="ALL">All lifecycle states</option>
              <option value="DRAFT">Draft</option>
              <option value="VERIFIED">Verified</option>
              <option value="PUBLISHED">Published</option>
              <option value="LOCKED">Locked</option>
            </select>

            <select value={visibility} onChange={(event) => { setVisibility(event.target.value); resetPagination(); }} className="rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm">
              <option value="ALL">All visibility</option>
              <option value="PRIVATE">Private</option>
              <option value="UNLISTED">Unlisted</option>
              <option value="PUBLIC">Public</option>
            </select>
          </div>

          <div className="mt-3 grid gap-3 md:grid-cols-2 xl:grid-cols-5">
            <select value={pillar} onChange={(event) => { setPillar(event.target.value); resetPagination(); }} className="rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm">
              <option value="ALL">All pillars</option>
              {Array.from({ length: 12 }, (_, index) => String(index + 1)).map((value) => <option key={value} value={value}>Pillar {value}</option>)}
            </select>

            <select value={materialization} onChange={(event) => { setMaterialization(event.target.value); resetPagination(); }} className="rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm">
              <option value="ALL">All analytical state</option>
              <option value="MATERIALIZED">Materialized</option>
              <option value="UNMATERIALIZED">Not materialized</option>
            </select>

            <select value={sort} onChange={(event) => { setSort(event.target.value as "NEWEST" | "OLDEST"); resetPagination(); }} className="rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm">
              <option value="NEWEST">Newest first</option>
              <option value="OLDEST">Oldest first</option>
            </select>

            <select value={String(pageSize)} onChange={(event) => { setPageSize(Number(event.target.value)); resetPagination(); }} className="rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm">
              {PAGE_SIZES.map((size) => <option key={size} value={size}>{size} per page</option>)}
            </select>

            <button type="button" onClick={clearFilters} className="rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm font-semibold text-slate-700 hover:bg-slate-50">
              Clear filters
            </button>
          </div>

          <div className="mt-4 flex flex-wrap gap-2">
            {lifecycleFilterCounts.map(([value, count]) => (
              <button key={value} type="button" onClick={() => { setLifecycle(value); resetPagination(); }} className={lifecycle === value ? "rounded-full bg-slate-950 px-4 py-2 text-xs font-semibold text-white" : "rounded-full border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-600"}>
                {value === "ALL" ? "All" : humanizeLabel(value)} <span className="ml-1 opacity-70">{formatNumber(count)}</span>
              </button>
            ))}
          </div>
        </Panel>
      </div>

      <div className="mt-6">
        <Panel title="Workspace Claim Registry" description="Only the current page is loaded. Open a claim to enter the complete canonical Internal Claim View.">
          {loading ? (
            <div className="space-y-3">
              {Array.from({ length: Math.min(pageSize, 6) }).map((_, index) => <div key={index} className="h-40 animate-pulse rounded-2xl bg-slate-100" />)}
            </div>
          ) : error ? (
            <div className="rounded-2xl border border-rose-200 bg-rose-50 p-5 text-sm text-rose-800">{error}</div>
          ) : claims.length === 0 ? (
            <div className="rounded-2xl border border-slate-200 bg-slate-50 p-8 text-center text-sm text-slate-500">No claims match the current registry filters.</div>
          ) : (
            <>
              <div className="mb-4 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-500">
                <div>Showing {claims.length} records from {formatNumber(filteredTotal)} filtered matches.</div>
                <div>Workspace lifecycle: {formatNumber(lifecycleCounts.DRAFT)} draft · {formatNumber(lifecycleCounts.VERIFIED)} verified · {formatNumber(lifecycleCounts.PUBLISHED)} published · {formatNumber(lifecycleCounts.LOCKED)} locked</div>
              </div>

              <div className="space-y-4">
                {claims.map((claim) => {
                  const claimType = claim.claim_type as UcsClaimType | null;
                  const profile = claimType ? TYPE_MAP.get(claimType) : undefined;
                  const claimPath = `/workspace/${workspaceId}/ucs/${claim.id}?version_number=${claim.version_number}`;

                  return (
                    <div key={`${claim.id}:${claim.version_number}`} className={`rounded-3xl border p-6 shadow-sm transition duration-200 hover:-translate-y-0.5 hover:shadow-lg ${claim.status === "LOCKED" ? "border-emerald-200 bg-white" : "border-slate-200 bg-white"}`}>
                      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
                        <div className="min-w-0">
                          <div className="text-xs font-semibold uppercase tracking-[0.18em] text-slate-400">Workspace Claim Record</div>
                          <h3 className="mt-1 truncate text-xl font-semibold text-slate-950">{claim.name}</h3>
                          <div className="mt-3 flex flex-wrap gap-2">
                            <Badge value={claim.status || "UNKNOWN"} />
                            <Badge value={claim.visibility || "UNKNOWN"} tone="info" />
                            {claimType ? <Badge value={`Pillar ${claim.pillar_number ?? profile?.pillarNumber ?? "—"} · ${profile?.label ?? humanizeLabel(claimType)}`} tone="success" /> : <Badge value="Claim type unavailable" tone="warning" />}
                            <Badge value={claim.state_available === true ? "Snapshot materialized" : claim.state_available === false ? "Not materialized" : "Snapshot state not requested"} tone={claim.state_available === true ? "success" : "neutral"} />
                            <Badge value={`Version ${claim.version_number}`} />
                          </div>
                        </div>

                        <Link href={claimPath} className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white">Open Claim</Link>
                      </div>

                      <div className="mt-5 grid gap-3 md:grid-cols-5">
                        <Mini label="Claim ID" value={String(claim.id)} />
                        <Mini label="Lifecycle" value={claim.status || "—"} />
                        <Mini label="Visibility" value={claim.visibility || "—"} />
                        <Mini label="Layer" value={claim.layer || "—"} />
                        <Mini label="Hash" value={claim.claim_hash ? `${claim.claim_hash.slice(0, 18)}…` : "—"} />
                      </div>

                      <div className="mt-4 grid gap-4 xl:grid-cols-2">
                        <CapabilityList title="TPS · Metrics this claim can produce" metrics={claim.analytical_capabilities.tps} tone="info" emptyText="This claim type has no direct TPS metric family in the current ownership model." />
                        <CapabilityList title="DAS · Metrics this claim can produce" metrics={claim.analytical_capabilities.das} tone="success" emptyText={claimType === "TRUST_INTELLIGENCE" ? "Trust Intelligence is cross-pillar and is not a direct TPS/DAS metric owner." : "No direct DAS capability has been registered for this claim type."} />
                      </div>

                      <div className="mt-4">
                        {claim.status === "LOCKED" ? (
                          <section className="relative overflow-hidden rounded-3xl border border-emerald-200 bg-gradient-to-br from-emerald-50 via-white to-slate-50 p-5 shadow-sm">
                            <div className="absolute right-0 top-0 h-24 w-24 rounded-full bg-emerald-200/30 blur-2xl" />
                            <div className="relative flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
                              <div className="flex items-start gap-4">
                                <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl border border-emerald-200 bg-white text-emerald-700 shadow-sm">
                                  <span className="text-xl">✓</span>
                                </div>
                                <div>
                                  <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-emerald-700">
                                    TVS · Verification Certificate
                                  </div>
                                  <div className="mt-1 text-base font-semibold text-slate-950">
                                    Locked claim
                                  </div>
                                  <div className="mt-1 text-xs leading-5 text-slate-600">
                                    The certificate is a verification artifact owned by TVS. It is not a performance metric or trust score.
                                  </div>
                                </div>
                              </div>
                              <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                                {claim.tvs_certificate_id ? (
                                  <div className="rounded-xl border border-emerald-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 shadow-sm">
                                    Certificate {claim.tvs_certificate_id}
                                  </div>
                                ) : null}
                                {claim.tvs_certificate_id ? (
                                  <Link
                                    href={`/verify/claim/${encodeURIComponent(claim.tvs_certificate_id)}`}
                                    className="rounded-xl bg-emerald-700 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-emerald-800"
                                  >
                                    View Public Verification
                                  </Link>
                                ) : null}
                              </div>
                            </div>
                          </section>
                        ) : null}
                      </div>

                      <div className="mt-4 rounded-2xl bg-slate-50 p-4">
                        <div className="grid gap-3 md:grid-cols-3">
                          <Mini label="Analytical values" value="Not displayed in Library" />
                          <Mini label="TPS / DAS engines" value="Not invoked" />
                          <Mini label="Internal View" value="Open for current values" />
                        </div>
                      </div>

                      {profile ? (
                        <div className="mt-4 rounded-2xl bg-slate-50 p-4">
                          <div className="text-sm font-semibold text-slate-800">Institutional question</div>
                          <div className="mt-1 text-sm leading-6 text-slate-600">{profile.institutionalQuestion}</div>
                        </div>
                      ) : null}
                    </div>
                  );
                })}
              </div>

              <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-4">
                <button type="button" onClick={goPrevious} disabled={!cursorHistory.length || loading} className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 disabled:cursor-not-allowed disabled:opacity-50">Previous</button>
                <div className="text-xs font-medium text-slate-500">Server-side page · {claims.length} loaded</div>
                <button type="button" onClick={goNext} disabled={!hasNext || loading} className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50">Next</button>
              </div>
            </>
          )}
        </Panel>
      </div>
        </>
      )}
    </ClaimOperationsPageShell>
  );
}

function Mini({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-slate-100 bg-white p-3">
      <div className="text-xs uppercase tracking-wide text-slate-400">{label}</div>
      <div className="mt-1 truncate text-sm font-semibold text-slate-700">{value}</div>
    </div>
  );
}
