from __future__ import annotations

import os
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.db import SessionLocal
from app.core.rls_context import set_rls_context
from app.services.entitlements_v2.contracts import QuotaExceeded
from app.services.entitlements_v2.evaluator import get_entitlement_value
from app.services.entitlements_v2.usage import (
    commit_quota_reservation,
    get_quota_projection,
    reserve_quota,
)


_EXPECTED_BRANCH_ID = "br-tiny-night-aln5l5c9"
_EXPECTED_TARGET_ALIAS = "batch2_244_acceptance"
_WORKSPACE_ID = int(os.getenv("TTL_BATCH2_POSTGRES_WORKSPACE_ID", "2"))
_TEST_REFERENCE = "sub_ttl_batch2_postgres_acceptance_20261210"

_LIMITS = {
    "quota.api_requests.monthly": Decimal("10000"),
    "quota.external_requests.monthly": Decimal("50"),
    "quota.iec.active_grants": Decimal("5"),
    "quota.iec.institutions": Decimal("1"),
    "quota.iec.internal_systems": Decimal("5"),
    "quota.iec.provider_sources": Decimal("5"),
}

_CAPACITY_QUOTAS = (
    "quota.iec.active_grants",
    "quota.iec.institutions",
    "quota.iec.internal_systems",
    "quota.iec.provider_sources",
)
_MONTHLY_QUOTAS = (
    "quota.api_requests.monthly",
    "quota.external_requests.monthly",
)

pytestmark = pytest.mark.skipif(
    os.getenv("TTL_BATCH2_POSTGRES_ACCEPTANCE") != "1",
    reason="requires explicit isolated Neon Batch 2 acceptance opt-in",
)


def _assert_acceptance_target(db) -> None:
    branch_id = os.getenv("TTL_BATCH2_EXPECTED_BRANCH_ID", "")
    target_alias = os.getenv("TTL_BATCH2_EXPECTED_TARGET_ALIAS", "")
    assert branch_id == _EXPECTED_BRANCH_ID, "wrong or unconfirmed Neon acceptance branch"
    assert target_alias == _EXPECTED_TARGET_ALIAS, "run inside the Batch 2 acceptance database-target scope"

    row = db.execute(
        text("SELECT current_user AS db_role, current_database() AS db_name, current_setting('application_name') AS app_name")
    ).mappings().one()
    assert row["db_role"] == "ttl_app_runtime", f"unexpected runtime DB role: {row['db_role']}"
    assert row["db_name"] == "neondb", f"unexpected database: {row['db_name']}"
    assert str(row["app_name"] or "").startswith("ttl-api"), "not running as the API runtime service"


def _reserve(db, quota_key: str, amount: Decimal, suffix: str):
    return reserve_quota(
        db,
        workspace_id=_WORKSPACE_ID,
        quota_key=quota_key,
        requested_quantity=amount,
        idempotency_key=f"TTL-B2-PG:{_TEST_REFERENCE}:{quota_key}:{suffix}",
        operation_key="billing_v2.batch2.postgres_acceptance",
        operation_reference=f"{_TEST_REFERENCE}:{suffix}",
        actor_user_id=None,
        ttl_seconds=300,
    )


def test_batch2_six_quota_mappings_against_postgres_runtime_and_rollback():
    db = SessionLocal()
    try:
        _assert_acceptance_target(db)
        set_rls_context(db, workspace_id=_WORKSPACE_ID)

        # Verify all six effective grants and exact validated resource mappings
        # through the real entitlement evaluator using ttl_app_runtime.
        effective = {}
        for quota_key, expected_limit in _LIMITS.items():
            grant = get_entitlement_value(
                db,
                workspace_id=_WORKSPACE_ID,
                entitlement_key=quota_key,
                expected_type="quota",
            )
            assert Decimal(str(grant["value"])) == expected_limit
            assert grant["enforcement_class"] == "quota"
            assert grant["source_reference"] == _TEST_REFERENCE
            effective[quota_key] = grant

        # Verify actual database-backed capacity measurements and reservations.
        measured = {}
        for quota_key in _CAPACITY_QUOTAS:
            projection = get_quota_projection(
                db, workspace_id=_WORKSPACE_ID, quota_key=quota_key
            )
            assert projection.window_type == "capacity"
            assert projection.limit == _LIMITS[quota_key]
            assert projection.remaining > 0
            measured[quota_key] = projection.used

            amount_to_reserve = projection.remaining
            first = _reserve(db, quota_key, amount_to_reserve, "capacity-first")
            replay = _reserve(db, quota_key, amount_to_reserve, "capacity-first")
            assert first["usage_reservation_id"] == replay["usage_reservation_id"]
            assert replay["idempotent_replay"] is True

            full = get_quota_projection(
                db, workspace_id=_WORKSPACE_ID, quota_key=quota_key
            )
            assert full.remaining == 0
            assert full.reserved == amount_to_reserve
            with pytest.raises(QuotaExceeded):
                _reserve(db, quota_key, Decimal("1"), "capacity-exhaustion")

        # Verify annual subscriptions receive an anchor-based monthly subperiod
        # for both monthly meters, then reserve, settle, and replay each meter.
        now = datetime.now(timezone.utc)
        monthly_outcomes = {}
        for quota_key in _MONTHLY_QUOTAS:
            initial = get_quota_projection(
                db, workspace_id=_WORKSPACE_ID, quota_key=quota_key, effective_at=now
            )
            assert initial.window_type == "billing_period"
            assert initial.window_start == datetime(2026, 11, 30, 15, 30, tzinfo=timezone.utc)
            assert initial.window_end == datetime(2026, 12, 31, 15, 30, tzinfo=timezone.utc)
            assert initial.used == 0
            assert initial.reserved == 0

            reserved = _reserve(db, quota_key, Decimal("1"), "monthly-first")
            replay = _reserve(db, quota_key, Decimal("1"), "monthly-first")
            assert reserved["usage_reservation_id"] == replay["usage_reservation_id"]
            assert replay["idempotent_replay"] is True

            committed = commit_quota_reservation(
                db,
                workspace_id=_WORKSPACE_ID,
                reservation_id=reserved["usage_reservation_id"],
                committed_quantity=Decimal("1"),
                occurred_at=now,
                usage_occurred_at=now,
            )
            assert committed["reservation_status"] == "committed"
            replay_commit = commit_quota_reservation(
                db,
                workspace_id=_WORKSPACE_ID,
                reservation_id=reserved["usage_reservation_id"],
                committed_quantity=Decimal("1"),
                occurred_at=now,
                usage_occurred_at=now,
            )
            assert replay_commit["idempotent_replay"] is True

            after = get_quota_projection(
                db, workspace_id=_WORKSPACE_ID, quota_key=quota_key, effective_at=now
            )
            assert after.used == Decimal("1")
            assert after.remaining == _LIMITS[quota_key] - Decimal("1")
            with pytest.raises(QuotaExceeded):
                _reserve(db, quota_key, after.remaining + Decimal("1"), "monthly-exhaustion")

            monthly_outcomes[quota_key] = {
                "window_start": after.window_start.isoformat(),
                "window_end": after.window_end.isoformat(),
                "used_after_commit": str(after.used),
            }

        # Keep output concise but useful in the pytest log.
        print(
            "BATCH2_POSTGRES_ACCEPTANCE=PASS",
            f"workspace={_WORKSPACE_ID}",
            f"capacity_counts={{{', '.join(f'{k}:{v}' for k, v in measured.items())}}}",
            f"monthly={monthly_outcomes}",
        )
    finally:
        # Every reservation and usage event created by this test is rolled back.
        db.rollback()
        db.close()
