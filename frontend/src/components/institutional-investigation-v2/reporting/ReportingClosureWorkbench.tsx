"use client";

import { useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import IISActionButton from "@/components/institutional-investigation-v2/shared/IISActionButton";
import { institutionalInvestigationV2Api as api } from "@/lib/institutional-investigation-v2-api";
import type { IISCaseApiContext } from "@/lib/institutional-investigation-v2-api";
import { measureReportSectionContent, REPORT_SECTION_MAX_CHARACTERS, REPORT_SECTION_MIN_CHARACTERS } from "@/lib/report-section-content";

type Row = Record<string, unknown>;
type AssessmentCriterionRecord = {
  question_id: string;
  question_code?: string;
  criterion_code: string;
  statement: string;
  evaluation_method: string;
  acceptance_condition: string;
  failure_condition: string;
  evidence_requirements: string[];
};
type RegisterKey = "reports" | "distributions" | "closure-readiness" | "closure-history" | "final-snapshots";
type RegisterState = Record<RegisterKey, unknown>;

const EMPTY_REGISTERS: RegisterState = {
  reports: undefined,
  distributions: undefined,
  "closure-readiness": undefined,
  "closure-history": undefined,
  "final-snapshots": undefined,
};

const REPORT_TYPES = [
  ["EXECUTIVE_INVESTIGATION_SUMMARY", "Executive investigation summary"],
  ["DETAILED_INVESTIGATION_REPORT", "Detailed investigation report"],
  ["EVIDENCE_DISCREPANCY_REPORT", "Evidence discrepancy report"],
  ["TEMPORAL_RECONSTRUCTION_REPORT", "Temporal reconstruction report"],
  ["FINANCIAL_RECONCILIATION_INVESTIGATION_REPORT", "Financial reconciliation investigation report"],
  ["INSTITUTIONAL_EVENT_REPORT", "Institutional event report"],
  ["ACTION_FOLLOW_UP_REPORT", "Action follow-up report"],
] as const;
const AUDIENCES = [["INTERNAL_REVIEWER", "Internal reviewer"], ["MANAGEMENT", "Management"]] as const;
const DISCLOSURE_LAYERS = [
  ["EXECUTIVE_SUMMARY", "Executive summary"],
  ["INVESTIGATIVE_ASSESSMENT", "Investigative assessment"],
  ["DETAILED_WORKPAPERS", "Detailed workpapers"],
] as const;
const LAYOUTS = [
  ["institutional_standard", "Institutional standard"],
  ["executive_brief", "Executive brief"],
  ["technical_report", "Technical report"],
  ["evidence_report", "Evidence report"],
] as const;
const REVIEW_DECISIONS = [
  ["RECOMMEND_APPROVAL", "Recommend approval"],
  ["RETURN_FOR_REVISION", "Return for revision"],
  ["DECLINE", "Decline"],
] as const;
const APPROVAL_DECISIONS = [
  ["APPROVE", "Approve"],
  ["RETURN_FOR_REVISION", "Return for revision"],
  ["DECLINE_APPROVAL", "Decline approval"],
] as const;
const DISCLOSURE_RECIPIENT_CLASSES = [
  ["INTERNAL_REVIEWER", "Internal reviewer"],
  ["MANAGEMENT", "Management"],
  ["ALLOCATOR", "Allocator"],
] as const;
const DISTRIBUTION_PURPOSES = [
  ["INTERNAL_OVERSIGHT", "Internal oversight"],
  ["MANAGEMENT_RESPONSE", "Management response"],
  ["ALLOCATOR_DUE_DILIGENCE", "Allocator due diligence"],
  ["REGULATORY_REQUEST", "Regulatory request"],
  ["INDEPENDENT_AUDIT", "Independent audit"],
  ["LEGAL_PROCESS", "Legal process"],
] as const;
const CLOSURE_DISPOSITIONS = [
  ["RESOLVED", "Resolved"],
  ["CLOSED_WITH_OUTSTANDING_ACTIONS", "Closed with outstanding actions"],
  ["REFERRED", "Referred"],
  ["DEFERRED", "Deferred"],
  ["CANCELLED", "Cancelled"],
] as const;
const REOPENING_REASONS = [
  ["MATERIAL_NEW_EVIDENCE", "Material new evidence"],
  ["CORRECTED_RECORDS", "Corrected records"],
  ["CHANGED_SCOPE", "Changed scope"],
  ["FAILED_ACTION", "Failed action"],
  ["OTHER_GOVERNED_TRIGGER", "Other governed trigger"],
] as const;

function asRow(value: unknown): Row | null {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? value as Row : null;
}

function textValue(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return "";
}

function firstText(row: Row | null | undefined, keys: string[]): string {
  if (!row) return "";
  for (const key of keys) {
    const value = textValue(row[key]).trim();
    if (value) return value;
  }
  return "";
}

function rowsFrom(value: unknown, keys: string[] = []): Row[] {
  if (Array.isArray(value)) return value.map(asRow).filter((item): item is Row => item !== null);
  const row = asRow(value);
  if (!row) return [];
  for (const key of keys) {
    const candidate = row[key];
    if (Array.isArray(candidate)) return candidate.map(asRow).filter((item): item is Row => item !== null);
  }
  for (const key of ["data", "result", "records"]) {
    const nested = asRow(row[key]);
    if (nested) {
      const found = rowsFrom(nested, keys);
      if (found.length) return found;
    }
  }
  return [];
}

function unwrapRecord(value: unknown, key: string): Row | null {
  const outer = asRow(value);
  if (!outer) return null;
  return asRow(outer[key]) || outer;
}

function formatLabel(value: unknown): string {
  const text = textValue(value);
  if (!text) return "—";
  return text
    .replace(/_/g, " ")
    .replace(/\b\w/g, (part) => part.toUpperCase())
    .replace(/\b(Id|Uuid|Sha256|Sha|Pdf|Api|Url|Utc|Iis|Ptl|Ttl|Tvs|Ucs)\b/g, (part) => ({
      Id: "ID", Uuid: "UUID", Sha256: "SHA-256", Sha: "SHA", Pdf: "PDF", Api: "API",
      Url: "URL", Utc: "UTC", Iis: "IIS", Ptl: "PTL", Ttl: "TTL", Tvs: "TVS", Ucs: "UCS",
    }[part] || part));
}

// Render canonical enum tokens as readable UI labels without changing API values.
function formatDisplayValue(value: unknown, fieldName = ""): string {
  const raw = textValue(value);
  if (!raw) return "—";
  const timestamp = formatTimestamp(raw);
  if (timestamp !== raw) return timestamp;
  const enumField = /(?:^|_)(?:status|state|type|decision|purpose|disposition|channel|class|outcome|role)$/i.test(fieldName);
  const canonicalToken = /^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$/.test(raw);
  return canonicalToken && (raw.includes("_") || enumField) ? formatLabel(raw) : raw;
}

function formatTimestamp(value: unknown): string {
  const raw = textValue(value).trim();
  if (!raw) return "";

  // Never delegate arbitrary strings to Date.parse: identifiers such as "1"
  // are accepted by JavaScript as dates (January 1, 2001) in some runtimes.
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(raw);
  const zonedDateTime = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw);
  if (!dateOnly && !zonedDateTime) return raw;

  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) return raw;
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    ...(dateOnly ? {} : { timeStyle: "short" }),
  }).format(date);
}

function idempotencyKey(prefix: string): string {
  const suffix = typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  return `iis-${prefix}:${suffix}`;
}

function stringArray(value: unknown): string[] {
  let candidate = value;
  if (typeof candidate === "string") {
    try { candidate = JSON.parse(candidate); } catch { return []; }
  }
  return Array.isArray(candidate) ? candidate.map((item) => textValue(item).trim()).filter(Boolean) : [];
}

function uniqueStrings(values: string[]): string[] {
  return [...new Set(values.map((value) => value.trim()).filter(Boolean))];
}

function activeAtNow(row: Row): boolean {
  if (row.revoked_at) return false;
  const now = Date.now();
  const effective = Date.parse(textValue(row.effective_at));
  const expires = Date.parse(textValue(row.expires_at));
  if (Number.isFinite(effective) && effective > now) return false;
  if (Number.isFinite(expires) && expires <= now) return false;
  return true;
}

function validSha256(value: unknown): string | null {
  const raw = textValue(value).trim().toLowerCase();
  return /^[0-9a-f]{64}$/.test(raw) ? raw : null;
}

function reportVersionRows(report: Row | null): Row[] {
  if (!report) return [];
  const history = rowsFrom(report.version_history);
  const versions = history.map((item) => asRow(item.version) || item);
  if (versions.length) return versions;
  const current = asRow(report.current_version_record);
  if (current) return [current];
  const currentVersion = Number(report.current_version || 0);
  return currentVersion > 0 ? [{ version_number: currentVersion, workflow_status: "UNKNOWN" }] : [];
}

function versionNumber(row: Row): number {
  return Number(row.version_number || row.version || 0);
}

function recordOptionLabel(row: Row, identity: string, titleFields: string[], statusFields: string[] = ["workflow_status", "status", "state"]): string {
  const title = firstText(row, titleFields) || identity;
  const version = firstText(row, ["version_number", "current_version", "evidence_version"]);
  const status = firstText(row, statusFields);
  const date = formatTimestamp(row.created_at || row.createdAt);
  return [title, version ? `v${version}` : "", status ? formatLabel(status) : "", date].filter(Boolean).join(" · ");
}

function SelectField({
  label, value, onChange, options, placeholder = "Select…", required = false, disabled = false, hint,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: Array<{ value: string; label: string }>;
  placeholder?: string;
  required?: boolean;
  disabled?: boolean;
  hint?: string;
}) {
  const uniqueOptions = options.filter((item, index) => options.findIndex((candidate) => candidate.value === item.value) === index);
  return <label className="block min-w-0 text-xs font-semibold text-slate-700">
    <span>{label}</span>
    <select value={value} onChange={(event) => onChange(event.target.value)} required={required} disabled={disabled}
      className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm font-normal text-slate-800 outline-none focus:border-slate-500 disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-400">
      <option value="">{placeholder}</option>
      {uniqueOptions.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
    </select>
    {hint && <span className="mt-1 block text-[11px] font-normal leading-5 text-slate-500">{hint}</span>}
  </label>;
}

function TextField({
  label, value, onChange, required = false, placeholder, type = "text", min, max, hint, disabled = false,
}: {
  label: string; value: string; onChange: (value: string) => void; required?: boolean;
  placeholder?: string; type?: string; min?: string; max?: string; hint?: string; disabled?: boolean;
}) {
  return <label className="block min-w-0 text-xs font-semibold text-slate-700">
    <span>{label}</span>
    <input type={type} value={value} onChange={(event) => onChange(event.target.value)} required={required} disabled={disabled}
      placeholder={placeholder} min={min} max={max}
      className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm font-normal text-slate-800 outline-none focus:border-slate-500" />
    {hint && <span className="mt-1 block text-[11px] font-normal leading-5 text-slate-500">{hint}</span>}
  </label>;
}

function TextAreaField({
  label, value, onChange, required = false, placeholder, rows = 4, hint, showContentMetrics = false,
}: {
  label: string; value: string; onChange: (value: string) => void; required?: boolean;
  placeholder?: string; rows?: number; hint?: string; showContentMetrics?: boolean;
}) {
  const fieldId = useId();
  const metrics = showContentMetrics ? measureReportSectionContent(value) : null;
  const statusMessage = !metrics
    ? ""
    : metrics.status === "empty"
      ? `Enter at least ${REPORT_SECTION_MIN_CHARACTERS} characters.`
      : metrics.status === "below_minimum"
        ? `Add ${metrics.charactersNeeded.toLocaleString()} more character${metrics.charactersNeeded === 1 ? "" : "s"} to meet the ${REPORT_SECTION_MIN_CHARACTERS}-character minimum.`
        : metrics.status === "over_limit"
          ? `Remove ${metrics.charactersOverLimit.toLocaleString()} character${metrics.charactersOverLimit === 1 ? "" : "s"} to meet the ${REPORT_SECTION_MAX_CHARACTERS.toLocaleString()}-character maximum.`
          : `${metrics.charactersRemaining.toLocaleString()} characters remaining before the maximum.`;
  const meterTone = metrics?.status === "over_limit"
    ? "bg-rose-600"
    : metrics?.status === "within_limit"
      ? "bg-emerald-600"
      : metrics?.status === "below_minimum"
        ? "bg-amber-500"
        : "bg-slate-300";
  const statusTone = metrics?.status === "over_limit"
    ? "text-rose-700"
    : metrics?.status === "within_limit"
      ? "text-emerald-700"
      : metrics?.status === "below_minimum"
        ? "text-amber-700"
        : "text-slate-500";

  return <label className="block min-w-0 text-xs font-semibold text-slate-700">
    <span>{label}</span>
    <textarea value={value} onChange={(event) => onChange(event.target.value)} required={required}
      placeholder={placeholder} rows={rows}
      aria-invalid={metrics ? !metrics.isValid : undefined}
      aria-describedby={[hint ? `${fieldId}-hint` : null, metrics ? `${fieldId}-metrics` : null].filter(Boolean).join(" ") || undefined}
      className={`mt-1.5 w-full resize-y rounded-lg border bg-white px-3 py-2.5 text-sm font-normal leading-6 text-slate-800 outline-none focus:border-slate-500 ${metrics?.status === "over_limit" ? "border-rose-300" : "border-slate-200"}`} />
    {hint && <span id={`${fieldId}-hint`} className="mt-1 block text-[11px] font-normal leading-5 text-slate-500">{hint}</span>}
    {metrics && <div id={`${fieldId}-metrics`} className="mt-2 rounded-lg border border-slate-100 bg-slate-50 px-3 py-2">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-[11px] font-medium tabular-nums text-slate-600">
        <span>{metrics.wordCount.toLocaleString()} words</span>
        <span>{metrics.characterCount.toLocaleString()} / {REPORT_SECTION_MAX_CHARACTERS.toLocaleString()} characters</span>
      </div>
      <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-200" role="progressbar"
        aria-label={`${label} character usage`} aria-valuemin={0} aria-valuemax={REPORT_SECTION_MAX_CHARACTERS}
        aria-valuenow={Math.min(metrics.characterCount, REPORT_SECTION_MAX_CHARACTERS)}>
        <div className={`h-full rounded-full transition-[width] ${meterTone}`}
          style={{ width: `${Math.min(metrics.characterCount / REPORT_SECTION_MAX_CHARACTERS * 100, 100)}%` }} />
      </div>
      <p role="status" aria-live="polite" className={`mt-1.5 text-[11px] font-normal leading-5 ${statusTone}`}>{statusMessage}</p>
      <p className="text-[10px] font-normal leading-4 text-slate-500">
        Minimum {REPORT_SECTION_MIN_CHARACTERS} · Maximum {REPORT_SECTION_MAX_CHARACTERS.toLocaleString()} characters. Outer whitespace is excluded from the count.
      </p>
    </div>}
  </label>;
}

function CheckField({ label, checked, onChange }: { label: string; checked: boolean; onChange: (value: boolean) => void }) {
  return <label className="flex items-start gap-2 text-xs leading-5 text-slate-700">
    <input type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} className="mt-0.5 rounded border-slate-300" />
    <span>{label}</span>
  </label>;
}

function ActionButton({ children, disabled = false, pending = false, type = "submit", onClick }: {
  children: ReactNode; disabled?: boolean; pending?: boolean; type?: "submit" | "button"; onClick?: () => void;
}) {
  return <IISActionButton type={type} onClick={onClick} pending={pending} pendingLabel="Processing…" disabled={disabled || pending}
    className="rounded-lg bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white shadow-sm hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40">
    {children}
  </IISActionButton>;
}

function ValueView({ value, depth = 0, fieldName = "", omitKeys = [] }: {
  value: unknown; depth?: number; fieldName?: string; omitKeys?: string[];
}) {
  if (value === null || value === undefined || value === "") return <span className="text-slate-400">—</span>;
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    const rendered = typeof value === "string" ? formatDisplayValue(value, fieldName) : String(value);
    return <span className="break-words text-slate-700">{rendered}</span>;
  }
  if (Array.isArray(value)) {
    if (!value.length) return <span className="text-slate-400">No records</span>;
    return <div className="w-full min-w-0 space-y-2">
      {value.map((item, index) => <div key={index} className="w-full min-w-0 rounded-lg border border-slate-100 bg-slate-50 p-3">
        <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-slate-400">Item {index + 1}</div>
        <ValueView value={item} depth={depth + 1} fieldName={fieldName} />
      </div>)}
    </div>;
  }
  const row = asRow(value);
  if (!row) return <span className="text-slate-500">Record unavailable</span>;
  const entries = Object.entries(row).filter(([key, item]) => !key.startsWith("__") && item !== undefined && !(depth === 0 && omitKeys.includes(key)));
  if (!entries.length) return <span className="text-slate-400">No details</span>;
  return <dl className={`grid w-full min-w-0 gap-x-5 gap-y-2 ${depth === 0 ? "md:grid-cols-2 xl:grid-cols-3" : "grid-cols-1 md:grid-cols-2"}`}>
    {entries.map(([key, item]) => <div key={key} className={`min-w-0 border-b border-slate-100 pb-2 ${item !== null && typeof item === "object" ? "col-span-full" : ""}`}>
      <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">{formatLabel(key)}</dt>
      <dd className="mt-1 min-w-0 break-words text-xs leading-5"><ValueView value={item} depth={depth + 1} fieldName={key} /></dd>
    </div>)}
  </dl>;
}

