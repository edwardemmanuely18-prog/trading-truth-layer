"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import Navbar from "../../../../components/Navbar";
import { useWorkspaceTime } from "../../../../components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime, formatWorkspaceDateOnly } from "../../../../lib/workspace-time";
import {
  apiFetch,
} from "../../../../lib/api";
import { useAuth } from "../../../../components/AuthProvider";

type PublicClaimRow = {
  claim_schema_id: number;
  claim_hash?: string | null;
  public_view_path?: string | null;
  verify_path?: string | null;
  name?: string | null;
  verification_status?: string | null;
  integrity_status?: string | null;
  trade_count?: number | null;
  net_pnl?: number | null;
  profit_factor?: number | null;
  win_rate?: number | null;
  trust_score?: number | null;
  verification?: {
      score?: number;
      band?: string;
      tier?: string;
      status?: string;
  };
  network_score?: number | null;
  network_weighted_pnl?: number | null;
  disputes_count?: number | null;
  active_disputes_count?: number | null;
  has_active_dispute?: boolean;
  issuer?: {
    id?: number | null;
    name?: string | null;
    type?: string | null;
    network?: string | null;
  } | null;
  lifecycle?: {
    status?: string | null;
    verified_at?: string | null;
    published_at?: string | null;
    locked_at?: string | null;
  } | null;
  scope?: {
    period_start?: string | null;
    period_end?: string | null;
    visibility?: string | null;
    included_members?: number[];
    included_symbols?: string[];
  } | null;
  lineage?: {
    parent_claim_id?: number | null;
    root_claim_id?: number | null;
    version_number?: number | null;
  } | null;
};

function normalizeText(value?: string | null) {
  return String(value || "").trim().toLowerCase();
}

function formatDate(value: string | null | undefined, timezone: string, locale: string, dateFormat: string) {
  if (!value) return "—";
  try {
    if (/^\d{4}-\d{2}-\d{2}$/.test(value.trim())) {
      return formatWorkspaceDateOnly(value, timezone, locale, dateFormat);
    }
    return formatWorkspaceDateTime(value, timezone, { dateStyle: "medium", timeStyle: "short" }, locale, dateFormat);
  } catch {
    return value;
  }
}

