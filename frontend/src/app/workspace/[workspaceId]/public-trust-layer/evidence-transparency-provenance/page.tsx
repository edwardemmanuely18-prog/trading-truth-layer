import EvidenceTransparencyProvenanceWorkspace from "@/components/public-trust-layer/EvidenceTransparencyProvenanceWorkspace";

import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
export default async function EvidenceTransparencyProvenancePage({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId } = await params;
  return <EntitlementPageGate entitlementKey="feature.public_trust.page.evidence_transparency_provenance.access" featureLabel="Public Trust Layer"><EvidenceTransparencyProvenanceWorkspace workspaceId={Number(workspaceId)} /></EntitlementPageGate>;
}
