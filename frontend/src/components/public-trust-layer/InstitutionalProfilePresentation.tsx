"use client";

import { useEffect, useMemo, useState, type ReactNode } from "react";
import Link from "next/link";
import { useAuth } from "@/components/AuthProvider";
import {
  buildIISAccessPurposeStorageKey,
  readIISAccessPurposeRecordWithWorkspaceSharing,
  resolveIISAccessPurposeScope,
} from "@/lib/iis-access-purpose-session";
import {
  ArrowLeft,
  ArrowRight,
  BadgeCheck,
  Database,
  FileCheck2,
  GitBranch,
  Globe2,
  Landmark,
  Layers3,
  LoaderCircle,
  Search,
  ShieldCheck,
  Target,
  Wallet,
} from "lucide-react";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import InstitutionalProfileSectionCoverage from "@/components/public-trust-layer/InstitutionalProfileSectionCoverage";
import PTLOwnershipStructureReadOnly from "@/components/public-trust-layer/PTLOwnershipStructureReadOnly";
import InstitutionalAssessmentInterpretation from "@/components/public-trust-layer/InstitutionalAssessmentInterpretation";
import InstitutionalClaimsRepresentations from "@/components/public-trust-layer/InstitutionalClaimsRepresentations";
import {
  api,
  institutionalEvidenceConnectivityApi,
  type IECEvent,
  type IECGrant,
  type IECProfileTopology,
  type TrustIntelligenceDomainResponse,
  type TrustIntelligencePillarProfile,
} from "@/lib/api";
import { marketEnvironmentApi, type MarketEnvironmentClaimContext } from "@/lib/market-environment-api";
import {
  getPTLInstitutionalClaims,
  getPTLInstitutionalEvidence,
  getPTLInstitutionalInvestigations,
  getPTLRelationshipGraph,
  getPTLSubject,
  listPTLPublicationDrafts,
  type PTLInstitutionalClaimsProjection,
  type PTLInstitutionalEvidenceProjection,
  type PTLInstitutionalInvestigationsProjection,
  type PTLProfileConfiguration,
  type PTLPublicationDraft,
  type PTLRelationship,
  type PTLSubject,
} from "@/lib/public-trust-layer-api";
import { formatPtlDisplayLabel } from "@/lib/public-trust-layer-presentation";

type MarketContextSummary = Pick<
  MarketEnvironmentClaimContext,
  | "workspace_id"
  | "claim_id"
  | "version_number"
  | "snapshot_version"
  | "scope_period_start"
  | "scope_period_end"
  | "market_scope_code"
  | "context_status"
  | "dimension_codes"
  | "snapshot_hash"
  | "created_at"
>;

type RelatedStrategyPath = {
  fund: PTLSubject;
  strategy: PTLSubject;
  fundRelationship: PTLRelationship;
  strategyRelationship: PTLRelationship;
};

function typeLabel(type: PTLSubject["subject_type"]): string {
  if (type === "INSTITUTION") return "Institution";
  if (type === "FUND") return "Fund";
  if (type === "STRATEGY") return "Strategy";
  return "Account";
}

function typeIcon(type: PTLSubject["subject_type"]) {
  if (type === "INSTITUTION") return <Landmark className="h-5 w-5" />;
  if (type === "FUND") return <Wallet className="h-5 w-5" />;
  if (type === "STRATEGY") return <Target className="h-5 w-5" />;
  return <Database className="h-5 w-5" />;
}

function safeExternalUrl(value: string | null | undefined): string | null {
  if (!value?.trim()) return null;
  try {
    const parsed = new URL(value);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.toString() : null;
  } catch {
    return null;
  }
}

function scalar(value: unknown): string | null {
  if (typeof value === "string") return value.trim() || null;
  if (typeof value === "number" && Number.isFinite(value)) return String(value);
  if (typeof value === "boolean") return value ? "Yes" : "No";
  return null;
}

function recordValue(record: Record<string, unknown> | null | undefined, ...keys: string[]): string | null {
  if (!record) return null;
  for (const key of keys) {
    const value = scalar(record[key]);
    if (value) return value;
  }
  return null;
}

