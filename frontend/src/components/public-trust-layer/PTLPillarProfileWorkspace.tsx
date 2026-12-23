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
  getPTLInstitutionalEvidence,
  getPTLInstitutionalClaimVersionMarketContext,
  getPTLInstitutionalClaimVersionTrustIntelligenceAnalytics,
  getPTLInstitutionalClaimVersionEventsTimeline,
  getPTLSubject,
  type PTLClaimCEISummary,
  type PTLInstitutionalClaim,
  type PTLInstitutionalClaimTVSSummary,
  type PTLInstitutionalClaimPillar,
  type PTLInstitutionalClaimsProjection,
  type PTLInstitutionalEvidenceProjection,
  type PTLInstitutionalClaimVersionMarketContextProjection,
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
  evidenceProjection: PTLInstitutionalEvidenceProjection | null;
  evidenceSectionUnavailable: boolean;
  error: Error | null;
};

type PTLPillarProfileReadState = {
  key: string;
  loading: boolean;
  analytics: PTLInstitutionalClaimVersionTIAnalyticsProjection | null;
  analyticsError: Error | null;
  timeline: PTLInstitutionalClaimVersionEventsTimeline | null;
  timelineError: Error | null;
  marketContext: PTLInstitutionalClaimVersionMarketContextProjection | null;
  marketContextError: Error | null;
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

const CEI_SUMMARY_SECTIONS = [
  ["key_findings", "Key findings"],
  ["strengths", "Strengths"],
  ["weaknesses_limitations", "Weaknesses & limitations"],
  ["observed_controls", "Observed controls"],
  ["observed_risks", "Observed risks"],
  ["revalidation_impact", "Revalidation impact"],
  ["trust_drivers", "Trust drivers"],
  ["revalidation_triggers", "Revalidation triggers"],
  ["evidence_timeline", "Evidence timeline"],
  ["relationship_dependencies", "Relationship dependencies"],
] as const;

function formatProjectionTimestamp(value: string | null | undefined): string {
  if (!value) return "Not supplied";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "Timestamp unavailable" : parsed.toLocaleString();
}

function formatProjectionLabel(value: string | null | undefined): string {
  if (!value) return "Not supplied";
  return value.replaceAll("_", " ").toLowerCase().replace(/(^|\\s)\\S/g, (part) => part.toUpperCase());
}

function CEIClaimSummary({ summary }: { summary: PTLClaimCEISummary | null | undefined }) {
  if (!summary) {
    return (
      <section aria-label="Claim Evidence Intelligence summary" className="rounded-xl border border-slate-200 bg-white p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-[10px] font-semibold text-slate-900">Claim Evidence Intelligence</h4>
          <StatusPill>Summary not returned</StatusPill>
        </div>
        <p className="mt-2 text-[10px] leading-5 text-slate-600">No exact-version CEI summary was returned for this canonical claim version. No evidence assessment is inferred.</p>
      </section>
    );
  }

  const current = summary.availability === "CURRENT_HASH_MATCH";
  const statusLabel = current
    ? "Current hash match"
    : summary.availability === "NO_CURRENT_HASH_MATCH"
      ? "No current hash match"
      : summary.availability === "CEI_NOT_MATERIALIZED"
        ? "CEI not materialized"
        : summary.availability === "IDENTITY_MISMATCH"
          ? "Identity mismatch"
          : summary.availability === "UNSUPPORTED_CEI_SCHEMA"
            ? "Unsupported CEI schema"
            : formatProjectionLabel(summary.availability);

  return (
    <section aria-label="Claim Evidence Intelligence summary" className="rounded-xl border border-slate-200 bg-white p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="text-[10px] font-semibold text-slate-900">Claim Evidence Intelligence</h4>
          <p className="mt-0.5 text-[9px] text-slate-500">Canonical owner: Claim Operations · CEI</p>
        </div>
        <StatusPill tone={current ? "green" : "amber"}>{statusLabel}</StatusPill>
      </div>

      {current ? (
        <>
          <div className="mt-3 rounded-lg bg-slate-50 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Decision summary</div>
              {summary.decision_state ? <StatusPill>{formatProjectionLabel(summary.decision_state)}</StatusPill> : null}
            </div>
            <div className="mt-1 text-xs font-semibold text-slate-950">{summary.decision_title ?? "No decision title supplied"}</div>
            {summary.decision_summary ? <p className="mt-1 text-[10px] leading-5 text-slate-700">{summary.decision_summary}</p> : null}
          </div>

          <div className="mt-2 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
            <div className="rounded-lg border border-slate-200 p-2">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Applicable requirements</div>
              <div className="mt-1 text-xs font-semibold text-slate-900">
                {summary.evaluated_applicable_requirement_count ?? "—"} / {summary.applicable_requirement_count ?? "—"}
              </div>
              <div className="mt-0.5 text-[9px] text-slate-500">Evaluated / applicable</div>
            </div>
            <div className="rounded-lg border border-slate-200 p-2">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Requirements with evidence gaps</div>
              <div className="mt-1 text-xs font-semibold text-slate-900">{summary.requirements_with_evidence_gaps ?? "—"}</div>
              <div className="mt-0.5 text-[9px] text-slate-500">Canonical CEI count</div>
            </div>
            <div className="rounded-lg border border-slate-200 p-2">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Observed Registry objects</div>
              <div className="mt-1 text-xs font-semibold text-slate-900">{summary.observed_registry_object_count ?? "—"}</div>
              <div className="mt-0.5 text-[9px] text-slate-500">Materialized observation count</div>
            </div>
            <div className="rounded-lg border border-slate-200 p-2">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Revalidation</div>
              <div className="mt-1 text-xs font-semibold text-slate-900">{formatProjectionLabel(summary.revalidation_temporal_state)}</div>
              <div className="mt-0.5 text-[9px] text-slate-500">{summary.revalidation_required === null ? "Requirement not supplied" : summary.revalidation_required ? "Revalidation required" : "No revalidation currently required"}</div>
            </div>
          </div>

          <div className="mt-2 grid gap-2 sm:grid-cols-2">
            <div className="rounded-lg bg-slate-50 p-2">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Question alignment</div>
              <div className="mt-1 text-[10px] font-semibold text-slate-800">{formatProjectionLabel(summary.question_alignment_state)}</div>
              <div className="mt-0.5 text-[9px] text-slate-500">Effective state: {formatProjectionLabel(summary.effective_question_state)}</div>
            </div>
            <div className="rounded-lg bg-slate-50 p-2">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Requirement profile</div>
              <div className="mt-1 text-[10px] font-semibold text-slate-800">{summary.evaluated_requirement_count ?? "—"} / {summary.profile_requirement_count ?? "—"} evaluated / profiled</div>
            </div>
          </div>

          <details className="mt-3 rounded-lg border border-slate-200">
            <summary className="cursor-pointer list-none px-3 py-2 text-[10px] font-semibold text-slate-800">
              CEI section states and item counts
            </summary>
            <div className="grid gap-2 border-t border-slate-100 p-3 sm:grid-cols-2">
              {CEI_SUMMARY_SECTIONS.map(([key, title]) => {
                const section = summary.sections?.[key];
                return (
                  <div key={key} className="flex items-center justify-between gap-2 rounded-lg bg-slate-50 px-2.5 py-2">
                    <div className="min-w-0">
                      <div className="text-[9px] font-semibold text-slate-800">{title}</div>
                      <div className="mt-0.5 text-[9px] text-slate-500">{formatProjectionLabel(section?.state)}</div>
                    </div>
                    <span className="shrink-0 text-[10px] font-semibold tabular-nums text-slate-700">{section?.item_count ?? "—"} items</span>
                  </div>
                );
              })}
            </div>
          </details>

          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-[9px] text-slate-500">
            <span>Schema {summary.schema_version ?? "not supplied"} · Provenance {formatProjectionLabel(summary.snapshot?.provenance_status)}</span>
            <span>Snapshot generated {formatProjectionTimestamp(summary.snapshot?.generated_at)}</span>
          </div>
        </>
      ) : null}

      <p className="mt-2 text-[9px] leading-5 text-slate-600">{summary.notice}</p>
      <p className="mt-1 text-[9px] leading-5 text-slate-500">CEI item counts describe materialized content; they are not a sufficiency score. Full CEI detail remains in Claim Operations.</p>
    </section>
  );
}

function TVSClaimAvailability({ summary }: { summary: PTLInstitutionalClaimTVSSummary | null | undefined }) {
  if (!summary) {
    return (
      <section aria-label="Trust Verification System availability" className="rounded-xl border border-slate-200 bg-white p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-[10px] font-semibold text-slate-900">Trust Verification System</h4>
          <StatusPill>Availability not returned</StatusPill>
        </div>
        <p className="mt-2 text-[10px] leading-5 text-slate-600">No exact-version TVS availability summary was returned. No verification result is inferred.</p>
      </section>
    );
  }

  const available = summary.availability === "CANONICAL_VERIFICATION_AVAILABLE";
  const outOfScope = summary.availability === "NOT_IN_LOCKED_PUBLIC_SCOPE";
  const label = available
    ? "Canonical record available"
    : outOfScope
      ? "Outside locked/public scope"
      : summary.availability === "CANONICAL_VERIFICATION_UNAVAILABLE"
        ? "Canonical verification unavailable"
        : "Availability not confirmed";
  const verificationHref = summary.verification_path?.startsWith("/")
    && !summary.verification_path.startsWith("//")
    ? summary.verification_path
    : null;

  return (
    <section aria-label="Trust Verification System availability" className="rounded-xl border border-slate-200 bg-white p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="text-[10px] font-semibold text-slate-900">Trust Verification System</h4>
          <p className="mt-0.5 text-[9px] text-slate-500">Canonical owner: TVS</p>
        </div>
        <StatusPill tone={available ? "green" : "amber"}>{label}</StatusPill>
      </div>
      <p className="mt-2 text-[10px] leading-5 text-slate-700">{summary.notice}</p>
      {summary.snapshot ? (
        <div className="mt-2 rounded-lg bg-slate-50 p-2 text-[9px] leading-5 text-slate-600">
          Current snapshot provenance: {formatProjectionLabel(summary.snapshot.provenance_status)} · Generated {formatProjectionTimestamp(summary.snapshot.generated_at)}
        </div>
      ) : null}
      {verificationHref ? (
        <div className="mt-3">
          <Link href={verificationHref} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50">
            Open canonical verification record <ArrowRight className="h-3 w-3" aria-hidden="true" />
          </Link>
        </div>
      ) : null}
      <p className="mt-2 text-[9px] leading-5 text-slate-500">This profile reports record availability only. Verification result, band and score remain in the canonical PTL-02 verification record.</p>
    </section>
  );
}

function ClaimCard({ claim, workspaceId }: { claim: PTLInstitutionalClaim; workspaceId: number }) {
  const claimHref = claim.claim_id === null
    ? null
    : `/workspace/${workspaceId}/ucs/${claim.claim_id}?version_number=${claim.version_number}`;

  return (
    <article className="rounded-xl border border-slate-200 bg-white p-3.5">
      <div className="flex flex-wrap items-center gap-1.5">
        <StatusPill>{claim.lifecycle}</StatusPill>
        <StatusPill>{claim.visibility}</StatusPill>
        <span className="text-[9px] text-slate-500">Claim {claim.claim_number ?? claim.claim_id ?? "—"} · v{claim.version_number}</span>
      </div>
      <h3 className="mt-2 text-xs font-semibold text-slate-950">{claim.name}</h3>
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        <CEIClaimSummary summary={claim.claim_evidence_intelligence} />
        <TVSClaimAvailability summary={claim.tvs_verification} />
      </div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
        <span className="text-[9px] text-slate-500">Claim Operations · Exact claim version · {claim.mapped_connection_count.toLocaleString()} mapped connections</span>
        {claimHref ? (
          <Link href={claimHref} className="inline-flex items-center gap-1.5 rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white hover:bg-slate-800">
            Open canonical claim <ArrowRight className="h-3 w-3" aria-hidden="true" />
          </Link>
        ) : <StatusPill>Canonical claim identifier unavailable</StatusPill>}
      </div>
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

function PTLEvidenceMarketSection({
  subjectType,
  evidence,
  evidenceUnavailable,
  selectedClaim,
  readState,
}: {
  subjectType: PTLSubjectDetail["subject_type"];
  evidence: PTLInstitutionalEvidenceProjection | null;
  evidenceUnavailable: boolean;
  selectedClaim: PTLInstitutionalClaim | null;
  readState: PTLPillarProfileReadState | null;
}) {
  const market = readState?.marketContext ?? null;
  const evidenceStatus = subjectType !== "INSTITUTION"
    ? "Institution subject required"
    : evidenceUnavailable
      ? "Evidence Registry unavailable"
      : evidence?.availability === "AVAILABLE"
        ? "Evidence available"
        : evidence?.availability === "NO_MATCHING_RECORDS"
          ? "No matching records"
          : evidence?.availability === "NOT_CONNECTED"
            ? "Not connected"
            : "Evidence unavailable";

  return (
    <section id="evidence-market-dependencies" aria-labelledby="evidence-market-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-start gap-3">
        <span className="inline-flex h-9 min-w-9 items-center justify-center rounded-xl bg-slate-100 px-2 text-xs font-bold text-slate-700">04</span>
        <div className="min-w-0 flex-1">
          <h2 id="evidence-market-heading" className="text-sm font-semibold text-slate-950">Evidence, Market &amp; Dependencies</h2>
          <p className="mt-1 text-xs leading-5 text-slate-600">Evidence Registry remains the evidence authority. Market Environment supplies point-in-time context for the selected canonical claim version. These references do not prove or causally attribute the claim.</p>
        </div>
        <Network className="h-4 w-4 text-slate-400" aria-hidden="true" />
      </div>

      <div className="mt-4 grid gap-3 xl:grid-cols-2">
        <section aria-label="Evidence Registry summary" className="min-w-0 rounded-xl border border-slate-200 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-[11px] font-semibold text-slate-950">Evidence Registry</h3>
              <p className="mt-0.5 text-[9px] text-slate-500">IEC-linked exact institutional identity match</p>
            </div>
            <StatusPill tone={evidence?.availability === "AVAILABLE" ? "green" : "amber"}>{evidenceStatus}</StatusPill>
          </div>

          {subjectType !== "INSTITUTION" ? (
            <p className="mt-3 text-[10px] leading-5 text-slate-600">The current Evidence Registry profile projection requires an ACTIVE Institution subject linked to IEC. No Fund or Strategy evidence matching is inferred.</p>
          ) : evidenceUnavailable || !evidence ? (
            <p role="status" className="mt-3 text-[10px] leading-5 text-amber-900">The subject-scoped Evidence Registry projection is unavailable. No matching records or counts are inferred.</p>
          ) : (
            <>
              <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
                <div className="rounded-lg bg-slate-50 p-2">
                  <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Matched records</div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-slate-950">{evidence.evidence_count.toLocaleString()}</div>
                </div>
                <div className="rounded-lg bg-slate-50 p-2">
                  <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Source nodes</div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-slate-950">{evidence.source_topology.source_node_count}</div>
                </div>
                <div className="rounded-lg bg-slate-50 p-2">
                  <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Connections</div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-slate-950">{evidence.source_topology.system_connection_count}</div>
                </div>
                <div className="rounded-lg bg-slate-50 p-2">
                  <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Sample limit</div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-slate-950">{evidence.scan.sample_limit}</div>
                </div>
              </div>

              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                <div>
                  <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Evidence types</div>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {evidence.distributions.evidence_types.length
                      ? evidence.distributions.evidence_types.slice(0, 6).map((item) => <StatusPill key={item.label}>{formatProjectionLabel(item.label)} · {item.count}</StatusPill>)
                      : <span className="text-[9px] text-slate-500">No distribution returned</span>}
                  </div>
                </div>
                <div>
                  <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Lifecycle distribution</div>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {evidence.distributions.lifecycles.length
                      ? evidence.distributions.lifecycles.slice(0, 6).map((item) => <StatusPill key={item.label}>{formatProjectionLabel(item.label)} · {item.count}</StatusPill>)
                      : <span className="text-[9px] text-slate-500">No distribution returned</span>}
                  </div>
                </div>
              </div>

              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-[9px] text-slate-500">
                <span>Filter: {evidence.scan.strategy.replaceAll("_", " ")}</span>
                <span>{evidence.scan.sample_truncated ? "Recent sample is truncated" : "Recent sample window"}</span>
              </div>

              {evidence.evidence.length ? (
                <div className="mt-3 space-y-2">
                  <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Recent safe evidence references</div>
                  {evidence.evidence.map((item) => (
                    <article key={item.canonical_evidence_id} className="rounded-lg border border-slate-200 p-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="text-[10px] font-semibold text-slate-900">{formatProjectionLabel(item.evidence_type)} · v{item.evidence_version}</div>
                        <StatusPill>{formatProjectionLabel(item.lifecycle)}</StatusPill>
                      </div>
                      <div className="mt-1 break-all text-[9px] text-slate-600">Evidence ID: {item.canonical_evidence_id}</div>
                      <div className="mt-1 break-all font-mono text-[9px] text-slate-500">SHA-256: {item.evidence_hash}</div>
                      <div className="mt-1 text-[9px] text-slate-500">{item.source_label}{item.record_type ? " · " + formatProjectionLabel(item.record_type) : ""} · Registered {formatProjectionTimestamp(item.registered_at)}</div>
                    </article>
                  ))}
                </div>
              ) : (
                <div className="mt-3 rounded-lg border border-dashed border-slate-200 bg-slate-50 p-3 text-[10px] leading-5 text-slate-600">No safe recent evidence cards were returned for this IEC subject. The aggregate match count remains authoritative.</div>
              )}
            </>
          )}
        </section>

        <section aria-label="Market Environment claim context" className="min-w-0 rounded-xl border border-slate-200 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-[11px] font-semibold text-slate-950">Market Environment context</h3>
              <p className="mt-0.5 text-[9px] text-slate-500">Exact canonical claim version · snapshot read only</p>
            </div>
            <StatusPill tone={market?.availability === "AVAILABLE" ? "green" : "amber"}>
              {subjectType !== "INSTITUTION"
                ? "Institution subject required"
                : market?.availability === "AVAILABLE"
                  ? "Context available"
                  : market?.availability === "NOT_MATERIALIZED"
                    ? "Not materialized"
                    : market?.availability === "SNAPSHOT_SCHEMA_UNAVAILABLE"
                      ? "Snapshot schema unavailable"
                      : readState?.marketContextError
                        ? "Context unavailable"
                        : selectedClaim ? "Loading or unavailable" : "Claim version required"}
            </StatusPill>
          </div>

          {subjectType !== "INSTITUTION" ? (
            <p className="mt-3 text-[10px] leading-5 text-slate-600">The current P03 Market Environment profile adapter requires an ACTIVE Institution subject linked to IEC. No Fund or Strategy market-context relationship is inferred.</p>
          ) : !selectedClaim ? (
            <p className="mt-3 text-[10px] leading-5 text-slate-600">Select a canonical claim version in Events Timeline to inspect its existing Market Environment context snapshot.</p>
          ) : readState?.loading ? (
            <div role="status" className="mt-3 text-[10px] text-slate-500"><LoaderCircle className="mr-1 inline h-3 w-3 animate-spin" aria-hidden="true" /> Loading Market Environment snapshot…</div>
          ) : readState?.marketContextError ? (
            <p role="status" className="mt-3 text-[10px] leading-5 text-amber-900">{readState.marketContextError.message}</p>
          ) : market?.availability === "NOT_MATERIALIZED" ? (
            <p className="mt-3 text-[10px] leading-5 text-slate-600">{market.notice}</p>
          ) : market?.availability === "SNAPSHOT_SCHEMA_UNAVAILABLE" ? (
            <p role="status" className="mt-3 text-[10px] leading-5 text-amber-900">The stored Market Environment snapshot does not match the supported bounded projection schema. No underlying payload is exposed.</p>
          ) : market?.availability === "AVAILABLE" && market.market_context ? (
            <>
              <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
                <div className="rounded-lg bg-slate-50 p-2">
                  <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Observations</div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-slate-950">{market.snapshot?.observation_reference_count ?? 0}</div>
                </div>
                <div className="rounded-lg bg-slate-50 p-2">
                  <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Eligible by period-end</div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-slate-950">{market.market_context.temporal_eligibility.eligible}</div>
                </div>
                <div className="rounded-lg bg-slate-50 p-2">
                  <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Unknown timing</div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-slate-950">{market.market_context.temporal_eligibility.unknown}</div>
                </div>
                <div className="rounded-lg bg-slate-50 p-2">
                  <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Future timing</div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-slate-950">{market.market_context.temporal_eligibility.future}</div>
                </div>
              </div>

              <div className="mt-3 rounded-lg border border-slate-200 p-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Snapshot identity</div>
                  <StatusPill>{formatProjectionLabel(market.market_context.status)}</StatusPill>
                </div>
                <div className="mt-1 text-[9px] text-slate-600">{market.snapshot?.market_scope_code} · v{market.snapshot?.snapshot_version} · {formatProjectionTimestamp(market.snapshot?.created_at)}</div>
                <div className="mt-1 break-all font-mono text-[9px] text-slate-500">Hash: {market.snapshot?.snapshot_hash}</div>
                <div className="mt-1 text-[9px] text-slate-500">Relevance: {market.relevance?.relevance_methodology ?? "Not supplied"} · Scope: {formatProjectionLabel(market.market_context.scope_resolution.status)}</div>
                {market.market_context.scope_resolution.global_fallback_used ? (
                  <div className="mt-2 text-[9px] font-semibold text-amber-900">Global state fallback was reported by the canonical snapshot.</div>
                ) : null}
              </div>

              {market.market_context.observations.length ? (
                <div className="mt-3 space-y-2">
                  <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Point-in-time observation references</div>
                  {market.market_context.observations.map((item, index) => (
                    <article key={String(item.observation_id ?? index)} className="rounded-lg border border-slate-200 p-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="text-[10px] font-semibold text-slate-900">{item.series_name ?? item.series_code ?? item.dimension_name ?? "Market observation"}</div>
                        <StatusPill>{item.temporal_availability_basis?.replaceAll("_", " ") ?? "Timing unknown"}</StatusPill>
                      </div>
                      <div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">{item.value ?? "Value unavailable"} {item.unit ?? ""}</div>
                      <div className="mt-1 text-[9px] text-slate-500">{item.provider_name ?? "Provider unavailable"} · {item.dataset_name ?? item.dataset_code ?? "Dataset unavailable"} · Period {item.period ?? "Not supplied"}</div>
                      <div className="mt-1 text-[9px] text-slate-500">Vintage {item.vintage_date ?? "Not established"} · Release {formatProjectionTimestamp(item.release_published_at ?? item.released_at)}</div>
                    </article>
                  ))}
                </div>
              ) : (
                <div className="mt-3 rounded-lg border border-dashed border-slate-200 bg-slate-50 p-3 text-[10px] leading-5 text-slate-600">The canonical snapshot contains no point-in-time eligible observation references.</div>
              )}

              {market.market_context.states.length ? (
                <details className="mt-3 rounded-lg border border-slate-200">
                  <summary className="cursor-pointer list-none px-3 py-2 text-[10px] font-semibold text-slate-800">Contemporaneous dimension states ({market.market_context.states.length})</summary>
                  <div className="space-y-2 border-t border-slate-100 p-3">
                    {market.market_context.states.map((state, index) => (
                      <div key={state.dimension_code ?? index} className="rounded-lg bg-slate-50 p-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="text-[9px] font-semibold text-slate-800">{state.dimension_name ?? state.dimension_code}</div>
                          <StatusPill>{formatProjectionLabel(state.freshness_status)}</StatusPill>
                        </div>
                        <div className="mt-1 text-[10px] text-slate-700">{formatProjectionLabel(state.state_label)} · {formatProjectionLabel(state.directional_state)} · Confidence {formatProjectionLabel(state.confidence_band)}</div>
                        <div className="mt-1 text-[9px] text-slate-500">As of {state.as_of_date ?? "Not supplied"} · {state.series_observed ?? 0}/{state.series_expected ?? 0} series · {state.methodology_version ?? "Methodology unavailable"}</div>
                      </div>
                    ))}
                  </div>
                </details>
              ) : null}

              {market.market_context.limitations.length ? (
                <details className="mt-3 rounded-lg border border-amber-200 bg-amber-50">
                  <summary className="cursor-pointer list-none px-3 py-2 text-[10px] font-semibold text-amber-950">Temporal and scope limitations ({market.market_context.limitations.length})</summary>
                  <ul className="space-y-1 border-t border-amber-200 p-3 text-[9px] leading-5 text-amber-950">
                    {market.market_context.limitations.map((item, index) => <li key={index}>• {item}</li>)}
                  </ul>
                </details>
              ) : null}
            </>
          ) : (
            <p className="mt-3 text-[10px] leading-5 text-slate-600">No Market Environment context has been returned for this exact claim version.</p>
          )}
          <p className="mt-3 text-[9px] leading-5 text-slate-500">{market?.notice ?? "Market context is read only. PTL does not trigger data acquisition, materialize market snapshots, infer missing values or make causal claims."}</p>
        </section>
      </div>
      {subjectType !== "INSTITUTION" ? (
        <p className="mt-3 text-[9px] leading-5 text-slate-500">The Evidence Registry subject adapter currently supports ACTIVE Institution subjects linked to IEC. Market Environment context is still scoped to the selected exact canonical claim version.</p>
      ) : null}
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
    evidenceProjection: null,
    evidenceSectionUnavailable: false,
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
    marketContext: null,
    marketContextError: null,
  });

  useEffect(() => {
    let active = true;

    void getPTLSubject(workspaceId, subjectId).then(async (selected) => {
      if (selected.workspace_id !== workspaceId || selected.subject_id !== subjectId) {
        throw new Error("The returned PTL subject does not match the requested workspace and subject.");
      }
      if (selected.subject_type === "ACCOUNT") {
        throw new Error("The twelve-pillar institutional profile is available for Institution, Fund and Strategy subjects. Account subjects use their dedicated account presentation.");
      }
      if (selected.profile_status !== "ACTIVE") {
        throw new Error("Pillar profiles are available only for ACTIVE PTL subjects.");
      }

      const [claimsResult, evidenceResult] = await Promise.allSettled([
        getPTLInstitutionalClaims(workspaceId, subjectId),
        selected.subject_type === "INSTITUTION"
          ? getPTLInstitutionalEvidence(workspaceId, subjectId)
          : Promise.resolve(null),
      ]);
      if (!active) return;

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

      let loadedEvidence: PTLInstitutionalEvidenceProjection | null = null;
      let loadedEvidenceUnavailable = false;
      if (selected.subject_type === "INSTITUTION") {
        if (evidenceResult.status === "fulfilled" && evidenceResult.value) {
          const projection = evidenceResult.value;
          if (projection.workspace_id === workspaceId && projection.subject_id === subjectId) {
            loadedEvidence = projection;
          } else {
            loadedEvidenceUnavailable = true;
          }
        } else {
          loadedEvidenceUnavailable = true;
        }
      }

      setLoadState({
        key: loadKey,
        loading: false,
        subject: selected,
        claimsProjection: loadedClaims,
        claimsSectionUnavailable: loadedClaimsUnavailable,
        evidenceProjection: loadedEvidence,
        evidenceSectionUnavailable: loadedEvidenceUnavailable,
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
        evidenceProjection: null,
        evidenceSectionUnavailable: false,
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
    const marketContextRequest = loadState.subject?.subject_type === "INSTITUTION"
      ? getPTLInstitutionalClaimVersionMarketContext(
          workspaceId,
          subjectId,
          selectedClaimId,
          selectedClaimVersion,
        )
      : Promise.resolve(null);

    void Promise.allSettled([analyticsRequest, timelineRequest, marketContextRequest]).then(([analyticsResult, timelineResult, marketContextResult]) => {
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
        marketContext: marketContextResult.status === "fulfilled" ? marketContextResult.value : null,
        marketContextError: marketContextResult.status === "rejected"
          ? marketContextResult.reason instanceof Error
            ? marketContextResult.reason
            : new Error("The canonical Market Environment snapshot is unavailable.")
          : null,
      });
    });

    return () => { active = false; };
  }, [workspaceId, subjectId, selectedClaimId, selectedClaimVersion, selectedReadKey, pillar?.pillar_number, loadState.subject?.subject_type]);

  const isCurrentLoad = loadState.key === loadKey;
  const loading = !isCurrentLoad || loadState.loading;
  const subject = isCurrentLoad ? loadState.subject : null;
  const claimsProjection = isCurrentLoad ? loadState.claimsProjection : null;
  const claimsSectionUnavailable = isCurrentLoad && loadState.claimsSectionUnavailable;
  const evidenceProjection = isCurrentLoad ? loadState.evidenceProjection : null;
  const evidenceSectionUnavailable = isCurrentLoad && loadState.evidenceSectionUnavailable;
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
          marketContext: null,
          marketContextError: null,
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
      <PTLEvidenceMarketSection
        subjectType={subject.subject_type}
        evidence={evidenceProjection}
        evidenceUnavailable={evidenceSectionUnavailable}
        selectedClaim={selectedClaim}
        readState={profileReadState}
      />
      {PTL_PILLAR_PROFILE_SECTIONS.filter((section) => !["overview", "analytics", "events-timeline", "evidence-market-dependencies", "claim-governance"].includes(section.id)).map((section) => (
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
            {mappedClaims.map((claim) => <ClaimCard key={`${claim.claim_id ?? "unassigned"}-${claim.version_number}`} claim={claim} workspaceId={workspaceId} />)}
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
