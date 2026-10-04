"use client";

import type { ReactNode } from "react";
import { Badge, Metric, MiniTag } from "./ClaimOperationsShell";

function humanize(value: unknown): string {
  return String(value ?? "")
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function formatUiDateTime(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) return value;
  if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) {
    const dateOnly = new Date(`${trimmed}T00:00:00Z`);
    if (!Number.isNaN(dateOnly.getTime())) {
      return new Intl.DateTimeFormat("en-GB", {
        timeZone: "Africa/Nairobi",
        day: "2-digit",
        month: "short",
        year: "numeric",
      }).format(dateOnly);
    }
  }
  const normalized = trimmed
    .replace(/\s+EAT$/i, "")
    .replace(/\s+GMT([+-])(\d{1,2})$/i, (_m, sign: string, hour: string) => `${sign}${hour.padStart(2, "0")}:00`);
  const parsed = new Date(/Z$|[+-]\d{2}:\d{2}$/.test(normalized) ? normalized : `${normalized}Z`);
  if (Number.isNaN(parsed.getTime())) return humanize(value);
  return `${new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Nairobi",
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(parsed)} EAT`;
}

function displayText(value: unknown): string {
  if (value == null) return "Not supplied";
  if (Array.isArray(value)) {
    return value.map((item) => displayText(item)).filter(Boolean).join(" · ");
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>).slice(0, 12);
    return entries
      .map(([key, item]) => `${labelize(key)}: ${displayText(item)}`)
      .join(" · ");
  }
  if (typeof value !== "string") return String(value);

  let text = value.replace(/\s+/g, " ").trim();
  if (!text) return "Not supplied";

  const observationMatches = Array.from(text.matchAll(/(?:timestamp|Timestamp)\s*[:=]\s*["']?([0-9]{4}-[0-9]{2}-[0-9]{2}(?:T|\s+)[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:Z|[+-]\d{2}:\d{2})?(?:\s+(?:GMT[+-]\d{1,2}|EAT))?)["']?[\s,;·\-]+(?:value|Value)\s*[:=]\s*["']?(-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)["']?/g));
  if (observationMatches.length >= 2) {
    const first = observationMatches[0];
    const last = observationMatches[observationMatches.length - 1];
    return `${observationMatches.length} observations · first ${formatUiDateTime(String(first[1]))} = ${humanize(first[2])} · latest ${formatUiDateTime(String(last[1]))} = ${humanize(last[2])}`;
  }

  const pairMatches = Array.from(text.matchAll(/(?:^|[,;]\s*)["']?([A-Za-z0-9_. -]+)["']?\s*:\s*(?:(['"])(.*?)\2|([^,;}]+))/g));
  if (pairMatches.length >= 2 && text.includes(":")) {
    text = pairMatches
      .map((match) => `${labelize(match[1].trim())}: ${displayText((match[3] ?? match[4] ?? "").trim())}`)
      .join(" · ");
  } else {
    text = text
      .replace(/\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?(?:\s+(?:GMT[+-]\d{1,2}|EAT))?\b/g, (match) => formatUiDateTime(match))
      .replace(/\b\d{4}-\d{2}-\d{2}\b/g, (match) => formatUiDateTime(match))
      .replace(/[{}\[\]]/g, "")
      .replace(/\s*,\s*(?!\d)/g, " · ")
      .replace(/\b([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\b/gi, (match) => labelize(match));
  }

  return text.replace(/\s*,\s*(?!\d)/g, " · ").replace(/\s{2,}/g, " ").trim();
}

function labelize(value: unknown): string {
  return humanize(value).replace(/\b\w/g, (match) => match.toUpperCase());
}

function displayList(value: unknown): string[] {
  return Array.isArray(value) ? value.map(humanize).filter(Boolean) : [];
}

function technicalValue(label: string, value: unknown): string {
  if (value == null || String(value).trim() === "") return "Not supplied";
  const normalizedLabel = humanize(label).toLowerCase();
  if (normalizedLabel.includes("at") || normalizedLabel.includes("timestamp") || normalizedLabel.includes("effective")) {
    const raw = String(value);
    if (/^\d{4}-\d{2}-\d{2}/.test(raw) || /^\d{10,13}$/.test(raw)) {
      return formatUiDateTime(raw);
    }
  }
  return displayText(value);
}

export function InstitutionalMetricCard({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return <Metric label={label} value={value} detail={detail} />;
}

export function TechnicalIdentifier({ label, value }: { label: string; value: unknown }) {
  const text = technicalValue(label, value);
  return (
    <div className="min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-slate-50 p-3">
      <div className="break-words text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">{label}</div>
      <div className="mt-1 break-words text-xs leading-5 text-slate-800">{text}</div>
    </div>
  );
}

export function FindingRecordCard({ record, index }: { record: Record<string, unknown>; index: number }) {
  const materiality = humanize(record.materiality ?? "NOT_STATED").toUpperCase();
  const tone = materiality === "HIGH" || materiality === "CRITICAL" ? "warning" : "neutral";
  const title = humanize(record.title ?? record.finding_type ?? "Finding");
  const findingLines = [
    ["Evidence Basis", record.evidence_basis],
    ["Analytical Basis", record.analytical_basis],
    ["Reasoning Basis", record.reasoning_basis],
    ["Verification Impact", record.verification_impact],
    ["Trust Impact", record.trust_impact],
    ["Revalidation Impact", record.revalidation_impact],
    ["Affected Metrics", displayList(record.affected_metrics).join(", ")],
    ["Affected Evidence", displayList(record.affected_evidence).join(", ")],
    ["Recommendation", record.recommendation],
  ].filter(([, value]) => value != null && String(value).trim() !== "") as Array<[string, unknown]>;
  const rawLineage = record.lineage && typeof record.lineage === "object"
    ? Object.entries(record.lineage as Record<string, unknown>)
    : [];
  const lineage = rawLineage.filter(([key]) => ![
    "version_number",
    "source_profile",
    "profile_version",
    "contract_version",
    "engine_version",
  ].includes(key));

  return (
    <article className="min-w-0 px-4 py-4" data-finding-index={index}>
      <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 break-words text-sm font-semibold text-slate-900">{title}</div>
        <Badge value={materiality} tone={tone} />
      </div>
      {record.observation != null ? <div className="mt-2 break-words text-sm leading-6 text-slate-700">{displayText(record.observation)}</div> : null}
      {record.analytical_signal != null ? <div className="mt-2 break-words text-sm leading-6 text-slate-700"><span className="font-semibold">Analytical signal:</span> {displayText(record.analytical_signal)}</div> : null}
      {record.decision_dimension != null ? (
        <div className="mt-2 flex flex-wrap gap-2">
          <MiniTag value={`Decision dimension · ${displayText(record.decision_dimension)}`} tone="info" />
        </div>
      ) : null}
      {record.generated_at != null ? (
        <div className="mt-2 text-[11px] text-slate-500">Observed/generated · {displayText(record.generated_at)}</div>
      ) : null}
      {record.status != null || record.confidence != null ? (
        <div className="mt-2 flex flex-wrap gap-2">
          {record.status != null ? <MiniTag value={`Status · ${humanize(record.status)}`} tone="info" /> : null}
          {record.confidence != null ? <MiniTag value={`Confidence · ${humanize(record.confidence)}`} /> : null}
        </div>
      ) : null}

      {findingLines.length || lineage.length ? (
        <details className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3">
          <summary className="cursor-pointer break-words text-xs font-semibold text-slate-700">Inspect finding details</summary>
          <div className="mt-3 grid gap-2 md:grid-cols-2">
            {findingLines.map(([label, value]) => (
              <div key={label} className="min-w-0 overflow-hidden rounded-lg border border-slate-200 bg-white p-3">
                <div className="break-words text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">{label}</div>
                <div className="mt-1 break-words text-xs leading-5 text-slate-700">{displayText(value)}</div>
              </div>
            ))}
          </div>
          {lineage.length ? (
            <div className="mt-2 grid gap-2 md:grid-cols-2">
              {lineage.map(([key, value]) => <TechnicalIdentifier key={key} label={labelize(key)} value={value} />)}
            </div>
          ) : null}
        </details>
      ) : null}
    </article>
  );
}

export function RelationshipEdgeCard({ edge }: { edge: Record<string, unknown> }) {
  const stateRaw = String(edge.state ?? "NOT_STATED").toUpperCase();
  const state = humanize(stateRaw);
  const tone = ["SUPPORTED", "MATERIALIZED", "COMPUTED", "OBSERVED", "REQUIRED", "SUPPORTING"].includes(stateRaw) ? "success" : stateRaw.includes("LIMIT") || stateRaw === "INCONCLUSIVE" ? "warning" : "neutral";
  const source = humanize(edge.source ?? "CLAIM");
  const target = humanize(edge.target ?? "TARGET");
  const relationship = humanize(edge.relationship ?? "RELATED_TO");

  return (
    <details className="min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-slate-50 p-3">
      <summary className="cursor-pointer list-none">
        <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="break-words text-sm font-semibold text-slate-900">{source} <span className="text-slate-400">→</span> {target}</div>
            <div className="mt-1 break-words text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">{relationship}</div>
          </div>
          <Badge value={state} tone={tone} />
        </div>
      </summary>
      <div className="mt-3 grid gap-2 md:grid-cols-2">
        {edge.basis != null ? <TechnicalIdentifier label="Basis" value={edge.basis} /> : null}
        {edge.generated_at != null ? <TechnicalIdentifier label="Generated At" value={edge.generated_at} /> : null}
        {edge.claim_id != null ? <TechnicalIdentifier label="Claim" value={`#${edge.claim_id}`} /> : null}
        {edge.verification_basis != null ? <TechnicalIdentifier label="Verification Basis" value={Array.isArray(edge.verification_basis) ? edge.verification_basis.join(", ") : edge.verification_basis} /> : null}
      </div>
    </details>
  );
}

export function TrustContributionPanel({ value, children }: { value: Record<string, unknown>; children?: ReactNode }) {
  const drivers = displayList(value.drivers);
  return (
    <div className="min-w-0 overflow-hidden rounded-2xl border border-blue-200 bg-blue-50 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="break-words text-[11px] font-semibold uppercase tracking-[0.14em] text-blue-900">Bounded trust contribution</div>
        <Badge value={humanize(value.scope ?? "CLAIM LEVEL CONTRIBUTION")} tone="info" />
      </div>
      {value.interpretation ? <div className="mt-2 break-words text-sm leading-6 text-blue-950">{String(value.interpretation)}</div> : null}
      {drivers.length ? <div className="mt-3 flex flex-wrap gap-2">{drivers.map((driver) => <MiniTag key={driver} value={driver} tone="info" />)}</div> : null}
      {children}
    </div>
  );
}

export function PublicDisclosurePanel({ value }: { value: Record<string, unknown> }) {
  const blocked = displayList(value.blocked_fields);
  const conditions = displayList(value.blocking_conditions);
  const permitted = displayList(value.permitted_fields);
  return (
    <div className="min-w-0 overflow-hidden rounded-2xl border border-emerald-200 bg-emerald-50 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="break-words text-[11px] font-semibold uppercase tracking-[0.14em] text-emerald-900">Bounded public disclosure</div>
          <div className="mt-1 break-words text-sm leading-6 text-emerald-950">Public exposure remains bounded by lifecycle, visibility, disclosure class and current verification state.</div>
        </div>
        <Badge value={value.disclosure_eligible === true ? "ELIGIBLE" : "RESTRICTED"} tone={value.disclosure_eligible === true ? "success" : "warning"} />
      </div>
      <div className="mt-4 grid gap-3 md:grid-cols-3">
        {[
          ["Currentness", humanize(value.currentness ?? "NOT_ESTABLISHED")],
          ["Lifecycle Dependency", humanize(value.lifecycle_dependency ?? "NOT_SUPPLIED")],
          ["Posture", humanize(value.current_posture ?? value.materialization_status ?? "NOT_ESTABLISHED")],
        ].map(([label, item]) => (
          <div key={label} className="min-w-0 rounded-xl border border-emerald-200 bg-white p-4">
            <div className="break-words text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">{label}</div>
            <div className="mt-2 break-words text-base font-semibold leading-6 text-slate-950">{item}</div>
          </div>
        ))}
      </div>
      <div className="mt-4 grid min-w-0 gap-4 md:grid-cols-2 xl:grid-cols-3">
        <div className="min-w-0 rounded-xl border border-emerald-200 bg-white p-4">
          <div className="break-words text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Permitted</div>
          <div className="mt-2 flex min-w-0 flex-wrap gap-2">{permitted.length ? permitted.map((x) => <MiniTag key={x} value={x} tone="success" />) : <span className="text-xs text-slate-500">None supplied</span>}</div>
        </div>
        <div className="min-w-0 rounded-xl border border-emerald-200 bg-white p-4">
          <div className="break-words text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Blocked</div>
          <div className="mt-2 flex min-w-0 flex-wrap gap-2">{blocked.length ? blocked.map((x) => <MiniTag key={x} value={x} tone="warning" />) : <span className="text-xs text-slate-500">None supplied</span>}</div>
        </div>
        <div className="min-w-0 rounded-xl border border-emerald-200 bg-white p-4 md:col-span-2 xl:col-span-1">
          <div className="break-words text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Conditions</div>
          <div className="mt-2 space-y-2">{conditions.length ? conditions.map((x) => <div key={x} className="break-words rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-900">{x}</div>) : <span className="text-xs text-slate-500">No blocking condition supplied</span>}</div>
        </div>
      </div>
    </div>
  );
}

export function RevalidationPanel({ value }: { value: Record<string, unknown> }) {
  const triggers = displayList(value.revalidation_triggers);
  const suppliedImpact = value.revalidation_impact ?? value.revalidation_trigger;
  const impact = suppliedImpact != null && String(suppliedImpact).trim()
    ? humanize(suppliedImpact)
    : triggers.length
      ? "Revalidation impact is represented by the materialized triggers below."
      : "No revalidation impact supplied.";
  return (
    <div className="min-w-0 overflow-hidden rounded-2xl border border-amber-200 bg-amber-50 p-4">
      <div className="break-words text-[11px] font-semibold uppercase tracking-[0.14em] text-amber-900">Revalidation posture</div>
      <div className="mt-2 break-words text-sm leading-6 text-amber-950">{impact}</div>
      {triggers.length ? <div className="mt-3 flex flex-wrap gap-2">{triggers.map((x) => <MiniTag key={x} value={x} tone="warning" />)}</div> : null}
    </div>
  );
}