function displayDate(value: string | null | undefined): string {
  if (!value) return "Not recorded";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function isCurrentPTLRelationship(relationship: PTLRelationship, workspaceId: number): boolean {
  if (Number(relationship.workspace_id) !== workspaceId) return false;
  const hasActiveRelationshipStatus = relationship.status === "ACTIVE";
  if (!hasActiveRelationshipStatus || relationship.effective_to) return false;
  const effectiveFrom = relationship.effective_from?.slice(0, 10);
  const todayUtc = new Date().toISOString().slice(0, 10);
  return !effectiveFrom || effectiveFrom <= todayUtc;
}

function effectiveIECGrantStatus(grant: IECGrant, now = Date.now()): string {
  const storedState = String(grant.state ?? "UNKNOWN").trim().toUpperCase() || "UNKNOWN";
  if (storedState === "REVOKED") return "REVOKED";
  if (storedState !== "ACTIVE") return storedState;

  const revokedAt = grant.revoked_at ? Date.parse(grant.revoked_at) : Number.NaN;
  if (Number.isFinite(revokedAt) && revokedAt <= now) return "REVOKED";

  const effectiveFrom = grant.effective_from ? Date.parse(grant.effective_from) : Number.NaN;
  if (Number.isFinite(effectiveFrom) && effectiveFrom > now) return "SCHEDULED";

  const expiresAt = grant.expires_at ? Date.parse(grant.expires_at) : Number.NaN;
  if (Number.isFinite(expiresAt) && expiresAt <= now) return "EXPIRED";

  return "ACTIVE";
}

function iecGrantStatusExplanation(grant: IECGrant, effectiveStatus: string): string {
  const storedState = String(grant.state ?? "UNKNOWN").trim().toUpperCase() || "UNKNOWN";
  if (effectiveStatus === "EXPIRED" && storedState === "ACTIVE") {
    return "The stored IEC grant state is ACTIVE, but its expires_at timestamp has passed. The IEC acquisition authorization service rejects expired grants. This is a presentation-time validity warning; the canonical grant record has not been changed.";
  }
  if (effectiveStatus === "SCHEDULED") {
    return "The grant effective_from timestamp is in the future. It is not yet effective.";
  }
  if (effectiveStatus === "REVOKED") {
    return "The grant has a revocation timestamp or a revoked canonical state.";
  }
  return `Canonical stored grant state: ${formatPtlDisplayLabel(storedState)}.`;
}

function marketContextStatusLabel(context: MarketContextSummary): string {
  return context.market_scope_code.trim().toUpperCase() === "GLOBAL"
    ? "GLOBAL CONTEXT ONLY"
    : formatPtlDisplayLabel(context.context_status).toUpperCase();
}

function sourceConnectionStatusLabel(state: string): string {
  const normalized = String(state ?? "UNKNOWN").trim().toUpperCase();
  if (normalized === "CAPABILITIES_DISCOVERED") return "CAPABILITY DISCOVERY COMPLETE";
  return formatPtlDisplayLabel(normalized).toUpperCase();
}

function abbreviatedHash(value: string | null | undefined): string {
  if (!value) return "Not available";
  return value.length > 24 ? `${value.slice(0, 12)}…${value.slice(-8)}` : value;
}

function Field({ label, value }: { label: string; value: string | null | undefined }) {
  return (
    <div className="min-w-0 rounded-xl border border-slate-200 bg-white px-4 py-3">
      <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-500">{label}</div>
      <div className="mt-1 break-words text-sm font-semibold text-slate-900 [overflow-wrap:anywhere]">{value?.trim() || "Not declared"}</div>
    </div>
  );
}

function MetricCard({ label, value, detail, icon }: { label: string; value: string; detail: string; icon: ReactNode }) {
  return (
    <article className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-500">{label}</span>
        <span className="text-blue-700">{icon}</span>
      </div>
      <div className="mt-2 break-words text-2xl font-semibold tabular-nums text-slate-950">{value}</div>
      <p className="mt-1 text-[10px] leading-4 text-slate-500">{detail}</p>
    </article>
  );
}

function SectionHeading({ eyebrow, title, detail }: { eyebrow: string; title: string; detail?: string }) {
  return (
    <div className="mb-4">
      <div className="text-[9px] font-bold uppercase tracking-[0.17em] text-blue-700">{eyebrow}</div>
      <h2 className="mt-1 text-lg font-semibold text-slate-950">{title}</h2>
      {detail ? <p className="mt-1 max-w-5xl text-xs leading-5 text-slate-600">{detail}</p> : null}
    </div>
  );
}

function DomainStatus({ status }: { status: string }) {
  const normalized = status.toUpperCase();
  const critical = normalized === "EXPIRED" || normalized === "REVOKED";
  const restricted = normalized.includes("RESTRICTED") || normalized.includes("PURPOSE REQUIRED");
  const available = normalized === "AVAILABLE" || normalized === "CONNECTED" || normalized === "ACTIVE";
  const warning = normalized === "STALE" || normalized === "PARTIAL" || normalized === "LIMITED" || normalized.includes("GLOBAL CONTEXT");
  return (
    <span className={`inline-flex max-w-full rounded-full border px-2 py-1 text-[9px] font-bold uppercase tracking-wide ${available ? "border-emerald-200 bg-emerald-50 text-emerald-800" : critical ? "border-rose-200 bg-rose-50 text-rose-800" : restricted ? "border-amber-200 bg-amber-50 text-amber-800" : warning ? "border-orange-200 bg-orange-50 text-orange-800" : "border-slate-200 bg-slate-100 text-slate-600"}`}>
      {status}
    </span>
  );
}

function errorStatus(error: unknown): number | null {
  if (error && typeof error === "object" && "status" in error) {
    const status = Number((error as { status?: unknown }).status);
    return Number.isFinite(status) ? status : null;
  }
  return null;
}

function domainErrorLabel(error: unknown): string {
  if (error && typeof error === "object" && "code" in error) {
    const code = (error as { code?: unknown }).code;
    if (code === "IIS_ACCESS_PURPOSE_REQUIRED") return "ACCESS PURPOSE REQUIRED";
    if (code === "NO_MAPPED_TRUST_INTELLIGENCE_CLAIM") return "NO MATCHING RECORDS";
  }
  const status = errorStatus(error);
  if (status === 401 || status === 403) return "ACCESS RESTRICTED";
  if (status === 404 || status === 409) return "NOT AVAILABLE";
  return "SOURCE ERROR";
}

function latestMappedClaim(projection: PTLInstitutionalClaimsProjection | null, pillarNumber: number) {
  const pillar = projection?.pillars.find((item) => item.pillar_number === pillarNumber);
  if (!pillar) return null;
  return [...pillar.claims]
    .filter((claim) => Number.isSafeInteger(claim.claim_id) && (claim.claim_id ?? 0) > 0 && Number.isSafeInteger(claim.version_number) && claim.version_number > 0)
    .sort((a, b) => b.version_number - a.version_number || (b.claim_id ?? 0) - (a.claim_id ?? 0))[0] ?? null;
}

function pillarEntries(projection: TrustIntelligenceDomainResponse | null): Array<[string, TrustIntelligencePillarProfile]> {
  return Object.entries(projection?.pillar_intelligence ?? {}) as Array<[string, TrustIntelligencePillarProfile]>;
}

function findTrustPillar(projection: TrustIntelligenceDomainResponse | null, names: string[]): TrustIntelligencePillarProfile | null {
  const normalizedNames = names.map((name) => name.toUpperCase().replace(/[^A-Z0-9]/g, ""));
  const entry = pillarEntries(projection).find(([key, value]) => {
    const candidates = [key, value.pillar ?? ""].map((name) => name.toUpperCase().replace(/[^A-Z0-9]/g, ""));
    return candidates.some((candidate) => normalizedNames.includes(candidate));
  });
  return entry?.[1] ?? null;
}

function MappedClaimVersions({ projection, pillarNumber, workspaceId }: { projection: PTLInstitutionalClaimsProjection | null; pillarNumber: number; workspaceId: number }) {
  const pillar = projection?.pillars.find((item) => item.pillar_number === pillarNumber);
  const claims = pillar?.claims ?? [];
  if (!claims.length) return <p className="mt-3 text-[10px] text-slate-500">No canonical claim versions are explicitly mapped to this pillar for the institution.</p>;
  return (
    <div className="mt-3 space-y-2">
      {claims.slice(0, 5).map((claim) => {
        const cei = claim.claim_evidence_intelligence;
        const ceiAvailable = cei?.availability === "CURRENT_HASH_MATCH";
        const keyFindings = cei?.sections?.key_findings?.item_count;
        const limitations = cei?.sections?.weaknesses_limitations?.item_count;
        return (
          <div key={`${claim.claim_id}-${claim.version_number}`} className="rounded-lg border border-slate-200 bg-white p-3">
            <div className="flex flex-wrap items-start justify-between gap-2"><div className="min-w-0 text-[10px] font-semibold text-slate-900">{claim.name}</div><DomainStatus status={formatPtlDisplayLabel(claim.lifecycle).toUpperCase()} /></div>
            <div className="mt-1 text-[9px] text-slate-500">{claim.claim_id ? `Claim ${claim.claim_id}` : "Canonical claim ID unavailable"} · Version {claim.version_number} · {formatPtlDisplayLabel(claim.visibility)}</div>
            <div className="mt-1 text-[9px] text-slate-500">Verified: {displayDate(claim.verified_at)} · Published: {displayDate(claim.published_at)}</div>
            <div className="mt-2 rounded-md bg-slate-50 px-2.5 py-2">
              <div className="flex flex-wrap items-center justify-between gap-2"><span className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Claim Evidence Intelligence</span><DomainStatus status={formatPtlDisplayLabel(cei?.availability ?? "NOT_REPORTED").toUpperCase()} /></div>
              {ceiAvailable ? <p className="mt-1 text-[9px] leading-4 text-slate-600">{formatPtlDisplayLabel(cei?.decision_state ?? "Assessment materialized")} · {keyFindings ?? "Not supplied"} key findings · {limitations ?? "Not supplied"} limitations · CEI {cei?.schema_version ?? "version not supplied"}</p> : <p className="mt-1 text-[9px] leading-4 text-slate-500">{cei?.notice ?? "No current hash-matched CEI summary is available for this exact claim version."}</p>}
            </div>
          </div>
        );
      })}
      {claims.length > 5 ? <p className="text-[9px] text-slate-500">Showing 5 of {claims.length} mapped claim versions.</p> : null}
      <Link href={`/workspace/${workspaceId}/public-trust-layer/public-claims-verification-records`} className="inline-flex items-center gap-1 text-[10px] font-semibold text-blue-700 hover:text-blue-900">Open detailed claim intelligence in PTL-02 <ArrowRight className="h-3 w-3" /></Link>
    </div>
  );
}

function PillarSignals({ pillar, emptyLabel }: { pillar: TrustIntelligencePillarProfile | null; emptyLabel: string }) {
  const signals = (pillar?.analytics?.signals ?? []).filter((signal) => scalar(signal.label) || scalar(signal.key)).slice(0, 6);
  const analyticsSummary = (pillar?.analytics ?? {}) as NonNullable<TrustIntelligencePillarProfile["analytics"]> & {
    observation_count?: number;
    computed_observation_count?: number;
    coverage_ratio?: number | null;
  };
  const computedCount = analyticsSummary.computed_observation_count;
  const observationCount = analyticsSummary.observation_count;
  if (!signals.length) {
    if (typeof computedCount === "number" && computedCount > 0) {
      return <p className="text-[10px] leading-5 text-slate-500">{computedCount} computed canonical observations from {observationCount ?? "the reported"} observations. Detailed metric values remain in their authoritative analytical domain.</p>;
    }
    if (typeof observationCount === "number" && observationCount > 0) {
      return <p className="text-[10px] leading-5 text-slate-500">{observationCount} canonical observations are registered; no computed outputs are reported in this profile projection.</p>;
    }
    return <p className="text-[10px] leading-5 text-slate-500">{emptyLabel}</p>;
  }
  return (
    <div className="mt-3 space-y-2">
      {signals.map((signal, index) => (
        <div key={`${signal.key ?? signal.label ?? "signal"}-${index}`} className="flex min-w-0 items-start justify-between gap-3 border-b border-slate-100 pb-2 last:border-0">
          <div className="min-w-0">
            <div className="text-[10px] font-semibold text-slate-800">{signal.label || signal.key || "Canonical signal"}</div>
            {signal.source_system ? <div className="mt-0.5 text-[9px] text-slate-500">Source: {signal.source_system}</div> : null}
            {signal.limitations?.length ? <div className="mt-0.5 text-[9px] leading-4 text-amber-700">{signal.limitations.slice(0, 2).join("; ")}</div> : null}
          </div>
          <div className="shrink-0 text-right">
            <div className="text-[11px] font-semibold tabular-nums text-slate-950">{scalar(signal.value) ?? "Not established"}{signal.display_unit || signal.unit ? ` ${signal.display_unit || signal.unit}` : ""}</div>
            {signal.state ? <div className="mt-0.5 text-[9px] text-slate-500">{formatPtlDisplayLabel(signal.state)}</div> : null}
          </div>
        </div>
      ))}
    </div>
  );
}

function pillarState(pillar: TrustIntelligencePillarProfile | null): string {
  if (!pillar) return "Not available";
  const state = pillar.state;
  return recordValue(state, "current", "state", "status", "band")
    ?? scalar(pillar.claim_verdict)
    ?? (pillar.analytics?.available ? "Analytical signals available" : "Not established");
}

function subdomainSummaryValue(field: string, value: unknown): string | null {
  const direct = scalar(value);
  if (direct) return direct;
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const record = value as Record<string, unknown>;
  if (field === "coverage") {
    const current = scalar(record.current);
    const required = scalar(record.required);
    return current && required ? `${current}/${required} required dependencies current` : null;
  }
  if (field === "confidence") return recordValue(record, "classification", "confidence", "state");
  if (field === "readiness") return recordValue(record, "state", "status");
  if (field === "state_summary") return recordValue(record, "current_state", "state", "summary");
  if (field === "stability") return recordValue(record, "state", "stability");
  if (field === "trend") return recordValue(record, "trend", "state");
  return recordValue(record, "current_state", "state", "status", "classification");
}

export default function InstitutionalProfilePresentation({
  workspaceId,
  subjectId,
}: {
  workspaceId: number;
  subjectId: string;
}) {
  const [subject, setSubject] = useState<PTLSubject | null>(null);
  const [workspaceSubjects, setWorkspaceSubjects] = useState<PTLSubject[]>([]);
  const [relationships, setRelationships] = useState<PTLRelationship[]>([]);
  const [configuration, setConfiguration] = useState<PTLProfileConfiguration | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const { user } = useAuth();
  const [iisAccessPurpose, setIisAccessPurpose] = useState<string>("");
  const [iisPurposeReady, setIisPurposeReady] = useState(false);
  const [domainLoading, setDomainLoading] = useState(false);
  const [investigationLoading, setInvestigationLoading] = useState(false);
  const [institutionalEvidence, setInstitutionalEvidence] = useState<PTLInstitutionalEvidenceProjection | null>(null);
  const [institutionalClaims, setInstitutionalClaims] = useState<PTLInstitutionalClaimsProjection | null>(null);
  const [institutionalInvestigations, setInstitutionalInvestigations] = useState<PTLInstitutionalInvestigationsProjection | null>(null);
  const [domainErrors, setDomainErrors] = useState<{ evidence?: unknown; claims?: unknown; investigations?: unknown }>({});

  // B2 canonical, subject-scoped domain projections.
  const [trustIntelligence, setTrustIntelligence] = useState<TrustIntelligenceDomainResponse | null>(null);
  const [trustIntelligenceError, setTrustIntelligenceError] = useState<unknown>(null);
  const [trustIntelligenceLoading, setTrustIntelligenceLoading] = useState(false);
  const [marketContexts, setMarketContexts] = useState<MarketContextSummary[]>([]);
  const [marketContextErrors, setMarketContextErrors] = useState<Record<number, unknown>>({});
  const [marketContextLoading, setMarketContextLoading] = useState(false);
  const [iecTopology, setIecTopology] = useState<IECProfileTopology | null>(null);
  const [iecEvents, setIecEvents] = useState<IECEvent[]>([]);
  const [iecGrants, setIecGrants] = useState<IECGrant[] | null>(null);
  const [iecErrors, setIecErrors] = useState<{ topology?: unknown; events?: unknown; grants?: unknown }>({});
  const [iecLoading, setIecLoading] = useState(false);
  const [iecCollectionView, setIecCollectionView] = useState<"connections" | "topology" | "relationships">("connections");
  const [iecCollectionSearch, setIecCollectionSearch] = useState("");
  const [iecCollectionShowAll, setIecCollectionShowAll] = useState(false);
  const [expandedIecConnection, setExpandedIecConnection] = useState<string | null>(null);
  const [publicationDrafts, setPublicationDrafts] = useState<PTLPublicationDraft[] | null>(null);
  const [publicationDraftError, setPublicationDraftError] = useState<unknown>(null);
  const [relationshipPaths, setRelationshipPaths] = useState<RelatedStrategyPath[]>([]);
  const [relationshipPathError, setRelationshipPathError] = useState<unknown>(null);
  const [relationshipPathLoading, setRelationshipPathLoading] = useState(false);
  const [relationshipPathTruncated, setRelationshipPathTruncated] = useState(false);

  useEffect(() => {
    let current = true;
    setLoading(true);
    setError(null);
    setSubject(null);
    setWorkspaceSubjects([]);
    setRelationships([]);
    setConfiguration(null);
    setRelationshipPaths([]);
    setRelationshipPathError(null);
    setRelationshipPathLoading(false);
    setRelationshipPathTruncated(false);

    // The subject detail endpoint already returns its authoritative profile
    // configuration. Avoid listing up to 100 workspace subjects and then
    // issuing a second configuration request for this exact subject.
    getPTLSubject(workspaceId, subjectId).then((match) => {
      if (!current) return;
      if (match.workspace_id !== workspaceId || match.subject_id !== subjectId) {
        throw new Error("The requested PTL subject response did not match the exact workspace and subject.");
      }
      setSubject(match);
      setConfiguration(match.profile_configuration);
      setLoading(false);

      if (match.subject_type === "ACCOUNT" || match.profile_status !== "ACTIVE") {
        setRelationships([]);
        setWorkspaceSubjects([]);
        setRelationshipPathLoading(false);
        return;
      }

      // One bounded two-hop graph request replaces the institution relationship
      // request followed by one additional relationship request per fund.
      setRelationshipPathLoading(true);
      getPTLRelationshipGraph(workspaceId, match.subject_id).then((graph) => {
        if (!current) return;
        if (graph.workspace_id !== workspaceId || graph.subject_id !== match.subject_id) {
          throw new Error("The PTL relationship graph did not match the exact workspace and subject.");
        }
        setRelationships(graph.items.filter((item) => item.workspace_id === workspaceId));
        setWorkspaceSubjects(graph.subjects.filter((item) => item.workspace_id === workspaceId));
        setRelationshipPathTruncated(graph.scan.truncated);
        setRelationshipPathError(null);
      }).catch((failure) => {
        if (!current) return;
        setRelationshipPathError(failure);
      }).finally(() => {
        if (current) setRelationshipPathLoading(false);
      });
    }).catch((failure) => {
      if (!current) return;
      setError(failure);
      setLoading(false);
    });

    return () => { current = false; };
  }, [workspaceId, subjectId, reloadToken]);

  useEffect(() => {
    let current = true;
    setIisAccessPurpose("");
    setIisPurposeReady(false);

    if (!Number.isSafeInteger(user?.id) || (user?.id ?? 0) < 1 || !Number.isSafeInteger(workspaceId) || workspaceId < 1) {
      setIisPurposeReady(true);
      return () => { current = false; };
    }

    try {
      // Reuse the exact workspace-scoped IIS purpose already applied through
      // the Investigation Centre UI. Never invent a purpose on the user's behalf.
      const scope = resolveIISAccessPurposeScope(
        `/workspace/${workspaceId}/public-trust-layer/institutional-profile-access`,
        workspaceId,
      );
      const key = buildIISAccessPurposeStorageKey(user!.id, workspaceId, scope);
      const record = readIISAccessPurposeRecordWithWorkspaceSharing(
        window.sessionStorage,
        window.localStorage,
        key,
        { userId: user!.id, workspaceId, scope },
      );
      if (current) setIisAccessPurpose(record?.applied ?? "");
    } catch {
      if (current) setIisAccessPurpose("");
    } finally {
      if (current) setIisPurposeReady(true);
    }

    return () => { current = false; };
  }, [user?.id, workspaceId]);

  useEffect(() => {
    if (!Number.isSafeInteger(user?.id) || (user?.id ?? 0) < 1 || !Number.isSafeInteger(workspaceId) || workspaceId < 1) return;
    const scope = resolveIISAccessPurposeScope(
      `/workspace/${workspaceId}/public-trust-layer/institutional-profile-access`,
      workspaceId,
    );
    const key = buildIISAccessPurposeStorageKey(user!.id, workspaceId, scope);

    function handleSharedPurposeChange(event: StorageEvent) {
      if (event.storageArea !== window.localStorage || event.key !== key) return;
      if (event.newValue === null) {
        try { window.sessionStorage.removeItem(key); } catch { /* optional tab store */ }
        setIisAccessPurpose("");
        return;
      }
      try {
        const record = readIISAccessPurposeRecordWithWorkspaceSharing(
          window.sessionStorage,
          window.localStorage,
          key,
          { userId: user!.id, workspaceId, scope },
        );
        setIisAccessPurpose(record?.applied ?? "");
      } catch {
        setIisAccessPurpose("");
      }
    }

    window.addEventListener("storage", handleSharedPurposeChange);
    return () => window.removeEventListener("storage", handleSharedPurposeChange);
  }, [user?.id, workspaceId]);

  // Evidence and canonical claim reads are independent of IIS purpose hydration.
  // A purpose update from a sibling tab must trigger only the IIS read; it must
  // not repeat the expensive Evidence Registry and Claim Operations projections.
  useEffect(() => {
    let current = true;
    setInstitutionalEvidence(null);
    setInstitutionalClaims(null);
    setDomainErrors((previous) => ({
      ...previous,
      evidence: undefined,
      claims: undefined,
    }));

    if (!subject || subject.profile_status !== "ACTIVE" || subject.subject_type !== "INSTITUTION" || !subject.iec_institutional_profile_id) {
      setDomainLoading(false);
      return () => { current = false; };
    }

    setDomainLoading(true);
    const evidenceRead = getPTLInstitutionalEvidence(workspaceId, subject.subject_id);
    const claimsRead = getPTLInstitutionalClaims(workspaceId, subject.subject_id);

    void claimsRead.then((value) => {
      if (!current) return;
      if (value.workspace_id === workspaceId && value.subject_id === subject.subject_id) {
        setInstitutionalClaims(value);
      } else {
        setDomainErrors((previous) => ({
          ...previous,
          claims: new Error("Claims projection scope mismatch."),
        }));
      }
    }).catch((failure) => {
      if (current) setDomainErrors((previous) => ({ ...previous, claims: failure }));
    });

    void evidenceRead.then((value) => {
      if (!current) return;
      if (value.workspace_id === workspaceId && value.subject_id === subject.subject_id) {
        setInstitutionalEvidence(value);
      } else {
        setDomainErrors((previous) => ({
          ...previous,
          evidence: new Error("Evidence projection scope mismatch."),
        }));
      }
    }).catch((failure) => {
      if (current) setDomainErrors((previous) => ({ ...previous, evidence: failure }));
    });

    void Promise.allSettled([evidenceRead, claimsRead]).finally(() => {
      if (current) setDomainLoading(false);
    });

    return () => { current = false; };
  }, [workspaceId, subject, reloadToken]);

  // IIS access purpose is reused independently. A newly applied workspace
  // purpose (including one received from another tab) triggers only this read.
  useEffect(() => {
    let current = true;
    setInstitutionalInvestigations(null);
    setDomainErrors((previous) => {
      const next = { ...previous };
      delete next.investigations;
      return next;
    });

    if (!subject || subject.profile_status !== "ACTIVE" || subject.subject_type !== "INSTITUTION" || !subject.iec_institutional_profile_id) {
      setInvestigationLoading(false);
      return () => { current = false; };
    }

    if (!iisPurposeReady) {
      setInvestigationLoading(true);
      return () => { current = false; };
    }

    if (iisAccessPurpose.trim().length < 8) {
      setDomainErrors((previous) => ({
        ...previous,
        investigations: { code: "IIS_ACCESS_PURPOSE_REQUIRED" },
      }));
      setInvestigationLoading(false);
      return () => { current = false; };
    }

    setInvestigationLoading(true);
    void getPTLInstitutionalInvestigations(workspaceId, subject.subject_id, iisAccessPurpose)
      .then((value) => {
        if (!current) return;
        if (value.workspace_id === workspaceId && value.subject_id === subject.subject_id) {
          setInstitutionalInvestigations(value);
        } else {
          setDomainErrors((previous) => ({
            ...previous,
            investigations: new Error("IIS projection scope mismatch."),
          }));
        }
      })
      .catch((failure) => {
        if (current) setDomainErrors((previous) => ({ ...previous, investigations: failure }));
      })
      .finally(() => {
        if (current) setInvestigationLoading(false);
      });

    return () => { current = false; };
  }, [workspaceId, subject, reloadToken, iisAccessPurpose, iisPurposeReady]);

  // Resolve institution -> fund -> strategy from the single bounded graph
  // projection. Relationship lifecycle and subject lifecycle remain separate.
  useEffect(() => {
    setRelationshipPaths([]);
    if (!subject || subject.profile_status !== "ACTIVE" || subject.subject_type !== "INSTITUTION") {
      return;
    }

    const fundById = new Map(
      workspaceSubjects
        .filter((candidate) => candidate.workspace_id === workspaceId && candidate.subject_type === "FUND")
        .map((candidate) => [candidate.subject_id, candidate]),
    );
    const strategyById = new Map(
      workspaceSubjects
        .filter((candidate) => candidate.workspace_id === workspaceId && candidate.subject_type === "STRATEGY")
        .map((candidate) => [candidate.subject_id, candidate]),
    );
    const activeFundRelationships = relationships.filter((relationship) =>
      isCurrentPTLRelationship(relationship, workspaceId)
      && relationship.relationship_type === "INSTITUTION_MANAGES_FUND"
      && relationship.source_subject_id === subject.subject_id
      && fundById.has(relationship.target_subject_id),
    );
    const fundRelationshipById = new Map(
      activeFundRelationships.map((relationship) => [relationship.target_subject_id, relationship]),
    );
    const activeFundIds = new Set(fundRelationshipById.keys());
    const paths = relationships
      .filter((relationship) =>
        isCurrentPTLRelationship(relationship, workspaceId)
        && relationship.relationship_type === "FUND_HAS_STRATEGY"
        && activeFundIds.has(relationship.source_subject_id),
      )
      .map((relationship) => {
        const fund = fundById.get(relationship.source_subject_id);
        const strategy = strategyById.get(relationship.target_subject_id);
        const fundRelationship = fundRelationshipById.get(relationship.source_subject_id);
        return fund && strategy && fundRelationship
          ? { fund, strategy, fundRelationship, strategyRelationship: relationship }
          : null;
      })
      .filter((item): item is RelatedStrategyPath => Boolean(item));

    setRelationshipPaths(paths);
  }, [workspaceId, subject, relationships, workspaceSubjects]);

  // IEC topology, events, grants and PTL drafts are read independently. A role
  // denial in one source must not suppress the remaining institutional profile.
  useEffect(() => {
    let current = true;
    setIecTopology(null);
    setIecEvents([]);
    setIecGrants(null);
    setIecErrors({});
    setPublicationDrafts(null);
    setPublicationDraftError(null);

    if (!subject || subject.profile_status !== "ACTIVE" || subject.subject_type !== "INSTITUTION" || !subject.iec_institutional_profile_id) {
      setIecLoading(false);
      return () => { current = false; };
    }

    setIecLoading(true);
    Promise.allSettled([
      institutionalEvidenceConnectivityApi.getProfileTopology(workspaceId, subject.iec_institutional_profile_id),
      institutionalEvidenceConnectivityApi.listEvents(workspaceId, subject.iec_institutional_profile_id, 50),
      institutionalEvidenceConnectivityApi.listGrants(workspaceId, subject.iec_institutional_profile_id),
      listPTLPublicationDrafts(workspaceId, subject.subject_id),
    ]).then(([topologyResult, eventsResult, grantsResult, draftsResult]) => {
      if (!current) return;
      const errors: { topology?: unknown; events?: unknown; grants?: unknown } = {};
      if (topologyResult.status === "fulfilled" && topologyResult.value.profile?.institutional_profile_id === subject.iec_institutional_profile_id && topologyResult.value.profile?.workspace_id === workspaceId) setIecTopology(topologyResult.value);
      else errors.topology = topologyResult.status === "rejected" ? topologyResult.reason : new Error("IEC topology scope mismatch.");
      if (eventsResult.status === "fulfilled") {
        const events = eventsResult.value.events.filter((event) => event.workspace_id === workspaceId && event.institutional_profile_id === subject.iec_institutional_profile_id);
        setIecEvents(events);
      } else errors.events = eventsResult.reason;
      if (grantsResult.status === "fulfilled") {
        setIecGrants(grantsResult.value.grants.filter((grant) => grant.workspace_id === workspaceId && grant.institutional_profile_id === subject.iec_institutional_profile_id));
      } else errors.grants = grantsResult.reason;
      if (draftsResult.status === "fulfilled") {
        setPublicationDrafts(draftsResult.value.items.filter((draft) => draft.workspace_id === workspaceId && draft.subject_id === subject.subject_id && draft.external_access_enabled === false));
      } else setPublicationDraftError(draftsResult.reason);
      setIecErrors(errors);
    }).finally(() => {
      if (current) setIecLoading(false);
    });

    return () => { current = false; };
  }, [workspaceId, subject, reloadToken]);

  // Trust Intelligence is requested only through the exact mapped P12 claim and
  // version. Market contexts are likewise queried for exact mapped P03/P04/P05
  // claim versions; raw context payloads are intentionally not retained in UI state.
  useEffect(() => {
    let current = true;
    setTrustIntelligence(null);
    setTrustIntelligenceError(null);
    setMarketContexts([]);
    setMarketContextErrors({});

    if (!subject || subject.profile_status !== "ACTIVE" || subject.subject_type !== "INSTITUTION" || !institutionalClaims || institutionalClaims.workspace_id !== workspaceId || institutionalClaims.subject_id !== subject.subject_id) {
      setTrustIntelligenceLoading(false);
      setMarketContextLoading(false);
      return () => { current = false; };
    }

    const tiClaim = latestMappedClaim(institutionalClaims, 12);
    const tiPromise = tiClaim?.claim_id
      ? api.getTrustIntelligence(workspaceId, { claimId: tiClaim.claim_id, versionNumber: tiClaim.version_number, profileProjection: true })
      : Promise.reject({ code: "NO_MAPPED_TRUST_INTELLIGENCE_CLAIM" });
    setTrustIntelligenceLoading(Boolean(tiClaim?.claim_id));

    const marketTargets = [3, 4, 5].map((pillarNumber) => ({ pillarNumber, claim: latestMappedClaim(institutionalClaims, pillarNumber) }))
      .filter((item): item is { pillarNumber: number; claim: NonNullable<ReturnType<typeof latestMappedClaim>> } => Boolean(item.claim?.claim_id));
    setMarketContextLoading(marketTargets.length > 0);

    const marketPromises = marketTargets.map(({ claim }) => marketEnvironmentApi.getClaimContext(workspaceId, claim.claim_id!, claim.version_number));
    Promise.allSettled([tiPromise]).then(([tiResult]) => {
      if (!current) return;
      if (tiResult.status === "fulfilled") {
        const value = tiResult.value;
        if (value.workspace_id === workspaceId && value.claim_id === tiClaim?.claim_id && value.version_number === tiClaim?.version_number) setTrustIntelligence(value);
        else setTrustIntelligenceError(new Error("Trust Intelligence response did not match the exact mapped claim version."));
      } else setTrustIntelligenceError(tiResult.reason);
    }).finally(() => {
      if (current) setTrustIntelligenceLoading(false);
    });

    Promise.allSettled(marketPromises).then((marketResults) => {
      if (!current) return;
      const contexts: MarketContextSummary[] = [];
      const errors: Record<number, unknown> = {};
      marketResults.forEach((result, index) => {
        const target = marketTargets[index];
        if (result.status === "fulfilled") {
          const value = result.value;
          if (value.workspace_id === workspaceId && value.claim_id === target.claim.claim_id && value.version_number === target.claim.version_number) {
            contexts.push({
              workspace_id: value.workspace_id,
              claim_id: value.claim_id,
              version_number: value.version_number,
              snapshot_version: value.snapshot_version,
              scope_period_start: value.scope_period_start ?? null,
              scope_period_end: value.scope_period_end ?? null,
              market_scope_code: value.market_scope_code,
              context_status: value.context_status,
              dimension_codes: value.dimension_codes,
              snapshot_hash: value.snapshot_hash,
              created_at: value.created_at,
            });
          } else errors[target.pillarNumber] = new Error("Market Environment response did not match the exact mapped claim version.");
        } else errors[target.pillarNumber] = result.reason;
      });
      setMarketContexts(contexts);
      setMarketContextErrors(errors);
    }).finally(() => {
      if (current) setMarketContextLoading(false);
    });

    return () => { current = false; };
  }, [workspaceId, subject, institutionalClaims, reloadToken]);

  const activeRelationships = useMemo(
    () => relationships.filter((relationship) => isCurrentPTLRelationship(relationship, workspaceId)),
    [relationships, workspaceId],
  );

  const relatedSubjects = useMemo(() => activeRelationships.map((relationship) => {
    const relatedId = relationship.source_subject_id === subject?.subject_id
      ? relationship.target_subject_id
      : relationship.target_subject_id === subject?.subject_id
        ? relationship.source_subject_id
        : null;
    return { relationship, relatedId, related: relatedId ? workspaceSubjects.find((item) => item.subject_id === relatedId && item.workspace_id === workspaceId) ?? null : null };
  }).filter((item) => item.relatedId), [activeRelationships, subject?.subject_id, workspaceSubjects, workspaceId]);

  const directFunds = relatedSubjects.filter((item) =>
    item.relationship.relationship_type === "INSTITUTION_MANAGES_FUND"
    && item.relationship.source_subject_id === subject?.subject_id
    && item.related?.subject_type === "FUND",
  );
  const directStrategies = relatedSubjects.filter((item) =>
    item.relationship.relationship_type === "INSTITUTION_MANAGES_STRATEGY"
    && item.relationship.source_subject_id === subject?.subject_id
    && item.related?.subject_type === "STRATEGY",
  );
  const relatedFundCount = new Set(directFunds.map((item) => item.relatedId).filter((value): value is string => Boolean(value))).size;
  const relatedStrategyCount = new Set([...directStrategies.map((item) => item.relatedId).filter((value): value is string => Boolean(value)), ...relationshipPaths.map((path) => path.strategy.subject_id)]).size;
  const includedSections = useMemo(() => {
    if (!configuration) return [];
    const ordered = configuration.section_order.filter((section) => configuration.included_sections.includes(section));
    const missing = configuration.included_sections.filter((section) => !ordered.includes(section));
    return [...ordered, ...missing];
  }, [configuration]);

  const accessHref = `/workspace/${workspaceId}/public-trust-layer/institutional-profile-access`;
  const foundationHref = `/workspace/${workspaceId}/public-trust-layer/fund-institution-strategy-profile`;
  const pillarProfilesHref = subject ? `${accessHref}/${encodeURIComponent(subject.subject_id)}/pillars` : accessHref;
  const publicationsHref = `/workspace/${workspaceId}/public-trust-layer/publication-sharing-disclosure-governance`;
  const websiteHref = safeExternalUrl(subject?.website_url);

  const trustState = trustIntelligence?.state?.current
    ?? recordValue(trustIntelligence?.canonical_state ?? null, "current", "state", "status")
    ?? "Not established";
  const trustConfidence = trustIntelligence?.state?.confidence ?? "Not established";
  const trustReadiness = trustIntelligence?.state?.readiness ?? "Not established";
  const trustStability = trustIntelligence?.state?.stability ?? "Not established";
  const trustTrend = trustIntelligence?.state?.trend ?? "Not established";
  const tiGeneratedAt = trustIntelligence?.metadata?.generated_at ?? null;
  const trustOverviewValue = trustIntelligence
    ? formatPtlDisplayLabel(trustState)
    : trustIntelligenceLoading || (domainLoading && !domainErrors.claims)
      ? "Loading…"
      : trustIntelligenceError
        ? domainErrorLabel(trustIntelligenceError)
        : "Not established";
  const trustFreshnessDetail = tiGeneratedAt
    ? `Assessed ${displayDate(tiGeneratedAt)}`
    : trustIntelligenceLoading || (domainLoading && !domainErrors.claims)
      ? "Loading canonical assessment timestamp"
      : "Assessment timestamp not available";
  const financialPillar = findTrustPillar(trustIntelligence, ["FINANCIAL"]);
  const tradingPillar = findTrustPillar(trustIntelligence, ["TRADING"]);
  const riskPillar = findTrustPillar(trustIntelligence, ["RISK"]);
  const governancePillar = findTrustPillar(trustIntelligence, ["GOVERNANCE"]);
  const compliancePillar = findTrustPillar(trustIntelligence, ["COMPLIANCE"]);
  const tiClaim = latestMappedClaim(institutionalClaims, 12);
  const marketClaimLabels = new Map<number, string>([[3, "Financial"], [4, "Trading"], [5, "Risk"]]);
  const tiSubdomainCards = [
    ["cross-pillar-state", "Cross-pillar state", ["complete", "pillar_count", "required_pillar_count"]],
    ["institutional-state", "Institutional state", ["current_state", "confidence", "readiness"]],
    ["composition-drivers", "Composition & drivers", ["state_summary", "composition_mode", "methodology_version"]],
    ["coverage-confidence-readiness", "Coverage & readiness", ["coverage", "confidence", "readiness"]],
    ["stability-trend", "Stability & trend", ["stability", "trend", "current_state"]],
    ["material-change", "Material change", ["material_event_count", "state", "status"]],
    ["revalidation", "Revalidation", ["state", "required", "status"]],
    ["decision-context", "Decision context", ["diligence_delta_status", "institutional_use", "status"]],
  ] as const;
  const sourceConnections = institutionalEvidence?.source_topology.system_connections ?? [];
  const sourceNodes = iecTopology?.source_nodes ?? [];
  const sourceRelationships = iecTopology?.relationships ?? [];
  const normalizedIecSearch = iecCollectionSearch.trim().toLocaleLowerCase("en");
  const filteredSourceConnections = sourceConnections.filter((connection) => [
    connection.system_name, connection.vendor_name, connection.source_role, connection.state,
    connection.environment, connection.transport_type, connection.auth_mode, connection.source_node_state,
    connection.last_http_status,
  ].some((value) => String(value ?? "").toLocaleLowerCase("en").includes(normalizedIecSearch)));
  const filteredSourceNodes = sourceNodes.filter((node) => [
    node.source_label, node.source_category, node.state, node.connection_id,
  ].some((value) => String(value ?? "").toLocaleLowerCase("en").includes(normalizedIecSearch)));
  const filteredSourceRelationships = sourceRelationships.filter((relationship) => {
    const from = sourceNodes.find((node) => node.source_node_id === relationship.source_node_id)?.source_label ?? "Source node";
    const to = sourceNodes.find((node) => node.source_node_id === relationship.related_source_node_id)?.source_label ?? "Related source node";
    return [from, to, relationship.relationship_type, relationship.effective_from]
      .some((value) => String(value ?? "").toLocaleLowerCase("en").includes(normalizedIecSearch));
  });
  const visibleSourceConnections = iecCollectionShowAll ? filteredSourceConnections : filteredSourceConnections.slice(0, 4);
  const visibleSourceNodes = iecCollectionShowAll ? filteredSourceNodes : filteredSourceNodes.slice(0, 6);
  const visibleSourceRelationships = iecCollectionShowAll ? filteredSourceRelationships : filteredSourceRelationships.slice(0, 6);
  const latestDraft = publicationDrafts?.slice().sort((a, b) => (b.updated_at ?? b.created_at ?? "").localeCompare(a.updated_at ?? a.created_at ?? ""))[0] ?? null;


  if (loading) {
    return <div className="flex items-center gap-3 rounded-2xl border border-slate-200 bg-white p-8 text-sm text-slate-500"><LoaderCircle className="h-4 w-4 animate-spin" /> Loading the workspace-scoped profile presentation…</div>;
  }

  if (error) return <WorkspaceRequestFailureNotice error={error} areaLabel="institutional profile presentation" onRetry={() => setReloadToken((value) => value + 1)} />;

  if (!subject) {
    return (
      <section className="rounded-2xl border border-slate-200 bg-white p-8 text-center">
        <h1 className="text-lg font-semibold text-slate-950">Profile subject unavailable</h1>
        <p className="mt-2 text-sm text-slate-600">The selected subject is not available in this workspace.</p>
        <Link href={accessHref} className="mt-5 inline-flex items-center gap-2 rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white"><ArrowLeft className="h-3.5 w-3.5" /> Back to Profile Access</Link>
      </section>
    );
  }

  if (subject.profile_status !== "ACTIVE") {
    return (
      <section className="rounded-2xl border border-amber-200 bg-white p-8 shadow-sm">
        <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-amber-700">Profile lifecycle restriction</div>
        <h1 className="mt-2 text-xl font-semibold text-slate-950">This subject is not active</h1>
        <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">The institutional presentation is available only for an ACTIVE PTL subject. This viewing route does not activate or modify the subject.</p>
        <div className="mt-5 flex flex-wrap gap-2">
          <Link href={foundationHref} className="rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white">Open Profile Foundation</Link>
          <Link href={accessHref} className="rounded-xl border border-slate-300 px-4 py-2.5 text-xs font-semibold text-slate-700">Back to Profile Access</Link>
        </div>
      </section>
    );
  }

  if (subject.subject_type === "ACCOUNT") {
    const account = subject.account_identity;
    const accountFields = [
      ["Provider", account?.provider_name ?? "Not available"],
      ["Provider identifier", account?.provider_id ?? "Not available"],
      ["Platform", account?.platform ?? "Not declared"],
      ["Environment", formatPtlDisplayLabel(account?.environment ?? "UNKNOWN")],
      ["Identity state", formatPtlDisplayLabel(account?.identity_state ?? "NOT AVAILABLE")],
      ["Account reference", account?.provider_account_id_masked ?? "Not available"],
      ["Account type", account?.account_type ?? "Not declared"],
      ["Currency", account?.currency ?? "Not declared"],
      ["First observed", displayDate(account?.first_seen_at ?? null)],
      ["Last observed", displayDate(account?.last_seen_at ?? null)],
      ["Active provider-connection bindings", String(account?.active_provider_connection_count ?? 0)],
      ["Active provider-source-context bindings", String(account?.active_provider_source_context_count ?? 0)],
      ["Total source bindings", String(account?.source_count ?? 0)],
    ] as const;

    return (
      <div className="space-y-5">
        <header className="overflow-hidden rounded-2xl bg-gradient-to-br from-slate-950 via-blue-950 to-[#063b70] text-white shadow-md">
          <div className="border-b border-white/10 px-5 py-3 sm:px-7">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-xs font-semibold"><ShieldCheck className="h-4 w-4 text-cyan-300" /> TTL <span className="text-blue-200">Public Trust Layer</span></div>
              <div className="flex flex-wrap gap-2 text-[10px] font-semibold text-blue-100">
                <span className="rounded-full border border-white/20 px-2.5 py-1">Workspace {workspaceId}</span>
                <span className="rounded-full border border-emerald-300/30 bg-emerald-400/10 px-2.5 py-1 text-emerald-100">Internal account profile</span>
                <span className="rounded-full border border-white/20 px-2.5 py-1">External disclosure unavailable</span>
              </div>
            </div>
          </div>
          <div className="p-5 sm:p-7">
            <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.17em] text-cyan-200"><Database className="h-4 w-4" /> Account · Active PTL subject</div>
            <h1 className="mt-3 break-words text-2xl font-semibold tracking-tight sm:text-4xl [overflow-wrap:anywhere]">{subject.display_name}</h1>
            <p className="mt-2 max-w-3xl text-sm leading-6 text-blue-100">Canonical account identity presentation from Institutional Source Topology. This profile does not infer parent institution, account ownership, trading performance, financial position, risk outcomes or verification status beyond explicitly materialized source fields.</p>
            <div className="mt-4 flex flex-wrap gap-2">
              <span className="rounded-full border border-white/20 bg-white/10 px-3 py-1.5 text-[10px] font-semibold">Profile version {subject.version}</span>
              <span className="rounded-full border border-white/20 bg-white/10 px-3 py-1.5 text-[10px] font-semibold">{formatPtlDisplayLabel(account?.identity_state ?? "NOT AVAILABLE")}</span>
              <span className="rounded-full border border-white/20 bg-white/10 px-3 py-1.5 text-[10px] font-semibold">BrokerAccount link not reconciled</span>
            </div>
          </div>
        </header>

        <nav aria-label="Account profile sections" className="flex flex-wrap gap-2">
          <a href="#account-overview" className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-[11px] font-semibold text-slate-700">Overview</a>
          <a href="#account-identity" className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-[11px] font-semibold text-slate-700">Identity & Source Connections</a>
        </nav>

        <section id="account-overview" className="scroll-mt-24 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
          <SectionHeading eyebrow="Account profile · Overview" title="Canonical account identity" detail="This PTL account subject references one workspace-scoped Institutional Source Topology account. The provider registry remains the identity authority." />
          {account ? (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {accountFields.map(([label, value]) => (
                <article key={label} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">{label}</div>
                  <div className="mt-1 break-words text-sm font-semibold text-slate-900 [overflow-wrap:anywhere]">{value}</div>
                </article>
              ))}
            </div>
          ) : (
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs leading-5 text-amber-950">The canonical account identity projection is unavailable. No account values have been inferred.</div>
          )}
        </section>

        <section id="account-identity" className="scroll-mt-24 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
          <SectionHeading eyebrow="Account profile · Identity & source connections" title="Provider and source-binding state" detail="Only safe identity metadata and source-binding counts are presented. Connection credentials, raw provider metadata, source payloads and secrets are never part of this PTL profile." />
          <div className="grid gap-3 sm:grid-cols-2">
            <article className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Active authoritative bindings</div>
              <div className="mt-2 text-2xl font-semibold tabular-nums text-slate-950">{account?.active_authoritative_binding_count ?? "—"}</div>
              <p className="mt-1 text-[10px] leading-5 text-slate-500">Provider connection and provider source context bindings.</p>
            </article>
            <article className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">BrokerAccount reconciliation</div>
              <div className="mt-2 text-sm font-semibold text-slate-900">NOT RECONCILED</div>
              <p className="mt-1 text-[10px] leading-5 text-slate-500">The BrokerAccount identity contains server/environment dimensions not represented by an equivalent explicit workspace-account link. No automatic identity merge is performed.</p>
            </article>
          </div>
          <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-[11px] leading-5 text-amber-950">
            <div className="font-semibold">Internal identity presentation only</div>
            <p className="mt-1">This account profile does not currently expose account-scoped analytics, event timelines, evidence, market dependencies, investigations, claim governance or external publication. Those projections must be implemented against their authoritative domain contracts and exact account scope before being displayed.</p>
          </div>
        </section>

        <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
          <p className="text-[10px] leading-5 text-slate-600">Opening this account profile is read-only. It does not activate a provider connection, alter source bindings, reconcile BrokerAccount identities, publish data or grant recipient access.</p>
          <Link href={accessHref} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-100"><ArrowLeft className="h-3.5 w-3.5" /> Back to Profile Access</Link>
        </section>
      </div>
    );
  }

  const isInstitution = subject.subject_type === "INSTITUTION";
  const navItems: Array<[string, string]> = isInstitution ? [
    ["overview", "Overview"],
    ["identity-iec", "Identity & IEC"],
    ["relationships", "Funds & Strategies"],
    ["profile-sections", "Profile Sections"],
    ["financial-trading", "Financial & Trading"],
    ["risk-market", "Risk & Market"],
    ["evidence", "Evidence"],
    ["claims-tvs", "Claims & Representations"],
    ["trust-intelligence", "Trust Intelligence"],
    ["iis-investigations", "IIS Investigations"],
    ["governance-compliance", "Governance & Compliance"],
    ["publications-disclosure", "Publications & Disclosure"],
  ] : [
    ["overview", "Overview"],
    ["relationships", "Relationships"],
    ["profile-sections", "Profile Sections"],
  ];
    const trustSignalEntries = pillarEntries(trustIntelligence);

  return (
    <div className="space-y-5">
      <header className="overflow-hidden rounded-2xl bg-gradient-to-br from-slate-950 via-blue-950 to-[#063b70] text-white shadow-md">
        <div className="border-b border-white/10 px-5 py-3 sm:px-7">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-xs font-semibold"><ShieldCheck className="h-4 w-4 text-cyan-300" /> TTL <span className="text-blue-200">Public Trust Layer</span></div>
            <div className="flex flex-wrap gap-2 text-[10px] font-semibold text-blue-100"><span className="rounded-full border border-white/20 px-2.5 py-1">Workspace {workspaceId}</span><span className="rounded-full border border-emerald-300/30 bg-emerald-400/10 px-2.5 py-1 text-emerald-100">Internal profile</span><span className="rounded-full border border-white/20 px-2.5 py-1">Not published</span></div>
          </div>
        </div>
        <div className="grid gap-6 p-5 sm:p-7 lg:grid-cols-[minmax(0,1.5fr)_minmax(250px,0.8fr)] lg:items-end">
          <div>
            <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.17em] text-cyan-200">{typeIcon(subject.subject_type)} {typeLabel(subject.subject_type)} · Active PTL subject</div>
            <h1 className="mt-3 break-words text-2xl font-semibold tracking-tight sm:text-4xl [overflow-wrap:anywhere]">{subject.display_name}</h1>
            <p className="mt-2 max-w-2xl text-sm leading-6 text-blue-100">{subject.description?.trim() || "Institutional profile consolidated from the subject's explicitly connected TTL domain records."}</p>
            <div className="mt-4 flex flex-wrap gap-2">
              <span className="rounded-full border border-white/20 bg-white/10 px-3 py-1.5 text-[10px] font-semibold">{subject.subject_code}</span>
              <span className="rounded-full border border-white/20 bg-white/10 px-3 py-1.5 text-[10px] font-semibold">Profile version {subject.version}</span>
              <span className="rounded-full border border-white/20 bg-white/10 px-3 py-1.5 text-[10px] font-semibold">{subject.iec_institutional_profile_id ? "IEC identity linked" : "No IEC identity link"}</span>
            </div>
          </div>
          <div className="flex flex-wrap gap-2 lg:justify-end">
            <Link href={accessHref} className="inline-flex items-center gap-2 rounded-xl border border-white/25 bg-white/10 px-4 py-2.5 text-xs font-semibold text-white hover:bg-white/15"><ArrowLeft className="h-3.5 w-3.5" /> Profile Access</Link>
            {subject.subject_type !== "ACCOUNT" ? (
              <Link href={pillarProfilesHref} className="inline-flex items-center gap-2 rounded-xl border border-cyan-200/40 bg-cyan-300/15 px-4 py-2.5 text-xs font-semibold text-white hover:bg-cyan-300/25">
                <Layers3 className="h-3.5 w-3.5" /> Twelve pillar profiles
              </Link>
            ) : null}
            <Link href={foundationHref} className="inline-flex items-center gap-2 rounded-xl bg-white px-4 py-2.5 text-xs font-semibold text-slate-950 hover:bg-blue-50">Edit Foundation <ArrowRight className="h-3.5 w-3.5" /></Link>
          </div>
        </div>
      </header>

      {isInstitution ? (
        <section aria-label="Institutional intelligence summary" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-6">
          <MetricCard label="Evidence records" value={institutionalEvidence ? institutionalEvidence.evidence_count.toLocaleString() : "—"} detail={institutionalEvidence ? `${institutionalEvidence.source_topology.system_connection_count} IEC connections` : "Institution-scoped registry projection"} icon={<Database className="h-4 w-4" />} />
          <MetricCard label="Mapped claims" value={institutionalClaims ? institutionalClaims.total_mapped_claim_versions.toLocaleString() : "—"} detail="Exact IEC source-connection scope" icon={<FileCheck2 className="h-4 w-4" />} />
          <MetricCard label="Trust Intelligence" value={trustOverviewValue} detail={tiClaim ? `P12 claim v${tiClaim.version_number} · ${trustFreshnessDetail}` : "No mapped P12 claim"} icon={<BadgeCheck className="h-4 w-4" />} />
          <MetricCard label="IIS cases" value={institutionalInvestigations ? institutionalInvestigations.accessible_case_count.toLocaleString() : "—"} detail={institutionalInvestigations ? "Accessible to this user" : iisAccessPurpose ? "Subject to case authorization" : "Access purpose required"} icon={<Search className="h-4 w-4" />} />
          <MetricCard label="Related funds" value={relationshipPathLoading ? "Loading…" : relationshipPathError ? "Unavailable" : String(relatedFundCount)} detail={relationshipPathTruncated ? "Bounded graph; additional links may exist" : "Active PTL links; subject lifecycle shown below"} icon={<Wallet className="h-4 w-4" />} />
          <MetricCard label="Related strategies" value={relationshipPathLoading ? "Loading…" : relationshipPathError ? "Unavailable" : String(relatedStrategyCount)} detail={relationshipPathTruncated ? "Bounded graph; additional links may exist" : "Active PTL links; subject lifecycle shown below"} icon={<Target className="h-4 w-4" />} />
        </section>
      ) : null}

      <nav aria-label="Institutional profile sections" className="sticky top-0 z-20 flex gap-1 overflow-x-auto rounded-xl border border-slate-200 bg-white/95 p-1.5 shadow-sm backdrop-blur">
        {navItems.map(([id, label]) => (
          <a key={id} href={`#${id}`} className="shrink-0 rounded-lg px-3 py-2 text-[10px] font-semibold text-slate-600 hover:bg-slate-100 hover:text-slate-950">{label}</a>
        ))}
      </nav>

      <section id="overview" className="scroll-mt-24 space-y-4">
        <SectionHeading eyebrow="01 · Institutional overview" title="Institutional profile at a glance" detail="A consolidated overview of the current PTL subject and the canonical TTL domains explicitly associated with this institutional identity. Each domain remains authoritative for its own records and access policy." />
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <Field label="Subject type" value={typeLabel(subject.subject_type)} />
          <Field label="Legal name" value={subject.legal_name} />
          <Field label="Jurisdiction" value={subject.jurisdiction} />
          <Field label="Profile version" value={String(subject.version)} />
          <Field label="Lifecycle" value={formatPtlDisplayLabel(subject.profile_status)} />
          <Field label="Subject code" value={subject.subject_code} />
          <Field label="IEC identity association" value={subject.iec_institutional_profile_id ? "Linked to an existing IEC institutional identity" : "No IEC identity linked"} />
          <div className="min-w-0 rounded-xl border border-slate-200 bg-white px-4 py-3"><div className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-500">Website</div>{websiteHref ? <a href={websiteHref} target="_blank" rel="noopener noreferrer" className="mt-1 inline-flex max-w-full items-center gap-1 break-all text-sm font-semibold text-blue-700 hover:underline"><Globe2 className="h-3.5 w-3.5 shrink-0" />{subject.website_url}</a> : <div className="mt-1 text-sm font-semibold text-slate-900">{subject.website_url ? "URL not eligible for external navigation" : "Not declared"}</div>}</div>
        </div>
        <div className="grid gap-3 lg:grid-cols-3">
          <article className="rounded-xl border border-slate-200 bg-white p-4"><div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">Trust Intelligence state</h3><DomainStatus status={trustIntelligence ? "AVAILABLE" : trustIntelligenceError ? domainErrorLabel(trustIntelligenceError) : trustIntelligenceLoading || (domainLoading && !domainErrors.claims) ? "LOADING" : "NOT ESTABLISHED"} /></div><div className="mt-2 text-xl font-semibold text-slate-950">{trustOverviewValue}</div><p className="mt-1 text-[10px] text-slate-500">Confidence: {trustConfidence} · Readiness: {trustReadiness}</p><p className="mt-1 text-[9px] text-slate-500">{trustFreshnessDetail}</p></article>
          <article className="rounded-xl border border-slate-200 bg-white p-4"><div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">Evidence & claims coverage</h3><DomainStatus status={institutionalEvidence && institutionalClaims ? "AVAILABLE" : "PARTIAL"} /></div><div className="mt-2 text-sm font-semibold text-slate-950">{institutionalEvidence?.evidence_count.toLocaleString() ?? "Not loaded"} evidence · {institutionalClaims?.total_mapped_claim_versions.toLocaleString() ?? "Not loaded"} claim versions</div><p className="mt-1 text-[10px] text-slate-500">Coverage and mapping remain separate canonical domain facts.</p></article>
          <article className="rounded-xl border border-slate-200 bg-white p-4"><div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">IIS access posture</h3><DomainStatus status={institutionalInvestigations ? "AVAILABLE" : iisAccessPurpose ? domainErrorLabel(domainErrors.investigations) : "ACCESS PURPOSE REQUIRED"} /></div><div className="mt-2 text-sm font-semibold text-slate-950">{institutionalInvestigations ? `${institutionalInvestigations.accessible_case_count} accessible cases` : "Case detail protected"}</div><p className="mt-1 text-[10px] text-slate-500">IIS independently enforces access purpose, assignment, classification and clearance.</p></article>
        </div>
        <div className="rounded-xl border border-blue-200 bg-blue-50/70 px-4 py-3 text-xs leading-5 text-blue-950"><div className="flex items-start gap-2"><ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" /><p>This is an internal institutional intelligence view. A declared identity or IEC association is not, by itself, evidence verification, institutional endorsement or public approval. No value is inferred for an unavailable canonical domain metric.</p></div></div>
        <p className="text-[9px] leading-4 text-slate-500">Financial & Trading and Risk & Market sections surface only exact subject-linked canonical TI signals and claim-context snapshots. Any broader source-owned performance or risk projection remains deferred until its own subject-scoped contract is available. Workspace-wide metrics are not substituted here.</p>
      </section>

      {isInstitution ? <section id="identity-iec" className="scroll-mt-24 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <SectionHeading eyebrow="02 · Institutional identity and connectivity" title="Identity & IEC" detail="The IEC institutional profile is the canonical connection anchor. Source topology and connection metadata are displayed without revealing secrets, credentials, raw authorization scopes or private payloads." />
        <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-500">Canonical IEC institutional identity</div>
              <h3 className="mt-1 break-words text-sm font-semibold text-slate-950">{iecTopology?.profile.legal_name ?? subject.legal_name ?? subject.display_name}</h3>
              <p className="mt-1 break-all text-[9px] text-slate-500">Institutional profile ID · {subject.iec_institutional_profile_id ?? "No IEC identity linked"}</p>
            </div>
            <DomainStatus status={iecTopology ? "CONNECTED" : iecErrors.topology ? domainErrorLabel(iecErrors.topology) : iecLoading ? "LOADING" : "NOT AVAILABLE"} />
          </div>
          <div className="mt-3 grid gap-2 sm:grid-cols-3">
            <Field label="Institution type" value={formatPtlDisplayLabel(iecTopology?.profile.institution_type)} />
            <Field label="Jurisdiction" value={iecTopology?.profile.jurisdiction ?? subject.jurisdiction} />
            <Field label="Acquisition posture" value={iecTopology ? (iecTopology.acquisition_enabled ? "Enabled under IEC controls" : `Disabled${iecTopology.acquisition_disabled_reason ? ` · ${iecTopology.acquisition_disabled_reason}` : ""}`) : "Not available"} />
          </div>
        </div>

        <div className="mt-3 rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-xs font-semibold text-slate-900">IEC connectivity register</h3>
              <p className="mt-0.5 text-[9px] text-slate-500">Inspect registered systems, declared source topology and canonical source relationships.</p>
            </div>
            <div className="flex flex-wrap gap-1.5 text-[9px] font-semibold">
              <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-slate-600">{sourceConnections.length} systems</span>
              <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-slate-600">{sourceNodes.length} nodes</span>
              <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-slate-600">{sourceRelationships.length} relationships</span>
            </div>
          </div>

          <div className="mt-3 flex flex-col gap-2 lg:flex-row lg:items-center lg:justify-between">
            <div role="tablist" aria-label="IEC connectivity views" className="flex flex-wrap gap-1 rounded-lg bg-slate-100 p-1">
              {([
                ["connections", "Source systems", sourceConnections.length],
                ["topology", "Source topology", sourceNodes.length],
                ["relationships", "Relationships", sourceRelationships.length],
              ] as const).map(([view, label, count]) => (
                <button key={view} type="button" role="tab" aria-selected={iecCollectionView === view} onClick={() => { setIecCollectionView(view); setIecCollectionShowAll(false); setExpandedIecConnection(null); }} className={`rounded-md px-3 py-2 text-[9px] font-semibold transition ${iecCollectionView === view ? "bg-white text-slate-950 shadow-sm" : "text-slate-600 hover:bg-white/70"}`}>
                  {label} <span className="ml-1 text-slate-400">{count}</span>
                </button>
              ))}
            </div>
            <label className="relative block w-full lg:max-w-xs">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input value={iecCollectionSearch} onChange={(event) => { setIecCollectionSearch(event.target.value); setIecCollectionShowAll(false); }} placeholder="Search this IEC view…" aria-label="Search IEC records" className="w-full rounded-lg border border-slate-200 bg-white py-2 pl-9 pr-3 text-[10px] text-slate-800 outline-none placeholder:text-slate-400 focus:border-blue-400 focus:ring-2 focus:ring-blue-100" />
            </label>
          </div>

          {iecCollectionView === "connections" ? (
            <>
              {filteredSourceConnections.length ? <div className="mt-3 max-h-[30rem] overflow-y-auto pr-1">
                <div className="grid gap-2 md:grid-cols-2">
                  {visibleSourceConnections.map((connection, index) => {
                    const connectionKey = `${connection.system_name}-${connection.source_role}-${index}`;
                    const expanded = expandedIecConnection === connectionKey;
                    return <article key={connectionKey} className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="break-words text-[10px] font-semibold leading-4 text-slate-900">{connection.system_name}</div>
                          <div className="mt-0.5 text-[9px] text-slate-500">{connection.vendor_name} · {formatPtlDisplayLabel(connection.source_role)}</div>
                        </div>
                        <DomainStatus status={sourceConnectionStatusLabel(connection.state)} />
                      </div>
                      <div className="mt-2 flex flex-wrap gap-1.5 text-[8px] font-semibold">
                        <span className={`rounded-full border px-2 py-1 ${String(connection.environment).toUpperCase() === "TEST" ? "border-amber-200 bg-amber-50 text-amber-800" : "border-slate-200 bg-white text-slate-600"}`}>{formatPtlDisplayLabel(connection.environment)} environment</span>
                        <span className="rounded-full border border-slate-200 bg-white px-2 py-1 text-slate-600">{formatPtlDisplayLabel(connection.transport_type)}</span>
                        <span className={`rounded-full border px-2 py-1 ${String(connection.auth_mode).toUpperCase() === "NONE" ? "border-amber-200 bg-amber-50 text-amber-800" : "border-slate-200 bg-white text-slate-600"}`}>Auth: {formatPtlDisplayLabel(connection.auth_mode)}</span>
                        <span className="rounded-full border border-slate-200 bg-white px-2 py-1 text-slate-600">Source node: {formatPtlDisplayLabel(connection.source_node_state)}</span>
                      </div>
                      <button type="button" aria-expanded={expanded} onClick={() => setExpandedIecConnection(expanded ? null : connectionKey)} className="mt-2 text-[9px] font-semibold text-blue-700 hover:underline">{expanded ? "Hide technical details" : "Show technical details"}</button>
                      {expanded ? <div className="mt-2 border-t border-slate-200 pt-2 text-[9px] leading-4 text-slate-500" data-testid={`iec-connection-details-${index}`}>
                        <div>Last IEC test: {connection.last_http_status !== null ? `HTTP ${connection.last_http_status}` : "No HTTP status recorded"} · {displayDate(connection.last_test_at)}</div>
                        <div>Last capability discovery: {displayDate(connection.last_discovery_at)}</div>
                      </div> : null}
                    </article>;
                  })}
                </div>
              </div> : <p className="mt-3 rounded-lg bg-slate-50 p-4 text-[10px] text-slate-500">{sourceConnections.length ? "No registered systems match this search." : "No system connections are available through the current institutional evidence projection."}</p>}
              {filteredSourceConnections.length > 4 ? <button type="button" onClick={() => setIecCollectionShowAll((value) => !value)} className="mt-3 rounded-lg border border-slate-200 px-3 py-2 text-[9px] font-semibold text-slate-700 hover:bg-slate-50">{iecCollectionShowAll ? "Show fewer systems" : `Show all ${filteredSourceConnections.length} matching systems`}</button> : null}
            </>
          ) : null}

          {iecCollectionView === "topology" ? (
            <>
              {iecErrors.topology ? <p className="mt-3 rounded-lg bg-amber-50 p-3 text-[10px] text-amber-800">IEC topology is not available to this user. The remaining profile domains are independent.</p> : filteredSourceNodes.length ? <div className="mt-3 max-h-[30rem] overflow-y-auto pr-1"><div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">{visibleSourceNodes.map((node) => <article key={node.source_node_id} className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-3"><div className="flex items-start justify-between gap-2"><span className="break-words text-[10px] font-semibold text-slate-900">{node.source_label}</span><DomainStatus status={formatPtlDisplayLabel(node.state).toUpperCase()} /></div><div className="mt-1 text-[9px] text-slate-500">{formatPtlDisplayLabel(node.source_category)} · {node.connection_id ? "Registered connection reference present" : "No direct connection reference"}</div></article>)}</div></div> : <p className="mt-3 rounded-lg bg-slate-50 p-4 text-[10px] text-slate-500">{sourceNodes.length ? "No source nodes match this search." : "No IEC source nodes were returned for this institutional identity."}</p>}
              {!iecErrors.topology && filteredSourceNodes.length > 6 ? <button type="button" onClick={() => setIecCollectionShowAll((value) => !value)} className="mt-3 rounded-lg border border-slate-200 px-3 py-2 text-[9px] font-semibold text-slate-700 hover:bg-slate-50">{iecCollectionShowAll ? "Show fewer nodes" : `Show all ${filteredSourceNodes.length} matching nodes`}</button> : null}
            </>
          ) : null}

          {iecCollectionView === "relationships" ? (
            <>
              {filteredSourceRelationships.length ? <div className="mt-3 max-h-[30rem] overflow-y-auto pr-1"><div className="grid gap-2 md:grid-cols-2">{visibleSourceRelationships.map((relationship) => {
                const from = sourceNodes.find((node) => node.source_node_id === relationship.source_node_id)?.source_label ?? "Source node";
                const to = sourceNodes.find((node) => node.source_node_id === relationship.related_source_node_id)?.source_label ?? "Related source node";
                return <article key={relationship.relationship_id} className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-3"><div className="break-words text-[10px] font-semibold leading-4 text-slate-900">{from} → {to}</div><div className="mt-1 text-[9px] text-slate-500">{formatPtlDisplayLabel(relationship.relationship_type)} · Effective from {displayDate(relationship.effective_from)}</div></article>;
              })}</div></div> : <p className="mt-3 rounded-lg bg-slate-50 p-4 text-[10px] text-slate-500">{sourceRelationships.length ? "No source relationships match this search." : "No IEC source relationships were returned for this identity."}</p>}
              {filteredSourceRelationships.length > 6 ? <button type="button" onClick={() => setIecCollectionShowAll((value) => !value)} className="mt-3 rounded-lg border border-slate-200 px-3 py-2 text-[9px] font-semibold text-slate-700 hover:bg-slate-50">{iecCollectionShowAll ? "Show fewer relationships" : `Show all ${filteredSourceRelationships.length} matching relationships`}</button> : null}
            </>
          ) : null}
          <p className="mt-3 border-t border-slate-100 pt-3 text-[9px] leading-4 text-slate-500">Environment, transport, authentication mode, HTTP test and capability-discovery timestamps are technical connection metadata only. They do not establish provider authority, licence validity, effective authorization, successful acquisition or operating effectiveness. The IEC acquisition posture above remains authoritative.</p>
        </div>
      </section> : null}

      <section id="relationships" className="scroll-mt-24 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <SectionHeading eyebrow="03 · Governed entity relationships" title="Related funds and strategies" detail="The graph is derived from active, currently effective, workspace-scoped PTL relationship records. Linked DRAFT subjects remain visible with their own lifecycle state; only ACTIVE subjects can open their own full presentation. Discovery candidates are not treated as established relationships. These records express governed institution-to-fund, institution-to-strategy and fund-to-strategy associations; they are not legal ownership, parent/subsidiary or control evidence." />
        {relationshipPathError ? <div className="mb-3"><WorkspaceRequestFailureNotice error={relationshipPathError} areaLabel="profile relationship graph" onRetry={() => setReloadToken((value) => value + 1)} /></div> : null}
        <div className="grid gap-3 lg:grid-cols-2">
          <article className="rounded-xl border border-slate-200 bg-slate-50 p-4">
            <div className="flex items-center gap-2 text-xs font-semibold text-slate-900"><Landmark className="h-4 w-4 text-teal-700" /> Institution</div>
            <div className="mt-2 rounded-lg border border-teal-200 bg-white p-3"><div className="text-[10px] font-bold text-slate-900">{subject.display_name}</div><div className="mt-1 text-[9px] text-slate-500">Primary PTL institution subject · {formatPtlDisplayLabel(subject.profile_status)}</div></div>
            <div className="mt-3 flex items-center gap-2 text-[10px] font-semibold text-slate-600"><GitBranch className="h-3.5 w-3.5" /> {relationshipPathLoading ? "Loading relationship graph…" : relationshipPathError ? "Relationship graph unavailable" : `${directFunds.length} active institution-to-fund relationships`}</div>
            <div className="mt-2 space-y-2">{directFunds.map(({ relationship, related }) => related ? <div key={relationship.relationship_id} className="rounded-lg border border-blue-200 bg-white p-3"><div className="flex items-center justify-between gap-2"><span className="text-[10px] font-semibold text-slate-900">{related.display_name}</span><DomainStatus status={formatPtlDisplayLabel(related.profile_status).toUpperCase()} /></div><div className="mt-1 text-[9px] text-slate-500">{formatPtlDisplayLabel(relationship.relationship_type)} · Relationship ACTIVE · Effective from {displayDate(relationship.effective_from)}</div></div> : null)}{!directFunds.length && !relationshipPathLoading && !relationshipPathError ? <p className="text-[10px] text-slate-500">No active institution-to-fund relationship is recorded.</p> : null}</div>
          </article>
          <article className="rounded-xl border border-slate-200 bg-slate-50 p-4">
            <div className="flex items-center justify-between gap-2"><div className="flex items-center gap-2 text-xs font-semibold text-slate-900"><Target className="h-4 w-4 text-amber-700" /> Institution-linked strategies</div><DomainStatus status={relationshipPathLoading ? "LOADING" : relationshipPathError ? "PARTIAL" : "AVAILABLE"} /></div>
            <div className="mt-2 space-y-2">
              {directStrategies.map(({ relationship, related }) => related ? <div key={relationship.relationship_id} className="rounded-lg border border-amber-200 bg-white p-3"><div className="flex items-center justify-between gap-2"><span className="text-[10px] font-semibold text-slate-900">{related.display_name}</span><DomainStatus status={formatPtlDisplayLabel(related.profile_status).toUpperCase()} /></div><div className="mt-1 text-[9px] text-slate-500">Direct institution relationship · Relationship ACTIVE · Effective from {displayDate(relationship.effective_from)}</div></div> : null)}
              {relationshipPaths.map((path) => <div key={`${path.fund.subject_id}-${path.strategy.subject_id}-${path.strategyRelationship.relationship_id}`} className="rounded-lg border border-amber-200 bg-white p-3"><div className="flex items-center justify-between gap-2"><div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Via {path.fund.display_name}</div><DomainStatus status={formatPtlDisplayLabel(path.fund.profile_status).toUpperCase()} /></div><div className="mt-1 flex flex-wrap items-center justify-between gap-2"><span className="text-[10px] font-semibold text-slate-900">{path.strategy.display_name}</span><DomainStatus status={formatPtlDisplayLabel(path.strategy.profile_status).toUpperCase()} /></div><div className="mt-1 text-[9px] text-slate-500">{formatPtlDisplayLabel(path.strategyRelationship.relationship_type)} · Relationship ACTIVE · Effective from {displayDate(path.strategyRelationship.effective_from)}</div></div>)}
              {!directStrategies.length && !relationshipPaths.length && !relationshipPathLoading ? <p className="text-[10px] text-slate-500">No active institution- or fund-to-strategy relationships are recorded.</p> : null}
              {relationshipPathError ? <p className="text-[10px] text-amber-800">The bounded canonical PTL relationship graph could not be loaded. No fund or strategy relationships are inferred from incomplete data.</p> : null}
              {relationshipPathTruncated ? <p className="text-[10px] text-amber-800">The bounded institutional relationship graph reached its edge limit. Some related paths may not be displayed; the canonical PTL relationship records remain authoritative.</p> : null}
            </div>
          </article>
        </div>
      </section>

      <section id="profile-sections" className="scroll-mt-24 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <SectionHeading eyebrow="04 · Profile structure" title="Institutional profile structure and source coverage" detail="This read-only matrix is the single inventory of the nine institutional profile sections. Inclusion identifies a content destination; the assessment and remaining requirements show what is and is not established." />
        {isInstitution ? <InstitutionalProfileSectionCoverage
          workspaceId={workspaceId}
          includedSections={includedSections}
          hasIecIdentity={Boolean(subject.iec_institutional_profile_id)}
          activeRelationshipCount={relatedSubjects.length}
          sourceConnectionCount={sourceConnections.length}
          sourceNodeCount={sourceNodes.length}
          hasGovernanceSummary={Boolean(governancePillar || compliancePillar || iecGrants?.length || iecEvents.length)}
          hasFinancialSummary={Boolean(financialPillar)}
          hasTradingSummary={Boolean(tradingPillar)}
          hasRiskSummary={Boolean(riskPillar)}
          mappedClaimVersionCount={institutionalClaims?.total_mapped_claim_versions ?? null}
          hasTrustAssessment={Boolean(trustIntelligence)}
          ownershipContent={includedSections.some((section) => String(section).toLowerCase() === "ownership_and_structure") ? <PTLOwnershipStructureReadOnly workspaceId={workspaceId} subjectId={subject.subject_id} /> : null}
        /> : null}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3"><span className="text-[9px] text-slate-500">Configuration version {configuration?.version ?? "Not loaded"}</span><Link href={foundationHref} className="inline-flex items-center gap-1 text-[10px] font-semibold text-blue-700 hover:underline">Manage profile sections <ArrowRight className="h-3 w-3" /></Link></div>
      </section>

      {isInstitution ? <>
      <section id="financial-trading" className="scroll-mt-24 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <SectionHeading eyebrow="05 · Financial and trading intelligence" title="Financial & Trading Performance" detail="Performance and financial/trading intelligence use analytical signals from the exact Trust Intelligence assessment mapped to the institution's P12 claim. It does not substitute workspace-wide account, ledger or trade totals for subject-specific results." />
        <div className="grid gap-3 lg:grid-cols-2">
          {[{ label: "Financial", pillar: financialPillar, empty: "No subject-linked financial analytical signals are present in the exact Trust Intelligence projection." }, { label: "Trading", pillar: tradingPillar, empty: "No subject-linked trading analytical signals are present in the exact Trust Intelligence projection." }].map((item) => <article key={item.label} className="rounded-xl border border-slate-200 bg-slate-50 p-4"><div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">{item.label}</h3><DomainStatus status={item.pillar?.analytics?.available ? "AVAILABLE" : trustIntelligenceError ? domainErrorLabel(trustIntelligenceError) : trustIntelligenceLoading ? "LOADING" : "NOT ESTABLISHED"} /></div><div className="mt-2 text-sm font-semibold text-slate-950">{item.pillar ? pillarState(item.pillar) : "Not established"}</div><PillarSignals pillar={item.pillar} emptyLabel={item.empty} /></article>)}
        </div>
        <div className="mt-4 grid gap-3 lg:grid-cols-2"><article className="rounded-xl border border-slate-200 bg-slate-50 p-4"><h3 className="text-xs font-semibold text-slate-900">Mapped Financial claim versions</h3><MappedClaimVersions projection={institutionalClaims} pillarNumber={3} workspaceId={workspaceId} /></article><article className="rounded-xl border border-slate-200 bg-slate-50 p-4"><h3 className="text-xs font-semibold text-slate-900">Mapped Trading claim versions</h3><MappedClaimVersions projection={institutionalClaims} pillarNumber={4} workspaceId={workspaceId} /></article></div>
        <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-[10px] leading-5 text-slate-600">The profile does not call workspace-wide trading records or financial account summaries. Subject-specific source projections must be established through canonical claim and institutional source relationships before raw performance metrics can be displayed.</div>
      </section>

      <section id="risk-market" className="scroll-mt-24 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <SectionHeading eyebrow="06 · Risk and market intelligence" title="Risk & Exposure and Market Environment" detail="Risk & Exposure signals come from the institution's exact Trust Intelligence assessment. Market context snapshots are retrieved only for mapped P03/P04/P05 claim versions and are matched back to the exact workspace, claim and version." />
        <div className="grid gap-3 lg:grid-cols-2">
          <article className="rounded-xl border border-slate-200 bg-slate-50 p-4"><div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">Canonical risk assessment</h3><DomainStatus status={riskPillar?.analytics?.available ? "AVAILABLE" : trustIntelligenceError ? domainErrorLabel(trustIntelligenceError) : trustIntelligenceLoading ? "LOADING" : "NOT ESTABLISHED"} /></div><div className="mt-2 text-sm font-semibold text-slate-950">{riskPillar ? pillarState(riskPillar) : "Not established"}</div><PillarSignals pillar={riskPillar} emptyLabel="No institution-specific risk analytical signals are available in the mapped Trust Intelligence projection." /></article>
          <article className="rounded-xl border border-slate-200 bg-slate-50 p-4"><div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">Market Environment claim contexts</h3><DomainStatus status={marketContextLoading ? "LOADING" : marketContexts.length ? "AVAILABLE" : Object.keys(marketContextErrors).length ? "PARTIAL" : "NOT AVAILABLE"} /></div>
            <div className="mt-3 space-y-2">
              {marketContexts.map((context) => { const isGlobalContext = context.market_scope_code.trim().toUpperCase() === "GLOBAL"; return <div key={`${context.claim_id}-${context.version_number}`} className="rounded-lg border border-slate-200 bg-white p-3"><div className="flex items-center justify-between gap-2"><span className="text-[10px] font-semibold text-slate-900">{marketClaimLabels.get([3, 4, 5].find((pillar) => latestMappedClaim(institutionalClaims, pillar)?.claim_id === context.claim_id) ?? 0) ?? "Mapped claim"}</span><DomainStatus status={marketContextStatusLabel(context)} /></div><div className="mt-1 text-[9px] text-slate-500">Claim {context.claim_id} · v{context.version_number} · Snapshot v{context.snapshot_version}</div><div className="mt-1 text-[9px] text-slate-500">Scope: {context.market_scope_code} · Dimensions: {context.dimension_codes.length}</div>{isGlobalContext ? <p className="mt-1 text-[9px] leading-4 text-amber-800">Global market context only. This snapshot is not an institution-specific market observation or risk assessment.</p> : null}<div className="mt-1 text-[9px] text-slate-500">Period: {context.scope_period_start ?? "Unspecified"} to {context.scope_period_end ?? "Unspecified"}</div><div className="mt-1 font-mono text-[9px] text-slate-500">Snapshot SHA-256: {abbreviatedHash(context.snapshot_hash)}</div></div>; })}
              {!marketContexts.length && !marketContextLoading ? <p className="text-[10px] text-slate-500">No matching P03/P04/P05 claim-context snapshots are available for this institution.</p> : null}
              {Object.entries(marketContextErrors).map(([pillar, failure]) => <p key={pillar} className="text-[9px] text-amber-800">P{pillar}: {domainErrorLabel(failure)}. The other market contexts remain independent.</p>)}
            </div>
          </article>
        </div>
        <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4"><h3 className="text-xs font-semibold text-slate-900">Mapped Risk claim versions</h3><MappedClaimVersions projection={institutionalClaims} pillarNumber={5} workspaceId={workspaceId} /></div>
      </section>

      <section id="evidence" className="scroll-mt-24 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <SectionHeading eyebrow="07 · Evidence and provenance" title="Institutional Evidence Registry" detail="Records are included only through the exact IEC institutional identity and source topology. The profile shows a small, bounded sample; the registry remains authoritative for full records, evidence payloads and provenance inspection." />
        <div className="grid gap-3 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)]">
          <article className="rounded-xl bg-slate-950 p-5 text-white"><div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold">Canonical evidence records</h3><DomainStatus status={institutionalEvidence?.availability ?? (domainErrors.evidence ? domainErrorLabel(domainErrors.evidence) : domainLoading ? "LOADING" : "NOT LOADED")} /></div><div className="mt-3 text-3xl font-semibold tabular-nums">{institutionalEvidence?.evidence_count.toLocaleString() ?? "—"}</div><p className="mt-1 text-[10px] text-slate-300">Institution-scoped registry matches</p>{institutionalEvidence ? <div className="mt-4 grid grid-cols-2 gap-2 text-[10px]"><div className="rounded-lg border border-white/10 bg-white/5 p-2">IEC connections <strong className="ml-1">{institutionalEvidence.source_topology.system_connection_count}</strong></div><div className="rounded-lg border border-white/10 bg-white/5 p-2">Source nodes <strong className="ml-1">{institutionalEvidence.source_topology.source_node_count}</strong></div></div> : null}{institutionalEvidence?.scan.sample_truncated ? <p className="mt-3 text-[9px] text-amber-200">Showing a recent sample of {institutionalEvidence.scan.sample_limit} from {institutionalEvidence.scan.matching_record_count.toLocaleString()} exact institutional matches. The total is an exact database aggregate.</p> : null}<p className="mt-2 text-[9px] text-slate-300">Projection generated: {displayDate(institutionalEvidence?.generated_at)}</p></article>
          <article className="rounded-xl border border-slate-200 bg-slate-50 p-4"><div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">Recent matched canonical records</h3><span className="text-[9px] text-slate-500">Showing up to 6 recent matches</span></div>{institutionalEvidence?.evidence.length ? <div className="mt-3 grid gap-2 sm:grid-cols-2">{institutionalEvidence.evidence.slice(0, 6).map((record) => <div key={record.canonical_evidence_id} className="min-w-0 rounded-lg border border-slate-200 bg-white p-3"><div className="break-words text-[10px] font-semibold text-slate-900">{record.record_type || record.evidence_type}</div><div className="mt-1 break-words text-[9px] text-slate-500">{record.source_label}</div><div className="mt-1 font-mono text-[8px] text-slate-500">Record ID {record.canonical_evidence_id.slice(0, 8)}…</div><div className="mt-1 text-[9px] text-slate-500">Version {record.evidence_version} · {formatPtlDisplayLabel(record.lifecycle)}</div><div className="mt-1 break-all font-mono text-[8px] text-slate-400">SHA-256 {abbreviatedHash(record.evidence_hash)}</div></div>)}</div> : <p className="mt-3 text-[10px] text-slate-500">{domainErrors.evidence ? "Evidence Registry access is unavailable or restricted." : "No matching canonical evidence records are available."}</p>}<p className="mt-2 text-[9px] text-slate-500">This recent-record sample is bounded. Distribution totals are calculated separately from the same exact institutional match scope.</p></article>
        </div>
        {institutionalEvidence ? <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <article className="rounded-xl border border-slate-200 bg-slate-50 p-3"><h3 className="text-[10px] font-semibold text-slate-900">Evidence types</h3>{institutionalEvidence.distributions.evidence_types.slice(0, 5).map((item) => <div key={item.label} className="mt-2 flex items-center justify-between gap-2 text-[9px]"><span className="truncate text-slate-600">{item.label}</span><strong className="tabular-nums text-slate-900">{item.count.toLocaleString()}</strong></div>)}{!institutionalEvidence.distributions.evidence_types.length ? <p className="mt-2 text-[9px] text-slate-500">No type distribution available.</p> : null}</article>
          <article className="rounded-xl border border-slate-200 bg-slate-50 p-3"><h3 className="text-[10px] font-semibold text-slate-900">Providers</h3>{institutionalEvidence.distributions.providers.slice(0, 5).map((item) => <div key={`${item.provider_name}-${item.provider_platform}`} className="mt-2 flex items-center justify-between gap-2 text-[9px]"><span className="truncate text-slate-600">{item.provider_name} · {item.provider_platform}</span><strong className="tabular-nums text-slate-900">{item.count.toLocaleString()}</strong></div>)}{!institutionalEvidence.distributions.providers.length ? <p className="mt-2 text-[9px] text-slate-500">No provider distribution available.</p> : null}</article>
          <article className="rounded-xl border border-slate-200 bg-slate-50 p-3"><h3 className="text-[10px] font-semibold text-slate-900">Lifecycle states</h3>{institutionalEvidence.distributions.lifecycles.slice(0, 5).map((item) => <div key={item.label} className="mt-2 flex items-center justify-between gap-2 text-[9px]"><span className="truncate text-slate-600">{formatPtlDisplayLabel(item.label)}</span><strong className="tabular-nums text-slate-900">{item.count.toLocaleString()}</strong></div>)}{!institutionalEvidence.distributions.lifecycles.length ? <p className="mt-2 text-[9px] text-slate-500">No lifecycle distribution available.</p> : null}</article>
          <article className="rounded-xl border border-slate-200 bg-slate-50 p-3"><h3 className="text-[10px] font-semibold text-slate-900">Source environments</h3>{institutionalEvidence.distributions.source_environments.slice(0, 5).map((item) => <div key={item.label} className="mt-2 flex items-center justify-between gap-2 text-[9px]"><span className="truncate text-slate-600">{formatPtlDisplayLabel(item.label)}</span><strong className="tabular-nums text-slate-900">{item.count.toLocaleString()}</strong></div>)}{!institutionalEvidence.distributions.source_environments.length ? <p className="mt-2 text-[9px] text-slate-500">No source-environment distribution available.</p> : null}</article>
        </div> : null}
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2"><p className="text-[9px] text-slate-500">Evidence coverage, freshness, lineage and source conditions remain owned by Evidence Registry and IEC.</p><Link href={`/workspace/${workspaceId}/evidence`} className="inline-flex items-center gap-1 text-[10px] font-semibold text-blue-700 hover:underline">Open Evidence Registry <ArrowRight className="h-3 w-3" /></Link></div>
      </section>

      <InstitutionalClaimsRepresentations
        projection={institutionalClaims}
        workspaceId={workspaceId}
        loading={domainLoading && !institutionalClaims}
        error={Boolean(domainErrors.claims)}
      />

      <section id="trust-intelligence" className="scroll-mt-24 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <SectionHeading eyebrow="09 · Canonical trust assessment" title="Trust Intelligence" detail="The assessment is requested through the exact mapped P12 Trust Intelligence claim and its canonical version. Pillars 1–11 remain the lower-pillar analytical domains. Pillar 12 — Trust Intelligence — is the cross-pillar synthesis of pillars 1–11." />
        <div className="grid gap-3 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)]">
          <article className="rounded-xl bg-gradient-to-br from-slate-950 to-blue-950 p-5 text-white"><div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold">Canonical Trust Intelligence state</h3><DomainStatus status={trustIntelligence ? "AVAILABLE" : trustIntelligenceError ? domainErrorLabel(trustIntelligenceError) : trustIntelligenceLoading ? "LOADING" : "NOT AVAILABLE"} /></div><div className="mt-4 text-2xl font-semibold">{trustIntelligence ? formatPtlDisplayLabel(trustState) : "Not established"}</div><p className="mt-1 text-[10px] text-blue-200">No numerical score is inferred by this profile.</p><div className="mt-4 grid grid-cols-2 gap-2">{[{label:"Confidence",value:trustConfidence},{label:"Readiness",value:trustReadiness},{label:"Stability",value:trustStability},{label:"Trend",value:trustTrend}].map((item) => <div key={item.label} className="rounded-lg border border-white/10 bg-white/5 p-3"><div className="text-[8px] font-bold uppercase tracking-wide text-blue-200">{item.label}</div><div className="mt-1 text-[11px] font-semibold">{formatPtlDisplayLabel(item.value)}</div></div>)}</div><div className="mt-3 text-[9px] text-blue-200">{tiClaim ? `Mapped P12 claim ${tiClaim.claim_id} · version ${tiClaim.version_number}` : "No exact P12 claim is mapped to this institutional identity."}</div><div className="mt-1 text-[9px] text-blue-200">Assessment generated: {displayDate(tiGeneratedAt)}</div></article>
          <article className="rounded-xl border border-slate-200 bg-slate-50 p-4"><div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">Lower-pillar analytical intelligence</h3><span className="text-[9px] text-slate-500">Canonical TI response</span></div>{trustSignalEntries.length ? <div className="mt-3 grid gap-2 sm:grid-cols-2">{trustSignalEntries.map(([key, pillar]) => <div key={key} className="rounded-lg border border-slate-200 bg-white p-3"><div className="flex items-center justify-between gap-2"><div className="text-[10px] font-semibold text-slate-900">{formatPtlDisplayLabel(pillar.pillar || key)}</div><DomainStatus status={pillar.analytics?.available ? "AVAILABLE" : "NOT ESTABLISHED"} /></div><div className="mt-1 text-[9px] text-slate-500">{(() => { const analyticsSummary = (pillar.analytics ?? {}) as NonNullable<TrustIntelligencePillarProfile["analytics"]> & { observation_count?: number; computed_observation_count?: number }; return `${analyticsSummary.computed_observation_count ?? 0} computed · ${analyticsSummary.observation_count ?? 0} observations`; })()}</div><div className="mt-1 text-[9px] text-slate-600">{pillarState(pillar)}</div></div>)}</div> : <p className="mt-3 text-[10px] text-slate-500">{trustIntelligenceError ? "The exact mapped Trust Intelligence assessment could not be retrieved for this user." : trustIntelligenceLoading ? "Loading the exact mapped Trust Intelligence assessment…" : "No canonical lower-pillar assessment has been returned."}</p>}
            <p className="mt-3 text-[9px] leading-4 text-slate-500">{trustIntelligence?.metadata?.methodology_version ? `Methodology: ${trustIntelligence.metadata.methodology_version}. ` : "Methodology version not returned. "}Only source-owned analytical signals and states are displayed. Raw evidence or verification references are not reconstructed here.</p>
          </article>
        </div>
        <div className="mt-4 rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">Trust Intelligence governed subdomains</h3><span className="text-[9px] text-slate-500">Canonical read model</span></div>
          <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
            {tiSubdomainCards.map(([key, label, fields]) => {
              const subdomain = trustIntelligence?.subdomains?.[key] ?? null;
              const details = subdomain ? fields.map((field) => {
                const value = subdomainSummaryValue(field, subdomain[field]);
                return value ? `${formatPtlDisplayLabel(field)}: ${value}` : null;
              }).filter((value): value is string => Boolean(value)).slice(0, 2) : [];
              return <article key={key} className="rounded-lg border border-slate-200 bg-slate-50 p-3"><div className="text-[10px] font-semibold text-slate-900">{label}</div><div className="mt-1 text-[9px] leading-4 text-slate-600">{details.length ? details.join(" · ") : trustIntelligence ? "No scalar summary fields returned" : trustIntelligenceLoading ? "Loading canonical subdomain" : "Not available"}</div></article>;
            })}
          </div>
        </div>
        {trustIntelligence && tiClaim?.claim_id && tiClaim.version_number > 0 ? (
          <InstitutionalAssessmentInterpretation
            workspaceId={workspaceId}
            claimId={tiClaim.claim_id}
            versionNumber={tiClaim.version_number}
            projection={trustIntelligence}
          />
        ) : null}
      </section>

      <section id="iis-investigations" className="scroll-mt-24 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <SectionHeading eyebrow="10 · Authorized investigations" title="Institutional Investigation Centre" detail="Only institution-matched case summaries that the current user can access under the already applied IIS access-purpose and case-level policies are shown. Detailed case content stays inside IIS." />
        <div className="flex flex-wrap items-center justify-between gap-2"><div className="text-2xl font-semibold tabular-nums text-slate-950">{institutionalInvestigations?.accessible_case_count ?? "—"}</div><DomainStatus status={investigationLoading && !domainErrors.investigations && !institutionalInvestigations ? "LOADING" : domainErrors.investigations ? domainErrorLabel(domainErrors.investigations) : institutionalInvestigations?.availability ?? "NOT LOADED"} /></div>
        <div className="mt-1 text-[9px] font-bold uppercase tracking-wide text-slate-500">Cases accessible to this user</div>
        {institutionalInvestigations ? <div className="mt-3 grid gap-2 md:grid-cols-2">{institutionalInvestigations.cases.map((item) => <article key={item.investigation_id} className="rounded-lg border border-slate-200 bg-slate-50 p-3"><div className="text-[11px] font-semibold text-slate-900">{item.title}</div><div className="mt-1 text-[9px] text-slate-500">{item.case_type} · {item.status} · {item.case_classification}</div><div className="mt-1 font-mono text-[8px] text-slate-400">{item.investigation_id}</div></article>)}</div> : domainErrors.investigations ? <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3"><p className="text-[10px] leading-5 text-amber-900">{(domainErrors.investigations as { code?: string }).code === "IIS_ACCESS_PURPOSE_REQUIRED" ? "An applied IIS access-purpose is required. No placeholder purpose was sent." : "IIS case summaries are restricted or unavailable for this user's current purpose and case-level assignments."}</p>{(domainErrors.investigations as { code?: string }).code === "IIS_ACCESS_PURPOSE_REQUIRED" ? <Link href={`/workspace/${workspaceId}/institutional-investigation-v2`} className="mt-2 inline-flex items-center gap-1 text-[10px] font-semibold text-blue-700 hover:underline">Apply an access purpose in IIS <ArrowRight className="h-3 w-3" /></Link> : null}</div> : <p className="mt-3 text-[10px] text-slate-500">{investigationLoading ? "Checking case access…" : "No authorized IIS case projection is currently loaded."}</p>}
        <div className="mt-3 text-[9px] text-slate-500">IIS remains authoritative for case classification, access purpose, assignment, clearance and conflicts of interest.</div>
      </section>

      <section id="governance-compliance" className="scroll-mt-24 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <SectionHeading eyebrow="11 · Internal controls and compliance" title="Governance & Compliance" detail="This section combines safe IEC grant/event metadata with the canonical Governance and Compliance analytical pillars. Secret references, credential references, authorization scope payloads and private actor details are never displayed." />
        <div className="grid gap-3 lg:grid-cols-2">
          <article className="rounded-xl border border-slate-200 bg-slate-50 p-4"><h3 className="text-xs font-semibold text-slate-900">Governance pillar</h3><div className="mt-2 text-sm font-semibold text-slate-950">{governancePillar ? pillarState(governancePillar) : "Not established"}</div><PillarSignals pillar={governancePillar} emptyLabel="No mapped Governance analytical signals are available." /></article>
          <article className="rounded-xl border border-slate-200 bg-slate-50 p-4"><h3 className="text-xs font-semibold text-slate-900">Compliance pillar</h3><div className="mt-2 text-sm font-semibold text-slate-950">{compliancePillar ? pillarState(compliancePillar) : "Not established"}</div><PillarSignals pillar={compliancePillar} emptyLabel="No mapped Compliance analytical signals are available." /></article>
          <article className="rounded-xl border border-slate-200 bg-slate-50 p-4"><div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">IEC authorization grants</h3><DomainStatus status={iecGrants ? "AVAILABLE" : iecErrors.grants ? domainErrorLabel(iecErrors.grants) : iecLoading ? "LOADING" : "NOT AVAILABLE"} /></div>{iecGrants ? <div className="mt-3 space-y-2">{iecGrants.slice(0, 8).map((grant, index) => { const effectiveStatus = effectiveIECGrantStatus(grant); return <div key={`${grant.grant_id}-${index}`} className="rounded-lg border border-slate-200 bg-white p-3"><div className="flex items-center justify-between gap-2"><span className="text-[10px] font-semibold text-slate-900">Effective grant status</span><DomainStatus status={effectiveStatus} /></div><div className="mt-1 text-[9px] text-slate-500">Stored IEC state: {formatPtlDisplayLabel(grant.state)} · {grant.read_only ? "Read-only" : "Operational grant"} · {grant.operations.length} operation types · {grant.evidence_families.length} evidence families</div><div className="mt-1 text-[9px] text-slate-500">Effective from: {displayDate(grant.effective_from)} · Expires: {displayDate(grant.expires_at)}</div><div className="mt-1 text-[9px] text-slate-500">License state (separate from grant validity): {formatPtlDisplayLabel(grant.license_state)}</div>{effectiveStatus !== String(grant.state ?? "UNKNOWN").toUpperCase() ? <p className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-2 py-1.5 text-[9px] leading-4 text-amber-900">{iecGrantStatusExplanation(grant, effectiveStatus)}</p> : null}<div className="mt-1 text-[8px] text-slate-400">Effective validity is evaluated from canonical effective_from, expires_at and revoked_at timestamps; the IEC authorization service remains authoritative. Secret/credential material and private authorization scopes are not exposed in this presentation.</div></div>; })}</div> : <p className="mt-3 text-[10px] text-slate-500">{iecErrors.grants ? "Grant details are restricted to authorized IEC operators or are unavailable." : "No IEC grant projection is available."}</p>}</article>
          <article className="rounded-xl border border-slate-200 bg-slate-50 p-4"><div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">Recent IEC governance events</h3><span className="text-[9px] text-slate-500">Up to 50 canonical events</span></div>{iecErrors.events ? <p className="mt-3 text-[10px] text-amber-800">IEC event history is restricted or unavailable.</p> : iecEvents.length ? <div className="mt-3 space-y-2">{iecEvents.slice(0, 8).map((event) => <div key={event.event_id} className="flex items-start justify-between gap-3 border-b border-slate-200 pb-2 last:border-0"><div className="min-w-0"><div className="text-[10px] font-semibold text-slate-900">{formatPtlDisplayLabel(event.event_type)}</div><div className="mt-0.5 text-[9px] text-slate-500">Actor type: {event.actor_type ?? "Not recorded"}</div></div><div className="shrink-0 text-right text-[9px] text-slate-500">{displayDate(event.occurred_at)}</div></div>)}</div> : <p className="mt-3 text-[10px] text-slate-500">No IEC governance events are available for this institutional identity.</p>}</article>
        </div>
        <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-[9px] leading-5 text-slate-600">Workspace roles and PTL permissions do not replace IEC grant authority or IIS case access policies. This institutional presentation is read-only.</div>
      </section>

      <section id="publications-disclosure" className="scroll-mt-24 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <SectionHeading eyebrow="12 · Publication and disclosure governance" title="Publications & Disclosure" detail="Internal profile drafts and snapshots are distinct from approval, publication, recipient grants and successful external access. Opening this presentation creates none of those states." />
        <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <article className="rounded-xl border border-slate-200 bg-slate-50 p-4"><div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">Internal PTL publication drafts</h3><DomainStatus status={publicationDrafts ? "AVAILABLE" : publicationDraftError ? domainErrorLabel(publicationDraftError) : iecLoading ? "LOADING" : "NOT AVAILABLE"} /></div>{latestDraft ? <div className="mt-3 rounded-lg border border-slate-200 bg-white p-3"><div className="text-[11px] font-semibold text-slate-900">Subject profile draft v{latestDraft.publication_version}</div><div className="mt-1 text-[9px] text-slate-500">Source profile version: {latestDraft.source_profile_version ?? "Not pinned"} · Updated {displayDate(latestDraft.updated_at ?? latestDraft.created_at)}</div>{latestDraft.latest_snapshot ? <div className="mt-2 break-all font-mono text-[8px] text-slate-500">Snapshot SHA-256: {abbreviatedHash(latestDraft.latest_snapshot.snapshot_sha256)}</div> : <p className="mt-2 text-[9px] text-slate-500">No draft snapshot is recorded.</p>}<div className="mt-2 flex flex-wrap gap-2"><DomainStatus status="DRAFT ONLY" /><DomainStatus status="NO EXTERNAL ACCESS" /></div></div> : <p className="mt-3 text-[10px] text-slate-500">{publicationDraftError ? "PTL publication draft records are unavailable or restricted." : "No internal publication draft exists for this subject."}</p>}</article>
          <article className="rounded-xl border border-slate-200 bg-slate-50 p-4"><div className="flex items-center justify-between gap-2"><h3 className="text-xs font-semibold text-slate-900">Publication governance boundary</h3><DomainStatus status="NOT PUBLISHED" /></div><p className="mt-3 text-[10px] leading-5 text-slate-600">Publication eligibility, independent approval, audience restrictions, revision, suspension, withdrawal, recipient grants and access history remain governed by the dedicated PTL Publication & Disclosure Governance domain.</p><Link href={publicationsHref} className="mt-3 inline-flex items-center gap-1 text-[10px] font-semibold text-blue-700 hover:underline">Open Publication & Disclosure Governance <ArrowRight className="h-3 w-3" /></Link></article>
        </div>
      </section>

      </> : <div className="rounded-xl border border-blue-200 bg-blue-50/70 px-4 py-3 text-xs leading-5 text-blue-950"><div className="font-semibold">Separate governed subject presentation</div><p className="mt-1">This {typeLabel(subject.subject_type).toLowerCase()} remains its own PTL subject. Institutional source topology, institutional claims and IIS cases are not inherited from a parent institution. Its own subject-scoped financial, trading, risk and evidence projections will only be displayed when canonical subject relationships and domain contracts establish them.</p></div>}

      <section id="cross-domain-refresh" className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-3"><div className="text-[10px] leading-5 text-slate-600">Each domain is loaded independently from its authoritative, workspace-scoped API. A domain may be unavailable or restricted without implying that other domains are disconnected.</div><button type="button" onClick={() => setReloadToken((value) => value + 1)} className="inline-flex shrink-0 items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50"><LoaderCircle className="h-3.5 w-3.5" /> Refresh institutional profile</button></div>
      </section>

      <footer className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-[10px] leading-5 text-slate-600"><div className="flex items-start gap-2"><ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" /><p>Internal institutional intelligence profile · Not a public disclosure · Not a verification certificate · No recipient grants or external access are created by opening this page.</p></div></footer>
    </div>
  );
}
