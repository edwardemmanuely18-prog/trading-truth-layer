from __future__ import annotations

import logging
from pathlib import Path

from app.core.sensitive_data import (
    SensitiveAccessLogFilter,
    redact_sensitive_payload,
    redact_text,
)


BACKEND_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = BACKEND_ROOT


def test_redacts_legacy_iean_token_paths_without_masking_static_routes():
    raw = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"
    assert redact_text(f"GET /external/iean/{raw} HTTP/1.1") == (
        "GET /external/iean/[REDACTED] HTTP/1.1"
    )
    assert redact_text(f"/external/iean/{raw}/accept") == (
        "/external/iean/[REDACTED]/accept"
    )
    assert redact_text("/external/iean/invitation/context") == (
        "/external/iean/invitation/context"
    )
    assert redact_text("/external/iean/redeem") == "/external/iean/redeem"
    assert redact_text("/external/iean/redeem#token=raw-secret") == (
        "/external/iean/redeem#token=[REDACTED]"
    )


def test_redacts_sensitive_query_fragment_json_form_and_cookie_values():
    assert "invitation_token=[REDACTED]" in redact_text(
        "https://ttl.test/api?invitation_token=raw-secret&mode=check"
    )
    assert redact_text('{"invitation_token":"raw-secret"}') == (
        '{"invitation_token":"[REDACTED]"}'
    )
    assert redact_text("invitation_token=raw-secret") == (
        "invitation_token=[REDACTED]"
    )
    assert redact_text("ttl_iean_session=raw-secret; Path=/api") == (
        "ttl_iean_session=[REDACTED]; Path=/api"
    )
    assert "#token=[REDACTED]" in redact_text(
        "https://ttl.test/external/iean/redeem#token=raw-secret"
    )
    assert redact_text("Authorization: Bearer abcdefghijklmnopqrstuvwxyz") == (
        "Authorization: Bearer [REDACTED]"
    )


def test_recursively_redacts_sensitive_sentry_fields_and_preserves_safe_values():
    event = {
        "request": {
            "url": "https://ttl.test/external/iean/legacy-token?x=1#token=abc",
            "headers": {
                "cookie": "ttl_iean_session=secret",
                "X-IEAN-Session-Token": "session-secret",
                "content-type": "application/json",
            },
            "data": {"invitation_token": "invitation-secret", "reason": "audit"},
        },
        "extra": {"session_token": "raw-session", "attempt": 3},
    }
    clean = redact_sensitive_payload(event)
    assert clean["request"]["url"] == (
        "https://ttl.test/external/iean/[REDACTED]?x=1#token=[REDACTED]"
    )
    assert clean["request"]["headers"]["cookie"] == "[REDACTED]"
    assert clean["request"]["headers"]["X-IEAN-Session-Token"] == "[REDACTED]"
    assert clean["request"]["headers"]["content-type"] == "application/json"
    assert clean["request"]["data"]["invitation_token"] == "[REDACTED]"
    assert clean["request"]["data"]["reason"] == "audit"
    assert clean["extra"]["session_token"] == "[REDACTED]"
    assert clean["extra"]["attempt"] == 3


def test_uvicorn_access_log_filter_redacts_formatted_path_arguments():
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:1234", "GET", "/external/iean/one-time-secret-token", "1.1", 200),
        exc_info=None,
    )
    assert SensitiveAccessLogFilter().filter(record) is True
    assert "one-time-secret-token" not in record.getMessage()
    assert "/external/iean/[REDACTED]" in record.getMessage()


