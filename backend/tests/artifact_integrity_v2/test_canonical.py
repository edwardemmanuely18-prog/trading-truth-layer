from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

import pytest

from app.services.artifact_integrity_v2.canonical import (
    CanonicalizationError,
    canonical_json_bytes,
    canonical_json_sha256,
)


def test_canonical_json_ignores_mapping_insertion_order():
    assert canonical_json_bytes({"b": 2, "a": 1}) == canonical_json_bytes({"a": 1, "b": 2})


def test_canonical_json_preserves_unicode_and_decimal_exactness():
    encoded = canonical_json_bytes({"label": "café", "amount": Decimal("12.3400")})
    assert "café" in encoded.decode("utf-8")
    assert b'"12.3400"' in encoded


def test_canonical_json_normalizes_aware_datetime_to_utc():
    value = datetime(2026, 11, 29, 15, 0, tzinfo=timezone.utc)
    assert b"2026-11-29T15:00:00.000000Z" in canonical_json_bytes({"at": value})


def test_canonical_json_rejects_naive_datetime_and_all_floats():
    with pytest.raises(CanonicalizationError):
        canonical_json_bytes({"at": datetime(2026, 1, 1)})
    with pytest.raises(CanonicalizationError):
        canonical_json_bytes({"value": float("nan")})
    with pytest.raises(CanonicalizationError):
        canonical_json_bytes({"value": 1.25})
    with pytest.raises(CanonicalizationError):
        canonical_json_bytes({"value": 2**53})


def test_hash_is_deterministic_and_sha256_sized():
    digest = canonical_json_sha256({"artifact": UUID(int=1)})
    assert len(digest) == 64
    assert digest == canonical_json_sha256({"artifact": UUID(int=1)})
