from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.core.config import settings
from app.services.entitlements_v2 import claim_materialization_capacity as meter


class FakeSession:
    def __init__(self):
        self.commit_calls = 0
        self.rollback_calls = 0

    def commit(self):
        self.commit_calls += 1

    def rollback(self):
        self.rollback_calls += 1


def _enable_all(monkeypatch):
    monkeypatch.setattr(settings, "TTL_BILLING_V2_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "TTL_USAGE_METERING_V2_ENABLED", True, raising=False)


def _call(db=None):
    return meter.record_successful_claim_materialization(
        db or FakeSession(),
        workspace_id=7,
        claim_id=101,
        version_number=3,
        snapshot_revision_id="00000000-0000-4000-8000-000000000101",
        actor_user_id=29,
    )


@pytest.mark.parametrize(
    "disabled_flag",
    [
        "TTL_BILLING_V2_ENABLED",
        "TTL_ENTITLEMENTS_V2_ENABLED",
        "TTL_USAGE_METERING_V2_ENABLED",
    ],
)
def test_all_three_flags_are_required(monkeypatch, disabled_flag):
    _enable_all(monkeypatch)
    monkeypatch.setattr(settings, disabled_flag, False, raising=False)
    calls = []
    monkeypatch.setattr(meter, "require_validated_resource_mapping", lambda *a, **k: calls.append("mapping"))
    monkeypatch.setattr(meter, "reserve_quota", lambda *a, **k: calls.append("reserve"))
    result = _call()
    assert result is None
    assert calls == []


def test_success_uses_exact_mapping_and_reserves_then_commits_same_session(monkeypatch):
    _enable_all(monkeypatch)
    db = FakeSession()
    calls = []

    def mapping(session, **kwargs):
        assert session is db
        calls.append(("mapping", kwargs))

    def reserve(session, **kwargs):
        assert session is db
        calls.append(("reserve", kwargs))
        return {"usage_reservation_id": "reservation-1", "idempotent_replay": False}

    def commit(session, **kwargs):
        assert session is db
        calls.append(("commit", kwargs))
        return {"usage_event_id": "event-1", "idempotent_replay": False}

    monkeypatch.setattr(meter, "require_validated_resource_mapping", mapping)
    monkeypatch.setattr(meter, "reserve_quota", reserve)
    monkeypatch.setattr(meter, "commit_quota_reservation", commit)

    result = _call(db)
    assert [entry[0] for entry in calls] == ["mapping", "reserve", "commit"]
    assert calls[0][1] == {
        "entitlement_key": "quota.claims.monthly",
        "resource_type": "operation",
        "resource_key": "ucs_claim_snapshots.successful_materialization",
    }
    reserve_args = calls[1][1]
    assert reserve_args["workspace_id"] == 7
    assert reserve_args["quota_key"] == "quota.claims.monthly"
    assert reserve_args["requested_quantity"] == 1
    assert reserve_args["operation_key"] == "ucs.claim.materialization"
    assert reserve_args["actor_user_id"] == 29
    assert reserve_args["ttl_seconds"] == 900
    assert reserve_args["idempotency_key"].startswith("ucs-claim-materialization-v2:")
    assert len(reserve_args["idempotency_key"]) <= 200
    assert len(reserve_args["operation_reference"]) <= 200
    assert calls[2][1]["reservation_id"] == "reservation-1"
    assert calls[2][1]["committed_quantity"] == 1
    assert result == {
        "quota_key": "quota.claims.monthly",
        "usage_reservation_id": "reservation-1",
        "usage_event_id": "event-1",
        "idempotent_replay": False,
    }
    # The helper must not commit or rollback; the owning persistence boundary does that.
    assert db.commit_calls == 0
    assert db.rollback_calls == 0


def test_same_snapshot_identity_produces_stable_idempotency(monkeypatch):
    _enable_all(monkeypatch)
    first = meter._snapshot_identity(
        workspace_id=7, claim_id=101, version_number=3,
        snapshot_revision_id="00000000-0000-4000-8000-000000000101",
    )
    second = meter._snapshot_identity(
        workspace_id=7, claim_id=101, version_number=3,
        snapshot_revision_id="00000000-0000-4000-8000-000000000101",
    )
    changed = meter._snapshot_identity(
        workspace_id=7, claim_id=101, version_number=3,
        snapshot_revision_id="00000000-0000-4000-8000-000000000102",
    )
    assert first == second
    assert first[0] != changed[0]
    assert first[1] != changed[1]
    assert "registry-snapshot-abc" not in first[1]


def test_mapping_failure_fails_closed_before_reservation(monkeypatch):
    _enable_all(monkeypatch)
    reserve_calls = []
    def mapping(*args, **kwargs):
        raise RuntimeError("resource_mapping_not_exactly_validated")
    monkeypatch.setattr(meter, "require_validated_resource_mapping", mapping)
    monkeypatch.setattr(meter, "reserve_quota", lambda *a, **k: reserve_calls.append(True))
    with pytest.raises(RuntimeError, match="resource_mapping_not_exactly_validated"):
        _call()
    assert reserve_calls == []


def test_quota_reservation_failure_propagates_without_commit(monkeypatch):
    _enable_all(monkeypatch)
    monkeypatch.setattr(meter, "require_validated_resource_mapping", lambda *a, **k: None)
    monkeypatch.setattr(meter, "reserve_quota", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("quota_exceeded")))
    commit_calls = []
    monkeypatch.setattr(meter, "commit_quota_reservation", lambda *a, **k: commit_calls.append(True))
    with pytest.raises(RuntimeError, match="quota_exceeded"):
        _call()
    assert commit_calls == []


