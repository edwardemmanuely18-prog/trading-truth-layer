from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from app.services.entitlements_v2 import usage


class _MappingResult:
    def __init__(self, row):
        self._row = row

    def mappings(self):
        return self

    def first(self):
        return self._row


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one(self):
        return self._value


class _ExpiredReservationSession:
    def __init__(self, *, valid_hold: bool):
        self.valid_hold = valid_hold
        self.expired_hold_checks = []
        self.reservation_id = str(uuid4())
        self.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)

    def execute(self, statement, params=None):
        sql = str(statement)
        params = dict(params or {})
        if "FOR UPDATE" in sql:
            return _MappingResult({
                "usage_reservation_id": self.reservation_id,
                "workspace_id": 2,
                "quota_key": "quota.external_requests.monthly",
                "billing_account_id": str(uuid4()),
                "operation_key": "test.dispatch",
                "operation_reference": "test-reference",
                "reservation_metadata": {"grant_source_reference": "test-grant"},
                "requested_quantity": 1,
                "committed_quantity": 0,
                "reservation_status": "reserved",
                "idempotency_key": "test-idempotency",
                "expires_at": self.expires_at,
                "window_start": datetime(2026, 12, 1, tzinfo=timezone.utc),
                "window_end": datetime(2027, 1, 1, tzinfo=timezone.utc),
                "committed_event_id": None,
            })
        if "attempt_status = 'unknown_after_send'" in sql and "SELECT EXISTS" in sql:
            self.expired_hold_checks.append(params)
            return _ScalarResult(self.valid_hold)
        raise AssertionError(f"Unexpected SQL in expired-reservation guard: {sql}")


def test_expired_unknown_after_send_holds_are_counted_in_both_meter_queries():
    for statement in (
        usage._ACTIVE_RESERVATIONS_SQL,
        usage._ACTIVE_RESERVATIONS_EXCEPT_SQL,
    ):
        sql = str(statement)
        assert "attempt_status = 'unknown_after_send'" in sql
        assert "metering_status = 'reconciliation_hold'" in sql
        assert "dispatch_started_at <= r.expires_at" in sql
        assert "dispatch_status = 'reconciliation_required'" in sql
        assert "r.expires_at > :effective_at" in sql


def test_expired_reservation_remains_rejected_without_explicit_reconciliation_override():
    db = _ExpiredReservationSession(valid_hold=True)

    with pytest.raises(usage.UsageReservationError, match="reservation_expired"):
        usage.commit_quota_reservation(
            db,
            workspace_id=2,
            reservation_id=db.reservation_id,
        )

    # Ordinary callers do not even query for a reconciliation exception.
    assert db.expired_hold_checks == []


def test_expired_reservation_reconciliation_override_fails_without_exact_live_hold():
    db = _ExpiredReservationSession(valid_hold=False)

    with pytest.raises(usage.UsageReservationError, match="reservation_expired"):
        usage.commit_quota_reservation(
            db,
            workspace_id=2,
            reservation_id=db.reservation_id,
            allow_expired_reconciliation_hold=True,
        )

    assert len(db.expired_hold_checks) == 1
    assert db.expired_hold_checks[0]["workspace_id"] == 2
    assert db.expired_hold_checks[0]["reservation_id"] == db.reservation_id
    assert db.expired_hold_checks[0]["reservation_expires_at"] == db.expires_at


def test_expired_reconciliation_guard_is_bound_to_outbox_and_pre_expiry_dispatch_start():
    sql = str(usage._EXPIRED_RECONCILIATION_HOLD_SQL)
    assert "a.workspace_id = :workspace_id" in sql
    assert "a.usage_reservation_id = CAST(:reservation_id AS uuid)" in sql
    assert "a.attempt_status = 'unknown_after_send'" in sql
    assert "a.metering_status = 'reconciliation_hold'" in sql
    assert "a.dispatch_started_at <= :reservation_expires_at" in sql
    assert "o.dispatch_status = 'reconciliation_required'" in sql


