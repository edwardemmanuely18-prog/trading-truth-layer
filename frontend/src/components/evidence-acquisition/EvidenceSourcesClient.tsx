"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import Navbar from "@/components/Navbar";
import {
  getEvidenceAcquisitionOverview,
  getEvidenceAcquisitionSources,
  type EvidenceAcquisitionConnectionAggregate,
  type EvidenceAcquisitionEngineSummary,
  type EvidenceAcquisitionOverview,
  type EvidenceAcquisitionSource,
} from "@/lib/api";

type Props = { workspaceId: number };
type EngineBucket = "gateway" | "desktop" | "financial" | "other";
type EngineFilter = "all" | EngineBucket;
type Tone = "success" | "warning" | "danger" | "neutral" | "info";

const ENGINE_META: Record<Exclude<EngineBucket, "other">, {
  label: string;
  shortLabel: string;
  description: string;
}> = {
  gateway: {
    label: "Gateway engine",
    shortLabel: "Gateway",
    description: "Broker APIs, exchange connectivity, REST, FIX and WebSocket provider routes.",
  },
  desktop: {
    label: "Desktop trading engine",
    shortLabel: "Desktop",
    description: "Institutional desktop trading platforms and their paired bridge connections.",
  },
  financial: {
    label: "Financial engine",
    shortLabel: "Financial",
    description: "Banking, custody, settlement, treasury and institutional financial providers.",
  },
};

function engineBucket(value: string | null | undefined): EngineBucket {
  const normalized = String(value || "").trim().toLowerCase().replace(/[\s-]+/g, "_");
  if (["gateway", "gateway_engine", "gateway_trading_engine"].includes(normalized)) return "gateway";
  if (["desktop", "desktop_trading", "desktop_trading_engine"].includes(normalized)) return "desktop";
  if (["financial", "financial_engine"].includes(normalized)) return "financial";
  return "other";
}

function engineLabel(value: string | null | undefined): string {
  const bucket = engineBucket(value);
  return bucket === "other" ? humanize(value) : ENGINE_META[bucket].label;
}

function humanize(value: string | null | undefined): string {
  if (!value) return "Not reported";
  return value
    .trim()
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .toLowerCase()
    .replace(/\b[a-z]/g, (letter) => letter.toUpperCase());
}

function providerLabel(value: string): string {
  const acronyms: Record<string, string> = {
    api: "API",
    ibkr: "IBKR",
    mt4: "MT4",
    mt5: "MT5",
    fix: "FIX",
    tws: "TWS",
    oms: "OMS",
    ems: "EMS",
  };
  return value
    .trim()
    .replace(/[_-]+/g, " ")
    .split(/\s+/)
    .filter(Boolean)
    .map((part) => acronyms[part.toLowerCase()] || part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function countLabel(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value)
    ? new Intl.NumberFormat().format(value)
    : "Not reported";
}

function dateLabel(value: string | null | undefined): string {
  if (!value) return "Not reported";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? "Not reported"
    : new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      }).format(parsed);
}

function providerKey(engine: string, provider: string): string {
  return engineBucket(engine) + "::" + provider.trim().toLowerCase();
}

function toneClasses(tone: Tone): string {
  switch (tone) {
    case "success":
      return "border-emerald-200 bg-emerald-50 text-emerald-800";
    case "warning":
      return "border-amber-200 bg-amber-50 text-amber-800";
    case "danger":
      return "border-rose-200 bg-rose-50 text-rose-800";
    case "info":
      return "border-blue-200 bg-blue-50 text-blue-800";
    default:
      return "border-slate-200 bg-slate-100 text-slate-600";
  }
}

function StatusPill({ label, tone = "neutral" }: { label: string; tone?: Tone }) {
  return (
    <span className={"inline-flex max-w-full items-center rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-[0.1em] " + toneClasses(tone)}>
      {label}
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
        {eyebrow ? <p className="mb-1 text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">{eyebrow}</p> : null}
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
  accent?: "slate" | "blue" | "teal" | "violet" | "amber";
}) {
  const accentClass = {
    slate: "border-t-slate-400",
    blue: "border-t-blue-600",
    teal: "border-t-teal-600",
    violet: "border-t-violet-600",
    amber: "border-t-amber-500",
  }[accent];

  return (
    <article className={"flex h-full min-w-0 flex-col rounded-xl border border-slate-200 border-t-[3px] bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] " + accentClass}>
      <div className="flex items-center justify-between gap-2">
        <p className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-500">{label}</p>
        <span className="font-mono text-[9px] text-slate-300">{index}</span>
      </div>
      <p className="mt-2.5 text-[26px] font-semibold leading-none tracking-tight tabular-nums text-slate-950">{value}</p>
      <p className="mt-auto pt-2 text-[10px] leading-4 text-slate-500">{detail}</p>
    </article>
  );
}