def test_missing_reservation_identity_fails_closed(monkeypatch):
    _enable_all(monkeypatch)
    monkeypatch.setattr(meter, "require_validated_resource_mapping", lambda *a, **k: None)
    monkeypatch.setattr(meter, "reserve_quota", lambda *a, **k: {"usage_reservation_id": None})
    commit_calls = []
    monkeypatch.setattr(meter, "commit_quota_reservation", lambda *a, **k: commit_calls.append(True))
    with pytest.raises(RuntimeError, match="missing_id"):
        _call()
    assert commit_calls == []


def test_commit_failure_propagates_and_helper_does_not_suppress(monkeypatch):
    _enable_all(monkeypatch)
    monkeypatch.setattr(meter, "require_validated_resource_mapping", lambda *a, **k: None)
    monkeypatch.setattr(meter, "reserve_quota", lambda *a, **k: {"usage_reservation_id": "reservation-1"})
    monkeypatch.setattr(meter, "commit_quota_reservation", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("usage_commit_failed")))
    with pytest.raises(RuntimeError, match="usage_commit_failed"):
        _call()


def test_claim_snapshot_persistence_wires_revision_and_meter_in_one_transaction():
    source_path = Path(__file__).resolve().parents[2] / "app" / "services" / "claim_operations_v2" / "claim_service.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    target = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "SQLAlchemyUCSApplicationPersistence":
            target = next((member for member in node.body if isinstance(member, ast.FunctionDef) and member.name == "save_snapshot_bundle"), None)
            break
    assert target is not None

    def call_lines(name):
        """Find direct function calls and direct ``self`` method calls.

        The persistence implementation invokes its rollback hook as
        ``self._rollback_failed_transaction()``. Treating only ast.Name calls
        as matches incorrectly reports that no rollback call exists.
        """
        lines = []
        for node in ast.walk(target):
            if not isinstance(node, ast.Call):
                continue
            function = node.func
            if isinstance(function, ast.Name) and function.id == name:
                lines.append(node.lineno)
            elif (
                isinstance(function, ast.Attribute)
                and function.attr == name
                and isinstance(function.value, ast.Name)
                and function.value.id == "self"
            ):
                lines.append(node.lineno)
        return sorted(lines)

    revision_lines = call_lines("append_snapshot_revision")
    meter_lines = call_lines("record_successful_claim_materialization")
    rollback_lines = call_lines("_rollback_failed_transaction")
    assert len(revision_lines) == 1
    assert len(meter_lines) == 1
    assert len(rollback_lines) == 1
    assert revision_lines[0] < meter_lines[0] < rollback_lines[0]
    target_source = ast.get_source_segment(source_path.read_text(encoding="utf-8"), target) or ""
    assert "ON CONFLICT" not in target_source
    assert "UCSClaimSnapshot(" not in target_source

    service_save = next(node for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.name == "ClaimOperationsService")
    save_snapshot = next(node for node in service_save.body if isinstance(node, ast.FunctionDef) and node.name == "save_snapshot")
    save_source = ast.get_source_segment(source_path.read_text(encoding="utf-8"), save_snapshot) or ""
    assert save_source.index("save_snapshot_bundle") < save_source.index("commit()") < save_source.index("self.snapshot_cache.put")


def test_invalid_snapshot_identity_is_rejected_before_mapping_or_reservation(monkeypatch):
    _enable_all(monkeypatch)
    calls = []
    monkeypatch.setattr(meter, "require_validated_resource_mapping", lambda *a, **k: calls.append("mapping"))
    monkeypatch.setattr(meter, "reserve_quota", lambda *a, **k: calls.append("reserve"))
    with pytest.raises(ValueError, match="snapshot_revision_id"):
        meter.record_successful_claim_materialization(
            FakeSession(), workspace_id=7, claim_id=101, version_number=3,
            snapshot_revision_id="",
        )
    assert calls == []



def test_missing_explicit_actor_uses_transaction_local_verified_rls_actor(monkeypatch):
    _enable_all(monkeypatch)

    class ActorSession(FakeSession):
        def execute(self, statement):
            assert "current_setting('ttl.user_id', true)" in str(statement)
            class Result:
                @staticmethod
                def scalar_one_or_none():
                    return "73"
            return Result()

    reserve_calls = []
    monkeypatch.setattr(meter, "require_validated_resource_mapping", lambda *a, **k: None)
    monkeypatch.setattr(
        meter, "reserve_quota",
        lambda db, **kwargs: reserve_calls.append(kwargs) or {
            "usage_reservation_id": "reservation-actor", "idempotent_replay": False
        },
    )
    monkeypatch.setattr(
        meter, "commit_quota_reservation",
        lambda db, **kwargs: {"usage_event_id": "event-actor", "idempotent_replay": False},
    )
    result = meter.record_successful_claim_materialization(
        ActorSession(), workspace_id=7, claim_id=101, version_number=3,
        snapshot_revision_id="00000000-0000-4000-8000-000000000101",
    )
    assert reserve_calls[0]["actor_user_id"] == 73
    assert result["usage_event_id"] == "event-actor"
