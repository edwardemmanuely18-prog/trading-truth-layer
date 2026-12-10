from __future__ import annotations

import ast
import inspect
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services.administration_v2 import shared_workspace_provisioning as provisioning
from app.services.authorization_v2.route_policy_registry import get_route_policy

BACKEND_ROOT = Path(__file__).resolve().parents[1]
WORKSPACES_SOURCE = BACKEND_ROOT / "app/api/routes/workspaces.py"
INVENTORY_SOURCE = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
DB_APPLY_SOURCE = BACKEND_ROOT / "sql/billing_v2/batch_2_4_4_b2b2/01_shared_account_workspace_provisioning.sql"
DB_POSTCHECK_SOURCE = BACKEND_ROOT / "sql/billing_v2/batch_2_4_4_b2b2/02_shared_account_workspace_provisioning_postcheck.sql"


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one(self):
        return self._value


class _FakeQuery:
    def __init__(self, model, session):
        self.model = model
        self.session = session
        self.filters = []

    def filter(self, *criteria):
        self.filters.extend(criteria)
        return self

    def first(self):
        from app.models.workspace import Workspace
        from app.models.workspace_membership import WorkspaceMembership

        if self.model is WorkspaceMembership:
            return SimpleNamespace(
                id=700,
                workspace_id=101,
                user_id=7,
                role="owner",
                membership_status="active",
            )
        if self.model is Workspace:
            return SimpleNamespace(
                id=101,
                name="Shared Workspace",
                plan_code=None,
                billing_status=None,
                claim_limit=None,
                trade_limit=None,
                member_limit=None,
                storage_limit_mb=None,
            )
        raise AssertionError(f"unexpected query model: {self.model!r}")


class _FakeSession:
    def __init__(self):
        self.fake_context = {"user_id": "7", "workspace_id": "42"}
        self.execute_calls = []
        self.flush_count = 0

    def execute(self, statement, parameters=None):
        self.execute_calls.append((str(statement), dict(parameters or {})))
        return _ScalarResult(101)

    def query(self, model):
        return _FakeQuery(model, self)

    def flush(self):
        self.flush_count += 1


def _configure_success(monkeypatch, session, reservation=None):
    calls = {"reserve": [], "contexts": [], "baseline": [], "commit": []}
    monkeypatch.setattr(provisioning, "workspace_quota_metering_enabled", lambda: True)
    monkeypatch.setattr(provisioning, "context_values", lambda db: dict(db.fake_context))

    def set_user(db, user_id):
        db.fake_context = {"user_id": str(user_id), "workspace_id": ""}
        calls["contexts"].append(("user", int(user_id)))

    def set_workspace(db, user_id, workspace_id):
        db.fake_context = {"user_id": str(user_id), "workspace_id": str(workspace_id)}
        calls["contexts"].append(("workspace", int(user_id), int(workspace_id)))

    def reserve(db, **kwargs):
        calls["reserve"].append(dict(kwargs))
        return reservation or {
            "usage_reservation_id": "11111111-1111-4111-8111-111111111111",
            "reservation_status": "reserved",
            "expires_at": datetime.now(timezone.utc) + timedelta(minutes=10),
            "idempotent_replay": False,
        }

    def baseline(db, **kwargs):
        calls["baseline"].append(dict(kwargs))
        return SimpleNamespace(baseline_code="customer_pre_subscription_v2")

    def commit(db, **kwargs):
        calls["commit"].append((dict(db.fake_context), dict(kwargs)))
        return {
            "usage_reservation_id": kwargs["reservation_id"],
            "reservation_status": "committed",
            "idempotent_replay": bool(reservation and reservation.get("idempotent_replay")),
        }

    monkeypatch.setattr(provisioning, "set_rls_user_context", set_user)
    monkeypatch.setattr(provisioning, "set_rls_workspace_context", set_workspace)
    monkeypatch.setattr(provisioning, "reserve_quota", reserve)
    monkeypatch.setattr(provisioning, "ensure_initial_membership_assignment", baseline)
    monkeypatch.setattr(provisioning, "commit_quota_reservation", commit)
    return calls


