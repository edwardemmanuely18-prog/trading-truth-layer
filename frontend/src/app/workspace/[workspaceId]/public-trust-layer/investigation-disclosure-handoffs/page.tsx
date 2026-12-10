import Navbar from "@/components/Navbar";
import InvestigationDisclosureHandoffsWorkspace from "@/components/public-trust-layer/InvestigationDisclosureHandoffsWorkspace";

import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
export default async function InvestigationDisclosureHandoffsPage({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId } = await params;
  return (
    <EntitlementPageGate entitlementKey="feature.public_trust.page.institutional_reports_certificates_evidence_packages.access" featureLabel="Public Trust Layer">
    <div className="min-h-screen bg-slate-50">
      <Navbar workspaceId={Number(workspaceId)} />
      <InvestigationDisclosureHandoffsWorkspace workspaceId={Number(workspaceId)} />
    </div>
    </EntitlementPageGate>
  );
}
