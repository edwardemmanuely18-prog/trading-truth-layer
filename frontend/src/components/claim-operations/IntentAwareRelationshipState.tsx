"use client";

import { useMemo, useState } from "react";
import { Badge } from "./ClaimOperationsShell";

type Relationship = Record<string, unknown>;
type GroupKey =
  | "decision"
  | "evidence-population"
  | "analytical-input"
  | "analytical-candidate"
  | "analytical-gap"
  | "source-context"
  | "registry-lineage"
  | "processing"
  | "other";

type RelationshipGroup = {
  key: GroupKey;
  title: string;
  description: string;
  boundary?: string;
  edges: Array<{ edge: Relationship; index: number }>;
};

const GROUP_META: Array<Omit<RelationshipGroup, "edges">> = [
  {
    key: "decision",
    title: "Decision dimension assessments",
    description: "The materialized decision state, its evidence coverage, and the basis for the current conclusion.",
    boundary: "The status shown is the status recorded in this snapshot. Evidence availability, eligibility and decision sufficiency remain separate questions.",
  },
  {
    key: "evidence-population",
    title: "Observed Registry populations",
    description: "Evidence-class population links supplied by the materialized claim state.",
    boundary: "Observed class counts describe the represented population. They do not independently establish eligibility, verification or sufficiency.",
  },
  {
    key: "analytical-input",
    title: "Analytical outputs connected to decisions",
    description: "Outputs with an explicit materialized association to a decision dimension.",
    boundary: "An explicit binding identifies the intended output-to-decision link; it does not prove that all inputs, methods, periods or verification conditions are sufficient.",
  },
  {
    key: "analytical-candidate",
    title: "Candidate analytical associations",
    description: "Legacy semantic-term matches that have not been promoted to explicit output-key bindings.",
    boundary: "Candidate associations are not established dependencies and must not be treated as decision support until an exact governed output binding is supplied.",
  },
  {
    key: "analytical-gap",
    title: "Configured outputs not currently available",
    description: "Configured decision outputs whose recorded state is not an admissible computed result.",
    boundary: "Configuration is not evidence that an output was computed or that the decision is supported.",
  },
  {
    key: "source-context",
    title: "Source observations mapped to decision context",
    description: "Source-submitted observations linked as context rather than as TTL-computed analytical outputs.",
    boundary: "A source observation remains source-reported. Mapping does not establish independent verification, eligibility or decision sufficiency.",
  },
  {
    key: "registry-lineage",
    title: "Registry evidence and metric lineage",
    description: "Declared source references and analytical input references, with exact Registry resolution shown separately.",
    boundary: "A declared reference is not automatically a resolved Registry object. Exact matching establishes object-level reference resolution only within the stated snapshot scope; it does not prove the whole claim.",
  },
  {
    key: "processing",
    title: "Calculation and verification ownership",
    description: "Subsystem responsibilities and the materialization or computation states supplied for this snapshot.",
    boundary: "Ownership or a hand-off relationship does not by itself prove an output was computed, inputs were eligible, or an assertion was independently verified.",
  },
  {
    key: "other",
    title: "Other declared relationships",
    description: "Relationships retained from the snapshot that do not match one of the standard groups above.",
    boundary: "The renderer preserves the supplied relationship and does not infer a stronger meaning from an unknown category.",
  },
];

const FRIENDLY_STATES: Record<string, string> = {
  SUPPORTED: "Supported",
  SUPPORTED_WITH_LIMITATIONS: "Supported with limitations",
  PARTIALLY_SUPPORTED: "Partially supported",
  NOT_SUPPORTED: "Not supported",
  NOT_ESTABLISHED: "Not established",
  NOT_DETERMINED: "Not determined",
  NOT_EVALUATED: "Not evaluated",
  NOT_APPLICABLE: "Not applicable",
  CANDIDATE: "Candidate · not established",
  OBSERVED: "Observed",
  SOURCE_REPORTED: "Source-reported",
  COMPUTED: "Computed",
  MATERIALIZED: "Materialized",
  NOT_MATERIALIZED: "Not materialized",
  NO_COMPUTED_OUTPUT: "No computed output",
  NO_COMPUTED_OUTPUTS: "No computed outputs",
  ESTABLISHED: "Established link",
  ESTABLISHMENT_READY: "Establishment ready",
  CONFLICTED: "Conflicted · review required",
  UNRESOLVED: "Unresolved",
  BOUNDED_CLAIM_LEVEL_INPUT: "Bounded claim-level input",
  EXACT_CANONICAL_REGISTRY_OBJECT_MATCHED_IN_ELIGIBLE_SCOPE: "Exact Registry match in eligible scope",
  NO_EXACT_MATCH_IN_ELIGIBLE_SCOPE: "No exact match in eligible scope",
  DECLARED_REFERENCE_NOT_RESOLVED_BY_CIL: "Declared reference not resolved in this projection",
};

function rawText(value: unknown, fallback = "Not supplied"): string {
  if (value == null) return fallback;
  if (typeof value === "string") {
    const cleaned = value.replace(/\s+/g, " ").trim();
    return cleaned || fallback;
  }
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return fallback;
}

