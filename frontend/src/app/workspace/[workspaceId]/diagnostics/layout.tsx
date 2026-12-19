import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function AcquisitionDiagnosticsEntitlementLayout({ children }: { children: ReactNode }) {
  return (
    <EntitlementPageGate
      entitlementKey="feature.evidence.acquisition.diagnostics.read"
      featureLabel="Evidence Acquisition Diagnostics"
    >
      {children}
    </EntitlementPageGate>
  );
}
