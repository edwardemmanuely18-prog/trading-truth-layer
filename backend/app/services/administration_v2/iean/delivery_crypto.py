from __future__ import annotations

import hashlib
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings


def _fernet() -> Fernet:
    configured: Any = getattr(settings, "TTL_IEAN_INVITATION_ENCRYPTION_KEY", None)
    if configured is None:
        raise RuntimeError("IEAN_INVITATION_ENCRYPTION_KEY_REQUIRED")
    getter = getattr(configured, "get_secret_value", None)
    raw = getter() if callable(getter) else str(configured)
    raw = str(raw or "").strip()
    if not raw:
        raise RuntimeError("IEAN_INVITATION_ENCRYPTION_KEY_REQUIRED")
    try:
        return Fernet(raw.encode("ascii"))
    except (ValueError, TypeError, UnicodeEncodeError) as exc:
        raise RuntimeError("IEAN_INVITATION_ENCRYPTION_KEY_INVALID") from exc


def encrypt_dispatch_value(value: str) -> str:
    normalized = str(value or "")
    if not normalized:
        raise ValueError("IEAN_DISPATCH_ENVELOPE_VALUE_REQUIRED")
    return _fernet().encrypt(normalized.encode("utf-8")).decode("ascii")


def decrypt_dispatch_value(value: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError("IEAN_DISPATCH_ENVELOPE_VALUE_REQUIRED")
    try:
        return _fernet().decrypt(normalized.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError, ValueError) as exc:
        raise ValueError("IEAN_DISPATCH_ENVELOPE_INVALID") from exc


def recipient_email_sha256(email: str) -> str:
    normalized = str(email or "").strip().lower()
    if not normalized or len(normalized) > 320 or "@" not in normalized:
        raise ValueError("IEAN_RECIPIENT_EMAIL_INVALID")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


__all__ = [
    "decrypt_dispatch_value",
    "encrypt_dispatch_value",
    "recipient_email_sha256",
]
