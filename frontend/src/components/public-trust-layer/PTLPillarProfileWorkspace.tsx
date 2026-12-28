"use client";

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { api, type UCSGovernanceHistoryState } from "@/lib/api";
import { useClaimOperationsRegionalTime, formatClaimOperationsDateTime, formatClaimOperationsText, type ClaimOperationsRegionalTime } from "@/components/claim-operations/claimOperationsRegionalTime";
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
  getPTLAccountClaims,
  getPTLAccountEvidence,
  getPTLAccountClaimVersionAnalytics,
  getPTLAccountClaimVersionEvidenceDependencies,
  getPTLAccountClaimVersionMarketContext,
  getPTLAccountClaimVersionEventsTimeline,
  getPTLAccountClaimVersionInvestigations,
  getPTLAccountClaimVersionInvestigationTimeline,
  getPTLAccountClaimVersionAssurance,
  getPTLAccountClaimVersionGovernance,
  getPTLInstitutionalClaimVersionTrustIntelligenceAnalytics,
  getPTLInstitutionalClaimVersionEventsTimeline,
  getPTLInstitutionalClaimVersionAnalytics,
  getPTLInstitutionalClaimVersionEvidenceMarketDependencies,
  getPTLInstitutionalClaimEvidenceAssuranceDetail,
  getPTLInstitutionalClaimVersionMarketContext,
  getPTLInstitutionalClaimVersionInvestigations,
  getPTLInstitutionalClaimVersionInvestigationTimeline,
  getPTLClaimHistoricalProfileIntelligence,
  getPTLSubject,
  type PTLInstitutionalClaim,
  type PTLAccountClaim,
  type PTLAccountClaimsProjection,
  type PTLAccountEvidenceProjection,
  type PTLAccountClaimVersionAnalytics,
  type PTLAccountClaimVersionEvidenceDependencies,
  type PTLAccountClaimVersionTimeline,
  type PTLAccountClaimVersionMarketContext,
  type PTLAccountClaimVersionInvestigations,
  type PTLAccountClaimVersionAssurance,
  type PTLAccountClaimVersionGovernance,
  type PTLInstitutionalClaimPillar,
  type PTLInstitutionalClaimsProjection,
  type PTLInstitutionalClaimVersionTIAnalyticsProjection,
  type PTLInstitutionalClaimVersionEventsTimeline,
  type PTLInstitutionalClaimVersionTimelineEvent,
  type PTLInstitutionalClaimVersionAnalyticsProjection,
  type PTLInstitutionalClaimVersionEvidenceMarketDependencies,
  type PTLInstitutionalClaimEvidenceAssuranceDetail,
  type PTLInstitutionalClaimVersionMarketContext,
  type PTLInstitutionalClaimVersionInvestigations,
  type PTLInstitutionalClaimVersionInvestigationTimeline,
  type PTLHistoricalProfileIntelligence,
  type PTLSubjectDetail,
} from "@/lib/public-trust-layer-api";
import {
  type PTLPillarDefinition,
  PTL_PILLAR_PROFILE_SECTIONS,
  formatPTLPillarLayer,
  getPTLPillarBySlug,
  getPTLPillarDirectoryHref,
  getPTLPillarProfilesForSubject,
} from "@/lib/ptl-pillar-profiles";

type Props = { workspaceId: number; subjectId: string; pillarSlug: string };

type PTLPillarProfileLoadState = {
  key: string;
  loading: boolean;
  subject: PTLSubjectDetail | null;
  claimsProjection: PTLInstitutionalClaimsProjection | null;
  accountClaimsProjection: PTLAccountClaimsProjection | null;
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
  claimEvidenceSummary: PTLInstitutionalClaimEvidenceAssuranceDetail | null;
  claimEvidenceSummaryError: Error | null;
  governanceHistory: UCSGovernanceHistoryState | null;
  governanceHistoryError: Error | null;
  claimAnalyticsIntelligence: Record<string, unknown> | null;
  claimAnalyticsState: Record<string, unknown> | null;
};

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

function formatPresentationText(value: unknown, fallback = ""): string {
  if (value === null || value === undefined) return fallback;
  const raw = String(value).trim();
  if (!raw) return fallback;
  const humanized = raw
    .replace(/\b[A-Z0-9]+(?:_[A-Z0-9]+)+\b/g, (token) => displayLabel(token))
    .replace(/_/g, " ");
  return humanized
    .replace(/\s*[,·]\s*\bV\d+\b/gi, "")
    .replace(/\bV\d+\b/gi, "")
    .replace(/\bversion\s+\d+\b/gi, "")
    .replace(/\s{2,}/g, " ")
    .replace(/\s+([,.;:!?])/g, "$1")
    .trim();
}

function summaryValue(value: unknown, fallback = "Not reported"): string {
  if (value === null || value === undefined || value === "") return fallback;
  if (typeof value === "string") return formatPresentationText(value);
  if (typeof value === "number" || typeof value === "boolean") return String(value);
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

function uniqueMessages(messages: Array<string | null | undefined>): string[] {
  return [...new Set(messages
    .filter((message): message is string => typeof message === "string" && Boolean(message.trim()))
    .map((message) => message.trim()))];
}

function displayLabel(value: unknown, fallback = "Not labelled"): string {
  const raw = typeof value === "string" && value.trim() ? value.trim() : fallback;
  const cleaned = raw.replace(/[_-]+/g, " ").replace(/\bV\d+\b/gi, "").replace(/\s+/g, " ").trim();
  const title = cleaned.toLowerCase()
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
  const acronyms: Record<string, string> = {
    aml: "AML", api: "API", cei: "CEI", das: "DAS", fed: "Fed", fred: "FRED",
    iec: "IEC", iis: "IIS", iso: "ISO", kyc: "KYC", ptl: "PTL",
    sec: "SEC", sla: "SLA", tps: "TPS", ttl: "TTL", tvs: "TVS",
    ucs: "UCS", utc: "UTC",
  };
  return title.replace(/\b(aml|api|cei|das|fed|fred|iec|iis|iso|kyc|ptl|sec|sla|tps|ttl|tvs|ucs|utc)\b/gi, (token) => acronyms[token.toLowerCase()]);
}

function summaryPeriod(value: unknown, regionalTime?: ClaimOperationsRegionalTime): string {
  const formatPart = (raw: unknown) => {
    const text = summaryValue(raw, "");
    return text && regionalTime ? formatClaimOperationsDateTime(text, regionalTime) : text;
  };
  if (typeof value === "string" && value.trim()) return formatPart(value);
  const period = detailRecord(value);
  const start = formatPart(period.start ?? period.period_start);
  const end = formatPart(period.end ?? period.period_end);
  if (!start && !end) return "Period not supplied";
  return start && end ? (start === end ? start : `${start} – ${end}`) : start || end;
}

function exactClaimInternalHref(workspaceId: number, claim: PTLInstitutionalClaim | null): string | null {
  return claim?.claim_id && claim.version_number > 0
    ? `/workspace/${workspaceId}/ucs/${claim.claim_id}?version_number=${claim.version_number}`
    : null;
}

function ClaimCard({
  claim,
  workspaceId,
}: {
  claim: PTLInstitutionalClaim;
  workspaceId: number;
}) {
  const tvs = claim.tvs_verification;
  const cei = claim.claim_evidence_intelligence;
  const claimHref = exactClaimInternalHref(workspaceId, claim);
  const ceiLabel = cei?.availability === "CURRENT_HASH_MATCH"
    ? "Current snapshot match"
    : displayLabel(cei?.availability, "CEI not returned");
  const verificationLabel = tvs?.availability === "CANONICAL_VERIFICATION_AVAILABLE"
    ? "Canonical verification available"
    : tvs?.availability === "NOT_IN_LOCKED_PUBLIC_SCOPE"
      ? "Outside locked / public scope"
      : "Verification not available";
  return (
    <article className="rounded-xl border border-slate-200 bg-white p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <StatusPill>{displayLabel(claim.lifecycle)}</StatusPill>
          <StatusPill>{displayLabel(claim.visibility)}</StatusPill>
          <span className="text-[9px] text-slate-500">Claim {claim.claim_number ?? claim.claim_id ?? "—"}</span>
        </div>
        <span className="text-[9px] text-slate-500">P{String(claim.pillar_number).padStart(2, "0")}</span>
      </div>
      <h3 className="mt-2 text-sm font-semibold text-slate-950">{formatPresentationText(claim.name)}</h3>
      <div className="mt-3 grid gap-2 sm:grid-cols-3">
        <div className="rounded-lg bg-slate-50 p-2.5">
          <div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">TVS verification</div>
          <div className="mt-1 text-[10px] font-semibold text-slate-800">{verificationLabel}</div>
        </div>
        <div className="rounded-lg bg-slate-50 p-2.5">
          <div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">CEI snapshot</div>
          <div className="mt-1 text-[10px] font-semibold text-slate-800">{ceiLabel}</div>
        </div>
        <div className="rounded-lg bg-slate-50 p-2.5">
          <div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">Mapped connections</div>
          <div className="mt-1 text-[10px] font-semibold text-slate-800">{claim.mapped_connection_count.toLocaleString()}</div>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
        <span className="text-[9px] text-slate-500">Canonical owner: Claim Operations · Selected claim</span>
        {claimHref ? (
          <Link href={claimHref} className="inline-flex items-center gap-1.5 rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white hover:bg-slate-800">
            Open claim internal view <ArrowRight className="h-3 w-3" aria-hidden="true" />
          </Link>
        ) : <StatusPill>Canonical claim ID unavailable</StatusPill>}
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
  const regionalTime = useClaimOperationsRegionalTime();
  const [loadState, setLoadState] = useState<{
    key: string;
    rows: PTLPillarMappedClaimSourceRow[];
    loading: boolean;
    loaded: boolean;
    failure: string;
  } | null>(null);
  const requestKey = [workspaceId, subjectId, pillarNumber, claims.map((item) => String(item.claim_id) + ":" + String(item.version_number)).join(",")].join("|");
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
    const validClaims = claims.filter((claim) => claim.claim_id !== null && claim.claim_id > 0 && claim.version_number > 0);
    const boundedClaims = validClaims.slice(0, 50);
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
        const eventsRequest = getPTLInstitutionalClaimVersionEventsTimeline(workspaceId, subjectId, claimId, version, 100);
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
          analyticsState: analyticsExact ? "AVAILABLE" : analyticsResult.status === "rejected" ? "UNAVAILABLE" : "NOT_RETURNED",
          evidence: exact(evidenceResult) ? evidenceResult.value : null,
          evidenceState: exact(evidenceResult) ? evidenceResult.value.availability : evidenceResult.status === "rejected" ? "UNAVAILABLE" : "NOT_RETURNED",
          market: exact(marketResult) ? marketResult.value : null,
          marketState: exact(marketResult) ? marketResult.value.availability : marketResult.status === "rejected" ? "UNAVAILABLE_OR_NOT_AUTHORIZED" : "NOT_RETURNED",
          events: exact(eventsResult) ? eventsResult.value : null,
          eventsState: exact(eventsResult) ? eventsResult.value.count ? "AVAILABLE" : "NO_EVENTS_RETURNED" : eventsResult.status === "rejected" ? "UNAVAILABLE_OR_NOT_AUTHORIZED" : "NOT_RETURNED",
          historical: historyExact ? historyResult.value as PTLHistoricalProfileIntelligence : null,
          historicalState: eligibleHistory
            ? historyExact ? "AVAILABLE" : historyResult.status === "rejected" ? "UNAVAILABLE" : "NOT_RETURNED"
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
          ? "The source read is bounded to 50 mapped claim records. Additional claims may be available in Claim Operations."
          : "",
      });
    }
  };

  const summary = useMemo(() => rows.reduce((value, row) => {
    value.analytics += row.analytics ? 1 : 0;
    value.registry += row.evidence ? summaryCount(row.evidence.evidence.observed_registry_object_count) ?? 0 : 0;
    value.market += row.market?.availability === "AVAILABLE" ? 1 : 0;
    value.events += row.events?.count ?? 0;
    value.history += row.historical ? 1 : 0;
    return value;
  }, { analytics: 0, registry: 0, market: 0, events: 0, history: 0 }), [rows]);

  return (
    <section data-testid="ptl-cross-claim-intelligence-summary" className="mt-4 rounded-xl border border-slate-200 bg-white p-3" aria-labelledby="pillar-mapped-claim-intelligence-heading">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 id="pillar-mapped-claim-intelligence-heading" className="text-sm font-semibold text-slate-950">Claims mapped to this pillar</h3>
          <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-600">A concise view of each mapped claim and the canonical material available for review. Each summary stays linked to its exact Claim Internal View.</p>
        </div>
        <button type="button" onClick={() => void loadAllMappedClaims()} disabled={loading || loaded || !claims.length} className="rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white disabled:opacity-50">
          {loading ? "Loading claim summaries…" : loaded ? "Claim summaries loaded" : "Load mapped claim summaries"}
        </button>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <StatusPill>{claims.length} mapped claims</StatusPill>
        {loaded ? <StatusPill>{summary.analytics} analytics projections</StatusPill> : null}
        {loaded ? <StatusPill>{summary.registry} Registry objects observed</StatusPill> : null}
        {loaded ? <StatusPill>{summary.market} market contexts available</StatusPill> : null}
        {loaded ? <StatusPill>{summary.events} Temporal Trust events</StatusPill> : null}
      </div>
      {failure ? <p className="mt-2 text-xs leading-5 text-amber-900">{formatPresentationText(failure)}</p> : null}
      {loading && !rows.length ? <p role="status" className="mt-3 text-xs text-slate-500">Reading bounded claim summaries…</p> : null}
      {rows.length ? (
        <div className="mt-3 grid gap-3 lg:grid-cols-2">
          {rows.map((row) => {
            const analyticsRecord = detailRecord(row.analytics);
            const analyticsPayload = detailRecord(analyticsRecord.analytics);
            const das = detailRecord(analyticsPayload.das);
            const tps = detailRecord(analyticsPayload.tps);
            const evidence = detailRecord(row.evidence?.evidence);
            const market = detailRecord(row.market?.market_context);
            const statusLabel = row.analytics
              ? pillarNumber === 12
                ? summaryValue(detailRecord(analyticsRecord.state).current, "Trust state not established")
                : summaryValue(analyticsPayload.availability, "Analytics materialization not reported")
              : displayLabel(row.analyticsState);
            const analyticsNote = pillarNumber === 12
              ? "Trust Intelligence synthesis"
              : [
                  summaryCount(das.computed_count) === null ? null : summaryCount(das.computed_count) + " DAS outputs computed",
                  Array.isArray(tps.metrics) ? tps.metrics.length + " TPS metrics" : null,
                ].filter(Boolean).join(" · ") || "No computed metric summary returned";
            const registryNote = summaryCount(evidence.observed_registry_object_count ?? evidence.reference_count);
            const registryCount = registryNote === null ? "Not reported" : registryNote.toLocaleString();
            const marketNote = row.market
              ? displayLabel(market.context_status, "Context status not supplied") + " · " + summaryValue(market.market_scope_code, "Scope not supplied")
              : displayLabel(row.marketState);
            const href = exactClaimInternalHref(workspaceId, row.claim);
            return (
              <article key={String(row.claim.claim_id) + ":" + String(row.claim.version_number)} className="rounded-xl border border-slate-200 p-3">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-sm font-semibold text-slate-950">{formatPresentationText(row.claim.name)}</div>
                    <div className="mt-1 text-[10px] text-slate-500">Claim {row.claim.claim_number ?? row.claim.claim_id} · P{String(row.claim.pillar_number).padStart(2, "0")} · {displayLabel(row.claim.lifecycle)} / {displayLabel(row.claim.visibility)}</div>
                  </div>
                  <StatusPill tone={row.analytics ? "green" : "amber"}>{statusLabel}</StatusPill>
                </div>
                <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                  <div className="rounded-lg bg-slate-50 p-2.5">
                    <div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">Claim analytics</div>
                    <div className="mt-1 text-xs font-semibold text-slate-900">{analyticsNote}</div>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2.5">
                    <div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">Evidence Registry</div>
                    <div className="mt-1 text-xs font-semibold text-slate-900">{registryCount} observed objects</div>
                    <div className="mt-1 text-[9px] text-slate-500">{summaryValue(evidence.matched_required_requirement_count, "Support not reported")} matched / {summaryValue(evidence.required_requirement_count, "Not reported")} required</div>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2.5">
                    <div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">Market Environment</div>
                    <div className="mt-1 text-xs font-semibold text-slate-900">{marketNote}</div>
                    <div className="mt-1 text-[9px] text-slate-500">{summaryPeriod({ start: market.period_start, end: market.period_end }, regionalTime)}</div>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2.5">
                    <div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">Events & history</div>
                    <div className="mt-1 text-xs font-semibold text-slate-900">{row.events?.count ?? 0} Temporal Trust events</div>
                    <div className="mt-1 text-[9px] text-slate-500">{row.historical ? row.historical.register.pagination.total_filtered_records + " historical records" : "Historical view not eligible / unavailable"}</div>
                  </div>
                </div>
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[9px] text-slate-500">{row.claim.mapped_connection_count} mapped connections · all sources identity-checked</span>
                  {href ? <Link href={href} className="inline-flex rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white">Open claim internal view</Link> : <span className="text-[10px] text-slate-500">Canonical claim ID unavailable</span>}
                </div>
              </article>
            );
          })}
        </div>
      ) : loaded ? <p className="mt-3 text-xs text-slate-600">No valid mapped claims were available for the source read.</p> : null}
    </section>
  );
}

function analyticsPresentationValue(item: Record<string, unknown>): {
  label: string;
  detail: string | null;
  scalar: string | number | boolean | null;
} {
  const raw = item.value ?? item.display_value ?? item.numeric_value ??
    item.source_reported_value ?? item.result;
  if (raw === null || raw === undefined) {
    return { label: "Value not disclosed", detail: null, scalar: null };
  }
  if (typeof raw === "number") {
    return Number.isFinite(raw)
      ? { label: String(raw), detail: null, scalar: raw }
      : { label: "Value unavailable", detail: null, scalar: null };
  }
  if (typeof raw === "boolean") return { label: raw ? "Yes" : "No", detail: null, scalar: raw };
  if (typeof raw === "string") {
    const clean = raw.trim();
    return clean && clean.length <= 120
      ? { label: clean, detail: null, scalar: clean }
      : { label: "Structured output", detail: "Open Claim Internal View for the owning engine's full representation.", scalar: null };
  }
  if (Array.isArray(raw)) {
    return { label: raw.length + " observations", detail: "Structured engine output; detailed interpretation is available in Claim Internal View.", scalar: null };
  }
  if (typeof raw === "object") {
    const record = detailRecord(raw);
    const nodes = Array.isArray(record.nodes) ? record.nodes.length : null;
    const edges = Array.isArray(record.edges) ? record.edges.length : null;
    if (nodes !== null || edges !== null) {
      return {
        label: (nodes ?? 0) + " nodes · " + (edges ?? 0) + " relationships",
        detail: "Canonical structured relationship output; full graph remains in Claim Internal View.",
        scalar: null,
      };
    }
    const observations = Array.isArray(record.observations) ? record.observations
      : Array.isArray(record.items) ? record.items
        : Array.isArray(record.metrics) ? record.metrics : null;
    if (observations) {
      return {
        label: observations.length + " observations",
        detail: "Structured output; individual observations remain in Claim Internal View.",
        scalar: null,
      };
    }
    return { label: "Structured output", detail: "Full output remains available in Claim Internal View.", scalar: null };
  }
  return { label: "Value not disclosed", detail: null, scalar: null };
}

