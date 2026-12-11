import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

/**
 * Commercial page-access boundary for the Dashboard domain.
 * Authorization V2 domain/read access remains independently enforced by the
 * protected dashboard APIs. This gate only enforces the workspace plan grant.
 */
export default function WorkspaceDashboardEntitlementLayout({
  children,
}: {
  children: ReactNode;
}) {
  return (
    <EntitlementPageGate
      entitlementKey="feature.dashboard.access"
      featureLabel="Workspace Dashboard"
    >
      {children}
    </EntitlementPageGate>
  );
}
