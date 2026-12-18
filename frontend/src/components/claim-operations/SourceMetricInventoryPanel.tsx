"use client";

import { useMemo, useState } from "react";
import { formatClaimOperationsDateTime, useClaimOperationsRegionalTime, type ClaimOperationsRegionalTime } from "./claimOperationsRegionalTime";
import { formatSourceAdaptiveValue, getDisplayOnlySourceAttributes } from "./sourceAdaptiveAttributes";

type MetricItem = Record<string, unknown>;
type MetricInventory = {
  contract_version?: string;
  claim_type?: string | null;
  policy?: string;
  summary?: Record<string, unknown>;
  items?: unknown[];
};

function record(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown>
    : null;
}

function text(value: unknown, fallback = "Not supplied"): string {
  if (value === null || value === undefined || value === "") return fallback;
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return String(value);
  return fallback;
}

function humanizeToken(value: unknown, fallback = "Not supplied", preserveVersion = false): string {
  const raw = text(value, fallback).trim();
  if (!raw || raw === fallback) return fallback;
  const acronyms: Record<string, string> = {
    api: "API", mcc: "MCC", ttl: "TTL", tps: "TPS", das: "DAS", tvs: "TVS",
    ucs: "UCS", utc: "UTC", eat: "EAT", usd: "USD", eur: "EUR", gbp: "GBP",
    id: "ID", iis: "IIS", rbac: "RBAC", mt5: "MT5", ibkr: "IBKR", csv: "CSV",
  };
  const words = raw.replace(/[_-]+/g, " ").replace(/\s+/g, " ").split(" ").filter(Boolean);
  const rendered = words.filter((word) => preserveVersion || !/^v[12]$/i.test(word)).map((word) => {
    const lower = word.toLowerCase();
    if (acronyms[lower]) return acronyms[lower];
    if (/^[A-Z]{2,}$/.test(word)) return word;
    return lower.charAt(0).toUpperCase() + lower.slice(1);
  });
  return rendered.join(" ") || fallback;
}

function humanizeReasonText(value: string): string {
  const raw = value.trim();
  if (raw && raw === raw.toUpperCase() && /[A-Z]/.test(raw)) return humanizeToken(raw, "");
  return raw
    .replace(/\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b/g, (token) => humanizeToken(token, ""))
    .replace(/\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b/g, (token) => humanizeToken(token, ""))
    .replace(/\s+/g, " ")
    .trim();
}

function humanizeReasons(value: unknown): string {
  const parts = Array.isArray(value) ? value.map(String) : [text(value, "")];
  return parts
    .filter((part) => part.trim())
    .map((part) => part.split(";").map((reason) => humanizeReasonText(reason.trim())).filter(Boolean).join("; "))
    .filter(Boolean)
    .join("; ") || "No explicit exclusion or mapping reason supplied.";
}

function formatMetricTimestamp(value: unknown, presentation: ClaimOperationsRegionalTime): string {
  return formatClaimOperationsDateTime(value, presentation);
}

function sameTimestamp(left: unknown, right: unknown): boolean {
  if (typeof left !== "string" || typeof right !== "string" || !left.trim() || !right.trim()) return false;
  if (left.trim() === right.trim()) return true;
  const hasZone = (value: string) => /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value.trim());
  if (!hasZone(left) || !hasZone(right)) return false;
  const a = Date.parse(left);
  const b = Date.parse(right);
  return Number.isFinite(a) && Number.isFinite(b) && a === b;
}

function formatMetricPeriod(item: MetricItem, presentation: ClaimOperationsRegionalTime): string {
  const start = item.period_start ?? null;
  const end = item.period_end ?? null;
  if (start != null && end != null && sameTimestamp(start, end)) return formatMetricTimestamp(start, presentation);
  if (start == null && end == null) return formatMetricTimestamp(item.reported_at, presentation);
  return `${start == null ? "Start not supplied" : formatMetricTimestamp(start, presentation)} → ${end == null ? "End not supplied" : formatMetricTimestamp(end, presentation)}`;
}

function metricValue(item: MetricItem): string {
  if (item.scope_eligible !== true || item.value_disclosed !== true) {
    return item.scope_status === "SCOPE_UNRESOLVED"
      ? "Withheld — source scope unresolved"
      : "Withheld — outside claim evidence scope";
  }
  const value = item.source_reported_value;
  if (typeof value === "number" && Number.isFinite(value)) {
    return new Intl.NumberFormat("en-US", { maximumFractionDigits: 8 }).format(value);
  }
  if (typeof value === "string" && value.trim()) {
    const raw = value.trim();
    return /[_]/.test(raw) || /^[A-Z0-9]+(?:_[A-Z0-9]+)+$/.test(raw)
      ? humanizeToken(raw)
      : raw;
  }
  return "Not supplied";
}

