from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services.administration_v2 import workspace_provisioning
from app.services.administration_v2.access_catalog import CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE


class _ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one(self):
        return self.value


class _Query:
    def __init__(self, *, row, label, events):
        self.row = row
        self.label = label
        self.events = events

    def filter(self, *_args, **_kwargs):
        self.events.append(f"filter:{self.label}")
        return self

    def first(self):
        self.events.append(f"first:{self.label}")
        return self.row


class _DB:
    def __init__(self, *, workspace, membership, workspace_id=12001):
        self.workspace = workspace
        self.membership = membership
        self.workspace_id = workspace_id
        self.events = []
        self.executed_sql = None
        self.executed_params = None
        self.flush_count = 0

    def execute(self, statement, params):
        self.executed_sql = str(statement)
        self.executed_params = dict(params)
        self.events.append("execute:definer")
        return _ScalarResult(self.workspace_id)

    def query(self, model):
        if model is workspace_provisioning.WorkspaceMembership:
            self.events.append("query:membership")
            return _Query(row=self.membership, label="membership", events=self.events)
        if model is workspace_provisioning.Workspace:
            self.events.append("query:workspace")
            return _Query(row=self.workspace, label="workspace", events=self.events)
        raise AssertionError(f"Unexpected query model: {model!r}")

    def flush(self):
        self.flush_count += 1
        self.events.append("flush")


def _valid_rows():
    return (
        SimpleNamespace(
            id=12001,
            name="Provisioned Workspace",
            plan_code="starter",
            billing_status="inactive",
            claim_limit=5,
            trade_limit=1000,
            member_limit=3,
            storage_limit_mb=500,
        ),
        SimpleNamespace(
            id=12002,
            workspace_id=12001,
            user_id=12003,
            role="owner",
            membership_status="active",
        ),
    )


def test_provisioner_uses_definer_verifies_owner_then_creates_customer_baseline(monkeypatch):
    workspace, membership = _valid_rows()
    db = _DB(workspace=workspace, membership=membership)
    events = []

    monkeypatch.setattr(
        workspace_provisioning,
        "set_rls_user_context",
        lambda _db, user_id: events.append(("user_scope", user_id)),
    )
    monkeypatch.setattr(
        workspace_provisioning,
        "set_rls_workspace_context",
        lambda _db, user_id, workspace_id: events.append(("workspace_scope", user_id, workspace_id)),
    )

    def create_baseline(_db, **kwargs):
        events.append(("baseline", kwargs["customer_pre_subscription_baseline"], kwargs["actor_user_id"]))
        return SimpleNamespace(baseline_code=CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE)

    monkeypatch.setattr(workspace_provisioning, "ensure_initial_membership_assignment", create_baseline)

    actual_workspace, actual_membership = workspace_provisioning.provision_workspace_with_owner(
        db,
        user_id=12003,
        workspace_name="  Provisioned Workspace  ",
    )

    assert actual_workspace is workspace
    assert actual_membership is membership
    assert "public.ttl_create_workspace_with_owner" in db.executed_sql
    assert db.executed_params == {
        "workspace_name": "Provisioned Workspace",
        "user_id": 12003,
    }
    assert events == [
        ("user_scope", 12003),
        ("workspace_scope", 12003, 12001),
        ("baseline", True, 12003),
    ]
    assert db.events.index("first:membership") < db.events.index("query:workspace")
    assert db.flush_count == 1
    assert db.events[-1] == "flush"


def test_provisioner_applies_only_fixed_server_authored_workspace_overrides(monkeypatch):
    workspace, membership = _valid_rows()
    db = _DB(workspace=workspace, membership=membership)
    monkeypatch.setattr(workspace_provisioning, "set_rls_user_context", lambda *_: None)
    monkeypatch.setattr(workspace_provisioning, "set_rls_workspace_context", lambda *_: None)
    monkeypatch.setattr(
        workspace_provisioning,
        "ensure_initial_membership_assignment",
        lambda *_args, **_kwargs: SimpleNamespace(baseline_code=CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE),
    )

    result, _ = workspace_provisioning.provision_workspace_with_owner(
        db,
        user_id=12003,
        workspace_name="Provisioned Workspace",
        workspace_overrides={
            "plan_code": "sandbox",
            "billing_status": "inactive",
            "claim_limit": 5,
            "trade_limit": 1000,
            "member_limit": 3,
            "storage_limit_mb": 100,
        },
    )

    assert result.plan_code == "sandbox"
    assert result.billing_status == "inactive"
    assert result.claim_limit == 5
    assert result.trade_limit == 1000
    assert result.member_limit == 3
    assert result.storage_limit_mb == 100


