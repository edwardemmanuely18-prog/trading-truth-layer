import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function AcquisitionEntitlementLayout({ children }: { children: ReactNode }) {
  return (
    <EntitlementPageGate entitlementKey="feature.evidence.acquisition.provider_connections.access" featureLabel="Provider Connections">
      {children}
    </EntitlementPageGate>
  );
}