def test_additional_workspace_uses_account_quota_and_actor_scoped_idempotency(monkeypatch):
    session = _FakeSession()
    calls = _configure_success(monkeypatch, session)

    result = provisioning.provision_additional_workspace_with_owner(
        session,
        source_workspace_id=42,
        user_id=7,
        workspace_name="  Shared Workspace  ",
        idempotency_key="client-operation-001",
    )

    reservation = calls["reserve"][0]
    assert reservation["workspace_id"] == 42
    assert reservation["quota_key"] == "quota.workspaces"
    assert reservation["requested_quantity"] == 1
    assert reservation["operation_key"] == "workspace.create_under_billing_account"
    assert reservation["operation_reference"] == "Shared Workspace"
    assert reservation["actor_user_id"] == 7
    assert reservation["ttl_seconds"] == 900
    assert reservation["idempotency_key"].startswith("workspace-create:42:7:")
    assert len(reservation["idempotency_key"]) <= 200

    assert len(session.execute_calls) == 1
    helper_sql, helper_params = session.execute_calls[0]
    assert "ttl_create_workspace_with_owner_in_billing_account" in helper_sql
    assert helper_params == {
        "workspace_name": "Shared Workspace",
        "user_id": 7,
        "reservation_id": "11111111-1111-4111-8111-111111111111",
    }
    assert "billing_account_id" not in helper_params
    assert calls["contexts"] == [
        ("user", 7),
        ("workspace", 7, 101),
        ("workspace", 7, 42),
    ]
    assert calls["baseline"][0]["customer_pre_subscription_baseline"] is True
    assert calls["baseline"][0]["actor_user_id"] == 7
    assert calls["commit"][0][0] == {"user_id": "7", "workspace_id": "42"}
    assert calls["commit"][0][1]["workspace_id"] == 42
    assert calls["commit"][0][1]["committed_quantity"] == 1
    assert session.flush_count == 2
    assert result == {
        "workspace_id": 101,
        "workspace_name": "Shared Workspace",
        "workspace_role": "owner",
        "idempotent_replay": False,
    }


def test_additional_workspace_fails_closed_when_any_v2_gate_is_disabled(monkeypatch):
    session = _FakeSession()
    reserve_calls = []
    monkeypatch.setattr(provisioning, "workspace_quota_metering_enabled", lambda: False)
    monkeypatch.setattr(provisioning, "reserve_quota", lambda *args, **kwargs: reserve_calls.append(kwargs))
    with pytest.raises(HTTPException) as raised:
        provisioning.provision_additional_workspace_with_owner(
            session,
            source_workspace_id=42,
            user_id=7,
            workspace_name="Shared Workspace",
            idempotency_key="client-operation-002",
        )
    assert raised.value.status_code == 503
    assert raised.value.detail["code"] == "workspace_quota_enforcement_disabled"
    assert reserve_calls == []
    assert session.execute_calls == []


def test_additional_workspace_requires_exact_verified_source_rls_context(monkeypatch):
    session = _FakeSession()
    session.fake_context = {"user_id": "7", "workspace_id": "43"}
    monkeypatch.setattr(provisioning, "workspace_quota_metering_enabled", lambda: True)
    monkeypatch.setattr(provisioning, "context_values", lambda db: dict(db.fake_context))
    reserve_calls = []
    monkeypatch.setattr(provisioning, "reserve_quota", lambda *args, **kwargs: reserve_calls.append(kwargs))

    with pytest.raises(HTTPException) as raised:
        provisioning.provision_additional_workspace_with_owner(
            session,
            source_workspace_id=42,
            user_id=7,
            workspace_name="Shared Workspace",
            idempotency_key="client-operation-003",
        )
    assert raised.value.status_code == 403
    assert raised.value.detail["code"] == "verified_source_workspace_context_required"
    assert reserve_calls == []


