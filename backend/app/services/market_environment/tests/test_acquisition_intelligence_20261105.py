from datetime import date
from types import SimpleNamespace

import pytest

from app.services.market_environment.acquisition.intelligence import (
    dataset_guidance_profile,
    normalize_frequency,
    preflight_warnings,
    recommended_backfill_window,
    recommended_window,
    series_profile,
)


def _profile(code: str, frequency: str, **extra):
    return {
        "series_code": code,
        "series_name": code,
        "frequency": frequency,
        "lookback_days": extra.get("lookback_days"),
        "lookback_months": extra.get("lookback_months"),
        "temporal_capability": extra.get("temporal_capability", "SOURCE_VINTAGE"),
    }


def test_frequency_normalization_handles_business_day_and_provider_aliases():
    assert normalize_frequency("business day") == "DAILY"
    assert normalize_frequency("Q", "UNKNOWN_SERIES") == "QUARTERLY"
    assert normalize_frequency("M", "UNKNOWN_SERIES") == "MONTHLY"


def test_database_frequency_and_units_take_precedence_over_curated_profile():
    series = SimpleNamespace(
        series_code="BLS_CPI_ALL",
        series_name="CPI test",
        source_series_key="CUUR0000SA0",
        dimension_code="INFLATION_PRICE_PRESSURE",
        frequency="D",
        native_unit="Custom Index Units",
        currency_code=None,
        seasonal_adjustment="Custom adjustment",
        series_metadata={"frequency": "MONTHLY", "native_unit": "Ignored JSON unit"},
    )
    result = series_profile(series)
    assert result["frequency"] == "DAILY"
    assert result["native_unit"] == "Custom Index Units"
    assert result["seasonal_adjustment"] == "Custom adjustment"
    assert result["metadata_basis"] == "DATABASE_METADATA"


def test_curated_frequency_fallback_is_used_when_database_metadata_is_empty():
    series = SimpleNamespace(
        series_code="BIS_US_NFC_CORP_CREDIT_GDP",
        series_name="Corporate credit",
        source_series_key="Q.US.N.A.M.770.A",
        dimension_code="CREDIT_FINANCIAL_CONDITIONS",
        frequency=None,
        native_unit=None,
        currency_code=None,
        seasonal_adjustment=None,
        series_metadata={},
    )
    result = series_profile(series)
    assert result["frequency"] == "QUARTERLY"
    assert result["metadata_basis"] == "CURATED_SERIES_PROFILE"
    assert result["temporal_capability"] == "UNKNOWN_CURRENT_ADAPTER"


def test_claim_recommendation_aligns_monthly_and_quarterly_windows_to_calendar_periods():
    monthly = recommended_window(
        [_profile("CPI", "MONTHLY", lookback_months=4)],
        date(2026, 10, 15),
        date(2026, 10, 31),
    )
    quarterly = recommended_window(
        [_profile("GDP", "QUARTERLY", lookback_months=6)],
        date(2026, 10, 15),
        date(2026, 10, 31),
    )
    assert monthly["recommended_start_date"] == "2026-06-01"
    assert quarterly["recommended_start_date"] == "2026-04-01"
    assert quarterly["recommended_end_date"] == "2026-10-31"
    assert quarterly["recommendation_type"] == "CLAIM_PERIOD_SUPPORT_LOOKBACK"


def test_generic_backfill_recommendation_uses_calendar_aligned_lookbacks():
    as_of = date(2026, 11, 5)
    monthly = recommended_backfill_window([_profile("CPI", "MONTHLY", lookback_months=4)], as_of)
    quarterly = recommended_backfill_window([_profile("GDP", "QUARTERLY", lookback_months=6)], as_of)
    annual = recommended_backfill_window([_profile("ANNUAL", "ANNUAL", lookback_months=13)], as_of)
    daily = recommended_backfill_window([_profile("DFF", "DAILY", lookback_days=30)], as_of)
    assert monthly["recommended_start_date"] == "2026-07-01"
    assert monthly["recommended_end_date"] == "2026-10-31"
    assert quarterly["recommended_start_date"] == "2026-04-01"
    assert quarterly["recommended_end_date"] == "2026-09-30"
    assert annual["recommended_start_date"] == "2025-01-01"
    assert annual["recommended_end_date"] == "2025-12-31"
    assert daily["recommended_start_date"] == "2026-10-06"
    assert daily["recommended_end_date"] == "2026-11-05"
    assert monthly["recommendation_type"] == "FREQUENCY_AWARE_RECENT_BACKFILL"


