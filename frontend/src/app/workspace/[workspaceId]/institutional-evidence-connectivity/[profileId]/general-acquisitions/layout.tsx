import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function AcquisitionEntitlementLayout({ children }: { children: ReactNode }) {
  return (
    <EntitlementPageGate entitlementKey="feature.evidence.acquisition.engine.iec" featureLabel="General Acquisition">
      {children}
    </EntitlementPageGate>
  );
}
