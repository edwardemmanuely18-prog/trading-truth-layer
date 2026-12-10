from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services.institutional_evidence_connectivity.contracts.common import AuthorizationDenied
from app.services.institutional_evidence_connectivity.integrations.institutional_source_acquisition import (
    ensure_connection_test_proof_fresh,
)


def _connection(*, tested_at, status=200, error=None):
    return SimpleNamespace(
        last_test_at=tested_at,
        last_http_status=status,
        last_error_code=error,
    )


def test_fresh_successful_persisted_test_proof_is_accepted():
    now = datetime(2026, 10, 13, 16, 0, tzinfo=timezone.utc)
    tested_at = now - timedelta(seconds=59)

    result = ensure_connection_test_proof_fresh(
        _connection(tested_at=tested_at),
        now=now,
        max_age_seconds=60,
    )

    assert result == tested_at


def test_naive_sql_timestamp_is_treated_as_utc():
    now = datetime(2026, 10, 13, 16, 0, tzinfo=timezone.utc)
    tested_at = (now - timedelta(seconds=30)).replace(tzinfo=None)

    result = ensure_connection_test_proof_fresh(
        _connection(tested_at=tested_at),
        now=now,
        max_age_seconds=60,
    )

    assert result.tzinfo == timezone.utc
    assert result == now - timedelta(seconds=30)


@pytest.mark.parametrize(
    "connection",
    [
        _connection(tested_at=None),
        _connection(tested_at=datetime(2026, 10, 13, 15, 59, tzinfo=timezone.utc), status=503),
        _connection(tested_at=datetime(2026, 10, 13, 15, 59, tzinfo=timezone.utc), error="HTTP_ERROR"),
        _connection(tested_at="not-a-timestamp"),
    ],
)
def test_missing_or_unsuccessful_proof_is_denied(connection):
    with pytest.raises(AuthorizationDenied):
        ensure_connection_test_proof_fresh(
            connection,
            now=datetime(2026, 10, 13, 16, 0, tzinfo=timezone.utc),
            max_age_seconds=60,
        )


def test_expired_proof_is_denied():
    now = datetime(2026, 10, 13, 16, 0, tzinfo=timezone.utc)
    with pytest.raises(AuthorizationDenied, match="expired"):
        ensure_connection_test_proof_fresh(
            _connection(tested_at=now - timedelta(seconds=61)),
            now=now,
            max_age_seconds=60,
        )


def test_future_proof_beyond_tolerance_is_denied():
    now = datetime(2026, 10, 13, 16, 0, tzinfo=timezone.utc)
    with pytest.raises(AuthorizationDenied, match="future"):
        ensure_connection_test_proof_fresh(
            _connection(tested_at=now + timedelta(seconds=6)),
            now=now,
            max_age_seconds=60,
        )


def test_small_clock_skew_is_allowed():
    now = datetime(2026, 10, 13, 16, 0, tzinfo=timezone.utc)
    tested_at = now + timedelta(seconds=5)
    assert ensure_connection_test_proof_fresh(
        _connection(tested_at=tested_at),
        now=now,
        max_age_seconds=60,
    ) == tested_at


def test_invalid_max_age_is_rejected():
    now = datetime(2026, 10, 13, 16, 0, tzinfo=timezone.utc)
    for value in (0, -1, True, 1.5, "60"):
        with pytest.raises(ValueError):
            ensure_connection_test_proof_fresh(
                _connection(tested_at=now),
                now=now,
                max_age_seconds=value,
            )
