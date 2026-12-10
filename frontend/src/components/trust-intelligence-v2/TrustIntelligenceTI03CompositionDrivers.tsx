"use client";

import { useMemo, useState } from "react";
import { Limitations, MetricCard, SectionCard } from "./TrustIntelligencePrimitives";
import { asRecord, recordArray, titleCase } from "./TrustIntelligenceUtils";
import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";

type Props = {
  workspaceId?: number;
  payload?: Record<string, unknown>;
  analytics?: Record<string, unknown>;
  eliteAnalytics?: Record<string, unknown>;
  methodologyVersion?: unknown;
};

type RecordValue = Record<string, unknown>;
type KV = [string, unknown];

type DriverClass =
  | "BINDING"
  | "SUPPORTING"
  | "DEVELOPING"
  | "COUNTERVAILING"
  | "INSUFFICIENT";

const DRIVER_CLASSES: DriverClass[] = [
  "BINDING",
  "SUPPORTING",
  "DEVELOPING",
  "COUNTERVAILING",
  "INSUFFICIENT",
];

const TRACE_ORDER = [
  "PILLAR_OBSERVATIONS",
  "PILLAR_POSTURES",
  "COMPOSITION_CLASSIFICATION",
  "BINDING_CONSTRAINTS",
  "SUPPORTING_CONDITIONS",
  "COUNTERVAILING_CONDITIONS",
  "UNRESOLVED_CONDITIONS",
  "STATE_DETERMINATION",
] as const;

function rec(value: unknown): RecordValue {
  return asRecord(value);
}

function rows(value: unknown): RecordValue[] {
  return recordArray(value) as RecordValue[];
}

function text(value: unknown, fallback = "Not available"): string {
  if (typeof value === "string" && value.trim()) return value.trim();
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return fallback;
}

