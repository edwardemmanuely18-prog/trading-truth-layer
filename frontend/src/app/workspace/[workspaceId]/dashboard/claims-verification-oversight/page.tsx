"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { RefreshCw, ArrowUpRight, ShieldCheck, ClipboardList } from "lucide-react";
import Navbar from "../../../../../components/Navbar";
import EntitlementPageGate from "../../../../../components/entitlement/EntitlementPageGate";
import { useWorkspaceTime } from "../../../../../components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "../../../../../lib/workspace-time";
import { getApiErrorCode, isApiError } from "../../../../../lib/api";
import {
  getDashboardV2ClaimsVerificationOversight,
  type DashboardClaimsVerificationOversightData,
  type DashboardOverviewSource,
} from "../../../../../lib/dashboard-v2-api";

function numberLabel(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value)
    ? value.toLocaleString()
    : "Not reported";
}

function humanize(value: string | null | undefined): string {
  if (!value) return "Not reported";
  return value.replace(/[_-]+/g, " ").toLowerCase().replace(/\b[a-z]/g, (letter) => letter.toUpperCase());
}

function dateLabel(
  value: string | null | undefined,
  timezone: string,
  locale: string,
  dateFormat: string,
): string {
  if (!value) return "Not reported";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return formatWorkspaceDateTime(date, timezone, {
    year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit",
    hour12: false, timeZoneName: "short",
  }, locale, dateFormat);
}

function sourceTone(status: DashboardOverviewSource["status"] | undefined): string {
  switch (status) {
    case "available": return "border-emerald-200 bg-emerald-50 text-emerald-800";
    case "partial": return "border-amber-200 bg-amber-50 text-amber-800";
    case "stale": return "border-orange-200 bg-orange-50 text-orange-800";
    case "not_authorized": return "border-rose-200 bg-rose-50 text-rose-800";
    case "unavailable": return "border-rose-200 bg-rose-50 text-rose-800";
    case "not_applicable": return "border-slate-200 bg-slate-100 text-slate-600";
    default: return "border-slate-200 bg-white/10 text-slate-200";
  }
}

function sourceLabel(status: DashboardOverviewSource["status"] | undefined): string {
  return status ? humanize(status) : "Awaiting source";
}

function MetricCard({
  label,
  value,
  detail,
}: {
  label: string;
  value: string;
  detail: string;
}) {
  return (
    <article className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-500">{label}</p>
      <p className="mt-2 text-2xl font-semibold leading-none tracking-tight tabular-nums text-slate-950">{value}</p>
      <p className="mt-2 text-[10px] leading-4 text-slate-500">{detail}</p>
    </article>
  );
}

function SectionHeading({ eyebrow, title, detail }: { eyebrow: string; title: string; detail: string }) {
  return (
    <div className="mb-3">
      <p className="mb-1 text-[9px] font-bold uppercase tracking-[0.17em] text-slate-400">{eyebrow}</p>
      <h2 className="text-base font-semibold tracking-tight text-slate-950">{title}</h2>
      <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-500">{detail}</p>
    </div>
  );
}

