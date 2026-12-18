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

assert.match(component, /const nestedClaimId = detail\.claim\?\.claim_id/);
assert.match(component, /const rootClaimId = detail\.claim_id/);
assert.match(component, /const nestedVersion = detail\.claim\?\.version_number/);
assert.match(component, /const rootVersion = detail\.version_number/);
assert.match(component, /nestedClaimId !== undefined && rootClaimId !== undefined && nestedClaimId !== rootClaimId/);
assert.match(component, /nestedVersion !== undefined && rootVersion !== undefined && nestedVersion !== rootVersion/);
assert.match(component, /const resolvedClaimId = nestedClaimId \?\? rootClaimId/);
assert.match(component, /const resolvedVersion = nestedVersion \?\? rootVersion/);
assert.match(component, /detail\.workspace_id !== workspaceId \|\| resolvedClaimId !== claim\.claim_id \|\| resolvedVersion !== claim\.version_number/);
assert.match(component, /detail\.availability === "AVAILABLE"/);
assert.match(component, /detail\.snapshot\?\.source_claim_hash/);
assert.match(component, /returnedHash !== expectedHash/);
assert.match(component, /\[PTL\]\[INSTITUTIONAL_CEI_DETAIL\]/);

const detailType = api.slice(api.indexOf("export type PTLClaimCEIDetail"), api.indexOf("export type PTLClaimPortfolioPillar"));
assert.match(detailType, /claim_id\?: number/);
assert.match(detailType, /version_number\?: number/);
assert.match(detailType, /claim\?: \{/);
assert.match(detailType, /version_number: number/);
assert.match(detailType, /upstream_composite_snapshot_id: string \| null/);

console.log("PTL institutional CEI response-contract regression: PASS");
console.log("AVAILABLE nested identity and unavailable root identity are both represented.");
console.log("Exact workspace/claim/version and source-hash guards remain enforced.");
