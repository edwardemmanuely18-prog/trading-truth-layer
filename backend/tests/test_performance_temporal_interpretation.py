from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.services.performance_v2.models import (
    PerformanceContext,
    PerformanceScope,
)
from app.services.performance_v2.performance_engine import TradingPerformanceEngine
from app.services.performance_v2.registry_adapter import TPSRegistryAdapter
from app.services.performance_v2.temporal_interpretation import (
    analyze_temporal_evidence,
    extract_temporal_descriptor,
    normalize_temporal_value,
)


def _scope(*, claim_type: str = "TRADING") -> PerformanceScope:
    return PerformanceScope(
        workspace_id=1,
        claim_schema_id=53,
        period_start=datetime(2026, 10, 1, tzinfo=timezone.utc),
        period_end=datetime(2026, 10, 31, 23, 59, 59, tzinfo=timezone.utc),
        metadata={"claim_type": claim_type},
    )


def _mapped_series_point(
    evidence_id: str,
    value: float,
    observed_at: str,
    *,
    semantic: str = "PORTFOLIO_EQUITY_SERIES",
    series_id: str = "portfolio-1",
) -> dict:
    return {
        "canonical_evidence_id": evidence_id,
        "source_evidence_id": evidence_id,
        "evidence_type": semantic,
        "observation_value": value,
        "observation_time": observed_at,
        "observation_unit": "USD" if "EQUITY" in semantic else "RATIO",
        "currency": "USD" if "EQUITY" in semantic else None,
        "quantity_dimension": "MONETARY" if "EQUITY" in semantic else "RATIO",
        "series_id": series_id,
        "metadata": {
            "source_native_projection": {
                "mapping_status": "APPROVED",
                "mapping_version": "1.0.0",
                "mapping_fingerprint": "approved-fingerprint",
                "target_semantic_type": semantic,
                "domain_views": ("TPS", "TRADING"),
                "claim_types": ("TRADING",),
            }
        },
    }


def _source_metric_record(evidence_id: str, value: float) -> dict:
    return {
        "canonical_evidence_id": evidence_id,
        "evidence_id": evidence_id,
        "evidence_type": "SOURCE_METRIC",
        "metadata": {"institutional_source_scope": {"portfolio_id": "portfolio-1"}},
        "source_metric_value": value,
    }


def _source_metric_descriptor(
    evidence_id: str,
    value: float,
    *,
    canonical_key: str = "daily_return",
    status: str = "APPROVED",
    fingerprint: str | None = "approved-metric-fingerprint",
    version: str | None = "1.0.0",
    domain_views: tuple[str, ...] = ("TPS", "TRADING"),
    claim_types: tuple[str, ...] = ("TRADING",),
    period_start: str = "2026-10-01T00:00:00Z",
    period_end: str = "2026-10-02T00:00:00Z",
    dimension: str = "RATIO",
) -> dict:
    return {
        "evidence_id": evidence_id,
        "mapping_status": status,
        "mapping_fingerprint": fingerprint,
        "mapping_version": version,
        "canonical_metric_key": canonical_key,
        "domain_views": domain_views,
        "claim_types": claim_types,
        "source_reported_value": value,
        "source_reported_unit": "RATIO",
        "source_reported_currency": None,
        "quantity_dimension": dimension,
        "period_start": period_start,
        "period_end": period_end,
        "granularity": "DAILY",
        "reported_at": "2026-11-01T08:00:00Z",
    }


def test_timestamp_normalization_distinguishes_explicit_and_assumed_timezone() -> None:
    explicit, explicit_quality = normalize_temporal_value("2026-10-01T10:30:00+03:00")
    naive, naive_quality = normalize_temporal_value("2026-10-01T07:30:00")
    numeric, numeric_quality = normalize_temporal_value(1790839800, timestamp_unit="UNIX_SECONDS")

    assert explicit == datetime(2026, 10, 1, 7, 30, tzinfo=timezone.utc)
    assert explicit_quality == "EXPLICIT_TIMEZONE"
    assert naive == explicit
    assert naive_quality == "NAIVE_ASSUMED_UTC"
    assert numeric is not None
    assert numeric_quality == "EXPLICIT_TIMEZONE"


