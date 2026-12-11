import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function ClaimOperationsLayout({ children }: { children: ReactNode }) {
  return (
    <EntitlementPageGate
      entitlementKey="feature.claim_operations.access"
      featureLabel="Claim Operations"
    >
      {children}
    </EntitlementPageGate>
  );
}
