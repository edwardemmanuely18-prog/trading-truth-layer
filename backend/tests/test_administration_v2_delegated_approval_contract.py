from pathlib import Path

import pytest
from fastapi import HTTPException

from app.api.routes.invites import _normalize_invite_request
from types import SimpleNamespace

from app.api.routes.roles_v2 import (
    _reject_self_or_beneficiary_decision,
    _workspace_administrator_has_decision_authority,
)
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


class _QueuedQuery:
    def __init__(self, result):
        self.result = result

    def join(self, *args, **kwargs):
        return self

    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def all(self):
        return self.result

    def first(self):
        return self.result[0] if isinstance(self.result, list) and self.result else (
            None if isinstance(self.result, list) else self.result
        )


class _QueuedSession:
    def __init__(self, results):
        self.results = iter(results)

    def query(self, *entities):
        return _QueuedQuery(next(self.results))


def test_workspace_administrator_with_baseline_equivalent_override_can_decide_requests():
    # Older published Workspace Administrator assignments may contain an
    # Administration Operating override that exactly matches the canonical
    # profile baseline. The source label alone must not disable delegation.
    membership = SimpleNamespace(id=19, user_id=14)
    assignment = SimpleNamespace(
        id=35,
        profile_version_id=2,
        starts_at=None,
        expires_at=None,
    )
    profile_version = SimpleNamespace(id=2)
    profile = SimpleNamespace(profile_code="workspace_administrator")
    baseline = SimpleNamespace(id=1)
    effective_grant = SimpleNamespace(
        expires_at=None,
        grant_source="override",
        access_level="operating",
    )
    workspace_scope = SimpleNamespace(
        effective_at=None,
        expires_at=None,
        scope_kind="workspace",
        domain_key="administration",
    )
    db = _QueuedSession([
        [(membership, assignment)],
        (profile_version, profile),
        baseline,
        [(effective_grant, workspace_scope)],
    ])

    assert _workspace_administrator_has_decision_authority(
        db,
        workspace_id=1,
        user_id=14,
    ) is True


def test_workspace_administrator_without_effective_workspace_operating_grant_cannot_decide():
    membership = SimpleNamespace(id=19, user_id=14)
    assignment = SimpleNamespace(
        id=35,
        profile_version_id=2,
        starts_at=None,
        expires_at=None,
    )
    profile_version = SimpleNamespace(id=2)
    profile = SimpleNamespace(profile_code="workspace_administrator")
    baseline = SimpleNamespace(id=1)
    db = _QueuedSession([
        [(membership, assignment)],
        (profile_version, profile),
        baseline,
        [],
    ])

    assert _workspace_administrator_has_decision_authority(
        db,
        workspace_id=1,
        user_id=14,
    ) is False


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
    assert 'level = str(grant.access_level or "").strip().lower()' in source
    assert 'return effective_levels == {"operating"}' in source
    assert 'WorkspaceAccessScopeAssignment.scope_kind == "workspace"' in source
    assert '"can_approve_elevated_permissions": _workspace_administrator_has_decision_authority' in source
    assert "_APPROVE_ADMIN_ELEVATED" not in source

    approve = source[source.index("def approve_workspace_elevated_permission"):source.index("def reject_workspace_elevated_permission")]
    reject = source[source.index("def reject_workspace_elevated_permission"):]
    assert "_require_workspace_administrator_decision_authority" in approve
    assert "_require_workspace_administrator_decision_authority" in reject
    assert "_reject_self_or_beneficiary_decision" in approve
    assert "_reject_self_or_beneficiary_decision" in reject


def test_workspace_owner_administer_baseline_does_not_make_owner_a_decision_maker():
    membership = SimpleNamespace(id=29, user_id=24)
    assignment = SimpleNamespace(
        id=45,
        profile_version_id=4,
        starts_at=None,
        expires_at=None,
    )
    # The canonical system Workspace Owner profile does not satisfy the
    # distinct Workspace Administrator decision-profile lookup.
    db = _QueuedSession([
        [(membership, assignment)],
        None,
    ])

    # Owner Administer grants membership governance and request submission,
    # not the separate delegated Workspace Administrator decision role.
    assert _workspace_administrator_has_decision_authority(
        db,
        workspace_id=1,
        user_id=24,
    ) is False


