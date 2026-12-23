export type GuidebookDomain = Readonly<{
  number: string;
  title: string;
  descriptor: string;
  description: string;
  route: string;
  /** Public reader route; absent while the domain guidebook is in preparation. */
  guidebookPath?: string;
  /** Public availability of the guidebook preview; independent from internal audit progress. */
  publicationState: "PUBLIC_PREVIEW" | "IN_PREPARATION";
  /** Internal product-audit state; never used as a public access gate. */
  auditState: "AWAITING_AUDIT";
}>;

/**
 * Canonical V2 institutional domains. The registry follows the implemented
 * workspace navigation and authorization catalogue.
 *
 * Dashboard is a cross-domain overview, not a ninth domain. TVS is a
 * verification system owned by Claim Operations. Engines, agents and shared
 * services remain documented under their actual owning domain.
 */
export const V2_DOMAIN_GUIDEBOOKS: readonly GuidebookDomain[] = [
  {
    number: "01",
    title: "Evidence Acquisition",
    descriptor: "External & internal data",
    description:
      "Source registration, provider connections, acquisition engines, institutional connectivity, adapter governance, agent-assisted acquisition and operational diagnostics.",
    route: "evidence-acquisition",
    guidebookPath: "/guidebooks/domains/evidence-acquisition",
    publicationState: "PUBLIC_PREVIEW",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "02",
    title: "Evidence Registry",
    descriptor: "Canonical records",
    description:
      "Find and review records received from approved sources, inspect source and collection details, and follow audit and assurance activity.",
    route: "evidence-explorer",
    guidebookPath: "/guidebooks/domains/evidence-registry",
    publicationState: "PUBLIC_PREVIEW",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "03",
    title: "Claim Operations",
    descriptor: "Build, verify & govern",
    description:
      "Define institutional claims, review their evidence and verification, record governance decisions, and manage the gated claim lifecycle.",
    route: "claim-operations",
    guidebookPath: "/guidebooks/domains/claim-operations",
    publicationState: "PUBLIC_PREVIEW",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "04",
    title: "Market Environment",
    descriptor: "Governed macro & market data",
    description:
      "Review market-data authority, provider configuration, datasets, observations and releases; run controlled acquisition and deterministic analytics; and preserve scoped market context for institutional claims.",
    route: "market-environment",
    guidebookPath: "/guidebooks/domains/market-environment",
    publicationState: "PUBLIC_PREVIEW",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "05",
    title: "Trust Intelligence",
    descriptor: "Institutional trust synthesis",
    description:
      "Understand the eleven lower trust pillars, institutional posture, coverage, confidence, readiness, temporal change, revalidation and decision context.",
    route: "trust-intelligence",
    guidebookPath: "/guidebooks/domains/trust-intelligence",
    publicationState: "PUBLIC_PREVIEW",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "06",
    title: "Investigation Centre",
    descriptor: "Institutional Investigation System (IIS)",
    description:
      "Understand governed intake, mandate and scope, case access, evidence coordination, temporal reconstruction, analysis, findings, corrective actions, reporting and closure.",
    route: "institutional-investigation-v2",
    guidebookPath: "/guidebooks/domains/investigation-centre",
    publicationState: "PUBLIC_PREVIEW",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "07",
    title: "Public Trust Layer",
    descriptor: "External representation & disclosure governance",
    description:
      "Understand public claim verification, bounded evidence transparency, Trust Intelligence disclosure, controlled profile publication, recipient authorization and report governance.",
    route: "public-trust-layer",
    guidebookPath: "/guidebooks/domains/public-trust-layer",
    publicationState: "PUBLIC_PREVIEW",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "08",
    title: "Administration",
    descriptor: "Workspace & access governance",
    description:
      "Understand workspace membership, invitations, nine-domain access, scoped assignments, access profiles, elevated permissions, institutional settings, data governance, lifecycle controls and IEAN.",
    route: "administration",
    guidebookPath: "/guidebooks/domains/administration",
    publicationState: "PUBLIC_PREVIEW",
    auditState: "AWAITING_AUDIT",
  },
] as const;

export const GUIDEBOOK_FAMILIES = [
  {
    id: "domains",
    label: "Domain guidebooks",
    title: "Understand each TTL domain",
    description:
      "Explain domain purpose, architecture, pages, systems, data ownership, operational controls, dependencies and verified procedures.",
  },
  {
    id: "workflows",
    label: "Institutional workflows",
    title: "Understand the institutional process",
    description:
      "Explain institutional problems, participating functions, evidence requirements, domain handoffs, decision gates, outputs and exceptions.",
  },
  {
    id: "roles",
    label: "Role-based guidebooks",
    title: "Understand professional responsibilities",
    description:
      "Explain the eight active system access profiles, their nine-domain base matrices, scoped member assignments, separate elevated permissions and operational handoffs. The former combined Reviewer / Approver profile remains documented only for historical assignment reconstruction.",
  },
] as const;
