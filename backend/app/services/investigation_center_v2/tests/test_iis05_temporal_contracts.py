from datetime import date, datetime, timedelta, timezone

import pytest

from app.services.investigation_center_v2.contracts.temporal import (
    TemporalValidationError,
    classify_availability,
    normalize_reconstruction,
    normalize_replay_request,
    normalize_strategy_segment,
    normalize_temporal_record,
    normalize_windows,
    parse_explicit_publication_timestamp,
)
from app.services.investigation_center_v2.domain.temporal import temporal_event_projection, replay_status


def _record(**overrides):
    payload = {
        "record_type": "OBSERVED_EVENT",
        "title": "Central bank announcement",
        "description": "The source reports the decision event.",
        "canonical_reference": {
            "domain": "MARKET_ENVIRONMENT",
            "object_type": "SOURCE_RELEASE",
            "canonical_id": "release-42",
            "version": "3",
        },
        "event_occurred_at": datetime(2026, 5, 1, 9, tzinfo=timezone.utc),
        "source_published_at": datetime(2026, 5, 1, 9, 5, tzinfo=timezone.utc),
        "event_time_precision": "EXACT",
        "epistemic_support": "OBSERVED_IN_SOURCE",
        "idempotency_key": "event-key-001",
    }
    payload.update(overrides)
    return payload


def test_temporal_record_keeps_distinct_time_fields_and_normalizes_utc():
    payload = _record(
        effective_from=datetime(2026, 5, 1, 9, 30, tzinfo=timezone(timedelta(hours=1))),
        observation_period_start=date(2026, 4, 1),
        source_vintage_date=date(2026, 5, 1),
        acquired_at=datetime(2026, 5, 1, 10, tzinfo=timezone.utc),
    )
    result = normalize_temporal_record(payload)
    assert result["event_occurred_at"].hour == 9
    assert result["effective_from"].hour == 8
    assert result["observation_period_start"] == date(2026, 4, 1)
    assert result["source_vintage_date"] == date(2026, 5, 1)
    assert result["acquired_at"].hour == 10


def test_temporal_record_rejects_naive_timestamp_instead_of_assuming_server_timezone():
    with pytest.raises(TemporalValidationError, match="explicit timezone offset"):
        normalize_temporal_record(_record(source_published_at=datetime(2026, 5, 1, 9)))


def test_temporal_record_rejects_datetime_in_date_only_vintage_field():
    with pytest.raises(TemporalValidationError, match="calendar date"):
        normalize_temporal_record(_record(source_vintage_date=datetime(2026, 5, 1, tzinfo=timezone.utc)))


def test_temporal_record_rejects_oversized_canonical_source_identifier():
    with pytest.raises(TemporalValidationError, match="canonical_id exceeds"):
        normalize_temporal_record(_record(canonical_reference={
            "domain": "MARKET_ENVIRONMENT", "object_type": "RELEASE", "canonical_id": "x" * 257,
        }))


def test_event_chronology_does_not_coerce_calendar_dates_to_instants():
    record = {
        "temporal_record_id": "temporal-1",
        "record_type": "SOURCE_OBSERVATION",
        "event_occurred_at": datetime(2026, 5, 1, 9, tzinfo=timezone.utc),
        "observation_period_start": date(2026, 4, 1),
        "source_vintage_date": date(2026, 5, 1),
        "event_time_precision": "EXACT",
    }
    projection = temporal_event_projection(record)
    obs_period = next(item for item in projection if item["temporal_event_type"] == "OBSERVATION_PERIOD_START")
    vintage = next(item for item in projection if item["temporal_event_type"] == "SOURCE_VINTAGE")
    instant = next(item for item in projection if item["temporal_event_type"] == "EVENT_OCCURRED")
    assert obs_period["occurred_at"] is None
    assert obs_period["time_precision"] == "DATE_ONLY"
    assert vintage["occurred_at"] is None
    assert instant["occurred_at"].endswith("+00:00")


def test_episode_windows_require_explicit_bilateral_overlap_reason():
    windows = {
        "windows": [
            {"window_type": "PRE_EVENT", "starts_at": datetime(2026, 5, 1, 8, tzinfo=timezone.utc),
             "ends_at": datetime(2026, 5, 1, 10, tzinfo=timezone.utc), "methodology_name": "Window method", "methodology_version": "1"},
            {"window_type": "DURING_EVENT", "starts_at": datetime(2026, 5, 1, 9, tzinfo=timezone.utc),
             "ends_at": datetime(2026, 5, 1, 11, tzinfo=timezone.utc), "methodology_name": "Window method", "methodology_version": "1"},
        ]
    }
    with pytest.raises(TemporalValidationError, match="Overlapping episode windows"):
        normalize_windows(windows)


def test_episode_windows_allow_overlap_only_when_both_sides_explain_it():
    windows = {
        "windows": [
            {"window_type": "PRE_EVENT", "starts_at": datetime(2026, 5, 1, 8, tzinfo=timezone.utc),
             "ends_at": datetime(2026, 5, 1, 10, tzinfo=timezone.utc), "methodology_name": "Window method", "methodology_version": "1",
             "allow_overlap": True, "overlap_reason": "The event has a documented lead-in interval."},
            {"window_type": "DURING_EVENT", "starts_at": datetime(2026, 5, 1, 9, tzinfo=timezone.utc),
             "ends_at": datetime(2026, 5, 1, 11, tzinfo=timezone.utc), "methodology_name": "Window method", "methodology_version": "1",
             "allow_overlap": True, "overlap_reason": "The event has a documented lead-in interval."},
        ]
    }
    assert len(normalize_windows(windows)) == 2