function MiniMetric({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <div className="min-w-0 rounded-lg border border-slate-100 bg-slate-50/80 p-2.5">
      <p className="text-[8px] font-bold uppercase tracking-[0.11em] text-slate-400">{label}</p>
      <p className="mt-1 text-[15px] font-semibold tabular-nums text-slate-900">{value}</p>
      {detail ? <p className="mt-0.5 text-[9px] leading-4 text-slate-500">{detail}</p> : null}
    </div>
  );
}

function LoadingPanel({ slow }: { slow: boolean }) {
  return (
    <section className="mt-5 rounded-xl border border-slate-200 bg-white p-6" role="status" aria-live="polite" aria-busy="true">
      <div className="flex items-center gap-3">
        <span aria-hidden="true" className="h-2.5 w-2.5 animate-pulse rounded-full bg-blue-600" />
        <div>
          <h2 className="text-sm font-semibold text-slate-900">Retrieving provider registry</h2>
          <p className="mt-1 text-xs text-slate-500">Reading the authorized workspace source and connection projections.</p>
        </div>
      </div>
      <div className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((item) => <div key={item} className="h-24 animate-pulse rounded-lg bg-slate-100" />)}
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {[0, 1, 2].map((item) => <div key={item} className="h-48 animate-pulse rounded-lg bg-slate-100" />)}
      </div>
      {slow ? (
        <div className="mt-5 rounded-lg border border-amber-200 bg-amber-50 p-3">
          <p className="text-xs font-semibold text-amber-900">The source request is taking longer than expected.</p>
          <p className="mt-1 text-xs leading-5 text-amber-800">No provider states or counts have been substituted while the authorized API response is pending.</p>
        </div>
      ) : null}
    </section>
  );
}

function EngineCard({
  bucket,
  summary,
  providerCount,
  onBrowse,
}: {
  bucket: Exclude<EngineBucket, "other">;
  summary: EvidenceAcquisitionEngineSummary;
  providerCount: number;
  onBrowse: (bucket: EngineBucket) => void;
}) {
  const meta = ENGINE_META[bucket];
  const runtimeLabel = !summary.registered
    ? "Not registered in runtime"
    : summary.healthy
      ? "Runtime healthy"
      : "Runtime health not confirmed";
  const runtimeTone: Tone = !summary.registered ? "warning" : summary.healthy ? "success" : "warning";

  return (
    <article className="flex h-full min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Provider engine</p>
          <h3 className="mt-1 text-sm font-semibold text-slate-950">{meta.label}</h3>
        </div>
        <StatusPill label={summary.entitled ? "Entitled" : "Not entitled"} tone={summary.entitled ? "success" : "neutral"} />
      </div>
      <p className="mt-2 min-h-8 text-[10px] leading-4 text-slate-500">{meta.description}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <StatusPill label={runtimeLabel} tone={runtimeTone} />
        {summary.entitled ? <StatusPill label="Workspace access included" tone="info" /> : null}
      </div>
      <div className="mt-4 grid grid-cols-2 gap-2">
        <MiniMetric label="Provider identities" value={countLabel(providerCount)} />
        <MiniMetric label="Configured connections" value={countLabel(summary.configured_connections)} />
        <MiniMetric label="Connected connections" value={countLabel(summary.connected_connections)} />
        <MiniMetric label="Healthy connections" value={countLabel(summary.healthy_connections)} />
        <MiniMetric label="Verified connections" value={countLabel(summary.verified_connections)} />
        <MiniMetric label="Synchronizing" value={countLabel(summary.synchronizing_connections)} />
      </div>
      <div className="mt-3 grid grid-cols-2 gap-2 border-t border-slate-100 pt-3">
        <div>
          <p className="text-[8px] font-bold uppercase tracking-[0.11em] text-slate-400">Failed connections</p>
          <p className="mt-1 text-sm font-semibold tabular-nums text-slate-800">{countLabel(summary.failed_connections)}</p>
        </div>
        <div>
          <p className="text-[8px] font-bold uppercase tracking-[0.11em] text-slate-400">Evidence packages</p>
          <p className="mt-1 text-sm font-semibold tabular-nums text-slate-800">{countLabel(summary.evidence_packages)}</p>
        </div>
      </div>
      <button
        type="button"
        onClick={() => onBrowse(bucket)}
        className="mt-auto inline-flex min-h-9 items-center justify-center self-start pt-3 text-[10px] font-semibold text-blue-700 transition hover:text-blue-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
      >
        Browse {meta.shortLabel.toLowerCase()} providers <span aria-hidden="true" className="ml-1">→</span>
      </button>
    </article>
  );
}

