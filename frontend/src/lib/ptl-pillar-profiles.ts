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
  example_claim_question: string;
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
    example_claim_question: "Can the participant’s legal identity, beneficial ownership and linked trading accounts be established from current, authoritative records?",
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
    example_claim_question: "Did the declared trading environment, platform, connectivity and authentication controls operate as represented during the relevant period?",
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
    example_claim_question: "Can the stated capital, funding, custody, settlement and cash movements be reconciled to authoritative source records for the declared period?",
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
    example_claim_question: "Does the recorded trading activity support the stated performance, execution quality and strategy activity for the declared period and methodology?",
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
    example_claim_question: "Did the strategy remain within its declared limits for exposure, leverage, drawdown, position sizing and concentration during the reviewed period?",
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
    example_claim_question: "Were material decisions, delegated responsibilities, policy exceptions and operational controls recorded and followed as represented?",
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
    example_claim_question: "Is the current evidence package sufficiently complete, traceable and scoped to support institutional diligence and independent review?",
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
    example_claim_question: "Can an authorized reviewer trace each material institutional representation to appropriately disclosed evidence, source provenance and known limitations?",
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
    example_claim_question: "Are the records supporting the claim authentic, internally consistent, and traceable to their authoritative sources?",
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
    example_claim_question: "Do available records support that applicable regulatory obligations, access controls and compliance procedures were met for the declared entity and period, and what remains unverified?",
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
    example_claim_question: "Do relevant independent references, counterparty history and external reviews support the institution’s stated reputation and operating conduct?",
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
    example_claim_question: "Taken together, what do the current pillar assessments support about institutional trust, confidence, readiness and trajectory, and which limitations or changes could alter that assessment?",
    canonical_examples: ["Institutional Trust Score", "Capital Allocation Readiness", "Trust Stability", "Trust Trend", "Confidence Rating", "Institutional Confidence Index"],
    analytics_owners: ["TRUST_INTELLIGENCE"],
    role: "CROSS_PILLAR_SYNTHESIS",
    synthesizes_pillars: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
  },
] as const;


/**
 * Account has its own subject-specific 12-pillar catalogue. In particular,
 * Account P12 is Connectivity & Audit, not Institutional Trust Intelligence.
 * The six-section workspace remains shared navigation only.
 */