function dispositionTone(disposition: string): string {
  if (disposition === "ELIGIBLE_SUPPORTING") return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (disposition.includes("CONFLICT")) return "border-red-200 bg-red-50 text-red-800";
  if (disposition.includes("EXCLUDED") || disposition.includes("NOT_ELIGIBLE")) return "border-amber-200 bg-amber-50 text-amber-800";
  if (disposition.includes("UNMAPPED") || disposition.includes("CANDIDATE")) return "border-violet-200 bg-violet-50 text-violet-800";
  return "border-slate-200 bg-slate-50 text-slate-700";
}

export default function SourceMetricInventoryPanel({
  inventory,
  claimType,
  workspaceTimezone,
}: {
  inventory?: Record<string, unknown> | null;
  claimType?: string | null;
  workspaceTimezone?: string;
}) {
  const sharedPresentation = useClaimOperationsRegionalTime();
  const presentation: ClaimOperationsRegionalTime = { ...sharedPresentation, timezone: sharedPresentation.timezone || workspaceTimezone?.trim() || "UTC" };
  const [search, setSearch] = useState("");
  const [dispositionFilter, setDispositionFilter] = useState("ALL");
  const data = record(inventory) as MetricInventory | null;
  const items = useMemo(() => {
    const raw = Array.isArray(data?.items) ? data.items : [];
    return raw.map(record).filter((item): item is MetricItem => item !== null);
  }, [data]);

  const summary = record(data?.summary) ?? {};
  const eligibleCount = Number(summary.eligible_supporting ?? items.filter((item) => item.claim_disposition === "ELIGIBLE_SUPPORTING").length);
  const unmappedCount = Number(summary.unmapped_candidates ?? items.filter((item) => String(item.claim_disposition ?? "").includes("CANDIDATE") || item.claim_disposition === "UNMAPPED_CANDIDATE").length);
  const excludedReviewCount = Number(summary.mapped_but_excluded ?? items.filter((item) => String(item.claim_disposition ?? "").includes("EXCLUDED")).length)
    + Number(summary.not_applicable_to_claim ?? items.filter((item) => String(item.claim_disposition ?? "").includes("NOT_APPLICABLE") || String(item.claim_disposition ?? "").includes("NO_CLAIM_APPLICABILITY")).length)
    + Number(summary.mapping_metadata_incomplete ?? items.filter((item) => String(item.claim_disposition ?? "").includes("METADATA_INCOMPLETE")).length)
    + Number(summary.mapping_applicability_conflicts ?? items.filter((item) => String(item.claim_disposition ?? "").includes("APPLICABILITY_CONFLICT")).length)
    + Number(summary.mapping_applicability_missing ?? items.filter((item) => String(item.claim_disposition ?? "").includes("APPLICABILITY_MISSING")).length)
    + Number(summary.dimension_conflicts ?? items.filter((item) => String(item.claim_disposition ?? "").includes("DIMENSION_CONFLICT")).length)
    + Number(summary.non_numeric_values ?? items.filter((item) => String(item.claim_disposition ?? "").includes("NOT_NUMERIC")).length);

  const visibleItems = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return items.filter((item) => {
      const disposition = String(item.claim_disposition ?? "UNKNOWN");
      if (dispositionFilter !== "ALL" && disposition !== dispositionFilter) return false;
      if (!needle) return true;
      const searchable = [
        item.native_key,
        item.label,
        item.source_system_id,
        item.source_adapter_family,
        item.source_schema_version,
        item.metric_definition_id,
        item.methodology_name,
        item.methodology_version,
        item.mapping_reason,
        item.exclusion_reasons,
      ].map((value) => typeof value === "string" ? value : JSON.stringify(value ?? "")).join(" ").toLowerCase();
      return searchable.includes(needle);
    });
  }, [items, search, dispositionFilter]);

  if (!data || !items.length) {
    return (
      <section className="mb-6 rounded-3xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">IEC source metric inventory</div>
        <h3 className="mt-1 text-lg font-semibold text-slate-950">Source-reported metrics and claim applicability</h3>
        <p className="mt-2 text-sm leading-6 text-slate-600">No source-metric inventory was exposed by this materialized snapshot. This is an unavailable state, not evidence that no metrics exist in the Registry.</p>
      </section>
    );
  }

  return (
    <section className="mb-6 space-y-4 rounded-3xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-4xl">
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-indigo-700">IEC source metric inventory</div>
          <h3 className="mt-1 text-xl font-semibold tracking-tight text-slate-950">Source-reported metrics and claim applicability</h3>
          <p className="mt-2 text-sm leading-6 text-slate-600">Metrics acquired through IEC are preserved with their source semantics. This inventory separates claim applicability from approved source-native mapping, evidence eligibility, and independent verification.</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-600">
          {humanizeToken(claimType ?? data.claim_type, "Claim type unknown")} · Source-reported inventory
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-500">Metric records</div>
          <div className="mt-2 text-2xl font-semibold tabular-nums text-slate-950">{items.length.toLocaleString("en-US")}</div>
          <div className="mt-1 text-xs leading-5 text-slate-500">Deduplicated by source evidence identity in this claim inventory.</div>
        </div>
        <div className="rounded-2xl border border-emerald-200 bg-emerald-50/60 p-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-emerald-800">Eligible supporting</div>
          <div className="mt-2 text-2xl font-semibold tabular-nums text-emerald-950">{Number.isFinite(eligibleCount) ? eligibleCount : 0}</div>
          <div className="mt-1 text-xs leading-5 text-emerald-900">Eligible under the current claim scope; not independent proof of truth.</div>
        </div>
        <div className="rounded-2xl border border-violet-200 bg-violet-50/60 p-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-violet-800">Mapping candidates</div>
          <div className="mt-2 text-2xl font-semibold tabular-nums text-violet-950">{Number.isFinite(unmappedCount) ? unmappedCount : 0}</div>
          <div className="mt-1 text-xs leading-5 text-violet-900">Awaiting a usable approved mapping or claim applicability.</div>
        </div>
        <div className="rounded-2xl border border-amber-200 bg-amber-50/60 p-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-amber-800">Excluded / review required</div>
          <div className="mt-2 text-2xl font-semibold tabular-nums text-amber-950">{Number.isFinite(excludedReviewCount) ? excludedReviewCount : 0}</div>
          <div className="mt-1 text-xs leading-5 text-amber-900">Scope exclusions, mapping gaps, conflicts and unsupported applicability are explained per metric below.</div>
        </div>
      </div>

      <div className={`rounded-xl border p-3 text-xs leading-5 ${eligibleCount > 0 ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-amber-200 bg-amber-50 text-amber-950"}`}>
        <div className="font-semibold">Analytical series readiness</div>
        {eligibleCount > 0
          ? `${eligibleCount.toLocaleString("en-US")} source metric record(s) pass the current supporting-input contract. Graphs must still group series by compatible source, schema, methodology, dimension, period and scope.`
          : "No source-reported metric currently meets the full mapping, claim-applicability, eligibility, numeric-value and quantity-dimension contract for supporting analytics or TVS. Candidate records remain visible for review but are not force-mapped."}
      </div>

      <div className="flex flex-col gap-3 sm:flex-row">
        <input
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search metric, source, schema, methodology, or mapping reason…"
          aria-label="Search source metrics"
          className="min-w-0 flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
        />
        <select
          value={dispositionFilter}
          onChange={(event) => setDispositionFilter(event.target.value)}
          aria-label="Filter source metrics by claim disposition"
          className="rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
        >
          <option value="ALL">All dispositions</option>
          {[...new Set(items.map((item) => String(item.claim_disposition ?? "UNKNOWN")))].sort().map((value) => <option key={value} value={value}>{humanizeToken(value)}</option>)}
        </select>
      </div>

      <div className="max-h-[36rem] overflow-auto rounded-2xl border border-slate-200 shadow-inner">
        <table className="min-w-[1180px] w-full divide-y divide-slate-200">
          <thead className="sticky top-0 z-20 bg-slate-50 shadow-sm">
            <tr>
              {[["Metric / source", "w-[22%]"], ["Source value", "w-[16%]"], ["Period / method", "w-[20%]"], ["Mapping", "w-[14%]"], ["Claim disposition / reason", "w-[28%]"]].map(([label, width]) => (
                <th key={label} className={`sticky top-0 bg-slate-50 px-4 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500 ${width}`}>{label}</th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 bg-white">
            {visibleItems.map((item, index) => {
              const disposition = String(item.claim_disposition ?? "UNKNOWN");
              const mappingStatus = String(item.mapping_status ?? "UNKNOWN");
              const period = formatMetricPeriod(item, presentation);
              const rawReason = Array.isArray(item.exclusion_reasons) && item.exclusion_reasons.length
                ? item.exclusion_reasons
                : item.mapping_reason;
              const reason = humanizeReasons(rawReason);
              const sourceAttributes = getDisplayOnlySourceAttributes(item.source_attributes);
              return (
                <tr key={`${text(item.evidence_id, String(index))}-${text(item.native_key, "metric")}`} className="align-top hover:bg-slate-50/70">
                  <td className="px-4 py-4">
                    <div className="break-words text-sm font-semibold text-slate-950" title={text(item.label, text(item.native_key, "Source metric"))}>{humanizeToken(item.label, humanizeToken(item.native_key, "Source metric"))}</div>
                    <div className="mt-2 break-words text-xs text-slate-600" title={text(item.source_system_id, "Source system unknown")}>{humanizeToken(item.source_system_id, "Source system unknown")}</div>
                    <details className="mt-2 rounded-lg border border-slate-200 bg-slate-50 p-2 text-[11px] leading-5 text-slate-600">
                      <summary className="cursor-pointer font-medium text-slate-700">Source and contract details</summary>
                      <div className="mt-2 grid gap-2">
                        <div><div className="font-semibold text-slate-500">Native metric key</div><div className="break-all font-mono">{text(item.native_key, "Not supplied")}</div></div>
                        <div><div className="font-semibold text-slate-500">Source schema</div><div className="break-words">{text(item.source_schema_version, "Not supplied by source")}</div></div>
                        <div><div className="font-semibold text-slate-500">Adapter family</div><div className="break-words">{humanizeToken(item.source_adapter_family, "Not supplied")}</div></div>
                        <div><div className="font-semibold text-slate-500">Registry evidence identifier</div><div className="break-all font-mono">{text(item.evidence_id, "ID unavailable")}</div></div>
                      </div>
                    </details>
                    {sourceAttributes.length ? (
                      <details className="mt-2 rounded-lg border border-indigo-200 bg-indigo-50/40 p-2">
                        <summary className="cursor-pointer font-medium text-indigo-900">
                          Additional source-reported details ({sourceAttributes.length})
                        </summary>
                        <div className="mt-2 grid gap-2 sm:grid-cols-2">
                          {sourceAttributes.map((attribute) => (
                            <div key={attribute.field} className="min-w-0 rounded-lg border border-indigo-100 bg-white p-2.5">
                              <div className="flex flex-wrap items-start justify-between gap-2">
                                <div className="break-words text-[11px] font-semibold text-slate-900">
                                  {attribute.display_label || humanizeToken(attribute.field, attribute.field)}
                                </div>
                                <span className="shrink-0 rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[9px] font-semibold uppercase tracking-wide text-indigo-800">
                                  Display only
                                </span>
                              </div>
                              <div className="mt-1 break-all font-mono text-[9px] text-slate-500">{attribute.field}</div>
                              <pre className="mt-2 max-h-36 overflow-auto whitespace-pre-wrap break-words text-[11px] leading-5 text-slate-800">
                                {formatSourceAdaptiveValue(attribute.source_reported_value)}
                              </pre>
                              <div className="mt-2 flex flex-wrap gap-2 text-[9px] text-slate-500">
                                <span>{humanizeToken(attribute.value_type, "Source value")}</span>
                                {attribute.source_container ? <span>· {humanizeToken(attribute.source_container)}</span> : null}
                                <span>· Not eligible for claim requirements</span>
                              </div>
                            </div>
                          ))}
                        </div>
                        <p className="mt-2 text-[10px] leading-4 text-indigo-900">
                          These are preserved provider observations. Their field names do not establish canonical meaning, mapping approval, or requirement eligibility.
                        </p>
                      </details>
                    ) : null}
                  </td>
                  <td className="px-4 py-4">
                    <div className="text-sm font-semibold text-slate-900">{metricValue(item)}</div>
                    <div className="mt-1 text-xs text-slate-500">{humanizeToken(item.source_reported_unit, "Unit not supplied")}{item.source_reported_currency ? ` · ${humanizeToken(item.source_reported_currency)}` : ""}</div>
                    <div className="mt-2 text-[10px] uppercase tracking-[0.1em] text-slate-500">{item.source_reported_not_independently_verified === true ? "Source-reported · not independently verified" : "Source status not fully described"}</div>
                  </td>
                  <td className="px-4 py-4 text-xs leading-5 text-slate-600">
                    <div><span className="font-semibold text-slate-500">Period</span><div>{period}</div></div>
                    <div className="mt-2"><span className="font-semibold text-slate-500">Method</span><div title={text(item.methodology_name, "Not supplied")}>{humanizeToken(item.methodology_name)}</div></div>
                    <div className="mt-2"><span className="font-semibold text-slate-500">Definition</span><div title={text(item.metric_definition_id, "Not supplied")}>{humanizeToken(item.metric_definition_id, "Not supplied")}</div></div>
                    <details className="mt-2 rounded-lg border border-slate-200 bg-slate-50 p-2">
                      <summary className="cursor-pointer font-medium text-slate-700">Measurement metadata</summary>
                      <div className="mt-2 space-y-1 text-[11px] leading-5">
                        <div><span className="font-semibold">Method version: </span>{humanizeToken(item.methodology_version, "Not supplied")}</div>
                        <div><span className="font-semibold">Quantity dimension: </span>{humanizeToken(item.quantity_dimension, "Not supplied")}</div>
                        <div><span className="font-semibold">Source-reported period semantics: </span>{humanizeToken(item.source_reported_period_semantics, "Not supplied")}</div>
                        <div><span className="font-semibold">Approved mapping period semantics: </span>{humanizeToken(item.approved_mapping_period_semantics ?? item.period_semantics, "Not established")}</div>
                        <div><span className="font-semibold">Reported at: </span>{formatMetricTimestamp(item.reported_at, presentation)}</div>
                      </div>
                    </details></td>
                  <td className="px-4 py-4">
                    <span className={`inline-flex rounded-full border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.08em] ${mappingStatus === "APPROVED" ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-amber-200 bg-amber-50 text-amber-800"}`}>{humanizeToken(mappingStatus)}</span>
                    <div className="mt-2 text-xs leading-5 text-slate-600" title={text(item.claim_applicability_basis, "Applicability basis not supplied")}>{humanizeToken(item.claim_applicability_basis, "Applicability basis not supplied")}</div>
                    <div className={`mt-2 inline-flex rounded-full border px-2 py-1 text-[10px] font-semibold ${item.scope_eligible === true ? "border-blue-200 bg-blue-50 text-blue-800" : item.scope_status === "SCOPE_UNRESOLVED" ? "border-amber-200 bg-amber-50 text-amber-800" : "border-slate-200 bg-slate-50 text-slate-600"}`}>
                      {item.scope_eligible === true ? "Within declared scope" : item.scope_status === "SCOPE_UNRESOLVED" ? "Scope unresolved" : "Outside scope"}
                    </div>
                    {Array.isArray(item.approved_claim_types) && item.approved_claim_types.length ? (
                      <div className="mt-2 text-[11px] leading-5 text-emerald-800">
                        <span className="font-semibold">Approved claim types:</span> {item.approved_claim_types.map((value) => humanizeToken(value)).join(", ")}
                      </div>
                    ) : null}
                    {Array.isArray(item.supporting_claim_candidates) && item.supporting_claim_candidates.length ? (
                      <div className="mt-1 text-[11px] leading-5 text-violet-800">
                        <span className="font-semibold">Curated candidates:</span> {item.supporting_claim_candidates.map((value) => humanizeToken(value)).join(", ")}
                      </div>
                    ) : null}
                    {item.quantity_dimension_conflict === true ? <div className="mt-2 text-xs font-semibold text-red-700">Unit / dimension conflict</div> : null}
                  </td>
                  <td className="px-4 py-4">
                    <span className={`inline-flex rounded-full border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.08em] ${dispositionTone(disposition)}`}>{humanizeToken(disposition)}</span>
                    <div className="mt-2 text-xs leading-5 text-slate-600" title={Array.isArray(rawReason) ? rawReason.map(String).join("; ") : text(rawReason, "")}>{reason}</div>
                    {Array.isArray(item.matched_requirements) && item.matched_requirements.length ? <div className="mt-2 break-words text-[10px] text-slate-500">Requirements: {item.matched_requirements.map((value) => humanizeToken(value)).join(", ")}</div> : null}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {!visibleItems.length ? <div className="p-6 text-sm text-slate-600">No metric records match the current filter.</div> : null}
      </div>
      <p className="text-xs leading-5 text-slate-500">Showing {visibleItems.length.toLocaleString("en-US")} of {items.length.toLocaleString("en-US")} source-metric records. Metric applicability is not verification; the TVS score may treat eligible metrics only as supporting context, and claim findings require their own approved rule and evidence lineage.</p>
    </section>
  );
}
