"use client";

import Link from "next/link";
import { Building2, Clock3, FileCheck2, FileText, GitBranch, Network, ShieldAlert, ShieldCheck, Sparkles } from "lucide-react";
import { useWorkspacePageAccessV2 } from "@/hooks/useWorkspaceEntitlementsV2";
import { isPageAccessGranted } from "@/lib/billing-v2-contracts";
import PtlSelfApprovalRequestCard from "@/components/public-trust-layer/PtlSelfApprovalRequestCard";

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
