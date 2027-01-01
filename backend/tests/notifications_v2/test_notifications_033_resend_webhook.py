from __future__ import annotations

import ast
import base64
import hashlib
import hmac
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

import pytest

BACKEND = Path(__file__).resolve().parents[2]
ROOT = BACKEND / "app" / "services" / "notifications_v2"
WEBHOOK = ROOT / "delivery" / "resend_webhook.py"
MIGRATION = ROOT / "sql" / "034_notifications_v2_resend_webhook_apply.sql"
PREFLIGHT = ROOT / "sql" / "033_notifications_v2_resend_webhook_preflight_read_only.sql"
POSTCHECK = ROOT / "sql" / "035_notifications_v2_resend_webhook_postcheck_read_only.sql"
ROLLBACK = ROOT / "sql" / "036_notifications_v2_resend_webhook_rollback.sql"
ROUTE = BACKEND / "app" / "api" / "routes" / "resend_webhooks_v2.py"
MAIN = BACKEND / "app" / "main.py"
EMAIL_SERVICE = BACKEND / "app" / "services" / "email_service.py"
PROVIDER = ROOT / "delivery" / "providers" / "resend_email.py"
WORKER = ROOT / "dispatcher" / "worker.py"


def _read(path: Path) -> str:
    assert path.is_file(), f"Required Batch 3 artifact missing: {path}"
    return path.read_text(encoding="utf-8")


def _sign(payload: bytes, *, message_id: str, timestamp: str, secret: str) -> str:
    key = base64.b64decode(secret.split("_", 1)[1])
    signed = message_id.encode() + b"." + timestamp.encode() + b"." + payload
    digest = hmac.new(key, signed, hashlib.sha256).digest()
    return "v1," + base64.b64encode(digest).decode()


def _payload(event_type: str, *, bounce: dict | None = None) -> bytes:
    data = {
        "email_id": "eml_01HABC123",
        "to": ["Member@example.com"],
        "tags": {"ttl_notification_delivery_id": "a5e31c5d-3c70-4b62-9d44-34e7dd69a4a9"},
    }
    if bounce is not None:
        data["bounce"] = bounce
    return json.dumps({
        "type": event_type,
        "created_at": "2027-01-01T12:30:00.000Z",
        "data": data,
    }, separators=(",", ":")).encode()


def test_svix_signature_accepts_valid_v1_and_rotation_candidates():
    from app.services.notifications_v2.delivery.resend_webhook import verify_resend_webhook_signature

    payload = b'{"type":"email.delivered"}'
    raw_key = b"batch-three-test-key"
    secret = "whsec_" + base64.b64encode(raw_key).decode()
    message_id = "msg_01HABC_DEF-123"
    timestamp = "1798806600"
    valid = _sign(payload, message_id=message_id, timestamp=timestamp, secret=secret)
    assert verify_resend_webhook_signature(
        payload=payload,
        message_id=message_id,
        timestamp=timestamp,
        signature="v1,invalid " + valid,
        secret=secret,
        now_seconds=int(timestamp),
    )


def test_svix_signature_rejects_tamper_expired_timestamp_and_bad_secret():
    from app.services.notifications_v2.delivery.resend_webhook import verify_resend_webhook_signature

    payload = b'{"type":"email.delivered"}'
    secret = "whsec_" + base64.b64encode(b"batch-three-test-key").decode()
    timestamp = "1798806600"
    valid = _sign(payload, message_id="msg_01ABC", timestamp=timestamp, secret=secret)
    common = dict(message_id="msg_01ABC", timestamp=timestamp, signature=valid, secret=secret, now_seconds=int(timestamp))
    assert not verify_resend_webhook_signature(payload=payload+b"x", **common)
    assert not verify_resend_webhook_signature(payload=payload, **{**common, "now_seconds": int(timestamp)+301})
    assert not verify_resend_webhook_signature(payload=payload, **{**common, "secret": "invalid"})
    assert not verify_resend_webhook_signature(payload=payload, **{**common, "timestamp": "١٧٩٨٨٠٦٦٠٠"})


def test_parser_maps_hard_bounce_complaint_and_provider_suppression():
    from app.services.notifications_v2.delivery.resend_webhook import parse_resend_notification_webhook

    hard = parse_resend_notification_webhook(
        payload=_payload("email.bounced", bounce={"type": "Permanent", "subType": "General"}),
        provider_event_id="msg_01hard",
    )
    provider_suppressed = parse_resend_notification_webhook(
        payload=_payload("email.bounced", bounce={"type": "Permanent", "subType": "Suppressed"}),
        provider_event_id="msg_01suppressed",
    )
    complaint = parse_resend_notification_webhook(
        payload=_payload("email.complained"),
        provider_event_id="msg_01complaint",
    )
    explicit_suppressed = parse_resend_notification_webhook(
        payload=_payload("email.suppressed"),
        provider_event_id="msg_01event",
    )
    assert hard is not None and hard.suppression_reason == "HARD_BOUNCE"
    assert provider_suppressed is not None and provider_suppressed.suppression_reason == "PROVIDER_SUPPRESSED"
    assert complaint is not None and complaint.suppression_reason == "COMPLAINT"
    assert explicit_suppressed is not None and explicit_suppressed.suppression_reason == "PROVIDER_SUPPRESSED"


