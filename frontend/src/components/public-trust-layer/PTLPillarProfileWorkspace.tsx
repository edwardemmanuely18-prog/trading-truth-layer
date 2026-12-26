"use client";

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { useClaimOperationsRegionalTime, formatClaimOperationsDateTime } from "@/components/claim-operations/claimOperationsRegionalTime";
import { buildTimelineWindow, classifyTimelineItem, countTimelinePeriodRelations } from "@/components/claim-operations/timelineTemporalWindow";
import type { TimelineEventRecord } from "@/components/claim-operations/claimEvidenceIntelligenceContracts";
import {
  ArrowLeft,
  ArrowRight,
  ClipboardList,
  Layers3,
  LoaderCircle,
  ShieldCheck,
} from "lucide-react";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import {
  getPTLInstitutionalClaims,
  getPTLInstitutionalClaimEvidenceAssuranceDetail,
  getPTLInstitutionalClaimVersionTrustIntelligenceAnalytics,
  getPTLInstitutionalClaimVersionEventsTimeline,
  getPTLInstitutionalClaimVersionAnalytics,
  getPTLInstitutionalClaimVersionEvidenceMarketDependencies,
  getPTLInstitutionalClaimVersionMarketContext,
  getPTLInstitutionalClaimVersionInvestigations,
  getPTLInstitutionalClaimVersionInvestigationTimeline,
  getPTLClaimHistoricalProfileIntelligence,
  getPTLSubject,
  type PTLInstitutionalClaim,
  type PTLInstitutionalClaimEvidenceAssuranceDetail,
  type PTLInstitutionalClaimPillar,
  type PTLInstitutionalClaimsProjection,
  type PTLInstitutionalClaimVersionTIAnalyticsProjection,
  type PTLInstitutionalClaimVersionEventsTimeline,
  type PTLInstitutionalClaimVersionTimelineEvent,
  type PTLInstitutionalClaimVersionAnalyticsProjection,
  type PTLInstitutionalClaimVersionEvidenceMarketDependencies,
  type PTLInstitutionalClaimVersionMarketContext,
  type PTLInstitutionalClaimVersionInvestigations,
  type PTLInstitutionalClaimVersionInvestigationTimeline,
  type PTLHistoricalProfileIntelligence,
  type PTLSubjectDetail,
} from "@/lib/public-trust-layer-api";
import {
  PTL_PILLAR_PROFILE_SECTIONS,
  formatPTLPillarLayer,
  getPTLPillarBySlug,
  getPTLPillarDirectoryHref,
} from "@/lib/ptl-pillar-profiles";

type Props = { workspaceId: number; subjectId: string; pillarSlug: string };

type PTLPillarProfileLoadState = {
  key: string;
  loading: boolean;
  subject: PTLSubjectDetail | null;
  claimsProjection: PTLInstitutionalClaimsProjection | null;
  claimsSectionUnavailable: boolean;
  error: Error | null;
};

type PTLPillarProfileReadState = {
  key: string;
  loading: boolean;
  analytics: PTLInstitutionalClaimVersionTIAnalyticsProjection | null;
  analyticsError: Error | null;
  timeline: PTLInstitutionalClaimVersionEventsTimeline | null;
  timelineError: Error | null;
  nativeAnalytics: PTLInstitutionalClaimVersionAnalyticsProjection | null;
  nativeAnalyticsError: Error | null;
  evidenceDependencies: PTLInstitutionalClaimVersionEvidenceMarketDependencies | null;
  evidenceDependenciesError: Error | null;
  marketContext: PTLInstitutionalClaimVersionMarketContext | null;
  marketContextError: Error | null;
  historical: PTLHistoricalProfileIntelligence | null;
  historicalError: Error | null;
  claimEvidenceIntelligence: Record<string, unknown> | null;
  claimEvidenceIntelligenceError: Error | null;
  claimAnalyticsIntelligence: Record<string, unknown> | null;
  claimAnalyticsState: Record<string, unknown> | null;
};

function formatTimelineTimestamp(value: string | null): string {
  if (!value) return "Timestamp not supplied";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "Timestamp unavailable" : parsed.toLocaleString();
}


function StatusPill({ children, tone = "slate" }: { children: ReactNode; tone?: "slate" | "green" | "amber" | "violet" }) {
  const styles = {
    slate: "border-slate-200 bg-slate-50 text-slate-700",
    green: "border-emerald-200 bg-emerald-50 text-emerald-800",
    amber: "border-amber-200 bg-amber-50 text-amber-900",
    violet: "border-violet-200 bg-violet-50 text-violet-900",
  };
  return <span className={`inline-flex max-w-full items-center rounded-full border px-2.5 py-1 text-[9px] font-semibold ${styles[tone]}`}>{children}</span>;
}

function detailRecord(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {};
}

function detailText(value: unknown, depth = 0): string {
  if (value === null || value === undefined || value === "") return "Not supplied";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "string" || typeof value === "number") return String(value);
  if (Array.isArray(value)) {
    const items = value.slice(0, 12).map((item) => detailText(item, depth + 1));
    return items.join(" · ") + (value.length > 12 ? ` · +${value.length - 12} more` : "");
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>)
      .filter(([, item]) => item !== null && item !== undefined && item !== "")
      .slice(0, 16);
    if (!entries.length) return "No populated fields";
    if (depth >= 5) {
      try {
        const serialized = JSON.stringify(value);
        return serialized ? serialized.slice(0, 480) : "Structured value";
      } catch {
        return "Nested source object could not be serialized for display";
      }
    }
    return entries
      .map(([key, item]) => `${key.replaceAll("_", " ")}: ${detailText(item, depth + 1)}`)
      .join(" · ");
  }
  return String(value);
}

function summaryValue(value: unknown, fallback = "Not reported"): string {
  if (value === null || value === undefined || value === "") return fallback;
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) return value.length ? `${value.length} records` : fallback;
  return fallback;
}

function summaryItems(value: unknown): Array<Record<string, unknown>> {
  return Array.isArray(value)
    ? value.filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object" && !Array.isArray(item)))
    : [];
}

function summaryCount(value: unknown): number | null {
  const number = typeof value === "number" ? value : typeof value === "string" && value.trim() ? Number(value) : NaN;
  return Number.isFinite(number) ? number : null;
}

