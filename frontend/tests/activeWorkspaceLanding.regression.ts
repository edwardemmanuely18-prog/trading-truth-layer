import * as assert from "node:assert/strict";
import {
  resolveWorkspaceLandingPath,
  type WorkspaceLandingAuthorizationSnapshot,
  type WorkspaceLandingNavigationSnapshot,
} from "../src/lib/active-workspace-context";

const baseAuthorization: WorkspaceLandingAuthorizationSnapshot = {
  workspace_id: 1,
  membership_status: "active",
  capabilities: [
    "verification.read",
    "claims.read",
    "evidence.acquisition.read",
    "investigation.read",
    "intelligence.read",
    "membership.read",
    "role.read",
    "billing.read",
  ],
};

function navigation(
  domain_access: Record<string, unknown>,
  pages: Record<string, boolean> = {},
  enabled = true,
): WorkspaceLandingNavigationSnapshot {
  return {
    workspace_id: 1,
    enabled,
    domain_access,
    pages,
  };
}

function check(actual: string, expected: string, message: string) {
  assert.equal(actual, expected, message);
}

const ptlOnly = navigation(
  {
    dashboard: "no_access",
    public_trust_layer: "operating",
    administration: "no_access",
  },
  {
    "feature.public_trust.page.fund_institution_strategy_profile.access": true,
    "feature.dashboard.access": false,
    "feature.dashboard.analytics.core": false,
  },
);

check(
  resolveWorkspaceLandingPath(1, ptlOnly, baseAuthorization),
  "/workspace/1/public-trust-layer",
  "A member with PTL but no Dashboard access opens the PTL module",
);

check(
  resolveWorkspaceLandingPath(
    1,
    ptlOnly,
    baseAuthorization,
    "/workspace/1/dashboard",
  ),
  "/workspace/1/public-trust-layer",
  "A blocked Dashboard preference cannot override effective PTL access",
);

check(
  resolveWorkspaceLandingPath(
    1,
    ptlOnly,
    baseAuthorization,
    "/workspace/1/public-trust-layer?tab=overview",
  ),
  "/workspace/1/public-trust-layer?tab=overview",
  "The aggregate PTL landing preserves its query string",
);

const dashboardAndPtl = navigation(
  { dashboard: "read_only", public_trust_layer: "operating" },
  {
    "feature.dashboard.analytics.core": true,
    "feature.public_trust.page.fund_institution_strategy_profile.access": true,
  },
);
check(
  resolveWorkspaceLandingPath(1, dashboardAndPtl, baseAuthorization),
  "/workspace/1/dashboard",
  "Dashboard remains first preference when it is actually authorized",
);

const ptlClaimsOnly = navigation(
  { public_trust_layer: "operating" },
  {
    "feature.public_trust.page.fund_institution_strategy_profile.access": false,
    "feature.public_trust.page.public_claims_verification_records.access": true,
    "feature.public_trust.page.evidence_transparency_provenance.access": false,
  },
);
check(
  resolveWorkspaceLandingPath(1, ptlClaimsOnly, baseAuthorization),
  "/workspace/1/public-trust-layer",
  "Any eligible PTL subsection makes the aggregate PTL landing available",
);

const pageEntitlementDenied = navigation(
  { public_trust_layer: "operating" },
  {
    "feature.public_trust.page.fund_institution_strategy_profile.access": false,
    "feature.public_trust.page.public_claims_verification_records.access": false,
    "feature.public_trust.page.evidence_transparency_provenance.access": false,
    "feature.public_trust.page.trust_intelligence_disclosure.access": false,
    "feature.public_trust.page.institutional_reports_certificates_evidence_packages.access": false,
    "feature.public_trust.page.publication_sharing_disclosure_governance.access": false,
  },
);
check(
  resolveWorkspaceLandingPath(1, pageEntitlementDenied, baseAuthorization),
  "/workspace/1/access",
  "A domain grant alone cannot bypass all denied commercial PTL page entitlements",
);

const pageEntitlementUnknown = navigation(
  { public_trust_layer: "operating" },
  {},
  true,
);
check(
  resolveWorkspaceLandingPath(1, pageEntitlementUnknown, baseAuthorization),
  "/workspace/1/access",
  "Missing page decisions fail closed when entitlements are enabled",
);

const disabledRollout = navigation(
  { public_trust_layer: "read_only" },
  {},
  false,
);
check(
  resolveWorkspaceLandingPath(1, disabledRollout, baseAuthorization),
  "/workspace/1/public-trust-layer",
  "An explicitly disabled entitlement rollout uses the existing domain and capability authorization",
);

const pageWithoutDomainAccess = navigation(
  { trust_intelligence: "no_access" },
  {
    "feature.trust_intelligence.page.overview.access": true,
    "feature.trust_intelligence.core": true,
  },
);
check(
  resolveWorkspaceLandingPath(
    1,
    pageWithoutDomainAccess,
    { ...baseAuthorization, capabilities: ["intelligence.read"] },
  ),
  "/workspace/1/access",
  "A page decision does not replace effective domain access",
);

const trustIntelligenceOnly = navigation(
  { trust_intelligence: "read_only" },
  {
    "feature.trust_intelligence.page.overview.access": true,
    "feature.trust_intelligence.core": true,
  },
);
check(
  resolveWorkspaceLandingPath(1, trustIntelligenceOnly, baseAuthorization),
  "/workspace/1/trust-intelligence",
  "Trust Intelligence requires overview and core grants plus intelligence.read",
);
check(
  resolveWorkspaceLandingPath(
    1,
    trustIntelligenceOnly,
    { ...baseAuthorization, capabilities: [] },
  ),
  "/workspace/1/access",
  "Trust Intelligence cannot open without intelligence.read",
);

