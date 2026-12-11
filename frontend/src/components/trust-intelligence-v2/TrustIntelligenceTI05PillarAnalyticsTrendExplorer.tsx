"use client";

import { useEffect, useId, useMemo, useState } from "react";
import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";
import { api, type TrustIntelligenceAnalyticalHistoryResponse } from "@/lib/api";

type Row = Record<string, unknown>;
type Metric = Row & {
  key: string;
  owner: string;
  label?: string;
  state?: string;
  value_kind?: string;
  temporal_eligibility?: string;
  limitations?: unknown[];
  required_inputs?: unknown[];
  currency_code?: unknown;
  currency?: unknown;
  unit_label?: unknown;
  unit_symbol?: unknown;
  measure_unit?: unknown;
  quantity_kind?: unknown;
  measurement_dimension?: unknown;
  denomination?: unknown;
  precision?: unknown;
  decimal_places?: unknown;
  display_scale?: unknown;
  display_format?: unknown;
  value_format?: unknown;
  number_format?: unknown;
  unit_consistent?: boolean;
  methodology_consistent?: boolean;
};
type Point = Row & { timestamp?: unknown; value?: unknown; unit?: unknown; display_unit?: unknown; display_scale?: unknown; unit_label?: unknown; unit_symbol?: unknown; measure_unit?: unknown; quantity_kind?: unknown; measurement_dimension?: unknown; denomination?: unknown; currency_code?: unknown; currency?: unknown; currency_source?: unknown; precision?: unknown; decimal_places?: unknown; display_format?: unknown; value_format?: unknown; number_format?: unknown; methodology?: unknown; unit_consistent?: unknown; methodology_consistent?: unknown; sequence_index?: unknown };
type Series = Row & { points?: Point[]; series_id?: unknown; comparable?: boolean; connected?: boolean; lineage_class?: unknown; comparability_status?: unknown; methodology_consistent?: boolean; unit_consistent?: boolean };

const PILLARS = [
  ["IDENTITY", "Identity"], ["INFRASTRUCTURE", "Infrastructure"], ["FINANCIAL", "Financial"],
  ["TRADING", "Trading"], ["RISK", "Risk"], ["GOVERNANCE", "Governance"],
  ["DUE_DILIGENCE", "Due Diligence"], ["TRANSPARENCY", "Transparency"],
  ["INTEGRITY", "Integrity"], ["COMPLIANCE", "Compliance"], ["REPUTATION", "Reputation"],
] as const;
const WINDOWS = [{ label: "30 days", value: "30" }, { label: "90 days", value: "90" }, { label: "1 year", value: "365" }, { label: "All history", value: "all" }] as const;

function object(value: unknown): Row {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? value as Row : {};
}
function array(value: unknown): unknown[] { return Array.isArray(value) ? value : []; }
function textItems(value: unknown): string[] {
  const flatten = (item: unknown): string[] => {
    if (item === null || item === undefined) return [];
    if (typeof item === "string") return [item];
    if (Array.isArray(item)) return item.flatMap(flatten);
    if (typeof item === "object") {
      const record = item as Row;
      const candidate = record.message ?? record.description ?? record.reason ?? record.label;
      return candidate === undefined ? [] : flatten(candidate);
    }
    return [String(item)];
  };
  const values = flatten(value);
  if (values.length >= 8 && values.every((item) => item.length === 1)) {
    const joined = values.join("").trim();
    return joined ? [joined] : [];
  }
  return values.map((item) => item.trim()).filter(Boolean);
}