def test_timestamp_numeric_value_without_unit_fails_closed() -> None:
    value, quality = normalize_temporal_value(1790839800)
    assert value is None
    assert quality == "NUMERIC_TIMESTAMP_UNIT_UNDECLARED"


def test_temporal_descriptor_keeps_event_observation_period_reported_and_registered_times_distinct() -> None:
    descriptor = extract_temporal_descriptor(
        {
            "event_time": "2026-10-02T09:00:00Z",
            "observation_time": "2026-10-02T16:00:00Z",
            "period_start": "2026-10-01T00:00:00Z",
            "period_end": "2026-10-01T23:59:59Z",
            "reported_at": "2026-10-03T08:00:00Z",
            "registered_at": "2026-10-03T09:00:00Z",
        }
    )

    assert descriptor["temporal_kind"] == "PERIOD_OBSERVATION"
    assert descriptor["event_time"] == "2026-10-02T09:00:00+00:00"
    assert descriptor["observation_time"] == "2026-10-02T16:00:00+00:00"
    assert descriptor["period_start"] == "2026-10-01T00:00:00+00:00"
    assert descriptor["period_end"] == "2026-10-01T23:59:59+00:00"
    assert descriptor["reported_at"] == "2026-10-03T08:00:00+00:00"
    assert descriptor["registered_at"] == "2026-10-03T09:00:00+00:00"
    assert descriptor["coordinate"] == descriptor["period_end"]


def test_approved_canonical_equity_series_is_interpreted_and_calculated() -> None:
    points = (
        _mapped_series_point("e1", 1000, "2026-10-01T16:00:00Z"),
        _mapped_series_point("e2", 1050, "2026-10-02T16:00:00Z"),
        _mapped_series_point("e3", 1025, "2026-10-03T16:00:00Z"),
        _mapped_series_point("e4", 1100, "2026-10-04T16:00:00Z"),
    )
    context = PerformanceContext(scope=_scope(), time_series_observations=points)

    result = analyze_temporal_evidence(context)

    assert result["summary"]["mapped_raw_series_point_count"] == 4
    assert result["summary"]["series_with_calculated_outputs"] == 1
    series = result["series"][0]
    assert series["canonical_semantic"] == "EQUITY"
    assert series["state"] == "READY_FOR_SERIES_ANALYSIS"
    assert series["calculated_outputs"]["max_drawdown_amount"] == 25
    assert series["calculated_outputs"]["observed_equity_values"] == [1000, 1050, 1025, 1100]
    assert series["result_ownership"] == "TPS_CALCULATED_FROM_APPROVED_RAW_SERIES"


def test_unapproved_or_incomplete_raw_series_mapping_is_not_interpreted() -> None:
    item = _mapped_series_point("e1", 1000, "2026-10-01T16:00:00Z")
    item["metadata"]["source_native_projection"]["mapping_status"] = "UNMAPPED"
    context = PerformanceContext(scope=_scope(), time_series_observations=(item,))

    result = analyze_temporal_evidence(context)
    assert result["summary"]["mapped_raw_series_point_count"] == 0
    assert result["series"] == []