function PTLAnalyticsSection({
  workspaceId,
  pillarNumber,
  selectedClaim,
  readState,
}: {
  workspaceId: number;
  pillarNumber: number;
  selectedClaim: PTLInstitutionalClaim | null;
  readState: PTLPillarProfileReadState | null;
}) {
  const regionalTime = useClaimOperationsRegionalTime();
  const metricKey = selectedClaim ? `${selectedClaim.claim_id}:${selectedClaim.version_number}:${pillarNumber}` : "";
  const [metricPageState, setMetricPageState] = useState<{ key: string; page: number }>({ key: "", page: 0 });
  const metricPage = metricPageState.key === metricKey ? metricPageState.page : 0;
  const setMetricPage = (nextPage: number) => setMetricPageState({ key: metricKey, page: nextPage });
  const metricPageSize = 4;
  const href = exactClaimInternalHref(workspaceId, selectedClaim);
  if (!selectedClaim) {
    return (
      <section id="analytics" aria-labelledby="analytics-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <h2 id="analytics-heading" className="text-sm font-semibold text-slate-950">Claim Analytics</h2>
        <p className="mt-2 text-xs text-slate-600">No exact subject-linked claim is available for this pillar.</p>
      </section>
    );
  }
  if (readState?.loading) {
    return (
      <section id="analytics" aria-labelledby="analytics-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <h2 id="analytics-heading" className="text-sm font-semibold text-slate-950">Claim Analytics</h2>
        <p role="status" className="mt-3 text-xs text-slate-500"><LoaderCircle className="mr-2 inline h-4 w-4 animate-spin" aria-hidden="true" /> Loading selected-claim analytics…</p>
      </section>
    );
  }

  if (pillarNumber === 12) {
    const trust = readState?.analytics;
    return (
      <section id="analytics" aria-labelledby="analytics-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 id="analytics-heading" className="text-sm font-semibold text-slate-950">Claim Analytics</h2>
            <p className="mt-1 text-xs leading-5 text-slate-600">Trust Intelligence synthesis for the selected claim. Canonical pillar states and metrics are presented as returned by their owning domain.</p>
          </div>
          <StatusPill tone="violet">Trust Intelligence · P12</StatusPill>
        </div>
        {trust ? (
          <>
            <div className="mt-4 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
              {([
                ["Institutional state", summaryValue(trust.state.current, "Not established")],
                ["Confidence", summaryValue(trust.state.confidence)],
                ["Readiness", summaryValue(trust.state.readiness)],
                ["Trend", summaryValue(trust.state.trend)],
              ] as const).map(([label, value]) => (
                <div key={label} className="rounded-xl border border-slate-200 p-3">
                  <div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">{label}</div>
                  <div className="mt-1 text-sm font-semibold text-slate-950">{displayLabel(value)}</div>
                </div>
              ))}
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              <StatusPill>{Object.keys(trust.pillar_intelligence ?? {}).length} pillar states returned</StatusPill>
              <StatusPill>{summaryValue(trust.availability.status)}</StatusPill>
            </div>
            {trust.limitations.length ? <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950">{trust.limitations.slice(0, 2).join(" ")}</p> : null}
          </>
        ) : (
          <p role="status" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">{readState?.analyticsError?.message ?? "The canonical Trust Intelligence projection is unavailable."}</p>
        )}
        <div className="mt-4 flex justify-end">{href ? <Link href={href} className="inline-flex rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white">Open claim internal view</Link> : null}</div>
      </section>
    );
  }

  const projection = readState?.nativeAnalytics;
  const analytics = projection?.analytics ?? null;
  const claimIntelligence = readState?.claimAnalyticsIntelligence ?? {};
  const intelligence = detailRecord(claimIntelligence.analytics_intelligence);
  const counts = detailRecord(intelligence.counts);
  const legacyRows = summaryItems(claimIntelligence.analytical_interpretations);
  // Match Claim Internal View provenance classification exactly: if the
  // canonical arrays are present, an empty array means no records, not a cue
  // to resurrect a legacy interpretation list.
  const engineRows = Array.isArray(intelligence.engine_outputs)
    ? summaryItems(intelligence.engine_outputs)
    : legacyRows.filter((item) => {
        const provenance = String(item.provenance_type ?? "").toUpperCase();
        const owner = String(item.owner_system ?? item.source ?? "").toUpperCase();
        return provenance === "ENGINE_OUTPUT" || ["DAS", "TPS", "TRUST_INTELLIGENCE_CLAIM_ENGINE"].includes(owner);
      });
  const sourceRows = Array.isArray(intelligence.source_submitted_observations)
    ? summaryItems(intelligence.source_submitted_observations)
    : legacyRows.filter((item) => {
        const provenance = String(item.provenance_type ?? "").toUpperCase();
        const owner = String(item.owner_system ?? item.source ?? "").toUpperCase();
        return provenance === "SOURCE_SUBMITTED" || owner === "IEC_SOURCE_REPORTED" || String(item.state ?? "").toUpperCase() === "SOURCE_REPORTED";
      });
  const state = readState?.claimAnalyticsState ?? {};
  const inventory = detailRecord(state.source_metric_inventory);
  const inventorySummary = detailRecord(inventory.summary);
  const inventoryItems = summaryItems(inventory.items);
  const das = detailRecord(analytics?.das);
  // Only provenance-classified canonical CEI rows are presented as metrics.
  // Structured DAS/TPS output objects, graphs, arrays and fallback payloads
  // are intentionally not promoted into user-facing metric cards.
  // The CIL analytics section treats engine_outputs as an already
  // provenance-classified canonical collection. Preserve its reported states,
  // including INSUFFICIENT / UNAVAILABLE / NOT_APPLICABLE, in the summary.
  const displayedEngineRows = engineRows;
  const approvedInventoryRows = inventoryItems.filter((item) =>
    item.claim_disposition === "ELIGIBLE_SUPPORTING" &&
    item.scope_eligible === true &&
    item.value_disclosed === true &&
    item.source_reported_value !== null &&
    item.source_reported_value !== undefined &&
    ["string", "number", "boolean"].includes(typeof item.source_reported_value),
  );
  const displayedSourceRows = (sourceRows.length
    ? sourceRows
    : approvedInventoryRows.map((item) => ({
        title: item.label ?? item.native_key ?? "Source metric",
        value: item.source_reported_value,
        unit: item.source_reported_unit,
        source: item.source_system_id,
        measurement_period: item.source_reported_period ?? {
          start: item.period_start,
          end: item.period_end,
        },
        methodology: item.methodology_name,
        independently_verified: item.source_reported_not_independently_verified === true ? false : null,
        scope_eligible: item.scope_eligible,
        claim_disposition: item.claim_disposition,
        mapping_status: item.mapping_status,
        mapping_reason: item.mapping_reason,
        provenance_type: "SOURCE_SUBMITTED",
      })));
  const scalar = (item: Record<string, unknown>, keys: string[]) => {
    for (const key of keys) {
      const value = item[key];
      if (value !== null && value !== undefined && ["string", "number", "boolean"].includes(typeof value)) return value;
    }
    return null;
  };
  const metricCard = (item: Record<string, unknown>, index: number, sourceReported: boolean) => {
    const title = displayLabel(item.title ?? item.label ?? item.metric ?? item.name ?? item.key, sourceReported ? "Source metric" : "Calculated metric");
    const presentationValue = analyticsPresentationValue(item);
    const value = presentationValue.label;
    const unit = scalar(item, ["display_unit", "unit", "source_reported_unit", "currency"]);
    const owner = displayLabel(item.owner_system ?? item.source ?? item.source_system ?? (sourceReported ? "External source" : "DAS / TPS"));
    const status = displayLabel(item.state ?? item.output_state ?? (sourceReported ? "SOURCE_REPORTED" : "COMPUTED"));
    return (
      <article key={String(item.evidence_id ?? item.metric_id ?? item.metric ?? title) + ":" + index} className="min-w-0 rounded-lg border border-slate-200 bg-white p-2">
        <div className="flex flex-wrap items-start justify-between gap-1">
          <div className="min-w-0 text-[11px] leading-4 font-semibold text-slate-900">{title}</div>
          <StatusPill tone={sourceReported ? "amber" : status.toUpperCase() === "COMPUTED" ? "green" : "slate"}>{sourceReported ? "Source reported" : status}</StatusPill>
        </div>
        <div className="mt-2 flex flex-wrap items-baseline gap-1">
          <span className="text-base font-semibold tabular-nums text-slate-950">{value}</span>
          {unit !== null ? <span className="text-xs text-slate-500">{formatPresentationText(unit)}</span> : null}
        </div>
        <div className="mt-1 text-[9px] leading-4 text-slate-500">{owner}</div>
        {(item.measurement_period || item.period || item.methodology) ? (
          <div className="mt-1 text-[9px] leading-4 text-slate-600">
            {item.measurement_period || item.period ? "Period · " + summaryPeriod(item.measurement_period ?? item.period, regionalTime) : ""}
            {item.methodology ? " · Method · " + displayLabel(item.methodology) : ""}
          </div>
        ) : null}
        {presentationValue.detail ? <p className="mt-1 text-[10px] leading-4 text-slate-500">{formatPresentationText(presentationValue.detail)}</p> : null}
        {item.interpretation ? <p className="mt-1 text-[10px] leading-5 text-slate-600">{formatPresentationText(item.interpretation).slice(0, 240)}</p> : null}
        {item.calculation_basis ? <p className="mt-1 text-[9px] leading-4 text-slate-500">Basis · {formatPresentationText(item.calculation_basis).slice(0, 180)}</p> : null}
        {sourceReported ? (
          <div className="mt-2 space-y-1 text-[9px] leading-4 text-amber-900">
            <p>Source-reported observation. Its presentation here does not convert it into a TTL calculation.</p>
            <p>Verification: {item.independently_verified === true ? "Source metadata marks it independently verified; PTL does not re-verify that assertion." : item.independently_verified === false ? "Explicitly not independently verified." : "Not established by the supplied metadata."}</p>
            <p>Claim scope: {item.scope_eligible === true ? "Within declared claim scope." : item.scope_eligible === false ? "Not established as within declared claim scope." : "Scope eligibility not supplied."}
              {item.claim_disposition ? " · " + displayLabel(item.claim_disposition) : ""}
            </p>
          </div>
        ) : null}
      </article>
    );
  };

  const computedCount = summaryCount(counts.engine_computed_interpretations ?? das.computed_count) ?? engineRows.filter((item) => String(item.state ?? item.output_state ?? "").toUpperCase() === "COMPUTED").length;
  const sourceMetricCount = summaryCount(counts.source_metric_records ?? inventorySummary.source_metric_records) ?? inventoryItems.length;
  const eligibleSourceCount = summaryCount(counts.source_metric_eligible_supporting ?? inventorySummary.eligible_supporting);
  const excludedSourceCount = summaryCount(counts.source_metric_mapped_but_excluded ?? inventorySummary.mapped_but_excluded);
  const metricRows = [
    ...displayedEngineRows.map((item, index) => ({ item, index, sourceReported: false })),
    ...displayedSourceRows.map((item, index) => ({ item, index, sourceReported: true })),
  ];
  const metricPageCount = Math.max(1, Math.ceil(metricRows.length / metricPageSize));
  const safeMetricPage = Math.min(metricPage, metricPageCount - 1);
  const visibleMetricRows = metricRows.slice(safeMetricPage * metricPageSize, (safeMetricPage + 1) * metricPageSize);
  return (
    <section id="analytics" aria-labelledby="analytics-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="analytics-heading" className="text-sm font-semibold text-slate-950">Claim Analytics</h2>
          <p className="mt-1 text-xs leading-5 text-slate-600">A claim-scoped summary of TTL-computed outputs and values supplied by external sources. Calculations remain owned by DAS/TPS; source-reported measurements remain distinct from computed results.</p>
        </div>
        <StatusPill tone={analytics?.availability === "AVAILABLE" ? "green" : analytics ? "slate" : "amber"}>{summaryValue(analytics?.availability ?? projection?.availability, readState?.claimEvidenceIntelligence ? "CEI analytics snapshot available" : "Analytics not available")}</StatusPill>
      </div>
      {!analytics && !displayedEngineRows.length && !displayedSourceRows.length ? (
        <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">{formatPresentationText(readState?.nativeAnalyticsError?.message ?? "No exact, current claim analytics or classified metric observations were returned for this claim.")}</p>
      ) : (
        <>
          <div className="mt-4 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
            <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-semibold uppercase text-slate-500">TTL-computed outputs</div><div className="mt-1 text-lg font-semibold text-slate-950">{computedCount}</div><div className="text-[9px] text-slate-500">Canonical engine outputs in COMPUTED state</div></div>
            <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-semibold uppercase text-slate-500">DAS output coverage</div><div className="mt-1 text-lg font-semibold text-slate-950">{das.coverage_ratio == null ? "Not reported" : (Number(das.coverage_ratio) * 100).toFixed(1) + "%"}</div><div className="text-[9px] text-slate-500">{summaryValue(das.unavailable_count, "—")} unavailable · {summaryValue(das.insufficient_count, "—")} insufficient</div></div>
            <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-semibold uppercase text-slate-500">Source-reported records</div><div className="mt-1 text-lg font-semibold text-slate-950">{sourceMetricCount}</div><div className="text-[9px] text-slate-500">{eligibleSourceCount === null ? "Eligibility not reported" : eligibleSourceCount + " eligible supporting"}</div></div>
            <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-semibold uppercase text-slate-500">Source review</div><div className="mt-1 text-lg font-semibold text-slate-950">{excludedSourceCount ?? "Not reported"}</div><div className="text-[9px] text-slate-500">Mapped but excluded / review required</div></div>
          </div>
          <div className="mt-4">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-xs font-semibold text-slate-900">Claim metric register</h3>
              <span className="text-[9px] text-slate-500">TTL-computed outputs first · source-reported values remain distinct</span>
            </div>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4" data-testid="ptl-analytics-metric-grid">
              {visibleMetricRows.map((row) => metricCard(row.item, row.index, row.sourceReported))}
            </div>
            {!metricRows.length ? <p className="mt-3 rounded-lg border border-dashed border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">No classified metric values were returned for this claim. Inventory counts do not imply that individual values were supplied.</p> : null}
          </div>
          {metricRows.length ? (
            <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3" data-testid="ptl-analytics-pagination">
              <span className="text-[10px] text-slate-500">Showing {safeMetricPage * metricPageSize + 1}–{Math.min(metricRows.length, (safeMetricPage + 1) * metricPageSize)} of {metricRows.length} metrics · computed outputs first</span>
              <div className="flex gap-2">
                <button type="button" onClick={() => setMetricPage(Math.max(0, safeMetricPage - 1))} disabled={safeMetricPage === 0} className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-[10px] font-semibold text-slate-700 disabled:opacity-40">Previous</button>
                <button type="button" onClick={() => setMetricPage(Math.min(metricPageCount - 1, safeMetricPage + 1))} disabled={safeMetricPage >= metricPageCount - 1} className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-[10px] font-semibold text-slate-700 disabled:opacity-40">Next</button>
              </div>
            </div>
          ) : null}
          {uniqueMessages([...(analytics?.warnings ?? []), ...(analytics?.limitations ?? [])]).length ? (
            <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[10px] leading-5 text-amber-950" data-testid="ptl-analytics-limitations">
              <div className="font-semibold">Source and analytics limitations</div>
              <ul className="mt-1 list-disc space-y-1 pl-4">
                {uniqueMessages([...(analytics?.warnings ?? []), ...(analytics?.limitations ?? [])]).slice(0, 3).map((message) => <li key={message}>{formatPresentationText(message)}</li>)}
              </ul>
            </div>
          ) : null}
        </>
      )}
      <div className="mt-4 flex justify-end">{href ? <Link href={href} className="inline-flex rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white">Open full claim analytics in Claim Internal View</Link> : null}</div>
    </section>
  );
}

function PTLEvidenceMarketDependenciesSection({
  workspaceId,
  selectedClaim,
  readState,
}: {
  workspaceId: number;
  selectedClaim: PTLInstitutionalClaim | null;
  readState: PTLPillarProfileReadState | null;
}) {
  const regionalTime = useClaimOperationsRegionalTime();
  const projection = readState?.evidenceDependencies;
  const evidence = projection?.evidence;
  const marketResponse = readState?.marketContext;
  const market = detailRecord(marketResponse?.market_context);
  const dependencies = projection?.dependencies;
  const href = exactClaimInternalHref(workspaceId, selectedClaim);
  const dependencyCount = dependencies?.relationship_edges_total ??
    (dependencies ? (dependencies.depends_on?.length ?? 0) + (dependencies.supports?.length ?? 0) + (dependencies.consumed_by?.length ?? 0) : null);
  const dependencyTopics = [
    ...(dependencies?.depends_on ?? []).slice(0, 2).map((item) => "Depends on " + displayLabel(detailRecord(item).target_name ?? detailRecord(item).target ?? detailRecord(item).label)),
    ...(dependencies?.supports ?? []).slice(0, 2).map((item) => "Supports " + displayLabel(detailRecord(item).target_name ?? detailRecord(item).target ?? detailRecord(item).label)),
  ].slice(0, 3);

  return (
    <section id="evidence-market-dependencies" aria-labelledby="evidence-market-dependencies-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="evidence-market-dependencies-heading" className="text-sm font-semibold text-slate-950">Evidence, Market & Dependencies</h2>
          <p className="mt-1 text-xs leading-5 text-slate-600">A decision summary of Registry coverage, market context and the claim&apos;s mapped relationships. Source records, vintages and full relationship lineage remain in Claim Internal View.</p>
        </div>
        <StatusPill>Canonical source summaries</StatusPill>
      </div>
      {!selectedClaim ? (
        <p className="mt-3 text-xs text-slate-600">No exact subject-linked claim is available.</p>
      ) : readState?.loading ? (
        <p role="status" className="mt-3 text-xs text-slate-500">Loading selected-claim evidence and context…</p>
      ) : (
        <>
          <div className="mt-4 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">Registry population</div>
              <div className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{summaryValue(evidence?.observed_registry_object_count ?? evidence?.reference_count)}</div>
              <div className="mt-1 text-[10px] text-slate-500">Observed objects in this claim snapshot</div>
            </div>
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">Required support</div>
              <div className="mt-1 text-xl font-semibold tabular-nums text-slate-950">
                {evidence?.matched_required_requirement_count == null || evidence?.required_requirement_count == null
                  ? "Not reported"
                  : evidence.matched_required_requirement_count + " / " + evidence.required_requirement_count}
              </div>
              <div className="mt-1 text-[10px] text-slate-500">{summaryValue(evidence?.missing_required_requirement_count, "Missing count not reported")} missing requirements</div>
            </div>
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">Evidence eligibility</div>
              <div className="mt-1 text-sm font-semibold text-slate-950">{displayLabel(evidence?.evidence_quality, "Quality not reported")}</div>
              <div className="mt-1 text-[10px] text-slate-500">{displayLabel(evidence?.freshness_status, "Freshness not reported")}</div>
            </div>
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">Canonical dependencies</div>
              <div className="mt-1 text-xl font-semibold tabular-nums text-slate-950">{summaryValue(dependencyCount)}</div>
              <div className="mt-1 text-[10px] text-slate-500">Reported relationships for this snapshot</div>
            </div>
          </div>
          <div className="mt-3 grid gap-3 lg:grid-cols-2">
            <article className="rounded-xl border border-slate-200 bg-slate-50/60 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-semibold text-slate-900">Market Environment</h3>
                <StatusPill tone={marketResponse?.availability === "AVAILABLE" ? "green" : "slate"}>{displayLabel(marketResponse?.availability, "Not available")}</StatusPill>
              </div>
              <div className="mt-2 grid gap-2 sm:grid-cols-2">
                <div className="rounded-lg bg-white p-2"><div className="text-[9px] text-slate-500">Scope</div><div className="mt-1 text-xs font-semibold text-slate-900">{displayLabel(market.market_scope_code)}</div></div>
                <div className="rounded-lg bg-white p-2"><div className="text-[9px] text-slate-500">Claim period</div><div className="mt-1 text-xs font-semibold text-slate-900">{summaryPeriod({start:market.period_start,end:market.period_end}, regionalTime)}</div></div>
                <div className="rounded-lg bg-white p-2"><div className="text-[9px] text-slate-500">Observation references</div><div className="mt-1 text-xs font-semibold text-slate-900">{summaryValue(market.observation_reference_count, "Not reported")}</div></div>
                <div className="rounded-lg bg-white p-2"><div className="text-[9px] text-slate-500">Environment states</div><div className="mt-1 text-xs font-semibold text-slate-900">{summaryValue(market.environment_state_reference_count, "Not reported")}</div></div>
              </div>
              {readState?.marketContextError ? <p className="mt-2 text-[10px] leading-4 text-amber-900">{readState.marketContextError.message}</p> : null}
              {marketResponse?.notice ? <p className="mt-2 text-[10px] leading-4 text-slate-500">{formatPresentationText(marketResponse.notice)}</p> : null}
            </article>
            <article className="rounded-xl border border-slate-200 bg-slate-50/60 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-semibold text-slate-900">Cross-pillar relationships</h3>
                <StatusPill>{displayLabel(dependencies?.availability ?? "NOT_REPORTED")}</StatusPill>
              </div>
              {dependencies?.relationship_summary ? <p className="mt-2 text-xs leading-5 text-slate-700">{formatPresentationText(dependencies.relationship_summary)}</p> : null}
              {dependencyTopics.length ? (
                <ul className="mt-2 space-y-1">
                  {dependencyTopics.map((topic, index) => <li key={index} className="rounded-lg bg-white px-2.5 py-2 text-[10px] text-slate-700">{topic}</li>)}
                </ul>
              ) : <p className="mt-2 text-xs text-slate-600">No relationship summary was returned for this exact snapshot.</p>}
              {dependencies?.relationship_edges_truncated ? <p className="mt-2 text-[9px] text-amber-900">The canonical relationship projection is bounded.</p> : null}
            </article>
          </div>
          {evidence?.notice ? <p className="mt-2 text-[10px] leading-4 text-slate-500">{formatPresentationText(evidence.notice)}</p> : null}
          <details className="mt-3 rounded-xl border border-slate-200 bg-slate-50/60">
            <summary className="cursor-pointer px-3 py-3 text-xs font-semibold text-slate-800">
              Historical context · five synchronized tracks
            </summary>
            <div className="border-t border-slate-200 p-2">
              <PTLHistoricalIntelligenceSection workspaceId={workspaceId} selectedClaim={selectedClaim} readState={readState} />
            </div>
          </details>
          {href ? <div className="mt-4 flex justify-end"><Link href={href} className="inline-flex rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white">Open evidence, market context & dependencies</Link></div> : null}
        </>
      )}
    </section>
  );
}

function PTLHistoricalIntelligenceSection({
  workspaceId,
  selectedClaim,
  readState,
}: {
  workspaceId: number;
  selectedClaim: PTLInstitutionalClaim | null;
  readState: PTLPillarProfileReadState | null;
}) {
  const regionalTime = useClaimOperationsRegionalTime();
  const historical = readState?.historical;
  const tracks = historical?.tracks;
  const eligible = selectedClaim &&
    String(selectedClaim.lifecycle ?? "").toUpperCase() === "LOCKED" &&
    String(selectedClaim.visibility ?? "").toUpperCase() === "PUBLIC";
  const href = exactClaimInternalHref(workspaceId, selectedClaim);
  const percent = (value: number | null | undefined) => value == null ? "Not reported" : (value * 100).toFixed(1) + "%";
  const metric = (label: string, value: string, detail: string) => (
    <div className="rounded-lg border border-slate-200 bg-white p-3">
      <div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-sm font-semibold text-slate-950">{value}</div>
      <div className="mt-1 text-[10px] leading-4 text-slate-500">{detail}</div>
    </div>
  );

  return (
    <section className="mt-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5" aria-labelledby="historical-profile-intelligence-heading">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="historical-profile-intelligence-heading" className="text-sm font-semibold text-slate-950">Historical context</h2>
          <p className="mt-1 text-xs leading-5 text-slate-600">A compact view of the historical tracks available for this selected claim. Detailed observations and the complete activity register remain in Claim Internal View.</p>
        </div>
        <StatusPill>PTL historical read</StatusPill>
      </div>
      {!selectedClaim ? <p className="mt-3 text-xs text-slate-600">No exact subject-linked claim is selected.</p>
      : !eligible ? <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">Historical source access currently requires a LOCKED / PUBLIC claim. The claim remains available in Claim Governance.</p>
      : readState?.loading ? <p role="status" className="mt-3 text-xs text-slate-500">Loading historical summary…</p>
      : readState?.historicalError ? <p role="status" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">{readState.historicalError.message}</p>
      : !historical || !tracks ? <p className="mt-3 text-xs text-slate-600">No historical projection was returned for this claim.</p>
      : (
        <>
          <div className="mt-3 flex flex-wrap gap-2">
            <StatusPill tone={historical.canonical_snapshot.provenance_status === "CURRENT_HASH_MATCH" ? "green" : "slate"}>{displayLabel(historical.canonical_snapshot.provenance_status, "Provenance not reported")}</StatusPill>
            <StatusPill>Claim {historical.claim.claim_id}</StatusPill>
            <StatusPill>{displayLabel(historical.time_axis.chronology_precision)}</StatusPill>
          </div>
          <div className="mt-3 rounded-lg bg-slate-50 p-3 text-[10px] leading-5 text-slate-700">
            <span className="font-semibold">Claim period:</span> {summaryPeriod({ start: historical.time_axis.claim_period_start, end: historical.time_axis.claim_period_end }, regionalTime)}.
            <p className="mt-1 text-[10px] leading-4 text-slate-500">{formatPresentationText(historical.time_axis.mixed_timestamp_qualification_notice)}</p>
          </div>
          <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
            {metric("Market-state history", displayLabel(tracks.market_state.status), tracks.market_state.points.length + " point-in-time states returned")}
            {metric("Strategy performance", displayLabel(tracks.strategy_performance.status), tracks.strategy_performance.return_series.length + " return observations · " + (tracks.strategy_performance.capital_base_observations?.point_count ?? 0) + " capital observations")}
            {metric("Drawdown & recovery", displayLabel(tracks.drawdown_recovery.status), tracks.drawdown_recovery.series.length + " canonical series returned")}
            {metric("Material events", displayLabel(tracks.material_events.status), tracks.material_events.source_evidence_observation_count + " evidence · " + tracks.material_events.source_metric_report_count + " source metrics · " + tracks.material_events.analytical_output_change_count + " analytical changes")}
            {metric("Evidence coverage", percent(tracks.evidence_coverage.required_evidence_coverage_ratio), tracks.evidence_coverage.required_requirement_count == null ? "Requirement coverage denominator not reported" : tracks.evidence_coverage.missing_required_requirement_count + " of " + tracks.evidence_coverage.required_requirement_count + " requirements missing")}
          </div>
          <div className="mt-3 flex flex-wrap gap-2 text-[10px] text-slate-500">
            <span>Registered evidence: {tracks.evidence_coverage.registered_evidence_count ?? "Not reported"}</span>
            <span>·</span>
            <span>Eligible evidence: {tracks.evidence_coverage.eligible_evidence_count ?? "Not reported"}</span>
            <span>·</span>
            <span>Observed period: {summaryPeriod({start:tracks.evidence_coverage.observed_period_start,end:tracks.evidence_coverage.observed_period_end}, regionalTime)}</span>
          </div>
          {(tracks.market_state.status === "AVAILABLE" || tracks.strategy_performance.status === "AVAILABLE" || tracks.drawdown_recovery.status === "AVAILABLE") ? (
            <p className="mt-2 text-[9px] leading-4 text-slate-500">Only the statuses and source-owned counts returned by the historical projection are shown here. PTL does not reconstruct return, drawdown or recovery values.</p>
          ) : null}
          {href ? <div className="mt-4 flex justify-end"><Link href={href} className="inline-flex rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white">Open historical detail in Claim Internal View</Link></div> : null}
        </>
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
  const claimKey = [workspaceId, subjectId, claims.map((item) => String(item.claim_id) + ":" + String(item.version_number)).join(",")].join("|");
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
    const validClaims = claims.filter((claim) => claim.claim_id !== null && claim.claim_id > 0 && claim.version_number > 0);
    const boundedClaims = validClaims.slice(0, 50);
    const sequence = sequenceRef.current + 1;
    sequenceRef.current = sequence;
    const activeKey = claimKey;
    setLoadState({ key: activeKey, rows: [], loading: true, loaded: false, truncated: validClaims.length > boundedClaims.length || mayHaveMore, failure: "" });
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
          else investigationsError = "Returned investigation detail did not match this exact subject and claim.";
        } else {
          investigationsError = ordinaryResult.reason instanceof Error
            ? ordinaryResult.reason.message : "Authorized IIS case detail is unavailable.";
        }
        let temporal: PTLInstitutionalClaimVersionInvestigationTimeline | null = null;
        let temporalError: string | null = null;
        if (temporalResult.status === "fulfilled") {
          const value = temporalResult.value;
          if (value.workspace_id === workspaceId && value.subject_id === subjectId &&
              value.claim_id === claimId && value.version_number === version &&
              value.pillar_number === claim.pillar_number) temporal = value;
          else temporalError = "Returned temporal detail did not match this exact subject, claim and pillar.";
        } else {
          temporalError = temporalResult.reason instanceof Error
            ? temporalResult.reason.message : "The separately authorized temporal projection is unavailable.";
        }
        return { claim, investigations, investigationsError, temporal, temporalError };
      }));
      collected.push(...results);
      if (sequenceRef.current === sequence) {
        setLoadState((previous) => previous?.key === activeKey ? { ...previous, rows: [...collected] } : previous);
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
          ? "The IIS read is bounded to 50 mapped claims; additional candidates may remain in Claim Operations."
          : "",
      });
    }
  };

  const caseCount = rows.reduce((sum, row) => sum + (row.investigations?.investigation_count ?? 0), 0);
  const temporalRecordCount = rows.reduce((sum, row) => sum + (row.temporal?.investigations ?? []).reduce((count, item) => count + item.temporal_records.length, 0), 0);
  const windowCount = rows.reduce((sum, row) => sum + (row.temporal?.investigations ?? []).reduce((count, item) => count + item.episode_windows.length, 0), 0);

  return (
    <section id="investigations" aria-labelledby="investigations-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="investigations-heading" className="text-sm font-semibold text-slate-950">Investigations</h2>
          <p className="mt-1 text-xs leading-5 text-slate-600">Summary of authorized IIS case and pre/during/post-event context. Full findings and temporal records remain in their canonical claim and investigation views.</p>
        </div>
        <StatusPill>IIS · purpose-bound read</StatusPill>
      </div>
      {!claims.length ? (
        <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">No subject-linked claims were returned for this pillar.</div>
      ) : (
        <div className="mt-4 space-y-3">
          <div className="rounded-lg border border-slate-200 p-3">
            <label className="block text-[10px] font-semibold text-slate-800">
              Investigation access purpose
              <input value={purpose} onChange={(event) => setPurpose(event.target.value)} minLength={8} maxLength={2000} placeholder="State the legitimate reason for reviewing IIS findings and temporal history for these mapped claims." className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-normal" />
            </label>
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
              <span className="text-[9px] text-slate-500">{claims.length} mapped claims · each access check is independent</span>
              <button type="button" onClick={() => void readAllClaims()} disabled={loading || loaded || purpose.trim().length < 8} className="rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50">
                {loading ? "Checking " + rows.length + " / " + Math.min(claims.length, 50) + " claims…" : loaded ? "IIS summaries loaded" : "Load authorized investigation summaries"}
              </button>
            </div>
          </div>
          {failure ? <div role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-[10px] leading-5 text-amber-950">{formatPresentationText(failure)}</div> : null}
          {truncated ? <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-[10px] leading-5 text-amber-950">The mapped claim scan is bounded. This request reads at most 50 mapped records; additional candidates may remain in Claim Operations.</div> : null}
          {loading && !rows.length ? <div role="status" className="text-xs text-slate-500"><LoaderCircle className="mr-2 inline h-4 w-4 animate-spin" aria-hidden="true" /> Rechecking IIS READ and READ_TEMPORAL for mapped claims…</div> : null}
          {loaded ? (
            <div className="grid gap-2 grid-cols-2 sm:grid-cols-4">
              {([
                ["Authorized cases", caseCount],
                ["Claims checked", rows.length],
                ["Temporal windows", windowCount],
                ["Temporal records", temporalRecordCount],
              ] as const).map(([label, count]) => (
                <div key={label} className="rounded-lg border border-slate-200 p-3">
                  <div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">{label}</div>
                  <div className="mt-1 text-base font-semibold tabular-nums text-slate-950">{count}</div>
                </div>
              ))}
            </div>
          ) : null}
          {rows.map((row) => {
            const href = exactClaimInternalHref(workspaceId, row.claim);
            const cases = row.investigations?.investigations ?? [];
            const temporalCases = row.temporal?.investigations ?? [];
            const findings = cases.reduce((sum, item) => sum + item.findings.length, 0);
            const remediations = cases.reduce((sum, item) => sum + item.remediations.length, 0);
            const events = cases.reduce((sum, item) => sum + item.events.length, 0);
            const records = temporalCases.reduce((sum, item) => sum + item.temporal_records.length, 0);
            return (
              <article key={String(row.claim.claim_id) + ":" + String(row.claim.version_number)} className="rounded-xl border border-slate-200 p-3">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h3 className="text-xs font-semibold text-slate-900">{formatPresentationText(row.claim.name)}</h3>
                    <p className="mt-0.5 text-[9px] text-slate-500">Claim {row.claim.claim_number ?? row.claim.claim_id}</p>
                  </div>
                  <div className="flex flex-wrap gap-1">
                    <StatusPill tone={row.investigations?.investigation_count ? "green" : "slate"}>{displayLabel(row.investigations?.availability ?? "READ_UNAVAILABLE")}</StatusPill>
                    <StatusPill tone={row.temporal?.investigation_count ? "green" : "amber"}>{displayLabel(row.temporal?.availability ?? "READ_TEMPORAL_UNAVAILABLE")}</StatusPill>
                  </div>
                </div>
                {row.investigationsError ? <p className="mt-2 text-[9px] leading-4 text-amber-900">Case read: {formatPresentationText(row.investigationsError)}</p> : null}
                {row.temporalError ? <p className="mt-1 text-[9px] leading-4 text-amber-900">Temporal read: {formatPresentationText(row.temporalError)}</p> : null}
                {cases.length || temporalCases.length ? (
                  <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                    <div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] text-slate-500">Cases</div><div className="text-sm font-semibold">{cases.length}</div></div>
                    <div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] text-slate-500">Findings</div><div className="text-sm font-semibold">{findings}</div></div>
                    <div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] text-slate-500">Remediation items</div><div className="text-sm font-semibold">{remediations}</div></div>
                    <div className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] text-slate-500">Event / temporal records</div><div className="text-sm font-semibold">{events + records}</div></div>
                  </div>
                ) : <p className="mt-2 text-[10px] text-slate-600">No authorized IIS cases or temporal records were returned for this claim.</p>}
                {(cases.length || temporalCases.length) ? (
                  <p className="mt-2 text-[9px] leading-4 text-slate-500">
                    Case titles, findings, evidence records and pre/during/post chronology remain in the canonical investigation and claim views. This pillar profile shows only authorized availability and aggregate counts.
                  </p>
                ) : null}
                <div className="mt-3 flex justify-end">{href ? <Link href={href} className="inline-flex rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white">Open claim internal view</Link> : null}</div>
              </article>
            );
          })}
          {!rows.length && loaded ? <p className="text-xs text-slate-600">No mapped claims were returned by the authorized IIS read.</p> : null}
        </div>
      )}
    </section>
  );
}

