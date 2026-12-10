"use client";

import type { TrustIntelligenceSubdomainSlug } from "@/lib/api";
import TrustIntelligenceLegacyBridge from "./TrustIntelligenceLegacyBridge";

export default function TrustIntelligenceTI05StabilityTrend({ payload, analytics, eliteAnalytics }: { payload?: Record<string, unknown>; analytics?: Record<string, unknown>; eliteAnalytics?: Record<string, unknown>; methodologyVersion?: unknown }) {
  const slug = "stability-trend" as TrustIntelligenceSubdomainSlug;
  if (payload) return <TrustIntelligenceLegacyBridge slug={slug} analytics={payload} />;
  return <TrustIntelligenceLegacyBridge slug={slug} analytics={analytics} eliteAnalytics={eliteAnalytics} />;
}
