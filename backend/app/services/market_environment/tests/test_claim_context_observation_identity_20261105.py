from datetime import date, datetime, timezone
from types import SimpleNamespace

from app.services.market_environment.context.context_resolver import serialize_observation_reference


def _namespace(**kwargs):
    return SimpleNamespace(**kwargs)


def test_observation_reference_includes_dimension_series_and_provider_identity():
    observation = _namespace(
        id=223,
        series_id="series-1",
        normalized_value="2.360000000000",
        raw_value="2.36",
        observation_period_start=date(2026, 10, 1),
        observation_period_end=date(2026, 10, 1),
        observed_at=None,
        unit="Percent",
        vintage_date=date(2026, 10, 31),
        released_at=None,
        temporal_availability_basis="SOURCE_VINTAGE",
        revision_number=1,
        release_id="release-1",
    )
    series = _namespace(
        id="series-1",
        dimension_code="MONETARY_POLICY",
        series_code="DFF",
        series_name="Federal Funds Effective Rate",
        source_series_key="DFF",
        producer_authority="Federal Reserve Board",
        native_unit="Percent",
        frequency="DAILY",
        seasonal_adjustment="NOT_SEASONALLY_ADJUSTED",
        dataset_id="dataset-1",
    )
    dimension = _namespace(dimension_code="MONETARY_POLICY", display_name="Monetary Policy")
    dataset = _namespace(
        id="dataset-1",
        dataset_code="FRED_MACRO_CORE",
        dataset_name="FRED Macro Core",
        default_frequency="MIXED",
        source_id="source-1",
    )
    source = _namespace(
        id="source-1",
        source_code="FRED",
        source_name="Federal Reserve Economic Data",
        producer_authority="Federal Reserve Bank of St. Louis",
    )

    result = serialize_observation_reference(observation, series, dimension, dataset, source)

    assert result["observation_id"] == 223
    assert result["dimension_code"] == "MONETARY_POLICY"
    assert result["dimension_name"] == "Monetary Policy"
    assert result["series_code"] == "DFF"
    assert result["series_name"] == "Federal Funds Effective Rate"
    assert result["provider_code"] == "FRED"
    assert result["provider_name"] == "Federal Reserve Economic Data"
    assert result["dataset_code"] == "FRED_MACRO_CORE"
    assert result["frequency"] == "DAILY"
    assert result["period"] == "2026-10-01"
    assert result["period_end"] == "2026-10-01"
    assert result["value"] == "2.360000000000"
    assert result["vintage_date"] == "2026-10-31"
    assert result["temporal_availability_basis"] == "SOURCE_VINTAGE"


def test_observation_reference_preserves_linked_release_metadata():
    observation = _namespace(
        id=224,
        series_id="series-2",
        normalized_value=None,
        raw_value="4.25",
        observation_period_start=date(2026, 10, 2),
        observation_period_end=None,
        observed_at=None,
        unit="Percent",
        vintage_date=None,
        released_at=None,
        temporal_availability_basis="SOURCE_RELEASE_TIMESTAMP",
        revision_number=2,
        release_id="release-2",
    )
    release = _namespace(
        id="release-2",
        release_name="October reference-rate release",
        published_at=datetime(2026, 10, 3, 14, 30, tzinfo=timezone.utc),
        vintage_date=date(2026, 10, 3),
    )

    result = serialize_observation_reference(observation, release=release)

    assert result["value"] == "4.25"
    assert result["release_id"] == "release-2"
    assert result["release_name"] == "October reference-rate release"
    assert result["release_published_at"] == "2026-10-03T14:30:00+00:00"
    assert result["release_vintage_date"] == "2026-10-03"
    assert result["released_at"] is None


def test_missing_registry_metadata_does_not_drop_observation_identity():
    observation = _namespace(
        id=225,
        series_id="series-unresolved",
        normalized_value=None,
        raw_value="1.0",
        observation_period_start=date(2026, 10, 3),
        observation_period_end=None,
        observed_at=None,
        unit=None,
        vintage_date=date(2026, 10, 4),
        released_at=None,
        temporal_availability_basis="SOURCE_VINTAGE",
        revision_number=1,
        release_id=None,
    )

    result = serialize_observation_reference(observation)

    assert result["observation_id"] == 225
    assert result["series_id"] == "series-unresolved"
    assert result["dimension_name"] is None
    assert result["series_name"] is None
    assert result["provider_name"] is None
    assert result["value"] == "1.0"
