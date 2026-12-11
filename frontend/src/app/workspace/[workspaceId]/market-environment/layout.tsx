"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

type MarketEnvironmentPage = {
  entitlementKey: string;
  featureLabel: string;
};

const PAGE_ENTITLEMENTS: Record<string, MarketEnvironmentPage> = {
  overview: {
    entitlementKey: "feature.market_environment.page.overview.access",
    featureLabel: "Market Environment Overview",
  },
  sources: {
    entitlementKey: "feature.market_environment.page.sources.access",
    featureLabel: "Market Environment Sources",
  },
  connectors: {
    entitlementKey: "feature.market_environment.page.connectors.access",
    featureLabel: "Market Environment Connectors",
  },
  datasets: {
    entitlementKey: "feature.market_environment.page.datasets.access",
    featureLabel: "Market Environment Datasets",
  },
  series: {
    entitlementKey: "feature.market_environment.page.series.access",
    featureLabel: "Market Environment Series",
  },
  observations: {
    entitlementKey: "feature.market_environment.page.observation.access",
    featureLabel: "Market Environment Observations",
  },
  releases: {
    entitlementKey: "feature.market_environment.page.releases.access",
    featureLabel: "Market Environment Releases",
  },
  analytics: {
    entitlementKey: "feature.market_environment.page.analytics.access",
    featureLabel: "Market Environment Analytics",
  },
  states: {
    entitlementKey: "feature.market_environment.page.dimension_states.access",
    featureLabel: "Market Environment Dimension States",
  },
  acquisition: {
    entitlementKey: "feature.market_environment.page.acquisition.access",
    featureLabel: "Market Environment Acquisition",
  },
  "claim-context": {
    entitlementKey: "feature.market_environment.page.claim_context.access",
    featureLabel: "Market Environment Claim Context",
  },
  audit: {
    entitlementKey: "feature.market_environment.page.audit_events.access",
    featureLabel: "Market Environment Audit Events",
  },
};

export default function MarketEnvironmentEntitlementLayout({
  children,
}: {
  children: ReactNode;
}) {
  const pathname = usePathname();
  const marker = "/market-environment";
  const markerIndex = pathname.indexOf(marker);
  const suffix = markerIndex >= 0 ? pathname.slice(markerIndex + marker.length) : "";
  const section = suffix.split("/").filter(Boolean)[0] ?? "overview";
  const page = PAGE_ENTITLEMENTS[section] ?? PAGE_ENTITLEMENTS.overview;

  return (
    <EntitlementPageGate
      entitlementKey={page.entitlementKey}
      featureLabel={page.featureLabel}
    >
      {children}
    </EntitlementPageGate>
  );
}
