import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function WorkspaceClaimsLayout({ children }: { children: ReactNode }) {
  return (
    <EntitlementPageGate
      entitlementKey="feature.claims.read"
      featureLabel="Claims and verification records"
    >
      {children}
    </EntitlementPageGate>
  );
}
