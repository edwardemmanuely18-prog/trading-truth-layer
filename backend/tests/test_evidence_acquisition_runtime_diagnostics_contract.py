from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.api.routes import evidence_acquisition
from app.services.evidence_acquisition.acquisition_bridge import BridgeHealth, BridgeStatistics
from app.services.evidence_acquisition.certification_engine.models import (
    CertificationLevel,
    CertificationResult,
    CertificationStatistics,
    CertificationStatus,
    CertificationSummary,
    SimulationMode,
)
from app.services.evidence_acquisition.health import HealthCheck, HealthStatus
from app.services.evidence_acquisition.provider_registry import ProviderRecord, ProviderStatistics, ProviderState
from app.services.evidence_acquisition.runtime import RuntimeStatistics
from app.services.evidence_acquisition.service import EvidenceAcquisitionService


def _certification_result(*, provider: str, engine: str, status: CertificationStatus):
    now = datetime.now(timezone.utc)
    return CertificationResult(
        provider=provider,
        engine=engine,
        level=CertificationLevel.SIMULATION,
        mode=SimulationMode.SIMULATION,
        status=status,
        started_at=now,
        completed_at=now,
        summary=CertificationSummary(
            total_checks=8,
            passed_checks=7 if status == CertificationStatus.PASSED else 5,
            failed_checks=0 if status == CertificationStatus.PASSED else 2,
            warning_checks=1,
            total_duration_ms=125.5,
        ),
    )


def _service(*, providers=None, certification_results=None, health_checks=None):
    provider_records = providers or []
    cert_results = certification_results or []
    checks = health_checks or []

    class ProviderRegistry:
        def providers(self):
            return provider_records

        def statistics(self):
            return ProviderStatistics(
                total=len(provider_records),
                certified=sum(bool(item.certified) for item in provider_records),
                active=sum(bool(item.active) for item in provider_records),
                synchronizing=sum(item.state == ProviderState.SYNCHRONIZING for item in provider_records),
                failed=sum(item.state == ProviderState.FAILED for item in provider_records),
            )

    class CertificationRegistry:
        def all(self):
            return cert_results

        def statistics(self):
            return CertificationStatistics(
                providers=len(cert_results),
                passed=sum(item.status == CertificationStatus.PASSED for item in cert_results),
                failed=sum(item.status == CertificationStatus.FAILED for item in cert_results),
                warnings=sum(item.status == CertificationStatus.WARNING for item in cert_results),
                pending=sum(item.status == CertificationStatus.PENDING for item in cert_results),
                running=sum(item.status == CertificationStatus.RUNNING for item in cert_results),
            )

    certification_engine = SimpleNamespace(registry=CertificationRegistry()) if cert_results else None
    runtime = SimpleNamespace(
        information=SimpleNamespace(
            state="running",
            version="2.4.0",
            started_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
            last_health_check=datetime(2026, 12, 20, 1, tzinfo=timezone.utc),
            last_certification=None,
        ),
        statistics=RuntimeStatistics(
            registered_engines=3,
            running_engines=2,
            failed_engines=1,
            synchronization_jobs=4,
            active_connections=6,
        ),
        providers=ProviderRegistry(),
        health=SimpleNamespace(checks=lambda: checks),
        certification_engine=certification_engine,
    )
    bridge = SimpleNamespace(
        statistics=lambda: BridgeStatistics(
            registered_engines=2,
            desktop_registered=True,
            financial_registered=True,
            gateway_registered=False,
            reporting_registered=False,
        ),
        health=lambda: BridgeHealth(
            healthy=True,
            desktop=True,
            financial=True,
            gateway=False,
            reporting=False,
        ),
    )
    return EvidenceAcquisitionService(runtime=runtime, bridge=bridge)


