from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.authorization_v2_deps import (
    get_v2_workspace_authorization,
    require_v2_domain_access,
)
from app.services.authorization_v2.member_access_resolver import (
    EffectiveMemberAccess,
    MemberAccessResolutionError,
)
from app.services.authorization_v2.capabilities import (
    ALL_CAPABILITIES,
    EVIDENCE_ACQUISITION_READ,
    EVIDENCE_ACQUISITION_MANAGE,
    PROVIDER_REPORTING_READ,
    PROVIDER_REPORTING_MANAGE,
    INVESTIGATION_REPORT_READ,
    INVESTIGATION_REPORT_MANAGE,
    INVESTIGATION_REPORT_REVIEW,
    INVESTIGATION_REPORT_APPROVE,
)
from app.services.authorization_v2.policies import (
    ROLE_CAPABILITIES,
    POLICY_REGISTRY,
    LEGACY_ROLE_TO_V2_RESPONSIBILITIES,
    V2_ROLE_INSTITUTIONAL_GOVERNOR,
    V2_ROLE_EVIDENCE_OFFICER,
    V2_ROLE_CLAIM_OPERATIONS_OFFICER,
    V2_ROLE_VERIFICATION_OFFICER,
    V2_ROLE_INTELLIGENCE_ANALYST,
    V2_ROLE_INDEPENDENT_REVIEWER,
    V2_ROLE_OBSERVER,
    EXTERNAL_ROLE_REVIEWER,
    EXTERNAL_ROLE_REFERENCE_PROVIDER,
    EXTERNAL_ROLE_COUNTERPARTY_REPRESENTATIVE,
    EXTERNAL_ROLE_VALIDATOR,
)


class _FakeQuery:
    def __init__(self, result):
        self.result = result
        self.filters = []

    def filter(self, *args, **kwargs):
        self.filters.append((args, kwargs))
        return self

    def first(self):
        return self.result


class _FakeDB:
    def __init__(self, membership):
        self.membership = membership
        self.queries = []
        # Mirror the small SQLAlchemy Session surface used by RLS context setup.
        self.info = {}

    def get_bind(self):
        # This contract test verifies context construction, not PostgreSQL I/O.
        return SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))

    def query(self, model):
        query = _FakeQuery(self.membership)
        self.queries.append((model, query))
        return query


def _member(workspace_id=91, user_id=7, role="owner"):
    return SimpleNamespace(
        id=15,
        workspace_id=workspace_id,
        user_id=user_id,
        role=role,
        membership_status="active",
    )


def test_v2_workspace_authorization_rejects_unverified_user_before_membership_query():
    db = _FakeDB(_member())
    user = SimpleNamespace(
        id=7,
        email="user@example.test",
        email_verified=False,
        role="member",
    )

    with pytest.raises(HTTPException) as error:
        get_v2_workspace_authorization(91, request=SimpleNamespace(state=SimpleNamespace()), db=db, current_user=user)

    assert error.value.status_code == 403
    assert db.queries == []


def test_v2_workspace_authorization_rejects_non_member():
    db = _FakeDB(None)
    user = SimpleNamespace(
        id=7,
        email="user@example.test",
        email_verified=True,
        role="member",
    )

    with pytest.raises(HTTPException) as error:
        get_v2_workspace_authorization(91, request=SimpleNamespace(state=SimpleNamespace()), db=db, current_user=user)

    assert error.value.status_code == 403


