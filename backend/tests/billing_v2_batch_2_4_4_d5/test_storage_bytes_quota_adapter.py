from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.services.entitlements_v2 import usage
from app.services.entitlements_v2.contracts import EntitlementIntegrityError
from app.services.entitlements_v2.resource_mappings import (
    STORAGE_BYTES_ENTITLEMENT_RESOURCE_MAPPINGS,
)


class _ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one(self):
        return self.value


class _FakeDB:
    def __init__(self, value=0):
        self.value = value
        self.calls = []

    def execute(self, statement, params=None):
        self.calls.append((str(statement), dict(params or {})))
        return _ScalarResult(self.value)


def test_storage_mapping_target_is_exact_and_stable():
    assert STORAGE_BYTES_ENTITLEMENT_RESOURCE_MAPPINGS == {
        "quota.storage.bytes": (
            "operation",
            "ttl_artifact_integrity_records_v2.retained_workspace_bytes",
        )
    }


def test_storage_capacity_uses_validated_mapping_before_reading_source(monkeypatch):
    db = _FakeDB(value=987654)
    calls = []

    def require_mapping(session, **kwargs):
        assert session is db
        calls.append(kwargs)
        assert db.calls == [], "storage bytes were measured before exact mapping validation"

    monkeypatch.setattr(usage, "require_validated_resource_mapping", require_mapping)
    actual = usage._measure_capacity(
        db,
        workspace_id=17,
        billing_account_id=None,
        quota_key="quota.storage.bytes",
        now=datetime(2026, 12, 9, tzinfo=timezone.utc),
    )

    assert actual == Decimal("987654")
    assert calls == [{
        "entitlement_key": "quota.storage.bytes",
        "resource_type": "operation",
        "resource_key": "ttl_artifact_integrity_records_v2.retained_workspace_bytes",
    }]
    assert len(db.calls) == 1
    sql, params = db.calls[0]
    assert "ttl_artifact_integrity_records_v2" in sql
    assert "ttl_iis_report_artifacts_v2" in sql
    assert "ttl_ptl_artifacts_v2" in sql
    assert "integrity_artifact_id IS NULL" in sql
    assert params == {"workspace_id": 17}


def test_storage_adapter_fails_closed_without_exact_validated_mapping(monkeypatch):
    db = _FakeDB(value=987654)

    def deny_mapping(*_args, **_kwargs):
        raise EntitlementIntegrityError("resource_mapping_not_exactly_validated")

    monkeypatch.setattr(usage, "require_validated_resource_mapping", deny_mapping)
    with pytest.raises(EntitlementIntegrityError, match="resource_mapping_not_exactly_validated"):
        usage._measure_capacity(
            db,
            workspace_id=17,
            billing_account_id=None,
            quota_key="quota.storage.bytes",
            now=datetime(2026, 12, 9, tzinfo=timezone.utc),
        )
    assert db.calls == []


def test_storage_gauge_projection_uses_authoritative_retained_bytes_not_usage_ledger(monkeypatch):
    entitlement = {
        "value": 2_000_000,
        "value_type": "integer",
        "quota_window": "gauge",
        "billing_account_id": None,
        "source_reference": None,
        "enforcement_class": "quota",
        "unit_label": "bytes",
    }
    monkeypatch.setattr(usage, "get_entitlement_value", lambda *_a, **_kw: entitlement)
    measured = []

    def measure(db, **kwargs):
        measured.append(kwargs)
        return Decimal(1_250_000)

    monkeypatch.setattr(usage, "_measure_capacity", measure)

    class ProjectionDB:
        def __init__(self):
            self.calls = []

        def execute(self, statement, params=None):
            sql = str(statement)
            self.calls.append((sql, dict(params or {})))
            if "ttl_usage_reservations_v2" in sql:
                return _ScalarResult(Decimal(100_000))
            if "ttl_usage_events_v2" in sql:
                raise AssertionError("storage gauge must not read the adjustment/event ledger")
            raise AssertionError(sql)

    db = ProjectionDB()
    projection = usage.get_quota_projection(
        db,
        workspace_id=17,
        quota_key="quota.storage.bytes",
        effective_at=datetime(2026, 12, 9, tzinfo=timezone.utc),
    )

    assert projection.used == Decimal(1_250_000)
    assert projection.reserved == Decimal(100_000)
    assert projection.remaining == Decimal(650_000)
    assert measured and measured[0]["quota_key"] == "quota.storage.bytes"
    assert len(db.calls) == 1


def test_non_storage_gauge_usage_adjustments_keep_existing_ledger_behavior(monkeypatch):
    # The direct source adapter is specific to quota.storage.bytes; other gauge
    # keys retain their existing usage-event semantics.
    monkeypatch.setattr(usage, "get_entitlement_value", lambda *_a, **_kw: {
        "value": 1000, "value_type": "integer", "quota_window": "gauge",
        "billing_account_id": "acct", "source_reference": "sub_1",
        "enforcement_class": "quota", "unit_label": "bytes",
    })
    class LedgerDB:
        def __init__(self):
            self.calls = []
        def execute(self, statement, params=None):
            sql = str(statement)
            self.calls.append(sql)
            if "ttl_usage_events_v2" in sql:
                return _ScalarResult(Decimal(75))
            if "ttl_usage_reservations_v2" in sql:
                return _ScalarResult(Decimal(0))
            raise AssertionError(sql)
    db=LedgerDB()
    usage.get_quota_projection(
        db, workspace_id=17, quota_key="quota.other.gauge",
        effective_at=datetime(2026, 12, 9, tzinfo=timezone.utc),
    )
    assert any("ttl_usage_events_v2" in sql for sql in db.calls)


def test_accounts_capacity_uses_canonical_identity_foundation_columns(monkeypatch):
    db = _FakeDB(value=3)
    captured = []

    def require_mapping(session, **kwargs):
        assert session is db
        captured.append(kwargs)
        assert db.calls == [], "account capacity was read before exact mapping validation"

    monkeypatch.setattr(usage, "require_validated_resource_mapping", require_mapping)
    actual = usage._measure_capacity(
        db,
        workspace_id=17,
        billing_account_id=None,
        quota_key="quota.accounts",
        now=datetime(2026, 12, 9, tzinfo=timezone.utc),
    )
    assert actual == Decimal("3")
    assert captured == [{
        "entitlement_key": "quota.accounts",
        "resource_type": "operation",
        "resource_key": "broker_accounts.active_canonical_trading_accounts",
    }]
    sql, params = db.calls[0]
    assert "FROM public.broker_accounts AS ba" in sql
    assert "ba.workspace_id = :workspace_id" in sql
    assert "count(DISTINCT ba.id)" in sql
    assert "ba.identity_provider" in sql
    assert "ba.identity_account_id" in sql
    assert "ba.identity_environment IN ('live', 'demo', 'paper', 'simulation')" in sql
    assert "lower(btrim(ba.status)) = 'active'" in sql
    assert "identity_provider <> ''" not in sql
    assert "identity_environment <> ''" not in sql
    assert params == {"workspace_id": 17}
