"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { ArrowUpRight, Activity, RefreshCw, ShieldCheck } from "lucide-react";
import Navbar from "@/components/Navbar";
import { useAuth } from "@/components/AuthProvider";
import { useWorkspaceTime } from "@/components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "@/lib/workspace-time";
import {
  buildIISAccessPurposeStorageKey,
  readIISAccessPurposeRecordWithWorkspaceSharing,
  pruneIISAccessPurposeRecordsForUser,
  type IISAccessPurposeScope,
  type IISSessionStorageLike,
} from "@/lib/iis-access-purpose-session";
import {
  getDashboardV2OperationalHealthControlPosture,
  type DashboardOperationalHealthControlPostureResponse,
  type DashboardOverviewSource,
  type DashboardSourceStatus,
  type DashboardUpstreamDomain,
} from "@/lib/dashboard-v2-api";
import {
  getInvestigationActionOversight,
  type InvestigationActionOversightResponse,
} from "@/lib/investigation-action-oversight-api";

type Props = { workspaceId: number };
type IISFailure = { message: string; status: "not_authorized" | "unavailable" };
const WORKSPACE_SCOPE: IISAccessPurposeScope = { kind: "workspace", id: "workspace" };

const SOURCE_ORDER: DashboardUpstreamDomain[] = [
  "evidence_acquisition",
  "evidence_registry",
  "claim_operations_tvs",
  "market_environment",
  "trust_intelligence",
  "institutional_investigation_centre",
  "administration",
];

const SOURCE_LABELS: Record<DashboardUpstreamDomain, string> = {
  evidence_acquisition: "Evidence Acquisition",
  evidence_registry: "Evidence Registry",
  claim_operations_tvs: "Claim Operations",
  market_environment: "Market Environment",
  trust_intelligence: "Trust Intelligence",
  institutional_investigation_centre: "Investigation Centre (IIS)",
  public_trust_layer: "Public Trust Layer",
  administration: "Administration",
};

const SOURCE_DESCRIPTIONS: Record<DashboardUpstreamDomain, string> = {
  evidence_acquisition: "Provider catalogue and workspace connection aggregates",
  evidence_registry: "Canonical evidence record and lifecycle aggregates",
  claim_operations_tvs: "Current logical-claim and persisted snapshot-integrity aggregates",
  market_environment: "Workspace acquisition-run history only",
  trust_intelligence: "Source-owned institutional assessment; not an operational health score",
  institutional_investigation_centre: "Purpose-bound, principal-authorized investigation and action aggregates",
  public_trust_layer: "Not included in this Operational Health projection",
  administration: "Authorized Data Governance and workspace Settings summaries",
};

function countLabel(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value)
    ? value.toLocaleString()
    : "Not reported";
}

function humanize(value: string | null | undefined): string {
  if (!value) return "Not reported";
  return value
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[_-]+/g, " ")
    .toLowerCase()
    .replace(/\b[a-z]/g, (letter) => letter.toUpperCase());
}

function dateLabel(
  value: string | null | undefined,
  timezone: string,
  locale: string,
  dateFormat: string,
): string {
  if (!value) return "Not reported";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Not reported";
  return formatWorkspaceDateTime(
    date,
    timezone,
    {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
      timeZoneName: "short",
    },
    locale,
    dateFormat,
  );
}

function sourceTone(status: DashboardSourceStatus): string {
  switch (status) {
    case "available":
      return "border-emerald-200 bg-emerald-50 text-emerald-800";
    case "partial":
      return "border-amber-200 bg-amber-50 text-amber-900";
    case "stale":
      return "border-orange-200 bg-orange-50 text-orange-900";
    case "not_authorized":
      return "border-rose-200 bg-rose-50 text-rose-800";
    case "unavailable":
      return "border-rose-200 bg-rose-50 text-rose-800";
    case "not_applicable":
      return "border-slate-200 bg-slate-100 text-slate-600";
    default:
      return "border-slate-200 bg-white text-slate-600";
  }
}

function SectionHeading({
  eyebrow,
  title,
  detail,
}: {
  eyebrow: string;
  title: string;
  detail: string;
}) {
  return (
    <div className="mb-3">
      <p className="mb-1 text-[9px] font-bold uppercase tracking-[0.17em] text-slate-400">{eyebrow}</p>
      <h2 className="text-base font-semibold tracking-tight text-slate-950">{title}</h2>
      <p className="mt-1 max-w-5xl text-xs leading-5 text-slate-500">{detail}</p>
    </div>
  );
}