function ProviderCard({
  source,
  aggregate,
  workspaceId,
}: {
  source: EvidenceAcquisitionSource;
  aggregate?: EvidenceAcquisitionConnectionAggregate;
  workspaceId: number;
}) {
  const bucket = engineBucket(source.engine);
  const detailRoute = bucket === "other" ? null : bucket;
  const connectionDescription = source.configured_connections === 0
    ? "No workspace connections configured"
    : source.connected_connections === 0
      ? "Configured; no connected instance is currently reported"
      : source.healthy_connections === source.configured_connections
        ? "All configured connections report healthy"
        : countLabel(source.healthy_connections) + " of " + countLabel(source.configured_connections) + " configured connections report healthy";
  const connectionTone: Tone = source.healthy_connections > 0
    ? "success"
    : source.configured_connections > 0
      ? "warning"
      : "neutral";
  const detailHref = detailRoute && source.configured_connections > 0
    ? "/workspace/" + workspaceId + "/sources/" + detailRoute + "/" + encodeURIComponent(source.name.toLowerCase())
    : null;
  const readinessState = source.adapter_readiness?.readiness_state ?? source.readiness_state ?? "unknown";
  const readinessLabels: Record<string, string> = {
    adapter_contract_verified: "Adapter contract verified",
    verification_pending: "Verification pending",
    capability_gap: "Capability gap",
    implementation_incomplete: "Implementation incomplete",
    not_implemented: "Not implemented",
    compatibility_only: "Compatibility only",
    transport_only: "Transport only",
    unknown: "Readiness unknown",
  };
  const readinessLabel = readinessLabels[readinessState] ?? humanize(readinessState);
  const readinessTone: Tone = readinessState === "adapter_contract_verified"
    ? "success"
    : readinessState === "verification_pending" || readinessState === "capability_gap" || readinessState === "implementation_incomplete"
      ? "warning"
      : "neutral";
  const readiness = source.adapter_readiness;

  return (
    <article className="flex h-full min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-4 transition-colors hover:border-slate-300">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-[8px] font-bold uppercase tracking-[0.15em] text-slate-400">{engineLabel(source.engine)}</p>
          <h3 className="mt-1 break-words text-sm font-semibold text-slate-950">{providerLabel(source.name)}</h3>
          <p className="mt-0.5 text-[10px] text-slate-500">{source.provider_type || "Provider type not reported"}</p>
        </div>
        <StatusPill
          label={source.catalogue_registered ? "Catalogue supported" : "Outside catalogue"}
          tone={source.catalogue_registered ? "info" : "neutral"}
        />
      </div>

      <div className="mt-3 flex flex-wrap gap-2">
        <StatusPill
          label={source.engine_registry_registered ? "Engine registry entry" : "No engine registry entry"}
          tone={source.engine_registry_registered ? "success" : "neutral"}
        />
        <StatusPill
          label={source.registry_registered ? "Central runtime record" : "No central runtime record"}
          tone={source.registry_registered ? "info" : "neutral"}
        />
        <StatusPill
          label={source.certified ? "Adapter certified" : "Certification not recorded"}
          tone={source.certified ? "success" : "neutral"}
        />
        <StatusPill label={connectionDescription} tone={connectionTone} />
        <StatusPill label={readinessLabel} tone={readinessTone} />
        <StatusPill
          label={readiness?.new_connection_eligible ? "New connection eligible" : "New connection blocked"}
          tone={readiness?.new_connection_eligible ? "success" : "warning"}
        />
      </div>

      <div className="mt-3 rounded-lg border border-slate-100 bg-slate-50 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-[8px] font-bold uppercase tracking-[0.12em] text-slate-500">Adapter readiness</p>
          <span className="text-[9px] text-slate-500">
            {readiness?.verification_status ? humanize(readiness.verification_status) : "Verification not recorded"}
          </span>
        </div>
        <div className="mt-2 grid grid-cols-2 gap-2">
          <MiniMetric label="Implemented capabilities" value={countLabel(Object.values(readiness?.capabilities ?? {}).filter((value) => value === "implemented").length)} />
          <MiniMetric label="Required capability gaps" value={countLabel(readiness?.missing_required_capabilities?.length ?? 0)} />
          <MiniMetric label="Unknown required capabilities" value={countLabel(readiness?.unknown_required_capabilities?.length ?? readiness?.required_capabilities?.length ?? 0)} />
          <MiniMetric label="Verification evidence" value={countLabel(readiness?.verification_evidence?.length ?? 0)} />
        </div>
        <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[9px] text-slate-500">
          <span>Runtime: {readiness?.runtime_state === "registered" ? "registered" : "not registered"}</span>
          <span>Engine registry: {readiness?.engine_registry_registered ? "registered" : "not registered"}</span>
          <span>Certification: {readiness?.certified ? "recorded" : "not recorded"}</span>
          <span>Live provider connection: not verified by contract tests</span>
        </div>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-2">
        <MiniMetric label="Configured" value={countLabel(source.configured_connections)} />
        <MiniMetric label="Connected" value={countLabel(source.connected_connections)} />
        <MiniMetric label="Healthy" value={countLabel(source.healthy_connections)} />
        <MiniMetric label="Verified" value={countLabel(source.verified_connections)} />
      </div>

      <div className="mt-3 grid grid-cols-2 gap-2 border-t border-slate-100 pt-3">
        <MiniMetric label="Sync attempts" value={countLabel(source.synchronization_count)} />
        <MiniMetric label="Successful syncs" value={countLabel(source.successful_synchronizations)} />
        <MiniMetric label="Failed sync attempts" value={countLabel(source.failed_synchronizations)} />
        <MiniMetric label="Failed connections" value={countLabel(source.failed_connections)} />
        <MiniMetric label="Evidence packages" value={countLabel(source.evidence_packages)} />
      </div>

      <dl className="mt-3 grid gap-2 border-t border-slate-100 pt-3 text-[9px] sm:grid-cols-2">
        <div className="min-w-0">
          <dt className="font-bold uppercase tracking-[0.1em] text-slate-400">Latest synchronization</dt>
          <dd className="mt-1 break-words text-slate-600">{dateLabel(aggregate?.latest_synchronization)}</dd>
        </div>
        <div className="min-w-0">
          <dt className="font-bold uppercase tracking-[0.1em] text-slate-400">Connection record updated</dt>
          <dd className="mt-1 break-words text-slate-600">{dateLabel(aggregate?.latest_connection_record_updated_at)}</dd>
        </div>
      </dl>

      <div className="mt-auto flex items-center justify-between gap-3 pt-4">
        <span className="font-mono text-[8px] text-slate-400">{source.engine}</span>
        {detailHref ? (
          <Link
            href={detailHref}
            className="inline-flex min-h-9 items-center rounded-lg border border-slate-200 bg-white px-3 py-2 text-[10px] font-semibold text-slate-700 transition hover:border-blue-300 hover:bg-blue-50 hover:text-blue-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
          >
            Open provider <span aria-hidden="true" className="ml-1">→</span>
          </Link>
        ) : (
          <span className="text-[9px] text-slate-400">{source.configured_connections > 0 ? "No detail route available" : "Configure a connection to open details"}</span>
        )}
      </div>
    </article>
  );
}

