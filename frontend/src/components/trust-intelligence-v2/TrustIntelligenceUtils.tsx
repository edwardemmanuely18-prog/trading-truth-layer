import type { UnknownRecord } from "./TrustIntelligenceTypes";

export function isRecord(value: unknown): value is UnknownRecord {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export function asRecord(value: unknown): UnknownRecord {
  return isRecord(value) ? value : {};
}

export function asArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

export function recordArray(value: unknown, keys: readonly string[] = []): UnknownRecord[] {
  if (Array.isArray(value)) return value.filter(isRecord);
  if (!isRecord(value)) return [];
  for (const key of keys) {
    const candidate = value[key];
    if (Array.isArray(candidate)) return candidate.filter(isRecord);
  }
  return [];
}

const LABELS: Record<string, string> = {
  ID: "Identity",
  IDENTITY: "Identity",
  INFRASTRUCTURE: "Infrastructure",
  FINANCIAL: "Financial",
  TRADING: "Trading",
  RISK: "Risk",
  GOVERNANCE: "Governance",
  DUE_DILIGENCE: "Due Diligence",
  TRANSPARENCY: "Transparency",
  INTEGRITY: "Integrity",
  COMPLIANCE: "Compliance",
  REPUTATION: "Reputation",
  TRUST_INTELLIGENCE: "Institutional Trust",
  FOUNDATIONAL_TRUST: "Foundational Trust",
  OPERATIONAL_TRUST: "Operational Trust",
  VERIFICATION_TRUST: "Verification Trust",
  MARKET_TRUST: "Market Trust",
  CURRENT_DEVELOPING: "Developing",
  CURRENT_LIMITED: "Limited",
  CURRENT_ESTABLISHED: "Established",
  ESTABLISHMENT_READY: "Establishment ready",
  LIMITED_OR_CONDITIONAL: "Limited or conditional",
  INSUFFICIENT_HISTORY: "Historical basis insufficient",
  NO_PRIOR_GOVERNED_TRUST_STATE: "No prior governed state",
  NO_PRIOR_STATE: "No prior state",
  NOT_MATERIALIZED: "Unavailable",
  NOT_ESTABLISHED: "Not established",
  NOT_PROVIDED: "Not provided",
  NO_MATERIAL_TRIGGER_OBSERVED: "No material trigger observed",
  REVALIDATION_REQUIRED: "Revalidation required",
  REVIEW_RECOMMENDED: "Review recommended",
  CURRENT: "Current",
  STALE: "Stale",
  MISSING: "Missing",
  PROJECTION_ERROR: "Projection error",
  UNRESOLVED: "Unresolved",
  COMPLETE: "Complete",
  PARTIAL: "Partial",
  BLOCKED: "Blocked",
  CONDITIONAL: "Conditional",
  SUPPORTED: "Supported",
  UNKNOWN: "Unknown",
  CANONICAL_UCS_CLAIM_READ_MODEL: "Canonical claim state",
  CANONICAL_UCS_CROSS_PILLAR_PROJECTION: "Canonical cross-pillar projection",
  CANONICAL_TI_STATE_VISUALIZATION: "Canonical institutional visualization",
  TI_STATE_1_0: "Institutional state methodology",
  TI_SNAPSHOT_1_0: "Institutional snapshot contract",
  ELITE_ANALYTICS: "Institutional analytics",
  PILLAR_INTELLIGENCE: "Pillar intelligence",
  PILLAR_INTELLIGENCE_RELATIONSHIP_GRAPH: "Pillar intelligence relationships",
  VERIFIED_BY: "Verified by",
  ANALYZED_BY: "Analyzed by",
  MONITORED_BY: "Monitored by",
  TVS: "TVS",
  TPS: "TPS",
  DAS: "DAS",
  TEMPORAL_TRUST: "Temporal Trust",
  COMPUTED: "Computed",
  UNAVAILABLE: "Unavailable",
};

export function sanitizeInternalVocabulary(value: string): string {
  return value
    .replace(/\bTI[-_ ]?\d{1,2}\b/gi, "")
    .replace(/\bTI\s+(STATE|SNAPSHOT|ANALYTICS|GRAPHS?)\s*[-_ ]?\d+(?:\.\d+)*\b/gi, "$1")
    .replace(/\bV(?:ERSION)?\s*[12]\b(?:[-_ ]?COMPATIBLE)?/gi, "")
    .replace(/\bVERSION[_ -]?[12]\b/gi, "")
    .replace(/\bV[12][-_](?=[A-Z])/gi, "")
    .replace(/\bELITE\b/gi, "")
    .replace(/\bCANONICAL[_ -]?UCS[_ -]?CLAIM[_ -]?READ[_ -]?MODEL\b/gi, "Canonical claim state")
    .replace(/\bCANONICAL[_ -]?UCS[_ -]?CROSS[_ -]?PILLAR[_ -]?PROJECTION\b/gi, "Canonical cross-pillar projection")
    .replace(/\bTRUST[_ -]?INTELLIGENCE[_ -]?ELITE[_ -]?ANALYTICS\b/gi, "Institutional analytics")
    .replace(/\s{2,}/g, " ")
    .replace(/[_]+/g, " ")
    .replace(/\s+([,&])/g, "$1")
    .trim();
}

export function humanizeKey(value: unknown, fallback = "Detail"): string {
  const raw = String(value ?? "").trim();
  if (!raw) return fallback;
  const normalized = raw.toUpperCase().replace(/[\s-]+/g, "_").replace(/\.+/g, "_");
  if (LABELS[normalized]) return LABELS[normalized];
  const cleaned = sanitizeInternalVocabulary(raw.replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim());
  return cleaned.replace(/\b\w/g, (match) => match.toUpperCase()) || fallback;
}

export function titleCase(value: unknown, fallback = "Not established"): string {
  const raw = stringValue(value, fallback);
  const normalized = raw.toUpperCase().replace(/[\s-]+/g, "_").replace(/\.+/g, "_");
  if (LABELS[normalized]) return LABELS[normalized];
  return humanizeKey(raw, fallback);
}

export function stringValue(value: unknown, fallback = "Not established"): string {
  if (value === null || value === undefined || value === "") return fallback;
  if (typeof value === "string") return sanitizeInternalVocabulary(value.trim()) || fallback;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) {
    const values = value.map((item) => stringValue(item, "")).filter(Boolean);
    return values.length ? values.join(" · ") : fallback;
  }
  if (isRecord(value)) {
    const parts = Object.entries(value)
      .filter(([, item]) => item !== null && item !== undefined && item !== "")
      .slice(0, 5)
      .map(([key, item]) => `${humanizeKey(key)}: ${stringValue(item, "")}`)
      .filter((item) => !item.endsWith(": "));
    return parts.length ? parts.join(" · ") : fallback;
  }
  return fallback;
}

