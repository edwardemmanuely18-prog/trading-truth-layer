from __future__ import annotations

from types import SimpleNamespace

from app.api.routes import evidence_acquisition


def test_overview_keeps_process_runtime_connections_separate_from_persisted_connections(
    monkeypatch,
):
    projection = {
        "workspace_connections": [
            {
                "engine": "desktop",
                "provider": "ibkr",
                "provider_type": "Broker API",
                "registry_registered": True,
                "certified": True,
                "registry_state": "registered",
                "configured_connections": 3,
                "connected_connections": 2,
                "healthy_connections": 1,
                "synchronizing_connections": 0,
                "failed_connections": 0,
                "verified_connections": 1,
                "synchronization_count": 5,
                "successful_synchronizations": 4,
                "failed_synchronizations": 1,
                "evidence_packages": 9,
                "latest_synchronization": None,
                "latest_connection_record_updated_at": None,
            }
        ],
        "provider_definitions": [
            {
                "name": "ibkr",
                "engine": "desktop",
                "provider_type": "Broker API",
                "registry_registered": True,
                "certified": True,
                "registry_state": "registered",
            }
        ],
        "entitled_engines": {
            "desktop": True,
            "gateway": False,
            "financial": False,
        },
        "evidence_registry": {"registered_records": 9},
    }

    monkeypatch.setattr(
        evidence_acquisition,
        "_workspace_projection",
        lambda workspace_id, *, service, db: projection,
    )

    service = SimpleNamespace(
        overview=lambda: {
            "runtime": {
                "state": "running",
                "registered_engines": 2,
                "running_engines": 2,
                "active_connections": 7,
                "synchronization_jobs": 4,
            },
            "engines": {},
            "bridge": {"healthy": True},
        }
    )

    endpoint = getattr(
        evidence_acquisition.overview,
        "__wrapped__",
        evidence_acquisition.overview,
    )
    result = endpoint(workspace_id=41, service=service, db=object())

    assert result["runtime"]["active_connections"] == 7
    assert result["summary"]["connected_connections"] == 2
    assert result["providers"]["connected_connections"] == 2
    assert result["engines"]["desktop"]["connected_connections"] == 2

def test_overview_route_is_registered_once_and_targets_workspace_overview_handler():
    matching_routes = [
        route
        for route in evidence_acquisition.router.routes
        if getattr(route, "path", "").endswith("/evidence-acquisition/overview")
        and "GET" in (getattr(route, "methods", None) or set())
    ]

    assert len(matching_routes) == 1
    assert matching_routes[0].endpoint.__name__ == "overview"



