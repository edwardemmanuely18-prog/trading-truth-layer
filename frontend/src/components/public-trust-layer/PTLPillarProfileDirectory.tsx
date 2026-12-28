"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, ArrowRight, Layers3, LoaderCircle, ShieldCheck } from "lucide-react";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import {
  getPTLSubject,
  getPTLInstitutionalClaims,
  getPTLAccountClaims,
  type PTLInstitutionalClaimsProjection,
  type PTLAccountClaimsProjection,
  type PTLSubjectDetail,
} from "@/lib/public-trust-layer-api";
import {
  getPTLPillarProfilesForSubject,
  formatPTLPillarLayer,
  getPTLPillarProfileHref,
  type PTLPillarDefinition,
} from "@/lib/ptl-pillar-profiles";

type Props = { workspaceId: number; subjectId: string };

type PTLPillarDirectoryLoadState = {
  key: string;
  loading: boolean;
  subject: PTLSubjectDetail | null;
  claims: PTLInstitutionalClaimsProjection | PTLAccountClaimsProjection | null;
  claimsUnavailable: boolean;
  error: Error | null;
};

function pillarClaimCount(projection: PTLInstitutionalClaimsProjection | PTLAccountClaimsProjection | null, pillarNumber: number): number | null {
  if (!projection) return null;
  const pillar = projection.pillars.find((item) => item.pillar_number === pillarNumber);
  return pillar?.mapped_claim_count ?? 0;
}

function PillarCard({
  pillar,
  workspaceId,
  subjectId,
  claimCount,
}: {
  pillar: PTLPillarDefinition;
  workspaceId: number;
  subjectId: string;
  claimCount: number | null;
}) {
  const synthesis = pillar.role === "CROSS_PILLAR_SYNTHESIS";
  return (
    <Link
      href={getPTLPillarProfileHref(workspaceId, subjectId, pillar)}
      className={`group flex h-full min-w-0 flex-col rounded-2xl border bg-white p-4 shadow-sm transition hover:-translate-y-0.5 hover:border-slate-400 hover:shadow-md focus:outline-none focus:ring-2 focus:ring-blue-400 focus:ring-offset-2 ${synthesis ? "border-violet-200" : "border-slate-200"}`}
      aria-label={`Open P${String(pillar.pillar_number).padStart(2, "0")} ${pillar.title} profile`}
    >
      <div className="flex items-start justify-between gap-3">
        <span className={`inline-flex h-9 min-w-9 items-center justify-center rounded-xl px-2 text-xs font-bold ${synthesis ? "bg-violet-100 text-violet-900" : "bg-slate-950 text-white"}`}>
          P{String(pillar.pillar_number).padStart(2, "0")}
        </span>
        <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[9px] font-semibold text-slate-600">
          {claimCount === null ? "Claims unavailable" : `${claimCount.toLocaleString()} mapped claims`}
        </span>
      </div>
      <h2 className="mt-4 text-sm font-semibold text-slate-950 group-hover:text-blue-800">{pillar.title}</h2>
      <p className="mt-1.5 flex-1 text-xs leading-5 text-slate-600">{pillar.purpose}</p>
      <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
        <span className="text-[9px] font-semibold text-slate-500">{formatPTLPillarLayer(pillar.layer)}</span>
        <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-blue-700">
          Open profile <ArrowRight className="h-3.5 w-3.5 transition group-hover:translate-x-0.5" aria-hidden="true" />
        </span>
      </div>
      {synthesis ? (
        <p className="mt-3 rounded-lg border border-violet-100 bg-violet-50 px-2.5 py-2 text-[10px] leading-4 text-violet-900">
          Cross-pillar synthesis of P01–P11. Trust Intelligence remains the synthesis authority.
        </p>
      ) : null}
    </Link>
  );
}