type PTLPillarSourcePeriodExplorerProps = {
  evidenceItems: TimelineEventRecord[];
  events: PTLInstitutionalClaimVersionTimelineEvent[];
  marketObservations: Array<Record<string, unknown>>;
  declaredPeriod?: Record<string, unknown>;
  evidenceTruncated?: boolean;
  marketObservationsTruncated?: boolean;
  eventsTruncated?: boolean;
};

type PTLPillarSourcePeriodRow = {
  key: string;
  track: "CEI_EVIDENCE" | "TEMPORAL_TRUST" | "MARKET_ENVIRONMENT";
  timelineItem: TimelineEventRecord;
  title: string;
  summary: string;
  sourceTime: string;
  sourceBasis: string;
  relation: "BEFORE" | "DURING" | "AFTER" | "UNCLASSIFIED";
  sortKey: number | null;
  searchText: string;
  evidence?: TimelineEventRecord;
  event?: PTLInstitutionalClaimVersionTimelineEvent;
  market?: Record<string, unknown>;
};

function sourceChronologySortKey(value: string): number | null {
  if (!value) return null;
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    const parsedDate = Date.parse(value + "T00:00:00Z");
    return Number.isNaN(parsedDate) ? null : parsedDate;
  }
  if (!/(Z|[+-]\d{2}:\d{2})$/i.test(value)) return null;
  const parsedInstant = Date.parse(value);
  return Number.isNaN(parsedInstant) ? null : parsedInstant;
}

