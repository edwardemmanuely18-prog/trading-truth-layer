from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services.administration_v2.access_catalog import (
    DOMAIN_KEYS,
    WORKSPACE_OWNER_BASELINE_CODE,
    WORKSPACE_OWNER_BASELINE_CODE_V1,
    WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS,
    WORKSPACE_OWNER_BASELINE_CODES,
    WORKSPACE_OWNER_DOMAIN_ACCESS_BY_BASELINE,
    WORKSPACE_OWNER_V1_DOMAIN_ACCESS,
    CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE,
    CUSTOMER_PRE_SUBSCRIPTION_BASELINE_DOMAIN_ACCESS,
)
from app.services.administration_v2.access_profiles import _owner_profile_baseline_code
from app.services.authorization_v2.capabilities import (
    CLAIMS_MANAGE,
    WORKSPACE_SETTINGS_MANAGE,
    MEMBERSHIP_ADMINISTER,
)
from app.services.authorization_v2.member_access_resolver import (
    build_effective_member_access,
)

NOW = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)
WORKSPACE_ID = 410
MEMBERSHIP_ID = 510
ASSIGNMENT_ID = 810


def _effective_owner_access(baseline_code=WORKSPACE_OWNER_BASELINE_CODE, *, role="owner"):
    membership = SimpleNamespace(
        id=MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        membership_status="active",
        role=role,
    )
    assignment = SimpleNamespace(
        id=ASSIGNMENT_ID,
        workspace_id=WORKSPACE_ID,
        membership_id=MEMBERSHIP_ID,
        status="active",
        starts_at=NOW - timedelta(minutes=1),
        expires_at=None,
        assignment_version=2,
        assignment_source="profile",
        baseline_code=baseline_code,
    )
    scopes = []
    grants = []
    for index, domain in enumerate(DOMAIN_KEYS, start=1):
        scopes.append(SimpleNamespace(
            id=9000 + index,
            assignment_id=ASSIGNMENT_ID,
            workspace_id=WORKSPACE_ID,
            domain_key=domain,
            scope_kind="workspace",
            effective_at=None,
            expires_at=None,
        ))
        grants.append(SimpleNamespace(
            assignment_id=ASSIGNMENT_ID,
            workspace_id=WORKSPACE_ID,
            domain_key=domain,
            access_level=(
                CUSTOMER_PRE_SUBSCRIPTION_BASELINE_DOMAIN_ACCESS
                if baseline_code == CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE
                else WORKSPACE_OWNER_DOMAIN_ACCESS_BY_BASELINE.get(
                    baseline_code, WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS
                )
            )[domain],
            status="active",
            expires_at=None,
            scope_assignment_id=9000 + index,
        ))
    return build_effective_member_access(
        membership=membership,
        assignment=assignment,
        domain_grants=grants,
        scopes=scopes,
        elevated_grants=[],
        workspace_id=WORKSPACE_ID,
        at=NOW,
    )


def test_owner_v2_matrix_is_operating_across_all_nine_domains():
    assert set(WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS) == set(DOMAIN_KEYS)
    assert set(WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS.values()) == {"operating"}
    assert WORKSPACE_OWNER_BASELINE_CODE == "workspace_owner_v2"
    assert WORKSPACE_OWNER_BASELINE_CODE_V1 in WORKSPACE_OWNER_BASELINE_CODES


def test_owner_v2_resolves_to_governance_administer_without_claim_lifecycle_grants():
    access = _effective_owner_access()
    assert access.domain_access == WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS
    assert access.elevated_actions == frozenset()
    assert MEMBERSHIP_ADMINISTER in access.capabilities
    assert CLAIMS_MANAGE in access.capabilities
    assert WORKSPACE_SETTINGS_MANAGE in access.capabilities
    assert not any(action in access.capabilities for action in {
        "claim_operations.approve", "claim_operations.publish", "claim_operations.lock"
    })


def test_customer_pre_subscription_baseline_does_not_receive_owner_administer():
    access = _effective_owner_access(CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE, role="owner")

    assert access.domain_access["administration"] == "operating"
    assert access.domain_access["claim_operations"] == "read_only"
    assert MEMBERSHIP_ADMINISTER not in access.capabilities
    assert ("administration", "administer") not in access.elevated_actions
    assert ("claim_operations", "verify") not in access.elevated_actions
    assert ("claim_operations", "publish") not in access.elevated_actions
    assert ("claim_operations", "lock") not in access.elevated_actions
    assert WORKSPACE_SETTINGS_MANAGE not in access.capabilities


