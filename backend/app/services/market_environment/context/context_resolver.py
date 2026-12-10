from datetime import datetime, time, timezone

from sqlalchemy import select, desc, and_, or_

from app.services.market_environment.models import (
    MarketEnvironmentDimension,
    MarketEnvironmentState,
    MarketEnvironmentObservation,
    MarketEnvironmentSeries,
    MarketEnvironmentDataset,
    MarketEnvironmentSource,
    MarketEnvironmentRelease,
)
from app.services.market_environment.normalization.vintages import latest_available_observations, attach_linked_release_timing
from app.services.market_environment.context.market_scope import scope_identity


OBSERVATION_REFERENCE_SCHEMA_VERSION = 2
STATE_REFERENCE_SCHEMA_VERSION = 2


def claim_period_observation_filter(period_start, period_end):
    """Select in-window reference periods and older reference periods released in-window."""
    window_start = datetime.combine(period_start, time.min, tzinfo=timezone.utc)
    window_end = datetime.combine(period_end, time.max, tzinfo=timezone.utc)
    in_scope_period = and_(
        MarketEnvironmentObservation.observation_period_start >= period_start,
        MarketEnvironmentObservation.observation_period_start <= period_end,
    )
    linked_release_in_scope = select(MarketEnvironmentRelease.id).where(
        MarketEnvironmentRelease.id == MarketEnvironmentObservation.release_id,
        or_(
            and_(
                MarketEnvironmentRelease.vintage_date >= period_start,
                MarketEnvironmentRelease.vintage_date <= period_end,
            ),
            and_(
                MarketEnvironmentRelease.published_at >= window_start,
                MarketEnvironmentRelease.published_at <= window_end,
            ),
        ),
    )
    released_during_scope = or_(
        and_(
            MarketEnvironmentObservation.vintage_date >= period_start,
            MarketEnvironmentObservation.vintage_date <= period_end,
        ),
        and_(
            MarketEnvironmentObservation.released_at >= window_start,
            MarketEnvironmentObservation.released_at <= window_end,
        ),
        MarketEnvironmentObservation.release_id.in_(linked_release_in_scope),
    )
    return or_(in_scope_period, released_during_scope), window_end


def _iso(value):
    return value.isoformat() if value is not None else None


def serialize_observation_reference(
    observation,
    series=None,
    dimension=None,
    dataset=None,
    source=None,
    release=None,
):
    """Create a self-describing, immutable observation reference for a claim snapshot."""
    value = observation.normalized_value
    if value is None:
        value = observation.raw_value
    effective_vintage = observation.vintage_date or (release.vintage_date if release else None)
    effective_release_timestamp = observation.released_at or (release.published_at if release else None)
    effective_basis = (
        "SOURCE_VINTAGE" if effective_vintage is not None
        else "SOURCE_RELEASE_TIMESTAMP" if effective_release_timestamp is not None
        else observation.temporal_availability_basis
    )
    evidence_timestamp_source = (
        "OBSERVATION" if observation.vintage_date is not None or observation.released_at is not None
        else "LINKED_RELEASE" if effective_vintage is not None or effective_release_timestamp is not None
        else "NOT_ESTABLISHED"
    )
    return {
        "observation_id": observation.id,
        "series_id": observation.series_id,
        "dimension_code": dimension.dimension_code if dimension else (series.dimension_code if series else None),
        "dimension_name": dimension.display_name if dimension else None,
        "series_code": series.series_code if series else None,
        "series_name": series.series_name if series else None,
        "source_series_key": series.source_series_key if series else None,
        "provider_code": source.source_code if source else None,
        "provider_name": source.source_name if source else None,
        "producer_authority": (series.producer_authority if series else None)
        or (source.producer_authority if source else None),
        "dataset_code": dataset.dataset_code if dataset else None,
        "dataset_name": dataset.dataset_name if dataset else None,
        "frequency": (series.frequency if series else None)
        or (dataset.default_frequency if dataset else None),
        "seasonal_adjustment": series.seasonal_adjustment if series else None,
        "period": _iso(observation.observation_period_start),
        "period_end": _iso(observation.observation_period_end),
        "observed_at": _iso(observation.observed_at),
        "value": str(value) if value is not None else None,
        "unit": observation.unit or (series.native_unit if series else None),
        "vintage_date": _iso(observation.vintage_date),
        "released_at": _iso(observation.released_at),
        "temporal_availability_basis": effective_basis,
        "evidence_timestamp_source": evidence_timestamp_source,
        "revision_number": observation.revision_number,
        "release_id": release.id if release else observation.release_id,
        "release_name": release.release_name if release else None,
        "release_published_at": _iso(release.published_at) if release else None,
        "release_vintage_date": _iso(release.vintage_date) if release else None,
    }


