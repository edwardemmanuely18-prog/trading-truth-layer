import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const component = readFileSync("src/components/public-trust-layer/PTLRecipientFileAccessWorkspace.tsx", "utf8");
const recipientClient = readFileSync("src/components/public-trust-layer/PTLRecipientFileDownloadClient.tsx", "utf8");
const api = readFileSync("src/lib/public-trust-layer-api.ts", "utf8");
const routes = readFileSync("../backend/app/api/routes/ptl_governance_v2.py", "utf8");
const inventory = JSON.parse(readFileSync("../backend/app/services/authorization_v2/route_policy_inventory.json", "utf8"));

assert.match(component, /Private report distribution/);
assert.match(component, /Reports available for controlled distribution/);
assert.match(component, /Disclosure Review/);
assert.match(component, /Publication Authorization/);
assert.match(component, /AIV2 VERIFIED/);
assert.match(component, /Authorize recipient download/);
assert.match(component, /One-time recipient credential — shown once/);
assert.match(component, /Revoke unused grant/);
assert.match(component, /audit_events/);
assert.match(component, /feature\.public_trust\.institutional_reports\.publish/);
assert.doesNotMatch(component, /Submit for independent file-access approval/);
assert.doesNotMatch(component, /decidePTLArtifactFileAccessRequest/);
assert.doesNotMatch(component, /createPTLArtifactFileAccessRequest/);

for (const fn of [
  "listPTLPrivateDistributionEligibleReports",
  "listPTLPrivateReportDistributionGrants",
  "issuePTLPrivateReportDistributionGrant",
  "revokePTLPrivateReportDistributionGrant",
]) {
  assert.ok(api.includes(fn), "missing distribution API method: " + fn);
}
assert.match(api, /publication_review:/);
assert.match(api, /DIRECT_AUTHORIZED/);
assert.match(api, /DISTRIBUTION_AUTHORIZED/);

for (const route of [
  "/recipient-file-distribution/eligible-reports",
  "/recipient-file-distribution/grants",
  "/recipient-file-distribution/reports/{review_id}/grants",
  "/recipient-file-distribution/grants/{grant_id}/revoke",
]) {
  assert.ok(routes.includes(route), "missing distribution endpoint " + route);
}
assert.doesNotMatch(routes, /@router\.post\("\/recipient-file-access\/requests/);
assert.doesNotMatch(routes, /@router\.post\("\/recipient-file-access\/requests\/\{request_id\}\/decision/);

const active = inventory.routes.filter((row) => row.path.includes("/recipient-file-distribution/"));
assert.equal(active.length, 4);
assert.equal(new Set(active.map((row) => row.route_id)).size, 4);
assert.equal(inventory.routes.filter((row) => row.path.includes("/recipient-file-access/")).length, 0);
assert.equal(inventory.retired_routes.filter((row) => row.path.includes("/recipient-file-access/")).length, 4);

assert.match(component, /openRecipientDownloadPage/);
assert.match(component, /TTL_PTL_RECIPIENT_FILE_HANDOFF/);
assert.match(component, /event\.origin !== window\.location\.origin/);
assert.match(component, /recipient_file_token: issuedCredential\.recipient_file_token/);
assert.match(recipientClient, /TTL_PTL_RECIPIENT_FILE_HANDOFF_READY/);
assert.match(recipientClient, /TTL_PTL_RECIPIENT_FILE_HANDOFF_ACCEPTED/);
assert.match(recipientClient, /window\.history\.replaceState/);
assert.match(recipientClient, /event\.source !== opener/);
assert.match(recipientClient, /event\.origin !== window\.location\.origin/);
assert.doesNotMatch(component, /[?&](recipient_file_token|recipient_reference)=/);
assert.doesNotMatch(recipientClient, /localStorage|sessionStorage/);

assert.match(recipientClient, /no successful redemption was recorded/);
assert.match(recipientClient, /setRecipientFileToken\(""\)/);
assert.match(recipientClient, /entered values remain available in this page/);
assert.match(component, /Showing \{\(safeGrantPage - 1\) \* grantsPerPage \+ 1\}/);
assert.match(component, /visibleGrants\.map/);
assert.match(component, /Page \{safeGrantPage\} of \{totalGrantPages\}/);
assert.match(component, /md:grid-cols-2/);
process.stdout.write("PTL private report distribution regression: passed\\n");