const claimOperationsOnly = navigation(
  { claim_operations: "operating" },
  { "feature.claim_operations.page.overview.access": true },
);
check(
  resolveWorkspaceLandingPath(1, claimOperationsOnly, baseAuthorization),
  "/workspace/1/claim-operations",
  "Claim Operations uses the exact overview page decision",
);

const evidenceAcquisitionOnly = navigation(
  { evidence_acquisition: "read_only" },
  { "feature.evidence.acquisition.access": true },
);
check(
  resolveWorkspaceLandingPath(1, evidenceAcquisitionOnly, baseAuthorization),
  "/workspace/1/evidence-acquisition",
  "Evidence Acquisition requires its exact commercial gate and read capability",
);
check(
  resolveWorkspaceLandingPath(
    1,
    evidenceAcquisitionOnly,
    { ...baseAuthorization, capabilities: [] },
  ),
  "/workspace/1/access",
  "Evidence Acquisition cannot open without its API read capability",
);

const evidenceExplorerOnly = navigation(
  { evidence_registry: "operating" },
  { "feature.evidence.registry.core": true },
);
check(
  resolveWorkspaceLandingPath(1, evidenceExplorerOnly, baseAuthorization),
  "/workspace/1/evidence-explorer",
  "Evidence Explorer requires the Registry core grant used by its API",
);
check(
  resolveWorkspaceLandingPath(
    1,
    navigation(
      { evidence_registry: "operating" },
      { "feature.evidence.registry.core": false },
    ),
    baseAuthorization,
  ),
  "/workspace/1/access",
  "Evidence Explorer is unavailable without its Registry core grant",
);

const iisOnly = navigation(
  { iis: "operating" },
  {
    "feature.iis.access": true,
    "feature.iis.page.case_portfolio.access": true,
  },
);
check(
  resolveWorkspaceLandingPath(1, iisOnly, baseAuthorization),
  "/workspace/1/institutional-investigation-v2",
  "IIS landing requires parent and case-portfolio commercial gates plus investigation.read",
);
check(
  resolveWorkspaceLandingPath(
    1,
    navigation({ iis: "operating" }, { "feature.iis.access": true }),
    baseAuthorization,
  ),
  "/workspace/1/access",
  "IIS cannot open its case portfolio without the case-portfolio page grant",
);
check(
  resolveWorkspaceLandingPath(
    1,
    iisOnly,
    { ...baseAuthorization, capabilities: [] },
  ),
  "/workspace/1/access",
  "IIS cannot open without the workspace investigation read capability",
);

const marketEnvironmentOnly = navigation(
  { market_environment: "read_only" },
  { "feature.market_environment.page.overview.access": true },
);
check(
  resolveWorkspaceLandingPath(1, marketEnvironmentOnly, baseAuthorization),
  "/workspace/1/market-environment",
  "Market Environment requires its exact overview page entitlement",
);
check(
  resolveWorkspaceLandingPath(
    1,
    navigation(
      { market_environment: "read_only" },
      { "feature.market_environment.page.overview.access": false },
    ),
    baseAuthorization,
  ),
  "/workspace/1/access",
  "Market Environment cannot open when its overview entitlement is denied",
);

const membersOnly = navigation(
  { administration: "read_only" },
  { "feature.administration.page.members.access": true },
);
check(
  resolveWorkspaceLandingPath(1, membersOnly, baseAuthorization),
  "/workspace/1/members",
  "Members requires its page entitlement and membership.read",
);
check(
  resolveWorkspaceLandingPath(
    1,
    membersOnly,
    { ...baseAuthorization, capabilities: [] },
  ),
  "/workspace/1/access",
  "Members cannot open without membership.read",
);

const rolesOnly = navigation(
  { administration: "read_only" },
  { "feature.administration.page.roles_permissions.access": true },
);
check(
  resolveWorkspaceLandingPath(1, rolesOnly, baseAuthorization),
  "/workspace/1/roles",
  "Roles requires its page entitlement and role.read",
);
check(
  resolveWorkspaceLandingPath(
    1,
    rolesOnly,
    { ...baseAuthorization, capabilities: [] },
  ),
  "/workspace/1/access",
  "Roles cannot open without role.read",
);

const billingOnly = navigation(
  { administration: "read_only" },
  { "feature.administration.page.billings.access": true },
);
check(
  resolveWorkspaceLandingPath(1, billingOnly, baseAuthorization),
  "/workspace/1/billing",
  "Billing requires its page decision and billing.read capability",
);
check(
  resolveWorkspaceLandingPath(
    1,
    billingOnly,
    { ...baseAuthorization, capabilities: [] },
  ),
  "/workspace/1/access",
  "Billing cannot open without billing.read",
);

const administrationOnly = navigation(
  { administration: "read_only" },
  { "feature.administration.iean.access": true },
);
check(
  resolveWorkspaceLandingPath(1, administrationOnly, baseAuthorization),
  "/workspace/1/administration",
  "Administration uses its own IEAN landing gate",
);

check(
  resolveWorkspaceLandingPath(
    1,
    ptlOnly,
    { ...baseAuthorization, membership_status: "suspended" },
  ),
  "/workspace/1/access",
  "Inactive memberships cannot receive a module landing",
);

check(
  resolveWorkspaceLandingPath(
    2,
    ptlOnly,
    { ...baseAuthorization, workspace_id: 2 },
  ),
  "/workspace/2/access",
  "A navigation snapshot from another workspace cannot be reused",
);

check(
  resolveWorkspaceLandingPath(
    1,
    ptlOnly,
    baseAuthorization,
    "https://evil.example/redirect",
  ),
  "/workspace/1/public-trust-layer",
  "External redirect targets are ignored",
);

console.log("TTL permission-aware workspace landing regression: PASS (30 scenarios)");
