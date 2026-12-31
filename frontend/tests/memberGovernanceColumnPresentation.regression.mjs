import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (relative) => fs.readFileSync(path.join(root, relative), "utf8");

const membersSource = read("src/app/workspace/[workspaceId]/members/page.tsx");
const backendMembersSource = read("../backend/app/api/routes/members_v2.py");
const backendRolesSource = read("../backend/app/api/routes/roles_v2.py");

const governanceCellStart = membersSource.indexOf('<th className="px-3 py-3">Governance</th>');
assert.notEqual(governanceCellStart, -1, "Members registry exposes the Governance column");

const governanceCell = membersSource.slice(
  governanceCellStart,
  membersSource.indexOf("</td></tr>)}</tbody></table>", governanceCellStart),
);
assert.ok(governanceCell.length > 0, "Governance cell can be inspected");

assert.match(
  governanceCell,
  /member\.membership_status === "revoked" \? \([\s\S]*?<\/span>\s*\)\s*:\s*\(/,
  "revoked memberships retain a neutral terminal state",
);
assert.match(governanceCell, /Edit identity \/ access/);
assert.match(governanceCell, />\s*Suspend\s*</);
assert.match(governanceCell, />\s*Reactivate\s*</);
assert.match(governanceCell, />\s*Revoke membership\s*</);

// The same reference-style actions must be present regardless of the current
// viewer's authority. Authority affects enabled/disabled state, never whether
// the Governance column is replaced by a different explanation card.
assert.match(governanceCell, /disabled=\{saving \|\| !canManage\}/);
assert.ok(
  (governanceCell.match(/disabled=\{saving \|\| !canManage\}/g) ?? []).length >= 3,
  "all member-management actions are disabled for unauthorized viewers",
);
assert.ok(
  (governanceCell.match(/title=\{!canManage \? governanceActionDisabledReason : undefined\}/g) ?? []).length >= 4,
  "each disabled action explains its authority requirement",
);
assert.match(governanceCell, /!canManage \?[\s\S]*?governanceActionDisabledReason/);
assert.match(membersSource, /Membership Manage is required\./);
assert.match(membersSource, /Administration: Administer is required\./);
assert.doesNotMatch(membersSource, /getMemberGovernanceFallback/);
assert.doesNotMatch(governanceCell, /Invitation proposal authority|Read-only governance view|Governance authority unavailable/);

// Existing authority remains the sole gate for edit and lifecycle interactions.
assert.match(
  membersSource,
  /const canManage = Boolean\([\s\S]*?capabilities\?\.includes\("membership\.manage"\)[\s\S]*?elevated_actions\?\.some\(\(\[domain, action\]\) => domain === "administration" && action === "administer"\)/,
);
assert.match(membersSource, /{selectedMember && canManage \?/);

// Canonical owners receive effective Administration: Administer from their
// validated baseline, but their immutable base assignment is never replaceable.
assert.match(membersSource, /const selectedMemberHasImmutableOwnerBaseline = Boolean\(/);
assert.match(membersSource, /workspace_owner_v1", "workspace_owner_v2", "customer_pre_subscription_v2/);
assert.match(membersSource, /The canonical Workspace Owner access baseline is immutable/);
assert.match(membersSource, /disabled=\{selectedMemberHasImmutableOwnerBaseline \|\| editAccessSubmitting/);
assert.match(membersSource, /if \(selectedMemberHasImmutableOwnerBaseline\)/);
assert.match(membersSource, /async function handleRequestMemberElevatedPermission\(\) \{\s*if \(!workspaceId \|\| !selectedMember \|\| !canManage\) return;/);
assert.match(membersSource, /selectedMemberHasImmutableOwnerBaseline &&/);
assert.match(
  governanceCell,
  /disabled=\{saving \|\| !canManage \|\| member\.user_id === user\.id\}/,
  "owners cannot suspend their own workspace membership",
);
assert.match(membersSource, /You cannot suspend your own workspace membership/);
assert.match(
  governanceCell,
  /disabled=\{saving \|\| !canManage \|\| member\.user_id === user\.id\}/,
  "self-suspension is disabled without disabling other member lifecycle actions",
);

// The effective owner authorization is supplied by canonical baseline resolution,
// while the member's immutable owner base-access matrix remains protected.
assert.match(membersSource, /const selectedMemberHasImmutableOwnerBaseline = Boolean\(/);
assert.match(membersSource, /\["workspace_owner_v1", "workspace_owner_v2", "customer_pre_subscription_v2"\]/);
assert.match(membersSource, /The canonical Workspace Owner access baseline is immutable/);
assert.match(membersSource, /disabled=\{selectedMemberHasImmutableOwnerBaseline \|\| editAccessSubmitting/);
assert.match(membersSource, /!editElevatedActions\.includes\(editElevatedAction\)/);
assert.match(membersSource, /selectedMemberHasImmutableOwnerBaseline &&/);

// Invitation proposals remain a separate, lower-risk workflow.
assert.match(membersSource, /const canProposeInvitations = Boolean\([\s\S]*?capabilities\?\.includes\("membership\.manage"\)/);
assert.match(membersSource, /{canProposeInvitations && canInviteByPlan \?/);
assert.match(membersSource, /Create invitation proposal/);
assert.match(membersSource, /handleRevokeInvite\(invite\)/);

// Backend remains authoritative, even if a frontend regression occurs.
assert.match(backendMembersSource, /_ADMINISTER_MEMBERS = require_v2_elevated_permission\("administration", "administer"\)/);
assert.match(backendMembersSource, /def update_workspace_member_identity_v2\([\s\S]*?_administer: V2WorkspaceAuthorization = Depends\(_ADMINISTER_MEMBERS\)/);
assert.match(backendMembersSource, /def update_workspace_member_lifecycle_v2\([\s\S]*?_administer: V2WorkspaceAuthorization = Depends\(_ADMINISTER_MEMBERS\)/);
assert.match(backendMembersSource, /def revoke_workspace_member_v2\([\s\S]*?_administer: V2WorkspaceAuthorization = Depends\(_ADMINISTER_MEMBERS\)/);
assert.match(backendMembersSource, /def replace_workspace_member_access_v2\([\s\S]*?_administer: V2WorkspaceAuthorization = Depends\(_ADMINISTER_MEMBERS\)/);
assert.match(backendMembersSource, /def request_workspace_member_elevated_permission_v2\([\s\S]*?_administer: V2WorkspaceAuthorization = Depends\(_ADMINISTER_MEMBERS\)/);

// A Workspace Administrator's delegated approval remains independent, with
// canonical baseline and separation-of-duties checks.
assert.match(backendRolesSource, /def _require_workspace_administrator_decision_authority/);
assert.match(backendRolesSource, /_require_workspace_administrator_decision_authority\(db, workspace_id=workspace_id, user_id=access\.user_id\)/);
assert.match(backendRolesSource, /_reject_self_or_beneficiary_decision\(/);
assert.match(backendRolesSource, /Only an active Workspace Administrator with workspace-wide Administration Operating access may decide elevated permission requests\./);

console.log("TTL Members Governance action-layout and authorization-boundary regression: PASS");
