import inspect
import json
from pathlib import Path

import pytest
from app.api.routes.invites import router as invite_accept_router, workspace_invites_router
from app.api.routes.members_v2 import router as members_router


def test_members_v2_routes_cover_registry_lifecycle_access_and_history():
    paths = {route.path for route in members_router.routes}
    assert "/workspaces/{workspace_id}/members" in paths
    assert "/workspaces/{workspace_id}/members/{user_id}" in paths
    assert "/workspaces/{workspace_id}/members/{user_id}/lifecycle" in paths
    assert "/workspaces/{workspace_id}/members/{user_id}/access" in paths
    assert "/workspaces/{workspace_id}/members/{user_id}/history" in paths
    elevated_routes = [route for route in members_router.routes if route.path == "/workspaces/{workspace_id}/members/{user_id}/elevated-permissions"]
    assert {tuple(sorted(route.methods or [])) for route in elevated_routes} == {("POST",)}
    assert all("user_id" in inspect.signature(route.endpoint).parameters for route in elevated_routes)


def test_member_domain_access_replacement_is_versioned_audited_and_scope_preserving():
    from app.api.routes.members_v2 import replace_workspace_member_access_v2
    from app.services.administration_v2 import membership_lifecycle

    source = inspect.getsource(replace_workspace_member_access_v2)
    paths = {route.path: route for route in members_router.routes}
    assert paths["/workspaces/{workspace_id}/members/{user_id}/access"].methods == {"PUT"}
    assert "payload.expected_assignment_id" in source
    assert "payload.expected_assignment_version" in source
    assert "exactly one entry for each of the nine domains" in source
    assert "preserved_scopes" in source
    assert "profile_version_id=previous_assignment.profile_version_id" in source
    assert "_reject_system_access_baseline_replacement" in source
    assert "retire_assignment(" in source
    assert "create_access_assignment(" in source
    assert "log_audit_event(" in source
    assert "workspace_member_access_matrix_changed" in source
    assert "elevated_permissions_require_fresh_approval" in source
    assert "system_access_profile_modified" in source
    assert "default_missing_domain_scopes=False" in source
    assert "member_access_scope_missing" in source
    assert '"domain_grant_expires_at":' in source
    assert "domain_grant_expires_at" in inspect.getsource(membership_lifecycle.normalize_scopes)
    assert "profile_version_id=profile_version_id" in inspect.getsource(membership_lifecycle.create_access_assignment)
    assert 'previous_matrix = previous_access.get("configured_domain_access")' in source
    serializer_source = inspect.getsource(membership_lifecycle.serialize_assignment)
    assert 'grant.status == "active"' in serializer_source
    assert "scope_effective and scope_not_expired and grant_not_expired" in serializer_source
    assert 'configured_domains[grant.domain_key] = grant.access_level' in serializer_source
    assert "configured_domain_access" in serializer_source


def test_member_domain_access_schema_requires_revision_preconditions_and_complete_matrix():
    from pydantic import ValidationError
    from app.schemas.administration_v2_members import WorkspaceMemberAccessReplace
    from app.services.administration_v2.access_catalog import DOMAIN_KEYS

    full_matrix = [{"domain": domain, "access_level": "read_only"} for domain in DOMAIN_KEYS]
    payload = WorkspaceMemberAccessReplace(
        expected_assignment_id=37,
        expected_assignment_version=1,
        domain_access=full_matrix,
        reason="Workspace owner reviewed and adjusted member operational access.",
    )
    assert payload.expected_assignment_id == 37
    assert len(payload.domain_access) == 9
    with pytest.raises(ValidationError):
        WorkspaceMemberAccessReplace(
            expected_assignment_id=37,
            expected_assignment_version=1,
            domain_access=full_matrix[:-1],
            reason="Workspace owner reviewed and adjusted member operational access.",
        )


