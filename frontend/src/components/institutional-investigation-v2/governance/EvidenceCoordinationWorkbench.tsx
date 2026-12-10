"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import {
  formatIISDateTime,
  formatIISLabel,
  makeIISIdempotencyKey,
  type IISCaseApiContext,
  type IISRecordPayload,
  type IISRegistryCandidate,
  type IISRegistryRecordInspection,
  type IISRegistrySearchResponse,
  type IISRegistrySourceCategory,
  type IISRegistrySourceOption,
} from "@/lib/institutional-investigation-v2-api";
import {
  institutionalEvidenceConnectivityApi,
  institutionalSystemConnectivityApi,
  isApiError,
  type InstitutionalProfile,
  type InstitutionalSystemConnection,
} from "@/lib/api";
import { institutionalInvestigationV2Api as api } from "@/lib/institutional-investigation-v2-api";
import IISActionButton from "../shared/IISActionButton";
import { DERIVED_ARTIFACT_TYPE_OPTIONS } from "../shared/derivedArtifactTypes";

type RecordRow = IISRecordPayload;
const LINKED_EVIDENCE_PAGE_SIZE = 4;
const MAX_DERIVED_ARTIFACT_INPUT_LINKS = 100;
type EvidenceMatrix = {
  requirements?: RecordRow[];
  evidence_links?: RecordRow[];
  acquisition_requests?: RecordRow[];
  active_acquisition_requests?: RecordRow[];
  acquisition_summary?: Record<string, number>;
  preservation_records?: RecordRow[];
  derived_artifact_requests?: RecordRow[];
};
type EvidenceContext = {
  current_mandate_version?: number;
  current_scope_version?: number;
  current_workplan_version?: number | null;
  claim_id?: number | null;
  approved_scope?: Record<string, unknown>;
  questions?: RecordRow[];
  hypotheses?: RecordRow[];
};
type DerivedArtifactProducerOption = {
  assignment_id: string;
  producer_name: string;
  role: string;
  clearance_level: string;
  membership_version: number;
  producer_version: string;
};
type DerivedArtifactMethodology = {
  methodology_name: string;
  methodology_version: string;
  procedure_code?: string;
  supported_artifact_type?: string;
  workpaper_id: string;
  workpaper_hash: string;
  workplan_id: string;
  workplan_version: number;
  workplan_hash: string;
};
type DerivedArtifactMethodologyResolution = {
  status: string;
  message: string;
};
type DerivedArtifactRegistrationContext = {
  investigation_id: string;
  input_evidence_link_ids: string[];
  artifact_type?: string | null;
  producers: DerivedArtifactProducerOption[];
  methodology: DerivedArtifactMethodology | null;
  methodology_resolution: DerivedArtifactMethodologyResolution;
};
type DerivedArtifactApprovalAccessContext = {
  investigation_id: string;
  can_manage_derived_evidence: boolean;
  can_request_approval: boolean;
  can_approve_derived_evidence: boolean;
  approval_access_status: "NOT_ELIGIBLE" | "REQUEST_REQUIRED" | "PENDING_APPROVAL" | "INVESTIGATION_GRANTED" | "WORKSPACE_GRANTED" | string;
  pending_grant_id: number | null;
};
type RegistryCandidate = IISRegistryCandidate;
type StepKey = "requirements" | "registry" | "acquisition" | "preservation" | "derived";

const EMPTY_RECORD_ROWS: RecordRow[] = [];

const IEC_LIMITATION_LABELS: Record<string, string> = {
  INSTITUTIONAL_SOURCE_RESULT_PARTIAL_OR_PAGINATION_INCOMPLETE:
    "The institutional source result is partial or pagination is incomplete.",
  SOURCE_CURSOR_REMAINS_FOR_SUBSEQUENT_BOUNDED_PAGE:
    "More source records remain for the next bounded page.",
};

function formatIECLimitation(value: string): string {
  const normalized = value.trim();
  if (!normalized) return "Not recorded";
  const canonicalCode = normalized.toUpperCase();
  const knownLabel = IEC_LIMITATION_LABELS[canonicalCode];
  if (knownLabel) return knownLabel;
  if (/^[A-Z0-9]+(?:_[A-Z0-9]+)+$/.test(normalized)) return formatIISLabel(normalized);
  return normalized;
}

const inputClass = "w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 shadow-sm outline-none transition focus:border-slate-500 focus:ring-2 focus:ring-slate-200";
const labelClass = "mb-1.5 block text-xs font-semibold text-slate-700";
const buttonClass = "inline-flex items-center justify-center rounded-lg bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white shadow-sm transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-45";
const secondaryButtonClass = "inline-flex items-center justify-center rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-45";

function textValue(record: RecordRow | undefined, key: string, fallback = ""): string {
  const value = record?.[key];
  return typeof value === "string" || typeof value === "number" ? String(value) : fallback;
}

function arrayValue(record: RecordRow | undefined, key: string): string[] {
  const value = record?.[key];
  if (Array.isArray(value)) return value.map((item) => String(item)).filter(Boolean);
  if (typeof value === "string" && value.trim()) {
    try {
      const parsed: unknown = JSON.parse(value);
      return Array.isArray(parsed) ? parsed.map((item) => String(item)).filter(Boolean) : [];
    } catch {
      return [];
    }
  }
  return [];
}

function objectValue(record: RecordRow | undefined, key: string): Record<string, unknown> {
  const value = record?.[key];
  if (value && typeof value === "object" && !Array.isArray(value)) return value as Record<string, unknown>;
  if (typeof value === "string" && value.trim()) {
    try {
      const parsed: unknown = JSON.parse(value);
      return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed as Record<string, unknown> : {};
    } catch {
      return {};
    }
  }
  return {};
}

function splitLines(value: string): string[] {
  return value.split(/[\n,]/).map((item) => item.trim()).filter(Boolean);
}

// Keep technical codes canonical in API payloads while presenting natural-language
// examples and labels in the interface.
function toCanonicalEnumToken(value: string): string {
  return value.trim().replace(/[\s-]+/g, "_").toUpperCase();
}

function toCanonicalFieldToken(value: string): string {
  return value.trim().replace(/[\s-]+/g, "_").toLowerCase();
}

function shortId(value: string): string {
  return value.length > 33 ? `${value.slice(0, 18)}…${value.slice(-9)}` : value;
}

function safeClassification(value: string): "INTERNAL" | "CONFIDENTIAL" | "RESTRICTED" {
  const normalized = value.trim().toUpperCase();
  if (normalized === "INTERNAL") return "INTERNAL";
  if (normalized === "CONFIDENTIAL") return "CONFIDENTIAL";
  return "RESTRICTED";
}

function localDateTimeToIso(value: string): string | undefined {
  if (!value) return undefined;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) throw new Error("Enter a valid transfer date and time.");
  return parsed.toISOString();
}

function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return <label className="block min-w-0"><span className={labelClass}>{label}</span>{children}{hint ? <span className="mt-1 block text-[11px] leading-5 text-slate-500">{hint}</span> : null}</label>;
}

function TextInput(props: { label: string; value: string; onChange: (value: string) => void; required?: boolean; placeholder?: string; type?: string; hint?: string; min?: string; max?: string; step?: string }) {
  return <Field label={props.label} hint={props.hint}><input className={inputClass} type={props.type || "text"} value={props.value} onChange={(event) => props.onChange(event.target.value)} required={props.required} placeholder={props.placeholder} min={props.min} max={props.max} step={props.step} /></Field>;
}

function TextArea({ label, value, onChange, required, rows = 3, hint, placeholder }: { label: string; value: string; onChange: (value: string) => void; required?: boolean; rows?: number; hint?: string; placeholder?: string }) {
  return <Field label={label} hint={hint}><textarea className={inputClass} rows={rows} value={value} onChange={(event) => onChange(event.target.value)} required={required} placeholder={placeholder} /></Field>;
}