def test_provisioner_fails_closed_before_workspace_scope_when_owner_membership_is_missing(monkeypatch):
    workspace, _membership = _valid_rows()
    db = _DB(workspace=workspace, membership=None)
    workspace_scopes = []
    monkeypatch.setattr(workspace_provisioning, "set_rls_user_context", lambda *_: None)
    monkeypatch.setattr(
        workspace_provisioning,
        "set_rls_workspace_context",
        lambda *_: workspace_scopes.append(True),
    )
    monkeypatch.setattr(
        workspace_provisioning,
        "ensure_initial_membership_assignment",
        lambda *_args, **_kwargs: pytest.fail("No baseline may be created without an active owner membership."),
    )

    with pytest.raises(HTTPException) as error:
        workspace_provisioning.provision_workspace_with_owner(
            db,
            user_id=12003,
            workspace_name="Provisioned Workspace",
        )

    assert error.value.status_code == 503
    assert workspace_scopes == []


def test_provisioner_rejects_wrong_existing_system_baseline(monkeypatch):
    workspace, membership = _valid_rows()
    db = _DB(workspace=workspace, membership=membership)
    monkeypatch.setattr(workspace_provisioning, "set_rls_user_context", lambda *_: None)
    monkeypatch.setattr(workspace_provisioning, "set_rls_workspace_context", lambda *_: None)
    monkeypatch.setattr(
        workspace_provisioning,
        "ensure_initial_membership_assignment",
        lambda *_args, **_kwargs: SimpleNamespace(baseline_code="workspace_owner_v2"),
    )

    with pytest.raises(HTTPException) as error:
        workspace_provisioning.provision_workspace_with_owner(
            db,
            user_id=12003,
            workspace_name="Provisioned Workspace",
        )

    assert error.value.status_code == 409
    assert "unexpected active system baseline" in error.value.detail


@pytest.mark.parametrize(
    "overrides",
    [
        {"paddle_customer_id": "must-not-be-writable"},
        {"storage_limit_mb": True},
        {"claim_limit": -1},
        {"plan_code": "   "},
    ],
)
def test_provisioner_rejects_invalid_or_unapproved_overrides_before_database_access(monkeypatch, overrides):
    db_calls = []
    monkeypatch.setattr(workspace_provisioning, "set_rls_user_context", lambda *_: db_calls.append("context"))

    with pytest.raises(HTTPException) as error:
        workspace_provisioning.provision_workspace_with_owner(
            _DB(workspace=None, membership=None),
            user_id=12003,
            workspace_name="Provisioned Workspace",
            workspace_overrides=overrides,
        )

    assert error.value.status_code == 422
    assert db_calls == []


@pytest.mark.parametrize(
    "membership_changes",
    [
        {"membership_status": "revoked"},
        {"role": "member"},
    ],
)
def test_provisioner_rejects_non_active_or_non_owner_membership_before_workspace_scope(
    monkeypatch, membership_changes
):
    workspace, membership = _valid_rows()
    for field, value in membership_changes.items():
        setattr(membership, field, value)
    db = _DB(workspace=workspace, membership=membership)
    scopes = []
    monkeypatch.setattr(workspace_provisioning, "set_rls_user_context", lambda *_: None)
    monkeypatch.setattr(
        workspace_provisioning,
        "set_rls_workspace_context",
        lambda *_: scopes.append("workspace"),
    )
    monkeypatch.setattr(
        workspace_provisioning,
        "ensure_initial_membership_assignment",
        lambda *_args, **_kwargs: pytest.fail("Baseline must not be issued to an inactive or non-owner membership."),
    )

    with pytest.raises(HTTPException) as error:
        workspace_provisioning.provision_workspace_with_owner(
            db, user_id=12003, workspace_name="Provisioned Workspace"
        )

    assert error.value.status_code == 503
    assert scopes == []


def test_provisioner_rejects_boolean_user_identity_before_database_access(monkeypatch):
    database_calls = []
    monkeypatch.setattr(
        workspace_provisioning, "set_rls_user_context", lambda *_: database_calls.append("context")
    )
    with pytest.raises(HTTPException) as error:
        workspace_provisioning.provision_workspace_with_owner(
            _DB(workspace=None, membership=None),
            user_id=True,
            workspace_name="Provisioned Workspace",
        )
    assert error.value.status_code == 422
    assert database_calls == []