def test_invite_acceptance_and_workspace_invite_routes_are_split():
    assert {route.path for route in invite_accept_router.routes} == {"/invites/accept"}
    paths = {route.path for route in workspace_invites_router.routes}
    assert "/workspaces/{workspace_id}/invites" in paths
    assert "/workspaces/{workspace_id}/invites/{invite_id}/revoke" in paths


def test_v2_member_and_invite_routers_precede_legacy_workspace_router():
    main_source = (Path(__file__).resolve().parents[1] / "app" / "main.py").read_text(encoding="utf-8")
    members_position = main_source.index('app.include_router(members_v2_router, prefix="/api")')
    invites_position = main_source.index('app.include_router(workspace_invites_router, prefix="/api")')
    legacy_position = main_source.index('app.include_router(workspaces_router, prefix="/api")')
    assert members_position < legacy_position
    assert invites_position < legacy_position


def test_invitation_serializer_never_returns_raw_token_unless_one_time_issued():
    from datetime import datetime
    from types import SimpleNamespace

    from app.api.routes.invites import serialize_invite

    invite = SimpleNamespace(
        id=4, workspace_id=8, email="member@example.test", status="pending",
        full_name="Member Example", organizational_designation=None, department=None,
        membership_description=None, configuration_version=2, invited_by_user_id=3,
        accepted_by_user_id=None, created_at=datetime(2026, 1, 1), sent_at=None,
        expires_at=datetime(2026, 1, 8), accepted_at=None, revoked_at=None,
    )
    listed = serialize_invite(invite)
    assert "token" not in listed
    assert listed["invitation_status"] == "pending_invitation"
    issued = serialize_invite(invite, issued_token="one-time-token")
    assert issued["token"] == "one-time-token"


def test_generic_member_elevated_permission_route_is_scope_bound_and_excludes_iis():
    source = (Path(__file__).resolve().parents[1] / "app" / "api" / "routes" / "members_v2.py").read_text(encoding="utf-8")
    post_route = next(
        route for route in members_router.routes
        if route.path == "/workspaces/{workspace_id}/members/{user_id}/elevated-permissions"
        and route.methods == {"POST"}
    )
    assert "user_id" in inspect.signature(post_route.endpoint).parameters
    assert "require_valid_elevated_permission(payload.domain, payload.action)" in source
    assert 'if domain == "iis":' in source
    assert "WorkspaceAccessScopeAssignment.id == payload.scope_assignment_id" in source
    assert 'WorkspaceDomainAccessGrant.access_level == "operating"' in source
    assert 'WorkspaceElevatedPermissionGrant.status.in_(["pending_approval", "active", "suspended"])' in source
    assert 'status="pending_approval"' in source
    assert 'metadata={"source": "members_v2_edit_identity_access", "assignment_preserved": True}' in source
    assert "assignment_preserved" in source and "existing_grants_mutated" in source
    assert "/members/me/elevated-permissions" not in source


def test_generic_member_elevated_permission_schema_requires_domain_action_scope_and_reason():
    from pydantic import ValidationError
    from app.schemas.administration_v2_members import WorkspaceMemberElevatedPermissionRequest

    request = WorkspaceMemberElevatedPermissionRequest(
        domain="public_trust_layer",
        action="approve",
        scope_assignment_id=123,
        reason="Independent PTL review duties for selected member.",
    )
    assert request.scope_assignment_id == 123
    with pytest.raises(ValidationError):
        WorkspaceMemberElevatedPermissionRequest(
            domain="public_trust_layer",
            action="approve",
            scope_assignment_id=0,
            reason="Valid reason, invalid scope identifier.",
        )


def test_ptl_publication_submission_remains_operating_while_approval_and_publish_remain_elevated():
    inventory_path = Path(__file__).resolve().parents[1] / "app/services/authorization_v2/route_policy_inventory.json"
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    routes = inventory["routes"]
    submit = next(row for row in routes if row.get("endpoint") == "post_ptl_publication_submit_review")
    approve = next(row for row in routes if row.get("endpoint") == "post_ptl_publication_approval")
    publish = next(row for row in routes if row.get("endpoint") == "post_ptl_publication_publish")
    assert submit["minimum_level"] == "operating"
    assert submit.get("elevated_action") is None
    assert approve["elevated_action"] == "approve"
    assert publish["elevated_action"] == "publish"


