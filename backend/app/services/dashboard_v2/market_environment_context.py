"""Bounded, read-only Market Environment Context projection for Dashboard V2.

The projection deliberately separates platform-global catalogue/observation data,
GLOBAL dimension-state snapshots, and workspace-scoped acquisition runs. It does
not perform acquisition, recompute analytics, materialize states, or create claim
context snapshots.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import and_, case, func, or_, select, true
from sqlalchemy.orm import Session, load_only

from app.services.dashboard_v2.diagnostics import emit_event, timed_stage
from app.services.market_environment.models import (
    MarketEnvironmentAcquisitionRun,
    MarketEnvironmentConnector,
    MarketEnvironmentDataset,
    MarketEnvironmentDimension,
    MarketEnvironmentObservation,
    MarketEnvironmentRelease,
    MarketEnvironmentSeries,
    MarketEnvironmentSource,
    MarketEnvironmentState,
)


def _visible_source_condition(column: Any) -> Any:
    """Mirror the existing UI visibility rule without exposing hidden CBOE data."""
    normalized = func.upper(column)
    return and_(normalized != "CBOE", normalized.notlike(r"CBOE\_%", escape="\\"))


def _visible_dataset_condition(column: Any) -> Any:
    return func.upper(column) != "CBOE_LICENSED_VOLATILITY"


def _visible_series_condition(column: Any) -> Any:
    return func.upper(column).notlike(r"CBOE\_%", escape="\\")


def _as_nonnegative(value: Any) -> int:
    try:
        normalized = int(value or 0)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Market Environment aggregate returned a non-integer count.") from exc
    if normalized < 0:
        raise ValueError("Market Environment aggregate returned a negative count.")
    return normalized


def _is_later_timestamp(left: datetime | None, right: datetime | None) -> bool:
    """Compare source timestamps without assuming matching timezone awareness."""
    if left is None:
        return False
    if right is None:
        return True
    try:
        return left > right
    except TypeError:
        return left.replace(tzinfo=None) > right.replace(tzinfo=None)


def build_dashboard_market_environment_context(
    workspace_id: int,
    *,
    db: Session,
) -> dict[str, Any]:
    """Build one bounded Dashboard projection using six read-only SQL operations."""
    if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id < 1:
        raise ValueError("A positive integer workspace_id is required.")

    visible_sources = select(MarketEnvironmentSource.id).where(
        _visible_source_condition(MarketEnvironmentSource.source_code)
    )
    visible_datasets = select(MarketEnvironmentDataset.id).where(
        MarketEnvironmentDataset.source_id.in_(visible_sources),
        _visible_dataset_condition(MarketEnvironmentDataset.dataset_code),
    )
    # 1. Catalogue coverage in one SQL round-trip. Counts are explicitly
    # platform-global and do not represent a workspace entitlement population.
    with timed_stage("market_environment_context.catalogue_aggregation"):
        catalogue_row = db.execute(
            select(
                select(func.count(MarketEnvironmentDimension.dimension_code))
                .where(MarketEnvironmentDimension.enabled.is_(True))
                .scalar_subquery().label("enabled_dimensions"),
                select(func.count(MarketEnvironmentSource.id))
                .where(_visible_source_condition(MarketEnvironmentSource.source_code))
                .scalar_subquery().label("sources_total"),
                select(func.count(MarketEnvironmentSource.id))
                .where(
                    _visible_source_condition(MarketEnvironmentSource.source_code),
                    MarketEnvironmentSource.enabled.is_(True),
                )
                .scalar_subquery().label("sources_enabled"),
                select(func.count(MarketEnvironmentDataset.id))
                .where(
                    MarketEnvironmentDataset.source_id.in_(visible_sources),
                    _visible_dataset_condition(MarketEnvironmentDataset.dataset_code),
                )
                .scalar_subquery().label("datasets_total"),
                select(func.count(MarketEnvironmentDataset.id))
                .where(
                    MarketEnvironmentDataset.source_id.in_(visible_sources),
                    _visible_dataset_condition(MarketEnvironmentDataset.dataset_code),
                    MarketEnvironmentDataset.enabled.is_(True),
                )
                .scalar_subquery().label("datasets_enabled"),
                select(func.count(MarketEnvironmentSeries.id))
                .where(
                    MarketEnvironmentSeries.dataset_id.in_(visible_datasets),
                    _visible_series_condition(MarketEnvironmentSeries.series_code),
                )
                .scalar_subquery().label("series_total"),
                select(func.count(MarketEnvironmentSeries.id))
                .where(
                    MarketEnvironmentSeries.dataset_id.in_(visible_datasets),
                    _visible_series_condition(MarketEnvironmentSeries.series_code),
                    MarketEnvironmentSeries.enabled.is_(True),
                )
                .scalar_subquery().label("series_enabled"),
            )
        ).one()

    # 2. Connector presence and recorded-run status. This Dashboard deliberately
    # does not inspect credential metadata or environment values. Only aggregate
    # connector-state counts and historical acquisition outcomes are returned.
    with timed_stage("market_environment_context.provider_readiness"):
        provider_rows = db.execute(
            select(MarketEnvironmentSource, MarketEnvironmentConnector)
            .outerjoin(
                MarketEnvironmentConnector,
                MarketEnvironmentConnector.source_id == MarketEnvironmentSource.id,
            )
            .options(
                load_only(
                    MarketEnvironmentSource.id,
                    MarketEnvironmentSource.source_code,
                    MarketEnvironmentSource.source_name,
                    MarketEnvironmentSource.enabled,
                ),
                load_only(
                    MarketEnvironmentConnector.id,
                    MarketEnvironmentConnector.source_id,
                    MarketEnvironmentConnector.connector_code,
                    MarketEnvironmentConnector.enabled,
                    MarketEnvironmentConnector.last_success_at,
                    MarketEnvironmentConnector.last_failure_at,
                ),
            )
            .where(_visible_source_condition(MarketEnvironmentSource.source_code))
            .order_by(MarketEnvironmentSource.source_name, MarketEnvironmentConnector.connector_code)
        ).all()
        # Preserve the canonical deterministic source->connector mapping:
        # connector rows are ordered by code and the last row for each source wins.
        source_connectors: dict[str, tuple[MarketEnvironmentSource, MarketEnvironmentConnector | None]] = {}
        for source, connector in provider_rows:
            source_connectors[str(source.id)] = (source, connector)

        readiness_counts = {
            "connectors_configured": 0,
            "last_recorded_success": 0,
            "recent_failure": 0,
            "disabled": 0,
            "not_tested": 0,
            "not_configured": 0,
            "credential_readiness_not_assessed": len(source_connectors),
        }
        for source, connector in source_connectors.values():
            if connector is None:
                readiness_counts["not_configured"] += 1
                continue

            readiness_counts["connectors_configured"] += 1
            if not source.enabled or not connector.enabled:
                readiness_counts["disabled"] += 1
            elif _is_later_timestamp(connector.last_failure_at, connector.last_success_at):
                readiness_counts["recent_failure"] += 1
            elif connector.last_success_at is not None:
                readiness_counts["last_recorded_success"] += 1
            else:
                readiness_counts["not_tested"] += 1

    # 3. Current observation currency with the same visibility filters used by
    # the canonical Market Environment UI. No observation values are returned.
    with timed_stage("market_environment_context.observation_currency"):
        observation_row = db.execute(
            select(
                func.count(MarketEnvironmentObservation.id).label("current_observations"),
                func.count(func.distinct(MarketEnvironmentObservation.series_id)).label("series_with_observations"),
                func.max(MarketEnvironmentObservation.observation_period_start).label("latest_observation_period_start"),
                func.max(MarketEnvironmentObservation.observed_at).label("latest_observed_at"),
                func.max(MarketEnvironmentObservation.released_at).label("latest_released_at"),
                func.max(MarketEnvironmentObservation.vintage_date).label("latest_vintage_date"),
                func.max(MarketEnvironmentObservation.ingested_at).label("latest_ingested_at"),
            )
            .select_from(MarketEnvironmentObservation)
            .join(MarketEnvironmentSeries, MarketEnvironmentSeries.id == MarketEnvironmentObservation.series_id)
            .join(MarketEnvironmentDataset, MarketEnvironmentDataset.id == MarketEnvironmentSeries.dataset_id)
            .join(MarketEnvironmentSource, MarketEnvironmentSource.id == MarketEnvironmentDataset.source_id)
            .where(
                MarketEnvironmentObservation.is_current.is_(True),
                _visible_source_condition(MarketEnvironmentSource.source_code),
                _visible_dataset_condition(MarketEnvironmentDataset.dataset_code),
                _visible_series_condition(MarketEnvironmentSeries.series_code),
            )
        ).one()

    # 4. Source-release publication/vintage timeline. Releases with an explicit
    # dataset must match the owning source and remain inside the visible catalog.
    with timed_stage("market_environment_context.release_currency"):
        release_row = db.execute(
            select(
                func.count(MarketEnvironmentRelease.id).label("total_releases"),
                func.max(MarketEnvironmentRelease.published_at).label("latest_published_at"),
                func.max(MarketEnvironmentRelease.reference_period_end).label("latest_reference_period_end"),
                func.max(MarketEnvironmentRelease.vintage_date).label("latest_vintage_date"),
                func.max(MarketEnvironmentRelease.created_at).label("latest_recorded_at"),
            )
            .select_from(MarketEnvironmentRelease)
            .join(MarketEnvironmentSource, MarketEnvironmentSource.id == MarketEnvironmentRelease.source_id)
            .outerjoin(MarketEnvironmentDataset, MarketEnvironmentDataset.id == MarketEnvironmentRelease.dataset_id)
            .where(
                _visible_source_condition(MarketEnvironmentSource.source_code),
                or_(
                    MarketEnvironmentRelease.dataset_id.is_(None),
                    and_(
                        MarketEnvironmentDataset.source_id == MarketEnvironmentRelease.source_id,
                        _visible_dataset_condition(MarketEnvironmentDataset.dataset_code),
                    ),
                ),
            )
        ).one()

    # 5. Workspace acquisition history only. A global provider/catalogue row
    # must never be mistaken for a workspace-specific run or activity measure.
    with timed_stage("market_environment_context.workspace_acquisition"):
        acquisition_rows = db.execute(
            select(
                MarketEnvironmentAcquisitionRun.status,
                func.count(MarketEnvironmentAcquisitionRun.id).label("run_count"),
                func.max(
                    case(
                        (func.upper(MarketEnvironmentAcquisitionRun.status) == "SUCCEEDED", MarketEnvironmentAcquisitionRun.completed_at),
                        else_=None,
                    )
                ).label("last_success_at"),
                func.max(MarketEnvironmentAcquisitionRun.created_at).label("latest_run_created_at"),
            )
            .select_from(MarketEnvironmentAcquisitionRun)
            .join(MarketEnvironmentSource, MarketEnvironmentSource.id == MarketEnvironmentAcquisitionRun.source_id)
            .join(MarketEnvironmentDataset, MarketEnvironmentDataset.id == MarketEnvironmentAcquisitionRun.dataset_id)
            .where(
                MarketEnvironmentAcquisitionRun.requested_workspace_id == workspace_id,
                _visible_source_condition(MarketEnvironmentSource.source_code),
                _visible_dataset_condition(MarketEnvironmentDataset.dataset_code),
                MarketEnvironmentDataset.source_id == MarketEnvironmentSource.id,
            )
            .group_by(MarketEnvironmentAcquisitionRun.status)
        ).all()
        acquisition_counts: dict[str, int] = {}
        last_success_at = None
        latest_run_created_at = None
        for status, run_count, status_last_success_at, status_latest_created_at in acquisition_rows:
            normalized_status = str(status or "UNKNOWN").strip().upper() or "UNKNOWN"
            acquisition_counts[normalized_status] = _as_nonnegative(run_count)
            if status_last_success_at is not None:
                if last_success_at is None or status_last_success_at > last_success_at:
                    last_success_at = status_last_success_at
            if status_latest_created_at is not None:
                if latest_run_created_at is None or status_latest_created_at > latest_run_created_at:
                    latest_run_created_at = status_latest_created_at

    # 6. One latest GLOBAL snapshot for the complete enabled dimension view.
    # Ranking state rows independently per dimension creates a synthetic view
    # that silently combines different dates/methodology revisions. Select the
    # latest snapshot_id once, then outer-join its rows to the enabled catalogue.
    with timed_stage("market_environment_context.global_dimension_states"):
        latest_snapshot = (
            select(
                MarketEnvironmentState.snapshot_id.label("snapshot_id"),
                func.max(MarketEnvironmentState.as_of_date).label("as_of_date"),
                func.max(MarketEnvironmentState.generated_at).label("generated_at"),
                func.count(func.distinct(MarketEnvironmentState.dimension_code)).label("dimension_count"),
            )
            .select_from(MarketEnvironmentState)
            .join(
                MarketEnvironmentDimension,
                MarketEnvironmentDimension.dimension_code == MarketEnvironmentState.dimension_code,
            )
            .where(
                MarketEnvironmentState.scope_code == "GLOBAL",
                MarketEnvironmentDimension.enabled.is_(True),
            )
            .group_by(MarketEnvironmentState.snapshot_id)
            .order_by(
                func.max(MarketEnvironmentState.generated_at).desc(),
                func.max(MarketEnvironmentState.as_of_date).desc(),
                MarketEnvironmentState.snapshot_id.desc(),
            )
            .limit(1)
            .subquery()
        )
        dimension_rows = db.execute(
            select(
                MarketEnvironmentDimension,
                MarketEnvironmentState,
                latest_snapshot.c.snapshot_id,
                latest_snapshot.c.as_of_date,
                latest_snapshot.c.generated_at,
                latest_snapshot.c.dimension_count,
            )
            .select_from(MarketEnvironmentDimension)
            .outerjoin(latest_snapshot, true())
            .outerjoin(
                MarketEnvironmentState,
                and_(
                    MarketEnvironmentState.snapshot_id == latest_snapshot.c.snapshot_id,
                    MarketEnvironmentState.dimension_code == MarketEnvironmentDimension.dimension_code,
                    MarketEnvironmentState.scope_code == "GLOBAL",
                ),
            )
            .where(MarketEnvironmentDimension.enabled.is_(True))
            .order_by(MarketEnvironmentDimension.display_order, MarketEnvironmentDimension.dimension_code)
        ).all()

    dimension_states: list[dict[str, Any]] = []
    latest_snapshot_id = None
    latest_snapshot_as_of_date = None
    latest_snapshot_generated_at = None
    latest_snapshot_dimension_count = 0
    latest_snapshot_coherence_status = None
    for dimension, state, snapshot_id, snapshot_as_of_date, snapshot_generated_at, snapshot_dimension_count in dimension_rows:
        if latest_snapshot_id is None and snapshot_id is not None:
            latest_snapshot_id = str(snapshot_id)
            latest_snapshot_as_of_date = snapshot_as_of_date
            latest_snapshot_generated_at = snapshot_generated_at
            latest_snapshot_dimension_count = _as_nonnegative(snapshot_dimension_count)
        if state is not None and latest_snapshot_coherence_status is None:
            latest_snapshot_coherence_status = str(state.coherence_status) if state.coherence_status is not None else None
        dimension_states.append({
            "dimension_code": str(dimension.dimension_code),
            "display_name": str(dimension.display_name),
            "methodology_status": str(dimension.methodology_status or "NOT_REPORTED"),
            "has_current_global_state": state is not None,
            "state_label": str(state.state_label) if state is not None else None,
            "directional_state": str(state.directional_state) if state is not None else None,
            "confidence_band": str(state.confidence_band) if state is not None else None,
            # Legacy ME-STATE-1.0 snapshots used OBSERVED/NOT_ESTABLISHED as
            # proxies for freshness. Those are coverage facts, not freshness
            # assessments. Preserve future explicit states such as CURRENT/STALE.
            "freshness_status": (
                "NOT_ASSESSED"
                if state is not None and str(state.freshness_status or "").upper()
                in {"", "OBSERVED", "NOT_ESTABLISHED", "NOT_ASSESSED"}
                else str(state.freshness_status)
                if state is not None
                else None
            ),
            "coherence_status": str(state.coherence_status) if state is not None else None,
            "series_observed": _as_nonnegative(state.series_observed) if state is not None else None,
            "series_expected": _as_nonnegative(state.series_expected) if state is not None else None,
            "as_of_date": state.as_of_date if state is not None else None,
            "generated_at": state.generated_at if state is not None else None,
            "methodology_version": str(state.methodology_version) if state is not None else None,
        })

    with timed_stage("market_environment_context.projection_assembly"):
        catalogue = {
            "scope": "PLATFORM_GLOBAL",
            "enabled_dimensions": _as_nonnegative(catalogue_row.enabled_dimensions),
            "sources_total": _as_nonnegative(catalogue_row.sources_total),
            "sources_enabled": _as_nonnegative(catalogue_row.sources_enabled),
            "datasets_total": _as_nonnegative(catalogue_row.datasets_total),
            "datasets_enabled": _as_nonnegative(catalogue_row.datasets_enabled),
            "series_total": _as_nonnegative(catalogue_row.series_total),
            "series_enabled": _as_nonnegative(catalogue_row.series_enabled),
        }
        provider_readiness = {
            "scope": "PLATFORM_GLOBAL",
            "total_sources": len(source_connectors),
            **{key: _as_nonnegative(value) for key, value in readiness_counts.items()},
            "interpretation": "Connector presence and recorded acquisition history only. Credential readiness and live provider connectivity are not assessed.",
        }
        observation_currency = {
            "scope": "PLATFORM_GLOBAL",
            "current_observations": _as_nonnegative(observation_row.current_observations),
            "series_with_current_observations": _as_nonnegative(observation_row.series_with_observations),
            "latest_observation_period_start": observation_row.latest_observation_period_start,
            "latest_observed_at": observation_row.latest_observed_at,
            "latest_released_at": observation_row.latest_released_at,
            "latest_vintage_date": observation_row.latest_vintage_date,
            "latest_ingested_at": observation_row.latest_ingested_at,
        }
        release_currency = {
            "scope": "PLATFORM_GLOBAL",
            "total_releases": _as_nonnegative(release_row.total_releases),
            "latest_published_at": release_row.latest_published_at,
            "latest_reference_period_end": release_row.latest_reference_period_end,
            "latest_vintage_date": release_row.latest_vintage_date,
            "latest_recorded_at": release_row.latest_recorded_at,
        }
        total_runs = sum(acquisition_counts.values())
        workspace_acquisition = {
            "scope": "WORKSPACE",
            "workspace_id": workspace_id,
            "total_runs": _as_nonnegative(total_runs),
            "succeeded_runs": acquisition_counts.get("SUCCEEDED", 0),
            "failed_runs": acquisition_counts.get("FAILED", 0),
            "pending_runs": acquisition_counts.get("PENDING", 0),
            "running_runs": acquisition_counts.get("RUNNING", 0),
            "cancelled_runs": acquisition_counts.get("CANCELLED", 0),
            "status_counts": acquisition_counts,
            "last_success_at": last_success_at,
            "latest_run_created_at": latest_run_created_at,
        }
        enabled_dimension_count = len(dimension_states)
        represented_dimension_count = sum(1 for item in dimension_states if item["has_current_global_state"])
        global_dimension_states = {
            "scope": "GLOBAL",
            "enabled_dimensions": enabled_dimension_count,
            "dimensions_with_state": represented_dimension_count,
            "latest_snapshot_id": latest_snapshot_id,
            "latest_snapshot_as_of_date": latest_snapshot_as_of_date,
            "latest_snapshot_generated_at": latest_snapshot_generated_at,
            "snapshot_dimension_count": latest_snapshot_dimension_count,
            "snapshot_coherence_status": latest_snapshot_coherence_status,
            "snapshot_is_complete": bool(
                latest_snapshot_id is not None
                and enabled_dimension_count > 0
                and represented_dimension_count == enabled_dimension_count
            ),
            "states": dimension_states,
        }

    emit_event(
        "market_environment_context.projection_assembly",
        "projection_result",
        returned_count=len(dimension_states),
        row_count=len(source_connectors),
    )

    return {
        "workspace_id": workspace_id,
        "generated_at": datetime.now(timezone.utc),
        "catalogue": catalogue,
        "provider_readiness": provider_readiness,
        "observation_currency": observation_currency,
        "release_currency": release_currency,
        "global_dimension_states": global_dimension_states,
        "workspace_acquisition": workspace_acquisition,
        "governance_boundaries": {
            "universal_market_score": "NOT_PROVIDED",
            "causal_attribution": "NOT_ESTABLISHED",
            "regime_classification": "RESEARCH_GATED",
            "claim_scope_authority": "CLAIM_OPERATIONS",
            "provider_connectivity_basis": "RECORDED_ACQUISITION_ONLY",
        },
        "limitations": [
            "Catalogue, observation, release and dimension-state coverage is platform-global; it is not an institution-specific or workspace-specific market assessment.",
            "Dimension states are drawn from one latest persisted GLOBAL snapshot. Dimensions absent from that snapshot are not backfilled from older snapshots; no Dashboard state is calculated or materialized.",
            "Frequency-aware observation freshness is not assessed until expected update intervals are configured and an approved freshness methodology is implemented.",
            "Workspace acquisition counts include only runs whose requested_workspace_id matches this workspace.",
            "Credential readiness is not assessed by this Dashboard projection. A last recorded successful acquisition is historical evidence, not a live health check.",
            "No universal market score, causal attribution or regime classification is produced. Claim Operations remains authoritative for claim scope.",
            "This Dashboard is read-only. Acquisition execution, analytics recomputation, state materialization and claim-context creation remain in their owning workflows.",
        ],
    }
