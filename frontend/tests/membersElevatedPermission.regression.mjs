import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const page = readFileSync("src/app/workspace/[workspaceId]/members/page.tsx", "utf8");
const api = readFileSync("src/lib/api.ts", "utf8");
const catalog = readFileSync("src/components/administration-access-v2/shared/elevatedPermissions.ts", "utf8");
const inventory = JSON.parse(readFileSync("../backend/app/services/authorization_v2/route_policy_inventory.json", "utf8"));

assert.doesNotMatch(page, /Your reviewer permissions|PTL elevated permission request|selfPtlApproval/);
assert.match(page, /Member access governance/);
assert.match(page, /Elevated permission request/);
assert.match(page, /editElevatedDomainOptions/);
assert.match(page, /editElevatedActions/);
assert.match(page, /Existing resource scope/);
assert.match(page, /requestWorkspaceMemberElevatedPermissionV2/);
assert.match(page, /assignment_preserved !== true/);
assert.match(page, /existing_grants_mutated !== false/);
assert.match(page, /IIS is intentionally excluded from this generic selector/);
assert.match(page, /grant.access_level === "operating"/);
assert.match(page, /editElevatedDuplicate/);
assert.match(page, /A pending or live elevated grant already exists/);
assert.ok(page.includes('const MEMBER_ELEVATED_DOMAINS = ELEVATED_DOMAINS.filter((domain) => domain !== "iis")'));
assert.doesNotMatch(api, /SelfWorkspacePtlApprovalStatusV2|getSelfWorkspacePtlApprovalStatusV2|requestSelfWorkspacePtlApprovalV2|getWorkspaceMemberElevatedPermissionsV2/);
assert.match(api, /requestWorkspaceMemberElevatedPermissionV2/);
assert.ok(catalog.includes('public_trust_layer: ["approve", "publish", "export", "administer"]'));
assert.ok(catalog.includes('iis: ["approve", "export", "administer"]'));

const memberRoutes = inventory.routes.filter((row) => row.module === "app.api.routes.members_v2" && row.path.includes("elevated-permissions"));
assert.equal(memberRoutes.length, 1);
assert.equal(memberRoutes[0].method, "POST");
assert.equal(memberRoutes[0].path, "/api/workspaces/{workspace_id}/members/{user_id}/elevated-permissions");
assert.equal(memberRoutes[0].required_domain, "administration");
assert.ok(!memberRoutes[0].path.includes("/members/me/"));

const ptlRoutes = inventory.routes.filter((row) => row.module === "app.api.routes.public_trust_layer_v2");
const submit = ptlRoutes.find((row) => row.endpoint === "post_ptl_publication_submit_review");
const approve = ptlRoutes.find((row) => row.endpoint === "post_ptl_publication_approval");
const publish = ptlRoutes.find((row) => row.endpoint === "post_ptl_publication_publish");
assert.equal(submit.minimum_level, "operating");
assert.equal(submit.elevated_action ?? null, null);
assert.equal(approve.elevated_action, "approve");
assert.equal(publish.elevated_action, "publish");

process.stdout.write("Generic member elevated permission and PTL independent review boundary regression: passed\n");
