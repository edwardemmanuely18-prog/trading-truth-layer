"use client";

import { useCallback, useEffect, useMemo, useRef, useState, useId, type FormEvent } from "react";
import { makeIISIdempotencyKey, formatIISDateTime, formatIISLabel, type IISCaseApiContext, type IISRecordPayload } from "@/lib/institutional-investigation-v2-api";
import IISRegisterTable, { type IISRegisterColumn } from "../shared/IISRegisterTable";
import IISActionButton from "../shared/IISActionButton";
import { DERIVED_ARTIFACT_TYPE_OPTIONS } from "../shared/derivedArtifactTypes";

type IISSelectOption = {
  value: string;
  label: string;
  description?: string;
  data?: Record<string, unknown>;
};

type IISOperationFieldKind = "text" | "textarea" | "select" | "multi-select" | "list" | "datetime" | "checkbox" | "summary" | "milestone-updates";
type IISOperationFieldTarget = "path" | "payload";
type IISOperationFieldContext = {
  datasets: Record<string, unknown>;
  values: Record<string, unknown>;
  selectedContext: unknown;
  idempotencyKey: string;
};

type IISOperationFieldSpec = {
  key: string;
  label: string;
  kind: IISOperationFieldKind;
  target?: IISOperationFieldTarget;
  required?: boolean;
  placeholder?: string;
  description?: string;
  wide?: boolean;
  minSelections?: number;
  maxSelections?: number;
  minLength?: number;
  maxLength?: number;
  maxItemLength?: number;
  options?: (context: IISOperationFieldContext) => IISSelectOption[];
  visibleWhen?: (context: IISOperationFieldContext) => boolean;
  summary?: (context: IISOperationFieldContext) => Array<{ label: string; value: string; detail?: string }>;
};

type IISDatasetSpec = {
  id: string;
  title: string;
  description: string;
  load: () => Promise<unknown>;
  visible?: boolean;
};

type IISOperationSpec = {
  id: string;
  title: string;
  description: string;
  group?: string;
  pathFields?: Array<{ key: string; label: string; placeholder?: string }>;
  payloadFields?: string[];
  fields?: IISOperationFieldSpec[];
  body?: boolean;
  /**
   * Whether a successful operation should refresh the case registers and parent
   * case loader. Read-only retrieval operations must set this to false so their
   * returned result remains mounted and visible.
   */
  refreshOnSuccess?: boolean;
  loadSelectionContext?: (fieldKey: string, value: string) => Promise<unknown>;
  selectionToFieldValues?: (selectedContext: unknown, datasets: Record<string, unknown>) => Record<string, unknown>;
  buildPayload?: (values: Record<string, unknown>, context: IISOperationFieldContext) => IISRecordPayload;
  execute: (ids: Record<string, string>, payload: IISRecordPayload) => Promise<unknown>;
};

type PayloadField = { key: string; optional: boolean; complex: boolean; complexType?: "array" | "object"; boolean: boolean };
const ARRAY_FIELD_NAMES = new Set([
  "canonical_references", "initial_questions", "evidence_limitations", "required_fields", "record_types",
  "windows", "assumptions", "limitations", "supporting_temporal_record_ids", "temporal_record_ids",
  "evidence_link_ids", "market_observation_ids", "market_state_snapshot_ids", "market_analytics_result_ids",
  "alternative_explanations", "source_reference_ids", "evidence_relationships", "unresolved_matters",
  "finding_references", "registered_evidence_refs", "registered_source_metric_refs", "restricted_access_requirements",
  "milestone_updates", "question_ids", "hypothesis_ids", "reconstruction_ids", "replay_ids",
  "criteria", "reviewer_comments", "challenge_references",
]);
const COMPLEX_FIELD_NAMES = new Set([
  "scope", "subject_reference", "producer_context", "canonical_references", "initial_questions",
  "evidence_limitations", "required_fields", "record_types", "windows", "assumptions", "limitations",
  "supporting_temporal_record_ids", "temporal_record_ids", "evidence_link_ids", "market_observation_ids",
  "market_state_snapshot_ids", "market_analytics_result_ids", "alternative_explanations", "source_reference_ids",
  "canonical_reference", "safe_context", "strategy_reference", "action_plan", "modified_action_plan",
  "evidence_relationships", "materiality_assessment", "claim_verification_reference", "finding_references",
  "reference_metadata", "registered_evidence_refs", "registered_source_metric_refs", "restricted_access_requirements",
  "finding_reference", "workplan_reference", "responding_party", "challenge_references",
]);

function describePayloadFields(values?: string[]): PayloadField[] | null {
  if (!values?.length) return null;
  const parsed: PayloadField[] = [];
  for (const source of values) {
    const candidate = source.trim();
    const match = candidate.match(/^([a-z][a-z0-9_]*)(\[\])?(\?)?$/i);
    if (!match) return null;
    const key = match[1];
    parsed.push({
      key,
      optional: Boolean(match[3]),
      complex: Boolean(match[2]) || COMPLEX_FIELD_NAMES.has(key) || ARRAY_FIELD_NAMES.has(key),
      complexType: Boolean(match[2]) || ARRAY_FIELD_NAMES.has(key) ? "array" : "object",
      boolean: ["allow_overlap", "is_independent", "is_required", "publication_authorized"].includes(key),
    });
  }
  return parsed;
}

function payloadFieldValue(field: PayloadField, raw: string): unknown {
  const value = raw.trim();
  if (!value && field.optional) return undefined;
  if (!value) throw new Error(`Complete the request field: ${humanFieldLabel(field.key)}.`);
  if (field.complex) {
    let parsed: unknown;
    try { parsed = JSON.parse(value); }
    catch { throw new Error(`${humanFieldLabel(field.key)} must contain valid structured data.`); }
    if (!parsed || typeof parsed !== "object") throw new Error(`${humanFieldLabel(field.key)} must be an array or object.`);
    if (field.complexType === "array" && !Array.isArray(parsed)) throw new Error(`${humanFieldLabel(field.key)} must be an array.`);
    if (field.complexType === "object" && (Array.isArray(parsed) || parsed === null)) throw new Error(`${humanFieldLabel(field.key)} must be an object.`);
    return parsed;
  }
  if (field.boolean) {
    if (value.toLowerCase() !== "true" && value.toLowerCase() !== "false") throw new Error(`${humanFieldLabel(field.key)} must be true or false.`);
    return value.toLowerCase() === "true";
  }
  if (/_(id|version|version_number|number|ratio|count|minutes|hours|size|score)$/.test(field.key) && /^-?\d+(\.\d+)?$/.test(value)) return Number(value);
  return value;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

/** Resolve the version number exposed by the current register row. */
export function resolveIISRegisterCurrentVersion(row: Record<string, unknown>): number | null {
  const candidates = [row.conclusion_version, row.current_version, row.version_number];
  for (const candidate of candidates) {
    if (typeof candidate === "number" && Number.isSafeInteger(candidate) && candidate > 0) return candidate;
  }
  return null;
}

/** Prefer an explicit lifecycle status, then the aggregate current_status projection. */
export function resolveIISRegisterStatus(row: Record<string, unknown>): unknown {
  return row.status ?? row.workflow_status ?? row.current_status ?? row.lifecycle
    ?? row.assessment_status ?? row.review_status ?? row.action_status ?? row.request_status
    ?? row.record_status ?? row.hypothesis_state ?? row.replay_status;
}

function isDateTimeField(fieldName: string): boolean {
  const normalized = fieldName.trim().toLowerCase();
  return /(?:_at|_date|_time|_timestamp|_timestamps)$/.test(normalized)
    || normalized === "date"
    || normalized === "timestamp"
    || normalized === "as_of_cutoff";
}

function formatDisplayText(value: unknown, fieldName = ""): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "string") {
    const normalized = value.trim();
    if (isDateTimeField(fieldName)) return formatIISDateTime(normalized);
    if (normalized.includes("_")) return formatIISLabel(normalized);
    return normalized;
  }
  if (typeof value === "number") return String(value);
  if (Array.isArray(value)) return `${value.length} item${value.length === 1 ? "" : "s"}`;
  return "Structured record";
}