def test_source_metric_series_requires_id_join_approved_mapping_version_fingerprint_and_claim_domain() -> None:
    records = tuple(_source_metric_record(f"m{i}", value) for i, value in enumerate((0.01, -0.02, 0.015), start=1))
    descriptors = [
        _source_metric_descriptor("m1", 0.01, period_start="2026-10-01T00:00:00Z", period_end="2026-10-02T00:00:00Z"),
        _source_metric_descriptor("m2", -0.02, period_start="2026-10-02T00:00:00Z", period_end="2026-10-03T00:00:00Z"),
        _source_metric_descriptor("m3", 0.015, period_start="2026-10-03T00:00:00Z", period_end="2026-10-04T00:00:00Z"),
    ]
    context = PerformanceContext(
        scope=_scope(),
        source_metrics=records,
        metadata={"source_native_inventory": {"source_metrics": {"source_metrics": descriptors}}},
    )

    result = analyze_temporal_evidence(context)
    assert result["summary"]["approved_source_metric_series_point_count"] == 3
    source_series = next(item for item in result["series"] if item["origin"] == "SOURCE_REPORTED_METRIC_SERIES")
    assert source_series["state"] == "READY_FOR_SERIES_ANALYSIS"
    assert source_series["calculated_outputs"]["observed_returns"] == [0.01, -0.02, 0.015]
    assert source_series["result_ownership"] == "TPS_CALCULATED_FROM_SOURCE_REPORTED_SERIES"

    # Positional alignment is deliberately not accepted: IDs are the lineage key.
    mismatch_context = PerformanceContext(
        scope=_scope(),
        source_metrics=(_source_metric_record("different-id", 0.01),),
        metadata={"source_native_inventory": {"source_metrics": {"source_metrics": [descriptors[0]]}}},
    )
    mismatch = analyze_temporal_evidence(mismatch_context)
    assert mismatch["summary"]["approved_source_metric_series_point_count"] == 0


def test_source_metric_without_approval_fingerprint_or_version_is_not_interpreted() -> None:
    record = _source_metric_record("m1", 0.01)
    descriptor = _source_metric_descriptor("m1", 0.01)
    descriptor["mapping_fingerprint"] = None
    descriptor["mapping_version"] = None
    context = PerformanceContext(
        scope=_scope(),
        source_metrics=(record,),
        metadata={"source_native_inventory": {"source_metrics": {"source_metrics": [descriptor]}}},
    )
    result = analyze_temporal_evidence(context)
    assert result["summary"]["approved_source_metric_series_point_count"] == 0


def test_source_metric_series_must_match_tps_domain_and_claim_type() -> None:
    record = _source_metric_record("m1", 0.01)
    descriptor = _source_metric_descriptor("m1", 0.01, domain_views=("DAS",), claim_types=("RISK",))
    context = PerformanceContext(
        scope=_scope(claim_type="TRADING"),
        source_metrics=(record,),
        metadata={"source_native_inventory": {"source_metrics": {"source_metrics": [descriptor]}}},
    )
    result = analyze_temporal_evidence(context)
    assert result["summary"]["approved_source_metric_series_point_count"] == 0


def test_source_metric_outside_claim_period_is_not_used_for_series_calculation() -> None:
    record = _source_metric_record("m1", 0.01)
    descriptor = _source_metric_descriptor(
        "m1", 0.01,
        period_start="2026-09-01T00:00:00Z",
        period_end="2026-09-30T23:59:59Z",
    )
    context = PerformanceContext(
        scope=_scope(),
        source_metrics=(record,),
        metadata={"source_native_inventory": {"source_metrics": {"source_metrics": [descriptor]}}},
    )
    result = analyze_temporal_evidence(context)
    assert result["series"][0]["in_scope_observation_count"] == 0
    assert result["series"][0]["scope_exclusions"] == {"PERIOD_START_BEFORE_CLAIM_SCOPE": 1}


def test_single_period_aggregate_is_not_misrepresented_as_a_time_series() -> None:
    record = _source_metric_record("m1", 0.08)
    descriptor = _source_metric_descriptor(
        "m1", 0.08,
        canonical_key="monthly_return",
        period_start="2026-10-01T00:00:00Z",
        period_end="2026-10-31T23:59:59Z",
    )
    context = PerformanceContext(
        scope=_scope(),
        source_metrics=(record,),
        metadata={"source_native_inventory": {"source_metrics": {"source_metrics": [descriptor]}}},
    )
    result = analyze_temporal_evidence(context)
    assert result["summary"]["approved_source_metric_series_point_count"] == 1
    assert result["series"][0]["state"] == "SINGLE_OBSERVATION"
    assert result["series"][0]["calculated_outputs"] is None