def test_v2_workspace_authorization_builds_context_from_explicit_member_assignment_without_email_pii(monkeypatch):
    db = _FakeDB(_member())
    user = SimpleNamespace(
        id=7,
        email="user@example.test",
        email_verified=True,
        role="member",
    )
    effective = EffectiveMemberAccess(
        assignment_id=202,
        assignment_version=4,
        domain_access={"evidence_acquisition": "read_only"},
        capabilities=frozenset({EVIDENCE_ACQUISITION_READ}),
        elevated_actions=frozenset(),
        resource_scoped_domains=frozenset(),
        conflicting_domains=frozenset(),
    )
    monkeypatch.setattr(
        "app.api.authorization_v2_deps.resolve_member_access",
        lambda _db, _membership, _workspace_id: effective,
    )

    access = get_v2_workspace_authorization(91, request=SimpleNamespace(state=SimpleNamespace()), db=db, current_user=user)

    assert access.workspace_id == 91
    assert access.user_id == 7
    assert access.membership.workspace_id == 91
    assert access.context.principal.workspace_id == 91
    assert access.context.principal.principal_id == "7"
    assert "email" not in access.context.attributes
    assert access.context.attributes["workspace_membership_id"] == 15
    assert access.context.attributes["authorization_source"] == "member_access_assignment_v2"
    assert access.context.attributes["workspace_access_assignment_id"] == 202
    assert access.context.capabilities == frozenset({EVIDENCE_ACQUISITION_READ})
    assert EVIDENCE_ACQUISITION_MANAGE not in access.context.capabilities
    assert access.effective_access is effective


def test_acquisition_and_provider_capabilities_are_registered_and_have_policies():
    expected = {
        "evidence.acquisition.read": EVIDENCE_ACQUISITION_READ,
        "evidence.acquisition.manage": EVIDENCE_ACQUISITION_MANAGE,
        "provider.reporting.read": PROVIDER_REPORTING_READ,
        "provider.reporting.manage": PROVIDER_REPORTING_MANAGE,
    }

    for policy_name, capability in expected.items():
        assert capability in ALL_CAPABILITIES
        assert policy_name in POLICY_REGISTRY
        assert POLICY_REGISTRY[policy_name].required_capabilities == frozenset({capability})


def test_acquisition_and_provider_management_is_restricted_to_governor_and_evidence_officer():
    read_caps = {
        EVIDENCE_ACQUISITION_READ,
        PROVIDER_REPORTING_READ,
    }
    manage_caps = {
        EVIDENCE_ACQUISITION_MANAGE,
        PROVIDER_REPORTING_MANAGE,
    }

    for role in (V2_ROLE_INSTITUTIONAL_GOVERNOR, V2_ROLE_EVIDENCE_OFFICER):
        assert read_caps <= ROLE_CAPABILITIES[role]
        assert manage_caps <= ROLE_CAPABILITIES[role]


def test_claim_operations_receives_read_only_access_not_management():
    read_caps = {
        EVIDENCE_ACQUISITION_READ,
        PROVIDER_REPORTING_READ,
    }
    manage_caps = {
        EVIDENCE_ACQUISITION_MANAGE,
        PROVIDER_REPORTING_MANAGE,
    }
    role_caps = ROLE_CAPABILITIES[V2_ROLE_CLAIM_OPERATIONS_OFFICER]
    assert read_caps <= role_caps
    assert not (manage_caps & role_caps)


def test_acquisition_and_provider_capabilities_are_not_implicitly_granted_to_review_or_external_roles():
    restricted_roles = (
        V2_ROLE_VERIFICATION_OFFICER,
        V2_ROLE_INTELLIGENCE_ANALYST,
        V2_ROLE_INDEPENDENT_REVIEWER,
        V2_ROLE_OBSERVER,
        EXTERNAL_ROLE_REVIEWER,
        EXTERNAL_ROLE_REFERENCE_PROVIDER,
        EXTERNAL_ROLE_COUNTERPARTY_REPRESENTATIVE,
        EXTERNAL_ROLE_VALIDATOR,
    )
    protected_caps = {
        EVIDENCE_ACQUISITION_READ,
        EVIDENCE_ACQUISITION_MANAGE,
        PROVIDER_REPORTING_READ,
        PROVIDER_REPORTING_MANAGE,
    }

    for role in restricted_roles:
        assert not (protected_caps & ROLE_CAPABILITIES[role])


