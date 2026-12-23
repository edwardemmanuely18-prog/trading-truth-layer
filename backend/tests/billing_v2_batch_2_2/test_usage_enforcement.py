from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.services.entitlements_v2 import usage
from app.services.entitlements_v2.contracts import QuotaProjection, UsageReservationError


class Result:
    def __init__(self, *, rows=None, scalar=None):
        self.rows = rows or []
        self._scalar_value = scalar

    def scalar(self):
        """Match SQLAlchemy Result.scalar() used by resource-mapping validation."""
        return self._scalar_value

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.rows[0] if self.rows else None

    def one(self):
        if len(self.rows) != 1:
            raise AssertionError(f"expected exactly one row, found {len(self.rows)}")
        return self.rows[0]

    def scalar_one(self):
        return self._scalar_value


class FakeDB:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def execute(self, statement, params=None):
        params = params or {}
        self.calls.append((str(statement), dict(params)))
        return self.handler(str(statement), params)


def test_monthly_window_uses_actual_paddle_subscription_period():
    start = datetime(2026, 11, 5, 11, tzinfo=timezone.utc)
    end = datetime(2026, 12, 5, 11, tzinfo=timezone.utc)
    db = FakeDB(lambda _sql, _params: Result(rows=[{"current_period_start": start, "current_period_end": end, "billing_interval": "month"}]))
    actual = usage._window_for(
        db,
        window_type="billing_period",
        workspace_id=21,
        billing_account_id="00000000-0000-0000-0000-000000000001",
        source_reference="sub_123",
        now=datetime(2026, 11, 19, tzinfo=timezone.utc),
    )
    assert actual == (start, end)
    assert "current_period_start" in db.calls[0][0]
    assert db.calls[0][1]["source_reference"] == "sub_123"



def test_sandbox_contract_window_uses_utc_calendar_month_without_provider_lookup():
    db = FakeDB(lambda _sql, _params: pytest.fail("Sandbox baseline must not require a Paddle subscription lookup."))
    local_now = datetime(2026, 12, 19, 9, 7, tzinfo=timezone(timedelta(hours=3)))

    actual = usage._window_for(
        db,
        window_type="billing_period",
        workspace_id=2,
        billing_account_id="00000000-0000-0000-0000-000000000002",
        source_reference="ttl-sandbox-v2:workspace-2",
        grant_source="contract",
        now=local_now,
        quota_key="quota.claims.monthly",
    )

    assert actual == (
        datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc),
        datetime(2027, 1, 1, 0, 0, tzinfo=timezone.utc),
    )
    assert db.calls == []


def test_non_sandbox_contract_monthly_quota_still_requires_provider_period():
    db = FakeDB(lambda _sql, _params: Result(rows=[]))

    with pytest.raises(Exception, match="subscription_period_unavailable"):
        usage._window_for(
            db,
            window_type="billing_period",
            workspace_id=21,
            billing_account_id="00000000-0000-0000-0000-000000000021",
            source_reference="ttl-professional-contract:workspace-21",
            grant_source="contract",
            now=datetime(2026, 12, 19, tzinfo=timezone.utc),
            quota_key="quota.claims.monthly",
        )

    assert len(db.calls) == 1
    assert db.calls[0][1]["source_reference"] == "ttl-professional-contract:workspace-21"


def test_monthly_window_fails_closed_when_provider_period_missing():
    db = FakeDB(lambda _sql, _params: Result(rows=[]))
    with pytest.raises(Exception, match="subscription_period_unavailable"):
        usage._window_for(
            db,
            window_type="billing_period",
            workspace_id=21,
            billing_account_id="00000000-0000-0000-0000-000000000001",
            source_reference="sub_missing",
            now=datetime(2026, 11, 19, tzinfo=timezone.utc),
        )