function humanize(value: unknown): string {
  const raw = String(value ?? "").trim().replace(/[-_]+/g, " ").replace(/\s+/g, " ");
  if (!raw) return "Not supplied";
  const key = String(value ?? "").trim().replace(/[\s-]+/g, "_").toUpperCase();
  if (FRIENDLY_STATES[key]) return FRIENDLY_STATES[key];
  return raw.replace(/\b[a-z]/g, (letter) => letter.toUpperCase())
    .replace(/\bApi\b/g, "API")
    .replace(/\bId\b/g, "ID")
    .replace(/\bIds\b/g, "IDs")
    .replace(/\bTtl\b/g, "TTL")
    .replace(/\bTvs\b/g, "TVS")
    .replace(/\bTps\b/g, "TPS")
    .replace(/\bDas\b/g, "DAS")
    .replace(/\bCil\b/g, "CIL")
    .replace(/\bIec\b/g, "IEC")
    .replace(/\bUcs\b/g, "UCS")
    .replace(/\bCe\b/g, "CE");
}

function readable(value: unknown, fallback = "Not supplied"): string {
  if (value == null) return fallback;
  if (typeof value === "string") {
    const trimmed = value.replace(/\s+/g, " ").trim();
    if (!trimmed) return fallback;
    // Normalize machine enums without rewriting ordinary narrative prose.
    if (/^[A-Z0-9]+(?:[_-][A-Z0-9]+)+$/.test(trimmed)) return humanize(trimmed);
    return trimmed;
  }
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) return value.map((item) => readable(item, "")).filter(Boolean).join(" · ") || fallback;
  if (typeof value === "object") {
    const pairs = Object.entries(value as Record<string, unknown>).slice(0, 8);
    return pairs.map(([key, item]) => `${humanize(key)}: ${readable(item)}`).join(" · ") || fallback;
  }
  return String(value);
}

