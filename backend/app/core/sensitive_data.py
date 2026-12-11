from __future__ import annotations

import logging
import re
from typing import Any


_SENSITIVE_KEY = re.compile(
    r"(?:token|authorization|cookie|secret|password|api[_-]?key|credential)",
    re.IGNORECASE,
)
_IEAN_PATH_TOKEN = re.compile(
    r"(?i)(/external/iean/)(?!invitation(?:/|$)|session(?:/|$)|sessions(?:/|$)|submit(?:/|$)|redeem(?:/|[?#]|$))[^/?#\s]+"
)
_SENSITIVE_PARAMETER = re.compile(
    r"(?i)((?:^|[?&#\s;,])(?:invitation_?token|session_?token|access_?token|refresh_?token|token|authorization|api_?key)=)[^&#\s;,}]+"
)
_SENSITIVE_JSON_VALUE = re.compile(
    r"(?i)([\"']?(?:invitation_?token|session_?token|access_?token|refresh_?token|token|authorization|api_?key|cookie)[\"']?\s*:\s*)(?:\"[^\"]*\"|'[^']*')"
)
_IEAN_COOKIE_VALUE = re.compile(r"(?i)(\bttl_iean_session=)[^;,\s]+")
_BEARER_VALUE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]{16,}={0,2}")


def redact_text(value: str) -> str:
    """Remove IEAN bearer material from free-form URLs, JSON and log strings."""
    text = str(value)
    text = _IEAN_PATH_TOKEN.sub(r"\1[REDACTED]", text)
    text = _SENSITIVE_PARAMETER.sub(r"\1[REDACTED]", text)
    text = _SENSITIVE_JSON_VALUE.sub(r'\1"[REDACTED]"', text)
    text = _IEAN_COOKIE_VALUE.sub(r"\1[REDACTED]", text)
    text = _BEARER_VALUE.sub("Bearer [REDACTED]", text)
    return text


def redact_sensitive_payload(value: Any, *, key: str | None = None) -> Any:
    """Recursively redact sensitive fields without changing safe metadata."""
    if key and _SENSITIVE_KEY.search(key):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {
            str(item_key): redact_sensitive_payload(item_value, key=str(item_key))
            for item_key, item_value in value.items()
        }
    if isinstance(value, tuple):
        return tuple(redact_sensitive_payload(item) for item in value)
    if isinstance(value, list):
        return [redact_sensitive_payload(item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


def redact_sentry_event(event: dict[str, Any], hint: Any = None) -> dict[str, Any]:
    """Sentry hook: scrub request, exception, breadcrumb, span and extra data."""
    del hint
    return redact_sensitive_payload(event)


def redact_sentry_breadcrumb(crumb: dict[str, Any], hint: Any = None) -> dict[str, Any]:
    del hint
    return redact_sensitive_payload(crumb)


class SensitiveAccessLogFilter(logging.Filter):
    """Defense-in-depth redaction for Uvicorn's formatted access-log arguments."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact_sensitive_payload(record.msg)
        record.args = redact_sensitive_payload(record.args)
        return True
