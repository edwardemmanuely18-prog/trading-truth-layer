"use client";

import type { ReactNode } from "react";
import { usePathname } from "next/navigation";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

type PageEntitlement = {
  key: string;
  label: string;
};

function resolveIISPageEntitlement(pathname: string): PageEntitlement | null {
  const marker = "/institutional-investigation-v2";
  const markerIndex = pathname.indexOf(marker);
  if (markerIndex < 0) return null;

  const relative = pathname.slice(markerIndex + marker.length).replace(/\/+$/, "") || "/";

  if (relative === "/") {
    return { key: "feature.iis.page.case_portfolio.access", label: "Investigation Case Portfolio" };
  }
  if (relative === "/intake") {
    // Intake has no separate page key in the approved catalogue. The parent
    // feature.iis.access gate applies; case.create is checked at the service
    // boundary only when triage actually creates a case.
    return null;
  }
  if (/^\/cases\/[^/]+$/.test(relative)) {
    return { key: "feature.iis.page.overview.access", label: "Investigation Case Overview" };
  }

  const pages: Array<[string, PageEntitlement]> = [
    ["/scope-plan", { key: "feature.iis.page.activity_scope.access", label: "Investigation Activity & Scope" }],
    ["/evidence-coordination", { key: "feature.iis.page.evidence_coordination.access", label: "Investigation Evidence Coordination" }],
    ["/investigative-analysis", { key: "feature.iis.page.investigative_analysis.access", label: "Investigative Analysis" }],
    ["/governance-access", { key: "feature.iis.page.governance_access.access", label: "Investigation Governance & Access" }],
    ["/temporal-reconstruction", { key: "feature.iis.page.temporal_reconstruction.access", label: "Temporal Reconstruction" }],
    ["/findings-conclusions", { key: "feature.iis.page.findings_conclusion.access", label: "Investigation Findings & Conclusions" }],
    ["/recommendations-actions", { key: "feature.iis.page.recommendation.access", label: "Investigation Recommendations & Actions" }],
  ];

  for (const [suffix, entitlement] of pages) {
    if (relative.endsWith(suffix)) return entitlement;
  }

  // Reporting & Closure has no separate page key in the Batch 1.3 catalogue.
  // Its operations are protected by the existing institutional_governance and
  // case.review operation keys at the API/service boundaries.
  return null;
}

export default function IISCommercialPageGate({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const entitlement = resolveIISPageEntitlement(pathname || "");

  if (!entitlement) return <>{children}</>;

  return (
    <EntitlementPageGate entitlementKey={entitlement.key} featureLabel={entitlement.label}>
      {children}
    </EntitlementPageGate>
  );
}