function RegistryFootprint({ overview }: { overview: EvidenceAcquisitionOverview }) {
  const registry = overview.evidence_registry;

  return (
    <section id="sources-registry" className="mt-6 scroll-mt-24">
      <SectionHeading
        eyebrow="Canonical Evidence Registry"
        title="Workspace evidence footprint"
        detail="Evidence Registry totals are reported separately from provider connections. A connection state does not determine evidence lifecycle state."
      />
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <MiniMetric label="Registered evidence records" value={countLabel(registry.registered_records)} />
          <MiniMetric label="Synchronization batches" value={countLabel(registry.synchronization_batches)} />
          <MiniMetric label="Synchronization sessions" value={countLabel(registry.synchronization_sessions)} />
          <MiniMetric label="Latest evidence registration" value={dateLabel(registry.latest_registered_at)} />
        </div>
        <div className="mt-4 border-t border-slate-100 pt-4">
          <p className="mb-2 text-[9px] font-bold uppercase tracking-[0.14em] text-slate-400">Evidence record lifecycle counts</p>
          <div className="grid gap-2 sm:grid-cols-3">
            <MiniMetric label="Registered" value={countLabel(registry.lifecycle_counts.registered)} />
            <MiniMetric label="Verified" value={countLabel(registry.lifecycle_counts.verified)} />
            <MiniMetric label="Published" value={countLabel(registry.lifecycle_counts.published)} />
          </div>
        </div>
      </div>
    </section>
  );
}