def test_mixed_frequency_recommendation_uses_earliest_selected_series_start():
    result = recommended_window(
        [
            _profile("DAILY", "DAILY", lookback_days=30),
            _profile("MONTHLY", "MONTHLY", lookback_months=4),
            _profile("QUARTERLY", "QUARTERLY", lookback_months=6),
        ],
        date(2026, 10, 1),
        date(2026, 10, 31),
    )
    assert result["recommended_start_date"] == "2026-04-01"
    assert result["frequency_scope"] == ["DAILY", "MONTHLY", "QUARTERLY"]


def test_invalid_claim_period_is_rejected():
    with pytest.raises(ValueError, match="on or before"):
        recommended_window([_profile("DFF", "DAILY", lookback_days=30)], date(2026, 10, 31), date(2026, 10, 1))


def test_historical_mode_requires_actual_dates_not_only_a_recommendation():
    warnings = preflight_warnings(
        [_profile("DFF", "DAILY", lookback_days=30)],
        {},
        None,
        None,
        collection_mode="HISTORICAL_BACKFILL",
        licensing_class="PUBLIC",
        licensing_status="PUBLIC",
        today=date(2026, 11, 5),
    )
    assert any(item["code"] == "ACQUISITION_WINDOW_REQUIRED" and item["severity"] == "BLOCKING" for item in warnings)


def test_latest_collection_does_not_require_date_bounds():
    warnings = preflight_warnings(
        [_profile("DFF", "DAILY", lookback_days=30)],
        {"DFF": {"current_observation_count": 0, "collection_window_count": 0}},
        None,
        None,
        collection_mode="LATEST_COLLECTION",
        licensing_class="PUBLIC",
        licensing_status="PUBLIC",
        today=date(2026, 11, 5),
    )
    assert not any(item["severity"] == "BLOCKING" for item in warnings)
    assert any(item["code"] == "NO_STORED_OBSERVATIONS" and item["severity"] == "INFO" for item in warnings)


def test_disabled_connector_is_a_blocking_preflight_issue():
    warnings = preflight_warnings(
        [_profile("BIS", "QUARTERLY", lookback_months=6)],
        {},
        date(2026, 4, 1),
        date(2026, 10, 31),
        collection_mode="HISTORICAL_BACKFILL",
        source_enabled=True,
        connector_present=True,
        connector_enabled=False,
        licensing_class="PUBLIC",
        licensing_status="PUBLIC",
        today=date(2026, 11, 5),
    )
    assert any(item["code"] == "CONNECTOR_DISABLED" and item["severity"] == "BLOCKING" for item in warnings)


def test_missing_credentials_and_unconfirmed_license_block_preflight():
    warnings = preflight_warnings(
        [_profile("VIX", "DAILY", lookback_days=30)],
        {},
        date(2026, 10, 1),
        date(2026, 10, 31),
        collection_mode="HISTORICAL_BACKFILL",
        source_enabled=True,
        connector_present=True,
        connector_enabled=True,
        licensing_class="LICENSED",
        licensing_status="UNCONFIRMED",
        missing_credentials=["CBOE_MARKET_DATA_API_TOKEN"],
        license_evidence_missing=True,
        today=date(2026, 11, 5),
    )
    codes = {item["code"] for item in warnings if item["severity"] == "BLOCKING"}
    assert "PROVIDER_CREDENTIALS_MISSING" in codes
    assert "LICENSING_ENTITLEMENT_REQUIRED" in codes


