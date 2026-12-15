import { notFound } from "next/navigation";
import MarketEnvironmentContextClient from "@/components/dashboard-v2/MarketEnvironmentContextClient";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

type PageProps = {
  params: Promise<{ workspaceId: string }>;
};

export default async function MarketEnvironmentContextPage({ params }: PageProps) {
  const { workspaceId: rawWorkspaceId } = await params;
  const workspaceId = Number(rawWorkspaceId);
  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) notFound();
  return (
    <EntitlementPageGate
      entitlementKey="feature.dashboard.analytics.core"
      featureLabel="Market Environment Context"
    >
      <MarketEnvironmentContextClient workspaceId={workspaceId} />
    </EntitlementPageGate>
  );
}