def test_committed_reservation_replay_resolves_same_workspace_and_finalizes_idempotently(monkeypatch):
    session = _FakeSession()
    reservation = {
        "usage_reservation_id": "11111111-1111-4111-8111-111111111111",
        "reservation_status": "committed",
        "idempotent_replay": True,
    }
    calls = _configure_success(monkeypatch, session, reservation=reservation)
    result = provisioning.provision_additional_workspace_with_owner(
        session,
        source_workspace_id=42,
        user_id=7,
        workspace_name="Shared Workspace",
        idempotency_key="client-operation-001",
    )
    assert result["workspace_id"] == 101
    assert result["idempotent_replay"] is True
    assert len(calls["reserve"]) == 1
    assert calls["commit"][0][1]["reservation_id"] == reservation["usage_reservation_id"]


def test_new_route_policy_requires_administration_operating_and_separate_administer():
    policy = get_route_policy("workspace.billing_account.additional_workspace.create")
    assert policy.domain.value == "administration"
    assert policy.minimum_level.value == "operating"
    assert policy.elevated_action.value == "administer"


def test_route_and_inventory_bind_the_same_workspace_scoped_operation():
    source = WORKSPACES_SOURCE.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(WORKSPACES_SOURCE))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "create_additional_workspace_under_billing_account"
    )
    decorators = [ast.unparse(item) for item in function.decorator_list]
    dependencies = ast.unparse(function)
    assert any('/workspaces/{workspace_id}/additional-workspaces' in item for item in decorators)
    assert 'require_route_policy' in dependencies
    assert 'workspace.billing_account.additional_workspace.create' in dependencies
    assert 'Idempotency-Key' in dependencies
    assert 'db.commit()' in dependencies
    assert 'db.rollback()' in dependencies
    assert 'EntitlementError' in dependencies
    assert "billing_account_id" not in " ".join(
        argument.arg for argument in function.args.args + function.args.kwonlyargs
    )

    inventory = json.loads(INVENTORY_SOURCE.read_text(encoding="utf-8"))
    rows = [
        row for row in inventory["routes"]
        if row["route_id"] == "POST|/api/workspaces/{workspace_id}/additional-workspaces|app.api.routes.workspaces.create_additional_workspace_under_billing_account"
    ]
    assert len(rows) == 1
    row = rows[0]
    assert row["policy_id"] == "workspace.billing_account.additional_workspace.create"
    assert row["required_domain"] == "administration"
    assert row["minimum_level"] == "operating"
    assert row["elevated_action"] == "administer"
    assert row["coverage_status"] == "v2_route_policy_registry"


def test_database_sql_isolated_actor_bound_and_preserves_standalone_path():
    apply_sql = DB_APPLY_SOURCE.read_text(encoding="utf-8")
    postcheck_sql = DB_POSTCHECK_SOURCE.read_text(encoding="utf-8")
    assert "current_database() <> 'ttl244_acceptance'" in apply_sql
    assert "current_user <> 'neondb_owner'" in apply_sql
    assert "SECURITY DEFINER" in apply_sql
    assert "ttl_workspace_billing_context_v2" in apply_sql
    assert "ttl_create_workspace_with_owner_in_billing_account" in apply_sql
    assert "billing_account_promoted_to_organization" in apply_sql
    assert "ttl_entitlements_v22_count_account_workspaces" in apply_sql
    assert "ttl_entitlements_v22_sum_account_workspace_reservations" in apply_sql
    assert "workspace_insert_trigger" in apply_sql
    assert "GRANT EXECUTE ON FUNCTION public.ttl_create_workspace_with_owner_in_billing_account" in apply_sql
    assert "CREATE TABLE public.ttl_entitlement_definitions_v2" not in apply_sql
    assert "INSERT INTO public.ttl_entitlement_grants_v2" not in apply_sql
    assert "TTL_BILLING_V2_ENABLED" not in apply_sql
    assert "BEGIN TRANSACTION READ ONLY" in postcheck_sql


