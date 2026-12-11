import hashlib
import hmac
import json
from datetime import datetime, timezone

import pytest

from app.services.billing_v2.paddle.webhooks import (
    PaddleWebhookError,
    parse_verified_event,
    verify_paddle_signature,
)


SECRET = "unit-test-secret-never-use-in-production"
TIMESTAMP = 1_800_000_000
BODY = json.dumps(
    {
        "event_id": "evt_" + "a" * 26,
        "event_type": "subscription.updated",
        "occurred_at": "2026-11-18T10:00:00Z",
        "data": {"id": "sub_" + "b" * 26, "status": "active"},
    },
    separators=(",", ":"),
).encode()


def _signature(timestamp_text: str = str(TIMESTAMP), body: bytes = BODY) -> str:
    signed = timestamp_text.encode("ascii") + b":" + body
    return hmac.new(SECRET.encode(), signed, hashlib.sha256).hexdigest()


def test_signature_accepts_valid_raw_body_signature():
    result = verify_paddle_signature(
        raw_body=BODY,
        signature_header=f"ts={TIMESTAMP};h1={_signature()}",
        secret=SECRET,
        now_seconds=TIMESTAMP,
    )
    assert result == TIMESTAMP


def test_signature_accepts_multiple_h1_during_secret_rotation():
    good = _signature()
    bad = "0" * 64
    result = verify_paddle_signature(
        raw_body=BODY,
        signature_header=f"ts={TIMESTAMP};h1={bad};h1={good}",
        secret=SECRET,
        now_seconds=TIMESTAMP,
    )
    assert result == TIMESTAMP


def test_signature_rejects_changed_body_and_invalid_signature():
    with pytest.raises(PaddleWebhookError) as error:
        verify_paddle_signature(
            raw_body=BODY + b" ",
            signature_header=f"ts={TIMESTAMP};h1={_signature()}",
            secret=SECRET,
            now_seconds=TIMESTAMP,
        )
    assert error.value.code == "invalid_signature"
    assert error.value.http_status == 401


def test_signature_rejects_old_or_future_timestamp():
    with pytest.raises(PaddleWebhookError) as error:
        verify_paddle_signature(
            raw_body=BODY,
            signature_header=f"ts={TIMESTAMP - 6};h1={_signature(str(TIMESTAMP - 6))}",
            secret=SECRET,
            tolerance_seconds=5,
            now_seconds=TIMESTAMP,
        )
    assert error.value.code == "signature_timestamp_outside_tolerance"


def test_signature_rejects_noncanonical_timestamp_text():
    with pytest.raises(PaddleWebhookError) as error:
        verify_paddle_signature(
            raw_body=BODY,
            signature_header=f"ts=+{TIMESTAMP};h1={_signature('+' + str(TIMESTAMP))}",
            secret=SECRET,
            now_seconds=TIMESTAMP,
        )
    assert error.value.code == "invalid_signature_timestamp"


def test_signature_requires_a_configured_secret():
    with pytest.raises(PaddleWebhookError) as error:
        verify_paddle_signature(
            raw_body=BODY,
            signature_header=f"ts={TIMESTAMP};h1={_signature()}",
            secret=None,
            now_seconds=TIMESTAMP,
        )
    assert error.value.http_status == 503


def test_parse_verified_event_checks_identity_and_normalizes_utc():
    event = parse_verified_event(raw_body=BODY, signature_timestamp=TIMESTAMP)
    assert event.event_id == "evt_" + "a" * 26
    assert event.event_type == "subscription.updated"
    assert event.occurred_at == datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)
    assert event.payload_sha256 == hashlib.sha256(BODY).hexdigest()


def test_parse_verified_event_rejects_invalid_provider_event_id():
    payload = json.loads(BODY)
    payload["event_id"] = "evt_invalid"
    with pytest.raises(PaddleWebhookError) as error:
        parse_verified_event(
            raw_body=json.dumps(payload).encode(), signature_timestamp=TIMESTAMP
        )
    assert error.value.code == "invalid_event_id"
