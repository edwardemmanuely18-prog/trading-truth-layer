"""Secret-safe operating projection for the Market Environment Overview.

This projection reports configuration and recorded operational evidence only.
Credential presence is not proof of credential validity, endpoint reachability,
source authenticity, data completeness, or claim sufficiency.
"""
from __future__ import annotations

import os
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.services.market_environment.models import (
    MarketEnvironmentAcquisitionRun,
    MarketEnvironmentConnector,
    MarketEnvironmentObservation,
    MarketEnvironmentSource,
    MarketEnvironmentState,
)
from app.services.market_environment.repositories.market_environment_repository import (
    MarketEnvironmentRepository,
)


CBOE_LICENSE_ENV = "CBOE_MARKET_DATA_LICENSED"
CBOE_LICENSED_STATES = {"LICENSED_INTERNAL_USE", "LICENSED_RESEARCH"}


def _later(left: Any, right: Any) -> bool:
    """Compare possibly-naive/aware database timestamps without guessing a zone."""
    if left is None:
        return False
    if right is None:
        return True
    try:
        return left > right
    except TypeError:
        return left.replace(tzinfo=None) > right.replace(tzinfo=None)


def _provider_readiness(
    source: MarketEnvironmentSource,
    connector: MarketEnvironmentConnector | None,
) -> dict[str, Any]:
    if connector is None:
        required_env_names: list[str] = []
        missing_env_names: list[str] = []
        credential_status = "UNKNOWN"
        connector_enabled = False
        licensing_status = "NOT_CONFIGURED"
        last_success_at = None
        last_failure_at = None
        last_error_code = None
        health_status = "NOT_CONFIGURED"
    else:
        required_env_names = list(connector.credential_env_names or [])
        if source.source_code == "CBOE":
            for name in (CBOE_LICENSE_ENV, "CBOE_MARKET_DATA_API_BASE_URL", "CBOE_MARKET_DATA_API_TOKEN"):
                if name not in required_env_names:
                    required_env_names.append(name)

        missing_env_names = [name for name in required_env_names if not os.getenv(name, "").strip()]
        # The Boolean Cboe entitlement flag is not a secret credential. Track it
        # independently so the UI can explain the licensing gate accurately.
        secret_env_names = [name for name in required_env_names if name != CBOE_LICENSE_ENV]
        missing_secret_env_names = [name for name in secret_env_names if not os.getenv(name, "").strip()]
        credential_status = (
            "NOT_REQUIRED" if not secret_env_names
            else "MISSING" if missing_secret_env_names
            else "CONFIGURED"
        )
        connector_enabled = bool(connector.enabled)
        licensing_status = str(connector.licensing_status or "UNKNOWN").upper()
        last_success_at = connector.last_success_at
        last_failure_at = connector.last_failure_at
        last_error_code = connector.last_error_code

        cboe_entitled = (
            licensing_status in CBOE_LICENSED_STATES
            and os.getenv(CBOE_LICENSE_ENV, "").strip().lower() in {"1", "true", "yes"}
            and not missing_secret_env_names
        )
        if source.source_code == "CBOE" and not cboe_entitled:
            health_status = "LICENSE_REQUIRED"
        elif not source.enabled or not connector_enabled:
            health_status = "DISABLED"
        elif credential_status == "MISSING":
            health_status = "CREDENTIALS_MISSING"
        elif _later(last_failure_at, last_success_at):
            health_status = "RECENT_FAILURE"
        elif last_success_at is not None:
            health_status = "LAST_SUCCESSFUL"
        else:
            health_status = "NOT_TESTED"

    return {
        "source_id": source.id,
        "source_code": source.source_code,
        "source_name": source.source_name,
        "authority_class": source.authority_class,
        "producer_authority": source.producer_authority,
        "base_url": source.base_url,
        "documentation_url": source.documentation_url,
        "authentication_type": source.authentication_type,
        "licensing_class": source.licensing_class,
        "terms_url": source.terms_url,
        "source_enabled": bool(source.enabled),
        "connector_enabled": connector_enabled,
        "connector_present": connector is not None,
        "credential_status": credential_status,
        "required_env_names": required_env_names,
        "missing_env_names": missing_env_names,
        "licensing_status": licensing_status,
        "health_status": health_status,
        "last_success_at": last_success_at,
        "last_failure_at": last_failure_at,
        "last_error_code": last_error_code,
        "credential_values_exposed": False,
        "readiness_scope": "CONFIGURATION_AND_RECORDED_RUNS_ONLY",
    }


