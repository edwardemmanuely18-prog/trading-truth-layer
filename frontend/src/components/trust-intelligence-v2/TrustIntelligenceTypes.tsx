import type {
  TrustIntelligenceDomainResponse,
  TrustIntelligenceSubdomainResponse,
  TrustIntelligenceSubdomainSlug,
  TrustIntelligencePillarProfile,
  TrustIntelligencePillarRelationship,
  TrustIntelligenceAnalyticalSignal,
  TrustIntelligenceVerificationContext,
} from "@/lib/api";

export type {
  TrustIntelligencePillarProfile,
  TrustIntelligencePillarRelationship,
  TrustIntelligenceAnalyticalSignal,
  TrustIntelligenceVerificationContext,
};

export type UnknownRecord = Record<string, unknown>;

export type TrustIntelligenceData =
  | TrustIntelligenceDomainResponse
  | TrustIntelligenceSubdomainResponse
  | UnknownRecord;

export type TrustIntelligencePageKind =
  | "overview"
  | TrustIntelligenceSubdomainSlug;

export type TrustIntelligenceRouteDefinition = {
  slug: TrustIntelligenceSubdomainSlug;
  label: string;
  shortLabel: string;
  description: string;
};

export const TRUST_INTELLIGENCE_ROUTES: readonly TrustIntelligenceRouteDefinition[] = [
  {
    slug: "cross-pillar-state",
    label: "Cross-Pillar State",
    shortLabel: "Cross-Pillar State",
    description:
      "Canonical reconstruction of the governed state of the eleven lower pillars.",
  },
  {
    slug: "institutional-state",
    label: "Institutional Trust State",
    shortLabel: "Institutional State",
    description:
      "Current institutional trust posture, basis, history and reliance boundaries.",
  },
  {
    slug: "composition-drivers",
    label: "Composition & Drivers",
    shortLabel: "Composition & Drivers",
    description:
      "State-based composition and the institutional factors explaining the current posture.",
  },
  {
    slug: "coverage-confidence-readiness",
    label: "Coverage, Confidence & Readiness",
    shortLabel: "Coverage & Readiness",
    description:
      "Evidence coverage, confidence and institutional readiness kept as distinct dimensions.",
  },
  {
    slug: "stability-trend",
    label: "Stability & Trend",
    shortLabel: "Stability & Trend",
    description:
      "Current and prior state, directional change, persistence and temporal pressure.",
  },
  {
    slug: "material-change",
    label: "Material Change & Trust Events",
    shortLabel: "Material Change",
    description:
      "Governed observations of material change and their institutional implications.",
  },
  {
    slug: "revalidation",
    label: "Revalidation",
    shortLabel: "Revalidation",
    description:
      "Temporal Trust revalidation state, triggers, affected scope and open requests.",
  },
  {
    slug: "decision-context",
    label: "Decision Context",
    shortLabel: "Decision Context",
    description:
      "Diligence delta, source dependencies, institutional reliance context and limitations.",
  },
];

export const TRUST_INTELLIGENCE_PAGE_TITLES: Record<
  TrustIntelligencePageKind,
  { title: string; description: string }
> = {
  overview: {
    title: "Institutional Trust",
    description:
      "Institutional synthesis of the governed and verified state of the lower trust pillars, with explicit provenance, temporal context and reliance boundaries.",
  },
  "cross-pillar-state": {
    title: "Cross-Pillar State",
    description:
      "A canonical view of the eleven lower pillars, preserving lifecycle, verification, freshness, dependency and limitation context without recalculating their underlying truth.",
  },
  "institutional-state": {
    title: "Institutional Trust State",
    description:
      "The canonical institutional trust posture for the current governed snapshot, with state identity, historical relationship, confidence, readiness, stability and trend.",
  },
  "composition-drivers": {
    title: "Composition & Drivers",
    description:
      "State-based composition and institutional drivers. No arbitrary pillar percentages or browser-derived trust weighting are introduced.",
  },
  "coverage-confidence-readiness": {
    title: "Coverage, Confidence & Readiness",
    description:
      "Three separate institutional dimensions: what is covered, how dependable the current basis is, and what reliance is presently supportable.",
  },
  "stability-trend": {
    title: "Stability & Trend",
    description:
      "Current versus prior institutional state, supported transition context, stability, trend and temporal pressure.",
  },
  "material-change": {
    title: "Material Change & Trust Events",
    description:
      "Canonical observations originating from the temporal trust substrate, including materiality and affected institutional scope.",
  },
  revalidation: {
    title: "Revalidation",
    description:
      "Temporal Trust-owned revalidation state, triggers, affected pillars, minimum scope and open requests.",
  },
  "decision-context": {
    title: "Decision Context",
    description:
      "Explainable institutional diligence context: what changed, what supports the current posture, what remains limited and what must be reconsidered.",
  },
};