function text(value: unknown, fallback = "Not established"): string {
  return value === null || value === undefined || value === "" ? fallback : typeof value === "string" || typeof value === "number" || typeof value === "boolean" ? String(value) : fallback;
}
function human(value: unknown): string {
  return text(value, "Unknown").replace(/[_-]+/g, " ").toLowerCase().replace(/\b\w/g, (letter) => letter.toUpperCase());
}
function id(metric: Metric): string { return `${metric.owner}::${metric.key}`; }
function metricPriority(metric: Metric): number {
  const state = text(metric.state, "UNKNOWN").trim().toUpperCase();
  const kind = text(metric.value_kind, "UNKNOWN").trim().toUpperCase();
  const eligibility = text(metric.temporal_eligibility, "NOT_ESTABLISHED").trim().toUpperCase();
  if (state === "COMPUTED" && kind === "TIMESTAMPED_SERIES" && eligibility === "ELIGIBLE_IF_COMPARABLE") return 0;
  if (state === "COMPUTED" && kind === "SCALAR" && eligibility === "CLAIM_VERSION_HISTORY_IF_COMPARABLE") return 1;
  if (state === "COMPUTED" && ["NUMERIC_SERIES", "STRUCTURED_SERIES", "STRUCTURED_OUTPUT"].includes(kind)) return 2;
  if (state === "COMPUTED") return 3;
  if (state === "INSUFFICIENT") return 4;
  if (state === "UNAVAILABLE") return 5;
  if (state === "NOT_APPLICABLE") return 6;
  return 7;
}
function stateDisplay(metric: Metric): string {
  const state = text(metric.state, "UNKNOWN").toUpperCase();
  return ["COMPUTED", "UNKNOWN", ""].includes(state) ? "" : ` · ${human(state)}`;
}
function numberValue(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() && Number.isFinite(Number(value))) return Number(value);
  return null;
}
function timestamp(point: Point): number | null {
  const raw = point.timestamp ?? point.observed_at ?? point.effective_at ?? point.time ?? point.date ?? point.period_end ?? point.period_start ?? point.generated_at;
  if (raw === null || raw === undefined || raw === "") return null;
  const parsed = Date.parse(String(raw));
  return Number.isFinite(parsed) ? parsed : null;
}
const ISO_CURRENCY_CODES = new Set([
  "AED", "AFN", "ALL", "AMD", "ANG", "AOA", "ARS", "AUD", "AWG", "AZN", "BAM", "BBD", "BDT", "BGN", "BHD", "BIF", "BMD", "BND", "BOB", "BOV", "BRL", "BSD", "BTN", "BWP", "BYN", "BZD", "CAD", "CDF", "CHE", "CHF", "CHW", "CLF", "CLP", "CNY", "COP", "COU", "CRC", "CUP", "CVE", "CZK", "DJF", "DKK", "DOP", "DZD", "EGP", "ERN", "ETB", "EUR", "FJD", "FKP", "GBP", "GEL", "GHS", "GIP", "GMD", "GNF", "GTQ", "GYD", "HKD", "HNL", "HTG", "HUF", "IDR", "ILS", "INR", "IQD", "IRR", "ISK", "JMD", "JOD", "JPY", "KES", "KGS", "KHR", "KMF", "KPW", "KRW", "KWD", "KYD", "KZT", "LAK", "LBP", "LKR", "LRD", "LSL", "LYD", "MAD", "MDL", "MGA", "MKD", "MMK", "MNT", "MOP", "MRU", "MUR", "MVR", "MWK", "MXN", "MXV", "MYR", "MZN", "NAD", "NGN", "NIO", "NOK", "NPR", "NZD", "OMR", "PAB", "PEN", "PGK", "PHP", "PKR", "PLN", "PYG", "QAR", "RON", "RSD", "RUB", "RWF", "SAR", "SBD", "SCR", "SDG", "SEK", "SGD", "SHP", "SLE", "SLL", "SOS", "SRD", "SSP", "STN", "SVC", "SYP", "SZL", "THB", "TJS", "TMT", "TND", "TOP", "TRY", "TTD", "TWD", "TZS", "UAH", "UGX", "USD", "UYI", "UYU", "UZS", "VED", "VES", "VND", "VUV", "WST", "XAF", "XCD", "XOF", "XPF", "YER", "ZAR", "ZMW", "ZWL"
]);
const UNKNOWN_UNIT_TOKENS = new Set(["", "UNKNOWN", "NOT ESTABLISHED", "UNIT NOT ESTABLISHED", "UNKNOWN UNIT", "N/A", "NA", "NONE", "NULL", "UNDEFINED", "NOT SUPPLIED"]);
const UNIT_METADATA_FIELDS = ["display_unit", "unit_symbol", "unit_label", "measure_unit", "unit"] as const;
const MEASUREMENT_CONTAINERS = [
  "measurement_metadata", "measurementMetadata", "measurement_contract", "measurementContract",
  "unit_metadata", "unitMetadata", "measurement", "measure", "unit_details", "unitDetails",
  "units", "unit", "display_unit", "displayUnit", "unit_symbol", "unitSymbol",
  "metadata", "output_metadata", "outputMetadata", "measurement_spec", "measurementSpec",
  "unit_descriptor", "unitDescriptor", "descriptor", "descriptor_metadata", "descriptorMetadata",
  "spec", "normalization", "currency_normalization", "currencyNormalization",
  "currency_metadata", "currencyMetadata", "currency", "denomination", "denomination_metadata",
  "denominationMetadata", "unit_spec", "unitSpec", "unit_definition", "unitDefinition",
  "measurement_definition", "measurementDefinition", "output_unit_metadata", "outputUnitMetadata",
  "unit_contract", "unitContract", "metric_measurement", "metricMeasurement",
] as const;
const MEASUREMENT_ALIASES: Record<string, string[]> = {
  unit: ["unit", "canonical_unit", "canonicalUnit", "measurement_unit", "measurementUnit", "unit_code", "unitCode", "unit_kind", "unitKind", "unit_type", "unitType", "uom", "uom_code", "unit_name", "unitName", "type", "kind", "code"],
  display_unit: ["display_unit", "displayUnit", "display_symbol", "displaySymbol", "unit_symbol", "unitSymbol", "symbol", "display", "short_label", "shortLabel", "abbreviation", "abbr", "suffix"],
  unit_label: ["unit_label", "display_name", "label", "name"],
  unit_symbol: ["unit_symbol", "unitSymbol", "display_symbol", "displaySymbol", "symbol", "suffix"],
  measure_unit: ["measure_unit", "measurement_unit", "unit_name"],
  quantity_kind: ["quantity_kind", "quantityKind", "measure_kind", "measureKind", "kind"],
  measurement_dimension: ["measurement_dimension", "measurementDimension", "dimension"],
  denomination: ["denomination", "iso_currency_code", "isoCurrencyCode", "currency_code", "currencyCode", "reporting_currency_code", "reportingCurrencyCode", "account_currency_code", "accountCurrencyCode", "account_currency", "accountCurrency", "base_currency", "baseCurrency", "quote_currency", "quoteCurrency"],
  currency_code: ["currency_code", "currencyCode", "iso_currency_code", "isoCurrencyCode", "reporting_currency_code", "reportingCurrencyCode", "account_currency_code", "accountCurrencyCode", "account_currency", "accountCurrency", "base_currency", "baseCurrency", "quote_currency", "quoteCurrency", "currency", "denomination"],
  currency: ["currency", "currency_code", "account_currency", "denomination"],
  currency_source: ["currency_source", "denomination_source"],
  display_scale: ["display_scale", "displayScale", "scale"],
  precision: ["precision", "decimal_places", "decimalPlaces", "display_precision", "displayPrecision"],
  decimal_places: ["decimal_places", "decimalPlaces", "precision", "display_precision", "displayPrecision"],
  display_precision: ["display_precision", "displayPrecision", "precision", "decimal_places", "decimalPlaces"],
  display_format: ["display_format", "value_format", "number_format", "format"],
  value_format: ["value_format", "display_format", "number_format", "format"],
  number_format: ["number_format", "display_format", "value_format", "format"],
  unit_consistent: ["unit_consistent"],
  methodology_consistent: ["methodology_consistent"],
};
function scalarMeasurementValue(value: unknown): string | null {
  if (value === null || value === undefined || typeof value === "object") return null;
  const candidate = String(value).trim();
  return candidate && candidate.toUpperCase() !== "[OBJECT OBJECT]" ? candidate : null;
}
function measurementMetadata(value?: unknown): Row {
  const root = object(value);
  const result: Row = { ...root };
  const queue: Row[] = [root];
  const seen = new Set<Row>();
  // `reporting_currency` is a context field, not automatically a metric denomination.
  // Retain it separately and only apply it below when the metric is monetary.
  let declaredReportingCurrency = "";
  while (queue.length) {
    const current = queue.shift()!;
    if (seen.has(current)) continue;
    seen.add(current);
    for (const container of MEASUREMENT_CONTAINERS) {
      const nested = current[container];
      if (nested && typeof nested === "object" && !Array.isArray(nested)) queue.push(nested as Row);
    }
    // Producers sometimes wrap the same unit schema under names not yet known to
    // this adapter (e.g. currencyDescriptor or measurementUnit). Traverse only
    // metadata-named objects; never walk values/series arrays to infer a unit.
    for (const [name, nested] of Object.entries(current)) {
      if (/^(reporting_currency|reportingCurrency)$/.test(name)) {
        const candidate = scalarMeasurementValue(nested)?.trim().toUpperCase();
        if (candidate && /^[A-Z]{3}$/.test(candidate) && !UNKNOWN_UNIT_TOKENS.has(candidate)) declaredReportingCurrency ||= candidate;
      }
      if (/(currency|denomination)/i.test(name) && nested && typeof nested === "object" && !Array.isArray(nested)) {
        // Producer descriptors commonly store the ISO code as currency: {code:"USD"}.
        // Extract only from a currency-named descriptor; a generic metadata `code`
        // must not be mistaken for a denomination.
        const currencyRecord = nested as Row;
        for (const field of ["currency_code", "currencyCode", "iso_currency_code", "isoCurrencyCode", "reporting_currency_code", "reportingCurrencyCode", "account_currency_code", "accountCurrencyCode", "code", "value", "denomination"]) {
          const code = scalarMeasurementValue(currencyRecord[field])?.trim().toUpperCase();
          if (code && /^[A-Z]{3}$/.test(code) && !UNKNOWN_UNIT_TOKENS.has(code)) {
            result.currency_code = code;
            result.denomination = code;
            result.currency = code;
            break;
          }
        }
      }
      if (/(unit|measure|currency|denomination|metadata|contract|descriptor|normalization|precision|scale|format)/i.test(name) && nested && typeof nested === "object" && !Array.isArray(nested)) {
        queue.push(nested as Row);
      }
    }
    for (const [target, aliases] of Object.entries(MEASUREMENT_ALIASES)) {
      const existing = scalarMeasurementValue(result[target]);
      if (existing && !UNKNOWN_UNIT_TOKENS.has(existing.toUpperCase().replace(/_/g, " "))) continue;
      for (const alias of aliases) {
        const candidate = scalarMeasurementValue(current[alias]);
        if (candidate && !UNKNOWN_UNIT_TOKENS.has(candidate.toUpperCase().replace(/_/g, " "))) {
          result[target] = current[alias];
          break;
        }
      }
      if (target === "unit" && !scalarMeasurementValue(result.unit) && current !== root) {
        const hasDescriptorMarker = ["symbol", "display_unit", "unit_symbol", "measurement_dimension", "quantity_kind", "unit_code"].some((name) => scalarMeasurementValue(current[name]) !== null);
        if (hasDescriptorMarker) {
          for (const alias of ["unit_type", "unitType", "unit_kind", "unitKind", "type", "kind", "name", "value", "canonical_unit", "canonicalUnit"]) {
            const candidate = scalarMeasurementValue(current[alias]);
            const normalized = candidate?.trim().toUpperCase().replace(/[\s-]+/g, "_") ?? "";
            const looksLikeUnit = /^(RATE|RATE_PER_SECOND|RATIO|COUNT|COUNT_PER_DAY|CURRENCY|SECONDS|MILLISECONDS|PRICE_DELTA|PRICE_QUOTE|BASIS_POINTS|RETURN_STDDEV|STRUCTURED(?:_OUTPUT)?|CURRENCY_SERIES(?:_SUMMARY)?|RATE_SERIES|RETURN_SERIES_SUMMARY|STATE|SCORE|PERCENT(?:AGE)?|MULTIPLE|DIMENSIONLESS|TIME|MONEY)$/.test(normalized) || /^[A-Z]{3}$/.test(normalized);
            if (candidate && looksLikeUnit && !UNKNOWN_UNIT_TOKENS.has(candidate.toUpperCase().replace(/_/g, " "))) {
              result.unit = normalized;
              break;
            }
          }
        }
      }
    }
  }
  // Context reporting currency is a denominator only for monetary metrics. Never
  // reinterpret rates, ratios, counts, durations or instrument-price deltas as money.
  const unitTokens = [result.unit, result.quantity_kind, result.measurement_dimension, result.display_format, result.value_format, result.number_format]
    .map((item) => scalarMeasurementValue(item) ?? "")
    .join(" ")
    .toUpperCase()
    .replace(/_/g, " ");
  const monetaryMetric = /CURRENCY|MONEY|MONETARY|MONETARY AMOUNT/.test(unitTokens);
  const explicitCurrency = scalarMeasurementValue(result.currency_code ?? result.denomination ?? result.currency)?.trim().toUpperCase() ?? "";
  if (!explicitCurrency && monetaryMetric && declaredReportingCurrency) {
    result.currency_code = declaredReportingCurrency;
    result.denomination = declaredReportingCurrency;
    result.currency = declaredReportingCurrency;
  }
  // A descriptor object is never returned as the unit string.
  if (result.unit && typeof result.unit === "object") delete result.unit;
  return result;
}
function usableUnit(value: unknown): string | null {
  const candidate = scalarMeasurementValue(value);
  if (!candidate) return null;
  return UNKNOWN_UNIT_TOKENS.has(candidate.toUpperCase().replace(/_/g, " ")) ? null : candidate;
}
function firstUsableUnit(metadata: Row, fallback?: unknown): string {
  const normalized = measurementMetadata(metadata);
  for (const field of UNIT_METADATA_FIELDS) {
    const candidate = usableUnit(normalized[field]);
    if (candidate) return candidate;
  }
  const fallbackMeta = measurementMetadata(fallback);
  for (const field of UNIT_METADATA_FIELDS) {
    const candidate = usableUnit(fallbackMeta[field]);
    if (candidate) return candidate;
  }
  return usableUnit(fallback) ?? "";
}
function suppliedCurrencyCode(metadata: Row, rawUnit: unknown): string {
  const normalized = measurementMetadata(metadata);
  const declared = text(normalized.currency_code ?? normalized.reporting_currency_code ?? normalized.account_currency_code ?? normalized.currency ?? normalized.denomination ?? normalized.reporting_currency ?? normalized.account_currency, "").trim().toUpperCase();
  if (/^[A-Z]{3}$/.test(declared)) return declared;
  const unitCode = usableUnit(rawUnit)?.trim().toUpperCase() ?? "";
  return ISO_CURRENCY_CODES.has(unitCode) ? unitCode : "";
}
function metricUnitLabel(metadataOrUnit?: unknown, unitFallback?: unknown): string {
  const unitMeta = measurementMetadata(metadataOrUnit);
  const unit = firstUsableUnit(unitMeta, unitFallback ?? metadataOrUnit);
  const currencyCode = suppliedCurrencyCode(unitMeta, unit);
  const format = text(unitMeta.display_format ?? unitMeta.value_format ?? unitMeta.number_format ?? unitMeta.quantity_kind ?? unitMeta.measurement_dimension, "").trim().toUpperCase();
  const canonicalUnit = text(unitMeta.unit, "").trim().toUpperCase();
  if (/^[A-Z]{3}$/.test(currencyCode)) return currencyCode;
  if (/(CURRENCY|MONEY|MONETARY)/.test(`${unit} ${canonicalUnit} ${format}`.toUpperCase())) return "Currency · denomination not established";
  if (unit === "%/s" || canonicalUnit === "RATE_PER_SECOND" || /RATE_PER_TIME/.test(format)) return "%/s";
  if (unit === "%" || canonicalUnit === "RATE" || /PERCENT|PROPORTION/.test(`${unit} ${canonicalUnit} ${format}`.toUpperCase())) return "%";
  if (/BASIS[_ -]?POINT|\bBPS\b/i.test(`${unit} ${canonicalUnit} ${format}`)) return "bps";
  if (/^(X|×|RATIO|TIMES|MULTIPLE|MULTIPLIER|LEVERAGE MULTIPLE)$/.test(`${unit} ${canonicalUnit} ${format}`.trim().toUpperCase()) || /RATIO|MULTIPLE/.test(`${unit} ${canonicalUnit} ${format}`.toUpperCase())) return "×";
  if (!unit && /RATIO_OR_MULTIPLE|DIMENSIONLESS/.test(format)) return "×";
  if (!unit && /MONETARY_AMOUNT|CURRENCY/.test(`${canonicalUnit} ${format}`)) return "Currency · denomination not established";
  if (!unit && /DURATION/.test(format) && /TIME/.test(text(unitMeta.measurement_dimension, "").toUpperCase())) return "Unit not established";
  if (!unit) return "Unit not established";
  if (unit.toLowerCase() === "s" || unit.toUpperCase() === "SECONDS") return "s";
  if (unit.toLowerCase() === "ms" || unit.toUpperCase() === "MILLISECONDS") return "ms";
  if (unit.toLowerCase() === "count" || unit.toUpperCase() === "COUNT") return "count";
  if (unit.toUpperCase() === "PRICE_DELTA") return "price delta";
  if (unit.toUpperCase() === "BASIS_POINTS") return "bps";
  if (unit.toUpperCase() === "COUNT_PER_DAY") return "count/day";
  return human(unit);
}
function unitCompatibilitySignature(metadata: Row): string | null {
  const normalized = measurementMetadata(metadata);
  const unit = firstUsableUnit(normalized);
  const format = text(normalized.display_format ?? normalized.value_format ?? normalized.number_format ?? normalized.quantity_kind ?? normalized.measurement_dimension, "").trim().toUpperCase();
  const canonicalUnit = text(normalized.unit, "").trim().toUpperCase();
  if (!unit && /RATIO_OR_MULTIPLE|DIMENSIONLESS/.test(format)) return `RATIO:×:scale=${numberValue(normalized.display_scale) ?? 1}`;
  if (!unit && /MONETARY_AMOUNT|CURRENCY/.test(`${canonicalUnit} ${format}`)) return null;
  if (!unit) return null;
  const scale = numberValue(normalized.display_scale) ?? 1;
  const currencyCode = suppliedCurrencyCode(normalized, unit);
  if (/(CURRENCY|MONEY|MONETARY)/i.test(`${unit} ${canonicalUnit} ${format}`) || currencyCode) {
    // Never join independent monetary histories if their denomination is not explicit.
    if (!currencyCode) return null;
    return `CURRENCY:${currencyCode}:scale=${scale}`;
  }
  if (unit === "%/s" || canonicalUnit === "RATE_PER_SECOND" || /RATE_PER_TIME/.test(format)) return `RATE_PER_TIME:%/s:scale=${scale}`;
  if (unit === "%" || canonicalUnit === "RATE" || /PERCENT|PROPORTION/.test(`${unit} ${canonicalUnit} ${format}`.toUpperCase())) return `RATE:%:scale=${scale}`;
  if (/^(RATIO|X|×|TIMES|MULTIPLE|MULTIPLIER|LEVERAGE MULTIPLE)$/.test(`${unit} ${canonicalUnit} ${format}`.trim().toUpperCase()) || /RATIO|MULTIPLE/.test(`${unit} ${canonicalUnit} ${format}`.toUpperCase())) return `RATIO:×:scale=${scale}`;
  return `${(canonicalUnit || unit).toUpperCase().replace(/\s+/g, " ")}:scale=${scale}`;
}
function numberLabel(value: number, unit?: unknown, metadata: Row = {}): string {
  const merged = measurementMetadata(metadata);
  const suppliedUnit = usableUnit(unit);
  const rawUnit = suppliedUnit ?? firstUsableUnit(merged);
  const currencyCode = suppliedCurrencyCode(merged, rawUnit);
  const unitText = rawUnit ?? "";
  const canonicalUnit = text(merged.unit, "").trim().toUpperCase();
  const format = text(merged.display_format ?? merged.value_format ?? merged.number_format ?? merged.quantity_kind ?? merged.measurement_dimension, "").trim().toUpperCase();
  const scaleCandidate = Number(merged.display_scale);
  const displayScale = Number.isFinite(scaleCandidate) && scaleCandidate !== 0 ? scaleCandidate : 1;
  const displayValue = value * displayScale;
  const rawPrecision = merged.decimal_places ?? merged.precision;
  const precisionCandidate = rawPrecision === null || rawPrecision === undefined || rawPrecision === "" ? Number.NaN : Number(rawPrecision);
  const hasPrecision = Number.isInteger(precisionCandidate) && precisionCandidate >= 0 && precisionCandidate <= 8;
  const currencyLike = /^[A-Z]{3}$/.test(currencyCode) || /(CURRENCY|MONEY|MONETARY|MONETARY_AMOUNT)/.test(`${unitText} ${canonicalUnit} ${format}`.toUpperCase());
  let decimals = hasPrecision ? precisionCandidate : currencyLike ? 2 : (unitText === "%" || /PERCENT|RATE|PROPORTION/.test(`${unitText} ${canonicalUnit} ${format}`.toUpperCase()) ? 2 : 4);
  if (displayValue !== 0 && Math.abs(displayValue) < 1 && Number(displayValue.toFixed(decimals)) === 0) {
    decimals = Math.min(8, Math.max(decimals, Math.ceil(-Math.log10(Math.abs(displayValue))) + 1));
  }
  const tinyNonZero = displayValue !== 0 && Math.abs(displayValue) < 1e-8;
  const formatted = tinyNonZero
    ? displayValue.toExponential(4)
    : new Intl.NumberFormat(undefined, {
        minimumFractionDigits: hasPrecision && decimals === precisionCandidate ? precisionCandidate : currencyLike ? 2 : 0,
        maximumFractionDigits: decimals,
      }).format(displayValue);
  if (/^[A-Z]{3}$/.test(currencyCode)) return `${currencyCode} ${formatted}`;
  if (currencyLike) return `${formatted} currency · denomination not established`;
  if (unitText === "%/s" || canonicalUnit === "RATE_PER_SECOND" || /RATE_PER_TIME/.test(format)) return `${formatted} %/s`;
  if (unitText === "%" || canonicalUnit === "RATE" || /PERCENT|PROPORTION/.test(`${unitText} ${canonicalUnit} ${format}`.toUpperCase())) return `${formatted}%`;
  if (/BASIS[_ -]?POINT|\bBPS\b/i.test(`${unitText} ${canonicalUnit} ${format}`) || unitText.toUpperCase() === "BASIS_POINTS") return `${formatted} bps`;
  if (unitText.toUpperCase() === "PRICE_DELTA" || canonicalUnit === "PRICE_DELTA") return `${formatted} price delta`;
  if (/^(RATIO|X|×|TIMES|MULTIPLE|MULTIPLIER|LEVERAGE MULTIPLE)$/.test(`${unitText} ${canonicalUnit} ${format}`.trim().toUpperCase()) || /RATIO|MULTIPLE/.test(`${unitText} ${canonicalUnit} ${format}`.toUpperCase())) return `${formatted}×`;
  if (!unitText) return `${formatted} · Unit not established`;
  if (unitText.toUpperCase() === "COUNT") return `${formatted} count`;
  if (unitText.toUpperCase() === "SECONDS") return `${formatted} s`;
  if (unitText.toUpperCase() === "MILLISECONDS") return `${formatted} ms`;
  if (unitText.toUpperCase() === "COUNT_PER_DAY") return `${formatted} count/day`;
  return `${formatted} ${human(unitText)}`;
}
function inWindow(points: Point[], windowDays: string): Point[] {
  if (windowDays === "all") return points;
  const dates = points.map(timestamp).filter((date): date is number => date !== null);
  if (!dates.length) return points;
  const cutoff = Math.max(...dates) - Number(windowDays) * 86400000;
  return points.filter((point) => { const date = timestamp(point); return date !== null && date >= cutoff; });
}
function timestampedNumericPoints(value: unknown): Point[] {
  return array(value).filter((item): item is Point => {
    if (!item || typeof item !== "object" || Array.isArray(item)) return false;
    const point = item as Point;
    return timestamp(point) !== null && numberValue(point.value) !== null;
  });
}
function pointTimestampValue(point: Point): unknown {
  return point.timestamp ?? point.observed_at ?? point.effective_at ?? point.time ?? point.date ?? point.period_end ?? point.period_start ?? point.generated_at;
}
function formatTimestamp(value: unknown, presentation: ReturnType<typeof useTIWorkspacePresentation>): string {
  return presentation.formatTimestamp(value, "Timestamp not supplied");
}
function formatDateShort(value: number, presentation: ReturnType<typeof useTIWorkspacePresentation>): string {
  return presentation.formatDate(value, "Date unavailable");
}
function formatAxisTimestamp(value: number, spanMs: number, presentation: ReturnType<typeof useTIWorkspacePresentation>): string {
  const timeDetail = spanMs <= 10 * 86400000;
  return presentation.formatAxisDate(value, timeDetail
    ? { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }
    : { day: "2-digit", month: "short", year: "numeric" });
}
function percentile(sorted: number[], fraction: number): number {
  if (!sorted.length) return 0;
  const position = (sorted.length - 1) * fraction;
  const lower = Math.floor(position);
  const upper = Math.ceil(position);
  if (lower === upper) return sorted[lower];
  return sorted[lower] + (sorted[upper] - sorted[lower]) * (position - lower);
}

type ChartDatum = { xValue: number; time: number | null; value: number; point: Point; sequence: number; seriesKey: string };
type ChartMode = "time" | "sequence";
type TimestampAxisMode = "elapsed" | "observations";

