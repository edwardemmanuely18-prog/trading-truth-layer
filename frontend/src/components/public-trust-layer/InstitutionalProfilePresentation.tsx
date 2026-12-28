"use client";

import { useEffect, useMemo, useState, type ReactNode } from "react";
import Link from "next/link";
import {
  ArrowRight,
  Building2,
  CheckCircle2,
  CircleAlert,
  Database,
  GitBranch,
  Landmark,
  Layers3,
  LoaderCircle,
  RefreshCw,
  ShieldCheck,
  Wallet,
} from "lucide-react";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import {
  institutionalEvidenceConnectivityApi,
  type IECProfileTopology,
} from "@/lib/api";
import {
  getPTLInstitutionalClaims,
  getPTLAccountEvidence,
  getPTLOwnershipStructure,
  getPTLRelationshipGraph,
  getPTLSubject,
  listPTLPublicationDrafts,
  type PTLInstitutionalClaimsProjection,
  type PTLAccountEvidenceProjection,
  type PTLOwnershipStructureResponse,
  type PTLPublicationDraft,
  type PTLRelationshipGraph,
  type PTLSubjectDetail,
} from "@/lib/public-trust-layer-api";
import { formatPtlDisplayLabel } from "@/lib/public-trust-layer-presentation";
import {
  formatClaimOperationsDateTime,
  useClaimOperationsRegionalTime,
  type ClaimOperationsRegionalTime,
} from "@/components/claim-operations/claimOperationsRegionalTime";
import {
  PTL_PILLAR_PROFILES,
  getPTLPillarDirectoryHref,
  getPTLPillarProfileHref,
} from "@/lib/ptl-pillar-profiles";

type ProfileReadErrors = Partial<Record<
  "relationships" | "claims" | "ownership" | "connections" | "publication" | "evidence",
  string
>>;

type NavigationItem = {
  id: string;
  number: string;
  label: string;
};

const INSTITUTION_NAVIGATION: NavigationItem[] = [
  { id: "identity-registration", number: "01", label: "Entity Identity & Registration" },
  { id: "source-connections", number: "02", label: "Identity & Source Connections" },
  { id: "entity-relationships", number: "03", label: "Corporate Structure & Entity Relationships" },
  { id: "business-mandate", number: "04", label: "Business Activities & Mandate" },
  { id: "institutional-documents", number: "05", label: "Institutional Documents & Declarations" },
  { id: "profile-governance", number: "06", label: "Access, Administration & Profile Governance" },
  { id: "mapped-claims", number: "07", label: "Mapped Claims & Pillar Directory" },
  { id: "publication-disclosure", number: "08", label: "Publication, Sharing & Disclosure" },
];

const ACCOUNT_NAVIGATION: NavigationItem[] = [
  { id: "account-identity", number: "01", label: "Account Identity & Classification" },
  { id: "account-provider", number: "02", label: "Provider, Custodian & Issuer" },
  { id: "account-association", number: "03", label: "Account Holder & Associated Institution" },
  { id: "account-ownership", number: "04", label: "Account Ownership & Authorised Parties" },
  { id: "account-mandate", number: "05", label: "Account Configuration & Mandate" },
  { id: "account-connections", number: "06", label: "Linked Systems & Source Connections" },
  { id: "account-documents", number: "07", label: "Account Agreements & Documentation" },
  { id: "account-access-disclosure", number: "08", label: "Access, Administration & Disclosure" },
];

function typeLabel(value: PTLSubjectDetail["subject_type"]): string {
  if (value === "INSTITUTION") return "Institution";
  if (value === "FUND") return "Fund";
  if (value === "STRATEGY") return "Strategy";
  return "Account";
}

function displayValue(value: string | number | null | undefined): string {
  if (value === null || value === undefined || String(value).trim() === "") return "Not supplied";
  return String(value);
}

function displayDate(
  value: string | null | undefined,
  regionalTime: ClaimOperationsRegionalTime,
): string {
  if (!value) return "Not recorded";
  return formatClaimOperationsDateTime(value, regionalTime);
}

function SectionFrame({
  id,
  number,
  eyebrow,
  title,
  description,
  children,
}: {
  id: string;
  number: string;
  eyebrow: string;
  title: string;
  description: string;
  children: ReactNode;
}) {
  return (
    <section id={id} className="scroll-mt-24 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
      <div className="mb-5 flex flex-wrap items-start gap-3 border-b border-slate-100 pb-4">
        <span className="inline-flex h-9 min-w-9 items-center justify-center rounded-xl bg-slate-950 px-2 text-xs font-bold text-white">
          {number}
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-blue-700">{eyebrow}</div>
          <h2 className="mt-1 text-base font-semibold tracking-tight text-slate-950">{title}</h2>
          <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-500">{description}</p>
        </div>
      </div>
      {children}
    </section>
  );
}

function DataField({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="min-w-0 rounded-xl border border-slate-200 bg-slate-50 p-3">
      <div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">{label}</div>
      <div className="mt-1 break-words text-sm font-semibold text-slate-900 [overflow-wrap:anywhere]">{value}</div>
      {note ? <p className="mt-1 text-[10px] leading-4 text-slate-500">{note}</p> : null}
    </div>
  );
}

function MissingContract({ title, detail }: { title: string; detail: string }) {
  return (
    <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-4">
      <div className="flex items-start gap-2">
        <CircleAlert className="mt-0.5 h-4 w-4 shrink-0 text-slate-500" aria-hidden="true" />
        <div>
          <h3 className="text-xs font-semibold text-slate-800">{title}</h3>
          <p className="mt-1 text-[11px] leading-5 text-slate-600">{detail}</p>
        </div>
      </div>
    </div>
  );
}

function ReadError({ label, message }: { label: string; message?: string }) {
  if (!message) return null;
  return (
    <div role="status" aria-live="polite" className="mb-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2.5 text-[11px] leading-5 text-amber-950">
      {label}: {message}
    </div>
  );
}

function MetricTile({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className="rounded-xl border border-white/15 bg-white/10 p-3">
      <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-blue-100">{label}</div>
      <div className="mt-1 text-lg font-semibold tabular-nums text-white">{value}</div>
      <div className="mt-1 text-[9px] leading-4 text-blue-100">{detail}</div>
    </div>
  );
}

function StatusPill({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center rounded-full border border-white/20 bg-white/10 px-2.5 py-1 text-[9px] font-semibold text-blue-50">
      {children}
    </span>
  );
}

