import inspect
from app.api.routes.invites import router as invite_accept_router, workspace_invites_router
from app.api.routes.members_v2 import router as members_router


def test_members_v2_routes_cover_registry_lifecycle_access_and_history():
    paths = {route.path for route in members_router.routes}
    assert "/workspaces/{workspace_id}/members" in paths
    assert "/workspaces/{workspace_id}/members/{user_id}" in paths
    assert "/workspaces/{workspace_id}/members/{user_id}/lifecycle" in paths
    assert "/workspaces/{workspace_id}/members/{user_id}/access" in paths
    assert "/workspaces/{workspace_id}/members/{user_id}/history" in paths
    self_request_routes = [route for route in members_router.routes if route.path == "/workspaces/{workspace_id}/members/me/elevated-permissions"]
    assert {tuple(sorted(route.methods or [])) for route in self_request_routes} == {("GET",), ("POST",)}
    for self_request_route in self_request_routes:
        assert "user_id" not in inspect.signature(self_request_route.endpoint).parameters


def test_invite_acceptance_and_workspace_invite_routes_are_split():
    assert {route.path for route in invite_accept_router.routes} == {"/invites/accept"}
    paths = {route.path for route in workspace_invites_router.routes}
    assert "/workspaces/{workspace_id}/invites" in paths
    assert "/workspaces/{workspace_id}/invites/{invite_id}/revoke" in paths


def test_v2_member_and_invite_routers_precede_legacy_workspace_router():
    from pathlib import Path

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


def test_self_ptl_approval_routes_require_ptl_operating_not_administration_members():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "app" / "api" / "routes" / "members_v2.py").read_text(encoding="utf-8")
    route_block = source.split('@router.get("/workspaces/{workspace_id}/members/me/elevated-permissions")', 1)[1]
    route_block = route_block.split('@router.get("/workspaces/{workspace_id}/members/{user_id}/history")', 1)[0]
    assert route_block.count('require_v2_operating_domain_access("public_trust_layer")') == 2
    assert 'feature.administration.page.members.access' not in route_block
    assert 'administration:members' not in route_block