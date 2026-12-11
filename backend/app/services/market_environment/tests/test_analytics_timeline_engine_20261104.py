from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.services.market_environment.analytics.indicator_engine import IndicatorEngine


def obs(i, day, value, *, vintage=None, released_at=None, basis="UNKNOWN"):
    return SimpleNamespace(
        id=i,
        observation_period_start=date.fromisoformat(day),
        observation_period_end=None,
        normalized_value=Decimal(value) if value is not None else None,
        raw_value=None,
        vintage_date=date.fromisoformat(vintage) if vintage else None,
        released_at=released_at,
        observed_at=None,
        temporal_availability_basis=basis,
        revision_number=1,
        ingested_at=None,
    )


def test_level_returns_one_output_for_every_target_period():
    rows = [
        obs(1, "2026-01-01", "100"),
        obs(2, "2026-02-01", "102"),
        obs(3, "2026-03-01", "105"),
    ]
    results = IndicatorEngine().calculate_timeline("LEVEL", rows)
    assert [row["period_start"] for row in results] == [
        date(2026, 1, 1), date(2026, 2, 1), date(2026, 3, 1)
    ]
    assert [row["value"] for row in results] == [Decimal("100"), Decimal("102"), Decimal("105")]
    assert all(row["status"] == "COMPUTED" for row in results)


def test_date_range_uses_pre_range_observation_as_comparison_context():
    rows = [
        obs(1, "2026-01-01", "100"),
        obs(2, "2026-02-01", "110"),
        obs(3, "2026-03-01", "121"),
    ]
    results = IndicatorEngine().calculate_timeline(
        "PERCENT_CHANGE", rows,
        target_start=date(2026, 2, 1),
        target_end=date(2026, 3, 1),
    )
    assert len(results) == 2
    assert [row["inputs"] for row in results] == [[1, 2], [2, 3]]
    assert [row["value"] for row in results] == [Decimal("10"), Decimal("10")]


def test_absolute_change_timeline_preserves_native_differences():
    rows = [
        obs(1, "2026-01-01", "4.50"),
        obs(2, "2026-02-01", "4.75"),
        obs(3, "2026-03-01", "4.60"),
    ]
    results = IndicatorEngine().calculate_timeline("ABSOLUTE_CHANGE", rows)
    assert [row["status"] for row in results] == [
        "INSUFFICIENT_HISTORY", "COMPUTED", "COMPUTED"
    ]
    assert results[1]["value"] == Decimal("0.25")
    assert results[2]["value"] == Decimal("-0.15")
    assert results[2]["change_sign"] == "DECREASED"
    assert results[2]["direction"] == "NOT_ASSESSED"


def test_percent_change_keeps_nonpositive_base_diagnostic_per_period():
    rows = [
        obs(1, "2026-01-01", "0"),
        obs(2, "2026-02-01", "1"),
        obs(3, "2026-03-01", "2"),
    ]
    results = IndicatorEngine().calculate_timeline("PERCENT_CHANGE", rows)
    assert results[0]["status"] == "INSUFFICIENT_HISTORY"
    assert results[1]["status"] == "UNDEFINED_NONPOSITIVE_BASE"
    assert results[2]["status"] == "COMPUTED"
    assert results[2]["value"] == Decimal("100")


def test_year_over_year_timeline_uses_prior_period_for_each_target():
    rows = [
        obs(1, "2025-01-01", "100"),
        obs(2, "2025-02-01", "110"),
        obs(3, "2026-01-01", "120"),
        obs(4, "2026-02-01", "132"),
    ]
    results = IndicatorEngine().calculate_timeline("YEAR_OVER_YEAR", rows)
    assert results[0]["status"] == "INSUFFICIENT_COMPARISON_HISTORY"
    assert results[1]["status"] == "INSUFFICIENT_COMPARISON_HISTORY"
    assert results[2]["status"] == "COMPUTED"
    assert results[2]["value"] == Decimal("20")
    assert results[3]["status"] == "COMPUTED"
    assert results[3]["value"] == Decimal("20")


def test_single_period_requires_an_exact_period_match():
    rows = [obs(1, "2026-01-01", "100")]
    result = IndicatorEngine().calculate_timeline(
        "LEVEL", rows, target_period=date(2026, 1, 15)
    )[0]
    assert result["status"] == "NO_OBSERVATION_FOR_TARGET_PERIOD"
    assert result["reason_code"] == "NO_OBSERVATION_FOR_TARGET_PERIOD"
    assert result["period_start"] == date(2026, 1, 15)


def test_duplicate_observation_period_uses_highest_id_as_current_target():
    rows = [
        obs(11, "2026-01-01", "101"),
        obs(10, "2026-01-01", "100"),
        obs(12, "2026-02-01", "102"),
    ]
    results = IndicatorEngine().calculate_timeline("LEVEL", rows)
    assert results[0]["value"] == Decimal("101")
    assert results[0]["inputs"] == [11]


def test_full_history_no_numeric_inputs_returns_explicit_reason():
    rows = [obs(1, "2026-01-01", None)]
    result = IndicatorEngine().calculate_timeline("LEVEL", rows)[0]
    assert result["status"] == "NO_ELIGIBLE_OBSERVATIONS"
    assert result["reason_code"] == "NO_CURRENT_NUMERIC_OBSERVATIONS"


def test_range_without_target_rows_is_not_silently_empty():
    rows = [obs(1, "2026-01-01", "100")]
    result = IndicatorEngine().calculate_timeline(
        "LEVEL", rows,
        target_start=date(2026, 2, 1),
        target_end=date(2026, 3, 1),
    )[0]
    assert result["status"] == "NO_TARGET_OBSERVATIONS_IN_SCOPE"
    assert result["reason_code"] == "NO_TARGET_OBSERVATIONS_IN_SCOPE"
