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
const helperSource = read("src/lib/workspace-access-messaging.ts");
const rolesSource = read("src/app/workspace/[workspaceId]/roles/page.tsx");
const noticeSource = read("src/components/WorkspaceAccessNotice.tsx");
let assertions = 0;

function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
}

function compileCommonJs(source, fileName) {
  const result = ts.transpileModule(source, {
    fileName,
    reportDiagnostics: true,
    compilerOptions: {
      target: ts.ScriptTarget.ES2020,
      module: ts.ModuleKind.CommonJS,
      jsx: ts.JsxEmit.ReactJSX,
      strict: true,
    },
  });
  const errors = (result.diagnostics ?? []).filter((item) => item.category === ts.DiagnosticCategory.Error);
  assert.equal(errors.length, 0, `${fileName} transpiles without syntax/type-syntax diagnostics`);
  return result.outputText;
}

// Compile and exercise the existing shared access classifier, rather than duplicating its rules.
const helperCompiled = compileCommonJs(helperSource, "workspace-access-messaging.ts");
const helperSandbox = { exports: {} };
vm.runInNewContext(helperCompiled, helperSandbox, { timeout: 1000 });
const messaging = helperSandbox.exports;

const ordinaryNetworkFailures = [
  new TypeError("Failed to fetch"),
  new Error("Network request failed"),
  { status: 503, message: "Service Unavailable", payload: { code: "service_unavailable" } },
  { status: 502, message: "Bad Gateway", payload: { code: "upstream_service_error" } },
];
for (const failure of ordinaryNetworkFailures) {
  check(messaging.resolveWorkspaceAccessError(failure) === null, "ordinary network/5xx failure is not classified as an authorization denial");
}
check(
  messaging.resolveWorkspaceAccessError({ payload: { code: "workspace_domain_access_denied", domain: "administration", required_level: "operating", actual_level: "read_only" } })?.kind === "domain_access",
  "a genuine structured domain-access denial remains classified as access restricted",
);
check(
  messaging.resolveWorkspaceAccessError({ payload: { code: "missing_workspace_capability", capability: "membership.manage" } })?.kind === "capability",
  "a genuine structured capability denial remains classified as access restricted",
);

// Compile the exact presentation helpers from the Roles & Permissions page and exercise case variants.
const helperNames = ["statusClass", "normalizeAccessLevelForDisplay"];
const sourceFile = ts.createSourceFile("roles-page.tsx", rolesSource, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
const declarations = sourceFile.statements.filter((statement) =>
  ts.isFunctionDeclaration(statement) && statement.name && helperNames.includes(statement.name.text),
);
check(declarations.length === helperNames.length, "Roles & Permissions page contains both presentation-normalization helpers");
const helperOnlySource = declarations.map((node) => node.getText(sourceFile)).join("\n") +
  "\nexports.statusClass = statusClass; exports.normalizeAccessLevelForDisplay = normalizeAccessLevelForDisplay;";
const roleHelpersSandbox = { exports: {} };
vm.runInNewContext(compileCommonJs(helperOnlySource, "roles-presentation-helpers.ts"), roleHelpersSandbox, { timeout: 1000 });
const roleHelpers = roleHelpersSandbox.exports;
check(roleHelpers.statusClass("ACTIVE").includes("emerald"), "uppercase ACTIVE status receives the active status treatment");
check(roleHelpers.statusClass("PUBLISHED").includes("emerald"), "uppercase PUBLISHED status receives the published status treatment");
check(roleHelpers.statusClass("DRAFT").includes("amber"), "uppercase DRAFT status receives the draft status treatment");
check(roleHelpers.statusClass("REVOKED").includes("slate"), "uppercase REVOKED status receives the inactive/retired status treatment");
check(roleHelpers.statusClass("UNRECOGNIZED_STATE").includes("slate"), "unknown statuses use a neutral treatment rather than implying a positive state");
check(roleHelpers.normalizeAccessLevelForDisplay("OPERATING") === "operating", "uppercase OPERATING access value is displayed consistently");
check(roleHelpers.normalizeAccessLevelForDisplay("READ_ONLY") === "read_only", "uppercase READ_ONLY access value is displayed consistently");
check(roleHelpers.normalizeAccessLevelForDisplay("NO_ACCESS") === "no_access", "uppercase NO_ACCESS access value is displayed consistently");
check(roleHelpers.normalizeAccessLevelForDisplay("unexpected") === null, "unrecognized access values are not silently mapped to a grant");

// Verify the authorization-status endpoint failure is no longer swallowed as null.
check(!rolesSource.includes("api.getWorkspaceAuthorizationV2(workspaceId).catch(() => null)"), "failed authorization-status lookups are no longer swallowed");
check(rolesSource.includes("authorizationStatusError"), "Roles & Permissions retains a distinct service/status error state");
check(rolesSource.includes("authorizationAccessFailure"), "Roles & Permissions keeps structured access denials separate from service errors");
check(rolesSource.includes("Access status temporarily unavailable"), "ordinary status lookup failures receive a service-error experience");
check(rolesSource.includes("Retry status check"), "service-error experience offers a retry action");
check(rolesSource.includes('role="alert" aria-live="assertive"'), "service/status failure is presented as an accessible alert");
check(rolesSource.includes("{authorizationAccessFailure ? ("), "the authorization notice renders only for a structured access failure");
check(rolesSource.includes("{authorizationStatusError ? ("), "a service failure uses the separate non-authorization status notice");
check(noticeSource.includes("Access restricted"), "the shared access notice remains reserved for classified access failures");

// Authorization assignments, permissions, and server enforcement are not modified by this frontend-only patch.
check(rolesSource.includes('api.assignWorkspaceAccessProfileV2(workspaceId, Number(assignUserId)'), "existing assignment operation remains present");
check(rolesSource.includes("api.approveWorkspaceElevatedPermissionV2"), "existing elevated-approval operation remains present");
check(rolesSource.includes("api.revokeWorkspaceElevatedPermissionV2"), "existing elevated-revocation operation remains present");

console.log(`TTL Roles & Permissions status and service-failure regression: PASS (${assertions} assertions)`);