export const PTL_ACCOUNT_PILLAR_PROFILES: readonly PTLPillarDefinition[] = [
  { pillar_number: 1, pillar_key: "ACCOUNT_IDENTITY", slug: "account-identity", title: "Account Identity & Classification", layer: "LAYER_I_FOUNDATIONAL", purpose: "Examine canonical Account identity, provider reference, account type, currency, platform, Demo/Live environment and verified identity state.", example_claim_question: "Does the canonical Account identity reconcile to its current provider and platform observations?", canonical_examples: ["Canonical workspace Account identity", "Provider and platform classification", "Account type, base currency and environment", "Identity verification and masked provider reference"], analytics_owners: ["Institutional Source Topology"], role: "DOMAIN_PILLAR", synthesizes_pillars: [] },
  { pillar_number: 2, pillar_key: "ACCOUNT_OWNERSHIP", slug: "account-ownership", title: "Legal Ownership & Beneficial Holders", layer: "LAYER_I_FOUNDATIONAL", purpose: "Assess the legal account holder, beneficial owners, legal entity and ownership structure only where supported by authoritative evidence.", example_claim_question: "Who is the legal holder and beneficial owner of this Account, and which authoritative records establish that relationship?", canonical_examples: ["Legal account holder", "Beneficial ownership", "Legal entity and ownership chain", "Ownership evidence and unresolved conflicts"], analytics_owners: ["Evidence Registry"], role: "DOMAIN_PILLAR", synthesizes_pillars: [] },
  { pillar_number: 3, pillar_key: "ACCOUNT_PROVIDER", slug: "account-provider", title: "Provider, Broker & Custodian", layer: "LAYER_I_FOUNDATIONAL", purpose: "Examine the provider, broker, custodian, contractual service relationship and independently evidenced regulatory context.", example_claim_question: "Which provider, broker or custodian services this Account, and what evidence supports the represented role?", canonical_examples: ["Provider and broker identity", "Custodian and service relationships", "Provider role and regulatory evidence", "Connection ownership and provenance"], analytics_owners: ["Institutional Source Topology", "Evidence Registry"], role: "DOMAIN_PILLAR", synthesizes_pillars: [] },
  { pillar_number: 4, pillar_key: "ACCOUNT_CONFIGURATION", slug: "account-configuration", title: "Account Configuration & Permissions", layer: "LAYER_II_OPERATIONAL", purpose: "Assess account settings, authorized operations, access rights, supported instruments and restrictions.", example_claim_question: "Do the observed Account settings and permissions align with documented access and operating controls?", canonical_examples: ["Account configuration", "Access and permission model", "Supported instruments", "Operational restrictions and controls"], analytics_owners: ["Provider / Account Controls"], role: "DOMAIN_PILLAR", synthesizes_pillars: [] },
  { pillar_number: 5, pillar_key: "ACCOUNT_MANDATE", slug: "account-mandate", title: "Investment & Trading Mandate", layer: "LAYER_II_OPERATIONAL", purpose: "Examine the documented investment objectives, permitted activity, applicable mandate and operating restrictions.", example_claim_question: "What activity is this Account authorized to perform under its governing mandate?", canonical_examples: ["Investment objectives", "Trading mandate", "Permitted activities", "Mandate restrictions and approvals"], analytics_owners: ["Claim Operations", "Evidence Registry"], role: "DOMAIN_PILLAR", synthesizes_pillars: [] },
  { pillar_number: 6, pillar_key: "ACCOUNT_FUNDING", slug: "account-funding", title: "Funding, Balances & Valuation", layer: "LAYER_II_OPERATIONAL", purpose: "Assess deposits, withdrawals, cash balances, available funds, equity, valuation basis and observation timestamps.", example_claim_question: "Can Account funding, balances and valuations be traced to appropriately scoped canonical records?", canonical_examples: ["Funding and withdrawal records", "Cash and available balances", "Equity and valuation snapshots", "Currency and valuation timestamps"], analytics_owners: ["DAS", "TPS"], role: "DOMAIN_PILLAR", synthesizes_pillars: [] },
  { pillar_number: 7, pillar_key: "ACCOUNT_HOLDINGS", slug: "account-holdings", title: "Holdings & Portfolio Composition", layer: "LAYER_II_OPERATIONAL", purpose: "Examine positions, instruments, exposures, asset allocation and portfolio composition attributable to this Account.", example_claim_question: "Which positions and exposures are attributable to this canonical Account for the selected observation window?", canonical_examples: ["Open and historical positions", "Instrument and asset classifications", "Exposure and allocation", "Account-scoped portfolio composition"], analytics_owners: ["DAS", "TPS"], role: "DOMAIN_PILLAR", synthesizes_pillars: [] },
  { pillar_number: 8, pillar_key: "ACCOUNT_EXECUTION", slug: "account-execution", title: "Trading & Execution Integrity", layer: "LAYER_II_OPERATIONAL", purpose: "Assess orders, fills, execution records, transaction history, trade lifecycle and execution quality.", example_claim_question: "Are Account orders and fills complete, correctly sequenced and traceable to their source?", canonical_examples: ["Orders and executions", "Trade and transaction lifecycle", "Execution quality and slippage", "Provider event and trade-history provenance"], analytics_owners: ["TPS", "Event Intelligence"], role: "DOMAIN_PILLAR", synthesizes_pillars: [] },
  { pillar_number: 9, pillar_key: "ACCOUNT_RISK", slug: "account-risk", title: "Risk, Margin & Exposure", layer: "LAYER_III_VERIFICATION", purpose: "Examine leverage, margin, drawdown, concentration, liquidation exposure and applicable risk limits.", example_claim_question: "What margin, leverage, drawdown and concentration risks are evidenced for this Account?", canonical_examples: ["Leverage and margin", "Drawdown and recovery", "Concentration and exposure", "Liquidation risk and risk limits"], analytics_owners: ["TPS", "DAS"], role: "DOMAIN_PILLAR", synthesizes_pillars: [] },
  { pillar_number: 10, pillar_key: "ACCOUNT_ALLOCATION", slug: "account-allocation", title: "Fund & Strategy Allocation", layer: "LAYER_III_VERIFICATION", purpose: "Assess explicit, evidenced links to Funds and Strategies, including capital assignment, effective dates and attribution.", example_claim_question: "Which Funds or Strategies are explicitly linked to this Account, and what effective-dated evidence supports the allocation?", canonical_examples: ["Fund-to-Account allocation", "Strategy execution through Account", "Capital assignment and allocation percentages", "Effective dates and relationship evidence"], analytics_owners: ["PTL Relationships", "Evidence Registry"], role: "DOMAIN_PILLAR", synthesizes_pillars: [] },
  { pillar_number: 11, pillar_key: "ACCOUNT_AGREEMENTS", slug: "account-agreements", title: "Agreements, Fees & Disclosure", layer: "LAYER_IV_MARKET", purpose: "Examine account agreements, commissions, fees, applicable disclosures and documentary evidence.", example_claim_question: "Which agreements, fees and disclosures govern this Account, and when were they effective?", canonical_examples: ["Account agreements", "Commissions and fees", "Disclosures and restrictions", "Document provenance and validity"], analytics_owners: ["Evidence Registry", "Claim Operations"], role: "DOMAIN_PILLAR", synthesizes_pillars: [] },
  { pillar_number: 12, pillar_key: "ACCOUNT_CONNECTIVITY", slug: "account-connectivity", title: "Connectivity, Reconciliation & Audit", layer: "LAYER_IV_MARKET", purpose: "Assess provider connectivity, source bindings, synchronization, reconciliation and account audit history. This is a domain pillar, not Institutional Trust Intelligence synthesis.", example_claim_question: "Are provider connections, authoritative source bindings and account reconciliation states current and traceable?", canonical_examples: ["Provider connection health", "Active authoritative source bindings", "Synchronization and observation history", "BrokerAccount reconciliation and audit trail"], analytics_owners: ["Institutional Source Topology"], role: "DOMAIN_PILLAR", synthesizes_pillars: [] },
] as const;

