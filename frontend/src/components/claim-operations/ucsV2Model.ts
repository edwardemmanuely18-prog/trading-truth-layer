import type { UCSClaimType as ApiUCSClaimType } from "../../lib/api";

export type UcsClaimType = Exclude<
  ApiUCSClaimType,
  "OPERATIONAL" | "NETWORK"
>;

export type ClaimLayer =
  | "I — Foundational Trust"
  | "II — Operational Trust"
  | "III — Verification Trust"
  | "IV — Market Trust";

export type ClaimProfile = {
  type: UcsClaimType;
  label: string;
  pillarNumber: number;
  layer: ClaimLayer;
  institutionalQuestion: string;
  purpose: string;
  representativeOutputs: readonly string[];
  primaryEvidenceOwners: readonly string[];
  downstreamConsumers: readonly string[];
};

export const CLAIM_PROFILES: readonly ClaimProfile[] = [
  {
    type: "IDENTITY",
    label: "Identity",
    pillarNumber: 1,
    layer: "I — Foundational Trust",
    institutionalQuestion: "Does the available evidence establish the subject's identity, relevant account ownership, provider relationship, and authority within the defined scope and period?",
    purpose:
      "Establish the identity of the trading participant.",
    representativeOutputs: [
      "Identity Verified",
      "Organization Verified",
      "Broker Account Verified",
      "Ownership Verified",
      "Provider Identity Verified",
    ],
    primaryEvidenceOwners: [
      "Desktop Trading Engine",
      "Gateway Engine",
      "Financial Engine",
    ],
    downstreamConsumers: [
      "Claims",
      "Trust Intelligence",
      "Investigation Center",
      "Public Trust",
    ],
  },
  {
    type: "INFRASTRUCTURE",
    label: "Infrastructure",
    pillarNumber: 2,
    layer: "I — Foundational Trust",
    institutionalQuestion: "Does evidence establish that the declared trading environment, connectivity, configuration, and operating controls performed as required throughout the defined scope and period?",
    purpose:
      "Establish trust in the operating environment.",
    representativeOutputs: [
      "Desktop Environment Verified",
      "Gateway Connectivity Verified",
      "Trading Environment Verified",
      "Platform Integrity Verified",
      "Authentication Verified",
      "Provider Synchronization Verified",
    ],
    primaryEvidenceOwners: [
      "Desktop Trading Engine",
      "Gateway Engine",
    ],
    downstreamConsumers: [
      "Claims",
      "Trust Intelligence",
      "Investigation Center",
      "Public Trust",
    ],
  },
  {
    type: "FINANCIAL",
    label: "Financial",
    pillarNumber: 3,
    layer: "I — Foundational Trust",
    institutionalQuestion: "Do authoritative records substantiate the reported financial position, funding, cash flows, valuations, and settlements for the declared subject and period?",
    purpose:
      "Establish financial legitimacy.",
    representativeOutputs: [
      "Capital Verified",
      "Funding Verified",
      "Settlement Verified",
      "Custody Verified",
      "Cash Flow Verified",
      "Collateral Verified",
      "Payment Verification",
    ],
    primaryEvidenceOwners: ["Financial Engine"],
    downstreamConsumers: [
      "Claims",
      "Trust Intelligence",
      "Investigation Center",
      "Public Trust",
    ],
  },
  {
    type: "TRADING",
    label: "Trading",
    pillarNumber: 4,
    layer: "II — Operational Trust",
    institutionalQuestion: "Do source records establish that reported trading activity and derived performance correspond to the specified account, strategy, instruments, and period under the declared calculation methodology?",
    purpose: "Measure trading operations.",
    representativeOutputs: [
      "Trading Performance",
      "Execution Quality",
      "Position Management",
      "Portfolio Performance",
      "Trade History",
      "Strategy Statistics",
    ],
    primaryEvidenceOwners: [
      "Desktop Trading Engine",
      "Gateway Engine",
    ],
    downstreamConsumers: [
      "Claims",
      "Trust Intelligence",
      "Investigation Center",
      "Reports",
      "Public Trust",
    ],
  },
  {
    type: "RISK",
    label: "Risk",
    pillarNumber: 5,
    layer: "II — Operational Trust",
    institutionalQuestion: "Does available exposure and activity evidence establish whether the specified risk limits and controls were met during the claim period?",
    purpose:
      "Measure institutional risk discipline.",
    representativeOutputs: [
      "Risk Management",
      "Drawdown Control",
      "Exposure Control",
      "Position Sizing",
      "Margin Discipline",
      "Leverage Management",
      "Concentration Risk",
    ],
    primaryEvidenceOwners: [
      "Desktop Trading Engine",
      "Gateway Engine",
      "Financial Engine",
    ],
    downstreamConsumers: [
      "Claims",
      "Trust Intelligence",
      "Investigation Center",
      "Reports",
      "Public Trust",
    ],
  },
  {
    type: "GOVERNANCE",
    label: "Governance",
    pillarNumber: 6,
    layer: "II — Operational Trust",
    institutionalQuestion: "Do records establish that the required governance authority, approvals, oversight decisions, and follow-up actions operated within the defined scope and period?",
    purpose:
      "Measure operational governance.",
    representativeOutputs: [
      "Governance Framework",
      "Policy Compliance",
      "Operational Governance",
      "Decision Governance",
      "Workflow Governance",
      "Control Framework",
    ],
    primaryEvidenceOwners: ["Cross-domain evidence"],
    downstreamConsumers: [
      "Claims",
      "Trust Intelligence",
      "Investigation Center",
      "Public Trust",
    ],
  },
  {
    type: "DUE_DILIGENCE",
    label: "Due Diligence",
    pillarNumber: 7,
    layer: "III — Verification Trust",
    institutionalQuestion: "Are the manager's material representations supported by relevant primary evidence, independent corroboration, and traceable responses within the defined diligence scope?",
    purpose:
      "Establish institutional review readiness.",
    representativeOutputs: [
      "Due Diligence Ready",
      "Allocator Ready",
      "Institutional Review Ready",
      "Investment Committee Ready",
      "Operational Review Ready",
    ],
    primaryEvidenceOwners: [
      "Almost every lower claim",
    ],
    downstreamConsumers: [
      "Allocators",
      "Auditors",
      "Investment Committees",
      "Trust Intelligence",
      "Investigation Center",
      "Public Trust",
    ],
  },
  {
    type: "TRANSPARENCY",
    label: "Transparency",
    pillarNumber: 8,
    layer: "III — Verification Trust",
    institutionalQuestion: "Do records establish that material activity, performance, risk, and governance information was disclosed with appropriate completeness, consistency, timeliness, and traceability?",
    purpose:
      "Establish evidence visibility.",
    representativeOutputs: [
      "Evidence Transparency",
      "Disclosure Completeness",
      "Traceability",
      "Audit Trail",
      "Evidence Availability",
    ],
    primaryEvidenceOwners: ["Canonical Evidence"],
    downstreamConsumers: [
      "Claims",
      "Trust Intelligence",
      "Investigation Center",
      "Public Trust",
    ],
  },
  {
    type: "INTEGRITY",
    label: "Integrity",
    pillarNumber: 9,
    layer: "III — Verification Trust",
    institutionalQuestion: "Do provenance, integrity, transformation, and audit records support the authenticity, completeness, and traceability of evidence used to support the claim?",
    purpose:
      "Establish evidence authenticity.",
    representativeOutputs: [
      "Evidence Integrity",
      "Provenance Verified",
      "Manipulation Detection",
      "Data Consistency",
      "Evidence Authenticity",
    ],
    primaryEvidenceOwners: [
      "Verification Engine",
      "Evidence Graph",
    ],
    downstreamConsumers: [
      "Claims",
      "Trust Intelligence",
      "Investigation Center",
      "Public Trust",
    ],
  },
  {
    type: "COMPLIANCE",
    label: "Compliance",
    pillarNumber: 10,
    layer: "IV — Market Trust",
    institutionalQuestion: "Does available evidence support that specified obligations and controls were met within the applicable jurisdiction, entity scope, and period, and what remains unverified?",
    purpose:
      "Establish regulatory trust.",
    representativeOutputs: [
      "AML",
      "KYC",
      "Regulatory Compliance",
      "Licensing",
      "Jurisdiction Verification",
    ],
    primaryEvidenceOwners: [
      "Canonical evidence and authority records",
    ],
    downstreamConsumers: [
      "Trust Intelligence",
      "Investigation Center",
      "Public Trust",
    ],
  },
  {
    type: "REPUTATION",
    label: "Reputation",
    pillarNumber: 11,
    layer: "IV — Market Trust",
    institutionalQuestion: "What reliable and corroborated evidence establishes the subject's relevant reputation, disciplinary history, and institutional references, distinguishing allegations from established outcomes?",
    purpose:
      "Establish market confidence.",
    representativeOutputs: [
      "Independent Reviews",
      "Institutional References",
      "Counterparty Reputation",
      "Professional Reputation",
      "External Validation",
    ],
    primaryEvidenceOwners: [
      "Review / reference evidence",
    ],
    downstreamConsumers: [
      "Trust Intelligence",
      "Investigation Center",
      "Public Trust",
    ],
  },
  {
    type: "TRUST_INTELLIGENCE",
    label: "Trust Intelligence",
    pillarNumber: 12,
    layer: "IV — Market Trust",
    institutionalQuestion: "What level and scope of reliance are justified by the current lower-pillar findings, evidence sufficiency, contradictions, limitations, temporal state, and unresolved dependencies?",
    purpose:
      "Synthesize institutional trust across the lower pillars.",
    representativeOutputs: [
      "Institutional Trust Score",
      "Capital Allocation Readiness",
      "Trust Stability",
      "Trust Trend",
      "Confidence Rating",
      "Institutional Confidence Index",
    ],
    primaryEvidenceOwners: [
      "Allocators",
      "Auditors",
      "Brokers",
      "Prime Brokers",
      "Family Offices",
      "Investment Committees",
    ],
    downstreamConsumers: [
      "Identity",
      "Infrastructure",
      "Financial",
      "Trading",
      "Risk",
      "Governance",
      "Due Diligence",
      "Transparency",
      "Integrity",
      "Compliance",
      "Reputation",
    ],
  },
];

