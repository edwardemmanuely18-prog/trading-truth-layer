import type { TrustIntelligenceSubdomainSlug } from "@/lib/api";

export type TINavigationItem = {
  slug: TrustIntelligenceSubdomainSlug;
  label: string;
  shortLabel: string;
  description: string;
};

export const TI_NAVIGATION: readonly TINavigationItem[] = [
  {
    slug: "cross-pillar-state",
    label: "Cross-Pillar State",
    shortLabel: "Cross-Pillar State",
    description: "Canonical reconstruction of the governed state of all lower pillars.",
  },
  {
    slug: "institutional-state",
    label: "Institutional Trust State",
    shortLabel: "Institutional State",
    description: "Current institutional trust posture, basis, limitations and state identity.",
  },
  {
    slug: "composition-drivers",
    label: "Composition & Drivers",
    shortLabel: "Composition & Drivers",
    description: "State-based composition and the principal institutional drivers.",
  },
  {
    slug: "coverage-confidence-readiness",
    label: "Coverage, Confidence & Readiness",
    shortLabel: "Coverage & Readiness",
    description: "Availability, confidence and institutional readiness kept as distinct concepts.",
  },
  {
    slug: "stability-trend",
    label: "Stability & Trend",
    shortLabel: "Stability & Trend",
    description: "Current versus historical state, supported transitions and temporal context.",
  },
  {
    slug: "material-change",
    label: "Material Change & Trust Events",
    shortLabel: "Material Change",
    description: "Canonical observations of material change and affected institutional scope.",
  },
  {
    slug: "revalidation",
    label: "Revalidation",
    shortLabel: "Revalidation",
    description: "Temporal Trust revalidation requirements, triggers and minimum scope.",
  },
  {
    slug: "decision-context",
    label: "Decision Context",
    shortLabel: "Decision Context",
    description: "Diligence delta, institutional reliance context and explicit limitations.",
  },
];

export const TI_BASE_TITLE = "Trust Intelligence";
export const TI_BASE_DESCRIPTION =
  "Institutional synthesis of the governed and verified state of the lower trust pillars, with explicit provenance, temporal context and reliance boundaries.";