function humanFieldLabel(key: string): string {
  return key
    .replace(/_json$/i, "")
    .replace(/_/g, " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase())
    .replace(/\bId\b/g, "ID")
    .replace(/\bIis\b/g, "IIS")
    .replace(/\bApi\b/g, "API")
    .replace(/\bEat\b/g, "EAT")
    .replace(/\bSha 256\b/g, "SHA-256");
}

function RecordDetailView({ value, depth = 0, fieldName = "" }: { value: unknown; depth?: number; fieldName?: string }) {
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="text-sm text-slate-400">None recorded</span>;
    return <div className="space-y-2">{value.map((item, index) => <div key={index} className="rounded-lg border border-slate-100 bg-slate-50/70 p-2.5"><RecordDetailView value={item} depth={depth + 1} fieldName={fieldName} /></div>)}</div>;
  }
  if (isRecord(value)) {
    const entries = Object.entries(value).filter(([key]) => !key.startsWith("__"));
    if (!entries.length) return <span className="text-sm text-slate-400">No details recorded</span>;
    return <dl className={`grid gap-x-4 gap-y-2 ${depth > 0 ? "grid-cols-1" : "sm:grid-cols-2"}`}>
      {entries.map(([key, item]) => <div key={key} className="min-w-0">
        <dt className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">{humanFieldLabel(key)}</dt>
        <dd className="mt-0.5 break-words text-xs leading-5 text-slate-700">{isRecord(item) || Array.isArray(item) ? <RecordDetailView value={item} depth={depth + 1} fieldName={key} /> : formatDisplayText(item, key)}</dd>
      </div>)}
    </dl>;
  }
  return <span className="break-words text-xs leading-5 text-slate-700">{formatDisplayText(value, fieldName)}</span>;
}