def test_only_verified_capacity_adapters_are_available(monkeypatch):
    monkeypatch.setattr(usage, "_CAPACITY_SEATS_SQL", usage.text("SELECT 12"))

    def handle(sql, params):
        if "JOIN public.ttl_entitlement_resource_mappings_v2" in sql:
            expected = {
                "quota.seats": (
                    "operation",
                    "workspace_memberships.active_membership_count",
                ),
                "quota.accounts": (
                    "operation",
                    "broker_accounts.active_canonical_trading_accounts",
                ),
                "quota.iec.active_grants": (
                    "operation",
                    "iec_authorization_grants.effective_read_only_grant_count",
                ),
                "quota.iec.institutions": (
                    "operation",
                    "iec_institutional_profiles.registered_institution_count",
                ),
                "quota.iec.internal_systems": (
                    "operation",
                    "iec_institutional_system_connections.registered_system_count",
                ),
                "quota.iec.provider_sources": (
                    "operation",
                    "iec_source_nodes.registered_provider_source_node_count",
                ),
            }
            resource_type, resource_key = expected[params["entitlement_key"]]
            assert params == {
                "entitlement_key": params["entitlement_key"],
                "resource_type": resource_type,
                "resource_key": resource_key,
            }
            return Result(scalar=1)
        if "FROM public.broker_accounts" in sql:
            assert params == {"workspace_id": 9}
            return Result(scalar=4)
        if "FROM public.iec_authorization_grants" in sql:
            assert params["workspace_id"] == 9
            assert "effective_at" in params
            assert "g.state = 'ACTIVE'" in sql
            assert "g.read_only IS TRUE" in sql
            assert "g.license_reference IS NULL" in sql
            assert "upper(coalesce(g.license_state, '')) IN ('ACTIVE', 'VALID')" in sql
            assert "p.lifecycle_status = 'ACTIVE'" in sql
            return Result(scalar=5)
        if "FROM public.iec_institutional_profiles" in sql:
            assert params == {"workspace_id": 9}
            assert "p.lifecycle_status = 'ACTIVE'" in sql
            return Result(scalar=2)
        if "FROM public.iec_institutional_system_connections" in sql:
            assert params == {"workspace_id": 9}
            assert "s.lifecycle_status = 'ACTIVE'" in sql
            assert "p.lifecycle_status = 'ACTIVE'" in sql
            return Result(scalar=3)
        if "FROM public.iec_source_nodes" in sql:
            assert params == {"workspace_id": 9}
            # Source nodes linked to a decommissioned system no longer consume
            # provider-source capacity. Unattached topology nodes remain eligible
            # when their institutional profile is active.
            assert "n.connection_id IS NULL" in sql
            assert "s.system_connection_id = n.connection_id" in sql
            assert "s.lifecycle_status = 'ACTIVE'" in sql
            return Result(scalar=4)
        return Result(scalar=12)

    db = FakeDB(handle)
    assert usage._measure_capacity(db, workspace_id=9, billing_account_id="acct", quota_key="quota.seats", now=datetime.now(timezone.utc)) == Decimal(12)
    assert len(db.calls) == 2  # exact mapping validation, then canonical count query
    assert usage._measure_capacity(db, workspace_id=9, billing_account_id="acct", quota_key="quota.accounts", now=datetime.now(timezone.utc)) == Decimal(4)
    assert len(db.calls) == 4
    now = datetime.now(timezone.utc)
    assert usage._measure_capacity(db, workspace_id=9, billing_account_id="acct", quota_key="quota.iec.active_grants", now=now) == Decimal(5)
    assert usage._measure_capacity(db, workspace_id=9, billing_account_id="acct", quota_key="quota.iec.institutions", now=now) == Decimal(2)
    assert usage._measure_capacity(db, workspace_id=9, billing_account_id="acct", quota_key="quota.iec.internal_systems", now=now) == Decimal(3)
    assert usage._measure_capacity(db, workspace_id=9, billing_account_id="acct", quota_key="quota.iec.provider_sources", now=now) == Decimal(3)
    assert all(params.get("workspace_id") == 9 for _, params in db.calls if "workspace_id" in params)


def test_workspace_capacity_adapter_uses_scoped_database_function():
    def handle(sql, params):
        if "JOIN public.ttl_entitlement_resource_mappings_v2" in sql:
            assert params == {
                "entitlement_key": "quota.workspaces",
                "resource_type": "operation",
                "resource_key": "ttl_entitlements_v22_count_account_workspaces",
            }
            return Result(scalar=1)
        if "ttl_entitlements_v22_count_account_workspaces" in sql:
            return Result(scalar=3)
        raise AssertionError(sql)

    db = FakeDB(handle)
    result = usage._measure_capacity(
        db,
        workspace_id=9,
        billing_account_id="00000000-0000-0000-0000-000000000001",
        quota_key="quota.workspaces",
        now=datetime.now(timezone.utc),
    )
    assert result == Decimal(3)
    assert len(db.calls) == 2
    assert "ttl_entitlements_v22_count_account_workspaces" in db.calls[1][0]