def test_owner_v2_governance_administer_comes_from_canonical_baseline_not_legacy_role():
    owner_access = _effective_owner_access(role="owner")
    changed_legacy_role_access = _effective_owner_access(role="member")
    owner_role_without_owner_baseline = _effective_owner_access(
        baseline_code=None,
        role="owner",
    )

    assert MEMBERSHIP_ADMINISTER in owner_access.capabilities
    assert MEMBERSHIP_ADMINISTER in changed_legacy_role_access.capabilities
    assert MEMBERSHIP_ADMINISTER not in owner_role_without_owner_baseline.capabilities
    assert owner_access.elevated_actions == frozenset()
    assert changed_legacy_role_access.elevated_actions == frozenset()
    assert WORKSPACE_SETTINGS_MANAGE in changed_legacy_role_access.capabilities


def test_delegated_workspace_administrator_operating_profile_does_not_receive_owner_administer():
    delegated_access = _effective_owner_access(baseline_code=None, role="member")
    role_label_without_owner_baseline = _effective_owner_access(baseline_code=None, role="owner")

    assert delegated_access.domain_access["administration"] == "operating"
    assert MEMBERSHIP_ADMINISTER not in delegated_access.capabilities
    assert MEMBERSHIP_ADMINISTER not in role_label_without_owner_baseline.capabilities
    assert ("administration", "administer") not in delegated_access.elevated_actions
    assert ("administration", "administer") not in role_label_without_owner_baseline.elevated_actions


def test_owner_v1_historical_baseline_keeps_administer_regardless_of_legacy_role():
    access = _effective_owner_access(WORKSPACE_OWNER_BASELINE_CODE_V1, role="member")

    assert access.domain_access["administration"] == "operating"
    assert MEMBERSHIP_ADMINISTER in access.capabilities
    assert access.elevated_actions == frozenset()
    assert access.domain_access["claim_operations"] == "read_only"


def test_historical_owner_v1_matrix_is_retained_for_existing_assignments():
    assert WORKSPACE_OWNER_V1_DOMAIN_ACCESS["administration"] == "operating"
    assert all(
        WORKSPACE_OWNER_V1_DOMAIN_ACCESS[domain] == "read_only"
        for domain in DOMAIN_KEYS if domain != "administration"
    )
    # V1 remains a recognized historical marker; the runtime still applies
    # only the actual grant matrix carried by the assignment.
    assert WORKSPACE_OWNER_BASELINE_CODE_V1 in WORKSPACE_OWNER_BASELINE_CODES


def test_canonical_system_owner_profile_gets_v2_marker_only_for_full_workspace_scope():
    profile = SimpleNamespace(profile_type="system", profile_code="workspace_owner")
    grants = [
        SimpleNamespace(domain_key=domain, access_level="operating")
        for domain in DOMAIN_KEYS
    ]
    scopes = [{"scope_kind": "workspace", "domain": None}]
    assert _owner_profile_baseline_code(
        profile, grants, set(), scopes, subject_role="owner"
    ) == WORKSPACE_OWNER_BASELINE_CODE


def test_canonical_system_owner_v1_profile_keeps_the_historical_v1_marker():
    profile = SimpleNamespace(profile_type="system", profile_code="workspace_owner")
    grants = [
        SimpleNamespace(domain_key=domain, access_level=level)
        for domain, level in WORKSPACE_OWNER_V1_DOMAIN_ACCESS.items()
    ]
    assert _owner_profile_baseline_code(
        profile, grants, set(), [{"scope_kind": "workspace", "domain": None}],
        subject_role="owner",
    ) == WORKSPACE_OWNER_BASELINE_CODE_V1


def test_custom_profile_cannot_claim_system_owner_baseline():
    profile = SimpleNamespace(profile_type="custom", profile_code="workspace_owner")
    grants = [
        SimpleNamespace(domain_key=domain, access_level="operating")
        for domain in DOMAIN_KEYS
    ]
    assert _owner_profile_baseline_code(
        profile, grants, set(), [{"scope_kind": "workspace", "domain": None}],
        subject_role="member",
    ) is None


def test_canonical_owner_profile_rejects_domain_overrides():
    profile = SimpleNamespace(profile_type="system", profile_code="workspace_owner")
    grants = [
        SimpleNamespace(domain_key=domain, access_level="operating")
        for domain in DOMAIN_KEYS
    ]
    with pytest.raises(HTTPException) as error:
        _owner_profile_baseline_code(
            profile, grants, {"claim_operations"},
            [{"scope_kind": "workspace", "domain": None}],
            subject_role="owner",
        )
    assert error.value.status_code == 422


