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
const noticeSource = read("src/components/WorkspaceAccessNotice.tsx");
const affectedSourceFiles = [
  "src/lib/workspace-access-messaging.ts",
  "src/components/WorkspaceAccessNotice.tsx",
  "src/app/workspace/[workspaceId]/evidence-acquisition/page.tsx",
  "src/app/workspace/[workspaceId]/administration/page.tsx",
  "src/app/workspace/[workspaceId]/roles/page.tsx",
  "src/app/workspace/[workspaceId]/administration/participants/page.tsx",
];

const compiled = ts.transpileModule(helperSource, {
  compilerOptions: {
    target: ts.ScriptTarget.ES2020,
    module: ts.ModuleKind.CommonJS,
    strict: true,
  },
});
assert.equal(compiled.diagnostics?.filter((item) => item.category === ts.DiagnosticCategory.Error).length ?? 0, 0);
const sandbox = { exports: {} };
vm.runInNewContext(compiled.outputText, sandbox, { timeout: 1000 });
const messaging = sandbox.exports;
let assertions = 1;
function check(condition, label) {
  assert.ok(condition, label);
  assertions += 1;
}

for (const relative of affectedSourceFiles) {
  const source = read(relative);
  const result = ts.transpileModule(source, {
    fileName: relative,
    reportDiagnostics: true,
    compilerOptions: {
      target: ts.ScriptTarget.ES2020,
      module: ts.ModuleKind.ESNext,
      jsx: ts.JsxEmit.ReactJSX,
      strict: true,
    },
  });
  const syntaxErrors = (result.diagnostics ?? []).filter((item) => item.category === ts.DiagnosticCategory.Error);
  check(syntaxErrors.length === 0, `${relative} TypeScript/TSX syntax transpiles without errors`);
}

// Domain access uses structured levels and a human-readable domain label.
const domainFailure = messaging.resolveWorkspaceAccessError({
  payload: {
    code: "workspace_domain_access_denied",
    domain: "administration",
    required_level: "read_only",
    actual_level: "no_access",
  },
});
check(domainFailure?.kind === "domain_access", "domain denial is classified");
check(domainFailure.domain === "Administration", "domain key is humanized");
check(domainFailure.requiredLevel === "read_only" && domainFailure.actualLevel === "no_access", "domain levels are retained");
check(messaging.getUserFacingWorkspaceError({ payload: { code: "workspace_domain_access_denied", domain: "administration", required_level: "read_only", actual_level: "no_access" } }, "fallback").includes("No access"), "domain copy shows current access");

// Capability errors are parsed from direct payloads, raw message strings, and nested JSON detail.
const participantFailure = messaging.resolveWorkspaceAccessError({
  message: "Missing V2 capability: iean.participant.read",
});
check(participantFailure?.kind === "capability", "legacy capability text is normalized");
check(participantFailure.area === "the external participant register", "IEAN capability maps to its area");
const nestedCapability = messaging.resolveWorkspaceAccessError({
  message: JSON.stringify({ detail: { code: "missing_workspace_capability", capability: "iean.request.read" } }),
});
check(nestedCapability?.kind === "capability", "nested JSON capability denial is parsed");
check(nestedCapability.area === "IEAN evidence requests", "IEAN request capability is mapped");
const participantCopy = messaging.getUserFacingWorkspaceError({ message: "Missing V2 capability: iean.participant.read" }, "fallback");
check(!/V2|iean\.participant|capability\s*:/i.test(participantCopy), "technical capability identifier is not exposed");
check(participantCopy.includes("external participant register"), "capability copy explains the affected area");

// Elevated authority is distinct from ordinary workspace access.
const elevated = messaging.resolveWorkspaceAccessError({ payload: { code: "elevated_permission_denied", action: "approve", required_actor: "Administration Approver" } });
check(elevated?.kind === "elevated_authority", "elevated authority denial is classified separately");
check(messaging.getUserFacingWorkspaceError({ payload: { code: "actor_capability_denied", action: "publish" } }, "fallback").includes("authorized workspace administrator"), "authority copy identifies the proper escalation");