def test_projection_passes_account_and_window_scope_to_reservation_query(monkeypatch):
    account_id = "00000000-0000-0000-0000-000000000001"
    start = datetime(2026, 11, 5, tzinfo=timezone.utc)
    end = datetime(2026, 12, 5, tzinfo=timezone.utc)
    monkeypatch.setattr(usage, "get_entitlement_value", lambda *_a, **_kw: {
        "value": 100, "value_type": "integer", "quota_window": "billing_period",
        "billing_account_id": account_id, "source_reference": "sub_123",
        "enforcement_class": "quota", "unit_label": "records",
    })
    def handle(sql, params):
        if "FROM public.ttl_subscriptions_v2" in sql:
            return Result(rows=[{"current_period_start": start, "current_period_end": end, "billing_interval": "month"}])
        if "FROM public.ttl_usage_events_v2" in sql:
            return Result(scalar=Decimal(12))
        if "FROM public.ttl_usage_reservations_v2" in sql:
            assert params["billing_account_id"] == account_id
            assert params["window_type"] == "billing_period"
            return Result(scalar=Decimal(3))
        raise AssertionError(sql)
    db = FakeDB(handle)
    p = usage.get_quota_projection(db, workspace_id=9, quota_key="quota.records.monthly", effective_at=datetime(2026, 11, 19, tzinfo=timezone.utc))
    assert p.used == Decimal(12)
    assert p.reserved == Decimal(3)
    assert p.remaining == Decimal(85)


def test_account_workspace_reservations_are_account_scoped_in_sql():
    sql = str(usage._ACTIVE_RESERVATIONS_SQL)
    assert "billing_account_id = CAST(:billing_account_id AS uuid)" in sql
    assert "'capacity' AND :quota_key = 'quota.workspaces'" in sql
    lock_source = usage.reserve_quota.__code__.co_consts
    assert any("ttl-quota-account-v2" in str(item) for item in lock_source)


def test_gauge_release_is_scoped_to_specific_operation_and_reference(monkeypatch):
    monkeypatch.setattr(usage, "get_entitlement_value", lambda *_a, **_kw: {
        "value": 1000, "value_type": "integer", "quota_window": "gauge",
        "billing_account_id": "acct", "source_reference": "sub_1", "unit_label": "bytes",
    })
    monkeypatch.setattr(usage, "get_quota_projection", lambda *_a, **_kw: QuotaProjection(
        workspace_id=9, quota_key="quota.storage.bytes", unit_label="bytes", window_type="gauge",
        window_start=usage._EPOCH, window_end=usage._FAR_FUTURE, limit=Decimal(1000), used=Decimal(80),
        reserved=Decimal(0), remaining=Decimal(920), over_limit=Decimal(0),
    ))
    def handle(sql, params):
        if "pg_advisory_xact_lock" in sql:
            return Result()
        if "SELECT usage_event_id::text AS usage_event_id" in sql:
            return Result(rows=[])
        if "operation_balance" in sql:
            assert params["operation_key"] == "document.upload"
            assert params["operation_reference"] == "doc-44"
            return Result(scalar=Decimal(200))
        if "INSERT INTO public.ttl_usage_events_v2" in sql:
            assert params["idempotency_key"] == "adjustment-44"
            return Result(rows=[{"usage_event_id": "event-44"}])
        raise AssertionError(sql)
    db = FakeDB(handle)
    out = usage.record_usage_adjustment(
        db, workspace_id=9, quota_key="quota.storage.bytes", quantity="50", direction="release",
        idempotency_key=" adjustment-44 ", operation_key=" document.upload ",
        operation_reference=" doc-44 ", occurred_at=datetime(2026, 11, 19, tzinfo=timezone.utc),
    )
    assert out["usage_event_id"] == "event-44"
    lookup = [params for sql, params in db.calls if "SELECT usage_event_id::text AS usage_event_id" in sql][0]
    assert lookup["idempotency_key"] == "adjustment-44"


