from __future__ import annotations

import base64
import hashlib
import hmac
import json
from pathlib import Path
from uuid import UUID

import pytest

BACKEND = Path(__file__).resolve().parents[2]
SQL_ROOT = BACKEND / "app/services/notifications_v2/sql"
WEBHOOK = BACKEND / "app/services/notifications_v2/delivery/resend_webhook.py"
ROUTE = BACKEND / "app/api/routes/resend_webhooks_v2.py"
MAIN = BACKEND / "app/main.py"
EMAIL_SERVICE = BACKEND / "app/services/email_service.py"
EMAIL_PROVIDER = BACKEND / "app/services/notifications_v2/delivery/providers/resend_email.py"
DISPATCHER = BACKEND / "app/services/notifications_v2/dispatcher/worker.py"
CONFIG = BACKEND / "app/core/config.py"


def read(path: Path) -> str:
    assert path.is_file(), f"Required Batch 3 artifact missing: {path}"
    return path.read_text(encoding="utf-8")


def _sign(*, secret: str, payload: bytes, message_id: str, timestamp: str) -> str:
    key = base64.b64decode(secret.split("_", 1)[1])
    signed = message_id.encode() + b"." + timestamp.encode() + b"." + payload
    digest = hmac.new(key, signed, hashlib.sha256).digest()
    return "v1," + base64.b64encode(digest).decode()


def _event_payload(*, event_type: str, tags=None, bounce=None, to=None) -> bytes:
    data = {
        "email_id": "resend_email_001",
        "to": to or ["actor@example.com"],
        "tags": tags if tags is not None else {"ttl_notification_delivery_id": "3d3d7a32-54fd-4fce-9446-343a6f76dcd1"},
    }
    if bounce is not None:
        data["bounce"] = bounce
    return json.dumps({
        "type": event_type,
        "created_at": "2027-01-01T10:00:00.000Z",
        "data": data,
    }, separators=(",", ":")).encode()


def test_svix_signature_accepts_valid_signature_and_msg_id_with_underscore():
    from app.services.notifications_v2.delivery.resend_webhook import verify_resend_webhook_signature

    payload = b'{"type":"email.delivered"}'
    secret = "whsec_" + base64.b64encode(b"unit-test-secret-material").decode()
    message_id = "msg_01JGF5ABCD_9abc"
    timestamp = "1798807200"
    signature = _sign(secret=secret, payload=payload, message_id=message_id, timestamp=timestamp)

    assert verify_resend_webhook_signature(
        payload=payload,
        message_id=message_id,
        timestamp=timestamp,
        signature=signature,
        secret=secret,
        now_seconds=1798807200,
    )


def test_svix_signature_rejects_tampered_body_wrong_secret_and_stale_timestamp():
    from app.services.notifications_v2.delivery.resend_webhook import verify_resend_webhook_signature

    payload = b'{"type":"email.delivered"}'
    secret = "whsec_" + base64.b64encode(b"unit-test-secret-material").decode()
    wrong_secret = "whsec_" + base64.b64encode(b"different-secret-material").decode()
    message_id = "msg_01JGF5ABCD_9abc"
    timestamp = "1798807200"
    signature = _sign(secret=secret, payload=payload, message_id=message_id, timestamp=timestamp)

    common = dict(
        message_id=message_id,
        timestamp=timestamp,
        signature=signature,
        secret=secret,
        now_seconds=1798807200,
    )
    assert not verify_resend_webhook_signature(payload=payload + b" ", **common)
    assert not verify_resend_webhook_signature(
        payload=payload,
        message_id=message_id,
        timestamp=timestamp,
        signature=signature,
        secret=wrong_secret,
        now_seconds=1798807200,
    )
    assert not verify_resend_webhook_signature(
        payload=payload,
        message_id=message_id,
        timestamp=timestamp,
        signature=signature,
        secret=secret,
        now_seconds=1798807801,
    )


