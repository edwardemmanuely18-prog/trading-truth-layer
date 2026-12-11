import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function EvidenceExplorerEntitlementLayout({ children }: { children: ReactNode }) {
  return (
    <EntitlementPageGate
      entitlementKey="feature.evidence.registry.page.evidence_explorer.access"
      featureLabel="Evidence Explorer"
    >
      {children}
    </EntitlementPageGate>
  );
}