function PTLPillarSourcePeriodExplorer({
  evidenceItems,
  events,
  marketObservations,
  declaredPeriod,
  evidenceTruncated = false,
  marketObservationsTruncated = false,
  eventsTruncated = false,
}: PTLPillarSourcePeriodExplorerProps) {
  const regionalTime = useClaimOperationsRegionalTime();
  const timeZone = regionalTime.timezone || "UTC";
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const pageSize = 50;

  const timelineItems = useMemo<TimelineEventRecord[]>(() => [
    ...evidenceItems,
    ...events.map((event) => {
      const effectiveEventTime = event.timestamp_basis === "EFFECTIVE_AT" ? event.effective_at : null;
      const observedEventTime = event.timestamp_basis === "OBSERVED_AT" ? event.observed_at : null;
      return {
        item_id: event.event_id,
        event_id: event.event_id,
        title: event.event_type,
        display_summary: event.event_type.replaceAll("_", " "),
        text: [event.source_type, event.materiality, event.trigger_family].filter(Boolean).join(" "),
        status: event.materiality,
        event_kind: event.event_type,
        source_system_id: event.source_type,
        source_event_time: effectiveEventTime,
        source_observed_at: observedEventTime,
        timestamp_basis: event.timestamp_basis,
        temporal_basis: "SOURCE_EVENT",
      };
    }),
    ...marketObservations.map((observation, index) => ({
      item_id: String(observation.observation_id ?? observation.id ?? index),
      title: String(observation.series_name ?? observation.series_code ?? "Market observation"),
      display_summary: String(observation.series_name ?? observation.series_code ?? "Market observation"),
      text: [
        observation.provider_name, observation.dataset_name, observation.dimension_name,
        observation.value, observation.unit, observation.temporal_availability_basis,
      ].filter(Boolean).join(" "),
      status: String(observation.temporal_availability_basis ?? "MARKET_OBSERVATION"),
      event_kind: "MARKET_OBSERVATION",
      evidence_type: "MARKET_OBSERVATION",
      source_system_id: String(observation.provider_code ?? observation.provider_name ?? "MARKET_ENVIRONMENT"),
      evidence_period_start: observation.period == null ? null : String(observation.period),
      evidence_period_end: observation.period_end == null
        ? (observation.period == null ? null : String(observation.period))
        : String(observation.period_end),
      temporal_basis: "SOURCE_OBSERVATION_PERIOD",
    })),
  ], [evidenceItems, events, marketObservations]);

  const window = useMemo(
    () => buildTimelineWindow(declaredPeriod, fromDate, toDate, timeZone),
    [declaredPeriod, fromDate, toDate, timeZone],
  );
  const periodCounts = useMemo(
    () => countTimelinePeriodRelations(timelineItems, window, timeZone),
    [timelineItems, window, timeZone],
  );

  const rows = useMemo<PTLPillarSourcePeriodRow[]>(() => {
    const evidenceRows = evidenceItems.map((item, index): PTLPillarSourcePeriodRow => {
      const sourceTime = String(
        item.source_event_time ?? item.source_observed_at ??
        item.evidence_period_start ?? item.evidence_period_end ?? "",
      );
      const sortTime = String(
        item.source_event_time_utc ?? item.source_event_time ??
        item.source_observed_at_utc ?? item.source_observed_at ??
        item.evidence_period_start_utc ?? item.evidence_period_start ??
        item.evidence_period_end_utc ?? item.evidence_period_end ?? "",
      );
      const sourceBasis = item.source_event_time ? "Source event time"
        : item.source_observed_at ? "Source observation time"
          : item.evidence_period_start || item.evidence_period_end ? "Evidence period" : "Source time not supplied";
      const title = formatPresentationText(item.title ?? item.evidence_type ?? "Evidence record", "Evidence record");
      const rawSummary = item.display_summary ?? item.summary ?? item.text ?? item.status;
      const summary = typeof rawSummary === "string" && rawSummary.trim()
        ? formatPresentationText(rawSummary).slice(0, 240)
        : "Evidence record linked to this selected claim.";
      return {
        key: "CEI:" + String(item.item_id ?? item.event_id ?? index),
        track: "CEI_EVIDENCE",
        timelineItem: item,
        title,
        summary,
        sourceTime,
        sourceBasis,
        relation: classifyTimelineItem(item, window, timeZone),
        sortKey: sourceChronologySortKey(sortTime),
        searchText: [
          title, summary, item.source_system_id, item.source_schema_version,
          item.evidence_type, item.status, item.event_kind, item.qualification,
          ...(Array.isArray(item.requirement_ids) ? item.requirement_ids : []),
        ].filter(Boolean).join(" ").toLowerCase(),
        evidence: item,
      };
    });

    const eventRows = events.map((event, index): PTLPillarSourcePeriodRow => {
      const timelineItem = timelineItems[evidenceItems.length + index];
      const sourceTime = event.timestamp_basis === "EFFECTIVE_AT"
        ? event.effective_at ?? ""
        : event.observed_at ?? "";
      const sourceBasis = sourceTime
        ? event.timestamp_basis === "EFFECTIVE_AT" ? "Effective time" : "Observed time"
        : "Source time not supplied";
      return {
        key: "TT:" + event.event_id,
        track: "TEMPORAL_TRUST",
        timelineItem,
        title: displayLabel(event.event_type),
        summary: displayLabel(event.trigger_family ?? event.materiality, "Temporal Trust event recorded for this claim."),
        sourceTime,
        sourceBasis,
        relation: classifyTimelineItem(timelineItem, window, timeZone),
        sortKey: sourceChronologySortKey(sourceTime),
        searchText: [
          event.event_type, event.source_type, event.materiality,
          event.trigger_family, event.revalidation_scope, ...event.affected_pillars,
        ].filter(Boolean).join(" ").toLowerCase(),
        event,
      };
    });

    const marketRows = marketObservations.map((observation, index): PTLPillarSourcePeriodRow => {
      const timelineItem = timelineItems[evidenceItems.length + events.length + index];
      const sourceTime = String(observation.period ?? "");
      return {
        key: "ME:" + String(observation.observation_id ?? observation.id ?? index),
        track: "MARKET_ENVIRONMENT",
        timelineItem,
        title: formatPresentationText(observation.series_name ?? observation.series_code ?? "Market observation", "Market observation"),
        summary: formatPresentationText([
          observation.provider_name ?? observation.provider_code,
          observation.value == null ? null : String(observation.value) + (observation.unit ? " " + String(observation.unit) : ""),
        ].filter(Boolean).join(" · ") || "Market observation available for this claim period."),
        sourceTime,
        sourceBasis: observation.period_end && observation.period_end !== observation.period
          ? "Observation reference period"
          : "Observation date",
        relation: classifyTimelineItem(timelineItem, window, timeZone),
        sortKey: sourceChronologySortKey(sourceTime),
        searchText: [
          observation.provider_name, observation.provider_code, observation.dataset_name,
          observation.dimension_name, observation.dimension_code, observation.series_name,
          observation.series_code, observation.value, observation.unit,
          observation.temporal_availability_basis, observation.release_name,
        ].filter(Boolean).join(" ").toLowerCase(),
        market: observation,
      };
    });

    return [...evidenceRows, ...eventRows, ...marketRows].sort((a, b) => {
      if (a.sortKey === null && b.sortKey === null) return 0;
      if (a.sortKey === null) return 1;
      if (b.sortKey === null) return -1;
      return a.sortKey - b.sortKey;
    });
  }, [evidenceItems, events, marketObservations, timelineItems, window, timeZone]);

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
  const trackLabel = (track: PTLPillarSourcePeriodRow["track"]) =>
    track === "CEI_EVIDENCE" ? "Claim evidence" : track === "TEMPORAL_TRUST" ? "Temporal Trust" : "Market Environment";
  const relationLabel = (relation: PTLPillarSourcePeriodRow["relation"]) =>
    relation === "DURING" ? "During period" : relation === "BEFORE" ? "Before period" : relation === "AFTER" ? "After period" : "Unclassified";
  const truncated = evidenceTruncated || marketObservationsTruncated || eventsTruncated;

  return (
    <section className="mt-4 rounded-xl border border-slate-200 bg-slate-50/60 p-3" data-testid="ptl-pillar-source-period-explorer">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-slate-950">Unified evidence & events timeline</h3>
          <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-600">One source chronology combining CEI evidence observations, Temporal Trust events and Market Environment observations for the selected claim.</p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <StatusPill>{evidenceItems.length} evidence records</StatusPill>
          <StatusPill tone="violet">{events.length} trust events</StatusPill>
          <StatusPill>{marketObservations.length} market observations</StatusPill>
        </div>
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
          <p className="text-[9px] leading-4 text-slate-500">Empty boundaries use this selected claim&apos;s Market Environment period. Workspace timezone: {timeZone}. Inclusive boundaries; chronology does not establish causation.</p>
          {hasCustomWindow ? <button type="button" onClick={reset} className="rounded-md border border-slate-300 px-2.5 py-1.5 text-[9px] font-semibold text-slate-700 hover:bg-slate-50">Reset to claim period</button> : null}
        </div>
        {!window.valid ? <p role="status" className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[10px] leading-4 text-amber-900">{window.issue ?? "The selected source period is not valid."} Period classification is unclassified until both boundaries can be established.</p> : null}
      </div>
      <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
        {([
          ["Before", periodCounts.before], ["During", periodCounts.during],
          ["After", periodCounts.after], ["Unclassified", periodCounts.unclassified],
        ] as const).map(([label, count]) => (
          <div key={label} className="rounded-lg border border-slate-200 bg-white p-2.5">
            <div className="text-[9px] uppercase tracking-wide text-slate-500">{label}</div>
            <div className="mt-1 text-base font-semibold tabular-nums text-slate-900">{count}</div>
          </div>
        ))}
      </div>
      {(truncated || periodCounts.unclassified > 0) ? (
        <p className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[9px] leading-4 text-amber-900">
          {truncated ? "One or more source projections are bounded; additional records may exist. " : ""}
          {periodCounts.unclassified > 0 ? String(periodCounts.unclassified) + " record(s) cannot be placed reliably from their source timestamps and reference periods. " : ""}
          Missing or timezone-unqualified time is not replaced with ingestion time.
        </p>
      ) : null}
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
        <label className="min-w-0 flex-1">
          <span className="sr-only">Search evidence and events</span>
          <input value={query} onChange={(event) => { setQuery(event.target.value); setPage(0); }} placeholder="Search evidence, events, sources or market series" className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800" />
        </label>
        <span className="text-[9px] text-slate-500">{filtered.length} matching · {rows.length} returned</span>
      </div>
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        {pageRows.map((row) => (
          <article key={row.key} className="rounded-lg border border-slate-200 bg-white p-3">
            <div className="flex flex-wrap items-center gap-2">
              <StatusPill tone={row.track === "TEMPORAL_TRUST" ? "violet" : row.track === "CEI_EVIDENCE" ? "green" : "slate"}>{trackLabel(row.track)}</StatusPill>
              <span className="min-w-0 flex-1 text-xs font-semibold text-slate-900">{displayLabel(row.title)}</span>
              <StatusPill tone={row.relation === "UNCLASSIFIED" ? "amber" : row.relation === "DURING" ? "green" : "slate"}>{relationLabel(row.relation)}</StatusPill>
            </div>
            <p className="mt-2 text-xs leading-5 text-slate-700">{formatPresentationText(row.summary)}</p>
            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-slate-500">
              <span>{row.sourceBasis}: {displayTime(row.sourceTime)}</span>
              {row.evidence?.source_system_id ? <span>Source: {displayLabel(row.evidence.source_system_id)}</span> : null}
              {row.market?.provider_name ? <span>Provider: {formatPresentationText(row.market.provider_name)}</span> : null}
              {row.event ? <span>{displayLabel(row.event.materiality)} · {row.event.timestamp_basis === "EFFECTIVE_AT" ? "Effective" : "Observed"}</span> : null}
            </div>
            {row.market ? (
              <div className="mt-2 text-[10px] text-slate-500">
                {row.market.release_published_at ? "Published " + displayTime(String(row.market.release_published_at)) : "Publication time not supplied"}
                {row.market.release_vintage_date ? " · Vintage " + formatPresentationText(row.market.release_vintage_date) : ""}
              </div>
            ) : null}
          </article>
        ))}
        {!pageRows.length ? <div className="rounded-lg border border-dashed border-slate-200 p-3 text-xs text-slate-600">No source records match the search. Unavailable or unreturned records are not inferred.</div> : null}
      </div>
      <div className="mt-3 flex items-center justify-between gap-2">
        <span className="text-[9px] text-slate-500">Showing {filtered.length ? safePage * pageSize + 1 : 0}–{Math.min(filtered.length, (safePage + 1) * pageSize)} of {filtered.length} records</span>
        <div className="flex gap-2">
          <button type="button" onClick={() => setPage((value) => Math.max(0, value - 1))} disabled={safePage === 0} className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-[9px] font-semibold text-slate-700 disabled:opacity-40">Previous</button>
          <button type="button" onClick={() => setPage((value) => Math.min(pageCount - 1, value + 1))} disabled={safePage >= pageCount - 1} className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-[9px] font-semibold text-slate-700 disabled:opacity-40">Next</button>
        </div>
      </div>
    </section>
  );
}

function PTLPillarCEISummaryLists({ readState }: { readState: PTLPillarProfileReadState | null }) {
  const regionalTime = useClaimOperationsRegionalTime();
  const formatCeiText = (value: unknown, fallback = "") =>
    formatPresentationText(formatClaimOperationsText(value, regionalTime), fallback);
  const summary = readState?.claimEvidenceSummary ?? null;
  if (readState?.claimEvidenceSummaryError && !summary) {
    return <div role="status" className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950" data-testid="ptl-cei-summary-unavailable">{formatCeiText(readState.claimEvidenceSummaryError.message)}</div>;
  }
  if (!summary) {
    return <div className="mt-4 rounded-lg border border-dashed border-slate-200 bg-slate-50 p-3 text-xs leading-5 text-slate-600" data-testid="ptl-cei-summary-unavailable">Canonical grouped CEI summaries have not been returned for this selected claim.</div>;
  }

  const cei = detailRecord(summary.claim_evidence_intelligence);
  const groups = detailRecord(cei.groups);
  const assessment = detailRecord(groups.assessment);
  const questions = detailRecord(assessment.questions);
  const decision = detailRecord(assessment.decision_summary);
  const decisionIntelligence = detailRecord(groups.decision_intelligence);
  const evidenceQuality = detailRecord(groups.evidence_quality);
  const continuousAssurance = detailRecord(groups.continuous_assurance);
  const actionGroup = detailRecord(continuousAssurance.follow_up_actions);
  const revalidation = detailRecord(continuousAssurance.revalidation);
  const question = questions.effective_decision_question ?? questions.canonical_question ?? questions.submitted_question;
  const stateLabel = displayLabel(decision.state ?? cei.availability);
  const sections: Array<{ key: string; title: string; section: Record<string, unknown>; fallback: string }> = [
    { key: "key-findings", title: "Key findings", section: detailRecord(decisionIntelligence.key_findings), fallback: "No key findings were supplied in this CEI projection." },
    { key: "supporting-findings", title: "Supporting findings", section: detailRecord(decisionIntelligence.supporting_findings), fallback: "No supporting findings were supplied in this CEI projection." },
    { key: "weaknesses-limitations", title: "Weaknesses / limitations", section: detailRecord(evidenceQuality.weaknesses_limitations), fallback: "No weaknesses or limitations were supplied in this CEI projection." },
    { key: "observed-controls", title: "Observed controls", section: detailRecord(evidenceQuality.observed_controls), fallback: "No observed control items were supplied in this CEI projection." },
    { key: "observed-risks", title: "Observed risks", section: detailRecord(evidenceQuality.observed_risks), fallback: "No observed risk items were supplied in this CEI projection." },
    { key: "revalidation-impacts", title: "Revalidation impacts", section: detailRecord(continuousAssurance.revalidation_impact), fallback: "No revalidation impact items were supplied for this claim." },
    { key: "next-actions", title: "Next actions", section: actionGroup, fallback: "No next actions were supplied for this claim." },
    { key: "trust-drivers", title: "Trust drivers", section: detailRecord(continuousAssurance.trust_drivers), fallback: "No trust driver items were supplied for this claim." },
    { key: "revalidation-triggers", title: "Revalidation triggers", section: detailRecord(continuousAssurance.revalidation_triggers), fallback: "No revalidation trigger items were supplied for this claim." },
  ];

  return (
    <section className="mt-4 rounded-xl border border-slate-200 bg-slate-50/60 p-3" data-testid="ptl-cei-summary-groups">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-950">Claim Evidence Intelligence</h3>
          <p className="mt-1 text-[11px] leading-5 text-slate-600">Summary lists from the authoritative CEI projection for this selected claim. Full assessment detail remains in Claim Internal View.</p>
        </div>
        <StatusPill tone={cei.availability === "AVAILABLE" ? "green" : "amber"}>{displayLabel(cei.availability)}</StatusPill>
      </div>
      {cei.availability !== "AVAILABLE" ? (
        <p role="status" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[11px] leading-5 text-amber-950">{cei.notice ? formatCeiText(cei.notice) : "The canonical CEI groups are not available for this claim's current state. Missing CEI data is not a negative assessment."}</p>
      ) : (
        <>
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            <div className="rounded-lg border border-slate-200 bg-white p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-[11px] font-semibold text-slate-900">Assessment</h4>
                <StatusPill>{stateLabel}</StatusPill>
              </div>
              {decision.title ? <p className="mt-1 text-xs font-semibold text-slate-900">{formatCeiText(decision.title)}</p> : null}
              {decision.summary ? <p className="mt-1 text-[11px] leading-5 text-slate-600">{formatCeiText(decision.summary)}</p> : null}
              {question ? <p className="mt-2 border-t border-slate-100 pt-2 text-[11px] leading-5 text-slate-700"><span className="font-semibold">Effective claim question:</span> {formatCeiText(question)}</p> : null}
              {questions.alignment_state ? <p className="mt-1 text-[10px] text-slate-500">Question alignment: {displayLabel(questions.alignment_state)}</p> : null}
              {questions.alignment_limitation ? <p className="mt-1 text-[10px] leading-5 text-slate-500">{formatCeiText(questions.alignment_limitation)}</p> : null}
              <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-slate-500">
                <span>{summaryValue(decision.evaluated_applicable_requirement_count, "Not reported")} assessed</span>
                <span>{summaryValue(decision.applicable_requirement_count, "Not reported")} applicable</span>
                <span>{summaryValue(decision.observed_registry_object_count, "Not reported")} Registry objects</span>
              </div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-white p-3">
              <h4 className="text-[11px] font-semibold text-slate-900">Continuous assurance state</h4>
              <div className="mt-2 flex flex-wrap gap-2">
                <StatusPill>{displayLabel(revalidation.temporal_state, "Temporal state not supplied")}</StatusPill>
                <StatusPill tone={revalidation.revalidation_required === true ? "amber" : "slate"}>{revalidation.revalidation_required === true ? "Revalidation required" : revalidation.revalidation_required === false ? "No revalidation required" : "Revalidation state not supplied"}</StatusPill>
              </div>
              {revalidation.boundary ? <p className="mt-2 text-[10px] leading-5 text-slate-500">{formatCeiText(revalidation.boundary)}</p> : null}
            </div>
          </div>
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            {sections.map(({ key, title, section, fallback }) => {
              const items = summaryItems(section.items);
              const count = summaryCount(section.item_count) ?? summaryCount(section.count) ?? items.length;
              return (
                <section key={key} className="min-w-0 rounded-lg border border-slate-200 bg-white p-3" data-testid={`ptl-cei-${key}`}>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h4 className="text-[11px] font-semibold text-slate-900">{title}</h4>
                    <StatusPill>{count} {count === 1 ? "item" : "items"}</StatusPill>
                  </div>
                  {items.length ? (
                    <ul className="mt-2 space-y-2">
                      {items.map((item, index) => {
                        const headline = item.display_title ?? item.title ?? item.name ?? item.action_name ?? item.finding_type ?? item.control_name ?? item.risk_name ?? item.trigger ?? item.action_id ?? item.finding_id ?? title;
                        const detail = item.display_summary ?? item.summary ?? item.text ?? item.description ?? item.meaning ?? item.observation ?? item.recommendation ?? item.reason;
                        const state = item.status ?? item.state ?? item.impact_state ?? item.evidence_state;
                        return (
                          <li key={String(item.item_id ?? item.finding_id ?? item.action_id ?? index)} className="border-l-2 border-slate-200 pl-2.5">
                            <div className="flex flex-wrap items-start justify-between gap-1">
                              <span className="min-w-0 text-[11px] leading-4 font-semibold text-slate-800">{formatCeiText(displayLabel(headline))}</span>
                              {state ? <span className="text-[9px] text-slate-500">{displayLabel(state)}</span> : null}
                            </div>
                            {detail ? <p className="mt-1 whitespace-pre-wrap text-[10px] leading-5 text-slate-600">{formatCeiText(detail)}</p> : null}
                            {item.limitation ? <p className="mt-1 text-[10px] leading-5 text-slate-500">Limitation: {formatCeiText(item.limitation)}</p> : null}
                            {item.recommended_next_step ? <p className="mt-1 text-[10px] leading-5 text-slate-500">Next step: {formatCeiText(item.recommended_next_step)}</p> : null}
                          </li>
                        );
                      })}
                    </ul>
                  ) : <p className="mt-2 text-[10px] leading-5 text-slate-500">{formatCeiText(section.empty_state_explanation ?? section.notice ?? fallback)}</p>}
                  {section.items_truncated === true ? <p className="mt-2 text-[9px] text-amber-800">This source summary is bounded; additional records remain in Claim Internal View.</p> : null}
                </section>
              );
            })}
          </div>
        </>
      )}
      {summary.assurance.notice ? <p className="mt-3 text-[10px] leading-5 text-slate-500">{formatCeiText(summary.assurance.notice)}</p> : null}
    </section>
  );
}

function PTLEventsTimelineSection({
  claims,
  selectedClaim,
  selectedClaimVersionKey,
  onSelectionChange,
  readState,
  workspaceId,
}: {
  claims: PTLInstitutionalClaim[];
  selectedClaim: PTLInstitutionalClaim | null;
  selectedClaimVersionKey: string;
  onSelectionChange: (value: string) => void;
  readState: PTLPillarProfileReadState | null;
  workspaceId: number;
}) {
  const href = exactClaimInternalHref(workspaceId, selectedClaim);
  const cei = detailRecord(readState?.claimEvidenceIntelligence);
  const sections = detailRecord(cei.sections);
  const decisionSummary = detailRecord(cei.decision_summary);
  const questions = detailRecord(cei.questions);
  const requirementSummary = detailRecord(cei.requirement_summary);
  const evidenceTimeline = detailRecord(sections.evidence_timeline);
  const evidenceItems = summaryItems(evidenceTimeline.items) as TimelineEventRecord[];
  const groupedCei = readState?.claimEvidenceSummary?.claim_evidence_intelligence;
  const groupedAssessment = detailRecord(detailRecord(detailRecord(groupedCei).groups).assessment);
  const groupedDecision = detailRecord(groupedAssessment.decision_summary);
  const groupedQuestions = detailRecord(groupedAssessment.questions);
  const assessedCount = summaryCount(groupedDecision.evaluated_applicable_requirement_count ?? requirementSummary.evaluated_requirement_count);
  const totalCount = summaryCount(groupedDecision.applicable_requirement_count ?? requirementSummary.profile_requirement_count);

  return (
    <section id="events-timeline" aria-labelledby="events-timeline-heading" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="events-timeline-heading" className="text-sm font-semibold text-slate-950">Events & Evidence Timeline</h2>
          <p className="mt-1 text-xs leading-5 text-slate-600">One source chronology and claim-scoped summaries for the selected claim.</p>
        </div>
        <StatusPill>Claim-scoped · Read only</StatusPill>
      </div>
      {claims.length ? (
        <div className="mt-4 grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
          <label className="block min-w-0">
            <span className="mb-1 block text-[9px] font-bold uppercase tracking-wide text-slate-500">Select claim</span>
            <select value={selectedClaimVersionKey} onChange={(event) => onSelectionChange(event.target.value)} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800 outline-none focus:border-slate-500">
              {claims.map((claim) => {
                const value = String(claim.claim_id) + ":" + String(claim.version_number);
                return <option key={value} value={value}>Claim {claim.claim_number ?? claim.claim_id} · {formatPresentationText(claim.name)}</option>;
              })}
            </select>
          </label>
          {selectedClaim ? <StatusPill>Selected claim</StatusPill> : null}
        </div>
      ) : <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">No exact subject-linked claim was returned for this pillar.</div>}
      {selectedClaim && readState?.loading ? <p role="status" className="mt-4 text-xs text-slate-500">Loading the canonical event and evidence summary…</p> : null}
      {selectedClaim && readState?.timelineError ? <p role="status" className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">{readState.timelineError.message}</p> : null}
      {selectedClaim && !readState?.loading ? (
        <>
          <div className="mt-4 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
            <div className="rounded-lg border border-slate-200 p-3">
              <div className="text-[9px] font-semibold uppercase text-slate-500">CEI assessment</div>
              <div className="mt-1 text-xs font-semibold text-slate-900">{displayLabel(groupedDecision.state ?? decisionSummary.state ?? cei.availability ?? "Not returned")}</div>
              <div className="mt-1 text-[9px] text-slate-500">{displayLabel(groupedQuestions.alignment_state ?? questions.alignment_state, "Question alignment not reported")}</div>
            </div>
            <div className="rounded-lg border border-slate-200 p-3">
              <div className="text-[9px] font-semibold uppercase text-slate-500">Requirements assessed</div>
              <div className="mt-1 text-xs font-semibold text-slate-900">{assessedCount === null ? "Not reported" : assessedCount + (totalCount === null ? "" : " / " + totalCount)}</div>
              <div className="mt-1 text-[9px] text-slate-500">{summaryValue(requirementSummary.not_evaluated_requirement_count, "Not evaluated count unavailable")} not evaluated</div>
            </div>
            <div className="rounded-lg border border-slate-200 p-3">
              <div className="text-[9px] font-semibold uppercase text-slate-500">Evidence timeline</div>
              <div className="mt-1 text-xs font-semibold text-slate-900">{evidenceItems.length} records</div>
              <div className="mt-1 text-[9px] text-slate-500">CEI source chronology</div>
            </div>
            <div className="rounded-lg border border-slate-200 p-3">
              <div className="text-[9px] font-semibold uppercase text-slate-500">Trust events</div>
              <div className="mt-1 text-xs font-semibold text-slate-900">{readState?.timeline?.count ?? 0} records</div>
              <div className="mt-1 text-[9px] text-slate-500">Temporal Trust ledger</div>
            </div>
          </div>
          <PTLPillarCEISummaryLists readState={readState} />
          {selectedClaim && readState?.claimEvidenceIntelligenceError ? <p className="mt-2 text-[10px] text-amber-900">{readState.claimEvidenceIntelligenceError.message}</p> : null}
          <PTLPillarSourcePeriodExplorer
            evidenceItems={evidenceItems}
            events={readState?.timeline?.events ?? []}
            marketObservations={(readState?.marketContext?.market_context?.observation_references ?? []) as Array<Record<string, unknown>>}
            declaredPeriod={{
              start: readState?.marketContext?.market_context?.period_start,
              end: readState?.marketContext?.market_context?.period_end,
            }}
            evidenceTruncated={evidenceTimeline.projection_truncated === true || evidenceTimeline.truncated === true}
            eventsTruncated={readState?.timeline?.may_be_truncated ?? false}
            marketObservationsTruncated={readState?.marketContext?.market_context?.observation_references_truncated ?? false}
          />
          {href ? <div className="mt-4 flex justify-end"><Link href={href} className="inline-flex rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white">Open full CEI evidence timeline & assessment</Link></div> : null}
        </>
      ) : null}
    </section>
  );
}


function PTLAccountMappedClaimCard({
  claim,
  workspaceId,
  contextual = false,
}: {
  claim: PTLAccountClaim;
  workspaceId: number;
  contextual?: boolean;
}) {
  const href = claim.claim_id && claim.version_number > 0
    ? `/workspace/${workspaceId}/ucs/${claim.claim_id}?version_number=${claim.version_number}`
    : null;
  return (
    <article className="rounded-xl border border-slate-200 bg-white p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <StatusPill tone={contextual ? "amber" : "slate"}>{contextual ? "Contextual only" : "Direct Account scope"}</StatusPill>
          <StatusPill>{displayLabel(claim.lifecycle)}</StatusPill>
          <StatusPill>{displayLabel(claim.visibility)}</StatusPill>
        </div>
        <span className="text-[9px] text-slate-500">Claim {claim.claim_number ?? claim.claim_id ?? "—"} · v{claim.version_number}</span>
      </div>
      <h3 className="mt-2 text-sm font-semibold text-slate-950">{formatPresentationText(claim.name)}</h3>
      <p className="mt-1 text-[10px] leading-4 text-slate-600">
        {displayLabel(claim.claim_type)} · {displayLabel(claim.account_scope_attribution)}
      </p>
      {contextual ? (
        <p className="mt-2 text-[10px] leading-4 text-amber-900">
          This version is aggregate, mixed-source or unresolved for this Account. It is not counted as direct Account evidence.
        </p>
      ) : null}
      {href ? (
        <div className="mt-3 flex justify-end">
          <Link href={href} className="text-[10px] font-semibold text-blue-700 hover:underline">Open canonical claim version</Link>
        </div>
      ) : null}
    </article>
  );
}

function PTLAccountPillarProfileWorkspace({
  workspaceId,
  subjectId,
  subject,
  pillar,
  projection,
  claimsUnavailable,
}: {
  workspaceId: number;
  subjectId: string;
  subject: PTLSubjectDetail;
  pillar: PTLPillarDefinition;
  projection: PTLAccountClaimsProjection | null;
  claimsUnavailable: boolean;
}) {
  const directoryHref = getPTLPillarDirectoryHref(workspaceId, subjectId);
  const subjectHref = `/workspace/${workspaceId}/public-trust-layer/institutional-profile-access/${encodeURIComponent(subjectId)}`;
  const pillarProjection = projection?.pillars.find((item) => item.pillar_number === pillar.pillar_number) ?? null;
  const directClaims = pillarProjection?.claims ?? [];
  const contextualClaims = pillarProjection?.contextual_claims ?? [];
  const account = projection?.account ?? null;
  const [selectedKey, setSelectedKey] = useState("");
  const selectedClaim = directClaims.find((claim) =>
    `${claim.claim_id ?? ""}:${claim.version_number}` === selectedKey
  ) ?? directClaims[0] ?? null;
  const selectedClaimId = selectedClaim?.claim_id ?? null;
  const selectedVersion = selectedClaim?.version_number ?? null;

  const [evidenceState, setEvidenceState] = useState<{
    key: string;
    loading: boolean;
    value: PTLAccountEvidenceProjection | null;
    error: string | null;
  }>({ key: "", loading: true, value: null, error: null });

  const [investigationPurpose, setInvestigationPurpose] = useState("");
  const [appliedInvestigation, setAppliedInvestigation] = useState<{ claimKey: string; purpose: string } | null>(null);
  const [claimState, setClaimState] = useState<{
    key: string;
    loading: boolean;
    analytics: PTLAccountClaimVersionAnalytics | null;
    dependencies: PTLAccountClaimVersionEvidenceDependencies | null;
    market: PTLAccountClaimVersionMarketContext | null;
    events: PTLAccountClaimVersionTimeline | null;
    investigations: PTLAccountClaimVersionInvestigations | null;
    investigationTimeline: PTLAccountClaimVersionInvestigations | null;
    assurance: PTLAccountClaimVersionAssurance | null;
    governance: PTLAccountClaimVersionGovernance | null;
    errors: string[];
  } | null>(null);
  const evidenceKey = `${workspaceId}:${subjectId}`;
  const claimKey = selectedClaimId && selectedVersion
    ? `${workspaceId}:${subjectId}:${pillar.pillar_number}:${selectedClaimId}:${selectedVersion}`
    : "";

  useEffect(() => {
    let active = true;
    setEvidenceState({ key: evidenceKey, loading: true, value: null, error: null });
    void getPTLAccountEvidence(workspaceId, subjectId).then((value) => {
      if (!active) return;
      if (value.workspace_id !== workspaceId || value.subject_id !== subjectId || value.subject_type !== "ACCOUNT") {
        throw new Error("The returned Evidence Registry projection does not match this Account subject.");
      }
      setEvidenceState({ key: evidenceKey, loading: false, value, error: null });
    }).catch((error: unknown) => {
      if (!active) return;
      setEvidenceState({
        key: evidenceKey,
        loading: false,
        value: null,
        error: error instanceof Error ? error.message : "The exact Account evidence projection is unavailable.",
      });
    });
    return () => { active = false; };
  }, [workspaceId, subjectId, evidenceKey]);

  useEffect(() => {
    let active = true;
    if (!selectedClaimId || !selectedVersion || !claimKey) {
      setClaimState(null);
      return () => { active = false; };
    }
    setClaimState({
      key: claimKey, loading: true, analytics: null, dependencies: null, market: null,
      events: null, investigations: null, investigationTimeline: null, assurance: null,
      governance: null, errors: [],
    });

    void Promise.allSettled(tasks).then((results) => {
      if (!active) return;
      const errors = results.flatMap((result, index) => result.status === "rejected"
        ? [`Section request ${index + 1}: ${result.reason instanceof Error ? result.reason.message : "unavailable"}`]
        : []);
      const exact = <T extends { workspace_id: number; subject_id: string; claim: { claim_id: number; version_number: number; pillar_number: number } }>(
        result: PromiseSettledResult<T>,
      ): T | null => result.status === "fulfilled" &&
        result.value.workspace_id === workspaceId &&
        result.value.subject_id === subjectId &&
        result.value.claim.claim_id === selectedClaimId &&
        result.value.claim.version_number === selectedVersion &&
        result.value.claim.pillar_number === pillar.pillar_number
        ? result.value : null;
      const events = results[3].status === "fulfilled" &&
        results[3].value.workspace_id === workspaceId &&
        results[3].value.subject_id === subjectId &&
        results[3].value.claim.claim_id === selectedClaimId &&
        results[3].value.claim.version_number === selectedVersion &&
        results[3].value.claim.pillar_number === pillar.pillar_number
        ? results[3].value : null;
      setClaimState({
        key: claimKey,
        loading: false,
        analytics: exact(results[0] as PromiseSettledResult<PTLAccountClaimVersionAnalytics>),
        dependencies: exact(results[1] as PromiseSettledResult<PTLAccountClaimVersionEvidenceDependencies>),
        market: results[2].status === "fulfilled" &&
          results[2].value.workspace_id === workspaceId &&
          results[2].value.subject_id === subjectId &&
          results[2].value.claim.claim_id === selectedClaimId &&
          results[2].value.claim.version_number === selectedVersion &&
          results[2].value.claim.pillar_number === pillar.pillar_number
          ? results[2].value : null,
        events,
        investigations: null,
        investigationTimeline: null,
        assurance: exact(results[4] as PromiseSettledResult<PTLAccountClaimVersionAssurance>),
        governance: exact(results[5] as PromiseSettledResult<PTLAccountClaimVersionGovernance>),
        errors,
      });
    });
    return () => { active = false; };
  }, [workspaceId, subjectId, pillar.pillar_number, selectedClaimId, selectedVersion, claimKey]);

  useEffect(() => {
    let active = true;
    if (
      !selectedClaimId || !selectedVersion || !claimKey ||
      !appliedInvestigation ||
      appliedInvestigation.claimKey !== claimKey ||
      appliedInvestigation.purpose.trim().length < 8
    ) {
      return () => { active = false; };
    }
    void Promise.allSettled([
      getPTLAccountClaimVersionInvestigations(
        workspaceId, subjectId, pillar.pillar_number, selectedClaimId, selectedVersion, appliedInvestigation.purpose,
      ),
      getPTLAccountClaimVersionInvestigationTimeline(
        workspaceId, subjectId, pillar.pillar_number, selectedClaimId, selectedVersion, appliedInvestigation.purpose,
      ),
    ]).then(([casesResult, timelineResult]) => {
      if (!active) return;
      const isExact = (value: PTLAccountClaimVersionInvestigations) =>
        value.workspace_id === workspaceId &&
        value.subject_id === subjectId &&
        value.claim.claim_id === selectedClaimId &&
        value.claim.version_number === selectedVersion &&
        value.claim.pillar_number === pillar.pillar_number;
      const investigations = casesResult.status === "fulfilled" && isExact(casesResult.value)
        ? casesResult.value : null;
      const investigationTimeline = timelineResult.status === "fulfilled" && isExact(timelineResult.value)
        ? timelineResult.value : null;
      const errors = [
        ...(casesResult.status === "rejected" ? [
          casesResult.reason instanceof Error ? casesResult.reason.message : "The authorized IIS case projection is unavailable.",
        ] : []),
        ...(timelineResult.status === "rejected" ? [
          timelineResult.reason instanceof Error ? timelineResult.reason.message : "The authorized IIS temporal projection is unavailable.",
        ] : []),
      ];
      setClaimState((current) => current?.key === claimKey ? {
        ...current,
        investigations,
        investigationTimeline,
        errors: [...current.errors, ...errors],
      } : current);
    });
    return () => { active = false; };
  }, [
    workspaceId, subjectId, pillar.pillar_number, selectedClaimId, selectedVersion,
    claimKey, appliedInvestigation,
  ]);


  const evidence = evidenceState.key === evidenceKey ? evidenceState.value : null;
  const currentClaimState = claimState?.key === claimKey ? claimState : null;
  const selectedClaimName = selectedClaim?.name ?? "No direct Account claim selected";
  const evidenceTypes = evidence?.evidence_types ?? [];
  const coverage = evidence?.section_coverage ?? {};
  const selectedAnalytics = detailRecord(currentClaimState?.analytics?.analytics);
  const das = detailRecord(selectedAnalytics.das);
  const tps = detailRecord(selectedAnalytics.tps);
  const dependencyEvidence = detailRecord(currentClaimState?.dependencies?.evidence);
  const dependencies = detailRecord(currentClaimState?.dependencies?.dependencies);
  const assurance = detailRecord(currentClaimState?.assurance?.assurance);
  const cei = detailRecord(currentClaimState?.assurance?.claim_evidence_intelligence);
  const tvs = detailRecord(currentClaimState?.assurance?.tvs_verification);
  const governance = currentClaimState?.governance;
  const investigationRows = currentClaimState?.investigations?.investigations ?? [];
  const temporalRows = currentClaimState?.investigationTimeline?.investigations ?? [];
  const eventRows = currentClaimState?.events?.events ?? [];
  const evidenceRefs = Array.isArray(dependencyEvidence.references) ? dependencyEvidence.references as Array<Record<string, unknown>> : [];
  const coverageLabel = (key: string) => {
    const item = detailRecord(coverage[key]);
    return `${Number(item.record_count ?? 0)} records · ${item.availability === "AVAILABLE" ? "Available" : "Not found"}`;
  };

  return (
    <div className="space-y-5">
      <header className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-3">
          <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">PTL · Account · P{String(pillar.pillar_number).padStart(2, "0")}</div>
          <StatusPill>Domain pillar · Read only</StatusPill>
        </div>
        <div className="p-5 sm:p-6">
          <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Workspace {workspaceId} · Account subject</div>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950">{pillar.title}</h1>
          <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">{pillar.purpose}</p>
          <div className="mt-4 flex flex-wrap gap-2">
            <span className="rounded-lg bg-slate-100 px-3 py-2 text-[10px] font-semibold text-slate-700">Subject: {subject.display_name}</span>
            <span className="rounded-lg bg-slate-100 px-3 py-2 text-[10px] font-semibold text-slate-700">{directClaims.length} direct mapped claim versions</span>
            <span className="rounded-lg bg-slate-100 px-3 py-2 text-[10px] font-semibold text-slate-700">{contextualClaims.length} contextual references</span>
            <span className="rounded-lg bg-slate-100 px-3 py-2 text-[10px] font-semibold text-slate-700">{evidence?.evidence_count ?? (evidenceState.loading ? "Loading" : "Evidence unavailable")} matched evidence records</span>
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            <Link href={directoryHref} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50"><ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" /> All Account pillars</Link>
            <Link href={subjectHref} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50">Account profile</Link>
          </div>
          {pillar.pillar_number === 12 ? (
            <p className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs leading-5 text-slate-700">
              Account P12 is Connectivity, Reconciliation & Audit. It is an Account domain assessment and does not invoke Institutional Trust Intelligence.
            </p>
          ) : null}
        </div>
      </header>

      <nav aria-label="Six Account pillar profile sections" className="sticky top-0 z-20 flex gap-1 overflow-x-auto rounded-xl border border-slate-200 bg-white/95 p-1.5 shadow-sm backdrop-blur">
        {PTL_PILLAR_PROFILE_SECTIONS.map((section) => (
          <a key={section.id} href={`#account-${section.id}`} className="shrink-0 rounded-lg px-3 py-2 text-[10px] font-semibold text-slate-600 hover:bg-slate-100 hover:text-slate-950">{section.number} · {section.title}</a>
        ))}
      </nav>

      <section id="account-overview" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-700">01 · Overview</div>
        <h2 className="mt-1 text-base font-semibold text-slate-950">{pillar.title}</h2>
        <p className="mt-1 text-xs leading-5 text-slate-600">{pillar.example_claim_question}</p>
        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase text-slate-500">Account identity</div><div className="mt-1 text-xs font-semibold text-slate-950">{account?.workspace_account_id ?? subject.workspace_account_id ?? "Not linked"}</div></div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase text-slate-500">Provider / platform</div><div className="mt-1 text-xs font-semibold text-slate-950">{account ? `${account.provider_name} · ${account.platform ?? "Platform not reported"}` : "Not reported"}</div></div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase text-slate-500">Environment / identity</div><div className="mt-1 text-xs font-semibold text-slate-950">{account ? `${displayLabel(account.environment)} · ${displayLabel(account.identity_state)}` : "Not reported"}</div></div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase text-slate-500">Provider reference</div><div className="mt-1 text-xs font-semibold text-slate-950">{account?.provider_account_reference_masked ?? "Not reported"}</div></div>
        </div>
        <div className="mt-4 grid gap-2 sm:grid-cols-3">
          <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] uppercase text-slate-500">Registered evidence</div><div className="mt-1 text-lg font-semibold">{evidence?.evidence_count ?? "—"}</div></div>
          <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] uppercase text-slate-500">Evidence types</div><div className="mt-1 text-lg font-semibold">{evidence?.evidence_type_count ?? "—"}</div></div>
          <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] uppercase text-slate-500">Source bindings</div><div className="mt-1 text-lg font-semibold">{account?.source_binding_count ?? "—"}</div></div>
        </div>
        <p className="mt-4 text-[10px] leading-5 text-slate-500">{evidence?.mapping_notice ?? evidenceState.error ?? "Reading exact Account evidence coverage."}</p>
        {pillar.canonical_examples.map((item) => <span key={item} className="mr-2 mt-3 inline-flex rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] text-slate-700">{formatPresentationText(item)}</span>)}
      </section>

      <section id="account-analytics" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-700">02 · Analytics</div>
        <h2 className="mt-1 text-base font-semibold text-slate-950">Account-scoped analytical outputs</h2>
        {selectedClaim ? <p className="mt-1 text-xs text-slate-600">Canonical claim {selectedClaim.claim_number ?? selectedClaim.claim_id} · {selectedClaimName} · v{selectedVersion}</p> : <p className="mt-2 text-xs text-slate-600">No direct Account-scoped claim is mapped to this pillar yet.</p>}
        {currentClaimState?.loading ? <p className="mt-3 text-xs text-slate-500">Loading exact-version DAS/TPS output…</p> : null}
        {selectedClaim ? (
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="flex items-center justify-between gap-2"><strong className="text-xs">DAS</strong><StatusPill>{String(das.availability ?? "NOT_REPORTED")}</StatusPill></div>
              <p className="mt-1 text-[10px] text-slate-600">{String(das.computed_count ?? 0)} computed · {String(das.unavailable_count ?? 0)} unavailable · {String(das.insufficient_count ?? 0)} insufficient</p>
              <p className="mt-1 text-[10px] text-slate-600">Coverage: {das.coverage_ratio == null ? "Not reported" : `${Number(das.coverage_ratio) * 100}%`}</p>
            </div>
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="flex items-center justify-between gap-2"><strong className="text-xs">TPS</strong><StatusPill>{String(tps.availability ?? "NOT_REPORTED")}</StatusPill></div>
              <p className="mt-1 text-[10px] text-slate-600">Performance outputs are source-owned by TPS and shown only when materialized for this exact claim version.</p>
              <p className="mt-1 text-[10px] text-slate-600">Trade count: {String(detailRecord(tps.performance).trade_count ?? "Not reported")}</p>
            </div>
          </div>
        ) : null}
        {!currentClaimState && selectedClaim ? <StatusPill tone="amber">Analytics not loaded</StatusPill> : null}
        {Array.isArray(das.outputs) ? null : Object.entries(detailRecord(das.outputs)).slice(0, 12).map(([key, value]) => <div key={key} className="mt-2 flex justify-between gap-3 rounded-lg bg-slate-50 p-2 text-[10px]"><span>{formatPresentationText(key)}</span><strong>{summaryValue(value)}</strong></div>)}
        {Array.isArray(tps.metrics) ? tps.metrics.slice(0, 12).map((metric, index) => <div key={index} className="mt-2 flex justify-between gap-3 rounded-lg bg-slate-50 p-2 text-[10px]"><span>{summaryValue(detailRecord(metric).label ?? detailRecord(metric).name ?? detailRecord(metric).metric)}</span><strong>{summaryValue(detailRecord(metric).value)}</strong></div>) : null}
      </section>

      <section id="account-events-timeline" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-700">03 · Events Timeline</div>
        <h2 className="mt-1 text-base font-semibold text-slate-950">Account event history</h2>
        {selectedClaim ? <StatusPill>{eventRows.length} exact claim-version events</StatusPill> : <p className="mt-2 text-xs text-slate-600">Temporal Trust events become claim-version-addressable after an Account-scoped claim is created and materialized.</p>}
        {eventRows.slice(0, 30).map((event, index) => <div key={String(event.event_id ?? index)} className="mt-2 rounded-lg border border-slate-100 p-2"><div className="flex justify-between gap-3 text-[10px]"><strong>{formatPresentationText(event.event_type)}</strong><span>{formatPresentationText(event.timestamp_basis)}</span></div><p className="mt-1 text-[10px] text-slate-600">{formatPresentationText(event.effective_at ?? event.observed_at ?? "Time unavailable")}</p></div>)}
        {selectedClaim && !currentClaimState?.loading && !eventRows.length ? <p className="mt-2 text-xs text-slate-500">No exact claim-version events are currently reported.</p> : null}
      </section>

      <section id="account-evidence-market-dependencies" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-700">04 · Evidence, Market & Dependencies</div>
        <h2 className="mt-1 text-base font-semibold text-slate-950">Evidence Registry and source attribution</h2>
        <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
          {evidenceTypes.map((item) => <div key={item.evidence_type} className="rounded-lg border border-slate-200 p-2"><div className="text-[9px] font-semibold uppercase text-slate-500">{formatPresentationText(item.evidence_type)}</div><div className="mt-1 text-lg font-semibold">{item.record_count}</div><div className="text-[9px] text-slate-500">{formatPresentationText(item.first_registered_at ?? "First observation not reported")}</div></div>)}
        </div>
        {Object.keys(coverage).length ? (
          <div className="mt-4 grid gap-2 sm:grid-cols-2">
            {Object.keys(coverage).map((key) => <div key={key} className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] font-semibold text-slate-600">{formatPresentationText(key)}</div><div className="mt-1 text-[10px]">{coverageLabel(key)}</div></div>)}
          </div>
        ) : null}
        {selectedClaim && currentClaimState?.dependencies ? (
          <div className="mt-4 rounded-xl border border-slate-200 p-3">
            <div className="flex items-center justify-between"><strong className="text-xs">Exact claim snapshot evidence</strong><StatusPill>{String(dependencyEvidence.availability ?? "NOT_REPORTED")}</StatusPill></div>
            <p className="mt-1 text-[10px] text-slate-600">{String(dependencyEvidence.observed_registry_object_count ?? 0)} snapshot objects · {String(dependencyEvidence.exact_account_reference_count ?? 0)} exact Account references</p>
            {evidenceRefs.map((ref, index) => <div key={String(ref.canonical_evidence_id ?? index)} className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2 text-[10px]"><span>{formatPresentationText(ref.evidence_type)} · v{String(ref.evidence_version)}</span><span>{formatPresentationText(ref.lifecycle)}</span></div>)}
            {Array.isArray(dependencyEvidence.missing_required) ? <p className="mt-2 text-[10px] text-amber-800">Missing requirements: {(dependencyEvidence.missing_required as unknown[]).map((item) => summaryValue(item)).join(", ") || "None reported"}</p> : null}
            {Array.isArray(dependencyEvidence.conflicts) ? <p className="mt-2 text-[10px] text-amber-800">Conflicts: {(dependencyEvidence.conflicts as unknown[]).map((item) => summaryValue(item)).join(", ") || "None reported"}</p> : null}
          </div>
        ) : null}
        {currentClaimState?.market ? <p className="mt-3 text-[10px] text-slate-600">Market Environment: {formatPresentationText(currentClaimState.market.availability)}</p> : null}
        {selectedClaim && !currentClaimState?.dependencies ? <p className="mt-3 text-[10px] text-slate-500">Exact snapshot dependencies are not yet available for the selected claim version.</p> : null}
      </section>

      <section id="account-investigations" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-700">05 · Investigations</div>
        <h2 className="mt-1 text-base font-semibold text-slate-950">Account-related investigations</h2>
        {selectedClaim ? (
          <>
            <p className="mt-2 text-xs leading-5 text-slate-600">
              IIS case and temporal records are sensitive domain data. Enter the specific operational purpose for this review; the request is sent only after you apply it.
            </p>
            <label htmlFor="account-iis-purpose" className="mt-3 block text-[10px] font-semibold text-slate-700">IIS access purpose</label>
            <textarea
              id="account-iis-purpose"
              value={investigationPurpose}
              onChange={(event) => setInvestigationPurpose(event.target.value)}
              rows={3}
              maxLength={2000}
              placeholder="Explain why these Account-linked investigation records are required for this review."
              className="mt-1 w-full rounded-lg border border-slate-300 p-2 text-xs text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100"
            />
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
              <span className="text-[9px] text-slate-500">{investigationPurpose.trim().length}/2000 characters · Minimum 8</span>
              <button
                type="button"
                disabled={investigationPurpose.trim().length < 8}
                onClick={() => setAppliedInvestigation({ claimKey, purpose: investigationPurpose.trim() })}
                className="rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
              >
                Apply purpose and load authorised cases
              </button>
            </div>
            {appliedInvestigation?.claimKey === claimKey ? (
              <div className="mt-3 rounded-lg bg-slate-50 p-2 text-[10px] text-slate-600">
                Applied purpose: {appliedInvestigation.purpose}
              </div>
            ) : null}
            {currentClaimState?.investigations ? <StatusPill>{investigationRows.length} authorized cases</StatusPill> : null}
            {investigationRows.map((item, index) => <div key={String(detailRecord(item.case).investigation_id ?? index)} className="mt-2 rounded-lg border border-slate-200 p-3"><strong className="text-xs">{formatPresentationText(detailRecord(item.case).title)}</strong><p className="mt-1 text-[10px] text-slate-600">{formatPresentationText(detailRecord(item.case).status)} · {formatPresentationText(detailRecord(item.case).case_type)}</p><p className="mt-1 text-[10px] text-slate-600">{Array.isArray(item.findings) ? item.findings.length : 0} findings · {Array.isArray(item.events) ? item.events.length : 0} events</p></div>)}
            {temporalRows.map((item, index) => <div key={`temporal-${index}`} className="mt-2 rounded-lg bg-slate-50 p-2 text-[10px]">{formatPresentationText(item.temporal_availability)} · {Array.isArray(item.episode_windows) ? item.episode_windows.length : 0} canonical windows · {Array.isArray(item.temporal_records) ? item.temporal_records.length : 0} records</div>)}
            {currentClaimState?.investigations === null && appliedInvestigation?.claimKey === claimKey ? <p className="mt-2 text-xs text-amber-800">No authorised Account-linked case projection was returned. Check the applied purpose and current IIS permissions.</p> : null}
          </>
        ) : <p className="mt-2 text-xs text-slate-600">Account investigation links are evaluated after a direct Account claim exists and a specific IIS access purpose is applied.</p>}
      </section>

      <section id="account-claim-governance" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div><div className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-700">06 · Claim Governance</div><h2 className="mt-1 text-base font-semibold text-slate-950">Canonical Account-scoped claims</h2></div>
          <StatusPill>{directClaims.length} direct</StatusPill>
        </div>
        {claimsUnavailable ? <div role="status" className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">The Account claim projection could not be read. This is different from a successful projection containing zero mapped claims.</div> : null}
        {!claimsUnavailable && !directClaims.length ? <p className="mt-3 text-xs text-slate-600">No direct Account-scoped claims are currently mapped to this pillar. This is expected before Account claim creation.</p> : null}
        {directClaims.map((claim) => (
          <button key={`${claim.claim_id}:${claim.version_number}`} type="button" onClick={() => setSelectedKey(`${claim.claim_id}:${claim.version_number}`)} className={`mt-2 block w-full rounded-xl border p-3 text-left ${selectedClaim?.claim_id === claim.claim_id && selectedClaim?.version_number === claim.version_number ? "border-blue-300 bg-blue-50/40" : "border-slate-200 bg-white"}`}>
            <div className="flex flex-wrap items-center justify-between gap-2"><strong className="text-xs">{formatPresentationText(claim.name)}</strong><span className="text-[9px] text-slate-500">Claim {claim.claim_number ?? claim.claim_id} · v{claim.version_number}</span></div>
            <div className="mt-1 flex flex-wrap gap-1.5"><StatusPill>{formatPresentationText(claim.lifecycle)}</StatusPill><StatusPill>{formatPresentationText(claim.visibility)}</StatusPill><StatusPill>{formatPresentationText(claim.account_scope_attribution)}</StatusPill></div>
            <p className="mt-1 text-[10px] text-slate-500">{formatPresentationText(claim.claim_type)} · {formatPresentationText(claim.mapping_basis)}</p>
            {claim.mapping_evidence_types?.length ? <p className="mt-1 text-[10px] text-slate-600">Required evidence: {claim.mapping_evidence_types.map((value) => formatPresentationText(value)).join(", ")}</p> : null}
            {claim.mapping_assertion_terms?.length ? <p className="mt-1 text-[10px] text-slate-600">Assertion match: {claim.mapping_assertion_terms.join(", ")}</p> : null}
          </button>
        ))}
        {contextualClaims.length ? <div className="mt-4"><h3 className="text-xs font-semibold">Contextual references · not direct Account evidence</h3>{contextualClaims.map((claim) => <div key={`${claim.claim_id}:${claim.version_number}`} className="mt-2 rounded-lg border border-amber-200 bg-amber-50/30 p-2 text-[10px]">{formatPresentationText(claim.name)} · {formatPresentationText(claim.account_scope_attribution)}</div>)}</div> : null}
        {selectedClaim ? <div className="mt-4 grid gap-2 sm:grid-cols-2">
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-semibold uppercase text-slate-500">CEI</div><div className="mt-1 text-xs font-semibold">{formatPresentationText(cei.availability ?? "NOT_REPORTED")}</div><p className="mt-1 text-[10px] text-slate-500">{formatPresentationText(assurance.availability ?? "Availability not reported")}</p></div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-semibold uppercase text-slate-500">TVS</div><div className="mt-1 text-xs font-semibold">{formatPresentationText(tvs.availability ?? "NOT_REPORTED")}</div><p className="mt-1 text-[10px] text-slate-500">{formatPresentationText(detailRecord(tvs.verification).state ?? "No verification state returned")}</p></div>
        </div> : null}
        {governance ? <div className="mt-4 rounded-xl border border-slate-200 p-3"><strong className="text-xs">Canonical governance history</strong><p className="mt-1 text-[10px] text-slate-600">{governance.audit_timeline.length} audit events · {governance.governance_records.length} governance records</p></div> : null}
        {currentClaimState?.errors.length ? <p className="mt-3 text-[10px] text-amber-800">Some source projections are unavailable: {currentClaimState.errors.join(" · ")}</p> : null}
        {projection?.claim_scan.may_have_more ? <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-2 text-[10px] text-amber-950">The canonical claim scan reached its candidate limit and may contain more matching versions.</p> : null}
      </section>

      <div className="rounded-xl border border-blue-200 bg-blue-50/70 p-3 text-[10px] leading-5 text-blue-950">
        PTL is read-only. Claim Operations owns claim identity and versions; DAS/TPS own calculations; Evidence Registry owns evidence records; Temporal Trust owns source timelines; IIS owns investigations; CEI/TVS own claim assurance. Mapping and presentation do not constitute verification or an assessment result.
      </div>
    </div>
  );
}
    const tasks = [
      getPTLAccountClaimVersionAnalytics(workspaceId, subjectId, pillar.pillar_number, selectedClaimId, selectedVersion),
      getPTLAccountClaimVersionEvidenceDependencies(workspaceId, subjectId, pillar.pillar_number, selectedClaimId, selectedVersion),
      getPTLAccountClaimVersionMarketContext(workspaceId, subjectId, pillar.pillar_number, selectedClaimId, selectedVersion),
      getPTLAccountClaimVersionEventsTimeline(workspaceId, subjectId, pillar.pillar_number, selectedClaimId, selectedVersion, 100),
      getPTLAccountClaimVersionAssurance(workspaceId, subjectId, pillar.pillar_number, selectedClaimId, selectedVersion),
      getPTLAccountClaimVersionGovernance(workspaceId, subjectId, pillar.pillar_number, selectedClaimId, selectedVersion),
    ] as const;countPillarProfileWorkspace({
  workspaceId,
  subjectId,
  subject,
  pillar,
  projection,
  claimsUnavailable,
}: {
  workspaceId: number;
  subjectId: string;
  subject: PTLSubjectDetail;
  pillar: PTLPillarDefinition;
  projection: PTLAccountClaimsProjection | null;
  claimsUnavailable: boolean;
}) {
  const directoryHref = getPTLPillarDirectoryHref(workspaceId, subjectId);
  const subjectHref = `/workspace/${workspaceId}/public-trust-layer/institutional-profile-access/${encodeURIComponent(subjectId)}`;
  const pillarProjection = projection?.pillars.find((item) => item.pillar_number === pillar.pillar_number) ?? null;
  const directClaims = pillarProjection?.claims ?? [];
  const contextualClaims = pillarProjection?.contextual_claims ?? [];
  const account = projection?.account ?? null;
  const [selectedKey, setSelectedKey] = useState("");
  const selectedClaim = directClaims.find((claim) =>
    `${claim.claim_id ?? ""}:${claim.version_number}` === selectedKey
  ) ?? directClaims[0] ?? null;
  const selectedClaimId = selectedClaim?.claim_id ?? null;
  const selectedVersion = selectedClaim?.version_number ?? null;

  const [evidenceState, setEvidenceState] = useState<{
    key: string;
    loading: boolean;
    value: PTLAccountEvidenceProjection | null;
    error: string | null;
  }>({ key: "", loading: true, value: null, error: null });

  const [investigationPurpose, setInvestigationPurpose] = useState("");
  const [appliedInvestigation, setAppliedInvestigation] = useState<{ claimKey: string; purpose: string } | null>(null);
  const [claimState, setClaimState] = useState<{
    key: string;
    loading: boolean;
    analytics: PTLAccountClaimVersionAnalytics | null;
    dependencies: PTLAccountClaimVersionEvidenceDependencies | null;
    market: Record<string, unknown> | null;
    events: PTLAccountClaimVersionTimeline | null;
    investigations: PTLAccountClaimVersionInvestigations | null;
    investigationTimeline: PTLAccountClaimVersionInvestigations | null;
    assurance: PTLAccountClaimVersionAssurance | null;
    governance: PTLAccountClaimVersionGovernance | null;
    errors: string[];
  } | null>(null);
  const evidenceKey = `${workspaceId}:${subjectId}`;
  const claimKey = selectedClaimId && selectedVersion
    ? `${workspaceId}:${subjectId}:${pillar.pillar_number}:${selectedClaimId}:${selectedVersion}`
    : "";

  useEffect(() => {
    let active = true;
    setEvidenceState({ key: evidenceKey, loading: true, value: null, error: null });
    void getPTLAccountEvidence(workspaceId, subjectId).then((value) => {
      if (!active) return;
      if (value.workspace_id !== workspaceId || value.subject_id !== subjectId || value.subject_type !== "ACCOUNT") {
        throw new Error("The returned Evidence Registry projection does not match this Account subject.");
      }
      setEvidenceState({ key: evidenceKey, loading: false, value, error: null });
    }).catch((error: unknown) => {
      if (!active) return;
      setEvidenceState({
        key: evidenceKey,
        loading: false,
        value: null,
        error: error instanceof Error ? error.message : "The exact Account evidence projection is unavailable.",
      });
    });
    return () => { active = false; };
  }, [workspaceId, subjectId, evidenceKey]);

  useEffect(() => {
    let active = true;
    if (!selectedClaimId || !selectedVersion || !claimKey) {
      setClaimState(null);
      return () => { active = false; };
    }
    setClaimState({
      key: claimKey, loading: true, analytics: null, dependencies: null, market: null,
      events: null, investigations: null, investigationTimeline: null, assurance: null,
      governance: null, errors: [],
    });

    void Promise.allSettled(tasks).then((results) => {
      if (!active) return;
      const errors = results.flatMap((result, index) => result.status === "rejected"
        ? [`Section request ${index + 1}: ${result.reason instanceof Error ? result.reason.message : "unavailable"}`]
        : []);
      const exact = <T extends { workspace_id: number; subject_id: string; claim: { claim_id: number; version_number: number; pillar_number: number } }>(
        result: PromiseSettledResult<T>,
      ): T | null => result.status === "fulfilled" &&
        result.value.workspace_id === workspaceId &&
        result.value.subject_id === subjectId &&
        result.value.claim.claim_id === selectedClaimId &&
        result.value.claim.version_number === selectedVersion &&
        result.value.claim.pillar_number === pillar.pillar_number
        ? result.value : null;
      const events = results[3].status === "fulfilled" &&
        results[3].value.workspace_id === workspaceId &&
        results[3].value.subject_id === subjectId &&
        results[3].value.claim.claim_id === selectedClaimId &&
        results[3].value.claim.version_number === selectedVersion &&
        results[3].value.claim.pillar_number === pillar.pillar_number
        ? results[3].value : null;
      setClaimState({
        key: claimKey,
        loading: false,
        analytics: exact(results[0] as PromiseSettledResult<PTLAccountClaimVersionAnalytics>),
        dependencies: exact(results[1] as PromiseSettledResult<PTLAccountClaimVersionEvidenceDependencies>),
        market: results[2].status === "fulfilled" &&
          results[2].value.workspace_id === workspaceId &&
          results[2].value.subject_id === subjectId &&
          results[2].value.claim.claim_id === selectedClaimId &&
          results[2].value.claim.version_number === selectedVersion &&
          results[2].value.claim.pillar_number === pillar.pillar_number
          ? results[2].value : null,
        events,
        investigations: results[4].status === "fulfilled" &&
          results[4].value.workspace_id === workspaceId &&
          results[4].value.subject_id === subjectId &&
          results[4].value.claim.claim_id === selectedClaimId &&
          results[4].value.claim.version_number === selectedVersion &&
          results[4].value.claim.pillar_number === pillar.pillar_number
          ? results[4].value : null,
        investigationTimeline: results[5].status === "fulfilled" &&
          results[5].value.workspace_id === workspaceId &&
          results[5].value.subject_id === subjectId &&
          results[5].value.claim.claim_id === selectedClaimId &&
          results[5].value.claim.version_number === selectedVersion &&
          results[5].value.claim.pillar_number === pillar.pillar_number
          ? results[5].value : null,
        assurance: exact(results[6] as PromiseSettledResult<PTLAccountClaimVersionAssurance>),
        governance: exact(results[7] as PromiseSettledResult<PTLAccountClaimVersionGovernance>),
        errors,
      });
    });
    return () => { active = false; };
  }, [workspaceId, subjectId, pillar.pillar_number, selectedClaimId, selectedVersion, claimKey]);

  const evidence = evidenceState.key === evidenceKey ? evidenceState.value : null;
  const currentClaimState = claimState?.key === claimKey ? claimState : null;
  const selectedClaimName = selectedClaim?.name ?? "No direct Account claim selected";
  const evidenceTypes = evidence?.evidence_types ?? [];
  const coverage = evidence?.section_coverage ?? {};
  const selectedAnalytics = detailRecord(currentClaimState?.analytics?.analytics);
  const das = detailRecord(selectedAnalytics.das);
  const tps = detailRecord(selectedAnalytics.tps);
  const dependencyEvidence = detailRecord(currentClaimState?.dependencies?.evidence);
  const dependencies = detailRecord(currentClaimState?.dependencies?.dependencies);
  const assurance = detailRecord(currentClaimState?.assurance?.assurance);
  const cei = detailRecord(currentClaimState?.assurance?.claim_evidence_intelligence);
  const tvs = detailRecord(currentClaimState?.assurance?.tvs_verification);
  const governance = currentClaimState?.governance;
  const investigationRows = currentClaimState?.investigations?.investigations ?? [];
  const temporalRows = currentClaimState?.investigationTimeline?.investigations ?? [];
  const eventRows = currentClaimState?.events?.events ?? [];
  const evidenceRefs = Array.isArray(dependencyEvidence.references) ? dependencyEvidence.references as Array<Record<string, unknown>> : [];
  const coverageLabel = (key: string) => {
    const item = detailRecord(coverage[key]);
    return `${Number(item.record_count ?? 0)} records · ${item.availability === "AVAILABLE" ? "Available" : "Not found"}`;
  };

  return (
    <div className="space-y-5">
      <header className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-3">
          <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">PTL · Account · P{String(pillar.pillar_number).padStart(2, "0")}</div>
          <StatusPill>Domain pillar · Read only</StatusPill>
        </div>
        <div className="p-5 sm:p-6">
          <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Workspace {workspaceId} · Account subject</div>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950">{pillar.title}</h1>
          <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">{pillar.purpose}</p>
          <div className="mt-4 flex flex-wrap gap-2">
            <span className="rounded-lg bg-slate-100 px-3 py-2 text-[10px] font-semibold text-slate-700">Subject: {subject.display_name}</span>
            <span className="rounded-lg bg-slate-100 px-3 py-2 text-[10px] font-semibold text-slate-700">{directClaims.length} direct mapped claim versions</span>
            <span className="rounded-lg bg-slate-100 px-3 py-2 text-[10px] font-semibold text-slate-700">{contextualClaims.length} contextual references</span>
            <span className="rounded-lg bg-slate-100 px-3 py-2 text-[10px] font-semibold text-slate-700">{evidence?.evidence_count ?? (evidenceState.loading ? "Loading" : "Evidence unavailable")} matched evidence records</span>
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            <Link href={directoryHref} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50"><ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" /> All Account pillars</Link>
            <Link href={subjectHref} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50">Account profile</Link>
          </div>
          {pillar.pillar_number === 12 ? (
            <p className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs leading-5 text-slate-700">
              Account P12 is Connectivity, Reconciliation & Audit. It is an Account domain assessment and does not invoke Institutional Trust Intelligence.
            </p>
          ) : null}
        </div>
      </header>

      <nav aria-label="Six Account pillar profile sections" className="sticky top-0 z-20 flex gap-1 overflow-x-auto rounded-xl border border-slate-200 bg-white/95 p-1.5 shadow-sm backdrop-blur">
        {PTL_PILLAR_PROFILE_SECTIONS.map((section) => (
          <a key={section.id} href={`#account-${section.id}`} className="shrink-0 rounded-lg px-3 py-2 text-[10px] font-semibold text-slate-600 hover:bg-slate-100 hover:text-slate-950">{section.number} · {section.title}</a>
        ))}
      </nav>

      <section id="account-overview" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-700">01 · Overview</div>
        <h2 className="mt-1 text-base font-semibold text-slate-950">{pillar.title}</h2>
        <p className="mt-1 text-xs leading-5 text-slate-600">{pillar.example_claim_question}</p>
        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase text-slate-500">Account identity</div><div className="mt-1 text-xs font-semibold text-slate-950">{account?.workspace_account_id ?? subject.workspace_account_id ?? "Not linked"}</div></div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase text-slate-500">Provider / platform</div><div className="mt-1 text-xs font-semibold text-slate-950">{account ? `${account.provider_name} · ${account.platform ?? "Platform not reported"}` : "Not reported"}</div></div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase text-slate-500">Environment / identity</div><div className="mt-1 text-xs font-semibold text-slate-950">{account ? `${displayLabel(account.environment)} · ${displayLabel(account.identity_state)}` : "Not reported"}</div></div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase text-slate-500">Provider reference</div><div className="mt-1 text-xs font-semibold text-slate-950">{account?.provider_account_reference_masked ?? "Not reported"}</div></div>
        </div>
        <div className="mt-4 grid gap-2 sm:grid-cols-3">
          <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] uppercase text-slate-500">Registered evidence</div><div className="mt-1 text-lg font-semibold">{evidence?.evidence_count ?? "—"}</div></div>
          <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] uppercase text-slate-500">Evidence types</div><div className="mt-1 text-lg font-semibold">{evidence?.evidence_type_count ?? "—"}</div></div>
          <div className="rounded-lg bg-slate-50 p-3"><div className="text-[9px] uppercase text-slate-500">Source bindings</div><div className="mt-1 text-lg font-semibold">{account?.source_binding_count ?? "—"}</div></div>
        </div>
        <p className="mt-4 text-[10px] leading-5 text-slate-500">{evidence?.mapping_notice ?? evidenceState.error ?? "Reading exact Account evidence coverage."}</p>
        {pillar.canonical_examples.map((item) => <span key={item} className="mr-2 mt-3 inline-flex rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] text-slate-700">{formatPresentationText(item)}</span>)}
      </section>

      <section id="account-analytics" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-700">02 · Analytics</div>
        <h2 className="mt-1 text-base font-semibold text-slate-950">Account-scoped analytical outputs</h2>
        {selectedClaim ? <p className="mt-1 text-xs text-slate-600">Canonical claim {selectedClaim.claim_number ?? selectedClaim.claim_id} · {selectedClaimName} · v{selectedVersion}</p> : <p className="mt-2 text-xs text-slate-600">No direct Account-scoped claim is mapped to this pillar yet.</p>}
        {currentClaimState?.loading ? <p className="mt-3 text-xs text-slate-500">Loading exact-version DAS/TPS output…</p> : null}
        {selectedClaim ? (
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="flex items-center justify-between gap-2"><strong className="text-xs">DAS</strong><StatusPill>{String(das.availability ?? "NOT_REPORTED")}</StatusPill></div>
              <p className="mt-1 text-[10px] text-slate-600">{String(das.computed_count ?? 0)} computed · {String(das.unavailable_count ?? 0)} unavailable · {String(das.insufficient_count ?? 0)} insufficient</p>
              <p className="mt-1 text-[10px] text-slate-600">Coverage: {das.coverage_ratio == null ? "Not reported" : `${Number(das.coverage_ratio) * 100}%`}</p>
            </div>
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="flex items-center justify-between gap-2"><strong className="text-xs">TPS</strong><StatusPill>{String(tps.availability ?? "NOT_REPORTED")}</StatusPill></div>
              <p className="mt-1 text-[10px] text-slate-600">Performance outputs are source-owned by TPS and shown only when materialized for this exact claim version.</p>
              <p className="mt-1 text-[10px] text-slate-600">Trade count: {String(detailRecord(tps.performance).trade_count ?? "Not reported")}</p>
            </div>
          </div>
        ) : null}
        {!currentClaimState && selectedClaim ? <StatusPill tone="amber">Analytics not loaded</StatusPill> : null}
        {Array.isArray(das.outputs) ? null : Object.entries(detailRecord(das.outputs)).slice(0, 12).map(([key, value]) => <div key={key} className="mt-2 flex justify-between gap-3 rounded-lg bg-slate-50 p-2 text-[10px]"><span>{formatPresentationText(key)}</span><strong>{summaryValue(value)}</strong></div>)}
        {Array.isArray(tps.metrics) ? tps.metrics.slice(0, 12).map((metric, index) => <div key={index} className="mt-2 flex justify-between gap-3 rounded-lg bg-slate-50 p-2 text-[10px]"><span>{summaryValue(detailRecord(metric).label ?? detailRecord(metric).name ?? detailRecord(metric).metric)}</span><strong>{summaryValue(detailRecord(metric).value)}</strong></div>) : null}
      </section>

      <section id="account-events-timeline" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-700">03 · Events Timeline</div>
        <h2 className="mt-1 text-base font-semibold text-slate-950">Account event history</h2>
        {selectedClaim ? <StatusPill>{eventRows.length} exact claim-version events</StatusPill> : <p className="mt-2 text-xs text-slate-600">Temporal Trust events become claim-version-addressable after an Account-scoped claim is created and materialized.</p>}
        {eventRows.slice(0, 30).map((event, index) => <div key={String(event.event_id ?? index)} className="mt-2 rounded-lg border border-slate-100 p-2"><div className="flex justify-between gap-3 text-[10px]"><strong>{formatPresentationText(event.event_type)}</strong><span>{formatPresentationText(event.timestamp_basis)}</span></div><p className="mt-1 text-[10px] text-slate-600">{formatPresentationText(event.effective_at ?? event.observed_at ?? "Time unavailable")}</p></div>)}
        {selectedClaim && !currentClaimState?.loading && !eventRows.length ? <p className="mt-2 text-xs text-slate-500">No exact claim-version events are currently reported.</p> : null}
      </section>

      <section id="account-evidence-market-dependencies" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-700">04 · Evidence, Market & Dependencies</div>
        <h2 className="mt-1 text-base font-semibold text-slate-950">Evidence Registry and source attribution</h2>
        <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
          {evidenceTypes.map((item) => <div key={item.evidence_type} className="rounded-lg border border-slate-200 p-2"><div className="text-[9px] font-semibold uppercase text-slate-500">{formatPresentationText(item.evidence_type)}</div><div className="mt-1 text-lg font-semibold">{item.record_count}</div><div className="text-[9px] text-slate-500">{formatPresentationText(item.first_registered_at ?? "First observation not reported")}</div></div>)}
        </div>
        {Object.keys(coverage).length ? (
          <div className="mt-4 grid gap-2 sm:grid-cols-2">
            {Object.keys(coverage).map((key) => <div key={key} className="rounded-lg bg-slate-50 p-2"><div className="text-[9px] font-semibold text-slate-600">{formatPresentationText(key)}</div><div className="mt-1 text-[10px]">{coverageLabel(key)}</div></div>)}
          </div>
        ) : null}
        {selectedClaim && currentClaimState?.dependencies ? (
          <div className="mt-4 rounded-xl border border-slate-200 p-3">
            <div className="flex items-center justify-between"><strong className="text-xs">Exact claim snapshot evidence</strong><StatusPill>{String(dependencyEvidence.availability ?? "NOT_REPORTED")}</StatusPill></div>
            <p className="mt-1 text-[10px] text-slate-600">{String(dependencyEvidence.observed_registry_object_count ?? 0)} snapshot objects · {String(dependencyEvidence.exact_account_reference_count ?? 0)} exact Account references</p>
            {evidenceRefs.map((ref, index) => <div key={String(ref.canonical_evidence_id ?? index)} className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2 text-[10px]"><span>{formatPresentationText(ref.evidence_type)} · v{String(ref.evidence_version)}</span><span>{formatPresentationText(ref.lifecycle)}</span></div>)}
            {Array.isArray(dependencyEvidence.missing_required) ? <p className="mt-2 text-[10px] text-amber-800">Missing requirements: {(dependencyEvidence.missing_required as unknown[]).map((item) => summaryValue(item)).join(", ") || "None reported"}</p> : null}
            {Array.isArray(dependencyEvidence.conflicts) ? <p className="mt-2 text-[10px] text-amber-800">Conflicts: {(dependencyEvidence.conflicts as unknown[]).map((item) => summaryValue(item)).join(", ") || "None reported"}</p> : null}
          </div>
        ) : null}
        {currentClaimState?.market ? <p className="mt-3 text-[10px] text-slate-600">Market Environment: {formatPresentationText(currentClaimState.market.availability)}</p> : null}
        {selectedClaim && !currentClaimState?.dependencies ? <p className="mt-3 text-[10px] text-slate-500">Exact snapshot dependencies are not yet available for the selected claim version.</p> : null}
      </section>

      <section id="account-investigations" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-700">05 · Investigations</div>
        <h2 className="mt-1 text-base font-semibold text-slate-950">Account-related investigations</h2>
        {selectedClaim ? <StatusPill>{investigationRows.length} authorized cases · {temporalRows.length} temporal projections</StatusPill> : <p className="mt-2 text-xs text-slate-600">Account investigation links are evaluated only when an exact Account claim exists and current IIS case-level authorization permits access.</p>}
        {investigationRows.map((item, index) => <div key={String(detailRecord(item.case).investigation_id ?? index)} className="mt-2 rounded-lg border border-slate-200 p-3"><strong className="text-xs">{formatPresentationText(detailRecord(item.case).title)}</strong><p className="mt-1 text-[10px] text-slate-600">{formatPresentationText(detailRecord(item.case).status)} · {formatPresentationText(detailRecord(item.case).case_type)}</p><p className="mt-1 text-[10px] text-slate-600">{Array.isArray(item.findings) ? item.findings.length : 0} findings · {Array.isArray(item.events) ? item.events.length : 0} events</p></div>)}
        {temporalRows.map((item, index) => <div key={`temporal-${index}`} className="mt-2 rounded-lg bg-slate-50 p-2 text-[10px]">{formatPresentationText(item.temporal_availability)} · {Array.isArray(item.episode_windows) ? item.episode_windows.length : 0} canonical windows · {Array.isArray(item.temporal_records) ? item.temporal_records.length : 0} records</div>)}
        {selectedClaim && !currentClaimState?.investigations && !currentClaimState?.loading ? <p className="mt-2 text-xs text-slate-500">No authorized Account-linked investigation projection is available.</p> : null}
      </section>

      <section id="account-claim-governance" className="scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div><div className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-700">06 · Claim Governance</div><h2 className="mt-1 text-base font-semibold text-slate-950">Canonical Account-scoped claims</h2></div>
          <StatusPill>{directClaims.length} direct</StatusPill>
        </div>
        {claimsUnavailable ? <div role="status" className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">The Account claim projection could not be read. This is different from a successful projection containing zero mapped claims.</div> : null}
        {!claimsUnavailable && !directClaims.length ? <p className="mt-3 text-xs text-slate-600">No direct Account-scoped claims are currently mapped to this pillar. This is expected before Account claim creation.</p> : null}
        {directClaims.map((claim) => (
          <button key={`${claim.claim_id}:${claim.version_number}`} type="button" onClick={() => setSelectedKey(`${claim.claim_id}:${claim.version_number}`)} className={`mt-2 block w-full rounded-xl border p-3 text-left ${selectedClaim?.claim_id === claim.claim_id && selectedClaim?.version_number === claim.version_number ? "border-blue-300 bg-blue-50/40" : "border-slate-200 bg-white"}`}>
            <div className="flex flex-wrap items-center justify-between gap-2"><strong className="text-xs">{formatPresentationText(claim.name)}</strong><span className="text-[9px] text-slate-500">Claim {claim.claim_number ?? claim.claim_id} · v{claim.version_number}</span></div>
            <div className="mt-1 flex flex-wrap gap-1.5"><StatusPill>{formatPresentationText(claim.lifecycle)}</StatusPill><StatusPill>{formatPresentationText(claim.visibility)}</StatusPill><StatusPill>{formatPresentationText(claim.account_scope_attribution)}</StatusPill></div>
            <p className="mt-1 text-[10px] text-slate-500">{formatPresentationText(claim.claim_type)} · {formatPresentationText(claim.mapping_basis)}</p>
            {claim.mapping_evidence_types?.length ? <p className="mt-1 text-[10px] text-slate-600">Required evidence: {claim.mapping_evidence_types.map((value) => formatPresentationText(value)).join(", ")}</p> : null}
            {claim.mapping_assertion_terms?.length ? <p className="mt-1 text-[10px] text-slate-600">Assertion match: {claim.mapping_assertion_terms.join(", ")}</p> : null}
          </button>
        ))}
        {contextualClaims.length ? <div className="mt-4"><h3 className="text-xs font-semibold">Contextual references · not direct Account evidence</h3>{contextualClaims.map((claim) => <div key={`${claim.claim_id}:${claim.version_number}`} className="mt-2 rounded-lg border border-amber-200 bg-amber-50/30 p-2 text-[10px]">{formatPresentationText(claim.name)} · {formatPresentationText(claim.account_scope_attribution)}</div>)}</div> : null}
        {selectedClaim ? <div className="mt-4 grid gap-2 sm:grid-cols-2">
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-semibold uppercase text-slate-500">CEI</div><div className="mt-1 text-xs font-semibold">{formatPresentationText(cei.availability ?? "NOT_REPORTED")}</div><p className="mt-1 text-[10px] text-slate-500">{formatPresentationText(assurance.availability ?? "Availability not reported")}</p></div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-semibold uppercase text-slate-500">TVS</div><div className="mt-1 text-xs font-semibold">{formatPresentationText(tvs.availability ?? "NOT_REPORTED")}</div><p className="mt-1 text-[10px] text-slate-500">{formatPresentationText(detailRecord(tvs.verification).state ?? "No verification state returned")}</p></div>
        </div> : null}
        {governance ? <div className="mt-4 rounded-xl border border-slate-200 p-3"><strong className="text-xs">Canonical governance history</strong><p className="mt-1 text-[10px] text-slate-600">{governance.audit_timeline.length} audit events · {governance.governance_records.length} governance records</p></div> : null}
        {currentClaimState?.errors.length ? <p className="mt-3 text-[10px] text-amber-800">Some source projections are unavailable: {currentClaimState.errors.join(" · ")}</p> : null}
        {projection?.claim_scan.may_have_more ? <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-2 text-[10px] text-amber-950">The canonical claim scan reached its candidate limit and may contain more matching versions.</p> : null}
      </section>

      <div className="rounded-xl border border-blue-200 bg-blue-50/70 p-3 text-[10px] leading-5 text-blue-950">
        PTL is read-only. Claim Operations owns claim identity and versions; DAS/TPS own calculations; Evidence Registry owns evidence records; Temporal Trust owns source timelines; IIS owns investigations; CEI/TVS own claim assurance. Mapping and presentation do not constitute verification or an assessment result.
      </div>
    </div>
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
    accountClaimsProjection: null,
    claimsSectionUnavailable: false,
    error: null,
  });

  const [selectedClaimVersionKey, setSelectedClaimVersionKey] = useState("");
  const workspaceTime = useClaimOperationsRegionalTime();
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
    claimEvidenceSummary: null,
    claimEvidenceSummaryError: null,
    governanceHistory: null,
    governanceHistoryError: null,
    claimAnalyticsIntelligence: null,
    claimAnalyticsState: null,
  });

  useEffect(() => {
    let active = true;

    async function loadPillarProfile() {
      try {
        const selected = await getPTLSubject(workspaceId, subjectId);
        if (!active) return;
        if (selected.workspace_id !== workspaceId || selected.subject_id !== subjectId) {
          throw new Error("The returned PTL subject does not match the requested workspace and subject.");
        }
        if (selected.profile_status !== "ACTIVE") {
          throw new Error("Pillar profiles are available only for ACTIVE PTL subjects.");
        }

        let loadedClaims: PTLInstitutionalClaimsProjection | null = null;
        let loadedAccountClaims: PTLAccountClaimsProjection | null = null;
        let loadedClaimsUnavailable = false;
        try {
          if (selected.subject_type === "ACCOUNT") {
            const projection = await getPTLAccountClaims(workspaceId, subjectId);
            if (projection.workspace_id === workspaceId && projection.subject_id === subjectId && projection.subject_type === "ACCOUNT") {
              loadedAccountClaims = projection;
            } else {
              loadedClaimsUnavailable = true;
            }
          } else {
            const projection = await getPTLInstitutionalClaims(workspaceId, subjectId);
            if (projection.workspace_id === workspaceId && projection.subject_id === subjectId) {
              loadedClaims = projection;
            } else {
              loadedClaimsUnavailable = true;
            }
          }
        } catch {
          loadedClaimsUnavailable = true;
        }

        if (!active) return;
        setLoadState({
          key: loadKey,
          loading: false,
          subject: selected,
          claimsProjection: loadedClaims,
          accountClaimsProjection: loadedAccountClaims,
          claimsSectionUnavailable: loadedClaimsUnavailable,
          error: null,
        });
      } catch (reason) {
        if (!active) return;
        setLoadState({
          key: loadKey,
          loading: false,
          subject: null,
          claimsProjection: null,
          accountClaimsProjection: null,
          claimsSectionUnavailable: false,
          error: reason instanceof Error ? reason : new Error("The pillar profile could not be loaded."),
        });
      }
    }

    void loadPillarProfile();

    return () => { active = false; };
  }, [workspaceId, subjectId, loadKey]);

  const currentAccountClaimsProjection = loadState.key === loadKey ? loadState.accountClaimsProjection : null;
  const currentSubject = loadState.key === loadKey ? loadState.subject : null;
  const accountPillar = pillar && currentSubject?.subject_type === "ACCOUNT"
    ? getPTLPillarProfilesForSubject("ACCOUNT").find((item) => item.slug === pillarSlug) ?? null
    : null;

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
      workspaceId, subjectId, selectedClaimId, selectedClaimVersion, 100,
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
    const claimEvidenceSummaryRequest = getPTLInstitutionalClaimEvidenceAssuranceDetail(
      workspaceId, subjectId, selectedClaimId, selectedClaimVersion,
    );
    const governanceHistoryRequest = api.getUcsV2ClaimGovernanceHistory(
      workspaceId, selectedClaimId, selectedClaimVersion,
    );

    void Promise.allSettled([analyticsRequest, evidenceRequest, timelineRequest, marketRequest, historicalRequest, claimEvidenceRequest, claimEvidenceSummaryRequest, governanceHistoryRequest]).then(
      ([analyticsResult, evidenceResult, timelineResult, marketResult, historicalResult, claimEvidenceResult, claimEvidenceSummaryResult, governanceHistoryResult]) => {
        if (!active) return;
        const isTrustIntelligence = pillar?.pillar_number === 12;
        const canonicalSnapshotMatches = claimEvidenceResult.status === "fulfilled" &&
          claimEvidenceResult.value.metadata.workspace_id === workspaceId &&
          claimEvidenceResult.value.metadata.claim_id === selectedClaimId &&
          claimEvidenceResult.value.metadata.version_number === selectedClaimVersion &&
          claimEvidenceResult.value.claim.id === selectedClaimId &&
          claimEvidenceResult.value.claim.version_number === selectedClaimVersion &&
          claimEvidenceResult.value.claim.pillar_number === pillar?.pillar_number &&
          claimEvidenceResult.value.definition.identity.claim_id === selectedClaimId &&
          claimEvidenceResult.value.definition.identity.version_number === selectedClaimVersion;
        const canonicalState = canonicalSnapshotMatches ? claimEvidenceResult.value.state : null;
        const evidenceSummaryMatches = claimEvidenceSummaryResult.status === "fulfilled" &&
          claimEvidenceSummaryResult.value.workspace_id === workspaceId &&
          claimEvidenceSummaryResult.value.subject_id === subjectId &&
          claimEvidenceSummaryResult.value.subject_linkage.validated === true &&
          claimEvidenceSummaryResult.value.read_mode === "EXACT_CLAIM_VERSION_BOUNDED_READ_ONLY" &&
          claimEvidenceSummaryResult.value.claim.claim_id === selectedClaimId &&
          claimEvidenceSummaryResult.value.claim.version_number === selectedClaimVersion &&
          claimEvidenceSummaryResult.value.claim.pillar_number === pillar?.pillar_number;
        const governanceCollections = governanceHistoryResult.status === "fulfilled" ? [
          governanceHistoryResult.value.audit_timeline,
          governanceHistoryResult.value.reviews,
          governanceHistoryResult.value.disputes,
          governanceHistoryResult.value.challenges,
          governanceHistoryResult.value.approvals,
        ] : [];
        const governanceHistoryMatches = governanceHistoryResult.status === "fulfilled" &&
          governanceCollections.every((rows) => Array.isArray(rows) && rows.every((raw) => {
            const record = detailRecord(raw);
            return Number(record.workspace_id) === workspaceId &&
              Number(record.claim_id) === selectedClaimId &&
              Number(record.version_number) === selectedClaimVersion;
          }));
        const canonicalClaimCandidate = canonicalState?.claim_intelligence;
        const canonicalClaimIntelligence = canonicalClaimCandidate !== null &&
          typeof canonicalClaimCandidate === "object" && !Array.isArray(canonicalClaimCandidate)
          ? canonicalClaimCandidate as Record<string, unknown>
          : null;
        const canonicalCei = canonicalClaimIntelligence?.claim_evidence_intelligence;
        const analyticsIntelligence = canonicalClaimIntelligence && typeof canonicalClaimIntelligence === "object"
          ? canonicalClaimIntelligence as Record<string, unknown>
          : null;
        const analyticsState = canonicalState?.analytics && typeof canonicalState.analytics === "object"
          ? canonicalState.analytics as Record<string, unknown>
          : null;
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
              : new Error("Historical Profile Intelligence is unavailable for this claim.")
            : null,
          claimEvidenceIntelligence: canonicalCei && typeof canonicalCei === "object" && !Array.isArray(canonicalCei)
            ? canonicalCei as Record<string, unknown>
            : null,
          claimEvidenceIntelligenceError: claimEvidenceResult.status === "rejected"
            ? claimEvidenceResult.reason instanceof Error
              ? claimEvidenceResult.reason
              : new Error("The canonical claim snapshot is unavailable for this exact version.")
            : claimEvidenceResult.status === "fulfilled" && !canonicalSnapshotMatches
              ? new Error("The canonical analytics and evidence snapshot did not match this exact workspace, subject-linked claim, pillar and version.")
              : null,
          claimEvidenceSummary: evidenceSummaryMatches ? claimEvidenceSummaryResult.value : null,
          claimEvidenceSummaryError: claimEvidenceSummaryResult.status === "rejected"
            ? claimEvidenceSummaryResult.reason instanceof Error
              ? claimEvidenceSummaryResult.reason
              : new Error("The canonical grouped CEI summary is unavailable for this exact claim.")
            : claimEvidenceSummaryResult.status === "fulfilled" && !evidenceSummaryMatches
              ? new Error("The grouped CEI response did not match this exact workspace, subject, claim, version and pillar.")
              : null,
          governanceHistory: governanceHistoryMatches ? governanceHistoryResult.value : null,
          governanceHistoryError: governanceHistoryResult.status === "rejected"
            ? governanceHistoryResult.reason instanceof Error
              ? governanceHistoryResult.reason
              : new Error("Claim-specific governance history is unavailable.")
            : governanceHistoryResult.status === "fulfilled" && !governanceHistoryMatches
              ? new Error("Governance history contained a record outside the selected workspace, claim and exact claim record.")
              : null,
          claimAnalyticsIntelligence: analyticsIntelligence,
          claimAnalyticsState: analyticsState,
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
          claimEvidenceSummary: null,
          claimEvidenceSummaryError: null,
          governanceHistory: null,
          governanceHistoryError: null,
          claimAnalyticsIntelligence: null,
          claimAnalyticsState: null,
        }
    : null;

  const directoryHref = getPTLPillarDirectoryHref(workspaceId, subjectId);
  const subjectHref = `/workspace/${workspaceId}/public-trust-layer/institutional-profile-access/${encodeURIComponent(subjectId)}`;

  if (!pillar) {
    return <WorkspaceRequestFailureNotice error={new Error("The requested pillar is not part of the canonical 12-pillar taxonomy.")} areaLabel="the PTL pillar profile" />;
  }
  if (!loading && !error && currentSubject?.subject_type === "ACCOUNT" && accountPillar) {
    return (
      <PTLAccountPillarProfileWorkspace
        workspaceId={workspaceId}
        subjectId={subjectId}
        subject={currentSubject}
        pillar={accountPillar}
        projection={currentAccountClaimsProjection}
        claimsUnavailable={claimsSectionUnavailable}
      />
    );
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
          <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">{formatPresentationText(pillar.purpose)}</p>
          <div className="mt-4 rounded-xl border border-blue-100 bg-blue-50/50 p-3">
            <div className="text-[9px] font-semibold uppercase tracking-wide text-blue-800">Example claim question</div>
            <p className="mt-1 text-xs leading-5 text-slate-800">{formatPresentationText(pillar.example_claim_question)}</p>
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            <span className="rounded-lg bg-slate-100 px-3 py-2 text-[10px] font-semibold text-slate-700">Subject: {formatPresentationText(subject.display_name)}</span>
            <span className="rounded-lg bg-slate-100 px-3 py-2 text-[10px] font-semibold text-slate-700">{claimsSectionUnavailable ? "Account claim mapping pending" : `${mappedClaims.length} mapped claims`}</span>
            {claimsSectionUnavailable ? <StatusPill tone="amber">Subject claims not mapped</StatusPill> : null}
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            <Link href={directoryHref} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50">
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" /> All twelve pillars
            </Link>
            <Link href={subjectHref} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50">
              {subject.subject_type === "ACCOUNT" ? "Account profile" : "Subject profile"}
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
            <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-600">{formatPresentationText(pillar.purpose)}</p>
          </div>
          <StatusPill tone="green">Subject scoped · Read only</StatusPill>
        </div>
        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Canonical pillar</div><div className="mt-1 text-sm font-semibold text-slate-950">P{String(pillar.pillar_number).padStart(2, "0")} · {pillar.title}</div></div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Layer</div><div className="mt-1 text-sm font-semibold text-slate-950">{formatPTLPillarLayer(pillar.layer)}</div></div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Mapped claims</div><div className="mt-1 text-sm font-semibold text-slate-950">{pillarClaims?.mapped_claim_count.toLocaleString() ?? (claimsSectionUnavailable ? "Unavailable" : "0")}</div></div>
          <div className="rounded-xl border border-slate-200 p-3"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Analytics authority</div><div className="mt-1 text-sm font-semibold text-slate-950">{pillar.analytics_owners.map((owner) => displayLabel(owner)).join(" · ")}</div></div>
        </div>
        <div className="mt-4">
          <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Coverage areas</div>
          <div className="mt-2 flex flex-wrap gap-2">
            {pillar.canonical_examples.map((example) => <span key={example} className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] text-slate-700">{formatPresentationText(example)}</span>)}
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
          {subject.subject_type === "ACCOUNT"
            ? "The Account subject can use the full twelve-pillar navigation and shared profile shell. Account-scoped Claim Operations, CEI, TVS, Trust Intelligence and Temporal Trust integrations are not yet mapped. This profile does not inherit institutional claims or provider data from another subject."
            : "This P03 source integration currently requires an ACTIVE Institution subject linked to IEC. The pillar directory remains available for Fund and Strategy subjects, but exact Claim Operations, Trust Intelligence and Temporal Trust projections are not inferred until their authoritative relationship mapping is implemented."}
        </div>
      ) : null}

      <PTLAnalyticsSection
        workspaceId={workspaceId}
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
        workspaceId={workspaceId}
      />
      <PTLEvidenceMarketDependenciesSection
        workspaceId={workspaceId}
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
              <StatusPill>Selected-claim history</StatusPill>
            </div>
            <p className="mt-1 text-xs leading-5 text-slate-600">Claim Operations is authoritative for claim governance; TVS owns verification and CEI owns claim-scoped evidence intelligence. This view does not edit claims or change their lifecycle.</p>
          </div>
          <ClipboardList className="h-4 w-4 text-slate-400" aria-hidden="true" />
        </div>
        {selectedClaim ? (
          <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-3" data-testid="ptl-selected-claim-governance">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <div className="text-[9px] font-semibold uppercase tracking-wide text-slate-500">History for selected claim</div>
                <div className="mt-1 text-xs font-semibold text-slate-900">Claim {selectedClaim.claim_number ?? selectedClaim.claim_id} · {formatPresentationText(selectedClaim.name)}</div>
                <p className="mt-1 text-[9px] leading-4 text-slate-500">Approvals, disputes, challenges and reviews are read from Claim Operations for this selected claim only.</p>
              </div>
              {profileReadState?.governanceHistory ? <StatusPill>{displayLabel(profileReadState.governanceHistory.materialization_status ?? "HISTORY_RETURNED")}</StatusPill> : null}
            </div>
            {profileReadState?.loading ? <p role="status" className="mt-3 text-[10px] text-slate-500">Loading selected-claim governance history…</p> : null}
            {profileReadState?.governanceHistoryError ? <p role="status" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[10px] leading-5 text-amber-950">{formatPresentationText(profileReadState.governanceHistoryError.message)}</p> : null}
            {profileReadState?.governanceHistory ? (
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                {([
                  ["Approvals", profileReadState.governanceHistory.approvals],
                  ["Disputes", profileReadState.governanceHistory.disputes],
                  ["Challenges", profileReadState.governanceHistory.challenges],
                  ["Reviews", profileReadState.governanceHistory.reviews],
                ] as const).map(([label, rawRows]) => {
                  const records = summaryItems(rawRows);
                  return (
                    <section key={label} className="rounded-lg border border-slate-200 bg-white p-3">
                      <div className="flex items-center justify-between gap-2">
                        <h3 className="text-[10px] font-semibold text-slate-900">{label}</h3>
                        <StatusPill>{records.length} returned</StatusPill>
                      </div>
                      {records.length ? (
                        <ul className="mt-2 space-y-2">
                          {records.slice(0, 5).map((record, index) => {
                            const heading = record.title ?? record.record_type ?? (label.slice(0, -1) + " record");
                            const details = record.summary ?? record.reason ?? record.outcome;
                            const status = record.status ?? record.outcome;
                            const created = typeof record.created_at === "string" ? record.created_at : "";
                            return (
                              <li key={String(record.id ?? index)} className="border-l-2 border-slate-200 pl-2.5">
                                <div className="flex flex-wrap items-center justify-between gap-1">
                                  <span className="text-[10px] font-semibold text-slate-800">{displayLabel(heading)}</span>
                                  {status ? <span className="text-[9px] text-slate-500">{displayLabel(status)}</span> : null}
                                </div>
                                {details ? <p className="mt-0.5 text-[9px] leading-4 text-slate-600">{formatPresentationText(details)}</p> : null}
                                {created ? <p className="mt-0.5 text-[8px] text-slate-400">Submitted {formatClaimOperationsDateTime(created, workspaceTime)}</p> : null}
                              </li>
                            );
                          })}
                        </ul>
                      ) : <p className="mt-2 text-[9px] leading-4 text-slate-500">No {label.toLowerCase()} recorded for this selected claim.</p>}
                      {records.length > 5 ? <p className="mt-2 text-[8px] text-slate-400">Showing 5 of {records.length} records. Open the claim internal view for the full history.</p> : null}
                    </section>
                  );
                })}
              </div>
            ) : null}
            {exactClaimInternalHref(workspaceId, selectedClaim) ? <div className="mt-3 flex justify-end"><Link href={exactClaimInternalHref(workspaceId, selectedClaim)!} className="text-[10px] font-semibold text-blue-700 hover:underline">Open full claim governance history</Link></div> : null}
          </div>
        ) : null}
        {claimsSectionUnavailable ? (
          <div role="status" className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-950">
            The subject-scoped Claim Operations projection is unavailable. No claims, counts or verification states have been inferred.
          </div>
        ) : mappedClaims.length ? (
          <div className="mt-4 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-slate-500">
              <span>{pillarClaims?.mapped_claim_count.toLocaleString()} mapped claims for this pillar and subject</span>
              <span>{claimsProjection?.claim_scan.may_have_more ? `Bounded scan · limit ${claimsProjection.claim_scan.candidate_limit}` : "Returned candidate set"}</span>
            </div>
            {claimsProjection?.claim_scan.may_have_more ? (
              <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[10px] leading-5 text-amber-950">
                The canonical claim projection is bounded and may contain additional matching claims. The displayed list is not represented as exhaustive.
              </div>
            ) : null}
            {mappedClaims.map((claim) => <ClaimCard key={`${claim.claim_id ?? "unassigned"}-${claim.version_number}`} claim={claim} workspaceId={workspaceId} />)}
          </div>
        ) : (
          <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 p-4 text-xs leading-5 text-slate-600">
            {pillarClaims?.mapped_claim_count === 0
              ? "No matching canonical claims were returned for this subject and pillar."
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
