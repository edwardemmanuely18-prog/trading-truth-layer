"use client";

import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";
import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import dynamic from "next/dynamic";
import {
  EmptyState,
  Field,
  Limitations,
  MetricCard,
  SectionCard,
} from "./TrustIntelligencePrimitives";
import {
  asRecord,
  stringValue,
  titleCase,
} from "./TrustIntelligenceUtils";
const TrustIntelligenceRevalidationGraph = dynamic(
  () => import("./TrustIntelligenceRevalidationGraph"),
  {
    ssr: false,
    loading: () => (
      <div className="flex min-h-[520px] items-center justify-center rounded-2xl border border-slate-800 bg-[#030817] px-6 text-center text-sm text-slate-300">
        Loading the interactive impact network when it enters view…
      </div>
    ),
  },
);

type Row = Record<string, unknown>;
type TimeWindow = "all" | "90d" | "30d";
type RequestFilter = "all" | "open" | "completed" | "other";

const DETAIL_PAGE_SIZE = 50;

type Props = {
  workspaceId?: number;
  data?: Row;
  graphs?: Row;
  payload?: Row;
  analytics?: Row;
  eliteAnalytics?: Row;
  methodologyVersion?: unknown;
  pageIndex?: number;
  onPageChange?: (nextPage: number) => void;
};

function isRecord(value: unknown): value is Row {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function records(value: unknown): Row[] {
  return Array.isArray(value) ? value.filter(isRecord) : [];
}

function display(value: unknown, fallback = "Not established"): string {
  if (value === null || value === undefined || value === "") return fallback;
  const raw = typeof value === "string" ? value : String(value);
  const cleaned = raw
    .replace(/\bTI[-_ ]?0[1-8]\b/gi, "")
    .replace(/[_.]+/g, " ")
    .replace(/\s*:\s*/g, " · ")
    .replace(/\s+/g, " ")
    .trim();
  return titleCase(cleaned, cleaned || fallback);
}

function rawState(value: unknown): string {
  return String(value ?? "").trim().toUpperCase().replace(/[\s-]+/g, "_");
}

function dateValue(value: unknown): number | null {
  if (typeof value !== "string" && typeof value !== "number" && !(value instanceof Date)) return null;
  const timestamp = new Date(value).getTime();
  return Number.isFinite(timestamp) ? timestamp : null;
}

function eventTime(event: Row): unknown {
  return event.effective_at ?? event.observed_at ?? event.timestamp ?? event.created_at;
}

function inWindow(value: unknown, window: TimeWindow, now: number): boolean {
  if (window === "all") return true;
  const parsed = dateValue(value);
  if (parsed === null) return false;
  return parsed >= now - (window === "30d" ? 30 : 90) * 24 * 60 * 60 * 1000 && parsed <= now + 60_000;
}

function uniqueStrings(values: unknown[]): string[] {
  const output = new Set<string>();
  for (const value of values) {
    if (typeof value === "string" && value.trim()) output.add(value.trim());
    else if (Array.isArray(value)) for (const inner of value) if (typeof inner === "string" && inner.trim()) output.add(inner.trim());
  }
  return [...output];
}

function eventPillars(event: Row): string[] {
  const resolutions = records(event.revalidation_resolutions);
  return uniqueStrings([
    event.affected_pillars as unknown[],
    ...resolutions.map((row) => row.affected_pillars),
  ]).map((value) => value.toUpperCase());
}

function eventResolutions(event: Row): Row[] {
  return records(event.revalidation_resolutions);
}

function materialityClass(event: Row): "MATERIAL" | "NON_MATERIAL" | "UNCLASSIFIED" {
  const value = rawState(event.materiality);
  if (value === "MATERIAL") return "MATERIAL";
  if (value === "NON_MATERIAL") return "NON_MATERIAL";
  return "UNCLASSIFIED";
}

function testOriginLabel(event: Row): string | null {
  const metadata = asRecord(event.metadata);
  const environment = rawState(
    event.environment ?? metadata.environment ?? metadata.source_environment ?? metadata.runtime_environment,
  );
  if (["TEST", "DEV", "DEVELOPMENT", "SANDBOX", "STAGING"].includes(environment)) {
    return `${environment} ENVIRONMENT`;
  }
  const sourceText = [event.source_reference, event.dependency_key, metadata.source_reference]
    .map((value) => String(value ?? ""))
    .join(" ");
  if (/\b(?:dev(?:elopment)?\s*test|test fixture|sandbox)\b/i.test(sourceText)) {
    return "TEST-LABELLED REFERENCE";
  }
  return null;
}

function explicitScopeRequirement(row: Row): boolean | null {
  if (row.revalidation_required === true || row.revalidation_required === false) {
    return row.revalidation_required;
  }
  const metadata = asRecord(row.metadata);
  if (metadata.revalidation_required === true || metadata.revalidation_required === false) {
    return metadata.revalidation_required;
  }
  return null;
}

function rowIdentity(row: Row): string {
  return `${String(row.claim_id ?? "unknown")}:${String(row.version_number ?? "unknown")}`;
}

function scopeIdentity(row: Row): string {
  return `${rowIdentity(row)}:${String(row.event_id ?? "unknown")}:${String(row.scope_key ?? row.minimum_scope ?? row.scope ?? "unknown")}`;
}

function StructuredStatePayload({ value, label }: { value: unknown; label: string }) {
  const state = asRecord(value);
  const fields = [
    ["State", state.current_state ?? state.state ?? state.status],
    ["Verification", state.verification_state ?? state.verification_status],
    ["Claim", state.claim_id],
    ["Version", state.version_number],
    ["Snapshot", state.snapshot_id ?? state.canonical_snapshot_id],
    ["Generated at", state.generated_at ?? state.observed_at ?? state.effective_at],
  ] as Array<[string, unknown]>;
  const supplied = fields.filter(([, fieldValue]) => fieldValue !== undefined && fieldValue !== null && fieldValue !== "");
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3.5">
      <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">{label}</div>
      {supplied.length ? (
        <dl className="mt-3 grid gap-2 sm:grid-cols-2">
          {supplied.map(([field, fieldValue]) => <div key={field} className="min-w-0 rounded-lg bg-slate-50 px-3 py-2"><dt className="text-[8px] font-semibold uppercase tracking-wide text-slate-500">{field}</dt><dd className="mt-1 break-words text-xs font-medium text-slate-900">{display(fieldValue)}</dd></div>)}
        </dl>
      ) : <p className="mt-2 text-xs text-slate-500">No recognised structured state fields were supplied.</p>}
      <details className="mt-3">
        <summary className="cursor-pointer text-[10px] font-semibold uppercase tracking-wide text-cyan-800">Technical source payload</summary>
        <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-slate-950 p-3 text-[10px] leading-5 text-slate-100">{Object.keys(state).length ? JSON.stringify(state, null, 2) : "No source payload supplied"}</pre>
      </details>
    </div>
  );
}

