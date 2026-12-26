from __future__ import annotations

from pathlib import Path
import re

ROOT = Path(__file__).parents[2]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"


def read_backend(path: str) -> str:
    return (BACKEND / path).read_text(encoding="utf-8")


def read_frontend(path: str) -> str:
    return (FRONTEND / path).read_text(encoding="utf-8")


def test_member_invitation_contract_requires_published_profile_without_overrides():
    schema = read_backend("app/schemas/administration_v2_members.py")
    invite_route = read_backend("app/api/routes/invites.py")
    assert "profile_version_id: int | None" in schema
    # Compatibility fields remain in the request schema; the route rejects them.
    assert "profile_overrides: list[DomainAccessInput]" in schema
    assert "create_invitation_profile_assignment(" in invite_route
    assert "A published access profile is required for new member invitations" in invite_route
    assert "Member-specific access overrides are disabled" in invite_route
    assert "Manual domain matrices are not accepted" in invite_route


def test_profile_invitation_service_requires_published_active_workspace_eligible_version():
    service = read_backend("app/services/administration_v2/access_profiles.py")
    start = service.index("def create_invitation_profile_assignment(")
    end = service.index("def list_member_access_assignments(", start)
    block = service[start:end]
    assert 'WorkspaceAccessProfileVersion.status == "published"' in block
    assert 'WorkspaceAccessProfile.status == "active"' in block
    assert 'WorkspaceAccessProfile.profile_type == "system"' in block
    assert 'WorkspaceAccessProfile.workspace_id == workspace_id' in block
    assert 'status="proposed"' in block
    assert 'status="pending_approval"' in block


def test_authenticated_acceptance_promotes_profile_snapshot_without_changing_definer_function():
    lifecycle = read_backend("app/services/administration_v2/membership_lifecycle.py")
    invites = read_backend("app/api/routes/invites.py")
    assert "profile_version_id=proposed.profile_version_id" in lifecycle
    assert "assignment_source=proposed.assignment_source" in lifecycle
    assert "activate_invitation_access(" in invites
    assert "ttl_accept_workspace_invite" in invites
    assert "hash_token(normalized_token)" in invites


def test_recipient_acceptance_page_uses_shared_v2_flow_and_only_clears_after_activation():
    page = read_frontend("src/components/administration-access-v2/invitations/WorkspaceInvitationAcceptance.tsx")
    canonical = read_frontend("src/app/invites/accept/page.tsx")
    assert "window.location.hash" in page
    assert "api.acceptWorkspaceInvite(token)" in page
    assert 'accepted.v2_access_activation !== "active"' in page
    assert "window.history.replaceState" in page
    assert "window.sessionStorage" in page
    assert "localStorage" not in page
    assert "membership_status !== \"active\"" in page
    assert "useAuth()" in page and "user?.email_verified !== true" in page
    assert "<WorkspaceInvitationAcceptance />" in canonical


def test_legacy_token_invitation_route_is_rebuilt_as_v2_compatibility_entry():
    page = read_frontend("src/app/invite/[token]/page.tsx")
    assert "useParams" in page
    assert "initialToken={token ?? null}" in page
    assert "WorkspaceInvitationAcceptance" in page
    assert "ttl_pending_invite_token" not in page
    assert 'router.replace("/invites/accept")' not in page


def test_both_invitation_routes_share_one_acceptance_implementation():
    canonical = read_frontend("src/app/invites/accept/page.tsx")
    legacy = read_frontend("src/app/invite/[token]/page.tsx")
    shared = read_frontend("src/components/administration-access-v2/invitations/WorkspaceInvitationAcceptance.tsx")
    assert "WorkspaceInvitationAcceptance" in canonical
    assert "WorkspaceInvitationAcceptance" in legacy
    assert "PENDING_INVITE_KEY = \"ttl_pending_invite_token\"" in shared
    assert "router.replace" in shared
    assert "encodeURIComponent(resolvedToken)" in shared


def test_invitation_acceptance_requires_verified_authenticated_identity_and_retains_token_on_failure():
    page = read_frontend("src/components/administration-access-v2/invitations/WorkspaceInvitationAcceptance.tsx")
    assert "if (!isAuthenticated)" in page
    assert "user?.email_verified !== true" in page
    assert "window.sessionStorage.removeItem(PENDING_INVITE_KEY)" in page
    assert page.index('accepted.v2_access_activation !== "active"') < page.index("window.sessionStorage.removeItem(PENDING_INVITE_KEY)")
    assert "The token has been retained for retry" in page
    assert "target=\"_blank\"" in page


def test_accept_invite_api_response_exposes_v2_activation_state():
    api = read_frontend("src/lib/api.ts")
    start = api.index("acceptWorkspaceInvite: async")
    block = api[start:start + 1200]
    assert "membership_status?: string" in block
    assert "access_assignment_version?: number" in block
    assert "v2_access_activation?:" in block


