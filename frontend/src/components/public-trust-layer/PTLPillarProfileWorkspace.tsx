"use client";

import { useEffect, useMemo, useState, type ReactNode } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  CalendarClock,
  ChartNoAxesCombined,
  ClipboardList,
  FileCheck2,
  Layers3,
  LoaderCircle,
  Network,
  Search,
  ShieldCheck,
} from "lucide-react";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import {
  getPTLInstitutionalClaims,
  getPTLInstitutionalClaimEvidenceAssuranceDetail,
  getPTLInstitutionalClaimVersionTrustIntelligenceAnalytics,
  getPTLInstitutionalClaimVersionEventsTimeline,
  getPTLSubject,
  type PTLInstitutionalClaim,
  type PTLInstitutionalClaimEvidenceAssuranceDetail,
  type PTLInstitutionalClaimPillar,
  type PTLInstitutionalClaimsProjection,
  type PTLInstitutionalClaimVersionTIAnalyticsProjection,
  type PTLInstitutionalClaimVersionEventsTimeline,
  type PTLSubjectDetail,
} from "@/lib/public-trust-layer-api";
import {
  PTL_PILLAR_PROFILE_SECTIONS,
  formatPTLPillarLayer,
  getPTLPillarBySlug,
  getPTLPillarDirectoryHref,
  type PTLPillarProfileSection,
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
};

function formatTimelineTimestamp(value: string | null): string {
  if (!value) return "Timestamp not supplied";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "Timestamp unavailable" : parsed.toLocaleString();
}


const SECTION_ICONS = {
  overview: BookOpen,
  analytics: ChartNoAxesCombined,
  "events-timeline": CalendarClock,
  "evidence-market-dependencies": Network,
  investigations: Search,
  "claim-governance": FileCheck2,
} as const;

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

function detailText(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not supplied";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "string" || typeof value === "number") return String(value);
  if (Array.isArray(value)) return value.map(detailText).join(", ");
  return "Structured detail available";
}

