import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const read = (relative) => fs.readFileSync(path.join(root, relative), 'utf8');
const route = read('backend/app/api/routes/investigation_center_v2.py');
const service = read('backend/app/services/investigation_center_v2/services/evidence_coordination.py');
const auth = read('backend/app/api/authorization_v2_deps.py');
const workbench = read('frontend/src/components/institutional-investigation-v2/governance/EvidenceCoordinationWorkbench.tsx');
const api = read('frontend/src/lib/institutional-investigation-v2-api.ts');
const resolver = read('backend/app/services/authorization_v2/member_access_resolver.py');
const inventory = JSON.parse(read('backend/app/services/authorization_v2/route_policy_inventory.json'));

let assertions = 0;
function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
  process.stdout.write(`PASS | ${message}\n`);
}

check(route.includes('scope_kind="investigation"') && route.includes('resource_kind="investigation"') && route.includes('resource_id_parameter="investigation_id"'), 'Derived Artifact approval dependency is bound to the exact investigation route parameter');
check(/def approve_derived_artifact_registration_request\([\s\S]*?Depends\(_IIS_DERIVED_EVIDENCE_APPROVE\)[\s\S]*?\):/.test(route), 'Artifact approval route uses the scoped elevated approval dependency');
check(/def approve_derived_artifact_registration_request\([\s\S]*?Depends\(_IIS_DERIVED_EVIDENCE_RESOURCE_BASE\)[\s\S]*?\):/.test(route), 'Artifact approval route also enforces the exact investigation-scoped IIS base access boundary');
const approvalRoute = route.match(/def approve_derived_artifact_registration_request\([\s\S]*?\n\n@router\./)?.[0] || '';
check(Boolean(approvalRoute) && !approvalRoute.includes('_IIS_APPROVE_ACTION'), 'Artifact approval route no longer requires the generic workspace-wide IIS approve action');
check(route.includes('def get_derived_artifact_approval_access_context') && route.includes('def request_derived_artifact_approval_access'), 'Read projection and self-service case approval request routes are registered');
check(/def get_derived_artifact_approval_access_context\([\s\S]*?Depends\(_IIS_DERIVED_EVIDENCE_RESOURCE_BASE\)[\s\S]*?\):/.test(route) && /def request_derived_artifact_approval_access\([\s\S]*?Depends\(_IIS_DERIVED_EVIDENCE_RESOURCE_BASE\)[\s\S]*?\):/.test(route), 'Reviewer access projection and request endpoints respect explicit investigation-level No Access grants');
check(route.includes('class DerivedArtifactApprovalAccessRequest(_StrictRequest)') && route.includes('reason: str = Field(min_length=16, max_length=4000)'), 'Approval-access request requires a bounded, substantive rationale');
check(route.includes('_IIS_DERIVED_EVIDENCE_RESOURCE_BASE') && route.includes('require_v2_resource_domain_access') && route.includes('resource_id_parameter="investigation_id"'), 'Approval access reads and writes enforce exact investigation-level base access, including explicit No Access overrides');
check(route.includes('membership_id=int(authorization.membership.id)') && route.includes('assignment_id=int(authorization.effective_access.assignment_id)'), 'Request route binds the request to the authenticated member and active V2 assignment');
check(service.includes('case_action_is_permitted') && service.includes('action="APPROVE_DERIVED_EVIDENCE"'), 'Read-only access projection uses non-auditing case eligibility without attempting producer management');
check(service.includes('self._access(') && service.includes('action="APPROVE_DERIVED_EVIDENCE"'), 'Permission request is protected by an audited and locked case-level Reviewer authorization decision');
check(service.includes('WorkspaceAccessScopeAssignment') && service.includes('WorkspaceDomainAccessGrant') && service.includes('WorkspaceElevatedPermissionGrant'), 'Permission request creates only existing Authorization V2 scope/base/elevated grant records');
check(service.includes('scope_kind="investigation"') && service.includes('resource_kind="investigation"') && service.includes('resource_id=str(investigation_id)'), 'New grants are bound to the exact investigation resource');
check(service.includes('status="pending_approval"') && service.includes('event_type="DERIVED_ARTIFACT_APPROVAL_ACCESS_REQUESTED"'), 'New elevated approval grant remains pending and creates an IIS audit event');
check(service.includes('never stronger') && service.includes('rank[existing_level] > rank[base_level]'), 'Scoped IIS base level cannot exceed the actor current workspace IIS base level');
check(service.includes('workspace_base_grant.expires_at') && service.includes('workspace_base_scope.expires_at') && service.includes('approval_expires_at'), 'Investigation-scoped base and approval grants cannot outlive the active workspace IIS grant, scope or assignment');
check(service.includes('resource_scoped_actions') && service.includes('investigation_granted'), 'UI projection distinguishes exact scoped authorization from workspace-wide grants');
check(resolver.includes('resource_scoped_actions.add((domain, action, *resource_key[1:]))'), 'Existing resolver stores investigation-scoped elevated actions separately from workspace capabilities');
check(api.includes('async getDerivedArtifactApprovalAccessContext') && api.includes('async requestDerivedArtifactApprovalAccess'), 'Frontend API client exposes both permission projection and self-service request operations');
check(workbench.includes('derivedArtifactApprovalAccess?.can_manage_derived_evidence !== true'), 'Producer context is not requested unless the case actor can manage derived evidence');
check(workbench.includes('api.getDerivedArtifactRegistrationContext(context, inputLinkIds, artifactType)'), 'Case Lead/Case Manager producer and methodology resolution remains available');
check(workbench.includes('api.requestDerivedArtifactApprovalAccess(context'), 'Eligible Reviewer can request case-scoped approval access');
check(workbench.includes('derivedArtifactApprovalAccess?.can_approve_derived_evidence === true'), 'Approval UI is rendered only after current case eligibility and an active approval grant are resolved');
check(workbench.includes('approval_access_status === "PENDING_APPROVAL"'), 'UI distinguishes a pending permission request from an active approval grant');
check(workbench.includes('derivedArtifactApprovalAccessRefreshVersion') && workbench.includes('setDerivedArtifactApprovalAccessRefreshVersion((value) => value + 1)'), 'Refresh registers also re-resolves scoped approval after an administrator approves the pending grant');
check(/setDerivedArtifactApprovalAccess\(null\);[\s\S]{0,180}api\.getDerivedArtifactApprovalAccessContext\(context\)/.test(workbench), 'Previous investigation approval projection is cleared before resolving permissions for a changed case');
check(!/api\.getDerivedArtifactRegistrationContext\(context, inputLinkIds, artifactType\)[\s\S]{0,120}?\}, \[activeStep, context\.workspaceId/.test(workbench), 'Producer-context fetch is no longer unconditional for every Reviewer visiting Derived Artifacts');
const approvalRow = inventory.routes.find((row) => row.endpoint === 'approve_derived_artifact_registration_request');
check(approvalRow?.dependency_aliases?.includes('_IIS_DERIVED_EVIDENCE_APPROVE') && !approvalRow?.dependencies?.includes('_IIS_APPROVE_ACTION'), 'Route inventory captures the scoped elevated approval contract');
check(approvalRow?.minimum_level === 'read_only' && approvalRow?.dependency_scope === 'mixed', 'Route inventory reflects workspace read access plus exact investigation-scoped elevated approval');
check(inventory.routes.some((row) => row.endpoint === 'request_derived_artifact_approval_access' && row.method === 'POST'), 'Route inventory records the case-scoped access request endpoint');
check(inventory.route_registration_count === 553 && inventory.unique_method_path_count === 549, 'Route inventory totals include the two approval-access endpoints');

console.log(`IIS-04 scoped Derived Artifact approval regression: PASS\nAssertions: ${assertions}\nScope: source-contract only; live browser, API, authorization workflow and database acceptance remain separate.`);