def test_canonical_owner_profile_rejects_resource_scoped_access():
    profile = SimpleNamespace(profile_type="system", profile_code="workspace_owner")
    grants = [
        SimpleNamespace(domain_key=domain, access_level="operating")
        for domain in DOMAIN_KEYS
    ]
    with pytest.raises(HTTPException) as error:
        _owner_profile_baseline_code(
            profile, grants, set(),
            [{"scope_kind": "account", "domain": None}],
            subject_role="owner",
        )
    assert error.value.status_code == 422


def test_canonical_owner_profile_cannot_be_assigned_to_regular_member():
    profile = SimpleNamespace(profile_type="system", profile_code="workspace_owner")
    grants = [
        SimpleNamespace(domain_key=domain, access_level="operating")
        for domain in DOMAIN_KEYS
    ]
    with pytest.raises(HTTPException) as error:
        _owner_profile_baseline_code(
            profile, grants, set(),
            [{"scope_kind": "workspace", "domain": None}],
            subject_role="member",
        )
    assert error.value.status_code == 409


def test_owner_v2_grants_membership_administer_without_general_administer_or_approval():
    access = _effective_owner_access()

    # Workspace Owner governance is a dedicated membership capability, not a
    # generic Administration: Administer elevated action. This keeps Roles V2
    # decisions and elevated permission approval behind their independent guard.
    assert MEMBERSHIP_ADMINISTER in access.capabilities
    assert ("administration", "administer") not in access.elevated_actions
    assert ("administration", "approve") not in access.elevated_actions
    assert ("claim_operations", "verify") not in access.elevated_actions
    assert ("claim_operations", "publish") not in access.elevated_actions
    assert ("claim_operations", "lock") not in access.elevated_actions


def test_v1_owner_baseline_keeps_its_historical_matrix():
    assert WORKSPACE_OWNER_DOMAIN_ACCESS_BY_BASELINE[WORKSPACE_OWNER_BASELINE_CODE_V1] == WORKSPACE_OWNER_V1_DOMAIN_ACCESS
    assert WORKSPACE_OWNER_DOMAIN_ACCESS_BY_BASELINE[WORKSPACE_OWNER_BASELINE_CODE] == WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS


def test_owner_v2_matrix_includes_operating_dashboard_access():
    access = _effective_owner_access()
    from app.services.authorization_v2.member_access_resolver import require_domain_level

    assert access.domain_access["dashboard"] == "operating"
    require_domain_level(access, "dashboard", "operating")


def test_initial_owner_provisioning_rejects_a_regular_member(monkeypatch):
    from app.services.administration_v2 import membership_lifecycle

    class DB:
        def query(self, _model):
            raise AssertionError("The owner designation must be checked before database access.")

    member = SimpleNamespace(
        id=MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        membership_status="active",
        role="member",
    )
    with pytest.raises(HTTPException) as error:
        membership_lifecycle.ensure_initial_membership_assignment(
            DB(),
            membership=member,
            actor_user_id=MEMBERSHIP_ID,
            owner_baseline=True,
            reason="Initial owner baseline must reject non-owner subjects.",
        )
    assert error.value.status_code == 409



def test_initial_owner_provisioning_issues_v2_baseline(monkeypatch):
    from app.services.administration_v2 import membership_lifecycle

    class Query:
        def filter(self, *_args, **_kwargs):
            return self

        def order_by(self, *_args, **_kwargs):
            return self

        def first(self):
            return None

        def all(self):
            return []

    class DB:
        def query(self, _model):
            return Query()

    captured = {}

    def capture(_db, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(**kwargs)

    monkeypatch.setattr(membership_lifecycle, "create_access_assignment", capture)
    owner = SimpleNamespace(
        id=MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        membership_status="active",
        role="owner",
    )
    membership_lifecycle.ensure_initial_membership_assignment(
        DB(),
        membership=owner,
        actor_user_id=MEMBERSHIP_ID,
        owner_baseline=True,
        reason="Initial canonical workspace owner access baseline.",
    )

    assert captured["baseline_code"] == WORKSPACE_OWNER_BASELINE_CODE
    assert captured["status"] == "active"
    assert captured["domain_access"] == [
        {"domain": domain, "access_level": "operating"} for domain in DOMAIN_KEYS
    ]