def test_strategy_lifecycle_is_separate_and_has_bounded_phases():
    base = {
        "strategy_reference": {"domain": "STRATEGY_REGISTRY", "object_type": "STRATEGY", "canonical_id": "strat-1"},
        "phase": "SURVIVAL", "starts_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "methodology_name": "Lifecycle methodology", "methodology_version": "2", "rationale": "Lifecycle state derived from the governed strategy chronology.",
    }
    assert normalize_strategy_segment(base)["phase"] == "SURVIVAL"
    with pytest.raises(TemporalValidationError, match="PRE_SURVIVAL"):
        normalize_strategy_segment({**base, "phase": "MARKET_EVENT"})


def test_reconstruction_requires_assumptions_and_limitations_for_inference():
    with pytest.raises(TemporalValidationError, match="must disclose assumptions"):
        normalize_reconstruction({
            "reconstruction_type": "INFERRED", "statement": "The position appears to have been reduced.",
            "methodology_name": "Reconstruction", "methodology_version": "1",
        })


def test_reconstruction_rejects_inferred_state_for_observed_statement():
    with pytest.raises(TemporalValidationError, match="cannot be labelled INFERRED"):
        normalize_reconstruction({
            "reconstruction_type": "OBSERVED", "statement": "The source records a position close.",
            "methodology_name": "Reconstruction", "methodology_version": "1",
            "epistemic_support": "INFERRED",
        })


def test_public_replay_requires_public_release_not_event_time():
    result = classify_availability(
        knowledge_basis="PUBLIC_RELEASE", cutoff=datetime(2026, 5, 1, 10, tzinfo=timezone.utc),
        cutoff_granularity="INSTANT", cutoff_timezone="UTC",
        acquired_at=datetime(2026, 5, 1, 8, tzinfo=timezone.utc), availability_basis="UNKNOWN",
    )
    assert result["eligibility"] == "UNRESOLVED"
    assert result["reason"] == "UNKNOWN_SOURCE_AVAILABILITY_BASIS"


def test_institutional_replay_uses_recorded_acquisition_timestamp():
    result = classify_availability(
        knowledge_basis="INSTITUTIONAL_ACQUISITION", cutoff=datetime(2026, 5, 1, 10, tzinfo=timezone.utc),
        cutoff_granularity="INSTANT", cutoff_timezone="UTC",
        acquired_at=datetime(2026, 5, 1, 8, tzinfo=timezone.utc),
    )
    assert result["eligibility"] == "ELIGIBLE"
    assert result["reason"] == "ACQUIRED_AT"


def test_date_only_vintage_never_proves_intraday_availability():
    result = classify_availability(
        knowledge_basis="PUBLIC_RELEASE", cutoff=datetime(2026, 5, 1, 10, tzinfo=timezone.utc),
        cutoff_granularity="INSTANT", cutoff_timezone="UTC",
        source_vintage_date=date(2026, 5, 1), availability_basis="SOURCE_VINTAGE",
    )
    assert result["eligibility"] == "UNRESOLVED"
    assert result["precision"] == "DATE_ONLY"


def test_date_only_vintage_can_only_be_eligible_at_day_granularity():
    result = classify_availability(
        knowledge_basis="PUBLIC_RELEASE", cutoff=datetime(2026, 5, 1, 10, tzinfo=timezone.utc),
        cutoff_granularity="DAY", cutoff_timezone="UTC",
        source_vintage_date=date(2026, 5, 1), availability_basis="SOURCE_VINTAGE",
    )
    assert result["eligibility"] == "ELIGIBLE_DATE_PRECISION"


def test_future_publication_is_excluded_even_when_event_occurred_before_cutoff():
    result = classify_availability(
        knowledge_basis="PUBLIC_RELEASE", cutoff=datetime(2026, 5, 1, 10, tzinfo=timezone.utc),
        cutoff_granularity="INSTANT", cutoff_timezone="UTC",
        source_published_at=datetime(2026, 5, 1, 11, tzinfo=timezone.utc),
    )
    assert result["eligibility"] == "NOT_YET_AVAILABLE"


def test_replay_status_never_calls_unresolved_inputs_eligible():
    status, counts = replay_status([
        {"eligibility": "ELIGIBLE"}, {"eligibility": "UNRESOLVED"},
        {"eligibility": "NOT_YET_AVAILABLE"},
    ])
    assert status == "PARTIAL_FOR_SELECTED_INPUTS"
    assert counts["ELIGIBLE"] == 1
    assert counts["UNRESOLVED"] == 1
    assert counts["NOT_YET_AVAILABLE"] == 1


def test_market_replay_requires_exact_claim_context_reference_in_request():
    with pytest.raises(TemporalValidationError, match="exact case-linked market_context_snapshot_id"):
        normalize_replay_request({
            "as_of_cutoff": datetime(2026, 5, 1, 10, tzinfo=timezone.utc), "cutoff_timezone": "UTC",
            "market_observation_ids": [12], "idempotency_key": "market-replay-1",
        })


def test_analytics_calculation_timestamp_is_not_a_publication_timestamp():
    metadata = {"calculated_at": "2026-05-01T09:00:00Z", "methodology_version": "2"}
    assert parse_explicit_publication_timestamp(metadata) is None


def test_explicit_analytics_publication_timestamp_requires_timezone_and_is_normalized():
    metadata = {"publicly_released_at": "2026-05-01T10:00:00+01:00"}
    assert parse_explicit_publication_timestamp(metadata) == datetime(2026, 5, 1, 9, tzinfo=timezone.utc)
