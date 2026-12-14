from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from app.api.routes.dashboard_v2 import _DASHBOARD_READ, router
from app.schemas.dashboard_v2 import DashboardMarketEnvironmentContextResponse
from app.services.dashboard_v2.diagnostics import diagnostic_operation
from app.services.authorization_v2.route_policy_registry import get_route_policy


def test_market_environment_context_route_is_read_only_and_reuses_dashboard_policy():
    route = next(
        item
        for item in router.routes
        if getattr(item, "path", None)
        == "/workspaces/{workspace_id}/dashboard/v2/market-environment-context"
    )

    assert route.methods == {"GET"}
    assert route.response_model is DashboardMarketEnvironmentContextResponse
    assert route.endpoint.__name__ == "get_market_environment_context_v2"
    assert getattr(route.endpoint, "__wrapped__", None) is not None
    assert _DASHBOARD_READ.__name__ == "require_route_policy_workspace_dashboard_read"
    assert any(dependency.call is _DASHBOARD_READ for dependency in route.dependant.dependencies)

    policy = get_route_policy("workspace.dashboard.read")
    assert policy.domain.value == "dashboard"
    assert policy.minimum_level.value == "read_only"
    assert policy.scope_kind == "workspace"


def test_market_environment_context_diagnostic_is_allowlisted_get_only():
    path = "/api/workspaces/42/dashboard/v2/market-environment-context"
    assert diagnostic_operation("GET", path) == "dashboard.market_environment_context"
    assert diagnostic_operation("POST", path) is None
    assert diagnostic_operation("GET", path + "/execute") is None


def test_market_environment_context_contract_keeps_global_and_workspace_scopes_separate():
    payload = {
        "source": {
            "domain": "market_environment",
            "status": "available",
            "observed_at": None,
            "source_updated_at": None,
            "retrieved_at": datetime.now(timezone.utc),
            "source_reference": "MARKET_ENVIRONMENT.DASHBOARD_CONTEXT",
            "limitation_code": None,
            "limitation_message": None,
        },
        "data": {
            "workspace_id": 42,
            "generated_at": datetime.now(timezone.utc),
            "catalogue": {
                "scope": "PLATFORM_GLOBAL",
                "enabled_dimensions": 12,
                "sources_total": 5,
                "sources_enabled": 4,
                "datasets_total": 8,
                "datasets_enabled": 7,
                "series_total": 24,
                "series_enabled": 20,
            },
            "provider_readiness": {
                "scope": "PLATFORM_GLOBAL",
                "total_sources": 5,
                "last_recorded_success": 3,
                "recent_failure": 0,
                "connectors_configured": 4,
                "disabled": 0,
                "not_tested": 1,
                "not_configured": 1,
                "credential_readiness_not_assessed": 5,
                "interpretation": "Connector presence and recorded acquisition history only. Credential readiness and live provider connectivity are not assessed.",
            },
            "observation_currency": {
                "scope": "PLATFORM_GLOBAL",
                "current_observations": 100,
                "series_with_current_observations": 20,
                "latest_observation_period_start": date(2026, 12, 11),
                "latest_observed_at": None,
                "latest_released_at": None,
                "latest_vintage_date": None,
                "latest_ingested_at": None,
            },
            "release_currency": {
                "scope": "PLATFORM_GLOBAL",
                "total_releases": 10,
                "latest_published_at": None,
                "latest_reference_period_end": date(2026, 12, 11),
                "latest_vintage_date": None,
                "latest_recorded_at": None,
            },
            "global_dimension_states": {
                "scope": "GLOBAL",
                "enabled_dimensions": 12,
                "dimensions_with_state": 9,
                "latest_snapshot_id": "snapshot-global-1",
                "latest_snapshot_as_of_date": date(2026, 12, 11),
                "latest_snapshot_generated_at": datetime.now(timezone.utc),
                "snapshot_dimension_count": 9,
                "snapshot_coherence_status": "NOT_ASSESSED",
                "snapshot_is_complete": False,
                "states": [],
            },
            "workspace_acquisition": {
                "scope": "WORKSPACE",
                "workspace_id": 42,
                "total_runs": 3,
                "succeeded_runs": 2,
                "failed_runs": 1,
                "pending_runs": 0,
                "running_runs": 0,
                "cancelled_runs": 0,
                "status_counts": {"SUCCEEDED": 2, "FAILED": 1},
                "last_success_at": None,
                "latest_run_created_at": None,
            },
            "governance_boundaries": {
                "universal_market_score": "NOT_PROVIDED",
                "causal_attribution": "NOT_ESTABLISHED",
                "regime_classification": "RESEARCH_GATED",
                "claim_scope_authority": "CLAIM_OPERATIONS",
                "provider_connectivity_basis": "RECORDED_ACQUISITION_ONLY",
            },
            "limitations": ["Global context is not institution-specific."],
        },
    }

    response = DashboardMarketEnvironmentContextResponse.model_validate(payload)
    assert response.data is not None
    assert response.data.catalogue.scope == "PLATFORM_GLOBAL"
    assert response.data.observation_currency.scope == "PLATFORM_GLOBAL"
    assert response.data.global_dimension_states.scope == "GLOBAL"
    assert response.data.global_dimension_states.snapshot_is_complete is False
    assert response.data.global_dimension_states.snapshot_dimension_count == 9
    assert response.data.workspace_acquisition.scope == "WORKSPACE"
    assert response.data.workspace_acquisition.workspace_id == 42


