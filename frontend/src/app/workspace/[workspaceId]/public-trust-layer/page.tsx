import Navbar from "@/components/Navbar";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
import PublicTrustLayerHomeContent from "@/components/public-trust-layer/PublicTrustLayerHomeContent";

export default async function PublicTrustLayerHomePage({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId } = await params;
  return (
    <EntitlementPageGate
      entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access"
      featureLabel="Public Trust Layer"
    >
      <div className="min-h-screen bg-slate-50">
        <Navbar workspaceId={Number(workspaceId)} />
        <PublicTrustLayerHomeContent workspaceId={Number(workspaceId)} />
      </div>
    </EntitlementPageGate>
  );
}
