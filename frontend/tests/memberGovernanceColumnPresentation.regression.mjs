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

const helperSource = read("src/lib/member-governance-presentation.ts");
const membersSource = read("src/app/workspace/[workspaceId]/members/page.tsx");
const backendMembersSource = read("../backend/app/api/routes/members_v2.py");
const backendRolesSource = read("../backend/app/api/routes/roles_v2.py");

const compiled = ts.transpileModule(helperSource, {
  fileName: "member-governance-presentation.ts",
  compilerOptions: {
    target: ts.ScriptTarget.ES2020,
    module: ts.ModuleKind.CommonJS,
    strict: true,
  },
});
const errors = (compiled.diagnostics ?? []).filter(
  (item) => item.category === ts.DiagnosticCategory.Error,
);
assert.equal(errors.length, 0, "governance presentation helper transpiles without diagnostics");

const sandbox = { exports: {} };
vm.runInNewContext(compiled.outputText, sandbox, { timeout: 1000 });
const { getMemberGovernanceFallback } = sandbox.exports;

const checking = getMemberGovernanceFallback({
  isLoading: true,
  authorizationUnavailable: false,
  canProposeInvitations: false,
});
assert.equal(checking.kind, "checking");
assert.match(checking.label, /Checking governance authority/);

const unavailable = getMemberGovernanceFallback({
  isLoading: false,
  authorizationUnavailable: true,
  canProposeInvitations: false,
});
assert.equal(unavailable.kind, "unavailable");
assert.match(unavailable.description, /remain hidden until the authorization check succeeds/);

const invitationOnly = getMemberGovernanceFallback({
  isLoading: false,
  authorizationUnavailable: false,
  canProposeInvitations: true,
});
assert.equal(invitationOnly.kind, "invitation_only");
assert.match(invitationOnly.label, /Invitation proposal authority/);
assert.match(invitationOnly.description, /Administration: Administer/);

const readOnly = getMemberGovernanceFallback({
  isLoading: false,
  authorizationUnavailable: false,
  canProposeInvitations: false,
});
assert.equal(readOnly.kind, "read_only");
assert.match(readOnly.label, /Read-only governance view/);

assert.match(membersSource, /getMemberGovernanceFallback/);
assert.match(membersSource, /authorizationUnavailable: Boolean\(workspaceAuthorizationError\)/);
assert.match(membersSource, /Retry authorization check/);
assert.match(membersSource, /Membership status:/);
assert.match(
  membersSource,
  /const canManage = Boolean\([\s\S]*?elevated_actions\?\.some\(\(\[domain, action\]\) => domain === "administration" && action === "administer"\)/,
  "existing mutation controls must remain protected by Administration: Administer",
);
assert.match(membersSource, /canManage \? \(/);
assert.match(membersSource, /handleLifecycle\(member, "suspended"\)/);
assert.match(membersSource, /handleRevokeMember\(member\)/);

// Backend mutation routes continue to enforce the elevated authority independently
// of what the frontend chooses to render.
assert.match(backendMembersSource, /_ADMINISTER_MEMBERS = require_v2_elevated_permission\("administration", "administer"\)/);
assert.match(backendMembersSource, /_administer: V2WorkspaceAuthorization = Depends\(_ADMINISTER_MEMBERS\)/);
assert.match(backendRolesSource, /Only an active Workspace Administrator with workspace-wide Administration Operating access may decide elevated permission requests\./);
assert.match(backendRolesSource, /_reject_self_or_beneficiary_decision/);

console.log("TTL Members governance-column presentation and authorization-boundary regression: PASS (22 assertions)");
