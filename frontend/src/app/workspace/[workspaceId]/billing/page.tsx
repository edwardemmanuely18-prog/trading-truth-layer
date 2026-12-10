"use client";

import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
import WorkspaceBillingConsole from "@/components/billing/WorkspaceBillingConsole";

export default function BillingPage() {
  return (
    <EntitlementPageGate
      entitlementKey="feature.administration.page.billings.access"
      featureLabel="Billing"
    >
      <WorkspaceBillingConsole />
    </EntitlementPageGate>
  );
}
