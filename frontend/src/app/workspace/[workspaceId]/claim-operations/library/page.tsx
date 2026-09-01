"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";

import { api, API_BASE_URL } from "@/lib/api";
import ClaimOperationsPageShell, {
  Badge,
  Metric,
  Panel,
} from "@/components/claim-operations/ClaimOperationsShell";
import {
  CLAIM_PROFILES,
  type UcsClaimType,
} from "../../../../../components/claim-operations/ucsV2Model";

type ClaimRecord = {
  id?: number;
  workspace_id?: number;
  name?: string;
  status?: string;
  visibility?: string;
  version_number?: number;
  claim_hash?: string;
  verification_status?: string;
  claim_type?: string;
  layer?: string;
  pillar_number?: number;
  primary_outputs?: string[];
  performance_required?: boolean;

  state_available?: boolean;
  performance_available?: boolean;
  computed_outputs?: Record<string, unknown>;
  state_error?: string;
};

const TYPE_MAP = new Map(
  CLAIM_PROFILES.map((profile) => [profile.type, profile])
);

/*
 * The audited performance vocabulary is retained as an internal machine-key
 * set. The browser always renders human-readable labels.
 */
const AUDITED_PERFORMANCE_OUTPUTS = [
  "average_execution_price",
  "average_loss",
  "average_win",
  "benchmark_context",
  "bid_ask_quality",
  "cancellation_rate",
  "drawdown",
  "execution_consistency",
  "execution_context",
  "execution_cost",
  "execution_count",
  "execution_latency",
  "execution_price_comparison",
  "execution_price_context",
  "expectancy",
  "exposure_utilization",
  "fill_distribution",
  "fill_quality",
  "fill_rate",
  "gross_exposure",
  "gross_loss",
  "gross_profit",
  "holding_duration",
  "loss_rate",
  "mark_to_market",
  "market_regime",
  "market_timing_context",
  "market_volatility",
  "net_exposure",
  "net_profit",
  "open_position_count",
  "order_count",
  "order_lifecycle_duration",
  "order_to_trade_conversion",
  "partial_fill_rate",
  "payoff_ratio",
  "position_concentration",
  "position_turnover",
  "price_validation",
  "profit_factor",
  "quote_freshness",
  "recovery_factor",
  "rejection_rate",
  "relative_performance",
  "slippage",
  "spread",
  "spread_at_execution",
  "strategy_performance",
  "trade_count",
  "trade_duration",
  "trade_frequency",
  "unfilled_rate",
  "unrealized_pnl",
  "valuation_reference",
  "volatility",
  "win_rate",
  "sharpe",
  "sortino",
] as const;

const AUDITED_PERFORMANCE_SET = new Set<string>(
  AUDITED_PERFORMANCE_OUTPUTS
);

/*
 * Risk has explicit claim-page performance consumers. Only metrics that are
 * actually part of the audited performance vocabulary are shown here.
 * Claim-specific scores such as risk score are owned outside performance.
 */
const CLAIM_PERFORMANCE_OUTPUTS: Record<string, string[]> = {
  TRADING: [...AUDITED_PERFORMANCE_OUTPUTS],
  RISK: [
    "drawdown",
    "exposure_utilization",
    "gross_exposure",
    "net_exposure",
    "open_position_count",
    "position_concentration",
    "position_turnover",
    "unrealized_pnl",
    "volatility",
    "sharpe",
    "sortino",
  ],
  FINANCIAL: [],
  TRUST_INTELLIGENCE: [],
};

const PERFORMANCE_BEARING_CLAIMS = new Set([
  "TRADING",
  "RISK",
  "FINANCIAL",
  "TRUST_INTELLIGENCE",
]);

function humanizeLabel(value: string): string {
  return value
    .replace(/[_-]+/g, " ")
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^./, (character) => character.toUpperCase());
}

