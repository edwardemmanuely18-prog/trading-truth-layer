import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const ts = require("typescript");

const here = path.dirname(fileURLToPath(import.meta.url));
const read = (relative) => fs.readFileSync(path.resolve(here, relative), "utf8");

const helper = read("../src/lib/workspace-access-messaging.ts");
const notice = read("../src/components/WorkspaceAccessNotice.tsx");
const navbar = read("../src/components/Navbar.tsx");
const selector = read("../src/app/workspaces/select/page.tsx");
const dashboard = read("../src/app/workspace/[workspaceId]/dashboard/page.tsx");
const roles = read("../src/app/workspace/[workspaceId]/roles/page.tsx");
const members = read("../src/app/workspace/[workspaceId]/members/page.tsx");
const participants = read("../src/app/workspace/[workspaceId]/administration/participants/page.tsx");

let assertions = 0;
function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
}

check(helper.includes('code === "workspace_domain_access_denied"'), "domain access denial is recognized");
check(helper.includes('code === "workspace_resource_domain_access_denied"'), "resource-domain access denial is recognized");
check(helper.includes('requiredLevel: level(record.required_level)'), "required access level is preserved");
check(helper.includes('actualLevel: level(record.actual_level)'), "current access level is preserved");
check(helper.includes('code === "missing_workspace_capability"'), "workspace capability denial is recognized");
check(helper.includes('code === "missing_investigation_capability"'), "investigation capability denial is recognized");
check(helper.includes('/missing\\s+(?:v\\d+\\s+)?capability\\s*:/i'), "technical capability messages are detected");
check(helper.includes('authorization grants do not include the capability required'), "workspace authorization-capability wording is normalized");
check(helper.includes('iean.participant.'), "IEAN participant capability is translated to a user-facing area");
check(helper.includes("Contact the workspace administrator"), "access errors include an actionable next step");