// IIS case governance preserves separation-of-duties and case-assignment guidance.
const iisSeparation = messaging.resolveWorkspaceAccessError({ payload: {
  code: "iis_case_access_denied",
  reason_code: "SEPARATION_OF_DUTIES_VIOLATION",
  action: "VERIFY_PRESERVATION",
  required_actor: "An eligible independent Reviewer",
  changes_applied: false,
  audit_recorded: true,
} });
check(iisSeparation?.kind === "iis_case_access", "IIS case denial is classified separately");
check(iisSeparation.reason === "separation_of_duties", "IIS separation of duties reason is retained");
const iisCopy = messaging.getWorkspaceAccessErrorMessage(iisSeparation);
check(iisCopy.title === "Independent review is restricted", "IIS copy names independent review restriction");
check(iisCopy.nextStep.includes("Case Manager"), "IIS copy directs the user to the Case Manager");
const assignment = messaging.resolveWorkspaceAccessError({ payload: { code: "iis_case_access_denied", reason_code: "NO_ACTIVE_CASE_ASSIGNMENT" } });
check(assignment.reason === "inactive_assignment", "IIS inactive assignment is distinguished");
const scope = messaging.resolveWorkspaceAccessError({ payload: { code: "iis_case_access_denied", reason_code: "ROLE_CLEARANCE_OR_SCOPE_NOT_PERMITTED" } });
check(scope.reason === "assignment_or_scope", "IIS clearance and scope denial is distinguished");
const purpose = messaging.resolveWorkspaceAccessError({ payload: { code: "iis_case_access_denied", reason_code: "ACCESS_PURPOSE_TOO_SHORT" } });
check(purpose.reason === "purpose_validation", "IIS purpose validation is not mislabeled as authorization");
const unsafeNext = messaging.resolveWorkspaceAccessError({ payload: { code: "iis_case_access_denied", reason_code: "SEPARATION_OF_DUTIES_VIOLATION", next_step: "Missing V2 capability: iis.case.review" } });
check(!/V2|capability\s*:/i.test(unsafeNext.nextStep), "technical backend next-step copy is replaced with safe guidance");

// Inactive membership is not represented as a permission or capability failure.
const inactive = messaging.resolveWorkspaceAccessError({ payload: { code: "workspace_membership_inactive", workspace_name: "Internal Workspace" } });
check(inactive?.kind === "membership_inactive", "inactive membership is classified separately");
check(messaging.getWorkspaceAccessErrorMessage(inactive).title === "Workspace membership is inactive", "membership copy is explicit");

// Billing and non-access errors must remain outside the workspace access taxonomy.
check(messaging.resolveWorkspaceAccessError({ payload: { code: "page_locked", upgrade_required: true } }) === null, "commercial page locks remain outside access banners");
check(messaging.resolveWorkspaceAccessError({ payload: { code: "entitlements_v2_disabled" } }) === null, "entitlement service state is not misclassified as a permission denial");
check(messaging.resolveWorkspaceAccessError(new Error("Network request failed")) === null, "network failures are not misclassified as access denials");
check(messaging.getUserFacingWorkspaceError(new Error("Network request failed"), "fallback") === "Network request failed", "ordinary network errors remain readable");
check(messaging.getUserFacingWorkspaceError({ message: "{\"detail\":{\"opaque\":true}}" }, "Safe fallback") === "Safe fallback", "raw JSON is never surfaced as ordinary error copy");

// Shared notice supports every classification and does not expose implementation-version language.
check(noticeSource.includes("failure.kind === \"domain_access\""), "notice renders domain access details");
check(noticeSource.includes("failure.kind === \"iis_case_access\""), "notice renders case governance restrictions");
check(noticeSource.includes("failure.requiredActor"), "case notice identifies the required eligible actor");
check(noticeSource.includes("Next step:"), "notice consistently provides a next step");
check(!/Missing V2 capability|Authorization grants do not include|iean\.participant\.read/i.test(noticeSource), "notice does not render technical capability strings");

// High-visibility routes use the shared classifier and visual notice.
const evidenceAcquisition = read("src/app/workspace/[workspaceId]/evidence-acquisition/page.tsx");
check(evidenceAcquisition.includes("resolveWorkspaceAccessError"), "Evidence Acquisition classifies access failures");
check(evidenceAcquisition.includes("<WorkspaceAccessNotice"), "Evidence Acquisition uses the shared notice");
check(!evidenceAcquisition.includes("console.error"), "expected request failures no longer trigger the development error overlay");
const ieanControlCenter = read("src/app/workspace/[workspaceId]/administration/page.tsx");
check(ieanControlCenter.includes("resolveWorkspaceAccessError"), "IEAN Control Center classifies access failures");
check(ieanControlCenter.includes("<WorkspaceAccessNotice"), "IEAN Control Center uses the shared notice");
check(!ieanControlCenter.includes("participantResult.reason.message"), "IEAN Control Center does not concatenate raw participant denial messages");
const roles = read("src/app/workspace/[workspaceId]/roles/page.tsx");
check(roles.includes("<WorkspaceAccessNotice"), "Roles & Permissions uses the shared notice");
const participants = read("src/app/workspace/[workspaceId]/administration/participants/page.tsx");
check(participants.includes("<WorkspaceAccessNotice"), "IEAN Participants uses the shared notice");

console.log(`TTL workspace access presentation standard regression: PASS (${assertions} assertions)`);