def test_conflicting_duplicate_timestamp_fails_closed() -> None:
    points = (
        _mapped_series_point("e1", 1000, "2026-10-01T16:00:00Z"),
        _mapped_series_point("e2", 1050, "2026-10-02T16:00:00Z"),
        _mapped_series_point("e3", 1040, "2026-10-02T16:00:00Z"),
    )
    result = analyze_temporal_evidence(PerformanceContext(scope=_scope(), time_series_observations=points))
    assert result["series"][0]["state"] == "CONFLICTING_DUPLICATE_TIMESTAMP"
    assert result["series"][0]["calculated_outputs"] is None


def test_overlapping_period_observations_fail_closed() -> None:
    records = tuple(_source_metric_record(f"m{i}", value) for i, value in enumerate((0.01, 0.02), start=1))
    descriptors = [
        _source_metric_descriptor("m1", 0.01, period_start="2026-10-01T00:00:00Z", period_end="2026-10-05T00:00:00Z"),
        _source_metric_descriptor("m2", 0.02, period_start="2026-10-04T00:00:00Z", period_end="2026-10-06T00:00:00Z"),
    ]
    context = PerformanceContext(
        scope=_scope(), source_metrics=records,
        metadata={"source_native_inventory": {"source_metrics": {"source_metrics": descriptors}}},
    )
    result = analyze_temporal_evidence(context)
    assert result["series"][0]["state"] == "OVERLAPPING_MEASUREMENT_PERIODS"
    assert result["series"][0]["calculated_outputs"] is None


def test_adapter_recognizes_canonical_temporal_targets_without_native_aliases() -> None:
    assert TPSRegistryAdapter._canonical_evidence_key("PORTFOLIO_EQUITY_SERIES") == "time_series_observations"
    assert TPSRegistryAdapter._canonical_evidence_key("DAILY_RETURN_SERIES") == "time_series_observations"
    assert TPSRegistryAdapter._canonical_evidence_key("MY_FIRM_PRIVATE_FIELD") is None


def test_profit_factor_is_not_zero_when_there_are_no_losses() -> None:
    engine = TradingPerformanceEngine()
    result = engine._calculate_profitability(({"profit": 100}, {"profit": 200}))
    assert result.gross_profit == 300
    assert result.gross_loss == 0
    assert result.profit_factor is None


def test_profit_factor_is_computed_when_winning_and_losing_trades_exist() -> None:
    engine = TradingPerformanceEngine()
    result = engine._calculate_profitability(({"profit": 100}, {"profit": -50}))
    assert result.profit_factor == 2.0


def test_payoff_ratio_is_not_zero_when_there_are_no_losing_trades() -> None:
    engine = TradingPerformanceEngine()
    result = engine._calculate_win_loss(({"profit": 100}, {"profit": 200}))
    assert result.average_win == 150
    assert result.average_loss is None
    assert result.payoff_ratio is None


def test_recovery_factor_is_not_zero_when_drawdown_is_zero() -> None:
    engine = TradingPerformanceEngine()
    risk = engine._calculate_risk(
        PerformanceContext(
            scope=_scope(),
            trades=(
                {"profit": 100, "closed_at": "2026-10-01T10:00:00Z"},
                {"profit": 200, "closed_at": "2026-10-02T10:00:00Z"},
            ),
        )
    )
    assert risk.max_drawdown == 0
    assert risk.recovery_factor is None


def test_path_dependent_drawdown_fails_closed_when_trade_chronology_is_missing() -> None:
    engine = TradingPerformanceEngine()
    risk = engine._calculate_risk(
        PerformanceContext(
            scope=_scope(),
            trades=({"profit": -100}, {"profit": 150}),
        )
    )
    assert risk.max_drawdown is None
    assert risk.recovery_factor is None


def test_explicit_unique_sequence_can_establish_trade_order_without_timestamps() -> None:
    engine = TradingPerformanceEngine()
    risk = engine._calculate_risk(
        PerformanceContext(
            scope=_scope(),
            trades=(
                {"profit": 150, "sequence_number": 2},
                {"profit": -100, "sequence_number": 1},
            ),
        )
    )
    assert risk.max_drawdown == 100
    assert risk.recovery_factor == 0.5


