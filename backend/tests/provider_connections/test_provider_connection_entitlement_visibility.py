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
    assert len(checked_engines) == 3
    assert set(checked_engines) == {
        "desktop_trading",
        "gateway",
        "financial",
    }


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

    filtered_source = routes_source[
        routes_source.index("def _filtered_connections("):routes_source.index("# Request Models")
    ]

    assert "is_acquisition_engine_entitled(" in filtered_source
    assert "is_acquisition_engine_entitled(" in engines_source
    assert "available_acquisition_providers(" not in overview_source
    assert "available_acquisition_providers(" not in engines_source
    assert "service.overview(workspace_id, connections=visible_connections)" in overview_source
    # Operational actions must continue to enforce the strict adapter gate.
    assert "ensure_acquisition_adapter_access(" in routes_source


def test_provider_connections_page_preserves_canonical_localhost_presentation():
    from pathlib import Path

    page_source = (
        Path(__file__).resolve().parents[3]
        / "frontend/src/components/provider-connections/ProviderConnectionsOverviewClient.tsx"
    ).read_text(encoding="utf-8")
    engine_source = (
        Path(__file__).resolve().parents[3]
        / "frontend/src/components/provider-connections/ProviderConnectionsEngineClient.tsx"
    ).read_text(encoding="utf-8")
    route_source = (
        Path(__file__).resolve().parents[2]
        / "app/api/routes/provider_connections.py"
    ).read_text(encoding="utf-8")
    api_source = (Path(__file__).resolve().parents[3] / "frontend/src/lib/api.ts").read_text(encoding="utf-8")

    # The overview uses registry-backed counts and exposes each canonical engine.
    assert 'label="Provider identities"' in page_source
    assert "acquisition?.provider_definitions" in page_source
    assert 'title="Desktop Trading Engine"' in page_source or '"desktop"' in page_source
    assert '"/provider-connections/" + engine.route' in page_source
    assert '"/provider-connections/reporting"' in page_source
    # The engine workspaces retain provider catalogue, live connection state and actions.
    assert "Registered provider catalogue" in engine_source
    assert "Configured connections" in engine_source
    assert 'handleAction(connection, "verify")' in engine_source
    assert 'handleAction(connection, "synchronize")' in engine_source
    assert 'handleAction(connection, "delete")' in engine_source
    # Keep protected operational routes adapter-gated.
    assert "ensure_acquisition_adapter_access(" in route_source
    assert "engines: {" in api_source
    evidence_api = api_source[
        api_source.index("export interface EvidenceAcquisitionOverview"):
        api_source.index("export interface ProviderConnectionsOverview")
    ]
    assert "gateway?: {" not in evidence_api
    assert "desktop?: {" not in evidence_api
    assert "financial?: {" not in evidence_api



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


def test_provider_connections_overview_preserves_runtime_summary_semantics():
    from pathlib import Path

    routes_source = (
        Path(__file__).resolve().parents[2]
        / "app/api/routes/provider_connections.py"
    ).read_text(encoding="utf-8")
    overview_source = routes_source[
        routes_source.index("def overview("):routes_source.index("# Engines")
    ]
    page_source = (
        Path(__file__).resolve().parents[3]
        / "frontend/src/components/provider-connections/ProviderConnectionsOverviewClient.tsx"
    ).read_text(encoding="utf-8")

    assert 'overview = service.overview(workspace_id, connections=visible_connections)' not in overview_source
    assert 'return service.overview(workspace_id, connections=visible_connections)' in overview_source
    assert 'available_acquisition_providers(' not in overview_source
    assert 'summary["supported_providers"] = sum(' not in overview_source
    assert 'summary["evidence_packages"] = _connection_evidence_package_count(' not in overview_source
    assert 'summary["configured_provider_types"] =' not in overview_source
    assert 'overview?.summary.supported_providers' in page_source
    assert 'overview?.summary.last_successful_sync' in page_source



def test_connection_detail_read_access_does_not_require_operational_adapter(monkeypatch):
    connection = {
        "id": "mt4-1",
        "workspace_id": 41,
        "engine": "desktop_trading_engine",
        "provider": "MetaTrader 4",
    }

    class _Service:
        def get_connection(self, *, workspace_id, connection_id, db=None):
            assert workspace_id == 41
            assert connection_id == "mt4-1"
            assert db is not None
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


def test_readonly_connection_projection_selects_only_required_display_statistics():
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


