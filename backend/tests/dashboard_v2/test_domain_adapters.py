from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.services.dashboard_v2 import domain_adapters as adapter
from app.services.dashboard_v2.overview import build_institutional_overview


def _access(workspace_id=42, capabilities=frozenset()):
    return SimpleNamespace(
        workspace_id=workspace_id,
        effective_access=SimpleNamespace(capabilities=capabilities),
    )


def test_evidence_acquisition_summary_is_readonly_workspace_scoped_and_truthful(monkeypatch):
    guard_calls = []
    monkeypatch.setattr(adapter, "_EVIDENCE_ACQUISITION_READ", lambda access, db: guard_calls.append((access, db)))
    raw = {
        "workspace_id": 42,
        "provider_definitions": [
            {"engine": "desktop_trading", "name": "Provider A"},
            {"engine": "gateway", "name": "Provider B"},
        ],
        "workspace_connections": [
            {"engine": "desktop_trading", "provider": "Provider A", "configured_connections": 2,
             "connected_connections": 1, "healthy_connections": 1, "verified_connections": 1,
             "latest_connection_record_updated_at": datetime(2026, 12, 7, tzinfo=timezone.utc)},
            {"engine": "gateway", "provider": "Provider B", "configured_connections": 1,
             "connected_connections": 0, "healthy_connections": 0, "verified_connections": 0,
             "latest_connection_record_updated_at": None},
        ],
    }
    db = MagicMock()
    service = SimpleNamespace(overview_sources_readonly=lambda wid, *, db: raw)
    monkeypatch.setattr(adapter, "bootstrap", SimpleNamespace(service=service))
    monkeypatch.setattr(adapter, "entitlements_v2_enabled", lambda: False)

    result = adapter.read_evidence_acquisition_summary(42, db=db, workspace_access=_access())

    assert result.source.status == "partial"
    assert result.data.provider_definitions == 2
    assert result.data.provider_catalogue_scope == "application_runtime"
    assert result.data.eligible_validated_adapters is None
    assert result.data.configured_connections == 3
    assert result.data.connected_connections == 1
    assert result.data.healthy_connections == 1
    assert result.data.verified_connections == 1
    assert result.data.by_engine["desktop_trading"].provider_definitions == 1
    assert result.data.by_engine["desktop_trading"].connected_connections == 1
    assert result.data.by_engine["desktop_trading"].eligible_validated_adapters is None
    assert result.data.by_engine["gateway"].configured_connections == 1
    assert len(guard_calls) == 1 and guard_calls[0][1] is db
    assert "not, by themselves, evidence of adapter validation" in result.source.limitation_message


def test_evidence_acquisition_entitlement_filter_is_cached_by_engine_provider_pair(monkeypatch):
    provider_rows = [
        {"engine": "desktop_trading", "name": "Provider A"},
        {"engine": "desktop_trading_engine", "name": "Provider A"},
        {"engine": "gateway", "name": "Provider B"},
    ]
    raw = {
        "workspace_id": 42,
        "provider_definitions": provider_rows,
        "workspace_connections": [
            {"engine": "desktop_trading", "provider": "Provider A", "configured_connections": 2,
             "connected_connections": 1, "healthy_connections": 1, "verified_connections": 1,
             "latest_connection_record_updated_at": None},
            {"engine": "gateway", "provider": "Provider B", "configured_connections": 5,
             "connected_connections": 4, "healthy_connections": 3, "verified_connections": 2,
             "latest_connection_record_updated_at": None},
        ],
    }
    calls = []
    monkeypatch.setattr(adapter, "_EVIDENCE_ACQUISITION_READ", lambda *_: None)
    monkeypatch.setattr(adapter, "bootstrap", SimpleNamespace(service=SimpleNamespace(overview_sources_readonly=lambda wid, *, db: raw)))
    monkeypatch.setattr(adapter, "entitlements_v2_enabled", lambda: True)
    monkeypatch.setattr(adapter, "is_acquisition_adapter_available", lambda db, *, workspace_id, engine_key, provider_code: (calls.append((workspace_id, engine_key, provider_code)) or engine_key == "desktop_trading"))

    result = adapter.read_evidence_acquisition_summary(42, db=MagicMock(), workspace_access=_access())

    assert result.data.provider_definitions == 2
    assert result.data.eligible_validated_adapters == 1
    assert result.data.configured_connections == 2
    assert result.data.connected_connections == 1
    assert result.data.by_engine["desktop_trading"].provider_definitions == 1
    assert result.data.by_engine["desktop_trading"].eligible_validated_adapters == 1
    assert result.data.by_engine["gateway"].provider_definitions == 1
    assert result.data.by_engine["gateway"].eligible_validated_adapters == 0
    assert result.data.by_engine["gateway"].configured_connections == 0
    assert calls == [(42, "desktop_trading", "Provider A"), (42, "gateway", "Provider B")]