def test_diagnostics_is_read_only_and_reports_observed_health_without_hiding_unknown_components():
    service = _service(
        providers=[
            ProviderRecord(
                name="MT5",
                engine="desktop_trading",
                provider=object(),
                state=ProviderState.ACTIVE,
                certified=True,
                active=True,
                connected=True,
                metadata={"api_key": "must-not-leak"},
            )
        ],
        certification_results=[
            _certification_result(
                provider="MT5",
                engine="desktop_trading",
                status=CertificationStatus.PASSED,
            )
        ],
        health_checks=[
            HealthCheck(component="runtime", status=HealthStatus.HEALTHY),
            HealthCheck(component="optional-bridge", status=HealthStatus.UNKNOWN),
        ],
    )

    service.runtime.information.started_at = datetime(2026, 12, 20, 9, 30, 0)
    service.runtime.information.last_health_check = datetime(
        2026, 12, 20, 12, 30, 0,
        tzinfo=timezone(timedelta(hours=3)),
    )
    result = service.diagnostics()

    assert result["started_at"] == "2026-12-20T09:30:00+00:00"
    assert result["last_health_check"] == "2026-12-20T09:30:00+00:00"
    assert result["scope"] == "runtime_process"
    assert result["runtime_state"] == "running"
    assert result["runtime_health"] == "healthy"
    assert result["registered_engines"] == 3
    assert result["running_engines"] == 2
    assert result["failed_engines"] == 1
    assert result["registered_providers"] == 1
    assert result["certified_providers"] == 1
    assert result["active_providers"] == 1
    assert result["active_connections"] == 6
    assert result["synchronization_jobs"] == 4
    assert result["bridge"]["statistics"]["desktop_registered"] is True
    assert result["bridge"]["health"]["healthy"] is True
    assert [item["status"] for item in result["health_checks"]] == ["healthy", "unknown"]
    assert result["certification_engine"]["attached"] is True
    assert result["certification_engine"]["results_recorded"] == 1
    assert "must-not-leak" not in repr(result)
    assert "metadata" not in repr(result)


def test_diagnostics_health_precedence_is_unhealthy_then_degraded_then_healthy():
    unhealthy = _service(
        health_checks=[
            HealthCheck(component="runtime", status=HealthStatus.HEALTHY),
            HealthCheck(component="provider", status=HealthStatus.UNHEALTHY),
        ],
    ).diagnostics()
    degraded = _service(
        health_checks=[
            HealthCheck(component="runtime", status=HealthStatus.HEALTHY),
            HealthCheck(component="optional", status=HealthStatus.UNKNOWN),
            HealthCheck(component="provider", status=HealthStatus.DEGRADED),
        ],
    ).diagnostics()
    healthy_with_unknown_optional = _service(
        health_checks=[
            HealthCheck(component="runtime", status=HealthStatus.HEALTHY),
            HealthCheck(component="optional", status=HealthStatus.UNKNOWN),
        ],
    ).diagnostics()

    assert unhealthy["runtime_health"] == "unhealthy"
    assert degraded["runtime_health"] == "degraded"
    assert healthy_with_unknown_optional["runtime_health"] == "healthy"


def test_diagnostics_reports_unknown_when_no_health_checks_are_registered():
    result = _service().diagnostics()
    assert result["runtime_health"] == "unknown"
    assert result["health_checks"] == []
    assert result["certification_engine"]["attached"] is False
    assert result["certification_engine"]["summary"] is None


def test_adapter_registry_matches_certification_by_provider_and_engine_and_redacts_metadata():
    providers = [
        ProviderRecord(
            name="MT5",
            engine="desktop_trading",
            provider=object(),
            state=ProviderState.ACTIVE,
            certified=True,
            active=True,
            connected=True,
            metadata={"password": "secret-value"},
        ),
        ProviderRecord(
            name="MT5",
            engine="gateway",
            provider=object(),
            state=ProviderState.REGISTERED,
            certified=False,
            active=False,
            connected=False,
        ),
    ]
    results = [
        _certification_result(
            provider="MT5",
            engine="desktop_trading_engine",
            status=CertificationStatus.PASSED,
        )
    ]

    result = _service(providers=providers, certification_results=results).adapter_registry()

    assert result["scope"] == "runtime_process"
    assert len(result["providers"]) == 2
    desktop = next(item for item in result["providers"] if item["engine"] == "desktop_trading")
    gateway = next(item for item in result["providers"] if item["engine"] == "gateway")
    assert desktop["runtime_certified_flag"] is True
    assert desktop["certification_result"]["status"] == "passed"
    assert desktop["certification_result"]["summary"]["passed_checks"] == 7
    assert gateway["runtime_certified_flag"] is False
    assert gateway["certification_result"] is None
    assert result["certification_summary"]["passed"] == 1
    assert "secret-value" not in repr(result)
    assert "metadata" not in repr(result)


def test_diagnostics_and_adapter_registry_routes_are_workspace_scoped_get_routes():
    expected = {
        "/evidence-acquisition/diagnostics": "diagnostics",
        "/evidence-acquisition/adapter-registry": "adapter_registry",
    }
    for suffix, endpoint_name in expected.items():
        matches = [
            route
            for route in evidence_acquisition.router.routes
            if getattr(route, "path", "").endswith(suffix)
            and "GET" in (getattr(route, "methods", None) or set())
        ]
        assert len(matches) == 1
        assert matches[0].endpoint.__name__ == endpoint_name