const compiledHelper = ts.transpileModule(helper, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
}).outputText;
const helperModule = { exports: {} };
vm.runInNewContext(compiledHelper, { module: helperModule, exports: helperModule.exports });
const { resolveWorkspaceAccessError, getUserFacingWorkspaceError } = helperModule.exports;
const domainDenial = Object.assign(new Error("{\"detail\":{\"code\":\"workspace_domain_access_denied\",\"domain\":\"administration\",\"required_level\":\"read_only\",\"actual_level\":\"no_access\"}}"), {
  rawBody: "{\"detail\":{\"code\":\"workspace_domain_access_denied\",\"domain\":\"administration\",\"required_level\":\"read_only\",\"actual_level\":\"no_access\"}}",
});
const parsedDomainDenial = resolveWorkspaceAccessError(domainDenial);
check(parsedDomainDenial?.kind === "domain_access", "raw structured domain denial is parsed");
check(parsedDomainDenial?.requiredLevel === "read_only" && parsedDomainDenial?.actualLevel === "no_access", "raw structured denial retains both access levels");
const domainMessage = getUserFacingWorkspaceError(domainDenial, "fallback");
check(domainMessage.includes("Read-only") && domainMessage.includes("No access"), "domain denial produces a readable required-versus-current access message");
check(!domainMessage.startsWith("{"), "domain denial never exposes serialized JSON to the user");
const flattenedPayloadError = Object.assign(new Error(JSON.stringify({ detail: { code: "workspace_domain_access_denied", domain: "administration", required_level: "read_only", actual_level: "no_access" } })), {
  payload: { code: "workspace_domain_access_denied", domain: "administration", required_level: "read_only", actual_level: "no_access" },
  rawBody: JSON.stringify({ detail: { code: "workspace_domain_access_denied", domain: "administration", required_level: "read_only", actual_level: "no_access" } }),
});
check(resolveWorkspaceAccessError(flattenedPayloadError)?.kind === "domain_access", "flattened API error payload is recognized");
const authorizationCapabilityError = new Error("Your current workspace Authorization grants do not include the capability required for this operation.");
const authorizationCapabilityMessage = getUserFacingWorkspaceError(authorizationCapabilityError, "fallback");
check(authorizationCapabilityMessage.includes("workspace permissions"), "generic workspace capability denial becomes plain language");
check(!authorizationCapabilityMessage.includes("Authorization") && !authorizationCapabilityMessage.includes("capability"), "generic workspace capability message hides implementation terminology");
const capabilityError = new Error("Missing V2 capability: iean.participant.read");
const capabilityMessage = getUserFacingWorkspaceError(capabilityError, "fallback");
check(capabilityMessage.includes("external participant register"), "IEAN capability denial is translated to a clear feature name");
check(!capabilityMessage.includes("V2") && !capabilityMessage.includes("iean.participant.read"), "IEAN capability message hides internal implementation details");
check(getUserFacingWorkspaceError(new Error("A normal service message."), "fallback") === "A normal service message.", "ordinary service errors retain their intended wording");
const invitePrerequisiteMessage = "Select an active, published access profile before creating the invitation.";
check(
  getUserFacingWorkspaceError(invitePrerequisiteMessage, "fallback") === invitePrerequisiteMessage,
  "plain client-side invitation validation is shown instead of the generic Members failure",
);
check(
  getUserFacingWorkspaceError("Missing V2 capability: membership.manage", "fallback") === "fallback",
  "plain-string technical capability failures remain hidden",
);
const serializedStructuredErrorMessage = getUserFacingWorkspaceError(
  '{"detail":{"code":"workspace_domain_access_denied"}}',
  "fallback",
);
check(
  !serializedStructuredErrorMessage.startsWith("{") &&
    !serializedStructuredErrorMessage.includes('"detail"'),
  "serialized structured error strings are converted to safe user-facing guidance",
);
check(members.includes("availableInviteProfileVersions"), "the invitation form derives only active profiles with published versions");
check(members.includes("No active access profile with a published version is available."), "the form explains when no profile can be selected");
check(members.includes("Invitation creation is unavailable until profile access is restored."), "profile-list API failures are shown distinctly");
check(members.includes("setAccessProfilesError(profileResult.error)"), "profile loading failures are retained instead of silently converted to an empty list");
check(members.includes('href={`/workspace/${workspaceId}/roles`}'), "the empty state links directly to Roles & Permissions");
check(!members.includes("api.listWorkspaceAccessProfilesV2(workspaceId).catch(() => [])"), "profile-list failures are no longer swallowed");
check(notice.includes("Required access"), "access notice displays required access level");
check(notice.includes("Your current access"), "access notice displays current access level");
check(notice.includes("Changing workspace context does not change your permissions"), "access notice explains context is not authority");
check(navbar.includes("Checking workspace access"), "navbar shows a prominent workspace access progress banner");
check(navbar.includes("This check does not change your workspace relationship or grant new permissions"), "navbar progress banner explains no authority is granted");
check(!navbar.includes("Checking Authorization V2 access"), "navbar does not expose implementation version");
check(selector.includes("Your workspace relationship is separate from the permissions assigned to your account"), "workspace selector distinguishes relationship and permissions");
check(!selector.includes("Authorization V2"), "workspace selector does not expose implementation version");
check(dashboard.includes("WorkspaceV2Placeholder"), "dashboard uses the shared V2 placeholder architecture");
check(dashboard.includes("Institutional Overview"), "dashboard root is the V2 Institutional Overview");
check(dashboard.includes("Approved subdomain structure; detailed blueprint and implementation pending"), "dashboard placeholder reports its accurate implementation status");
check(roles.includes("Administration access: {administrationAccessLabel}"), "roles page shows the current Administration access level");
check(roles.includes("Profile and assignment management"), "roles page reports management availability separately");
check(roles.includes("Elevated permission approvals"), "roles page reports elevated approval availability separately");
check(!roles.includes("You have read visibility only for this area"), "roles page replaces the generic read-only message");
check(roles.includes("member&apos;s assigned profile"), "JSX apostrophe in member assignment copy is escaped");
check(roles.includes("domain&apos;s canonical workflow"), "JSX apostrophe in domain permission copy is escaped");
check(participants.includes("getUserFacingWorkspaceError"), "IEAN participant errors use friendly access messaging");
check(!participants.includes("Missing V2 capability"), "IEAN page does not hardcode implementation-version errors");

console.log(`TTL workspace access messaging source regression: PASS (${assertions} assertions)`);
