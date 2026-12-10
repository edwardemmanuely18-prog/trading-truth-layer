from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.services.entitlements_v2 import evaluator
from app.services.entitlements_v2.contracts import EntitlementConflict, EntitlementIntegrityError


class Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows

    def first(self):
        return self._rows[0] if self._rows else None


class FakeDB:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, statement, params=None):
        return Result(self.rows)


def _grant(**overrides):
    row = {
        "entitlement_grant_id": "grant-1",
        "entitlement_key": "feature.claims.read",
        "entitlement_value": True,
        "grant_source": "plan_subscription",
        "source_reference": "sub_123",
        "billing_account_id": "00000000-0000-0000-0000-000000000001",
        "effective_from": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "effective_until": None,
        "entitlement_type": "feature",
        "value_type": "boolean",
        "unit_label": None,
        "enforcement_class": "page_access",
        "lifecycle_status": "active",
        "quota_window": None,
        "has_validated_resource_mapping": True,
    }
    row.update(overrides)
    return row


def test_duplicate_active_grants_fail_closed_even_if_a_row_would_be_blocked(monkeypatch):
    rows = [_grant(), _grant(entitlement_grant_id="grant-2", has_validated_resource_mapping=False)]
    with pytest.raises(EntitlementConflict, match="multiple_effective_grants"):
        evaluator._load_effective_grant_rows(
            FakeDB(rows), 7, datetime(2026, 11, 19, tzinfo=timezone.utc)
        )


def test_unvalidated_resource_mapping_blocks_page_or_operation_entitlement():
    effective, blocked = evaluator._load_effective_grant_rows(
        FakeDB([_grant(has_validated_resource_mapping=False)]),
        7,
        datetime(2026, 11, 19, tzinfo=timezone.utc),
    )
    assert "feature.claims.read" not in effective
    assert blocked["feature.claims.read"] == "resource_mapping_unvalidated"


def test_draft_entitlement_definition_is_not_effective():
    effective, blocked = evaluator._load_effective_grant_rows(
        FakeDB([_grant(lifecycle_status="draft")]),
        7,
        datetime(2026, 11, 19, tzinfo=timezone.utc),
    )
    assert not effective
    assert blocked["feature.claims.read"] == "definition_not_active"


def test_invalid_boolean_grant_value_is_blocked():
    effective, blocked = evaluator._load_effective_grant_rows(
        FakeDB([_grant(entitlement_value="true")]),
        7,
        datetime(2026, 11, 19, tzinfo=timezone.utc),
    )
    assert not effective
    assert blocked["feature.claims.read"] == "value_type_mismatch"


def test_snapshot_hash_mismatch_fails_closed(monkeypatch):
    monkeypatch.setattr(
        evaluator,
        "_LATEST_SNAPSHOT_SQL",
        evaluator.text("SELECT 1"),
    )

    class SnapshotDB:
        def execute(self, *_args, **_kwargs):
            return Result([{
                "snapshot_revision": 4,
                "snapshot_value": {"workspace_id": 7, "entitlements": {"x": True}},
                "snapshot_sha256": "0" * 64,
                "created_at": datetime(2026, 11, 19, tzinfo=timezone.utc),
            }])

    with pytest.raises(EntitlementIntegrityError, match="snapshot_sha256_mismatch"):
        evaluator._verify_latest_snapshot(SnapshotDB(), 7)


def test_snapshot_rebuild_does_not_create_duplicate_revision_for_same_effective_content(monkeypatch):
    from app.services.entitlements_v2 import maintenance
    import hashlib
    from app.services.entitlements_v2.contracts import canonical_json_bytes

    now = datetime(2026, 11, 19, tzinfo=timezone.utc)
    snapshot = {
        "schema_version": "ttl-entitlements-v2.2",
        "workspace_id": 7,
        "plan_version_id": None,
        "subscription_id": None,
        "effective_at": "2026-11-18T00:00:00Z",
        "entitlements": {},
        "provenance": {},
        "blocked_entitlement_keys": [],
        "blocked_entitlement_reasons": {},
    }
    digest = hashlib.sha256(canonical_json_bytes(snapshot)).hexdigest()
    class SnapshotDB:
        def __init__(self): self.inserted = False
        def execute(self, statement, params=None):
            sql = str(statement)
            if "pg_advisory_xact_lock" in sql: return Result([])
            if "FROM public.ttl_entitlement_grants_v2 g" in sql and "has_validated_resource_mapping" in sql: return Result([])
            if "FROM public.ttl_entitlement_grants_v2 g" in sql and "subscription_id" in sql: return Result([])
            if "SELECT snapshot_revision, snapshot_value, snapshot_sha256" in sql:
                return Result([{"snapshot_revision": 3, "snapshot_value": snapshot, "snapshot_sha256": digest}])
            raise AssertionError(sql)
    result = maintenance.rebuild_workspace_effective_snapshot(
        SnapshotDB(), workspace_id=7, effective_at=now
    )
    assert result["snapshot_revision"] == 3
    assert result["snapshot_created"] is False
    assert result["unchanged"] is True

