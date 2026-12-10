from __future__ import annotations

import base64
import hashlib
import hmac
import os
import struct
import time


def _secret_bytes(secret: str) -> bytes:
    padded = secret.upper() + ("=" * ((8 - len(secret) % 8) % 8))
    return base64.b32decode(padded, casefold=True)


def totp_for_step(secret: str, step: int, *, digits: int = 6) -> str:
    digest = hmac.new(
        _secret_bytes(secret),
        struct.pack(">Q", int(step)),
        hashlib.sha1,
    ).digest()
    offset = digest[-1] & 0x0F
    binary = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(binary % (10**digits)).zfill(digits)


def verify_totp_code(
    secret: str,
    supplied_code: str,
    *,
    last_used_step: int = 0,
    at_time: float | None = None,
) -> int | None:
    code = str(supplied_code or "").strip()
    if len(code) != 6 or not code.isascii() or not code.isdigit():
        return None
    now = time.time() if at_time is None else float(at_time)
    current_step = int(now // 30)
    # One 30-second step before/after is allowed for modest device/server clock skew.
    # Zero is allowed for stricter deployments; wider windows are rejected.
    try:
        drift = int(os.getenv("TTL_TOTP_CLOCK_DRIFT_STEPS", "1"))
    except ValueError as exc:
        raise RuntimeError("TTL_TOTP_CLOCK_DRIFT_STEPS must be 0 or 1") from exc
    if drift not in (0, 1):
        raise RuntimeError("TTL_TOTP_CLOCK_DRIFT_STEPS must be 0 or 1")
    for step in range(current_step - drift, current_step + drift + 1):
        if step <= int(last_used_step or 0):
            continue
        if hmac.compare_digest(totp_for_step(secret, step), code):
            return step
    return None