function determinationFrom(data: Row, operations: Row): { label: string; required: boolean | null; basis: string } {
  const liveRequired = operations.required;
  if (liveRequired === true || liveRequired === false) {
    return {
      label: liveRequired ? "Revalidation required" : "Revalidation not required",
      required: liveRequired,
      basis: stringValue(asRecord(operations.determination).basis, "Persisted Temporal Trust state"),
    };
  }

  // A live canonical workspace read that returns null is authoritative about
  // non-establishment. Do not let an older materialized TI snapshot overrule it.
  if (typeof operations.read_mode === "string" && operations.read_mode.startsWith("LIVE_")) {
    return {
      label: "Determination not established",
      required: null,
      basis: stringValue(
        asRecord(operations.determination).basis,
        "The live Temporal Trust read has not supplied an explicit determination.",
      ),
    };
  }

  const supplied = data.revalidation_required_supplied === true
    || asRecord(data.temporal_context).revalidation_required_supplied === true;
  const materialized = data.required ?? data.revalidation_required ?? asRecord(data.temporal_context).revalidation_required;
  if (supplied && (materialized === true || materialized === false)) {
    return {
      label: materialized ? "Revalidation required" : "Revalidation not required",
      required: materialized,
      basis: "Materialized Temporal Trust determination",
    };
  }

  const state = rawState(operations.determination_state ?? data.determination_state ?? data.state);
  if (["REQUIRED", "REVALIDATION_REQUIRED"].includes(state)) {
    return { label: "Revalidation required", required: true, basis: "Explicit canonical revalidation state" };
  }
  if (["NOT_REQUIRED", "REVALIDATION_NOT_REQUIRED"].includes(state)) {
    return { label: "Revalidation not required", required: false, basis: "Explicit canonical revalidation state" };
  }
  return {
    label: "Determination not established",
    required: null,
    basis: "Temporal Trust has not supplied an explicit required/not-required determination.",
  };
}

function StatusPill({ value }: { value: unknown }) {
  const normalized = rawState(value);
  const palette = normalized === "OPEN" || normalized === "REVALIDATION_REQUIRED" || normalized === "REQUIRED"
    ? "border-amber-300 bg-amber-50 text-amber-900"
    : normalized === "COMPLETED" || normalized === "CLOSED" || normalized === "NOT_REQUIRED"
      ? "border-teal-200 bg-teal-50 text-teal-900"
      : normalized === "FAILED" || normalized === "BLOCKED" || normalized === "OVERDUE"
        ? "border-rose-200 bg-rose-50 text-rose-900"
        : "border-slate-200 bg-slate-50 text-slate-700";
  return <span className={`inline-flex max-w-full items-center rounded-full border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.08em] ${palette}`}>{display(value)}</span>;
}

function EmptyInline({ title, description }: { title: string; description: string }) {
  return <EmptyState title={title} description={description} />;
}

function DetailPagination({
  label,
  total,
  page,
  onPageChange,
}: {
  label: string;
  total: number;
  page: number;
  onPageChange: (nextPage: number) => void;
}) {
  const totalPages = Math.max(1, Math.ceil(total / DETAIL_PAGE_SIZE));
  const safePage = Math.min(Math.max(0, page), totalPages - 1);
  const first = total === 0 ? 0 : safePage * DETAIL_PAGE_SIZE + 1;
  const last = Math.min(total, (safePage + 1) * DETAIL_PAGE_SIZE);

  return (
    <div className="flex flex-col gap-2 rounded-b-xl border border-t-0 border-slate-200 bg-slate-50/80 px-3.5 py-3 sm:flex-row sm:items-center sm:justify-between">
      <div className="text-[11px] leading-5 text-slate-600" aria-live="polite">
        Showing <span className="font-semibold tabular-nums text-slate-900">{first}-{last}</span> of <span className="font-semibold tabular-nums text-slate-900">{total}</span> {label} · {DETAIL_PAGE_SIZE} per page
      </div>
      {total > DETAIL_PAGE_SIZE ? (
        <div className="flex items-center gap-2">
          <span className="mr-1 text-[10px] font-medium tabular-nums text-slate-500">Page {safePage + 1} of {totalPages}</span>
          <button
            type="button"
            onClick={() => onPageChange(Math.max(0, safePage - 1))}
            disabled={safePage === 0}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-[11px] font-semibold text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Previous
          </button>
          <button
            type="button"
            onClick={() => onPageChange(Math.min(totalPages - 1, safePage + 1))}
            disabled={safePage >= totalPages - 1}
            className="rounded-lg border border-slate-900 bg-slate-900 px-3 py-2 text-[11px] font-semibold text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Next
          </button>
        </div>
      ) : null}
    </div>
  );
}

