"use client";

import React, { useMemo } from "react";
import { SectionCard } from "./TrustIntelligencePrimitives";

type RecordValue = Record<string, unknown>;

type PillarMetric = {
  pillar: string;
  total: number;
  computed: number;
  tps: number;
  das: number;
};

function record(value: unknown): RecordValue {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as RecordValue)
    : {};
}

function numberValue(value: unknown): number {
  const n = Number(value);
  return Number.isFinite(n) ? Math.max(0, n) : 0;
}

function label(value: string): string {
  return value
    .toLowerCase()
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function barWidth(value: number, max: number): string {
  if (max <= 0 || value <= 0) return "0%";
  return `${Math.max(3, Math.min(100, (value / max) * 100))}%`;
}

function BarRow({
  name,
  value,
  max,
  tone,
}: {
  name: string;
  value: number;
  max: number;
  tone: "tps" | "das" | "coverage";
}) {
  const fill =
    tone === "tps"
      ? "bg-sky-500"
      : tone === "das"
        ? "bg-teal-500"
        : "bg-slate-700";
  return (
    <div className="grid grid-cols-[minmax(100px,0.95fr)_minmax(0,1.55fr)_52px] items-center gap-3">
      <div className="truncate text-[10px] font-medium text-slate-700">{name}</div>
      <div className="h-2.5 overflow-hidden rounded-full bg-slate-100">
        <div className={`h-full rounded-full ${fill}`} style={{ width: barWidth(value, max) }} />
      </div>
      <div className="text-right text-[10px] font-semibold tabular-nums text-slate-900">{value}</div>
    </div>
  );
}

function GraphPanel({
  title,
  description,
  rows,
  tone,
  empty,
}: {
  title: string;
  description: string;
  rows: Array<{ name: string; value: number }>;
  tone: "tps" | "das" | "coverage";
  empty: string;
}) {
  const max = Math.max(1, ...rows.map((row) => row.value));
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-[0_12px_28px_-28px_rgba(15,23,42,0.55)]">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">Institutional analytical view</div>
          <h3 className="mt-1 text-sm font-semibold text-slate-950">{title}</h3>
          <p className="mt-1 text-[11px] leading-5 text-slate-500">{description}</p>
        </div>
        <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-500">Canonical</span>
      </div>
      {rows.length ? (
        <div className="mt-5 space-y-3">
          {rows.map((row) => (
            <BarRow key={row.name} name={row.name} value={row.value} max={max} tone={tone} />
          ))}
        </div>
      ) : (
        <div className="mt-5 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-3 py-6 text-center text-xs text-slate-500">
          {empty}
        </div>
      )}
    </div>
  );
}