def test_market_environment_context_contract_rejects_negative_source_counts():
    with pytest.raises(ValidationError):
        DashboardMarketEnvironmentContextResponse.model_validate({
            "source": {
                "domain": "market_environment",
                "status": "available",
            },
            "data": {
                "workspace_id": 42,
                "generated_at": datetime.now(timezone.utc),
                "catalogue": {
                    "scope": "PLATFORM_GLOBAL",
                    "enabled_dimensions": -1,
                    "sources_total": 0,
                    "sources_enabled": 0,
                    "datasets_total": 0,
                    "datasets_enabled": 0,
                    "series_total": 0,
                    "series_enabled": 0,
                },
                "provider_readiness": {
                    "scope": "PLATFORM_GLOBAL", "total_sources": 0,
                    "connectors_configured": 0, "last_recorded_success": 0,
                    "recent_failure": 0, "disabled": 0, "not_tested": 0,
                    "not_configured": 0, "credential_readiness_not_assessed": 0,
                    "interpretation": "n/a",
                },
                "observation_currency": {
                    "scope": "PLATFORM_GLOBAL", "current_observations": 0,
                    "series_with_current_observations": 0,
                },
                "release_currency": {"scope": "PLATFORM_GLOBAL", "total_releases": 0},
                "global_dimension_states": {
                    "scope": "GLOBAL", "enabled_dimensions": 0,
                    "dimensions_with_state": 0, "states": [],
                },
                "workspace_acquisition": {
                    "scope": "WORKSPACE", "workspace_id": 42, "total_runs": 0,
                    "succeeded_runs": 0, "failed_runs": 0, "pending_runs": 0,
                    "running_runs": 0, "cancelled_runs": 0, "status_counts": {},
                },
                "governance_boundaries": {
                    "universal_market_score": "NOT_PROVIDED",
                    "causal_attribution": "NOT_ESTABLISHED",
                    "regime_classification": "RESEARCH_GATED",
                    "claim_scope_authority": "CLAIM_OPERATIONS",
                    "provider_connectivity_basis": "RECORDED_ACQUISITION_ONLY",
                },
                "limitations": [],
            },
        })


