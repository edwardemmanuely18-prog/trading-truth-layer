from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

from app.schemas.dashboard_v2.contracts import (
    DashboardAdministrationSummary,
    DashboardClaimsVerificationOversightData,
    DashboardEvidenceAcquisitionSummary,
    DashboardEvidenceRegistrySummary,
    DashboardMarketEnvironmentSummary,
    DashboardOverviewSource,
    DashboardTrustIntelligenceState,
    DashboardTrustIntelligenceSummary,
)
from app.services.dashboard_v2.overview import DashboardDomainSourceResult
import app.services.dashboard_v2.operational_health as operational_health


BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _source(domain: str, status: str = "available", limitation: str | None = None) -> DashboardOverviewSource:
    return DashboardOverviewSource(
        domain=domain,
        status=status,
        observed_at=None,
        source_updated_at=None,
        retrieved_at=None,
        source_reference=f"TEST.{domain.upper()}",
        limitation_code="TEST_LIMITATION" if limitation else None,
        limitation_message=limitation,
    )


def _result(domain: str, data, status: str = "available") -> DashboardDomainSourceResult:
    return DashboardDomainSourceResult(source=_source(domain, status), data=data)


def _valid_data():
    return {
        "evidence_acquisition": DashboardEvidenceAcquisitionSummary(
            provider_definitions=0,
            provider_catalogue_scope="application_runtime",
            eligible_validated_adapters=None,
            configured_connections=0,
            connected_connections=0,
            healthy_connections=0,
            verified_connections=0,
            latest_connection_record_updated_at=None,
            by_engine={},
        ),
        "evidence_registry": DashboardEvidenceRegistrySummary(
            total_records=0,
            lifecycle_counts={},
            provider_counts={},
            evidence_type_counts={},
        ),
        "claim_operations_tvs": DashboardClaimsVerificationOversightData(
            total_logical_claims=0,
            lifecycle_counts={},
            claim_type_counts={},
            snapshot_projection_status="unavailable",
        ),
        "market_environment": DashboardMarketEnvironmentSummary(
            total_runs=0,
            succeeded_runs=0,
            failed_runs=0,
            pending_runs=0,
            running_runs=0,
            cancelled_runs=0,
            last_success_at=None,
        ),
        "trust_intelligence": DashboardTrustIntelligenceSummary(
            state=DashboardTrustIntelligenceState(),
            pillar_states={},
        ),
        "administration": DashboardAdministrationSummary(),
    }


def _wire_readers(monkeypatch, result_map):
    monkeypatch.setattr(
        operational_health,
        "read_evidence_acquisition_summary",
        lambda *args, **kwargs: result_map["evidence_acquisition"],
    )
    monkeypatch.setattr(
        operational_health,
        "read_evidence_registry_summary",
        lambda *args, **kwargs: result_map["evidence_registry"],
    )
    monkeypatch.setattr(
        operational_health,
        "read_claims_verification_oversight_summary",
        lambda *args, **kwargs: result_map["claim_operations_tvs"],
    )
    monkeypatch.setattr(
        operational_health,
        "read_market_environment_summary",
        lambda *args, **kwargs: result_map["market_environment"],
    )
    monkeypatch.setattr(
        operational_health,
        "read_trust_intelligence_summary",
        lambda *args, **kwargs: result_map["trust_intelligence"],
    )
    monkeypatch.setattr(
        operational_health,
        "read_administration_summary",
        lambda *args, **kwargs: result_map["administration"],
    )


def test_projection_preserves_source_statuses_and_unknown_data_as_null(monkeypatch):
    values = _valid_data()
    results = {
        "evidence_acquisition": _result("evidence_acquisition", values["evidence_acquisition"]),
        "evidence_registry": _result("evidence_registry", None, "not_authorized"),
        "claim_operations_tvs": _result("claim_operations_tvs", values["claim_operations_tvs"]),
        "market_environment": _result("market_environment", None, "unavailable"),
        "trust_intelligence": _result("trust_intelligence", values["trust_intelligence"], "partial"),
        "administration": _result("administration", values["administration"], "partial"),
    }
    _wire_readers(monkeypatch, results)

    result = operational_health.read_operational_health_control_posture(
        71,
        db=object(),
        workspace_access=SimpleNamespace(workspace_id=71),
        ucs=object(),
    )

    assert result.data.workspace_id == 71
    assert [source.domain for source in result.sources] == [
        "evidence_acquisition",
        "evidence_registry",
        "claim_operations_tvs",
        "market_environment",
        "trust_intelligence",
        "administration",
    ]
    statuses = {source.domain: source.status for source in result.sources}
    assert statuses == {
        "evidence_acquisition": "available",
        "evidence_registry": "not_authorized",
        "claim_operations_tvs": "available",
        "market_environment": "unavailable",
        "trust_intelligence": "partial",
        "administration": "partial",
    }
    assert result.data.evidence_registry is None
    assert result.data.market_environment is None
    assert result.data.claims_verification.total_logical_claims == 0
    assert any("No composite operational health score" in item for item in result.data.limitations)
    assert any("IIS investigation and action counts are retrieved separately" in item for item in result.data.limitations)


