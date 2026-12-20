export type GuidebookPublicationStatus = "AVAILABLE" | "UNDER_REVIEW";

export type PublicGuidebook = Readonly<{
  volume: string;
  title: string;
  description: string;
  status: GuidebookPublicationStatus;
  statusLabel: string;
  downloadUrl: string;
  readUrl: string;
}>;

export const GUIDEBOOKS: readonly PublicGuidebook[] = [
  {
    volume: "VOLUME I",
    title: "Institutional Trading Trust Infrastructure",
    description:
      "Introduces the institutional problems Trading Truth Layer exists to solve and establishes the foundations of institutional trading trust infrastructure.",
    status: "AVAILABLE",
    statusLabel: "Available",
    downloadUrl: "/api/reports/guidebooks/volume-1/download",
    readUrl: "/api/reports/guidebooks/volume-1/view",
  },
  {
    volume: "VOLUME II",
    title: "Institutional Verification Infrastructure",
    description:
      "Explains institutional verification standards, evidence systems and the workflows used to establish trust in trading performance.",
    status: "AVAILABLE",
    statusLabel: "Available",
    downloadUrl: "/api/reports/guidebooks/volume-2/download",
    readUrl: "/api/reports/guidebooks/volume-2/view",
  },
  {
    volume: "VOLUME III",
    title: "Trading Verification Infrastructure",
    description:
      "Documents trading verification concepts, institutional trust artifacts and the foundations of allocator-ready verification.",
    status: "AVAILABLE",
    statusLabel: "Available",
    downloadUrl: "/api/reports/guidebooks/volume-3/download",
    readUrl: "/api/reports/guidebooks/volume-3/view",
  },
  {
    volume: "VOLUME IV",
    title: "Institutional Capital Allocation Infrastructure",
    description:
      "The current edition is being reconciled against the implemented V2 architecture. Its domain taxonomy and system ownership references must be corrected before this edition is reissued.",
    status: "UNDER_REVIEW",
    statusLabel: "Architecture review",
    downloadUrl: "/api/reports/guidebooks/volume-4/download",
    readUrl: "/api/reports/guidebooks/volume-4/view",
  },
] as const;

export type V2DomainGuidebook = Readonly<{
  number: string;
  title: string;
  descriptor: string;
  description: string;
  route: string;
  auditState: "AWAITING_AUDIT";
}>;

/**
 * These are the eight canonical institutional domains in the V2 access
 * catalogue. Dashboard is intentionally excluded: it is the cross-domain
 * workspace overview. Systems, engines and agents are documented under
 * their owning domain rather than promoted to additional domains.
 */
export const V2_DOMAIN_GUIDEBOOKS: readonly V2DomainGuidebook[] = [
  {
    number: "01",
    title: "Evidence Acquisition",
    descriptor: "External & internal data",
    description:
      "Source registration, provider connections, institutional connectivity, adapter governance, agent-assisted acquisition and operational diagnostics.",
    route: "evidence-acquisition",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "02",
    title: "Evidence Registry",
    descriptor: "Canonical records",
    description:
      "Canonical evidence objects, record classes, provenance, relationships, integrity controls, evidence packages and auditability.",
    route: "evidence-registry",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "03",
    title: "Claim Operations",
    descriptor: "Build, verify & govern",
    description:
      "Canonical claim authoring, lifecycle, evidence review, verification context, schema governance, templates and claim history.",
    route: "claim-operations",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "04",
    title: "Market Environment",
    descriptor: "Macro & market conditions",
    description:
      "Source authority, provider datasets, series, observations, releases, deterministic analytics, dimension states and claim-scoped market context.",
    route: "market-environment",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "05",
    title: "Trust Intelligence",
    descriptor: "Institutional trust synthesis",
    description:
      "The governed synthesis of lower-pillar state, confidence, readiness, stability, trend, temporal change, verification context and reliance limitations.",
    route: "trust-intelligence",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "06",
    title: "Investigation Centre",
    descriptor: "Institutional Investigation System (IIS)",
    description:
      "Matter intake, triage, authority and scope, case governance, evidence preservation, analysis, findings, recommendations and closure.",
    route: "institutional-investigation-v2",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "07",
    title: "Public Trust Layer",
    descriptor: "External verification & reliance",
    description:
      "Institutional profiles, permitted claim and evidence disclosure, trust intelligence disclosure, reports, publication and sharing governance.",
    route: "public-trust-layer",
    auditState: "AWAITING_AUDIT",
  },
  {
    number: "08",
    title: "Administration",
    descriptor: "Workspace & access governance",
    description:
      "Membership, role and access profiles, scoped assignments, elevated permissions, external participants, billing and workspace controls.",
    route: "administration",
    auditState: "AWAITING_AUDIT",
  },
] as const;

export const GUIDEBOOK_RELEASE_WORKFLOW = [
  {
    number: "01",
    title: "Audit",
    description:
      "Inspect the live pages, modules, records, lifecycle states, ownership, integrations and effective access controls.",
  },
  {
    number: "02",
    title: "Reconcile",
    description:
      "Record gaps, stale descriptions, duplicated responsibilities, missing controls and evidence required for acceptance.",
  },
  {
    number: "03",
    title: "Implement",
    description:
      "Correct the product or workflow where required, then update the guidebook to match the implemented behaviour.",
  },
  {
    number: "04",
    title: "Validate & publish",
    description:
      "Run focused tests and role checks, verify the resulting interface and release the version-controlled guidebook only after acceptance.",
  },
] as const;