def test_approved_raw_return_series_can_supply_non_annualized_risk_inputs() -> None:
    points = (
        _mapped_series_point("r1", 0.01, "2026-10-01T00:00:00Z", semantic="PORTFOLIO_RETURN_SERIES", series_id="r-series"),
        _mapped_series_point("r2", -0.02, "2026-10-02T00:00:00Z", semantic="PORTFOLIO_RETURN_SERIES", series_id="r-series"),
        _mapped_series_point("r3", 0.015, "2026-10-03T00:00:00Z", semantic="PORTFOLIO_RETURN_SERIES", series_id="r-series"),
    )
    engine = TradingPerformanceEngine()
    risk = engine._calculate_risk(
        PerformanceContext(scope=_scope(), time_series_observations=points)
    )
    assert risk.volatility is not None
    assert risk.sharpe is not None
    assert risk.sortino is not None


def test_engine_metadata_exposes_temporal_interpretation_for_claim() -> None:
    points = (
        _mapped_series_point("e1", 1000, "2026-10-01T16:00:00Z"),
        _mapped_series_point("e2", 1050, "2026-10-02T16:00:00Z"),
    )
    engine = TradingPerformanceEngine()
    result = engine.compute(PerformanceContext(scope=_scope(), time_series_observations=points))
    metadata = result.claim_metrics.metadata.metadata["temporal_interpretation"]
    assert metadata["version"] == "TPS-TEMPORAL-1.0"
    assert metadata["summary"]["mapped_raw_series_point_count"] == 2


def test_duplicate_trade_timestamps_without_unique_sequence_fail_closed() -> None:
    engine = TradingPerformanceEngine()
    trades = (
        {"profit": -100, "closed_at": "2026-10-01T10:00:00Z"},
        {"profit": 150, "closed_at": "2026-10-01T10:00:00Z"},
    )
    ordered, state = engine._ordered_records_with_status(
        trades, ("closed_at", "event_time", "timestamp")
    )
    assert state == "CHRONOLOGY_AMBIGUOUS_DUPLICATE_TIMESTAMP"
    assert ordered == list(trades)
    risk = engine._calculate_risk(PerformanceContext(scope=_scope(), trades=trades))
    assert risk.max_drawdown is None
    assert risk.recovery_factor is None


def test_duplicate_trade_timestamps_with_unique_sequence_are_orderable() -> None:
    engine = TradingPerformanceEngine()
    risk = engine._calculate_risk(
        PerformanceContext(
            scope=_scope(),
            trades=(
                {"profit": 150, "closed_at": "2026-10-01T10:00:00Z", "sequence_number": 2},
                {"profit": -100, "closed_at": "2026-10-01T10:00:00Z", "sequence_number": 1},
            ),
        )
    )
    assert risk.max_drawdown == 100
    assert risk.recovery_factor == 0.5


def test_latest_snapshot_is_unavailable_when_duplicate_timestamps_are_ambiguous() -> None:
    result = TradingPerformanceEngine._latest(
        (
            {"equity": 1000, "observation_time": "2026-10-01T16:00:00Z"},
            {"equity": 1200, "observation_time": "2026-10-01T16:00:00Z"},
        ),
        ("equity",),
    )
    assert result is None


def test_multi_point_series_without_identified_scope_is_not_calculated() -> None:
    points = (
        {
            "canonical_evidence_id": "u1",
            "evidence_type": "PORTFOLIO_EQUITY_SERIES",
            "observation_value": 1000,
            "observation_time": "2026-10-01T16:00:00Z",
            "currency": "USD",
            "quantity_dimension": "MONETARY",
            "metadata": {"source_native_projection": {"mapping_status": "APPROVED", "mapping_version": "1", "mapping_fingerprint": "fp", "target_semantic_type": "PORTFOLIO_EQUITY_SERIES"}},
        },
        {
            "canonical_evidence_id": "u2",
            "evidence_type": "PORTFOLIO_EQUITY_SERIES",
            "observation_value": 1100,
            "observation_time": "2026-10-02T16:00:00Z",
            "currency": "USD",
            "quantity_dimension": "MONETARY",
            "metadata": {"source_native_projection": {"mapping_status": "APPROVED", "mapping_version": "1", "mapping_fingerprint": "fp", "target_semantic_type": "PORTFOLIO_EQUITY_SERIES"}},
        },
    )
    result = analyze_temporal_evidence(
        PerformanceContext(scope=_scope(), time_series_observations=points)
    )
    assert result["series"][0]["state"] == "SERIES_SCOPE_NOT_ESTABLISHED"
    assert result["series"][0]["calculated_outputs"] is None


