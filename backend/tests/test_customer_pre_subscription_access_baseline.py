from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services.administration_v2.access_catalog import (
    CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE,
    CUSTOMER_PRE_SUBSCRIPTION_BASELINE_DOMAIN_ACCESS,
    DOMAIN_KEYS,
    SYSTEM_ACCESS_BASELINE_CODES,
    WORKSPACE_OWNER_BASELINE_CODE,
    WORKSPACE_OWNER_BASELINE_CODES,
    WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS,
)
from app.services.administration_v2 import membership_lifecycle
from app.services.authorization_v2.capabilities import WORKSPACE_SETTINGS_MANAGE
from app.services.authorization_v2.member_access_resolver import build_effective_member_access

NOW = datetime(2026, 11, 22, 5, 30, tzinfo=timezone.utc)
WORKSPACE_ID = 902
MEMBERSHIP_ID = 903


def _active_owner():
    return SimpleNamespace(
        id=MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        membership_status="active",
        role="owner",
        user_id=904,
    )


class _Query:
    def __init__(self, *, first_value=None, all_values=None):
        self.first_value = first_value
        self.all_values = all_values or []

    def filter(self, *_args, **_kwargs):
        return self

    def order_by(self, *_args, **_kwargs):
        return self

    def first(self):
        return self.first_value

    def all(self):
        return list(self.all_values)


class _InitialAssignmentDB:
    def query(self, _model):
        return _Query(first_value=None, all_values=[])


def test_customer_pre_subscription_catalog_is_exact_and_distinct_from_owner_profiles():
    assert set(CUSTOMER_PRE_SUBSCRIPTION_BASELINE_DOMAIN_ACCESS) == set(DOMAIN_KEYS)
    assert CUSTOMER_PRE_SUBSCRIPTION_BASELINE_DOMAIN_ACCESS["administration"] == "operating"
    assert all(
        CUSTOMER_PRE_SUBSCRIPTION_BASELINE_DOMAIN_ACCESS[domain] == "read_only"
        for domain in DOMAIN_KEYS
        if domain != "administration"
    )
    assert CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE == "customer_pre_subscription_v2"
    assert CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE in SYSTEM_ACCESS_BASELINE_CODES
    assert CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE not in WORKSPACE_OWNER_BASELINE_CODES
    assert WORKSPACE_OWNER_BASELINE_CODE == "workspace_owner_v2"
    assert set(WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS) == set(DOMAIN_KEYS)
    assert set(WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS.values()) == {"operating"}


