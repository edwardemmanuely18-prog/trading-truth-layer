from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.services.entitlements_v2 import usage
from app.services.entitlements_v2.contracts import EntitlementIntegrityError


class Result:
    def __init__(self, rows=None):
        self.rows = rows or []

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.rows[0] if self.rows else None


class FakeDB:
    def __init__(self, row):
        self.row = row
        self.calls = []

    def execute(self, statement, params=None):
        self.calls.append((str(statement), params or {}))
        return Result(rows=[self.row] if self.row is not None else [])


def _resolve(*, interval, start, end, now, quota_key="quota.claims.monthly"):
    db = FakeDB({
        "current_period_start": start,
        "current_period_end": end,
        "billing_interval": interval,
    })
    window = usage._window_for(
        db,
        window_type="billing_period",
        workspace_id=41,
        billing_account_id="00000000-0000-0000-0000-000000000041",
        source_reference="sub_annual_41",
        now=now,
        quota_key=quota_key,
    )
    return db, window


def test_annual_claim_window_is_anchored_to_january_31_without_cumulative_drift():
    start = datetime(2026, 1, 31, 15, 30, tzinfo=timezone.utc)
    end = datetime(2027, 1, 31, 15, 30, tzinfo=timezone.utc)
    now = datetime(2026, 3, 15, 9, 0, tzinfo=timezone.utc)

    db, actual = _resolve(interval="year", start=start, end=end, now=now)

    assert actual == (
        datetime(2026, 2, 28, 15, 30, tzinfo=timezone.utc),
        datetime(2026, 3, 31, 15, 30, tzinfo=timezone.utc),
    )
    assert "JOIN public.ttl_price_versions_v2" in db.calls[0][0]
    assert "pr.billing_interval" in db.calls[0][0]
    assert db.calls[0][1]["source_reference"] == "sub_annual_41"


def test_exact_anchored_boundary_starts_the_next_subperiod():
    start = datetime(2026, 1, 31, 0, 0, tzinfo=timezone.utc)
    end = datetime(2027, 1, 31, 0, 0, tzinfo=timezone.utc)
    boundary = datetime(2026, 3, 31, 0, 0, tzinfo=timezone.utc)

    _, actual = _resolve(interval="year", start=start, end=end, now=boundary)

    assert actual == (
        boundary,
        datetime(2026, 4, 30, 0, 0, tzinfo=timezone.utc),
    )


def test_time_before_clamped_month_end_remains_in_previous_subperiod():
    start = datetime(2026, 1, 31, 15, 30, tzinfo=timezone.utc)
    end = datetime(2027, 1, 31, 15, 30, tzinfo=timezone.utc)
    now = datetime(2026, 2, 28, 15, 29, 59, tzinfo=timezone.utc)

    _, actual = _resolve(interval="year", start=start, end=end, now=now)

    assert actual == (
        start,
        datetime(2026, 2, 28, 15, 30, tzinfo=timezone.utc),
    )


def test_leap_day_anchor_clamps_february_and_preserves_later_anchor_day():
    start = datetime(2024, 2, 29, 8, 0, tzinfo=timezone.utc)
    end = datetime(2025, 2, 28, 8, 0, tzinfo=timezone.utc)
    now = datetime(2024, 3, 10, 8, 0, tzinfo=timezone.utc)

    _, actual = _resolve(interval="year", start=start, end=end, now=now)

    assert actual == (
        datetime(2024, 2, 29, 8, 0, tzinfo=timezone.utc),
        datetime(2024, 3, 29, 8, 0, tzinfo=timezone.utc),
    )


def test_final_annual_subperiod_is_clipped_to_provider_period_end():
    start = datetime(2026, 1, 31, 0, 0, tzinfo=timezone.utc)
    end = datetime(2027, 1, 20, 0, 0, tzinfo=timezone.utc)
    now = datetime(2027, 1, 10, 0, 0, tzinfo=timezone.utc)

    _, actual = _resolve(interval="year", start=start, end=end, now=now)

    assert actual == (
        datetime(2026, 12, 31, 0, 0, tzinfo=timezone.utc),
        end,
    )


