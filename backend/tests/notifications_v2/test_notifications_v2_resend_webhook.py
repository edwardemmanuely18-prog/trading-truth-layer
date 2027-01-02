from __future__ import annotations

import base64
import hashlib
import hmac
import json
from datetime import datetime, timezone
from uuid import UUID

import pytest

from app.services.notifications_v2.delivery.resend_webhook import (
    parse_resend_notification_webhook,
    verify_resend_webhook_signature,
)


DELIVERY_ID = "4a7f2b7a-62ea-4fb5-9f9a-f78eb651a9c2"
KEY = b"notifications-v2-resend-webhook-test-key"


def _payload(event_type: str, *, tags=True, to=None, bounce=None, created_at=None):
    data = {
        "email_id": "email_msg_123456",
        "to": (to if isinstance(to, list) else [to or "Recipient@Example.com"]),
        "tags": (
            {"ttl_notification_delivery_id": DELIVERY_ID}
            if tags
            else {}
        ),
    }
    if bounce is not None:
        data["bounce"] = bounce
    return json.dumps(
        {
            "type": event_type,
            "created_at": created_at or "2027-01-01T10:00:00Z",
            "data": data,
        },
        separators=(",", ":"),
    ).encode("utf-8")


def _signed_headers(payload: bytes, *, now: int, message_id: str = "msg_123456_evt_01"):
    timestamp = str(now)
    signed = message_id.encode() + b"." + timestamp.encode() + b"." + payload
    signature = base64.b64encode(
        hmac.new(KEY, signed, hashlib.sha256).digest()
    ).decode("ascii")
    secret = "whsec_" + base64.b64encode(KEY).decode("ascii")
    return message_id, timestamp, "v1," + signature, secret


def test_signature_accepts_valid_svix_header_and_underscore_message_id():
    payload = b'{"type":"email.delivered"}'
    now = 1_893_456_000
    message_id, timestamp, signature, secret = _signed_headers(payload, now=now)

    assert verify_resend_webhook_signature(
        payload=payload,
        message_id=message_id,
        timestamp=timestamp,
        signature=signature,
        secret=secret,
        now_seconds=now,
    )


def test_signature_accepts_any_matching_v1_rotation_signature():
    payload = b'{"event":"ok"}'
    now = 1_893_456_000
    message_id, timestamp, signature, secret = _signed_headers(payload, now=now)
    supplied = "v1," + base64.b64encode(b"old-key-signature").decode() + " " + signature

    assert verify_resend_webhook_signature(
        payload=payload,
        message_id=message_id,
        timestamp=timestamp,
        signature=supplied,
        secret=secret,
        now_seconds=now,
    )


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("payload", b'{"event":"tampered"}'),
        ("message_id", "msg_other_id"),
        ("timestamp", "1893456001"),
        ("signature", "v1,Zm9v"),
    ],
)
def test_signature_rejects_changed_signed_material(field, replacement):
    payload = b'{"event":"ok"}'
    now = 1_893_456_000
    message_id, timestamp, signature, secret = _signed_headers(payload, now=now)
    values = {
        "payload": payload,
        "message_id": message_id,
        "timestamp": timestamp,
        "signature": signature,
    }
    values[field] = replacement

    assert not verify_resend_webhook_signature(
        **values,
        secret=secret,
        now_seconds=now,
    )


def test_signature_rejects_expired_timestamp_and_invalid_secret():
    payload = b'{"event":"ok"}'
    now = 1_893_456_000
    message_id, timestamp, signature, secret = _signed_headers(payload, now=now)

    assert not verify_resend_webhook_signature(
        payload=payload,
        message_id=message_id,
        timestamp=timestamp,
        signature=signature,
        secret=secret,
        now_seconds=now + 301,
        tolerance_seconds=300,
    )
    assert not verify_resend_webhook_signature(
        payload=payload,
        message_id=message_id,
        timestamp=timestamp,
        signature=signature,
        secret="not-a-svix-secret",
        now_seconds=now,
    )