def test_legacy_role_bridge_does_not_expand_operational_capabilities():
    assert LEGACY_ROLE_TO_V2_RESPONSIBILITIES["owner"] == frozenset({
        V2_ROLE_INSTITUTIONAL_GOVERNOR,
    })
    assert LEGACY_ROLE_TO_V2_RESPONSIBILITIES["operator"] == frozenset({
        V2_ROLE_CLAIM_OPERATIONS_OFFICER,
    })
    assert LEGACY_ROLE_TO_V2_RESPONSIBILITIES["auditor"] == frozenset({
        V2_ROLE_INDEPENDENT_REVIEWER,
    })
    assert LEGACY_ROLE_TO_V2_RESPONSIBILITIES["member"] == frozenset({
        V2_ROLE_OBSERVER,
    })

    assert EVIDENCE_ACQUISITION_READ in ROLE_CAPABILITIES[V2_ROLE_CLAIM_OPERATIONS_OFFICER]
    assert PROVIDER_REPORTING_READ in ROLE_CAPABILITIES[V2_ROLE_CLAIM_OPERATIONS_OFFICER]
    assert EVIDENCE_ACQUISITION_MANAGE not in ROLE_CAPABILITIES[V2_ROLE_CLAIM_OPERATIONS_OFFICER]
    assert PROVIDER_REPORTING_MANAGE not in ROLE_CAPABILITIES[V2_ROLE_CLAIM_OPERATIONS_OFFICER]
    assert PROVIDER_REPORTING_MANAGE not in ROLE_CAPABILITIES[V2_ROLE_INDEPENDENT_REVIEWER]


def test_new_capability_merge_preserves_iis_report_capabilities():
    report_caps = {
        INVESTIGATION_REPORT_READ,
        INVESTIGATION_REPORT_MANAGE,
        INVESTIGATION_REPORT_REVIEW,
        INVESTIGATION_REPORT_APPROVE,
    }
    assert report_caps <= ALL_CAPABILITIES

    for policy_name, capability in (
        ("investigation.report.read", INVESTIGATION_REPORT_READ),
        ("investigation.report.manage", INVESTIGATION_REPORT_MANAGE),
        ("investigation.report.review", INVESTIGATION_REPORT_REVIEW),
        ("investigation.report.approve", INVESTIGATION_REPORT_APPROVE),
    ):
        assert POLICY_REGISTRY[policy_name].required_capabilities == frozenset({capability})


def test_v2_workspace_authorization_does_not_fall_back_to_legacy_owner_role_when_assignment_is_missing(monkeypatch):
    db = _FakeDB(_member(role="owner"))
    user = SimpleNamespace(
        id=7,
        email="user@example.test",
        email_verified=True,
        role="owner",
    )

    def missing_assignment(_db, _membership, _workspace_id):
        raise MemberAccessResolutionError(
            "workspace_access_assignment_missing",
            "No active V2 assignment exists.",
        )

    monkeypatch.setattr(
        "app.api.authorization_v2_deps.resolve_member_access",
        missing_assignment,
    )

    with pytest.raises(HTTPException) as error:
        get_v2_workspace_authorization(
            91,
            request=SimpleNamespace(state=SimpleNamespace()),
            db=db,
            current_user=user,
        )

    assert error.value.status_code == 403
    assert error.value.detail["code"] == "workspace_access_assignment_missing"


def test_v2_domain_guard_allows_read_only_for_read_requirement():
    effective = SimpleNamespace(
        assignment_id=10,
        assignment_version=1,
        domain_access={"claim_operations": "read_only"},
        capabilities=frozenset(),
        elevated_actions=frozenset(),
        resource_scoped_domains=frozenset(),
        conflicting_domains=frozenset(),
    )
    access = SimpleNamespace(effective_access=effective)
    guard = require_v2_domain_access("claim_operations", "read_only")

    assert guard(access=access) is access


def test_v2_domain_guard_denies_read_only_for_operating_requirement():
    effective = SimpleNamespace(
        assignment_id=10,
        assignment_version=1,
        domain_access={"claim_operations": "read_only"},
        capabilities=frozenset(),
        elevated_actions=frozenset(),
        resource_scoped_domains=frozenset(),
        conflicting_domains=frozenset(),
    )
    access = SimpleNamespace(effective_access=effective)
    guard = require_v2_domain_access("claim_operations", "operating")

    with pytest.raises(HTTPException) as error:
        guard(access=access)

    assert error.value.status_code == 403
    assert error.value.detail["code"] == "workspace_domain_access_denied"
    assert error.value.detail["actual_level"] == "read_only"
