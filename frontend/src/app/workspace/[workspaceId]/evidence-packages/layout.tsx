import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function EvidencePackagesEntitlementLayout({ children }: { children: ReactNode }) {
  return (
    <EntitlementPageGate
      entitlementKey="feature.evidence.registry.page.evidence_package.access"
      featureLabel="Evidence Package"
    >
      {children}
    </EntitlementPageGate>
  );
}
