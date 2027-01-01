from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.services.entitlements_v2 import evaluator


class DummySession:
    def __init__(self):
        self.info = {}


def _install_fake_projection_sources(monkeypatch):
    calls = {"snapshot": 0, "grants": 0}

    def verify_snapshot(_db, workspace_id):
        calls["snapshot"] += 1
        return {"workspace_id": workspace_id, "revision": calls["snapshot"]}

    def load_grants(_db, workspace_id, effective_at):
        calls["grants"] += 1
        return (
            {
                "feature.example": {
                    "value": True,
                    "effective_at": effective_at,
                    "workspace_id": workspace_id,
                }
            },
            {},
        )

    monkeypatch.setattr(evaluator, "_verify_latest_snapshot", verify_snapshot)
    monkeypatch.setattr(evaluator, "_load_effective_grant_rows", load_grants)
    return calls


def test_entitlement_projection_is_not_cached_by_default(monkeypatch):
    calls = _install_fake_projection_sources(monkeypatch)
    db = DummySession()

    first = evaluator.get_effective_entitlement_projection(db, workspace_id=7)
    second = evaluator.get_effective_entitlement_projection(db, workspace_id=7)

    assert first is not second
    assert calls == {"snapshot": 2, "grants": 2}
    assert "ttl_dashboard_overview_entitlement_projection_cache" not in db.info


def test_dashboard_opt_in_reuses_one_projection_for_same_workspace_and_instant(monkeypatch):
    calls = _install_fake_projection_sources(monkeypatch)
    db = DummySession()
    instant = datetime(2027, 1, 2, 10, 0, tzinfo=timezone.utc)
    db.info["ttl_dashboard_overview_entitlement_cache_enabled"] = True
    db.info["ttl_dashboard_overview_entitlement_effective_at"] = instant

    first = evaluator.get_effective_entitlement_projection(db, workspace_id=7)
    second = evaluator.get_effective_entitlement_projection(db, workspace_id=7)

    assert first is second
    assert first["effective_at"] == instant
    assert calls == {"snapshot": 1, "grants": 1}


def test_dashboard_projection_cache_isolated_by_workspace(monkeypatch):
    calls = _install_fake_projection_sources(monkeypatch)
    db = DummySession()
    db.info["ttl_dashboard_overview_entitlement_cache_enabled"] = True

    first = evaluator.get_effective_entitlement_projection(db, workspace_id=7)
    second = evaluator.get_effective_entitlement_projection(db, workspace_id=8)
    again = evaluator.get_effective_entitlement_projection(db, workspace_id=7)

    assert first is again
    assert first is not second
    assert first["workspace_id"] == 7
    assert second["workspace_id"] == 8
    assert calls == {"snapshot": 2, "grants": 2}


def test_dashboard_projection_cache_respects_explicit_effective_instants(monkeypatch):
    calls = _install_fake_projection_sources(monkeypatch)
    db = DummySession()
    db.info["ttl_dashboard_overview_entitlement_cache_enabled"] = True
    first_instant = datetime(2027, 1, 2, 10, 0, tzinfo=timezone.utc)
    second_instant = datetime(2027, 1, 2, 10, 0, 1, tzinfo=timezone.utc)

    first = evaluator.get_effective_entitlement_projection(
        db, workspace_id=7, effective_at=first_instant
    )
    second = evaluator.get_effective_entitlement_projection(
        db, workspace_id=7, effective_at=second_instant
    )
    first_again = evaluator.get_effective_entitlement_projection(
        db, workspace_id=7, effective_at=first_instant
    )

    assert first is first_again
    assert second is not first
    assert first["effective_at"] == first_instant
    assert second["effective_at"] == second_instant
    assert calls == {"snapshot": 2, "grants": 2}


def test_dashboard_projection_cache_rejects_naive_effective_instant():
    db = DummySession()
    db.info["ttl_dashboard_overview_entitlement_cache_enabled"] = True

    with pytest.raises(ValueError, match="timezone-aware"):
        evaluator.get_effective_entitlement_projection(
            db,
            workspace_id=7,
            effective_at=datetime(2027, 1, 2, 10, 0),
        )
