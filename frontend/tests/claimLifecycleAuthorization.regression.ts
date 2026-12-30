import * as assert from "node:assert/strict";
import {
  hasClaimLifecycleAuthorization,
  type ClaimLifecycleAuthorization,
} from "../src/lib/claimLifecycleAuthorization";

function authorization(
  overrides: Partial<ClaimLifecycleAuthorization> = {},
): ClaimLifecycleAuthorization {
  return {
    membership_status: "active",
    domain_access: { claim_operations: "operating" },
    elevated_actions: [
      ["claim_operations", "verify"],
      ["claim_operations", "approve"],
      ["claim_operations", "publish"],
      ["claim_operations", "lock"],
    ],
    resource_domain_access: [],
    resource_scoped_actions: [],
    capabilities: ["claims.read", "claims.manage"],
    ...overrides,
  };
}

const claimId = 62;
const full = authorization();

assert.equal(hasClaimLifecycleAuthorization(full, "verify", claimId), true);
assert.equal(hasClaimLifecycleAuthorization(full, "publish", claimId), true);
assert.equal(hasClaimLifecycleAuthorization(full, "lock", claimId), true);

// A legacy owner/operator label is deliberately absent from the authorization
// contract. Membership role alone can never satisfy a lifecycle action.
assert.equal(
  hasClaimLifecycleAuthorization(
    authorization({ elevated_actions: [["claim_operations", "publish"], ["claim_operations", "lock"]] }),
    "verify",
    claimId,
  ),
  false,
);

// Each lifecycle transition requires its own distinct approved action.
assert.equal(
  hasClaimLifecycleAuthorization(
    authorization({ elevated_actions: [["claim_operations", "publish"], ["claim_operations", "lock"]] }),
    "verify",
    claimId,
  ),
  false,
);
assert.equal(
  hasClaimLifecycleAuthorization(
    authorization({ elevated_actions: [["claim_operations", "approve"], ["claim_operations", "lock"]] }),
    "publish",
    claimId,
  ),
  false,
);
assert.equal(
  hasClaimLifecycleAuthorization(
    authorization({ elevated_actions: [["claim_operations", "approve"], ["claim_operations", "publish"]] }),
    "lock",
    claimId,
  ),
  false,
);

// Exact claim-level no_access overrides workspace Operating.
assert.equal(
  hasClaimLifecycleAuthorization(
    authorization({
      resource_domain_access: [{
        domain: "claim_operations",
        scope_kind: "claim",
        resource_kind: "claim",
        resource_id: "62",
        access_level: "no_access",
      }],
    }),
    "verify",
    claimId,
  ),
  false,
);

// An exact claim-scoped Operating grant and matching independently approved
// action are accepted for this claim only.
const resourceGrant = authorization({
  // Workspace Operating supplies claims.manage; the grant itself is restricted
  // to this one claim rather than inherited from a workspace-wide action.
  domain_access: { claim_operations: "operating" },
  elevated_actions: [],
  resource_domain_access: [{
    domain: "claim_operations",
    scope_kind: "claim",
    resource_kind: "claim",
    resource_id: "62",
    access_level: "operating",
  }],
  resource_scoped_actions: [
    ["claim_operations", "verify", "claim", "claim", "62"],
  ],
});
assert.equal(hasClaimLifecycleAuthorization(resourceGrant, "verify", 62), true);
assert.equal(hasClaimLifecycleAuthorization(resourceGrant, "verify", 63), false);

// Explicit unknown/inactive or incomplete authorization data fails closed.
assert.equal(
  hasClaimLifecycleAuthorization(authorization({ membership_status: "suspended" }), "verify", claimId),
  false,
);
assert.equal(
  hasClaimLifecycleAuthorization(authorization({ capabilities: ["claims.read"] }), "verify", claimId),
  false,
);
assert.equal(
  hasClaimLifecycleAuthorization(authorization({ domain_access: { claim_operations: "read_only" } }), "verify", claimId),
  false,
);
assert.equal(hasClaimLifecycleAuthorization(null, "verify", claimId), false);
assert.equal(hasClaimLifecycleAuthorization(undefined, "publish", claimId), false);

process.stdout.write("Product-wide claim lifecycle effective-authorization regressions: passed\n");
