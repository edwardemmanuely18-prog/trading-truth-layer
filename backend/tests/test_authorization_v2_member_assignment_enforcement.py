from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services.administration_v2.access_catalog import (
    DOMAIN_KEYS,
    WORKSPACE_OWNER_BASELINE_CODE,
    WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS,
)
from app.services.authorization_v2.capabilities import (
    EVIDENCE_ACQUISITION_READ,
    EVIDENCE_ACQUISITION_MANAGE,
    CLAIMS_READ,
    CLAIMS_MANAGE,
    INVESTIGATION_AUTHORITY_DECIDE,
    INVESTIGATION_PLAN_DECIDE,
    INVESTIGATION_DERIVED_EVIDENCE_APPROVE,
    INVESTIGATION_REPORT_APPROVE,
)
from app.services.authorization_v2.member_access_resolver import (
    EffectiveMemberAccess,
    MemberAccessResolutionError,
    MemberDomainAccessError,
    require_domain_level,
    build_effective_member_access,
    capabilities_for_domain_access,
    resolve_member_access,
)
from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
from app.models.workspace_domain_access_grant import WorkspaceDomainAccessGrant
from app.models.workspace_access_scope_assignment import WorkspaceAccessScopeAssignment
from app.models.workspace_elevated_permission_grant import WorkspaceElevatedPermissionGrant


NOW = datetime(2026, 11, 16, 6, 0, tzinfo=timezone.utc)
WORKSPACE_ID = 41
MEMBERSHIP_ID = 82
ASSIGNMENT_ID = 123


