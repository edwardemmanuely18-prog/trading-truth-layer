from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.services.entitlements_v2 import usage
from app.services.entitlements_v2 import investigation_capacity as capacity
from app.services.investigation_center_v2.repositories.case_repository import CaseRepository
from app.services.investigation_center_v2.repositories.case_closure_repository import CaseClosureRepository


class _ExecuteResult:
    def __init__(self, value=0, rowcount=1):
        self.value = value
        self.rowcount = rowcount

    def scalar_one(self):
        return self.value


class _ExecuteDb:
    def __init__(self, value=0):
        self.value = value
        self.statements = []

    def execute(self, statement, params=None):
        self.statements.append((str(statement), params or {}))
        return _ExecuteResult(self.value)


def test_capacity_adapter_uses_exact_a2_active_status_set(monkeypatch):
    db = _ExecuteDb(Decimal("3"))
    mapping = Mock()
    monkeypatch.setattr(usage, "require_validated_resource_mapping", mapping)

    actual = usage._measure_capacity(
        db,
        workspace_id=41,
        billing_account_id=None,
        quota_key="quota.investigations.active",
        now=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
    )

    assert actual == Decimal("3")
    mapping.assert_called_once_with(
        db,
        entitlement_key="quota.investigations.active",
        resource_type="operation",
        resource_key="ttl_investigation_cases_v2.active_case_count",
    )
    sql, params = db.statements[0]
    assert "FROM public.ttl_investigation_cases_v2" in sql
    assert "workspace_id = :workspace_id" in sql
    for status in capacity.ACTIVE_INVESTIGATION_STATUSES:
        assert f"'{status}'" in sql
    assert params == {"workspace_id": 41}
    for excluded in ("OPEN", "IN_REVIEW", "REMEDIATION", "AUTHORIZATION_PENDING", "AUTHORIZED", "PLANNING", "CLOSED"):
        assert f"'{excluded}'" not in sql


def test_active_status_entry_definition_matches_capacity_contract():
    assert capacity.enters_active_investigation("PLANNING", "ACTIVE_INVESTIGATION")
    assert capacity.enters_active_investigation("CLOSED", "REOPENED")
    assert not capacity.enters_active_investigation("ACTIVE_INVESTIGATION", "ANALYSIS")
    assert not capacity.enters_active_investigation("ANALYSIS", "REPORTING")
    assert not capacity.enters_active_investigation("AUTHORIZED", "PLANNING")


def test_helper_requires_all_three_gates(monkeypatch):
    for name in (
        "TTL_BILLING_V2_ENABLED",
        "TTL_ENTITLEMENTS_V2_ENABLED",
        "TTL_USAGE_METERING_V2_ENABLED",
    ):
        monkeypatch.setattr(capacity.settings, name, False)
    assert not capacity.investigation_metering_enabled()
    monkeypatch.setattr(capacity.settings, "TTL_BILLING_V2_ENABLED", True)
    monkeypatch.setattr(capacity.settings, "TTL_ENTITLEMENTS_V2_ENABLED", True)
    assert not capacity.investigation_metering_enabled()
    monkeypatch.setattr(capacity.settings, "TTL_USAGE_METERING_V2_ENABLED", True)
    assert capacity.investigation_metering_enabled()


def test_reserve_and_commit_use_shared_usage_engine_and_same_session(monkeypatch):
    for name in (
        "TTL_BILLING_V2_ENABLED",
        "TTL_ENTITLEMENTS_V2_ENABLED",
        "TTL_USAGE_METERING_V2_ENABLED",
    ):
        monkeypatch.setattr(capacity.settings, name, True)
    db = object()
    reserve = Mock(return_value={"usage_reservation_id": "reservation-1"})
    commit = Mock(return_value={"reservation_status": "committed"})
    monkeypatch.setattr(capacity, "reserve_quota", reserve)
    monkeypatch.setattr(capacity, "commit_quota_reservation", commit)

    reservation = capacity.reserve_active_investigation(
        db, workspace_id=41, investigation_id="iis:case-1",
        idempotency_key="test-reopen-1", actor_user_id="17",
    )
    result = capacity.commit_active_investigation(
        db, workspace_id=41, reservation=reservation, actor_user_id="17",
    )

    reserve.assert_called_once_with(
        db, workspace_id=41, quota_key="quota.investigations.active",
        requested_quantity=1, idempotency_key="test-reopen-1",
        operation_key="iis.investigation.activate",
        operation_reference="iis:case-1", actor_user_id=17, ttl_seconds=900,
    )
    commit.assert_called_once_with(
        db, workspace_id=41, reservation_id="reservation-1",
        committed_quantity=1, actor_user_id=17,
    )
    assert result["reservation_status"] == "committed"


def test_case_repository_reserves_before_and_commits_after_entering_active_status(monkeypatch):
    db = _ExecuteDb(1)
    repo = CaseRepository(db)
    repo.get_case = Mock(return_value={"investigation_id": "iis:case-2", "status": "ACTIVE_INVESTIGATION"})
    reservation = {"usage_reservation_id": "r-case"}
    reserve = Mock(return_value=reservation)
    commit = Mock()
    monkeypatch.setattr(capacity, "reserve_active_investigation", reserve)
    monkeypatch.setattr(capacity, "commit_active_investigation", commit)

    result = repo.update_status(
        workspace_id=41, investigation_id="iis:case-2",
        expected_status="PLANNING", status="ACTIVE_INVESTIGATION", actor_user_id=17,
    )

    reserve.assert_called_once()
    commit.assert_called_once_with(
        db, workspace_id=41, reservation=reservation, actor_user_id=17,
    )
    assert result["status"] == "ACTIVE_INVESTIGATION"


def test_case_closure_repository_meters_only_approved_reopening_entry(monkeypatch):
    db = _ExecuteDb(1)
    repo = CaseClosureRepository(db)
    reservation = {"usage_reservation_id": "r-reopen"}
    reserve = Mock(return_value=reservation)
    commit = Mock()
    monkeypatch.setattr(capacity, "reserve_active_investigation", reserve)
    monkeypatch.setattr(capacity, "commit_active_investigation", commit)

    repo.update_case_status(
        41, "iis:case-3", "CLOSED", "REOPENED", actor_user_id="17",
    )

    reserve.assert_called_once()
    commit.assert_called_once_with(
        db, workspace_id=41, reservation=reservation, actor_user_id="17",
    )


def test_case_closure_repository_does_not_reserve_when_leaving_active_status(monkeypatch):
    db = _ExecuteDb(1)
    repo = CaseClosureRepository(db)
    reserve = Mock()
    commit = Mock()
    monkeypatch.setattr(capacity, "reserve_active_investigation", reserve)
    monkeypatch.setattr(capacity, "commit_active_investigation", commit)

    repo.update_case_status(
        41, "iis:case-4", "REPORTING", "CLOSED", actor_user_id=17,
    )

    reserve.assert_not_called()
    commit.assert_not_called()


def test_investigation_service_forwards_verified_actor_to_repository_capacity_hook():
    import ast
    from pathlib import Path

    backend_root = Path(__file__).resolve().parents[2]
    service_path = backend_root / "app/services/investigation_center_v2/service.py"
    tree = ast.parse(service_path.read_text(encoding="utf-8"))
    repository_calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "update_status"
    ]
    assert any(
        keyword.arg == "actor_user_id"
        and ast.unparse(keyword.value) == "actor_id or principal_id"
        for call in repository_calls
        for keyword in call.keywords
    )