def test_gauge_release_cannot_overdraw_an_object_operation(monkeypatch):
    monkeypatch.setattr(usage, "get_entitlement_value", lambda *_a, **_kw: {
        "value": 1000, "value_type": "integer", "quota_window": "gauge",
        "billing_account_id": "acct", "source_reference": "sub_1", "unit_label": "bytes",
    })
    monkeypatch.setattr(usage, "get_quota_projection", lambda *_a, **_kw: QuotaProjection(
        workspace_id=9, quota_key="quota.storage.bytes", unit_label="bytes", window_type="gauge",
        window_start=usage._EPOCH, window_end=usage._FAR_FUTURE, limit=Decimal(1000), used=Decimal(80),
        reserved=Decimal(0), remaining=Decimal(920), over_limit=Decimal(0),
    ))
    def handle(sql, _params):
        if "pg_advisory_xact_lock" in sql or "SELECT usage_event_id::text AS usage_event_id" in sql:
            return Result(rows=[])
        if "operation_balance" in sql:
            return Result(scalar=Decimal(10))
        raise AssertionError("insert must not execute after an excessive release")
    db = FakeDB(handle)
    with pytest.raises(UsageReservationError, match="usage_release_exceeds_operation_balance"):
        usage.record_usage_adjustment(
            db, workspace_id=9, quota_key="quota.storage.bytes", quantity=11, direction="release",
            idempotency_key="adj-1", operation_key="document.upload", operation_reference="doc-1",
        )


def test_invalid_naive_timestamps_are_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        usage._window_for(
            FakeDB(lambda *_: Result(rows=[])), window_type="gauge", workspace_id=9,
            billing_account_id=None, source_reference=None, now=datetime(2026, 11, 19),
        )


def test_reservation_for_workspace_quota_uses_account_wide_advisory_lock(monkeypatch):
    account_id = "00000000-0000-0000-0000-000000000001"
    epoch = usage._EPOCH
    future = usage._FAR_FUTURE
    entitlement = {
        "value": 13, "value_type": "integer", "quota_window": "capacity",
        "billing_account_id": account_id, "source_reference": "sub_123", "unit_label": "workspaces",
    }
    monkeypatch.setattr(usage, "get_entitlement_value", lambda *_a, **_kw: entitlement)
    monkeypatch.setattr(usage, "_window_for", lambda *_a, **_kw: (epoch, future))
    monkeypatch.setattr(usage, "get_quota_projection", lambda *_a, **_kw: QuotaProjection(
        workspace_id=9, quota_key="quota.workspaces", unit_label="workspaces", window_type="capacity",
        window_start=epoch, window_end=future, limit=Decimal(13), used=Decimal(9),
        reserved=Decimal(1), remaining=Decimal(3), over_limit=Decimal(0),
    ))

    def handle(sql, params):
        if "FROM public.ttl_usage_reservations_v2" in sql and "idempotency_key = :idempotency_key" in sql:
            return Result(rows=[])
        if "pg_advisory_xact_lock" in sql:
            assert params["lock_key"].startswith(f"ttl-quota-account-v2:{account_id}:quota.workspaces:")
            return Result()
        if "INSERT INTO public.ttl_usage_reservations_v2" in sql:
            assert params["billing_account_id"] == account_id
            return Result(rows=[{
                "usage_reservation_id": "reservation-1", "workspace_id": 9,
                "quota_key": "quota.workspaces", "requested_quantity": Decimal(1),
                "committed_quantity": Decimal(0), "reservation_status": "reserved",
                "idempotency_key": "workspace-create-9", "expires_at": datetime.now(timezone.utc) + timedelta(minutes=10),
                "window_start": epoch, "window_end": future,
                "operation_key": "workspace.create", "operation_reference": "workspace-14",
            }])
        raise AssertionError(sql)

    db = FakeDB(handle)
    result = usage.reserve_quota(
        db,
        workspace_id=9,
        quota_key="quota.workspaces",
        requested_quantity=1,
        idempotency_key="workspace-create-9",
        operation_key="workspace.create",
        operation_reference="workspace-14",
        effective_at=datetime(2026, 11, 19, tzinfo=timezone.utc),
    )
    assert result["reservation_status"] == "reserved"


def test_workspace_capacity_projection_uses_scoped_account_reservation_aggregate(monkeypatch):
    account_id = "00000000-0000-0000-0000-000000000001"
    monkeypatch.setattr(usage, "get_entitlement_value", lambda *_a, **_kw: {
        "value": 10, "value_type": "integer", "quota_window": "capacity",
        "billing_account_id": account_id, "source_reference": "sub_123",
        "enforcement_class": "quota", "unit_label": "workspaces",
    })
    def handle(sql, params):
        if "JOIN public.ttl_entitlement_resource_mappings_v2" in sql:
            assert params == {
                "entitlement_key": "quota.workspaces",
                "resource_type": "operation",
                "resource_key": "ttl_entitlements_v22_count_account_workspaces",
            }
            return Result(scalar=1)
        if "ttl_entitlements_v22_count_account_workspaces" in sql:
            return Result(scalar=8)
        if "ttl_entitlements_v22_sum_account_workspace_reservations" in sql:
            assert params["exclude_reservation_id"] is None
            return Result(scalar=Decimal(1))
        raise AssertionError(sql)
    projection = usage.get_quota_projection(
        FakeDB(handle), workspace_id=21, quota_key="quota.workspaces",
        effective_at=datetime(2026, 11, 19, tzinfo=timezone.utc),
    )
    assert projection.used == Decimal(8)
    assert projection.reserved == Decimal(1)
    assert projection.remaining == Decimal(1)