function ConclusionVersionHistory({
  versions,
}: {
  versions: unknown[];
}) {
  const orderedVersions = [...versions].filter(isRecord).sort((a, b) => {
    const av = typeof a.conclusion_version === "number" ? a.conclusion_version : 0;
    const bv = typeof b.conclusion_version === "number" ? b.conclusion_version : 0;
    return bv - av;
  });

  if (orderedVersions.length === 0) {
    return <div className="rounded-lg border border-dashed border-slate-200 p-3 text-xs text-slate-500">No version history was returned for this conclusion.</div>;
  }

  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="text-xs font-bold uppercase tracking-[0.12em] text-slate-700">Immutable version history</h4>
          <p className="mt-1 text-[10px] text-slate-500">Each version retains its own outcome, lifecycle, review decisions and payload hash.</p>
        </div>
        <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[10px] font-semibold tabular-nums text-slate-600">{orderedVersions.length} version{orderedVersions.length === 1 ? "" : "s"}</span>
      </div>
      <ol className="space-y-2">
        {orderedVersions.map((version) => {
          const versionNumber = typeof version.conclusion_version === "number" ? version.conclusion_version : null;
          const current = version.is_current === true;
          const lifecycle = typeof version.status === "string" ? version.status : typeof version.workflow_status === "string" ? version.workflow_status : undefined;
          const outcome = typeof version.outcome === "string" ? version.outcome : undefined;
          const materiality = typeof version.materiality === "string" ? version.materiality : undefined;
          const supersedes = typeof version.supersedes_version === "number" ? version.supersedes_version : null;
          const scopeVersion = typeof version.scope_version_number === "number" ? version.scope_version_number : null;
          const reviews = Array.isArray(version.review_decisions) ? version.review_decisions.filter(isRecord) : [];
          const decisions = Array.isArray(version.approval_decisions) ? version.approval_decisions.filter(isRecord) : [];
          const payloadHash = typeof version.payload_hash === "string" ? version.payload_hash : undefined;
          return (
            <li key={versionNumber ?? String(version.created_at)} className={`rounded-xl border p-3 ${current ? "border-sky-200 bg-sky-50/50" : "border-slate-200 bg-white"}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-semibold text-slate-900">Version {versionNumber ?? "—"}</span>
                  {current ? <span className="rounded-full border border-sky-200 bg-sky-100 px-2 py-0.5 text-[9px] font-bold uppercase tracking-wide text-sky-800">Current version</span> : <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[9px] font-semibold uppercase tracking-wide text-slate-500">Superseded</span>}
                </div>
                {lifecycle ? <span className="inline-flex rounded-md border border-slate-200 bg-white px-2 py-1 text-[10px] font-semibold text-slate-700">{formatIISLabel(lifecycle)}</span> : null}
              </div>
              <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
                <div><div className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Outcome</div><div className="mt-1 text-xs font-medium text-slate-700">{outcome ? formatIISLabel(outcome) : "—"}</div></div>
                <div><div className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Materiality</div><div className="mt-1 text-xs font-medium text-slate-700">{materiality ? formatIISLabel(materiality) : "—"}</div></div>
                <div><div className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Scope version</div><div className="mt-1 text-xs font-medium text-slate-700">{scopeVersion ?? "—"}</div></div>
                <div><div className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Created · EAT</div><div className="mt-1 text-xs text-slate-700">{formatIISDateTime(version.created_at)}</div></div>
                <div><div className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Supersedes</div><div className="mt-1 text-xs text-slate-700">{supersedes === null ? "Original version" : `Version ${supersedes}`}</div></div>
              </div>
              {reviews.length > 0 || decisions.length > 0 ? <div className="mt-3 grid gap-2 md:grid-cols-2">
                {reviews.length > 0 ? <div className="rounded-lg border border-slate-200 bg-white p-2.5"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Independent review</div><ul className="mt-1 space-y-1">{reviews.map((review, index) => <li key={index} className="text-[10px] leading-4 text-slate-700">{formatIISLabel(String(review.review_decision ?? "Review recorded"))} · {formatIISDateTime(review.reviewed_at)}</li>)}</ul></div> : null}
                {decisions.length > 0 ? <div className="rounded-lg border border-slate-200 bg-white p-2.5"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-400">Approval decisions</div><ul className="mt-1 space-y-1">{decisions.map((decision, index) => <li key={index} className="text-[10px] leading-4 text-slate-700">{formatIISLabel(String(decision.decision ?? "Decision recorded"))} · {formatIISDateTime(decision.decided_at)}</li>)}</ul></div> : null}
              </div> : null}
              {payloadHash ? <details className="mt-3"><summary className="cursor-pointer text-[10px] font-semibold text-slate-500">Show immutable payload hash</summary><div className="mt-1 break-all rounded-md bg-white p-2 font-mono text-[9px] text-slate-500">{payloadHash}</div></details> : null}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

function RecordCollection({ title, records, fullWidth = false }: { title: string; records: unknown[]; fullWidth?: boolean }) {
  type RegisterRow = Record<string, unknown> & { __rowKey: string; __source: unknown };
  const rows = useMemo<RegisterRow[]>(() => records.map((record, index) => {
    const source = isRecord(record) ? record : { value: record };
    const identity = source.id ?? source.record_id ?? source.requirement_id ?? source.finding_id ?? source.conclusion_id ?? source.recommendation_id ?? source.action_id ?? source.report_id ?? source.temporal_record_id ?? source.canonical_evidence_id ?? source.evidence_link_id ?? source.workpaper_id ?? source.replay_id ?? source.reconstruction_id ?? source.event_id ?? index;
    return { ...source, __rowKey: `${title}:${String(identity)}:${index}`, __source: record };
  }), [records, title]);

  const isConclusionRegister = title.trim().toLowerCase() === "conclusions"
    || records.some((record) => isRecord(record) && Array.isArray(record.version_history) && typeof record.conclusion_id === "string");

  const columns = useMemo<IISRegisterColumn<RegisterRow>[]>(() => [
    {
      key: "identity",
      label: "Record / reference",
      className: fullWidth ? "w-[34%] min-w-0" : "min-w-[260px] max-w-[390px]",
      render: (row) => {
        const headingEntry = Object.entries(row).find(([key, value]) => /^(title|name|code|requirement_code|analysis_code|question_code|hypothesis_code|finding_id|conclusion_id|recommendation_id|action_id|report_id|temporal_record_id|canonical_evidence_id|evidence_link_id|workpaper_id|replay_id|reconstruction_id|event_id|id)$/i.test(key) && value !== null && value !== undefined && value !== "");
        const heading = typeof row.recommendation_title === "string" && row.recommendation_title.trim()
          ? row.recommendation_title
          : headingEntry ? formatDisplayText(headingEntry[1]) : `${humanFieldLabel(title.replace(/s$/, ""))} record`;
        const identifier = row.id ?? row.record_id ?? row.requirement_id ?? row.finding_id ?? row.conclusion_id ?? row.recommendation_id ?? row.action_id ?? row.report_id ?? row.temporal_record_id ?? row.canonical_evidence_id ?? row.evidence_link_id ?? row.workpaper_id ?? row.replay_id ?? row.reconstruction_id ?? row.event_id;
        const currentVersion = resolveIISRegisterCurrentVersion(row);
        return <div className="min-w-0"><div className="flex flex-wrap items-center gap-2"><span className="break-words font-semibold text-slate-900">{heading}</span>{currentVersion !== null ? <span className="shrink-0 rounded-full border border-sky-200 bg-sky-50 px-2 py-0.5 text-[9px] font-bold text-sky-800">Current · v{currentVersion}</span> : null}</div>{identifier !== undefined && identifier !== headingEntry?.[1] ? <div className="mt-1 break-all font-mono text-[9px] text-slate-400">{String(identifier)}</div> : null}</div>;
      },
    },
    {
      key: "status",
      label: "Status",
      className: fullWidth ? "w-[13%] min-w-0" : "min-w-[130px]",
      render: (row) => {
        const value = resolveIISRegisterStatus(row);
        return value === undefined ? <span className="text-slate-400">—</span> : <span className="inline-flex max-w-full rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[9px] font-semibold text-slate-700">{formatIISLabel(String(value))}</span>;
      },
    },
    {
      key: "context",
      label: "Materiality / classification",
      className: fullWidth ? "w-[22%] min-w-0" : "min-w-[190px]",
      render: (row) => {
        const materiality = row.materiality ?? row.materiality_level;
        const classification = row.classification ?? row.case_classification ?? row.confidentiality;
        return <div className="space-y-1 text-[10px] text-slate-600"><div><span className="text-slate-400">Materiality </span>{materiality === undefined ? "—" : formatIISLabel(String(materiality))}</div><div><span className="text-slate-400">Classification </span>{classification === undefined ? "—" : formatIISLabel(String(classification))}</div></div>;
      },
    },
    {
      key: "recorded",
      label: "Recorded · EAT",
      className: fullWidth ? "w-[17%] min-w-0" : "min-w-[140px]",
      render: (row) => {
        const value = row.created_at ?? row.recorded_at ?? row.occurred_at ?? row.observed_at ?? row.received_at ?? row.submitted_at ?? row.updated_at ?? row.event_at ?? row.as_of_cutoff;
        return <span className="break-words tabular-nums text-[10px] text-slate-600">{formatIISDateTime(value)}</span>;
      },
    },
    {
      key: "details",
      label: "Record detail",
      className: fullWidth ? "w-[14%] min-w-0" : "min-w-[140px]",
      expandedContent: (row) => {
        const source = isRecord(row.__source) ? row.__source : {};
        if (isConclusionRegister && Array.isArray(source.version_history)) {
          return <div className="space-y-4"><ConclusionVersionHistory versions={source.version_history} /><details className="border-t border-slate-100 pt-3"><summary className="cursor-pointer text-[10px] font-semibold text-slate-500">Show current conclusion record details</summary><div className="mt-3"><RecordDetailView value={row.__source} /></div></details></div>;
        }
        return <RecordDetailView value={row.__source} />;
      },
    },
  ], [title, fullWidth, isConclusionRegister]);

  if (rows.length === 0) {
    return <div className="rounded-lg border border-dashed border-slate-200 p-4 text-xs text-slate-500">No {title.toLowerCase()} have been recorded.</div>;
  }
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <h4 className="text-[11px] font-bold uppercase tracking-[0.12em] text-slate-500">{title}</h4>
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold tabular-nums text-slate-600">{rows.length}</span>
      </div>
      <IISRegisterTable
        rows={rows}
        columns={columns}
        rowKey={(row) => row.__rowKey}
        caption={`${title} · authorized case result set`}
        emptyText={`No ${title.toLowerCase()} have been recorded.`}
        maxHeightClass={fullWidth ? "max-h-none" : "max-h-[34rem]"}
        minWidthClass={fullWidth ? "min-w-full" : "min-w-[1050px]"}
        loadedScopeNote="The authorized endpoint result is retained; 20 records are displayed per page."
        pageSize={20}
        density="comfortable"
      />
    </div>
  );
}

function DatasetValueView({ value, fullWidth = false }: { value: unknown; fullWidth?: boolean }) {
  if (Array.isArray(value)) return <RecordCollection title="Records" records={value} fullWidth={fullWidth} />;
  if (!isRecord(value)) return <div className="rounded-lg bg-slate-50 p-3 text-xs text-slate-700">{formatDisplayText(value)}</div>;
  const entries = Object.entries(value);
  const collections = entries.filter(([, item]) => Array.isArray(item));
  const facts = entries.filter(([, item]) => !Array.isArray(item) && !isRecord(item));
  const nested = entries.filter(([, item]) => isRecord(item));
  return (
    <div className="space-y-3">
      {facts.length > 0 && <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {facts.slice(0, 9).map(([key, item]) => <div key={key} className="rounded-lg bg-slate-50 p-3">
          <div className="text-[9px] font-bold uppercase tracking-wide text-slate-400">{humanFieldLabel(key)}</div>
          <div className="mt-1 break-words text-xs font-medium text-slate-800">{formatDisplayText(item)}</div>
        </div>)}
      </div>}
      {collections.map(([key, records]) => <RecordCollection key={key} title={humanFieldLabel(key)} records={records as unknown[]} fullWidth={fullWidth} />)}
      {nested.length > 0 && <div className="grid gap-3 sm:grid-cols-2">
        {nested.map(([key, item]) => <details key={key} className="rounded-lg border border-slate-200 p-3">
          <summary className="cursor-pointer text-[11px] font-semibold text-slate-700">{humanFieldLabel(key)}</summary>
          <div className="mt-3"><RecordDetailView value={item} /></div>
        </details>)}
      </div>}
    </div>
  );
}

function datasetRecordCount(value: unknown): number | null {
  if (Array.isArray(value)) return value.length;
  if (!isRecord(value)) return null;
  const collections = Object.values(value).filter(Array.isArray);
  if (!collections.length) return null;
  return collections.reduce((total, records) => total + records.length, 0);
}

function DatasetPanel({ spec, value, error, loading, onReload, fullWidth = false, collapsible = false, defaultOpen = false }: {
  spec: IISDatasetSpec;
  value?: unknown;
  error?: string;
  loading: boolean;
  onReload: () => void;
  fullWidth?: boolean;
  collapsible?: boolean;
  defaultOpen?: boolean;
}) {
  const [expanded, setExpanded] = useState(defaultOpen);
  const contentId = useId().replaceAll(":", "");
  const recordCount = datasetRecordCount(value);
  const countLabel = value === undefined ? (loading ? "…" : error ? "!" : "—") : recordCount === null ? "—" : recordCount.toLocaleString();
  const content = (
    <div className="mt-4 space-y-4">
      {loading ? <div className="rounded-lg bg-slate-50 p-4 text-xs text-slate-500">Loading authorized case records…</div>
        : error ? <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs leading-5 text-rose-800">{error}</div>
        : value === undefined ? <div className="rounded-lg bg-slate-50 p-4 text-xs text-slate-500">No response has been loaded.</div>
        : <DatasetValueView value={value} fullWidth={fullWidth} />}
    </div>
  );

  if (collapsible) {
    return (
      <section className="w-full rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <button
            type="button"
            aria-expanded={expanded}
            aria-controls={contentId}
            onClick={() => setExpanded((current) => !current)}
            className="group flex min-w-0 flex-1 items-start justify-between gap-3 rounded-lg text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 focus-visible:ring-offset-2"
          >
            <span className="min-w-0">
              <span className="block text-sm font-semibold text-slate-950">{spec.title}</span>
              <span className="mt-1 block text-xs leading-5 text-slate-500">{spec.description}</span>
            </span>
            <span className="flex shrink-0 items-center gap-2">
              <span title={recordCount === null ? "Register record count unavailable" : `${recordCount.toLocaleString()} returned records`} className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] font-semibold tabular-nums text-slate-600">{countLabel}</span>
              <span aria-hidden="true" className={`text-slate-400 transition-transform ${expanded ? "rotate-180" : ""}`}>⌄</span>
            </span>
          </button>
          <IISActionButton type="button" pending={loading} pendingLabel={value === undefined ? "Loading register…" : "Refreshing register…"} onClick={onReload} className="shrink-0 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 disabled:opacity-50">
            Refresh
          </IISActionButton>
        </div>
        <div id={contentId} hidden={!expanded}>
          {content}
        </div>
      </section>
    );
  }

  return (
    <section className="w-full rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-slate-950">{spec.title}</h3>
          <p className="mt-1 text-xs leading-5 text-slate-500">{spec.description}</p>
        </div>
        <IISActionButton type="button" pending={loading} pendingLabel={value === undefined ? "Loading register…" : "Refreshing register…"} onClick={onReload} className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 disabled:opacity-50">
          Refresh
        </IISActionButton>
      </div>
      {content}
    </section>
  );
}

const COMPLETION_EVIDENCE_ACTION_EMPTY_MESSAGE = "No corrective actions are currently eligible for completion evidence submission. The designated action owner must first report an action as Completed. The action then becomes available for evidence submission, subject to authorization and lifecycle checks.";
const COMPLETION_VALIDATION_ACTION_EMPTY_MESSAGE = "No corrective actions are currently available for independent completion validation. An action must be reported Completed and have a completion-evidence submission awaiting validation. Reviewer authorization and separation-of-duties checks also apply.";
const COMPLETION_VALIDATION_SUBMISSION_EMPTY_MESSAGE = "No completion submissions are awaiting validation for this action. The designated action owner must submit completion evidence first; submissions that already have a validation decision are excluded.";

function SearchableRecordPicker({
  label, value, options, onChange, multiple = false, placeholder, emptyMessage, disabled = false,
}: {
  label: string;
  value: string | string[];
  options: IISSelectOption[];
  onChange: (value: string | string[]) => void;
  multiple?: boolean;
  placeholder?: string;
  emptyMessage?: string;
  disabled?: boolean;
}) {
  const detailsRef = useRef<HTMLDetailsElement>(null);
  const [query, setQuery] = useState("");
  const selectedValues = multiple ? (Array.isArray(value) ? value : []) : (typeof value === "string" && value ? [value] : []);
  const selectedOptions = selectedValues.map((id) => options.find((option) => option.value === id)).filter((item): item is IISSelectOption => Boolean(item));
  const filteredOptions = options.filter((option) => `${option.label} ${option.description || ""}`.toLowerCase().includes(query.trim().toLowerCase()));

  const choose = (option: IISSelectOption) => {
    if (multiple) {
      const next = selectedValues.includes(option.value)
        ? selectedValues.filter((item) => item !== option.value)
        : [...selectedValues, option.value];
      onChange(next);
    } else {
      onChange(option.value);
      setQuery("");
      if (detailsRef.current) detailsRef.current.open = false;
    }
  };

  return (
    <div className="min-w-0 space-y-1.5">
      <label className="block text-xs font-semibold text-slate-700">{label}</label>
      <details ref={detailsRef} className="group/picker relative" onToggle={(event) => { if (!(event.currentTarget as HTMLDetailsElement).open) setQuery(""); }}>
        <summary aria-disabled={disabled} className={`flex min-h-11 cursor-pointer list-none items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-800 shadow-sm transition hover:border-slate-400 ${disabled ? "cursor-not-allowed bg-slate-50 opacity-60" : ""}`} onClick={(event) => { if (disabled) event.preventDefault(); }}>
          <span className="min-w-0 truncate">{multiple ? `${selectedValues.length} selected` : selectedOptions[0]?.label || placeholder || "Select a record…"}</span>
          <span aria-hidden="true" className="shrink-0 text-slate-400">▾</span>
        </summary>
        <div className="absolute left-0 right-0 z-40 mt-1 rounded-xl border border-slate-200 bg-white p-2 shadow-xl">
          <input autoComplete="off" value={query} onChange={(event) => setQuery(event.target.value)} onClick={(event) => event.stopPropagation()} placeholder="Search available case records…" className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs outline-none focus:border-slate-500" aria-label={`Search ${label.toLowerCase()}`} />
          <div role="listbox" aria-multiselectable={multiple || undefined} className="mt-2 max-h-64 overflow-auto">
            {filteredOptions.length === 0 ? <p className="px-3 py-4 text-xs text-slate-500">{options.length === 0 ? (emptyMessage || "No eligible records are available in this investigation.") : "No records match your search."}</p> : filteredOptions.map((option) => {
              const selected = selectedValues.includes(option.value);
              return <button key={option.value} type="button" role="option" aria-selected={selected} onClick={() => choose(option)} className={`flex w-full items-start gap-2 rounded-lg px-3 py-2.5 text-left transition hover:bg-slate-50 ${selected ? "bg-slate-50" : ""}`}>
                <span aria-hidden="true" className={`mt-0.5 inline-flex h-4 w-4 shrink-0 items-center justify-center rounded border text-[10px] ${selected ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300 text-transparent"}`}>✓</span>
                <span className="min-w-0 flex-1">
                  <span className="block break-words text-xs font-semibold text-slate-800">{option.label}</span>
                  {option.description ? <span className="mt-0.5 block break-words text-[10px] leading-4 text-slate-500">{option.description}</span> : null}
                </span>
              </button>;
            })}
          </div>
          {multiple ? <div className="flex justify-between border-t border-slate-100 pt-2">
            <span className="text-[10px] text-slate-500">{selectedValues.length} selected</span>
            <button type="button" className="text-[10px] font-semibold text-slate-600 underline" onClick={() => onChange([])}>Clear selection</button>
          </div> : null}
        </div>
      </details>
      {multiple && selectedOptions.length > 0 ? <div className="flex flex-wrap gap-1.5 pt-1">
        {selectedOptions.map((option) => <span key={option.value} className="inline-flex max-w-full items-center gap-1 rounded-full bg-slate-100 px-2.5 py-1 text-[10px] text-slate-700">
          <span className="max-w-[18rem] truncate">{option.label}</span>
          <button type="button" aria-label={`Remove ${option.label}`} onClick={() => onChange(selectedValues.filter((item) => item !== option.value))} className="font-bold text-slate-500 hover:text-slate-900">×</button>
        </span>)}
      </div> : null}
    </div>
  );
}

function OperationResultView({ value }: { value: unknown }) {
  if (!isRecord(value)) return <div className="rounded-lg bg-slate-50 p-3"><RecordDetailView value={value} /></div>;
  const entries = Object.entries(value).filter(([key]) => key !== "event");
  const layoutClass = entries.length === 1 ? "grid-cols-1" : "grid-cols-1 sm:grid-cols-2";
  return <div className={`grid w-full min-w-0 gap-2 ${layoutClass}`}>
    {entries.map(([key, item]) => <div key={key} className="w-full min-w-0 rounded-lg bg-slate-50 p-3">
      <div className="text-[9px] font-bold uppercase tracking-wide text-slate-400">{humanFieldLabel(key)}</div>
      <div className="mt-1 break-words text-xs font-medium text-slate-800">{isRecord(item) || Array.isArray(item) ? <RecordDetailView value={item} /> : formatDisplayText(item)}</div>
    </div>)}
  </div>;
}

const DEFAULT_LIST_ITEM_MAX_LENGTH = 256;

type ListEntryMetric = { lineNumber: number; characterCount: number };

function getListEntryMetrics(value: unknown): ListEntryMetric[] {
  return String(value ?? "")
    .split(/\r?\n/)
    .map((line, index) => ({ lineNumber: index + 1, trimmed: line.trim() }))
    .filter((entry) => entry.trimmed.length > 0)
    .map((entry) => ({ lineNumber: entry.lineNumber, characterCount: Array.from(entry.trimmed).length }));
}

function normalizedFieldValue(field: IISOperationFieldSpec, value: unknown): unknown {
  if (field.kind === "multi-select" || field.kind === "milestone-updates") return Array.isArray(value) ? value : [];
  if (field.kind === "list") {
    if (Array.isArray(value)) return value;
    return String(value || "").split(/\r?\n/).map((item) => item.trim()).filter(Boolean);
  }
  return typeof value === "string" ? value.trim() : value;
}

function OperationPanel({ spec, datasets, onCompleted }: { spec: IISOperationSpec; datasets: Record<string, unknown>; onCompleted: () => void }) {
  const [fieldValues, setFieldValues] = useState<Record<string, unknown>>(() => Object.fromEntries(
    (spec.fields || []).map((field) => [field.key, field.kind === "multi-select" || field.kind === "milestone-updates" ? [] : field.kind === "checkbox" ? false : ""]),
  ));
  const [selectionContext, setSelectionContext] = useState<unknown>(null);
  const [selectionLoading, setSelectionLoading] = useState(false);
  const selectionLoadSequence = useRef(0);
  const [structuredIdempotencyKey, setStructuredIdempotencyKey] = useState(() => makeIISIdempotencyKey(spec.id));
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<unknown>();

  const structuredFields = describePayloadFields(spec.payloadFields);
  const [genericValues, setGenericValues] = useState<Record<string, string>>(() => Object.fromEntries(
    (structuredFields || []).map((field) => [field.key, field.key === "idempotency_key" ? makeIISIdempotencyKey(spec.id) : field.optional ? "" : field.complex ? (field.complexType === "array" ? "[]" : "{}") : ""]),
  ));
  const [payloadText, setPayloadText] = useState("{}\n");
  const [genericIds, setGenericIds] = useState<Record<string, string>>({});
  const hasListItemLengthErrors = (spec.fields || []).some((field) => {
    if (field.kind !== "list") return false;
    const maximum = field.maxItemLength ?? DEFAULT_LIST_ITEM_MAX_LENGTH;
    return getListEntryMetrics(fieldValues[field.key]).some((entry) => entry.characterCount > maximum);
  });

  const updateLocalField = (key: string, value: unknown) => {
    setFieldValues((current) => ({ ...current, [key]: value }));
    setStructuredIdempotencyKey(makeIISIdempotencyKey(spec.id));
    setError(null);
  };

  const updateField = async (field: IISOperationFieldSpec, value: unknown) => {
    updateLocalField(field.key, value);
    if (field.target === "path" && spec.loadSelectionContext) {
      const requestSequence = ++selectionLoadSequence.current;
      if (!String(value || "").trim()) {
        setSelectionContext(null);
        setSelectionLoading(false);
        return;
      }
      setSelectionContext(null);
      setSelectionLoading(true);
      try {
        const selected = await spec.loadSelectionContext(field.key, String(value));
        if (requestSequence === selectionLoadSequence.current) {
          setSelectionContext(selected);
          if (spec.selectionToFieldValues) {
            const selectedValues = spec.selectionToFieldValues(selected, datasets);
            setFieldValues((current) => ({ ...current, ...selectedValues }));
          }
        }
      } catch (loadError) {
        if (requestSequence === selectionLoadSequence.current) {
          setSelectionContext(null);
          setError(loadError instanceof Error ? loadError.message : "The selected case record could not be loaded.");
        }
      } finally {
        if (requestSequence === selectionLoadSequence.current) setSelectionLoading(false);
      }
    }
  };

  const submitStructured = async () => {
    const values = Object.fromEntries((spec.fields || []).map((field) => [field.key, normalizedFieldValue(field, fieldValues[field.key])]));
    const ids: Record<string, string> = {};
    const payload: Record<string, unknown> = {};
    const fieldContext = {
      datasets,
      values,
      selectedContext: selectionContext,
      idempotencyKey: structuredIdempotencyKey,
    };
    for (const field of spec.fields || []) {
      // Conditional fields are not part of the active request contract. Skip
      // them both during validation and payload construction; otherwise a
      // hidden required field (for example DEFER-only or MODIFY-only inputs)
      // could block an unrelated decision.
      if (field.visibleWhen && !field.visibleWhen(fieldContext)) continue;
      const value = values[field.key];
      if (field.kind === "list") {
        const maximum = field.maxItemLength ?? DEFAULT_LIST_ITEM_MAX_LENGTH;
        const exceeded = getListEntryMetrics(fieldValues[field.key]).filter((entry) => entry.characterCount > maximum);
        if (exceeded.length) {
          const lineLabels = exceeded.map((entry) => `line ${entry.lineNumber} (${entry.characterCount} characters)`).join(", ");
          throw new Error(`${field.label}: ${lineLabels} exceed the ${maximum}-character per-entry limit. Shorten the entries; no text has been removed.`);
        }
      }
      if (field.kind === "multi-select" && field.minSelections && Array.isArray(value) && value.length < field.minSelections) {
        throw new Error(`Select at least ${field.minSelections} ${field.label.toLowerCase()}.`);
      }
      if (field.required) {
        const empty = Array.isArray(value) ? value.length === 0 : value === undefined || value === null || String(value).trim() === "";
        if (empty) throw new Error(`Complete ${field.label.toLowerCase()}.`);
      }
      if (typeof value === "string" && field.minLength && value.length < field.minLength) {
        throw new Error(`${field.label} must contain at least ${field.minLength} characters.`);
      }
      if (typeof value === "string" && field.maxLength && value.length > field.maxLength) {
        throw new Error(`${field.label} must contain no more than ${field.maxLength} characters.`);
      }
      if (field.target === "path") {
        if (value) ids[field.key] = String(value);
      } else if (!spec.buildPayload && value !== undefined && value !== "") {
        // A custom builder is the complete API request contract. Do not leak
        // UI-only selector fields (for example methodology_procedure_code or
        // canonical_output_reference_id) into strict backend request models.
        payload[field.key] = value;
      }
    }
    const built = spec.buildPayload ? spec.buildPayload(values, { datasets, values, selectedContext: selectionContext, idempotencyKey: structuredIdempotencyKey }) : {};
    Object.assign(payload, built);
    const response = await spec.execute(ids, payload as IISRecordPayload);
    setResult(response);
    if (spec.refreshOnSuccess !== false) onCompleted();
  };

  const submitGeneric = async () => {
    let payload: IISRecordPayload = {};
    if (spec.body !== false) {
      if (structuredFields) {
        const body: Record<string, unknown> = {};
        for (const field of structuredFields) {
          const value = payloadFieldValue(field, genericValues[field.key] || "");
          if (value !== undefined) body[field.key] = value;
        }
        payload = body;
      } else {
        const parsed: unknown = JSON.parse(payloadText);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Request body must be an object.");
        const body = { ...(parsed as Record<string, unknown>) };
        const idempotencyIsContractual = (spec.payloadFields || []).some((field) => /(^|[^a-z0-9_])idempotency_key([^a-z0-9_]|$)/i.test(field));
        if (idempotencyIsContractual && (typeof body.idempotency_key !== "string" || !body.idempotency_key.trim())) body.idempotency_key = makeIISIdempotencyKey(spec.id);
        payload = body as IISRecordPayload;
      }
    }
    const missing = (spec.pathFields || []).filter((field) => !String(genericIds[field.key] || "").trim());
    if (missing.length) throw new Error(`Select these records: ${missing.map((field) => field.label).join(", ")}.`);
    const response = await spec.execute(genericIds, payload);
    setResult(response);
    if (spec.refreshOnSuccess !== false) onCompleted();
  };

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setRunning(true);
    setError(null);
    setResult(undefined);
    try {
      if (spec.fields) await submitStructured();
      else await submitGeneric();
    } catch (operationError) {
      setError(operationError instanceof Error ? operationError.message : "The IIS operation failed.");
    } finally {
      setRunning(false);
    }
  };

  return (
    <details className="group rounded-xl border border-slate-200 bg-white">
      <summary className="flex cursor-pointer list-none items-start justify-between gap-3 p-4">
        <span className="min-w-0">
          <span className="block text-sm font-semibold text-slate-900">{spec.title}</span>
          <span className="mt-1 block text-xs leading-5 text-slate-500">{spec.description}</span>
        </span>
        <span className="shrink-0 rounded-md border border-slate-200 px-2 py-1 text-[10px] font-bold uppercase tracking-wide text-slate-500 transition group-open:bg-slate-950 group-open:text-white">Open</span>
      </summary>
      <form onSubmit={submit} className="space-y-4 border-t border-slate-100 p-4">
        {spec.fields ? <>
          <div className="grid gap-4 md:grid-cols-2">
            {spec.fields.map((field) => {
              const context = {
                datasets,
                values: fieldValues,
                selectedContext: selectionContext,
                idempotencyKey: structuredIdempotencyKey,
              };
              const options = field.options ? field.options(context) : [];
              const value = fieldValues[field.key];
              const listMaxLength = field.kind === "list" ? field.maxItemLength ?? DEFAULT_LIST_ITEM_MAX_LENGTH : undefined;
              const listEntryMetrics = listMaxLength ? getListEntryMetrics(value) : [];
              const exceededListEntries = listMaxLength ? listEntryMetrics.filter((entry) => entry.characterCount > listMaxLength) : [];
              const listHelpId = `${spec.id}-${field.key}-list-help`;
              const requiredMark = field.required ? <span className="text-rose-600"> *</span> : null;
              if (field.visibleWhen && !field.visibleWhen(context)) return null;
              if (field.kind === "summary") {
                const summaryItems = field.summary ? field.summary(context) : [];
                return <section key={field.key} className={field.wide ? "md:col-span-2" : "min-w-0"}>
                  <div className="text-xs font-semibold text-slate-700">{field.label}</div>
                  {summaryItems.length ? <div className="mt-2 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                    {summaryItems.map((item) => <div key={item.label} className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <div className="text-[10px] font-bold uppercase tracking-wide text-slate-400">{item.label}</div>
                      <div className="mt-1 break-words text-sm font-semibold text-slate-800">{item.value}</div>
                      {item.detail ? <div className="mt-1 break-words text-xs leading-5 text-slate-500">{item.detail}</div> : null}
                    </div>)}
                  </div> : <div className="mt-2 rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 py-3 text-xs text-slate-500">{field.description || "No source-declared temporal attributes were returned."}</div>}
                </section>;
              }
              if (field.kind === "milestone-updates") {
                const selected = isRecord(context.selectedContext) ? context.selectedContext : {};
                const selectedAction = isRecord(selected.action) ? selected.action : selected;
                const selectedPlan = isRecord(selectedAction.action_plan) ? selectedAction.action_plan : {};
                const milestones = Array.isArray(selectedPlan.milestones) ? selectedPlan.milestones.filter(isRecord) : [];
                const rows = Array.isArray(value) ? value.filter(isRecord) : [];
                const allowedMilestoneStatuses: Record<string, string[]> = {
                  NOT_STARTED: ["IN_PROGRESS", "BLOCKED", "DEFERRED"],
                  IN_PROGRESS: ["REPORTED_COMPLETE", "BLOCKED", "DEFERRED"],
                  BLOCKED: ["IN_PROGRESS", "DEFERRED"],
                  DEFERRED: ["IN_PROGRESS", "BLOCKED"],
                  REPORTED_COMPLETE: [],
                };
                const updateRow = (code: string, patch: Record<string, unknown>) => {
                  const current = rows.find((item) => String(item.milestone_code || "") === code);
                  const currentStatus = String(current?.status || milestones.find((item) => String(item.milestone_code || "") === code)?.status || "NOT_STARTED").toUpperCase();
                  const next = rows.filter((item) => String(item.milestone_code || "") !== code);
                  next.push({ milestone_code: code, status: currentStatus, progress_note: "", ...current, ...patch });
                  updateLocalField(field.key, next);
                };
                return <section key={field.key} className={field.wide ? "md:col-span-2 min-w-0 rounded-xl border border-slate-200 p-3" : "min-w-0 rounded-xl border border-slate-200 p-3"}>
                  <div className="text-xs font-semibold text-slate-700">{field.label}</div>
                  {field.description ? <p className="mt-1 text-[10px] leading-4 text-slate-500">{field.description}</p> : null}
                  {milestones.length === 0 ? <p className="mt-2 rounded-lg bg-slate-50 p-3 text-xs text-slate-500">Select an action to load its current plan milestones. No milestone updates will be sent unless you add a progress note.</p>
                    : <div className="mt-3 space-y-3">{milestones.map((milestone, index) => {
                      const code = String(milestone.milestone_code || "");
                      const row = rows.find((item) => String(item.milestone_code || "") === code);
                      const currentStatus = String(row?.status || milestone.status || "NOT_STARTED").toUpperCase();
                      const statusOptions = [currentStatus, ...(allowedMilestoneStatuses[currentStatus] || [])];
                      return <div key={code || index} className="grid gap-2 rounded-lg bg-slate-50 p-3 md:grid-cols-2">
                        <div className="min-w-0 md:col-span-2"><div className="text-[10px] font-bold uppercase tracking-wide text-slate-400">{formatIISLabel(code || `Milestone ${index + 1}`)}</div><div className="mt-1 text-xs font-semibold text-slate-800">{String(milestone.title || "Untitled milestone")}</div><div className="mt-0.5 text-[10px] text-slate-500">Current state: {formatIISLabel(milestone.status || "NOT_STARTED")}</div></div>
                        <label className="block text-[10px] font-semibold text-slate-600">New milestone state<select value={currentStatus} onChange={(event) => updateRow(code, { status: event.target.value })} disabled={running || selectionLoading} className="mt-1 block w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs font-normal">{statusOptions.map((status) => <option key={status} value={status}>{formatIISLabel(status)}</option>)}</select></label>
                        <label className="block text-[10px] font-semibold text-slate-600">Progress note (8–2,000 characters)<textarea value={String(row?.progress_note || "")} onChange={(event) => updateRow(code, { progress_note: event.target.value })} minLength={8} maxLength={2000} rows={2} disabled={running || selectionLoading} className="mt-1 block w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs font-normal" placeholder="Leave blank to leave this milestone unchanged." /></label>
                      </div>;
                    })}</div>}
                </section>;
              }
              if (field.kind === "checkbox") {
                return <section key={field.key} className={field.wide ? "md:col-span-2" : "min-w-0"}>
                  <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-slate-200 bg-white p-3">
                    <input type="checkbox" checked={Boolean(value)} onChange={(event) => updateLocalField(field.key, event.target.checked)} className="mt-0.5 h-4 w-4 rounded border-slate-300 text-slate-900 focus:ring-slate-500" disabled={running || selectionLoading} />
                    <span className="min-w-0"><span className="block text-sm font-semibold text-slate-800">{field.label}</span>{field.description ? <span className="mt-1 block text-xs leading-5 text-slate-500">{field.description}</span> : null}</span>
                  </label>
                </section>;
              }
              return <div key={field.key} className={ field.wide ? "md:col-span-2" : "min-w-0"}>
                {field.kind === "select" || field.kind === "multi-select" ? <SearchableRecordPicker
                  label={`${field.label}${field.required ? " *" : ""}`}
                  value={field.kind === "multi-select" ? (Array.isArray(value) ? value as string[] : []) : String(value || "")}
                  options={options}
                  onChange={(next) => void updateField(field, next)}
                  multiple={field.kind === "multi-select"}
                  placeholder={field.placeholder}
                  emptyMessage={spec.id === "submit-completion-evidence" && field.key === "actionId" ? COMPLETION_EVIDENCE_ACTION_EMPTY_MESSAGE : spec.id === "validate-completion-evidence" && field.key === "actionId" ? COMPLETION_VALIDATION_ACTION_EMPTY_MESSAGE : spec.id === "validate-completion-evidence" && field.key === "submission_id" ? COMPLETION_VALIDATION_SUBMISSION_EMPTY_MESSAGE : field.description || "No eligible records are available in this investigation."}
                  disabled={running || selectionLoading}
                /> : <label className="block text-xs font-semibold text-slate-700">
                  {field.label}{requiredMark}
                  {field.kind === "list" ? <textarea value={String(value || "")} onChange={(event) => updateLocalField(field.key, event.target.value)} rows={3} placeholder={field.placeholder || "One item per line"} aria-invalid={exceededListEntries.length > 0} aria-describedby={listHelpId} className={`mt-1.5 w-full rounded-lg border px-3 py-2.5 text-sm font-normal leading-5 outline-none focus:border-slate-500 ${exceededListEntries.length > 0 ? "border-rose-400 bg-rose-50/40" : "border-slate-200"}`} />
                    : field.kind === "textarea" ? <textarea value={String(value || "")} onChange={(event) => updateLocalField(field.key, event.target.value)} rows={4} minLength={field.minLength} maxLength={field.maxLength} placeholder={field.placeholder} className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm font-normal leading-5 outline-none focus:border-slate-500" required={field.required} />
                      : <input type={field.kind === "datetime" ? "datetime-local" : "text"} step={field.kind === "datetime" ? 60 : undefined} value={String(value || "")} onChange={(event) => updateLocalField(field.key, event.target.value)} minLength={field.kind === "datetime" ? undefined : field.minLength} maxLength={field.maxLength} placeholder={field.kind === "datetime" ? undefined : field.placeholder} className="mt-1.5 w-full cursor-pointer rounded-lg border border-slate-200 px-3 py-2.5 text-sm font-normal outline-none focus:border-slate-500" required={field.required} />}
                </label>}
                {field.kind === "list" && listMaxLength ? <div id={listHelpId} className="mt-1.5 space-y-1.5" aria-live="polite">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-slate-500">
                    <span>One entry per line. Maximum {listMaxLength} characters per entry.</span>
                    <span className="tabular-nums">{listEntryMetrics.length} non-empty {listEntryMetrics.length === 1 ? "entry" : "entries"}</span>
                  </div>
                  {listEntryMetrics.length > 0 ? <div className="flex flex-wrap gap-x-3 gap-y-1">
                    {listEntryMetrics.map((entry) => <span key={entry.lineNumber} className={`text-[10px] tabular-nums ${entry.characterCount > listMaxLength ? "font-semibold text-rose-700" : "text-slate-500"}`}>Line {entry.lineNumber}: {entry.characterCount}/{listMaxLength}</span>)}
                  </div> : null}
                  {exceededListEntries.length > 0 ? <p role="alert" className="text-[10px] leading-4 text-rose-700">{exceededListEntries.map((entry) => `Line ${entry.lineNumber}`).join(", ")} exceed the {listMaxLength}-character limit. Shorten each affected entry. TTL preserves your text and will not truncate or omit it automatically.</p> : <p className="text-[10px] leading-4 text-slate-400">Blank lines are ignored. Each non-empty line is submitted as a separate entry.</p>}
                </div> : null}
                {field.description && field.kind !== "select" && field.kind !== "multi-select" ? <p className="mt-1.5 text-[10px] leading-4 text-slate-500">{field.description}</p> : null}
                {field.kind === "select" || field.kind === "multi-select" ? <>{field.description ? <p className="mt-1.5 text-[10px] leading-4 text-slate-500">{field.description}</p> : null}{field.required && options.length === 0 ? <p className="mt-1 text-[10px] leading-4 text-amber-700">{spec.id === "submit-completion-evidence" && field.key === "actionId" ? "Available after the designated action owner reports the action Completed. Authorization and lifecycle checks still apply." : spec.id === "validate-completion-evidence" && field.key === "actionId" ? "An action must be Completed and have a completion-evidence submission awaiting independent validation. Reviewer separation-of-duties checks still apply." : spec.id === "validate-completion-evidence" && field.key === "submission_id" ? "Select an eligible corrective action first. Its completion history supplies only submissions without an existing validation decision." : "No authorized records are currently available for this selector."}</p> : null}</> : null}
              </div>;
            })}
          </div>
          {spec.id === "create-workpaper" ? (() => {
            const procedureCode = String(fieldValues.methodology_procedure_code || "");
            const planning = isRecord(datasets.planning) ? datasets.planning : {};
            const currentPlan = isRecord(planning.current_approved_workplan) ? planning.current_approved_workplan : null;
            const procedures = currentPlan && Array.isArray(currentPlan.methodology_procedures) ? currentPlan.methodology_procedures : [];
            const procedure = procedures.find((item) => isRecord(item) && String(item.procedure_code || "") === procedureCode);
            const workplanVersion = currentPlan ? Number(currentPlan.version_number) : NaN;
            if (!isRecord(procedure) || !Number.isInteger(workplanVersion) || workplanVersion < 1) {
              return <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50/70 p-3 text-xs leading-5 text-slate-500">Methodology name and version will be resolved from the exact procedure selected in the current approved workplan. If no approved procedure is available, workpaper creation remains unavailable until the approved plan is corrected.</div>;
            }
            return <div className="rounded-xl border border-sky-200 bg-sky-50/60 p-4">
              <div className="text-[10px] font-bold uppercase tracking-[0.12em] text-sky-800">TTL-resolved methodology provenance</div>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <div><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Methodology name</div><div className="mt-1 text-sm font-semibold text-slate-900">{String(procedure.title || "—")}</div></div>
                <div><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Methodology version reference</div><div className="mt-1 text-sm font-semibold text-slate-900">Approved workplan v{workplanVersion} · {String(procedure.procedure_code || "")}</div></div>
                <div className="sm:col-span-2"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Approved procedure method</div><div className="mt-1 whitespace-pre-wrap break-words text-xs leading-5 text-slate-700">{String(procedure.method || "—")}</div></div>
                <div className="sm:col-span-2"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Approved derived output types</div><div className="mt-1 flex flex-wrap gap-1.5">{Array.isArray(procedure.supported_artifact_types) && procedure.supported_artifact_types.length ? procedure.supported_artifact_types.map((code) => <span key={String(code)} className="rounded-full border border-sky-200 bg-white px-2 py-1 text-[10px] font-medium text-sky-900">{DERIVED_ARTIFACT_TYPE_OPTIONS.find((item) => item.value === String(code))?.label || formatIISLabel(String(code))}</span>) : <span className="text-xs text-slate-500">No Derived Artifact output types declared for this procedure.</span>}</div></div>
              </div>
              <p className="mt-3 border-t border-sky-200 pt-2 text-[10px] leading-4 text-slate-500">TTL stores the exact approved workplan version and procedure code as the methodology version reference. This is a governed procedure revision, not a software release number.</p>
            </div>;
          })() : null}
          {selectionLoading ? <div role="status" className="rounded-lg bg-slate-50 p-3 text-xs text-slate-500">Loading the selected workpaper&apos;s governed references…</div> : null}
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-[11px] leading-5 text-slate-600">
            TTL assembles structured arrays, canonical record references, claim snapshot identity (when linked), and idempotency data. The server independently validates every selected record against the current case, approved scope and workplan.
          </div>
        </> : <>
          {(spec.pathFields || []).length > 0 && <div className="grid gap-3 sm:grid-cols-2">
            {(spec.pathFields || []).map((field) => <label key={field.key} className="block text-xs font-semibold text-slate-700">
              {field.label}
              <input value={genericIds[field.key] || ""} onChange={(event) => setGenericIds((current) => ({ ...current, [field.key]: event.target.value }))} placeholder={field.placeholder || `Enter ${field.label.toLowerCase()}`} className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm font-normal outline-none focus:border-slate-500" required />
            </label>)}
          </div>}
          {spec.body !== false && structuredFields && <div className="grid gap-3 sm:grid-cols-2">
            {structuredFields.map((field) => <label key={field.key} className="block text-xs font-semibold text-slate-700">
              <span className="flex items-center gap-2">{humanFieldLabel(field.key)}{field.optional && <span className="font-normal text-slate-400">Optional</span>}{field.complex && <span className="font-normal text-slate-400">System data</span>}</span>
              {field.complex ? <textarea value={genericValues[field.key] || ""} onChange={(event) => setGenericValues((current) => ({ ...current, [field.key]: event.target.value }))} rows={3} spellCheck={false} placeholder={field.complexType === "array" ? "[]" : "{}"} className="mt-1.5 w-full rounded-lg border border-slate-200 bg-slate-50 p-2.5 font-mono text-[11px] font-normal leading-5 text-slate-800 outline-none focus:border-slate-500" required={!field.optional} />
                : field.boolean ? <select value={genericValues[field.key] || ""} onChange={(event) => setGenericValues((current) => ({ ...current, [field.key]: event.target.value }))} className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm font-normal" required={!field.optional}><option value="">Select</option><option value="true">Yes</option><option value="false">No</option></select>
                  : <input value={genericValues[field.key] || ""} onChange={(event) => setGenericValues((current) => ({ ...current, [field.key]: event.target.value }))} className="mt-1.5 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm font-normal outline-none focus:border-slate-500" required={!field.optional} />}
            </label>)}
          </div>}
          {spec.body !== false && !structuredFields && <div>
            <label className="block text-xs font-semibold text-slate-700">Request details</label>
            <textarea value={payloadText} onChange={(event) => setPayloadText(event.target.value)} rows={6} spellCheck={false} className="mt-2 w-full rounded-lg border border-slate-200 bg-slate-50 p-3 font-mono text-[11px] leading-5 text-slate-800 outline-none focus:border-slate-500" aria-label={`${spec.title} request details`} />
          </div>}
        </>}
        {error && <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs leading-5 text-rose-800">{error}</div>}
        <div className="flex flex-wrap items-center gap-2">
          <IISActionButton type="submit" pending={running} pendingLabel="Executing operation…" disabled={selectionLoading || hasListItemLengthErrors} className="rounded-lg bg-slate-950 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">{spec.fields ? "Continue" : "Execute operation"}</IISActionButton>
          {hasListItemLengthErrors ? <span role="status" className="text-[10px] font-medium text-rose-700">Shorten each over-limit list entry before continuing. Your text has not been removed.</span> : <span className="text-[10px] text-slate-400">Server-side case access, record scope and lifecycle checks remain authoritative.</span>}
        </div>
        {result !== undefined && <div className="space-y-2">
          <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-emerald-700">Operation recorded</div>
          <OperationResultView value={result} />
        </div>}
      </form>
    </details>
  );
}