def build_market_environment_overview(
    workspace_id: int,
    db: Session,
    repo: MarketEnvironmentRepository | None = None,
) -> dict[str, Any]:
    """Build additive overview data without returning any credential values."""
    repository = repo or MarketEnvironmentRepository(db)
    dimensions = repository.list_dimensions()
    sources = repository.list_sources()
    datasets = repository.list_datasets()
    series = repository.list_series()

    connectors = db.execute(
        select(MarketEnvironmentConnector).order_by(MarketEnvironmentConnector.connector_code)
    ).scalars().all()
    connectors_by_source = {row.source_id: row for row in connectors}
    providers = [_provider_readiness(source, connectors_by_source.get(source.id)) for source in sources]

    provider_counts = {
        "total": len(providers),
        "credentials_configured": sum(item["credential_status"] == "CONFIGURED" for item in providers),
        "credentials_not_required": sum(item["credential_status"] == "NOT_REQUIRED" for item in providers),
        "last_successful": sum(item["health_status"] == "LAST_SUCCESSFUL" for item in providers),
        "not_tested": sum(item["health_status"] == "NOT_TESTED" for item in providers),
        "credentials_missing": sum(item["health_status"] == "CREDENTIALS_MISSING" for item in providers),
        "license_required": sum(item["health_status"] == "LICENSE_REQUIRED" for item in providers),
        "recent_failure": sum(item["health_status"] == "RECENT_FAILURE" for item in providers),
        "disabled": sum(item["health_status"] == "DISABLED" for item in providers),
        "not_configured": sum(item["health_status"] == "NOT_CONFIGURED" for item in providers),
    }

    current_filter = MarketEnvironmentObservation.is_current.is_(True)
    current_observations = db.execute(
        select(func.count(MarketEnvironmentObservation.id)).where(current_filter)
    ).scalar_one()
    series_with_observations = db.execute(
        select(func.count(func.distinct(MarketEnvironmentObservation.series_id))).where(current_filter)
    ).scalar_one()
    latest_observation_period = db.execute(
        select(func.max(MarketEnvironmentObservation.observation_period_start)).where(current_filter)
    ).scalar_one()
    latest_ingested_at = db.execute(
        select(func.max(MarketEnvironmentObservation.ingested_at)).where(current_filter)
    ).scalar_one()

    run_scope = MarketEnvironmentAcquisitionRun.requested_workspace_id == workspace_id
    status_rows = db.execute(
        select(MarketEnvironmentAcquisitionRun.status, func.count(MarketEnvironmentAcquisitionRun.id))
        .where(run_scope)
        .group_by(MarketEnvironmentAcquisitionRun.status)
    ).all()
    run_counts = {str(status).upper(): int(count) for status, count in status_rows}
    last_success_at = db.execute(
        select(func.max(MarketEnvironmentAcquisitionRun.completed_at)).where(
            run_scope, MarketEnvironmentAcquisitionRun.status == "SUCCEEDED"
        )
    ).scalar_one()

    # Select the most recently generated canonical state per dimension. The
    # ordinary /states endpoint is a history view and can contain several
    # snapshots for the same dimension; taking its first 12 rows would not
    # guarantee one current state per dimension.
    ranked_states = (
        select(
            MarketEnvironmentState.id.label("state_id"),
            func.row_number().over(
                partition_by=MarketEnvironmentState.dimension_code,
                order_by=(
                    desc(MarketEnvironmentState.generated_at),
                    desc(MarketEnvironmentState.as_of_date),
                    desc(MarketEnvironmentState.snapshot_id),
                    desc(MarketEnvironmentState.id),
                ),
            ).label("row_number"),
        )
        .where(MarketEnvironmentState.scope_code == "GLOBAL")
        .subquery()
    )
    latest_state_rows = db.execute(
        select(MarketEnvironmentState)
        .join(ranked_states, MarketEnvironmentState.id == ranked_states.c.state_id)
        .where(ranked_states.c.row_number == 1)
        .order_by(MarketEnvironmentState.dimension_code)
    ).scalars().all()

    latest_states = [
        {
            "id": row.id,
            "snapshot_id": row.snapshot_id,
            "scope_code": row.scope_code,
            "as_of_date": row.as_of_date,
            "dimension_code": row.dimension_code,
            "state_label": row.state_label,
            "directional_state": row.directional_state,
            "confidence_band": row.confidence_band,
            "series_observed": row.series_observed,
            "series_expected": row.series_expected,
            "freshness_status": row.freshness_status,
            "coherence_status": row.coherence_status,
            "methodology_version": row.methodology_version,
            "lineage": row.lineage,
            "generated_at": row.generated_at,
        }
        for row in latest_state_rows
    ]

    return {
        "workspace_id": workspace_id,
        "domain": "MARKET_ENVIRONMENT",
        "dimensions": len(dimensions),
        "sources": len(sources),
        "datasets": len(datasets),
        "series": len(series),
        "latest_states": latest_states,
        "principles": {
            "universal_market_score": False,
            "causal_inference": False,
            "regime_enabled": False,
            "claim_scope_authority": "CLAIM_OPERATIONS",
        },
        "provider_readiness": {
            "scope": "PLATFORM_GLOBAL",
            "summary": provider_counts,
            "items": providers,
            "interpretation": (
                "Credential presence is configuration readiness only. Provider connectivity "
                "is established only by a recorded successful acquisition; this projection "
                "does not perform live provider health checks."
            ),
        },
        "data_health": {
            "scope": "PLATFORM_GLOBAL_CURRENT_OBSERVATIONS",
            "current_observations": int(current_observations or 0),
            "series_with_observations": int(series_with_observations or 0),
            "latest_observation_period": latest_observation_period,
            "latest_ingested_at": latest_ingested_at,
        },
        "acquisition_summary": {
            "scope": "WORKSPACE",
            "total": sum(run_counts.values()),
            "succeeded": run_counts.get("SUCCEEDED", 0),
            "failed": run_counts.get("FAILED", 0),
            "pending": run_counts.get("PENDING", 0),
            "running": run_counts.get("RUNNING", 0),
            "cancelled": run_counts.get("CANCELLED", 0),
            "last_success_at": last_success_at,
        },
    }