function stringList(value: unknown): string[] {
  if (Array.isArray(value)) {
    return Array.from(new Set(value.map((item) => typeof item === "string" || typeof item === "number" ? String(item).trim() : "").filter(Boolean)));
  }
  return typeof value === "string" && value.trim() ? [value.trim()] : [];
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

function upper(value: unknown): string {
  return String(value ?? "").trim().replace(/[\s-]+/g, "_").toUpperCase();
}

function stateTone(value: unknown): "neutral" | "success" | "warning" | "danger" | "info" {
  const state = upper(value);
  if (state.includes("CONFLICT")) return "danger";
  if (state.includes("UNRESOLVED") || state.includes("CANDIDATE") || state.includes("NOT_SUPPORTED") || state.includes("NOT_ESTABLISHED") || state.includes("NO_EXACT_MATCH") || state.includes("NOT_MATERIALIZED") || state.includes("NO_COMPUTED")) return "warning";
  if (["SUPPORTED", "ESTABLISHED", "OBSERVED", "COMPUTED", "MATERIALIZED", "SOURCE_REPORTED", "ESTABLISHMENT_READY"].includes(state)) return state === "SOURCE_REPORTED" ? "info" : "success";
  if (state === "SUPPORTED_WITH_LIMITATIONS" || state === "PARTIALLY_SUPPORTED") return "warning";
  return "neutral";
}

function groupKey(edge: Relationship): GroupKey {
  const group = upper(edge.relationship_group);
  const relationship = upper(edge.relationship);
  if (group === "DECISION_ASSESSMENT" || ["SUPPORTS_DECISION_DIMENSION", "ASSESSES_DECISION_DIMENSION"].includes(relationship)) return "decision";
  if (group === "EVIDENCE_POPULATION") return "evidence-population";
  if (group === "ANALYTICAL_INPUT") return "analytical-input";
  if (group === "ANALYTICAL_CANDIDATE") return "analytical-candidate";
  if (group === "ANALYTICAL_INPUT_GAP") return "analytical-gap";
  if (group === "SOURCE_METRIC_CONTEXT") return "source-context";
  if (["SOURCE_METRIC_LINEAGE", "ANALYTICAL_INPUT_LINEAGE"].includes(group)) return "registry-lineage";
  if (group === "PROCESSING_LINEAGE") return "processing";
  return "other";
}

function normalizedCount(value: unknown): number | null {
  if (value == null || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) && number >= 0 ? number : null;
}

function coverageFacts(edge: Relationship): {
  expected: string[];
  observed: string[];
  eligible: string[];
  observedCounts: Record<string, unknown>;
  eligibleCounts: Record<string, unknown>;
  eligibilityKnown: boolean;
  observedClassCount: number;
  eligibleClassCount: number | null;
  inconsistent: boolean;
} {
  const expected = stringList(edge.expected_evidence_basis ?? edge.expected_evidence_refs);
  const observed = stringList(edge.observed_evidence_basis ?? edge.observed_evidence_refs ?? edge.evidence_refs);
  const eligible = stringList(edge.evidence_basis ?? edge.eligible_evidence_refs);
  const observedCounts = asRecord(edge.observed_evidence_class_counts);
  const eligibleCounts = asRecord(edge.eligible_evidence_class_counts);
  const eligibilityKnown = upper(edge.evidence_eligibility_state) === "ESTABLISHED";
  const observedClassCount = expected.length
    ? expected.filter((name) => {
        const count = normalizedCount(observedCounts[name]);
        return count != null ? count > 0 : observed.some((item) => item.toUpperCase() === name.toUpperCase());
      }).length
    : observed.length;
  const eligibleClassCount = !eligibilityKnown
    ? null
    : expected.length
      ? expected.filter((name) => {
          const count = normalizedCount(eligibleCounts[name]);
          return count != null ? count > 0 : eligible.some((item) => item.toUpperCase() === name.toUpperCase());
        }).length
      : eligible.length;
  const supportiveState = ["SUPPORTED", "SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED"].includes(upper(edge.state));
  const inconsistent = supportiveState && expected.length > 0 && (!eligibilityKnown || eligibleClassCount === 0);
  return { expected, observed, eligible, observedCounts, eligibleCounts, eligibilityKnown, observedClassCount, eligibleClassCount, inconsistent };
}

function countDisplay(value: unknown): string {
  const number = normalizedCount(value);
  return number == null ? "Not supplied" : new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(number);
}

function hasExactRegistryResolution(edge: Relationship): boolean {
  if (stringList(edge.matched_registry_object_ids).length > 0) return true;
  return [
    "EXACT_CANONICAL_REGISTRY_OBJECT_MATCHED_IN_ELIGIBLE_SCOPE",
    "EXACT_REGISTRY_OBJECTS_MATCHED",
    "OBJECT_LEVEL_REFERENCE_MATCHED",
    "OBJECT_LEVEL_REFERENCE_MATCHED_IN_ELIGIBLE_SCOPE",
  ].includes(upper(edge.reference_resolution_state));
}

function edgeTitle(edge: Relationship, group: GroupKey): { source: string; relationship: string; target: string } {
  const sourceLabel = readable(edge.source_label ?? edge.source, "Source not supplied");
  const targetLabel = readable(edge.target_label ?? edge.target, "Target not supplied");
  const relationship = readable(edge.relationship_label ?? edge.relationship, "Relationship not supplied");
  if (group === "registry-lineage" && upper(edge.relationship) === "DECLARES_SOURCE_EVIDENCE_REFERENCE") {
    const targetParts = targetLabel.split("::").map((part) => part.trim()).filter(Boolean);
    const metricLabel = targetParts.length >= 3
      ? targetParts.slice(1, -1).join(" · ")
      : targetLabel.replace(/^Source Metric\s*::?\s*/i, "").replace(/::(?:CE-|SRC-|SOURCE-)[A-Z0-9-]+$/i, "").trim();
    return {
      source: "Source observation",
      relationship,
      target: metricLabel || "Metric reference",
    };
  }
  return { source: sourceLabel, relationship, target: targetLabel };
}

function searchText(edge: Relationship, groupTitle: string): string {
  const fields = [
    edge.source, edge.source_label, edge.target, edge.target_label,
    edge.relationship, edge.relationship_label, edge.relationship_group,
    edge.state, edge.basis, edge.basis_kind, edge.association_basis,
    edge.reference_resolution_state, edge.owner_system, edge.provenance_type,
    edge.what_it_establishes, edge.what_it_does_not_establish, edge.qualification,
    edge.evidence_basis, edge.observed_evidence_basis, edge.expected_evidence_basis,
    edge.analytics_basis, edge.matched_registry_object_ids, edge.recommended_action,
    edge.snapshot_id, edge.claim_id, edge.version_number, groupTitle,
  ];
  return fields.map((field) => Array.isArray(field) ? field.join(" ") : String(field ?? "")).join(" ").toLowerCase();
}

function formatGeneratedAt(value: unknown, workspaceTimezone: string): string {
  if (typeof value !== "string" || !value.trim()) return readable(value);
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return readable(value);
  const timeZone = workspaceTimezone.trim() || "UTC";
  try {
    const formatted = new Intl.DateTimeFormat("en-GB", {
      timeZone,
      day: "2-digit",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hourCycle: "h23",
    }).format(parsed);
    const zone = timeZone === "Africa/Dar_es_Salaam" || timeZone === "Africa/Nairobi"
      ? "EAT"
      : new Intl.DateTimeFormat("en-GB", { timeZone, timeZoneName: "short" })
          .formatToParts(parsed)
          .find((part) => part.type === "timeZoneName")?.value ?? timeZone;
    return `${formatted} ${zone}`;
  } catch {
    return `${new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "medium", timeZone: "UTC" }).format(parsed)} UTC`;
  }
}

function MetaValue({ label, value, mono = false }: { label: string; value: unknown; mono?: boolean }) {
  return (
    <div className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5">
      <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">{label}</div>
      <div className={`mt-1 break-words text-xs leading-5 text-slate-800 ${mono ? "font-mono" : ""}`}>{readable(value)}</div>
    </div>
  );
}

function EvidenceCoverage({ edge }: { edge: Relationship }) {
  const coverage = coverageFacts(edge);
  if (!coverage.expected.length) {
    return <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs leading-5 text-slate-700">No expected evidence-class contract is supplied on this relationship. Class coverage cannot be evaluated from this edge alone.</div>;
  }
  return (
    <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h6 className="text-xs font-semibold text-slate-900">Evidence coverage by required class</h6>
          <p className="mt-1 text-[11px] leading-5 text-slate-600">Counts refer to semantic evidence classes in the materialized claim scope, not raw Registry record totals.</p>
        </div>
        <Badge value={coverage.eligibilityKnown ? "Eligibility counts established" : "Eligibility not established"} tone={coverage.eligibilityKnown ? "info" : "warning"} />
      </div>
      <div className="grid grid-cols-3 gap-2">
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5"><div className="text-[9px] uppercase tracking-[0.1em] text-slate-500">Expected classes</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{coverage.expected.length}</div></div>
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5"><div className="text-[9px] uppercase tracking-[0.1em] text-slate-500">Observed classes</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{coverage.observedClassCount} / {coverage.expected.length}</div></div>
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5"><div className="text-[9px] uppercase tracking-[0.1em] text-slate-500">Eligible classes</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{coverage.eligibleClassCount == null ? "—" : `${coverage.eligibleClassCount} / ${coverage.expected.length}`}</div></div>
      </div>
      <div className="overflow-x-auto rounded-lg border border-slate-200">
        <div className="min-w-[36rem]">
          <div className="grid grid-cols-[minmax(0,1.4fr)_minmax(4rem,0.6fr)_minmax(5.5rem,0.75fr)_minmax(7rem,1fr)] gap-2 bg-slate-50 px-3 py-2 text-[9px] font-semibold uppercase tracking-[0.09em] text-slate-500">
            <span>Required class</span><span>Observed count</span><span>Eligible count</span><span>Class state</span>
          </div>
          {coverage.expected.map((name) => {
          const observedCount = normalizedCount(coverage.observedCounts[name]);
          const eligibleCount = normalizedCount(coverage.eligibleCounts[name]);
          const observed = observedCount != null ? observedCount > 0 : coverage.observed.some((item) => item.toUpperCase() === name.toUpperCase());
          const eligible = coverage.eligibilityKnown && (eligibleCount != null ? eligibleCount > 0 : coverage.eligible.some((item) => item.toUpperCase() === name.toUpperCase()));
          const stateLabel = !observed
            ? "Not represented"
            : !coverage.eligibilityKnown
              ? "Eligibility unknown"
              : eligible
                ? "Eligible in snapshot"
                : "Observed, not eligible";
          return (
            <div key={name} className="grid grid-cols-[minmax(0,1.4fr)_minmax(4rem,0.6fr)_minmax(5.5rem,0.75fr)_minmax(7rem,1fr)] gap-2 border-t border-slate-100 px-3 py-2.5 text-xs first:border-t-0">
              <span className="break-words font-medium text-slate-800">{humanize(name)}</span>
              <span className="tabular-nums text-slate-700">{observedCount == null ? (observed ? "Present" : "0 / not represented") : countDisplay(observedCount)}</span>
              <span className="tabular-nums text-slate-700">{!coverage.eligibilityKnown ? "Not established" : eligibleCount == null ? (eligible ? "Present" : "0") : countDisplay(eligibleCount)}</span>
              <span className={!observed ? "text-amber-800" : !coverage.eligibilityKnown ? "text-slate-600" : eligible ? "text-emerald-800" : "text-amber-800"}>{stateLabel}</span>
            </div>
          );
          })}
        </div>
      </div>
      {coverage.inconsistent ? (
        <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2.5 text-xs leading-5 text-amber-950" role="note">
          <div className="font-semibold">Decision-state review flag</div>
          <p className="mt-1">The stored decision is labelled as supported or partially supported, but this relationship does not establish eligible support for its expected classes. The displayed decision is not rewritten here; verify the materialized assessment against the governing rule and eligibility inputs.</p>
        </div>
      ) : null}
    </div>
  );
}

function RelationshipDetails({ edge, group, workspaceTimezone }: { edge: Relationship; group: GroupKey; workspaceTimezone: string }) {
  const establish = rawText(edge.what_it_establishes ?? edge.interpretation, "The materialized snapshot declares this relationship; no additional interpretation was supplied.");
  const boundary = rawText(edge.what_it_does_not_establish ?? edge.qualification, "This relationship alone does not establish broader claim sufficiency.");
  const matchedIds = stringList(edge.matched_registry_object_ids);
  const registryResolved = hasExactRegistryResolution(edge);
  const registryResolution = edge.reference_resolution_state;
  const evidence = stringList(edge.evidence_basis);
  const observedEvidence = stringList(edge.observed_evidence_basis);
  const expectedEvidence = stringList(edge.expected_evidence_basis);
  const analytics = stringList(edge.analytics_basis);
  const reasoning = stringList(edge.reasoning_basis);
  const verification = stringList(edge.verification_basis);
  const showDecisionCoverage = group === "decision" && (expectedEvidence.length > 0 || edge.evidence_eligibility_state != null);
  const showRegistryResolution = group === "registry-lineage" || registryResolution != null;

  return (
    <div className="space-y-3 border-t border-slate-200 bg-white p-3 sm:p-4">
      <div className="grid gap-3 xl:grid-cols-2">
        <section className="min-w-0">
          <h6 className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">What this link establishes</h6>
          <p className="mt-1 break-words text-sm leading-6 text-slate-700">{establish}</p>
        </section>
        <section className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-3">
          <h6 className="text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-600">Boundary / non-claim</h6>
          <p className="mt-1 break-words text-sm leading-6 text-slate-700">{boundary}</p>
        </section>
      </div>

      {showDecisionCoverage ? <EvidenceCoverage edge={edge} /> : null}

      {showRegistryResolution ? (
        <section className={`rounded-lg border p-3 ${registryResolved ? "border-emerald-200 bg-emerald-50/50" : "border-amber-200 bg-amber-50/60"}`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h6 className="text-xs font-semibold text-slate-900">Registry reference resolution</h6>
            <Badge value={registryResolved ? (matchedIds.length ? `${matchedIds.length} exact match${matchedIds.length === 1 ? "" : "es"}` : "Exact resolution recorded") : "No exact match established"} tone={registryResolved ? "success" : "warning"} />
          </div>
          <p className="mt-1 break-words text-xs leading-5 text-slate-700">
            {registryResolved
              ? "The materialized relationship records an exact Registry object-level match in scope. This resolves the reference only; it does not independently prove source authority, independent verification or whole-claim sufficiency."
              : "No exact match is established in the eligible Registry object set supplied with this snapshot. The record may be outside the materialized scope or use a different identifier; this state does not establish that the record is absent or that acquisition failed."}
          </p>
          {matchedIds.length ? <div className="mt-2 flex flex-wrap gap-2">{matchedIds.map((id) => <code key={id} className="max-w-full break-all rounded-md border border-emerald-200 bg-white px-2 py-1 text-[10px] text-emerald-950">{id}</code>)}</div> : null}
        </section>
      ) : null}

      {edge.recommended_action != null && rawText(edge.recommended_action, "") ? (
        <section className="rounded-lg border border-blue-200 bg-blue-50/70 p-3">
          <h6 className="text-[10px] font-semibold uppercase tracking-[0.12em] text-blue-800">Recommended action</h6>
          <p className="mt-1 break-words text-sm leading-6 text-blue-950">{rawText(edge.recommended_action)}</p>
        </section>
      ) : null}

      {edge.observation_state != null || edge.output_state != null || edge.provenance_type != null || edge.owner_system != null || edge.verification_state != null || edge.measurement_period != null || edge.methodology != null ? (
        <section>
          <h6 className="mb-2 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Source and calculation context</h6>
          <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {edge.provenance_type != null ? <MetaValue label="Provenance" value={humanize(edge.provenance_type)} /> : null}
            {edge.owner_system != null ? <MetaValue label="Owning system" value={humanize(edge.owner_system)} /> : null}
            {edge.output_state != null ? <MetaValue label="Output state" value={humanize(edge.output_state)} /> : null}
            {edge.observation_state != null ? <MetaValue label="Observation state" value={humanize(edge.observation_state)} /> : null}
            {edge.verification_state != null ? <MetaValue label="Verification state" value={humanize(edge.verification_state)} /> : null}
            {edge.independently_verified != null ? <MetaValue label="Independently verified" value={edge.independently_verified === true ? "Yes · source field says true" : edge.independently_verified === false ? "No · source field says false" : "Not established"} /> : null}
            {edge.measurement_period != null ? <MetaValue label="Measurement period" value={edge.measurement_period} /> : null}
            {edge.methodology != null ? <MetaValue label="Methodology" value={edge.methodology} /> : null}
            {edge.methodology_version != null ? <MetaValue label="Methodology version" value={edge.methodology_version} /> : null}
            {edge.value != null ? <MetaValue label="Source / output value" value={`${readable(edge.value)}${edge.unit ? ` ${readable(edge.unit)}` : ""}`} /> : null}
          </div>
        </section>
      ) : null}

      {(evidence.length || observedEvidence.length || expectedEvidence.length || analytics.length || reasoning.length || verification.length || edge.association_basis != null || edge.decision_impact != null || edge.reliance_impact != null || edge.materiality != null) ? (
        <section>
          <h6 className="mb-2 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Assessment and analytical basis</h6>
          <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {expectedEvidence.length ? <MetaValue label="Expected evidence classes" value={expectedEvidence.map(humanize).join(" · ")} /> : null}
            {observedEvidence.length ? <MetaValue label="Observed evidence classes" value={observedEvidence.map(humanize).join(" · ")} /> : null}
            {evidence.length ? <MetaValue label="Evidence basis / declared references" value={evidence.map(humanize).join(" · ")} /> : null}
            {analytics.length ? <MetaValue label="Analytical basis" value={analytics.map(humanize).join(" · ")} /> : null}
            {reasoning.length ? <MetaValue label="Reasoning basis" value={reasoning.map(humanize).join(" · ")} /> : null}
            {verification.length ? <MetaValue label="Verification basis" value={verification.map(humanize).join(" · ")} /> : null}
            {edge.evidence_eligibility_state != null ? <MetaValue label="Evidence eligibility state" value={humanize(edge.evidence_eligibility_state)} /> : null}
            {edge.association_basis != null ? <MetaValue label="Decision-link basis" value={humanize(edge.association_basis)} /> : null}
            {edge.decision_impact != null ? <MetaValue label="Decision impact" value={humanize(edge.decision_impact)} /> : null}
            {edge.reliance_impact != null ? <MetaValue label="Reliance impact" value={humanize(edge.reliance_impact)} /> : null}
            {edge.materiality != null ? <MetaValue label="Materiality" value={humanize(edge.materiality)} /> : null}
          </div>
        </section>
      ) : null}

      {edge.limitations != null && stringList(edge.limitations).length ? <section className="rounded-lg border border-amber-200 bg-amber-50/60 p-3"><h6 className="text-[10px] font-semibold uppercase tracking-[0.12em] text-amber-800">Recorded limitations</h6><ul className="mt-1 list-disc space-y-1 pl-4 text-xs leading-5 text-amber-950">{stringList(edge.limitations).map((item) => <li key={item}>{item}</li>)}</ul></section> : null}

      <details className="rounded-lg border border-slate-200 bg-white">
        <summary className="cursor-pointer px-3 py-2.5 text-xs font-semibold text-slate-700">Technical identifiers and snapshot context</summary>
        <div className="grid gap-2 border-t border-slate-200 bg-slate-50 p-3 sm:grid-cols-2 xl:grid-cols-3">
          <MetaValue label="Source object" value={edge.source} mono />
          <MetaValue label="Target object" value={edge.target} mono />
          <MetaValue label="Relationship" value={edge.relationship_label ?? edge.relationship} />
          <MetaValue label="Relationship group" value={edge.relationship_group} />
          <MetaValue label="Relationship basis" value={edge.basis} mono />
          <MetaValue label="Basis kind" value={edge.basis_kind} mono />
          <MetaValue label="Claim ID" value={edge.claim_id} />
          <MetaValue label="Claim version" value={edge.version_number} />
          <MetaValue label="Snapshot ID" value={edge.snapshot_id} mono />
          <MetaValue label="Generated at" value={formatGeneratedAt(edge.generated_at, workspaceTimezone)} />
          {edge.dependency_id != null ? <MetaValue label="Dependency ID" value={edge.dependency_id} mono /> : null}
          {edge.object_level_lineage_established != null ? <MetaValue label="Object-level lineage established" value={edge.object_level_lineage_established === true ? "Yes · exact object match present" : "No · not established"} /> : null}
          {edge.reference_resolution_state != null ? <MetaValue label="Reference resolution state" value={humanize(edge.reference_resolution_state)} mono /> : null}
          {edge.matched_registry_object_ids != null ? <MetaValue label="Matched Registry IDs" value={matchedIds.length ? matchedIds.join(" · ") : "None supplied"} mono /> : null}
          {edge.question_refs != null ? <MetaValue label="Question references" value={edge.question_refs} mono /> : null}
        </div>
      </details>
    </div>
  );
}

function RelationshipRow({ edge, index, group, workspaceTimezone }: { edge: Relationship; index: number; group: GroupKey; workspaceTimezone: string }) {
  const title = edgeTitle(edge, group);
  const state = edge.state ?? edge.status ?? "NOT_ESTABLISHED";
  const groupLabel = humanize(edge.relationship_group ?? group);
  const matchedIds = stringList(edge.matched_registry_object_ids);
  const registryResolved = hasExactRegistryResolution(edge);
  const summary = group === "registry-lineage" && upper(edge.relationship) === "DECLARES_SOURCE_EVIDENCE_REFERENCE"
    ? registryResolved
      ? "The declared source reference resolves to a canonical Registry object in the current eligible claim scope. This establishes object-level lineage only; it does not independently verify the reported metric."
      : "The declared source reference has no exact eligible-scope Registry match established in this snapshot."
    : rawText(edge.what_it_establishes ?? edge.interpretation, "The materialized snapshot declares this relationship.");
  const coverage = group === "decision" ? coverageFacts(edge) : null;
  const resolutionKey = upper(edge.reference_resolution_state);
  const unresolvedReference = group === "registry-lineage" && !registryResolved;
  const rowId = String(edge.dependency_id ?? edge.edge_id ?? `${String(edge.source)}-${String(edge.relationship)}-${String(edge.target)}-${index}`);

  return (
    <details className="group min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-white transition-colors open:border-slate-300" key={rowId}>
      <summary className="cursor-pointer list-none px-3 py-3 hover:bg-slate-50 sm:px-4">
        <div className="grid min-w-0 gap-2 lg:grid-cols-[minmax(0,1.25fr)_minmax(8rem,0.75fr)] lg:items-start">
          <div className="min-w-0">
            <div className="break-words text-sm font-semibold leading-5 text-slate-900">{title.source} <span className="text-indigo-700">→ {title.relationship} →</span> {title.target}</div>
            <p className="mt-1 line-clamp-2 break-words text-xs leading-5 text-slate-600">{summary}</p>
          </div>
          <div className="flex min-w-0 flex-wrap items-start gap-1.5 lg:justify-end">
            <Badge value={humanize(state)} tone={stateTone(state)} />
            {registryResolved ? <Badge value={matchedIds.length ? `${matchedIds.length} Registry match${matchedIds.length === 1 ? "" : "es"}` : "Exact Registry resolution recorded"} tone="success" /> : null}
            {unresolvedReference ? <Badge value="Reference unresolved in this scope" tone="warning" /> : null}
          </div>
        </div>
        {coverage ? (
          <div className="mt-2 flex flex-wrap gap-1.5">
            <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[10px] text-slate-600">Expected {coverage.expected.length || "not declared"}</span>
            <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[10px] text-slate-600">Observed {coverage.observedClassCount}{coverage.expected.length ? ` / ${coverage.expected.length}` : ""}</span>
            <span className={`rounded-md border px-2 py-1 text-[10px] ${coverage.eligibleClassCount == null ? "border-amber-200 bg-amber-50 text-amber-900" : coverage.eligibleClassCount === 0 ? "border-amber-200 bg-amber-50 text-amber-900" : "border-emerald-200 bg-emerald-50 text-emerald-900"}`}>Eligible {coverage.eligibleClassCount == null ? "not established" : `${coverage.eligibleClassCount}${coverage.expected.length ? ` / ${coverage.expected.length}` : ""}`}</span>
            {coverage.inconsistent ? <span className="rounded-md border border-amber-300 bg-amber-50 px-2 py-1 text-[10px] font-semibold text-amber-900">Decision / evidence review</span> : null}
          </div>
        ) : null}
        {group === "registry-lineage" && resolutionKey ? <div className="mt-2 text-[11px] leading-4 text-slate-600">Resolution · {humanize(resolutionKey)}</div> : null}
        {groupLabel ? <div className="mt-2 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-400">{groupLabel}</div> : null}
      </summary>
      <RelationshipDetails edge={edge} group={group} workspaceTimezone={workspaceTimezone} />
    </details>
  );
}

export default function IntentAwareRelationshipState({ relationships, workspaceTimezone = "Africa/Dar_es_Salaam" }: { relationships: Relationship[]; workspaceTimezone?: string }) {
  const [query, setQuery] = useState("");
  const [groupFilter, setGroupFilter] = useState("ALL");
  const [stateFilter, setStateFilter] = useState("ALL");
  const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>({ decision: true, "analytical-candidate": true });
  const [visibleCounts, setVisibleCounts] = useState<Record<string, number>>({});
  const pageSize = 20;

  const assignedGroups = useMemo(() => {
    const groups = new Map<GroupKey, Array<{ edge: Relationship; index: number }>>();
    for (const key of GROUP_META.map((item) => item.key)) groups.set(key, []);
    relationships.forEach((edge, index) => {
      const key = groupKey(edge);
      groups.get(key)?.push({ edge, index });
    });
    return GROUP_META.map((meta) => ({ ...meta, edges: groups.get(meta.key) ?? [] }));
  }, [relationships]);

  const stateOptions = useMemo(() => Array.from(new Set(relationships.map((edge) => upper(edge.state ?? edge.status)).filter(Boolean))).sort(), [relationships]);
  const filteredGroups = useMemo(() => {
    const term = query.trim().toLowerCase();
    return assignedGroups
      .filter((group) => groupFilter === "ALL" || group.key === groupFilter)
      .map((group) => ({
        ...group,
        edges: group.edges.filter(({ edge }) => {
          if (stateFilter !== "ALL" && upper(edge.state ?? edge.status) !== stateFilter) return false;
          return !term || searchText(edge, group.title).includes(term);
        }),
      }))
      .filter((group) => group.edges.length > 0);
  }, [assignedGroups, query, groupFilter, stateFilter]);

  const groupCount = (key: GroupKey) => assignedGroups.find((group) => group.key === key)?.edges.length ?? 0;
  const unresolvedLineageCount = (assignedGroups.find((group) => group.key === "registry-lineage")?.edges ?? []).filter(({ edge }) => !hasExactRegistryResolution(edge)).length;

  const stats = [
    { label: "Relationships", value: relationships.length, detail: "Supplied in this snapshot" },
    { label: "Decision dimensions", value: groupCount("decision"), detail: "Materialized assessment links" },
    { label: "Candidate associations", value: groupCount("analytical-candidate"), detail: "Not established dependencies" },
    { label: "Registry / metric lineage", value: groupCount("registry-lineage"), detail: unresolvedLineageCount ? `${unresolvedLineageCount} without an exact eligible-scope match` : "No unresolved reference indicated" },
    { label: "Processing ownership", value: groupCount("processing"), detail: "Subsystem responsibility links" },
  ];

  return (
    <section className="space-y-4" data-testid="intent-aware-relationship-state">
      <div className="grid grid-cols-2 gap-2 md:grid-cols-3 2xl:grid-cols-5">
        {stats.map((stat) => (
          <div key={stat.label} className="min-w-0 rounded-xl border border-slate-200 bg-white px-3 py-3">
            <div className="text-[9px] font-semibold uppercase tracking-[0.13em] text-slate-500">{stat.label}</div>
            <div className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{stat.value}</div>
            <div className="mt-1 break-words text-[10px] leading-4 text-slate-500">{stat.detail}</div>
          </div>
        ))}
      </div>

      <div className="rounded-xl border border-slate-200 bg-white p-3 sm:p-4">
        <div className="grid gap-3 lg:grid-cols-[minmax(0,1.5fr)_minmax(12rem,0.8fr)_minmax(12rem,0.8fr)_auto] lg:items-end">
          <label className="block min-w-0">
            <span className="mb-1.5 block text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Search relationships</span>
            <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Source, target, basis or Registry reference" className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100" aria-label="Search claim relationships" />
          </label>
          <label className="block min-w-0">
            <span className="mb-1.5 block text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Relationship category</span>
            <select value={groupFilter} onChange={(event) => setGroupFilter(event.target.value)} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100" aria-label="Filter by relationship category">
              <option value="ALL">All categories</option>
              {assignedGroups.filter((group) => group.edges.length > 0).map((group) => <option key={group.key} value={group.key}>{group.title} ({group.edges.length})</option>)}
            </select>
          </label>
          <label className="block min-w-0">
            <span className="mb-1.5 block text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">Materialized state</span>
            <select value={stateFilter} onChange={(event) => setStateFilter(event.target.value)} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100" aria-label="Filter by relationship state">
              <option value="ALL">All states</option>
              {stateOptions.map((state) => <option key={state} value={state}>{humanize(state)}</option>)}
            </select>
          </label>
          <button type="button" onClick={() => { setQuery(""); setGroupFilter("ALL"); setStateFilter("ALL"); }} className="rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50">Clear filters</button>
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 text-[11px] leading-5 text-slate-500">
          <span>Showing {filteredGroups.reduce((total, group) => total + group.edges.length, 0)} of {relationships.length} relationships after filters.</span>
          <span>Candidate links and unresolved references are not promoted to established support.</span>
        </div>
      </div>

      {filteredGroups.length ? filteredGroups.map((group) => {
        const visibleCount = Math.max(pageSize, visibleCounts[group.key] ?? pageSize);
        const visibleEdges = group.edges.slice(0, visibleCount);
        const remaining = Math.max(0, group.edges.length - visibleEdges.length);
        const open = expandedGroups[group.key] ?? ["decision", "analytical-candidate"].includes(group.key);
        const groupTone = ["analytical-candidate", "analytical-gap"].includes(group.key) || (group.key === "registry-lineage" && unresolvedLineageCount > 0) ? "warning" : group.key === "decision" ? "info" : "neutral";
        return (
          <details
            key={group.key}
            open={open}
            onToggle={(event) => {
              // Capture DOM state synchronously. React may clear currentTarget
              // before a functional state updater executes.
              const isOpen = event.currentTarget.open;
              setExpandedGroups((current) => ({ ...current, [group.key]: isOpen }));
            }}
            className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm"
          >
            <summary className="flex cursor-pointer list-none flex-wrap items-start justify-between gap-3 bg-slate-50 px-4 py-3.5 hover:bg-slate-100">
              <div className="min-w-0 flex-1">
                <div className="text-sm font-semibold text-slate-950">{group.title}</div>
                <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-600">{group.description}</p>
                {group.boundary ? <p className="mt-2 max-w-5xl text-[11px] leading-5 text-slate-500">{group.boundary}</p> : null}
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {Array.from(new Set(group.edges.map(({ edge }) => upper(edge.state ?? edge.status)).filter(Boolean))).sort().slice(0, 4).map((state) => <span key={state} className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[9px] text-slate-600">{humanize(state)} · {group.edges.filter(({ edge }) => upper(edge.state ?? edge.status) === state).length}</span>)}
                  {group.edges.length > 4 ? <span className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[9px] text-slate-500">Additional states in register</span> : null}
                </div>
              </div>
              <Badge value={`${group.edges.length} ${group.edges.length === 1 ? "relationship" : "relationships"}`} tone={groupTone} />
            </summary>
            <div className="space-y-2 border-t border-slate-200 p-2.5 sm:p-3">
              {visibleEdges.map(({ edge, index }) => <RelationshipRow key={String(edge.dependency_id ?? edge.edge_id ?? `${group.key}-${index}`)} edge={edge} index={index} group={group.key} workspaceTimezone={workspaceTimezone} />)}
              {remaining > 0 ? <button type="button" onClick={() => setVisibleCounts((current) => ({ ...current, [group.key]: visibleEdges.length + pageSize }))} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50">Show next {Math.min(pageSize, remaining)} relationships · {remaining} remaining</button> : null}
            </div>
          </details>
        );
      }) : (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-6 text-sm leading-6 text-slate-600">No relationships match the current search and filters. Clear the filters to inspect all relationships. This is a filtered result, not proof that no relationships exist in the snapshot.</div>
      )}
    </section>
  );
}