export const UCS_CHAPTERS = [
  ["1", "Claim Identity"],
  ["2", "Institutional Purpose"],
  ["3", "Evidence Provenance"],
  ["4", "Evidence Scope"],
  ["5", "Verification"],
  ["6", "Claim Findings"],
  ["7", "Trust Intelligence"],
  ["8", "Analytics"],
  ["9", "Governance"],
  ["10", "Relationships"],
  ["11", "Public Trust"],
  ["12", "Governance History"],
] as const;

export const UCS_REQUIREMENTS = [
  [
    "Claim Identity",
    "Name, type, domain, classification, ID, version, workspace, owner, issuer, creation, lifecycle and visibility.",
  ],
  [
    "Institutional Purpose",
    "Institutional question, purpose, business context, decision supported, trust pillar and consumers.",
  ],
  [
    "Evidence Provenance",
    "Evidence sources, synchronization, provider accounts, synchronization time, coverage, quality, missing evidence and confidence.",
  ],
  [
    "Evidence Scope",
    "Included/excluded evidence, reasons, coverage quality, time window, symbols, accounts, members, strategies, jurisdictions and currencies.",
  ],
  [
    "Verification",
    "Verification engines, rules, checks, confidence, exceptions, findings and verdict.",
  ],
  [
    "Claim Findings",
    "Institutional verdict, key findings, strengths, weaknesses, observed risks, observed controls, confidence and recommendations.",
  ],
  [
    "Trust Intelligence",
    "Integrity, transparency, governance, reliability, risk discipline, evidence quality, behaviour and contribution context.",
  ],
  [
    "Analytics",
    "Equity curve, metrics, timeline, trade distribution, performance, exposure and PnL. Analytics are evidence supporting the claim rather than the claim itself.",
  ],
  [
    "Governance",
    "Lifecycle, version, claim graph, lineage, audit, network, exposure and publication.",
  ],
  [
    "Relationships",
    "Supports, consumed by, depends on, related claims, verification certificate and capital assessment.",
  ],
  [
    "Public Trust",
    "Public URL, verification URL, QR, disclosure, redactions, public summary and institutional summary.",
  ],
  [
    "Governance History",
    "Audit timeline, disputes, reviews, challenges and approvals.",
  ],
] as const;

export const EVIDENCE_STATES = [
  "READY_FOR_VERIFICATION",
  "CONTEXT_INCOMPLETE",
  "UNAVAILABLE",
  "INSUFFICIENT",
  "INCONCLUSIVE",
  "UNRECONCILED",
  "CONFLICTED",
  "NOT_OBSERVED",
] as const;