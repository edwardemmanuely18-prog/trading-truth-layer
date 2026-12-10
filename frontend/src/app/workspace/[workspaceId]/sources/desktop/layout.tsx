import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function AcquisitionEntitlementLayout({ children }: { children: ReactNode }) {
  return (
    <EntitlementPageGate entitlementKey="feature.evidence.acquisition.engine.desktop_trading" featureLabel="Desktop Trading Sources">
      {children}
    </EntitlementPageGate>
  );
}
