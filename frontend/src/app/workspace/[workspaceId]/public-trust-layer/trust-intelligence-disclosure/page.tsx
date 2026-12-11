import Navbar from "@/components/Navbar";
import TrustIntelligenceDisclosureWorkspace from "@/components/public-trust-layer/TrustIntelligenceDisclosureWorkspace";

import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
export default async function TrustIntelligenceDisclosurePage({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId } = await params;
  return (
    <EntitlementPageGate entitlementKey="feature.public_trust.page.trust_intelligence_disclosure.access" featureLabel="Public Trust Layer">
    <div className="min-h-screen bg-slate-50">
      <Navbar workspaceId={Number(workspaceId)} />
      <TrustIntelligenceDisclosureWorkspace workspaceId={Number(workspaceId)} />
    </div>
    </EntitlementPageGate>
  );
}