def test_overview_aggregates_latest_successful_sync_and_ignores_failed_or_invalid_rows(monkeypatch):
    from app.services.provider_connections.service import ProviderConnectionsService

    service = object.__new__(ProviderConnectionsService)
    monkeypatch.setattr(
        service,
        "_desktop_runtime",
        lambda: SimpleNamespace(
            statistics={"providers": 6},
            initialized=True,
            running=True,
            healthy=True,
        ),
    )
    rows = [
        {
            "id": "desktop-older",
            "engine": "desktop_trading_engine",
            "provider": "MetaTrader 4",
            "successful_synchronizations": 2,
            "last_synchronization": "2026-11-20T10:00:00",
        },
        {
            "id": "gateway-latest",
            "engine": "gateway_trading_engine",
            "provider": "interactive_brokers",
            "successful_synchronizations": 3,
            "last_synchronization": "2026-11-24T09:19:55.976661",
        },
        {
            "id": "failed-newer",
            "engine": "gateway_trading_engine",
            "provider": "kraken",
            "successful_synchronizations": 0,
            "last_synchronization": "2026-12-12T05:00:00",
        },
        {
            "id": "invalid-timestamp",
            "engine": "desktop_trading_engine",
            "provider": "MetaTrader 5",
            "successful_synchronizations": 1,
            "last_synchronization": "not-a-timestamp",
        },
    ]

    overview = service.overview(41, connections=rows)

    assert overview.summary["last_successful_sync"] == "2026-11-24T09:19:55.976661"


def test_provider_connections_page_reads_last_sync_from_overview_without_detail_fanout():
    from pathlib import Path

    page_source = (
        Path(__file__).resolve().parents[3]
        / "frontend/src/components/provider-connections/ProviderConnectionsOverviewClient.tsx"
    ).read_text(encoding="utf-8")

    assert "getProviderConnectionsOverview(workspaceId)" in page_source
    assert "overview?.summary.last_successful_sync" in page_source
    assert "getProviderConnection(" not in page_source
    assert "Promise.all(" in page_source


def test_readonly_connection_projection_includes_sync_summary_without_loading_configuration():
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[2]
        / "app/services/provider_connections/persistence/database.py"
    ).read_text(encoding="utf-8")
    method_start = source.index("def workspace_connections_readonly(")
    method_end = source.index("def workspace_connections(", method_start)
    method_source = source[method_start:method_end]

    assert 'ProviderConnectionModel.statistics["successful_synchronizations"].as_integer()' in method_source
    assert 'ProviderConnectionModel.statistics["last_synchronization"].as_string()' in method_source
    assert '"successful_synchronizations": int(row.successful_synchronizations or 0)' in method_source
    assert '"last_synchronization": row.last_synchronization' in method_source
    assert "ProviderConnectionModel.configuration.label" not in method_source



def test_connection_lifecycle_uses_engine_entitlement_before_adapter_certification():
    import ast
    from pathlib import Path

    source_path = (
        Path(__file__).resolve().parents[2]
        / "app/api/routes/provider_connections.py"
    )
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }

    engine_entitlement_routes = {
        "test_desktop_connection",
        "create_desktop_connection",
        "verify_provider_connection",
        "start_ctrader_oauth_authorization",
        "complete_ctrader_oauth_authorization",
        "list_ctrader_oauth_accounts",
        "select_ctrader_oauth_account",
    }
    for name in engine_entitlement_routes:
        rendered = ast.unparse(functions[name])
        assert (
            "ensure_acquisition_engine_entitlement(" in rendered
            or "_ensure_connection_engine_entitlement(" in rendered
        ), name
        assert "ensure_acquisition_adapter_access(" not in rendered, name

    # Provider verification must authorize the engine before any optional
    # credential mutation, so an unentitled request cannot alter token state.
    verify_calls = sorted(
        [
            (node.lineno, ast.unparse(node.func))
            for node in ast.walk(functions["verify_provider_connection"])
            if isinstance(node, ast.Call)
        ],
        key=lambda item: item[0],
    )
    entitlement_line = next(
        line for line, call in verify_calls
        if call == "_ensure_connection_engine_entitlement"
    )
    token_write_line = next(
        line for line, call in verify_calls
        if call == "service.set_ctrader_oauth_tokens"
    )
    assert entitlement_line < token_write_line


def test_synchronization_keeps_strict_validated_adapter_gate():
    import ast
    from pathlib import Path

    source_path = (
        Path(__file__).resolve().parents[2]
        / "app/api/routes/provider_connections.py"
    )
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }

    strict_helper = ast.unparse(functions["_ensure_connection_engine"])
    assert "ensure_acquisition_adapter_access(" in strict_helper

    synchronization = ast.unparse(functions["synchronize_connection"])
    assert "_ensure_connection_engine(" in synchronization
    assert "ensure_acquisition_engine_entitlement(" not in synchronization


def test_reserved_financial_test_and_create_routes_keep_strict_gate():
    import ast
    from pathlib import Path

    source_path = (
        Path(__file__).resolve().parents[2]
        / "app/api/routes/provider_connections.py"
    )
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }

    for name in ("test_financial_connection", "create_financial_connection"):
        rendered = ast.unparse(functions[name])
        assert "ensure_acquisition_adapter_access(" in rendered, name
        assert "ensure_acquisition_engine_entitlement(" not in rendered, name


def test_gateway_test_create_and_verify_require_engine_entitlement_before_certification():
    import ast
    from pathlib import Path

    source_path = (
        Path(__file__).resolve().parents[2]
        / "app/api/routes/provider_connections.py"
    )
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }

    for name in ("test_gateway_connection", "create_gateway_connection"):
        rendered = ast.unparse(functions[name])
        assert "ensure_acquisition_engine_entitlement(" in rendered, name
        assert "ensure_acquisition_adapter_access(" not in rendered, name

    verify = ast.unparse(functions["verify_provider_connection"])
    assert "_ensure_connection_engine_entitlement(" in verify
    assert "_ensure_connection_engine(" in verify  # reserved Financial path remains strict


