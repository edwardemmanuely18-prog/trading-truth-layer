from uuid import uuid4
from datetime import datetime, timezone

from sqlalchemy import select

from app.services.market_environment.models import (
    MarketEnvironmentDimension,
    MarketEnvironmentSeries,
    MarketEnvironmentObservation,
    MarketEnvironmentRelease,
    MarketEnvironmentState,
)
from app.services.market_environment.state.environment_state_engine import EnvironmentStateEngine
from app.services.market_environment.normalization.vintages import (
    latest_available_observations,
    attach_linked_release_timing,
)
from app.services.market_environment.context.market_scope import (
    normalize_scope_descriptor,
    series_is_applicable_to_scope,
    scope_code_for_descriptor,
)


class EnvironmentSnapshotService:
    """Materialize immutable dimension states for an explicit canonical market scope."""

    def __init__(self, db):
        self.db = db
        self.engine = EnvironmentStateEngine()

    def create_snapshot(
        self,
        *,
        scope_code="GLOBAL",
        as_of_date=None,
        scope_descriptor=None,
        dimension_codes=None,
        contemporaneous=False,
    ):
        generated_at = datetime.now(timezone.utc)
        effective_date = as_of_date or generated_at.date()
        if effective_date > generated_at.date():
            raise ValueError(
                f"A dimension-state snapshot cannot be materialized for a future date. "
                f"Latest supported as-of date is {generated_at.date().isoformat()} UTC."
            )
        if contemporaneous and effective_date != generated_at.date():
            raise ValueError(
                "Contemporaneous state materialization must use the current UTC date. "
                "Historical as-of dates cannot be backdated by this operation."
            )
        if scope_descriptor is None:
            if scope_code != "GLOBAL":
                raise ValueError(
                    "Scoped state snapshots must be materialized from a canonical claim scope; "
                    "a caller-supplied scope code is not sufficient."
                )
            scope_descriptor = normalize_scope_descriptor({})
        else:
            scope_descriptor = normalize_scope_descriptor(scope_descriptor)
            if scope_code_for_descriptor(scope_descriptor) != scope_code:
                raise ValueError("The supplied scope code does not match the canonical scope descriptor.")
        if (scope_code == "GLOBAL") != (scope_descriptor["scope_type"] == "GLOBAL"):
            raise ValueError("The supplied scope descriptor type does not match its canonical scope fields.")

        requested_dimensions = {str(code).strip().upper() for code in (dimension_codes or []) if str(code).strip()}
        dimension_query = select(MarketEnvironmentDimension).where(
            MarketEnvironmentDimension.enabled.is_(True)
        )
        if requested_dimensions:
            dimension_query = dimension_query.where(
                MarketEnvironmentDimension.dimension_code.in_(requested_dimensions)
            )
        dimensions = self.db.execute(
            dimension_query.order_by(MarketEnvironmentDimension.display_order)
        ).scalars().all()
        if not dimensions:
            raise ValueError("No enabled claim-relevant Market Environment dimensions are available for this scope.")

        dimension_codes_effective = {dimension.dimension_code for dimension in dimensions}
        all_series = self.db.execute(
            select(MarketEnvironmentSeries).where(MarketEnvironmentSeries.enabled.is_(True))
        ).scalars().all()
        candidate_series = [row for row in all_series if row.dimension_code in dimension_codes_effective]
        if scope_code != "GLOBAL":
            series_rows = [
                row for row in candidate_series
                if series_is_applicable_to_scope(row, scope_descriptor)
            ]
        else:
            series_rows = candidate_series

        if scope_code != "GLOBAL" and not series_rows:
            raise ValueError(
                "No enabled series has an explicit market-scope applicability profile for this claim scope. "
                "Add reviewed series_metadata.market_scope mappings before materializing scoped states."
            )

        series_ids = [row.id for row in series_rows]
        raw_rows = (
            self.db.execute(
                select(MarketEnvironmentObservation).where(
                    MarketEnvironmentObservation.series_id.in_(series_ids),
                    MarketEnvironmentObservation.is_current.is_(True),
                    MarketEnvironmentObservation.observation_period_start <= effective_date,
                )
            ).scalars().all()
            if series_ids
            else []
        )
        release_ids = {row.release_id for row in raw_rows if row.release_id}
        releases = (
            self.db.execute(
                select(MarketEnvironmentRelease).where(MarketEnvironmentRelease.id.in_(release_ids))
            ).scalars().all()
            if release_ids else []
        )
        release_by_id = {row.id: row for row in releases}
        attach_linked_release_timing(raw_rows, release_by_id)
        eligible, temporal_counts = latest_available_observations(raw_rows, effective_date)
        observations_by_series = {series.id: [] for series in series_rows}
        for observation in eligible:
            observations_by_series.setdefault(observation.series_id, []).append(observation)

        result = self.engine.evaluate(
            dimensions,
            series_rows,
            observations_by_series,
            scope_code=scope_code,
            as_of_date=effective_date,
        )
        snapshot_id = str(uuid4())
        result["generated_at"] = generated_at.isoformat()
        result["temporal_eligibility"] = temporal_counts
        result["scope_descriptor"] = scope_descriptor
        result["dimension_count"] = len(result["dimensions"])
        result["state_record_count"] = len(result["dimensions"])

        canonical_series_by_dimension = {}
        for series in candidate_series:
            canonical_series_by_dimension.setdefault(series.dimension_code, []).append(series)

        mapping_summary = {"dimensions_total": len(dimensions), "dimensions_with_applicable_series": 0,
                           "dimensions_without_applicable_series": 0, "canonical_series_total": len(candidate_series),
                           "applicable_series_total": len(series_rows)}
        for item in result["dimensions"]:
            dimension_series = [series for series in series_rows if series.dimension_code == item["dimension_code"]]
            canonical_dimension_series = canonical_series_by_dimension.get(item["dimension_code"], [])
            applicable_ids = {series.id for series in dimension_series}
            unmapped_series_codes = [
                series.series_code for series in canonical_dimension_series
                if series.id not in applicable_ids
            ]
            scope_mapping = {
                "policy": "EXPLICIT_SERIES_MARKET_SCOPE_V1" if scope_code != "GLOBAL" else "GLOBAL_ALL_ENABLED_SERIES_V1",
                "status": "MAPPED" if dimension_series else ("NO_APPLICABLE_SERIES" if canonical_dimension_series else "NO_ENABLED_SERIES"),
                "canonical_series_count": len(canonical_dimension_series),
                "applicable_series_count": len(dimension_series),
                "unmapped_series_codes": unmapped_series_codes,
            }
            if dimension_series:
                mapping_summary["dimensions_with_applicable_series"] += 1
            else:
                mapping_summary["dimensions_without_applicable_series"] += 1
            lineage = {
                "series_ids": [series.id for series in dimension_series],
                "input_observation_ids": [
                    observation.id
                    for series in dimension_series
                    for observation in observations_by_series.get(series.id, [])
                ],
                "as_of_date": effective_date.isoformat(),
                "generated_at": generated_at.isoformat(),
                "scope_code": scope_code,
                "scope_descriptor": result["scope_descriptor"],
                "scope_mapping_policy": scope_mapping["policy"],
                "vintage_policy": "SOURCE_VINTAGE_OR_RELEASE_TIMESTAMP_ONLY",
            }
            payload = {
                **item,
                "snapshot_id": snapshot_id,
                "scope_code": scope_code,
                "scope_descriptor": result["scope_descriptor"],
                "generated_at": generated_at.isoformat(),
                "temporal_eligibility": temporal_counts,
                "scope_mapping": scope_mapping,
            }
            self.db.add(
                MarketEnvironmentState(
                    id=str(uuid4()),
                    snapshot_id=snapshot_id,
                    scope_code=scope_code,
                    as_of_date=effective_date,
                    dimension_code=item["dimension_code"],
                    state_label=item["state_label"],
                    directional_state=item["directional_state"],
                    confidence_band=item["confidence_band"],
                    series_observed=item["series_observed"],
                    series_expected=item["series_expected"],
                    freshness_status=item["freshness_status"],
                    coherence_status=result["coherence"]["status"],
                    methodology_version=result["methodology_version"],
                    lineage=lineage,
                    state_payload=payload,
                    generated_at=generated_at,
                )
            )

        result["scope_mapping_summary"] = mapping_summary

        # Keep the state rows and any route-level audit record in one transaction.
        self.db.flush()
        result["snapshot_id"] = snapshot_id
        return result
