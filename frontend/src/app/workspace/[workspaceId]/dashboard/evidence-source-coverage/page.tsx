import { notFound } from "next/navigation";
import EvidenceSourceCoverageClient from "@/components/dashboard-v2/EvidenceSourceCoverageClient";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

type PageProps = {
  params: Promise<{ workspaceId: string }>;
};

export default async function EvidenceSourceCoveragePage({ params }: PageProps) {
  const { workspaceId: rawWorkspaceId } = await params;
  const workspaceId = Number(rawWorkspaceId);

  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
    notFound();
  }

  return (
    <EntitlementPageGate
      entitlementKey="feature.dashboard.analytics.core"
      featureLabel="Evidence and Source Coverage"
    >
      <EvidenceSourceCoverageClient workspaceId={workspaceId} />
    </EntitlementPageGate>
  );
}
