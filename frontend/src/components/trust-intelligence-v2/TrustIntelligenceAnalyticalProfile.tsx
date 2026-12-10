"use client";
import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";
import { useEffect, useMemo, useState } from "react";
import { api, type TrustIntelligenceAnalyticalHistoryResponse } from "@/lib/api";
import { SectionCard } from "./TrustIntelligencePrimitives";
import TrustIntelligenceAnalyticalTimeline from "./TrustIntelligenceAnalyticalTimeline";
import { humanizeKey } from "./TrustIntelligenceUtils";
export type TIAnalyticsRecord = Record<string, unknown>;
type Props = {
  workspaceId: number;
  pillar: string;
  profile: TIAnalyticsRecord;
};
function record(value: unknown): TIAnalyticsRecord {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as TIAnalyticsRecord)
    : {};
}
function rows(value: unknown): TIAnalyticsRecord[] {
  return Array.isArray(value)
    ? value.filter(
        (item): item is TIAnalyticsRecord =>
          Boolean(item && typeof item === "object" && !Array.isArray(item)),
      )
    : [];
}
function text(value: unknown, fallback = "Not supplied"): string {
  if (typeof value === "string" && value.trim()) return value.trim();
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return fallback;
}
function metricLabel(item: TIAnalyticsRecord): string {
  const raw = text(item.label ?? item.key, "Metric");
  return humanizeKey(raw);
}
function ownerLabel(value: unknown): string {
  const owner = text(value, "Unknown owner");
  if (owner === "TPS") return "Trading Performance System";
  if (owner === "DAS") return "Domain Analytics System";
  if (owner === "TVS") return "Trading Verification System";
  if (owner === "IEC") return "IEC · Source-reported metrics";
  return humanizeKey(owner);
}
function displayToken(value: unknown, fallback = "Not supplied"): string {
  const raw = text(value, fallback);
  return humanizeKey(raw);
}
function numeric(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}
function formatNumber(value: unknown): string {
  const n = numeric(value);
  if (n == null) return text(value);
  return Math.abs(n) >= 1000
    ? n.toLocaleString(undefined, { maximumFractionDigits: 2 })
    : n.toFixed(Math.abs(n) < 10 ? 3 : 2);
}
function searchValue(value: unknown): string {
  if (value === null || value === undefined) return "";
  try {
    return typeof value === "string" ? value : JSON.stringify(value);
  } catch {
    return String(value);
  }
}
function ObservationValue({ value }: { value: unknown }) {
  if (value === null || value === undefined) return <span className="font-medium text-slate-700">Not supplied</span>;
  if (typeof value === "string" || typeof value === "number") {
    return <span className="break-words text-base font-semibold text-slate-950">{typeof value === "number" ? formatNumber(value) : value}</span>;
  }
  if (typeof value === "boolean") {
    return <span className="text-base font-semibold text-slate-950">{value ? "Yes" : "No"}</span>;
  }
  if (Array.isArray(value)) {
    return (
      <details className="mt-1 rounded-lg border border-slate-200 bg-slate-50 p-2">
        <summary className="cursor-pointer text-sm font-semibold text-slate-800">{value.length} structured item{value.length === 1 ? "" : "s"} · inspect</summary>
        <div className="mt-2 space-y-2">
          {value.slice(0, 12).map((item, index) => (
            <div key={index} className="rounded-md border border-slate-200 bg-white p-2">
              <div className="mb-1 text-[11px] font-bold uppercase text-slate-600">Item {index + 1}</div>
              {item && typeof item === "object" ? <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words text-xs leading-5 text-slate-800">{JSON.stringify(item, null, 2)}</pre> : <span className="text-xs text-slate-800">{String(item ?? "Not supplied")}</span>}
            </div>
          ))}
          {value.length > 12 ? <div className="text-[11px] font-medium text-slate-600">Showing 12 of {value.length} items in the quick view.</div> : null}
        </div>
        <details className="mt-2 rounded-md border border-slate-200 bg-white p-2">
          <summary className="cursor-pointer text-xs font-semibold text-slate-700">Inspect complete array payload</summary>
          <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap break-words text-xs leading-5 text-slate-800">{JSON.stringify(value, null, 2)}</pre>
        </details>
      </details>
    );
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    return (
      <details className="mt-1 rounded-lg border border-slate-200 bg-slate-50 p-2">
        <summary className="cursor-pointer text-sm font-semibold text-slate-800">{entries.length} structured field{entries.length === 1 ? "" : "s"} · inspect</summary>
        <dl className="mt-2 grid gap-2 sm:grid-cols-2">
          {entries.slice(0, 24).map(([key, child]) => (
            <div key={key} className="min-w-0 rounded-md border border-slate-200 bg-white p-2">
              <dt className="text-[11px] font-semibold uppercase tracking-[0.06em] text-slate-600">{humanizeKey(key)}</dt>
              <dd className="mt-1 break-words text-[13px] leading-5 text-slate-900">{child === null || child === undefined ? "Not supplied" : typeof child === "object" ? searchValue(child) : String(child)}</dd>
            </div>
          ))}
        </dl>
        {entries.length > 24 ? <div className="mt-2 text-[11px] text-slate-600">Showing 24 of {entries.length} fields. Use the raw payload to inspect complete detail.</div> : null}
        <details className="mt-2 rounded-md border border-slate-200 bg-white p-2">
          <summary className="cursor-pointer text-xs font-semibold text-slate-700">Raw structured payload</summary>
          <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap break-words text-xs leading-5 text-slate-800">{JSON.stringify(value, null, 2)}</pre>
        </details>
      </details>
    );
  }
  return <span className="text-[13px] text-slate-800">{String(value)}</span>;
}
function historyPoints(history: TIAnalyticsRecord | null): TIAnalyticsRecord[] {
  return rows(history?.series).flatMap((item) => rows(item.points));
}
function HistoryObservationRegister({ history }: { history: TIAnalyticsRecord | null }) {
  const presentation = useTIWorkspacePresentation();
  const points = historyPoints(history);
  const [filter, setFilter] = useState("");
  const [visibleCount, setVisibleCount] = useState(30);
  const query = filter.trim().toLowerCase();
  const filtered = points.filter((point) => !query || [
    point.label, point.key, point.owner, point.state, point.claim_id, point.version_number,
    point.series_id, point.source_system_id, point.source_system, point.evidence_id,
    point.mapping_status, point.scope_status, point.timestamp_basis,
    searchValue(point.value),
  ].map(searchValue).join(" ").toLowerCase().includes(query));
  if (!points.length) return null;
  const displayed = filtered.slice(0, visibleCount);
  return (
    <details className="group mt-5 overflow-hidden rounded-2xl border border-slate-300 bg-slate-50 shadow-sm" open>
      <summary className="flex cursor-pointer list-none items-center justify-between gap-4 border-b border-slate-300 bg-slate-100 px-5 py-4">
        <div>
          <div className="text-[11px] font-bold uppercase tracking-[0.15em] text-slate-700">Canonical observation register</div>
          <div className="mt-1 text-base font-semibold text-slate-950">{points.length} governed observation{points.length === 1 ? "" : "s"}</div>
          <div className="mt-1 text-xs text-slate-700">Canonical record inventory · retained source values and provenance</div>
        </div>
        <span className="shrink-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-[10px] font-bold uppercase tracking-[0.1em] text-slate-800 shadow-sm">
          <span className="group-open:hidden">Expand register</span><span className="hidden group-open:inline">Collapse register</span>
        </span>
      </summary>
      <div className="border-b border-slate-300 bg-white p-4">
        <label className="mb-2 block text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-700" htmlFor="cps-canonical-observation-search">Find a governed observation</label>
        <input
          id="cps-canonical-observation-search"
          value={filter}
          onChange={(event) => { setFilter(event.target.value); setVisibleCount(30); }}
          placeholder="Search metric, owner, claim/version, state or evidence reference"
          aria-label="Search canonical observation register"
          className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-950 outline-none placeholder:text-slate-500 focus:border-slate-600 focus:ring-2 focus:ring-slate-200"
        />
      </div>
      <div className="space-y-3 p-4">
        {displayed.map((point, index) => {
          const owner = text(point.owner, "Unknown owner").toUpperCase();
          const isIec = owner === "IEC";
          const disclosed = point.value_disclosed === true && point.scope_eligible === true;
          const ownerTone = isIec
            ? "border-violet-300 bg-violet-50 text-violet-900"
            : owner === "TPS"
              ? "border-sky-300 bg-sky-50 text-sky-900"
              : owner === "DAS"
                ? "border-amber-300 bg-amber-50 text-amber-900"
                : "border-slate-300 bg-slate-100 text-slate-800";
          const observationTime = point.timestamp ? presentation.formatTimestamp(point.timestamp, "Timestamp not supplied") : "Timestamp not supplied";
          const recordTime = point.record_timestamp ? presentation.formatTimestamp(point.record_timestamp, "Not supplied") : "Not supplied";
          const producerTime = point.producer_generated_at ? presentation.formatTimestamp(point.producer_generated_at, "Not supplied") : "Not supplied";
          const snapshotTime = point.snapshot_generated_at ? presentation.formatTimestamp(point.snapshot_generated_at, "Not supplied") : "Not supplied";
          return (
            <article key={`${text(point.series_id, "series")}-${text(point.claim_id, "claim")}-${text(point.version_number, "version")}-${text(point.evidence_id, "evidence")}-${index}`} className="min-w-0 overflow-hidden rounded-2xl border border-slate-300 bg-white shadow-sm">
              <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50 px-5 py-3">
                <div className="flex min-w-0 flex-wrap items-center gap-2">
                  <span className="text-[11px] font-bold uppercase tracking-[0.1em] text-slate-700">Record {index + 1}</span>
                  <span className={`rounded-md border px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.07em] ${ownerTone}`}>{ownerLabel(point.owner)}</span>
                  <span className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.06em] text-slate-700">{displayToken(point.lineage_class, "Independent claim series")}</span>
                </div>
                <span className="text-xs font-semibold text-slate-700">Claim {text(point.claim_id)} · Version {text(point.version_number)}</span>
              </header>
              <div className="p-5">
                <div className="grid gap-4 lg:grid-cols-[minmax(210px,0.72fr)_minmax(0,1.65fr)]">
                  <div className="min-w-0 rounded-xl border border-slate-300 bg-slate-50 p-4">
                    <div className="text-[11px] font-bold uppercase tracking-[0.12em] text-slate-700">Governed metric / source label</div>
                    <div className="mt-1 text-sm font-semibold text-slate-950">{metricLabel(point)}</div>
                    <div className="mt-4 border-t border-slate-300 pt-3">
                      <div className="text-[11px] font-bold uppercase tracking-[0.12em] text-slate-700">Observed value</div>
                      <div className="mt-1.5 min-h-8"> <ObservationValue value={isIec && !disclosed ? null : point.value} /> </div>
                      {point.unit || point.display_unit ? <div className="mt-2 text-xs font-medium text-slate-700">Unit: {humanizeKey(text(point.display_unit ?? point.unit))}</div> : null}
                    </div>
                    <div className="mt-4 flex flex-wrap gap-2">
                      <span className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[10px] font-semibold text-slate-800">State: {displayToken(point.state, "Not supplied")}</span>
                      {isIec ? <span className={`rounded-md border px-2.5 py-1 text-[10px] font-bold ${disclosed ? "border-violet-300 bg-violet-50 text-violet-900" : "border-amber-300 bg-amber-50 text-amber-900"}`}>{disclosed ? "Disclosed · in scope" : "Value withheld / not eligible"}</span> : null}
                    </div>
                  </div>
                  <div className="min-w-0">
                    <div className="mb-2 text-[11px] font-bold uppercase tracking-[0.13em] text-slate-700">Observation and record provenance</div>
                    <dl className="grid gap-2 sm:grid-cols-2">
                      {[
                        ["Source observation time", observationTime],
                        ["Observation timestamp basis", displayToken(point.timestamp_basis)],
                        ["Claim-record timestamp", recordTime],
                        ["Claim-record timestamp basis", displayToken(point.record_timestamp_basis)],
                        ["Producer generation", producerTime],
                        ["Snapshot generation", snapshotTime],
                        ["Claim / version identity", `${text(point.claim_id)} · Version ${text(point.version_number)}`],
                        ["Methodology", text(point.methodology ?? point.methodology_version, "Not supplied")],
                      ].map(([label, value]) => (
                        <div key={label} className="min-w-0 rounded-lg border border-slate-200 bg-white px-3 py-2.5">
                          <dt className="text-[10px] font-bold uppercase tracking-[0.08em] text-slate-600">{label}</dt>
                          <dd className="mt-1 break-words text-[13px] font-semibold leading-5 text-slate-950">{value}</dd>
                        </div>
                      ))}
                    </dl>
                  </div>
                </div>
                {isIec ? (
                  <section className="mt-4 rounded-xl border border-violet-300 bg-violet-50/70 p-4">
                    <div className="text-[11px] font-bold uppercase tracking-[0.12em] text-violet-950">IEC source-reporting identity</div>
                    <dl className="mt-2 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                      {[
                        ["Evidence ID", text(point.evidence_id)],
                        ["Source system", text(point.source_system_id)],
                        ["Metric definition / native key", `${text(point.metric_definition_id)} · ${text(point.native_key ?? point.source_metric_key)}`],
                        ["Mapping status", displayToken(point.mapping_status)],
                        ["Scope status", displayToken(point.scope_status)],
                        ["Claim disposition", displayToken(point.claim_disposition)],
                      ].map(([label, value]) => (
                        <div key={label} className="min-w-0 rounded-lg border border-violet-200 bg-white/80 px-3 py-2">
                          <dt className="text-[10px] font-bold uppercase tracking-[0.08em] text-violet-900">{label}</dt>
                          <dd className="mt-1 break-words text-xs font-semibold leading-5 text-slate-950">{value}</dd>
                        </div>
                      ))}
                    </dl>
                    <p className="mt-3 text-xs font-medium leading-5 text-violet-950">IEC inclusion preserves source reporting; it does not independently verify the reported value.</p>
                  </section>
                ) : null}
              </div>
            </article>
          );
        })}
        {!displayed.length ? <div className="rounded-xl border border-dashed border-slate-300 bg-white px-4 py-8 text-center text-sm font-medium text-slate-700">No observations match this search.</div> : null}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-300 bg-slate-100 px-5 py-3 text-xs font-medium text-slate-700">
        <span>Showing {displayed.length} of {filtered.length} matching records · {points.length} retained observations</span>
        {displayed.length < filtered.length ? <button type="button" onClick={() => setVisibleCount((current) => Math.min(filtered.length, current + 30))} className="rounded-lg border border-slate-400 bg-white px-4 py-2 text-xs font-bold text-slate-900 shadow-sm hover:bg-slate-50">Load 30 more records</button> : null}
      </div>
    </details>
  );
}
function provenanceCards(profile: TIAnalyticsRecord, selected: TIAnalyticsRecord | null, formatTimestamp: (value: unknown, fallback?: string) => string): Array<{ label: string; value: string }> {
  const cards: Array<{ label: string; value: string }> = [];
  const fields: Array<[string, unknown, (value: unknown) => string]> = [
    ["Source owner", profile.source_owner, displayToken],
    ["Source basis", profile.source_basis, displayToken],
    ["Methodology version", profile.methodology_version, text],
    ["Claim type", profile.claim_type, displayToken],
    ["Registry snapshot", profile.registry_snapshot_id, text],
    ["Projection generated", profile.generated_at, (value) => formatTimestamp(value, "")],
  ];
  for (const [label, value, formatter] of fields) {
    if (value !== null && value !== undefined && value !== "") {
      const formatted = formatter(value);
      if (formatted) cards.push({ label, value: formatted });
    }
  }
  if (selected) {
    for (const [label, value] of [
      ["Selected claim/version", `${text(selected.claim_id)} · Version ${text(selected.version_number)}`],
      ["IEC evidence reference", selected.evidence_id],
      ["IEC source system", selected.source_system_id],
      ["IEC mapping version", selected.mapping_version],
      ["IEC disclosure", selected.value_disclosed === true && selected.scope_eligible === true ? "Disclosed · in scope" : "Withheld / not eligible"],
    ] as Array<[string, unknown]>) {
      if (value !== null && value !== undefined && value !== "") cards.push({ label, value: String(value) });
    }
  }
  return cards;
}
function InfoCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-3">
      <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">{label}</div>
      <div className="mt-1 break-words text-sm font-semibold text-slate-950">{value}</div>
    </div>
  );
}
export default function TrustIntelligenceAnalyticalProfile({
  workspaceId,
  pillar,
  profile,
}: Props) {
  const presentation = useTIWorkspacePresentation();
  const observations = useMemo(() => rows(profile.observations), [profile.observations]);
  const iecMetrics = useMemo(() => rows(profile.source_reported_metrics), [profile.source_reported_metrics]);
  const owners = record(profile.owners);
  const verification = record(profile.verification);
  const components = useMemo(() => rows(verification.components), [verification.components]);
  const [remoteCatalogState, setRemoteCatalogState] = useState<{ pillar: string; items: TIAnalyticsRecord[] }>({ pillar, items: [] });
  const remoteCatalog = remoteCatalogState.pillar === pillar ? remoteCatalogState.items : [];
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState("");
  useEffect(() => {
    let active = true;
    setCatalogLoading(true);
    setCatalogError("");
    setRemoteCatalogState({ pillar, items: [] });
    setHistory(null);
    setSelectedMetric("");
    setSelectedOwner("");
    // The API catalogue is constructed from every retained claim/version for
    // the selected pillar. The selected-claim profile alone is not a history
    // catalogue and may legitimately contain zero observations.
    api.getTrustIntelligenceAnalyticalHistory(
      workspaceId,
      "cross-pillar-state",
      pillar,
    ).then((result) => {
      if (!active) return;
      setRemoteCatalogState({ pillar, items: rows(result.metric_catalog) });
    }).catch((err) => {
      if (!active) return;
      setRemoteCatalogState({ pillar, items: [] });
      setCatalogError(err instanceof Error ? err.message : String(err));
    }).finally(() => {
      if (active) setCatalogLoading(false);
    });
    return () => { active = false; };
  }, [workspaceId, pillar]);

  const metricCatalog = useMemo(() => {
    const map = new Map<string, TIAnalyticsRecord>();
    for (const item of [...remoteCatalog, ...observations, ...iecMetrics]) {
      const owner = text(item.owner, "UNKNOWN").toUpperCase();
      const key = text(item.key, "");
      if (!key) continue;
      const identity = `${owner}::${key.toLowerCase()}`;
      const existing = map.get(identity);
      map.set(identity, existing ? { ...existing, ...item } : item);
    }
    return [...map.values()].sort((a, b) =>
      `${text(a.owner)}:${text(a.key)}`.localeCompare(`${text(b.owner)}:${text(b.key)}`),
    );
  }, [remoteCatalog, observations, iecMetrics]);
  const firstMetric = metricCatalog[0];
  const [selectedMetric, setSelectedMetric] = useState("");
  const [selectedOwner, setSelectedOwner] = useState("");
  const selectedMetricRecord = metricCatalog.find((item) => text(item.key, "") === selectedMetric && text(item.owner, "") === selectedOwner) ?? null;
  const [metricFilter, setMetricFilter] = useState("");
  const [history, setHistory] = useState<TrustIntelligenceAnalyticalHistoryResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const filteredMetrics = useMemo(() => {
    const query = metricFilter.trim().toLowerCase();
    if (!query) return metricCatalog;
    return metricCatalog.filter((item) =>
      [metricLabel(item), ownerLabel(item.owner), displayToken(item.state), item.source_system_id, item.evidence_id, item.metric_definition_id, item.native_key, item.mapping_status, item.scope_status]
        .map(searchValue).join(" ")
        .toLowerCase()
        .includes(query),
    );
  }, [metricCatalog, metricFilter]);
  useEffect(() => {
    if (!metricCatalog.length) {
      if (selectedMetric) setSelectedMetric("");
      if (selectedOwner) setSelectedOwner("");
      setHistory(null);
      setError("");
      setLoading(false);
      return;
    }
    const stillPresent = metricCatalog.some(
      (item) => text(item.key, "") === selectedMetric && text(item.owner, "") === selectedOwner,
    );
    if (!stillPresent) {
      setSelectedMetric(text(firstMetric?.key, ""));
      setSelectedOwner(text(firstMetric?.owner, ""));
      setHistory(null);
      setError("");
    }
  }, [metricCatalog, selectedMetric, selectedOwner, firstMetric]);
  useEffect(() => {
    const selectionIsValid = metricCatalog.some(
      (item) => text(item.key, "") === selectedMetric && text(item.owner, "") === selectedOwner,
    );
    if (!selectedMetric || !selectionIsValid) {
      setHistory(null);
      setLoading(false);
      return;
    }
    let active = true;
    setLoading(true);
    setError("");
    api
      .getTrustIntelligenceAnalyticalHistory(
        workspaceId,
        "cross-pillar-state",
        pillar,
        selectedMetric,
        selectedOwner || undefined,
      )
      .then((result) => {
        if (!active) return;
        setHistory(result);
      })
      .catch((err) => {
        if (!active) return;
        setHistory(null);
        setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [workspaceId, pillar, selectedMetric, selectedOwner, metricCatalog]);
  return (
    <SectionCard
      title="Analytical intelligence"
      description="Summary counts describe the selected canonical claim/version. The metric catalogue and governed histories are discovered across all retained claim versions for this pillar. TPS/DAS specialist observations, IEC source-reported metrics and TVS verification retain separate ownership and counting populations."
    >
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-6">
        <InfoCard label="Selected-claim observed outputs" value={text(profile.observation_count, "0")} />
        <InfoCard label="Selected-claim computed outputs" value={text(profile.computed_observation_count, "0")} />
        <InfoCard label="Selected-claim analytical coverage" value={profile.analytical_coverage_ratio == null ? "Not supplied" : `${(Number(profile.analytical_coverage_ratio) * 100).toFixed(1)}%`} />
        <InfoCard
          label="Selected-claim coverage basis · computed / declared"
          value={profile.domain_computed_count == null || profile.domain_output_count == null
            ? "Numerator / denominator not supplied"
            : `${text(profile.domain_computed_count)} / ${text(profile.domain_output_count)}`}
        />
        <InfoCard label="Selected-claim TPS observations" value={text(owners.TPS, "0")} />
        <InfoCard label="Selected-claim DAS observations" value={text(owners.DAS, "0")} />
        <InfoCard label="IEC metric definitions · retained pillar history" value={String(metricCatalog.filter((item) => text(item.owner, "").toUpperCase() === "IEC").length)} />
      </div>
      <div className="mt-5 grid gap-4 xl:grid-cols-[minmax(0,1.15fr)_minmax(360px,0.85fr)]">
      <div className="mt-5 rounded-2xl border border-slate-200 bg-slate-50 p-4 sm:p-5">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
            <div>
              <div className="text-[10px] font-semibold uppercase tracking-[0.17em] text-slate-500">Canonical analytical register</div>
              <div className="mt-1 text-sm font-semibold text-slate-950">Specialist analytics and IEC source-reported register</div>
              <div className="mt-1 text-[11px] leading-5 text-slate-500">Metric definitions are catalogued across the retained claim/version population; selecting one loads its exact owner-qualified history.</div>
            </div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">{metricCatalog.length} metric definitions · {catalogLoading ? "discovering history" : `${remoteCatalog.length} retained-history definitions`}</div>
          </div>
          <input
            value={metricFilter}
            onChange={(event) => setMetricFilter(event.target.value)}
            placeholder="Filter metric register"
            aria-label="Filter analytical metrics"
            className="mt-3 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-xs text-slate-900 outline-none ring-0 placeholder:text-slate-400 focus:border-slate-400"
          />
          <div className="mt-3 max-h-[360px] overflow-y-auto pr-1">
            <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
              {filteredMetrics.map((item) => {
                const key = text(item.key, "");
                const current = key === selectedMetric && text(item.owner, "") === selectedOwner;
                return (
                  <button
                    key={`${text(item.owner)}:${key}`}
                    type="button"
                    onClick={() => {
                      setSelectedMetric(key);
                      setSelectedOwner(text(item.owner, ""));
                    }}
                    className={`min-w-0 rounded-xl border px-3 py-2.5 text-left transition ${current ? "border-slate-950 bg-slate-950 text-white shadow-sm" : "border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-50"}`}
                  >
                    <span className="block truncate text-xs font-semibold">{metricLabel(item)}</span>
                    <span className="mt-1 block truncate text-[10px] font-semibold uppercase tracking-[0.09em] opacity-75">{ownerLabel(item.owner)} · {displayToken(item.state, "Not supplied")}</span>
                    {item.observed_claim_versions !== undefined ? <span className="mt-1 block text-[10px] opacity-75">Seen in {text(item.observed_claim_versions, "0")} retained claim version(s)</span> : null}
                    {text(item.owner, "").toUpperCase() === "IEC" ? <span className="mt-1 block text-[10px] opacity-75">{item.value_disclosed === true && item.scope_eligible === true ? "Value disclosed · in scope" : "Source value withheld / not eligible"}</span> : null}
                  </button>
                );
              })}
            </div>
            {!filteredMetrics.length ? (
              <div className="rounded-xl border border-dashed border-slate-300 bg-white px-4 py-8 text-center text-xs text-slate-500">{catalogLoading ? "Discovering metric definitions across retained claim versions…" : "No canonical metrics are catalogued for this pillar and retained claim-version population."}</div>
            ) : null}
            {catalogError ? <div className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[10px] leading-4 text-amber-900">Historical metric catalogue could not be loaded: {catalogError}. Showing only metrics present in the selected-claim profile.</div> : null}
          </div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">TVS verification context</div>
              <div className="mt-2 text-xl font-semibold tracking-tight text-slate-950">{formatNumber(verification.score)} / {formatNumber(verification.maximum)}</div>
              <div className="mt-1 inline-flex rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.1em] text-amber-800">{displayToken(verification.band, "Verification band not supplied")}</div>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-right">
              <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">Verification components</div>
              <div className="mt-1 text-sm font-semibold text-slate-950">{components.length}</div>
            </div>
          </div>
          <p className="mt-3 text-[11px] leading-5 text-slate-500">Observed component records and assessed outcomes are separate TVS states. A score or component record is not treated as an assessment unless TVS supplies the corresponding assessment state.</p>
          <div className="mt-4 grid grid-cols-2 gap-2">
            {components.map((component) => (
              <div key={text(component.component)} className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5">
                <div className="text-[9px] font-semibold uppercase tracking-[0.11em] text-slate-500">{displayToken(component.component, "Component")}</div>
                <div className="mt-1 text-sm font-semibold text-slate-950">{formatNumber(component.earned_points)} / {formatNumber(component.maximum_points)}</div>
                <div className="mt-1 text-[9px] font-medium uppercase tracking-[0.09em] text-slate-500">{displayToken(component.assessment_state, "Not assessed")}</div>
              </div>
            ))}
          </div>
          {!components.length ? <div className="mt-3 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-4 py-5 text-center text-xs text-slate-500">No canonical TVS component observations are currently supplied.</div> : null}
        </div>
      </div>
        <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 sm:p-5">
          <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Methodology & provenance</div>
          <div className={`mt-3 grid gap-3 ${provenanceCards(profile, selectedMetricRecord, presentation.formatTimestamp).length > 1 ? "sm:grid-cols-2 lg:grid-cols-3" : "sm:grid-cols-1"}`}>
            {provenanceCards(profile, selectedMetricRecord, presentation.formatTimestamp).map((item) => <InfoCard key={item.label} label={item.label} value={item.value} />)}
            {!provenanceCards(profile, selectedMetricRecord, presentation.formatTimestamp).length ? <div className="rounded-xl border border-dashed border-slate-300 bg-white px-3 py-3 text-xs text-slate-500">No canonical provenance metadata is currently supplied.</div> : null}
          </div>
      </div>
      <div className="mt-5 border-t border-slate-200 pt-5">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <div className="text-[11px] font-bold uppercase tracking-[0.16em] text-slate-700">Governed metric history</div>
            <div className="mt-1 text-base font-semibold text-slate-950">{selectedMetric ? metricLabel(selectedMetricRecord ?? {}) : "No metric selected"}</div>
            {selectedMetricRecord ? <div className="mt-1 text-xs font-medium text-slate-700">Owner: {ownerLabel(selectedMetricRecord.owner)} · retained claim versions: {text(selectedMetricRecord.observed_claim_versions, "Not supplied")}</div> : null}
          </div>
          <div className="rounded-full border border-slate-300 bg-slate-100 px-3 py-2 text-[10px] font-bold uppercase tracking-[0.1em] text-slate-800">{loading ? "Loading canonical history" : history ? `${history.history?.observation_count ?? 0} observations` : "Awaiting history"}</div>
        </div>
        {error ? <div className="mt-3 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs leading-5 text-rose-900">{error}</div> : null}
        {history && !loading ? (
            <div className="mt-4">
              {historyPoints(record(history.history)).length ? <TrustIntelligenceAnalyticalTimeline history={record(history.history)} /> : null}
              <HistoryObservationRegister history={record(history.history)} />
              {!historyPoints(record(history.history)).length ? <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-4 py-7 text-center text-xs text-slate-500">No canonical observation records are currently supplied for this metric.</div> : null}
            </div>
          ) : !error && !loading ? <div className="mt-4 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-4 py-7 text-center text-xs text-slate-500">{selectedMetric ? "No canonical observation history is currently supplied for this metric." : catalogLoading ? "Loading the retained metric catalogue…" : "No metric is selected. This pillar has no catalogue entries in the available retained claim versions."}</div> : null}
      </div>
    </SectionCard>
  );
}
