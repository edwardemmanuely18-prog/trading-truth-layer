"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import Navbar from "@/components/Navbar";
import { useWorkspaceTime } from "@/components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "@/lib/workspace-time";
import {
  getDashboardV2InstitutionalOverview,
  type DashboardOverviewProjection,
  type DashboardOverviewSource,
  type DashboardSourceStatus,
  type DashboardUpstreamDomain,
} from "@/lib/dashboard-v2-api";

type Props = { workspaceId: number };

const SOURCE_LABELS: Record<DashboardUpstreamDomain, string> = {
  evidence_acquisition: "Evidence Acquisition",
  evidence_registry: "Evidence Registry",
  claim_operations_tvs: "Claim Operations and TVS",
  trust_intelligence: "Trust Intelligence",
  institutional_investigation_centre: "Institutional Investigation Centre",
  market_environment: "Market Environment",
  public_trust_layer: "Public Trust Layer",
  administration: "Administration",
};

const SOURCE_DESCRIPTIONS: Record<DashboardUpstreamDomain, string> = {
  evidence_acquisition: "Acquisition services and source connectivity",
  evidence_registry: "Canonical evidence records and registry summaries",
  claim_operations_tvs: "Current logical claim versions and persisted verification state",
  trust_intelligence: "Source-owned trust assessments and temporal context",
  institutional_investigation_centre: "Authorized investigation and case oversight",
  market_environment: "Governed macroeconomic and market observations",
  public_trust_layer: "Published trust disclosures and public verification",
  administration: "Workspace governance and administrative controls",
};

const DASHBOARD_LINKS = [
  { href: "evidence-source-coverage", label: "Evidence and Source Coverage", code: "01" },
  { href: "claims-verification-oversight", label: "Claims and Verification Oversight", code: "02" },
  { href: "trust-intelligence-assessment", label: "Trust Intelligence and Assessment", code: "03" },
  { href: "investigation-action-oversight", label: "Investigation and Action Oversight", code: "04" },
  { href: "market-environment-context", label: "Market Environment Context", code: "05" },
  { href: "operational-health-control-posture", label: "Operational Health and Control Posture", code: "06" },
];

function countLabel(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value)
    ? new Intl.NumberFormat().format(value)
    : "Not reported";
}