def test_manual_comp_monthly_window_uses_utc_calendar_month_without_provider_lookup():
    db = FakeDB(lambda _sql, _params: pytest.fail(
        "Manual-comp usage must not require a provider subscription-period lookup."
    ))
    local_now = datetime(2026, 12, 23, 16, 34, tzinfo=timezone(timedelta(hours=3)))

    actual = usage._window_for(
        db,
        window_type="billing_period",
        workspace_id=1,
        billing_account_id="00000000-0000-0000-0000-000000000001",
        source_reference="internal-manual-comp-grant",
        grant_source="manual_comp",
        now=local_now,
        quota_key="quota.claims.monthly",
    )

    assert actual == (
        datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc),
        datetime(2027, 1, 1, 0, 0, tzinfo=timezone.utc),
    )
    assert db.calls == []


def test_manual_comp_quota_reservation_uses_the_same_calendar_month_window(monkeypatch):
    account_id = "00000000-0000-0000-0000-000000000001"
    local_now = datetime(2026, 12, 23, 16, 34, tzinfo=timezone(timedelta(hours=3)))
    entitlement = {
        "value": 100,
        "value_type": "integer",
        "quota_window": "billing_period",
        "billing_account_id": account_id,
        "source_reference": "internal-manual-comp-grant",
        "grant_source": "manual_comp",
        "enforcement_class": "quota",
        "unit_label": "claims",
    }
    monkeypatch.setattr(usage, "get_entitlement_value", lambda *_a, **_kw: entitlement)
    monkeypatch.setattr(usage, "get_quota_projection", lambda *_a, **_kw: QuotaProjection(
        workspace_id=1,
        quota_key="quota.claims.monthly",
        unit_label="claims",
        window_type="billing_period",
        window_start=datetime(2026, 12, 1, tzinfo=timezone.utc),
        window_end=datetime(2027, 1, 1, tzinfo=timezone.utc),
        limit=Decimal(100),
        used=Decimal(0),
        reserved=Decimal(0),
        remaining=Decimal(100),
        over_limit=Decimal(0),
    ))

    def handle(sql, params):
        if "FROM public.ttl_usage_reservations_v2" in sql and "idempotency_key = :idempotency_key" in sql:
            return Result(rows=[])
        if "pg_advisory_xact_lock" in sql:
            assert params["lock_key"].startswith("ttl-quota-v2:1:quota.claims.monthly:")
            return Result()
        if "INSERT INTO public.ttl_usage_reservations_v2" in sql:
            assert params["window_start"] == datetime(2026, 12, 1, tzinfo=timezone.utc)
            assert params["window_end"] == datetime(2027, 1, 1, tzinfo=timezone.utc)
            assert params["billing_account_id"] == account_id
            return Result(rows=[{
                "usage_reservation_id": "00000000-0000-4000-8000-000000000101",
                "workspace_id": 1,
                "quota_key": "quota.claims.monthly",
                "requested_quantity": Decimal(1),
                "committed_quantity": Decimal(0),
                "reservation_status": "reserved",
                "idempotency_key": "manual-comp-claim-101",
                "expires_at": datetime(2026, 12, 23, 14, 0, tzinfo=timezone.utc),
                "window_start": datetime(2026, 12, 1, tzinfo=timezone.utc),
                "window_end": datetime(2027, 1, 1, tzinfo=timezone.utc),
                "operation_key": "ucs.claim.materialization",
                "operation_reference": "ucs-snapshot:1:101:1:manual-comp",
            }])
        raise AssertionError(f"Unexpected SQL: {sql}")

    db = FakeDB(handle)
    result = usage.reserve_quota(
        db,
        workspace_id=1,
        quota_key="quota.claims.monthly",
        requested_quantity=1,
        idempotency_key="manual-comp-claim-101",
        operation_key="ucs.claim.materialization",
        operation_reference="ucs-snapshot:1:101:1:manual-comp",
        effective_at=local_now,
    )

    assert result["reservation_status"] == "reserved"
    assert len(db.calls) == 4
    assert all("FROM public.ttl_subscriptions_v2" not in sql for sql, _ in db.calls)