class ClaimMarketContextResolver:
    def __init__(self, db):
        self.db = db

    def resolve(self, claim_context, relevance):
        if not claim_context.period_start or not claim_context.period_end:
            return {
                "status": "SCOPE_PERIOD_NOT_ESTABLISHED",
                "dimensions": [], "observations": [], "states": [],
                "observation_reference_schema_version": OBSERVATION_REFERENCE_SCHEMA_VERSION,
                "state_reference_schema_version": STATE_REFERENCE_SCHEMA_VERSION,
                "temporal_eligibility": {"eligible": 0, "unknown": 0, "future": 0},
                "scope_resolution": {"status": "NOT_EVALUATED", "global_fallback_used": False},
                "limitations": ["Canonical claim scope does not establish both period boundaries."],
            }
        if relevance["status"] != "RESOLVED":
            return {
                "status": "RELEVANCE_NOT_RESOLVED",
                "dimensions": [], "observations": [], "states": [],
                "observation_reference_schema_version": OBSERVATION_REFERENCE_SCHEMA_VERSION,
                "state_reference_schema_version": STATE_REFERENCE_SCHEMA_VERSION,
                "temporal_eligibility": {"eligible": 0, "unknown": 0, "future": 0},
                "scope_resolution": {"status": "NOT_EVALUATED", "global_fallback_used": False},
                "limitations": relevance["limitations"],
            }

        codes = relevance["dimension_codes"]
        scope_code, scope_descriptor = scope_identity(claim_context)
        dimensions = self.db.execute(
            select(MarketEnvironmentDimension).where(
                MarketEnvironmentDimension.dimension_code.in_(codes),
                MarketEnvironmentDimension.enabled.is_(True),
            )
        ).scalars().all()
        series = self.db.execute(
            select(MarketEnvironmentSeries).where(
                MarketEnvironmentSeries.dimension_code.in_(codes),
                MarketEnvironmentSeries.enabled.is_(True),
            )
        ).scalars().all()
        series_ids = [row.id for row in series]
        series_by_id = {row.id: row for row in series}
        dimension_by_code = {row.dimension_code: row for row in dimensions}
        period_filter, window_end = claim_period_observation_filter(
            claim_context.period_start, claim_context.period_end
        )

        raw_rows = (
            self.db.execute(
                select(MarketEnvironmentObservation).where(
                    MarketEnvironmentObservation.series_id.in_(series_ids),
                    MarketEnvironmentObservation.is_current.is_(True),
                    period_filter,
                )
            ).scalars().all()
            if series_ids else []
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
        observations, temporal_counts = latest_available_observations(
            raw_rows, claim_context.period_end
        )

        dataset_ids = {row.dataset_id for row in series if row.dataset_id}
        datasets = (
            self.db.execute(
                select(MarketEnvironmentDataset).where(MarketEnvironmentDataset.id.in_(dataset_ids))
            ).scalars().all()
            if dataset_ids else []
        )
        dataset_by_id = {row.id: row for row in datasets}
        source_ids = {row.source_id for row in datasets if row.source_id}
        sources = (
            self.db.execute(
                select(MarketEnvironmentSource).where(MarketEnvironmentSource.id.in_(source_ids))
            ).scalars().all()
            if source_ids else []
        )
        source_by_id = {row.id: row for row in sources}
        serialized_observations = []
        for observation in observations:
            selected_series = series_by_id.get(observation.series_id)
            selected_dimension = dimension_by_code.get(selected_series.dimension_code) if selected_series else None
            selected_dataset = dataset_by_id.get(selected_series.dataset_id) if selected_series else None
            selected_source = source_by_id.get(selected_dataset.source_id) if selected_dataset else None
            selected_release = release_by_id.get(observation.release_id)
            serialized_observations.append(
                serialize_observation_reference(
                    observation, selected_series, selected_dimension,
                    selected_dataset, selected_source, selected_release,
                )
            )

        # Exact canonical scope matching only. A scoped claim never inherits GLOBAL states.
        candidate_state_rows = self.db.execute(
            select(MarketEnvironmentState).where(
                MarketEnvironmentState.scope_code == scope_code,
                MarketEnvironmentState.dimension_code.in_(codes),
                MarketEnvironmentState.as_of_date <= claim_context.period_end,
                MarketEnvironmentState.generated_at <= window_end,
            ).order_by(
                desc(MarketEnvironmentState.as_of_date),
                desc(MarketEnvironmentState.generated_at),
                desc(MarketEnvironmentState.snapshot_id),
                MarketEnvironmentState.dimension_code.asc(),
            )
        ).scalars().all()

        # State references must come from one immutable snapshot. Selecting the
        # latest row independently per dimension could mix states generated by
        # different snapshots or methodologies.
        selected_state_snapshot_id = (
            candidate_state_rows[0].snapshot_id if candidate_state_rows else None
        )
        state_rows = [
            row for row in candidate_state_rows
            if row.snapshot_id == selected_state_snapshot_id
        ] if selected_state_snapshot_id else []
        state_by_dimension = {}
        for state in state_rows:
            state_by_dimension.setdefault(state.dimension_code, state)

        missing_state_dimensions = [
            code for code in codes if code not in state_by_dimension
        ]
        state_references = [
            {
                "id": state.id,
                "snapshot_id": state.snapshot_id,
                "scope_code": state.scope_code,
                "dimension_code": state.dimension_code,
                "dimension_name": (
                    dimension_by_code[state.dimension_code].display_name
                    if state.dimension_code in dimension_by_code else None
                ),
                "as_of_date": state.as_of_date.isoformat(),
                "generated_at": _iso(state.generated_at),
                "state_label": state.state_label,
                "directional_state": state.directional_state,
                "confidence_band": state.confidence_band,
                "series_observed": state.series_observed,
                "series_expected": state.series_expected,
                "freshness_status": state.freshness_status,
                "coherence_status": state.coherence_status,
                "methodology_version": state.methodology_version,
                "scope_mapping": (getattr(state, "state_payload", None) or {}).get("scope_mapping"),
            }
            for state in state_by_dimension.values()
        ]

        limitations = [
            "Observations are selected when their reference period falls within claim scope or their source vintage/publication falls within that scope.",
            "Only source-vintage or source-release-timestamped observations demonstrably available by the claim-period end are selected.",
            "Precomputed environment states must have been generated by the claim-period end; later backfills are not represented as contemporaneous snapshots.",
            "Observations with unknown publication/vintage timing are counted but excluded from point-in-time context; ingestion time is never used as a substitute.",
            "Market observations provide context; they do not establish the claim or causal attribution.",
            "Unobserved series and unavailable licensed data remain explicit.",
            "Environment-state references require an exact canonical market-scope match; GLOBAL states are not substituted for scoped claims.",
        ]
        if missing_state_dimensions:
            limitations.append(
                ("The latest exact-scope environment-state snapshot is partial. No state reference was resolved for: "
                 if state_by_dimension else "No contemporaneous environment-state reference was resolved for: ")
                + ", ".join(missing_state_dimensions)
                + ". Verify that the exact scope profile was mapped and materialized before the claim-period cutoff."
            )

        return {
            "status": "AVAILABLE" if observations else "NO_POINT_IN_TIME_ELIGIBLE_OBSERVATIONS",
            "dimensions": [
                {"code": dimension.dimension_code, "name": dimension.display_name}
                for dimension in dimensions
            ],
            "observations": serialized_observations,
            "observation_reference_schema_version": OBSERVATION_REFERENCE_SCHEMA_VERSION,
            "states": state_references,
            "state_reference_schema_version": STATE_REFERENCE_SCHEMA_VERSION,
            "scope_resolution": {
                "status": (
                    "NO_EXACT_SCOPE_STATE" if not state_by_dimension
                    else "MATCHED" if not missing_state_dimensions
                    else "PARTIALLY_MATCHED"
                ),
                "requested_scope_code": scope_code,
                "scope_type": scope_descriptor["scope_type"],
                "scope_descriptor": scope_descriptor,
                "matched_dimension_codes": list(state_by_dimension),
                "missing_dimension_codes": missing_state_dimensions,
                "matched_snapshot_id": selected_state_snapshot_id,
                "matched_snapshot_generated_at": (
                    _iso(state_rows[0].generated_at) if state_rows else None
                ),
                "matched_snapshot_as_of_date": (
                    state_rows[0].as_of_date.isoformat() if state_rows else None
                ),
                "global_fallback_used": False,
            },
            "temporal_eligibility": temporal_counts,
            "limitations": limitations,
        }
