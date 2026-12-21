export type PTLPillarNumber = 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12;
export type PTLPillarLayer =
  | "LAYER_I_FOUNDATIONAL"
  | "LAYER_II_OPERATIONAL"
  | "LAYER_III_VERIFICATION"
  | "LAYER_IV_MARKET";

export type PTLPillarDefinition = {
  pillar_number: PTLPillarNumber;
  pillar_key: string;
  slug: string;
  title: string;
  layer: PTLPillarLayer;
  purpose: string;
  canonical_examples: readonly string[];
  analytics_owners: readonly string[];
  role: "DOMAIN_PILLAR" | "CROSS_PILLAR_SYNTHESIS";
  synthesizes_pillars: readonly number[];
};

export type PTLPillarProfileSectionId =
  | "overview"
  | "analytics"
  | "events-timeline"
  | "evidence-market-dependencies"
  | "investigations"
  | "claim-governance";

export type PTLPillarProfileSection = {
  id: PTLPillarProfileSectionId;
  number: string;
  title: string;
  description: string;
  authority: string;
  integration: "AVAILABLE" | "P03_INTEGRATION";
};

export const PTL_PILLAR_PROFILES: readonly PTLPillarDefinition[] = [
  {
    pillar_number: 1,
    pillar_key: "IDENTITY",
    slug: "identity",
    title: "Identity",
    layer: "LAYER_I_FOUNDATIONAL",
    purpose: "Establish the identity of the trading participant.",
    canonical_examples: ["Identity Verified", "Organization Verified", "Broker Account Verified", "Ownership Verified", "Provider Identity Verified"],
    analytics_owners: ["DAS"],
    role: "DOMAIN_PILLAR",
    synthesizes_pillars: [],
  },
  {
    pillar_number: 2,
    pillar_key: "INFRASTRUCTURE",
    slug: "infrastructure",
    title: "Infrastructure",
    layer: "LAYER_I_FOUNDATIONAL",
    purpose: "Establish trust in the operating environment.",
    canonical_examples: ["Desktop Environment Verified", "Gateway Connectivity Verified", "Trading Environment Verified", "Platform Integrity Verified", "Authentication Verified", "Provider Synchronization Verified"],
    analytics_owners: ["DAS"],
    role: "DOMAIN_PILLAR",
    synthesizes_pillars: [],
  },
  {
    pillar_number: 3,
    pillar_key: "FINANCIAL",
    slug: "financial",
    title: "Financial",
    layer: "LAYER_I_FOUNDATIONAL",
    purpose: "Establish financial legitimacy.",
    canonical_examples: ["Capital Verified", "Funding Verified", "Settlement Verified", "Custody Verified", "Cash Flow Verified", "Collateral Verified", "Payment Verification"],
    analytics_owners: ["DAS"],
    role: "DOMAIN_PILLAR",
    synthesizes_pillars: [],
  },
  {
    pillar_number: 4,
    pillar_key: "TRADING",
    slug: "trading",
    title: "Trading",
    layer: "LAYER_II_OPERATIONAL",
    purpose: "Measure trading operations.",
    canonical_examples: ["Trading Performance", "Execution Quality", "Position Management", "Portfolio Performance", "Trade History", "Strategy Statistics"],
    analytics_owners: ["TPS", "DAS"],
    role: "DOMAIN_PILLAR",
    synthesizes_pillars: [],
  },
  {
    pillar_number: 5,
    pillar_key: "RISK",
    slug: "risk",
    title: "Risk",
    layer: "LAYER_II_OPERATIONAL",
    purpose: "Measure institutional risk discipline.",
    canonical_examples: ["Risk Management", "Drawdown Control", "Exposure Control", "Position Sizing", "Margin Discipline", "Leverage Management", "Concentration Risk"],
    analytics_owners: ["TPS", "DAS"],
    role: "DOMAIN_PILLAR",
    synthesizes_pillars: [],
  },
  {
    pillar_number: 6,
    pillar_key: "GOVERNANCE",
    slug: "governance",
    title: "Governance",
    layer: "LAYER_II_OPERATIONAL",
    purpose: "Measure operational governance.",
    canonical_examples: ["Governance Framework", "Policy Compliance", "Operational Governance", "Decision Governance", "Workflow Governance", "Control Framework"],
    analytics_owners: ["DAS"],
    role: "DOMAIN_PILLAR",
    synthesizes_pillars: [],
  },
  {
    pillar_number: 7,
    pillar_key: "DUE_DILIGENCE",
    slug: "due-diligence",
    title: "Due Diligence",
    layer: "LAYER_III_VERIFICATION",
    purpose: "Establish institutional review readiness.",
    canonical_examples: ["Due Diligence Ready", "Allocator Ready", "Institutional Review Ready", "Investment Committee Ready", "Operational Review Ready"],
    analytics_owners: ["DAS"],
    role: "DOMAIN_PILLAR",
    synthesizes_pillars: [],
  },
  {
    pillar_number: 8,
    pillar_key: "TRANSPARENCY",
    slug: "transparency",
    title: "Transparency",
    layer: "LAYER_III_VERIFICATION",
    purpose: "Establish evidence visibility.",
    canonical_examples: ["Evidence Transparency", "Disclosure Completeness", "Traceability", "Audit Trail", "Evidence Availability"],
    analytics_owners: ["DAS"],
    role: "DOMAIN_PILLAR",
    synthesizes_pillars: [],
  },
  {
    pillar_number: 9,
    pillar_key: "INTEGRITY",
    slug: "integrity",
    title: "Integrity",
    layer: "LAYER_III_VERIFICATION",
    purpose: "Establish evidence authenticity.",
    canonical_examples: ["Evidence Integrity", "Provenance Verified", "Manipulation Detection", "Data Consistency", "Evidence Authenticity"],
    analytics_owners: ["DAS"],
    role: "DOMAIN_PILLAR",
    synthesizes_pillars: [],
  },
  {
    pillar_number: 10,
    pillar_key: "COMPLIANCE",
    slug: "compliance",
    title: "Compliance",
    layer: "LAYER_IV_MARKET",
    purpose: "Establish regulatory trust.",
    canonical_examples: ["Account & Identity Evidence", "Authentication & Access", "Broker / Provider Verification", "Operational Activity Monitoring", "Account Controls", "System Controls", "Compliance Evidence Completeness"],
    analytics_owners: ["DAS"],
    role: "DOMAIN_PILLAR",
    synthesizes_pillars: [],
  },
  {
    pillar_number: 11,
    pillar_key: "REPUTATION",
    slug: "reputation",
    title: "Reputation",
    layer: "LAYER_IV_MARKET",
    purpose: "Establish market confidence.",
    canonical_examples: ["Independent Reviews", "Institutional References", "Counterparty Reputation", "Professional Reputation", "External Validation"],
    analytics_owners: ["DAS"],
    role: "DOMAIN_PILLAR",
    synthesizes_pillars: [],
  },
  {
    pillar_number: 12,
    pillar_key: "TRUST_INTELLIGENCE",
    slug: "trust-intelligence",
    title: "Trust Intelligence",
    layer: "LAYER_IV_MARKET",
    purpose: "Synthesize institutional trust across the eleven lower pillars.",
    canonical_examples: ["Institutional Trust Score", "Capital Allocation Readiness", "Trust Stability", "Trust Trend", "Confidence Rating", "Institutional Confidence Index"],
    analytics_owners: ["TRUST_INTELLIGENCE"],
    role: "CROSS_PILLAR_SYNTHESIS",
    synthesizes_pillars: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
  },
] as const;

