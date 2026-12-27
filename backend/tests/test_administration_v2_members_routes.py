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


def test_direct_manual_access_replacement_is_disabled_in_favor_of_profiles():
    from app.api.routes.members_v2 import replace_workspace_member_access_v2

    source = inspect.getsource(replace_workspace_member_access_v2)
    assert "Direct manual access-matrix replacement is disabled" in source
    assert "Existing access assignments and grants remain unchanged" in source
    assert "retire_assignment(db, previous" not in source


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

    assert 'WorkspaceMembership.membership_status.in_(["active", "suspended"])' in invite_create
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
    assert "revoked_at=v_membership_revoked_at" in migration
    assert "updated_by_user_id=v_user_id" in migration
    assert "'seat_required',(NOT v_membership_exists OR v_membership_status='revoked')" in migration
