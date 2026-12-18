"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import {
  ArrowRight,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  FileCheck2,
  Search,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import {
  type PTLInstitutionalClaim,
  type PTLInstitutionalClaimPillar,
  type PTLInstitutionalClaimsProjection,
  type PTLClaimCEIDetail,
  getPTLPublicClaimCEIDetail,
} from "@/lib/public-trust-layer-api";
import { formatPtlDisplayLabel } from "@/lib/public-trust-layer-presentation";

type Props = {
  projection: PTLInstitutionalClaimsProjection | null;
  workspaceId: number;
  loading?: boolean;
  error?: boolean;
};

type LifecycleFilter = "ALL" | "LOCKED_PUBLIC" | "DRAFT_PRIVATE";
type DataRecord = Record<string, unknown>;

function asRecord(value: unknown): DataRecord {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? value as DataRecord
    : {};
}

function asRecords(value: unknown): DataRecord[] {
  return Array.isArray(value) ? value.filter((item): item is DataRecord => item !== null && typeof item === "object" && !Array.isArray(item)) : [];
}

function textValue(value: unknown, fallback: unknown = ""): string {
  return typeof value === "string" ? value : value === null || value === undefined ? String(fallback) : String(value);
}

function humanLabel(value: string | null | undefined): string {
  if (!value) return "Not supplied";
  return value.includes("_") ? formatPtlDisplayLabel(value) : value;
}

