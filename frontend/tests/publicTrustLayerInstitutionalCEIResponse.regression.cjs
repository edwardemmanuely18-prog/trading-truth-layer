const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const componentPath = path.resolve(
  process.cwd(),
  "src/components/public-trust-layer/InstitutionalClaimsRepresentations.tsx",
);
const apiPath = path.resolve(process.cwd(), "src/lib/public-trust-layer-api.ts");
const component = fs.readFileSync(componentPath, "utf8");
const api = fs.readFileSync(apiPath, "utf8");

assert.match(component, /function resolveCEIDetailClaimId\(detail: PTLClaimCEIDetail\)/);
assert.match(component, /return nested \?\? topLevel \?\? null/);
assert.match(component, /function resolveCEIDetailVersionNumber\(detail: PTLClaimCEIDetail\)/);
assert.match(component, /const responseClaimId = resolveCEIDetailClaimId\(detail\)/);
assert.match(component, /const responseVersionNumber = resolveCEIDetailVersionNumber\(detail\)/);
assert.match(component, /detail\.workspace_id !== workspaceId \|\| responseClaimId !== claim\.claim_id \|\| responseVersionNumber !== claim\.version_number/);
assert.match(component, /detail\.snapshot\?\.source_claim_hash/);
assert.match(component, /expectedHash/);
assert.match(component, /\[PTL\]\[CEI_DETAIL_LOAD_FAILED\]/);

const detailType = api.slice(api.indexOf("export type PTLClaimCEIDetail"), api.indexOf("export type PTLClaimPortfolioPillar"));
assert.match(detailType, /claim_id\?: number/);
assert.match(detailType, /version_number\?: number/);
assert.match(detailType, /claim\?: \{/);
assert.match(detailType, /version_number: number/);
assert.match(detailType, /upstream_composite_snapshot_id: string \| null/);

console.log("PTL institutional CEI response-contract regression: PASS");
console.log("AVAILABLE nested identity and unavailable root identity are both represented.");
console.log("Exact workspace/claim/version and source-hash guards remain enforced.");
