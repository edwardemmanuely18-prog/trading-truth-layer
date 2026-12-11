from datetime import datetime, timezone

from app.services.investigation_center_v2.contracts.temporal import parse_aware_datetime


def test_naive_canonical_timestamps_are_not_given_an_implicit_timezone():
    assert parse_aware_datetime(datetime(2026, 5, 1, 9)) is None


def test_aware_canonical_timestamps_are_preserved():
    value = datetime(2026, 5, 1, 9, tzinfo=timezone.utc)
    assert parse_aware_datetime(value) == value


def test_invalid_timestamp_strings_remain_unknown_not_assumed():
    assert parse_aware_datetime("2026-05-01T09:00:00") is None
    assert parse_aware_datetime("not-a-timestamp") is None
