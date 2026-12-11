from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from app.services.entitlements_v2 import usage
from app.services.entitlements_v2.contracts import EntitlementIntegrityError

BACKEND_ROOT = Path(__file__).resolve().parents[1]
B2B2_SQL = BACKEND_ROOT / "sql/billing_v2/batch_2_4_4_b2b2/01_shared_account_workspace_provisioning.sql"


class _ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one(self):
        return self.value


class _FakeDB:
    def __init__(self, value=3):
        self.value = value
        self.execute_calls = []

    def execute(self, statement, params=None):
        self.execute_calls.append((str(statement), dict(params or {})))
        return _ScalarResult(self.value)


@pytest.mark.parametrize(
    ("quota_key", "billing_account_id", "expected_mapping", "expected_sql_fragment", "params"),
    [
        (
            "quota.seats",
            None,
            ("operation", "workspace_memberships.active_membership_count"),
            "FROM public.workspace_memberships",
            {"workspace_id": 31},
        ),
        (
            "quota.workspaces",
            "65a5475d-8596-4dfe-bcc9-63ae2f3b309f",
            ("operation", "ttl_entitlements_v22_count_account_workspaces"),
            "ttl_entitlements_v22_count_account_workspaces",
            {},
        ),
        (
            "quota.provider_connections",
            None,
            ("provider", "provider_connections"),
            "FROM public.provider_connections",
            {"workspace_id": 31},
        ),
        (
            "quota.accounts",
            None,
            ("operation", "broker_accounts.active_canonical_trading_accounts"),
            "FROM public.broker_accounts",
            {"workspace_id": 31},
        ),
    ],
)
def test_capacity_measurement_requires_its_exact_validated_mapping(
    monkeypatch, quota_key, billing_account_id, expected_mapping, expected_sql_fragment, params
):
    db = _FakeDB(value=7)
    mapping_calls = []

    def require_mapping(session, **kwargs):
        assert session is db
        mapping_calls.append(kwargs)
        assert not db.execute_calls, "capacity query ran before exact mapping validation"

    monkeypatch.setattr(usage, "require_validated_resource_mapping", require_mapping)
    result = usage._measure_capacity(
        db,
        workspace_id=31,
        billing_account_id=billing_account_id,
        quota_key=quota_key,
        now=datetime.now(timezone.utc),
    )

    assert result == Decimal(7)
    assert mapping_calls == [
        {
            "entitlement_key": quota_key,
            "resource_type": expected_mapping[0],
            "resource_key": expected_mapping[1],
        }
    ]
    assert len(db.execute_calls) == 1
    sql, actual_params = db.execute_calls[0]
    assert expected_sql_fragment in sql
    assert actual_params == params
    if quota_key == "quota.accounts":
        assert "identity_environment IN ('live', 'demo', 'paper', 'simulation')" in sql
        assert "lower(btrim(ba.status)) = 'active'" in sql


def test_capacity_measurement_fails_closed_when_exact_mapping_is_unvalidated(monkeypatch):
    db = _FakeDB()

    def deny_mapping(*args, **kwargs):
        raise EntitlementIntegrityError("resource_mapping_not_exactly_validated")

    monkeypatch.setattr(usage, "require_validated_resource_mapping", deny_mapping)
    with pytest.raises(EntitlementIntegrityError, match="resource_mapping_not_exactly_validated"):
        usage._measure_capacity(
            db,
            workspace_id=31,
            billing_account_id="65a5475d-8596-4dfe-bcc9-63ae2f3b309f",
            quota_key="quota.workspaces",
            now=datetime.now(timezone.utc),
        )
    assert db.execute_calls == []


def test_b2b2_database_helper_requires_the_exact_workspace_capacity_mapping():
    source = B2B2_SQL.read_text(encoding="utf-8")
    assert "rm.resource_type = 'operation'" in source
    assert "rm.resource_key = 'ttl_entitlements_v22_count_account_workspaces'" in source
    assert "AND rm.mapping_status = 'validated'" in source
    # The helper must not accept any validated mapping for quota.workspaces.
    generic = "WHERE rm.entitlement_id = d.entitlement_id\n        AND rm.mapping_status = 'validated'"
    assert generic not in source