function num(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function list(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.map((item) => text(item, "")).filter(Boolean);
}

function entriesOf(value: unknown): KV[] {
  const record = rec(value);
  return Object.entries(record) as KV[];
}

function displayCode(value: unknown, fallback = "Not supplied"): string {
  const raw = text(value, fallback);
  if (!raw) return fallback;
  const hasMachineSeparators = raw.includes("_");
  const withoutTi03 = raw
    .replace(/(?:^|_)TI0?3(?=_|$)/gi, "_")
    .replace(/TI[\s-]*0?3/gi, " ")
    .replace(/_+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (!withoutTi03) return fallback;
  if (hasMachineSeparators) {
    return withoutTi03
      .split(" ")
      .filter(Boolean)
      .map((part) => part.charAt(0).toUpperCase() + part.slice(1).toLowerCase())
      .join(" ");
  }
  return withoutTi03;
}

function label(value: unknown): string {
  const normalized = text(value, "Not available")
    .replace(/_/g, " ")
    .replace(/\bTI[\s-]*0?3\b/gi, " ")
    .replace(/\s+/g, " ")
    .trim();
  return titleCase(normalized || "Not available");
}

function count(value: unknown): string {
  const parsed = num(value);
  return parsed === null ? text(value, "0") : parsed.toLocaleString("en-US");
}

function formatDateTime(value: unknown, presentation: ReturnType<typeof useTIWorkspacePresentation>): string {
  return presentation.formatDateTime(value, { dateStyle: "medium", timeStyle: "short" }, "Not supplied");
}

function ownerLabel(value: unknown): string {
  const raw = text(value, "").toUpperCase();
  const owners: Record<string, string> = {
    TVS: "Trading Verification System",
    DAS: "Domain Analytics System",
    TPS: "Trading Performance System",
    TEMPORAL_TRUST: "Temporal Trust",
    TRUST_INTELLIGENCE: "Institutional Trust",
  };
  return owners[raw] ?? label(value);
}

function postureTone(value: unknown): string {
  const state = text(value).toUpperCase();
  if (state === "ESTABLISHED") return "border-emerald-200 bg-emerald-50 text-emerald-900";
  if (state === "SUPPORTED") return "border-sky-200 bg-sky-50 text-sky-900";
  if (state === "DEVELOPING") return "border-amber-200 bg-amber-50 text-amber-950";
  if (state === "LIMITED") return "border-orange-200 bg-orange-50 text-orange-950";
  if (state === "INSUFFICIENT") return "border-rose-200 bg-rose-50 text-rose-950";
  return "border-slate-200 bg-slate-50 text-slate-900";
}

function driverTone(value: unknown): string {
  const state = text(value).toUpperCase();
  if (state === "BINDING") return "border-orange-200 bg-orange-50 text-orange-950";
  if (state === "SUPPORTING") return "border-sky-200 bg-sky-50 text-sky-950";
  if (state === "DEVELOPING") return "border-amber-200 bg-amber-50 text-amber-950";
  if (state === "COUNTERVAILING") return "border-violet-200 bg-violet-50 text-violet-950";
  if (state === "INSUFFICIENT") return "border-rose-200 bg-rose-50 text-rose-950";
  return "border-slate-200 bg-slate-50 text-slate-900";
}

function Pill({ value, driver = false }: { value: unknown; driver?: boolean }) {
  return (
    <span
      className={`inline-flex min-w-0 items-center rounded-full border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.08em] ${
        driver ? driverTone(value) : postureTone(value)
      }`}
    >
      {label(value)}
    </span>
  );
}

function DefinitionPanel({
  title,
  values,
  posture = false,
  driver = false,
}: {
  title: string;
  values: KV[];
  posture?: boolean;
  driver?: boolean;
}) {
  return (
    <div className="min-w-0 rounded-2xl border border-slate-200 bg-slate-50 p-4">
      <div className="text-sm font-semibold text-slate-950">{title}</div>
      <div className="mt-3 grid gap-2">
        {values.map(([key, definition]) => (
          <div
            key={key}
            className="grid min-w-0 gap-2 rounded-xl bg-white p-3 md:grid-cols-[160px_minmax(0,1fr)] md:items-start"
          >
            <div>
              {posture ? (
                <Pill value={key} />
              ) : driver ? (
                <Pill value={key} driver />
              ) : (
                <div className="pt-1 text-xs font-semibold uppercase tracking-[0.09em] text-slate-600">
                  {label(key)}
                </div>
              )}
            </div>
            <div className="min-w-0 break-words text-sm leading-6 text-slate-700">
              {displayCode(definition, "Definition not supplied in this materialized projection.")}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function StateSummary({ summary }: { summary: RecordValue }) {
  const current = text(summary.current_state, "Not established");
  const zeroReasons = rec(summary.condition_zero_reasons);
  const metrics: Array<[string, unknown, "amber" | "teal" | "blue" | "slate"]> = [
    ["Binding constraints", summary.binding_constraints, "amber"],
    ["Supporting conditions", summary.supporting_conditions, "teal"],
    ["Countervailing conditions", summary.countervailing_conditions, "blue"],
    ["Unresolved conditions", summary.unresolved_conditions, "slate"],
  ];

  return (
    <section className="rounded-3xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="grid gap-4 xl:grid-cols-[280px_minmax(0,1fr)]">
        <div className="rounded-2xl border border-slate-900 bg-slate-950 p-5 text-white">
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-cyan-300">
            Current institutional posture
          </div>
          <div className="mt-2 break-words text-3xl font-semibold tracking-tight">{label(current)}</div>
          <div className="mt-3 inline-flex max-w-full rounded-full border border-orange-400/50 bg-orange-400/10 px-3 py-1.5 text-xs font-semibold text-orange-200">
            {label(summary.selection_mechanism || summary.state_selection_rule_display)}
          </div>
          <p className="mt-4 text-xs leading-5 text-slate-300">
            This surface explains the governed conditions behind the institutional posture; it does not re-score the institution in the browser.
          </p>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {metrics.map(([metric, value, accent]) => (
            <div key={metric}>
              <MetricCard label={metric} value={count(value)} accent={accent} />
            </div>
          ))}
          <div className="rounded-2xl border border-cyan-200 bg-cyan-50 p-4 sm:col-span-2 xl:col-span-4">
            <div className="font-semibold text-cyan-950">Why these condition counts matter</div>
            <div className="mt-2 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
              {[
                ["Supporting", zeroReasons.supporting],
                ["Countervailing", zeroReasons.countervailing],
                ["Unresolved", zeroReasons.unresolved],
                ["Binding", zeroReasons.binding],
              ].map(([key, reason]) => (
                <div key={String(key)} className="rounded-xl bg-white/80 p-3">
                  <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">{String(key)}</div>
                  <div className="mt-1 break-words text-xs leading-5 text-slate-700">
                    {displayCode(reason, "No canonical explanation supplied.")}
                  </div>
                </div>
              ))}
            </div>
          </div>
          <div className="rounded-2xl border border-cyan-200 bg-cyan-50 p-4 text-sm leading-6 text-cyan-950 sm:col-span-2 xl:col-span-4">
            <div className="font-semibold">Interpretation</div>
            <div className="mt-1 break-words">{displayCode(summary.interpretation, "No canonical interpretation supplied.")}</div>
          </div>
        </div>
      </div>
    </section>
  );
}

function ClassificationGuide({ data }: { data: RecordValue }) {
  const guide = rec(data.classification_guide);
  const posture = rec(guide.posture_states);
  const drivers = rec(guide.driver_classes);
  const directions = rec(guide.directions);
  const materiality = rec(guide.materiality);
  const persistence = rec(guide.persistence);

  return (
    <SectionCard
      title="How to read this analysis"
      description="Posture states describe what is observed at a pillar. Driver classes describe the analytical role of a condition. Direction, persistence and materiality describe separate dimensions."
    >
      <div className="grid gap-4 xl:grid-cols-2">
        <DefinitionPanel
          title="Institutional posture states"
          values={entriesOf(posture)}
          posture
        />
        <DefinitionPanel
          title="Driver classes"
          values={entriesOf(drivers)}
          driver
        />
        <DefinitionPanel title="Direction" values={entriesOf(directions)} />
        <DefinitionPanel title="Materiality" values={entriesOf(materiality)} />
      </div>
      <div className="mt-4 grid gap-3 md:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="text-sm font-semibold text-slate-950">Persistence</div>
          <div className="mt-3 grid gap-2">
            {entriesOf(persistence).map(([key, value]) => (
              <div key={String(key)} className="rounded-xl bg-slate-50 p-3">
                <div className="text-xs font-semibold uppercase tracking-[0.08em] text-slate-600">{label(key)}</div>
                <div className="mt-1 break-words text-sm leading-5 text-slate-700">{displayCode(value, "Definition not supplied.")}</div>
              </div>
            ))}
          </div>
        </div>
        <div className="rounded-2xl border border-cyan-200 bg-cyan-50 p-4 text-sm leading-6 text-cyan-950">
          <div className="font-semibold">Key interpretation rule</div>
          <p className="mt-1">
            A DEVELOPING pillar is not automatically a supporting condition. Supporting, countervailing and unresolved roles are shown only when the governed methodology classifies them that way.
          </p>
          <p className="mt-2">
            Verification readiness also does not automatically convert a DEVELOPING pillar into a SUPPORTING driver class; posture and driver role are distinct dimensions.
          </p>
        </div>
      </div>
    </SectionCard>
  );
}

function TraceGraph({ trace }: { trace: RecordValue[] }) {
  const presentation = useTIWorkspacePresentation();
  const ordered = TRACE_ORDER.map((stage) => trace.find((item) => text(item.stage) === stage)).filter(Boolean) as RecordValue[];
  const [selectedStageId, setSelectedStageId] = useState<string | null>(null);
  const selected = ordered.find((stage) => String(stage.stage) === selectedStageId) ?? ordered[0] ?? null;
  const selectedRule = rec(selected?.rule);
  const stageRecords = rows(selected?.records);

  return (
    <SectionCard
      title="State determination trace"
      description="The canonical eight-stage transformation from pillar observations through governed driver classification to institutional state. Select a stage to inspect its inputs, outputs, source lineage and applied rule."
    >
      <div className="grid min-w-0 max-w-full gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,340px)]">
        <div className="min-w-0 max-w-full overflow-hidden rounded-2xl bg-slate-950 p-4 sm:p-5">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {ordered.map((stage, index) => {
              const active = String(selected?.stage) === String(stage.stage);
              const countLabel = displayCode(stage.count_label, "Output records");
              return (
                <button
                  key={String(stage.stage)}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setSelectedStageId(String(stage.stage))}
                  className={`min-w-0 rounded-2xl border p-4 text-left transition ${
                    active
                      ? "border-cyan-300 bg-slate-800 shadow-[0_0_0_1px_rgba(103,232,249,0.15)]"
                      : "border-slate-700 bg-slate-900 hover:border-slate-500"
                  }`}
                >
                  <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-cyan-300">Stage {index + 1}</div>
                  <div className="mt-2 min-h-[44px] break-words text-sm font-semibold leading-5 text-white">{text(stage.title)}</div>
                  <div className="mt-2 text-xs font-medium text-slate-200">{count(stage.output_count ?? stage.count)} {countLabel.toLowerCase()}</div>
                  <div className="mt-2 text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-400">{label(stage.status)}</div>
                </button>
              );
            })}
          </div>
          <div className="mt-4 rounded-xl border border-slate-800 bg-slate-900/70 p-3 text-xs leading-5 text-slate-300">
            Each stage is a canonical transformation or classification step. Counts describe record populations; they are not weights or an independently calculated trust score.
          </div>
        </div>

        <div className="min-w-0 max-w-full overflow-hidden rounded-2xl border border-slate-200 bg-slate-50 p-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-500">Selected trace stage</div>
          {selected ? (
            <div className="mt-3 grid min-w-0 gap-3">
              <div className="min-w-0 max-w-full overflow-hidden rounded-xl bg-white p-4">
                <div className="text-xs text-slate-500">Stage</div>
                <div className="mt-1 break-words text-lg font-semibold text-slate-950">{text(selected.title)}</div>
                <div className="mt-2"><Pill value={selected.status} /></div>
              </div>
              <div className="grid min-w-0 grid-cols-1 gap-2 sm:grid-cols-2">
                <div className="min-w-0 max-w-full overflow-hidden rounded-xl bg-white p-3">
                  <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Input records</div>
                  <div className="mt-1 text-xl font-semibold text-slate-950">{selected.input_count === null || selected.input_count === undefined ? "—" : count(selected.input_count)}</div>
                  <div className="mt-1 break-words text-[10px] text-slate-500">{displayCode(selected.input_basis, "Starting observation layer")}</div>
                </div>
                <div className="min-w-0 max-w-full overflow-hidden rounded-xl bg-white p-3">
                  <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Output records</div>
                  <div className="mt-1 text-xl font-semibold text-slate-950">{count(selected.output_count ?? selected.count)}</div>
                  <div className="mt-1 break-words text-[10px] text-slate-500">{displayCode(selected.output_basis, displayCode(selected.count_label, "Canonical output"))}</div>
                </div>
              </div>
              <div className="min-w-0 max-w-full overflow-hidden rounded-xl bg-white p-4">
                <div className="text-xs font-semibold text-slate-500">Interpretation</div>
                <div className="mt-1 break-words text-sm leading-6 text-slate-700">{displayCode(selected.interpretation, "No interpretation supplied.")}</div>
              </div>
              {(selectedRule.name || selected.selection_rule) ? (
                <div className="min-w-0 max-w-full overflow-hidden rounded-xl bg-white p-4">
                  <div className="text-xs font-semibold text-slate-500">Applied methodology</div>
                  <div className="mt-1 min-w-0 break-words text-sm font-semibold text-slate-950 [overflow-wrap:anywhere]">{displayCode(selectedRule.name ?? selected.selection_rule)}</div>
                  <div className="mt-1 min-w-0 break-words text-xs text-slate-600 [overflow-wrap:anywhere]">Rule code: {displayCode(selectedRule.code ?? selected.selection_rule_code)}</div>
                  <div className="mt-1 min-w-0 break-words text-xs text-slate-600 [overflow-wrap:anywhere]">Rule version: {text(selectedRule.version ?? selected.rule_version, "Not supplied")}</div>
                  <div className="mt-1 min-w-0 break-words text-xs text-slate-600 [overflow-wrap:anywhere]">Methodology: {displayCode(selectedRule.methodology_version)}</div>
                  {list(selectedRule.priority_order).length ? <div className="mt-2 text-xs leading-5 text-slate-600">Priority: {list(selectedRule.priority_order).map(label).join(" → ")}</div> : null}
                </div>
              ) : null}
              {list(selected.pillars).length ? (
                <div className="rounded-xl bg-white p-4">
                  <div className="text-xs font-semibold text-slate-500">Pillars in this stage</div>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {list(selected.pillars).map((pillar) => (
                      <span key={pillar} className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-semibold text-slate-700">{label(pillar)}</span>
                    ))}
                  </div>
                </div>
              ) : null}
              {stageRecords.length ? (
                <div className="rounded-xl border border-slate-200 bg-white p-3">
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-xs font-semibold text-slate-800">Stage records</div>
                    <span className="text-[10px] text-slate-500">{stageRecords.length} retained</span>
                  </div>
                  <div className="mt-2 max-h-[440px] space-y-2 overflow-y-auto pr-1">
                    {stageRecords.map((record, index) => (
                      <details key={`${text(record.pillar, text(record.claim_id, "record"))}-${index}`} className="min-w-0 max-w-full overflow-hidden rounded-lg border border-slate-200 bg-slate-50 p-3">
                        <summary className="cursor-pointer text-xs font-semibold text-slate-900">
                          {text(record.pillar, `Record ${index + 1}`)}
                          {record.claim_id !== undefined && record.claim_id !== null ? ` · Claim ${text(record.claim_id)} / Version ${text(record.version_number, "Not supplied")}` : record.selected_state ? ` · ${label(record.selected_state)}` : ""}
                        </summary>
                        <div className="mt-2 grid gap-1 text-[11px] leading-5 text-slate-700">
                          {record.pillar_posture ? <div>Pillar posture: <strong>{label(record.pillar_posture)}</strong></div> : null}
                          {record.driver_class ? <div>Driver class: <strong>{label(record.driver_class)}</strong></div> : null}
                          {record.verification_state ? <div>TVS state: <strong>{label(record.verification_state)}</strong></div> : null}
                          {record.verification_band ? <div>TVS band: <strong>{label(record.verification_band)}</strong></div> : null}
                          {record.snapshot_id ? <div className="min-w-0 break-all [overflow-wrap:anywhere]">Snapshot: {text(record.snapshot_id)}</div> : null}
                          <div>Snapshot generated: {formatDateTime(record.snapshot_generated_at, presentation)} · {label(record.snapshot_timestamp_basis)}</div>
                          <div>Source observation: {formatDateTime(record.source_observation_at, presentation)} · {label(record.source_observation_timestamp_basis)}</div>
                          {record.verified_at ? <div>TVS verified at: {formatDateTime(record.verified_at, presentation)} · {label(record.verification_timestamp_basis)}</div> : null}
                          {record.source_reference ? <div className="min-w-0 break-all [overflow-wrap:anywhere]">Source reference: {text(record.source_reference)}</div> : null}
                          {list(record.limitations).length ? <div>Limitations: {list(record.limitations).join("; ")}</div> : null}
                          {list(record.verification_limitations).length ? <div>TVS limitations: {list(record.verification_limitations).join("; ")}</div> : null}
                          {record.classification_basis ? <div>Classification basis: {displayCode(record.classification_basis)}</div> : null}
                        </div>
                      </details>
                    ))}
                  </div>
                </div>
              ) : null}
              {rows(selected.unresolved_reasons).length ? (
                <div className="rounded-xl border border-amber-200 bg-amber-50 p-3">
                  <div className="text-xs font-semibold text-amber-950">Supplied unresolved reasons</div>
                  {rows(selected.unresolved_reasons).map((item, index) => <div key={`${text(item.pillar)}-${index}`} className="mt-2 text-xs leading-5 text-amber-900">{text(item.pillar)}: {displayCode([...list(item.limitations), ...list(item.verification_limitations)].join("; ") || "No specific reason supplied.")}</div>)}
                </div>
              ) : null}
            </div>
          ) : (
            <div className="mt-3 rounded-xl border border-dashed border-slate-300 bg-white p-4 text-sm text-slate-500">No trace stages are available in this materialized projection.</div>
          )}
        </div>
      </div>
    </SectionCard>
  );
}

function DriverRegister({
  drivers,
  onSelect,
}: {
  drivers: RecordValue[];
  onSelect: (driver: RecordValue) => void;
}) {
  const presentation = useTIWorkspacePresentation();
  return (
    <SectionCard
      title="Material driver register"
      description="Each observed composition condition is classified with an explicit role, pillar posture, direction, lineage, freshness and materiality. Select a row to inspect the full evidence chain."
    >
      <div className="grid gap-3">
        {drivers.map((driver) => {
          const evidenceState = text(driver.lineage_status, driver.claim_id ? "CLAIM_LINKED" : "DIRECT_CANONICAL_OBSERVATION");
          return (
            <button
              key={String(driver.driver_id)}
              type="button"
              onClick={() => onSelect(driver)}
              className="grid min-w-0 gap-4 rounded-2xl border border-slate-200 bg-white p-4 text-left shadow-sm transition hover:border-cyan-300 hover:shadow-md lg:grid-cols-[minmax(220px,1.6fr)_minmax(160px,1fr)_minmax(180px,1fr)_minmax(180px,0.9fr)] lg:items-center"
            >
              <div className="min-w-0">
                <div className="break-words text-sm font-semibold leading-5 text-slate-950">{displayCode(driver.driver_name, `${label(driver.pillar)} composition condition`)}</div>
                <div className="mt-1 break-words text-xs text-slate-500">{label(driver.pillar)} · {label(driver.layer)}</div>
                <div className="mt-1 break-words text-xs font-medium text-slate-700">
                  {driver.claim_id !== undefined && driver.claim_id !== null
                    ? `Claim ${text(driver.claim_id)} · Version ${text(driver.version_number, "Not supplied")}`
                    : "Claim/version lineage not supplied"}
                </div>
              </div>
              <div className="min-w-0">
                <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Analytical role</div>
                <div className="mt-1 flex min-w-0 flex-wrap gap-2"><Pill value={driver.driver_class} driver /></div>
                <div className="mt-2 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Pillar posture</div>
                <div className="mt-1"><Pill value={driver.state} /></div>
              </div>
              <div className="min-w-0 text-xs leading-5 text-slate-700">
                <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Direction / persistence</div>
                <div className="mt-1 break-words font-semibold text-slate-900">{label(driver.direction)}</div>
                <div className="mt-1 break-words text-slate-500">{label(driver.persistence)}</div>
              </div>
              <div className="min-w-0 text-xs leading-5 text-slate-700">
                <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Evidence / materiality</div>
                <div className="mt-1 break-words">{label(evidenceState)}</div>
                <div className="mt-1 break-words text-slate-500">Pillar snapshot generated: {formatDateTime(driver.snapshot_generated_at, presentation)}</div>
                {driver.source_observation_at ? <div className="mt-1 break-words text-slate-500">Source observation: {formatDateTime(driver.source_observation_at, presentation)}</div> : <div className="mt-1 break-words text-slate-500">Source observation time: Not supplied</div>}
                <div className="mt-1 break-words text-slate-500">Freshness: {label(driver.freshness)}</div>
                <div className="mt-1 font-semibold text-slate-900">Materiality: {label(driver.materiality)}</div>
              </div>
            </button>
          );
        })}
      </div>
    </SectionCard>
  );
}

function EvidenceChain({ driver, workspaceId }: { driver: RecordValue | null; workspaceId?: number }) {
  const presentation = useTIWorkspacePresentation();
  if (!driver) {
    return (
      <SectionCard title="Driver evidence chain" description="The governed lineage from pillar observation to classification and institutional implication.">
        <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50 p-5 text-sm text-slate-500">Select a material driver to inspect its governed lineage.</div>
      </SectionCard>
    );
  }

  const evidence = rec(driver.evidence_basis);
  const verification = rec(evidence.verification);
  const observed = rec(evidence.observed_condition);
  const classification = rec(evidence.classification);
  const snapshot = rec(evidence.snapshot);
  const source = rec(evidence.source);
  const sourceObservation = rec(evidence.source_observation);
  const limitation = list(verification.limitations)[0] ?? list(observed.limitations)[0];
  const lineageStatus = text(driver.lineage_status, driver.claim_id ? "CLAIM_LINKED" : "DIRECT_CANONICAL_OBSERVATION");
  const claimHref = workspaceId !== undefined && driver.claim_id !== undefined && driver.claim_id !== null
    ? `/workspace/${workspaceId}/claim/${driver.claim_id}`
    : null;
  const tvsHref = verification.certificate_id
    ? `/verify/claim/${encodeURIComponent(String(verification.certificate_id))}`
    : null;

  const stages: Array<[string, string]> = [
    ["Pillar observation", label(driver.pillar)],
    ["Claim / version lineage", driver.claim_id !== undefined && driver.claim_id !== null
      ? `Claim ${text(driver.claim_id)} · Version ${text(driver.version_number, "Not supplied")}`
      : "Claim-level lineage is not retained in this projection"],
    ["TVS assessment state", label(verification.state)],
    ["Pillar posture", label(observed.posture ?? driver.state)],
    ["Driver classification", label(classification.driver_class ?? driver.driver_class)],
    ["Institutional implication", displayCode(driver.institutional_implication, "No implication supplied.")],
  ];

  return (
    <SectionCard title="Driver evidence chain" description="The governed lineage from lower-pillar observation to driver classification and institutional implication. Pillar posture, TVS assessment state and TVS verification band are shown as separate source-owned dimensions.">
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {stages.map(([heading, value], index) => (
          <div key={heading} className="min-w-0 rounded-2xl border border-slate-200 bg-slate-50 p-4">
            <div className="text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">{index + 1}. {heading}</div>
            <div className="mt-2 min-h-[48px] break-words text-sm font-semibold leading-6 text-slate-950">{value}</div>
          </div>
        ))}
      </div>

      <div className="mt-4 grid gap-3 xl:grid-cols-3">
        <div className="min-w-0 rounded-2xl border border-blue-200 bg-blue-50 p-4 text-sm text-blue-950">
          <div className="font-semibold">TVS verification record</div>
          <div className="mt-2 text-xs">Verification owner: {ownerLabel(verification.owner ?? "TVS")}</div>
          <div className="mt-2">Verification band: <strong>{label(verification.band)}</strong></div>
          <div className="mt-1">Verified at: <strong>{formatDateTime(verification.verified_at, presentation)}</strong></div>
          <div className="mt-1 text-xs text-blue-800">Timestamp basis: {label(verification.verified_at_timestamp_basis)}</div>
          <div className="mt-2 break-all text-xs">Certificate: {text(verification.certificate_id, "Not supplied")}</div>
          {tvsHref ? <a href={tvsHref} className="mt-3 inline-flex rounded-lg border border-blue-200 bg-white px-3 py-2 text-xs font-semibold text-blue-900 hover:bg-blue-100">Open TVS verification record</a> : <div className="mt-3 text-xs text-blue-800">TVS navigation unavailable: certificate reference not supplied.</div>}
        </div>
        <div className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4 text-sm text-slate-800">
          <div className="font-semibold text-slate-950">Canonical pillar snapshot</div>
          <div className="mt-2 break-all text-xs">Snapshot ID: {text(snapshot.id ?? evidence.snapshot_id, "Not supplied")}</div>
          <div className="mt-2">Snapshot generated: <strong>{formatDateTime(snapshot.generated_at ?? driver.snapshot_generated_at, presentation)}</strong></div>
          <div className="mt-1 text-xs text-slate-500">Timestamp basis: {label(snapshot.timestamp_basis ?? driver.snapshot_timestamp_basis)}</div>
          <div className="mt-2">Source observation time: <strong>{sourceObservation.timestamp ? formatDateTime(sourceObservation.timestamp, presentation) : "Not supplied"}</strong></div>
          <div className="mt-1 text-xs text-slate-500">Source timestamp basis: {label(sourceObservation.timestamp_basis)}</div>
          <div className="mt-2 text-xs text-slate-600">Snapshot generation time is not substituted for source observation time.</div>
        </div>
        <div className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4 text-sm text-slate-800">
          <div className="font-semibold text-slate-950">Source and record lineage</div>
          <div className="mt-2">Source system: <strong>{displayCode(source.system)}</strong></div>
          <div className="mt-1">Source owner: <strong>{ownerLabel(source.owner ?? driver.owner ?? "TRUST_INTELLIGENCE")}</strong></div>
          <div className="mt-2 break-all text-xs">Source reference: {text(source.reference ?? driver.source_reference, "Not supplied")}</div>
          {claimHref ? <a href={claimHref} className="mt-3 inline-flex rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-xs font-semibold text-blue-900 hover:bg-blue-100">Open canonical claim record</a> : <div className="mt-3 text-xs text-slate-500">Claim navigation unavailable: canonical claim identity not supplied.</div>}
          <div className="mt-2 text-xs text-slate-500">Claim version shown above is the version carried by this composition projection.</div>
        </div>
      </div>

      <div className="mt-4 grid gap-3 lg:grid-cols-3">
        <div className="min-w-0 rounded-2xl border border-cyan-200 bg-cyan-50 p-4 text-sm text-cyan-950">
          <div className="font-semibold">Why it matters</div>
          <div className="mt-1 break-words leading-6">{displayCode(driver.why_it_matters, "No institutional implication supplied.")}</div>
        </div>
        <div className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4 text-sm text-slate-800">
          <div className="font-semibold text-slate-950">Evidence state / persistence</div>
          <div className="mt-1 break-words leading-6">{label(lineageStatus)} · {label(driver.freshness)} · {label(driver.persistence)}</div>
          <div className="mt-2 text-xs leading-5 text-slate-500">{driver.persistence_established ? "Persistence is supported by retained canonical observations." : "Persistence is not established because retained driver history is unavailable."}</div>
          {limitation ? <div className="mt-2 text-xs leading-5 text-slate-700">Supplied limitation: {limitation}</div> : null}
        </div>
        <div className="min-w-0 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
          <div className="font-semibold">What it does not establish</div>
          <div className="mt-1 break-words leading-6">{displayCode(driver.what_it_does_not_establish, "No unsupported causal or predictive relationship is established.")}</div>
        </div>
      </div>
    </SectionCard>
  );
}

function DriverBuckets({ groups }: { groups: RecordValue }) {
  const items: Array<[DriverClass | "UNRESOLVED", unknown]> = [
    ["BINDING", groups.binding],
    ["SUPPORTING", groups.supporting],
    ["COUNTERVAILING", groups.countervailing],
    ["UNRESOLVED", groups.unresolved],
  ];
  return (
    <SectionCard title="Binding, supporting, countervailing and unresolved" description="Composition conditions are separated by analytical role; pillar posture is never treated as causality by itself.">
      <div className="grid min-w-0 max-w-full gap-3 md:grid-cols-2 xl:grid-cols-4">
        {items.map(([kind, raw]) => {
          const group = rows(raw);
          return (
            <div key={kind} className={`min-w-0 rounded-2xl border p-4 ${driverTone(kind)}`}>
              <div className="text-[10px] font-semibold uppercase tracking-[0.16em]">{label(kind)}</div>
              <div className="mt-2 text-2xl font-semibold">{group.length}</div>
              <div className="mt-3 flex flex-wrap gap-2">
                {group.slice(0, 8).map((item) => (
                  <span key={String(item.driver_id)} className="max-w-full break-words rounded-full border border-current/20 bg-white/60 px-2 py-1 text-[10px] font-semibold">{label(item.pillar)}</span>
                ))}
              </div>
              {!group.length ? <div className="mt-3 text-xs opacity-70">None observed under the current rule.</div> : null}
            </div>
          );
        })}
      </div>
    </SectionCard>
  );
}

function DriverInteractionGraph({ graph, driverRegister }: { graph: RecordValue; driverRegister: RecordValue[] }) {
  const nodes = rows(graph.nodes);
  const edges = rows(graph.edges);
  const pillarNodes = nodes.filter((node) => text(node.kind) === "DRIVER_PILLAR");
  const stateNode = nodes.find((node) => text(node.kind) === "INSTITUTIONAL_STATE");
  const [pinnedId, setPinnedId] = useState<string | null>(null);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const selectedId = pinnedId ?? hoveredId;
  const selected = pillarNodes.find((node) => String(node.id) === selectedId) ?? null;
  const selectedClass = text(selected?.driver_class);
  const classificationEdge = selected ? edges.find((edge) => String(edge.source) === String(selected.id) && text(edge.relation) === "CLASSIFIED_AS") : undefined;
  const stateSelectionEdge = selected ? edges.find((edge) => String(edge.source) === `DRIVER_CLASS:${selectedClass}` && String(edge.target) === "STATE:CURRENT" && text(edge.relation) === "CAN_CONSTRAIN") : undefined;
  const selectedContextEdge = selected ? edges.find((edge) => String(edge.source) === `DRIVER_CLASS:${selectedClass}` && String(edge.target) === "STATE:CURRENT" && !["CLASSIFIED_AS", "CAN_CONSTRAIN"].includes(text(edge.relation))) : undefined;

  if (!pillarNodes.length) {
    return (
      <SectionCard title="Driver interaction graph" description="Governed classification and state-selection relationships. Edges express only relationships supplied by the canonical graph projection.">
        <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50 p-5 text-sm leading-6 text-slate-600">
          The graph is not present in the current materialized projection. Re-materialize the canonical Trust Intelligence snapshot after deploying the graph transport change.
        </div>
      </SectionCard>
    );
  }

  return (
    <SectionCard title="Driver interaction graph" description="A governed relationship view built from the canonical graph nodes and edges. Where the backend supplies no state-selection edge, the condition is explicitly shown as context only.">
      <div className="grid min-w-0 max-w-full gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,320px)]">
        <div className="min-w-0 max-w-full overflow-hidden rounded-2xl bg-slate-950 p-4 sm:p-5">
          <div className="grid gap-3">
            {pillarNodes.map((node) => {
              const active = selectedId === String(node.id);
              const driverClass = text(node.driver_class);
              const classEdge = edges.find((edge) => String(edge.source) === String(node.id) && text(edge.relation) === "CLASSIFIED_AS");
              const stateSelectionEdge = edges.find((edge) => String(edge.source) === `DRIVER_CLASS:${driverClass}` && String(edge.target) === "STATE:CURRENT" && text(edge.relation) === "CAN_CONSTRAIN");
              const contextEdge = edges.find((edge) => String(edge.source) === `DRIVER_CLASS:${driverClass}` && String(edge.target) === "STATE:CURRENT" && !["CLASSIFIED_AS", "CAN_CONSTRAIN"].includes(text(edge.relation)));
              return (
                <button
                  key={String(node.id)}
                  type="button"
                  aria-pressed={pinnedId === String(node.id)}
                  onClick={() => setPinnedId(pinnedId === String(node.id) ? null : String(node.id))}
                  onMouseEnter={() => setHoveredId(String(node.id))}
                  onFocus={() => setHoveredId(String(node.id))}
                  onMouseLeave={() => setHoveredId(null)}
                  onBlur={() => setHoveredId(null)}
                  className={`grid min-w-0 gap-2 rounded-2xl border p-3 text-left transition lg:grid-cols-[minmax(0,1fr)_28px_minmax(0,0.8fr)_minmax(0,0.7fr)_minmax(0,0.8fr)] lg:items-center ${active ? "border-cyan-300 bg-slate-800" : "border-slate-700 bg-slate-900"}`}
                >
                  <span className="min-w-0 rounded-xl border border-slate-700 bg-slate-950 p-3">
                    <span className="block break-words text-sm font-semibold text-white">{label(node.pillar)}</span>
                    <span className="mt-1 block text-xs text-slate-400">Posture: {label(node.posture)}</span>
                  </span>
                  <span className="text-center text-lg text-cyan-400">{classEdge ? "→" : "—"}</span>
                  <span className="min-w-0 rounded-xl border border-cyan-900 bg-slate-900 p-3">
                    <span className="block break-words text-sm font-semibold text-cyan-100">{label(node.driver_class)}</span>
                    <span className="mt-1 block break-words text-xs text-slate-400">{label(node.condition_type)}</span>
                  </span>
                  <span className={`rounded-lg px-2 py-2 text-center text-[9px] font-semibold uppercase tracking-wide ${stateSelectionEdge ? "border border-orange-800 bg-orange-950/60 text-orange-200" : "border border-slate-700 bg-slate-950 text-slate-400"}`}>
                    {stateSelectionEdge ? "State constraint" : contextEdge ? `Context · ${label(contextEdge.relation)}` : "No state-selection edge"}
                  </span>
                  <span className="min-w-0 rounded-xl border border-slate-700 bg-slate-900 p-3">
                    <span className="block text-[10px] uppercase tracking-[0.12em] text-slate-500">Institutional state</span>
                    <span className="mt-1 block break-words text-sm font-semibold text-white">{stateSelectionEdge ? label(stateNode?.state) : "Context only"}</span>
                  </span>
                </button>
              );
            })}
          </div>
          <div className="mt-4 rounded-xl border border-cyan-800 bg-slate-900 p-3 text-xs leading-5 text-slate-300">
            {driverRegister.length} canonical driver observations are represented. State-selection relationships are rendered only when the canonical graph projection supplies the corresponding edge; absence of an edge is displayed as context only.
          </div>
        </div>
        <div className="min-w-0 max-w-full overflow-hidden rounded-2xl border border-slate-200 bg-slate-50 p-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-500">Relationship detail</div>
          <div className="mt-1 text-xs leading-5 text-slate-500">Hover or focus to inspect; click a row to pin its details.</div>
          {selected ? (
            <div className="mt-3 grid min-w-0 gap-2">
              <div className="min-w-0 max-w-full overflow-hidden rounded-xl bg-white p-3"><div className="text-xs text-slate-500">Pillar</div><div className="mt-1 text-sm font-semibold text-slate-950">{label(selected.pillar)}</div></div>
              <div className="min-w-0 max-w-full overflow-hidden rounded-xl bg-white p-3"><div className="text-xs text-slate-500">Pillar-to-class edge</div><div className="mt-1 text-sm font-semibold text-slate-950">{label(classificationEdge?.relation ?? "Not supplied")}</div></div>
              <div className="min-w-0 max-w-full overflow-hidden rounded-xl bg-white p-3"><div className="text-xs text-slate-500">Classification</div><div className="mt-1"><Pill value={selected.driver_class} driver /></div></div>
              <div className="min-w-0 max-w-full overflow-hidden rounded-xl bg-white p-3"><div className="text-xs text-slate-500">State-selection relationship</div><div className="mt-1 min-w-0 break-words text-sm font-semibold text-slate-950 [overflow-wrap:anywhere]">{stateSelectionEdge ? label(stateSelectionEdge.relation) : "No state-selection edge — context only"}</div><div className="mt-1 min-w-0 break-words text-xs text-slate-500 [overflow-wrap:anywhere]">Basis: {displayCode(stateSelectionEdge?.basis, "No state-selection basis supplied")}</div></div>
              <div className="min-w-0 max-w-full overflow-hidden rounded-xl bg-white p-3"><div className="text-xs text-slate-500">Separate context relationship</div><div className="mt-1 min-w-0 break-words text-sm font-semibold text-slate-950 [overflow-wrap:anywhere]">{selectedContextEdge ? label(selectedContextEdge.relation) : "No separate context edge supplied"}</div><div className="mt-1 min-w-0 break-words text-xs text-slate-500 [overflow-wrap:anywhere]">Basis: {displayCode(selectedContextEdge?.basis, "No context-edge basis supplied")}</div></div>
              <div className="min-w-0 max-w-full overflow-hidden rounded-xl bg-white p-3"><div className="text-xs text-slate-500">TVS context</div><div className="mt-1 min-w-0 break-words text-sm text-slate-800 [overflow-wrap:anywhere]">State: {label(selected.verification_state ?? rec(selected.details).verification_state)}</div><div className="mt-1 min-w-0 break-words text-sm text-slate-800 [overflow-wrap:anywhere]">Band: {label(selected.verification_band ?? rec(selected.details).verification_band)}</div></div>
              <div className="min-w-0 max-w-full overflow-hidden rounded-xl bg-white p-3"><div className="text-xs text-slate-500">Classification basis</div><div className="mt-1 min-w-0 break-words text-sm text-slate-800 [overflow-wrap:anywhere]">{displayCode(selected.details && rec(selected.details).basis, displayCode(classificationEdge?.basis, "Deterministic institutional classification"))}</div></div>
            </div>
          ) : (
            <div className="mt-3 rounded-xl border border-dashed border-slate-300 bg-white p-4 text-sm text-slate-500">Select, hover or focus a pillar relationship to inspect the canonical edge and its basis.</div>
          )}
        </div>
      </div>
    </SectionCard>
  );
}

function LayerDriverHeatmap({ graph }: { graph: RecordValue }) {
  const columns = list(graph.columns);
  const rowData = rows(graph.rows);

  if (!rowData.length) {
    return (
      <SectionCard title="Layer × driver pressure" description="Categorical composition counts by layer and driver class. Cells are counts, not weights.">
        <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50 p-5 text-sm leading-6 text-slate-600">
          The layer-by-driver projection is not present in the current materialized projection. Re-materialize the canonical Trust Intelligence snapshot after deploying the graph transport change.
        </div>
      </SectionCard>
    );
  }

  const cols = columns.length ? columns : DRIVER_CLASSES;
  return (
    <SectionCard title="Layer × driver pressure" description="A categorical matrix showing how each institutional layer is distributed across driver classes. Cells represent counts, not contribution weights.">
      <div className="grid gap-2">
        <div className="hidden gap-2 rounded-xl bg-slate-50 px-4 py-3 text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-500 lg:grid lg:grid-cols-[minmax(160px,1.2fr)_repeat(5,minmax(0,1fr))]">
          <div>Layer</div>
          {cols.map((column) => <div key={column} className="text-center">{label(column)}</div>)}
        </div>
        {rowData.map((row) => {
          const counts = rec(row.counts);
          return (
            <div key={String(row.layer)} className="grid gap-2 rounded-2xl border border-slate-200 bg-white p-3 lg:grid-cols-[minmax(160px,1.2fr)_repeat(5,minmax(0,1fr))] lg:items-center">
              <div className="text-sm font-semibold text-slate-950">{label(row.label ?? row.layer)}</div>
              {cols.map((column) => {
                const value = num(counts[column]) ?? 0;
                return (
                  <div key={column} className={`flex min-h-[52px] items-center justify-between rounded-xl border px-3 py-2 lg:justify-center ${value ? driverTone(column) : "border-slate-200 bg-slate-50 text-slate-400"}`}>
                    <span className="text-[10px] font-semibold uppercase tracking-[0.08em] lg:hidden">{label(column)}</span>
                    <span className="text-base font-semibold tabular-nums">{value}</span>
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>
    </SectionCard>
  );
}

function CompositionPressure({ data }: { data: RecordValue }) {
  const boxes: Array<[string, unknown, string]> = [
    ["Binding", data.binding_constraints, "border-orange-200 bg-orange-50 text-orange-950"],
    ["Supporting", data.supporting_conditions, "border-sky-200 bg-sky-50 text-sky-950"],
    ["Countervailing", data.countervailing_conditions, "border-violet-200 bg-violet-50 text-violet-950"],
    ["Unresolved", data.unresolved_conditions, "border-rose-200 bg-rose-50 text-rose-950"],
    ["Freshness pressure", data.freshness_pressure, "border-emerald-200 bg-emerald-50 text-emerald-950"],
    ["Dependency pressure", data.dependency_pressure, "border-slate-200 bg-slate-50 text-slate-900"],
    ["Coverage pressure", data.coverage_pressure, "border-cyan-200 bg-cyan-50 text-cyan-950"],
    ["State-transition pressure", rec(data.transition_pressure).re_evaluation_required_to_change, "border-indigo-200 bg-indigo-50 text-indigo-950"],
  ];

  const valueText = (value: unknown): string => {
    if (Array.isArray(value)) return value.length ? value.map(label).join(" · ") : "None observed";
    if (typeof value === "boolean") return value ? "Present" : "None observed";
    return text(value, "None observed");
  };

  return (
    <SectionCard title="Composition pressure" description="The conditions that can constrain, support, countervail, remain unresolved, create freshness/dependency pressure or require state re-evaluation.">
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {boxes.map(([heading, value, classes]) => (
          <div key={heading} className={`min-w-0 rounded-2xl border p-4 ${classes}`}>
            <div className="text-[10px] font-semibold uppercase tracking-[0.14em]">{heading}</div>
            <div className="mt-2 break-words text-sm font-semibold leading-5">{valueText(value)}</div>
          </div>
        ))}
      </div>
      <div className="mt-3 grid gap-3 md:grid-cols-3">
        <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4"><div className="text-[10px] uppercase tracking-[0.14em] text-slate-500">Conflicting signals</div><div className="mt-1 text-xl font-semibold text-slate-950">{count(data.conflicting_signal_count)}</div></div>
        <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4"><div className="text-[10px] uppercase tracking-[0.14em] text-slate-500">Dominant constraint</div><div className="mt-1 break-words text-sm font-semibold text-slate-950">{label(data.dominant_constraint, )}</div></div>
        <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4"><div className="text-[10px] uppercase tracking-[0.14em] text-slate-500">Selection mechanism</div><div className="mt-1 break-words text-sm font-semibold text-slate-950">{label(data.selection_mechanism)}</div></div>
      </div>
    </SectionCard>
  );
}

function WhatWouldChange({ data }: { data: RecordValue }) {
  const conditions = list(data.required_conditions);
  return (
    <SectionCard title="What would change the state?" description="A conditional rule consequence derived by the backend from the current binding conditions. It is not a forecast, promise or frontend simulation; only a new canonical determination can change institutional posture.">
      <div className="mb-4 rounded-xl border border-cyan-200 bg-cyan-50 px-4 py-3 text-xs font-semibold uppercase tracking-wide text-cyan-950">Conditional consequence · Not a forecast · Canonical re-evaluation required</div>
      <div className="grid gap-4 xl:grid-cols-[0.8fr_1.3fr_0.9fr]">
        <div className="rounded-2xl border border-orange-200 bg-orange-50 p-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-orange-700">Current binding condition</div>
          <div className="mt-2 break-words text-lg font-semibold text-orange-950">{list(data.binding_conditions).join(" · ") || "None"}</div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-500">Required state-transition conditions</div>
          <div className="mt-3 grid gap-2">
            {conditions.map((item) => <div key={item} className="rounded-xl bg-slate-50 px-3 py-2.5 text-sm leading-6 text-slate-800">{item}</div>)}
          </div>
        </div>
        <div className="rounded-2xl border border-cyan-200 bg-cyan-50 p-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-cyan-800">Resulting posture if re-evaluated</div>
          <div className="mt-2 break-words text-lg font-semibold text-cyan-950">{label(data.resulting_posture_if_re_evaluated ?? data.next_state_candidate)}</div>
          <div className="mt-2 text-xs leading-5 text-cyan-900">{displayCode(data.consequence, "A new canonical observation is required before a state transition can be established.")}</div>
          <div className="mt-3 border-t border-cyan-200 pt-2 text-[10px] leading-5 text-cyan-900">Rule: {displayCode(data.selection_rule)} · Code: {displayCode(data.selection_rule_code)} · Version: {displayCode(data.selection_rule_version)}</div>
          <div className="mt-1 text-[10px] text-cyan-900">Predictive: {data.predictive === false ? "No" : "Not supplied"} · Requires canonical re-evaluation: {data.requires_canonical_re_evaluation === true ? "Yes" : "Not supplied"}</div>
        </div>
      </div>
    </SectionCard>
  );
}

function StructuralComposition({ data }: { data: RecordValue }) {
  const layers = rows(data.layers);
  return (
    <SectionCard title="Structural composition" description="Compact four-layer topology. Detailed pillar state remains on Cross-Pillar State; this surface emphasizes the composition context relevant to drivers.">
      <div className="grid gap-3 md:grid-cols-2">
        {layers.map((layer) => {
          const members = rows(layer.members);
          const material = members.filter((member) => text(member.driver_class) !== "DEVELOPING");
          return (
            <div key={String(layer.layer)} className="min-w-0 rounded-2xl border border-slate-200 bg-slate-50 p-4">
              <div className="flex items-center justify-between gap-3">
                <div className="break-words text-base font-semibold text-slate-950">{layerLabel(layer.layer)}</div>
                <div className="shrink-0 text-xs text-slate-500">{members.length} members</div>
              </div>
              <div className="mt-3 grid gap-2">
                {members.map((member) => (
                  <div key={String(member.pillar)} className="flex min-w-0 items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-3 py-2.5">
                    <span className="min-w-0 break-words text-sm font-medium text-slate-900">{label(member.pillar)}</span>
                    <div className="flex shrink-0 items-center gap-2"><Pill value={member.posture} /><Pill value={member.driver_class} driver /></div>
                  </div>
                ))}
              </div>
              {material.length ? <div className="mt-3 text-xs text-slate-500">Material driver members: {material.map((member) => label(member.pillar)).join(", ")}</div> : null}
            </div>
          );
        })}
      </div>
    </SectionCard>
  );
}

function QualificationContext({ data }: { data: RecordValue }) {
  const verificationByLayer = rec(data.by_layer);
  const analyticalByLayer = rec(data.analytical_by_layer ?? {});
  const analytics = rec(data.analytical_composition ?? {});
  const owners = rec(analytics.owner_distribution);
  const layers = Array.from(new Set([...Object.keys(verificationByLayer), ...Object.keys(analyticalByLayer)]));
  return (
    <SectionCard title="Verification and analytical composition" description="Layer-level qualification and specialist analytical ownership. Detailed verification and analytical inspection remain with their specialist surfaces.">
      <div className="grid gap-4 xl:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="text-sm font-semibold text-slate-950">Verification composition by layer</div>
          <div className="mt-3 grid gap-2">
            {layers.map((layer) => {
              const distribution = rec(verificationByLayer[layer]);
              const items = entriesOf(distribution).filter(([, value]) => (num(value) ?? 0) > 0).map(([key, value]) => `${label(key)} ${count(value)}`).join(" · ");
              return <div key={layer} className="flex min-w-0 items-start justify-between gap-3 rounded-xl bg-slate-50 px-3 py-3"><span className="min-w-0 break-words text-sm font-medium text-slate-800">{layerLabel(layer)}</span><span className="break-words text-right text-xs text-slate-600">{items || "Not supplied"}</span></div>;
            })}
          </div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="text-sm font-semibold text-slate-950">Analytical composition by layer</div>
          <div className="mt-3 grid gap-2">
            {layers.map((layer) => {
              const item = rec(analyticalByLayer[layer]);
              return <div key={layer} className="flex min-w-0 items-start justify-between gap-3 rounded-xl bg-slate-50 px-3 py-3"><span className="min-w-0 break-words text-sm font-medium text-slate-800">{layerLabel(layer)}</span><span className="break-words text-right text-xs text-slate-600">{count(item.available)} / {count(item.required)} available · {list(item.owners).map(label).join(", ") || "No owner supplied"}</span></div>;
            })}
          </div>
          <div className="mt-3 flex flex-wrap gap-2">{entriesOf(owners).map(([owner, ownerCount]) => <span key={owner} className="rounded-full border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700">{label(owner)} · {count(ownerCount)}</span>)}</div>
        </div>
      </div>
    </SectionCard>
  );
}

function Methodology({ data, presentation }: { data: RecordValue; presentation: ReturnType<typeof useTIWorkspacePresentation> }) {
  const owners = rec(data.truth_owners);
  const lineage = rec(data.canonical_lineage);
  const priority = list(data.state_selection_priority_order);
  const classificationRules = rec(data.classification_rules);
  const scope = rec(data.data_scope);
  return (
    <SectionCard title="Methodology and provenance" description="Canonical rule, lineage, ownership, classification semantics and interpretation boundaries for this composition analysis.">
      <div className="grid min-w-0 max-w-full gap-4 xl:grid-cols-3">
        <div className="min-w-0 rounded-2xl border border-slate-200 bg-slate-50 p-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">Method definition</div>
          <div className="mt-3 grid gap-3">
            {[
              ["Methodology", data.ui_methodology_name],
              ["Composition model", "State-based structural composition"],
              ["Driver model", "Constraint and condition classification"],
              ["Selection rule", displayCode(data.state_selection_rule_display)],
              ["Rule version", `Rule ${text(data.state_selection_rule_version, "1.0")}`],
            ].map(([heading, value]) => (
              <div key={String(heading)} className="min-w-0 max-w-full">
                <div className="text-xs text-slate-500">{String(heading)}</div>
                <div className={heading === "Snapshot ID"
                  ? "mt-1 block w-full min-w-0 max-w-full break-all whitespace-normal font-mono text-[11px] font-semibold leading-5 text-slate-950"
                  : "mt-1 block min-w-0 max-w-full break-words whitespace-normal text-sm font-semibold text-slate-950 [overflow-wrap:anywhere]"
                }>{displayCode(value)}</div>
              </div>
            ))}
          </div>
        </div>
        <div className="min-w-0 max-w-full overflow-hidden rounded-2xl border border-slate-200 bg-slate-50 p-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">Canonical lineage</div>
          <div
            className="mt-3 grid min-w-0 w-full max-w-full gap-3"
            style={{ minWidth: 0, width: "100%", maxWidth: "100%", overflow: "hidden" }}
          >
            {[
              ["Claim", (lineage.claim_id ?? data.claim_id) !== undefined && (lineage.claim_id ?? data.claim_id) !== null ? `Claim ${text(lineage.claim_id ?? data.claim_id)}` : "Not supplied"],
              ["Canonical version", (lineage.version_number ?? data.version_number) !== undefined && (lineage.version_number ?? data.version_number) !== null ? `Version ${text(lineage.version_number ?? data.version_number)}` : "Not supplied"],
              ["Snapshot ID", text(lineage.snapshot_id ?? data.snapshot_id, "Snapshot reference not supplied")],
              ["Snapshot generated", formatDateTime(lineage.snapshot_generated_at ?? data.generated_at, presentation)],
              ["Snapshot timestamp basis", label(lineage.snapshot_timestamp_basis ?? rec(data).snapshot_timestamp_basis)],
              ["Snapshot contract", text(lineage.snapshot_contract_version, "Not supplied")],
              ["Composition contract", text(lineage.composition_contract_version ?? data.composition_contract_version, "Not supplied")],
              ["Canonical methodology version", text(lineage.methodology_version ?? data.canonical_methodology_version, "Not supplied")],
              ["Methodology reference version", text(data.ui_methodology_version, "Institutional methodology 1.0")],
            ].map(([heading, value]) => {
              const isSnapshotId = heading === "Snapshot ID";
              return (
                <div
                  key={String(heading)}
                  className="min-w-0 w-full max-w-full"
                  style={{ minWidth: 0, width: "100%", maxWidth: "100%" }}
                >
                  <div className="text-xs text-slate-500">{String(heading)}</div>
                  <div
                    className={isSnapshotId
                      ? "mt-1 block w-full min-w-0 max-w-full whitespace-normal font-mono text-[11px] font-semibold leading-5 text-slate-950"
                      : "mt-1 block w-full min-w-0 max-w-full whitespace-normal break-words text-sm font-semibold text-slate-950"
                    }
                    style={isSnapshotId
                      ? {
                          display: "block",
                          minWidth: 0,
                          width: "100%",
                          maxWidth: "100%",
                          whiteSpace: "normal",
                          overflowWrap: "anywhere",
                          wordBreak: "break-all",
                        }
                      : {
                          display: "block",
                          minWidth: 0,
                          maxWidth: "100%",
                          whiteSpace: "normal",
                          overflowWrap: "anywhere",
                        }
                    }
                  >
                    {isSnapshotId ? text(value, "Snapshot reference not supplied") : displayCode(value)}
                  </div>
                </div>
              );
            })}
          </div>
          <div className="mt-3 rounded-xl border border-cyan-200 bg-cyan-50 p-3 text-xs leading-5 text-cyan-950">Snapshot generation time identifies the canonical TI snapshot. It is not substituted for a source measurement timestamp or TVS verification time.</div>
        </div>
        <div className="min-w-0 rounded-2xl border border-slate-200 bg-slate-50 p-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">Truth owners</div>
          <div className="mt-3 grid gap-2">
            {entriesOf(owners).map(([role, owner]) => (
              <div key={role} className="flex min-w-0 items-start justify-between gap-3 rounded-xl bg-white px-3 py-2.5"><span className="shrink-0 text-xs text-slate-500">{label(role)}</span><span className="min-w-0 break-words text-right text-xs font-semibold text-slate-800">{ownerLabel(owner)}</span></div>
            ))}
          </div>
        </div>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <div className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4">
          <div className="text-sm font-semibold text-slate-950">State-selection priority</div>
          <div className="mt-3 grid gap-2">
            {priority.length ? priority.map((item, index) => <div key={`${item}-${index}`} className="flex items-center gap-3 rounded-xl bg-slate-50 px-3 py-2.5"><span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-slate-950 text-xs font-semibold text-white">{index + 1}</span><span className="break-words text-sm font-semibold text-slate-800">{label(item)}</span></div>) : <div className="text-sm text-slate-500">Priority order not supplied.</div>}
          </div>
        </div>
        <div className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4">
          <div className="text-sm font-semibold text-slate-950">Classification rules</div>
          <div className="mt-3 grid gap-2">{entriesOf(classificationRules).map(([key, value]) => <div key={String(key)} className="rounded-xl bg-slate-50 p-3"><div className="text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-500">{label(key)}</div><div className="mt-1 break-words text-xs leading-5 text-slate-700">{displayCode(value)}</div></div>)}</div>
        </div>
        <div className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4">
          <div className="text-sm font-semibold text-slate-950">Data scope</div>
          <div className="mt-3 grid gap-2">{entriesOf(scope).map(([key, value]) => <div key={String(key)} className="flex min-w-0 items-start justify-between gap-3 rounded-xl bg-slate-50 px-3 py-2.5"><span className="text-xs text-slate-500">{label(key)}</span><span className="min-w-0 break-words text-right text-xs font-semibold text-slate-800">{displayCode(value)}</span></div>)}</div>
        </div>
      </div>

      <div className="mt-4 grid gap-3 md:grid-cols-3">
        <div className="rounded-2xl border border-cyan-200 bg-cyan-50 p-4 text-sm leading-6 text-cyan-950"><div className="font-semibold">Contribution boundary</div><div className="mt-1">Numeric contribution is not assigned and browser-side state scoring is disabled.</div></div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 text-sm leading-6 text-slate-700"><div className="font-semibold text-slate-950">Persistence boundary</div><div className="mt-1">{displayCode(data.persistence_limit, "Driver persistence is only established when retained canonical history supports it.")}</div></div>
        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-950"><div className="font-semibold">Interpretation boundary</div><div className="mt-1">{displayCode(data.boundary, "This surface explains governed composition and driver relationships; it does not create a universal trust score or investment recommendation.")}</div></div>
      </div>
    </SectionCard>
  );
}

function layerLabel(value: unknown): string {
  return label(value);
}

export default function TrustIntelligenceTI03CompositionDrivers({
  workspaceId,
  payload,
  analytics,
  eliteAnalytics,
  methodologyVersion,
}: Props) {
  const presentation = useTIWorkspacePresentation();
  const data = useMemo(() => {
    const nested = rec(payload?.subdomain);
    if (Object.keys(nested).length) return nested;
    const direct = rec(payload?.data);
    if (Object.keys(direct).length) return direct;
    const elite = rec(eliteAnalytics);
    if (Object.keys(elite).length) {
      const subdomains = rec(elite.subdomains);
      const composition = rec(subdomains["TI-03"] ?? subdomains["composition-drivers"]);
      if (Object.keys(composition).length) return composition;
    }
    return rec(analytics);
  }, [payload, analytics, eliteAnalytics]);

  const summary = rec(data.state_summary);
  const trace = rows(data.state_determination_trace);
  const driverRegister = rows(data.driver_register);
  const groupedDrivers = rec(data.binding_supporting_countervailing);
  const graphs = rec(data.graphs);
  const graph = rec(graphs.trust_driver_interaction_graph ?? data.driver_interaction_graph);
  const heatmap = rec(graphs.trust_layer_driver_heatmap ?? data.layer_driver_heatmap);
  const pressure = rec(data.composition_pressure);
  const whatChanges = rec(data.what_would_change_state);
  const structural = rec(data.structural_composition);
  const verification = rec(data.verification_composition);
  const [selectedDriver, setSelectedDriver] = useState<RecordValue | null>(null);
  const limitations = Array.isArray(data.limitations) ? data.limitations : [];
  const selected = selectedDriver ?? driverRegister.find((item) => text(item.driver_class) === "BINDING") ?? driverRegister[0] ?? null;

  return (
    <>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="Binding constraints" value={count(summary.binding_constraints)} accent="amber" />
        <MetricCard label="Supporting conditions" value={count(summary.supporting_conditions)} accent="teal" />
        <MetricCard label="Countervailing conditions" value={count(summary.countervailing_conditions)} accent="blue" />
        <MetricCard label="Unresolved conditions" value={count(summary.unresolved_conditions)} accent="slate" />
      </div>

      <div className="mt-5"><StateSummary summary={summary} /></div>
      <div className="mt-5"><ClassificationGuide data={data} /></div>
      <div className="mt-5"><TraceGraph trace={trace} /></div>
      <div className="mt-5"><DriverRegister drivers={driverRegister} onSelect={setSelectedDriver} /></div>
      <div className="mt-5"><EvidenceChain driver={selected} workspaceId={workspaceId} /></div>
      <div className="mt-5"><DriverBuckets groups={groupedDrivers} /></div>
      <div className="mt-5"><DriverInteractionGraph graph={graph} driverRegister={driverRegister} /></div>
      <div className="mt-5"><LayerDriverHeatmap graph={heatmap} /></div>
      <div className="mt-5"><CompositionPressure data={pressure} /></div>
      <div className="mt-5"><WhatWouldChange data={whatChanges} /></div>
      <div className="mt-5"><StructuralComposition data={structural} /></div>
      <div className="mt-5"><QualificationContext data={{ by_layer: verification.by_layer, analytical_by_layer: structural.analytical_by_layer ?? structural.analytics_by_layer, analytical_composition: data.analytical_composition }} /></div>
      <div className="mt-5"><Methodology data={rec(data.methodology)} presentation={presentation} /></div>
      {limitations.length ? <div className="mt-5"><Limitations items={limitations} /></div> : null}
    </>
  );
}