export default function TrustIntelligenceAnalyticalCommandGraphs({
  analytical,
}: {
  analytical: RecordValue;
}) {
  const pillarProfiles = record(analytical.pillar_profiles);

  const rows = useMemo<PillarMetric[]>(() => {
    return Object.entries(pillarProfiles)
      .map(([pillar, raw]) => {
        const profile = record(raw);
        const owners = record(profile.owners);
        const total = numberValue(profile.observation_count);
        const computed = numberValue(profile.computed_observation_count);
        return {
          pillar,
          total,
          computed,
          tps: numberValue(owners.TPS),
          das: numberValue(owners.DAS),
        };
      })
      .sort((a, b) => b.total - a.total || a.pillar.localeCompare(b.pillar));
  }, [pillarProfiles]);

  const tpsRows = rows.map((row) => ({ name: label(row.pillar), value: row.tps }));
  const dasRows = rows.map((row) => ({ name: label(row.pillar), value: row.das }));
  const coverageRows = rows.map((row) => ({
    name: label(row.pillar),
    value: row.total > 0 ? Number(((row.computed / row.total) * 100).toFixed(1)) : 0,
  }));

  const tpsTotal = numberValue(record(analytical.analytics_owners).TPS);
  const dasTotal = numberValue(record(analytical.analytics_owners).DAS);
  const computed = numberValue(analytical.computed_observation_count);
  const total = numberValue(analytical.total_observation_count);
  const iec = record(analytical.iec_source_metrics);
  const iecSummary = record(iec.summary);
  const iecPillarCounts = record(iec.pillar_record_distribution);
  const iecRows = Object.entries(iecPillarCounts).map(([pillar, value]) => ({ name: label(pillar), value: numberValue(value) })).sort((a, b) => b.value - a.value || a.name.localeCompare(b.name));

  return (
    <SectionCard
      title="Institutional analytical monitoring"
      description="Three non-recalculating views expose how canonical specialist analytics are distributed across the eleven pillars. TPS remains performance-owned, DAS remains domain-analytics-owned, and Institutional Trust only visualizes the supplied observations."
      className="mt-5"
    >
      <div className="mb-4 grid gap-3 md:grid-cols-3">
        <div className="rounded-xl border border-sky-200 bg-sky-50/60 px-3 py-3">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-sky-700">TPS observations</div>
          <div className="mt-1 text-xl font-semibold text-sky-950">{tpsTotal}</div>
          <div className="mt-1 text-[10px] text-sky-900/65">Trading Performance System outputs currently carried by Claim Operations.</div>
        </div>
        <div className="rounded-xl border border-teal-200 bg-teal-50/60 px-3 py-3">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-teal-700">DAS observations</div>
          <div className="mt-1 text-xl font-semibold text-teal-950">{dasTotal}</div>
          <div className="mt-1 text-[10px] text-teal-900/65">Domain Analytics System outputs currently carried by Claim Operations.</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-3">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-600">Computed coverage</div>
          <div className="mt-1 text-xl font-semibold text-slate-950">{total ? `${((computed / total) * 100).toFixed(1)}%` : "Not supplied"}</div>
          <div className="mt-1 text-[10px] text-slate-500">{computed} computed observations out of {total} canonical observations.</div>
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <GraphPanel
          title="TPS by pillar"
          description="Observation ownership by lower pillar. Zero means no TPS observation is currently materialized in the supplied canonical analytical profile."
          rows={tpsRows}
          tone="tps"
          empty="No TPS-owned observations are currently supplied to this Institutional Trust read model."
        />
        <GraphPanel
          title="DAS by pillar"
          description="Observation ownership by lower pillar, preserving the canonical DAS counts without creating new metrics."
          rows={dasRows}
          tone="das"
          empty="No DAS-owned observations are currently supplied to this Institutional Trust read model."
        />
        <GraphPanel
          title="Computed analytical coverage"
          description="Computed observations as a percentage of all canonical observations available for each pillar."
          rows={coverageRows}
          tone="coverage"
          empty="No canonical analytical observation coverage is currently supplied."
        />
      </div>

      <div className="mt-4 rounded-2xl border border-indigo-200 bg-indigo-50/40 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2"><div><h3 className="text-sm font-semibold text-slate-950">IEC source-reported metrics by pillar</h3><p className="mt-1 text-[11px] leading-5 text-slate-600">Source-metric inventory count. These source-reported observations are not added to TPS/DAS computed coverage.</p></div><span className="rounded-md border border-indigo-200 bg-white px-2.5 py-1 text-[10px] font-semibold uppercase text-indigo-800">{String(iec.status ?? "NOT_YET_MATERIALIZED").replaceAll("_", " ")}</span></div>
        <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-4"><div className="rounded-lg border border-indigo-100 bg-white px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-slate-500">Source metric records</div><div className="mt-1 text-lg font-semibold">{numberValue(iecSummary.source_metric_records).toLocaleString("en-US")}</div></div><div className="rounded-lg border border-indigo-100 bg-white px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-slate-500">Eligible supporting</div><div className="mt-1 text-lg font-semibold">{numberValue(iecSummary.eligible_supporting).toLocaleString("en-US")}</div></div><div className="rounded-lg border border-indigo-100 bg-white px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-slate-500">Eligible disclosed</div><div className="mt-1 text-lg font-semibold">{numberValue(iecSummary.eligible_values_disclosed).toLocaleString("en-US")}</div></div><div className="rounded-lg border border-indigo-100 bg-white px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-slate-500">Diagnostic graphable</div><div className="mt-1 text-lg font-semibold">{numberValue(iecSummary.diagnostic_graphable_source_reported_observations).toLocaleString("en-US")}</div></div></div>
        {iecRows.length ? <div className="mt-4 grid gap-2 md:grid-cols-2 xl:grid-cols-3">{iecRows.map((row) => <div key={row.name} className="rounded-lg border border-indigo-100 bg-white px-3 py-2"><div className="flex items-center justify-between gap-2"><span className="text-[11px] font-medium text-slate-700">{row.name}</span><span className="text-[12px] font-semibold tabular-nums text-slate-950">{row.value.toLocaleString("en-US")}</span></div><div className="mt-1.5 h-2 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full bg-indigo-500" style={{ width: `${Math.min(100, row.value / Math.max(1, ...iecRows.map((item) => item.value)) * 100)}%` }} /></div></div>)}</div> : <div className="mt-3 rounded-lg border border-dashed border-indigo-200 bg-white px-3 py-4 text-center text-[11px] text-slate-600">IEC source metric inventory has not yet been materialized into the current claim/version projections.</div>}
      </div>

      <div className="mt-4 rounded-xl border border-blue-100 bg-blue-50/60 px-4 py-3 text-xs leading-5 text-blue-950">
        This overview intentionally visualizes ownership and coverage rather than producing Sharpe ratios, performance returns, trust scores, materiality findings or other specialist calculations in the browser.
      </div>
    </SectionCard>
  );
}