def test_parser_tracks_delivery_events_and_normalizes_recipient_without_persisting_it():
    from app.services.notifications_v2.delivery.resend_webhook import parse_resend_notification_webhook

    event = parse_resend_notification_webhook(
        payload=_payload("email.delivered"),
        provider_event_id="msg_01delivered",
    )
    assert event is not None
    assert event.delivery_id == UUID("a5e31c5d-3c70-4b62-9d44-34e7dd69a4a9")
    assert event.provider_message_id == "eml_01HABC123"
    assert event.recipient_sha256 == hashlib.sha256(b"member@example.com").hexdigest()
    assert isinstance(event.provider_occurred_at, datetime)
    assert event.provider_occurred_at.tzinfo == timezone.utc
    assert "Member@example.com" not in repr(event)


def test_parser_ignores_non_notifications_and_rejects_malformed_notification_payloads():
    from app.services.notifications_v2.delivery.resend_webhook import parse_resend_notification_webhook

    other = json.dumps({"type": "email.delivered", "data": {"to": ["x@example.com"]}}).encode()
    assert parse_resend_notification_webhook(payload=other, provider_event_id="msg_other") is None
    assert parse_resend_notification_webhook(
        payload=json.dumps({"type": "suppression.added", "data": {}}).encode(),
        provider_event_id="msg_account_suppression",
    ) is None

    invalid_recipient = json.loads(_payload("email.delivered"))
    invalid_recipient["data"]["to"] = ["one@example.com", "two@example.com"]
    with pytest.raises(ValueError, match="RESEND_WEBHOOK_RECIPIENT_INVALID"):
        parse_resend_notification_webhook(
            payload=json.dumps(invalid_recipient).encode(),
            provider_event_id="msg_bad_recipient",
        )

    invalid_tag = json.loads(_payload("email.delivered"))
    invalid_tag["data"]["tags"]["ttl_notification_delivery_id"] = "not-a-uuid"
    with pytest.raises(ValueError, match="RESEND_WEBHOOK_DELIVERY_TAG_INVALID"):
        parse_resend_notification_webhook(
            payload=json.dumps(invalid_tag).encode(),
            provider_event_id="msg_bad_tag",
        )


def test_email_service_preserves_authentication_mail_shape_and_adds_optional_notification_tags():
    source = _read(EMAIL_SERVICE)
    assert 'if tags:' in source
    assert 'message["tags"] = tags' in source
    assert '"to": [to_email]' in source
    provider = _read(PROVIDER)
    assert '"name": "ttl_notification_delivery_id"' in provider
    assert 'delivery_id: str' in provider
    worker = _read(WORKER)
    assert 'delivery_id=str(claim["out_delivery_id"])' in worker


def test_route_is_signed_bounded_idempotent_and_uses_narrow_database_function():
    source = _read(ROUTE)
    assert '@router.post("/webhooks/resend/notifications-v2"' in source
    assert "request.stream()" in source
    assert "_MAX_WEBHOOK_BODY_BYTES = 64 * 1024" in source
    assert "verify_resend_webhook_signature(" in source
    assert "parse_resend_notification_webhook(" in source
    assert "ttl_notifications_apply_resend_event_v2" in source
    assert "db.commit()" in source
    assert "type(exc).__name__" in source
    assert "raw_body" not in source[source.index("logger.error("):source.index("raise HTTPException", source.index("logger.error("))]
    main = _read(MAIN)
    assert "resend_notifications_webhooks_v2_router" in main
    assert 'request.url.path == "/api/webhooks/resend/notifications-v2"' in main


def test_migration_is_one_complete_transaction_and_binds_tag_to_recipient_hash():
    sql = _read(MIGRATION)
    assert sql.count("BEGIN;") == 1
    assert sql.count("COMMIT;") == 1
    assert sql.count("CREATE TABLE public.ttl_notification_resend_events_v2") == 1
    assert sql.count("CREATE TABLE public.ttl_notification_email_suppressions_v2") == 1
    assert sql.count("CREATE OR REPLACE FUNCTION public.ttl_notifications_apply_resend_event_v2") == 1
    assert sql.count("CREATE TRIGGER trg_ttl_notifications_suppress_new_email_v2") == 1
    assert "pg_catalog.sha256(convert_to(lower(btrim(u.email)),'UTF8'))" in sql
    assert "v_existing_event.payload_sha256 IS DISTINCT FROM p_payload_sha256" in sql
    assert "FOR UPDATE OF o" in sql
    assert "email.suppressed" in sql
    assert "bounce.subType" not in sql  # bounce interpretation belongs to the verified payload parser
    assert "REVOKE ALL ON FUNCTION public.ttl_notifications_apply_resend_event_v2" in sql
    assert "GRANT EXECUTE ON FUNCTION public.ttl_notifications_apply_resend_event_v2" in sql
    assert "ttl_app_runtime" in sql


def test_migration_preflight_postcheck_and_rollback_are_separate_and_read_only_until_apply():
    preflight = _read(PREFLIGHT).upper()
    postcheck = _read(POSTCHECK)
    rollback = _read(ROLLBACK)
    for prohibited in ("CREATE TABLE", "ALTER TABLE", "DROP TABLE", "INSERT INTO", "UPDATE "):
        assert prohibited not in preflight
        assert prohibited not in postcheck
    assert "postgresql_17_or_newer" in preflight.lower()
    assert "builtin_sha256_available" in preflight.lower()
    assert "__SUMMARY__" in preflight and "__SUMMARY__" in postcheck
    assert "postcheck_passed" in postcheck and "failed_checks" in postcheck
    assert "CONFIRM_DROP_NOTIFICATIONS_033_EVENT_AND_SUPPRESSION_DATA" in rollback
    assert "Rollback blocked" in rollback


def test_sources_parse_and_api_route_path_is_registered_once():
    for path in (WEBHOOK, ROUTE):
        ast.parse(_read(path), filename=str(path))
    main = _read(MAIN)
    assert main.count("app.include_router(resend_notifications_webhooks_v2_router, prefix=\"/api\")") == 1
