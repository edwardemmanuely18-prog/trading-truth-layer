from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.services.data_governance_v2.service import (
    DataGovernanceConflict,
    DataGovernanceNotFound,
    get_data_governance_overview,
    update_record_classification,
    create_retention_policy,
    create_retention_policy_version,
)


class FakeResult:
    def __init__(self, first=None, all_rows=None):
        self._first = first
        self._all = list(all_rows or [])

    def first(self):
        return self._first

    def mappings(self):
        return self

    def all(self):
        return self._all


class CatalogueSession:
    def __init__(self, *, currently_effective=True, scope_kind="WORKSPACE", active=True):
        self.currently_effective = currently_effective
        self.scope_kind = scope_kind
        self.active = active
        self.statements = []
        self.committed = False
        self.rolled_back = False
        self.insert_attempted = False

    def execute(self, statement, params=None):
        sql = str(statement)
        params = params or {}
        self.statements.append(sql)
        if "FROM public.ttl_dg_classification_assignments_v2" in sql:
            return FakeResult(first=None)
        if "FROM public.ttl_dg_record_catalogue_v2" in sql:
            if not self.active:
                return FakeResult(first=None, all_rows=[])
            row = {
                "record_type_code": params.get("record_type_code", "TRADING_RECORD"),
                "scope_kind": self.scope_kind,
                "is_currently_effective": self.currently_effective,
                "effective_from": datetime(2026, 1, 1, tzinfo=timezone.utc),
                "effective_until": None,
            }
            return FakeResult(first=row, all_rows=[row])
        if "INSERT INTO public.ttl_dg_classification_assignments_v2" in sql:
            self.insert_attempted = True
            return FakeResult(first={"record_type_code": "TRADING_RECORD", "assignment_version": 1})
        if "INSERT INTO public.ttl_dg_retention_policies_v2" in sql:
            self.insert_attempted = True
            return FakeResult(first={"policy_id": "11111111-1111-1111-1111-111111111111", "policy_key": "trading-records", "record_type_code": "TRADING_RECORD"})
        raise AssertionError(f"Unexpected SQL: {sql}")

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True


def test_catalogue_overview_exposes_effective_window_and_workspace_eligibility():
    class OverviewSession:
        def __init__(self):
            self.calls = 0
            self.catalogue_sql = ""

        def execute(self, statement, params=None):
            self.calls += 1
            sql = str(statement)
            if self.calls == 1:
                self.catalogue_sql = sql
                row = {
                    "record_type_code": "TRADING_RECORD",
                    "record_type_label": "Trading record",
                    "scope_kind": "WORKSPACE",
                    "workspace_assignable": True,
                    "effective_from": datetime(2026, 1, 1, tzinfo=timezone.utc),
                    "effective_until": None,
                    "is_active": True,
                    "is_currently_effective": True,
                    "workspace_governance_eligible_now": True,
                    "supported_actions": "[]",
                }
                return FakeResult(all_rows=[row])
            return FakeResult(all_rows=[])

    db = OverviewSession()
    result = get_data_governance_overview(
        db,
        workspace_id=812,
        can_manage_classifications=True,
        can_manage_retention=False,
    )
    item = result["catalogue"][0]
    assert item["effective_from"].year == 2026
    assert item["effective_until"] is None
    assert item["is_currently_effective"] is True
    assert item["workspace_governance_eligible_now"] is True
    assert "effective_from" in db.catalogue_sql
    assert "effective_until" in db.catalogue_sql
    assert "STATEMENT_TIMESTAMP()" in db.catalogue_sql
    assert "effective_from <= STATEMENT_TIMESTAMP()" in db.catalogue_sql
    assert "STATEMENT_TIMESTAMP() < effective_until" in db.catalogue_sql
    assert "workspace_governance_eligible_now" in db.catalogue_sql