function MetricTile({
  label,
  value,
  detail,
}: {
  label: string;
  value: number | string | null | undefined;
  detail: string;
}) {
  return (
    <article className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">{label}</p>
      <p className="mt-2 break-words text-xl font-semibold tabular-nums tracking-tight text-slate-950">
        {typeof value === "number" ? countLabel(value) : value || "Not reported"}
      </p>
      <p className="mt-1 text-[10px] leading-4 text-slate-500">{detail}</p>
    </article>
  );
}

function SourceCard({
  source,
  timezone,
  locale,
  dateFormat,
}: {
  source: DashboardOverviewSource;
  timezone: string;
  locale: string;
  dateFormat: string;
}) {
  return (
    <article className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.035)]">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-xs font-semibold text-slate-950">
            {SOURCE_LABELS[source.domain]}
          </h3>
          <p className="mt-1 text-[9px] leading-4 text-slate-500">
            {SOURCE_DESCRIPTIONS[source.domain]}
          </p>
        </div>
        <span className={`shrink-0 rounded-md border px-2 py-1 text-[8px] font-bold uppercase tracking-wide ${sourceTone(source.status)}`}>
          {humanize(source.status)}
        </span>
      </div>
      <p className="mt-3 text-[10px] leading-5 text-slate-600">
        {source.limitation_message || (
          source.status === "available"
            ? "The owning domain returned its source summary."
            : source.status === "not_reported"
              ? "No source summary is connected to this projection."
              : "The source did not provide a complete report for this request."
        )}
      </p>
      {source.limitation_code ? (
        <p className="mt-2 break-all text-[8px] font-semibold uppercase tracking-wide text-slate-400">
          {source.limitation_code}
        </p>
      ) : null}
      <div className="mt-3 border-t border-slate-100 pt-2 text-[9px] text-slate-400">
        Retrieved / {dateLabel(source.retrieved_at, timezone, locale, dateFormat)}
      </div>
    </article>
  );
}

function DistributionList({
  title,
  counts,
  emptyLabel,
}: {
  title: string;
  counts: Record<string, number> | null | undefined;
  emptyLabel: string;
}) {
  const entries = counts ? Object.entries(counts).sort((a, b) => b[1] - a[1]) : [];
  const total = entries.reduce((sum, [, value]) => sum + value, 0);
  return (
    <div className="rounded-lg border border-slate-100 bg-slate-50/80 p-3">
      <h4 className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">{title}</h4>
      {entries.length ? (
        <dl className="mt-3 space-y-2.5">
          {entries.map(([key, value]) => (
            <div key={key}>
              <div className="flex items-start justify-between gap-2 text-[10px]">
                <dt className="min-w-0 break-words text-slate-600">{humanize(key)}</dt>
                <dd className="shrink-0 font-semibold tabular-nums text-slate-900">{countLabel(value)}</dd>
              </div>
              <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-200">
                <div
                  className="h-full rounded-full bg-blue-600"
                  style={{ width: `${total > 0 ? Math.max(2, (value / total) * 100) : 0}%` }}
                />
              </div>
            </div>
          ))}
        </dl>
      ) : (
        <p className="mt-2 text-[10px] leading-4 text-slate-500">{emptyLabel}</p>
      )}
    </div>
  );
}

function EmptySourcePanel({ message }: { message: string }) {
  return (
    <div className="rounded-xl border border-dashed border-slate-300 bg-white px-4 py-5 text-xs leading-5 text-slate-500">
      {message}
    </div>
  );
}

function classifyIISError(error: unknown): IISFailure {
  const message = error instanceof Error ? error.message : "The authorized IIS summary could not be retrieved.";
  const denied = /\b(401|403)\b|forbidden|not authorized|permission denied|entitlement/i.test(message);
  return { message, status: denied ? "not_authorized" : "unavailable" };
}