@pytest.mark.parametrize("timestamp", ["", "not-a-timestamp", "１２３", "-1"])
def test_svix_signature_rejects_invalid_timestamp_encoding(timestamp):
    from app.services.notifications_v2.delivery.resend_webhook import verify_resend_webhook_signature

    secret = "whsec_" + base64.b64encode(b"unit-test-secret-material").decode()
    assert not verify_resend_webhook_signature(
        payload=b"{}",
        message_id="msg_test_001",
        timestamp=timestamp,
        signature="v1,invalid",
        secret=secret,
        now_seconds=1798807200,
    )


def test_parser_accepts_resend_tag_object_and_hashes_recipient_without_persisting_address():
    from app.services.notifications_v2.delivery.resend_webhook import parse_resend_notification_webhook

    payload = _event_payload(event_type="email.delivered")
    event = parse_resend_notification_webhook(payload=payload, provider_event_id="msg_event_001")
    assert event is not None
    assert event.event_type == "email.delivered"
    assert event.delivery_id == UUID("3d3d7a32-54fd-4fce-9446-343a6f76dcd1")
    assert event.provider_message_id == "resend_email_001"
    assert event.recipient_sha256 == hashlib.sha256(b"actor@example.com").hexdigest()
    assert event.payload_sha256 == hashlib.sha256(payload).hexdigest()
    assert event.suppression_reason is None
    assert "actor@example.com" not in repr(event)


def test_parser_accepts_tag_list_and_ignores_unrelated_resend_emails():
    from app.services.notifications_v2.delivery.resend_webhook import parse_resend_notification_webhook

    tags = [{
        "name": "ttl_notification_delivery_id",
        "value": "3d3d7a32-54fd-4fce-9446-343a6f76dcd1",
    }]
    event = parse_resend_notification_webhook(
        payload=_event_payload(event_type="email.delivered", tags=tags),
        provider_event_id="msg_event_002",
    )
    assert event is not None

    untagged = parse_resend_notification_webhook(
        payload=_event_payload(event_type="email.delivered", tags={}),
        provider_event_id="msg_event_003",
    )
    assert untagged is None

    other_event = parse_resend_notification_webhook(
        payload=_event_payload(event_type="email.opened"),
        provider_event_id="msg_event_004",
    )
    assert other_event is None


@pytest.mark.parametrize(
    ("event_type", "bounce", "expected"),
    [
        ("email.complained", None, "COMPLAINT"),
        ("email.suppressed", None, "PROVIDER_SUPPRESSED"),
        ("email.bounced", {"type": "Permanent", "subType": "General"}, "HARD_BOUNCE"),
        ("email.bounced", {"type": "Permanent", "subType": "Suppressed"}, "PROVIDER_SUPPRESSED"),
        ("email.bounced", {"type": "Transient", "subType": "MailboxFull"}, None),
    ],
)
def test_parser_classifies_provider_suppression_and_hard_bounce_distinctly(event_type, bounce, expected):
    from app.services.notifications_v2.delivery.resend_webhook import parse_resend_notification_webhook

    event = parse_resend_notification_webhook(
        payload=_event_payload(event_type=event_type, bounce=bounce),
        provider_event_id="msg_event_005",
    )
    assert event is not None
    assert event.suppression_reason == expected


def test_parser_rejects_ambiguous_recipient_and_invalid_delivery_tag():
    from app.services.notifications_v2.delivery.resend_webhook import parse_resend_notification_webhook

    with pytest.raises(ValueError, match="RESEND_WEBHOOK_RECIPIENT_INVALID"):
        parse_resend_notification_webhook(
            payload=_event_payload(event_type="email.bounced", to=["one@example.com", "two@example.com"]),
            provider_event_id="msg_event_006",
        )
    payload = _event_payload(
        event_type="email.delivered",
        tags={"ttl_notification_delivery_id": "not-a-uuid"},
    )
    with pytest.raises(ValueError, match="RESEND_WEBHOOK_DELIVERY_TAG_INVALID"):
        parse_resend_notification_webhook(payload=payload, provider_event_id="msg_event_007")


