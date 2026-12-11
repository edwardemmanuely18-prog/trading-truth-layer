from datetime import datetime, timedelta, timezone

import pytest

from app.services.reporting_v2.presentation import format_timestamp


def test_format_timestamp_displays_whole_seconds_without_mutating_canonical_microseconds():
    value = datetime(2026, 11, 29, 4, 27, 0, 570206, tzinfo=timezone.utc)
    assert format_timestamp(value) == "29 November 2026, 04:27:00 UTC"
    assert value.microsecond == 570206


def test_format_timestamp_preserves_non_utc_offset_instead_of_converting_timezone():
    offset = timezone(timedelta(hours=3))
    value = datetime(2026, 11, 29, 7, 27, 0, tzinfo=offset)
    assert format_timestamp(value) == "29 November 2026, 07:27:00 UTC+03:00"


def test_format_timestamp_always_omits_fractional_seconds():
    value = datetime(2026, 11, 29, 4, 27, 0, 885031, tzinfo=timezone.utc)
    assert format_timestamp(value) == "29 November 2026, 04:27:00 UTC"
    assert value.isoformat() == "2026-11-29T04:27:00.885031+00:00"


def test_format_timestamp_rejects_naive_datetime_without_inventing_timezone():
    with pytest.raises(ValueError, match="timezone-aware"):
        format_timestamp(datetime(2026, 11, 29, 4, 27, 0))


def test_format_timestamp_rejects_non_datetime_value():
    with pytest.raises(TypeError, match="datetime value"):
        format_timestamp("2026-11-29T04:27:00Z")
