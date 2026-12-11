import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function SystemRecordsEntitlementLayout({ children }: { children: ReactNode }) {
  return (
    <EntitlementPageGate
      entitlementKey="feature.evidence.registry.page.system_records.access"
      featureLabel="System Records"
    >
      {children}
    </EntitlementPageGate>
  );
}
