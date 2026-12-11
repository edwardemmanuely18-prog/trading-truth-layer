from datetime import date

from app.services.market_environment.normalization.release_metadata import (
    build_release_name,
    reference_period_label,
    release_source_attributes,
    resolve_period_end,
)


def test_daily_period_end_is_same_day():
    start = date(2026, 11, 3)
    assert resolve_period_end(start, None, "DAILY") == start


def test_monthly_period_end_handles_leap_year():
    assert resolve_period_end(date(2024, 2, 1), None, "MONTHLY") == date(2024, 2, 29)


def test_quarterly_period_end_uses_calendar_quarter():
    assert resolve_period_end(date(2026, 1, 1), None, "QUARTERLY") == date(2026, 3, 31)
    assert resolve_period_end(date(2026, 10, 1), None, "QUARTERLY") == date(2026, 12, 31)


def test_annual_and_weekly_period_ends():
    assert resolve_period_end(date(2026, 1, 1), None, "ANNUAL") == date(2026, 12, 31)
    assert resolve_period_end(date(2026, 11, 2), None, "WEEKLY") == date(2026, 11, 8)


def test_provider_fred_vintage_name_is_explicitly_derived():
    name, basis = build_release_name(
        series_name="Federal Funds Effective Rate",
        source_release_key="fred:DFF:2026-11-03",
        vintage_date=date(2026, 11, 3),
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        frequency="DAILY",
    )
    assert name == "Federal Funds Effective Rate — Source vintage 2026-11-03"
    assert basis == "DERIVED_FROM_SERIES_AND_SOURCE_VINTAGE"


def test_quarterly_display_name_uses_reference_period_not_ingestion_time():
    name, basis = build_release_name(
        series_name="U.S. Non-Financial Corporate Credit",
        source_release_key="bis:WS_TC:Q.US.N.A.M.770.A:2026-Q1",
        vintage_date=None,
        period_start=date(2026, 1, 1),
        period_end=date(2026, 3, 31),
        frequency="QUARTERLY",
    )
    assert name == "U.S. Non-Financial Corporate Credit — 2026 Q1"
    assert basis == "DERIVED_FROM_SERIES_AND_REFERENCE_PERIOD"


def test_reference_period_labels_and_explicit_source_end_are_preserved():
    assert reference_period_label(date(2026, 10, 1), date(2026, 10, 31), "MONTHLY") == "October 2026"
    assert resolve_period_end(date(2026, 10, 1), date(2026, 10, 15), "MONTHLY") == date(2026, 10, 15)


def test_source_attribute_extractor_keeps_period_publication_and_vintage_fields_only():
    payload = {
        "TIME_PERIOD": "2026-Q1",
        "OBS_VALUE": "72.5",
        "OBS_STATUS": "A",
        "LAST_UPDATE": "2026-11-03T10:00:00Z",
        "series_name": "not a release field",
        "api_key": "must-not-be-copied",
        "footnotes": "Preliminary value",
    }
    result = release_source_attributes(payload)
    assert result == {
        "TIME_PERIOD": "2026-Q1",
        "LAST_UPDATE": "2026-11-03T10:00:00Z",
        "footnotes": "Preliminary value",
    }
    assert "api_key" not in result


def test_fred_without_vintage_is_labeled_as_observation_coverage():
    name, basis = build_release_name(
        series_name="Federal Funds Effective Rate (Daily)",
        source_release_key="fred:DFF:query:2026-11-03",
        vintage_date=None,
        period_start=date(2026, 11, 3),
        period_end=date(2026, 11, 3),
        frequency="DAILY",
    )
    assert name == "Federal Funds Effective Rate (Daily) — Observation coverage 2026-11-03 to 2026-11-03"
    assert basis == "DERIVED_FROM_SERIES_AND_OBSERVATION_COVERAGE"