def test_equity_series_with_non_positive_prior_value_does_not_silently_drop_return_interval() -> None:
    from app.services.performance_v2.temporal_interpretation import _equity_series_analytics

    result = _equity_series_analytics((100.0, 0.0, 50.0))
    assert result["invalid_return_interval_count"] == 1
    assert result["periodic_returns"] is None
    assert result["cumulative_return"] is None


def test_time_series_duplicate_timestamps_can_use_explicit_unique_sequence() -> None:
    points = (
        {**_mapped_series_point("e2", 1050, "2026-10-02T16:00:00Z"), "sequence_number": 2},
        {**_mapped_series_point("e1", 1000, "2026-10-02T16:00:00Z"), "sequence_number": 1},
        {**_mapped_series_point("e3", 1100, "2026-10-03T16:00:00Z"), "sequence_number": 3},
    )
    result = analyze_temporal_evidence(PerformanceContext(scope=_scope(), time_series_observations=points))
    series = result["series"][0]
    assert series["state"] == "READY_FOR_SERIES_ANALYSIS"
    assert series["sequence_resolved_duplicate_timestamp_count"] == 1
    assert series["calculated_outputs"]["observed_equity_values"] == [1000, 1050, 1100]


def test_frequency_month_minute_ambiguity_is_not_guessed() -> None:
    from app.services.performance_v2.temporal_interpretation import _frequency_token

    assert _frequency_token("1M") == "AMBIGUOUS_1M"
    assert _frequency_token("1m") == "AMBIGUOUS_1M"
    assert _frequency_token("MONTHLY") == "MONTHLY"
    assert _frequency_token("1MIN") == "MINUTE"