export function getPTLPillarProfilesForSubject(subjectType: string): readonly PTLPillarDefinition[] {
  return String(subjectType).toUpperCase() === "ACCOUNT"
    ? PTL_ACCOUNT_PILLAR_PROFILES
    : PTL_PILLAR_PROFILES;
}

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
    integration: "AVAILABLE",
  },
  {
    id: "events-timeline",
    number: "03",
    title: "Events Timeline",
    description: "Chronological, source-attributed events and material changes relevant to this exact pillar and subject.",
    authority: "Canonical event ledgers and temporal projections owned by the relevant TTL domains.",
    integration: "AVAILABLE",
  },
  {
    id: "evidence-market-dependencies",
    number: "04",
    title: "Evidence, Market & Dependencies",
    description: "Exact-version evidence references, applicable market context and governed cross-pillar dependencies.",
    authority: "Evidence Registry, Market Environment and Trust Intelligence dependency projections.",
    integration: "AVAILABLE",
  },
  {
    id: "investigations",
    number: "05",
    title: "Investigations",
    description: "Authorized IIS cases, findings and investigative relationships explicitly associated with this pillar.",
    authority: "Institutional Investigation System (IIS), subject to case-level access purpose and authorization.",
    integration: "AVAILABLE",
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
  return PTL_PILLAR_PROFILES.find((pillar) => pillar.slug === slug)
    ?? PTL_ACCOUNT_PILLAR_PROFILES.find((pillar) => pillar.slug === slug)
    ?? null;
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