function displayLabel(value: unknown, fallback = "Not labelled"): string {
  const raw = typeof value === "string" && value.trim() ? value.trim() : fallback;
  return raw.replace(/[_-]+/g, " ").replace(/\s+/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function summaryPeriod(value: unknown): string {
  if (typeof value === "string" && value.trim()) return value.trim();
  const period = detailRecord(value);
  const start = summaryValue(period.start ?? period.period_start, "");
  const end = summaryValue(period.end ?? period.period_end, "");
  if (!start && !end) return "Period not supplied";
  return start && end ? (start === end ? start : `${start} – ${end}`) : start || end;
}

function exactClaimInternalHref(workspaceId: number, claim: PTLInstitutionalClaim | null): string | null {
  return claim?.claim_id && claim.version_number > 0
    ? `/workspace/${workspaceId}/ucs/${claim.claim_id}?version_number=${claim.version_number}`
    : null;
}

function uniqueDetailItems(items: Array<Record<string, unknown>>): Array<Record<string, unknown>> {
  const seen = new Set<string>();
  return items.filter((item) => {
    const identity = String(
      item.item_id ?? item.finding_id ?? item.action_id ??
      JSON.stringify([item.title, item.summary, item.description, item.limitation, item.rationale]),
    );
    if (seen.has(identity)) return false;
    seen.add(identity);
    return true;
  });
}

function DetailItems({ title, items }: { title: string; items: Array<Record<string, unknown>> }) {
  const uniqueItems = uniqueDetailItems(items);
  if (!uniqueItems.length) return null;
  return (
    <div className="rounded-lg border border-slate-200 p-3">
      <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">{title}</div>
      <div className="mt-2 space-y-2">
        {uniqueItems.map((item, index) => (
          <div key={String(item.item_id ?? item.finding_id ?? item.action_id ?? index)} className="border-l-2 border-slate-200 pl-2">
            <div className="text-[10px] font-semibold text-slate-900">
              {detailText(item.title ?? item.label ?? item.event_type ?? item.action_category ?? item.finding_kind ?? item.status)}
            </div>
            <p className="mt-0.5 text-[10px] leading-4 text-slate-600">
              {detailText(item.summary ?? item.description ?? item.rationale ?? item.consequence ?? item.limitation)}
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}

function RelationshipItems({ title, items }: { title: string; items: unknown[] }) {
  return (
    <div className="rounded-lg border border-slate-200 p-3">
      <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">{title}</div>
      {items.length ? <div className="mt-2 grid gap-2 sm:grid-cols-2">
        {items.map((item, index) => {
          const record = detailRecord(item);
          const primary = record.output ?? record.label ?? record.title ?? record.type ?? record.role ?? item;
          const secondary = record.source ?? record.relationship ?? record.state;
          return <div key={title + "-" + index} className="rounded-lg bg-slate-50 p-2">
            <div className="flex flex-wrap items-center gap-2 text-[10px] font-semibold text-slate-900">
              <span>{detailText(primary)}</span>
              {record.role ? <StatusPill>{String(record.role)}</StatusPill> : null}
              {typeof record.required === "boolean" ? <StatusPill>{record.required ? "Required" : "Supporting"}</StatusPill> : null}
            </div>
            {secondary ? <p className="mt-1 text-[9px] text-slate-600">{detailText(secondary)}</p> : null}
          </div>;
        })}
      </div> : <p className="mt-2 text-[10px] text-slate-500">No relationships reported.</p>}
    </div>
  );
}

function RelationshipEdgeGroups({ edges, total, truncated }: { edges: unknown[]; total: number; truncated: boolean }) {
  const groups = new Map<string, Array<Record<string, unknown>>>();
  for (const raw of edges) {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) continue;
    const edge = raw as Record<string, unknown>;
    const key = String(edge.relationship_group ?? edge.relationship ?? "OTHER");
    groups.set(key, [...(groups.get(key) ?? []), edge]);
  }
  return <div className="rounded-lg border border-slate-200 p-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h4 className="text-[10px] font-semibold text-slate-900">Canonical relationship graph</h4>
      <StatusPill>{total} source edges</StatusPill>
    </div>
    <p className="mt-1 text-[9px] leading-4 text-slate-500">Grouped by relationship class. Expand a class to inspect its individual source-to-target edges, state, evidence basis and recommended action.</p>
    {truncated ? <p className="mt-2 text-[9px] text-amber-800">Some canonical edges are outside the projection bound.</p> : null}
    <div className="mt-3 space-y-2">
      {Array.from(groups.entries()).sort(([a], [b]) => a.localeCompare(b)).map(([group, items]) =>
        <details key={group} className="rounded-lg border border-slate-200 bg-slate-50">
          <summary className="cursor-pointer px-3 py-2 text-[10px] font-semibold text-slate-800">
            {group.replaceAll("_", " ")} · {items.length} edges
          </summary>
          <div className="space-y-2 border-t border-slate-200 p-2">
            {items.map((edge, index) =>
              <article key={group + "-" + index} className="rounded-lg border border-slate-200 bg-white p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-[10px] font-semibold text-slate-900">{String(edge.source_label ?? "Source not labelled")} <span className="font-normal text-slate-400">→</span> {String(edge.target_label ?? "Target not labelled")}</div>
                  <StatusPill>{String(edge.state ?? "State not supplied").replaceAll("_", " ")}</StatusPill>
                </div>
                <div className="mt-1 text-[9px] text-slate-500">{detailText(edge.relationship_label ?? edge.relationship)} · {detailText(edge.basis_kind ?? edge.basis)} · {detailText(edge.materiality)}</div>
                {edge.what_it_establishes ? <p className="mt-2 text-[10px] leading-4 text-slate-700"><span className="font-semibold">Establishes:</span> {detailText(edge.what_it_establishes)}</p> : null}
                {Array.isArray(edge.expected_evidence_basis) || Array.isArray(edge.observed_evidence_basis) || Array.isArray(edge.missing_evidence_classes) ?
                  <div className="mt-2 grid gap-2 sm:grid-cols-3">
                    {[
                      ["Expected", edge.expected_evidence_basis],
                      ["Observed", edge.observed_evidence_basis],
                      ["Missing", edge.missing_evidence_classes],
                    ].map(([label, value]) => <div key={String(label)} className="rounded-lg bg-slate-50 p-2">
                      <div className="text-[9px] font-semibold text-slate-500">{String(label)} evidence</div>
                      <div className="mt-1 text-[9px] text-slate-700">{Array.isArray(value) && value.length ? value.map(v => String(v).replaceAll("_", " ")).join(" · ") : "None reported"}</div>
                    </div>)}
                  </div> : null}
                {edge.recommended_action ? <p className="mt-2 text-[10px] leading-4 text-slate-700"><span className="font-semibold">Recommended action:</span> {detailText(edge.recommended_action)}</p> : null}
                {edge.what_it_does_not_establish ? <p className="mt-2 text-[9px] leading-4 text-slate-500"><span className="font-semibold">Qualification:</span> {detailText(edge.what_it_does_not_establish)}</p> : null}
              </article>
            )}
          </div>
        </details>
      )}
    </div>
  </div>;
}

function ClaimCard({
  claim,
  workspaceId,
  subjectId,
}: {
  claim: PTLInstitutionalClaim;
  workspaceId: number;
  subjectId: string;
}) {
  const claimHref = claim.claim_id === null
    ? null
    : `/workspace/${workspaceId}/ucs/${claim.claim_id}?version_number=${claim.version_number}`;
  const tvs = claim.tvs_verification;
  const cei = claim.claim_evidence_intelligence;
  const [detailOpen, setDetailOpen] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detail, setDetail] = useState<PTLInstitutionalClaimEvidenceAssuranceDetail | null>(null);
  const [detailError, setDetailError] = useState<Error | null>(null);

  const loadDetail = async () => {
    const exactClaimId = claim.claim_id;
    if (detail || detailLoading || exactClaimId === null) return;
    setDetailLoading(true);
    setDetailError(null);
    try {
      const loaded = await getPTLInstitutionalClaimEvidenceAssuranceDetail(
        workspaceId,
        subjectId,
        exactClaimId,
        claim.version_number,
      );
      if (
        loaded.workspace_id !== workspaceId ||
        loaded.subject_id !== subjectId ||
        loaded.claim.claim_id !== exactClaimId ||
        loaded.claim.version_number !== claim.version_number ||
        loaded.subject_linkage.validated !== true
      ) {
        throw new Error("The returned detail does not match this exact subject, claim and version.");
      }
      setDetail(loaded);
    } catch (failure) {
      setDetailError(failure instanceof Error ? failure : new Error("Canonical CEI and TVS detail is unavailable."));
    } finally {
      setDetailLoading(false);
    }
  };

  const toggleDetail = () => {
    if (detailOpen) {
      setDetailOpen(false);
      return;
    }
    setDetailOpen(true);
    void loadDetail();
  };

  const ceiDetail = detail?.claim_evidence_intelligence;
  const ceiGroups = ceiDetail?.groups ?? {};
  const assessment = detailRecord(ceiGroups.assessment);
  const decision = detailRecord(assessment.decision_summary);
  const decisionIntelligence = detailRecord(ceiGroups.decision_intelligence);
  const evidenceQuality = detailRecord(ceiGroups.evidence_quality);
  const assurance = detailRecord(detail?.assurance.continuous_assurance);
  const revalidation = detailRecord(assurance.revalidation);
  const actions = detailRecord(assurance.follow_up_actions);
  const timeline = detailRecord(assurance.evidence_timeline);
  const graph = detailRecord(assurance.relationship_dependencies);
  const graphSummary = detailRecord(graph.graph_summary);
  const verification = detail?.tvs_verification.verification;
  const requirementAssessments = Array.isArray(assessment.requirement_assessments)
    ? assessment.requirement_assessments.filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === "object" && !Array.isArray(item))
    : [];
  const supportingFindings = Array.isArray(detailRecord(decisionIntelligence.supporting_findings).items)
    ? detailRecord(decisionIntelligence.supporting_findings).items as Array<Record<string, unknown>>
    : [];
  const observedControls = Array.isArray(detailRecord(evidenceQuality.observed_controls).items)
    ? detailRecord(evidenceQuality.observed_controls).items as Array<Record<string, unknown>>
    : [];
  const observedRisks = Array.isArray(detailRecord(evidenceQuality.observed_risks).items)
    ? detailRecord(evidenceQuality.observed_risks).items as Array<Record<string, unknown>>
    : [];
  const revalidationImpacts = Array.isArray(detailRecord(assurance.revalidation_impact).items)
    ? detailRecord(assurance.revalidation_impact).items as Array<Record<string, unknown>>
    : [];
  const trustDrivers = Array.isArray(detailRecord(assurance.trust_drivers).items)
    ? detailRecord(assurance.trust_drivers).items as Array<Record<string, unknown>>
    : [];
  const revalidationTriggers = Array.isArray(detailRecord(assurance.revalidation_triggers).items)
    ? detailRecord(assurance.revalidation_triggers).items as Array<Record<string, unknown>>
    : [];
  const ceiTimelineItems = Array.isArray(timeline.items)
    ? timeline.items as Array<Record<string, unknown>>
    : [];
  const relationshipSection = detailRecord(graph.section);
  const relationshipItems = Array.isArray(relationshipSection.items)
    ? relationshipSection.items as Array<Record<string, unknown>>
    : [];
  const evidenceBackedEdges = Array.isArray(graph.evidence_backed_edges)
    ? graph.evidence_backed_edges as Array<Record<string, unknown>>
    : [];

  return (
    <article className="rounded-xl border border-slate-200 bg-white p-3.5">
      <div className="flex flex-wrap items-center gap-1.5">
        <StatusPill>{claim.lifecycle}</StatusPill>
        <StatusPill>{claim.visibility}</StatusPill>
        <span className="text-[9px] text-slate-500">Claim {claim.claim_number ?? claim.claim_id ?? "—"} · v{claim.version_number}</span>
      </div>
      <h3 className="mt-2 text-xs font-semibold text-slate-950">{claim.name}</h3>
      <div className="mt-2 grid gap-2 sm:grid-cols-3">
        <div className="rounded-lg bg-slate-50 p-2">
          <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">TVS verification</div>
          <div className="mt-1 text-[10px] font-semibold text-slate-800">{tvs?.availability === "CANONICAL_VERIFICATION_AVAILABLE" ? "Canonical verification available" : tvs?.availability === "NOT_IN_LOCKED_PUBLIC_SCOPE" ? "Outside locked/public scope" : "Unavailable"}</div>
        </div>
        <div className="rounded-lg bg-slate-50 p-2">
          <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">CEI projection</div>
          <div className="mt-1 text-[10px] font-semibold text-slate-800">{cei?.availability === "CURRENT_HASH_MATCH" ? "Current hash match" : cei?.availability ? cei.availability.replaceAll("_", " ").toLowerCase() : "Not returned"}</div>
        </div>
        <div className="rounded-lg bg-slate-50 p-2">
          <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Mapped connections</div>
          <div className="mt-1 text-[10px] font-semibold text-slate-800">{claim.mapped_connection_count.toLocaleString()}</div>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
        <span className="text-[9px] text-slate-500">Canonical owner: Claim Operations · Exact claim version</span>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={toggleDetail}
            disabled={claim.claim_id === null || detailLoading}
            aria-expanded={detailOpen}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {detailOpen ? "Hide detail" : "View CEI, TVS & assurance"}
          </button>
          {claimHref ? (
            <Link href={claimHref} className="inline-flex items-center gap-1.5 rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white hover:bg-slate-800">
              Open canonical claim <ArrowRight className="h-3 w-3" aria-hidden="true" />
            </Link>
          ) : <StatusPill>Canonical claim identifier unavailable</StatusPill>}
        </div>
      </div>
      {detailOpen ? (
        <div className="mt-4 space-y-3 border-t border-slate-100 pt-3">
          {detailLoading ? (
            <div role="status" className="text-xs text-slate-500"><LoaderCircle className="mr-2 inline h-4 w-4 animate-spin" aria-hidden="true" /> Loading exact-version CEI, TVS and assurance detail…</div>
          ) : null}
          {detailError ? (
            <div role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950">
              {detailError.message}
              <button type="button" onClick={() => void loadDetail()} className="ml-2 font-semibold underline">Retry</button>
            </div>
          ) : null}
          {detail ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-[10px] font-semibold text-slate-900">Claim Evidence Intelligence</div>
                <StatusPill tone={ceiDetail?.availability === "AVAILABLE" ? "green" : "amber"}>{ceiDetail?.availability ?? "NOT_AVAILABLE"}</StatusPill>
              </div>
              <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                <div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Decision</div><div className="mt-1 text-[10px] font-semibold text-slate-900">{detailText(decision.state ?? "Not established")}</div><div className="mt-1 text-[10px] text-slate-600">{detailText(decision.title)}</div></div>
                <div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Question alignment</div><div className="mt-1 text-[10px] font-semibold text-slate-900">{detailText(detailRecord(assessment.questions).alignment_state)}</div></div>
                <div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Evaluated requirements</div><div className="mt-1 text-[10px] font-semibold text-slate-900">{detailText(detailRecord(assessment.requirement_summary).evaluated_requirement_count)}</div></div>
                <div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Snapshot provenance</div><div className="mt-1 text-[10px] font-semibold text-slate-900">{detailText(ceiDetail?.snapshot?.provenance_status)}</div><div className="mt-1 text-[9px] text-slate-500">{detailText(ceiDetail?.snapshot?.generated_at)}</div></div>
              </div>
              {decision.summary ? <p className="rounded-lg border border-slate-200 p-3 text-[10px] leading-5 text-slate-700">{detailText(decision.summary)}</p> : null}
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="text-[10px] font-semibold text-slate-900">Canonical decision question and scope</div>
                <div className="mt-2 space-y-2">
                  {([
                    ["Canonical question", detailRecord(assessment.questions).canonical_question],
                    ["Submitted question", detailRecord(assessment.questions).submitted_question],
                    ["Effective decision question", detailRecord(assessment.questions).effective_decision_question],
                    ["Alignment limitation", detailRecord(assessment.questions).alignment_limitation],
                  ] as Array<[string, unknown]>).map(([label, value]) => (
                    <div key={String(label)} className="rounded-lg bg-slate-50 p-2">
                      <div className="text-[9px] text-slate-500">{label}</div>
                      <div className="mt-1 text-[10px] leading-4 text-slate-800">{detailText(value)}</div>
                    </div>
                  ))}
                  <div className="text-[9px] text-slate-500">
                    Declared period: {detailText(detailRecord(assessment.declared_period).start)} – {detailText(detailRecord(assessment.declared_period).end)} ·
                    Observed evidence period: {detailText(detailRecord(assessment.observed_evidence_period).start)} – {detailText(detailRecord(assessment.observed_evidence_period).end)}
                  </div>
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-[10px] font-semibold text-slate-900">Requirement-by-requirement assessment</h4>
                  <StatusPill>{requirementAssessments.length} returned</StatusPill>
                </div>
                <div className="mt-1 grid gap-1 text-[9px] text-slate-500 sm:grid-cols-3">
                  <span>Profile requirements: {detailText(detailRecord(assessment.requirement_summary).profile_requirement_count)}</span>
                  <span>Evaluated: {detailText(detailRecord(assessment.requirement_summary).evaluated_requirement_count)}</span>
                  <span>Not evaluated: {detailText(detailRecord(assessment.requirement_summary).not_evaluated_requirement_count)}</span>
                </div>
                {requirementAssessments.length ? (
                  <div className="mt-3 space-y-2">
                    {requirementAssessments.map((item, index) => {
                      const coverage = detailRecord(item.evidence_coverage);
                      const missing = Array.isArray(coverage.missing_expected_classes) ? coverage.missing_expected_classes : [];
                      return (
                        <div key={String(item.requirement_id ?? item.requirement_code ?? index)} className="rounded-lg bg-slate-50 p-2.5">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="text-[10px] font-semibold text-slate-900">{detailText(item.requirement_title ?? item.title ?? item.requirement_code ?? item.requirement_id)}</div>
                            <StatusPill>{detailText(item.outcome ?? item.assessment_state ?? item.state ?? "Not supplied")}</StatusPill>
                          </div>
                          <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[9px] text-slate-600">
                            <span>Applicability: {detailText(item.applicability_state ?? item.applicability)}</span>
                            <span>Epistemic support: {detailText(item.epistemic_support)}</span>
                            <span>Evidence condition: {detailText(item.evidence_condition)}</span>
                          </div>
                          {coverage.expected_class_count !== undefined ? (
                            <div className="mt-1 text-[9px] text-slate-600">
                              Evidence classes: {detailText(coverage.eligible_class_count)} eligible / {detailText(coverage.observed_class_count)} observed / {detailText(coverage.expected_class_count)} expected
                              {coverage.eligibility_state ? ` · ${String(coverage.eligibility_state)}` : ""}
                            </div>
                          ) : null}
                          {missing.length ? <div className="mt-1 text-[9px] leading-4 text-amber-900">Missing expected classes: {missing.map(detailText).join(" · ")}</div> : null}
                          {item.next_step ? <div className="mt-1 text-[9px] leading-4 text-slate-600">Next step: {detailText(item.next_step)}</div> : null}
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <p className="mt-2 text-[10px] leading-4 text-slate-600">No requirement-level assessment records were supplied by this CEI projection. The profile does not infer requirement outcomes from Registry volume.</p>
                )}
                {assessment.requirement_assessments_truncated ? <p className="mt-2 text-[9px] text-slate-500">The canonical requirement assessment list is bounded; additional assessments remain in the CEI source.</p> : null}
                {decision.boundary ? <p className="mt-2 text-[9px] leading-4 text-slate-500">{String(decision.boundary)}</p> : null}
              </div>
              <div className="grid gap-2 lg:grid-cols-2">
                <DetailItems title="Key findings" items={Array.isArray(detailRecord(decisionIntelligence.key_findings).items) ? detailRecord(decisionIntelligence.key_findings).items as Array<Record<string, unknown>> : []} />
                <DetailItems title="Supporting findings" items={supportingFindings} />
                <DetailItems title="Observed controls" items={observedControls} />
                <DetailItems title="Observed risks" items={observedRisks} />
                <DetailItems title="Evidence limitations" items={Array.isArray(detailRecord(evidenceQuality.weaknesses_limitations).items) ? detailRecord(evidenceQuality.weaknesses_limitations).items as Array<Record<string, unknown>> : []} />
                <DetailItems title="Revalidation impact" items={revalidationImpacts} />
                <DetailItems title="Trust drivers" items={trustDrivers} />
                <DetailItems title="Revalidation triggers" items={revalidationTriggers} />
              </div>
              {ceiTimelineItems.length ? (
                <div className="rounded-lg border border-slate-200 p-3">
                  <div className="text-[10px] font-semibold text-slate-900">CEI evidence timeline</div>
                  <div className="mt-2 space-y-2">
                    {ceiTimelineItems.map((item, index) => (
                      <div key={String(item.item_id ?? item.event_type ?? index)} className="border-l-2 border-slate-200 pl-2">
                        <div className="text-[10px] font-semibold text-slate-800">{detailText(item.event_type ?? item.title ?? item.source_label)}</div>
                        <div className="mt-0.5 text-[9px] leading-4 text-slate-600">{detailText(item.statement ?? item.display_summary ?? item.meaning)}</div>
                        <div className="mt-0.5 text-[9px] text-slate-500">{detailText(item.source_system ?? item.source_type)} · {detailText(item.timing_basis ?? item.source_event_time ?? item.source_observed_at)}</div>
                      </div>
                    ))}
                  </div>
                  <p className="mt-2 text-[9px] text-slate-500">CEI evidence timeline is a source-evidence chronology; it is distinct from Temporal Trust ledger events below. Chronological proximity does not establish causation.</p>
                </div>
              ) : null}
              <div className="grid gap-2 lg:grid-cols-2">
                <DetailItems title="Relationship dependencies" items={relationshipItems} />
                <DetailItems title="Evidence-backed relationship edges" items={evidenceBackedEdges} />
              </div>
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-[10px] font-semibold text-slate-900">TVS Verification</div>
                  <StatusPill tone={detail.tvs_verification.availability === "CANONICAL_VERIFICATION_AVAILABLE" ? "green" : "amber"}>{detail.tvs_verification.availability}</StatusPill>
                </div>
                <div className="mt-2 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                  <div><div className="text-[9px] text-slate-500">Verification state</div><div className="text-xs font-semibold text-slate-900">{detailText(verification?.state)}</div></div>
                  <div><div className="text-[9px] text-slate-500">Verification band</div><div className="text-xs font-semibold text-slate-900">{detailText(verification?.band)}</div></div>
                  <div><div className="text-[9px] text-slate-500">Canonical score</div><div className="text-xs font-semibold text-slate-900">{verification?.score === null || verification?.score === undefined ? "Not supplied" : `${verification.score} / ${verification.maximum ?? "—"}`}</div></div>
                  <div><div className="text-[9px] text-slate-500">Method / generated</div><div className="text-xs font-semibold text-slate-900">{detailText(verification?.version)}</div><div className="text-[9px] text-slate-500">{detailText(verification?.generated_at)}</div></div>
                </div>
                {verification?.limitations?.length ? <p className="mt-2 text-[10px] leading-5 text-amber-900">Limitations: {verification.limitations.join(" · ")}</p> : null}
                {verification?.notes?.length ? <p className="mt-1 text-[10px] leading-5 text-slate-600">Notes: {verification.notes.join(" · ")}</p> : null}
                {detail.tvs_verification.verification_path ? <a href={detail.tvs_verification.verification_path} target="_blank" rel="noreferrer" className="mt-2 inline-flex text-[10px] font-semibold text-blue-700 underline">Open canonical verification record</a> : null}
                <p className="mt-2 text-[9px] leading-4 text-slate-500">{detail.tvs_verification.notice}</p>
              </div>
              <div className="rounded-lg border border-slate-200 p-3">
                <div className="text-[10px] font-semibold text-slate-900">Continuous Assurance</div>
                <div className="mt-2 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                  <div><div className="text-[9px] text-slate-500">Temporal state</div><div className="text-xs font-semibold text-slate-900">{detailText(revalidation.temporal_state)}</div></div>
                  <div><div className="text-[9px] text-slate-500">Revalidation required</div><div className="text-xs font-semibold text-slate-900">{detailText(revalidation.revalidation_required)}</div></div>
                  <div><div className="text-[9px] text-slate-500">Follow-up actions</div><div className="text-xs font-semibold text-slate-900">{detailText(actions.item_count)}</div></div>
                  <div><div className="text-[9px] text-slate-500">Timeline events</div><div className="text-xs font-semibold text-slate-900">{detailText(timeline.item_count)}</div></div>
                </div>
                <div className="mt-2 text-[9px] leading-4 text-slate-500">Relationship graph: {detailText(graphSummary.node_count)} nodes · {detailText(graphSummary.edge_count)} edges. CEI does not treat unresolved relationship candidates as established facts.</div>
                <DetailItems title="Governed follow-up actions" items={Array.isArray(actions.items) ? actions.items as Array<Record<string, unknown>> : []} />
                <p className="mt-2 text-[9px] leading-4 text-slate-500">{detail.assurance.notice}</p>
              </div>
              {ceiDetail?.notice ? <p className="text-[9px] leading-4 text-slate-500">{ceiDetail.notice}</p> : null}
            </>
          ) : null}
        </div>
      ) : null}
    </article>
  );
}

function getPillarClaims(
  projection: PTLInstitutionalClaimsProjection | null,
  pillarNumber: number,
): PTLInstitutionalClaimPillar | null {
  return projection?.pillars.find((pillar) => pillar.pillar_number === pillarNumber) ?? null;
}

type PTLPillarMappedClaimSourceRow = {
  claim: PTLInstitutionalClaim;
  analytics: PTLInstitutionalClaimVersionAnalyticsProjection | PTLInstitutionalClaimVersionTIAnalyticsProjection | null;
  analyticsState: string;
  evidence: PTLInstitutionalClaimVersionEvidenceMarketDependencies | null;
  evidenceState: string;
  market: PTLInstitutionalClaimVersionMarketContext | null;
  marketState: string;
  events: PTLInstitutionalClaimVersionEventsTimeline | null;
  eventsState: string;
  historical: PTLHistoricalProfileIntelligence | null;
  historicalState: string;
};

function PTLPillarMappedClaimIntelligenceSection({
  workspaceId,
  subjectId,
  pillarNumber,
  claims,
  mayHaveMore,
}: {
  workspaceId: number;
  subjectId: string;
  pillarNumber: number;
  claims: PTLInstitutionalClaim[];
  mayHaveMore: boolean;
}) {
  const [loadState, setLoadState] = useState<{
    key: string;
    rows: PTLPillarMappedClaimSourceRow[];
    loading: boolean;
    loaded: boolean;
    failure: string;
  } | null>(null);
  const requestKey = [workspaceId, subjectId, pillarNumber, claims.map((item) => `${item.claim_id}:${item.version_number}`).join(",")].join("|");
  const sequenceRef = useRef(0);
  const activeState = loadState?.key === requestKey
    ? loadState
    : { key: requestKey, rows: [], loading: false, loaded: false, failure: "" };
  const rows = activeState.rows;
  const loading = activeState.loading;
  const loaded = activeState.loaded;
  const failure = activeState.failure;

  const loadAllMappedClaims = async () => {
    if (loading || loaded || !claims.length) return;
    const validClaims = claims.filter((claim) =>
      claim.claim_id !== null && claim.claim_id > 0 && claim.version_number > 0,
    );
    const batchLimit = 50;
    const boundedClaims = validClaims.slice(0, batchLimit);
    const sequence = sequenceRef.current + 1;
    sequenceRef.current = sequence;
    const activeKey = requestKey;
    setLoadState({ key: activeKey, rows: [], loading: true, loaded: false, failure: "" });
    const collected: PTLPillarMappedClaimSourceRow[] = [];

    for (let offset = 0; offset < boundedClaims.length; offset += 3) {
      if (sequenceRef.current !== sequence) return;
      const batch = boundedClaims.slice(offset, offset + 3);
      const results = await Promise.all(batch.map(async (claim) => {
        const claimId = claim.claim_id as number;
        const version = claim.version_number;
        const analyticsRequest = pillarNumber === 12
          ? getPTLInstitutionalClaimVersionTrustIntelligenceAnalytics(workspaceId, subjectId, claimId, version)
          : getPTLInstitutionalClaimVersionAnalytics(workspaceId, subjectId, claimId, version);
        const evidenceRequest = getPTLInstitutionalClaimVersionEvidenceMarketDependencies(workspaceId, subjectId, claimId, version);
        const marketRequest = getPTLInstitutionalClaimVersionMarketContext(workspaceId, subjectId, claimId, version);
        const eventsRequest = getPTLInstitutionalClaimVersionEventsTimeline(workspaceId, subjectId, claimId, version, 25);
        const eligibleHistory = String(claim.lifecycle ?? "").toUpperCase() === "LOCKED" &&
          String(claim.visibility ?? "").toUpperCase() === "PUBLIC";
        const historyRequest = eligibleHistory
          ? getPTLClaimHistoricalProfileIntelligence(workspaceId, claimId, version, { page: 1, pageSize: 25 })
          : Promise.resolve(null);
        const [analyticsResult, evidenceResult, marketResult, eventsResult, historyResult] =
          await Promise.allSettled([analyticsRequest, evidenceRequest, marketRequest, eventsRequest, historyRequest]);

        const exact = <T extends { workspace_id: number; subject_id: string; claim_id: number; version_number: number }>(
          result: PromiseSettledResult<T>,
        ): result is PromiseFulfilledResult<T> =>
          result.status === "fulfilled" &&
          result.value.workspace_id === workspaceId &&
          result.value.subject_id === subjectId &&
          result.value.claim_id === claimId &&
          result.value.version_number === version;

        const analyticsExact = analyticsResult.status === "fulfilled" &&
          analyticsResult.value.workspace_id === workspaceId &&
          (pillarNumber === 12
            ? (analyticsResult.value as PTLInstitutionalClaimVersionTIAnalyticsProjection).claim_id === claimId &&
              (analyticsResult.value as PTLInstitutionalClaimVersionTIAnalyticsProjection).version_number === version
            : (analyticsResult.value as PTLInstitutionalClaimVersionAnalyticsProjection).subject_id === subjectId &&
              (analyticsResult.value as PTLInstitutionalClaimVersionAnalyticsProjection).claim.claim_id === claimId &&
              (analyticsResult.value as PTLInstitutionalClaimVersionAnalyticsProjection).claim.version_number === version);
        const historyExact = historyResult.status === "fulfilled" && historyResult.value !== null &&
          historyResult.value.workspace_id === workspaceId &&
          historyResult.value.claim.claim_id === claimId &&
          historyResult.value.claim.version_number === version;

        return {
          claim,
          analytics: analyticsExact ? analyticsResult.value as PTLInstitutionalClaimVersionAnalyticsProjection | PTLInstitutionalClaimVersionTIAnalyticsProjection : null,
          analyticsState: analyticsExact
            ? "AVAILABLE"
            : analyticsResult.status === "rejected" ? "UNAVAILABLE" : "IDENTITY_MISMATCH_OR_NOT_RETURNED",
          evidence: exact(evidenceResult) ? evidenceResult.value : null,
          evidenceState: exact(evidenceResult) ? evidenceResult.value.availability : evidenceResult.status === "rejected" ? "UNAVAILABLE" : "IDENTITY_MISMATCH_OR_NOT_RETURNED",
          market: exact(marketResult) ? marketResult.value : null,
          marketState: exact(marketResult) ? marketResult.value.availability : marketResult.status === "rejected" ? "UNAVAILABLE_OR_NOT_AUTHORIZED" : "IDENTITY_MISMATCH_OR_NOT_RETURNED",
          events: exact(eventsResult) ? eventsResult.value : null,
          eventsState: exact(eventsResult) ? eventsResult.value.count ? "AVAILABLE" : "NO_EVENTS_RETURNED" : eventsResult.status === "rejected" ? "UNAVAILABLE_OR_NOT_AUTHORIZED" : "IDENTITY_MISMATCH_OR_NOT_RETURNED",
          historical: historyExact ? historyResult.value as PTLHistoricalProfileIntelligence : null,
          historicalState: eligibleHistory
            ? historyExact ? "AVAILABLE" : historyResult.status === "rejected" ? "UNAVAILABLE" : "NOT_RETURNED_OR_IDENTITY_MISMATCH"
            : "NOT_IN_LOCKED_PUBLIC_SCOPE",
        } satisfies PTLPillarMappedClaimSourceRow;
      }));
      collected.push(...results);
      if (sequenceRef.current === sequence) {
        setLoadState({ key: activeKey, rows: [...collected], loading: true, loaded: false, failure: "" });
      }
    }

    if (sequenceRef.current === sequence) {
      setLoadState({
        key: activeKey,
        rows: [...collected],
        loading: false,
        loaded: true,
        failure: boundedClaims.length < validClaims.length || mayHaveMore
          ? `Bounded source load: ${boundedClaims.length} of ${validClaims.length} returned versions. The canonical claim scan may contain additional mapped versions.`
          : "",
      });
    }
  };

  const statusCounts = (key: keyof PTLPillarMappedClaimSourceRow) =>
    rows.filter((row) => row[key] !== null).length;
  const crossClaimSummary = useMemo(() => rows.reduce((summary, row) => {
    summary.analytics += row.analytics ? 1 : 0;
    summary.registryObjects += row.evidence?.evidence?.references?.length ?? 0;
    summary.marketObservations += row.market?.market_context?.observation_references?.length ?? 0;
    summary.marketStates += row.market?.market_context?.environment_state_references?.length ?? 0;
    summary.dependencies += row.evidence?.dependencies?.relationship_edges?.length ?? 0;
    summary.temporalEvents += row.events?.events.length ?? 0;
    summary.historicalRecords += row.historical?.register.items.length ?? 0;
    return summary;
  }, {
    analytics: 0,
    registryObjects: 0,
    marketObservations: 0,
    marketStates: 0,
    dependencies: 0,
    temporalEvents: 0,
    historicalRecords: 0,
  }), [rows]);

  return (
    <section className="mt-4 rounded-xl border border-slate-200 p-3" aria-labelledby="pillar-mapped-claim-intelligence-heading">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 id="pillar-mapped-claim-intelligence-heading" className="text-xs font-semibold text-slate-900">Mapped claim intelligence across this pillar</h3>
          <p className="mt-1 text-[10px] leading-5 text-slate-600">Loads canonical source projections for each returned mapped claim version, rather than treating the first claim as the entire pillar. Every row is checked against its exact workspace, subject, claim and version.</p>
        </div>
        <button type="button" onClick={() => void loadAllMappedClaims()} disabled={loading || loaded || !claims.length} className="rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white disabled:opacity-50">
          {loading ? "Loading mapped claims…" : loaded ? "Mapped source projections loaded" : "Load all mapped claim versions"}
        </button>
      </div>
      <div className="mt-3 flex flex-wrap gap-2 text-[9px] text-slate-600">
        <StatusPill>{claims.length} mapped versions returned</StatusPill>
        {loaded ? <StatusPill>{rows.length} source rows</StatusPill> : null}
        {loaded ? <StatusPill>{statusCounts("analytics")} analytics reads</StatusPill> : null}
        {loaded ? <StatusPill>{statusCounts("evidence")} Registry reads</StatusPill> : null}
        {loaded ? <StatusPill>{statusCounts("events")} Temporal Trust reads</StatusPill> : null}
        {loaded ? <StatusPill>{statusCounts("historical")} historical reads</StatusPill> : null}
      </div>
      {loaded ? (
        <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4 xl:grid-cols-7" data-testid="ptl-cross-claim-intelligence-summary">
          {([
            ["Exact analytics", crossClaimSummary.analytics],
            ["Registry references", crossClaimSummary.registryObjects],
            ["Market observations", crossClaimSummary.marketObservations],
            ["Market states", crossClaimSummary.marketStates],
            ["Dependency edges", crossClaimSummary.dependencies],
            ["Temporal events", crossClaimSummary.temporalEvents],
            ["Historical records", crossClaimSummary.historicalRecords],
          ] as const).map(([label, count]) => (
            <div key={label} className="rounded-lg border border-slate-200 bg-slate-50 p-2">
              <div className="text-[8px] font-semibold uppercase tracking-wide text-slate-500">{label}</div>
              <div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">{count.toLocaleString()}</div>
            </div>
          ))}
        </div>
      ) : null}
      {failure ? <p className="mt-2 text-[9px] leading-4 text-amber-900">{failure}</p> : null}
      {loading && !rows.length ? <p role="status" className="mt-3 text-xs text-slate-500">Reading mapped source versions in bounded batches…</p> : null}
      {rows.length ? (
        <div className="mt-3 space-y-3">
          {rows.map((row) => {
            const analyticsRecord = detailRecord(row.analytics);
            const analyticsPayload = detailRecord(analyticsRecord.analytics);
            const das = detailRecord(analyticsPayload.das);
            const tps = detailRecord(analyticsPayload.tps);
            const tiPillars = detailRecord(analyticsRecord.pillar_intelligence);
            const isTI = pillarNumber === 12;
            const evidence = detailRecord(row.evidence?.evidence);
            const market = detailRecord(row.market?.market_context);
            const historyTracks = detailRecord(row.historical?.tracks);
            return (
              <article key={`${row.claim.claim_id}:${row.claim.version_number}`} className="rounded-lg border border-slate-200 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-[10px] font-semibold text-slate-900">{row.claim.name}</div>
                    <div className="mt-0.5 text-[9px] text-slate-500">Claim {row.claim.claim_number ?? row.claim.claim_id} · P{String(row.claim.pillar_number).padStart(2, "0")} · v{row.claim.version_number} · {row.claim.lifecycle} / {row.claim.visibility}</div>
                    {row.claim.claim_id !== null ? (
                      <Link href={`/workspace/${workspaceId}/ucs/${row.claim.claim_id}?version_number=${row.claim.version_number}`} className="mt-1 inline-flex text-[9px] font-semibold text-blue-800 underline underline-offset-2">Open exact claim version</Link>
                    ) : null}
                  </div>
                  <span className="text-[9px] text-slate-500">{row.claim.mapped_connection_count} mapped source connections</span>
                </div>
                <div className="mt-2 grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
                  <div className="rounded-lg bg-slate-50 p-2">
                    <div className="text-[9px] font-semibold text-slate-500">DAS / TPS / TI</div>
                    <div className="mt-1 text-[9px] font-medium">{row.analyticsState.replaceAll("_", " ")}</div>
                    {isTI ? (
                      <div className="mt-1 text-[9px] text-slate-700">State: {detailText(detailRecord(analyticsRecord.state).current)} · Confidence: {detailText(detailRecord(analyticsRecord.state).confidence)} · Readiness: {detailText(detailRecord(analyticsRecord.state).readiness)} · Pillars: {detailText(tiPillars)}</div>
                    ) : (
                      <>
                        <div className="mt-1 text-[9px] text-slate-700">{detailText(das.outputs ?? analyticsRecord.availability ?? "No DAS projection")}</div>
                        <div className="mt-1 text-[9px] text-slate-700">TPS: {detailText(tps.metrics ?? tps.performance ?? "Not reported")}</div>
                      </>
                    )}
                    {analyticsRecord.availability ? <div className="mt-1 text-[9px] text-slate-500">{detailText(analyticsRecord.availability)}</div> : null}
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2">
                    <div className="text-[9px] font-semibold text-slate-500">Evidence Registry</div>
                    <div className="mt-1 text-[9px] font-medium">{row.evidenceState.replaceAll("_", " ")}</div>
                    <div className="mt-1 text-[9px] text-slate-700">Observed objects: {detailText(evidence.observed_registry_object_count ?? evidence.reference_count)}</div>
                    <div className="mt-1 text-[9px] text-slate-700">Requirement support: {detailText(evidence.matched_required_requirement_count)} matched / {detailText(evidence.required_requirement_count)} expected</div>
                    <div className="mt-1 text-[9px] text-slate-700">Coverage: {detailText(evidence.evidence_class_coverage_ratio)}</div>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2">
                    <div className="text-[9px] font-semibold text-slate-500">Market Environment</div>
                    <div className="mt-1 text-[9px] font-medium">{row.marketState?.replaceAll("_", " ") ?? row.marketState}</div>
                    <div className="mt-1 text-[9px] text-slate-700">Scope: {detailText(market.market_scope_code)} · {detailText(market.context_status)}</div>
                    <div className="mt-1 text-[9px] text-slate-700">Period: {detailText(market.period_start)} – {detailText(market.period_end)}</div>
                    <div className="mt-1 text-[9px] text-slate-700">Dimensions: {detailText(market.dimension_codes)}</div>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2">
                    <div className="text-[9px] font-semibold text-slate-500">Temporal Trust</div>
                    <div className="mt-1 text-[9px] font-medium">{row.eventsState.replaceAll("_", " ")}</div>
                    <div className="mt-1 text-[9px] text-slate-700">{row.events?.count ?? 0} events · {row.events?.may_be_truncated ? "bounded" : "returned window"}</div>
                    {(row.events?.events ?? []).slice(0, 3).map((event) => (
                      <div key={event.event_id} className="mt-1 border-t border-slate-200 pt-1 text-[9px] text-slate-700">{event.event_type.replaceAll("_", " ")} · {formatTimelineTimestamp(event.effective_at ?? event.observed_at)}</div>
                    ))}
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2">
                    <div className="text-[9px] font-semibold text-slate-500">Historical Profile</div>
                    <div className="mt-1 text-[9px] font-medium">{row.historicalState.replaceAll("_", " ")}</div>
                    {row.historical ? (
                      <div className="mt-1 text-[9px] text-slate-700">
                        Market: {detailText(detailRecord(historyTracks.market_state).status)} · Performance: {detailText(detailRecord(historyTracks.strategy_performance).status)} · Drawdown: {detailText(detailRecord(historyTracks.drawdown_recovery).status)} · Evidence: {detailText(detailRecord(historyTracks.evidence_coverage).status)}
                        <div className="mt-1">Register: {row.historical.register.items.length} records</div>
                      </div>
                    ) : <div className="mt-1 text-[9px] text-slate-600">No eligible historical record was projected for this version.</div>}
                  </div>
                </div>
                <div className="mt-2 flex flex-wrap gap-3 text-[9px] text-slate-500">
                  <span>Analytics exact: {row.analytics ? "yes" : "no"}</span>
                  <span>Evidence exact: {row.evidence ? "yes" : "no"}</span>
                  <span>Market exact: {row.market ? "yes" : "no"}</span>
                  <span>Events exact: {row.events ? "yes" : "no"}</span>
                  <span>History exact: {row.historical ? "yes" : "not eligible / unavailable"}</span>
                </div>
                <details className="mt-3 rounded-lg border border-slate-200 bg-white">
                  <summary className="cursor-pointer px-3 py-2 text-[9px] font-semibold text-slate-800">Inspect all returned source details for this exact claim version</summary>
                  <div className="grid gap-3 border-t border-slate-200 p-3 lg:grid-cols-2">
                    <div className="rounded-lg bg-slate-50 p-3">
                      <div className="text-[9px] font-semibold text-slate-700">DAS / TPS / Trust Intelligence outputs</div>
                      <p className="mt-1 break-words text-[9px] leading-5 text-slate-700">{detailText(das.outputs ?? analyticsRecord.analytics ?? analyticsRecord.state ?? "No exact analytical values returned.")}</p>
                      <p className="mt-2 text-[8px] leading-4 text-slate-500">Canonical owner: {pillarNumber === 12 ? "Trust Intelligence" : "DAS / TPS as applicable"}. PTL displays returned values and does not recompute them.</p>
                    </div>
                    <div className="rounded-lg bg-slate-50 p-3">
                      <div className="text-[9px] font-semibold text-slate-700">Evidence Registry · exact references</div>
                      {(row.evidence?.evidence.references ?? []).length ? (
                        <div className="mt-2 space-y-2">
                          {row.evidence!.evidence.references.map((reference) => (
                            <div key={reference.canonical_evidence_id} className="rounded-md border border-slate-200 bg-white p-2">
                              <div className="break-all text-[8px] font-semibold text-slate-900">{reference.canonical_evidence_id}</div>
                              <div className="mt-1 text-[8px] text-slate-600">{reference.evidence_type} · v{reference.evidence_version} · {reference.lifecycle}</div>
                              <div className="mt-1 break-all font-mono text-[8px] text-slate-500">{reference.evidence_hash}</div>
                            </div>
                          ))}
                        </div>
                      ) : <p className="mt-2 text-[9px] text-slate-600">No exact Registry references returned for this claim version.</p>}
                    </div>
                    <div className="rounded-lg bg-slate-50 p-3">
                      <div className="text-[9px] font-semibold text-slate-700">Market Environment · source observations and release vintages</div>
                      {(row.market?.market_context?.observation_references ?? []).length ? (
                        <div className="mt-2 space-y-2">
                          {row.market!.market_context!.observation_references!.map((observation) => (
                            <div key={observation.observation_id} className="rounded-md border border-slate-200 bg-white p-2">
                              <div className="text-[8px] font-semibold text-slate-900">{observation.series_name ?? observation.series_code ?? "Observation"}</div>
                              <div className="mt-1 text-[8px] text-slate-700">{observation.period} · {observation.value ?? "Value not reported"} {observation.unit ?? ""}</div>
                              <div className="mt-1 text-[8px] text-slate-500">{observation.provider_name ?? observation.provider_code ?? "Provider not supplied"} · {observation.temporal_availability_basis ?? "Timing basis unavailable"}</div>
                              <div className="mt-1 text-[8px] text-slate-500">Published {observation.release_published_at ?? observation.released_at ?? "not reported"} · Vintage {observation.release_vintage_date ?? observation.vintage_date ?? "not reported"} · Revision {observation.revision_number ?? "not reported"}</div>
                              <div className="mt-1 break-all font-mono text-[8px] text-slate-500">Observation {observation.observation_id} · release {observation.release_id ?? "not linked"}</div>
                            </div>
                          ))}
                        </div>
                      ) : <p className="mt-2 text-[9px] text-slate-600">No eligible source observation reference was projected for this exact version.</p>}
                      {(row.market?.market_context?.environment_state_references ?? []).length ? (
                        <div className="mt-2 space-y-1">
                          {row.market!.market_context!.environment_state_references!.map((state) => (
                            <div key={state.id} className="rounded-md border border-slate-200 bg-white p-2">
                              <div className="text-[8px] font-semibold text-slate-800">{state.dimension_name ?? state.dimension_code} · {state.state_label ?? "State not labelled"}</div>
                              <div className="mt-1 text-[8px] text-slate-500">{state.as_of_date} · {state.directional_state ?? "Direction not reported"} · {state.confidence_band ?? "Confidence not reported"}</div>
                              <div className="mt-1 text-[8px] text-slate-500">Snapshot {state.snapshot_id ?? "not supplied"} · {state.coherence_status ?? "Coherence not supplied"} · {state.freshness_status ?? "Freshness not supplied"}</div>
                            </div>
                          ))}
                        </div>
                      ) : null}
                      {row.market?.market_context?.observation_references_truncated || row.market?.market_context?.environment_state_references_truncated
                        ? <p className="mt-2 text-[8px] text-amber-900">Market references are bounded by the source projection; additional records may exist.</p>
                        : null}
                    </div>
                    <div className="rounded-lg bg-slate-50 p-3">
                      <div className="text-[9px] font-semibold text-slate-700">Temporal Trust · exact events and explicit pillar scope</div>
                      {(row.events?.events ?? []).length ? (
                        <div className="mt-2 space-y-2">
                          {row.events!.events.map((event) => (
                            <div key={event.event_id} className="rounded-md border border-slate-200 bg-white p-2">
                              <div className="text-[8px] font-semibold text-slate-900">{event.event_type.replaceAll("_", " ")} · {event.materiality}</div>
                              <div className="mt-1 text-[8px] text-slate-600">{event.source_type} · {event.timestamp_basis === "EFFECTIVE_AT" ? "Effective" : "Observed"} · {formatTimelineTimestamp(event.effective_at ?? event.observed_at)}</div>
                              <div className="mt-1 text-[8px] text-slate-500">{event.affected_pillars.join(" · ") || "No affected pillar scope supplied"}</div>
                              <div className="mt-1 break-all text-[8px] text-slate-500">{event.source_reference ?? "Source reference not supplied"} · {event.revalidation_scope ?? "Revalidation scope not supplied"}</div>
                            </div>
                          ))}
                        </div>
                      ) : <p className="mt-2 text-[9px] text-slate-600">No event records returned for this exact version.</p>}
                      {row.events?.may_be_truncated ? <p className="mt-2 text-[8px] text-amber-900">Temporal Trust returned a bounded event window.</p> : null}
                    </div>
                    <div className="rounded-lg bg-slate-50 p-3 lg:col-span-2">
                      <div className="text-[9px] font-semibold text-slate-700">Canonical cross-pillar dependencies</div>
                      {row.evidence?.dependencies?.availability === "AVAILABLE" ? (
                        <RelationshipEdgeGroups
                          edges={row.evidence.dependencies.relationship_edges as unknown[]}
                          total={row.evidence.dependencies.relationship_edges_total}
                          truncated={row.evidence.dependencies.relationship_edges_truncated}
                        />
                      ) : <p className="mt-2 text-[9px] text-slate-600">No canonical dependency edges were returned for this exact claim version.</p>}
                    </div>
                    {row.historical ? (
                      <div className="rounded-lg bg-slate-50 p-3 lg:col-span-2">
                        <div className="text-[9px] font-semibold text-slate-700">Historical Profile · exact version</div>
                        <div className="mt-1 text-[9px] leading-5 text-slate-700">Register {row.historical.register.items.length} records · market state {detailText(detailRecord(historyTracks.market_state).status)} · strategy {detailText(detailRecord(historyTracks.strategy_performance).status)} · drawdown {detailText(detailRecord(historyTracks.drawdown_recovery).status)} · evidence {detailText(detailRecord(historyTracks.evidence_coverage).status)}</div>
                        {row.historical.register.items.slice(0, 12).map((item, index) => (
                          <div key={`${item.record_type}:${item.title ?? index}:${index}`} className="mt-2 border-t border-slate-200 pt-2">
                            <div className="text-[8px] font-semibold text-slate-800">{item.title ?? item.record_type}</div>
                            <div className="text-[8px] text-slate-500">{item.record_type.replaceAll("_", " ")} · {String(item.event_occurred_at ?? item.source_published_at ?? item.source_as_of_at ?? item.registered_at ?? "Time not supplied")}</div>
                          </div>
                        ))}
                      </div>
                    ) : null}
                  </div>
                </details>
              </article>
            );
          })}
        </div>
      ) : loaded ? <p className="mt-3 text-xs text-slate-600">No valid mapped claim versions were available for the source read.</p> : null}
    </section>
  );
}

function PTLAnalyticsSection({
  pillarNumber,
  selectedClaim,
  readState,
}: {
  pillarNumber: number;
  selectedClaim: PTLInstitutionalClaim | null;
  readState: PTLPillarProfileReadState | null;
}) {
  if (pillarNumber === 12) {
    return (
      <section id="analytics" aria-labelledby="analytics-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 id="analytics-heading" className="text-sm font-semibold text-slate-950">Trust Intelligence Analytics</h2>
            <p className="mt-1 text-xs leading-5 text-slate-600">Canonical P12 synthesis for the selected exact claim version. PTL presents the Trust Intelligence authority and does not recalculate its state or metrics.</p>
          </div>
          <StatusPill tone="violet">P12 synthesis</StatusPill>
        </div>
        {!selectedClaim ? (
          <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">No exact subject-linked P12 claim version is available.</div>
        ) : readState?.loading ? (
          <div role="status" className="mt-4 text-xs text-slate-500"><LoaderCircle className="mr-2 inline h-4 w-4 animate-spin" aria-hidden="true" /> Loading canonical Trust Intelligence analytics…</div>
        ) : readState?.analyticsError ? (
          <div role="status" className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950">{readState.analyticsError.message}</div>
        ) : readState?.analytics ? (
          <div className="mt-4 space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <StatusPill tone="green">{readState.analytics.availability.status}</StatusPill>
              <StatusPill>Claim {readState.analytics.claim_id} · v{readState.analytics.version_number}</StatusPill>
              <StatusPill>{String(readState.analytics.metadata.materialization_status ?? "Materialization status unavailable")}</StatusPill>
            </div>
            <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
              <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Trust state</div><div className="mt-1 text-sm font-semibold text-slate-950">{readState.analytics.state.current ?? "Not established"}</div></div>
              <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Confidence</div><div className="mt-1 text-sm font-semibold text-slate-950">{readState.analytics.state.confidence ?? "Not supplied"}</div></div>
              <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Readiness</div><div className="mt-1 text-sm font-semibold text-slate-950">{String(readState.analytics.state.readiness ?? "Not supplied")}</div></div>
              <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Trend</div><div className="mt-1 text-sm font-semibold text-slate-950">{readState.analytics.state.trend ?? "Not supplied"}</div></div>
            </div>
            <div className="flex flex-wrap justify-between gap-2 text-[10px] text-slate-500">
              <span>Methodology: {String(readState.analytics.provenance.methodology_version ?? "Not supplied")}</span>
              <span>Snapshot: {String(readState.analytics.provenance.snapshot_id ?? "Not supplied")}</span>
            </div>
            {readState.analytics.limitations.length ? (
              <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-[10px] leading-5 text-amber-950">
                <div className="font-semibold">Canonical limitations</div>
                <ul className="mt-1 list-disc pl-4">{readState.analytics.limitations.map((item, index) => <li key={index}>{item}</li>)}</ul>
              </div>
            ) : null}
            <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
              {Object.values(readState.analytics.pillar_intelligence).map((item) => (
                <div key={item.pillar} className="rounded-lg border border-slate-200 p-3">
                  <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">{item.pillar.replaceAll("_", " ")}</div>
                  <div className="mt-1 text-xs font-semibold text-slate-900">{item.state.current ?? "Not established"}</div>
                  <div className="mt-1 text-[10px] text-slate-500">{item.analytics.available ? String(item.analytics.observation_count ?? 0) + " observations" : "Analytics projection unavailable"}</div>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">The exact-version Trust Intelligence projection is not available.</div>
        )}
      </section>
    );
  }

  const projection = readState?.nativeAnalytics;
  const analytics = projection?.analytics;
  const das = analytics?.das;
  const tps = analytics?.tps;
  const dasOutputs = Object.entries(das?.outputs ?? {});
  const dasStates = das?.output_states ?? {};
  const dasMetadata = das?.output_metadata ?? {};
  const tpsMetrics = Array.isArray(tps?.metrics) ? tps.metrics : [];
  const performance = detailRecord(tps?.performance);

  return (
    <section id="analytics" aria-labelledby="analytics-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="analytics-heading" className="text-sm font-semibold text-slate-950">Native Pillar Analytics</h2>
          <p className="mt-1 text-xs leading-5 text-slate-600">Exact-version analytics from the pillar&apos;s declared domain outputs. DAS owns domain analytics; TPS owns trading-performance measurements. P12 is not used as a substitute.</p>
        </div>
        <StatusPill>{selectedClaim ? `Claim ${selectedClaim.claim_number ?? selectedClaim.claim_id} · v${selectedClaim.version_number}` : "No mapped version"}</StatusPill>
      </div>
      {!selectedClaim ? (
        <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">No exact subject-linked claim version is available for this pillar.</div>
      ) : readState?.loading ? (
        <div role="status" className="mt-4 text-xs text-slate-500"><LoaderCircle className="mr-2 inline h-4 w-4 animate-spin" aria-hidden="true" /> Loading the selected claim&apos;s native analytics…</div>
      ) : readState?.nativeAnalyticsError ? (
        <div role="status" className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950">{readState.nativeAnalyticsError.message}</div>
      ) : projection ? (
        <div className="mt-4 space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <StatusPill tone={projection.availability === "AVAILABLE" ? "green" : "amber"}>{projection.availability.replaceAll("_", " ")}</StatusPill>
            <StatusPill>{projection.claim.claim_type} · P{String(projection.claim.pillar_number).padStart(2, "0")}</StatusPill>
            <StatusPill>{projection.authority.expected_owners.join(" · ") || "Owner not declared"}</StatusPill>
          </div>
          {!analytics ? (
            <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50 p-3 text-xs leading-5 text-slate-600">
              No current hash-matched analytics projection was returned for this exact claim version. Existing snapshot and claim records are preserved; no values have been inferred.
            </div>
          ) : (
            <>
              <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">DAS outputs</div><div className="mt-1 text-sm font-semibold text-slate-950">{das?.output_count ?? "Not reported"}</div><div className="text-[9px] text-slate-500">{das?.computed_count ?? "—"} computed</div></div>
                <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">DAS coverage</div><div className="mt-1 text-sm font-semibold text-slate-950">{das?.coverage_ratio == null ? "Not reported" : `${(das.coverage_ratio * 100).toFixed(1)}%`}</div><div className="text-[9px] text-slate-500">{das?.unavailable_count ?? 0} unavailable · {das?.insufficient_count ?? 0} insufficient</div></div>
                <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">TPS measurements</div><div className="mt-1 text-sm font-semibold text-slate-950">{tpsMetrics.length || "Not reported"}</div><div className="text-[9px] text-slate-500">{tps?.availability?.replaceAll("_", " ") ?? "TPS status not reported"}</div></div>
                <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Analytics version</div><div className="mt-1 text-sm font-semibold text-slate-950">{analytics.analytics_version ?? "Not supplied"}</div><div className="text-[9px] text-slate-500">{analytics.claim_profile_version ?? "Profile version not supplied"}</div></div>
              </div>
              {dasOutputs.length ? (
                <div className="rounded-xl border border-slate-200 p-3">
                  <h3 className="text-xs font-semibold text-slate-900">DAS domain outputs</h3>
                  <div className="mt-2 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                    {dasOutputs.map(([key, value]) => {
                      const stateValue = dasStates[key];
                      const metadata = detailRecord(dasMetadata[key]);
                      return (
                        <div key={key} className="rounded-lg bg-slate-50 p-2.5">
                          <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">{key.replaceAll("_", " ")}</div>
                          <div className="mt-1 break-words text-xs font-semibold text-slate-900">{detailText(value)}</div>
                          <div className="mt-1 text-[9px] text-slate-500">{detailText(stateValue ?? metadata.state ?? "State not reported")}{metadata.unit ? ` · ${String(metadata.unit)}` : ""}</div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              ) : (
                <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">The current snapshot contains no DAS output values for this exact version. Configured capability is not presented as a computed result.</div>
              )}
              {tpsMetrics.length || Object.keys(performance).length ? (
                <div className="rounded-xl border border-slate-200 p-3">
                  <h3 className="text-xs font-semibold text-slate-900">TPS performance measurements</h3>
                  <div className="mt-2 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                    {Object.entries(performance).filter(([, value]) => value !== null && value !== undefined && typeof value !== "object").slice(0, 16).map(([key, value]) => (
                      <div key={key} className="rounded-lg bg-slate-50 p-2">
                        <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">{key.replaceAll("_", " ")}</div>
                        <div className="mt-1 text-xs font-semibold text-slate-900">{detailText(value)}</div>
                      </div>
                    ))}
                  </div>
                  {tpsMetrics.length ? (
                    <div className="mt-3 space-y-1">
                      {tpsMetrics.slice(0, 15).map((metric, index) => {
                        const item = detailRecord(metric);
                        return <div key={String(item.name ?? item.key ?? index)} className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 py-1.5 text-[10px]"><span className="font-medium text-slate-700">{detailText(item.label ?? item.name ?? item.key)}</span><span className="text-slate-600">{detailText(item.value)}{item.unit ? ` ${String(item.unit)}` : ""}</span></div>;
                      })}
                    </div>
                  ) : null}
                </div>
              ) : null}
              {analytics.warnings.length || analytics.limitations.length ? (
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-[10px] leading-5 text-amber-950">
                  {analytics.warnings.map((item, index) => <p key={`w-${index}`}>{item}</p>)}
                  {analytics.limitations.map((item, index) => <p key={`l-${index}`}>{item}</p>)}
                </div>
              ) : null}
              <p className="text-[9px] leading-4 text-slate-500">{analytics.boundary}</p>
            </>
          )}
          {projection.provenance ? <div className="text-[9px] text-slate-500">Snapshot revision: {String(projection.provenance.snapshot_revision_id ?? "Not supplied")} · {String(projection.provenance.provenance_status ?? "Unknown provenance")}</div> : null}
        </div>
      ) : (
        <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">Native analytics are not available for this exact claim version.</div>
      )}
    </section>
  );
}

function PTLEvidenceMarketDependenciesSection({
  selectedClaim,
  readState,
}: {
  selectedClaim: PTLInstitutionalClaim | null;
  readState: PTLPillarProfileReadState | null;
}) {
  const projection = readState?.evidenceDependencies;
  const evidence = projection?.evidence;
  const marketResponse = readState?.marketContext;
  const market = detailRecord(marketResponse?.market_context);
  const dependencies = projection?.dependencies;
  const evidenceReferences = evidence?.references ?? [];
  return (
    <section id="evidence-market-dependencies" aria-labelledby="evidence-market-dependencies-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="evidence-market-dependencies-heading" className="text-sm font-semibold text-slate-950">Evidence, Market & Dependencies</h2>
          <p className="mt-1 text-xs leading-5 text-slate-600">Exact-version Registry references, Market Environment context and canonical claim dependencies. Full evidence records remain in Evidence Registry.</p>
        </div>
        <StatusPill>Evidence Registry · Market Environment · Claim Operations</StatusPill>
      </div>
      {!selectedClaim ? (
        <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">No exact subject-linked claim version is available for this pillar.</div>
      ) : readState?.loading ? (
        <div role="status" className="mt-4 text-xs text-slate-500"><LoaderCircle className="mr-2 inline h-4 w-4 animate-spin" aria-hidden="true" /> Loading exact-version evidence and dependencies…</div>
      ) : readState?.evidenceDependenciesError ? (
        <div role="status" className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950">{readState.evidenceDependenciesError.message}</div>
      ) : projection ? (
        <div className="mt-4 space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <StatusPill tone={projection.availability === "AVAILABLE" ? "green" : "amber"}>{projection.availability.replaceAll("_", " ")}</StatusPill>
            <StatusPill>Claim {projection.claim_id} · v{projection.version_number}</StatusPill>
            {projection.provenance ? <StatusPill>{String(projection.provenance.provenance_status ?? "Unknown provenance")}</StatusPill> : null}
          </div>
          <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Observed Registry objects</div>
              <div className="mt-1 text-sm font-semibold text-slate-950">{evidence?.observed_registry_object_count ?? evidence?.reference_count ?? "Not reported"}</div>
              <div className="text-[9px] text-slate-500">{evidence?.canonical_reference_id_count ?? evidenceReferences.length} eligible IDs · {evidence?.references_returned ?? 0} displayed</div>
            </div>
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Requirement mapping</div>
              <div className="mt-1 text-sm font-semibold text-slate-950">{evidence?.mapped_required_requirement_count ?? "—"} / {evidence?.required_requirement_count ?? "—"}</div>
              <div className="text-[9px] text-slate-500">{evidence?.requirement_mapping_coverage_ratio == null ? "Mapping coverage not reported" : `${(evidence.requirement_mapping_coverage_ratio * 100).toFixed(1)}% mapped`}</div>
            </div>
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Eligible requirement support</div>
              <div className="mt-1 text-sm font-semibold text-slate-950">{evidence?.matched_required_requirement_count ?? "—"} matched</div>
              <div className="text-[9px] text-slate-500">{evidence?.missing_required_requirement_count ?? "—"} missing · {evidence?.excluded_reference_count ?? "—"} excluded objects</div>
            </div>
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Registry quality / freshness</div>
              <div className="mt-1 text-sm font-semibold text-slate-950">{evidence?.evidence_quality ?? "Not reported"}</div>
              <div className="text-[9px] text-slate-500">{evidence?.freshness_status ?? "Freshness not reported"} · {evidence?.reconciliation_status ?? "Reconciliation not reported"}</div>
            </div>
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Market context</div>
              <div className="mt-1 text-sm font-semibold text-slate-950">{String(marketResponse?.availability ?? (readState?.marketContextError ? "ACCESS_OR_SERVICE_UNAVAILABLE" : "NOT_MATERIALIZED")).replaceAll("_", " ")}</div>
              <div className="text-[9px] text-slate-500">MARKET_ENVIRONMENT · separate authorization</div>
            </div>
          </div>
          <div className="grid gap-3 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-200 p-3">
              <h3 className="text-xs font-semibold text-slate-900">Canonical evidence-class coverage</h3>
              <div className="mt-2 grid gap-2 sm:grid-cols-2">
                {[
                  ["Observed objects", evidence?.object_coverage_ratio],
                  ["Eligible objects", evidence?.eligible_object_coverage_ratio],
                  ["Observed required classes", evidence?.evidence_class_coverage_ratio],
                  ["Eligible required classes", evidence?.eligible_evidence_class_coverage_ratio],
                ].map(([label, ratio]) => (
                  <div key={String(label)} className="rounded-lg bg-slate-50 p-2">
                    <div className="text-[9px] text-slate-500">{label}</div>
                    <div className="mt-1 text-xs font-semibold text-slate-900">{ratio == null ? "Not reported" : `${(Number(ratio) * 100).toFixed(1)}%`}</div>
                  </div>
                ))}
              </div>
              <div className="mt-2 text-[9px] leading-4 text-slate-500">
                Required classes: {evidence?.observed_required_evidence_class_count ?? "—"} observed / {evidence?.eligible_required_evidence_class_count ?? "—"} eligible / {evidence?.required_evidence_class_count ?? "—"} expected.
                {evidence?.coverage_basis ? ` Basis: ${evidence.coverage_basis}.` : ""}
              </div>
            </div>
            <div className="rounded-xl border border-slate-200 p-3">
              <h3 className="text-xs font-semibold text-slate-900">Registry requirement exceptions</h3>
              <div className="mt-2 text-[10px] text-slate-700">Unmapped / non-eligible: {evidence?.unmapped_count ?? "Not reported"} / {evidence?.non_eligible_or_unmapped_count ?? "Not reported"}</div>
              {evidence?.missing_required?.length ? (
                <div className="mt-2 rounded-lg bg-amber-50 p-2">
                  <div className="text-[9px] font-semibold text-amber-950">Missing required classes / requirements</div>
                  <div className="mt-1 text-[9px] leading-4 text-amber-900">{evidence.missing_required.join(" · ")}</div>
                </div>
              ) : null}
              {evidence?.conflicts?.length ? (
                <div className="mt-2 rounded-lg bg-amber-50 p-2">
                  <div className="text-[9px] font-semibold text-amber-950">Registry conflicts</div>
                  <div className="mt-1 text-[9px] leading-4 text-amber-900">{evidence.conflicts.join(" · ")}</div>
                </div>
              ) : null}
              <div className="mt-2 text-[9px] text-slate-500">Independent sources: {evidence?.independent_source_count ?? "Not explicitly determined"} · Source state: {evidence?.source_count_state ?? "Not reported"}</div>
            </div>
          </div>
          <div className="grid gap-3 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-200 p-3">
              <h3 className="text-xs font-semibold text-slate-900">Canonical Registry references</h3>
              {evidenceReferences.length ? (
                <div className="mt-2 space-y-2">
                  {evidenceReferences.map((item) => (
                    <div key={item.canonical_evidence_id} className="rounded-lg bg-slate-50 p-2">
                      <div className="break-all text-[10px] font-semibold text-slate-900">{item.canonical_evidence_id}</div>
                      <div className="mt-1 flex flex-wrap gap-2 text-[9px] text-slate-600"><span>{item.evidence_type}</span><span>v{item.evidence_version}</span><span>{item.lifecycle}</span><span>Hash {item.evidence_hash.slice(0, 12)}…</span></div>
                    </div>
                  ))}
                </div>
              ) : <p className="mt-2 text-xs text-slate-600">No exact-version Registry object references were returned. This does not establish that no other Registry objects exist outside the materialized claim scope.</p>}
              {evidence?.notice ? <p className="mt-2 text-[9px] leading-4 text-slate-500">{evidence.notice}</p> : null}
            </div>
            <div className="rounded-xl border border-slate-200 p-3">
              <h3 className="text-xs font-semibold text-slate-900">Market Environment context</h3>
              <div className="mt-2 grid gap-2 sm:grid-cols-2">
                {([
                  ["Market scope", market.market_scope_code],
                  ["Context status", market.context_status],
                  ["Period start", market.period_start],
                  ["Period end", market.period_end],
                  ["Observation references", market.observation_reference_count],
                  ["Environment state references", market.environment_state_reference_count],
                  ["Materialized at", market.materialized_at],
                ] as Array<[string, unknown]>).map(([label, value]) => <div key={String(label)} className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] text-slate-500">{label}</div><div className="mt-1 break-words text-[10px] font-semibold text-slate-900">{detailText(value)}</div></div>)}
              </div>
              {Array.isArray(market.dimension_codes) && market.dimension_codes.length ? <div className="mt-2 flex flex-wrap gap-1">{market.dimension_codes.map((value) => <StatusPill key={String(value)}>{String(value)}</StatusPill>)}</div> : null}
              {readState?.marketContextError ? <p className="mt-2 text-[9px] leading-4 text-amber-900">{readState.marketContextError.message}</p> : null}
              {marketResponse?.notice ? <p className="mt-2 text-[9px] leading-4 text-slate-500">{marketResponse.notice}</p> : null}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200 p-3">
            <h3 className="text-xs font-semibold text-slate-900">Canonical cross-pillar dependencies</h3>
            {dependencies?.availability === "AVAILABLE" ? (
              <div className="mt-3 space-y-3">
                <div className="grid gap-3 lg:grid-cols-2">
                  <RelationshipItems title="Depends on" items={dependencies.depends_on} />
                  <RelationshipItems title="Supports" items={dependencies.supports} />
                  <RelationshipItems title="Consumed by" items={dependencies.consumed_by} />
                  <RelationshipItems title="Related claims" items={dependencies.related_claims} />
                </div>
                <RelationshipEdgeGroups edges={dependencies.relationship_edges} total={dependencies.relationship_edges_total} truncated={dependencies.relationship_edges_truncated} />
              </div>
            ) : <p className="mt-2 text-xs text-slate-600">No canonical dependency relationships were reported for this exact snapshot.</p>}
              {dependencies?.relationship_summary ? <p className="mt-2 text-[10px] leading-5 text-slate-600">{dependencies.relationship_summary}</p> : null}
          </div>
        </div>
      ) : (
        <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">Evidence, Market Environment and dependency projections are unavailable.</div>
      )}
    </section>
  );
}

function PTLHistoricalIntelligenceSection({
  selectedClaim,
  readState,
}: {
  selectedClaim: PTLInstitutionalClaim | null;
  readState: PTLPillarProfileReadState | null;
}) {
  const historical = readState?.historical;
  const tracks = historical?.tracks;
  const eligible = selectedClaim &&
    String(selectedClaim.lifecycle ?? "").toUpperCase() === "LOCKED" &&
    String(selectedClaim.visibility ?? "").toUpperCase() === "PUBLIC";
  const percent = (v: number | null | undefined) => v == null ? "Not reported" : `${(v * 100).toFixed(1)}%`;
  return (
    <section className="mt-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5" aria-labelledby="historical-profile-intelligence-heading">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="historical-profile-intelligence-heading" className="text-sm font-semibold text-slate-950">Historical Profile Intelligence</h2>
          <p className="mt-1 text-xs leading-5 text-slate-600">Five synchronized historical tracks and the source-typed activity register for the selected exact claim version.</p>
        </div>
        <StatusPill>PTL-05 · Historical read</StatusPill>
      </div>
      {!selectedClaim ? <p className="mt-3 text-xs text-slate-600">Select an exact subject-linked claim version.</p>
      : !eligible ? <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">The historical source currently accepts only LOCKED / PUBLIC claim versions. This claim remains visible in Claim Governance.</p>
      : readState?.loading ? <p className="mt-3 text-xs text-slate-500">Loading the exact-version historical projection…</p>
      : readState?.historicalError ? <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">{readState.historicalError.message}</p>
      : !historical || !tracks ? <p className="mt-3 text-xs text-slate-600">No historical projection was returned for this exact claim version.</p>
      : (
        <div className="mt-4 space-y-3">
          <div className="flex flex-wrap items-center gap-2"><StatusPill>{historical.canonical_snapshot.provenance_status ?? "Provenance not reported"}</StatusPill><StatusPill>Claim {historical.claim.claim_id} · v{historical.claim.version_number}</StatusPill><StatusPill>{historical.time_axis.chronology_precision.replaceAll("_", " ")}</StatusPill></div>
          <div className="rounded-lg bg-slate-50 p-3 text-[10px]">
            <span className="font-semibold text-slate-700">Shared time axis:</span> {historical.time_axis.claim_period_start ?? "Start not supplied"} – {historical.time_axis.claim_period_end ?? "End not supplied"}.
            <p className="mt-1 text-[9px] leading-4 text-slate-500">{historical.time_axis.mixed_timestamp_qualification_notice}</p>
          </div>
          <div className="grid gap-3 lg:grid-cols-2">
            <article className="rounded-xl border border-slate-200 p-3"><div className="flex justify-between gap-2"><h3 className="text-xs font-semibold">1 · Market-state history</h3><StatusPill>{tracks.market_state.status.replaceAll("_", " ")}</StatusPill></div><p className="mt-1 text-[9px] text-slate-500">Authority: {tracks.market_state.authority}</p>{tracks.market_state.points.slice(0,8).map((item,i)=><div key={String(item.snapshot_id??item.snapshot_version??i)} className="mt-2 rounded-lg bg-slate-50 p-2 text-[9px]">{detailText(item)}</div>)}{!tracks.market_state.points.length?<p className="mt-2 text-[10px] text-slate-600">No point-in-time market snapshots in this scope.</p>:null}<p className="mt-2 text-[9px] text-slate-500">{tracks.market_state.notice}</p></article>
            <article className="rounded-xl border border-slate-200 p-3"><div className="flex justify-between gap-2"><h3 className="text-xs font-semibold">2 · Strategy performance</h3><StatusPill>{tracks.strategy_performance.status.replaceAll("_", " ")}</StatusPill></div><p className="mt-1 text-[9px] text-slate-500">Authority: {tracks.strategy_performance.authority} · Method: {tracks.strategy_performance.canonical_performance_version??"Not reported"}</p>{tracks.strategy_performance.capital_base_observations?.points.slice(0,8).map((item,i)=><div key={item.timestamp+":"+i} className="mt-1 flex justify-between gap-2 rounded-lg bg-slate-50 p-2 text-[9px]"><span>{formatTimelineTimestamp(item.timestamp)}</span><span>{item.value.toLocaleString()} {tracks.strategy_performance.capital_base_observations?.display_unit??tracks.strategy_performance.capital_base_observations?.unit??""}</span></div>)}<p className="mt-2 text-[9px] text-slate-500">{tracks.strategy_performance.notice}</p><p className="mt-1 text-[9px] text-slate-500">Return series: {tracks.strategy_performance.return_series.length} · {tracks.strategy_performance.return_basis.replaceAll("_"," ")}</p></article>
            <article className="rounded-xl border border-slate-200 p-3"><div className="flex justify-between gap-2"><h3 className="text-xs font-semibold">3 · Drawdown and recovery</h3><StatusPill>{tracks.drawdown_recovery.status.replaceAll("_"," ")}</StatusPill></div><p className="mt-1 text-[9px] text-slate-500">Authority: {tracks.drawdown_recovery.authority}</p>{tracks.drawdown_recovery.series.map(series=><div key={series.metric_key} className="mt-2 rounded-lg bg-slate-50 p-2"><div className="text-[10px] font-semibold">{series.metric_key.replaceAll("_"," ")} · {series.point_count} points</div>{series.points.slice(0,8).map((item,i)=><div key={item.timestamp+":"+i} className="mt-1 flex justify-between gap-2 text-[9px]"><span>{formatTimelineTimestamp(item.timestamp)}</span><span>{item.value} {series.display_unit??series.unit??""}</span></div>)}</div>)}{!tracks.drawdown_recovery.series.length?<p className="mt-2 text-[10px] text-slate-600">No canonical drawdown/recovery series returned.</p>:null}<p className="mt-2 text-[9px] text-slate-500">{tracks.drawdown_recovery.notice}</p></article>
            <article className="rounded-xl border border-slate-200 p-3"><div className="flex justify-between gap-2"><h3 className="text-xs font-semibold">4 · Material events</h3><StatusPill>{tracks.material_events.status.replaceAll("_"," ")}</StatusPill></div><div className="mt-2 grid grid-cols-3 gap-2"><div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] text-slate-500">Source evidence records</div><div className="text-sm font-semibold">{tracks.material_events.source_evidence_observation_count}</div></div><div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] text-slate-500">Source metric reports</div><div className="text-sm font-semibold">{tracks.material_events.source_metric_report_count}</div></div><div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] text-slate-500">Analytical changes</div><div className="text-sm font-semibold">{tracks.material_events.analytical_output_change_count}</div></div></div><p className="mt-2 text-[9px] text-slate-500">{tracks.material_events.notice}</p></article>
            <article className="rounded-xl border border-slate-200 p-3 lg:col-span-2"><div className="flex justify-between gap-2"><h3 className="text-xs font-semibold">5 · Evidence coverage</h3><StatusPill>{tracks.evidence_coverage.status.replaceAll("_"," ")}</StatusPill></div><div className="mt-2 grid gap-2 sm:grid-cols-2 xl:grid-cols-4"><div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] text-slate-500">Required evidence</div><div className="text-sm font-semibold">{percent(tracks.evidence_coverage.required_evidence_coverage_ratio)}</div></div><div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] text-slate-500">Eligible class coverage</div><div className="text-sm font-semibold">{percent(tracks.evidence_coverage.eligible_evidence_class_coverage_ratio)}</div></div><div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] text-slate-500">Object coverage</div><div className="text-sm font-semibold">{percent(tracks.evidence_coverage.object_coverage_ratio)}</div></div><div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] text-slate-500">Registered / eligible</div><div className="text-sm font-semibold">{tracks.evidence_coverage.registered_evidence_count??"Not reported"} / {tracks.evidence_coverage.eligible_evidence_count??"Not reported"}</div></div></div><p className="mt-2 text-[9px] text-slate-500">Observed period: {tracks.evidence_coverage.observed_period_start??"Not supplied"} – {tracks.evidence_coverage.observed_period_end??"Not supplied"} · {tracks.evidence_coverage.assessment_state}</p><p className="mt-1 text-[9px] text-slate-500">{tracks.evidence_coverage.notice}</p></article>
          </div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-xs font-semibold">Historical Findings & Activity Register</h3><StatusPill>{historical.register.items.length} shown · {historical.register.pagination.total_filtered_records} matched</StatusPill></div>{historical.register.pagination.source_history_truncated?<p className="mt-1 text-[9px] text-amber-800">Source history is bounded or truncated; this is not the full archive.</p>:null}{historical.register.items.length?historical.register.items.map((item,i)=><div key={String(item.source_record_id??item.record_id??item.record_type+":"+i)} className="mt-2 rounded-lg bg-slate-50 p-2.5"><div className="flex flex-wrap items-center justify-between gap-2"><div className="text-[10px] font-semibold">{detailText(item.title??item.event_kind??item.metric_key??item.evidence_type)}</div><StatusPill>{item.record_type.replaceAll("_"," ")}</StatusPill></div><div className="mt-1 text-[9px] text-slate-500">{detailText(item.event_occurred_at??item.occurred_at??item.source_published_at??item.source_observed_at??item.registered_at??item.acquired_at??item.timestamp)} · {detailText(item.source_domain??item.source_authority??item.authority??item.provider??item.dataset)}</div>{item.record_type === "SOURCE_METRIC_REPORT" ? <div className="mt-2 grid gap-2 sm:grid-cols-3"><div className="rounded-lg border border-slate-200 bg-white p-2"><div className="text-[9px] text-slate-500">Source metric</div><div className="mt-1 text-[10px] font-semibold text-slate-900">{detailText(item.source_metric_key)}</div></div><div className="rounded-lg border border-slate-200 bg-white p-2"><div className="text-[9px] text-slate-500">Reported value</div><div className="mt-1 text-[10px] font-semibold text-slate-900">{detailText(item.source_metric_value)} {detailText(item.source_metric_unit)}</div></div><div className="rounded-lg border border-slate-200 bg-white p-2"><div className="text-[9px] text-slate-500">Dimension / category</div><div className="mt-1 text-[10px] font-semibold text-slate-900">{detailText(item.source_metric_dimension??item.source_category)}</div></div></div> : null}{item.source_category ? <p className="mt-1 text-[9px] text-slate-500">Source category: {detailText(item.source_category)} · Temporal basis: {detailText(item.timestamp_basis)} · Eligibility: {detailText(item.eligibility_state)}</p> : null}{item.description?<p className="mt-1 text-[9px] text-slate-600">{detailText(item.description)}</p>:null}</div>):<p className="mt-2 text-[10px] text-slate-600">No historical register records returned for this exact claim version.</p>}{historical.register.pagination.has_next?<p className="mt-2 text-[9px] text-slate-500">More register pages remain available in the Historical Profile Intelligence workspace.</p>:null}</div>
          <div className="rounded-lg border border-amber-200 bg-amber-50 p-3"><div className="text-[10px] font-semibold text-amber-950">Stress-period episode boundaries</div><p className="mt-1 text-[9px] leading-4 text-amber-900">{historical.episode_windows.reason}</p><p className="mt-1 text-[9px] leading-4 text-amber-900">Recorded pre/during/post boundaries are displayed below only when IIS supplies approved episode windows and the separate temporal-access check succeeds.</p></div>
          {historical.notices.map((notice,i)=><p key={i} className="text-[9px] leading-4 text-slate-500">{notice}</p>)}
        </div>
      )}
    </section>
  );
}

type PTLPillarIISClaimRead = {
  claim: PTLInstitutionalClaim;
  investigations: PTLInstitutionalClaimVersionInvestigations | null;
  investigationsError: string | null;
  temporal: PTLInstitutionalClaimVersionInvestigationTimeline | null;
  temporalError: string | null;
};

function PTLInvestigationsSection({
  workspaceId,
  subjectId,
  claims,
  mayHaveMore,
}: {
  workspaceId: number;
  subjectId: string;
  claims: PTLInstitutionalClaim[];
  mayHaveMore: boolean;
}) {
  const [purpose, setPurpose] = useState("");
  const [loadState, setLoadState] = useState<{
    key: string;
    rows: PTLPillarIISClaimRead[];
    loading: boolean;
    loaded: boolean;
    truncated: boolean;
    failure: string;
  } | null>(null);
  const sequenceRef = useRef(0);
  const claimKey = [workspaceId, subjectId, claims.map((item) => `${item.claim_id}:${item.version_number}`).join(",")].join("|");
  const activeState = loadState?.key === claimKey
    ? loadState
    : { key: claimKey, rows: [], loading: false, loaded: false, truncated: false, failure: "" };
  const rows = activeState.rows;
  const loading = activeState.loading;
  const loaded = activeState.loaded;
  const truncated = activeState.truncated;
  const failure = activeState.failure;

  const readAllClaims = async () => {
    if (purpose.trim().length < 8 || loading || loaded) return;
    const validClaims = claims.filter((claim) =>
      claim.claim_id !== null && claim.claim_id > 0 && claim.version_number > 0,
    );
    const batchLimit = 50;
    const boundedClaims = validClaims.slice(0, batchLimit);
    const sequence = sequenceRef.current + 1;
    sequenceRef.current = sequence;
    const activeKey = claimKey;
    setLoadState({
      key: activeKey,
      rows: [],
      loading: true,
      loaded: false,
      truncated: validClaims.length > boundedClaims.length || mayHaveMore,
      failure: "",
    });
    const collected: PTLPillarIISClaimRead[] = [];

    for (let offset = 0; offset < boundedClaims.length; offset += 3) {
      if (sequenceRef.current !== sequence) return;
      const batch = boundedClaims.slice(offset, offset + 3);
      const results = await Promise.all(batch.map(async (claim): Promise<PTLPillarIISClaimRead> => {
        const claimId = claim.claim_id as number;
        const version = claim.version_number;
        const [ordinaryResult, temporalResult] = await Promise.allSettled([
          getPTLInstitutionalClaimVersionInvestigations(workspaceId, subjectId, claimId, version, purpose),
          getPTLInstitutionalClaimVersionInvestigationTimeline(workspaceId, subjectId, claimId, version, purpose),
        ]);
        let investigations: PTLInstitutionalClaimVersionInvestigations | null = null;
        let investigationsError: string | null = null;
        if (ordinaryResult.status === "fulfilled") {
          const value = ordinaryResult.value;
          if (value.workspace_id === workspaceId && value.subject_id === subjectId &&
              value.claim_id === claimId && value.version_number === version &&
              value.pillar_number === claim.pillar_number) investigations = value;
          else investigationsError = "Returned investigation detail did not match this exact subject and claim version.";
        } else {
          investigationsError = ordinaryResult.reason instanceof Error
            ? ordinaryResult.reason.message
            : "Authorized IIS case detail is unavailable.";
        }

        let temporal: PTLInstitutionalClaimVersionInvestigationTimeline | null = null;
        let temporalError: string | null = null;
        if (temporalResult.status === "fulfilled") {
          const value = temporalResult.value;
          if (value.workspace_id === workspaceId && value.subject_id === subjectId &&
              value.claim_id === claimId && value.version_number === version &&
              value.pillar_number === claim.pillar_number) temporal = value;
          else temporalError = "Returned temporal detail did not match this exact subject, claim, version and pillar.";
        } else {
          temporalError = temporalResult.reason instanceof Error
            ? temporalResult.reason.message
            : "The separately authorized temporal projection is unavailable.";
        }
        return { claim, investigations, investigationsError, temporal, temporalError };
      }));
      collected.push(...results);
      if (sequenceRef.current === sequence) {
        setLoadState((previous) => previous?.key === activeKey
          ? { ...previous, rows: [...collected] }
          : previous);
      }
    }
    if (sequenceRef.current === sequence) {
      setLoadState({
        key: activeKey,
        rows: [...collected],
        loading: false,
        loaded: true,
        truncated: validClaims.length > boundedClaims.length || mayHaveMore,
        failure: boundedClaims.length < validClaims.length || mayHaveMore
          ? `The projection returned ${boundedClaims.length} mapped versions for this batch. Additional source claim versions may exist in the bounded canonical claim scan.`
          : "",
      });
    }
  };

  const phases = [
    { type: "PRE_EVENT", title: "Pre-event baseline", description: "Recorded state and evidence before the event." },
    { type: "DURING_EVENT", title: "During-event conditions", description: "Recorded state and evidence inside the event window." },
    { type: "POST_EVENT", title: "Post-event outcome", description: "Recorded state and evidence after the event." },
  ] as const;

  return (
    <section id="investigations" aria-labelledby="investigations-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="investigations-heading" className="text-sm font-semibold text-slate-950">Investigations & Event Episodes</h2>
          <p className="mt-1 text-xs leading-5 text-slate-600">One purpose-bound read across the mapped claim versions for this pillar. Ordinary IIS case access and READ_TEMPORAL are rechecked separately for every exact claim version.</p>
        </div>
        <StatusPill>IIS · purpose-bound read</StatusPill>
      </div>
      {!claims.length ? (
        <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">No subject-linked claim versions were returned for this pillar.</div>
      ) : (
        <div className="mt-4 space-y-3">
          <div className="rounded-lg border border-slate-200 p-3">
            <label className="block text-[10px] font-semibold text-slate-800">
              Investigation access purpose
              <input value={purpose} onChange={(event) => setPurpose(event.target.value)} minLength={8} maxLength={2000} placeholder="State the legitimate reason for reviewing IIS findings and temporal history for these mapped claims." className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-normal" />
            </label>
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
              <span className="text-[9px] text-slate-500">{claims.length} mapped claim versions · each access check is independent</span>
              <button type="button" onClick={() => void readAllClaims()} disabled={loading || loaded || purpose.trim().length < 8} className="rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50">
                {loading ? `Checking ${rows.length} / ${Math.min(claims.length, 50)} claim versions…` : loaded ? "Mapped IIS reads completed" : "Load authorized investigations and event windows"}
              </button>
            </div>
          </div>
          {failure ? <div role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-[10px] leading-5 text-amber-950">{failure}</div> : null}
          {truncated ? <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-[10px] leading-5 text-amber-950">The mapped claim scan is bounded. This request loads at most 50 returned claim versions; additional candidates may remain in Claim Operations.</div> : null}
          {loading && !rows.length ? <div role="status" className="text-xs text-slate-500"><LoaderCircle className="mr-2 inline h-4 w-4 animate-spin" aria-hidden="true" /> Rechecking IIS READ and READ_TEMPORAL for mapped claim versions…</div> : null}
          {rows.map((row) => (
            <article key={`${row.claim.claim_id}:${row.claim.version_number}`} className="rounded-xl border border-slate-200 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-xs font-semibold text-slate-900">{row.claim.name}</h3>
                  <p className="mt-0.5 text-[9px] text-slate-500">Claim {row.claim.claim_number ?? row.claim.claim_id} · v{row.claim.version_number}</p>
                </div>
                <div className="flex flex-wrap gap-1">
                  <StatusPill tone={row.investigations?.investigation_count ? "green" : "slate"}>{row.investigations?.availability ?? "READ unavailable"}</StatusPill>
                  <StatusPill tone={row.temporal?.investigation_count ? "green" : "amber"}>{row.temporal?.availability ?? "READ_TEMPORAL unavailable"}</StatusPill>
                </div>
              </div>
              {row.investigationsError ? <p className="mt-2 text-[9px] leading-4 text-amber-900">Case read: {row.investigationsError}</p> : null}
              {row.temporalError ? <p className="mt-1 text-[9px] leading-4 text-amber-900">Temporal read: {row.temporalError}</p> : null}
              {row.investigations?.investigations.map((item) => (
                <div key={String(item.case.investigation_id)} className="mt-3 rounded-lg bg-slate-50 p-3">
                  <div className="flex flex-wrap items-center gap-2"><h4 className="text-[10px] font-semibold">{detailText(item.case.title)}</h4><StatusPill>{detailText(item.case.status)}</StatusPill><StatusPill>{detailText(item.case.case_classification)}</StatusPill></div>
                  <div className="mt-2 grid gap-2 sm:grid-cols-2">
                    <DetailItems title="Authorized findings" items={item.findings} />
                    <DetailItems title="Remediations" items={item.remediations} />
                    <DetailItems title="Authorized case events" items={item.events} />
                  </div>
                </div>
              ))}
              {row.temporal?.investigations.map((caseItem) => (
                <div key={caseItem.case.investigation_id} className="mt-3 rounded-lg border border-slate-200 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h4 className="text-[10px] font-semibold">{caseItem.case.title} · {caseItem.case.investigation_id}</h4>
                    <StatusPill tone={caseItem.temporal_availability === "AVAILABLE" ? "green" : "amber"}>{caseItem.temporal_availability.replaceAll("_", " ")}</StatusPill>
                  </div>
                  <div className="mt-3 grid gap-2 md:grid-cols-3">
                    {phases.map((phase) => {
                      const window = caseItem.episode_windows.find((item) => item.window_type === phase.type);
                      return (
                        <div key={phase.type} className="rounded-lg bg-slate-50 p-3">
                          <div className="text-[10px] font-semibold">{phase.title}</div>
                          <p className="mt-1 text-[9px] leading-4 text-slate-500">{phase.description}</p>
                          {window ? (
                            <>
                              <div className="mt-2 text-[10px] font-semibold">{formatTimelineTimestamp(window.starts_at)} – {formatTimelineTimestamp(window.ends_at)}</div>
                              <div className="mt-1 text-[9px] text-slate-500">{window.timezone} · {window.calendar_code}</div>
                              <div className="mt-1 text-[9px] text-slate-500">{window.methodology_name} · v{window.methodology_version}</div>
                              <div className="mt-1 text-[9px] text-slate-500">{window.boundary_semantics ?? "Boundary convention not supplied"}</div>
                            </>
                          ) : <div className="mt-2 text-[10px] font-medium text-amber-800">Not established in the authorized IIS episode record.</div>}
                        </div>
                      );
                    })}
                  </div>
                  {caseItem.temporal_records.length ? (
                    <div className="mt-3 rounded-lg border border-slate-200 p-3">
                      <div className="text-[10px] font-semibold">Source-recorded temporal activity</div>
                      {caseItem.temporal_records.map((record, index) => (
                        <div key={record.record_type + ":" + record.title + ":" + index} className="mt-2 border-l-2 border-slate-200 pl-2">
                          <div className="text-[10px] font-semibold">{record.title}</div>
                          <div className="text-[9px] text-slate-600">{record.description ?? "No narrative description supplied."}</div>
                          <div className="text-[9px] text-slate-500">{record.source_domain} · {record.record_type.replaceAll("_", " ")} · {record.epistemic_support.replaceAll("_", " ")}</div>
                          <div className="text-[9px] text-slate-500">Event/effective time: {formatTimelineTimestamp(record.event_occurred_at ?? record.effective_from ?? null)} · Acquired: {formatTimelineTimestamp(record.acquired_at ?? null)} · Registered: {formatTimelineTimestamp(record.registered_at ?? null)}</div>
                          {record.safe_context && Object.keys(record.safe_context).length ? <div className="text-[9px] text-slate-500">{detailText(record.safe_context)}</div> : null}
                        </div>
                      ))}
                    </div>
                  ) : <p className="mt-2 text-[9px] text-slate-500">No temporal source records returned for this authorized case.</p>}
                  <p className="mt-2 text-[9px] text-slate-500">{caseItem.notice}</p>
                </div>
              ))}
              {!row.investigations?.investigation_count && !row.temporal?.investigation_count ? <p className="mt-2 text-[9px] text-slate-600">No authorized IIS case or temporal records were returned for this exact claim version.</p> : null}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}


type PTLPillarSourcePeriodExplorerProps = {
  events: PTLInstitutionalClaimVersionTimelineEvent[];
  marketObservations: Array<Record<string, unknown>>;
  declaredPeriod?: Record<string, unknown>;
  marketObservationsTruncated?: boolean;
};

type PTLPillarSourcePeriodRow = {
  key: string;
  track: "TEMPORAL_TRUST" | "MARKET_ENVIRONMENT";
  title: string;
  sourceTime: string;
  sourceBasis: string;
  relation: "BEFORE" | "DURING" | "AFTER" | "UNCLASSIFIED";
  searchText: string;
  event?: PTLInstitutionalClaimVersionTimelineEvent;
  market?: Record<string, unknown>;
};

function PTLPillarSourcePeriodExplorer({
  events,
  marketObservations,
  declaredPeriod,
  marketObservationsTruncated = false,
}: PTLPillarSourcePeriodExplorerProps) {
  const regionalTime = useClaimOperationsRegionalTime();
  const timeZone = regionalTime.timezone || "UTC";
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const pageSize = 25;

  const timelineItems = useMemo<TimelineEventRecord[]>(() => events.map((event) => ({
    item_id: event.event_id,
    event_id: event.event_id,
    title: event.event_type,
    text: [event.source_type, event.materiality, event.trigger_family].filter(Boolean).join(" "),
    status: event.materiality,
    event_kind: event.event_type,
    source_system_id: event.source_type,
    source_event_time: event.effective_at,
    source_observed_at: event.observed_at,
    temporal_basis: "SOURCE_EVENT",
  })), [events]);

  const marketItems = useMemo<TimelineEventRecord[]>(() => marketObservations.map((observation, index) => ({
    item_id: String(observation.observation_id ?? observation.id ?? index),
    title: String(observation.series_name ?? observation.series_code ?? "Market observation"),
    text: [
      observation.provider_name, observation.dataset_name, observation.dimension_name,
      observation.value, observation.unit, observation.temporal_availability_basis,
    ].filter(Boolean).join(" "),
    status: String(observation.temporal_availability_basis ?? "MARKET_OBSERVATION"),
    event_kind: "MARKET_OBSERVATION",
    source_system_id: String(observation.provider_code ?? observation.provider_name ?? "MARKET_ENVIRONMENT"),
    evidence_period_start: observation.period == null ? null : String(observation.period),
    evidence_period_end: observation.period_end == null
      ? (observation.period == null ? null : String(observation.period))
      : String(observation.period_end),
    temporal_basis: "SOURCE_OBSERVATION_PERIOD",
  })), [marketObservations]);

  const window = useMemo(
    () => buildTimelineWindow(declaredPeriod, fromDate, toDate, timeZone),
    [declaredPeriod, fromDate, toDate, timeZone],
  );
  const eventCounts = useMemo(
    () => countTimelinePeriodRelations(timelineItems, window, timeZone),
    [timelineItems, window, timeZone],
  );
  const marketCounts = useMemo(
    () => countTimelinePeriodRelations(marketItems, window, timeZone),
    [marketItems, window, timeZone],
  );

  const rows = useMemo<PTLPillarSourcePeriodRow[]>(() => {
    const eventRows = events.map((event, index): PTLPillarSourcePeriodRow => {
      const relation = classifyTimelineItem(timelineItems[index], window, timeZone);
      const sourceTime = event.effective_at ?? event.observed_at ?? "";
      return {
        key: `TT:${event.event_id}`,
        track: "TEMPORAL_TRUST",
        title: event.event_type.replaceAll("_", " "),
        sourceTime,
        sourceBasis: event.timestamp_basis === "EFFECTIVE_AT" ? "Effective time" : "Observed time",
        relation,
        searchText: [
          event.event_id, event.event_type, event.source_type, event.source_reference,
          event.materiality, event.trigger_family, event.revalidation_scope,
          ...event.affected_pillars,
        ].filter(Boolean).join(" ").toLowerCase(),
        event,
      };
    });
    const marketRows = marketObservations.map((observation, index): PTLPillarSourcePeriodRow => {
      const relation = classifyTimelineItem(marketItems[index], window, timeZone);
      return {
        key: `ME:${String(observation.observation_id ?? observation.id ?? index)}`,
        track: "MARKET_ENVIRONMENT",
        title: String(observation.series_name ?? observation.series_code ?? "Market observation"),
        sourceTime: String(observation.period ?? ""),
        sourceBasis: "Observation reference period",
        relation,
        searchText: [
          observation.provider_name, observation.provider_code, observation.dataset_name,
          observation.dimension_name, observation.dimension_code, observation.series_name,
          observation.series_code, observation.value, observation.unit,
          observation.temporal_availability_basis, observation.release_name,
        ].filter(Boolean).join(" ").toLowerCase(),
        market: observation,
      };
    });
    return [...eventRows, ...marketRows];
  }, [events, marketObservations, timelineItems, marketItems, window, timeZone]);

  const normalizedQuery = query.trim().toLowerCase();
  const filtered = rows.filter((item) => !normalizedQuery || item.searchText.includes(normalizedQuery));
  const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
  const safePage = Math.min(page, pageCount - 1);
  const pageRows = filtered.slice(safePage * pageSize, (safePage + 1) * pageSize);
  const hasCustomWindow = Boolean(fromDate || toDate);
  const reset = () => { setFromDate(""); setToDate(""); setPage(0); };
  const displayTime = (value: string) => value
    ? formatClaimOperationsDateTime(value, regionalTime)
    : "Source time not supplied";

  return (
    <section className="mt-4 rounded-xl border border-slate-200 bg-slate-50/60 p-3" data-testid="ptl-pillar-source-period-explorer">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-xs font-semibold text-slate-950">Shared event-period explorer</h3>
          <p className="mt-1 max-w-4xl text-[10px] leading-5 text-slate-600">One workspace-time window classifies Temporal Trust event instants and Market Environment observation periods separately. Source event time, source observation time, market reference period and publication/vintage time remain distinct.</p>
        </div>
        <StatusPill>Temporal Trust + Market Environment</StatusPill>
      </div>
      <div className="mt-3 rounded-lg border border-slate-200 bg-white p-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="mb-1 block text-[9px] font-semibold uppercase tracking-wide text-slate-500">Source date/time from</span>
            <input type="datetime-local" step="60" value={fromDate} onChange={(event) => { setFromDate(event.target.value); setPage(0); }} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800" />
          </label>
          <label className="block">
            <span className="mb-1 block text-[9px] font-semibold uppercase tracking-wide text-slate-500">Source date/time to</span>
            <input type="datetime-local" step="60" value={toDate} onChange={(event) => { setToDate(event.target.value); setPage(0); }} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800" />
          </label>
        </div>
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
          <p className="text-[9px] leading-4 text-slate-500">Empty boundaries use this exact claim version&apos;s Market Environment claim period. Workspace timezone: {timeZone}. Inclusive boundaries; chronology does not establish causation.</p>
          {hasCustomWindow ? <button type="button" onClick={reset} className="rounded-md border border-slate-300 px-2.5 py-1.5 text-[9px] font-semibold text-slate-700 hover:bg-slate-50">Reset to claim period</button> : null}
        </div>
        {!window.valid ? <p role="status" className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[10px] leading-4 text-amber-900">{window.issue ?? "The selected source period is not valid."} Period classification is unclassified until both boundaries can be established.</p> : null}
      </div>
      <div className="mt-3 grid gap-3 lg:grid-cols-2">
        {([
          ["Temporal Trust events", eventCounts],
          ["Market Environment observations", marketCounts],
        ] as const).map(([title, counts]) => (
          <div key={title} className="rounded-lg border border-slate-200 bg-white p-3">
            <div className="text-[10px] font-semibold text-slate-800">{title}</div>
            <div className="mt-2 grid grid-cols-4 gap-1">
              {([
                ["Before", counts.before], ["During", counts.during],
                ["After", counts.after], ["Unclassified", counts.unclassified],
              ] as const).map(([label, count]) => (
                <div key={label} className="rounded-md bg-slate-50 p-2">
                  <div className="text-[8px] uppercase tracking-wide text-slate-500">{label}</div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">{count}</div>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
      {(marketObservationsTruncated || eventCounts.unclassified > 0 || marketCounts.unclassified > 0) ? (
        <p className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[9px] leading-4 text-amber-900">
          {marketObservationsTruncated ? "The source-owned Market Environment reference list is bounded; additional observations may exist. " : ""}
          {eventCounts.unclassified > 0 ? `${eventCounts.unclassified} Temporal Trust event(s) cannot be placed reliably from their source timestamps. ` : ""}
          {marketCounts.unclassified > 0 ? `${marketCounts.unclassified} Market Environment observation(s) cannot be placed reliably from their reference period and selected boundaries. ` : ""}
          Missing or timezone-unqualified source time is not replaced with ingestion time.
        </p>
      ) : null}
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
        <label className="min-w-0 flex-1">
          <span className="sr-only">Search events and market observations</span>
          <input value={query} onChange={(event) => { setQuery(event.target.value); setPage(0); }} placeholder="Search events, providers, metrics or observations" className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800" />
        </label>
        <span className="text-[9px] text-slate-500">{filtered.length} matching records · {rows.length} returned</span>
      </div>
      <div className="mt-2 space-y-2">
        {pageRows.map((row) => {
          const periodLabel = row.relation === "DURING" ? "During period"
            : row.relation === "BEFORE" ? "Before period"
              : row.relation === "AFTER" ? "After period" : "Unclassified";
          return (
            <details key={row.key} className="rounded-lg border border-slate-200 bg-white">
              <summary className="flex cursor-pointer flex-wrap items-center gap-2 px-3 py-2.5">
                <StatusPill tone={row.track === "TEMPORAL_TRUST" ? "violet" : "slate"}>{row.track === "TEMPORAL_TRUST" ? "Temporal Trust" : "Market Environment"}</StatusPill>
                <span className="min-w-0 flex-1 break-words text-[10px] font-semibold text-slate-900">{row.title}</span>
                <StatusPill tone={row.relation === "UNCLASSIFIED" ? "amber" : row.relation === "DURING" ? "green" : "slate"}>{periodLabel}</StatusPill>
              </summary>
              <div className="grid gap-2 border-t border-slate-100 p-3 sm:grid-cols-2">
                <div className="rounded-md bg-slate-50 p-2">
                  <div className="text-[8px] font-semibold uppercase tracking-wide text-slate-500">{row.sourceBasis}</div>
                  <div className="mt-1 break-words text-[10px] text-slate-800">{displayTime(row.sourceTime)}</div>
                </div>
                {row.event ? (
                  <>
                    <div className="rounded-md bg-slate-50 p-2"><div className="text-[8px] font-semibold uppercase tracking-wide text-slate-500">Event classification</div><div className="mt-1 text-[10px] text-slate-800">{row.event.materiality} · {row.event.timestamp_basis}</div></div>
                    <div className="rounded-md bg-slate-50 p-2"><div className="text-[8px] font-semibold uppercase tracking-wide text-slate-500">Source</div><div className="mt-1 break-all text-[10px] text-slate-800">{row.event.source_type} · {row.event.source_reference ?? "Reference not supplied"}</div></div>
                    <div className="rounded-md bg-slate-50 p-2"><div className="text-[8px] font-semibold uppercase tracking-wide text-slate-500">Affected pillars</div><div className="mt-1 text-[10px] text-slate-800">{row.event.affected_pillars.join(" · ") || "Not supplied"}</div></div>
                    <div className="rounded-md bg-slate-50 p-2"><div className="text-[8px] font-semibold uppercase tracking-wide text-slate-500">Revalidation scope</div><div className="mt-1 text-[10px] text-slate-800">{row.event.revalidation_scope ?? "Not supplied"} · {row.event.trigger_family ?? "Trigger not supplied"}</div></div>
                  </>
                ) : row.market ? (
                  <>
                    <div className="rounded-md bg-slate-50 p-2"><div className="text-[8px] font-semibold uppercase tracking-wide text-slate-500">Observation value</div><div className="mt-1 break-words text-[10px] font-semibold text-slate-900">{row.market.value == null ? "Not reported" : `${String(row.market.value)} ${String(row.market.unit ?? "")}`}</div></div>
                    <div className="rounded-md bg-slate-50 p-2"><div className="text-[8px] font-semibold uppercase tracking-wide text-slate-500">Provider / series</div><div className="mt-1 break-words text-[10px] text-slate-800">{String(row.market.provider_name ?? row.market.provider_code ?? "Provider not supplied")} · {String(row.market.series_name ?? row.market.series_code ?? "Series not supplied")}</div></div>
                    <div className="rounded-md bg-slate-50 p-2"><div className="text-[8px] font-semibold uppercase tracking-wide text-slate-500">Publication / vintage</div><div className="mt-1 break-words text-[10px] text-slate-800">Published: {displayTime(String(row.market.release_published_at ?? row.market.released_at ?? ""))} · Vintage: {String(row.market.release_vintage_date ?? row.market.vintage_date ?? "Not supplied")}</div></div>
                    <div className="rounded-md bg-slate-50 p-2"><div className="text-[8px] font-semibold uppercase tracking-wide text-slate-500">Point-in-time basis</div><div className="mt-1 break-words text-[10px] text-slate-800">{String(row.market.temporal_availability_basis ?? "Not supplied")} · {String(row.market.evidence_timestamp_source ?? "Timestamp source not established")} · Revision {String(row.market.revision_number ?? "Not supplied")}</div></div>
                    <div className="rounded-md bg-slate-50 p-2"><div className="text-[8px] font-semibold uppercase tracking-wide text-slate-500">Exact source references</div><div className="mt-1 break-all text-[10px] text-slate-800">Observation {String(row.market.observation_id ?? "Not supplied")} · Release {String(row.market.release_id ?? "Not supplied")} · {String(row.market.dataset_name ?? row.market.dataset_code ?? "Dataset not supplied")}</div></div>
                  </>
                ) : null}
              </div>
            </details>
          );
        })}
        {!pageRows.length ? <div className="rounded-lg border border-dashed border-slate-200 p-3 text-xs text-slate-600">No source records match the search. Unavailable or unreturned records are not inferred.</div> : null}
      </div>
      <div className="mt-3 flex items-center justify-between gap-2">
        <span className="text-[9px] text-slate-500">Showing {filtered.length ? safePage * pageSize + 1 : 0}–{Math.min(filtered.length, (safePage + 1) * pageSize)} of {filtered.length} records</span>
        <div className="flex gap-2">
          <button type="button" onClick={() => setPage((value) => Math.max(0, value - 1))} disabled={safePage === 0} className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-[9px] font-semibold text-slate-700 disabled:opacity-40">Previous 25</button>
          <button type="button" onClick={() => setPage((value) => Math.min(pageCount - 1, value + 1))} disabled={safePage >= pageCount - 1} className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-[9px] font-semibold text-slate-700 disabled:opacity-40">Next 25</button>
        </div>
      </div>
    </section>
  );
}

function PTLEventsTimelineSection({
  claims,
  selectedClaim,
  selectedClaimVersionKey,
  onSelectionChange,
  readState,
}: {
  claims: PTLInstitutionalClaim[];
  selectedClaim: PTLInstitutionalClaim | null;
  selectedClaimVersionKey: string;
  onSelectionChange: (value: string) => void;
  readState: PTLPillarProfileReadState | null;
}) {
  return (
    <section id="events-timeline" aria-labelledby="events-timeline-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="events-timeline-heading" className="text-sm font-semibold text-slate-950">Events Timeline</h2>
          <p className="mt-1 text-xs leading-5 text-slate-600">Events are read from the Temporal Trust ledger and filtered to one exact canonical claim version.</p>
        </div>
        <StatusPill>Temporal Trust · Read only</StatusPill>
      </div>
      {claims.length ? (
        <div className="mt-4 grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
          <label className="block min-w-0">
            <span className="mb-1 block text-[9px] font-bold uppercase tracking-wide text-slate-500">Canonical claim version</span>
            <select value={selectedClaimVersionKey} onChange={(event) => onSelectionChange(event.target.value)} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800 outline-none focus:border-slate-500">
              {claims.map((claim) => {
                const value = String(claim.claim_id) + ":" + String(claim.version_number);
                return <option key={value} value={value}>Claim {claim.claim_number ?? claim.claim_id} · v{claim.version_number} · {claim.name}</option>;
              })}
            </select>
          </label>
          {selectedClaim ? <StatusPill>Exact version {selectedClaim.version_number}</StatusPill> : null}
        </div>
      ) : (
        <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">No canonical claim version with a valid exact identity was returned for this pillar.</div>
      )}
      {selectedClaim && readState?.loading ? (
        <div role="status" className="mt-4 text-xs text-slate-500"><LoaderCircle className="mr-2 inline h-4 w-4 animate-spin" aria-hidden="true" /> Loading Temporal Trust events…</div>
      ) : null}
      {selectedClaim && readState?.timelineError ? (
        <div role="status" className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950">{readState.timelineError.message}</div>
      ) : null}
      {selectedClaim && readState?.timeline ? (
        <div className="mt-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-slate-500">
            <span>{readState.timeline.count} returned events · Claim {readState.timeline.claim_id} · v{readState.timeline.version_number}</span>
            <span>{readState.timeline.may_be_truncated ? "Bounded timeline · more events may exist" : "Returned event window"}</span>
          </div>
          <PTLPillarSourcePeriodExplorer
            events={readState.timeline.events}
            marketObservations={(readState.marketContext?.market_context?.observation_references ?? []) as Array<Record<string, unknown>>}
            declaredPeriod={{
              start: readState.marketContext?.market_context?.period_start,
              end: readState.marketContext?.market_context?.period_end,
            }}
            marketObservationsTruncated={readState.marketContext?.market_context?.observation_references_truncated ?? false}
          />
          {readState.timeline.events.length ? (
            <ol className="space-y-2">
              {readState.timeline.events.map((item) => (
                <li key={item.event_id} className="rounded-xl border border-slate-200 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-[10px] font-semibold text-slate-900">{item.event_type.replaceAll("_", " ")}</div>
                    <StatusPill>{item.materiality}</StatusPill>
                  </div>
                  <div className="mt-1 text-[9px] text-slate-500">{item.source_type} · {item.timestamp_basis === "EFFECTIVE_AT" ? "Effective" : "Observed"} · {formatTimelineTimestamp(item.effective_at ?? item.observed_at)}</div>
                  {item.source_reference ? <div className="mt-1 break-all text-[9px] text-slate-500">Source reference: {item.source_reference}</div> : null}
                  {item.affected_pillars.length ? <div className="mt-2 flex flex-wrap gap-1">{item.affected_pillars.map((affected) => <StatusPill key={affected}>{affected.replaceAll("_", " ")}</StatusPill>)}</div> : null}
                  {item.state_observation.current_trust_state ? <div className="mt-2 text-[10px] text-slate-600">Trust state: {String(item.state_observation.current_trust_state)}</div> : null}
                  {item.trigger_family ? <div className="mt-1 text-[9px] text-slate-500">Trigger: {item.trigger_family.replaceAll("_", " ")}</div> : null}
                </li>
              ))}
            </ol>
          ) : (
            <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50 p-4 text-xs leading-5 text-slate-600">No Temporal Trust event records were returned for this exact claim version. No events have been inferred.</div>
          )}
          {readState.claimEvidenceIntelligence ? (
            <details className="rounded-xl border border-blue-200 bg-white">
              <summary className="cursor-pointer list-none px-4 py-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-semibold text-slate-900">Detailed Claim Evidence Intelligence</div>
                    <p className="mt-1 text-[10px] leading-4 text-slate-600">Full exact-version CEI assessment, source-time evidence timeline, selected-record provenance and relationship lineage from the canonical Claim Internal View projection.</p>
                  </div>
                  <StatusPill tone="green">Claim {detailText(readState.claimEvidenceIntelligence.claim_id ?? selectedClaim?.claim_id)} · v{detailText(readState.claimEvidenceIntelligence.version_number ?? selectedClaim?.version_number)}</StatusPill>
                </div>
              </summary>
              <div className="border-t border-slate-200 p-2 sm:p-3">
                <ClaimEvidenceIntelligencePanel value={readState.claimEvidenceIntelligence} />
              </div>
            </details>
          ) : readState.claimEvidenceIntelligenceError ? (
            <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-[10px] leading-5 text-amber-950">
              Detailed CEI: {readState.claimEvidenceIntelligenceError.message}
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
export default function PTLPillarProfileWorkspace({ workspaceId, subjectId, pillarSlug }: Props) {
  const pillar = useMemo(() => getPTLPillarBySlug(pillarSlug), [pillarSlug]);
  const loadKey = `${workspaceId}:${subjectId}`;
  const [loadState, setLoadState] = useState<PTLPillarProfileLoadState>({
    key: "",
    loading: true,
    subject: null,
    claimsProjection: null,
    claimsSectionUnavailable: false,
    error: null,
  });

  const [selectedClaimVersionKey, setSelectedClaimVersionKey] = useState("");
  const [readState, setReadState] = useState<PTLPillarProfileReadState>({
    key: "",
    loading: false,
    analytics: null,
    analyticsError: null,
    timeline: null,
    timelineError: null,
    nativeAnalytics: null,
    nativeAnalyticsError: null,
    evidenceDependencies: null,
    evidenceDependenciesError: null,
    marketContext: null,
    marketContextError: null,
    historical: null,
    historicalError: null,
    claimEvidenceIntelligence: null,
    claimEvidenceIntelligenceError: null,
  });

  useEffect(() => {
    let active = true;

    void Promise.allSettled([
      getPTLSubject(workspaceId, subjectId),
      getPTLInstitutionalClaims(workspaceId, subjectId),
    ]).then(([subjectResult, claimsResult]) => {
      if (!active) return;
      if (subjectResult.status === "rejected") {
        throw subjectResult.reason instanceof Error ? subjectResult.reason : new Error("The PTL subject could not be loaded.");
      }
      const selected = subjectResult.value;
      if (selected.workspace_id !== workspaceId || selected.subject_id !== subjectId) {
        throw new Error("The returned PTL subject does not match the requested workspace and subject.");
      }
      if (selected.subject_type === "ACCOUNT") {
        throw new Error("The twelve-pillar institutional profile is available for Institution, Fund and Strategy subjects. Account subjects use their dedicated account presentation.");
      }
      if (selected.profile_status !== "ACTIVE") {
        throw new Error("Pillar profiles are available only for ACTIVE PTL subjects.");
      }

      let loadedClaims: PTLInstitutionalClaimsProjection | null = null;
      let loadedClaimsUnavailable = false;
      if (claimsResult.status === "fulfilled") {
        const projection = claimsResult.value;
        if (projection.workspace_id === workspaceId && projection.subject_id === subjectId) {
          loadedClaims = projection;
        } else {
          loadedClaimsUnavailable = true;
        }
      } else {
        loadedClaimsUnavailable = true;
      }

      setLoadState({
        key: loadKey,
        loading: false,
        subject: selected,
        claimsProjection: loadedClaims,
        claimsSectionUnavailable: loadedClaimsUnavailable,
        error: null,
      });
    }).catch((reason: unknown) => {
      if (!active) return;
      setLoadState({
        key: loadKey,
        loading: false,
        subject: null,
        claimsProjection: null,
        claimsSectionUnavailable: false,
        error: reason instanceof Error ? reason : new Error("The pillar profile could not be loaded."),
      });
    });

    return () => { active = false; };
  }, [workspaceId, subjectId, loadKey]);

  const currentClaimsProjection = loadState.key === loadKey ? loadState.claimsProjection : null;
  const availableClaimsForPillar = useMemo(() => {
    const projectedPillar = currentClaimsProjection?.pillars.find(
      (item) => item.pillar_number === pillar?.pillar_number,
    );
    return (projectedPillar?.claims ?? []).filter(
      (claim) => claim.claim_id !== null && claim.claim_id > 0 && claim.version_number > 0,
    );
  }, [currentClaimsProjection, pillar?.pillar_number]);

  const selectedClaim = useMemo(() => {
    const selected = availableClaimsForPillar.find(
      (claim) => String(claim.claim_id) + ":" + String(claim.version_number) === selectedClaimVersionKey,
    );
    return selected ?? availableClaimsForPillar[0] ?? null;
  }, [availableClaimsForPillar, selectedClaimVersionKey]);

  const selectedClaimId = selectedClaim?.claim_id ?? null;
  const selectedClaimVersion = selectedClaim?.version_number ?? null;
  const selectedReadKey = selectedClaimId !== null && selectedClaimVersion !== null
    ? [workspaceId, subjectId, selectedClaimId, selectedClaimVersion].join(":")
    : "";

  useEffect(() => {
    let active = true;
    if (!selectedClaimId || !selectedClaimVersion || !selectedReadKey) {
      return () => { active = false; };
    }

    const analyticsRequest = pillar?.pillar_number === 12
      ? getPTLInstitutionalClaimVersionTrustIntelligenceAnalytics(
          workspaceId, subjectId, selectedClaimId, selectedClaimVersion,
        )
      : getPTLInstitutionalClaimVersionAnalytics(
          workspaceId, subjectId, selectedClaimId, selectedClaimVersion,
        );
    const evidenceRequest = getPTLInstitutionalClaimVersionEvidenceMarketDependencies(
      workspaceId, subjectId, selectedClaimId, selectedClaimVersion,
    );
    const timelineRequest = getPTLInstitutionalClaimVersionEventsTimeline(
      workspaceId, subjectId, selectedClaimId, selectedClaimVersion, 25,
    );
    // Market Environment retains its own page, operation and market-data
    // authorization. Its failure must not block Registry or Claim Operations.
    const marketRequest = getPTLInstitutionalClaimVersionMarketContext(
      workspaceId, subjectId, selectedClaimId, selectedClaimVersion,
    );
    const historyEligible =
      String(selectedClaim?.lifecycle ?? "").toUpperCase() === "LOCKED" &&
      String(selectedClaim?.visibility ?? "").toUpperCase() === "PUBLIC";
    const historicalRequest = historyEligible
      ? getPTLClaimHistoricalProfileIntelligence(workspaceId, selectedClaimId, selectedClaimVersion, { page: 1, pageSize: 25 })
      : Promise.resolve(null);
    // Reuse the canonical Claim Internal View CEI contract for this exact
    // subject-linked claim version rather than approximating the evidence timeline.
    const claimEvidenceRequest = api.getUcsV2Claim(
      workspaceId, selectedClaimId, undefined, selectedClaimVersion, true,
    );

    void Promise.allSettled([analyticsRequest, evidenceRequest, timelineRequest, marketRequest, historicalRequest, claimEvidenceRequest]).then(
      ([analyticsResult, evidenceResult, timelineResult, marketResult, historicalResult, claimEvidenceResult]) => {
        if (!active) return;
        const isTrustIntelligence = pillar?.pillar_number === 12;
        setReadState({
          key: selectedReadKey,
          loading: false,
          analytics: isTrustIntelligence && analyticsResult.status === "fulfilled"
            ? analyticsResult.value as PTLInstitutionalClaimVersionTIAnalyticsProjection
            : null,
          analyticsError: isTrustIntelligence && analyticsResult.status === "rejected"
            ? analyticsResult.reason instanceof Error
              ? analyticsResult.reason
              : new Error("The canonical Trust Intelligence projection is unavailable.")
            : null,
          nativeAnalytics: !isTrustIntelligence && analyticsResult.status === "fulfilled"
            ? analyticsResult.value as PTLInstitutionalClaimVersionAnalyticsProjection
            : null,
          nativeAnalyticsError: !isTrustIntelligence && analyticsResult.status === "rejected"
            ? analyticsResult.reason instanceof Error
              ? analyticsResult.reason
              : new Error("The native DAS/TPS analytics projection is unavailable.")
            : null,
          evidenceDependencies: evidenceResult.status === "fulfilled"
            ? evidenceResult.value as PTLInstitutionalClaimVersionEvidenceMarketDependencies
            : null,
          evidenceDependenciesError: evidenceResult.status === "rejected"
            ? evidenceResult.reason instanceof Error
              ? evidenceResult.reason
              : new Error("Evidence Registry and Claim Operations dependency projections are unavailable.")
            : null,
          marketContext: marketResult.status === "fulfilled"
            ? marketResult.value as PTLInstitutionalClaimVersionMarketContext
            : null,
          marketContextError: marketResult.status === "rejected"
            ? marketResult.reason instanceof Error
              ? marketResult.reason
              : new Error("The separately authorized Market Environment context is unavailable.")
            : null,
          timeline: timelineResult.status === "fulfilled" ? timelineResult.value : null,
          timelineError: timelineResult.status === "rejected"
            ? timelineResult.reason instanceof Error
              ? timelineResult.reason
              : new Error("The Temporal Trust timeline is unavailable.")
            : null,
          historical: historicalResult.status === "fulfilled" ? historicalResult.value : null,
          historicalError: historicalResult.status === "rejected"
            ? historicalResult.reason instanceof Error
              ? historicalResult.reason
              : new Error("Historical Profile Intelligence is unavailable for this exact claim version.")
            : null,
          claimEvidenceIntelligence: claimEvidenceResult.status === "fulfilled" &&
            claimEvidenceResult.value.metadata.workspace_id === workspaceId &&
            claimEvidenceResult.value.metadata.claim_id === selectedClaimId &&
            claimEvidenceResult.value.metadata.version_number === selectedClaimVersion &&
            claimEvidenceResult.value.claim.id === selectedClaimId &&
            claimEvidenceResult.value.claim.version_number === selectedClaimVersion &&
            claimEvidenceResult.value.claim.pillar_number === pillar?.pillar_number &&
            claimEvidenceResult.value.definition.identity.claim_id === selectedClaimId &&
            claimEvidenceResult.value.definition.identity.version_number === selectedClaimVersion
            ? (() => {
                const state = claimEvidenceResult.value.state;
                const intelligence = state.claim_intelligence as (typeof state.claim_intelligence & Record<string, unknown>) | undefined;
                const candidate = intelligence?.claim_evidence_intelligence;
                return candidate && typeof candidate === "object" && !Array.isArray(candidate)
                  ? candidate as Record<string, unknown>
                  : null;
              })()
            : null,
          claimEvidenceIntelligenceError: claimEvidenceResult.status === "rejected"
            ? claimEvidenceResult.reason instanceof Error
              ? claimEvidenceResult.reason
              : new Error("The full Claim Evidence Intelligence projection is unavailable for this exact claim version.")
            : claimEvidenceResult.status === "fulfilled" && (
                claimEvidenceResult.value.metadata.workspace_id !== workspaceId ||
                claimEvidenceResult.value.metadata.claim_id !== selectedClaimId ||
                claimEvidenceResult.value.metadata.version_number !== selectedClaimVersion ||
                claimEvidenceResult.value.claim.id !== selectedClaimId ||
                claimEvidenceResult.value.claim.version_number !== selectedClaimVersion ||
                claimEvidenceResult.value.claim.pillar_number !== pillar?.pillar_number ||
                claimEvidenceResult.value.definition.identity.claim_id !== selectedClaimId ||
                claimEvidenceResult.value.definition.identity.version_number !== selectedClaimVersion
              )
              ? new Error("Returned Claim Evidence Intelligence did not match the selected workspace, subject-linked claim, pillar and exact version.")
              : null,
        });
      },
    );

    return () => { active = false; };
  }, [workspaceId, subjectId, selectedClaimId, selectedClaimVersion, selectedReadKey, pillar?.pillar_number, selectedClaim?.lifecycle, selectedClaim?.visibility]);

  const isCurrentLoad = loadState.key === loadKey;
  const loading = !isCurrentLoad || loadState.loading;
  const subject = isCurrentLoad ? loadState.subject : null;
  const claimsProjection = isCurrentLoad ? loadState.claimsProjection : null;
  const claimsSectionUnavailable = isCurrentLoad && loadState.claimsSectionUnavailable;
  const error = isCurrentLoad ? loadState.error : null;
  const profileReadState = selectedReadKey
    ? readState.key === selectedReadKey
      ? readState
      : {
          key: selectedReadKey,
          loading: true,
          analytics: null,
          analyticsError: null,
          timeline: null,
          timelineError: null,
          nativeAnalytics: null,
          nativeAnalyticsError: null,
          evidenceDependencies: null,
          evidenceDependenciesError: null,
          marketContext: null,
          marketContextError: null,
          historical: null,
          historicalError: null,
          claimEvidenceIntelligence: null,
          claimEvidenceIntelligenceError: null,
        }
    : null;

  const directoryHref = getPTLPillarDirectoryHref(workspaceId, subjectId);
  const subjectHref = `/workspace/${workspaceId}/public-trust-layer/institutional-profile-access/${encodeURIComponent(subjectId)}`;

  if (!pillar) {
    return <WorkspaceRequestFailureNotice error={new Error("The requested pillar is not part of the canonical 12-pillar taxonomy.")} areaLabel="the PTL pillar profile" />;
  }
  if (loading) {
    return (
      <div role="status" aria-live="polite" aria-busy="true" className="rounded-2xl border border-slate-200 bg-white p-8 text-sm text-slate-500">
        <LoaderCircle className="mr-2 inline h-4 w-4 animate-spin" aria-hidden="true" /> Loading the subject-scoped pillar profile…
      </div>
    );
  }
  if (error) return <WorkspaceRequestFailureNotice error={error} areaLabel="the PTL pillar profile" />;
  if (!subject) return <WorkspaceRequestFailureNotice error={new Error("The selected PTL subject is unavailable.")} areaLabel="the PTL pillar profile" />;

  const pillarClaims = getPillarClaims(claimsProjection, pillar.pillar_number);
  const mappedClaims = pillarClaims?.claims ?? [];
  const isSynthesis = pillar.role === "CROSS_PILLAR_SYNTHESIS";

  return (
    <div className="space-y-5">
      <header className={`overflow-hidden rounded-2xl border bg-white shadow-sm ${isSynthesis ? "border-violet-200" : "border-slate-200"}`}>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-3">
          <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">
            <Layers3 className="h-4 w-4" aria-hidden="true" /> PTL · P{String(pillar.pillar_number).padStart(2, "0")} · {pillar.title}
          </div>
          {isSynthesis ? <StatusPill tone="violet">Cross-pillar synthesis</StatusPill> : <StatusPill>Domain pillar</StatusPill>}
        </div>
        <div className="p-5 sm:p-6">
          <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">{formatPTLPillarLayer(pillar.layer)} · Workspace {workspaceId}</div>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950">{pillar.title} Profile</h1>
          <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">{pillar.purpose}</p>
          <div className="mt-4 flex flex-wrap gap-2">
            <span className="rounded-lg bg-slate-100 px-3 py-2 text-[10px] font-semibold text-slate-700">Subject: {subject.display_name}</span>
            <span className="rounded-lg bg-slate-100 px-3 py-2 text-[10px] font-semibold text-slate-700">Version {subject.version}</span>
            <span className="rounded-lg bg-slate-100 px-3 py-2 text-[10px] font-semibold text-slate-700">{mappedClaims.length} mapped claim versions</span>
            {claimsSectionUnavailable ? <StatusPill tone="amber">Claim projection unavailable</StatusPill> : null}
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            <Link href={directoryHref} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50">
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" /> All twelve pillars
            </Link>
            <Link href={subjectHref} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50">
              Institutional profile
            </Link>
          </div>
        </div>
      </header>

      <nav aria-label="Six pillar profile sections" className="sticky top-0 z-20 flex gap-1 overflow-x-auto rounded-xl border border-slate-200 bg-white/95 p-1.5 shadow-sm backdrop-blur">
        {PTL_PILLAR_PROFILE_SECTIONS.map((section) => (
          <a key={section.id} href={`#${section.id}`} className="shrink-0 rounded-lg px-3 py-2 text-[10px] font-semibold text-slate-600 hover:bg-slate-100 hover:text-slate-950">
            {section.number} · {section.title}
          </a>
        ))}
      </nav>

      <section id="overview" aria-labelledby="overview-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-700">01 · Canonical pillar overview</div>
            <h2 id="overview-heading" className="mt-1 text-base font-semibold text-slate-950">P{String(pillar.pillar_number).padStart(2, "0")} · {pillar.title}</h2>
            <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-600">{pillar.purpose}</p>
          </div>
          <StatusPill tone="green">Subject scoped · Read only</StatusPill>
        </div>
        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Canonical pillar</div><div className="mt-1 text-sm font-semibold text-slate-950">P{String(pillar.pillar_number).padStart(2, "0")} · {pillar.title}</div></div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Layer</div><div className="mt-1 text-sm font-semibold text-slate-950">{formatPTLPillarLayer(pillar.layer)}</div></div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Mapped claims</div><div className="mt-1 text-sm font-semibold text-slate-950">{pillarClaims?.mapped_claim_count.toLocaleString() ?? (claimsSectionUnavailable ? "Unavailable" : "0")}</div></div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Analytics authority</div><div className="mt-1 text-sm font-semibold text-slate-950">{pillar.analytics_owners.join(" · ")}</div></div>
        </div>
        <div className="mt-4">
          <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Canonical examples / coverage areas</div>
          <div className="mt-2 flex flex-wrap gap-2">
            {pillar.canonical_examples.map((example) => <span key={example} className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] text-slate-700">{example}</span>)}
          </div>
        </div>
        {isSynthesis ? (
          <div className="mt-4 rounded-xl border border-violet-200 bg-violet-50/70 p-3 text-xs leading-5 text-violet-950">
            Trust Intelligence is the canonical P12 synthesis of P{String(pillar.synthesizes_pillars[0]).padStart(2, "0")}–P{String(pillar.synthesizes_pillars[pillar.synthesizes_pillars.length - 1]).padStart(2, "0")}. Its state, dependencies, confidence, readiness and trend must be read from the existing Trust Intelligence authority, not recomputed in PTL.
          </div>
        ) : null}
      </section>

      <PTLPillarMappedClaimIntelligenceSection
        workspaceId={workspaceId}
        subjectId={subjectId}
        pillarNumber={pillar.pillar_number}
        claims={availableClaimsForPillar}
        mayHaveMore={claimsProjection?.claim_scan.may_have_more ?? false}
      />

      {subject.subject_type !== "INSTITUTION" ? (
        <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950">
          This P03 source integration currently requires an ACTIVE Institution subject linked to IEC. The pillar directory remains available for this subject, but exact Claim Operations, Trust Intelligence and Temporal Trust projections are not inferred for Fund or Strategy subjects until their authoritative relationship mapping is implemented.
        </div>
      ) : null}

      <PTLAnalyticsSection
        pillarNumber={pillar.pillar_number}
        selectedClaim={selectedClaim}
        readState={profileReadState}
      />
      <PTLEventsTimelineSection
        claims={availableClaimsForPillar}
        selectedClaim={selectedClaim}
        selectedClaimVersionKey={selectedClaim ? String(selectedClaim.claim_id) + ":" + String(selectedClaim.version_number) : ""}
        onSelectionChange={setSelectedClaimVersionKey}
        readState={profileReadState}
      />
      <PTLHistoricalIntelligenceSection selectedClaim={selectedClaim} readState={profileReadState} />
      <PTLEvidenceMarketDependenciesSection
        selectedClaim={selectedClaim}
        readState={profileReadState}
      />
      <PTLInvestigationsSection
        workspaceId={workspaceId}
        subjectId={subjectId}
        claims={availableClaimsForPillar}
        mayHaveMore={claimsProjection?.claim_scan.may_have_more ?? false}
      />

      <section id="claim-governance" aria-labelledby="claim-governance-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="flex flex-wrap items-start gap-3">
          <span className="inline-flex h-9 min-w-9 items-center justify-center rounded-xl bg-slate-100 px-2 text-xs font-bold text-slate-700">06</span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 id="claim-governance-heading" className="text-sm font-semibold text-slate-950">Claim Governance</h2>
              <StatusPill tone="green">Canonical projection available</StatusPill>
            </div>
            <p className="mt-1 text-xs leading-5 text-slate-600">Claim Operations is authoritative for claims and versions; TVS owns verification and CEI owns exact-version evidence intelligence. This view does not edit claims or change their lifecycle.</p>
          </div>
          <ClipboardList className="h-4 w-4 text-slate-400" aria-hidden="true" />
        </div>
        {claimsSectionUnavailable ? (
          <div role="status" className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950">
            The subject-scoped Claim Operations projection is unavailable. No claims, counts or verification states have been inferred.
          </div>
        ) : mappedClaims.length ? (
          <div className="mt-4 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-slate-500">
              <span>{pillarClaims?.mapped_claim_count.toLocaleString()} mapped claim versions for this pillar and subject</span>
              <span>{claimsProjection?.claim_scan.may_have_more ? `Bounded scan · limit ${claimsProjection.claim_scan.candidate_limit}` : "Returned candidate set"}</span>
            </div>
            {claimsProjection?.claim_scan.may_have_more ? (
              <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[10px] leading-5 text-amber-950">
                The canonical claim projection is bounded and may contain additional matching versions. The displayed list is not represented as exhaustive.
              </div>
            ) : null}
            {mappedClaims.map((claim) => <ClaimCard key={`${claim.claim_id ?? "unassigned"}-${claim.version_number}`} claim={claim} workspaceId={workspaceId} subjectId={subjectId} />)}
          </div>
        ) : (
          <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 p-4 text-xs leading-5 text-slate-600">
            {pillarClaims?.mapped_claim_count === 0
              ? "No matching canonical claim versions were returned for this subject and pillar."
              : "The canonical claim projection did not return a claim list for this pillar."}
          </div>
        )}
      </section>

      <div className="flex flex-wrap items-start gap-2 rounded-xl border border-blue-200 bg-blue-50/70 p-3 text-[10px] leading-5 text-blue-950">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <p>PTL presents canonical domain material but does not create evidence, compute pillar analytics, issue verification, conduct investigations, change claim lifecycle or grant external disclosure permissions.</p>
      </div>
    </div>
  );
}