function SelectField({ label, value, onChange, options, required, hint, disabled }: { label: string; value: string; onChange: (value: string) => void; options: Array<{ value: string; label: string }>; required?: boolean; hint?: string; disabled?: boolean }) {
  return <Field label={label} hint={hint}><select className={inputClass} value={value} onChange={(event) => onChange(event.target.value)} required={required} disabled={disabled}><option value="">Select…</option>{options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></Field>;
}

function EvidenceInputSelector({
  links,
  value,
  onChange,
}: {
  links: RecordRow[];
  value: string[];
  onChange: (nextValue: string[]) => void;
}) {
  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState("ALL");
  const [selectorFeedback, setSelectorFeedback] = useState("");

  const evidenceTypes = useMemo(() => {
    const uniqueTypes = Array.from(new Set(
      links.map((item) => textValue(item, "evidence_type").trim()).filter(Boolean),
    ));
    return uniqueTypes.sort((left, right) => formatIISLabel(left).localeCompare(formatIISLabel(right)));
  }, [links]);

  const filteredLinks = useMemo(() => {
    const normalizedQuery = query.trim().toLocaleLowerCase();
    return links.filter((item) => {
      const evidenceType = textValue(item, "evidence_type");
      if (typeFilter !== "ALL" && evidenceType !== typeFilter) return false;
      if (!normalizedQuery) return true;
      const searchable = [
        evidenceType,
        textValue(item, "canonical_evidence_id"),
        textValue(item, "evidence_link_id"),
        textValue(item, "relationship_type"),
        textValue(item, "registry_lifecycle") || textValue(item, "lifecycle"),
      ].join(" ").toLocaleLowerCase();
      return searchable.includes(normalizedQuery);
    });
  }, [links, query, typeFilter]);

  const linksById = useMemo(() => new Map(
    links.map((item) => [textValue(item, "evidence_link_id"), item] as const),
  ), [links]);
  const selectedLinks = value
    .map((linkId) => linksById.get(linkId))
    .filter((item): item is RecordRow => Boolean(item));

  const updateSelection = (linkId: string, checked: boolean) => {
    if (!linkId) return;
    if (checked && !value.includes(linkId) && value.length >= MAX_DERIVED_ARTIFACT_INPUT_LINKS) {
      setSelectorFeedback(`A derived-artifact request supports a maximum of ${MAX_DERIVED_ARTIFACT_INPUT_LINKS} input evidence links.`);
      return;
    }
    onChange(checked
      ? (value.includes(linkId) ? value : [...value, linkId])
      : value.filter((selectedId) => selectedId !== linkId));
    setSelectorFeedback("");
  };

  const selectVisible = () => {
    const next = new Set(value);
    filteredLinks.forEach((item) => {
      const linkId = textValue(item, "evidence_link_id");
      if (linkId && textValue(item, "canonical_evidence_id") && next.size < MAX_DERIVED_ARTIFACT_INPUT_LINKS) next.add(linkId);
    });
    onChange(Array.from(next));
    setSelectorFeedback(next.size >= MAX_DERIVED_ARTIFACT_INPUT_LINKS
      ? `The ${MAX_DERIVED_ARTIFACT_INPUT_LINKS}-link request limit has been reached.`
      : "");
  };

  const copyCanonicalId = async (canonicalId: string) => {
    if (!canonicalId) return;
    try {
      if (!navigator.clipboard?.writeText) throw new Error("Clipboard access is unavailable.");
      await navigator.clipboard.writeText(canonicalId);
      setSelectorFeedback("Canonical Evidence ID copied.");
    } catch {
      setSelectorFeedback("Clipboard access is unavailable. Select the full identifier to copy it manually.");
    }
  };

  return (
    <fieldset className="min-w-0 space-y-3">
      <legend className="mb-1.5 flex w-full flex-wrap items-center justify-between gap-2 text-xs font-semibold text-slate-700">
        <span>Input evidence links</span>
        <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] font-semibold tabular-nums text-slate-700">
          {value.length} / {MAX_DERIVED_ARTIFACT_INPUT_LINKS} selected · {links.length} available
        </span>
      </legend>
      <p className="-mt-2 text-[11px] leading-5 text-slate-500">
        Select evidence already linked to this investigation. Full Canonical Evidence IDs are shown below; each selection retains its IIS evidence-link identity for submission. A request can include up to {MAX_DERIVED_ARTIFACT_INPUT_LINKS} input links.
      </p>

      <div className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(180px,0.42fr)]">
        <label className="block min-w-0">
          <span className="mb-1 block text-[10px] font-semibold uppercase tracking-wide text-slate-500">Search evidence</span>
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search full evidence ID, type or link reference"
            aria-label="Search evidence by canonical ID, evidence type or investigation link reference"
            className={inputClass}
          />
        </label>
        <label className="block min-w-0">
          <span className="mb-1 block text-[10px] font-semibold uppercase tracking-wide text-slate-500">Evidence type</span>
          <select className={inputClass} value={typeFilter} onChange={(event) => setTypeFilter(event.target.value)} aria-label="Filter evidence by type">
            <option value="ALL">All evidence types ({links.length})</option>
            {evidenceTypes.map((evidenceType) => (
              <option key={evidenceType} value={evidenceType}>
                {formatIISLabel(evidenceType)} ({links.filter((item) => textValue(item, "evidence_type") === evidenceType).length})
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-[10px] tabular-nums text-slate-500">Showing {filteredLinks.length} of {links.length} evidence links</span>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={selectVisible} disabled={!filteredLinks.length} className={secondaryButtonClass}>Select visible</button>
          <button type="button" onClick={() => { onChange([]); setSelectorFeedback(""); }} disabled={!value.length} className={secondaryButtonClass}>Clear selection</button>
        </div>
      </div>

      <div className="max-h-80 space-y-2 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50/70 p-2" role="group" aria-label="Available investigation evidence links">
        {filteredLinks.length ? filteredLinks.map((item, index) => {
          const linkId = textValue(item, "evidence_link_id");
          const canonicalId = textValue(item, "canonical_evidence_id");
          const evidenceType = textValue(item, "evidence_type") || "Evidence record";
          const version = textValue(item, "evidence_version");
          const lifecycle = textValue(item, "registry_lifecycle") || textValue(item, "lifecycle");
          const relationship = textValue(item, "relationship_type");
          const selected = Boolean(linkId && value.includes(linkId));
          const selectable = Boolean(linkId && canonicalId);
          return (
            <article key={linkId || `${canonicalId || "missing-id"}-${index}`} className={`min-w-0 rounded-lg border bg-white p-3 shadow-sm transition ${selected ? "border-slate-900 ring-1 ring-slate-900/10" : "border-slate-200 hover:border-slate-300"}`}>
              <div className="flex min-w-0 items-start gap-3">
                <input
                  type="checkbox"
                  checked={selected}
                  disabled={!selectable}
                  onChange={(event) => updateSelection(linkId, event.target.checked)}
                  aria-label={`Select ${formatIISLabel(evidenceType)} evidence ${canonicalId || "with unavailable canonical ID"}`}
                  className="mt-1 h-4 w-4 shrink-0 rounded border-slate-300 text-slate-950 focus:ring-slate-500 disabled:cursor-not-allowed"
                />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h4 className="text-xs font-bold text-slate-900">{formatIISLabel(evidenceType)}</h4>
                    {lifecycle ? <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[9px] font-semibold text-slate-600">{formatIISLabel(lifecycle)}</span> : null}
                    {selected ? <span className="rounded-full bg-slate-900 px-2 py-0.5 text-[9px] font-semibold text-white">Selected</span> : null}
                  </div>
                  <p className="mt-2 text-[9px] font-semibold uppercase tracking-wide text-slate-500">Canonical Evidence ID</p>
                  <p className="mt-0.5 break-all font-mono text-[11px] leading-5 text-slate-800" title={canonicalId || "Canonical Evidence ID unavailable"}>
                    {canonicalId || "Canonical Evidence ID unavailable"}
                  </p>
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-[10px] text-slate-500">
                    {version ? <span className="rounded-md bg-slate-100 px-2 py-1">Evidence version {version}</span> : <span className="rounded-md bg-slate-100 px-2 py-1">Evidence version not supplied</span>}
                    {relationship ? <span className="rounded-md bg-slate-100 px-2 py-1">Relationship: {formatIISLabel(relationship)}</span> : null}
                  </div>
                  <p className="mt-2 break-all font-mono text-[9px] leading-4 text-slate-400" title={linkId}>
                    IIS evidence-link reference: {linkId || "Unavailable; record cannot be selected"}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => void copyCanonicalId(canonicalId)}
                  disabled={!canonicalId}
                  className="shrink-0 rounded-md border border-slate-300 bg-white px-2 py-1.5 text-[10px] font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
                  aria-label={`Copy full Canonical Evidence ID ${canonicalId}`}
                >
                  Copy ID
                </button>
              </div>
            </article>
          );
        }) : (
          <div className="rounded-lg border border-dashed border-slate-300 bg-white px-3 py-8 text-center text-xs text-slate-500">
            No evidence links match this search and filter.
          </div>
        )}
      </div>
      <p className="min-h-4 text-[10px] text-slate-500" role="status" aria-live="polite">{selectorFeedback}</p>

      <section className="rounded-lg border border-slate-200 bg-white p-3" aria-label="Selected input evidence summary">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-xs font-bold text-slate-800">Selected input evidence</h4>
          <span className="text-[10px] font-semibold tabular-nums text-slate-500">{value.length} selected</span>
        </div>
        {selectedLinks.length ? (
          <div className="mt-2 max-h-44 space-y-2 overflow-y-auto">
            {selectedLinks.map((item) => {
              const linkId = textValue(item, "evidence_link_id");
              const canonicalId = textValue(item, "canonical_evidence_id");
              return (
                <div key={linkId} className="flex min-w-0 items-start justify-between gap-3 rounded-md bg-slate-50 px-2.5 py-2">
                  <div className="min-w-0 flex-1">
                    <p className="text-[10px] font-semibold text-slate-700">{formatIISLabel(textValue(item, "evidence_type") || "Evidence record")}</p>
                    <p className="mt-0.5 break-all font-mono text-[10px] leading-4 text-slate-700">{canonicalId}</p>
                  </div>
                  <button type="button" onClick={() => updateSelection(linkId, false)} className="shrink-0 rounded-md px-2 py-1 text-[10px] font-semibold text-slate-600 hover:bg-white hover:text-slate-950" aria-label={`Remove ${canonicalId} from selected input evidence`}>
                    Remove
                  </button>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="mt-2 rounded-md bg-slate-50 px-3 py-3 text-[11px] text-slate-500">No input evidence selected. Choose one or more evidence links above.</p>
        )}
        {selectedLinks.length !== value.length ? <p className="mt-2 text-[10px] text-amber-700">One or more selected IIS link references are not present in the currently loaded evidence register. Refresh the registers before submitting.</p> : null}
      </section>
    </fieldset>
  );
}

function FormPanel({ title, description, children, onSubmit, submitLabel, pending, disabled, note }: { title: string; description: string; children: ReactNode; onSubmit: (event: FormEvent<HTMLFormElement>) => void; submitLabel: string; pending: boolean; disabled?: boolean; note?: string }) {
  return <form onSubmit={onSubmit} className="space-y-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
    <div><h3 className="text-sm font-bold text-slate-900">{title}</h3><p className="mt-1 text-xs leading-5 text-slate-500">{description}</p></div>
    {children}
    {note ? <p className="rounded-lg bg-slate-50 px-3 py-2 text-[11px] leading-5 text-slate-600">{note}</p> : null}
    <div className="flex justify-end"><IISActionButton type="submit" pending={pending} pendingLabel="Submitting..." disabled={disabled} className={buttonClass}>{submitLabel}</IISActionButton></div>
  </form>;
}

function RegisterCard({ title, status, children, reference }: { title: string; status?: string; children?: ReactNode; reference?: string }) {
  return <article className="rounded-lg border border-slate-200 bg-white p-3">
    <div className="flex flex-wrap items-start justify-between gap-2"><div className="min-w-0"><h4 className="break-words text-xs font-bold text-slate-900">{title || "Untitled record"}</h4>{reference ? <p className="mt-1 break-all font-mono text-[10px] text-slate-400">{reference}</p> : null}</div>{status ? <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[9px] font-bold uppercase tracking-wide text-slate-600">{formatIISLabel(status)}</span> : null}</div>
    {children ? <div className="mt-2 space-y-1 text-[11px] leading-5 text-slate-600">{children}</div> : null}
  </article>;
}

function RecordList({ title, records, render }: { title: string; records: RecordRow[]; render: (record: RecordRow) => ReactNode }) {
  return <div className="space-y-2"><div className="flex items-center justify-between"><h3 className="text-[11px] font-bold uppercase tracking-[0.12em] text-slate-500">{title}</h3><span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold tabular-nums text-slate-600">{records.length}</span></div>{records.length ? <div className="grid gap-2 md:grid-cols-2">{records.map((record, index) => <div key={`${textValue(record, "evidence_requirement_id", textValue(record, "evidence_link_id", textValue(record, "acquisition_request_id", textValue(record, "preservation_record_id", textValue(record, "derived_request_id", String(index))))))}`}>{render(record)}</div>)}</div> : <div className="rounded-lg border border-dashed border-slate-200 px-3 py-5 text-center text-xs text-slate-500">No {title.toLowerCase()} recorded for this investigation.</div>}</div>;
}

function RegistryPicker({
  context,
  label,
  multiple = false,
  evidenceType,
  excludeEvidenceType,
  selected,
  onChange,
  hint,
  requirementId,
}: {
  context: IISCaseApiContext;
  label: string;
  multiple?: boolean;
  evidenceType?: string;
  excludeEvidenceType?: string;
  selected: RegistryCandidate[];
  onChange: (records: RegistryCandidate[]) => void;
  hint?: string;
  requirementId?: string;
}) {
  const [query, setQuery] = useState("");
  const [sourceCategory, setSourceCategory] = useState<IISRegistrySourceCategory>("ALL");
  const [parentOptions, setParentOptions] = useState<IISRegistrySourceOption[]>([]);
  const [parentSourceRef, setParentSourceRef] = useState("");
  const [sourcesLoading, setSourcesLoading] = useState(false);
  const [sourcesError, setSourcesError] = useState("");
  const [results, setResults] = useState<RegistryCandidate[]>([]);
  const [pagination, setPagination] = useState<IISRegistrySearchResponse["pagination"] | null>(null);
  const [pageNumber, setPageNumber] = useState(1);
  const [loading, setLoading] = useState(false);
  const [searchState, setSearchState] = useState<"IDLE" | "SUCCESS" | "NO_MATCHES">("IDLE");
  const [error, setError] = useState("");
  const [exactIdStatus, setExactIdStatus] = useState<string | null>(null);
  const [exactIdMessage, setExactIdMessage] = useState("");
  const [inspectTarget, setInspectTarget] = useState<RegistryCandidate | null>(null);
  const [inspectRecord, setInspectRecord] = useState<IISRegistryRecordInspection | null>(null);
  const [inspectLoading, setInspectLoading] = useState(false);
  const [inspectError, setInspectError] = useState("");
  const searchRequestSequence = useRef(0);
  const searchAbortController = useRef<AbortController | null>(null);

  const cancelRegistrySearch = useCallback(() => {
    searchRequestSequence.current += 1;
    searchAbortController.current?.abort();
    searchAbortController.current = null;
    setLoading(false);
  }, []);

  useEffect(() => {
    cancelRegistrySearch();
    let active = true;
    setParentOptions([]);
    setParentSourceRef("");
    setSourcesError("");
    setSourcesLoading(false);
    setResults([]);
    setPagination(null);
    setPageNumber(1);
    setSearchState("IDLE");
    setExactIdStatus(null);
    if (sourceCategory === "ALL") return () => { active = false; };
    setSourcesLoading(true);
    api.listCaseEvidenceRegistrySources(context, sourceCategory)
      .then((response) => {
        if (active) setParentOptions(response.parents || []);
      })
      .catch((sourceError) => {
        if (active) setSourcesError(sourceError instanceof Error ? sourceError.message : "Unable to load Registry parent sources.");
      })
      .finally(() => { if (active) setSourcesLoading(false); });
    return () => { active = false; };
  }, [context, sourceCategory, cancelRegistrySearch]);

  // Cursor tokens are bound to the investigation requirement and search
  // filters. Discard an old page token immediately when that context changes.
  // The selected canonical records are intentionally preserved across pages.
  useEffect(() => {
    cancelRegistrySearch();
    setResults([]);
    setPagination(null);
    setPageNumber(1);
    setSearchState("IDLE");
    setExactIdStatus(null);
    setExactIdMessage("");
    setError("");
  }, [requirementId, evidenceType, excludeEvidenceType, context.workspaceId, context.investigationId, cancelRegistrySearch]);

  useEffect(() => () => {
    searchRequestSequence.current += 1;
    searchAbortController.current?.abort();
    searchAbortController.current = null;
  }, []);

  const search = async (navigation: "first" | "next" | "previous" = "first") => {
    const normalized = query.trim();
    if (normalized.length === 1 || normalized.length > 120) {
      setError("Use at least two characters to search.");
      return;
    }
    if (!normalized && sourceCategory === "ALL" && !parentSourceRef) {
      setError("Enter a search term, or choose a source category and parent source first.");
      return;
    }

    const cursor = navigation === "next"
      ? pagination?.next_cursor || undefined
      : navigation === "previous"
        ? pagination?.previous_cursor || undefined
        : undefined;

    if (navigation !== "first" && !cursor) return;

    searchAbortController.current?.abort();
    const controller = new AbortController();
    searchAbortController.current = controller;
    const requestSequence = ++searchRequestSequence.current;
    setLoading(true);
    setError("");
    setExactIdMessage("");
    try {
      const response = await api.searchCaseEvidenceRegistry(context, normalized, {
        evidenceType,
        excludeEvidenceType,
        sourceCategory,
        parentSourceRef: parentSourceRef || undefined,
        requirementId,
        limit: 25,
        cursor,
        direction: navigation === "previous" ? "previous" : "next",
        signal: controller.signal,
      });
      if (requestSequence !== searchRequestSequence.current) return;
      setResults(response.records || []);
      setPagination(response.pagination || null);
      setPageNumber((current) => navigation === "first"
        ? 1
        : navigation === "next"
          ? current + 1
          : Math.max(1, current - 1));
      setSearchState(response.search_status || ((response.records || []).length ? "SUCCESS" : "NO_MATCHES"));
      setExactIdStatus(response.exact_id_status || null);
      setExactIdMessage(response.exact_id_message || "");
    } catch (searchError) {
      if (requestSequence !== searchRequestSequence.current) return;
      if (searchError instanceof Error && searchError.name === "AbortError") return;
      setError(searchError instanceof Error ? searchError.message : "Evidence Registry search failed.");
      setSearchState("IDLE");
      if (navigation === "first") { setResults([]); setPagination(null); setPageNumber(1); }
    } finally {
      if (requestSequence === searchRequestSequence.current) {
        setLoading(false);
        if (searchAbortController.current === controller) searchAbortController.current = null;
      }
    }
  };

  const toggle = (record: RegistryCandidate) => {
    if (record.can_select === false) return;
    const exists = selected.some((item) => item.canonical_evidence_id === record.canonical_evidence_id);
    if (multiple) onChange(exists ? selected.filter((item) => item.canonical_evidence_id !== record.canonical_evidence_id) : [...selected, record]);
    else onChange(exists ? [] : [record]);
  };

  const inspect = async (record: RegistryCandidate) => {
    setInspectTarget(record);
    setInspectRecord(null);
    setInspectError("");
    setInspectLoading(true);
    try {
      const detail = await api.inspectCaseEvidenceRegistryRecord(context, record.canonical_evidence_id);
      setInspectRecord(detail);
    } catch (inspectError) {
      setInspectError(inspectError instanceof Error ? inspectError.message : "The canonical Registry record could not be inspected.");
    } finally { setInspectLoading(false); }
  };

  const detailProvider = inspectRecord?.provider && typeof inspectRecord.provider === "object" ? inspectRecord.provider : {};
  const detailMetadata = inspectRecord?.metadata && typeof inspectRecord.metadata === "object" ? inspectRecord.metadata : {};
  const detailCanonical = inspectRecord?.canonical_payload && typeof inspectRecord.canonical_payload === "object" ? inspectRecord.canonical_payload : {};
  const detailProvenance = inspectRecord?.provenance_payload && typeof inspectRecord.provenance_payload === "object" ? inspectRecord.provenance_payload : {};
  const detailValue = (source: Record<string, unknown>, keys: string[]) => {
    for (const key of keys) {
      const value = source[key];
      if (typeof value === "string" || typeof value === "number") return String(value);
    }
    return "";
  };
  const sourceCategoryOptions: Array<{ value: IISRegistrySourceCategory; label: string; description: string }> = [
    { value: "BROKER_ACCOUNTS", label: "Broker Accounts", description: "Account-level evidence" },
    { value: "BROKER_REPORTS", label: "Broker Reports", description: "Provider reporting artifacts" },
    { value: "IEC", label: "IEC", description: "Institutional source connections" },
    { value: "ALL", label: "All Registered Evidence", description: "Search the unified canonical Registry" },
  ];

  return <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50/60 p-3">
    <div><h4 className="text-xs font-bold text-slate-800">{label}</h4>{hint ? <p className="mt-1 text-[11px] leading-5 text-slate-500">{hint}</p> : null}</div>
    <div className="grid grid-cols-2 gap-2 lg:grid-cols-4" role="group" aria-label="Evidence source category">
      {sourceCategoryOptions.map((option) => <button key={option.value} type="button" onClick={() => { cancelRegistrySearch(); setSourceCategory(option.value); setQuery(""); setPageNumber(1); }} className={`rounded-lg border px-2.5 py-2 text-left transition ${sourceCategory === option.value ? "border-slate-950 bg-slate-950 text-white" : "border-slate-200 bg-white text-slate-700 hover:border-slate-400"}`}>
        <span className="block text-[11px] font-bold">{option.label}</span>
        <span className={`mt-0.5 block text-[10px] ${sourceCategory === option.value ? "text-slate-300" : "text-slate-500"}`}>{option.description}</span>
      </button>)}
    </div>
    {sourceCategory !== "ALL" ? <div className="space-y-1">
      <label className="block text-[11px] font-semibold text-slate-700" htmlFor={`registry-parent-${label.replace(/[^a-z0-9]/gi, "-")}`}>Parent source</label>
      <select id={`registry-parent-${label.replace(/[^a-z0-9]/gi, "-")}`} className={inputClass} value={parentSourceRef} onChange={(event) => { cancelRegistrySearch(); setParentSourceRef(event.target.value); setResults([]); setPagination(null); setPageNumber(1); setSearchState("IDLE"); setExactIdStatus(null); setExactIdMessage(""); setError(""); }} disabled={sourcesLoading || !parentOptions.length}>
        <option value="">{sourcesLoading ? "Loading parent sources…" : parentOptions.length ? "All eligible parent sources" : "No eligible parent sources found"}</option>
        {parentOptions.map((option) => <option key={option.parent_ref} value={option.parent_ref}>{option.label}{typeof option.record_count === "number" ? ` · ${option.record_count} records` : ""}</option>)}
      </select>
      <p className="text-[10px] text-slate-500">Parent sources come from their owning TTL catalogues. Registry records are searched separately after source selection; internal account and connection identifiers are not exposed.</p>
      {sourcesError ? <p role="alert" className="text-xs text-red-700">{sourcesError}</p> : null}
    </div> : null}
    <div role="search" className="flex flex-col gap-2 sm:flex-row">
      <input className={`${inputClass} flex-1`} value={query} onChange={(event) => { cancelRegistrySearch(); setQuery(event.target.value); setResults([]); setPagination(null); setPageNumber(1); setSearchState("IDLE"); setExactIdStatus(null); setExactIdMessage(""); setError(""); }} onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); void search("first"); } }} placeholder="Search canonical ID, evidence type, provider or source reference" />
      <button className={secondaryButtonClass} type="button" onClick={() => { void search("first"); }} disabled={loading || (sourceCategory !== "ALL" && sourcesLoading)}>{loading ? "Searching…" : "Search Registry"}</button>
    </div>
    {requirementId ? <p className="text-[10px] text-slate-500">Results are compared with the selected investigation requirement. Records are shown as strong or potential matches; matching does not establish sufficiency or independence.</p> : null}
    {error ? <p role="alert" className="text-xs text-red-700">Registry search failed: {error}</p> : null}
    {!error && exactIdStatus === "FOUND_BUT_NOT_ELIGIBLE" ? <p role="status" className="rounded-md border border-amber-200 bg-amber-50 p-2 text-[11px] text-amber-800">The exact record was found in this workspace but is not eligible for a new IIS link. {exactIdMessage}</p> : null}
    {!error && exactIdStatus === "FOUND_BUT_FILTERED" ? <p role="status" className="rounded-md border border-amber-200 bg-amber-50 p-2 text-[11px] text-amber-800">The exact Canonical Evidence ID exists, but it is outside the current source, parent, evidence-type or requirement filter. {exactIdMessage}</p> : null}
    {!error && exactIdStatus === "NOT_FOUND_IN_WORKSPACE" ? <p role="status" className="rounded-md border border-amber-200 bg-amber-50 p-2 text-[11px] text-amber-800">The exact Canonical Evidence ID was not found in this workspace&apos;s V2 Registry. Confirm that the ID belongs to this Registry and workspace.</p> : null}
    {results.length ? <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2"><p className="text-[10px] font-semibold text-slate-600">{pagination?.total_records !== null && pagination?.total_records !== undefined ? `${pagination.total_records} eligible records · showing ${results.length}` : `Page ${pageNumber} · showing ${results.length} eligible records`}</p><p className="text-[10px] text-slate-500">Inspect to review the Registry record; Select to stage it for this IIS operation.</p></div>
      <div className="max-h-[34rem] space-y-2 overflow-auto pr-1">{results.map((record) => {
        const isSelected = selected.some((item) => item.canonical_evidence_id === record.canonical_evidence_id);
        const matchState = record.relevance_state || "NOT_EVALUATED";
        return <article key={record.canonical_evidence_id} className={`rounded-lg border p-3 ${isSelected ? "border-slate-900 bg-white ring-1 ring-slate-200" : "border-slate-200 bg-white"}`}>
          <div className="flex flex-wrap items-start justify-between gap-2"><div className="min-w-0 flex-1">
            <h5 className="break-words text-xs font-bold text-slate-900">{record.title || formatIISLabel(record.evidence_type)}</h5>
            <p className="mt-1 break-all font-mono text-[10px] font-semibold text-slate-700">{record.canonical_evidence_id}</p>
            {record.summary ? <p className="mt-1 text-[11px] leading-5 text-slate-600">{record.summary}</p> : null}
          </div><span className={`shrink-0 rounded-md px-2 py-1 text-[9px] font-bold ${matchState === "STRONG_MATCH" ? "bg-emerald-50 text-emerald-800" : matchState === "POTENTIAL_MATCH" ? "bg-amber-50 text-amber-800" : "bg-slate-100 text-slate-600"}`}>{matchState === "NOT_EVALUATED" ? "Not assessed" : formatIISLabel(matchState)}</span></div>
          <div className="mt-2 grid gap-1 text-[10px] text-slate-600 sm:grid-cols-2">
            <p><strong>Source:</strong> {record.source_label || formatIISLabel(record.source_category || "Other")}</p>
            <p><strong>Evidence type:</strong> {formatIISLabel(record.evidence_type)}</p>
            <p><strong>Version:</strong> {record.evidence_version} · {formatIISLabel(record.lifecycle)}</p>
            <p><strong>Registered:</strong> {formatIISDateTime(record.registered_at)}</p>
            {record.period_start || record.period_end ? <p><strong>Evidence period:</strong> {record.period_start || "—"} to {record.period_end || "—"}</p> : null}
            {record.record_count !== null && record.record_count !== undefined ? <p><strong>Records:</strong> {record.record_count}</p> : null}
          </div>
          {record.relevance_assessment ? <div className="mt-2 rounded-md border border-slate-200 bg-slate-50 px-2.5 py-2">
            <div className="flex flex-wrap items-center justify-between gap-2"><p className="text-[9px] font-bold uppercase tracking-wide text-slate-600">Relevance to this requirement</p><span className="text-[9px] font-medium text-slate-400">Method {record.relevance_assessment.methodology_version}</span></div>
            <p className="mt-1 text-[10px] leading-4 text-slate-700">{record.relevance_assessment.explanation}</p>
            <div className="mt-2 flex flex-wrap gap-1">{record.relevance_assessment.dimensions.map((dimension) => {
              const statusClass = dimension.status === "MATCH" ? "bg-emerald-100 text-emerald-800" : dimension.status === "PARTIAL" ? "bg-amber-100 text-amber-800" : dimension.status === "MISMATCH" ? "bg-rose-100 text-rose-800" : "bg-slate-200 text-slate-600";
              return <span key={dimension.key} title={`${dimension.label}: ${dimension.summary}`} className={`rounded px-1.5 py-0.5 text-[8px] font-bold ${statusClass}`}>{formatIISLabel(dimension.key)} · {formatIISLabel(dimension.status)}</span>;
            })}</div>
            <details className="mt-2 rounded border border-slate-200 bg-white px-2 py-1.5"><summary className="cursor-pointer text-[9px] font-semibold text-slate-600">View six-dimension assessment</summary>
              <div className="mt-2 space-y-1.5">{record.relevance_assessment.dimensions.map((dimension) => {
                const statusClass = dimension.status === "MATCH" ? "bg-emerald-100 text-emerald-800" : dimension.status === "PARTIAL" ? "bg-amber-100 text-amber-800" : dimension.status === "MISMATCH" ? "bg-rose-100 text-rose-800" : "bg-slate-200 text-slate-600";
                return <div key={dimension.key} className="rounded border border-slate-200 bg-white px-2 py-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2"><span className="text-[10px] font-semibold text-slate-700">{dimension.label}</span><span className={`rounded px-1.5 py-0.5 text-[8px] font-bold ${statusClass}`}>{formatIISLabel(dimension.status)}</span></div>
                  <p className="mt-0.5 text-[9px] leading-4 text-slate-600">{dimension.summary}</p>
                  {dimension.matched_items?.length ? <p className="mt-0.5 text-[9px] text-emerald-700">Established fields: {dimension.matched_items.join(", ")}</p> : null}
                  {dimension.missing_items?.length ? <p className="mt-0.5 text-[9px] text-amber-700">Not established: {dimension.missing_items.join(", ")}</p> : null}
                </div>;
              })}</div>
              <p className="mt-2 text-[9px] leading-4 text-slate-500">Metadata-based relevance only. This does not establish authenticity, evidential sufficiency, admissibility or independence.</p>
            </details>
          </div> : record.relevance_reasons?.length ? <div className="mt-2 rounded-md bg-slate-50 px-2.5 py-2"><p className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Relevance to this requirement</p><ul className="mt-1 list-disc space-y-0.5 pl-4 text-[10px] leading-4 text-slate-600">{record.relevance_reasons.slice(0, 5).map((reason, index) => <li key={`${index}-${reason}`}>{reason}</li>)}</ul></div> : null}
          <div className="mt-3 flex flex-wrap justify-end gap-2"><button type="button" className={secondaryButtonClass} onClick={() => { void inspect(record); }}>Inspect</button><button type="button" className={buttonClass} onClick={() => toggle(record)} disabled={record.can_select === false}>{isSelected ? (multiple ? "Remove selection" : "Selected") : "Select"}</button></div>
        </article>;
      })}</div>
      {(pagination?.has_previous || pagination?.has_next) ? <div className="flex items-center justify-between gap-3 border-t border-slate-200 pt-3"><button type="button" className={secondaryButtonClass} onClick={() => { void search("previous"); }} disabled={loading || !pagination?.has_previous}>{loading ? "Loading…" : "Previous"}</button><span className="text-[10px] text-slate-500">Page {pageNumber}{pagination?.has_next ? " · more results available" : " · last page"}</span><button type="button" className={secondaryButtonClass} onClick={() => { void search("next"); }} disabled={loading || !pagination?.has_next}>{loading ? "Loading…" : "Next"}</button></div> : null}
    </div> : null}
    {!error && searchState === "NO_MATCHES" && !loading ? <div role="status" className="rounded-lg border border-dashed border-slate-300 bg-white px-3 py-4 text-center text-[11px] text-slate-600">No eligible canonical evidence matched this search, source context and selected requirement. This is a successful empty search, not a Registry service error. Try another source category or inspect the exact-ID status above.</div> : null}
    {selected.length ? <div className="border-t border-slate-200 pt-2"><p className="mb-1 text-[10px] font-bold uppercase tracking-wide text-slate-500">Selected canonical record{selected.length === 1 ? "" : "s"}</p>{selected.map((item) => <div key={item.canonical_evidence_id} className="flex flex-wrap items-center justify-between gap-2 py-1"><span className="break-all font-mono text-[10px] text-slate-700">{item.canonical_evidence_id}</span><button type="button" onClick={() => onChange(selected.filter((selectedItem) => selectedItem.canonical_evidence_id !== item.canonical_evidence_id))} className="text-[10px] font-semibold text-slate-500 underline">Remove</button></div>)}</div> : null}
    {inspectTarget ? <div className="fixed inset-0 z-[100] flex items-center justify-center bg-slate-950/55 p-3" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) { setInspectTarget(null); setInspectRecord(null); setInspectError(""); } }}>
      <section role="dialog" aria-modal="true" aria-labelledby="registry-inspect-title" className="max-h-[88vh] w-full max-w-3xl overflow-auto rounded-xl bg-white p-5 shadow-2xl">
        <div className="flex items-start justify-between gap-3"><div><p className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">Canonical Evidence Registry · Read-only inspection</p><h3 id="registry-inspect-title" className="mt-1 text-base font-bold text-slate-900">{inspectTarget.title || formatIISLabel(inspectTarget.evidence_type)}</h3><p className="mt-1 break-all font-mono text-[10px] text-slate-500">{inspectTarget.canonical_evidence_id}</p></div><button type="button" className={secondaryButtonClass} onClick={() => { setInspectTarget(null); setInspectRecord(null); setInspectError(""); }}>Close</button></div>
        {inspectLoading ? <div className="py-10 text-center text-sm text-slate-500">Loading the exact canonical Registry record…</div> : null}
        {inspectError ? <p role="alert" className="mt-4 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-800">Registry inspection failed: {inspectError}</p> : null}
        {inspectRecord ? <div className="mt-4 space-y-4">
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">{[
            ["Evidence type", formatIISLabel(inspectRecord.evidence_type)],
            ["Version", String(inspectRecord.evidence_version)],
            ["Lifecycle", formatIISLabel(inspectRecord.lifecycle)],
            ["Registered", formatIISDateTime(inspectRecord.registered_at)],
            ["Provider", detailValue(detailProvider as Record<string, unknown>, ["provider_name"]) || "Not supplied"],
            ["Platform", detailValue(detailProvider as Record<string, unknown>, ["provider_platform"]) || "Not supplied"],
            ["Broker server", detailValue(detailProvider as Record<string, unknown>, ["broker_server"]) || "Not supplied"],
            ["Period start", detailValue(detailMetadata, ["period_start", "report_period_start"]) || detailValue(detailCanonical, ["period_start"]) || "Not supplied"],
            ["Period end", detailValue(detailMetadata, ["period_end", "report_period_end"]) || detailValue(detailCanonical, ["period_end"]) || "Not supplied"],
          ].map(([name, value]) => <div key={name} className="rounded-lg bg-slate-50 p-3"><p className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">{name}</p><p className="mt-1 break-words text-xs font-medium text-slate-800">{value}</p></div>)}</div>
          <div><h4 className="text-xs font-bold text-slate-800">Evidence summary</h4><p className="mt-1 text-xs leading-5 text-slate-600">{detailValue(detailMetadata, ["evidence_summary", "summary", "description", "report_summary"]) || detailValue(detailCanonical, ["summary", "description", "title"]) || inspectTarget.summary || "No Registry summary was supplied. Review the registered metadata and lineage before selecting this record."}</p></div>
          <div className="rounded-lg border border-slate-200 p-3"><h4 className="text-xs font-bold text-slate-800">Integrity and registration identity</h4><p className="mt-2 break-all font-mono text-[10px] text-slate-600">SHA-256: {inspectRecord.evidence_hash}</p><p className="mt-1 text-[10px] text-slate-500">Workspace: {inspectRecord.workspace_id} · Payload size: {inspectRecord.evidence_payload_size ?? "Not supplied"}</p></div>
          <div className="grid gap-3 sm:grid-cols-2"><div className="rounded-lg border border-slate-200 p-3"><h4 className="text-xs font-bold text-slate-800">Registered metadata fields</h4><p className="mt-1 break-words text-[10px] leading-4 text-slate-600">{Object.keys(detailMetadata).filter((key) => !key.startsWith("__") && !/account.?id|ticket|order.?id|deal.?id|connection.?id|credential|secret/i.test(key)).slice(0, 30).map(formatIISLabel).join(" · ") || "No metadata fields"}</p></div><div className="rounded-lg border border-slate-200 p-3"><h4 className="text-xs font-bold text-slate-800">Provenance fields</h4><p className="mt-1 break-words text-[10px] leading-4 text-slate-600">{Object.keys(detailProvenance).filter((key) => !/account.?id|ticket|order.?id|deal.?id|connection.?id|credential|secret/i.test(key)).slice(0, 30).map(formatIISLabel).join(" · ") || "No provenance fields"}</p></div></div>
          <p className="text-[10px] leading-4 text-slate-500">This inspection reads the selected record from the canonical Evidence Registry. IIS does not copy its payload or provenance into the investigation. Selection is a separate action and does not create the IIS evidence link until the final form is submitted.</p>
        </div> : null}
      </section>
    </div> : null}
  </div>;
}

