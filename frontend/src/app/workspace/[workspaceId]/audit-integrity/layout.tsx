import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function AuditIntegrityEntitlementLayout({ children }: { children: ReactNode }) {
  return (
    <EntitlementPageGate
      entitlementKey="feature.evidence.registry.page.audit_integrity.access"
      featureLabel="Audit & Integrity"
    >
      {children}
    </EntitlementPageGate>
  );
}