function RegisterRecordList({ rows, recordLabel }: { rows: Row[]; recordLabel: string }) {
  if (!rows.length) return <div className="w-full rounded-xl border border-slate-100 bg-slate-50/70 p-4 text-sm text-slate-500">No records</div>;
  return <div className="w-full min-w-0 space-y-3">
    {rows.map((row, index) => {
      const titleKey = ["title", "report_title", "report_name", "name"].find((key) => firstText(row, [key])) || "";
      const identityKey = ["report_id", "distribution_id", "lifecycle_id", "snapshot_id", "record_id", "id"].find((key) => firstText(row, [key])) || "";
      const identity = identityKey ? firstText(row, [identityKey]) : "";
      const statusKey = ["workflow_status", "status", "state", "projection_status", "event_type"].find((key) => firstText(row, [key])) || "";
      const status = statusKey ? firstText(row, [statusKey]) : "";
      const omitted = [titleKey, identityKey, statusKey].filter(Boolean);
      return <article key={`${identity || recordLabel}:${index}`} className="w-full min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="mb-3 flex min-w-0 flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <h4 className="break-words text-sm font-semibold text-slate-900">{titleKey ? firstText(row, [titleKey]) : `${recordLabel} ${index + 1}`}</h4>
            {identity && <p className="mt-1 break-all font-mono text-[10px] leading-5 text-slate-500">{identity}</p>}
          </div>
          {status && <span className="shrink-0 rounded-full bg-slate-100 px-2.5 py-1 text-[10px] font-semibold text-slate-700">{formatDisplayValue(status, statusKey)}</span>}
        </div>
        <ValueView value={row} depth={0} omitKeys={omitted} />
      </article>;
    })}
  </div>;
}

function RegisterPanel({
  title, description, value, error, loading, onRefresh, defaultOpen = false, count, renderValue,
}: {
  title: string; description: string; value: unknown; error?: string; loading: boolean;
  onRefresh: () => void; defaultOpen?: boolean; count?: number; renderValue?: (value: unknown) => ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return <details open={open} onToggle={(event) => setOpen(event.currentTarget.open)} className="group w-full overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
    <summary className="flex cursor-pointer list-none items-center justify-between gap-4 px-5 py-4 marker:hidden">
      <span className="min-w-0">
        <span className="block text-sm font-semibold text-slate-950">{title}</span>
        <span className="mt-1 block text-xs leading-5 text-slate-500">{description}</span>
      </span>
      <span className="flex shrink-0 items-center gap-3">
        {count !== undefined && <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[10px] font-semibold text-slate-600">{count} {count === 1 ? "record" : "records"}</span>}
        <span className="rounded-md border border-slate-200 px-2.5 py-1.5 text-[10px] font-bold uppercase tracking-wide text-slate-500 group-open:bg-slate-950 group-open:text-white">Expand</span>
      </span>
    </summary>
    <div className="border-t border-slate-100 px-5 py-4">
      <div className="mb-3 flex justify-end">
        <IISActionButton type="button" pending={loading} pendingLabel="Refreshing…" onClick={onRefresh}
          className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 disabled:opacity-50">Refresh register</IISActionButton>
      </div>
      {loading ? <div className="rounded-xl bg-slate-50 p-4 text-xs text-slate-500">Loading authorized case records…</div>
        : error ? <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs leading-5 text-rose-800">{error}</div>
          : value === undefined ? <div className="rounded-xl bg-slate-50 p-4 text-xs text-slate-500">No register response has been loaded.</div>
            : count === 0 ? <div className="rounded-xl border border-slate-100 bg-slate-50/70 p-4 text-sm text-slate-500">No records</div>
              : renderValue ? renderValue(value) : <ValueView value={value} />}
    </div>
  </details>;
}

function ReadinessMetric({ label, value, detail }: { label: string; value: ReactNode; detail?: string }) {
  return <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-4">
    <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">{label}</div>
    <div className="mt-2 text-lg font-semibold text-slate-950 break-words">{value}</div>
    {detail && <div className="mt-1 text-[11px] leading-5 text-slate-500">{detail}</div>}
  </div>;
}

function ReadinessRows({ title, rows, kind }: { title: string; rows: Row[]; kind: "check" | "blocker" | "warning" }) {
  const emptyText = kind === "blocker" ? "No blocking criteria" : kind === "warning" ? "No warnings" : "No checks returned";
  return <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4">
    <div className="mb-3 flex items-center justify-between gap-3">
      <h4 className="text-sm font-semibold text-slate-900">{title}</h4>
      <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[10px] font-semibold text-slate-600">{rows.length}</span>
    </div>
    {rows.length === 0 ? <p className="rounded-lg bg-slate-50 px-3 py-3 text-xs text-slate-500">{emptyText}</p>
      : <div className="space-y-2">
        {rows.map((item, index) => {
          const code = firstText(item, ["code", "label", "title"]) || `${kind} ${index + 1}`;
          const detail = firstText(item, ["detail", "message", "description"]).replace(/_/g, " ");
          const passed = item.passed === true;
          const blocking = item.blocking === true;
          return <div key={`${code}:${index}`} className="grid min-w-0 gap-2 rounded-lg border border-slate-100 bg-slate-50/70 px-3 py-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-start">
            <div className="min-w-0">
              <div className="break-words text-xs font-semibold text-slate-800">{formatLabel(code)}</div>
              {detail && <p className="mt-1 break-words text-xs leading-5 text-slate-600">{detail}</p>}
            </div>
            <div className="flex flex-wrap items-center gap-1.5 sm:justify-end">
              {kind === "check" && <span className={`rounded-full px-2 py-1 text-[10px] font-semibold ${passed ? "bg-emerald-100 text-emerald-800" : "bg-rose-100 text-rose-800"}`}>{passed ? "Passed" : "Not passed"}</span>}
              {kind === "check" && <span className={`rounded-full px-2 py-1 text-[10px] font-semibold ${blocking ? "bg-amber-100 text-amber-800" : "bg-slate-100 text-slate-600"}`}>{blocking ? "Blocking" : "Advisory"}</span>}
            </div>
          </div>;
        })}
      </div>}
  </section>;
}

function ReadinessSummary({ title, values }: { title: string; values: Array<[string, unknown]> }) {
  return <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4">
    <h4 className="mb-3 text-sm font-semibold text-slate-900">{title}</h4>
    <dl className="grid grid-cols-2 gap-x-4 gap-y-3">
      {values.map(([label, value]) => <div key={label} className="min-w-0 border-b border-slate-100 pb-2">
        <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">{label}</dt>
        <dd className="mt-1 break-words text-sm font-semibold text-slate-800">{value === null || value === undefined || value === "" ? "—" : String(value)}</dd>
      </div>)}
    </dl>
  </section>;
}

function ClosureReadinessView({ value }: { value: unknown }) {
  const envelope = asRow(value);
  const readiness = asRow(envelope?.closure_readiness) || envelope;
  if (!readiness) return <div className="rounded-xl bg-slate-50 p-4 text-xs text-slate-500">Readiness details are unavailable.</div>;
  const checks = rowsFrom(readiness.checks);
  const blockers = rowsFrom(readiness.blockers);
  const warnings = rowsFrom(readiness.warnings);
  const actions = asRow(readiness.action_summary) || {};
  const findings = asRow(readiness.finding_summary) || {};
  const conclusions = asRow(readiness.conclusion_summary) || {};
  const referrals = asRow(readiness.referral_summary) || {};
  const snapshot = asRow(readiness.latest_final_snapshot);
  const state = readiness.ready === true ? "Ready" : "Not ready";
  const historyHash = firstText(readiness, ["report_distribution_history_sha256"]);
  return <div className="w-full min-w-0 space-y-4">
    <div className="grid min-w-0 grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
      <ReadinessMetric label="Closure state" value={<span className={readiness.ready === true ? "text-emerald-700" : "text-amber-700"}>{state}</span>} detail="Authoritative readiness result" />
      <ReadinessMetric label="Checks" value={checks.length} detail="Governed criteria evaluated" />
      <ReadinessMetric label="Blockers" value={blockers.length} detail="Unmet blocking criteria" />
      <ReadinessMetric label="Warnings" value={warnings.length} detail="Non-blocking observations" />
      <ReadinessMetric label="Case status" value={formatLabel(readiness.case_status)} detail="Current case state" />
    </div>

    <div className="space-y-4">
      <ReadinessRows title="Readiness checks" rows={checks} kind="check" />
      <ReadinessRows title="Blocking criteria" rows={blockers} kind="blocker" />
    </div>
    {warnings.length > 0 && <ReadinessRows title="Warnings" rows={warnings} kind="warning" />}

    <div className="grid min-w-0 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <ReadinessSummary title="Actions" values={[
        ["Total actions", actions.total], ["Active outstanding", actions.active_outstanding],
        ["Unaccountable actions", rowsFrom(actions.unaccountable_action_ids).length || stringArray(actions.unaccountable_action_ids).length],
      ]} />
      <ReadinessSummary title="Findings" values={[["Current findings", findings.total_current], ["Under review", findings.under_review]]} />
      <ReadinessSummary title="Conclusions" values={[["Current conclusions", conclusions.total_current], ["Approved", conclusions.approved], ["Under review", conclusions.under_review]]} />
      <ReadinessSummary title="Referrals" values={[["Total referrals", referrals.total], ["Unresolved", referrals.unresolved]]} />
    </div>

    <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-4">
      <h4 className="mb-3 text-sm font-semibold text-slate-900">Distribution history and preserved snapshot</h4>
      <div className="grid min-w-0 gap-4 lg:grid-cols-2">
        <div className="min-w-0 space-y-2">
          <div className="flex flex-wrap justify-between gap-2 text-xs"><span className="text-slate-500">Distribution events</span><strong className="text-slate-800">{firstText(readiness, ["report_distribution_event_count"]) || "0"}</strong></div>
          <div className="flex flex-wrap justify-between gap-2 text-xs"><span className="text-slate-500">Recipient grants</span><strong className="text-slate-800">{firstText(readiness, ["report_recipient_grant_count"]) || "0"}</strong></div>
          <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Distribution history SHA-256</div>
          <div className="break-all rounded-lg bg-slate-50 p-3 font-mono text-[10px] leading-5 text-slate-600">{historyHash || "No distribution history hash recorded"}</div>
        </div>
        <div className="min-w-0 rounded-lg bg-slate-50 p-3">
          <div className="text-xs font-semibold text-slate-800">Latest final snapshot</div>
          {snapshot ? <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
            <div className="min-w-0"><dt className="text-slate-500">Sequence</dt><dd className="mt-1 font-semibold text-slate-800">{firstText(snapshot, ["snapshot_sequence"]) || "—"}</dd></div>
            <div className="min-w-0"><dt className="text-slate-500">Disposition</dt><dd className="mt-1 font-semibold text-slate-800">{formatLabel(snapshot.disposition)}</dd></div>
            <div className="col-span-2 min-w-0"><dt className="text-slate-500">Snapshot reference</dt><dd className="mt-1 break-all font-mono text-[10px] text-slate-700">{firstText(snapshot, ["snapshot_id"]) || "—"}</dd></div>
            <div className="col-span-2 min-w-0"><dt className="text-slate-500">Snapshot SHA-256</dt><dd className="mt-1 break-all font-mono text-[10px] text-slate-700">{firstText(snapshot, ["snapshot_sha256"]) || "—"}</dd></div>
          </dl> : <p className="mt-2 text-xs leading-5 text-slate-500">No final case snapshot has been preserved.</p>}
        </div>
      </div>
    </section>
  </div>;
}