function normalizeClaim(row: Record<string, unknown>): ClaimRecord {
  return {
    id: Number(row.id ?? 0) || undefined,
    workspace_id: Number(row.workspace_id ?? 0) || undefined,
    name: String(row.name ?? "Unnamed Claim"),
    status: String(row.lifecycle ?? row.status ?? ""),
    visibility: String(row.visibility ?? ""),
    version_number: Number(row.version_number ?? 1) || 1,
    claim_hash:
      row.claim_hash == null ? undefined : String(row.claim_hash),
    verification_status:
      row.verification_status == null
        ? undefined
        : String(row.verification_status),
    claim_type:
      row.claim_type == null
        ? undefined
        : String(row.claim_type).toUpperCase(),
    layer: row.layer == null ? undefined : humanizeLabel(String(row.layer)),
    pillar_number:
      row.pillar_number == null ? undefined : Number(row.pillar_number),
    primary_outputs: Array.isArray(row.primary_outputs)
      ? row.primary_outputs.map(String)
      : [],
    performance_required:
      row.performance_required == null
        ? undefined
        : Boolean(row.performance_required),
  };
}

function applicablePerformanceOutputs(claim: ClaimRecord): string[] {
  const type = String(claim.claim_type ?? "").toUpperCase();
  const configured = CLAIM_PERFORMANCE_OUTPUTS[type] ?? [];

  return configured.filter((key) => AUDITED_PERFORMANCE_SET.has(key));
}

function outputState(
  claim: ClaimRecord,
  key: string
): "COMPUTED" | "PENDING" {
  const value = claim.computed_outputs?.[key];
  return value !== null && value !== undefined ? "COMPUTED" : "PENDING";
}

async function loadClaimState(
  workspaceId: number,
  claimId: number,
  versionNumber: number
): Promise<Pick<
  ClaimRecord,
  | "state_available"
  | "performance_available"
  | "computed_outputs"
  | "state_error"
>> {
  const token =
    typeof window !== "undefined"
      ? localStorage.getItem("ttl_access_token")
      : null;

  try {
    const params = new URLSearchParams();
    params.set("version_number", String(versionNumber));

    const response = await fetch(
      `${API_BASE_URL}/workspaces/${workspaceId}/claims/${claimId}/ucs?${params.toString()}`,
      {
        cache: "no-store",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
      }
    );

    if (response.status === 404) {
      return {
        state_available: false,
        performance_available: false,
        computed_outputs: {},
      };
    }

    if (!response.ok) {
      return {
        state_available: false,
        performance_available: false,
        computed_outputs: {},
        state_error: `Claim state request failed with status ${response.status}.`,
      };
    }

    const payload = (await response.json()) as Record<string, unknown>;
    const state = (payload.state ?? {}) as Record<string, unknown>;
    const analytics = (state.analytics ?? {}) as Record<string, unknown>;
    const performance = (state.performance ??
      analytics.performance ??
      {}) as Record<string, unknown>;

    const derivedCandidate =
      performance.derived_outputs ??
      performance.derivedOutputs ??
      analytics.derived_outputs ??
      analytics.derivedOutputs ??
      {};

    const computedOutputs =
      derivedCandidate &&
      typeof derivedCandidate === "object" &&
      !Array.isArray(derivedCandidate)
        ? (derivedCandidate as Record<string, unknown>)
        : {};

    const materialized =
      state.materialized === true ||
      state.available === true ||
      state.snapshot_available === true;

    return {
      state_available: materialized,
      performance_available:
        Object.keys(computedOutputs).length > 0 ||
        performance.available === true,
      computed_outputs: computedOutputs,
    };
  } catch (cause) {
    return {
      state_available: false,
      performance_available: false,
      computed_outputs: {},
      state_error:
        cause instanceof Error
          ? cause.message
          : "Unable to load the claim state.",
    };
  }
}

