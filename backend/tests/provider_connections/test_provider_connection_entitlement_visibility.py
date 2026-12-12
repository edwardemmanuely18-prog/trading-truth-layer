from __future__ import annotations

from types import SimpleNamespace

from app.api import acquisition_entitlement
from app.api.routes import provider_connections as provider_routes


def test_engine_visibility_checks_effective_engine_grant_without_adapter_readiness(monkeypatch):
    calls = []

    monkeypatch.setattr(acquisition_entitlement, "entitlements_v2_enabled", lambda: True)

    def _evaluate(db, *, workspace_id, entitlement_key):
        calls.append((db, workspace_id, entitlement_key))
        return SimpleNamespace(allowed=True)

    monkeypatch.setattr(
        "app.services.entitlements_v2.evaluator.evaluate_feature_entitlement",
        _evaluate,
    )

    marker_db = object()
    assert acquisition_entitlement.is_acquisition_engine_entitled(
        marker_db,
        workspace_id=41,
        engine_key="desktop_trading_engine",
    )
    assert calls == [
        (
            marker_db,
            41,
            "feature.evidence.acquisition.engine.desktop_trading",
        )
    ]


def test_engine_visibility_fails_closed_without_an_effective_engine_grant(monkeypatch):
    monkeypatch.setattr(acquisition_entitlement, "entitlements_v2_enabled", lambda: True)
    monkeypatch.setattr(
        "app.services.entitlements_v2.evaluator.evaluate_feature_entitlement",
        lambda *_args, **_kwargs: SimpleNamespace(allowed=False),
    )

    assert not acquisition_entitlement.is_acquisition_engine_entitled(
        object(),
        workspace_id=41,
        engine_key="gateway_trading_engine",
    )
    assert not acquisition_entitlement.is_acquisition_engine_entitled(
        object(),
        workspace_id=41,
        engine_key="unknown_engine",
    )


def test_persisted_connections_remain_visible_when_operational_adapters_are_unavailable(monkeypatch):
    rows = [
        {"id": "mt4-1", "engine": "desktop_trading_engine", "provider": "MetaTrader 4"},
        {"id": "mt5-1", "engine": "desktop_trading_engine", "provider": "MetaTrader 5"},
        {"id": "ibkr-1", "engine": "gateway_trading_engine", "provider": "interactive_brokers"},
        {"id": "financial-1", "engine": "financial_engine", "provider": "swift"},
    ]

    class _Service:
        def workspace_connections_readonly(self, workspace_id, *, db):
            assert workspace_id == 41
            return rows

    monkeypatch.setattr(provider_routes, "entitlements_v2_enabled", lambda: True)
    checked_engines = []

    def _engine_entitled(_db, *, workspace_id, engine_key):
        assert workspace_id == 41
        checked_engines.append(engine_key)
        return engine_key in {"desktop_trading", "gateway"}

    monkeypatch.setattr(
        provider_routes,
        "is_acquisition_engine_entitled",
        _engine_entitled,
    )

    visible = provider_routes._filtered_connections(
        _Service(),
        object(),
        41,
    )

    assert [row["id"] for row in visible] == ["mt4-1", "mt5-1", "ibkr-1"]
    assert checked_engines == [
        "desktop_trading",
        "desktop_trading",
        "gateway",
        "financial",
    ]


def test_provider_connection_overview_and_engine_routes_do_not_hide_granted_engines_without_adapters():
    routes_source = (__import__("pathlib").Path(__file__).resolve().parents[2] / "app/api/routes/provider_connections.py").read_text(encoding="utf-8")

    assert "if not is_acquisition_engine_entitled(" in routes_source
    assert "if not providers:" not in routes_source
    assert "if not provider_codes:" not in routes_source
    # Operational actions must continue to enforce the strict adapter gate.
    assert "ensure_acquisition_adapter_access(" in routes_source