def test_expired_open_reservation_is_rejected_before_database_helper(monkeypatch):
    session = _FakeSession()
    expired = {
        "usage_reservation_id": "11111111-1111-4111-8111-111111111111",
        "reservation_status": "reserved",
        "expires_at": datetime.now(timezone.utc) - timedelta(seconds=1),
        "idempotent_replay": True,
    }
    calls = _configure_success(monkeypatch, session, reservation=expired)

    with pytest.raises(HTTPException) as raised:
        provisioning.provision_additional_workspace_with_owner(
            session,
            source_workspace_id=42,
            user_id=7,
            workspace_name="Shared Workspace",
            idempotency_key="client-operation-expired",
        )

    assert raised.value.status_code == 409
    assert raised.value.detail["code"] == "workspace_quota_reservation_expired"
    assert session.execute_calls == []
    assert calls["baseline"] == []
    assert calls["commit"] == []


def test_released_reservation_cannot_be_reused(monkeypatch):
    session = _FakeSession()
    released = {
        "usage_reservation_id": "11111111-1111-4111-8111-111111111111",
        "reservation_status": "released",
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=10),
        "idempotent_replay": True,
    }
    calls = _configure_success(monkeypatch, session, reservation=released)

    with pytest.raises(HTTPException) as raised:
        provisioning.provision_additional_workspace_with_owner(
            session,
            source_workspace_id=42,
            user_id=7,
            workspace_name="Shared Workspace",
            idempotency_key="client-operation-released",
        )

    assert raised.value.status_code == 409
    assert raised.value.detail["code"] == "workspace_quota_reservation_not_replayable"
    assert session.execute_calls == []
    assert calls["baseline"] == []
    assert calls["commit"] == []


def test_unexpected_pre_subscription_baseline_aborts_before_quota_commit(monkeypatch):
    session = _FakeSession()
    calls = _configure_success(monkeypatch, session)
    monkeypatch.setattr(
        provisioning,
        "ensure_initial_membership_assignment",
        lambda *args, **kwargs: SimpleNamespace(baseline_code="workspace_owner_v2"),
    )

    with pytest.raises(HTTPException) as raised:
        provisioning.provision_additional_workspace_with_owner(
            session,
            source_workspace_id=42,
            user_id=7,
            workspace_name="Shared Workspace",
            idempotency_key="client-operation-baseline-mismatch",
        )

    assert raised.value.status_code == 409
    assert raised.value.detail["code"] == "shared_workspace_initial_access_baseline_mismatch"
    assert calls["commit"] == []


def test_idempotency_key_is_scoped_by_source_workspace_and_actor():
    supplied = "same-client-key"
    source_a_actor_a = provisioning._reservation_idempotency_key(
        source_workspace_id=42, actor_user_id=7, supplied_key=supplied
    )
    source_b_actor_a = provisioning._reservation_idempotency_key(
        source_workspace_id=43, actor_user_id=7, supplied_key=supplied
    )
    source_a_actor_b = provisioning._reservation_idempotency_key(
        source_workspace_id=42, actor_user_id=8, supplied_key=supplied
    )
    assert len({source_a_actor_a, source_b_actor_a, source_a_actor_b}) == 3


def test_database_helper_derives_account_id_and_gates_promotion_on_capacity():
    apply_sql = DB_APPLY_SOURCE.read_text(encoding="utf-8")
    helper_start = apply_sql.index("CREATE FUNCTION public.ttl_create_workspace_with_owner_in_billing_account(")
    helper_end = apply_sql.index("$ttl_shared_account_workspace_create$;", helper_start)
    helper = apply_sql[helper_start:helper_end]

    assert "p_billing_account_id" not in helper
    assert "current_setting('ttl.workspace_id', true)" in helper
    assert "FOR UPDATE OF m, a" in helper
    assert "v_used_count + v_other_reserved + 1 > v_quota_value" in helper
    assert helper.index("v_used_count + v_other_reserved + 1 > v_quota_value") < helper.index("billing_account_promoted_to_organization")
    assert "SET account_type = 'organization', updated_at = now()" in helper
    assert "reservation_metadata || jsonb_build_object(" in helper
    assert "created_workspace_id" in helper
    assert helper.index("pg_advisory_xact_lock(hashtextextended(v_lock_key, 0))") < helper.index("FOR UPDATE OF m, a")
    assert "source billing-account mapping changed during quota serialization" in helper
    assert "p_billing_account_id" not in helper

