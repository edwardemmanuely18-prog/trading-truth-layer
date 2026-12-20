export type GuidebookDomain = Readonly<{
  number: string;
  title: string;
  descriptor: string;
  description: string;
  route: string;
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
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "02",
    title: "Evidence Registry",
    descriptor: "Canonical records",
    description:
      "Canonical evidence records, source provenance, record classes, relationships, integrity controls, evidence packages and auditability.",
    route: "evidence-explorer",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "03",
    title: "Claim Operations",
    descriptor: "Build, verify & govern",
    description:
      "Canonical claim authoring, lifecycle, evidence review, claim-specific verification through the Trading Verification System (TVS), schema governance and templates.",
    route: "claim-operations",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "04",
    title: "Market Environment",
    descriptor: "Macro & market conditions",
    description:
      "Source authority, provider connectors, datasets, series, observations, releases, deterministic analytics, dimension states, acquisition and claim-scoped market context.",
    route: "market-environment",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "05",
    title: "Trust Intelligence",
    descriptor: "Institutional trust synthesis",
    description:
      "Governed institutional synthesis across lower-pillar states, confidence, readiness, stability, trend, temporal change, material events, revalidation and decision context.",
    route: "trust-intelligence",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "06",
    title: "Investigation Centre",
    descriptor: "Institutional Investigation System (IIS)",
    description:
      "Matter intake, triage, case authorization, authority and scope, case governance, evidence preservation, temporal reconstruction, analysis, findings, recommendations and closure.",
    route: "institutional-investigation-v2",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "07",
    title: "Public Trust Layer",
    descriptor: "External verification & reliance",
    description:
      "Institutional profiles, authorized public claims, evidence transparency, Trust Intelligence disclosure, reports, certificates, evidence packages and publication governance.",
    route: "public-trust-layer",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "08",
    title: "Administration",
    descriptor: "Workspace & access governance",
    description:
      "Membership, access profiles, scoped assignments, permission areas, elevated actions, external participants, billing and workspace settings.",
    route: "administration",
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
      "Map professional responsibilities to actual TTL membership, access profiles, page permissions, authorized operations and handoffs.",
  },
] as const;

export const GUIDEBOOK_DELIVERY_WORKFLOW = [
  {
    number: "01",
    title: "Audit",
    description:
      "Inspect the live domain pages, system modules, records, lifecycle states, integrations and effective authorization boundaries.",
  },
  {
    number: "02",
    title: "Reconcile",
    description:
      "Compare observed behaviour with intended architecture, identify gaps and assign ownership for each required correction.",
  },
  {
    number: "03",
    title: "Implement",
    description:
      "Correct the product or workflow in a bounded change set, preserving canonical data ownership and access controls.",
  },
  {
    number: "04",
    title: "Validate & document",
    description:
      "Run focused tests and role checks, confirm acceptance evidence, then write and version the guidebook against the validated result.",
  },
] as const;
