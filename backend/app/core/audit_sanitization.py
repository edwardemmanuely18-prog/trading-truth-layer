"""Common audit-payload sanitization for every ORM write path.

This module is intentionally dependency-light so both the core audit model and
Market Environment audit model can enforce the same controls, including writes
that bypass the higher-level audit service.
"""
from __future__ import annotations

import json
import re
from typing import Any

_SENSITIVE_KEY_RE = re.compile(
    r"(?:password|passwd|pwd|token|secret|credential|authorization|api[_-]?key|"
    r"private[_-]?key|access[_-]?key|refresh[_-]?token|session[_-]?cookie|"
    r"client[_-]?secret|webhook[_-]?secret)",
    re.IGNORECASE,
)
_EMAIL_RE = re.compile(
    r"(?<![A-Z0-9._%+\-])[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}(?![A-Z0-9._%+\-])",
    re.IGNORECASE,
)
_IPV4_RE = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")
_KEY_VALUE_SECRET_RE = re.compile(
    r"(?i)(\b(?:password|passwd|pwd|token|secret|credential|authorization|api[_-]?key|"
    r"private[_-]?key|access[_-]?key|refresh[_-]?token|client[_-]?secret)\b\s*[:=]\s*)"
    r"(Bearer\s+(?:[A-Za-z0-9._~+/-]+=*|\[REDACTED\])|\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)


def _redact_secret_key_value(match: re.Match[str]) -> str:
    raw_value = match.group(2).strip()
    unquoted = raw_value.strip("\"'")
    if re.match(r"(?i)^Bearer\s+\[REDACTED\]$", unquoted):
        return match.group(1) + "Bearer [REDACTED]"
    if re.match(r"(?i)^Bearer\s+", unquoted):
        return match.group(1) + "Bearer [REDACTED]"
    return match.group(1) + "[REDACTED]"


def _valid_ipv4(match: re.Match[str]) -> str:
    candidate = match.group(0)
    try:
        octets = [int(part) for part in candidate.split(".")]
    except ValueError:
        return candidate
    return (
        "[REDACTED_IPV4]"
        if len(octets) == 4 and all(0 <= number <= 255 for number in octets)
        else candidate
    )


def sanitize_audit_text(value: Any) -> Any:
    """Redact credentials, embedded e-mail addresses and valid IPv4 addresses."""
    if not isinstance(value, str):
        return value
    value = _KEY_VALUE_SECRET_RE.sub(_redact_secret_key_value, value)
    value = _BEARER_RE.sub("Bearer [REDACTED]", value)
    value = _EMAIL_RE.sub("[REDACTED_EMAIL]", value)
    return _IPV4_RE.sub(_valid_ipv4, value)


def sanitize_audit_value(value: Any, *, key: str | None = None) -> Any:
    """Recursively sanitize nested JSON-compatible values by key and content."""
    if key is not None and _SENSITIVE_KEY_RE.search(str(key)):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {str(item_key): sanitize_audit_value(item, key=str(item_key)) for item_key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [sanitize_audit_value(item) for item in value]
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith(("{", "[")):
            try:
                parsed = json.loads(value)
            except (TypeError, ValueError):
                pass
            else:
                if isinstance(parsed, (dict, list)):
                    return sanitize_audit_value(parsed)
        return sanitize_audit_text(value)
    return value


def sanitize_audit_json_text(value: Any) -> Any:
    """Sanitize a JSON-text audit column without changing its text contract."""
    if value is None or not isinstance(value, str):
        return value
    sanitized = sanitize_audit_value(value)
    if isinstance(sanitized, (dict, list)):
        return json.dumps(sanitized, default=str, ensure_ascii=False, separators=(",", ":"))
    return sanitized
