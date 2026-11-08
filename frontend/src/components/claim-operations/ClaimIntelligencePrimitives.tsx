"use client";

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Badge, Metric, MiniTag } from "./ClaimOperationsShell";
import type { RelationshipGraphEdge, RelationshipGraphNode, RelationshipGraphRecord, TimelineEventRecord } from "./claimEvidenceIntelligenceContracts";
import { canonicalizeGraphNodeInventory } from "./relationshipGraphIdentity";
import { buildTimelineEntryRenderIdentities } from "./timelineEntryIdentity";
import { buildTimelineWindow, classifyTimelineItem, countTimelinePeriodRelations, type TimelineWindow } from "./timelineTemporalWindow";

function humanize(value: unknown): string {
  return String(value ?? "")
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function formatUiDateTime(value: string, workspaceTimezone?: string, suppliedQuality?: string): string {
  const trimmed = value.trim();
  if (!trimmed) return value;
  const quality = String(suppliedQuality ?? "").toUpperCase();
  const displayZone = workspaceTimezone?.trim() || "Africa/Dar_es_Salaam";
  const dateOnly = trimmed.match(/^(\d{4}-\d{2}-\d{2})$/);
  if (dateOnly || quality === "DATE_ONLY_NO_INSTANT") {
    const datePart = dateOnly?.[1] ?? trimmed.slice(0, 10);
    const date = new Date(`${datePart}T00:00:00Z`);
    if (!Number.isNaN(date.getTime())) {
      return `${new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", day: "2-digit", month: "short", year: "numeric" }).format(date)} · date only`;
    }
  }

  const formatInstant = (instant: Date): string => {
    const formatted = new Intl.DateTimeFormat("en-GB", {
      timeZone: displayZone, day: "2-digit", month: "short", year: "numeric",
      hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
    }).format(instant);
    const offsetLabel = new Intl.DateTimeFormat("en-GB", {
      timeZone: displayZone, timeZoneName: "longOffset",
    }).formatToParts(instant).find((part) => part.type === "timeZoneName")?.value ?? "GMT";
    const offset = offsetLabel === "GMT" || offsetLabel === "GMT+00:00" || offsetLabel === "GMT-00:00"
      ? "UTC+00:00" : offsetLabel.replace(/^GMT/, "UTC");
    const zoneKey = displayZone.toLowerCase();
    const zoneLabel = ["africa/dar_es_salaam", "africa/nairobi", "africa/kampala"].includes(zoneKey)
      ? "EAT" : offset === "UTC+00:00" ? "UTC" : displayZone;
    return `${formatted} ${zoneLabel} (${offset})`;
  };

  const unknownTimezone = quality === "TIMEZONE_NOT_PROVIDED_BY_SOURCE";
  // Some older projection values are human-formatted strings such as
  // "21 Oct 2026, 04:28:00 GMT+0 (UTC)" rather than ISO-8601. Parse only when
  // the source representation itself carries a recognizable timezone.
  const natural = trimmed.match(/^(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})(?:\s*[,·]\s*|\s+)(\d{1,2}):\s*(\d{2})(?::\s*(\d{2}))?(?:\s+(.+?))?$/);
  if (natural) {
    const months: Record<string, number> = {
      jan: 0, january: 0, feb: 1, february: 1, mar: 2, march: 2, apr: 3, april: 3,
      may: 4, jun: 5, june: 5, jul: 6, july: 6, aug: 7, august: 7,
      sep: 8, sept: 8, september: 8, oct: 9, october: 9, nov: 10, november: 10,
      dec: 11, december: 11,
    };
    const month = months[natural[2].toLowerCase()];
    if (month !== undefined) {
      const day = Number(natural[1]);
      const year = Number(natural[3]);
      const hour = Number(natural[4]);
      const minute = Number(natural[5]);
      const second = Number(natural[6] ?? 0);
      const zoneText = String(natural[7] ?? "").trim();
      let offsetMinutes: number | null = null;
      const gmt = zoneText.match(/\bGMT\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?\b/i);
      const utcOffset = zoneText.match(/\bUTC\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?\b/i);
      const numericOffset = zoneText.match(/(?:^|\s)([+-])(\d{2}):?(\d{2})(?:\s|$)/);
      if (/\bEAT\b/i.test(zoneText)) offsetMinutes = 180;
      else if (gmt || utcOffset) {
        const match = gmt ?? utcOffset!;
        const magnitude = Number(match[2]) * 60 + Number(match[3] ?? 0);
        offsetMinutes = (match[1] === "-" ? -1 : 1) * magnitude;
      } else if (numericOffset) {
        const magnitude = Number(numericOffset[2]) * 60 + Number(numericOffset[3]);
        offsetMinutes = (numericOffset[1] === "-" ? -1 : 1) * magnitude;
      } else if (/\b(?:UTC|GMT)\b/i.test(zoneText)) offsetMinutes = 0;

      const wallClock = `${String(day).padStart(2, "0")} ${natural[2]} ${year}, ${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}:${String(second).padStart(2, "0")}`;
      const wallClockUtc = new Date(Date.UTC(year, month, day, hour, minute, second));
      if (wallClockUtc.getUTCFullYear() !== year || wallClockUtc.getUTCMonth() !== month || wallClockUtc.getUTCDate() !== day
          || hour > 23 || minute > 59 || second > 59) return `${wallClock} · Invalid source timestamp; review required`;
      if (unknownTimezone || offsetMinutes === null) return `${wallClock} · Timezone not provided by source`;
      const instant = new Date(wallClockUtc.getTime() - offsetMinutes * 60_000);
      if (!Number.isNaN(instant.getTime())) {
        try { return formatInstant(instant); }
        catch { return `${wallClock} · configured workspace timezone unavailable`; }
      }
    }
  }

  // Normalize familiar explicit zone suffixes only. An unqualified timestamp
  // remains unqualified instead of being silently interpreted as UTC or EAT.
  if (!/^\d{4}-\d{2}-\d{2}(?:$|[T\s])/.test(trimmed)) return humanize(trimmed);
  const normalized = trimmed
    .replace(/\s+\((?:UTC|GMT(?:\s*[+-]\s*\d{1,2}(?::?\d{2})?)?)\)$/i, "")
    .replace(/\s+EAT$/i, "+03:00")
    .replace(/\s+UTC$/i, "+00:00")
    .replace(/\s+GMT\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?$/i, (_m, sign: string, hour: string, minute: string | undefined) =>
      `${sign}${hour.padStart(2, "0")}:${(minute ?? "00").padStart(2, "0")}`);
  const hasExplicitTimezone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(normalized);
  if (!hasExplicitTimezone || unknownTimezone) {
    return `${normalized.replace("T", " ").replace(/\s+/g, " ")} · Timezone not provided by source`;
  }
  const parsed = new Date(normalized);
  if (Number.isNaN(parsed.getTime())) return humanize(trimmed);
  try { return formatInstant(parsed); }
  catch {
    const utc = new Intl.DateTimeFormat("en-GB", {
      timeZone: "UTC", day: "2-digit", month: "short", year: "numeric",
      hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
    }).format(parsed);
    return `${utc} UTC (UTC+00:00) · configured workspace timezone unavailable`;
  }
}

function relationshipTypeLabel(value: unknown): string {
  const key = String(value ?? "RELATED_TO").toUpperCase();
  const labels: Record<string, string> = {
    HAS_EFFECTIVE_QUESTION: "Defines the decision question",
    ASSESSES_REQUIREMENT: "Evaluates a requirement",
    HAS_FINDING: "Includes a finding",
    EVIDENCE_BASIS_FOR: "Evidence basis for finding",
    REPORTS_METRIC: "Registry record reports a metric",
    DERIVED_FROM: "Derives from stated input",
    OBSERVED_AT: "Associated with a time point",
    OBSERVED_AS: "Represented as a timeline event",
    DEPENDS_ON: "Depends on another item",
    MATERIALIZED_AS: "Materialized as this snapshot",
    REFERENCES_REGISTRY_OBJECT: "References a Registry record",
    RELATED_TO: "Related under the stated basis",
    TRIGGERS_REVALIDATION: "Triggers reassessment",
    CORROBORATES: "Corroborates a proposition",
    CONTRADICTS: "Contradicts a proposition",
    SUPPORTS: "Supports a proposition",
    MAPS_TO: "Mapped to a requirement",
    SUPERSEDES: "Supersedes an earlier record",
    VERIFIES: "Verification applies to this subject",
  };
  return labels[key] ?? labelize(key.replace(/[-_]+/g, " "));
}

function relationshipMeaning(edge: Record<string, unknown>): string {
  const type = String(edge.relationship_type ?? "RELATED_TO").toUpperCase();
  const status = String(edge.status ?? "").toUpperCase();
  if (status.includes("UNRESOLVED") || status.includes("CANDIDATE")) {
    return "A possible relationship was identified, but the exact object-level lineage has not been established. Do not treat this edge as verified support.";
  }
  if (status.includes("CONFLICT")) {
    return "The supplied relationship declarations or evidence are in conflict. Resolve the discrepancy before relying on this dependency.";
  }
  const meanings: Record<string, string> = {
    HAS_EFFECTIVE_QUESTION: "This is the governed question used to frame the assessment. It is structural context, not evidence that the claim is true.",
    ASSESSES_REQUIREMENT: "The claim profile evaluates this requirement. The link does not establish that the requirement is satisfied.",
    HAS_FINDING: "This finding is included in the materialized assessment. Inspect its evidence basis and limitations before relying on it.",
    EVIDENCE_BASIS_FOR: "The source is declared as an evidence basis for the target proposition. Confirm exact Registry references, eligibility and relevant period before treating the proposition as sufficiently supported.",
    REPORTS_METRIC: "The linked Registry record reports this metric. A reported value remains source-reported unless the corresponding verification state says otherwise.",
    DERIVED_FROM: "The source item is declared to be derived from the target input or inputs. The direction points from the reported result to its stated basis; this does not independently validate the inputs or method.",
    OBSERVED_AT: "The item is associated with an explicit time point. Temporal association alone does not establish causation.",
    OBSERVED_AS: "The source record is represented as a timeline observation. The projection preserves chronology; it does not infer that one event caused another.",
    DEPENDS_ON: "The downstream item explicitly depends on the upstream item under the declared relationship. Review the basis and state to determine whether that dependency is established.",
    MATERIALIZED_AS: "This link identifies the materialized assessment snapshot used by the projection. It is snapshot lineage, not evidence for a factual claim.",
    REFERENCES_REGISTRY_OBJECT: "The relationship associates a reference with a Registry object. Inspect the resolution state and exact object ID before relying on it.",
    RELATED_TO: "The objects are associated under the supplied basis. No stronger support, contradiction or causal meaning is inferred from this generic relationship.",
    TRIGGERS_REVALIDATION: "The source event or condition is declared to trigger reassessment of the target. Confirm whether this is a configured rule or an observed event.",
    CORROBORATES: "The source is presented as additional support for the target proposition. Source independence and the actual corroborating content still require review.",
    CONTRADICTS: "The source is presented as conflicting with the target proposition. Review its scope, period and source reliability before resolving the conflict.",
    SUPPORTS: "The source is declared to support the target proposition. Review the exact evidence, method and limitations before treating support as sufficient.",
    MAPS_TO: "The object is associated with a mapped requirement. Mapping establishes alignment, not evidential sufficiency.",
    SUPERSEDES: "The source is declared to replace an earlier record under an explicit rule. Verify temporal validity and supersession policy.",
    VERIFIES: "The source represents a verification result for the target subject or assertion. The verification scope and method bound the conclusion.",
  };
  return meanings[type] ?? "No relationship-specific explanation was supplied. Review the endpoints and technical basis; no stronger meaning is inferred.";
}

function nodeTypeLabel(value: unknown): string {
  const type = String(value ?? "OBJECT").toUpperCase();
  const labels: Record<string, string> = {
    CLAIM: "Claim", DECISION_QUESTION: "Decision question", ASSESSMENT_SNAPSHOT: "Assessment snapshot",
    REQUIREMENT: "Requirement", DECISION_DIMENSION: "Decision dimension", KEY_FINDING: "Key finding",
    SUPPORTING_FINDING: "Supporting finding", LIMITATION: "Limitation", OBSERVED_CONTROL: "Observed control",
    OBSERVED_RISK: "Observed risk", REVALIDATION_TRIGGER: "Revalidation trigger", REGISTRY_EVIDENCE: "Registry evidence",
    TIMELINE_EVENT: "Timeline event", SOURCE_METRIC: "Source metric", ANALYTICAL_METRIC: "Analytical result",
    ENTITY_OR_RELATIONSHIP_ENDPOINT: "Entity or relationship", UNRESOLVED_RELATIONSHIP_ENDPOINT: "Unresolved reference",
  };
  return labels[type] ?? labelize(type.replace(/[-_]+/g, " "));
}

function sameTimestampBoundary(leftValue: unknown, rightValue: unknown): boolean {
  const left = String(leftValue ?? "").trim();
  const right = String(rightValue ?? "").trim();
  if (!left || !right) return false;
  if (left === right) return true;
  // Only compare normalized instants when both strings carry a trustworthy zone.
  const carriesZone = (value: string) => /(?:Z|[+-]\d{2}:?\d{2}|\b(?:UTC|GMT|EAT)\b)/i.test(value);
  if (!carriesZone(left) || !carriesZone(right)) return false;
  const leftInstant = Date.parse(left);
  const rightInstant = Date.parse(right);
  return Number.isFinite(leftInstant) && Number.isFinite(rightInstant) && leftInstant === rightInstant;
}

