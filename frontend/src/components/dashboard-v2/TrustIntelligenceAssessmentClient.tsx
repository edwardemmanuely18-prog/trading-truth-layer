"use client";

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowUpRight, RefreshCw, ShieldCheck } from "lucide-react";
import Navbar from "@/components/Navbar";
import { useWorkspaceTime } from "@/components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "@/lib/workspace-time";
import {
  getDashboardV2TrustIntelligenceAssessment,
  type DashboardOverviewSource,
  type DashboardTrustIntelligenceAssessmentResponse,
  type DashboardTrustIntelligenceSubdomainSummary,
} from "@/lib/dashboard-v2-api";

type RecordValue = Record<string, unknown>;

type SubdomainDefinition = {
  key: string;
  name: string;
  owner: "TRUST_INTELLIGENCE" | "TEMPORAL_TRUST";
  description: string;
};

const SUBDOMAINS: SubdomainDefinition[] = [
  {
    key: "cross-pillar-state",
    name: "Cross-Pillar State",
    owner: "TRUST_INTELLIGENCE",
    description: "The governed cross-pillar institutional state across the eleven lower pillars.",
  },
  {
    key: "institutional-state",
    name: "Institutional Trust State",
    owner: "TRUST_INTELLIGENCE",
    description: "The canonical institutional determination, its state basis and separate confidence/readiness dimensions.",
  },
  {
    key: "composition-drivers",
    name: "Composition & Drivers",
    owner: "TRUST_INTELLIGENCE",
    description: "The structural composition, posture layers and source-reported supporting or countervailing drivers.",
  },
  {
    key: "coverage-confidence-readiness",
    name: "Coverage, Confidence & Readiness",
    owner: "TRUST_INTELLIGENCE",
    description: "Coverage, confidence dimensions, institutional readiness and dependency health as separate determinations.",
  },
  {
    key: "stability-trend",
    name: "Stability & Trend",
    owner: "TRUST_INTELLIGENCE",
    description: "Canonical stability and trend, including only source-established prior/current comparisons.",
  },
  {
    key: "material-change",
    name: "Material Change & Trust Events",
    owner: "TRUST_INTELLIGENCE",
    description: "Material observations and trust events reported by the canonical Trust Intelligence and Temporal Trust sources.",
  },
  {
    key: "revalidation",
    name: "Revalidation",
    owner: "TEMPORAL_TRUST",
    description: "Temporal Trust-owned revalidation status, triggers and minimum scope; it is not synthesized by Dashboard.",
  },
  {
    key: "decision-context",
    name: "Decision Context",
    owner: "TRUST_INTELLIGENCE",
    description: "Canonical determination context, diligence delta and institutional-use boundaries.",
  },
];

const PILLARS = [
  "IDENTITY",
  "INFRASTRUCTURE",
  "FINANCIAL",
  "TRADING",
  "RISK",
  "GOVERNANCE",
  "DUE_DILIGENCE",
  "TRANSPARENCY",
  "INTEGRITY",
  "COMPLIANCE",
  "REPUTATION",
] as const;

function asRecord(value: unknown): RecordValue {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? value as RecordValue
    : {};
}

function firstPresent(...values: unknown[]): unknown {
  return values.find((value) => value !== null && value !== undefined && value !== "");
}

const DISPLAY_ACRONYMS: Record<string, string> = {
  ti: "Trust Intelligence",
  tvs: "TVS",
  das: "DAS",
  tps: "TPS",
  ucs: "UCS",
  api: "API",
};

function humanize(value: string): string {
  const normalized = value
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[_-]+/g, " ")
    .replace(/\bTI\s+Elite(?:\s+V2)?\b/gi, "Trust Intelligence")
    .replace(/\bTI\s*0[1-8]\b/gi, "")
    .replace(/\bV2\b/gi, "")
    .replace(/\s+/g, " ")
    .trim();

  return normalized.split(" ").map((token) => {
    const match = token.match(/^([^A-Za-z0-9]*)([A-Za-z0-9/]+)([^A-Za-z0-9]*)$/);
    if (!match) return token;

    const [, prefix, core, suffix] = match;
    const acronym = DISPLAY_ACRONYMS[core.toLowerCase()];
    const normalizedCore = acronym
      ?? (/^[A-Z0-9]{2,}$/.test(core) ? `${core[0]}${core.slice(1).toLowerCase()}` : core);

    return `${prefix}${normalizedCore}${suffix}`;
  }).join(" ");
}

function displayValue(value: unknown, fallback = "Not reported"): string {
  if (value === null || value === undefined || value === "") return fallback;
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") {
    return Number.isFinite(value) ? new Intl.NumberFormat().format(value) : fallback;
  }
  if (typeof value === "string") return humanize(value);
  return fallback;
}