def test_unknown_temporal_capability_warns_without_fabricating_eligibility():
    warnings = preflight_warnings(
        [_profile("BIS", "QUARTERLY", lookback_months=6, temporal_capability="UNKNOWN_CURRENT_ADAPTER")],
        {"BIS": {"current_observation_count": 4, "collection_window_count": 2}},
        date(2026, 4, 1),
        date(2026, 10, 31),
        collection_mode="HISTORICAL_BACKFILL",
        licensing_class="PUBLIC",
        licensing_status="PUBLIC",
        today=date(2026, 11, 5),
    )
    warning = next(item for item in warnings if item["code"] == "TEMPORAL_PROVENANCE_LIMITATION")
    assert warning["severity"] == "WARNING"
    assert "may remain ineligible" in warning["message"]


def test_partial_month_and_quarter_windows_are_explained_not_blocked():
    monthly_warnings = preflight_warnings(
        [_profile("CPI", "MONTHLY", lookback_months=4)],
        {},
        date(2026, 7, 15),
        date(2026, 10, 15),
        collection_mode="HISTORICAL_BACKFILL",
        licensing_class="PUBLIC",
        licensing_status="PUBLIC",
        today=date(2026, 11, 5),
    )
    codes = {item["code"] for item in monthly_warnings}
    assert "PARTIAL_MONTH_START" in codes
    assert "PARTIAL_MONTH_END" in codes
    assert not any(item["severity"] == "BLOCKING" for item in monthly_warnings)

    quarterly_warnings = preflight_warnings(
        [_profile("GDP", "QUARTERLY", lookback_months=6)],
        {},
        date(2026, 5, 1),
        date(2026, 10, 15),
        collection_mode="HISTORICAL_BACKFILL",
        licensing_class="PUBLIC",
        licensing_status="PUBLIC",
        today=date(2026, 11, 5),
    )
    quarterly_codes = {item["code"] for item in quarterly_warnings}
    assert "PARTIAL_QUARTER_START" in quarterly_codes
    assert "PARTIAL_QUARTER_END" in quarterly_codes


def test_future_dates_are_blocking():
    warnings = preflight_warnings(
        [_profile("DFF", "DAILY", lookback_days=30)],
        {},
        date(2026, 11, 1),
        date(2026, 11, 6),
        collection_mode="HISTORICAL_BACKFILL",
        licensing_class="PUBLIC",
        licensing_status="PUBLIC",
        today=date(2026, 11, 5),
    )
    assert any(item["code"] == "FUTURE_ACQUISITION_DATE" and item["severity"] == "BLOCKING" for item in warnings)


def test_dataset_level_preview_requires_explicit_series_selection_before_run_creation():
    warnings = preflight_warnings(
        [_profile("DFF", "DAILY", lookback_days=30)],
        {"DFF": {"current_observation_count": 5, "collection_window_count": 3}},
        date(2026, 10, 1),
        date(2026, 10, 31),
        collection_mode="HISTORICAL_BACKFILL",
        licensing_class="PUBLIC",
        licensing_status="PUBLIC",
        series_selected=False,
        today=date(2026, 11, 5),
    )
    assert any(item["code"] == "SERIES_SELECTION_REQUIRED" and item["severity"] == "BLOCKING" for item in warnings)


def test_database_dataset_guidance_overrides_curated_dataset_profile():
    dataset = SimpleNamespace(
        dataset_code="FRED_MACRO_CORE",
        description="Stored description",
        dataset_configuration={
            "acquisition_guidance": {
                "collection_summary": "Institution-specific FRED collection policy.",
                "endpoint_limitations": "Internal endpoint proxy is in use.",
            }
        },
    )
    result = dataset_guidance_profile(dataset)
    assert result["collection_summary"] == "Institution-specific FRED collection policy."
    assert result["endpoint_limitations"] == "Internal endpoint proxy is in use."
    assert result["collection_method"].startswith("FRED series observations API")
    assert result["metadata_basis"] == "DATABASE_METADATA"


def test_dataset_guidance_uses_curated_fallback_when_database_metadata_is_absent():
    dataset = SimpleNamespace(dataset_code="BIS_GLOBAL_CREDIT_AND_STRESS", description="BIS")
    result = dataset_guidance_profile(dataset)
    assert result["metadata_basis"] == "CURATED_DATASET_PROFILE"
    assert "Quarterly" in result["collection_summary"]
