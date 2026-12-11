from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


_EVENT_ID_RE = re.compile(r"^evt_[a-z0-9]{26}$")
_EVENT_TYPE_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}\.[a-z][a-z0-9_]{0,40}$")
_HEX_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_UNIX_TIMESTAMP_RE = re.compile(r"^[0-9]{1,12}$")


class PaddleWebhookError(ValueError):
    def __init__(self, code: str, http_status: int = 400) -> None:
        self.code = code
        self.http_status = http_status
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class VerifiedPaddleEvent:
    event_id: str
    event_type: str
    occurred_at: datetime
    payload: dict[str, Any]
    payload_sha256: str
    signature_timestamp: int


def verify_paddle_signature(
    *,
    raw_body: bytes,
    signature_header: str | None,
    secret: str | None,
    tolerance_seconds: int = 5,
    now_seconds: int | None = None,
) -> int:
    """Verify Paddle's ts:raw-body HMAC-SHA256 signature.

    The body is never decoded/re-serialized before verification. Multiple h1
    fields are accepted to permit Paddle secret rotation. Timestamp tolerance
    is symmetric so future-dated signed requests are rejected as well.
    """
    if not secret or not str(secret).strip():
        raise PaddleWebhookError("webhook_secret_not_configured", 503)
    if not isinstance(raw_body, (bytes, bytearray)) or not raw_body:
        raise PaddleWebhookError("empty_webhook_body", 400)
    header = str(signature_header or "").strip()
    if not header or len(header) > 2048:
        raise PaddleWebhookError("invalid_signature_header", 400)

    values: dict[str, list[str]] = {}
    for segment in header.split(";"):
        key, sep, value = segment.strip().partition("=")
        if not sep or not key or not value:
            raise PaddleWebhookError("invalid_signature_header", 400)
        values.setdefault(key.strip(), []).append(value.strip())
    timestamps = values.get("ts", [])
    signatures = values.get("h1", [])
    if len(timestamps) != 1 or not signatures:
        raise PaddleWebhookError("invalid_signature_header", 400)
    if any(not _HEX_SHA256_RE.fullmatch(item) for item in signatures):
        raise PaddleWebhookError("invalid_signature_header", 400)
    if not _UNIX_TIMESTAMP_RE.fullmatch(timestamps[0]):
        raise PaddleWebhookError("invalid_signature_timestamp", 400)
    timestamp = int(timestamps[0])
    if timestamp <= 0:
        raise PaddleWebhookError("invalid_signature_timestamp", 400)

    current = int(time.time()) if now_seconds is None else int(now_seconds)
    tolerance = max(1, min(int(tolerance_seconds), 300))
    if abs(current - timestamp) > tolerance:
        raise PaddleWebhookError("signature_timestamp_outside_tolerance", 408)

    # Sign the exact timestamp string as supplied in the header; do not
    # normalize textual input before constructing Paddle's signed payload.
    signed = timestamps[0].encode("ascii") + b":" + bytes(raw_body)
    expected = hmac.new(str(secret).encode("utf-8"), signed, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, supplied) for supplied in signatures):
        raise PaddleWebhookError("invalid_signature", 401)
    return timestamp


def parse_verified_event(
    *,
    raw_body: bytes,
    signature_timestamp: int,
) -> VerifiedPaddleEvent:
    try:
        payload = json.loads(raw_body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PaddleWebhookError("invalid_webhook_json", 400) from exc
    if not isinstance(payload, dict):
        raise PaddleWebhookError("invalid_webhook_payload", 400)

    event_id = str(payload.get("event_id") or "").strip()
    event_type = str(payload.get("event_type") or "").strip()
    if not _EVENT_ID_RE.fullmatch(event_id):
        raise PaddleWebhookError("invalid_event_id", 400)
    if not _EVENT_TYPE_RE.fullmatch(event_type):
        raise PaddleWebhookError("invalid_event_type", 400)
    data = payload.get("data")
    if not isinstance(data, dict):
        raise PaddleWebhookError("invalid_event_data", 400)
    occurred_raw = payload.get("occurred_at")
    if not isinstance(occurred_raw, str) or len(occurred_raw) > 64:
        raise PaddleWebhookError("invalid_event_occurred_at", 400)
    try:
        occurred_at = datetime.fromisoformat(occurred_raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PaddleWebhookError("invalid_event_occurred_at", 400) from exc
    if occurred_at.tzinfo is None:
        raise PaddleWebhookError("invalid_event_occurred_at", 400)

    normalized = occurred_at.astimezone(timezone.utc)
    return VerifiedPaddleEvent(
        event_id=event_id,
        event_type=event_type,
        occurred_at=normalized,
        payload=payload,
        payload_sha256=hashlib.sha256(raw_body).hexdigest(),
        signature_timestamp=int(signature_timestamp),
    )
