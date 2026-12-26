from pathlib import Path

import pytest
from fastapi import HTTPException

from app.api.routes.invites import _normalize_invite_request
from app.api.routes.roles_v2 import _reject_self_or_beneficiary_decision
from app.schemas.administration_v2_members import WorkspaceMemberInviteV2


def test_new_member_invitation_requires_one_published_profile():
    without_profile = WorkspaceMemberInviteV2(email="member@example.com")
    with pytest.raises(HTTPException) as error:
        _normalize_invite_request(without_profile)
    assert error.value.status_code == 422
    assert "published access profile is required" in error.value.detail.lower()

    with_profile = WorkspaceMemberInviteV2(
        email="member@example.com",
        profile_version_id=101,
    )
    assert _normalize_invite_request(with_profile) is None


def test_new_member_invitation_rejects_manual_matrices_and_member_overrides():
    manual_matrix = WorkspaceMemberInviteV2(
        email="member@example.com",
        domain_access=[{"domain": "dashboard", "access_level": "read_only"}],
    )
    with pytest.raises(HTTPException) as matrix_error:
        _normalize_invite_request(manual_matrix)
    assert matrix_error.value.status_code == 422

    override_payload = WorkspaceMemberInviteV2(
        email="member@example.com",
        profile_version_id=101,
        profile_overrides=[{"domain": "dashboard", "access_level": "read_only"}],
    )
    with pytest.raises(HTTPException) as override_error:
        _normalize_invite_request(override_payload)
    assert override_error.value.status_code == 422
    assert "overrides are disabled" in override_error.value.detail.lower()


def test_elevated_decisions_reject_the_requester_and_beneficiary():
    # An independent administrator may decide a request for another member.
    assert _reject_self_or_beneficiary_decision(
        actor_user_id=11,
        requester_user_id=22,
        beneficiary_user_id=33,
        decision="approving",
    ) is None

    with pytest.raises(HTTPException) as requester_error:
        _reject_self_or_beneficiary_decision(
            actor_user_id=11,
            requester_user_id=11,
            beneficiary_user_id=33,
            decision="approving",
        )
    assert requester_error.value.status_code == 409

    with pytest.raises(HTTPException) as beneficiary_error:
        _reject_self_or_beneficiary_decision(
            actor_user_id=11,
            requester_user_id=22,
            beneficiary_user_id=11,
            decision="rejecting",
        )
    assert beneficiary_error.value.status_code == 409


def test_decision_routes_use_workspace_administrator_delegation_not_generic_approve_grant():
    source = (
        Path(__file__).parents[1]
        / "app"
        / "api"
        / "routes"
        / "roles_v2.py"
    ).read_text(encoding="utf-8")

    assert 'WorkspaceAccessProfile.profile_code == "workspace_administrator"' in source
    assert 'WorkspaceAccessProfileDomainGrant.access_level == "operating"' in source
    assert 'WorkspaceDomainAccessGrant.access_level == "operating"' in source
    assert 'WorkspaceAccessScopeAssignment.scope_kind == "workspace"' in source
    assert '"can_approve_elevated_permissions": _workspace_administrator_has_decision_authority' in source
    assert "_APPROVE_ADMIN_ELEVATED" not in source

    approve = source[source.index("def approve_workspace_elevated_permission"):source.index("def reject_workspace_elevated_permission")]
    reject = source[source.index("def reject_workspace_elevated_permission"):]
    assert "_require_workspace_administrator_decision_authority" in approve
    assert "_require_workspace_administrator_decision_authority" in reject
    assert "_reject_self_or_beneficiary_decision" in approve
    assert "_reject_self_or_beneficiary_decision" in reject
