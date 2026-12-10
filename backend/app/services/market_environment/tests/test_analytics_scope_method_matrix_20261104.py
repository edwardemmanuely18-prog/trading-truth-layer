"""Integration coverage for all registered Analytics methods and scopes.

Uses an isolated in-memory SQLite database. These tests exercise the same
AnalyticsTimelineService used by the production recompute endpoint.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import BigInteger, Column, Integer, Table, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from app.core.db import Base
from app.services.market_environment.models import (
    MarketEnvironmentAnalyticsBatch,
    MarketEnvironmentAnalyticsResult,
    MarketEnvironmentDataset,
    MarketEnvironmentDimension,
    MarketEnvironmentIndicator,
    MarketEnvironmentObservation,
    MarketEnvironmentSeries,
    MarketEnvironmentSource,
)
from app.services.market_environment.analytics.timeline_service import AnalyticsTimelineService


@compiles(BigInteger, "sqlite")
def _compile_bigint_for_sqlite(type_, compiler, **kw):  # pragma: no cover - SQLAlchemy dialect hook
    return "INTEGER"


# The production models reference platform-owned tables outside this domain.
for _table_name in ("workspaces", "users", "ucs_claims"):
    if _table_name not in Base.metadata.tables:
        Table(_table_name, Base.metadata, Column("id", Integer, primary_key=True))


METHODS = ("LEVEL", "ABSOLUTE_CHANGE", "PERCENT_CHANGE", "YEAR_OVER_YEAR")
SCOPES = ("LATEST", "SINGLE_PERIOD", "DATE_RANGE", "FULL_HISTORY")
SCHEMA_TABLE_NAMES = (
    "workspaces", "users", "market_environment_sources",
    "market_environment_dimensions", "market_environment_datasets",
    "market_environment_series", "market_environment_releases",
    "market_environment_acquisition_runs", "market_environment_observations",
    "market_environment_indicators", "market_environment_analytics_batches",
    "market_environment_analytics_results",
)


@pytest.fixture
def analytics_db():
    engine = create_engine("sqlite:///:memory:")
    schema_tables = [Base.metadata.tables[name] for name in SCHEMA_TABLE_NAMES]
    Base.metadata.create_all(engine, tables=schema_tables)
    session_factory = sessionmaker(bind=engine)
    db = session_factory()
    try:
        source = MarketEnvironmentSource(
            id="source-eia",
            source_code="EIA",
            source_name="U.S. Energy Information Administration",
            authority_class="GOVERNMENT_STATISTICAL_AUTHORITY",
            base_url="https://api.eia.gov/v2/",
            documentation_url="https://www.eia.gov/opendata/",
        )
        dimension = MarketEnvironmentDimension(
            dimension_code="COMMODITIES_SUPPLY",
            display_name="Commodities / Supply Conditions",
            description="Energy and commodity supply observations.",
            display_order=1,
        )
        db.add_all([source, dimension])
        db.flush()

        dataset = MarketEnvironmentDataset(
            id="dataset-eia-wti",
            source_id=source.id,
            dataset_code="EIA_ENERGY_MARKET_PRICES",
            dataset_name="EIA Energy Market Prices",
            default_frequency="DAILY",
        )
        db.add(dataset)
        db.flush()

        series = MarketEnvironmentSeries(
            id="series-eia-wti",
            dataset_id=dataset.id,
            series_code="EIA_WTI_SPOT",
            source_series_key="RWTC",
            series_name="Cushing Oklahoma WTI Spot Price FOB",
            dimension_code=dimension.dimension_code,
            producer_authority=source.source_name,
            native_unit="USD per barrel",
            frequency="DAILY",
            enabled=True,
        )
        db.add(series)
        db.flush()

        observations = [
            (1, date(2025, 1, 1), Decimal("100")),
            (2, date(2025, 2, 1), Decimal("110")),
            (3, date(2026, 1, 1), Decimal("120")),
            (4, date(2026, 2, 1), Decimal("132")),
            (5, date(2026, 2, 2), Decimal("134")),
        ]
        for observation_id, period, value in observations:
            db.add(MarketEnvironmentObservation(
                id=observation_id,
                series_id=series.id,
                observation_period_start=period,
                normalized_value=value,
                raw_value=value,
                unit="USD per barrel",
                source_value_text=str(value),
                source_value_hash=f"source-value-{observation_id}",
                canonical_observation_key=f"canonical-observation-{observation_id}",
                is_current=True,
                temporal_availability_basis="UNKNOWN",
                revision_number=1,
                raw_payload={},
            ))
        db.commit()
        yield db, series
    finally:
        db.close()
        Base.metadata.drop_all(engine, tables=schema_tables)
        engine.dispose()


def _scope_kwargs(scope: str) -> dict:
    if scope == "SINGLE_PERIOD":
        return {"target_period": date(2026, 2, 2)}
    if scope == "DATE_RANGE":
        return {"start_date": date(2026, 1, 1), "end_date": date(2026, 2, 2)}
    return {}


def _expected_periods(scope: str) -> list[date]:
    if scope in {"LATEST", "SINGLE_PERIOD"}:
        return [date(2026, 2, 2)]
    if scope == "DATE_RANGE":
        return [date(2026, 1, 1), date(2026, 2, 1), date(2026, 2, 2)]
    return [
        date(2025, 1, 1), date(2025, 2, 1), date(2026, 1, 1),
        date(2026, 2, 1), date(2026, 2, 2),
    ]


def _expected_statuses(method: str, scope: str) -> list[str]:
    periods = _expected_periods(scope)
    if method == "LEVEL":
        return ["COMPUTED"] * len(periods)
    if method in {"ABSOLUTE_CHANGE", "PERCENT_CHANGE"}:
        if scope == "FULL_HISTORY":
            return ["INSUFFICIENT_HISTORY", "COMPUTED", "COMPUTED", "COMPUTED", "COMPUTED"]
        return ["COMPUTED"] * len(periods)
    if scope == "FULL_HISTORY":
        return [
            "INSUFFICIENT_COMPARISON_HISTORY",
            "INSUFFICIENT_COMPARISON_HISTORY",
            "COMPUTED", "COMPUTED", "COMPUTED",
        ]
    return ["COMPUTED"] * len(periods)


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("scope", SCOPES)
def test_each_registered_method_executes_each_supported_scope(analytics_db, method, scope):
    db, series = analytics_db
    service = AnalyticsTimelineService(db)

    batch = service.recompute(
        workspace_id=1,
        requested_by_user_id=7,
        series_ids=[series.id],
        indicator_code=method,
        calculation_scope=scope,
        comparison_basis="REGISTERED_METHOD_DEFAULT",
        idempotency_key=f"matrix-{method}-{scope}",
        **_scope_kwargs(scope),
    )

    rows = db.query(MarketEnvironmentAnalyticsResult).filter_by(batch_id=batch.id).order_by(
        MarketEnvironmentAnalyticsResult.batch_sequence
    ).all()
    expected_periods = _expected_periods(scope)
    expected_statuses = _expected_statuses(method, scope)

    assert batch.status == ("COMPLETED" if all(x == "COMPUTED" for x in expected_statuses) else "COMPLETED_WITH_SKIPS")
    assert batch.methodology_version.endswith("1.1")
    assert batch.execution_engine_version == "ME-ANALYTICS-ENGINE-1.0"
    assert [row.observation_period_start for row in rows] == expected_periods
    assert [row.result_status for row in rows] == expected_statuses
    assert batch.periods_evaluated == len(expected_periods)
    assert batch.outputs_computed == expected_statuses.count("COMPUTED")
    assert batch.outputs_persisted == expected_statuses.count("COMPUTED")
    assert batch.outputs_skipped == len(expected_statuses) - expected_statuses.count("COMPUTED")
    assert db.query(MarketEnvironmentIndicator).count() == expected_statuses.count("COMPUTED")

    for row in rows:
        assert row.methodology_metadata["calculation_scope"] == scope
        assert row.methodology_metadata["calculation_basis"] == "CURRENT_CANONICAL_HISTORY"
        assert row.methodology_metadata["point_in_time_eligibility"] == "NOT_ASSESSED"
        assert row.direction == "NOT_ASSESSED"
        assert isinstance(row.input_observation_ids, list)
        assert isinstance(row.input_snapshot, list)
        assert row.methodology_metadata.get("input_snapshot_hash")

    # For a historical date range, the first target period may legitimately
    # depend on a pre-range observation; that input is retained as provenance.
    if scope == "DATE_RANGE" and method in {"ABSOLUTE_CHANGE", "PERCENT_CHANGE"}:
        assert rows[0].observation_period_start == date(2026, 1, 1)
        assert rows[0].comparison_period_start == date(2025, 2, 1)
        assert rows[0].input_observation_ids == [2, 3]

    # The single-period mode is exact: it must not substitute a nearby period.
    if scope == "SINGLE_PERIOD":
        assert rows[0].observation_period_start == date(2026, 2, 2)
        assert rows[0].input_observation_ids[-1] == 5

    if method == "YEAR_OVER_YEAR" and scope in {"LATEST", "SINGLE_PERIOD"}:
        assert rows[0].comparison_period_start == date(2025, 2, 1)
        assert rows[0].input_observation_ids == [2, 5]

    if method == "YEAR_OVER_YEAR" and scope == "DATE_RANGE":
        assert [row.comparison_period_start for row in rows] == [
            date(2025, 1, 1), date(2025, 2, 1), date(2025, 2, 1)
        ]


def test_single_period_missing_exact_target_is_skipped_not_nearest_matched(analytics_db):
    db, series = analytics_db
    batch = AnalyticsTimelineService(db).recompute(
        workspace_id=1,
        requested_by_user_id=7,
        series_ids=[series.id],
        indicator_code="LEVEL",
        calculation_scope="SINGLE_PERIOD",
        target_period=date(2026, 2, 3),
    )
    result = db.query(MarketEnvironmentAnalyticsResult).filter_by(batch_id=batch.id).one()
    assert result.result_status == "NO_OBSERVATION_FOR_TARGET_PERIOD"
    assert result.reason_code == "NO_OBSERVATION_FOR_TARGET_PERIOD"
    assert result.observation_period_start == date(2026, 2, 3)
    assert batch.outputs_persisted == 0


def test_repeat_request_is_idempotent_and_identical_new_batch_reuses_indicators(analytics_db):
    db, series = analytics_db
    service = AnalyticsTimelineService(db)
    request = dict(
        workspace_id=1,
        requested_by_user_id=7,
        series_ids=[series.id],
        indicator_code="PERCENT_CHANGE",
        calculation_scope="DATE_RANGE",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 2, 2),
        comparison_basis="REGISTERED_METHOD_DEFAULT",
        idempotency_key="repeatable-historical-request",
    )
    first = service.recompute(**request)
    duplicate = service.recompute(**request)
    assert duplicate.id == first.id
    assert db.query(MarketEnvironmentAnalyticsBatch).count() == 1
    assert db.query(MarketEnvironmentIndicator).count() == 3

    request["idempotency_key"] = None
    repeated = service.recompute(**request)
    assert repeated.outputs_computed == 3
    assert repeated.outputs_persisted == 0
    assert repeated.outputs_reused == 3
    assert db.query(MarketEnvironmentIndicator).count() == 3


def test_persisted_indicator_page_total_counts_records_not_distinct_series(analytics_db):
    db, series = analytics_db

    # Recreate the screenshot scenario: 11 persisted outputs across two series.
    ofr_source = MarketEnvironmentSource(
        id="source-ofr",
        source_code="OFR",
        source_name="U.S. Office of Financial Research",
        authority_class="GOVERNMENT_STATISTICAL_AUTHORITY",
        base_url="https://data.financialresearch.gov/v1/",
        documentation_url="https://www.financialresearch.gov/data/",
    )
    db.add(ofr_source)
    db.flush()
    ofr_dataset = MarketEnvironmentDataset(
        id="dataset-ofr-repo",
        source_id=ofr_source.id,
        dataset_code="OFR_FUNDING_LIQUIDITY",
        dataset_name="OFR Short-Term Funding Monitor",
        default_frequency="DAILY",
    )
    db.add(ofr_dataset)
    db.flush()
    ofr_series = MarketEnvironmentSeries(
        id="series-ofr-repo",
        dataset_id=ofr_dataset.id,
        series_code="OFR_REPO_DVP_TERM_GT30_PRELIM",
        source_series_key="REPO-DVP_AR_G30-P",
        series_name="DVP Service Average Rate: Term, Greater Than 30 Days (Preliminary)",
        dimension_code=series.dimension_code,
        producer_authority=ofr_source.source_name,
        native_unit="Percent",
        frequency="DAILY",
        enabled=True,
    )
    db.add(ofr_series)
    db.flush()

    records = []
    for idx in range(11):
        owner = series if idx < 2 else ofr_series
        records.append(MarketEnvironmentIndicator(
            series_id=owner.id,
            dimension_code=owner.dimension_code,
            indicator_code="LEVEL" if idx < 2 else "ABSOLUTE_CHANGE",
            methodology_version="ME-LEVEL-1.1" if idx < 2 else "ME-CHANGE-1.1",
            observation_period_start=date(2026, 1, 1) + timedelta(days=idx),
            indicator_value=Decimal("100") + idx,
            unit=owner.native_unit,
            direction="NOT_ASSESSED",
            result_status="COMPUTED",
            input_observation_ids=[idx + 1],
            input_fingerprint=f"test-indicator-fingerprint-{idx}",
            methodology_metadata={"batch_id": f"batch-{idx}"},
        ))
    db.add_all(records)
    db.commit()

    # Mirror the route's paged indicator aggregation: count individual joined
    # indicator rows, not distinct series. Three? No: eleven records belong to
    # exactly two series, matching the two EIA outputs plus nine OFR outputs.
    from sqlalchemy import func, select

    query = (
        select(MarketEnvironmentIndicator, MarketEnvironmentSeries, MarketEnvironmentDataset, MarketEnvironmentSource)
        .join(MarketEnvironmentSeries, MarketEnvironmentSeries.id == MarketEnvironmentIndicator.series_id)
        .outerjoin(MarketEnvironmentDataset, MarketEnvironmentDataset.id == MarketEnvironmentSeries.dataset_id)
        .outerjoin(MarketEnvironmentSource, MarketEnvironmentSource.id == MarketEnvironmentDataset.source_id)
    )
    total_records = int(db.execute(
        select(func.count()).select_from(query.order_by(None).subquery())
    ).scalar_one())
    distinct_series = int(db.execute(
        select(func.count(func.distinct(MarketEnvironmentIndicator.series_id)))
    ).scalar_one())

    assert total_records == 11
    assert total_records == db.query(MarketEnvironmentIndicator).count()
    assert distinct_series == 2