def test_evidence_acquisition_workspace_mismatch_does_not_query_service(monkeypatch):
    service = MagicMock()
    monkeypatch.setattr(adapter, "bootstrap", SimpleNamespace(service=service))
    result = adapter.read_evidence_acquisition_summary(42, db=MagicMock(), workspace_access=_access(43))
    assert result.source.status == "not_authorized"
    assert result.data is None
    service.overview_sources_readonly.assert_not_called()


def test_evidence_acquisition_denial_stops_before_source_query(monkeypatch):
    service = MagicMock()
    monkeypatch.setattr(adapter, "bootstrap", SimpleNamespace(service=service))
    monkeypatch.setattr(
        adapter,
        "_EVIDENCE_ACQUISITION_READ",
        lambda access, db: (_ for _ in ()).throw(HTTPException(status_code=403, detail="denied")),
    )
    result = adapter.read_evidence_acquisition_summary(42, db=MagicMock(), workspace_access=_access())
    assert result.source.status == "not_authorized"
    assert result.data is None
    service.overview_sources_readonly.assert_not_called()


def test_market_environment_adapter_exposes_workspace_runs_not_global_projection(monkeypatch):
    guard_calls = []
    monkeypatch.setattr(adapter, "_MARKET_ENVIRONMENT_OVERVIEW_READ", lambda access, db: guard_calls.append((access, db)))
    raw = {
        "workspace_id": 42,
        "provider_readiness": {"scope": "PLATFORM_GLOBAL", "summary": {"total": 99}},
        "data_health": {"scope": "PLATFORM_GLOBAL_CURRENT_OBSERVATIONS", "current_observations": 999},
        "acquisition_summary": {
            "scope": "WORKSPACE",
            "total": 7,
            "succeeded": 4,
            "failed": 1,
            "pending": 1,
            "running": 1,
            "cancelled": 0,
            "last_success_at": datetime(2026, 12, 5, tzinfo=timezone.utc),
        },
    }
    db = MagicMock()
    monkeypatch.setattr(adapter, "build_market_environment_overview", lambda **kwargs: raw)

    result = adapter.read_market_environment_summary(42, db=db, workspace_access=_access())

    assert result.source.status == "available"
    assert result.data.total_runs == 7
    assert result.data.succeeded_runs == 4
    assert result.data.failed_runs == 1
    assert result.data.last_success_at == raw["acquisition_summary"]["last_success_at"]
    assert len(guard_calls) == 1
    assert "provider_readiness" not in result.data.model_dump()
    assert "data_health" not in result.data.model_dump()


def test_market_environment_scope_mismatch_is_not_reported_as_zero(monkeypatch):
    builder = MagicMock()
    monkeypatch.setattr(adapter, "build_market_environment_overview", builder)
    result = adapter.read_market_environment_summary(42, db=MagicMock(), workspace_access=_access(7))
    assert result.source.status == "not_authorized"
    assert result.data is None
    builder.assert_not_called()


def test_administration_adapter_returns_only_data_governance_aggregates(monkeypatch):
    guard_calls = []
    monkeypatch.setattr(adapter, "_ADMINISTRATION_DATA_GOVERNANCE_READ", lambda access, db: (guard_calls.append((access, db)) or access))
    payload = {
        "workspace_id": 42,
        "catalogue": [{"record_type_code": "SHOULD_NOT_LEAK"}],
        "classifications": [{"record_type_code": "PRIVATE_REGISTER_ROW"}],
        "classification_coverage": {
            "eligible_families": 10,
            "classified_families": 8,
            "unclassified_families": 2,
            "coverage_percentage": 80.0,
            "is_complete": False,
            "stored_assignments": 8,
            "assignments_outside_effective_window": 1,
            "assignments_without_active_catalogue_entry": 0,
        },
        "retention_policies": [{"status": "DRAFT"}, {"status": "APPROVED"}, {"status": "DRAFT"}],
    }
    db = MagicMock()
    monkeypatch.setattr(adapter, "get_data_governance_overview", lambda *args, **kwargs: payload)
    access = _access(capabilities={adapter.DATA_GOVERNANCE_CLASSIFICATION_MANAGE})

    result = adapter.read_administration_data_governance_summary(42, db=db, workspace_access=access)

    assert result.source.status == "partial"
    assert result.source.limitation_code == "ADMINISTRATION_DATA_GOVERNANCE_ONLY"
    assert result.data.data_governance.eligible_record_families == 10
    assert result.data.data_governance.unclassified_record_families == 2
    assert result.data.data_governance.coverage_percentage == 80.0
    assert result.data.data_governance.retention_policy_count == 3
    assert result.data.data_governance.retention_policy_status_counts == {"DRAFT": 2, "APPROVED": 1}
    assert "catalogue" not in result.data.model_dump()
    assert "classifications" not in result.data.model_dump()
    assert len(guard_calls) == 1


