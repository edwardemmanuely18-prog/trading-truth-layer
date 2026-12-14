"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Activity, Building2, Clock3, FileCheck2, FileText, GitBranch, Network, ShieldAlert, ShieldCheck, Sparkles } from "lucide-react";
import { useWorkspacePageAccessV2 } from "@/hooks/useWorkspaceEntitlementsV2";
import { isPageAccessGranted } from "@/lib/billing-v2-contracts";
import PtlSelfApprovalRequestCard from "@/components/public-trust-layer/PtlSelfApprovalRequestCard";
import { listPTLPublicClaims, type PTLClaimPortfolioSummary } from "@/lib/public-trust-layer-api";

type Props = { workspaceId: number };

const PAGE_KEYS = {
  profile: "feature.public_trust.page.fund_institution_strategy_profile.access",
  claims: "feature.public_trust.page.public_claims_verification_records.access",
  evidence: "feature.public_trust.page.evidence_transparency_provenance.access",
  trust: "feature.public_trust.page.trust_intelligence_disclosure.access",
  reports: "feature.public_trust.page.institutional_reports_certificates_evidence_packages.access",
  governance: "feature.public_trust.page.publication_sharing_disclosure_governance.access",
} as const;

export default function PublicTrustLayerHomeContent({ workspaceId }: Props) {
  const profile = useWorkspacePageAccessV2(workspaceId, PAGE_KEYS.profile);
  const claims = useWorkspacePageAccessV2(workspaceId, PAGE_KEYS.claims);
  const evidence = useWorkspacePageAccessV2(workspaceId, PAGE_KEYS.evidence);
  const trust = useWorkspacePageAccessV2(workspaceId, PAGE_KEYS.trust);
  const reports = useWorkspacePageAccessV2(workspaceId, PAGE_KEYS.reports);
  const governance = useWorkspacePageAccessV2(workspaceId, PAGE_KEYS.governance);
  const states = [profile, claims, evidence, trust, reports, governance];
  const canReadClaims = claims.state !== "loading" && claims.state !== "error" && isPageAccessGranted(claims.decision);
  const [claimSummary, setClaimSummary] = useState<PTLClaimPortfolioSummary | null>(null);
  const [claimSummaryLoading, setClaimSummaryLoading] = useState(false);
  const [claimSummaryError, setClaimSummaryError] = useState(false);

  useEffect(() => {
    let active = true;
    if (!canReadClaims) {
      setClaimSummary(null);
      setClaimSummaryError(false);
      setClaimSummaryLoading(false);
      return () => { active = false; };
    }
    setClaimSummaryLoading(true);
    setClaimSummaryError(false);
    void listPTLPublicClaims(workspaceId, { pageSize: 1, includeSummary: true })
      .then((result) => {
        if (active) setClaimSummary(result.portfolio_summary ?? null);
      })
      .catch(() => {
        if (active) {
          setClaimSummary(null);
          setClaimSummaryError(true);
        }
      })
      .finally(() => {
        if (active) setClaimSummaryLoading(false);
      });
    return () => { active = false; };
  }, [workspaceId, canReadClaims]);
  const base = `/workspace/${workspaceId}/public-trust-layer`;
  const items = [
    { gate: profile, key: "profile", href: `${base}/fund-institution-strategy-profile`, title: "Fund / Institution & Strategy Profile", description: "View institution, fund and strategy profile subjects and eligible profile information.", status: "Profile workspace", Icon: Building2 },
    { gate: claims, key: "claims", href: `${base}/public-claims-verification-records`, title: "Public Claims & Verification Records", description: "Browse eligible canonical claim records and their exact verification context.", status: "Canonical claim records", Icon: FileCheck2 },
    { gate: evidence, key: "evidence", href: `${base}/evidence-transparency-provenance`, title: "Evidence Transparency & Provenance", description: "Inspect permitted evidence origin, coverage, lineage, integrity references and limitations.", status: "Permitted provenance", Icon: Network },
    { gate: trust, key: "trust", href: `${base}/trust-intelligence-disclosure`, title: "Trust Intelligence Disclosure", description: "View approved canonical assessment states and permitted disclosure history.", status: "Approved TI disclosure", Icon: ShieldCheck },
    { gate: profile, key: "history", href: `${base}/historical-profile-intelligence`, title: "Historical Profile Intelligence", description: "Inspect claim-scoped historical market context, canonical capital and drawdown series.", status: "Profile history", Icon: Clock3 },
    { gate: reports, key: "handoffs", href: `${base}/investigation-disclosure-handoffs`, title: "Investigation Disclosure Handoffs", description: "Review accepted IIS disclosure handoffs and integrity-verified redacted report previews.", status: "IIS handoff review", Icon: ShieldAlert },
    { gate: reports, key: "reports", href: `${base}/institutional-reports-certificates-evidence-packages`, title: "Institutional Reports, Certificates & Evidence Packages", description: "Inspect existing internal artifacts and governed report outputs.", status: "Reports and artifacts", Icon: FileText },
    { gate: governance, key: "governance", href: `${base}/publication-sharing-disclosure-governance`, title: "Publication, Sharing & Disclosure Governance", description: "Review publication eligibility, approvals, audience, purpose, recipient grants and lifecycle history.", status: "Publication governance", Icon: GitBranch },
  ];
  if (states.some((item) => item.state === "loading")) {
    return (
      <div
        role="status"
        aria-live="polite"
        aria-busy="true"
        className="mx-auto w-full max-w-[1440px] space-y-6 p-4 md:p-6"
      >
        <span className="sr-only">Verifying Public Trust Layer section access</span>
        <div className="animate-pulse rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="h-3 w-48 rounded bg-slate-200" />
          <div className="mt-4 h-7 w-64 max-w-full rounded bg-slate-200" />
          <div className="mt-3 h-3 w-full max-w-4xl rounded bg-slate-100" />
          <div className="mt-2 h-3 w-3/4 max-w-3xl rounded bg-slate-100" />
          <div className="mt-5 h-12 rounded-xl bg-slate-100" />
        </div>
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 8 }, (_, index) => (
            <div key={index} className="animate-pulse rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex items-center justify-between gap-3">
                <div className="h-10 w-10 rounded-xl bg-slate-100" />
                <div className="h-3 w-28 rounded bg-slate-100" />
              </div>
              <div className="mt-4 h-4 w-3/4 rounded bg-slate-200" />
              <div className="mt-3 h-3 w-full rounded bg-slate-100" />
              <div className="mt-2 h-3 w-5/6 rounded bg-slate-100" />
            </div>
          ))}
        </div>
      </div>
    );
  }
  if (states.some((item) => item.state === "error")) {
    return <div className="mx-auto max-w-4xl p-8"><section className="rounded-2xl border border-amber-200 bg-white p-6"><h1 className="text-lg font-semibold text-slate-950">Access verification unavailable</h1><p className="mt-2 text-sm text-slate-600">TTL could not verify Public Trust Layer section access. No protected section has been displayed.</p></section></div>;
  }
  const visible = items.filter((item) => item.gate.state === "disabled" || isPageAccessGranted(item.gate.decision));
  return (
    <div className="mx-auto w-full max-w-[1440px] space-y-6 p-4 md:p-6">
      <header className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500"><Sparkles className="h-4 w-4" /> External presentation and disclosure</div>
        <h1 className="mt-2 text-2xl font-semibold tracking-[-0.035em] text-slate-950">Public Trust Layer</h1>
        <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">Prepare controlled external representations of governed institutional information. Canonical evidence, claims, verification, assessments and investigations remain owned by their respective TTL domains.</p>
        <div className="mt-4 flex items-start gap-2 rounded-xl border border-blue-200 bg-blue-50/70 px-3 py-3 text-xs leading-5 text-blue-950"><ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" /><p>Each section is independently gated. A page-access grant controls visibility only; operation, actor, audience, purpose, evidence-rights and artifact controls remain separate.</p></div>
      </header>
      {canReadClaims ? (
        <section className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
            <div>
              <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-blue-700"><Activity className="h-4 w-4" /> PTL Overview · Claim intelligence</div>
              <h2 className="mt-1 text-lg font-semibold text-slate-950">Workspace claim portfolio</h2>
              <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-600">A workspace-wide view of canonical claim versions already marked LOCKED and PUBLIC in Claim Operations. These figures are not institution-specific and do not establish PTL publication or external access.</p>
            </div>
            <Link href={`${base}/public-claims-verification-records`} className="inline-flex items-center justify-center gap-2 rounded-lg bg-slate-950 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800">Open claim records <FileCheck2 className="h-3.5 w-3.5" /></Link>
          </div>
          {claimSummaryLoading ? (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{Array.from({ length: 4 }, (_, index) => <div key={index} className="h-20 animate-pulse rounded-xl bg-slate-100" />)}</div>
          ) : claimSummaryError ? (
            <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-3 text-xs text-amber-900">Claim portfolio summary is currently unavailable. No claim totals or CEI counts have been inferred.</div>
          ) : claimSummary ? (
            <>
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                {[
                  { label: "LOCKED / PUBLIC claim versions", value: claimSummary.eligible_claim_version_count, detail: "Workspace-wide eligible versions" },
                  { label: "Current hash-matched snapshots", value: claimSummary.current_hash_matched_snapshot_count, detail: "Exact current immutable snapshots" },
                  { label: "Current CEI projections", value: claimSummary.current_cei_projection_count, detail: "Supported exact-version CEI materializations" },
                  { label: "Represented pillars", value: `${claimSummary.represented_pillar_count} / 12`, detail: "Canonical claim classification" },
                ].map((metric) => (
                  <article key={metric.label} className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
                    <div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">{metric.label}</div>
                    <div className="mt-2 text-2xl font-semibold tabular-nums text-slate-950">{metric.value}</div>
                    <div className="mt-1 text-[10px] text-slate-500">{metric.detail}</div>
                  </article>
                ))}
              </div>
              <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                {claimSummary.pillars.map((pillar) => (
                  <div key={pillar.pillar_number} className={`rounded-xl border p-3 ${pillar.role === "CROSS_PILLAR_SYNTHESIS" ? "border-violet-200 bg-violet-50/60" : "border-slate-200 bg-white"}`}>
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0"><div className="text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">P{String(pillar.pillar_number).padStart(2, "0")}</div><div className="mt-1 text-xs font-semibold text-slate-900">{pillar.title}</div></div>
                      <span className="shrink-0 rounded-full bg-slate-100 px-2 py-1 text-[9px] font-semibold text-slate-600">{pillar.eligible_claim_version_count} claims</span>
                    </div>
                    <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-slate-500"><span>{pillar.current_hash_matched_snapshot_count} current snapshots</span><span>{pillar.current_cei_projection_count} CEI materializations</span></div>
                    {pillar.role === "CROSS_PILLAR_SYNTHESIS" ? <div className="mt-2 text-[9px] font-semibold uppercase tracking-wide text-violet-800">P12 · Canonical cross-pillar synthesis</div> : null}
                  </div>
                ))}
              </div>
              <div className="rounded-lg border border-blue-100 bg-blue-50/60 px-3 py-2.5 text-[10px] leading-5 text-blue-950">{claimSummary.notice} CEI availability is not a sufficiency score, TVS outcome or Trust Intelligence rating. Full claim-specific CEI inspection is available in Public Claims &amp; Verification Records to authorized internal users.</div>
            </>
          ) : (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">No workspace claim portfolio summary was returned.</div>
          )}
        </section>
      ) : null}
      <PtlSelfApprovalRequestCard workspaceId={workspaceId} />
      {visible.length ? <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{visible.map(({ href, title, description, status, Icon, key }) => (
        <Link key={key} href={href} className="block h-full rounded-2xl border border-slate-300 bg-white p-5 shadow-sm transition hover:border-slate-500 hover:shadow-md focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-800">
          <div className="flex items-start justify-between gap-3"><div className="rounded-xl bg-slate-100 p-2 text-slate-800"><Icon className="h-5 w-5" /></div><span className="text-[10px] font-bold uppercase tracking-[0.13em] text-slate-500">{status}</span></div>
          <h2 className="mt-4 text-sm font-semibold text-slate-950">{title}</h2><p className="mt-2 text-xs leading-5 text-slate-600">{description}</p>
        </Link>
      ))}</section> : <section className="rounded-2xl border border-slate-200 bg-white p-8 text-sm text-slate-600">No Public Trust Layer sections are currently available to this workspace.</section>}
    </div>
  );
}