def test_tps_adapter_projects_different_approved_native_fields_into_same_canonical_series_collection() -> None:
    from app.services.source_native_contract_v2 import MappingRule

    first_rule = MappingRule(
        source_adapter_family="institutional_source_adapter_a",
        source_schema_version="schema-a",
        native_object_kind="INSTITUTIONAL_SOURCE_RECORD",
        native_key="daily_portfolio_mark",
        target_semantic_type="PORTFOLIO_EQUITY_OBSERVATION",
        mapping_version="1.0.0",
        approved=True,
        quantity_dimension="MONETARY",
        field_projection=(("observation_value", "net_asset_value_amount"),),
        field_dimensions=(("net_asset_value_amount", "MONETARY"),),
        unit="USD",
        domain_views=("TPS", "TRADING"),
        claim_types=("TRADING",),
    )
    second_rule = MappingRule(
        source_adapter_family="institutional_source_adapter_b",
        source_schema_version="schema-b",
        native_object_kind="INSTITUTIONAL_SOURCE_RECORD",
        native_key="valuation_point",
        target_semantic_type="PORTFOLIO_EQUITY_OBSERVATION",
        mapping_version="2.0.0",
        approved=True,
        quantity_dimension="MONETARY",
        field_projection=(("observation_value", "valuation_amount"),),
        field_dimensions=(("valuation_amount", "MONETARY"),),
        unit="USD",
        domain_views=("TPS", "TRADING"),
        claim_types=("TRADING",),
    )

    records = (
        {
            "canonical_evidence_id": "native-a-1",
            "evidence_type": "INSTITUTIONAL_SOURCE_RECORD",
            "metadata": {
                "source_adapter_family": "institutional_source_adapter_a",
                "source_schema_version": "schema-a",
                "institutional_source_record_type": "daily_portfolio_mark",
                "institutional_source_fields": {"net_asset_value_amount": 1000},
                "currency": "USD",
                "source_timestamp": "2026-10-01T16:00:00Z",
                "institutional_source_scope": {"portfolio_id": "portfolio-1"},
            },
        },
        {
            "canonical_evidence_id": "native-b-2",
            "evidence_type": "INSTITUTIONAL_SOURCE_RECORD",
            "metadata": {
                "source_adapter_family": "institutional_source_adapter_b",
                "source_schema_version": "schema-b",
                "institutional_source_record_type": "valuation_point",
                "institutional_source_fields": {"valuation_amount": 1050},
                "currency": "USD",
                "source_timestamp": "2026-10-02T16:00:00Z",
                "institutional_source_scope": {"portfolio_id": "portfolio-1"},
            },
        },
    )
    adapter = TPSRegistryAdapter(source_native_mapping_rules=(first_rule, second_rule))
    context = adapter.build_context(
        scope=_scope(),
        registry_context={"evidence": {"institutional_source_records": records}},
    )

    assert len(context.time_series_observations) == 2
    assert {
        item["metadata"]["source_native_projection"]["target_semantic_type"]
        for item in context.time_series_observations
    } == {"PORTFOLIO_EQUITY_OBSERVATION"}
    assert all(
        item["metadata"]["source_native_projection"]["quantity_dimension"] == "MONETARY"
        for item in context.time_series_observations
    )

    result = analyze_temporal_evidence(context)
    assert result["summary"]["mapped_raw_series_point_count"] == 2
    assert result["series"][0]["state"] == "READY_FOR_SERIES_ANALYSIS"
    assert result["series"][0]["calculated_outputs"]["observed_equity_values"] == [1000, 1050]


def test_temporal_equity_series_supplies_capital_latest_equity_without_inventing_capital_return() -> None:
    engine = TradingPerformanceEngine()
    points = (
        _mapped_series_point("e1", 1000, "2026-10-01T16:00:00Z"),
        _mapped_series_point("e2", 1100, "2026-10-02T16:00:00Z"),
    )
    capital = engine._calculate_capital(
        PerformanceContext(scope=_scope(), time_series_observations=points)
    )
    assert capital.latest_equity == 1100
    assert capital.capital_return is None


def test_multiple_independent_equity_series_are_not_pooled_into_one_capital_value() -> None:
    engine = TradingPerformanceEngine()
    points = (
        _mapped_series_point("e1", 1000, "2026-10-01T16:00:00Z", series_id="portfolio-a"),
        _mapped_series_point("e2", 1100, "2026-10-02T16:00:00Z", series_id="portfolio-a"),
        _mapped_series_point("e3", 5000, "2026-10-01T16:00:00Z", series_id="portfolio-b"),
        _mapped_series_point("e4", 5100, "2026-10-02T16:00:00Z", series_id="portfolio-b"),
    )
    capital = engine._calculate_capital(
        PerformanceContext(scope=_scope(), time_series_observations=points)
    )
    assert capital.latest_equity is None


def test_temporal_exposure_series_supplies_latest_exposure_without_inventing_gross_or_net() -> None:
    engine = TradingPerformanceEngine()
    points = (
        _mapped_series_point(
            "x1", 2500, "2026-10-01T16:00:00Z",
            semantic="PORTFOLIO_EXPOSURE_OBSERVATION", series_id="portfolio-1",
        ),
        _mapped_series_point(
            "x2", 2700, "2026-10-02T16:00:00Z",
            semantic="PORTFOLIO_EXPOSURE_OBSERVATION", series_id="portfolio-1",
        ),
    )
    exposure = engine._calculate_exposure(
        PerformanceContext(scope=_scope(), time_series_observations=points)
    )
    assert exposure.latest_exposure == 2700
    assert exposure.gross_exposure is None
    assert exposure.net_exposure is None


