import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function AccountRecordsEntitlementLayout({ children }: { children: ReactNode }) {
  return (
    <EntitlementPageGate
      entitlementKey="feature.evidence.registry.page.account_records.access"
      featureLabel="Account Records"
    >
      {children}
    </EntitlementPageGate>
  );
}