def test_readonly_overview_includes_canonical_mt5_identity_without_certifying_adapter(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from app.services.evidence_acquisition.service import EvidenceAcquisitionService

    monkeypatch.setattr(
        "app.services.evidence_acquisition.service.provider_connections_service.workspace_connection_summary_readonly",
        lambda workspace_id, *, db: [],
    )
    db = SimpleNamespace(
        no_autoflush=nullcontext(),
        query=MagicMock(),
    )
    db.query.return_value.filter.return_value.one.return_value = SimpleNamespace(
        registered_records=0,
        synchronization_batches=0,
        synchronization_sessions=0,
        latest_registered_at=None,
        registered_lifecycle=0,
        verified_lifecycle=0,
        published_lifecycle=0,
    )
    runtime = SimpleNamespace(providers=SimpleNamespace(providers=lambda: []))
    service = EvidenceAcquisitionService(runtime=runtime, bridge=object())

    projection = service.overview_sources_readonly(41, db=db)
    mt5 = next(
        item for item in projection["provider_definitions"]
        if item["name"] == "MetaTrader 5"
    )

    assert mt5["engine"] == "desktop_trading"
    assert mt5["catalogue_registered"] is True
    assert mt5["registry_registered"] is False
    assert mt5["registry_state"] == "catalogue_only"
    assert mt5["certified"] is False


def _zero_evidence_db():
    from contextlib import nullcontext
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    db = SimpleNamespace(no_autoflush=nullcontext(), query=MagicMock())
    db.query.return_value.filter.return_value.one.return_value = SimpleNamespace(
        registered_records=0,
        synchronization_batches=0,
        synchronization_sessions=0,
        latest_registered_at=None,
        registered_lifecycle=0,
        verified_lifecycle=0,
        published_lifecycle=0,
    )
    return db


def test_readonly_overview_exposes_the_canonical_identity_directory_without_inventing_runtime_or_connections(monkeypatch):
    from app.services.evidence_acquisition.service import EvidenceAcquisitionService

    monkeypatch.setattr(
        "app.services.evidence_acquisition.service.provider_connections_service.workspace_connection_summary_readonly",
        lambda workspace_id, *, db: [],
    )
    runtime = SimpleNamespace(providers=SimpleNamespace(providers=lambda: []))
    service = EvidenceAcquisitionService(runtime=runtime, bridge=object())

    projection = service.overview_sources_readonly(41, db=_zero_evidence_db())
    definitions = projection["provider_definitions"]

    assert len(definitions) == 28
    counts = {
        engine: sum(item["engine"] == engine for item in definitions)
        for engine in ("desktop_trading", "gateway", "financial")
    }
    assert counts == {
        "desktop_trading": 11,
        "gateway": 10,
        "financial": 7,
    }
    assert projection["workspace_connections"] == []
    assert all(item["catalogue_registered"] for item in definitions)
    assert all(not item["registry_registered"] for item in definitions)
    assert all(not item["certified"] for item in definitions)
    assert all(item["registry_state"] == "catalogue_only" for item in definitions)

    by_id = {item["provider_id"]: item for item in definitions}
    assert by_id["mt4"]["engine_id"] == "desktop_trading"
    assert by_id["ibkr"]["engine_id"] == "gateway"
    assert by_id["ibkr"]["maturity"] == "in_progress"
    assert by_id["ibkr_desktop_legacy"]["target"] is False
    assert by_id["swift"]["maturity"] == "existing_implementation"
    assert by_id["addepar"]["maturity"] == "planned"
    assert by_id["ibkr"]["identity_kind"] == "provider"


def test_sources_endpoint_returns_unconfigured_catalogue_entries(monkeypatch):
    projection = {
        "provider_definitions": [
            {
                "name": "MetaTrader 5",
                "engine": "desktop_trading",
                "provider_type": "Trading provider",
                "catalogue_registered": True,
                "registry_registered": False,
                "certified": False,
                "registry_state": "catalogue_only",
            },
            {
                "name": "Binance",
                "engine": "gateway",
                "provider_type": "Gateway provider",
                "catalogue_registered": True,
                "registry_registered": False,
                "certified": False,
                "registry_state": "catalogue_only",
            },
        ],
        "workspace_connections": [],
    }
    monkeypatch.setattr(
        evidence_acquisition,
        "_workspace_projection",
        lambda workspace_id, *, service, db: projection,
    )

    endpoint = getattr(evidence_acquisition.sources, "__wrapped__", evidence_acquisition.sources)
    result = endpoint(workspace_id=41, service=object(), db=object())

    assert len(result) == 2
    assert {item["name"] for item in result} == {"MetaTrader 5", "Binance"}
    assert all(item["configured_connections"] == 0 for item in result)
    assert all(item["state"] == "not_configured" for item in result)
    assert all(item["catalogue_registered"] for item in result)


def test_diagnostics_reads_engine_health_shapes_without_provider_probes():
    from app.services.evidence_acquisition.acquisition_bridge import (
        AcquisitionBridge,
        AcquisitionEngineType,
    )
    from app.services.evidence_acquisition.runtime import EvidenceAcquisitionRuntime
    from app.services.evidence_acquisition.health import HealthStatus
    from app.services.evidence_acquisition.service import EvidenceAcquisitionService

    class FakeEngine:
        def __init__(self, snapshot):
            self.snapshot = snapshot
            self.health_calls = 0

        def health(self):
            self.health_calls += 1
            return self.snapshot

    desktop = FakeEngine({"healthy": True, "running": True, "providers": 11})
    financial = FakeEngine({"healthy": True, "running": True, "providers": 1})
    runtime = EvidenceAcquisitionRuntime()
    runtime.health.update("database", HealthStatus.HEALTHY)
    bridge = AcquisitionBridge()
    bridge.register_engine(AcquisitionEngineType.DESKTOP, desktop)
    bridge.register_engine(AcquisitionEngineType.FINANCIAL, financial)
    service = EvidenceAcquisitionService(runtime=runtime, bridge=bridge)

    snapshot = service.diagnostics()

    checks = {item["engine"]: item for item in snapshot["engine_checks"]}
    assert checks["desktop"]["provider_count"] == 11
    assert checks["financial"]["provider_count"] == 1
    assert checks["gateway"]["provider_count"] == 0
    assert checks["desktop"]["status"] == "healthy"
    assert checks["gateway"]["status"] == "not_registered"
    assert snapshot["health_check_counts"]["healthy"] == 1
    assert desktop.health_calls == 2  # one bridge health read and one diagnostics read
    assert financial.health_calls == 2


def test_sources_endpoint_matches_short_persisted_mt5_identity_to_catalogue_entry(monkeypatch):
    projection = {
        "provider_definitions": [
            {
                "name": "MetaTrader 5",
                "engine": "desktop_trading",
                "provider_type": "Trading provider",
                "catalogue_registered": True,
                "registry_registered": False,
                "engine_registry_registered": True,
                "certified": False,
                "registry_state": "catalogue_only",
            },
            {
                "name": "cTrader",
                "engine": "desktop_trading",
                "provider_type": "Trading provider",
                "catalogue_registered": True,
                "registry_registered": False,
                "engine_registry_registered": True,
                "certified": False,
                "registry_state": "catalogue_only",
            },
        ],
        "workspace_connections": [
            {
                "engine": "desktop_trading_engine",
                "provider": "mt5",
                "configured_connections": 1,
                "connected_connections": 1,
                "healthy_connections": 1,
                "verified_connections": 1,
                "synchronization_count": 4,
                "successful_synchronizations": 1,
                "failed_synchronizations": 3,
                "evidence_packages": 1,
            },
        ],
    }
    monkeypatch.setattr(
        evidence_acquisition,
        "_workspace_projection",
        lambda workspace_id, *, service, db: projection,
    )

    endpoint = getattr(
        evidence_acquisition.sources,
        "__wrapped__",
        evidence_acquisition.sources,
    )
    result = endpoint(workspace_id=41, service=object(), db=object())
    by_name = {item["name"]: item for item in result}

    assert by_name["MetaTrader 5"]["configured_connections"] == 1
    assert by_name["MetaTrader 5"]["connected_connections"] == 1
    assert by_name["MetaTrader 5"]["healthy_connections"] == 1
    assert by_name["MetaTrader 5"]["successful_synchronizations"] == 1
    assert by_name["MetaTrader 5"]["evidence_packages"] == 1
    assert by_name["cTrader"]["configured_connections"] == 0
    assert by_name["cTrader"]["state"] == "not_configured"


def test_diagnostics_endpoint_composes_workspace_sync_and_engine_health(monkeypatch):
    projection = {
        "provider_definitions": [
            {
                "name": "MetaTrader 4",
                "engine": "desktop_trading",
                "certified": False,
            },
            {
                "name": "cTrader",
                "engine": "desktop_trading",
                "certified": False,
            },
            {
                "name": "MetaTrader 5",
                "engine": "desktop_trading",
                "certified": False,
            },
        ],
        "workspace_connections": [
            {
                "engine": "desktop_trading",
                "provider": "mt4",
                "configured_connections": 1,
                "connected_connections": 1,
                "healthy_connections": 1,
                "verified_connections": 1,
                "synchronizing_connections": 0,
                "synchronization_count": 2,
                "successful_synchronizations": 1,
                "failed_synchronizations": 1,
                "evidence_packages": 1,
                "latest_synchronization": "2026-12-29T03:30:00Z",
            },
            {
                "engine": "desktop_trading",
                "provider": "ctrader",
                "configured_connections": 1,
                "connected_connections": 1,
                "healthy_connections": 1,
                "verified_connections": 1,
                "synchronizing_connections": 0,
                "synchronization_count": 2,
                "successful_synchronizations": 1,
                "failed_synchronizations": 1,
                "evidence_packages": 1,
                "latest_synchronization": "2026-12-29T03:40:00Z",
            },
            {
                "engine": "desktop_trading",
                "provider": "mt5",
                "configured_connections": 1,
                "connected_connections": 1,
                "healthy_connections": 1,
                "verified_connections": 1,
                "synchronizing_connections": 0,
                "synchronization_count": 2,
                "successful_synchronizations": 1,
                "failed_synchronizations": 1,
                "evidence_packages": 1,
                "latest_synchronization": "2026-12-29T03:53:00Z",
            },
        ],
    }
    monkeypatch.setattr(
        evidence_acquisition,
        "_workspace_projection",
        lambda workspace_id, *, service, db: projection,
    )

    service = SimpleNamespace(
        diagnostics=lambda: {
            "runtime_state": "running",
            "runtime_health": "healthy",
            "registered_engines": 2,
            "registered_providers": 0,
            "active_connections": 0,
            "synchronization_jobs": 0,
            "running_engines": 2,
            "failed_engines": 0,
            "certified_providers": 0,
            "runtime_version": "test",
            "started_at": None,
            "stopped_at": None,
            "last_health_check": "2026-12-29T03:53:00Z",
            "bridge": {"healthy": True},
            "engine_checks": [
                {"engine": "desktop", "registered": True, "healthy": True, "status": "healthy", "provider_count": 11},
                {"engine": "gateway", "registered": False, "healthy": False, "status": "not_registered", "provider_count": 0},
                {"engine": "financial", "registered": False, "healthy": False, "status": "not_registered", "provider_count": 0},
            ],
            "health_checks": [
                {"component": "Runtime", "status": "healthy", "checked_at": "2026-12-29T03:53:00Z"},
                {"component": "Certification", "status": "unknown", "checked_at": None},
                {"component": "Synchronization", "status": "unknown", "checked_at": None},
                {"component": "Desktop Trading Engine", "status": "unknown", "checked_at": None},
                {"component": "Financial Engine", "status": "unknown", "checked_at": None},
                {"component": "Database", "status": "healthy", "checked_at": "2026-12-29T03:53:00Z"},
            ],
            "health_check_counts": {"total": 6, "healthy": 2, "degraded": 0, "unhealthy": 0, "unknown": 4},
        }
    )

    endpoint = getattr(
        evidence_acquisition.diagnostics,
        "__wrapped__",
        evidence_acquisition.diagnostics,
    )
    result = endpoint(workspace_id=41, service=service, db=object())
    by_component = {item["component"]: item for item in result["health_checks"]}
    by_engine = {item["engine"]: item for item in result["workspace_engine_checks"]}

    assert result["workspace_id"] == 41
    assert result["workspace_summary"]["configured_connections"] == 3
    assert result["workspace_summary"]["connected_connections"] == 3
    assert result["workspace_summary"]["verified_connections"] == 3
    assert result["workspace_summary"]["successful_synchronizations"] == 3
    assert result["workspace_summary"]["failed_synchronizations"] == 3

    assert by_component["Runtime"]["status"] == "healthy"
    assert by_component["Certification"]["status"] == "not_recorded"
    assert by_component["Synchronization"]["status"] == "healthy"
    assert by_component["Synchronization"]["checked_at"] == "2026-12-29T03:53:00Z"
    assert "3 successful and 3 failed" in by_component["Synchronization"]["detail"]

    assert by_engine["desktop"]["status"] == "healthy"
    assert by_engine["desktop"]["configured_connections"] == 3
    assert by_engine["desktop"]["connected_connections"] == 3
    assert by_engine["desktop"]["verified_connections"] == 3
    assert by_engine["gateway"]["status"] == "not_configured"
    assert by_engine["financial"]["status"] == "not_configured"

    assert "Desktop Trading Engine" in by_component
    assert "Financial Engine" in by_component
    assert "Certification" in by_component
    assert "Synchronization" in by_component
    assert "Database" in by_component
    assert len(by_component) == len(result["health_checks"])

    assert result["health_check_counts"]["healthy"] == 4
    assert result["health_check_counts"]["degraded"] == 0
    assert result["health_check_counts"]["informational"] == 2
    assert result["health_check_counts"]["not_recorded"] == 1
    assert result["health_check_counts"]["unknown"] == 0


def test_diagnostics_endpoint_reports_workspace_without_connections_as_not_configured(monkeypatch):
    monkeypatch.setattr(
        evidence_acquisition,
        "_workspace_projection",
        lambda workspace_id, *, service, db: {
            "provider_definitions": [],
            "workspace_connections": [],
        },
    )
    service = SimpleNamespace(diagnostics=lambda: {
        "runtime_state": "running",
        "runtime_health": "healthy",
        "registered_engines": 2,
        "registered_providers": 0,
        "active_connections": 0,
        "synchronization_jobs": 0,
        "running_engines": 2,
        "failed_engines": 0,
        "certified_providers": 0,
        "runtime_version": "test",
        "started_at": None,
        "stopped_at": None,
        "last_health_check": None,
        "bridge": {"healthy": True},
        "engine_checks": [],
        "health_checks": [],
        "health_check_counts": {"total": 0, "healthy": 0, "degraded": 0, "unhealthy": 0, "unknown": 0},
    })

    endpoint = getattr(
        evidence_acquisition.diagnostics,
        "__wrapped__",
        evidence_acquisition.diagnostics,
    )
    result = endpoint(workspace_id=41, service=service, db=object())
    by_component = {item["component"]: item for item in result["health_checks"]}

    assert by_component["Certification"]["status"] == "not_applicable"
    assert by_component["Synchronization"]["status"] == "not_recorded"
    assert by_component["Desktop Trading Engine"]["status"] == "not_configured"
    assert by_component["Gateway Engine"]["status"] == "not_configured"
    assert by_component["Financial Engine"]["status"] == "not_configured"
    assert result["workspace_summary"]["configured_connections"] == 0