function WindowControl({ value, onChange }: { value: TimeWindow; onChange: (next: TimeWindow) => void }) {
  const options: Array<{ value: TimeWindow; label: string }> = [
    { value: "all", label: "All history" },
    { value: "90d", label: "90 days" },
    { value: "30d", label: "30 days" },
  ];
  return (
    <div className="inline-flex flex-wrap rounded-xl border border-slate-200 bg-white p-1 shadow-sm" role="group" aria-label="History window">
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          onClick={() => onChange(option.value)}
          aria-pressed={value === option.value}
          className={`rounded-lg px-3 py-2 text-xs font-semibold transition ${value === option.value ? "bg-slate-950 text-white shadow-sm" : "text-slate-600 hover:bg-slate-100 hover:text-slate-950"}`}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

function TriggerImpactExplorer({
  event,
  requests,
}: {
  event: Row | null;
  requests: Row[];
}) {
  const presentation = useTIWorkspacePresentation();
  if (!event) {
    return <EmptyInline title="Select a trigger to inspect impact" description="Choose a recorded Temporal Trust event from the register. Only canonical event resolutions and persisted request references are used to draw relationships." />;
  }
  const eventId = String(event.event_id ?? "");
  const resolutions = eventResolutions(event);
  const pillars = eventPillars(event);
  const claims = resolutions.filter((row) => row.claim_id !== undefined && row.version_number !== undefined);
  const relatedRequests = requests.filter((request) => String(request.event_id ?? "") === eventId);
  const hasAnyRelationship = pillars.length > 0 || claims.length > 0 || relatedRequests.length > 0;

  const lane = (title: string, detail: string, children: ReactNode) => (
    <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-3.5 shadow-[0_8px_22px_-20px_rgba(15,23,42,0.5)]">
      <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">{title}</div>
      <div className="mt-1 text-xs text-slate-500">{detail}</div>
      <div className="mt-3 space-y-2">{children}</div>
    </div>
  );

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-cyan-200 bg-gradient-to-r from-white via-cyan-50/60 to-blue-50/50 p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-cyan-800">Selected canonical trigger</div>
            <h3 className="mt-1 break-words text-sm font-semibold text-slate-950">{display(event.event_type, "Temporal event")}</h3>
            <p className="mt-1 break-all text-xs text-slate-500">{String(event.event_id ?? "Event reference not supplied")}</p>
          </div>
          <StatusPill value={event.materiality ?? "Materiality not established"} />
        </div>
        <div className="mt-3 grid gap-3 sm:grid-cols-3">
          <Field label="Effective or observed at" value={presentation.formatTimestamp(eventTime(event), "Timestamp not supplied")} />
          <Field label="Source owner" value={event.source_type ?? "Not established"} />
          <Field label="Source reference" value={event.source_reference ?? event.dependency_key ?? "Not established"} />
        </div>
      </div>

      {!hasAnyRelationship ? (
        <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-sm leading-6 text-amber-950">
          No affected-claim or request relationship is present in this event's recorded resolution. The event remains inspectable, but TI will not infer affected claims or minimum scope.
        </div>
      ) : (
        <div className="grid gap-3 xl:grid-cols-[1fr_auto_1fr_auto_1fr_auto_1fr] xl:items-stretch">
          {lane("Trigger", "Recorded source event", <div className="rounded-lg border border-cyan-200 bg-cyan-50/70 p-3"><div className="text-sm font-semibold text-slate-950">{display(event.event_type)}</div><div className="mt-1 text-xs leading-5 text-slate-600">{display(event.source_type, "Source not established")}</div></div>)}
          <div className="hidden items-center justify-center text-xl font-semibold text-cyan-700 xl:flex" aria-hidden="true">→</div>
          {lane("Affected pillars", "Explicit event resolution", pillars.length ? pillars.map((pillar) => <div key={pillar} className="rounded-lg border border-blue-200 bg-blue-50/70 p-3 text-sm font-semibold text-slate-900">{display(pillar)}</div>) : <div className="rounded-lg border border-dashed border-slate-200 p-3 text-xs text-slate-500">No pillar link recorded</div>)}
          <div className="hidden items-center justify-center text-xl font-semibold text-cyan-700 xl:flex" aria-hidden="true">→</div>
          {lane("Affected claims", "Claim and version identity", claims.length ? claims.map((claim, index) => <div key={`${rowIdentity(claim)}-${index}`} className="rounded-lg border border-indigo-200 bg-indigo-50/60 p-3"><div className="text-sm font-semibold text-slate-950">Claim {String(claim.claim_id)} · Version {String(claim.version_number)}</div><div className="mt-1 text-xs leading-5 text-slate-600">Minimum scope: {display(claim.minimum_scope)}</div></div>) : <div className="rounded-lg border border-dashed border-slate-200 p-3 text-xs text-slate-500">No resolved claim reference</div>)}
          <div className="hidden items-center justify-center text-xl font-semibold text-cyan-700 xl:flex" aria-hidden="true">→</div>
          {lane("Requests", "Persisted work items", relatedRequests.length ? relatedRequests.map((request) => <div key={String(request.request_id)} className="rounded-lg border border-teal-200 bg-teal-50/60 p-3"><div className="text-xs font-semibold text-slate-950">{String(request.request_id)}</div><div className="mt-2"><StatusPill value={request.status} /></div><div className="mt-1 text-xs text-slate-600">{display(request.scope)}</div></div>) : <div className="rounded-lg border border-dashed border-slate-200 p-3 text-xs text-slate-500">No linked request recorded</div>)}
        </div>
      )}
      <div className="grid gap-3 md:grid-cols-2">
        <SectionCard title="Recorded before state" description="Recognised source-state fields are summarised first; the full technical payload remains available for audit inspection.">
          <StructuredStatePayload value={event.before_state} label="Before event" />
        </SectionCard>
        <SectionCard title="Recorded after state" description="Source transition context is displayed without claiming that revalidation has completed.">
          <StructuredStatePayload value={event.after_state} label="After event" />
        </SectionCard>
      </div>
    </div>
  );
}

export default function TrustIntelligenceTI07Revalidation({
  workspaceId,
  data,
  graphs,
  payload,
  analytics,
  eliteAnalytics,
  pageIndex = 0,
  onPageChange,
}: Props) {
  const presentation = useTIWorkspacePresentation();
  const [timeWindow, setTimeWindow] = useState<TimeWindow>("all");
  const [eventSearch, setEventSearch] = useState("");
  const [eventMateriality, setEventMateriality] = useState("all");
  const [selectedEventId, setSelectedEventId] = useState<string | null>(null);
  const [requestFilter, setRequestFilter] = useState<RequestFilter>("open");
  const [requestSearch, setRequestSearch] = useState("");
  const [graphActivated, setGraphActivated] = useState(false);
  const [detailPages, setDetailPages] = useState({
    workspacePageIndex: pageIndex,
    events: 0,
    impact: 0,
    timeline: 0,
    lineage: 0,
  });
  const graphViewportRef = useRef<HTMLDivElement | null>(null);
  const activeDetailPages = detailPages.workspacePageIndex === pageIndex
    ? detailPages
    : { workspacePageIndex: pageIndex, events: 0, impact: 0, timeline: 0, lineage: 0 };

  const updateDetailPage = (section: "events" | "impact" | "timeline" | "lineage", nextPage: number) => {
    setDetailPages((current) => {
      const base = current.workspacePageIndex === pageIndex
        ? current
        : { workspacePageIndex: pageIndex, events: 0, impact: 0, timeline: 0, lineage: 0 };
      return { ...base, [section]: Math.max(0, nextPage) };
    });
  };

  const updateTimeWindow = (next: TimeWindow) => {
    setTimeWindow(next);
    updateDetailPage("events", 0);
    updateDetailPage("timeline", 0);
    updateDetailPage("lineage", 0);
  };

  useEffect(() => {
    const target = graphViewportRef.current;
    if (!target) return;
    if (typeof IntersectionObserver === "undefined") {
      setGraphActivated(true);
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setGraphActivated(true);
          observer.disconnect();
        }
      },
      { rootMargin: "420px 0px" },
    );
    observer.observe(target);
    return () => observer.disconnect();
  }, []);

  const baseData = useMemo<Row>(() => {
    if (data) return data;
    const directPayload = asRecord(payload);
    const source = analytics ?? eliteAnalytics ?? directPayload;
    const raw = source["revalidation"] ?? source["TI-07"] ?? directPayload.subdomain;
    const nested = asRecord(raw);
    if (Object.keys(nested).length) return nested;
    return asRecord(directPayload.data);
  }, [data, payload, analytics, eliteAnalytics]);

  const embeddedData = asRecord(baseData.data);
  const operations = asRecord(baseData.operations ?? embeddedData.operations);
  const eventRows = records(operations.trigger_events ?? baseData.trigger_events);
  const requestRows = records(operations.requests ?? baseData.requests ?? baseData.open_requests);
  const impactRows = records(operations.affected_claims ?? baseData.affected_claims);
  const determination = determinationFrom(baseData, operations);
  const graph = asRecord(asRecord(graphs).revalidation_graph ?? operations.graph);
  const limitations = uniqueStrings([baseData.limitations as unknown[], operations.limitations as unknown[]]);
  const now = Date.now();

  const filteredEvents = useMemo(() => {
    const query = eventSearch.trim().toLowerCase();
    return eventRows.filter((event) => {
      if (!inWindow(eventTime(event), timeWindow, now)) return false;
      if (eventMateriality !== "all" && materialityClass(event) !== eventMateriality) return false;
      if (!query) return true;
      const text = [event.event_id, event.event_type, event.source_type, event.source_reference, event.dependency_key, event.trigger_family, testOriginLabel(event), ...(eventPillars(event))].map((value) => String(value ?? "")).join(" ").toLowerCase();
      return text.includes(query);
    }).sort((a, b) => (dateValue(eventTime(b)) ?? 0) - (dateValue(eventTime(a)) ?? 0));
  }, [eventRows, eventSearch, eventMateriality, timeWindow, now]);

  const selectedEvent = filteredEvents.find((event) => String(event.event_id ?? "") === selectedEventId)
    ?? eventRows.find((event) => String(event.event_id ?? "") === selectedEventId)
    ?? null;

  const filteredRequests = useMemo(() => {
    const query = requestSearch.trim().toLowerCase();
    return requestRows.filter((request) => {
      if (requestFilter === "open" && rawState(request.status) !== "OPEN") return false;
      if (requestFilter === "completed" && rawState(request.status) !== "COMPLETED") return false;
      if (requestFilter === "other" && ["OPEN", "COMPLETED"].includes(rawState(request.status))) return false;
      const timestamp = request.created_at ?? request.completed_at;
      if (!inWindow(timestamp, timeWindow, now)) return false;
      if (!query) return true;
      const metadata = asRecord(request.metadata);
      const text = [request.request_id, request.event_id, request.claim_id, request.version_number, request.scope, request.scope_key, asRecord(request.metadata).dependency_key, request.status, ...(Array.isArray(request.reasons) ? request.reasons : []), ...(Array.isArray(metadata.affected_pillars) ? metadata.affected_pillars : [])].map((value) => String(value ?? "")).join(" ").toLowerCase();
      return text.includes(query);
    }).sort((a, b) => (dateValue(b.created_at) ?? 0) - (dateValue(a.created_at) ?? 0));
  }, [requestRows, requestFilter, requestSearch, timeWindow, now]);

  const openRequestCount = Number.isFinite(Number(operations.open_request_count))
    ? Number(operations.open_request_count)
    : requestRows.filter((request) => rawState(request.status) === "OPEN").length;
  const triggerCount = Number.isFinite(Number(operations.trigger_event_count)) ? Number(operations.trigger_event_count) : eventRows.length;
  const materialCount = Number.isFinite(Number(operations.material_event_count))
    ? Number(operations.material_event_count)
    : eventRows.filter((event) => materialityClass(event) === "MATERIAL").length;
  const nonMaterialPageCount = eventRows.filter((event) => materialityClass(event) === "NON_MATERIAL").length;
  const unclassifiedPageCount = eventRows.filter((event) => materialityClass(event) === "UNCLASSIFIED").length;
  const testLabelledEvents = eventRows.filter((event) => testOriginLabel(event) !== null);
  const affectedClaimsCount = Number.isFinite(Number(operations.affected_claim_count)) ? Number(operations.affected_claim_count) : new Set(impactRows.map(rowIdentity)).size;
  const affectedPillars = uniqueStrings([operations.affected_pillars as unknown[], baseData.affected_pillars as unknown[]]).map((value) => value.toUpperCase());
  const affectedPillarsCount = Number.isFinite(Number(operations.affected_pillar_count)) ? Number(operations.affected_pillar_count) : affectedPillars.length;
  const unresolvedTriggerCount = Number.isFinite(Number(operations.unresolved_trigger_count)) ? Number(operations.unresolved_trigger_count) : eventRows.filter((event) => eventResolutions(event).length === 0).length;
  const explicitRequiredScopeCount = impactRows.filter((row) => explicitScopeRequirement(row) === true).length;
  const requiredScopeDisplay: string | number = explicitRequiredScopeCount > 0
    ? explicitRequiredScopeCount
    : determination.required === false
      ? 0
      : "Not established";
  const statusCounts = asRecord(operations.request_status_counts);
  const eventPagination = asRecord(operations.event_pagination);
  const requestPagination = asRecord(operations.request_pagination);
  const eventTotal = Number(eventPagination.total ?? operations.trigger_event_count ?? eventRows.length);
  const requestTotal = Number(requestPagination.total ?? operations.request_count ?? requestRows.length);
  const pageSize = Number(eventPagination.limit ?? requestPagination.limit ?? 100);
  const totalPages = Math.max(1, Math.ceil(Math.max(eventTotal, requestTotal) / Math.max(1, pageSize)));
  const hasNextPage = eventPagination.has_more === true || requestPagination.has_more === true;
  const caseRows = records(operations.case_register);
  const evidenceObligations = records(operations.evidence_obligations);
  const assessmentRecords = records(operations.assessment_records);
  const scopes = uniqueStrings([
    ...impactRows.map((row) => row.minimum_scope),
    ...requestRows.map((row) => row.scope),
    ...(Array.isArray(baseData.minimum_scopes) ? baseData.minimum_scopes : []),
  ]);
  const temporalLineage = records(operations.temporal_lineage);

  const timeline = useMemo(() => {
    const events = eventRows.map((event) => ({
      key: `event:${String(event.event_id ?? "")}`,
      type: "event" as const,
      timestamp: eventTime(event),
      title: display(event.event_type, "Temporal event"),
      detail: `${display(event.source_type, "Source not established")} · ${display(event.materiality, "Materiality not established")}`,
      reference: String(event.event_id ?? ""),
      status: event.materiality,
      event,
    }));
    const requests = requestRows.map((request) => ({
      key: `request:${String(request.request_id ?? "")}`,
      type: "request" as const,
      timestamp: request.completed_at ?? request.created_at,
      title: `Request ${String(request.request_id ?? "")}`,
      detail: `Claim ${String(request.claim_id ?? "—")} · version ${String(request.version_number ?? "—")} · ${display(request.scope)}`,
      reference: String(request.event_id ?? ""),
      status: request.status,
      event: null as Row | null,
    }));
    return [...events, ...requests]
      .filter((item) => inWindow(item.timestamp, timeWindow, now))
      .sort((a, b) => (dateValue(b.timestamp) ?? 0) - (dateValue(a.timestamp) ?? 0));
  }, [eventRows, requestRows, timeWindow, now]);

  const eventDetailPageCount = Math.max(1, Math.ceil(filteredEvents.length / DETAIL_PAGE_SIZE));
  const safeEventDetailPage = Math.min(activeDetailPages.events, eventDetailPageCount - 1);
  const visibleEvents = filteredEvents.slice(
    safeEventDetailPage * DETAIL_PAGE_SIZE,
    (safeEventDetailPage + 1) * DETAIL_PAGE_SIZE,
  );

  const impactDetailPageCount = Math.max(1, Math.ceil(impactRows.length / DETAIL_PAGE_SIZE));
  const safeImpactDetailPage = Math.min(activeDetailPages.impact, impactDetailPageCount - 1);
  const visibleImpactRows = impactRows.slice(
    safeImpactDetailPage * DETAIL_PAGE_SIZE,
    (safeImpactDetailPage + 1) * DETAIL_PAGE_SIZE,
  );

  const timelineDetailPageCount = Math.max(1, Math.ceil(timeline.length / DETAIL_PAGE_SIZE));
  const safeTimelineDetailPage = Math.min(activeDetailPages.timeline, timelineDetailPageCount - 1);
  const visibleTimeline = timeline.slice(
    safeTimelineDetailPage * DETAIL_PAGE_SIZE,
    (safeTimelineDetailPage + 1) * DETAIL_PAGE_SIZE,
  );

  const lineageDetailPageCount = Math.max(1, Math.ceil(temporalLineage.length / DETAIL_PAGE_SIZE));
  const safeLineageDetailPage = Math.min(activeDetailPages.lineage, lineageDetailPageCount - 1);
  const visibleTemporalLineage = temporalLineage.slice(
    safeLineageDetailPage * DETAIL_PAGE_SIZE,
    (safeLineageDetailPage + 1) * DETAIL_PAGE_SIZE,
  );

  return (
    <div className="relative space-y-5 rounded-3xl border border-cyan-200/80 bg-gradient-to-b from-slate-50 via-white to-blue-50/35 p-3 shadow-[0_22px_60px_-48px_rgba(8,145,178,0.55)] sm:p-4 md:p-5">
      <header className="rounded-2xl border border-cyan-200 bg-gradient-to-r from-white via-cyan-50/60 to-blue-50/70 p-5 shadow-sm sm:p-6">
        <div className="flex flex-col gap-4 xl:flex-row xl:items-start xl:justify-between">
          <div className="max-w-4xl">
            <div className="text-[9px] font-semibold uppercase tracking-[0.2em] text-cyan-800">Institutional revalidation control</div>
            <h2 className="mt-2 text-xl font-semibold tracking-[-0.03em] text-slate-950 sm:text-2xl">Revalidation Impact & Scope Observatory</h2>
            <p className="mt-2 text-sm leading-6 text-slate-600">Governed reassessment across authoritative events, minimum scope, evidence obligations, requests, determinations and institutional history. This view presents Temporal Trust outputs; it does not manufacture trust state or close obligations.</p>
          </div>
        </div>
      </header>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
        <MetricCard label="Revalidation determination" value={determination.label} accent={determination.required === true ? "amber" : determination.required === false ? "teal" : "blue"} detail={determination.basis} />
        <MetricCard label="Formal Temporal Trust events" value={triggerCount} accent="blue" detail="Workspace-wide formal event count; classified observation records are excluded." />
        <MetricCard label="Explicitly material events" value={materialCount} accent="amber" detail="Workspace-wide events explicitly classified MATERIAL." />
        <MetricCard label="Non-material events · page" value={nonMaterialPageCount} accent="slate" detail="Recorded events explicitly classified NON_MATERIAL; they do not establish reassessment scope." />
        <MetricCard label="Unclassified materiality · page" value={unclassifiedPageCount} accent="slate" detail="Materiality is unknown or was not supplied by the source." />
        <MetricCard label="Recorded claim/version pairs · page" value={affectedClaimsCount} accent="cyan" detail="Distinct recorded event-impact or persisted-request identities; not automatically required reassessments." />
        <MetricCard label="Recorded scope relationships · page" value={Number(operations.affected_scope_count ?? impactRows.length)} accent="blue" detail="Dependency-qualified source relationships; they are not obligations unless Temporal Trust establishes that requirement." />
        <MetricCard label="Open persisted requests" value={openRequestCount} accent={openRequestCount > 0 ? "amber" : "slate"} detail={`${Number(statusCounts.COMPLETED ?? 0)} completed requests workspace-wide; completion is not itself a new institutional determination.`} />
      </div>
      {testLabelledEvents.length ? (
        <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3.5 text-xs leading-5 text-amber-950">
          <div className="font-semibold">Test-labelled source references require provenance review</div>
          <p className="mt-1">{testLabelledEvents.length} event record(s) on this page contain a development/test/sandbox label in their explicit source metadata or reference. They remain in the ledger and are not silently deleted or excluded; confirm their source environment before relying on them as production institutional events.</p>
          <div className="mt-2 flex flex-wrap gap-2">{testLabelledEvents.map((event) => <span key={String(event.event_id)} className="rounded-full border border-amber-300 bg-white px-2.5 py-1 font-semibold">{display(event.event_type)} · {testOriginLabel(event)}</span>)}</div>
        </div>
      ) : null}

      {(operations.events_may_be_truncated === true || operations.requests_may_be_truncated === true) ? (
        <div className="rounded-xl border border-blue-200 bg-blue-50/70 p-3.5 text-sm leading-6 text-blue-950">
          This is page {pageIndex + 1} of the workspace registers. Headline totals are workspace-wide aggregates; event, request and graph details below represent the current page only. Use the page controls at the end to inspect remaining records.
        </div>
      ) : null}

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white px-4 py-3"><div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">Recorded pillar relationships · page</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{affectedPillarsCount}</div><div className="mt-1 text-xs leading-5 text-slate-500">Pillar links explicitly returned with current event resolutions and requests.</div></div>
        <div className="rounded-xl border border-slate-200 bg-white px-4 py-3"><div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">Scope explicitly marked required · page</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{requiredScopeDisplay}</div><div className="mt-1 text-xs leading-5 text-slate-500">Only explicit Temporal Trust requirement flags or persisted requests count.</div></div>
        <div className="rounded-xl border border-slate-200 bg-white px-4 py-3"><div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">Events without resolved scope · page</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{unresolvedTriggerCount}</div><div className="mt-1 text-xs leading-5 text-slate-500">No claim/scope resolution was recorded; no scope is inferred.</div></div>
        <div className="rounded-xl border border-slate-200 bg-white px-4 py-3"><div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">Register completeness</div><div className="mt-1 text-sm font-semibold text-slate-950">{eventPagination.has_more === true || requestPagination.has_more === true ? "Paginated · partial view" : "Current page retrieved"}</div><div className="mt-1 text-xs leading-5 text-slate-500">Workspace totals are authoritative; graph and record details are page-scoped.</div></div>
      </div>

      <SectionCard title="Canonical Temporal Event Register" description="Recorded Temporal Trust events are shown with their source classification. Materiality, dependency impact and a formal reassessment requirement are separate determinations.">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
          <div className="grid min-w-0 flex-1 gap-3 md:grid-cols-[minmax(0,1fr)_190px]">
            <label className="block">
              <span className="mb-1.5 block text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">Search events</span>
              <input value={eventSearch} onChange={(event) => { setEventSearch(event.target.value); updateDetailPage("events", 0); }} placeholder="Event, source, claim, pillar or reference" className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 outline-none transition focus:border-cyan-500 focus:ring-2 focus:ring-cyan-100" />
            </label>
            <label className="block">
              <span className="mb-1.5 block text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500">Materiality</span>
              <select value={eventMateriality} onChange={(event) => { setEventMateriality(event.target.value); updateDetailPage("events", 0); }} className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 outline-none focus:border-cyan-500 focus:ring-2 focus:ring-cyan-100">
                <option value="all">All classifications</option><option value="MATERIAL">Material</option><option value="NON_MATERIAL">Non-material</option><option value="UNCLASSIFIED">Unknown / not supplied</option>
              </select>
            </label>
          </div>
          <WindowControl value={timeWindow} onChange={updateTimeWindow} />
        </div>

        <div className="mt-4 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
          <MetricCard label="Events in view" value={filteredEvents.length} accent="blue" />
          <MetricCard label="Material events in view" value={filteredEvents.filter((event) => materialityClass(event) === "MATERIAL").length} accent="amber" />
          <MetricCard label="Non-material events in view" value={filteredEvents.filter((event) => materialityClass(event) === "NON_MATERIAL").length} accent="slate" />
          <MetricCard label="Unclassified events in view" value={filteredEvents.filter((event) => materialityClass(event) === "UNCLASSIFIED").length} accent="slate" detail="Unknown is not equivalent to non-material." />
        </div>

        {filteredEvents.length ? (
          <div className="mt-4 overflow-hidden rounded-xl border border-slate-200 bg-white">
            <div className="max-h-[620px] overflow-auto">
              <table className="min-w-full text-left text-sm">
                <thead className="sticky top-0 z-20 bg-slate-100 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-600"><tr><th className="px-4 py-3">Event / observed</th><th className="px-4 py-3">Event family</th><th className="px-4 py-3">Source</th><th className="px-4 py-3">Priority</th><th className="px-4 py-3">Materiality</th><th className="px-4 py-3">Recorded impact</th><th className="px-4 py-3">Inspect</th></tr></thead>
                <tbody className="divide-y divide-slate-100">{visibleEvents.map((event) => {
                  const eventId = String(event.event_id ?? "");
                  const selected = selectedEventId === eventId;
                  const resolutions = eventResolutions(event);
                  const claimCount = new Set(resolutions.map(rowIdentity)).size;
                  const scopeCount = new Set(resolutions.map((row) => String(row.scope_key ?? row.minimum_scope ?? "unknown"))).size;
                  return <tr key={eventId} className={selected ? "bg-cyan-50/70" : "hover:bg-slate-50"}>
                    <td className="max-w-[310px] px-4 py-3"><div className="font-semibold text-slate-950">{display(event.event_type, "Temporal event")}</div><div className="mt-1 text-xs text-slate-500">{presentation.formatTimestamp(eventTime(event), "Timestamp not supplied")}</div><div className="mt-1 break-all text-[10px] text-slate-400">{eventId || "Event reference not supplied"}</div></td>
                    <td className="px-4 py-3"><div className="font-medium text-slate-800">{display(event.trigger_family ?? event.event_type)}</div></td>
                    <td className="px-4 py-3"><div className="font-medium text-slate-800">{display(event.source_type)}</div><div className="mt-1 max-w-[180px] break-words text-xs text-slate-500">{display(event.source_reference ?? event.dependency_key)}</div>{testOriginLabel(event) ? <div className="mt-2 inline-flex rounded-full border border-amber-200 bg-amber-50 px-2 py-1 text-[9px] font-semibold uppercase tracking-wide text-amber-900">{testOriginLabel(event)}</div> : null}</td>
                    <td className="px-4 py-3">{event.priority ? <StatusPill value={event.priority} /> : <span className="text-xs text-slate-400">Not supplied</span>}</td>
                    <td className="px-4 py-3"><StatusPill value={event.materiality ?? "Unknown"} /></td>
                    <td className="px-4 py-3"><div className="font-semibold text-slate-900">{claimCount} claim(s) · {scopeCount} scope item(s)</div><div className="mt-1 text-xs text-slate-500">{eventPillars(event).map((value) => display(value)).join(" · ") || "Scope not established"}</div></td>
                    <td className="px-4 py-3"><button type="button" onClick={() => setSelectedEventId(selected ? null : eventId)} className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${selected ? "border-slate-950 bg-slate-950 text-white" : "border-cyan-300 bg-white text-cyan-900 hover:bg-cyan-50"}`}>{selected ? "Selected" : "Inspect event"}</button></td>
                  </tr>;
                })}</tbody>
              </table>
            </div>
            <DetailPagination label="events in the current register result" total={filteredEvents.length} page={safeEventDetailPage} onPageChange={(nextPage) => updateDetailPage("events", nextPage)} />
          </div>
        ) : (
          <div className="mt-4"><EmptyInline title="No recorded trigger events in this window" description="The workspace ledger returned no qualifying Temporal Trust trigger records for the selected filters. This does not prove no source change occurred; observation-only analytics and unresolved source history are displayed separately." /></div>
        )}
      </SectionCard>

      <SectionCard title="Revalidation impact network" description="Interactive view of canonical event, affected pillar, claim/version and request relationships. Only relationships supplied by Temporal Trust are drawn; isolated records remain explicitly unlinked.">
        <div ref={graphViewportRef}>
          {graphActivated ? (
            <TrustIntelligenceRevalidationGraph graph={graph} />
          ) : (
            <div className="flex min-h-[260px] items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-slate-50 px-6 text-center">
              <div><div className="text-sm font-semibold text-slate-900">Impact network deferred</div><p className="mt-2 max-w-xl text-xs leading-5 text-slate-500">The interactive graph loads when this section approaches the viewport so the event register and determination details remain responsive.</p></div>
            </div>
          )}
        </div>
      </SectionCard>

      <SectionCard title="Selected event impact inspection" description="Inspect a selected source event, its recorded before/after payloads and any explicitly linked scope or requests.">
        <TriggerImpactExplorer event={selectedEvent} requests={requestRows} />
      </SectionCard>

      <SectionCard title="Event-led revalidation impact groupings" description="These event groupings organise recorded scope resolutions and requests. They are not persisted canonical revalidation cases and do not carry an independently established case lifecycle.">
        {caseRows.length ? (
          <div className="grid gap-3 lg:grid-cols-2">
            {caseRows.map((item) => (
              <article key={String(item.case_reference)} className="rounded-xl border border-slate-200 bg-white p-4">
                <div className="flex flex-wrap items-start justify-between gap-2"><div className="min-w-0"><div className="text-sm font-semibold text-slate-950">{display(item.event_type, "Temporal event")}</div><div className="mt-1 break-all text-[10px] text-slate-500">Originating event: {String(item.case_reference)}</div></div><StatusPill value="DERIVED_EVENT_GROUPING_ONLY" /></div>
                <div className="mt-3 grid grid-cols-2 gap-2"><Field label="Materiality" value={item.materiality} /><Field label="Effective at" value={presentation.formatTimestamp(item.effective_at, "Not supplied")} /><Field label="Recorded scope relationships" value={item.affected_scope_count} /><Field label="Requests on page" value={item.request_count_on_page} /><Field label="Canonical case persistence" value={item.canonical_case_persisted === true ? "ESTABLISHED" : "NOT PERSISTED"} /><Field label="Case lifecycle" value="NOT ESTABLISHED" /></div>
                <div className="mt-2 text-[10px] leading-5 text-slate-500">This is a read-model grouping by event identity, not a separately governed case record.</div>
              </article>
            ))}
          </div>
        ) : <EmptyInline title="No event-led case groupings" description="No formal Temporal Trust event was returned on this page. The current source schema does not expose standalone case records." />}
      </SectionCard>

      <div className="grid gap-5 xl:grid-cols-2">
        <SectionCard title="Evidence obligations" description="Evidence requirements are shown only when structured request metadata supplies them. Evidence acquisition and eligibility remain owned by IEC and the Evidence Registry; this page only displays canonical references supplied by those systems.">
          {evidenceObligations.length ? <div className="space-y-2">{evidenceObligations.map((item, index) => <article key={`${String(item.request_id)}:${index}`} className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-xs font-semibold text-slate-950">{display(item.title ?? item.evidence_type ?? item.requirement, "Evidence obligation")}</div><div className="mt-2 grid gap-2 sm:grid-cols-2"><Field label="Request" value={item.request_id} /><Field label="Status" value={item.status} /><Field label="Source / system" value={item.source_system ?? item.provider} /><Field label="Evidence reference" value={item.evidence_id ?? item.reference_id} /></div></article>)}</div> : <EmptyInline title="Structured evidence obligations not supplied" description="The current Temporal Trust request contract does not expose a canonical evidence-obligation register for these records. The page will not infer evidence requirements from a scope label." />}
        </SectionCard>
        <SectionCard title="Reassessment findings and determinations" description="A request status is not a reassessment outcome. This section requires a persisted assessment and an authoritative determination with validated state lineage.">
          {assessmentRecords.length ? <div className="space-y-2">{assessmentRecords.map((item, index) => <article key={`${String(item.request_id)}:${index}`} className="rounded-lg border border-slate-200 bg-white p-3"><div className="flex flex-wrap items-start justify-between gap-2"><div className="text-xs font-semibold text-slate-950">{display(item.outcome ?? item.determination ?? item.status, "Assessment record")}</div><StatusPill value={item.status ?? item.determination_status} /></div><div className="mt-2 grid gap-2 sm:grid-cols-2"><Field label="Assessment reference" value={item.assessment_reference ?? item.reference_id} /><Field label="Determination reference" value={item.determination_reference} /><Field label="Evidence status" value={item.evidence_eligibility_status} /><Field label="Resulting snapshot" value={item.resulting_snapshot_id ?? item.snapshot_id} /></div></article>)}</div> : <EmptyInline title="Reassessment determination not established" description="No canonical assessment/determination record is supplied by the current backend contract. Completed request flags alone are not treated as evidence of a new institutional state." />}
        </SectionCard>
      </div>

      <div className="grid grid-cols-1 gap-5">
        <SectionCard title="Recorded claim impact & minimum scope" description="One row per recorded claim/version/event/scope identity on the loaded pages. A recorded dependency relationship is not automatically a required reassessment. Requirement status is shown only when Temporal Trust or a persisted request explicitly supplies it.">
          {impactRows.length ? (
            <div className="space-y-3">
              <div className="max-h-[620px] overflow-auto rounded-xl border border-slate-200 bg-white">
                <table className="min-w-full text-left text-sm">
                  <thead className="sticky top-0 z-20 bg-slate-100 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-600"><tr><th className="px-3 py-3">Claim</th><th className="px-3 py-3">Trigger</th><th className="px-3 py-3">Recorded pillar links</th><th className="px-3 py-3">Recorded dependency scope</th><th className="px-3 py-3">Reassessment requirement</th><th className="px-3 py-3">Dependency / scope reference</th><th className="px-3 py-3">Request</th></tr></thead>
                  <tbody className="divide-y divide-slate-100">{visibleImpactRows.map((row) => <tr key={scopeIdentity(row)} className="hover:bg-slate-50"><td className="whitespace-nowrap px-3 py-3"><div className="font-semibold text-slate-950">Claim {String(row.claim_id ?? "—")}</div><div className="mt-1 text-xs text-slate-500">Version {String(row.version_number ?? "—")}</div></td><td className="max-w-[180px] px-3 py-3"><div className="break-words text-xs font-medium text-slate-800">{display(row.trigger_family ?? row.event_type)}</div><div className="mt-1 break-all text-[10px] text-slate-400">{String(row.event_id ?? "")}</div></td><td className="max-w-[180px] px-3 py-3 text-xs text-slate-700">{records(row.affected_pillars).map((pillar) => display(pillar)).join(" · ") || (Array.isArray(row.affected_pillars) ? row.affected_pillars.map((value) => display(value)).join(" · ") : display(row.affected_pillars))}</td><td className="px-3 py-3 text-xs text-slate-700">{display(row.minimum_scope)}</td><td className="px-3 py-3"><StatusPill value={explicitScopeRequirement(row) === true ? "REQUIRED" : explicitScopeRequirement(row) === false ? "NOT_REQUIRED" : "NOT_ESTABLISHED"} /><div className="mt-1 text-[9px] text-slate-500">{display(row.requirement_basis, row.request_status ? "Persisted Temporal Trust request" : "No explicit requirement supplied")}</div></td><td className="px-3 py-3"><div className="text-xs font-medium text-slate-800">{display(row.dependency_type)}</div><div className="mt-1 max-w-[220px] break-all text-[10px] text-slate-500">{display(row.dependency_key)}</div><div className="mt-1 break-all text-[9px] text-slate-400">{String(row.scope_key ?? "Scope identity not supplied")}</div></td><td className="px-3 py-3"><StatusPill value={row.request_status ?? "No linked request"} /></td></tr>)}</tbody>
                </table>
              </div>
              <DetailPagination label="claim impact and scope records" total={impactRows.length} page={safeImpactDetailPage} onPageChange={(nextPage) => updateDetailPage("impact", nextPage)} />
            </div>
          ) : (
            <EmptyInline title="No affected claim scope recorded" description="No explicit event resolution or persisted request currently establishes an affected claim/version. This is different from establishing that no claims are affected." />
          )}
          <div className="mt-4 rounded-xl border border-blue-100 bg-blue-50/60 p-3.5">
            <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-blue-900">Recorded minimum-scope values</div>
            {scopes.length ? <div className="mt-2 flex flex-wrap gap-2">{scopes.map((scope) => <span key={scope} className="rounded-full border border-blue-200 bg-white px-3 py-1.5 text-xs font-medium text-blue-950">{display(scope)}</span>)}</div> : <p className="mt-2 text-sm leading-6 text-blue-900">No recorded minimum-scope value was supplied by the current source records.</p>}
          </div>
        </SectionCard>

        <SectionCard title="Revalidation request queue" description="Scope determination and request execution are separate. This queue shows persisted request records and their source-defined status.">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block"><span className="mb-1.5 block text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Find a request</span><input value={requestSearch} onChange={(event) => setRequestSearch(event.target.value)} placeholder="Request, event, claim or scope" className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm outline-none focus:border-cyan-500 focus:ring-2 focus:ring-cyan-100" /></label>
            <div><span className="mb-1.5 block text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Request state</span><div className="flex flex-wrap gap-1.5">{(["open", "completed", "other", "all"] as RequestFilter[]).map((filter) => <button key={filter} type="button" onClick={() => setRequestFilter(filter)} aria-pressed={requestFilter === filter} className={`rounded-lg border px-2.5 py-2 text-[10px] font-semibold uppercase tracking-wide ${requestFilter === filter ? "border-slate-950 bg-slate-950 text-white" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}>{filter === "all" ? "All" : filter}</button>)}</div></div>
          </div>
          <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-6">{["OPEN", "COMPLETED", "CANCELLED", "FAILED", "EXPIRED", "SUPERSEDED"].map((status) => <div key={status} className="rounded-lg border border-slate-200 bg-slate-50 p-3"><div className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-500">{display(status)}</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{Number(statusCounts[status] ?? requestRows.filter((item) => rawState(item.status) === status).length)}</div></div>)}</div>
          {filteredRequests.length ? <div className="mt-4 max-h-[450px] space-y-2 overflow-auto pr-1">{filteredRequests.map((request) => <article key={String(request.request_id)} className="rounded-xl border border-slate-200 bg-white p-3.5 transition hover:border-cyan-200 hover:shadow-sm"><div className="flex flex-wrap items-start justify-between gap-2"><div className="min-w-0"><div className="break-all text-xs font-semibold text-slate-950">{String(request.request_id ?? "Request ID not supplied")}</div><div className="mt-1 text-xs text-slate-500">Claim {String(request.claim_id ?? "—")} · Version {String(request.version_number ?? "—")}</div></div><StatusPill value={request.status} /></div><div className="mt-3 grid gap-2 sm:grid-cols-2"><Field label="Minimum scope" value={request.scope} /><Field label="Dependency" value={`${display(asRecord(request.metadata).dependency_type)} · ${display(asRecord(request.metadata).dependency_key)}`} /><Field label="Created" value={presentation.formatTimestamp(request.created_at, "Timestamp not supplied")} /><Field label="Scope identity" value={request.scope_key ?? asRecord(request.metadata).scope_key} /></div>{request.completed_at ? <div className="mt-2"><Field label="Completed" value={presentation.formatTimestamp(request.completed_at, "Timestamp not supplied")} /></div> : null}{Array.isArray(request.reasons) && request.reasons.length ? <p className="mt-3 text-xs leading-5 text-slate-600">{request.reasons.map((reason) => display(reason)).join(" · ")}</p> : null}</article>)}</div> : <div className="mt-4"><EmptyInline title="No matching revalidation requests" description="No persisted request matches this state filter, search and history window. A planned scope without a request remains a planned scope, not an issued work item." /></div>}
        </SectionCard>
      </div>

      <SectionCard title="Revalidation lifecycle & historical impact" description="Recorded Temporal Trust event and persisted request timestamps are displayed as a chronology. Stages are not invented when the source has not recorded them.">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div><div className="text-sm font-semibold text-slate-950">Recorded operational history</div><p className="mt-1 text-xs leading-5 text-slate-500">{timeline.length} event/request record(s) in the selected time window. Order is based on source timestamps. Results are shown in batches of up to 50.</p></div>
          <WindowControl value={timeWindow} onChange={updateTimeWindow} />
        </div>
        {timeline.length ? (
          <div className="space-y-3">
            <div className="max-h-[620px] overflow-auto rounded-xl border border-slate-200 bg-white">
              <table className="min-w-full text-left text-sm">
                <thead className="sticky top-0 z-20 bg-slate-100 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-600"><tr><th className="whitespace-nowrap px-3 py-3">Recorded at</th><th className="px-3 py-3">Record type</th><th className="px-3 py-3">Event / request</th><th className="px-3 py-3">Source / detail</th><th className="px-3 py-3">Status</th><th className="px-3 py-3">Reference</th></tr></thead>
                <tbody className="divide-y divide-slate-100">
                  {visibleTimeline.map((item) => (
                    <tr key={item.key} className="align-top hover:bg-slate-50">
                      <td className="whitespace-nowrap px-3 py-3 text-xs text-slate-600">{presentation.formatTimestamp(item.timestamp, "Timestamp not supplied")}</td>
                      <td className="px-3 py-3 text-[10px] font-semibold uppercase tracking-wide text-slate-600">{item.type === "event" ? "Temporal event" : "Request"}</td>
                      <td className="min-w-[180px] px-3 py-3 text-xs font-semibold text-slate-950">{item.title}</td>
                      <td className="min-w-[180px] px-3 py-3 text-xs leading-5 text-slate-600">{item.detail}</td>
                      <td className="px-3 py-3"><StatusPill value={item.status} /></td>
                      <td className="max-w-[220px] break-all px-3 py-3 text-[10px] leading-4 text-slate-500">{item.reference || "Not supplied"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <DetailPagination label="historical event and request records" total={timeline.length} page={safeTimelineDetailPage} onPageChange={(nextPage) => updateDetailPage("timeline", nextPage)} />
          </div>
        ) : <EmptyInline title="No retained event/request timeline" description="No source event or request timestamp was returned for this time window. Historical state is not inferred from the current determination alone." />}
      </SectionCard>

      <SectionCard title="Event-bound temporal lineage" description="Previous/observed state and snapshot references are shown only when explicitly present in the source event payload. A ledger timestamp is not treated as a canonical snapshot timestamp.">
        {temporalLineage.length ? (
          <div className="space-y-3">
            <div className="max-h-[620px] overflow-auto rounded-xl border border-slate-200 bg-white">
              <table className="min-w-full text-left text-sm">
                <thead className="sticky top-0 z-20 bg-slate-100 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-600"><tr><th className="px-3 py-3">Event</th><th className="px-3 py-3">Lineage status</th><th className="px-3 py-3">Prior source state</th><th className="px-3 py-3">Observed source state</th><th className="px-3 py-3">Prior snapshot</th><th className="px-3 py-3">Resulting snapshot</th><th className="px-3 py-3">Effective at</th><th className="px-3 py-3">Observed at</th><th className="px-3 py-3">Recorded impact</th></tr></thead>
                <tbody className="divide-y divide-slate-100">
                  {visibleTemporalLineage.map((item, index) => (
                    <tr key={`${String(item.event_id ?? "event")}:${index}`} className="align-top hover:bg-slate-50">
                      <td className="min-w-[180px] px-3 py-3"><div className="text-xs font-semibold text-slate-950">{display(item.event_type, "Temporal event")}</div><div className="mt-1 break-all text-[10px] text-slate-500">{String(item.event_id ?? "Not supplied")}</div></td>
                      <td className="px-3 py-3"><StatusPill value={item.snapshot_lineage_status ?? "NOT_ESTABLISHED"} /></td>
                      <td className="px-3 py-3 text-xs text-slate-700">{display(item.prior_state)}</td>
                      <td className="px-3 py-3 text-xs text-slate-700">{display(item.observed_state)}</td>
                      <td className={item.prior_snapshot_id ? "max-w-[180px] break-all px-3 py-3 text-[10px] text-slate-600" : "whitespace-nowrap px-3 py-3 text-[10px] text-slate-600"}>{display(item.prior_snapshot_id)}</td>
                      <td className="max-w-[180px] break-all px-3 py-3 text-[10px] text-slate-600">{display(item.resulting_snapshot_id)}</td>
                      <td className="whitespace-nowrap px-3 py-3 text-xs text-slate-600">{presentation.formatTimestamp(item.effective_at, "Not supplied")}</td>
                      <td className="whitespace-nowrap px-3 py-3 text-xs text-slate-600">{presentation.formatTimestamp(item.observed_at, "Not supplied")}</td>
                      <td className="whitespace-nowrap px-3 py-3 text-[10px] text-slate-600">{Number(item.affected_scope_count ?? 0)} scope · {Array.isArray(item.request_ids_on_page) ? item.request_ids_on_page.length : 0} requests</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <DetailPagination label="event-bound lineage records" total={temporalLineage.length} page={safeLineageDetailPage} onPageChange={(nextPage) => updateDetailPage("lineage", nextPage)} />
          </div>
        ) : <EmptyInline title="Event-bound snapshot lineage not established" description="The current event records do not expose linked prior/resulting canonical snapshot references. The page keeps source-event chronology separate from institutional state history." />}
      </SectionCard>

      <div className="grid grid-cols-1 gap-5">
        <SectionCard title="Historical state impact" description="Compare states recorded in the selected trigger and request lineage, without claiming that a request itself completed verification.">
          {selectedEvent ? (
            <div className="space-y-3">
              <div className="grid gap-3 sm:grid-cols-2"><Field label="Prior source state" value={asRecord(selectedEvent.before_state).current_state ?? asRecord(selectedEvent.before_state).state ?? asRecord(selectedEvent.before_state).verification_state} /><Field label="After source state" value={asRecord(selectedEvent.after_state).current_state ?? asRecord(selectedEvent.after_state).state ?? asRecord(selectedEvent.after_state).verification_state} /></div>
              <div className="grid gap-3 sm:grid-cols-2"><Field label="Source event timestamp" value={presentation.formatTimestamp(eventTime(selectedEvent), "Timestamp not supplied")} /><Field label="Materiality determination" value={selectedEvent.materiality} /></div>
              <div className="rounded-xl border border-blue-100 bg-blue-50/60 p-3.5 text-sm leading-6 text-blue-950">The selected event records a source transition. A new current verification state is established only when the canonical verification and materialization path supplies it.</div>
            </div>
          ) : (
            <div className="space-y-3"><div className="grid gap-3 sm:grid-cols-2"><Field label="Prior institutional state" value={asRecord(baseData.rationale).prior_state ?? asRecord(baseData.temporal_context).prior_state} /><Field label="Current institutional state" value={asRecord(baseData.rationale).current_state ?? asRecord(baseData.temporal_context).current_state} /></div><EmptyInline title="Select an event for before/after impact" description="The page will not associate a general prior state with a trigger unless the source provides a direct event or snapshot reference." /></div>
          )}
        </SectionCard>
        <SectionCard title="Determination basis & data ownership" description="The source and limitations behind the current revalidation view.">
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            <Field label="Determination" value={determination.label} emphasize />
            <Field label="Determination basis" value={determination.basis} />
            <Field label="Canonical owner" value="Temporal Trust" />
            <Field label="Operational read mode" value={operations.read_mode ?? "Materialized view only"} />
            <Field label="Latest formal event reference" value={eventRows.length ? eventRows[eventRows.length - 1].event_id : baseData.last_event_id} />
            <Field label="Latest formal event effective at" value={eventRows.length ? presentation.formatTimestamp(eventTime(eventRows[eventRows.length - 1]), "Timestamp not supplied") : "Not established"} />
            <Field label="Formal event records in ledger" value={asRecord(operations.event_ledger_diagnostics).formal_event_count ?? 0} />
            <Field label="State observations retained" value={asRecord(operations.event_ledger_diagnostics).state_observation_count ?? 0} />
            <Field label="Analytical observations excluded" value={asRecord(operations.event_ledger_diagnostics).analytical_observation_count ?? 0} detail="Includes event types explicitly classified as observation registration; they are not formal revalidation triggers." />
            <Field label="Total temporal ledger records" value={asRecord(operations.event_ledger_diagnostics).total_event_count ?? 0} />
          </div>
          {limitations.length ? <div className="mt-4"><Limitations items={limitations} /></div> : null}
          <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50/70 p-3.5 text-xs leading-5 text-amber-950">Unknown, missing and unresolved values are not converted into negative findings. Trigger classification, materiality, affected scope and request lifecycle remain source-owned.</div>
        </SectionCard>
      </div>

      <SectionCard title="Workspace API batch pagination" description="Workspace event and request registers are fetched in API batches. The detail sections above independently display up to 50 records per local page; these controls advance the underlying workspace batch.">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="text-xs leading-5 text-slate-600">Workspace batch {pageIndex + 1} of {totalPages} · {eventTotal} formal Temporal Trust events · {requestTotal} persisted requests · {pageSize} records per API register batch.</div>
          <div className="flex items-center gap-2">
            <button type="button" disabled={pageIndex <= 0 || !onPageChange} onClick={() => onPageChange?.(Math.max(0, pageIndex - 1))} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 disabled:cursor-not-allowed disabled:opacity-40">Previous</button>
            <button type="button" disabled={!hasNextPage || !onPageChange} onClick={() => onPageChange?.(pageIndex + 1)} className="rounded-lg border border-slate-900 bg-slate-900 px-3 py-2 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40">Next</button>
          </div>
        </div>
      </SectionCard>

    </div>
  );
}