def test_elevated_decision_routes_are_registered_and_reasoned():
    routes = read_backend("app/api/routes/roles_v2.py")
    schema = read_backend("app/schemas/administration_v2_roles.py")
    for suffix in ("approve", "reject", "revoke"):
        assert f'@router.post("/workspaces/{{workspace_id}}/roles/elevated-permissions/{{grant_id}}/{suffix}")' in routes
    assert "class AccessElevatedDecisionInput" in schema
    assert "reason: str = Field(min_length=10, max_length=2000)" in schema


def test_elevated_approval_checks_active_membership_scope_expiry_base_access_and_separation_of_duties():
    routes = read_backend("app/api/routes/roles_v2.py")
    assert 'membership.membership_status != "active"' in routes
    assert 'assignment.status != "active"' in routes
    assert "scope_expiry and scope_expiry <= now" in routes
    assert "grant_expiry and grant_expiry <= now" in routes
    assert "WorkspaceDomainAccessGrant.scope_assignment_id == _scope.id" in routes
    assert 'WorkspaceDomainAccessGrant.access_level.in_(["read_only", "operating"])' in routes
    assert "An elevated permission cannot be approved without a matching active Read-only or Operating base grant" in routes
    assert "def _decision_reason(value: str) -> str" in routes
    assert "at least 10 non-whitespace characters" in routes
    assert "Separation of duties prohibits approving your own elevated permission request." in routes
    assert 'grant.status = "pending_approval"' not in routes


def test_elevated_decision_provenance_is_serialized_and_visible_in_roles_ui():
    model = read_backend("app/models/workspace_elevated_permission_grant.py")
    serializer = read_backend("app/services/administration_v2/membership_lifecycle.py")
    service = read_backend("app/services/administration_v2/access_profiles.py")
    page = read_frontend("src/app/workspace/[workspaceId]/roles/page.tsx")
    for field in ("decided_by_user_id", "decided_at", "decision_reason"):
        assert field in model
        assert field in serializer
        assert field in service
    assert "Approve" in page and "Reject" in page and "Revoke grant" in page
    assert "approveWorkspaceElevatedPermissionV2" in page
    assert "rejectWorkspaceElevatedPermissionV2" in page
    assert "revokeWorkspaceElevatedPermissionV2" in page


def test_elevated_decision_schema_is_additive_and_security_scope_is_unchanged():
    sql_dir = BACKEND / "app/services/administration_v2/sql"
    preflight = (sql_dir / "003_batch4_elevated_governance_preflight.sql").read_text(encoding="utf-8").lower()
    schema = (sql_dir / "003_batch4_elevated_governance_schema.sql").read_text(encoding="utf-8").lower()
    postcheck = (sql_dir / "003_batch4_elevated_governance_postcheck.sql").read_text(encoding="utf-8").lower()
    assert "batch4_preflight=pass" in preflight
    assert "add column if not exists" in schema
    for field in ("decided_by_user_id", "decided_at", "decision_reason"):
        assert field in schema and field in postcheck
    assert "conkey <> array[v_source_attnum]::smallint[]" in schema
    assert "confkey <> array[v_user_id_attnum]::smallint[]" in schema
    assert "confdeltype <> 'n'" in schema
    assert "c.confdeltype = 'n'" in postcheck
    for source in (preflight, schema, postcheck):
        statements = re.sub(r"--.*?$", "", source, flags=re.MULTILINE)
        assert "enable row level security" not in statements
        assert "force row level security" not in statements
        assert "grant " not in statements
        assert "revoke " not in statements
        assert "audit_events" not in statements
        assert "iean" not in statements


def test_members_page_profile_picker_requires_profile_and_shows_read_only_matrix():
    page = read_frontend("src/app/workspace/[workspaceId]/members/page.tsx")
    assert "api.listWorkspaceAccessProfilesV2(workspaceId)" in page
    assert 'version.status === "published"' in page
    assert "profile_version_id: selectedInviteProfileVersion?.version.id" in page
    assert "profile_overrides: []" in page
    assert "domain_access: []" in page
    assert "selectedInviteProfileVersion?.version.domain_access" in page
    assert "profileOverrides" not in page


def test_profile_assignment_is_not_misrepresented_as_the_authorization_verdict():
    roles_page = read_frontend("src/app/workspace/[workspaceId]/roles/page.tsx")
    roles_service = read_backend("app/services/administration_v2/access_profiles.py")
    assert "not a standalone authorization verdict" in roles_page
    assert "Profiles are immutable versioned baselines" in roles_service
    assert "not direct authorization grants" in roles_service


def test_batch4_does_not_modify_hardened_acceptance_function_iean_or_rls_policies():
    invite_route = read_backend("app/api/routes/invites.py")
    roles_route = read_backend("app/api/routes/roles_v2.py")
    assert "public.ttl_accept_workspace_invite(:token_hash, :dry_run)" in invite_route
    assert "router = APIRouter(tags=[\"administration-v2-roles\"])" in roles_route
    assert "iean/participants" not in roles_route
    assert "enable row level security" not in roles_route.lower()


def test_roles_page_discloses_authorization_enforcement_boundary():
    page = read_frontend("src/app/workspace/[workspaceId]/roles/page.tsx")
    assert "Enforcement boundary:" in page
    assert "will not independently authorize domain operations" in page
    assert "separate security stage" in page
