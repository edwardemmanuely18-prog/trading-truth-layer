from __future__ import annotations

from decimal import Decimal
from datetime import datetime, timezone

from app.services.entitlements_v2 import usage


class _Result:
    def __init__(self, scalar=None):
        self._scalar = scalar

    def scalar(self):
        return self._scalar

    def scalar_one(self):
        return self._scalar


class _DB:
    def __init__(self):
        self.calls = []

    def execute(self, statement, params=None):
        sql = str(statement)
        values = dict(params or {})
        self.calls.append((sql, values))
        if "JOIN public.ttl_entitlement_resource_mappings_v2" in sql:
            assert values == {
                "entitlement_key": "quota.iec.provider_sources",
                "resource_type": "operation",
                "resource_key": "iec_source_nodes.registered_provider_source_node_count",
            }
            return _Result(1)
        if "FROM public.iec_source_nodes AS n" in sql:
            assert values == {"workspace_id": 9}
            assert "p.lifecycle_status = 'ACTIVE'" in sql
            assert "n.connection_id IS NULL" in sql
            assert "s.system_connection_id = n.connection_id" in sql
            assert "s.lifecycle_status = 'ACTIVE'" in sql
            return _Result(3)
        raise AssertionError(f"Unexpected SQL: {sql}")


def test_provider_source_capacity_releases_decommissioned_system_mappings():
    db = _DB()
    result = usage._measure_capacity(
        db,
        workspace_id=9,
        billing_account_id="acceptance-account",
        quota_key="quota.iec.provider_sources",
        now=datetime(2026, 12, 10, tzinfo=timezone.utc),
    )

    assert result == Decimal(3)
    assert len(db.calls) == 2