@pytest.mark.parametrize("operation", ["classification", "retention_policy"])
def test_expired_or_future_catalogue_record_cannot_receive_workspace_governance(operation):
    db = CatalogueSession(currently_effective=False)
    with pytest.raises(DataGovernanceConflict, match="outside its effective catalogue window"):
        if operation == "classification":
            update_record_classification(
                db,
                workspace_id=812,
                actor_user_id=45,
                record_type_code="TRADING_RECORD",
                expected_version=0,
                classification_level="CONFIDENTIAL",
                sensitivity_level="CONFIDENTIAL",
                rationale="Classification rationale for testing",
                legal_basis_reference=None,
                change_reason="Effective window enforcement test",
            )
        else:
            create_retention_policy(
                db,
                workspace_id=812,
                actor_user_id=45,
                payload={
                    "record_type_code": "TRADING_RECORD",
                    "policy_key": "trading-records",
                    "policy_name": "Trading records",
                    "policy_description": None,
                    "retention_mode": "REVIEW_REQUIRED",
                    "retention_period_days": None,
                    "retention_start_event": "RECORD_FINALIZED",
                    "basis_type": "INSTITUTIONAL_POLICY",
                    "basis_reference": "Approved internal basis reference",
                    "basis_description": None,
                    "effective_from": None,
                    "change_reason": "Effective window enforcement test",
                },
            )
    assert db.insert_attempted is False
    assert db.committed is False


def test_successor_retention_version_checks_catalogue_effective_window():
    class VersionSession(CatalogueSession):
        def execute(self, statement, params=None):
            sql = str(statement)
            self.statements.append(sql)
            params = params or {}
            if "pg_advisory_xact_lock" in sql:
                return FakeResult(first=None)
            if "FROM public.ttl_dg_retention_policies_v2" in sql:
                return FakeResult(first=SimpleNamespace(_mapping={
                    "policy_id": "11111111-1111-1111-1111-111111111111",
                    "policy_key": "trading-records",
                    "record_type_code": "TRADING_RECORD",
                }))
            if "FROM public.ttl_dg_record_catalogue_v2" in sql:
                return FakeResult(first={
                    "record_type_code": "TRADING_RECORD",
                    "scope_kind": "WORKSPACE",
                    "is_currently_effective": False,
                })
            raise AssertionError(f"Unexpected SQL: {sql}")

    db = VersionSession(currently_effective=False)
    with pytest.raises(DataGovernanceConflict, match="outside its effective catalogue window"):
        create_retention_policy_version(
            db,
            workspace_id=812,
            actor_user_id=45,
            policy_id="11111111-1111-1111-1111-111111111111",
            expected_latest_version=1,
            payload={
                "policy_name": "Successor policy",
                "policy_description": None,
                "retention_mode": "REVIEW_REQUIRED",
                "retention_period_days": None,
                "retention_start_event": "RECORD_FINALIZED",
                "basis_type": "INSTITUTIONAL_POLICY",
                "basis_reference": "Approved internal basis reference",
                "basis_description": None,
                "effective_from": None,
                "change_reason": "Successor draft test",
            },
        )
    assert db.insert_attempted is False
    assert db.committed is False


def test_account_and_platform_records_remain_outside_workspace_classification():
    db = CatalogueSession(currently_effective=True, scope_kind="PLATFORM")
    with pytest.raises(DataGovernanceConflict, match="account or platform scope"):
        update_record_classification(
            db,
            workspace_id=812,
            actor_user_id=45,
            record_type_code="PLATFORM_AUDIT_EVENT",
            expected_version=0,
            classification_level="RESTRICTED",
            sensitivity_level="RESTRICTED",
            rationale="Platform records remain outside workspace governance",
            legal_basis_reference=None,
            change_reason="Workspace scope isolation test",
        )
    assert db.insert_attempted is False


def test_inactive_catalogue_record_is_not_assignable():
    db = CatalogueSession(active=False)
    with pytest.raises(DataGovernanceNotFound):
        update_record_classification(
            db,
            workspace_id=812,
            actor_user_id=45,
            record_type_code="TRADING_RECORD",
            expected_version=0,
            classification_level="CONFIDENTIAL",
            sensitivity_level="CONFIDENTIAL",
            rationale="Classification rationale for testing",
            legal_basis_reference=None,
            change_reason="Inactive catalogue test",
        )
    assert db.insert_attempted is False