def test_provisioner_materializes_entitlements_only_when_flag_and_call_opt_in_are_enabled(monkeypatch):
    workspace, membership = _valid_rows()
    db = _DB(workspace=workspace, membership=membership)
    events = []
    calls = []

    monkeypatch.setattr(
        workspace_provisioning,
        "settings",
        SimpleNamespace(TTL_WORKSPACE_ENTITLEMENT_MATERIALIZATION_V2_ENABLED=True),
    )
    monkeypatch.setattr(
        workspace_provisioning,
        "set_rls_user_context",
        lambda _db, user_id: events.append(("user_scope", user_id)),
    )
    monkeypatch.setattr(
        workspace_provisioning,
        "set_rls_workspace_context",
        lambda _db, user_id, workspace_id: events.append(("workspace_scope", user_id, workspace_id)),
    )
    monkeypatch.setattr(
        workspace_provisioning,
        "ensure_initial_membership_assignment",
        lambda _db, **_kwargs: SimpleNamespace(
            baseline_code=CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE
        ),
    )
    monkeypatch.setattr(
        workspace_provisioning,
        "materialize_workspace_entitlements",
        lambda _db, **kwargs: calls.append(dict(kwargs)) or {
            "workspace_id": kwargs["workspace_id"],
            "materialized_grants": 157,
        },
    )

    workspace_provisioning.provision_workspace_with_owner(
        db,
        user_id=12003,
        workspace_name="Provisioned Workspace",
        materialize_entitlements=True,
    )

    assert events == [
        ("user_scope", 12003),
        ("workspace_scope", 12003, 12001),
    ]
    assert calls == [
        {"workspace_id": 12001, "actor_user_id": 12003},
    ]
    assert db.events[-1] == "flush"



def test_registration_sandbox_defaults_flush_before_entitlement_materialization(monkeypatch):
    workspace, membership = _valid_rows()
    db = _DB(workspace=workspace, membership=membership)
    events = []
    materialized = []

    monkeypatch.setattr(
        workspace_provisioning,
        "settings",
        SimpleNamespace(
            TTL_WORKSPACE_ENTITLEMENT_MATERIALIZATION_V2_ENABLED=False,
            TTL_ENTITLEMENTS_V2_ENABLED=True,
        ),
    )
    monkeypatch.setattr(
        workspace_provisioning,
        "set_rls_user_context",
        lambda _db, user_id: events.append(("user_scope", user_id)),
    )
    monkeypatch.setattr(
        workspace_provisioning,
        "set_rls_workspace_context",
        lambda _db, user_id, workspace_id: events.append(("workspace_scope", user_id, workspace_id)),
    )
    monkeypatch.setattr(
        workspace_provisioning,
        "ensure_initial_membership_assignment",
        lambda _db, **_kwargs: SimpleNamespace(
            baseline_code=CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE
        ),
    )

    def materialize(_db, **kwargs):
        # The server-authored Workspace override values must already be visible
        # to the SECURITY DEFINER materializer; autoflush is disabled.
        assert db.flush_count == 1
        assert workspace.plan_code == "sandbox"
        assert workspace.claim_limit == 3
        assert workspace.member_limit == 1
        materialized.append(dict(kwargs))
        return {"workspace_id": kwargs["workspace_id"], "materialized_grants": 15}

    monkeypatch.setattr(
        workspace_provisioning,
        "materialize_workspace_entitlements",
        materialize,
    )

    workspace_provisioning.provision_workspace_with_owner(
        db,
        user_id=12003,
        workspace_name="New Sandbox Workspace",
        workspace_overrides={
            "plan_code": "sandbox",
            "billing_status": "inactive",
            "claim_limit": 3,
            "trade_limit": 1000,
            "member_limit": 1,
            "storage_limit_mb": 100,
        },
        materialize_entitlements=True,
    )

    assert materialized == [{"workspace_id": 12001, "actor_user_id": 12003}]
    assert db.flush_count == 2
    assert events == [
        ("user_scope", 12003),
        ("workspace_scope", 12003, 12001),
    ]



def test_provisioner_does_not_materialize_when_rollout_flag_is_disabled(monkeypatch):
    workspace, membership = _valid_rows()
    db = _DB(workspace=workspace, membership=membership)
    monkeypatch.setattr(
        workspace_provisioning,
        "settings",
        SimpleNamespace(TTL_WORKSPACE_ENTITLEMENT_MATERIALIZATION_V2_ENABLED=False),
    )
    monkeypatch.setattr(workspace_provisioning, "set_rls_user_context", lambda *_: None)
    monkeypatch.setattr(workspace_provisioning, "set_rls_workspace_context", lambda *_: None)
    monkeypatch.setattr(
        workspace_provisioning,
        "ensure_initial_membership_assignment",
        lambda *_args, **_kwargs: SimpleNamespace(
            baseline_code=CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE
        ),
    )
    monkeypatch.setattr(
        workspace_provisioning,
        "materialize_workspace_entitlements",
        lambda *_args, **_kwargs: pytest.fail("Disabled rollout must not materialize grants."),
    )

    workspace_provisioning.provision_workspace_with_owner(
        db,
        user_id=12003,
        workspace_name="Provisioned Workspace",
        materialize_entitlements=True,
    )
    assert db.flush_count == 1
