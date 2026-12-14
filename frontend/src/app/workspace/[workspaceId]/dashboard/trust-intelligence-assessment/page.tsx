import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
import TrustIntelligenceAssessmentClient from "@/components/dashboard-v2/TrustIntelligenceAssessmentClient";

export default function TrustIntelligenceAssessmentPage() {
  return (
    <EntitlementPageGate
      entitlementKey="feature.dashboard.analytics.core"
      featureLabel="Trust Intelligence & Assessment"
    >
      <TrustIntelligenceAssessmentClient />
    </EntitlementPageGate>
  );
}
