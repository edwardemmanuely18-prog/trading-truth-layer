import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (relative) => fs.readFileSync(path.join(root, relative), "utf8");
let assertions = 0;
function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
}

const administration = read("src/app/workspace/[workspaceId]/administration/page.tsx");
const participants = read("src/app/workspace/[workspaceId]/administration/participants/page.tsx");
const roles = read("src/app/workspace/[workspaceId]/roles/page.tsx");
const shell = read("src/components/administration-v2/IEANControlShell.tsx");
const failureNotice = read("src/components/WorkspaceRequestFailureNotice.tsx");
const accessNotice = read("src/components/WorkspaceAccessNotice.tsx");

for (const [name, source] of [["Administration", administration], ["Participants", participants]]) {
  check(source.includes("WorkspaceRequestFailureNotice"), `${name} uses the shared request-failure presenter`);
  check(source.includes("resolveWorkspaceAccessError"), `${name} classifies structured authorization denials`);
  check(source.includes("WorkspaceAccessNotice"), `${name} reserves access notice for classified authorization failures`);
  check(source.includes("onRetry={() => void"), `${name} exposes a retry path for request failures`);
}
check(administration.includes("setRequestFailures(failures)"), "Administration preserves partial-load failure objects and area context");
check(administration.includes("return failures.length === 0 && accessFailures.length === 0"), "Administration does not report a refresh as successful when any request failed");
check(participants.includes("setRequestFailure(access ? null : failure)"), "Participants preserves the original failure object for classification");
check(failureNotice.includes("fallbackMessage?: string"), "shared request notice accepts area-specific fallback copy");
check(failureNotice.includes("onRetry?: () => void"), "shared request notice supports caller-owned retry actions");
check(failureNotice.includes("resolveWorkspaceAccessError(error)"), "shared request notice distinguishes explicit access denial");
check(failureNotice.includes('state: "service_unavailable"'), "network and 5xx failures use the neutral service state");
check(accessNotice.includes("Access restricted"), "access-restricted presenter remains separate from service failure presentation");
check(shell.includes('label: "Roles & Permissions"'), "IEAN administration navigation includes Roles and Permissions");
check(roles.includes('aria-label="Administration workspace navigation"'), "Roles page provides reciprocal navigation to Administration surfaces");
check(roles.includes("members.find((member) => member.membership_id === membershipId)"), "current actor is resolved only by matching the authenticated membership ID");
check(roles.includes("Current actor and assignment context"), "Roles page presents explicit current actor and assignment context");
check(roles.includes("currentActorMembership.access.profile?.profile_name"), "actor role context uses the returned access profile rather than a guessed legacy role");
check(roles.includes("Assignment #${currentActorMembership.access.assignment_id}"), "actor assignment identity and version are preserved in the UI");
check(roles.includes("const actorLabel = useCallback"), "audit actor labels are resolved from the workspace member directory");
check(roles.includes("User #${userId}"), "unmatched audit actors retain a stable user-ID fallback");
check(roles.includes("Requested by {actorLabel(grant.requested_by_user_id)}"), "elevated-grant requester is shown with resolved actor context");
check(roles.includes("Created by {actorLabel(entry.created_by_user_id)}"), "assignment creator is shown with resolved actor context");
check(roles.includes("authorizationStatusError"), "authorization status lookup failure remains a separate state");
check(roles.includes("authorizationAccessFailure"), "confirmed authorization denial remains separate from lookup failure");
check(roles.includes("Retry status check"), "failed authorization status lookup retains retry action");
check(roles.includes('entitlementKey="feature.administration.page.roles_permissions.access"'), "existing Roles entitlement gate is preserved");
check(participants.includes("without granting workspace membership"), "external participant identity remains separate from internal workspace membership");

console.log(`Administration, Participants and Roles regression: PASS (${assertions} assertions)`);
