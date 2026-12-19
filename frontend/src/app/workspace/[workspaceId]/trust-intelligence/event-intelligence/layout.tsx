import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function EventIntelligenceEntitlementLayout({
  children,
}: {
  children: ReactNode;
}) {
  return (
    <EntitlementPageGate
      entitlementKey="feature.trust_intelligence.advanced"
      featureLabel="Event Intelligence"
    >
      {children}
    </EntitlementPageGate>
  );
}
