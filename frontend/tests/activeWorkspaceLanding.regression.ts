import assert from "node:assert/strict";
import {
  resolveWorkspaceLandingPath,
  type WorkspaceLandingAuthorizationSnapshot,
  type WorkspaceLandingNavigationSnapshot,
} from "../src/lib/active-workspace-context";

const baseAuthorization: WorkspaceLandingAuthorizationSnapshot = {
  workspace_id: 1,
  membership_status: "active",
  capabilities: ["verification.read"],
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
    "feature.dashboard.analytics.core": false,
  },
);

check(
  resolveWorkspaceLandingPath(1, ptlOnly, baseAuthorization),
  "/workspace/1/public-trust-layer/fund-institution-strategy-profile",
  "A member with PTL but no Dashboard access opens the PTL module",
);

check(
  resolveWorkspaceLandingPath(
    1,
    ptlOnly,
    baseAuthorization,
    "/workspace/1/dashboard",
  ),
  "/workspace/1/public-trust-layer/fund-institution-strategy-profile",
  "A blocked Dashboard preference cannot override effective PTL access",
);

check(
  resolveWorkspaceLandingPath(
    1,
    ptlOnly,
    baseAuthorization,
    "/workspace/1/public-trust-layer/fund-institution-strategy-profile?tab=overview",
  ),
  "/workspace/1/public-trust-layer/fund-institution-strategy-profile?tab=overview",
  "A requested authorized module landing preserves its query string",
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

const pageEntitlementDenied = navigation(
  { public_trust_layer: "operating" },
  { "feature.public_trust.page.fund_institution_strategy_profile.access": false },
);
check(
  resolveWorkspaceLandingPath(1, pageEntitlementDenied, baseAuthorization),
  "/workspace/1/access",
  "A domain grant alone cannot bypass a denied commercial page entitlement",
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
  "/workspace/1/public-trust-layer/fund-institution-strategy-profile",
  "An explicitly disabled entitlement rollout uses the existing domain and capability authorization",
);

const wrongCapability = navigation(
  { public_trust_layer: "operating" },
  { "feature.public_trust.page.fund_institution_strategy_profile.access": true },
);
check(
  resolveWorkspaceLandingPath(
    1,
    wrongCapability,
    { ...baseAuthorization, capabilities: [] },
  ),
  "/workspace/1/access",
  "A page decision does not replace its required actor capability",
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
  "/workspace/1/public-trust-layer/fund-institution-strategy-profile",
  "External redirect targets are ignored",
);

console.log("TTL permission-aware workspace landing regression: PASS (10 scenarios)");