export default function IISOperationalWorkbench({
  context,
  title,
  subtitle,
  datasets,
  operations,
  onCaseRefresh,
  fullWidthDatasets = false,
  collapsibleDatasets = false,
}: {
  context: IISCaseApiContext;
  title: string;
  subtitle: string;
  datasets: IISDatasetSpec[];
  operations: IISOperationSpec[];
  onCaseRefresh?: () => void;
  fullWidthDatasets?: boolean;
  collapsibleDatasets?: boolean;
}) {
  const [datasetValues, setDatasetValues] = useState<Record<string, unknown>>({});
  const [datasetErrors, setDatasetErrors] = useState<Record<string, string>>({});
  const [datasetLoading, setDatasetLoading] = useState<Record<string, boolean>>({});
  const [refreshVersion, setRefreshVersion] = useState(0);
  const [refreshingAll, setRefreshingAll] = useState(false);

  const reloadOne = useCallback(async (spec: IISDatasetSpec) => {
    setDatasetLoading((current) => ({ ...current, [spec.id]: true }));
    setDatasetErrors((current) => ({ ...current, [spec.id]: "" }));
    try {
      const value = await spec.load();
      setDatasetValues((current) => ({ ...current, [spec.id]: value }));
      setDatasetErrors((current) => ({ ...current, [spec.id]: "" }));
    } catch (loadError) {
      setDatasetErrors((current) => ({ ...current, [spec.id]: loadError instanceof Error ? loadError.message : "The case record could not be loaded." }));
    } finally {
      setDatasetLoading((current) => ({ ...current, [spec.id]: false }));
    }
  }, []);

  const reloadAll = useCallback(async () => {
    setRefreshingAll(true);
    try {
      await Promise.all(datasets.map((spec) => reloadOne(spec)));
    } finally {
      setRefreshingAll(false);
    }
  }, [datasets, reloadOne]);

  useEffect(() => {
    void reloadAll();
  }, [reloadAll, refreshVersion, context.workspaceId, context.investigationId, context.accessPurpose]);

  const operationCompleted = () => {
    setRefreshVersion((value) => value + 1);
    onCaseRefresh?.();
  };

  const visibleDatasets = datasets.filter((spec) => spec.visible !== false);
  const lookupErrors = datasets.filter((spec) => spec.visible === false && datasetErrors[spec.id]);
  const groupedOperations = useMemo(() => {
    const groups: Array<{ name: string; items: IISOperationSpec[] }> = [];
    for (const spec of operations) {
      const groupName = spec.group || "Other governed operations";
      const existing = groups.find((item) => item.name === groupName);
      if (existing) existing.items.push(spec);
      else groups.push({ name: groupName, items: [spec] });
    }
    return groups;
  }, [operations]);

  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400">Institutional Investigation Centre</div>
        <h1 className="mt-2 text-xl font-semibold tracking-tight text-slate-950">{title}</h1>
        <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">{subtitle}</p>
        <div className="mt-4 flex flex-wrap items-center gap-2 text-[10px] text-slate-500">
          <span className="rounded-full bg-slate-100 px-2.5 py-1 font-semibold">Workspace #{context.workspaceId}</span>
          <span className="rounded-full bg-slate-100 px-2.5 py-1 font-mono">{context.investigationId}</span>
          <span className="rounded-full bg-emerald-50 px-2.5 py-1 font-semibold text-emerald-800">Case access purpose supplied</span>
        </div>
      </section>

      <section className="space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div><h2 className="text-sm font-semibold text-slate-950">Case intelligence and registers</h2><p className="mt-1 text-xs text-slate-500">Live data is read from authorized case endpoints. Each register retains its own page controls and refresh.</p></div>
          <IISActionButton type="button" pending={refreshingAll} pendingLabel="Refreshing all registers…" onClick={() => void reloadAll()} className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700">Refresh all</IISActionButton>
        </div>
        <div className={fullWidthDatasets ? "space-y-3" : "grid gap-3 xl:grid-cols-2"}>
          {visibleDatasets.map((spec, index) => <DatasetPanel key={spec.id} spec={spec} value={datasetValues[spec.id]} error={datasetErrors[spec.id] || undefined} loading={Boolean(datasetLoading[spec.id])} onReload={() => void reloadOne(spec)} fullWidth={fullWidthDatasets} collapsible={collapsibleDatasets} defaultOpen={collapsibleDatasets && index === 0} />)}
        </div>
      </section>

      <section className="space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div><h2 className="text-sm font-semibold text-slate-950">Governed operations</h2><p className="mt-1 text-xs leading-5 text-slate-500">Use structured fields and case-scoped record selectors. TTL assembles the operation payload; the API and database remain authoritative for access, scope and lifecycle.</p></div>
          <IISActionButton type="button" pending={refreshingAll} pendingLabel="Refreshing registers…" onClick={() => void reloadAll()} className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700">Refresh reference lists</IISActionButton>
        </div>
        {lookupErrors.length > 0 ? <div role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">One or more authorized reference lists could not be loaded. Selectors will only show records returned by successful case-scoped endpoints; no unscoped fallback is used.</div> : null}
        <div className="space-y-4">
          {groupedOperations.map((group) => <section key={group.name} className="space-y-2">
            <h3 className="border-l-2 border-sky-600 pl-3 text-xs font-semibold text-slate-700">{group.name}</h3>
            <div className="space-y-2">
              {group.items.map((spec) => <OperationPanel key={spec.id} spec={spec} datasets={datasetValues} onCompleted={operationCompleted} />)}
            </div>
          </section>)}
        </div>
      </section>
    </div>
  );
}

export type { IISDatasetSpec, IISOperationSpec, IISOperationFieldSpec, IISSelectOption };
