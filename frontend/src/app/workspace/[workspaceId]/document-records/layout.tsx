import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function DocumentRecordsEntitlementLayout({ children }: { children: ReactNode }) {
  return (
    <EntitlementPageGate
      entitlementKey="feature.evidence.registry.page.document_records.access"
      featureLabel="Document Records"
    >
      {children}
    </EntitlementPageGate>
  );
}