def build_market_environment_acquisition_summary(
    workspace_id: int,
    db: Session,
) -> dict[str, Any]:
    """Return only the workspace acquisition-run summary required by Dashboard V2.

    This intentionally avoids loading provider readiness, dimensions, datasets,
    series, global observations and GLOBAL state snapshots. The existing caller
    must first pass the canonical Market Environment page/capability gate, and
    this query remains constrained to requested_workspace_id plus database RLS.
    """
    if not isinstance(workspace_id, int) or isinstance(workspace_id, bool) or workspace_id < 1:
        raise ValueError("A positive integer workspace_id is required.")

    from sqlalchemy import case, func, select

    run = MarketEnvironmentAcquisitionRun
    normalized_status = func.upper(run.status)

    def count_status(status_code: str):
        return func.coalesce(
            func.sum(case((normalized_status == status_code, 1), else_=0)),
            0,
        )

    statement = select(
        func.count(run.id).label("total"),
        count_status("SUCCEEDED").label("succeeded"),
        count_status("FAILED").label("failed"),
        count_status("PENDING").label("pending"),
        count_status("RUNNING").label("running"),
        count_status("CANCELLED").label("cancelled"),
        func.max(
            case(
                (normalized_status == "SUCCEEDED", run.completed_at),
                else_=None,
            )
        ).label("last_success_at"),
    ).where(run.requested_workspace_id == workspace_id)

    row = db.execute(statement).one()
    return {
        "workspace_id": workspace_id,
        "acquisition_summary": {
            "scope": "WORKSPACE",
            "total": int(row.total or 0),
            "succeeded": int(row.succeeded or 0),
            "failed": int(row.failed or 0),
            "pending": int(row.pending or 0),
            "running": int(row.running or 0),
            "cancelled": int(row.cancelled or 0),
            "last_success_at": row.last_success_at,
        },
    }