function dateLabel(
  value: string | null | undefined,
  timezone: string,
  locale: string,
  dateFormat: string,
): string {
  if (!value) return "Not reported";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "Not reported";
  return formatWorkspaceDateTime(
    parsed,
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

function humanize(value: string | null | undefined): string {
  if (!value) return "Not reported";
  return value
    .replace(/[_-]+/g, " ")
    .toLowerCase()
    .replace(/\b[a-z]/g, (letter) => letter.toUpperCase());
}

function sourceTone(status: DashboardSourceStatus): string {
  switch (status) {
    case "available":
      return "border-emerald-200 bg-emerald-50 text-emerald-800";
    case "partial":
      return "border-amber-200 bg-amber-50 text-amber-800";
    case "stale":
      return "border-orange-200 bg-orange-50 text-orange-800";
    case "unavailable":
    case "not_authorized":
      return "border-rose-200 bg-rose-50 text-rose-800";
    case "not_applicable":
      return "border-slate-200 bg-slate-100 text-slate-600";
    default:
      return "border-slate-200 bg-white text-slate-600";
  }
}

function sourceStatusDescription(status: DashboardSourceStatus): string {
  switch (status) {
    case "available":
      return "Response received within the source status contract";
    case "partial":
      return "Source response is incomplete";
    case "stale":
      return "Freshness is outside or not confirmed by the source contract";
    case "unavailable":
      return "Source could not provide the requested projection";
    case "not_authorized":
      return "Current principal is not authorized for this source";
    case "not_applicable":
      return "Source is explicitly not applicable to this scope";
    default:
      return "No source summary is connected in this institutional projection";
  }
}

function StatusPill({ status }: { status: DashboardSourceStatus }) {
  return (
    <span className={`inline-flex shrink-0 items-center rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-[0.1em] ${sourceTone(status)}`}>
      {humanize(status)}
    </span>
  );
}

function SectionHeading({
  eyebrow,
  title,
  detail,
  action,
}: {
  eyebrow?: string;
  title: string;
  detail?: string;
  action?: ReactNode;
}) {
  return (
    <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        {eyebrow ? (
          <p className="mb-1 text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">{eyebrow}</p>
        ) : null}
        <h2 className="text-base font-semibold tracking-tight text-slate-950">{title}</h2>
        {detail ? <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-500">{detail}</p> : null}
      </div>
      {action}
    </div>
  );
}

function MetricCard({
  index,
  label,
  value,
  detail,
  accent = "slate",
}: {
  index: string;
  label: string;
  value: string;
  detail: string;
  accent?: "slate" | "blue" | "teal" | "violet";
}) {
  const accents = {
    slate: "border-t-slate-400",
    blue: "border-t-blue-600",
    teal: "border-t-teal-600",
    violet: "border-t-violet-600",
  };

  return (
    <article className={`min-w-0 h-full self-stretch flex flex-col rounded-xl border border-slate-200 border-t-[3px] ${accents[accent]} bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]`}>
      <div className="flex items-center justify-between gap-2">
        <p className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-500">{label}</p>
        <span className="font-mono text-[9px] text-slate-300">{index}</span>
      </div>
      <p className="mt-2.5 text-[26px] font-semibold leading-none tracking-tight text-slate-950">{value}</p>
      <p className="mt-auto pt-2 text-[10px] leading-4 text-slate-500">{detail}</p>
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
    <article className="min-w-0 h-full self-stretch flex flex-col rounded-xl border border-slate-200 bg-white p-3.5 transition-colors hover:border-slate-300">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-[13px] font-semibold leading-5 text-slate-900">{SOURCE_LABELS[source.domain]}</h3>
          <p className="mt-0.5 text-[10px] leading-4 text-slate-500">{SOURCE_DESCRIPTIONS[source.domain]}</p>
        </div>
        <StatusPill status={source.status} />
      </div>
      <p className="mt-2.5 text-[10px] leading-4 text-slate-600">{sourceStatusDescription(source.status)}</p>
      {source.limitation_message ? (
        <details className="mt-2 text-[9px] text-slate-500">
          <summary className="cursor-pointer font-semibold text-slate-600">Source limitation details</summary>
          <p className="mt-1 rounded-lg bg-slate-50 p-2 leading-4 text-slate-600">{source.limitation_message}</p>
        </details>
      ) : null}
      <div className="mt-2.5 grid grid-cols-3 gap-1.5 border-t border-slate-100 pt-2.5">
        <div className="min-w-0">
          <p className="text-[8px] font-bold uppercase tracking-[0.1em] text-slate-400">Observed</p>
          <p className="mt-0.5 break-words text-[9px] leading-4 text-slate-600">{dateLabel(source.observed_at, timezone, locale, dateFormat)}</p>
        </div>
        <div className="min-w-0">
          <p className="text-[8px] font-bold uppercase tracking-[0.1em] text-slate-400">Source updated</p>
          <p className="mt-0.5 break-words text-[9px] leading-4 text-slate-600">{dateLabel(source.source_updated_at, timezone, locale, dateFormat)}</p>
        </div>
        <div className="min-w-0">
          <p className="text-[8px] font-bold uppercase tracking-[0.1em] text-slate-400">Retrieved</p>
          <p className="mt-0.5 break-words text-[9px] leading-4 text-slate-600">{dateLabel(source.retrieved_at, timezone, locale, dateFormat)}</p>
        </div>
      </div>
      {source.source_reference ? (
        <p className="mt-2 break-all font-mono text-[8px] leading-4 text-slate-400">REF / {source.source_reference}</p>
      ) : null}
    </article>
  );
}

type DomainSummaryMetric = { label: string; value: string };

function DomainAtGlanceCard({
  title,
  source,
  metrics,
  href,
}: {
  title: string;
  source?: DashboardOverviewSource;
  metrics: DomainSummaryMetric[];
  href: string;
}) {
  const status = source?.status ?? "not_reported";
  return (
    <article className="min-w-0 h-full self-stretch flex flex-col rounded-xl border border-slate-200 bg-white p-3.5">
      <div className="flex items-start justify-between gap-2">
        <h3 className="text-[12px] font-semibold leading-5 text-slate-900">{title}</h3>
        <StatusPill status={status} />
      </div>
      {source?.limitation_message ? (
        <details className="mt-2 text-[9px] text-slate-500">
          <summary className="cursor-pointer font-semibold text-slate-600">Source limitation details</summary>
          <p className="mt-1 rounded-lg bg-slate-50 p-2 leading-4 text-slate-600">{source.limitation_message}</p>
        </details>
      ) : null}
      {metrics.length > 0 ? (
        <dl className="mt-3 grid grid-cols-2 gap-2">
          {metrics.map((metric) => (
            <div key={metric.label} className="min-w-0 rounded-lg bg-slate-50 p-2">
              <dt className="text-[8px] font-bold uppercase tracking-[0.1em] text-slate-400">{metric.label}</dt>
              <dd className="mt-1 break-words text-[13px] font-semibold tabular-nums text-slate-900">{metric.value}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="mt-3 rounded-lg bg-slate-50 p-3 text-[10px] leading-4 text-slate-600">
          {sourceStatusDescription(status)}
        </p>
      )}
      <Link href={href} className="mt-auto inline-flex items-center gap-1 pt-3 text-[9px] font-semibold text-blue-700 hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2">
        Open domain <span aria-hidden="true">→</span>
      </Link>
    </article>
  );
}

type SourceSignalMetric = { label: string; value: string };

function SourceSignalCard({
  title,
  source,
  description,
  metrics,
  emptyMessage,
  href,
  linkLabel,
}: {
  title: string;
  source?: DashboardOverviewSource;
  description: string;
  metrics: SourceSignalMetric[] | null;
  emptyMessage: string;
  href?: string;
  linkLabel?: string;
}) {
  const status = source?.status ?? "not_reported";
  return (
    <article className="min-w-0 h-full self-stretch flex flex-col rounded-xl border border-slate-200 bg-white p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[8px] font-bold uppercase tracking-[0.15em] text-slate-400">Source-reported signal</p>
          <h3 className="mt-1 text-[13px] font-semibold text-slate-900">{title}</h3>
        </div>
        <StatusPill status={status} />
      </div>
      <p className="mt-1.5 text-[10px] leading-4 text-slate-500">{description}</p>
      {metrics ? (
        <dl className="mt-3 grid grid-cols-2 gap-2">
          {metrics.map((metric) => (
            <div key={metric.label} className="min-w-0 rounded-lg bg-slate-50 p-2.5">
              <dt className="text-[8px] font-bold uppercase tracking-[0.1em] text-slate-400">{metric.label}</dt>
              <dd className="mt-1 break-words text-[17px] font-semibold tabular-nums text-slate-950">{metric.value}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="mt-3 rounded-lg border border-dashed border-slate-200 bg-slate-50 p-3 text-[10px] leading-4 text-slate-600">
          {source?.limitation_message || emptyMessage || sourceStatusDescription(status)}
        </p>
      )}
      {source?.limitation_message && metrics ? (
        <details className="mt-2 text-[9px] text-slate-500">
          <summary className="cursor-pointer font-semibold text-slate-600">Source limitation details</summary>
          <p className="mt-1 rounded-lg bg-slate-50 p-2 leading-4 text-slate-600">{source.limitation_message}</p>
        </details>
      ) : null}
      {href ? (
        <Link href={href} className="mt-auto inline-flex items-center gap-1 pt-3 text-[10px] font-semibold text-blue-700 hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2">
          {linkLabel || "Open owning domain"} <span aria-hidden="true">→</span>
        </Link>
      ) : null}
    </article>
  );
}

function SnapshotIntegritySummary({
  claims,
  workspaceId,
}: {
  claims: DashboardOverviewProjection["data"]["claims_verification"];
  workspaceId: number;
}) {
  if (!claims) {
    return (
      <article className="rounded-xl border border-slate-200 bg-white p-4">
        <h3 className="text-sm font-semibold text-slate-900">Snapshot integrity coverage</h3>
        <p className="mt-2 text-[10px] leading-5 text-slate-500">Not reported. Claim Operations and TVS did not return a current-version sample.</p>
      </article>
    );
  }

  if (claims.snapshot_projection_status === "unavailable") {
    return (
      <article className="rounded-xl border border-amber-200 bg-white p-4">
        <h3 className="text-sm font-semibold text-slate-900">Snapshot integrity assessment unavailable</h3>
        <p className="mt-2 text-[10px] leading-5 text-amber-800">The canonical snapshot projection could not be read. Snapshot presence and TVS verification were not assessed and are not classified as missing.</p>
      </article>
    );
  }

  if (claims.snapshot_projection_status === "not_required") {
    return (
      <article className="rounded-xl border border-slate-200 bg-white p-4">
        <h3 className="text-sm font-semibold text-slate-900">Snapshot integrity coverage</h3>
        <p className="mt-2 text-[10px] leading-5 text-slate-500">No current logical claim versions required a snapshot projection read.</p>
      </article>
    );
  }

  const matched = claims.claims.filter((claim) => claim.snapshot_status === "available").length;
  const withoutCurrentHash = claims.claims.filter((claim) => claim.snapshot_status === "no_current_hash_match").length;
  const sampleCount = claims.claims.length;

  return (
    <article className="rounded-xl border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">Snapshot integrity coverage</h3>
          <p className="mt-1 text-[10px] leading-4 text-slate-500">Aggregate sample coverage only. Individual claim records and provenance remain in Claim Operations.</p>
        </div>
        <span className="rounded-md border border-amber-200 bg-amber-50 px-2 py-1 font-mono text-[9px] font-semibold text-amber-800">{countLabel(withoutCurrentHash)} without current hash match</span>
      </div>
      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        <div className="rounded-lg bg-slate-50 p-3">
          <p className="text-[8px] font-bold uppercase tracking-[0.12em] text-slate-400">Hash matched in sample</p>
          <p className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{countLabel(matched)} / {countLabel(sampleCount)}</p>
        </div>
        <div className="rounded-lg bg-slate-50 p-3">
          <p className="text-[8px] font-bold uppercase tracking-[0.12em] text-slate-400">Current logical claims</p>
          <p className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{countLabel(claims.total_logical_claims)}</p>
        </div>
      </div>
      <p className="mt-3 text-[9px] leading-4 text-slate-500">
        {claims.has_more
          ? `This is a bounded sample of ${countLabel(claims.page_limit)} current versions; it does not represent full-workspace snapshot coverage.`
          : `The source returned ${countLabel(sampleCount)} of ${countLabel(claims.total_logical_claims)} current logical versions. No current hash match does not establish that historical or legacy snapshots are absent.`}
      </p>
      <Link href={`/workspace/${workspaceId}/dashboard/claims-verification-oversight`} className="mt-3 inline-flex text-[10px] font-semibold text-blue-700 hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2">Review claim portfolio oversight →</Link>
    </article>
  );
}

function LoadingPanel({ slow }: { slow: boolean }) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6" role="status" aria-live="polite" aria-atomic="true" aria-busy="true">
      <div className="flex items-center gap-3">
        <span aria-hidden="true" className="h-2.5 w-2.5 animate-pulse rounded-full bg-blue-600" />
        <div>
          <h2 className="text-sm font-semibold text-slate-900">Retrieving workspace intelligence</h2>
          <p className="mt-1 text-xs text-slate-500">Reading the authorized Dashboard projection and canonical source summaries.</p>
        </div>
      </div>
      <div className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((item) => <div key={item} className="h-24 animate-pulse rounded-lg bg-slate-100" />)}
      </div>
      {slow ? (
        <div className="mt-5 rounded-lg border border-amber-200 bg-amber-50 p-3">
          <p className="text-xs font-semibold text-amber-900">The source request is taking longer than expected.</p>
          <p className="mt-1 text-xs leading-5 text-amber-800">No metrics have been substituted. The page is still waiting for the authorized API response.</p>
        </div>
      ) : null}
    </section>
  );
}

export default function InstitutionalOverviewClient({ workspaceId }: Props) {
  const { timezone, locale, dateFormat } = useWorkspaceTime();
  const [projection, setProjection] = useState<DashboardOverviewProjection | null>(null);
  const [loading, setLoading] = useState(true);
  const [slowRequest, setSlowRequest] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestSequence = useRef(0);
  const activeRequest = useRef<AbortController | null>(null);

  const loadOverview = useCallback(async () => {
    activeRequest.current?.abort();
    const controller = new AbortController();
    activeRequest.current = controller;
    const requestId = ++requestSequence.current;
    setLoading(true);
    setSlowRequest(false);
    setError(null);

    const slowTimer = window.setTimeout(() => {
      if (requestId === requestSequence.current && !controller.signal.aborted) {
        setSlowRequest(true);
      }
    }, 12000);

    try {
      const result = await getDashboardV2InstitutionalOverview(workspaceId, controller.signal);
      if (
        result.workspace_id !== workspaceId ||
        result.reporting_scope.workspace_id !== workspaceId
      ) {
        throw new Error("The returned workspace scope did not match the requested workspace.");
      }
      if (requestId === requestSequence.current && !controller.signal.aborted) {
        setProjection(result);
      }
    } catch {
      if (requestId === requestSequence.current && !controller.signal.aborted) {
        setError("The authorized overview request could not be completed. Check workspace access and the API service, then retry.");
      }
    } finally {
      window.clearTimeout(slowTimer);
      if (requestId === requestSequence.current) {
        setLoading(false);
        setSlowRequest(false);
      }
      if (activeRequest.current === controller) {
        activeRequest.current = null;
      }
    }
  }, [workspaceId]);

  useEffect(() => {
    let active = true;
    const frame = window.requestAnimationFrame(() => {
      if (active) void loadOverview();
    });
    return () => {
      active = false;
      window.cancelAnimationFrame(frame);
      requestSequence.current += 1;
      activeRequest.current?.abort();
      activeRequest.current = null;
    };
  }, [loadOverview]);

  const evidence = projection?.data.evidence_registry ?? null;
  const claims = projection?.data.claims_verification ?? null;
  const snapshotProjectionUnavailable = claims?.snapshot_projection_status === "unavailable";
  const sampleAvailableSnapshots =
    claims && !snapshotProjectionUnavailable
      ? claims.claims.filter((item) => item.snapshot_status === "available").length
      : null;
  const sampleMissingSnapshots =
    claims && !snapshotProjectionUnavailable
      ? claims.claims.filter((item) => item.snapshot_status === "no_current_hash_match").length
      : null;
  const sourceForDomain = (domain: DashboardUpstreamDomain) =>
    projection?.sources.find((item) => item.domain === domain);
  const trustSummary = projection?.data.trust_intelligence ?? null;
  const administration = projection?.data.administration ?? null;
  const governanceSummary = administration?.data_governance ?? null;

  const availableSourceCount = projection?.sources.filter((source) => source.status === "available").length ?? null;
  const partialSourceCount = projection?.sources.filter((source) => source.status === "partial").length ?? null;
  const sourcesNotReported = projection?.sources.filter((source) => source.status === "not_reported").length ?? null;
  const otherSourceCount = projection
    ? projection.sources.filter((source) =>
        source.status === "stale"
        || source.status === "unavailable"
        || source.status === "not_authorized"
        || source.status === "not_applicable"
      ).length
    : null;
  const otherSourceBreakdown = projection
    ? [
        `Stale ${countLabel(projection.sources.filter((source) => source.status === "stale").length)}`,
        `Unavailable ${countLabel(projection.sources.filter((source) => source.status === "unavailable").length)}`,
        `Not authorized ${countLabel(projection.sources.filter((source) => source.status === "not_authorized").length)}`,
        `Not applicable ${countLabel(projection.sources.filter((source) => source.status === "not_applicable").length)}`,
      ].join(" · ")
    : "Stale, unavailable, restricted and not applicable states";

  const marketActivity = projection?.data.market_environment ?? null;
  const acquisition = projection?.data.evidence_acquisition ?? null;
  const claimSample = claims?.claims ?? null;
  const claimSampleMatched = claimSample?.filter((claim) => claim.snapshot_status === "available").length ?? null;
  const claimSampleWithoutMatch = claimSample?.filter((claim) => claim.snapshot_status === "no_current_hash_match").length ?? null;
  const claimSampleUnavailable = claimSample?.filter((claim) => claim.snapshot_status === "unavailable").length ?? null;
  const governance = governanceSummary;

  return (
    <>
      <a
        href="#overview-main"
        className="sr-only z-50 rounded-md bg-white px-3 py-2 text-sm font-semibold text-blue-800 shadow focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
      >
        Skip to main content
      </a>
      <Navbar />
      <main id="overview-main" tabIndex={-1} className="min-h-screen scroll-mt-4 bg-slate-50">
        <div className="mx-auto w-full max-w-[1680px] px-4 py-5 sm:px-6 lg:px-8">
          <header className="overflow-hidden rounded-2xl bg-slate-950 text-white shadow-[0_16px_40px_rgba(15,23,42,0.12)]">
            <div className="grid gap-5 px-5 py-5 sm:px-7 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end lg:px-9 lg:py-7">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded border border-white/20 bg-white/10 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.18em] text-slate-200">Trading Truth Layer</span>
                  <span className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">Institutional intelligence</span>
                </div>
                <h1 className="mt-4 text-2xl font-semibold tracking-tight sm:text-3xl lg:text-[34px]">Institutional Overview</h1>
                <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">
                  A workspace-scoped view of evidence, claims, verification and institutional source coverage. Each result remains attributed to its canonical owner.
                </p>
                <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-[9px] font-medium uppercase tracking-[0.13em] text-slate-400">
                  <span>Workspace / {workspaceId}</span>
                  <span>Read-only oversight</span>
                  {projection ? <span>Source domains / {countLabel(projection.sources.length)}</span> : null}
                  {projection ? <span>Generated / {dateLabel(projection.generated_at, timezone, locale, dateFormat)}</span> : <span>Projection / Awaiting source response</span>}
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-3 lg:justify-end">
                <div className="rounded-lg border border-white/15 bg-white/5 px-3 py-2">
                  <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Access mode</p>
                  <p className="mt-1 text-xs font-semibold text-slate-100">Read only</p>
                </div>
                <button
                  type="button"
                  onClick={() => void loadOverview()}
                  disabled={loading}
                  aria-busy={loading}
                  aria-describedby="overview-refresh-status"
                  aria-label={loading ? "Refreshing institutional overview" : "Refresh institutional overview"}
                  className="inline-flex min-h-10 items-center justify-center rounded-lg border border-blue-300/30 bg-blue-500 px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-950 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {loading ? "Refreshing..." : "Refresh overview"}
                </button>
                <span id="overview-refresh-status" className="sr-only" role="status" aria-live="polite" aria-atomic="true">
                  {loading
                    ? projection
                      ? "Refreshing the institutional overview. The last successful projection remains visible."
                      : "Loading the institutional overview."
                    : error
                      ? "The institutional overview refresh failed."
                      : ""}
                </span>
              </div>
            </div>
            <div className="grid grid-cols-2 border-t border-white/10 bg-white/[0.035] sm:grid-cols-4">
              <div className="border-r border-white/10 px-5 py-3 sm:px-7">
                <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Available sources</p>
                <p className="mt-1 text-lg font-semibold tabular-nums text-white">{availableSourceCount === null ? "Not reported" : countLabel(availableSourceCount)}</p>
              </div>
              <div className="border-r border-white/10 px-5 py-3 sm:px-7">
                <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Partial sources</p>
                <p className="mt-1 text-lg font-semibold tabular-nums text-white">{partialSourceCount === null ? "Not reported" : countLabel(partialSourceCount)}</p>
              </div>
              <div className="border-r border-white/10 px-5 py-3 sm:px-7">
                <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Not reported</p>
                <p className="mt-1 text-lg font-semibold tabular-nums text-white">{sourcesNotReported === null ? "Not reported" : countLabel(sourcesNotReported)}</p>
              </div>
              <div className="px-5 py-3 sm:px-7">
                <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Other source states</p>
                <p className="mt-1 text-lg font-semibold tabular-nums text-white">{otherSourceCount === null ? "Not reported" : countLabel(otherSourceCount)}</p>
                <p className="mt-1 text-[8px] leading-3 text-slate-400">{otherSourceBreakdown}</p>
              </div>
            </div>
          </header>

          {projection ? (
            <nav
              aria-label="Institutional overview sections"
              className="mt-3 flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2.5"
            >
            <span className="mr-1 text-[9px] font-bold uppercase tracking-[0.14em] text-slate-400">Jump to</span>
            {[
              ["overview-at-a-glance", "At a glance"],
              ["overview-eight-domain-summary", "Eight domains"],
              ["overview-domain-coverage", "Source coverage"],
              ["overview-oversight", "Oversight"],
              ["overview-record-attention", "Snapshot integrity"],
              ["overview-reporting-boundaries", "Reporting boundaries"],
            ].map(([target, label]) => (
              <a
                key={target}
                href={`#${target}`}
                className="rounded-md px-2 py-1 text-[10px] font-semibold text-slate-600 transition hover:bg-slate-100 hover:text-blue-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
              >
                {label}
              </a>
            ))}
            </nav>
          ) : null}

          {error ? (
            <section className="mt-4 rounded-xl border border-rose-200 bg-white p-5 shadow-sm" role="alert">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                  <p className="text-[10px] font-bold uppercase tracking-[0.16em] text-rose-700">Data retrieval issue</p>
                  <h2 className="mt-1 text-sm font-semibold text-slate-950">The institutional projection could not be refreshed</h2>
                  <p className="mt-2 max-w-3xl text-xs leading-5 text-slate-600">
                    {error}
                    {projection ? " The last successfully retrieved projection remains visible; its generated timestamp has not changed." : ""}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => void loadOverview()}
                  disabled={loading}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Retry request
                </button>
              </div>
            </section>
          ) : null}

          {loading && !projection ? <div className="mt-4"><LoadingPanel slow={slowRequest} /></div> : null}

          {projection ? (
            <div id="overview-projection-content" aria-busy={loading} aria-describedby="overview-refresh-status">
              <section id="overview-at-a-glance" aria-label="Workspace at a glance" className="mt-5 scroll-mt-24">
                <SectionHeading
                  eyebrow="Workspace at a glance"
                  title="Current operating scope"
                  detail="Canonical headline counts and bounded snapshot coverage for this workspace. Missing values remain visible rather than being treated as zero."
                />
                <div className="grid auto-rows-fr items-stretch gap-3 sm:grid-cols-2 xl:grid-cols-4">
                  <MetricCard
                    index="01"
                    label="Registered evidence"
                    value={evidence ? countLabel(evidence.total_records) : "Not reported"}
                    detail="Canonical Evidence Registry records"
                    accent="blue"
                  />
                  <MetricCard
                    index="02"
                    label="Current logical claims"
                    value={claims ? countLabel(claims.total_logical_claims) : "Not reported"}
                    detail="Current logical UCS claim versions"
                    accent="teal"
                  />
                  <MetricCard
                    index="03"
                    label="Current versions sampled"
                    value={claims ? countLabel(claims.claims.length) : "Not reported"}
                    detail={claims ? `Bounded sample; source page limit ${countLabel(claims.page_limit)}` : "No bounded claim portfolio returned"}
                    accent="violet"
                  />
                  <MetricCard
                    index="04"
                    label="Snapshots in sample"
                    value={
                      snapshotProjectionUnavailable
                        ? "Unavailable"
                        : claims?.snapshot_projection_status === "not_required"
                          ? "Not required"
                          : sampleAvailableSnapshots === null
                            ? "Not reported"
                            : `${countLabel(sampleAvailableSnapshots)} / ${countLabel(claims?.claims.length ?? 0)}`
                    }
                    detail={
                      snapshotProjectionUnavailable
                        ? "Snapshot presence and TVS verification were not assessed because the canonical read failed"
                        : claims?.snapshot_projection_status === "not_required"
                          ? "No current claim versions required a snapshot query"
                          : sampleMissingSnapshots === null
                            ? "No snapshot sample returned"
                            : `${countLabel(sampleMissingSnapshots)} current-version rows have no current hash-matched snapshot projection`
                    }
                    accent="slate"
                  />
                </div>
              </section>

              <section id="overview-eight-domain-summary" aria-label="All eight TTL domains at a glance" className="mt-6 scroll-mt-24">
                <SectionHeading
                  eyebrow="Eight-domain institutional summary"
                  title="All TTL domains at a glance"
                  detail="Canonical workspace summaries across all eight TTL domains. Unconnected or unavailable sources remain explicitly reported; no substitute metrics are inferred."
                />
                <div className="grid auto-rows-fr items-stretch gap-3 sm:grid-cols-2 xl:grid-cols-4">
                  <DomainAtGlanceCard
                    title="Evidence Acquisition"
                    source={sourceForDomain("evidence_acquisition")}
                    href={`/workspace/${workspaceId}/evidence-acquisition`}
                    metrics={[
                      { label: "Configured connections", value: countLabel(projection.data.evidence_acquisition?.configured_connections) },
                      { label: "Connected connections", value: countLabel(projection.data.evidence_acquisition?.connected_connections) },
                    ]}
                  />
                  <DomainAtGlanceCard
                    title="Evidence Registry"
                    source={sourceForDomain("evidence_registry")}
                    href={`/workspace/${workspaceId}/evidence-explorer`}
                    metrics={[
                      { label: "Registered evidence", value: countLabel(projection.data.evidence_registry?.total_records) },
                      { label: "Provider labels", value: countLabel(projection.data.evidence_registry ? Object.keys(projection.data.evidence_registry.provider_counts).length : null) },
                    ]}
                  />
                  <DomainAtGlanceCard
                    title="Claim Operations & TVS"
                    source={sourceForDomain("claim_operations_tvs")}
                    href={`/workspace/${workspaceId}/claim-operations`}
                    metrics={[
                      { label: "Current logical claims", value: countLabel(claims?.total_logical_claims) },
                      { label: "Snapshot read", value: claims ? humanize(claims.snapshot_projection_status) : "Not reported" },
                    ]}
                  />
                  <DomainAtGlanceCard
                    title="Trust Intelligence"
                    source={sourceForDomain("trust_intelligence")}
                    href={`/workspace/${workspaceId}/dashboard/trust-intelligence-assessment`}
                    metrics={[
                      { label: "Canonical current state", value: trustSummary?.state.current || "Not reported" },
                      { label: "Temporal determination", value: trustSummary?.temporal_determination_state || "Not reported" },
                    ]}
                  />
                  <DomainAtGlanceCard
                    title="Institutional Investigation Centre"
                    source={sourceForDomain("institutional_investigation_centre")}
                    href={`/workspace/${workspaceId}/institutional-investigation-v2`}
                    metrics={[]}
                  />
                  <DomainAtGlanceCard
                    title="Market Environment"
                    source={sourceForDomain("market_environment")}
                    href={`/workspace/${workspaceId}/market-environment`}
                    metrics={[
                      { label: "Workspace runs", value: countLabel(projection.data.market_environment?.total_runs) },
                      { label: "Last successful run", value: dateLabel(projection.data.market_environment?.last_success_at, timezone, locale, dateFormat) },
                    ]}
                  />
                  <DomainAtGlanceCard
                    title="Public Trust Layer"
                    source={sourceForDomain("public_trust_layer")}
                    href={`/workspace/${workspaceId}/public-trust-layer`}
                    metrics={[]}
                  />
                  <DomainAtGlanceCard
                    title="Administration"
                    source={sourceForDomain("administration")}
                    href={`/workspace/${workspaceId}/administration`}
                    metrics={[
                      { label: "Classification coverage", value: governanceSummary ? `${governanceSummary.coverage_percentage}%` : "Not reported" },
                      { label: "Unclassified families", value: countLabel(governanceSummary?.unclassified_record_families) },
                    ]}
                  />
                </div>
              </section>

              <section id="overview-domain-coverage" aria-label="Eight-domain operating map" className="mt-6 scroll-mt-24">
                <SectionHeading
                  eyebrow="Eight-domain operating map"
                  title="Institutional source coverage"
                  detail="Source availability is independent of institutional outcome. An available response does not imply that the underlying domain result is positive or complete."
                />
                <div className="grid auto-rows-fr items-stretch gap-3 md:grid-cols-2 xl:grid-cols-4">
                  {projection.sources.map((source) => <SourceCard key={source.domain} source={source} timezone={timezone} locale={locale} dateFormat={dateFormat} />)}
                </div>
              </section>

              <section id="overview-oversight" aria-label="Source-reported operating signals" className="mt-6 scroll-mt-24">
                <SectionHeading
                  eyebrow="Source-reported operating signals"
                  title="Operational attention and institutional follow-up"
                  detail="These are explicit measures returned by the owning domains. They are not a synthetic priority score, a cross-domain risk classification, or a claim that every item requires intervention."
                />
                <div className="grid auto-rows-fr items-stretch gap-3 md:grid-cols-2 xl:grid-cols-3">
                  <SourceSignalCard
                    title="Provider connections"
                    source={sourceForDomain("evidence_acquisition")}
                    description="Application-runtime provider definitions and workspace connection counts. Connection-record timestamps are not provider synchronization or observation times."
                    metrics={acquisition ? [
                      { label: "Provider definitions", value: countLabel(acquisition.provider_definitions) },
                      { label: "Configured", value: countLabel(acquisition.configured_connections) },
                      { label: "Connected", value: countLabel(acquisition.connected_connections) },
                      { label: "Healthy", value: countLabel(acquisition.healthy_connections) },
                      { label: "Verified", value: countLabel(acquisition.verified_connections) },
                    ] : null}
                    emptyMessage="Evidence Acquisition has not returned a reportable connection summary."
                    href={`/workspace/${workspaceId}/evidence-acquisition`}
                    linkLabel="Open Evidence Acquisition"
                  />
                  <SourceSignalCard
                    title="Workspace acquisition runs"
                    source={sourceForDomain("market_environment")}
                    description="Recorded Market Environment workspace collection activity. Failed and pending counts are source-reported run states, not a global market-data freshness assessment."
                    metrics={marketActivity ? [
                      { label: "Total runs", value: countLabel(marketActivity.total_runs) },
                      { label: "Succeeded", value: countLabel(marketActivity.succeeded_runs) },
                      { label: "Failed", value: countLabel(marketActivity.failed_runs) },
                      { label: "Pending", value: countLabel(marketActivity.pending_runs) },
                    ] : null}
                    emptyMessage="Market Environment has not returned a reportable workspace acquisition summary."
                    href={`/workspace/${workspaceId}/dashboard/market-environment-context`}
                    linkLabel="Open Market Environment Context"
                  />
                  <SourceSignalCard
                    title="Current-version snapshot sample"
                    source={sourceForDomain("claim_operations_tvs")}
                    description="Bounded current-claim sample only. A row without a current hash match does not establish that historical or legacy snapshots are absent."
                    metrics={claims && claims.snapshot_projection_status !== "unavailable" ? [
                      { label: "Current logical claims", value: countLabel(claims.total_logical_claims) },
                      { label: "Sample returned", value: `${countLabel(claimSample?.length)} / ${countLabel(claims.page_limit)}` },
                      { label: "Hash matched in sample", value: countLabel(claimSampleMatched) },
                      { label: "No current hash match", value: countLabel(claimSampleWithoutMatch) },
                      { label: "Snapshot unavailable rows", value: countLabel(claimSampleUnavailable) },
                    ] : null}
                    emptyMessage={claims?.snapshot_projection_status === "unavailable"
                      ? "The canonical snapshot/TVS projection could not be read. Snapshot presence and verification were not assessed."
                      : "Claim Operations has not returned a reportable current-version sample."}
                    href={`/workspace/${workspaceId}/dashboard/claims-verification-oversight`}
                    linkLabel="Open Claims and Verification Oversight"
                  />
                  <SourceSignalCard
                    title="Data Governance coverage"
                    source={sourceForDomain("administration")}
                    description="Workspace classification coverage and explicitly reported assignment exceptions from the authorized Data Governance summary."
                    metrics={governance ? [
                      { label: "Coverage", value: `${governance.coverage_percentage}%` },
                      { label: "Eligible families", value: countLabel(governance.eligible_record_families) },
                      { label: "Unclassified families", value: countLabel(governance.unclassified_record_families) },
                      { label: "Outside effective window", value: countLabel(governance.assignments_outside_effective_window) },
                      { label: "No active catalogue entry", value: countLabel(governance.assignments_without_active_catalogue_entry) },
                    ] : null}
                    emptyMessage="Administration has not returned an authorized Data Governance summary."
                    href={`/workspace/${workspaceId}/administration`}
                    linkLabel="Open Administration"
                  />
                  <article className="min-w-0 h-full self-stretch flex flex-col rounded-xl border border-slate-200 bg-white p-4">
                    <p className="text-[8px] font-bold uppercase tracking-[0.15em] text-slate-400">Purpose-bound source</p>
                    <h3 className="mt-1 text-[13px] font-semibold text-slate-900">Investigation and accountable actions</h3>
                    <p className="mt-2 text-[10px] leading-5 text-slate-600">
                      Case and action counts are intentionally read in the dedicated Investigation and Action Oversight module, which enforces the current principal, an already-applied workspace access purpose and case-level read authorization. This landing page does not infer or duplicate that portfolio.
                    </p>
                    <Link href={`/workspace/${workspaceId}/dashboard/investigation-action-oversight`} className="mt-auto inline-flex items-center gap-1 pt-3 text-[10px] font-semibold text-blue-700 hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2">
                      Open Investigation and Action Oversight <span aria-hidden="true">→</span>
                    </Link>
                  </article>
                  <article className="min-w-0 h-full self-stretch flex flex-col rounded-xl border border-slate-200 bg-white p-4">
                    <p className="text-[8px] font-bold uppercase tracking-[0.15em] text-slate-400">Institutional source boundary</p>
                    <h3 className="mt-1 text-[13px] font-semibold text-slate-900">Public Trust Layer</h3>
                    <p className="mt-2 text-[10px] leading-5 text-slate-600">
                      A workspace-wide Public Trust Layer summary is not connected to this projection. Public disclosures and verification records remain in the owning Public Trust Layer domain; no publication or verification state is inferred here.
                    </p>
                    <Link href={`/workspace/${workspaceId}/public-trust-layer`} className="mt-auto inline-flex items-center gap-1 pt-3 text-[10px] font-semibold text-blue-700 hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2">
                      Open Public Trust Layer <span aria-hidden="true">→</span>
                    </Link>
                  </article>
                </div>
              </section>

              <section id="overview-record-attention" aria-label="Snapshot integrity overview" className="mt-6 scroll-mt-24">
                <SectionHeading
                  eyebrow="Record integrity signal"
                  title="Snapshot integrity coverage"
                  detail="Aggregate sample coverage only. Individual claim names, versions and provenance are available from Claims & Verification Oversight and Claim Operations."
                />
                <SnapshotIntegritySummary claims={claims} workspaceId={workspaceId} />
              </section>

              {projection.limitations.length > 0 ? (
                <section id="overview-reporting-boundaries" aria-label="Reporting boundaries" className="mt-6 scroll-mt-24 rounded-xl border border-amber-200 bg-amber-50/80 p-4">
                  <SectionHeading
                    eyebrow="Reporting boundaries"
                    title="Projection limitations"
                    detail="Consider these source limitations before interpreting the overview."
                  />
                  <ul className="grid items-start gap-2 sm:grid-cols-2">
                    {projection.limitations.map((limitation, index) => (
                      <li key={`${index}:${limitation}`} className="self-start rounded-lg border border-amber-100 bg-white/70 p-2.5 text-[10px] leading-4 text-amber-950">{limitation}</li>
                    ))}
                  </ul>
                </section>
              ) : null}

              <footer className="mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-3 text-[9px] text-slate-400">
                <span>Projection / {projection.projection_id}</span>
                <span>Generated / {dateLabel(projection.generated_at, timezone, locale, dateFormat)}. Source timestamps retain their own meaning.</span>
              </footer>
            </div>
          ) : null}

          <nav aria-label="Institutional overview modules" className="mt-6 border-t border-slate-200 pt-5">
            <SectionHeading
              eyebrow="Institutional modules"
              title="Continue to domain oversight"
              detail="Each module presents the detailed authorized outputs owned by its respective TTL domain."
            />
            <div className="grid items-start gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {DASHBOARD_LINKS.map((item) => (
                <Link
                  key={item.href}
                  href={`/workspace/${workspaceId}/dashboard/${item.href}`}
                  className="group flex min-w-0 items-center gap-3 self-start rounded-xl border border-slate-200 bg-white p-3.5 transition hover:-translate-y-0.5 hover:border-blue-300 hover:shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
                >
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 font-mono text-[10px] font-bold text-slate-600 transition group-hover:bg-blue-50 group-hover:text-blue-700">{item.code}</span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-[11px] font-semibold text-slate-800">{item.label}</span>
                    <span className="mt-0.5 block text-[9px] text-slate-400">Open module</span>
                  </span>
                  <span aria-hidden="true" className="text-sm text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-blue-600">-&gt;</span>
                </Link>
              ))}
            </div>
          </nav>
        </div>
      </main>
    </>
  );
}