def _membership(**overrides):
    values = {
        "id": MEMBERSHIP_ID,
        "workspace_id": WORKSPACE_ID,
        "user_id": 501,
        "membership_status": "active",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _assignment(**overrides):
    values = dict(
        id=ASSIGNMENT_ID,
        workspace_id=WORKSPACE_ID,
        membership_id=MEMBERSHIP_ID,
        status="active",
        assignment_version=3,
        starts_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(hours=1),
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _scope(scope_id=11, **overrides):
    values = dict(
        id=scope_id,
        assignment_id=ASSIGNMENT_ID,
        workspace_id=WORKSPACE_ID,
        scope_kind="workspace",
        resource_kind=None,
        resource_id=None,
        domain_key=None,
        effective_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(hours=1),
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _grant(domain, level, *, scope_id=11, **overrides):
    values = dict(
        id=scope_id + 100,
        assignment_id=ASSIGNMENT_ID,
        workspace_id=WORKSPACE_ID,
        domain_key=domain,
        access_level=level,
        status="active",
        scope_assignment_id=scope_id,
        expires_at=NOW + timedelta(hours=1),
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _resolve(domain_grants, scopes=None, elevated=None, *, membership=None, assignment=None):
    return build_effective_member_access(
        membership=membership or _membership(),
        assignment=assignment or _assignment(),
        domain_grants=domain_grants,
        scopes=scopes if scopes is not None else [_scope()],
        elevated_grants=elevated or [],
        workspace_id=WORKSPACE_ID,
        at=NOW,
    )


def test_read_only_assignment_grants_read_not_operating_capabilities():
    access = _resolve([_grant("evidence_acquisition", "read_only")])

    assert access.domain_access["evidence_acquisition"] == "read_only"
    assert EVIDENCE_ACQUISITION_READ in access.capabilities
    assert EVIDENCE_ACQUISITION_MANAGE not in access.capabilities


def test_operating_assignment_grants_domain_management_capabilities():
    access = _resolve([_grant("evidence_acquisition", "operating")])

    assert EVIDENCE_ACQUISITION_READ in access.capabilities
    assert EVIDENCE_ACQUISITION_MANAGE in access.capabilities


def test_claim_operations_read_only_cannot_manage_claims():
    access = _resolve([_grant("claim_operations", "read_only")])

    assert CLAIMS_READ in access.capabilities
    assert CLAIMS_MANAGE not in access.capabilities


def test_claim_operations_operating_can_manage_claims():
    access = _resolve([_grant("claim_operations", "operating")])

    assert CLAIMS_READ in access.capabilities
    assert CLAIMS_MANAGE in access.capabilities


def test_operating_iis_does_not_implicitly_grant_approval_capabilities():
    access = _resolve([_grant("iis", "operating")])

    assert INVESTIGATION_AUTHORITY_DECIDE not in access.capabilities
    assert INVESTIGATION_PLAN_DECIDE not in access.capabilities
    assert INVESTIGATION_DERIVED_EVIDENCE_APPROVE not in access.capabilities
    assert INVESTIGATION_REPORT_APPROVE not in access.capabilities


def test_approved_workspace_scoped_iis_approve_grant_adds_elevated_capabilities():
    elevated = SimpleNamespace(
        id=901,
        assignment_id=ASSIGNMENT_ID,
        workspace_id=WORKSPACE_ID,
        domain_key="iis",
        action_key="approve",
        scope_assignment_id=11,
        status="active",
        requested_by_user_id=601,
        approved_by_user_id=701,
        granted_by_user_id=701,
        decided_by_user_id=701,
        decided_at=NOW - timedelta(minutes=1),
        decision_reason="Independent approval with documented justification.",
        effective_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(hours=1),
    )
    access = _resolve(
        [_grant("iis", "read_only")],
        elevated=[elevated],
    )

    assert access.elevated_actions == frozenset({("iis", "approve")})
    assert INVESTIGATION_AUTHORITY_DECIDE in access.capabilities
    assert INVESTIGATION_PLAN_DECIDE in access.capabilities
    assert INVESTIGATION_DERIVED_EVIDENCE_APPROVE in access.capabilities
    assert INVESTIGATION_REPORT_APPROVE in access.capabilities


def test_pending_or_unapproved_elevated_request_never_grants_approval():
    elevated = SimpleNamespace(
        id=902,
        assignment_id=ASSIGNMENT_ID,
        workspace_id=WORKSPACE_ID,
        domain_key="iis",
        action_key="approve",
        scope_assignment_id=11,
        status="pending_approval",
        requested_by_user_id=601,
        approved_by_user_id=None,
        granted_by_user_id=None,
        decided_by_user_id=None,
        decided_at=None,
        decision_reason=None,
        effective_at=None,
        expires_at=None,
    )
    access = _resolve([_grant("iis", "operating")], elevated=[elevated])

    assert not access.elevated_actions
    assert INVESTIGATION_REPORT_APPROVE not in access.capabilities


def test_workspace_capabilities_are_not_inferred_from_resource_scoped_grant():
    resource_scope = _scope(
        scope_id=22,
        scope_kind="claim",
        resource_kind="claim",
        resource_id="claim-123",
        domain_key="claim_operations",
    )
    access = _resolve(
        [_grant("claim_operations", "operating", scope_id=22)],
        scopes=[resource_scope],
    )

    assert access.domain_access["claim_operations"] == "no_access"
    assert CLAIMS_READ not in access.capabilities
    assert CLAIMS_MANAGE not in access.capabilities
    assert "claim_operations" in access.resource_scoped_domains


def test_conflicting_workspace_grants_fail_closed_for_affected_domain():
    second_scope = _scope(scope_id=12)
    access = _resolve(
        [
            _grant("evidence_acquisition", "read_only", scope_id=11),
            _grant("evidence_acquisition", "operating", scope_id=12),
        ],
        scopes=[_scope(), second_scope],
    )

    assert access.domain_access["evidence_acquisition"] == "no_access"
    assert "evidence_acquisition" in access.conflicting_domains
    assert EVIDENCE_ACQUISITION_READ not in access.capabilities
    assert EVIDENCE_ACQUISITION_MANAGE not in access.capabilities


def test_grant_with_missing_scope_fails_closed():
    access = _resolve(
        [_grant("evidence_acquisition", "operating", scope_id=999)],
        scopes=[],
    )

    assert access.domain_access["evidence_acquisition"] == "no_access"
    assert not access.capabilities


def test_assignment_for_different_workspace_is_rejected():
    with pytest.raises(MemberAccessResolutionError) as error:
        _resolve(
            [],
            assignment=_assignment(workspace_id=WORKSPACE_ID + 1),
        )

    assert error.value.code == "assignment_workspace_mismatch"


def test_assignment_for_different_membership_is_rejected():
    with pytest.raises(MemberAccessResolutionError) as error:
        _resolve(
            [],
            assignment=_assignment(membership_id=MEMBERSHIP_ID + 1),
        )

    assert error.value.code == "assignment_membership_mismatch"


@pytest.mark.parametrize("status", ["suspended", "revoked", "pending", ""])
def test_non_active_membership_is_rejected(status):
    with pytest.raises(MemberAccessResolutionError) as error:
        _resolve([], membership=_membership(membership_status=status))

    assert error.value.code == "workspace_membership_inactive"


def test_non_active_assignment_is_rejected():
    with pytest.raises(MemberAccessResolutionError) as error:
        _resolve([], assignment=_assignment(status="suspended"))

    assert error.value.code == "workspace_access_assignment_inactive"


def test_expired_assignment_is_rejected():
    with pytest.raises(MemberAccessResolutionError) as error:
        _resolve([], assignment=_assignment(expires_at=NOW - timedelta(seconds=1)))

    assert error.value.code == "workspace_access_assignment_out_of_time"


def test_invalid_domain_levels_do_not_grant_capabilities():
    access = capabilities_for_domain_access({"evidence_acquisition": "administrator"})

    assert EVIDENCE_ACQUISITION_READ not in access
    assert EVIDENCE_ACQUISITION_MANAGE not in access


def test_effective_access_has_complete_domain_matrix_and_assignment_version():
    access = _resolve([_grant("claim_operations", "read_only")])

    assert set(access.domain_access) == set(DOMAIN_KEYS)
    assert access.assignment_id == ASSIGNMENT_ID
    assert access.assignment_version == 3
    assert access.domain_access["claim_operations"] == "read_only"
    assert access.domain_access["administration"] == "no_access"


def test_resolver_rejects_missing_assignment_without_falling_back_to_legacy_role():
    class Query:
        def filter(self, *args, **kwargs):
            return self

        def order_by(self, *args, **kwargs):
            return self

        def all(self):
            return []

    class DB:
        def query(self, model):
            assert model is WorkspaceMemberAccessAssignment
            return Query()

    with pytest.raises(MemberAccessResolutionError) as error:
        resolve_member_access(DB(), _membership(), WORKSPACE_ID, at=NOW)

    assert error.value.code == "workspace_access_assignment_missing"


def test_resolver_rejects_multiple_effective_assignments():
    first = _assignment(id=ASSIGNMENT_ID, assignment_version=2)
    second = _assignment(id=ASSIGNMENT_ID + 1, assignment_version=3)

    class Query:
        def __init__(self, rows):
            self.rows = rows

        def filter(self, *args, **kwargs):
            return self

        def order_by(self, *args, **kwargs):
            return self

        def all(self):
            return self.rows

    class DB:
        def query(self, model):
            assert model is WorkspaceMemberAccessAssignment
            return Query([first, second])

    with pytest.raises(MemberAccessResolutionError) as error:
        resolve_member_access(DB(), _membership(), WORKSPACE_ID, at=NOW)

    assert error.value.code == "workspace_access_assignment_ambiguous"


def test_domain_level_resolver_allows_read_only_for_read_requirement():
    effective = SimpleNamespace(domain_access={"claim_operations": "read_only"})

    require_domain_level(effective, "claim_operations", "read_only")


def test_domain_level_resolver_denies_read_only_for_operating_requirement():
    effective = SimpleNamespace(domain_access={"claim_operations": "read_only"})

    with pytest.raises(MemberDomainAccessError) as error:
        require_domain_level(effective, "claim_operations", "operating")

    assert error.value.code == "workspace_domain_access_denied"
    assert error.value.actual_level == "read_only"


def test_domain_level_resolver_denies_missing_or_unknown_access_state():
    effective = SimpleNamespace(domain_access={})

    with pytest.raises(MemberDomainAccessError) as error:
        require_domain_level(effective, "market_environment", "read_only")

    assert error.value.actual_level == "no_access"


def test_domain_level_resolver_rejects_unregistered_domain():
    with pytest.raises(ValueError):
        require_domain_level(SimpleNamespace(domain_access={}), "invented_domain", "read_only")


def test_domain_level_resolver_rejects_invalid_minimum_level():
    with pytest.raises(ValueError):
        require_domain_level(SimpleNamespace(domain_access={}), "claim_operations", "admin")


def test_assignment_starting_in_future_is_not_effective():
    with pytest.raises(MemberAccessResolutionError) as error:
        _resolve(
            [],
            assignment=_assignment(starts_at=NOW + timedelta(minutes=5)),
        )

    assert error.value.code == "workspace_access_assignment_out_of_time"


def test_grant_from_another_workspace_is_ignored():
    access = _resolve([
        _grant("evidence_acquisition", "operating", workspace_id=WORKSPACE_ID + 1)
    ])

    assert access.domain_access["evidence_acquisition"] == "no_access"
    assert EVIDENCE_ACQUISITION_MANAGE not in access.capabilities


def test_elevated_approval_grant_with_resource_scope_does_not_become_workspace_wide():
    elevated = SimpleNamespace(
        id=903,
        assignment_id=ASSIGNMENT_ID,
        workspace_id=WORKSPACE_ID,
        domain_key="iis",
        action_key="approve",
        scope_assignment_id=33,
        status="active",
        requested_by_user_id=601,
        approved_by_user_id=701,
        granted_by_user_id=701,
        decided_by_user_id=701,
        decided_at=NOW - timedelta(minutes=1),
        decision_reason="Independent approval with documented justification.",
        effective_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(hours=1),
    )
    resource_scope = _scope(
        scope_id=33,
        scope_kind="investigation",
        resource_kind="investigation",
        resource_id="case-123",
        domain_key="iis",
    )
    access = _resolve(
        [_grant("iis", "read_only")],
        scopes=[_scope(), resource_scope],
        elevated=[elevated],
    )

    assert not access.elevated_actions
    assert INVESTIGATION_REPORT_APPROVE not in access.capabilities


def test_investigation_scoped_iis_approve_grant_is_exact_and_not_workspace_wide():
    elevated = SimpleNamespace(
        id=904,
        assignment_id=ASSIGNMENT_ID,
        workspace_id=WORKSPACE_ID,
        domain_key="iis",
        action_key="approve",
        scope_assignment_id=33,
        status="active",
        requested_by_user_id=601,
        approved_by_user_id=701,
        granted_by_user_id=701,
        decided_by_user_id=701,
        decided_at=NOW - timedelta(minutes=1),
        decision_reason="Independent approval with documented justification.",
        effective_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(hours=1),
    )
    resource_scope = _scope(
        scope_id=33,
        scope_kind="investigation",
        resource_kind="investigation",
        resource_id="iis:case-123",
        domain_key="iis",
    )
    access = _resolve(
        [_grant("iis", "operating"), _grant("iis", "operating", scope_id=33)],
        scopes=[_scope(), resource_scope],
        elevated=[elevated],
    )

    assert ("iis", "approve") not in access.elevated_actions
    assert ("iis", "approve", "investigation", "investigation", "iis:case-123") in access.resource_scoped_actions
    assert ("iis", "approve", "investigation", "investigation", "iis:case-124") not in access.resource_scoped_actions
    assert INVESTIGATION_DERIVED_EVIDENCE_APPROVE not in access.capabilities
    assert INVESTIGATION_REPORT_APPROVE not in access.capabilities


def test_pending_or_unapproved_investigation_scoped_iis_approve_grant_is_not_effective():
    pending = SimpleNamespace(
        id=905,
        assignment_id=ASSIGNMENT_ID,
        workspace_id=WORKSPACE_ID,
        domain_key="iis",
        action_key="approve",
        scope_assignment_id=33,
        status="pending_approval",
        requested_by_user_id=601,
        approved_by_user_id=None,
        granted_by_user_id=None,
        decided_by_user_id=None,
        decided_at=None,
        decision_reason=None,
        effective_at=None,
        expires_at=NOW + timedelta(hours=1),
    )
    resource_scope = _scope(
        scope_id=33,
        scope_kind="investigation",
        resource_kind="investigation",
        resource_id="iis:case-123",
        domain_key="iis",
    )
    access = _resolve(
        [_grant("iis", "operating"), _grant("iis", "operating", scope_id=33)],
        scopes=[_scope(), resource_scope],
        elevated=[pending],
    )
    assert not access.elevated_actions
    assert not access.resource_scoped_actions
    assert INVESTIGATION_DERIVED_EVIDENCE_APPROVE not in access.capabilities


def test_initial_assignment_uses_explicit_owner_baseline_only_for_designated_owner(monkeypatch):
    from app.services.administration_v2 import membership_lifecycle

    class Query:
        def filter(self, *args, **kwargs):
            return self

        def order_by(self, *args, **kwargs):
            return self

        def first(self):
            return None

        def all(self):
            return []

    class DB:
        def query(self, _model):
            return Query()

    captured = {}

    def capture_assignment(_db, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(id=777)

    monkeypatch.setattr(membership_lifecycle, "create_access_assignment", capture_assignment)
    # Owner-baseline issuance requires an explicitly owner-designated active
    # membership. The owner_baseline flag controls issuance; the legacy role
    # does not independently calculate or grant any domain permissions.
    membership = _membership(role="owner")

    result = membership_lifecycle.ensure_initial_membership_assignment(
        DB(),
        membership=membership,
        actor_user_id=501,
        owner_baseline=True,
        reason="New workspace creator baseline.",
    )

    assert result.id == 777
    assigned = {
        item["domain"]: item["access_level"]
        for item in captured["domain_access"]
    }
    assert assigned == WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS
    assert set(assigned.values()) == {"operating"}
    assert captured["baseline_code"] == WORKSPACE_OWNER_BASELINE_CODE
    assert captured["status"] == "active"


def test_initial_non_owner_assignment_defaults_deny_even_if_legacy_role_says_owner(monkeypatch):
    from app.services.administration_v2 import membership_lifecycle

    class Query:
        def filter(self, *args, **kwargs):
            return self

        def order_by(self, *args, **kwargs):
            return self

        def first(self):
            return None

        def all(self):
            return []

    class DB:
        def query(self, _model):
            return Query()

    captured = {}

    def capture_assignment(_db, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(id=778)

    monkeypatch.setattr(membership_lifecycle, "create_access_assignment", capture_assignment)
    membership = _membership(role="owner")

    membership_lifecycle.ensure_initial_membership_assignment(
        DB(),
        membership=membership,
        actor_user_id=501,
        owner_baseline=False,
        reason="Legacy role does not confer V2 access.",
    )

    assigned = {
        item["domain"]: item["access_level"]
        for item in captured["domain_access"]
    }
    assert set(assigned) == set(DOMAIN_KEYS)
    assert set(assigned.values()) == {"no_access"}


def test_approved_elevated_actions_without_registered_capability_mapping_are_preserved():
    elevated = SimpleNamespace(
        id=904,
        assignment_id=ASSIGNMENT_ID,
        workspace_id=WORKSPACE_ID,
        domain_key="claim_operations",
        action_key="publish",
        scope_assignment_id=11,
        status="active",
        requested_by_user_id=601,
        approved_by_user_id=701,
        granted_by_user_id=701,
        decided_by_user_id=701,
        decided_at=NOW - timedelta(minutes=1),
        decision_reason="Independent publishing permission approved.",
        effective_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(hours=1),
    )
    access = _resolve([_grant("claim_operations", "operating")], elevated=[elevated])

    assert ("claim_operations", "publish") in access.elevated_actions
