from __future__ import annotations

from typing import Any

from app.services.entitlements_v2 import membership_capacity as capacity


class _NoDb:
    """A sentinel proving disabled metering never touches the database."""


def _set_flags(monkeypatch, *, billing: bool, entitlements: bool, usage: bool) -> None:
    monkeypatch.setattr(capacity.settings, "TTL_BILLING_V2_ENABLED", billing)
    monkeypatch.setattr(capacity.settings, "TTL_ENTITLEMENTS_V2_ENABLED", entitlements)
    monkeypatch.setattr(capacity.settings, "TTL_USAGE_METERING_V2_ENABLED", usage)


def test_seat_metering_requires_all_three_rollout_flags(monkeypatch) -> None:
    _set_flags(monkeypatch, billing=True, entitlements=True, usage=True)
    assert capacity.seat_metering_enabled() is True

    _set_flags(monkeypatch, billing=True, entitlements=True, usage=False)
    assert capacity.seat_metering_enabled() is False

    _set_flags(monkeypatch, billing=False, entitlements=True, usage=True)
    assert capacity.seat_metering_enabled() is False

    _set_flags(monkeypatch, billing=True, entitlements=False, usage=True)
    assert capacity.seat_metering_enabled() is False


def test_reserve_disabled_is_a_noop(monkeypatch) -> None:
    _set_flags(monkeypatch, billing=False, entitlements=False, usage=False)

    def unexpected_call(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("reserve_quota must not run while V2 flags are disabled")

    monkeypatch.setattr(capacity, "reserve_quota", unexpected_call)
    result = capacity.reserve_active_seat(
        _NoDb(),
        workspace_id=17,
        operation_key="workspace_membership.reactivate",
        operation_reference="90:4",
        idempotency_key="workspace-membership-reactivate:90:v4",
        actor_user_id=3,
    )
    assert result is None


def test_reserve_delegates_to_canonical_usage_engine(monkeypatch) -> None:
    _set_flags(monkeypatch, billing=True, entitlements=True, usage=True)
    captured: dict[str, Any] = {}
    expected = {"usage_reservation_id": "reservation-1", "reservation_status": "reserved"}

    def fake_reserve(db, **kwargs):
        captured.update(kwargs)
        return expected

    monkeypatch.setattr(capacity, "reserve_quota", fake_reserve)
    db = object()
    result = capacity.reserve_active_seat(
        db,
        workspace_id=17,
        operation_key="workspace_invite.accept",
        operation_reference="invite-44",
        idempotency_key="workspace-invite-accept:44",
        actor_user_id=3,
    )

    assert result is expected
    assert captured == {
        "workspace_id": 17,
        "quota_key": "quota.seats",
        "requested_quantity": 1,
        "idempotency_key": "workspace-invite-accept:44",
        "operation_key": "workspace_invite.accept",
        "operation_reference": "invite-44",
        "actor_user_id": 3,
        "ttl_seconds": 900,
    }


def test_commit_delegates_to_canonical_usage_engine(monkeypatch) -> None:
    captured: dict[str, Any] = {}
    expected = {"reservation_status": "committed"}

    def fake_commit(db, **kwargs):
        captured.update(kwargs)
        return expected

    monkeypatch.setattr(capacity, "commit_quota_reservation", fake_commit)
    result = capacity.commit_active_seat(
        object(),
        workspace_id=17,
        reservation={"usage_reservation_id": "reservation-1"},
        actor_user_id=3,
    )

    assert result is expected
    assert captured == {
        "workspace_id": 17,
        "reservation_id": "reservation-1",
        "committed_quantity": 1,
        "actor_user_id": 3,
    }


def test_commit_without_reservation_is_a_noop() -> None:
    assert capacity.commit_active_seat(
        object(), workspace_id=17, reservation=None, actor_user_id=3
    ) is None