export default function PTLPillarProfileDirectory({ workspaceId, subjectId }: Props) {
  const loadKey = `${workspaceId}:${subjectId}`;
  const [loadState, setLoadState] = useState<PTLPillarDirectoryLoadState>({
    key: "",
    loading: true,
    subject: null,
    claims: null,
    claimsUnavailable: false,
    error: null,
  });

  useEffect(() => {
    let active = true;

    async function loadDirectory() {
      try {
        const loadedSubject = await getPTLSubject(workspaceId, subjectId);
        if (!active) return;
        if (loadedSubject.workspace_id !== workspaceId || loadedSubject.subject_id !== subjectId) {
          throw new Error("The returned PTL subject does not match this workspace and subject route.");
        }
        if (loadedSubject.profile_status !== "ACTIVE") {
          throw new Error("Pillar profiles are available only for an ACTIVE PTL subject.");
        }

        let loadedClaims: PTLInstitutionalClaimsProjection | PTLAccountClaimsProjection | null = null;
        let loadedClaimsUnavailable = false;
        try {
          const projection = loadedSubject.subject_type === "ACCOUNT"
            ? await getPTLAccountClaims(workspaceId, subjectId)
            : await getPTLInstitutionalClaims(workspaceId, subjectId);
          if (projection.workspace_id === workspaceId && projection.subject_id === subjectId) {
            loadedClaims = projection;
          } else {
            loadedClaimsUnavailable = true;
          }
        } catch {
          loadedClaimsUnavailable = true;
        }

        if (!active) return;
        setLoadState({
          key: loadKey,
          loading: false,
          subject: loadedSubject,
          claims: loadedClaims,
          claimsUnavailable: loadedClaimsUnavailable,
          error: null,
        });
      } catch (reason) {
        if (!active) return;
        setLoadState({
          key: loadKey,
          loading: false,
          subject: null,
          claims: null,
          claimsUnavailable: false,
          error: reason instanceof Error ? reason : new Error("The PTL pillar directory could not be loaded."),
        });
      }
    }

    void loadDirectory();

    return () => { active = false; };
  }, [workspaceId, subjectId, loadKey]);

  const isCurrentLoad = loadState.key === loadKey;
  const loading = !isCurrentLoad || loadState.loading;
  const subject = isCurrentLoad ? loadState.subject : null;
  const claims = isCurrentLoad ? loadState.claims : null;
  const claimsUnavailable = isCurrentLoad && loadState.claimsUnavailable;
  const error = isCurrentLoad ? loadState.error : null;
  const pillarProfiles = getPTLPillarProfilesForSubject(subject?.subject_type ?? "INSTITUTION");

  const accessHref = `/workspace/${workspaceId}/public-trust-layer/institutional-profile-access`;
  const subjectHref = `/workspace/${workspaceId}/public-trust-layer/institutional-profile-access/${encodeURIComponent(subjectId)}`;

  if (loading) {
    return (
      <div role="status" aria-live="polite" aria-busy="true" className="rounded-2xl border border-slate-200 bg-white p-8 text-sm text-slate-500">
        <LoaderCircle className="mr-2 inline h-4 w-4 animate-spin" aria-hidden="true" />
        Loading the workspace-scoped canonical pillar directory…
      </div>
    );
  }

  if (error) {
    return <WorkspaceRequestFailureNotice error={error} areaLabel="the canonical pillar directory" />;
  }

  if (!subject) {
    return <WorkspaceRequestFailureNotice error={new Error("The selected PTL subject is unavailable in this workspace.")} areaLabel="the canonical pillar directory" />;
  }

  return (
    <div className="space-y-5">
      <header className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-3">
          <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">
            <Layers3 className="h-4 w-4" aria-hidden="true" /> PTL · Canonical pillar profiles
          </div>
          <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[9px] font-semibold text-emerald-800">Internal subject scope</span>
        </div>
        <div className="p-5 sm:p-6">
          <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Workspace {workspaceId} · {subject.subject_type}</div>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950">Twelve pillar profiles</h1>
          <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">
            A consistent six-section inspection structure for each canonical pillar, scoped to {subject.display_name}. Pillar profiles are read-only projections; canonical claims, evidence, analytics, investigations and verification remain owned by their respective TTL domains.
          </p>
          <div className="mt-4 flex flex-wrap gap-2">
            <span className="rounded-lg bg-slate-100 px-3 py-2 text-[10px] font-semibold text-slate-700">Subject: {subject.display_name}</span>
            <span className="rounded-lg bg-slate-100 px-3 py-2 text-[10px] font-semibold text-slate-700">12 canonical pillars</span>
            {claimsUnavailable ? <span className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[10px] font-semibold text-amber-900">Claims projection unavailable</span> : null}
          </div>
          {subject.subject_type === "ACCOUNT" ? (
            <div role="status" className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs leading-5 text-slate-700">
              Account-specific assessment domains are shown below. Direct claim counts use exact Account scope; aggregate or mixed Account/IEC claims are shown only as contextual references in the pillar workspace. Account P12 is Connectivity, Reconciliation & Audit—not Institutional Trust Intelligence.
            </div>
          ) : null}
          <div className="mt-4 flex flex-wrap gap-2">
            <Link href={subjectHref} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50">
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" /> {subject.subject_type === "ACCOUNT" ? "Account profile" : "Subject profile"}
            </Link>
            <Link href={accessHref} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-[10px] font-semibold text-slate-700 hover:bg-slate-50">
              Profile Access
            </Link>
          </div>
        </div>
      </header>

      <section className="rounded-2xl border border-blue-200 bg-blue-50/70 p-4 text-xs leading-5 text-blue-950">
        <div className="flex items-start gap-2">
          <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <p>
            {subject.subject_type === "ACCOUNT"
              ? "All twelve Account pillars are domain assessments. The common six-section workspace is a navigation contract; claim relevance mapping is not an assessment or verification result."
              : "P01–P11 are domain pillars. P12 is the Trust Intelligence synthesis of those eleven pillars. The six sections are a common navigation contract, not six independent data stores or a new verification methodology."}
          </p>
        </div>
      </section>

      <section aria-label="Canonical pillar profiles" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {pillarProfiles.map((pillar) => (
          <PillarCard
            key={pillar.pillar_number}
            pillar={pillar}
            workspaceId={workspaceId}
            subjectId={subjectId}
            claimCount={claimsUnavailable ? null : pillarClaimCount(claims, pillar.pillar_number)}
          />
        ))}
      </section>

      <p className="text-[10px] leading-5 text-slate-500">
        Direct Account claim counts use canonical Account scope; Institutional counts use exact IEC linkage. Neither is a measure of verification, evidence sufficiency, profile completeness or disclosure eligibility.
      </p>
    </div>
  );
}