def test_equity_series_drawdown_is_exposed_separately_from_trade_path_drawdown() -> None:
    engine = TradingPerformanceEngine()
    points = (
        _mapped_series_point("e1", 1000, "2026-10-01T16:00:00Z"),
        _mapped_series_point("e2", 1100, "2026-10-02T16:00:00Z"),
        _mapped_series_point("e3", 1050, "2026-10-03T16:00:00Z"),
    )
    trade = {"profit": 50, "closed_at": "2026-10-03T17:00:00Z"}
    result = engine.compute(
        PerformanceContext(scope=_scope(), trades=(trade,), time_series_observations=points)
    )
    assert result.claim_metrics.risk.max_drawdown == 0
    assert result.claim_metrics.derived_outputs["equity_series_max_drawdown"] == 50
    assert result.claim_metrics.derived_outputs["equity_series_max_drawdown_ratio"] == pytest.approx(50 / 1100)


def test_data_sufficiency_exposes_time_series_population_and_supported_series_count() -> None:
    points = (
        _mapped_series_point("r1", 0.01, "2026-10-01T00:00:00Z", semantic="PORTFOLIO_RETURN_SERIES", series_id="r-series"),
        _mapped_series_point("r2", 0.02, "2026-10-02T00:00:00Z", semantic="PORTFOLIO_RETURN_SERIES", series_id="r-series"),
    )
    result = TradingPerformanceEngine().compute(
        PerformanceContext(scope=_scope(), time_series_observations=points)
    )
    sufficiency = result.claim_metrics.derived_outputs["data_sufficiency"]
    assert sufficiency["available_observations"]["time_series_observations"] == 2
    assert sufficiency["temporal_series_support"]["series_with_calculated_outputs"] == 1


def test_equity_series_without_currency_or_explicit_currency_unit_is_not_calculated() -> None:
    points = (
        {**_mapped_series_point("e1", 1000, "2026-10-01T16:00:00Z"), "currency": None, "observation_unit": None},
        {**_mapped_series_point("e2", 1100, "2026-10-02T16:00:00Z"), "currency": None, "observation_unit": None},
    )
    result = analyze_temporal_evidence(PerformanceContext(scope=_scope(), time_series_observations=points))
    assert result["series"][0]["state"] == "EQUITY_CURRENCY_OR_DIMENSION_NOT_ESTABLISHED"
    assert result["series"][0]["calculated_outputs"] is None


def test_monetary_exposure_series_requires_currency_context() -> None:
    points = (
        {**_mapped_series_point("x1", 1000, "2026-10-01T16:00:00Z", semantic="PORTFOLIO_EXPOSURE_OBSERVATION"), "quantity_dimension": "MONETARY", "currency": None, "observation_unit": None},
        {**_mapped_series_point("x2", 1100, "2026-10-02T16:00:00Z", semantic="PORTFOLIO_EXPOSURE_OBSERVATION"), "quantity_dimension": "MONETARY", "currency": None, "observation_unit": None},
    )
    result = analyze_temporal_evidence(PerformanceContext(scope=_scope(), time_series_observations=points))
    assert result["series"][0]["state"] == "EXPOSURE_CURRENCY_NOT_ESTABLISHED"
    assert result["series"][0]["calculated_outputs"] is None


def test_temporal_summary_deduplicates_original_and_projected_views_by_evidence_id() -> None:
    original = {
        "canonical_evidence_id": "same-evidence",
        "evidence_type": "INSTITUTIONAL_RECORD",
        "event_time": "2026-10-01T10:00:00Z",
    }
    projected = _mapped_series_point("same-evidence", 1000, "2026-10-01T16:00:00Z")
    context = PerformanceContext(
        scope=_scope(),
        institutional_source_records=(original,),
        time_series_observations=(projected,),
    )
    summary = analyze_temporal_evidence(context)["summary"]
    assert len(context.all_evidence_objects()) == 1
    assert summary["evidence_object_count"] == 1
    assert summary["unique_evidence_id_count"] == 1
    assert summary["projected_collection_view_count"] == 2
