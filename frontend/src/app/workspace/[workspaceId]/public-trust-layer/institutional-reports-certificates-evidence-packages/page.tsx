import Navbar from "@/components/Navbar";
import ReportsCertificatesEvidenceWorkspace from "@/components/public-trust-layer/ReportsCertificatesEvidenceWorkspace";

import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
export default async function PublicTrustLayerReportsPage({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId } = await params;
  const numericWorkspaceId = Number(workspaceId);
  return (
    <EntitlementPageGate entitlementKey="feature.public_trust.page.institutional_reports_certificates_evidence_packages.access" featureLabel="Public Trust Layer">
    <div className="min-h-screen bg-slate-50">
      <Navbar workspaceId={numericWorkspaceId} />
      <ReportsCertificatesEvidenceWorkspace workspaceId={numericWorkspaceId} />
    </div>
    </EntitlementPageGate>
  );
}