def test_webhook_route_uses_signature_only_auth_and_durable_narrow_database_function():
    route = read(ROUTE)
    main = read(MAIN)
    assert '@router.post("/webhooks/resend/notifications-v2"' in route
    assert 'request.headers.get("svix-id")' in route
    assert 'request.headers.get("svix-timestamp")' in route
    assert 'request.headers.get("svix-signature")' in route
    assert "verify_resend_webhook_signature(" in route
    assert "parse_resend_notification_webhook(" in route
    assert "ttl_notifications_apply_resend_event_v2(" in route
    assert "db.commit()" in route and "db.rollback()" in route
    assert "logger.error(" in route
    assert "raw_body" not in route.split("logger.error(", 1)[1].split(")", 1)[0]
    assert "resend_notifications_webhooks_v2_router" in main
    assert 'request.url.path == "/api/webhooks/resend/notifications-v2"' in main


def test_dispatcher_tags_notification_emails_without_changing_auth_email_calls():
    email_service = read(EMAIL_SERVICE)
    provider = read(EMAIL_PROVIDER)
    dispatcher = read(DISPATCHER)
    config = read(CONFIG)
    assert 'tags: list[dict[str, str]] | None = None' in email_service
    assert 'message["tags"] = tags' in email_service
    assert '"ttl_notification_delivery_id"' in provider
    assert 'delivery_id=str(claim["out_delivery_id"])' in dispatcher
    assert "RESEND_WEBHOOK_SECRET: SecretStr | None = None" in config
    assert "TTL_NOTIFICATIONS_DISPATCHER_ENABLED: bool = False" in config


def test_resend_apply_migration_is_one_transaction_with_single_function_and_trigger():
    sql = read(SQL_ROOT / "034_notifications_v2_resend_webhook_apply.sql")
    assert sql.count("BEGIN;") == 1
    assert sql.count("COMMIT;") == 1
    assert sql.count("CREATE OR REPLACE FUNCTION public.ttl_notifications_apply_resend_event_v2") == 1
    assert sql.count("CREATE TRIGGER trg_ttl_notifications_suppress_new_email_v2") == 1
    assert "provider_event_id ~ '^[A-Za-z0-9._:-]{1,128}$'" in sql
    assert "p_provider_event_id !~ '^[A-Za-z0-9._:-]{1,128}$'" in sql
    assert "p_event_type='email.suppressed'" in sql
    assert "p_event_type='email.bounced'" in sql
    assert "bounce" not in sql.lower() or "HARD_BOUNCE" in sql
    assert "encode(pg_catalog.sha256(convert_to(lower(btrim(u.email)),'UTF8')),'hex')" in sql
    assert "BEFORE INSERT OR UPDATE OF delivery_status" in sql
    assert "ON CONFLICT (provider_event_id) DO NOTHING" in sql
    assert "NOTIFICATIONS_RESEND_EVENT_ID_COLLISION" in sql
    assert "FROM ttl_app_runtime" in sql
    assert "GRANT EXECUTE ON FUNCTION public.ttl_notifications_apply_resend_event_v2" in sql
    assert "ttl_app_runtime" in sql
    assert "RECIPIENT_EMAIL_SUPPRESSED" in sql
    assert "COMPLAINT" in sql and "HARD_BOUNCE" in sql
    assert "email_address" not in sql


def test_migration_preflight_and_postcheck_are_read_only_and_rollback_requires_confirmation():
    pre = read(SQL_ROOT / "033_notifications_v2_resend_webhook_preflight_read_only.sql").upper()
    post = read(SQL_ROOT / "035_notifications_v2_resend_webhook_postcheck_read_only.sql").upper()
    rollback = read(SQL_ROOT / "036_notifications_v2_resend_webhook_rollback.sql")
    for source in (pre, post):
        assert "CREATE " not in source
        assert "ALTER " not in source
        assert "DROP " not in source
        assert "INSERT " not in source
        assert "UPDATE " not in source
        assert "DELETE " not in source
        assert "__SUMMARY__" in source
    assert "CONFIRM_DROP_NOTIFICATIONS_033_EVENT_AND_SUPPRESSION_DATA" in rollback
    assert "Rollback blocked" in rollback
    assert "ttl_notification_email_suppressions_v2" in rollback
