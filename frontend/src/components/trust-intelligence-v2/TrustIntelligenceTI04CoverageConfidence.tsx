"use client";

import { useState, type ReactNode } from "react";
import TrustIntelligenceTI04MonitoringGraphs from "./TrustIntelligenceTI04MonitoringGraphs";

type Value = Record<string, unknown>;
type ViewKey = "coverage" | "confidence" | "readiness";
type Props = {
  data: Value;
  graphs?: Value;
  methodologyVersion?: unknown;
  workspaceId?: number;
};

function isRecord(value: unknown): value is Value {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

function record(...values: unknown[]): Value {
  for (const value of values) {
    if (isRecord(value) && Object.keys(value).length > 0) return value;
  }
  return {};
}

function mergeRecords(...values: unknown[]): Value {
  return values.reduce<Value>((merged, value) => ({ ...merged, ...(isRecord(value) ? value : {}) }), {});
}

function arrayValues(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function uniqueItems(...collections: unknown[]): unknown[] {
  const seen = new Set<string>();
  const result: unknown[] = [];
  for (const item of collections.flatMap(arrayValues)) {
    const key = typeof item === "string" ? item.trim().toLowerCase() : JSON.stringify(item);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    result.push(item);
  }
  return result;
}

function safeArrayRecords(value: unknown): Value[] {
  return Array.isArray(value) ? value.filter(isRecord) : [];
}

function text(value: unknown, fallback = "Not established"): string {
  if (value === null || value === undefined || value === "") return fallback;
  return typeof value === "string" ? value : String(value);
}

function display(value: unknown, fallback = "Not established"): string {
  const source = text(value, "").trim();
  if (!source) return fallback;
  const machineToken = source.includes("_") || source === source.toUpperCase();
  const raw = (machineToken ? source.replace(/[_-]+/g, " ") : source.replace(/_/g, " "))
    .replace(/\bV[12]\b/gi, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (!raw) return fallback;
  return raw
    .toLowerCase()
    .replace(/\b\w/g, (character) => character.toUpperCase())
    .replace(/\bTvs\b/g, "TVS")
    .replace(/\bUcs\b/g, "UCS")
    .replace(/\bDas\b/g, "DAS")
    .replace(/\bTps\b/g, "TPS")
    .replace(/\bTi\b/g, "TI");
}

function sentenceCase(value: string): string {
  const cleaned = value.replace(/_/g, " ").replace(/\bV[12]\b/gi, " ").replace(/\s+/g, " ").trim();
  if (!cleaned) return "";
  return cleaned.toLowerCase().replace(/^./, (character) => character.toUpperCase())
    .replace(/\btvs\b/gi, "TVS")
    .replace(/\bucs\b/gi, "UCS")
    .replace(/\bdas\b/gi, "DAS")
    .replace(/\btps\b/gi, "TPS")
    .replace(/\bti\b/gi, "TI")
    .replace(/\btemporal trust\b/gi, "Temporal Trust")
    .replace(/\btrust intelligence\b/gi, "Trust Intelligence")
    .replace(/\bclaim operations\b/gi, "Claim Operations");
}

function readableText(value: unknown, fallback = "Not established"): string {
  const raw = text(value, "").trim();
  if (!raw) return fallback;
  const normalized = raw.replace(/_/g, " ").replace(/\bV[12]\b/gi, " ").replace(/\s+/g, " ").trim();
  if (!normalized) return fallback;
  const isMachineToken = raw.includes("_") || raw === raw.toUpperCase() || /^[A-Z0-9]+(?:[-:][A-Z0-9]+)+$/.test(raw);
  const isLongSentence = normalized.length > 55 && /[.!?;:]/.test(normalized);
  if (isMachineToken) return display(normalized, fallback);
  if (isLongSentence) return sentenceCase(normalized);
  return normalized;
}

function readableReference(value: unknown, fallback = "Reference not supplied"): string {
  const raw = text(value, "").trim();
  if (!raw) return fallback;

  const ucs = raw.match(/^ucs-v\d+:(\d+):(\d+):registry-workspace-(\d+):claim-(\d+):type-([a-z_]+)/i);
  if (ucs) return `Canonical snapshot · Claim ${ucs[4] || ucs[1]} · Record ${ucs[2]} · Workspace ${ucs[3]} · ${display(ucs[5])}`;

  const state = raw.match(/^state:([a-f0-9-]+)/i);
  if (state) return `Assessment state reference · ${state[1].slice(0, 12)}`;

  const certificate = raw.match(/^(?:TVS\d*|VERIFICATION)[-:]([a-f0-9]{8,})$/i);
  if (certificate) return `Verification certificate · ${certificate[1].slice(0, 12)}`;

  const cleaned = raw
    .replace(/_/g, " ")
    .replace(/(?:^|[-\s])v[12](?=[-\s:.]|$)/gi, " ")
    .replace(/\s+/g, " ")
    .trim();
  return display(cleaned, fallback);
}

function numberValue(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function countFrom(value: unknown, fallbackArray?: unknown): number | null {
  if (value !== undefined) return numberValue(value);
  if (Array.isArray(fallbackArray)) return fallbackArray.length;
  return null;
}

function countText(value: unknown): string {
  const parsed = numberValue(value);
  return parsed === null ? "Not established" : String(parsed);
}

function countPhrase(value: unknown, singular: string, plural: string): string {
  const count = numberValue(value);
  if (count === null) return `${singular} count not established`;
  return `${count} ${count === 1 ? singular : plural}`;
}

function humanizeListText(value: unknown): string {
  let raw = text(value, "").trim();
  if (!raw) return "";
  raw = raw.replace(/\s*\(\s*LIMITED(?:[_\s]+)OR(?:[_\s]+)CONDITIONAL\s*\)/gi, "");
  if (/^LIMITED(?:[_\s]+)OR(?:[_\s]+)CONDITIONAL\.?$/i.test(raw)) {
    return "Verification posture is limited or conditional.";
  }
  const pillarTrace = raw.match(/every required pillar posture is ESTABLISHED:\s*observed\s+(\d+),\s*required\s+(\d+)\.?\s*(\d+)\s+pillar\(s\)\s+have\s+a\s+LIMITED\s+canonical\s+posture\.?/i);
  if (pillarTrace) {
    const affected = Number(pillarTrace[3]);
    return `Pillars with an established posture: ${pillarTrace[1]} of ${pillarTrace[2]}. ${affected} ${affected === 1 ? "pillar has" : "pillars have"} a limited canonical posture.`;
  }
  const normalized = raw.replace(/_/g, " ").replace(/\bV[12]\b/gi, " ").replace(/\s+/g, " ").trim();
  if (normalized.length > 55 && /[.!?;:]/.test(normalized)) return sentenceCase(normalized);
  if (normalized === normalized.toUpperCase()) return display(normalized);
  return normalized;
}

function stateTone(value: unknown): string {
  const key = text(value, "").toUpperCase().replace(/[\s-]+/g, "_");
  if (["CURRENT", "COMPLETE", "AVAILABLE", "HEALTHY", "READY", "SUPPORTED", "ESTABLISHED", "STRONG", "NONE_ESTABLISHED", "NOT_REQUIRED"].includes(key)) {
    return "border-emerald-200 bg-emerald-50 text-emerald-900";
  }
  if (["LIMITED", "CONDITIONAL", "MODERATE", "DEVELOPING", "STALE", "WATCH", "ATTENTION_REQUIRED", "REQUIRED", "REVIEW_RECOMMENDED", "PARTIAL"].includes(key)) {
    return "border-amber-200 bg-amber-50 text-amber-950";
  }
  if (["MISSING", "UNAVAILABLE", "UNRESOLVED", "INSUFFICIENT", "BLOCKED", "ERROR", "NOT_ESTABLISHED", "PROJECTION_ERROR", "NOT_REPRESENTED", "NOT_SUPPORTED"].includes(key)) {
    return "border-rose-200 bg-rose-50 text-rose-950";
  }
  return "border-slate-200 bg-slate-50 text-slate-800";
}

function Badge({ value }: { value: unknown }) {
  return <span className={`inline-flex rounded-full border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.09em] ${stateTone(value)}`}>{display(value)}</span>;
}

function Section({
  eyebrow,
  title,
  description,
  children,
}: {
  eyebrow: string;
  title: string;
  description: string;
  children: ReactNode;
}) {
  return (
    <section className="overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-[0_18px_50px_-40px_rgba(15,23,42,0.55)]">
      <header className="border-b border-slate-200 px-6 py-5 sm:px-7">
        <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-cyan-700">{eyebrow}</div>
        <h3 className="mt-1 text-lg font-semibold tracking-tight text-slate-950">{title}</h3>
        <p className="mt-2 max-w-5xl text-sm leading-6 text-slate-500">{description}</p>
      </header>
      <div className="p-5 sm:p-7">{children}</div>
    </section>
  );
}

function Stat({ label, value, detail }: { label: string; value: ReactNode; detail?: string }) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-slate-50/70 p-4">
      <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">{label}</div>
      <div className="mt-2 break-words text-lg font-semibold tracking-tight text-slate-950">{value}</div>
      {detail ? <div className="mt-1 text-xs leading-5 text-slate-500">{detail}</div> : null}
    </div>
  );
}

function InfoItem({ label, value, detail, className = "" }: { label: string; value: unknown; detail?: string; className?: string }) {
  return (
    <div className={`rounded-2xl border border-slate-200 bg-white px-4 py-3 ${className}`}>
      <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">{label}</div>
      <div className="mt-1 break-words text-sm font-semibold text-slate-950">{readableText(value)}</div>
      {detail ? <div className="mt-1 break-words text-xs leading-5 text-slate-500">{detail}</div> : null}
    </div>
  );
}

function StringList({ items, empty = "No canonical entries are currently supplied." }: { items: unknown; empty?: string }) {
  const values = Array.from(new Set(arrayValues(items).map((item) => {
    if (!isRecord(item)) return humanizeListText(item);
    const pillar = readableText(item.pillar, "");
    const requirement = readableText(item.requirement, "");
    const issues = arrayValues(item.issues).map(humanizeListText).filter(Boolean);
    const severity = display(item.severity, "");
    const label = requirement || pillar;
    if (label && issues.length) return `${label}${pillar && requirement ? ` · ${display(pillar)}` : ""} · ${issues.join("; ")}${severity ? ` · ${display(severity)}` : ""}`;
    return humanizeListText(item.label ?? item.value ?? item.description);
  }).filter(Boolean)));
  if (!values.length) return <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50 px-4 py-4 text-sm text-slate-500">{empty}</div>;
  return (
    <div className="space-y-2">
      {values.map((item, index) => <div key={`${item}-${index}`} className="rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm leading-6 text-slate-700">{item}</div>)}
    </div>
  );
}

function ExecutiveTab({
  label,
  value,
  detail,
  status,
  active,
  onClick,
  tabId,
  panelId,
}: {
  label: string;
  value: string;
  detail: string;
  status: unknown;
  active: boolean;
  onClick: () => void;
  tabId: string;
  panelId: string;
}) {
  return (
    <button
      id={tabId}
      type="button"
      role="tab"
      aria-selected={active}
      aria-controls={panelId}
      onClick={onClick}
      className={`min-w-0 rounded-3xl border p-5 text-left transition focus:outline-none focus:ring-2 focus:ring-cyan-600 focus:ring-offset-2 ${active ? "border-cyan-300 bg-cyan-50/70 shadow-[0_16px_40px_-34px_rgba(15,23,42,0.6)]" : "border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50"}`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">{label}</div>
        <Badge value={status} />
      </div>
      <div className="mt-3 break-words text-2xl font-semibold tracking-tight text-slate-950">{value}</div>
      <div className="mt-2 text-xs leading-5 text-slate-500">{detail}</div>
    </button>
  );
}

function TraceStep({ step, index }: { step: Value; index: number }) {
  const references = arrayValues(step.references);
  const missingFields = arrayValues(step.missing_fields);
  const criteria = safeArrayRecords(step.criteria);
  const dimensions = safeArrayRecords(step.dimensions);
  const inputs = record(step.inputs);
  const hasDetail = Boolean(
    step.reference || references.length || step.required !== undefined || step.blocker_count !== undefined
    || step.trace_status || step.rule_id || step.rule_version || step.scope || step.required_transition
    || missingFields.length || Object.keys(inputs).length || criteria.length || dimensions.length
    || arrayValues(step.constraints).length || step.evaluated_at || step.generated_at
  );
  return (
    <div className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">{String(index + 1).padStart(2, "0")} · {display(step.owner, "Owner not established")}</div>
        <Badge value={step.status} />
      </div>
      <div className="mt-2 text-sm font-semibold text-slate-950">{readableText(step.step)}</div>
      {step.source ? <div className="mt-1 text-xs text-slate-600">Authoritative source: {readableText(step.source)}</div> : null}
      {step.reference ? <div className="mt-1 break-words text-xs text-slate-600">Primary reference: {readableReference(step.reference)}</div> : null}
      {references.length ? <div className="mt-1 break-words text-xs text-slate-600">References: {references.map((value) => readableReference(value)).join(" · ")}</div> : null}
      {step.claim_id !== undefined || step.version_number !== undefined ? <div className="mt-1 text-xs text-slate-600">Claim: {text(step.claim_id, "Not supplied")} · Version: {text(step.version_number, "Not supplied")}</div> : null}
      {step.required !== undefined ? <div className="mt-1 text-xs text-slate-600">Required: {countText(step.required)} · Selected: {countText(step.selected)} · Represented: {countText(step.represented)} · Current: {countText(step.current)}</div> : null}
      {step.observed_selected !== undefined || step.observed_current !== undefined ? <div className="mt-1 text-xs text-slate-600">Observed row populations — selected: {countText(step.observed_selected)} ({display(step.selected_count_consistency)}) · current: {countText(step.observed_current)} ({display(step.current_count_consistency)})</div> : null}
      {step.exceptions !== undefined ? <div className="mt-1 text-xs text-slate-600">Coverage exception records: {countText(step.exceptions)}</div> : null}
      {step.blocker_count !== undefined || step.limitation_count !== undefined ? <div className="mt-1 text-xs text-slate-600">Hard blockers: {countText(step.blocker_count)} · Material limitations: {countText(step.limitation_count)}</div> : null}
      {step.trace_status ? <div className="mt-1 text-xs text-slate-600">Determination trace: {display(step.trace_status)}</div> : null}
      {step.rule_id ? <div className="mt-1 break-words text-xs text-slate-600">Rule: {readableReference(step.rule_id)} · Version: {display(step.rule_version, "Not supplied")}</div> : null}
      {step.scope ? <div className="mt-1 break-words text-xs text-slate-600">Scope: {readableText(step.scope)}</div> : null}
      {step.scope_status ? <div className="mt-1 text-xs text-slate-600">Scope status: {display(step.scope_status)} · Purpose qualification: {display(step.purpose_qualification_status)}</div> : null}
      {step.required_transition ? <div className="mt-2 text-xs leading-5 text-slate-600">{humanizeListText(step.required_transition)}</div> : null}
      {criteria.length ? <details className="mt-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2"><summary className="cursor-pointer text-xs font-semibold text-slate-700">Inspect supplied criteria ({criteria.length})</summary><div className="mt-2 space-y-2">{criteria.map((criterion, idx) => <div key={`${text(criterion.criterion)}-${idx}`} className="rounded-lg bg-white px-2.5 py-2 text-xs"><div className="font-medium text-slate-800">{readableText(criterion.criterion)}</div><div className="mt-1 text-slate-500">Observed: {countText(criterion.observed)} · Expected: {countText(criterion.expected)} · {display(criterion.outcome_if_satisfied ?? criterion.selected_outcome)}</div></div>)}</div></details> : null}
      {dimensions.length ? <details className="mt-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2"><summary className="cursor-pointer text-xs font-semibold text-slate-700">Inspect five confidence dimensions</summary><div className="mt-2 space-y-2">{dimensions.map((dimension, idx) => <div key={`${text(dimension.key)}-${idx}`} className="rounded-lg bg-white px-2.5 py-2 text-xs"><div className="flex flex-wrap items-center justify-between gap-2"><strong className="text-slate-800">{display(dimension.label ?? dimension.key)}</strong><Badge value={dimension.condition ?? dimension.status} /></div><div className="mt-1 text-slate-600">Numerator: {countText(dimension.numerator)} · Denominator: {countText(dimension.denominator)} · Value: {display(dimension.percent, "Not established")}{dimension.percent !== undefined && dimension.percent !== null ? "%" : ""}</div><div className="mt-1 text-slate-500">Owner: {display(dimension.source_owner)} · Basis: {readableText(dimension.measurement_definition, "Not supplied")}</div></div>)}</div></details> : null}
      {Object.keys(inputs).length ? <details className="mt-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2"><summary className="cursor-pointer text-xs font-semibold text-slate-700">Inspect determination inputs</summary><pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-white p-2 text-[10px] leading-4 text-slate-600">{JSON.stringify(inputs, null, 2)}</pre></details> : null}
      {arrayValues(step.constraints).length ? <div className="mt-2 text-xs leading-5 text-amber-900">Constraints: {arrayValues(step.constraints).map((item) => humanizeListText(item)).join(" · ")}</div> : null}
      {missingFields.length ? <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-2"><div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-amber-900">Missing canonical fields</div><div className="mt-1 text-xs leading-5 text-amber-900">{missingFields.map((value) => readableText(value)).join(" · ")}</div></div> : null}
      {step.evaluated_at || step.generated_at ? <div className="mt-2 text-[10px] text-slate-500">Evaluated/generated: {formatTimestamp(step.evaluated_at ?? step.generated_at)} · Time basis: {display(step.timestamp_basis, "Not supplied")}</div> : null}
      {!hasDetail ? <div className="mt-2 text-xs leading-5 text-slate-500">The canonical owner did not supply additional inspection fields for this stage.</div> : null}
    </div>
  );
}

function CoverageExceptionRegister({ coverage }: { coverage: Value }) {
  const exceptions = safeArrayRecords(coverage.exceptions);
  const summary = record(coverage.exception_summary);
  const status = text(coverage.exceptions_evaluation_status, "NOT_ESTABLISHED").toUpperCase();
  const countValue = Object.prototype.hasOwnProperty.call(coverage, "coverage_exception_count")
    ? coverage.coverage_exception_count
    : Object.prototype.hasOwnProperty.call(summary, "record_count")
      ? summary.record_count
      : summary.count;
  const count = numberValue(countValue);
  const affectedCount = numberValue(summary.affected_requirement_count ?? coverage.coverage_exception_affected_requirement_count);
  const countEstablished = status === "ESTABLISHED" && count !== null;
  const recordMismatch = countEstablished && count !== exceptions.length;

  if (!countEstablished) {
    return (
      <div className="rounded-2xl border border-dashed border-amber-300 bg-amber-50/70 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2"><h4 className="text-sm font-semibold text-slate-950">Coverage exception register</h4><Badge value="NOT_ESTABLISHED" /></div>
        <p className="mt-2 text-sm leading-6 text-slate-700">The canonical projection does not establish whether the full required population was reconciled. An absent exception list is not interpreted as zero exceptions.</p>
        {exceptions.length ? (
          <div className="mt-3 space-y-2">
            <p className="text-xs text-slate-600">{exceptions.length} observed exception record(s) were supplied, but completeness against the full required population is not established.</p>
            {exceptions.map((item, index) => (
              <div key={`${text(item.requirement_id ?? item.pillar, "observed-exception")}-${index}`} className="rounded-xl border border-amber-200 bg-white px-3 py-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2"><span className="text-sm font-semibold text-slate-900">{readableText(item.requirement ?? item.pillar ?? item.requirement_id)}</span><Badge value={item.state ?? "NOT_ESTABLISHED"} /></div>
                <p className="mt-1 text-xs leading-5 text-slate-700">{arrayValues(item.issues).map(humanizeListText).filter(Boolean).join("; ") || "Reason not established."}</p>
              </div>
            ))}
          </div>
        ) : null}
      </div>
    );
  }

  if (count === 0 && exceptions.length === 0) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-slate-50/70 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2"><h4 className="text-sm font-semibold text-slate-950">Coverage exception register</h4><Badge value="0 ESTABLISHED" /></div>
        <p className="mt-2 text-sm leading-6 text-slate-600">No coverage exceptions are established for the evaluated required-dependency population. Verification quality and dependency limitations are evaluated separately under Confidence and Readiness.</p>
      </div>
    );
  }

  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-sm font-semibold text-slate-950">Coverage exception register</h4>
        <div className="flex flex-wrap items-center gap-2"><Badge value={`${count} exception record(s)`} />{affectedCount !== null ? <span className="text-xs text-slate-500">Affects {affectedCount} requirement(s)</span> : null}</div>
      </div>
      {recordMismatch ? <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-950">The canonical exception-record count ({count}) does not match the records delivered to the UI ({exceptions.length}). The register is shown as supplied; inspect the materialized projection contract.</div> : null}
      {!exceptions.length ? <div className="mt-3 rounded-xl border border-dashed border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">The canonical count is non-zero, but the exception records are missing from this projection.</div> : null}
      <div className="mt-4 space-y-3">
        {exceptions.map((item, index) => (
          <article key={`${text(item.requirement_id ?? item.pillar, "coverage-exception")}-${index}`} className="rounded-2xl border border-slate-200 bg-slate-50/70 p-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <h5 className="text-sm font-semibold text-slate-950">{readableText(item.requirement ?? item.pillar ?? item.requirement_id)}</h5>
                {item.pillar ? <div className="mt-1 text-xs text-slate-500">Pillar: {display(item.pillar)}</div> : null}
              </div>
              <div className="flex flex-wrap items-center gap-2"><Badge value={item.state} /><Badge value={item.severity} /></div>
            </div>
            <p className="mt-3 text-sm leading-6 text-slate-700">{arrayValues(item.issues).map(humanizeListText).filter(Boolean).join("; ") || "Exception reason not established in the current projection."}</p>
            <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
              <InfoItem label="Authoritative source" value={display(item.source_system)} />
              <InfoItem label="Source reference" value={readableReference(item.source_reference ?? item.snapshot_id)} />
              <InfoItem label="Affected requirements" value={item.affected_count} />
              <InfoItem label="Affected scope" value={item.affected_scope} />
              <InfoItem label="First observed" value={item.first_observed_at ? formatTimestamp(item.first_observed_at) : "Not retained / not supplied"} />
              <InfoItem label="Last observed" value={item.last_observed_at ? formatTimestamp(item.last_observed_at) : "Not retained / not supplied"} />
              <InfoItem label="Resolution / next transition" value={readableText(item.resolution_state ?? item.next_transition)} />
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}

function ConfidenceDeterminationTrace({ confidence, determination }: { confidence: Value; determination: Value }) {
  const criteria = safeArrayRecords(determination.branch_criteria);
  const traceStatus = text(determination.trace_status, "NOT_ESTABLISHED");
  return (
    <div className="rounded-3xl border border-slate-200 bg-white p-5 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-500">Confidence determination trace</div>
          <h4 className="mt-1 text-xl font-semibold text-slate-950">{display(confidence.classification)}</h4>
          <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">{humanizeListText(determination.interpretation || "The canonical classification is present, but its determination trace is not supplied by the materialized projection.")}</p>
        </div>
        <Badge value={traceStatus} />
      </div>
      <div className="mt-5 grid gap-3 lg:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-slate-50/60 p-4">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-700">Positive conditions</div>
          <div className="mt-3"><StringList items={determination.positive_conditions ?? determination.strengths} empty={traceStatus.toUpperCase() === "ESTABLISHED" ? "No separate positive condition is included in this rule trace." : "Positive determination conditions are not established in this projection."} /></div>
        </div>
        <div className="rounded-2xl border border-amber-200 bg-amber-50/60 p-4">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-amber-900">Constraining conditions</div>
          <div className="mt-3"><StringList items={determination.binding_conditions ?? determination.constraints} empty={traceStatus.toUpperCase() === "ESTABLISHED" ? "No binding condition is recorded for the selected canonical branch." : "Constraining conditions are not established in the current determination trace."} /></div>
        </div>
      </div>
      <div className="mt-4 rounded-2xl border border-slate-200 bg-slate-50 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-sm font-semibold text-slate-950">Canonical branch criteria</div>
          <div className="text-xs text-slate-500">Determination rule: {readableReference(determination.rule_id, "Rule not supplied")} · Version: {display(determination.rule_version, "Not supplied")}</div>
        </div>
        {criteria.length ? (
          <div className="mt-3 space-y-2">
            {criteria.map((criterion, index) => (
              <div key={`${text(criterion.criterion)}-${index}`} className="grid gap-2 rounded-xl border border-slate-200 bg-white px-3 py-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center">
                <div>
                  <div className="text-sm font-medium text-slate-800">{readableText(criterion.criterion)}</div>
                  <div className="mt-1 text-xs text-slate-500">Observed: {countText(criterion.observed)} · Required: {countText(criterion.expected)}</div>
                </div>
                <Badge value={criterion.satisfied === true ? "SATISFIED" : criterion.satisfied === false ? "NOT_SATISFIED" : "NOT_ESTABLISHED"} />
              </div>
            ))}
          </div>
        ) : <p className="mt-3 text-sm leading-6 text-slate-600">Branch-level criteria are not established in this materialized projection. The page does not manufacture a reason for the classification.</p>}
      </div>
      <div className="mt-4 rounded-2xl border border-slate-200 bg-white px-4 py-4">
        <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Qualifying change to revisit the classification</div>
        <p className="mt-2 text-sm leading-6 text-slate-700">{humanizeListText(determination.qualifying_change || "The qualifying change required to revisit this classification is not established by the current canonical output.")}</p>
        <div className="mt-2 text-xs text-slate-500">Transition basis: {display(determination.qualifying_change_status)}</div>
      </div>
    </div>
  );
}

function ReadinessDeterminationTrace({ readiness }: { readiness: Value }) {
  const determination = record(readiness.determination);
  const criteria = safeArrayRecords(determination.criteria);
  const inputs = record(determination.inputs);
  const missing = arrayValues(determination.missing_fields);
  return (
    <div className="rounded-3xl border border-slate-200 bg-white p-5 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-500">Canonical readiness determination</div>
          <h4 className="mt-1 text-xl font-semibold text-slate-950">{display(determination.selected_outcome ?? readiness.state)}</h4>
          <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">Canonical readiness is selected from institutional state, blockers and material limitations. Purpose-specific reliance qualification is separate and cannot be inferred from the page name.</p>
        </div>
        <Badge value={determination.rule_id ? "TRACE SUPPLIED" : "NOT_ESTABLISHED"} />
      </div>
      <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <InfoItem label="Rule identity" value={determination.rule_id ?? "Not supplied"} detail={`Version: ${display(determination.rule_version, "Not established")}`} />
        <InfoItem label="Hard blockers" value={readiness.blocker_count} detail={`Evaluation: ${display(readiness.blocker_evaluation_status)}`} />
        <InfoItem label="Material limitations" value={readiness.limitation_count} detail={`Evaluation: ${display(readiness.limitation_evaluation_status)}`} />
        <InfoItem label="Purpose qualification" value={record(determination.purpose_qualification).status ?? record(readiness.purpose_qualification).status ?? "NOT_ESTABLISHED"} detail={`Purpose scope: ${display(record(readiness.purpose_qualification).purpose_scope_status)}`} />
      </div>
      {criteria.length ? (
        <div className="mt-4 rounded-2xl border border-slate-200 bg-slate-50 p-4">
          <div className="text-sm font-semibold text-slate-950">Canonical selection criteria</div>
          <div className="mt-3 space-y-2">{criteria.map((criterion, index) => <div key={`${text(criterion.criterion)}-${index}`} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-3 py-3"><div className="min-w-0 flex-1"><div className="text-sm font-medium text-slate-800">{readableText(criterion.criterion)}</div><div className="mt-1 text-xs text-slate-500">Selected outcome: {display(criterion.outcome_if_satisfied ?? criterion.selected_outcome)}</div></div><Badge value={criterion.satisfied === true ? "SATISFIED" : criterion.satisfied === false ? "NOT_SATISFIED" : "NOT_ESTABLISHED"} /></div>)}</div>
        </div>
      ) : <div className="mt-4 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-3 py-3 text-sm text-slate-600">Rule criteria are not included in the canonical readiness determination.</div>}
      {Object.keys(inputs).length ? <details className="mt-4 rounded-xl border border-slate-200 px-3 py-2.5"><summary className="cursor-pointer text-xs font-semibold text-slate-700">Inspect readiness inputs</summary><pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-slate-50 p-3 text-[10px] leading-4 text-slate-600">{JSON.stringify(inputs, null, 2)}</pre></details> : null}
      <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 px-3 py-3 text-xs leading-5 text-slate-600">Canonical readiness outcome: <strong className="text-slate-800">{display(readiness.state)}</strong>. Purpose-specific reliance qualification: <strong className="text-slate-800">{display(record(readiness.purpose_qualification).status ?? "NOT_ESTABLISHED")}</strong>. These are separate determinations.</div>
      {missing.length ? <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-3"><div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-amber-900">Missing canonical readiness fields</div><div className="mt-1 text-xs leading-5 text-amber-900">{missing.map((value) => readableText(value)).join(" · ")}</div></div> : null}
    </div>
  );
}

function ReliancePurposeRegister({ readiness, boundary }: { readiness: Value; boundary: Value }) {
  const purposes = safeArrayRecords(boundary.purposes);
  return (
    <div className="rounded-3xl border border-slate-200 bg-white p-5 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-500">Reliance purpose and boundary</div>
          <h4 className="mt-1 text-base font-semibold text-slate-950">What use is presently supportable?</h4>
        </div>
        <div className="flex flex-wrap gap-2">
          <Badge value={readiness.scope_status ?? "NOT_ESTABLISHED"} />
          <Badge value={boundary.evaluation_status ?? "NOT_ESTABLISHED"} />
        </div>
      </div>
      <div className="mt-2 text-xs text-slate-500">First badge: purpose scope. Second badge: canonical reliance-purpose register evaluation.</div>
      <div className="mt-3 rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3">
        <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">Canonical reliance scope</div>
        <div className="mt-1 text-sm font-semibold text-slate-950">{readableText(readiness.scope, "The intended reliance purpose and scope are not established by the current canonical read model.")}</div>
      </div>
      {purposes.length ? (
        <div className="mt-4 space-y-3">
          {purposes.map((purpose) => (
            <article key={text(purpose.purpose)} className="rounded-2xl border border-slate-200 p-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h5 className="text-sm font-semibold text-slate-950">{readableText(purpose.label ?? purpose.purpose)}</h5>
                <Badge value={purpose.status} />
              </div>
              <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                <InfoItem label="Basis" value={purpose.basis ?? "Not supplied"} />
                <InfoItem label="Limitation" value={purpose.limitation ?? "Not supplied"} />
                <InfoItem label="Required transition" value={purpose.required_transition ?? "Not established"} />
              </div>
              <div className="mt-2 text-xs text-slate-500">Authority: {readableText(purpose.authority, "Not established")}</div>
            </article>
          ))}
        </div>
      ) : (
        <div className="mt-4 rounded-2xl border border-dashed border-slate-300 bg-slate-50 px-4 py-4 text-sm leading-6 text-slate-600">No canonical reliance-purpose register was supplied. No permitted use is inferred from the subdomain name.</div>
      )}
    </div>
  );
}

function ConstraintRegister({ items, status }: { items: Value[]; status: unknown }) {
  return (
    <Section
      eyebrow="Shared governance · constraint register"
      title="From authoritative observation to institutional implication"
      description="Each row preserves the observed source condition and the governed interpretation downstream. The chain is explanatory, not a new causal model."
    >
      {!items.length ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50 px-4 py-5 text-sm leading-6 text-slate-600">
          {display(status, "NOT_ESTABLISHED").toUpperCase() === "EVALUATED"
            ? "No pillar-level verification or dependency constraint is recorded in this register. Other limitations remain governed by their owning outputs."
            : "The constraint register is not established because the current materialized pillar population is unavailable."}
        </div>
      ) : (
        <div className="space-y-4">
          {items.map((item, index) => {
            const origin = record(item.origin);
            const observed = record(item.observed_condition);
            return (
              <article key={`${text(item.pillar, "constraint")}-${index}`} className="rounded-2xl border border-slate-200 bg-slate-50/60 p-4 sm:p-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">Constraint {String(index + 1).padStart(2, "0")} · Origin</div>
                    <h4 className="mt-1 text-base font-semibold text-slate-950">{display(item.pillar)}</h4>
                  </div>
                  <Badge value={item.revalidation_status ?? "NOT_ESTABLISHED"} />
                </div>
                <div className="mt-4 grid gap-3 xl:grid-cols-5">
                  <InfoItem label="Observed condition" value={item.constraint ?? observed.readiness_limitation} detail={`Source classification: ${display(item.observation_classification ?? "NOT_ESTABLISHED")} · Verification: ${display(observed.verification_condition)} · Dependency: ${display(observed.dependency_health)}`} />
                  <InfoItem label="Source lineage" value={arrayValues(origin.source_systems).map((value) => display(value)).join(" · ") || "Not established"} detail={arrayValues(origin.source_references).map((value) => readableReference(value)).join(" · ") || "Source reference not supplied"} />
                  <InfoItem label="Confidence effect" value={item.confidence_effect} detail={arrayValues(item.confidence_dimensions).map((value) => display(value)).join(" · ")} />
                  <InfoItem label="Readiness effect" value={item.readiness_effect} detail={`Current state: ${display(item.readiness_state)}`} />
                  <InfoItem label="Required transition" value={item.required_transition} detail={`Transition basis: ${display(item.required_transition_status)} · Owner: ${display(item.revalidation_owner)}`} />
                </div>
                <div className="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-xs text-slate-500">
                  <span>Claim: {text(origin.claim_id)}</span>
                  <span>Version: {text(origin.version_number, "Not supplied")}</span>
                  <span>Snapshot: {readableReference(origin.snapshot_id)}</span>
                  <span>Certificate: {readableReference(origin.certificate_id, "Not supplied")}</span>
                  <span>Observed: {formatTimestamp(origin.observed_at)}</span>
                  <span>Affected scope: {readableText(origin.affected_scope)}</span>
                </div>
                {isRecord(item.temporal_context) ? (
                  <div className="mt-4 grid gap-3 lg:grid-cols-2">
                    <div className="rounded-xl border border-slate-200 bg-white p-3">
                      <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">Formal Temporal Trust references</div>
                      <div className="mt-2 text-xs leading-5 text-slate-700">Events: {arrayValues(record(item.temporal_context).event_ids).map((value) => readableReference(value)).join(" · ") || "No scope-matched event reference supplied"}</div>
                      <div className="mt-1 text-xs leading-5 text-slate-700">Requests: {arrayValues(record(item.temporal_context).request_ids).map((value) => readableReference(value)).join(" · ") || "No scope-matched request reference supplied"}</div>
                      <div className="mt-1 text-xs text-slate-500">Scope match: {display(record(item.temporal_context).scope_match_status)} · Formal status: {display(record(item.temporal_context).formal_revalidation_status)}</div>
                      {arrayValues(record(item.temporal_context).missing_fields).length ? <div className="mt-2 text-xs text-amber-800">Missing: {arrayValues(record(item.temporal_context).missing_fields).map((value) => readableText(value)).join(" · ")}</div> : null}
                    </div>
                    <div className="rounded-xl border border-slate-200 bg-white p-3">
                      <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">Contextual reconsideration</div>
                      <div className="mt-2"><Badge value={record(item.contextual_reconsideration).status ?? "NOT_ESTABLISHED"} /></div>
                      <div className="mt-1 text-xs leading-5 text-slate-700">{arrayValues(record(item.contextual_reconsideration).reasons).map(humanizeListText).join(" · ") || "No contextual reconsideration reasons supplied."}</div>
                      <div className="mt-1 text-[10px] leading-4 text-slate-500">{readableText(record(item.contextual_reconsideration).interpretation, "Contextual observations are not formal Temporal Trust triggers.")}</div>
                    </div>
                  </div>
                ) : null}
              </article>
            );
          })}
        </div>
      )}
    </Section>
  );
}

export default function TrustIntelligenceTI04CoverageConfidence({ data, graphs, workspaceId }: Props) {
  const [activeView, setActiveView] = useState<ViewKey>("coverage");
  const coverage = record(data.coverage);
  const confidence = record(data.confidence);
  const readiness = record(data.readiness);
  const executive = record(data.executive);
  const provenance = record(data.provenance);
  const methodology = record(data.methodology);
  const revalidation = record(readiness.revalidation);
  const relianceBoundary = record(readiness.reliance_boundary);
  const effectiveGraphs = mergeRecords(data.monitoring, data.graphs, graphs);
  const coverageGraph = record(effectiveGraphs.verification_coverage_graph, effectiveGraphs.verification_coverage);
  const coverageHeatmapGraph = record(effectiveGraphs.pillar_coverage_heatmap_graph, effectiveGraphs.coverage_pillar_heatmap, effectiveGraphs.pillar_coverage_heatmap);
  const confidenceGraph = record(effectiveGraphs.confidence_evidence_quality_graph, effectiveGraphs.confidence_quality);
  const readinessGraph = record(effectiveGraphs.capital_allocation_readiness_state_graph, effectiveGraphs.readiness_state);
  const coverageExecutive = record(executive.coverage);
  const confidenceExecutive = record(executive.confidence);
  const readinessExecutive = record(executive.readiness);
  const required = coverageExecutive.required ?? coverage.required;
  const current = coverageExecutive.current ?? coverage.current;
  const currentPercent = coverageExecutive.current_percent ?? coverage.current_percent;
  const represented = coverage.represented;
  const selected = coverage.selected;
  const coverageState = coverageExecutive.state ?? coverage.coverage_state ?? "NOT_ESTABLISHED";
  const coverageExceptionCount = coverage.coverage_exception_count;
  const confidenceClassification = confidenceExecutive.classification ?? confidence.classification ?? data.confidence_classification ?? "NOT_ESTABLISHED";
  const readinessState = readinessExecutive.state ?? readiness.state ?? "NOT_ESTABLISHED";
  const dimensions = safeArrayRecords(confidence.dimensions);
  const determination = record(confidence.determination_trace, confidence.determination, confidenceGraph.determination_trace);
  const assessmentTrace = record(data.assessment_trace);
  const assessmentTraceSteps = safeArrayRecords(assessmentTrace.steps);
  const constraintChain = safeArrayRecords(data.constraint_chain);
  const limitations = uniqueItems(readiness.limitations, confidence.limitations);
  const blockers = readiness.blockers;
  const basis = readiness.basis;
  const transition = readiness.required_transition;
  const revalidationStatus = revalidation.status ?? revalidation.state ?? readiness.revalidation_status ?? "NOT_ESTABLISHED";
  const traceStatus = determination.trace_status ?? confidenceExecutive.determination_trace_status ?? "NOT_ESTABLISHED";
  const scope = record(coverage.scope);
  const freshnessBasis = record(coverage.freshness_basis);
  const rawMethodologyLabel = methodology.model ?? methodology.name ?? "Institutional Coverage, Confidence & Readiness";
  const methodologyLabel = /\bV[12]\b|TI[-_]?ELITE/i.test(text(rawMethodologyLabel, "")) ? "Institutional Coverage, Confidence & Readiness" : readableText(rawMethodologyLabel);
  const snapshotId = provenance.snapshot_id ?? data.snapshot_id;
  const claimId = provenance.claim_id ?? data.claim_id;
    const generatedAt = provenance.generated_at ?? data.generated_at;
      const coverageExceptionsEvaluation = text(coverage.exceptions_evaluation_status, "NOT_ESTABLISHED");
  const coverageExceptionIsKnownZero = coverageExceptionsEvaluation.toUpperCase() === "ESTABLISHED" && numberValue(coverageExceptionCount) === 0;
  const observedExceptionCount = numberValue(coverageExceptionCount);
  const coverageExceptionDetail = coverageExceptionsEvaluation.toUpperCase() !== "ESTABLISHED"
    ? observedExceptionCount === null
      ? "exception status not established"
      : `${observedExceptionCount} observed exception record(s); full-scope evaluation not established`
    : observedExceptionCount === null
      ? "exception status not established"
      : coverageExceptionIsKnownZero
        ? "0 coverage exceptions established"
        : `${countText(coverageExceptionCount)} coverage exception record(s)`;
  const blockersCount = countFrom(readiness.blocker_count, blockers);
  const limitationsCount = countFrom(readiness.limitation_count, limitations);

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-200 bg-white px-4 py-3 sm:flex sm:items-center sm:justify-between sm:gap-5">
        <div>
          <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">Assessment scope & basis</div>
          <div className="mt-1 text-sm font-semibold text-slate-950">{display(scope.name, "Required lower-pillar dependency set")}</div>
          <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-500">{humanizeListText(scope.explanation || "The requirement profile and its scope must be established by the canonical projection; an observed pillar population alone does not prove completeness.")}</p>
        </div>
        <div className="mt-3 shrink-0 text-xs text-slate-500 sm:mt-0 sm:text-right">
          <div>Scope state: <strong className="text-slate-800">{display(scope.status ?? coverage.evaluation_status)}</strong></div>
          <div className="mt-1">Requirement profile: <strong className="text-slate-800">{readableText(scope.requirement_profile_version, "Not established")}</strong></div>
        </div>
      </section>

      <section role="tablist" aria-label="Coverage, confidence and readiness detailed views" className="grid gap-3 lg:grid-cols-3">
        <ExecutiveTab
          label="Coverage"
          value={numberValue(current) !== null && numberValue(required) !== null ? `${countText(current)} / ${countText(required)}` : display(coverageState)}
          detail={`${countText(currentPercent)}${numberValue(currentPercent) !== null ? "% snapshots current" : " snapshot currency not established"} · ${coverageExceptionDetail}`}
          status={coverageState}
          active={activeView === "coverage"}
          onClick={() => setActiveView("coverage")}
          tabId="ti04-tab-coverage"
          panelId="ti04-panel-coverage"
        />
        <ExecutiveTab
          label="Confidence"
          value={display(confidenceClassification)}
          detail={`${text(confidence.dimension_count ?? dimensions.length, "5")} canonical dimensions · trace ${display(traceStatus)}`}
          status={confidenceClassification}
          active={activeView === "confidence"}
          onClick={() => setActiveView("confidence")}
          tabId="ti04-tab-confidence"
          panelId="ti04-panel-confidence"
        />
        <ExecutiveTab
          label="Readiness"
          value={display(readinessState)}
          detail={`${countPhrase(blockersCount, "hard blocker", "hard blockers")} · ${countPhrase(limitationsCount, "material limitation", "material limitations")} · purpose ${display(readiness.scope_status ?? "NOT_ESTABLISHED")}`}
          status={readinessState}
          active={activeView === "readiness"}
          onClick={() => setActiveView("readiness")}
          tabId="ti04-tab-readiness"
          panelId="ti04-panel-readiness"
        />
      </section>

      <section className="rounded-2xl border border-slate-200 bg-slate-50/70 px-4 py-3 text-xs leading-5 text-slate-600">
        <strong className="text-slate-800">Current assessment:</strong> coverage describes the represented lower-pillar dependency set; confidence reflects five canonical conditions; readiness is scoped to a specifically established institutional reliance purpose. These are distinct determinations and are not combined into a universal score.
      </section>

      <section className="rounded-3xl border border-slate-200 bg-white p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-cyan-700">Shared analytical explanation</div>
            <h3 className="mt-1 text-base font-semibold text-slate-950">Assessment determination trace</h3>
            <p className="mt-2 max-w-4xl text-xs leading-5 text-slate-500">Canonical basis → coverage determination → confidence constraints → readiness determination → temporal transition. Missing trace fields remain explicit.</p>
          </div>
          <Badge value={assessmentTrace.status ?? "NOT_ESTABLISHED"} />
        </div>
        {assessmentTraceSteps.length ? (
          <div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-5">
            {assessmentTraceSteps.map((step, index) => <TraceStep key={`${text(step.step)}-${index}`} step={step} index={index} />)}
          </div>
        ) : (
          <div className="mt-4 rounded-2xl border border-dashed border-slate-300 bg-slate-50 px-4 py-4 text-sm leading-6 text-slate-600">The canonical determination trace is not supplied by this materialized projection; it is not reconstructed in the browser.</div>
        )}
      </section>

      <div id={`ti04-panel-${activeView}`} role="tabpanel" aria-labelledby={`ti04-tab-${activeView}`} className="space-y-6">
        {activeView === "coverage" ? (
          <Section
            eyebrow="01 · Coverage intelligence"
            title="Required dependency coverage"
            description="Coverage measures representation and currency of the declared lower-pillar dependency set. It does not establish substantive evidence sufficiency, verification quality or claim truth."
          >
            <div className="rounded-2xl border border-slate-200 bg-slate-50/70 p-5">
              <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
                <div>
                  <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-500">Coverage determination</div>
                  <div className="mt-2 flex flex-wrap items-center gap-3"><div className="text-2xl font-semibold tracking-tight text-slate-950">{display(coverageState)}</div><Badge value={coverageState} /></div>
                  <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">{humanizeListText(coverage.interpretation || "The coverage interpretation is not established by the current materialized projection.")}</p>
                </div>
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                  <Stat label="Required" value={countText(required)} />
                  <Stat label="Selected" value={countText(selected)} />
                  <Stat label="Represented" value={countText(represented)} />
                </div>
              </div>
            </div>

            <div className="mt-5">
              <TrustIntelligenceTI04MonitoringGraphs
                coverage={coverage}
                confidence={confidence}
                readiness={readiness}
                coverageGraph={coverageGraph}
                coverageHeatmapGraph={coverageHeatmapGraph}
                coverageOnly
              />
            </div>

            <div className="mt-5 grid gap-3 lg:grid-cols-3">
              <InfoItem label="Coverage measurement basis" value={readableText(scope.basis, "Not established")} detail={`${humanizeListText(scope.explanation || "The scope boundary is not established in this projection.")} Requirement profile: ${display(scope.requirement_profile_status ?? "NOT_ESTABLISHED")}.`} />
              <InfoItem label="Currency classification basis" value={readableText(freshnessBasis.rule)} detail={`Basis status: ${display(freshnessBasis.status ?? "NOT_ESTABLISHED")}`} />
              <InfoItem label="Source freshness policy" value={display(freshnessBasis.policy_status ?? freshnessBasis.status, "NOT_ESTABLISHED")} detail={`${arrayValues(freshnessBasis.pillars_with_policy).length} pillar policy/policies supplied · ${arrayValues(freshnessBasis.pillars_without_policy).length} without policy · evaluation ${display(freshnessBasis.evaluation_status, "NOT_PERFORMED")}. Assessment generated: ${formatTimestamp(generatedAt)}`} />
            </div>
            <div className="mt-5"><CoverageExceptionRegister coverage={coverage} /></div>
          </Section>
        ) : null}

        {activeView === "confidence" ? (
          <Section
            eyebrow="02 · Confidence intelligence"
            title="Canonical basis dependability"
            description="The five canonical dimensions separate the presence of required inputs from the condition of those inputs. Their values are not averaged or weighted into a browser-side score."
          >
            <div className="grid gap-4 xl:grid-cols-[minmax(0,1.2fr)_minmax(300px,0.8fr)]">
              <div className="rounded-2xl border border-slate-200 bg-slate-50/70 p-5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div><div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-cyan-700">Confidence dimension register</div><h4 className="mt-1 text-base font-semibold text-slate-950">Availability and condition</h4></div>
                  <Badge value="Five dimensions" />
                </div>
                <div className="mt-4"><TrustIntelligenceTI04MonitoringGraphs coverage={coverage} confidence={confidence} readiness={readiness} confidenceGraph={confidenceGraph} confidenceOnly /></div>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-white p-5">
                <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Current classification</div>
                <div className="mt-2 flex flex-wrap items-center gap-3"><div className="text-3xl font-semibold tracking-tight text-slate-950">{display(confidenceClassification)}</div><Badge value={confidenceClassification} /></div>
                <p className="mt-3 text-sm leading-6 text-slate-600">{humanizeListText(determination.interpretation || "The classification is canonical, but the determination explanation is not established in this assessment.")}</p>
                <div className="mt-4 grid gap-3 sm:grid-cols-2">
                  <Stat label="Trace owner" value={display(determination.source_owner ?? "TRUST_INTELLIGENCE")} />
                  <Stat label="Determination branch" value={readableText(determination.selected_branch)} />
                </div>
              </div>
            </div>
            <div className="mt-5"><ConfidenceDeterminationTrace confidence={{ ...confidence, classification: confidenceClassification }} determination={determination} /></div>
            <div className="mt-5 rounded-2xl border border-slate-200 bg-white p-5">
              <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Material confidence limitations</div>
              <div className="mt-3"><StringList items={limitations} empty="No additional confidence limitation is recorded in the canonical projection; this does not override dimension-level conditions." /></div>
            </div>
          </Section>
        ) : null}

        {activeView === "readiness" ? (
          <Section
            eyebrow="03 · Institutional readiness"
            title="Purpose-scoped institutional reliance"
            description="Readiness answers what institutional use is supportable for a specifically established purpose and scope. Missing purpose authorization is not inferred from the page name or from a non-false value."
          >
            <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(300px,0.9fr)]">
              <div className="rounded-3xl border border-slate-200 bg-slate-50/70 p-5">
                <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Current readiness determination</div>
                <div className="mt-2 flex flex-wrap items-center gap-3"><div className="text-3xl font-semibold tracking-tight text-slate-950">{display(readinessState)}</div><Badge value={readinessState} /></div>
                <p className="mt-3 text-sm leading-6 text-slate-600">{humanizeListText(readiness.interpretation || "Readiness interpretation is not supplied by the canonical projection.")}</p>
                <div className="mt-4 grid gap-3 sm:grid-cols-3">
                  <Stat label="Hard blockers" value={countText(blockersCount)} />
                  <Stat label="Material limitations" value={countText(limitationsCount)} />
                  <Stat label="Purpose scope" value={display(readiness.scope_status ?? "NOT_ESTABLISHED")} />
                </div>
              </div>
              <div className="rounded-3xl border border-slate-200 bg-white p-5">
                <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Readiness basis</div>
                <div className="mt-3"><StringList items={basis} empty="No separate readiness basis statement is supplied by the current canonical projection." /></div>
              </div>
            </div>

            <div className="mt-5 grid gap-4 xl:grid-cols-2">
              <div className="rounded-2xl border border-amber-200 bg-amber-50/60 p-5">
                <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-amber-900">Material limitations</div>
                <div className="mt-3"><StringList items={limitations} empty={limitationsCount === 0 ? "No material readiness limitation is recorded in the evaluated canonical output." : "The limitation register is not established; absence is not interpreted as zero limitations."} /></div>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-slate-50/70 p-5">
                <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Hard blockers</div>
                <div className="mt-3"><StringList items={blockers} empty={blockersCount === 0 ? "No hard blocker is recorded in the evaluated canonical readiness output." : "The blocker register is not established; absence is not interpreted as zero blockers."} /></div>
              </div>
            </div>

            <div className="mt-5 rounded-2xl border border-slate-200 bg-white p-5">
              <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Required transition</div>
              <p className="mt-2 text-sm leading-6 text-slate-700">{humanizeListText(transition || "The qualifying observation required to revisit readiness is not established by the current canonical output.")}</p>
              <div className="mt-2 text-xs text-slate-500">Transition basis: {display(readiness.required_transition_status ?? "NOT_ESTABLISHED")} · Temporal trigger authority remains with Temporal Trust.</div>
            </div>

            <div className="mt-5"><ReadinessDeterminationTrace readiness={readiness} /></div>
            <div className="mt-5"><ReliancePurposeRegister readiness={readiness} boundary={relianceBoundary} /></div>
            <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs leading-5 text-slate-600">
              <span>Temporal Trust owns revalidation trigger classification and scope; TI presents the current governed status without reproducing the temporal engine.</span>
              {workspaceId !== undefined ? <a href={`/workspace/${workspaceId}/trust-intelligence/revalidation`} className="font-semibold text-cyan-800 underline underline-offset-2">Inspect Revalidation subdomain</a> : null}
            </div>
            <div className="mt-5"><TrustIntelligenceTI04MonitoringGraphs coverage={coverage} confidence={confidence} readiness={readiness} readinessGraph={readinessGraph} readinessOnly /></div>
          </Section>
        ) : null}
      </div>

      <ConstraintRegister items={constraintChain} status={data.constraint_register_status} />

      <section className="grid gap-4 xl:grid-cols-[minmax(0,1.4fr)_minmax(300px,0.85fr)]">
        <div className="rounded-3xl border border-slate-200 bg-white p-5 sm:p-6">
          <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Shared governance · methodology & provenance</div>
          <h3 className="mt-1 text-base font-semibold text-slate-950">Assessment identity and lineage</h3>
          <div className="mt-4 grid gap-3 sm:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
            <InfoItem label="Methodology" value={methodologyLabel} />
            <InfoItem label="Snapshot" value={snapshotId ? formatSnapshot(snapshotId) : "Not established"} />
          </div>
          <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.35fr)]">
            <InfoItem label="Claim" value={text(claimId)} />
            <InfoItem label="Generated / as of" value={formatTimestamp(generatedAt)} detail="Assessment generation time; source observation and refresh times remain dimension-specific." />
          </div>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <InfoItem label="Confidence rule" value={readableReference(record(confidence.determination).rule_id, "Not supplied")} detail={`Version: ${display(record(confidence.determination).rule_version, "Not supplied")}`} />
            <InfoItem label="Readiness rule" value={readableReference(record(readiness.determination).rule_id, "Not supplied")} detail={`Version: ${display(record(readiness.determination).rule_version, "Not established")}`} />
          </div>
          <div className="mt-4 rounded-2xl border border-slate-200 bg-slate-50 px-4 py-4 text-xs leading-5 text-slate-600">
            <div className="font-semibold text-slate-800">Ownership</div>
            <div className="mt-2 flex flex-wrap gap-x-5 gap-y-2">
              <span>TI: Trust Intelligence</span><span>Evidence: Claim Operations</span><span>Evidence connectivity: IEC (Institutional Evidence Connectivity)</span><span>Verification: TVS</span><span>Analytics: DAS</span><span>Performance: TPS</span><span>Temporal: Temporal Trust</span>
            </div>
          </div>
        </div>
        <div className="rounded-3xl border border-slate-200 bg-slate-950 p-5 text-white sm:p-6">
          <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-cyan-300">Interpretation boundaries</div>
          <div className="mt-4 space-y-3 text-sm leading-6 text-slate-300">
            {arrayValues(data.interpretation_boundaries).length
              ? arrayValues(data.interpretation_boundaries).map((boundary, index) => <div key={`${String(boundary)}-${index}`}>{humanizeListText(boundary)}</div>)
              : <>
                  <div>Coverage completeness does not establish substantive evidence sufficiency.</div>
                  <div>Availability does not imply verification quality.</div>
                  <div>Confidence is component-based; no composite trust arithmetic is used.</div>
                  <div>Readiness is purpose-scoped and does not create an investment decision.</div>
                  <div>Missing information is not silently converted into a negative truth claim or a known zero.</div>
                  <div>Historical state appears only where canonical persistence exists.</div>
                </>}
          </div>
        </div>
      </section>
    </div>
  );
}

function formatSnapshot(value: unknown): string {
  const raw = text(value, "").trim();
  if (!raw) return "Not established";
  const snapshot = raw.match(/^UCS[-:]?(\d+):(\d+):([a-z][a-z0-9_-]*)$/i);
  if (snapshot) return `UCS snapshot · Claim ${snapshot[1]} · Record ${snapshot[2]} · ${display(snapshot[3])}`;
  return readableReference(raw, "Not established");
}

function formatTimestamp(value: unknown): string {
  if (!value) return "Not established";
  const date = new Date(String(value));
  if (Number.isNaN(date.getTime())) return display(value);
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Nairobi",
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
  return `${part("day")} ${part("month")} ${part("year")}, ${part("hour")}:${part("minute")} GMT+3`;
}