export const PTL_PILLAR_PROFILE_SECTIONS: readonly PTLPillarProfileSection[] = [
  {
    id: "overview",
    number: "01",
    title: "Overview",
    description: "Pillar purpose, canonical scope, subject-specific profile status and explicitly mapped claim coverage.",
    authority: "PTL subject projection and canonical Claim Operations pillar definition.",
    integration: "AVAILABLE",
  },
  {
    id: "analytics",
    number: "02",
    title: "Analytics",
    description: "Pillar-owned analytical observations, computed outputs, methodology, timeframe and limitations.",
    authority: "DAS; TPS for Trading and Risk; Trust Intelligence for P12 synthesis.",
    integration: "P03_INTEGRATION",
  },
  {
    id: "events-timeline",
    number: "03",
    title: "Events Timeline",
    description: "Chronological, source-attributed events and material changes relevant to this exact pillar and subject.",
    authority: "Canonical event ledgers and temporal projections owned by the relevant TTL domains.",
    integration: "P03_INTEGRATION",
  },
  {
    id: "evidence-market-dependencies",
    number: "04",
    title: "Evidence, Market & Dependencies",
    description: "Exact-version evidence references, applicable market context and governed cross-pillar dependencies.",
    authority: "Evidence Registry, Market Environment and Trust Intelligence dependency projections.",
    integration: "P03_INTEGRATION",
  },
  {
    id: "investigations",
    number: "05",
    title: "Investigations",
    description: "Authorized IIS cases, findings and investigative relationships explicitly associated with this pillar.",
    authority: "Institutional Investigation System (IIS), subject to case-level access purpose and authorization.",
    integration: "P03_INTEGRATION",
  },
  {
    id: "claim-governance",
    number: "06",
    title: "Claim Governance",
    description: "Canonical claims, versions, lifecycle, TVS verification, CEI projections and claim-governance lineage.",
    authority: "Claim Operations, TVS and CEI using exact subject and claim-version scope.",
    integration: "AVAILABLE",
  },
] as const;

export function getPTLPillarBySlug(slug: string): PTLPillarDefinition | null {
  return PTL_PILLAR_PROFILES.find((pillar) => pillar.slug === slug) ?? null;
}

export function getPTLPillarByNumber(number: number): PTLPillarDefinition | null {
  return PTL_PILLAR_PROFILES.find((pillar) => pillar.pillar_number === number) ?? null;
}

export function formatPTLPillarLayer(layer: PTLPillarLayer): string {
  switch (layer) {
    case "LAYER_I_FOUNDATIONAL": return "Layer I · Foundational";
    case "LAYER_II_OPERATIONAL": return "Layer II · Operational";
    case "LAYER_III_VERIFICATION": return "Layer III · Verification";
    case "LAYER_IV_MARKET": return "Layer IV · Market";
  }
}

export function getPTLPillarDirectoryHref(workspaceId: number, subjectId: string): string {
  return `/workspace/${workspaceId}/public-trust-layer/institutional-profile-access/${encodeURIComponent(subjectId)}/pillars`;
}

export function getPTLPillarProfileHref(workspaceId: number, subjectId: string, pillar: PTLPillarDefinition): string {
  return `${getPTLPillarDirectoryHref(workspaceId, subjectId)}/${pillar.slug}`;
}