function TimeSeriesChart({
  points,
  unit,
  mode = "time",
  partialTimestampCount = 0,
  metadata = {},
  connectPoints = true,
  connectSeriesIds,
  connectionReason,
}: {
  points: Point[];
  unit?: unknown;
  mode?: ChartMode;
  partialTimestampCount?: number;
  metadata?: Row;
  connectPoints?: boolean;
  connectSeriesIds?: string[];
  connectionReason?: string;
}) {
  const presentation = useTIWorkspacePresentation();
  const [pointSpacing, setPointSpacing] = useState(72);
  const [timestampAxisMode, setTimestampAxisMode] = useState<TimestampAxisMode>("observations");
  const [scaleMode, setScaleMode] = useState<"auto" | "full" | "focus">("auto");
  const [timeZoomLevel, setTimeZoomLevel] = useState(1);
  const [timeAnchor, setTimeAnchor] = useState<number | null>(null);
  const [hoveredIndex, setHoveredIndex] = useState<number | null>(null);
  const [pinnedIndex, setPinnedIndex] = useState<number | null>(null);
  const activeIndex = pinnedIndex ?? hoveredIndex;
  const clipId = useId().replace(/:/g, "");
  const selectionSignature = points.map((point) => [
    timestamp(point), String(point.value ?? ""), String(point.series_id ?? ""),
    String(point.claim_id ?? ""), String(point.version_number ?? ""),
  ].join("|")).join(";");
  useEffect(() => {
    // A new metric/window must not inherit another series' zoom or pinned tooltip.
    setPointSpacing(72);
    setTimestampAxisMode("observations");
    setScaleMode("auto");
    setTimeZoomLevel(1);
    setTimeAnchor(null);
    setHoveredIndex(null);
    setPinnedIndex(null);
  }, [mode, selectionSignature]);
  const chronologicallyOrdered = points.map((point, index) => {
    const time = timestamp(point);
    const sequence = numberValue(point.sequence_index) ?? index + 1;
    return { time, xValue: mode === "time" ? time : sequence, value: numberValue(point.value), point, sequence, seriesKey: text(point.series_id, "Selected metric") };
  }).filter((item): item is ChartDatum => item.xValue !== null && item.value !== null && (mode === "sequence" || item.time !== null))
    .sort((left, right) => (mode === "time" ? (left.time ?? 0) - (right.time ?? 0) : left.sequence - right.sequence) || left.sequence - right.sequence);
  // Observation spacing makes dense short-period patterns legible while retaining
  // exact source timestamps for every tooltip. Elapsed-time mode remains available
  // when proportional time intervals are analytically important.
  const data: ChartDatum[] = mode === "time" && timestampAxisMode === "observations"
    ? chronologicallyOrdered.map((item, index) => ({ ...item, xValue: index + 1, sequence: index + 1 }))
    : chronologicallyOrdered;

  if (data.length === 0) {
    return <div className="rounded-xl border border-dashed border-slate-700 bg-[#071225] p-5 text-sm leading-6 text-slate-300"><div className="font-semibold text-slate-100">No numeric observations available for this view</div><p className="mt-1">The source output remains available in the observation register; no value is substituted for missing data.</p></div>;
  }
  const distinctX = new Set(data.map((item) => item.xValue)).size;
  const singleObservation = data.length === 1;
  const distinctTimestampCount = mode === "time" ? new Set(data.map((item) => item.time).filter((value): value is number => value !== null)).size : distinctX;
  const noTimeSpan = mode === "time" && distinctTimestampCount < 2;
  const zoomable = data.length > 1 && (mode === "sequence" || (timestampAxisMode === "observations" ? distinctTimestampCount > 1 : distinctX > 1));

  const height = 330;
  const fullValues = data.map((item) => item.value);
  const sortedValues = [...fullValues].sort((left, right) => left - right);
  const fullMin = sortedValues[0];
  const fullMax = sortedValues[sortedValues.length - 1];
  const fullValueSpan = fullMax - fullMin;
  const centralMin = percentile(sortedValues, 0.05);
  const centralMax = percentile(sortedValues, 0.95);
  const centralValueSpan = centralMax - centralMin;
  // Auto view focuses the central distribution only when an extreme value would
  // otherwise flatten most observations. Outliers stay marked at the plot boundary
  // and remain available in the pinned/hovered observation details; source values
  // and timestamps are never changed.
  const autoFocusSuggested = data.length >= 8 && fullValueSpan > 0 && centralValueSpan / fullValueSpan < 0.18;
  const effectiveScaleMode = scaleMode === "auto" ? (autoFocusSuggested ? "focus" : "full") : scaleMode;
  const baseMin = effectiveScaleMode === "focus" ? centralMin : fullMin;
  const baseMax = effectiveScaleMode === "focus" ? centralMax : fullMax;
  const allObservedValuesZero = fullMin === 0 && fullMax === 0;
  const baseSpan = baseMax - baseMin || Math.max(Math.abs(baseMax) * 0.1, 1e-8);
  const displayScale = numberValue(metadata.display_scale) ?? 1;
  // Centre true all-zero values on a neutral symmetric display range. A 0..1 axis
  // pinned all zero observations to the lower plot edge, making markers look clipped.
  // The range is presentation-only; source values are never changed.
  const zeroDisplayHalfRange = 1 / (displayScale || 1);
  const axisMin = allObservedValuesZero ? -zeroDisplayHalfRange : baseMin - baseSpan * 0.06;
  const axisMax = allObservedValuesZero ? zeroDisplayHalfRange : baseMax + baseSpan * 0.06;
  const axisSpan = axisMax - axisMin || 1;
  const yTicks = [0, 1, 2, 3, 4].map((index) => axisMax - axisSpan * index / 4);
  // Currency-denominated outputs can have long labels. Size the left gutter from
  // actual formatted tick labels so units and leading digits stay inside the SVG.
  const maxYAxisLabelLength = Math.max(...yTicks.map((value) => numberLabel(value, unit, metadata).length), 1);
  const estimatedYAxisLabelWidth = Math.ceil(maxYAxisLabelLength * 6.4 + 30);
  const pad = { top: 28, right: 34, bottom: 44, left: Math.max(132, Math.min(260, estimatedYAxisLabelWidth)) };
  const maxAllowedSpacing = data.length <= 1 ? 72 : Math.max(12, Math.min(160, Math.floor((36000 - pad.left - pad.right) / (data.length - 1))));
  const minAllowedSpacing = Math.min(36, maxAllowedSpacing);
  const effectiveSpacing = Math.min(pointSpacing, maxAllowedSpacing);
  const resetSpacing = Math.min(72, maxAllowedSpacing);
  // The zoom control must visibly expand the viewport even for a sparse series.
  // For dense data, the observation-count bound caps the scrollable canvas at 36k px.
  const zoomRatio = effectiveSpacing / Math.max(1, resetSpacing);
  const width = Math.min(36000, Math.max(760 * zoomRatio, pad.left + pad.right + Math.max(1, data.length - 1) * effectiveSpacing));
  const minX = Math.min(...data.map((item) => item.xValue));
  const maxX = Math.max(...data.map((item) => item.xValue));
  const rawXSpan = maxX - minX;
  const xPadding = mode === "time" && timestampAxisMode === "elapsed" ? 12 * 60 * 60 * 1000 : 0.5;
  // Time zoom changes the visible temporal domain, not the observation timestamps.
  // Its maximum is bounded by distinct timestamps so we never imply temporal detail
  // that the source did not supply. The anchor follows the last inspected point.
  const maxTimeZoom = mode === "time" && timestampAxisMode === "elapsed" && distinctTimestampCount > 2 ? Math.min(24, Math.max(1, distinctTimestampCount / 2)) : 1;
  const effectiveTimeZoom = Math.min(timeZoomLevel, maxTimeZoom);
  const requestedTimeSpan = rawXSpan > 0 ? rawXSpan / effectiveTimeZoom : 0;
  const defaultCenter = (minX + maxX) / 2;
  const desiredCenter = timeAnchor ?? defaultCenter;
  const boundedCenter = requestedTimeSpan > 0
    ? Math.max(minX + requestedTimeSpan / 2, Math.min(maxX - requestedTimeSpan / 2, desiredCenter))
    : defaultCenter;
  const viewMinX = rawXSpan === 0
    ? minX - xPadding
    : effectiveTimeZoom === 1 ? minX : boundedCenter - requestedTimeSpan / 2;
  const viewMaxX = rawXSpan === 0
    ? maxX + xPadding
    : effectiveTimeZoom === 1 ? maxX : viewMinX + requestedTimeSpan;
  const xSpan = viewMaxX - viewMinX || 1;
  const x = (value: number) => pad.left + ((value - viewMinX) / xSpan) * (width - pad.left - pad.right);
  const clampYValue = (value: number) => Math.max(axisMin, Math.min(axisMax, value));
  const y = (value: number) => pad.top + (1 - (clampYValue(value) - axisMin) / axisSpan) * (height - pad.top - pad.bottom);
  const formatX = (value: number) => {
    if (mode !== "time") return `Obs. ${Math.round(value)}`;
    if (timestampAxisMode === "elapsed") return formatAxisTimestamp(value, xSpan, presentation);
    const closest = data.reduce((best, item) => Math.abs(item.xValue - value) < Math.abs(best.xValue - value) ? item : best, data[0]);
    return closest.time === null ? `Obs. ${Math.round(value)}` : formatAxisTimestamp(closest.time, (data[data.length - 1]?.time ?? closest.time) - (data[0]?.time ?? closest.time), presentation);
  };
  const rawXTicks = [0, 1, 2, 3, 4].map((index) => viewMinX + xSpan * index / 4);
  const xTicks = rawXTicks.filter((value, index) => rawXTicks.findIndex((candidate) => formatX(candidate) === formatX(value)) === index);
  const outsideCount = data.filter((item) => item.value < axisMin || item.value > axisMax).length;

  // Do not connect observations that share a timestamp. Their order within the same
  // timestamp is not enough evidence to infer a transition between their values.
  const groups: Array<{ xValue: number; items: ChartDatum[] }> = [];
  for (const item of data) {
    const last = groups[groups.length - 1];
    if (last && last.xValue === item.xValue) last.items.push(item);
    else groups.push({ xValue: item.xValue, items: [item] });
  }
  const chartSeriesKeys = Array.from(new Set(data.map((item) => item.seriesKey)));
  const seriesPalette = ["#35c6f4", "#2dd4bf", "#a78bfa", "#60a5fa", "#f59e0b", "#f472b6", "#a3e635"];
  const colorForSeries = (key: string) => seriesPalette[Math.max(0, chartSeriesKeys.indexOf(key)) % seriesPalette.length];
  const shouldConnectSeries = (key: string) => connectSeriesIds !== undefined ? connectSeriesIds.includes(key) : connectPoints;
  const pathSegments: Array<{ path: string; color: string; key: string }> = [];
  for (const seriesKey of chartSeriesKeys) {
    if (!shouldConnectSeries(seriesKey)) continue;
    const seriesData = data.filter((item) => item.seriesKey === seriesKey);
    const seriesGroups: Array<{ xValue: number; items: ChartDatum[] }> = [];
    for (const item of seriesData) {
      const last = seriesGroups[seriesGroups.length - 1];
      if (last && last.xValue === item.xValue) last.items.push(item);
      else seriesGroups.push({ xValue: item.xValue, items: [item] });
    }
    let segment: ChartDatum[] = [];
    const flushSegment = () => {
      if (segment.length >= 2) pathSegments.push({ key: seriesKey, color: colorForSeries(seriesKey), path: segment.map((item, index) => `${index === 0 ? "M" : "L"}${x(item.xValue).toFixed(2)},${y(item.value).toFixed(2)}`).join(" ") });
      segment = [];
    };
    for (const group of seriesGroups) {
      if (group.items.length !== 1) { flushSegment(); continue; }
      segment.push(group.items[0]);
    }
    flushSegment();
  }

  const active = activeIndex === null ? null : data[Math.min(activeIndex, data.length - 1)];
  const activeGroup = active ? data.filter((item) => mode === "time" ? item.time === active.time : item.xValue === active.xValue) : [];
  const latest = data[data.length - 1];
  const first = data[0];
  const valueY = (value: number) => y(value);

  function nearestPointIndex(clientX: number, clientY: number, element: SVGSVGElement): number | null {
    const rect = element.getBoundingClientRect();
    const localX = ((clientX - rect.left) / Math.max(1, rect.width)) * width;
    const localY = ((clientY - rect.top) / Math.max(1, rect.height)) * height;
    let nearestIndex: number | null = null;
    let nearestDistance = Number.POSITIVE_INFINITY;
    data.forEach((item, index) => {
      if (mode === "time" && (item.xValue < viewMinX || item.xValue > viewMaxX)) return;
      const dx = (x(item.xValue) - localX) / 1.25;
      const dy = valueY(item.value) - localY;
      const distance = dx * dx + dy * dy;
      if (distance < nearestDistance) { nearestDistance = distance; nearestIndex = index; }
    });
    return nearestIndex;
  }

  function inspectNearest(clientX: number, clientY: number, element: SVGSVGElement) {
    const nearestIndex = nearestPointIndex(clientX, clientY, element);
    if (nearestIndex === null) return;
    setHoveredIndex(nearestIndex);
    if (mode === "time" && data[nearestIndex]?.time !== null) setTimeAnchor(data[nearestIndex].time);
  }

  function pinObservation(index: number) {
    setPinnedIndex(index);
    setHoveredIndex(index);
    if (mode === "time" && data[index]?.time !== null) setTimeAnchor(data[index].time);
  }

  return (
    <div className="overflow-hidden rounded-2xl border border-slate-800 bg-[#030817] p-3 shadow-xl sm:p-4" data-chart-mode={mode}>
      {chartSeriesKeys.length > 1 ? <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-slate-800 bg-[#071225] px-3 py-2 text-xs text-slate-300" aria-label="Source series legend">{chartSeriesKeys.map((key) => <span key={key} className="inline-flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: colorForSeries(key) }} />{human(key)}</span>)}</div> : null}
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3 text-xs text-slate-300">
          <span className="inline-flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-full bg-cyan-400" />{data.length} {mode === "time" ? "timestamped observations" : "ordered observations"}</span>
          {singleObservation ? <span className="rounded-full border border-amber-500/40 bg-amber-400/10 px-2.5 py-1 text-amber-200">One point · trend not established</span> : null}
          {noTimeSpan && !singleObservation ? <span className="rounded-full border border-amber-500/40 bg-amber-400/10 px-2.5 py-1 text-amber-200">One distinct timestamp · no time trend</span> : null}
          {(mode === "time" ? new Set(data.map((item) => item.time)).size < data.length : groups.some((group) => group.items.length > 1)) ? <span className="rounded-full border border-amber-500/40 bg-amber-400/10 px-2.5 py-1 text-amber-200">Repeated timestamps: {data.length - new Set(data.map((item) => item.time)).size}</span> : null}
          {partialTimestampCount > 0 ? <span className="rounded-full border border-amber-500/40 bg-amber-400/10 px-2.5 py-1 text-amber-200">{partialTimestampCount} entries without timestamps excluded</span> : null}
        </div>
        <span className="flex flex-wrap items-center gap-2 text-xs text-slate-400"><span className="rounded-full border border-slate-700 px-2 py-1">Unit: {metricUnitLabel(metadata, unit)}</span><span>Native values · no smoothing or interpolation</span></span>
      </div>

      {mode === "time" && data.length >= 2 ? <div className="mb-3 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-800 bg-[#071225] px-3 py-2">
        <div className="text-xs text-slate-300">Horizontal axis</div>
        <div className="flex flex-wrap items-center gap-1 rounded-lg border border-slate-700 bg-[#091327] p-1" role="group" aria-label="Horizontal axis spacing">
          <button type="button" onClick={() => { setTimestampAxisMode("observations"); setTimeZoomLevel(1); setTimeAnchor(null); setHoveredIndex(null); }} aria-pressed={timestampAxisMode === "observations"} className={`rounded-md px-3 py-1.5 text-xs font-medium ${timestampAxisMode === "observations" ? "bg-cyan-500/20 text-cyan-100 ring-1 ring-cyan-400/40" : "text-slate-300 hover:bg-slate-800"}`}>Observation spacing</button>
          <button type="button" onClick={() => { setTimestampAxisMode("elapsed"); setTimeZoomLevel(1); setTimeAnchor(null); setHoveredIndex(null); }} aria-pressed={timestampAxisMode === "elapsed"} className={`rounded-md px-3 py-1.5 text-xs font-medium ${timestampAxisMode === "elapsed" ? "bg-cyan-500/20 text-cyan-100 ring-1 ring-cyan-400/40" : "text-slate-300 hover:bg-slate-800"}`}>Elapsed time</button>
        </div>
        <span className="text-[11px] text-slate-400">{timestampAxisMode === "observations" ? "Chronological order; equal spacing does not represent elapsed-time intervals." : "Proportional to actual timestamp intervals."}</span>
      </div> : null}
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1 rounded-xl border border-slate-700 bg-[#091327] p-1" role="group" aria-label="Vertical scale mode">
          <button type="button" onClick={() => setScaleMode("auto")} aria-pressed={scaleMode === "auto"} className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${scaleMode === "auto" ? "bg-cyan-500/20 text-cyan-100 ring-1 ring-cyan-400/40" : "text-slate-300 hover:bg-slate-800"}`}>Auto view</button>
          <button type="button" onClick={() => setScaleMode("full")} aria-pressed={scaleMode === "full"} className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${scaleMode === "full" ? "bg-cyan-500/20 text-cyan-100 ring-1 ring-cyan-400/40" : "text-slate-300 hover:bg-slate-800"}`}>Full range</button>
          <button type="button" onClick={() => setScaleMode("focus")} aria-pressed={scaleMode === "focus"} className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${scaleMode === "focus" ? "bg-cyan-500/20 text-cyan-100 ring-1 ring-cyan-400/40" : "text-slate-300 hover:bg-slate-800"}`}>Focus variation</button>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1 rounded-xl border border-slate-700 bg-[#091327] p-1" aria-label={mode === "time" ? "Temporal zoom controls" : "Observation spacing controls"}>
            <button type="button" title={mode === "time" && timestampAxisMode === "elapsed" ? (effectiveTimeZoom <= 1 ? "Full retained time range is already visible" : "Zoom out in elapsed time") : `Reduce point spacing; minimum ${minAllowedSpacing}px`} onClick={() => { if (mode === "time" && timestampAxisMode === "elapsed") { setTimeZoomLevel((value) => Math.max(1, value / 1.6)); setHoveredIndex(null); } else { setPointSpacing((value) => Math.max(minAllowedSpacing, Math.min(maxAllowedSpacing, value) - 16)); } }} disabled={mode === "time" && timestampAxisMode === "elapsed" ? effectiveTimeZoom <= 1 : !zoomable || effectiveSpacing <= minAllowedSpacing} className="rounded-lg px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-35" aria-label={mode === "time" && timestampAxisMode === "elapsed" ? "Zoom out in elapsed time" : "Decrease point spacing"}>−</button>
            <button type="button" title="Restore full range, default axis spacing and default point spacing" onClick={() => { setPointSpacing(resetSpacing); setTimestampAxisMode("observations"); setScaleMode("auto"); setTimeZoomLevel(1); setTimeAnchor(null); setHoveredIndex(null); }} disabled={effectiveTimeZoom === 1 && effectiveSpacing === resetSpacing && scaleMode === "auto" && timestampAxisMode === "observations"} className="rounded-lg px-2 py-1.5 text-xs text-slate-300 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-35">Reset</button>
            <button type="button" title={mode === "time" && timestampAxisMode === "elapsed" ? (effectiveTimeZoom >= maxTimeZoom ? `Maximum time zoom reached for ${distinctTimestampCount} distinct timestamps` : "Zoom into elapsed time; hover a point first to focus its neighborhood") : `Increase observation spacing, bounded for ${data.length} observations`} onClick={() => { if (mode === "time" && timestampAxisMode === "elapsed") { setTimeZoomLevel((value) => Math.min(maxTimeZoom, Math.max(1, value * 1.6))); setHoveredIndex(null); } else { setPointSpacing((value) => Math.min(maxAllowedSpacing, Math.min(maxAllowedSpacing, value) + 16)); } }} disabled={mode === "time" && timestampAxisMode === "elapsed" ? effectiveTimeZoom >= maxTimeZoom : !zoomable || effectiveSpacing >= maxAllowedSpacing || width >= 36000} className="rounded-lg px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-35" aria-label={mode === "time" && timestampAxisMode === "elapsed" ? `Zoom into elapsed time, maximum ${maxTimeZoom.toFixed(1)}x` : `Increase spacing, up to ${maxAllowedSpacing}px`}>+</button>
          </div>
          <span className="text-[11px] text-slate-400">{mode === "time" && timestampAxisMode === "elapsed" ? (distinctX < 3 ? "Time zoom requires 3+ distinct timestamps" : `${data.length} observations · elapsed-time zoom ${effectiveTimeZoom.toFixed(1)}× · ${formatAxisTimestamp(viewMinX, xSpan, presentation)}–${formatAxisTimestamp(viewMaxX, xSpan, presentation)}`) : `${data.length} observations · ${effectiveSpacing}px spacing · ${minAllowedSpacing}–${maxAllowedSpacing}px range`}</span>
        </div>
      </div>

      {singleObservation ? <div className="mb-3 rounded-lg border border-amber-500/30 bg-amber-400/10 px-3 py-2 text-xs leading-5 text-amber-100">One source timestamp and value are plotted for inspection. No connecting line, direction or historical movement is inferred.</div> : null}
      {allObservedValuesZero ? <div className="mb-3 rounded-lg border border-slate-700 bg-[#0a162a] px-3 py-2 text-xs leading-5 text-slate-300">All observations in this view are reported as zero. A neutral symmetric vertical axis centres the actual zero markers so they remain visible; the axis range is display-only and no value or trend is inferred. Verify the source inputs if zero is unexpected.</div> : null}
      {noTimeSpan && !singleObservation ? <div className="mb-3 rounded-lg border border-amber-500/30 bg-amber-400/10 px-3 py-2 text-xs leading-5 text-amber-100">Multiple values share a single distinct timestamp. Points are shown without a connecting line; a time trend is not established.</div> : null}
      {mode === "time" && data.length > 1 && !connectPoints && !noTimeSpan ? <div className="mb-3 rounded-lg border border-amber-500/30 bg-amber-400/10 px-3 py-2 text-xs leading-5 text-amber-100">Points are shown individually because this output does not establish comparable continuity{connectionReason ? `: ${connectionReason}` : "."}</div> : null}
      {effectiveScaleMode === "focus" ? <div className="mb-3 rounded-lg border border-amber-500/30 bg-amber-400/10 px-3 py-2 text-xs leading-5 text-amber-100">{scaleMode === "auto" ? "Auto view selected a focused vertical range because extreme values would compress the central movement." : "Focus variation uses the central 5th–95th percentile range."} Values beyond the visible range are flagged at the plot boundary and remain available with their actual values in the observation details. Choose Full range to inspect the entire vertical range.</div> : null}
      {outsideCount > 0 ? <div className="mb-3 text-xs text-amber-200">{outsideCount} observation{outsideCount === 1 ? " is" : "s are"} beyond the visible vertical range; hover the boundary marker for the actual value.</div> : null}

      <div className="overflow-x-auto rounded-xl border border-slate-800 bg-[#071225]" style={{ touchAction: "pan-x" }}>
        <svg
          viewBox={`0 0 ${width} ${height}`}
          role="group"
          aria-label={mode === "time" ? "Interactive metric trend chart. Hover to preview; click a point to pin its observation details. Click the plot background to clear the pin." : "Interactive numeric observation sequence. Hover to preview; click a point to pin details. Positions are sequence order, not time."}
          className="block max-w-none select-none"
          style={{ width: `${width}px`, height: `${height}px`, cursor: "crosshair" }}
          onPointerMove={(event) => inspectNearest(event.clientX, event.clientY, event.currentTarget)}
          onPointerLeave={() => setHoveredIndex(null)}
          onPointerDown={(event) => { if (event.pointerType === "touch") inspectNearest(event.clientX, event.clientY, event.currentTarget); }}
          onClick={(event) => {
            const target = event.target as Element;
            if (target.closest("[data-point-index]")) return;
            setPinnedIndex(null);
            setHoveredIndex(null);
          }}
        >
          <defs>
            {/* Leave enough clip-path clearance for point rings and boundary markers.
                The previous exact plot rectangle cut half of first/last points and
                clipped outlier triangles at the upper/lower plot edges. */}
            <clipPath id={`plot-clip-${clipId}`}>
              <rect
                x={pad.left - 12}
                y={pad.top - 12}
                width={width - pad.left - pad.right + 24}
                height={height - pad.top - pad.bottom + 24}
              />
            </clipPath>
          </defs>
          {yTicks.map((value, index) => <g key={`ytick-${index}`}>
            <line x1={pad.left} x2={width - pad.right} y1={y(value)} y2={y(value)} stroke="#26374d" strokeDasharray="3 5" strokeWidth="1" />
            <text x={pad.left - 12} y={y(value) + 4} textAnchor="end" fontSize="11" fill="#a8bad0">{numberLabel(value, unit, metadata)}</text>
          </g>)}
          {xTicks.map((value, index) => <g key={`xtick-${index}`}>
            <line x1={x(value)} x2={x(value)} y1={pad.top} y2={height - pad.bottom} stroke="#17263b" strokeWidth="0.7" />
            <text x={x(value)} y={height - 15} textAnchor={index === 0 ? "start" : index === xTicks.length - 1 ? "end" : "middle"} fontSize="11" fill="#a8bad0">{formatX(value)}</text>
          </g>)}
          <g clipPath={`url(#plot-clip-${clipId})`}>
            {pathSegments.map((segment) => <path key={`segment-${segment.key}`} d={segment.path} fill="none" stroke={segment.color} strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" opacity="0.95" />)}
            {active ? <line x1={x(active.xValue)} x2={x(active.xValue)} y1={pad.top} y2={height - pad.bottom} stroke="#7dd3fc" strokeDasharray="4 4" strokeWidth="1.2" opacity="0.9" /> : null}
            {data.map((item, index) => {
              const clipped = item.value < axisMin || item.value > axisMax;
              const activePoint = index === activeIndex;
              const cx = x(item.xValue), cy = y(item.value);
              return <g key={`point-${item.time ?? "sequence"}-${item.sequence}-${index}`} data-point-index={index} tabIndex={0} role="button" aria-pressed={pinnedIndex === index} aria-label={`${mode === "time" ? formatTimestamp(pointTimestampValue(item.point), presentation) : `Observation ${item.sequence}`} · ${numberLabel(item.value, item.point.display_unit ?? item.point.unit ?? unit, { ...metadata, ...item.point })}${pinnedIndex === index ? " · pinned" : ""}`} onFocus={() => setHoveredIndex(index)} onClick={(event) => { event.stopPropagation(); pinObservation(index); }} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); event.stopPropagation(); pinObservation(index); } }}>
                {activePoint ? <circle cx={cx} cy={cy} r="9" fill={colorForSeries(item.seriesKey)} fillOpacity="0.14" stroke="#7dd3fc" strokeWidth="1.5" /> : null}
                {clipped ? <path d={`M ${cx} ${cy - 7} L ${cx + 6} ${cy + 5} L ${cx - 6} ${cy + 5} Z`} fill="#fbbf24" stroke="#030817" strokeWidth="1.2" /> : <circle cx={cx} cy={cy} r={activePoint ? 4.8 : 3.7} fill={colorForSeries(item.seriesKey)} stroke="#030817" strokeWidth="1.6" />}
                <title>{`${mode === "time" ? formatTimestamp(pointTimestampValue(item.point), presentation) : `Observation ${item.sequence}`} · ${numberLabel(item.value, item.point.display_unit ?? item.point.unit ?? unit, { ...metadata, ...item.point })}`}</title>
              </g>;
            })}
          </g>
          <text x={pad.left} y="14" fontSize="10" fill="#7187a3">{metricUnitLabel(metadata, unit)}</text>
        </svg>
      </div>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
        <span>{mode === "time" ? `${formatTimestamp(pointTimestampValue(data[0].point), presentation)} — ${formatTimestamp(pointTimestampValue(data[data.length - 1].point), presentation)}` : `Observation 1 — Observation ${data.length}; no timestamps supplied`}</span>
        <span>Hover to preview. Click a point to pin its details; click an empty plot area to clear the pin. Zoom changes the view, never the source observations.</span>
      </div>

      <div className={`mt-3 rounded-xl border p-3 sm:p-4 ${pinnedIndex !== null ? "border-cyan-500/50 bg-[#0a162a] shadow-[inset_3px_0_0_0_rgba(34,211,238,0.8)]" : "border-slate-700 bg-[#0a162a]"}`} aria-live="polite">
        {active ? <>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-cyan-300">{pinnedIndex !== null ? "Pinned observation" : "Hover inspection"}</div>
                {activeGroup.length > 1 ? <span className="rounded-full border border-amber-500/40 px-2 py-0.5 text-[10px] text-amber-200">{activeGroup.length} observations at this {mode === "time" ? "timestamp" : "sequence position"}</span> : null}
              </div>
              <div className="mt-1 text-sm font-semibold text-slate-100">{mode === "time" ? formatTimestamp(pointTimestampValue(active.point), presentation) : `Observation ${active.sequence}`}</div>
            </div>
            <div className="flex items-start gap-3">
              <div className="text-right">
                <div className="text-[10px] uppercase tracking-wide text-slate-400">Metric value</div>
                <div className="mt-1 text-lg font-semibold text-white">{numberLabel(active.value, active.point.display_unit ?? active.point.unit ?? unit, { ...metadata, ...active.point })}</div>
              </div>
              {pinnedIndex !== null ? <button type="button" onClick={() => { setPinnedIndex(null); setHoveredIndex(null); }} className="rounded-lg border border-slate-600 px-2.5 py-1.5 text-xs text-slate-200 transition hover:border-cyan-400 hover:bg-slate-800" aria-label="Unpin observation details">Unpin</button> : null}
            </div>
          </div>
          {activeGroup.length > 1 ? <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">{activeGroup.map((item, index) => <div key={`duplicate-${index}-${text(item.point.claim_id, "claim")}-${text(item.point.version_number, "version")}`} className="rounded-lg border border-slate-700 bg-[#071225] p-3 text-xs text-slate-300"><div className="font-semibold text-slate-100">Value {index + 1}: {numberLabel(item.value, item.point.display_unit ?? item.point.unit ?? unit, { ...metadata, ...item.point })}</div><div className="mt-1">Claim: {text(item.point.claim_id)}</div><div>Version: {text(item.point.version_number)}</div><div>State: {human(item.point.state ?? "COMPUTED")}</div></div>)}</div> : <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-4"> <div><div className="text-[10px] uppercase tracking-wide text-slate-500">Source state</div><div className="mt-1 text-xs text-slate-200">{human(active.point.state ?? "COMPUTED")}</div></div><div><div className="text-[10px] uppercase tracking-wide text-slate-500">Claim</div><div className="mt-1 text-xs text-slate-200">{text(active.point.claim_id)}</div></div><div><div className="text-[10px] uppercase tracking-wide text-slate-500">Claim version</div><div className="mt-1 text-xs text-slate-200">{text(active.point.version_number)}</div></div><div><div className="text-[10px] uppercase tracking-wide text-slate-500">Series reference</div><div className="mt-1 break-all text-xs text-slate-200">{text(active.point.series_id, "Not supplied")}</div></div></div>}
          {activeGroup.some((item) => item.value < axisMin || item.value > axisMax) ? <div className="mt-3 text-xs text-amber-200">At least one observation at this position lies outside the selected axis range. The actual value above is not clipped in the details.</div> : null}
        </> : <div className="text-sm text-slate-300">Hover over a point to preview it, or click a point to pin its exact observation, source state and claim lineage. Click an empty plot area to clear the pin.</div>}
      </div>

      <div className="mt-3 grid gap-2 sm:grid-cols-3">
        <div className="rounded-xl border border-slate-800 bg-[#0a162a] p-3"><div className="text-[10px] uppercase tracking-[0.16em] text-slate-400">First observed</div><div className="mt-1 font-semibold text-slate-100">{numberLabel(first.value, first.point.display_unit ?? first.point.unit ?? unit, { ...metadata, ...first.point })}</div><div className="mt-1 text-xs text-slate-400">{mode === "time" ? formatTimestamp(pointTimestampValue(first.point), presentation) : `Observation ${first.sequence}`}</div></div>
        <div className="rounded-xl border border-slate-800 bg-[#0a162a] p-3"><div className="text-[10px] uppercase tracking-[0.16em] text-slate-400">Latest observed</div><div className="mt-1 font-semibold text-slate-100">{numberLabel(latest.value, latest.point.display_unit ?? latest.point.unit ?? unit, { ...metadata, ...latest.point })}</div><div className="mt-1 text-xs text-slate-400">{mode === "time" ? formatTimestamp(pointTimestampValue(latest.point), presentation) : `Observation ${latest.sequence}`}</div></div>
        <div className="rounded-xl border border-slate-800 bg-[#0a162a] p-3"><div className="text-[10px] uppercase tracking-[0.16em] text-slate-400">Full observed range</div><div className="mt-1 font-semibold text-slate-100">{numberLabel(fullMin, unit, metadata)} – {numberLabel(fullMax, unit, metadata)}</div><div className="mt-1 text-xs text-slate-400">Range is descriptive, not a quality classification.</div></div>
      </div>
    </div>
  );
}

function StateTimelineChart({ points }: { points: Point[] }) {
  const presentation = useTIWorkspacePresentation();
  const data = points.map((point) => ({ time: timestamp(point), state: human(point.value), point }))
    .filter((item): item is { time: number; state: string; point: Point } => item.time !== null && Boolean(item.state))
    .sort((left, right) => left.time - right.time);
  const [activeIndex, setActiveIndex] = useState<number | null>(null);
  const [pointSpacing, setPointSpacing] = useState(64);
  if (data.length === 0) {
    return <div className="rounded-xl border border-dashed border-slate-700 bg-[#071225] p-5 text-sm text-slate-300">No timestamped categorical state observations are available for this view.</div>;
  }
  const oneTimestamp = new Set(data.map((item) => item.time)).size < 2;
  const states = Array.from(new Set(data.map((item) => item.state)));
  const maxAllowedSpacing = data.length <= 1 ? 64 : Math.max(12, Math.min(144, Math.floor((36000 - 170) / (data.length - 1))));
  const minAllowedSpacing = Math.min(36, maxAllowedSpacing);
  const effectiveSpacing = Math.min(pointSpacing, maxAllowedSpacing);
  const width = Math.min(36000, Math.max(760, 170 + Math.max(1, data.length - 1) * effectiveSpacing));
  const height = Math.max(180, 65 + states.length * 38);
  const pad = { left: 158, right: 30, top: 26, bottom: 36 };
  const minT = data[0].time, maxT = data[data.length - 1].time;
  const rawRange = maxT - minT;
  const viewMinT = rawRange === 0 ? minT - 12 * 60 * 60 * 1000 : minT;
  const viewMaxT = rawRange === 0 ? maxT + 12 * 60 * 60 * 1000 : maxT;
  const range = viewMaxT - viewMinT || 1;
  const x = (time: number) => pad.left + ((time - viewMinT) / range) * (width - pad.left - pad.right);
  const y = (state: string) => pad.top + states.indexOf(state) * 38 + 10;
  const active = activeIndex === null ? null : data[Math.min(activeIndex, data.length - 1)];
  const formatDate = (value: number) => formatDateShort(value, presentation);
  return <div className="overflow-hidden rounded-2xl border border-slate-800 bg-[#030817] p-3 sm:p-4">
    <div className="mb-3 flex flex-wrap items-center justify-between gap-3"><div className="text-xs text-slate-300">{data.length} retained state observations · state lanes are categorical, not a score{data.length === 1 ? " · one observation, no transition established" : oneTimestamp ? " · one timestamp, transition not established" : ""}</div><div className="flex gap-1 rounded-lg border border-slate-700 bg-[#091327] p-1"><button type="button" onClick={() => setPointSpacing((value) => Math.max(minAllowedSpacing, Math.min(maxAllowedSpacing, value) - 16))} disabled={data.length <= 1 || effectiveSpacing <= minAllowedSpacing} className="rounded px-3 py-1 text-xs text-slate-200 disabled:opacity-40" aria-label="Zoom out timeline">−</button><button type="button" onClick={() => setPointSpacing(Math.min(64, maxAllowedSpacing))} disabled={data.length <= 1 || effectiveSpacing === Math.min(64, maxAllowedSpacing)} className="rounded px-2 py-1 text-xs text-slate-300 disabled:opacity-40">Reset</button><button type="button" onClick={() => setPointSpacing((value) => Math.min(maxAllowedSpacing, Math.min(maxAllowedSpacing, value) + 16))} disabled={data.length <= 1 || effectiveSpacing >= maxAllowedSpacing} className="rounded px-3 py-1 text-xs text-slate-200 disabled:opacity-40" aria-label="Zoom in timeline">+</button></div></div>
    <div className="overflow-x-auto rounded-xl border border-slate-800 bg-[#071225]" style={{ touchAction: "pan-x" }}><svg viewBox={`0 0 ${width} ${height}`} role="group" aria-label="Categorical state history timeline" className="block max-w-none" style={{ width: `${width}px`, height: `${height}px` }} onPointerMove={(event) => { const rect = event.currentTarget.getBoundingClientRect(); const localX = ((event.clientX - rect.left) / Math.max(rect.width, 1)) * width; let best = 0, distance = Number.POSITIVE_INFINITY; data.forEach((item, index) => { const next = Math.abs(x(item.time) - localX); if (next < distance) { distance = next; best = index; } }); setActiveIndex(best); }} onPointerLeave={() => setActiveIndex(null)}>
      {states.map((state) => <g key={state}><line x1={pad.left} x2={width - pad.right} y1={y(state)} y2={y(state)} stroke="#26374d" strokeDasharray="3 5"/><text x={pad.left - 12} y={y(state) + 4} textAnchor="end" fontSize="11" fill="#b3c4d9">{state}</text></g>)}
      {(() => {
        const groups: Array<{ time: number; items: typeof data }> = [];
        for (const item of data) {
          const last = groups[groups.length - 1];
          if (last && last.time === item.time) last.items.push(item);
          else groups.push({ time: item.time, items: [item] });
        }
        return groups.slice(1).map((group, index) => {
          const previous = groups[index];
          if (previous.items.length !== 1 || group.items.length !== 1) return null;
          const from = previous.items[0], to = group.items[0];
          return <line key={`transition-${index}`} x1={x(from.time)} y1={y(from.state)} x2={x(to.time)} y2={y(to.state)} stroke="#35c6f4" strokeWidth="2" opacity="0.75"/>;
        });
      })()}
      {data.map((item, index) => <g key={`state-${item.time}-${index}`} tabIndex={0} role="button" aria-label={`${formatTimestamp(pointTimestampValue(item.point), presentation)} · ${item.state}`} onFocus={() => setActiveIndex(index)}><circle cx={x(item.time)} cy={y(item.state)} r={index === activeIndex ? 6 : 4} fill={item.state.toUpperCase().includes("LIMITED") || item.state.toUpperCase().includes("BLOCKED") ? "#fbbf24" : "#35c6f4"} stroke="#030817" strokeWidth="1.5"><title>{`${formatTimestamp(pointTimestampValue(item.point), presentation)} · ${item.state}`}</title></circle></g>)}
      {[0, 1, 2, 3, 4].map((index) => { const tick = minT + range * index / 4; return <text key={`time-${index}`} x={x(tick)} y={height - 12} textAnchor={index === 0 ? "start" : index === 4 ? "end" : "middle"} fontSize="10" fill="#8fa4bf">{formatDate(tick)}</text>; })}
    </svg></div>
    <div className="mt-3 rounded-xl border border-slate-700 bg-[#0a162a] p-3 text-sm text-slate-200" aria-live="polite">{active ? <><div className="text-[10px] uppercase tracking-wide text-cyan-300">Selected state observation</div><div className="mt-1 font-semibold">{active.state}</div><div className="mt-1 text-xs text-slate-400">{formatTimestamp(pointTimestampValue(active.point), presentation)} · Claim {text(active.point.claim_id)} · Version {text(active.point.version_number)}</div></> : "Hover over the timeline to inspect the exact state observation and its retained lineage."}</div>
  </div>;
}

function StructuredOutputInspector({ value }: { value: unknown }) {
  const serialized = useMemo(() => {
    try { return JSON.stringify(value, null, 2) ?? "No structured value supplied."; }
    catch { return "Structured value could not be rendered."; }
  }, [value]);
  const truncated = serialized.length > 16000;
  return <details open className="rounded-xl border border-slate-700 bg-[#071225] p-4 text-slate-200">
    <summary className="cursor-pointer font-semibold text-slate-100">Inspect structured native output</summary>
    <p className="mt-2 text-xs leading-5 text-slate-400">Native structure is shown for inspection. No numeric trend is inferred from nested fields.</p>
    <pre className="mt-3 max-h-[420px] overflow-auto rounded-lg bg-[#030817] p-3 text-xs leading-5 text-cyan-100">{truncated ? `${serialized.slice(0, 16000)}\n… output truncated for display` : serialized}</pre>
  </details>;
}

function MetricHistoryLoading({ metricLabel }: { metricLabel: string }) {
  return (
    <section
      role="status"
      aria-live="polite"
      aria-busy="true"
      aria-label={`Loading ${metricLabel} analytical history`}
      className="rounded-2xl border border-cyan-200 bg-gradient-to-br from-white via-slate-50 to-cyan-50/60 p-5 shadow-sm"
    >
      <div className="flex flex-wrap items-center gap-3">
        <span className="h-5 w-5 animate-spin rounded-full border-2 border-cyan-700/25 border-t-cyan-700" aria-hidden="true" />
        <div className="min-w-0 flex-1">
          <div className="font-semibold text-slate-950">Loading selected metric</div>
          <div className="mt-1 text-sm text-slate-700">Retrieving canonical observations, measurement metadata and lineage for <span className="font-semibold">{metricLabel}</span>.</div>
          <div className="mt-1 text-xs text-slate-500">The previous metric snapshot has been cleared. No prior values are being reused for this selection.</div>
        </div>
      </div>
      <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4" aria-hidden="true">
        {["Owner", "Latest observation", "Claim versions", "Retained observations"].map((label) => (
          <div key={label} className="rounded-xl border border-slate-200 bg-white/90 p-4">
            <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">{label}</div>
            <div className="mt-3 h-5 w-2/3 animate-pulse rounded bg-slate-200" />
            <div className="mt-2 h-3 w-full animate-pulse rounded bg-slate-100" />
          </div>
        ))}
      </div>
      <div className="mt-4 rounded-xl border border-slate-200 bg-[#030817] p-4" aria-hidden="true">
        <div className="flex items-center justify-between gap-3">
          <div className="h-3 w-40 animate-pulse rounded bg-slate-700" />
          <div className="h-6 w-20 animate-pulse rounded-full bg-slate-800" />
        </div>
        <div className="mt-4 h-56 animate-pulse rounded-lg border border-slate-800 bg-gradient-to-b from-[#091327] to-[#071225]" />
      </div>
    </section>
  );
}

export default function TrustIntelligenceTI05PillarAnalyticsTrendExplorer({ workspaceId }: { workspaceId: number }) {
  const presentation = useTIWorkspacePresentation();
  const [pillar, setPillar] = useState("RISK");
  const [catalog, setCatalog] = useState<Metric[]>([]);
  const [catalogResponse, setCatalogResponse] = useState<TrustIntelligenceAnalyticalHistoryResponse | null>(null);
  const [metricId, setMetricId] = useState("");
  const [response, setResponse] = useState<TrustIntelligenceAnalyticalHistoryResponse | null>(null);
  const [responseMetricId, setResponseMetricId] = useState("");
  const [historyRequestKey, setHistoryRequestKey] = useState(0);
  const [windowDays, setWindowDays] = useState("90");
  const [catalogLoading, setCatalogLoading] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setCatalogLoading(true);
    setHistoryLoading(false);
    setError(null);
    setCatalogResponse(null);
    setResponse(null);
    setResponseMetricId("");
    setCatalog([]);
    setMetricId("");
    api.getTrustIntelligenceAnalyticalHistory(workspaceId, "stability-trend", pillar)
      .then((result) => {
        if (!active) return;
        const items = array(result.metric_catalog).filter((item): item is Metric => {
          const candidate = object(item);
          return typeof candidate.key === "string" && typeof candidate.owner === "string";
        }).sort((left, right) => left.owner.localeCompare(right.owner) || String(left.label ?? left.key).localeCompare(String(right.label ?? right.key)));
        const preferred = [...items].sort((left, right) => metricPriority(left) - metricPriority(right)
          || left.owner.localeCompare(right.owner)
          || String(left.label ?? left.key).localeCompare(String(right.label ?? right.key)))[0];
        setCatalog(items);
        setCatalogResponse(result);
        setMetricId(preferred ? id(preferred) : "");
      })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "Unable to load the canonical metric catalogue."); })
      .finally(() => { if (active) setCatalogLoading(false); });
    return () => { active = false; };
  }, [workspaceId, pillar]);

  const selectedMetric = useMemo(() => catalog.find((item) => id(item) === metricId), [catalog, metricId]);
  const hasCurrentHistory = Boolean(response && responseMetricId === metricId);
  const metricViewLoading = Boolean(selectedMetric && (historyLoading || (!hasCurrentHistory && !error)));

  useEffect(() => {
    if (!selectedMetric) return;
    let active = true;
    const requestedMetricId = id(selectedMetric);
    setHistoryLoading(true);
    setError(null);
    setResponse(null);
    setResponseMetricId("");
    api.getTrustIntelligenceAnalyticalHistory(workspaceId, "stability-trend", pillar, selectedMetric.key, selectedMetric.owner)
      .then((result) => {
        if (!active) return;
        setResponse(result);
        setResponseMetricId(requestedMetricId);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setResponse(null);
        setResponseMetricId("");
        setError(reason instanceof Error ? reason.message : "Unable to load this metric history.");
      })
      .finally(() => { if (active) setHistoryLoading(false); });
    return () => { active = false; };
  }, [workspaceId, pillar, selectedMetric?.key, selectedMetric?.owner, historyRequestKey]);

  const history = object(hasCurrentHistory ? response?.history : null);
  const histories = array(history.series).filter((item): item is Series => Boolean(item && typeof item === "object" && !Array.isArray(item)));
  const kind = text(selectedMetric?.value_kind ?? array(history.value_kinds)[0], "UNKNOWN").toUpperCase();
  const unit = selectedMetric ? firstUsableUnit(selectedMetric) : "";
  const selectedLimitations = textItems(selectedMetric?.limitations).filter((item) => !/verification posture is limited or conditional|LIMITED[_ ]OR[_ ]CONDITIONAL/i.test(item));
  const selectedState = text(selectedMetric?.state, "UNKNOWN").trim().toUpperCase();
  const currentResponse = hasCurrentHistory ? response : null;
  const rowsConsidered = currentResponse?.rows_considered == null ? null : Number(currentResponse.rows_considered);
  const observationCount = history.observation_count == null ? null : Number(history.observation_count);
  const perSeries = histories.map((series) => {
    const points = array(series.points).filter((item): item is Point => Boolean(item && typeof item === "object" && !Array.isArray(item)));
    return { series, points, numericPoints: inWindow(points.filter((point) => numberValue(point.value) !== null && timestamp(point) !== null), windowDays) };
  });
  const currentScalar = perSeries.flatMap(({ points }) => points).sort((left, right) => (timestamp(left) ?? -Infinity) - (timestamp(right) ?? -Infinity)).at(-1);
  const currentNumber = numberValue(currentScalar?.value);
  const currentValueLabel = currentNumber !== null
    ? numberLabel(currentNumber, unit, { ...selectedMetric, ...(currentScalar ?? {}) })
    : selectedState === "UNAVAILABLE" ? "Unavailable in the canonical output"
    : selectedState === "INSUFFICIENT" ? "Insufficient source data"
    : selectedState === "NOT_APPLICABLE" ? "Not applicable"
    : kind === "STRUCTURED_OUTPUT" || kind === "STRUCTURED_SERIES" ? "Structured output"
    : kind === "TIMESTAMPED_SERIES" || kind === "NUMERIC_SERIES" || kind === "PARTIALLY_TIMESTAMPED_SERIES" ? "Native series output"
    : "No scalar value established";
  const nativeSeries = useMemo(() => histories.map((series) => {
    const points = array(series.points).filter((item): item is Point => Boolean(item && typeof item === "object" && !Array.isArray(item)));
    const latest = [...points].sort((left, right) => (timestamp(left) ?? -Infinity) - (timestamp(right) ?? -Infinity)).at(-1);
    const value = latest?.value;
    const nativeEntries = Array.isArray(value) ? value : value && typeof value === "object" && timestamp(value as Point) !== null && numberValue((value as Point).value) !== null ? [value] : [];
    const nativeTimestamped = timestampedNumericPoints(nativeEntries);
    const untimestampedCount = nativeEntries.filter((item) => item && typeof item === "object" && timestamp(item as Point) === null).length;
    const pointsWithMetadata = nativeTimestamped.map((point) => ({ ...point, claim_id: point.claim_id ?? latest?.claim_id, version_number: point.version_number ?? latest?.version_number, series_id: point.series_id ?? series.series_id, state: point.state ?? latest?.state, unit: point.unit ?? latest?.unit ?? selectedMetric?.unit, display_unit: point.display_unit ?? latest?.display_unit ?? selectedMetric?.display_unit, unit_label: point.unit_label ?? latest?.unit_label ?? selectedMetric?.unit_label, unit_symbol: point.unit_symbol ?? latest?.unit_symbol ?? selectedMetric?.unit_symbol, measure_unit: point.measure_unit ?? latest?.measure_unit ?? selectedMetric?.measure_unit, quantity_kind: point.quantity_kind ?? latest?.quantity_kind ?? selectedMetric?.quantity_kind, measurement_dimension: point.measurement_dimension ?? latest?.measurement_dimension ?? selectedMetric?.measurement_dimension, denomination: point.denomination ?? latest?.denomination ?? selectedMetric?.denomination, currency_code: point.currency_code ?? latest?.currency_code ?? selectedMetric?.currency_code, currency: point.currency ?? latest?.currency ?? selectedMetric?.currency, currency_source: point.currency_source ?? latest?.currency_source ?? selectedMetric?.currency_source, display_scale: point.display_scale ?? latest?.display_scale ?? selectedMetric?.display_scale, unit_consistent: point.unit_consistent ?? latest?.unit_consistent ?? selectedMetric?.unit_consistent, methodology_consistent: point.methodology_consistent ?? latest?.methodology_consistent ?? selectedMetric?.methodology_consistent, precision: point.precision ?? latest?.precision ?? selectedMetric?.precision, decimal_places: point.decimal_places ?? latest?.decimal_places ?? selectedMetric?.decimal_places, display_format: point.display_format ?? latest?.display_format ?? selectedMetric?.display_format, value_format: point.value_format ?? latest?.value_format ?? selectedMetric?.value_format, number_format: point.number_format ?? latest?.number_format ?? selectedMetric?.number_format, methodology: point.methodology ?? latest?.methodology ?? selectedMetric?.methodology }));
    const timestampedPoints = inWindow(pointsWithMetadata, windowDays);
    const nativeUnitKeys = pointsWithMetadata.map((point) => unitCompatibilitySignature({ ...selectedMetric, ...point }));
    const nativeMethods = pointsWithMetadata.map((point) => text(point.methodology, "").trim()).filter(Boolean);
    const nativeUnitMetadata = pointsWithMetadata.map((point) => measurementMetadata({ ...selectedMetric, ...point }));
    const nativeUnitDimensions = nativeUnitMetadata.map((metadata) => {
      const unitToken = text(metadata.unit, firstUsableUnit(metadata)).trim().toUpperCase();
      const displayToken = text(metadata.display_unit ?? metadata.unit_symbol ?? metadata.unit_label, "").trim();
      const currencyCode = suppliedCurrencyCode(metadata, unitToken);
      const scale = numberValue(metadata.display_scale) ?? 1;
      if (/(CURRENCY|MONEY|MONETARY)/i.test(`${unitToken} ${displayToken} ${text(metadata.quantity_kind, "")}`)) {
        return `CURRENCY:${currencyCode || "SAME_NATIVE_DENOMINATION_UNDISCLOSED"}:scale=${scale}`;
      }
      return unitCompatibilitySignature(metadata) ?? (unitToken ? `${unitToken}:${displayToken}:scale=${scale}` : null);
    });
    const nativeUnitKnown = pointsWithMetadata.length > 0 && nativeUnitDimensions.every((signature) => signature !== null);
    const nativeGenericCurrencyUnknown = nativeUnitMetadata.some((metadata, index) => /CURRENCY|MONEY|MONETARY/i.test(`${text(metadata.unit, "")} ${text(metadata.quantity_kind, "")}`) && !suppliedCurrencyCode(metadata, nativeUnitDimensions[index]));
    const nativeUnitsCompatible = new Set(nativeUnitDimensions).size === 1 && nativeUnitKnown && pointsWithMetadata.every((point) => point.unit_consistent !== false);
    // All of these points belong to one native array from one materialized output.
    // Missing methodology text blocks cross-version comparisons, but does not by itself
    // break continuity inside that one source-owned series when no conflict is declared.
    const nativeMethodologyCompatible = new Set(nativeMethods).size <= 1 && pointsWithMetadata.every((point) => point.methodology_consistent !== false);
    const nativeDistinctTimestamps = new Set(pointsWithMetadata.map(timestamp).filter((item): item is number => item !== null)).size;
    const connectNativePoints = pointsWithMetadata.length >= 2 && nativeDistinctTimestamps >= 2 && nativeUnitsCompatible && nativeMethodologyCompatible;
    const connectionReason = !nativeUnitKnown ? "measurement unit is not established" : !nativeUnitsCompatible ? "unit or denomination changes within the native series" : !nativeMethodologyCompatible ? "conflicting calculation methodology is recorded within the native series" : nativeDistinctTimestamps < 2 ? "fewer than two distinct timestamps are available" : undefined;
    const numericValues = Array.isArray(value) ? value.map(numberValue) : [];
    const sequencePoints: Point[] = numericValues.every((item) => item !== null) && numericValues.length
      ? numericValues.map((item, index) => ({ value: item, sequence_index: index + 1, claim_id: latest?.claim_id, version_number: latest?.version_number, series_id: series.series_id, state: latest?.state, unit: latest?.unit ?? selectedMetric?.unit, display_unit: latest?.display_unit ?? selectedMetric?.display_unit, unit_label: latest?.unit_label ?? selectedMetric?.unit_label, unit_symbol: latest?.unit_symbol ?? selectedMetric?.unit_symbol, measure_unit: latest?.measure_unit ?? selectedMetric?.measure_unit, quantity_kind: latest?.quantity_kind ?? selectedMetric?.quantity_kind, measurement_dimension: latest?.measurement_dimension ?? selectedMetric?.measurement_dimension, denomination: latest?.denomination ?? selectedMetric?.denomination, currency_code: latest?.currency_code ?? selectedMetric?.currency_code, currency: latest?.currency ?? selectedMetric?.currency, currency_source: latest?.currency_source ?? selectedMetric?.currency_source, display_scale: latest?.display_scale ?? selectedMetric?.display_scale, unit_consistent: latest?.unit_consistent ?? selectedMetric?.unit_consistent, methodology_consistent: latest?.methodology_consistent ?? selectedMetric?.methodology_consistent, precision: latest?.precision ?? selectedMetric?.precision, decimal_places: latest?.decimal_places ?? selectedMetric?.decimal_places, display_format: latest?.display_format ?? selectedMetric?.display_format, value_format: latest?.value_format ?? selectedMetric?.value_format, number_format: latest?.number_format ?? selectedMetric?.number_format }))
      : [];
    return { series, points, latest, nativeValue: value, timestampedPoints, allTimestampedPoints: pointsWithMetadata, untimestampedCount, sequencePoints, connectNativePoints, connectionReason, nativeGenericCurrencyUnknown, seriesId: text(series.series_id, "Lineage not established") };
  }), [histories, windowDays, selectedMetric]);
  const scalarHistoryCharts = perSeries.flatMap(({ series, numericPoints }) => {
    if (!numericPoints.length) return [];
    const signature = (point: Point) => JSON.stringify([
      unitCompatibilitySignature({ ...selectedMetric, ...point }),
      text(point.methodology ?? selectedMetric?.methodology, "").trim(),
      point.display_format ?? point.value_format ?? point.number_format ?? selectedMetric?.display_format ?? selectedMetric?.value_format ?? "",
    ]);
    const unitKnown = unitCompatibilitySignature({ ...selectedMetric, ...numericPoints[0] }) !== null;
    const methodologyKnown = Boolean(text(numericPoints[0].methodology ?? selectedMetric?.methodology, "").trim());
    const compatiblePoints = numericPoints.every((point) => signature(point) === signature(numericPoints[0]) && point.unit_consistent !== false && point.methodology_consistent !== false);
    const canJoin = series.comparable === true && compatiblePoints && unitKnown && methodologyKnown && numericPoints.length >= 2;
    if (canJoin) return [{ series, points: numericPoints, connected: true, reason: "Comparable canonical claim-version lineage" }];
    return numericPoints.map((point, index) => ({
      series: { ...series, series_id: `${String(series.series_id ?? "lineage")}-observation-${String(point.version_number ?? index + 1)}` },
      points: [point],
      connected: false,
      reason: series.comparable !== true ? human(series.comparability_status ?? "Claim lineage is not established") : "Unit, currency or methodology consistency is not established",
    }));
  });
  const scalarTrendEligible = scalarHistoryCharts.length > 0;
  const scalarHistoryLineages = perSeries.filter(({ numericPoints }) => numericPoints.length > 0);
  const scalarHistoryLineageCount = new Set(scalarHistoryLineages.map(({ series }) => text(series.series_id, "Lineage not established"))).size;
  const scalarHistoryNumericPointCount = scalarHistoryLineages.reduce((sum, item) => sum + item.numericPoints.length, 0);
  const scalarHistoryConnectedLineageCount = scalarHistoryLineages.filter(({ series, numericPoints }) => series.comparable === true && series.connected === true && numericPoints.length >= 2).length;
  const scalarHistoryIndependentLineageCount = scalarHistoryLineages.filter(({ series }) =>
    text(series.lineage_class, "").toUpperCase() === "INDEPENDENT_CLAIM_SERIES" || series.connected === false
  ).length;
  const scalarHistoryInitialVersionsOnly = scalarHistoryLineages.length > 0 && scalarHistoryLineages.every(({ numericPoints }) =>
    numericPoints.every((point) => Number(point.version_number) === 1)
  );
  const scalarHistoryHasNativeSeries = nativeSeries.some((item) => item.timestampedPoints.length >= 1)
    || (kind === "NUMERIC_SERIES" && nativeSeries.some((item) => item.sequencePoints.length >= 1));
  const scalarHistoryContinuityStatus = scalarHistoryConnectedLineageCount > 0
    ? "Comparable claim lineage available"
    : scalarHistoryIndependentLineageCount > 1
      ? "Independent claim lineages"
      : scalarHistoryLineages.some(({ series }) => series.comparable === true)
        ? "Lineage exists; comparison basis incomplete"
        : "Continuity not established";
  const stateTimelineSeries = perSeries.map(({ series, points, numericPoints }) => ({
    series,
    points: inWindow(points.filter((point) => timestamp(point) !== null && (typeof point.value === "string" || typeof point.value === "boolean")), windowDays),
    numericPoints,
  })).filter(({ points, numericPoints }) => points.length >= 1 && numericPoints.length === 0);
  const noMetrics = !catalogLoading && catalog.length === 0;

  return (
    <section className="mt-6 overflow-hidden rounded-2xl border border-cyan-200/80 border-t-4 border-t-cyan-600 bg-white shadow-[0_20px_54px_-42px_rgba(8,145,178,0.55)]" aria-labelledby="ti05-pillar-trend-title">
      <header className="border-b border-cyan-900/70 bg-gradient-to-r from-slate-950 via-slate-900 to-cyan-950 px-5 py-5 md:px-6">
        <div className="flex flex-wrap items-start justify-between gap-3"><div><div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-cyan-300">Pillar analytics</div><h2 id="ti05-pillar-trend-title" className="mt-2 text-xl font-semibold tracking-tight text-white">Pillar Analytics Trend Explorer</h2><p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">Inspect source-owned TPS and DAS outputs for each lower-pillar claim. Graphs preserve native values and time coordinates; Trust Intelligence does not recalculate specialist metrics.</p></div><div className="rounded-xl border border-cyan-700/70 bg-white/5 px-3 py-2 text-xs font-medium text-cyan-100">Canonical source · Claim Operations</div></div>
      </header>
      <div className="space-y-5 bg-gradient-to-b from-white via-slate-50/60 to-cyan-50/30 p-5 md:p-6">
        <details open className="rounded-xl border border-cyan-200 bg-gradient-to-br from-white to-cyan-50/70 px-4 py-3 shadow-sm">
          <summary className="cursor-pointer text-sm font-semibold text-cyan-950">Metric state and trend eligibility legend</summary>
          <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {[["Computed", "The source supplied an output. This does not certify its quality or suitability for a trend."], ["Insufficient", "The source reports that required inputs or evidence are insufficient to establish the output."], ["Unavailable", "The canonical producer explicitly reports that this output is unavailable."], ["Not applicable", "The producer says the metric does not apply in this claim context."], ["Varies", "Source observations report different states; the interface does not collapse them into one state."], ["Not established", "The required value, source metadata or comparison basis was not established."], ["Point inspection only", "One or more observations can be inspected, but an eligible connected trend is not established."], ["Comparable trend", "Multiple observations have explicit chronology, comparable lineage, units/denomination and methodology."] ].map(([label, description]) => { const tone = label === "Computed" ? "border-emerald-200 bg-emerald-50/80" : label === "Comparable trend" ? "border-cyan-200 bg-cyan-50/90" : ["Insufficient", "Unavailable", "Not established", "Point inspection only"].includes(label) ? "border-amber-200 bg-amber-50/80" : label === "Not applicable" ? "border-slate-200 bg-slate-100" : "border-blue-100 bg-blue-50/70"; return <div key={label} className={`rounded-lg border p-3 shadow-[0_8px_20px_-22px_rgba(15,23,42,0.6)] ${tone}`}><div className="text-xs font-semibold uppercase tracking-wide text-slate-800">{label}</div><p className="mt-1 text-xs leading-5 text-slate-600">{description}</p></div>; })}
          </div>
        </details>
        <div className="grid gap-3 md:grid-cols-3">
          <label className="block"><span className="text-xs font-semibold uppercase tracking-wide text-blue-800">Pillar claim</span><select value={pillar} onChange={(event) => { const nextPillar = event.target.value; setPillar(nextPillar); setCatalog([]); setCatalogResponse(null); setMetricId(""); setResponse(null); setResponseMetricId(""); setCatalogLoading(true); setHistoryLoading(false); setError(null); }} className="mt-2 w-full rounded-xl border border-slate-300 bg-white px-3 py-3 text-sm text-slate-900 focus:border-cyan-600 focus:outline-none focus:ring-2 focus:ring-cyan-100">{PILLARS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
          <label className="block"><span className="text-xs font-semibold uppercase tracking-wide text-cyan-800">Metric</span><select value={metricId} onChange={(event) => { const nextMetricId = event.target.value; setMetricId(nextMetricId); setResponse(null); setResponseMetricId(""); setError(null); setHistoryLoading(Boolean(nextMetricId)); }} disabled={catalogLoading || noMetrics} aria-describedby="ti05-metric-selection-help" className="mt-2 w-full rounded-xl border border-slate-300 bg-white px-3 py-3 text-sm text-slate-900 focus:border-cyan-600 focus:outline-none focus:ring-2 focus:ring-cyan-100 disabled:bg-slate-100">{catalog.length ? catalog.map((item) => <option key={id(item)} value={id(item)}>{`${human(item.label ?? item.key)} · ${item.owner}${stateDisplay(item)}`}</option>) : <option value="">{catalogLoading ? "Loading canonical metrics…" : "No metric outputs supplied"}</option>}</select></label>
          <label className="block"><span className="text-xs font-semibold uppercase tracking-wide text-teal-800">Observation window</span><select value={windowDays} onChange={(event) => setWindowDays(event.target.value)} className="mt-2 w-full rounded-xl border border-slate-300 bg-white px-3 py-3 text-sm text-slate-900 focus:border-cyan-600 focus:outline-none focus:ring-2 focus:ring-cyan-100">{WINDOWS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</select></label>
        </div>
        <p id="ti05-metric-selection-help" className="-mt-2 text-xs text-slate-500">Selecting a different metric clears the prior snapshot immediately. Only the selected metric's completed response is displayed.</p>

        {catalogLoading && !selectedMetric ? <div role="status" aria-live="polite" className="rounded-xl border border-cyan-200 bg-cyan-50/70 p-4 text-sm text-cyan-950"><span className="inline-flex items-center gap-2"><span className="h-4 w-4 animate-spin rounded-full border-2 border-cyan-700/25 border-t-cyan-700" aria-hidden="true" />Loading the canonical metric catalogue…</span></div> : null}
        {metricViewLoading && selectedMetric ? <MetricHistoryLoading metricLabel={human(selectedMetric.label ?? selectedMetric.key)} /> : null}
        {error && (!selectedMetric || !hasCurrentHistory) ? <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800"><div className="font-semibold">Unable to load canonical metric data</div><div className="mt-1">{error}</div>{selectedMetric ? <button type="button" onClick={() => { setResponse(null); setResponseMetricId(""); setError(null); setHistoryLoading(true); setHistoryRequestKey((value) => value + 1); }} className="mt-3 rounded-lg border border-rose-300 bg-white px-3 py-2 text-xs font-semibold text-rose-900 hover:bg-rose-100 focus:outline-none focus:ring-2 focus:ring-rose-300">Retry selected metric</button> : null}</div> : null}
        {noMetrics ? <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-6 text-center"><div className="font-semibold text-slate-900">No canonical metric outputs are available for this pillar</div><p className="mt-2 text-sm text-slate-600">The current materialized projection supplies no selectable outputs. This does not mean the underlying metrics equal zero.</p></div> : null}

        {hasCurrentHistory ? <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div className="rounded-xl border border-blue-200 border-l-4 border-l-blue-600 bg-gradient-to-br from-white to-blue-50/80 p-4"><div className="text-xs font-semibold uppercase tracking-wide text-blue-800">Metric owner</div><div className="mt-2 font-semibold text-slate-950">{selectedMetric?.owner ?? "Not established"}</div><div className="mt-1 text-xs text-slate-600">{text(object(catalogResponse?.owners)[String(selectedMetric?.owner ?? "")], "Owner metadata not supplied")}</div></div>
          <div className="rounded-xl border border-cyan-200 border-l-4 border-l-cyan-600 bg-gradient-to-br from-white to-cyan-50/80 p-4"><div className="text-xs font-semibold uppercase tracking-wide text-cyan-800">Latest observed output</div><div className="mt-2 font-semibold text-slate-950">{currentValueLabel}</div><div className="mt-1 text-xs text-slate-600">{currentScalar ? formatTimestamp(pointTimestampValue(currentScalar), presentation) : ["UNAVAILABLE", "INSUFFICIENT", "NOT_APPLICABLE", "VARIES"].includes(selectedState) ? `Canonical state: ${human(selectedState)}` : "Native output retained below when supplied"}</div></div>
          <div className="rounded-xl border border-indigo-200 border-l-4 border-l-indigo-600 bg-gradient-to-br from-white to-indigo-50/70 p-4"><div className="text-xs font-semibold uppercase tracking-wide text-indigo-800">Claim versions inspected</div><div className="mt-2 font-semibold text-slate-950">{rowsConsidered === null ? "Not established" : rowsConsidered}</div><div className="mt-1 text-xs text-slate-600">Claim-version rows are separate from points within a native series.</div></div>
          <div className="rounded-xl border border-teal-200 border-l-4 border-l-teal-600 bg-gradient-to-br from-white to-teal-50/70 p-4"><div className="text-xs font-semibold uppercase tracking-wide text-teal-800">Retained version observations</div><div className="mt-2 font-semibold text-slate-950">{observationCount === null ? "Not established" : observationCount}</div><div className="mt-1 text-xs text-slate-600">Native series points are counted separately in the chart.</div></div>
        </div> : null}

        {selectedMetric && hasCurrentHistory ? <div className="space-y-4">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-cyan-200 pb-3"><div><div className="text-xs font-semibold uppercase tracking-wide text-cyan-800">Selected canonical metric</div><h3 className="mt-1 text-lg font-semibold text-slate-950">{human(selectedMetric.label ?? selectedMetric.key)}</h3><p className="mt-1 text-xs text-slate-500">Metric: {human(selectedMetric.key)} · Owner: {selectedMetric.owner} · State: {human(selectedMetric.state)} · Unit: {metricUnitLabel(selectedMetric, unit)}</p></div><div className="flex flex-wrap gap-2"><span className="rounded-full border border-cyan-200 bg-cyan-50 px-3 py-1 text-xs font-medium text-cyan-950">{human(kind)}</span><span className="rounded-full border border-blue-200 bg-blue-50 px-3 py-1 text-xs font-medium text-blue-950">{human(selectedMetric.temporal_eligibility)}</span></div></div>

          {selectedLimitations.length || ["UNAVAILABLE", "INSUFFICIENT", "NOT_APPLICABLE", "VARIES"].includes(selectedState) || array(selectedMetric.required_inputs).length ? <div className={`rounded-xl border p-4 ${["UNAVAILABLE", "INSUFFICIENT", "VARIES"].includes(selectedState) ? "border-amber-300 bg-amber-50" : "border-slate-200 bg-slate-50"}`}><div className="font-semibold text-slate-900">Canonical output explanation</div>{selectedLimitations.length ? <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6 text-slate-700">{selectedLimitations.map((limitation, index) => <li key={`${id(selectedMetric)}-limitation-${index}`}>{limitation}</li>)}</ul> : <p className="mt-2 text-sm leading-6 text-slate-700">{selectedState === "UNAVAILABLE" ? "The canonical producer marks this output unavailable. No value or trend is inferred." : selectedState === "INSUFFICIENT" ? "The canonical producer reports insufficient source data for this output." : selectedState === "NOT_APPLICABLE" ? "The canonical producer marks this output as not applicable for the current claim." : selectedState === "VARIES" ? "The output state differs across canonical source observations; the state is not collapsed to a single value." : "The producer did not supply a metric-specific limitation explanation."}</p>}{textItems(selectedMetric.required_inputs).length ? <p className="mt-2 text-xs text-slate-600"><span className="font-semibold">Required inputs:</span> {textItems(selectedMetric.required_inputs).map((item) => human(item)).join(", ")}</p> : null}</div> : null}

          {kind === "NUMERIC_SERIES" && nativeSeries.some((item) => item.sequencePoints.length >= 1) && !nativeSeries.some((item) => item.timestampedPoints.length >= 1) ? <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs leading-5 text-slate-600">The selected output has no per-point timestamps. Its observation sequence is shown in source order; the date-based observation-window filter does not apply to this sequence.</div> : null}
          <section className="rounded-xl border border-cyan-200 bg-gradient-to-br from-slate-50 to-cyan-50/60 p-4 shadow-sm" aria-label="Chart eligibility diagnostics">
            <div className="flex flex-wrap items-start justify-between gap-2"><div><h4 className="font-semibold text-cyan-950">Chart eligibility diagnostics</h4><p className="mt-1 text-xs leading-5 text-slate-600">Counts distinguish inspected claim versions, retained metric observations and native points inside the selected materialized output.</p></div><span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-600">{windowDays === "all" ? "All retained history" : `${windowDays} day window`}</span></div>
            <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
              {[{label:"Claim versions inspected", value:rowsConsidered == null ? "Not established" : String(rowsConsidered)}, {label:"Retained version observations", value:observationCount == null ? "Not established" : String(observationCount)}, {label:"Native series points", value:String(nativeSeries.reduce((sum, item) => sum + item.allTimestampedPoints.length + item.sequencePoints.length + item.untimestampedCount, 0))}, {label:"Valid timestamped observations", value:String(nativeSeries.reduce((sum, item) => sum + item.allTimestampedPoints.filter((point) => timestamp(point) !== null && numberValue(point.value) !== null).length, 0) + perSeries.reduce((sum, item) => sum + item.points.filter((point) => timestamp(point) !== null && numberValue(point.value) !== null).length, 0))}, {label:"Timestamped points in window", value:String(nativeSeries.reduce((sum, item) => sum + item.timestampedPoints.length, 0) + perSeries.reduce((sum, item) => sum + item.numericPoints.length, 0))}, {label:"Distinct timestamps", value:String(perSeries.reduce((sum, item) => sum + new Set(item.numericPoints.map(timestamp).filter((value): value is number => value !== null)).size, 0) + nativeSeries.reduce((sum, item) => sum + new Set(item.timestampedPoints.map(timestamp).filter((value): value is number => value !== null)).size, 0))}, {label:"Unit / currency compatibility", value:nativeSeries.some((item) => item.connectNativePoints && item.nativeGenericCurrencyUnknown) ? "Consistent within native series; denomination unknown across series" : nativeSeries.some((item) => item.connectNativePoints) ? "Established within native series" : histories.length ? histories.every((series) => series.unit_consistent !== false) && histories.every((series) => { const points = array(series.points).filter((item): item is Point => Boolean(item && typeof item === "object" && !Array.isArray(item))); return new Set(points.map((point) => `${text(measurementMetadata(point).unit ?? point.display_unit, "")}::${text(measurementMetadata(point).currency_code ?? point.currency_code, "")}`)).size <= 1; }) ? "Established within series" : "Not established" : "Not established"}, {label:"Methodology compatibility", value:nativeSeries.some((item) => item.connectNativePoints) ? "No conflicting method inside selected native output" : scalarHistoryIndependentLineageCount > 1 ? "Cross-lineage compatibility not established" : histories.length ? histories.every((series) => series.methodology_consistent !== false) ? "Established within series" : "Not established" : "Not established"}, {label:"Claim-version lineage", value:scalarHistoryConnectedLineageCount > 0 ? "Comparable lineage established" : scalarHistoryIndependentLineageCount > 1 ? `${scalarHistoryLineageCount} independent claim roots` : histories.some((series) => series.comparable === true) ? "Source lineage present; trend basis incomplete" : "Not established"}, {label:"Trend eligibility", value:scalarHistoryConnectedLineageCount > 0 ? "Comparable claim-version trend" : scalarHistoryIndependentLineageCount > 1 ? "Point inspection only · independent roots" : nativeSeries.some((item) => item.connectNativePoints && item.nativeGenericCurrencyUnknown) ? "Native-series trend; cross-series denomination unavailable" : nativeSeries.some((item) => item.connectNativePoints) ? "Native-series trend established" : nativeSeries.some((item) => item.timestampedPoints.length === 1) || scalarHistoryCharts.length || nativeSeries.some((item) => item.timestampedPoints.length > 1) ? "Point inspection only / partial history" : stateTimelineSeries.length ? "Categorical state history" : kind === "STRUCTURED_OUTPUT" || kind === "STRUCTURED_SERIES" ? "Structured inspection" : selectedState === "UNAVAILABLE" ? "Unavailable at source" : "Not established"}].map((item) => <div key={item.label} className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[10px] uppercase tracking-wide text-slate-500">{item.label}</div><div className="mt-1 text-sm font-semibold text-slate-900">{item.value}</div></div>)}
            </div>
            <p className="mt-3 text-xs leading-5 text-slate-500">Distinct-timestamp counts are summed per independent source series so separate lineages are not silently joined. A rendered one-point chart is an inspection view; it does not establish temporal movement.</p>
          </section>

          {!scalarHistoryHasNativeSeries && scalarTrendEligible ? <section className={`rounded-xl border p-4 shadow-sm ${scalarHistoryConnectedLineageCount > 0 ? "border-emerald-200 bg-gradient-to-r from-emerald-50 to-teal-50/70" : "border-amber-200 bg-gradient-to-r from-amber-50 to-cyan-50/50"}`} aria-label="Claim-version continuity assessment">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className={`text-[10px] font-semibold uppercase tracking-[0.18em] ${scalarHistoryConnectedLineageCount > 0 ? "text-emerald-800" : "text-amber-800"}`}>Continuity assessment</div>
                <h4 className="mt-1 font-semibold text-slate-950">{scalarHistoryContinuityStatus}</h4>
              </div>
              <span className={`rounded-full border px-3 py-1 text-xs font-semibold ${scalarHistoryConnectedLineageCount > 0 ? "border-emerald-300 bg-white text-emerald-900" : "border-amber-300 bg-white text-amber-950"}`}>{scalarHistoryConnectedLineageCount} connected lineages</span>
            </div>
            <p className="mt-2 text-sm leading-6 text-slate-700">
              {scalarHistoryConnectedLineageCount > 0
                ? "The graph connects only retained observations within canonical claim lineages whose measurement and methodology contracts support comparison. Separate roots remain separate."
                : scalarHistoryIndependentLineageCount > 1
                  ? `The ${scalarHistoryNumericPointCount} numeric observations belong to ${scalarHistoryLineageCount} distinct claim lineages. ${scalarHistoryInitialVersionsOnly ? "The observed records are initial versions under different roots, not one revision sequence. " : "The available records do not establish a shared root history. "}Matching metric names and the same displayed unit are not sufficient to connect independent claims. To establish continuity, the source history must contain multiple dated versions under the same canonical root claim and a compatible producer methodology.`
                  : "The source has numeric observations, but a connected history is not established. Verify the canonical root-claim lineage, explicit timestamps, and producer methodology identity before connecting points."}
            </p>
            <div className="mt-3 grid gap-2 sm:grid-cols-3">
              <div className="rounded-lg border border-white/80 bg-white/85 p-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Numeric observations</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{scalarHistoryNumericPointCount}</div></div>
              <div className="rounded-lg border border-white/80 bg-white/85 p-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Distinct claim lineages</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{scalarHistoryLineageCount}</div></div>
              <div className="rounded-lg border border-white/80 bg-white/85 p-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Independent lineages</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{scalarHistoryIndependentLineageCount}</div></div>
            </div>
          </section> : null}

          {nativeSeries.some((item) => item.timestampedPoints.length >= 1) ? (() => {
            const eligibleNative = nativeSeries.filter((item) => item.timestampedPoints.length >= 1);
            const allNativePoints = eligibleNative.flatMap((item) => item.timestampedPoints.map((point) => ({ ...point, series_id: text(point.series_id, item.seriesId) })));
            const unitTokens = allNativePoints.map((point) => unitCompatibilitySignature({ ...selectedMetric, ...point }));
            const knownCommonUnit = unitTokens.length > 0 && unitTokens.every((token) => token !== null) && new Set(unitTokens).size === 1;
            const connectableIds = eligibleNative.filter((item) => item.connectNativePoints).map((item) => item.seriesId);
            const multipleNative = eligibleNative.length > 1;
            if (!multipleNative) {
              const item = eligibleNative[0];
              return <div className="space-y-3"><div><h4 className="mb-1 font-semibold text-slate-950">Timestamped metric series</h4><p className="mb-3 text-sm leading-6 text-slate-600">The chart uses explicit source timestamps and numeric values. No analytics are recalculated here.</p>{item.nativeGenericCurrencyUnknown ? <p className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-900">The source defines a monetary series but does not supply its ISO denomination. The native series is shown as supplied; comparison with other accounts or independent series remains unestablished.</p> : null}</div><TimeSeriesChart points={item.timestampedPoints} unit={item.timestampedPoints[0]?.display_unit ?? item.timestampedPoints[0]?.unit_symbol ?? item.timestampedPoints[0]?.unit_label ?? item.timestampedPoints[0]?.unit ?? unit} metadata={{ ...selectedMetric, ...(item.timestampedPoints[0] ?? {}) }} mode="time" partialTimestampCount={kind === "PARTIALLY_TIMESTAMPED_SERIES" ? item.untimestampedCount : 0} connectPoints={item.connectNativePoints} connectionReason={item.connectionReason}/></div>;
            }
            if (!knownCommonUnit) return <div className="rounded-xl border border-amber-200 bg-amber-50 p-4"><h4 className="font-semibold text-amber-950">Separate source series — shared graph not established</h4><p className="mt-1 text-sm leading-6 text-amber-900">This metric has {eligibleNative.length} independent source series, but the unit or denomination is missing or differs. Separate charts are withheld to avoid placing incomparable values on one axis. Inspect each source series in the register below.</p><div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">{eligibleNative.map((item) => <div key={`native-unit-status-${item.seriesId}`} className="rounded-lg border border-amber-200 bg-white p-3 text-sm"><div className="font-semibold text-slate-900">{human(item.seriesId)}</div><div className="mt-1 text-xs text-slate-600">{item.timestampedPoints.length} timestamped points · Unit: {metricUnitLabel(item.timestampedPoints[0] ?? selectedMetric, item.timestampedPoints[0]?.display_unit ?? item.timestampedPoints[0]?.unit_symbol ?? item.timestampedPoints[0]?.unit ?? unit)}</div></div>)}</div></div>;
            return <div className="space-y-3"><div><h4 className="mb-1 font-semibold text-slate-950">Timestamped metric series</h4><p className="mb-3 text-sm leading-6 text-slate-600">The source series share a declared unit/denomination and are shown in one view. Each line connects only within its own source series when its own chronology and methodology allow it; independent series are never joined to each other.</p></div><TimeSeriesChart points={allNativePoints} unit={allNativePoints[0]?.display_unit ?? allNativePoints[0]?.unit_symbol ?? allNativePoints[0]?.unit_label ?? allNativePoints[0]?.unit ?? unit} metadata={{ ...selectedMetric, ...(allNativePoints[0] ?? {}) }} mode="time" connectSeriesIds={connectableIds} connectPoints={false} connectionReason="one or more source series do not establish a comparable chronological trend" partialTimestampCount={kind === "PARTIALLY_TIMESTAMPED_SERIES" ? eligibleNative.reduce((sum, item) => sum + item.untimestampedCount, 0) : 0}/></div>;
          })() : null}
          {!nativeSeries.some((item) => item.timestampedPoints.length >= 1) && kind === "NUMERIC_SERIES" && nativeSeries.some((item) => item.sequencePoints.length >= 1) ? (() => {
            const sequences = nativeSeries.filter((item) => item.sequencePoints.length >= 1);
            const sequencePoints = sequences.flatMap((item) => item.sequencePoints.map((point) => ({ ...point, series_id: item.seriesId })));
            const signatures = sequencePoints.map((point) => unitCompatibilitySignature({ ...selectedMetric, ...point }));
            const commonKnownUnit = signatures.length > 0 && signatures.every((signature) => signature !== null) && new Set(signatures).size === 1;
            if (sequences.length > 1 && !commonKnownUnit) return <div className="rounded-xl border border-amber-200 bg-amber-50 p-4"><h4 className="font-semibold text-amber-950">Native numeric observations</h4><p className="mt-1 text-sm leading-6 text-amber-900">{sequences.length} independent ordered sequences are available, but a common unit and denomination are not established. Separate charts are withheld to avoid multiplying the same metric view; exact values remain in the observation register.</p></div>;
            const connectableIds = sequences.filter((item) => item.sequencePoints.length >= 2 && item.sequencePoints.every((point) => point.unit_consistent !== false)).map((item) => item.seriesId);
            return <div><h4 className="mb-1 font-semibold text-slate-950">Native numeric sequence</h4><p className="mb-3 text-sm leading-6 text-slate-600">All available ordered values are inspected in one graph. Separate source sequences keep separate colours and are never connected to each other; the horizontal axis is sequence position, not time.</p><TimeSeriesChart points={sequencePoints} unit={sequencePoints[0]?.display_unit ?? sequencePoints[0]?.unit ?? unit} metadata={{ ...selectedMetric, ...(sequencePoints[0] ?? {}) }} mode="sequence" connectSeriesIds={connectableIds} connectPoints={sequences.length === 1 && connectableIds.length === 1} connectionReason="the source sequence is shown for inspection but does not establish a comparable time trend"/></div>;
          })() : null}
          {!nativeSeries.some((item) => item.timestampedPoints.length >= 1) && !(kind === "NUMERIC_SERIES" && nativeSeries.some((item) => item.sequencePoints.length >= 1)) && scalarTrendEligible ? (() => {
            const combinedPoints = scalarHistoryCharts.flatMap(({ series, points }) => points.map((point) => ({ ...point, series_id: String(series.series_id ?? "lineage") })));
            const unitTokens = combinedPoints.map((point) => unitCompatibilitySignature({ ...selectedMetric, ...point }));
            const commonUnitKnown = unitTokens.length > 0 && unitTokens.every((token) => token !== null) && new Set(unitTokens).size === 1;
            const connectableIds = scalarHistoryCharts.filter((chart) => chart.connected && chart.points.length >= 2).map((chart) => String(chart.series.series_id ?? "lineage"));
            if (scalarHistoryCharts.length > 1 && !commonUnitKnown) return <div className="rounded-xl border border-amber-200 bg-amber-50 p-4"><h4 className="font-semibold text-amber-950">Metric observations across retained claim versions</h4><p className="mt-1 text-sm leading-6 text-amber-900">{scalarHistoryCharts.length} independent observation groups were found, but a shared unit or denomination is not established. Individual one-point charts are withheld rather than implying a common numeric scale. Exact values and lineage remain available in the observation register below.</p></div>;
            return <div><h4 className="mb-1 font-semibold text-slate-950">Metric observations across retained claim versions</h4><p className="mb-3 text-sm leading-6 text-slate-600">The selected metric is shown in one view. Lines connect only within canonical lineages whose comparison basis is established; independent or incompatible observations remain isolated points.</p><TimeSeriesChart points={combinedPoints} unit={combinedPoints[0]?.display_unit ?? combinedPoints[0]?.unit_symbol ?? combinedPoints[0]?.unit_label ?? combinedPoints[0]?.unit ?? unit} metadata={{ ...selectedMetric, ...(combinedPoints[0] ?? {}) }} mode="time" connectSeriesIds={connectableIds} connectPoints={scalarHistoryCharts.length === 1 && scalarHistoryCharts[0].connected} connectionReason={scalarHistoryIndependentLineageCount > 1 ? `${scalarHistoryIndependentLineageCount} independent claim lineages are present; canonical root continuity is not established` : "canonical root lineage, measurement contract or methodology comparability is not established"}/></div>;
          })() : null}
          {!nativeSeries.some((item) => item.timestampedPoints.length >= 1) && !(kind === "NUMERIC_SERIES" && nativeSeries.some((item) => item.sequencePoints.length >= 1)) && !scalarTrendEligible && stateTimelineSeries.length ? <div className="space-y-3"><h4 className="font-semibold text-slate-950">Canonical state history</h4>{stateTimelineSeries.map(({ series, points }) => <div key={`state-history-${String(series.series_id ?? "series")}`}><div className="mb-2 text-xs text-slate-500">Claim lineage · {human(series.series_id ?? "Not established")}</div><StateTimelineChart points={points}/></div>)}</div> : null}
          {!nativeSeries.some((item) => item.timestampedPoints.length >= 1) && !(kind === "NUMERIC_SERIES" && nativeSeries.some((item) => item.sequencePoints.length >= 1)) && !scalarTrendEligible && nativeSeries.some((item) => (item.nativeValue !== null && item.nativeValue !== undefined) && (typeof item.nativeValue === "object" && (!Array.isArray(item.nativeValue) || kind === "STRUCTURED_SERIES" || kind === "STRUCTURED_OUTPUT"))) ? <div className="space-y-3"><h4 className="font-semibold text-slate-950">Structured native output</h4>{nativeSeries.filter((item) => item.nativeValue !== null && item.nativeValue !== undefined && typeof item.nativeValue === "object" && (!Array.isArray(item.nativeValue) || kind === "STRUCTURED_SERIES" || kind === "STRUCTURED_OUTPUT")).map((item) => <div key={`structured-${item.seriesId}`}><div className="mb-2 text-xs text-slate-500">Source series · {human(item.seriesId)}</div><StructuredOutputInspector value={item.nativeValue}/></div>)}</div> : null}
          {!nativeSeries.some((item) => item.timestampedPoints.length >= 1 || (kind === "NUMERIC_SERIES" && item.sequencePoints.length >= 1)) && !scalarTrendEligible && !stateTimelineSeries.length && !(kind === "STRUCTURED_OUTPUT" || kind === "STRUCTURED_SERIES") ? <div className={`rounded-xl border p-4 ${["UNAVAILABLE", "INSUFFICIENT", "NOT_APPLICABLE", "VARIES"].includes(selectedState) ? "border-amber-300 bg-amber-50" : "border-slate-200 bg-slate-50"}`}><div className="font-semibold text-slate-950">{selectedState === "UNAVAILABLE" ? "Canonical metric is unavailable" : selectedState === "INSUFFICIENT" ? "Source data is insufficient" : selectedState === "NOT_APPLICABLE" ? "Metric is not applicable" : kind === "STRUCTURED_OUTPUT" || kind === "STRUCTURED_SERIES" ? "This metric is a structured output, not a numeric series" : kind === "NUMERIC_SERIES" ? "Numeric sequence supplied without time coordinates" : "No eligible chart points are available"}</div><p className="mt-1 text-sm leading-6 text-slate-700">{selectedState === "UNAVAILABLE" ? "The canonical producer marks the current output unavailable. See the source explanation above; the absence of a graph does not mean the value is zero." : selectedState === "INSUFFICIENT" ? "The producer does not have sufficient valid inputs to establish this metric. Historical trend is not substituted for the current state." : selectedState === "NOT_APPLICABLE" ? "The canonical producer marks this measure as not applicable to this claim." : kind === "PARTIALLY_TIMESTAMPED_SERIES" ? "The output contains entries without a complete set of timestamps. Only explicitly timestamped entries may be plotted, and a time trend remains unavailable unless at least two distinct valid timestamps exist." : kind === "STRUCTURED_OUTPUT" || kind === "STRUCTURED_SERIES" ? "The native structure is preserved for inspection. A numeric trend is not inferred from nested or categorical fields." : kind === "NUMERIC_SERIES" ? "The source provides numeric values without timestamps. A source-ordered sequence plot is shown when the ordering is meaningful; it is not a time trend." : "The source does not supply enough comparable points for a time series. See Chart eligibility diagnostics for timestamp, lineage, unit and methodology checks."}</p></div> : null}

          <div className="grid gap-4 xl:grid-cols-2">
            <section className="rounded-xl border border-blue-200 bg-white p-4 shadow-sm"><h4 className="font-semibold text-blue-950">Observation and lineage register</h4><p className="mt-1 text-xs text-slate-500">Each selected metric has one graph view. Incompatible source series remain isolated within that view or are withheld when a common scale cannot be established; no values are interpolated.</p><div className="mt-3 overflow-x-auto"><table className="min-w-full text-left text-sm"><thead className="border-b border-cyan-200 bg-cyan-50/70 text-xs uppercase tracking-wide text-cyan-900"><tr><th className="py-2 pr-3">Observed</th><th className="py-2 pr-3">Version</th><th className="py-2 pr-3">Value</th><th className="py-2 pr-3">State</th></tr></thead><tbody>{perSeries.flatMap(({ series, points }) => points.map((point, index) => ({ series, point, index }))).slice(-12).reverse().map(({ series, point, index }) => <tr key={`${String(series.series_id)}-${String(point.version_number)}-${index}`} className="border-b border-slate-100 last:border-0"><td className="py-2 pr-3 text-slate-600">{formatTimestamp(pointTimestampValue(point), presentation)}</td><td className="py-2 pr-3 text-slate-600">{text(point.version_number)}</td><td className="py-2 pr-3 font-medium text-slate-900">{numberValue(point.value) !== null ? numberLabel(numberValue(point.value) as number, point.display_unit ?? point.unit ?? unit, { ...selectedMetric, ...point }) : Array.isArray(point.value) ? `${point.value.length} supplied entries` : point.value && typeof point.value === "object" ? "Structured output" : text(point.value)}</td><td className="py-2 pr-3"><span className="rounded-full border border-slate-200 px-2 py-1 text-xs">{human(point.state)}</span></td></tr>)}</tbody></table></div>{perSeries.every(({ points }) => points.length === 0) ? <div className="mt-3 rounded-lg bg-slate-50 p-3 text-sm text-slate-600">No materialized observations were returned for this metric and owner.</div> : null}</section>
            <section className="rounded-xl border border-cyan-200 bg-gradient-to-br from-white to-cyan-50/40 p-4 shadow-sm"><h4 className="font-semibold text-cyan-950">Source and comparability</h4><dl className="mt-3 space-y-3 text-sm"><div><dt className="text-xs uppercase tracking-wide text-slate-500">Source owner</dt><dd className="mt-1 font-medium text-slate-900">{selectedMetric.owner}</dd></div><div><dt className="text-xs uppercase tracking-wide text-slate-500">Unit</dt><dd className="mt-1 text-slate-800">{metricUnitLabel(selectedMetric, selectedMetric.display_unit ?? selectedMetric.unit_symbol ?? selectedMetric.unit_label ?? selectedMetric.measure_unit ?? selectedMetric.unit)}</dd></div><div><dt className="text-xs uppercase tracking-wide text-slate-500">Methodology</dt><dd className="mt-1 text-slate-800">{human(selectedMetric.methodology)}</dd></div><div><dt className="text-xs uppercase tracking-wide text-slate-500">Data state</dt><dd className="mt-1 text-slate-800">{human(selectedMetric.state)}</dd></div><div><dt className="text-xs uppercase tracking-wide text-slate-500">History basis</dt><dd className="mt-1 text-slate-800">{text(history.basis) === "EXPLICIT_CANONICAL_CLAIM_VERSION_ANALYTICAL_OBSERVATIONS" ? "Retained canonical claim-version observations" : human(history.basis)}</dd></div><div><dt className="text-xs uppercase tracking-wide text-slate-500">History limitations</dt><dd className="mt-1 text-slate-800">{textItems(history.limitations).join(" ") || "No history limitation text supplied."}</dd></div></dl></section>
          </div>
        </div> : null}
      </div>
    </section>
  );
}