def test_revoked_membership_can_be_restored_only_by_accepting_a_fresh_invitation():
    backend = Path(__file__).resolve().parents[1]
    invites_source = (backend / "app" / "api" / "routes" / "invites.py").read_text(encoding="utf-8")
    lifecycle_source = (backend / "app" / "services" / "administration_v2" / "membership_lifecycle.py").read_text(encoding="utf-8")
    migration = (backend / "sql" / "billing_v2" / "batch_2_4_4_b1" / "02_allow_revoked_membership_reinvitation.sql").read_text(encoding="utf-8")

    invite_start = invites_source.index('@workspace_invites_router.post("/workspaces/{workspace_id}/invites")')
    invite_end = invites_source.index('@workspace_invites_router.post("/workspaces/{workspace_id}/invites/{invite_id}/revoke")', invite_start)
    invite_create = invites_source[invite_start:invite_end]

    assert ".with_for_update()" in invite_create
    assert "This identity already has an active workspace membership." in invite_create
    assert "This identity has a suspended workspace membership." in invite_create
    assert 'if current == "revoked" and target_status != "revoked"' in lifecycle_source
    assert "membership_inactive_requires_reactivation" in migration
    assert "v_membership_status='revoked'" in migration
    assert "membership_status='active'" in migration
    assert "membership_version=GREATEST(1, COALESCE(membership_version,1)) + 1" in migration
    assert "workspace_membership_reactivated_from_invite" in migration
    assert "membership_reactivated_from_revoked" in migration
    assert "revoked_at=NULL" not in migration
    assert "'revoked_at',v_membership_revoked_at" in migration
    assert "updated_by_user_id=v_user_id" in migration
    assert "'seat_required',(NOT v_membership_exists OR v_membership_status='revoked')" in migration


def test_workspace_owner_can_propose_and_revoke_invitation_without_elevated_administer():
    from app.api.routes.invites import create_workspace_invite_v2, revoke_workspace_invite_v2

    create_signature = inspect.signature(create_workspace_invite_v2)
    revoke_signature = inspect.signature(revoke_workspace_invite_v2)
    assert "access" in create_signature.parameters
    assert "_invite_entitlement" in create_signature.parameters
    assert "_administer" not in create_signature.parameters
    assert "access" in revoke_signature.parameters
    assert "_administer" not in revoke_signature.parameters

    invites_source = inspect.getsource(__import__("app.api.routes.invites", fromlist=["x"]))
    assert "_INVITE_ADMINISTER" not in invites_source
    # The independent decision boundary remains a Roles V2 responsibility.
    roles_source = (
        Path(__file__).resolve().parents[1] / "app" / "api" / "routes" / "roles_v2.py"
    ).read_text(encoding="utf-8")
    assert "def _require_workspace_administrator_decision_authority" in roles_source
    assert "Only an active Workspace Administrator with workspace-wide Administration Operating access may decide elevated permission requests." in roles_source
    assert "_reject_self_or_beneficiary_decision" in roles_source


def test_workspace_owner_administration_baseline_satisfies_elevated_request_guard_without_removing_it():
    from app.api.routes.members_v2 import request_workspace_member_elevated_permission_v2

    signature = inspect.signature(request_workspace_member_elevated_permission_v2)
    assert "_administer" in signature.parameters
    assert "_commercial_operation" in signature.parameters
    # The canonical owner-baseline resolver now provides this action to active
    # owners; the route retains its elevated guard and all request validation.
    source = inspect.getsource(__import__("app.api.routes.members_v2", fromlist=["x"]))
    assert "def _require_member_governance_authority" in source
    assert "MEMBERSHIP_ADMINISTER not in access.effective_access.capabilities" in source
    assert '("administration", "administer") not in access.effective_access.elevated_actions' in source
