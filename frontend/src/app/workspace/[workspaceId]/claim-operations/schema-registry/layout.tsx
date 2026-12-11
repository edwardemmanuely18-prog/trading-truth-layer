import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function ClaimOperationsSubpageLayout({ children }: { children: ReactNode }) {
  return (
    <EntitlementPageGate
      entitlementKey="feature.claim_operations.page.schema_registry.access"
      featureLabel="Schema Registry"
    >
      {children}
    </EntitlementPageGate>
  );
}