def test_overview_assembly_uses_supplied_sources_and_leaves_others_unreported():
    from app.schemas.dashboard_v2 import DashboardOverviewSource
    from app.schemas.dashboard_v2.contracts import (
        DashboardAdministrationSummary,
        DashboardDataGovernanceSummary,
        DashboardEvidenceAcquisitionSummary,
        DashboardMarketEnvironmentSummary,
    )
    from app.services.dashboard_v2.overview import DashboardDomainSourceResult

    now = datetime.now(timezone.utc)
    evidence = DashboardDomainSourceResult(
        source=DashboardOverviewSource(domain="evidence_acquisition", status="available", retrieved_at=now),
        data=DashboardEvidenceAcquisitionSummary(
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
    )
    market = DashboardDomainSourceResult(
        source=DashboardOverviewSource(domain="market_environment", status="available", retrieved_at=now),
        data=DashboardMarketEnvironmentSummary(
            total_runs=0, succeeded_runs=0, failed_runs=0, pending_runs=0,
            running_runs=0, cancelled_runs=0,
        ),
    )
    administration = DashboardDomainSourceResult(
        source=DashboardOverviewSource(domain="administration", status="partial", retrieved_at=now),
        data=DashboardAdministrationSummary(data_governance=DashboardDataGovernanceSummary(
            eligible_record_families=1, classified_record_families=0,
            unclassified_record_families=1, coverage_percentage=0.0,
            is_complete=False, stored_assignments=0,
            assignments_outside_effective_window=0,
            assignments_without_active_catalogue_entry=0,
            retention_policy_count=0, retention_policy_status_counts={},
        )),
    )

    projection = build_institutional_overview(
        42,
        evidence_acquisition_source=evidence,
        market_environment_source=market,
        administration_source=administration,
    )
    sources = {item.domain: item for item in projection.sources}
    assert sources["evidence_acquisition"].status == "available"
    assert sources["market_environment"].status == "available"
    assert sources["administration"].status == "partial"
    assert sources["trust_intelligence"].status == "not_reported"
    assert sources["institutional_investigation_centre"].status == "not_reported"
    assert sources["public_trust_layer"].status == "not_reported"
    assert projection.data.evidence_acquisition.provider_definitions == 0
    assert projection.data.market_environment.total_runs == 0
    assert projection.data.administration.data_governance.eligible_record_families == 1

def test_dashboard_ti_loader_uses_bounded_overview_helper(monkeypatch):
    from app.api.routes import trust_intelligence_v2 as ti_route

    workspace_access = _access()
    db = MagicMock()
    ucs = MagicMock()
    expected = {"workspace_id": 42, "state": {}, "pillar_intelligence": {}}
    helper = MagicMock(return_value=expected)
    monkeypatch.setattr(ti_route, "get_trust_intelligence_dashboard_overview", helper)

    result = adapter._load_canonical_trust_intelligence_domain(
        workspace_id=42,
        workspace_access=workspace_access,
        db=db,
        ucs=ucs,
    )

    assert result is expected
    helper.assert_called_once_with(
        workspace_id=42,
        access=workspace_access,
        db=db,
        ucs=ucs,
    )


def test_dashboard_ti_route_skips_workspace_history_and_keeps_canonical_tier(monkeypatch):
    from app.api.routes import trust_intelligence_v2 as ti_route

    workspace_access = _access()
    db = MagicMock()
    ucs = MagicMock()
    resolved = {"workspace_id": 42, "state": {"state_id": "ti-42"}}
    resolver = MagicMock(return_value=resolved)
    monkeypatch.setattr(ti_route, "_resolve_domain", resolver)
    monkeypatch.setattr(ti_route, "_has_advanced_ti_entitlement", lambda **kwargs: True)

    result = ti_route.get_trust_intelligence_dashboard_overview(
        workspace_id=42,
        access=workspace_access,
        db=db,
        ucs=ucs,
    )

    assert result is resolved
    resolver.assert_called_once_with(
        workspace_id=42,
        claim_id=None,
        version_number=None,
        access=workspace_access,
        db=db,
        ucs=ucs,
        include_workspace_claim_monitoring=False,
    )


def test_administration_settings_normalizes_iso_audit_timestamp(monkeypatch):
    workspace_access = _access(capabilities={adapter.ADMIN_AUDIT_READ})
    db = MagicMock()
    raw_timestamp = "2026-11-22T05:41:12.360984+00:00"
    payload = {
        "workspace": {"workspace_id": 42},
        "configuration": {},
        "implementation_status": {},
        "permissions": {
            "read_settings_audit": True,
            "read_institutional_profile": False,
        },
        "activity": {"last_settings_change_at": raw_timestamp},
    }
    monkeypatch.setattr(adapter, "_ADMINISTRATION_SETTINGS_READ", lambda access, session: access)
    monkeypatch.setattr(adapter, "get_workspace_settings_overview", lambda *args, **kwargs: payload)

    result = adapter.read_administration_settings_summary(
        42,
        db=db,
        workspace_access=workspace_access,
    )

    assert result.source.status == "available"
    assert result.data.last_settings_change_at == datetime.fromisoformat(raw_timestamp)