function formatUsd(value?: number | null) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return `$${Number(value).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function formatPercentRatio(value?: number | null) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return `${(Number(value) * 100).toFixed(1)}%`;
}

function formatNumber(value?: number | null, digits = 2) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return Number(value).toFixed(digits);
}

function statusBadgeClass(status?: string | null) {
  const normalized = normalizeText(status);

  if (normalized === "locked") {
    return "border-emerald-200 bg-emerald-50 text-emerald-800";
  }

  if (normalized === "published") {
    return "border-blue-200 bg-blue-50 text-blue-800";
  }

  if (normalized === "verified") {
    return "border-amber-200 bg-amber-50 text-amber-800";
  }

  if (normalized === "draft") {
    return "border-slate-200 bg-slate-100 text-slate-700";
  }

  return "border-slate-200 bg-slate-100 text-slate-700";
}

function integrityBadgeClass(status?: string | null) {
  const normalized = normalizeText(status);

  if (normalized === "valid") {
    return "border-emerald-200 bg-emerald-50 text-emerald-800";
  }

  if (normalized === "compromised") {
    return "border-red-200 bg-red-50 text-red-800";
  }

  return "border-slate-200 bg-slate-100 text-slate-700";
}

function trustBandBadgeClass(value?: string | null) {
  const normalized = normalizeText(value);

  if (normalized === "high" || normalized === "institutional" || normalized === "strong") {
    return "border-emerald-200 bg-emerald-50 text-emerald-800";
  }

  if (normalized === "moderate" || normalized === "developing") {
    return "border-blue-200 bg-blue-50 text-blue-800";
  }

  if (normalized === "contested" || normalized === "fragile" || normalized === "low") {
    return "border-amber-200 bg-amber-50 text-amber-800";
  }

  return "border-slate-200 bg-slate-100 text-slate-700";
}

async function fetchWorkspacePublicClaims(
  workspaceId: number,
): Promise<PublicClaimRow[]> {

  return apiFetch<PublicClaimRow[]>(
    `/workspaces/${workspaceId}/public-claims`,
  );

}

export default function WorkspacePublicRecordsPage() {
  const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat } = useWorkspaceTime();
  const params = useParams();
  const { user, workspaces, loading: authLoading } = useAuth();

  const workspaceId = useMemo(() => {
    const raw = Array.isArray(params?.workspaceId) ? params.workspaceId[0] : params?.workspaceId;
    const parsed = Number(raw);
    return Number.isNaN(parsed) ? null : parsed;
  }, [params]);

  const workspaceMembership = useMemo(() => {
    if (!workspaceId) return null;
    return workspaces.find((w) => w.workspace_id === workspaceId) ?? null;
  }, [workspaceId, workspaces]);

  const [rows, setRows] = useState<PublicClaimRow[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function load(targetWorkspaceId: number, refreshOnly = false) {
    try {
      if (refreshOnly) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }

      setError(null);
      const result = await fetchWorkspacePublicClaims(targetWorkspaceId);
      setRows(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load workspace public records.");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }

  useEffect(() => {
    if (!workspaceId) return;
    if (!workspaceMembership) return;
    void load(workspaceId);
  }, [workspaceId, workspaceMembership]);

  if (!workspaceId) {
    return <div className="p-6 text-red-600">Invalid workspace id.</div>;
  }

  if (authLoading) {
    return (
      <div className="min-h-screen bg-slate-50 text-slate-900">
        <Navbar workspaceId={workspaceId} />
        <main className="mx-auto max-w-[1400px] px-6 py-10">
          <div className="rounded-2xl border bg-white p-6 shadow-sm">Loading public records...</div>
        </main>
      </div>
    );
  }

  if (!user || !workspaceMembership) {
    return (
      <div className="min-h-screen bg-slate-50 text-slate-900">
        <Navbar workspaceId={workspaceId} />
        <main className="mx-auto max-w-[1400px] px-6 py-10">
          <div className="rounded-2xl border border-red-200 bg-red-50 p-6 text-red-700">
            You do not have access to this workspace public records page.
          </div>
        </main>
      </div>
    );
  }

  const lockedCount = rows.filter((row) => normalizeText(row.verification_status) === "locked").length;
  const publicCount = rows.filter((row) => normalizeText(row.scope?.visibility) === "public").length;
  const validIntegrityCount = rows.filter((row) => normalizeText(row.integrity_status) === "valid").length;

  const filteredRows = rows.filter((row) => {

      const query = searchQuery
          .trim()
          .toLowerCase();

      if (!query) {
          return true;
      }

      return (

          String(row.claim_schema_id)
              .includes(query)

          ||

          (row.name ?? "")
              .toLowerCase()
              .includes(query)

          ||

          (row.claim_hash ?? "")
              .toLowerCase()
              .includes(query)

          ||

          (row.verification_status ?? "")
              .toLowerCase()
              .includes(query)

          ||

          (row.integrity_status ?? "")
              .toLowerCase()
              .includes(query)

      );

  });

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <Navbar workspaceId={workspaceId} />

      <main className="mx-auto max-w-[1400px] px-6 py-10">
        <div className="mb-8 flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="text-sm text-slate-500">Trading Truth Layer · Public Trust Surface</div>
            <h1 className="mt-2 text-4xl font-bold tracking-tight">Workspace Public Records</h1>
            <p className="mt-3 max-w-3xl text-slate-600">
              Public claim records for this workspace, including verification posture, integrity status,
              trust score, and verification routes.
            </p>
          </div>

          <div className="flex flex-wrap gap-3">
            <button
              type="button"
              onClick={() => void load(workspaceId, true)}
              disabled={refreshing}
              className="rounded-xl border border-slate-300 bg-white px-5 py-3 text-sm font-semibold hover:bg-slate-50 disabled:cursor-not-allowed disabled:bg-slate-100"
            >
              {refreshing ? "Refreshing..." : "Refresh Records"}
            </button>

            <Link
              href={`/workspace/${workspaceId}/claims`}
              className="rounded-xl border border-slate-300 bg-white px-5 py-3 text-sm font-semibold hover:bg-slate-50"
            >
              Open Claim Library
            </Link>
          </div>
        </div>

        <div className="mb-8 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          <div className="rounded-2xl border bg-white p-5 shadow-sm">
            <div className="text-sm text-slate-500">Public Records</div>
            <div className="mt-2 text-2xl font-semibold">{rows.length}</div>
            <div className="mt-2 text-xs text-slate-500">Workspace-scoped public trust entries</div>
          </div>

          <div className="rounded-2xl border bg-white p-5 shadow-sm">
            <div className="text-sm text-slate-500">Locked Records</div>
            <div className="mt-2 text-2xl font-semibold">{lockedCount}</div>
            <div className="mt-2 text-xs text-slate-500">Finalized and integrity-anchored outputs</div>
          </div>

          <div className="rounded-2xl border bg-white p-5 shadow-sm">
            <div className="text-sm text-slate-500">Public Visibility</div>
            <div className="mt-2 text-2xl font-semibold">{publicCount}</div>
            <div className="mt-2 text-xs text-slate-500">Directly public verification surfaces</div>
          </div>

          <div className="rounded-2xl border bg-white p-5 shadow-sm">
            <div className="text-sm text-slate-500">Integrity Valid</div>
            <div className="mt-2 text-2xl font-semibold">{validIntegrityCount}</div>
            <div className="mt-2 text-xs text-slate-500">Records with valid trust integrity state</div>
          </div>
        </div>

        <div className="mb-8 rounded-2xl border bg-white p-6 shadow-sm">

            <h2 className="text-xl font-semibold">

                Public Record Registry

            </h2>

            <p className="mt-2 text-sm text-slate-500">

                Search workspace public claims.

            </p>

            <input

                type="text"

                value={searchQuery}

                onChange={(e) =>

                    setSearchQuery(
                        e.target.value,
                    )

                }

                placeholder="Search claim name, claim id, status or hash..."

                className="
                    mt-4
                    w-full
                    rounded-xl
                    border
                    border-slate-300
                    px-4
                    py-3
                    outline-none
                    focus:border-slate-900
                "

            />

        </div>

        {loading ? (
          <div className="rounded-2xl border bg-white p-6 shadow-sm">Loading workspace public records...</div>
        ) : error ? (
          <div className="rounded-2xl border border-red-200 bg-red-50 p-6 text-red-700">{error}</div>
        ) : filteredRows.length === 0 ? (
          <div className="rounded-2xl border bg-white p-10 shadow-sm">
            <h2 className="text-2xl font-semibold">No matching public records</h2>
            <p className="mt-3 max-w-2xl text-slate-600">
              No public records matched your search criteria.
              Create, verify, publish, and lock claims to expose them through the public trust layer.
            </p>

            <div className="mt-6 flex flex-wrap gap-3">
              <Link
                href={`/workspace/${workspaceId}/schema`}
                className="rounded-xl bg-slate-900 px-5 py-3 text-sm font-semibold text-white hover:bg-slate-800"
              >
                Open Claim Builder
              </Link>

              <Link
                href={`/workspace/${workspaceId}/claims`}
                className="rounded-xl border border-slate-300 px-5 py-3 text-sm font-semibold hover:bg-slate-50"
              >
                Open Claim Library
              </Link>
            </div>
          </div>
        ) : (
          <div className="space-y-5">
            {filteredRows.map((row) => {
              const publicHref = row.public_view_path || `/claim/${row.claim_schema_id}/public`;
              const verifyHref =
                row.verify_path || (row.claim_hash ? `/verify/${row.claim_hash}` : null);

              return (
                <div
                  key={row.claim_schema_id}
                  className="rounded-3xl border bg-white p-6 shadow-sm"
                >
                  <div className="flex flex-wrap items-start justify-between gap-4">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="text-2xl font-semibold text-slate-900">
                          {row.name || `Claim ${row.claim_schema_id}`}
                        </h2>

                        <span
                          className={`inline-flex rounded-full border px-3 py-1 text-xs font-semibold ${statusBadgeClass(
                            row.verification_status
                          )}`}
                        >
                          {row.verification_status || "unknown"}
                        </span>

                        <span
                          className={`inline-flex rounded-full border px-3 py-1 text-xs font-semibold ${integrityBadgeClass(
                            row.integrity_status
                          )}`}
                        >
                          integrity: {row.integrity_status || "unknown"}
                        </span>
                      </div>

                      <div className="mt-2 text-sm text-slate-500">
                        Claim ID: {row.claim_schema_id}
                        {row.issuer?.name ? ` · Issuer: ${row.issuer.name}` : ""}
                      </div>
                    </div>

                    <div className="flex flex-wrap gap-3">

                      <Link
                        href={publicHref}
                        className="rounded-xl bg-slate-900 px-5 py-3 text-sm font-semibold text-white hover:bg-slate-800"
                      >
                        Open Public View
                      </Link>

                      {verifyHref ? (
                        <Link
                          href={verifyHref}
                          className="rounded-xl border border-slate-300 px-5 py-3 text-sm font-semibold hover:bg-slate-50"
                        >
                          Open Verify Route
                        </Link>
                      ) : null}

                      <Link
                        href={`/workspace/${workspaceId}/external-reviews?claim=${row.claim_schema_id}`}
                        className="rounded-xl border border-emerald-300 bg-emerald-50 px-5 py-3 text-sm font-semibold text-emerald-700 hover:bg-emerald-100"
                      >
                        Submit Review
                      </Link>

                    </div>
                  </div>

                  <div className="mt-5 grid gap-4 md:grid-cols-2 xl:grid-cols-5">
                    <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
                      <div className="text-sm text-slate-500">Trade Count</div>
                      <div className="mt-1 text-xl font-semibold text-slate-900">
                        {row.trade_count ?? 0}
                      </div>
                    </div>

                    <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
                      <div className="text-sm text-slate-500">Net PnL</div>
                      <div className="mt-1 text-xl font-semibold text-slate-900">
                        {formatUsd(row.net_pnl)}
                      </div>
                    </div>

                    <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
                      <div className="text-sm text-slate-500">Win Rate</div>
                      <div className="mt-1 text-xl font-semibold text-slate-900">
                        {formatPercentRatio(row.win_rate)}
                      </div>
                    </div>

                    <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
                      <div className="text-sm text-slate-500">Profit Factor</div>
                      <div className="mt-1 text-xl font-semibold text-slate-900">
                        {formatNumber(row.profit_factor, 2)}
                      </div>
                    </div>

                    <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
                      <div className="text-sm text-slate-500">Trust Score</div>
                      <div className="mt-1 text-xl font-semibold text-slate-900">
                        {formatNumber(row.trust_score, 2)}
                      </div>
                    </div>
                  </div>

                  <div className="mt-5 grid gap-4 md:grid-cols-2">
                    <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">
                      <div>
                        <span className="font-medium text-slate-900">Visibility:</span>{" "}
                        {row.scope?.visibility || "—"}
                      </div>
                      <div className="mt-2">
                        <span className="font-medium text-slate-900">Period Start:</span>{" "}
                        {formatDate(row.scope?.period_start, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                      </div>
                      <div className="mt-2">
                        <span className="font-medium text-slate-900">Period End:</span>{" "}
                        {formatDate(row.scope?.period_end, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                      </div>
                      <div className="mt-2">
                        <span className="font-medium text-slate-900">Version:</span>{" "}
                        {row.lineage?.version_number ?? "—"}
                      </div>
                    </div>

                    <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">
                      <div>
                        <span className="font-medium text-slate-900">Verified At:</span>{" "}
                        {formatDate(row.lifecycle?.verified_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                      </div>
                      <div className="mt-2">
                        <span className="font-medium text-slate-900">Published At:</span>{" "}
                        {formatDate(row.lifecycle?.published_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                      </div>
                      <div className="mt-2">
                        <span className="font-medium text-slate-900">Locked At:</span>{" "}
                        {formatDate(row.lifecycle?.locked_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}
                      </div>
                      <div className="mt-2">
                        <span className="font-medium text-slate-900">Active Disputes:</span>{" "}
                        {row.active_disputes_count ?? 0}
                      </div>
                    </div>
                  </div>

                  {row.claim_hash ? (
                    <div className="mt-5 rounded-2xl border border-slate-200 bg-slate-50 p-4">
                      <div className="text-sm text-slate-500">Claim Hash</div>
                      <div className="mt-2 break-all font-mono text-sm text-slate-800">
                        {row.claim_hash}
                      </div>
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>
        )}
      </main>
    </div>
  );
}