def test_all_billing_period_window_calls_propagate_the_effective_grant_source():
    import ast
    from pathlib import Path

    source_path = Path(usage.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    functions = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }

    expected = {
        "get_quota_projection",
        "reserve_quota",
        "commit_quota_reservation",
    }
    for function_name in expected:
        function = functions[function_name]
        window_calls = [
            node for node in ast.walk(function)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_window_for"
        ]
        assert window_calls, f"{function_name} must resolve a quota window"
        for call in window_calls:
            assert any(
                keyword.arg == "grant_source"
                and isinstance(keyword.value, ast.Call)
                and isinstance(keyword.value.func, ast.Attribute)
                and keyword.value.func.attr == "get"
                and len(keyword.value.args) == 1
                and isinstance(keyword.value.args[0], ast.Constant)
                and keyword.value.args[0].value == "grant_source"
                for keyword in call.keywords
            ), f"{function_name} must forward grant_source into _window_for"


def test_manual_comp_reservation_commit_reuses_calendar_month_window(monkeypatch):
    reservation_id = "00000000-0000-4000-8000-000000000201"
    workspace_id = 1
    quota_key = "quota.claims.monthly"
    period_start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    period_end = datetime(2027, 1, 1, tzinfo=timezone.utc)
    now = datetime(2026, 12, 23, 13, 45, tzinfo=timezone.utc)
    reservation = {
        "usage_reservation_id": reservation_id,
        "workspace_id": workspace_id,
        "quota_key": quota_key,
        "window_start": period_start,
        "window_end": period_end,
        "requested_quantity": Decimal(1),
        "committed_quantity": Decimal(0),
        "reservation_status": "reserved",
        "idempotency_key": "manual-comp-claim-201",
        "expires_at": now + timedelta(minutes=10),
        "billing_account_id": "00000000-0000-0000-0000-000000000001",
        "operation_key": "ucs.claim.materialization",
        "operation_reference": "ucs-snapshot:1:201:1:manual-comp",
        "reservation_metadata": {
            "grant_source_reference": "internal-manual-comp-grant",
        },
        "committed_event_id": None,
    }
    entitlement = {
        "value": 100,
        "value_type": "integer",
        "quota_window": "billing_period",
        "billing_account_id": reservation["billing_account_id"],
        "source_reference": "internal-manual-comp-grant",
        "grant_source": "manual_comp",
        "enforcement_class": "quota",
        "unit_label": "claims",
    }
    window_calls = []
    original_window = usage._window_for

    def tracked_window(db, **kwargs):
        window_calls.append(kwargs.get("grant_source"))
        return original_window(db, **kwargs)

    monkeypatch.setattr(usage, "_load_reservation_for_update", lambda *_a, **_kw: dict(reservation))
    monkeypatch.setattr(usage, "get_entitlement_value", lambda *_a, **_kw: entitlement)
    monkeypatch.setattr(usage, "_window_for", tracked_window)

    def handle(sql, params):
        if "INSERT INTO public.ttl_usage_events_v2" in sql:
            assert params["window_start"] if "window_start" in params else True
            assert params["billing_account_id"] == reservation["billing_account_id"]
            assert params["quota_key"] == quota_key
            return Result(rows=[{"usage_event_id": "00000000-0000-4000-8000-000000000202"}])
        if "UPDATE public.ttl_usage_reservations_v2" in sql:
            assert params["reservation_id"] == reservation_id
            assert params["window_start"] if "window_start" in params else True
            return Result(rows=[{
                "usage_reservation_id": reservation_id,
                "reservation_status": "committed",
                "committed_quantity": Decimal(1),
                "committed_event_id": "00000000-0000-4000-8000-000000000202",
            }])
        raise AssertionError(f"Unexpected SQL: {sql}")

    db = FakeDB(handle)
    result = usage.commit_quota_reservation(
        db,
        workspace_id=workspace_id,
        reservation_id=reservation_id,
        committed_quantity=1,
        actor_user_id=29,
        occurred_at=now,
        usage_occurred_at=now,
    )

    assert window_calls == ["manual_comp"]
    assert result["reservation_status"] == "committed"
    assert result["usage_event_id"] == "00000000-0000-4000-8000-000000000202"