export default function InstitutionalProfilePresentation({
  workspaceId,
  subjectId,
}: {
  workspaceId: number;
  subjectId: string;
}) {
  const regionalTime = useClaimOperationsRegionalTime();
  const [subject, setSubject] = useState<PTLSubjectDetail | null>(null);
  const [relationshipGraph, setRelationshipGraph] = useState<PTLRelationshipGraph | null>(null);
  const [institutionalClaims, setInstitutionalClaims] = useState<PTLInstitutionalClaimsProjection | null>(null);
  const [ownershipStructure, setOwnershipStructure] = useState<PTLOwnershipStructureResponse | null>(null);
  const [iecTopology, setIecTopology] = useState<IECProfileTopology | null>(null);
  const [publicationDrafts, setPublicationDrafts] = useState<PTLPublicationDraft[] | null>(null);
  const [accountEvidence, setAccountEvidence] = useState<PTLAccountEvidenceProjection | null>(null);
  const [readErrors, setReadErrors] = useState<ProfileReadErrors>({});
  const [loading, setLoading] = useState(true);
  const [subjectError, setSubjectError] = useState<Error | null>(null);
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    let current = true;

    setLoading(true);
    setSubjectError(null);
    setSubject(null);
    setRelationshipGraph(null);
    setInstitutionalClaims(null);
    setOwnershipStructure(null);
    setIecTopology(null);
    setPublicationDrafts(null);
    setAccountEvidence(null);
    setReadErrors({});

    async function loadProfile() {
      try {
        const match = await getPTLSubject(workspaceId, subjectId);
        if (!current) return;
        if (match.workspace_id !== workspaceId || match.subject_id !== subjectId) {
          throw new Error("The returned PTL subject does not match this workspace and subject route.");
        }

        setSubject(match);
        if (match.profile_status !== "ACTIVE") {
          setLoading(false);
          return;
        }

        const isAccount = match.subject_type === "ACCOUNT";
        const relationshipRead = isAccount
          ? Promise.resolve(null)
          : getPTLRelationshipGraph(workspaceId, match.subject_id);
        const claimsRead = match.subject_type === "INSTITUTION" && match.iec_institutional_profile_id
          ? getPTLInstitutionalClaims(workspaceId, match.subject_id)
          : Promise.resolve(null);
        const ownershipRead = match.subject_type === "INSTITUTION"
          ? getPTLOwnershipStructure(workspaceId, match.subject_id)
          : Promise.resolve(null);
        const connectionRead = match.iec_institutional_profile_id
          ? institutionalEvidenceConnectivityApi.getProfileTopology(workspaceId, match.iec_institutional_profile_id)
          : Promise.resolve(null);
        const publicationRead = listPTLPublicationDrafts(workspaceId, match.subject_id);
        const accountEvidenceRead = isAccount
          ? getPTLAccountEvidence(workspaceId, match.subject_id)
          : Promise.resolve(null);

        const [
          relationshipResult,
          claimsResult,
          ownershipResult,
          connectionResult,
          publicationResult,
          accountEvidenceResult,
        ] = await Promise.allSettled([
          relationshipRead,
          claimsRead,
          ownershipRead,
          connectionRead,
          publicationRead,
          accountEvidenceRead,
        ]);

        if (!current) return;

        const nextErrors: ProfileReadErrors = {};

        if (relationshipResult.status === "fulfilled" && relationshipResult.value) {
          const graph = relationshipResult.value;
          if (graph.workspace_id === workspaceId && graph.subject_id === match.subject_id) {
            setRelationshipGraph({
              ...graph,
              items: graph.items.filter((item) => item.workspace_id === workspaceId),
              subjects: graph.subjects.filter((item) => item.workspace_id === workspaceId),
            });
          } else {
            nextErrors.relationships = "The relationship graph did not match the selected workspace and subject.";
          }
        } else if (relationshipResult.status === "rejected") {
          nextErrors.relationships = relationshipResult.reason instanceof Error
            ? relationshipResult.reason.message
            : "The PTL relationship register could not be read.";
        }

        if (claimsResult.status === "fulfilled" && claimsResult.value) {
          const projection = claimsResult.value;
          if (projection.workspace_id === workspaceId && projection.subject_id === match.subject_id) {
            setInstitutionalClaims(projection);
          } else {
            nextErrors.claims = "The mapped-claim projection did not match the selected workspace and subject.";
          }
        } else if (claimsResult.status === "rejected") {
          nextErrors.claims = claimsResult.reason instanceof Error
            ? claimsResult.reason.message
            : "The mapped-claim directory could not be read.";
        }

        if (ownershipResult.status === "fulfilled" && ownershipResult.value) {
          const ownership = ownershipResult.value;
          if (ownership.workspace_id === workspaceId && ownership.subject_id === match.subject_id) {
            setOwnershipStructure(ownership);
          } else {
            nextErrors.ownership = "The ownership declaration did not match the selected workspace and subject.";
          }
        } else if (ownershipResult.status === "rejected") {
          nextErrors.ownership = ownershipResult.reason instanceof Error
            ? ownershipResult.reason.message
            : "The ownership declaration could not be read.";
        }

        if (connectionResult.status === "fulfilled" && connectionResult.value) {
          const topology = connectionResult.value;
          if (
            topology.profile.workspace_id === workspaceId &&
            topology.profile.institutional_profile_id === match.iec_institutional_profile_id
          ) {
            setIecTopology({
              ...topology,
              source_nodes: topology.source_nodes.filter((node) =>
                node.workspace_id === workspaceId &&
                node.institutional_profile_id === match.iec_institutional_profile_id
              ),
              relationships: topology.relationships.filter((edge) =>
                edge.workspace_id === workspaceId &&
                edge.institutional_profile_id === match.iec_institutional_profile_id
              ),
            });
          } else {
            nextErrors.connections = "The IEC topology did not match the PTL subject's exact IEC identity.";
          }
        } else if (connectionResult.status === "rejected") {
          nextErrors.connections = connectionResult.reason instanceof Error
            ? connectionResult.reason.message
            : "The IEC source topology could not be read.";
        }

        if (publicationResult.status === "fulfilled") {
          setPublicationDrafts(publicationResult.value.items.filter((draft) =>
            draft.workspace_id === workspaceId &&
            draft.subject_id === match.subject_id &&
            draft.external_access_enabled === false
          ));
        } else {
          nextErrors.publication = publicationResult.reason instanceof Error
            ? publicationResult.reason.message
            : "Internal publication drafts could not be read.";
        }

        if (accountEvidenceResult.status === "fulfilled" && accountEvidenceResult.value) {
          const projection = accountEvidenceResult.value;
          if (
            isAccount &&
            projection.workspace_id === workspaceId &&
            projection.subject_id === match.subject_id &&
            projection.workspace_account_id === match.workspace_account_id
          ) {
            setAccountEvidence(projection);
          } else {
            nextErrors.evidence = "The Account Evidence Registry projection did not match the canonical workspace Account identity.";
          }
        } else if (accountEvidenceResult.status === "rejected") {
          nextErrors.evidence = accountEvidenceResult.reason instanceof Error
            ? accountEvidenceResult.reason.message
            : "The Account-scoped Evidence Registry coverage could not be read.";
        }

        setReadErrors(nextErrors);
        setLoading(false);
      } catch (failure) {
        if (!current) return;
        setSubjectError(failure instanceof Error ? failure : new Error("The PTL profile subject could not be loaded."));
        setLoading(false);
      }
    }

    void loadProfile();
    return () => { current = false; };
  }, [workspaceId, subjectId, reloadToken]);

  const isAccount = subject?.subject_type === "ACCOUNT";
  const navigation = isAccount ? ACCOUNT_NAVIGATION : INSTITUTION_NAVIGATION;

  const relatedSubjects = useMemo(() => {
    if (!relationshipGraph || !subject) return [];
    return relationshipGraph.subjects.filter((item) => item.subject_id !== subject.subject_id);
  }, [relationshipGraph, subject]);

  const relatedSubjectMap = useMemo(() => {
    const values = new Map<string, PTLSubjectDetail | (typeof relatedSubjects)[number]>();
    if (subject) values.set(subject.subject_id, subject);
    for (const related of relatedSubjects) values.set(related.subject_id, related);
    return values;
  }, [subject, relatedSubjects]);

  const relationshipRows = useMemo(() => {
    if (!relationshipGraph) return [];
    return relationshipGraph.items.map((relationship) => ({
      relationship,
      source: relatedSubjectMap.get(relationship.source_subject_id),
      target: relatedSubjectMap.get(relationship.target_subject_id),
    }));
  }, [relationshipGraph, relatedSubjectMap]);

  const mappedClaimRows = useMemo(() => {
    if (!institutionalClaims) return [];
    return institutionalClaims.pillars.flatMap((pillar) =>
      pillar.claims.map((claim) => ({
        claim,
        pillarNumber: pillar.pillar_number,
        pillarTitle: pillar.title,
      }))
    );
  }, [institutionalClaims]);

  const currentRelatedSubjectCount = useMemo(() => {
    if (!relationshipGraph) return null;
    const ids = new Set<string>();
    for (const relationship of relationshipGraph.items) {
      if (relationship.status !== "ACTIVE") continue;
      const source = relatedSubjectMap.get(relationship.source_subject_id);
      const target = relatedSubjectMap.get(relationship.target_subject_id);
      if (source && source.subject_id !== subject?.subject_id) ids.add(source.subject_id);
      if (target && target.subject_id !== subject?.subject_id) ids.add(target.subject_id);
    }
    return ids.size;
  }, [relationshipGraph, relatedSubjectMap, subject?.subject_id]);

  if (loading) {
    return (
      <div role="status" aria-live="polite" aria-busy="true" className="flex items-center gap-3 rounded-2xl border border-slate-200 bg-white p-8 text-sm text-slate-500">
        <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
        Loading the workspace-scoped PTL subject profile…
      </div>
    );
  }

  if (subjectError) {
    return <WorkspaceRequestFailureNotice error={subjectError} areaLabel="PTL subject profile" onRetry={() => setReloadToken((value) => value + 1)} />;
  }

  if (!subject) {
    return <WorkspaceRequestFailureNotice error={new Error("The selected PTL subject is unavailable in this workspace.")} areaLabel="PTL subject profile" />;
  }

  if (subject.profile_status !== "ACTIVE") {
    return (
      <section className="rounded-2xl border border-amber-200 bg-white p-7 shadow-sm">
        <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-amber-700">Profile lifecycle restriction</div>
        <h1 className="mt-2 text-xl font-semibold text-slate-950">This subject is not active</h1>
        <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">
          The internal profile presentation is available only for an ACTIVE PTL subject. This viewing route does not activate or modify the subject.
        </p>
        <div className="mt-5 flex flex-wrap gap-2">
          <Link href={"/workspace/" + workspaceId + "/public-trust-layer/fund-institution-strategy-profile"} className="rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white">
            Open Profile Foundation
          </Link>
          <Link href={"/workspace/" + workspaceId + "/public-trust-layer/institutional-profile-access"} className="rounded-xl border border-slate-300 px-4 py-2.5 text-xs font-semibold text-slate-700">
            Back to Profile Access
          </Link>
        </div>
      </section>
    );
  }

  const foundationHref = "/workspace/" + workspaceId + "/public-trust-layer/fund-institution-strategy-profile";
  const pillarDirectoryHref = getPTLPillarDirectoryHref(workspaceId, subject.subject_id);
  const sourceConnectionHref = subject.iec_institutional_profile_id
    ? "/workspace/" + workspaceId + "/institutional-evidence-connectivity/" + encodeURIComponent(subject.iec_institutional_profile_id)
    : null;
  const account = subject.account_identity;
  const accountSourceCount = account ? String(account.source_count) : "Unavailable";
  const internalDraftCount = (publicationDrafts ?? []).length;
  const profileVersion = "v" + subject.version;

  return (
    <div className="space-y-5" data-testid="ptl-subject-profile">
      <header className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="bg-gradient-to-br from-slate-950 via-blue-950 to-[#07365f] px-5 py-5 text-white sm:px-7">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.16em] text-blue-100">
              <ShieldCheck className="h-4 w-4 text-cyan-200" aria-hidden="true" />
              TTL · Public Trust Layer
            </div>
            <div className="flex flex-wrap gap-2">
              <StatusPill>Internal profile</StatusPill>
              <StatusPill>External access not enabled</StatusPill>
            </div>
          </div>
          <div className="mt-5 flex flex-wrap items-start justify-between gap-4">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.15em] text-cyan-200">
                {isAccount ? <Wallet className="h-4 w-4" aria-hidden="true" /> : <Landmark className="h-4 w-4" aria-hidden="true" />}
                {typeLabel(subject.subject_type)} · {formatPtlDisplayLabel(subject.profile_status)}
              </div>
              <h1 className="mt-2 break-words text-2xl font-semibold tracking-tight sm:text-4xl [overflow-wrap:anywhere]">{subject.display_name}</h1>
              <p className="mt-2 text-sm text-blue-100">
                {typeLabel(subject.subject_type)} · {displayValue(subject.jurisdiction)} · Subject record {profileVersion}
              </p>
              <div className="mt-4 flex flex-wrap gap-2">
                <StatusPill>{subject.iec_institutional_profile_id ? "IEC identity linked" : "No IEC identity linked"}</StatusPill>
                <StatusPill>{readErrors.publication ? "Draft status unavailable" : internalDraftCount > 0 ? "Internal draft available" : "No internal draft recorded"}</StatusPill>
                <StatusPill>12 canonical pillar profiles</StatusPill>
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              <Link href={foundationHref} className="inline-flex items-center gap-2 rounded-xl border border-white/25 bg-white/10 px-3 py-2 text-[10px] font-semibold text-white hover:bg-white/15">
                <Building2 className="h-3.5 w-3.5" aria-hidden="true" /> Edit foundation
              </Link>
              <Link href={pillarDirectoryHref} className="inline-flex items-center gap-2 rounded-xl bg-white px-3 py-2 text-[10px] font-semibold text-slate-950 hover:bg-blue-50">
                <Layers3 className="h-3.5 w-3.5" aria-hidden="true" /> Pillar profiles
              </Link>
            </div>
          </div>
          <div className="mt-6 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {isAccount ? (
              <>
                <MetricTile label="Subject type" value="Account" detail="Canonical PTL subject" />
                <MetricTile label="Provider" value={displayValue(account?.provider_name)} detail="Institutional Source Topology" />
                <MetricTile label="Identity state" value={formatPtlDisplayLabel(account?.identity_state ?? "UNKNOWN")} detail="Provider identity projection" />
                <MetricTile label="Source bindings" value={accountSourceCount} detail="Bindings returned by the source topology" />
                <MetricTile label="Active connections" value={account ? String(account.active_provider_connection_count) : "Unavailable"} detail="Provider connection bindings" />
                <MetricTile label="Lifecycle" value={formatPtlDisplayLabel(subject.profile_status)} detail="PTL subject lifecycle" />
              </>
            ) : (
              <>
                <MetricTile label="Subject type" value={typeLabel(subject.subject_type)} detail="Canonical PTL subject" />
                <MetricTile label="Jurisdiction" value={displayValue(subject.jurisdiction)} detail="Subject identity record" />
                <MetricTile label="Lifecycle" value={formatPtlDisplayLabel(subject.profile_status)} detail="PTL subject lifecycle" />
                <MetricTile label="Connected systems" value={subject.iec_institutional_profile_id ? String(iecTopology?.source_nodes.length ?? "—") : "Not linked"} detail="IEC source topology nodes" />
                <MetricTile label="Related subjects" value={currentRelatedSubjectCount === null ? "—" : String(currentRelatedSubjectCount)} detail="PTL relationship graph" />
                <MetricTile label="Subject code" value={displayValue(subject.subject_code)} detail="Canonical PTL identity" />
              </>
            )}
          </div>
        </div>
        <div className="border-t border-slate-100 p-4 sm:p-5">
          <div className="mb-3 flex items-center justify-between gap-3">
            <h2 className="text-xs font-semibold text-slate-900">Profile navigation</h2>
            <button type="button" onClick={() => setReloadToken((value) => value + 1)} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-[10px] font-semibold text-slate-700 hover:bg-slate-50">
              <RefreshCw className="h-3 w-3" aria-hidden="true" /> Refresh profile
            </button>
          </div>
          <nav aria-label="Profile sections" className="grid gap-1.5 sm:grid-cols-2 lg:grid-cols-4">
            {navigation.map((item) => (
              <a key={item.id} href={"#" + item.id} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-[10px] font-semibold text-slate-700 transition hover:border-blue-300 hover:bg-blue-50 hover:text-blue-900">
                <span className="mr-2 text-slate-400">{item.number}</span>{item.label}
              </a>
            ))}
          </nav>
        </div>
      </header>

      {isAccount ? (
        <>
          {readErrors.evidence ? (
            <ReadError label="Account evidence coverage unavailable" message={readErrors.evidence} />
          ) : null}
          <SectionFrame
            id="account-identity"
            number="01"
            eyebrow="Account profile · Identity"
            title="Account Identity & Classification"
            description="The account profile is bound to the workspace account identity supplied by Institutional Source Topology. It does not infer a parent institution, legal ownership or account control."
          >
            {account ? (
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                <DataField label="Account name" value={displayValue(account.account_name ?? subject.display_name)} />
                <DataField label="Account reference" value={displayValue(account.provider_account_id_masked)} note="Masked provider reference only." />
                <DataField
                  label="Account type"
                  value={accountEvidence?.account_type.availability === "AVAILABLE"
                    ? displayValue(accountEvidence.account_type.value)
                    : accountEvidence?.account_type.availability === "CONFLICTING_VALUES"
                      ? "Conflicting evidence"
                      : displayValue(account.account_type)}
                  note={accountEvidence?.account_type.availability === "AVAILABLE"
                    ? `Evidence-backed · ${accountEvidence.account_type.record_count} consistent records`
                    : accountEvidence?.account_type.availability === "CONFLICTING_VALUES"
                      ? `${accountEvidence.account_type.distinct_value_count} different values across matched records; no value selected.`
                      : "Canonical Account identity value; no matching evidence value is available."}
                />
                <DataField label="Platform" value={displayValue(account.platform)} />
                <DataField label="Currency" value={displayValue(account.currency)} />
                <DataField label="Identity state" value={formatPtlDisplayLabel(account.identity_state)} />
                <DataField label="PTL subject code" value={displayValue(subject.subject_code)} />
                <DataField label="Account evidence snapshots" value={accountEvidence ? String(accountEvidence.account_snapshot_evidence_count ?? 0) : "Unavailable"} note="Exact Account-scoped Evidence Registry records." />
                <DataField label="First observed" value={displayDate(account.first_seen_at, regionalTime)} />
                <DataField label="Last observed" value={displayDate(account.last_seen_at, regionalTime)} />
              </div>
            ) : (
              <MissingContract title="Account identity projection unavailable" detail="The selected PTL subject does not currently return the canonical account identity projection. No provider or account values have been inferred." />
            )}
          </SectionFrame>

          <SectionFrame
            id="account-provider"
            number="02"
            eyebrow="Account profile · Provider identity"
            title="Provider, Custodian & Issuer"
            description="The canonical account projection identifies the provider and platform currently associated with this workspace account. A provider association does not establish legal custody or ownership."
          >
            {account ? (
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                <DataField
                  label="Provider / custodian / issuer"
                  value={accountEvidence?.broker.availability === "AVAILABLE"
                    ? displayValue(accountEvidence.broker.value)
                    : accountEvidence?.broker.availability === "CONFLICTING_VALUES"
                      ? "Conflicting evidence"
                      : displayValue(account.provider_name)}
                  note={accountEvidence?.broker.availability === "AVAILABLE"
                    ? `Evidence-backed · ${accountEvidence.broker.record_count} consistent Account snapshots`
                    : accountEvidence?.broker.availability === "CONFLICTING_VALUES"
                      ? "Matched Account snapshots contain conflicting broker names."
                      : "Canonical provider identity; no Account snapshot broker name is available."}
                />
                <DataField label="Provider identifier" value={displayValue(account.provider_id)} />
                <DataField label="Platform" value={displayValue(account.platform)} />
                <DataField label="Environment" value={formatPtlDisplayLabel(account.environment)} />
                <DataField
                  label="Broker server"
                  value={accountEvidence?.broker_server.availability === "AVAILABLE"
                    ? displayValue(accountEvidence.broker_server.value)
                    : accountEvidence?.broker_server.availability === "CONFLICTING_VALUES"
                      ? "Conflicting evidence"
                      : "Not found in matched evidence"}
                  note={accountEvidence?.broker_server.availability === "AVAILABLE"
                    ? `Evidence-backed · ${accountEvidence.broker_server.record_count} consistent records`
                    : accountEvidence?.broker_server.availability === "CONFLICTING_VALUES"
                      ? `${accountEvidence.broker_server.distinct_value_count} different values across matched records; no value selected.`
                      : "No server value is recorded in the exact matched Account evidence."}
                />
                <DataField label="Account reference" value={displayValue(account.provider_account_id_masked)} note="Masked provider reference only." />
              </div>
            ) : (
              <MissingContract title="Provider identity unavailable" detail="The canonical PTL account identity projection is not available. No provider, custodian or issuer identity is inferred." />
            )}
          </SectionFrame>

          <SectionFrame
            id="account-association"
            number="03"
            eyebrow="Account profile · Holder and institution"
            title="Account Holder & Associated Institution"
            description="This section is reserved for the legal or declared account holder and its associated institution. Provider identity and workspace ownership are not used as substitutes."
          >
            <MissingContract
              title="Account-holder relationship not present in matched evidence"
              detail={accountEvidence
                ? `The exact Account evidence match contains ${accountEvidence.section_coverage.holder_relationship?.record_count ?? 0} records with explicit holder, associated-institution or signatory fields. Provider USER snapshots are not treated as legal-holder evidence.`
                : "The exact Account evidence coverage could not be read. No holder or associated-institution relationship is inferred."}
            />
          </SectionFrame>

          <SectionFrame
            id="account-ownership"
            number="04"
            eyebrow="Account profile · Ownership and authority"
            title="Account Ownership & Authorised Parties"
            description="Beneficial ownership, legal ownership and authorized account parties require an account-scoped, authoritative relationship declaration."
          >
            <MissingContract
              title="Ownership and authorised-party declarations not present in matched evidence"
              detail={accountEvidence
                ? `The exact Account evidence match contains ${accountEvidence.section_coverage.ownership_and_authorised_parties?.record_count ?? 0} records with explicit ownership, beneficial-owner, controller, signatory or authorised-party fields. Institutional ownership is never copied into this Account.`
                : "The exact Account evidence coverage could not be read. No ownership or authorised-party relationship is inferred."}
            />
          </SectionFrame>

          <SectionFrame
            id="account-mandate"
            number="05"
            eyebrow="Account profile · Configuration"
            title="Account Configuration & Mandate"
            description="Account-specific operating configuration and mandate information belongs here when an authoritative subject-scoped record is available."
          >
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {account ? (
                <>
                  <DataField label="Base currency" value={displayValue(account.currency)} />
                  <DataField label="Identity state" value={formatPtlDisplayLabel(account.identity_state)} />
                  <DataField label="Account snapshot evidence" value={accountEvidence ? String(accountEvidence.account_snapshot_evidence_count ?? 0) : "Unavailable"} note="Provider account-state snapshots; not a mandate or ownership declaration." />
                  <DataField label="Financial snapshot evidence" value={accountEvidence ? String(accountEvidence.financial_snapshot_evidence_count ?? 0) : "Unavailable"} note="Balance, equity, margin and buying-power snapshot records; financial amounts are not copied into this identity section." />
                  <DataField
                    label="Margin mode"
                    value={accountEvidence?.provider_account_configuration.margin_mode.availability === "AVAILABLE"
                      ? displayValue(accountEvidence.provider_account_configuration.margin_mode.value)
                      : accountEvidence?.provider_account_configuration.margin_mode.availability === "CONFLICTING_VALUES"
                        ? "Conflicting evidence" : "Not supplied"}
                    note="Provider-reported Account snapshot setting."
                  />
                  <DataField
                    label="Leverage"
                    value={accountEvidence?.provider_account_configuration.leverage.availability === "AVAILABLE"
                      ? displayValue(accountEvidence.provider_account_configuration.leverage.value)
                      : accountEvidence?.provider_account_configuration.leverage.availability === "CONFLICTING_VALUES"
                        ? "Conflicting evidence" : "Not supplied"}
                    note="Provider-reported Account snapshot setting; not an independent risk-limit assessment."
                  />
                  <DataField
                    label="Limited-risk account"
                    value={accountEvidence?.provider_account_configuration.limited_risk.availability === "AVAILABLE"
                      ? (accountEvidence.provider_account_configuration.limited_risk.value === "true" ? "Yes" : "No")
                      : accountEvidence?.provider_account_configuration.limited_risk.availability === "CONFLICTING_VALUES"
                        ? "Conflicting evidence" : "Not supplied"}
                    note="Provider-reported Account snapshot flag."
                  />
                  <DataField
                    label="French-risk classification"
                    value={accountEvidence?.provider_account_configuration.french_risk.availability === "AVAILABLE"
                      ? (accountEvidence.provider_account_configuration.french_risk.value === "true" ? "Yes" : "No")
                      : accountEvidence?.provider_account_configuration.french_risk.availability === "CONFLICTING_VALUES"
                        ? "Conflicting evidence" : "Not supplied"}
                    note="Provider-reported Account snapshot flag; does not establish legal or regulatory classification by TTL."
                  />
                  <DataField
                    label="Provider account access rights"
                    value={accountEvidence?.provider_account_configuration.provider_access_rights.availability === "AVAILABLE"
                      ? displayValue(accountEvidence.provider_account_configuration.provider_access_rights.value).replaceAll("_", " ")
                      : accountEvidence?.provider_account_configuration.provider_access_rights.availability === "CONFLICTING_VALUES"
                        ? "Conflicting evidence" : "Not supplied"}
                    note="Provider-reported access-rights attribute only. It is not a TTL workspace role, authorized user or ownership declaration."
                  />
                </>
              ) : null}
              <MissingContract
                title="Formal mandate and permission declarations not present in matched evidence"
                detail={accountEvidence
                  ? `The exact Account evidence match contains ${accountEvidence.section_coverage.account_mandate_and_configuration?.record_count ?? 0} records with explicit mandate, investment-permission, trading-restriction, purpose or delegation fields. Provider account type is displayed separately in Section 01 and does not establish a trading mandate.`
                  : "The exact Account evidence coverage could not be read. No trading permissions or mandate are inferred from financial snapshots."}
              />
            </div>
          </SectionFrame>

          <SectionFrame
            id="account-connections"
            number="06"
            eyebrow="Account profile · Linked systems"
            title="Linked Systems & Source Connections"
            description="Connection and source-binding counts are read from the canonical account identity projection. Credentials and private provider payloads are not displayed."
          >
            {account ? (
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                <DataField label="Total source bindings" value={String(account.source_count)} />
                <DataField label="Active source bindings" value={String(account.active_source_count)} />
                <DataField label="Active provider connections" value={String(account.active_provider_connection_count)} />
                <DataField label="Active provider source contexts" value={String(account.active_provider_source_context_count)} />
                <DataField label="Authoritative source bindings" value={String(account.active_authoritative_binding_count)} />
                <DataField label="Matched Evidence Registry records" value={accountEvidence ? String(accountEvidence.evidence_count) : "Unavailable"} note="Exact workspace, provider, platform, native Account and environment match." />
                <DataField label="Matched evidence types" value={accountEvidence ? String(accountEvidence.evidence_type_count) : "Unavailable"} note={accountEvidence ? accountEvidence.evidence_types.map((item) => item.evidence_type).join(", ") : "Evidence coverage unavailable."} />
                <DataField label="First evidence registered" value={accountEvidence ? displayDate(accountEvidence.first_registered_at, regionalTime) : "Unavailable"} />
                <DataField label="Last evidence registered" value={accountEvidence ? displayDate(accountEvidence.last_registered_at, regionalTime) : "Unavailable"} />
                <DataField label="Broker account reconciliation" value="Not reconciled" note={account.broker_account_reconciliation.notice} />
              </div>
            ) : (
              <MissingContract title="Account source connections unavailable" detail="The current PTL account identity projection does not provide linked-system or source-binding metadata." />
            )}
          </SectionFrame>

          <SectionFrame
            id="account-documents"
            number="07"
            eyebrow="Account profile · Documentation"
            title="Account Agreements & Documentation"
            description="This register is intended for account agreements and account-level documents, not claim-level evidence or pillar assessment material."
          >
            <MissingContract
              title="Account agreements and document references not present in matched evidence"
              detail={accountEvidence
                ? `The exact Account evidence match contains ${accountEvidence.section_coverage.account_documentation?.record_count ?? 0} records with explicit agreement, contract, fee-schedule or document-reference fields. Trading and claim evidence is not substituted for an account agreement register.`
                : "The exact Account evidence coverage could not be read. No account document is inferred from claim-level or trading evidence."}
            />
          </SectionFrame>

          <SectionFrame
            id="account-access-disclosure"
            number="08"
            eyebrow="Account profile · Access and disclosure"
            title="Access, Administration & Disclosure"
            description="The profile separates PTL subject configuration from user authorization, account permissions and external disclosure."
          >
            <div className="grid gap-3 lg:grid-cols-2">
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                <h3 className="text-xs font-semibold text-slate-900">PTL profile configuration</h3>
                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  <DataField label="Configuration version" value={String(subject.profile_configuration.version)} />
                  <DataField label="Last configuration update" value={displayDate(subject.profile_configuration.updated_at, regionalTime)} />
                </div>
                <p className="mt-3 text-[10px] leading-5 text-slate-600">This is profile configuration metadata. It is not an account permission or user-role decision.</p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                <h3 className="text-xs font-semibold text-slate-900">Internal publication drafts</h3>
                {readErrors.publication ? <ReadError label="Publication read unavailable" message={readErrors.publication} /> : null}
                {publicationDrafts?.length ? publicationDrafts.map((draft) => (
                  <div key={draft.publication_id} className="mt-2 rounded-lg border border-slate-200 bg-white p-3">
                    <div className="text-[10px] font-semibold text-slate-900">Draft version {draft.publication_version}</div>
                    <div className="mt-1 text-[10px] text-slate-600">Source profile version: {displayValue(draft.source_profile_version)}</div>
                    <div className="mt-1 text-[10px] text-slate-600">Updated: {displayDate(draft.updated_at ?? draft.created_at, regionalTime)}</div>
                    <div className="mt-1 text-[10px] font-semibold text-amber-800">Internal draft · external access disabled</div>
                  </div>
                )) : !readErrors.publication ? <p className="mt-2 text-[10px] text-slate-500">No internal publication draft is recorded for this account.</p> : null}
                <div className="mt-3">
                  <DataField
                    label="Provider USER evidence snapshots"
                    value={accountEvidence ? String(accountEvidence.provider_user_evidence_count ?? 0) : "Unavailable"}
                    note="Provider identity snapshots do not establish workspace users, account permissions or access grants."
                  />
                </div>
              </div>
            </div>
            <div className="mt-3">
              <MissingContract
                title="Account access-role and administration records not present in matched evidence"
                detail={accountEvidence
                  ? `The exact Account evidence match contains ${accountEvidence.section_coverage.access_and_administration?.record_count ?? 0} records with explicit access-role, administrator, user permission or access-history fields. Provider USER snapshots are not treated as user authorizations.`
                  : "The exact Account evidence coverage could not be read. Opening this profile does not grant account access or external disclosure."}
              />
            </div>
          </SectionFrame>
        </>
      ) : (
        <>
          <SectionFrame
            id="identity-registration"
            number="01"
            eyebrow={`${typeLabel(subject.subject_type)} profile · Legal identity`}
            title="Entity Identity & Registration"
            description="The authoritative PTL subject identity and registration attributes currently available to this profile. Missing registration fields remain visibly unprovided rather than inferred."
          >
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              <DataField label="Legal / registered name" value={displayValue(subject.legal_name?.trim() || subject.display_name)} />
              <DataField label="Display name" value={displayValue(subject.display_name)} />
              <DataField label="Entity type" value={typeLabel(subject.subject_type)} />
              <DataField label="PTL subject code" value={displayValue(subject.subject_code)} />
              <DataField label="Jurisdiction" value={displayValue(subject.jurisdiction)} />
              <DataField label="Website" value={displayValue(subject.website_url)} />
              <DataField label="Lifecycle" value={formatPtlDisplayLabel(subject.profile_status)} />
              <DataField label="Record created" value={displayDate(subject.created_at, regionalTime)} />
              <DataField label="Record last updated" value={displayDate(subject.updated_at, regionalTime)} />
            </div>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <MissingContract title="Legal form and registration number not available" detail="The current PTL subject contract does not provide legal form, company or charity registration number, registration authority or incorporation date." />
              <MissingContract title="Registered addresses and official contacts not available" detail="Registered address, principal operating address, official telephone and official contact email are not supplied by the current PTL subject contract." />
              <MissingContract title="Regulatory registration identifiers not available" detail="No subject-scoped regulatory registration or licence identifier is exposed in the current identity contract." />
              <MissingContract title="Business description" detail={displayValue(subject.description)} />
            </div>
          </SectionFrame>

          <SectionFrame
            id="source-connections"
            number="02"
            eyebrow={`${typeLabel(subject.subject_type)} profile · Recognition and connectivity`}
            title="Identity & Authoritative Source Connections"
            description="The IEC institutional identity and source topology show how systems recognize and connect to this subject. Connection metadata is not evidence assessment or proof of successful acquisition."
          >
            <ReadError label="IEC topology read unavailable" message={readErrors.connections} />
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              <DataField label="IEC institutional identity" value={displayValue(subject.iec_institutional_profile_id)} />
              <DataField label="IEC profile name" value={displayValue(iecTopology?.profile.legal_name)} />
              <DataField label="Institution classification" value={formatPtlDisplayLabel(iecTopology?.profile.institution_type, "Not supplied")} />
              <DataField label="IEC jurisdiction" value={displayValue(iecTopology?.profile.jurisdiction)} />
              <DataField label="Operating model" value={displayValue(iecTopology?.profile.operating_model)} />
              <DataField label="Registered source nodes" value={iecTopology ? String(iecTopology.source_nodes.length) : subject.iec_institutional_profile_id ? "Unavailable" : "Not linked"} />
              <DataField label="Registered source relationships" value={iecTopology ? String(iecTopology.relationships.length) : "Not available"} />
              <DataField label="Acquisition capability" value={iecTopology ? (iecTopology.acquisition_enabled ? "Enabled" : "Disabled") : "Not available"} />
            </div>
            {iecTopology?.source_nodes.length ? (
              <div className="mt-4">
                <div className="mb-2 flex items-center gap-2 text-xs font-semibold text-slate-900"><Database className="h-4 w-4 text-blue-700" aria-hidden="true" /> Registered source systems</div>
                <div className="grid gap-2 md:grid-cols-2">
                  {iecTopology.source_nodes.map((node) => (
                    <div key={node.source_node_id} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-slate-900">{displayValue(node.source_label)}</span>
                        <span className="rounded-full border border-slate-200 bg-white px-2 py-1 text-[9px] font-semibold text-slate-600">{formatPtlDisplayLabel(node.state)}</span>
                      </div>
                      <div className="mt-1 text-[10px] text-slate-500">{formatPtlDisplayLabel(node.source_category)}</div>
                      <div className="mt-1 text-[9px] text-slate-500">{node.parent_source_node_id ? "Child source node" : "Top-level source node"}</div>
                    </div>
                  ))}
                </div>
              </div>
            ) : (
              <p className="mt-3 rounded-lg bg-slate-50 px-3 py-2 text-[10px] leading-5 text-slate-600">
                {subject.iec_institutional_profile_id
                  ? "The linked IEC profile has no source nodes in the current topology projection."
                  : "No IEC institutional identity is linked. The profile does not infer a source connection."}
              </p>
            )}
            {sourceConnectionHref ? (
              <div className="mt-4">
                <Link href={sourceConnectionHref} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50">
                  Open authoritative IEC profile <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                </Link>
              </div>
            ) : null}
            <p className="mt-3 text-[10px] leading-5 text-slate-500">
              Authentication method classifications, source-owner identities and connection history are not exposed in the current safe PTL profile projection. Credentials, secret references and raw source metadata are not displayed.
            </p>
          </SectionFrame>

          <SectionFrame
            id="entity-relationships"
            number="03"
            eyebrow={`${typeLabel(subject.subject_type)} profile · Structure`}
            title={subject.subject_type === "INSTITUTION" ? "Corporate Structure & Entity Relationships" : "Entity Relationships"}
            description="The PTL relationship register is the source for governed institution, fund and strategy associations. A subject relationship is not automatically a legal parent, subsidiary, ownership or control finding."
          >
            <ReadError label="Relationship graph read unavailable" message={readErrors.relationships} />
            {relationshipRows.length ? (
              <div className="space-y-2">
                {relationshipRows.map(({ relationship, source, target }) => (
                  <div key={relationship.relationship_id} className="grid gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3 md:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] md:items-center">
                    <div className="min-w-0">
                      <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">From</div>
                      <div className="mt-1 break-words text-xs font-semibold text-slate-900">{source?.display_name ?? relationship.source_subject_id}</div>
                      <div className="text-[9px] text-slate-500">{source ? typeLabel(source.subject_type) : "PTL subject"}</div>
                    </div>
                    <div className="flex flex-wrap items-center justify-center gap-2 text-[9px] font-semibold text-slate-600">
                      <span className="rounded-full border border-slate-200 bg-white px-2 py-1">{formatPtlDisplayLabel(relationship.relationship_type)}</span>
                      <ArrowRight className="h-3 w-3" aria-hidden="true" />
                      <span className={relationship.status === "ACTIVE" ? "text-emerald-700" : "text-slate-500"}>{formatPtlDisplayLabel(relationship.status)}</span>
                    </div>
                    <div className="min-w-0">
                      <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">To</div>
                      <div className="mt-1 break-words text-xs font-semibold text-slate-900">{target?.display_name ?? relationship.target_subject_id}</div>
                      <div className="text-[9px] text-slate-500">{target ? typeLabel(target.subject_type) : "PTL subject"}</div>
                    </div>
                    <div className="md:col-span-3 text-[9px] text-slate-500">
                      Effective: {displayDate(relationship.effective_from, regionalTime)} – {relationship.effective_to ? displayDate(relationship.effective_to, regionalTime) : "No end date recorded"}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-[11px] leading-5 text-slate-600">
                {relationshipGraph
                  ? "No relationships are currently returned for this subject by the PTL relationship register."
                  : "The PTL relationship graph is not available. No connected entities have been inferred."}
              </p>
            )}
            {relationshipGraph?.scan.truncated ? (
              <p className="mt-2 text-[10px] leading-5 text-amber-800">The relationship graph reports a bounded traversal. Additional related records may exist beyond this result.</p>
            ) : null}
            {subject.subject_type === "INSTITUTION" ? (
              <div className="mt-4 rounded-xl border border-slate-200 p-4">
                <div className="flex items-center gap-2 text-xs font-semibold text-slate-900"><GitBranch className="h-4 w-4 text-blue-700" aria-hidden="true" /> Ownership and control declaration</div>
                <ReadError label="Ownership declaration read unavailable" message={readErrors.ownership} />
                {ownershipStructure?.availability === "AVAILABLE" && ownershipStructure.current ? (
                  <>
                    <div className="mt-3 grid gap-2 sm:grid-cols-3">
                      <DataField label="Declaration lifecycle" value={formatPtlDisplayLabel(ownershipStructure.current.lifecycle_state)} />
                      <DataField label="Declared entities" value={String(ownershipStructure.current.structure_payload.entities.length)} />
                      <DataField label="Declared relationships" value={String(ownershipStructure.current.structure_payload.relationships.length)} />
                    </div>
                    <div className="mt-2 flex flex-wrap gap-2 text-[9px]">
                      <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-slate-600">{formatPtlDisplayLabel(ownershipStructure.current.source_classification)}</span>
                      <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-1 font-semibold text-amber-900">Independent verification not established</span>
                    </div>
                    {ownershipStructure.current.structure_payload.relationships.length ? (
                      <div className="mt-3 space-y-1">
                        {ownershipStructure.current.structure_payload.relationships.slice(0, 8).map((item) => (
                          <div key={item.relationship_ref} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2 text-[10px]">
                            <span className="font-semibold text-slate-800">{formatPtlDisplayLabel(item.relationship_type)}</span>
                            <span className="text-slate-600">{item.percentage ? item.percentage + "%" : "No percentage stated"} · {formatPtlDisplayLabel(item.ownership_nature)}</span>
                          </div>
                        ))}
                      </div>
                    ) : null}
                    <p className="mt-3 text-[10px] leading-5 text-slate-500">{ownershipStructure.notice}</p>
                  </>
                ) : ownershipStructure?.availability === "NOT_RECORDED" ? (
                  <p className="mt-2 text-[10px] leading-5 text-slate-600">No ownership declaration is recorded for this institution.</p>
                ) : !readErrors.ownership ? (
                  <p className="mt-2 text-[10px] leading-5 text-slate-500">Ownership declaration status is not available in this read.</p>
                ) : null}
              </div>
            ) : null}
          </SectionFrame>

          <SectionFrame
            id="business-mandate"
            number="04"
            eyebrow={`${typeLabel(subject.subject_type)} profile · Declared activities`}
            title="Business Activities & Institutional Mandate"
            description="This section presents factual descriptions explicitly declared in the PTL or IEC identity record. It does not reproduce investment performance, trading analytics or risk assessment."
          >
            <div className="grid gap-3 sm:grid-cols-2">
              <DataField label="Institution classification" value={formatPtlDisplayLabel(iecTopology?.profile.institution_type, "Not supplied")} />
              <DataField label="Declared operating model" value={displayValue(iecTopology?.profile.operating_model)} />
            </div>
            <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">PTL subject description</div>
              <p className="mt-2 whitespace-pre-wrap text-xs leading-6 text-slate-700">{subject.description?.trim() || "No business description has been declared in the current PTL subject record."}</p>
            </div>
            <MissingContract title="Detailed mandate and business-line records not integrated" detail="Products and services, investment mandate, served markets, operating jurisdictions, divisions, business lines and strategic activities do not have a dedicated subject-scoped profile contract in the current implementation." />
          </SectionFrame>

          <SectionFrame
            id="institutional-documents"
            number="05"
            eyebrow={`${typeLabel(subject.subject_type)} profile · Corporate records`}
            title={subject.subject_type === "INSTITUTION" ? "Institutional Documents & Declarations" : "Entity Documents & Declarations"}
            description="This register is reserved for documents belonging to the institution itself. Claim-level evidence, evidence timelines and CEI assessments remain in the Evidence Registry and the twelve pillar profiles."
          >
            <MissingContract title="Institution-scoped document register not integrated" detail="The current PTL profile API does not expose a dedicated subject-scoped document register for incorporation certificates, operating licences, constitutional documents, corporate policies, service agreements or institutional declarations. No general evidence or artifact collection is substituted here." />
          </SectionFrame>

          <SectionFrame
            id="profile-governance"
            number="06"
            eyebrow={`${typeLabel(subject.subject_type)} profile · Administration`}
            title="Access, Administration & Profile Governance"
            description="The profile configuration record is shown separately from the authorization system. User roles, profile permissions and administration history are not inferred from IEC source grants."
          >
            <div className="grid gap-3 lg:grid-cols-2">
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                <h3 className="text-xs font-semibold text-slate-900">PTL profile configuration</h3>
                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  <DataField label="Configuration version" value={String(subject.profile_configuration.version)} />
                  <DataField label="Last configuration update" value={displayDate(subject.profile_configuration.updated_at, regionalTime)} />
                  <DataField label="Configured sections" value={String(subject.profile_configuration.included_sections.length)} />
                  <DataField label="Available section definitions" value={String(subject.profile_configuration.available_sections.length)} />
                </div>
                {subject.profile_configuration.section_order.length ? (
                  <div className="mt-3">
                    <div className="text-[9px] font-bold uppercase tracking-wide text-slate-500">Stored section order</div>
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {subject.profile_configuration.section_order.map((item) => (
                        <span key={item} className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[9px] text-slate-600">{formatPtlDisplayLabel(item)}</span>
                      ))}
                    </div>
                  </div>
                ) : null}
              </div>
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                <h3 className="text-xs font-semibold text-slate-900">Authorization and administration</h3>
                <MissingContract title="Subject-scoped access-role contract not integrated" detail="The current profile contracts do not expose profile owners, administrators, authorized users, roles, access scopes, restrictions or administrative activity history. PTL configuration metadata is not an authorization decision." />
              </div>
            </div>
            <p className="mt-3 text-[10px] leading-5 text-slate-500">Claim-level approvals and disputes remain in Claim Governance. IIS case access remains controlled by IIS access-purpose and case-level authorization.</p>
          </SectionFrame>

          <SectionFrame
            id="mapped-claims"
            number="07"
            eyebrow={`${typeLabel(subject.subject_type)} profile · Navigation directory`}
            title="Mapped Claims & Pillar Directory"
            description="A claim identity and navigation register only. Each entry shows its exact claim version, mapped pillar, lifecycle and visibility, with links to the owning pillar profile and Claim Internal View. No assessment, CEI findings, evidence timeline or analytical output is copied here."
          >
            <ReadError label="Mapped-claim projection unavailable" message={readErrors.claims} />
            {institutionalClaims ? (
              <>
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div className="text-[10px] text-slate-600">
                    Projection state: <strong className="text-slate-900">{formatPtlDisplayLabel(institutionalClaims.availability)}</strong>
                    {" · "}{mappedClaimRows.length} mapped claim entries
                  </div>
                  <Link href={pillarDirectoryHref} className="inline-flex items-center gap-1.5 rounded-lg bg-slate-950 px-3 py-2 text-[10px] font-semibold text-white hover:bg-slate-800">
                    Twelve pillar profiles <ArrowRight className="h-3 w-3" aria-hidden="true" />
                  </Link>
                </div>
                {mappedClaimRows.length ? (
                  <div className="space-y-2">
                    {mappedClaimRows.map(({ claim, pillarNumber, pillarTitle }) => {
                      const pillar = PTL_PILLAR_PROFILES.find((item) => item.pillar_number === pillarNumber);
                      const claimHref = claim.claim_id && claim.version_number > 0
                        ? "/workspace/" + workspaceId + "/ucs/" + claim.claim_id + "?version_number=" + claim.version_number
                        : null;
                      return (
                        <div key={String(claim.claim_id ?? claim.name) + ":" + claim.version_number} className="flex flex-col gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3 sm:flex-row sm:items-center sm:justify-between">
                          <div className="min-w-0">
                            <div className="break-words text-xs font-semibold text-slate-900">{claim.name}</div>
                            <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[9px] text-slate-500">
                              <span>Claim ID: {displayValue(claim.claim_id)}</span>
                              <span>Version: {claim.version_number}</span>
                              <span>P{String(pillarNumber).padStart(2, "0")} · {pillarTitle}</span>
                              <span>Lifecycle: {formatPtlDisplayLabel(claim.lifecycle)}</span>
                              <span>Visibility: {formatPtlDisplayLabel(claim.visibility)}</span>
                            </div>
                          </div>
                          <div className="flex shrink-0 flex-wrap gap-2">
                            {pillar ? (
                              <Link href={getPTLPillarProfileHref(workspaceId, subject.subject_id, pillar)} className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-[9px] font-semibold text-slate-700 hover:bg-slate-100">
                                Open pillar profile
                              </Link>
                            ) : null}
                            {claimHref ? (
                              <Link href={claimHref} className="rounded-lg bg-slate-950 px-2.5 py-2 text-[9px] font-semibold text-white hover:bg-slate-800">
                                Claim Internal View
                              </Link>
                            ) : null}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <p className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-[10px] leading-5 text-slate-600">The current subject-scoped Claim Operations projection contains no mapped claim entries.</p>
                )}
                {institutionalClaims.claim_scan.may_have_more ? (
                  <p className="mt-3 text-[10px] leading-5 text-amber-800">This projection is bounded. Additional mapped claims may be available from the authoritative Claim Operations domain.</p>
                ) : null}
              </>
            ) : !readErrors.claims ? (
              <MissingContract title="Mapped claim directory not available" detail="No mapped-claim projection is available for this PTL subject. No claims, versions or pillar mappings are inferred." />
            ) : null}
            <div className="mt-4 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
              {PTL_PILLAR_PROFILES.map((pillar) => (
                <Link key={pillar.pillar_number} href={getPTLPillarProfileHref(workspaceId, subject.subject_id, pillar)} className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-[10px] font-semibold text-slate-700 hover:border-blue-300 hover:bg-blue-50">
                  <span>P{String(pillar.pillar_number).padStart(2, "0")} · {pillar.title}</span>
                  <ArrowRight className="h-3 w-3 shrink-0" aria-hidden="true" />
                </Link>
              ))}
            </div>
          </SectionFrame>

          <SectionFrame
            id="publication-disclosure"
            number="08"
            eyebrow={`${typeLabel(subject.subject_type)} profile · Disclosure governance`}
            title="Publication, Sharing & Disclosure Governance"
            description="This view reports subject-scoped internal PTL draft records only. Draft existence is not publication approval, external disclosure, recipient access or successful external access."
          >
            <ReadError label="Publication draft read unavailable" message={readErrors.publication} />
            {publicationDrafts?.length ? (
              <div className="space-y-2">
                {publicationDrafts.map((draft) => (
                  <div key={draft.publication_id} className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="text-xs font-semibold text-slate-900">Internal profile draft · version {draft.publication_version}</div>
                      <span className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-[9px] font-bold text-amber-900">Not published</span>
                    </div>
                    <div className="mt-2 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                      <DataField label="Lifecycle" value={formatPtlDisplayLabel(draft.lifecycle_state)} />
                      <DataField label="Source profile version" value={displayValue(draft.source_profile_version)} />
                      <DataField label="Created" value={displayDate(draft.created_at, regionalTime)} />
                      <DataField label="Updated" value={displayDate(draft.updated_at, regionalTime)} />
                    </div>
                    {draft.latest_snapshot ? (
                      <div className="mt-2 break-all rounded-lg border border-slate-200 bg-white px-3 py-2 text-[9px] text-slate-600">
                        Draft snapshot {draft.latest_snapshot.snapshot_id} · SHA-256 {draft.latest_snapshot.snapshot_sha256}
                      </div>
                    ) : (
                      <p className="mt-2 text-[9px] text-slate-500">No draft preview snapshot is recorded.</p>
                    )}
                    <p className="mt-2 text-[9px] font-semibold text-slate-600">External access: disabled</p>
                  </div>
                ))}
              </div>
            ) : !readErrors.publication ? (
              <MissingContract title="No internal publication draft recorded" detail="No subject-scoped internal publication draft is currently returned. This profile does not create drafts, approve publication or grant recipient access when opened." />
            ) : null}
            <p className="mt-3 text-[10px] leading-5 text-slate-500">Publication eligibility, approval workflow, disclosure packages, recipient grants, publication history, revision, suspension and withdrawal remain governed by the dedicated publication workflow.</p>
          </SectionFrame>
        </>
      )}

      <footer className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-[10px] leading-5 text-slate-600">
        <div className="flex items-start gap-2">
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-slate-500" aria-hidden="true" />
          <p>
            This is an identity and entity-management workspace, not a second intelligence dashboard. Pillar assessments, claim evidence, CEI, financial and trading analytics, risk outputs and Trust Intelligence remain owned by their authoritative TTL domains.
          </p>
        </div>
      </footer>
    </div>
  );
}
