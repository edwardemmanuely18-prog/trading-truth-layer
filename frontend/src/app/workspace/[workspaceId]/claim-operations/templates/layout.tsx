import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function ClaimOperationsSubpageLayout({ children }: { children: ReactNode }) {
  return (
    <EntitlementPageGate
      entitlementKey="feature.claim_operations.page.templates.access"
      featureLabel="Claim Templates"
    >
      {children}
    </EntitlementPageGate>
  );
}
