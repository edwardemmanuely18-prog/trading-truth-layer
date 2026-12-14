from pathlib import Path


BACKEND = Path(__file__).parents[4]


def test_member_capability_helper_uses_effective_assignment_and_restores_rls():
    source = (
        BACKEND / "app" / "services" / "authorization_v2" / "member_capability.py"
    ).read_text(encoding="utf-8")
    assert "context_values(db)" in source
    assert "set_rls_workspace_context(db, user_id=user_id, workspace_id=workspace_id)" in source
    assert "resolve_member_access(db, membership, workspace_id)" in source
    assert "capabilities=effective_access.capabilities" in source
    assert "finally:" in source
    assert "_restore_rls_context(db, original)" in source
    assert "membership_role" not in source


def test_case_assignment_capability_check_no_longer_uses_legacy_membership_role():
    source = (
        BACKEND / "app" / "services" / "investigation_center_v2" / "services"
        / "case_governance_planning.py"
    ).read_text(encoding="utf-8")
    assert "require_member_capability(" in source
    assert "build_internal_context" not in source
    assert "membership_role=" not in source
    assert "INVESTIGATION_PLAN_READ" in source


def test_authority_approver_uses_explicit_elevated_v2_authorization():
    source = (
        BACKEND / "app" / "services" / "investigation_center_v2" / "services"
        / "authority_scope_planning.py"
    ).read_text(encoding="utf-8")
    assert "require_member_capability(" in source
    assert "INVESTIGATION_AUTHORITY_DECIDE" in source
    assert "membership_status" in source
    assert "build_internal_context" not in source
    assert "membership_role=" not in source


def test_preserved_workspace_boundary_keeps_email_mfa_and_effective_assignment_checks():
    source = (BACKEND / "app" / "api" / "authorization_v2_deps.py").read_text(encoding="utf-8")
    dependency_source = (BACKEND / "app" / "api" / "deps.py").read_text(encoding="utf-8")

    # MFA policy resolution is centralized in the authenticated request
    # dependency and consumed at the V2 workspace authorization boundary.
    assert "from app.api.deps import _request_mfa_required, get_current_user" in source
    assert "_request_mfa_required(request, db, current_user)" in source
    assert 'getattr(request.state, "ttl_session_mfa_verified", False)' in source
    assert "def _request_mfa_required(" in dependency_source
    assert "user_requires_mfa(db, user.id)" in dependency_source

    # Preserve verified identity, active membership and effective assignment
    # capability resolution; do not require the legacy MFA symbol to be
    # imported directly into authorization_v2_deps.py.
    assert "email_verified" in source
    assert "ensure_membership_active" in source
    assert "resolve_member_access" in source
    assert "capabilities=effective_access.capabilities" in source
    assert "build_internal_context" not in source