export default function ClaimLibraryPage() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);
  const router = useRouter();

  const [claims, setClaims] = useState<ClaimRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("ALL");
  const [sort, setSort] = useState("NEWEST");

  useEffect(() => {
    let active = true;

    async function load() {
      try {
        setLoading(true);
        setError("");

        const inventory = await api.getUcsV2Claims(workspaceId);

        const normalized = inventory.claims.map((row) =>
          normalizeClaim(row as Record<string, unknown>)
        );

        const enriched = await Promise.all(
          normalized.map(async (claim) => {
            if (!claim.id) return claim;

            const state = await loadClaimState(
              workspaceId,
              claim.id,
              claim.version_number ?? 1
            );

            return {
              ...claim,
              ...state,
            };
          })
        );

        if (!active) return;
        setClaims(enriched);
      } catch (cause) {
        if (!active) return;
        setError(
          cause instanceof Error
            ? cause.message
            : "Unable to load the claim registry."
        );
      } finally {
        if (active) setLoading(false);
      }
    }

    void load();

    return () => {
      active = false;
    };
  }, [workspaceId]);

  const filtered = useMemo(() => {
    const query = search.trim().toLowerCase();

    const rows = claims.filter((claim) => {
      const searchable = [
        claim.name,
        claim.claim_hash,
        claim.status,
        claim.visibility,
        claim.claim_type,
        claim.layer,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();

      const queryMatch = !query || searchable.includes(query);
      const statusMatch =
        status === "ALL" ||
        String(claim.status ?? "").toUpperCase() === status;

      return queryMatch && statusMatch;
    });

    return [...rows].sort((a, b) => Number(b.id ?? 0) - Number(a.id ?? 0));
  }, [claims, search, status]);

  const lifecycle = {
    draft: claims.filter((claim) => claim.status?.toUpperCase() === "DRAFT")
      .length,
    verified: claims.filter(
      (claim) => claim.status?.toUpperCase() === "VERIFIED"
    ).length,
    published: claims.filter(
      (claim) => claim.status?.toUpperCase() === "PUBLISHED"
    ).length,
    locked: claims.filter(
      (claim) => claim.status?.toUpperCase() === "LOCKED"
    ).length,
  };

  return (
    <ClaimOperationsPageShell
      workspaceId={workspaceId}
      current="library"
      eyebrow="Institutional Claim Governance"
      title="Claim Library"
      description="The workspace registry for lifecycle-governed claims. Each record exposes canonical identity and the claim-specific analytical state available for inspection."
    >
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <Metric
          label="Total Claims"
          value={String(claims.length)}
          detail="Workspace claim inventory"
        />
        <Metric
          label="Draft / Verified"
          value={`${lifecycle.draft} / ${lifecycle.verified}`}
          detail="Lifecycle inventory"
        />
        <Metric
          label="Published / Locked"
          value={`${lifecycle.published} / ${lifecycle.locked}`}
          detail="Governed lifecycle"
        />
        <Metric
          label="Claim Route"
          value="Canonical"
          detail="Claim detail is served by the canonical route"
        />
      </div>

      <div className="mt-4 rounded-2xl border border-blue-100 bg-blue-50 p-4 text-sm text-blue-900">
        <div className="font-semibold">Claim inspection</div>
        <div className="mt-1 leading-6">
          Canonical claim identity comes from the claim registry. Analytical
          values are displayed only when supplied by the canonical downstream
          state; the browser performs no business calculations.
        </div>
      </div>

      <div className="mt-6">
        <Panel
          title="Registry Controls"
          description="Search, sort and lifecycle filters operate on the canonical claim inventory."
        >
          <div className="grid gap-4 lg:grid-cols-[1.5fr_1fr_1fr]">
            <input
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search name, claim ID, hash, status, type..."
              className="rounded-2xl border border-slate-300 px-4 py-3 text-sm"
            />
            <select
              value={sort}
              onChange={(event) => setSort(event.target.value)}
              className="rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm"
            >
              <option value="NEWEST">Newest</option>
              <option value="NET_PNL">Best Net Profit</option>
              <option value="WIN_RATE">Best Win Rate</option>
            </select>
            <select
              value={status}
              onChange={(event) => setStatus(event.target.value)}
              className="rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm"
            >
              <option value="ALL">All statuses</option>
              <option value="DRAFT">Draft</option>
              <option value="VERIFIED">Verified</option>
              <option value="PUBLISHED">Published</option>
              <option value="LOCKED">Locked</option>
            </select>
          </div>

          <div className="mt-4 flex flex-wrap gap-2">
            {["ALL", "DRAFT", "VERIFIED", "PUBLISHED", "LOCKED"].map(
              (value) => (
                <button
                  key={value}
                  type="button"
                  onClick={() => setStatus(value)}
                  className={
                    status === value
                      ? "rounded-full bg-slate-950 px-4 py-2 text-xs font-semibold text-white"
                      : "rounded-full border border-slate-200 bg-white px-4 py-2 text-xs font-semibold text-slate-600"
                  }
                >
                  {value === "ALL" ? "All" : humanizeLabel(value)}
                </button>
              )
            )}
          </div>
        </Panel>
      </div>

      <div className="mt-6">
        <Panel
          title="Workspace Claim Registry"
          description="Select a claim to open its canonical detail page."
        >
          {loading ? (
            <div className="space-y-3">
              {Array.from({ length: 5 }).map((_, index) => (
                <div
                  key={index}
                  className="h-24 animate-pulse rounded-2xl bg-slate-100"
                />
              ))}
            </div>
          ) : error ? (
            <div className="rounded-2xl border border-rose-200 bg-rose-50 p-5 text-sm text-rose-800">
              {error}
            </div>
          ) : filtered.length === 0 ? (
            <div className="rounded-2xl border border-slate-200 bg-slate-50 p-8 text-center text-sm text-slate-500">
              No claims match the current registry filters.
            </div>
          ) : (
            <div className="space-y-4">
              {filtered.map((claim) => {
                const claimId = claim.id;
                const claimType = claim.claim_type as
                  | UcsClaimType
                  | undefined;
                const profile = claimType
                  ? TYPE_MAP.get(claimType)
                  : undefined;
                const applicable = applicablePerformanceOutputs(claim);
                const performanceBearing =
                  claim.performance_required ??
                  PERFORMANCE_BEARING_CLAIMS.has(
                    String(claimType ?? "").toUpperCase()
                  );
                const computedCount = applicable.filter(
                  (key) => outputState(claim, key) === "COMPUTED"
                ).length;
                const pendingCount = Math.max(
                  applicable.length - computedCount,
                  0
                );
                const claimPath = claimId
                  ? `/workspace/${workspaceId}/ucs/${claimId}?version_number=${claim.version_number ?? 1}`
                  : undefined;

                return (
                  <div
                    key={claimId ?? `claim-${claim.name}`}
                    role={claimPath ? "link" : undefined}
                    tabIndex={claimPath ? 0 : undefined}
                    onClick={() => {
                      if (claimPath) router.push(claimPath);
                    }}
                    onKeyDown={(event) => {
                      if (
                        claimPath &&
                        (event.key === "Enter" || event.key === " ")
                      ) {
                        event.preventDefault();
                        router.push(claimPath);
                      }
                    }}
                    className={`rounded-2xl border border-slate-200 p-5 ${
                      claimPath
                        ? "cursor-pointer transition hover:border-slate-400 hover:shadow-md focus:outline-none focus:ring-2 focus:ring-slate-400"
                        : ""
                    }`}
                  >
                    <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
                      <div>
                        <div className="text-xs font-semibold uppercase tracking-[0.18em] text-slate-400">
                          Workspace Claim Record
                        </div>
                        <h3 className="mt-1 text-xl font-semibold text-slate-950">
                          {claim.name}
                        </h3>
                        <div className="mt-3 flex flex-wrap gap-2">
                          <Badge value={claim.status || "Unknown"} />
                          <Badge
                            value={claim.visibility || "Visibility unavailable"}
                            tone="info"
                          />
                          {claimType ? (
                            <Badge
                              value={`Pillar ${
                                claim.pillar_number ?? profile?.pillarNumber ?? "—"
                              } · ${profile?.label ?? humanizeLabel(String(claimType))}`}
                              tone="success"
                            />
                          ) : (
                            <Badge
                              value="Claim type unavailable"
                              tone="warning"
                            />
                          )}
                          {performanceBearing ? (
                            <Badge
                              value={
                                applicable.length
                                  ? `Performance ${computedCount}/${applicable.length}`
                                  : "Performance pending"
                              }
                              tone={
                                applicable.length && computedCount === applicable.length
                                  ? "success"
                                  : "warning"
                              }
                            />
                          ) : null}
                          <Badge
                            value={`Version ${claim.version_number ?? 1}`}
                          />
                        </div>
                      </div>

                      {claimPath ? (
                        <Link
                          href={claimPath}
                          onClick={(event) => event.stopPropagation()}
                          className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white"
                        >
                          Open Claim
                        </Link>
                      ) : null}
                    </div>

                    <div className="mt-5 grid gap-3 md:grid-cols-5">
                      <Mini label="Claim ID" value={String(claimId ?? "—")} />
                      <Mini label="Lifecycle" value={claim.status || "—"} />
                      <Mini label="Visibility" value={claim.visibility || "—"} />
                      <Mini label="Layer" value={claim.layer || "—"} />
                      <Mini
                        label="Hash"
                        value={
                          claim.claim_hash
                            ? `${claim.claim_hash.slice(0, 18)}…`
                            : "—"
                        }
                      />
                    </div>

                    {claimType ? (
                      <div className="mt-4 rounded-2xl border border-blue-100 bg-blue-50/50 p-4">
                        <div className="grid gap-3 md:grid-cols-4">
                          <Mini
                            label="Claim Type"
                            value={humanizeLabel(String(claimType))}
                          />
                          <Mini label="Layer" value={claim.layer || "—"} />
                          <Mini
                            label="Performance Computed"
                            value={
                              performanceBearing
                                ? claim.performance_available
                                  ? `${computedCount} / ${applicable.length}`
                                  : "Awaiting state"
                                : "Not required"
                            }
                          />
                          <Mini
                            label="Performance Pending"
                            value={
                              performanceBearing
                                ? claim.performance_available
                                  ? String(pendingCount)
                                  : applicable.length
                                    ? String(applicable.length)
                                    : "Pending"
                                : "Not required"
                            }
                          />
                        </div>

                        {performanceBearing ? (
                          <div className="mt-4">
                            <div className="text-sm font-semibold text-slate-800">
                              Applicable performance outputs
                            </div>
                            <div className="mt-2 flex flex-wrap gap-2">
                              {applicable.length ? (
                                applicable.map((key) => {
                                  const computed =
                                    outputState(claim, key) === "COMPUTED";
                                  return (
                                    <span
                                      key={key}
                                      className={
                                        computed
                                          ? "rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-800"
                                          : "rounded-full border border-slate-200 bg-white px-3 py-1 text-xs text-slate-500"
                                      }
                                      title={
                                        computed
                                          ? "Computed in canonical performance state"
                                          : "Awaiting canonical performance state"
                                      }
                                    >
                                      {humanizeLabel(key)}
                                    </span>
                                  );
                                })
                              ) : (
                                <span className="rounded-full border border-slate-200 bg-white px-3 py-1 text-xs text-slate-500">
                                  Performance outputs are not defined in the audited set for this claim type.
                                </span>
                              )}
                            </div>
                          </div>
                        ) : null}
                      </div>
                    ) : null}

                    {claim.state_error ? (
                      <div className="mt-4 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">
                        Downstream claim state could not be loaded: {claim.state_error}
                      </div>
                    ) : null}

                    {profile ? (
                      <div className="mt-4 rounded-2xl bg-slate-50 p-4">
                        <div className="text-sm font-semibold text-slate-800">
                          Institutional question
                        </div>
                        <div className="mt-1 text-sm leading-6 text-slate-600">
                          {profile.institutionalQuestion}
                        </div>
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          )}
        </Panel>
      </div>
    </ClaimOperationsPageShell>
  );
}

function Mini({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="rounded-xl border border-slate-100 bg-slate-50 p-3">
      <div className="text-xs uppercase tracking-wide text-slate-400">
        {label}
      </div>
      <div className="mt-1 truncate text-sm font-semibold text-slate-700">
        {value}
      </div>
    </div>
  );
}