function WorkflowCard({ title, description, children, defaultOpen = false }: {
  title: string; description: string; children: ReactNode; defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return <details open={open} onToggle={(event) => setOpen(event.currentTarget.open)} className="group w-full overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
    <summary className="flex cursor-pointer list-none items-center justify-between gap-4 px-5 py-4 marker:hidden">
      <span className="min-w-0"><span className="block text-sm font-semibold text-slate-950">{title}</span><span className="mt-1 block text-xs leading-5 text-slate-500">{description}</span></span>
      <span className="shrink-0 rounded-md border border-slate-200 px-2.5 py-1.5 text-[10px] font-bold uppercase tracking-wide text-slate-500 group-open:bg-slate-950 group-open:text-white">Open</span>
    </summary>
    <div className="space-y-5 border-t border-slate-100 px-5 py-5">{children}</div>
  </details>;
}

function FormCard({ title, description, children, onSubmit }: {
  title: string; description: string; children: ReactNode; onSubmit?: (event: FormEvent<HTMLFormElement>) => void;
}) {
  return <section className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
    <div className="mb-4"><h3 className="text-sm font-semibold text-slate-900">{title}</h3><p className="mt-1 text-xs leading-5 text-slate-500">{description}</p></div>
    {onSubmit ? <form onSubmit={onSubmit} className="space-y-4">{children}</form> : <div className="space-y-4">{children}</div>}
  </section>;
}

function labelForReport(row: Row): string {
  return recordOptionLabel(row, firstText(row, ["report_id"]), ["title", "report_title", "report_type"], ["workflow_status", "status"]);
}

function idOptions(rows: Row[], idKeys: string[], titleKeys: string[], statusKeys?: string[]) {
  return rows.map((row) => {
    const value = firstText(row, idKeys);
    return value ? { value, label: recordOptionLabel(row, value, titleKeys, statusKeys) } : null;
  }).filter((item): item is { value: string; label: string } => item !== null);
}

function classifyRank(value: string): number {
  const normalized = value.toUpperCase();
  if (normalized === "RESTRICTED") return 3;
  if (normalized === "CONFIDENTIAL") return 2;
  if (normalized === "INTERNAL") return 1;
  return 2;
}

function allWorkpaperInputReferences(workpaper: Row | null): Row[] {
  if (!workpaper) return [];
  return rowsFrom(workpaper.input_references, ["input_references", "references"]);
}

function sourceInputReferences(workpaper: Row | null): Row[] {
  return allWorkpaperInputReferences(workpaper).filter((item) =>
    firstText(item, ["reference_type", "source_type"]).toUpperCase() === "EVIDENCE_LINK",
  );
}

const REPORT_SOURCE_TYPES = new Set(["EVIDENCE_LINK", "TEMPORAL_RECONSTRUCTION", "HISTORICAL_REPLAY"]);
// Questions and hypotheses are approved-scope context, not Evidence Registry
// inputs. Their exact IDs and hashes are embedded in the immutable workpaper
// input manifest and therefore committed by the workpaper payload hash.
const WORKPAPER_CONTEXT_TYPES = new Set(["QUESTION", "HYPOTHESIS"]);

function reportableWorkpaperInputReferences(workpaper: Row | null): Row[] {
  return allWorkpaperInputReferences(workpaper).filter((item) =>
    REPORT_SOURCE_TYPES.has(firstText(item, ["reference_type", "source_type"]).toUpperCase()),
  );
}

function workpaperContextReferencesComplete(workpaper: Row | null, currentPlan: Row | null, planning: Row, currentScopeId: string): boolean {
  if (!workpaper || !currentPlan || !currentScopeId) return false;
  const inputs = allWorkpaperInputReferences(workpaper);
  const questionIds = [...new Set(stringArray(workpaper.question_ids))].sort();
  const hypothesisIds = [...new Set(stringArray(workpaper.hypothesis_ids))].sort();
  const questionRefs = inputs.filter((item) => firstText(item, ["reference_type", "source_type"]).toUpperCase() === "QUESTION");
  const hypothesisRefs = inputs.filter((item) => firstText(item, ["reference_type", "source_type"]).toUpperCase() === "HYPOTHESIS");
  const refQuestionIds = questionRefs.map((item) => firstText(item, ["reference_id"])).filter(Boolean).sort();
  const refHypothesisIds = hypothesisRefs.map((item) => firstText(item, ["reference_id"])).filter(Boolean).sort();
  const same = (left: string[], right: string[]) => left.length === right.length && left.every((value, index) => value === right[index]);
  if (!same(questionIds, refQuestionIds) || !same(hypothesisIds, refHypothesisIds)) return false;
  if (inputs.some((item) => WORKPAPER_CONTEXT_TYPES.has(firstText(item, ["reference_type", "source_type"]).toUpperCase())
    && (!firstText(item, ["reference_id"]) || !validSha256(item.reference_hash)))) return false;
  const planQuestionIds = new Set(stringArray(currentPlan.question_ids));
  const planHypothesisIds = new Set(stringArray(currentPlan.hypothesis_ids));
  if (questionIds.some((id) => !planQuestionIds.has(id)) || hypothesisIds.some((id) => !planHypothesisIds.has(id))) return false;
  const linkedQuestions = rowsFrom(planning.questions, ["questions"]).filter((row) =>
    questionIds.includes(firstText(row, ["question_id"])) && firstText(row, ["scope_version_id"]) === currentScopeId);
  const linkedHypotheses = rowsFrom(planning.hypotheses, ["hypotheses"]).filter((row) =>
    hypothesisIds.includes(firstText(row, ["hypothesis_id"])) && firstText(row, ["scope_version_id"]) === currentScopeId);
  return linkedQuestions.length === questionIds.length && linkedHypotheses.length === hypothesisIds.length;
}

function unsupportedWorkpaperSourceTypes(workpaper: Row | null): string[] {
  return [...new Set(allWorkpaperInputReferences(workpaper)
    .map((item) => firstText(item, ["reference_type", "source_type"]).toUpperCase() || "UNSPECIFIED_SOURCE_TYPE")
    .filter((value) => !REPORT_SOURCE_TYPES.has(value) && !WORKPAPER_CONTEXT_TYPES.has(value)))];
}

function workpaperSourceReferences(workpaper: Row | null): Row[] {
  if (!workpaper) return [];
  const workpaperId = firstText(workpaper, ["workpaper_id"]);
  const workplanVersion = firstText(workpaper, ["workplan_version"]);
  const workpaperHash = validSha256(workpaper.payload_hash);
  if (!workpaperId || !/^\d+$/.test(workplanVersion) || !workpaperHash) return [];
  const allInputs = allWorkpaperInputReferences(workpaper);
  const reportableInputs = reportableWorkpaperInputReferences(workpaper);
  if (!allInputs.length || unsupportedWorkpaperSourceTypes(workpaper).length) return [];
  const result: Row[] = [{
    source_domain: "IIS", object_type: "ANALYSIS_WORKPAPER", canonical_id: workpaperId,
    source_version: workplanVersion, content_sha256: workpaperHash, relationship: "DERIVED_FROM",
    scope: "Exact independently reviewed workpaper; its immutable payload hash commits to the complete input manifest, including approved question and hypothesis context",
  }];
  for (const input of reportableInputs) {
    const referenceType = firstText(input, ["reference_type", "source_type"]).toUpperCase();
    const referenceId = firstText(input, ["reference_id"]);
    const referenceHash = validSha256(input.reference_hash);
    const referenceVersion = referenceType === "EVIDENCE_LINK" ? firstText(input, ["reference_version"]) : "1";
    if (!referenceId || !/^\d+$/.test(referenceVersion) || !referenceHash) return [];
    result.push({
      source_domain: "IIS", object_type: referenceType, canonical_id: referenceId,
      source_version: referenceVersion, content_sha256: referenceHash, relationship: "REFERENCES",
      scope: `Exact ${formatLabel(referenceType).toLowerCase()} reference captured in the selected analytical workpaper input manifest`,
    });
  }
  return result;
}

function normalizeRecordArray(value: unknown, names: string[]): Row[] {
  return rowsFrom(value, names);
}

export default function ReportingClosureWorkbench({
  context, caseRecord, onCaseRefresh,
}: {
  context: IISCaseApiContext;
  caseRecord: Row;
  onCaseRefresh?: () => void;
}) {
  const [registers, setRegisters] = useState<RegisterState>(EMPTY_REGISTERS);
  const [registerLoading, setRegisterLoading] = useState<Record<RegisterKey, boolean>>({
    reports: false, distributions: false, "closure-readiness": false, "closure-history": false, "final-snapshots": false,
  });
  const [registerErrors, setRegisterErrors] = useState<Partial<Record<RegisterKey, string>>>({});
  const [referenceData, setReferenceData] = useState<Record<string, unknown>>({});
  const [referenceErrors, setReferenceErrors] = useState<string[]>([]);
  const [refreshingAll, setRefreshingAll] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: "success" | "error" | "info"; text: string } | null>(null);
  const [operationResult, setOperationResult] = useState<unknown>(undefined);
  const [derivedRequestId, setDerivedRequestId] = useState("");

  const reports = useMemo(() => normalizeRecordArray(registers.reports, ["reports"]), [registers.reports]);
  const distributions = useMemo(() => normalizeRecordArray(registers.distributions, ["distributions", "report_distributions"]), [registers.distributions]);
  const lifecycleRows = useMemo(() => normalizeRecordArray(registers["closure-history"], ["lifecycle", "closure_history", "events"]), [registers]);
  const snapshots = useMemo(() => normalizeRecordArray(registers["final-snapshots"], ["final_snapshots", "snapshots"]), [registers]);
  const workpapers = useMemo(() => normalizeRecordArray(referenceData.workpapers, ["workpapers"]), [referenceData.workpapers]);
  const evidenceContext = asRow(referenceData.evidence) || {};
  const derivedRequests = useMemo(() => normalizeRecordArray(evidenceContext.derived_artifact_requests, ["derived_artifact_requests"]), [referenceData.evidence]);
  const readyDerivedRequests = useMemo(() => derivedRequests.filter((row) =>
    firstText(row, ["request_status"]).toUpperCase() === "READY_FOR_REGISTRY" && !firstText(row, ["canonical_evidence_id"]),
  ), [derivedRequests]);
  const selectedDerivedRequest = readyDerivedRequests.find((row) => firstText(row, ["derived_request_id"]) === derivedRequestId) || null;
  const assignments = useMemo(() => normalizeRecordArray(referenceData.assignments, ["assignments"]), [referenceData.assignments]);
  const caseActions = useMemo(() => normalizeRecordArray(referenceData.actions, ["actions"]), [referenceData.actions]);
  const caseEvidenceLinks = useMemo(() => normalizeRecordArray(evidenceContext.evidence_links, ["evidence_links"]), [referenceData.evidence]);
  const planning = asRow(referenceData.planning) || {};
  const listedWorkplans = rowsFrom(planning.workplans, ["workplans"]);
  const currentApprovedPlanSummary = asRow(planning.current_approved_workplan);
  const currentApprovedPlanRecord = currentApprovedPlanSummary
    ? listedWorkplans.find((item) => firstText(item, ["workplan_id"]) === firstText(currentApprovedPlanSummary, ["workplan_id"])
      && Number(item.version_number || 0) === Number(currentApprovedPlanSummary.version_number || 0)
      && firstText(item, ["status"]).toUpperCase() === "APPROVED"
      && firstText(item, ["scope_version_id"]) === firstText(currentApprovedPlanSummary, ["scope_version_id"])) || null
    : null;
  // The bounded current_approved_workplan projection omits its digest; the
  // case-scoped workplans list carries the digest for the exact same identity.
  // Merge only that matching immutable record, never a different version.
  const currentPlan = currentApprovedPlanSummary
    ? { ...currentApprovedPlanSummary, plan_hash: firstText(currentApprovedPlanRecord, ["plan_hash"]) }
    : listedWorkplans.find((item) => firstText(item, ["status"]).toUpperCase() === "APPROVED") || null;
  const currentScopeVersion = Number(planning.current_scope_version || caseRecord.current_scope_version || 0);
  const currentScopeId = firstText(currentPlan, ["scope_version_id"]);
  const currentWorkplanId = firstText(currentPlan, ["workplan_id"]);
  const currentWorkplanVersion = Number(currentPlan?.version_number || planning.current_workplan_version || caseRecord.current_workplan_version || 0);

  const [selectedReportId, setSelectedReportId] = useState("");
  const [reportDetail, setReportDetail] = useState<Row | null>(null);
  const [reportDetailLoading, setReportDetailLoading] = useState(false);
  const [selectedVersion, setSelectedVersion] = useState("");
  const [disclosures, setDisclosures] = useState<Row[]>([]);
  const [artifacts, setArtifacts] = useState<Row[]>([]);
  const [generationRuns, setGenerationRuns] = useState<unknown>(undefined);
  const [generationRunsLoading, setGenerationRunsLoading] = useState(false);
  const [generationRunsError, setGenerationRunsError] = useState<string | null>(null);
  const [generationRecoveryReason, setGenerationRecoveryReason] = useState(
    "Recover the PDF and generation record for the existing immutable report document after the interrupted original generation attempt.",
  );
  const [artifactLoading, setArtifactLoading] = useState(false);
  const [artifactError, setArtifactError] = useState<string | null>(null);
  const [selectedDisclosureId, setSelectedDisclosureId] = useState("");
  const [verifiedDisclosureId, setVerifiedDisclosureId] = useState("");
  const [selectedArtifactId, setSelectedArtifactId] = useState("");
  const [artifactVerification, setArtifactVerification] = useState<{ status: "idle" | "loading" | "verified" | "failed"; data: Row | null; error: string | null }>({
    status: "idle", data: null, error: null,
  });
  const verificationQueryRef = useRef<string | null>(null);
  const [selectedDistributionId, setSelectedDistributionId] = useState("");
  const [selectedClosureLifecycleId, setSelectedClosureLifecycleId] = useState("");
  const [selectedReopeningLifecycleId, setSelectedReopeningLifecycleId] = useState("");
  const [selectedLifecycleDetailId, setSelectedLifecycleDetailId] = useState("");
  const [lifecycleDetail, setLifecycleDetail] = useState<unknown>(undefined);
  const requestKeysRef = useRef<Map<string, string>>(new Map());
  const generationRunsRequestRef = useRef(0);

  const [workpaperId, setWorkpaperId] = useState("");
  const [selectedWorkpaper, setSelectedWorkpaper] = useState<Row | null>(null);
  const [workpaperLoading, setWorkpaperLoading] = useState(false);
  const [generationMode, setGenerationMode] = useState("CREATE");
  const [reportTitle, setReportTitle] = useState("");
  const [reportType, setReportType] = useState("DETAILED_INVESTIGATION_REPORT");
  const [reportPurpose, setReportPurpose] = useState("Prepare an evidence-grounded investigation report for authorized internal review.");
  const [generationReason, setGenerationReason] = useState("Initial governed report generation for this investigation.");
  const [audience, setAudience] = useState("INTERNAL_REVIEWER");
  const [reportDisclosureLayer, setReportDisclosureLayer] = useState("INVESTIGATIVE_ASSESSMENT");
  const [projectionDisclosureLayer, setProjectionDisclosureLayer] = useState("INVESTIGATIVE_ASSESSMENT");
  const [classification, setClassification] = useState(() => {
    const value = textValue(caseRecord.case_classification).toUpperCase();
    return ["INTERNAL", "CONFIDENTIAL", "RESTRICTED"].includes(value) ? value : "CONFIDENTIAL";
  });
  const [layout, setLayout] = useState("institutional_standard");
  const [executiveSummary, setExecutiveSummary] = useState("");
  const [scopeAssessment, setScopeAssessment] = useState("");
  const [findingsNarrative, setFindingsNarrative] = useState("");
  const [conclusionNarrative, setConclusionNarrative] = useState("");
  const reportContentSections = [
    {
      sectionId: "executive_summary", label: "Executive summary", value: executiveSummary, onChange: setExecutiveSummary, rows: 4,
      hint: "A concise statement of the mandate, review performed and principal result. Do not assert findings not supported by the selected sources.",
    },
    {
      sectionId: "scope_and_methodology", label: "Scope and assessment", value: scopeAssessment, onChange: setScopeAssessment, rows: 4,
      hint: "Describe the approved scope and the work performed within it.",
    },
    {
      sectionId: "findings_and_analysis", label: "Findings and analysis", value: findingsNarrative, onChange: setFindingsNarrative, rows: 6,
      hint: "For each approved criterion, state the procedure performed, outcome (passed, failed, partially established or not assessed), cited source references, exceptions and limitations. Use [[source:exact-source-reference-id]] to link a finding to its exact source-register entry. Do not infer successful operation from an approved methodology or registered evidence alone.",
    },
    {
      sectionId: "conclusion_and_limitations", label: "Conclusion", value: conclusionNarrative, onChange: setConclusionNarrative, rows: 4,
      hint: "State the bounded conclusion and any unresolved matters.",
    },
  ] as const;
  const invalidReportContentSections = reportContentSections.filter(
    (section) => !measureReportSectionContent(section.value).isValid,
  );
  const reportContentWithinLimits = invalidReportContentSections.length === 0;

  const [reviewDecision, setReviewDecision] = useState("RECOMMEND_APPROVAL");
  const [reviewRationale, setReviewRationale] = useState("");
  const [approvalDecision, setApprovalDecision] = useState("APPROVE");
  const [approvalRationale, setApprovalRationale] = useState("");
  const [disclosureRecipientClass, setDisclosureRecipientClass] = useState("INTERNAL_REVIEWER");
  const [disclosureRationale, setDisclosureRationale] = useState("");
  const [distributionPurpose, setDistributionPurpose] = useState("INTERNAL_OVERSIGHT");
  const [distributionPurposeStatement, setDistributionPurposeStatement] = useState("");
  const [distributionRationale, setDistributionRationale] = useState("");
  const [recipientAssignmentId, setRecipientAssignmentId] = useState("");
  const [distributionExpiry, setDistributionExpiry] = useState("");
  const [distributionDecision, setDistributionDecision] = useState("APPROVE");
  const [distributionDecisionRationale, setDistributionDecisionRationale] = useState("");
  const [recipientConfirmed, setRecipientConfirmed] = useState(false);
  const [purposeConfirmed, setPurposeConfirmed] = useState(false);
  const [projectionConfirmed, setProjectionConfirmed] = useState(false);
  const [handoffResult, setHandoffResult] = useState("ACKNOWLEDGED");
  const [handoffReceipt, setHandoffReceipt] = useState("");
  const [handoffRationale, setHandoffRationale] = useState("");
  const [revokeRationale, setRevokeRationale] = useState("");
  const [closureDisposition, setClosureDisposition] = useState("RESOLVED");
  const [closureRationale, setClosureRationale] = useState("");
  const [outstandingActionTreatment, setOutstandingActionTreatment] = useState("NONE");
  const [closureDecision, setClosureDecision] = useState("APPROVE");
  const [closureDecisionRationale, setClosureDecisionRationale] = useState("");
  const [reopeningReason, setReopeningReason] = useState("MATERIAL_NEW_EVIDENCE");
  const [reopeningTriggerEvidenceId, setReopeningTriggerEvidenceId] = useState("");
  const [reopeningTriggerActionId, setReopeningTriggerActionId] = useState("");
  const [reopeningTriggerRelevance, setReopeningTriggerRelevance] = useState("");
  const [reopeningRationale, setReopeningRationale] = useState("");
  const [reopeningDecision, setReopeningDecision] = useState("APPROVE");
  const [reopeningDecisionRationale, setReopeningDecisionRationale] = useState("");
  const [compareFromVersion, setCompareFromVersion] = useState("");
  const [compareToVersion, setCompareToVersion] = useState("");

  const loaders = useMemo(() => ({
    reports: () => api.listReports(context, 200),
    distributions: () => api.listReportDistributions(context),
    "closure-readiness": () => api.getCaseClosureReadiness(context),
    "closure-history": () => api.listCaseClosureHistory(context),
    "final-snapshots": () => api.listCaseFinalSnapshots(context),
  }), [context]);

  const refreshRegister = useCallback(async (key: RegisterKey) => {
    setRegisterLoading((current) => ({ ...current, [key]: true }));
    setRegisterErrors((current) => ({ ...current, [key]: undefined }));
    try {
      const value = await loaders[key]();
      setRegisters((current) => ({ ...current, [key]: value }));
      setRegisterErrors((current) => ({ ...current, [key]: undefined }));
    } catch (error) {
      setRegisterErrors((current) => ({ ...current, [key]: error instanceof Error ? error.message : "The register could not be loaded." }));
    } finally {
      setRegisterLoading((current) => ({ ...current, [key]: false }));
    }
  }, [loaders]);

  const refreshReferences = useCallback(async () => {
    const entries: Array<[string, () => Promise<unknown>]> = [
      ["planning", () => api.getPlanningBundle(context)],
      ["workpapers", () => api.listAnalysisWorkpapers(context, 200)],
      ["evidence", () => api.getCaseEvidenceMatrix(context)],
      ["findings", () => api.listFindings(context)],
      ["conclusions", () => api.listConclusions(context)],
      ["assignments", () => api.listAssignments(context)],
      ["actions", () => api.listActions(context, 200)],
    ];
    const errors: string[] = [];
    const values: Record<string, unknown> = {};
    await Promise.all(entries.map(async ([key, load]) => {
      try { values[key] = await load(); }
      catch (error) { errors.push(`${formatLabel(key)}: ${error instanceof Error ? error.message : "Could not load"}`); }
    }));
    setReferenceData(values);
    setReferenceErrors(errors);
  }, [context]);

  const refreshAll = useCallback(async () => {
    setRefreshingAll(true);
    await Promise.all([
      ...(Object.keys(loaders) as RegisterKey[]).map((key) => refreshRegister(key)),
      refreshReferences(),
    ]);
    setRefreshingAll(false);
  }, [loaders, refreshRegister, refreshReferences]);

  useEffect(() => { void refreshAll(); }, [refreshAll]);

  // A QR scan returns to this authenticated case page with an opaque artifact
  // reference. Verification uses the existing case-read operation and never
  // retrieves or exposes the confidential PDF bytes.
  useEffect(() => {
    if (typeof window === "undefined") return;
    const query = new URLSearchParams(window.location.search);
    const reportId = (query.get("verifyReport") || "").trim();
    const versionRaw = (query.get("verifyVersion") || "").trim();
    const artifactId = (query.get("verifyArtifact") || "").trim();
    if (!reportId || !artifactId || !/^[1-9][0-9]*$/.test(versionRaw)) return;
    const version = Number(versionRaw);
    if (!Number.isSafeInteger(version) || version < 1) return;
    const requestKey = `${reportId}:${version}:${artifactId}`;
    if (verificationQueryRef.current === requestKey) return;
    verificationQueryRef.current = requestKey;
    setSelectedReportId(reportId);
    setSelectedVersion(String(version));
    setArtifactVerification({ status: "loading", data: null, error: null });
    api.verifyReportArtifact(context, reportId, version, artifactId).then((value) => {
      const result = unwrapRecord(value, "verification");
      if (!result || result.integrity_verified !== true) {
        setArtifactVerification({ status: "failed", data: result, error: "The server did not confirm the registered PDF integrity check." });
        return;
      }
      setArtifactVerification({ status: "verified", data: result, error: null });
    }).catch((error) => {
      setArtifactVerification({
        status: "failed", data: null,
        error: error instanceof Error ? error.message : "The report artifact could not be verified. Confirm your sign-in and case access permissions.",
      });
    });
  }, [context.workspaceId, context.investigationId, context.accessPurpose]);

  useEffect(() => {
    // Invalidate any generation-history request belonging to the previous report.
    generationRunsRequestRef.current += 1;
    setGenerationRuns(undefined);
    setGenerationRunsLoading(false);
    setGenerationRunsError(null);
    setArtifactLoading(false);
    setArtifactError(null);
    setSelectedArtifactId("");
    if (!selectedReportId) {
      setReportDetail(null);
      setSelectedVersion("");
      setDisclosures([]);
      setArtifacts([]);
      return;
    }
    let active = true;
    setReportDetailLoading(true);
    api.getReport(context, selectedReportId).then((value) => {
      if (!active) return;
      const detail = unwrapRecord(value, "report");
      setReportDetail(detail);
      const current = Number(detail?.current_version || detail?.current_version_record && asRow(detail.current_version_record)?.version_number || 1);
      const verificationQuery = typeof window !== "undefined" ? new URLSearchParams(window.location.search) : null;
      const requestedReportId = verificationQuery?.get("verifyReport") || "";
      const requestedVersionRaw = verificationQuery?.get("verifyVersion") || "";
      const requestedVersion = Number(requestedVersionRaw);
      const queryVersionIsValid = requestedReportId === selectedReportId
        && /^[1-9][0-9]*$/.test(requestedVersionRaw)
        && Number.isSafeInteger(requestedVersion)
        && requestedVersion > 0;
      setSelectedVersion(String(queryVersionIsValid ? requestedVersion : current));
      setSelectedDisclosureId("");
      setVerifiedDisclosureId("");
      setSelectedArtifactId("");
    }).catch((error) => {
      if (active) {
        setReportDetail(null);
        setMessage({ tone: "error", text: error instanceof Error ? error.message : "The selected report could not be retrieved." });
      }
    }).finally(() => { if (active) setReportDetailLoading(false); });
    return () => { active = false; };
  }, [context, selectedReportId]);

  useEffect(() => {
    if (!selectedReportId || !selectedVersion || !Number.isInteger(Number(selectedVersion))) {
      setDisclosures([]);
      setArtifacts([]);
      setVerifiedDisclosureId("");
      setSelectedArtifactId("");
      setArtifactLoading(false);
      setArtifactError(null);
      return;
    }
    let active = true;
    setDisclosures([]);
    setArtifacts([]);
    setSelectedArtifactId("");
    setArtifactError(null);
    setArtifactLoading(true);

    // Keep disclosure and artifact lookup outcomes independent. The artifact
    // selector has its own loading, empty and failure states.
    api.listReportDisclosures(context, selectedReportId, Number(selectedVersion)).then((value) => {
      if (active) setDisclosures(rowsFrom(value, ["disclosures", "projections"]));
    }).catch((error) => {
      if (active) setMessage({ tone: "error", text: error instanceof Error ? error.message : "Report disclosure records could not be loaded." });
    });

    api.listReportArtifacts(context, selectedReportId, Number(selectedVersion)).then((value) => {
      if (active) {
        setArtifacts(rowsFrom(value, ["artifacts"]));
        setArtifactError(null);
      }
    }).catch((error) => {
      if (active) {
        setArtifacts([]);
        setArtifactError(error instanceof Error ? error.message : "Available report artifacts could not be loaded.");
      }
    }).finally(() => {
      if (active) setArtifactLoading(false);
    });

    return () => { active = false; };
  }, [context, selectedReportId, selectedVersion]);

  useEffect(() => {
    if (!selectedDerivedRequest) return;
    const sourceWorkpaperId = firstText(selectedDerivedRequest, ["methodology_source_workpaper_id"]);
    if (sourceWorkpaperId && workpaperId !== sourceWorkpaperId) setWorkpaperId(sourceWorkpaperId);
    const approvedTitle = firstText(selectedDerivedRequest, ["title"]);
    if (approvedTitle) setReportTitle(approvedTitle);
  }, [selectedDerivedRequest, workpaperId]);

  useEffect(() => {
    if (!workpaperId) {
      setSelectedWorkpaper(null);
      setWorkpaperLoading(false);
      return;
    }
    let active = true;
    const requestContext = {
      workspaceId: context.workspaceId,
      investigationId: context.investigationId,
      accessPurpose: context.accessPurpose,
    };
    setWorkpaperLoading(true);
    api.getAnalysisWorkpaper(requestContext, workpaperId).then((value) => {
      if (!active) return;
      setSelectedWorkpaper(unwrapRecord(value, "workpaper"));
    }).catch((error) => {
      if (active) {
        setSelectedWorkpaper(null);
        setMessage({ tone: "error", text: error instanceof Error ? error.message : "The selected workpaper could not be retrieved." });
      }
    }).finally(() => { if (active) setWorkpaperLoading(false); });
    return () => { active = false; };
  }, [context.workspaceId, context.investigationId, context.accessPurpose, workpaperId]);

  const versions = useMemo(() => reportVersionRows(reportDetail), [reportDetail]);
  const versionOptions = useMemo(() => versions.map((row) => {
    const number = versionNumber(row);
    return number ? { value: String(number), label: `Version ${number} · ${formatLabel(row.workflow_status || row.status || "unknown")}` } : null;
  }).filter((item): item is { value: string; label: string } => item !== null), [versions]);
  const reportOptions = useMemo(() => idOptions(reports, ["report_id"], ["title", "report_type"], ["workflow_status", "status"]), [reports]);
  const disclosureOptions = useMemo(() => idOptions(disclosures, ["disclosure_id"], ["disclosure_layer", "recipient_class"], ["projection_status"]), [disclosures]);
  const artifactOptions = useMemo(() => idOptions(artifacts, ["artifact_id"], ["file_name", "artifact_status"], ["artifact_status"]), [artifacts]);
  const distributionOptions = useMemo(() => idOptions(distributions, ["distribution_id"], ["recipient_type", "purpose_code", "delivery_channel"], ["state", "last_event_type"]), [distributions]);
  const lifecycleOptions = useMemo(() => idOptions(lifecycleRows, ["lifecycle_id"], ["lifecycle_type", "disposition"], ["event_type"]), [lifecycleRows]);
  const closurePendingOptions = useMemo(() => lifecycleRows.filter((row) =>
    firstText(row, ["lifecycle_type"]).toUpperCase() === "CLOSURE" && firstText(row, ["event_type"]).toUpperCase() === "CLOSURE_REQUESTED",
  ).map((row) => ({ value: firstText(row, ["lifecycle_id"]), label: recordOptionLabel(row, firstText(row, ["lifecycle_id"]), ["disposition", "lifecycle_type"], ["event_type"]) })).filter((item) => item.value), [lifecycleRows]);
  const reopeningPendingOptions = useMemo(() => lifecycleRows.filter((row) =>
    firstText(row, ["lifecycle_type"]).toUpperCase() === "REOPENING" && firstText(row, ["event_type"]).toUpperCase() === "REOPEN_REQUESTED",
  ).map((row) => ({ value: firstText(row, ["lifecycle_id"]), label: recordOptionLabel(row, firstText(row, ["lifecycle_id"]), ["lifecycle_type"], ["event_type"]) })).filter((item) => item.value), [lifecycleRows]);

  const matchingWorkpapers = useMemo(() => workpapers.filter((row) =>
    firstText(row, ["status"]).toUpperCase() === "REVIEWED" && Boolean(firstText(row, ["workpaper_id"])),
  ), [workpapers]);
  const workpaperOptions = useMemo(() => idOptions(matchingWorkpapers, ["workpaper_id"], ["title", "analysis_code", "methodology_name"], ["status"]), [matchingWorkpapers]);
  const selectedWorkpaperInputs = useMemo(() => sourceInputReferences(selectedWorkpaper), [selectedWorkpaper]);
  const allSelectedWorkpaperInputs = useMemo(() => allWorkpaperInputReferences(selectedWorkpaper), [selectedWorkpaper]);
  const reportableSelectedWorkpaperInputs = useMemo(() => reportableWorkpaperInputReferences(selectedWorkpaper), [selectedWorkpaper]);
  const unsupportedSourceTypes = useMemo(() => unsupportedWorkpaperSourceTypes(selectedWorkpaper), [selectedWorkpaper]);
  const selectedWorkpaperId = firstText(selectedWorkpaper, ["workpaper_id"]);
  const requestPinnedWorkpaper = Boolean(selectedDerivedRequest)
    && firstText(selectedDerivedRequest, ["methodology_source_workpaper_id"]) === selectedWorkpaperId;
  const selectedWorkpaperListed = matchingWorkpapers.some((row) => firstText(row, ["workpaper_id"]) === selectedWorkpaperId);
  const selectedWorkpaperContextComplete = workpaperContextReferencesComplete(selectedWorkpaper, currentPlan, planning, currentScopeId);
  const generationSourceReferences = useMemo(() => workpaperSourceReferences(selectedWorkpaper), [selectedWorkpaper]);
  const selectedWorkpaperMatchesCurrentPlan = Boolean(selectedWorkpaper)
    && (selectedWorkpaperListed || requestPinnedWorkpaper)
    && firstText(selectedWorkpaper, ["status"]).toUpperCase() === "REVIEWED"
    && Boolean(currentScopeId) && firstText(selectedWorkpaper, ["scope_version_id"]) === currentScopeId
    && Number(selectedWorkpaper?.scope_version_number || 0) === currentScopeVersion
    && Boolean(currentWorkplanId) && firstText(selectedWorkpaper, ["workplan_id"]) === currentWorkplanId
    && Number(selectedWorkpaper?.workplan_version || 0) === currentWorkplanVersion
    && selectedWorkpaperContextComplete;
  const sourceReferenceIdentities = generationSourceReferences.map((item) => [
    firstText(item, ["source_domain"]), firstText(item, ["object_type"]),
    firstText(item, ["canonical_id"]), firstText(item, ["source_version"]),
  ].join("|"));
  const sourceManifestComplete = selectedWorkpaperMatchesCurrentPlan
    && allSelectedWorkpaperInputs.length > 0
    && unsupportedSourceTypes.length === 0
    && generationSourceReferences.length === reportableSelectedWorkpaperInputs.length + 1
    && new Set(sourceReferenceIdentities).size === sourceReferenceIdentities.length;
  const approvedProcedure = useMemo(() => {
    if (!selectedWorkpaper || !currentPlan) return null;
    const methodVersion = firstText(selectedWorkpaper, ["methodology_version"]);
    const prefix = `WORKPLAN-${currentWorkplanVersion}/`;
    if (!methodVersion.startsWith(prefix)) return null;
    const procedureCode = methodVersion.slice(prefix.length);
    const workpaperMethodName = firstText(selectedWorkpaper, ["methodology_name"]);
    const procedures = rowsFrom(currentPlan.methodology_procedures, ["methodology_procedures"]);
    const procedure = procedures.find((item) => firstText(item, ["procedure_code"]) === procedureCode
      && firstText(item, ["title"]) === workpaperMethodName) || null;
    if (!procedure) return null;
    if (selectedDerivedRequest) {
      const requestVersion = firstText(selectedDerivedRequest, ["methodology_version"]);
      const requestWorkplanVersion = Number(selectedDerivedRequest.methodology_source_workplan_version || 0);
      if (requestVersion !== methodVersion || requestWorkplanVersion !== currentWorkplanVersion
        || firstText(selectedDerivedRequest, ["methodology_name"]) !== workpaperMethodName
        || !stringArray(procedure.supported_artifact_types).includes(firstText(selectedDerivedRequest, ["artifact_type"]))) return null;
    }
    return procedure;
  }, [selectedWorkpaper, selectedDerivedRequest, currentPlan, currentWorkplanVersion]);

  // A derived request pins one exact workpaper. Treat the selector/effect/fetch
  // handoff as pending until that exact full record is present, not as a blocker.
  const approvedRequestWorkpaperId = firstText(selectedDerivedRequest, ["methodology_source_workpaper_id"]);
  const approvedRequestWorkpaperLoading = Boolean(selectedDerivedRequest && approvedRequestWorkpaperId)
    && (workpaperId !== approvedRequestWorkpaperId
      || workpaperLoading
      || firstText(selectedWorkpaper, ["workpaper_id"]) !== approvedRequestWorkpaperId);

  const methodologyNarrative = useMemo(() => {
    if (approvedRequestWorkpaperLoading) {
      return {
        description: "",
        criteria: [] as AssessmentCriterionRecord[],
        assumptions: [],
        exclusions: [],
        limitations: [],
        linkedQuestionCount: 0,
        linkedHypothesisCount: 0,
        valid: false,
        issues: [],
      };
    }
    const workpaper = selectedWorkpaper;
    const inputManifest = asRow(workpaper?.input_manifest) || {};
    const currentQuestionIds = stringArray(currentPlan?.question_ids);
    const currentHypothesisIds = stringArray(currentPlan?.hypothesis_ids);
    const questionIds = stringArray(workpaper?.question_ids).filter((id) => currentQuestionIds.includes(id));
    const hypothesisIds = stringArray(workpaper?.hypothesis_ids).filter((id) => currentHypothesisIds.includes(id));
    const linkedQuestions = rowsFrom(planning.questions, ["questions"]).filter((row) =>
      questionIds.includes(firstText(row, ["question_id"]))
      && firstText(row, ["scope_version_id"]) === currentScopeId);
    const linkedHypotheses = rowsFrom(planning.hypotheses, ["hypotheses"]).filter((row) =>
      hypothesisIds.includes(firstText(row, ["hypothesis_id"]))
      && firstText(row, ["scope_version_id"]) === currentScopeId);
    const description = firstText(approvedProcedure, ["method"]);

    // Criteria are materialized only from the backend's effective, hash-verified,
    // independently reviewed and approved revision for this exact scope/workplan.
    // Legacy question.criteria_json is intentionally not a report-generation source.
    const criteriaByQuestion = linkedQuestions.map((question) => {
      const approved = asRow(question.approved_assessment_criteria);
      const questionId = firstText(question, ["question_id"]);
      const questionCode = firstText(question, ["question_code", "code"]);
      const isCurrentApproval = Boolean(approved)
        && firstText(approved, ["scope_version_id"]) === currentScopeId
        && firstText(approved, ["workplan_id"]) === firstText(currentPlan, ["workplan_id"])
        && Number(approved?.workplan_version_number || 0) === Number(currentPlan?.version_number || 0)
        && firstText(approved, ["scope_hash"]) === firstText(currentPlan, ["scope_hash"])
        && firstText(approved, ["workplan_hash"]) === firstText(currentPlan, ["plan_hash"])
        && firstText(approved, ["question_record_hash"]) === firstText(question, ["record_hash"]);
      const rawCriteria = Array.isArray(approved?.criteria) ? approved.criteria : [];
      const criteria = rawCriteria.map((value): AssessmentCriterionRecord | null => {
        const criterion = asRow(value);
        if (!criterion) return null;
        return {
          question_id: questionId,
          ...(questionCode ? { question_code: questionCode } : {}),
          criterion_code: firstText(criterion, ["criterion_code"]),
          statement: firstText(criterion, ["statement"]),
          evaluation_method: firstText(criterion, ["evaluation_method"]),
          acceptance_condition: firstText(criterion, ["acceptance_condition"]),
          failure_condition: firstText(criterion, ["failure_condition"]),
          evidence_requirements: stringArray(criterion.evidence_requirements),
        };
      });
      const completeCriteria = criteria.length === rawCriteria.length
        && criteria.every((criterion): criterion is AssessmentCriterionRecord => {
          if (!criterion) return false;
          return Boolean(criterion.question_id)
            && criterion.criterion_code.length >= 2 && criterion.criterion_code.length <= 32
            && criterion.statement.length >= 12 && criterion.statement.length <= 4000
            && criterion.evaluation_method.length >= 12 && criterion.evaluation_method.length <= 8000
            && criterion.acceptance_condition.length >= 12 && criterion.acceptance_condition.length <= 4000
            && criterion.failure_condition.length >= 12 && criterion.failure_condition.length <= 4000
            && criterion.evidence_requirements.length >= 1 && criterion.evidence_requirements.length <= 30
            && criterion.evidence_requirements.every((item) => item.length >= 1 && item.length <= 1000);
        });
      return {
        questionId,
        valid: isCurrentApproval && completeCriteria,
        criteria: criteria.filter((item): item is AssessmentCriterionRecord => item !== null),
      };
    });
    const criteriaCoverageComplete = linkedQuestions.length > 0
      && criteriaByQuestion.length === linkedQuestions.length
      && criteriaByQuestion.every((item) => item.valid);
    const criteria = criteriaByQuestion.flatMap((item) => item.criteria);

    const assumptions = uniqueStrings([
      ...stringArray(inputManifest.assumptions),
      ...linkedQuestions.flatMap((row) => stringArray(row.assumptions_json)),
      ...linkedHypotheses.flatMap((row) => stringArray(row.assumptions_json)),
    ]);
    const exclusions = uniqueStrings(linkedQuestions.flatMap((row) => stringArray(row.exclusions_json)));
    const limitations = uniqueStrings([
      ...stringArray(inputManifest.limitations),
      ...rowsFrom(workpaper?.discrepancies).flatMap((row) => stringArray(row.limitations_json)),
      ...rowsFrom(workpaper?.hypothesis_examinations).flatMap((row) => stringArray(row.limitations_json)),
    ]);
    const issues: string[] = [];
    if (!workpaper || !selectedWorkpaperMatchesCurrentPlan) issues.push("Select a reviewed workpaper bound to the current approved scope and workplan.");
    if (!approvedProcedure || description.length < 12 || description.length > 4000) issues.push("The methodology must resolve to one exact procedure in the current approved workplan.");
    if (planning.assessment_criteria_available !== true) {
      issues.push("Governed assessment criteria are unavailable because the criteria integrity schema is not fully available. Resolve the shared criteria-governance configuration before preparing this report.");
    } else if (!criteriaCoverageComplete) {
      issues.push("Every question linked to this workpaper must have a current, hash-verified, independently reviewed and approved assessment-criteria revision for the exact approved scope and workplan. Complete the Assessment Criteria Governance workflow in Planning & Scope.");
    }
    if (criteria.length > 50) issues.push("The linked approved assessment criteria exceed the report contract limit of 50 structured criteria. Reconcile the governed criteria before preparing a newly reviewed workpaper.");
    if (assumptions.length > 50 || exclusions.length > 50 || limitations.length > 100
      || [...assumptions, ...exclusions].some((item) => item.length > 1000) || limitations.some((item) => item.length > 2000)) {
      issues.push("The approved source narrative exceeds the report contract limits; reconcile the source records before generating this report.");
    }
    return { description, criteria, assumptions, exclusions, limitations, linkedQuestionCount: linkedQuestions.length,
      linkedHypothesisCount: linkedHypotheses.length, valid: issues.length === 0, issues };
  }, [selectedWorkpaper, selectedWorkpaperMatchesCurrentPlan, currentPlan, planning.questions, planning.hypotheses, planning.assessment_criteria_available, currentScopeId, approvedProcedure, approvedRequestWorkpaperLoading]);
  const approvedDerivedValidation = useMemo(() => {
    if (!selectedDerivedRequest) return { valid: false, issues: [] as string[] };
    if (approvedRequestWorkpaperLoading) return { valid: false, issues: [] as string[] };
    const issues: string[] = [];
    const request = selectedDerivedRequest;
    const workpaper = selectedWorkpaper;
    const requestInputIds = stringArray(request.input_evidence_link_ids_json).sort();
    const allWorkpaperInputs = allWorkpaperInputReferences(workpaper);
    const workpaperInputs = sourceInputReferences(workpaper);
    const workpaperInputIds = workpaperInputs.map((item) => firstText(item, ["reference_id"])).filter(Boolean).sort();
    const requestWorkpaperHash = validSha256(request.methodology_source_workpaper_hash);
    const requestWorkplanHash = validSha256(request.methodology_source_workplan_hash);
    if (!workpaper) issues.push("The exact reviewed workpaper has not loaded.");
    if (!selectedWorkpaperMatchesCurrentPlan) issues.push("The exact request-pinned workpaper could not be verified as independently reviewed and bound to the current approved scope and workplan.");
    if (allWorkpaperInputs.some((item) => {
      const type = firstText(item, ["reference_type", "source_type"]).toUpperCase();
      return type !== "EVIDENCE_LINK" && !WORKPAPER_CONTEXT_TYPES.has(type);
    })) issues.push("The approved Derived Artifact request permits only its declared evidence links as material inputs. Other material source types are not supported; approved question and hypothesis context remains committed inside the immutable workpaper hash.");
    if (!selectedWorkpaperContextComplete) issues.push("The workpaper question and hypothesis references do not reconcile to its exact approved workplan and current-scope records.");
    if (firstText(request, ["request_status"]).toUpperCase() !== "READY_FOR_REGISTRY") issues.push("The Derived Artifact request is not READY FOR REGISTRY.");
    if (firstText(request, ["methodology_source_workpaper_id"]) !== firstText(workpaper, ["workpaper_id"])) issues.push("The selected workpaper is not the exact workpaper pinned by the approved request.");
    if (!workpaper || firstText(workpaper, ["status"]).toUpperCase() !== "REVIEWED" || !firstText(workpaper, ["reviewed_by_user_id"]) || !firstText(workpaper, ["reviewed_at"])) issues.push("The source workpaper does not carry a completed independent review.");
    if (!requestWorkpaperHash || validSha256(workpaper?.payload_hash) !== requestWorkpaperHash) issues.push("The workpaper hash does not match the approved request snapshot.");
    if (!requestWorkplanHash) issues.push("The approved request does not carry a valid workplan SHA-256.");
    if (requestWorkplanHash && validSha256(currentPlan?.plan_hash) !== requestWorkplanHash) issues.push("The approved workplan hash does not match the exact current approved workplan.");
    if (firstText(request, ["methodology_source_workplan_id"]) !== currentWorkplanId || Number(request.methodology_source_workplan_version || 0) !== currentWorkplanVersion) issues.push("The approved request is not bound to the current approved workplan.");
    if (firstText(workpaper, ["workplan_id"]) !== currentWorkplanId || Number(workpaper?.workplan_version || 0) !== currentWorkplanVersion) issues.push("The reviewed workpaper is not bound to the current approved workplan.");
    if (firstText(workpaper, ["scope_version_id"]) !== currentScopeId || Number(workpaper?.scope_version_number || 0) !== currentScopeVersion) issues.push("The reviewed workpaper is not bound to the current approved scope version.");
    if (firstText(request, ["methodology_name"]) !== firstText(workpaper, ["methodology_name"]) || firstText(request, ["methodology_version"]) !== firstText(workpaper, ["methodology_version"])) issues.push("The methodology identity differs from the approved request snapshot.");
    if (!approvedProcedure) issues.push("The exact methodology procedure is not present in the current approved workplan or does not support this artifact type.");
    if (!requestInputIds.length || requestInputIds.join("|") !== workpaperInputIds.join("|")) issues.push("The workpaper evidence inputs do not exactly match the approved request input set.");
    if (workpaperInputs.some((item) => !firstText(item, ["reference_id"]) || !/^\d+$/.test(firstText(item, ["reference_version"])) || !validSha256(item.reference_hash))) issues.push("One or more evidence inputs lack an exact version or SHA-256 digest.");
    if (!generationSourceReferences.length || generationSourceReferences.length !== reportableWorkpaperInputReferences(workpaper).length + 1) issues.push("The immutable report source manifest is incomplete or contains unsupported source types. Approved question and hypothesis context is committed through the exact workpaper payload hash; material evidence links are referenced individually.");
    return { valid: issues.length === 0, issues };
  }, [selectedDerivedRequest, selectedWorkpaper, selectedWorkpaperMatchesCurrentPlan, currentWorkplanId, currentWorkplanVersion, currentScopeId, currentScopeVersion, approvedProcedure, generationSourceReferences, approvedRequestWorkpaperLoading]);
  const reportSourceReady = sourceManifestComplete && (!selectedDerivedRequest || approvedDerivedValidation.valid);
  const caseClassification = textValue(caseRecord.case_classification).toUpperCase() || "CONFIDENTIAL";
  const eligibleClassifications = ["INTERNAL", "CONFIDENTIAL", "RESTRICTED"].filter((candidate) => classifyRank(candidate) >= classifyRank(caseClassification));
  const assignmentRecipientOptions = useMemo(() => assignments.filter((row) =>
    firstText(row, ["principal_type"]).toUpperCase() === "INTERNAL_USER" && activeAtNow(row),
  ).map((row) => {
    const principalId = firstText(row, ["principal_id"]);
    if (!principalId) return null;
    const role = firstText(row, ["role"]);
    const clearance = firstText(row, ["clearance_level"]);
    const assignmentId = firstText(row, ["assignment_id"]);
    const assignmentSuffix = assignmentId ? `Assignment ${assignmentId.slice(-8)}` : "Case assignment";
    return { value: principalId, label: ["Internal user", role ? formatLabel(role) : "", clearance ? `Clearance ${formatLabel(clearance)}` : "", assignmentSuffix].filter(Boolean).join(" · ") };
  }).filter((item): item is { value: string; label: string } => item !== null), [assignments]);
  const readinessEnvelope = asRow(registers["closure-readiness"]);
  const readiness = asRow(readinessEnvelope?.closure_readiness) || readinessEnvelope;
  const closureReady = readiness?.ready === true;
  const selectedTriggerInput = caseEvidenceLinks.find((item) => firstText(item, ["evidence_link_id"]) === reopeningTriggerEvidenceId) || null;
  const selectedTriggerAction = caseActions.find((item) => firstText(item, ["action_id"]) === reopeningTriggerActionId) || null;
  const reopeningActionOptions = idOptions(caseActions, ["action_id"], ["title", "current_status", "recommendation_id"], ["current_status"]);
  const reopeningEvidenceOptions = idOptions(caseEvidenceLinks, ["evidence_link_id"], ["evidence_type", "canonical_evidence_id"], ["registry_lifecycle"]);

  const getRequestKey = useCallback((scope: string, payload: Row) => {
    const fingerprint = `${scope}|${JSON.stringify(payload)}`;
    const cached = requestKeysRef.current.get(fingerprint);
    if (cached) return cached;
    const key = idempotencyKey(scope);
    requestKeysRef.current.set(fingerprint, key);
    return key;
  }, []);

  const runAction = useCallback(async (key: string, operation: () => Promise<unknown>, success: string) => {
    setBusy(key); setMessage(null); setOperationResult(undefined);
    try {
      const result = await operation();
      setOperationResult(result);
      setMessage({ tone: "success", text: success });
      await Promise.all([
        ...(Object.keys(loaders) as RegisterKey[]).map((registerKey) => refreshRegister(registerKey)),
        refreshReferences(),
      ]);
      onCaseRefresh?.();
      return result;
    } catch (error) {
      setMessage({ tone: "error", text: error instanceof Error ? error.message : "The governed operation could not be completed." });
      return null;
    } finally { setBusy(null); }
  }, [loaders, refreshRegister, refreshReferences, onCaseRefresh]);

  const submitGeneration = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!currentScopeId || !currentScopeVersion || !currentWorkplanId || !currentWorkplanVersion) {
      setMessage({ tone: "error", text: "Report generation is unavailable because the current approved scope and workplan could not be resolved." }); return;
    }
    if (!selectedWorkpaper || !reportSourceReady) {
      const issue = selectedDerivedRequest ? approvedDerivedValidation.issues.join(" ") : "Select an independently reviewed workpaper bound to the current approved scope and workplan, with complete exact source hashes.";
      setMessage({ tone: "error", text: issue || "The selected report source manifest is incomplete." }); return;
    }
    const methodologyName = firstText(selectedWorkpaper, ["methodology_name"]);
    const methodologyVersion = firstText(selectedWorkpaper, ["methodology_version"]);
    const resolvedCriteria = methodologyNarrative.criteria;
    const assumptions = methodologyNarrative.assumptions;
    const exclusions = methodologyNarrative.exclusions;
    const limitations = methodologyNarrative.limitations;
    if (!methodologyNarrative.valid) {
      setMessage({ tone: "error", text: methodologyNarrative.issues.join(" ") || "The approved methodology could not be resolved." }); return;
    }
    if (reportTitle.trim().length < 5 || reportTitle.trim().length > 300
      || reportPurpose.trim().length < 12 || reportPurpose.trim().length > 2000
      || generationReason.trim().length < 16 || generationReason.trim().length > 2000) {
      setMessage({ tone: "error", text: "Report title must contain at least 5 characters, purpose at least 12, and generation reason at least 16." }); return;
    }
    if (!methodologyName || !methodologyVersion) {
      setMessage({ tone: "error", text: "Methodology name and version must resolve from the exact selected workpaper and current approved procedure." }); return;
    }
    if (invalidReportContentSections.length > 0) {
      const sectionNames = invalidReportContentSections.map((section) => section.label).join(", ");
      setMessage({ tone: "error", text: `Complete the report-section length requirements before generation. Review: ${sectionNames}. Each section must contain ${REPORT_SECTION_MIN_CHARACTERS}–${REPORT_SECTION_MAX_CHARACTERS.toLocaleString()} characters.` }); return;
    }
    const sections = [
      { section_id: "executive_summary", title: "Executive Summary", blocks: [{ kind: "markdown", block_id: "executive_summary_text", content: executiveSummary.trim() }] },
      { section_id: "scope_and_methodology", title: "Approved Scope", blocks: [
        { kind: "markdown", block_id: "scope_assessment_text", content: scopeAssessment.trim() },
      ] },
      { section_id: "findings_and_analysis", title: "Findings and Analysis", blocks: [{ kind: "markdown", block_id: "findings_analysis_text", content: findingsNarrative.trim() }] },
      { section_id: "conclusion_and_limitations", title: "Conclusion and Limitations", blocks: [
        { kind: "markdown", block_id: "conclusion_text", content: conclusionNarrative.trim() },
      ] },
    ];
    const sectionsComplete = sections.every((section) => section.blocks.every((block) => {
      const row = block as Row;
      return (typeof row.content === "string" && measureReportSectionContent(row.content).isValid)
        || (typeof row.text === "string" && measureReportSectionContent(row.text).isValid)
        || row.kind === "bullet_list";
    }));
    if (!sectionsComplete) {
      setMessage({ tone: "error", text: "Complete the executive summary, scope assessment, findings and conclusion with substantive text before generating the report." }); return;
    }
    const contract: Row = {
      report_type: reportType, title: reportTitle.trim(), purpose: reportPurpose.trim(), audience,
      disclosure_layer: reportDisclosureLayer, classification,
      scope_version_id: currentScopeId, scope_version_number: currentScopeVersion,
      methodology: {
        methodology_ref: firstText(selectedWorkpaper, ["workpaper_id"]),
        methodology_name: methodologyName, methodology_version: methodologyVersion,
        description: methodologyNarrative.description, criteria: resolvedCriteria,
        assumptions, exclusions, limitations,
      },
      source_references: generationSourceReferences,
      layout_id: layout, layout_version: "1.0.0",
    };
    const verificationBaseUrl = window.location.origin;
    const keyBasis: Row = { mode: generationMode, generation_reason: generationReason.trim(), contract, sections,
      verification_base_url: verificationBaseUrl,
      ...(generationMode === "NEW_VERSION" ? { report_id: selectedReportId } : {}) };
    const key = getRequestKey("report-generation", keyBasis);
    contract.idempotency_key = `${key}:contract`;
    const body: Row = {
      mode: generationMode,
      ...(generationMode === "NEW_VERSION" ? { report_id: selectedReportId } : {}),
      generation_reason: generationReason.trim(), idempotency_key: key, contract, sections,
      verification_base_url: verificationBaseUrl,
    };
    const generated = await runAction("generate-report", () => api.generateReport(context, body), "The report, immutable document and internal PDF generation workflow completed.");
    const generation = asRow(asRow(generated)?.generation) || asRow(generated);
    const generatedReportId = firstText(generation, ["report_id"]);
    const generatedVersion = firstText(generation, ["version_number", "report_version"]);
    if (generatedReportId) {
      setSelectedReportId(generatedReportId);
      if (generatedVersion) setSelectedVersion(generatedVersion);
      await refreshRegister("reports");
    }
  };

  const submitReportReview = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedReportId || !selectedVersion) return;
    await runAction("review-report", () => api.reviewReportVersion(context, selectedReportId, Number(selectedVersion), {
      decision: reviewDecision, rationale: reviewRationale.trim(), idempotency_key: getRequestKey("report-review", { report_id: selectedReportId, version: selectedVersion, decision: reviewDecision, rationale: reviewRationale.trim() }),
    }), "The independent report review decision was recorded.");
  };

  const submitReportApproval = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedReportId || !selectedVersion) return;
    await runAction("approve-report", () => api.approveReportVersion(context, selectedReportId, Number(selectedVersion), {
      decision: approvalDecision, rationale: approvalRationale.trim(), idempotency_key: getRequestKey("report-approval", { report_id: selectedReportId, version: selectedVersion, decision: approvalDecision, rationale: approvalRationale.trim() }),
    }), "The report approval decision was recorded. This does not authorize external distribution or public publication.");
  };

  const submitReport = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedReportId || !selectedVersion) return;
    await runAction("submit-report", () => api.submitReportVersion(context, selectedReportId, Number(selectedVersion)), "The exact report version was submitted for independent review.");
  };

  const submitDisclosure = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedReportId || !selectedVersion) return;
    if (projectionDisclosureLayer === "DETAILED_WORKPAPERS" && disclosureRecipientClass !== "INTERNAL_REVIEWER") {
      setMessage({ tone: "error", text: "Detailed workpaper disclosure is restricted to internal reviewers." }); return;
    }
    const payload: Row = { disclosure_layer: projectionDisclosureLayer, recipient_class: disclosureRecipientClass, rationale: disclosureRationale.trim() };
    await runAction("create-disclosure", () => api.createReportDisclosure(context, selectedReportId, Number(selectedVersion), {
      ...payload, idempotency_key: getRequestKey("report-disclosure", payload),
    }), "The immutable disclosure projection was created. It is not a publication or delivery authorization.");
  };

  const verifyDisclosure = async () => {
    if (!selectedReportId || !selectedVersion || !selectedDisclosureId) return;
    const result = await runAction("verify-disclosure", () => api.verifyReportDisclosure(context, selectedReportId, Number(selectedVersion), selectedDisclosureId, {}), "The disclosure projection integrity check completed.");
    const verification = asRow(asRow(result)?.verification) || asRow(result);
    if (verification?.integrity_verified === true) setVerifiedDisclosureId(selectedDisclosureId);
    else setVerifiedDisclosureId("");
  };

  const submitDistribution = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedReportId || !selectedVersion || !selectedDisclosureId || !recipientAssignmentId) return;
    if (verifiedDisclosureId !== selectedDisclosureId) { setMessage({ tone: "error", text: "Verify the exact selected disclosure projection before requesting distribution." }); return; }
    if (!distributionExpiry) { setMessage({ tone: "error", text: "Set a distribution expiry date and time." }); return; }
    const recipientType = "INTERNAL_USER";
    await runAction("request-distribution", () => api.requestReportDistribution(context, selectedReportId, Number(selectedVersion), selectedDisclosureId, {
      recipient_type: recipientType, recipient_ref: recipientAssignmentId,
      purpose_code: distributionPurpose, purpose_statement: distributionPurposeStatement.trim(),
      delivery_channel: "INTERNAL_PORTAL", expires_at: new Date(distributionExpiry).toISOString(),
      rationale: distributionRationale.trim(), idempotency_key: getRequestKey("report-distribution", { report_id: selectedReportId, version: selectedVersion, disclosure_id: selectedDisclosureId, recipient: recipientAssignmentId, purpose: distributionPurpose, statement: distributionPurposeStatement.trim(), expiry: distributionExpiry, rationale: distributionRationale.trim() }),
    }), "The internal report distribution request was submitted for independent authorization.");
  };

  const submitDistributionDecision = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedDistributionId) return;
    await runAction("distribution-decision", () => api.decideReportDistribution(context, selectedDistributionId, {
      decision: distributionDecision, rationale: distributionDecisionRationale.trim(),
      recipient_identity_confirmed: recipientConfirmed, purpose_scope_confirmed: purposeConfirmed,
      projection_integrity_confirmed: projectionConfirmed, idempotency_key: getRequestKey("distribution-decision", { distribution_id: selectedDistributionId, decision: distributionDecision, rationale: distributionDecisionRationale.trim(), recipientConfirmed, purposeConfirmed, projectionConfirmed }),
    }), "The independent distribution decision was recorded.");
  };

  const submitHandoff = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedDistributionId) return;
    await runAction("distribution-handoff", () => api.recordReportDistributionHandoff(context, selectedDistributionId, {
      result: handoffResult, receipt_ref: handoffReceipt.trim(), rationale: handoffRationale.trim(),
      idempotency_key: getRequestKey("distribution-handoff", { distribution_id: selectedDistributionId, result: handoffResult, receipt: handoffReceipt.trim(), rationale: handoffRationale.trim() }),
    }), "The authorized distribution handoff record was appended.");
  };

  const submitRevoke = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedDistributionId) return;
    await runAction("distribution-revoke", () => api.revokeReportDistribution(context, selectedDistributionId, {
      rationale: revokeRationale.trim(), idempotency_key: getRequestKey("distribution-revoke", { distribution_id: selectedDistributionId, rationale: revokeRationale.trim() }),
    }), "The distribution revocation was recorded.");
  };

  const submitClosureRequest = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (closureDisposition === "CLOSED_WITH_OUTSTANDING_ACTIONS" && outstandingActionTreatment !== "OWNED_WITH_DUE_DATES") {
      setMessage({ tone: "error", text: "Outstanding actions must be owned with due dates for this disposition." }); return;
    }
    await runAction("closure-request", () => api.requestCaseClosure(context, {
      disposition: closureDisposition, rationale: closureRationale.trim(),
      outstanding_action_treatment: outstandingActionTreatment,
      idempotency_key: getRequestKey("closure-request", { disposition: closureDisposition, rationale: closureRationale.trim(), outstanding_action_treatment: outstandingActionTreatment }),
    }), "The case closure request was submitted. An independent decision is still required.");
  };

  const submitClosureDecision = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedClosureLifecycleId) return;
    await runAction("closure-decision", () => api.decideCaseClosure(context, selectedClosureLifecycleId, {
      decision: closureDecision, rationale: closureDecisionRationale.trim(),
      idempotency_key: getRequestKey("closure-decision", { lifecycle_id: selectedClosureLifecycleId, decision: closureDecision, rationale: closureDecisionRationale.trim() }),
    }), "The independent case closure decision was recorded.");
  };

  const submitReopeningRequest = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const actionReason = reopeningReason === "FAILED_ACTION";
    const source = actionReason ? selectedTriggerAction : selectedTriggerInput;
    const refId = actionReason ? firstText(source, ["action_id"]) : firstText(source, ["evidence_link_id"]);
    const refVersion = actionReason ? firstText(source, ["current_version"]) : firstText(source, ["evidence_version"]);
    const refHash = validSha256(actionReason ? source?.plan_hash : source?.evidence_hash);
    if (!source || !refId || !refVersion || !refHash || reopeningTriggerRelevance.trim().length < 16) {
      setMessage({ tone: "error", text: actionReason
        ? "Select an exact action version with its canonical plan hash and substantive relevance statement."
        : "Select an exact case evidence link with its immutable version, source hash and substantive relevance statement." }); return;
    }
    const triggerReference = { source_domain: "IIS", object_type: actionReason ? "ACTION" : "EVIDENCE_LINK", canonical_ref: refId,
      version_ref: refVersion, content_sha256: refHash, relevance_statement: reopeningTriggerRelevance.trim() };
    const keyBasis: Row = { reason: reopeningReason, trigger: triggerReference, rationale: reopeningRationale.trim() };
    await runAction("reopening-request", () => api.requestCaseReopening(context, {
      reason_code: reopeningReason, rationale: reopeningRationale.trim(), trigger_references: [triggerReference],
      idempotency_key: getRequestKey("reopening-request", keyBasis),
    }), "The controlled reopening request was submitted. An independent decision is still required.");
  };

  const submitReopeningDecision = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedReopeningLifecycleId) return;
    await runAction("reopening-decision", () => api.decideCaseReopening(context, selectedReopeningLifecycleId, {
      decision: reopeningDecision, rationale: reopeningDecisionRationale.trim(),
      idempotency_key: getRequestKey("reopening-decision", { lifecycle_id: selectedReopeningLifecycleId, decision: reopeningDecision, rationale: reopeningDecisionRationale.trim() }),
    }), "The independent reopening decision was recorded.");
  };

  const submitCompare = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedReportId || !compareFromVersion || !compareToVersion) return;
    await runAction("compare-versions", () => api.compareReportVersions(context, selectedReportId, Number(compareFromVersion), Number(compareToVersion)), "The selected immutable report versions were compared.");
  };

  const loadGenerationRuns = async () => {
    if (!selectedReportId || generationRunsLoading) return;
    const reportId = selectedReportId;
    const requestId = ++generationRunsRequestRef.current;
    setGenerationRuns(undefined);
    setGenerationRunsError(null);
    setGenerationRunsLoading(true);
    try {
      // This is a read-only lookup. Do not invoke runAction: it refreshes every
      // register/reference set and makes an empty response look like stale data.
      const result = await api.listReportGenerationRuns(context, reportId);
      if (generationRunsRequestRef.current === requestId) setGenerationRuns(result);
    } catch (error) {
      if (generationRunsRequestRef.current === requestId) {
        setGenerationRunsError(error instanceof Error ? error.message : "Generation history could not be retrieved.");
      }
    } finally {
      if (generationRunsRequestRef.current === requestId) setGenerationRunsLoading(false);
    }
  };

  const recoverGeneration = async () => {
    if (!selectedReportId || !selectedVersion || !selectedVersionIsCurrent
      || selectedVersionStatus !== "DRAFT" || generationRecoveryReason.trim().length < 16) return;
    const reportId = selectedReportId;
    const version = Number(selectedVersion);
    const result = await runAction(
      "recover-report-generation",
      () => api.recoverReportGeneration(context, reportId, version, {
        recovery_reason: generationRecoveryReason.trim(),
        verification_base_url: window.location.origin,
      }),
      "The existing immutable report document was verified and its PDF/generation lineage recovery completed.",
    );
    if (result === null) return;
    await loadGenerationRuns();
    setArtifactLoading(true);
    setArtifactError(null);
    try {
      const refreshed = await api.listReportArtifacts(context, reportId, version);
      setArtifacts(rowsFrom(refreshed, ["artifacts"]));
    } catch (error) {
      setArtifactError(error instanceof Error ? error.message : "Recovered report artifacts could not be reloaded.");
    } finally {
      setArtifactLoading(false);
    }
  };

  const loadLifecycleDetail = async () => {
    if (!selectedLifecycleDetailId) return;
    const result = await runAction("lifecycle-detail", () => api.getCaseLifecycleDetail(context, selectedLifecycleDetailId), "The selected lifecycle record was retrieved.");
    if (result !== null) setLifecycleDetail(result);
  };

  const downloadArtifact = async () => {
    if (!selectedReportId || !selectedVersion || !selectedArtifactId) return;
    setBusy("download-artifact"); setMessage(null);
    try {
      const blob = await api.downloadReportArtifact(context, selectedReportId, Number(selectedVersion), selectedArtifactId);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url; anchor.download = `IIS-Report-${selectedReportId}-Version-${selectedVersion}.pdf`;
      document.body.appendChild(anchor); anchor.click(); anchor.remove(); URL.revokeObjectURL(url);
      setMessage({ tone: "success", text: "The protected internal report artifact was retrieved." });
    } catch (error) {
      setMessage({ tone: "error", text: error instanceof Error ? error.message : "The report artifact could not be retrieved." });
    } finally { setBusy(null); }
  };

  const readinessBlockers = rowsFrom(readiness?.blockers);
  const selectedReportRow = reports.find((row) => firstText(row, ["report_id"]) === selectedReportId) || null;
  const selectedVersionRow = versions.find((row) => String(versionNumber(row)) === selectedVersion) || null;
  const selectedVersionStatus = firstText(selectedVersionRow, ["workflow_status", "status"]).toUpperCase();
  const generationRunRows = rowsFrom(generationRuns, ["generation_runs"]);
  const selectedVersionHasGenerationRun = generationRunRows.some(
    (row) => Number(row.version_number || 0) === Number(selectedVersion),
  );
  const selectedVersionIsCurrent = Number(selectedVersion) > 0
    && Number(selectedVersion) === Number(selectedReportRow?.current_version || 0);
  const canSubmitReport = selectedVersionStatus === "DRAFT";
  const canReviewReport = selectedVersionStatus === "SUBMITTED";
  const canApproveReport = selectedVersionStatus === "REVIEW_RECOMMENDED";
  const canCreateDisclosure = selectedVersionStatus === "APPROVED";

  return <div className="w-full space-y-6">
    <section className="w-full rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400">Institutional Investigation Centre</div>
          <h1 className="mt-2 text-xl font-semibold tracking-tight text-slate-950">Reporting, Disclosure &amp; Closure</h1>
          <p className="mt-2 max-w-5xl text-sm leading-6 text-slate-600">Generate immutable reports, preserve exact source lineage, obtain independent internal review and approval, govern controlled disclosure and distribution, and manage case closure or reopening.</p>
        </div>
        <IISActionButton type="button" pending={refreshingAll} pendingLabel="Refreshing registers…" onClick={() => void refreshAll()}
          className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700">Refresh all registers</IISActionButton>
      </div>
      <div className="mt-4 flex flex-wrap gap-2 text-[10px] text-slate-500">
        <span className="rounded-full bg-slate-100 px-3 py-1.5 font-semibold">Workspace #{context.workspaceId}</span>
        <span className="rounded-full bg-slate-100 px-3 py-1.5 font-mono">{context.investigationId}</span>
        <span className="rounded-full bg-emerald-50 px-3 py-1.5 font-semibold text-emerald-800">Case access purpose supplied</span>
        <span className="rounded-full bg-slate-100 px-3 py-1.5">Classification: {formatLabel(caseClassification)}</span>
      </div>
    </section>

    {artifactVerification.status !== "idle" && <section
      role={artifactVerification.status === "failed" ? "alert" : "status"}
      aria-live="polite"
      className={`w-full rounded-xl border p-4 ${artifactVerification.status === "verified" ? "border-emerald-300 bg-emerald-50 text-emerald-950" : artifactVerification.status === "failed" ? "border-rose-300 bg-rose-50 text-rose-950" : "border-sky-300 bg-sky-50 text-sky-950"}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold">{artifactVerification.status === "verified" ? "Report artifact integrity verified" : artifactVerification.status === "failed" ? "Report artifact verification could not be completed" : "Verifying report artifact integrity…"}</h2>
          <p className="mt-1 text-xs leading-5">
            {artifactVerification.status === "verified"
              ? "The server recomputed the SHA-256 digest from the protected PDF bytes and matched it to the registered artifact digest. This confirms stored-file integrity; it does not certify the truth of the report findings or constitute an approval decision."
              : artifactVerification.status === "failed"
                ? artifactVerification.error || "The server could not verify this artifact."
                : "The protected artifact is being checked under the current authenticated case-access permissions."}
          </p>
        </div>
        {artifactVerification.status === "verified" && <span className="rounded-full bg-emerald-100 px-3 py-1 text-[10px] font-bold uppercase tracking-wide text-emerald-800">Integrity confirmed</span>}
      </div>
      {artifactVerification.data && <dl className="mt-3 grid gap-2 text-[11px] sm:grid-cols-2">
        <div><dt className="font-semibold opacity-70">Report / version</dt><dd className="break-all font-mono">{firstText(artifactVerification.data, ["report_id"])} · {firstText(artifactVerification.data, ["version_number"])}</dd></div>
        <div><dt className="font-semibold opacity-70">Artifact status / classification</dt><dd>{formatLabel(firstText(artifactVerification.data, ["artifact_status"]))} · {formatLabel(firstText(artifactVerification.data, ["classification"]))}</dd></div>
        <div className="sm:col-span-2"><dt className="font-semibold opacity-70">Stored PDF SHA-256</dt><dd className="break-all font-mono">{firstText(artifactVerification.data, ["content_sha256"]) || "—"}</dd></div>
        <div><dt className="font-semibold opacity-70">Source snapshot SHA-256</dt><dd className="break-all font-mono">{firstText(artifactVerification.data, ["source_snapshot_sha256"]) || "—"}</dd></div>
        <div><dt className="font-semibold opacity-70">Version position / workflow</dt><dd>{formatLabel(firstText(artifactVerification.data, ["version_position"]))} · {formatLabel(firstText(artifactVerification.data, ["workflow_status"]))}</dd></div>
      </dl>}
    </section>}

    {message && <div role={message.tone === "error" ? "alert" : "status"}
      className={`w-full rounded-xl border p-4 text-sm leading-6 ${message.tone === "success" ? "border-emerald-200 bg-emerald-50 text-emerald-900" : message.tone === "error" ? "border-rose-200 bg-rose-50 text-rose-900" : "border-sky-200 bg-sky-50 text-sky-900"}`}>
      <div className="flex items-start justify-between gap-3"><span>{message.text}</span><button type="button" onClick={() => setMessage(null)} className="text-xs font-semibold underline">Dismiss</button></div>
    </div>}

    <section className="w-full space-y-3">
      <div><h2 className="text-base font-semibold text-slate-950">Case intelligence and registers</h2><p className="mt-1 text-xs leading-5 text-slate-500">Each register spans the available page width. Expand a register to inspect its records and refresh it independently.</p></div>
      <div className="space-y-3">
        <RegisterPanel title="Investigation reports" description="Report catalogue, immutable versions, internal review and approval state, source snapshots and generation history." value={registers.reports} error={registerErrors.reports} loading={registerLoading.reports} onRefresh={() => void refreshRegister("reports")} defaultOpen count={reports.length} renderValue={() => <RegisterRecordList rows={reports} recordLabel="Report" />} />
        <RegisterPanel title="Report distributions" description="Authorized distribution requests, independent decisions, recipient grants, handoff events and revocation history." value={registers.distributions} error={registerErrors.distributions} loading={registerLoading.distributions} onRefresh={() => void refreshRegister("distributions")} count={distributions.length} renderValue={() => <RegisterRecordList rows={distributions} recordLabel="Distribution request" />} />
        <RegisterPanel title="Case closure readiness" description="Readiness projection, passed checks and blocking criteria. Readiness does not itself close the investigation." value={registers["closure-readiness"]} error={registerErrors["closure-readiness"]} loading={registerLoading["closure-readiness"]} onRefresh={() => void refreshRegister("closure-readiness")} defaultOpen renderValue={(value) => <ClosureReadinessView value={value} />} />
        <RegisterPanel title="Closure and reopening history" description="Latest lifecycle state, independent decisions, requesting actors and retained event references." value={registers["closure-history"]} error={registerErrors["closure-history"]} loading={registerLoading["closure-history"]} onRefresh={() => void refreshRegister("closure-history")} count={lifecycleRows.length} renderValue={() => <RegisterRecordList rows={lifecycleRows} recordLabel="Lifecycle event" />} />
        <RegisterPanel title="Final case snapshots" description="Immutable closure snapshots, report identity, source hashes and preserved case-state lineage." value={registers["final-snapshots"]} error={registerErrors["final-snapshots"]} loading={registerLoading["final-snapshots"]} onRefresh={() => void refreshRegister("final-snapshots")} count={snapshots.length} renderValue={() => <RegisterRecordList rows={snapshots} recordLabel="Final case snapshot" />} />
      </div>
    </section>

    <section className="w-full rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="mb-4"><h2 className="text-base font-semibold text-slate-950">Selected report context</h2><p className="mt-1 text-xs leading-5 text-slate-500">Choose a report once. Its exact versions, disclosures and protected artifacts populate the dependent selectors throughout this page.</p></div>
      <div className="grid gap-4 md:grid-cols-2">
        <SelectField label="Investigation report" value={selectedReportId} onChange={setSelectedReportId} options={reportOptions} placeholder="Select a report…" />
        <SelectField label="Report version" value={selectedVersion} onChange={(value) => { setSelectedVersion(value); setVerifiedDisclosureId(""); setSelectedDisclosureId(""); setSelectedArtifactId(""); }} options={versionOptions} placeholder={reportDetailLoading ? "Loading versions…" : "Select a version…"} disabled={!selectedReportId || reportDetailLoading} />
      </div>
      {selectedReportRow && <div className="mt-4 rounded-xl bg-slate-50 p-4 text-xs leading-6 text-slate-700"><div className="font-semibold text-slate-900">{labelForReport(selectedReportRow)}</div><div className="mt-1">{selectedReportId} · Current version {firstText(selectedReportRow, ["current_version"]) || "—"}</div>{selectedVersionRow && <div>Selected version status: {formatLabel(selectedVersionStatus)}</div>}</div>}
      {referenceErrors.length > 0 && <div className="mt-3 text-[11px] leading-5 text-amber-800">Some reference lists could not be loaded: {referenceErrors.join(" · ")}. The server remains authoritative and unavailable source selectors are disabled.</div>}
    </section>

    <section className="w-full space-y-3">
      <div><h2 className="text-base font-semibold text-slate-950">Governed workflows</h2><p className="mt-1 text-xs leading-5 text-slate-500">The underlying operations remain governed by the existing IIS services. TTL converts ordinary form inputs into the strict API contracts and resolves record identifiers from case-scoped selectors.</p></div>

      <WorkflowCard title="1. Report production and internal approval" description="Compose a report from a submitted or reviewed workpaper, generate its immutable document and PDF, then submit it for independent review and approval." defaultOpen>
        <FormCard title="Generate report and internal PDF" description="Select an independently reviewed analytical workpaper. TTL resolves its current approved scope, approved workplan, methodology identity, complete supported input references and source hashes; the report service revalidates the canonical records." onSubmit={submitGeneration}>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs leading-5 text-slate-600">
            This operation creates a new report or a governed successor version. It is not a retry mechanism for an existing immutable document. For an interrupted generation with a persisted document and missing completion record, use the separate recovery action in the generation-history panel below.
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            <SelectField label="Generation action" value={generationMode} onChange={setGenerationMode} options={[{ value: "CREATE", label: "Create a new report" }, { value: "NEW_VERSION", label: "Create a successor version" }]} />
            {generationMode === "NEW_VERSION" && <SelectField label="Report to supersede" value={selectedReportId} onChange={setSelectedReportId} options={reportOptions} required />}
            <SelectField label="Report type" value={reportType} onChange={setReportType} options={REPORT_TYPES.map(([value, label]) => ({ value, label }))} required />
            <TextField label="Report title" value={reportTitle} onChange={setReportTitle} required disabled={Boolean(selectedDerivedRequest)} hint={selectedDerivedRequest ? "Title is locked to the approved Derived Artifact request." : "Use an assurance title only when the relevant procedures have been performed and the results are supported by reviewed evidence. Otherwise use an assessment or evidence-readiness title."} />
            <SelectField label="Intended internal audience" value={audience} onChange={setAudience} options={AUDIENCES.map(([value, label]) => ({ value, label }))} required />
            <SelectField label="Report contract disclosure ceiling" value={reportDisclosureLayer} onChange={setReportDisclosureLayer} options={DISCLOSURE_LAYERS.map(([value, label]) => ({ value, label }))} required />
            <SelectField label="Report classification" value={classification} onChange={setClassification} options={eligibleClassifications.map((value) => ({ value, label: formatLabel(value) }))} required hint={`Must be at least as restrictive as the investigation classification (${formatLabel(caseClassification)}).`} />
            <SelectField label="Document layout" value={layout} onChange={setLayout} options={LAYOUTS.map(([value, label]) => ({ value, label }))} required />
          </div>
          <TextAreaField label="Report purpose" value={reportPurpose} onChange={setReportPurpose} rows={2} required />
          <TextAreaField label="Generation reason" value={generationReason} onChange={setGenerationReason} rows={2} required hint="This reason is retained in the governed generation ledger." />

          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="mb-3"><h4 className="text-xs font-semibold text-slate-900">Approved workpaper and source provenance</h4><p className="mt-1 text-[11px] leading-5 text-slate-500">Choose an independently reviewed workpaper from this investigation. TTL retrieves its full record and verifies current scope/workplan binding before using every supported source input and its SHA-256 digest.</p></div>
            <SelectField label="Approved Derived Artifact request (recommended)" value={derivedRequestId} onChange={(value) => { setDerivedRequestId(value); setWorkpaperId(""); setSelectedWorkpaper(null); if (!value) setReportTitle(""); }} options={idOptions(readyDerivedRequests, ["derived_request_id"], ["title", "artifact_type"], ["request_status"])} placeholder="Select an approved request ready for Registry…" hint="Selecting a request pins its exact reviewed workpaper, approved workplan, methodology, title and declared evidence inputs." />
            {!derivedRequestId && <SelectField label="Independently reviewed analytical workpaper" value={workpaperId} onChange={setWorkpaperId} options={workpaperOptions} placeholder={workpaperLoading ? "Resolving workpaper…" : "Select a reviewed workpaper…"} disabled={Boolean(selectedDerivedRequest) || workpaperLoading || !workpaperOptions.length} hint="Choose a reviewed workpaper. TTL loads its full record and verifies the exact current scope, approved workplan, review and immutable input hashes before generation." />}
            {currentPlan && <div className="mt-3 rounded-lg bg-slate-50 p-3 text-[11px] leading-5 text-slate-600">Current approved workplan: <strong>{firstText(currentPlan, ["title", "workplan_id"])}</strong> · Version {currentWorkplanVersion} · Scope version {currentScopeVersion}</div>}
            {selectedDerivedRequest && (approvedRequestWorkpaperLoading
              ? <div className="mt-3 flex items-center gap-2 rounded-lg border border-blue-200 bg-blue-50 p-3 text-[11px] leading-5 text-blue-950" role="status" aria-live="polite" aria-busy="true">
                  <span className="h-3 w-3 shrink-0 animate-spin rounded-full border-2 border-blue-300 border-t-blue-800" aria-hidden="true" />
                  <span>Loading the exact request-pinned workpaper and verifying its source provenance...</span>
                </div>
              : <div className={`mt-3 rounded-lg border p-3 text-[11px] leading-5 ${approvedDerivedValidation.valid ? "border-emerald-200 bg-emerald-50 text-emerald-950" : "border-amber-200 bg-amber-50 text-amber-950"}`}>
                  <div className="font-semibold">Approved request provenance: {approvedDerivedValidation.valid ? "Verified against current case records" : "Validation incomplete"}</div>
                  {approvedDerivedValidation.issues.length > 0 && <ul className="mt-2 list-disc space-y-1 pl-5">{approvedDerivedValidation.issues.map((issue) => <li key={issue}>{issue}</li>)}</ul>}
                </div>)}
            {selectedWorkpaper && <div className="mt-3 space-y-2 rounded-lg bg-emerald-50 p-3 text-[11px] leading-5 text-emerald-950">
              <div><strong>Methodology:</strong> {firstText(selectedWorkpaper, ["methodology_name"]) || "Not supplied by the selected workpaper"}</div>
              <div><strong>Methodology version:</strong> {firstText(selectedWorkpaper, ["methodology_version"]) || "Not supplied"}</div>
              <div><strong>Workpaper review state:</strong> {formatLabel(firstText(selectedWorkpaper, ["status"]))}</div>
              <div><strong>Exact source inputs:</strong> {allSelectedWorkpaperInputs.length} workpaper references ({selectedWorkpaperInputs.length} material evidence links; {allSelectedWorkpaperInputs.filter((item) => WORKPAPER_CONTEXT_TYPES.has(firstText(item, ["reference_type", "source_type"]).toUpperCase())).length} approved scope-context references)</div>
              <div><strong>Source manifest:</strong> {sourceManifestComplete ? "Complete: workpaper hash, exact evidence links and scope context verified" : "Incomplete or stale — report generation blocked"}</div>
            </div>}
            {workpaperOptions.length === 0 && !selectedDerivedRequest && <p className="mt-2 text-[11px] leading-5 text-amber-800">No independently reviewed workpapers are currently available in the selector. Complete and independently review a workpaper in Investigative Analysis first.</p>}
            {selectedWorkpaper && !selectedWorkpaperMatchesCurrentPlan && <p className="mt-2 text-[11px] leading-5 text-rose-800">The selected workpaper is not bound to the current approved scope and workplan. Report generation is blocked until an eligible current workpaper is selected.</p>}
            {unsupportedSourceTypes.length > 0 && <p className="mt-2 text-[11px] leading-5 text-rose-800">This workpaper contains source types not accepted by the report-source contract: {unsupportedSourceTypes.map(formatLabel).join(", ")}. TTL will not silently omit them; choose or prepare a workpaper whose complete input manifest is supported.</p>}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div><h4 className="text-xs font-semibold text-slate-900">Methodology · resolved automatically</h4>
                <p className="mt-1 text-[11px] leading-5 text-slate-500">TTL derives this section from the exact current approved workplan procedure and the selected reviewed workpaper’s linked scope records. It is read-only.</p>
              </div>
              <span className={`rounded-full px-2.5 py-1 text-[10px] font-semibold ${approvedRequestWorkpaperLoading ? "bg-blue-100 text-blue-800" : methodologyNarrative.valid ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"}`}>{approvedRequestWorkpaperLoading ? "Resolving source..." : methodologyNarrative.valid ? "Source resolved" : "Source incomplete"}</span>
            </div>
            <div className="grid gap-3 md:grid-cols-2">
              <div className="rounded-lg bg-slate-50 p-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Approved procedure</div><div className="mt-1 text-sm font-semibold text-slate-900">{firstText(approvedProcedure, ["title"]) || firstText(selectedWorkpaper, ["methodology_name"]) || "Awaiting reviewed workpaper"}</div><div className="mt-1 text-[11px] text-slate-500">{firstText(selectedWorkpaper, ["methodology_version"]) || "No methodology version resolved"}</div></div>
              <div className="rounded-lg bg-slate-50 p-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Linked approved scope records</div><div className="mt-1 text-sm font-semibold text-slate-900">{methodologyNarrative.linkedQuestionCount} questions · {methodologyNarrative.linkedHypothesisCount} hypotheses</div><div className="mt-1 text-[11px] text-slate-500">Current scope version {currentScopeVersion || "—"}</div></div>
            </div>
            <div className="rounded-lg border border-slate-100 p-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Approved method</div><p className="mt-2 whitespace-pre-wrap text-xs leading-6 text-slate-700">{methodologyNarrative.description || "The current approved procedure method is not available."}</p></div>
            <div className="space-y-2">
              <details className="group min-w-0 rounded-lg border border-slate-200 bg-slate-50/60">
                <summary className="cursor-pointer rounded-lg p-3 marker:text-sky-700">
                  <span className="block">
                    <span className="inline-flex flex-wrap items-center gap-2">
                      <span className="text-xs font-semibold text-slate-800">Assessment criteria</span>
                      <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold text-slate-500">{methodologyNarrative.criteria.length}</span>
                    </span>
                    <span className="float-right ml-3 text-[10px] font-semibold text-sky-700">View details</span>
                  </span>
                  {methodologyNarrative.criteria.length > 0
                    ? <span className="mt-2 block space-y-1 text-[11px] leading-5 text-slate-600">{methodologyNarrative.criteria.slice(0, 2).map((criterion, index) => {
                      const statement = criterion.statement.replace(/\s+/g, " ").trim();
                      const preview = statement.length > 180 ? `${statement.slice(0, 177)}...` : statement;
                      return <span key={`criteria-preview-${index}`} className="block break-words">• {criterion.question_code ? `${criterion.question_code} · ` : ""}{criterion.criterion_code}: {preview}</span>;
                    })}</span>
                    : <span className="mt-2 block text-[11px] leading-5 text-slate-400">No approved assessment criteria recorded.</span>}
                  {methodologyNarrative.criteria.length > 2 && <span className="mt-1 block text-[10px] font-medium text-slate-500">+ {methodologyNarrative.criteria.length - 2} more assessment criteria</span>}
                </summary>
                {methodologyNarrative.criteria.length > 0 && <div className="space-y-2 border-t border-slate-200 p-3">{methodologyNarrative.criteria.map((criterion, index) => (
                  <details key={`criterion-detail-${criterion.question_id}-${criterion.criterion_code}-${index}`} className="group rounded-md border border-slate-200 bg-white">
                    <summary className="cursor-pointer p-3 text-[11px] font-medium leading-5 text-slate-700 marker:text-sky-700">
                      <span className="break-words">{criterion.question_code ? `${criterion.question_code} · ` : ""}{criterion.criterion_code}: {criterion.statement.length > 180 ? `${criterion.statement.slice(0, 177)}...` : criterion.statement}</span>
                      <span className="float-right ml-2 text-[10px] font-semibold text-sky-700">View full criterion</span>
                    </summary>
                    <div className="space-y-3 border-t border-slate-100 p-3 text-[11px] leading-5 text-slate-700">
                      <div><div className="font-semibold text-slate-500">Criterion statement</div><p className="mt-1 whitespace-pre-wrap break-words">{criterion.statement}</p></div>
                      <div><div className="font-semibold text-slate-500">Evaluation method</div><p className="mt-1 whitespace-pre-wrap break-words">{criterion.evaluation_method}</p></div>
                      <div><div className="font-semibold text-slate-500">Acceptance condition</div><p className="mt-1 whitespace-pre-wrap break-words">{criterion.acceptance_condition}</p></div>
                      <div><div className="font-semibold text-slate-500">Failure condition</div><p className="mt-1 whitespace-pre-wrap break-words">{criterion.failure_condition}</p></div>
                      <div><div className="font-semibold text-slate-500">Evidence requirements</div><ul className="mt-1 list-disc space-y-1 pl-4">{criterion.evidence_requirements.map((item, evidenceIndex) => <li key={`criterion-evidence-${evidenceIndex}`} className="break-words">{item}</li>)}</ul></div>
                    </div>
                  </details>
                ))}</div>}
              </details>
              {([["Assumptions", methodologyNarrative.assumptions], ["Exclusions", methodologyNarrative.exclusions], ["Limitations", methodologyNarrative.limitations]] as Array<[string, string[]]>).map(([title, items]) => {
                const previewItems = items.slice(0, 2);
                const compactPreview = (value: string) => value.length > 180 ? `${value.slice(0, 177)}...` : value;
                return (
                  <details key={title} className="group min-w-0 rounded-lg border border-slate-200 bg-slate-50/60">
                    <summary className="cursor-pointer rounded-lg p-3 marker:text-sky-700">
                      <span className="block">
                        <span className="inline-flex flex-wrap items-center gap-2">
                          <span className="text-xs font-semibold text-slate-800">{title}</span>
                          <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold text-slate-500">{items.length}</span>
                        </span>
                        <span className="float-right ml-3 text-[10px] font-semibold text-sky-700">View details</span>
                      </span>
                      {previewItems.length > 0 ? <span className="mt-2 block space-y-1 text-[11px] leading-5 text-slate-600">{previewItems.map((item, index) => <span key={`${title}-preview-${index}`} className="block break-words">{"\u2022"} {compactPreview(item)}</span>)}</span> : <span className="mt-2 block text-[11px] leading-5 text-slate-400">No approved {title.toLowerCase()} recorded.</span>}
                      {items.length > previewItems.length && <span className="mt-1 block text-[10px] font-medium text-slate-500">+ {items.length - previewItems.length} more {title.toLowerCase()}</span>}
                    </summary>
                    {items.length > 0 && <div className="space-y-2 border-t border-slate-200 p-3">
                      <ul className="list-disc space-y-2 pl-4 text-[11px] leading-5 text-slate-700">{items.map((item, index) => <li key={`${title}-${index}`} className="break-words">{item}</li>)}</ul>
                    </div>}
                  </details>
                );
              })}
            </div>
            {!methodologyNarrative.valid && <div role="alert" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-[11px] leading-5 text-amber-900"><div className="font-semibold">Report generation is blocked until the source methodology is complete.</div><ul className="mt-1 list-disc space-y-1 pl-4">{methodologyNarrative.issues.map((issue) => <li key={issue}>{issue}</li>)}</ul></div>}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-3">
            <h4 className="text-xs font-semibold text-slate-900">Report content</h4>
            {reportContentSections.map((section) => <TextAreaField key={section.sectionId}
              label={section.label} value={section.value} onChange={section.onChange} rows={section.rows}
              required hint={section.hint} showContentMetrics />)}
            {!reportContentWithinLimits && <div role="status" aria-live="polite" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-[11px] leading-5 text-amber-900">
              <div className="font-semibold">Report generation is blocked until each content section meets its length limits.</div>
              <p className="mt-1">Sections to review: {invalidReportContentSections.map((section) => section.label).join(" · ")}. Each section requires {REPORT_SECTION_MIN_CHARACTERS}–{REPORT_SECTION_MAX_CHARACTERS.toLocaleString()} characters.</p>
            </div>}
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="text-[11px] leading-5 text-slate-500">TTL creates the report contract, immutable document, internal PDF, generation run and event lineage in one idempotent operation.</span>
            <ActionButton disabled={!reportContentWithinLimits || !reportSourceReady || !methodologyNarrative.valid || workpaperLoading || !currentScopeId || !currentWorkplanId || (Boolean(selectedDerivedRequest) && !approvedDerivedValidation.valid) || busy !== null} pending={busy === "generate-report"}>Generate report and internal PDF</ActionButton>
          </div>
        </FormCard>

        <div className="grid gap-4 xl:grid-cols-2">
          <FormCard title="Submit report version for review" description="Submit the selected immutable DRAFT version. The server enforces the assigned case role, current version and generated-document/PDF prerequisites." onSubmit={submitReport}>
            <div className="rounded-lg bg-white p-3 text-xs text-slate-600">Report: <strong>{selectedReportId || "Select above"}</strong> · Version: <strong>{selectedVersion || "Select above"}</strong></div>
            <ActionButton disabled={!selectedReportId || !selectedVersion || !canSubmitReport || busy !== null} pending={busy === "submit-report"}>Submit selected version</ActionButton>
          </FormCard>
          <FormCard title="Record independent report review" description="The reviewer records a substantive decision for the selected report version. Creator separation and reviewer eligibility are enforced by IIS." onSubmit={submitReportReview}>
            <SelectField label="Review decision" value={reviewDecision} onChange={setReviewDecision} options={REVIEW_DECISIONS.map(([value, label]) => ({ value, label }))} required />
            <TextAreaField label="Review rationale" value={reviewRationale} onChange={setReviewRationale} rows={3} required />
            <ActionButton disabled={!selectedReportId || !selectedVersion || !canReviewReport || reviewRationale.trim().length < 16 || busy !== null} pending={busy === "review-report"}>Record independent review</ActionButton>
          </FormCard>
          <FormCard title="Record final internal report approval" description="Internal report approval remains distinct from disclosure, external distribution and Public Trust Layer publication." onSubmit={submitReportApproval}>
            <SelectField label="Approval decision" value={approvalDecision} onChange={setApprovalDecision} options={APPROVAL_DECISIONS.map(([value, label]) => ({ value, label }))} required />
            <TextAreaField label="Approval rationale" value={approvalRationale} onChange={setApprovalRationale} rows={3} required />
            <ActionButton disabled={!selectedReportId || !selectedVersion || !canApproveReport || approvalRationale.trim().length < 16 || busy !== null} pending={busy === "approve-report"}>Record report approval</ActionButton>
          </FormCard>
          <FormCard title="Inspect version history and generation runs" description="Version comparisons and generation-run history are contextual read actions, not separate manually identified operations.">
            <div className="flex flex-wrap gap-2">
              <ActionButton type="button" disabled={!selectedReportId || busy !== null || generationRunsLoading} pending={generationRunsLoading} onClick={() => void loadGenerationRuns()}>Load generation history</ActionButton>
            </div>
            {generationRunsLoading && <div role="status" aria-live="polite" className="mt-3 rounded-lg border border-sky-200 bg-sky-50 p-3 text-xs text-sky-900">Loading generation history for the selected report…</div>}
            {!generationRunsLoading && generationRunsError && <div role="alert" className="mt-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs leading-5 text-rose-800">Generation history could not be retrieved: {generationRunsError}</div>}
            {!generationRunsLoading && !generationRunsError && generationRuns !== undefined && <div className="mt-3 rounded-lg border border-slate-200 bg-white p-3">
              {generationRunRows.length > 0
                ? <ValueView value={generationRunRows} />
                : <div role="status" className="text-xs text-slate-500">No generation runs have been recorded for this report.</div>}
            </div>}
            {!generationRunsLoading && !generationRunsError && generationRuns !== undefined
              && !selectedVersionHasGenerationRun && selectedVersionIsCurrent
              && selectedVersionStatus === "DRAFT" && !reportDetailLoading
              && !artifactLoading && !artifactError && selectedReportId && selectedVersion && (
                <div className="mt-3 space-y-3 rounded-lg border border-amber-200 bg-amber-50 p-4">
                  <div>
                    <h3 className="text-sm font-semibold text-amber-950">Recover an interrupted report generation</h3>
                    <p className="mt-1 text-xs leading-5 text-amber-900">
                      No generation run is recorded for this current DRAFT version. This operation does not create a report,
                      successor version or document. The server verifies the existing immutable document and its original
                      contract/document key relationship, renders the missing PDF or reuses the exact verified artifact,
                      then records a separately identified recovery run and event. If the required immutable document is
                      absent or its hashes do not match, recovery is rejected without creating a replacement document.
                    </p>
                  </div>
                  <TextAreaField
                    label="Recovery reason"
                    value={generationRecoveryReason}
                    onChange={setGenerationRecoveryReason}
                    rows={3}
                    required
                  />
                  <ActionButton
                    type="button"
                    disabled={busy !== null || generationRecoveryReason.trim().length < 16}
                    pending={busy === "recover-report-generation"}
                    onClick={() => void recoverGeneration()}
                  >Recover existing report generation</ActionButton>
                </div>
              )}
            <form onSubmit={submitCompare} className="space-y-3 border-t border-slate-200 pt-3">
              <div className="text-xs font-semibold text-slate-900">Compare two immutable versions</div>
              <div className="grid gap-3 md:grid-cols-2">
                <SelectField label="From version" value={compareFromVersion} onChange={setCompareFromVersion} options={versionOptions} required />
                <SelectField label="To version" value={compareToVersion} onChange={setCompareToVersion} options={versionOptions} required />
              </div>
              <ActionButton disabled={!selectedReportId || !compareFromVersion || !compareToVersion || compareFromVersion === compareToVersion || busy !== null} pending={busy === "compare-versions"}>Compare versions</ActionButton>
            </form>
          </FormCard>
          <FormCard title="Retrieve a protected internal report artifact" description="Select the report and version above, then choose an artifact from that exact version. No report or artifact identifier needs to be typed.">
            {artifactLoading && <div role="status" aria-live="polite" className="mb-3 rounded-lg border border-sky-200 bg-sky-50 p-3 text-xs text-sky-900">Loading available artifacts for Version {selectedVersion}…</div>}
            {!artifactLoading && artifactError && <div role="alert" className="mb-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs leading-5 text-rose-800">Available report artifacts could not be loaded: {artifactError}</div>}
            {!artifactLoading && !artifactError && selectedReportId && selectedVersion && artifacts.length === 0 && <div role="status" className="mb-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">No protected PDF artifact has been generated for Version {selectedVersion} yet.</div>}
            <SelectField label="Artifact" value={selectedArtifactId} onChange={setSelectedArtifactId} options={artifactOptions}
              placeholder={artifactLoading ? "Loading version artifacts…" : artifacts.length > 0 ? "Select a version artifact…" : "No PDF artifact available"}
              disabled={!selectedReportId || !selectedVersion || artifactLoading || Boolean(artifactError) || artifacts.length === 0} />
            <ActionButton type="button" disabled={!selectedReportId || !selectedVersion || artifactLoading || Boolean(artifactError) || !selectedArtifactId || busy !== null} pending={busy === "download-artifact"} onClick={() => void downloadArtifact()}>Download selected PDF</ActionButton>
          </FormCard>
        </div>
      </WorkflowCard>

      <WorkflowCard title="2. Disclosure and controlled distribution" description="Create a projection from an internally approved report, verify its integrity, then request and independently authorize a controlled distribution.">
        <div className="rounded-xl border border-sky-200 bg-sky-50 p-3 text-xs leading-5 text-sky-950">Internal report approval does not authorize external distribution or publication. Detailed workpaper projections remain restricted to eligible internal reviewers. External recipient selection is withheld until an authoritative recipient directory is available; the form below supports only recipients resolved from active case assignments.</div>
        <div className="grid gap-4 xl:grid-cols-2">
          <FormCard title="Create an immutable disclosure projection" description="Select a report/version above. The server requires an internally APPROVED report version and derives the projection and redaction policy from the immutable document." onSubmit={submitDisclosure}>
            <SelectField label="Disclosure projection layer" value={projectionDisclosureLayer} onChange={setProjectionDisclosureLayer} options={DISCLOSURE_LAYERS.map(([value, label]) => ({ value, label }))} required />
            <SelectField label="Recipient class" value={disclosureRecipientClass} onChange={setDisclosureRecipientClass} options={DISCLOSURE_RECIPIENT_CLASSES.map(([value, label]) => ({ value, label }))} required />
            <TextAreaField label="Disclosure rationale" value={disclosureRationale} onChange={setDisclosureRationale} rows={3} required />
            <ActionButton disabled={!selectedReportId || !selectedVersion || !canCreateDisclosure || disclosureRationale.trim().length < 16 || (projectionDisclosureLayer === "DETAILED_WORKPAPERS" && disclosureRecipientClass !== "INTERNAL_REVIEWER") || busy !== null} pending={busy === "create-disclosure"}>Create disclosure projection</ActionButton>
          </FormCard>
          <FormCard title="Verify disclosure integrity" description="Select an existing disclosure projection associated with the report/version above. Verification checks immutable document, redaction and policy hashes.">
            <SelectField label="Disclosure projection" value={selectedDisclosureId} onChange={(value) => { setSelectedDisclosureId(value); setVerifiedDisclosureId(""); }} options={disclosureOptions} placeholder="Select a disclosure…" disabled={!disclosures.length} required />
            <ActionButton type="button" disabled={!selectedReportId || !selectedVersion || !selectedDisclosureId || busy !== null} pending={busy === "verify-disclosure"} onClick={() => void verifyDisclosure()}>Verify selected disclosure</ActionButton>
            {verifiedDisclosureId === selectedDisclosureId && selectedDisclosureId && <p className="text-xs font-semibold text-emerald-700">Selected disclosure integrity verified for this report version.</p>}
          </FormCard>
          <FormCard title="Request internal report distribution" description="Select a case-assigned internal recipient. The application will not accept manually typed recipient IDs or contact details. The server validates audience compatibility and approval requirements." onSubmit={submitDistribution}>
            <SelectField label="Disclosure projection" value={selectedDisclosureId} onChange={(value) => { setSelectedDisclosureId(value); setVerifiedDisclosureId(""); }} options={disclosureOptions} placeholder="Select a verified disclosure…" required disabled={!disclosures.length} />
            <SelectField label="Internal case-assigned recipient" value={recipientAssignmentId} onChange={setRecipientAssignmentId} options={assignmentRecipientOptions} placeholder="Select an assigned member…" disabled={!assignmentRecipientOptions.length} required hint={assignmentRecipientOptions.length ? "Recipient identity is resolved from the case assignment." : "No canonical member identity is exposed by the assignment register; distribution request remains unavailable rather than accepting a free-text identifier."} />
            <SelectField label="Purpose" value={distributionPurpose} onChange={setDistributionPurpose} options={DISTRIBUTION_PURPOSES.filter(([value]) => ["INTERNAL_OVERSIGHT", "MANAGEMENT_RESPONSE"].includes(value)).map(([value, label]) => ({ value, label }))} required />
            <TextAreaField label="Purpose statement" value={distributionPurposeStatement} onChange={setDistributionPurposeStatement} rows={2} required />
            <TextField label="Expiry" type="datetime-local" value={distributionExpiry} onChange={setDistributionExpiry} required />
            <TextAreaField label="Distribution rationale" value={distributionRationale} onChange={setDistributionRationale} rows={2} required />
            <ActionButton disabled={!selectedReportId || !selectedVersion || !selectedDisclosureId || verifiedDisclosureId !== selectedDisclosureId || !recipientAssignmentId || !distributionExpiry || distributionPurposeStatement.trim().length < 16 || distributionRationale.trim().length < 16 || !assignmentRecipientOptions.length || busy !== null} pending={busy === "request-distribution"}>Request internal distribution</ActionButton>
          </FormCard>
          <FormCard title="Approve or decline a distribution request" description="The decision is independent from the requester. Approval requires explicit attestations for recipient identity, purpose scope and projection integrity." onSubmit={submitDistributionDecision}>
            <SelectField label="Distribution request" value={selectedDistributionId} onChange={setSelectedDistributionId} options={distributionOptions} placeholder="Select a distribution request…" required />
            <SelectField label="Decision" value={distributionDecision} onChange={setDistributionDecision} options={[{ value: "APPROVE", label: "Approve" }, { value: "REJECT", label: "Reject" }]} required />
            {distributionDecision === "APPROVE" && <div className="space-y-2 rounded-lg bg-white p-3">
              <CheckField label="Recipient identity independently confirmed" checked={recipientConfirmed} onChange={setRecipientConfirmed} />
              <CheckField label="Purpose and scope independently confirmed" checked={purposeConfirmed} onChange={setPurposeConfirmed} />
              <CheckField label="Disclosure projection integrity independently confirmed" checked={projectionConfirmed} onChange={setProjectionConfirmed} />
            </div>}
            <TextAreaField label="Decision rationale" value={distributionDecisionRationale} onChange={setDistributionDecisionRationale} rows={3} required />
            <ActionButton disabled={!selectedDistributionId || distributionDecisionRationale.trim().length < 16 || (distributionDecision === "APPROVE" && !(recipientConfirmed && purposeConfirmed && projectionConfirmed)) || busy !== null} pending={busy === "distribution-decision"}>Record distribution decision</ActionButton>
          </FormCard>
          <FormCard title="Record authorized distribution handoff" description="Record the receipt returned by the authorized delivery channel. Receipt references are operational evidence supplied by that channel, not report IDs." onSubmit={submitHandoff}>
            <SelectField label="Distribution request" value={selectedDistributionId} onChange={setSelectedDistributionId} options={distributionOptions} required />
            <SelectField label="Handoff result" value={handoffResult} onChange={setHandoffResult} options={[{ value: "ACKNOWLEDGED", label: "Acknowledged" }, { value: "ACCEPTED", label: "Accepted" }, { value: "REJECTED", label: "Rejected" }]} required />
            <TextField label="Destination receipt reference" value={handoffReceipt} onChange={setHandoffReceipt} required hint="Enter the opaque receipt returned by the authorized delivery channel; do not enter a URL, email or contact detail." />
            <TextAreaField label="Handoff rationale" value={handoffRationale} onChange={setHandoffRationale} rows={2} required />
            <ActionButton disabled={!selectedDistributionId || handoffReceipt.trim().length < 8 || handoffRationale.trim().length < 16 || busy !== null} pending={busy === "distribution-handoff"}>Record handoff</ActionButton>
          </FormCard>
          <FormCard title="Revoke an existing distribution" description="Record a governed revocation against a selected distribution request." onSubmit={submitRevoke}>
            <SelectField label="Distribution request" value={selectedDistributionId} onChange={setSelectedDistributionId} options={distributionOptions} required />
            <TextAreaField label="Revocation rationale" value={revokeRationale} onChange={setRevokeRationale} rows={3} required />
            <ActionButton disabled={!selectedDistributionId || revokeRationale.trim().length < 16 || busy !== null} pending={busy === "distribution-revoke"}>Revoke distribution</ActionButton>
          </FormCard>
        </div>
      </WorkflowCard>

      <WorkflowCard title="3. Case closure and controlled reopening" description="Assess readiness, request closure only when all governed prerequisites are satisfied, and retain independent decisions and controlled reopening history.">
        <div className={`rounded-xl border p-4 text-xs leading-5 ${closureReady ? "border-emerald-200 bg-emerald-50 text-emerald-950" : "border-amber-200 bg-amber-50 text-amber-950"}`}>
          <div className="font-semibold">Closure readiness: {closureReady ? "Ready" : "Not ready / not established"}</div>
          <p className="mt-1">{closureReady ? "The current readiness projection reports no blocking criteria. The closure request is still subject to an independent decision." : "Case closure is blocked until the readiness projection confirms all required criteria. Do not bypass or override the server-side readiness checks."}</p>
          {readinessBlockers.length > 0 && <ul className="mt-2 list-disc space-y-1 pl-5">{readinessBlockers.map((item, index) => <li key={index}><strong>{formatLabel(firstText(item, ["code", "label", "title"]) || "Readiness blocker")}</strong>{firstText(item, ["detail", "message", "description"]) ? `: ${firstText(item, ["detail", "message", "description"]).replace(/_/g, " ")}` : ""}</li>)}</ul>}
        </div>
        <div className="grid gap-4 xl:grid-cols-2">
          <FormCard title="Request investigation closure" description="The current readiness projection and exact report/action prerequisites are checked again by the server when you submit." onSubmit={submitClosureRequest}>
            <SelectField label="Proposed disposition" value={closureDisposition} onChange={(value) => { setClosureDisposition(value); if (value !== "CLOSED_WITH_OUTSTANDING_ACTIONS") setOutstandingActionTreatment("NONE"); }} options={CLOSURE_DISPOSITIONS.map(([value, label]) => ({ value, label }))} required />
            {closureDisposition === "CLOSED_WITH_OUTSTANDING_ACTIONS" && <SelectField label="Outstanding-action treatment" value={outstandingActionTreatment} onChange={setOutstandingActionTreatment} options={[{ value: "OWNED_WITH_DUE_DATES", label: "Each action has an owner and due date" }]} required />}
            <TextAreaField label="Closure rationale" value={closureRationale} onChange={setClosureRationale} rows={4} required />
            <ActionButton disabled={!closureReady || closureRationale.trim().length < 24 || busy !== null} pending={busy === "closure-request"}>Submit closure request</ActionButton>
          </FormCard>
          <FormCard title="Decide a closure request" description="Select a currently pending closure lifecycle. The requester cannot decide their own closure request; the backend enforces this separation." onSubmit={submitClosureDecision}>
            <SelectField label="Pending closure request" value={selectedClosureLifecycleId} onChange={setSelectedClosureLifecycleId} options={closurePendingOptions} placeholder="Select a pending closure request…" required disabled={!closurePendingOptions.length} />
            <SelectField label="Decision" value={closureDecision} onChange={setClosureDecision} options={[{ value: "APPROVE", label: "Approve" }, { value: "REJECT", label: "Reject" }]} required />
            <TextAreaField label="Decision rationale" value={closureDecisionRationale} onChange={setClosureDecisionRationale} rows={3} required />
            <ActionButton disabled={!closurePendingOptions.length || !selectedClosureLifecycleId || closureDecisionRationale.trim().length < 24 || busy !== null} pending={busy === "closure-decision"}>Record closure decision</ActionButton>
          </FormCard>
          <FormCard title="Request controlled reopening" description="Reopening is available only for a previously closed case with a preserved final snapshot. Select a canonical evidence trigger from an exact reviewed workpaper input." onSubmit={submitReopeningRequest}>
            <SelectField label="Reopening reason" value={reopeningReason} onChange={setReopeningReason} options={REOPENING_REASONS.map(([value, label]) => ({ value, label }))} required />
            {reopeningReason === "FAILED_ACTION"
              ? <SelectField label="Canonical action trigger" value={reopeningTriggerActionId} onChange={setReopeningTriggerActionId} options={reopeningActionOptions} placeholder="Select a case action…" required disabled={!reopeningActionOptions.length} hint="The request is bound to the action ID, current version and exact plan hash." />
              : <SelectField label="Canonical evidence trigger" value={reopeningTriggerEvidenceId} onChange={setReopeningTriggerEvidenceId} options={reopeningEvidenceOptions} placeholder="Select a case evidence link…" required disabled={!reopeningEvidenceOptions.length} hint="The request is bound to the evidence-link ID, exact version and registry evidence hash." />}
            <TextAreaField label="Trigger relevance" value={reopeningTriggerRelevance} onChange={setReopeningTriggerRelevance} rows={2} required hint="Explain why this exact canonical source is material to reopening." />
            <TextAreaField label="Reopening rationale" value={reopeningRationale} onChange={setReopeningRationale} rows={3} required />
            <ActionButton disabled={!snapshots.length || (reopeningReason === "FAILED_ACTION" ? !selectedTriggerAction : !selectedTriggerInput) || reopeningTriggerRelevance.trim().length < 16 || reopeningRationale.trim().length < 24 || busy !== null} pending={busy === "reopening-request"}>Submit reopening request</ActionButton>
            {!snapshots.length && <p className="text-[11px] leading-5 text-amber-800">No preserved final snapshot is available. The server will reject reopening until a valid closure snapshot exists.</p>}
          </FormCard>
          <FormCard title="Decide a reopening request" description="Record an independent decision against the exact pending reopening lifecycle. The requester cannot decide their own reopening request." onSubmit={submitReopeningDecision}>
            <SelectField label="Pending reopening request" value={selectedReopeningLifecycleId} onChange={setSelectedReopeningLifecycleId} options={reopeningPendingOptions} placeholder="Select a pending reopening request…" required disabled={!reopeningPendingOptions.length} />
            <SelectField label="Decision" value={reopeningDecision} onChange={setReopeningDecision} options={[{ value: "APPROVE", label: "Approve" }, { value: "REJECT", label: "Reject" }]} required />
            <TextAreaField label="Decision rationale" value={reopeningDecisionRationale} onChange={setReopeningDecisionRationale} rows={3} required />
            <ActionButton disabled={!reopeningPendingOptions.length || !selectedReopeningLifecycleId || reopeningDecisionRationale.trim().length < 24 || busy !== null} pending={busy === "reopening-decision"}>Record reopening decision</ActionButton>
          </FormCard>
          <FormCard title="Inspect lifecycle record" description="Retrieve the full event and decision chain for a selected closure or reopening lifecycle without typing its identifier.">
            <SelectField label="Lifecycle record" value={selectedLifecycleDetailId} onChange={setSelectedLifecycleDetailId} options={lifecycleOptions} placeholder="Select a lifecycle record…" required />
            <ActionButton type="button" disabled={!selectedLifecycleDetailId || busy !== null} pending={busy === "lifecycle-detail"} onClick={() => void loadLifecycleDetail()}>Retrieve lifecycle detail</ActionButton>
            {lifecycleDetail !== undefined && <div className="rounded-lg bg-white p-3"><ValueView value={lifecycleDetail} /></div>}
          </FormCard>
        </div>
      </WorkflowCard>
    </section>

    {operationResult !== undefined && <section className="w-full rounded-2xl border border-emerald-200 bg-white p-5 shadow-sm">
      <div className="mb-2 text-[10px] font-bold uppercase tracking-[0.16em] text-emerald-700">Latest operation result</div>
      <ValueView value={operationResult} />
    </section>}
  </div>;
}