function displayText(value: unknown): string {
  if (value == null) return "Not supplied";
  if (Array.isArray(value)) {
    return value.map((item) => displayText(item)).filter(Boolean).join(" · ");
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>).slice(0, 12);
    return entries
      .map(([key, item]) => `${labelize(key)}: ${displayText(item)}`)
      .join(" · ");
  }
  if (typeof value !== "string") return String(value);

  let text = value.replace(/\s+/g, " ").trim();
  if (!text) return "Not supplied";

  const observationMatches = Array.from(text.matchAll(/(?:timestamp|Timestamp)\s*[:=]\s*["']?([0-9]{4}-[0-9]{2}-[0-9]{2}(?:T|\s+)[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:Z|[+-]\d{2}:\d{2})?(?:\s+(?:GMT[+-]\d{1,2}|EAT))?)["']?[\s,;·\-]+(?:value|Value)\s*[:=]\s*["']?(-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)["']?/g));
  if (observationMatches.length >= 2) {
    const first = observationMatches[0];
    const last = observationMatches[observationMatches.length - 1];
    return normalizeNarrativeCasing(`${observationMatches.length} observations · first ${formatUiDateTime(String(first[1]))} = ${humanize(first[2])} · latest ${formatUiDateTime(String(last[1]))} = ${humanize(last[2])}`);
  }

  const pairMatches = Array.from(text.matchAll(/(?:^|[,;]\s*)["']?([A-Za-z][A-Za-z0-9_ -]*)["']?\s*:\s*(?:(['"])(.*?)\2|([^,;}]+))/g));
  if (pairMatches.length >= 2 && text.includes(":")) {
    text = pairMatches
      .map((match) => `${labelize(match[1].trim())}: ${displayText((match[3] ?? match[4] ?? "").trim())}`)
      .join(" · ");
  } else {
    const zoneSuffix = String.raw`(?:\s+(?:GMT\s*[+-]\s*\d{1,2}(?::?\d{2})?|UTC(?:[+-]\d{2}:?\d{2})?|EAT)(?:\s+\([^)]*\))?)?`;
    const naturalTimestampPattern = new RegExp(String.raw`\b\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}(?:,|·)?\s+\d{1,2}:\d{2}(?::\d{2})?${zoneSuffix}`, "gi");
    const isoTimestampPattern = new RegExp(String.raw`\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?${zoneSuffix}(?=$|[\s,;.)])`, "g");
    text = text
      .replace(naturalTimestampPattern, (match) => formatUiDateTime(match))
      .replace(isoTimestampPattern, (match) => formatUiDateTime(match))
      .replace(/\b\d{4}-\d{2}-\d{2}\b/g, (match) => formatUiDateTime(match))
      .replace(/[{}\[\]]/g, "")

      .replace(/\b([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\b/gi, (match) => labelize(match));
  }

  // Point observations are sometimes serialized as identical interval bounds.
  // Present a point as one observation instant rather than a zero-length period.
  // Convert machine-like labels embedded in prose (for example, meridian-crown-identity-api)
  // to readable names. Canonical IDs containing digits/hashes do not match this pattern.
  text = text
    .replace(/\b([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\b/gi, (match) => labelize(match))
    .replace(/\b([a-z][a-z0-9]*(?:-[a-z][a-z0-9]*){2,})\b/gi, (match) => labelize(match));
  const pointTimestamp = String.raw`\d{1,2} [A-Za-z]{3} \d{4}[,·] \d{2}:\d{2}:\d{2} [A-Z]{2,5} \(UTC[+-]\d{2}:\d{2}\)`;
  const repeatedPointInterval = new RegExp(`\\((${pointTimestamp})\\s+to\\s+\\1\\)`, "g");
  text = text.replace(repeatedPointInterval, (_match, instant: string) => `at ${instant}`);
  return normalizeNarrativeCasing(text.replace(/\s{2,}/g, " ").trim());
}

const DISPLAY_ACRONYMS: Record<string, string> = {
  api: "API", id: "ID", ids: "IDs", ttl: "TTL", tvs: "TVS", tps: "TPS", das: "DAS",
  iec: "IEC", utc: "UTC", eat: "EAT", pdf: "PDF", mt4: "MT4", mt5: "MT5", ibkr: "IBKR",
  csv: "CSV", json: "JSON", sha: "SHA", ucs: "UCS", sql: "SQL", jwt: "JWT", http: "HTTP",
};

function stripImplementationVersionFromProse(value: string): string {
  // Remove implementation labels from user-facing prose, while preserving version
  // tokens embedded inside stable references such as CLAIM:50:V1:QUESTION or snapshot IDs.
  return value
    .replace(/(^|[\s(])(?:v|version)[ _-]*[12](?=$|[\s).,;])/gi, "$1")
    .replace(/\s{2,}/g, " ")
    .trim();
}

function assessmentNarrative(value: unknown): string {
  const rendered = displayText(value);
  if (!rendered || ["Not supplied", "None supplied", "No details supplied", "Not established"].includes(rendered)) return rendered || "Not supplied";
  let text = rendered.toLocaleLowerCase();
  // Restore common institutional acronyms and known source-name capitalization after sentence-casing generated prose.
  const acronyms: Record<string, string> = {
    ttl: "TTL", tvs: "TVS", tps: "TPS", das: "DAS", api: "API", utc: "UTC", eat: "EAT",
    iec: "IEC", ibkr: "IBKR", pdf: "PDF", mt4: "MT4", mt5: "MT5", id: "ID", ids: "IDs",
    ucs: "UCS", json: "JSON", sql: "SQL", jwt: "JWT", http: "HTTP",
  };
  text = text.replace(/\b(ttl|tvs|tps|das|api|utc|eat|iec|ibkr|pdf|mt4|mt5|ids?|ucs|json|sql|jwt|http)\b/gi, (token) => acronyms[token.toLowerCase()] ?? token);
  text = text.replace(/\bmeridian crown\b/gi, "Meridian Crown").replace(/\bregistry\b/gi, "Registry");
  text = text.replace(/(^|[.!?]\s+)([a-z])/g, (_match, separator: string, initial: string) => `${separator}${initial.toUpperCase()}`);
  return text;
}

function assessmentFieldLabel(value: unknown): string {
  let label = stripImplementationVersionFromProse(String(value ?? "").replace(/[-_]+/g, " ").replace(/\s+/g, " ").trim()).toLocaleLowerCase();
  if (!label) return "Details";
  const acronyms: Record<string, string> = { ttl: "TTL", tvs: "TVS", tps: "TPS", das: "DAS", api: "API", utc: "UTC", eat: "EAT", iec: "IEC", id: "ID", ids: "IDs" };
  label = label.replace(/\b(ttl|tvs|tps|das|api|utc|eat|iec|ids?)\b/gi, (token) => acronyms[token.toLowerCase()] ?? token);
  return label.charAt(0).toUpperCase() + label.slice(1);
}

function labelize(value: unknown): string {
  const normalized = stripImplementationVersionFromProse(humanize(value).replace(/[-_]+/g, " ").toLowerCase().trim());
  return normalized.replace(/\b[a-z0-9]+(?:'[a-z]+)?\b/g, (token) =>
    DISPLAY_ACRONYMS[token] ?? `${token.charAt(0).toUpperCase()}${token.slice(1)}`,
  );
}

function normalizeNarrativeCasing(value: string): string {
  const normalizedStateKey = value.trim().replace(/[\s-]+/g, "_").toUpperCase();
  const directStateLabels: Record<string, string> = {
    EXPECTED_AND_ACQUIRED: "Expected evidence acquired",
    EXPECTED_BUT_NOT_ACQUIRED: "Expected evidence not acquired",
    EXPECTED_NOT_REPRESENTED: "Expected evidence not represented · acquisition status unknown",
    NOT_OBSERVED_IN_SUPPLIED_TEMPORAL_EVENT_SET: "No matching event in the supplied temporal set",
    CONFIGURED_NOT_OBSERVED: "Configured · no event observed",
    PROFILE_ALIGNMENT_REQUIRED: "Profile alignment required",
    PROVISIONAL_PROFILE_ALIGNMENT_REQUIRED: "Provisional · profile alignment required",
    SOURCE_REPORTED_NOT_INDEPENDENTLY_VERIFIED: "Source-reported · independent verification pending",
    NOT_LINKED: "Not linked to a decision dimension",
    NOT_EVALUATED: "Not evaluated",
    NOT_SUPPORTED: "Not supported",
    NOT_DETERMINED: "Not determined",
    OUT_OF_SCOPE: "Out of scope",
  };
  if (directStateLabels[normalizedStateKey]) return directStateLabels[normalizedStateKey];
  let text = value.replace(/\b[A-Z][A-Z0-9]*(?:[ _-]+[A-Z][A-Z0-9]*)+\b/g, (phrase) => labelize(phrase));
  const statusWords: Record<string, string> = {
    LIMITED: "limited", CONTEXTUAL: "contextual", UNKNOWN: "unknown", SUPPORTED: "supported",
    CONFLICTED: "conflicted", UNVERIFIED: "unverified", ELIGIBLE: "eligible", EXCLUDED: "excluded",
    NOT_SUPPORTED: "not supported", NOT_OBSERVED: "not observed", NOT_LINKED: "not linked",
    NOT_EVALUATED: "not evaluated", NOT_ESTABLISHED: "not established", NOT_SUPPLIED: "not supplied",
    EXPECTED: "expected", ACQUIRED: "acquired", PROVISIONAL: "provisional", TRIGGERED: "triggered",
    CONFIGURED: "configured", OUT_OF_SCOPE: "out of scope", NOT_DETERMINED: "not determined",
  };
  for (const [raw, friendly] of Object.entries(statusWords)) {
    const expression = new RegExp(`\\b${raw}\\b`, "gi");
    text = text.replace(expression, friendly);
  }
  return stripImplementationVersionFromProse(text);
}

function displayList(value: unknown): string[] {
  return Array.isArray(value) ? value.map((item) => typeof item === "string" ? displayText(item) : humanize(item)).filter(Boolean) : [];
}

function technicalValue(label: string, value: unknown): string {
  if (value == null || String(value).trim() === "") return "Not supplied";
  const normalizedLabel = humanize(label).toLowerCase();
  if (normalizedLabel.includes("at") || normalizedLabel.includes("timestamp") || normalizedLabel.includes("effective")) {
    const raw = String(value);
    if (/^\d{4}-\d{2}-\d{2}/.test(raw) || /^\d{10,13}$/.test(raw)) {
      return formatUiDateTime(raw);
    }
  }
  return displayText(value);
}

function graphEndpointFacts(node: RelationshipGraphNode | undefined, displayTimezone?: string): string[] {
  if (!node) return [];
  const rawDetail = node.detail && typeof node.detail === "object" ? node.detail as Record<string, unknown> : {};
  const facts: string[] = [];
  const source = rawDetail.source_system_id ?? rawDetail.source_adapter_family;
  if (source) facts.push(`Source: ${labelize(source)}`);
  if (node.node_type === "SOURCE_METRIC") {
    if (rawDetail.value_disclosed === true && rawDetail.source_reported_value != null) {
      const unit = rawDetail.source_reported_unit ?? rawDetail.source_reported_currency ?? "";
      facts.push(`Source-reported value: ${String(rawDetail.source_reported_value)}${unit ? ` ${String(unit)}` : ""}`);
    } else if (rawDetail.value_disclosed === false) {
      facts.push("Value not disclosed by the metric source");
    }
    if (rawDetail.period_start || rawDetail.period_end) {
      const start = rawDetail.period_start ? formatUiDateTime(String(rawDetail.period_start), displayTimezone) : "Start not supplied";
      const end = rawDetail.period_end ? formatUiDateTime(String(rawDetail.period_end), displayTimezone) : "End not supplied";
      facts.push(`Reporting period: ${start} – ${end}`);
    }
    if (rawDetail.metric_definition_id) facts.push(`Metric definition: ${String(rawDetail.metric_definition_id)}`);
    if (rawDetail.methodology_name) facts.push(`Method: ${labelize(rawDetail.methodology_name)}${rawDetail.methodology_version ? ` · ${String(rawDetail.methodology_version)}` : ""}`);
    if (rawDetail.scope_status) facts.push(`Scope state: ${friendlyEvidenceStatus(rawDetail.scope_status)}`);
    if (rawDetail.source_reported_not_independently_verified === true) facts.push("Source-reported · independent verification not established");
  } else {
    if (rawDetail.evidence_type) facts.push(`Evidence class: ${labelize(String(rawDetail.evidence_type).replace(/[-_]+/g, " "))}`);
    const eventTime = rawDetail.source_event_time ?? rawDetail.event_time ?? rawDetail.observed_at ?? rawDetail.reported_at;
    if (eventTime) facts.push(`Time: ${formatUiDateTime(String(eventTime), displayTimezone, String(rawDetail.timezone_state ?? ""))}`);
    const periodStart = rawDetail.period_start ?? rawDetail.evidence_period_start;
    const periodEnd = rawDetail.period_end ?? rawDetail.evidence_period_end;
    if (periodStart || periodEnd) facts.push(`Evidence period: ${periodStart ? formatUiDateTime(String(periodStart), displayTimezone) : "Start not supplied"} – ${periodEnd ? formatUiDateTime(String(periodEnd), displayTimezone) : "End not supplied"}`);
  }
  return facts;
}

export function InstitutionalMetricCard({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return <Metric label={label} value={value} detail={detail} />;
}

const TECHNICAL_DETAIL_KEY = /(?:^|_)(?:question_refs?|effective_question_ref|claim_ref(?:erence)?|claim_id|composite_snapshot_id|snapshot_context|snapshot_id|registry_object_ids?|matched_registry_object_ids|provided_reference_tokens|source_node_id|target_node_id|edge_id|node_id|(?:contract|schema|profile|methodology|mapping|engine)_version|version_number)(?:_|$)/i;

function StructuredDetailValue({ value, depth = 0, showTechnical = false, assessmentMode = false }: { value: unknown; depth?: number; showTechnical?: boolean; assessmentMode?: boolean }) {
  if (Array.isArray(value)) {
    if (!value.length) return <span className="text-sm text-slate-500">None supplied</span>;
    return <div className={`space-y-1 ${depth > 0 ? "mt-1" : ""}`}>
      {value.map((item, index) => (
        <div key={`${index}-${typeof item === "string" ? item : "entry"}`} className="min-w-0 rounded-md border border-slate-200 bg-white px-2.5 py-2">
          <StructuredDetailValue value={item} depth={depth + 1} showTechnical={showTechnical} assessmentMode={assessmentMode} />
        </div>
      ))}
    </div>;
  }
  if (value && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    if (!entries.length) return <span className="text-sm text-slate-500">No details supplied</span>;
    const visibleEntries = showTechnical ? entries : entries.filter(([key]) => !TECHNICAL_DETAIL_KEY.test(key));
    const technicalEntries = showTechnical ? [] : entries.filter(([key]) => TECHNICAL_DETAIL_KEY.test(key));
    return <div className="min-w-0">
      {visibleEntries.length ? <dl className="min-w-0 divide-y divide-slate-100">
        {visibleEntries.map(([key, item]) => (
          <div key={key} className="grid min-w-0 gap-1 py-2 sm:grid-cols-[minmax(8rem,0.42fr)_minmax(0,1fr)] sm:gap-3">
            <dt className="break-words text-xs font-semibold text-slate-600">{assessmentMode ? assessmentFieldLabel(key) : labelize(key)}</dt>
            <dd className="min-w-0 break-words text-sm leading-5 text-slate-800"><StructuredDetailValue value={item} depth={depth + 1} showTechnical={showTechnical} assessmentMode={assessmentMode} /></dd>
          </div>
        ))}
      </dl> : <span className="text-sm text-slate-500">No narrative fields supplied.</span>}
      {technicalEntries.length ? <details className="mt-2 rounded-md border border-slate-200 bg-slate-50">
        <summary className="cursor-pointer px-2.5 py-2 text-xs font-semibold text-slate-600">Technical references ({technicalEntries.length})</summary>
        <div className="border-t border-slate-200 px-3 py-2"><dl className="divide-y divide-slate-200">
          {technicalEntries.map(([key, item]) => <div key={key} className="grid gap-1 py-2 sm:grid-cols-[minmax(8rem,0.42fr)_minmax(0,1fr)] sm:gap-3"><dt className="break-words text-xs font-semibold text-slate-600">{labelize(key)}</dt><dd className="min-w-0 break-words text-xs leading-5 text-slate-700"><StructuredDetailValue value={item} depth={depth + 1} showTechnical /></dd></div>)}
        </dl></div>
      </details> : null}
    </div>;
  }
  return <span className="break-words">{assessmentMode && !showTechnical ? assessmentNarrative(value) : displayText(value)}</span>;
}

function RequirementDispositionsPanel({
  value,
  requirementLabels,
  formatStatus,
}: {
  value: unknown;
  requirementLabels: Record<string, string>;
  formatStatus: (candidate: unknown) => string;
}) {
  const rows = Array.isArray(value)
    ? value.filter((entry): entry is Record<string, unknown> => Boolean(entry && typeof entry === "object"))
    : [];
  const asStrings = (candidate: unknown): string[] => Array.isArray(candidate)
    ? Array.from(new Set(candidate.map((item) => String(item ?? "").trim()).filter(Boolean)))
    : typeof candidate === "string" && candidate.trim() ? [candidate.trim()] : [];
  const titleCase = (candidate: unknown) => labelize(String(candidate ?? "Not supplied").replace(/[-_]+/g, " "));
  const classList = (label: string, items: string[], tone: "neutral" | "info" | "warning" | "success" = "neutral") => (
    <div className="min-w-0">
      <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</div>
      {items.length ? <div className="flex min-w-0 flex-wrap gap-1.5">
        {items.map((item) => <span key={`${label}-${item}`} className={`max-w-full rounded-md border px-2 py-1 text-xs leading-5 break-words ${tone === "warning" ? "border-amber-200 bg-amber-50 text-amber-900" : tone === "success" ? "border-emerald-200 bg-emerald-50 text-emerald-900" : tone === "info" ? "border-blue-200 bg-blue-50 text-blue-900" : "border-slate-200 bg-slate-50 text-slate-700"}`}>{titleCase(item)}</span>)}
      </div> : <p className="text-xs leading-5 text-slate-500">No classes listed in this disposition.</p>}
    </div>
  );

  if (!rows.length) return <p className="text-sm text-slate-500">No requirement-level dispositions were supplied.</p>;
  return <div className="space-y-3" data-testid="requirement-dispositions-panel">
    <div className="rounded-lg border border-blue-100 bg-blue-50/60 px-3 py-2 text-xs leading-5 text-blue-950">
      These are requirement-level evidence-class dispositions. They show class representation, eligibility and mapping state; class counts are not an evidence-sufficiency score and do not prove authenticity or truth.
    </div>
    <div className="grid gap-3 xl:grid-cols-2">
      {rows.map((row, index) => {
        const requirementId = String(row.requirement_id ?? `REQUIREMENT_${index + 1}`);
        const disposition = row.disposition && typeof row.disposition === "object"
          ? row.disposition as Record<string, unknown> : {};
        const expected = asStrings(disposition.expected_classes);
        const observed = asStrings(disposition.observed_classes);
        const eligible = asStrings(disposition.eligible_classes);
        const notRepresented = asStrings(disposition.not_represented_classes);
        const notEligible = asStrings(disposition.observed_not_eligible_classes);
        const unknown = asStrings(disposition.eligibility_unknown_classes);
        const conflicted = asStrings(disposition.conflicted_classes);
        const stale = asStrings(disposition.stale_classes);
        const insufficient = asStrings(disposition.insufficient_classes);
        const mappingState = disposition.mapping_state ?? "NOT_EXPOSED_BY_CURRENT_PROJECTION";
        const eligibilityState = disposition.eligibility_state ?? "NOT_ESTABLISHED";
        const acquisitionState = disposition.acquisition_state ?? "NOT_EXPOSED_BY_CURRENT_PROJECTION";
        const populationIsSufficiency = disposition.population_counts_are_sufficiency === true;
        return <article key={`${requirementId}-${index}`} className="min-w-0 rounded-xl border border-slate-200 bg-white p-3" data-requirement-id={requirementId}>
          <div className="flex min-w-0 flex-wrap items-start justify-between gap-2 border-b border-slate-100 pb-2">
            <div className="min-w-0">
              <h6 className="break-words text-sm font-semibold text-slate-900">{requirementLabels[requirementId] ?? titleCase(requirementId)}</h6>
              <p className="mt-0.5 break-all text-[11px] text-slate-500">{requirementId}</p>
            </div>
            <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-semibold text-slate-700">Contract {String(disposition.contract_version ?? "version not supplied")}</span>
          </div>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            {classList("Expected classes", expected, "info")}
            {classList("Observed classes", observed, observed.length ? "success" : "neutral")}
            {classList("Eligible classes", eligible, eligible.length ? "success" : "neutral")}
            {classList("Not represented", notRepresented, notRepresented.length ? "warning" : "neutral")}
            {classList("Observed but not eligible", notEligible, notEligible.length ? "warning" : "neutral")}
            {classList("Eligibility unknown", unknown, unknown.length ? "warning" : "neutral")}
            {classList("Conflicted classes", conflicted, conflicted.length ? "warning" : "neutral")}
            {classList("Stale or superseded", stale, stale.length ? "warning" : "neutral")}
            {classList("Insufficient classes", insufficient, insufficient.length ? "warning" : "neutral")}
          </div>
          <dl className="mt-3 grid gap-x-4 divide-y divide-slate-100 border-t border-slate-100 md:grid-cols-2 md:divide-y-0">
            {[['Mapping state', mappingState], ['Eligibility state', formatStatus(eligibilityState)], ['Acquisition state', formatStatus(acquisitionState)], ['Source basis', disposition.source_basis ?? "Not supplied"]].map(([label, item]) => (
              <div key={String(label)} className="grid min-w-0 gap-1 border-b border-slate-100 py-2 sm:grid-cols-[minmax(6.5rem,0.36fr)_minmax(0,1fr)]">
                <dt className="break-words text-xs font-semibold text-slate-600">{String(label)}</dt>
                <dd className="min-w-0 break-words text-xs leading-5 text-slate-800">{String(item ?? "Not supplied").replace(/_/g, " ")}</dd>
              </div>
            ))}
          </dl>
          <div className={`mt-3 rounded-lg border px-3 py-2 text-xs leading-5 ${populationIsSufficiency ? "border-amber-200 bg-amber-50 text-amber-950" : "border-slate-200 bg-slate-50 text-slate-700"}`}>
            <span className="font-semibold">Population counts are sufficiency: </span>{populationIsSufficiency ? "The upstream contract explicitly marks counts as a sufficiency measure." : "No. Population and class counts describe representation only; they are not an evidence-sufficiency score."}
          </div>
        </article>;
      })}
    </div>
  </div>;
}

export function TechnicalIdentifier({ label, value }: { label: string; value: unknown }) {
  const structured = value != null && typeof value === "object";
  const text = technicalValue(label, value);
  return (
    <div className="min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-slate-50 p-3">
      <div className="break-words text-xs font-semibold text-slate-600">{labelize(label)}</div>
      <div className="mt-2 min-w-0 break-words text-sm leading-5 text-slate-800">
        {structured ? <div className="max-h-64 overflow-y-auto overscroll-contain"><StructuredDetailValue value={value} showTechnical /></div> : text}
      </div>
    </div>
  );
}

export function FindingRecordCard({ record, index }: { record: Record<string, unknown>; index: number }) {
  const materiality = humanize(record.materiality ?? "NOT_STATED").toUpperCase();
  const tone = materiality === "HIGH" || materiality === "CRITICAL" ? "warning" : "neutral";
  const title = humanize(record.title ?? record.finding_type ?? "Finding");
  const findingLines = [
    ["Evidence Basis", record.evidence_basis],
    ["Analytical Basis", record.analytical_basis],
    ["Reasoning Basis", record.reasoning_basis],
    ["Verification Impact", record.verification_impact],
    ["Trust Impact", record.trust_impact],
    ["Revalidation Impact", record.revalidation_impact],
    ["Affected Metrics", displayList(record.affected_metrics).join(", ")],
    ["Affected Evidence", displayList(record.affected_evidence).join(", ")],
    ["Recommendation", record.recommendation],
  ].filter(([, value]) => value != null && String(value).trim() !== "") as Array<[string, unknown]>;
  const rawLineage = record.lineage && typeof record.lineage === "object"
    ? Object.entries(record.lineage as Record<string, unknown>)
    : [];
  const lineage = rawLineage.filter(([key]) => ![
    "version_number",
    "source_profile",
    "profile_version",
    "contract_version",
    "engine_version",
  ].includes(key));

  return (
    <article className="min-w-0 px-4 py-4" data-finding-index={index}>
      <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 break-words text-sm font-semibold text-slate-900">{title}</div>
        <Badge value={materiality} tone={tone} />
      </div>
      {record.observation != null ? <div className="mt-2 break-words text-sm leading-6 text-slate-700">{displayText(record.observation)}</div> : null}
      {record.analytical_signal != null ? <div className="mt-2 break-words text-sm leading-6 text-slate-700"><span className="font-semibold">Analytical signal:</span> {displayText(record.analytical_signal)}</div> : null}
      {record.decision_dimension != null ? (
        <div className="mt-2 flex flex-wrap gap-2">
          <MiniTag value={`Decision dimension · ${displayText(record.decision_dimension)}`} tone="info" />
        </div>
      ) : null}
      {record.generated_at != null ? (
        <div className="mt-2 text-[11px] text-slate-500">Observed/generated · {displayText(record.generated_at)}</div>
      ) : null}
      {record.status != null || record.confidence != null ? (
        <div className="mt-2 flex flex-wrap gap-2">
          {record.status != null ? <MiniTag value={`Status · ${humanize(record.status)}`} tone="info" /> : null}
          {record.confidence != null ? <MiniTag value={`Confidence · ${humanize(record.confidence)}`} /> : null}
        </div>
      ) : null}

      {findingLines.length || lineage.length ? (
        <details className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3">
          <summary className="cursor-pointer break-words text-xs font-semibold text-slate-700">Inspect finding details</summary>
          <div className="mt-3 grid gap-2 md:grid-cols-2">
            {findingLines.map(([label, value]) => (
              <div key={label} className="min-w-0 overflow-hidden rounded-lg border border-slate-200 bg-white p-3">
                <div className="break-words text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">{label}</div>
                <div className="mt-1 break-words text-xs leading-5 text-slate-700">{displayText(value)}</div>
              </div>
            ))}
          </div>
          {lineage.length ? (
            <div className="mt-2 grid gap-2 md:grid-cols-2">
              {lineage.map(([key, value]) => <TechnicalIdentifier key={key} label={labelize(key)} value={value} />)}
            </div>
          ) : null}
        </details>
      ) : null}
    </article>
  );
}

export function RelationshipEdgeCard({ edge }: { edge: Record<string, unknown> }) {
  const stateRaw = String(edge.state ?? "NOT_STATED").toUpperCase();
  const state = humanize(stateRaw);
  const tone = ["SUPPORTED", "MATERIALIZED", "COMPUTED", "OBSERVED", "REQUIRED", "SUPPORTING"].includes(stateRaw) ? "success" : stateRaw.includes("LIMIT") || stateRaw === "INCONCLUSIVE" ? "warning" : "neutral";
  const source = humanize(edge.source ?? "CLAIM");
  const target = humanize(edge.target ?? "TARGET");
  const relationship = humanize(edge.relationship ?? "RELATED_TO");

  return (
    <details className="min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-slate-50 p-3">
      <summary className="cursor-pointer list-none">
        <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="break-words text-sm font-semibold text-slate-900">{source} <span className="text-slate-400">→</span> {target}</div>
            <div className="mt-1 break-words text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">{relationship}</div>
          </div>
          <Badge value={state} tone={tone} />
        </div>
      </summary>
      <div className="mt-3 grid gap-2 md:grid-cols-2">
        {edge.basis != null ? <TechnicalIdentifier label="Basis" value={edge.basis} /> : null}
        {edge.generated_at != null ? <TechnicalIdentifier label="Generated At" value={edge.generated_at} /> : null}
        {edge.claim_id != null ? <TechnicalIdentifier label="Claim" value={`#${edge.claim_id}`} /> : null}
        {edge.verification_basis != null ? <TechnicalIdentifier label="Verification Basis" value={Array.isArray(edge.verification_basis) ? edge.verification_basis.join(", ") : edge.verification_basis} /> : null}
      </div>
    </details>
  );
}

export function TrustContributionPanel({ value, children }: { value: Record<string, unknown>; children?: ReactNode }) {
  const drivers = displayList(value.drivers);
  return (
    <div className="min-w-0 overflow-hidden rounded-2xl border border-blue-200 bg-blue-50 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="break-words text-[11px] font-semibold uppercase tracking-[0.14em] text-blue-900">Bounded trust contribution</div>
        <Badge value={humanize(value.scope ?? "CLAIM LEVEL CONTRIBUTION")} tone="info" />
      </div>
      {value.interpretation ? <div className="mt-2 break-words text-sm leading-6 text-blue-950">{String(value.interpretation)}</div> : null}
      {drivers.length ? <div className="mt-3 flex flex-wrap gap-2">{drivers.map((driver) => <MiniTag key={driver} value={driver} tone="info" />)}</div> : null}
      {children}
    </div>
  );
}

export function PublicDisclosurePanel({ value }: { value: Record<string, unknown> }) {
  const blocked = displayList(value.blocked_fields);
  const conditions = displayList(value.blocking_conditions);
  const permitted = displayList(value.permitted_fields);
  return (
    <div className="min-w-0 overflow-hidden rounded-2xl border border-emerald-200 bg-emerald-50 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="break-words text-[11px] font-semibold uppercase tracking-[0.14em] text-emerald-900">Bounded public disclosure</div>
          <div className="mt-1 break-words text-sm leading-6 text-emerald-950">Public exposure remains bounded by lifecycle, visibility, disclosure class and current verification state.</div>
        </div>
        <Badge value={value.disclosure_eligible === true ? "ELIGIBLE" : "RESTRICTED"} tone={value.disclosure_eligible === true ? "success" : "warning"} />
      </div>
      <div className="mt-4 grid gap-3 md:grid-cols-3">
        {[
          ["Currentness", humanize(value.currentness ?? "NOT_ESTABLISHED")],
          ["Lifecycle Dependency", humanize(value.lifecycle_dependency ?? "NOT_SUPPLIED")],
          ["Posture", humanize(value.current_posture ?? value.materialization_status ?? "NOT_ESTABLISHED")],
        ].map(([label, item]) => (
          <div key={label} className="min-w-0 rounded-xl border border-emerald-200 bg-white p-4">
            <div className="break-words text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">{label}</div>
            <div className="mt-2 break-words text-base font-semibold leading-6 text-slate-950">{item}</div>
          </div>
        ))}
      </div>
      <div className="mt-4 grid min-w-0 gap-4 md:grid-cols-2 xl:grid-cols-3">
        <div className="min-w-0 rounded-xl border border-emerald-200 bg-white p-4">
          <div className="break-words text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Permitted</div>
          <div className="mt-2 flex min-w-0 flex-wrap gap-2">{permitted.length ? permitted.map((x) => <MiniTag key={x} value={x} tone="success" />) : <span className="text-xs text-slate-500">None supplied</span>}</div>
        </div>
        <div className="min-w-0 rounded-xl border border-emerald-200 bg-white p-4">
          <div className="break-words text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Blocked</div>
          <div className="mt-2 flex min-w-0 flex-wrap gap-2">{blocked.length ? blocked.map((x) => <MiniTag key={x} value={x} tone="warning" />) : <span className="text-xs text-slate-500">None supplied</span>}</div>
        </div>
        <div className="min-w-0 rounded-xl border border-emerald-200 bg-white p-4 md:col-span-2 xl:col-span-1">
          <div className="break-words text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Conditions</div>
          <div className="mt-2 space-y-2">{conditions.length ? conditions.map((x) => <div key={x} className="break-words rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-900">{x}</div>) : <span className="text-xs text-slate-500">No blocking condition supplied</span>}</div>
        </div>
      </div>
    </div>
  );
}

export function RevalidationPanel({ value }: { value: Record<string, unknown> }) {
  const triggers = displayList(value.revalidation_triggers);
  const suppliedImpact = value.revalidation_impact ?? value.revalidation_trigger;
  const impact = suppliedImpact != null && String(suppliedImpact).trim()
    ? humanize(suppliedImpact)
    : triggers.length
      ? "Revalidation impact is represented by the materialized triggers below."
      : "No revalidation impact supplied.";
  return (
    <div className="min-w-0 overflow-hidden rounded-2xl border border-amber-200 bg-amber-50 p-4">
      <div className="break-words text-[11px] font-semibold uppercase tracking-[0.14em] text-amber-900">Revalidation posture</div>
      <div className="mt-2 break-words text-sm leading-6 text-amber-950">{impact}</div>
      {triggers.length ? <div className="mt-3 flex flex-wrap gap-2">{triggers.map((x) => <MiniTag key={x} value={x} tone="warning" />)}</div> : null}
    </div>
  );
}


function friendlyEvidenceStatus(value: unknown): string {
  const key = String(value ?? "").trim().replace(/[\s-]+/g, "_").toUpperCase();
  const labels: Record<string, string> = {
    ELIGIBLE_REGISTRY_EVIDENCE: "Eligible source evidence",
    OBSERVED_TEMPORAL_TRUST_EVENT: "Observed temporal event",
    EVIDENCE_REFERENCE_UNRESOLVED: "Evidence reference unresolved",
    CONFIGURED_NOT_OBSERVED: "Configured · no event observed",
    TIMEZONE_NOT_PROVIDED_BY_SOURCE: "Timezone not provided by source",
    EXPLICIT_TIMEZONE: "Timezone specified by source",
    DATE_ONLY_NO_INSTANT: "Date only · no instant supplied",
    ELIGIBLE_IN_MATERIALIZED_SCOPE: "Eligible in this snapshot",
    OBJECT_LEVEL_EVIDENCE_LINKED_REQUIRES_SEMANTIC_REVIEW: "Evidence-linked · meaning review required",
    OBJECT_LEVEL_REFERENCE_MATCHED: "Exact evidence reference matched",
    EXACT_OBJECT_LINEAGE: "Exact object lineage",
    UNRESOLVED_CANDIDATE_NOT_ESTABLISHED: "Unresolved candidate · not established",
    DECLARED_CLAIM_CONTEXT: "Declared claim context",
    DECLARED_PROFILE_LINK: "Declared requirement link",
    EXPLICIT_REQUIREMENT_LINKAGE: "Explicit requirement link",
    SOURCE_REPORTED_NOT_INDEPENDENTLY_VERIFIED: "Source-reported · independent verification pending",
    SUPPORTED_WITH_LIMITATIONS: "Supported with limitations",
    PROVISIONAL_PROFILE_ALIGNMENT_REQUIRED: "Provisional · profile alignment required",
    PROFILE_ALIGNMENT_REQUIRED: "Profile alignment required",
    EXPECTED_BUT_NOT_ACQUIRED: "Expected evidence not acquired",
    EXPECTED_NOT_REPRESENTED: "Expected evidence not represented · acquisition status unknown",
    EXPECTED_AND_ACQUIRED: "Expected evidence acquired",
    NOT_OBSERVED_IN_SUPPLIED_TEMPORAL_EVENT_SET: "No matching event in the supplied temporal set",
    REQUIRES_PROFILE_ALIGNMENT: "Profile alignment required",
    NOT_LINKED: "Not linked to a decision dimension",
    NOT_SUPPORTED: "Not supported",
    NOT_EVALUATED: "Not evaluated",
    NOT_OBSERVED: "Not observed",
    MATERIALIZED: "Materialized",
  };
  return labels[key] ?? labelize(key || "NOT_DETERMINED");
}

function TimelineSection({
  items,
  summary,
  displayTimezone,
  declaredPeriod,
  requirementLabels,
  selectedRegistryObjectId,
  selectedTimelineEventId,
  onSelectRegistryObject,
  onSelectTimelineEvent,
  onSelectGraphNode,
}: {
  items: TimelineEventRecord[];
  summary: Record<string, unknown>;
  displayTimezone?: string;
  declaredPeriod?: Record<string, unknown>;
  requirementLabels: Record<string, string>;
  selectedRegistryObjectId: string | null;
  selectedTimelineEventId: string | null;
  onSelectRegistryObject: (value: string | null) => void;
  onSelectTimelineEvent: (value: string | null) => void;
  onSelectGraphNode: (value: string | null) => void;
}) {
  const [query, setQuery] = useState("");
  const [kindFilter, setKindFilter] = useState("ALL");
  const [stateFilter, setStateFilter] = useState("ALL");
  const [requirementFilter, setRequirementFilter] = useState("ALL");
  const [fromDateFilter, setFromDateFilter] = useState("");
  const [toDateFilter, setToDateFilter] = useState("");
  const [timelinePage, setTimelinePage] = useState(0);
  const [selectedTimelineEntryKey, setSelectedTimelineEntryKey] = useState<string | null>(null);
  const pageSize = 50;
  const timelineListRef = useRef<HTMLDivElement | null>(null);
  const hasCustomWindow = Boolean(fromDateFilter || toDateFilter);
  const timeZone = displayTimezone?.trim() || "Africa/Dar_es_Salaam";
  const timelineWindow = useMemo(
    () => buildTimelineWindow(declaredPeriod, fromDateFilter, toDateFilter, timeZone),
    [declaredPeriod, fromDateFilter, toDateFilter, timeZone],
  );
  // These counts are deliberately calculated from the complete snapshot, not
  // the currently filtered list or its search/event/requirement controls.
  const periodCounts = useMemo(
    () => countTimelinePeriodRelations(items, timelineWindow, timeZone),
    [items, timelineWindow, timeZone],
  );
  const eventKinds = useMemo(() => Array.from(new Set(items.map((item) => String(item.event_kind ?? item.evidence_type ?? "UNKNOWN"))).values()).sort(), [items]);
  const eventStates = useMemo(() => Array.from(new Set(items.map((item) => String(item.status ?? "NOT_DETERMINED"))).values()).sort(), [items]);
  const requirementOptions = useMemo(() => Array.from(new Set(items.flatMap((item) => Array.isArray(item.requirement_ids) ? item.requirement_ids.map((id) => String(id)) : []))).filter(Boolean).sort(), [items]);
  const timelineRows = useMemo(() => {
    const identities = buildTimelineEntryRenderIdentities(items);
    return items.map((item, index) => ({
      item,
      eventId: identities[index]?.eventId ?? "",
      registryId: identities[index]?.registryObjectId ?? "",
      renderKey: identities[index].renderKey,
    }));
  }, [items]);
  const filtered = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    return timelineRows.filter(({ item }) => {
      if (kindFilter !== "ALL" && String(item.event_kind ?? item.evidence_type ?? "UNKNOWN") !== kindFilter) return false;
      if (stateFilter !== "ALL" && String(item.status ?? "NOT_DETERMINED") !== stateFilter) return false;
      if (requirementFilter !== "ALL" && !(Array.isArray(item.requirement_ids) && item.requirement_ids.some((id) => String(id) === requirementFilter))) return false;
      // The same Source Date From/To controls define the analytical window.
      // With a custom range, list entries are limited to items classified as
      // DURING; before/after/unclassified records remain counted in the full
      // snapshot cards above. The declared claim period is never modified.
      if (hasCustomWindow && timelineWindow.valid
          && classifyTimelineItem(item, timelineWindow, timeZone) !== "DURING") return false;
      if (!normalizedQuery) return true;
      const sourceMetric = item.source_metric && typeof item.source_metric === "object" ? item.source_metric as Record<string, unknown> : {};
      const haystack = [item.title, item.text, item.source_system_id, item.source_schema_version, item.evidence_type, sourceMetric.key, ...(Array.isArray(item.requirement_ids) ? item.requirement_ids : [])]
        .map((part) => String(part ?? "")).join(" ").toLowerCase();
      return haystack.includes(normalizedQuery);
    });
  }, [timelineRows, query, kindFilter, stateFilter, requirementFilter, hasCustomWindow, timelineWindow, timeZone]);
  const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
  const safePage = Math.min(timelinePage, pageCount - 1);
  const pageItems = filtered.slice(safePage * pageSize, (safePage + 1) * pageSize);
  const selectedByEntry = selectedTimelineEntryKey
    ? timelineRows.find((row) => row.renderKey === selectedTimelineEntryKey)
    : undefined;
  useEffect(() => {
    const selectedIndex = selectedByEntry
      ? filtered.findIndex((row) => row.renderKey === selectedTimelineEntryKey)
      : filtered.findIndex((row) =>
          (selectedTimelineEventId && row.eventId === selectedTimelineEventId)
          || (selectedRegistryObjectId && row.registryId === selectedRegistryObjectId));
    if (selectedIndex >= 0) setTimelinePage(Math.floor(selectedIndex / pageSize));
  }, [filtered, selectedByEntry, selectedTimelineEntryKey, selectedTimelineEventId, selectedRegistryObjectId]);
  useEffect(() => {
    if (!selectedTimelineEntryKey) return;
    if (!selectedByEntry) {
      setSelectedTimelineEntryKey(null);
      return;
    }
    const externalSelectionExists = Boolean(selectedTimelineEventId || selectedRegistryObjectId);
    if (!externalSelectionExists) return;
    const eventStillMatches = !selectedTimelineEventId || selectedByEntry.eventId === selectedTimelineEventId;
    const registryStillMatches = !selectedRegistryObjectId || selectedByEntry.registryId === selectedRegistryObjectId;
    if (!eventStillMatches || !registryStillMatches) setSelectedTimelineEntryKey(null);
  }, [selectedTimelineEntryKey, selectedByEntry, selectedTimelineEventId, selectedRegistryObjectId]);
  useEffect(() => {
    const selectedEntry = timelineListRef.current?.querySelector<HTMLElement>("[data-timeline-selected='true']");
    selectedEntry?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [safePage, selectedTimelineEntryKey, selectedTimelineEventId, selectedRegistryObjectId]);
  const selectedByRegistry = selectedRegistryObjectId
    ? timelineRows.find((row) => row.registryId === selectedRegistryObjectId)
    : undefined;
  const selectedByEvent = selectedTimelineEventId
    ? timelineRows.find((row) => row.eventId === selectedTimelineEventId)
    : undefined;
  const selected = selectedByEntry?.item ?? selectedByRegistry?.item ?? selectedByEvent?.item;
  const displayWindowBoundary = (boundary: TimelineWindow["start"]) => {
    if (boundary.kind === "INSTANT") return formatUiDateTime(new Date(boundary.value).toISOString(), timeZone, "EXPLICIT_TIMEZONE");
    if (boundary.kind === "DATE_ONLY") return `${boundary.value} · date only`;
    if (boundary.kind === "UNRESOLVED") return "Not reliably comparable";
    return "Not supplied";
  };
  const noTimezoneCount = Number(summary.timestamp_values_without_explicit_timezone ?? summary.timezone_not_provided_count ?? 0);
  const dateOnlyCount = Number(summary.date_only_temporal_values ?? summary.date_only_temporal_value_count ?? 0);
  const noTimeCount = Number(summary.records_without_source_event_observation_or_period_time ?? 0);
  const omittedCount = Number(summary.timeline_events_omitted_by_projection_limit ?? 0);
  const formatTime = (item: Record<string, unknown>, field: string, qualityField: string) => {
    const normalizedUtc = item[`${field}_utc`];
    const raw = typeof normalizedUtc === "string" && normalizedUtc.trim() ? normalizedUtc : item[field];
    if (raw == null || raw === "") return "Not supplied";
    const temporalQuality = typeof normalizedUtc === "string" && normalizedUtc.trim()
      ? "EXPLICIT_TIMEZONE" : String(item[qualityField] ?? "");
    return formatUiDateTime(String(raw), displayTimezone, temporalQuality);
  };
  const primaryTime = (item: Record<string, unknown>) => {
    if (item.source_event_time) return { label: "Source event time", value: formatTime(item, "source_event_time", "source_event_timezone_state") };
    if (item.source_observed_at) return { label: "Source observation time", value: formatTime(item, "source_observed_at", "source_observation_timezone_state") };
    if (item.evidence_period_start || item.evidence_period_end) {
      return {
        label: "Evidence period",
        value: `${formatTime(item, "evidence_period_start", "evidence_period_start_timezone_state")} – ${formatTime(item, "evidence_period_end", "evidence_period_end_timezone_state")}`,
      };
    }
    return { label: "Temporal basis", value: "No source/event time or evidence period supplied" };
  };
  const statusTone = (status: unknown): "neutral" | "success" | "warning" | "danger" => {
    const key = String(status ?? "").toUpperCase();
    if (key === "ELIGIBLE_REGISTRY_EVIDENCE" || key === "OBSERVED_TEMPORAL_TRUST_EVENT") return "success";
    if (key.includes("UNRESOLVED") || key.includes("CANDIDATE") || key.includes("LIMIT")) return "warning";
    return "neutral";
  };

  return (
    <div className="border-t border-slate-200 p-4" data-testid="cil-evidence-timeline">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2"><div className="text-xs font-semibold text-slate-800">Workspace display time</div><div className="text-xs text-slate-600">{displayTimezone && ["Africa/Dar_es_Salaam", "Africa/Nairobi", "Africa/Kampala"].includes(displayTimezone) ? "East Africa Time · EAT (UTC+03:00)" : displayTimezone === "UTC" ? "UTC (UTC+00:00)" : labelize(displayTimezone ?? "Africa/Dar_es_Salaam")}</div></div>
      <div className="grid grid-cols-2 gap-2 xl:grid-cols-5">
        {[
          ["Timeline entries in snapshot", items.length],
          ["Registry evidence", Number(summary.registry_evidence_event_count ?? summary.timeline_events_emitted ?? items.filter((item) => item.status === "ELIGIBLE_REGISTRY_EVIDENCE").length)],
          ["Timezones not supplied", noTimezoneCount],
          ["Date-only values", dateOnlyCount],
          ["Unresolved evidence links", Number(summary.unresolved_registry_reference_count ?? 0)],
        ].map(([label, value]) => (
          <div key={String(label)} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5">
            <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">{label}</div>
            <div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{String(value)}</div>
          </div>
        ))}
      </div>
      <div className="mt-3 rounded-xl border border-slate-200 bg-white p-3">
        <div className="flex flex-wrap items-start justify-between gap-2"><div><h5 className="text-xs font-semibold text-slate-900">Evidence relative to the selected timeline period</h5><p className="mt-1 text-[11px] text-slate-500">Inclusive boundaries · Chronological grouping only; sequence does not establish causation.</p></div><span className="text-right text-[10px] font-medium text-slate-500">{timelineWindow.valid ? `${displayWindowBoundary(timelineWindow.start)} → ${displayWindowBoundary(timelineWindow.end)}` : "Timeline window unavailable"}</span></div>
        <div className="mt-3 grid grid-cols-2 gap-2 xl:grid-cols-4">
          {[["Before period", periodCounts.before, "border-slate-200 bg-slate-50"], ["During period", periodCounts.during, "border-blue-200 bg-blue-50"], ["After period", periodCounts.after, "border-emerald-200 bg-emerald-50"], ["Unclassified", periodCounts.unclassified, "border-amber-200 bg-amber-50"]].map(([label, count, classes]) => <div key={String(label)} className={`rounded-lg border px-3 py-2 ${String(classes)}`}><div className="text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-600">{String(label)}</div><div className="mt-1 text-base font-semibold tabular-nums text-slate-900">{String(count)}</div></div>)}
        </div>
      </div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-blue-100 bg-blue-50/60 px-3 py-2"><span className="text-xs text-blue-900">Showing {filtered.length ? safePage * pageSize + 1 : 0}–{Math.min(filtered.length, (safePage + 1) * pageSize)} of {filtered.length} matching entries ({items.length} in this snapshot){hasCustomWindow && timelineWindow.valid ? " · within selected period" : ""}.</span><div className="flex gap-2"><button type="button" disabled={safePage === 0} onClick={() => setTimelinePage((page) => Math.max(0, page - 1))} className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 disabled:cursor-not-allowed disabled:opacity-40">Previous 50</button><button type="button" disabled={safePage >= pageCount - 1} onClick={() => setTimelinePage((page) => Math.min(pageCount - 1, page + 1))} className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 disabled:cursor-not-allowed disabled:opacity-40">Next 50</button></div></div>
      {(noTimezoneCount > 0 || dateOnlyCount > 0 || noTimeCount > 0 || omittedCount > 0) ? (
        <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs leading-5 text-amber-900">
          {noTimezoneCount > 0 ? `${noTimezoneCount} timestamp value(s) lack an explicit source timezone. They are preserved without assigning UTC or local-time meaning. ` : ""}
          {dateOnlyCount > 0 ? `${dateOnlyCount} temporal value(s) are calendar dates without a time of day; TTL does not synthesize midnight. ` : ""}
          {noTimeCount > 0 ? `${noTimeCount} eligible record(s) have no usable event/observation time or evidence period and are not shown as timeline events. ` : ""}
          {omittedCount > 0 ? `${omittedCount} timeline entries exceed the configured projection limit.` : ""}
        </div>
      ) : null}
      <div className="mt-4 grid gap-2 md:grid-cols-2 xl:grid-cols-3">
        <label className="block">
          <span className="mb-1 block text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Search timeline</span>
          <input value={query} onChange={(event) => { setQuery(event.target.value); setTimelinePage(0); }} placeholder="Search event, metric or source" className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100" />
        </label>
        <label className="block">
          <span className="mb-1 block text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Event class</span>
          <select value={kindFilter} onChange={(event) => { setKindFilter(event.target.value); setTimelinePage(0); }} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800">
            <option value="ALL">All event classes</option>
            {eventKinds.map((kind) => <option key={kind} value={kind}>{labelize(kind.replace(/[-_]+/g, " "))}</option>)}
          </select>
        </label>
        <label className="block">
          <span className="mb-1 block text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Evidence state</span>
          <select value={stateFilter} onChange={(event) => { setStateFilter(event.target.value); setTimelinePage(0); }} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800">
            <option value="ALL">All states</option>
            {eventStates.map((state) => <option key={state} value={state}>{friendlyEvidenceStatus(state)}</option>)}
          </select>
        </label>
        <label className="block">
          <span className="mb-1 block text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Claim requirement</span>
          <select value={requirementFilter} onChange={(event) => { setRequirementFilter(event.target.value); setTimelinePage(0); }} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800">
            <option value="ALL">All requirement links</option>
            {requirementOptions.map((requirement) => <option key={requirement} value={requirement}>{requirementLabels[requirement] ?? labelize(requirement.replace(/[-_]+/g, " "))}</option>)}
          </select>
        </label>
        <label className="block">
          <span className="mb-1 block text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Source date/time from</span>
          <input type="datetime-local" step="60" value={fromDateFilter} onChange={(event) => { setFromDateFilter(event.target.value); setTimelinePage(0); }} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100" />
        </label>
        <label className="block">
          <span className="mb-1 block text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Source date/time to</span>
          <input type="datetime-local" step="60" value={toDateFilter} onChange={(event) => { setToDateFilter(event.target.value); setTimelinePage(0); }} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100" />
        </label>
      </div>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
        <p className="text-[11px] leading-5 text-slate-500">Both controls use {timeZone} ({["Africa/Dar_es_Salaam", "Africa/Nairobi", "Africa/Kampala"].includes(timeZone) ? "EAT · UTC+03:00" : "workspace timezone"}). Empty boundaries use the declared claim period. This window changes timeline analysis only; it does not alter the canonical claim period, evidence eligibility or lifecycle.</p>
        {hasCustomWindow ? <button type="button" onClick={() => { setFromDateFilter(""); setToDateFilter(""); setTimelinePage(0); }} className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50">Reset to declared claim period</button> : null}
      </div>
      {!timelineWindow.valid ? <p className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] leading-5 text-amber-900">{timelineWindow.issue ?? "The selected timeline window is not valid."} Timeline entries remain visible; period classification is unclassified until the window can be established.</p> : null}
      {hasCustomWindow && timelineWindow.valid && periodCounts.unclassified > 0 ? <p className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] leading-5 text-amber-900">{periodCounts.unclassified} snapshot entries cannot be reliably placed inside or outside this window because their temporal information is missing, date-only at a boundary, timezone-unqualified or otherwise insufficient. They remain represented in the summary and are not shown in the custom-window entry list.</p> : null}
      <div className="mt-4 grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(320px,0.8fr)]">
        <div ref={timelineListRef} className="min-w-0 max-h-[min(68vh,740px)] overflow-y-auto overscroll-contain pr-2" aria-label="Scrollable evidence timeline entries">
          {filtered.length ? (
            <ol className="relative space-y-3 border-l-2 border-slate-200 pl-5" aria-label="Chronological evidence timeline">
              {pageItems.map((row) => {
                const { item, eventId: itemId, registryId, renderKey } = row;
                const isSelected = selectedByEntry
                  ? selectedTimelineEntryKey === renderKey
                  : Boolean((itemId && selectedTimelineEventId === itemId) || (registryId && registryId === selectedRegistryObjectId));
                const time = primaryTime(item);
                const metric = item.source_metric && typeof item.source_metric === "object" ? item.source_metric as Record<string, unknown> : {};
                const source = String(item.source_system_id ?? "").trim();
                return (
                  <li key={renderKey} data-timeline-selected={isSelected ? "true" : "false"} className="relative min-w-0">
                    <span className={`absolute -left-[27px] top-4 h-3 w-3 rounded-full border-2 border-white ${isSelected ? "bg-blue-600 ring-4 ring-blue-100" : item.status === "OBSERVED_TEMPORAL_TRUST_EVENT" ? "bg-violet-500" : item.status === "ELIGIBLE_REGISTRY_EVIDENCE" ? "bg-emerald-500" : "bg-amber-500"}`} aria-hidden="true" />
                    <button type="button" onClick={() => { setSelectedTimelineEntryKey(renderKey); onSelectTimelineEvent(itemId || null); onSelectRegistryObject(registryId || null); onSelectGraphNode(null); }} className={`w-full rounded-xl border p-3 text-left transition ${isSelected ? "border-blue-400 bg-blue-50/70 shadow-sm" : "border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50"}`} aria-pressed={isSelected}>
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">{time.label}</div>
                          <div className="mt-1 break-words text-xs font-semibold leading-5 text-slate-800">{time.value}</div>
                          <h5 className="mt-2 break-words text-sm font-semibold text-slate-950">{displayText(item.title ?? "Evidence observation")}</h5>
                        </div>
                        <Badge value={friendlyEvidenceStatus(item.status)} tone={statusTone(item.status)} />
                      </div>
                      {item.display_summary ? <p className="mt-2 break-words text-xs leading-5 text-slate-600">{displayText(item.display_summary)}</p> : null}
                      <div className="mt-2 flex flex-wrap gap-2">
                        {item.evidence_type ? <MiniTag value={labelize(String(item.evidence_type).replace(/[-_]+/g, " "))} /> : null}
                        {source ? <MiniTag value={labelize(source.replace(/[-_]+/g, " "))} /> : null}
                        {metric.key ? <MiniTag value={`Metric · ${labelize(String(metric.key).replace(/[-_]+/g, " "))}`} tone="info" /> : null}
                        {registryId ? <MiniTag value="Registry-linked" tone="success" /> : <MiniTag value="No exact Registry link" tone="warning" />}
                      </div>
                    </button>
                  </li>
                );
              })}
            </ol>
          ) : (
            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-5 text-sm leading-6 text-slate-600">No timeline entries match these filters. This does not establish that no events occurred outside the evaluated evidence population.</div>
          )}
        </div>
        <aside className="min-w-0 rounded-xl border border-blue-200 bg-slate-50 p-4 shadow-sm xl:sticky xl:top-4 xl:self-start max-h-[min(68vh,740px)] overflow-y-auto overscroll-contain" aria-label="Selected timeline entry detail">
          <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Selected evidence detail</div>
          {selected ? (
            <div className="mt-2 space-y-3">
              <h5 className="break-words text-sm font-semibold text-slate-950">{displayText(selected.title ?? "Evidence observation")}</h5>
              <p className="text-xs leading-5 text-slate-700">{displayText(selected.qualification ?? selected.text ?? "No additional rationale supplied.")}</p>
              <div className="space-y-2 text-xs">
                <div><span className="font-semibold text-slate-500">Event time:</span><div className="mt-0.5 break-words text-slate-800">{formatTime(selected, "source_event_time", "source_event_timezone_state")}</div></div>
                <div><span className="font-semibold text-slate-500">Source observation:</span><div className="mt-0.5 break-words text-slate-800">{formatTime(selected, "source_observed_at", "source_observation_timezone_state")}</div></div>
                <div><span className="font-semibold text-slate-500">{sameTimestampBoundary(selected.evidence_period_start_utc ?? selected.evidence_period_start, selected.evidence_period_end_utc ?? selected.evidence_period_end) ? "Evidence period boundary (start and end match):" : "Evidence period:"}</span><div className="mt-0.5 break-words text-slate-800">{formatTime(selected, "evidence_period_start", "evidence_period_start_timezone_state")}{sameTimestampBoundary(selected.evidence_period_start_utc ?? selected.evidence_period_start, selected.evidence_period_end_utc ?? selected.evidence_period_end) ? "" : ` – ${formatTime(selected, "evidence_period_end", "evidence_period_end_timezone_state")}`}</div></div>
                <div><span className="font-semibold text-slate-500">Registered in TTL:</span><div className="mt-0.5 break-words text-slate-800">{formatTime(selected, "ingested_at", "ingestion_timezone_state")}</div></div>
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Evidence state</div><div className="mt-1 text-xs font-medium text-slate-800">{friendlyEvidenceStatus(selected.status ?? "NOT_DETERMINED")}</div></div>
                <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Verification state</div><div className="mt-1 text-xs font-medium text-slate-800">{friendlyEvidenceStatus(selected.verification_state ?? selected.verification_status ?? "Not supplied")}</div></div>
              </div>
              {Array.isArray(selected.requirement_ids) && selected.requirement_ids.length ? <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Linked claim requirements</div><div className="mt-2 flex flex-wrap gap-2">{selected.requirement_ids.map((id) => <MiniTag key={String(id)} value={requirementLabels[String(id)] ?? labelize(String(id).replace(/[-_]+/g, " "))} tone="info" />)}</div></div> : null}
              {Array.isArray(selected.finding_ids) && selected.finding_ids.length ? <div className="rounded-lg border border-slate-200 bg-white p-3"><div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Linked findings</div><div className="mt-1 break-words text-xs leading-5 text-slate-700">{selected.finding_ids.map((id) => String(id)).join(" · ")}</div></div> : null}
              <div className="flex flex-wrap gap-2">{(selected.matched_registry_object_ids ?? []).map((id) => <MiniTag key={id} value={`Exact Registry reference · ${id.length > 15 ? `${id.slice(0, 8)}…${id.slice(-4)}` : id}`} tone="success" />)}</div>
              <details className="rounded-lg border border-slate-200 bg-white">
                <summary className="cursor-pointer list-none px-3 py-2 text-xs font-semibold text-slate-700">Technical provenance</summary>
                <div className="grid gap-2 border-t border-slate-200 p-3">
                  <TechnicalIdentifier label="Registry object ID" value={selected.provided_registry_object_id ?? selected.registry_object_id ?? "Not supplied"} />
                  <TechnicalIdentifier label="Source system" value={selected.source_system_id ?? "Not supplied"} />
                  <TechnicalIdentifier label="Source connection" value={selected.source_connection_id ?? "Not supplied"} />
                  <TechnicalIdentifier label="Source schema" value={selected.source_schema_version ?? "Not supplied"} />
                  <TechnicalIdentifier label="Source metric" value={selected.source_metric ?? "Not a source metric"} />
                </div>
              </details>
            </div>
          ) : selectedRegistryObjectId ? (
            <div className="mt-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">
              This Registry object is selected in the relationship graph, but no eligible timeline event for this object is present in the current snapshot. The record may lack a qualifying event/observation time or evidence period. TTL does not infer event time from registration time.
              <div className="mt-2 break-words text-[10px] font-medium">Selected Registry reference · {selectedRegistryObjectId}</div>
            </div>
          ) : (
            <p className="mt-2 text-sm leading-6 text-slate-600">Select an event to inspect its time basis, source context, evidence period and Registry lineage. Selecting linked evidence here can highlight the same object in the relationship graph.</p>
          )}
        </aside>
      </div>
    </div>
  );
}

function relationshipMatchesLens(
  edge: RelationshipGraphEdge,
  lens: string,
  nodeById: Map<string, RelationshipGraphNode>,
): boolean {
  const type = String(edge.relationship_type ?? "RELATED_TO").toUpperCase();
  const state = String(edge.status ?? "").toUpperCase();
  const sourceType = String(nodeById.get(String(edge.source_node_id))?.node_type ?? "").toUpperCase();
  const targetType = String(nodeById.get(String(edge.target_node_id))?.node_type ?? "").toUpperCase();
  const isMetricEdge = [sourceType, targetType].some((nodeType) => nodeType.includes("METRIC"))
    || ["REPORTS_METRIC", "DERIVED_FROM"].includes(type);
  const isUnresolved = state.includes("UNRESOLVED") || state.includes("CANDIDATE") || state.includes("CONFLICT");
  switch (lens) {
    case "EVIDENCE_LINEAGE": return ["EVIDENCE_BASIS_FOR", "REFERENCES_REGISTRY_OBJECT", "OBSERVED_AS", "OBSERVED_AT", "REPORTS_METRIC", "DERIVED_FROM"].includes(type) || Boolean(edge.matched_registry_object_ids?.length);
    case "METRIC_LINEAGE": return isMetricEdge;
    case "REVALIDATION":
      return ["TRIGGERS_REVALIDATION", "DEPENDS_ON", "OBSERVED_AT", "OBSERVED_AS", "HAS_FINDING"].includes(type)
        && [sourceType, targetType].some((nodeType) => nodeType.includes("TRIGGER") || nodeType.includes("EVENT") || nodeType.includes("FINDING") || nodeType.includes("REQUIREMENT"));
    case "UNRESOLVED": return isUnresolved;
    case "ALL": return true;
    case "DECISION_PATH":
    default: return ["HAS_EFFECTIVE_QUESTION", "MATERIALIZED_AS", "ASSESSES_REQUIREMENT", "HAS_FINDING", "EVIDENCE_BASIS_FOR", "DEPENDS_ON", "DERIVED_FROM", "REPORTS_METRIC"].includes(type);
  }
}

function RelationshipGraphSection({
  graph,
  displayTimezone,
  selectedRegistryObjectId,
  selectedTimelineEventId,
  selectedGraphNodeId,
  onSelectRegistryObject,
  onSelectTimelineEvent,
  onSelectGraphNode,
}: {
  graph: RelationshipGraphRecord;
  displayTimezone?: string;
  selectedRegistryObjectId: string | null;
  selectedTimelineEventId: string | null;
  selectedGraphNodeId: string | null;
  onSelectRegistryObject: (value: string | null) => void;
  onSelectTimelineEvent: (value: string | null) => void;
  onSelectGraphNode: (value: string | null) => void;
}) {
  const nodeInventory = useMemo(() => {
    const validNodes = Array.isArray(graph.nodes)
      ? graph.nodes.filter((item) => Boolean(item && typeof item === "object"
        && typeof item.node_id === "string"
        && typeof item.node_type === "string"
        && typeof item.label === "string"))
      : [];
    return canonicalizeGraphNodeInventory(validNodes);
  }, [graph.nodes]);
  // node_id is the graph's canonical identity. Duplicate projections are
  // consolidated for rendering only; the original snapshot remains unchanged.
  const nodes = nodeInventory.nodes;
  const edges = useMemo(() => Array.isArray(graph.edges)
    ? graph.edges.filter((item) => Boolean(item && typeof item === "object"
      && typeof item.edge_id === "string"
      && typeof item.source_node_id === "string"
      && typeof item.target_node_id === "string"
      && typeof item.relationship_type === "string"
      && typeof item.status === "string"))
    : [], [graph.edges]);
  const summary = graph.summary && typeof graph.summary === "object" ? graph.summary as Record<string, unknown> : {};
  const [relationshipQuery, setRelationshipQuery] = useState("");
  const [relationshipTypeFilter, setRelationshipTypeFilter] = useState("ALL");
  const [relationshipStateFilter, setRelationshipStateFilter] = useState("ALL");
  const [relationshipLens, setRelationshipLens] = useState("DECISION_PATH");
  const [visibleEdgeCount, setVisibleEdgeCount] = useState(12);
  const [expandedGraph, setExpandedGraph] = useState(false);
  const nodeById = useMemo(() => new Map(nodes.map((node) => [String(node.node_id), node])), [nodes]);
  const relationshipTypes = useMemo(() => Array.from(new Set(edges.map((edge) => String(edge.relationship_type ?? "RELATED_TO")))).sort(), [edges]);
  const relationshipStates = useMemo(() => Array.from(new Set(edges.map((edge) => String(edge.status ?? "NOT_DETERMINED")))).sort(), [edges]);

  const lensEdges = useMemo(() => edges.filter((edge) => relationshipMatchesLens(edge, relationshipLens, nodeById)), [edges, relationshipLens, nodeById]);

  const filteredEdges = useMemo(() => {
    const term = relationshipQuery.trim().toLowerCase();
    return lensEdges.filter((edge) => {
      const type = String(edge.relationship_type ?? "RELATED_TO");
      const state = String(edge.status ?? "NOT_DETERMINED");
      if (relationshipTypeFilter !== "ALL" && type !== relationshipTypeFilter) return false;
      if (relationshipStateFilter !== "ALL" && state !== relationshipStateFilter) return false;
      const source = nodeById.get(String(edge.source_node_id));
      const target = nodeById.get(String(edge.target_node_id));
      return [source?.label, source?.node_id, source?.node_type, target?.label, target?.node_id, target?.node_type,
        edge.relationship_type, edge.status, edge.qualification, edge.basis, edge.matched_registry_object_ids]
        .map((value) => String(value ?? "")).join(" ").toLowerCase().includes(term);
    });
  }, [lensEdges, nodeById, relationshipQuery, relationshipTypeFilter, relationshipStateFilter]);

  const focusNodeId = selectedGraphNodeId
    ?? nodes.find((node) => String(node.registry_object_id ?? "") === selectedRegistryObjectId)?.node_id
    ?? nodes.find((node) => String(node.node_type) === "TIMELINE_EVENT" && String((node.detail as Record<string, unknown> | undefined)?.event_id ?? "") === selectedTimelineEventId)?.node_id
    ?? null;

  const renderableEdges = useMemo(() => edges.filter((edge) =>
    nodeById.has(String(edge.source_node_id)) && nodeById.has(String(edge.target_node_id))), [edges, nodeById]);
  const renderableLensEdges = useMemo(() => lensEdges.filter((edge) =>
    nodeById.has(String(edge.source_node_id)) && nodeById.has(String(edge.target_node_id))), [lensEdges, nodeById]);
  const focusedEdges = useMemo(() => focusNodeId
    ? edges.filter((edge) => String(edge.source_node_id) === focusNodeId || String(edge.target_node_id) === focusNodeId)
    : [], [edges, focusNodeId]);
  const focusedRenderableEdges = useMemo(() => focusNodeId
    ? renderableEdges.filter((edge) => String(edge.source_node_id) === focusNodeId || String(edge.target_node_id) === focusNodeId)
    : [], [renderableEdges, focusNodeId]);
  const focusedLensEdges = useMemo(() => focusNodeId
    ? renderableLensEdges.filter((edge) => String(edge.source_node_id) === focusNodeId || String(edge.target_node_id) === focusNodeId)
    : [], [renderableLensEdges, focusNodeId]);
  const focusFallsOutsideLens = Boolean(focusNodeId && focusedLensEdges.length === 0);
  const graphEdges = useMemo(() => {
    if (focusNodeId && focusedLensEdges.length) return renderableLensEdges;
    if (focusNodeId && focusedRenderableEdges.length) return focusedRenderableEdges;
    if (renderableLensEdges.length) return renderableLensEdges;
    // If a lens contains only edges whose endpoints are not in the projected
    // node inventory, show the broader drawable graph instead of a blank canvas.
    return renderableEdges;
  }, [focusNodeId, focusedLensEdges, focusedRenderableEdges, renderableLensEdges, renderableEdges]);
  const graphFocusNodeId = focusNodeId && graphEdges.some((edge) => String(edge.source_node_id) === focusNodeId || String(edge.target_node_id) === focusNodeId)
    ? focusNodeId : null;
  const graphFallbackMessage = focusFallsOutsideLens
    ? focusedRenderableEdges.length
      ? "This item has explicit relationships outside the selected view. Its directly connected records are shown; no new dependency is inferred."
      : focusedEdges.length
        ? "The selected item has recorded edge references, but one or more endpoints are missing from the graph inventory. The broader drawable claim graph is shown; inspect the ledger for the unresolved endpoints."
        : "No explicit relationship edge is linked to this item in the current snapshot. The broader claim-level relationship context is shown instead; no dependency is inferred."
    : renderableLensEdges.length === 0 && renderableEdges.length > 0
      ? "The selected view has no drawable edges because its endpoints do not resolve to graph nodes. The broader claim graph is shown; the ledger retains all supplied relationships for inspection."
      : relationshipLens === "DECISION_PATH" && lensEdges.length === 0 && edges.length > 0
        ? "No edges match the decision-path view. Showing the supplied relationships so the graph remains navigable; no relationship state has been changed."
        : null;

  const graphData = useMemo(() => {
    const maxPerLayer = expandedGraph ? 9 : 5;
    const width = 1016;
    const columnX = [12, 265, 518, 771];
    const nodeWidth = 220;
    const nodeHeight = 43;
    const layerFor = (node: (typeof nodes)[number]): number => {
      const type = String(node.node_type ?? "").toUpperCase();
      if (["CLAIM", "DECISION_QUESTION", "ASSESSMENT_SNAPSHOT"].includes(type)) return 0;
      if (["REQUIREMENT", "DECISION_DIMENSION", "KEY_FINDING", "SUPPORTING_FINDING", "LIMITATION", "OBSERVED_CONTROL", "OBSERVED_RISK", "REVALIDATION_TRIGGER"].includes(type)) return 1;
      if (type.includes("METRIC") || type === "ANALYTICAL_METRIC") return 2;
      return 3;
    };
    const edgePriority = (edge: (typeof edges)[number]) => {
      const type = String(edge.relationship_type ?? "").toUpperCase();
      const decisionPriorities: Record<string, number> = {
        HAS_EFFECTIVE_QUESTION: 0, ASSESSES_REQUIREMENT: 1, HAS_FINDING: 2,
        EVIDENCE_BASIS_FOR: 3, REPORTS_METRIC: 4, DERIVED_FROM: 5,
        DEPENDS_ON: 6, REFERENCES_REGISTRY_OBJECT: 7, OBSERVED_AS: 8,
        OBSERVED_AT: 9, MATERIALIZED_AS: 10,
      };
      const evidencePriorities: Record<string, number> = {
        EVIDENCE_BASIS_FOR: 0, REFERENCES_REGISTRY_OBJECT: 1, OBSERVED_AS: 2,
        OBSERVED_AT: 3, REPORTS_METRIC: 4, DERIVED_FROM: 5,
        DEPENDS_ON: 6, HAS_FINDING: 7, ASSESSES_REQUIREMENT: 8,
        HAS_EFFECTIVE_QUESTION: 9, MATERIALIZED_AS: 10,
      };
      const priorities = relationshipLens === "DECISION_PATH" ? decisionPriorities : evidencePriorities;
      const state = String(edge.status ?? "").toUpperCase();
      const penalty = state.includes("UNRESOLVED") || state.includes("CANDIDATE") || state.includes("CONFLICT") ? 20 : 0;
      return (priorities[type] ?? 50) + penalty;
    };
    const pool = [...graphEdges].sort((a, b) => edgePriority(a) - edgePriority(b) || String(a.edge_id).localeCompare(String(b.edge_id)));
    const nodeDegree = new Map<string, number>();
    for (const edge of pool) {
      const sourceId = String(edge.source_node_id);
      const targetId = String(edge.target_node_id);
      nodeDegree.set(sourceId, (nodeDegree.get(sourceId) ?? 0) + 1);
      nodeDegree.set(targetId, (nodeDegree.get(targetId) ?? 0) + 1);
    }
    let candidateIds = new Set<string>();
    if (graphFocusNodeId && nodeById.has(graphFocusNodeId)) {
      const firstHop = pool.filter((edge) => String(edge.source_node_id) === graphFocusNodeId || String(edge.target_node_id) === graphFocusNodeId);
      candidateIds = new Set([graphFocusNodeId]);
      for (const edge of firstHop) {
        candidateIds.add(String(edge.source_node_id));
        candidateIds.add(String(edge.target_node_id));
      }
      const neighborIds = new Set(candidateIds);
      for (const edge of pool) {
        if (neighborIds.has(String(edge.source_node_id)) || neighborIds.has(String(edge.target_node_id))) {
          candidateIds.add(String(edge.source_node_id));
          candidateIds.add(String(edge.target_node_id));
        }
      }
    } else {
      // Keep the compact overview anchored on the claim/question/requirements
      // and the highest-value explicit dependencies, not an arbitrary node slice.
      const coreTypes = new Set(["CLAIM", "DECISION_QUESTION", "ASSESSMENT_SNAPSHOT"]);
      for (const node of nodes) if (coreTypes.has(String(node.node_type).toUpperCase())) candidateIds.add(String(node.node_id));
      for (const edge of pool.slice(0, expandedGraph ? 90 : 45)) {
        candidateIds.add(String(edge.source_node_id));
        candidateIds.add(String(edge.target_node_id));
      }
    }
    const candidates = nodes.filter((node) => candidateIds.has(String(node.node_id)));
    const layers: Array<Array<(typeof nodes)[number]>> = [[], [], [], []];
    for (const node of candidates) layers[layerFor(node)].push(node);
    layers.forEach((layer) => layer.sort((a, b) => {
      const focusDiff = Number(String(b.node_id) === graphFocusNodeId) - Number(String(a.node_id) === graphFocusNodeId);
      if (focusDiff) return focusDiff;
      const focusedNeighborIds = graphFocusNodeId ? new Set(pool.filter((edge) => String(edge.source_node_id) === graphFocusNodeId || String(edge.target_node_id) === graphFocusNodeId).flatMap((edge) => [String(edge.source_node_id), String(edge.target_node_id)])) : new Set<string>();
      const neighborDiff = Number(focusedNeighborIds.has(String(b.node_id))) - Number(focusedNeighborIds.has(String(a.node_id)));
      if (neighborDiff) return neighborDiff;
      const degreeDiff = (nodeDegree.get(String(b.node_id)) ?? 0) - (nodeDegree.get(String(a.node_id)) ?? 0);
      if (degreeDiff) return degreeDiff;
      return String(a.label).localeCompare(String(b.label)) || String(a.node_id).localeCompare(String(b.node_id));
    }));
    const positioned: Array<(typeof nodes)[number] & { x: number; y: number; layer: number }> = [];
    const positions: Record<string, { x: number; y: number; layer: number }> = {};
    layers.forEach((layer, layerIndex) => layer.slice(0, maxPerLayer).forEach((node, index) => {
      const point = { x: columnX[layerIndex], y: 38 + index * 58, layer: layerIndex };
      const nodeId = String(node.node_id);
      positions[nodeId] = point;
      positioned.push({ ...node, ...point });
    }));
    const visibleIds = new Set(positioned.map((node) => String(node.node_id)));
    const visibleEdges = pool.filter((edge) => visibleIds.has(String(edge.source_node_id)) && visibleIds.has(String(edge.target_node_id)))
      .sort((a, b) => edgePriority(a) - edgePriority(b) || String(a.edge_id).localeCompare(String(b.edge_id)))
      .slice(0, expandedGraph ? 72 : 24);
    const duplicates = Math.max(0, candidates.length - positioned.length);
    return { nodes: positioned, positions, edges: visibleEdges, height: Math.max(245, Math.max(...layers.map((layer) => Math.min(layer.length, maxPerLayer)), 1) * 58 + 46), width, nodeWidth, nodeHeight, duplicates, totalCandidates: candidates.length };
  }, [nodes, graphEdges, expandedGraph, graphFocusNodeId, relationshipLens, nodeById]);

  const shownEdges = [...filteredEdges].sort((left, right) => {
    const priority = (edge: (typeof edges)[number]) => ({ EVIDENCE_BASIS_FOR: 0, REPORTS_METRIC: 1, DERIVED_FROM: 2, REFERENCES_REGISTRY_OBJECT: 3, OBSERVED_AS: 4, OBSERVED_AT: 5, DEPENDS_ON: 6, HAS_FINDING: 7, ASSESSES_REQUIREMENT: 8, HAS_EFFECTIVE_QUESTION: 9, MATERIALIZED_AS: 10 } as Record<string, number>)[String(edge.relationship_type ?? "").toUpperCase()] ?? 50;
    return priority(left) - priority(right) || String(left.edge_id).localeCompare(String(right.edge_id));
  }).slice(0, visibleEdgeCount);
  const omittedEdges = Math.max(0, filteredEdges.length - shownEdges.length);
  const markerId = `cil-arrow-${String(graph.claim_ref ?? "claim").replace(/[^A-Za-z0-9_-]/g, "-")}`;
  const nodeFill = (typeValue: unknown) => {
    const type = String(typeValue ?? "").toUpperCase();
    if (type === "CLAIM") return "#dbeafe";
    if (type === "DECISION_QUESTION" || type === "ASSESSMENT_SNAPSHOT") return "#e8edff";
    if (["REQUIREMENT", "DECISION_DIMENSION"].includes(type)) return "#eef2f7";
    if (["KEY_FINDING", "SUPPORTING_FINDING"].includes(type)) return "#f0eafe";
    if (type === "REGISTRY_EVIDENCE") return "#dcfce7";
    if (type === "TIMELINE_EVENT") return "#fef3c7";
    if (type.includes("METRIC")) return "#cffafe";
    if (type.includes("UNRESOLVED")) return "#ffedd5";
    if (["OBSERVED_RISK", "LIMITATION"].includes(type)) return "#fee2e2";
    return "#f8fafc";
  };
  const edgeTone = (edge: (typeof edges)[number]) => {
    const status = String(edge.status ?? "").toUpperCase();
    if (status.includes("CONFLICT")) return "#b91c1c";
    if (status.includes("UNRESOLVED") || status.includes("CANDIDATE")) return "#d97706";
    if (status.includes("DECLARED") || status.includes("PROFILE")) return "#94a3b8";
    return "#2563eb";
  };
  const selectedNode = focusNodeId ? nodeById.get(focusNodeId) : undefined;
  const ledgerClaimNode = nodes.find((node) => String(node.node_type).toUpperCase() === "CLAIM");
  const ledgerQuestionNode = nodes.find((node) => String(node.node_type).toUpperCase() === "DECISION_QUESTION");
  const ledgerSnapshotNode = nodes.find((node) => String(node.node_type).toUpperCase() === "ASSESSMENT_SNAPSHOT");

  return (
    <div className="border-t border-slate-200 p-4" data-testid="cil-relationship-graph">
      <div className="grid grid-cols-2 gap-2 xl:grid-cols-3">
        {[
          ["Graph nodes", nodes.length],
          ["Duplicate node projections", nodeInventory.duplicateProjectionCount],
          ["Relationship edges", Number(summary.edge_count ?? edges.length)],
          ["Unresolved candidates", Number(summary.unresolved_candidate_edge_count ?? edges.filter((edge) => String(edge.status ?? "").includes("UNRESOLVED") || String(edge.status ?? "").includes("CANDIDATE")).length)],
          ["Source metric nodes", Number(summary.source_metric_node_count ?? nodes.filter((node) => String(node.node_type) === "SOURCE_METRIC").length)],
          ["Metric links unresolved", Number(summary.source_metric_unresolved_reference_count ?? 0)],
          ["Omitted by safety limit", Number(summary.omitted_nodes_by_projection_limit ?? 0) + Number(summary.omitted_edges_by_projection_limit ?? 0)],
        ].map(([label, value]) => {
          const attention = String(label).toLowerCase().includes("unresolved") && Number(value) > 0;
          return <div key={String(label)} className={`rounded-lg border px-3 py-2.5 ${attention ? "border-amber-200 bg-amber-50" : "border-slate-200 bg-slate-50"}`}><div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">{label}</div><div className={`mt-1 text-lg font-semibold tabular-nums ${attention ? "text-amber-900" : "text-slate-950"}`}>{String(value)}</div></div>;
        })}
      </div>
      {nodeInventory.duplicateProjectionCount > 0 ? (
        <div className={`mt-3 rounded-lg border px-3 py-2.5 text-xs leading-5 ${nodeInventory.conflictingDuplicateNodeIds.length ? "border-rose-200 bg-rose-50 text-rose-900" : "border-amber-200 bg-amber-50 text-amber-900"}`}>
          {nodeInventory.duplicateProjectionCount} repeated graph-node projection(s) shared canonical node IDs and were consolidated into one visual node per ID. The materialized snapshot was not modified.
          {nodeInventory.conflictingDuplicateNodeIds.length ? ` Canonical-field conflicts require review for: ${nodeInventory.conflictingDuplicateNodeIds.join(", ")}.` : ""}
          {nodeInventory.duplicateNodeIds.length ? <div className="mt-1 break-all font-mono text-[10px]">Repeated IDs · {nodeInventory.duplicateNodeIds.join(" · ")}</div> : null}
        </div>
      ) : null}
      <div className="mt-4 rounded-xl border border-slate-200 bg-white p-3">
        <div className="grid gap-3 lg:grid-cols-[minmax(220px,0.7fr)_minmax(0,1.3fr)]">
          <label className="block"><span className="mb-1 block text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Relationship view</span><select value={relationshipLens} onChange={(event) => { setRelationshipLens(event.target.value); setVisibleEdgeCount(12); }} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800"><option value="DECISION_PATH">Decision path</option><option value="EVIDENCE_LINEAGE">Evidence lineage</option><option value="METRIC_LINEAGE">Metric lineage</option><option value="REVALIDATION">Revalidation dependencies</option><option value="UNRESOLVED">Unresolved / conflicted links</option><option value="ALL">All relationships</option></select></label>
          <div className="flex flex-wrap items-end justify-between gap-2"><div className="text-xs leading-5 text-slate-600">The overview prioritizes connected decision paths. Use the ledger below to inspect every relationship returned for this snapshot.</div><button type="button" onClick={() => setExpandedGraph((current) => !current)} className="rounded-md border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50">{expandedGraph ? "Use compact overview" : "Expand dependency graph"}</button></div>
        </div>
        {selectedNode ? <div className={`mt-3 rounded-lg border px-3 py-2 ${graphFallbackMessage ? "border-amber-200 bg-amber-50" : "border-blue-200 bg-blue-50"}`}><div className="flex flex-wrap items-center gap-2"><span className="text-xs font-semibold text-slate-900">Focused item</span><span className="text-xs text-slate-800">{displayText(selectedNode.label)} · {nodeTypeLabel(selectedNode.node_type)}</span><button type="button" onClick={() => { onSelectGraphNode(null); onSelectRegistryObject(null); onSelectTimelineEvent(null); }} className="ml-auto text-xs font-semibold text-blue-800 underline">Clear focus</button></div><div className="mt-1 text-[11px] leading-4 text-slate-700">{graphFallbackMessage ?? "Showing explicit relationships connected to this item. Use the relationship ledger to inspect the full filtered set."}</div></div> : graphFallbackMessage ? <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-900">{graphFallbackMessage}</div> : null}
        <div className="mt-3 overflow-x-auto rounded-lg border border-slate-100 bg-slate-50 p-2">
          {graphData.edges.length ? <svg viewBox={`0 0 ${graphData.width} ${graphData.height}`} role="img" aria-label="Relationship dependency graph arranged by decision, requirements, metrics and evidence" className="min-w-[1000px] w-full">
            <defs><marker id={markerId} markerWidth="7" markerHeight="7" refX="6" refY="3" orient="auto"><path d="M0,0 L6,3 L0,6 z" fill="#64748b" /></marker></defs>
            {[[12, "CLAIM & QUESTION"], [265, "REQUIREMENTS & FINDINGS"], [518, "METRICS & ANALYTICS"], [771, "REGISTRY & EVENTS"]].map(([x, label]) => <text key={String(label)} x={Number(x)} y="18" fill="#0f172a" fontSize="11" fontWeight="700" letterSpacing="0.6">{String(label)}</text>)}
            {graphData.edges.map((edge) => {
              const sourcePoint = graphData.positions[String(edge.source_node_id)];
              const targetPoint = graphData.positions[String(edge.target_node_id)];
              if (!sourcePoint || !targetPoint) return null;
              const sameLayer = sourcePoint.layer === targetPoint.layer;
              const forward = sourcePoint.layer < targetPoint.layer;
              const startX = sameLayer ? sourcePoint.x + graphData.nodeWidth : forward ? sourcePoint.x + graphData.nodeWidth : sourcePoint.x;
              const endX = sameLayer ? targetPoint.x + graphData.nodeWidth : forward ? targetPoint.x : targetPoint.x + graphData.nodeWidth;
              const startY = sourcePoint.y + graphData.nodeHeight / 2;
              const endY = targetPoint.y + graphData.nodeHeight / 2;
              const controlX = sameLayer ? startX + 44 : (startX + endX) / 2;
              const candidate = String(edge.status ?? "").includes("UNRESOLVED") || String(edge.status ?? "").includes("CANDIDATE");
              return <path key={String(edge.edge_id)} d={`M ${startX} ${startY} Q ${controlX} ${(startY + endY) / 2} ${endX} ${endY}`} fill="none" stroke={edgeTone(edge)} strokeWidth={String(edge.source_node_id) === graphFocusNodeId || String(edge.target_node_id) === graphFocusNodeId ? "2.2" : "1.3"} strokeDasharray={candidate ? "5 4" : undefined} opacity="0.7" markerEnd={`url(#${markerId})`} />;
            })}
            {graphData.nodes.map((node) => {
              const nodeId = String(node.node_id);
              const registryId = String(node.registry_object_id ?? "");
              const detail = node.detail && typeof node.detail === "object" ? node.detail as Record<string, unknown> : {};
              const eventId = String(detail.event_id ?? (node.node_type === "TIMELINE_EVENT" ? nodeId.replace(/^EVENT:/, "") : ""));
              const selected = nodeId === focusNodeId || Boolean(registryId && registryId === selectedRegistryObjectId) || Boolean(eventId && eventId === selectedTimelineEventId);
              const rawId = registryId || nodeId;
              const shortId = rawId.length > 18 ? `${rawId.slice(0, 8)}…${rawId.slice(-5)}` : rawId;
              const primaryLabel = displayText(node.label).length > 27 ? `${displayText(node.label).slice(0, 26)}…` : displayText(node.label);
              return <g key={nodeId} role="button" tabIndex={0} onClick={() => {
                onSelectGraphNode(nodeId);
                if (node.node_type === "TIMELINE_EVENT" && eventId) onSelectTimelineEvent(eventId);
                if (registryId) onSelectRegistryObject(registryId);
                else {
                  const linked = edges.filter((edge) => String(edge.source_node_id) === nodeId || String(edge.target_node_id) === nodeId)
                    .flatMap((edge) => edge.matched_registry_object_ids ?? []).find((id) => typeof id === "string" && id.trim());
                  if (linked) onSelectRegistryObject(linked);
                  else onSelectRegistryObject(null);
                  const linkedEvent = linked ? nodes.find((candidate) => String(candidate.node_type ?? "") === "TIMELINE_EVENT" && String(candidate.registry_object_id ?? "") === linked) : undefined;
                  const linkedEventDetail = linkedEvent?.detail && typeof linkedEvent.detail === "object" ? linkedEvent.detail as Record<string, unknown> : {};
                  onSelectTimelineEvent(linkedEvent ? String(linkedEventDetail.event_id ?? String(linkedEvent.node_id ?? "").replace(/^EVENT:/, "")) : null);
                }
              }} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onSelectGraphNode(nodeId); if (registryId) onSelectRegistryObject(registryId); else onSelectRegistryObject(null); if (node.node_type === "TIMELINE_EVENT" && eventId) onSelectTimelineEvent(eventId); else onSelectTimelineEvent(null); } }} className="cursor-pointer" aria-label={`Inspect ${displayText(node.label)} (${nodeTypeLabel(node.node_type)})`}>
                <rect x={node.x} y={node.y} width={graphData.nodeWidth} height={graphData.nodeHeight} rx="8" fill={nodeFill(node.node_type)} stroke={selected ? "#1d4ed8" : "#cbd5e1"} strokeWidth={selected ? "2.5" : "1"} />
                <text x={node.x + 9} y={node.y + 17} className="fill-slate-900 text-[10px] font-semibold">{primaryLabel}</text>
                <text x={node.x + 9} y={node.y + 32} className="fill-slate-600 text-[9px]">{nodeTypeLabel(node.node_type)} · {shortId}</text>
              </g>;
            })}
          </svg> : <div className="min-h-48 rounded-lg border border-dashed border-slate-300 bg-white p-6 text-sm leading-6 text-slate-600">No explicit relationships are available for this view in the current snapshot. Change the relationship view or inspect the ledger filters; TTL will not invent an edge to fill the diagram.</div>}
        </div>
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[10px] leading-4 text-slate-500"><span>Blue: linked relationship · grey: declared structural link · amber: unresolved candidate · red: conflict</span><span>{graphData.nodes.length} nodes and {graphData.edges.length} edges in this view{graphData.duplicates ? ` · ${graphData.duplicates} additional connected nodes left to the ledger` : ""}</span></div>
        <p className="mt-2 text-[11px] leading-5 text-slate-600">Edges point from their declared source to target. Candidate and conflicted relationships are not established dependencies. Structural profile links do not prove a requirement is met; temporal proximity is not causation; source-reported metrics are not independently verified merely because they are linked.</p>
      </div>

      <div className="mt-4">
        <div className="mb-3 flex flex-wrap items-start justify-between gap-2"><div><h5 className="text-sm font-semibold text-slate-900">Relationship ledger</h5><p className="mt-1 max-w-3xl text-xs leading-5 text-slate-600">Each row explains what the edge asserts, what it does not establish, its traceability state and the evidence or rule behind it.</p><p className="mt-1 text-[11px] text-slate-500">{filteredEdges.length} of {edges.length} relationships match this view and the selected filters.</p></div><button type="button" onClick={() => setVisibleEdgeCount((current) => current <= 12 ? 60 : 12)} className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50">{visibleEdgeCount <= 12 ? "Show more rows" : "Return to summary"}</button></div>
        <div className="mb-3 grid gap-2 md:grid-cols-[minmax(0,1fr)_minmax(180px,220px)_minmax(180px,220px)]">
          <label className="block"><span className="mb-1 block text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Search relationships</span><input value={relationshipQuery} onChange={(event) => { setRelationshipQuery(event.target.value); setVisibleEdgeCount(12); }} placeholder="Search endpoint, ID, evidence, basis or explanation" className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100" /></label>
          <label className="block"><span className="mb-1 block text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Relationship type</span><select value={relationshipTypeFilter} onChange={(event) => { setRelationshipTypeFilter(event.target.value); setVisibleEdgeCount(12); }} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800"><option value="ALL">All relationship types</option>{relationshipTypes.map((type) => <option key={type} value={type}>{relationshipTypeLabel(type)}</option>)}</select></label>
          <label className="block"><span className="mb-1 block text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Traceability state</span><select value={relationshipStateFilter} onChange={(event) => { setRelationshipStateFilter(event.target.value); setVisibleEdgeCount(12); }} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800"><option value="ALL">All states</option>{relationshipStates.map((state) => <option key={state} value={state}>{friendlyEvidenceStatus(state)}</option>)}</select></label>
        </div>
        <div className="mb-3 grid min-w-0 gap-3 xl:grid-cols-3" aria-label="Claim question and assessment context">
          <div className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Claim</div>
            <p className="mt-1 break-words text-sm font-semibold leading-5 text-slate-900">{displayText(ledgerClaimNode?.label ?? "Claim context not supplied")}</p>
          </div>
          <div className="min-w-0 rounded-lg border border-blue-200 bg-blue-50/60 p-3">
            <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-blue-800">Effective decision question</div>
            <p className="mt-1 break-words text-sm leading-5 text-slate-900">{displayText(ledgerQuestionNode?.label ?? "Question node not supplied in this graph")}</p>
          </div>
          <div className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Assessment snapshot</div>
            <p className="mt-1 break-words text-sm leading-5 text-slate-800">{displayText(ledgerSnapshotNode?.label ?? "Materialized assessment snapshot")}</p>
            <details className="mt-2">
              <summary className="cursor-pointer text-xs font-semibold text-blue-800">View snapshot identifier</summary>
              <div className="mt-2 break-all rounded-md border border-slate-200 bg-white p-2 font-mono text-[11px] leading-5 text-slate-700">{graph.composite_snapshot_id ?? ledgerSnapshotNode?.composite_snapshot_id ?? graph.snapshot_context ?? "Not supplied"}</div>
            </details>
          </div>
        </div>
        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white" data-testid="cil-relationship-ledger">
          <div className="max-h-[min(72vh,820px)] overflow-auto overscroll-contain" role="region" aria-label="Scrollable relationship ledger" tabIndex={0}>
            <div className="sticky top-0 z-20 border-b border-slate-200 bg-slate-100/95 px-4 py-3 backdrop-blur">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="text-xs font-semibold text-slate-800">Relationship records</div>
                  <p className="mt-0.5 text-[11px] leading-4 text-slate-600">Each relationship is a separate record. Expand technical lineage only when you need the full identifiers.</p>
                </div>
                <div className="flex flex-wrap gap-1.5 text-[10px] font-medium text-slate-600">
                  <span className="rounded-md border border-slate-300 bg-white px-2 py-1">Source → target</span>
                  <span className="rounded-md border border-slate-300 bg-white px-2 py-1">State</span>
                  <span className="rounded-md border border-slate-300 bg-white px-2 py-1">Interpretation</span>
                  <span className="rounded-md border border-slate-300 bg-white px-2 py-1">Evidence basis</span>
                </div>
              </div>
            </div>
            <div className="space-y-3 bg-slate-50 p-3">
              {shownEdges.map((edge) => {
                const matchedRegistryObjectIds = (edge.matched_registry_object_ids ?? []).filter((id) => typeof id === "string" && id.trim().length > 0);
                const source = nodeById.get(String(edge.source_node_id));
                const target = nodeById.get(String(edge.target_node_id));
                const status = String(edge.status ?? "NOT_DETERMINED").toUpperCase();
                const unresolved = status.includes("UNRESOLVED") || status.includes("CANDIDATE");
                const conflicted = status.includes("CONFLICT");
                const tone = conflicted ? "danger" : unresolved || status.includes("LIMIT") ? "warning" : status.includes("EXACT_OBJECT") || status.includes("OBJECT_LEVEL") || status.includes("ESTABLISHED") ? "success" : "neutral";
                const type = String(edge.relationship_type ?? "RELATED_TO").toUpperCase();
                const structural = ["HAS_EFFECTIVE_QUESTION", "ASSESSES_REQUIREMENT", "HAS_FINDING", "MATERIALIZED_AS"].includes(type);
                const edgeRecord = edge as unknown as Record<string, unknown>;
                const temporalContext = edge.temporal_validity ?? edge.validity_period ?? edge.evidence_period ?? edge.period_start ?? edge.valid_from ?? edge.valid_to;
                const endpointSummary = (node: RelationshipGraphNode | undefined, fallback: string) => ({
                  label: displayText(node?.label ?? fallback),
                  kind: nodeTypeLabel(node?.node_type),
                });
                const sourceSummary = endpointSummary(source, edge.source_node_id);
                const targetSummary = endpointSummary(target, edge.target_node_id);
                const questionEndpoint = [source, target].find((node) => String(node?.node_type ?? "").toUpperCase() === "DECISION_QUESTION");
                const decisionEndpoint = [source, target].find((node) => ["DECISION_DIMENSION", "REQUIREMENT", "KEY_FINDING", "SUPPORTING_FINDING"].includes(String(node?.node_type ?? "").toUpperCase()));
                const statusExplanation = unresolved
                  ? "Candidate only. The relationship is not an established dependency until the endpoints and basis are resolved."
                  : conflicted
                    ? "Conflicting declarations or evidence require review before this relationship can support reliance."
                    : structural
                      ? "Structural assessment link. It describes the assessment structure and does not prove the claim or requirement is true."
                      : matchedRegistryObjectIds.length
                        ? "An exact Registry reference is recorded. Eligibility, temporal scope, and sufficiency must still be assessed independently."
                        : "No matched Registry object is attached to this relationship. Review its recorded basis before treating it as evidence lineage.";
                const endpointContexts = [
                  { label: "Source context", node: source },
                  { label: "Target context", node: target },
                ].map(({ label, node }) => ({ label, facts: graphEndpointFacts(node, displayTimezone) })).filter((item) => item.facts.length > 0);
                return <article key={String(edge.edge_id)} className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm transition-colors hover:border-slate-300">
                  <div className="grid grid-cols-1 gap-2 border-b border-slate-200 bg-white p-3 md:grid-cols-[minmax(0,1fr)_minmax(100px,auto)_minmax(0,1fr)] md:items-stretch">
                    <div className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Source</div>
                      <div className="mt-1 break-words text-sm font-semibold leading-5 text-slate-900">{sourceSummary.label}</div>
                      <div className="mt-1 text-xs text-slate-500">{sourceSummary.kind}</div>
                    </div>
                    <div className="flex min-w-0 flex-col items-center justify-center gap-1 py-1 text-center">
                      <span className="text-lg font-semibold leading-none text-slate-400" aria-hidden="true">→</span>
                      <span className="max-w-full break-words rounded-md border border-blue-100 bg-blue-50 px-2 py-1 text-[11px] font-semibold leading-4 text-blue-900">{relationshipTypeLabel(type)}</span>
                      <Badge value={friendlyEvidenceStatus(status)} tone={tone} />
                    </div>
                    <div className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Target</div>
                      <div className="mt-1 break-words text-sm font-semibold leading-5 text-slate-900">{targetSummary.label}</div>
                      <div className="mt-1 text-xs text-slate-500">{targetSummary.kind}</div>
                    </div>
                  </div>

                  <div className="space-y-3 p-3">
                    <section className={`rounded-lg border p-3 ${unresolved ? "border-amber-200 bg-amber-50/70" : conflicted ? "border-red-200 bg-red-50/70" : "border-slate-200 bg-white"}`} aria-label="Relationship state and boundary">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h6 className="text-xs font-semibold text-slate-800">Relationship state and boundary</h6>
                        {unresolved ? <span className="rounded-md border border-amber-200 bg-white px-2 py-1 text-[10px] font-semibold text-amber-900">Candidate · Not established</span> : conflicted ? <span className="rounded-md border border-red-200 bg-white px-2 py-1 text-[10px] font-semibold text-red-900">Conflict · Review required</span> : structural ? <span className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[10px] font-semibold text-slate-700">Structural link</span> : null}
                      </div>
                      <p className="mt-1 break-words text-sm leading-6 text-slate-700">{statusExplanation}</p>
                    </section>

                    <section className="rounded-lg border border-slate-200 bg-white p-3" aria-label="What this relationship establishes">
                      <h6 className="text-xs font-semibold text-slate-800">What this relationship establishes</h6>
                      <p className="mt-1 break-words text-sm leading-6 text-slate-700">{relationshipMeaning(edgeRecord)}</p>
                      {edge.qualification ? <div className="mt-3 rounded-md border border-slate-200 bg-slate-50 p-3"><div className="text-[11px] font-semibold text-slate-600">Qualification and limits</div><p className="mt-1 break-words text-sm leading-5 text-slate-700">{displayText(edge.qualification)}</p></div> : null}
                    </section>

                    <section className="rounded-lg border border-slate-200 bg-white p-3" aria-label="Evidence and relationship basis">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div>
                          <h6 className="text-xs font-semibold text-slate-800">Evidence and relationship basis</h6>
                          <p className="mt-1 text-xs leading-5 text-slate-600">Exact object references are shown separately from the interpretation of the edge.</p>
                        </div>
                        <span className={`rounded-md border px-2 py-1 text-[10px] font-semibold ${matchedRegistryObjectIds.length ? "border-emerald-200 bg-emerald-50 text-emerald-900" : unresolved || conflicted ? "border-amber-200 bg-amber-50 text-amber-900" : "border-slate-200 bg-slate-50 text-slate-700"}`}>{matchedRegistryObjectIds.length} matched Registry record{matchedRegistryObjectIds.length === 1 ? "" : "s"}</span>
                      </div>
                      {matchedRegistryObjectIds.length ? <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">{matchedRegistryObjectIds.map((id) => <div key={id} className="min-w-0 rounded-md border border-emerald-200 bg-emerald-50/50 p-2.5"><div className="break-all font-mono text-[11px] leading-4 text-slate-800">{id}</div><button type="button" onClick={() => { onSelectRegistryObject(id); onSelectTimelineEvent(null); onSelectGraphNode(null); }} className="mt-2 rounded-md border border-emerald-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-emerald-900 hover:bg-emerald-100">Inspect Registry record</button></div>)}</div>
                        : <p className={`mt-3 rounded-md border p-3 text-sm leading-5 ${unresolved || conflicted ? "border-amber-200 bg-amber-50 text-amber-900" : "border-slate-200 bg-slate-50 text-slate-700"}`}>{structural ? "No Registry evidence is required for this structural link; it describes assessment structure only." : unresolved ? "No exact Registry object match is established for this candidate." : conflicted ? "Registry reference or relationship conflict requires investigation." : "No matched Registry object is attached to this edge. Review the recorded basis before treating it as evidence lineage."}</p>}
                      {edge.basis ? <div className="mt-3 rounded-md border border-slate-200 bg-slate-50 p-3"><div className="text-[11px] font-semibold text-slate-600">Relationship basis</div><p className="mt-1 break-words text-sm leading-5 text-slate-700">{displayText(edge.basis)}</p></div> : null}
                    </section>

                    {questionEndpoint || decisionEndpoint ? <section className="grid gap-3 md:grid-cols-2" aria-label="Decision context">
                      {questionEndpoint ? <div className="min-w-0 rounded-lg border border-blue-200 bg-blue-50/60 p-3"><div className="text-[10px] font-semibold uppercase tracking-[0.1em] text-blue-800">Related decision question</div><p className="mt-1 break-words text-sm leading-5 text-slate-800">{displayText(questionEndpoint.label)}</p></div> : null}
                      {decisionEndpoint ? <div className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-3"><div className="text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-600">Related decision or requirement</div><p className="mt-1 break-words text-sm leading-5 text-slate-800">{displayText(decisionEndpoint.label)}</p></div> : null}
                    </section> : null}

                    {endpointContexts.length ? <details className="rounded-lg border border-slate-200 bg-white"><summary className="cursor-pointer px-3 py-2.5 text-xs font-semibold text-slate-700">Endpoint context and temporal facts</summary><div className="grid gap-3 border-t border-slate-200 bg-slate-50 p-3 md:grid-cols-2">{endpointContexts.map(({ label, facts }) => <div key={label} className="min-w-0 rounded-md border border-slate-200 bg-white p-3"><div className="text-[11px] font-semibold text-slate-700">{label}</div><ul className="mt-2 space-y-1.5">{facts.map((fact) => <li key={fact} className="break-words text-xs leading-5 text-slate-600">{displayText(fact)}</li>)}</ul></div>)}</div></details> : null}

                    <details className="rounded-lg border border-slate-200 bg-white">
                      <summary className="cursor-pointer px-3 py-2.5 text-xs font-semibold text-slate-700">Technical identifiers and lineage</summary>
                      <div className="grid gap-2 border-t border-slate-200 bg-slate-50 p-3 sm:grid-cols-2">
                        <TechnicalIdentifier label="Source object identifier" value={edge.source_node_id} />
                        <TechnicalIdentifier label="Target object identifier" value={edge.target_node_id} />
                        <TechnicalIdentifier label="Relationship basis" value={edge.basis ?? "Not supplied"} />
                        <TechnicalIdentifier label="Full matched Registry identifiers" value={matchedRegistryObjectIds.length ? matchedRegistryObjectIds : "No exact Registry IDs supplied"} />
                        <TechnicalIdentifier label="Claim reference" value={edge.claim_ref ?? graph.claim_ref} />
                        <TechnicalIdentifier label="Question references" value={edge.question_refs} />
                        <TechnicalIdentifier label="Composite snapshot identifier" value={edge.composite_snapshot_id ?? graph.composite_snapshot_id} />
                        {temporalContext != null ? <TechnicalIdentifier label="Temporal validity" value={temporalContext} /> : null}
                      </div>
                    </details>
                  </div>
                </article>;
              })}
              {!shownEdges.length ? <div className="rounded-xl border border-dashed border-slate-300 bg-white p-5 text-sm leading-6 text-slate-600">No relationships match the current view and filters. Try another relationship view or clear the type and state filters. This is a filter result, not proof that no relationships exist in the snapshot.</div> : null}
            </div>
            {omittedEdges > 0 ? <div className="sticky bottom-0 z-10 border-t border-slate-200 bg-white/95 p-3 backdrop-blur"><button type="button" onClick={() => setVisibleEdgeCount((current) => Math.min(filteredEdges.length, current + 50))} className="w-full rounded-lg border border-blue-200 bg-blue-50 px-3 py-2.5 text-xs font-semibold text-blue-800 hover:bg-blue-100">Load next {Math.min(50, omittedEdges)} relationships · {omittedEdges} remaining</button></div> : null}
          </div>
        </div>
      </div>
    </div>
  );
}

/** Canonical question-linked intelligence view shared by all claim types. */
export function ClaimEvidenceIntelligencePanel({ value, workspaceTimezone }: { value: Record<string, unknown>; workspaceTimezone?: string }) {
  const questions = value.questions && typeof value.questions === "object"
    ? value.questions as Record<string, unknown> : {};
  const scope = value.scope && typeof value.scope === "object"
    ? value.scope as Record<string, unknown> : {};
  const summary = value.requirement_summary && typeof value.requirement_summary === "object"
    ? value.requirement_summary as Record<string, unknown> : {};
  const decisionSummary = value.decision_summary && typeof value.decision_summary === "object"
    ? value.decision_summary as Record<string, unknown> : {};
  const assessmentContract = value.assessment_contract && typeof value.assessment_contract === "object"
    ? value.assessment_contract as Record<string, unknown> : {};
  const assessmentCriteria = assessmentContract.assessment_criteria && typeof assessmentContract.assessment_criteria === "object"
    ? assessmentContract.assessment_criteria as Record<string, unknown> : {};
  const profileLens = assessmentCriteria.profile_specific_lens && typeof assessmentCriteria.profile_specific_lens === "object"
    ? assessmentCriteria.profile_specific_lens as Record<string, unknown> : {};
  const evidenceContract = assessmentContract.evidence_contract && typeof assessmentContract.evidence_contract === "object"
    ? assessmentContract.evidence_contract as Record<string, unknown> : {};
  const sections = value.sections && typeof value.sections === "object"
    ? value.sections as Record<string, unknown> : {};
  const evidenceTimelineSection = sections.evidence_timeline && typeof sections.evidence_timeline === "object"
    ? sections.evidence_timeline as Record<string, unknown> : {};
  const payloadDisplayTimezone = typeof evidenceTimelineSection.display_timezone === "string" && evidenceTimelineSection.display_timezone.trim()
    ? evidenceTimelineSection.display_timezone.trim() : undefined;
  // The V2 materialized timeline contract is authoritative. The optional
  // prop is only a same-snapshot fallback; it is no longer populated from V1.
  const timelineDisplayTimezone = payloadDisplayTimezone || workspaceTimezone?.trim() || "Africa/Dar_es_Salaam";
  const [selectedRegistryObjectId, setSelectedRegistryObjectId] = useState<string | null>(null);
  const [selectedTimelineEventId, setSelectedTimelineEventId] = useState<string | null>(null);
  const [selectedGraphNodeId, setSelectedGraphNodeId] = useState<string | null>(null);
  const graphSection = sections.relationship_dependencies && typeof sections.relationship_dependencies === "object"
    ? sections.relationship_dependencies as Record<string, unknown> : {};
  const relationshipGraph = graphSection.graph && typeof graphSection.graph === "object"
    ? graphSection.graph as RelationshipGraphRecord : {};
  const snapshotCandidate = value.composite_snapshot_id ?? relationshipGraph.composite_snapshot_id;
  const compositeSnapshotId = typeof snapshotCandidate === "string" ? snapshotCandidate : "";
  const contextCandidate = value.snapshot_context ?? relationshipGraph.snapshot_context;
  const snapshotContext = typeof contextCandidate === "string" ? contextCandidate : "SNAPSHOT_ID_NOT_SUPPLIED";
  const requirements = Array.isArray(value.requirement_assessments)
    ? value.requirement_assessments.filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object")) : [];
  const textValue = (candidate: unknown, fallback = "Not supplied") =>
    typeof candidate === "string" && candidate.trim() ? candidate.trim() : fallback;
  // Sentence-case only in assessment subsections; the Traceability subsection
  // deliberately keeps its existing labels and rendering as a regression boundary.
  const assessmentStatus = (candidate: unknown) => {
    const raw = String(candidate ?? "NOT_DETERMINED").trim();
    const label = friendlyEvidenceStatus(raw);
    if (!label) return "Not determined";
    const cased = assessmentNarrative(label);
    return cased.charAt(0).toUpperCase() + cased.slice(1);
  };
  const evidenceClassLabel = (candidate: unknown) => labelize(String(candidate ?? "").replace(/[-_]+/g, " "));
  const requirementLabels = requirements.reduce<Record<string, string>>((labels, item) => {
    const id = String(item.requirement_id ?? "");
    if (id) labels[id] = textValue(item.title ?? item.dimension_key, labelize(id.split(".").pop() ?? id));
    return labels;
  }, {});
  const listValue = (candidate: unknown): string[] =>
    Array.isArray(candidate)
      ? Array.from(new Set(candidate.map((entry) => textValue(entry, "")).filter(Boolean)))
      : typeof candidate === "string" && candidate.trim() ? [candidate.trim()] : [];
  const periodPart = (candidate: unknown, timezoneState?: unknown) => {
    const raw = textValue(candidate, "Not supplied");
    if (raw === "Not supplied") return raw;
    if (/^\d{1,2}:\d{2}(?::\d{2})?(?:\s*[A-Z]{2,5})?$/i.test(raw)) {
      return `${raw} (date not supplied)`;
    }
    return formatUiDateTime(raw, timelineDisplayTimezone, typeof timezoneState === "string" ? timezoneState : undefined);
  };
  const periodDetails = (period: unknown) => {
    if (!period || typeof period !== "object") {
      return { start: "Not supplied", end: "Not supplied", warning: "Period boundaries were not supplied." };
    }
    const entry = period as Record<string, unknown>;
    const temporalQuality = String(entry.timezone_state ?? "").toUpperCase();
    const warning = temporalQuality === "MIXED_EXPLICIT_AND_UNQUALIFIED_TIME" || temporalQuality === "MIXED_DATE_ONLY_AND_UNQUALIFIED_TIME" || temporalQuality === "MIXED_DATE_ONLY_AND_EXPLICIT_TIME" ? "Mixed temporal precision; precise ordering remains unresolved."
      : temporalQuality === "TIMEZONE_NOT_PROVIDED_BY_SOURCE" ? "Timezone was not provided by the source."
      : temporalQuality === "DATE_ONLY_NO_INSTANT" ? "Calendar dates only; no instant is inferred." : "";
    return {
      start: periodPart(entry.start, entry.timezone_state),
      end: periodPart(entry.end, entry.timezone_state),
      warning,
    };
  };
  const declaredPeriod = periodDetails(scope.declared_period);
  const observedEvidencePeriod = periodDetails(scope.observed_evidence_period);
  const canonicalQuestion = textValue(questions.canonical_question, "Canonical TTL question unavailable.");
  const submittedQuestion = textValue(questions.submitted_question, "No submitted claim question was recovered from the authoring contract.");
  const effectiveQuestion = textValue(questions.effective_decision_question, canonicalQuestion);
  const alignmentState = textValue(questions.alignment_state, "QUESTION_ALIGNMENT_NOT_ASSESSED").toUpperCase();
  const alignmentPending = alignmentState === "REQUIRES_PROFILE_ALIGNMENT";
  const alignmentUnavailable = alignmentState.startsWith("AUTHORING_CONTRACT_");
  const alignmentTone = alignmentPending || alignmentUnavailable ? "warning" : alignmentState.includes("ALIGNS") || alignmentState.includes("EXPLICIT_EFFECTIVE") ? "success" : "neutral";
  const alignmentLabel = alignmentPending ? "Profile alignment required" : assessmentStatus(alignmentState);
  const effectiveState = textValue(questions.effective_question_state, alignmentPending ? "PROVISIONAL_PENDING_PROFILE_ALIGNMENT" : "GOVERNED");
  const evaluatedCount = Number(summary.evaluated_requirement_count ?? 0);
  const totalRequirements = Number(summary.profile_requirement_count ?? requirements.length);
  const sectionGroups: Array<{ id: string; title: string; description: string; sections: Array<[string, string]> }> = [
    { id: "decision_intelligence", title: "DECISION INTELLIGENCE", description: "Prioritized claim-specific conclusions, supporting observations, requirement linkage and the consequences for reliance.", sections: [["key_findings", "Key Findings"], ["strengths", "Supporting Findings"]] },
    { id: "evidence_quality", title: "EVIDENCE QUALITY", description: "Evidence states, source/period gaps, observed control stages and evidence-grounded risk signals. A missing record is not automatically a failed control.", sections: [["weaknesses_limitations", "Weaknesses and Limitations"], ["observed_controls", "Observed Controls"], ["observed_risks", "Observed Risks"]] },
    { id: "continuous_assurance", title: "CONTINUOUS ASSURANCE", description: "What may need reassessment, which changes are actually observed, why the impact matters and what traceable follow-up is proposed. Historical snapshots remain unchanged.", sections: [["revalidation_impact", "Revalidation Implications"], ["follow_up_actions", "Next Actions"], ["trust_drivers", "Trust Drivers"], ["revalidation_triggers", "Revalidation Triggers"], ["evidence_timeline", "Evidence Chronology"], ["relationship_dependencies", "Evidence and Dependency Lineage"]] },
  ];
  const alignmentLimitation = textValue(questions.alignment_limitation, "");
  const evaluationBoundary = textValue(questions.evaluation_boundary, "The current profile only evaluates its declared requirements and evidence scope.");

  return (
    <section className="min-w-0 space-y-4 rounded-2xl border border-blue-200 bg-white p-4 shadow-sm lg:p-5" data-contract-version={String(value.schema_version ?? "unknown")}>
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-blue-800">Claim Evidence Intelligence</div>
          <h3 className="mt-1 text-lg font-semibold uppercase tracking-[0.04em] text-slate-950">QUESTION-TO-EVIDENCE ASSESSMENT</h3>
          <div className="mt-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">DETAILED INSTITUTIONAL FINDINGS &amp; LINEAGE</div>
          <p className="mt-2 max-w-4xl text-sm leading-5 text-slate-600">The effective question defines the assessment target; every conclusion must be limited to evaluated requirements and traceable evidence.</p>
        </div>
        <div className="flex max-w-full flex-wrap items-start gap-2">
          <Badge value="Assessment contract active" tone="info" />
          <Badge value={alignmentLabel} tone={alignmentTone} />
          <details className="max-w-full rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-[10px] text-slate-600">
            <summary className="cursor-pointer font-semibold">View assessment snapshot details</summary>
            <div className="mt-2 max-w-[min(36rem,80vw)] break-all font-mono leading-5">{compositeSnapshotId || snapshotContext}</div>
            <div className="mt-1 text-slate-500">Contract version: {labelize(value.schema_version ?? "UNVERSIONED")}</div>
          </details>
        </div>
      </header>

      <section data-section-group="assessment" className="min-w-0 space-y-4 rounded-2xl border border-slate-200 bg-slate-50/60 p-3 lg:p-4">
        <div className="mb-1 flex flex-wrap items-start justify-between gap-3"><div><div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-blue-800">01 · ASSESSMENT</div><p className="mt-1 max-w-4xl text-xs leading-5 text-slate-600">Assessment scope, requirement coverage and evidence sufficiency are distinct. The status above applies to question/profile alignment.</p></div><div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-600"><span className="font-semibold text-slate-800">Profile dimensions:</span> {totalRequirements} · <span className="font-semibold text-slate-800">Assessed:</span> {evaluatedCount}</div></div>
      {Object.keys(decisionSummary).length ? (
        <section className="overflow-hidden rounded-xl border border-slate-200 bg-white" data-testid="cil-decision-summary">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 bg-slate-50 px-4 py-3">
            <div className="min-w-0">
              <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Current assessment</div>
              <h4 className="mt-1 text-sm font-semibold text-slate-950">{assessmentStatus(decisionSummary.state ?? textValue(decisionSummary.title, "Assessment summary"))}</h4>
            </div>
            <Badge value={assessmentStatus(decisionSummary.state ?? "NOT_DETERMINED")} tone={String(decisionSummary.state ?? "").includes("PROVISIONAL") || String(decisionSummary.state ?? "").includes("LIMITED") || String(decisionSummary.state ?? "").includes("CONFLICT") || String(decisionSummary.state ?? "").includes("INSUFFICIENT") ? "warning" : String(decisionSummary.state ?? "").includes("SUPPORTED") ? "success" : "neutral"} />
          </div>
          <div className="p-4">
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <div className="rounded-xl border border-slate-200 bg-white p-3"><div className="text-xs text-slate-500">Applicable requirements assessed</div><div className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{Number(decisionSummary.evaluated_applicable_requirement_count ?? 0)} <span className="text-sm font-normal text-slate-500">of {Number(decisionSummary.applicable_requirement_count ?? 0)}</span></div><div className="mt-1 text-[11px] leading-4 text-slate-500">Only requirements applicable to this claim and scope.</div></div>
              <div className="rounded-xl border border-slate-200 bg-white p-3"><div className="text-xs text-slate-500">Profile dimensions assessed</div><div className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{evaluatedCount} <span className="text-sm font-normal text-slate-500">of {totalRequirements}</span></div><div className="mt-1 text-[11px] leading-4 text-slate-500">All dimensions declared by the selected profile.</div></div>
              <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3"><div className="text-xs text-amber-900">Requirements with evidence-class gaps</div><div className="mt-1 text-xl font-semibold tabular-nums text-amber-950">{Number(decisionSummary.requirements_with_missing_expected_classes ?? 0)}</div><div className="mt-1 text-[11px] leading-4 text-amber-900">Representation and eligibility are assessed separately below.</div></div>
              <div className="rounded-xl border border-slate-200 bg-white p-3"><div className="text-xs text-slate-500">Registry population observed</div><div className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{Number(decisionSummary.observed_registry_object_count ?? scope.observed_registry_object_count ?? 0)}</div><div className="mt-1 text-[11px] leading-4 text-slate-500">Population context only; not a sufficiency score.</div></div>
            </div>
            <p className="mt-3 rounded-lg border border-blue-100 bg-blue-50/60 px-3 py-2 text-[11px] leading-5 text-blue-900">The two denominators answer different questions. Applicable coverage measures the claim-and-scope assessment; profile coverage includes every declared profile dimension. Neither number indicates that the supporting evidence is eligible or sufficient.</p>
            <details className="mt-3 rounded-lg border border-slate-200 bg-white px-3 py-2"><summary className="cursor-pointer text-xs font-semibold text-slate-700">Read the assessment rationale</summary><p className="mt-2 max-w-5xl text-sm leading-6 text-slate-700">{displayText(textValue(decisionSummary.summary, "No claim-level synthesis was supplied by the backend projection."))}</p></details>
            <p className="mt-3 text-[11px] leading-5 text-slate-500">The synthesis summarizes this profile evaluation only. It does not replace TVS, TPS, DAS or Temporal Trust outputs, and does not certify the entire claim.</p>
          </div>
        </section>
      ) : null}

      <div className="grid min-w-0 gap-3 lg:grid-cols-2">
        <article className="min-w-0 rounded-xl border border-slate-200 bg-slate-50 p-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Canonical TTL question</div>
          <p className="mt-2 break-words text-sm leading-6 text-slate-900">{canonicalQuestion}</p>
          <div className="mt-3 text-[11px] leading-4 text-slate-500">Governed by the selected claim-type profile.</div>
        </article>
        <article className="min-w-0 rounded-xl border border-blue-200 bg-blue-50/60 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-blue-800">Effective decision question</div>
            <Badge value={assessmentStatus(effectiveState)} tone={alignmentPending || alignmentUnavailable ? "warning" : "info"} />
          </div>
          <p className="mt-2 break-words text-sm leading-6 text-slate-950">{effectiveQuestion}</p>
          <div className="mt-3 text-[11px] leading-4 text-slate-600">This question is the current assessment target. Pending alignment means profile evaluations do not certify every clause in the submitted question.</div>
        </article>
      </div>

      <details className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-2 bg-slate-50 px-4 py-3">
          <span className="text-sm font-semibold text-slate-800">Submitted question, alignment and provenance</span>
          <Badge value={alignmentLabel} tone={alignmentTone} />
        </summary>
        <div className="grid gap-3 border-t border-slate-200 p-4 lg:grid-cols-2">
          <div className="min-w-0">
            <div className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Submitted claim question</div>
            <p className="mt-2 break-words text-sm leading-6 text-slate-800">{submittedQuestion}</p>
          </div>
          <div className="min-w-0 space-y-3">
            <TechnicalIdentifier label="Alignment state" value={alignmentState} />
            <TechnicalIdentifier label="Authoring contract status" value={questions.authoring_contract_status ?? "NOT_SUPPLIED"} />
            {alignmentLimitation ? (
              <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950">{displayText(alignmentLimitation)}</div>
            ) : null}
            {(alignmentPending || alignmentUnavailable) ? (
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs leading-5 text-slate-700">{displayText(evaluationBoundary)}</div>
            ) : null}
          </div>
        </div>
      </details>

      <div className="grid min-w-0 grid-cols-1 gap-3 md:grid-cols-2" data-testid="assessment-period-and-coverage-cards">
        <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-3" data-testid="declared-claim-period">
          <div className="text-xs font-medium text-slate-600">Declared Claim Period</div>
          <div className="mt-2 grid min-w-0 grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2">
            <div className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-2.5">
              <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">START</div>
              <div className="mt-1 break-words text-xs font-semibold leading-5 text-slate-900">{declaredPeriod.start}</div>
            </div>
            <span aria-hidden="true" className="text-lg font-semibold text-blue-700">→</span>
            <div className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-2.5">
              <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">END</div>
              <div className="mt-1 break-words text-xs font-semibold leading-5 text-slate-900">{declaredPeriod.end}</div>
            </div>
          </div>
          {declaredPeriod.warning ? <p className="mt-2 text-[10px] leading-4 text-amber-800">{declaredPeriod.warning}</p> : null}
        </div>
        <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-3" data-testid="observed-evidence-period">
          <div className="text-xs font-medium text-slate-600">Observed Evidence Period</div>
          <div className="mt-2 grid min-w-0 grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2">
            <div className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-2.5">
              <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">START</div>
              <div className="mt-1 break-words text-xs font-semibold leading-5 text-slate-900">{observedEvidencePeriod.start}</div>
            </div>
            <span aria-hidden="true" className="text-lg font-semibold text-blue-700">→</span>
            <div className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-2.5">
              <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">END</div>
              <div className="mt-1 break-words text-xs font-semibold leading-5 text-slate-900">{observedEvidencePeriod.end}</div>
            </div>
          </div>
          {observedEvidencePeriod.warning ? <p className="mt-2 text-[10px] leading-4 text-amber-800">{observedEvidencePeriod.warning}</p> : null}
        </div>
        <TechnicalIdentifier label="Profile requirements" value={totalRequirements} />
        <TechnicalIdentifier label="Requirements with assessments" value={`${evaluatedCount} / ${totalRequirements}`} />
      </div>

      <details className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-2 bg-slate-50 px-4 py-3">
          <span className="text-sm font-semibold text-slate-800">Requirement assessments</span>
          <span className="text-xs text-slate-500">{requirements.length} profile dimensions · assessment presence is not the same as sufficiency</span>
        </summary>
        {requirements.length ? (
          <div className="overflow-x-auto border-t border-slate-200">
            <table className="min-w-full border-collapse text-left text-sm">
              <thead className="bg-slate-100 text-slate-600"><tr>
                <th className="min-w-[14rem] px-4 py-3 font-semibold">Requirement</th><th className="min-w-[12rem] px-4 py-3 font-semibold">Assessment</th><th className="min-w-[22rem] px-4 py-3 font-semibold">Evidence coverage</th><th className="min-w-[18rem] px-4 py-3 font-semibold">Next action</th>
              </tr></thead>
              <tbody>{requirements.map((item, index) => {
                const expected = listValue(item.expected_evidence_types);
                const observed = listValue(item.observed_evidence_types);
                const coverage = item.evidence_coverage && typeof item.evidence_coverage === "object" ? item.evidence_coverage as Record<string, unknown> : {};
                const classDetails = Array.isArray(coverage.class_details) ? coverage.class_details.filter((entry): entry is Record<string, unknown> => Boolean(entry && typeof entry === "object")) : [];
                const expectedCount = Number(coverage.expected_class_count ?? expected.length);
                const observedCount = Number(coverage.observed_expected_class_count ?? coverage.represented_class_count ?? expected.filter((kind) => observed.some((present) => present.toUpperCase() === kind.toUpperCase())).length);
                const eligibilityState = String(coverage.eligibility_state ?? item.evidence_eligibility_state ?? "NOT_ESTABLISHED").toUpperCase();
                const eligibleRaw = coverage.eligible_expected_class_count ?? coverage.eligible_class_count;
                const eligibilityKnown = eligibleRaw !== null && eligibleRaw !== undefined && !["NOT_ESTABLISHED", "UNKNOWN", "UNAVAILABLE", "NOT_SUPPLIED", "NOT_EVALUATED"].includes(eligibilityState);
                const eligibleCount = eligibilityKnown ? Number(eligibleRaw) : null;
                const missingObserved = Array.isArray(coverage.missing_observed_classes) ? coverage.missing_observed_classes.map(String) : Array.isArray(coverage.missing_expected_classes) ? coverage.missing_expected_classes.map(String) : expected.filter((kind) => !observed.some((present) => present.toUpperCase() === kind.toUpperCase()));
                const missingEligible = Array.isArray(coverage.missing_eligible_classes) ? coverage.missing_eligible_classes.map(String) : null;
                const disposition = item.evidence_disposition && typeof item.evidence_disposition === "object" ? item.evidence_disposition as Record<string, unknown> : {};
                const dispositionRows = ([
                  ["Conflicting classes", disposition.conflicted_classes],
                  ["Stale or superseded classes", disposition.stale_classes],
                  ["Insufficient classes", disposition.insufficient_classes],
                  ["Observed but not eligible", disposition.observed_not_eligible_classes],
                  ["Eligibility unknown", disposition.eligibility_unknown_classes],
                ] as Array<[string, unknown]>).filter(
                  (entry): entry is [string, unknown] => Array.isArray(entry[1]) && (entry[1] as unknown[]).length > 0,
                );
                const lineageState = String(item.evidence_lineage_state ?? "NO_EXPLICIT_EVIDENCE_LINEAGE_SUPPLIED");
                const lineageLabel = lineageState === "EXACT_OBJECT_LINEAGE_MATCHED" ? "Exact object lineage" : lineageState === "EXPLICIT_OBJECT_REFERENCE_UNRESOLVED" ? "Object reference unresolved" : lineageState === "CLASS_LEVEL_OR_ANALYTICAL_LINEAGE_ONLY" ? "Class / analytical lineage only" : "No explicit lineage";
                return (
                  <tr key={String(item.requirement_id ?? index)} className="border-t border-slate-200 align-top even:bg-slate-50/50">
                    <td className="px-4 py-4"><div className="font-semibold text-slate-950">{displayText(item.title ?? item.dimension_key)}</div><div className="mt-1 text-xs leading-5 text-slate-600">{displayText(item.description ?? "")}</div><div className="mt-2 flex flex-wrap gap-1.5"><Badge value={friendlyEvidenceStatus(item.applicability_state ?? "NOT_EVALUATED")} tone={item.applicability_state === "APPLICABLE" ? "info" : "neutral"} /><Badge value={lineageLabel} tone={lineageState === "EXACT_OBJECT_LINEAGE_MATCHED" ? "success" : lineageState === "EXPLICIT_OBJECT_REFERENCE_UNRESOLVED" ? "warning" : "neutral"} /></div><details className="mt-2"><summary className="cursor-pointer text-[11px] font-semibold text-slate-500">Technical requirement ID</summary><code className="mt-1 block break-all text-[11px] text-slate-600">{String(item.requirement_id ?? "ID not supplied")}</code></details></td>
                    <td className="px-4 py-4"><div className="font-semibold text-slate-900">{assessmentStatus(item.assessment_state)}</div><div className="mt-1 text-xs text-slate-600">Evidence state: {assessmentStatus(item.evidence_state)}</div>{item.evidence_state_qualification || item.evidence_state_basis ? <p className="mt-2 text-xs leading-5 text-slate-600">{displayText(item.evidence_state_qualification ?? item.evidence_state_basis)}</p> : null}{item.interpretation && typeof item.interpretation === "object" && (item.interpretation as Record<string, unknown>).conclusion ? <p className="mt-2 text-xs leading-5 text-slate-700">{displayText((item.interpretation as Record<string, unknown>).conclusion)}</p> : null}
                      <details className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-2.5">
                        <summary className="cursor-pointer text-[11px] font-semibold uppercase tracking-wide text-slate-700">Why this result?</summary>
                        <div className="mt-2 space-y-2 text-xs leading-5 text-slate-700">
                          {item.assessment_result && typeof item.assessment_result === "object" ? <>
                            <div><span className="font-semibold">Outcome: </span>{displayText((item.assessment_result as Record<string, unknown>).outcome ?? "NOT_SUPPLIED")}</div>
                            <div><span className="font-semibold">Conclusion: </span>{displayText((item.assessment_result as Record<string, unknown>).conclusion ?? "No requirement-level conclusion supplied by the current projection.")}</div>
                            <div><span className="font-semibold">Evidence boundary: </span>{displayText((item.assessment_result as Record<string, unknown>).evidence_boundary ?? "Not supplied")}</div>
                            <div><span className="font-semibold">Next step: </span>{displayText((item.assessment_result as Record<string, unknown>).next_step ?? "No requirement-specific next step supplied.")}</div>
                          </> : <div>Structured requirement conclusion was not exposed by the current projection.</div>}
                          <div><span className="font-semibold">Mapping state: </span>{displayText(disposition.mapping_state ?? "NOT_EXPOSED_BY_CURRENT_PROJECTION")}</div>
                          <div><span className="font-semibold">Eligibility state: </span>{displayText(disposition.eligibility_state ?? eligibilityState)}</div>
                          {dispositionRows.map(([label, values]) => <div key={label}><span className="font-semibold">{label}: </span>{listValue(values).map(evidenceClassLabel).join(", ")}</div>)}
                          {disposition.source_basis ? <div className="text-[11px] text-slate-500">Disposition source: {displayText(disposition.source_basis)}</div> : null}
                          <div><span className="font-semibold">Matched Registry object IDs: </span>{listValue(item.matched_registry_object_ids).join(", ") || "No exact object-level reference supplied."}</div>
                          {listValue(item.unresolved_registry_object_reference_tokens).length ? <div className="text-amber-800"><span className="font-semibold">Unresolved object references: </span>{listValue(item.unresolved_registry_object_reference_tokens).join(", ")}</div> : null}
                        </div>
                      </details>
                    </td>
                    <td className="px-4 py-4"><div className="grid grid-cols-2 gap-2"><div className="rounded-lg border border-slate-200 bg-white p-2.5"><div className="text-[11px] text-slate-500">Observed classes</div><div className="mt-1 font-semibold tabular-nums text-slate-900">{observedCount} of {expectedCount}</div></div><div className="rounded-lg border border-slate-200 bg-white p-2.5"><div className="text-[11px] text-slate-500">Eligible classes</div><div className="mt-1 font-semibold tabular-nums text-slate-900">{eligibilityKnown ? `${eligibleCount} of ${expectedCount}` : "Not established"}</div></div></div>
                      {expectedCount === 0 ? <p className="mt-2 text-xs leading-5 text-amber-800">No expected evidence-class contract is declared for this requirement.</p> : null}
                      {classDetails.length ? <div className="mt-3 overflow-hidden rounded-lg border border-slate-200 bg-white"><div className="grid grid-cols-[minmax(6rem,1fr)_5.5rem_5.5rem] gap-2 border-b border-slate-200 bg-slate-50 px-3 py-2 text-[10px] font-semibold uppercase tracking-wide text-slate-500"><span>Required class</span><span>Observed</span><span>Eligible</span></div>{classDetails.map((detail, classIndex) => <div key={`${String(detail.class_name ?? classIndex)}`} className="grid grid-cols-[minmax(6rem,1fr)_5.5rem_5.5rem] gap-2 border-t border-slate-100 px-3 py-2 text-xs first:border-t-0"><span className="break-words text-slate-800">{evidenceClassLabel(detail.class_name)}</span><span className={detail.observed ? "text-slate-800" : "text-amber-800"}>{detail.observed ? "Present" : "Not represented"}</span><span className={detail.eligible === true ? "text-emerald-700" : detail.eligible === false ? "text-amber-800" : "text-slate-500"}>{detail.eligible === true ? "Eligible" : detail.eligible === false ? "Not eligible" : "Unknown"}</span></div>)}</div> : <div className="mt-2 flex flex-wrap gap-2"><span className="text-xs text-slate-500">Expected: {expected.map(evidenceClassLabel).join(", ") || "not declared"}</span><span className="text-xs text-slate-500">Observed: {observed.map(evidenceClassLabel).join(", ") || "none represented"}</span></div>}
                      {missingObserved.length ? <p className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-950">Not represented in this mapped population: {missingObserved.map(evidenceClassLabel).join(", ")}. This does not establish that those source records do not exist elsewhere.</p> : null}
                      {eligibilityKnown && missingEligible && missingEligible.length ? <p className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-950">No eligible support is established for: {missingEligible.map(evidenceClassLabel).join(", ")}.</p> : !eligibilityKnown && expectedCount > 0 ? <p className="mt-2 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs leading-5 text-slate-700">Eligibility cannot be determined from the current projection. Counts are not assumed to be zero.</p> : null}
                    </td>
                    <td className="px-4 py-4">{item.recommendation ? <p className="text-sm leading-6 text-slate-700">{displayText(item.recommendation)}</p> : <p className="text-xs leading-5 text-slate-500">No requirement-specific next action was supplied.</p>}</td>
                  </tr>
                );
              })}</tbody>
            </table>
          </div>
        ) : <div className="border-t border-slate-200 p-4 text-sm text-slate-600">No profile requirements were exposed by the current claim-type profile.</div>}
      </details>

      <details className="overflow-hidden rounded-xl border border-indigo-200 bg-white" data-testid="cil-profile-assessment-lens">
        <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-2 bg-indigo-50/60 px-4 py-3">
          <span className="text-sm font-semibold text-indigo-950">Claim-type assessment lens and criteria contract</span>
          <Badge value={textValue(profileLens.state, "LENS NOT SUPPLIED").replace(/_/g, " ")} tone={profileLens.state === "PROFILE_GUIDANCE_AVAILABLE" ? "info" : "warning"} />
        </summary>
        <div className="space-y-3 border-t border-indigo-100 p-4">
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Claim type lens</div><div className="mt-1 text-sm font-semibold text-slate-900">{textValue(profileLens.title, textValue(profileLens.claim_type, "No configured claim-type lens"))}</div><div className="mt-1 text-[11px] text-slate-500">Version {textValue(profileLens.lens_version, "not supplied")}</div></div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Assessment criteria</div><div className="mt-1 text-sm font-semibold text-slate-900">{textValue(assessmentCriteria.profile_version, textValue(assessmentContract.contract_version, "Not versioned"))}</div><div className="mt-1 text-[11px] text-slate-500">Review context, not a pass/fail result.</div></div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Evidence requirements</div><div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">{Number(evidenceContract.requirement_count ?? requirements.length)}</div><div className="mt-1 text-[11px] text-slate-500">Requirement and mapping states remain separate.</div></div>
          </div>
          {profileLens.assessment_focus ? <p className="rounded-lg border border-indigo-100 bg-indigo-50/50 p-3 text-sm leading-6 text-indigo-950">{displayText(profileLens.assessment_focus)}</p> : null}
          {Array.isArray(profileLens.assessment_questions) && profileLens.assessment_questions.length ? <div><div className="text-xs font-semibold text-slate-800">Claim-specific review questions</div><ol className="mt-2 list-decimal space-y-1 pl-5 text-xs leading-5 text-slate-700">{profileLens.assessment_questions.map((entry, lensIndex) => <li key={`${String(entry)}-${lensIndex}`}>{displayText(entry)}</li>)}</ol></div> : null}
          <div className="grid gap-3 lg:grid-cols-3">
            {([["Evidence review axes", profileLens.evidence_review_axes], ["Control review axes", profileLens.control_review_axes], ["Risk review axes", profileLens.risk_review_axes], ["Change review axes", profileLens.change_review_axes]] as Array<[string, unknown]>).map(([label, values]) => <div key={label} className="rounded-lg border border-slate-200 p-3"><div className="text-xs font-semibold text-slate-800">{label}</div><div className="mt-2 flex flex-wrap gap-1.5">{Array.isArray(values) && values.length ? values.map((entry, lensIndex) => <span key={`${String(entry)}-${lensIndex}`} className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] text-slate-700">{displayText(entry)}</span>) : <span className="text-xs text-slate-500">Not supplied by lens.</span>}</div></div>)}
          </div>
          <p className="text-[11px] leading-5 text-slate-500">{textValue(profileLens.boundary, "A profile lens supplies claim-specific review guidance only. It is not a finding, evidence item or verification result.")}</p>
          {Array.isArray(assessmentContract.boundaries) && assessmentContract.boundaries.length ? <details className="rounded-lg border border-slate-200 bg-slate-50 p-3"><summary className="cursor-pointer text-xs font-semibold text-slate-700">Assessment and reliance boundaries</summary><ul className="mt-2 list-disc space-y-1 pl-5 text-xs leading-5 text-slate-600">{assessmentContract.boundaries.map((entry, boundIndex) => <li key={`${String(entry)}-${boundIndex}`}>{displayText(entry)}</li>)}</ul></details> : null}
        </div>
      </details>

      </section>
      <div className="space-y-5">
        {sectionGroups.map((group, groupIndex) => (
          <section key={group.id} data-section-group={group.id} className="min-w-0 overflow-hidden rounded-2xl border border-slate-200 bg-slate-50/60 p-3 lg:p-4">
            <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-blue-800">{String(groupIndex + 2).padStart(2, "0")} · {group.title}</div>
                <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-600">{group.description}</p>
              </div>
            </div>
            <div className="space-y-2">
              {group.sections.map(([sectionKey, fallbackTitle]: [string, string]) => {
          const section = sections[sectionKey] && typeof sections[sectionKey] === "object" ? sections[sectionKey] as Record<string, unknown> : {};
          const sectionItemsSource = sectionKey === "follow_up_actions" ? value.follow_up_actions : section.items;
          const items = Array.isArray(sectionItemsSource) ? sectionItemsSource.filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object")) : [];
          const title = displayText(section.title ?? fallbackTitle);
          const description = displayText(textValue(section.purpose ?? section.description, sectionKey === "follow_up_actions" ? "Finding-linked follow-up guidance. Assignment, priority, closure and lifecycle authorization are only represented when supplied by an authorized workflow." : "Question-linked results from the current profile evaluation."));
          const openByDefault = sectionKey === "key_findings" || sectionKey === "evidence_timeline";
          const candidateCount = Number(section.unresolved_candidate_edge_count ?? 0);
          return (
            <details key={sectionKey} open={openByDefault} data-section-key={sectionKey} className="min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-white">
              <summary className="flex cursor-pointer list-none flex-wrap items-start justify-between gap-3 bg-slate-50 px-4 py-3 hover:bg-slate-100">
                <div className="min-w-0 flex-1">
                  <h4 className="text-sm font-semibold uppercase tracking-[0.045em] text-slate-900">{title}</h4>
                  <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-600">{description}</p>
                  {sectionKey === "relationship_dependencies" && candidateCount > 0 ? <p className="mt-1 text-xs leading-5 text-amber-800">{candidateCount} unresolved relationship candidate(s) are excluded from established relationships because object-level lineage did not match.</p> : null}
                  {items.length === 0 && (typeof section.empty_state_explanation === "string" && section.empty_state_explanation.trim() ? <p className="mt-2 rounded-md border border-slate-200 bg-white px-3 py-2 text-xs leading-5 text-slate-600">{displayText(section.empty_state_explanation)}</p> : sectionKey === "follow_up_actions" ? <p className="mt-2 rounded-md border border-slate-200 bg-white px-3 py-2 text-xs leading-5 text-slate-600">No structured next action was supplied by the current projection. CEI does not invent an owner, deadline, completion status or action outcome.</p> : sectionKey === "revalidation_impact" ? <p className="mt-2 rounded-md border border-slate-200 bg-white px-3 py-2 text-xs leading-5 text-slate-600">Revalidation impact was not evaluated or no impact record was supplied. This is not evidence that no material change occurred.</p> : null)}
                </div>
                <Badge value={`${items.length} ${items.length === 1 ? "item" : "items"}`} tone={items.length ? "info" : "neutral"} />
              </summary>
              {sectionKey === "evidence_timeline" ? (
                <TimelineSection
                  items={items as TimelineEventRecord[]}
                  summary={section.timeline_summary && typeof section.timeline_summary === "object" ? section.timeline_summary as Record<string, unknown> : {}}
                  displayTimezone={timelineDisplayTimezone}
                  declaredPeriod={scope.declared_period && typeof scope.declared_period === "object" ? scope.declared_period as Record<string, unknown> : undefined}
                  requirementLabels={requirementLabels}
                  selectedRegistryObjectId={selectedRegistryObjectId}
                  selectedTimelineEventId={selectedTimelineEventId}
                  onSelectRegistryObject={setSelectedRegistryObjectId}
                  onSelectTimelineEvent={setSelectedTimelineEventId}
                  onSelectGraphNode={setSelectedGraphNodeId}
                />
              ) : sectionKey === "relationship_dependencies" ? (
                <RelationshipGraphSection
                  graph={section.graph && typeof section.graph === "object" ? section.graph as RelationshipGraphRecord : { nodes: [], edges: [], summary: {} }}
                  displayTimezone={timelineDisplayTimezone}
                  selectedRegistryObjectId={selectedRegistryObjectId}
                  selectedTimelineEventId={selectedTimelineEventId}
                  selectedGraphNodeId={selectedGraphNodeId}
                  onSelectRegistryObject={setSelectedRegistryObjectId}
                  onSelectTimelineEvent={setSelectedTimelineEventId}
                  onSelectGraphNode={setSelectedGraphNodeId}
                />
              ) : items.length ? (
                <div className="divide-y divide-slate-100 border-t border-slate-200">
                  {items.map((item, index) => {
                    const inTraceability = sectionKey === "relationship_dependencies" || sectionKey === "evidence_timeline";
                    const titleRaw = textValue(item.display_title ?? item.title ?? item.trigger ?? item.relationship_family ?? item.finding_type, fallbackTitle);
                    const titleText = inTraceability ? displayText(titleRaw) : assessmentNarrative(titleRaw);
                    // A section's own observation is the primary narrative. The broad requirement evaluation stays in details only.
                    const body = item.display_summary ?? item.summary ?? item.text ?? item.observation ?? item.meaning ?? item.claim_question_evaluation ?? item.evaluation;
                    const requirementIds = listValue(item.requirement_ids);
                    const questionLinkPresent = Boolean(questions.effective_decision_question_ref && listValue(item.question_refs).includes(String(questions.effective_decision_question_ref)));
                    const evidenceBasis = item.evidence_basis_detail && typeof item.evidence_basis_detail === "object" ? item.evidence_basis_detail as Record<string, unknown> : {};
                    const fivePart = item.five_part_reasoning && typeof item.five_part_reasoning === "object" ? item.five_part_reasoning as Record<string, unknown> : {};
                    const evaluation = fivePart.evaluation_against_claim && typeof fivePart.evaluation_against_claim === "object" ? fivePart.evaluation_against_claim as Record<string, unknown> : {};
                    const limitation = fivePart.limitation_and_uncertainty && typeof fivePart.limitation_and_uncertainty === "object" ? fivePart.limitation_and_uncertainty as Record<string, unknown> : {};
                    const consequence = fivePart.consequence_and_next_step && typeof fivePart.consequence_and_next_step === "object" ? fivePart.consequence_and_next_step as Record<string, unknown> : {};
                    const matchedIds = listValue(item.matched_registry_object_ids ?? evidenceBasis.matched_registry_object_ids);
                    const lineageNote = textValue(item.limitation ?? item.qualification ?? evidenceBasis.qualification, "");
                    const materialFinding = item.finding_contract && typeof item.finding_contract === "object" ? item.finding_contract as Record<string, unknown> : {};
                    const contractObservation = materialFinding.observation && typeof materialFinding.observation === "object" ? materialFinding.observation as Record<string, unknown> : {};
                    const contractEvidence = materialFinding.evidence_basis && typeof materialFinding.evidence_basis === "object" ? materialFinding.evidence_basis as Record<string, unknown> : {};
                    const requirementDispositions = Array.isArray(contractEvidence.requirement_dispositions) ? contractEvidence.requirement_dispositions : [];
                    const contractEvidenceSummary = { ...contractEvidence };
                    delete contractEvidenceSummary.requirement_dispositions;
                    const contractEvaluation = materialFinding.evaluation && typeof materialFinding.evaluation === "object" ? materialFinding.evaluation as Record<string, unknown> : {};
                    const contractLimit = materialFinding.limitation_and_uncertainty && typeof materialFinding.limitation_and_uncertainty === "object" ? materialFinding.limitation_and_uncertainty as Record<string, unknown> : {};
                    const contractConsequence = materialFinding.consequence && typeof materialFinding.consequence === "object" ? materialFinding.consequence as Record<string, unknown> : {};
                    const contractNextAction = materialFinding.next_action && typeof materialFinding.next_action === "object" ? materialFinding.next_action as Record<string, unknown> : {};
                    const contractRevalidation = materialFinding.revalidation && typeof materialFinding.revalidation === "object" ? materialFinding.revalidation as Record<string, unknown> : {};
                    const contractLineage = materialFinding.lineage && typeof materialFinding.lineage === "object" ? materialFinding.lineage as Record<string, unknown> : {};
                    const detailsBySection: Array<[string, unknown]> = [];
                    if (sectionKey === "key_findings") {
                      // The visible item summary and structured evidence-coverage block
                      // already communicate the observation/evaluation. Keep the detail
                      // view focused on decision consequence and next action to avoid
                      // repeating the same narrative in three different cards.
                      detailsBySection.push(["Decision / reliance implication", item.decision_implication ?? consequence]);
                      detailsBySection.push(["Recommended next step", item.recommended_next_step ?? consequence.recommendation]);
                    } else if (sectionKey === "strengths") {
                      detailsBySection.push(["What this supports", item.what_it_supports]);
                      detailsBySection.push(["Evidence classes", item.evidence_class_summary]);
                      detailsBySection.push(["Reliance boundary", item.reliance_boundary ?? item.limitation]);
                    } else if (sectionKey === "weaknesses_limitations") {
                      detailsBySection.push(["Affected requirements", item.affected_requirements]);
                      detailsBySection.push(["Expected classes not represented", item.missing_observed_classes ?? item.missing_expected_classes]);
                      detailsBySection.push(["Expected classes without eligible support", item.missing_eligible_classes]);
                      detailsBySection.push(["Specific limitation reasons", item.limitations]);
                      detailsBySection.push(["Recommended next step", item.recommendation]);
                    } else if (sectionKey === "observed_risks") {
                      detailsBySection.push(["Risk evidence state", item.risk_assurance ?? item.status]);
                      detailsBySection.push(["Potential consequence", item.potential_consequence]);
                      detailsBySection.push(["Uncertainty", item.uncertainty ?? item.qualification]);
                      detailsBySection.push(["Follow-up", item.recommended_next_step]);
                    } else if (sectionKey === "observed_controls") {
                      detailsBySection.push(["Control assurance dimensions", item.control_assurance]);
                      detailsBySection.push(["Evidence qualification", item.qualification ?? item.limitation]);
                      detailsBySection.push(["Follow-up", item.recommended_next_step]);
                    } else if (sectionKey === "revalidation_impact") {
                      detailsBySection.push(["Impact state", contractRevalidation.impact_state ?? item.impact_state ?? "NOT_EVALUATED"]);
                      detailsBySection.push(["Impact assessment basis", contractRevalidation.impact_basis ?? item.impact_basis]);
                      detailsBySection.push(["Impact state origin", contractRevalidation.impact_state_origin ?? item.impact_state_origin]);
                      detailsBySection.push(["Impact evaluation state", contractRevalidation.impact_evaluation_state ?? item.impact_evaluation_state]);
                      detailsBySection.push(["Affected-scope linkage state", contractRevalidation.impact_scope_state ?? item.impact_scope_state]);
                      detailsBySection.push(["Downstream dependency linkage", contractRevalidation.dependency_linkage_state ?? item.dependency_linkage_state]);
                      detailsBySection.push(["Baseline conclusion", contractRevalidation.baseline_conclusion ?? item.baseline_conclusion]);
                      detailsBySection.push(["Current conclusion", contractRevalidation.current_conclusion ?? item.current_conclusion]);
                      detailsBySection.push(["Baseline snapshot", contractRevalidation.baseline_snapshot_id ?? item.baseline_snapshot_id]);
                      detailsBySection.push(["Detected change reference", contractRevalidation.detected_change_ref ?? item.detected_change_ref]);
                      detailsBySection.push(["Effective time", contractRevalidation.effective_at ?? item.effective_at]);
                      detailsBySection.push(["Detected time", contractRevalidation.detected_at ?? item.detected_at]);
                      detailsBySection.push(["Affected prior conclusion", item.affected_prior_conclusion ?? contractRevalidation.baseline_conclusion]);
                      detailsBySection.push(["Affected requirements", item.affected_requirement_ids ?? item.requirement_ids]);
                      detailsBySection.push(["Affected claims and findings", { claim_refs: contractRevalidation.affected_claim_refs ?? item.affected_claim_refs, finding_ids: contractRevalidation.affected_finding_ids ?? item.affected_finding_ids, dependencies: contractRevalidation.affected_dependencies ?? item.affected_dependencies }]);
                      detailsBySection.push(["Evidence classes not represented", item.missing_observed_evidence_classes]);
                      detailsBySection.push(["Observed but not eligible classes", item.observed_but_not_eligible_classes]);
                      detailsBySection.push(["Expected classes without eligible support", item.missing_eligible_evidence_classes]);
                      detailsBySection.push(["Evidence eligibility state", item.eligibility_state]);
                      detailsBySection.push(["Configured conditions for reassessment", item.trigger_conditions ?? contractRevalidation.conditions]);
                      detailsBySection.push(["Required action", item.required_action]);
                      detailsBySection.push(["Observed Temporal Trust events", contractRevalidation.observed_event_refs ?? item.observed_temporal_event_refs]);
                      detailsBySection.push(["Affected evidence period", item.affected_period ?? contractRevalidation.affected_period]);
                      detailsBySection.push(["Reassessment scope", item.reassessment_scope]);
                    } else if (sectionKey === "follow_up_actions") {
                      detailsBySection.push(["Action category", item.action_category]);
                      detailsBySection.push(["Target scope", item.action_target ?? item.target_requirement_ids ?? item.requirement_ids]);
                      detailsBySection.push(["Rationale / source finding", item.rationale ?? item.finding_ids ?? item.requirement_ids]);
                      detailsBySection.push(["Explicit source finding IDs", item.finding_ids ?? item.source_finding_ids]);
                      detailsBySection.push(["Unresolved finding references", item.unresolved_finding_reference_tokens]);
                      detailsBySection.push(["Action specification readiness", item.action_readiness]);
                      detailsBySection.push(["Action deduplication identity", item.action_deduplication_key]);
                      detailsBySection.push(["Deduplication scope / limitation", item.deduplication_scope]);
                      detailsBySection.push(["Prior action links", item.prior_action_ids]);
                      detailsBySection.push(["Completion evidence references", item.closure_evidence_refs]);
                      detailsBySection.push(["Reassessment required before resolution", item.reassessment_required_before_resolution]);
                      detailsBySection.push(["Evidence basis", item.evidence_refs ?? item.matched_registry_object_ids ?? item.provided_object_reference_tokens]);
                      detailsBySection.push(["Expected outcome", item.expected_outcome]);
                      detailsBySection.push(["Acceptance criteria", item.acceptance_criteria]);
                      detailsBySection.push(["Governed priority", item.governed_priority ?? "NOT_PRIORITIZED_BY_GOVERNED_POLICY"]);
                      detailsBySection.push(["Priority policy version", item.priority_policy_version]);
                      detailsBySection.push(["Priority assessment state", item.priority_state ?? "NOT_PRIORITIZED_INSUFFICIENT_POLICY_INPUTS"]);
                      detailsBySection.push(["Priority factors", item.priority_factors]);
                      detailsBySection.push(["Priority explanation", item.priority_explanation]);
                      detailsBySection.push(["Responsible party", item.responsible_party ?? "UNASSIGNED_OR_NOT_SUPPLIED"]);
                      detailsBySection.push(["Workflow status", item.workflow_status ?? "NOT_SUPPLIED"]);
                      detailsBySection.push(["Dependencies", item.dependency_ids]);
                      detailsBySection.push(["Action basis", item.action_basis]);
                      detailsBySection.push(["Action boundary", item.action_boundary]);
                    } else if (sectionKey === "trust_drivers") {
                      detailsBySection.push(["Trust-driver basis", item.trust_driver_basis]);
                      detailsBySection.push(["Matched Registry objects", matchedIds]);
                      detailsBySection.push(["Qualification", item.qualification]);
                    } else if (sectionKey === "revalidation_triggers") {
                      detailsBySection.push(["Configured condition", item.trigger_condition ?? item.trigger]);
                      detailsBySection.push(["Observed-event state", item.trigger_event_state ?? item.status]);
                      detailsBySection.push(["Trigger rule source", item.source]);
                      detailsBySection.push(["Meaning", item.meaning]);
                    } else if (sectionKey === "relationship_dependencies") {
                      detailsBySection.push(["Relationship", item.relationship_summary ?? { source: item.source, relationship: item.relationship, target: item.target }]);
                      detailsBySection.push(["Relationship evidence state", item.relationship_evidence_state ?? item.status]);
                      detailsBySection.push(["Matched Registry objects", matchedIds]);
                      detailsBySection.push(["Qualification", item.qualification ?? item.meaning]);
                    }
                    if (Object.keys(materialFinding).length) {
                      detailsBySection.push(["Finding contract · observation", contractObservation]);
                      detailsBySection.push(["Finding contract · evidence basis and lineage", contractEvidenceSummary]);
                      if (requirementDispositions.length) detailsBySection.push(["Requirement dispositions", requirementDispositions]);
                      detailsBySection.push(["Finding contract · evaluation", contractEvaluation]);
                      detailsBySection.push(["Finding contract · limitation and uncertainty", contractLimit]);
                      detailsBySection.push(["Finding contract · consequence", contractConsequence]);
                      detailsBySection.push(["Finding contract · next action", contractNextAction]);
                      detailsBySection.push(["Finding contract · revalidation", contractRevalidation]);
                      detailsBySection.push(["Finding contract · provenance", contractLineage]);
                    }
                    detailsBySection.push(["Limitations and uncertainty", item.limitation ?? limitation]);
                    const hasDetailContent = (candidate: unknown): boolean => {
                      if (candidate == null || candidate === "") return false;
                      if (typeof candidate === "string") {
                        const normalized = candidate.trim().toLowerCase().replace(/[._-]+/g, " ").replace(/\s+/g, " ");
                        return !["not supplied", "none supplied", "no details supplied", "no narrative fields supplied", "not provided", "no details available"].includes(normalized);
                      }
                      if (Array.isArray(candidate)) return candidate.some((child) => hasDetailContent(child));
                      if (typeof candidate === "object") return Object.values(candidate as Record<string, unknown>).some((child) => hasDetailContent(child));
                      return true;
                    };
                    const nonEmptyDetails = inTraceability
                      ? detailsBySection.filter((entry) => entry[1] != null && entry[1] !== "" && !(Array.isArray(entry[1]) && entry[1].length === 0))
                      : detailsBySection.filter((entry) => hasDetailContent(entry[1]));
                    const detailEntries = nonEmptyDetails.filter(([label]) => !["matched registry objects", "observed temporal trust events"].includes(String(label).toLowerCase()));
                    const compactCoverage = item.evidence_coverage && typeof item.evidence_coverage === "object" ? item.evidence_coverage as Record<string, unknown> : null;
                    const matchedCount = Number(evidenceBasis.scope_registry_population_count ?? 0);
                    const hasDetails = detailEntries.length > 0 || item.evidence_basis_detail || item.question_refs || matchedIds.length || item.five_part_reasoning;
                    const tone = String(item.status ?? "").includes("REVIEW") || String(item.status ?? "").includes("LIMIT") || String(item.status ?? "").includes("CONFLICT") || String(item.status ?? "").includes("NOT_ESTABLISHED") || String(item.status ?? "").includes("GROUPED_SHARED") ? "warning" : String(item.status ?? "").includes("SUPPORTED") || String(item.status ?? "").includes("EVIDENCE_LINKED") || String(item.status ?? "").includes("OBJECT_LINEAGE") ? "success" : "neutral";
                    return (
                      <article key={String(item.item_id ?? item.finding_id ?? item.impact_id ?? item.trigger_id ?? item.dependency_id ?? index)} className="min-w-0 p-4" data-section-item={String(item.item_id ?? item.finding_id ?? index)}>
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <div className="min-w-0 flex-1">
                            <h5 className="break-words text-sm font-semibold text-slate-900">{titleText}</h5>
                            {sectionKey === "relationship_dependencies" && item.source && item.relationship && item.target ? <p className="mt-1 break-words text-xs font-medium text-slate-500">{displayText(item.source)} <span aria-hidden="true">→</span> {relationshipTypeLabel(item.relationship)} <span aria-hidden="true">→</span> {displayText(item.target)}</p> : null}
                          </div>
                          <Badge value={inTraceability ? friendlyEvidenceStatus(item.status ?? item.evidence_state ?? "NOT_DETERMINED") : assessmentStatus(item.status ?? item.evidence_state ?? "NOT_DETERMINED")} tone={tone} />
                        </div>
                        {body != null ? <p className="mt-2 max-w-5xl whitespace-pre-wrap break-words text-sm leading-6 text-slate-700">{inTraceability ? displayText(body) : assessmentNarrative(body)}</p> : null}
                        {sectionKey === "key_findings" && item.finding_scope === "SINGLE_PROFILE_REQUIREMENT" ? <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5">
                          <div className="flex flex-wrap items-center gap-2"><MiniTag value={`Requirement outcome · ${assessmentStatus(contractEvaluation.outcome ?? item.status)}`} tone={String(contractEvaluation.outcome ?? "").includes("SUPPORTED") ? "success" : String(contractEvaluation.outcome ?? "").includes("CONFLICT") || String(contractEvaluation.outcome ?? "").includes("CONTRADICT") ? "warning" : "neutral"} /><MiniTag value="Single requirement scope" /></div>
                          <p className="mt-2 text-xs leading-5 text-slate-700">This finding assesses only the named profile requirement. It is not an aggregate verdict on the entire claim, the institution or the underlying assertion outside the declared evidence scope.</p>
                        </div> : null}
                        {sectionKey === "follow_up_actions" ? <div className="mt-3 flex flex-wrap gap-1.5">
                          <MiniTag value={textValue(item.action_category, "Action type not classified").replace(/_/g, " ")} />
                          <MiniTag value={textValue(item.governed_priority, "Priority not set").replace(/_/g, " ")} tone={String(item.governed_priority ?? "").toUpperCase() === "CRITICAL" || String(item.governed_priority ?? "").toUpperCase() === "HIGH" ? "warning" : "neutral"} />
                          {item.priority_state ? <MiniTag value={String(item.priority_state).replace(/_/g, " ")} tone={String(item.priority_state).includes("INSUFFICIENT") ? "warning" : "neutral"} /> : null}
                          <MiniTag value={String(item.linkage_state ?? item.status ?? "ACTION_CANDIDATE_REQUIRES_REVIEW").replace(/_/g, " ")} tone={item.linkage_state === "ACTION_LINKED_TO_REQUIREMENT" ? "info" : "warning"} />
                          <MiniTag value={item.workflow_status ? `Workflow · ${String(item.workflow_status).replace(/_/g, " ")}` : "Not assigned / not tracked"} />
                        </div> : null}
                        {sectionKey === "revalidation_impact" ? <div className="mt-3 flex flex-wrap gap-1.5">
                          <MiniTag value={String(contractRevalidation.impact_state ?? item.impact_state ?? "NOT_EVALUATED").replace(/_/g, " ")} tone={String(contractRevalidation.impact_state ?? item.impact_state ?? "").includes("CONFIRMED") ? "warning" : String(contractRevalidation.impact_state ?? item.impact_state ?? "").includes("UNABLE") || String(contractRevalidation.impact_state ?? item.impact_state ?? "").includes("NOT_EVALUATED") ? "neutral" : "info"} />
                          <MiniTag value={contractRevalidation.observed_event_refs && Array.isArray(contractRevalidation.observed_event_refs) && contractRevalidation.observed_event_refs.length ? "Observed event reference supplied" : "No event reference supplied"} tone={contractRevalidation.observed_event_refs && Array.isArray(contractRevalidation.observed_event_refs) && contractRevalidation.observed_event_refs.length ? "info" : "neutral"} />
                        </div> : null}
                        {sectionKey === "weaknesses_limitations" && Array.isArray(item.affected_requirements) && item.affected_requirements.length > 1 ? <div className="mt-3 flex flex-wrap gap-2">{item.affected_requirements.map((affected) => affected && typeof affected === "object" ? <MiniTag key={String((affected as Record<string, unknown>).requirement_id)} value={textValue((affected as Record<string, unknown>).title, String((affected as Record<string, unknown>).requirement_id ?? "Affected requirement"))} tone="warning" /> : null)}</div> : null}
                        {compactCoverage && sectionKey !== "relationship_dependencies" && sectionKey !== "evidence_timeline" ? <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3"><div className="flex flex-wrap items-center justify-between gap-2"><h6 className="text-xs font-semibold text-slate-800">Evidence coverage</h6><span className="text-[11px] text-slate-500">Eligibility state: {assessmentStatus(compactCoverage.eligibility_state ?? item.evidence_eligibility_state)}</span></div><div className="mt-2 grid gap-2 sm:grid-cols-3"><div className="rounded-lg border border-slate-200 bg-white px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-slate-500">Required classes</div><div className="mt-1 font-semibold text-slate-900">{Number(compactCoverage.expected_class_count ?? 0)}</div></div><div className="rounded-lg border border-slate-200 bg-white px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-slate-500">Observed</div><div className="mt-1 font-semibold text-slate-900">{Number(compactCoverage.represented_class_count ?? 0)} of {Number(compactCoverage.expected_class_count ?? 0)}</div></div><div className="rounded-lg border border-slate-200 bg-white px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-slate-500">Eligible</div><div className="mt-1 font-semibold text-slate-900">{compactCoverage.eligible_class_count === null || compactCoverage.eligible_class_count === undefined ? "Not established" : `${Number(compactCoverage.eligible_class_count)} of ${Number(compactCoverage.expected_class_count ?? 0)}`}</div></div></div>{Array.isArray(compactCoverage.class_details) && compactCoverage.class_details.length ? <div className="mt-2 flex flex-wrap gap-2">{compactCoverage.class_details.map((detail) => detail && typeof detail === "object" ? <MiniTag key={String((detail as Record<string, unknown>).class_name)} value={`${evidenceClassLabel((detail as Record<string, unknown>).class_name)} · ${assessmentStatus((detail as Record<string, unknown>).state)}`} tone={(detail as Record<string, unknown>).state === "ELIGIBLE" ? "success" : "warning"} /> : null)}</div> : null}</div> : null}
                        {lineageNote && sectionKey !== "weaknesses_limitations" ? <p className="mt-2 rounded-md border border-amber-100 bg-amber-50/60 px-3 py-2 text-xs leading-5 text-amber-900">{inTraceability ? displayText(lineageNote) : assessmentNarrative(lineageNote)}</p> : null}
                        <div className="mt-3 flex flex-wrap items-center gap-2">
                          {requirementIds.map((id) => {
                            const match = requirements.find((requirement) => String(requirement.requirement_id ?? "") === id);
                            const requirementName = match ? textValue(match.title ?? match.dimension_key, labelize(id.split(".").pop() ?? id)) : labelize(id.split(".").pop() ?? id);
                            return <MiniTag key={id} value={`Requirement · ${requirementName}`} tone="info" />;
                          })}
                          {questionLinkPresent ? <MiniTag value="Linked to effective question" /> : null}
                          {sectionKey === "revalidation_triggers" && !requirementIds.length ? <MiniTag value="No explicit requirement binding" tone="warning" /> : null}
                          {matchedIds.length ? <MiniTag value={`${matchedIds.length} matched Registry reference(s)`} tone="success" /> : null}
                          {sectionKey === "revalidation_impact" ? <MiniTag value={`Impact · ${String(contractRevalidation.impact_state ?? item.impact_state ?? "NOT_EVALUATED").replace(/_/g, " ")}`} tone={String(contractRevalidation.impact_state ?? item.impact_state ?? "").includes("CONFIRMED") ? "success" : String(contractRevalidation.impact_state ?? item.impact_state ?? "").includes("POTENTIAL") || String(contractRevalidation.impact_state ?? item.impact_state ?? "").includes("UNABLE") ? "warning" : "neutral"} /> : null}
                          {sectionKey === "follow_up_actions" && item.action_readiness && typeof item.action_readiness === "object" ? <MiniTag value={String((item.action_readiness as Record<string, unknown>).state ?? "ACTION_READINESS_NOT_SUPPLIED").replace(/_/g, " ")} tone={(item.action_readiness as Record<string, unknown>).state === "ACTION_SPECIFICATION_COMPLETE" ? "success" : "warning"} /> : null}
                        </div>
                        {sectionKey === "follow_up_actions" && item.action_readiness && typeof item.action_readiness === "object" && (item.action_readiness as Record<string, unknown>).state === "ACTION_REQUIRES_SPECIFICATION" ? <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-950"><span className="font-semibold">Action is not execution-ready.</span> The fields shown in the details identify missing source-finding linkage, rationale, target, expected outcome or acceptance criteria. CEI does not fabricate the missing values.</div> : null}
                        {sectionKey === "revalidation_impact" && String(contractRevalidation.impact_evaluation_state ?? item.impact_evaluation_state ?? "").includes("CANDIDATE") ? <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-950">A change reference exists, but the impact state was not supplied by the owner projection. Treat this as a candidate for impact evaluation, not a confirmed impact.</div> : null}
                        {hasDetails ? (
                          <details className="mt-3 rounded-xl border border-slate-200 bg-white">
                            <summary className="cursor-pointer list-none px-3 py-2.5 text-sm font-semibold text-slate-800">Assessment details and evidence links</summary>
                            <div className="space-y-3 border-t border-slate-200 bg-slate-50 p-3">
                              {detailEntries.length ? <div>
                                <div className="mb-2 text-xs font-semibold text-slate-700">Assessment reasoning</div>
                                {inTraceability ? (
                                  <div className="grid gap-3 md:grid-cols-2">
                                    {detailEntries.map(([label, detail]) => <div key={label} className="min-w-0 rounded-xl border border-slate-200 bg-white p-3"><div className="mb-2 break-words text-xs font-semibold text-slate-600">{labelize(label)}</div><div className="min-w-0 break-words text-sm leading-6 text-slate-700"><StructuredDetailValue value={detail} /></div></div>)}
                                  </div>
                                ) : (
                                  <div className="grid min-w-0 grid-cols-1 gap-3 md:grid-cols-2">
                                    {detailEntries.map(([label, detail]) => <div key={label} className={`min-w-0 rounded-xl border border-slate-200 bg-white p-3 ${label === "Requirement dispositions" ? "md:col-span-2" : ""}`}>
                                      <div className="mb-2 break-words text-xs font-semibold text-slate-600">{assessmentFieldLabel(label)}</div>
                                      <div className="min-w-0 break-words text-sm leading-6 text-slate-700">{label === "Requirement dispositions" ? <RequirementDispositionsPanel value={detail} requirementLabels={requirementLabels} formatStatus={assessmentStatus} /> : <StructuredDetailValue value={detail} assessmentMode />}</div>
                                    </div>)}
                                  </div>
                                )}
                              </div> : null}
                              {matchedIds.length ? <div className="rounded-xl border border-emerald-200 bg-white p-3">
                                <div className="flex flex-wrap items-center justify-between gap-2"><h6 className="text-sm font-semibold text-slate-800">Matched Registry evidence</h6><Badge value={`${matchedIds.length} exact reference${matchedIds.length === 1 ? "" : "s"}`} tone="success" /></div>
                                <p className="mt-1 text-xs leading-5 text-slate-600">These object references were supplied by the current projection. Opening a record here does not independently verify its content.</p>
                                <div className="mt-2 flex flex-wrap gap-2">{matchedIds.map((id) => <button key={id} type="button" onClick={() => { setSelectedRegistryObjectId(id); setSelectedTimelineEventId(null); setSelectedGraphNodeId(null); }} className="rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-2 text-left text-xs font-medium text-emerald-900 hover:bg-emerald-100">Inspect record · {id.length > 18 ? `${id.slice(0, 9)}…${id.slice(-5)}` : id}</button>)}</div>
                              </div> : null}
                              {(item.evidence_basis_detail || item.question_refs || item.methodology_version || item.mapping_versions || item.claim_ref || item.claim_id || item.composite_snapshot_id || matchedIds.length || item.source_metric || (item.source_observation && !inTraceability)) ? <details className="rounded-xl border border-slate-200 bg-white">
                                <summary className="cursor-pointer px-3 py-2.5 text-xs font-semibold text-slate-700">Technical lineage and identifiers</summary>
                                <div className="grid gap-2 border-t border-slate-200 bg-slate-50 p-3 md:grid-cols-2">
                                  {item.source_observation && !inTraceability ? <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-3 md:col-span-2"><div className="text-xs font-semibold text-slate-600">Original source observation</div><p className="mt-2 break-words text-sm leading-6 text-slate-700">{assessmentNarrative(item.source_observation)}</p><p className="mt-1 text-[11px] leading-5 text-slate-500">Preserved for audit. The decision summary above uses the governed requirement interpretation.</p></div> : null}
                                  {item.evidence_basis_detail ? <TechnicalIdentifier label="Evidence reference resolution" value={{
                                    reference_granularity: evidenceBasis.reference_granularity,
                                    reference_note: evidenceBasis.reference_note,
                                    semantic_evidence_classes: evidenceBasis.semantic_evidence_classes,
                                    expected_evidence_classes: evidenceBasis.expected_evidence_classes,
                                    observed_evidence_classes: evidenceBasis.observed_evidence_classes,
                                    eligible_evidence_classes: evidenceBasis.eligible_evidence_classes,
                                    provided_reference_tokens: evidenceBasis.provided_reference_tokens,
                                    explicit_registry_object_reference_tokens: evidenceBasis.explicit_registry_object_reference_tokens,
                                    matched_registry_object_ids: matchedIds,
                                    unresolved_object_reference_tokens: evidenceBasis.unresolved_object_reference_tokens,
                                    scope_registry_population_count: matchedCount,
                                    qualification: evidenceBasis.qualification,
                                  }} /> : null}
                                  {matchedIds.length ? <TechnicalIdentifier label="Full matched Registry object IDs" value={matchedIds} /> : null}
                                  {item.question_refs ? <TechnicalIdentifier label="Question references" value={item.question_refs} /> : null}
                                  {item.claim_ref || item.claim_id ? <TechnicalIdentifier label="Claim reference" value={item.claim_ref ?? item.claim_id} /> : null}
                                  {item.composite_snapshot_id ? <TechnicalIdentifier label="Composite snapshot" value={item.composite_snapshot_id} /> : null}
                                  {item.methodology_version ? <TechnicalIdentifier label="Methodology version" value={item.methodology_version} /> : null}
                                  {item.mapping_versions ? <TechnicalIdentifier label="Mapping versions" value={item.mapping_versions} /> : null}
                                  {item.source_metric ? <TechnicalIdentifier label="Source metric context" value={item.source_metric} /> : null}
                                  {item.temporal_validity || item.evidence_period_start || item.evidence_period_end ? <TechnicalIdentifier label="Temporal validity" value={item.temporal_validity ?? { start: item.evidence_period_start, end: item.evidence_period_end }} /> : null}
                                </div>
                              </details> : null}
                            </div>
                          </details>
                        ) : null}
                      </article>
                    );
                  })}
                </div>
              ) : (
                <div className="border-t border-slate-200 px-4 py-3 text-sm leading-5 text-slate-600">{String(section.empty_state_explanation ?? "No qualifying item was materialized. This does not prove that the underlying fact or control does not exist.")}</div>
              )}
            </details>
          );
              })}
            </div>
          </section>
        ))}
      </div>
      <footer className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs leading-5 text-slate-600">Evidence boundary: TVS owns verification scores; the Evidence Registry owns source records; TPS/DAS own calculations and analytics; Temporal Trust owns observed events. This claim-level projection links those results to the decision question; it does not approve mappings, invent evidence or mutate historical snapshots.</footer>
    </section>
  );
}
