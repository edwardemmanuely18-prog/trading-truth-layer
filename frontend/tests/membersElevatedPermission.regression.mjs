import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const page = readFileSync("src/app/workspace/[workspaceId]/members/page.tsx", "utf8");
const api = readFileSync("src/lib/api.ts", "utf8");
const inventory = JSON.parse(readFileSync("../backend/app/services/authorization_v2/route_policy_inventory.json", "utf8"));

assert.ok(page.includes("currentMember && user && currentMember.user_id === user.id"));
assert.ok(page.includes('currentMember && currentMember.membership_status === "active"'));
assert.match(page, /getSelfWorkspacePtlApprovalStatusV2/);
assert.match(page, /requestSelfWorkspacePtlApprovalV2/);
assert.ok(page.includes("PTL elevated permission request"));
const requestPanelIndex = page.indexOf("Your reviewer permissions");
const adminEditIndex = page.indexOf("{selectedMember && canManage ? (");
assert.ok(requestPanelIndex >= 0 && adminEditIndex > requestPanelIndex, "self-request panel must be outside the admin-only member editor");
assert.match(page, /pending independent review/);
assert.ok(page.includes("An independent authorized reviewer must decide it"));
assert.match(page, /WorkspaceRequestFailureNotice/);
assert.match(api, /function getApiErrorMessage/);
assert.match(api, /workspace_domain_access_denied/);
assert.match(api, /elevated_permission_denied/);
const formatterStart = api.indexOf("function getApiErrorMessage");
const formatterEnd = api.indexOf("const MAX_API_ERROR_BODY_CHARS", formatterStart);
assert.ok(formatterStart >= 0 && formatterEnd > formatterStart, "human-readable API error formatter must exist");
const formatter = api.slice(formatterStart, formatterEnd);
assert.doesNotMatch(formatter, /rawText/, "formatter must not return serialized raw response bodies");
assert.ok(api.includes("const message = getApiErrorMessage(payload, res.status)"));

const ptlRoutes = inventory.routes.filter((row) => row.module === "app.api.routes.public_trust_layer_v2");
for (const endpoint of ["get_ptl_artifacts", "get_ptl_artifact"]) {
  const route = ptlRoutes.find((row) => row.endpoint === endpoint);
  assert.ok(route, "missing PTL read route: " + endpoint);
  assert.equal(route.minimum_level, "read_only");
  assert.equal(route.elevated_action ?? null, null);
}
const download = ptlRoutes.find((row) => row.endpoint === "download_ptl_artifact");
assert.equal(download.elevated_action, "publish");

process.stdout.write("Members self-elevated permission and institutional denial regression: passed\n");
