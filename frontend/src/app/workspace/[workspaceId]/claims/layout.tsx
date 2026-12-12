import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function WorkspaceClaimsLayout({ children }: { children: ReactNode }) {
  return (
    <EntitlementPageGate
      entitlementKey="feature.claim_operations.page.overview.access"
      featureLabel="Claims and verification records"
    >
      {children}
    </EntitlementPageGate>
  );
}