def test_gateway_synchronization_retains_strict_adapter_certification_gate():
    import ast
    from pathlib import Path

    source_path = (
        Path(__file__).resolve().parents[2]
        / "app/api/routes/provider_connections.py"
    )
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }

    synchronize = ast.unparse(functions["synchronize_connection"])
    assert "_ensure_connection_engine(" in synchronize
    assert "ensure_acquisition_engine_entitlement(" not in synchronize


def test_gateway_connectivity_test_does_not_synchronize_or_validate_evidence():
    import ast
    from pathlib import Path

    source_path = (
        Path(__file__).resolve().parents[2]
        / "app/services/provider_connections/service.py"
    )
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    service_class = next(
        node for node in tree.body
        if isinstance(node, ast.ClassDef)
        and node.name == "ProviderConnectionsService"
    )
    functions = {
        node.name: node
        for node in service_class.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }

    test_source = ast.unparse(functions["test_gateway_connection"])
    verify_source = ast.unparse(functions["verify_gateway_connection"])
    create_source = ast.unparse(functions["create_gateway_connection"])

    assert "connector.connect()" in test_source
    assert "connector.synchronize()" not in test_source
    assert "connector.validator.validate(" not in test_source

    assert "_load_connection(" in verify_source
    assert "_gateway_connection_state(" in verify_source
    assert ".synchronize(" not in verify_source
    assert "evidence_acquired" in verify_source and "False" in verify_source
    assert "synchronization_performed" in verify_source and "False" in verify_source

    assert "gateway_provider.connect()" in create_source
    assert "connector.synchronize()" not in create_source


def test_gateway_sync_readiness_helper_remains_adapter_strict():
    import ast
    from pathlib import Path

    source_path = (
        Path(__file__).resolve().parents[2]
        / "app/api/routes/provider_connections.py"
    )
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }

    rendered = ast.unparse(functions["_ensure_connection_engine"])
    assert "ensure_acquisition_adapter_access(" in rendered
    assert "ensure_acquisition_engine_entitlement(" not in rendered



def test_verification_maps_missing_provider_runtimes_to_structured_503():
    from pathlib import Path

    route_path = (
        Path(__file__).resolve().parents[2]
        / "app/api/routes/provider_connections.py"
    )
    source = route_path.read_text(encoding="utf-8")
    verify_source = source[
        source.index("def verify_provider_connection("):
        source.index("# Multi-tenant cTrader OAuth authorization")
    ]

    assert "except ProviderDependencyUnavailable as exc:" in verify_source
    assert "detail=exc.as_detail()" in verify_source
    assert '"code": "ctrader_sdk_unavailable"' in verify_source
    assert '"code": "mt5_desktop_runtime_unavailable"' in verify_source




def test_mt4_sync_resolves_exact_certified_native_adapter(monkeypatch):
    captured = {}

    class _Service:
        def get_connection(self, *, workspace_id, connection_id, db):
            assert workspace_id == 2
            assert connection_id == "2:MetaTrader 4:MT4 Demo P"
            assert db is marker_db
            return {
                "provider": "MetaTrader 4",
                "engine": "desktop_trading_engine",
            }

    marker_db = object()

    def _ensure(db, *, workspace_id, engine_key, provider_code=None, adapter_key=None):
        captured.update(
            db=db,
            workspace_id=workspace_id,
            engine_key=engine_key,
            provider_code=provider_code,
            adapter_key=adapter_key,
        )
        return {
            "engine_key": engine_key,
            "provider_code": "mt4",
            "adapter_key": adapter_key,
        }

    monkeypatch.setattr(provider_routes, "ensure_acquisition_adapter_access", _ensure)

    result = provider_routes._ensure_connection_engine(
        marker_db,
        2,
        _Service(),
        "2:MetaTrader 4:MT4 Demo P",
    )

    assert result["provider"] == "MetaTrader 4"
    assert captured == {
        "db": marker_db,
        "workspace_id": 2,
        "engine_key": "desktop_trading",
        "provider_code": "MetaTrader 4",
        "adapter_key": "mt4_adapter",
    }


def test_non_mt4_desktop_sync_keeps_provider_specific_adapter_resolution(monkeypatch):
    captured = {}

    class _Service:
        def get_connection(self, *, workspace_id, connection_id, db):
            assert workspace_id == 2
            return {"provider": "cTrader", "engine": "desktop_trading_engine"}

    def _ensure(db, **kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(provider_routes, "ensure_acquisition_adapter_access", _ensure)

    provider_routes._ensure_connection_engine(
        object(),
        2,
        _Service(),
        "2:MetaTrader 4:cTrader Demo",
    )

    assert captured["engine_key"] == "desktop_trading"
    assert captured["provider_code"] == "cTrader"
    assert captured["adapter_key"] is None