def test_signature_rejects_non_ascii_or_non_integer_timestamp():
    payload = b'{"event":"ok"}'
    for timestamp in ("١٢٣", "+123", "123.0", " 123"):
        assert not verify_resend_webhook_signature(
            payload=payload,
            message_id="msg_123",
            timestamp=timestamp,
            signature="v1,Zm9v",
            secret="whsec_" + base64.b64encode(KEY).decode(),
            now_seconds=123,
        )


def test_delivered_event_parses_tag_and_hashes_normalized_recipient():
    payload = _payload("email.delivered", to="Recipient@Example.com")
    event = parse_resend_notification_webhook(
        payload=payload,
        provider_event_id="msg_123456_evt_01",
    )

    assert event is not None
    assert event.provider_event_id == "msg_123456_evt_01"
    assert event.event_type == "email.delivered"
    assert event.delivery_id == UUID(DELIVERY_ID)
    assert event.provider_message_id == "email_msg_123456"
    assert event.recipient_sha256 == hashlib.sha256(b"recipient@example.com").hexdigest()
    assert event.payload_sha256 == hashlib.sha256(payload).hexdigest()
    assert event.provider_occurred_at == datetime(2027, 1, 1, 10, tzinfo=timezone.utc)
    assert event.suppression_reason is None


def test_tag_list_shape_is_supported():
    payload = json.dumps(
        {
            "type": "email.delivered",
            "created_at": "2027-01-01T10:00:00Z",
            "data": {
                "email_id": "email_msg_123456",
                "to": ["recipient@example.com"],
                "tags": [{"name": "ttl_notification_delivery_id", "value": DELIVERY_ID}],
            },
        }
    ).encode()
    event = parse_resend_notification_webhook(payload=payload, provider_event_id="msg_1")
    assert event is not None
    assert event.delivery_id == UUID(DELIVERY_ID)


@pytest.mark.parametrize(
    ("event_type", "bounce", "expected"),
    [
        ("email.complained", None, "COMPLAINT"),
        ("email.suppressed", None, "PROVIDER_SUPPRESSED"),
        ("email.bounced", {"type": "Permanent", "subType": "General"}, "HARD_BOUNCE"),
        ("email.bounced", {"type": "Permanent", "subType": "Suppressed"}, "PROVIDER_SUPPRESSED"),
        ("email.bounced", {"type": "Transient", "subType": "General"}, None),
    ],
)
def test_provider_events_map_to_distinct_suppression_reasons(event_type, bounce, expected):
    payload = _payload(event_type, bounce=bounce)
    event = parse_resend_notification_webhook(payload=payload, provider_event_id="msg_event_1")
    assert event is not None
    assert event.suppression_reason == expected


def test_untagged_resend_email_is_ignored_not_a_notifications_delivery():
    payload = _payload("email.delivered", tags=False)
    assert parse_resend_notification_webhook(
        payload=payload,
        provider_event_id="msg_account_email",
    ) is None


def test_unhandled_provider_event_is_ignored():
    payload = b'{"type":"suppression.added","data":{}}'
    assert parse_resend_notification_webhook(
        payload=payload,
        provider_event_id="msg_suppression_list",
    ) is None


@pytest.mark.parametrize(
    ("payload", "event_id", "error"),
    [
        (b"{", "msg_1", "RESEND_WEBHOOK_JSON_INVALID"),
        (_payload("email.delivered"), "invalid id with spaces", "RESEND_WEBHOOK_EVENT_ID_INVALID"),
        (_payload("email.delivered", to=["a@example.com", "b@example.com"]), "msg_1", "RESEND_WEBHOOK_RECIPIENT_INVALID"),
        (_payload("email.delivered", to="not-an-email"), "msg_1", "RESEND_WEBHOOK_RECIPIENT_INVALID"),
        (_payload("email.delivered").replace(DELIVERY_ID.encode(), b"not-a-uuid"), "msg_1", "RESEND_WEBHOOK_DELIVERY_TAG_INVALID"),
    ],
)
def test_parser_rejects_malformed_signed_delivery_payloads(payload, event_id, error):
    with pytest.raises(ValueError, match=error):
        parse_resend_notification_webhook(payload=payload, provider_event_id=event_id)
