import Navbar from "@/components/Navbar";
import PublicationGovernanceWorkspace from "@/components/public-trust-layer/PublicationGovernanceWorkspace";

import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
export default async function PublicationSharingDisclosureGovernancePage({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId } = await params;
  const numericWorkspaceId = Number(workspaceId);

  return (
    <EntitlementPageGate entitlementKey="feature.public_trust.page.publication_sharing_disclosure_governance.access" featureLabel="Public Trust Layer">
    <div className="min-h-screen bg-slate-50">
      <Navbar workspaceId={numericWorkspaceId} />
      <main className="mx-auto w-full max-w-[1440px] space-y-6 p-4 md:p-6">
        <header className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
            <span className="h-2 w-2 rounded-full bg-slate-700" /> Publication authority and disclosure governance
          </div>
          <h1 className="mt-2 text-2xl font-semibold tracking-[-0.035em] text-slate-950">Publication, Sharing &amp; Disclosure Governance</h1>
          <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">
            One place to govern institutional identity publication, report-summary approval and recipient authorization. Each workflow uses its own exact disclosure record and independent approvals.
          </p>
          <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50/70 px-3 py-3 text-xs leading-5 text-amber-950">
            Profile publication, public report summaries and report-file access are separate permissions. Publishing a summary never grants access to the original PDF or an Evidence Bundle.
          </div>
        </header>
        <PublicationGovernanceWorkspace workspaceId={numericWorkspaceId} />
      </main>
    </div>
    </EntitlementPageGate>
  );
}