export default function OperationalHealthControlPostureClient({ workspaceId }: Props) {
  const { user, loading: authLoading, sessionRevalidating, sessionRevalidationRequired } = useAuth();
  const { timezone, locale, dateFormat } = useWorkspaceTime();
  const userId = Number.isSafeInteger(user?.id) && (user?.id ?? 0) > 0 ? user!.id : null;

  const [response, setResponse] = useState<DashboardOperationalHealthControlPostureResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [iisResponse, setIisResponse] = useState<InvestigationActionOversightResponse | null>(null);
  const [iisLoading, setIisLoading] = useState(false);
  const [iisError, setIisError] = useState<IISFailure | null>(null);
  const [purposeHydrated, setPurposeHydrated] = useState(false);
  const [purposeHydrationKey, setPurposeHydrationKey] = useState("");
  const [appliedPurpose, setAppliedPurpose] = useState("");
  const [reloadSequence, setReloadSequence] = useState(0);

  const purposeKey = useMemo(
    () => userId && Number.isSafeInteger(workspaceId) && workspaceId > 0
      ? buildIISAccessPurposeStorageKey(userId, workspaceId, WORKSPACE_SCOPE)
      : null,
    [userId, workspaceId],
  );
  const purposeStateKey = purposeKey ?? `anonymous:${workspaceId}`;

  useEffect(() => {
    let cancelled = false;
    const frame = window.requestAnimationFrame(() => {
      if (cancelled) return;
      // Defer browser-session synchronization until the scheduled callback;
      // the render remains purpose-inactive until hydration completes.
      setPurposeHydrated(false);
      setPurposeHydrationKey("");
      setAppliedPurpose("");
      setIisResponse(null);
      setIisError(null);
      if (authLoading || sessionRevalidating || sessionRevalidationRequired) return;

      let nextAppliedPurpose = "";
      try {
        if (userId && purposeKey) {
          const sessionStore = window.sessionStorage as unknown as IISSessionStorageLike;
          const sharedStore = window.localStorage as unknown as IISSessionStorageLike;
          pruneIISAccessPurposeRecordsForUser(sessionStore, userId);
          pruneIISAccessPurposeRecordsForUser(sharedStore, userId);
          const record = readIISAccessPurposeRecordWithWorkspaceSharing(
            sessionStore,
            sharedStore,
            purposeKey,
            { userId, workspaceId, scope: WORKSPACE_SCOPE },
          );
          nextAppliedPurpose = record?.applied ?? "";
        }
      } catch {
        nextAppliedPurpose = "";
      }
      setAppliedPurpose(nextAppliedPurpose);
      setPurposeHydrationKey(purposeStateKey);
      setPurposeHydrated(true);
    });

    return () => {
      cancelled = true;
      window.cancelAnimationFrame(frame);
    };
  }, [
    authLoading,
    sessionRevalidating,
    sessionRevalidationRequired,
    userId,
    workspaceId,
    purposeKey,
    purposeStateKey,
  ]);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    const frame = window.requestAnimationFrame(() => {
      if (!active) return;
      setLoading(true);
      setError(null);
      void getDashboardV2OperationalHealthControlPosture(workspaceId, controller.signal)
        .then((result) => {
          if (!active) return;
          if (result.data.workspace_id !== workspaceId) {
            throw new Error("The Operational Health projection returned a different workspace scope.");
          }
          setResponse(result);
        })
        .catch((cause) => {
          if (!active) return;
          setError(cause instanceof Error ? cause.message : "The Operational Health projection could not be loaded.");
        })
        .finally(() => {
          if (active) setLoading(false);
        });
    });
    return () => {
      active = false;
      window.cancelAnimationFrame(frame);
      controller.abort();
    };
  }, [workspaceId, reloadSequence]);

  useEffect(() => {
    let active = true;
    const frame = window.requestAnimationFrame(() => {
      if (!active) return;
      if (
        !purposeHydrated
        || purposeHydrationKey !== purposeStateKey
        || appliedPurpose.trim().length < 8
        || !userId
        || authLoading
        || sessionRevalidating
        || sessionRevalidationRequired
      ) {
        setIisLoading(false);
        setIisResponse(null);
        setIisError(null);
        return;
      }

      setIisLoading(true);
      setIisError(null);
      void getInvestigationActionOversight(
        workspaceId,
        userId,
        appliedPurpose,
        reloadSequence,
      )
        .then((result) => {
          if (!active) return;
          if (result.data.workspace_id !== workspaceId) {
            throw new Error("The IIS summary returned a different workspace scope.");
          }
          setIisResponse(result);
        })
        .catch((cause) => {
          if (!active) return;
          setIisError(classifyIISError(cause));
        })
        .finally(() => {
          if (active) setIisLoading(false);
        });
    });
    return () => {
      active = false;
      window.cancelAnimationFrame(frame);
    };
  }, [
    purposeHydrated,
    purposeHydrationKey,
    purposeStateKey,
    appliedPurpose,
    userId,
    workspaceId,
    authLoading,
    sessionRevalidating,
    sessionRevalidationRequired,
    reloadSequence,
  ]);

  const data = response?.data;
  const sourceByDomain = new Map<DashboardUpstreamDomain, DashboardOverviewSource>(
    (response?.sources ?? []).map((source) => [source.domain, source] as const),
  );
  const appliedPurposeActive =
    purposeHydrated
    && purposeHydrationKey === purposeStateKey
    && appliedPurpose.trim().length >= 8
    && Boolean(userId);

  const iisSource: DashboardOverviewSource = iisResponse?.source
    ? iisResponse.source
    : {
        domain: "institutional_investigation_centre",
        status: iisError?.status ?? "not_reported",
        observed_at: null,
        source_updated_at: null,
        retrieved_at: null,
        source_reference: "IIS purpose-bound Dashboard oversight endpoint",
        limitation_code: iisError ? "IIS_DASHBOARD_OVERSIGHT_READ_FAILED" : null,
        limitation_message: iisError?.message ?? (
          !appliedPurposeActive
            ? "No already-applied workspace IIS access purpose is available in this browser session. This page does not create, edit, or apply one."
            : iisLoading
              ? "The existing applied purpose is being checked by the canonical IIS read endpoint."
              : "The applied purpose is available; no IIS summary has yet been returned."
        ),
      };

  const sourceRegister: DashboardOverviewSource[] = SOURCE_ORDER.map((domain): DashboardOverviewSource => {
    if (domain === "institutional_investigation_centre") return iisSource;
    return sourceByDomain.get(domain) ?? {
      domain,
      status: "not_reported",
      observed_at: null,
      source_updated_at: null,
      retrieved_at: null,
      source_reference: null,
      limitation_code: "SOURCE_NOT_CONNECTED",
      limitation_message: "No source summary is connected to this projection.",
    };
  });

  const claims = data?.claims_verification;
  const evidence = data?.evidence_acquisition;
  const market = data?.market_environment;
  const registry = data?.evidence_registry;
  const governance = data?.administration?.data_governance;
  const iisData = iisResponse?.data;
  const iisActionAvailable = iisData?.actions.access_status === "available";

  // The projection timestamp is recorded after the source reads complete.
  // Per-source retrieval times remain visible in each source card.
  const requestTime = data?.generated_at ?? null;
  const formattedRequestTime = dateLabel(requestTime, timezone, locale, dateFormat);

  return (
    <>
      <a
        href="#operational-health-control-posture-main"
        className="sr-only z-50 rounded-md bg-white px-3 py-2 text-sm font-semibold text-blue-800 shadow focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
      >
        Skip to main content
      </a>
      <Navbar workspaceId={workspaceId} />
      <main id="operational-health-control-posture-main" tabIndex={-1} className="min-h-screen scroll-mt-4 bg-slate-50">
        <div className="mx-auto w-full max-w-[1680px] px-4 py-5 sm:px-6 lg:px-8">
          <div className="space-y-4 pb-8">
            <header className="overflow-hidden rounded-2xl bg-slate-950 text-white shadow-[0_16px_40px_rgba(15,23,42,0.12)]">
              <div className="grid gap-5 px-5 py-5 sm:px-7 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end lg:px-9 lg:py-7">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded border border-white/20 bg-white/10 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.18em] text-slate-200">Trading Truth Layer</span>
                    <span className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">Dashboard / Domain 06</span>
                    <span className="rounded border border-emerald-300/30 bg-emerald-300/10 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.16em] text-emerald-200">Read-only operational view</span>
                  </div>
                  <h1 className="mt-4 text-2xl font-semibold tracking-tight sm:text-3xl lg:text-[34px]">Operational Health &amp; Control Posture</h1>
                  <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-300">
                    Source-attributed visibility into provider connectivity, processing exceptions, evidence records, claim snapshot integrity and authorized unresolved actions. Each owning domain remains authoritative.
                  </p>
                  <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-[9px] font-medium uppercase tracking-[0.13em] text-slate-400">
                    <span>Workspace / {workspaceId}</span>
                    <span>Seven source domains</span>
                    {formattedRequestTime ? <span>Retrieved / {formattedRequestTime}</span> : <span>Projection / Awaiting source response</span>}
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-3 lg:justify-end">
                  <div className="rounded-lg border border-white/15 bg-white/5 px-3 py-2">
                    <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Access mode</p>
                    <p className="mt-1 text-xs font-semibold text-slate-100">Read only</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setReloadSequence((current) => current + 1)}
                    disabled={loading || iisLoading}
                    aria-busy={loading || iisLoading}
                    className="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg border border-blue-300/30 bg-blue-600 px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-950 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${loading || iisLoading ? "animate-spin" : ""}`} aria-hidden="true" />
                    {loading || iisLoading ? "Refreshing..." : "Refresh posture"}
                  </button>
                </div>
              </div>
              <div className="grid grid-cols-2 border-t border-white/10 bg-white/[0.035] sm:grid-cols-4">
                <div className="border-r border-white/10 px-5 py-3 sm:px-7">
                  <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Healthy connections</p>
                  <p className="mt-1 text-lg font-semibold tabular-nums text-white">{countLabel(evidence?.healthy_connections)}</p>
                  <p className="mt-1 text-[9px] text-slate-500">Evidence Acquisition / workspace</p>
                </div>
                <div className="border-r border-white/10 px-5 py-3 sm:px-7">
                  <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Failed acquisition runs</p>
                  <p className="mt-1 text-lg font-semibold tabular-nums text-white">{countLabel(market?.failed_runs)}</p>
                  <p className="mt-1 text-[9px] text-slate-500">Market Environment / workspace</p>
                </div>
                <div className="border-r border-white/10 px-5 py-3 sm:px-7">
                  <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Claims without current hash match</p>
                  <p className="mt-1 text-lg font-semibold tabular-nums text-white">{countLabel(claims?.no_current_hash_matched_snapshot_count)}</p>
                  <p className="mt-1 text-[9px] text-slate-500">Claim Operations / current versions</p>
                </div>
                <div className="px-5 py-3 sm:px-7">
                  <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Overdue IIS actions</p>
                  <p className="mt-1 text-lg font-semibold tabular-nums text-white">{countLabel(iisActionAvailable ? iisData?.actions.overdue : null)}</p>
                  <p className="mt-1 text-[9px] text-slate-500">Purpose-authorized case portfolio</p>
                </div>
              </div>
            </header>

            <nav aria-label="Breadcrumb" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-[10px]">
              <div className="flex flex-wrap items-center gap-2">
                <Link href={`/workspace/${workspaceId}/dashboard`} className="font-medium text-blue-700 hover:text-blue-900">Institutional Overview</Link>
                <span className="text-slate-300" aria-hidden="true">/</span>
                <span className="font-medium text-slate-800" aria-current="page">Operational Health &amp; Control Posture</span>
              </div>
              <span className="text-slate-400">Source-reported conditions only / no composite score</span>
            </nav>

            {error ? (
              <section className="rounded-xl border border-rose-200 bg-white p-5 shadow-sm" role="alert">
                <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-rose-700">Data retrieval issue</p>
                <h2 className="mt-1 text-sm font-semibold text-slate-950">The operational projection could not be refreshed</h2>
                <p className="mt-2 max-w-4xl text-xs leading-5 text-slate-600">
                  {error}
                  {response ? " The last successfully retrieved projection remains visible." : " No operational values are inferred."}
                </p>
              </section>
            ) : null}

            {loading && !response ? (
              <section className="rounded-xl border border-slate-200 bg-white px-5 py-10 text-center" role="status" aria-live="polite">
                <RefreshCw className="mx-auto h-5 w-5 animate-spin text-blue-600" aria-hidden="true" />
                <p className="mt-3 text-sm font-semibold text-slate-800">Loading operational source summaries</p>
                <p className="mt-1 text-xs text-slate-500">Retrieving one workspace-scoped, read-only projection.</p>
              </section>
            ) : null}

            <section>
              <SectionHeading
                eyebrow="Operational availability"
                title="Provider connectivity and acquisition activity"
                detail="Evidence Acquisition reports application-runtime provider definitions separately from this workspace's configured, connected, healthy and verified connections. Market Environment run counts are workspace-scoped and do not represent global dimension-state freshness."
              />
              <div className="grid gap-3 xl:grid-cols-2">
                <article className="rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold text-slate-950">Evidence Acquisition connections</h3>
                      <p className="mt-1 text-[10px] leading-4 text-slate-500">Provider definitions are application-runtime catalogue entries; connection counts are workspace-scoped.</p>
                    </div>
                    <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[8px] font-bold uppercase tracking-wide text-slate-500">Source-owned</span>
                  </div>
                  {evidence ? (
                    <>
                      <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3">
                        <MetricTile label="Provider definitions" value={evidence.provider_definitions} detail="Application runtime catalogue" />
                        <MetricTile label="Configured" value={evidence.configured_connections} detail="Workspace connections" />
                        <MetricTile label="Connected" value={evidence.connected_connections} detail="Workspace connections" />
                        <MetricTile label="Healthy" value={evidence.healthy_connections} detail="Source-reported health" />
                        <MetricTile label="Verified" value={evidence.verified_connections} detail="Source-reported verification" />
                        <MetricTile label="Validated adapters" value={evidence.eligible_validated_adapters} detail="Separately entitlement-validated" />
                      </div>
                      <p className="mt-3 text-[9px] leading-4 text-slate-500">
                        Latest connection record update: {dateLabel(evidence.latest_connection_record_updated_at, timezone, locale, dateFormat)}. This timestamp is not a provider observation or successful synchronization time.
                      </p>
                    </>
                  ) : (
                    <div className="mt-4"><EmptySourcePanel message="Evidence Acquisition metrics are not reported for the current principal or source response." /></div>
                  )}
                </article>

                <article className="rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold text-slate-950">Market Environment acquisition runs</h3>
                      <p className="mt-1 text-[10px] leading-4 text-slate-500">Recorded workspace collection activity only. No retry, acquisition, or materialization workflow is invoked.</p>
                    </div>
                    <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[8px] font-bold uppercase tracking-wide text-slate-500">Workspace scope</span>
                  </div>
                  {market ? (
                    <>
                      <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3">
                        <MetricTile label="Total runs" value={market.total_runs} detail="Recorded runs" />
                        <MetricTile label="Succeeded" value={market.succeeded_runs} detail="Successful run state" />
                        <MetricTile label="Failed" value={market.failed_runs} detail="Source-reported failures" />
                        <MetricTile label="Pending" value={market.pending_runs} detail="Awaiting processing" />
                        <MetricTile label="Running" value={market.running_runs} detail="Currently running" />
                        <MetricTile label="Cancelled" value={market.cancelled_runs} detail="Cancelled run state" />
                      </div>
                      <p className="mt-3 text-[9px] text-slate-500">Last successful run: {dateLabel(market.last_success_at, timezone, locale, dateFormat)}</p>
                      <Link href={`/workspace/${workspaceId}/dashboard/market-environment-context`} className="mt-3 inline-flex items-center gap-1 text-[10px] font-semibold text-blue-700 hover:text-blue-900">
                        Open Market Environment Context <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                      </Link>
                    </>
                  ) : (
                    <div className="mt-4"><EmptySourcePanel message="Market Environment acquisition-run metrics are not reported for this workspace." /></div>
                  )}
                </article>
              </div>
            </section>

            <section>
              <SectionHeading
                eyebrow="Evidence and integrity controls"
                title="Evidence records and claim snapshot integrity"
                detail="These fields expose source-reported record lifecycle and current-version hash/revision conditions. They are not combined into a single data-quality score, and unavailable values remain not reported."
              />
              <div className="grid gap-3 xl:grid-cols-2">
                <article className="rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <h3 className="text-sm font-semibold text-slate-950">Evidence Registry</h3>
                  <p className="mt-1 text-[10px] leading-4 text-slate-500">Canonical registry aggregates returned by the owning Evidence Registry service.</p>
                  {registry ? (
                    <>
                      <div className="mt-4 grid grid-cols-2 gap-2">
                        <MetricTile label="Total records" value={registry.total_records} detail="Workspace registry" />
                        <MetricTile label="Lifecycle states" value={Object.keys(registry.lifecycle_counts).length} detail="Distinct reported states" />
                      </div>
                      <div className="mt-3">
                        <DistributionList title="Record lifecycle distribution" counts={registry.lifecycle_counts} emptyLabel="No lifecycle distribution was returned." />
                      </div>
                    </>
                  ) : (
                    <div className="mt-4"><EmptySourcePanel message="Evidence Registry values are not reported for this request." /></div>
                  )}
                </article>

                <article className="rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <h3 className="text-sm font-semibold text-slate-950">Claim Operations snapshot integrity</h3>
                  <p className="mt-1 text-[10px] leading-4 text-slate-500">Current logical-claim and persisted snapshot aggregates. Counts may represent distinct conditions and are not necessarily additive.</p>
                  {claims ? (
                    <>
                      <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3">
                        <MetricTile label="Current logical claims" value={claims.total_logical_claims} detail="Latest logical versions" />
                        <MetricTile label="Hash-matched snapshots" value={claims.current_hash_matched_snapshot_count} detail="Current canonical hash match" />
                        <MetricTile label="No current hash match" value={claims.no_current_hash_matched_snapshot_count} detail="Latest snapshot projection" />
                        <MetricTile label="No immutable revision" value={claims.no_immutable_revision_count} detail="Current logical version" />
                        <MetricTile label="Latest revision mismatch" value={claims.latest_revision_hash_mismatch_count} detail="Source hash differs from live claim" />
                        <MetricTile label="Claim hash unavailable" value={claims.canonical_claim_hash_unavailable_count} detail="Currentness comparison unavailable" />
                        <MetricTile label="Current claim hash missing" value={claims.current_claim_hash_missing_count} detail="Canonical hash not stored" />
                        <MetricTile label="Legacy snapshot references" value={claims.legacy_snapshot_reference_count} detail="Historical references may be unverified" />
                        <MetricTile label="TVS available" value={claims.tvs_available_count} detail="Persisted TVS projections" />
                      </div>
                      <div className="mt-3 rounded-lg border border-slate-100 bg-slate-50 p-3">
                        <p className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Snapshot projection status</p>
                        <p className="mt-1 text-xs font-semibold text-slate-900">{humanize(claims.snapshot_projection_status)}</p>
                        <DistributionList title="Revision status distribution" counts={claims.snapshot_revision_status_counts} emptyLabel="Revision status counts are not reported." />
                      </div>
                    </>
                  ) : (
                    <div className="mt-4"><EmptySourcePanel message="Claim verification and snapshot integrity values are not reported. No missing or mismatched count is inferred." /></div>
                  )}
                </article>
              </div>
            </section>

            <section>
              <SectionHeading
                eyebrow="Workspace governance"
                title="Data classification and retention controls"
                detail="Administration exposes only the Data Governance fields authorized for this workspace. Missing Administration registers are not treated as clean or complete."
              />
              {governance ? (
                <article className="rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <h3 className="text-sm font-semibold text-slate-950">Data Governance classification coverage</h3>
                      <p className="mt-1 text-[10px] leading-4 text-slate-500">Source-reported classification coverage and retention-policy register state.</p>
                    </div>
                    <span className={`rounded-md border px-2 py-1 text-[8px] font-bold uppercase tracking-wide ${governance.is_complete ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-amber-200 bg-amber-50 text-amber-900"}`}>
                      {governance.is_complete ? "Source reports complete" : "Source reports incomplete"}
                    </span>
                  </div>
                  <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
                    <MetricTile label="Coverage" value={`${governance.coverage_percentage.toFixed(1)}%`} detail="Source-reported percentage" />
                    <MetricTile label="Unclassified families" value={governance.unclassified_record_families} detail="Eligible record families" />
                    <MetricTile label="Outside effective window" value={governance.assignments_outside_effective_window} detail="Stored assignments" />
                    <MetricTile label="No active catalogue entry" value={governance.assignments_without_active_catalogue_entry} detail="Stored assignments" />
                  </div>
                  <div className="mt-3 grid gap-2 sm:grid-cols-2">
                    <MetricTile label="Eligible record families" value={governance.eligible_record_families} detail="Classification denominator" />
                    <MetricTile label="Classified record families" value={governance.classified_record_families} detail="Source-reported coverage" />
                  </div>
                  <div className="mt-3">
                    <DistributionList title="Retention policy status" counts={governance.retention_policy_status_counts} emptyLabel="Retention-policy status is not reported." />
                  </div>
                  <p className="mt-3 text-[9px] text-slate-500">Stored retention policies: {countLabel(governance.retention_policy_count)}. This projection does not expose or mutate policy records.</p>
                </article>
              ) : (
                <EmptySourcePanel message="Data Governance metrics are not reported for this principal. The Administration source may expose other authorized Settings metadata, but this page does not infer classification or retention status." />
              )}
            </section>

            <section>
              <SectionHeading
                eyebrow="Unresolved controls"
                title="Investigation Centre actions"
                detail="IIS data is requested only when an already-applied workspace access purpose exists in this authenticated browser session. Counts cover the current principal's authorized case portfolio, not the complete workspace register."
              />
              {!appliedPurposeActive && purposeHydrated ? (
                <article className="rounded-xl border border-amber-200 bg-amber-50/70 p-5">
                  <h3 className="text-sm font-semibold text-amber-950">IIS purpose not reported</h3>
                  <p className="mt-1 text-xs leading-5 text-amber-900">
                    No applied workspace purpose was found. This Dashboard does not create, edit, or apply an IIS access purpose. Open the Investigation Centre and use its existing purpose controls, then return here.
                  </p>
                  <Link href={`/workspace/${workspaceId}/institutional-investigation-v2`} className="mt-3 inline-flex items-center gap-1 text-xs font-semibold text-blue-800 hover:text-blue-950">
                    Open Investigation Centre <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                  </Link>
                </article>
              ) : null}
              {iisError ? (
                <article className="rounded-xl border border-rose-200 bg-white p-4" role="alert">
                  <p className="text-xs font-semibold text-rose-900">IIS oversight could not be retrieved</p>
                  <p className="mt-1 text-[10px] leading-5 text-slate-600">{iisError.message}</p>
                </article>
              ) : null}
              {iisData ? (
                <article className="rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold text-slate-950">Purpose-authorized case and action portfolio</h3>
                      <p className="mt-1 text-[10px] leading-4 text-slate-500">IIS rechecks current principal, applied purpose, assignment scope and case-level read permissions.</p>
                    </div>
                    <span className={`rounded-md border px-2 py-1 text-[8px] font-bold uppercase tracking-wide ${sourceTone(iisResponse?.source.status ?? "not_reported")}`}>
                      {humanize(iisResponse?.source.status ?? "not_reported")}
                    </span>
                  </div>
                  <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
                    <MetricTile label="Authorized cases" value={iisData.investigations.total_authorized} detail="Current principal and purpose" />
                    <MetricTile label="Active investigations" value={iisData.investigations.active} detail="Within authorized case set" />
                    <MetricTile label="Outstanding actions" value={iisActionAvailable ? iisData.actions.outstanding : null} detail={iisActionAvailable ? "Source-reported action statuses" : "Action module restricted"} />
                    <MetricTile label="Overdue actions" value={iisActionAvailable ? iisData.actions.overdue : null} detail={iisActionAvailable ? "Source-reported OVERDUE state" : "Action module restricted"} />
                  </div>
                  <div className="mt-3 grid gap-2 sm:grid-cols-2">
                    <DistributionList title="Authorized case lifecycle" counts={iisData.investigations.status_counts} emptyLabel="No authorized case lifecycle values were returned." />
                    <DistributionList title="Authorized action status" counts={iisActionAvailable ? iisData.actions.status_counts : null} emptyLabel="The IIS action module is restricted or not reported." />
                  </div>
                  {iisData.case_scope.capped ? (
                    <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[10px] leading-4 text-amber-900">
                      IIS reports a bounded authorized case set ({countLabel(iisData.case_scope.authorized_case_count)} authorized of {countLabel(iisData.case_scope.candidate_count)} returned candidates; limit {countLabel(iisData.case_scope.candidate_limit)}). This is not a complete workspace case census.
                    </p>
                  ) : null}
                  <Link href={`/workspace/${workspaceId}/institutional-investigation-v2`} className="mt-3 inline-flex items-center gap-1 text-[10px] font-semibold text-blue-700 hover:text-blue-900">
                    Open Investigation Centre <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                  </Link>
                </article>
              ) : null}
              {!iisData && appliedPurposeActive && iisLoading ? (
                <EmptySourcePanel message="Checking the already-applied purpose through the canonical IIS read endpoint. IIS metrics remain not reported until that endpoint returns an authorized summary." />
              ) : null}
            </section>

            <section>
              <SectionHeading
                eyebrow="Source register"
                title="Seven upstream domains"
                detail="Each source retains its own authorization, limitation and retrieval status. A reported partial or restricted source does not downgrade unrelated domains."
              />
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                {sourceRegister.map((source) => (
                  <SourceCard
                    key={source.domain}
                    source={source}
                    timezone={timezone}
                    locale={locale}
                    dateFormat={dateFormat}
                  />
                ))}
              </div>
            </section>

            <section className="rounded-xl border border-blue-100 bg-blue-50/60 p-5">
              <div className="flex items-start gap-3">
                <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-blue-800" aria-hidden="true" />
                <div>
                  <h2 className="text-[10px] font-bold uppercase tracking-[0.14em] text-blue-950">Operational and institutional boundaries</h2>
                  <p className="mt-2 text-[11px] leading-5 text-blue-950/80">
                    This page reports operational source availability, workspace acquisition activity, persisted evidence/claim integrity conditions, Data Governance indicators and authorized IIS actions. It does not calculate a universal health score, modify source records, retry failed work, approve controls, or apply access purposes.
                  </p>
                  <p className="mt-2 text-[11px] leading-5 text-blue-950/80">
                    Trust Intelligence remains the owner of institutional trust assessment. Claim Operations remains the owner of verification and snapshot provenance. Their source-reported states are kept distinct from operational health and are not recomputed here.
                  </p>
                </div>
              </div>
            </section>

            <section>
              <SectionHeading
                eyebrow="Domain navigation"
                title="Continue to the owning control domains"
                detail="Open the source domain for its authoritative registers, detailed provenance, workflow controls and authorized decisions. This Dashboard remains read-only."
              />
              <div className="grid gap-2 sm:grid-cols-2">
                <Link href={`/workspace/${workspaceId}/dashboard/market-environment-context`} className="group flex items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-3 text-xs font-semibold text-slate-900 shadow-[0_1px_2px_rgba(15,23,42,0.03)] transition hover:border-blue-300 hover:bg-blue-50/30">
                  <span>Market Environment Context</span>
                  <ArrowUpRight className="h-4 w-4 text-slate-400 group-hover:text-blue-700" aria-hidden="true" />
                </Link>
                <Link href={`/workspace/${workspaceId}/institutional-investigation-v2`} className="group flex items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-3 text-xs font-semibold text-slate-900 shadow-[0_1px_2px_rgba(15,23,42,0.03)] transition hover:border-blue-300 hover:bg-blue-50/30">
                  <span>Investigation Centre</span>
                  <ArrowUpRight className="h-4 w-4 text-slate-400 group-hover:text-blue-700" aria-hidden="true" />
                </Link>
              </div>
            </section>

            <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-3 text-[9px] text-slate-400">
              <span className="inline-flex items-center gap-1.5"><Activity className="h-3 w-3" aria-hidden="true" /> Source-owned operational signals / read only</span>
              <span>Workspace / {workspaceId} · Dashboard V2 · Domain 06</span>
            </footer>
          </div>
        </div>
      </main>
    </>
  );
}