def test_initial_customer_provisioning_issues_customer_matrix_not_owner_matrix(monkeypatch):
    captured = {}

    def capture(_db, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(**kwargs)

    monkeypatch.setattr(membership_lifecycle, "create_access_assignment", capture)
    result = membership_lifecycle.ensure_initial_membership_assignment(
        _InitialAssignmentDB(),
        membership=_active_owner(),
        actor_user_id=904,
        customer_pre_subscription_baseline=True,
        reason="Initial customer pre-subscription access baseline.",
    )

    assert result.baseline_code == CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE
    assert captured["baseline_code"] == CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE
    assert captured["status"] == "active"
    assert captured["domain_access"] == [
        {"domain": domain, "access_level": CUSTOMER_PRE_SUBSCRIPTION_BASELINE_DOMAIN_ACCESS[domain]}
        for domain in DOMAIN_KEYS
    ]
    assert not captured.get("elevated_permissions")
    assert captured["scopes"] == [{"scope_kind": "workspace"}]


def test_customer_baseline_rejects_non_owner_before_database_access():
    class NoQueryDB:
        def query(self, _model):
            raise AssertionError("Non-owner rejection must happen before database access.")

    member = SimpleNamespace(
        id=MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        membership_status="active",
        role="member",
    )
    with pytest.raises(HTTPException) as error:
        membership_lifecycle.ensure_initial_membership_assignment(
            NoQueryDB(),
            membership=member,
            actor_user_id=904,
            customer_pre_subscription_baseline=True,
        )
    assert error.value.status_code == 409


def test_customer_and_full_workspace_owner_baselines_are_mutually_exclusive():
    with pytest.raises(HTTPException) as error:
        membership_lifecycle.ensure_initial_membership_assignment(
            _InitialAssignmentDB(),
            membership=_active_owner(),
            actor_user_id=904,
            owner_baseline=True,
            customer_pre_subscription_baseline=True,
        )
    assert error.value.status_code == 422


def test_create_access_assignment_accepts_only_exact_customer_matrix_and_active_owner(monkeypatch):
    from app.models.workspace_membership import WorkspaceMembership
    from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
    from app.models.workspace_domain_access_grant import WorkspaceDomainAccessGrant

    owner = _active_owner()

    class DB:
        def __init__(self):
            self.rows = []

        def query(self, model):
            assert model is WorkspaceMembership
            return _Query(first_value=owner)

        def add(self, row):
            self.rows.append(row)

        def flush(self):
            for row in self.rows:
                if isinstance(row, WorkspaceMemberAccessAssignment) and row.id is None:
                    row.id = 1201

    scope_counter = {"value": 0}

    def fake_make_scope(_db, *, assignment, workspace_id, domain, scope):
        scope_counter["value"] += 1
        return SimpleNamespace(
            id=scope_counter["value"],
            scope_kind=scope["scope_kind"],
            resource_kind=scope["resource_kind"],
            resource_id=scope["resource_id"],
            domain_key=domain,
        )

    monkeypatch.setattr(membership_lifecycle, "_make_scope", fake_make_scope)
    db = DB()
    assignment = membership_lifecycle.create_access_assignment(
        db,
        workspace_id=WORKSPACE_ID,
        actor_user_id=904,
        membership_id=MEMBERSHIP_ID,
        status="active",
        assignment_version=1,
        domain_access=[
            {"domain": domain, "access_level": CUSTOMER_PRE_SUBSCRIPTION_BASELINE_DOMAIN_ACCESS[domain]}
            for domain in DOMAIN_KEYS
        ],
        scopes=[{"scope_kind": "workspace"}],
        baseline_code=CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE,
        reason="Initial customer pre-subscription access baseline.",
    )

    grants = [row for row in db.rows if isinstance(row, WorkspaceDomainAccessGrant)]
    assert assignment.baseline_code == CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE
    assert len(grants) == len(DOMAIN_KEYS)
    assert {grant.domain_key: grant.access_level for grant in grants} == CUSTOMER_PRE_SUBSCRIPTION_BASELINE_DOMAIN_ACCESS
    assert all(grant.status == "active" for grant in grants)


def test_customer_baseline_marker_rejects_a_noncanonical_matrix_before_writing():
    class NoQueryDB:
        def query(self, _model):
            raise AssertionError("Canonical matrix mismatch must fail before database access.")

        def add(self, _row):
            raise AssertionError("No assignment may be written for a mismatched marker.")

    mismatched = dict(CUSTOMER_PRE_SUBSCRIPTION_BASELINE_DOMAIN_ACCESS)
    mismatched["administration"] = "read_only"
    with pytest.raises(HTTPException) as error:
        membership_lifecycle.create_access_assignment(
            NoQueryDB(),
            workspace_id=WORKSPACE_ID,
            actor_user_id=904,
            membership_id=MEMBERSHIP_ID,
            status="active",
            domain_access=[
                {"domain": domain, "access_level": mismatched[domain]}
                for domain in DOMAIN_KEYS
            ],
            scopes=[{"scope_kind": "workspace"}],
            baseline_code=CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE,
        )
    assert error.value.status_code == 422


def test_customer_baseline_does_not_inherit_workspace_owner_only_settings_capability():
    membership = _active_owner()
    assignment = SimpleNamespace(
        id=1201,
        workspace_id=WORKSPACE_ID,
        membership_id=MEMBERSHIP_ID,
        status="active",
        starts_at=NOW - timedelta(minutes=1),
        expires_at=None,
        assignment_version=1,
        assignment_source="manual",
        baseline_code=CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE,
    )
    scopes = []
    grants = []
    for index, domain in enumerate(DOMAIN_KEYS, start=1):
        scopes.append(SimpleNamespace(
            id=1300 + index,
            assignment_id=assignment.id,
            workspace_id=WORKSPACE_ID,
            domain_key=domain,
            scope_kind="workspace",
            effective_at=None,
            expires_at=None,
        ))
        grants.append(SimpleNamespace(
            assignment_id=assignment.id,
            workspace_id=WORKSPACE_ID,
            domain_key=domain,
            access_level=CUSTOMER_PRE_SUBSCRIPTION_BASELINE_DOMAIN_ACCESS[domain],
            status="active",
            expires_at=None,
            scope_assignment_id=1300 + index,
        ))

    access = build_effective_member_access(
        membership=membership,
        assignment=assignment,
        domain_grants=grants,
        scopes=scopes,
        elevated_grants=[],
        workspace_id=WORKSPACE_ID,
        at=NOW,
    )

    assert access.domain_access == CUSTOMER_PRE_SUBSCRIPTION_BASELINE_DOMAIN_ACCESS
    assert access.elevated_actions == frozenset()
    assert WORKSPACE_SETTINGS_MANAGE not in access.capabilities


def test_workspace_creation_route_uses_shared_customer_provisioner_and_preserves_defaults(monkeypatch):
    from app.api.routes import workspaces

    workspace = SimpleNamespace(
        id=902,
        name="Customer Workspace",
        plan_code="sandbox",
        billing_status="inactive",
        claim_limit=5,
        trade_limit=1000,
        member_limit=3,
        storage_limit_mb=100,
    )
    membership = SimpleNamespace(
        id=903,
        workspace_id=902,
        user_id=904,
        role="owner",
        membership_status="active",
    )
    captured = {}

    def provision(_db, **kwargs):
        captured.update(kwargs)
        return workspace, membership

    class FakeDB:
        def __init__(self):
            self.committed = False
            self.refreshed = None

        def commit(self):
            self.committed = True

        def refresh(self, row):
            self.refreshed = row

    monkeypatch.setattr(workspaces, "provision_workspace_with_owner", provision)
    db = FakeDB()

    result = workspaces.create_workspace(
        workspaces.CreateWorkspacePayload(name="Customer Workspace"),
        db=db,
        current_user=SimpleNamespace(id=904),
    )

    assert captured["user_id"] == 904
    assert captured["workspace_name"] == "Customer Workspace"
    assert captured["workspace_overrides"] == {
        "plan_code": "sandbox",
        "billing_status": "inactive",
        "claim_limit": 5,
        "trade_limit": 1000,
        "member_limit": 3,
        "storage_limit_mb": 100,
    }
    assert captured["baseline_reason"] == "Initial customer pre-subscription access baseline."
    assert db.committed is True
    assert db.refreshed is workspace
    assert result == {
        "workspace_id": 902,
        "workspace_name": "Customer Workspace",
        "workspace_role": "owner",
    }


def test_members_routes_preserve_customer_and_workspace_owner_system_baselines(monkeypatch):
    from app.api.routes import members_v2

    for baseline_code in (
        CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE,
        "workspace_owner_v1",
        WORKSPACE_OWNER_BASELINE_CODE,
    ):
        assignment = SimpleNamespace(id=1401, baseline_code=baseline_code)
        with pytest.raises(HTTPException) as error:
            members_v2._reject_system_access_baseline_replacement(
                assignment,
                operation="access replacement",
            )
        assert error.value.status_code == 409
        assert baseline_code in str(error.value.detail)

    # A regular assignment remains editable through the ordinary member route.
    members_v2._reject_system_access_baseline_replacement(
        SimpleNamespace(id=1402, baseline_code=None),
        operation="access replacement",
    )


def test_roles_profile_assignment_cannot_replace_customer_pre_subscription_baseline():
    from app.api.routes import roles_v2

    with pytest.raises(HTTPException) as error:
        roles_v2._reject_system_access_baseline_profile_replacement(
            SimpleNamespace(
                id=1403,
                baseline_code=CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE,
            )
        )
    assert error.value.status_code == 409
    assert CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE in str(error.value.detail)

    # The canonical Workspace Owner V2 protection remains in force.
    with pytest.raises(HTTPException) as owner_error:
        roles_v2._reject_system_access_baseline_profile_replacement(
            SimpleNamespace(id=1404, baseline_code=WORKSPACE_OWNER_BASELINE_CODE)
        )
    assert owner_error.value.status_code == 409


def test_members_frontend_treats_every_system_baseline_as_identity_only():
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[2]
    page = repo_root / "frontend" / "src" / "app" / "workspace" / "[workspaceId]" / "members" / "page.tsx"
    source = page.read_text(encoding="utf-8")
    assert "if (selectedMember.access?.baseline_code)" in source
    assert "Save identity metadata" in source
    assert "Canonical system baseline" in source
    assert 'selectedMember.access?.baseline_code === "workspace_owner_v2"' not in source
