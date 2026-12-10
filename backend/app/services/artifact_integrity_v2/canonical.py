"""Deterministic JSON encoding and hashing for artifact integrity manifests."""
from __future__ import annotations

import json
import re
from dataclasses import fields, is_dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from hashlib import sha256
from typing import Any, Mapping
from uuid import UUID


class CanonicalizationError(ValueError):
    """Raised when a value cannot be represented in the canonical JSON domain."""


CANONICALIZATION_ID = "TTL-CJSON-1"
_SAFE_INTEGER_MIN = -(2**53 - 1)
_SAFE_INTEGER_MAX = 2**53 - 1
_OBJECT_KEY_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool)):
        if isinstance(value, str):
            try:
                value.encode("utf-8", errors="strict")
            except UnicodeEncodeError as exc:
                raise CanonicalizationError("strings containing unpaired surrogates are not canonical UTF-8") from exc
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        if value < _SAFE_INTEGER_MIN or value > _SAFE_INTEGER_MAX:
            raise CanonicalizationError("integers outside the interoperable JavaScript safe range are not canonical")
        return value
    if isinstance(value, float):
        raise CanonicalizationError("floating point values are not permitted; represent decimal quantities as strings")
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise CanonicalizationError("naive datetimes are not permitted in canonical JSON")
        return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, Enum):
        return _json_value(value.value)
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: _json_value(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, nested in value.items():
            if not isinstance(key, str) or not _OBJECT_KEY_RE.fullmatch(key):
                raise CanonicalizationError("canonical JSON object keys must be bounded ASCII identifiers")
            result[key] = _json_value(nested)
        return result
    if isinstance(value, (tuple, list)):
        return [_json_value(item) for item in value]
    raise CanonicalizationError(f"unsupported canonical JSON value type: {type(value).__name__}")


def canonical_json_bytes(value: Any) -> bytes:
    """Encode TTL-CJSON-1 values for stable cross-language signing.

    The format uses UTF-8, ASCII object keys sorted lexically, compact JSON,
    no insignificant whitespace, safe-range integers only, decimal quantities
    represented as strings, and UTC timestamps with six fractional digits.
    """
    try:
        normalized = _json_value(value)
        return json.dumps(
            normalized,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        if isinstance(exc, CanonicalizationError):
            raise
        raise CanonicalizationError("value could not be encoded as canonical JSON") from exc


def sha256_hex(content: bytes) -> str:
    if not isinstance(content, bytes):
        raise TypeError("SHA-256 input must be bytes")
    return sha256(content).hexdigest()


def canonical_json_sha256(value: Any) -> str:
    return sha256_hex(canonical_json_bytes(value))
