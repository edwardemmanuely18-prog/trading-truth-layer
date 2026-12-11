import Navbar from "@/components/Navbar";
import HistoricalProfileIntelligenceWorkspace from "@/components/public-trust-layer/HistoricalProfileIntelligenceWorkspace";

import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
export default async function HistoricalProfileIntelligencePage({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId } = await params;
  return (
    <EntitlementPageGate entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access" featureLabel="Public Trust Layer">
    <div className="min-h-screen bg-slate-50">
      <Navbar workspaceId={Number(workspaceId)} />
      <HistoricalProfileIntelligenceWorkspace workspaceId={Number(workspaceId)} />
    </div>
    </EntitlementPageGate>
  );
}