function humanizeProse(value: string): string {
  return value.replace(/\b[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\b/g, (token) => formatPtlDisplayLabel(token));
}

function displayTimestamp(value: string | null | undefined): string {
  if (!value) return "Not recorded";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Date and time not available";
  return new Intl.DateTimeFormat(undefined, {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    timeZoneName: "short",
  }).format(date);
}

function isLockedPublic(claim: PTLInstitutionalClaim): boolean {
  return claim.lifecycle.toUpperCase() === "LOCKED" && claim.visibility.toUpperCase() === "PUBLIC";
}

function isDraftPrivate(claim: PTLInstitutionalClaim): boolean {
  return claim.lifecycle.toUpperCase() === "DRAFT" && claim.visibility.toUpperCase() === "PRIVATE";
}

function claimKey(claim: PTLInstitutionalClaim, pillarNumber: number): string {
  return `${claim.claim_id ?? "unknown"}:${claim.version_number}:${pillarNumber}`;
}

function StatusPill({ label, tone = "slate" }: { label: string; tone?: "slate" | "green" | "amber" | "blue" | "violet" }) {
  const styles = {
    slate: "border-slate-200 bg-slate-50 text-slate-700",
    green: "border-emerald-200 bg-emerald-50 text-emerald-800",
    amber: "border-amber-200 bg-amber-50 text-amber-800",
    blue: "border-blue-200 bg-blue-50 text-blue-800",
    violet: "border-violet-200 bg-violet-50 text-violet-800",
  };
  return <span className={`inline-flex max-w-full items-center whitespace-normal break-words rounded-full border px-2.5 py-1 text-[10px] font-semibold leading-4 ${styles[tone]}`}>{label}</span>;
}

function Metric({ label, value, detail }: { label: string; value: string | number; detail: string }) {
  return (
    <article className="min-w-0 max-w-full overflow-hidden rounded-xl border border-slate-200 bg-white px-4 py-3.5">
      <p className="text-[10px] font-bold uppercase tracking-[0.11em] text-slate-500">{label}</p>
      <p className="mt-1.5 text-2xl font-semibold tabular-nums text-slate-950">{value}</p>
      <p className="mt-1 text-[10px] leading-4 text-slate-500">{detail}</p>
    </article>
  );
}

function Fact({ label, value, mono = false, title }: { label: string; value: string | number | null | undefined; mono?: boolean; title?: string }) {
  const shown = value === null || value === undefined || value === "" ? "Not supplied" : String(value);
  return (
    <div className="min-w-0 max-w-full overflow-hidden rounded-lg border border-slate-100 bg-white px-3 py-2.5">
      <dt className="text-[9px] font-bold uppercase tracking-[0.09em] text-slate-500">{label}</dt>
      <dd title={title ?? shown} className={`mt-1.5 break-words [overflow-wrap:anywhere] text-[12px] leading-5 text-slate-800 ${mono ? "font-mono text-[11px]" : "font-medium"}`}>{shown}</dd>
    </div>
  );
}

function EmptyCollection({ message }: { message?: string }) {
  return <div className="min-w-0 w-full max-w-full rounded-lg border border-dashed border-slate-200 bg-slate-50 px-4 py-4 text-[11px] leading-5 text-slate-600">{message || "No claim versions are mapped to this pillar for the institution."}</div>;
}

function sectionCount(value: unknown): number {
  const section = asRecord(value);
  if (typeof section.item_count === "number" && Number.isFinite(section.item_count)) return section.item_count;
  return asRecords(section.items).length;
}

function SummaryMetric({ label, value, note, tone = "slate" }: { label: string; value: string | number; note: string; tone?: "slate" | "amber" | "green" }) {
  const toneClass = tone === "amber"
    ? "border-amber-200 bg-amber-50/60"
    : tone === "green"
      ? "border-emerald-200 bg-emerald-50/50"
      : "border-slate-200 bg-white";
  return (
    <article className={`min-w-0 max-w-full overflow-hidden rounded-xl border px-3 py-3 ${toneClass}`}>
      <p className="break-words text-[9px] font-bold uppercase tracking-[0.09em] text-slate-500">{label}</p>
      <p className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{value}</p>
      <p className="mt-1 break-words text-[10px] leading-4 text-slate-600">{note}</p>
    </article>
  );
}

function RequirementSummary({ item }: { item: DataRecord }) {
  const coverage = asRecord(item.evidence_coverage);
  const expected = typeof coverage.expected_class_count === "number" ? coverage.expected_class_count : null;
  const eligible = typeof coverage.eligible_class_count === "number" ? coverage.eligible_class_count : null;
  const eligibility = eligible === null
    ? "Eligibility not established"
    : `${eligible}${expected === null ? "" : ` of ${expected}`} eligible classes`;
  const state = textValue(item.assessment_state, "NOT_EVALUATED");
  const tone = state === "SUPPORTED" ? "green" : state === "NOT_SUPPORTED" ? "amber" : "slate";
  return (
    <article className="min-w-0 max-w-full overflow-hidden rounded-lg border border-slate-200 bg-white px-3 py-3">
      <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
        <h6 className="min-w-0 flex-1 break-words text-[11px] font-semibold leading-5 text-slate-900">{textValue(item.title, "Requirement")}</h6>
        <StatusPill label={humanLabel(state)} tone={tone} />
      </div>
      <div className="mt-2 flex min-w-0 flex-wrap items-center justify-between gap-2 text-[10px] text-slate-600">
        <span className="break-words">{eligibility}</span>
        {item.materiality ? <span className="shrink-0">{humanLabel(textValue(item.materiality))} materiality</span> : null}
      </div>
    </article>
  );
}

function collectionData(value: unknown): { items: DataRecord[]; total: number; truncated: boolean; emptyExplanation: string } {
  const section = asRecord(value);
  const items = asRecords(section.items);
  const total = typeof section.item_count === "number" && Number.isFinite(section.item_count)
    ? section.item_count
    : items.length;
  return {
    items,
    total,
    truncated: section.items_truncated === true || total > items.length,
    emptyExplanation: textValue(section.empty_state_explanation, ""),
  };
}

function ceiItemTitle(item: DataRecord, kind: "finding" | "limitation" | "control" | "risk" | "impact" | "followup" | "trigger" | "timeline", index: number): string {
  const rawTitle = textValue(item.title, "").trim();
  const normalizedTitle = rawTitle.toLowerCase().replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();
  const genericTitles = new Set([
    "weaknesses limitations", "follow up actions", "observed controls", "observed risks",
    "revalidation impact", "revalidation triggers", "key findings", "supporting findings",
  ]);
  if (rawTitle && !genericTitles.has(normalizedTitle)) return humanizeProse(rawTitle);

  const summary = textValue(item.display_summary, textValue(item.summary, textValue(item.text, ""))).trim();
  if (kind === "limitation") {
    const identityMatch = summary.match(/^Identity evidence limitation\s*[—–-]\s*([^:]+):/i);
    if (identityMatch?.[1]) return `Identity evidence limitation — ${humanizeProse(identityMatch[1].trim())}`;
    const metricMatch = summary.match(/^([^:]{2,90}):\s*/);
    if (metricMatch?.[1]) return humanizeProse(metricMatch[1].replace(/[_]+/g, " "));
  }
  if (kind === "control") {
    const prefix = summary.split(/[—–]/, 1)[0]?.trim();
    if (prefix) return humanizeProse(prefix);
  }
  if (kind === "impact") {
    const match = summary.match(/^Identity reassessment impact\s*[—–-]\s*([^:]+):/i);
    if (match?.[1]) return `Revalidation impact — ${humanizeProse(match[1].trim())}`;
  }
  if (kind === "trigger") {
    const match = summary.match(/Configured reassessment condition:\s*([^.;]+)/i);
    if (match?.[1]) return humanizeProse(match[1].trim());
  }
  if (kind === "timeline" && rawTitle) return humanizeProse(rawTitle);
  if (kind === "followup") return `Follow-up action ${index + 1}`;
  if (kind === "impact") return `Revalidation impact ${index + 1}`;
  if (kind === "trigger") return `Configured reassessment condition ${index + 1}`;
  return rawTitle ? humanizeProse(rawTitle) : `Record ${index + 1}`;
}

function ceiItemSummary(item: DataRecord, kind: "finding" | "limitation" | "control" | "risk" | "impact" | "followup" | "trigger" | "timeline"): string {
  const summary = textValue(item.display_summary, textValue(item.summary, textValue(item.text, ""))).trim();
  if (!summary) return "No short summary was supplied by the source projection.";
  if (kind === "limitation") {
    const repeatedTitle = summary.match(/^Identity evidence limitation\s*[—–-]\s*([^:]+):\s*[^:]+:\s*(.*)$/i);
    if (repeatedTitle?.[2]) return humanizeProse(repeatedTitle[2].trim());
    const metric = summary.match(/^[^:]{2,90}:\s*(.*)$/);
    if (metric?.[1] && /sanctions_unresolved_match_count/i.test(summary)) return humanizeProse(metric[1].trim());
  }
  if (kind === "control") {
    const parts = summary.split(/[—–]/);
    if (parts.length > 1) return humanizeProse(parts.slice(1).join("—").trim());
  }
  if (kind === "trigger") return "Configured for future reassessment; this rule declaration does not assert that the condition occurred.";
  if (kind === "impact") {
    const match = summary.match(/^Identity reassessment impact\s*[—–-]\s*[^:]+:\s*(.*)$/i);
    if (match?.[1]) return humanizeProse(match[1].trim());
  }
  return humanizeProse(summary);
}

function CEIItemRow({ item, kind, index }: { item: DataRecord; kind: "finding" | "limitation" | "control" | "risk" | "impact" | "followup" | "trigger" | "timeline"; index: number }) {
  const status = textValue(item.status, textValue(item.state, ""));
  const materiality = textValue(item.materiality, "");
  const eventTime = textValue(item.source_event_time, "");
  const observedAt = textValue(item.source_observed_at, "");
  return (
    <article className="grid min-w-0 w-full max-w-full grid-cols-1 gap-2 overflow-hidden rounded-lg border border-slate-200 bg-white px-3 py-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-start">
      <div className="min-w-0 max-w-full overflow-hidden">
        <h6 className="break-words text-[11px] font-semibold leading-5 text-slate-900 [overflow-wrap:anywhere]">{ceiItemTitle(item, kind, index)}</h6>
        <p className="mt-1 break-words text-[10px] leading-5 text-slate-600 [overflow-wrap:anywhere]">{ceiItemSummary(item, kind)}</p>
        {kind === "timeline" && (eventTime || observedAt) ? (
          <p className="mt-1 break-words text-[9px] leading-4 text-slate-500">
            {eventTime ? `Event: ${displayTimestamp(eventTime)}` : "Event time not supplied"}
            {observedAt && observedAt !== eventTime ? ` · Observed: ${displayTimestamp(observedAt)}` : ""}
            {item.evidence_period_start ? ` · Evidence period: ${textValue(item.evidence_period_start)}` : ""}
          </p>
        ) : null}
      </div>
      <div className="flex min-w-0 flex-wrap items-center gap-1.5 sm:max-w-[220px] sm:justify-end">
        {status ? <StatusPill label={humanLabel(status)} tone={status.includes("NOT_SUPPORTED") || status.includes("REQUIRES_RECONCILIATION") || status.includes("REQUIRES_REVIEW") ? "amber" : status.includes("NOT_EVALUATED") ? "slate" : status.includes("NOT_INDEPENDENTLY_VERIFIED") ? "amber" : "blue"} /> : null}
        {materiality ? <StatusPill label={`${humanLabel(materiality)} materiality`} /> : null}
      </div>
    </article>
  );
}

function CEICollection({
  title,
  collection,
  kind,
  emptyMessage,
}: {
  title: string;
  collection: unknown;
  kind: "finding" | "limitation" | "control" | "risk" | "impact" | "followup" | "trigger" | "timeline";
  emptyMessage: string;
}) {
  const data = collectionData(collection);
  const countLabel = data.truncated
    ? `${data.items.length} of ${data.total} returned`
    : `${data.total} ${data.total === 1 ? "record" : "records"}`;
  const empty = data.emptyExplanation || emptyMessage;
  return (
    <section className="min-w-0 w-full max-w-full overflow-hidden rounded-xl border border-slate-200 bg-slate-50/60 p-3 sm:p-4">
      <div className="mb-3 flex min-w-0 flex-wrap items-center justify-between gap-2">
        <h6 className="min-w-0 break-words text-[11px] font-semibold text-slate-900">{title}</h6>
        <span className="shrink-0 rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[9px] font-semibold tabular-nums text-slate-600">{countLabel}</span>
      </div>
      {data.items.length ? (
        <div className="grid min-w-0 w-full max-w-full grid-cols-1 gap-2">
          {data.items.map((item, index) => (
            <CEIItemRow key={textValue(item.item_id, `${kind}-${index}`)} item={item} kind={kind} index={index} />
          ))}
        </div>
      ) : (
        <div className="min-w-0 w-full max-w-full overflow-hidden rounded-lg border border-dashed border-slate-200 bg-white px-3 py-3 text-[10px] leading-5 text-slate-600">{empty}</div>
      )}
      {data.truncated ? <p className="mt-2 break-words text-[9px] leading-4 text-slate-500">This bounded profile projection shows {data.items.length} of {data.total} source records returned. The complete collection remains in the canonical Claim Operations view.</p> : null}
      {kind === "timeline" ? <p className="mt-2 break-words text-[9px] leading-4 text-slate-500">Chronological proximity alone does not establish causation.</p> : null}
    </section>
  );
}

function CompactCEISummary({ detail }: { detail: PTLClaimCEIDetail }) {
  const groups = asRecord(detail.groups);
  const assessment = asRecord(groups.assessment);
  const questions = asRecord(assessment.questions);
  const decision = asRecord(assessment.decision_summary);
  const requirementSummary = asRecord(assessment.requirement_summary);
  const requirements = asRecords(assessment.requirement_assessments);
  const decisionIntelligence = asRecord(groups.decision_intelligence);
  const evidenceQuality = asRecord(groups.evidence_quality);
  const continuous = asRecord(groups.continuous_assurance);
  const revalidation = asRecord(continuous.revalidation);
  const relationships = asRecord(continuous.relationship_dependencies);
  const graph = asRecord(relationships.graph_summary);
  const snapshot = asRecord(detail.snapshot);

  const keyFindings = decisionIntelligence.key_findings;
  const supportingFindings = decisionIntelligence.supporting_findings;
  const limitations = evidenceQuality.weaknesses_limitations;
  const controls = evidenceQuality.observed_controls;
  const risks = evidenceQuality.observed_risks;
  const followUps = continuous.follow_up_actions;
  const impacts = continuous.revalidation_impact;
  const triggers = continuous.revalidation_triggers;
  const trustDrivers = continuous.trust_drivers;
  const evidenceTimeline = continuous.evidence_timeline;
  const keyFindingCount = sectionCount(keyFindings);
  const limitationCount = sectionCount(limitations);
  const declaredPeriod = asRecord(assessment.declared_period);
  const observedPeriod = asRecord(assessment.observed_evidence_period);
  const applicable = typeof decision.applicable_requirement_count === "number" ? decision.applicable_requirement_count : requirements.length;
  const evaluated = typeof decision.evaluated_applicable_requirement_count === "number" ? decision.evaluated_applicable_requirement_count : requirements.filter((item) => textValue(item.applicability_state) === "APPLICABLE").length;
  const evidenceGaps = typeof decision.requirements_with_missing_expected_classes === "number" ? decision.requirements_with_missing_expected_classes : 0;
  const registryObjects = typeof decision.observed_registry_object_count === "number" ? decision.observed_registry_object_count : null;
  const revalidationState = textValue(revalidation.temporal_state, "NOT_SUPPLIED");
  const comparisonState = textValue(revalidation.snapshot_comparison_state, "NOT_SUPPLIED");
  const relationshipEvidenceReferences = asRecords(relationships.evidence_backed_edges).length;
  const nodeCount = typeof graph.node_count === "number" ? graph.node_count : null;
  const edgeCount = typeof graph.edge_count === "number" ? graph.edge_count : null;
  const linkedEdges = typeof graph.established_object_linked_edge_count === "number" ? graph.established_object_linked_edge_count : null;
  const unresolvedCandidates = typeof graph.unresolved_candidate_edge_count === "number" ? graph.unresolved_candidate_edge_count : null;

  const periodText = (value: DataRecord) => {
    const start = textValue(value.start, "");
    const end = textValue(value.end, "");
    const format = (entry: string) => {
      if (!entry) return "";
      const date = new Date(entry.length === 10 ? `${entry}T12:00:00` : entry);
      if (Number.isNaN(date.getTime())) return humanizeProse(entry);
      return new Intl.DateTimeFormat(undefined, entry.length === 10
        ? { day: "2-digit", month: "short", year: "numeric" }
        : { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZoneName: "short" }).format(date);
    };
    if (start && end) return `${format(start)} – ${format(end)}`;
    return format(start || end) || "Not supplied";
  };

  return (
    <section className="min-w-0 w-full max-w-full space-y-5 overflow-hidden rounded-xl border border-blue-200 bg-slate-50/50 p-3 sm:p-4" aria-label="Claim Evidence Intelligence institutional summary">
      <header className="min-w-0 w-full max-w-full overflow-hidden rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
          <div className="min-w-0 flex-1">
            <p className="text-[9px] font-bold uppercase tracking-[0.12em] text-blue-700">Institutional CEI assessment summary</p>
            <h6 className="mt-1 break-words text-base font-semibold text-slate-950">{textValue(decision.title, "Assessment summary")}</h6>
            <p className="mt-2 break-words text-[11px] leading-5 text-slate-600">{humanizeProse(textValue(decision.summary, "The exact-version CEI assessment is available."))}</p>
            {registryObjects !== null ? <p className="mt-2 break-words text-[9px] leading-4 text-slate-500">Observed Registry population: {registryObjects.toLocaleString()} objects. This is population context, not an evidence-sufficiency score.</p> : null}
          </div>
          <StatusPill label="Current hash match" tone="green" />
        </div>
        <div className="mt-4 grid min-w-0 grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-4">
          <SummaryMetric label="Requirements assessed" value={`${evaluated} / ${applicable}`} note={`${textValue(requirementSummary.not_evaluated_requirement_count, Math.max(0, requirements.length - evaluated))} not evaluated`} />
          <SummaryMetric label="Evidence-class gaps" value={evidenceGaps} note="Applicable requirements with expected classes absent or without eligible support" tone={evidenceGaps > 0 ? "amber" : "slate"} />
          <SummaryMetric label="Key findings" value={keyFindingCount} note="Source-reported findings" />
          <SummaryMetric label="Limitations" value={limitationCount} note="Source-assessed limitations" tone={limitationCount > 0 ? "amber" : "slate"} />
        </div>
      </header>

      <section className="min-w-0 w-full max-w-full space-y-3 overflow-hidden" aria-label="Assessment and requirement coverage">
        <div>
          <p className="text-[9px] font-bold uppercase tracking-[0.12em] text-blue-700">01 · Assessment</p>
          <h6 className="mt-1 text-sm font-semibold text-slate-950">Assessment and requirement coverage</h6>
          <p className="mt-1 text-[10px] leading-4 text-slate-500">Requirement states describe the exact claim-version assessment; assessment presence is not proof of satisfaction.</p>
        </div>
        <div className="grid min-w-0 grid-cols-1 gap-2 lg:grid-cols-2">
          <article className="min-w-0 max-w-full overflow-hidden rounded-lg border border-slate-200 bg-white p-3">
            <h6 className="text-[9px] font-bold uppercase tracking-[0.09em] text-slate-500">Declared assessment question</h6>
            <p className="mt-2 line-clamp-4 break-words text-[10px] leading-5 text-slate-700 [overflow-wrap:anywhere]" title={humanizeProse(textValue(questions.submitted_question, "No declared assessment question was supplied."))}>{humanizeProse(textValue(questions.submitted_question, "No declared assessment question was supplied."))}</p>
            {questions.alignment_limitation ? <p className="mt-2 break-words rounded-md bg-amber-50 px-2.5 py-2 text-[9px] leading-4 text-amber-900">{humanizeProse(textValue(questions.alignment_limitation))}</p> : null}
          </article>
          <article className="min-w-0 max-w-full overflow-hidden rounded-lg border border-slate-200 bg-white p-3">
            <h6 className="text-[9px] font-bold uppercase tracking-[0.09em] text-slate-500">Canonical decision question</h6>
            <p className="mt-2 line-clamp-4 break-words text-[10px] leading-5 text-slate-700 [overflow-wrap:anywhere]" title={humanizeProse(textValue(questions.canonical_question, "No canonical decision question was supplied."))}>{humanizeProse(textValue(questions.canonical_question, "No canonical decision question was supplied."))}</p>
          </article>
        </div>
        <div className="grid min-w-0 grid-cols-1 gap-2 sm:grid-cols-2">
          <Fact label="Declared assessment period" value={periodText(declaredPeriod)} />
          <Fact label="Observed evidence period" value={periodText(observedPeriod)} />
        </div>
        <div className="min-w-0 space-y-2">
          <div className="flex min-w-0 flex-wrap items-center justify-between gap-2"><h6 className="text-[11px] font-semibold text-slate-900">Requirement posture</h6><span className="text-[9px] text-slate-500">{requirements.length} source-reported records</span></div>
          {requirements.length ? <div className="grid min-w-0 grid-cols-1 gap-2 md:grid-cols-2">{requirements.map((item, index) => <RequirementSummary key={textValue(item.requirement_id, `requirement-${index}`)} item={item} />)}</div> : <EmptyCollection message="No requirement-level assessment records were returned." />}
        </div>
      </section>

      <section className="min-w-0 w-full max-w-full space-y-3 overflow-hidden border-t border-slate-200 pt-4" aria-label="Decision intelligence">
        <div>
          <p className="text-[9px] font-bold uppercase tracking-[0.12em] text-blue-700">02 · Decision intelligence</p>
          <h6 className="mt-1 text-sm font-semibold text-slate-950">Findings and supporting evidence</h6>
          <p className="mt-1 text-[10px] leading-4 text-slate-500">Each listed finding retains its source title, disposition and materiality. Finding narratives and full qualifications remain in Claim Operations.</p>
        </div>
        <CEICollection title="Key findings" collection={keyFindings} kind="finding" emptyMessage="No key findings were returned for this claim-version projection." />
        <CEICollection title="Supporting findings" collection={supportingFindings} kind="finding" emptyMessage="No supporting finding met the current source assessment gate. This does not establish that supporting evidence is absent elsewhere." />
      </section>

      <section className="min-w-0 w-full max-w-full space-y-3 overflow-hidden border-t border-slate-200 pt-4" aria-label="Evidence quality">
        <div>
          <p className="text-[9px] font-bold uppercase tracking-[0.12em] text-blue-700">03 · Evidence quality</p>
          <h6 className="mt-1 text-sm font-semibold text-slate-950">Limitations, controls and observed risks</h6>
          <p className="mt-1 text-[10px] leading-4 text-slate-500">Limitations describe evidence coverage and source-rule qualifications. They are not independent findings that the underlying assertion is false.</p>
        </div>
        <CEICollection title="Weaknesses and limitations" collection={limitations} kind="limitation" emptyMessage="No weaknesses or limitations were returned by this source projection." />
        <div className="grid min-w-0 grid-cols-1 gap-3 xl:grid-cols-2">
          <CEICollection title="Observed controls" collection={controls} kind="control" emptyMessage="No observed controls were returned. An empty section does not prove that no control exists outside this assessment." />
          <CEICollection title="Observed risks" collection={risks} kind="risk" emptyMessage="No qualifying adverse signal met the current evidence and classification threshold. This does not prove the absence of risk." />
        </div>
      </section>

      <section className="min-w-0 w-full max-w-full space-y-3 overflow-hidden border-t border-slate-200 pt-4" aria-label="Continuous assurance">
        <div>
          <p className="text-[9px] font-bold uppercase tracking-[0.12em] text-blue-700">04 · Continuous assurance</p>
          <h6 className="mt-1 text-sm font-semibold text-slate-950">Revalidation, follow-up and source history</h6>
          <p className="mt-1 text-[10px] leading-4 text-slate-500">Current temporal posture, configured reassessment conditions, follow-up candidates and bounded source history are shown separately. Configured triggers are not observed events.</p>
        </div>
        <article className="min-w-0 max-w-full overflow-hidden rounded-xl border border-slate-200 bg-white p-3 sm:p-4">
          <div className="flex min-w-0 flex-wrap items-center justify-between gap-2"><h6 className="text-[11px] font-semibold text-slate-900">Revalidation posture</h6><StatusPill label={humanLabel(revalidationState)} tone={revalidationState === "CURRENT" ? "green" : "slate"} /></div>
          <div className="mt-3 grid min-w-0 grid-cols-1 gap-2 sm:grid-cols-2">
            <Fact label="Revalidation required" value={revalidation.revalidation_required === true ? "Yes" : revalidation.revalidation_required === false ? "No" : "Not supplied"} />
            <Fact label="Prior snapshot comparison" value={humanLabel(comparisonState)} />
          </div>
          <p className="mt-2 break-words text-[9px] leading-4 text-slate-500">A current temporal state is not a claim verification result. No historical comparison is inferred where a comparable prior snapshot was not supplied.</p>
        </article>
        <CEICollection title="Revalidation impacts" collection={impacts} kind="impact" emptyMessage="No revalidation impacts were returned by this projection." />
        <CEICollection title="Follow-up actions" collection={followUps} kind="followup" emptyMessage="No follow-up actions were returned by this projection." />
        <CEICollection title="Configured reassessment triggers" collection={triggers} kind="trigger" emptyMessage="No configured reassessment triggers were returned." />
        <CEICollection title="Trust drivers" collection={trustDrivers} kind="finding" emptyMessage="No dimension-level trust driver met the current evidence, verification and conflict guards. This is not a finding that trust is absent." />
        <CEICollection title="Evidence timeline" collection={evidenceTimeline} kind="timeline" emptyMessage="No evidence timeline entries were returned by this projection." />
        <article className="min-w-0 max-w-full overflow-hidden rounded-xl border border-slate-200 bg-white p-3 sm:p-4">
          <h6 className="text-[11px] font-semibold text-slate-900">Relationship dependency context</h6>
          {nodeCount !== null || edgeCount !== null ? (
            <div className="mt-3 grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-4">
              <SummaryMetric label="Graph nodes" value={nodeCount ?? "—"} note="Bounded dependency context" />
              <SummaryMetric label="Graph edges" value={edgeCount ?? "—"} note="Candidate and linked edges" />
              <SummaryMetric label="Object-linked edges" value={linkedEdges ?? "—"} note="Object-level lineage only" />
              <SummaryMetric label="Unresolved candidates" value={unresolvedCandidates ?? "—"} note="Not verified relationships" tone={unresolvedCandidates ? "amber" : "slate"} />
            </div>
          ) : <p className="mt-2 text-[10px] text-slate-600">No relationship dependency summary was supplied.</p>}
          {relationshipEvidenceReferences > 0 ? <p className="mt-2 break-words text-[9px] leading-4 text-slate-500">The bounded snapshot also returns {relationshipEvidenceReferences} object-linked evidence-reference examples. Object-level lineage does not independently establish source authority, legal meaning, temporal validity or real-world relationships.</p> : null}
          {relationships.boundary ? <p className="mt-2 break-words text-[9px] leading-4 text-slate-500">{humanizeProse(textValue(relationships.boundary))}</p> : <p className="mt-2 break-words text-[9px] leading-4 text-slate-500">Candidate graph edges and configured graph families do not establish real-world relationships.</p>}
        </article>
      </section>

      <footer className="min-w-0 w-full max-w-full overflow-hidden rounded-lg border border-slate-200 bg-white px-3 py-3">
        <div className="grid min-w-0 grid-cols-1 gap-2 sm:grid-cols-2">
          <div className="min-w-0"><p className="text-[9px] font-semibold uppercase tracking-[0.08em] text-slate-500">Snapshot generated</p><p className="mt-1 break-words text-[10px] text-slate-700">{displayTimestamp(textValue(snapshot.generated_at, ""))}</p></div>
          <div className="min-w-0"><p className="text-[9px] font-semibold uppercase tracking-[0.08em] text-slate-500">CEI materialized</p><p className="mt-1 break-words text-[10px] text-slate-700">{displayTimestamp(textValue(snapshot.materialized_at, ""))}</p></div>
        </div>
        <p className="mt-3 break-words text-[9px] leading-4 text-slate-500">This is a bounded, exact-version institutional summary. Full claim assessment, finding narratives, evidence objects, source history and dependency inspection remain in Claim Operations. PTL-02 provides the governed claims and verification register. Claim lifecycle, CEI assessment, TVS verification and PTL publication remain separate authorities.</p>
      </footer>
    </section>
  );
}

function CEISummaryPreview({ cei }: { cei: NonNullable<PTLInstitutionalClaim["claim_evidence_intelligence"]> }) {
  return (
    <div className="mt-3 min-w-0 w-full max-w-full overflow-hidden rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5">
      {cei.decision_title ? <p className="break-words text-[10px] font-semibold text-slate-800">{humanLabel(cei.decision_title)}</p> : null}
      {cei.decision_summary ? <p className="mt-1 break-words text-[10px] leading-4 text-slate-600">{humanizeProse(cei.decision_summary)}</p> : <p className="text-[10px] leading-4 text-slate-600">A current hash-matched CEI summary is available for this exact claim version.</p>}
    </div>
  );
}

function ClaimDetails({
  claim,
  pillar,
  workspaceId,
  ceiDetail,
  ceiDetailLoading,
  ceiDetailError,
  onRetryCEI,
}: {
  claim: PTLInstitutionalClaim;
  pillar: PTLInstitutionalClaimPillar;
  workspaceId: number;
  ceiDetail?: PTLClaimCEIDetail;
  ceiDetailLoading: boolean;
  ceiDetailError?: string;
  onRetryCEI: () => void;
}) {
  const cei = claim.claim_evidence_intelligence;
  const ceiCurrent = cei?.availability === "CURRENT_HASH_MATCH";
  const tvs = claim.tvs_verification;
  const tvsAvailable = tvs?.availability === "CANONICAL_VERIFICATION_AVAILABLE" && Boolean(tvs.verification_path);
  const claimOpsHref = claim.claim_id && claim.version_number > 0
    ? `/workspace/${workspaceId}/ucs/${claim.claim_id}?version_number=${claim.version_number}`
    : null;
  const canOpenPTL02 = isLockedPublic(claim);
  return (
    <div className="mt-4 min-w-0 w-full max-w-full space-y-3 overflow-hidden border-t border-slate-200 pt-4">
      <section className="min-w-0 max-w-full overflow-hidden rounded-xl border border-slate-200 bg-slate-50/70 p-3 sm:p-4">
        <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
          <div className="min-w-0 flex-1"><p className="text-[9px] font-bold uppercase tracking-[0.12em] text-blue-700">Canonical claim representation</p><h5 className="mt-1 break-words text-sm font-semibold text-slate-950">{claim.name}</h5><p className="mt-1 break-words text-[10px] text-slate-500">Claim {claim.claim_id ?? "ID unavailable"} · Version {claim.version_number} · {humanLabel(claim.claim_type)}</p></div>
          <div className="flex min-w-0 flex-wrap gap-1.5"><StatusPill label={humanLabel(claim.lifecycle)} tone={claim.lifecycle.toUpperCase() === "LOCKED" ? "green" : "amber"} /><StatusPill label={humanLabel(claim.visibility)} tone={claim.visibility.toUpperCase() === "PUBLIC" ? "blue" : "slate"} />{pillar.role === "CROSS_PILLAR_SYNTHESIS" ? <StatusPill label="P12 synthesis" tone="violet" /> : null}</div>
        </div>
        <div className="mt-3 grid min-w-0 grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-5">
          <Fact label="Claim identifier" value={claim.claim_id} />
          <Fact label="Canonical version" value={claim.version_number} />
          <Fact label="Canonical pillar" value={`P${String(claim.pillar_number).padStart(2, "0")} · ${pillar.title}`} />
          <Fact label="Claim type" value={humanLabel(claim.claim_type)} />
          <Fact label="Institutional IEC connections" value={claim.mapped_connection_count} />
        </div>
        <p className="mt-2 break-words text-[10px] leading-4 text-slate-500">This representation is mapped to the institution's explicit IEC source-connection scope. Claim hash, lifecycle history and full declared claim payload remain in Claim Operations.</p>
      </section>

      <section className="min-w-0 w-full max-w-full overflow-hidden rounded-xl border border-slate-200 bg-white p-3 sm:p-4">
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-2"><div className="flex min-w-0 items-center gap-2"><ShieldCheck className="h-4 w-4 shrink-0 text-slate-600" /><h5 className="break-words text-[12px] font-semibold text-slate-950">Claim Evidence Intelligence (CEI)</h5></div><StatusPill label={humanLabel(cei?.availability ?? "NOT_REPORTED")} tone={ceiCurrent ? "green" : "amber"} /></div>
        {ceiCurrent && cei && !ceiDetail ? <CEISummaryPreview cei={cei} /> : null}
        {!ceiCurrent ? <div className="mt-3 flex min-w-0 items-start gap-2 text-[10px] leading-5 text-slate-600"><ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" /><p className="min-w-0 break-words">{cei?.notice ?? "No current hash-matched CEI summary is available for this exact claim version. Historical CEI availability is not inferred."}</p></div> : null}
        {isLockedPublic(claim) ? (
          ceiDetailLoading ? <div role="status" className="mt-3 rounded-lg border border-dashed border-slate-300 bg-slate-50 px-3 py-3 text-[10px] text-slate-600">Loading exact-version CEI detail…</div>
            : ceiDetail ? <div className="mt-3"><CompactCEISummary detail={ceiDetail} /></div>
              : ceiDetailError ? <div role="alert" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3"><p className="break-words text-[10px] leading-5 text-amber-900">{ceiDetailError}</p><button type="button" onClick={onRetryCEI} className="mt-2 text-[10px] font-semibold text-blue-700 hover:underline">Retry CEI summary</button></div>
                : <div className="mt-3 rounded-lg border border-dashed border-slate-300 bg-slate-50 p-3"><p className="text-[10px] leading-4 text-slate-600">The current exact-version CEI summary can be requested for this LOCKED/PUBLIC claim under the existing PTL-02 Claims entitlement.</p><button type="button" onClick={onRetryCEI} className="mt-2 text-[10px] font-semibold text-blue-700 hover:underline">Load CEI summary</button></div>
        ) : <p className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-[10px] leading-4 text-slate-600">DRAFT / PRIVATE claim versions remain internal. Full CEI detail is reviewed in the authorized Claim Operations view; exclusion from PTL-02 does not imply a failed CEI or TVS result.</p>}
      </section>

      <section className="min-w-0 w-full max-w-full overflow-hidden rounded-xl border border-slate-200 bg-white p-3 sm:p-4">
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-2"><div className="flex min-w-0 items-center gap-2"><FileCheck2 className="h-4 w-4 shrink-0 text-slate-600" /><h5 className="break-words text-[12px] font-semibold text-slate-950">TVS verification record</h5></div><StatusPill label={tvsAvailable ? "Canonical record available" : tvs ? humanLabel(tvs.availability) : "Not projected"} tone={tvsAvailable ? "green" : "amber"} /></div>
        <p className="mt-2 break-words text-[10px] leading-5 text-slate-600">{tvsAvailable ? "A canonical TVS record is available for this exact claim version. Verification state, band, score, limitations and certificate detail remain under TVS authority." : (tvs?.notice ?? "TVS record availability has not been returned for this exact claim version. No verification outcome is inferred.")}</p>
        {tvsAvailable && tvs?.verification_path ? <a href={tvs.verification_path} target="_blank" rel="noreferrer" className="mt-2 inline-flex max-w-full items-center gap-1.5 break-words text-[10px] font-semibold text-blue-700 hover:underline">Open canonical TVS verification <ExternalLink className="h-3.5 w-3.5 shrink-0" /></a> : null}
      </section>

      <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2 border-t border-slate-200 pt-3">
        {claimOpsHref ? <Link href={claimOpsHref} className="inline-flex min-h-9 max-w-full items-center gap-2 rounded-lg bg-slate-950 px-4 py-2 text-[10px] font-semibold text-white hover:bg-slate-800">Open exact claim version in Claim Operations <ArrowRight className="h-3.5 w-3.5 shrink-0" /></Link> : null}
        {canOpenPTL02 ? <Link href={`/workspace/${workspaceId}/public-trust-layer/public-claims-verification-records`} aria-label="Open PTL-02 claims & verification" className="inline-flex min-h-9 max-w-full items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50">Open PTL-02 Claims &amp; Verification <ArrowRight className="h-3.5 w-3.5 shrink-0" /></Link> : <span className="break-words text-[10px] text-slate-500">DRAFT / PRIVATE versions remain internal and are excluded from the PTL-02 LOCKED/PUBLIC directory.</span>}
      </div>
    </div>
  );
}

export default function InstitutionalClaimsRepresentations({ projection, workspaceId, loading = false, error = false }: Props) {
  const [search, setSearch] = useState("");
  const [pillarFilter, setPillarFilter] = useState("ALL");
  const [lifecycleFilter, setLifecycleFilter] = useState<LifecycleFilter>("ALL");
  const [showAllByPillar, setShowAllByPillar] = useState<Record<number, boolean>>({});
  const [expandedClaim, setExpandedClaim] = useState<string | null>(null);
  const [ceiDetails, setCEIDetails] = useState<Record<string, PTLClaimCEIDetail>>({});
  const [ceiDetailLoading, setCEIDetailLoading] = useState<Record<string, boolean>>({});
  const [ceiDetailErrors, setCEIDetailErrors] = useState<Record<string, string>>({});

  const loadCEIDetail = async (claim: PTLInstitutionalClaim, pillarNumber: number) => {
    const key = claimKey(claim, pillarNumber);
    if (!isLockedPublic(claim) || !claim.claim_id || claim.version_number < 1 || ceiDetails[key] || ceiDetailLoading[key]) return;
    setCEIDetailLoading((previous) => ({ ...previous, [key]: true }));
    setCEIDetailErrors((previous) => ({ ...previous, [key]: "" }));
    try {
      const detail = await getPTLPublicClaimCEIDetail(workspaceId, claim.claim_id, claim.version_number);
      const nestedClaimId = detail.claim?.claim_id;
      const rootClaimId = detail.claim_id;
      const nestedVersion = detail.claim?.version_number;
      const rootVersion = detail.version_number;
      if ((nestedClaimId !== undefined && rootClaimId !== undefined && nestedClaimId !== rootClaimId) ||
          (nestedVersion !== undefined && rootVersion !== undefined && nestedVersion !== rootVersion)) {
        throw new Error("The CEI response contains conflicting nested and root claim identity. The detail has been withheld.");
      }
      const resolvedClaimId = nestedClaimId ?? rootClaimId;
      const resolvedVersion = nestedVersion ?? rootVersion;
      if (detail.workspace_id !== workspaceId || resolvedClaimId !== claim.claim_id || resolvedVersion !== claim.version_number) {
        throw new Error("The CEI response did not match the exact workspace, claim and version requested. The detail has been withheld.");
      }
      if (detail.availability === "AVAILABLE") {
        const returnedHash = detail.snapshot?.source_claim_hash?.trim().toLowerCase();
        const expectedHash = claim.claim_hash?.trim().toLowerCase();
        if (!returnedHash || !expectedHash || returnedHash !== expectedHash) {
          throw new Error("The CEI snapshot hash did not match the exact canonical claim version. The detail has been withheld.");
        }
      }
      setCEIDetails((previous) => ({ ...previous, [key]: detail }));
    } catch (errorValue) {
      const message = errorValue instanceof Error ? errorValue.message : "Unknown CEI detail request failure.";
      console.error("[PTL][INSTITUTIONAL_CEI_DETAIL]", { workspaceId, claimId: claim.claim_id, versionNumber: claim.version_number, message });
      setCEIDetailErrors((previous) => ({ ...previous, [key]: message || "The exact-version CEI detail could not be loaded. The canonical Claim Operations record remains available." }));
    } finally {
      setCEIDetailLoading((previous) => ({ ...previous, [key]: false }));
    }
  };

  const toggleClaimDetails = (claim: PTLInstitutionalClaim, pillarNumber: number) => {
    const key = claimKey(claim, pillarNumber);
    const opening = expandedClaim !== key;
    setExpandedClaim(opening ? key : null);
    if (opening) void loadCEIDetail(claim, pillarNumber);
  };

  const allClaims = useMemo(() => (projection?.pillars ?? []).flatMap((pillar) => pillar.claims.map((claim) => ({ claim, pillar }))), [projection]);
  const metrics = useMemo(() => ({
    lockedPublic: allClaims.filter(({ claim }) => isLockedPublic(claim)).length,
    draftPrivate: allClaims.filter(({ claim }) => isDraftPrivate(claim)).length,
    currentCei: allClaims.filter(({ claim }) => claim.claim_evidence_intelligence?.availability === "CURRENT_HASH_MATCH").length,
    tvsAvailable: allClaims.filter(({ claim }) => claim.tvs_verification?.availability === "CANONICAL_VERIFICATION_AVAILABLE").length,
  }), [allClaims]);

  const normalizedSearch = search.trim().toLowerCase();
  const visiblePillars = (projection?.pillars ?? []).filter((pillar) => pillarFilter === "ALL" || Number(pillarFilter) === pillar.pillar_number).map((pillar) => {
    const claims = pillar.claims.filter((claim) => {
      if (lifecycleFilter === "LOCKED_PUBLIC" && !isLockedPublic(claim)) return false;
      if (lifecycleFilter === "DRAFT_PRIVATE" && !isDraftPrivate(claim)) return false;
      if (!normalizedSearch) return true;
      const haystack = [claim.name, claim.claim_id, claim.claim_number, claim.claim_type, claim.lifecycle, claim.visibility, claim.version_number, claim.claim_hash].map((value) => String(value ?? "").toLowerCase()).join(" ");
      return haystack.includes(normalizedSearch);
    });
    return { pillar, claims };
  }).filter(({ pillar, claims }) => claims.length > 0 || (!normalizedSearch && lifecycleFilter === "ALL" && pillarFilter === "ALL" && pillar.claims.length === 0));
  const filteredCount = visiblePillars.reduce((total, item) => total + item.claims.length, 0);

  return (
    <section id="claims-tvs" className="scroll-mt-24 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3"><div className="min-w-0"><p className="text-[10px] font-bold uppercase tracking-[0.15em] text-blue-700">08 · Institutional representations</p><h2 className="mt-1 text-xl font-semibold text-slate-950">Claims &amp; Representations</h2><p className="mt-1 max-w-5xl text-[11px] leading-5 text-slate-600">A subject-scoped register of canonical claim versions explicitly mapped to this institution's registered IEC source connections. Expand a claim for a concise institutional summary, with deeper inspection available in Claim Operations and PTL-02.</p></div>{projection ? <StatusPill label={`${projection.total_mapped_claim_versions.toLocaleString()} mapped versions`} tone="blue" /> : null}</div>

      <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
        <Metric label="Mapped claim versions" value={projection?.total_mapped_claim_versions ?? (loading ? "—" : 0)} detail={`${projection?.source_connection_count ?? 0} exact institutional IEC connections`} />
        <Metric label="Locked and public" value={metrics.lockedPublic} detail="Claim Operations lifecycle and visibility" />
        <Metric label="Draft and private" value={metrics.draftPrivate} detail="Internal-only claim versions" />
        <Metric label="Current CEI summaries" value={metrics.currentCei} detail="Current hash-matched CEI projections" />
        <Metric label="TVS records available" value={metrics.tvsAvailable} detail="Exact canonical verification records available" />
      </div>

      <div className="mt-3 rounded-xl border border-blue-100 bg-blue-50/50 px-4 py-3 text-[10px] leading-5 text-blue-950"><div className="flex items-start gap-2"><ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" /><p><strong>Internal institutional representation.</strong> LOCKED/PUBLIC describes Claim Operations lifecycle and visibility; it does not create a PTL publication, recipient grant or external access. DRAFT/PRIVATE versions remain internal. CEI assessment and TVS verification are separate canonical authorities.</p></div></div>

      <div className="mt-4 grid gap-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4 lg:grid-cols-[minmax(240px,1.5fr)_minmax(170px,0.8fr)_minmax(190px,0.9fr)]">
        <label className="min-w-0 space-y-1.5 text-[10px] font-semibold text-slate-600">Search mapped claims<span className="relative block"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" /><input value={search} onChange={(event: { currentTarget: { value: string } }) => setSearch(event.currentTarget.value)} maxLength={160} placeholder="Name, claim ID, type or hash" className="w-full rounded-lg border border-slate-300 bg-white py-3 pl-10 pr-3 text-[11px] font-normal text-slate-900 outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100" /></span></label>
        <label className="space-y-1.5 text-[10px] font-semibold text-slate-600">Canonical pillar<select value={pillarFilter} onChange={(event: { currentTarget: { value: string } }) => setPillarFilter(event.currentTarget.value)} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-3 text-[11px] font-normal text-slate-900 outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100"><option value="ALL">All 12 pillars</option>{(projection?.pillars ?? []).map((pillar) => <option key={pillar.pillar_number} value={String(pillar.pillar_number)}>P{String(pillar.pillar_number).padStart(2, "0")} · {pillar.title}</option>)}</select></label>
        <label className="space-y-1.5 text-[10px] font-semibold text-slate-600">Lifecycle and visibility<select value={lifecycleFilter} onChange={(event: { currentTarget: { value: string } }) => setLifecycleFilter(event.currentTarget.value as LifecycleFilter)} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-3 text-[11px] font-normal text-slate-900 outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100"><option value="ALL">All mapped versions</option><option value="LOCKED_PUBLIC">LOCKED / PUBLIC</option><option value="DRAFT_PRIVATE">DRAFT / PRIVATE</option></select></label>
      </div>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-[10px] text-slate-500"><span>{filteredCount.toLocaleString()} matching mapped claim versions · Source: Claim Operations / UCS</span><button type="button" onClick={() => { setSearch(""); setPillarFilter("ALL"); setLifecycleFilter("ALL"); setExpandedClaim(null); }} className="font-semibold text-blue-700 hover:underline">Clear filters</button></div>
      {loading && !projection ? <div className="mt-4 rounded-xl border border-dashed border-slate-300 bg-white px-4 py-10 text-center text-[12px] text-slate-500">Loading exact institutional claim mappings…</div> : null}
      {error && !projection ? <div role="alert" className="mt-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-[11px] leading-5 text-amber-900">Claim Operations could not provide the exact institutional claim projection. No workspace-wide claim substitution is shown.</div> : null}
      {projection && projection.availability !== "AVAILABLE" ? <div className="mt-4 rounded-xl border border-dashed border-slate-300 bg-white px-4 py-8 text-center text-[11px] text-slate-600">{projection.availability === "NOT_CONNECTED" ? "No institutional IEC source connections are linked." : "No canonical claim versions are explicitly mapped to this institution's IEC source connections."}</div> : null}
      {projection && projection.availability === "AVAILABLE" ? visiblePillars.length ? (
        <div className="mt-4 grid min-w-0 items-start gap-3 grid-cols-1 lg:grid-cols-2 2xl:grid-cols-3">
          {visiblePillars.map(({ pillar, claims }) => {
            const showAll = Boolean(showAllByPillar[pillar.pillar_number]);
            const shownClaims = showAll ? claims : claims.slice(0, 3);
            const expandedHere = claims.some((claim) => expandedClaim === claimKey(claim, pillar.pillar_number));
            return (
              <article key={pillar.pillar_number} className={`min-w-0 w-full max-w-full overflow-hidden rounded-xl border p-4 ${expandedHere ? "col-span-full" : ""} ${pillar.role === "CROSS_PILLAR_SYNTHESIS" ? "border-violet-200 bg-violet-50/40" : "border-slate-200 bg-slate-50/70"}`}>
                <div className="flex items-start justify-between gap-2"><div className="min-w-0"><p className="text-[10px] font-bold uppercase tracking-wide text-slate-500">P{String(pillar.pillar_number).padStart(2, "0")}</p><h3 className="mt-1 text-sm font-semibold text-slate-950">{pillar.title}</h3>{pillar.role === "CROSS_PILLAR_SYNTHESIS" ? <p className="mt-1 text-[10px] font-semibold text-violet-800">Trust Intelligence synthesis of P01–P11</p> : null}</div><span className="shrink-0 rounded-full border border-slate-200 bg-white px-2.5 py-1 text-[10px] font-semibold tabular-nums text-slate-700">{pillar.mapped_claim_count}</span></div>
                {claims.length ? <div className="mt-3 space-y-3">{shownClaims.map((claim) => {
                  const key = claimKey(claim, pillar.pillar_number);
                  const isOpen = expandedClaim === key;
                  const ceiCurrent = claim.claim_evidence_intelligence?.availability === "CURRENT_HASH_MATCH";
                  const tvsAvailable = claim.tvs_verification?.availability === "CANONICAL_VERIFICATION_AVAILABLE";
                  return <div key={key} className={`min-w-0 w-full max-w-full overflow-hidden rounded-xl border bg-white p-4 ${isOpen ? "border-blue-200 shadow-sm" : "border-slate-200"}`}>
                    <div className="flex flex-wrap items-start justify-between gap-3"><div className="min-w-0"><h4 className="break-words text-[12px] font-semibold leading-5 text-slate-950">{claim.name}</h4><p className="mt-1 text-[10px] leading-4 text-slate-500">Claim {claim.claim_id ?? "ID unavailable"} · Version {claim.version_number} · {humanLabel(claim.claim_type)}</p></div><StatusPill label={humanLabel(claim.lifecycle)} tone={claim.lifecycle.toUpperCase() === "LOCKED" ? "green" : "amber"} /></div>
                    <div className="mt-3 flex flex-wrap items-center gap-1.5"><StatusPill label={humanLabel(claim.visibility)} tone={claim.visibility.toUpperCase() === "PUBLIC" ? "blue" : "slate"} /><StatusPill label={ceiCurrent ? "CEI current" : `CEI ${humanLabel(claim.claim_evidence_intelligence?.availability ?? "NOT_REPORTED")}`} tone={ceiCurrent ? "green" : "slate"} /><StatusPill label={tvsAvailable ? "TVS record available" : "TVS detail separate"} tone={tvsAvailable ? "green" : "slate"} /></div>
                    <button type="button" aria-expanded={isOpen} aria-controls={`claim-detail-${key.replace(/[^a-zA-Z0-9_-]/g, "-")}`} onClick={() => toggleClaimDetails(claim, pillar.pillar_number)} className="mt-3 inline-flex min-h-8 items-center gap-1.5 text-[10px] font-semibold text-blue-700 hover:underline">{isOpen ? "Hide representation details" : "Open representation details"}{isOpen ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}</button>
                    {isOpen ? <div id={`claim-detail-${key.replace(/[^a-zA-Z0-9_-]/g, "-")}`} className="min-w-0 w-full max-w-full overflow-hidden"><ClaimDetails claim={claim} pillar={pillar} workspaceId={workspaceId} ceiDetail={ceiDetails[key]} ceiDetailLoading={Boolean(ceiDetailLoading[key])} ceiDetailError={ceiDetailErrors[key] || undefined} onRetryCEI={() => void loadCEIDetail(claim, pillar.pillar_number)} /></div> : null}
                  </div>;
                })}</div> : <EmptyCollection message="No claim versions are mapped to this pillar for the institution." />}
                {claims.length > 3 ? <button type="button" onClick={() => setShowAllByPillar((previous) => ({ ...previous, [pillar.pillar_number]: !showAll }))} className="mt-3 inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50">{showAll ? "Show first 3" : `Show all ${claims.length} matching claims`}<ChevronDown className={`h-3.5 w-3.5 transition ${showAll ? "rotate-180" : ""}`} /></button> : null}
              </article>
            );
          })}
        </div>
      ) : <div className="mt-4 rounded-xl border border-dashed border-slate-300 bg-white px-4 py-8 text-center text-[11px] text-slate-600">No claims match the current search and filters.</div> : null}

      {projection?.claim_scan.may_have_more ? <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-[10px] leading-5 text-amber-900">The institution-scoped canonical claim query reached its {projection.claim_scan.candidate_limit.toLocaleString()}-candidate limit. The displayed claim mapping and pillar counts may be partial.</div> : null}
      <div className="mt-5 flex flex-wrap items-start justify-between gap-3 border-t border-slate-200 pt-4 text-[10px] leading-5 text-slate-500"><p className="max-w-5xl">This is an internal, exact-IEC-scoped representation register. It does not reproduce the full declared claim scope/payload, create a PTL publication or calculate CEI or TVS. TVS result fields remain in the canonical verification view; claim editing remains in Claim Operations. P12 remains a synthesis of P01–P11.</p><Link href={`/workspace/${workspaceId}/public-trust-layer/public-claims-verification-records`} className="inline-flex shrink-0 items-center gap-1.5 text-[10px] font-semibold text-blue-700 hover:underline">Open PTL-02 register <ArrowRight className="h-3.5 w-3.5" /></Link></div>
    </section>
  );
}
