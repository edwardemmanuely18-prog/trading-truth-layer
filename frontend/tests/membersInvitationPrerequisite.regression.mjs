import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (relative) => fs.readFileSync(path.join(root, relative), "utf8");

const messagingSource = read("src/lib/workspace-access-messaging.ts");
const membersSource = read("src/app/workspace/[workspaceId]/members/page.tsx");
const compiled = ts.transpileModule(messagingSource, {
  compilerOptions: {
    target: ts.ScriptTarget.ES2020,
    module: ts.ModuleKind.CommonJS,
  },
}).outputText;
const module = { exports: {} };
vm.runInNewContext(compiled, { module, exports: module.exports }, { timeout: 1000 });
const { getUserFacingWorkspaceError } = module.exports;

const fallback = "TTL could not complete the workspace member request.";
const invitePrerequisiteMessage =
  "Select an active, published access profile before creating the invitation. If none are available, open Roles & Permissions and publish an access profile first.";

assert.equal(
  getUserFacingWorkspaceError(invitePrerequisiteMessage, fallback),
  invitePrerequisiteMessage,
  "plain invitation preflight messages must not collapse into the generic Members failure",
);

assert.equal(
  getUserFacingWorkspaceError("Missing V2 capability: membership.manage", fallback),
  fallback,
  "internal capability identifiers must remain hidden",
);

const structuredMessage = getUserFacingWorkspaceError(
  '{"detail":{"code":"workspace_domain_access_denied","domain":"administration"}}',
  fallback,
);
assert.ok(
  !structuredMessage.startsWith("{") && !structuredMessage.includes('"detail"'),
  "serialized authorization errors must be normalized before display",
);

assert.match(membersSource, /availableInviteProfileVersions/);
assert.match(membersSource, /version\.status === "published"/);
assert.match(membersSource, /profile\.status !== "active"/);
assert.match(membersSource, /setAccessProfilesError\(profileResult\.error\)/);
assert.match(
  membersSource,
  /No active access profile with a published version is available\./,
);
assert.match(
  membersSource,
  /Invitation creation is unavailable until profile access is restored\./,
);
assert.match(membersSource, /href=\{\`\/workspace\/\$\{workspaceId\}\/roles\`\}/);
assert.match(
  membersSource,
  /disabled=\{loading \|\| Boolean\(accessProfilesError\) \|\| availableInviteProfileVersions\.length === 0\}/,
);
assert.doesNotMatch(
  membersSource,
  /api\.listWorkspaceAccessProfilesV2\(workspaceId\)\.catch\(\(\) => \[\]\)/,
);
assert.match(
  membersSource,
  /const canProposeInvitations = Boolean\([\s\S]*?capabilities\?\.includes\("membership\.manage"\)/,
  "workspace owners with Administration Operating must receive invitation-proposal controls without an elevated Administer grant",
);
assert.match(membersSource, /\{canProposeInvitations && canInviteByPlan \? \(/);
assert.match(membersSource, /\{canProposeInvitations && !canInviteByPlan \? \(/);
assert.match(membersSource, /\{canProposeInvitations \? \(/);
assert.match(membersSource, /workspace owner invitation authority/i);
assert.ok(membersSource.includes("<strong>Workspace owner invitation authority.</strong>"));
assert.match(membersSource, /invitesError \?/);
assert.match(membersSource, /workspaceAuthorizationError \?/);
assert.match(
  membersSource,
  /const canManage = Boolean\([\s\S]*?elevated_actions\?\.some\(\(\[domain, action\]\) => domain === "administration" && action === "administer"\)/,
  "editing member access and lifecycle remain behind the separate Administration Administer authorization",
);
assert.doesNotMatch(membersSource, /\{canManage && canInviteByPlan \? \(/);
assert.doesNotMatch(membersSource, /\{canManage && !canInviteByPlan \? \(/);

console.log("TTL workspace-owner member invitation and authorization-surface regression: PASS");
