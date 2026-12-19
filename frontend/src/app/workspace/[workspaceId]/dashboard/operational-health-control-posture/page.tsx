import { notFound } from "next/navigation";
import OperationalHealthControlPostureClient from "@/components/dashboard-v2/OperationalHealthControlPostureClient";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default async function OperationalHealthControlPosturePage({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId: workspaceIdParam } = await params;
  const workspaceId = Number(workspaceIdParam);

  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
    notFound();
  }

  return (
    <EntitlementPageGate
      entitlementKey="feature.dashboard.analytics.core"
      featureLabel="Operational Health and Control Posture"
    >
      <OperationalHealthControlPostureClient workspaceId={workspaceId} />
    </EntitlementPageGate>
  );
}