const stepDefinitions: Array<{ key: StepKey; title: string; description: string }> = [
  { key: "requirements", title: "Evidence Requirements", description: "Define the evidence needed and assess sufficiency." },
  { key: "registry", title: "Canonical Evidence Links", description: "Find and link registered evidence from any TTL source." },
  { key: "acquisition", title: "Acquisition Coordination", description: "Prepare evidence-acquisition intents, record IEC handoffs and reconcile returned canonical records." },
  { key: "preservation", title: "Preservation & Custody", description: "Record handling, transfers, preservation and independent verification." },
  { key: "derived", title: "Derived Artifacts", description: "Request, approve and reconcile derived evidence with the Registry." },
];

export default function EvidenceCoordinationWorkbench({
  context,
  caseClassification,
  reloadCase,
}: {
  context: IISCaseApiContext;
  caseClassification: string;
  reloadCase: () => void;
}) {
  const [activeStep, setActiveStep] = useState<StepKey>("requirements");
  const [matrix, setMatrix] = useState<EvidenceMatrix>({});
  const [evidenceContext, setEvidenceContext] = useState<EvidenceContext>({});
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [pageError, setPageError] = useState("");
  const [operationError, setOperationError] = useState("");
  const [pendingAction, setPendingAction] = useState("");
  const [linkedEvidencePage, setLinkedEvidencePage] = useState(1);
  const [acquisitionRegisterRecords, setAcquisitionRegisterRecords] = useState<RecordRow[]>([]);
  const [acquisitionRegisterPagination, setAcquisitionRegisterPagination] = useState<{
    page: number; page_size: 10 | 25 | 50; total_records: number; total_pages: number;
    has_previous: boolean; has_next: boolean;
  } | null>(null);
  const [acquisitionRegisterPage, setAcquisitionRegisterPage] = useState(1);
  const [acquisitionRegisterPageSize, setAcquisitionRegisterPageSize] = useState<10 | 25 | 50>(10);
  const [acquisitionRegisterLoading, setAcquisitionRegisterLoading] = useState(false);
  const [acquisitionRegisterError, setAcquisitionRegisterError] = useState("");

  const requirements = matrix.requirements || [];
  const links = matrix.evidence_links || [];
  const acquisitions = matrix.active_acquisition_requests ?? EMPTY_RECORD_ROWS;
  const acquisitionSummary = matrix.acquisition_summary ?? {};
  const totalAcquisitionRequests = Number(acquisitionSummary.total_requests ?? 0);
  const preservationRecords = matrix.preservation_records || [];
  const derivedRequests = matrix.derived_artifact_requests || [];
  const linkedEvidencePageCount = Math.max(1, Math.ceil(links.length / LINKED_EVIDENCE_PAGE_SIZE));
  const activeLinkedEvidencePage = Math.min(linkedEvidencePage, linkedEvidencePageCount);
  const linkedEvidenceStart = (activeLinkedEvidencePage - 1) * LINKED_EVIDENCE_PAGE_SIZE;
  const visibleEvidenceLinks = links.slice(linkedEvidenceStart, linkedEvidenceStart + LINKED_EVIDENCE_PAGE_SIZE);

  const refreshMatrix = useCallback(async (quiet = false) => {
    if (quiet) setRefreshing(true); else setLoading(true);
    setPageError("");
    try {
      const [nextMatrix, nextContext] = await Promise.all([
        api.getCaseEvidenceMatrix(context, { includeAcquisitions: false }),
        api.getCaseEvidenceContext(context),
      ]);
      setMatrix(nextMatrix as EvidenceMatrix);
      setEvidenceContext(nextContext as EvidenceContext);
    } catch (error) {
      setPageError(error instanceof Error ? error.message : "Unable to load evidence coordination records.");
    } finally { setLoading(false); setRefreshing(false); }
  }, [context]);

  const refreshAcquisitionRegister = useCallback(async (quiet = false) => {
    if (!quiet) setAcquisitionRegisterLoading(true);
    setAcquisitionRegisterError("");
    try {
      const result = await api.listCaseIECAcquisitionRequests(
        context, acquisitionRegisterPage, acquisitionRegisterPageSize,
      );
      const totalPages = result.pagination.total_pages;
      if (totalPages > 0 && acquisitionRegisterPage > totalPages) {
        setAcquisitionRegisterPage(totalPages);
        return;
      }
      if (totalPages === 0 && acquisitionRegisterPage !== 1) {
        setAcquisitionRegisterPage(1);
        return;
      }
      setAcquisitionRegisterRecords(result.records);
      setAcquisitionRegisterPagination(result.pagination);
    } catch (error) {
      setAcquisitionRegisterError(error instanceof Error ? error.message : "Unable to load the IEC acquisition register.");
    } finally { setAcquisitionRegisterLoading(false); }
  }, [context, acquisitionRegisterPage, acquisitionRegisterPageSize]);

  const refreshAll = useCallback(async (quiet = false) => {
    await Promise.all([refreshMatrix(quiet), refreshAcquisitionRegister(quiet)]);
  }, [refreshMatrix, refreshAcquisitionRegister]);

  useEffect(() => { void refreshMatrix(); }, [refreshMatrix]);
  useEffect(() => { void refreshAcquisitionRegister(); }, [refreshAcquisitionRegister]);

  const [derivedArtifactContext, setDerivedArtifactContext] = useState<DerivedArtifactRegistrationContext | null>(null);
  const [derivedArtifactContextLoading, setDerivedArtifactContextLoading] = useState(false);
  const [derivedArtifactContextError, setDerivedArtifactContextError] = useState("");
  const [derivedArtifactApprovalAccess, setDerivedArtifactApprovalAccess] = useState<DerivedArtifactApprovalAccessContext | null>(null);
  const [derivedArtifactApprovalAccessRefreshVersion, setDerivedArtifactApprovalAccessRefreshVersion] = useState(0);
  const [derivedArtifactApprovalAccessLoading, setDerivedArtifactApprovalAccessLoading] = useState(false);
  const [derivedArtifactApprovalAccessError, setDerivedArtifactApprovalAccessError] = useState("");
  const [approvalAccessReason, setApprovalAccessReason] = useState("");

  const runAction = async (key: string, operation: () => Promise<unknown>, _success: string): Promise<boolean> => {
    setPendingAction(key); setOperationError("");
    try {
      await operation();
      await Promise.all([refreshMatrix(true), refreshAcquisitionRegister(true)]);
      reloadCase();
      return true;
    } catch (error) {
      if (!isApiError(error)) setOperationError(error instanceof Error ? error.message : "The operation was rejected.");
      return false;
    } finally { setPendingAction(""); }
  };

  // ------------------------------------------------------------
  // Evidence requirement creation state.
  // ------------------------------------------------------------
  const [requirementTitle, setRequirementTitle] = useState("");
  const [requirementPurpose, setRequirementPurpose] = useState("");
  const [evidenceFamily, setEvidenceFamily] = useState("");
  const [recordTypes, setRecordTypes] = useState("");
  const [requiredFields, setRequiredFields] = useState("");
  const [anchorType, setAnchorType] = useState("QUESTION");
  const [anchorId, setAnchorId] = useState("");
  const [claimRequirementRef, setClaimRequirementRef] = useState("");
  const [coverage, setCoverage] = useState("100");
  const [independentSources, setIndependentSources] = useState("1");
  const [independenceExpectation, setIndependenceExpectation] = useState("Not specified");
  const [requirementLimitations, setRequirementLimitations] = useState("");
  const [requirementNextAction, setRequirementNextAction] = useState("Identify eligible canonical evidence");
  const [requirementIdempotencyKey, setRequirementIdempotencyKey] = useState(() => makeIISIdempotencyKey("evidence-requirement"));
  const approvedScope = evidenceContext.approved_scope || {};
  const scopeShape = approvedScope.time_window as Record<string, unknown> | undefined;
  const questions = (evidenceContext.questions || []).filter((item) => textValue(item, "question_id") && textValue(item, "question_text"));
  const hypotheses = (evidenceContext.hypotheses || []).filter((item) => textValue(item, "hypothesis_id"));
  const anchorOptions = anchorType === "QUESTION" ? questions : hypotheses;
  useEffect(() => {
    if (anchorType === "CLAIM_REQUIREMENT") return;
    if (anchorId && !anchorOptions.some((item) => textValue(item, anchorType === "QUESTION" ? "question_id" : "hypothesis_id") === anchorId)) setAnchorId("");
  }, [anchorId, anchorOptions, anchorType]);

  const createRequirement = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const subjects = Array.isArray(approvedScope.included_subjects) ? approvedScope.included_subjects : [];
    const jurisdictions = Array.isArray(approvedScope.jurisdictions) ? approvedScope.jurisdictions : [];
    if (!subjects.length || !jurisdictions.length || !scopeShape?.start_at || !scopeShape?.end_at) {
      setOperationError("The current approved scope is missing required subject, jurisdiction or time-window data. No request was sent."); return;
    }
    if (anchorType === "CLAIM_REQUIREMENT") {
      if (!evidenceContext.claim_id || claimRequirementRef.trim().length < 3) {
        setOperationError("This investigation has no linked claim, or the canonical claim requirement reference is missing."); return;
      }
    } else if (!anchorId) {
      setOperationError("Select an approved investigation question or hypothesis before creating the requirement."); return;
    }
    const payload: IISRecordPayload = {
      title: requirementTitle,
      purpose: requirementPurpose,
      evidence_family: toCanonicalEnumToken(evidenceFamily),
      record_types: splitLines(recordTypes).map(toCanonicalEnumToken),
      required_fields: splitLines(requiredFields).map(toCanonicalFieldToken),
      scope: {
        included_subjects: subjects,
        jurisdictions,
        time_window: { start_at: scopeShape.start_at, end_at: scopeShape.end_at },
      },
      question_id: anchorType === "QUESTION" ? anchorId : undefined,
      hypothesis_id: anchorType === "HYPOTHESIS" ? anchorId : undefined,
      claim_requirement_ref: anchorType === "CLAIM_REQUIREMENT" ? claimRequirementRef.trim() : undefined,
      minimum_coverage_ratio: Number(coverage) / 100,
      minimum_independent_sources: Number(independentSources),
      independence_expectation: independenceExpectation.trim() || "Not specified",
      limitations: splitLines(requirementLimitations),
      next_action: requirementNextAction.trim() || "Identify eligible canonical evidence",
      idempotency_key: requirementIdempotencyKey,
    };
    const succeeded = await runAction("create-requirement", () => api.createEvidenceRequirement(context, payload), "Evidence requirement created and linked to the current approved scope.");
    if (succeeded) {
      setRequirementTitle(""); setRequirementPurpose(""); setEvidenceFamily(""); setRecordTypes("");
      setRequiredFields(""); setRequirementLimitations(""); setClaimRequirementRef("");
      setRequirementIdempotencyKey(makeIISIdempotencyKey("evidence-requirement"));
    }
  };

  // ------------------------------------------------------------
  // Assessment and canonical Registry linking state.
  // ------------------------------------------------------------
  const [assessmentRequirementId, setAssessmentRequirementId] = useState("");
  const [assessmentStatus, setAssessmentStatus] = useState("PARTIALLY_MET");
  const [assessmentRationale, setAssessmentRationale] = useState("");
  const [assessmentNextAction, setAssessmentNextAction] = useState("");
  const [linkRequirementId, setLinkRequirementId] = useState("");
  const [selectedLinkEvidence, setSelectedLinkEvidence] = useState<RegistryCandidate[]>([]);
  const [relationshipType, setRelationshipType] = useState("REQUIRED_FOR");
  const [independenceStatus, setIndependenceStatus] = useState("NOT_ASSESSED");
  const [independenceBasis, setIndependenceBasis] = useState("");
  const [dependencyGroup, setDependencyGroup] = useState("");
  const [relevanceRationale, setRelevanceRationale] = useState("");

  const assessRequirement = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!assessmentRequirementId) { setOperationError("Select an evidence requirement."); return; }
    await runAction("assess-requirement", () => api.assessEvidenceRequirement(context, assessmentRequirementId, {
      assessment_status: assessmentStatus,
      rationale: assessmentRationale,
      next_action: assessmentNextAction.trim() || undefined,
    }), "Evidence requirement assessment recorded.");
  };

  const linkEvidence = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const selected = selectedLinkEvidence[0];
    if (!linkRequirementId || !selected) { setOperationError("Select both an evidence requirement and a canonical Registry record."); return; }
    if (relevanceRationale.trim().length < 16) { setOperationError("Enter your own evidence-specific relevance rationale (at least 16 characters). The system assessment is shown separately and cannot replace investigator reasoning."); return; }
    if (independenceStatus !== "NOT_ASSESSED" && independenceBasis.trim().length < 12) { setOperationError("An independence assessment requires a documented basis of at least 12 characters."); return; }
    const succeeded = await runAction("link-evidence", () => api.linkCanonicalEvidence(context, linkRequirementId, {
      canonical_evidence_id: selected.canonical_evidence_id,
      expected_evidence_version: selected.evidence_version,
      relationship_type: relationshipType,
      target_type: "EVIDENCE_REQUIREMENT",
      independence_status: independenceStatus,
      independence_basis: independenceBasis.trim() || undefined,
      dependency_group: dependencyGroup.trim() || undefined,
      relevance_rationale: relevanceRationale,
    }), "Canonical Evidence Registry record linked to the investigation requirement.");
    if (succeeded) { setSelectedLinkEvidence([]); setRelevanceRationale(""); }
  };

  // ------------------------------------------------------------
  // IEC source selection and acquisition coordination state.
  // ------------------------------------------------------------
  const [profiles, setProfiles] = useState<InstitutionalProfile[]>([]);
  const [profilesLoading, setProfilesLoading] = useState(false);
  const [profilesLoaded, setProfilesLoaded] = useState(false);
  const [profileError, setProfileError] = useState("");
  const [profileId, setProfileId] = useState("");
  const [systems, setSystems] = useState<InstitutionalSystemConnection[]>([]);
  const [systemsLoading, setSystemsLoading] = useState(false);
  const [systemError, setSystemError] = useState("");
  const [systemRetryCount, setSystemRetryCount] = useState(0);
  const [systemId, setSystemId] = useState("");
  const [intentRequirementId, setIntentRequirementId] = useState("");
  const [submissionRequestId, setSubmissionRequestId] = useState("");
  const [externalIecRequestId, setExternalIecRequestId] = useState("");
  const [reconcileIecRequestId, setReconcileIecRequestId] = useState("");
  const [iecResultStatus, setIecResultStatus] = useState("COMPLETED");
  const [iecEvidenceRefs, setIecEvidenceRefs] = useState<RegistryCandidate[]>([]);
  const [iecMetricRefs, setIecMetricRefs] = useState<RegistryCandidate[]>([]);
  const [iecLimitations, setIecLimitations] = useState("");

  useEffect(() => {
    if (activeStep !== "acquisition" || profilesLoaded) return;
    let active = true;
    setProfilesLoading(true); setProfileError("");
    institutionalEvidenceConnectivityApi.listProfiles(context.workspaceId)
      .then((response) => { if (active) setProfiles(response.profiles || []); })
      .catch((error) => { if (active) setProfileError(error instanceof Error ? error.message : "Unable to load institutional profiles."); })
      .finally(() => { if (active) { setProfilesLoading(false); setProfilesLoaded(true); } });
    return () => { active = false; };
  }, [activeStep, context.workspaceId, profilesLoaded]);

  useEffect(() => {
    if (!profileId) { setSystems([]); setSystemId(""); setSystemError(""); return; }
    let active = true;
    setSystems([]); setSystemError(""); setSystemsLoading(true); setSystemId("");
    institutionalSystemConnectivityApi.list(context.workspaceId, profileId)
      .then((response) => { if (active) setSystems(response.systems || []); })
      .catch((error) => { if (active) setSystemError(error instanceof Error ? error.message : "Unable to load system connections."); })
      .finally(() => { if (active) setSystemsLoading(false); });
    return () => { active = false; };
  }, [context.workspaceId, profileId, systemRetryCount]);

  const approvedWorkplan = Boolean(evidenceContext.current_workplan_version);
  const prepareIecIntent = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!approvedWorkplan) { setOperationError("An approved IIS-03 workplan is required before preparing an IEC acquisition intent."); return; }
    if (!intentRequirementId || !profileId || !systemId) { setOperationError("Select an evidence requirement, institutional profile and system connection."); return; }
    void runAction("prepare-iec", () => api.prepareIECEvidenceAcquisition(context, intentRequirementId, {
      institutional_profile_id: profileId,
      system_connection_id: systemId,
    }), "IEC acquisition intent prepared. No evidence was dispatched or acquired by IIS.");
  };

  const readyIecRequests = useMemo(
    () => acquisitions.filter((item) => textValue(item, "request_status") === "READY_FOR_IEC"),
    [acquisitions],
  );
  const submittedIecRequests = useMemo(
    () => acquisitions.filter((item) => textValue(item, "request_status") === "SUBMITTED"),
    [acquisitions],
  );
  const readyIecRequestIds = useMemo(
    () => readyIecRequests.map((item) => textValue(item, "acquisition_request_id")).filter(Boolean),
    [readyIecRequests],
  );
  const submittedIecRequestIds = useMemo(
    () => submittedIecRequests.map((item) => textValue(item, "acquisition_request_id")).filter(Boolean),
    [submittedIecRequests],
  );
  const selectedSubmission = readyIecRequests.find((item) => textValue(item, "acquisition_request_id") === submissionRequestId);
  const selectedReconcile = submittedIecRequests.find((item) => textValue(item, "acquisition_request_id") === reconcileIecRequestId);
  const intentRequirement = requirements.find((item) => textValue(item, "evidence_requirement_id") === intentRequirementId);
  const intentRequirementLinks = links.filter((item) => textValue(item, "evidence_requirement_id") === intentRequirementId);
  const intentLinkedEvidenceTypes = Array.from(new Set(intentRequirementLinks.map((item) => formatIISLabel(textValue(item, "evidence_type"))).filter(Boolean)));
  const terminalIecCount = Number(acquisitionSummary.completed ?? 0)
    + Number(acquisitionSummary.partial ?? 0)
    + Number(acquisitionSummary.failed ?? 0)
    + Number(acquisitionSummary.cancelled ?? 0);
  const completedIecCount = Number(acquisitionSummary.completed ?? 0);
  const partialIecCount = Number(acquisitionSummary.partial ?? 0);
  const failedIecCount = Number(acquisitionSummary.failed ?? 0);
  const selectedSubmissionRequirement = requirements.find((item) => textValue(item, "evidence_requirement_id") === textValue(selectedSubmission, "evidence_requirement_id"));
  const selectedReconcileRequirement = requirements.find((item) => textValue(item, "evidence_requirement_id") === textValue(selectedReconcile, "evidence_requirement_id"));
  const selectedSubmissionProfile = profiles.find((item) => item.institutional_profile_id === textValue(selectedSubmission, "institutional_profile_id"));
  const selectedSubmissionSystem = systems.find((item) => item.system_connection_id === textValue(selectedSubmission, "system_connection_id"));
  const selectedReconcileEvidenceCount = iecEvidenceRefs.length;
  const selectedReconcileMetricCount = iecMetricRefs.length;
  useEffect(() => { setExternalIecRequestId(""); }, [submissionRequestId]);
  useEffect(() => {
    setIecEvidenceRefs([]);
    setIecMetricRefs([]);
    setIecLimitations("");
    setIecResultStatus("COMPLETED");
  }, [reconcileIecRequestId]);
  useEffect(() => {
    if (submissionRequestId && !readyIecRequestIds.includes(submissionRequestId)) {
      setSubmissionRequestId("");
    } else if (!submissionRequestId && readyIecRequestIds.length === 1) {
      setSubmissionRequestId(readyIecRequestIds[0]);
    }
  }, [submissionRequestId, readyIecRequestIds]);
  useEffect(() => {
    if (reconcileIecRequestId && !submittedIecRequestIds.includes(reconcileIecRequestId)) {
      setReconcileIecRequestId("");
    } else if (!reconcileIecRequestId && submittedIecRequestIds.length === 1) {
      setReconcileIecRequestId(submittedIecRequestIds[0]);
    }
  }, [reconcileIecRequestId, submittedIecRequestIds]);

  const markIecSubmitted = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedSubmission) { setOperationError("Select a prepared IEC acquisition request."); return; }
    const correlationId = textValue(selectedSubmission, "correlation_id");
    if (!correlationId || externalIecRequestId.trim().length < 3) { setOperationError("Enter the actual IEC request ID returned by IEC. The correlation ID is generated by TTL and is supplied automatically."); return; }
    const succeeded = await runAction("mark-iec-submitted", () => api.markIECEvidenceAcquisitionSubmitted(context, textValue(selectedSubmission, "acquisition_request_id"), {
      iec_request_id: externalIecRequestId.trim(),
      correlation_id: correlationId,
    }), "IEC submission identity recorded against the TTL-generated correlation ID.");
    if (succeeded) setExternalIecRequestId("");
  };

  const executeAndCorrelateIec = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedSubmission) { setOperationError("Select a prepared IEC acquisition request."); return; }
    const requestBody = objectValue(selectedSubmission, "iec_request_body_json");
    const idempotencyKey = String(requestBody.idempotency_key || "");
    const correlationId = String(requestBody.correlation_id || textValue(selectedSubmission, "correlation_id"));
    const storedCorrelation = textValue(selectedSubmission, "correlation_id");
    const institutionalProfileId = textValue(selectedSubmission, "institutional_profile_id");
    const systemConnectionId = textValue(selectedSubmission, "system_connection_id");
    if (!idempotencyKey || !correlationId || correlationId !== storedCorrelation || !institutionalProfileId || !systemConnectionId) {
      setOperationError("The prepared IIS intent does not contain a complete, consistent IEC idempotency and correlation envelope. Refresh the case register before retrying.");
      return;
    }
    const succeeded = await runAction("execute-iec", async () => {
      const response = await institutionalEvidenceConnectivityApi.acquireGeneralInstitutionalSourceEvidence(
        context.workspaceId, institutionalProfileId, systemConnectionId,
        { idempotency_key: idempotencyKey, correlation_id: correlationId },
      );
      if (response.contract !== "TTL_IEC_GENERAL_SOURCE_ACQUISITION_RESPONSE" || response.contract_version !== "1.1") {
        throw new Error("IEC returned an unsupported general-acquisition response contract. The source acquisition may have completed; retry using the same prepared IIS intent to replay the IEC idempotent response and finish correlation.");
      }
      return api.correlateIECEvidenceAcquisition(context, textValue(selectedSubmission, "acquisition_request_id"), {
        contract: response.contract,
        contract_version: response.contract_version,
        status: response.status,
        workspace_id: response.workspace_id,
        institutional_profile_id: response.institutional_profile_id,
        system_connection_id: response.system_connection_id,
        source_node_id: response.source_node_id,
        psc_id: response.psc_id,
        source_environment: response.source_environment,
        source_contract_id: response.source_contract_id,
        source_contract_version: response.source_contract_version,
        request_id: response.request_id,
        correlation_id: response.correlation_id,
        idempotency_key: response.idempotency_key,
        transport_outcome: response.transport_outcome,
        registration_outcome: response.registration_outcome,
        canonical_availability_state: response.canonical_availability_state,
        source_contract_requirement_count: response.source_contract_requirement_count,
        registered_evidence_refs: response.registered_evidence_refs,
        registered_source_metric_refs: response.registered_source_metric_refs,
        limitations: response.limitations,
        errors: response.errors,
      });
    }, "IEC response automatically correlated and reconciled. Canonical Registry identities and versions were verified by IIS.");
    if (!succeeded) {
      setOperationError((current) => current ? `${current} If IEC returned successfully, retry this same prepared IIS intent; its idempotency key is unchanged and IEC can replay the response.` : current);
    }
  };

  const reconcileIec = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedReconcile) { setOperationError("Select a submitted IEC acquisition request."); return; }
    if (iecResultStatus === "FAILED" && (iecEvidenceRefs.length || iecMetricRefs.length)) { setOperationError("A FAILED acquisition cannot be reconciled with registered evidence references."); return; }
    if (iecResultStatus === "COMPLETED" && !iecEvidenceRefs.length && !iecMetricRefs.length) { setOperationError("A COMPLETED result must reference at least one canonical Registry record."); return; }
    if (iecResultStatus === "PARTIAL" && !iecEvidenceRefs.length && !iecMetricRefs.length && splitLines(iecLimitations).length === 0) { setOperationError("A PARTIAL result without registered references must include at least one limitation reported by IEC."); return; }
    const succeeded = await runAction("reconcile-iec", () => api.reconcileIECEvidenceAcquisition(context, reconcileIecRequestId, {
      status: iecResultStatus,
      workspace_id: context.workspaceId,
      institutional_profile_id: textValue(selectedReconcile, "institutional_profile_id"),
      system_connection_id: textValue(selectedReconcile, "system_connection_id"),
      request_id: textValue(selectedReconcile, "iec_request_id"),
      correlation_id: textValue(selectedReconcile, "correlation_id"),
      registered_evidence_refs: iecEvidenceRefs.map((record) => record.canonical_evidence_id),
      registered_source_metric_refs: iecMetricRefs.map((record) => record.canonical_evidence_id),
      limitations: splitLines(iecLimitations),
    }), "IEC response reconciled against the stored request and canonical Registry references.");
    if (succeeded) { setIecEvidenceRefs([]); setIecMetricRefs([]); setIecLimitations(""); }
  };

  // ------------------------------------------------------------
  // Preservation and custody state.
  // ------------------------------------------------------------
  const [preservationLinkId, setPreservationLinkId] = useState("");
  const [preservationAction, setPreservationAction] = useState("PRESERVATION_INSTRUCTION");
  const [preservationReason, setPreservationReason] = useState("");
  const [handlingInstruction, setHandlingInstruction] = useState("");
  const [restrictedRequirements, setRestrictedRequirements] = useState("");
  const [transferFrom, setTransferFrom] = useState("");
  const [transferTo, setTransferTo] = useState("");
  const [transferAt, setTransferAt] = useState("");
  const [preservationIdempotencyKey, setPreservationIdempotencyKey] = useState(() => makeIISIdempotencyKey("evidence-preservation"));
  const [updatePreservationId, setUpdatePreservationId] = useState("");
  const [preservationNextStatus, setPreservationNextStatus] = useState("");
  const [preservationActionDetail, setPreservationActionDetail] = useState("");
  const [verifyPreservationId, setVerifyPreservationId] = useState("");
  const [verificationDetail, setVerificationDetail] = useState("");
  const [verificationIntegrity, setVerificationIntegrity] = useState("NOT_APPLICABLE");
  const [verificationHash, setVerificationHash] = useState("");
  const chosenPreservation = preservationRecords.find((record) => textValue(record, "preservation_record_id") === updatePreservationId);
  const currentPreservationState = textValue(chosenPreservation, "record_status").toUpperCase();
  const preservationTransitions: Record<string, string[]> = {
    REQUESTED: ["RECORDED", "NOT_APPLIED"],
    RECORDED: ["NOT_APPLIED"],
    VERIFIED: textValue(chosenPreservation, "action_type") === "HOLD_RELEASE" ? ["RELEASED"] : [],
  };
  const allowedPreservationTransitions = preservationTransitions[currentPreservationState] || [];
  const verificationCandidates = preservationRecords.filter((record) => textValue(record, "record_status") === "RECORDED");
  const selectedVerification = verificationCandidates.find((record) => textValue(record, "preservation_record_id") === verifyPreservationId);

  const createPreservation = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!preservationLinkId) { setOperationError("Select an existing canonical evidence link from this investigation."); return; }
    const transferFields: Record<string, unknown> = {};
    if (preservationAction === "CUSTODY_TRANSFER") {
      if (!transferFrom.trim() || !transferTo.trim() || !transferAt) { setOperationError("Custody transfer requires an originating custodian/location, receiving custodian/location and transfer timestamp."); return; }
      transferFields.transfer_from = transferFrom.trim();
      transferFields.transfer_to = transferTo.trim();
      try { transferFields.transfer_occurred_at = localDateTimeToIso(transferAt); }
      catch (error) { setOperationError(error instanceof Error ? error.message : "Invalid transfer timestamp."); return; }
    }
    const succeeded = await runAction("create-preservation", () => api.createEvidencePreservationRecord(context, preservationLinkId, {
      action_type: preservationAction,
      reason: preservationReason,
      handling_instruction: handlingInstruction,
      restricted_access_requirements: splitLines(restrictedRequirements),
      ...transferFields,
      integrity_status: "NOT_ASSESSED",
      idempotency_key: preservationIdempotencyKey,
    }), "Preservation / handling record created. This records IIS instructions, not an external custody transfer.");
    if (succeeded) {
      setPreservationReason(""); setHandlingInstruction(""); setRestrictedRequirements("");
      setTransferFrom(""); setTransferTo(""); setTransferAt("");
      setPreservationIdempotencyKey(makeIISIdempotencyKey("evidence-preservation"));
    }
  };

  const updatePreservation = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!chosenPreservation || !preservationNextStatus) { setOperationError("Select a preservation record and a permitted next status."); return; }
    const succeeded = await runAction("update-preservation", () => api.updateEvidencePreservationStatus(context, updatePreservationId, {
      status: preservationNextStatus,
      action_detail: preservationActionDetail,
    }), "Preservation lifecycle event appended.");
    if (succeeded) { setPreservationActionDetail(""); setPreservationNextStatus(""); }
  };

  const verifyPreservation = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedVerification) { setOperationError("Select a preservation record in RECORDED status."); return; }
    if (textValue(selectedVerification, "action_type") === "COPY_VERIFICATION" && verificationIntegrity === "MATCHED" && !/^[a-f0-9]{64}$/i.test(verificationHash.trim())) {
      setOperationError("A MATCHED copy-verification result requires the observed 64-character SHA-256 digest."); return;
    }
    const succeeded = await runAction("verify-preservation", () => api.verifyEvidencePreservation(context, verifyPreservationId, {
      status: "VERIFIED",
      action_detail: verificationDetail,
      integrity_status: verificationIntegrity,
      integrity_hash: verificationHash.trim() || undefined,
    }), "Independent preservation verification recorded.");
    if (succeeded) { setVerificationDetail(""); setVerificationHash(""); }
  };

  // ------------------------------------------------------------
  // Derived-artifact registration state.
  // ------------------------------------------------------------
  const [artifactType, setArtifactType] = useState("");
  const [artifactTitle, setArtifactTitle] = useState("");
  const [producerAssignmentId, setProducerAssignmentId] = useState("");
  const [inputLinkIds, setInputLinkIds] = useState<string[]>([]);
  const [artifactLimitations, setArtifactLimitations] = useState("");
  const [artifactAudience, setArtifactAudience] = useState("");
  const [artifactAccessRestrictions, setArtifactAccessRestrictions] = useState("");
  const [artifactRationale, setArtifactRationale] = useState("");
  const [derivedArtifactIdempotencyKey, setDerivedArtifactIdempotencyKey] = useState(() => makeIISIdempotencyKey("derived-artifact-request"));
  const [approveDerivedId, setApproveDerivedId] = useState("");
  const [approvalRationale, setApprovalRationale] = useState("");
  const [reconcileDerivedId, setReconcileDerivedId] = useState("");
  const [selectedDerivedRegistry, setSelectedDerivedRegistry] = useState<RegistryCandidate[]>([]);
  const caseAccessClassification = safeClassification(caseClassification);

  useEffect(() => {
    if (activeStep !== "derived") return;
    let active = true;
    setDerivedArtifactApprovalAccess(null);
    setDerivedArtifactApprovalAccessLoading(true);
    setDerivedArtifactApprovalAccessError("");
    api.getDerivedArtifactApprovalAccessContext(context)
      .then((result) => {
        if (!active) return;
        setDerivedArtifactApprovalAccess(result as unknown as DerivedArtifactApprovalAccessContext);
      })
      .catch((error) => {
        if (!active) return;
        setDerivedArtifactApprovalAccessError(error instanceof Error ? error.message : "Unable to resolve case-specific derived-artifact approval permissions.");
      })
      .finally(() => { if (active) setDerivedArtifactApprovalAccessLoading(false); });
    return () => { active = false; };
  }, [activeStep, context.workspaceId, context.investigationId, context.accessPurpose, derivedArtifactApprovalAccessRefreshVersion]);

  useEffect(() => {
    if (activeStep !== "derived" || derivedArtifactApprovalAccess?.can_manage_derived_evidence !== true) {
      setDerivedArtifactContext(null);
      setDerivedArtifactContextError("");
      setDerivedArtifactContextLoading(false);
      return;
    }
    let active = true;
    setDerivedArtifactContextLoading(true);
    setDerivedArtifactContextError("");
    api.getDerivedArtifactRegistrationContext(context, inputLinkIds, artifactType)
      .then((result) => {
        if (!active) return;
        setDerivedArtifactContext(result as unknown as DerivedArtifactRegistrationContext);
      })
      .catch((error) => {
        if (!active) return;
        setDerivedArtifactContextError(error instanceof Error ? error.message : "Unable to resolve case producers and methodology provenance for the selected evidence inputs.");
      })
      .finally(() => { if (active) setDerivedArtifactContextLoading(false); });
    return () => { active = false; };
  }, [activeStep, derivedArtifactApprovalAccess?.can_manage_derived_evidence, context.workspaceId, context.investigationId, context.accessPurpose, inputLinkIds.join("|"), artifactType]);

  const currentDerivedInputsKey = inputLinkIds.join("|");
  const contextInputsKey = derivedArtifactContext?.input_evidence_link_ids?.join("|") ?? null;
  const derivedContextMatchesInputs = contextInputsKey === currentDerivedInputsKey
    && (derivedArtifactContext?.artifact_type || "") === artifactType;
  const currentDerivedArtifactContext = derivedContextMatchesInputs ? derivedArtifactContext : null;
  const selectedProducer = currentDerivedArtifactContext?.producers.find((item) => item.assignment_id === producerAssignmentId) || null;
  const resolvedMethodology = currentDerivedArtifactContext?.methodology || null;
  const createDerivedRequest = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!derivedArtifactApprovalAccess?.can_manage_derived_evidence) { setOperationError("Only an eligible Case Lead or Case Manager can create a derived-artifact request and select its producer."); return; }
    if (!selectedProducer) { setOperationError("Select a currently active, unconflicted member assigned to this investigation as the producer."); return; }
    if (!resolvedMethodology) { setOperationError(derivedArtifactContext?.methodology_resolution?.message || "Select inputs that resolve to one independently reviewed IIS-06 analytical workpaper."); return; }
    if (!inputLinkIds.length) { setOperationError("Select at least one existing IIS evidence link as a derived-artifact input."); return; }
    const availableLinkIds = new Set(links.map((item) => textValue(item, "evidence_link_id")).filter(Boolean));
    if (inputLinkIds.some((linkId) => !availableLinkIds.has(linkId))) { setOperationError("One or more selected evidence links are no longer present in the current investigation register. Refresh the registers and select the inputs again."); return; }
    const succeeded = await runAction("create-derived", () => api.createDerivedArtifactRegistrationRequest(context, {
      artifact_type: toCanonicalEnumToken(artifactType),
      title: artifactTitle,
      producer_assignment_id: producerAssignmentId,
      input_evidence_link_ids: inputLinkIds,
      limitations: splitLines(artifactLimitations),
      access_policy: {
        classification: caseAccessClassification,
        audience: splitLines(artifactAudience),
        restrictions: splitLines(artifactAccessRestrictions),
      },
      rationale: artifactRationale,
      idempotency_key: derivedArtifactIdempotencyKey,
    }), "Derived-artifact registration request created as DRAFT. Independent approval is still required.");
    if (succeeded) {
      setArtifactTitle(""); setArtifactType(""); setProducerAssignmentId(""); setInputLinkIds([]); setArtifactLimitations("");
      setArtifactAudience(""); setArtifactAccessRestrictions(""); setArtifactRationale("");
      setDerivedArtifactIdempotencyKey(makeIISIdempotencyKey("derived-artifact-request"));
    }
  };

  const requestDerivedApprovalAccess = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!derivedArtifactApprovalAccess?.can_request_approval) {
      setOperationError("The current case assignment is not eligible to request Derived Artifact approval access.");
      return;
    }
    const succeeded = await runAction("request-derived-approval-access", () => api.requestDerivedArtifactApprovalAccess(context, {
      reason: approvalAccessReason,
    }), "Investigation-scoped IIS approval access request submitted for independent Authorization review.");
    if (!succeeded) return;
    setApprovalAccessReason("");
    try {
      const refreshed = await api.getDerivedArtifactApprovalAccessContext(context);
      setDerivedArtifactApprovalAccess(refreshed as unknown as DerivedArtifactApprovalAccessContext);
    } catch (error) {
      setDerivedArtifactApprovalAccessError(error instanceof Error ? error.message : "The permission request was submitted, but its current status could not be refreshed.");
    }
  };

  const draftDerived = derivedRequests.filter((record) => textValue(record, "request_status") === "DRAFT");
  const readyDerived = derivedRequests.filter((record) => textValue(record, "request_status") === "READY_FOR_REGISTRY");
  const selectedApproval = draftDerived.find((record) => textValue(record, "derived_request_id") === approveDerivedId);
  const selectedDerivedRequest = readyDerived.find((record) => textValue(record, "derived_request_id") === reconcileDerivedId);
  const approveDerived = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!derivedArtifactApprovalAccess?.can_approve_derived_evidence) { setOperationError("An active approval grant for this exact investigation and an eligible independent Reviewer assignment are required."); return; }
    if (!selectedApproval) { setOperationError("Select a DRAFT derived-artifact request."); return; }
    const succeeded = await runAction("approve-derived", () => api.approveDerivedArtifactRegistrationRequest(context, approveDerivedId, { rationale: approvalRationale }), "Derived-artifact request approved for Registry registration.");
    if (succeeded) setApprovalRationale("");
  };
  const reconcileDerived = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const selected = selectedDerivedRegistry[0];
    if (!selectedDerivedRequest || !selected) { setOperationError("Select an approved derived-artifact request and the matching canonical Registry record."); return; }
    const succeeded = await runAction("reconcile-derived", () => api.reconcileDerivedArtifactRegistration(context, reconcileDerivedId, {
      canonical_evidence_id: selected.canonical_evidence_id,
      expected_evidence_version: selected.evidence_version,
    }), "Approved derived artifact reconciled to its canonical Evidence Registry identity.");
    if (succeeded) setSelectedDerivedRegistry([]);
  };

  const acquisitionPending = Number(acquisitionSummary.ready_for_iec ?? 0)
    + Number(acquisitionSummary.submitted ?? 0);
  const pendingPreservation = preservationRecords.filter((item) => ["REQUESTED", "RECORDED"].includes(textValue(item, "record_status"))).length;
  const pendingDerived = derivedRequests.filter((item) => ["DRAFT", "READY_FOR_REGISTRY"].includes(textValue(item, "request_status"))).length;

  const stepCounts: Record<StepKey, number> = {
    requirements: requirements.length,
    registry: links.length,
    acquisition: totalAcquisitionRequests,
    preservation: preservationRecords.length,
    derived: derivedRequests.length,
  };

  const stepContent = useMemo(() => stepDefinitions.find((item) => item.key === activeStep), [activeStep]);

  if (loading) return <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">Loading evidence coordination registers…</div>;
  if (pageError) return <div className="rounded-xl border border-red-200 bg-white p-5"><h2 className="text-sm font-bold text-red-800">Evidence coordination could not be loaded</h2><p className="mt-2 text-xs text-red-700">{pageError}</p><button type="button" className={`${secondaryButtonClass} mt-3`} onClick={() => void refreshAll()}>Retry</button></div>;

  return <div className="space-y-5">
    <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3"><div><p className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400">Institutional Investigation Centre · IIS-04</p><h1 className="mt-1 text-xl font-bold tracking-tight text-slate-950">Evidence Coordination &amp; Preservation</h1><p className="mt-2 max-w-3xl text-xs leading-5 text-slate-600">Coordinate evidence requirements, find canonical Registry records, request acquisition through IEC when needed, and govern preservation and derived-artifact registration. IIS does not acquire evidence or allocate Registry identities.</p></div><button type="button" onClick={() => { void refreshAll(true); setDerivedArtifactApprovalAccessRefreshVersion((value) => value + 1); }} className={secondaryButtonClass} disabled={refreshing || acquisitionRegisterLoading || derivedArtifactApprovalAccessLoading}>{refreshing || acquisitionRegisterLoading || derivedArtifactApprovalAccessLoading ? "Refreshing…" : "Refresh registers"}</button></div>
      <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
        {[{ label: "Requirements", value: requirements.length }, { label: "Canonical links", value: links.length }, { label: "IEC requests", value: acquisitionPending, sub: "pending" }, { label: "Preservation", value: pendingPreservation, sub: "awaiting action" }, { label: "Derived requests", value: pendingDerived, sub: "pending" }].map((item) => <div key={item.label} className="rounded-lg bg-slate-50 p-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">{item.label}</div><div className="mt-1 text-2xl font-bold tabular-nums text-slate-950">{item.value}</div>{item.sub ? <div className="text-[10px] text-slate-500">{item.sub}</div> : null}</div>)}
      </div>
    </section>

    <section className="rounded-xl border border-slate-200 bg-white p-3 shadow-sm">
      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Evidence coordination work areas">
        {stepDefinitions.map((step, index) => <button key={step.key} type="button" role="tab" aria-selected={activeStep === step.key} onClick={() => { setActiveStep(step.key); setOperationError(""); }} className={`flex min-w-[140px] flex-1 items-center gap-2 rounded-lg border px-3 py-2.5 text-left transition ${activeStep === step.key ? "border-slate-950 bg-slate-950 text-white" : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"}`}><span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[10px] font-bold ${activeStep === step.key ? "bg-white/15 text-white" : "bg-slate-100 text-slate-600"}`}>{String(index + 1).padStart(2, "0")}</span><span className="min-w-0"><span className="block text-[11px] font-bold leading-4">{step.title}</span><span className={`text-[10px] ${activeStep === step.key ? "text-slate-300" : "text-slate-500"}`}>{stepCounts[step.key]} records</span></span></button>)}
      </div>
      {stepContent ? <div className="mt-3 border-t border-slate-100 pt-3"><h2 className="text-sm font-bold text-slate-900">{stepContent.title}</h2><p className="mt-1 text-xs text-slate-500">{stepContent.description}</p></div> : null}
    </section>

    {operationError ? <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-800">{operationError}<button type="button" className="ml-3 font-bold underline" onClick={() => setOperationError("")}>Dismiss</button></div> : null}

    {activeStep === "requirements" ? <div className="grid gap-4 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)]">
      <div className="space-y-3">
        <FormPanel title="Create an evidence requirement" description="Describe the evidence need and link it to an active approved-scope question, hypothesis or (for claim-linked cases) canonical claim requirement. TTL derives the scope payload, requirement identifier, requirement code and idempotency key." onSubmit={createRequirement} submitLabel="Create evidence requirement" pending={pendingAction === "create-requirement"}>
          <div className="grid gap-3 sm:grid-cols-2"><TextInput label="Requirement title" value={requirementTitle} onChange={setRequirementTitle} required placeholder="e.g. Institutional account activity records" /><TextInput label="Evidence family" value={evidenceFamily} onChange={setEvidenceFamily} required placeholder="e.g. Account activity" /></div>
          <TextArea label="Investigative purpose" value={requirementPurpose} onChange={setRequirementPurpose} required rows={3} placeholder="Explain what this evidence should establish or help assess." />
          <div className="grid gap-3 sm:grid-cols-2"><TextArea label="Required record types" value={recordTypes} onChange={setRecordTypes} rows={3} hint="One item per line. TTL converts the entries into the request structure." placeholder={"Statement\nTransaction history"} /><TextArea label="Required data fields" value={requiredFields} onChange={setRequiredFields} rows={3} hint="One item per line." placeholder={"Transaction date\nAmount\nCurrency"} /></div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3"><div className="flex flex-wrap items-center justify-between gap-2"><h4 className="text-xs font-bold text-slate-800">Approved investigation anchor</h4><span className="rounded bg-white px-2 py-1 text-[10px] text-slate-600">Scope Version {evidenceContext.current_scope_version ?? "—"}</span></div><p className="mt-1 text-[11px] text-slate-500">The approved scope is retrieved from IIS and applied automatically. It is not editable in this form.</p><div className="mt-3 grid gap-3 sm:grid-cols-2"><SelectField label="Anchor type" value={anchorType} onChange={(value) => { setAnchorType(value); setAnchorId(""); setClaimRequirementRef(""); }} options={[{ value: "QUESTION", label: "Approved investigation question" }, { value: "HYPOTHESIS", label: "Approved investigation hypothesis" }, ...(evidenceContext.claim_id ? [{ value: "CLAIM_REQUIREMENT", label: "Canonical claim requirement" }] : [])]} />{anchorType === "CLAIM_REQUIREMENT" ? <TextInput label="Canonical claim requirement reference" value={claimRequirementRef} onChange={setClaimRequirementRef} required hint={`This investigation is linked to claim ${evidenceContext.claim_id}. Enter the exact requirement reference owned by Claim Operations; it is not an IIS-generated identifier.`} /> : <SelectField label={anchorType === "QUESTION" ? "Investigation question" : "Investigation hypothesis"} value={anchorId} onChange={setAnchorId} options={anchorOptions.map((item) => ({ value: textValue(item, anchorType === "QUESTION" ? "question_id" : "hypothesis_id"), label: `${textValue(item, anchorType === "QUESTION" ? "question_code" : "hypothesis_code")} — ${textValue(item, anchorType === "QUESTION" ? "question_text" : "title", textValue(item, "hypothesis_text"))}` }))} required disabled={!anchorOptions.length} /> }</div>{!anchorOptions.length ? <p className="mt-2 text-[11px] text-amber-700">No active anchor of this type is materialized in the current scope. Materialize or establish the approved scope questions/hypotheses before creating this requirement.</p> : null}</div>
          <div className="grid gap-3 sm:grid-cols-2"><TextInput label="Minimum evidence coverage (%)" type="number" min="0" max="100" step="1" value={coverage} onChange={setCoverage} required /><TextInput label="Minimum independent sources" type="number" min="1" max="100" step="1" value={independentSources} onChange={setIndependentSources} required /></div>
          <TextInput label="Independence expectation" value={independenceExpectation} onChange={setIndependenceExpectation} hint="Free-text expectation recorded with the requirement. Use Not specified when no specific expectation has been established." />
          <TextArea label="Known limitations" value={requirementLimitations} onChange={setRequirementLimitations} rows={2} hint="Optional; one limitation per line." /><TextInput label="Next action" value={requirementNextAction} onChange={setRequirementNextAction} placeholder="Identify eligible canonical evidence" />
        </FormPanel>
      </div>
      <div className="space-y-4">
        <FormPanel title="Assess evidence requirement" description="Record whether the requirement is met, partially met, not met, inconclusive or not required. Met is only accepted when at least one canonical evidence link exists." onSubmit={assessRequirement} submitLabel="Record assessment" pending={pendingAction === "assess-requirement"}>
          <SelectField label="Evidence requirement" value={assessmentRequirementId} onChange={setAssessmentRequirementId} options={requirements.map((item) => ({ value: textValue(item, "evidence_requirement_id"), label: `${textValue(item, "requirement_code")} — ${textValue(item, "title")}` }))} required />
          <SelectField label="Assessment outcome" value={assessmentStatus} onChange={setAssessmentStatus} options={[{ value: "MET", label: "Met" }, { value: "PARTIALLY_MET", label: "Partially met" }, { value: "NOT_MET", label: "Not met" }, { value: "INCONCLUSIVE", label: "Inconclusive" }, { value: "NOT_REQUIRED", label: "Not required" }]} required />
          <TextArea label="Assessment rationale" value={assessmentRationale} onChange={setAssessmentRationale} required rows={3} placeholder="Explain the assessment based on the evidence currently linked and any outstanding coverage." />
          <TextInput label="Next action (optional)" value={assessmentNextAction} onChange={setAssessmentNextAction} />
        </FormPanel>
        <RecordList title="Evidence requirements" records={requirements} render={(record) => <RegisterCard title={`${textValue(record, "requirement_code")} · ${textValue(record, "title")}`} status={textValue(record, "coordination_status")} reference={textValue(record, "evidence_requirement_id")}><p>{textValue(record, "purpose")}</p><p>Family: {formatIISLabel(textValue(record, "evidence_family"))} · Assessment: {formatIISLabel(textValue(record, "assessment_status", "NOT_ASSESSED"))}</p><p>Scope version: {textValue(record, "scope_version_number", "—")}</p></RegisterCard>} />
      </div>
    </div> : null}

    {activeStep === "registry" ? <div className="grid gap-4 xl:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)]">
      <FormPanel title="Link canonical Evidence Registry record" description="Search the single canonical Evidence Registry across supported acquisition origins, select an existing record and version, then describe its relationship to the selected requirement. IIS stores only the canonical identity snapshot and case-specific relationship." onSubmit={linkEvidence} submitLabel="Link canonical evidence" pending={pendingAction === "link-evidence"}>
        <SelectField label="Evidence requirement" value={linkRequirementId} onChange={(value) => { setLinkRequirementId(value); setSelectedLinkEvidence([]); setRelevanceRationale(""); }} options={requirements.filter((item) => !["NOT_REQUIRED", "CANCELLED"].includes(textValue(item, "coordination_status"))).map((item) => ({ value: textValue(item, "evidence_requirement_id"), label: `${textValue(item, "requirement_code")} — ${textValue(item, "title")}` }))} required />
        <RegistryPicker context={context} label="Canonical Evidence Discovery" selected={selectedLinkEvidence} onChange={(items) => { setSelectedLinkEvidence(items); setRelevanceRationale(""); }} requirementId={linkRequirementId || undefined} hint="Select the source, parent account/report/IEC connection, inspect the canonical record and then select its exact version. Results are compared with this evidence requirement and approved scope." />
        <div className="grid gap-3 sm:grid-cols-2"><SelectField label="Relationship type" value={relationshipType} onChange={setRelationshipType} options={["REQUIRED_FOR", "RELEVANT_TO", "SUPPORTS", "CONTRADICTS", "DERIVED_FROM", "LIMITS", "CORROBORATES", "SUPERSEDES"].map((value) => ({ value, label: formatIISLabel(value) }))} /><SelectField label="Independence assessment" value={independenceStatus} onChange={setIndependenceStatus} options={["NOT_ASSESSED", "INDEPENDENT", "DEPENDENT", "SHARED_SOURCE", "UNKNOWN"].map((value) => ({ value, label: formatIISLabel(value) }))} /></div>
        {independenceStatus !== "NOT_ASSESSED" ? <TextArea label="Independence basis" value={independenceBasis} onChange={setIndependenceBasis} required rows={2} placeholder="Explain the source relationship and why it is classified this way." /> : null}
        <TextInput label="Dependency group (optional)" value={dependencyGroup} onChange={setDependencyGroup} />
        <TextArea label="Investigator relevance rationale" value={relevanceRationale} onChange={setRelevanceRationale} required rows={3} placeholder="Explain in your own words why this specific record is relevant to the selected requirement, including any limitations you identified." hint="The system-generated relevance assessment above is separate. Record your own evidence-specific reasoning; no rationale is prefilled." />
        <p className="text-[11px] text-slate-500">TTL supplies the evidence requirement target, canonical version, link ID and audit metadata. Registry payloads are not copied into IIS.</p>
      </FormPanel>
      <section aria-label="Canonical Evidence Links" className="flex h-full min-h-0 flex-col self-stretch rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex shrink-0 items-center justify-between gap-3">
          <h3 className="text-[11px] font-bold uppercase tracking-[0.12em] text-slate-500">Canonical Evidence Links</h3>
          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold tabular-nums text-slate-600">{links.length}</span>
        </div>
        <div className="mt-3 min-h-0 flex-1 overflow-y-auto pr-1">
          {links.length ? <div className="grid content-start gap-2 md:grid-cols-2">
            {visibleEvidenceLinks.map((record, index) => <div key={textValue(record, "evidence_link_id", `${textValue(record, "canonical_evidence_id")}:${textValue(record, "evidence_version")}:${linkedEvidenceStart + index}`)}>
              <RegisterCard title={formatIISLabel(textValue(record, "evidence_type"))} status={textValue(record, "registry_lifecycle")} reference={textValue(record, "canonical_evidence_id")}>
                <p>Relationship: {formatIISLabel(textValue(record, "relationship_type"))}</p>
                <p>Independence: {formatIISLabel(textValue(record, "independence_status"))}</p>
                <p>Linked: {formatIISDateTime(record.linked_at)}</p>
              </RegisterCard>
            </div>)}
          </div> : <div className="rounded-lg border border-dashed border-slate-200 px-3 py-5 text-center text-xs text-slate-500">No canonical evidence links recorded for this investigation.</div>}
        </div>
        <div className="mt-3 flex shrink-0 items-center justify-between gap-2 border-t border-slate-100 pt-3">
          <button type="button" className={secondaryButtonClass} disabled={activeLinkedEvidencePage <= 1} onClick={() => setLinkedEvidencePage((current) => Math.max(1, Math.min(current, linkedEvidencePageCount) - 1))}>Previous</button>
          <p className="text-center text-[10px] text-slate-500" aria-live="polite">
            {links.length ? `Page ${activeLinkedEvidencePage} of ${linkedEvidencePageCount} · Showing ${linkedEvidenceStart + 1}–${Math.min(linkedEvidenceStart + visibleEvidenceLinks.length, links.length)} of ${links.length}` : "Page 1 of 1 · No linked evidence"}
          </p>
          <button type="button" className={secondaryButtonClass} disabled={activeLinkedEvidencePage >= linkedEvidencePageCount} onClick={() => setLinkedEvidencePage((current) => Math.min(linkedEvidencePageCount, Math.min(current, linkedEvidencePageCount) + 1))}>Next</button>
        </div>
      </section>
    </div> : null}

    {activeStep === "acquisition" ? <div className="space-y-5">
      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">IEC acquisition lifecycle</p>
            <h3 className="mt-1 text-sm font-bold text-slate-950">Move an evidence gap through governed acquisition</h3>
            <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-600">IIS prepares the intent, records the authorized IEC handoff, then reconciles the actual IEC response against canonical Registry records. IIS does not dispatch or acquire evidence.</p>
          </div>
          <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[10px] font-semibold tabular-nums text-slate-600">{totalAcquisitionRequests} total requests</span>
        </div>
        <div className="mt-4 grid gap-3 md:grid-cols-3">
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="flex items-center justify-between gap-2"><span className="text-[10px] font-bold uppercase tracking-wide text-slate-500">01 · Prepare</span><span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold text-slate-600">{totalAcquisitionRequests} intents</span></div>
            <p className="mt-2 text-xs font-semibold text-slate-900">Evidence gap and approved workplan</p>
            <p className="mt-1 text-[11px] leading-4 text-slate-500">Create an IIS intent for a requirement that existing canonical evidence cannot adequately meet.</p>
            <p className="mt-2 text-[10px] font-semibold text-slate-700">{approvedWorkplan ? `Current workplan v${evidenceContext.current_workplan_version} recorded` : "Approved IIS-03 workplan required"}</p>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="flex items-center justify-between gap-2"><span className="text-[10px] font-bold uppercase tracking-wide text-slate-500">02 · Submit</span><span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold text-slate-600">{readyIecRequests.length + submittedIecRequests.length} active</span></div>
            <p className="mt-2 text-xs font-semibold text-slate-900">External IEC handoff</p>
            <p className="mt-1 text-[11px] leading-4 text-slate-500">After the authorized handoff, record the actual IEC request ID against the TTL-generated correlation ID.</p>
            <p className="mt-2 text-[10px] font-semibold text-slate-700">{readyIecRequests.length} awaiting submission · {submittedIecRequests.length} submitted</p>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="flex items-center justify-between gap-2"><span className="text-[10px] font-bold uppercase tracking-wide text-slate-500">03 · Reconcile</span><span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold text-slate-600">{terminalIecCount} terminal</span></div>
            <p className="mt-2 text-xs font-semibold text-slate-900">Actual response and Registry reconciliation</p>
            <p className="mt-1 text-[11px] leading-4 text-slate-500">Record completed, partial or failed outcomes and reference exact canonical evidence and source-metric records.</p>
            <p className="mt-2 text-[10px] font-semibold text-slate-700">{completedIecCount} completed · {partialIecCount} partial · {failedIecCount} failed</p>
          </div>
        </div>
      </section>

      <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs leading-5 text-amber-900"><strong>Ownership and authority boundary:</strong> IIS prepares and records acquisition intent only. IEC owns source authorization, dispatch and execution. A submitted request must use the actual IEC-generated request ID. Reconciliation may reference only records already registered in the canonical Evidence Registry.</div>

      <section className="space-y-3">
        <div className="flex items-start gap-3">
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-slate-950 text-[11px] font-bold text-white">01</span>
          <div><h3 className="text-sm font-bold text-slate-950">Prepare acquisition intent</h3><p className="mt-1 text-xs leading-5 text-slate-500">Identify the specific evidence gap, select an existing IEC institution profile and connection, and create an IIS intent. This does not send a request to IEC.</p></div>
        </div>
        <div className="grid gap-4 xl:grid-cols-2">
          <FormPanel title="Prepare IEC acquisition intent" description="Use this only after reviewing the canonical evidence already linked to the selected requirement. Preparation is gated by the current approved IIS-03 workplan." onSubmit={prepareIecIntent} submitLabel="Prepare acquisition intent" pending={pendingAction === "prepare-iec"} disabled={!approvedWorkplan} note={!approvedWorkplan ? "No current approved workplan reference is available. Complete IIS-03 approval before preparing an acquisition intent; the backend independently verifies approval." : "The institutional profile and system connection are selected from read-only IEC catalogues. Listing a connection does not authorize acquisition."}>
            <SelectField label="Evidence requirement" value={intentRequirementId} onChange={setIntentRequirementId} options={requirements.filter((item) => !["NOT_REQUIRED", "CANCELLED"].includes(textValue(item, "coordination_status"))).map((item) => ({ value: textValue(item, "evidence_requirement_id"), label: `${textValue(item, "requirement_code")} — ${textValue(item, "title")}` }))} required />
            <SelectField label="Institutional profile" value={profileId} onChange={setProfileId} options={profiles.map((item) => ({ value: item.institutional_profile_id, label: `${item.legal_name} · ${formatIISLabel(item.institution_type)}` }))} required disabled={profilesLoading || !profiles.length} hint={profilesLoading ? "Loading existing IEC profiles…" : profileError || "Select an existing IEC institution profile. IIS does not create or authorize profiles here."} />
            <SelectField label="System connection" value={systemId} onChange={setSystemId} options={systems.map((item) => ({ value: item.system_connection_id, label: `${item.system_name} · ${item.vendor_name} · ${formatIISLabel(item.state)}` }))} required disabled={!profileId || systemsLoading || !systems.length} hint={systemsLoading ? "Loading the selected profile's system connections…" : "The connection catalogue is read-only. Connection visibility is not proof of acquisition authorization or execution capability."} />
            {profileError ? <div role="alert" className="flex flex-wrap items-center justify-between gap-2"><p className="text-xs text-red-700">{profileError}</p><button type="button" className={secondaryButtonClass} onClick={() => { setProfileError(""); setProfilesLoaded(false); }}>Retry IEC profile catalogue</button></div> : null}
            {systemError ? <div role="alert" className="flex flex-wrap items-center justify-between gap-2"><p className="text-xs text-red-700">{systemError}</p><button type="button" className={secondaryButtonClass} onClick={() => setSystemRetryCount((value) => value + 1)}>Retry system connection catalogue</button></div> : null}
          </FormPanel>
          <aside className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="flex items-center justify-between gap-2"><h4 className="text-xs font-bold text-slate-900">Evidence-gap checkpoint</h4><span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600">Context only</span></div>
            {intentRequirement ? <div className="mt-3 space-y-3">
              <div><p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">{textValue(intentRequirement, "requirement_code")}</p><p className="mt-1 text-sm font-semibold text-slate-900">{textValue(intentRequirement, "title")}</p><p className="mt-1 text-xs leading-5 text-slate-600">{textValue(intentRequirement, "purpose", "No requirement purpose was supplied.")}</p></div>
              <div className="grid grid-cols-2 gap-2">
                <div className="rounded-lg bg-slate-50 p-3"><p className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">Existing links</p><p className="mt-1 text-xl font-bold tabular-nums text-slate-950">{intentRequirementLinks.length}</p></div>
                <div className="rounded-lg bg-slate-50 p-3"><p className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">Requirement state</p><p className="mt-1 text-xs font-bold text-slate-800">{formatIISLabel(textValue(intentRequirement, "coordination_status", "OPEN"))}</p></div>
              </div>
              <div><p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Required record types</p><p className="mt-1 text-xs text-slate-700">{arrayValue(intentRequirement, "record_types_json").map(formatIISLabel).join(" · ") || "Not specified"}</p></div>
              <div><p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Required fields</p><p className="mt-1 text-xs text-slate-700">{arrayValue(intentRequirement, "required_fields_json").map(formatIISLabel).join(" · ") || "Not specified"}</p></div>
              <div><p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Currently linked evidence types</p><p className="mt-1 text-xs text-slate-700">{intentLinkedEvidenceTypes.join(" · ") || "No canonical evidence links are attached to this requirement."}</p></div>
              {arrayValue(intentRequirement, "limitations_json").length ? <div className="rounded-lg border border-amber-200 bg-amber-50 p-3"><p className="text-[10px] font-semibold uppercase tracking-wide text-amber-800">Recorded limitations</p><ul className="mt-1 list-disc space-y-1 pl-4 text-[11px] leading-4 text-amber-900">{arrayValue(intentRequirement, "limitations_json").map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul></div> : null}
            </div> : <div className="mt-3 rounded-lg border border-dashed border-slate-200 px-3 py-8 text-center"><p className="text-xs font-medium text-slate-700">Select an evidence requirement to inspect its current context.</p><p className="mt-1 text-[11px] text-slate-500">Existing links, requested record types, required fields and recorded limitations will appear here.</p></div>}
            <p className="mt-3 rounded-lg bg-slate-50 p-3 text-[11px] leading-5 text-slate-600">This checkpoint summarizes recorded requirement and link data. It does not automatically determine evidence sufficiency or authorize acquisition. Confirm that existing canonical evidence cannot adequately meet the requirement before preparing an intent.</p>
          </aside>
        </div>
      </section>

      <section className="space-y-3">
        <div className="flex items-start gap-3">
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-slate-950 text-[11px] font-bold text-white">02</span>
          <div><h3 className="text-sm font-bold text-slate-950">Execute through IEC and automatically correlate its response</h3><p className="mt-1 text-xs leading-5 text-slate-500">Use the persisted IIS intent to call IEC&apos;s existing general-acquisition endpoint. IEC independently authorizes and executes acquisition; IIS receives the IEC v1.1 response and verifies its identity and canonical Registry references.</p></div>
        </div>
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(280px,0.65fr)]">
          <FormPanel title="Execute IEC acquisition & reconcile" description="This is an explicit acquisition command. It uses the exact persisted idempotency and correlation tokens; IEC applies its own source grants, capabilities, runtime activation and route policy before any acquisition." onSubmit={executeAndCorrelateIec} submitLabel="Execute IEC acquisition & reconcile" pending={pendingAction === "execute-iec"} disabled={!readyIecRequests.length || !selectedSubmission} note={!readyIecRequests.length ? "No prepared IIS intents are awaiting IEC execution." : "If the network is interrupted after IEC completes, retry this same prepared intent. IEC's idempotent response allows IIS to finish correlation without creating a second acquisition."}>
            <SelectField label="Prepared IIS acquisition intent" value={submissionRequestId} onChange={setSubmissionRequestId} options={readyIecRequests.map((item) => { const requirement = requirements.find((candidate) => textValue(candidate, "evidence_requirement_id") === textValue(item, "evidence_requirement_id")); return { value: textValue(item, "acquisition_request_id"), label: `${textValue(requirement, "requirement_code", shortId(textValue(item, "evidence_requirement_id")))} · ${formatIISLabel(textValue(item, "request_status"))}` }; })} required />
            {selectedSubmission ? <div className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3 text-[11px] text-slate-600">
              <div><span className="font-semibold text-slate-800">IIS intent:</span> <span className="break-all font-mono">{textValue(selectedSubmission, "acquisition_request_id")}</span></div>
              <div><span className="font-semibold text-slate-800">Requirement:</span> {textValue(selectedSubmissionRequirement, "title", shortId(textValue(selectedSubmission, "evidence_requirement_id")))}</div>
              <div><span className="font-semibold text-slate-800">Institutional profile:</span> {selectedSubmissionProfile?.legal_name || shortId(textValue(selectedSubmission, "institutional_profile_id"))}</div>
              <div><span className="font-semibold text-slate-800">System connection:</span> {selectedSubmissionSystem ? `${selectedSubmissionSystem.system_name} · ${selectedSubmissionSystem.vendor_name}` : shortId(textValue(selectedSubmission, "system_connection_id"))}</div>
              {textValue(selectedSubmission, "iec_endpoint_path") ? <div><span className="font-semibold text-slate-800">IEC endpoint:</span> <span className="break-all font-mono">{textValue(selectedSubmission, "iec_endpoint_path")}</span></div> : null}
              <div><span className="font-semibold text-slate-800">Prepared correlation:</span> <span className="break-all font-mono">{textValue(selectedSubmission, "correlation_id")}</span></div>
            </div> : null}
          </FormPanel>
          <aside className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <h4 className="text-xs font-bold text-slate-900">Execution and correlation controls</h4>
            <div className="mt-3 space-y-2">
              <div className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2"><span className="text-[11px] text-slate-600">Ready for IEC execution</span><strong className="text-sm tabular-nums text-slate-900">{readyIecRequests.length}</strong></div>
              <div className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2"><span className="text-[11px] text-slate-600">Externally submitted / awaiting recovery</span><strong className="text-sm tabular-nums text-slate-900">{submittedIecRequests.length}</strong></div>
            </div>
            <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3"><p className="text-[11px] font-semibold text-amber-900">IEC remains the execution owner</p><p className="mt-1 text-[11px] leading-5 text-amber-900">The workbench invokes IEC&apos;s authenticated API; it does not call provider adapters or write to the Registry. IEC independently enforces its acquisition-management capability, entitlement, source grant, capability snapshot, runtime activation and route policy.</p></div>
            <p className="mt-3 text-[11px] leading-5 text-slate-500">IIS independently enforces case-level COORDINATE_EVIDENCE authorization, validates the exact IEC response identity and reads canonical Registry records before writing case links and audit events. Users without IEC acquisition permission can use the separately controlled external handoff below.</p>
          </aside>
        </div>
      </section>

      <section className="space-y-3">
        <div className="flex items-start gap-3">
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-slate-950 text-[11px] font-bold text-white">03</span>
          <div><h3 className="text-sm font-bold text-slate-950">External IEC submission fallback</h3><p className="mt-1 text-xs leading-5 text-slate-500">Use this route when an authorized IEC operator or institution completes acquisition outside this workbench, or for legacy external submissions. Record only the actual IEC-generated request ID.</p></div>
        </div>
        <div className="grid gap-4 xl:grid-cols-2">
          <FormPanel title="Record externally submitted IEC request" description="Fallback for an authorized external IEC handoff. Select the prepared intent and enter the exact request ID returned by IEC." onSubmit={markIecSubmitted} submitLabel="Record IEC submission" pending={pendingAction === "mark-iec-submitted"} disabled={!readyIecRequests.length || !selectedSubmission} note={!readyIecRequests.length ? "No prepared intents are currently awaiting an IEC submission reference." : "Do not enter the IIS intent ID or TTL correlation ID as the IEC request ID."}>
            <SelectField label="Prepared IIS acquisition intent" value={submissionRequestId} onChange={setSubmissionRequestId} options={readyIecRequests.map((item) => { const requirement = requirements.find((candidate) => textValue(candidate, "evidence_requirement_id") === textValue(item, "evidence_requirement_id")); return { value: textValue(item, "acquisition_request_id"), label: `${textValue(requirement, "requirement_code", shortId(textValue(item, "evidence_requirement_id")))} · ${formatIISLabel(textValue(item, "request_status"))}` }; })} required />
            {selectedSubmission ? <div className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3 text-[11px] text-slate-600">
              <div><span className="font-semibold text-slate-800">IIS intent:</span> <span className="break-all font-mono">{textValue(selectedSubmission, "acquisition_request_id")}</span></div>
              <div><span className="font-semibold text-slate-800">Requirement:</span> {textValue(selectedSubmissionRequirement, "title", shortId(textValue(selectedSubmission, "evidence_requirement_id")))}</div>
              <div><span className="font-semibold text-slate-800">Institutional profile:</span> {selectedSubmissionProfile?.legal_name || shortId(textValue(selectedSubmission, "institutional_profile_id"))}</div>
              <div><span className="font-semibold text-slate-800">System connection:</span> {selectedSubmissionSystem ? `${selectedSubmissionSystem.system_name} · ${selectedSubmissionSystem.vendor_name}` : shortId(textValue(selectedSubmission, "system_connection_id"))}</div>
              {textValue(selectedSubmission, "iec_endpoint_path") ? <div><span className="font-semibold text-slate-800">IEC endpoint:</span> <span className="break-all font-mono">{textValue(selectedSubmission, "iec_endpoint_path")}</span></div> : null}
              <div><span className="font-semibold text-slate-800">Created:</span> {formatIISDateTime(selectedSubmission.created_at)}</div>
            </div> : null}
            <div className="rounded-lg border border-slate-200 bg-white p-3"><span className={labelClass}>TTL-generated correlation ID</span><p className="break-all font-mono text-[11px] text-slate-700">{selectedSubmission ? textValue(selectedSubmission, "correlation_id", "Not available — refresh the register") : "Select a prepared request"}</p></div>
            <TextInput label="Actual IEC request ID" value={externalIecRequestId} onChange={setExternalIecRequestId} required placeholder="Paste the request ID returned by IEC" hint="Enter the external IEC identifier exactly as returned. It is not generated or allocated by IIS." />
          </FormPanel>
          <aside className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <h4 className="text-xs font-bold text-slate-900">Submission controls</h4>
            <div className="mt-3 space-y-2">
              <div className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2"><span className="text-[11px] text-slate-600">Awaiting IEC reference</span><strong className="text-sm tabular-nums text-slate-900">{readyIecRequests.length}</strong></div>
              <div className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2"><span className="text-[11px] text-slate-600">Recorded as submitted</span><strong className="text-sm tabular-nums text-slate-900">{submittedIecRequests.length}</strong></div>
            </div>
            <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3"><p className="text-[11px] font-semibold text-amber-900">Handoff is external to IIS</p><p className="mt-1 text-[11px] leading-5 text-amber-900">First complete the authorized IEC handoff using the approved institutional process. Return here only after IEC has issued its actual request ID. Recording that ID changes the IIS request to SUBMITTED; it does not send anything to IEC.</p></div>
            <p className="mt-3 text-[11px] leading-5 text-slate-500">TTL maintains the correlation between the prepared IIS intent and the external IEC request. The correlation value is inherited from the stored intent and cannot be manually replaced.</p>
          </aside>
        </div>
      </section>

      <section className="space-y-3">
        <div className="flex items-start gap-3">
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-slate-950 text-[11px] font-bold text-white">04</span>
          <div><h3 className="text-sm font-bold text-slate-950">Manual result reconciliation and recovery</h3><p className="mt-1 text-xs leading-5 text-slate-500">Use this path for requests submitted through the external fallback or earlier manual process. New requests completed through automatic correlation are reconciled in the execution step.</p></div>
        </div>
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(280px,0.65fr)]">
          <FormPanel title="Reconcile externally submitted IEC result" description="Only a SUBMITTED request can use manual recovery. Request, workspace, profile, connection and correlation identities are inherited from the stored IIS intent and checked by the backend." onSubmit={reconcileIec} submitLabel="Reconcile IEC result" pending={pendingAction === "reconcile-iec"} disabled={!selectedReconcile} note={!submittedIecRequests.length ? "No submitted IEC requests are awaiting reconciliation." : "COMPLETED responses require at least one exact canonical Registry record. PARTIAL responses without references must preserve an IEC-reported limitation or error. FAILED responses must not claim registered records."}>
            <SelectField label="Submitted IIS acquisition request" value={reconcileIecRequestId} onChange={setReconcileIecRequestId} options={submittedIecRequests.map((item) => { const requirement = requirements.find((candidate) => textValue(candidate, "evidence_requirement_id") === textValue(item, "evidence_requirement_id")); return { value: textValue(item, "acquisition_request_id"), label: `${textValue(requirement, "requirement_code", shortId(textValue(item, "evidence_requirement_id")))} · IEC ${shortId(textValue(item, "iec_request_id"))}` }; })} required />
            {selectedReconcile ? <div className="grid gap-2 rounded-lg border border-slate-200 bg-slate-50 p-3 text-[10px] text-slate-600 sm:grid-cols-2">
              <p><span className="font-semibold text-slate-800">Requirement:</span> {textValue(selectedReconcileRequirement, "title", shortId(textValue(selectedReconcile, "evidence_requirement_id")))}</p>
              <p><span className="font-semibold text-slate-800">IIS intent:</span> <span className="break-all font-mono">{shortId(textValue(selectedReconcile, "acquisition_request_id"))}</span></p>
              <p><span className="font-semibold text-slate-800">IEC request:</span> <span className="break-all font-mono">{textValue(selectedReconcile, "iec_request_id")}</span></p>
              <p><span className="font-semibold text-slate-800">Correlation:</span> <span className="break-all font-mono">{textValue(selectedReconcile, "correlation_id")}</span></p>
              <p><span className="font-semibold text-slate-800">Profile:</span> <span className="break-all font-mono">{shortId(textValue(selectedReconcile, "institutional_profile_id"))}</span></p>
              <p><span className="font-semibold text-slate-800">Connection:</span> <span className="break-all font-mono">{shortId(textValue(selectedReconcile, "system_connection_id"))}</span></p>
            </div> : null}
            <SelectField label="IEC result status" value={iecResultStatus} onChange={setIecResultStatus} options={[{ value: "COMPLETED", label: "Completed — response complete" }, { value: "PARTIAL", label: "Partial — response has limitations" }, { value: "FAILED", label: "Failed — no evidence returned" }]} required />
            {iecResultStatus !== "FAILED" ? <div className="space-y-3">
              <section className="rounded-lg border border-slate-200 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2"><div><h4 className="text-xs font-bold text-slate-900">Evidence artifacts returned by IEC</h4><p className="mt-1 text-[11px] leading-4 text-slate-500">Select registered reports, statements, transaction histories or other evidence artifacts explicitly returned by this IEC response. SOURCE_METRIC records are excluded.</p></div><span className="rounded-full bg-slate-100 px-2 py-1 text-[10px] font-semibold tabular-nums text-slate-700">{selectedReconcileEvidenceCount} selected</span></div>
                <div className="mt-3"><RegistryPicker context={context} label="Canonical evidence references" selected={iecEvidenceRefs} onChange={setIecEvidenceRefs} multiple excludeEvidenceType="SOURCE_METRIC" requirementId={selectedReconcile ? textValue(selectedReconcile, "evidence_requirement_id") : undefined} hint="Find and inspect the exact registered evidence version returned by IEC. Selection here does not create a new Registry record." /></div>
              </section>
              <section className="rounded-lg border border-slate-200 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2"><div><h4 className="text-xs font-bold text-slate-900">Registered source metric observations</h4><p className="mt-1 text-[11px] leading-4 text-slate-500">Select canonical SOURCE_METRIC records reported by IEC. These are source metrics, not acquired evidence artifacts.</p></div><span className="rounded-full bg-slate-100 px-2 py-1 text-[10px] font-semibold tabular-nums text-slate-700">{selectedReconcileMetricCount} selected</span></div>
                <div className="mt-3"><RegistryPicker context={context} label="Canonical source metric references" selected={iecMetricRefs} onChange={setIecMetricRefs} multiple evidenceType="SOURCE_METRIC" hint="Only canonical SOURCE_METRIC records are eligible in this selector. Inspect each exact registered version." /></div>
              </section>
            </div> : <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-[11px] leading-5 text-red-800">A failed IEC response must not claim registered evidence or source metrics. Keep both reference collections empty and record the limitations returned by IEC.</div>}
            <TextArea label="Limitations reported by IEC" value={iecLimitations} onChange={setIecLimitations} rows={3} hint={iecResultStatus === "PARTIAL" ? "Describe missing records, unavailable fields, coverage gaps or other limitations reported by IEC. One limitation per line." : "Record any limitation or failure reason reported by IEC. One limitation per line."} placeholder="Enter limitations reported by IEC; do not infer or invent them." />
            <p className="text-[11px] text-slate-500">The current IEC response contract provides request and correlation identities but no separate result ID. TTL does not invent one. Reconciled evidence references are checked against the canonical Registry before IIS records the result.</p>
          </FormPanel>
          <aside className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <h4 className="text-xs font-bold text-slate-900">Reconciliation readiness</h4>
            <div className="mt-3 space-y-2">
              <div className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2"><span className="text-[11px] text-slate-600">Evidence artifacts selected</span><strong className="text-sm tabular-nums text-slate-900">{selectedReconcileEvidenceCount}</strong></div>
              <div className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2"><span className="text-[11px] text-slate-600">Source metrics selected</span><strong className="text-sm tabular-nums text-slate-900">{selectedReconcileMetricCount}</strong></div>
              <div className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2"><span className="text-[11px] text-slate-600">Limitations entered</span><strong className="text-sm tabular-nums text-slate-900">{splitLines(iecLimitations).length}</strong></div>
            </div>
            <div className="mt-3 rounded-lg border border-slate-200 p-3">
              <p className="text-[11px] font-semibold text-slate-800">Current submission</p>
              <p className="mt-1 text-[11px] leading-5 text-slate-600">{selectedReconcile ? `IEC ${shortId(textValue(selectedReconcile, "iec_request_id"))} · ${formatIISLabel(textValue(selectedReconcile, "request_status"))}` : "Select a submitted request to begin reconciliation."}</p>
            </div>
            <p className="mt-3 text-[11px] leading-5 text-slate-500">Reconciliation records what IEC actually returned. It does not, by itself, establish that the returned records satisfy the investigation requirement, are sufficient, or are independent.</p>
          </aside>
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div><h3 className="text-sm font-bold text-slate-950">IEC acquisition register</h3><p className="mt-1 text-xs leading-5 text-slate-500">The register records IIS intents, external IEC submission references and reconciled outcomes. Terminal results remain visible for the investigation audit trail.</p></div>
          <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[10px] font-semibold tabular-nums text-slate-600">{totalAcquisitionRequests} records</span>
        </div>
        {acquisitionRegisterError ? <p role="alert" className="mt-3 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-800">Acquisition register could not be loaded: {acquisitionRegisterError}</p> : null}
        {acquisitionRegisterLoading ? <p role="status" className="mt-4 rounded-lg border border-slate-200 bg-slate-50 px-4 py-6 text-center text-xs text-slate-500">Loading acquisition register…</p> : null}
        {!acquisitionRegisterLoading && acquisitionRegisterRecords.length ? <div className="mt-4 space-y-3">
          {acquisitionRegisterRecords.map((record, index) => {
            const status = textValue(record, "request_status", "UNKNOWN");
            const requirement = requirements.find((candidate) => textValue(candidate, "evidence_requirement_id") === textValue(record, "evidence_requirement_id"));
            const evidenceRefs = arrayValue(record, "registered_evidence_refs_json");
            const metricRefs = arrayValue(record, "registered_source_metric_refs_json");
            const limitations = arrayValue(record, "limitations_json");
            const normalizedLimitations = limitations.map(formatIECLimitation);
            const incompleteSourceCodes = new Set([
              "INSTITUTIONAL_SOURCE_RESULT_PARTIAL_OR_PAGINATION_INCOMPLETE",
              "SOURCE_CURSOR_REMAINS_FOR_SUBSEQUENT_BOUNDED_PAGE",
            ]);
            const sourceCoverageIncomplete = status === "PARTIAL" || limitations.some((item) => incompleteSourceCodes.has(item.trim().toUpperCase()));
            const sourceCoverageLabel = sourceCoverageIncomplete
              ? "Source coverage incomplete"
              : limitations.length
                ? "Limitations recorded"
                : status === "COMPLETED"
                  ? "No source limitation recorded"
                  : "Not yet assessed";
            const isTerminal = ["COMPLETED", "PARTIAL", "FAILED", "CANCELLED"].includes(status);
            return <article key={textValue(record, "acquisition_request_id", String(index))} className="rounded-lg border border-slate-200 p-3">
              <div className="flex flex-wrap items-start justify-between gap-2"><div className="min-w-0"><p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">{textValue(requirement, "requirement_code", "Evidence requirement")}</p><h4 className="mt-1 text-xs font-bold text-slate-900">{textValue(requirement, "title", shortId(textValue(record, "evidence_requirement_id")))}</h4><p className="mt-1 break-all font-mono text-[10px] text-slate-400">{textValue(record, "acquisition_request_id")}</p></div><span className={`rounded-md border px-2 py-1 text-[9px] font-bold uppercase tracking-wide ${status === "COMPLETED" ? "border-emerald-200 bg-emerald-50 text-emerald-800" : status === "PARTIAL" ? "border-amber-200 bg-amber-50 text-amber-800" : status === "FAILED" || status === "CANCELLED" ? "border-red-200 bg-red-50 text-red-800" : "border-slate-200 bg-slate-50 text-slate-700"}`}>{formatIISLabel(status)}</span></div>
              <div className="mt-3 grid gap-2 text-[10px] text-slate-600 sm:grid-cols-2 xl:grid-cols-4">
                <p><span className="font-semibold text-slate-800">Profile:</span> {shortId(textValue(record, "institutional_profile_id"))}</p>
                <p><span className="font-semibold text-slate-800">Connection:</span> {shortId(textValue(record, "system_connection_id"))}</p>
                <p><span className="font-semibold text-slate-800">IEC request:</span> {textValue(record, "iec_request_id", "Not submitted")}</p>
                <p><span className="font-semibold text-slate-800">Correlation:</span> {shortId(textValue(record, "correlation_id"))}</p>
                <p><span className="font-semibold text-slate-800">Created:</span> {formatIISDateTime(record.created_at)}</p>
                <p><span className="font-semibold text-slate-800">Submitted:</span> {formatIISDateTime(record.submitted_at)}</p>
                <p><span className="font-semibold text-slate-800">Completed:</span> {formatIISDateTime(record.completed_at)}</p>
                <p><span className="font-semibold text-slate-800">IIS dispatch:</span> No</p>
              </div>
              {isTerminal ? <div className="mt-3 flex flex-wrap gap-2 text-[10px] font-medium text-slate-600"><span className="rounded-full bg-slate-100 px-2 py-1">{evidenceRefs.length} evidence references</span><span className="rounded-full bg-slate-100 px-2 py-1">{metricRefs.length} source metric references</span><span className="rounded-full bg-slate-100 px-2 py-1">{limitations.length} limitations recorded</span></div> : null}
              <div className={`mt-2 inline-flex rounded-full px-2 py-1 text-[10px] font-semibold ${sourceCoverageIncomplete ? "bg-amber-100 text-amber-900" : "bg-slate-100 text-slate-700"}`}>Source coverage: {sourceCoverageLabel}</div>
              {limitations.length ? <div className="mt-2 rounded-lg bg-amber-50 p-3"><p className="text-[10px] font-semibold uppercase tracking-wide text-amber-800">IEC-reported limitations</p><ul className="mt-1 list-disc space-y-1 pl-4 text-[11px] leading-4 text-amber-900">{normalizedLimitations.map((item, limitationIndex) => <li key={`${limitationIndex}-${item}`}>{item}</li>)}</ul></div> : null}
            </article>;
          })}
        </div> : null}
        {!acquisitionRegisterLoading && totalAcquisitionRequests === 0 ? <div className="mt-4 rounded-lg border border-dashed border-slate-200 px-4 py-8 text-center"><p className="text-xs font-medium text-slate-700">No IEC acquisition intents have been prepared for this investigation.</p><p className="mt-1 text-[11px] text-slate-500">Once an approved workplan exists and an evidence gap is confirmed, prepared intents will be tracked here through submission and reconciliation.</p></div> : null}
        {!acquisitionRegisterLoading && totalAcquisitionRequests > 0 && acquisitionRegisterPagination ? <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3">
          <div className="flex items-center gap-2">
            <label htmlFor="iis-acquisition-register-page-size" className="text-[10px] font-medium text-slate-600">Rows per page</label>
            <select id="iis-acquisition-register-page-size" className="rounded-md border border-slate-300 bg-white px-2 py-1.5 text-[11px] text-slate-700" value={acquisitionRegisterPageSize} onChange={(event) => { setAcquisitionRegisterPageSize(Number(event.target.value) as 10 | 25 | 50); setAcquisitionRegisterPage(1); }}>
              <option value={10}>10</option><option value={25}>25</option><option value={50}>50</option>
            </select>
          </div>
          <p className="text-center text-[10px] text-slate-500" aria-live="polite">
            Showing {(acquisitionRegisterPagination.page - 1) * acquisitionRegisterPagination.page_size + 1}–{Math.min((acquisitionRegisterPagination.page - 1) * acquisitionRegisterPagination.page_size + acquisitionRegisterRecords.length, acquisitionRegisterPagination.total_records)} of {acquisitionRegisterPagination.total_records} records · Page {acquisitionRegisterPagination.page} of {acquisitionRegisterPagination.total_pages}
          </p>
          <div className="flex items-center gap-2">
            <button type="button" className={secondaryButtonClass} disabled={!acquisitionRegisterPagination.has_previous || acquisitionRegisterLoading} onClick={() => setAcquisitionRegisterPage((current) => Math.max(1, current - 1))}>Previous</button>
            <button type="button" className={secondaryButtonClass} disabled={!acquisitionRegisterPagination.has_next || acquisitionRegisterLoading} onClick={() => setAcquisitionRegisterPage((current) => current + 1)}>Next</button>
          </div>
        </div> : null}
      </section>
    </div> : null}

    {activeStep === "preservation" ? <div className="space-y-4">
      <div className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-xs leading-5 text-slate-700">Preservation records represent IIS handling instructions and recorded lifecycle events. Creating an IIS record does not assert that an external provider or Evidence Registry changed custody, retention or integrity state.</div>
      <div className="grid gap-4 xl:grid-cols-2">
        <FormPanel title="Create preservation / handling record" description="Choose an existing IIS evidence link and record a governed handling instruction. TTL inherits the canonical evidence identity and generates the preservation record ID." onSubmit={createPreservation} submitLabel="Create preservation record" pending={pendingAction === "create-preservation"}>
          <SelectField label="Linked canonical evidence" value={preservationLinkId} onChange={setPreservationLinkId} options={links.map((item) => ({ value: textValue(item, "evidence_link_id"), label: `${formatIISLabel(textValue(item, "evidence_type"))} · ${shortId(textValue(item, "canonical_evidence_id"))}` }))} required />
          <SelectField label="Preservation action" value={preservationAction} onChange={setPreservationAction} options={["PRESERVATION_INSTRUCTION", "ACCESS_RESTRICTION", "COPY_VERIFICATION", "CUSTODY_TRANSFER", "RETENTION_REVIEW", "HOLD_RELEASE"].map((value) => ({ value, label: formatIISLabel(value) }))} required />
          <TextArea label="Reason" value={preservationReason} onChange={setPreservationReason} required rows={2} placeholder="Explain why this handling or preservation measure is required." />
          <TextArea label="Handling instruction" value={handlingInstruction} onChange={setHandlingInstruction} required rows={3} placeholder="Describe the specific handling, retention or access instruction." />
          <TextArea label="Restricted access requirements" value={restrictedRequirements} onChange={setRestrictedRequirements} rows={2} hint="Optional; one requirement per line." />
          {preservationAction === "CUSTODY_TRANSFER" ? <div className="rounded-lg border border-amber-200 bg-amber-50 p-3"><p className="mb-3 text-xs font-bold text-amber-900">Custody transfer details required</p><div className="grid gap-3 sm:grid-cols-2"><TextInput label="Transfer from" value={transferFrom} onChange={setTransferFrom} required /><TextInput label="Transfer to" value={transferTo} onChange={setTransferTo} required /><TextInput label="Transfer occurred at" type="datetime-local" value={transferAt} onChange={setTransferAt} required /></div><p className="mt-2 text-[10px] text-amber-800">TTL converts the local date/time to a timezone-aware timestamp before submission.</p></div> : null}
          <p className="text-[11px] text-slate-500">Integrity starts as Not assessed. The idempotency key, preservation ID and evidence identity are generated or inherited by TTL.</p>
        </FormPanel>
        <FormPanel title="Update preservation status" description="Append a permitted next action to an existing preservation record. Independent verification uses the separate verification operation below." onSubmit={updatePreservation} submitLabel="Append preservation event" pending={pendingAction === "update-preservation"} disabled={!chosenPreservation || !allowedPreservationTransitions.length}>
          <SelectField label="Preservation record" value={updatePreservationId} onChange={(value) => { setUpdatePreservationId(value); setPreservationNextStatus(""); }} options={preservationRecords.map((item) => ({ value: textValue(item, "preservation_record_id"), label: `${formatIISLabel(textValue(item, "action_type"))} · ${formatIISLabel(textValue(item, "record_status"))} · ${shortId(textValue(item, "preservation_record_id"))}` }))} required />
          <SelectField label="Permitted next status" value={preservationNextStatus} onChange={setPreservationNextStatus} options={allowedPreservationTransitions.map((value) => ({ value, label: formatIISLabel(value) }))} required disabled={!allowedPreservationTransitions.length} hint={!allowedPreservationTransitions.length ? "No ordinary transition is available for the selected record. Verified records must use independent verification; terminal states cannot be changed." : undefined} />
          <TextArea label="Action detail" value={preservationActionDetail} onChange={setPreservationActionDetail} required rows={3} placeholder="Describe what was actually done and the supporting details." />
        </FormPanel>
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <FormPanel title="Independently verify preservation" description="Only records in RECORDED state can be verified. The backend enforces a verifier different from the original creator." onSubmit={verifyPreservation} submitLabel="Record independent verification" pending={pendingAction === "verify-preservation"} disabled={!selectedVerification}>
          <SelectField label="Preservation record" value={verifyPreservationId} onChange={setVerifyPreservationId} options={verificationCandidates.map((item) => ({ value: textValue(item, "preservation_record_id"), label: `${formatIISLabel(textValue(item, "action_type"))} · ${shortId(textValue(item, "preservation_record_id"))}` }))} required />
          <TextArea label="Verification detail" value={verificationDetail} onChange={setVerificationDetail} required rows={3} placeholder="Describe the independent checks performed and the result." />
          <SelectField label="Integrity outcome" value={verificationIntegrity} onChange={setVerificationIntegrity} options={(textValue(selectedVerification, "action_type") === "COPY_VERIFICATION" ? ["MATCHED", "NOT_APPLICABLE"] : ["MATCHED", "MISMATCHED", "NOT_APPLICABLE", "UNCONFIRMED"]).map((value) => ({ value, label: formatIISLabel(value) }))} required hint={textValue(selectedVerification, "action_type") === "COPY_VERIFICATION" ? "Copy verification can only be recorded as Matched or Not applicable. A matched result requires the observed SHA-256 digest." : undefined} />
          {selectedVerification && textValue(selectedVerification, "action_type") === "COPY_VERIFICATION" && verificationIntegrity === "MATCHED" ? <TextInput label="Observed SHA-256 digest" value={verificationHash} onChange={setVerificationHash} required hint="Must match the canonical Registry evidence hash. Enter the digest observed during verification." /> : null}
          <p className="text-[11px] text-slate-500">TTL records the verifying principal and timestamp. No status is changed until the backend accepts the independent verification.</p>
        </FormPanel>
        <RecordList title="Preservation register" records={preservationRecords} render={(record) => <RegisterCard title={formatIISLabel(textValue(record, "action_type"))} status={textValue(record, "record_status")} reference={textValue(record, "preservation_record_id")}><p>Evidence link: {shortId(textValue(record, "evidence_link_id"))}</p><p>Created: {formatIISDateTime(record.created_at)}</p><p>Integrity: {formatIISLabel(textValue(record, "integrity_status", "NOT_ASSESSED"))}</p></RegisterCard>} />
      </div>
    </div> : null}

    {activeStep === "derived" ? <div className="space-y-4">
      <div className="grid gap-4 xl:grid-cols-2">
        {derivedArtifactApprovalAccess?.can_manage_derived_evidence === true ? <FormPanel title="Request derived-artifact registration" description="Select an approved output type and title, choose the responsible member assigned to this investigation, and select the IIS evidence links used as inputs. TTL resolves methodology only from an independently accepted workpaper whose approved procedure explicitly supports the selected output type." onSubmit={createDerivedRequest} submitLabel="Create derived-artifact request" pending={pendingAction === "create-derived"} disabled={derivedArtifactContextLoading || !artifactType || !selectedProducer || !resolvedMethodology || Boolean(derivedArtifactContextError)}>
          <div className="grid gap-3 sm:grid-cols-2"><SelectField label="Derived artifact type" value={artifactType} onChange={setArtifactType} options={DERIVED_ARTIFACT_TYPE_OPTIONS.map((item) => ({ value: item.value, label: `${item.category} · ${item.label}` }))} required hint="Select the actual output being registered. The selected procedure must explicitly support this output type." /><TextInput label="Artifact title" value={artifactTitle} onChange={setArtifactTitle} required /></div>
          <SelectField label="Producer (assigned case member)" value={producerAssignmentId} onChange={setProducerAssignmentId} options={(currentDerivedArtifactContext?.producers || []).map((item) => ({ value: item.assignment_id, label: `${item.producer_name} · ${formatIISLabel(item.role)} · ${formatIISLabel(item.clearance_level)}` }))} required disabled={derivedArtifactContextLoading || Boolean(derivedArtifactContextError) || !(currentDerivedArtifactContext?.producers.length)} hint="Only active, unconflicted internal members assigned to this exact investigation with sufficient case-classification clearance are listed. The server revalidates membership, assignment, conflict and clearance when the request is created." />
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-[11px] leading-5 text-slate-600" aria-live="polite">
            <div className="font-semibold text-slate-800">TTL-resolved provenance</div>
            {derivedArtifactContextLoading ? <p className="mt-1">Resolving eligible case members and checking reviewed workpaper provenance for the selected evidence inputs and output type…</p> : null}
            {derivedArtifactContextError ? <p className="mt-1 text-rose-700">{derivedArtifactContextError}</p> : null}
            {!derivedArtifactContextLoading && !derivedArtifactContextError && !currentDerivedArtifactContext?.producers.length ? <p className="mt-1">No active, unconflicted internal case members with sufficient case-classification clearance are currently available as producers. Review case assignments and clearance in IIS-03.</p> : null}
            {!derivedArtifactContextLoading && !derivedArtifactContextError && !resolvedMethodology ? <p className="mt-1">{currentDerivedArtifactContext?.methodology_resolution?.message || "Select evidence inputs to resolve methodology from an independently reviewed IIS-06 workpaper."}</p> : null}
            {selectedProducer ? <div className="mt-2"><p><strong>Producer identity version:</strong> Workspace membership version {selectedProducer.membership_version}</p><p><strong>Case assignment:</strong> <span className="break-all font-mono">{selectedProducer.assignment_id}</span></p></div> : <p className="mt-1">Select a producer to resolve the member identity version.</p>}
            {resolvedMethodology ? <div className="mt-2 border-t border-slate-200 pt-2"><p><strong>Methodology source:</strong> Independently accepted IIS-06 analytical workpaper</p><p><strong>Methodology name:</strong> {resolvedMethodology.methodology_name}</p><p><strong>Methodology version:</strong> {resolvedMethodology.methodology_version}</p><p><strong>Approved procedure:</strong> {resolvedMethodology.procedure_code || "—"}</p><p><strong>Supported output type:</strong> {DERIVED_ARTIFACT_TYPE_OPTIONS.find((item) => item.value === resolvedMethodology.supported_artifact_type)?.label || resolvedMethodology.supported_artifact_type || "—"}</p><p><strong>Reviewed workpaper:</strong> <span className="break-all font-mono">{resolvedMethodology.workpaper_id}</span></p><p><strong>Workpaper SHA-256:</strong> <span className="break-all font-mono">{resolvedMethodology.workpaper_hash}</span></p><p><strong>Approved workplan:</strong> <span className="break-all font-mono">{resolvedMethodology.workplan_id}</span> · Version {resolvedMethodology.workplan_version}</p><p><strong>Workplan SHA-256:</strong> <span className="break-all font-mono">{resolvedMethodology.workplan_hash}</span></p></div> : null}
          </div>
          <EvidenceInputSelector links={links} value={inputLinkIds} onChange={setInputLinkIds} />
          <TextArea label="Limitations" value={artifactLimitations} onChange={setArtifactLimitations} rows={2} hint="Optional; one limitation per line." />
          <div className="grid gap-3 sm:grid-cols-2"><TextArea label="Permitted audience" value={artifactAudience} onChange={setArtifactAudience} rows={2} hint="Optional; one audience designation per line." /><TextArea label="Additional access restrictions" value={artifactAccessRestrictions} onChange={setArtifactAccessRestrictions} rows={2} hint="Optional; one restriction per line." /></div>
          <TextArea label="Registration rationale" value={artifactRationale} onChange={setArtifactRationale} required rows={3} />
          <div className="rounded-lg bg-slate-50 p-3 text-[11px] text-slate-600">Default access classification is generated from this case: <strong>{caseAccessClassification}</strong>. Audience and restriction details are captured through structured text fields; TTL assembles the request payload and never exposes an editable JSON object.</div>
        </FormPanel> : <section className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div><h3 className="text-sm font-bold text-slate-900">Producer and request management</h3><p className="mt-1 text-xs leading-5 text-slate-500">Only active Case Leads or Case Managers with the appropriate case-scoped authority can select a producer and create a Derived Artifact request.</p></div>
          {derivedArtifactApprovalAccessLoading ? <p className="rounded-lg bg-slate-50 p-3 text-xs text-slate-600">Resolving your case-specific permissions…</p> : null}
          {derivedArtifactApprovalAccessError ? <p className="rounded-lg bg-rose-50 p-3 text-xs text-rose-700">{derivedArtifactApprovalAccessError}</p> : null}
          {!derivedArtifactApprovalAccessLoading && !derivedArtifactApprovalAccessError ? <p className="rounded-lg bg-slate-50 p-3 text-xs text-slate-600">Your current case assignment does not include producer-management authority. You can still request narrowly scoped independent approval access below when your case role permits it.</p> : null}
          {derivedArtifactApprovalAccess?.can_request_approval ? <FormPanel title="Request independent approval access" description="Submit a request for IIS approval authority restricted to this investigation. A workspace Authorization administrator must independently approve it before you can approve a Derived Artifact request." onSubmit={requestDerivedApprovalAccess} submitLabel="Request investigation-scoped approval" pending={pendingAction === "request-derived-approval-access"} disabled={approvalAccessReason.trim().length < 16}>
            <TextArea label="Business justification" value={approvalAccessReason} onChange={setApprovalAccessReason} required rows={3} placeholder="Explain why your active Reviewer assignment requires approval authority for this investigation." hint="Minimum 16 characters. The request is limited to this investigation and does not grant authority over other cases." />
          </FormPanel> : null}
          {derivedArtifactApprovalAccess?.approval_access_status === "PENDING_APPROVAL" ? <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">Your investigation-scoped IIS approval request is pending. A workspace Authorization administrator must approve it in Roles &amp; Permissions. No approval capability is active yet.</p> : null}
          {derivedArtifactApprovalAccess?.approval_access_status === "NOT_ELIGIBLE" ? <p className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs leading-5 text-slate-600">This case assignment is not eligible to request independent Derived Artifact approval access. Contact the Case Manager to arrange an eligible Reviewer assignment.</p> : null}
        </section>}
        {derivedArtifactApprovalAccess?.can_approve_derived_evidence === true ? <FormPanel title="Approve derived-artifact request" description="Review the existing DRAFT request and provide an independent approval rationale. The backend rejects approval by the original request creator and revalidates the investigation-scoped grant." onSubmit={approveDerived} submitLabel="Approve for Registry registration" pending={pendingAction === "approve-derived"} disabled={!selectedApproval}>
          <SelectField label="Pending derived-artifact request" value={approveDerivedId} onChange={setApproveDerivedId} options={draftDerived.map((item) => ({ value: textValue(item, "derived_request_id"), label: `${textValue(item, "title")} · ${shortId(textValue(item, "derived_request_id"))}` }))} required />
          {selectedApproval ? <div className="rounded-lg bg-slate-50 p-3 text-[11px] leading-5 text-slate-600"><p><strong>Type:</strong> {formatIISLabel(textValue(selectedApproval, "artifact_type"))}</p><p><strong>Producer:</strong> {textValue(selectedApproval, "producer")} (case assignment verified at request creation)</p><p><strong>Producer identity version:</strong> Workspace membership version {textValue(selectedApproval, "producer_membership_version", textValue(selectedApproval, "producer_version"))}</p><p><strong>Producer assignment:</strong> <span className="break-all font-mono">{textValue(selectedApproval, "producer_assignment_id")}</span></p><p><strong>Methodology:</strong> {textValue(selectedApproval, "methodology_name")} · Version {textValue(selectedApproval, "methodology_version")}</p><p><strong>Reviewed workpaper:</strong> <span className="break-all font-mono">{textValue(selectedApproval, "methodology_source_workpaper_id")}</span></p><p><strong>Workpaper SHA-256:</strong> <span className="break-all font-mono">{textValue(selectedApproval, "methodology_source_workpaper_hash")}</span></p><p><strong>Approved workplan:</strong> <span className="break-all font-mono">{textValue(selectedApproval, "methodology_source_workplan_id")}</span> · Version {textValue(selectedApproval, "methodology_source_workplan_version")}</p><p><strong>Workplan SHA-256:</strong> <span className="break-all font-mono">{textValue(selectedApproval, "methodology_source_workplan_hash")}</span></p><p><strong>Inputs:</strong> {arrayValue(selectedApproval, "input_evidence_link_ids_json").length} evidence links</p></div> : null}
          <TextArea label="Approval rationale" value={approvalRationale} onChange={setApprovalRationale} required rows={3} placeholder="Explain why the artifact request is acceptable for Registry registration." />
        </FormPanel> : <section className="space-y-2 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <h3 className="text-sm font-bold text-slate-900">Independent approval</h3>
          {derivedArtifactApprovalAccessLoading ? <p className="text-xs text-slate-500">Checking investigation-scoped approval authority…</p> : null}
          {!derivedArtifactApprovalAccessLoading && derivedArtifactApprovalAccess?.approval_access_status === "PENDING_APPROVAL" ? <p className="rounded-lg bg-amber-50 p-3 text-xs leading-5 text-amber-900">Approval access is awaiting an independent workspace Authorization administrator. This account cannot approve the artifact until the scoped grant becomes active.</p> : null}
          {!derivedArtifactApprovalAccessLoading && derivedArtifactApprovalAccess?.can_manage_derived_evidence ? <p className="rounded-lg bg-slate-50 p-3 text-xs leading-5 text-slate-600">This account can create requests but is not independently assigned as an eligible Reviewer for this case. A separate Reviewer must approve.</p> : null}
          {!derivedArtifactApprovalAccessLoading && !derivedArtifactApprovalAccess?.can_manage_derived_evidence && derivedArtifactApprovalAccess?.approval_access_status !== "PENDING_APPROVAL" && !derivedArtifactApprovalAccess?.can_approve_derived_evidence ? <p className="rounded-lg bg-slate-50 p-3 text-xs leading-5 text-slate-600">An active, investigation-scoped approval grant and an eligible independent Reviewer assignment are required. Request access in the adjacent panel when eligible.</p> : null}
          {derivedArtifactApprovalAccessError ? <p className="text-xs text-rose-700">{derivedArtifactApprovalAccessError}</p> : null}
        </section>}
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <FormPanel title="Reconcile derived-artifact registration" description="Select the actual canonical Evidence Registry artifact produced after approval. IIS verifies its Registry provenance against every declared input link." onSubmit={reconcileDerived} submitLabel="Reconcile canonical registration" pending={pendingAction === "reconcile-derived"} disabled={!selectedDerivedRequest || !selectedDerivedRegistry.length}>
          <SelectField label="Approved derived-artifact request" value={reconcileDerivedId} onChange={setReconcileDerivedId} options={readyDerived.map((item) => ({ value: textValue(item, "derived_request_id"), label: `${textValue(item, "title")} · ${shortId(textValue(item, "derived_request_id"))}` }))} required />
          <RegistryPicker context={context} label="Canonical registered artifact" selected={selectedDerivedRegistry} onChange={setSelectedDerivedRegistry} hint="Search the Registry for the actual artifact produced by the approved registration process. Inspect its canonical record and lineage before selecting it. IIS does not allocate its canonical ID." />
        </FormPanel>
        <RecordList title="Derived-artifact register" records={derivedRequests} render={(record) => <RegisterCard title={textValue(record, "title")} status={textValue(record, "request_status")} reference={textValue(record, "derived_request_id")}><p>Type: {formatIISLabel(textValue(record, "artifact_type"))}</p><p>Inputs: {arrayValue(record, "input_evidence_link_ids_json").length} · Created: {formatIISDateTime(record.created_at)}</p><p>Canonical ID: {textValue(record, "canonical_evidence_id", "Not registered")}</p></RegisterCard>} />
      </div>
    </div> : null}

    <footer className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-[11px] leading-5 text-slate-500">All operations remain subject to the existing IIS case assignment, capability, classification, scope, separation-of-duties and audit controls. Registry identity is authoritative; IEC is used only for acquisition coordination when required. The original IIS backend operations and generic workbench are retained.</footer>
  </div>;
}
