"use client";

import type { TrustIntelligenceSubdomainSlug } from "@/lib/api";
import TrustIntelligenceSubdomainSurface from "./TrustIntelligenceSubdomainSurface";

const INTERNAL_KEYS: Record<TrustIntelligenceSubdomainSlug, string> = {
  "cross-pillar-state": "TI-01",
  "institutional-state": "TI-02",
  "composition-drivers": "TI-03",
  "coverage-confidence-readiness": "TI-04",
  "stability-trend": "TI-05",
  "material-change": "TI-06",
  revalidation: "TI-07",
  "decision-context": "TI-08",
};

export default function TrustIntelligenceLegacyBridge({ slug, eliteAnalytics, analytics }: { slug: TrustIntelligenceSubdomainSlug; eliteAnalytics?: Record<string, unknown>; analytics?: Record<string, unknown> }) {
  const source = analytics ?? eliteAnalytics ?? {};
  const raw = source[INTERNAL_KEYS[slug]];
  const subdomain = raw && typeof raw === "object" && !Array.isArray(raw) ? raw as Record<string, unknown> : {};
  return <TrustIntelligenceSubdomainSurface slug={slug} payload={{ domain: "trust-intelligence", subdomain }} />;
}
