"use client";

import { Fragment, useEffect, useId, useMemo, useState } from "react";
import { institutionalInvestigationV2Api as api } from "@/lib/institutional-investigation-v2-api";
import type { IISCaseApiContext } from "@/lib/institutional-investigation-v2-api";
import { uniqueRecordKeys } from "./temporalRecordIdentity.mjs";
import { formatDetailLabel, formatTemporalValue, recordTimezone } from "./temporalRegisterFormatting.mjs";

type TemporalRecord = Record<string, unknown>;
type TimelineProjection = {
  temporal_constructs?: Record<string, unknown>;
  temporal_records?: unknown[];
  episode_windows?: unknown[];
  strategy_lifecycle_segments?: unknown[];
  reconstruction_artifacts?: unknown[];
  historical_replays?: unknown[];
  historical_replay_records?: unknown[];
  market_context_reference?: unknown;
  limitations?: unknown[];
  current_mandate_version?: number | string | null;
  current_scope_version?: number | string | null;
  selection?: Record<string, unknown>;
};

type RegisterColumn = {
  label: string;
  keys: string[];
  mono?: boolean;
};

function isRecord(value: unknown): value is TemporalRecord {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function recordArray(value: unknown): TemporalRecord[] {
  return Array.isArray(value) ? value.filter(isRecord) : [];
}

function readArray(source: unknown, key: string): TemporalRecord[] {
  return isRecord(source) ? recordArray(source[key]) : [];
}

function firstValue(record: TemporalRecord, keys: string[]): unknown {
  for (const key of keys) {
    const value = record[key];
    if (value !== null && value !== undefined && value !== "") return value;
  }
  return undefined;
}

function scalarText(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") return value.toLocaleString();
  if (typeof value === "string") return value.replaceAll("_", " ");
  if (Array.isArray(value)) return value.length ? `${value.length} item(s)` : "None recorded";
  return "Structured detail";
}


function detailEntries(record: TemporalRecord): Array<[string, unknown]> {
  const hidden = new Set(["workspace_id", "investigation_id", "created_by_user_id", "updated_by_user_id", "__rowKey"]);
  return Object.entries(record).filter(([key, value]) => !hidden.has(key) && value !== null && value !== undefined && value !== "");
}

function DetailValue({
  value,
  fieldName,
  record,
  timezone,
  depth = 0,
}: {
  value: unknown;
  fieldName: string;
  record: TemporalRecord;
  timezone?: string;
  depth?: number;
}) {
  const temporal = formatTemporalValue(value, fieldName, record, timezone);
  if (temporal) return <span className="break-words tabular-nums">{temporal}</span>;

  if (Array.isArray(value)) {
    if (!value.length) return <span className="text-slate-400">None recorded</span>;
    if (value.every((item) => !isRecord(item))) {
      return (
        <ul className="list-disc space-y-1 pl-4">
          {value.map((item, index) => <li key={`${fieldName}-${index}`} className="break-words">{scalarText(item)}</li>)}
        </ul>
      );
    }
    return (
      <div className="space-y-2">
        {value.map((item, index) => (
          <div key={`${fieldName}-${index}`} className="rounded-lg border border-slate-100 bg-slate-50/80 p-2.5">
            <div className="mb-2 text-[10px] font-semibold uppercase tracking-wide text-slate-400">Item {index + 1}</div>
            {isRecord(item)
              ? <DetailObject value={item} rootRecord={record} inheritedTimezone={timezone} depth={depth + 1} />
              : <span>{scalarText(item)}</span>}
          </div>
        ))}
      </div>
    );
  }

  if (isRecord(value)) {
    return <DetailObject value={value} rootRecord={record} inheritedTimezone={timezone} depth={depth + 1} />;
  }

  if (typeof value === "string" && /^([a-f0-9]{48,}|[A-Za-z0-9:_-]{48,})$/i.test(value)) {
    return <span className="break-all font-mono text-[10px]">{value}</span>;
  }
  return <span className="break-words">{scalarText(value)}</span>;
}

function DetailObject({
  value,
  rootRecord,
  inheritedTimezone,
  depth,
}: {
  value: TemporalRecord;
  rootRecord: TemporalRecord;
  inheritedTimezone?: string;
  depth: number;
}) {
  const entries = Object.entries(value).filter(([, item]) => item !== null && item !== undefined && item !== "");
  if (!entries.length) return <span className="text-slate-400">No structured attributes recorded</span>;
  const timezone = recordTimezone(value, inheritedTimezone) || recordTimezone(rootRecord);
  return (
    <dl className={`grid min-w-0 grid-cols-1 gap-x-5 gap-y-2 ${depth <= 1 ? "sm:grid-cols-2" : "grid-cols-1"}`}>
      {entries.map(([key, item]) => (
        <div key={key} className="min-w-0 border-b border-slate-100 pb-2 last:border-0">
          <dt className="text-[9px] font-bold uppercase tracking-[0.09em] text-slate-400">{formatDetailLabel(key)}</dt>
          <dd className="mt-0.5 min-w-0 text-[11px] leading-5 text-slate-700">
            <DetailValue value={item} fieldName={key} record={rootRecord} timezone={timezone} depth={depth} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

function RecordDetailPanel({ record, position, total }: { record: TemporalRecord; position: number; total: number }) {
  const timezone = recordTimezone(record);
  return (
    <section className="w-full min-w-0 overflow-hidden rounded-xl border border-[#D5E4F0] bg-[#F4F9FD] shadow-[0_4px_16px_rgba(15,39,71,0.05)]">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#D5E4F0] bg-[#EAF3FA] px-4 py-3 sm:px-5">
        <div className="min-w-0">
          <div className="text-[10px] font-bold uppercase tracking-[0.14em] text-[#17658D]">Complete record details</div>
          <h4 className="mt-1 break-words text-sm font-semibold text-[#102B49]">
            {String(firstValue(record, ["title", "name", "event_title", "record_title", "reconstruction_id", "replay_id"]) || "Temporal register record")}
          </h4>
        </div>
        <span className="shrink-0 text-[10px] font-medium tabular-nums text-slate-500">{position} of {total}</span>
      </div>
      <dl className="grid min-w-0 grid-cols-1 gap-3 p-3 sm:grid-cols-2 sm:p-4">
        {detailEntries(record).map(([key, value]) => {
          const wide = /(?:payload|rationale|purpose|description|assumptions|limitations|statement|canonical_reference|source_context|safe_context|metadata|provenance|snapshot|selection|inputs|outputs|lineage)/i.test(key);
          return (
            <div key={key} className={`min-w-0 overflow-hidden rounded-lg border border-[#DCE7F1] bg-white p-3 ${wide ? "sm:col-span-2" : ""}`}>
              <dt className="mb-1.5 text-[9px] font-bold uppercase tracking-[0.1em] text-[#52718D]">{formatDetailLabel(key)}</dt>
              <dd className="min-w-0 text-[11px] leading-5 text-slate-700">
                <DetailValue value={value} fieldName={key} record={record} timezone={timezone} />
              </dd>
            </div>
          );
        })}
      </dl>
    </section>
  );
}
function RegisterTable({
  rows,
  columns,
  emptyMessage,
}: {
  rows: TemporalRecord[];
  columns: RegisterColumn[];
  emptyMessage: string;
}) {
  const rowKeys = uniqueRecordKeys(rows);
  const [expandedRowKey, setExpandedRowKey] = useState<string | null>(null);
  const tableId = useId().replaceAll(":", "");

  if (!rows.length) {
    return (
      <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50/70 px-4 py-5 text-sm text-slate-500">
        {emptyMessage}
      </div>
    );
  }

  return (
    <div className="w-full min-w-0 overflow-hidden rounded-xl border border-slate-200">
      <div className="max-h-[36rem] w-full min-w-0 overflow-auto">
        <table className="min-w-[860px] w-full border-collapse text-left text-xs">
          <thead className="sticky top-0 z-10 bg-slate-50 text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">
            <tr>
              {columns.map((column) => (
                <th key={column.label} className="whitespace-nowrap border-b border-slate-200 px-3 py-3">{column.label}</th>
              ))}
              <th className="whitespace-nowrap border-b border-slate-200 px-3 py-3">Record detail</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 bg-white text-slate-700">
            {rows.map((record, index) => {
              const rowKey = rowKeys[index];
              const expanded = expandedRowKey === rowKey;
              const detailsId = `${tableId}-record-details-${index}`;
              return (
                <Fragment key={rowKey}>
                  <tr className={`align-top ${expanded ? "bg-sky-50/70" : "hover:bg-slate-50/70"}`}>
                    {columns.map((column) => {
                      const value = firstValue(record, column.keys);
                      const fieldName = column.keys.find((key) => record[key] !== null && record[key] !== undefined && record[key] !== "") || column.keys[0];
                      const temporal = formatTemporalValue(value, fieldName, record);
                      return (
                        <td key={column.label} className={`max-w-[22rem] px-3 py-3 ${column.mono ? "text-[11px]" : ""}`}>
                          <span className={`block break-words ${column.mono && !temporal ? "font-mono" : ""}`}>{temporal || scalarText(value)}</span>
                        </td>
                      );
                    })}
                    <td className="whitespace-nowrap px-3 py-3">
                      <button
                        type="button"
                        aria-expanded={expanded}
                        aria-controls={expanded ? detailsId : undefined}
                        onClick={() => setExpandedRowKey((current) => current === rowKey ? null : rowKey)}
                        className="inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-transparent px-2 py-1 text-[11px] font-semibold text-slate-700 underline decoration-slate-300 underline-offset-2 transition hover:border-slate-200 hover:bg-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500"
                      >
                        <span aria-hidden="true">{expanded ? "−" : "+"}</span>
                        {expanded ? "Hide details" : "Inspect"}
                      </button>
                    </td>
                  </tr>
                  {expanded ? (
                    <tr className="bg-white">
                      <td colSpan={columns.length + 1} className="w-full p-3 sm:p-4">
                        <div id={detailsId} className="w-full min-w-0">
                          <RecordDetailPanel record={record} position={index + 1} total={rows.length} />
                        </div>
                      </td>
                    </tr>
                  ) : null}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 bg-slate-50 px-3 py-2 text-[10px] text-slate-500">
        <span>{rows.length.toLocaleString()} returned record(s)</span>
        <span>Scrollable register · inspect a row for full-width temporal provenance</span>
      </div>
    </div>
  );
}
function RegisterSection({
  title,
  description,
  rows,
  columns,
  emptyMessage,
  defaultOpen = false,
}: {
  title: string;
  description: string;
  rows: TemporalRecord[];
  columns: RegisterColumn[];
  emptyMessage: string;
  defaultOpen?: boolean;
}) {
  return (
    <details open={defaultOpen} className="group rounded-xl border border-slate-200 bg-white">
      <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-3 px-4 py-3.5 [&::-webkit-details-marker]:hidden">
        <span className="min-w-0">
          <span className="block text-sm font-semibold text-slate-900">{title}</span>
          <span className="mt-0.5 block text-xs text-slate-500">{description}</span>
        </span>
        <span className="flex shrink-0 items-center gap-2">
          <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] font-semibold tabular-nums text-slate-600">{rows.length}</span>
          <span aria-hidden="true" className="text-slate-400 transition group-open:rotate-180">⌄</span>
        </span>
      </summary>
      <div className="border-t border-slate-100 p-3 sm:p-4">
        <RegisterTable rows={rows} columns={columns} emptyMessage={emptyMessage} />
      </div>
    </details>
  );
}

function CountCard({ label, value, note }: { label: string; value: string | number; note?: string }) {
  return (
    <div className="min-w-0 rounded-xl border border-slate-200 bg-white px-4 py-3">
      <div className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-400">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums tracking-tight text-slate-950">{value}</div>
      {note ? <div className="mt-0.5 text-[10px] leading-4 text-slate-500">{note}</div> : null}
    </div>
  );
}

export default function TemporalReconstructionRegisters({
  context,
  refreshKey,
}: {
  context: IISCaseApiContext;
  refreshKey: number;
}) {
  const [timeline, setTimeline] = useState<TimelineProjection | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [localRefresh, setLocalRefresh] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    api.getInvestigationTimeline(context)
      .then((response) => {
        if (active) setTimeline(isRecord(response) ? response as TimelineProjection : null);
      })
      .catch((cause) => {
        if (active) {
          setTimeline(null);
          setError(cause instanceof Error ? cause.message : "The authorized temporal registers could not be loaded.");
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
          setRefreshing(false);
        }
      });
    return () => { active = false; };
  }, [context, refreshKey, localRefresh]);

  const registers = useMemo(() => {
    const constructs = isRecord(timeline?.temporal_constructs) ? timeline.temporal_constructs : {};
    const replays = Array.isArray(timeline?.historical_replays)
      ? recordArray(timeline.historical_replays)
      : Array.isArray(timeline?.historical_replay_records)
        ? recordArray(timeline.historical_replay_records)
        : null;
    return {
      chronology: recordArray(constructs.EVENT_CHRONOLOGY),
      evidenceLifecycle: recordArray(constructs.EVIDENCE_LIFECYCLE),
      strategyConstruct: recordArray(constructs.STRATEGY_LIFECYCLE),
      temporalRecords: recordArray(timeline?.temporal_records),
      episodeWindows: recordArray(timeline?.episode_windows),
      strategySegments: recordArray(timeline?.strategy_lifecycle_segments),
      reconstructions: recordArray(timeline?.reconstruction_artifacts),
      replays,
      limitations: Array.isArray(timeline?.limitations)
        ? timeline.limitations.filter((item): item is string => typeof item === "string" && Boolean(item.trim()))
        : [],
    };
  }, [timeline]);

  const count = (value: number) => loading || !timeline ? "—" : value;

  return (
    <section className="w-full min-w-0 space-y-4" aria-labelledby="iis-temporal-registers-heading">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400">Case intelligence and registers</div>
          <h2 id="iis-temporal-registers-heading" className="mt-1 text-lg font-semibold text-slate-950">Investigation chronology</h2>
          <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-500">
            Synchronized case projection across event chronology, evidence availability and strategy lifecycle. Each register retains its own provenance and record details.
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            setRefreshing(true);
            setLocalRefresh((value) => value + 1);
          }}
          className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
          disabled={loading || refreshing}
        >
          {refreshing ? "Refreshing…" : "Refresh chronology"}
        </button>
      </div>

      {error ? (
        <div role="alert" className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">
          <div><div className="font-semibold">Chronology could not be loaded</div><div className="mt-1 break-words">{error}</div></div>
        </div>
      ) : null}

      {timeline ? (
        <div className="flex flex-wrap items-center gap-x-5 gap-y-1 rounded-lg border border-slate-200 bg-slate-50/70 px-3 py-2 text-[11px] text-slate-600">
          <span><span className="font-semibold text-slate-500">Current mandate:</span> {scalarText(timeline.current_mandate_version ? `v${timeline.current_mandate_version}` : undefined)}</span>
          <span><span className="font-semibold text-slate-500">Current approved scope:</span> {scalarText(timeline.current_scope_version ? `v${timeline.current_scope_version}` : undefined)}</span>
        </div>
      ) : null}

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
        <CountCard label="Temporal records" value={count(registers.temporalRecords.length)} />
        <CountCard label="Episode windows" value={count(registers.episodeWindows.length)} />
        <CountCard label="Strategy segments" value={count(registers.strategySegments.length)} />
        <CountCard label="Reconstructions" value={count(registers.reconstructions.length)} />
        <CountCard
          label="Historical replays"
          value={loading ? "—" : registers.replays === null ? "N/A" : registers.replays.length}
          note={registers.replays === null && !loading ? "Not in current timeline response" : undefined}
        />
      </div>

      {loading ? (
        <div className="rounded-xl border border-slate-200 bg-white px-4 py-8 text-center text-sm text-slate-500">Loading authorized chronology and case registers…</div>
      ) : timeline ? (
        <div className="w-full min-w-0 space-y-3">
          <RegisterSection
            title="Event chronology"
            description="Source-linked event projection. Chronological association does not establish causation."
            rows={registers.chronology}
            defaultOpen
            emptyMessage="No temporal event projections are available. A missing interval does not establish that no event occurred."
            columns={[
              { label: "Occurred at", keys: ["occurred_at", "event_occurred_at", "effective_from"], mono: true },
              { label: "Event / record", keys: ["title", "event_title", "record_title", "event_type"] },
              { label: "Source", keys: ["source_record_id", "source_domain", "source_name"] },
              { label: "Time precision", keys: ["event_time_precision", "time_precision"] },
              { label: "Epistemic support", keys: ["epistemic_support", "support_status"] },
            ]}
          />
          <RegisterSection
            title="Evidence availability and lifecycle"
            description="Separate source publication, source vintage, institutional acquisition and registration availability."
            rows={registers.evidenceLifecycle}
            emptyMessage="No evidence-lifecycle temporal events are currently projected for this case."
            columns={[
              { label: "Availability time", keys: ["available_at", "acquired_at", "linked_at", "registered_at"], mono: true },
              { label: "Evidence reference", keys: ["canonical_evidence_id", "evidence_link_id", "source_id"] },
              { label: "Lifecycle", keys: ["lifecycle", "registry_lifecycle", "status"] },
              { label: "Availability basis", keys: ["availability_basis", "knowledge_basis"] },
              { label: "Eligibility", keys: ["eligibility", "availability_status"] },
            ]}
          />
          <RegisterSection
            title="Strategy lifecycle"
            description="Sourced strategy phase intervals, kept separate from event chronology."
            rows={registers.strategyConstruct.length ? registers.strategyConstruct : registers.strategySegments}
            emptyMessage="No sourced strategy lifecycle segments have been recorded."
            columns={[
              { label: "Phase", keys: ["phase", "strategy_phase"] },
              { label: "Strategy reference", keys: ["strategy_reference_hash", "canonical_id", "strategy_reference"] },
              { label: "Starts at", keys: ["starts_at"], mono: true },
              { label: "Ends at", keys: ["ends_at"], mono: true },
              { label: "Epistemic support", keys: ["epistemic_support"] },
            ]}
          />
          <RegisterSection
            title="Temporal observations and events"
            description="Case-owned records with explicit source, event-time and availability-time provenance."
            rows={registers.temporalRecords}
            emptyMessage="No temporal records have been recorded. Register a source-linked observation or event to begin the chronology."
            columns={[
              { label: "Record", keys: ["title", "temporal_record_id"] },
              { label: "Type", keys: ["record_type"] },
              { label: "Event occurred at", keys: ["event_occurred_at"], mono: true },
              { label: "Source", keys: ["source_domain"] },
              { label: "Evidence condition", keys: ["evidence_condition"] },
            ]}
          />
          <RegisterSection
            title="Episode windows"
            description="Bounded pre-event, during-event and post-event windows with declared timezone and calendar."
            rows={registers.episodeWindows}
            emptyMessage="No episode windows have been recorded."
            columns={[
              { label: "Window type", keys: ["window_type"] },
              { label: "Starts at", keys: ["starts_at"], mono: true },
              { label: "Ends at", keys: ["ends_at"], mono: true },
              { label: "Timezone", keys: ["timezone"] },
              { label: "Calendar", keys: ["calendar_code"] },
            ]}
          />
          <RegisterSection
            title="Historical reconstructions"
            description="Bounded reconstruction statements with methodology, assumptions, uncertainty and supporting records."
            rows={registers.reconstructions}
            emptyMessage="No reconstruction artifacts have been recorded."
            columns={[
              { label: "Reconstruction", keys: ["title", "reconstruction_id"] },
              { label: "Type", keys: ["reconstruction_type"] },
              { label: "Method", keys: ["methodology_name"] },
              { label: "Epistemic support", keys: ["epistemic_support"] },
              { label: "Evidence condition", keys: ["evidence_condition"] },
            ]}
          />
          <RegisterSection
            title="Historical as-of replays"
            description="Point-in-time input availability decisions and immutable replay snapshot references."
            rows={registers.replays || []}
            emptyMessage={registers.replays === null
              ? "The current authorized timeline endpoint does not return the historical replay register. Replay retrieval is intentionally not exposed as a manually typed identifier; the register read endpoint is addressed in Batch B."
              : "No historical replays have been recorded."}
            columns={[
              { label: "Replay", keys: ["replay_id"] },
              { label: "As-of cutoff", keys: ["as_of_cutoff"], mono: true },
              { label: "Knowledge basis", keys: ["knowledge_basis"] },
              { label: "Replay status", keys: ["replay_status"] },
              { label: "Selected inputs", keys: ["selected_input_count"] },
            ]}
          />
        </div>
      ) : null}

      {timeline ? (
        <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-4">
          <div className="text-[10px] font-bold uppercase tracking-[0.13em] text-amber-800">Interpretation and limitations</div>
          {registers.limitations.length ? (
            <ul className="mt-2 list-disc space-y-1.5 pl-5 text-xs leading-5 text-amber-950/80">
              {registers.limitations.map((limitation, index) => <li key={`${index}-${limitation.slice(0, 24)}`}>{limitation}</li>)}
            </ul>
          ) : (
            <p className="mt-2 text-xs leading-5 text-amber-950/80">No additional timeline interpretation statements were returned.</p>
          )}
          {isRecord(timeline.market_context_reference) ? (
            <div className="mt-3 border-t border-amber-200 pt-3 text-xs text-amber-950/80">
              <span className="font-semibold">Market context reference:</span>{" "}
              {scalarText(firstValue(timeline.market_context_reference, ["snapshot_id"]))} · {scalarText(firstValue(timeline.market_context_reference, ["context_status"]))} · {scalarText(firstValue(timeline.market_context_reference, ["market_scope_code"]))}
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );

}
