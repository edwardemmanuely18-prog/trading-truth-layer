from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.services.market_environment.analytics.indicator_engine import IndicatorEngine
from app.services.market_environment.analytics.methodology_registry import METHODS, get_method


def obs(i, d, v, vintage=None):
    return SimpleNamespace(
        id=i,
        observation_period_start=date.fromisoformat(d),
        normalized_value=Decimal(v) if v is not None else None,
        raw_value=None,
        vintage_date=date.fromisoformat(vintage) if vintage else None,
    )


def test_level_computes_from_one_observation_and_does_not_infer_direction():
    result = IndicatorEngine().calculate("LEVEL", [obs(1, "2026-02-01", "4.95")])
    assert result["status"] == "COMPUTED"
    assert result["value"] == Decimal("4.95")
    assert result["inputs"] == [1]
    assert result["minimum_points"] == 1
    assert result["available_points"] == 1
    assert result["direction"] == "NOT_ASSESSED"
    assert result["change_sign"] == "NOT_APPLICABLE"


def test_level_with_no_numeric_observation_explains_missing_input():
    result = IndicatorEngine().calculate("LEVEL", [])
    assert result["status"] == "NO_ELIGIBLE_OBSERVATIONS"
    assert result["reason_code"] == "NO_CURRENT_NUMERIC_OBSERVATIONS"
    assert result["value"] is None
    assert result["available_points"] == 0
    assert result["minimum_points"] == 1


def test_absolute_change_is_mathematical_not_directional_interpretation():
    result = IndicatorEngine().calculate("ABSOLUTE_CHANGE", [
        obs(1, "2026-01-01", "100"),
        obs(2, "2026-02-01", "110"),
    ])
    assert result["status"] == "COMPUTED"
    assert result["value"] == Decimal("10")
    assert result["inputs"] == [1, 2]
    assert result["change_sign"] == "INCREASED"
    assert result["direction"] == "NOT_ASSESSED"


def test_percent_change_reproducible():
    result = IndicatorEngine().calculate("PERCENT_CHANGE", [
        obs(1, "2026-01-01", "100"),
        obs(2, "2026-02-01", "110"),
    ])
    assert result["status"] == "COMPUTED"
    assert result["value"] == Decimal("10")
    assert result["inputs"] == [1, 2]
    assert result["change_sign"] == "INCREASED"
    assert result["direction"] == "NOT_ASSESSED"


def test_percent_change_refuses_negative_base():
    result = IndicatorEngine().calculate("PERCENT_CHANGE", [
        obs(1, "2026-01-01", "-2"),
        obs(2, "2026-02-01", "-1"),
    ])
    assert result["status"] == "UNDEFINED_NONPOSITIVE_BASE"
    assert result["reason_code"] == "PRIOR_VALUE_NOT_POSITIVE"
    assert result["inputs"] == [1, 2]


def test_percent_change_refuses_zero_base():
    result = IndicatorEngine().calculate("PERCENT_CHANGE", [
        obs(1, "2026-01-01", "0"),
        obs(2, "2026-02-01", "1"),
    ])
    assert result["status"] == "UNDEFINED_NONPOSITIVE_BASE"


def test_yoy_refuses_missing_comparison_history():
    result = IndicatorEngine().calculate("YEAR_OVER_YEAR", [
        obs(1, "2026-01-01", "100"),
        obs(2, "2026-02-01", "110"),
    ])
    assert result["status"] == "INSUFFICIENT_COMPARISON_HISTORY"
    assert result["value"] is None
    assert result["reason_code"] == "NO_OBSERVATION_ON_OR_BEFORE_ONE_YEAR_TARGET"


def test_year_over_year_uses_calendar_anniversary():
    result = IndicatorEngine().calculate("YEAR_OVER_YEAR", [
        obs(1, "2025-02-28", "100"),
        obs(2, "2026-02-28", "110"),
    ])
    assert result["status"] == "COMPUTED"
    assert result["value"] == Decimal("10")
    assert result["comparison_period_start"] == date(2025, 2, 28)


def test_yoy_leap_day_uses_february_28_target():
    result = IndicatorEngine().calculate("YEAR_OVER_YEAR", [
        obs(1, "2023-02-28", "100"),
        obs(2, "2024-02-29", "110"),
    ])
    assert result["status"] == "COMPUTED"
    assert result["value"] == Decimal("10")
    assert result["comparison_period_start"] == date(2023, 2, 28)


def test_null_and_non_finite_observations_are_ignored_without_crashing():
    rows = [
        SimpleNamespace(id=1, observation_period_start=date(2026, 1, 1), normalized_value=None, raw_value=None),
        SimpleNamespace(id=2, observation_period_start=date(2026, 1, 15), normalized_value=Decimal("NaN"), raw_value=None),
        obs(3, "2026-02-01", "110"),
    ]
    result = IndicatorEngine().calculate("LEVEL", rows)
    assert result["status"] == "COMPUTED"
    assert result["value"] == Decimal("110")
    assert result["inputs"] == [3]
    assert result["ignored_invalid_value_count"] == 2


def test_deterministic_tie_breaker_uses_highest_id_for_same_period():
    rows = [obs(3, "2026-02-01", "110"), obs(2, "2026-02-01", "105")]
    result = IndicatorEngine().calculate("LEVEL", rows)
    assert result["value"] == Decimal("110")
    assert result["inputs"] == [3]


def test_registry_exposes_versioned_method_definitions():
    assert set(METHODS) == {"LEVEL", "ABSOLUTE_CHANGE", "PERCENT_CHANGE", "YEAR_OVER_YEAR"}
    assert get_method("LEVEL").minimum_points == 1
    assert get_method("YEAR_OVER_YEAR").formula
    assert all(method.version.endswith("1.1") for method in METHODS.values())