export default function EvidenceSourcesClient({ workspaceId }: Props) {
  const [sources, setSources] = useState<EvidenceAcquisitionSource[] | null>(null);
  const [overview, setOverview] = useState<EvidenceAcquisitionOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [slowRequest, setSlowRequest] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [engineFilter, setEngineFilter] = useState<EngineFilter>("all");
  const requestSequence = useRef(0);

  const loadSources = useCallback(async () => {
    const requestId = ++requestSequence.current;
    setLoading(true);
    setSlowRequest(false);
    setError(null);

    const slowTimer = window.setTimeout(() => {
      if (requestId === requestSequence.current) setSlowRequest(true);
    }, 12000);

    try {
      const [sourceResult, overviewResult] = await Promise.all([
        getEvidenceAcquisitionSources(workspaceId),
        getEvidenceAcquisitionOverview(workspaceId),
      ]);
      if (requestId === requestSequence.current) {
        setSources(sourceResult);
        setOverview(overviewResult);
      }
    } catch {
      if (requestId === requestSequence.current) {
        setError("The authorized Sources projection could not be refreshed. Check workspace access and the Evidence Acquisition API, then retry.");
      }
    } finally {
      window.clearTimeout(slowTimer);
      if (requestId === requestSequence.current) {
        setLoading(false);
        setSlowRequest(false);
      }
    }
  }, [workspaceId]);

  useEffect(() => {
    void loadSources();
    return () => {
      requestSequence.current += 1;
    };
  }, [loadSources]);

  const sourceRows = sources ?? [];
  const aggregates = overview?.workspace_connections ?? [];
  const aggregateByKey = useMemo(
    () => new Map(aggregates.map((item) => [providerKey(item.engine, item.provider), item])),
    [aggregates],
  );

  const providerCounts = useMemo(() => ({
    all: sourceRows.length,
    gateway: sourceRows.filter((item) => engineBucket(item.engine) === "gateway").length,
    desktop: sourceRows.filter((item) => engineBucket(item.engine) === "desktop").length,
    financial: sourceRows.filter((item) => engineBucket(item.engine) === "financial").length,
    other: sourceRows.filter((item) => engineBucket(item.engine) === "other").length,
  }), [sourceRows]);

  const filteredSources = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return sourceRows.filter((item) => {
      const bucket = engineBucket(item.engine);
      const matchesEngine = engineFilter === "all" || bucket === engineFilter;
      const matchesSearch = !needle || [
        item.name,
        item.provider_type,
        item.engine,
      ].some((value) => String(value || "").toLowerCase().includes(needle));
      return matchesEngine && matchesSearch;
    });
  }, [sourceRows, search, engineFilter]);

  const failedConnectionCount = overview
    ? overview.engines.gateway.failed_connections
      + overview.engines.desktop.failed_connections
      + overview.engines.financial.failed_connections
    : null;

  const registeredEngineCount = overview
    ? Number(overview.engines.gateway.registered)
      + Number(overview.engines.desktop.registered)
      + Number(overview.engines.financial.registered)
    : null;

  const refreshStatus = loading
    ? overview
      ? "Refreshing Sources. The last successfully retrieved projection remains visible."
      : "Loading the Sources projection."
    : error
      ? "The Sources projection refresh failed."
      : "";

  const filters: { value: EngineFilter; label: string }[] = [
    { value: "all", label: "All engines" },
    { value: "gateway", label: "Gateway" },
    { value: "desktop", label: "Desktop" },
    { value: "financial", label: "Financial" },
    { value: "other", label: "Other" },
  ];

  return (
    <>
      <a
        href="#sources-main"
        className="sr-only z-50 rounded-md bg-white px-3 py-2 text-sm font-semibold text-blue-800 shadow focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
      >
        Skip to main content
      </a>
      <Navbar />
      <main id="sources-main" className="mx-auto max-w-[1440px] px-4 py-6 text-slate-900 sm:px-6 lg:px-8">
        <header className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-950 text-white shadow-sm">
          <div className="flex flex-col gap-5 px-5 py-6 sm:px-7 sm:py-7 lg:flex-row lg:items-end lg:justify-between">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-200">Trading Truth Layer</span>
                <span className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-400">Evidence Acquisition</span>
                <StatusPill label="Workspace-scoped registry" tone="info" />
              </div>
              <p className="mt-4 text-[9px] font-bold uppercase tracking-[0.2em] text-cyan-200">Institutional provider registry</p>
              <h1 className="mt-1 text-3xl font-semibold tracking-tight sm:text-4xl">Sources</h1>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">
                A workspace-scoped register of provider identities, configured connections, engine readiness and evidence acquisition footprint. Provider capability, connection health and evidence lifecycle are reported as separate facts.
              </p>
              <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-[9px] font-medium uppercase tracking-[0.13em] text-slate-400">
                <span>Workspace / {workspaceId}</span>
                <span>Authorized source projection</span>
                <span>{overview ? "Provider records / " + countLabel(sourceRows.length) : "Projection / awaiting source response"}</span>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-3 lg:justify-end">
              <div className="rounded-lg border border-white/15 bg-white/5 px-3 py-2">
                <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">Page mode</p>
                <p className="mt-1 text-xs font-semibold text-slate-100">Read-only registry</p>
              </div>
              <button
                type="button"
                onClick={() => void loadSources()}
                disabled={loading}
                aria-busy={loading}
                aria-describedby="sources-refresh-status"
                className="inline-flex min-h-10 items-center justify-center rounded-lg border border-blue-300/30 bg-blue-500 px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-950 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {loading ? "Refreshing..." : "Refresh sources"}
              </button>
              <span id="sources-refresh-status" className="sr-only" role="status" aria-live="polite" aria-atomic="true">
                {refreshStatus}
              </span>
            </div>
          </div>

          <div className="grid grid-cols-2 border-t border-white/10 bg-white/[0.035] sm:grid-cols-4">
            <div className="border-r border-white/10 px-5 py-3 sm:px-7">
              <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Provider identities</p>
              <p className="mt-1 text-lg font-semibold tabular-nums text-white">{overview ? countLabel(overview.providers.total) : "Not reported"}</p>
            </div>
            <div className="border-r border-white/10 px-5 py-3 sm:px-7">
              <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Configured connections</p>
              <p className="mt-1 text-lg font-semibold tabular-nums text-white">{overview ? countLabel(overview.summary.configured_connections) : "Not reported"}</p>
            </div>
            <div className="border-r border-white/10 px-5 py-3 sm:px-7">
              <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Connected connections</p>
              <p className="mt-1 text-lg font-semibold tabular-nums text-white">{overview ? countLabel(overview.summary.connected_connections) : "Not reported"}</p>
            </div>
            <div className="px-5 py-3 sm:px-7">
              <p className="text-[8px] font-bold uppercase tracking-[0.14em] text-slate-400">Registered evidence</p>
              <p className="mt-1 text-lg font-semibold tabular-nums text-white">{overview ? countLabel(overview.evidence_registry.registered_records) : "Not reported"}</p>
            </div>
          </div>
        </header>

        {overview ? (
          <nav aria-label="Sources page sections" className="mt-3 flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2.5">
            <span className="mr-1 text-[9px] font-bold uppercase tracking-[0.14em] text-slate-400">Jump to</span>
            {[
              ["sources-at-a-glance", "Connection posture"],
              ["sources-engines", "Provider engines"],
              ["provider-directory", "Provider directory"],
              ["sources-registry", "Evidence Registry"],
              ["sources-boundaries", "Reporting boundaries"],
            ].map(([target, label]) => (
              <a
                key={target}
                href={"#" + target}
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
                <h2 className="mt-1 text-sm font-semibold text-slate-950">The Sources projection could not be refreshed</h2>
                <p className="mt-2 max-w-3xl text-xs leading-5 text-slate-600">
                  {error}
                  {overview ? " The last successfully retrieved projection remains visible." : ""}
                </p>
              </div>
              <button
                type="button"
                onClick={() => void loadSources()}
                disabled={loading}
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
              >
                Retry request
              </button>
            </div>
          </section>
        ) : null}

        {loading && !overview ? <LoadingPanel slow={slowRequest} /> : null}

        {overview ? (
          <div id="sources-projection-content" aria-busy={loading} aria-describedby="sources-refresh-status">
            <section id="sources-at-a-glance" aria-label="Workspace connection posture" className="mt-5 scroll-mt-24">
              <SectionHeading
                eyebrow="Workspace at a glance"
                title="Connection posture"
                detail="Counts represent workspace-persisted provider connection aggregates. Provider identities, connection instances and synchronization outcomes are different units."
              />
              <div className="grid auto-rows-fr items-stretch gap-3 sm:grid-cols-2 xl:grid-cols-5">
                <MetricCard index="01" label="Healthy connections" value={countLabel(overview.summary.healthy_connections)} detail="Connection instances currently reported healthy" accent="teal" />
                <MetricCard index="02" label="Verified connections" value={countLabel(overview.summary.verified_connections)} detail="Connection instances with a recorded verification state" accent="blue" />
                <MetricCard index="03" label="Synchronizing" value={countLabel(overview.summary.active_synchronizations)} detail="Connection instances currently reported synchronizing" accent="violet" />
                <MetricCard index="04" label="Failed connections" value={countLabel(failedConnectionCount)} detail="Connection instances with a failed connection state" accent="amber" />
                <MetricCard index="05" label="Failed sync attempts" value={countLabel(overview.summary.failed_synchronizations)} detail={"Of " + countLabel(overview.summary.synchronization_count) + " recorded synchronization attempts"} accent="slate" />
              </div>
              <div className="mt-3 grid gap-3 sm:grid-cols-3">
                <MiniMetric label="Successful synchronization attempts" value={countLabel(overview.summary.successful_synchronizations)} />
                <MiniMetric label="All synchronization attempts" value={countLabel(overview.summary.synchronization_count)} />
                <MiniMetric label="Evidence packages attributed to providers" value={countLabel(overview.summary.evidence_packages)} />
              </div>
            </section>

            <section id="sources-engines" aria-label="Provider engine readiness" className="mt-6 scroll-mt-24">
              <SectionHeading
                eyebrow="Engine readiness and entitlement"
                title="Provider engines"
                detail="Runtime registration and health are process-level signals. Entitlement governs workspace availability; neither replaces persisted connection counts shown on each card."
              />
              <div className="grid auto-rows-fr items-stretch gap-3 lg:grid-cols-3">
                <EngineCard bucket="gateway" summary={overview.engines.gateway} providerCount={providerCounts.gateway} onBrowse={(bucket) => { setEngineFilter(bucket); setSearch(""); document.getElementById("provider-directory")?.scrollIntoView({ behavior: "smooth", block: "start" }); }} />
                <EngineCard bucket="desktop" summary={overview.engines.desktop} providerCount={providerCounts.desktop} onBrowse={(bucket) => { setEngineFilter(bucket); setSearch(""); document.getElementById("provider-directory")?.scrollIntoView({ behavior: "smooth", block: "start" }); }} />
                <EngineCard bucket="financial" summary={overview.engines.financial} providerCount={providerCounts.financial} onBrowse={(bucket) => { setEngineFilter(bucket); setSearch(""); document.getElementById("provider-directory")?.scrollIntoView({ behavior: "smooth", block: "start" }); }} />
              </div>
              <p className="mt-2 text-[9px] leading-4 text-slate-400">
                Runtime engines: {countLabel(registeredEngineCount)} of 3 registered. Persisted provider connection records remain visible independently of process-local runtime registration.
              </p>
            </section>

            <section id="provider-directory" aria-label="Provider directory" className="mt-6 scroll-mt-24">
              <SectionHeading
                eyebrow="Workspace provider catalogue"
                title="Provider directory"
                detail="Each card keeps runtime registry metadata, adapter certification, connection state, verification, synchronization outcomes and evidence package counts distinct."
                action={<span className="rounded-md border border-slate-200 bg-white px-2.5 py-1 font-mono text-[9px] font-semibold text-slate-600">{countLabel(filteredSources.length)} / {countLabel(sourceRows.length)} providers</span>}
              />

              <div className="mb-3 flex flex-col gap-3 rounded-xl border border-slate-200 bg-white p-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter providers by engine">
                  {filters.map((filter) => {
                    const selected = engineFilter === filter.value;
                    return (
                      <button
                        key={filter.value}
                        type="button"
                        onClick={() => setEngineFilter(filter.value)}
                        aria-pressed={selected}
                        className={[
                          "inline-flex min-h-8 items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[10px] font-semibold transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2",
                          selected ? "border-slate-900 bg-slate-950 text-white" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50",
                        ].join(" ")}
                      >
                        {filter.label}
                        <span className={selected ? "font-mono text-slate-300" : "font-mono text-slate-400"}>{countLabel(providerCounts[filter.value])}</span>
                      </button>
                    );
                  })}
                </div>
                <label className="flex min-w-0 items-center gap-2 sm:w-72">
                  <span className="sr-only">Search providers</span>
                  <span aria-hidden="true" className="text-sm text-slate-400">⌕</span>
                  <input
                    type="search"
                    value={search}
                    onChange={(event) => setSearch(event.target.value)}
                    placeholder="Search provider or type"
                    className="min-h-9 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-blue-400 focus:bg-white focus:ring-2 focus:ring-blue-100"
                  />
                </label>
              </div>

              {filteredSources.length > 0 ? (
                <div className="grid auto-rows-fr items-stretch gap-3 md:grid-cols-2 xl:grid-cols-3">
                  {filteredSources.map((source) => (
                    <ProviderCard
                      key={providerKey(source.engine, source.name)}
                      source={source}
                      aggregate={aggregateByKey.get(providerKey(source.engine, source.name))}
                      workspaceId={workspaceId}
                    />
                  ))}
                </div>
              ) : (
                <div className="rounded-xl border border-dashed border-slate-300 bg-white px-5 py-10 text-center">
                  <h3 className="text-sm font-semibold text-slate-800">{sourceRows.length === 0 ? "No provider identities in this workspace" : "No providers match this filter"}</h3>
                  <p className="mt-1 text-xs leading-5 text-slate-500">
                    {sourceRows.length === 0
                      ? "No provider rows were returned by the authorized workspace source projection."
                      : "Change the engine filter or search term to see other provider records."}
                  </p>
                  {sourceRows.length > 0 ? (
                    <button type="button" onClick={() => { setEngineFilter("all"); setSearch(""); }} className="mt-3 rounded-lg border border-slate-200 px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50">
                      Clear filters
                    </button>
                  ) : null}
                </div>
              )}
            </section>

            <RegistryFootprint overview={overview} />

            <section id="sources-boundaries" aria-label="Sources reporting boundaries" className="mt-6 scroll-mt-24 rounded-xl border border-amber-200 bg-amber-50/80 p-4">
              <SectionHeading
                eyebrow="Reporting boundaries"
                title="How to interpret this page"
                detail="These controls prevent process state, connection state and evidence lifecycle from being read as interchangeable measures."
              />
              <ul className="grid items-start gap-2 sm:grid-cols-2">
                <li className="rounded-lg border border-amber-100 bg-white/70 p-3 text-[10px] leading-5 text-amber-950">
                  Provider identities are grouped by engine and provider name. Configured, connected, healthy and verified counts refer to connection instances, not provider definitions.
                </li>
                <li className="rounded-lg border border-amber-100 bg-white/70 p-3 text-[10px] leading-5 text-amber-950">
                  Failed connection instances and failed synchronization attempts are reported separately. They are not combined into a single provider-failure count.
                </li>
                <li className="rounded-lg border border-amber-100 bg-white/70 p-3 text-[10px] leading-5 text-amber-950">
                  Runtime registration and health describe the current process-local engine catalogue. They do not erase or override workspace-persisted provider connection records.
                </li>
                <li className="rounded-lg border border-amber-100 bg-white/70 p-3 text-[10px] leading-5 text-amber-950">
                  This page reads existing workspace projections only. It does not test connections, start synchronizations, acquire evidence or perform a live health probe.
                </li>
              </ul>
            </section>

            <footer className="mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-3 text-[9px] text-slate-400">
              <span>Workspace / {workspaceId} · Evidence Acquisition Sources</span>
              <span>Provider state, connection state and evidence lifecycle retain their separate source meanings.</span>
            </footer>
          </div>
        ) : null}
      </main>
    </>
  );
}