@pytest.mark.parametrize(
    "quota_key",
    [
        "quota.api_requests.monthly",
        "quota.claims.monthly",
        "quota.external_requests.monthly",
        "quota.iean.external_requests.monthly",
        "quota.records.monthly",
    ],
)
def test_monthly_subscription_retains_exact_provider_period(quota_key):
    start = datetime(2026, 11, 5, 11, 0, tzinfo=timezone.utc)
    end = datetime(2026, 12, 5, 11, 0, tzinfo=timezone.utc)
    now = datetime(2026, 11, 19, 0, 0, tzinfo=timezone.utc)

    _, actual = _resolve(
        interval="month", start=start, end=end, now=now, quota_key=quota_key
    )

    assert actual == (start, end)


@pytest.mark.parametrize(
    "quota_key",
    [
        "quota.api_requests.monthly",
        "quota.claims.monthly",
        "quota.external_requests.monthly",
        "quota.iean.external_requests.monthly",
        "quota.records.monthly",
    ],
)
def test_all_monthly_quota_families_use_anchored_months_on_annual_subscriptions(quota_key):
    start = datetime(2026, 1, 31, 15, 30, tzinfo=timezone.utc)
    end = datetime(2027, 1, 31, 15, 30, tzinfo=timezone.utc)
    now = datetime(2026, 3, 15, 9, 0, tzinfo=timezone.utc)

    _, actual = _resolve(
        interval="year", start=start, end=end, now=now, quota_key=quota_key,
    )

    assert actual == (
        datetime(2026, 2, 28, 15, 30, tzinfo=timezone.utc),
        datetime(2026, 3, 31, 15, 30, tzinfo=timezone.utc),
    )


@pytest.mark.parametrize("interval", [None, "quarter", "annual", ""])
@pytest.mark.parametrize(
    "quota_key",
    [
        "quota.api_requests.monthly",
        "quota.claims.monthly",
        "quota.external_requests.monthly",
        "quota.iean.external_requests.monthly",
        "quota.records.monthly",
    ],
)
def test_monthly_quota_fails_closed_for_unknown_billing_interval(interval, quota_key):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2027, 1, 1, tzinfo=timezone.utc)
    now = datetime(2026, 2, 1, tzinfo=timezone.utc)

    with pytest.raises(EntitlementIntegrityError, match="subscription_billing_interval_unavailable"):
        _resolve(interval=interval, start=start, end=end, now=now, quota_key=quota_key)


def test_claim_meter_fails_closed_for_annual_period_longer_than_twelve_anchored_months():
    start = datetime(2026, 1, 31, tzinfo=timezone.utc)
    end = datetime(2027, 2, 1, tzinfo=timezone.utc)
    now = datetime(2026, 3, 1, tzinfo=timezone.utc)

    with pytest.raises(EntitlementIntegrityError, match="annual_subscription_period_exceeds_twelve_months"):
        _resolve(interval="year", start=start, end=end, now=now)


def test_annual_claim_window_rejects_naive_provider_timestamps():
    start = datetime(2026, 1, 1)
    end = datetime(2027, 1, 1, tzinfo=timezone.utc)
    now = datetime(2026, 2, 1, tzinfo=timezone.utc)

    with pytest.raises(EntitlementIntegrityError, match="subscription_period_invalid"):
        _resolve(interval="year", start=start, end=end, now=now)