function formatDate(
  value: unknown,
  timezone: string,
  locale: string,
  dateFormat: string,
): string {
  if (typeof value !== "string" || !value.trim()) return "Not reported";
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

function statusLabel(status: DashboardTrustIntelligenceSubdomainSummary["status"]): string {
  switch (status) {
    case "available": return "Available";
    case "partial": return "Partial";
    case "not_established": return "Not established";
    case "not_materialized": return "Not materialized";
    case "commercially_restricted": return "Commercially restricted";
    case "unavailable": return "Unavailable";
    default: return "Not reported";
  }
}

function statusTone(status: string | undefined): string {
  switch (status) {
    case "available":
      return "border-emerald-200 bg-emerald-50 text-emerald-800";
    case "partial":
      return "border-amber-200 bg-amber-50 text-amber-900";
    case "not_established":
      return "border-slate-200 bg-slate-100 text-slate-700";
    case "not_materialized":
      return "border-amber-200 bg-amber-50 text-amber-900";
    case "commercially_restricted":
      return "border-violet-200 bg-violet-50 text-violet-800";
    case "unavailable":
    case "not_authorized":
      return "border-rose-200 bg-rose-50 text-rose-800";
    default:
      return "border-slate-200 bg-white text-slate-600";
  }
}

function sourceTone(status: DashboardOverviewSource["status"] | undefined): string {
  return statusTone(status);
}

function sourceStatusLabel(status: DashboardOverviewSource["status"]): string {
  switch (status) {
    case "available": return "Available source";
    case "partial": return "Partial source";
    case "stale": return "Stale source";
    case "unavailable": return "Unavailable source";
    case "not_authorized": return "Access restricted";
    case "not_applicable": return "Not applicable";
    default: return "Not reported";
  }
}

function SectionHeading({
  eyebrow,
  title,
  detail,
  action,
}: {
  eyebrow: string;
  title: string;
  detail: string;
  action?: ReactNode;
}) {
  return (
    <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
      <div>
        <p className="mb-1 text-[9px] font-bold uppercase tracking-[0.17em] text-slate-400">{eyebrow}</p>
        <h2 className="text-base font-semibold tracking-tight text-slate-950">{title}</h2>
        <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-500">{detail}</p>
      </div>
      {action}
    </div>
  );
}

function MetricCard({
  label,
  value,
  detail,
  loading,
}: {
  label: string;
  value: unknown;
  detail: string;
  loading: boolean;
}) {
  return (
    <article className="min-w-0 border-r border-white/10 px-5 py-3 last:border-r-0 sm:px-7">
      <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">{label}</p>
      <p className="mt-1 break-words text-sm font-semibold text-white">{loading ? "—" : displayValue(value, "Not reported")}</p>
      <p className="mt-1 text-[9px] leading-4 text-slate-400">{detail}</p>
    </article>
  );
}

type CompositeDetail = {
  label: string;
  value: string;
};

/**
 * Some canonical summaries intentionally arrive as a compact string such as:
 * "State: Stable · Current State: Limited · Basis: ...".
 * Preserve the source values but present each labelled item independently.
 * Only parse when every segment follows the explicit "Label: value" contract.
 */
function parseCompositeDetails(value: unknown): CompositeDetail[] | null {
  if (typeof value !== "string") return null;

  const segments = value.split(/\s+·\s+/).map((segment) => segment.trim());
  if (segments.length < 2) return null;

  const parsed: CompositeDetail[] = [];
  for (const segment of segments) {
    const separator = segment.indexOf(":");
    if (separator < 1) return null;

    const label = segment.slice(0, separator).trim();
    const detail = segment.slice(separator + 1).trim();

    if (!label || !detail || label.length > 72) return null;
    parsed.push({ label, value: detail });
  }

  return parsed;
}

/**
 * Shared renderer for multi-value details across subdomain, pillar-adjacent,
 * temporal and provenance cards. Long determination bases occupy a full row.
 */
function StructuredValue({ value }: { value: unknown }) {
  const details = parseCompositeDetails(value);

  if (!details) {
    return <span>{displayValue(value)}</span>;
  }

  const countGroup = details.every((item) => /count$/i.test(item.label));
  const gridColumns = countGroup
    ? "grid-cols-1 sm:grid-cols-2 xl:grid-cols-3"
    : "grid-cols-1 sm:grid-cols-2";

  return (
    <dl className={`grid min-w-0 gap-2 ${gridColumns}`}>
      {details.map((item, index) => {
        const fullWidth = /basis/i.test(item.label) || item.value.length > 100;
        return (
          <div
            key={`${item.label}-${index}`}
            className={`min-w-0 rounded-md border border-slate-100 bg-white px-3 py-2.5 ${
              fullWidth ? "sm:col-span-2 xl:col-span-full" : ""
            }`}
          >
            <dt className="text-[8px] font-bold uppercase tracking-[0.11em] text-slate-400">
              {humanize(item.label)}
            </dt>
            <dd className="mt-1 break-words text-xs font-medium leading-5 text-slate-700">
              {humanize(item.value)}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

function HighlightList({
  summary,
  columns = "two",
}: {
  summary: DashboardTrustIntelligenceSubdomainSummary | undefined;
  columns?: "one" | "two";
}) {
  const rows = summary?.highlights ?? [];
  if (!rows.length) {
    return (
      <p className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-3 text-xs leading-5 text-slate-600">
        {summary?.availability_message
          ? humanize(summary.availability_message)
          : "No compact source summary was reported for this subdomain."}
      </p>
    );
  }

  return (
    <dl className={`grid min-w-0 items-stretch gap-2 ${columns === "one" ? "grid-cols-1" : "grid-cols-1 sm:grid-cols-2"}`}>
      {rows.map((row, index) => (
        <div key={`${row.label}-${index}`} className="h-full min-w-0 rounded-lg border border-slate-200 bg-slate-50/70 px-3 py-3">
          <dt className="text-[9px] font-bold uppercase tracking-[0.11em] text-slate-400">{humanize(row.label)}</dt>
          <dd className="mt-2 min-w-0 break-words text-xs font-semibold leading-5 text-slate-800">
            <StructuredValue value={row.value} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

function SubdomainCard({
  definition,
  summary,
  timezone,
  locale,
  dateFormat,
}: {
  definition: SubdomainDefinition;
  summary: DashboardTrustIntelligenceSubdomainSummary | undefined;
  timezone: string;
  locale: string;
  dateFormat: string;
}) {
  const status = summary?.status ?? "not_reported";
  const ownerLabel = definition.owner === "TEMPORAL_TRUST" ? "Temporal Trust" : null;

  return (
    <article className="flex h-full min-h-[420px] min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-slate-950">{definition.name}</h3>
          {ownerLabel ? <p className="mt-1 text-[9px] font-semibold uppercase tracking-[0.12em] text-indigo-600">{ownerLabel} ownership</p> : null}
        </div>
        <span className={`shrink-0 rounded-md border px-2 py-1 text-[8px] font-bold uppercase tracking-[0.1em] ${statusTone(status)}`}>
          {statusLabel(status)}
        </span>
      </div>
      <p className="mt-3 min-h-12 text-xs leading-5 text-slate-600">{humanize(definition.description)}</p>
      {summary?.summary ? (
        <div className="mt-3 rounded-lg border border-slate-100 bg-white px-3 py-3">
          <p className="mb-2 text-[9px] font-bold uppercase tracking-[0.11em] text-slate-400">Summary</p>
          <div className="text-xs leading-5 text-slate-700">
            <StructuredValue value={summary.summary} />
          </div>
        </div>
      ) : null}
      <div className="mt-4 flex-1 border-t border-slate-100 pt-3">
        <p className="mb-2 text-[9px] font-bold uppercase tracking-[0.13em] text-slate-400">Assessment details</p>
        <HighlightList summary={summary} columns="one" />
      </div>
      {summary?.limitations?.length ? (
        <ul className="mt-3 space-y-1 border-t border-slate-100 pt-3 text-[10px] leading-5 text-amber-800">
          {summary.limitations.slice(0, 2).map((item, index) => <li key={`${index}-${item}`}>{humanize(item)}</li>)}
        </ul>
      ) : null}
      <div className="mt-auto flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
        <span className="text-[9px] text-slate-400">{summary?.generated_at ? `Generated / ${formatDate(summary.generated_at, timezone, locale, dateFormat)}` : "Canonical source summary"}</span>
        {ownerLabel ? <span className="text-[9px] font-semibold text-slate-500">Owner / {ownerLabel}</span> : <span className="text-[9px] text-slate-400">Institutional summary</span>}
      </div>
    </article>
  );
}

function PillarCard({
  name,
  profile,
}: {
  name: string;
  profile: RecordValue;
}) {
  const state = asRecord(profile.state);
  const verification = asRecord(profile.verification);
  const posture = firstPresent(
    state.posture,
    state.pillar_posture,
    state.current,
    state.current_state,
    profile.pillar_posture,
    profile.posture,
  );
  const snapshotFreshness = firstPresent(
    state.snapshot_state,
    profile.snapshot_state,
    profile.freshness_state,
  );
  const lifecycle = firstPresent(
    state.lifecycle,
    profile.lifecycle,
    profile.claim_status,
  );
  const coverageState = firstPresent(
    state.coverage_state,
    profile.coverage_state,
  );
  const dependencyState = firstPresent(
    state.dependency_health,
    profile.dependency_health,
    profile.dependency_state,
  );
  const verificationState = firstPresent(
    verification.state,
    verification.verification_state,
    profile.verification_state,
    profile.claim_verdict,
  );
  const verificationBand = firstPresent(
    verification.band,
    verification.verification_band,
    profile.verification_band,
  );
  const sourceRows: Array<[string, unknown]> = [
    ["Snapshot state", snapshotFreshness],
    ["Claim lifecycle", lifecycle],
    ["Coverage status", coverageState],
    ["Dependency status", dependencyState],
  ].filter(([, value]) => value !== null && value !== undefined && value !== "") as Array<[string, unknown]>;

  return (
    <article className="flex h-full min-h-[250px] min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-900">{humanize(name)}</h3>
        <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[8px] font-semibold uppercase tracking-[0.08em] text-slate-600">
          {displayValue(posture)}
        </span>
      </div>

      <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
        <p className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Pillar posture</p>
        <p className="mt-1 break-words text-sm font-semibold leading-5 text-slate-800">{displayValue(posture)}</p>
      </div>

      <div className="mt-3 flex-1 border-t border-slate-100 pt-3">
        <p className="mb-2 text-[9px] font-bold uppercase tracking-[0.12em] text-slate-400">Source and claim details</p>
        {sourceRows.length ? (
          <dl className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {sourceRows.map(([label, value]) => (
              <div key={label} className="min-w-0 rounded-md bg-slate-50 p-2">
                <dt className="text-[8px] font-bold uppercase tracking-[0.1em] text-slate-400">{label}</dt>
                <dd className="mt-1 break-words text-xs font-medium leading-5 text-slate-700">{displayValue(value)}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="rounded-md bg-slate-50 p-2 text-xs text-slate-500">No source or claim details were supplied.</p>
        )}
      </div>

      {(verificationState !== null && verificationState !== undefined && verificationState !== "") ||
      (verificationBand !== null && verificationBand !== undefined && verificationBand !== "") ? (
        <div className="mt-3 border-t border-slate-100 pt-3">
          <p className="mb-2 text-[9px] font-bold uppercase tracking-[0.1em] text-slate-400">Verification</p>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {verificationState !== null && verificationState !== undefined && verificationState !== "" ? (
              <div className="rounded-md border border-slate-100 bg-slate-50 p-2">
                <p className="text-[8px] font-bold uppercase tracking-[0.1em] text-slate-400">Verification state</p>
                <p className="mt-1 break-words text-xs font-semibold leading-5 text-slate-700">{displayValue(verificationState)}</p>
              </div>
            ) : null}
            {verificationBand !== null && verificationBand !== undefined && verificationBand !== "" ? (
              <div className="rounded-md border border-slate-100 bg-slate-50 p-2">
                <p className="text-[8px] font-bold uppercase tracking-[0.1em] text-slate-400">Verification band</p>
                <p className="mt-1 break-words text-xs font-semibold leading-5 text-slate-700">{displayValue(verificationBand)}</p>
              </div>
            ) : null}
          </div>
        </div>
      ) : null}
    </article>
  );
}

function DetailGrid({ value, empty }: { value: Array<[string, unknown]>; empty: string }) {
  const rows = value.filter(([, item]) => item !== null && item !== undefined && item !== "");
  if (!rows.length) {
    return <p className="rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-[10px] text-slate-500">{empty}</p>;
  }
  return (
    <dl className="grid items-stretch gap-2 sm:grid-cols-2 xl:grid-cols-3">
      {rows.map(([label, item]) => (
        <div key={label} className="h-full min-w-0 rounded-lg border border-slate-100 bg-slate-50/70 p-3">
          <dt className="text-[8px] font-bold uppercase tracking-[0.11em] text-slate-400">{label}</dt>
          <dd className="mt-2 min-w-0 break-words text-xs font-semibold leading-5 text-slate-800">
            <StructuredValue value={item} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

function LoadingPanel({ slow }: { slow: boolean }) {
  return (
    <section className="mt-4 rounded-xl border border-slate-200 bg-white p-6" role="status" aria-live="polite" aria-busy="true">
      <div className="flex items-start gap-3">
        <span className="mt-1 h-2.5 w-2.5 animate-pulse rounded-full bg-blue-600" aria-hidden="true" />
        <div>
          <h2 className="text-sm font-semibold text-slate-900">Retrieving institutional Trust Intelligence assessment</h2>
          <p className="mt-1 text-xs leading-5 text-slate-500">
            Reading the canonical workspace state, eight governed subdomain summaries, eleven pillar states and Temporal Trust overview.
          </p>
          {slow ? <p className="mt-2 text-[10px] font-medium text-amber-800">The canonical source is taking longer than usual. The request remains active.</p> : null}
        </div>
      </div>
      <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((item) => <div key={item} className="h-24 animate-pulse rounded-lg bg-slate-100" />)}
      </div>
      <div className="mt-3 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 8 }, (_, item) => <div key={item} className="h-40 animate-pulse rounded-xl bg-slate-100" />)}
      </div>
    </section>
  );
}

function EmptyAssessment({
  source,
  onRetry,
}: {
  source: DashboardOverviewSource;
  onRetry: () => void;
}) {
  const restricted = source.status === "not_authorized";
  return (
    <section className="mt-4 rounded-xl border border-slate-200 bg-white p-6" role="status">
      <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">Canonical source response</p>
      <h2 className="mt-2 text-base font-semibold text-slate-950">
        {restricted ? "Trust Intelligence access is restricted" : "Assessment data is not currently available"}
      </h2>
      <p className="mt-2 max-w-4xl text-xs leading-5 text-slate-600">
        {source.limitation_message ? humanize(source.limitation_message) : "The owning Trust Intelligence service did not return a reportable assessment projection. Dashboard will not manufacture a trust state, score or pillar posture."}
      </p>
      {!restricted ? (
        <button type="button" onClick={onRetry} className="mt-4 rounded-lg bg-blue-600 px-4 py-2.5 text-xs font-semibold text-white hover:bg-blue-500">
          Retry assessment
        </button>
      ) : null}
    </section>
  );
}

function AssessmentContent({
  response,
  workspaceId,
  onRetry,
  timezone,
  locale,
  dateFormat,
}: {
  response: DashboardTrustIntelligenceAssessmentResponse;
  workspaceId: number;
  onRetry: () => void;
  timezone: string;
  locale: string;
  dateFormat: string;
}) {
  const data = response.data;
  if (!data) return <EmptyAssessment source={response.source} onRetry={onRetry} />;

  const temporal = asRecord(data.workspace_temporal_monitoring);
  const provenance = asRecord(data.provenance);
  const metadata = asRecord(data.metadata);
  const source = response.source;
  const summaries = Array.isArray(data.subdomain_summaries) ? data.subdomain_summaries : [];
  const summaryByKey = new Map(summaries.map((item) => [item.key, item]));
  const pillars = asRecord(data.pillar_intelligence);

  const temporalHighlights: Array<[string, unknown]> = [
    ["Monitoring status", temporal.status],
    ["Determination", temporal.determination_state],
    ["Determination established", temporal.determination_established],
    ["Revalidation required", temporal.required],
    ["Material events", temporal.material_event_count],
    ["Trigger events", temporal.trigger_event_count],
    ["Affected pillars", temporal.affected_pillar_count],
    ["Affected claims", temporal.affected_claim_count],
    ["Open requests", temporal.open_request_count],
    ["Latest temporal state update", formatDate(temporal.latest_state_updated_at, timezone, locale, dateFormat)],
  ];

  const sourceSystem = String(provenance.source_system ?? "").toUpperCase();
  const canonicalBasis = String(provenance.basis ?? "").toUpperCase();
  const sourceSystemLabel = sourceSystem.includes("CLAIM_READ_MODEL")
    ? "Canonical claim read model"
    : sourceSystem.includes("TRUST_INTELLIGENCE")
      ? "Canonical Trust Intelligence read model"
      : provenance.source_system;
  const canonicalBasisLabel = canonicalBasis.includes("CROSS_PILLAR_PROJECTION")
    ? "Cross-pillar institutional projection"
    : provenance.basis;
  const provenanceRows: Array<[string, unknown]> = [
    ["Source system", sourceSystemLabel],
    ["Trust Intelligence owner", provenance.owner],
    ["Verification owner", provenance.verification_owner],
    ["Analytics owner", provenance.analytics_owner],
    ["Performance owner", provenance.performance_owner],
    ["Temporal owner", provenance.temporal_owner],
    ["Canonical basis", canonicalBasisLabel],
    ["Generated at", formatDate(provenance.generated_at ?? metadata.generated_at, timezone, locale, dateFormat)],
  ];

  const ti04 = summaryByKey.get("coverage-confidence-readiness");
  const ti05 = summaryByKey.get("stability-trend");
  const ti06 = summaryByKey.get("material-change");
  const ti07 = summaryByKey.get("revalidation");
  const ti08 = summaryByKey.get("decision-context");

  return (
    <div className="mt-5 space-y-6" aria-live="polite">
      {source.status === "partial" ? (
        <section className="rounded-xl border border-amber-200 bg-amber-50 p-4">
          <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-amber-800">Partial canonical source</p>
          <p className="mt-1 text-xs leading-5 text-amber-900">{source.limitation_message ? humanize(source.limitation_message) : "Some Trust Intelligence source dimensions are not currently reportable."}</p>
        </section>
      ) : null}

      <section>
        <SectionHeading
          eyebrow="Trust Intelligence domain map"
          title="Eight subdomain summaries"
          detail="The Dashboard presents bounded summaries from the owning domain. Detailed registers, analytical histories and specialist operations remain in Trust Intelligence and Temporal Trust."
        />
        <div className="grid auto-rows-fr items-stretch gap-3 md:grid-cols-2 xl:grid-cols-3">
          {SUBDOMAINS.map((definition) => (
            <SubdomainCard
              key={definition.key}
              definition={definition}
              summary={summaryByKey.get(definition.key)}
              timezone={timezone}
              locale={locale}
              dateFormat={dateFormat}
            />
          ))}
        </div>
      </section>

      <section>
        <SectionHeading
          eyebrow="Lower-pillar institutional state"
          title="11-pillar assessment matrix"
          detail="Each posture is copied from the canonical pillar projection. The assessment does not average or vote across pillars, nor derive a replacement institutional state."
        />
        <div className="grid auto-rows-fr items-stretch gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {PILLARS.map((pillar) => {
            const found = Object.entries(pillars).find(([key]) => key.toUpperCase() === pillar);
            return <PillarCard key={pillar} name={pillar} profile={asRecord(found?.[1])} />;
          })}
        </div>
      </section>

      <section className="grid items-stretch gap-4 xl:grid-cols-2">
        <article className="flex h-full min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-5">
          <SectionHeading
            eyebrow="Assessment quality"
            title="Coverage, confidence & readiness"
            detail="Coverage, confidence and readiness remain separate source determinations. Coverage ratios are never presented as confidence scores."
          />
          <HighlightList summary={ti04} />
          <p className="mt-auto pt-4 text-[10px] leading-5 text-slate-500">
            Dependency health is displayed only when supplied by the canonical source.
          </p>
        </article>
        <article className="flex h-full min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-5">
          <SectionHeading
            eyebrow="State continuity"
            title="Stability & trend"
            detail="Stability, trend and prior/current transition are separate determinations. A categorical state difference is not interpreted as improvement or deterioration."
          />
          <HighlightList summary={ti05} />
        </article>
      </section>

      <section className="grid items-stretch gap-4 xl:grid-cols-2">
        <article className="flex h-full min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-5">
          <SectionHeading
            eyebrow="Material changes"
            title="Material change & trust events"
            detail="Only compact event and observation summary fields are shown. Event records, resolutions and detailed event lineage remain in the owning domain."
          />
          <HighlightList summary={ti06} />
        </article>
        <article className="flex h-full min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-5">
          <SectionHeading
            eyebrow="Institutional use"
            title="Decision context"
            detail="The canonical decision context explains the basis and diligence implications. It is not an investment recommendation."
          />
          <HighlightList summary={ti08} />
        </article>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <SectionHeading
            eyebrow="Temporal Trust ownership"
            title="Temporal monitoring & revalidation"
            detail="Temporal Trust owns temporal events, monitoring and revalidation. Dashboard displays only workspace-level summary fields returned by the canonical projection."
          />
          <span className={`rounded-md border px-2 py-1 text-[8px] font-bold uppercase tracking-[0.1em] ${statusTone(String(temporal.status ?? "not_reported").toLowerCase())}`}>
            {displayValue(temporal.status)}
          </span>
        </div>
        <DetailGrid
          value={temporalHighlights}
          empty="No workspace-level Temporal Trust summary fields were reported."
        />
        <div className="mt-4 border-t border-slate-100 pt-3">
          <p className="text-[10px] text-slate-500">
            Revalidation status: <span className="font-semibold text-slate-700">{statusLabel(ti07?.status ?? "not_reported")}</span>
          </p>
          {ti07?.availability_message ? <p className="mt-1 text-[10px] leading-4 text-slate-500">{humanize(ti07.availability_message)}</p> : null}
          <p className="mt-3 text-[9px] leading-4 text-slate-500">
            Detailed revalidation registers and operational actions remain in the Temporal Trust owning surface.
          </p>
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <SectionHeading
          eyebrow="Source attribution"
          title="Canonical provenance"
          detail="Source ownership and generated timestamps are shown only when provided by the canonical assessment. Retrieval time is kept separate from source generation time."
        />
        <DetailGrid value={provenanceRows} empty="The canonical source did not provide provenance details." />
        <div className="mt-4 border-t border-slate-100 pt-3">
          <div className="grid gap-2 border-t border-slate-100 pt-3 sm:grid-cols-3">
            <div>
              <p className="text-[8px] font-bold uppercase tracking-[0.11em] text-slate-400">Observed at</p>
              <p className="mt-1 text-[9px] text-slate-600">{formatDate(source.observed_at, timezone, locale, dateFormat)}</p>
            </div>
            <div>
              <p className="text-[8px] font-bold uppercase tracking-[0.11em] text-slate-400">Source updated</p>
              <p className="mt-1 text-[9px] text-slate-600">{formatDate(source.source_updated_at, timezone, locale, dateFormat)}</p>
            </div>
            <div>
              <p className="text-[8px] font-bold uppercase tracking-[0.11em] text-slate-400">Retrieved at</p>
              <p className="mt-1 text-[9px] text-slate-600">{formatDate(source.retrieved_at, timezone, locale, dateFormat)}</p>
            </div>
          </div>
          {source.source_reference ? <p className="mt-2 text-[9px] leading-5 text-slate-500">Source / Canonical institutional assessment</p> : null}
          {source.limitation_message ? <p className="mt-3 rounded-lg bg-amber-50 p-3 text-[10px] leading-5 text-amber-900">{humanize(source.limitation_message)}</p> : null}
        </div>
        {Array.isArray(data.limitations) && data.limitations.length ? (
          <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-4">
            <h3 className="text-[10px] font-semibold text-amber-950">Canonical limitations</h3>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-[10px] leading-5 text-amber-900">
              {data.limitations.map((item, index) => <li key={`${index}-${item}`}>{typeof item === "string" ? humanize(item) : "Not reported"}</li>)}
            </ul>
          </div>
        ) : null}
      </section>

      <section className="rounded-xl border border-blue-100 bg-blue-50/70 p-4">
        <div className="flex items-start gap-3">
          <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-blue-800" aria-hidden="true" />
          <div>
            <h3 className="text-[10px] font-bold uppercase tracking-[0.13em] text-blue-950">Interpretation and ownership boundary</h3>
            <p className="mt-2 text-[10px] leading-5 text-blue-900">
              Trust Intelligence synthesizes institutional state from the eleven lower pillars. TVS owns verification, DAS/TPS own lower-pillar analytics, and Temporal Trust owns temporal and revalidation operations. This Dashboard is read-only: it does not calculate a universal numeric trust score, make investment recommendations, change source records or reproduce specialist registers.
            </p>
            <p className="mt-2 text-[10px] leading-5 text-blue-900">
              A commercially restricted subdomain is not classified as missing, unmaterialized or failed. Detailed subdomain access remains governed by the existing entitlement model.
            </p>
          </div>
        </div>
      </section>

      <section>
        <SectionHeading
          eyebrow="Domain drill-down"
          title="Continue to Trust Intelligence"
          detail="Open the owning domain for detailed subdomain read models, registers, analytical history and specialist review."
        />
        <Link
          href={`/workspace/${workspaceId}/trust-intelligence`}
          className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 text-sm font-semibold text-slate-900 shadow-[0_1px_2px_rgba(15,23,42,0.04)] hover:border-blue-200 hover:bg-blue-50/30"
        >
          <span>Open Trust Intelligence domain</span>
          <ArrowUpRight className="h-4 w-4 text-slate-400" aria-hidden="true" />
        </Link>
      </section>

      <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-3 text-[9px] text-slate-400">
        <span>Read-only institutional assessment</span>
        <span>Workspace / {workspaceId} · Generated / {formatDate(firstPresent(provenance.generated_at, metadata.generated_at), timezone, locale, dateFormat)}</span>
      </footer>
    </div>
  );
}

export default function TrustIntelligenceAssessmentClient() {
  const params = useParams<{ workspaceId: string }>();
  const { timezone, locale, dateFormat } = useWorkspaceTime();
  const workspaceId = Number(params.workspaceId);
  const [response, setResponse] = useState<DashboardTrustIntelligenceAssessmentResponse | null>(null);
  const [responseWorkspaceId, setResponseWorkspaceId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [slowRequest, setSlowRequest] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestSequence = useRef(0);
  const controllerRef = useRef<AbortController | null>(null);
  const loadedWorkspaceRef = useRef<number | null>(null);

  const loadAssessment = useCallback(async () => {
    const requestId = ++requestSequence.current;
    controllerRef.current?.abort();

    const controller = new AbortController();
    controllerRef.current = controller;

    if (loadedWorkspaceRef.current === workspaceId) {
      setRefreshing(true);
    } else {
      setLoading(true);
      setRefreshing(false);
    }

    setSlowRequest(false);
    setError(null);

    if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
      setError("A valid workspace context could not be resolved. Return to the workspace selector and reopen Trust Intelligence & Assessment.");
      setLoading(false);
      setRefreshing(false);
      return;
    }

    let timedOut = false;
    const slowTimer = window.setTimeout(() => {
      if (requestId === requestSequence.current) setSlowRequest(true);
    }, 8000);
    const timeoutTimer = window.setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, 45000);

    try {
      const result = await getDashboardV2TrustIntelligenceAssessment(workspaceId, controller.signal);
      if (requestId !== requestSequence.current) return;

      if (result.data && result.data.workspace_id !== workspaceId) {
        throw new Error("The Trust Intelligence assessment returned a different workspace scope.");
      }

      setResponse(result);
      setResponseWorkspaceId(workspaceId);
      loadedWorkspaceRef.current = workspaceId;
    } catch (cause) {
      if (requestId !== requestSequence.current) return;
      setError(
        timedOut
          ? "The canonical Trust Intelligence assessment did not respond within 45 seconds. Review the assessment request in the browser Network panel and the backend request log, then retry."
          : cause instanceof Error && cause.name !== "AbortError"
            ? cause.message
            : "The canonical assessment request was interrupted. Retry the read-only request.",
      );
    } finally {
      window.clearTimeout(slowTimer);
      window.clearTimeout(timeoutTimer);
      if (requestId === requestSequence.current) {
        setLoading(false);
        setRefreshing(false);
        setSlowRequest(false);
      }
    }
  }, [workspaceId]);

  useEffect(() => {
    // Defer the initial fetch by one task so React Strict Mode's development
    // setup/cleanup probe can clear the first scheduled start before any
    // abortable network request is created. The committed effect starts exactly
    // one request; real unmounts still abort that request normally.
    const startTimer = window.setTimeout(() => {
      void loadAssessment();
    }, 0);

    return () => {
      window.clearTimeout(startTimer);
      requestSequence.current += 1;
      controllerRef.current?.abort();
    };
  }, [loadAssessment]);

  const activeResponse = responseWorkspaceId === workspaceId ? response : null;
  const data = activeResponse?.data ?? null;
  const state = asRecord(data?.state);
  const temporal = asRecord(data?.workspace_temporal_monitoring);
  const source = activeResponse?.source;

  return (
    <>
      <Navbar workspaceId={Number.isSafeInteger(workspaceId) && workspaceId > 0 ? workspaceId : undefined} />
      <main className="min-h-screen bg-slate-50">
        <div className="mx-auto w-full max-w-[1680px] px-4 py-6 sm:px-6 lg:px-8">
          <header className="overflow-hidden rounded-2xl bg-slate-950 text-white shadow-[0_16px_40px_rgba(15,23,42,0.12)]">
            <div className="grid gap-6 px-5 py-6 sm:px-7 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end lg:px-9 lg:py-8">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded border border-white/20 bg-white/10 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.18em] text-slate-200">Trading Truth Layer</span>
                  <span className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">Institutional assessment</span>
                  {source ? (
                    <span className={`rounded-md border px-2 py-1 text-[8px] font-bold uppercase tracking-[0.12em] ${sourceTone(source.status)}`}>
                      {sourceStatusLabel(source.status)}
                    </span>
                  ) : null}
                </div>
                <h1 className="mt-4 text-2xl font-semibold tracking-tight sm:text-3xl lg:text-[34px]">Trust Intelligence &amp; Assessment</h1>
                <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">
                  Workspace-scoped institutional trust posture across eight governed subdomains and eleven lower pillars. Specialist registers remain in their owning domains.
                </p>
                <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-2 text-[10px] font-medium uppercase tracking-[0.13em] text-slate-400">
                  <span>Workspace / {Number.isSafeInteger(workspaceId) && workspaceId > 0 ? workspaceId : "Not resolved"}</span>
                  <span>Read-only oversight</span>
                  <span>Retrieved / {formatDate(source?.retrieved_at, timezone, locale, dateFormat)}</span>
                </div>
              </div>
              <div className="flex items-center gap-3 lg:pb-1">
                <div className="rounded-lg border border-white/15 bg-white/[0.04] px-3 py-2.5">
                  <p className="text-[8px] font-bold uppercase tracking-[0.13em] text-slate-400">Access mode</p>
                  <p className="mt-1 text-xs font-semibold text-slate-100">Read only</p>
                </div>
                <button
                  type="button"
                  onClick={() => void loadAssessment()}
                  disabled={loading || refreshing}
                  aria-busy={loading || refreshing}
                  className="inline-flex min-h-10 items-center gap-2 rounded-lg bg-blue-600 px-4 py-3 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-950 disabled:cursor-wait disabled:opacity-60"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${loading || refreshing ? "animate-spin" : ""}`} aria-hidden="true" />
                  {refreshing ? "Refreshing…" : loading ? "Loading…" : "Refresh assessment"}
                </button>
              </div>
            </div>
            <div className="grid grid-cols-2 border-t border-white/10 bg-white/[0.03] sm:grid-cols-4">
              <MetricCard label="Institutional state" value={firstPresent(state.current, state.current_state, asRecord(data?.canonical_state).current_state)} detail="Canonical institutional determination" loading={loading && !activeResponse} />
              <MetricCard label="Confidence" value={state.confidence} detail="Separate from coverage" loading={loading && !activeResponse} />
              <MetricCard label="Readiness" value={state.readiness} detail="Canonical readiness state" loading={loading && !activeResponse} />
              <MetricCard label="Temporal Trust" value={firstPresent(temporal.determination_state, temporal.status)} detail="Separate owner and determination" loading={loading && !activeResponse} />
            </div>
          </header>

          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3">
            <div className="flex flex-wrap items-center gap-3 text-[10px]">
              <Link href={`/workspace/${workspaceId}/dashboard`} className="font-semibold text-blue-700 hover:text-blue-900">Institutional Overview</Link>
              <span className="text-slate-300">/</span>
              <span className="font-medium text-slate-700">Trust Intelligence &amp; Assessment</span>
            </div>
            <span className="text-[9px] text-slate-400">Institutional state ≠ confidence ≠ readiness</span>
          </div>

          {error ? (
            <section className="mt-4 flex flex-wrap items-start justify-between gap-4 rounded-xl border border-rose-200 bg-white p-5" role="alert">
              <div>
                <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-rose-700">Data retrieval issue</p>
                <h2 className="mt-1 text-sm font-semibold text-slate-950">The assessment could not be refreshed</h2>
                <p className="mt-2 max-w-4xl text-xs leading-5 text-slate-600">
                  {humanize(error)}{activeResponse ? " The last successfully retrieved assessment remains visible." : " No institutional state or pillar result has been substituted."}
                </p>
              </div>
              <button
                type="button"
                onClick={() => void loadAssessment()}
                disabled={loading || refreshing}
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                Retry request
              </button>
            </section>
          ) : null}

          {loading && !activeResponse ? <LoadingPanel slow={slowRequest} /> : null}
          {activeResponse ? (
            <div aria-busy={refreshing}>
              <AssessmentContent
                response={activeResponse}
                workspaceId={workspaceId}
                onRetry={() => void loadAssessment()}
                timezone={timezone}
                locale={locale}
                dateFormat={dateFormat}
              />
            </div>
          ) : null}
          {!loading && !activeResponse && !error ? (
            <section className="mt-4 rounded-xl border border-slate-200 bg-white p-5 text-xs text-slate-600">
              No assessment response was received. Retry the read-only request.
            </section>
          ) : null}
          <div className="mt-6 border-t border-slate-200 pt-3 text-[9px] text-slate-400">
            Trading Truth Layer · Trust Intelligence domain ownership is preserved.
          </div>
        </div>
      </main>
    </>
  );
}