def test_workspace_capacity_sql_function_migration_counts_expired_unknown_holds():
    migration = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "services"
        / "entitlements_v2"
        / "sql"
        / "005_expired_provider_reconciliation_hold_accounting.sql"
    )
    source = migration.read_text(encoding="utf-8")
    assert "CREATE OR REPLACE FUNCTION public.ttl_entitlements_v22_sum_account_workspace_reservations" in source
    assert "a.attempt_status = 'unknown_after_send'" in source
    assert "a.metering_status = 'reconciliation_hold'" in source
    assert "a.dispatch_started_at <= own_reservation.expires_at" in source
    assert "a.dispatch_started_at <= r.expires_at" in source
    assert "o.dispatch_status = 'reconciliation_required'" in source
    assert "SECURITY DEFINER" in source
    assert "SET search_path = pg_catalog" in source
    assert "REVOKE ALL ON FUNCTION public.ttl_entitlements_v22_sum_account_workspace_reservations(uuid) FROM PUBLIC" in source
    assert "GRANT EXECUTE ON FUNCTION public.ttl_entitlements_v22_sum_account_workspace_reservations(uuid) TO ttl_app_runtime" in source


def test_provider_dispatch_cannot_start_after_its_quota_reservation_expired():
    lifecycle = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "services"
        / "api_clients_v2"
        / "provider_dispatch_lifecycle.py"
    ).read_text(encoding="utf-8")
    start_sql = lifecycle.split("_START_ATTEMPT_SQL = text(", 1)[1].split("_START_OUTBOX_SQL = text(", 1)[0]
    assert "ttl_usage_reservations_v2" in start_sql
    assert "reservation_status = 'reserved'" in start_sql
    assert "expires_at > :now" in start_sql


def test_verified_expired_hold_can_settle_at_real_reconciliation_time_and_attribute_usage_time(monkeypatch):
    from decimal import Decimal

    reservation_id = str(uuid4())
    billing_account_id = str(uuid4())
    now = datetime.now(timezone.utc)
    usage_time = now - timedelta(minutes=2)
    window_start = datetime(1970, 1, 1, tzinfo=timezone.utc)
    window_end = datetime(9999, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
    usage_event_id = str(uuid4())

    class _SettlementSession:
        def __init__(self):
            self.calls = []

        def execute(self, statement, params=None):
            sql = str(statement)
            params = dict(params or {})
            self.calls.append((sql, params))
            if "FOR UPDATE" in sql:
                return _MappingResult({
                    "usage_reservation_id": reservation_id,
                    "workspace_id": 2,
                    "quota_key": "quota.external_requests.monthly",
                    "billing_account_id": billing_account_id,
                    "operation_key": "provider_dispatch.external_request",
                    "operation_reference": "late-confirmed-send-test",
                    "reservation_metadata": {"grant_source_reference": "test-monthly-grant"},
                    "requested_quantity": Decimal("1"),
                    "committed_quantity": Decimal("0"),
                    "reservation_status": "reserved",
                    "idempotency_key": "late-confirmed-send-test-key",
                    "expires_at": now - timedelta(seconds=30),
                    "window_start": window_start,
                    "window_end": window_end,
                    "committed_event_id": None,
                })
            if "SELECT EXISTS" in sql and "unknown_after_send" in sql:
                return _ScalarResult(True)
            if "INSERT INTO public.ttl_usage_events_v2" in sql:
                return _MappingResult({"usage_event_id": usage_event_id})
            if "UPDATE public.ttl_usage_reservations_v2" in sql:
                return _MappingResult({
                    "usage_reservation_id": reservation_id,
                    "reservation_status": "committed",
                    "committed_quantity": Decimal("1"),
                    "committed_event_id": usage_event_id,
                })
            raise AssertionError(f"Unexpected SQL in settlement fake: {sql}")

    monkeypatch.setattr(usage, "get_entitlement_value", lambda *args, **kwargs: {
        "value_type": "numeric",
        "source_reference": "test-monthly-grant",
        "quota_window": "gauge",
        "billing_account_id": billing_account_id,
        "unit_label": "requests",
        "value": 100,
    })
    monkeypatch.setattr(usage, "_window_for", lambda *args, **kwargs: (window_start, window_end))

    db = _SettlementSession()
    result = usage.commit_quota_reservation(
        db,
        workspace_id=2,
        reservation_id=reservation_id,
        actor_user_id=4,
        occurred_at=now,
        usage_occurred_at=usage_time,
        allow_expired_reconciliation_hold=True,
    )

    assert result["reservation_status"] == "committed"
    assert result["usage_event_id"] == usage_event_id
    hold_check = next(params for sql, params in db.calls if "SELECT EXISTS" in sql)
    assert hold_check["reservation_expires_at"] == now - timedelta(seconds=30)
    usage_event = next(params for sql, params in db.calls if "INSERT INTO public.ttl_usage_events_v2" in sql)
    assert usage_event["occurred_at"] == usage_time
    finalize = next(params for sql, params in db.calls if "UPDATE public.ttl_usage_reservations_v2" in sql)
    assert finalize["finalized_at"] == now