def test_elevated_decision_actor_context_is_rebound_and_verified(monkeypatch):
    from app.api.routes import roles_v2

    captured = {}

    def bind(_db, user_id, workspace_id):
        captured["user_id"] = user_id
        captured["workspace_id"] = workspace_id

    class Result:
        def __init__(self, row):
            self.row = row

        def one(self):
            return self.row

    class DB:
        def execute(self, statement):
            captured["sql"] = str(statement)
            return Result((15, 2))

    monkeypatch.setattr(roles_v2, "set_rls_workspace_context", bind)
    access = SimpleNamespace(user_id=15)

    assert roles_v2._bind_verified_decision_actor_context(
        DB(), workspace_id=2, access=access,
    ) is None
    assert captured["user_id"] == 15
    assert captured["workspace_id"] == 2
    assert "current_setting('ttl.user_id'" in captured["sql"]
    assert "current_setting('ttl.workspace_id'" in captured["sql"]


def test_elevated_decision_actor_context_mismatch_fails_before_mutation(monkeypatch):
    from app.api.routes import roles_v2

    monkeypatch.setattr(
        roles_v2,
        "set_rls_workspace_context",
        lambda _db, _user_id, _workspace_id: None,
    )

    class Result:
        def one(self):
            return (4, 2)  # Stale owner identity, not the authenticated approver.

    class DB:
        def execute(self, _statement):
            return Result()

    with pytest.raises(HTTPException) as error:
        roles_v2._bind_verified_decision_actor_context(
            DB(),
            workspace_id=2,
            access=SimpleNamespace(user_id=15),
        )
    assert error.value.status_code == 409
    assert error.value.detail["code"] == "elevated_decision_actor_context_mismatch"


def test_all_elevated_decision_mutations_rebind_the_verified_actor_context():
    source = (
        Path(__file__).parents[1]
        / "app"
        / "api"
        / "routes"
        / "roles_v2.py"
    ).read_text(encoding="utf-8")

    for function_name, next_function_name in (
        ("approve_workspace_elevated_permission", "reject_workspace_elevated_permission"),
        ("reject_workspace_elevated_permission", "revoke_workspace_elevated_permission"),
        ("revoke_workspace_elevated_permission", None),
    ):
        start = source.index(f"def {function_name}")
        end = source.index(f"def {next_function_name}", start) if next_function_name else len(source)
        function_source = source[start:end]
        assert "_bind_verified_decision_actor_context(db, workspace_id=workspace_id, access=access)" in function_source
        assert function_source.index("_require_extra_capability") < function_source.index("_bind_verified_decision_actor_context")
        if function_name != "revoke_workspace_elevated_permission":
            assert function_source.index("_require_workspace_administrator_decision_authority") < function_source.index("_bind_verified_decision_actor_context")


def test_elevated_decisions_use_database_transaction_timestamp():
    from datetime import datetime, timezone
    from app.api.routes import roles_v2

    expected = datetime(2026, 12, 31, 9, 58, 54, tzinfo=timezone.utc)

    class Result:
        def scalar_one(self):
            return expected

    class DB:
        def execute(self, statement):
            assert "transaction_timestamp()" in str(statement)
            return Result()

    assert roles_v2._database_transaction_timestamp(DB()) == expected


def test_approval_rejection_and_revocation_share_database_transaction_clock():
    source = (
        Path(__file__).parents[1]
        / "app"
        / "api"
        / "routes"
        / "roles_v2.py"
    ).read_text(encoding="utf-8")

    for function_name, next_function_name in (
        ("approve_workspace_elevated_permission", "reject_workspace_elevated_permission"),
        ("reject_workspace_elevated_permission", "revoke_workspace_elevated_permission"),
        ("revoke_workspace_elevated_permission", None),
    ):
        start = source.index(f"def {function_name}")
        end = source.index(f"def {next_function_name}", start) if next_function_name else len(source)
        function_source = source[start:end]
        assert "_database_transaction_timestamp(db)" in function_source
        assert "datetime.now(timezone.utc)" not in function_source

    approve = source[source.index("def approve_workspace_elevated_permission"):source.index("def reject_workspace_elevated_permission")]
    reject = source[source.index("def reject_workspace_elevated_permission"):source.index("def revoke_workspace_elevated_permission")]
    revoke = source[source.index("def revoke_workspace_elevated_permission"):]
    assert "grant.effective_at = decision_at" in approve
    assert "grant.decided_at = decision_at" in approve
    assert "grant.decided_at = decision_at" in reject
    assert "grant.revoked_at = decision_at" in revoke
    assert "grant.decided_at = decision_at" in revoke
