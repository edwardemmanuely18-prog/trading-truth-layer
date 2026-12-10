import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

export default function TradingRecordsEntitlementLayout({ children }: { children: ReactNode }) {
  return (
    <EntitlementPageGate
      entitlementKey="feature.evidence.registry.page.trading_records.access"
      featureLabel="Trading Records"
    >
      {children}
    </EntitlementPageGate>
  );
}
