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
        "gateway",
        "financial",
    ]


def test_provider_connection_overview_and_engine_routes_do_not_hide_granted_engines_without_adapters():
    from pathlib import Path

    routes_source = (
        Path(__file__).resolve().parents[2]
        / "app/api/routes/provider_connections.py"
    ).read_text(encoding="utf-8")
    overview_source = routes_source[
        routes_source.index("def overview("):routes_source.index("# Engines")
    ]
    engines_source = routes_source[
        routes_source.index("def engines("):routes_source.index("# Connections")
    ]

    assert "is_acquisition_engine_entitled(" in overview_source
    assert "is_acquisition_engine_entitled(" in engines_source
    assert "if not providers:" not in overview_source
    assert "if not provider_codes:" not in engines_source
    # Operational actions must continue to enforce the strict adapter gate.
    assert "ensure_acquisition_adapter_access(" in routes_source


def test_provider_connection_cards_report_adapter_readiness_and_gate_create_actions():
    from pathlib import Path

    frontend_root = Path(__file__).resolve().parents[3] / "frontend/src"
    page_source = (
        frontend_root
        / "app/workspace/[workspaceId]/provider-connections/page.tsx"
    ).read_text(encoding="utf-8")
    api_source = (frontend_root / "lib/api.ts").read_text(encoding="utf-8")

    assert 'adapterValidation={overview?.engines?.desktop?.operational_ready === false ? "NOT VALIDATED" : "VALIDATED"}' in page_source
    assert 'status={overview?.engines?.desktop?.operational_status === "pending" ? "VALIDATION PENDING" : "READY"}' in page_source
    assert 'overview?.engines?.desktop && (overview.engines.desktop.operational_ready ?? true) ? (' in page_source
    assert 'overview?.engines?.gateway && (overview.engines.gateway.operational_ready ?? true) ? (' in page_source
    assert 'status === "RESERVED"' in page_source
    assert 'bg-amber-100 text-amber-800' in page_source
    assert 'operational_ready?: boolean;' in api_source
    assert 'operational_status?: "ready" | "pending" | "reserved";' in api_source



def test_engine_visibility_fails_closed_when_entitlement_projection_is_unavailable(monkeypatch):
    from app.services.entitlements_v2.contracts import EntitlementIntegrityError

    monkeypatch.setattr(acquisition_entitlement, "entitlements_v2_enabled", lambda: True)

    def _raise(*_args, **_kwargs):
        raise EntitlementIntegrityError("snapshot_sha256_mismatch")

    monkeypatch.setattr(
        "app.services.entitlements_v2.evaluator.evaluate_feature_entitlement",
        _raise,
    )

    assert not acquisition_entitlement.is_acquisition_engine_entitled(
        object(),
        workspace_id=41,
        engine_key="desktop_trading_engine",
    )



def test_configured_provider_type_counts_are_derived_from_persisted_connections():
    rows = [
        {"provider": "MetaTrader 4"},
        {"provider": "MetaTrader 4"},
        {"provider": "MetaTrader 5"},
        {"provider": "cTrader"},
        {"provider": "interactive_brokers"},
        {"provider": "Interactive Brokers"},
        {"provider": "Binance"},
        {"provider": "Kraken"},
    ]

    assert provider_routes._configured_provider_type_count(rows) == 6


def test_provider_connection_projection_separates_configured_types_from_validated_adapters():
    from pathlib import Path

    routes_source = (
        Path(__file__).resolve().parents[2]
        / "app/api/routes/provider_connections.py"
    ).read_text(encoding="utf-8")
    page_source = (
        Path(__file__).resolve().parents[3]
        / "frontend/src/app/workspace/[workspaceId]/provider-connections/page.tsx"
    ).read_text(encoding="utf-8")

    assert '"configured_provider_types": _configured_provider_type_count(rows)' in routes_source
    assert 'summary["configured_provider_types"] = _configured_provider_type_count(visible_connections)' in routes_source
    assert '"supported_providers": len(providers)' in routes_source
    assert 'label="Configured Provider Types"' in page_source
    assert 'label="Validated Operational Adapters"' in page_source
    assert 'title="Configured Provider Types"' in page_source
    assert 'overview?.summary.supported_providers ??' in page_source
    assert 'overview?.engines?.desktop?.supported_providers ??' in page_source
    assert 'overview?.engines?.gateway?.supported_providers ??' in page_source



def test_connection_detail_read_access_does_not_require_operational_adapter(monkeypatch):
    connection = {
        "id": "mt4-1",
        "workspace_id": 41,
        "engine": "desktop_trading_engine",
        "provider": "MetaTrader 4",
    }

    class _Service:
        def get_connection(self, *, workspace_id, connection_id):
            assert workspace_id == 41
            assert connection_id == "mt4-1"
            return connection

    monkeypatch.setattr(provider_routes, "entitlements_v2_enabled", lambda: True)
    monkeypatch.setattr(
        provider_routes,
        "is_acquisition_engine_entitled",
        lambda _db, *, workspace_id, engine_key: (
            workspace_id == 41 and engine_key == "desktop_trading"
        ),
    )

    result = provider_routes._ensure_connection_read_access(
        object(),
        41,
        _Service(),
        "mt4-1",
    )

    assert result == connection



def test_evidence_package_count_is_aggregated_from_safe_connection_projection():
    rows = [
        {"id": "mt4-1", "evidence_packages": 12},
        {"id": "mt5-1", "evidence_packages": 8},
        {"id": "ibkr-1", "evidence_packages": 19},
        {"id": "kraken-1", "evidence_packages": None},
        {"id": "bad-1", "evidence_packages": "invalid"},
        {"id": "bool-1", "evidence_packages": True},
    ]

    assert provider_routes._connection_evidence_package_count(rows) == 39


def test_readonly_connection_projection_selects_only_evidence_package_counter():
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[2]
        / "app/services/provider_connections/persistence/database.py"
    ).read_text(encoding="utf-8")
    method_source = source[
        source.index("def workspace_connections_readonly("):
        source.index("def workspace_connections(", source.index("def workspace_connections_readonly("))
    ]

    assert 'ProviderConnectionModel.statistics["evidence_packages"].as_integer()' in method_source
    assert '"evidence_packages": int(row.evidence_packages or 0)' in method_source
    assert 'ProviderConnectionModel.configuration.label' not in method_source
