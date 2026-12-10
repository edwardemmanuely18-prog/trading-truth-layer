from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.entitlements_v2 import usage
from app.services.entitlements_v2.contracts import UsageReservationError


RESERVATION_ID = "00000000-0000-0000-0000-000000000241"
EVENT_ID = "00000000-0000-0000-0000-000000000242"


def _committed_reservation():
    return {
        "usage_reservation_id": RESERVATION_ID,
        "reservation_status": "committed",
        "requested_quantity": Decimal("3"),
        "committed_quantity": Decimal("1"),
        "committed_event_id": EVENT_ID,
    }


def _prepare(monkeypatch):
    monkeypatch.setattr(
        usage,
        "_load_reservation_for_update",
        lambda *_args, **_kwargs: _committed_reservation(),
    )


def test_commit_replay_with_same_explicit_quantity_is_idempotent(monkeypatch):
    _prepare(monkeypatch)

    result = usage.commit_quota_reservation(
        object(),
        workspace_id=41,
        reservation_id=RESERVATION_ID,
        committed_quantity=Decimal("1"),
    )

    assert result == {
        "usage_reservation_id": RESERVATION_ID,
        "reservation_status": "committed",
        "usage_event_id": EVENT_ID,
        "idempotent_replay": True,
    }


def test_commit_replay_with_different_quantity_is_a_conflict(monkeypatch):
    _prepare(monkeypatch)

    with pytest.raises(UsageReservationError, match="reservation_commit_replay_conflict"):
        usage.commit_quota_reservation(
            object(),
            workspace_id=41,
            reservation_id=RESERVATION_ID,
            committed_quantity=Decimal("2"),
        )


def test_commit_replay_without_explicit_quantity_reuses_stored_settlement(monkeypatch):
    _prepare(monkeypatch)

    result = usage.commit_quota_reservation(
        object(),
        workspace_id=41,
        reservation_id=RESERVATION_ID,
    )

    assert result["idempotent_replay"] is True
    assert result["usage_event_id"] == EVENT_ID


def test_commit_replay_with_zero_quantity_is_not_accepted(monkeypatch):
    _prepare(monkeypatch)

    with pytest.raises(UsageReservationError, match="reservation_commit_replay_conflict"):
        usage.commit_quota_reservation(
            object(),
            workspace_id=41,
            reservation_id=RESERVATION_ID,
            committed_quantity=Decimal("0"),
        )