def test_unexpected_source_error_is_isolated_and_not_converted_to_zero(monkeypatch):
    values = _valid_data()
    results = {
        "evidence_acquisition": RuntimeError("source test failure"),
        "evidence_registry": _result("evidence_registry", values["evidence_registry"]),
        "claim_operations_tvs": _result("claim_operations_tvs", values["claim_operations_tvs"]),
        "market_environment": _result("market_environment", values["market_environment"]),
        "trust_intelligence": _result("trust_intelligence", values["trust_intelligence"]),
        "administration": _result("administration", values["administration"]),
    }
    _wire_readers(monkeypatch, results)

    result = operational_health.read_operational_health_control_posture(
        71,
        db=object(),
        workspace_access=SimpleNamespace(workspace_id=71),
        ucs=object(),
    )

    acquisition_source = result.sources[0]
    assert acquisition_source.domain == "evidence_acquisition"
    assert acquisition_source.status == "unavailable"
    assert acquisition_source.limitation_code == "EVIDENCE_ACQUISITION_READ_FAILED"
    assert result.data.evidence_acquisition is None
    assert result.data.evidence_registry.total_records == 0


def test_route_is_workspace_scoped_read_only_and_reuses_dashboard_policy():
    route_path = BACKEND_ROOT / "app/api/routes/dashboard_v2.py"
    tree = ast.parse(route_path.read_text(encoding="utf-8"), filename=str(route_path))
    handlers = {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    handler = handlers["get_operational_health_control_posture_v2"]

    route_decorator = next(
        node for node in handler.decorator_list
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
    )
    assert route_decorator.args[0].value == "/operational-health-control-posture"
    assert any(
        isinstance(keyword.value, ast.Name) and keyword.value.id == "DashboardOperationalHealthControlPostureResponse"
        for keyword in route_decorator.keywords
        if keyword.arg == "response_model"
    )
    assert any(
        isinstance(keyword.value, ast.List)
        and any(
            isinstance(dep, ast.Call)
            and isinstance(dep.func, ast.Name)
            and dep.func.id == "Depends"
            and isinstance(dep.args[0], ast.Name)
            and dep.args[0].id == "_require_workspace_member_scope"
            for dep in keyword.value.elts
        )
        for keyword in route_decorator.keywords
        if keyword.arg == "dependencies"
    )
    assert any(
        isinstance(node, ast.Name)
        and node.id == "with_workspace_rls_context"
        for node in handler.decorator_list
    )
    assert any(
        isinstance(arg, ast.arg) and arg.arg == "_access"
        for arg in handler.args.args
    )
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "Depends"
        and node.args
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == "_DASHBOARD_READ"
        for node in ast.walk(handler)
    )
    service_calls = [
        node for node in ast.walk(handler)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "read_operational_health_control_posture"
    ]
    assert len(service_calls) == 1


def test_projection_service_has_no_operational_write_or_iis_access_path():
    service_path = BACKEND_ROOT / "app/services/dashboard_v2/operational_health.py"
    tree = ast.parse(service_path.read_text(encoding="utf-8"), filename=str(service_path))
    forbidden_methods = {
        "add", "add_all", "commit", "delete", "execute", "flush",
        "merge", "rollback", "update", "insert", "remove",
    }
    invoked = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert not (invoked & forbidden_methods)
    assert "read_investigation_action_oversight_summary" not in service_path.read_text(encoding="utf-8")
    assert "access_purpose" not in service_path.read_text(encoding="utf-8")