export function arrayStrings(value: unknown): string[] {
  if (typeof value === "string") {
    const normalized = value.trim();
    return normalized ? [stringValue(normalized, "")] : [];
  }
  if (!Array.isArray(value)) return [];
  return value.map((item) => stringValue(item, "")).filter(Boolean);
}

export function displayList(value: unknown): string[] {
  if (typeof value === "string") {
    const normalized = value.trim();
    return normalized ? [stringValue(normalized, "")] : [];
  }
  if (Array.isArray(value)) return value.map((item) => stringValue(item, "")).filter(Boolean);
  if (isRecord(value)) {
    return Object.entries(value)
      .map(([key, item]) => `${humanizeKey(key)}: ${stringValue(item, "")}`)
      .filter(Boolean);
  }
  return [];
}

export function pick(record: unknown, ...keys: string[]): unknown {
  if (!isRecord(record)) return undefined;
  for (const key of keys) {
    const value = record[key];
    if (value !== undefined && value !== null && value !== "") return value;
  }
  return undefined;
}

export function numberValue(value: unknown, fallback = 0): number {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim()) {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return fallback;
}

export function formatTimestamp(value: unknown, fallback = "Not established"): string {
  if (value === null || value === undefined || value === "") return fallback;
  const date = new Date(String(value));
  if (Number.isNaN(date.getTime())) return stringValue(value, fallback);
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Nairobi",
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date) + " EAT";
}

export function stateTone(value: unknown): "positive" | "caution" | "negative" | "neutral" {
  const normalized = stringValue(value, "NOT_ESTABLISHED").toUpperCase().replace(/[\s-]+/g, "_");
  if (["ESTABLISHED", "READY", "STABLE", "AVAILABLE", "CURRENT", "COMPLETE", "SUPPORTED", "NO_MATERIAL_TRIGGER_OBSERVED", "TRUSTED", "HEALTHY"].includes(normalized)) return "positive";
  if (["LIMITED", "CONDITIONAL", "PARTIAL", "WATCH", "REVALIDATION_REQUIRED", "STALE", "INSUFFICIENT_HISTORY", "NO_PRIOR_STATE", "NO_PRIOR_GOVERNED_TRUST_STATE", "DEVELOPING", "CURRENT_DEVELOPING", "CURRENT_LIMITED", "LIMITED_OR_CONDITIONAL", "REVIEW_RECOMMENDED"].includes(normalized)) return "caution";
  if (["BLOCKED", "INSUFFICIENT", "UNAVAILABLE", "UNKNOWN", "NOT_ESTABLISHED", "NOT_MATERIALIZED", "MISSING", "PROJECTION_ERROR", "UNRESOLVED"].includes(normalized)) return "negative";
  return "neutral";
}

export function statusClass(value: unknown): string {
  switch (stateTone(value)) {
    case "positive": return "border-emerald-200 bg-emerald-50 text-emerald-900";
    case "caution": return "border-amber-200 bg-amber-50 text-amber-950";
    case "negative": return "border-rose-200 bg-rose-50 text-rose-950";
    default: return "border-slate-200 bg-slate-50 text-slate-700";
  }
}

export function summarizeCount(value: unknown, fallback = "0"): string {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return fallback;
  return Math.trunc(numeric).toLocaleString("en-US").replace(/,/g, " ");
}