function DetailItems({ title, items }: { title: string; items: Array<Record<string, unknown>> }) {
  if (!items.length) return null;
  return (
    <div className="rounded-lg border border-slate-200 p-3">
      <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">{title}</div>
      <div className="mt-2 space-y-2">
        {items.map((item, index) => (
          <div key={String(item.item_id ?? item.finding_id ?? item.action_id ?? index)} className="border-l-2 border-slate-200 pl-2">
            <div className="text-[10px] font-semibold text-slate-900">
              {detailText(item.title ?? item.label ?? item.action_category ?? item.finding_kind ?? item.status)}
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
              <div className="grid gap-2 lg:grid-cols-2">
                <DetailItems title="Key findings" items={Array.isArray(detailRecord(decisionIntelligence.key_findings).items) ? detailRecord(decisionIntelligence.key_findings).items as Array<Record<string, unknown>> : []} />
                <DetailItems title="Evidence limitations" items={Array.isArray(detailRecord(evidenceQuality.weaknesses_limitations).items) ? detailRecord(evidenceQuality.weaknesses_limitations).items as Array<Record<string, unknown>> : []} />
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

function IntegrationSection({ section }: { section: PTLPillarProfileSection }) {
  const Icon = SECTION_ICONS[section.id];
  return (
    <section id={section.id} aria-labelledby={`${section.id}-heading`} className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-start gap-3">
        <span className="inline-flex h-9 min-w-9 items-center justify-center rounded-xl bg-slate-100 px-2 text-xs font-bold text-slate-700">{section.number}</span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 id={`${section.id}-heading`} className="text-sm font-semibold text-slate-950">{section.title}</h2>
            <StatusPill tone={section.integration === "AVAILABLE" ? "green" : "amber"}>
              {section.integration === "AVAILABLE" ? "Canonical projection available" : "P03 domain integration"}
            </StatusPill>
          </div>
          <p className="mt-1 text-xs leading-5 text-slate-600">{section.description}</p>
        </div>
        <Icon className="h-4 w-4 text-slate-400" aria-hidden="true" />
      </div>
      <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50/70 p-3">
        <div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">Canonical authority</div>
        <p className="mt-1 text-[10px] leading-5 text-slate-700">{section.authority}</p>
      </div>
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
  if (pillarNumber !== 12) {
    return (
      <section id="analytics" aria-labelledby="analytics-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="flex flex-wrap items-center gap-2">
          <h2 id="analytics-heading" className="text-sm font-semibold text-slate-950">Analytics</h2>
          <StatusPill>Authoritative domain integration</StatusPill>
        </div>
        <p className="mt-2 text-xs leading-5 text-slate-600">This pillar&apos;s analytics belong to its authoritative domain service. Trust Intelligence is the P12 cross-pillar synthesis and is not substituted for the underlying P01–P11 analytics.</p>
      </section>
    );
  }

  return (
    <section id="analytics" aria-labelledby="analytics-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="analytics-heading" className="text-sm font-semibold text-slate-950">Trust Intelligence Analytics</h2>
          <p className="mt-1 text-xs leading-5 text-slate-600">Canonical P12 analytics for the selected subject-linked claim version. PTL presents the bounded Trust Intelligence projection and does not recalculate it.</p>
        </div>
        <StatusPill tone="violet">P12 synthesis</StatusPill>
      </div>
      {!selectedClaim ? (
        <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">No exact subject-linked P12 claim version is available.</div>
      ) : readState?.loading ? (
        <div role="status" className="mt-4 text-xs text-slate-500"><LoaderCircle className="mr-2 inline h-4 w-4 animate-spin" aria-hidden="true" /> Loading canonical Trust Intelligence analytics for Claim {selectedClaim.claim_number ?? selectedClaim.claim_id} · v{selectedClaim.version_number}…</div>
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

    const timelineRequest = getPTLInstitutionalClaimVersionEventsTimeline(
      workspaceId,
      subjectId,
      selectedClaimId,
      selectedClaimVersion,
      25,
    );
    const analyticsRequest = pillar?.pillar_number === 12
      ? getPTLInstitutionalClaimVersionTrustIntelligenceAnalytics(
          workspaceId,
          subjectId,
          selectedClaimId,
          selectedClaimVersion,
        )
      : Promise.resolve(null);

    void Promise.allSettled([analyticsRequest, timelineRequest]).then(([analyticsResult, timelineResult]) => {
      if (!active) return;
      setReadState({
        key: selectedReadKey,
        loading: false,
        analytics: analyticsResult.status === "fulfilled" ? analyticsResult.value : null,
        analyticsError: analyticsResult.status === "rejected"
          ? analyticsResult.reason instanceof Error
            ? analyticsResult.reason
            : new Error("The canonical Trust Intelligence projection is unavailable.")
          : null,
        timeline: timelineResult.status === "fulfilled" ? timelineResult.value : null,
        timelineError: timelineResult.status === "rejected"
          ? timelineResult.reason instanceof Error
            ? timelineResult.reason
            : new Error("The Temporal Trust timeline is unavailable.")
          : null,
      });
    });

    return () => { active = false; };
  }, [workspaceId, subjectId, selectedClaimId, selectedClaimVersion, selectedReadKey, pillar?.pillar_number]);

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

      {subject.subject_type !== "INSTITUTION" ? (
        <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950">
          This P03 source integration currently requires an ACTIVE Institution subject linked to IEC. The pillar directory remains available for this subject, but exact Claim Operations, Trust Intelligence and Temporal Trust projections are not inferred for Fund or Strategy subjects until their authoritative relationship mapping is implemented.
        </div>
      ) : null}

      <PTLAnalyticsSection
        pillarNumber={pillar.pillar_number}
        selectedClaim={pillar.pillar_number === 12 ? selectedClaim : null}
        readState={profileReadState}
      />
      <PTLEventsTimelineSection
        claims={availableClaimsForPillar}
        selectedClaim={selectedClaim}
        selectedClaimVersionKey={selectedClaim ? String(selectedClaim.claim_id) + ":" + String(selectedClaim.version_number) : ""}
        onSelectionChange={setSelectedClaimVersionKey}
        readState={profileReadState}
      />
      {PTL_PILLAR_PROFILE_SECTIONS.filter((section) => !["overview", "analytics", "events-timeline", "claim-governance"].includes(section.id)).map((section) => (
        <IntegrationSection key={section.id} section={section} />
      ))}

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