def test_backend_invitation_and_session_routes_never_put_bearers_in_paths_or_json():
    route = (SOURCE_ROOT / "app/api/routes/iean_external.py").read_text(encoding="utf-8")
    invitation_service = (
        SOURCE_ROOT / "app/services/administration_v2/iean/invitation_service.py"
    ).read_text(encoding="utf-8")

    assert '@router.post("/invitation/context")' in route
    assert '@router.post("/invitation/accept")' in route
    assert '@router.get("/{token}")' not in route
    assert '@router.post("/{token}/accept")' not in route
    assert "X-IEAN-Session-Token" not in route
    assert "session_token\": raw_session_token" not in route
    assert "httponly=True" in route
    assert "secure=True" in route
    assert 'samesite="strict"' in route
    assert 'external/iean/redeem#token={raw_token}' in invitation_service
    assert "SecretStr" in route
    assert "get_secret_value()" in route
    assert 'path=IEAN_SESSION_COOKIE_PATH' in route
    assert 'httponly=True' in route
    assert 'secure=True' in route
    assert 'samesite="strict"' in route


def test_frontend_uses_fragment_exchange_and_http_only_cookie_not_browser_token_storage():
    frontend_root = SOURCE_ROOT.parent / "frontend/src/app/external/iean"
    page = (frontend_root / "redeem/page.tsx").read_text(encoding="utf-8")
    legacy_route = (frontend_root / "[token]/page.tsx").read_text(encoding="utf-8")
    api = (SOURCE_ROOT.parent / "frontend/src/lib/api.ts").read_text(encoding="utf-8")

    assert "window.location.hash" in page
    assert 'window.history.replaceState(window.history.state, "", cleanPath)' in page
    assert "sessionStorage" not in page
    assert "localStorage" not in page
    assert "sessionToken" not in page
    assert "useParams" not in page
    assert "redemptionEffectStarted" in page
    assert "setInvitationToken(null);" in page
    assert "redirect(\"/external/iean/legacy\")" in legacy_route
    assert "useParams" not in legacy_route
    assert "api." not in legacy_route
    assert "X-IEAN-Session-Token" not in api
    assert '"/external/iean/invitation/context"' in api
    assert '"/external/iean/invitation/accept"' in api
    assert "invitation_token: normalizedToken" in api
    assert "getExternalIEANSessionContext" in api


def test_sentry_configs_use_redaction_hooks_and_disable_replay():
    frontend = SOURCE_ROOT.parent / "frontend"
    for name in ("sentry.client.config.ts", "sentry.server.config.ts", "sentry.edge.config.ts"):
        source = (frontend / name).read_text(encoding="utf-8")
        assert "beforeSend: redactSentryEvent" in source
        assert "beforeSendTransaction: redactSentryEvent" in source
        assert "beforeBreadcrumb: redactSentryBreadcrumb" in source
    client = (frontend / "sentry.client.config.ts").read_text(encoding="utf-8")
    assert "replaysSessionSampleRate: 0" in client
    assert "replaysOnErrorSampleRate: 0" in client
    assert "replayIntegration" not in client


def test_next_config_adds_private_headers_to_external_portal():
    source = (SOURCE_ROOT.parent / "frontend/next.config.ts").read_text(encoding="utf-8")
    assert 'source: "/external/iean/:path*"' in source
    assert 'key: "Cache-Control", value: "no-store, max-age=0"' in source
    assert 'key: "Referrer-Policy", value: "no-referrer"' in source


def test_backend_invitation_input_validation_does_not_reflect_raw_bearers():
    route = (SOURCE_ROOT / "app/api/routes/iean_external.py").read_text(encoding="utf-8")
    validator = route[route.index("def _validated_invitation_token"):route.index("class SubmissionCreate")]
    assert "SecretStr" in route
    assert "get_secret_value()" in validator
    assert 'detail="Invalid IEAN invitation token."' in validator
    assert "token}" not in validator


def test_backend_sentry_and_server_logging_are_hooked_for_redaction():
    main = (SOURCE_ROOT / "app/main.py").read_text(encoding="utf-8")
    assert "SensitiveAccessLogFilter()" in main
    assert '"uvicorn.access"' in main and '"uvicorn.error"' in main
    assert "before_send=redact_sentry_event" in main
    assert "before_send_transaction=redact_sentry_event" in main
    assert "before_breadcrumb=redact_sentry_breadcrumb" in main