def test_reservation_persists_the_annual_claim_subperiod_window(monkeypatch):
    from decimal import Decimal

    start = datetime(2026, 1, 31, 15, 30, tzinfo=timezone.utc)
    end = datetime(2027, 1, 31, 15, 30, tzinfo=timezone.utc)
    now = datetime(2026, 3, 15, 9, 0, tzinfo=timezone.utc)
    account_id = "00000000-0000-0000-0000-000000000041"
    entitlement = {
        "value_type": "integer",
        "quota_window": "billing_period",
        "billing_account_id": account_id,
        "source_reference": "sub_annual_41",
        "value": 50,
        "unit_label": "claim materializations",
    }
    projection = usage.QuotaProjection(
        workspace_id=41,
        quota_key="quota.claims.monthly",
        unit_label="claim materializations",
        window_type="billing_period",
        window_start=datetime(2026, 2, 28, 15, 30, tzinfo=timezone.utc),
        window_end=datetime(2026, 3, 31, 15, 30, tzinfo=timezone.utc),
        limit=Decimal(50),
        used=Decimal(2),
        reserved=Decimal(0),
        remaining=Decimal(48),
        over_limit=Decimal(0),
    )

    monkeypatch.setattr(usage, "get_entitlement_value", lambda *_a, **_kw: entitlement)
    monkeypatch.setattr(usage, "_existing_reservation", lambda *_a, **_kw: None)
    monkeypatch.setattr(usage, "get_quota_projection", lambda *_a, **_kw: projection)

    class InsertResult(Result):
        def one(self):
            return {"usage_reservation_id": "reservation-annual-claim"}

    class ReservationDB(FakeDB):
        def execute(self, statement, params=None):
            params = params or {}
            sql = str(statement)
            self.calls.append((sql, params))
            if "FROM public.ttl_subscriptions_v2" in sql:
                return Result(rows=[{
                    "current_period_start": start,
                    "current_period_end": end,
                    "billing_interval": "year",
                }])
            if "pg_advisory_xact_lock" in sql:
                return Result()
            if "INSERT INTO public.ttl_usage_reservations_v2" in sql:
                self.insert_params = params
                return InsertResult(rows=[])
            raise AssertionError(sql)

    db = ReservationDB(None)
    reservation = usage.reserve_quota(
        db,
        workspace_id=41,
        quota_key="quota.claims.monthly",
        requested_quantity=1,
        idempotency_key="annual-claim-materialization-1",
        operation_key="ucs.claim.materialization",
        operation_reference="ucs:claim:101:version:3",
        effective_at=now,
    )

    assert reservation["usage_reservation_id"] == "reservation-annual-claim"
    assert db.insert_params["window_start"] == datetime(2026, 2, 28, 15, 30, tzinfo=timezone.utc)
    assert db.insert_params["window_end"] == datetime(2026, 3, 31, 15, 30, tzinfo=timezone.utc)


def test_commit_rejects_a_claim_reservation_from_the_previous_monthly_subperiod(monkeypatch):
    from datetime import timedelta

    start = datetime(2026, 1, 31, 15, 30, tzinfo=timezone.utc)
    end = datetime(2027, 1, 31, 15, 30, tzinfo=timezone.utc)
    now = datetime(2026, 3, 15, 9, 0, tzinfo=timezone.utc)
    account_id = "00000000-0000-0000-0000-000000000041"
    reservation = {
        "usage_reservation_id": "00000000-0000-0000-0000-000000000042",
        "quota_key": "quota.claims.monthly",
        "billing_account_id": account_id,
        "reservation_status": "reserved",
        "requested_quantity": 1,
        "expires_at": now + timedelta(minutes=5),
        "reservation_metadata": {"grant_source_reference": "sub_annual_41"},
        "window_start": start,
        "window_end": datetime(2026, 2, 28, 15, 30, tzinfo=timezone.utc),
    }
    entitlement = {
        "value_type": "integer",
        "quota_window": "billing_period",
        "billing_account_id": account_id,
        "source_reference": "sub_annual_41",
        "value": 50,
        "unit_label": "claim materializations",
    }
    monkeypatch.setattr(usage, "get_entitlement_value", lambda *_a, **_kw: entitlement)

    class CommitDB(FakeDB):
        def execute(self, statement, params=None):
            sql = str(statement)
            self.calls.append((sql, params or {}))
            if "FROM public.ttl_usage_reservations_v2" in sql:
                return Result(rows=[reservation])
            if "FROM public.ttl_subscriptions_v2" in sql:
                return Result(rows=[{
                    "current_period_start": start,
                    "current_period_end": end,
                    "billing_interval": "year",
                }])
            raise AssertionError(f"Unexpected SQL before stale-window rejection: {sql}")

    db = CommitDB(None)
    with pytest.raises(usage.UsageReservationError, match="reservation_window_is_stale"):
        usage.commit_quota_reservation(
            db,
            workspace_id=41,
            reservation_id="00000000-0000-0000-0000-000000000042",
            actor_user_id=73,
            occurred_at=now,
        )