def test_projection_service_is_read_only_and_uses_required_scope_filters():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    source = (root / "app/services/dashboard_v2/market_environment_context.py").read_text(encoding="utf-8")
    assert "requested_workspace_id == workspace_id" in source
    assert 'MarketEnvironmentState.scope_code == "GLOBAL"' in source
    assert "group_by(MarketEnvironmentState.snapshot_id)" in source
    assert "latest_snapshot.c.snapshot_id" in source
    assert "row_number().over" not in source
    assert '"freshness_status": (' in source
    assert '"OBSERVED", "NOT_ESTABLISHED", "NOT_ASSESSED"' in source
    assert '"snapshot_is_complete"' in source
    assert "CBOE_LICENSED_VOLATILITY" in source
    assert ".commit(" not in source
    assert ".flush(" not in source
    assert ".add(" not in source
    assert "credential_env_names" not in source
    assert "_provider_readiness" not in source
    assert "os.getenv" not in source
    assert "raw_payload" not in source


def test_projection_returns_only_one_coherent_global_snapshot():
    from types import SimpleNamespace
    from sqlalchemy.dialects import postgresql

    from app.services.dashboard_v2.market_environment_context import (
        build_dashboard_market_environment_context,
    )

    as_of = date(2026, 11, 4)
    generated_at = datetime(2026, 11, 4, 23, 42, tzinfo=timezone.utc)
    dimensions = [
        SimpleNamespace(
            dimension_code=f"DIM_{index}",
            display_name=f"Dimension {index}",
            methodology_status="FOUNDATION",
        )
        for index in range(12)
    ]
    states = [
        SimpleNamespace(
            state_label="PARTIAL_COVERAGE",
            directional_state="NOT_ASSESSED",
            confidence_band="NOT_ESTABLISHED",
            freshness_status="OBSERVED",
            coherence_status="NOT_ASSESSED",
            series_observed=1,
            series_expected=2,
            as_of_date=as_of,
            generated_at=generated_at,
            methodology_version="ME-STATE-1.0",
        ) if index < 7 else None
        for index in range(12)
    ]

    class _Result:
        def __init__(self, *, one=None, rows=None):
            self._one = one
            self._rows = rows or []

        def one(self):
            return self._one

        def all(self):
            return self._rows

    class _ReadOnlyDB:
        def __init__(self):
            self.calls = 0
            self.dimension_query_sql = None

        def execute(self, statement):
            self.calls += 1
            if self.calls == 6:
                self.dimension_query_sql = str(statement.compile(dialect=postgresql.dialect()))
            rows = [
                _Result(one=SimpleNamespace(
                    enabled_dimensions=12, sources_total=5, sources_enabled=4,
                    datasets_total=8, datasets_enabled=7, series_total=28, series_enabled=28,
                )),
                _Result(rows=[]),
                _Result(one=SimpleNamespace(
                    current_observations=243, series_with_observations=18,
                    latest_observation_period_start=as_of, latest_observed_at=None,
                    latest_released_at=None, latest_vintage_date=None,
                    latest_ingested_at=generated_at,
                )),
                _Result(one=SimpleNamespace(
                    total_releases=78, latest_published_at=None,
                    latest_reference_period_end=as_of, latest_vintage_date=as_of,
                    latest_recorded_at=generated_at,
                )),
                _Result(rows=[]),
                _Result(rows=[
                    (dimension, states[index], "snapshot-seven-of-twelve", as_of, generated_at, 7)
                    for index, dimension in enumerate(dimensions)
                ]),
            ]
            return rows[self.calls - 1]

    db = _ReadOnlyDB()
    result = build_dashboard_market_environment_context(42, db=db)
    global_states = result["global_dimension_states"]

    assert db.calls == 6
    assert global_states["latest_snapshot_id"] == "snapshot-seven-of-twelve"
    assert global_states["snapshot_dimension_count"] == 7
    assert global_states["dimensions_with_state"] == 7
    assert global_states["snapshot_is_complete"] is False
    assert global_states["snapshot_coherence_status"] == "NOT_ASSESSED"
    assert sum(1 for item in global_states["states"] if item["has_current_global_state"]) == 7
    assert all(
        item["freshness_status"] == "NOT_ASSESSED"
        for item in global_states["states"]
        if item["has_current_global_state"]
    )
    assert "GROUP BY market_environment_states.snapshot_id" in db.dimension_query_sql
    assert "LEFT OUTER JOIN" in db.dimension_query_sql