function DistributionCard({
  title,
  description,
  counts,
  total,
  emptyMessage,
}: {
  title: string;
  description: string;
  counts: Record<string, number> | null;
  total: number;
  emptyMessage: string;
}) {
  const entries = Object.entries(counts ?? {}).sort(
    (left, right) => right[1] - left[1] || left[0].localeCompare(right[0]),
  );
  const maximum = entries.reduce((largest, [, count]) => Math.max(largest, count), 0);

  return (
    <article className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-slate-950">{title}</h3>
          <p className="mt-1 text-[10px] leading-4 text-slate-500">{description}</p>
        </div>
        <span className="rounded-md bg-slate-50 px-2 py-1 font-mono text-[9px] text-slate-500">
          {numberLabel(total)} total
        </span>
      </div>
      {counts === null ? (
        <p className="mt-4 rounded-lg border border-slate-100 bg-slate-50 p-3 text-xs leading-5 text-slate-500">
          The canonical distribution is unavailable. No values are inferred.
        </p>
      ) : entries.length === 0 ? (
        <p className="mt-4 rounded-lg border border-slate-100 bg-slate-50 p-3 text-xs leading-5 text-slate-500">
          {emptyMessage}
        </p>
      ) : (
        <div className="mt-4 space-y-3">
          {entries.map(([name, count]) => (
            <div key={name}>
              <div className="mb-1 flex items-center justify-between gap-3">
                <span className="min-w-0 break-words text-[11px] font-medium text-slate-700">{humanize(name)}</span>
                <span className="shrink-0 font-mono text-[11px] font-semibold tabular-nums text-slate-900">{numberLabel(count)}</span>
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
          <p className="border-t border-slate-100 pt-2 text-[9px] text-slate-400">
            Complete canonical distribution · {entries.length} categories
          </p>
        </div>
      )}
    </article>
  );
}

function SnapshotPostureCard({ data }: { data: DashboardClaimsVerificationOversightData }) {
  const status = data.snapshot_projection_status;
  const unavailable = status === "unavailable";
  const notRequired = status === "not_required";
  const matched = data.current_hash_matched_snapshot_count;
  const unmatched = data.no_current_hash_matched_snapshot_count;

  return (
    <article className="min-w-0 rounded-xl border border-slate-200 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-slate-950">Current snapshot provenance</h3>
          <p className="mt-1 text-[10px] leading-4 text-slate-500">Coverage refers only to the latest canonical snapshot revision whose recorded source claim hash matches the current claim hash.</p>
        </div>
        <span className={`rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-[0.1em] ${unavailable ? "border-rose-200 bg-rose-50 text-rose-800" : notRequired ? "border-slate-200 bg-slate-100 text-slate-600" : unmatched ? "border-amber-200 bg-amber-50 text-amber-800" : "border-emerald-200 bg-emerald-50 text-emerald-800"}`}>
          {unavailable ? "Unavailable" : notRequired ? "Not required" : unmatched ? "Partial coverage" : "Current projection present"}
        </span>
      </div>
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <div className="rounded-lg bg-slate-50 p-3">
          <p className="text-[8px] font-bold uppercase tracking-[0.13em] text-slate-400">Hash-matched snapshots</p>
          <p className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{unavailable ? "Unavailable" : notRequired ? "Not required" : numberLabel(matched)}</p>
        </div>
        <div className="rounded-lg bg-slate-50 p-3">
          <p className="text-[8px] font-bold uppercase tracking-[0.13em] text-slate-400">No current hash match</p>
          <p className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{unavailable ? "Not assessed" : notRequired ? "Not required" : numberLabel(unmatched)}</p>
        </div>
      </div>
      <p className="mt-3 text-[10px] leading-5 text-slate-600">
        {unavailable
          ? "The canonical snapshot/TVS projection could not be read. Snapshot presence and verification were not assessed; records are not classified as missing."
          : notRequired
            ? "No current logical claims were present, so snapshot and TVS projection assessment was not required."
            : "No current hash match does not establish that historical or legacy snapshot records are absent. This Dashboard does not create, repair, promote or rewrite snapshot history."}
      </p>
    </article>
  );
}

function TvsPostureCard({ data }: { data: DashboardClaimsVerificationOversightData }) {
  const matched = data.current_hash_matched_snapshot_count ?? 0;
  const unavailable = data.snapshot_projection_status === "unavailable";
  const notRequired = data.snapshot_projection_status === "not_required";
  const noMatchedProjection = !unavailable && !notRequired && matched === 0;
  const emptyMessage = unavailable
    ? "Persisted TVS values could not be assessed because the canonical snapshot projection read was unavailable."
    : notRequired
      ? "No current claims were present; TVS projection assessment was not required."
      : noMatchedProjection
        ? "No current hash-matched snapshot projections are available. TVS state and band distributions are therefore not reported."
        : "The current hash-matched projections contained no reportable values for this distribution.";

  return (
    <article className="min-w-0 rounded-xl border border-slate-200 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-slate-950">Persisted TVS verification posture</h3>
          <p className="mt-1 text-[10px] leading-4 text-slate-500">Only canonical persisted TVS projections are reported. Dashboard does not calculate scores or infer bands.</p>
        </div>
        <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[9px] font-bold uppercase tracking-[0.1em] text-slate-600">
          {unavailable ? "Not assessed" : notRequired ? "Not required" : "Claim-specific"}
        </span>
      </div>
      <div className="mt-4 grid gap-3 sm:grid-cols-3">
        <div className="rounded-lg bg-slate-50 p-3">
          <p className="text-[8px] font-bold uppercase tracking-[0.13em] text-slate-400">TVS available</p>
          <p className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{unavailable ? "Not assessed" : notRequired ? "Not required" : numberLabel(data.tvs_available_count)}</p>
        </div>
        <div className="rounded-lg bg-slate-50 p-3">
          <p className="text-[8px] font-bold uppercase tracking-[0.13em] text-slate-400">Reported states</p>
          <p className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{unavailable ? "Not assessed" : notRequired ? "Not required" : data.verification_state_counts === null ? "Not reported" : numberLabel(Object.keys(data.verification_state_counts).length)}</p>
        </div>
        <div className="rounded-lg bg-slate-50 p-3">
          <p className="text-[8px] font-bold uppercase tracking-[0.13em] text-slate-400">Reported bands</p>
          <p className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{unavailable ? "Not assessed" : notRequired ? "Not required" : data.verification_band_counts === null ? "Not reported" : numberLabel(Object.keys(data.verification_band_counts).length)}</p>
        </div>
      </div>
      {noMatchedProjection || unavailable || notRequired ? (
        <p className="mt-3 rounded-lg border border-slate-100 bg-slate-50 p-3 text-[10px] leading-5 text-slate-600">{emptyMessage}</p>
      ) : (
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <div>
            <p className="mb-2 text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Verification states</p>
            {Object.keys(data.verification_state_counts ?? {}).length
              ? Object.entries(data.verification_state_counts ?? {}).sort((a, b) => b[1] - a[1]).map(([state, count]) => (
                <p key={state} className="flex justify-between gap-2 border-b border-slate-100 py-1.5 text-[10px]"><span>{humanize(state)}</span><strong className="tabular-nums">{numberLabel(count)}</strong></p>
              ))
              : <p className="text-[10px] text-slate-500">No state values reported.</p>}
          </div>
          <div>
            <p className="mb-2 text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Verification bands</p>
            {Object.keys(data.verification_band_counts ?? {}).length
              ? Object.entries(data.verification_band_counts ?? {}).sort((a, b) => b[1] - a[1]).map(([band, count]) => (
                <p key={band} className="flex justify-between gap-2 border-b border-slate-100 py-1.5 text-[10px]"><span>{humanize(band)}</span><strong className="tabular-nums">{numberLabel(count)}</strong></p>
              ))
              : <p className="text-[10px] text-slate-500">No band values reported.</p>}
          </div>
        </div>
      )}
      <p className="mt-3 border-t border-slate-100 pt-3 text-[10px] leading-5 text-slate-500">
        Claim Operations lifecycle "Verified" and TVS projection availability are separate source concepts. A lifecycle state does not imply a persisted TVS result.
      </p>
    </article>
  );
}

function SourceContextCard({ source, timezone, locale, dateFormat }: {
  source: DashboardOverviewSource;
  timezone: string;
  locale: string;
  dateFormat: string;
}) {
  return (
    <article className="rounded-xl border border-slate-200 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">Canonical source</p>
          <h3 className="mt-1 text-sm font-semibold text-slate-950">Claim Operations &amp; Trading Verification System</h3>
        </div>
        <span className={`rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-[0.1em] ${sourceTone(source.status)}`}>
          {sourceLabel(source.status)}
        </span>
      </div>
      <dl className="mt-4 grid gap-3 border-t border-slate-100 pt-3 sm:grid-cols-3">
        <div><dt className="text-[8px] font-bold uppercase tracking-[0.12em] text-slate-400">Observed at</dt><dd className="mt-1 text-[10px] text-slate-700">{dateLabel(source.observed_at, timezone, locale, dateFormat)}</dd></div>
        <div><dt className="text-[8px] font-bold uppercase tracking-[0.12em] text-slate-400">Source updated</dt><dd className="mt-1 text-[10px] text-slate-700">{dateLabel(source.source_updated_at, timezone, locale, dateFormat)}</dd></div>
        <div><dt className="text-[8px] font-bold uppercase tracking-[0.12em] text-slate-400">Retrieved at</dt><dd className="mt-1 text-[10px] text-slate-700">{dateLabel(source.retrieved_at, timezone, locale, dateFormat)}</dd></div>
      </dl>
      {source.limitation_message ? (
        <details className="mt-3 rounded-lg border border-slate-100 bg-slate-50 p-3">
          <summary className="cursor-pointer text-[9px] font-semibold text-slate-600">Source limitation details</summary>
          <p className="mt-2 text-[10px] leading-5 text-slate-600">{source.limitation_message}</p>
        </details>
      ) : null}
      {source.source_reference ? <p className="mt-3 break-all border-t border-slate-100 pt-3 font-mono text-[8px] leading-4 text-slate-400">REF / {source.source_reference}</p> : null}
    </article>
  );
}

function ClaimsVerificationOversightContent() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);
  const { timezone, locale, dateFormat } = useWorkspaceTime();
  const [data, setData] = useState<DashboardClaimsVerificationOversightData | null>(null);
  const [source, setSource] = useState<DashboardOverviewSource | null>(null);
  const [dataWorkspaceId, setDataWorkspaceId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [accessRestricted, setAccessRestricted] = useState(false);
  const [refreshSequence, setRefreshSequence] = useState(0);
  const requestSequence = useRef(0);

  const loadSummary = useCallback(async () => {
    const requestId = ++requestSequence.current;
    setAccessRestricted(false);
    if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
      setError("A valid workspace context could not be resolved. Return to the workspace selector and reopen Claims & Verification Oversight.");
      setData(null);
      setSource(null);
      setDataWorkspaceId(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const result = await getDashboardV2ClaimsVerificationOversight(workspaceId);
      if (requestId !== requestSequence.current) return;
      setSource(result.source);
      setData(result.data);
      setDataWorkspaceId(result.data ? workspaceId : null);
      if (!result.data) {
        setError(result.source.limitation_message ?? "The authorized Claim Operations summary is not available.");
      }
    } catch (cause) {
      if (requestId !== requestSequence.current) return;
      const apiStatus = isApiError(cause) ? cause.status : null;
      const apiCode = getApiErrorCode(cause);
      const restricted = apiStatus === 401 || apiStatus === 403 || ["page_locked", "feature_locked", "billing_required", "plan_limit_reached", "PLAN_LIMIT_REACHED"].includes(String(apiCode ?? ""));
      setAccessRestricted(restricted);
      setError(
        restricted
          ? "Claim Operations access is not currently authorized for this workspace or subscription. The previous data projection has been cleared."
          : "The canonical Claim Operations summary could not be read. The previous projection has been cleared; retry or contact your workspace administrator.",
      );
      // Fail closed after every transport/API failure so a previously authorized
      // workspace projection cannot remain visible after an access change.
      setSource(null);
      setData(null);
      setDataWorkspaceId(null);
    } finally {
      if (requestId === requestSequence.current) setLoading(false);
    }
  }, [workspaceId, refreshSequence]);

  useEffect(() => {
    void loadSummary();
    return () => { requestSequence.current += 1; };
  }, [loadSummary]);

  const currentData = dataWorkspaceId === workspaceId ? data : null;
  const currentSource = dataWorkspaceId === workspaceId ? source : null;
  const snapshotValue = currentData
    ? currentData.snapshot_projection_status === "unavailable"
      ? "Unavailable"
      : currentData.snapshot_projection_status === "not_required"
        ? "Not required"
        : `${numberLabel(currentData.current_hash_matched_snapshot_count)} / ${numberLabel(currentData.total_logical_claims)}`
    : "Not reported";
  const noMatchValue = currentData
    ? currentData.snapshot_projection_status === "unavailable"
      ? "Not assessed"
      : currentData.snapshot_projection_status === "not_required"
        ? "Not required"
        : numberLabel(currentData.no_current_hash_matched_snapshot_count)
    : "Not reported";
  const notAuthorized = accessRestricted || currentSource?.status === "not_authorized";

  return (
    <>
      <Navbar workspaceId={workspaceId} />
      <main className="min-h-screen bg-slate-50">
        <div className="mx-auto w-full max-w-[1680px] px-4 py-6 sm:px-6 lg:px-8">
          <header className="overflow-hidden rounded-2xl bg-slate-950 text-white shadow-[0_16px_40px_rgba(15,23,42,0.12)]">
            <div className="grid gap-6 px-5 py-6 sm:px-7 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end lg:px-9 lg:py-8">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded border border-white/20 bg-white/10 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.18em] text-slate-200">Trading Truth Layer</span>
                  <span className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">Claim Operations &amp; TVS oversight</span>
                  {currentSource ? <span className={`rounded-md border px-2 py-1 text-[8px] font-bold uppercase tracking-[0.1em] ${sourceTone(currentSource.status)}`}>{sourceLabel(currentSource.status)} source</span> : null}
                </div>
                <h1 className="mt-5 text-2xl font-semibold tracking-tight sm:text-3xl lg:text-[34px]">Claims &amp; Verification Oversight</h1>
                <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">
                  Workspace-scoped portfolio oversight of current logical claims, lifecycle composition, current snapshot provenance and persisted claim-specific TVS posture. Detailed claim records and operations remain in Claim Operations.
                </p>
                <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-2 text-[10px] font-medium uppercase tracking-[0.13em] text-slate-400">
                  <span>Workspace / {workspaceId > 0 ? workspaceId : "Not resolved"}</span>
                  <span>Read-only oversight</span>
                  <span>Retrieved / {dateLabel(currentSource?.retrieved_at, timezone, locale, dateFormat)}</span>
                </div>
              </div>
              <div className="flex items-center gap-3 lg:pb-1">
                <div className="rounded-lg border border-white/15 bg-white/[0.04] px-3 py-2.5">
                  <p className="text-[8px] font-bold uppercase tracking-[0.13em] text-slate-400">Access mode</p>
                  <p className="mt-1 text-xs font-semibold text-white">Read only</p>
                </div>
                <button
                  type="button"
                  onClick={() => setRefreshSequence((value) => value + 1)}
                  disabled={loading}
                  aria-busy={loading}
                  className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-3 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-950 disabled:cursor-wait disabled:opacity-60"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
                  {loading ? "Refreshing…" : "Refresh oversight"}
                </button>
              </div>
            </div>
            <div className="grid grid-cols-2 border-t border-white/10 bg-white/[0.03] sm:grid-cols-4">
              <div className="border-r border-white/10 px-5 py-3 sm:px-7">
                <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Current logical claims</p>
                <p className="mt-1 text-lg font-semibold tabular-nums text-white">{loading && !currentData ? "—" : numberLabel(currentData?.total_logical_claims)}</p>
              </div>
              <div className="border-r border-white/10 px-5 py-3 sm:px-7">
                <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Hash-matched snapshots</p>
                <p className="mt-1 text-lg font-semibold tabular-nums text-white">{loading && !currentData ? "—" : snapshotValue}</p>
              </div>
              <div className="border-r border-white/10 px-5 py-3 sm:px-7">
                <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">No current hash match</p>
                <p className="mt-1 text-lg font-semibold tabular-nums text-white">{loading && !currentData ? "—" : noMatchValue}</p>
              </div>
              <div className="px-5 py-3 sm:px-7">
                <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">TVS available</p>
                <p className="mt-1 text-lg font-semibold tabular-nums text-white">{loading && !currentData ? "—" : numberLabel(currentData?.tvs_available_count)}</p>
              </div>
            </div>
          </header>

          <nav
            aria-label="Claims oversight navigation"
            className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-[10px]"
          >
            <Link
              href={`/workspace/${workspaceId}/dashboard`}
              className="font-semibold text-blue-700 hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
            >
              Institutional Overview
            </Link>
            <span className="text-slate-300" aria-hidden="true">/</span>
            <span className="font-semibold text-slate-700">Claims &amp; Verification Oversight</span>
            <span className="ml-auto text-slate-400">Current claims ≠ TVS availability</span>
          </nav>

          {error ? (
            <section className={`mt-4 rounded-xl border p-4 ${notAuthorized ? "border-amber-200 bg-amber-50" : "border-rose-200 bg-white"}`} role="status" aria-live="polite">
              <p className="text-xs font-semibold text-slate-900">{notAuthorized ? "Claim Operations access is restricted" : "Claims oversight data is unavailable"}</p>
              <p className="mt-1 text-xs leading-5 text-slate-600">{error}</p>
              {!notAuthorized ? <button type="button" onClick={() => setRefreshSequence((value) => value + 1)} className="mt-3 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50">Retry request</button> : null}
            </section>
          ) : null}

          {loading && !currentData ? (
            <section className="mt-4 rounded-xl border border-slate-200 bg-white p-6" role="status" aria-live="polite" aria-busy="true">
              <p className="text-sm font-semibold text-slate-900">Retrieving authorized claim portfolio summary</p>
              <p className="mt-1 text-xs text-slate-500">Reading workspace-scoped current claim, snapshot and persisted TVS aggregates.</p>
            </section>
          ) : null}

          {currentData ? (
            <div aria-busy={loading}>
              <section className="mt-5">
                <SectionHeading
                  eyebrow="Portfolio composition"
                  title="Current claim portfolio"
                  detail="Full-workspace distributions across the latest persisted version of each workspace-local logical claim. These totals are independent of any individual claim detail view."
                />
                <div className="grid items-start gap-3 xl:grid-cols-2">
                  <DistributionCard
                    title="Claim lifecycle"
                    description="Canonical Claim Operations lifecycle. Lifecycle state is separate from TVS verification availability."
                    counts={currentData.lifecycle_counts}
                    total={currentData.total_logical_claims}
                    emptyMessage="No current logical claims were returned for this workspace."
                  />
                  <DistributionCard
                    title="Claim-type composition"
                    description="Complete canonical claim-type distribution across current logical claims; all reported categories are shown."
                    counts={currentData.claim_type_counts}
                    total={currentData.total_logical_claims}
                    emptyMessage="No claim-type values were returned by the canonical source."
                  />
                </div>
              </section>

              <section className="mt-6">
                <SectionHeading
                  eyebrow="Verification and provenance"
                  title="Snapshot integrity and TVS posture"
                  detail="Snapshot presence is a current source-hash match. TVS values and distributions are copied from persisted claim-specific projections; Dashboard does not calculate or certify them."
                />
                <div className="grid items-start gap-3 xl:grid-cols-2">
                  <SnapshotPostureCard data={currentData} />
                  <TvsPostureCard data={currentData} />
                </div>
                <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
                  <MetricCard
                    label="No Immutable Revision"
                    value={numberLabel(currentData.no_immutable_revision_count)}
                    detail="Current logical claims without an immutable revision for the current logical version."
                  />
                  <MetricCard
                    label="Latest Revision Hash Mismatch"
                    value={numberLabel(currentData.latest_revision_hash_mismatch_count)}
                    detail="Latest immutable revision source hash differs from the current canonical claim hash."
                  />
                  <MetricCard
                    label="Canonical Claim Hash Unavailable"
                    value={numberLabel(currentData.canonical_claim_hash_unavailable_count)}
                    detail="Revision history exists, but a canonical claim hash is unavailable for comparison."
                  />
                  <MetricCard
                    label="Current Claim Hash Missing"
                    value={numberLabel(currentData.current_claim_hash_missing_count)}
                    detail="Current logical claim versions with a null or blank canonical claim hash, counted independently of revision status."
                  />
                  <MetricCard
                    label="Retained Legacy Snapshot References"
                    value={numberLabel(currentData.legacy_snapshot_reference_count)}
                    detail="Exact legacy snapshot references remain retained; legacy provenance is not retroactively verified."
                  />
                </div>
                <p className="mt-2 text-[10px] leading-5 text-slate-500">
                  this count can overlap with revision history. It is an aggregate oversight metric, not an individual claim register.
                </p>
              </section>

              {currentSource ? (
                <section className="mt-6">
                  <SectionHeading
                    eyebrow="Source attribution"
                    title="Canonical source context"
                    detail="Source observation, source update and retrieval are separate timestamps. Unreported timestamps remain explicit."
                  />
                  <SourceContextCard source={currentSource} timezone={timezone} locale={locale} dateFormat={dateFormat} />
                </section>
              ) : null}

              <section className="mt-6 rounded-xl border border-blue-100 bg-blue-50/60 p-5">
                <div className="flex items-start gap-3">
                  <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-blue-800" />
                  <div>
                    <h2 className="text-xs font-bold uppercase tracking-[0.14em] text-blue-950">Interpretation and ownership boundary</h2>
                    <p className="mt-2 text-[11px] leading-5 text-blue-950/80">
                      The displayed TVS state and band are persisted claim-specific compatibility measures, not a universal trust score. Absence from the current hash-matched projection does not prove that historical or legacy snapshots do not exist. This Dashboard is read-only: it does not search individual claims, change lifecycle, verify, publish, lock, materialize or repair snapshots.
                    </p>
                    <p className="mt-2 text-[11px] leading-5 text-blue-950/80">
                      For record-level provenance, evidence review, claim versions, search and operational workflows, use the canonical Claim Operations domain.
                    </p>
                  </div>
                </div>
              </section>

              <section className="mt-6">
                <SectionHeading
                  eyebrow="Domain drill-down"
                  title="Continue to Claim Operations"
                  detail="Detailed claim registers, individual claim/version provenance and operational actions remain in the owning domain rather than being duplicated on the institutional dashboard."
                />
                <div className="grid gap-3 sm:grid-cols-2">
                  <Link
                    href={`/workspace/${workspaceId}/claim-operations`}
                    className="group flex items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 transition hover:border-blue-300 hover:shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
                  >
                    <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-slate-100 text-slate-700"><ShieldCheck className="h-4 w-4" /></span>
                    <span className="min-w-0 flex-1"><span className="block text-sm font-semibold text-slate-900">Open Claim Operations</span><span className="mt-1 block text-[10px] text-slate-500">Operational workflows and domain submodules</span></span>
                    <ArrowUpRight className="h-4 w-4 text-slate-400 transition group-hover:text-blue-700" />
                  </Link>
                  <Link
                    href={`/workspace/${workspaceId}/claim-operations/library`}
                    className="group flex items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 transition hover:border-blue-300 hover:shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
                  >
                    <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-slate-100 text-slate-700"><ClipboardList className="h-4 w-4" /></span>
                    <span className="min-w-0 flex-1"><span className="block text-sm font-semibold text-slate-900">Open Claim Library</span><span className="mt-1 block text-[10px] text-slate-500">Full claim register, versions and record-level details</span></span>
                    <ArrowUpRight className="h-4 w-4 text-slate-400 transition group-hover:text-blue-700" />
                  </Link>
                </div>
              </section>
            </div>
          ) : null}

          <footer className="mt-6 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 py-4 text-[9px] text-slate-400">
            <Link href={`/workspace/${workspaceId}/dashboard`} className="font-semibold text-blue-700 hover:text-blue-900">Institutional Overview</Link>
            <span>Workspace / {workspaceId} · Read-only claim portfolio projection</span>
          </footer>
        </div>
      </main>
    </>
  );
}


export default function ClaimsVerificationOversightPage() {
  return (
    <EntitlementPageGate
      entitlementKey="feature.dashboard.analytics.advanced"
      featureLabel="Claims and Verification Oversight"
    >
      <ClaimsVerificationOversightContent />
    </EntitlementPageGate>
  );
}
